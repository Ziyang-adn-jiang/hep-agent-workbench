"""Unit and explicitly labeled integration tests for the WS-3 universal two-loop pipeline."""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys

import mpmath as mp
import pytest

from hep_agent.ir_operator_2loop import FNPY, IR, Laurent
from hep_agent.paths import atomic_json
from hep_agent.process_compiler import load_process_spec
from hep_agent.report_template import (
    TEMPLATE_VERSION_V2,
    build_two_loop_calculation_dossier,
    render_two_loop_calculation_report_markdown,
)
from hep_agent.two_loop_pipeline import (
    BlindGateLockedError,
    HoldoutCodeModifiedError,
    SpinorOrderingMismatchError,
    assert_holdout_zero_code_diff,
    build_ir_operator_from_manifest,
    compile_two_loop_workflow_plan,
    evaluate_two_loop_ir_and_consistency,
    export_manifest_ir_rules_wl,
    run_gate5_blind_benchmark,
    run_two_loop_negative_controls,
    run_ws3_static_audit,
)
from hep_agent.workflow import Workflow

REPO_ROOT = Path(__file__).resolve().parents[1]
SPECS_DIR = REPO_ROOT / "fixtures/two_loop_pipeline/specs"


def _synthetic_manifest_for(spec) -> dict:
    """Build a minimal valid WS-1 manifest purely from reaction tokens for offline unit tests."""
    table = {
        "e-": ("F", "me", "-1", 1),
        "e+": ("F", "me", "1", 1),
        "b": ("F", "mb", "-1/3", 3),
        "bbar": ("F", "mb", "1/3", 3),
        "t": ("F", "mt", "2/3", 3),
        "tbar": ("F", "mt", "-2/3", 3),
        "Z": ("V", "mz", "0", 1),
        "H": ("S", "mh", "0", 1),
    }
    legs = []
    eff_masses = []
    idx = 0
    for role, toks in (("incoming", spec.reaction.initial), ("outgoing", spec.reaction.final)):
        for tok in toks:
            idx += 1
            sc, ms, q, cdim = table[tok]
            eff_ms = "0" if (role == "incoming" and spec.kinematics.massless_initial_legs) else ms
            legs.append(
                {
                    "leg_index": idx,
                    "role": role,
                    "requested_token": tok,
                    "canonical_token": tok,
                    "spin_class": sc,
                    "mass_symbol": ms,
                    "charge": q,
                    "colour_dim": cdim,
                }
            )
            eff_masses.append(
                {
                    "leg_index": idx,
                    "token": tok,
                    "role": role,
                    "model_mass_symbol": ms,
                    "effective_mass_symbol": eff_ms,
                }
            )
    return {
        "schema_version": "hep_agent.canonical_diagrams_manifest.v1",
        "spec_id": spec.spec_id,
        "spec_sha256": spec.spec_sha256(),
        "reaction": {"reaction_string": spec.reaction.reaction_string},
        "particle_introspection": legs,
        "zero_mass_policy": {"active_external_leg_masses": eff_masses},
        "closure_verification": {"passed": True, "expected_total": 10, "subsector_sum": 10},
    }


def _synthesize_consistent_2l_amplitudes(manifest: dict, spec, *, mu2_GeV: str = "91.1535"):
    """Generate exact 120-digit Born + 1L + 2L series obeying exact FNPY IR factorization and mu_R covariance."""
    ir1, op1, meta1 = build_ir_operator_from_manifest(manifest, spec, scheme=FNPY, dps=120)
    c = ir1.mp
    born = Laurent(0, (c.mpf("1.75"), c.mpf("0.25"), c.mpf("-0.125"), c.mpf("0.0625"), c.mpf("0.01")), exact=True)
    hs1 = Laurent(0, (c.mpc("3.2", "-1.1"), c.mpc("0.9", "0.4"), c.mpc("-0.5", "0.2")))
    he1 = Laurent(0, (c.mpc("-4.5", "2.3"), c.mpc("1.4", "-0.8"), c.mpc("0.3", "0.6")))
    hse1 = Laurent(0, (c.mpc("12.3456789", "-9.87654321"),))

    if meta1["mixed_ir_identically_zero"]:
        ms_vals = {p: c.zero for p in range(-2, 3)}
        me_vals = {p: c.mpc(op1.em.on(born, p) + (he1.at(p) if p >= 0 else 0)) for p in range(-2, 3)}
        m2_vals = {p: (hse1.at(0) if p == 0 else c.zero) for p in range(-4, 1)}
    else:
        ms_vals = {p: c.mpc(op1.strong.on(born, p) + (hs1.at(p) if p >= 0 else 0)) for p in range(-2, 3)}
        me_vals = {p: c.mpc(op1.em.on(born, p) + (he1.at(p) if p >= 0 else 0)) for p in range(-2, 3)}
        ms_l = Laurent(-2, tuple(ms_vals[p] for p in range(-2, 3)))
        me_l = Laurent(-2, tuple(me_vals[p] for p in range(-2, 3)))
        m2_vals = {
            p: c.mpc(op1.singular_amplitude(born, ms_l, me_l, p) + (hse1.at(0) if p == 0 else 0))
            for p in range(-4, 1)
        }

    # Exact dimensional-regularization scale evolution to mu2: M^(2)(mu2) = (mu2/mu1)^(4*eps) * M^(2)(mu1)
    _, op2, _ = build_ir_operator_from_manifest(manifest, spec, mu_r=mu2_GeV, scheme=FNPY, dps=120)
    ell = 4 * c.log(op2.mu / op1.mu)
    m2_mu2 = {}
    for p in range(-4, 1):
        acc = c.zero
        fact = c.one
        ep = c.one
        for n in range(0, p + 5):
            if n > 0:
                fact *= n
                ep *= ell
            if (p - n) in m2_vals:
                acc += m2_vals[p - n] * (ep / fact)
        m2_mu2[p] = acc

    def _ser_dict(d):
        return {k: {"re": c.nstr(c.re(v), 70), "im": c.nstr(c.im(v), 70)} for k, v in d.items()}

    born_d = {k: {"re": c.nstr(c.re(born.at(k)), 70), "im": "0"} for k in range(0, 5)}
    return born_d, _ser_dict(ms_vals), _ser_dict(me_vals), _ser_dict(m2_vals), _ser_dict(m2_mu2), hse1.at(0)


def test_ws3_l1_static_audit_passes():
    audit = run_ws3_static_audit(REPO_ROOT)
    assert audit["passed"] is True, json.dumps(audit, indent=2)
    assert audit["ws1_static_audit_passed"] is True
    assert all(audit["checks"].values())


def test_all_four_2loop_specs_validate_and_spinor_ordering_changes_cache_key():
    spec_names = [
        "ee_bbbar_2loop_spec.json",
        "ee_bbbar_point2_2loop_spec.json",
        "ee_zh_2loop_spec.json",
        "ee_ttbar_2loop_spec.json",
    ]
    shas = set()
    for fname in spec_names:
        spec = load_process_spec(SPECS_DIR / fname)
        assert spec.perturbative_order.loop_order == 2
        assert spec.physics_scheme.spinor_ordering == "ordering_ii"
        shas.add(spec.spec_sha256())
    assert len(shas) == 4

    bb = load_process_spec(SPECS_DIR / "ee_bbbar_2loop_spec.json")
    bb_ord_i = bb.with_overrides(
        physics_scheme={**bb.physics_scheme.model_dump(mode="json"), "spinor_ordering": "ordering_i"}
    )
    assert bb.spec_sha256() != bb_ord_i.spec_sha256()


def test_dynamic_manifest_ir_builder_bbbar_ttbar_zh_and_wl_export(tmp_path: Path):
    spec_zh = load_process_spec(SPECS_DIR / "ee_zh_2loop_spec.json")
    spec_bb = load_process_spec(SPECS_DIR / "ee_bbbar_2loop_spec.json")
    spec_tt = load_process_spec(SPECS_DIR / "ee_ttbar_2loop_spec.json")

    _, op_zh, meta_zh = build_ir_operator_from_manifest(_synthetic_manifest_for(spec_zh), spec_zh, dps=80)
    assert meta_zh["has_colored_external"] is False
    assert meta_zh["mixed_ir_identically_zero"] is True
    assert all(op_zh.z_mix.at(p) == 0 for p in range(-4, 1))
    assert all(op_zh.strong.at(p) == 0 for p in range(-2, 1))

    _, op_bb, meta_bb = build_ir_operator_from_manifest(_synthetic_manifest_for(spec_bb), spec_bb, dps=80)
    _, op_tt, meta_tt = build_ir_operator_from_manifest(_synthetic_manifest_for(spec_tt), spec_tt, dps=80)
    assert meta_bb["mixed_ir_identically_zero"] is False
    assert meta_tt["mixed_ir_identically_zero"] is False
    assert abs(op_bb.z_mix.at(-3)) > 10
    assert abs(op_tt.z_mix.at(-3)) > 10
    assert abs(op_bb.z_mix.at(-3) - op_tt.z_mix.at(-3)) > 5

    wl_res = export_manifest_ir_rules_wl(_synthetic_manifest_for(spec_tt), spec_tt, tmp_path / "ir_tt.wl", dps=80)
    wl_txt = Path(wl_res["wl_path"]).read_text(encoding="utf-8")
    assert 'BeginPackage["UniversalIR`"]' in wl_txt
    assert '"Z11"' in wl_txt


def test_evaluate_two_loop_ir_consistency_four_poles_gauge_mu_and_ordering():
    # 1. Heavy colored channel (bbbar): 4-order poles, xi1<->xi2, mu1<->mu2, Ordering I vs II (0 MI recompute)
    spec_bb = load_process_spec(SPECS_DIR / "ee_bbbar_2loop_spec.json")
    man_bb = _synthetic_manifest_for(spec_bb)
    born_d, ms_d, me_d, m2_d, m2_mu2_d, hse_ref = _synthesize_consistent_2l_amplitudes(man_bb, spec_bb)

    delta_ord = {"re": "17.25", "im": "-8.5"}
    res = evaluate_two_loop_ir_and_consistency(
        man_bb,
        spec_bb,
        born_series=born_d,
        qcd_1l_ren=ms_d,
        ew_1l_ren=me_d,
        mixed_2l_ren_xi1=m2_d,
        mixed_2l_ren_xi2=m2_d,
        mixed_2l_ren_mu2=m2_mu2_d,
        mu2_GeV="91.1535",
        ordering_check={
            "recomputed_mi_count": 0,
            "row1_ordering_i_eps0": {"re": "100.0", "im": "-20.0"},
            "row1_ordering_ii_eps0": {"re": "117.25", "im": "-28.5"},
            "row3_ordering_i_eps0": {"re": "-87.6543211", "im": "10.12345679"},
            "row3_ordering_ii_eps0": {"re": "-104.9043211", "im": "18.62345679"},
        },
        source_units="expansion_coefficients",
        source_measure="divided",
        scheme=FNPY,
        pole_tolerance="1e-30",
        gauge_tolerance="1e-30",
        mu_tolerance="1e-30",
        dps=100,
    )
    assert res["passed"] is True
    assert float(res["four_order_pole_check"]["max_abs_pole_residual"]) < 1e-60
    assert res["gauge_invariance_xi1_xi2"]["passed"] is True
    assert res["scale_invariance_mu_r"]["passed"] is True
    assert res["scale_invariance_mu_r"]["mu2_poles_passed"] is True
    shifted = evaluate_two_loop_ir_and_consistency(
        man_bb, spec_bb, born_series=born_d, qcd_1l_ren=ms_d, ew_1l_ren=me_d,
        mixed_2l_ren_xi1=m2_d, mixed_2l_ren_mu2={**m2_mu2_d, -1: "0"},
        mu2_GeV="91.1535", source_units="expansion_coefficients", source_measure="divided",
    )
    assert not shifted["scale_invariance_mu_r"]["mu2_poles_passed"]
    assert not shifted["passed"]
    assert res["ordering_i_vs_ii_box_cancellation"]["passed"] is True
    assert res["ordering_i_vs_ii_box_cancellation"]["recomputed_mi_count"] == 0
    assert abs(complex(float(res["finite_remainder_eps0"]["re"]), float(res["finite_remainder_eps0"]["im"])) - complex(hse_ref)) < 1e-12

    # Non-zero recomputed_mi_count must raise SpinorOrderingMismatchError!
    with pytest.raises(SpinorOrderingMismatchError):
        evaluate_two_loop_ir_and_consistency(
            man_bb,
            spec_bb,
            born_series=born_d,
            qcd_1l_ren=ms_d,
            ew_1l_ren=me_d,
            mixed_2l_ren_xi1=m2_d,
            ordering_check={
                "recomputed_mi_count": 3,
                "row1_ordering_i_eps0": "10",
                "row1_ordering_ii_eps0": "11",
                "row3_ordering_i_eps0": "-5",
                "row3_ordering_ii_eps0": "-6",
            },
            dps=80,
        )

    # 2. Color-singlet Holdout B (ZH): pure UV check with identically zero mixed IR subtraction
    spec_zh = load_process_spec(SPECS_DIR / "ee_zh_2loop_spec.json")
    man_zh = _synthetic_manifest_for(spec_zh)
    b_z, ms_z, me_z, m2_z, m2_z_mu2, _ = _synthesize_consistent_2l_amplitudes(man_zh, spec_zh)
    res_zh = evaluate_two_loop_ir_and_consistency(
        man_zh,
        spec_zh,
        born_series=b_z,
        qcd_1l_ren=ms_z,
        ew_1l_ren=me_z,
        mixed_2l_ren_xi1=m2_z,
        mixed_2l_ren_xi2=m2_z,
        mixed_2l_ren_mu2=m2_z_mu2,
        mu2_GeV="91.1535",
        dps=80,
    )
    assert res_zh["passed"] is True
    assert res_zh["four_order_pole_check"]["pure_uv_zero_ir"] is True
    assert float(res_zh["four_order_pole_check"]["max_abs_pole_residual"]) == 0.0


