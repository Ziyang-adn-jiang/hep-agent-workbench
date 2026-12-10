"""Stage II Track B (`speedup-b`) regression and speedup verification suite.

Covers:
1. Process-agnostic K_{3,3} 2-loop graph non-planarity detection (`is_nonplanar_propagator_set`)
   including subdivided-theta, scaled-ray, repeated-shift, and GL(2,Z)-shift edge cases.
2. Subsector-aware light-host, planar-first scheduling & deduplication speedup, preserving
   100% cache hits on warm MI pools, bit-for-bit `MI_` / `NumericIdentity` conservation, and
   strict OS-vs-CMS / trailing-'2' mass namespace segregation.
3. Twin-quotiented `pak_canonicalize_uf` (`m=8`, `|Aut|=40,320`) & multi-call DAG pinching cache.
4. Cache-aware Kira `integral_ordering: 5` dotless basis selection, `expand_pinched_sector_corners`,
   `build_cache_aware_preferred_masters`, `cap_dots` seed capping, and closure-loop preservation.
"""
from __future__ import annotations

from dataclasses import replace
from fractions import Fraction
import hashlib
import json
from pathlib import Path
import shutil
import time

import pytest
import yaml

from hep_agent.amflow2_scheduler import schedule_deduplicated_bundle
from hep_agent.integral_dedup import (
    _CANONICAL_DIGEST_CACHE,
    _PRECOMPILED_PHYSICS_CACHE,
    CanonicalFamilyBundle,
    CanonicalFamilySpec,
    PropagatorDef,
    build_unified_preferred_masters,
    compute_mi_point_signature,
    compute_symanzik_polynomials,
    deduplicate_canonical_bundle,
    find_affine_loop_momentum_map,
    is_nonplanar_propagator_set,
    pak_canonicalize_uf,
    precompile_family_context,
    solve_external_dot_products,
)
from hep_agent.kira_minimizer import (
    KiraIntegral,
    build_cache_aware_preferred_masters,
    expand_pinched_sector_corners,
    optimize_kira_family_dir,
    parse_kira_integrals,
    rank_preferred_masters,
    run_minimal_closure_loop,
)
from hep_agent.two_loop_pipeline import run_ws3_static_audit


def _make_4pt_kinematics() -> tuple[tuple[str, ...], dict[str, str], dict[str, str], dict[str, str]]:
    ext = ("p1", "p2", "p3")
    cons = {"p4": "p1 + p2 - p3"}
    sp_rules = {
        "p1^2": "0",
        "p2^2": "0",
        "p3^2": "mb^2",
        "(p1 + p2)^2": "s",
        "(p1 - p3)^2": "t",
        "(p2 - p3)^2": "2*mb^2 - s - t",
    }
    pt = {"s": "100", "t": "-30"}
    return ext, cons, sp_rules, pt


def _parse_spec_props(spec: CanonicalFamilySpec):
    ctx = precompile_family_context(spec)
    return ctx.parsed_props, ctx.is_nonplanar


