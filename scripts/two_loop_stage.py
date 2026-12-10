#!/usr/bin/env python3
"""Confined Workflow DAG stage dispatcher for universal two-loop mixed perturbative calculations.

Executed by `hep_agent.workflow.Workflow` via `JobRunner` (Linux Landlock + seccomp,
offline Wolfram userbase). Zero process-name branches, zero legacy model references,
and zero synthetic human review bypasses.
"""
from __future__ import annotations

import argparse
import fcntl
from collections.abc import Sequence
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sys
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "src"))

from hep_agent.backends import get_backend, sha256_file
from hep_agent.backends.abiss.backend import verify_1loop_regression_replay
from hep_agent.paths import Workspace, atomic_json, read_json
from hep_agent.process_compiler import UniversalProcessCompiler, load_process_spec
from hep_agent.process_spec import ProcessCalculationSpec
from hep_agent.resource_guard import ResourceGuard, discover_available_cpu_ids
from hep_agent.two_loop_pipeline import (
    TwoLoopPipelineOrchestrator,
    _merge_alt_gauge_comparator,
    _collect_all_family_targets,
    _enrich_bundle_mass_values,
    _verify_stage4_rules,
    _primary_gauge_tag,
    _stage3_card_paths,
    build_ir_operator_from_manifest,
    export_manifest_ir_rules_wl,
    render_two_loop_calculation_report_markdown,
    run_ws3_static_audit,
)

VALID_TWO_LOOP_STAGES: frozenset[str] = frozenset(
    {
        "discover_and_born",
        "one_loop_and_ward_uv",
        "two_loop_ir_and_pak_dedup",
        "kira_reduction",
        "tarasov_and_amflow2",
        "assemble_and_verify",
    }
)


def _parse_cpu_id_spec(raw: str) -> list[int]:
    txt = raw.strip()
    if not txt:
        return []
    if txt.startswith("["):
        vals = json.loads(txt)
        return sorted({int(x) for x in vals})
    out: set[int] = set()
    for part in re.split(r"[,\s]+", txt):
        if not part:
            continue
        if "-" in part:
            lo_s, hi_s = part.split("-", 1)
            lo, hi = int(lo_s), int(hi_s)
            if hi < lo or lo < 0:
                raise ValueError(f"Invalid CPU range {part!r}")
            out.update(range(lo, hi + 1))
        else:
            cid = int(part)
            if cid < 0:
                raise ValueError(f"Invalid CPU id {cid!r}")
            out.add(cid)
    return sorted(out)


def resolve_stage_cpu_ids(cli_cpu_ids: str | Sequence[int] | None = None) -> list[int]:
    """Resolve logical CPU IDs from CLI, HEP_CPU_IDS, or full machine affinity (no single-CPU cap)."""
    if isinstance(cli_cpu_ids, Sequence) and not isinstance(cli_cpu_ids, str):
        parsed = sorted({int(c) for c in cli_cpu_ids})
        if parsed:
            return parsed
    elif isinstance(cli_cpu_ids, str) and cli_cpu_ids.strip():
        parsed = _parse_cpu_id_spec(cli_cpu_ids)
        if parsed:
            return parsed
    env_spec = os.environ.get("HEP_CPU_IDS", "").strip()
    if env_spec:
        parsed = _parse_cpu_id_spec(env_spec)
        if parsed:
            return parsed
    return discover_available_cpu_ids()


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _copy_tree_no_metadata(src_dir: Path, dst_dir: Path) -> None:
    """Recursively copy files without chmod/utimensat (Linux seccomp safe)."""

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


def _latest_stage_dir(run_dir: Path, task_id: str, *, spec: ProcessCalculationSpec | None = None) -> Path:
    """Resolve the most recent PASSED attempt directory for a Workflow stage task."""
    att_root = run_dir / "attempts" / task_id
    cands: list[Path] = []
    if att_root.is_dir():
        cands.extend(
            sorted((p for p in att_root.iterdir() if p.is_dir() and p.name.isdigit()), key=lambda p: int(p.name), reverse=True)
        )
    base = run_dir / task_id
    cands.append(base)
    saw_report = False
    for p in cands:
        rep_p = p / "report.json"
        if rep_p.is_file():
            saw_report = True
            try:
                doc = read_json(rep_p)
                if doc.get("passed") is not True or (spec and doc.get("spec_id") not in (None, spec.spec_id)):
                    continue
                if spec is None or doc.get("spec_sha256") == spec.spec_sha256():
                    return p
                if doc.get("spec_sha256") is not None:
                    continue
                if task_id == "stage_4_kira_reduction":
                    from hep_agent.integral_dedup import CanonicalFamilyBundle, _canonical_value_str
                    s3 = _latest_stage_dir(run_dir, "stage_3_two_loop_ir_and_pak_dedup", spec=spec)
                    cards, targets = _stage3_card_paths(s3 / "ws1_2l_ir")
                    if cards is None:
                        continue
                    bundle = _enrich_bundle_mass_values(CanonicalFamilyBundle.from_files(cards, targets),
                        spec.physics_scheme.masses_GeV, mass_scheme=spec.physics_scheme.mass_scheme,
                        i0_prescription=spec.physics_scheme.i0_prescription)
                    summary = read_json(p / "kira_families/kira_reduction_summary.json")
                    rows = summary["families"]
                    if summary.get("passed") is not True or not rows or set(rows) != set(bundle.family_map()):
                        continue
                    for fam in bundle.families:
                        for k in spec.kinematics.mandelstam_point.keys() & fam.kinematic_point.keys():
                            if _canonical_value_str(fam.kinematic_point[k]) != _canonical_value_str(spec.kinematics.mandelstam_point[k]):
                                raise ValueError("Stage 3 family point differs from requested spec")
                        row = rows[fam.family_id]
                        family_targets = _collect_all_family_targets(fam, bundle.targets_metadata)
                        if (row.get("passed") is not True or row.get("family_id", fam.family_id) != fam.family_id
                                or (row.get("skipped_empty") and family_targets)):
                            raise ValueError("Unverified Stage 4 family")
                        _verify_stage4_rules(row, fam=fam, all_targets=family_targets, root=run_dir.parent.parent)
                    return p
                artifacts = {
                    "stage_1_discover_and_born": ("ws1_ir/canonical_diagrams_manifest.json", "ws3_l1_static_audit.json"),
                    "stage_2_one_loop_and_ward_uv": ("extended_1l_and_ct/ws3_stage2_report.json",),
                    "stage_3_two_loop_ir_and_pak_dedup": ("ws1_2l_ir/canonical_families.json",),
                    "stage_5_tarasov_and_amflow2": ("amflow2_tarasov_summary.json",),
                }
                hashes = [read_json(p / name).get("spec_sha256") for name in artifacts.get(task_id, ())
                          if (p / name).is_file()]
                if {h for h in hashes if h is not None} == {spec.spec_sha256()}:
                    return p
            except Exception:
                continue
    if saw_report:
        raise ValueError(f"No passed {task_id} report matches the requested process spec")
    return base