def test_negative_controls_nc3a_nc3b_nc3c_all_trigger_red_light():
    spec_bb = load_process_spec(SPECS_DIR / "ee_bbbar_2loop_spec.json")
    man_bb = _synthetic_manifest_for(spec_bb)
    born_d, ms_d, me_d, m2_d, _, _ = _synthesize_consistent_2l_amplitudes(man_bb, spec_bb)

    fake_ct2 = {-2: {"re": "3.5", "im": "-0.4"}, -1: {"re": "12.0", "im": "1.2"}, 0: {"re": "5.0", "im": "0.0"}}
    fake_1pr = {-1: {"re": "-2.25", "im": "0.75"}, 0: {"re": "4.0", "im": "-1.0"}}
    nc = run_two_loop_negative_controls(
        man_bb,
        spec_bb,
        born_series=born_d,
        qcd_1l_ren=ms_d,
        ew_1l_ren=me_d,
        mixed_2l_ren_xi1=m2_d,
        ct2_contribution=fake_ct2,
        reducible_1pr_or_box_group_contribution=fake_1pr,
        wrong_heavy_mass_GeV="172.69",
        dps=80,
    )
    assert nc["passed"] is True
    assert nc["baseline_passed"] is True
    assert nc["controls"]["NC-3A_drop_ct2_or_quadratic_dZ1_sq"]["triggered_red_light"] is True
    assert nc["controls"]["NC-3B_wrong_mass_in_ir_operator"]["triggered_red_light"] is True
    assert nc["controls"]["NC-3C_drop_1pr_or_double_box_group"]["triggered_red_light"] is True


def test_gate5_blind_benchmark_locked_until_l1_l2_l3_pass(tmp_path: Path):
    from hep_agent.two_loop_pipeline import SCHEMA_WS3_SELF_CONSISTENCY, SCHEMA_WS3_STATIC_AUDIT

    l1_p = tmp_path / "l1.json"
    l2_p = tmp_path / "l2.json"
    l3_p = tmp_path / "l3.json"
    spec = load_process_spec(SPECS_DIR / "ee_zh_2loop_spec.json")
    binding = {"spec_id": spec.spec_id, "spec_sha256": spec.spec_sha256()}
    atomic_json(l1_p, {**binding, "schema_version": SCHEMA_WS3_STATIC_AUDIT, "passed": True})
    atomic_json(l2_p, _synthetic_manifest_for(spec))

    # Missing L3 -> MUST stay locked
    with pytest.raises(BlindGateLockedError):
        run_gate5_blind_benchmark(
            l1_audit_path=l1_p,
            l2_closure_path=l2_p,
            l3_consistency_path=l3_p,
            computed_entries={"finite": "12.345678901234567890"},
            published_reference_entries={"finite": "12.345678901234567890"},
            reference_citation="test-ref",
        )

    # Schema-less L3 -> MUST stay locked
    atomic_json(l3_p, {"passed": True})
    with pytest.raises(BlindGateLockedError, match="schema_version"):
        run_gate5_blind_benchmark(
            l1_audit_path=l1_p,
            l2_closure_path=l2_p,
            l3_consistency_path=l3_p,
            computed_entries={"finite": "12.345678901234567890"},
            published_reference_entries={"finite": "12.345678901234567890"},
            reference_citation="test-ref",
        )

    # Failed L3 -> MUST stay locked
    atomic_json(l3_p, {"schema_version": SCHEMA_WS3_SELF_CONSISTENCY, "passed": False})
    with pytest.raises(BlindGateLockedError):
        run_gate5_blind_benchmark(
            l1_audit_path=l1_p,
            l2_closure_path=l2_p,
            l3_consistency_path=l3_p,
            computed_entries={"finite": "12.345678901234567890"},
            published_reference_entries={"finite": "12.345678901234567890"},
            reference_citation="test-ref",
        )

    # All L1+L2+L3 PASS with valid schemas -> unlocks cleanly
    from hep_agent.backends import sha256_file

    atomic_json(l3_p, {**binding, "schema_version": SCHEMA_WS3_SELF_CONSISTENCY, "passed": True,
                       "l3_self_consistency_passed": True, "stage6_overall_passed": True,
                       "l1_sha256": sha256_file(l1_p), "l2_sha256": sha256_file(l2_p)})
    g5 = run_gate5_blind_benchmark(
        l1_audit_path=l1_p,
        l2_closure_path=l2_p,
        l3_consistency_path=l3_p,
        computed_entries={"finite": "12.34567890123456789012345"},
        published_reference_entries={"finite": "12.34567890123456789012345"},
        reference_citation="test-ref",
        min_required_digits=20.0,
    )
    assert g5["passed"] is True
    assert g5["min_matched_digits"] >= 20.0

    def unlock():
        return run_gate5_blind_benchmark(
            l1_audit_path=l1_p, l2_closure_path=l2_p, l3_consistency_path=l3_p,
            computed_entries={"x": "1"}, published_reference_entries={"x": "1"}, reference_citation="test-ref",
        )

    manifest = _synthetic_manifest_for(spec)
    atomic_json(l2_p, {**manifest, "stage": "one_loop_and_ward_uv"})
    with pytest.raises(BlindGateLockedError, match="L2 gate"):
        unlock()
    atomic_json(l2_p, {**manifest, "revision": 2})
    with pytest.raises(BlindGateLockedError, match="L2 digest"):
        unlock()
    atomic_json(l2_p, manifest)
    atomic_json(l1_p, {"schema_version": SCHEMA_WS3_STATIC_AUDIT, "passed": True})
    with pytest.raises(BlindGateLockedError, match="spec_id"):
        unlock()


