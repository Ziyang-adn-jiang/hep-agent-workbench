"""WS-3 Track C unit and integration tests for ``dim_shift.py`` and ``tarasov_dshift_generic.wls``.

Covers all Track C boundary-cliff fixes:
1. Dynamic ``matrix_series_depth`` sizing & elimination of hardcoded ``seriesDepth = 14`` (`[C-P0-1]`, `[NEW-C1]`).
2. Full projection pole accounting, pre-``Normal`` ``SeriesData`` cutoff gates, and ``projCardTuples`` alignment (`[C-P0-2]`, `[C-P1-3]`).
3. Post-pass cache publication, cryptographic ``cache_fingerprint``, ``_smoke-*``/unverified glob blocking,
   content-addressed ``kshift_probe`` reuse, and rotated-basis Kira reuse (`[C-P0-3]`, `[NEW-C2]`, `[C-P1-1,2]`).
4. ``SUCCEEDED`` + ``request_sha256`` gate in ``apply_tarasov_dimension_shift`` (`[P0-4c]`).
5. Chained Kira rule rejection, comment/prefix hygiene, pure-zero short-circuit, relative ``seed_schedule``,
   per-loop scaleless negative-ISP rejection, ``m2``-suffix alias fix, external complex CMS mass tracking,
   canonical ``sign=-1`` Kira ``bilinear`` staging, and ``kinematics.yaml`` leg deduplication
   (`[NEW-C3..9]`, `[C-P1-4,5]`).
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import stat
import sys
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from hep_agent.dim_shift import (
    GENERIC_TARASOV_WLS,
    _build_effective_seed_schedule,
    _extract_point_rationals_and_complex_symbols,
    apply_tarasov_dimension_shift,
    build_tarasov_raising_terms,
    compute_initial_matrix_series_depth,
    probe_family_k_shift,
    stage_kira_lowering_directory,
    verify_lowering_rules_closure,
)
from hep_agent.integral_dedup import CanonicalFamilySpec, PropagatorDef
from hep_agent.paths import Workspace
from hep_agent.resource_guard import ResourceSnapshot


def _healthy_snapshot() -> SimpleNamespace:
    return SimpleNamespace(
        mem_total_gib=512.0,
        mem_available_gib=400.0,
        swap_used_gib=0.0,
        disk_free_gib=500.0,
        can_dispatch=True,
        hit_hard_redline=False,
        reason="ok",
        to_dict=lambda: {"can_dispatch": True, "mem_available_gib": 400.0, "disk_free_gib": 500.0},
    )


def _test_cpu_ids() -> list[int]:
    if hasattr(os, "sched_getaffinity"):
        avail = sorted(os.sched_getaffinity(0))
        if avail:
            return [avail[0]]
    return [0]


def _write_executable_py(path: Path, body: str) -> Path:
    script = f"#!{sys.executable}\n" + body
    path.write_text(script, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


def _make_bubble_spec(
    *,
    s_val: str = "6561",
    mb_val: str = "209/50",
    masters: tuple[tuple[int, ...], ...] = ((1, 1),),
) -> CanonicalFamilySpec:
    return CanonicalFamilySpec(
        family_id="fam_BUB_test_mb",
        loop_momenta=("q1",),
        external_momenta=("p1",),
        propagators=(
            PropagatorDef(momentum="q1", mass="mb", sign=1),
            PropagatorDef(momentum="q1 - p1", mass="mb", sign=1),
        ),
        scalar_product_rules={"p1*p1": "s"},
        momentum_conservation={},
        dimension_channels_active=(4, 6, 8),
        kinematic_point={"s": s_val},
        kinematic_point_group="pt1",
        family_group="BUB",
        mass_values={"mb": mb_val},
        kira_topology="famUBUBUtestUmb",
        masters_by_d0={4: masters},
        targets_by_d0={4: masters},
    )


def test_dynamic_matrix_series_depth_and_target_d0_guards() -> None:
    d_single = compute_initial_matrix_series_depth(
        base_d0=4, target_d0s=(6,), target_max_laurent_pow=2, loop_order=2
    )
    d_two_step = compute_initial_matrix_series_depth(
        base_d0=4, target_d0s=(6, 8), target_max_laurent_pow=2, loop_order=2
    )
    d_high_pow = compute_initial_matrix_series_depth(
        base_d0=4, target_d0s=(6, 8), target_max_laurent_pow=8, loop_order=2, max_k_shift_hint=4
    )
    assert d_single >= 24
    assert d_two_step > d_single
    assert d_high_pow > d_two_step
    assert compute_initial_matrix_series_depth(
        base_d0=4, target_d0s=(6,), target_max_laurent_pow=2, loop_order=2, requested_depth=60
    ) == 60

    with pytest.raises(ValueError, match="non-empty"):
        compute_initial_matrix_series_depth(
            base_d0=4, target_d0s=(), target_max_laurent_pow=2, loop_order=2
        )
    with pytest.raises(ValueError, match="Invalid target dimension"):
        compute_initial_matrix_series_depth(
            base_d0=4, target_d0s=(5,), target_max_laurent_pow=2, loop_order=2
        )
    with pytest.raises(ValueError, match="Invalid target dimension"):
        compute_initial_matrix_series_depth(
            base_d0=4, target_d0s=(4,), target_max_laurent_pow=2, loop_order=2
        )
    with pytest.raises(ValueError, match="positive"):
        compute_initial_matrix_series_depth(
            base_d0=4, target_d0s=(6,), target_max_laurent_pow=2, loop_order=2, requested_depth=0
        )


def test_negative_isp_pochhammer_and_scaleless_loop_rejection() -> None:
    spec_2l = CanonicalFamilySpec(
        family_id="fam_2l_isp",
        loop_momenta=("q1", "q2"),
        external_momenta=("p1",),
        propagators=(
            PropagatorDef("q1", "m1", 1),
            PropagatorDef("q2", "m1", 1),
            PropagatorDef("q1 - q2", "0", 1),
            PropagatorDef("q1 - p1", "0", 1),
            PropagatorDef("q2 - p1", "0", 1),
        ),
        scalar_product_rules={"p1^2": "s"},
        kinematic_point={"s": "100"},
        mass_values={"m1": "3"},
        masters_by_d0={4: ((1, 1, 1, -1, 0),)},
    )
    with pytest.raises(ValueError, match="Negative ISP"):
        build_tarasov_raising_terms(spec_2l)

    u_ok, targets_ok = build_tarasov_raising_terms(
        spec_2l, master_tuples=[(1, 1, 1, -2, 0)], allow_negative_isp=True
    )
    assert len(u_ok) == 1 and len(u_ok[0]) > 0
    assert (1, 1, 1, -2, 0) in targets_ok

    # Loop q1 has NO positive denominators (`tup[0]=0, tup[2]=0, tup[3]=-1 < 0`), so q1 integral is scaleless -> 0!
    with pytest.raises(ValueError, match="Scaleless/zero"):
        build_tarasov_raising_terms(
            spec_2l, master_tuples=[(0, 1, 0, -1, 1)], allow_negative_isp=True
        )


def test_m2_suffix_no_double_squaring_and_external_complex_masses(tmp_path: Path) -> None:
    spec_m2 = CanonicalFamilySpec(
        family_id="fam_TAD_m2",
        loop_momenta=("q1",),
        external_momenta=("p1",),
        propagators=(PropagatorDef(momentum="q1", mass="mt2", sign=1),),
        scalar_product_rules={"p1^2": "mx^2"},
        kinematic_point={"s": "1 + I"},
        mass_values={"mt2": "4", "mx": "3 + I"},
        kira_topology="famUTADUm2",
        masters_by_d0={4: ((1,),)},
    )
    real_sq, complex_sq, mass_wl = _extract_point_rationals_and_complex_symbols(spec_m2)
    assert real_sq == {"mt2": "4"}
    assert mass_wl["mt2"] == "4"
    assert "s" in complex_sq
    assert "mx2" in complex_sq

    staged = stage_kira_lowering_directory(tmp_path / "kira_m2", spec_m2, [(1,), (2,)], masters_override=[(1,)])
    assert "-smt2=4" in staged["set_flags"]
    assert "-smt2=16" not in staged["set_flags"]
    assert not any(f.startswith("-smx2=") for f in staged["set_flags"])
    assert not any(f.startswith("-ss=") for f in staged["set_flags"])


def test_sign_minus_one_bilinear_and_kinematics_yaml_deduplication(tmp_path: Path) -> None:
    spec_neg = CanonicalFamilySpec(
        family_id="fam_neg_prop",
        loop_momenta=("q1",),
        external_momenta=("p1",),
        propagators=(
            PropagatorDef(momentum="q1", mass="mb", sign=-1),
            PropagatorDef(momentum="q1 - p1", mass="0", sign=-1),
        ),
        scalar_product_rules={"p1^2": "s"},
        kinematic_point={"s": "25"},
        mass_values={"mb": "3"},
        kira_topology="famUneg",
        masters_by_d0={4: ((1, 1),)},
    )
    stage_kira_lowering_directory(tmp_path / "kira_neg", spec_neg, [(1, 1), (2, 1)], masters_override=[(1, 1)])
    fam_yaml = (tmp_path / "kira_neg/config/integralfamilies.yaml").read_text(encoding="utf-8")
    assert 'bilinear: [ [ "-q1", "q1" ], "-mb2" ]' in fam_yaml
    assert 'bilinear: [ [ "-q1 + p1", "q1 - p1" ], "0" ]' in fam_yaml
    assert "-(q1)^2" not in fam_yaml

    # Duplicate outgoing leg & secondary conservation entry
    import hep_agent.dim_shift as ds_mod

    spec_kin = SimpleNamespace(
        kira_topology="synKin",
        family_id="syn_kin",
        propagator_count=1,
        loop_momenta=("q1",),
        external_momenta=("p1", "p2", "p3"),
        momentum_conservation={"p3": "p1 + p2", "p4": "p1 - p2"},
        propagators=(SimpleNamespace(momentum="q1 - p4", mass="0", sign=1),),
        used_masses=(),
        scalar_product_rules={},
        kinematic_point={"s": "1"},
        mass_values={},
    )
    with patch.object(ds_mod, "precompile_family_context", return_value=SimpleNamespace(dot_products={(0, 0): {"s": 1}})):
        stage_kira_lowering_directory(tmp_path / "kira_kin", spec_kin, [(1,)], masters_override=[(1,)])
    kin_yaml = (tmp_path / "kira_kin/config/kinematics.yaml").read_text(encoding="utf-8")
    fam_kin_yaml = (tmp_path / "kira_kin/config/integralfamilies.yaml").read_text(encoding="utf-8")
    assert "outgoing_momenta: [p3]\n" in kin_yaml
    assert "[p3, p3]" not in kin_yaml
    assert '"q1 - p1 + p2"' in fam_kin_yaml


def test_verify_lowering_rules_closure_rejects_chains_and_handles_comments(tmp_path: Path) -> None:
    chain_f = tmp_path / "chain.m"
    chain_f.write_text(
        "{\n  synCh[2, 2] -> 2 * synCh[2, 1] + synCh[1, 1],\n  synCh[2, 1] -> synCh[1, 1]\n}\n",
        encoding="utf-8",
    )
    c_chain = verify_lowering_rules_closure(chain_f, "synCh", [(2, 2), (1, 1)], [(1, 1)])
    assert c_chain["closed_onto_exact_pref"] is False
    assert c_chain["chained_rhs_integrals"] == [[2, 1]]
    assert c_chain["independent_masters"] == []

    # Comments and other_synCh prefix must NOT trigger false extra masters
    clean_f = tmp_path / "clean_commented.m"
    clean_f.write_text(
        "(* synCh[9, 9] -> synCh[8, 8] *)\n"
        "{\n  synCh[2,\n   2] -> (d - 3) * synCh[1, 1] (* + other_synCh[7, 7] *)\n}\n",
        encoding="utf-8",
    )
    c_clean = verify_lowering_rules_closure(clean_f, "synCh", [(2, 2), (1, 1)], [(1, 1)])
    assert c_clean["closed_onto_exact_pref"] is True
    assert c_clean["chained_rhs_integrals"] == []

    # Pure-zero subsector rules -> independent_masters == [] and closed_onto_exact_pref is False
    zero_f = tmp_path / "zero.m"
    zero_f.write_text("{\n  synZ[1, 0] -> 0,\n  synZ[2, 0] -> 0\n}\n", encoding="utf-8")
    c_zero = verify_lowering_rules_closure(zero_f, "synZ", [(1, 0), (2, 0)], [(1, 0)])
    assert c_zero["closed_onto_exact_pref"] is False
    assert c_zero["independent_masters"] == []


def test_relative_seed_schedule_deduplication() -> None:
    sched = ((1, 0), (2, 0), (2, 1), (3, 0))
    assert _build_effective_seed_schedule(sched, 0) == [(1, 0), (2, 0), (2, 1), (3, 0)]
    assert _build_effective_seed_schedule(sched, 1) == [(1, 0), (2, 0), (2, 1), (3, 0)]
    assert _build_effective_seed_schedule(sched, 2) == [(2, 0), (3, 0), (3, 1), (4, 0)]
    assert _build_effective_seed_schedule(sched, 4) == [(4, 0), (5, 0), (5, 1), (6, 0)]


def test_smoke_hijack_blocked_cache_reuse_rotated_basis_and_stale_apply_gate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("hep_agent.dim_shift.ResourceGuard.check", lambda self: _healthy_snapshot())

    ws = Workspace(tmp_path / "ws")
    spec = _make_bubble_spec(s_val="6561", mb_val="209/50")
    topo = spec.kira_topology

    # Pre-seed BOTH a `_smoke-wrongkin` dir AND an unverified `a0000` dir lacking provenance:
    # Neither may hijack `probe_family_k_shift`!
    smoke_rules = ws.directory(f"runs/ws2b-dshift_{topo}_smoke-wrongkin/kira/results/{topo}") / "kira_target.m"
    smoke_rules.write_text(
        f"{{\n  {topo}[2, 1] -> (1/999999)*{topo}[1, 1],\n  {topo}[1, 2] -> (1/999999)*{topo}[1, 1]\n}}\n",
        encoding="utf-8",
    )
    unverified_rules = ws.directory(f"runs/ws2b-dshift_{topo}_a0000/kira/results/{topo}") / "kira_target.m"
    unverified_rules.write_text(
        f"{{\n  {topo}[2, 1] -> (1/888888)*{topo}[1, 1],\n  {topo}[1, 2] -> (1/888888)*{topo}[1, 1]\n}}\n",
        encoding="utf-8",
    )

    kira_counter = ws.root / "kira_invocations.log"
    wls_counter = ws.root / "wls_invocations.log"

    fake_kira = _write_executable_py(
        ws.root / "fake_kira.py",
        """
