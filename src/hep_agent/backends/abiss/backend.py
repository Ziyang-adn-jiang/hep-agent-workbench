"""AbissBackend: thin isolated adapter wrapping read-only Abiss.m + FeynArts-3.12.

All ABISS`*, ABISS`Private`*, ABISS`d, and userIntegral interactions are strictly
confined inside this module and its Wolfram driver scripts. Every emitted artifact
crossing the exit boundary conforms strictly to the backend-agnostic Canonical
Amplitude IR 4-piece contract (canonical_diagrams_manifest.json,
canonical_scalar_interferences/dim{4,6,8}/<subsector_id>.m,
canonical_families.json, canonical_targets.json).
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import signal
import tempfile
import time
from typing import Any

from ...integral_dedup import (
    CanonicalFamilyBundle,
    CanonicalFamilySpec,
    PropagatorDef,
    sanitize_kira_topology_name,
)
from ...paths import Workspace, atomic_json, identifier, read_json
from ...process_spec import ProcessCalculationSpec
from ...runner import JobRunner
from ..base import (
    AmplitudeBackend,
    BornReferenceResult,
    CanonicalIRRoundtripError,
    DiscoveryPartitionResult,
    FamiliesAndTargetsResult,
    ScalarInterferenceResult,
    audit_canonical_m_file,
    extract_canon_ints_from_text,
    extract_symbolic_mass_identifiers,
    sha256_file,
    snapshot_file_hashes,
    verify_topology_closure,
    verify_upstream_immutability,
)

REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_WOLFRAM = Path("/usr/local/bin/WolframKernel")
DEFAULT_LICENSE = Path(os.environ.get("WOLFRAM_LICENSE_PATH", "/etc/wolfram/license_file"))
DEFAULT_OCEANN_ABISS_CANDIDATES = (
    "vendor/OceaNN_Abiss/Abiss/Abiss.m",
    "/opt/hep/oceann_abiss/Abiss/Abiss.m",
)
DEFAULT_LEGACY_ABISS_CANDIDATES = (
    "vendor/Abiss/Abiss.m",
    "/opt/hep/abiss/Abiss.m",
)
DEFAULT_ABISS_CANDIDATES = DEFAULT_OCEANN_ABISS_CANDIDATES + DEFAULT_LEGACY_ABISS_CANDIDATES
DEFAULT_AMFLOW_CANDIDATES = (
    "vendor/amflow2_boundary/AMFlow.m",
    "/opt/hep/amflow2/AMFlow.m",
)
DEFAULT_KIRA_CANDIDATES = (
    "vendor/bin/kira_boundary",
    "/opt/hep/kira3/bin/kira",
)
DEFAULT_FERMAT_CANDIDATES = (
    "vendor/bin/fer64",
    "/opt/hep/fermat/fer64",
)
DEFAULT_STRICT_DESOLVER_CANDIDATES = (
    "fixtures/amflow_bubble/strict_desolver.wl",
)
DEFAULT_ORIGINAL_DESOLVER_CANDIDATES = (
    "/opt/hep/amflow2/diffeq_solver/DESolver.m",
)
DEFAULT_ORIGINAL_CPP_LINK_CANDIDATES = (
    "/opt/hep/amflow2/diffeq_solver/link",
)

SCRIPT_DISCOVER = "fixtures/process_compiler/ws1_discover_and_partition.wls"
SCRIPT_BORN = "fixtures/process_compiler/ws1_born_reference.wls"
SCRIPT_INTERF = "fixtures/process_compiler/ws1_scalar_interferences.wls"
SCRIPT_ROUNDTRIP = "fixtures/process_compiler/ws1_ir_roundtrip_check.wls"
SCRIPT_1L_REGRESS = "fixtures/process_compiler/ws1_1loop_regression.wls"
SCRIPT_COMMON_WL = Path("fixtures/process_compiler/ws1_common.wl")


def _resolve_existing(root: Path, override: str | Path | None, candidates: Sequence[str]) -> Path | None:
    if override is not None:
        p = Path(override)
        p = p if p.is_absolute() else (root / p)
        return p.resolve() if p.is_file() else None
    for cand in candidates:
        p = Path(cand)
        p = p if p.is_absolute() else (root / p)
        if p.is_file():
            return p.resolve()
        repo_p = REPO_ROOT / cand
        if not Path(cand).is_absolute() and repo_p.is_file():
            return repo_p.resolve()
    return None


def _default_cpu_ids(requested: Sequence[int] | None = None, count: int = 1) -> list[int]:
    if requested:
        return [int(c) for c in requested]
    env_spec = os.environ.get("HEP_CPU_IDS", "").strip()
    if env_spec and count > 1:
        parsed = sorted({int(x) for x in env_spec.split(",") if x.strip().isdigit()})
        if parsed:
            return parsed[: max(1, min(count, len(parsed)))]
    if hasattr(os, "sched_getaffinity"):
        avail = sorted(os.sched_getaffinity(0))
        total_cpus = os.cpu_count() or 256
        # If the parent process already received a confined CPU slice from Workflow/JobRunner,
        # keep the full slice instead of pinning every concurrent child onto avail[0].
        if avail and len(avail) < total_cpus:
            return avail
        if 100 in avail and count == 1:
            return [100]
        return avail[: max(1, min(count, len(avail)))]
    return list(range(max(1, count)))


def _copy_tree_no_metadata(src_dir: Path, dst_dir: Path) -> None:
    """Recursively copy files without copystat/chmod/utimensat (Linux seccomp safe)."""
    dst_dir.mkdir(parents=True, exist_ok=True)
    for item in sorted(src_dir.rglob("*")):
        if item.is_symlink():
            continue
        rel = item.relative_to(src_dir)
        target = dst_dir / rel
        if item.is_dir():
            target.mkdir(parents=True, exist_ok=True)
        elif item.is_file():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(item, target)


def _resolve_repo_or_ws_file(root: Path, rel_or_abs: str | Path) -> Path:
    p = Path(rel_or_abs)
    if p.is_absolute():
        return p.resolve()
    ws_p = root / p
    if ws_p.is_file():
        return ws_p.resolve()
    repo_p = REPO_ROOT / p
    if repo_p.is_file():
        return repo_p.resolve()
    raise FileNotFoundError(f"Required file not found in workspace ({ws_p}) or repo ({repo_p})")


_SUPPORTED_SM_VECTOR_FA_TYPES: frozenset[int] = frozenset({1, 10, 2, 20, 3, 30, 5, 50})
_RESERVED_SP_RULE_TOKENS: frozenset[str] = frozenset({"Sqrt", "Pi", "E", "I", "s", "t", "u"})


def _verify_report_files(report: Mapping[str, Any], request: Path, expected: Sequence[Path]) -> None:
    hashes = report.get("outputs_sha256")
    if report.get("request_sha256") != sha256_file(request):
        raise ValueError(f"Report request_sha256 mismatch for {request}")
    if not isinstance(hashes, dict) or not hashes or any(str(p) not in hashes for p in expected):
        raise ValueError(f"Missing report outputs_sha256 for {request}")
    for name, digest in hashes.items():
        path = Path(name)
        if not path.is_file() or digest != sha256_file(path):
            raise ValueError(f"Report output digest mismatch for {path}")


def _validate_manifest_scope_boundaries(spec: ProcessCalculationSpec, manifest: Mapping[str, Any]) -> None:
    if len(spec.reaction.initial) != 2 or len(spec.reaction.final) != 2:
        raise ValueError(
            f"AbissBackend supports strictly 2 -> 2 reactions ([A-ACCEPT-1]), "
            f"got {len(spec.reaction.initial)} -> {len(spec.reaction.final)}"
        )
    scheme = manifest.get("physics_scheme")
    gauges = [m["quantum_gauge_xi"] for m in (manifest, scheme) if isinstance(m, Mapping) and "quantum_gauge_xi" in m]
    if (manifest.get("spec_id") != spec.spec_id or manifest.get("spec_sha256") != spec.spec_sha256()
            or not gauges or any(str(x) != str(spec.physics_scheme.quantum_gauge_xi) for x in gauges)):
        raise ValueError("Manifest provenance mismatch for spec_id, spec_sha256 or quantum_gauge_xi")
    legs = manifest.get("particle_introspection") or []
    if not isinstance(legs, Sequence):
        return
    ext_gluons = 0
    ext_quarks = 0
    for leg in legs:
        if not isinstance(leg, Mapping):
            continue
        spin_cls = str(leg.get("spin_class", ""))
        fa_type = int(leg["fa_type"]) if "fa_type" in leg and leg["fa_type"] is not None else None
        col_dim = int(leg.get("colour_dim", 1)) if leg.get("colour_dim") is not None else 1
        has_col = bool(leg.get("has_colour", col_dim > 1))
        if spin_cls == "V" and fa_type is not None and fa_type not in _SUPPORTED_SM_VECTOR_FA_TYPES:
            raise ValueError(
                f"Unsupported external vector field V[{fa_type}] for leg {leg.get('requested_token')!r}; "
                f"supported SM vectors are {sorted(_SUPPORTED_SM_VECTOR_FA_TYPES)} ([A-ACCEPT-3])"
            )
        if col_dim == 8 or (spin_cls == "V" and fa_type in (5, 50)):
            ext_gluons += 1
        elif col_dim == 3 or (spin_cls == "F" and has_col):
            ext_quarks += 1
    if not spec.backend.colour_algebra:
        if ext_gluons > 0:
            raise ValueError(
                f"External gluon legs (count={ext_gluons}) require backend.colour_algebra=True ([A-ACCEPT-2])"
            )
        if ext_quarks > 2:
            raise ValueError(
                f"More than 1 open external quark pair ({ext_quarks} coloured fermion legs) "
                f"requires backend.colour_algebra=True ([A-ACCEPT-2])"
            )


def _validate_discovery(spec: ProcessCalculationSpec, discovery: DiscoveryPartitionResult) -> None:
    if discovery.manifest_sha256 != sha256_file(discovery.manifest_path) or read_json(discovery.manifest_path) != discovery.manifest:
        raise ValueError("Discovery manifest provenance mismatch on disk")
    _validate_manifest_scope_boundaries(spec, discovery.manifest)


def verify_1loop_regression_replay(
    backend: AmplitudeBackend, root: Path, spec: ProcessCalculationSpec, req: Mapping[str, Any],
    report: Mapping[str, Any], manifest: Path, *, disc_stage_file: Path | None = None,
) -> bool:
    """Validate the published manifest and the immutable inputs of the scoped request."""
    if not isinstance(req, Mapping):
        return False
    digest = report.get("request_sha256")
    if (report.get("passed") is not True or report.get("spec_id") != spec.spec_id
            or report.get("spec_sha256") != spec.spec_sha256()
            or report.get("i0_prescription", "+i0") != spec.physics_scheme.i0_prescription
            or not isinstance(digest, str) or not digest.strip() or req.get("request_sha256") != digest
            or req.get("manifest_sha256") != sha256_file(manifest)):
        return False
    full_fields = {"input_digests", "spec", "abiss_m", "script_sha256", "ct_rules_by_xi", "model_path"}
    if not isinstance(backend, AbissBackend) and not full_fields.intersection(req):
        return True
    try:
        payload = {k: v for k, v in req.items() if k != "request_sha256"}
        if hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest() != digest:
            return False
        files = req["input_digests"]
        if not isinstance(files, dict) or not files or any(sha256_file(Path(k)) != v for k, v in files.items()):
            return False
        required = [req[k] for k in ("model_path", "generic_model_path", "abiss_m", "discovery_stage_file")]
        required.extend(req["ct_rules_by_xi"].values())
        if any(str(Path(k).resolve()) not in files for k in required):
            return False
        common_wl = _resolve_repo_or_ws_file(root, SCRIPT_COMMON_WL)
        if files[str(common_wl)] != req["common_wl_sha256"]:
            return False
        if (files[str(Path(req["abiss_m"]).resolve())] != req["abiss_sha256"]
                or sha256_file(_resolve_repo_or_ws_file(root, SCRIPT_1L_REGRESS)) != req["script_sha256"]):
            return False
        stage_file = Path(req["discovery_stage_file"])
        if disc_stage_file and disc_stage_file.is_file() and sha256_file(disc_stage_file) != files[str(stage_file.resolve())]:
            return False
        if isinstance(backend, AbissBackend):
            # ABISS publishes a byte-identical manifest next to its immutable scoped original.
            scoped_manifest = Path(req["manifest_path"])
            if files[str(scoped_manifest.resolve())] != req["manifest_sha256"]:
                return False
            scoped_stage = scoped_manifest.parent / "abiss_stage" / "discovery_stage.m"
            if scoped_stage.is_file() and sha256_file(scoped_stage) != files[str(stage_file.resolve())]:
                return False
            current = backend._one_loop_regression_request(
                spec, scoped_manifest, stage_file, Path(req["output_root"]), Path(req["cache_dir"])
            )
            return current == payload
        return ("spec" not in req or req["spec"] == spec.model_dump(mode="json")) and (
            "spec_sha256" not in req or req["spec_sha256"] == spec.spec_sha256())
    except (KeyError, OSError, AttributeError, ValueError, TypeError):
        return False


class AbissBackend(AmplitudeBackend):
    """Thin isolated adapter for read-only OceaNN/Abiss (v1.0.0.beta) + FeynArts-3.12 under JobRunner."""

    backend_name = "abiss"

    def __init__(
        self,
        workspace_root: str | Path = ".",
        *,
        wolfram_bin: str | Path = DEFAULT_WOLFRAM,
        license_file: str | Path = DEFAULT_LICENSE,
        abiss_m: str | Path | None = None,
        amflow_m: str | Path | None = None,
        kira_bin: str | Path | None = None,
        fermat_bin: str | Path | None = None,
    ) -> None:
        self.workspace = Workspace(workspace_root)
        self.root = self.workspace.root
        tools_cfg = self._load_tools_config()
        if Path(wolfram_bin) == DEFAULT_WOLFRAM and isinstance(tools_cfg.get("wolfram"), str) and Path(tools_cfg["wolfram"]).is_file():
            self.wolfram_bin = Path(tools_cfg["wolfram"])
        else:
            self.wolfram_bin = Path(wolfram_bin)
        self.license_file = Path(license_file)
        self._abiss_override = abiss_m
        self._amflow_override = amflow_m
        self._kira_override = kira_bin
        self._fermat_override = fermat_bin

    def _load_tools_config(self) -> dict[str, Any]:
        cfg = self.root / "config/tools.json"
        if cfg.is_file():
            try:
                data = read_json(cfg)
                if isinstance(data, dict):
                    return data
            except Exception:
                pass
        return {}

    def _resolve_abiss_m(self) -> Path:
        if self._abiss_override is not None:
            found_ov = _resolve_existing(self.root, self._abiss_override, ())
            if found_ov is None:
                raise FileNotFoundError(f"Explicit abiss_m override not found: {self._abiss_override}")
            return found_ov

        ws_oceann = self.root / "vendor/OceaNN_Abiss/Abiss/Abiss.m"
        if ws_oceann.is_file():
            return ws_oceann.resolve()

        # Preserve isolated unit-test workspaces that stage a synthetic mock vendor/Abiss/Abiss.m
        ws_legacy = self.root / "vendor/Abiss/Abiss.m"
        if self.root.resolve() != REPO_ROOT.resolve() and ws_legacy.is_file():
            return ws_legacy.resolve()

        tools_cfg = self._load_tools_config()
        abiss_cfg = tools_cfg.get("abiss_original")
        extra_abiss = (str(abiss_cfg),) if isinstance(abiss_cfg, str) and abiss_cfg else ()

        found = _resolve_existing(self.root, None, DEFAULT_OCEANN_ABISS_CANDIDATES)
        if found is None:
            found = _resolve_existing(self.root, None, (*extra_abiss, *DEFAULT_LEGACY_ABISS_CANDIDATES))
        if found is None:
            raise FileNotFoundError("Read-only OceaNN_Abiss/Abiss/Abiss.m (or fallback Abiss.m) not found")
        return found

    def _job_id_for_request(self, prefix: str, req_path: Path, rep_paths_to_clean: Sequence[Path] = ()) -> str:
        req_sha = sha256_file(req_path)[:10]
        jid = identifier(f"{prefix}-{req_sha}")
        if not (self.root / "jobs" / jid / "spec.json").is_file():
            for rp in rep_paths_to_clean:
                if rp.is_file():
                    rp.unlink(missing_ok=True)
        return jid

    def _resolve_amflow_tools(self) -> dict[str, str]:
        tools_cfg = self._load_tools_config()
        amf_cfg = str(tools_cfg.get("amflow") or "").strip()
        de_cfg = str(tools_cfg.get("desolver") or "").strip()
        kira_cfg = str(tools_cfg.get("kira") or "").strip()
        ferm_cfg = str(tools_cfg.get("fermat") or "").strip()

        amf_cands = (*DEFAULT_AMFLOW_CANDIDATES, *([amf_cfg] if amf_cfg else []))
        kira_cands = (*DEFAULT_KIRA_CANDIDATES, *([kira_cfg] if kira_cfg else []))
        ferm_cands = (*([ferm_cfg] if ferm_cfg else []), *DEFAULT_FERMAT_CANDIDATES)

        orig_de_cands: list[str] = []
        orig_link_cands: list[str] = []
        if amf_cfg:
            orig_de_cands.append(str(Path(amf_cfg).parent / "diffeq_solver/DESolver.m"))
            orig_link_cands.append(str(Path(amf_cfg).parent / "diffeq_solver/link"))
        if de_cfg:
            orig_de_cands.append(str(Path(de_cfg).parent / "DESolver.m"))
            orig_link_cands.append(str(Path(de_cfg).parent / "link"))
        orig_de_cands.extend(DEFAULT_ORIGINAL_DESOLVER_CANDIDATES)
        orig_link_cands.extend(DEFAULT_ORIGINAL_CPP_LINK_CANDIDATES)

        amf = _resolve_existing(self.root, self._amflow_override, tuple(amf_cands))
        kira = _resolve_existing(self.root, self._kira_override, tuple(kira_cands))
        ferm = _resolve_existing(self.root, self._fermat_override, tuple(ferm_cands))
        strict_de = _resolve_existing(self.root, None, DEFAULT_STRICT_DESOLVER_CANDIDATES)
        orig_de = _resolve_existing(self.root, None, tuple(orig_de_cands))
        orig_link = _resolve_existing(self.root, None, tuple(orig_link_cands))
        return {
            "amflow_m": str(amf) if amf else "",
            "kira_bin": str(kira) if kira else "",
            "fermat_bin": str(ferm) if ferm else "",
            "strict_desolver_wl": str(strict_de) if strict_de else "",
            "original_desolver_m": str(orig_de) if orig_de else "",
            "original_cpp_link": str(orig_link) if orig_link else "",
        }

    def _run_wolfram_job(
        self,
        *,
        job_id: str,
        script_rel: str,
        work_dir: Path,
        env_extra: Mapping[str, str],
        timeout_seconds: int,
        cpu_ids: Sequence[int] | None = None,
    ) -> dict[str, Any]:
        identifier(job_id)
        if not self.wolfram_bin.is_file():
            raise RuntimeError(f"WolframKernel unavailable at {self.wolfram_bin}")
        script_path = _resolve_repo_or_ws_file(self.root, script_rel)
        work_dir = self.workspace.directory(work_dir)

        base_env = {
            k: v
            for k, v in os.environ.items()
            if k in {"PATH", "HOME", "USER", "LOGNAME", "LANG", "LC_ALL", "LD_LIBRARY_PATH"}
        }
        chosen_cpus = _default_cpu_ids(cpu_ids, count=1)
        runner = JobRunner(self.root)
        # Use workspace-local isolated WOLFRAM_USERBASE with Kernel/init.m ($AllowInternet = False)
        # and -nopaclet so Mathematica 14.3 avoids PacletManager futex deadlocks and -11 SIGSEGV.
        argv = [str(self.wolfram_bin), "-nopaclet", "-noprompt", "-script", str(script_path)]

        # Retry up to 8 times if Mathematica 14.3 hits transient startup SIGSEGV (-11 / 139)
        last_state: dict[str, Any] = {}
        final_job_id = job_id
        for retry_idx in range(1, 9):
            cur_job_id = job_id if retry_idx == 1 else identifier(f"{job_id}-r{retry_idx}")
            final_job_id = cur_job_id
            tag = f"exec_{cur_job_id.replace('-', '_')}"
            sub_tmp = self.workspace.directory(work_dir / "tmp" / tag)
            sub_ub_path = work_dir / "wolfram_userbase" / tag
            seed_ub = self.root / "runtime" / "wolfram_userbase"
            if seed_ub.is_dir() and not sub_ub_path.exists():
                _copy_tree_no_metadata(seed_ub, sub_ub_path)
            sub_ub = self.workspace.isolated_wolfram_userbase(sub_ub_path, noinit=False)
            sub_xdg = self.workspace.directory(work_dir / "xdg" / tag)
            env: dict[str, str] = {
                **base_env,
                "OMP_NUM_THREADS": "1",
                "MKL_NUM_THREADS": "1",
                "OPENBLAS_NUM_THREADS": "1",
                "NUMEXPR_NUM_THREADS": "1",
                "VECLIB_MAXIMUM_THREADS": "1",
                "MPS_JOBS": "1",
                "WOLFRAM_PACLET_ALLOW_INTERNET": "0",
                "HEP_AGENT_ROOT": str(self.root),
                "TMPDIR": str(sub_tmp),
                "TMP": str(sub_tmp),
                "TEMP": str(sub_tmp),
                "WOLFRAM_USERBASE": str(sub_ub),
                "XDG_CACHE_HOME": str(self.workspace.directory(sub_xdg / "cache")),
                "XDG_CONFIG_HOME": str(self.workspace.directory(sub_xdg / "config")),
                "XDG_DATA_HOME": str(self.workspace.directory(sub_xdg / "data")),
                "XDG_STATE_HOME": str(self.workspace.directory(sub_xdg / "state")),
                **{str(k): str(v) for k, v in env_extra.items()},
            }
            if self.license_file.is_file():
                env["WOLFRAMINIT"] = "-pwfile " + shlex.quote(str(self.license_file))

            runner.submit(
                cur_job_id,
                argv=argv,
                cwd=work_dir,
                env=env,
                timeout_seconds=timeout_seconds,
                cpu_ids=chosen_cpus,
            )
            if not (self.root / "jobs" / cur_job_id / "spec.json").is_file():
                last_state = runner.wait(cur_job_id, timeout_seconds=float(timeout_seconds + 30))
            else:
                first_wait = min(45.0, float(timeout_seconds + 30))
                last_state = runner.wait(cur_job_id, timeout_seconds=first_wait)
                if last_state.get("state") in {"QUEUED", "RUNNING"} and float(timeout_seconds + 30) > first_wait:
                    cpid = last_state.get("child_pid")
                    out_p = Path(str(last_state.get("stdout") or ""))
                    hung_startup = False
                    if isinstance(cpid, int) and cpid > 1 and Path(f"/proc/{cpid}/wchan").is_file():
                        try:
                            wchan = Path(f"/proc/{cpid}/wchan").read_text(encoding="utf-8", errors="ignore").strip()
                            stat_fields = Path(f"/proc/{cpid}/stat").read_text(encoding="utf-8", errors="ignore").rsplit(")", 1)[-1].split()
                            cpu_ticks = int(stat_fields[11]) + int(stat_fields[12]) if len(stat_fields) > 12 else 999
                            out_empty = (not out_p.is_file()) or out_p.stat().st_size == 0
                            if "futex" in wchan and cpu_ticks < 300 and out_empty:
                                hung_startup = True
                        except (OSError, ValueError):
                            hung_startup = False
                    if hung_startup and isinstance(cpid, int):
                        try:
                            os.kill(cpid, signal.SIGSEGV)
                        except OSError:
                            pass
                        last_state = runner.wait(cur_job_id, timeout_seconds=30.0)
                    else:
                        rem = max(5.0, float(timeout_seconds + 30) - first_wait)
                        last_state = runner.wait(cur_job_id, timeout_seconds=rem)
            shutil.rmtree(sub_ub, ignore_errors=True)
            if last_state.get("exit_code") not in (-11, 139):
                break

        return {**last_state, "job_id": final_job_id}

    def discover_and_partition(
        self,
        spec: ProcessCalculationSpec,
        work_dir: Path,
        *,
        attempt: str = "v1",
    ) -> DiscoveryPartitionResult:
        if len(spec.reaction.initial) != 2 or len(spec.reaction.final) != 2:
            raise ValueError(
                f"AbissBackend supports strictly 2 -> 2 reactions ([A-ACCEPT-1]), "
                f"got {len(spec.reaction.initial)} -> {len(spec.reaction.final)}"
            )
        out_dir = self.workspace.directory(work_dir)
        model_path = _resolve_repo_or_ws_file(self.root, spec.model.model_path)
        generic_path = _resolve_repo_or_ws_file(self.root, spec.model.generic_model_path)
        abiss_m = self._resolve_abiss_m()

        upstream_before = snapshot_file_hashes([model_path, generic_path, abiss_m])
        common_wl = _resolve_repo_or_ws_file(self.root, "fixtures/process_compiler/ws1_common.wl")
        disc_script = _resolve_repo_or_ws_file(self.root, SCRIPT_DISCOVER)

        digest_basis = {
            "spec": spec.model_dump(mode="json"),
            "spec_sha256": spec.spec_sha256(),
            "abiss_sha256": sha256_file(abiss_m),
            "model_sha256": sha256_file(model_path),
            "generic_model_sha256": sha256_file(generic_path),
            "ws1_common_sha256": sha256_file(common_wl),
            "discover_script_sha256": sha256_file(disc_script),
        }
        req_sha = hashlib.sha256(
            json.dumps(digest_basis, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()[:12]

        scoped_dir = self.workspace.directory(out_dir / "_by_req" / f"disc_{req_sha}")
        scoped_manifest_path = scoped_dir / "canonical_diagrams_manifest.json"
        req_path = scoped_dir / "discover_request.json"
        rep_path = scoped_dir / "discover_report.json"

        atomic_json(
            req_path,
            {
                "spec": spec.model_dump(mode="json"),
                "spec_sha256": spec.spec_sha256(),
                "work_dir": str(scoped_dir),
                "manifest_path": str(scoped_manifest_path),
                "abiss_m": str(abiss_m),
                "abiss_sha256": sha256_file(abiss_m),
                "model_path": str(model_path),
                "generic_model_path": str(generic_path),
            },
        )

        spec_tag = identifier(spec.spec_id[:20])
        job_id = self._job_id_for_request(
            f"ws1-disc-{spec_tag}-{identifier(attempt)}",
            req_path,
            (rep_path, scoped_manifest_path),
        )
        st = self._run_wolfram_job(
            job_id=job_id,
            script_rel=SCRIPT_DISCOVER,
            work_dir=scoped_dir,
            env_extra={
                "HEP_WS1_DISCOVER_REQ": str(req_path),
                "HEP_WS1_DISCOVER_REP": str(rep_path),
            },
            timeout_seconds=spec.backend.timeout_seconds,
            cpu_ids=spec.backend.cpu_ids,
        )

        verify_upstream_immutability(upstream_before)

        disc_rep = read_json(rep_path) if rep_path.is_file() else {}
        if st.get("state") != "SUCCEEDED" or not scoped_manifest_path.is_file() or disc_rep.get("passed") is not True:
            err_detail = disc_rep.get("error") if disc_rep else st.get("error")
            raise RuntimeError(
                f"AbissBackend.discover_and_partition failed (job_id={st['job_id']}, state={st.get('state')}): {err_detail}"
            )

        _verify_report_files(disc_rep, req_path, [scoped_manifest_path, scoped_dir / "abiss_stage" / "discovery_stage.m"])
        manifest = read_json(scoped_manifest_path)
        _validate_manifest_scope_boundaries(spec, manifest)
        closure = verify_topology_closure(manifest)

        # Publish verified immutable artifacts to canonical top-level out_dir while keeping scoped_dir untouched
        manifest_path = out_dir / "canonical_diagrams_manifest.json"
        # Stage 2 binds this public copy to the bytes of the scoped discovery manifest.
        with tempfile.TemporaryDirectory(dir=out_dir) as tmp:
            staged_manifest = Path(tmp) / manifest_path.name
            shutil.copyfile(scoped_manifest_path, staged_manifest)
            staged_manifest.replace(manifest_path)
        atomic_json(out_dir / "discover_report.json", disc_rep)
        top_stage = out_dir / "abiss_stage"
        scoped_stage = scoped_dir / "abiss_stage"
        if scoped_stage.is_dir():
            top_stage.mkdir(parents=True, exist_ok=True)
            for sf in sorted(scoped_stage.iterdir()):
                if sf.is_file():
                    tmp_dst = top_stage / f"{sf.name}.{os.getpid()}.tmp"
                    shutil.copyfile(sf, tmp_dst)
                    tmp_dst.replace(top_stage / sf.name)

        return DiscoveryPartitionResult(
            manifest_path=scoped_manifest_path,
            manifest=manifest,
            closure_report=closure,
            job_id=st["job_id"],
            backend_stage_dir=scoped_stage,
        )

    def compute_born_reference(
        self,
        spec: ProcessCalculationSpec,
        discovery: DiscoveryPartitionResult,
        work_dir: Path,
        *,
        attempt: str = "v1",
    ) -> BornReferenceResult:
        _validate_discovery(spec, discovery)
        out_dir = self.workspace.directory(work_dir)
        model_path = _resolve_repo_or_ws_file(self.root, spec.model.model_path)
        generic_path = _resolve_repo_or_ws_file(self.root, spec.model.generic_model_path)
        abiss_m = self._resolve_abiss_m()
        stage_file = (discovery.backend_stage_dir or (discovery.manifest_path.parent / "abiss_stage")) / "discovery_stage.m"
        if not stage_file.is_file():
            raise FileNotFoundError(f"Missing discovery stage file: {stage_file}")

        upstream_before = snapshot_file_hashes([model_path, generic_path, abiss_m, discovery.manifest_path, stage_file])
        born_script = _resolve_repo_or_ws_file(self.root, SCRIPT_BORN)
        born_digest = hashlib.sha256(
            json.dumps(
                {
                    "spec": spec.model_dump(mode="json"),
                    "spec_sha256": spec.spec_sha256(),
                    "manifest_sha256": sha256_file(discovery.manifest_path),
                    "stage_sha256": sha256_file(stage_file),
                    "abiss_sha256": sha256_file(abiss_m),
                    "born_script_sha256": sha256_file(born_script),
                },
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
        ).hexdigest()[:12]
        scoped_dir = self.workspace.directory(out_dir / "_by_req" / f"born_{born_digest}")
        req_path = scoped_dir / "born_request.json"
        rep_path = scoped_dir / "born_reference.json"
        atomic_json(
            req_path,
            {
                "spec": spec.model_dump(mode="json"),
                "spec_sha256": spec.spec_sha256(),
                "manifest_path": str(discovery.manifest_path),
                "manifest_sha256": sha256_file(discovery.manifest_path),
                "discovery_stage_file": str(stage_file),
                "discovery_stage_sha256": sha256_file(stage_file),
                "work_dir": str(scoped_dir),
                "abiss_m": str(abiss_m),
                "abiss_sha256": sha256_file(abiss_m),
                "model_path": str(model_path),
                "generic_model_path": str(generic_path),
            },
        )

        spec_tag = identifier(spec.spec_id[:20])
        job_id = self._job_id_for_request(
            f"ws1-born-{spec_tag}-{identifier(attempt)}",
            req_path,
            (rep_path,),
        )
        st = self._run_wolfram_job(
            job_id=job_id,
            script_rel=SCRIPT_BORN,
            work_dir=scoped_dir,
            env_extra={
                "HEP_WS1_BORN_REQ": str(req_path),
                "HEP_WS1_BORN_REP": str(rep_path),
            },
            timeout_seconds=spec.backend.timeout_seconds,
            cpu_ids=spec.backend.cpu_ids,
        )

        verify_upstream_immutability(upstream_before)

        rep = read_json(rep_path) if rep_path.is_file() else {}
        if st.get("state") != "SUCCEEDED" or not rep_path.is_file() or rep.get("passed") is not True:
            err_detail = rep.get("error") if rep else st.get("error")
            raise RuntimeError(
                f"AbissBackend.compute_born_reference failed (job_id={st['job_id']}, state={st.get('state')}): {err_detail}"
            )

        born_expr_path = scoped_dir / "canonical_born_squared.m"
        _verify_report_files(rep, req_path, [born_expr_path])
        if Path(rep["born_expression_path"]) != born_expr_path:
            raise ValueError("Unexpected Born expression path")
        atomic_json(out_dir / "born_reference.json", rep)
        if born_expr_path.is_file():
            top_born_m = out_dir / born_expr_path.name
            if top_born_m.resolve() != born_expr_path.resolve():
                tmp_bm = out_dir / f"{born_expr_path.name}.{os.getpid()}.tmp"
                shutil.copyfile(born_expr_path, tmp_bm)
                tmp_bm.replace(top_born_m)
        zmp = discovery.manifest.get("zero_mass_policy") or {}
        zeroed_mass_symbols = {str(m) for m in (zmp.get("zeroed_mass_symbols") or [])}
        explicit_zero_gev = {str(k) for k, v in spec.physics_scheme.masses_GeV.items() if str(v).strip() == "0"}
        forbidden_born_syms = zeroed_mass_symbols | explicit_zero_gev
        extra_syms = (
            set(spec.kinematics.mandelstam_point)
            | set(spec.physics_scheme.masses_GeV)
            | set(spec.physics_scheme.couplings)
        ) - forbidden_born_syms
        audit_canonical_m_file(
            born_expr_path,
            extra_allowed_symbols=extra_syms,
            forbidden_symbols=forbidden_born_syms,
        )

        return BornReferenceResult(
            report_path=rep_path,
            report=rep,
            born_expression_path=born_expr_path,
            job_id=st["job_id"],
        )

    @staticmethod
    def _validate_resume_provenance(
        meta_path: Path,
        expected_prov: Mapping[str, Any],
        label: str,
    ) -> dict[str, Any]:
        if not meta_path.is_file():
            raise ValueError(f"{label} missing required provenance metadata file: {meta_path}")
        meta = read_json(meta_path)
        if not isinstance(meta, Mapping):
            raise ValueError(f"{label} metadata is not a JSON object: {meta_path}")
        exp_shards = int(meta.get("expected_shards", -1))
        done_shards = int(meta.get("completed_shards", -2))
        if exp_shards < 1 or done_shards != exp_shards:
            raise ValueError(
                f"{label} incomplete shard provenance in {meta_path}: "
                f"completed_shards={done_shards} != expected_shards={exp_shards}"
            )
        for key in ("spec_sha256", "ws1_common_sha256", "xi_Q", "spinor_ordering", "subsector_ids"):
            got = meta.get(key)
            want = expected_prov[key]
            if got != want:
                raise ValueError(
                    f"{label} provenance mismatch on {key!r} in {meta_path}: got {got!r}, expected {want!r}"
                )
        return dict(meta)

    def compute_scalar_interferences(
        self,
        spec: ProcessCalculationSpec,
        discovery: DiscoveryPartitionResult,
        born: BornReferenceResult,
        work_dir: Path,
        *,
        subsector_ids: Sequence[str] | None = None,
        attempt: str = "v1",
        resume_interferences_dir: Path | None = None,
        resume_interferences_dirs: Sequence[Path] | None = None,
        resume_step_b_dir: Path | None = None,
    ) -> ScalarInterferenceResult:
        _validate_discovery(spec, discovery)
        ir_root = self.workspace.directory(work_dir)
        model_path = _resolve_repo_or_ws_file(self.root, spec.model.model_path)
        generic_path = _resolve_repo_or_ws_file(self.root, spec.model.generic_model_path)
        abiss_m = self._resolve_abiss_m()
        stage_file = (discovery.backend_stage_dir or (discovery.manifest_path.parent / "abiss_stage")) / "discovery_stage.m"
        if not stage_file.is_file():
            raise FileNotFoundError(f"Missing discovery stage file: {stage_file}")

        # Snapshot ALL upstream files to guarantee strict immutability (never mutated in place!)
        upstream_paths: list[Path] = [model_path, generic_path, abiss_m, discovery.manifest_path, stage_file, born.report_path]
        if born.born_expression_path is not None:
            upstream_paths.append(born.born_expression_path)
        upstream_before = snapshot_file_hashes(upstream_paths)

        common_wl = _resolve_repo_or_ws_file(self.root, "fixtures/process_compiler/ws1_common.wl")
        interf_script = _resolve_repo_or_ws_file(self.root, SCRIPT_INTERF)
        ws1_common_sha = sha256_file(common_wl)
        spec_sha = spec.spec_sha256()
        sorted_subs = sorted(str(s) for s in (subsector_ids or []))
        interf_req_digest = hashlib.sha256(
            json.dumps(
                {
                    "spec": spec.model_dump(mode="json"),
                    "spec_sha256": spec_sha,
                    "manifest_sha256": sha256_file(discovery.manifest_path),
                    "stage_sha256": sha256_file(stage_file),
                    "abiss_sha256": sha256_file(abiss_m),
                    "ws1_common_sha256": ws1_common_sha,
                    "interf_script_sha256": sha256_file(interf_script),
                    "subsector_ids": sorted_subs,
                },
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
        ).hexdigest()[:12]

        # Isolated request-scoped IR + scratch directory so xi_Q=1 -> 2 -> 1 reconnects never return overwritten .m files
        scoped_ir_root = self.workspace.directory(ir_root / "_by_req" / f"interf_{identifier(attempt)}_{interf_req_digest}")
        scratch_dir = self.workspace.directory(scoped_ir_root / f"abiss_interf_scratch_{identifier(attempt)}")
        req_path = scratch_dir / "interf_request.json"
        rep_path = scratch_dir / "interf_report.json"

        expected_prov = {
            "spec_sha256": spec_sha,
            "ws1_common_sha256": ws1_common_sha,
            "xi_Q": str(spec.physics_scheme.quantum_gauge_xi),
            "spinor_ordering": str(spec.physics_scheme.spinor_ordering),
            "subsector_ids": sorted_subs,
        }

        # Strictly validate resume_interferences_dir(s) and resume_step_b_dir upfront ([A-P0-1], [A-P0-2])
        requested_interf_dirs: list[Path] = []
        if resume_interferences_dir is not None:
            p_ri = Path(resume_interferences_dir)
            if not p_ri.is_dir():
                raise ValueError(f"resume_interferences_dir does not exist: {p_ri}")
            requested_interf_dirs.append(p_ri)
        for raw_d in (resume_interferences_dirs or ()):
            if raw_d is not None:
                p_d = Path(raw_d)
                if not p_d.is_dir():
                    raise ValueError(f"resume_interferences_dirs entry does not exist: {p_d}")
                if p_d not in requested_interf_dirs:
                    requested_interf_dirs.append(p_d)
        for p_d in requested_interf_dirs:
            self._validate_resume_provenance(
                p_d / "interferences_meta.json",
                expected_prov,
                "resume_interferences_dir",
            )

        reused_step_b_files: list[Path] = []
        if resume_step_b_dir is not None:
            rb_dir = Path(resume_step_b_dir)
            if not rb_dir.is_dir():
                raise ValueError(f"resume_step_b_dir does not exist: {rb_dir}")
            rb_meta = self._validate_resume_provenance(
                rb_dir / "step_b_meta.json",
                expected_prov,
                "resume_step_b_dir",
            )
            exp_b_shards = int(rb_meta["expected_shards"])
            cand_b = sorted(rb_dir.glob("step_b_*.m"))
            expected_names = [f"step_b_{i:02d}.m" for i in range(exp_b_shards)]
            if len(cand_b) != exp_b_shards or [p.name for p in cand_b] != expected_names:
                raise ValueError(
                    f"resume_step_b_dir shard count/name mismatch in {rb_dir}: "
                    f"found {[p.name for p in cand_b]}, expected {expected_names}"
                )
            for p_b in cand_b:
                txt_b = p_b.read_text(encoding="utf-8", errors="ignore")
                if '"all_roundtrips_ok" -> True' not in txt_b or '"all_roundtrips_ok" -> False' in txt_b:
                    raise ValueError(f"resume_step_b_dir shard {p_b} failed roundtrip verification")
            reused_step_b_files = cand_b

        base_payload = {
            "spec": spec.model_dump(mode="json"),
            "spec_sha256": spec_sha,
            "manifest_path": str(discovery.manifest_path),
            "manifest_sha256": sha256_file(discovery.manifest_path),
            "discovery_stage_file": str(stage_file),
            "discovery_stage_sha256": sha256_file(stage_file),
            "ir_root_dir": str(scoped_ir_root),
            "scratch_dir": str(scratch_dir),
            "subsector_ids": list(subsector_ids) if subsector_ids else [],
            "abiss_m": str(abiss_m),
            "abiss_sha256": sha256_file(abiss_m),
            "model_path": str(model_path),
            "generic_model_path": str(generic_path),
            "ws1_common_sha256": ws1_common_sha,
        }

        worker_cpus = _default_cpu_ids(spec.backend.cpu_ids, count=max(96, os.cpu_count() or 96))
        sharded_opt = spec.backend.options.get("sharded") if isinstance(spec.backend.options, Mapping) else None
        use_sharded = len(worker_cpus) >= 2 and (
            bool(sharded_opt) if sharded_opt is not None else int(spec.perturbative_order.loop_order) >= 1
        )
        spec_tag = identifier(spec.spec_id[:20])
        att_tag = identifier(attempt)

        if not use_sharded:
            atomic_json(req_path, {**base_payload, "mode": "full"})
            job_id = self._job_id_for_request(
                f"ws1-interf-{spec_tag}-{att_tag}",
                req_path,
                (rep_path,),
            )
            st = self._run_wolfram_job(
                job_id=job_id,
                script_rel=SCRIPT_INTERF,
                work_dir=scratch_dir,
                env_extra={
                    "HEP_WS1_INTERF_REQ": str(req_path),
                    "HEP_WS1_INTERF_REP": str(rep_path),
                },
                timeout_seconds=spec.backend.timeout_seconds,
                cpu_ids=spec.backend.cpu_ids,
            )
            immut_report = verify_upstream_immutability(upstream_before)
            rep = read_json(rep_path) if rep_path.is_file() else {}
            if st.get("state") != "SUCCEEDED" or not rep_path.is_file() or rep.get("passed") is not True:
                err_detail = rep.get("error") if rep else st.get("error")
                raise RuntimeError(
                    f"AbissBackend.compute_scalar_interferences failed (job_id={st['job_id']}, state={st.get('state')}): {err_detail}"
                )
            interf_sub = scratch_dir / "interferences"
            if interf_sub.is_dir():
                atomic_json(
                    interf_sub / "interferences_meta.json",
                    {**expected_prov, "expected_shards": 1, "completed_shards": 1},
                )
            final_job_id = st["job_id"]
        else:
            # === 4-Phase Multi-Core Sharded 2-Loop Scalar Interference Engine ===
            t_s3_0 = time.monotonic()
            n_shards = max(2, min(len(worker_cpus), 96))
            shards_a_dir = self.workspace.directory(scratch_dir / "shards_step_a")
            shards_b_dir = self.workspace.directory(scratch_dir / "shards_step_b")
            shard_timeout = max(10800, int(spec.backend.timeout_seconds))
            resume_dir_str = str(requested_interf_dirs[0]) if requested_interf_dirs else ""
            resume_dirs_list = [str(d) for d in requested_interf_dirs]

            if reused_step_b_files:
                all_nz_pairs = []
                n_shards_a = n_shards
                n_shards_b = len(reused_step_b_files)
                step_b_files = reused_step_b_files
                t_p0_elapsed = 0.0
                t_a_elapsed = 0.0
                t_b_elapsed = 0.0
                t_c_elapsed = 0.0
            else:
                # Phase 0: Single-pass diagram generation + 1L prep + LPT schedule bundle (.mx)
                t_p0 = time.monotonic()
                model_sha = sha256_file(model_path)
                generic_sha = sha256_file(generic_path)
                abiss_sha = sha256_file(abiss_m)
                manifest_sha = sha256_file(discovery.manifest_path)
                stage_sha = sha256_file(stage_file)
                interf_script_sha = sha256_file(interf_script)
                precompile_key_sha = hashlib.sha256(
                    json.dumps(
                        {
                            "schema": "hep_agent.ws1_step_a_precompile.v1",
                            "spec": spec.model_dump(mode="json"),
                            "spec_sha256": spec_sha,
                            "manifest_sha256": manifest_sha,
                            "discovery_stage_sha256": stage_sha,
                            "model_sha256": model_sha,
                            "generic_model_sha256": generic_sha,
                            "abiss_sha256": abiss_sha,
                            "ws1_common_sha256": ws1_common_sha,
                            "interf_script_sha256": interf_script_sha,
                            "xi_Q": str(spec.physics_scheme.quantum_gauge_xi),
                            "spinor_ordering": str(spec.physics_scheme.spinor_ordering),
                            "subsector_ids": sorted_subs,
                        },
                        sort_keys=True,
                        separators=(",", ":"),
                    ).encode("utf-8")
                ).hexdigest()
                precomp_dir = self.workspace.directory(scratch_dir / "phase0_precompile")
                precomp_bundle_path = precomp_dir / f"step_a_bundle_{precompile_key_sha[:16]}.mx"
                precomp_req = precomp_dir / "precompile_req.json"
                precomp_rep = precomp_dir / "precompile_rep.json"
                atomic_json(
                    precomp_req,
                    {
                        **base_payload,
                        "mode": "precompile_step_a",
                        "precompile_key_sha256": precompile_key_sha,
                        "precompiled_bundle_path": str(precomp_bundle_path),
                    },
                )
                p0_jid = self._job_id_for_request(
                    f"ws1-s3p0-{spec_tag}-{att_tag}",
                    precomp_req,
                    (precomp_rep, precomp_bundle_path),
                )
                st_p0 = self._run_wolfram_job(
                    job_id=p0_jid,
                    script_rel=SCRIPT_INTERF,
                    work_dir=precomp_dir,
                    env_extra={"HEP_WS1_INTERF_REQ": str(precomp_req), "HEP_WS1_INTERF_REP": str(precomp_rep)},
                    timeout_seconds=shard_timeout,
                    cpu_ids=[worker_cpus[0]],
                )
                rep_p0 = read_json(precomp_rep) if precomp_rep.is_file() else {}
                if st_p0.get("state") != "SUCCEEDED" or not precomp_bundle_path.is_file() or rep_p0.get("passed") is not True:
                    err = rep_p0.get("error") if rep_p0 else st_p0.get("error")
                    raise RuntimeError(f"Stage-3 Phase-0 precompile failed (job_id={st_p0.get('job_id')}): {err}")
                _verify_report_files(rep_p0, precomp_req, [precomp_bundle_path])
                precomp_bundle_sha = str(rep_p0["bundle_sha256"])
                active_pair_count = int(rep_p0.get("active_pair_count", 0))
                t_p0_elapsed = time.monotonic() - t_p0

                # Phase A: Zero-wait shard direct read + LPT dynamic atomic work-stealing queue
                t_a0 = time.monotonic()
                n_shards_a = max(1, min(n_shards, active_pair_count)) if active_pair_count > 0 else 1
                queue_a_dir = self.workspace.directory(scratch_dir / "queue_step_a")

                def _run_step_a(idx: int) -> tuple[list[list[Any]], list[int], dict[str, list[str]]]:
                    s_work = self.workspace.directory(shards_a_dir / f"s{idx:02d}")
                    s_req = s_work / "req.json"
                    s_rep = s_work / "rep.json"
                    s_out = shards_a_dir / f"step_a_{idx:02d}.json"
                    atomic_json(
                        s_req,
                        {
                            **base_payload,
                            "mode": "shard_step_a",
                            "shard_index": idx,
                            "num_shards": n_shards_a,
                            "shard_work_dir": str(s_work / "abiss_work"),
                            "shard_step_a_json": str(s_out),
                            "precompile_key_sha256": precompile_key_sha,
                            "precompiled_bundle_path": str(precomp_bundle_path),
                            "precompiled_bundle_sha256": precomp_bundle_sha,
                            "queue_dir": str(queue_a_dir),
                            "resume_interferences_dir": resume_dir_str,
                            "resume_interferences_dirs": resume_dirs_list,
                        },
                    )
                    jid = self._job_id_for_request(
                        f"ws1-s3a-{spec_tag}-s{idx:02d}-{att_tag}",
                        s_req,
                        (s_rep, s_out),
                    )
                    st_a = self._run_wolfram_job(
                        job_id=jid,
                        script_rel=SCRIPT_INTERF,
                        work_dir=s_work,
                        env_extra={"HEP_WS1_INTERF_REQ": str(s_req), "HEP_WS1_INTERF_REP": str(s_rep)},
                        timeout_seconds=shard_timeout,
                        cpu_ids=[worker_cpus[idx]],
                    )
                    rep_a = read_json(s_rep) if s_rep.is_file() else {}
                    if st_a.get("state") != "SUCCEEDED" or not s_out.is_file() or rep_a.get("passed") is not True:
                        err = rep_a.get("error") if rep_a else st_a.get("error")
                        raise RuntimeError(f"Stage-3 Step-A shard {idx}/{n_shards_a} failed (job_id={st_a.get('job_id')}): {err}")
                    s_doc = read_json(s_out)
                    pairs = list(s_doc.get("nonzero_pairs") or [])
                    claimed_a = [int(x) for x in (s_doc.get("claimed_indices") or [])]
                    raw_props = s_doc.get("prop_lists_by_file") or {}
                    prop_map = {
                        str(k): [str(v) for v in vals]
                        for k, vals in raw_props.items()
                        if isinstance(vals, list)
                    } if isinstance(raw_props, Mapping) else {}
                    outputs = [scratch_dir / "interferences" / f"dim{d}" / f"Contribution_{slot}_{j}.m"
                               for slot, j, _ in pairs for d in (4, 6, 8)]
                    _verify_report_files(rep_a, s_req, [s_out, *outputs])
                    return pairs, claimed_a, prop_map

                all_nz_pairs = []
                all_claimed_a: list[int] = []
                merged_prop_lists: dict[str, list[str]] = {}
                if active_pair_count > 0:
                    with ThreadPoolExecutor(max_workers=n_shards_a) as pool:
                        futs = [pool.submit(_run_step_a, idx) for idx in range(n_shards_a)]
                        for fut in as_completed(futs):
                            p_part, c_part, pr_part = fut.result()
                            all_nz_pairs.extend(p_part)
                            all_claimed_a.extend(c_part)
                            merged_prop_lists.update(pr_part)
                    if sorted(all_claimed_a) != list(range(1, active_pair_count + 1)):
                        raise RuntimeError(
                            f"Stage-3 Step-A dynamic queue partition mismatch: claimed {len(all_claimed_a)} "
                            f"indices (unique={len(set(all_claimed_a))}), expected 1..{active_pair_count}"
                        )
                interf_out_dir = self.workspace.directory(scratch_dir / "interferences")
                atomic_json(
                    interf_out_dir / "interferences_meta.json",
                    {
                        **expected_prov,
                        "expected_shards": n_shards_a,
                        "completed_shards": n_shards_a,
                        "nonzero_pairs_total": len(all_nz_pairs),
                    },
                )
                # Sort by descending total (dim4+dim6+dim8) file size (tie-broken deterministically by born_j, slot, sid)
                def _pair_weight_key(p: list[Any]) -> tuple[int, int, int, str]:
                    sz = sum(
                        (scratch_dir / "interferences" / f"dim{dd}" / f"Contribution_{int(p[0])}_{int(p[1])}.m").stat().st_size
                        for dd in (4, 6, 8)
                        if (scratch_dir / "interferences" / f"dim{dd}" / f"Contribution_{int(p[0])}_{int(p[1])}.m").is_file()
                    )
                    return (-sz, -int(p[1]), int(p[0]), str(p[2]))

                all_nz_pairs.sort(key=_pair_weight_key)
                t_a_elapsed = time.monotonic() - t_a0

                # Phase B: Global unified CompleteIntegralFamilies (with deduplicated PropList index)
                t_b0 = time.monotonic()
                prop_idx_path = scratch_dir / "step_a_prop_lists_index.json"
                atomic_json(prop_idx_path, merged_prop_lists)
                cf_req = scratch_dir / "complete_families_req.json"
                cf_rep = scratch_dir / "complete_families_rep.json"
                atomic_json(
                    cf_req,
                    {
                        **base_payload,
                        "mode": "complete_families",
                        "prop_lists_index_path": str(prop_idx_path),
                        "prop_lists_index_sha256": sha256_file(prop_idx_path),
                    },
                )
                cf_jid = self._job_id_for_request(
                    f"ws1-s3b-{spec_tag}-{att_tag}",
                    cf_req,
                    (cf_rep,),
                )
                st_b = self._run_wolfram_job(
                    job_id=cf_jid,
                    script_rel=SCRIPT_INTERF,
                    work_dir=scratch_dir,
                    env_extra={"HEP_WS1_INTERF_REQ": str(cf_req), "HEP_WS1_INTERF_REP": str(cf_rep)},
                    timeout_seconds=max(3600, int(spec.backend.timeout_seconds)),
                    cpu_ids=[worker_cpus[0]],
                )
                rep_b = read_json(cf_rep) if cf_rep.is_file() else {}
                if st_b.get("state") != "SUCCEEDED" or not cf_rep.is_file() or rep_b.get("passed") is not True:
                    err = rep_b.get("error") if rep_b else st_b.get("error")
                    raise RuntimeError(f"Stage-3 CompleteIntegralFamilies failed (job_id={st_b.get('job_id')}): {err}")
                _verify_report_files(rep_b, cf_req, list((scratch_dir / "input").rglob("*.m")))
                t_b_elapsed = time.monotonic() - t_b0

                # Phase C: Parallel ShiftAndSave + Abiss output + exact roundtrip via LPT dynamic queue
                t_c0 = time.monotonic()
                n_shards_b = max(1, min(n_shards, len(all_nz_pairs))) if all_nz_pairs else 1
                queue_b_dir = self.workspace.directory(scratch_dir / "queue_step_b")

                def _run_step_b(idx: int) -> tuple[Path, list[int]]:
                    s_work = self.workspace.directory(shards_b_dir / f"s{idx:02d}")
                    s_req = s_work / "req.json"
                    s_rep = s_work / "rep.json"
                    s_out_m = shards_b_dir / f"step_b_{idx:02d}.m"
                    atomic_json(
                        s_req,
                        {
                            **base_payload,
                            "mode": "shard_step_b",
                            "shard_index": idx,
                            "num_shards": n_shards_b,
                            "shard_work_dir": str(s_work / "abiss_work"),
                            "nonzero_pairs": all_nz_pairs,
                            "queue_dir": str(queue_b_dir),
                            "shard_step_b_m": str(s_out_m),
                        },
                    )
                    jid = self._job_id_for_request(
                        f"ws1-s3c-{spec_tag}-s{idx:02d}-{att_tag}",
                        s_req,
                        (s_rep, s_out_m),
                    )
                    st_c = self._run_wolfram_job(
                        job_id=jid,
                        script_rel=SCRIPT_INTERF,
                        work_dir=s_work,
                        env_extra={"HEP_WS1_INTERF_REQ": str(s_req), "HEP_WS1_INTERF_REP": str(s_rep)},
                        timeout_seconds=shard_timeout,
                        cpu_ids=[worker_cpus[idx]],
                    )
                    rep_c = read_json(s_rep) if s_rep.is_file() else {}
                    if st_c.get("state") != "SUCCEEDED" or not s_out_m.is_file() or rep_c.get("passed") is not True:
                        err = rep_c.get("error") if rep_c else st_c.get("error")
                        raise RuntimeError(f"Stage-3 Step-B shard {idx}/{n_shards_b} failed (job_id={st_c.get('job_id')}): {err}")
                    _verify_report_files(rep_c, s_req, [s_out_m])
                    claimed_c = [int(x) for x in (rep_c.get("claimed_indices") or [])]
                    return s_out_m, claimed_c

                step_b_files = []
                all_claimed_b: list[int] = []
                with ThreadPoolExecutor(max_workers=n_shards_b) as pool:
                    futs = [pool.submit(_run_step_b, idx) for idx in range(n_shards_b)]
                    for fut in as_completed(futs):
                        sb_path, c_b = fut.result()
                        step_b_files.append(sb_path)
                        all_claimed_b.extend(c_b)
                if all_nz_pairs and sorted(all_claimed_b) != list(range(1, len(all_nz_pairs) + 1)):
                    raise RuntimeError(
                        f"Stage-3 Step-B dynamic queue partition mismatch: claimed {len(all_claimed_b)} "
                        f"indices (unique={len(set(all_claimed_b))}), expected 1..{len(all_nz_pairs)}"
                    )
                step_b_files.sort()
                atomic_json(
                    shards_b_dir / "step_b_meta.json",
                    {
                        **expected_prov,
                        "expected_shards": n_shards_b,
                        "completed_shards": len(step_b_files),
                        "nonzero_pairs_total": len(all_nz_pairs),
                    },
                )
                t_c_elapsed = time.monotonic() - t_c0

            # Phase D: Deterministic aggregation & Canonical IR report emission
            t_d0 = time.monotonic()
            atomic_json(
                req_path,
                {
                    **base_payload,
                    "mode": "finalize_ir",
                    "shard_step_b_files": [str(p) for p in step_b_files],
                },
            )
            fin_jid = self._job_id_for_request(
                f"ws1-s3d-{spec_tag}-{att_tag}",
                req_path,
                (rep_path,),
            )
            st_d = self._run_wolfram_job(
                job_id=fin_jid,
                script_rel=SCRIPT_INTERF,
                work_dir=scratch_dir,
                env_extra={"HEP_WS1_INTERF_REQ": str(req_path), "HEP_WS1_INTERF_REP": str(rep_path)},
                timeout_seconds=max(3600, int(spec.backend.timeout_seconds)),
                cpu_ids=[worker_cpus[0]],
            )
            immut_report = verify_upstream_immutability(upstream_before)
            rep = read_json(rep_path) if rep_path.is_file() else {}
            if st_d.get("state") != "SUCCEEDED" or not rep_path.is_file() or rep.get("passed") is not True:
                err = rep.get("error") if rep else st_d.get("error")
                raise RuntimeError(f"Stage-3 finalize_ir failed (job_id={st_d.get('job_id')}): {err}")
            rep["parallel_stage3_telemetry"] = {
                "cpus_allocated": len(worker_cpus),
                "num_shards_step_a": n_shards_a,
                "num_shards_step_b": n_shards_b,
                "nonzero_pairs_total": len(all_nz_pairs),
                "step_p0_precompile_seconds": round(t_p0_elapsed, 2),
                "step_a_seconds": round(t_a_elapsed, 2),
                "step_b_complete_families_seconds": round(t_b_elapsed, 2),
                "step_c_shift_kira_roundtrip_seconds": round(t_c_elapsed, 2),
                "step_d_finalize_seconds": round(time.monotonic() - t_d0, 2),
                "total_wall_seconds": round(time.monotonic() - t_s3_0, 2),
            }
            atomic_json(rep_path, rep)
            final_job_id = st_d["job_id"]

        family_file = scratch_dir / "extracted_families.json"
        outputs = [Path(p) for channel in rep["emitted_files_by_d0"].values() for p in channel.values()]
        outputs.extend(Path(row["reference_m_path"]) for row in rep.get("roundtrip_checks", []))
        _verify_report_files(rep, req_path, [family_file, *outputs])
        if read_json(family_file) != rep.get("families"):
            raise ValueError("Extracted family payload differs from the bound output")
        if not rep.get("all_roundtrips_residual_zero"):
            raise CanonicalIRRoundtripError(
                f"Wolfram scalar interference roundtrip failed: {rep.get('roundtrip_checks')}"
            )

        fam_prop_counts: dict[str, int] = {}
        fam_mass_syms_by_id: dict[str, set[str]] = {}
        for f in (rep.get("families") or []):
            fid = str(f["family_id"])
            fam_prop_counts[fid] = len(f["propagators"])
            m_syms: set[str] = set()
            for p_raw in f["propagators"]:
                m_str = str(PropagatorDef.from_any(p_raw).mass)
                if m_str != "0":
                    m_syms.update(extract_symbolic_mass_identifiers(m_str))
            fam_mass_syms_by_id[fid] = m_syms

        zmp = discovery.manifest.get("zero_mass_policy") or {}
        zeroed_mass_symbols = {str(m) for m in (zmp.get("zeroed_mass_symbols") or [])}
        retain_closed = bool(zmp.get("retain_closed_fermion_masses", spec.model.retain_closed_fermion_masses))
        explicit_zero_gev = {str(k) for k, v in spec.physics_scheme.masses_GeV.items() if str(v).strip() == "0"}

        extra_syms = (
            set(spec.kinematics.mandelstam_point)
            | set(spec.physics_scheme.masses_GeV)
            | set(spec.physics_scheme.couplings)
        )
        if not spec.physics_scheme.quantum_gauge_xi[0].isdigit():
            extra_syms.add(spec.physics_scheme.quantum_gauge_xi)

        files_by_d0: dict[int, dict[str, Path]] = {}
        sha_by_rel: dict[str, str] = {}
        leakage_files: list[dict[str, Any]] = []
        emitted_raw = rep.get("emitted_files_by_d0") or {}
        for d_str, sub_map in sorted(emitted_raw.items(), key=lambda kv: int(kv[0])):
            d0 = int(d_str)
            files_by_d0[d0] = {}
            for sid, p_str in sorted(sub_map.items()):
                fpath = Path(p_str)
                if retain_closed:
                    f_txt = fpath.read_text(encoding="utf-8")
                    active_fids = {fid for fid, _ in extract_canon_ints_from_text(f_txt)}
                    active_closed_masses: set[str] = set()
                    for afid in active_fids:
                        active_closed_masses.update(fam_mass_syms_by_id.get(afid, set()))
                    forbidden_for_file = (zeroed_mass_symbols - active_closed_masses) | explicit_zero_gev
                else:
                    forbidden_for_file = zeroed_mass_symbols | explicit_zero_gev
                audit_res = audit_canonical_m_file(
                    fpath,
                    extra_allowed_symbols=extra_syms - forbidden_for_file,
                    forbidden_symbols=forbidden_for_file,
                    family_prop_counts=fam_prop_counts,
                )
                leakage_files.append(audit_res)
                files_by_d0[d0][sid] = fpath
                rel = str(fpath.relative_to(scoped_ir_root))
                sha_by_rel[rel] = sha256_file(fpath)
                top_dst = ir_root / rel
                top_dst.parent.mkdir(parents=True, exist_ok=True)
                tmp_top = top_dst.parent / f"{top_dst.name}.{os.getpid()}.tmp"
                shutil.copyfile(fpath, tmp_top)
                tmp_top.replace(top_dst)

        return ScalarInterferenceResult(
            ir_root_dir=scoped_ir_root,
            interferences_dir=scoped_ir_root / "canonical_scalar_interferences",
            files_by_d0=files_by_d0,
            sha256_by_relpath=sha_by_rel,
            roundtrip_report={
                "passed": bool(rep.get("all_roundtrips_residual_zero")),
                "total_canon_ints_checked": int(rep.get("total_canon_ints_checked", 0)),
                "checks": rep.get("roundtrip_checks", []),
            },
            leakage_audit={
                "passed": True,
                "files_audited": len(leakage_files),
                "details": leakage_files,
            },
            immutability_report=immut_report,
            raw_families_payload=rep,
            job_id=final_job_id,
        )

    def export_families_and_targets(
        self,
        spec: ProcessCalculationSpec,
        scalar_result: ScalarInterferenceResult,
        work_dir: Path,
    ) -> FamiliesAndTargetsResult:
        out_dir = self.workspace.directory(work_dir)
        raw_fams = scalar_result.raw_families_payload.get("families") or []
        total_checked = int((scalar_result.roundtrip_report or {}).get("total_canon_ints_checked", 0))
        if not raw_fams and total_checked > 0:
            raise ValueError("Cannot export canonical_families.json: zero families detected")

        eps_min = (
            spec.precision_policy.eps_order_min
            if spec.precision_policy.eps_order_min is not None
            else -2 * spec.perturbative_order.loop_order
        )
        eps_max = spec.precision_policy.eps_order_max
        xi_str = spec.physics_scheme.quantum_gauge_xi.strip()
        symbolic_xi = xi_str if (xi_str and not xi_str[0].isdigit()) else None

        specs: list[CanonicalFamilySpec] = []
        targets_meta: dict[str, dict[str, Any]] = {}

        for raw in sorted(raw_fams, key=lambda x: str(x["family_id"])):
            fid = str(raw["family_id"])
            props = tuple(PropagatorDef.from_any(p) for p in raw["propagators"])
            prop_mass_syms: set[str] = set()
            for p in props:
                if p.mass != "0":
                    try:
                        prop_mass_syms.update(extract_symbolic_mass_identifiers(p.mass))
                    except ValueError as exc:
                        raise ValueError(
                            f"Corrupted non-symbolic or numeric propagator mass {p.mass!r} in canonical family {fid}: {exc}"
                        ) from exc
            if symbolic_xi is not None:
                prop_mass_syms.discard(symbolic_xi)

            t_by_d0: dict[int, tuple[tuple[int, ...], ...]] = {}
            for d_str, rows in sorted((raw.get("targets_by_d0") or {}).items(), key=lambda kv: int(kv[0])):
                if rows:
                    d0 = int(d_str)
                    t_by_d0[d0] = tuple(tuple(int(x) for x in r) for r in rows)

            # Drop pairwise-cancelled families that have 0 surviving targets across all channels ([A-P1-6])
            if not t_by_d0:
                continue

            sp_rules_raw = raw.get("scalar_product_rules") or {}
            sp_blob = " ".join(str(v) for v in sp_rules_raw.values())
            non_mass_sp_syms = (
                set(_RESERVED_SP_RULE_TOKENS)
                | set(spec.kinematics.mandelstam_point)
                | set((raw.get("kinematic_point") or {}).keys())
                | {str(p) for p in (raw.get("external_momenta") or [])}
                | {str(k) for k in (raw.get("momentum_conservation") or {}).keys()}
            )
            if symbolic_xi is not None:
                non_mass_sp_syms.add(symbolic_xi)
            ext_leg_masses = {
                tok
                for tok in re.findall(r"[A-Za-z][A-Za-z0-9_]*", sp_blob)
                if tok not in non_mass_sp_syms
            }

            required_masses = prop_mass_syms | ext_leg_masses
            missing_masses = sorted(m for m in required_masses if m not in spec.physics_scheme.masses_GeV)
            if missing_masses:
                raise ValueError(
                    f"Missing required mass symbol(s) {missing_masses} in spec.physics_scheme.masses_GeV "
                    f"for canonical family {fid}"
                )
            mass_vals = {
                m: str(spec.physics_scheme.masses_GeV[m])
                for m in sorted(required_masses)
            }

            sub_by_d0 = raw.get("subsectors_by_d0") or {}
            active_dims = tuple(sorted(t_by_d0.keys()))
            f_meta: dict[str, Any] = {}
            for d0 in active_dims:
                f_meta[str(d0)] = {
                    "required_eps_min": eps_min,
                    "required_eps_max": eps_max,
                    "subsectors": list(sub_by_d0.get(str(d0), [])),
                }
            targets_meta[fid] = f_meta

            specs.append(
                CanonicalFamilySpec(
                    family_id=fid,
                    kira_topology=sanitize_kira_topology_name(fid),
                    loop_momenta=tuple(str(q) for q in raw["loop_momenta"]),
                    external_momenta=tuple(str(p) for p in raw["external_momenta"]),
                    momentum_conservation={str(k): str(v) for k, v in (raw.get("momentum_conservation") or {}).items()},
                    scalar_product_rules={str(k): str(v) for k, v in sp_rules_raw.items()},
                    propagators=props,
                    dimension_channels_active=active_dims,
                    kinematic_point={str(k): str(v) for k, v in (raw.get("kinematic_point") or {}).items()},
                    kinematic_point_group=str(raw.get("kinematic_point_group") or spec.kinematics.kinematic_point_group),
                    family_group=str(raw.get("family_group") or spec.spec_id),
                    i0_prescription=str(raw.get("i0_prescription") or spec.physics_scheme.i0_prescription),
                    mass_values=mass_vals,
                    mass_scheme=spec.physics_scheme.mass_scheme,
                    targets_by_d0=t_by_d0,
                )
            )

        if not specs and total_checked > 0:
            raise ValueError("Cannot export canonical_families.json: CanonInt integrals present but zero active families exported")

        bundle = CanonicalFamilyBundle(families=tuple(specs), targets_metadata=targets_meta)
        fam_path, targ_path = bundle.write_to_dir(out_dir)

        # Immediately verify zero-glue WS-2B reload
        reloaded = CanonicalFamilyBundle.from_files(fam_path, targ_path)
        if len(reloaded.families) != len(specs):
            raise RuntimeError("CanonicalFamilyBundle roundtrip reload mismatch")

        return FamiliesAndTargetsResult(
            canonical_families_path=fam_path,
            canonical_targets_path=targ_path,
            bundle=reloaded,
        )

    def verify_ir_roundtrip_live(
        self,
        spec: ProcessCalculationSpec,
        discovery: DiscoveryPartitionResult,
        canonical_families_path: Path,
        reference_files: Sequence[str | Path],
        work_dir: Path,
        *,
        attempt: str = "v1",
    ) -> dict[str, Any]:
        """Run standalone Wolfram inverse-propagator roundtrip check (used for G1-3 and NC-1B)."""
        out_dir = self.workspace.directory(work_dir)
        model_path = _resolve_repo_or_ws_file(self.root, spec.model.model_path)
        generic_path = _resolve_repo_or_ws_file(self.root, spec.model.generic_model_path)
        abiss_m = self._resolve_abiss_m()
        stage_file = (discovery.backend_stage_dir or (discovery.manifest_path.parent / "abiss_stage")) / "discovery_stage.m"

        fam_p = Path(canonical_families_path)
        ref_files_list = [Path(p) for p in reference_files]
        rt_digest = hashlib.sha256(
            json.dumps(
                {
                    "spec_sha256": spec.spec_sha256(),
                    "canonical_families_sha256": sha256_file(fam_p) if fam_p.is_file() else "MISSING",
                    "manifest_sha256": sha256_file(discovery.manifest_path) if discovery.manifest_path.is_file() else "MISSING",
                    "stage_sha256": sha256_file(stage_file) if stage_file.is_file() else "MISSING",
                    "reference_sha256s": [sha256_file(p) if p.is_file() else f"MISSING:{p}" for p in ref_files_list],
                    "abiss_sha256": sha256_file(abiss_m),
                },
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
        ).hexdigest()[:12]
        scratch_dir = self.workspace.directory(out_dir / "_by_req" / f"rt_{identifier(attempt)}_{rt_digest}")
        req_path = scratch_dir / "rt_request.json"
        rep_path = scratch_dir / "rt_report.json"

        atomic_json(
            req_path,
            {
                "spec_sha256": spec.spec_sha256(),
                "canonical_families_path": str(fam_p),
                "canonical_families_sha256": sha256_file(fam_p) if fam_p.is_file() else "MISSING",
                "manifest_path": str(discovery.manifest_path),
                "manifest_sha256": sha256_file(discovery.manifest_path) if discovery.manifest_path.is_file() else "MISSING",
                "discovery_stage_file": str(stage_file),
                "discovery_stage_sha256": sha256_file(stage_file) if stage_file.is_file() else "MISSING",
                "reference_files": [str(p) for p in reference_files],
                "reference_sha256s": [sha256_file(p) if p.is_file() else f"MISSING:{p}" for p in ref_files_list],
                "scratch_dir": str(scratch_dir),
                "abiss_m": str(abiss_m),
                "abiss_sha256": sha256_file(abiss_m),
                "model_path": str(model_path),
                "generic_model_path": str(generic_path),
            },
        )

        spec_tag = identifier(spec.spec_id[:20])
        job_id = self._job_id_for_request(
            f"ws1-rt-{spec_tag}-{identifier(attempt)}",
            req_path,
            (rep_path,),
        )
        st = self._run_wolfram_job(
            job_id=job_id,
            script_rel=SCRIPT_ROUNDTRIP,
            work_dir=scratch_dir,
            env_extra={
                "HEP_WS1_RT_REQ": str(req_path),
                "HEP_WS1_RT_REP": str(rep_path),
            },
            timeout_seconds=spec.backend.timeout_seconds,
            cpu_ids=spec.backend.cpu_ids,
        )

        rep = read_json(rep_path) if rep_path.is_file() else {"passed": False, "error": st.get("error")}
        rep["job_id"] = st["job_id"]
        rep["job_state"] = st.get("state")
        if st.get("state") != "SUCCEEDED" or not rep_path.is_file() or rep.get("passed") is not True:
            raise CanonicalIRRoundtripError(
                f"Live Wolfram CanonInt inverse-propagator roundtrip failed (job_id={st['job_id']}, state={st.get('state')}): {rep}"
            )
        _verify_report_files(rep, req_path, [fam_p, *ref_files_list])
        return rep

    def _one_loop_regression_request(self, spec: ProcessCalculationSpec, manifest_path: Path,
                                     stage_file: Path, out_dir: Path, cache_dir: Path) -> dict[str, Any]:
        model_path = _resolve_repo_or_ws_file(self.root, spec.model.model_path)
        generic_path = _resolve_repo_or_ws_file(self.root, spec.model.generic_model_path)
        abiss_m = self._resolve_abiss_m()
        tools = self._resolve_amflow_tools()
        if not tools["amflow_m"]:
            raise FileNotFoundError("AMFlow2 not found for 1-loop regression")

        ct_rules_resolved: dict[str, str] = {}
        for xi_k, rel_p in spec.model.ct_rules_by_xi.items():
            ct_rules_resolved[str(xi_k)] = str(_resolve_repo_or_ws_file(self.root, rel_p))

        common_wl = _resolve_repo_or_ws_file(self.root, SCRIPT_COMMON_WL)
        upstream_before = snapshot_file_hashes([
            model_path, generic_path, abiss_m, manifest_path, stage_file, common_wl,
            *(Path(v) for v in ct_rules_resolved.values()), *(Path(v) for v in tools.values() if v),
        ])
        return {
            "spec": spec.model_dump(mode="json"),
            "spec_sha256": spec.spec_sha256(),
            "manifest_path": str(manifest_path),
            "manifest_sha256": sha256_file(manifest_path),
            "discovery_stage_file": str(stage_file),
            "output_root": str(out_dir),
            "work_dir": ".",  # Relative to the request-scoped JobRunner cwd.
            "cache_dir": str(cache_dir),
            "abiss_m": str(abiss_m),
            "abiss_sha256": sha256_file(abiss_m),
            "model_path": str(model_path),
            "generic_model_path": str(generic_path),
            "ct_rules_by_xi": ct_rules_resolved,
            "input_digests": upstream_before,
            "common_wl_sha256": upstream_before[str(common_wl)],
            "script_sha256": sha256_file(_resolve_repo_or_ws_file(self.root, SCRIPT_1L_REGRESS)),
            **tools,
        }

    def run_1loop_uv_and_gauge_regression(
        self,
        spec: ProcessCalculationSpec,
        discovery: DiscoveryPartitionResult,
        work_dir: Path,
        *,
        amflow_cache_dir: Path | None = None,
        attempt: str = "v1",
    ) -> dict[str, Any]:
        """Execute G1-4 universal 1-loop UV & xi_Q=1<->2 gauge-invariance regression through JobRunner."""
        _validate_discovery(spec, discovery)
        out_dir = self.workspace.directory(work_dir)
        stage_file = (discovery.backend_stage_dir or (discovery.manifest_path.parent / "abiss_stage")) / "discovery_stage.m"
        cache_dir = self.workspace.directory(amflow_cache_dir or (out_dir / "amflow_cache"))
        req_base = self._one_loop_regression_request(spec, discovery.manifest_path, stage_file, out_dir, cache_dir)
        req_sha = hashlib.sha256(json.dumps(req_base, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        scoped_dir = self.workspace.directory(out_dir / f"scoped_{req_sha[:16]}")
        req_path = scoped_dir / "regress_1l_request.json"
        rep_path = scoped_dir / "regress_1l_report.json"
        atomic_json(req_path, {**req_base, "request_sha256": req_sha})

        env_extra: dict[str, str] = {
            "HEP_WS1_REG1L_REQ": str(req_path),
            "HEP_WS1_REG1L_REP": str(rep_path),
            "HEP_AMFLOW2_PATH": req_base["amflow_m"],
            "HEP_WOLFRAM_KERNEL": str(self.wolfram_bin),
        }
        if (
            req_base.get("strict_desolver_wl")
            and req_base.get("original_desolver_m")
            and req_base.get("original_cpp_link")
            and Path(req_base["strict_desolver_wl"]).is_file()
            and Path(req_base["original_desolver_m"]).is_file()
            and Path(req_base["original_cpp_link"]).is_file()
        ):
            cpp_ev_dir = self.workspace.directory(scoped_dir / "cpp_evidence")
            strict_dst = scoped_dir / "strict_desolver.wl"
            shutil.copyfile(req_base["strict_desolver_wl"], strict_dst)
            env_extra["HEP_STRICT_DESOLVER"] = str(strict_dst)
            env_extra["HEP_ORIGINAL_DESOLVER"] = req_base["original_desolver_m"]
            env_extra["HEP_ORIGINAL_CPP_LINK"] = req_base["original_cpp_link"]
            env_extra["HEP_CPP_EVIDENCE_DIR"] = str(cpp_ev_dir)
        elif req_base.get("original_desolver_m") and Path(req_base["original_desolver_m"]).is_file():
            env_extra["HEP_ORIGINAL_DESOLVER"] = req_base["original_desolver_m"]

        spec_tag = identifier(spec.spec_id[:20])
        job_id = self._job_id_for_request(
            f"ws1-reg1l-{spec_tag}-{identifier(attempt)}",
            req_path,
            (rep_path,),
        )
        st = self._run_wolfram_job(
            job_id=job_id,
            script_rel=SCRIPT_1L_REGRESS,
            work_dir=scoped_dir,
            env_extra=env_extra,
            timeout_seconds=max(spec.backend.timeout_seconds, 7200),
            cpu_ids=spec.backend.cpu_ids,
        )

        verify_upstream_immutability(req_base["input_digests"])

        rep = read_json(rep_path) if rep_path.is_file() else {}
        if st.get("state") != "SUCCEEDED" or not rep_path.is_file() or rep.get("passed") is not True:
            err_detail = rep.get("error") if rep else st.get("error")
            raise RuntimeError(
                f"1-loop UV/gauge regression failed for {spec.spec_id} (job_id={st['job_id']}, state={st.get('state')}): {err_detail}"
            )
        if (rep.get("request_sha256") != req_sha or rep.get("spec_sha256") != spec.spec_sha256()
                or rep.get("spec_id") != spec.spec_id):
            raise RuntimeError("One-loop regression report does not match its request and process specification")
        rep["job_id"] = st["job_id"]
        rep["job_state"] = st.get("state")
        atomic_json(out_dir / "regress_1l_request.json", {**req_base, "request_sha256": req_sha})
        atomic_json(out_dir / "regress_1l_report.json", rep)
        return rep