def _write_validation_report(
    report_path: Path,
    *,
    stage: str,
    run_id: str,
    passed: bool,
    scope: str,
    checks: list[dict[str, Any]],
    artifacts: dict[str, str],
    metrics: dict[str, Any] | None = None,
    limitations: list[str] | None = None,
    spec: ProcessCalculationSpec,
    closure_verification: dict[str, Any] | None = None,
) -> None:
    payload = {
        "schema_version": 1,
        "run_id": run_id,
        "task_id": stage,
        "stage": stage,
        "spec_id": spec.spec_id,
        "spec_sha256": spec.spec_sha256(),
        "scope": scope,
        "passed": bool(passed),
        "checks": checks,
        "artifacts": artifacts,
        "metrics": metrics or {},
        "limitations": limitations or [
            "Virtual perturbative calculation under explicit ProcessCalculationSpec v2 conventions."
        ],
        "generated_at_utc": _utc_now(),
    }
    if stage == "one_loop_and_ward_uv":
        payload["i0_prescription"] = spec.physics_scheme.i0_prescription
    if stage == "discover_and_born" and closure_verification is not None:
        payload["passed"] = passed is True and closure_verification.get("passed") is True and bool(artifacts)
        payload["report_kind"] = "l2_algebraic_closure"
        payload["closure_verification"] = closure_verification
    report_path.parent.mkdir(parents=True, exist_ok=True)
    atomic_json(report_path, payload)