def test_k33_planarity_detector_process_agnostic_and_counterexamples() -> None:
    ext, cons, sp_rules, pt = _make_4pt_kinematics()
    mv = {"mb": "5", "mw": "80", "mt": "173"}

    # 1. Planar double-box: central rung q1 - q2 has only 1 propagator on ray (1, -1)
    planar_box = CanonicalFamilySpec(
        family_id="fam_planar_dbox",
        kira_topology="famPlanarDbox",
        loop_momenta=("q1", "q2"),
        external_momenta=ext,
        momentum_conservation=cons,
        scalar_product_rules=sp_rules,
        propagators=(
            PropagatorDef("q1", "mb"),
            PropagatorDef("q1 + p1", "0"),
            PropagatorDef("q1 + p1 + p2", "mb"),
            PropagatorDef("q2", "mw"),
            PropagatorDef("q2 - p3", "0"),
            PropagatorDef("q2 - p1 - p2", "mw"),
            PropagatorDef("q1 - q2", "mt"),
            PropagatorDef("q1 - p3", "0"),
            PropagatorDef("q2 + p1", "0"),
        ),
        masters_by_d0={4: ((1, 1, 1, 1, 1, 1, 1, 0, 0),)},
        kinematic_point=pt,
        mass_values=mv,
    )
    # Wait: planar_box above has 4 propagators on q1 (0,1,2,7) and 4 on q2 (3,4,5,8), 1 on q1-q2 (6) -> planar!
    _, is_np_planar = _parse_spec_props(planar_box)
    assert is_np_planar is False

    # 2. Non-planar crossed double-box (K_{3,3}): >= 2 distinct shifts on each of q1, q2, q1-q2 with rank-2 jump
    #    Vertex 1: (u1, u2, u3) = (0, 0, 0) -> 0 - 0 - 0 = 0
    #    Vertex 2: (u1, u2, u3) = (p1+p2, p3, p1+p2-p3) -> (p1+p2) - p3 - (p1+p2-p3) = 0
    nonplanar_xbox = CanonicalFamilySpec(
        family_id="fam_nonplanar_xbox",
        kira_topology="famNonplanarXbox",
        loop_momenta=("q1", "q2"),
        external_momenta=ext,
        momentum_conservation=cons,
        scalar_product_rules=sp_rules,
        propagators=(
            PropagatorDef("q1", "mb"),
            PropagatorDef("q1 + p1", "0"),
            PropagatorDef("q1 + p1 + p2", "mb"),
            PropagatorDef("q2", "mw"),
            PropagatorDef("q2 + p3", "0"),
            PropagatorDef("q1 - q2", "mt"),
            PropagatorDef("q1 - q2 + p1 + p2 - p3", "mt"),
            PropagatorDef("q2 + p1", "0"),
            PropagatorDef("q1 - p3", "0"),
        ),
        masters_by_d0={4: ((1, 1, 1, 1, 1, 1, 1, 0, 0),)},
        kinematic_point=pt,
        mass_values=mv,
    )
    _, is_np_xbox = _parse_spec_props(nonplanar_xbox)
    assert is_np_xbox is True

    # 3. Unimodular GL(2, Z) + external shift invariance on K_{3,3}: q1 -> q1 + 2*q2 + p1, q2 -> q1 + q2 - p3
    #    Then q1 - q2 -> q2 + p1 + p3
    nonplanar_shifted = CanonicalFamilySpec(
        family_id="fam_nonplanar_shifted",
        kira_topology="famNonplanarShifted",
        loop_momenta=("q1", "q2"),
        external_momenta=ext,
        momentum_conservation=cons,
        scalar_product_rules=sp_rules,
        propagators=(
            PropagatorDef("q1 + 2*q2 + p1", "mb"),
            PropagatorDef("q1 + 2*q2 + 2*p1", "0"),
            PropagatorDef("q1 + 2*q2 + 2*p1 + p2", "mb"),
            PropagatorDef("q1 + q2 - p3", "mw"),
            PropagatorDef("q1 + q2", "0"),
            PropagatorDef("q2 + p1 + p3", "mt"),
            PropagatorDef("q2 + 2*p1 + p2", "mt"),
        ),
        masters_by_d0={4: ((1, 1, 1, 1, 1, 1, 1),)},
        kinematic_point=pt,
        mass_values=mv,
    )
    _, is_np_shifted = _parse_spec_props(nonplanar_shifted)
    assert is_np_shifted is True

    # 4. Codex counterexample A: 2-point / single-momentum subdivided planar theta (2, 2, 2) -> MUST be planar!
    subdivided_theta = [
        ((Fraction(1), Fraction(0)), (Fraction(0), Fraction(0), Fraction(0)), "0", 1),
        ((Fraction(1), Fraction(0)), (Fraction(1), Fraction(0), Fraction(0)), "0", 1),
        ((Fraction(0), Fraction(1)), (Fraction(0), Fraction(0), Fraction(0)), "0", 1),
        ((Fraction(0), Fraction(1)), (Fraction(1), Fraction(0), Fraction(0)), "0", 1),
        ((Fraction(1), Fraction(-1)), (Fraction(0), Fraction(0), Fraction(0)), "0", 1),
        ((Fraction(1), Fraction(-1)), (Fraction(1), Fraction(0), Fraction(0)), "0", 1),
    ]
    assert is_nonplanar_propagator_set(subdivided_theta, 2) is False

    # 5. Codex counterexample B: scaled collinear ray 2*(q1 - q2) on planar rung -> MUST be planar!
    scaled_ray_planar = [
        ((Fraction(1), Fraction(0)), (Fraction(0), Fraction(0), Fraction(0)), "0", 1),
        ((Fraction(1), Fraction(0)), (Fraction(1), Fraction(0), Fraction(0)), "0", 1),
        ((Fraction(0), Fraction(1)), (Fraction(0), Fraction(0), Fraction(0)), "0", 1),
        ((Fraction(0), Fraction(1)), (Fraction(0), Fraction(1), Fraction(0)), "0", 1),
        ((Fraction(1), Fraction(-1)), (Fraction(0), Fraction(0), Fraction(0)), "0", 1),
        ((Fraction(2), Fraction(-2)), (Fraction(0), Fraction(0), Fraction(0)), "0", 1),
    ]
    assert is_nonplanar_propagator_set(scaled_ray_planar, 2) is False

    # 6. Non-planar 3-point form factor (rank-2 external shift space on 2 independent external momenta) -> True!
    np_3pt = [
        ((Fraction(1), Fraction(0)), (Fraction(0), Fraction(0)), "0", 1),
        ((Fraction(1), Fraction(0)), (Fraction(1), Fraction(0)), "0", 1),
        ((Fraction(0), Fraction(1)), (Fraction(0), Fraction(0)), "0", 1),
        ((Fraction(0), Fraction(1)), (Fraction(0), Fraction(1)), "0", 1),
        ((Fraction(1), Fraction(-1)), (Fraction(0), Fraction(0)), "0", 1),
        ((Fraction(1), Fraction(-1)), (Fraction(1), Fraction(-1)), "0", 1),
    ]
    assert is_nonplanar_propagator_set(np_3pt, 2) is True


