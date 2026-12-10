#!/usr/bin/env python3
"""WS-1 Live Acceptance Gate Driver (G1-1, G1-2, G1-3, G1-4, G1-NC) via JobRunner.

Zero hardcoded process names: reads all declarative ProcessCalculationSpec v2 JSON
files from `fixtures/process_compiler/specs/*.json` and executes every scientific
Wolfram task strictly through `JobRunner` under the authorized workspace root.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "src"))

from hep_agent.backends import get_backend  # noqa: E402
from hep_agent.integral_dedup import deduplicate_canonical_bundle  # noqa: E402
from hep_agent.paths import Workspace, atomic_json, identifier  # noqa: E402
from hep_agent.process_compiler import (  # noqa: E402
    SCHEMA_WS1_NEGATIVE_CONTROLS,
    UniversalProcessCompiler,
    load_process_spec,
    run_nc1a_missing_diagram_closure_control,
    run_nc1b_corrupted_propagator_mass_control,
    run_ws1_static_audit,
)
from hep_agent.resource_guard import ResourceGuard  # noqa: E402


def _make_2l_spec_from_1l(spec_1l: Any, *, include_1pr: bool = True) -> Any:
    """Construct a declarative 2-loop ProcessCalculationSpec v2 purely from a 1-loop JSON spec."""
    payload = spec_1l.model_dump(mode="json")
    base_id = str(payload["spec_id"]).removesuffix("_1l")
    payload["spec_id"] = f"{base_id}_2l"
    # Keep target coupling order aligned with 1-loop QCD presence: if spec_1l had alpha_s=1 virtual
    # order, request mixed O(alpha^2 alpha_s^1) 2-loop; otherwise pure EW O(alpha^3 alpha_s^0).
    v_1l = payload["perturbative_order"]["amplitude_coupling_order"].get("virtual") or []
    has_qcd = any(str(o.get("alpha_s", "0")) != "0" for o in v_1l)
    virtual_2l = [{"alpha": 2, "alpha_s": 1}] if has_qcd else [{"alpha": 3, "alpha_s": 0}]
    payload["perturbative_order"] = {
        "loop_order": 2,
        "amplitude_coupling_order": {
            "born": payload["perturbative_order"]["amplitude_coupling_order"]["born"],
            "virtual": virtual_2l,
        },
        "include_reducible_1pr": include_1pr,
        "include_counterterms": True,
        "ct_orders": [1, 2],
    }
    # For 2-loop topological discovery, exclude O(me) incoming-electron scalar Yukawa vertices
    # declaratively via model.retain_closed_fermion_masses = False (zero compiler hardcoding).
    payload["model"]["retain_closed_fermion_masses"] = False
    payload["backend"]["timeout_seconds"] = max(1800, int(payload["backend"].get("timeout_seconds", 900)))
    payload["precision_policy"]["eps_order_min"] = -4
    return load_process_spec(payload)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run WS-1 G1-1..G1-4 and G1-NC live gates")
    parser.add_argument("--root", default=".", help="Authorized workspace root")
    parser.add_argument("--attempt", default="v1", help="Unique attempt suffix for JobRunner IDs")
    parser.add_argument("--gates", nargs="+", default=["G1-1", "G1-2", "G1-3", "G1-4", "G1-NC"], help="Gates to run")
    parser.add_argument("--cpu", type=int, default=100, help="Pinned CPU core ID")
    args = parser.parse_args(argv)

    ws = Workspace(args.root)
    rg = ResourceGuard(ws.root, min_mem_available_gib=130.0, hard_mem_redline_gib=105.0, min_disk_free_gib=120.0)
    snap_pre = rg.check()
    if not snap_pre.can_dispatch:
        raise RuntimeError(f"ResourceGuard blocked WS-1 gate run: {snap_pre.reason}")

    att = identifier(args.attempt)
    gates = {g.upper() for g in args.gates}
    research_dir = ws.directory("research")
    run_base = ws.directory(f"runs/ws1_gates_{att}")

    specs_dir = ws.root / "fixtures/process_compiler/specs"
    if not specs_dir.is_dir():
        specs_dir = REPO_ROOT / "fixtures/process_compiler/specs"
    spec_paths = sorted(specs_dir.glob("*.json"))
    if len(spec_paths) < 5:
        raise RuntimeError(f"Expected >= 5 ProcessCalculationSpec v2 JSON files in {specs_dir}, found {len(spec_paths)}")

    specs_1l = [
        load_process_spec(p).with_overrides(
            backend={**load_process_spec(p).backend.model_dump(mode="json"), "cpu_ids": [args.cpu + idx]}
        )
        for idx, p in enumerate(spec_paths)
    ]

    backend = get_backend("abiss", workspace_root=ws.root)
    compiler = UniversalProcessCompiler(ws.root, backend=backend)

    summary: dict[str, Any] = {"attempt": att, "gates": {}, "job_ids": []}
    disc_1l_by_id: dict[str, Any] = {}

    # ------------------------------------------------------------------
    # G1-1: Static Anti-Hardcoding, Zero Legacy Model & Zero Leakage
    # ------------------------------------------------------------------
    if "G1-1" in gates:
        audit = run_ws1_static_audit(ws.root)
        out_path = research_dir / "ws1_static_audit.json"
        atomic_json(out_path, audit)
        summary["gates"]["G1-1"] = {"passed": audit["passed"], "report_path": str(out_path)}
        print(f"[G1-1] passed={audit['passed']} -> {out_path}", flush=True)

    # ------------------------------------------------------------------
    # G1-2: 5-Process 1-Loop & 2-Loop Dynamic Discovery + Topology Closure
    # ------------------------------------------------------------------
    if "G1-2" in gates or "G1-3" in gates or "G1-4" in gates or "G1-NC" in gates:
        def _run_disc_one(sp1: Any) -> tuple[Any, Any, dict[str, Any], list[str]]:
            local_jobs: list[str] = []
            d1_dir = run_base / "g1_2_discovery" / sp1.spec_id
            d1 = compiler.discover(sp1, d1_dir, attempt=att)
            if d1.job_id:
                local_jobs.append(d1.job_id)

            entry: dict[str, Any] = {
                "spec_id_1l": sp1.spec_id,
                "reaction": sp1.reaction.reaction_string,
                "loop_1": {
                    "job_id": d1.job_id,
                    "manifest_path": str(d1.manifest_path),
                    "manifest_sha256": d1.manifest_sha256,
                    "diagram_counts": d1.manifest["diagram_counts"],
                    "subsector_count": len(d1.manifest["subsectors"]),
                    "closure_passed": d1.closure_report["passed"],
                    "zero_mod_edit_verified": d1.manifest["closure_verification"]["zero_mod_edit_verified"],
                    "protected_external_masses": d1.manifest["zero_mass_policy"]["protected_external_masses"],
                    "zeroed_mass_symbols": d1.manifest["zero_mass_policy"]["zeroed_mass_symbols"],
                    "particle_introspection": d1.manifest["particle_introspection"],
                },
            }

            if "G1-2" in gates:
                sp2 = _make_2l_spec_from_1l(sp1, include_1pr=True)
                d2_dir = run_base / "g1_2_discovery" / sp2.spec_id
                d2 = compiler.discover(sp2, d2_dir, attempt=att)
                if d2.job_id:
                    local_jobs.append(d2.job_id)
                entry["spec_id_2l"] = sp2.spec_id
                entry["loop_2"] = {
                    "job_id": d2.job_id,
                    "manifest_path": str(d2.manifest_path),
                    "manifest_sha256": d2.manifest_sha256,
                    "coupling_orders": [o.model_dump(mode="json") for o in sp2.perturbative_order.amplitude_coupling_order.virtual],
                    "diagram_counts": d2.manifest["diagram_counts"],
                    "subsector_count": len(d2.manifest["subsectors"]),
                    "closure_passed": d2.closure_report["passed"],
                    "zero_mod_edit_verified": d2.manifest["closure_verification"]["zero_mod_edit_verified"],
                }

            print(
                f"[G1-2] {sp1.reaction.reaction_string}: 1L={d1.manifest['diagram_counts']} "
                + (f"2L={entry['loop_2']['diagram_counts']}" if "loop_2" in entry else ""),
                flush=True,
            )
            return sp1, d1, entry, local_jobs

        disc_entries: list[dict[str, Any]] = []
        g12_jobs: list[str] = []
        with ThreadPoolExecutor(max_workers=len(specs_1l)) as pool:
            for sp1, d1, entry, local_jobs in pool.map(_run_disc_one, specs_1l):
                disc_1l_by_id[sp1.spec_id] = (sp1, d1)
                disc_entries.append(entry)
                g12_jobs.extend(local_jobs)
                summary["job_ids"].extend(local_jobs)

        if "G1-2" in gates:
            all_1l_ok = all(e["loop_1"]["closure_passed"] and e["loop_1"]["zero_mod_edit_verified"] for e in disc_entries)
            all_2l_ok = all(e["loop_2"]["closure_passed"] and e["loop_2"]["zero_mod_edit_verified"] for e in disc_entries)
            g12_report = {
                "schema_version": "hep_agent.ws1_discovery_5proc_report.v1",
                "gate": "G1-2",
                "generated_at_utc": datetime.now(timezone.utc).isoformat(),
                "passed": bool(len(disc_entries) == 5 and all_1l_ok and all_2l_ok),
                "process_count": len(disc_entries),
                "job_ids": g12_jobs,
                "processes": disc_entries,
            }
            out_path = research_dir / "ws1_discovery_5proc_report.json"
            atomic_json(out_path, g12_report)
            summary["gates"]["G1-2"] = {"passed": g12_report["passed"], "report_path": str(out_path)}
            print(f"[G1-2] passed={g12_report['passed']} -> {out_path}", flush=True)

    # ------------------------------------------------------------------
    # G1-3: Canonical IR Roundtrip Residual === 0 & Repeat-Run Byte SHA-256
    # ------------------------------------------------------------------
    g13_ref_ctx: dict[str, Any] = {}
    if "G1-3" in gates or "G1-NC" in gates:
        def _run_g13_one(item: tuple[Any, Any]) -> tuple[dict[str, Any], list[str], dict[str, Any]]:
            sp1, d1 = item
            local_jobs: list[str] = []
            # Select representative non-zero 1PI + 1PR subsectors purely dynamically from manifest metadata,
            # filtering out zero-amplitude (a0_as0) buckets and prioritizing vector-boson exchange subsectors.
            def _is_nonzero_order(s: dict[str, Any]) -> bool:
                co = s.get("coupling_order") or {}
                return not (str(co.get("alpha", "0")) == "0" and str(co.get("alpha_s", "0")) == "0")

            subs_1pi = [s for s in d1.manifest["subsectors"] if s["category"] == "1pi" and s["diagram_count"] > 0 and _is_nonzero_order(s)]
            subs_1pr = [s for s in d1.manifest["subsectors"] if s["category"] == "1pr" and s["diagram_count"] > 0 and _is_nonzero_order(s)]

            def _sub_rank(s: dict[str, Any]) -> tuple[int, int, str]:
                has_vec = any(str(g).startswith("V") for g in (s.get("gauge_subset") or []))
                return (0 if has_vec else 1, int(s["diagram_count"]), str(s["subsector_id"]))

            chosen: list[str] = []
            # Pick representative subsectors under a uniform diagram-count budget (min 4 diagrams so
            # massless-Yukawa-only 2-diagram subsectors are always paired with a non-vanishing gauge subsector,
            # while capping at <= 8 diagrams per category for fast multi-process turnaround).
            def _pick_budget(cands: list[dict[str, Any]], max_per_sub: int, max_diags: int, max_subs: int) -> list[str]:
                picked: list[str] = []
                tot = 0
                for s in sorted(cands, key=_sub_rank):
                    dc = int(s["diagram_count"])
                    if picked and (dc > max_per_sub or len(picked) >= max_subs or tot + dc > max_diags):
                        continue
                    picked.append(s["subsector_id"])
                    tot += dc
                    if len(picked) >= max_subs or tot >= max_diags:
                        break
                return picked

            chosen.extend(_pick_budget(subs_1pi, max_per_sub=3, max_diags=6, max_subs=3))
            chosen.extend(_pick_budget(subs_1pr, max_per_sub=3, max_diags=4, max_subs=2))

            born_dir = run_base / "g1_3_ir" / sp1.spec_id / "born"
            born_res = backend.compute_born_reference(sp1, d1, born_dir, attempt=att)
            if born_res.job_id:
                local_jobs.append(born_res.job_id)

            idem = compiler.verify_idempotent_scalar_interferences(
                sp1,
                d1,
                born_res,
                run_base / "g1_3_ir" / sp1.spec_id / "ir_run_a",
                run_base / "g1_3_ir" / sp1.spec_id / "ir_run_b",
                subsector_ids=chosen,
                attempt_a=f"{att}-a",
                attempt_b=f"{att}-b",
            )
            local_jobs.extend(idem["job_ids"])

            sc_a = idem["run_a_scalar"]
            fam_a = idem["run_a_families"]
            ref_files = [row["reference_m_path"] for row in sc_a.roundtrip_report.get("checks", [])]

            # Standalone Wolfram inverse-propagator roundtrip check from canonical_families.json
            rt_live = backend.verify_ir_roundtrip_live(
                sp1,
                d1,
                fam_a.canonical_families_path,
                ref_files,
                run_base / "g1_3_ir" / sp1.spec_id / "rt_verify",
                attempt=att,
            )
            if rt_live.get("job_id"):
                local_jobs.append(rt_live["job_id"])

            # Verify zero-glue WS-2B Pak dedup consumption directly on canonical_families.json!
            ws2b_bundle = fam_a.to_ws2b_bundle()
            dedup_out = deduplicate_canonical_bundle(ws2b_bundle, base_d0=4, enable_crossing=True)

            ref_ctx = {
                "spec": sp1,
                "discovery": d1,
                "families_res": fam_a,
                "reference_files": ref_files,
            }
            entry = {
                "spec_id": sp1.spec_id,
                "reaction": sp1.reaction.reaction_string,
                "born_job_id": born_res.job_id,
                "born_eps0_abs": born_res.report.get("born_eps0_abs"),
                "subsectors_tested": chosen,
                "family_count": len(ws2b_bundle.families),
                "total_canon_ints_verified": rt_live["total_canon_ints_verified"],
                "roundtrip_residual_all_zero": rt_live["passed"],
                "roundtrip_job_id": rt_live.get("job_id"),
                "repeat_run_sha256_identical": idem["passed"],
                "repeat_run_compared_files": idem["compared_file_count"],
                "repeat_run_mismatches": idem["mismatches"],
                "repeat_run_job_ids": idem["job_ids"],
                "upstream_immutability_passed": bool(
                    idem["upstream_immutability_after_a"]["passed"]
                    and idem["upstream_immutability_after_b"]["passed"]
                ),
                "zero_leakage_audit_passed": sc_a.leakage_audit["passed"],
                "ws2b_zero_glue_pak_dedup_passed": bool(
                    dedup_out["safeguards"]["isp_non_collapse_passed"]
                    and dedup_out["safeguards"]["different_mass_non_collapse_passed"]
                ),
                "canonical_ir_sha256": idem["hashes_run_a"],
            }
            print(
                f"[G1-3] {sp1.reaction.reaction_string}: fams={len(ws2b_bundle.families)}, "
                f"canon_ints={rt_live['total_canon_ints_verified']}, rt_zero={rt_live['passed']}, "
                f"sha256_match={idem['passed']}",
                flush=True,
            )
            return entry, local_jobs, ref_ctx

        rt_entries: list[dict[str, Any]] = []
        g13_jobs: list[str] = []
        with ThreadPoolExecutor(max_workers=len(disc_1l_by_id)) as pool:
            for entry, local_jobs, ref_ctx in pool.map(_run_g13_one, list(disc_1l_by_id.values())):
                rt_entries.append(entry)
                g13_jobs.extend(local_jobs)
                summary["job_ids"].extend(local_jobs)
                if not g13_ref_ctx:
                    g13_ref_ctx = ref_ctx

        if "G1-3" in gates:
            g13_passed = all(
                e["roundtrip_residual_all_zero"]
                and e["repeat_run_sha256_identical"]
                and e["upstream_immutability_passed"]
                and e["zero_leakage_audit_passed"]
                and e["ws2b_zero_glue_pak_dedup_passed"]
                for e in rt_entries
            )
            g13_report = {
                "schema_version": "hep_agent.ws1_ir_roundtrip_report.v1",
                "gate": "G1-3",
                "generated_at_utc": datetime.now(timezone.utc).isoformat(),
                "passed": bool(len(rt_entries) == 5 and g13_passed),
                "process_count": len(rt_entries),
                "job_ids": g13_jobs,
                "processes": rt_entries,
            }
            out_path = research_dir / "ws1_ir_roundtrip_report.json"
            atomic_json(out_path, g13_report)
            summary["gates"]["G1-3"] = {"passed": g13_report["passed"], "report_path": str(out_path)}
            print(f"[G1-3] passed={g13_report['passed']} -> {out_path}", flush=True)

    # ------------------------------------------------------------------
    # G1-NC: Mandatory Negative Controls (NC-1A & NC-1B)
    # ------------------------------------------------------------------
    if "G1-NC" in gates:
        sp_nc = g13_ref_ctx["spec"]
        d_nc = g13_ref_ctx["discovery"]
        fam_nc = g13_ref_ctx["families_res"]
        refs_nc = g13_ref_ctx["reference_files"]
        nc_dir = ws.directory(run_base / "g1_nc")

        nc1a = run_nc1a_missing_diagram_closure_control(d_nc.manifest)
        nc1b_job_ids: list[str] = []

        def _live_nc1b_verifier(mut_fam_path: Path) -> dict[str, Any]:
            try:
                return backend.verify_ir_roundtrip_live(
                    sp_nc,
                    d_nc,
                    mut_fam_path,
                    refs_nc,
                    nc_dir / "nc1b_live",
                    attempt=f"{att}-nc1b",
                )
            finally:
                nc1b_job_ids.append(identifier(f"ws1-rt-{sp_nc.spec_id}-{identifier(f'{att}-nc1b')}"))

        nc1b = run_nc1b_corrupted_propagator_mass_control(
            fam_nc.bundle,
            live_verifier=_live_nc1b_verifier,
            work_dir=nc_dir,
        )
        summary["job_ids"].extend(nc1b_job_ids)

        nc_passed = bool(nc1a["triggered_red_light"] and nc1b["triggered_red_light"])
        nc_report = {
            "schema_version": SCHEMA_WS1_NEGATIVE_CONTROLS,
            "gate": "G1-NC",
            "generated_at_utc": datetime.now(timezone.utc).isoformat(),
            "passed": nc_passed,
            "job_ids": nc1b_job_ids,
            "controls": {
                "NC-1A_missing_diagram_closure": nc1a,
                "NC-1B_corrupted_propagator_mass_roundtrip": nc1b,
            },
        }
        out_path = research_dir / "ws1_negative_controls.json"
        atomic_json(out_path, nc_report)
        summary["gates"]["G1-NC"] = {"passed": nc_passed, "report_path": str(out_path)}
        print(f"[G1-NC] passed={nc_passed} (NC-1A={nc1a['triggered_red_light']}, NC-1B={nc1b['triggered_red_light']}) -> {out_path}", flush=True)

    # ------------------------------------------------------------------
    # G1-4: Universal 1-Loop 5-Process UV & xi_Q=1<->2 Regression (< 10^-60)
    # ------------------------------------------------------------------
    if "G1-4" in gates:
        shared_amf_cache = ws.directory("runtime/ws1_amflow_cache")

        def _run_g14_one(item: tuple[Any, Any]) -> dict[str, Any]:
            sp1, d1 = item
            reg_dir = run_base / "g1_4_regression" / sp1.spec_id
            reg = backend.run_1loop_uv_and_gauge_regression(
                sp1,
                d1,
                reg_dir,
                amflow_cache_dir=shared_amf_cache,
                attempt=att,
            )
            print(
                f"[G1-4] {reg['reaction']}: passed={reg['passed']}, "
                f"uv_max={reg['uv_residual_overall_max']}, gauge_max={reg['gauge_diff_ren_xi2_minus_xi1_max']}",
                flush=True,
            )
            return reg

        reg_entries: list[dict[str, Any]] = []
        g14_jobs: list[str] = []
        with ThreadPoolExecutor(max_workers=len(disc_1l_by_id)) as pool:
            for reg in pool.map(_run_g14_one, list(disc_1l_by_id.values())):
                if reg.get("job_id"):
                    g14_jobs.append(reg["job_id"])
                    summary["job_ids"].append(reg["job_id"])
                reg_entries.append(reg)

        g14_passed = len(reg_entries) == 5 and all(bool(r.get("passed")) for r in reg_entries)
        g14_report = {
            "schema_version": "hep_agent.ws1_1loop_5proc_regression.v1",
            "gate": "G1-4",
            "generated_at_utc": datetime.now(timezone.utc).isoformat(),
            "passed": g14_passed,
            "tolerance": "1e-60",
            "process_count": len(reg_entries),
            "job_ids": g14_jobs,
            "processes": reg_entries,
        }
        out_path = research_dir / "ws1_1loop_5proc_regression.json"
        atomic_json(out_path, g14_report)
        summary["gates"]["G1-4"] = {"passed": g14_passed, "report_path": str(out_path)}
        print(f"[G1-4] passed={g14_passed} -> {out_path}", flush=True)

    snap_post = rg.check()
    summary["resource_pre"] = snap_pre.to_dict()
    summary["resource_post"] = snap_post.to_dict()
    summary["all_passed"] = all(g["passed"] for g in summary["gates"].values())
    atomic_json(run_base / "ws1_gate_summary.json", summary)
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0 if summary["all_passed"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