def test_holdout_zero_code_diff_guard(tmp_path: Path):
    repo = tmp_path / "mini_repo"
    (repo / "src").mkdir(parents=True)
    (repo / "fixtures").mkdir(parents=True)
    (repo / "src/mod.py").write_text("x = 1\n", encoding="utf-8")
    (repo / "fixtures/spec.json").write_text("{}\n", encoding="utf-8")
    subprocess.run(["git", "init"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "ci@test.local"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "CI"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "add", "src/", "fixtures/"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=repo, check=True, capture_output=True)

    ok_doc = assert_holdout_zero_code_diff(repo)
    assert ok_doc["zero_code_diff_verified"] is True
    assert len(ok_doc["git_head_sha"]) == 40

    # Any 1-line edit under src/ MUST raise HoldoutCodeModifiedError
    (repo / "src/mod.py").write_text("x = 2\n", encoding="utf-8")
    with pytest.raises(HoldoutCodeModifiedError):
        assert_holdout_zero_code_diff(repo)


def test_report_template_v2_dossier_and_markdown_rendering(tmp_path: Path):
    ws_root = tmp_path / "ws"
    run_id = "ws3-v2-doc-test"
    spec = load_process_spec(SPECS_DIR / "ee_bbbar_2loop_spec.json")
    compile_two_loop_workflow_plan(ws_root, spec, run_id, execution_mode="integration_test")

    dossier = build_two_loop_calculation_dossier(
        ws_root,
        run_id,
        process_spec=spec.model_dump(mode="json"),
        manifest=_synthetic_manifest_for(spec),
        consistency_gates={
            "l1_anti_hardcoding_passed": True,
            "l2_algebraic_closure_passed": True,
            "l3_self_consistency_passed": True,
            "four_order_pole_check": {"max_abs_pole_residual": "1e-50"},
        },
    )
    assert dossier["template_version"] == TEMPLATE_VERSION_V2
    assert dossier["consistency_gates"]["gate5_unlocked"] is True
    rendered = render_two_loop_calculation_report_markdown(
        ws_root,
        run_id,
        dossier=dossier,
        write_files=True,
    )
    md = (ws_root / rendered["report_path"]).read_text(encoding="utf-8")
    assert "CALCULATION_REPORT_TEMPLATE_V2" in md
    assert "三道人工审阅门" in md


def test_workflow_three_human_review_gates_and_research_rejects_test_harness(tmp_path: Path, monkeypatch):
    # 1. Research mode MUST reject synthetic test_harness approvals!
    ws_res = tmp_path / "ws_research"
    spec_zh = load_process_spec(SPECS_DIR / "ee_zh_2loop_spec.json")
    compiled_res = compile_two_loop_workflow_plan(
        ws_res, spec_zh, "ws3-research-guard", execution_mode="research", python_bin=sys.executable
    )
    wf_res = Workflow(ws_res)
    st0 = wf_res.start("ws3-research-guard", compiled_res["workflow_spec"], compiled_res["plan"])
    assert st0["status"] == "AWAITING_PLAN_REVIEW"
    with pytest.raises(ValueError, match="Synthetic approvals"):
        wf_res.resume(
            "ws3-research-guard",
            {"reviewer": "test_harness", "approved": True, "note": "should fail in research mode"},
        )

    # 2. Explicitly labeled integration_test mode walks all 6 stages & all 3 human review gates!
    monkeypatch.setenv("HEP_INTEGRATION_TEST_MODE", "1")
    ws_it = tmp_path / "ws_it"
    compiled_it = compile_two_loop_workflow_plan(
        ws_it, spec_zh, "ws3-it-3gates", execution_mode="integration_test", python_bin=sys.executable
    )
    # Propagate explicit integration test flag into task envs for the confined child subprocesses
    for task in compiled_it["plan"]:
        task["env"]["HEP_INTEGRATION_TEST_MODE"] = "1"

    wf = Workflow(ws_it)
    # Gate 1: Plan Review
    s = wf.start("ws3-it-3gates", compiled_it["workflow_spec"], compiled_it["plan"])
    assert s["status"] == "AWAITING_PLAN_REVIEW"
    s = wf.resume(
        "ws3-it-3gates",
        {"reviewer": "test_harness", "approved": True, "note": "integration_test Gate 1"},
    )

    # Runs Stage 1 -> Stage 2 -> MUST halt at Gate 2 (Mid-stage Ward/UV Task Review)!
    s = wf.watch("ws3-it-3gates", timeout_seconds=30.0, poll_interval=0.05)
    assert s["status"] == "AWAITING_TASK_REVIEW", f"Expected Gate 2 pause, got {s}"
    assert s["interrupts"][0]["value"]["task_id"] == "stage_2_one_loop_and_ward_uv"

    # Gate 2: Mid-stage Ward/UV Review
    s = wf.resume(
        "ws3-it-3gates",
        {"reviewer": "test_harness", "approved": True, "note": "integration_test Gate 2"},
    )

    # Runs Stages 3 -> 4 -> 5 -> 6 -> MUST halt at Gate 3 (Final Scientific Review)!
    s = wf.watch("ws3-it-3gates", timeout_seconds=30.0, poll_interval=0.05)
    assert s["status"] == "AWAITING_SCIENTIFIC_REVIEW", f"Expected Gate 3 pause, got {s}"

    # Gate 3: Final Scientific Review -> TEST_COMPLETE
    s = wf.resume(
        "ws3-it-3gates",
        {"reviewer": "test_harness", "approved": True, "note": "integration_test Gate 3"},
    )
    assert s["status"] == "TEST_COMPLETE"


def test_ws1_wolfram_scripts_no_physics_symbol_do_table_iterator_collisions() -> None:
    """Guard against Wolfram Do/Table dynamic-scoping collisions with SM mass/Mandelstam symbols (e.g. {mt, ...})."""
    import re

    repo_root = Path(__file__).resolve().parents[1]
    forbidden_iters = {
        "s", "t", "u", "d", "eps", "muR",
        "me", "mm", "ml", "mu", "md", "mc", "ms", "mt", "mb",
        "mw", "mz", "mh", "cw", "sw", "EL", "GS",
    }
    hits: list[str] = []
    for fname in ("ws1_common.wl", "ws1_scalar_interferences.wls"):
        p = repo_root / "fixtures" / "process_compiler" / fname
        for lineno, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
            stripped = line.strip()
            if stripped.startswith("(*"):
                continue
            # Match Do/Table iterator clauses `, {var, ...}]` or `{var, iter}]`
            for m in re.finditer(r"(?:,\s*|\b(?:Do|Table)\s*\[.*,\s*)\{\s*([A-Za-z][A-Za-z0-9_]*)\s*,", stripped):
                var = m.group(1)
                if var in forbidden_iters:
                    hits.append(f"{fname}:{lineno}: {var} -> {stripped[:100]}")
    assert not hits, f"Dynamic-scoping physics-symbol iterator collision(s): {hits}"


def test_abiss_backend_rejects_corrupted_numeric_propagator_mass(tmp_path: Path) -> None:
    """AbissBackend.export_families_and_targets must hard-fail if any propagator carries a non-zero numeric mass."""
    from hep_agent.backends.abiss.backend import AbissBackend, ScalarInterferenceResult
    from hep_agent.process_compiler import load_process_spec

    spec = load_process_spec("e- e+ -> b bbar 2-loop")
    backend = AbissBackend(tmp_path)
    bad_payload = {
        "families": [
            {
                "family_id": "fam_corrupt_mass_1",
                "loop_momenta": ["q1", "q2"],
                "external_momenta": ["p1", "p2", "p3", "p4"],
                "momentum_conservation": {"p4": "p1 + p2 - p3"},
                "scalar_product_rules": {"p1^2": "0", "p2^2": "0", "p3^2": "mb^2", "(p1+p2)^2": "s", "(p1-p3)^2": "t", "(p2-p3)^2": "2*mb^2-s-t"},
                "propagators": [{"momentum": "q1", "mass": "1", "sign": 1}],
                "dimension_channels_active": [4],
                "kinematic_point": {"s": "6561", "t": "-956"},
                "targets_by_d0": {"4": [[1]]},
            }
        ]
    }
    dummy_sc = ScalarInterferenceResult(
        ir_root_dir=tmp_path,
        interferences_dir=tmp_path,
        files_by_d0={},
        sha256_by_relpath={},
        roundtrip_report={"passed": True},
        leakage_audit={"passed": True},
        immutability_report={"passed": True},
        raw_families_payload=bad_payload,
        job_id="test",
    )
    with pytest.raises(ValueError, match="Corrupted non-.*numeric propagator mass"):
        backend.export_families_and_targets(spec, dummy_sc, tmp_path / "out")


def test_amflow2_cache_never_aliases_crossed_t_u_integrals(tmp_path: Path) -> None:
    """Numeric MI pool index MUST key strictly on exact Symanzik (U,F) MI_... IDs, never MIC_... crossing IDs."""
    from hep_agent.amflow2_scheduler import (
        Amflow2GoldenConfig,
        _load_mi_pool_index,
        register_completed_family_voucher,
        schedule_deduplicated_bundle,
    )
    from hep_agent.integral_dedup import CanonicalFamilyBundle, CanonicalFamilySpec, PropagatorDef

    sp = {
        "p1^2": "0",
        "p2^2": "0",
        "p3^2": "mb^2",
        "(p1+p2)^2": "s",
        "(p1-p3)^2": "t",
        "(p2-p3)^2": "2*mb^2 - s - t",
    }
    # t-channel vs u-channel 1-loop box at asymmetric point s=6561, t=-956 (t != u!)
    fam_t = CanonicalFamilySpec(
        family_id="fam_box_t",
        loop_momenta=("q1",),
        external_momenta=("p1", "p2", "p3"),
        momentum_conservation={"p4": "p1 + p2 - p3"},
        scalar_product_rules=sp,
        propagators=(
            PropagatorDef("q1", "0"),
            PropagatorDef("q1 - p1", "0"),
            PropagatorDef("q1 - p1 - p2", "0"),
            PropagatorDef("q1 - p3", "mb"),
        ),
        kinematic_point={"s": "6561", "t": "-956"},
        mass_values={"mb": "47/10"},
        masters_by_d0={4: ((1, 1, 1, 1),)},
    )
    fam_u = CanonicalFamilySpec(
        family_id="fam_box_u",
        loop_momenta=("q1",),
        external_momenta=("p1", "p2", "p3"),
        momentum_conservation={"p4": "p1 + p2 - p3"},
        scalar_product_rules=sp,
        propagators=(
            PropagatorDef("q1", "0"),
            PropagatorDef("q1 - p2", "0"),
            PropagatorDef("q1 - p1 - p2", "0"),
            PropagatorDef("q1 - p3", "mb"),
        ),
        kinematic_point={"s": "6561", "t": "-956"},
        mass_values={"mb": "47/10"},
        masters_by_d0={4: ((1, 1, 1, 1),)},
    )
    run_dir = tmp_path / "runs" / "fam_t"
    run_dir.mkdir(parents=True)
    val_p = run_dir / "amflow2_values.wl"
    from hep_agent.amflow2_scheduler import compute_family_numeric_identity
    val_p.write_text(f'<|"d0"->4,"numeric_identity"->"{compute_family_numeric_identity(fam_t)}",'
                     f'"canonical_rules"->{{CanonInt["{fam_t.family_id}",{{1,1,1,1}}]->1}}|>\n', encoding="utf-8")
    register_completed_family_voucher(
        tmp_path,
        run_dir,
        spec=fam_t,
        numeric_identity=compute_family_numeric_identity(fam_t, d0=4, ordered_masters=[(1, 1, 1, 1)]),
        d0=4,
        ordered_masters=[(1, 1, 1, 1)],
        precision_goal=80,
        eps_order=6,
        max_laurent_pow=4,
        values_wl_path=val_p,
        job_id="job_t",
    )
    idx = _load_mi_pool_index(tmp_path)
    by_cmi = idx.get("by_canonical_mi") or {}
    assert by_cmi, "Expected exact MI entry in pool index"
    assert all("::MIC_" not in k for k in by_cmi), f"Forbidden crossing key MIC_ in numeric cache: {list(by_cmi)}"

    # Scheduling fam_u at the same point MUST NOT hit fam_t's cache entry!
    plan = schedule_deduplicated_bundle(
        tmp_path,
        CanonicalFamilyBundle(families=(fam_t, fam_u)),
        base_config=Amflow2GoldenConfig(precision_goal=70, eps_order=4),
        target_verified_digits=70,
        target_amplitude_eps_order=2,
        dry_run_plan_only=True,
    )
    assert plan["skipped_unique_mi_count"] == 1
    assert plan["pending_unique_mi_count"] == 1
    pending_fids = [b["family_id"] for b in plan["family_batches"] if b["pending_mi_count"] > 0]
    assert pending_fids == ["fam_box_u"]


def test_schedule_deduplicated_bundle_propagates_cross_family_k_shift(tmp_path: Path) -> None:
    """When host family A (k_shift=0) shares an exact MI with family B (k_shift=2), host A must elevate eps_order."""
    from hep_agent.amflow2_scheduler import Amflow2GoldenConfig, schedule_deduplicated_bundle
    from hep_agent.integral_dedup import CanonicalFamilyBundle, CanonicalFamilySpec, PropagatorDef

    sp = {"p1^2": "0", "p2^2": "0", "p3^2": "mb^2", "(p1+p2)^2": "s", "(p1-p3)^2": "t", "(p2-p3)^2": "2*mb^2 - s - t"}
    shared_props = (
        PropagatorDef("q1", "0"),
        PropagatorDef("q1 - p1 - p2", "0"),
    )
    fam_a = CanonicalFamilySpec(
        family_id="fam_host_a",
        loop_momenta=("q1",),
        external_momenta=("p1", "p2", "p3"),
        momentum_conservation={"p4": "p1 + p2 - p3"},
        scalar_product_rules=sp,
        propagators=shared_props + (PropagatorDef("q1 - p1", "0"),),
        kinematic_point={"s": "6561", "t": "-956"},
        mass_values={"mb": "47/10"},
        masters_by_d0={4: ((1, 1, 1), (1, 1, 0))},
    )
    fam_b = CanonicalFamilySpec(
        family_id="fam_other_b",
        loop_momenta=("q1",),
        external_momenta=("p1", "p2", "p3"),
        momentum_conservation={"p4": "p1 + p2 - p3"},
        scalar_product_rules=sp,
        propagators=shared_props,
        kinematic_point={"s": "6561", "t": "-956"},
        mass_values={"mb": "47/10"},
        masters_by_d0={4: ((1, 1),)},
    )
    plan = schedule_deduplicated_bundle(
        tmp_path,
        CanonicalFamilyBundle(families=(fam_a, fam_b)),
        base_config=Amflow2GoldenConfig(precision_goal=70, eps_order=4),
        k_shift_by_family={"fam_host_a": 0, "fam_other_b": 2},
        target_verified_digits=70,
        target_amplitude_eps_order=2,
        dry_run_plan_only=True,
    )
    host_batch = next(b for b in plan["family_batches"] if b["family_id"] == "fam_host_a")
    # 1-loop: 2*1 + target_amp_eps(2) + k_shift(2) = 6; guard_digits = max(15, 5*2) = 15 -> 85
    assert host_batch["config"]["eps_order"] >= 6
    assert host_batch["config"]["precision_goal"] >= 85


def test_stage5_and_stage6_audit_hardening_invariants() -> None:
    """Verify Stage 5 CanonicalFamilySpec has no invalid i0_prescription kwarg, hydrate script exists, and strict_unknown_families is wired."""
    repo_root = Path(__file__).resolve().parents[1]
    pipe_txt = (repo_root / "src/hep_agent/two_loop_pipeline.py").read_text(encoding="utf-8")
    assert "i0_prescription=fam.i0_prescription" not in pipe_txt
    assert "strict_unknown_families=True" in pipe_txt
    assert (repo_root / "fixtures/two_loop_engine/hydrate_family_d4_values.wls").is_file()
    asm_txt = (repo_root / "fixtures/two_loop_engine/series_assemble_generic.wls").read_text(encoding="utf-8")
    assert "strictUnknownFamilies" in asm_txt


def test_amflow2_skip_reduction_abort_detection_and_partial_cache_cleanup(tmp_path: Path) -> None:
    """Verify SkipReduction abort detector, dotted-master scheduling guard, and selective cache cleanup."""
    from hep_agent.amflow2_scheduler import (
        Amflow2GoldenConfig,
        _cleanup_incomplete_amflow_subsystems,
        _is_skip_reduction_abort,
        schedule_deduplicated_bundle,
    )
    from hep_agent.integral_dedup import CanonicalFamilyBundle, CanonicalFamilySpec, PropagatorDef

    # 1. Abort signature detection from stdout.log
    stdout_p = tmp_path / "stdout.log"
    stdout_p.write_text(
        '"AMFSystemDifferentialEquation: target master integrals not included in the differential equations" -> {j[f,1,0,1,0,0,0,0,2,0]}\n'
        '"AMFSystemDifferentialEquation: you have enabled \\"SkipReduction\\", please make sure..."\n',
        encoding="utf-8",
    )
    assert _is_skip_reduction_abort(stdout_p, {"passed": False, "error": "AMFlow 2.0 execution aborted unexpectedly."}) is True
    other_p = tmp_path / "other.log"
    other_p.write_text("unrelated timeout error\n", encoding="utf-8")
    assert _is_skip_reduction_abort(other_p, {"passed": False, "error": "timeout"}) is False

    # 2. Selective cache cleanup preserves completed Part 1 subsystems (diffeq+solution) and drops 0/ & aborted 13/
    amf_dir = tmp_path / "run1" / "cache" / "amf2test_amflow"
    for sub, files in [("0", ["kira"]), ("1", ["diffeq", "solution"]), ("2", ["diffeq", "solution"]), ("13", ["config", "preferred"])]:
        d = amf_dir / sub
        d.mkdir(parents=True)
        for fn in files:
            (d / fn).write_text("ok", encoding="utf-8")
    removed = _cleanup_incomplete_amflow_subsystems(tmp_path / "run1")
    assert sorted(removed) == ["cache/amf2test_amflow/0", "cache/amf2test_amflow/13"]
    assert (amf_dir / "1" / "solution").is_file()
    assert (amf_dir / "2" / "solution").is_file()
    assert not (amf_dir / "0").exists()
    assert not (amf_dir / "13").exists()

    # 3. Dotted masters must disable skip_reduction even when family is in basis_certified_families
    sp = {"p1^2": "0", "p2^2": "0", "p3^2": "mb^2", "(p1+p2)^2": "s", "(p1-p3)^2": "t", "(p2-p3)^2": "2*mb^2 - s - t"}
    fam_dot = CanonicalFamilySpec(
        family_id="fam_dotted_sunset",
        loop_momenta=("q1",),
        external_momenta=("p1", "p2", "p3"),
        momentum_conservation={"p4": "p1 + p2 - p3"},
        scalar_product_rules=sp,
        propagators=(PropagatorDef("q1", "mb"), PropagatorDef("q1 - p3", "mh")),
        kinematic_point={"s": "6561", "t": "-956"},
        mass_values={"mb": "209/50", "mh": "501/4"},
        masters_by_d0={4: ((1, 1), (1, 2))},
    )
    plan = schedule_deduplicated_bundle(
        tmp_path,
        CanonicalFamilyBundle(families=(fam_dot,)),
        base_config=Amflow2GoldenConfig(precision_goal=70, eps_order=4),
        basis_certified_families=("fam_dotted_sunset",),
        dry_run_plan_only=True,
    )
    b = plan["family_batches"][0]
    assert b["config"]["skip_reduction"] is False
    assert b["config"]["refine_basis"] is False


def test_mi_pool_index_never_downgrades_precision_or_laurent_order(tmp_path: Path) -> None:
    """A lower (max_laurent_pow, precision_goal) family sharing an exact MI MUST NEVER overwrite a higher entry."""
    from hep_agent.amflow2_scheduler import (
        _load_mi_pool_index,
        register_completed_family_voucher,
    )
    from hep_agent.integral_dedup import CanonicalFamilySpec, PropagatorDef

    sp = {"p1^2": "0", "p2^2": "0", "p3^2": "mb^2", "(p1+p2)^2": "s", "(p1-p3)^2": "t", "(p2-p3)^2": "2*mb^2 - s - t"}
    fam_hi = CanonicalFamilySpec(
        family_id="fam_hi",
        loop_momenta=("q1",),
        external_momenta=("p1", "p2", "p3"),
        momentum_conservation={"p4": "p1 + p2 - p3"},
        scalar_product_rules=sp,
        propagators=(PropagatorDef("q1", "mb"), PropagatorDef("q1 - p3", "mh")),
        kinematic_point={"s": "6561", "t": "-956"},
        mass_values={"mb": "209/50", "mh": "501/4"},
        masters_by_d0={4: ((1, 1),)},
    )
    fam_lo = CanonicalFamilySpec(
        family_id="fam_lo",
        loop_momenta=("q1",),
        external_momenta=("p1", "p2", "p3"),
        momentum_conservation={"p4": "p1 + p2 - p3"},
        scalar_product_rules=sp,
        propagators=(PropagatorDef("q1", "mb"), PropagatorDef("q1 - p3", "mh")),
        kinematic_point={"s": "6561", "t": "-956"},
        mass_values={"mb": "209/50", "mh": "501/4"},
        masters_by_d0={4: ((1, 1),)},
    )
    d_hi = tmp_path / "runs" / "hi"
    d_lo = tmp_path / "runs" / "lo"
    d_hi.mkdir(parents=True)
    d_lo.mkdir(parents=True)
    w_hi = d_hi / "amflow2_values.wl"
    w_lo = d_lo / "amflow2_values.wl"
    from hep_agent.amflow2_scheduler import compute_family_numeric_identity
    for fam, wl in ((fam_hi, w_hi), (fam_lo, w_lo)):
        wl.write_text(f'<|"d0"->4,"numeric_identity"->"{compute_family_numeric_identity(fam)}",'
                      f'"canonical_rules"->{{CanonInt["{fam.family_id}",{{1,1}}]->1}}|>\n', encoding="utf-8")
    register_completed_family_voucher(
        tmp_path, d_hi, spec=fam_hi, numeric_identity=compute_family_numeric_identity(fam_hi, d0=4, ordered_masters=[(1, 1)]), d0=4,
        ordered_masters=[(1, 1)], precision_goal=105, eps_order=14, max_laurent_pow=10,
        values_wl_path=w_hi, job_id="job_hi",
    )
    register_completed_family_voucher(
        tmp_path, d_lo, spec=fam_lo, numeric_identity=compute_family_numeric_identity(fam_lo, d0=4, ordered_masters=[(1, 1)]), d0=4,
        ordered_masters=[(1, 1)], precision_goal=65, eps_order=6, max_laurent_pow=2,
        values_wl_path=w_lo, job_id="job_lo",
    )
    idx = _load_mi_pool_index(tmp_path)
    by_cmi = idx["by_canonical_mi"]
    assert len(by_cmi) == 1
    rec = next(iter(by_cmi.values()))
    assert rec["precision_goal"] == 105
    assert rec["max_laurent_pow"] == 10
    assert rec["values_wl_path"] == str(w_hi)

    # Also verify WOLFRAM_PACLET_ALLOW_INTERNET=0 is present in amflow2_scheduler.py
    sched_src = (Path(__file__).resolve().parents[1] / "src/hep_agent/amflow2_scheduler.py").read_text(encoding="utf-8")
    assert '"WOLFRAM_PACLET_ALLOW_INTERNET": "0"' in sched_src


def test_stage5_respects_explicit_eps_order_max_and_all_d0_coeff_poles(tmp_path: Path) -> None:
    """D1 contract: Stage 5 must honor explicit target_amplitude_eps_order (no silent max(2,...) override)
    and account for required_eps_min across ALL active D0=4,6,8 channels."""
    from hep_agent.amflow2_scheduler import Amflow2GoldenConfig, schedule_deduplicated_bundle
    from hep_agent.integral_dedup import CanonicalFamilyBundle, CanonicalFamilySpec, PropagatorDef

    repo_root = Path(__file__).resolve().parents[1]
    pipe_txt = (repo_root / "src/hep_agent/two_loop_pipeline.py").read_text(encoding="utf-8")
    assert "max(2, target_amplitude_eps_order)" not in pipe_txt
    stage_txt = (repo_root / "scripts/two_loop_stage.py").read_text(encoding="utf-8")
    assert "target_amplitude_eps_order=int(spec.precision_policy.eps_order_max)" in stage_txt

    sp = {"p1^2": "0", "p2^2": "0", "p3^2": "mb^2", "(p1+p2)^2": "s", "(p1-p3)^2": "t", "(p2-p3)^2": "2*mb^2 - s - t"}
    fam = CanonicalFamilySpec(
        family_id="fam_2l_d6_deep_pole",
        loop_momenta=("q1", "q2"),
        external_momenta=("p1", "p2", "p3"),
        momentum_conservation={"p4": "p1 + p2 - p3"},
        scalar_product_rules=sp,
        propagators=(PropagatorDef("q1", "mb"), PropagatorDef("q2", "mb"), PropagatorDef("q1 - q2", "0")),
        kinematic_point={"s": "6561", "t": "-956"},
        mass_values={"mb": "209/50"},
        masters_by_d0={4: ((1, 1, 1),)},
    )
    bundle = CanonicalFamilyBundle(
        families=(fam,),
        targets_metadata={"fam_2l_d6_deep_pole": {"4": {"required_eps_min": -2}, "6": {"required_eps_min": -4}}},
    )
    plan0 = schedule_deduplicated_bundle(
        tmp_path,
        bundle,
        base_config=Amflow2GoldenConfig(d0=4, precision_goal=60, eps_order=4),
        k_shift_by_family={"fam_2l_d6_deep_pole": 3},
        target_verified_digits=60,
        target_amplitude_eps_order=0,
        dry_run_plan_only=True,
    )
    # 2-loop: 2*2 + (0 - (-4) + 3) = 11 (uses D0=6's -4 pole, NOT silent +2 -> 13!)
    assert plan0["family_batches"][0]["config"]["eps_order"] == 11
    assert plan0["family_batches"][0]["config"]["precision_goal"] == 95


def test_seam_p0_1_and_p1_6_mass_enrichment_exact_cms_kc_map_and_manifold(tmp_path: Path) -> None:
    """Verify [SEAM-P0-1] & [SEAM-P1-6]: exact rational/Sqrt CMS real parts, cross-stage mass enrichment,
    conflict rejection, order-independent kc_map with locked EL/GS, on-shell u manifold, and i0 direction."""
    from types import SimpleNamespace
    from unittest.mock import patch

    import hep_agent.two_loop_pipeline as tlp
    from hep_agent.integral_dedup import CanonicalFamilyBundle, CanonicalFamilySpec
    from hep_agent.process_spec import ProcessCalculationSpec

    # 1. Exact rational CMS real part (zero rounding) + Sqrt[...] CMS evaluation
    assert tlp._real_part_exact_str("182307/2000 - 17/1250*I", dps=60) == "182307/2000"
    assert (
        tlp._real_part_exact_str("411412685516/4512982949 - 1018602632/4512982949*I", dps=60)
        == "411412685516/4512982949"
    )
    sqrt_re = tlp._real_part_exact_str("Sqrt[83151789/10000 - 2479/1000*I]", dps=140)
    assert len(sqrt_re) >= 120
    with mp.workdps(160):
        expected_re = mp.re(mp.sqrt(mp.mpc(mp.mpf(83151789) / 10000, -mp.mpf(2479) / 1000)))
        assert abs(mp.mpf(sqrt_re) - expected_re) < mp.mpf("1e-135")

    # 2. Composite xi_Q=2 "Sqrt[2]*mw" + "mw2" enriched identically across Stage 3, Stage 4, and Stage 5
    fam_xi2 = CanonicalFamilySpec(
        family_id="F_xi2",
        loop_momenta=("q1", "q2"),
        external_momenta=("p1", "p2", "p3"),
        momentum_conservation={"p4": "p1 + p2 - p3"},
        scalar_product_rules={"p1^2": "mw2", "(p1+p2)^2": "s"},
        propagators=({"momentum": "q1", "mass": "Sqrt[2]*mw"}, {"momentum": "q2", "mass": "mb"}),
        mass_values={"mb": "209/50"},
        kinematic_point={"s": "6561", "t": "-956"},
        kinematic_point_group="pt1",
        dimension_channels_active=(4, 6),
        targets_by_d0={4: ((1, 1),)},
    )
    enriched = tlp._enrich_bundle_mass_values(CanonicalFamilyBundle(families=(fam_xi2,)), extra_mass_values={"mw": "80"})
    assert enriched.families[0].mass_values["mw"] == "80"

    # Conflicting sibling mass_values must raise ValueError (no sibling-order clobbering!)
    fam_a = CanonicalFamilySpec(
        family_id="F_sib_a",
        loop_momenta=("q1",),
        external_momenta=("p1", "p2", "p3"),
        momentum_conservation={"p4": "p1 + p2 - p3"},
        scalar_product_rules={"(p1+p2)^2": "s"},
        propagators=({"momentum": "q1", "mass": "mw"},),
        mass_values={"mw": "80"},
        kinematic_point={"s": "6561", "t": "-956"},
        kinematic_point_group="pt1",
    )
    fam_b = CanonicalFamilySpec(
        family_id="F_sib_b",
        loop_momenta=("q1",),
        external_momenta=("p1", "p2", "p3"),
        momentum_conservation={"p4": "p1 + p2 - p3"},
        scalar_product_rules={"(p1+p2)^2": "s"},
        propagators=({"momentum": "q1", "mass": "mw"},),
        mass_values={"mw": "81"},
        kinematic_point={"s": "6561", "t": "-956"},
        kinematic_point_group="pt1",
    )
    with pytest.raises(ValueError, match="Conflicting mass_values"):
        tlp._enrich_bundle_mass_values(CanonicalFamilyBundle(families=(fam_a, fam_b)))

    orch = tlp.TwoLoopPipelineOrchestrator(tmp_path / "ws")
    orch.check_resources_or_raise = lambda label: {"ok": True}  # type: ignore[method-assign]
    staged_s4_masses: list[dict[str, str]] = []

    def fake_stage_s4(fam_dir: Path, fam: CanonicalFamilySpec, targets: list[tuple[int, ...]]) -> dict[str, object]:
        staged_s4_masses.append(dict(fam.mass_values))
        (fam_dir / "target").write_text(f"{fam.kira_topology}[1,1]\n", encoding="utf-8")
        res_d = fam_dir / "results" / str(fam.kira_topology)
        res_d.mkdir(parents=True, exist_ok=True)
        (res_d / "kira_target.m").write_text("{}", encoding="utf-8")
        (res_d / "masters").write_text(f"{fam.kira_topology}[1,1]\n", encoding="utf-8")
        return {"set_flags": []}

    class DummyRunner:
        def __init__(self, root: Path) -> None:
            pass

        def submit(self, *a: object, **kw: object) -> None:
            pass

        def wait(self, job_id: str, **kw: object) -> dict[str, object]:
            return {"job_id": job_id, "state": "SUCCEEDED", "elapsed_seconds": 0.01}

    with (
        patch.object(tlp, "stage_kira_lowering_directory", side_effect=fake_stage_s4),
        patch.object(tlp, "JobRunner", DummyRunner),
    ):
        s4_res = orch.run_stage4_sharded_kira_reduction(
            CanonicalFamilyBundle(families=(fam_xi2,)),
            {},
            tmp_path / "ws/s4",
            extra_mass_values={"mw": "80"},
            threads=1,
        )
    assert staged_s4_masses[0]["mw"] == "80"
    assert s4_res["passed"] is True

    # 3. Order-independent kc_map, locked EL/GS=1, on-shell u manifold check, and i0_prescription -> direction
    sp1 = load_process_spec(SPECS_DIR / "ee_bbbar_2loop_spec.json")
    d1 = sp1.model_dump(mode="json")
    d1["kinematics"]["mandelstam_point"] = {"s": "6561", "t": "-956", "EL": "7"}
    d1["physics_scheme"]["masses_GeV"] = {**d1["physics_scheme"]["masses_GeV"], "m": "2", "m2": "3"}
    kc1 = tlp._build_stage6_kc_map(ProcessCalculationSpec.model_validate(d1))
    d2 = sp1.model_dump(mode="json")
    d2["kinematics"]["mandelstam_point"] = {"s": "6561", "t": "-956", "GS": "9"}
    d2["physics_scheme"]["masses_GeV"] = {"m2": "3", "m": "2", **d2["physics_scheme"]["masses_GeV"]}
    kc2 = tlp._build_stage6_kc_map(ProcessCalculationSpec.model_validate(d2))
    assert kc1["EL"] == "1" and kc1["GS"] == "1"
    assert kc2["EL"] == "1" and kc2["GS"] == "1"
    assert kc1["m"] == "2" and kc1["m2"] == "3" and kc2["m2"] == "3"

    d_inc = sp1.model_dump(mode="json")
    d_inc["kinematics"]["mandelstam_point"] = {"s": "10000", "t": "-2500", "u": "999"}
    sp_inc = ProcessCalculationSpec.model_validate(d_inc)
    man_bb = _synthetic_manifest_for(sp1)
    with pytest.raises(ValueError, match="Inconsistent Mandelstam 'u'"):
        tlp.build_ir_operator_from_manifest(man_bb, sp_inc)
    with pytest.raises(ValueError, match="Inconsistent Mandelstam 'u'"):
        tlp._build_stage6_kc_map(sp_inc, manifest=man_bb)

    d_mi0 = sp1.model_dump(mode="json")
    d_mi0["physics_scheme"]["i0_prescription"] = "-i0"
    _, _, meta_mi0 = tlp.build_ir_operator_from_manifest(man_bb, ProcessCalculationSpec.model_validate(d_mi0))
    assert meta_mi0["direction"] == -1


def test_seam_p0_2_p0_3_p0_17_and_p1_4_inventory_collisions_and_stage2(tmp_path: Path) -> None:
    """Verify [SEAM-P0-2], [SEAM-P0-3], [SEAM-P0-17], & [SEAM-P1-4]: metadata corner seeding, D0!=4 isolation,
    topology collision guards, Stage-2 (fam_id, d0) deduplication, worker passed check, and idempotent reconnect."""
    from unittest.mock import patch

    import hep_agent.two_loop_pipeline as tlp
    from hep_agent.integral_dedup import CanonicalFamilyBundle, CanonicalFamilySpec
    from hep_agent.paths import read_json

    orch = tlp.TwoLoopPipelineOrchestrator(tmp_path / "ws")
    orch.check_resources_or_raise = lambda label: {"ok": True}  # type: ignore[method-assign]

    spr_bb = {
        "p1^2": "0",
        "p2^2": "0",
        "p3^2": "mb^2",
        "p4^2": "mb^2",
        "(p1+p2)^2": "s",
        "(p1-p3)^2": "t",
    }

    # 1. Metadata-only targets seeded in Stage 3 even when sibling already has masters_by_d0
    f_with_m = CanonicalFamilySpec(
        family_id="F_m",
        loop_momenta=("q1",),
        external_momenta=("p1", "p2", "p3"),
        momentum_conservation={"p4": "p1 + p2 - p3"},
        scalar_product_rules=spr_bb,
        propagators=({"momentum": "q1", "mass": "mb"},),
        mass_values={"mb": "209/50"},
        kinematic_point={"s": "6561", "t": "-956"},
        masters_by_d0={4: ((1,),)},
    )
    f_meta_only = CanonicalFamilySpec(
        family_id="F_meta",
        loop_momenta=("q1",),
        external_momenta=("p1", "p2", "p3"),
        momentum_conservation={"p4": "p1 + p2 - p3"},
        scalar_product_rules=spr_bb,
        propagators=({"momentum": "q1", "mass": "mb"}, {"momentum": "q1-p1-p2", "mass": "mb"}),
        mass_values={"mb": "209/50"},
        kinematic_point={"s": "6561", "t": "-956"},
        masters_by_d0={},
        targets_by_d0={},
    )
    b_meta = CanonicalFamilyBundle(
        families=(f_with_m, f_meta_only),
        targets_metadata={"F_meta": {"4": {"targets": [[2, 1]]}}},
    )
    dedup_res = orch.run_pak_deduplication_and_export_preferred(b_meta, tmp_path / "ws/s3_dedup")
    assert "F_meta" in dedup_res["preferred_master_files"]

    # D=6 masters never fall back to active_masters(4)
    f_d6_only = CanonicalFamilySpec(
        family_id="F_d6",
        loop_momenta=("q1",),
        external_momenta=("p1", "p2", "p3"),
        momentum_conservation={"p4": "p1 + p2 - p3"},
        scalar_product_rules=spr_bb,
        propagators=({"momentum": "q1", "mass": "mb"},),
        mass_values={"mb": "209/50"},
        kinematic_point={"s": "6561", "t": "-956"},
        dimension_channels_active=(6,),
        masters_by_d0={6: ((1,),)},
    )
    assert f_d6_only.active_masters(4) == ()

    # 2. Colliding kira_topology ("fam_A" vs "Fam_A" sharing kira_topology) rejected at same point, disambiguated across incompatible points
    f_coll_1 = CanonicalFamilySpec(
        family_id="fam_A",
        kira_topology="sharedtopo",
        loop_momenta=("q1",),
        external_momenta=("p1", "p2", "p3"),
        momentum_conservation={"p4": "p1 + p2 - p3"},
        scalar_product_rules=spr_bb,
        propagators=({"momentum": "q1", "mass": "mb"},),
        mass_values={"mb": "209/50"},
        kinematic_point={"s": "6561", "t": "-956"},
    )
    f_coll_2 = CanonicalFamilySpec(
        family_id="Fam_A",
        kira_topology="sharedtopo",
        loop_momenta=("q1",),
        external_momenta=("p1", "p2", "p3"),
        momentum_conservation={"p4": "p1 + p2 - p3"},
        scalar_product_rules=spr_bb,
        propagators=({"momentum": "q1", "mass": "mb"},),
        mass_values={"mb": "209/50"},
        kinematic_point={"s": "6561", "t": "-956"},
    )
    with pytest.raises(ValueError, match="Colliding kira_topology"):
        CanonicalFamilyBundle(families=(f_coll_1, f_coll_2))

    f_coll_pt2 = CanonicalFamilySpec(
        family_id="Fam_A",
        kira_topology="sharedtopo",
        loop_momenta=("q1",),
        external_momenta=("p1", "p2", "p3"),
        momentum_conservation={"p4": "p1 + p2 - p3"},
        scalar_product_rules=spr_bb,
        propagators=({"momentum": "q1", "mass": "mb"},),
        mass_values={"mb": "209/50"},
        kinematic_point={"s": "10000", "t": "-2500"},
    )
    slugs = tlp._family_storage_slug_map((f_coll_1, f_coll_pt2))
    assert slugs["fam_A"] != slugs["Fam_A"]

    # 3. Stage 2 [SEAM-P0-17] & [SEAM-P1-4]: (fam_id, d0) separation, passed=False worker rejection, idempotent reconnect
    spec_bb = load_process_spec(SPECS_DIR / "ee_bbbar_2loop_spec.json")
    man_p = tmp_path / "ws/man.json"
    stg_p = tmp_path / "ws/disc.m"
    man_p.parent.mkdir(parents=True, exist_ok=True)
    man_p.write_text("{}", encoding="utf-8")
    stg_p.write_text("{}", encoding="utf-8")

    dispatched_1l: list[tuple[str, int]] = []
    fail_worker = True

    class FakeBackend:
        wolfram_bin = "/bin/echo"

        def _resolve_amflow_tools(self) -> dict[str, str]:
            return {}

        def _resolve_abiss_m(self) -> str:
            return "abiss.m"

        def _run_wolfram_job(self, *, job_id: str, script_rel: str, work_dir: Path, env_extra: dict[str, str], **kw: object) -> dict[str, object]:
            if "ws3_solve_one_1l_family" in script_rel:
                req = read_json(Path(env_extra["HEP_WS3_AMF1L_REQ"]))
                dispatched_1l.append((str(req["spec_m_path"]), int(req["d0"])))
                atomic_json(Path(env_extra["HEP_WS3_AMF1L_REP"]), {"passed": not fail_worker, "error": "mock_fail" if fail_worker else None})
                return {"job_id": job_id, "state": "SUCCEEDED"}
            req = read_json(Path(env_extra["HEP_WS3_S2_REQ"]))
            if req["mode"] == "shard_reduce":
                idx = int(req["shard_index"])
                Path(req["shard_out_m"]).write_text("0\n", encoding="utf-8")
                miss_d0 = 4 if idx == 0 else 6
                atomic_json(
                    Path(req["missing_json"]),
                    {
                        "missing_families": [
                            {
                                "fam_id": "F1L_shared",
                                "d0": miss_d0,
                                "fam_key": f"k_{miss_d0}",
                                "spec_m_path": f"/spec_d{miss_d0}.m",
                                "cache_file": f"/cache_d{miss_d0}.wl",
                                "targets": [[1, 1 if idx == 0 else 2]],
                            }
                        ]
                    },
                )
                atomic_json(Path(env_extra["HEP_WS3_S2_REP"]), {"passed": True})
                return {"job_id": job_id, "state": "SUCCEEDED"}
            atomic_json(Path(env_extra["HEP_WS3_S2_REP"]), {"passed": True})
            return {"job_id": job_id, "state": "SUCCEEDED"}

    with patch.object(tlp, "get_backend", return_value=FakeBackend()):
        with pytest.raises(RuntimeError, match="passed!=True"):
            orch.run_stage2_extended_1l_and_ct(spec_bb, man_p, stg_p, tmp_path / "ws/s2_out", cpu_ids=[0, 1])

        fail_worker = False
        dispatched_1l.clear()
        s2_ok = orch.run_stage2_extended_1l_and_ct(spec_bb, man_p, stg_p, tmp_path / "ws/s2_out", cpu_ids=[0, 1])
        assert s2_ok["passed"] is True
        assert sorted(dispatched_1l) == [("/spec_d4.m", 4), ("/spec_d6.m", 6)]
        assert not (tmp_path / "ws/s2_out/shards").exists()

        # Re-entering Stage 2 on the same directory after shards/ cleanup must reconnect cleanly!
        dispatched_1l.clear()
        s2_re = orch.run_stage2_extended_1l_and_ct(spec_bb, man_p, stg_p, tmp_path / "ws/s2_out", cpu_ids=[0, 1])
        assert s2_re["passed"] is True
        assert s2_re.get("reused_checkpoint") is True
        assert dispatched_1l == []


def test_seam_p0_4_p0_5_p1_1_and_p1_2_kira_closure_rotation_and_input_digests(tmp_path: Path) -> None:
    """Verify [SEAM-P0-4], [SEAM-P0-5], [SEAM-P1-1], & [SEAM-P1-2]: Stage-4 tautology rejection & scratch
    preservation on failure, fingerprint-bound checkpoint invalidation, Stage-5 rotated basis un-certification
    & scaling alignment, and input-bound attempt digests."""
    from types import SimpleNamespace
    from unittest.mock import patch

    import hep_agent.two_loop_pipeline as tlp
    from hep_agent.integral_dedup import CanonicalFamilyBundle, CanonicalFamilySpec

    orch = tlp.TwoLoopPipelineOrchestrator(tmp_path / "ws")
    orch.check_resources_or_raise = lambda label: {"ok": True}  # type: ignore[method-assign]

    fam = CanonicalFamilySpec(
        family_id="F_rot",
        loop_momenta=("q1", "q2"),
        external_momenta=("p1", "p2", "p3"),
        momentum_conservation={"p4": "p1 + p2 - p3"},
        scalar_product_rules={
            "p1^2": "0",
            "p2^2": "0",
            "p3^2": "mb^2",
            "p4^2": "mb^2",
            "(p1+p2)^2": "s",
            "(p1-p3)^2": "t",
        },
        propagators=({"momentum": "q1", "mass": "mb"}, {"momentum": "q2", "mass": "mb"}, {"momentum": "q1-q2", "mass": "0"}),
        mass_values={"mb": "209/50"},
        kinematic_point={"s": "6561", "t": "-956"},
        dimension_channels_active=(4, 6),
        targets_by_d0={4: ((1, 1, 1),)},
        scaling_by_d0={4: ("s", "mb^2", "1")},
        masters_by_d0={4: ((1, 1, 0), (1, 0, 1), (0, 1, 1))},
    )

    class TautologyRunner:
        def __init__(self, root: Path) -> None:
            pass

        def submit(self, job_id: str, *, cwd: Path, **kw: object) -> None:
            (cwd / "firefly_saves").mkdir(parents=True, exist_ok=True)
            (cwd / "firefly_saves/state.dat").write_text("keep", encoding="utf-8")
            res_d = cwd / "results" / fam.kira_topology
            res_d.mkdir(parents=True, exist_ok=True)
            # Self-tautology T -> T without masters file MUST fail closure & preserve firefly_saves!
            (res_d / "kira_target.m").write_text(f"{{{fam.kira_topology}[1,1,1] -> {fam.kira_topology}[1,1,1]}}\n", encoding="utf-8")

        def wait(self, job_id: str, **kw: object) -> dict[str, object]:
            return {"job_id": job_id, "state": "SUCCEEDED", "elapsed_seconds": 0.01}

    with patch.object(tlp, "JobRunner", TautologyRunner):
        s4_bad = orch.run_stage4_sharded_kira_reduction(CanonicalFamilyBundle(families=(fam,)), {}, tmp_path / "ws/s4_bad", threads=1)
    assert s4_bad["passed"] is False
    assert (Path(s4_bad["families"]["F_rot"]["kira_exec_dir"]) / "firefly_saves/state.dat").is_file()

    # Valid reduction with masters file passes, AND mutating targets invalidates checkpoint
    kira_submits = 0

    class ValidKiraRunner:
        def __init__(self, root: Path) -> None:
            pass

        def submit(self, job_id: str, *, cwd: Path, **kw: object) -> None:
            nonlocal kira_submits
            kira_submits += 1
            res_d = cwd / "results" / fam.kira_topology
            res_d.mkdir(parents=True, exist_ok=True)
            (res_d / "masters").write_text(f"{fam.kira_topology}[1,1,0]\n", encoding="utf-8")
            t_lines = [ln.strip() for ln in (cwd / "target").read_text(encoding="utf-8").splitlines() if ln.strip()]
            rules = ", ".join(f"{t} -> {fam.kira_topology}[1,1,0]" for t in t_lines if t != f"{fam.kira_topology}[1,1,0]")
            (res_d / "kira_target.m").write_text("{" + rules + "}\n", encoding="utf-8")

        def wait(self, job_id: str, **kw: object) -> dict[str, object]:
            return {"job_id": job_id, "state": "SUCCEEDED", "elapsed_seconds": 0.01}

    with patch.object(tlp, "JobRunner", ValidKiraRunner):
        s4_ok1 = orch.run_stage4_sharded_kira_reduction(CanonicalFamilyBundle(families=(fam,)), {}, tmp_path / "ws/s4_ok", threads=1)
        assert s4_ok1["passed"] is True and kira_submits == 1
        s4_ok2 = orch.run_stage4_sharded_kira_reduction(CanonicalFamilyBundle(families=(fam,)), {}, tmp_path / "ws/s4_ok", threads=1)
        assert s4_ok2["families"]["F_rot"].get("reused_checkpoint") is True and kira_submits == 1
        fam_mut = CanonicalFamilySpec.from_dict({**fam.to_dict(), "targets_by_d0": {"4": [[2, 1, 1]]}})
        s4_ok3 = orch.run_stage4_sharded_kira_reduction(CanonicalFamilyBundle(families=(fam_mut,)), {}, tmp_path / "ws/s4_ok", threads=1)
        assert not s4_ok3["families"]["F_rot"].get("reused_checkpoint") and kira_submits == 2

    # [SEAM-P0-5]: Stage 5 drops Stage-4 card certificate & aligns scaling_by_d0 on rotated independent_masters
    seen_cert_fids: list[list[str]] = []
    seen_rem_cfg: list[tuple[bool, tuple[str, ...]]] = []
    d4_p = tmp_path / "ws/d4.wl"
    d4_p.write_text("<||>", encoding="utf-8")

    with (
        patch.object(
            tlp,
            "probe_family_k_shift",
            return_value=SimpleNamespace(max_k_shift=0, independent_masters=[(1, 1, 0), (0, 1, 1)], kira_rules_path="", to_dict=lambda: {}),
        ),
        patch.object(
            tlp,
            "schedule_deduplicated_bundle",
            side_effect=lambda root, b, **kw: (seen_cert_fids.append(list(kw["basis_certified_families"])), {"executions": []})[1],  # type: ignore[arg-type]
        ),
        patch.object(tlp, "_load_mi_pool_index", return_value={"by_canonical_mi": {}}),
        patch.object(
            tlp,
            "evaluate_family_amflow2",
            side_effect=lambda root, f, cfg, **kw: (
                seen_rem_cfg.append((cfg.skip_reduction, f.scaling_by_d0.get(4, ()))),
                {"passed": True, "values_wl_path": str(d4_p)},
            )[1],
        ),
        patch.object(tlp, "apply_tarasov_dimension_shift", return_value={"passed": True, "shifted_values_by_d0": {"6": str(d4_p)}}),
    ):
        s5_rot = orch.run_stage5_tarasov_and_amflow2(
            CanonicalFamilyBundle(families=(fam,)),
            {
                "families": {
                    "F_rot": {
                        "active_masters": [[1, 1, 0], [1, 0, 1], [0, 1, 1]],
                        "basis_certification": {"certified": True},
                    }
                }
            },
            tmp_path / "ws/s5_rot",
            n_threads=1,
        )
    assert s5_rot["passed"] is True
    assert seen_cert_fids == [[]]
    assert seen_rem_cfg == [(False, ("s", "1"))]

    # [SEAM-P1-1]: Stage 4 jobs.yaml omits 'd:' cap and omits 'integral_ordering: 5' when preferred_masters is active
    s4_yaml = (Path(s4_ok3["families"]["F_rot"]["kira_exec_dir"]) / "jobs.yaml").read_text(encoding="utf-8")
    assert "d:" not in s4_yaml
    assert "preferred_masters: preferred" in s4_yaml
    assert "integral_ordering" not in s4_yaml

    # [SEAM-P1-2]: Content-addressed keys isolate helper vs Stage 5 AND reuse identical inputs across attempt bumps
    probe_atts: list[str] = []
    sched_atts: list[str] = []
    with (
        patch.object(
            tlp,
            "probe_family_k_shift",
            side_effect=lambda root, f, **kw: (
                probe_atts.append(str(kw["attempt"])),
                SimpleNamespace(max_k_shift=0, independent_masters=[(1, 1, 0)], kira_rules_path="", to_dict=lambda: {}),
            )[1],
        ),
        patch.object(
            tlp,
            "schedule_deduplicated_bundle",
            side_effect=lambda root, b, **kw: (sched_atts.append(str(kw["attempt"])), {"executions": []})[1],
        ),
        patch.object(tlp, "_load_mi_pool_index", return_value={"by_canonical_mi": {}}),
        patch.object(tlp, "evaluate_family_amflow2", return_value={"passed": True, "values_wl_path": str(d4_p)}),
        patch.object(tlp, "apply_tarasov_dimension_shift", return_value={"passed": True, "shifted_values_by_d0": {"6": str(d4_p)}}),
    ):
        orch.schedule_d4_amflow2_and_tarasov_shifts(
            CanonicalFamilyBundle(families=(fam,)), dry_run_plan_only=False, job_prefix="ws3-2l", attempt="a0004"
        )
        orch.run_stage5_tarasov_and_amflow2(
            CanonicalFamilyBundle(families=(fam,)),
            {"families": {"F_rot": {"active_masters": [[1, 1, 0], [1, 0, 1]]}}},
            tmp_path / "ws/s5_a4",
            extra_mass_values={"mw": "80"},
            job_prefix="ws3-2l",
            attempt="a0004",
            n_threads=1,
        )
        orch.run_stage5_tarasov_and_amflow2(
            CanonicalFamilyBundle(families=(fam,)),
            {"families": {"F_rot": {"active_masters": [[1, 1, 0], [1, 0, 1]]}}},
            tmp_path / "ws/s5_a5",
            extra_mass_values={"mw": "80"},
            job_prefix="ws3-2l",
            attempt="a0005",
            n_threads=1,
        )
    assert sched_atts[0] != sched_atts[1]
    assert sched_atts[1] == sched_atts[2]
    assert probe_atts[1] == probe_atts[2]


def test_seam_p0_6_p0_7_p0_8_and_p0_9_depth_partial_pool_and_point2_transport(tmp_path: Path) -> None:
    """Verify [SEAM-P0-6..9]: workflow --target-eps-order, zero serialization drift, shifted cutoff verification,
    partial-pool hit preservation, fail-closed Stage-5/6 upstream guards, and deduplicated Point-2 ODE transport."""
    from types import SimpleNamespace
    from unittest.mock import patch

    import hep_agent.two_loop_pipeline as tlp
    from hep_agent.integral_dedup import CanonicalFamilyBundle, CanonicalFamilySpec
    from hep_agent.paths import read_json
    from hep_agent.process_spec import ProcessCalculationSpec

    orch = tlp.TwoLoopPipelineOrchestrator(tmp_path / "ws")
    orch.check_resources_or_raise = lambda label: {"ok": True}  # type: ignore[method-assign]

    # 1. [SEAM-P0-6]: --target-eps-order in plan, zero serialization drift, and shifted cutoff check
    sp_bb = load_process_spec(SPECS_DIR / "ee_bbbar_2loop_spec.json")
    d_eps2 = sp_bb.model_dump(mode="json")
    d_eps2["precision_policy"]["eps_order_max"] = 2
    plan_doc = tlp.compile_two_loop_workflow_plan(tmp_path / "ws/wf", ProcessCalculationSpec.model_validate(d_eps2), "r_eps2")
    s5_argv = next(t["argv"] for t in plan_doc["plan"] if t["task_id"] == "stage_5_tarasov_and_amflow2")
    assert "--target-eps-order" in s5_argv and "2" in s5_argv

    spr_bb = {
        "p1^2": "0",
        "p2^2": "0",
        "p3^2": "mb^2",
        "p4^2": "mb^2",
        "(p1+p2)^2": "s",
        "(p1-p3)^2": "t",
    }
    fam = CanonicalFamilySpec(
        family_id="F_c",
        loop_momenta=("q1", "q2"),
        external_momenta=("p1", "p2", "p3"),
        momentum_conservation={"p4": "p1 + p2 - p3"},
        scalar_product_rules=spr_bb,
        propagators=({"momentum": "q1", "mass": "mb"}, {"momentum": "q2", "mass": "mb"}),
        mass_values={"mb": "209/50"},
        kinematic_point={"s": "6561", "t": "-956"},
        dimension_channels_active=(4, 6),
        masters_by_d0={4: ((1, 1), (2, 1))},
        targets_by_d0={4: ((1, 1), (2, 1))},
    )
    b_mem = CanonicalFamilyBundle(families=(fam,), targets_metadata={})
    fp, tp = b_mem.write_to_dir(tmp_path / "ws/ser")
    b_disk = CanonicalFamilyBundle.from_files(fp, tp)
    assert tlp._family_min_coeff_eps_from_meta(fam, b_mem.targets_metadata) == -4
    assert tlp._family_min_coeff_eps_from_meta(b_disk.families[0], b_disk.targets_metadata) == -4

    trunc_wl = tmp_path / "ws/trunc.wl"
    trunc_wl.parent.mkdir(parents=True, exist_ok=True)
    trunc_wl.write_text('<|"max_laurent_pow" -> 0|>\n', encoding="utf-8")
    ok_wl = tmp_path / "ws/ok.wl"
    ok_wl.write_text('<|"d0"->4,"numeric_identity"->"source-id","canonical_rules"->{CanonInt["F_src",{1,1}]->1}|>\n', encoding="utf-8")
    with (
        patch.object(tlp, "probe_family_k_shift", return_value=SimpleNamespace(max_k_shift=1, independent_masters=[(1, 1), (2, 1)], to_dict=lambda: {})),
        patch.object(tlp, "schedule_deduplicated_bundle", return_value={"executions": []}),
        patch.object(tlp, "_load_mi_pool_index", return_value={"by_canonical_mi": {}}),
        patch.object(tlp, "evaluate_family_amflow2", return_value={"passed": True, "values_wl_path": str(ok_wl)}),
        patch.object(tlp, "apply_tarasov_dimension_shift", return_value={"passed": True, "shifted_values_by_d0": {"6": str(trunc_wl)}}),
    ):
        s5_trunc = orch.run_stage5_tarasov_and_amflow2(
            b_mem,
            {"families": {"F_c": {"active_masters": [[1, 1], [2, 1]]}}},
            tmp_path / "ws/s5_trunc",
            n_threads=1,
        )
    assert s5_trunc["passed"] is False
    assert "cutoff_errors" in s5_trunc["tarasov_shifts"]["F_c"]

    # 2. [SEAM-P0-7]: Partial pool hit solves ONLY missed master, missing hydration row raises, Stage 6 checks upstream passed
    fam_1d = CanonicalFamilySpec.from_dict({**fam.to_dict(), "dimension_channels_active": [4]})
    ctx_c = tlp.precompile_family_context(fam_1d)
    cl_0 = tlp.classify_integral_in_family(ctx_c, (1, 1), d0=4, enable_crossing=False)
    pool_part = {
        "by_canonical_mi": {
            f"{tlp.compute_mi_point_signature(ctx_c, cl_0)}::D4::{cl_0['canon_exact_id']}": {
                "values_wl_path": str(ok_wl),
                "values_wl_sha256": tlp.sha256_file(ok_wl),
                "numeric_identity": "source-id",
                "max_laurent_pow": 8,
                "precision_goal": 100,
                "source_family_id": "F_src",
                "source_master_indices": [1, 1],
                "source_master_index_0based": 0,
            }
        }
    }
    rem_masters_seen: list[list[tuple[int, ...]]] = []

    class BadHydRunner:
        def __init__(self, root: Path) -> None:
            pass

        def submit(self, job_id: str, *, env: dict[str, str], **kw: object) -> None:
            req = read_json(Path(env["HEP_HYDRATE_REQ"]))
            for f in req["families"]:
                Path(f["output_wl_path"]).write_text("<||>", encoding="utf-8")
            Path(env["HEP_HYDRATE_REP"]).write_text(json.dumps({"passed": True, "families": {}}), encoding="utf-8")

        def wait(self, job_id: str, **kw: object) -> dict[str, object]:
            return {"job_id": job_id, "state": "SUCCEEDED"}

    with (
        patch.object(tlp, "schedule_deduplicated_bundle", return_value={"executions": []}),
        patch.object(tlp, "_load_mi_pool_index", return_value=pool_part),
        patch.object(
            tlp,
            "evaluate_family_amflow2",
            side_effect=lambda root, f, cfg, **kw: (
                rem_masters_seen.append(list(kw["ordered_masters"])),  # type: ignore[arg-type]
                {"passed": True, "values_wl_path": str(ok_wl)},
            )[1],
        ),
        patch.object(tlp, "JobRunner", BadHydRunner),
    ):
        with pytest.raises(RuntimeError, match="missing verified family record"):
            orch.run_stage5_tarasov_and_amflow2(
                CanonicalFamilyBundle(families=(fam_1d,)),
                {"families": {"F_c": {"active_masters": [[1, 1], [2, 1]]}}},
                tmp_path / "ws/s5_part",
                n_threads=1,
            )
    assert rem_masters_seen == [[(2, 1)]]

    with pytest.raises(RuntimeError, match="upstream stage4_kira"):
        orch.run_stage6_assemble_and_verify(
            sp_bb,
            {},
            {"passed": True},
            tmp_path / "ws/s3",
            {"passed": False, "families": {}},
            {"passed": True},
            tmp_path / "ws/s6_fail",
            run_id="r_f",
        )

    # 3. [SEAM-P0-8] & [SEAM-P0-9]: Point-2 transport pre-check, Pak dedup, stripped 'u', contour_sign=-1 on t<0, endpoint nid check
    fam_t1 = CanonicalFamilySpec(
        family_id="F_tr1",
        loop_momenta=("q1", "q2"),
        external_momenta=("p1", "p2", "p3"),
        momentum_conservation={"p4": "p1 + p2 - p3"},
        scalar_product_rules=spr_bb,
        propagators=({"momentum": "q1", "mass": "mb"}, {"momentum": "q2", "mass": "mb"}),
        mass_values={"mb": "209/50"},
        kinematic_point={"s": "10000", "t": "-2500", "u": "-7500"},
        dimension_channels_active=(4,),
        masters_by_d0={4: ((1, 1),)},
    )
    fam_t2 = CanonicalFamilySpec.from_dict({**fam_t1.to_dict(), "family_id": "F_tr2", "kira_topology": ""})

    probe_calls: list[int] = []
    with patch.object(tlp, "probe_family_k_shift", side_effect=lambda *a, **kw: probe_calls.append(1)):
        with pytest.raises(FileNotFoundError):
            orch.run_stage5_tarasov_and_amflow2(
                CanonicalFamilyBundle(families=(fam_t1,)),
                {"families": {"F_tr1": {"active_masters": [[1, 1]]}}},
                tmp_path / "ws/tr_miss",
                transport_from=tmp_path / "ws/NO_SUCH_FILE.json",
            )
    assert probe_calls == []

    bad_tr_p = tmp_path / "ws/bad_tr.json"
    atomic_json(bad_tr_p, {"passed": False, "kinematic_point": {"s": "6561", "t": "-956"}})
    with pytest.raises(ValueError, match="unverified/failed base summary"):
        orch.run_stage5_tarasov_and_amflow2(
            CanonicalFamilyBundle(families=(fam_t1,)),
            {"families": {"F_tr1": {"active_masters": [[1, 1]]}}},
            tmp_path / "ws/tr_bad",
            transport_from=bad_tr_p,
        )

    good_tr_p = tmp_path / "ws/good_tr.json"
    atomic_json(good_tr_p, {"passed": True, "kinematic_point": {"s": "6561", "t": "-956", "u": "-5605"}})
    tr_dispatched: list[tuple[str, list[dict[str, object]]]] = []

    def spy_tr_bad_nid(root: Path, f: CanonicalFamilySpec, cfg: object, **kw: object) -> dict[str, object]:
        legs = [lg.to_dict() for lg in kw["transport_legs"]]  # type: ignore[union-attr]
        tr_dispatched.append((f.family_id, legs))
        return {"passed": True, "values_wl_path": str(ok_wl), "numeric_identity": "poisoned_base_nid_6561"}

    with (
        patch.object(tlp, "_load_mi_pool_index", return_value={"by_canonical_mi": {}}),
        patch.object(tlp, "evaluate_family_amflow2", side_effect=spy_tr_bad_nid),
    ):
        s5_bad_nid = orch.run_stage5_tarasov_and_amflow2(
            CanonicalFamilyBundle(families=(fam_t1, fam_t2)),
            {"families": {"F_tr1": {"active_masters": [[1, 1]]}, "F_tr2": {"active_masters": [[1, 1]]}}},
            tmp_path / "ws/tr_nid",
            transport_from=good_tr_p,
            i0_prescription="+i0",
            n_threads=1,
        )
    # Deduplicated: only 1 host family dispatched, 'u' stripped from fixed, and decreasing t leg has contour_sign == -1!
    assert len(tr_dispatched) == 1
    assert tr_dispatched[0][1] == [
        {"var": "s", "start": "6561", "end": "10000", "fixed": {"t": "-956"}, "contour_sign": 1},
        {"var": "t", "start": "-956", "end": "-2500", "fixed": {"s": "10000"}, "contour_sign": -1},
    ]
    assert s5_bad_nid["passed"] is False
    assert s5_bad_nid["mi_values_by_family_d0"] == {}


def test_seam_p0_10_to_p0_16_and_p1_3_p1_5_vouchers_mu_ordering_l3_nc3_gate5_and_audits(tmp_path: Path) -> None:
    """Verify [SEAM-P0-10..16] & [SEAM-P1-3,5]: card-basis D4/D6/D8 vouchers, exact mu2 scaling, Ordering I delta
    pipeline & zh invariance, L3 xi2 & ref_scale, NC-3A/B/C on bbbar & zh, Gate 5 locks, Stage-5 abort summary,
    expanded L1 static audit, and holdout untracked/scripts guard."""
    from types import SimpleNamespace
    from unittest.mock import patch

    import hep_agent.two_loop_pipeline as tlp
    from hep_agent.amflow2_scheduler import verify_numeric_identity_voucher
    from hep_agent.integral_dedup import CanonicalFamilyBundle, CanonicalFamilySpec
    from hep_agent.paths import read_json
    from hep_agent.resource_guard import discover_available_cpu_ids

    orch = tlp.TwoLoopPipelineOrchestrator(tmp_path / "ws")
    assert orch.resource_guard.min_mem_available_gib >= 130.0
    orch.check_resources_or_raise = lambda label: {"ok": True}  # type: ignore[method-assign]

    # 1. [SEAM-P0-10]: Projected D0=4,6,8 vouchers use card-basis NumericIdentity & fail closed on sh_res["passed"]=False
    card_m = ((1, 1, 0), (1, 0, 1), (0, 1, 1))
    rot_m = [(1, 1, 0), (1, 0, 1)]
    fam_p10 = CanonicalFamilySpec(
        family_id="F1_139",
        loop_momenta=("q1", "q2"),
        external_momenta=("p1", "p2", "p3"),
        momentum_conservation={"p4": "p1 + p2 - p3"},
        scalar_product_rules={
            "p1^2": "0",
            "p2^2": "0",
            "p3^2": "mb^2",
            "p4^2": "mb^2",
            "(p1+p2)^2": "s",
            "(p1-p3)^2": "t",
        },
        propagators=({"momentum": "q1", "mass": "mb"}, {"momentum": "q2", "mass": "mb"}, {"momentum": "q1+q2-p1-p2", "mass": "0"}),
        mass_values={"mb": "209/50"},
        kinematic_point={"s": "6561", "t": "-956"},
        dimension_channels_active=(4, 6, 8),
        masters_by_d0={4: card_m},
    )
    base_wl = tmp_path / "ws/p10/base.wl"
    sh4 = tmp_path / "ws/p10/apply/shifted_values_d4.wl"
    sh6 = tmp_path / "ws/p10/apply/shifted_values_d6.wl"
    sh8 = tmp_path / "ws/p10/apply/shifted_values_d8.wl"
    for dim, p, basis in ((4, base_wl, rot_m), (4, sh4, card_m), (6, sh6, card_m), (8, sh8, card_m)):
        p.parent.mkdir(parents=True, exist_ok=True)
        nid = tlp.compute_family_numeric_identity(fam_p10, d0=dim, ordered_masters=basis)
        rules = ", ".join(f'CanonInt["{fam_p10.family_id}",{{{",".join(map(str, m))}}}]->1' for m in basis)
        p.write_text(f'<|"d0"->{dim},"numeric_identity"->"{nid}","canonical_rules"->{{{rules}}}|>\n', encoding="utf-8")

    with (
        patch.object(tlp, "probe_family_k_shift", return_value=SimpleNamespace(max_k_shift=1, independent_masters=rot_m, kira_rules_path="", to_dict=lambda: {})),
        patch.object(tlp, "schedule_deduplicated_bundle", return_value={"executions": []}),
        patch.object(tlp, "_load_mi_pool_index", return_value={"by_canonical_mi": {}}),
        patch.object(tlp, "evaluate_family_amflow2", return_value={"passed": True, "values_wl_path": str(base_wl)}),
        patch.object(tlp, "apply_tarasov_dimension_shift", return_value={"passed": False, "shifted_values_by_d0": {"4": str(sh4), "6": str(sh6), "8": str(sh8)}}),
    ):
        s5_fail_sh = orch.run_stage5_tarasov_and_amflow2(
            CanonicalFamilyBundle(families=(fam_p10,)),
            {"families": {"F1_139": {"active_masters": [list(m) for m in card_m]}}},
            tmp_path / "ws/s5_p10_fail",
            n_threads=1,
        )
    assert s5_fail_sh["passed"] is False
    assert not (sh4.parent / "completion.json").exists()
    assert "F1_139" not in s5_fail_sh["mi_values_by_family_d0"]

    with (
        patch.object(tlp, "probe_family_k_shift", return_value=SimpleNamespace(max_k_shift=1, independent_masters=rot_m, kira_rules_path="", to_dict=lambda: {})),
        patch.object(tlp, "schedule_deduplicated_bundle", return_value={"executions": []}),
        patch.object(tlp, "_load_mi_pool_index", return_value={"by_canonical_mi": {}}),
        patch.object(tlp, "evaluate_family_amflow2", return_value={"passed": True, "values_wl_path": str(base_wl)}),
        patch.object(tlp, "apply_tarasov_dimension_shift", return_value={"passed": True, "apply_job_id": "j_ok", "shifted_values_by_d0": {"4": str(sh4), "6": str(sh6), "8": str(sh8)}}),
    ):
        s5_ok_sh = orch.run_stage5_tarasov_and_amflow2(
            CanonicalFamilyBundle(families=(fam_p10,)),
            {"families": {"F1_139": {"active_masters": [list(m) for m in card_m]}}},
            tmp_path / "ws/s5_p10_ok",
            n_threads=1,
        )
    assert s5_ok_sh["passed"] is True
    for d_int, p_sh in ((4, sh4), (6, sh6), (8, sh8)):
        true_nid = tlp.compute_family_numeric_identity(fam_p10, d0=d_int, ordered_masters=list(card_m))
        assert s5_ok_sh["numeric_identity_by_family_d0"]["F1_139"][str(d_int)] == true_nid
        v_d = read_json(p_sh.parent / f"completion_d{d_int}.json")
        chk = verify_numeric_identity_voucher(
            v_d,
            expected_numeric_identity=true_nid,
            expected_d0=d_int,
            expected_ordered_masters=[list(m) for m in card_m],
            min_precision_goal=70,
            min_max_laurent_pow=4,
            expected_values_wl_path=p_sh,
            require_values_sha256=True,
        )
        assert chk["verified"] is True

    # 2. [SEAM-P0-11,14,15,16]: Stage 6 mu2 scaling, gauge xi2, zh Ordering I/II & NC-3B, giant eps^0 unmasked, Gate 5 locks
    spec_zh = load_process_spec(SPECS_DIR / "ee_zh_2loop_spec.json")
    man_zh = _synthetic_manifest_for(spec_zh)
    b_z, ms_z, me_z, m2_z, m2_z_mu2, _ = _synthesize_consistent_2l_amplitudes(man_zh, spec_zh)

    # Color-singlet zh Ordering I vs II with row3 == 0 AND ew_1l_ren_xi2 gauge evaluation passes cleanly!
    l3_zh = tlp.evaluate_two_loop_ir_and_consistency(
        man_zh,
        spec_zh,
        born_series=b_z,
        qcd_1l_ren=ms_z,
        ew_1l_ren=me_z,
        ew_1l_ren_xi2=me_z,
        mixed_2l_ren_xi1=m2_z,
        mixed_2l_ren_mu2=m2_z_mu2,
        mu2_GeV="91.1535",
        ordering_check={
            "recomputed_mi_count": 0,
            "row1_ordering_i_eps0": "12.5",
            "row1_ordering_ii_eps0": "12.0",
            "row2_ordering_i_eps0": "-0.5",
            "row2_ordering_ii_eps0": "0.0",
            "row3_ordering_i_eps0": "0",
            "row3_ordering_ii_eps0": "0",
        },
        dps=100,
    )
    assert l3_zh["passed"] is True
    assert l3_zh["gauge_invariance_xi1_xi2"]["evaluated"] is False
    assert l3_zh["gauge_invariance_xi1_xi2"]["passed"] is False
    assert l3_zh["gauge_invariance_xi1_xi2"]["one_loop_ew_check"]["passed"] is True
    assert l3_zh["ordering_i_vs_ii_box_cancellation"]["passed"] is True

    # Giant eps^0 (1e35) NEVER masks an O(1) pole residual!
    l3_masked = tlp.evaluate_two_loop_ir_and_consistency(
        man_zh,
        spec_zh,
        born_series={0: "1"},
        qcd_1l_ren={-2: "0", -1: "0", 0: "0"},
        ew_1l_ren={-2: "0", -1: "0", 0: "0"},
        mixed_2l_ren_xi1={-4: "0", -3: "0", -2: "0", -1: "1.0", 0: "1e35"},
        dps=100,
    )
    assert l3_masked["four_order_pole_check"]["passed"] is False
    assert l3_masked["passed"] is False

    # NC-3B on both bbbar (requested wrong_mass > sqrt(s)/2) AND color-singlet zh triggers genuine pole red light!
    spec_bb = load_process_spec(SPECS_DIR / "ee_bbbar_2loop_spec.json")
    man_bb = _synthetic_manifest_for(spec_bb)
    b_b, ms_b, me_b, m2_b, _, _ = _synthesize_consistent_2l_amplitudes(man_bb, spec_bb)
    nc_bb = tlp.run_two_loop_negative_controls(
        man_bb,
        spec_bb,
        born_series=b_b,
        qcd_1l_ren=ms_b,
        ew_1l_ren=me_b,
        mixed_2l_ren_xi1=m2_b,
        ct2_contribution={-1: "1", 0: "0"},
        reducible_1pr_or_box_group_contribution={-1: "1", 0: "0"},
        wrong_heavy_mass_GeV="17269/100",
        dps=80,
    )
    assert nc_bb["passed"] is True
    assert nc_bb["controls"]["NC-3B_wrong_mass_in_ir_operator"]["domain_exception"] is None
    assert float(nc_bb["controls"]["NC-3B_wrong_mass_in_ir_operator"]["max_abs_pole_residual"]) > 1e-10

    nc_zh = tlp.run_two_loop_negative_controls(
        man_zh,
        spec_zh,
        born_series=b_z,
        qcd_1l_ren=ms_z,
        ew_1l_ren=me_z,
        mixed_2l_ren_xi1=m2_z,
        ct2_contribution={-1: "1", 0: "0"},
        reducible_1pr_or_box_group_contribution={-1: "1", 0: "0"},
        wrong_heavy_mass_GeV="100",
        dps=80,
    )
    assert nc_zh["passed"] is True
    assert nc_zh["controls"]["NC-3B_wrong_mass_in_ir_operator"]["triggered_red_light"] is True
    assert float(nc_zh["controls"]["NC-3B_wrong_mass_in_ir_operator"]["max_abs_pole_residual"]) > 1e-10

    # Gate 5 strictly rejects passed=False + closure_verification.passed=True AND cross-artifact spec_id mismatch!
    fk1, fk2, fk3 = tmp_path / "fk1.json", tmp_path / "fk2.json", tmp_path / "fk3.json"
    for p in (fk1, fk2, fk3):
        atomic_json(p, {"passed": False, "closure_verification": {"passed": True}})
    with pytest.raises(BlindGateLockedError):
        tlp.run_gate5_blind_benchmark(
            l1_audit_path=fk1,
            l2_closure_path=fk2,
            l3_consistency_path=fk3,
            computed_entries={"x": "1"},
            published_reference_entries={"x": "1"},
            reference_citation="ref",
        )
    atomic_json(fk1, {"schema_version": tlp.SCHEMA_WS3_STATIC_AUDIT, "passed": True, "spec_id": "spec_A", "spec_sha256": spec_zh.spec_sha256()})
    atomic_json(
        fk2,
        {"schema_version": "hep_agent.canonical_diagrams_manifest.v1", "closure_verification": {"passed": True}, "spec_id": "spec_B", "spec_sha256": spec_zh.spec_sha256()},
    )
    atomic_json(fk3, {"schema_version": tlp.SCHEMA_WS3_SELF_CONSISTENCY, "passed": True,
                      "l3_self_consistency_passed": True, "stage6_overall_passed": True,
                      "spec_id": "spec_A", "spec_sha256": spec_zh.spec_sha256(),
                      "l1_sha256": tlp.sha256_file(fk1), "l2_sha256": tlp.sha256_file(fk2)})
    with pytest.raises(BlindGateLockedError, match="mismatched spec_id"):
        tlp.run_gate5_blind_benchmark(
            l1_audit_path=fk1,
            l2_closure_path=fk2,
            l3_consistency_path=fk3,
            computed_entries={"x": "1"},
            published_reference_entries={"x": "1"},
            reference_citation="ref",
        )

    # Stage 6 distinct & equal mu_R (no '+ 0.0j)' crash!), retry 0002 L1 selection, and failed asm_drop failing NC-3C!
    stale_l1 = tmp_path / "ws/runs/r_s6/stage_1_discover_and_born/ws3_l1_static_audit.json"
    retry_l1 = tmp_path / "ws/runs/r_s6/attempts/stage_1_discover_and_born/0002/ws3_l1_static_audit.json"
    stale_l1.parent.mkdir(parents=True, exist_ok=True)
    retry_l1.parent.mkdir(parents=True, exist_ok=True)
    atomic_json(stale_l1, {"schema_version": tlp.SCHEMA_WS3_STATIC_AUDIT, "passed": False})
    atomic_json(stale_l1.parent / "report.json", {"schema_version": 1, "passed": False})
    atomic_json(retry_l1, {"schema_version": tlp.SCHEMA_WS3_STATIC_AUDIT, "passed": True,
                           "spec_id": spec_zh.spec_id, "spec_sha256": spec_zh.spec_sha256()})
    atomic_json(retry_l1.parent / "report.json", {"schema_version": 1, "passed": True})

    seen_gates: dict[str, object] = {}

    def fake_asm_s6(*a: object, **kw: object) -> dict[str, object]:
        jid = str(kw["job_id"])
        if "nc3c-drop" in jid:
            return {"passed": False, "job_id": jid, "assembled_laurent_series": []}
        return {"passed": True, "job_id": jid, "assembled_laurent_series": [{"eps_order": p, "re": "0", "im": "0"} for p in range(-4, 1)]}

    with (
        patch.object(tlp, "run_wolfram_series_assembly", side_effect=fake_asm_s6),
        patch.object(tlp, "build_two_loop_calculation_dossier", side_effect=lambda *a, **kw: (seen_gates.update(kw["consistency_gates"]), {})[1]),  # type: ignore[arg-type]
        patch.object(tlp, "render_two_loop_calculation_report_markdown", return_value={}),
    ):
        s6_res = orch.run_stage6_assemble_and_verify(
            spec_zh,
            man_zh,
            {
                "born_laurent": {0: {"re": "1", "im": "0"}},
                "qcd_1l_ren_laurent": {p: {"re": "0", "im": "0"} for p in range(-2, 3)},
                "ew_1l_ren_xi1_laurent": {p: {"re": "0", "im": "0"} for p in range(-2, 3)},
                "ew_1l_ren_xi2_laurent": {p: {"re": "0", "im": "0"} for p in range(-2, 3)},
                "ct2_total_all_xi1_laurent": {-1: {"re": "0", "im": "0"}, 0: {"re": "5", "im": "0"}},
            },
            tmp_path / "ws/empty_s3",
            {"families": {}},
            {"mi_values_by_family_d0": {}, "numeric_identity_by_family_d4": {}},
            tmp_path / "ws/s6_out",
            run_id="r_s6",
            mu2_GeV=spec_zh.physics_scheme.renormalization_scale_GeV,
            run_negative_controls=True,
        )
    assert seen_gates["l1_anti_hardcoding_passed"] is True
    assert s6_res["negative_controls"]["passed"] is False
    assert s6_res["passed"] is False

    # 3. [SEAM-P1-3] & [SEAM-P1-5]: CPU discovery default, Stage-5 abort summary, expanded L1 audit, holdout scripts/untracked
    plan_cpus = tlp.compile_two_loop_workflow_plan(tmp_path / "ws/wf_cpus", spec_bb, "r_cpus", cpu_ids=[])
    assert plan_cpus["plan"][0]["cpu_ids"] == discover_available_cpu_ids()

    with patch.object(tlp, "probe_family_k_shift", side_effect=RuntimeError("simulated mid-stage5 abort")):
        with pytest.raises(RuntimeError, match="simulated mid-stage5 abort"):
            orch.run_stage5_tarasov_and_amflow2(
                CanonicalFamilyBundle(families=(fam_p10,)),
                {"families": {"F1_139": {"active_masters": [list(m) for m in card_m]}}},
                tmp_path / "ws/s5_abort_sum",
                n_threads=1,
            )
    abort_sum = read_json(tmp_path / "ws/s5_abort_sum/amflow2_tarasov_summary.json")
    assert abort_sum["passed"] is False and abort_sum["stage_status"] == "aborted"

    forb_slug = "bb" + "bar"
    assert len(tlp._scan_python_ast_for_process_branches(f'TABLE = {{"{forb_slug}": 1}}\n')) == 1
    assert tlp._scan_python_ast_for_process_branches(f'if ok:\n    log.info("done {forb_slug}")\n') == []

    fake_repo = tmp_path / "fake_repo"
    (fake_repo / "src/hep_agent").mkdir(parents=True)
    (fake_repo / "scripts").mkdir(parents=True)
    (fake_repo / "fixtures/two_loop_engine").mkdir(parents=True)
    (fake_repo / "src/hep_agent/ir_operator_2loop.py").write_text("X = 1\n", encoding="utf-8")
    (fake_repo / "src/hep_agent/two_loop_pipeline.py").write_text("Y = 2\n", encoding="utf-8")
    (fake_repo / "scripts/two_loop_stage.py").write_text("Z = 3\n", encoding="utf-8")
    (fake_repo / "src/hep_agent/amflow2_scheduler.py").write_text(f'if p == "{forb_slug}":\n    refine_basis = True\n', encoding="utf-8")
    (fake_repo / "fixtures/two_loop_engine/hydrate_family_d4_values.wls").write_text(
        f'If[p === "{forb_slug}", SetOptions[AMFlow, RefineBasis -> True]];\n',
        encoding="utf-8",
    )
    with patch.object(tlp, "run_ws1_static_audit", return_value={"passed": True}):
        bad_l1 = tlp.run_ws3_static_audit(fake_repo)
    assert bad_l1["passed"] is False
    assert len(bad_l1["hits"]["process_branch_hits"]) >= 2
    assert len(bad_l1["hits"]["refine_basis_true_hits"]) >= 2

    git_repo = tmp_path / "git_holdout"
    (git_repo / "src").mkdir(parents=True)
    (git_repo / "fixtures").mkdir(parents=True)
    (git_repo / "scripts").mkdir(parents=True)
    (git_repo / "src/a.py").write_text("A = 1\n", encoding="utf-8")
    (git_repo / "fixtures/b.wl").write_text("B = 2;\n", encoding="utf-8")
    (git_repo / "scripts/two_loop_stage.py").write_text("S = 3\n", encoding="utf-8")
    subprocess.run(["git", "init"], cwd=git_repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "ci@test.local"], cwd=git_repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "CI"], cwd=git_repo, check=True, capture_output=True)
    subprocess.run(["git", "add", "."], cwd=git_repo, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=git_repo, check=True, capture_output=True)
    assert assert_holdout_zero_code_diff(git_repo)["zero_code_diff_verified"] is True

    (git_repo / "src/untracked.py").write_text("U = 1\n", encoding="utf-8")
    with pytest.raises(HoldoutCodeModifiedError):
        assert_holdout_zero_code_diff(git_repo)
    (git_repo / "src/untracked.py").unlink()
    (git_repo / "scripts/two_loop_stage.py").write_text("S = 999\n", encoding="utf-8")
    with pytest.raises(HoldoutCodeModifiedError):
        assert_holdout_zero_code_diff(git_repo)