def test_subsector_light_host_planar_first_scheduling_and_warm_cache_invariants(tmp_path: Path) -> None:
    ext, cons, sp_rules, pt = _make_4pt_kinematics()
    mv = {"mb": "5", "mw": "80", "mt": "173"}

    # Shared 3-propagator 1-mass (mb) sunrise subsector {q1 (mb), q2 (0), q1 - q2 + p1 (0)}
    # and shared 4-propagator 2-mass (mb, mw) subsector {q1 (mb), q2 (mw), q1 - q2 + p1 (0), q1 + p1 + p2 (0)}
    # embedded inside:
    #   1) A_heavy: 3-mass (mb, mw, mt) nonplanar K_{3,3} family (listed FIRST in bundle!)
    #   2) B_mid_np: 2-mass (mb, mw) nonplanar K_{3,3} family
    #   3) C_mid_pl: 2-mass (mb, mw) planar family
    #   4) D_light_pl: 1-mass (mb) planar family
    a_heavy = CanonicalFamilySpec(
        family_id="A3_heavy_np",
        kira_topology="A3HeavyNp",
        loop_momenta=("q1", "q2"),
        external_momenta=ext,
        momentum_conservation=cons,
        scalar_product_rules=sp_rules,
        propagators=(
            PropagatorDef("q1", "mb"),
            PropagatorDef("q2", "mw"),
            PropagatorDef("q1 - q2", "0"),
            PropagatorDef("q1 + p1 + p2", "0"),
            PropagatorDef("q2 + p3", "0"),
            PropagatorDef("q1 - q2 + p1 + p2 - p3", "mt"),
            PropagatorDef("q2", "0"),
            PropagatorDef("q1 - q2 + p1", "0"),
        ),
        masters_by_d0={
            4: (
                (1, 0, 0, 0, 0, 0, 1, 1),  # shared 1m sunrise {q1(mb), q2(0), q1-q2+p1(0)}
                (1, 1, 0, 1, 0, 0, 0, 1),  # shared 2m subsector {q1(mb), q2(mw), q1+p1+p2(0), q1-q2+p1(0)}
                (1, 1, 1, 1, 1, 1, 0, 0),  # genuine 3m nonplanar K_{3,3} 6-prop top master
            )
        },
        kinematic_point=pt,
        kinematic_point_group="pt_synth",
        mass_values=mv,
    )
    b_mid_np = CanonicalFamilySpec(
        family_id="B2_mid_np",
        kira_topology="B2MidNp",
        loop_momenta=("q1", "q2"),
        external_momenta=ext,
        momentum_conservation=cons,
        scalar_product_rules=sp_rules,
        propagators=(
            PropagatorDef("q1", "mb"),
            PropagatorDef("q2", "mw"),
            PropagatorDef("q1 - q2", "0"),
            PropagatorDef("q1 + p1 + p2", "0"),
            PropagatorDef("q2 + p3", "0"),
            PropagatorDef("q1 - q2 + p1 + p2 - p3", "mw"),
            PropagatorDef("q1 - q2 + p1", "0"),
        ),
        masters_by_d0={
            4: (
                (1, 1, 0, 1, 0, 0, 1),  # shared 2m subsector
            )
        },
        kinematic_point=pt,
        kinematic_point_group="pt_synth",
        mass_values={"mb": "5", "mw": "80"},
    )
    c_mid_pl = CanonicalFamilySpec(
        family_id="C2_mid_planar",
        kira_topology="C2MidPlanar",
        loop_momenta=("q1", "q2"),
        external_momenta=ext,
        momentum_conservation=cons,
        scalar_product_rules=sp_rules,
        propagators=(
            PropagatorDef("q1", "mb"),
            PropagatorDef("q2", "mw"),
            PropagatorDef("q1 - q2 + p1", "0"),
            PropagatorDef("q1 + p1 + p2", "0"),
            PropagatorDef("q2 + p1", "0"),
        ),
        masters_by_d0={
            4: (
                (1, 1, 1, 1, 0),  # shared 2m subsector -> MUST route here (2m planar)!
            )
        },
        kinematic_point=pt,
        kinematic_point_group="pt_synth",
        mass_values={"mb": "5", "mw": "80"},
    )
    d_light_pl = CanonicalFamilySpec(
        family_id="D1_light_planar",
        kira_topology="D1LightPlanar",
        loop_momenta=("q1", "q2"),
        external_momenta=ext,
        momentum_conservation=cons,
        scalar_product_rules=sp_rules,
        propagators=(
            PropagatorDef("q1", "mb"),
            PropagatorDef("q2", "0"),
            PropagatorDef("q1 - q2 + p1", "0"),
            PropagatorDef("q1 + p1", "0"),
        ),
        masters_by_d0={
            4: (
                (1, 1, 1, 0),  # shared 1m sunrise -> MUST route here (1m planar)!
            )
        },
        kinematic_point=pt,
        kinematic_point_group="pt_synth",
        mass_values={"mb": "5"},
    )

    bundle = CanonicalFamilyBundle(families=(a_heavy, b_mid_np, c_mid_pl, d_light_pl))
    ws = tmp_path / "ws_sched"
    (ws / "runtime").mkdir(parents=True)

    # 1. Cold schedule: shared subsectors MUST peel off A3_heavy_np onto D1_light_planar & C2_mid_planar!
    cold_plan = schedule_deduplicated_bundle(ws, bundle, dry_run_plan_only=True)
    assert cold_plan["pending_unique_mi_count"] == 3
    assert cold_plan["skipped_unique_mi_count"] == 0
    batches_by_fam = {
        b["family_id"]: b["pending_mi_count"]
        for b in cold_plan["family_batches"]
        if b["pending_mi_count"] > 0
    }
    assert batches_by_fam == {
        "D1_light_planar": 1,
        "C2_mid_planar": 1,
        "A3_heavy_np": 1,
    }

    # 2. Warm pool index: even if cached entries were originally evaluated in A3_heavy_np,
    #    100% cache hit (`0` pending) is preserved because cache keys use canonical MI + mi_point_signature!
    dedup = deduplicate_canonical_bundle(bundle)
    pool = next(iter(dedup["point_segregated_pools"].values()))
    ctx_heavy = precompile_family_context(a_heavy)
    from hep_agent.amflow2_scheduler import compute_family_numeric_identity
    from hep_agent.integral_dedup import classify_integral_in_family

    heavy_masters = list(a_heavy.masters_by_d0[4])
    nid_heavy = compute_family_numeric_identity(a_heavy, d0=4, ordered_masters=heavy_masters)
    canon_rules_wl = ", ".join(
        f'CanonInt["A3_heavy_np", {{{",".join(str(x) for x in m_tup)}}}] -> 1*eps^-2 + 2*eps^-1 + 3'
        for m_tup in heavy_masters
    )
    wl_path = ws / "runtime/mock_heavy_values.wl"
    wl_bytes = (
        f'<|"family_id" -> "A3_heavy_np", "d0" -> 4, "numeric_identity" -> "{nid_heavy}", '
        f'"canonical_rules" -> {{{canon_rules_wl}}}|>\n'
    ).encode("utf-8")
    wl_path.write_bytes(wl_bytes)
    wl_sha = hashlib.sha256(wl_bytes).hexdigest()

    by_cmi = {}
    for m_tup in heavy_masters:
        cls_it = classify_integral_in_family(ctx_heavy, m_tup, d0=4)
        mi_sig = compute_mi_point_signature(ctx_heavy, cls_it)
        ck = f"{mi_sig}::D4::{cls_it['canon_exact_id']}"
        by_cmi[ck] = {
            "records": [
                {
                    "identity_version": 2,
                    "precision_goal": 160,
                    "max_laurent_pow": 8,
                    "values_wl_path": "runtime/mock_heavy_values.wl",
                    "values_wl_sha256": wl_sha,
                    "numeric_identity": nid_heavy,
                    "source_family_id": "A3_heavy_np",
                    "source_master_indices": list(m_tup),
                }
            ]
        }
    (ws / "runtime/ws2_mi_pool_index.json").write_text(
        json.dumps(
            {
                "schema": 1,
                "index_format_version": 2,
                "by_numeric_identity": {
                    nid_heavy: {
                        "records": [
                            {
                                "identity_version": 2,
                                "kinematic_point_group": "pt_synth",
                                "precision_goal": 160,
                                "max_laurent_pow": 8,
                                "values_wl_path": "runtime/mock_heavy_values.wl",
                                "values_wl_sha256": wl_sha,
                                "numeric_identity": nid_heavy,
                                "family_id": "A3_heavy_np",
                            }
                        ]
                    }
                },
                "pending_legacy_by_numeric_identity": {},
                "by_canonical_mi": by_cmi,
            }
        ),
        encoding="utf-8",
    )

    warm_plan = schedule_deduplicated_bundle(ws, bundle, dry_run_plan_only=True)
    assert warm_plan["skipped_unique_mi_count"] == 3
    assert warm_plan["pending_unique_mi_count"] == 0
    assert [b for b in warm_plan["family_batches"] if b["pending_mi_count"] > 0] == []

    # 3. OS vs CMS segregation guard: switching to real_on_shell preserves topological MI_ IDs
    #    bit-for-bit while strictly segregating point signatures (0 cross-scheme false hits)!
    os_bundle = CanonicalFamilyBundle(
        families=tuple(replace(f, mass_scheme="real_on_shell") for f in bundle.families)
    )
    os_dedup = deduplicate_canonical_bundle(os_bundle)
    os_pool = next(iter(os_dedup["point_segregated_pools"].values()))
    assert [c["canonical_mi_id"] for c in os_pool["unique_master_classes"]] == [
        c["canonical_mi_id"] for c in pool["unique_master_classes"]
    ]
    os_plan = schedule_deduplicated_bundle(ws, os_bundle, dry_run_plan_only=True)
    assert os_plan["skipped_unique_mi_count"] == 0
    assert os_plan["pending_unique_mi_count"] == 3