import pathlib, sys
cwd = pathlib.Path.cwd()
s_flags = [a for a in sys.argv[1:] if a.startswith("-s")]
with open(sys.argv[0] + ".count", "a", encoding="utf-8") as fh:
    fh.write(" ".join(s_flags) + "\\n")
s_map = dict(flag[2:].split("=", 1) for flag in s_flags)
s_num = s_map.get("s", "1")
targets = [ln.strip() for ln in (cwd / "target").read_text(encoding="utf-8").splitlines() if ln.strip()]
prefs = {ln.strip() for ln in (cwd / "preferred").read_text(encoding="utf-8").splitlines() if ln.strip()}
topo = targets[0].split("[", 1)[0]
pref_master = sorted(prefs)[0]
out_dir = cwd / "results" / topo
out_dir.mkdir(parents=True, exist_ok=True)
rules = [f"  {t} -> (1/{s_num}) * {pref_master}" for t in targets if t not in prefs]
(out_dir / "kira_target.m").write_text("{\\n" + ",\\n".join(rules) + "\\n}\\n", encoding="utf-8")
""",
    )
    fake_wolfram = _write_executable_py(
        ws.root / "fake_wolfram.py",
        """
import sys, subprocess
script = sys.argv[-1]
sys.exit(subprocess.call([sys.executable, script]))
""",
    )
    fake_wls = _write_executable_py(
        ws.root / "fake_tarasov.wls",
        f"""
