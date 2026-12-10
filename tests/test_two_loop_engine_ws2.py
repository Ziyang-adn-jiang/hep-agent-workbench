"""Comprehensive unit, invariant, and negative-control test suite for WS-2B two-loop engine.

Covers:
1. L1 static anti-hardcoding & zero-private-symbol audit across all WS-2B Python & Wolfram files.
2. G2-1 (`integral_dedup.py`): arbitrary-process Symanzik (U, F) + Pak canonicalization,
   explicit edge-permutation & unimodular loop-momentum map verification, unified subsector
   `preferred_masters` generation, external crossing detection (equal- and unequal-mass 2->2),
   minimal maximal top-sector DAG 100% coverage, and kinematic-point segregation.
3. G2-2 (`dim_shift.py`): exact L=1 & L=2 Symanzik U(j^+) Pochhammer raising operator,
   negative-ISP rejection, Kira lowering config generation, RHS closure check, and automatic
   `k_shift` elevation of D0=4 `eps_order` and precision goal.
4. G2-3 & G2-4 (`amflow2_scheduler.py`): hard lock on `RefineBasis -> False`, certified
   `SkipReduction` gate, pole-adaptive precision planning, `< 5 ms` O(1) checkpoint skip,
   and immediate post-validation scratch pruning (`cache/`, `tmp/`, `sectormappings/`,
   `firefly_saves/`).
5. `series_assembler.py`: Together-free 320-digit multi-family D4/D6/D8 Laurent assembly,
   Theorem 1 `(i * pi^((D0 - 2*eps)/2))^L` measure conversion, and Theorem 2 `mu_R^(D0 - 4)`
   dimensional-channel scaling verification at non-trivial `mu_R = 17/5`.
6. G2-NC mandatory negative controls: `NC-2A` (swapped MI order), `NC-2B` (`D6` masquerading
   as `D4`), `NC-2C` (different-mass isomorphic topologies), and `NC-2D` (same-(U,F) distinct
   negative-ISP non-collapse).
"""
from __future__ import annotations

from fractions import Fraction
from pathlib import Path
import re

import mpmath as mp
import pytest

from hep_agent.amflow2_scheduler import (
    Amflow2GoldenConfig,
    KinematicTransportLeg,
    NumericIdentityMismatchError,
    RefineBasisForbiddenError,
    UncertifiedSkipReductionError,
    certify_independent_master_basis,
    compute_family_numeric_identity,
    lookup_completed_family_fast,
    plan_pole_adaptive_precision,
    prune_amflow_run_scratch,
    register_completed_family_voucher,
    schedule_deduplicated_bundle,
    verify_numeric_identity_voucher,
    verify_strict_cpp_desolver_evidence,
)
from hep_agent.dim_shift import (
    build_tarasov_raising_terms,
    compute_elevated_d4_config,
    stage_kira_lowering_directory,
    verify_lowering_rules_closure,
)
from hep_agent.integral_dedup import (
    CanonicalFamilyBundle,
    CanonicalFamilySpec,
    PropagatorDef,
    classify_integral_in_family,
    deduplicate_canonical_bundle,
    export_unified_preferred_masters_files,
    load_family_spec_from_wolfram_card,
    precompile_family_context,
    run_dedup_safeguard_self_tests,
)
from hep_agent.series_assembler import (
    assemble_laurent_channels_python,
    audit_no_together_in_assembler,
    compute_unchopped_matched_digits,
    theorem1_canonical_measure_series,
    theorem2_mu_bridge_exponent,
    verify_theorem1_and_theorem2_identities,
)

REPO_ROOT = Path(__file__).resolve().parents[1]

WS2B_ENGINE_FILES = [
    REPO_ROOT / "src/hep_agent/integral_dedup.py",
    REPO_ROOT / "src/hep_agent/dim_shift.py",
    REPO_ROOT / "src/hep_agent/amflow2_scheduler.py",
    REPO_ROOT / "src/hep_agent/series_assembler.py",
    REPO_ROOT / "fixtures/two_loop_engine/tarasov_dshift_generic.wls",
    REPO_ROOT / "fixtures/two_loop_engine/amflow2_batch_and_transport.wls",
    REPO_ROOT / "fixtures/two_loop_engine/series_assemble_generic.wls",
]