def test_pak_twin_quotient_m8_speed_and_exactness_and_multi_call_dag_cache() -> None:
    dots = solve_external_dot_products(("p1",), {"p1^2": "s"}, {})
    # 8-edge symmetric equal-mass sunrise: |Aut| == 8! == 40,320
    props_m8 = [
        ((Fraction(1), Fraction(0)), (Fraction(0),), "mb", 1, 1),
        ((Fraction(1), Fraction(0)), (Fraction(0),), "mb", 1, 1),
        ((Fraction(1), Fraction(0)), (Fraction(0),), "mb", 1, 1),
        ((Fraction(0), Fraction(1)), (Fraction(0),), "mb", 1, 1),
        ((Fraction(0), Fraction(1)), (Fraction(0),), "mb", 1, 1),
        ((Fraction(0), Fraction(1)), (Fraction(0),), "mb", 1, 1),
        ((Fraction(1), Fraction(-1)), (Fraction(1),), "mb", 1, 1),
        ((Fraction(1), Fraction(-1)), (Fraction(1),), "mb", 1, 2),
    ]
    u8, f8, p8 = compute_symanzik_polynomials(props_m8, 2, dots)
    t0 = time.perf_counter()
    res8 = pak_canonicalize_uf(u8, f8, p8)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    assert elapsed_ms < 50.0
    assert res8.uf_permutation_verified is True
    # 3! * 3! * 1! * 1! * 2 (q1 <-> q2 swap) = 72
    assert res8.automorphism_count == 72

    # Permute input edges arbitrarily and verify bit-for-bit identical canonical_form
    perm_order = [7, 4, 1, 6, 3, 0, 5, 2]
    props_perm = [props_m8[i] for i in perm_order]
    u_p, f_p, p_p = compute_symanzik_polynomials(props_perm, 2, dots)
    res_p = pak_canonicalize_uf(u_p, f_p, p_p)
    assert res_p.canonical_form == res8.canonical_form
    assert res_p.automorphism_count == res8.automorphism_count

    # Verify multi-call DAG pinching cache soundness when a second call introduces a new intermediate subsector
    _PRECOMPILED_PHYSICS_CACHE.clear()
    _CANONICAL_DIGEST_CACHE.clear()
    spec_small = CanonicalFamilySpec(
        family_id="fam_dag_test",
        kira_topology="famDagTest",
        loop_momenta=("q1", "q2"),
        external_momenta=("p1",),
        momentum_conservation={},
        scalar_product_rules={"p1^2": "s"},
        propagators=(
            PropagatorDef("q1", "mb"),
            PropagatorDef("q2", "mb"),
            PropagatorDef("q1 - q2 + p1", "mb"),
            PropagatorDef("q1 + p1", "0"),
            PropagatorDef("q2 - p1", "0"),
        ),
        masters_by_d0={4: ((1, 1, 1, 0, 0), (1, 1, 1, 1, 1))},
        kinematic_point={"s": "10"},
        mass_values={"mb": "1"},
    )
    d1 = deduplicate_canonical_bundle(CanonicalFamilyBundle(families=(spec_small,)))
    p1 = next(iter(d1["point_segregated_pools"].values()))
    assert p1["dag_exact"]["minimal_top_sector_count"] == 1

    # Second call reuses _PRECOMPILED_PHYSICS_CACHE for same physics but adds intermediate 4-prop sector
    spec_larger = replace(
        spec_small,
        masters_by_d0={4: ((1, 1, 1, 0, 0), (1, 1, 1, 1, 0), (1, 1, 1, 1, 1))},
    )
    d2 = deduplicate_canonical_bundle(CanonicalFamilyBundle(families=(spec_larger,)))
    p2 = next(iter(d2["point_segregated_pools"].values()))
    assert p2["dag_exact"]["unique_sector_count"] == 3
    assert p2["dag_exact"]["minimal_top_sector_count"] == 1
    assert p2["dag_exact"]["top_sectors"][0]["covered_subsector_count"] == 2