import hashlib, json, os, pathlib
with open({str(wls_counter)!r}, "a", encoding="utf-8") as fh:
    fh.write("run\\n")
req = json.loads(pathlib.Path(os.environ["HEP_DSHIFT_REQUEST"]).read_text(encoding="utf-8"))
out_dir = pathlib.Path(os.environ["HEP_DSHIFT_OUT"])
out_dir.mkdir(parents=True, exist_ok=True)
rep_path = pathlib.Path(os.environ.get("HEP_DSHIFT_REPORT_PATH") or (out_dir / "tarasov_dshift_report.json"))
mat_path = pathlib.Path(req["matrices_cache_wl_path"])
rules_txt = pathlib.Path(req["kira_rules_path"]).read_text(encoding="utf-8")
fp = {{
    "family_id": req["family_id"],
    "kira_topology": req["kira_topology"],
    "tarasov_wls_sha256": req.get("tarasov_wls_sha256", ""),
    "kira_target_sha256": hashlib.sha256(rules_txt.encode("utf-8")).hexdigest(),
    "u_terms_sha256": req.get("u_terms_sha256", ""),
    "kinematic_point": req.get("kinematic_point", {{}}),
    "mass_values": req.get("mass_values", {{}}),
    "ordered_masters": req["ordered_masters"],
    "projected_card_masters": req["projected_card_masters"],
    "base_d0": req["base_d0"],
    "target_d0s": req["target_d0s"],
    "loop_order": req["loop_order"],
    "working_precision": req["working_precision"],
    "matrix_series_depth": req["matrix_series_depth"],
}}
if req["mode"] == "k_shift_only":
    mat_path.parent.mkdir(parents=True, exist_ok=True)
    mat_path.write_text("<|\\"passed\\" -> True|>\\n", encoding="utf-8")
    rep = {{
        "schema_version": "hep_agent.ws2_tarasov_dshift.v1",
        "mode": "k_shift_only",
        "passed": True,
        "request_sha256": req.get("request_sha256", ""),
        "matrix_series_depth": req["matrix_series_depth"],
        "k_shift_by_target_d0": {{str(d): 2 for d in req["target_d0s"]}},
        "inverse_residuals_by_step_d0": {{str(d): "0." for d in req["target_d0s"]}},
        "matrix_inversion_seconds": 0.05,
        "cache_fingerprint": fp,
        "matrices_cache_sha256": hashlib.sha256(mat_path.read_bytes()).hexdigest(),
        "outputs_sha256": {{str(mat_path): hashlib.sha256(mat_path.read_bytes()).hexdigest()}},
        "rules_preview": rules_txt,
    }}
    rep_path.write_text(json.dumps(rep), encoding="utf-8")