# ---------------------------------------------------------------------------
# Helpers for synthetic process-agnostic two-loop families
# ---------------------------------------------------------------------------
def _make_two_loop_family_pair() -> tuple[CanonicalFamilySpec, CanonicalFamilySpec]:
    """Construct two differently-routed, edge-permuted two-loop families sharing subsectors."""
    sp_rules = {
        "p1^2": "0",
        "p2^2": "0",
        "p3^2": "mQ^2",
        "(p1+p2)^2": "s",
        "(p1-p3)^2": "t",
        "(p2-p3)^2": "2*mQ^2 - s - t",
    }
    point = {"s": "6561", "t": "-956"}
    masses = {"mQ": "209/50", "mV": "411412685516/4512982949 - 12685777834*I/10172765829"}

    # Family A: standard (q1, q2) routing
    props_a = (
        PropagatorDef("q1", "mQ"),
        PropagatorDef("q2", "mV"),
        PropagatorDef("q1 - q2", "0"),
        PropagatorDef("q1 - p1", "0"),
        PropagatorDef("q2 - p1", "0"),
        PropagatorDef("q1 - p1 - p2", "mQ"),
        PropagatorDef("q2 - p1 - p2", "mV"),
        PropagatorDef("q1 - p3", "0"),
        PropagatorDef("q2 - p3", "0"),
    )
    # Family B: swap loop momenta q1 <-> q2 AND permute propagator order + shift q2 -> -q2 + p1 + p2
    # Under q1_A = q2_B and q2_A = p1 + p2 - q1_B:
    #   q1_A^2 - mQ^2            -> q2_B^2 - mQ^2             (slot 2 in B)
    #   q2_A^2 - mV^2            -> (q1_B - p1 - p2)^2 - mV^2 (slot 0 in B)
    #   (q1_A - q2_A)^2          -> (q1_B + q2_B - p1 - p2)^2 (slot 4 in B)
    #   (q1_A - p1 - p2)^2 - mQ^2-> (q2_B - p1 - p2)^2 - mQ^2 (slot 1 in B)
    #   (q2_A - p1 - p2)^2 - mV^2-> q1_B^2 - mV^2             (slot 3 in B)
    props_b = (
        PropagatorDef("q1 - p1 - p2", "mV"),
        PropagatorDef("q2 - p1 - p2", "mQ"),
        PropagatorDef("q2", "mQ"),
        PropagatorDef("q1", "mV"),
        PropagatorDef("q1 + q2 - p1 - p2", "0"),
        PropagatorDef("q2 - p1", "0"),
        PropagatorDef("q1 - p2", "0"),
        PropagatorDef("q2 - p3", "0"),
        PropagatorDef("q1 - p1 - p2 + p3", "0"),
    )

    # Shared 4-propagator sunrise/bubble subsectors + different dot choices in shared 3-prop sunrise:
    # In A, slots (0, 1, 2) = {q1(mQ), q2(mV), q1-q2(0)}; in B, slots (2, 0, 4) = {q2(mQ), q1-p1-p2(mV), q1+q2-p1-p2(0)}!
    # Wait: in A with slots (0, 1, 5, 6) = {q1(mQ), q2(mV), q1-p1-p2(mQ), q2-p1-p2(mV)} -> B slots (2, 0, 1, 3)!
    masters_a = (
        (1, 1, 0, 0, 0, 0, 0, 0, 0),  # 2-prop double tadpole (mQ, mV)
        (1, 1, 1, 0, 0, 0, 0, 0, 0),  # 3-prop sunrise corner
        (2, 1, 1, 0, 0, 0, 0, 0, 0),  # 3-prop sunrise dot on mQ
        (1, 1, 0, 0, 0, 1, 1, 0, 0),  # 4-prop factorized bubble-bubble
        (1, 1, 1, 1, 0, 1, 1, 1, 0),  # 7-prop top sector in A
    )
    masters_b = (
        (0, 0, 1, 1, 0, 0, 0, 0, 0),  # Same 2-prop double tadpole (mQ, mV)!
        (1, 0, 1, 0, 1, 0, 0, 0, 0),  # Same 3-prop sunrise corner (shifted loop momentum)!
        (2, 0, 1, 0, 1, 0, 0, 0, 0),  # 3-prop sunrise dot on mV (IBP-redundant dot choice vs A!)
        (1, 1, 1, 1, 0, 0, 0, 0, 0),  # Same 4-prop factorized bubble-bubble!
    )

    fam_a = CanonicalFamilySpec(
        family_id="topo_alpha_mQ_mV",
        loop_momenta=("q1", "q2"),
        external_momenta=("p1", "p2", "p3"),
        momentum_conservation={"p4": "p1 + p2 - p3"},
        scalar_product_rules=sp_rules,
        propagators=props_a,
        dimension_channels_active=(4, 6, 8),
        kinematic_point=point,
        kinematic_point_group="pt_main",
        mass_values=masses,
        masters_by_d0={4: masters_a, 6: masters_a, 8: masters_a},
    )
    fam_b = CanonicalFamilySpec(
        family_id="topo_beta_mQ_mV",
        loop_momenta=("q1", "q2"),
        external_momenta=("p1", "p2", "p3"),
        momentum_conservation={"p4": "p1 + p2 - p3"},
        scalar_product_rules=sp_rules,
        propagators=props_b,
        dimension_channels_active=(4, 6),
        kinematic_point=point,
        kinematic_point_group="pt_main",
        mass_values=masses,
        masters_by_d0={4: masters_b, 6: masters_b},
    )
    return fam_a, fam_b


