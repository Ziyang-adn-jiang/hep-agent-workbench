"""Family-level Kira sharding, cross-diagram pooling, S/M/L scheduling, and checkpoint resume.

Eliminates monolithic Kira sequential bottlenecks across 1-loop and 2-loop calculations:
1. `pool_unique_kira_families`: deduplicates identical `(family_folder_name, integralfamilies_sha256,
   kinematics_sha256)` Kira exports across diagrams/subsectors and merges `myintegrals` into a
   single canonical union so Kira runs at most once per unique `{topo, masses}` family.
2. `build_kira_sharded_plan`: scans `kira_run` directories in milliseconds/seconds (using
   `kira_minimizer` if present or a zero-dependency bitmask/combinatorial scanner) and writes
   `kira_plan.json` with asymmetric S/M/L resource tiers (`KiraFamilyTier`).
3. `execute_sharded_kira_plan`: schedules `L -> M -> S` over a bounded thread pool gated by
   `ResourceGuard.can_admit_kira_family`, skips already-verified `<fam_dir>/completion.json`
   families in `< 1 ms`, resumes interrupted `results/kira.db` families with `conditional: true`,
   and immediately prunes `sectormappings/`, `tmp/`, and `firefly_saves/` upon verified export.
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from datetime import datetime, timezone
import hashlib
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import time
from typing import Any

import yaml

from .paths import atomic_json, read_json
from .resource_guard import (
    KiraFamilyTier,
    ResourceGuard,
    classify_kira_family_tier,
    prune_kira_family_scratch,
)

_TIER_ORDER: dict[str, int] = {"L": 0, "M": 1, "S": 2}
_INTEGRAL_RE = re.compile(r"([A-Za-z0-9_$]+)\s*\[\s*([+-]?\d+(?:\s*,\s*[+-]?\d+)*)\s*\]")
_REDUCE_SECTORS_HEADER_RE = re.compile(r"^(\s*(?:-\s*)?)reduce_sectors:\s*(?:#.*)?$")
_CONDITIONAL_LINE_RE = re.compile(r"^(\s*conditional\s*:\s*)(?:true|false|True|False)\b(.*)$")


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _normalized_file_sha256(path: Path) -> str:
    if not path.is_file():
        return _sha256_bytes(b"")
    text = path.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n").strip()
    return _sha256_bytes(text.encode("utf-8"))


def _exact_file_sha256(path: Path) -> str:
    if not path.is_file():
        return _sha256_bytes(b"")
    return _sha256_bytes(path.read_bytes())


def parse_kira_myintegrals(text: str) -> list[tuple[str, tuple[int, ...]]]:
    """Parse Kira `myintegrals` target entries `topo[a1, a2, ...]` deterministically."""
    seen: set[tuple[str, tuple[int, ...]]] = set()
    ordered: list[tuple[str, tuple[int, ...]]] = []
    for raw_line in text.splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if not line:
            continue
        for match in _INTEGRAL_RE.finditer(line):
            topo = match.group(1)
            indices = tuple(int(tok.strip()) for tok in match.group(2).split(","))
            item = (topo, indices)
            if item not in seen:
                seen.add(item)
                ordered.append(item)
    ordered.sort(
        key=lambda item: (
            item[0],
            _sector_mask(item[1]).bit_count(),
            _sector_mask(item[1]),
            sum(x for x in item[1] if x > 0),
            sum(-x for x in item[1] if x < 0),
            item[1],
        )
    )
    return ordered


def format_kira_myintegrals(targets: Iterable[tuple[str, tuple[int, ...]]]) -> str:
    """Serialize deduplicated `(topo, indices)` tuples in canonical Kira `myintegrals` format."""
    unique = sorted(
        set(targets),
        key=lambda item: (
            item[0],
            _sector_mask(item[1]).bit_count(),
            _sector_mask(item[1]),
            sum(x for x in item[1] if x > 0),
            sum(-x for x in item[1] if x < 0),
            item[1],
        ),
    )
    if not unique:
        return ""
    return "\n".join(f"{topo}[{','.join(str(i) for i in idx)}]" for topo, idx in unique) + "\n"


def _sector_mask(indices: Sequence[int]) -> int:
    mask = 0
    for bit, power in enumerate(indices):
        if power > 0:
            mask |= 1 << bit
    return mask


def _copy_tree_clean(src_dir: Path, dst_dir: Path) -> None:
    dst_dir.mkdir(parents=True, exist_ok=True)
    for item in sorted(src_dir.rglob("*")):
        rel = item.relative_to(src_dir)
        if rel.parts and rel.parts[0] in {"results", "sectormappings", "tmp", "firefly_saves"}:
            continue
        if item.name == "completion.json":
            continue
        if item.is_symlink():
            raise ValueError(f"Refusing symlink inside Kira family directory: {item}")
        target = dst_dir / rel
        if item.is_dir():
            target.mkdir(parents=True, exist_ok=True)
        elif item.is_file():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(item, target)


def _merge_jobs_yaml_envelopes(source_dirs: Sequence[Path], merged_targets: Sequence[tuple[str, tuple[int, ...]]], dst_jobs_yaml: Path) -> None:
    """Ensure pooled `jobs.yaml` covers the union of sectors and max `(r, s)` across merged sources."""
    if not dst_jobs_yaml.is_file():
        return
    raw_texts = [
        (s / "jobs.yaml").read_text(encoding="utf-8")
        for s in source_dirs
        if (s / "jobs.yaml").is_file()
    ]
    if not raw_texts:
        return

    try:
        docs = [yaml.safe_load(txt) for txt in raw_texts]
    except yaml.YAMLError:
        return

    all_sectors: set[int] = set()
    all_topos: list[str] = []
    max_r = 0
    max_s = 0
    found_explicit_reduce = False

    for doc in docs:
        if not isinstance(doc, dict):
            continue
        for job_entry in doc.get("jobs") or []:
            if not isinstance(job_entry, dict) or "reduce_sectors" not in job_entry:
                continue
            rs = job_entry["reduce_sectors"]
            if not isinstance(rs, dict):
                continue
            for red in rs.get("reduce") or []:
                if not isinstance(red, dict):
                    continue
                found_explicit_reduce = True
                for tname in red.get("topologies") or []:
                    if str(tname) not in all_topos:
                        all_topos.append(str(tname))
                for sec in red.get("sectors") or []:
                    if isinstance(sec, int):
                        all_sectors.add(sec)
                if isinstance(red.get("r"), int):
                    max_r = max(max_r, int(red["r"]))
                if isinstance(red.get("s"), int):
                    max_s = max(max_s, int(red["s"]))

    if merged_targets:
        for topo, idx in merged_targets:
            if topo not in all_topos:
                all_topos.append(topo)
            sec = _sector_mask(idx)
            if sec > 0:
                all_sectors.add(sec)
            max_r = max(max_r, sum(x for x in idx if x > 0))
            max_s = max(max_s, sum(-x for x in idx if x < 0))

    if len(set(raw_texts)) <= 1 and not found_explicit_reduce:
        return

    base_doc = docs[0]
    if not isinstance(base_doc, dict) or not found_explicit_reduce:
        return

    # Only rewrite if multiple distinct jobs.yaml files were pooled or target envelope grew beyond base_doc
    needs_rewrite = len(set(raw_texts)) > 1
    for job_entry in base_doc.get("jobs") or []:
        if not isinstance(job_entry, dict) or "reduce_sectors" not in job_entry:
            continue
        rs = job_entry["reduce_sectors"]
        if not isinstance(rs, dict) or not isinstance(rs.get("reduce"), list):
            continue
        base_secs: set[int] = set()
        base_r = 0
        base_s = 0
        for red in rs["reduce"]:
            if isinstance(red, dict):
                base_secs.update(s for s in (red.get("sectors") or []) if isinstance(s, int))
                base_r = max(base_r, int(red.get("r", 0) or 0))
                base_s = max(base_s, int(red.get("s", 0) or 0))
        if not all_sectors.issubset(base_secs) or max_r > base_r or max_s > base_s:
            needs_rewrite = True
        if needs_rewrite:
            new_red: dict[str, Any] = {}
            if all_topos:
                new_red["topologies"] = all_topos
            if all_sectors:
                new_red["sectors"] = sorted(all_sectors)
            new_red["r"] = max(1, max_r)
            new_red["s"] = max(0, max_s)
            rs["reduce"] = [new_red]

    if needs_rewrite:
        dst_jobs_yaml.write_text(yaml.safe_dump(base_doc, sort_keys=False), encoding="utf-8")


def pool_unique_kira_families(
    family_dirs: Sequence[str | Path],
    pooled_root: str | Path,
) -> dict[str, Any]:
    """Deduplicate identical `{topo, masses}` Kira family directories and merge `myintegrals`.

    Groups caller `family_dirs` by canonical key:
    `(family_folder_name, integralfamilies_sha256, kinematics_sha256)`,
    writes the sorted union of `myintegrals` target tuples into `pooled_root / <family_name>`,
    and returns `directory_map` mapping every input family directory to its pooled directory.
    """
    out_root = Path(pooled_root).resolve()
    out_root.mkdir(parents=True, exist_ok=True)

    groups: dict[tuple[str, str, str], list[tuple[str, Path]]] = {}
    for raw_dir in family_dirs:
        caller_key = str(raw_dir)
        fdir = Path(raw_dir).resolve()
        if not fdir.is_dir():
            raise ValueError(f"Kira family directory does not exist: {raw_dir}")
        ifam = fdir / "config/integralfamilies.yaml"
        kin = fdir / "config/kinematics.yaml"
        myint = fdir / "myintegrals"
        if not ifam.is_file() or not kin.is_file() or not myint.is_file():
            raise ValueError(
                f"Kira family directory missing required config/integralfamilies.yaml, "
                f"config/kinematics.yaml, or myintegrals: {fdir}"
            )
        ifam_canon = (fdir / "config/integralfamilies.yaml.abiss_orig") if (fdir / "config/integralfamilies.yaml.abiss_orig").is_file() else ifam
        kin_canon = (fdir / "config/kinematics.yaml.abiss_orig") if (fdir / "config/kinematics.yaml.abiss_orig").is_file() else kin
        ckey = (
            fdir.name,
            _normalized_file_sha256(ifam_canon),
            _normalized_file_sha256(kin_canon),
        )
        groups.setdefault(ckey, []).append((caller_key, fdir))

    used_names: set[str] = set()
    directory_map: dict[str, str] = {}
    resolved_directory_map: dict[str, str] = {}
    pooled_families: list[dict[str, Any]] = []

    for (folder_name, ifam_sha, kin_sha), members in groups.items():
        if folder_name not in used_names:
            pooled_name = folder_name
        else:
            digest = _sha256_bytes(f"{folder_name}:{ifam_sha}:{kin_sha}".encode("utf-8"))[:8]
            pooled_name = f"{folder_name}__{digest}"
        used_names.add(pooled_name)

        pooled_dir = out_root / pooled_name
        if pooled_dir.exists():
            shutil.rmtree(pooled_dir)
        source_paths = [p for _, p in members]
        _copy_tree_clean(source_paths[0], pooled_dir)

        union_targets: set[tuple[str, tuple[int, ...]]] = set()
        per_source_counts: dict[str, int] = {}
        for _, spath in members:
            parsed = parse_kira_myintegrals((spath / "myintegrals").read_text(encoding="utf-8", errors="replace"))
            per_source_counts[str(spath)] = len(parsed)
            union_targets.update(parsed)

        sorted_targets = parse_kira_myintegrals(format_kira_myintegrals(union_targets))
        (pooled_dir / "myintegrals").write_text(format_kira_myintegrals(sorted_targets), encoding="utf-8")
        _merge_jobs_yaml_envelopes(source_paths, sorted_targets, pooled_dir / "jobs.yaml")

        for caller_str, spath in members:
            directory_map[caller_str] = str(pooled_dir)
            resolved_directory_map[str(spath)] = str(pooled_dir)

        pooled_families.append(
            {
                "family_name": pooled_name,
                "folder_name": folder_name,
                "pooled_dir": str(pooled_dir),
                "canonical_key": {
                    "family_folder_name": folder_name,
                    "integralfamilies_sha256": ifam_sha,
                    "kinematics_sha256": kin_sha,
                },
                "source_dirs": [str(p) for p in source_paths],
                "source_count": len(source_paths),
                "per_source_target_counts": per_source_counts,
                "merged_target_count": len(sorted_targets),
                "myintegrals_sha256": _exact_file_sha256(pooled_dir / "myintegrals"),
            }
        )

    manifest = {
        "schema": 1,
        "created_at": _utc_now(),
        "pooled_root": str(out_root),
        "input_family_count": len(family_dirs),
        "unique_family_count": len(pooled_families),
        "duplicate_families_eliminated": len(family_dirs) - len(pooled_families),
        "directory_map": directory_map,
        "resolved_directory_map": resolved_directory_map,
        "pooled_families": pooled_families,
    }
    atomic_json(out_root / "kira_pool_manifest.json", manifest)
    return manifest


def _builtin_scan_kira_family(fam_dir: Path) -> dict[str, Any]:
    """Fast zero-dependency bitmask & combinatorial IBP seed scanner for one Kira family."""
    ifam_path = fam_dir / "config/integralfamilies.yaml"
    kin_path = fam_dir / "config/kinematics.yaml"
    myint_path = fam_dir / "myintegrals"
    jobs_path = fam_dir / "jobs.yaml"

    topo_name = fam_dir.name.split("_", 1)[0]
    propagator_count = 0
    loop_count = 1
    if ifam_path.is_file():
        try:
            ifam_doc = yaml.safe_load(ifam_path.read_text(encoding="utf-8", errors="replace")) or {}
            fams = ifam_doc.get("integralfamilies") or []
            if fams and isinstance(fams[0], dict):
                topo_name = str(fams[0].get("name") or topo_name)
                props = fams[0].get("propagators") or []
                propagator_count = len(props)
                lmom = fams[0].get("loop_momenta") or []
                if lmom:
                    loop_count = len(lmom)
        except yaml.YAMLError:
            pass

    scale_count = 0
    if kin_path.is_file():
        try:
            kin_doc = yaml.safe_load(kin_path.read_text(encoding="utf-8", errors="replace")) or {}
            kin_block = kin_doc.get("kinematics") if isinstance(kin_doc, dict) else None
            if isinstance(kin_block, dict):
                invs = kin_block.get("kinematic_invariants") or []
                scale_count = len(invs)
        except yaml.YAMLError:
            pass

    targets = (
        parse_kira_myintegrals(myint_path.read_text(encoding="utf-8", errors="replace"))
        if myint_path.is_file()
        else []
    )
    if propagator_count == 0 and targets:
        propagator_count = len(targets[0][1])

    jobs_max_r = 0
    jobs_max_s = 0
    jobs_sectors: list[int] = []
    if jobs_path.is_file():
        try:
            jdoc = yaml.safe_load(jobs_path.read_text(encoding="utf-8", errors="replace")) or {}
            for jentry in (jdoc.get("jobs") or []) if isinstance(jdoc, dict) else []:
                if isinstance(jentry, dict) and isinstance(jentry.get("reduce_sectors"), dict):
                    for red in jentry["reduce_sectors"].get("reduce") or []:
                        if isinstance(red, dict):
                            if isinstance(red.get("r"), int):
                                jobs_max_r = max(jobs_max_r, int(red["r"]))
                            if isinstance(red.get("s"), int):
                                jobs_max_s = max(jobs_max_s, int(red["s"]))
                            for sec in red.get("sectors") or []:
                                if isinstance(sec, int) and sec > 0:
                                    jobs_sectors.append(sec)
        except yaml.YAMLError:
            pass

    target_sectors = sorted({sec for _, idx in targets if (sec := _sector_mask(idx)) > 0})
    active_sectors = target_sectors if target_sectors else sorted(set(jobs_sectors))

    max_r = max((sum(x for x in idx if x > 0) for _, idx in targets), default=jobs_max_r)
    max_dots = max(
        (max(0, sum(x for x in idx if x > 0) - _sector_mask(idx).bit_count()) for _, idx in targets),
        default=0,
    )
    max_s = max((sum(-x for x in idx if x < 0) for _, idx in targets), default=jobs_max_s)

    if jobs_max_r > 0 and active_sectors:
        max_t = max(sec.bit_count() for sec in active_sectors)
        max_dots = max(max_dots, max(0, jobs_max_r - max_t))
    if jobs_max_s > max_s:
        max_s = jobs_max_s

    # Compute combinatorial IBP seed estimate over the downward subsector closure
    estimated_seeds = 0
    closure_sector_count = 0
    eff_props = max(propagator_count, max((sec.bit_length() for sec in active_sectors), default=1))

    if active_sectors:
        max_bits = max(sec.bit_count() for sec in active_sectors)
        if max_bits <= 14:
            closure_masks: set[int] = set()
            for sec in active_sectors:
                sub = sec
                while sub > 0:
                    if sub in closure_masks:
                        pass
                    else:
                        closure_masks.add(sub)
                    sub = (sub - 1) & sec
            closure_sector_count = len(closure_masks)
            for sub in closure_masks:
                t_sub = sub.bit_count()
                num_slots = max(1, eff_props - t_sub)
                dot_ways = math.comb(t_sub + max_dots, max_dots)
                sp_ways = math.comb(num_slots + max_s, max_s)
                estimated_seeds += dot_ways * sp_ways
        else:
            # Analytical upper envelope when propagator count > 14
            closure_sector_count = (1 << max_bits) - 1
            for t_sub in range(1, max_bits + 1):
                num_slots = max(1, eff_props - t_sub)
                estimated_seeds += (
                    math.comb(max_bits, t_sub)
                    * math.comb(t_sub + max_dots, max_dots)
                    * math.comb(num_slots + max_s, max_s)
                )
    elif targets:
        estimated_seeds = len(targets)

    return {
        "family_name": fam_dir.name,
        "topology_name": topo_name,
        "loop_count": loop_count,
        "propagator_count": propagator_count,
        "scale_count": scale_count,
        "target_count": len(targets),
        "active_sector_count": len(active_sectors),
        "active_sectors": active_sectors,
        "closure_sector_count": closure_sector_count,
        "max_r": max_r,
        "max_dots": max_dots,
        "max_s": max_s,
        "estimated_seeds": int(estimated_seeds),
        "scanner": "builtin_bitmask",
    }


def scan_kira_family_complexity(
    family_dir: str | Path,
    *,
    minimizer_fn: Callable[[Path], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Scan one Kira family directory, integrating `kira_minimizer` envelope/manifest cleanly."""
    fdir = Path(family_dir).resolve()
    base = _builtin_scan_kira_family(fdir)

    ext_info: dict[str, Any] | None = None
    if minimizer_fn is not None:
        res = minimizer_fn(fdir)
        if isinstance(res, dict):
            ext_info = res
            base["scanner"] = "custom_minimizer_fn"
    else:
        manifest_path = fdir / "kira_minimizer_manifest.json"
        if manifest_path.is_file():
            try:
                mdata = read_json(manifest_path)
                if isinstance(mdata, dict):
                    env_dict = mdata.get("envelope") if isinstance(mdata.get("envelope"), dict) else {}
                    closure_dict = mdata.get("closure_loop") if isinstance(mdata.get("closure_loop"), dict) else {}
                    seed_est = (
                        closure_dict.get("final_seed_estimate")
                        if isinstance(closure_dict.get("final_seed_estimate"), int)
                        else env_dict.get("minimal_seed_estimate", mdata.get("estimated_seeds"))
                    )
                    act_blocks = env_dict.get("active_sector_blocks")
                    ext_info = {
                        "propagator_count": mdata.get("propagator_count", env_dict.get("propagator_count")),
                        "target_count": env_dict.get("total_targets", mdata.get("target_count")),
                        "active_sector_count": len(act_blocks) if isinstance(act_blocks, list) else mdata.get("active_sector_count"),
                        "estimated_seeds": seed_est,
                    }
                    base["scanner"] = "kira_minimizer_manifest"
            except Exception:
                ext_info = None
        if ext_info is None and (fdir / "myintegrals").is_file() and base["propagator_count"] >= 1:
            try:
                from . import kira_minimizer as _km

                envelope = _km.compute_minimal_sector_envelope(
                    fdir / "myintegrals",
                    topology=base["topology_name"],
                    propagator_count=base["propagator_count"],
                )
                seed_est = int(envelope.minimal_seed_estimate)
                # Also honor larger explicit (sectors, r, s) blocks already present in jobs.yaml
                jobs_path = fdir / "jobs.yaml"
                if jobs_path.is_file():
                    jdoc = yaml.safe_load(jobs_path.read_text(encoding="utf-8", errors="replace")) or {}
                    jblocks: list[dict[str, Any]] = []
                    for jentry in (jdoc.get("jobs") or []) if isinstance(jdoc, dict) else []:
                        if isinstance(jentry, dict) and isinstance(jentry.get("reduce_sectors"), dict):
                            for red in jentry["reduce_sectors"].get("reduce") or []:
                                if isinstance(red, dict) and red.get("sectors") and "r" in red and "s" in red:
                                    jblocks.append(red)
                    if jblocks:
                        seed_est = max(
                            seed_est,
                            int(_km.estimate_kira_seed_count(base["propagator_count"], jblocks)),
                        )
                ext_info = {
                    "propagator_count": int(envelope.propagator_count),
                    "target_count": int(envelope.total_targets),
                    "active_sector_count": len(envelope.active_sector_blocks),
                    "active_sectors": [int(b.sector_id) for b in envelope.active_sector_blocks],
                    "estimated_seeds": seed_est,
                }
                base["scanner"] = "kira_minimizer.compute_minimal_sector_envelope"
            except Exception:
                ext_info = None

    if isinstance(ext_info, dict):
        for key in ("propagator_count", "scale_count", "target_count", "active_sector_count", "estimated_seeds"):
            val = ext_info.get(key)
            if isinstance(val, int) and not isinstance(val, bool) and val >= 0:
                base[key] = val
        if isinstance(ext_info.get("active_sectors"), list):
            base["active_sectors"] = list(ext_info["active_sectors"])

    return base