else:
    shifted = {{}}
    for d in req["target_d0s"]:
        sf = out_dir / f"shifted_values_d{{d}}.wl"
        rules = ", ".join('CanonInt["' + req["family_id"] + '",' + str(m).replace("[", "{{").replace("]", "}}") + ']->1/3'
                          for m in req["projected_card_masters"])
        sf.write_text('<|"d0"->' + str(d) + ',"canonical_rules"->{{' + rules + '}}|>', encoding="utf-8")
        shifted[str(d)] = str(sf)
    rep = {{
        "schema_version": "hep_agent.ws2_tarasov_dshift.v1",
        "mode": "apply",
        "passed": True,
        "request_sha256": req.get("request_sha256", ""),
        "matrix_series_depth": req["matrix_series_depth"],
        "shifted_files_by_d0": shifted,
        "shifted_files_sha256_by_d0": {{k: hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest() for k,p in shifted.items()}},
        "outputs_sha256": {{p: hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest() for p in shifted.values()}},
        "shifted_values_by_d0": shifted,
    }}
    rep_path.write_text(json.dumps(rep), encoding="utf-8")
""",
    )
    kira_count_file = Path(str(fake_kira) + ".count")
    base_wl = ws.root / "base_d4.wl"
    base_wl.write_text('<|"max_laurent_pow" -> 6, "precision_goal" -> 85|>\n', encoding="utf-8")

    # 1. Attempt a0001: must ignore smoke-wrongkin & unverified a0000 and run fresh Kira with -ss=6561!
    pr1 = probe_family_k_shift(
        ws.root,
        spec,
        target_d0s=(6, 8),
        cpu_ids=_test_cpu_ids(),
        attempt="a0001",
        kira_bin=fake_kira,
        wolfram_bin=fake_wolfram,
        wls_script=fake_wls,
    )
    assert pr1.passed is True
    assert "smoke-wrongkin" not in pr1.kira_rules_path
    assert "a0000" not in pr1.kira_rules_path
    assert "(1/6561)" in Path(pr1.kira_rules_path).read_text(encoding="utf-8")
    assert pr1.matrix_series_depth >= 24
    assert len(kira_count_file.read_text(encoding="utf-8").splitlines()) == 1
    assert len(wls_counter.read_text(encoding="utf-8").splitlines()) == 1

    # 2. Attempt a0002 with identical spec: reuses BOTH Kira AND 360-digit kshift_probe cache (0 new runs!)
    pr2 = probe_family_k_shift(
        ws.root,
        spec,
        target_d0s=(6, 8),
        cpu_ids=_test_cpu_ids(),
        attempt="a0002",
        kira_bin=fake_kira,
        wolfram_bin=fake_wolfram,
        wls_script=fake_wls,
    )
    assert pr2.passed is True
    assert str(pr2.kira_job_id).startswith("reused-")
    assert pr2.kshift_job_id.startswith("reused-cache-")
    assert len(kira_count_file.read_text(encoding="utf-8").splitlines()) == 1
    assert len(wls_counter.read_text(encoding="utf-8").splitlines()) == 1

    # 3. Mutate kinematic_point s=6561 -> s=10000: MUST invalidate cache and run fresh Kira (-ss=10000) & WLS!
    spec_s2 = _make_bubble_spec(s_val="10000", mb_val="209/50")
    pr3 = probe_family_k_shift(
        ws.root,
        spec_s2,
        target_d0s=(6, 8),
        cpu_ids=_test_cpu_ids(),
        attempt="a0003",
        kira_bin=fake_kira,
        wolfram_bin=fake_wolfram,
        wls_script=fake_wls,
    )
    assert "(1/10000)" in Path(pr3.kira_rules_path).read_text(encoding="utf-8")
    assert len(kira_count_file.read_text(encoding="utf-8").splitlines()) == 2
    assert len(wls_counter.read_text(encoding="utf-8").splitlines()) == 2

    # 4. Stale report gate in apply_tarasov_dimension_shift when job crashes (`[P0-4c]`)
    crash_wls = _write_executable_py(ws.root / "crash.wls", "import sys\nsys.exit(1)\n")
    stale_dir = ws.directory(f"runs/ws2b-dshift_{topo}_stale-test/apply_shift")
    (stale_dir / "tarasov_dshift_report.json").write_text(
        json.dumps({"passed": True, "stale_marker": True}), encoding="utf-8"
    )
    stale_rep = apply_tarasov_dimension_shift(
        ws.root,
        spec,
        pr1,
        base_wl,
        cpu_ids=_test_cpu_ids(),
        attempt="stale-test",
        wolfram_bin=fake_wolfram,
        wls_script=crash_wls,
    )
    assert stale_rep["passed"] is False
    assert stale_rep["apply_job_state"] == "FAILED"
    assert "stale_marker" not in stale_rep

    # 5. Valid apply_tarasov_dimension_shift succeeds, populates shifted_values_by_d0, and scales matrix_series_depth
    ok_rep = apply_tarasov_dimension_shift(
        ws.root,
        spec,
        pr1,
        base_wl,
        output_max_laurent_pow=8,
        cpu_ids=_test_cpu_ids(),
        attempt="apply-ok",
        wolfram_bin=fake_wolfram,
        wls_script=fake_wls,
    )
    assert ok_rep["passed"] is True
    assert set(ok_rep["shifted_values_by_d0"]) == {"6", "8"}
    assert ok_rep["matrix_series_depth"] > 24


def test_rotated_basis_kira_reuse_and_pure_zero_short_circuit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("hep_agent.dim_shift.ResourceGuard.check", lambda self: _healthy_snapshot())
    ws = Workspace(tmp_path / "ws_rot")

    # Family with 2 card masters [(1, 1), (2, 1)] where Kira symmetry/IBP reduces (2, 1) -> (1, 1)!
    spec_rot = _make_bubble_spec(masters=((1, 1), (2, 1)))
    fake_kira_rot = _write_executable_py(
        ws.root / "fake_kira_rot.py",
        """