# ---------------------------------------------------------------------------
# 1. L1 Anti-Hardcoding & Clean-Room Static Compliance Audit
# ---------------------------------------------------------------------------
def test_l1_static_anti_hardcoding_and_zero_private_symbols() -> None:
    forbidden_patterns = [
        r"(?i)\babiss\b",
        r"(?i)\banglerfish\b",
        r"\buserIntegral\b",
        r"(?i)\bbbbar\b",
        r"(?i)\bttbar\b",
        r"(?i)\bee_zh\b",
        r"BOX\$C3\$9273",
        r"BOX\$C2\$1227",
        r"BOX\$A1\$134",
    ]
    for path in WS2B_ENGINE_FILES:
        assert path.is_file(), f"Missing WS-2B deliverable: {path}"
        content = path.read_text(encoding="utf-8")
        for pat in forbidden_patterns:
            matches = re.findall(pat, content)
            assert not matches, f"Forbidden pattern {pat!r} found in {path.name}: {matches}"

    no_tog = audit_no_together_in_assembler()
    assert no_tog["passed"] is True
    assert no_tog["together_code_hits"] == 0


# ---------------------------------------------------------------------------
# 2. G2-1: Symanzik (U, F) + Pak Dedup, Momentum Map, Crossing & DAG Tests
# ---------------------------------------------------------------------------
def test_canonical_bundle_roundtrip_and_cross_family_pak_dedup(tmp_path: Path) -> None:
    fam_a, fam_b = _make_two_loop_family_pair()
    bundle = CanonicalFamilyBundle(
        families=(fam_a, fam_b),
        targets_metadata={"topo_alpha_mQ_mV": {"4": {"required_eps_min": -2, "required_eps_max": 0}}},
    )
    f_json, t_json = bundle.write_to_dir(tmp_path / "ir_bundle")
    reloaded = CanonicalFamilyBundle.from_files(f_json, t_json)
    assert len(reloaded.families) == 2

    manifest = deduplicate_canonical_bundle(reloaded, base_d0=4, enable_crossing=True)
    assert manifest["safeguards"]["isp_non_collapse_passed"] is True
    assert manifest["safeguards"]["different_mass_non_collapse_passed"] is True

    pools = manifest["point_segregated_pools"]
    assert len(pools) == 1
    pool = next(iter(pools.values()))

    # Raw evaluations: fam_a has 5 * 3 = 15 (D4,D6,D8), fam_b has 4 * 2 = 8 (D4,D6) -> 23 total
    funnel = pool["reduction_funnel"]
    assert funnel["0_raw_all_dims"] == 23
    assert funnel["1_base_dim_only"]["count"] == 9
    # 3 exact MIs match across A & B (double-tadpole, sunrise corner, 4-prop bubble-bubble): 9 - 3 = 6 unique!
    assert funnel["2_exact_pak_uf"]["count"] == 6
    assert funnel["2_exact_pak_uf"]["duplicates_removed"] == 3
    # In the shared 3-prop sunrise sector, A has {corner, dot_mQ} (2 MIs) while B has {corner, dot_mV} (2 MIs),
    # union is 3 MIs while max single-family count is 2 -> unified dot basis removes 1 IBP dot redundancy (6 -> 5)!
    assert funnel["3_unified_dot_basis"]["count"] == 5
    assert funnel["3_unified_dot_basis"]["extra_ibp_dot_redundancy_removed"] == 1

    # Every mapping must have verified UF edge permutation AND affine unimodular loop-momentum map!
    vc = pool["verification_counters"]
    assert vc["all_uf_permutations_verified"] is True
    assert vc["affine_loop_momentum_maps_found"] == 9

    # Minimal maximal top-sector DAG must cover 100% of sectors!
    assert pool["dag_exact"]["coverage_verified_100pct"] is True
    assert pool["dag_exact"]["minimal_top_sector_count"] <= pool["dag_exact"]["unique_sector_count"]

    # Export unified preferred_masters files and verify Kira syntax
    pref_files = export_unified_preferred_masters_files(
        pool["unified_preferred_masters"], reloaded, tmp_path / "preferred"
    )
    assert set(pref_files) == {"topo_alpha_mQ_mV", "topo_beta_mQ_mV"}
    for p_str in pref_files.values():
        txt = Path(p_str).read_text(encoding="utf-8").strip().splitlines()
        assert len(txt) >= 5