def _discover_kira_family_dirs(kira_run_root: Path) -> list[Path]:
    if not kira_run_root.is_dir():
        raise ValueError(f"Kira run root directory does not exist: {kira_run_root}")

    def _is_fam(d: Path) -> bool:
        return (
            d.is_dir()
            and not d.name.startswith(".")
            and d.name != "master_integrals"
            and any((d / req).is_file() for req in ("myintegrals", "jobs.yaml", "config/integralfamilies.yaml"))
        )

    direct = [d for d in sorted(kira_run_root.iterdir()) if _is_fam(d)]
    if direct:
        return direct
    nested = kira_run_root / "kira_run"
    if nested.is_dir():
        return [d for d in sorted(nested.iterdir()) if _is_fam(d)]
    return []


def is_kira_family_checkpoint_valid(family_dir: str | Path) -> tuple[bool, dict[str, Any] | None]:
    """Verify `<fam_dir>/completion.json` + non-empty `results/*/kira_myintegrals.m` + input SHA-256."""
    fdir = Path(family_dir).resolve()
    comp_path = fdir / "completion.json"
    if not comp_path.is_file():
        return False, None
    try:
        comp = read_json(comp_path)
    except Exception:
        return False, None
    if not isinstance(comp, dict) or comp.get("passed") is not True:
        return False, None

    cur_myint_sha = _exact_file_sha256(fdir / "myintegrals")
    cur_jobs_sha = _exact_file_sha256(fdir / "jobs.yaml")
    if comp.get("myintegrals_sha256") != cur_myint_sha or comp.get("jobs_yaml_sha256") != cur_jobs_sha:
        return False, None

    exports = [
        p
        for p in sorted(fdir.glob("results/*/kira_myintegrals.m"))
        if p.is_file() and p.stat().st_size > 0
    ]
    if not exports:
        return False, None
    return True, comp