def test_cramer_pivot_affine_loop_momentum_map_matches_unimodular_transforms() -> None:
    dots = solve_external_dot_products(("p1", "p2"), {"p1^2": "0", "p2^2": "0", "(p1 + p2)^2": "s"}, {})
    dst_props = [
        ((Fraction(1), Fraction(0)), (Fraction(0), Fraction(0)), "mb", 1),
        ((Fraction(0), Fraction(1)), (Fraction(0), Fraction(0)), "mw", 1),
        ((Fraction(1), Fraction(-1)), (Fraction(1), Fraction(0)), "0", 1),
        ((Fraction(1), Fraction(0)), (Fraction(1), Fraction(1)), "mb", 1),
    ]
    # Apply q1_src = q1_dst - q2_dst + p1, q2_src = q2_dst - p2 -> G = [[1, -1], [0, 1]] (det = 1)
    # Inverse: q1_dst = q1_src + q2_src - p1 + p2, q2_dst = q2_src + p2
    src_props = [
        ((Fraction(1), Fraction(1)), (Fraction(-1), Fraction(1)), "mb", 1),
        ((Fraction(0), Fraction(1)), (Fraction(0), Fraction(1)), "mw", 1),
        ((Fraction(-1), Fraction(0)), (Fraction(0), Fraction(0)), "0", 1),
        ((Fraction(1), Fraction(1)), (Fraction(0), Fraction(2)), "mb", 1),
    ]
    amap = find_affine_loop_momentum_map(src_props, dst_props, 2, 2, dots)
    assert amap is not None
    assert amap["jacobian_abs"] == 1
    assert amap["verified_all_active_propagators"] is True