def test_unequal_mass_boson_crossing_and_point_segregation(tmp_path: Path) -> None:
    """Verify crossing detection on unequal final-state masses (e.g. V + S) and point isolation."""
    sp_vs = {
        "p1^2": "0",
        "p2^2": "0",
        "p3^2": "mV^2",
        "(p1+p2-p3)^2": "mS^2",
        "(p1+p2)^2": "s",
        "(p1-p3)^2": "t",
    }
    # Planar t-channel vs u-channel crossed 1-loop boxes with unequal external masses mV != mS
    fam_t = CanonicalFamilySpec(
        family_id="box_vs_tchan",
        loop_momenta=("q1",),
        external_momenta=("p1", "p2", "p3"),
        momentum_conservation={"p4": "p1 + p2 - p3"},
        scalar_product_rules=sp_vs,
        propagators=(
            PropagatorDef("q1", "0"),
            PropagatorDef("q1 - p1", "0"),
            PropagatorDef("q1 - p1 - p2", "0"),
            PropagatorDef("q1 - p3", "mV"),
        ),
        kinematic_point={"s": "62500", "t": "-15000"},
        kinematic_point_group="pt_1",
        masters_by_d0={4: ((1, 1, 1, 1),)},
    )
    fam_u = CanonicalFamilySpec(
        family_id="box_vs_uchan",
        loop_momenta=("q1",),
        external_momenta=("p1", "p2", "p3"),
        momentum_conservation={"p4": "p1 + p2 - p3"},
        scalar_product_rules=sp_vs,
        propagators=(
            PropagatorDef("q1", "0"),
            PropagatorDef("q1 - p2", "0"),
            PropagatorDef("q1 - p1 - p2", "0"),
            PropagatorDef("q1 - p3", "mV"),
        ),
        kinematic_point={"s": "62500", "t": "-15000"},
        kinematic_point_group="pt_1",
        masters_by_d0={4: ((1, 1, 1, 1),)},
    )
    # Same family at a DIFFERENT kinematic point must be segregated into its own pool!
    fam_t_pt2 = CanonicalFamilySpec(
        family_id="box_vs_tchan_pt2",
        loop_momenta=("q1",),
        external_momenta=("p1", "p2", "p3"),
        momentum_conservation={"p4": "p1 + p2 - p3"},
        scalar_product_rules=sp_vs,
        propagators=fam_t.propagators,
        kinematic_point={"s": "90000", "t": "-22000"},
        kinematic_point_group="pt_2",
        masters_by_d0={4: ((1, 1, 1, 1),)},
    )

    bundle = CanonicalFamilyBundle(families=(fam_t, fam_u, fam_t_pt2))
    manifest = deduplicate_canonical_bundle(bundle, base_d0=4, enable_crossing=True)
    # Strictly segregated into 2 kinematic point pools!
    assert len(manifest["point_segregated_pools"]) == 2
    pool_pt1 = [v for k, v in manifest["point_segregated_pools"].items() if k.startswith("pt_1::")][0]
    # Exact (U, F) keeps t-channel and u-channel distinct at fixed (s, t), while crossing unifies them!
    assert pool_pt1["reduction_funnel"]["2_exact_pak_uf"]["count"] == 2
    assert pool_pt1["reduction_funnel"]["4_crossing_symmetry"]["count_without_unified_dots"] == 1


def test_wolfram_card_loader_generic(tmp_path: Path) -> None:
    card = tmp_path / "generic_fam" / "param_card.m"
    card.parent.mkdir(parents=True)
    card.write_text(
        '<|"TopoName" -> FGen1, "LoopMomenta" -> {q1, q2}, "Leg" -> {p1, p2, p3, p4}, '
        '"MomentumConservation" -> {p4 -> p1 + p2 - p3}, '
        '"Kinematics" -> {p1^2 -> 0, p2^2 -> 0, p3^2 -> m1^2, (p1 + p2)^2 -> s, (p1 - p3)^2 -> t}, '
        '"Propagators" -> {q1, q2, q1 - q2}, "Masses" -> {m1, m1, 0}, '
        '"MassValues" -> {m1 -> 5}, "PointBC" -> {s -> 100, t -> -20}, '
        '"Masters" -> {FGen1[1, 1, 0], FGen1[1, 1, 1]}|>\n',
        encoding="utf-8",
    )
    spec = load_family_spec_from_wolfram_card(card, active_dims=(4, 6))
    assert spec.loop_order == 2
    assert spec.propagator_count == 3
    assert len(spec.active_masters(4)) == 2