import pathlib, sys
cwd = pathlib.Path.cwd()
with open(sys.argv[0] + ".count", "a", encoding="utf-8") as fh:
    fh.write("1\\n")
targets = [ln.strip() for ln in (cwd / "target").read_text(encoding="utf-8").splitlines() if ln.strip()]
topo = targets[0].split("[", 1)[0]
keep = f"{topo}[1,1]"
out_dir = cwd / "results" / topo
out_dir.mkdir(parents=True, exist_ok=True)
rules = [f"  {t} -> ((d - 3)/10) * {keep}" for t in targets if t != keep]
(out_dir / "kira_target.m").write_text("{\\n" + ",\\n".join(rules) + "\\n}\\n", encoding="utf-8")
""",
    )
    fake_wolfram = _write_executable_py(
        ws.root / "fake_wolfram.py",
        "import sys, subprocess\nsys.exit(subprocess.call([sys.executable, sys.argv[-1]]))\n",
    )
    fake_wls = _write_executable_py(
        ws.root / "fake_wls_rot.wls",
        """
import hashlib, json, os, pathlib
req = json.loads(pathlib.Path(os.environ["HEP_DSHIFT_REQUEST"]).read_text(encoding="utf-8"))
out_dir = pathlib.Path(os.environ["HEP_DSHIFT_OUT"])
mat_p = pathlib.Path(req["matrices_cache_wl_path"])
mat_p.write_text("<|\\\"passed\\\" -> True|>\\n", encoding="utf-8")
rep = {
    "schema_version": "hep_agent.ws2_tarasov_dshift.v1",
    "mode": "k_shift_only",
    "passed": True,
    "request_sha256": req.get("request_sha256", ""),
    "matrix_series_depth": req["matrix_series_depth"],
    "k_shift_by_target_d0": {"6": 1},
    "inverse_residuals_by_step_d0": {"6": "0."},
    "matrix_inversion_seconds": 0.01,
    "cache_fingerprint": {"matrix_series_depth": req["matrix_series_depth"]},
    "matrices_cache_sha256": hashlib.sha256(mat_p.read_bytes()).hexdigest(),
    "outputs_sha256": {str(mat_p): hashlib.sha256(mat_p.read_bytes()).hexdigest()},
}
pathlib.Path(os.environ["HEP_DSHIFT_REPORT_PATH"]).write_text(json.dumps(rep), encoding="utf-8")
""",
    )
    rot_count = Path(str(fake_kira_rot) + ".count")

    pr_r1 = probe_family_k_shift(
        ws.root,
        spec_rot,
        target_d0s=(6,),
        cpu_ids=_test_cpu_ids(),
        attempt="r0001",
        kira_bin=fake_kira_rot,
        wolfram_bin=fake_wolfram,
        wls_script=fake_wls,
    )
    assert pr_r1.independent_masters == ((1, 1),)
    assert pr_r1.card_masters == ((1, 1), (2, 1))
    # Round 0 discovered independent_masters=[(1,1)], Round 1 closed onto [(1,1)] -> 2 Kira runs total
    assert len(rot_count.read_text(encoding="utf-8").splitlines()) == 2

    # Retry attempt r0002 with different target_d0s=(6, 8) (forcing WLS probe run while testing rotated Kira reuse!):
    pr_r2 = probe_family_k_shift(
        ws.root,
        spec_rot,
        target_d0s=(6, 8),
        cpu_ids=_test_cpu_ids(),
        attempt="r0002",
        kira_bin=fake_kira_rot,
        wolfram_bin=fake_wolfram,
        wls_script=fake_wls,
    )
    assert str(pr_r2.kira_job_id).startswith("reused-")
    assert pr_r2.independent_masters == ((1, 1),)
    # Zero additional Kira runs on rotated-basis retry!
    assert len(rot_count.read_text(encoding="utf-8").splitlines()) == 2

    # Pure-zero Kira rules short-circuit immediately on first seed without retrying remaining 3 seeds!
    fake_kira_zero = _write_executable_py(
        ws.root / "fake_kira_zero.py",
        """