def build_kira_sharded_plan(
    kira_run_root: str | Path,
    *,
    available_cpus: int = 256,
    minimizer_fn: Callable[[Path], dict[str, Any]] | None = None,
    plan_output_path: str | Path | None = None,
) -> dict[str, Any]:
    """Scan all Kira family directories under `kira_run_root` and write `kira_plan.json`."""
    root_path = Path(kira_run_root).resolve()
    eff_cpus = max(1, int(available_cpus))
    fam_dirs = _discover_kira_family_dirs(root_path)

    families: list[dict[str, Any]] = []
    for fdir in fam_dirs:
        metrics = scan_kira_family_complexity(fdir, minimizer_fn=minimizer_fn)
        tier_obj: KiraFamilyTier = classify_kira_family_tier(
            estimated_seeds=metrics["estimated_seeds"],
            scale_count=metrics["scale_count"],
            propagator_count=metrics["propagator_count"],
            available_cpus=eff_cpus,
        )
        ckpt_valid, _ = is_kira_family_checkpoint_valid(fdir)
        families.append(
            {
                "family_name": fdir.name,
                "topology_name": metrics["topology_name"],
                "family_dir": str(fdir),
                "propagator_count": metrics["propagator_count"],
                "scale_count": metrics["scale_count"],
                "target_count": metrics["target_count"],
                "active_sector_count": metrics["active_sector_count"],
                "active_sectors": metrics["active_sectors"],
                "closure_sector_count": metrics["closure_sector_count"],
                "max_r": metrics["max_r"],
                "max_dots": metrics["max_dots"],
                "max_s": metrics["max_s"],
                "estimated_seeds": metrics["estimated_seeds"],
                "scanner": metrics["scanner"],
                "tier": tier_obj.tier,
                "parallel_threads": tier_obj.parallel_threads,
                "max_concurrent_families": tier_obj.max_concurrent_families,
                "estimated_mem_gib": tier_obj.estimated_mem_gib,
                "timeout_seconds": tier_obj.timeout_seconds,
                "checkpoint_path": str(fdir / "completion.json"),
                "has_kira_db": (fdir / "results/kira.db").is_file(),
                "already_completed": ckpt_valid,
                "myintegrals_sha256": _exact_file_sha256(fdir / "myintegrals"),
                "jobs_yaml_sha256": _exact_file_sha256(fdir / "jobs.yaml"),
            }
        )

    # Longest-job-first ordering: L -> M -> S, then descending estimated_seeds, then family_name
    families.sort(
        key=lambda item: (
            _TIER_ORDER.get(item["tier"], 99),
            -int(item["estimated_seeds"]),
            item["family_name"],
        )
    )

    tier_counts = {"L": 0, "M": 0, "S": 0}
    for item in families:
        if item["tier"] in tier_counts:
            tier_counts[item["tier"]] += 1

    out_file = Path(plan_output_path).resolve() if plan_output_path is not None else (root_path / "kira_plan.json")
    out_file.parent.mkdir(parents=True, exist_ok=True)
    plan = {
        "schema": 1,
        "created_at": _utc_now(),
        "kira_run_root": str(root_path),
        "plan_path": str(out_file),
        "available_cpus": eff_cpus,
        "family_count": len(families),
        "completed_family_count": sum(1 for f in families if f["already_completed"]),
        "total_targets": sum(int(f["target_count"]) for f in families),
        "total_estimated_seeds": sum(int(f["estimated_seeds"]) for f in families),
        "tier_counts": tier_counts,
        "scheduling_order": "L -> M -> S",
        "families": families,
    }
    atomic_json(out_file, plan)
    return plan