# ---------------------------------------------------------------------------
# 3. G2-2: Tarasov/Lee Dimensional Shift Engine Unit Tests
# ---------------------------------------------------------------------------
def test_tarasov_raising_terms_and_elevated_d4_config(tmp_path: Path) -> None:
    fam_a, _ = _make_two_loop_family_pair()
    u_terms, all_targets = build_tarasov_raising_terms(fam_a)
    assert len(u_terms) == len(fam_a.active_masters(4))
    # First master (1, 1, 0, ...) is double tadpole U = alpha_1 * alpha_2 -> raises to (2, 2, 0, ...) with coeff 1*1*1 = 1
    assert u_terms[0] == [{"coeff": 1, "raised_indices": [2, 2, 0, 0, 0, 0, 0, 0, 0]}]
    # Third master (2, 1, 1, 0, ...): Pochhammer on nu_1=2 gives factor 2!
    coeffs_m2 = {tuple(t["raised_indices"]): t["coeff"] for t in u_terms[2]}
    assert coeffs_m2[(3, 2, 1, 0, 0, 0, 0, 0, 0)] == 2

    # Negative ISP in Tarasov builder must raise ValueError!
    with pytest.raises(ValueError, match="Negative ISP"):
        build_tarasov_raising_terms(fam_a, master_tuples=[(1, 1, 1, -1, 0, 0, 0, 0, 0)])

    # Elevated D0=4 config for measured k_shift = 3 (matching WS-2A empirical k_shift=3 -> eps_order=9, prec=85)
    elev = compute_elevated_d4_config(
        loop_order=2, target_max_laurent_pow=2, target_precision_goal=70, max_k_shift=3
    )
    assert elev["base_eps_order"] == 9
    assert elev["base_precision_goal"] == 85

    # Stage Kira lowering directory & verify keep_complex_mass_symbol preserves complex mV2 symbolically!
    kira_dir = tmp_path / "kira_lowering"
    staged = stage_kira_lowering_directory(kira_dir, fam_a, all_targets)
    assert staged["complex_symbolic_invariants"] == ["mV2"]
    assert any(f.startswith("-ss=6561") for f in staged["set_flags"])
    assert not any("mV2=" in f for f in staged["set_flags"])

    # Verify RHS closure checker catches extra RHS masters and passes exact closure
    topo = staged["kira_topology"]
    rules_file = tmp_path / "kira_target.m"
    pref = list(fam_a.active_masters(4))
    non_pref = [t for t in all_targets if t not in set(pref)]
    rules_lines = [
        f"{topo}[{','.join(str(x) for x in t)}] -> (d - 3)*{topo}[{','.join(str(x) for x in pref[0])}]"
        for t in non_pref
    ]
    rules_file.write_text("{\n" + ",\n".join(rules_lines) + "\n}\n", encoding="utf-8")
    c_ok = verify_lowering_rules_closure(rules_file, topo, all_targets, pref)
    assert c_ok["closed_onto_exact_pref"] is True

    # Inject rogue extra master -> closure must fail!
    bad_line = f"{topo}[{','.join(str(x) for x in non_pref[0])}] -> {topo}[0,0,0,1,1,0,0,0,0]"
    rules_file.write_text("{\n" + bad_line + "\n}\n", encoding="utf-8")
    c_bad = verify_lowering_rules_closure(rules_file, topo, all_targets, pref)
    assert c_bad["closed_onto_exact_pref"] is False


# ---------------------------------------------------------------------------
# 4. G2-3 & G2-4: AMFlow 2.0 Golden Guardrails, <5ms Resume & Scratch Pruning
# ---------------------------------------------------------------------------
def test_amflow2_golden_guardrails_and_pole_adaptive_precision(tmp_path: Path) -> None:
    # 1. RefineBasis -> True MUST be hard-rejected!
    with pytest.raises(RefineBasisForbiddenError):
        Amflow2GoldenConfig(refine_basis=True)

    # 2. Uncertified SkipReduction -> True MUST be rejected!
    with pytest.raises(UncertifiedSkipReductionError):
        Amflow2GoldenConfig(skip_reduction=True, basis_certified_independent=False)

    # 3. Certified basis auto-promotes SkipReduction -> True & uniform +i0 selects {"Mass", "Propagator"}
    cfg_cert = Amflow2GoldenConfig(basis_certified_independent=True, uniform_virtual_plus_i0=True)
    assert cfg_cert.skip_reduction is True
    assert cfg_cert.refine_basis is False
    assert cfg_cert.desolver == "CPP"
    assert cfg_cert.reduction_mode == "FireFly"
    assert cfg_cert.blackbox_dot == 0
    assert cfg_cert.amf_mode == ("Mass", "Propagator")

    # 4. Kira rule closure basis certification check
    myint = tmp_path / "myintegrals"
    myint.write_text("fam1[1,1,0]\nfam1[2,1,0]\n", encoding="utf-8")
    rfile = tmp_path / "rules.m"
    rfile.write_text("{fam1[2,1,0] -> ((d - 2)/2)*fam1[1,1,0]}\n", encoding="utf-8")
    cert_ok = certify_independent_master_basis([(1, 1, 0)], kira_myintegrals_path=myint, kira_rules_path=rfile)
    assert cert_ok["certified"] is True
    cert_reducible = certify_independent_master_basis(
        [(1, 1, 0), (2, 1, 0)], kira_myintegrals_path=myint, kira_rules_path=rfile
    )
    assert cert_reducible["certified"] is False

    # 5. Pole-adaptive precision & zero-channel skip (AH-6)
    zero_plan = plan_pole_adaptive_precision(loop_order=2, is_zero_channel=True)
    assert zero_plan["skip_zero_channel"] is True
    adapt = plan_pole_adaptive_precision(
        loop_order=2,
        target_verified_digits=50,
        target_amplitude_eps_order=0,
        coeff_min_eps_power=-2,
        k_shift=3,
    )
    assert adapt["max_laurent_pow"] == 5
    assert adapt["eps_order"] == 9
    assert adapt["precision_goal"] == 75

    leg = KinematicTransportLeg(var="s", start=400, end=6561, fixed={"t": -100}, contour_sign=1)
    assert leg.to_dict()["var"] == "s"