def _write_synthetic_kira_family(fdir: Path, topo: str = "TBOX") -> Path:
    (fdir / "config").mkdir(parents=True, exist_ok=True)
    (fdir / "config/integralfamilies.yaml").write_text(
        f"""integralfamilies:
  - name: "{topo}"
    loop_momenta: [q1, q2]
    top_level_sectors: [31]
    propagators:
      - ["q1", "mb^2"]
      - ["q2", "mb^2"]
      - ["q1 - q2 + p1", 0]
      - ["q1 + p1 + p2", 0]
      - ["q2 - p1", 0]
""",
        encoding="utf-8",
    )
    (fdir / "config/kinematics.yaml").write_text(
        """kinematics:
  incoming_momenta: [p1, p2]
  outgoing_momenta: [p3, p4]
  momentum_conservation: [p4, "p1 + p2 - p3"]
  kinematic_invariants:
    - [s, 2]
    - [mb, 1]
  scalarproduct_rules:
    - [[p1, p1], 0]
    - [[p2, p2], 0]
    - [[p1, p2], "s/2"]
""",
        encoding="utf-8",
    )
    (fdir / "myintegrals").write_text(
        f"{topo}[1,1,1,2,-1]\n{topo}[1,1,1,0,0]\n",
        encoding="utf-8",
    )
    (fdir / "jobs.yaml").write_text(
        f"""jobs:
  - reduce_sectors:
      reduce:
        - {{topologies: [{topo}], sectors: [31], r: 6, s: 2}}
      select_integrals:
        select_mandatory_list:
          - [{topo}, myintegrals]
      run_symmetries: true
      run_initiate: true
      run_triangular: true
      run_back_substitution: true
""",
        encoding="utf-8",
    )
    return fdir


def test_cache_aware_kira_ordering5_pinched_corners_and_family_optimizer(tmp_path: Path) -> None:
    targets = parse_kira_integrals("TBOX[1,1,1,2,-1]\n")
    # Sector of TBOX[1,1,1,2,-1] is b11110 = 15 (4 active propagators -> 2^4 - 1 = 15 non-zero pinched subsectors)
    corners = expand_pinched_sector_corners("TBOX", targets)
    assert len(corners) == 15
    assert all(c.dots == 0 and c.s == 0 for c in corners)
    assert [c.t for c in corners] == sorted(c.t for c in corners)

    # Cache-aware preferred_masters with 1 pinned cached dotted master on sector 7 (b11100)
    # and uncached sector 15 (b11110):
    pinned = ["TBOX[2,1,1,0,0]"]
    cands = build_cache_aware_preferred_masters(
        "TBOX",
        targets,
        pinned_masters=pinned,
        include_pinched_corners=True,
        allow_uncached_dots=False,
    )
    cand_strs = [c.format_kira() for c in cands]
    # Pinned dotted master on sector 7 is preserved FIRST in sector 7, followed by sector 7 corner
    idx_pin = cand_strs.index("TBOX[2,1,1,0,0]")
    idx_c7 = cand_strs.index("TBOX[1,1,1,0,0]")
    assert idx_pin < idx_c7
    # Uncached sector 15 has ONLY its corner (zero uncached dotted guesses, zero ISP bloat)
    sec15_cands = [c for c in cands if c.sector_id == 15]
    assert [c.format_kira() for c in sec15_cands] == ["TBOX[1,1,1,1,0]"]

    # Mode 1: Completely uncached family with prefer_dotless_uncached=True + cap_dots=True
    fdir_uncached = _write_synthetic_kira_family(tmp_path / "fam_uncached")
    m_unc = optimize_kira_family_dir(
        fdir_uncached,
        prefer_dotless_uncached=True,
        cap_dots=True,
        enable_firefly=True,
    )
    assert m_unc["options"]["integral_ordering"] == 5
    assert m_unc["options"]["use_preferred_masters"] is False
    assert m_unc["options"]["cap_dots"] is True
    assert not (fdir_uncached / "preferred_masters").exists()
    jobs_unc = yaml.safe_load((fdir_uncached / "jobs.yaml").read_text(encoding="utf-8"))
    rs_unc = jobs_unc["jobs"][0]["reduce_sectors"]
    assert rs_unc["integral_ordering"] == 5
    assert "preferred_masters" not in rs_unc
    assert rs_unc["reduce"][0]["d"] == 1  # r=5, t=4 -> d=1

    # Verify closure loop escalation & manifest bootstrap preserve integral_ordering: 5 and d-cap!
    (fdir_uncached / "kira_minimizer_manifest.json").unlink()
    step_calls = 0

    def _fake_probe(_p: Path, blks: list) -> dict:
        nonlocal step_calls
        step_calls += 1
        if step_calls == 1:
            return {"closed": False, "returncode": 0, "unclosed_targets": ["TBOX[1,1,1,2,-1]"]}
        return {"closed": True, "returncode": 0}

    loop_res = run_minimal_closure_loop(fdir_uncached, probe_fn=_fake_probe, max_escalations=2)
    assert loop_res["closed"] is True
    assert loop_res["escalations_used"] == 1
    jobs_after = yaml.safe_load((fdir_uncached / "jobs.yaml").read_text(encoding="utf-8"))
    rs_after = jobs_after["jobs"][0]["reduce_sectors"]
    assert rs_after["integral_ordering"] == 5
    assert rs_after["reduce"][0]["d"] == 2

    # Mode 2: Partially cached family with prefer_dotless_uncached=True + pinned_masters
    fdir_partial = _write_synthetic_kira_family(tmp_path / "fam_partial")
    m_part = optimize_kira_family_dir(
        fdir_partial,
        prefer_dotless_uncached=True,
        pinned_masters=["TBOX[2,1,1,0,0]"],
        cap_dots=True,
    )
    assert m_part["options"]["integral_ordering"] == 5
    assert m_part["options"]["use_preferred_masters"] is True
    assert m_part["preferred_masters"]["pinned_count"] == 1
    pref_lines = (fdir_partial / "preferred_masters").read_text(encoding="utf-8").splitlines()
    assert "TBOX[2,1,1,0,0]" in pref_lines
    assert "TBOX[1,1,1,1,0]" in pref_lines
    assert not any(
        it.sector_id == 15 and it.dots > 0 for it in parse_kira_integrals(fdir_partial / "preferred_masters")
    )

    # Legacy rank_preferred_masters default signature remains 100% intact
    legacy = rank_preferred_masters("TBOX", targets, max_per_sector=4)
    assert len(legacy) == 4
    assert legacy[0].format_kira() == "TBOX[1,1,1,1,0]"