def test_seam_p0_12_and_p0_13_ordering_delta_pipeline_fixes(tmp_path: Path) -> None:
    """Verify [SEAM-P0-12] & [SEAM-P0-13] in Stage 6 Ordering I delta pipeline:
    newly active dim6 inclusion, skipped_empty family registration, ordered master comparison (!= on reversed order),
    probe_family_k_shift BEFORE pool depth check (rejecting under-deep pool hits), rotated independent_masters
    forwarded to apply_tarasov_dimension_shift, and completion.json/completion_d{4,6}.json vouchers."""
    from types import SimpleNamespace
    from unittest.mock import patch

    import hep_agent.two_loop_pipeline as tlp
    from hep_agent.paths import read_json

    from hep_agent.integral_dedup import CanonicalFamilyBundle

    spec_bb = load_process_spec(SPECS_DIR / "ee_bbbar_2loop_spec.json")
    man_bb = _synthetic_manifest_for(spec_bb)
    orch = tlp.TwoLoopPipelineOrchestrator(tmp_path / "ws")
    orch.check_resources_or_raise = lambda label: {"ok": True}  # type: ignore[method-assign]

    spr_bb = {
        "p1^2": "0",
        "p2^2": "0",
        "p3^2": "mb^2",
        "p4^2": "mb^2",
        "(p1+p2)^2": "s",
        "(p1-p3)^2": "t",
    }

    # Primary stage3 has only dim4; alternate Ordering I stage3 has dim4 AND newly active dim6 + an empty family F_alt_empty!
    s3_p = tmp_path / "ws/s3_prim"
    (s3_p / "canonical_scalar_interferences/dim4").mkdir(parents=True)
    (s3_p / "canonical_scalar_interferences/dim4/p4.m").write_text("0\n", encoding="utf-8")
    r_p = s3_p / "fp.wl"
    r_p.write_text("{}\n", encoding="utf-8")
    wl_p4 = s3_p / "fp_d4.wl"
    wl_p4.write_text("<||>\n", encoding="utf-8")

    s3_alt = tmp_path / "ws/s3_alt"
    (s3_alt / "canonical_scalar_interferences/dim4").mkdir(parents=True)
    (s3_alt / "canonical_scalar_interferences/dim6").mkdir(parents=True)
    (s3_alt / "canonical_scalar_interferences/dim4/a4.m").write_text("0\n", encoding="utf-8")
    (s3_alt / "canonical_scalar_interferences/dim6/a6.m").write_text("0\n", encoding="utf-8")
    ir_alt = s3_alt / "ws1_2l_ir"
    ir_alt.mkdir(parents=True)
    atomic_json(
        ir_alt / "canonical_families.json",
        {
            "families": [
                {
                    "family_id": "F_shared",
                    "loop_momenta": ["q1", "q2"],
                    "external_momenta": ["p1", "p2", "p3"],
                    "momentum_conservation": {"p4": "p1 + p2 - p3"},
                    "scalar_product_rules": spr_bb,
                    "propagators": [{"momentum": "q1", "mass": "mb"}, {"momentum": "q2", "mass": "mb"}],
                    "kinematic_point": {"s": "6561", "t": "-956"},
                    "dimension_channels_active": [4, 6],
                },
                {
                    "family_id": "F_alt_empty",
                    "loop_momenta": ["q1", "q2"],
                    "external_momenta": ["p1", "p2", "p3"],
                    "momentum_conservation": {"p4": "p1 + p2 - p3"},
                    "scalar_product_rules": spr_bb,
                    "propagators": [{"momentum": "q1", "mass": "mb"}, {"momentum": "q2", "mass": "mb"}],
                    "kinematic_point": {"s": "6561", "t": "-956"},
                    "dimension_channels_active": [4],
                },
            ]
        },
    )
    atomic_json(
        ir_alt / "canonical_targets.json",
        {
            "families": {
                "F_shared": {
                    "4": {"targets": [[2, 2]], "required_eps_min": -4},
                    "6": {"targets": [[2, 2]], "required_eps_min": -4},
                }
            }
        },
    )
    alt_fam_bundle_raw = CanonicalFamilyBundle.from_files(ir_alt / "canonical_families.json", ir_alt / "canonical_targets.json")
    fake_alt_compiled = SimpleNamespace(
        scalar_interferences=SimpleNamespace(interferences_dir=s3_alt / "canonical_scalar_interferences"),
        families_and_targets=SimpleNamespace(bundle=alt_fam_bundle_raw),
    )

    stage2_min = {
        "born_laurent": {0: {"re": "1", "im": "0"}},
        "qcd_1l_ren_laurent": {p: {"re": "0", "im": "0"} for p in range(-2, 3)},
        "ew_1l_ren_xi1_laurent": {p: {"re": "0", "im": "0"} for p in range(-2, 3)},
        "ct2_total_all_xi1_laurent": {p: {"re": "0", "im": "0"} for p in range(-4, 1)},
        "ct2_1loop_x_ct1_xi1_laurent": {p: {"re": "0", "im": "0"} for p in range(-4, 1)},
        "ct2_single_xi1_laurent": {p: {"re": "0", "im": "0"} for p in range(-4, 1)},
        "ct2_double_ct1_xi1_laurent": {p: {"re": "0", "im": "0"} for p in range(-4, 1)},
        "external_lsz_2l_mix_xi1_laurent": {p: {"re": "0", "im": "0"} for p in range(-4, 1)},
    }
    stage4_prim = {
        "passed": True,
        "families": {
            "F_shared": {
                "kira_topology": "F_shared",
                "kira_rules_path": str(r_p),
                "active_masters": [[1, 1], [2, 1]],
            }
        },
    }
    stage5_prim = {
        "passed": True,
        "mi_values_by_family_d0": {"F_shared": {"4": str(wl_p4)}},
        "numeric_identity_by_family_d0": {"F_shared": {"4": "nid_prim_d4"}},
    }

    # Delta Kira returns REVERSED master order [[2, 1], [1, 1]] for F_shared + skipped_empty for F_alt_empty!
    r_alt = tmp_path / "ws/r_alt.wl"
    r_alt.write_text("{}\n", encoding="utf-8")
    delta_kira_mock = {
        "passed": True,
        "families": {
            "F_shared": {
                "kira_topology": "F_shared",
                "kira_rules_path": str(r_alt),
                "active_masters": [[2, 1], [1, 1]],
            },
            "F_alt_empty": {
                "kira_topology": "F_alt_empty",
                "skipped_empty": True,
                "active_masters": [],
            },
        },
    }

    # 1) probe_family_k_shift reports k_shift=2 AND rotated master basis [[1, 1]]:
    #    req_pow_a becomes 4 + 2 = 6 -> under-deep pool hit (max_laurent_pow=4) MUST raise SpinorOrderingMismatchError!
    pool_src_wl = tmp_path / "ws/pool_src.wl"
    pool_src_wl.write_text("<||>\n", encoding="utf-8")

    def fake_pool_shallow(*a: object, **kw: object) -> dict[str, object] | None:
        if int(kw["min_max_laurent_pow"]) > 4:  # type: ignore[arg-type]
            return None
        return {
            "values_wl_path": str(pool_src_wl),
            "source_master_indices": [1, 1],
            "source_master_index_0based": 0,
            "values_wl_sha256": "deadbeef",
        }

    with (
        patch.object(tlp, "UniversalProcessCompiler", return_value=SimpleNamespace(compile=lambda *a, **kw: fake_alt_compiled)),
        patch.object(orch, "run_stage4_sharded_kira_reduction", return_value=delta_kira_mock),
        patch.object(
            tlp,
            "probe_family_k_shift",
            return_value=SimpleNamespace(max_k_shift=2, independent_masters=[(1, 1)], kira_rules_path="", to_dict=lambda: {}),
        ),
        patch.object(tlp, "_lookup_mi_pool_hit", side_effect=fake_pool_shallow),
        patch.object(
            tlp,
            "run_wolfram_series_assembly",
            return_value={"passed": True, "job_id": "j", "assembled_laurent_series": [{"eps_order": p, "re": "0", "im": "0"} for p in range(-4, 1)]},
        ),
    ):
        with pytest.raises(SpinorOrderingMismatchError, match="max_laurent_pow>=6"):
            orch.run_stage6_assemble_and_verify(
                spec_bb,
                man_bb,
                stage2_min,
                s3_p,
                stage4_prim,
                stage5_prim,
                tmp_path / "ws/s6_alt_shallow",
                run_id="r_alt1",
                run_ordering_check=True,
            )

    # 2) Deep pool hit succeeds, hydrates rotated master [(1, 1)], writes completion.json, passes solve_afam to shift,
    #    assembles Ordering I across alt_active_d0s == [4, 6], and registers F_alt_empty!
    class GoodAltHydRunner:
        def __init__(self, root: Path) -> None:
            self.root = root

        def submit(self, jid: str, *, argv: list[str], cwd: Path, env: dict[str, str], **kw: object) -> None:
            req = read_json(Path(env["HEP_HYDRATE_REQ"]))
            fams_rep = {}
            for sp in req["families"]:
                Path(sp["output_wl_path"]).write_text("<||>\n", encoding="utf-8")
                fams_rep[sp["family_id"]] = {
                    "passed": True,
                    "precision_goal": sp["required_precision_goal"],
                    "max_laurent_pow": sp["required_max_laurent_pow"],
                }
            atomic_json(Path(env["HEP_HYDRATE_REP"]), {"passed": True, "families": fams_rep})

        def wait(self, jid: str, **kw: object) -> dict[str, object]:
            return {"state": "SUCCEEDED"}

    shift_seen: list[list[tuple[int, ...]]] = []
    alt_asm_seen: dict[str, object] = {}

    def spy_alt_shift(root: Path, fam_solve: object, **kw: object) -> dict[str, object]:
        out_dir = Path(str(kw["base_values_wl_path"])).parent / "shifted"
        out_dir.mkdir(parents=True, exist_ok=True)
        sh4 = out_dir / "sh4.wl"
        sh6 = out_dir / "sh6.wl"
        sh4.write_text("<||>\n", encoding="utf-8")
        sh6.write_text("<||>\n", encoding="utf-8")
        shift_seen.append(list(fam_solve.masters_by_d0[4]))  # type: ignore[attr-defined]
        return {"passed": True, "apply_job_id": "j_alt_sh", "shifted_values_by_d0": {"4": str(sh4), "6": str(sh6)}}

    def spy_s6_asm(*a: object, **kw: object) -> dict[str, object]:
        jid = str(kw["job_id"])
        if "ordering_i" in jid:
            alt_asm_seen["active_d0s"] = list(kw["active_d0s"])  # type: ignore[arg-type]
            alt_asm_seen["family_ids"] = [f.family_id for f in kw["families"]]  # type: ignore[union-attr]
            alt_asm_seen["f_shared"] = next(f for f in kw["families"] if f.family_id == "F_shared")  # type: ignore[union-attr]
        return {"passed": True, "job_id": jid, "assembled_laurent_series": [{"eps_order": p, "re": "0", "im": "0"} for p in range(-4, 1)]}

    with (
        patch.object(tlp, "UniversalProcessCompiler", return_value=SimpleNamespace(compile=lambda *a, **kw: fake_alt_compiled)),
        patch.object(orch, "run_stage4_sharded_kira_reduction", return_value=delta_kira_mock),
        patch.object(
            tlp,
            "probe_family_k_shift",
            return_value=SimpleNamespace(max_k_shift=2, independent_masters=[(1, 1)], kira_rules_path="", to_dict=lambda: {}),
        ),
        patch.object(
            tlp,
            "_lookup_mi_pool_hit",
            return_value={
                "values_wl_path": str(pool_src_wl),
                "source_master_indices": [1, 1],
                "source_master_index_0based": 0,
                "values_wl_sha256": "deadbeef",
            },
        ),
        patch.object(tlp, "JobRunner", GoodAltHydRunner),
        patch.object(tlp, "apply_tarasov_dimension_shift", side_effect=spy_alt_shift),
        patch.object(tlp, "run_wolfram_series_assembly", side_effect=spy_s6_asm),
        patch.object(tlp, "build_two_loop_calculation_dossier", return_value={}),
        patch.object(tlp, "render_two_loop_calculation_report_markdown", return_value={}),
    ):
        orch.run_stage6_assemble_and_verify(
            spec_bb,
            man_bb,
            stage2_min,
            s3_p,
            stage4_prim,
            stage5_prim,
            tmp_path / "ws/s6_alt_ok",
            run_id="r_alt2",
            run_ordering_check=True,
        )

    assert shift_seen == [[(1, 1)]]
    assert alt_asm_seen["active_d0s"] == [4, 6]
    assert alt_asm_seen["family_ids"] == ["F_alt_empty", "F_shared"]
    f_sh_in = alt_asm_seen["f_shared"]
    assert f_sh_in.ordered_masters_by_d0[6] == [[2, 1], [1, 1]]  # type: ignore[attr-defined]
    hyd_v_list = list((tmp_path / "ws/s6_alt_ok/alt_ordering_i_hydrated_d4").rglob("completion.json"))
    assert len(hyd_v_list) >= 1 and all(read_json(p)["passed"] is True for p in hyd_v_list)