def ensure_kira_conditional_resume(jobs_yaml_path: str | Path) -> bool:
    """Enable `conditional: true` inside `reduce_sectors` of `jobs.yaml` for SQLite resume.

    Preserves existing formatting/comments whenever possible and verifies valid YAML.
    Returns `True` if `conditional: true` is active after this call.
    """
    jpath = Path(jobs_yaml_path).resolve()
    if not jpath.is_file():
        return False

    original = jpath.read_text(encoding="utf-8")
    try:
        parsed = yaml.safe_load(original)
    except yaml.YAMLError:
        return False

    if not isinstance(parsed, dict) or not isinstance(parsed.get("jobs"), list):
        return False

    already_true = True
    has_reduce_sectors = False
    for entry in parsed["jobs"]:
        if isinstance(entry, dict) and isinstance(entry.get("reduce_sectors"), dict):
            has_reduce_sectors = True
            if entry["reduce_sectors"].get("conditional") is not True:
                already_true = False
    if not has_reduce_sectors:
        return False
    if already_true:
        return True

    lines = original.splitlines(keepends=True)
    new_lines: list[str] = []
    idx = 0
    inserted = False
    while idx < len(lines):
        line = lines[idx]
        m_cond = _CONDITIONAL_LINE_RE.match(line.rstrip("\r\n"))
        if m_cond:
            nl = "\n" if line.endswith("\n") else ""
            new_lines.append(f"{m_cond.group(1)}true{m_cond.group(2)}{nl}")
            inserted = True
            idx += 1
            continue

        m_hdr = _REDUCE_SECTORS_HEADER_RE.match(line.rstrip("\r\n"))
        new_lines.append(line)
        if m_hdr:
            # Determine indentation of child keys under reduce_sectors:
            child_indent = " " * (len(m_hdr.group(1)) + 2)
            for look_idx in range(idx + 1, len(lines)):
                cand = lines[look_idx].rstrip("\r\n")
                stripped = cand.lstrip(" ")
                if not stripped or stripped.startswith("#"):
                    continue
                lead = len(cand) - len(stripped)
                if lead > len(m_hdr.group(1)):
                    child_indent = " " * lead
                break
            # Check if conditional already appears in this block
            block_has_cond = False
            for look_idx in range(idx + 1, len(lines)):
                cand = lines[look_idx].rstrip("\r\n")
                stripped = cand.lstrip(" ")
                if not stripped or stripped.startswith("#"):
                    continue
                lead = len(cand) - len(stripped)
                if lead <= len(m_hdr.group(1)):
                    break
                if _CONDITIONAL_LINE_RE.match(cand):
                    block_has_cond = True
                    break
            if not block_has_cond:
                new_lines.append(f"{child_indent}conditional: true\n")
                inserted = True
        idx += 1

    candidate_text = "".join(new_lines)
    if inserted:
        try:
            verify_doc = yaml.safe_load(candidate_text)
            ok = isinstance(verify_doc, dict) and all(
                entry["reduce_sectors"].get("conditional") is True
                for entry in (verify_doc.get("jobs") or [])
                if isinstance(entry, dict) and isinstance(entry.get("reduce_sectors"), dict)
            )
            if ok:
                jpath.write_text(candidate_text, encoding="utf-8")
                return True
        except yaml.YAMLError:
            pass

    # Fallback structured dump if jobs.yaml used inline flow mapping for reduce_sectors
    for entry in parsed["jobs"]:
        if isinstance(entry, dict) and isinstance(entry.get("reduce_sectors"), dict):
            entry["reduce_sectors"]["conditional"] = True
    jpath.write_text(yaml.safe_dump(parsed, sort_keys=False), encoding="utf-8")
    return True