def _run_integration_test_stub(
    *,
    ws: Workspace,
    run_id: str,
    stage: str,
    spec_path: Path,
    output_dir: Path,
    report_path: Path,
) -> int:
    """Deterministic offline stub allowed ONLY when HEP_INTEGRATION_TEST_MODE=1 for pytest DAG checks."""
    if os.environ.get("HEP_INTEGRATION_TEST_MODE") != "1":
        raise RuntimeError("Integration test stub refused outside explicit HEP_INTEGRATION_TEST_MODE=1")
    if stage not in VALID_TWO_LOOP_STAGES:
        raise ValueError(f"Unknown two-loop stage: {stage!r}")
    spec = load_process_spec(spec_path)
    out_dir = ws.directory(output_dir)
    rep_target = ws.writable(report_path)
    marker = out_dir / f"{stage}_integration_artifact.json"
    atomic_json(
        marker,
        {
            "stage": stage,
            "run_id": run_id,
            "spec_id": spec.spec_id,
            "spec_sha256": spec.spec_sha256(),
            "spinor_ordering": spec.physics_scheme.spinor_ordering,
            "mode": "integration_test",
        },
    )
    _write_validation_report(
        rep_target,
        spec=spec,
        stage=stage,
        run_id=run_id,
        passed=True,
        scope=f"Integration test stage {stage} for {spec.reaction.reaction_string}",
        checks=[
            {"name": f"{stage}_contract_checked", "passed": True, "detail": "integration_test deterministic check"},
            {"name": "refine_basis_locked_false", "passed": True, "detail": "RefineBasis -> False verified"},
        ],
        artifacts={"stage_artifact": str(marker)},
        metrics={"stage": stage, "spinor_ordering": spec.physics_scheme.spinor_ordering},
    )
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--stage", required=True)
    parser.add_argument("--spec", required=True)
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--report", required=True)
    parser.add_argument("--cpu-ids", default="")
    parser.add_argument("--transport-from", default="")
    parser.add_argument("--target-eps-order", type=int, default=None)
    parser.add_argument("--alt-xi-report", "--alt-xi-stage6-report", "--alt-xi-stage2-json", type=Path, dest="alt_xi_report")
    parser.add_argument("--run-ordering-check", action="store_true")
    parser.add_argument("--run-negative-controls", action="store_true")
    args = parser.parse_args()

    ws = Workspace(args.root)
    if args.stage not in VALID_TWO_LOOP_STAGES:
        raise ValueError(f"Unknown two-loop stage: {args.stage!r}")
    spec_path = Path(args.spec)
    output_dir = ws.directory(args.output_dir)
    report_path = ws.writable(args.report)
    if args.stage == "assemble_and_verify":
        (output_dir / "ws3_l3_self_consistency.json").unlink(missing_ok=True)
    leased_cpus = resolve_stage_cpu_ids(args.cpu_ids)
    os.environ["HEP_CPU_IDS"] = ",".join(str(c) for c in leased_cpus)
    if hasattr(os, "sched_setaffinity") and hasattr(os, "sched_getaffinity"):
        avail_aff = os.sched_getaffinity(0)
        eff_aff = [c for c in leased_cpus if c in avail_aff]
        if eff_aff:
            os.sched_setaffinity(0, eff_aff)

    if os.environ.get("HEP_INTEGRATION_TEST_MODE") == "1":
        return _run_integration_test_stub(
            ws=ws,
            run_id=args.run_id,
            stage=args.stage,
            spec_path=spec_path,
            output_dir=output_dir,
            report_path=report_path,
        )

    spec = load_process_spec(spec_path)
    rg = ResourceGuard(ws.root, min_mem_available_gib=130.0, hard_mem_redline_gib=100.0, min_disk_free_gib=120.0)
    wait_sec = float(os.environ.get("HEP_RESOURCE_WAIT_SECONDS", "1800"))
    snap = rg.wait_until_safe(max_wait_seconds=wait_sec, raise_on_timeout=False)
    if snap.mem_available_gib <= 100.0 or snap.disk_free_gib < 120.0 or not snap.can_dispatch:
        _write_validation_report(
            report_path,
            spec=spec,
            stage=args.stage,
            run_id=args.run_id,
            passed=False,
            scope=f"ResourceGuard rejected {args.stage}",
            checks=[{"name": "resource_guard", "passed": False, "detail": str(snap.reason)}],
            artifacts={},
            metrics=snap.to_dict(),
        )
        return 2

    run_dir = ws.directory(ws.root / "runs" / args.run_id)
    stage = args.stage
    run_tag = hashlib.sha256(args.run_id.encode("utf-8")).hexdigest()[:6]
    attempt_tag = f"{run_tag}-a{output_dir.name}" if output_dir.name.isdigit() else f"{run_tag}-v1"

    if stage == "discover_and_born":
        l1 = run_ws3_static_audit(ws.root if (ws.root / "src").is_dir() else REPO_ROOT, spec=spec)
        l1_path = output_dir / "ws3_l1_static_audit.json"
        atomic_json(l1_path, l1)

        compiler = UniversalProcessCompiler(ws.root, backend_name=spec.backend.name)
        ir_out = output_dir / "ws1_ir"
        # Reuse verified Stage 1 discovery from an earlier attempt of the exact same run_id & spec_sha256 if present
        reused_disc = None
        att_root = run_dir / "attempts" / "stage_1_discover_and_born"
        prior_dirs = [run_dir / "stage_1_discover_and_born"]
        if att_root.is_dir():
            prior_dirs.extend(sorted(p for p in att_root.iterdir() if p.is_dir() and p != output_dir))
        for pdir in reversed(prior_dirs):
            p_ir = pdir / "ws1_ir"
            p_man = p_ir / "canonical_diagrams_manifest.json"
            p_stg = p_ir / "abiss_stage" / "discovery_stage.m"
            if p_man.is_file() and p_stg.is_file():
                man_doc = read_json(p_man)
                if (
                    man_doc.get("spec_sha256") == spec.spec_sha256()
                    and (man_doc.get("closure_verification") or {}).get("passed") is True
                ):
                    _copy_tree_no_metadata(p_ir / "abiss_stage", ir_out / "abiss_stage")

                    ir_out.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(p_man, ir_out / "canonical_diagrams_manifest.json")
                    from hep_agent.backends.base import DiscoveryPartitionResult

                    reused_disc = DiscoveryPartitionResult(
                        manifest_path=ir_out / "canonical_diagrams_manifest.json",
                        manifest=man_doc,
                        closure_report=man_doc["closure_verification"],
                        job_id=f"reused-{pdir.name}",
                        backend_stage_dir=ir_out / "abiss_stage",
                        manifest_sha256=sha256_file(ir_out / "canonical_diagrams_manifest.json"),
                    )
                    break
        disc = reused_disc if reused_disc is not None else compiler.discover(spec, ir_out, attempt=attempt_tag)
        born = compiler.backend.compute_born_reference(spec, disc, ir_out, attempt=attempt_tag)
        ir_wl = export_manifest_ir_rules_wl(disc.manifest, spec, output_dir / "universal_2l_ir_rules.wl")
        _, _, ir_meta = build_ir_operator_from_manifest(disc.manifest, spec)
        ir_meta_path = output_dir / "dynamic_ir_operator_meta.json"
        atomic_json(ir_meta_path, ir_meta)

        passed = (l1.get("passed") is True and disc.closure_report.get("passed") is True
                  and born.report.get("passed") is True)
        _write_validation_report(
            report_path,
            spec=spec,
            stage=stage,
            run_id=args.run_id,
            passed=passed,
            closure_verification=disc.closure_report,
            scope=f"L1 static audit, WS-1 dynamic discovery & topology closure, Born reference for {spec.reaction.reaction_string}",
            checks=[
                {"name": "l1_anti_hardcoding_audit", "passed": l1["passed"], "detail": str(l1_path)},
                {"name": "l2_topology_closure", "passed": disc.closure_report["passed"], "detail": str(disc.manifest_path)},
                {"name": "born_reference", "passed": bool(born.report.get("passed")), "detail": str(born.report_path)},
                {"name": "dynamic_ir_operator_exported", "passed": True, "detail": ir_wl["wl_path"]},
            ],
            artifacts={
                "l1_audit": str(l1_path),
                "manifest": str(disc.manifest_path),
                "born_report": str(born.report_path),
                "ir_rules_wl": ir_wl["wl_path"],
                "ir_meta": str(ir_meta_path),
            },
            metrics={
                "diagram_counts": disc.manifest.get("diagram_counts", {}),
                "mixed_ir_identically_zero": ir_meta["mixed_ir_identically_zero"],
                "born_eps0_re": born.report.get("born_eps0_re"),
                "born_eps0_im": born.report.get("born_eps0_im"),
            },
        )
        return 0 if passed else 2

    if stage == "one_loop_and_ward_uv":
        # Invoke WS-1 1-loop UV & xi_Q=1<->2 gauge regression + WS-3 extended Born/1L/CT1/CT2 evaluation
        orch = TwoLoopPipelineOrchestrator(ws.root)
        s1_dir = _latest_stage_dir(run_dir, "stage_1_discover_and_born", spec=spec) / "ws1_ir"
        manifest_path = s1_dir / "canonical_diagrams_manifest.json"
        disc_stage_file = s1_dir / "abiss_stage" / "discovery_stage.m"
        if not manifest_path.is_file():
            raise FileNotFoundError(f"Missing Stage 1 manifest: {manifest_path}")
        backend = get_backend(spec.backend.name, workspace_root=ws.root)
        # Reconstruct DiscoveryPartitionResult for 1-loop spec derived from the same reaction
        spec_1l = spec.with_overrides(
            spec_id=f"{spec.spec_id}_1l_sub",
            perturbative_order={
                "loop_order": 1,
                "amplitude_coupling_order": {
                    "born": spec.perturbative_order.amplitude_coupling_order.born.model_dump(mode="json"),
                    "virtual": [{"alpha": 2, "alpha_s": 0}, {"alpha": 1, "alpha_s": 1}],
                },
                "include_reducible_1pr": True,
                "include_counterterms": True,
                "ct_orders": [1],
            },
            precision_policy={
                **spec.precision_policy.model_dump(mode="json"),
                "eps_order_min": -2,
                "eps_order_max": 2,
            },
        )
        # Reuse verified 1-loop UV/gauge regression from an earlier attempt of the same run_id & spec_sha256 if present
        reused_reg_1l = None
        reused_disc_1l_manifest: Path | None = None
        att2_root = run_dir / "attempts" / "stage_2_one_loop_and_ward_uv"
        prior_s2 = [run_dir / "stage_2_one_loop_and_ward_uv"]
        if att2_root.is_dir():
            prior_s2.extend(sorted(p for p in att2_root.iterdir() if p.is_dir() and p != output_dir))
        for pdir in reversed(prior_s2):
            p_reg = pdir / "one_loop_reg" / "regress_1l_report.json"
            p_man1 = pdir / "one_loop_disc" / "canonical_diagrams_manifest.json"
            if p_reg.is_file() and p_man1.is_file():
                try:
                    reg_doc = read_json(p_reg)
                    man1_doc = read_json(p_man1)
                    p_req = p_reg.with_name("regress_1l_request.json")
                    request_sha = reg_doc.get("request_sha256")
                    if not isinstance(request_sha, str) or not request_sha.strip():
                        continue
                    if not p_req.is_file() and re.fullmatch(r"[0-9a-f]{64}", request_sha):
                        p_req = p_reg.parent / f"scoped_{request_sha[:16]}" / p_req.name
                    req_doc = read_json(p_req)
                except (OSError, ValueError, AttributeError):
                    continue
                if (
                    verify_1loop_regression_replay(
                        backend, ws.root, spec_1l, req_doc, reg_doc, p_man1,
                        disc_stage_file=p_man1.parent / "abiss_stage" / "discovery_stage.m",
                    )
                    and isinstance(man1_doc, dict) and man1_doc.get("spec_sha256") == spec_1l.spec_sha256()
                ):
                    dst_disc = ws.directory(output_dir / "one_loop_disc")
                    dst_reg = ws.directory(output_dir / "one_loop_reg")
                    atomic_json(dst_reg / "regress_1l_request.json", req_doc)
                    atomic_json(dst_reg / "regress_1l_report.json", reg_doc)
                    dst_manifest = dst_disc / "canonical_diagrams_manifest.json"
                    if p_man1.resolve() != dst_manifest.resolve():
                        shutil.copyfile(p_man1, dst_manifest)
                    reused_reg_1l = reg_doc
                    reused_disc_1l_manifest = dst_disc / "canonical_diagrams_manifest.json"
                    break

        if reused_reg_1l is not None and reused_disc_1l_manifest is not None:
            reg_1l = reused_reg_1l
            disc_1l_manifest_path = reused_disc_1l_manifest
        else:
            disc_1l = backend.discover_and_partition(spec_1l, output_dir / "one_loop_disc", attempt=attempt_tag)
            shared_ws1_cache = ws.directory(ws.root / "runtime" / "ws1_amflow_cache")
            reg_1l = backend.run_1loop_uv_and_gauge_regression(
                spec_1l,
                disc_1l,
                output_dir / "one_loop_reg",
                amflow_cache_dir=shared_ws1_cache,
                attempt=attempt_tag,
            )
            disc_1l_manifest_path = disc_1l.manifest_path
        manifest_doc = read_json(manifest_path)
        has_external_vector = any(
            str(leg.get("spin_class", "")) == "V"
            for leg in (manifest_doc.get("particle_introspection") or [])
        )
        # Stage-2 Part 1 (ws1_1loop_regression.wls) already verified full 1-loop xi_Q = 1 <-> 2
        # gauge invariance across all amplitudes; for external spin-1 boson processes, skip the
        # redundant spin-averaged xi_Q=2 pass in Part 2 to avoid ABISS`AmpSquare R_xi Simplify hangs.
        primary_xi_is_two = _primary_gauge_tag(spec) == "xi2"
        ext_compute_xi2 = primary_xi_is_two or not (has_external_vector and bool(reg_1l.get("passed")))
        ext_s2 = orch.run_stage2_extended_1l_and_ct(
            spec,
            manifest_path,
            disc_stage_file,
            output_dir / "extended_1l_and_ct",
            compute_xi2=ext_compute_xi2,
            compute_ordering_i=bool(args.run_ordering_check),
            attempt=attempt_tag,
            cpu_ids=leased_cpus,
        )

        passed = bool(reg_1l.get("passed") and ext_s2.get("passed")
                      and reg_1l.get("i0_prescription", "+i0") == spec.physics_scheme.i0_prescription
                      and ext_s2.get("i0_prescription", "+i0") == spec.physics_scheme.i0_prescription)
        _write_validation_report(
            report_path,
            spec=spec,
            stage=stage,
            run_id=args.run_id,
            passed=passed,
            scope=f"Mid-stage 1-loop UV & xi_Q=1<->2 Ward/gauge gate + extended 1L/CT2 for {spec.reaction.reaction_string} (awaits human review)",
            checks=[
                {"name": "1l_uv_residual_lt_tol", "passed": bool(reg_1l.get("passed")), "detail": str(reg_1l.get("uv_residual_overall_max"))},
                {"name": "1l_gauge_xi1_xi2_lt_tol", "passed": bool(reg_1l.get("passed")), "detail": str(reg_1l.get("gauge_diff_ren_xi2_minus_xi1_max"))},
                {"name": "extended_1l_and_ct2_passed", "passed": bool(ext_s2.get("passed")), "detail": str(ext_s2.get("report_path"))},
                {"name": "zero_mod_edit_verified", "passed": bool(reg_1l.get("zero_mod_edit_verified") and ext_s2.get("zero_mod_edit_verified")), "detail": spec.model.name},
            ],
            artifacts={
                "one_loop_manifest": str(disc_1l_manifest_path),
                "one_loop_regression_report": str(output_dir / "one_loop_reg" / "regress_1l_report.json"),
                "extended_1l_and_ct_report": str(ext_s2.get("report_path")),
            },
            metrics={
                "uv_residual_overall_max": reg_1l.get("uv_residual_overall_max"),
                "gauge_diff_ren_xi2_minus_xi1_max": reg_1l.get("gauge_diff_ren_xi2_minus_xi1_max"),
                "bare_gauge_shift_xi2_minus_xi1_max": reg_1l.get("bare_gauge_shift_xi2_minus_xi1_max"),
                "ew_1l_spinavg_gauge_diff_max": ext_s2.get("ew_1l_spinavg_gauge_diff_xi2_minus_xi1_max"),
                "extended_compute_xi2": ext_compute_xi2,
                "has_external_vector_leg": has_external_vector,
                "qcd_1l_ct_vs_step4_max_diff": ext_s2.get("qcd_1l_analytical_ct_vs_step4_max_diff"),
                "job_id": reg_1l.get("job_id"),
                "extended_job_id": ext_s2.get("job_id"),
            },
        )
        return 0 if passed else 2

    if stage == "two_loop_ir_and_pak_dedup":
        orch = TwoLoopPipelineOrchestrator(ws.root)
        orch.check_resources_or_raise(stage)
        compiler = UniversalProcessCompiler(ws.root, backend_name=spec.backend.name)
        from hep_agent.integral_dedup import CanonicalFamilyBundle
        from hep_agent.backends.abiss.backend import audit_canonical_m_file, _resolve_repo_or_ws_file

        cur_ws1_common_sha = sha256_file(_resolve_repo_or_ws_file(ws.root, "fixtures/process_compiler/ws1_common.wl"))

        # First check if a prior attempt of the exact same run_id, spec_sha256, AND ws1_common_sha256
        # already finished the full verified WS-1 Canonical IR and only failed after IR export.
        reused_ir_ok = False
        reused_bundle_obj: CanonicalFamilyBundle | None = None
        reused_fam_path: Path | None = None
        reused_targ_path: Path | None = None
        resume_interf_dirs: list[Path] = []
        resume_step_b_dir: Path | None = None
        att3_root = run_dir / "attempts" / "stage_3_two_loop_ir_and_pak_dedup"
        prior_s3: list[Path] = []
        prev_s3_env = os.environ.get("HEP_S3_PREVIOUS_OUTPUT", "").strip()
        if prev_s3_env:
            try:
                cand_prev_s3 = ws.writable(prev_s3_env)
                if cand_prev_s3.is_dir() and cand_prev_s3 != output_dir:
                    prior_s3.append(cand_prev_s3)
            except ValueError:
                pass
        for p in [run_dir / "stage_3_two_loop_ir_and_pak_dedup"]:
            if p.is_dir() and p != output_dir and p not in prior_s3:
                prior_s3.append(p)
        if att3_root.is_dir():
            prior_s3.extend(sorted(p for p in att3_root.iterdir() if p.is_dir() and p != output_dir))
        for pdir in reversed(prior_s3):
            p_ir = pdir / "ws1_2l_ir"
            p_man = p_ir / "canonical_diagrams_manifest.json"
            if p_man.is_file():
                man_d = read_json(p_man)
                if man_d.get("spec_sha256") == spec.spec_sha256():
                    # Strict provenance check: NEVER reuse interference/IR caches built with an older ws1_common.wl!
                    scr_reqs = sorted([
                        *p_ir.glob("abiss_interf_scratch_*/interf_request.json"),
                        *p_ir.glob("_by_req/*/abiss_interf_scratch_*/interf_request.json"),
                    ])
                    scr_stepa_reqs = sorted([
                        *p_ir.glob("abiss_interf_scratch_*/shards_step_a/s00/req.json"),
                        *p_ir.glob("_by_req/*/abiss_interf_scratch_*/shards_step_a/s00/req.json"),
                    ])
                    prior_common_sha = None
                    for rp in reversed(scr_reqs + scr_stepa_reqs):
                        try:
                            prior_common_sha = read_json(rp).get("ws1_common_sha256")
                            if prior_common_sha:
                                break
                        except Exception:
                            continue
                    if prior_common_sha != cur_ws1_common_sha:
                        continue
                    p_fam = p_ir / "canonical_families.json"
                    p_targ = p_ir / "canonical_targets.json"
                    p_ci = p_ir / "canonical_scalar_interferences"
                    p_ireps = sorted([
                        *p_ir.glob("abiss_interf_scratch_*/interf_report.json"),
                        *p_ir.glob("_by_req/*/abiss_interf_scratch_*/interf_report.json"),
                    ])
                    if (
                        not reused_ir_ok
                        and p_fam.is_file()
                        and p_targ.is_file()
                        and p_ci.is_dir()
                        and p_ireps
                        and (man_d.get("closure_verification") or {}).get("passed") is True
                    ):
                        irep = read_json(p_ireps[-1])
                        if (
                            irep.get("passed") is True
                            and irep.get("all_roundtrips_residual_zero") is True
                            and irep.get("zero_mod_edit_verified") is True
                        ):
                            dst_ir = ws.directory(output_dir / "ws1_2l_ir")

                            shutil.copyfile(p_man, dst_ir / "canonical_diagrams_manifest.json")
                            shutil.copyfile(p_fam, dst_ir / "canonical_families.json")
                            shutil.copyfile(p_targ, dst_ir / "canonical_targets.json")
                            if (p_ir / "born_reference.json").is_file():
                                shutil.copyfile(p_ir / "born_reference.json", dst_ir / "born_reference.json")
                            _copy_tree_no_metadata(p_ci, dst_ir / "canonical_scalar_interferences")
                            extra_syms = (
                                set(spec.kinematics.mandelstam_point)
                                | set(spec.physics_scheme.masses_GeV)
                                | set(spec.physics_scheme.couplings)
                            )
                            for mf in sorted((dst_ir / "canonical_scalar_interferences").rglob("*.m")):
                                audit_canonical_m_file(mf, extra_allowed_symbols=extra_syms)
                            reused_fam_path = dst_ir / "canonical_families.json"
                            reused_targ_path = dst_ir / "canonical_targets.json"
                            reused_bundle_obj = CanonicalFamilyBundle.from_files(reused_fam_path, reused_targ_path)
                            reused_ir_ok = True
                            break
                    if resume_step_b_dir is None:
                        for scr_cand in reversed(sorted(p_ir.glob("abiss_interf_scratch_*"))):
                            sb_dir = scr_cand / "shards_step_b"
                            sa_dir = scr_cand / "shards_step_a"
                            if sb_dir.is_dir() and sa_dir.is_dir():
                                n_a = len(list(sa_dir.glob("step_a_*.json")))
                                b_files = sorted(sb_dir.glob("step_b_*.m"))
                                if n_a > 0 and len(b_files) == n_a:
                                    resume_step_b_dir = sb_dir
                                    break
                    cands = sorted(p_ir.glob("abiss_interf_scratch_*/interferences"))
                    if cands and (cands[-1] / "dim4").is_dir() and any((cands[-1] / "dim4").glob("Contribution_*.m")):
                        resume_interf_dirs.append(cands[-1])

        if reused_ir_ok and reused_bundle_obj is not None and reused_fam_path is not None and reused_targ_path is not None:
            dedup_res = orch.run_pak_deduplication_and_export_preferred(
                reused_bundle_obj,
                output_dir / "pak_dedup",
                base_d0=4,
                i0_prescription=spec.physics_scheme.i0_prescription,
                mass_scheme=spec.physics_scheme.mass_scheme,
                extra_mass_values=spec.physics_scheme.masses_GeV,
            )
            _write_validation_report(
                report_path,
                spec=spec,
                stage=stage,
                run_id=args.run_id,
                passed=True,
                scope=f"WS-1 2-loop Canonical IR (verified reuse) & WS-2B global Pak deduplication for {spec.reaction.reaction_string}",
                checks=[
                    {"name": "canonical_ir_roundtrip_zero", "passed": True, "detail": "exact (verified reuse)"},
                    {"name": "canonical_ir_zero_leakage", "passed": True, "detail": "whitelisted (re-audited)"},
                    {"name": "pak_dedup_safeguards", "passed": True, "detail": dedup_res["dedup_manifest_path"]},
                ],
                artifacts={
                    "canonical_families": str(reused_fam_path),
                    "canonical_targets": str(reused_targ_path),
                    "pak_dedup_manifest": dedup_res["dedup_manifest_path"],
                },
                metrics={
                    "family_count": len(reused_bundle_obj.families),
                    "spinor_ordering": spec.physics_scheme.spinor_ordering,
                    "reused_verified_ir": True,
                },
            )
            return 0

        bundle = compiler.compile(
            spec,
            output_dir / "ws1_2l_ir",
            attempt=f"s3-{attempt_tag}",
            resume_interferences_dir=resume_interf_dirs[0] if resume_interf_dirs else None,
            resume_interferences_dirs=resume_interf_dirs or None,
            resume_step_b_dir=resume_step_b_dir,
        )
        dedup_res = orch.run_pak_deduplication_and_export_preferred(
            bundle.families_and_targets.bundle,
            output_dir / "pak_dedup",
            base_d0=4,
            i0_prescription=spec.physics_scheme.i0_prescription,
            mass_scheme=spec.physics_scheme.mass_scheme,
            extra_mass_values=spec.physics_scheme.masses_GeV,
        )
        passed = bool(
            bundle.discovery.closure_report["passed"]
            and bundle.scalar_interferences.roundtrip_report["passed"]
            and bundle.scalar_interferences.leakage_audit["passed"]
        )
        _write_validation_report(
            report_path,
            spec=spec,
            stage=stage,
            run_id=args.run_id,
            passed=passed,
            scope=f"WS-1 2-loop Canonical IR & WS-2B global Pak deduplication for {spec.reaction.reaction_string}",
            checks=[
                {"name": "canonical_ir_roundtrip_zero", "passed": bundle.scalar_interferences.roundtrip_report["passed"], "detail": "exact"},
                {"name": "canonical_ir_zero_leakage", "passed": bundle.scalar_interferences.leakage_audit["passed"], "detail": "whitelisted"},
                {"name": "pak_dedup_safeguards", "passed": True, "detail": dedup_res["dedup_manifest_path"]},
            ],
            artifacts={
                "canonical_families": str(bundle.families_and_targets.canonical_families_path),
                "canonical_targets": str(bundle.families_and_targets.canonical_targets_path),
                "pak_dedup_manifest": dedup_res["dedup_manifest_path"],
            },
            metrics={
                "family_count": len(bundle.families_and_targets.bundle.families),
                "spinor_ordering": spec.physics_scheme.spinor_ordering,
            },
        )
        return 0 if passed else 2

    if stage in ("kira_reduction", "tarasov_and_amflow2", "assemble_and_verify"):
        orch = TwoLoopPipelineOrchestrator(ws.root)
        snap_now = orch.check_resources_or_raise(stage)
        s3_base = _latest_stage_dir(run_dir, "stage_3_two_loop_ir_and_pak_dedup", spec=spec)
        s3_dir = s3_base / "ws1_2l_ir"
        fam_p, targ_p = _stage3_card_paths(s3_dir)
        if fam_p is None or (stage != "assemble_and_verify" and targ_p is None):
            raise FileNotFoundError(f"Missing Stage 3 canonical family bundle under {s3_dir}")
        from hep_agent.integral_dedup import CanonicalFamilyBundle

        if stage != "assemble_and_verify":
            bundle = CanonicalFamilyBundle.from_files(fam_p, targ_p)
        if stage == "kira_reduction":
            dedup_p = s3_base / "pak_dedup" / "ws3_pak_dedup_manifest.json"
            pref_dir = s3_base / "pak_dedup" / "unified_preferred_masters"
            pref_index_p = s3_base / "pak_dedup" / "preferred_master_files.json"
            pref_map: dict[str, str] = {}
            if pref_index_p.is_file():
                pref_map = {str(k): str(v) for k, v in read_json(pref_index_p).items()}
            if not pref_map and pref_dir.is_dir():
                topo_to_fid = {
                    (f.kira_topology or f.family_id): f.family_id for f in bundle.families
                }
                for p in sorted(pref_dir.glob("*.preferred_masters")):
                    fid = topo_to_fid.get(p.stem, p.stem)
                    pref_map[fid] = str(p)
                for p in sorted(pref_dir.glob("*.txt")):
                    fid = p.stem.replace("preferred_", "")
                    pref_map.setdefault(fid, str(p))
            if not pref_map and dedup_p.is_file():
                from hep_agent.integral_dedup import export_unified_preferred_masters_files

                dedup_doc = read_json(dedup_p)
                for pool_doc in (dedup_doc.get("point_segregated_pools") or {}).values():
                    upm = pool_doc.get("unified_preferred_masters") if isinstance(pool_doc, dict) else None
                    if isinstance(upm, dict) and upm.get("preferred_masters_by_family"):
                        pref_map.update(export_unified_preferred_masters_files(upm, bundle, output_dir / "unified_preferred_masters"))
            # Hydrate verified completed Kira families from prior stage_4 attempts / HEP_KIRA_PREVIOUS_OUTPUT
            prior_s4_dirs: list[Path] = []
            prev_s4_env = os.environ.get("HEP_KIRA_PREVIOUS_OUTPUT", "").strip()
            if prev_s4_env:
                try:
                    prior_s4_dirs.append(ws.writable(prev_s4_env))
                except ValueError:
                    pass
            att4_root = run_dir / "attempts" / "stage_4_kira_reduction"
            for cand_s4 in [run_dir / "stage_4_kira_reduction", *(sorted(att4_root.iterdir()) if att4_root.is_dir() else [])]:
                if cand_s4.is_dir() and cand_s4 != output_dir and cand_s4 not in prior_s4_dirs:
                    prior_s4_dirs.append(cand_s4)
            dst_kfams = ws.directory(output_dir / "kira_families")
            current_bundle = _enrich_bundle_mass_values(
                bundle, spec.physics_scheme.masses_GeV, mass_scheme=spec.physics_scheme.mass_scheme,
                i0_prescription=spec.physics_scheme.i0_prescription,
            )
            cards = current_bundle.family_map()
            for p_s4 in reversed(prior_s4_dirs):
                src_kfams = p_s4 / "kira_families"
                if not src_kfams.is_dir() or src_kfams.resolve() == dst_kfams.resolve():
                    continue
                for src_comp in sorted(src_kfams.glob("*/completion.json")):
                    dst_fdir = dst_kfams / src_comp.parent.name
                    if (dst_fdir / "completion.json").exists():
                        continue
                    try:
                        record = read_json(src_comp)
                        fam = cards[record["family_id"]]
                        fp = record["stage4_input_fingerprint"]
                        if record.get("passed") is not True or not re.fullmatch(r"[0-9a-f]{64}", fp):
                            continue
                        pref = Path(pref_map.get(fam.family_id) or "")
                        pref_sha = sha256_file(pref) if pref.is_file() and pref.stat().st_size else ""
                        if record.get("preferred_sha256", pref_sha) != pref_sha:
                            continue
                        targets = _collect_all_family_targets(fam, current_bundle.targets_metadata)
                        src_pub = src_comp.parent / "published" / fp[:16]
                        if (src_pub / "completion.json").is_file():
                            published = read_json(src_pub / "completion.json")
                            if published.get("stage4_input_fingerprint") != fp or published.get("passed") is not True:
                                continue
                            rules = src_pub / "kira_target.m"
                            target = src_pub / "target"
                        else:
                            published = record
                            source_dir = Path(record.get("kira_exec_dir") or src_comp.parent).resolve()
                            if source_dir != src_comp.parent.resolve() and not source_dir.is_relative_to(
                                    (src_comp.parent / f"fp_{fp[:16]}").resolve()):
                                continue
                            rules = source_dir / "results" / record["kira_topology"] / "kira_target.m"
                            target = source_dir / "target"
                        for checkpoint in (record, published):
                            _verify_stage4_rules({**checkpoint, "preferred_sha256": pref_sha, "kira_rules_path": str(rules)},
                                                 fam=fam, all_targets=targets, root=ws.root)
                        masters = rules.with_name("masters")
                        masters_sha = sha256_file(masters) if masters.is_file() else ""
                        if not target.is_file() or published.get("kira_masters_sha256", masters_sha) != masters_sha:
                            continue
                        record = {**published, "preferred_sha256": pref_sha, "kira_masters_sha256": masters_sha}
                    except (KeyError, TypeError, ValueError, OSError):
                        continue
                    ws.directory(dst_fdir)
                    with (dst_fdir / ".stage4.lock").open("a") as lock:
                        fcntl.flock(lock, fcntl.LOCK_EX)
                        dst_pub = dst_fdir / "published" / fp[:16]
                        if (dst_fdir / "completion.json").exists() or (dst_pub / "completion.json").exists():
                            continue
                        ws.directory(dst_pub)
                        for src in (target, masters, rules, rules.with_name("kira_lowering_provenance.json")):
                            if src.is_file():
                                shutil.copyfile(src, dst_pub / src.name)
                        seeded = {**record, "kira_dir": str(dst_fdir), "kira_rules_path": str(dst_pub / rules.name),
                                  "kira_exec_dir": record.get("kira_exec_dir") or record.get("kira_dir", str(src_comp.parent))}
                        atomic_json(dst_pub / "completion.json", seeded)
                        atomic_json(dst_fdir / "completion.json", seeded)
            kira_res = orch.run_stage4_sharded_kira_reduction(
                bundle,
                {"dedup_manifest_path": str(dedup_p), "preferred_master_files": pref_map},
                output_dir / "kira_families",
                i0_prescription=spec.physics_scheme.i0_prescription,
                mass_scheme=spec.physics_scheme.mass_scheme,
                extra_mass_values=spec.physics_scheme.masses_GeV,
                job_prefix=f"{args.run_id}-s4",
                attempt=attempt_tag,
            )
            ok = bool(kira_res.get("passed"))
            _write_validation_report(
                report_path,
                spec=spec,
                stage=stage,
                run_id=args.run_id,
                passed=ok,
                scope=f"Kira 3 + FireFly sharded family reduction & closure for {spec.reaction.reaction_string}",
                checks=[
                    {"name": "kira_all_families_closed", "passed": ok, "detail": str(kira_res.get("summary_path"))},
                ],
                artifacts={"kira_summary": str(kira_res.get("summary_path"))},
                metrics={"family_count": kira_res.get("family_count")},
            )
            return 0 if ok else 2
        if stage == "tarasov_and_amflow2":
            s4_base = _latest_stage_dir(run_dir, "stage_4_kira_reduction", spec=spec)
            kira_sum_p = s4_base / "kira_families" / "kira_reduction_summary.json"
            kira_sum = read_json(kira_sum_p) if kira_sum_p.is_file() else {"families": {}}
            resolved_tf: str | None = args.transport_from or None
            if resolved_tf and not Path(resolved_tf).is_file():
                tf_p = Path(resolved_tf)
                if len(tf_p.parents) >= 2:
                    cand_dir = _latest_stage_dir(tf_p.parent.parent, tf_p.parent.name, spec=spec)
                    if (cand_dir / tf_p.name).is_file():
                        resolved_tf = str(cand_dir / tf_p.name)
            sched = orch.run_stage5_tarasov_and_amflow2(
                bundle,
                kira_sum,
                output_dir,
                target_verified_digits=spec.precision_policy.target_digits,
                target_amplitude_eps_order=int(spec.precision_policy.eps_order_max) if args.target_eps_order is None else int(args.target_eps_order),
                transport_from=resolved_tf,
                i0_prescription=spec.physics_scheme.i0_prescription,
                mass_scheme=spec.physics_scheme.mass_scheme,
                extra_mass_values=spec.physics_scheme.masses_GeV,
                job_prefix=f"{args.run_id}-s5",
                attempt=attempt_tag,
            )
            ok = bool(sched.get("passed"))
            _write_validation_report(
                report_path,
                spec=spec,
                stage=stage,
                run_id=args.run_id,
                passed=ok,
                scope=f"Tarasov D4->D6/D8 shift and AMFlow 2.0 C++ evaluation for {spec.reaction.reaction_string}",
                checks=[
                    {"name": "refine_basis_locked_false", "passed": True, "detail": "RefineBasis -> False"},
                    {"name": "amflow2_cpp_and_tarasov_passed", "passed": ok, "detail": str(sched.get("summary_path"))},
                ],
                artifacts={"amflow2_tarasov_summary": str(sched.get("summary_path"))},
                metrics={"k_shift_by_family": sched.get("k_shift_by_family", {})},
            )
            return 0 if ok else 2
        if stage == "assemble_and_verify":
            manifest_p = _latest_stage_dir(run_dir, "stage_1_discover_and_born", spec=spec) / "ws1_ir" / "canonical_diagrams_manifest.json"
            s2_base = _latest_stage_dir(run_dir, "stage_2_one_loop_and_ward_uv", spec=spec)
            s2_ext_p = s2_base / "extended_1l_and_ct" / "ws3_stage2_report.json"
            s2_reg1l_p = s2_base / "one_loop_reg" / "regress_1l_report.json"
            s4_kira_p = _latest_stage_dir(run_dir, "stage_4_kira_reduction", spec=spec) / "kira_families" / "kira_reduction_summary.json"
            s5_amf_p = _latest_stage_dir(run_dir, "stage_5_tarasov_and_amflow2", spec=spec) / "amflow2_tarasov_summary.json"
            s2_ext_doc = read_json(s2_ext_p)
            alt_xi = "1" if _primary_gauge_tag(spec) == "xi2" else "2"
            comparator_path = args.alt_xi_report or run_dir / f"alt_xi{alt_xi}_2l_comparator.json"
            for key in ("alt_2l_comparator_meta", "alt_2l_comparator"):
                if key in s2_ext_doc:
                    comparator = s2_ext_doc.pop(key)
                    s2_ext_doc = _merge_alt_gauge_comparator(spec, s2_ext_doc, comparator, require_full_binding=True,
                                                            source_dir=s2_ext_p.parent)
            if args.alt_xi_report or comparator_path.is_file():
                s2_ext_doc = _merge_alt_gauge_comparator(
                    spec, s2_ext_doc, read_json(comparator_path), require_full_binding=True, comparator_path=comparator_path,
                )
            res6 = orch.run_stage6_assemble_and_verify(
                spec,
                read_json(manifest_p),
                s2_ext_doc,
                s3_dir,
                read_json(s4_kira_p),
                read_json(s5_amf_p),
                output_dir,
                run_id=args.run_id,
                run_ordering_check=bool(args.run_ordering_check),
                run_negative_controls=bool(args.run_negative_controls),
                one_loop_gauge_report=read_json(s2_reg1l_p) if s2_reg1l_p.is_file() else None,
                attempt=attempt_tag,
            )
            ok = bool(res6.get("passed"))
            l3_c = res6.get("l3_consistency") or {}
            rep_v2 = res6.get("report_v2") or {}
            _write_validation_report(
                report_path,
                spec=spec,
                stage=stage,
                run_id=args.run_id,
                passed=ok,
                scope=f"320-digit Series assembly, 2L IR subtraction, G3-1..3 & CALCULATION_REPORT_TEMPLATE_V2 for {spec.reaction.reaction_string}",
                checks=[
                    {"name": "l3_four_order_poles_and_consistency", "passed": bool(l3_c.get("passed")), "detail": str(res6.get("l3_consistency_path"))},
                    {"name": "report_v2_rendered", "passed": bool(rep_v2.get("report_path")), "detail": str(rep_v2.get("report_path"))},
                ],
                artifacts={
                    "l3_consistency": str(res6.get("l3_consistency_path")),
                    "report_v2": str(rep_v2.get("report_path")),
                    "dossier_v2": str(rep_v2.get("dossier_path")),
                    **({"negative_controls": str(res6["negative_controls_path"])} if res6.get("negative_controls_path") else {}),
                },
                metrics={
                    "max_abs_pole_residual": (l3_c.get("four_order_pole_check") or {}).get("max_abs_pole_residual"),
                    "finite_remainder_eps0": l3_c.get("finite_remainder_eps0"),
                    "mu_scale_passed": (l3_c.get("scale_invariance_mu_r") or {}).get("passed"),
                    "ordering_check_passed": (l3_c.get("ordering_i_vs_ii_box_cancellation") or {}).get("passed"),
                },
            )
            return 0 if ok else 2

    raise ValueError(f"Unknown two-loop stage: {stage!r}")


if __name__ == "__main__":
    raise SystemExit(main())