import pathlib, sys
cwd = pathlib.Path.cwd()
with open(sys.argv[0] + ".count", "a", encoding="utf-8") as fh:
    fh.write("1\\n")
targets = [ln.strip() for ln in (cwd / "target").read_text(encoding="utf-8").splitlines() if ln.strip()]
topo = targets[0].split("[", 1)[0]
out_dir = cwd / "results" / topo
out_dir.mkdir(parents=True, exist_ok=True)
rules = [f"  {t} -> 0" for t in targets]
(out_dir / "kira_target.m").write_text("{\\n" + ",\\n".join(rules) + "\\n}\\n", encoding="utf-8")
""",
    )
    zero_count = Path(str(fake_kira_zero) + ".count")
    spec_z = _make_bubble_spec(s_val="7777", masters=((1, 1),))
    with pytest.raises(ValueError, match="identically zero"):
        probe_family_k_shift(
            ws.root,
            spec_z,
            target_d0s=(6,),
            cpu_ids=_test_cpu_ids(),
            attempt="z0001",
            kira_bin=fake_kira_zero,
            wolfram_bin=fake_wolfram,
            wls_script=fake_wls,
        )
    assert len(zero_count.read_text(encoding="utf-8").splitlines()) == 1


def test_wls_static_structural_guarantees() -> None:
    wls_txt = GENERIC_TARASOV_WLS.read_text(encoding="utf-8")
    assert 'Catch[' in wls_txt and 'Throw[$Failed, "tarasovInvTag"]' in wls_txt
    assert "Return[$Failed]" not in wls_txt.split("invertSeriesBlockPivoted", 1)[1].split("addSeriesEntries", 1)[0]
    assert "pA[[blkIdx, kIdx]] . X" not in wls_txt
    assert "-diagInv . sumMat" not in wls_txt
    assert "strictNormalSeries[" in wls_txt
    assert "persistMatrixCacheAtomically[" in wls_txt
    assert '"cache_fingerprint"' in wls_txt
    assert "loadIsolatedWL[" in wls_txt
    assert "{0, Infinity}" in wls_txt
    assert "MachineNumberQ" in wls_txt
    assert "Dispatch[" in wls_txt


def test_tarasov_cache_depth_monotonicity_sha_integrity_and_apply_reuse(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("hep_agent.dim_shift.ResourceGuard.check", lambda self: _healthy_snapshot())

    # Dominated (s, d) steps are deduplicated cleanly
    assert _build_effective_seed_schedule(((2, 1), (2, 0), (1, 0), (3, 0)), 0) == [(2, 1), (3, 0)]

    ws = Workspace(tmp_path / "ws_stage2")
    spec = _make_bubble_spec(s_val="6561", mb_val="209/50")
    topo = spec.kira_topology

    rules_file = ws.root / "supplied_kira_rules.m"
    rules_file.write_text(
        f"{{\n  {topo}[2, 1] -> (1/6561)*{topo}[1, 1],\n  {topo}[1, 2] -> (1/6561)*{topo}[1, 1]\n}}\n",
        encoding="utf-8",
    )
    base_wl = ws.root / "base_d4.wl"
    base_wl.write_text('<|"max_laurent_pow" -> 6, "precision_goal" -> 85|>\n', encoding="utf-8")

    wls_runs: list[int] = []
    fail_mode = {"active": False}
    fake_wolfram = _write_executable_py(
        ws.root / "fake_wolfram.py",
        "import sys, subprocess\nsys.exit(subprocess.call([sys.executable, sys.argv[-1]]))\n",
    )
    log_file = ws.root / "wls_depths.log"
    fail_flag = ws.root / "fail_probe.flag"
    fake_wls = _write_executable_py(
        ws.root / "fake_stage2_tarasov.wls",
        f"""