def _hydrate_from_previous_attempt(
    fam_dir: Path,
    prev_kira_root: Path | None,
    *,
    clean_retry: bool,
) -> str | None:
    """Carry over verified `completion.json`+`results/` or partial `results/kira.db` across relocated retries."""
    if clean_retry or prev_kira_root is None or not prev_kira_root.is_dir():
        return None
    prev_fam = prev_kira_root / fam_dir.name
    if not prev_fam.is_dir():
        nested = prev_kira_root / "work/kira_run" / fam_dir.name
        prev_fam = nested if nested.is_dir() else prev_fam
    if not prev_fam.is_dir() or prev_fam.resolve() == fam_dir.resolve():
        return None

    # 1. Completed family in previous attempt with identical myintegrals + jobs.yaml
    prev_valid, _ = is_kira_family_checkpoint_valid(prev_fam)
    if (
        prev_valid
        and _exact_file_sha256(prev_fam / "myintegrals") == _exact_file_sha256(fam_dir / "myintegrals")
        and _exact_file_sha256(prev_fam / "jobs.yaml") == _exact_file_sha256(fam_dir / "jobs.yaml")
    ):
        if (fam_dir / "results").exists():
            shutil.rmtree(fam_dir / "results", ignore_errors=True)
        shutil.copytree(prev_fam / "results", fam_dir / "results")
        shutil.copyfile(prev_fam / "completion.json", fam_dir / "completion.json")
        return "completed_family"

    # 2. Interrupted family with Kira SQLite checkpoint `results/kira.db`
    prev_db = prev_fam / "results/kira.db"
    cur_db = fam_dir / "results/kira.db"
    if (
        prev_db.is_file()
        and not cur_db.exists()
        and _exact_file_sha256(prev_fam / "myintegrals") == _exact_file_sha256(fam_dir / "myintegrals")
    ):
        cur_db.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(prev_db, cur_db)
        if (prev_fam / "sectormappings").is_dir() and not (fam_dir / "sectormappings").exists():
            shutil.copytree(prev_fam / "sectormappings", fam_dir / "sectormappings")
        return "kira_sqlite_db"
    return None