def test_sub_5ms_checkpoint_resume_and_scratch_hygiene(tmp_path: Path) -> None:
    fam_a, fam_b = _make_two_loop_family_pair()
    ws_root = tmp_path / "ws"
    run_dir = ws_root / "runs/mock_fam_a"
    for sub in ("cache/sys1/sectormappings", "tmp", "sectormappings", "firefly_saves", "wolfram_userbase", "cpp_evidence"):
        (run_dir / sub).mkdir(parents=True, exist_ok=True)

    # Create transient scratch files + valid C++ evidence + values.wl
    (run_dir / "cache/sys1/sectormappings/big.bin").write_bytes(b"X" * 65536)
    (run_dir / "firefly_saves/ff.bin").write_bytes(b"Y" * 32768)
    (run_dir / "tmp/scratch.txt").write_text("temp", encoding="utf-8")
    (run_dir / "cpp_evidence/cpp_12345.json").write_text(
        '{"backend": "CPP", "link_is_object": true, "process_id": 12345, "attempt_nonce": "test", "timestamp": 100}', encoding="utf-8"
    )
    (run_dir / "stdout.log").write_text("HEP_CPP_LINK_CONFIRMED pid=12345 attempt_nonce=test ts=100\n", encoding="utf-8")
    val_wl = run_dir / "amflow2_values.wl"
    masters_a = fam_a.active_masters(4)
    nid = compute_family_numeric_identity(fam_a, d0=4, ordered_masters=masters_a)
    rules_wl_str = ", ".join(
        f'CanonInt["{fam_a.family_id}", {{{", ".join(str(x) for x in m)}}}] -> 1.25`95 + 0.5`95*eps'
        for m in masters_a
    )
    val_wl.write_text(
        f'<|"d0" -> 4, "family_id" -> "{fam_a.family_id}", "numeric_identity" -> "{nid}", '
        f'"canonical_rules" -> {{{rules_wl_str}}}|>\n',
        encoding="utf-8",
    )

    cpp_ev = verify_strict_cpp_desolver_evidence(run_dir)
    assert cpp_ev["verified"] is True

    prune_rep = prune_amflow_run_scratch(run_dir)
    assert prune_rep["reclaimed_bytes"] >= 98304
    assert not (run_dir / "cache").exists()
    assert not (run_dir / "tmp").exists()
    assert not (run_dir / "sectormappings").exists()
    assert not (run_dir / "firefly_saves").exists()
    assert val_wl.is_file()
    assert (run_dir / "cpp_evidence/cpp_12345.json").is_file()

    # Register voucher and verify < 5 ms lookup + bundle scheduler skip!
    masters_a = fam_a.active_masters(4)
    nid = compute_family_numeric_identity(fam_a, d0=4, ordered_masters=masters_a)
    dedup = deduplicate_canonical_bundle(CanonicalFamilyBundle(families=(fam_a, fam_b)), base_d0=4)
    pool = next(iter(dedup["point_segregated_pools"].values()))
    pt_sig = next(iter(dedup["point_segregated_pools"].keys())).split("::", 1)[-1]
    by_indices_a = {
        tuple(int(x) for x in m["indices"]): m["canonical_mi_id"]
        for m in pool["member_to_canonical_mappings"]
        if m["family_id"] == fam_a.family_id
    }
    cmi_ids_a = [by_indices_a[tuple(m)] for m in masters_a]

    register_completed_family_voucher(
        ws_root,
        run_dir,
        spec=fam_a,
        numeric_identity=nid,
        d0=4,
        ordered_masters=masters_a,
        precision_goal=90,
        eps_order=10,
        max_laurent_pow=6,
        values_wl_path=val_wl,
        job_id="ws2b-mock-job-1",
        canonical_mi_ids=cmi_ids_a,
        point_signature=pt_sig,
    )

    # Warm lookup must finish in < 5.0 ms!
    hit, voucher, elapsed_ms = lookup_completed_family_fast(
        ws_root,
        numeric_identity=nid,
        expected_d0=4,
        expected_ordered_masters=masters_a,
        min_precision_goal=70,
        min_max_laurent_pow=2,
    )
    assert hit is True
    assert voucher is not None
    assert elapsed_ms < 5.0, f"Checkpoint skip took {elapsed_ms:.3f} ms >= 5.0 ms!"

    # Bundle dry-run schedule should automatically skip all 5 unique MIs already covered by fam_a
    # (leaving only the 1 remaining MI of fam_b)!
    sched = schedule_deduplicated_bundle(
        ws_root,
        CanonicalFamilyBundle(families=(fam_a, fam_b)),
        dry_run_plan_only=True,
    )
    assert sched["skipped_unique_mi_count"] == 5
    assert sched["pending_unique_mi_count"] == 1