import hashlib, json, os, pathlib, sys
req = json.loads(pathlib.Path(os.environ["HEP_DSHIFT_REQUEST"]).read_text(encoding="utf-8"))
out_dir = pathlib.Path(os.environ["HEP_DSHIFT_OUT"])
out_dir.mkdir(parents=True, exist_ok=True)
rep_path = pathlib.Path(os.environ["HEP_DSHIFT_REPORT_PATH"])
with open({str(log_file)!r}, "a", encoding="utf-8") as fh:
    fh.write(f"{{req['mode']}}:{{req['matrix_series_depth']}}\\n")
if pathlib.Path({str(fail_flag)!r}).exists():
    rep_path.write_text(json.dumps({{"passed": False, "request_sha256": req.get("request_sha256", "")}}), encoding="utf-8")
    sys.exit(2)
if req["mode"] == "k_shift_only":
    mat_p = pathlib.Path(req["matrices_cache_wl_path"])
    mat_p.write_text(f"<|\\"passed\\"->True,\\"depth\\"->{{req['matrix_series_depth']}}|>\\n", encoding="utf-8")
    sha = hashlib.sha256(mat_p.read_bytes()).hexdigest()
    rep = {{
        "schema_version": "hep_agent.ws2_tarasov_dshift.v1",
        "mode": "k_shift_only",
        "passed": True,
        "request_sha256": req.get("request_sha256", ""),
        "matrix_series_depth": req["matrix_series_depth"],
        "k_shift_by_target_d0": {{str(d): 4 for d in req["target_d0s"]}},
        "inverse_residuals_by_step_d0": {{str(d): "0." for d in req["target_d0s"]}},
        "matrix_inversion_seconds": 0.02,
        "cache_fingerprint": {{"matrix_series_depth": req["matrix_series_depth"]}},
        "matrices_cache_sha256": sha,
        "outputs_sha256": {{str(mat_p): sha}},
    }}
    rep_path.write_text(json.dumps(rep), encoding="utf-8")
else:
    shifted = {{}}
    for d in req["target_d0s"]:
        sf = out_dir / f"shifted_values_d{{d}}.wl"
        fam_s = req["family_id"]
        sf.write_text(
            '<|"d0"->' + str(d) + ',"canonical_rules"->{{CanonInt["' + fam_s + '",{{1,1}}]->1/3}}|>',
            encoding="utf-8",
        )
        shifted[str(d)] = str(sf)
    rep = {{
        "schema_version": "hep_agent.ws2_tarasov_dshift.v1",
        "mode": "apply",
        "passed": True,
        "request_sha256": req.get("request_sha256", ""),
        "matrix_series_depth": req["matrix_series_depth"],
        "shifted_files_by_d0": shifted,
        "shifted_files_sha256_by_d0": {{k: hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest() for k, p in shifted.items()}},
        "outputs_sha256": {{p: hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest() for p in shifted.values()}},
    }}
    rep_path.write_text(json.dumps(rep), encoding="utf-8")