def _default_kira_subprocess_runner(
    argv: list[str],
    cwd: Path,
    env: dict[str, str],
    timeout_seconds: int,
    label: str,
) -> dict[str, Any]:
    stdout_path = cwd / f"{label}.stdout.log"
    stderr_path = cwd / f"{label}.stderr.log"
    t0 = time.monotonic()
    with stdout_path.open("w", encoding="utf-8") as out_f, stderr_path.open("w", encoding="utf-8") as err_f:
        proc = subprocess.run(
            argv,
            cwd=str(cwd),
            env=env,
            stdout=out_f,
            stderr=err_f,
            text=True,
            timeout=timeout_seconds,
            check=False,
        )
    elapsed = round(time.monotonic() - t0, 6)
    if proc.returncode != 0:
        raise RuntimeError(f"{label} failed with exit code {proc.returncode} in {cwd}")
    return {
        "label": label,
        "argv": argv,
        "cwd": str(cwd),
        "exit_code": proc.returncode,
        "elapsed_seconds": elapsed,
        "stdout": str(stdout_path),
        "stderr": str(stderr_path),
    }


def execute_sharded_kira_plan(
    plan_or_root: dict[str, Any] | str | Path,
    *,
    kira_bin: str | Path = "/opt/hep/kira3/bin/kira",
    fermat_bin: str | Path | None = None,
    base_env: dict[str, str] | None = None,
    available_cpus: int = 256,
    guard: ResourceGuard | None = None,
    family_executor: Callable[[Path, dict[str, Any]], Any] | None = None,
    command_runner: Callable[[list[str], Path, dict[str, str], int, str], Any] | None = None,
    previous_kira_run_root: str | Path | None = None,
    clean_retry: bool = False,
    prune_scratch: bool = True,
    poll_interval_seconds: float = 0.02,
    max_guard_wait_seconds: float = 3600.0,
    stop_on_failure: bool = False,
    strategy_overrides: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Execute a sharded Kira plan (`L -> M -> S`) with `<1ms` checkpoint skip, SQLite resume, and ResourceGuard."""
    started_mono = time.monotonic()
    started_at = _utc_now()
    eff_cpus = max(1, int(available_cpus))

    if isinstance(plan_or_root, dict):
        plan = dict(plan_or_root)
        kira_root = Path(plan.get("kira_run_root", ".")).resolve()
    else:
        target_path = Path(plan_or_root).resolve()
        if target_path.is_file():
            plan = read_json(target_path)
            kira_root = Path(plan.get("kira_run_root", target_path.parent)).resolve()
        elif (target_path / "kira_plan.json").is_file():
            plan = read_json(target_path / "kira_plan.json")
            kira_root = target_path
        else:
            plan = build_kira_sharded_plan(target_path, available_cpus=eff_cpus)
            kira_root = target_path

    prev_root: Path | None = None
    if previous_kira_run_root is not None:
        prev_root = Path(previous_kira_run_root).resolve()
    elif os.environ.get("HEP_KIRA_PREVIOUS_OUTPUT"):
        prev_root = Path(os.environ["HEP_KIRA_PREVIOUS_OUTPUT"]).resolve()

    max_parallel_cap: int | None = None
    if isinstance(strategy_overrides, dict) and isinstance(strategy_overrides.get("max_parallel_per_family"), int):
        max_parallel_cap = max(1, int(strategy_overrides["max_parallel_per_family"]))

    ordered_families = sorted(
        [dict(item) for item in plan.get("families", [])],
        key=lambda item: (
            _TIER_ORDER.get(str(item.get("tier", "M")), 99),
            -int(item.get("estimated_seeds", 0)),
            str(item.get("family_name", "")),
        ),
    )

    reused_completed_families = 0
    executed_families = 0
    reclaimed_bytes_total = 0
    guard_throttle_events: list[dict[str, Any]] = []
    family_results: dict[str, dict[str, Any]] = {}
    pending_queue: list[dict[str, Any]] = []

    # Fast upfront checkpoint pass (< 1 ms per completed family)
    for item in ordered_families:
        fdir = Path(item["family_dir"]).resolve()
        fname = item["family_name"]
        t_check = time.monotonic()

        if clean_retry:
            if (fdir / "completion.json").exists():
                (fdir / "completion.json").unlink(missing_ok=True)
            if (fdir / "results").exists():
                shutil.rmtree(fdir / "results", ignore_errors=True)
            prune_kira_family_scratch(fdir, require_verified_export=False)
        else:
            _hydrate_from_previous_attempt(fdir, prev_root, clean_retry=False)
            valid, comp = is_kira_family_checkpoint_valid(fdir)
            if valid and comp is not None:
                skip_elapsed = round(time.monotonic() - t_check, 6)
                reused_completed_families += 1
                family_results[fname] = {
                    "family_name": fname,
                    "family_dir": str(fdir),
                    "tier": item["tier"],
                    "passed": True,
                    "skipped_via_checkpoint": True,
                    "resumed_from_kira_db": False,
                    "elapsed_seconds": skip_elapsed,
                    "checkpoint_path": str(fdir / "completion.json"),
                    "rule_files": [str(fdir / r) for r in comp.get("rule_files", [])],
                    "reclaimed_bytes": 0,
                }
                continue

        pending_queue.append(item)

    def _run_one_family(item: dict[str, Any]) -> dict[str, Any]:
        fdir = Path(item["family_dir"]).resolve()
        fname = item["family_name"]
        t0 = time.monotonic()
        threads = max(1, min(int(item["parallel_threads"]), eff_cpus))
        if max_parallel_cap is not None:
            threads = max(1, min(threads, max_parallel_cap))
        timeout_sec = max(1, int(item["timeout_seconds"]))

        had_kira_db = not clean_retry and (fdir / "results/kira.db").is_file()
        conditional_enabled = False
        if had_kira_db:
            conditional_enabled = ensure_kira_conditional_resume(fdir / "jobs.yaml")

        env = dict(os.environ if base_env is None else base_env)
        env.update(
            OMP_NUM_THREADS="1",
            MKL_NUM_THREADS="1",
            OPENBLAS_NUM_THREADS="1",
            MPS_JOBS="1",
        )
        if fermat_bin is not None:
            env["FERMATPATH"] = str(fermat_bin)
        tmp_dir = fdir / "tmp"
        tmp_dir.mkdir(parents=True, exist_ok=True)
        env["TMPDIR"] = str(tmp_dir)
        env["TMP"] = str(tmp_dir)
        env["TEMP"] = str(tmp_dir)

        exec_plan = {
            **item,
            "effective_parallel_threads": threads,
            "resumed_from_kira_db": had_kira_db,
            "conditional_enabled": conditional_enabled,
        }

        runner_fn = command_runner or _default_kira_subprocess_runner
        exec_records: list[Any] = []
        if family_executor is not None:
            res = family_executor(fdir, exec_plan)
            if res is not None:
                exec_records.append(res)
        else:
            kira_exe = str(kira_bin)
            rec_red = runner_fn(
                [kira_exe, f"--parallel={threads}", "jobs.yaml"],
                fdir,
                env,
                timeout_sec,
                f"kira_reduce_{fname}",
            )
            exec_records.append(rec_red)
            if (fdir / "export.yaml").is_file():
                rec_exp = runner_fn(
                    [kira_exe, f"--parallel={threads}", "export.yaml"],
                    fdir,
                    env,
                    timeout_sec,
                    f"kira_export_{fname}",
                )
                exec_records.append(rec_exp)

        exports = [
            p
            for p in sorted(fdir.glob("results/*/kira_myintegrals.m"))
            if p.is_file() and p.stat().st_size > 0
        ]
        if not exports:
            raise RuntimeError(
                f"Kira family '{fname}' did not produce non-empty results/*/kira_myintegrals.m"
            )

        elapsed = round(time.monotonic() - t0, 6)
        comp_payload = {
            "schema": 1,
            "passed": True,
            "family_name": fname,
            "tier": item["tier"],
            "parallel_threads": threads,
            "resumed_from_kira_db": had_kira_db,
            "conditional_enabled": conditional_enabled,
            "myintegrals_sha256": _exact_file_sha256(fdir / "myintegrals"),
            "jobs_yaml_sha256": _exact_file_sha256(fdir / "jobs.yaml"),
            "rule_files": [str(p.relative_to(fdir)) for p in exports],
            "completed_at": _utc_now(),
            "elapsed_seconds": elapsed,
        }
        atomic_json(fdir / "completion.json", comp_payload)

        prune_info = {"reclaimed_bytes": 0, "removed": []}
        if prune_scratch:
            prune_info = prune_kira_family_scratch(fdir, require_verified_export=True)

        return {
            "family_name": fname,
            "family_dir": str(fdir),
            "tier": item["tier"],
            "passed": True,
            "skipped_via_checkpoint": False,
            "resumed_from_kira_db": had_kira_db,
            "conditional_enabled": conditional_enabled,
            "parallel_threads": threads,
            "elapsed_seconds": elapsed,
            "checkpoint_path": str(fdir / "completion.json"),
            "rule_files": [str(p) for p in exports],
            "reclaimed_bytes": int(prune_info["reclaimed_bytes"]),
            "pruned_dirs": list(prune_info["removed"]),
            "executions": exec_records,
        }

    if pending_queue:
        max_workers = max(1, min(len(pending_queue), 32, eff_cpus))
        in_flight: dict[Future[dict[str, Any]], dict[str, Any]] = {}
        wait_started_when_idle: float | None = None

        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            while pending_queue or in_flight:
                in_flight_threads = sum(
                    max(1, min(int(it["parallel_threads"]), eff_cpus)) for it in in_flight.values()
                )
                in_flight_mem_gib = sum(float(it["estimated_mem_gib"]) for it in in_flight.values())
                in_flight_tiers = Counter(str(it["tier"]) for it in in_flight.values())

                dispatched_any = False
                remaining_pending: list[dict[str, Any]] = []
                for idx_item, cand in enumerate(pending_queue):
                    tier_code = str(cand["tier"])
                    cand_threads = max(1, min(int(cand["parallel_threads"]), eff_cpus))
                    if max_parallel_cap is not None:
                        cand_threads = max(1, min(cand_threads, max_parallel_cap))
                    max_conc = max(1, int(cand["max_concurrent_families"]))

                    if in_flight_tiers[tier_code] >= max_conc:
                        remaining_pending.append(cand)
                        continue
                    if in_flight and (in_flight_threads + cand_threads > eff_cpus):
                        remaining_pending.append(cand)
                        continue

                    if guard is not None:
                        tier_obj = KiraFamilyTier(
                            tier=tier_code,  # type: ignore[arg-type]
                            parallel_threads=cand_threads,
                            max_concurrent_families=max_conc,
                            estimated_mem_gib=float(cand["estimated_mem_gib"]),
                            timeout_seconds=int(cand["timeout_seconds"]),
                            estimated_seeds=int(cand.get("estimated_seeds", 0)),
                            scale_count=int(cand.get("scale_count", 0)),
                            propagator_count=int(cand.get("propagator_count", 0)),
                        )
                        admitted, snap, deny_reason = guard.can_admit_kira_family(
                            tier_obj,
                            in_flight_mem_gib=in_flight_mem_gib,
                        )
                        if not admitted:
                            if (
                                not guard_throttle_events
                                or guard_throttle_events[-1].get("reason") != deny_reason
                                or guard_throttle_events[-1].get("family_name") != cand["family_name"]
                            ):
                                guard_throttle_events.append(
                                    {
                                        "at": _utc_now(),
                                        "family_name": cand["family_name"],
                                        "tier": tier_code,
                                        "in_flight_mem_gib": round(in_flight_mem_gib, 3),
                                        "mem_available_gib": snap.mem_available_gib,
                                        "disk_free_gib": snap.disk_free_gib,
                                        "reason": deny_reason,
                                    }
                                )
                            remaining_pending.append(cand)
                            continue

                    fut = pool.submit(_run_one_family, cand)
                    in_flight[fut] = cand
                    in_flight_threads += cand_threads
                    in_flight_mem_gib += float(cand["estimated_mem_gib"])
                    in_flight_tiers[tier_code] += 1
                    dispatched_any = True

                pending_queue = remaining_pending

                if dispatched_any:
                    wait_started_when_idle = None

                if in_flight:
                    done, _ = wait(
                        list(in_flight.keys()),
                        timeout=max(0.005, float(poll_interval_seconds)),
                        return_when=FIRST_COMPLETED,
                    )
                    for fut in done:
                        item = in_flight.pop(fut)
                        fname = item["family_name"]
                        fdir = Path(item["family_dir"]).resolve()
                        executed_families += 1
                        try:
                            res = fut.result()
                            reclaimed_bytes_total += int(res.get("reclaimed_bytes", 0))
                            family_results[fname] = res
                        except Exception as exc:
                            family_results[fname] = {
                                "family_name": fname,
                                "family_dir": str(fdir),
                                "tier": item["tier"],
                                "passed": False,
                                "skipped_via_checkpoint": False,
                                "has_kira_db_for_resume": (fdir / "results/kira.db").is_file(),
                                "error": f"{type(exc).__name__}: {exc}",
                            }
                            if stop_on_failure:
                                for unstarted in pending_queue:
                                    uf = unstarted["family_name"]
                                    family_results[uf] = {
                                        "family_name": uf,
                                        "family_dir": unstarted["family_dir"],
                                        "tier": unstarted["tier"],
                                        "passed": False,
                                        "skipped_via_checkpoint": False,
                                        "aborted_by_stop_on_failure": True,
                                        "error": f"Aborted after failure of {fname}",
                                    }
                                pending_queue.clear()
                elif pending_queue:
                    # Nothing in flight, yet pending_queue could not dispatch (ResourceGuard blocked)
                    if wait_started_when_idle is None:
                        wait_started_when_idle = time.monotonic()
                    waited = time.monotonic() - wait_started_when_idle
                    latest_reason = (
                        guard_throttle_events[-1]["reason"]
                        if guard_throttle_events
                        else "ResourceGuard blocked Kira family admission"
                    )
                    if waited >= float(max_guard_wait_seconds):
                        for blocked_item in pending_queue:
                            bf = blocked_item["family_name"]
                            family_results[bf] = {
                                "family_name": bf,
                                "family_dir": blocked_item["family_dir"],
                                "tier": blocked_item["tier"],
                                "passed": False,
                                "skipped_via_checkpoint": False,
                                "guard_blocked": True,
                                "error": f"ResourceGuard admission blocked: {latest_reason}",
                            }
                        pending_queue.clear()
                        break
                    time.sleep(max(0.005, float(poll_interval_seconds)))

    ordered_results = [
        family_results[item["family_name"]]
        for item in ordered_families
        if item["family_name"] in family_results
    ]
    failed_families = [r["family_name"] for r in ordered_results if not r.get("passed")]
    completed_count = sum(1 for r in ordered_results if r.get("passed"))
    all_rule_files: list[str] = []
    for r in ordered_results:
        if r.get("passed"):
            all_rule_files.extend(r.get("rule_files", []))

    summary = {
        "schema": 1,
        "passed": len(failed_families) == 0 and completed_count == len(ordered_families),
        "started_at": started_at,
        "finished_at": _utc_now(),
        "elapsed_seconds": round(time.monotonic() - started_mono, 6),
        "kira_run_root": str(kira_root),
        "family_count": len(ordered_families),
        "completed_families": completed_count,
        "executed_families": executed_families,
        "reused_completed_families": reused_completed_families,
        "failed_families": failed_families,
        "reclaimed_bytes_total": reclaimed_bytes_total,
        "reclaimed_mib_total": round(reclaimed_bytes_total / (1024.0 * 1024.0), 3),
        "guard_throttle_events": guard_throttle_events,
        "rule_files": all_rule_files,
        "families": ordered_results,
    }
    if kira_root.is_dir():
        atomic_json(kira_root / "kira_sharded_execution_report.json", summary)
    return summary