def test_unified_preferred_masters_cache_aware_pinning_vs_uncached_dotless() -> None:
    spec = CanonicalFamilySpec(
        family_id="fam_u",
        kira_topology="famU",
        loop_momenta=("q1", "q2"),
        external_momenta=("p1",),
        momentum_conservation={},
        scalar_product_rules={"p1^2": "s"},
        propagators=(
            PropagatorDef("q1", "mb"),
            PropagatorDef("q2", "mb"),
            PropagatorDef("q1 - q2 + p1", "0"),
            PropagatorDef("q1 + p1", "0"),
        ),
        masters_by_d0={
            4: (
                (2, 1, 1, 0),  # sector 7 dotted master (suppose cached!)
                (1, 1, 1, 2),  # sector 15 dotted master (suppose uncached!)
            )
        },
        kinematic_point={"s": "9"},
        mass_values={"mb": "1"},
    )
    ctx = precompile_family_context(spec)
    from hep_agent.integral_dedup import classify_integral_in_family

    it_cached = classify_integral_in_family(ctx, (2, 1, 1, 0), d0=4)
    it_uncached = classify_integral_in_family(ctx, (1, 1, 1, 2), d0=4)

    res = build_unified_preferred_masters(
        [it_cached, it_uncached],
        {"fam_u": ctx},
        cached_canonical_mi_ids={it_cached["canon_exact_id"]},
        include_pinched_corners=True,
    )
    fam_tups = [tuple(t) for t in res["preferred_masters_by_family"]["fam_u"]]
    # Cached sector 7 dotted master IS pinned; uncached sector 15 has NO dotted candidate!
    assert (2, 1, 1, 0) in fam_tups
    assert (1, 1, 1, 1) in fam_tups
    assert not any(
        sum(1 << i for i, x in enumerate(t) if x > 0) == 15 and sum(x - 1 for x in t if x > 0) > 0
        for t in fam_tups
    )


def test_ws3_static_clean_room_audit_passes() -> None:
    audit = run_ws3_static_audit()
    assert audit["passed"] is True, f"Static audit violations: {audit}"