""",
    )

    # 1. Failed probe (passed != True) MUST NOT pollute runtime/tarasov_cache
    fail_flag.write_text("1", encoding="utf-8")
    with pytest.raises(RuntimeError):
        probe_family_k_shift(
            ws.root, spec, target_d0s=(6, 8), matrix_series_depth=36,
            existing_kira_rules_path=rules_file, cpu_ids=_test_cpu_ids(), attempt="f0001",
            wolfram_bin=fake_wolfram, wls_script=fake_wls,
        )
    fail_flag.unlink()
    cache_probes_root = ws.root / "runtime/tarasov_cache/probes"
    assert not cache_probes_root.exists() or list(cache_probes_root.rglob("tarasov_matrices.wl")) == []

    # 2. Fresh probe at depth=36 populates runtime/tarasov_cache/probes/<sha>/d0036
    pr36 = probe_family_k_shift(
        ws.root, spec, target_d0s=(6, 8), matrix_series_depth=36,
        existing_kira_rules_path=rules_file, cpu_ids=_test_cpu_ids(), attempt="p0001",
        wolfram_bin=fake_wolfram, wls_script=fake_wls,
    )
    assert pr36.passed and pr36.matrix_series_depth == 36
    cached_mats = list(cache_probes_root.rglob("tarasov_matrices.wl"))
    assert len(cached_mats) == 1 and cached_mats[0].parent.name == "d0036"
    d36_bytes = cached_mats[0].read_bytes()

    # 3. Retry requesting smaller depth=30 reuses cached_depth=36 >= 30 with ZERO new WLS runs!
    before_lines = log_file.read_text(encoding="utf-8").splitlines()
    pr30_reused = probe_family_k_shift(
        ws.root, spec, target_d0s=(6, 8), matrix_series_depth=30,
        existing_kira_rules_path=rules_file, cpu_ids=_test_cpu_ids(), attempt="p0002",
        wolfram_bin=fake_wolfram, wls_script=fake_wls,
    )
    assert pr30_reused.kshift_job_id.startswith("reused-cache-")
    assert pr30_reused.matrix_series_depth == 36
    assert log_file.read_text(encoding="utf-8").splitlines() == before_lines

    # 4. Standard apply (output_max_laurent_pow=2 <= probed_max_laurent_pow=2) keeps depth=36 (even with max_k_shift=4!)
    ap_std = apply_tarasov_dimension_shift(
        ws.root, spec, pr36, base_wl, output_max_laurent_pow=2,
        cpu_ids=_test_cpu_ids(), attempt="ap0001", wolfram_bin=fake_wolfram, wls_script=fake_wls,
    )
    assert ap_std["passed"] is True
    assert ap_std["matrix_series_depth"] == 36
    assert log_file.read_text(encoding="utf-8").splitlines()[-1] == "apply:36"

    # 5. Requesting deeper depth=44 misses d0036, runs WLS at 44, and adds d0044 without mutating d0036!
    pr44 = probe_family_k_shift(
        ws.root, spec, target_d0s=(6, 8), matrix_series_depth=44,
        existing_kira_rules_path=rules_file, cpu_ids=_test_cpu_ids(), attempt="p0003",
        wolfram_bin=fake_wolfram, wls_script=fake_wls,
    )
    assert not pr44.kshift_job_id.startswith("reused-cache-")
    assert pr44.matrix_series_depth == 44
    assert cached_mats[0].read_bytes() == d36_bytes
    assert sorted(p.parent.name for p in cache_probes_root.rglob("tarasov_matrices.wl")) == ["d0036", "d0044"]

    # 6. Tampering cached d0036 & d0044 bytes invalidates SHA-256 check and forces fresh computation
    for cm in cache_probes_root.rglob("tarasov_matrices.wl"):
        cm.write_text("tampered!", encoding="utf-8")
    cnt_before_tamper = len(log_file.read_text(encoding="utf-8").splitlines())
    pr_healed = probe_family_k_shift(
        ws.root, spec, target_d0s=(6, 8), matrix_series_depth=36,
        existing_kira_rules_path=rules_file, cpu_ids=_test_cpu_ids(), attempt="p0004",
        wolfram_bin=fake_wolfram, wls_script=fake_wls,
    )
    assert not pr_healed.kshift_job_id.startswith("reused-cache-")
    assert len(log_file.read_text(encoding="utf-8").splitlines()) == cnt_before_tamper + 1

    # 7. Mutating kira_rules.m (999x) invalidates kira_target_sha256 in probe fingerprint -> cache miss!
    rules_file.write_text(
        f"{{\n  {topo}[2, 1] -> (999/6561)*{topo}[1, 1],\n  {topo}[1, 2] -> (999/6561)*{topo}[1, 1]\n}}\n",
        encoding="utf-8",
    )
    cnt_before_mut = len(log_file.read_text(encoding="utf-8").splitlines())
    pr_mut = probe_family_k_shift(
        ws.root, spec, target_d0s=(6, 8), matrix_series_depth=36,
        existing_kira_rules_path=rules_file, cpu_ids=_test_cpu_ids(), attempt="p0005",
        wolfram_bin=fake_wolfram, wls_script=fake_wls,
    )
    assert not pr_mut.kshift_job_id.startswith("reused-cache-")
    assert len(log_file.read_text(encoding="utf-8").splitlines()) == cnt_before_mut + 1