# ---------------------------------------------------------------------------
# 5. Series Assembler + Theorem 1 & Theorem 2 (320-Digit Verification)
# ---------------------------------------------------------------------------
def test_320digit_series_assembler_theorem1_and_theorem2() -> None:
    th_id = verify_theorem1_and_theorem2_identities(
        loop_order=2, active_d0s=(4, 6, 8), mu_r=Fraction(17, 5), dps=320
    )
    assert th_id["passed"] is True
    assert th_id["theorem2_bridge_exponents_by_d0"] == {"4": 0, "6": 2, "8": 4}
    assert theorem2_mu_bridge_exponent(6, loop_order=2, legacy_dimrem_mu_convention=True) == 2
    assert theorem2_mu_bridge_exponent(8, loop_order=2, legacy_dimrem_mu_convention=True) == 4

    with mp.workdps(340):
        mu_r = mp.mpf(17) / mp.mpf(5)
        mi1 = ("fam_a", (1, 1, 0))
        mi2 = ("fam_b", (1, 1, 1))

        # Raw AMFlow MIs at D4, D6, D8 (starting at eps^-4)
        amf_mis: dict[int, dict[tuple[str, tuple[int, ...]], dict[int, mp.mpc]]] = {}
        canon_mis: dict[int, dict[tuple[str, tuple[int, ...]], dict[int, mp.mpc]]] = {}
        for d0 in (4, 6, 8):
            t1_ser = theorem1_canonical_measure_series(d0, loop_order=2, max_eps_order=8, dps=340)
            raw_1 = {-4: mp.mpc(d0, 1) / 7, -3: mp.mpc(-3, d0) / 11, -2: mp.pi / d0, -1: mp.mpc(2, -5), 0: mp.mpf(13) / 17}
            raw_2 = {-4: mp.mpc(0, 0), -3: mp.mpc(1, 2) / d0, -2: mp.mpc(-7, 3) / 5, -1: mp.pi * 2, 0: mp.mpc(-11, 4) / 9}
            amf_mis[d0] = {mi1: raw_1, mi2: raw_2}
            canon_mis[d0] = {}
            for mk, r_map in amf_mis[d0].items():
                c_conv: dict[int, mp.mpc] = {}
                for p_out in range(-4, 3):
                    c_conv[p_out] = sum(r_map[pa] * t1_ser[p_out - pa] for pa in r_map if (p_out - pa) in t1_ser)
                canon_mis[d0][mk] = c_conv

        # Canonical coefficients vs legacy (1/(pi*mu))^((D0-4)/2 * L) coefficients
        coeffs_canon: dict[int, dict[tuple[str, tuple[int, ...]], dict[int, mp.mpc]]] = {}
        coeffs_legacy: dict[int, dict[tuple[str, tuple[int, ...]], dict[int, mp.mpc]]] = {}
        for d0 in (4, 6, 8):
            m_pow = d0 - 4
            c1 = {0: mp.mpc(5, -2) / d0, 1: mp.mpc(3, 7) / 13}
            c2 = {-1: mp.mpc(1, -1) / (d0 + 1), 0: mp.mpc(11, 2) / 19}
            coeffs_canon[d0] = {mi1: c1, mi2: c2}
            coeffs_legacy[d0] = {
                mi1: {p: v / mp.power(mu_r, m_pow) for p, v in c1.items()},
                mi2: {p: v / mp.power(mu_r, m_pow) for p, v in c2.items()},
            }

        # Assemble from raw AMFlow measure (Theorem 1) vs canonical bare measure
        asm_from_amf = assemble_laurent_channels_python(
            coeffs_canon, amf_mis, loop_order=2, mu_r=mu_r, mi_measure="amflow_raw", working_dps=320
        )
        asm_from_canon = assemble_laurent_channels_python(
            coeffs_canon, canon_mis, loop_order=2, mu_r=mu_r, mi_measure="canonical_bare", working_dps=320
        )
        # Assemble legacy coefficients WITH Theorem 2 mu_R^(D0 - 4) bridge
        asm_legacy_bridged = assemble_laurent_channels_python(
            coeffs_legacy,
            canon_mis,
            loop_order=2,
            mu_r=mu_r,
            legacy_dimrem_mu_convention=True,
            mi_measure="canonical_bare",
            working_dps=320,
        )
        # Negative check: omitting Theorem 2 bridge at mu_R = 17/5 MUST disagree!
        asm_legacy_unbridged = assemble_laurent_channels_python(
            coeffs_legacy,
            canon_mis,
            loop_order=2,
            mu_r=mu_r,
            legacy_dimrem_mu_convention=False,
            mi_measure="canonical_bare",
            working_dps=320,
        )

        for pw in (-4, -3, -2, -1, 0):
            s_amf = asm_from_amf["total_laurent_series"][str(pw)]
            s_can = asm_from_canon["total_laurent_series"][str(pw)]
            s_leg = asm_legacy_bridged["total_laurent_series"][str(pw)]
            assert compute_unchopped_matched_digits(s_amf, s_can) == 70.0
            assert compute_unchopped_matched_digits(s_leg, s_can) == 70.0

        bad_dig = min(
            compute_unchopped_matched_digits(
                asm_legacy_unbridged["total_laurent_series"][str(pw)],
                asm_from_canon["total_laurent_series"][str(pw)],
            )
            for pw in (-4, -3, -2, -1, 0)
        )
        assert bad_dig < 2.0