def test_fast_xfield_rule_closure_speed_and_cms_safety(tmp_path: Path) -> None:
    from hep_agent.kira_minimizer import check_exported_rule_closure

    target_p = tmp_path / "target"
    masters_p = tmp_path / "masters"
    rules_p = tmp_path / "rules.m"
    target_p.write_text("\n".join(f"BOX[1,1,1,0,0,1,0,0,{r}]" for r in range(2, 22)) + "\n", encoding="utf-8")
    masters_p.write_text("BOX[1,1,1,0,0,1,0,0,0]\nBOX[1,1,1,0,0,1,0,1,0]\n", encoding="utf-8")
    rhs_heavy = " + ".join(
        f"((({k}*d - {3*k+1})*({2*k+3}*d^2 - {5*k}*s + {7*k}*mb^2)) / (({(k%5)+1}*d - 4)*({(k%5)+2}*d - 6)*(s - 4*mb^2))) * BOX[1,1,1,0,0,1,0,{k%2},0]"
        for k in range(1, 35)
    )
    rules_p.write_text(
        "{" + ",\n".join(f"BOX[1,1,1,0,0,1,0,0,{r}] -> {rhs_heavy}" for r in range(2, 22)) + "}\n",
        encoding="utf-8",
    )
    t0 = time.perf_counter()
    res = check_exported_rule_closure(target_p, rules_p, masters_p)
    elapsed_s = time.perf_counter() - t0
    assert res["closed"] is True
    assert elapsed_s < 5.0

    # Verify removable (1 + imunit^2) cancels cleanly while genuine CMS pole is rejected
    t1 = tmp_path / "t1"
    m1 = tmp_path / "m1"
    r1 = tmp_path / "r1.m"
    t1.write_text("BOX[2,1]\n", encoding="utf-8")
    m1.write_text("BOX[1,1]\n", encoding="utf-8")
    r1.write_text("{BOX[2,1] -> ((1 + imunit^2)/(1 + imunit^2)) * BOX[1,1]}\n", encoding="utf-8")
    assert check_exported_rule_closure(t1, r1, m1)["closed"] is True
    r1.write_text("{BOX[2,1] -> (1/(1 + imunit^2)) * BOX[1,1]}\n", encoding="utf-8")
    assert check_exported_rule_closure(t1, r1, m1)["closed"] is False


@pytest.mark.skipif(
    not (Path(__file__).resolve().parents[1] / "runtime/pt1_reference_data/canonical_families.json").is_file(),
    reason="pt1-v2 reference artifacts not staged on this host",
)
def test_pt1_v2_592_conservation_and_3m_nonplanar_reduction(tmp_path: Path) -> None:
    local_data = Path(__file__).resolve().parents[1] / "runtime/pt1_reference_data"
    wg1_run = local_data
    if (local_data / "canonical_families.json").is_file():
        cf = local_data / "canonical_families.json"
        ct = local_data / "canonical_targets.json"
        ks = json.loads((local_data / "kira_reduction_summary.json").read_text(encoding="utf-8"))
        pool_src = local_data / "ws2_mi_pool_index.json"
    else:
        pytest.skip("pt1-v2 reference artifacts not staged")

    bundle_raw = CanonicalFamilyBundle.from_files(cf, ct)
    bundle = replace(
        bundle_raw,
        families=tuple(
            replace(
                s,
                masters_by_d0={
                    4: tuple(tuple(int(x) for x in m) for m in ks["families"][s.family_id]["active_masters"])
                },
            )
            for s in bundle_raw.families
        ),
    )

    dedup = deduplicate_canonical_bundle(bundle, base_d0=4, enable_crossing=True, verify_momentum_maps=True)
    pool = next(iter(dedup["point_segregated_pools"].values()))
    mi_ids = sorted(c["canonical_mi_id"] for c in pool["unique_master_classes"])
    mi_sha = hashlib.sha256(json.dumps(mi_ids).encode("utf-8")).hexdigest()
    assert len(mi_ids) == 592
    assert mi_sha == "51859366090713c74754de764e14cf7620a0ca95863359cfd20fcedc68226992"

    # Cold schedule: 3-mass nonplanar MI load cut from 139 -> 67 (A3_50233: 44 -> 17)
    ws_cold = tmp_path / "ws_cold"
    (ws_cold / "runtime").mkdir(parents=True)
    cold_sched = schedule_deduplicated_bundle(ws_cold, bundle, dry_run_plan_only=True)
    assert cold_sched["pending_unique_mi_count"] == 592
    fmap = bundle.family_map()
    np_map = {s.family_id: precompile_family_context(s).is_nonplanar for s in bundle.families}
    heavy_counts = {
        b["family_id"]: b["pending_mi_count"]
        for b in cold_sched["family_batches"]
        if b["pending_mi_count"] > 0 and len(fmap[b["family_id"]].used_masses) == 3 and np_map[b["family_id"]]
    }
    assert sum(heavy_counts.values()) == 67
    a3_50233 = [v for k, v in heavy_counts.items() if "A3_50233" in k]
    assert a3_50233 == [17]

    # Verify exact pool-key hits offline when reference pool index is staged
    if pool_src.is_file():
        pool_doc = json.loads(pool_src.read_text(encoding="utf-8"))
        by_cmi = pool_doc.get("by_canonical_mi") or {}
        from hep_agent.integral_dedup import classify_integral_in_family

        ctx_map = {s.family_id: precompile_family_context(s) for s in bundle.families}
        key_hits = 0
        for b in cold_sched["family_batches"]:
            ctx_b = ctx_map[b["family_id"]]
            for m_list, cmi_id in zip(b["pending_masters"], b["pending_canonical_mi_ids"]):
                cl_m = classify_integral_in_family(ctx_b, m_list, d0=4, enable_crossing=False)
                mi_pt = compute_mi_point_signature(ctx_b, cl_m)
                if (
                    f"{mi_pt}::D4::{cmi_id}" in by_cmi
                    or f"{ctx_b.point_signature}::D4::{cmi_id}" in by_cmi
                    or f"{ctx_b.legacy_point_signature}::D4::{cmi_id}" in by_cmi
                ):
                    key_hits += 1
        assert key_hits >= 542