# ---------------------------------------------------------------------------
# 6. G2-NC: Mandatory Negative Controls (NC-2A, NC-2B, NC-2C, NC-2D)
# ---------------------------------------------------------------------------
def test_g2_nc_all_mandatory_negative_controls() -> None:
    fam_a, _ = _make_two_loop_family_pair()
    masters = list(fam_a.active_masters(4))
    nid_d4 = compute_family_numeric_identity(fam_a, d0=4, ordered_masters=masters)
    valid_voucher = {
        "passed": True,
        "d0": 4,
        "ordered_masters": [list(m) for m in masters],
        "numeric_identity": nid_d4,
        "precision_goal": 70,
        "max_laurent_pow": 2,
    }
    assert verify_numeric_identity_voucher(
        valid_voucher,
        expected_numeric_identity=nid_d4,
        expected_d0=4,
        expected_ordered_masters=masters,
    )["verified"] is True

    # NC-2A: Swapping two master integrals without permuting coefficients/voucher MUST trigger red light!
    swapped_masters = list(masters)
    swapped_masters[1], swapped_masters[4] = swapped_masters[4], swapped_masters[1]
    nid_swapped = compute_family_numeric_identity(fam_a, d0=4, ordered_masters=swapped_masters)
    assert nid_swapped != nid_d4
    with pytest.raises(NumericIdentityMismatchError, match="NC-2A"):
        verify_numeric_identity_voucher(
            valid_voucher,
            expected_numeric_identity=nid_swapped,
            expected_d0=4,
            expected_ordered_masters=swapped_masters,
        )

    # NC-2B: Supplying D0=6 voucher disguised under expected D0=4 MUST trigger red light!
    nid_d6 = compute_family_numeric_identity(fam_a, d0=6, ordered_masters=masters)
    assert nid_d6 != nid_d4
    fake_d6_voucher = {**valid_voucher, "d0": 6, "numeric_identity": nid_d6}
    with pytest.raises(NumericIdentityMismatchError, match="NC-2B"):
        verify_numeric_identity_voucher(
            fake_d6_voucher,
            expected_numeric_identity=nid_d4,
            expected_d0=4,
            expected_ordered_masters=masters,
        )

    # NC-2C: Force-merging isomorphic topologies with different active masses MUST be refused!
    props_alt_mass = list(fam_a.propagators)
    props_alt_mass[1] = PropagatorDef("q2", "mS")
    props_alt_mass[6] = PropagatorDef("q2 - p1 - p2", "mS")
    fam_diff_mass = CanonicalFamilySpec(
        family_id="topo_alpha_mQ_mS",
        loop_momenta=fam_a.loop_momenta,
        external_momenta=fam_a.external_momenta,
        momentum_conservation=fam_a.momentum_conservation,
        scalar_product_rules=fam_a.scalar_product_rules,
        propagators=tuple(props_alt_mass),
        kinematic_point=fam_a.kinematic_point,
    )
    ctx_orig = precompile_family_context(fam_a)
    ctx_diff = precompile_family_context(fam_diff_mass)
    for idx_tup in masters:
        c_orig = classify_integral_in_family(ctx_orig, idx_tup)
        c_diff = classify_integral_in_family(ctx_diff, idx_tup)
        assert c_orig["canon_exact"] != c_diff["canon_exact"]
        assert c_orig["canon_cross"] != c_diff["canon_cross"]
        assert c_orig["sec_exact"] != c_diff["sec_exact"]

    # NC-2D: Same (U, F) denominators with distinct negative ISP numerators MUST NOT collapse!
    isp_a = classify_integral_in_family(ctx_orig, (1, 1, 1, -1, 0, 1, 1, 1, 0))
    isp_b = classify_integral_in_family(ctx_orig, (1, 1, 1, 0, -1, 1, 1, 1, 0))
    dot_c = classify_integral_in_family(ctx_orig, (1, 1, 1, 0, 0, 1, 1, 1, 0))
    assert isp_a["sec_exact"] == isp_b["sec_exact"] == dot_c["sec_exact"]
    assert isp_a["kind"] == "has_isp" and isp_b["kind"] == "has_isp" and dot_c["kind"] == "dot_only"
    assert len({isp_a["canon_exact_id"], isp_b["canon_exact_id"], dot_c["canon_exact_id"]}) == 3

    assert run_dedup_safeguard_self_tests() == {
        "isp_non_collapse_passed": True,
        "different_mass_non_collapse_passed": True,
    }


def test_ws2b_live_gate_ledgers_all_green() -> None:
    """Verify all five WS-2B gate evidence ledgers (`G2-1..G2-4` & `G2-NC`) are green."""
    import json

    research_dir = REPO_ROOT / "research"
    expected_ledgers = {
        "ws2b_g2_1_pak_dedup_manifest.json": "G2-1",
        "ws2b_g2_2_tarasov_dshift_validation.json": "G2-2",
        "ws2b_g2_3_amflow2_cpp_and_assembly.json": "G2-3",
        "ws2b_g2_4_resume_and_guard.json": "G2-4",
        "ws2b_g2_nc_negative_controls.json": "G2-NC",
    }
    for fname, gate_id in expected_ledgers.items():
        fpath = research_dir / fname
        assert fpath.is_file(), f"Missing WS-2B gate ledger: {fpath}"
        doc = json.loads(fpath.read_text(encoding="utf-8"))
        assert doc.get("gate") == gate_id
        assert doc.get("passed") is True, f"Gate {gate_id} did not pass in {fname}"

