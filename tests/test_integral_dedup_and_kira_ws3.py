"""Adversarial regression and oracle verification tests for Track B (WS-3 Stage 1).

Covers:
1. Collision-free symbol/topology namespaces + 100% conservation of ``pt1-v2``'s 592 ``MI_<sha>``
   digests, 542/542 ``ws2_mi_pool_index.json`` ``MI_`` hits (0 ``MIC_`` lookups), and Stage 4
   ``kira_topology`` fast-path compatibility (``[P0-B1]``, ``[NEW-B1]``, ``[NEW-B2]``).
2. Upgraded ``PrecompiledFamilyContext.point_signature``, per-MI ``compute_mi_point_signature``,
   and compatible-mass bundle pooling vs conflicting-mass segregation (``[P0-B2]``).
3. Forbidden ``D=6 -> D=4`` fallback, ``masters: []`` override, Wolfram ``userIntegral`` parsing,
   fail-fast Kira exit/closure checks, non-destructive ``run_minimal_closure_loop``, transactional
   rollback, kinematics/CMS ``imunit`` safety, ``d:`` dot caps, Pareto staircases, ``L=1/2/3`` ISP
   shift canonicalization, and DAG pinching memoization (``[P0-B3,4]``, ``[NEW-B3,4,5]``, ``[P1-1,4]``).
"""
from __future__ import annotations

from collections import Counter
from dataclasses import replace
from fractions import Fraction
import json
from pathlib import Path
import stat
import sys

import pytest
import yaml

from hep_agent.integral_dedup import (
    CanonicalFamilyBundle,
    CanonicalFamilySpec,
    PropagatorDef,
    _parse_invariant_linear_expr,
    _parse_quadratic_momentum_lhs,
    _quadratic_prop_signature,
    classify_integral_in_family,
    compute_mi_point_signature,
    compute_minimal_top_sector_dag,
    compute_symanzik_polynomials,
    deduplicate_canonical_bundle,
    export_unified_preferred_masters_files,
    load_family_spec_from_wolfram_card,
    precompile_family_context,
    sanitize_kira_topology_name,
    solve_external_dot_products,
)
from hep_agent.kira_minimizer import (
    KiraIntegral,
    SectorBlock,
    _build_kira_jobs_doc,
    _dump_kira_yaml,
    _load_current_blocks_from_family_dir,
    _normalize_probe_outcome,
    apply_kinematics_mode,
    check_exported_rule_closure,
    compute_minimal_sector_envelope,
    estimate_kira_seed_count,
    optimize_kira_family_dir,
    parse_kira_integrals,
    postprocess_cms_kira_rules_wl,
    prune_dominated_sector_blocks,
    run_minimal_closure_loop,
)

PT1_DATA_DIR = Path(__file__).resolve().parents[1] / "runtime/pt1_reference_data"

SP_RULES_4PT_MASSIVE = {
    "p1^2": "0",
    "p2^2": "0",
    "p3^2": "mb^2",
    "(p1+p2)^2": "s",
    "(p1-p3)^2": "t",
    "(p2-p3)^2": "2*mb^2 - s - t",
}
CONS_4PT = {"p4": "p1 + p2 - p3"}


def _make_box_props(m_q1: str = "mb", m_q2: str = "mz", m_rung: str = "mb") -> tuple[PropagatorDef, ...]:
    return (
        PropagatorDef("q1", m_q1),
        PropagatorDef("q2", m_q2),
        PropagatorDef("q1 - q2", m_rung),
        PropagatorDef("q1 - p1", "0"),
        PropagatorDef("q2 - p1", "0"),
        PropagatorDef("q1 - p1 - p2", m_q1),
        PropagatorDef("q2 - p1 - p2", m_q2),
        PropagatorDef("q1 - p3", "0"),
        PropagatorDef("q2 - p3", "0"),
    )


def test_pt1_v2_63_family_oracle_592_mis_and_542_pool_hits() -> None:
    if not PT1_DATA_DIR.is_dir():
        pytest.skip(f"External pt1-v2 probe dataset not present at {PT1_DATA_DIR}")

    bundle_raw = CanonicalFamilyBundle.from_files(
        PT1_DATA_DIR / "canonical_families.json",
        PT1_DATA_DIR / "canonical_targets.json",
    )
    ks = json.loads((PT1_DATA_DIR / "kira_reduction_summary.json").read_text(encoding="utf-8"))["families"]
    mp_doc = json.loads((PT1_DATA_DIR / "ws2_mi_pool_index.json").read_text(encoding="utf-8"))
    by_canon_mi = mp_doc["by_canonical_mi"]
    by_num_id = mp_doc["by_numeric_identity"]

    specs_with_masters = [
        replace(
            s,
            masters_by_d0={4: tuple(tuple(int(x) for x in m) for m in ks[s.family_id]["active_masters"])},
        )
        for s in bundle_raw.families
    ]
    pt1_bundle = replace(bundle_raw, families=tuple(specs_with_masters))
    assert len(pt1_bundle.families) == 63

    # Stage 4 fast-path kira_topology names preserved bit-for-bit
    fmap = pt1_bundle.family_map()
    assert fmap["fam_BOX_A1_132_mb_9a956b12"].kira_topology == "famUBOXUA1U132UmbU9a956b12"
    assert fmap["fam_BOX_F2_2380_mb_mz_54257992"].kira_topology == "famUBOXUF2U2380UmbUmzU54257992"

    dedup = deduplicate_canonical_bundle(pt1_bundle, base_d0=4, enable_crossing=True, verify_momentum_maps=True)
    pools = dedup["point_segregated_pools"]
    assert len(pools) == 1
    _pool_key, pv = next(iter(pools.items()))
    assert pv["family_count"] == 63

    mi_ids = {str(uc["canonical_mi_id"]) for uc in pv["unique_master_classes"]}
    assert len(mi_ids) == 592
    assert len(pv["member_to_canonical_mappings"]) == 1687

    # All 5 has_isp MI_ digests in pt1-v2 conserved bit-for-bit
    expected_isp_mis = {
        "MI_1a2496de0ed54f56",
        "MI_25c208a78244391b",
        "MI_309767525e28e554",
        "MI_39ec5c4daea1d078",
        "MI_cfa90b32f3d316b9",
    }
    assert expected_isp_mis.issubset(mi_ids)

    ctx_map = {s.family_id: precompile_family_context(s) for s in pt1_bundle.families}
    assert {c.legacy_point_signature for c in ctx_map.values()} == {"7ece02cac30ec3cf"}

    # Exact 542/542 MI_ hits (540/540 pre-rem), 0 MIC_ lookups
    total_hits = 0
    pre_rem_hits = 0
    mic_lookups = 0
    for cid in mi_ids:
        assert cid.startswith("MI_")
        if cid.startswith("MIC_"):
            mic_lookups += 1
        rec = by_canon_mi.get(f"7ece02cac30ec3cf::D4::{cid}")
        if rec is not None:
            total_hits += 1
            jid = str(by_num_id.get(rec.get("numeric_identity", ""), {}).get("job_id", ""))
            if "-rem-" not in jid:
                pre_rem_hits += 1
    assert mic_lookups == 0
    assert total_hits == 542
    assert pre_rem_hits == 540

    # Per-MI compute_mi_point_signature gives 100% cache-key agreement across sibling families
    members_by_mi: dict[str, list[dict[str, object]]] = {}
    for m in pv["member_to_canonical_mappings"]:
        members_by_mi.setdefault(str(m["canonical_mi_id"]), []).append(m)

    shared_checked = 0
    for cid, members in members_by_mi.items():
        if len({m["family_id"] for m in members}) < 2:
            continue
        sigs = set()
        for m in members:
            fctx = ctx_map[str(m["family_id"])]
            cls = classify_integral_in_family(fctx, tuple(int(x) for x in m["indices"]), enable_crossing=False)
            sigs.add(compute_mi_point_signature(fctx, cls))
        assert len(sigs) == 1, f"Cross-family compute_mi_point_signature mismatch on {cid}: {sigs}"
        shared_checked += 1
    assert shared_checked >= 200


def test_propagator_mass_parsing_algebraic_linear_masses_and_namespace_disjointness(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # 1. PropagatorDef.from_any preserves digit-ending mass names on tuple shorthand; strips only explicit ^2
    assert PropagatorDef.from_any(["q2", "m2"]).mass == "m2"
    assert PropagatorDef.from_any(["q2", "m12"]).mass == "m12"
    assert PropagatorDef.from_any(["q2", "m2^2"]).mass == "m2"
    assert PropagatorDef.from_any(["q2", "(2*mw)^2"]).mass == "2*mw"
    assert PropagatorDef.from_any(["q2", "(Sqrt[2]*mw)^2"]).mass == "Sqrt[2]*mw"

    # 2. Algebraic constant-multiplied linear masses in compute_symanzik_polynomials & _quadratic_prop_signature
    dots_1l = solve_external_dot_products(("p1",), {"p1^2": "2*mw^2"})
    _u_sq2, f_sq2, _ = compute_symanzik_polynomials(
        [((Fraction(1),), (Fraction(0),), "Sqrt[2]*mw", 1, 1)],
        1,
        dots_1l,
    )
    _u_2mw, f_2mw, _ = compute_symanzik_polynomials(
        [((Fraction(1),), (Fraction(0),), "2*mw", 1, 1)],
        1,
        dots_1l,
    )
    assert f_sq2 == {(0, 0): (("mw2", Fraction(2)),)}
    assert f_2mw == {(0, 0): (("mw2", Fraction(4)),)}
    assert _quadratic_prop_signature(
        (Fraction(1),), (Fraction(0),), "Sqrt[2]*mw", 1, dots_1l
    ) != _quadratic_prop_signature(
        (Fraction(1),), (Fraction(0),), "2*mw", 1, dots_1l
    )

    # Exact on-shell cancellation: p1^2 == 2*mw^2 against propagator mass Sqrt[2]*mw
    f_onshell = CanonicalFamilySpec(
        "onshell_sqrt2_mw",
        ("q1",),
        ("p1",),
        (PropagatorDef("q1", "0"), PropagatorDef("q1 - p1", "Sqrt[2]*mw")),
        scalar_product_rules={"p1^2": "2*mw^2"},
    )
    cls_onshell = classify_integral_in_family(precompile_family_context(f_onshell), (1, 1))
    # F = alpha0*alpha1*(-p1^2 + 2*mw^2) + alpha1^2*(2*mw^2) == 2*mw^2 * alpha1^2 (only 1 F-monomial!)
    assert len(cls_onshell["canon_exact"][3]) == 1

    # 3. Non-collision of m vs m2, m1 vs m12, "1" vs "12"
    f_m = CanonicalFamilySpec(
        "clash_m", ("q1", "q2"), ("p1", "p2", "p3"), _make_box_props("mb", "m", "mb"),
        scalar_product_rules=SP_RULES_4PT_MASSIVE, momentum_conservation=CONS_4PT,
        masters_by_d0={4: ((1, 1, 1, 1, 0, 1, 1, 0, 1),)},
    )
    f_m2 = replace(f_m, family_id="clash_m2", kira_topology=None, propagators=_make_box_props("mb", "m2", "mb"))
    f_m1 = replace(f_m, family_id="clash_m1", kira_topology=None, propagators=_make_box_props("mb", "m1", "mb"))
    f_m12 = replace(f_m, family_id="clash_m12", kira_topology=None, propagators=_make_box_props("mb", "m12", "mb"))

    dedup_m_m2 = deduplicate_canonical_bundle(CanonicalFamilyBundle(families=(f_m, f_m2)))
    pool_m_m2 = next(iter(dedup_m_m2["point_segregated_pools"].values()))
    assert len(pool_m_m2["unique_master_classes"]) == 2

    c_m1 = classify_integral_in_family(precompile_family_context(f_m1), (1, 1, 1, 1, 0, 1, 1, 0, 1))
    c_m12 = classify_integral_in_family(precompile_family_context(f_m12), (1, 1, 1, 1, 0, 1, 1, 0, 1))
    assert c_m1["canon_exact_id"] != c_m12["canon_exact_id"]

    f_d1 = CanonicalFamilySpec("d1", ("q1",), ("p1",), (PropagatorDef("q1", "1"),), scalar_product_rules={"p1^2": "s"})
    f_d12 = CanonicalFamilySpec("d12", ("q1",), ("p1",), (PropagatorDef("q1", "12"),), scalar_product_rules={"p1^2": "s"})
    assert (
        classify_integral_in_family(precompile_family_context(f_d1), (1,))["canon_exact_id"]
        != classify_integral_in_family(precompile_family_context(f_d12), (1,))["canon_exact_id"]
    )

    # 4. Shadowed external invariant m2 vs propagator mass m^2 -> disjoint __msq__:m vs m2
    dots_shadow = solve_external_dot_products(("p1",), {"p1^2": "m2"})
    _u_sh, f_sh, _ = compute_symanzik_polynomials(
        [
            ((Fraction(1),), (Fraction(-1),), "m", 1, 1),
            ((Fraction(1),), (Fraction(0),), "0", 1, 1),
        ],
        1,
        dots_shadow,
    )
    atoms_sh = {a for invs in f_sh.values() for a, _ in invs}
    assert "m2" in atoms_sh and "__msq__:m" in atoms_sh

    # 5. Defense-in-depth active mass-squared multiset assertion in deduplicate_canonical_bundle
    import hep_agent.integral_dedup as id_mod

    real_classify = id_mod.classify_integral_in_family

    def _forged_classify(ctx, idxs, **kwargs):
        out = real_classify(ctx, idxs, **kwargs)
        if ctx.spec.family_id.startswith("forge_"):
            out["canon_exact"] = ("FORGED_COLLISION", 1)
            out["canon_exact_id"] = "MI_forgedcollision0"
        return out

    monkeypatch.setattr(id_mod, "classify_integral_in_family", _forged_classify)
    f_forge_a = CanonicalFamilySpec(
        "forge_a", ("q1",), ("p1",), (PropagatorDef("q1", "mb"),),
        scalar_product_rules={"p1^2": "s"}, masters_by_d0={4: ((1,),)},
    )
    f_forge_b = CanonicalFamilySpec(
        "forge_b", ("q1",), ("p1",), (PropagatorDef("q1", "2*mb"),),
        scalar_product_rules={"p1^2": "s"}, masters_by_d0={4: ((1,),)},
    )
    with pytest.raises(ValueError, match="mismatched active mass-squared multisets"):
        deduplicate_canonical_bundle(CanonicalFamilyBundle(families=(f_forge_a, f_forge_b)))


def test_invariant_parser_quadratic_lhs_and_gram_completeness() -> None:
    # m^2, m2^2, m2 pairwise distinct; s^2 != s2; mb^4 == mb^2*mb^2
    inv_m_sq = _parse_invariant_linear_expr("m^2")
    inv_m2_sq = _parse_invariant_linear_expr("m2^2")
    inv_m2 = _parse_invariant_linear_expr("m2")
    assert len({tuple(sorted(d.items())) for d in (inv_m_sq, inv_m2_sq, inv_m2)}) == 3
    assert _parse_invariant_linear_expr("s^2") != _parse_invariant_linear_expr("s2")
    assert _parse_invariant_linear_expr("mb^4") == _parse_invariant_linear_expr("mb^2*mb^2")

    # Empty or underdetermined scalar_product_rules rejected (never invents p1^2 = s or 0!)
    with pytest.raises(ValueError, match="Empty scalar_product_rules"):
        solve_external_dot_products(("p1", "p2"), {})
    with pytest.raises(ValueError, match="Underdetermined"):
        solve_external_dot_products(("p1", "p2"), {"(p1+p2)^2": "s"})

    # General degree-2 quadratic LHS expressions supported
    ext = ("p1", "p2", "p3", "p4")
    for expr in (
        "2*(p1+p2)^2",
        "-p1^2",
        "-(p1+p2)^2",
        "(2*p1)*p2",
        "1/2*p1*p2",
        "p1*p2+p1*p3",
        "SP[p1 + p2, p1 - p3]",
    ):
        parsed = _parse_quadratic_momentum_lhs(expr, ext, {})
        assert parsed


def test_injective_kira_topology_sanitization_and_bundle_collision_guards(tmp_path: Path) -> None:
    for sample in ("fam_A", "Fam_A", "aX", "a@", "a.", "ax", "BOX_A", "bOXUA", "123_top"):
        sanitized = sanitize_kira_topology_name(sample)
        assert sanitized[0].isalpha() and sanitized.islower() and sanitized.isalnum()

    assert sanitize_kira_topology_name("fam_A") != sanitize_kira_topology_name("Fam_A")
    assert len({sanitize_kira_topology_name(x) for x in ("aX", "a@", "a.", "ax")}) == 4
    assert sanitize_kira_topology_name("BOX_A") != sanitize_kira_topology_name("bOXUA")

    fam_lower = CanonicalFamilySpec(
        "fam_A", ("q1",), ("p1",), (PropagatorDef("q1", "mb"),),
        scalar_product_rules={"p1^2": "s"}, masters_by_d0={4: ((1,),)},
    )
    fam_upper = CanonicalFamilySpec(
        "Fam_A", ("q1",), ("p1",), (PropagatorDef("q1", "mz"),),
        scalar_product_rules={"p1^2": "s"}, masters_by_d0={4: ((2,),)},
    )
    assert fam_lower.kira_topology != fam_upper.kira_topology

    b_pair = CanonicalFamilyBundle(families=(fam_lower, fam_upper))
    dedup_pair = deduplicate_canonical_bundle(b_pair)
    pool_pair = next(iter(dedup_pair["point_segregated_pools"].values()))
    written = export_unified_preferred_masters_files(
        pool_pair["unified_preferred_masters"], b_pair, tmp_path / "prefs"
    )
    assert written["fam_A"] != written["Fam_A"]
    assert len(list((tmp_path / "prefs").glob("*.preferred_masters"))) == 2

    # Explicit kira_topology with underscore or leading uppercase is sanitized
    fam_bad_kt = CanonicalFamilySpec(
        "f_kt", ("q1",), ("p1",), (PropagatorDef("q1", "mb"),),
        kira_topology="Bad_Topo", scalar_product_rules={"p1^2": "s"},
    )
    assert fam_bad_kt.kira_topology == sanitize_kira_topology_name("Bad_Topo")

    # Duplicate family_id or colliding kira_topology within same point raises ValueError
    with pytest.raises(ValueError, match="Duplicate family_id"):
        CanonicalFamilyBundle(families=(fam_lower, fam_lower))

    f_coll_1 = replace(fam_lower, kira_topology="sharedtopo")
    f_coll_2 = replace(fam_upper, kira_topology="sharedtopo")
    with pytest.raises(ValueError, match="Colliding kira_topology"):
        CanonicalFamilyBundle(families=(f_coll_1, f_coll_2))


def test_point_signature_mi_point_signature_and_compatible_mass_pooling() -> None:
    # Missing active propagator mass symbol in non-empty spec.mass_values raises ValueError
    fam_missing_mw = CanonicalFamilySpec(
        "missing_mw",
        ("q1",),
        ("p1",),
        (PropagatorDef("q1", "Sqrt[2]*mw"),),
        scalar_product_rules={"p1^2": "s"},
        kinematic_point={"s": "100"},
        mass_values={"mb": "4"},
    )
    with pytest.raises(ValueError, match="mw"):
        precompile_family_context(fam_missing_mw)

    # Sibling families with compatible mass_values subsets pool together & match compute_mi_point_signature
    fam_light = CanonicalFamilySpec(
        "sib_mb",
        ("q1", "q2"),
        ("p1", "p2", "p3"),
        _make_box_props("mb", "mb", "0"),
        scalar_product_rules=SP_RULES_4PT_MASSIVE,
        momentum_conservation=CONS_4PT,
        kinematic_point={"s": "6561", "t": "-956"},
        kinematic_point_group="pt_test",
        mass_values={"mb": "209/50"},
        masters_by_d0={4: ((1, 1, 0, 0, 0, 1, 0, 0, 0),)},
    )
    fam_heavy = CanonicalFamilySpec(
        "sib_mb_mt_mw",
        ("q1", "q2"),
        ("p1", "p2", "p3"),
        _make_box_props("mb", "mt", "mw"),
        scalar_product_rules=SP_RULES_4PT_MASSIVE,
        momentum_conservation=CONS_4PT,
        kinematic_point={"s": "6561", "t": "-956"},
        kinematic_point_group="pt_test",
        mass_values={"mb": "209/50", "mt": "17269/100", "mw": "80379/1000"},
        masters_by_d0={4: ((1, 0, 0, 1, 0, 1, 0, 0, 0),)},
    )
    ctx_l = precompile_family_context(fam_light)
    ctx_h = precompile_family_context(fam_heavy)
    assert ctx_l.legacy_point_signature == ctx_h.legacy_point_signature
    # Family-level point_signature differs because active family masses differ ({mb} vs {mb,mt,mw})
    assert ctx_l.point_signature != ctx_h.point_signature

    # Pure-mb subsector integral [1,0,0,1,0,1,0,0,0] has IDENTICAL compute_mi_point_signature in both!
    mi_l = classify_integral_in_family(ctx_l, (1, 0, 0, 1, 0, 1, 0, 0, 0))
    mi_h = classify_integral_in_family(ctx_h, (1, 0, 0, 1, 0, 1, 0, 0, 0))
    assert mi_l["canon_exact_id"] == mi_h["canon_exact_id"]
    assert compute_mi_point_signature(ctx_l, mi_l) == compute_mi_point_signature(ctx_h, mi_h)

    # Compatible mass subsets form 1 unified pool
    dedup_compat = deduplicate_canonical_bundle(CanonicalFamilyBundle(families=(fam_light, fam_heavy)))
    assert len(dedup_compat["point_segregated_pools"]) == 1

    # Conflicting mass values (Real OS vs CMS complex mw, mz) strictly segregate into 2 pools & distinct MI point sigs
    fam_real_ew = CanonicalFamilySpec(
        "ew_real",
        ("q1", "q2"),
        ("p1", "p2", "p3"),
        _make_box_props("mw", "mz", "mb"),
        scalar_product_rules=SP_RULES_4PT_MASSIVE,
        momentum_conservation=CONS_4PT,
        kinematic_point={"s": "6561", "t": "-956"},
        kinematic_point_group="pt_ew",
        mass_values={"mb": "209/50", "mw": "80379/1000", "mz": "911876/10000"},
        masters_by_d0={4: ((1, 1, 1, 1, 0, 1, 1, 0, 1),)},
    )
    fam_cms_ew = replace(
        fam_real_ew,
        family_id="ew_cms",
        mass_values={
            "mb": "209/50",
            "mw": "80379/1000 - (2085/2000)*I",
            "mz": "911876/10000 - (24952/20000)*I",
        },
    )
    ctx_real = precompile_family_context(fam_real_ew)
    ctx_cms = precompile_family_context(fam_cms_ew)
    assert ctx_real.point_signature != ctx_cms.point_signature
    cls_real = classify_integral_in_family(ctx_real, (1, 1, 1, 1, 0, 1, 1, 0, 1))
    cls_cms = classify_integral_in_family(ctx_cms, (1, 1, 1, 1, 0, 1, 1, 0, 1))
    assert compute_mi_point_signature(ctx_real, cls_real) != compute_mi_point_signature(ctx_cms, cls_cms)

    dedup_ew = deduplicate_canonical_bundle(CanonicalFamilyBundle(families=(fam_real_ew, fam_cms_ew)))
    assert len(dedup_ew["point_segregated_pools"]) == 2


def test_forbid_d6_to_d4_fallback_empty_masters_override_and_wolfram_card(tmp_path: Path) -> None:
    # 1. active_masters(4) NEVER falls back to masters_by_d0[6]
    fam_d6_only = CanonicalFamilySpec(
        "only_d6",
        ("q1", "q2"),
        ("p1", "p2", "p3"),
        (PropagatorDef("q1", "mb"), PropagatorDef("q2", "mb"), PropagatorDef("q1 - q2", "0")),
        scalar_product_rules=SP_RULES_4PT_MASSIVE,
        momentum_conservation=CONS_4PT,
        dimension_channels_active=(4, 6),
        masters_by_d0={6: ((1, 1, 1),)},
    )
    assert fam_d6_only.active_masters(4) == ()
    assert fam_d6_only.active_masters(6) == ((1, 1, 1),)
    dedup_d6 = deduplicate_canonical_bundle(CanonicalFamilyBundle(families=(fam_d6_only,)), base_d0=4)
    pool_d6 = next(iter(dedup_d6["point_segregated_pools"].values()))
    assert pool_d6["reduction_funnel"]["1_base_dim_only"]["count"] == 0
    assert pool_d6["unique_master_classes"] == []

    # 2. CanonicalFamilyBundle.from_files honors explicit "masters": []
    fam_with_stale = CanonicalFamilySpec(
        "fam_stale",
        ("q1",),
        ("p1",),
        (PropagatorDef("q1", "mb"),),
        scalar_product_rules={"p1^2": "s"},
        masters_by_d0={4: ((1,),)},
    )
    f_json = tmp_path / "canonical_families.json"
    t_json = tmp_path / "canonical_targets.json"
    f_json.write_text(json.dumps({"families": [fam_with_stale.to_dict()]}), encoding="utf-8")
    t_json.write_text(
        json.dumps({"families": {"fam_stale": {"4": {"targets": [[1]], "masters": []}}}}),
        encoding="utf-8",
    )
    reloaded = CanonicalFamilyBundle.from_files(f_json, t_json)
    assert reloaded.families[0].masters_by_d0[4] == ()

    # 3. load_family_spec_from_wolfram_card parses userIntegral[...] masters & rejects invalid UTF-8
    valid_card = tmp_path / "valid_card.wl"
    valid_card.write_text(
        '<|"TopoName" -> BOX$Test, "LoopMomenta" -> {q1, q2}, "Leg" -> {p1, p2, p3, p4}, '
        '"MomentumConservation" -> {p4 -> p1 + p2 - p3}, '
        '"Kinematics" -> {p1^2 -> 0, p2^2 -> 0, p3^2 -> mb^2, (p1+p2)^2 -> s, (p1-p3)^2 -> t, (p2-p3)^2 -> 2*mb^2 - s - t}, '
        '"Propagators" -> {q1, q2}, "Masses" -> {mb, mb}, '
        '"Masters" -> {userIntegral[BOX$Test, {mb}, 1, 1], BOX$Test[2, 1]}|>',
        encoding="utf-8",
    )
    card_spec = load_family_spec_from_wolfram_card(valid_card)
    assert card_spec.masters_by_d0[4] == ((1, 1), (2, 1))

    corrupt_card = tmp_path / "corrupt_card.wl"
    corrupt_card.write_bytes(valid_card.read_bytes() + b"\xff\xfe")
    with pytest.raises(UnicodeDecodeError):
        load_family_spec_from_wolfram_card(corrupt_card)


def test_kira_cli_probe_crash_and_closure_hardening_plus_dag_memoization(tmp_path: Path) -> None:
    # 1. parse_kira_integrals raises FileNotFoundError on missing path-like string
    with pytest.raises(FileNotFoundError):
        parse_kira_integrals(str(tmp_path / "missing_myintegrals"))

    # 2. _run_kira_cli_probe & _normalize_probe_outcome never pass on stale rules when rc != 0
    fdir = tmp_path / "crash_fam"
    (fdir / "config").mkdir(parents=True)
    (fdir / "config/integralfamilies.yaml").write_text(
        "integralfamilies:\n  - name: topoCrash\n    loop_momenta: [q1, q2]\n    top_level_sectors: [7]\n"
        "    propagators:\n      - [q1, mb^2]\n      - [q2, mb^2]\n      - [q1 - q2, 0]\n",
        encoding="utf-8",
    )
    (fdir / "config/kinematics.yaml").write_text(
        "kinematics:\n  kinematic_invariants:\n    - [s, 2]\n    - [mb, 1]\n"
        "  scalarproduct_rules:\n    - [[p1, p1], 0]\n    - [[p2, p2], 0]\n    - [[p1 + p2, p1 + p2], s]\n",
        encoding="utf-8",
    )
    (fdir / "jobs.yaml").write_text(
        "jobs:\n  - reduce_sectors:\n      reduce:\n        - {topologies: [topoCrash], sectors: [7], r: 4, s: 0}\n"
        "      select_integrals:\n        select_mandatory_list:\n          - [topoCrash, myintegrals]\n",
        encoding="utf-8",
    )
    (fdir / "myintegrals").write_text("topoCrash[2,1,1]\ntopoCrash[1,1,1]\n", encoding="utf-8")
    optimize_kira_family_dir(fdir)

    res_dir = fdir / "results/topoCrash"
    res_dir.mkdir(parents=True)
    (res_dir / "masters").write_text("topoCrash[1,1,1]\n", encoding="utf-8")
    (res_dir / "kira_myintegrals.m").write_text(
        "{topoCrash[2,1,1] -> ((d - 2)/mb^2)*topoCrash[1,1,1]}\n",
        encoding="utf-8",
    )

    fake_kira = tmp_path / "fake_kira_137.sh"
    fake_kira.write_text("#!/bin/sh\necho 'OOM KILLED' >&2\nexit 137\n", encoding="utf-8")
    fake_kira.chmod(fake_kira.stat().st_mode | stat.S_IXUSR)

    loop_crash = run_minimal_closure_loop(fdir, kira_bin=fake_kira, max_escalations=1)
    assert loop_crash["closed"] is False
    assert loop_crash["history"][0]["probe_detail"]["returncode"] == 137

    norm_closed, _, norm_secs, _ = _normalize_probe_outcome(
        {"closed": True, "returncode": 137},
        fdir=fdir,
        topo_name="topoCrash",
        target_filename="myintegrals",
        targets_by_sector={7: parse_kira_integrals(fdir / "myintegrals")},
    )
    assert norm_closed is False
    assert norm_secs == {7}

    # 3. check_exported_rule_closure: missing explicit masters raises FileNotFoundError,
    #    adjacent results/<topo>/masters auto-discovered when masters_file_path=None,
    #    and T->T / duplicate LHS / empty RHS / wrong-arity / $Failed / Indeterminate / DirectedInfinity / ComplexInfinity rejected
    cdir = tmp_path / "closure_cases"
    (cdir / "results/topoC").mkdir(parents=True)
    myint = cdir / "myintegrals"
    myint.write_text("topoC[2,1]\ntopoC[3,1]\n", encoding="utf-8")
    adj_masters = cdir / "results/topoC/masters"
    adj_masters.write_text("topoC[1,1]\n", encoding="utf-8")

    with pytest.raises(FileNotFoundError):
        check_exported_rule_closure(myint, res_dir / "kira_myintegrals.m", masters_file_path=cdir / "no_such_masters")

    good_adj_rule = cdir / "results/topoC/kira_myintegrals.m"
    good_adj_rule.write_text(
        "{topoC[2,1] -> topoC[1,1], topoC[3,1] -> ((d - 3)/2)*topoC[1,1]}\n",
        encoding="utf-8",
    )
    auto_ok = check_exported_rule_closure(myint, good_adj_rule, masters_file_path=None)
    assert auto_ok["closed"] is True
    assert auto_ok["declared_master_count"] == 1

    bad_payloads = {
        "tautology.m": "{topoC[2,1] -> topoC[2,1], topoC[3,1] -> topoC[3,1]}\n",
        "dup_lhs.m": "{topoC[2,1] -> topoC[1,1], topoC[2,1] -> 2*topoC[1,1], topoC[3,1] -> topoC[1,1]}\n",
        "empty_rhs.m": "{topoC[2,1] -> , topoC[3,1] -> topoC[1,1]}\n",
        "wrong_arity.m": "{topoC[2,1] -> topoC[1,1,1], topoC[3,1] -> topoC[1,1]}\n",
        "failed_rhs.m": "{topoC[2,1] -> $Failed, topoC[3,1] -> Indeterminate}\n",
        "inf_rhs.m": "{topoC[2,1] -> DirectedInfinity[1], topoC[3,1] -> ComplexInfinity}\n",
        "cms_pole.m": "{topoC[2,1] -> (1/(1 + imunit^2))*topoC[1,1], topoC[3,1] -> topoC[1,1]}\n",
    }
    for fname, txt in bad_payloads.items():
        rp = tmp_path / fname
        rp.write_text(txt, encoding="utf-8")
        assert check_exported_rule_closure(myint, rp, masters_file_path=adj_masters)["closed"] is False
        assert check_exported_rule_closure(myint, rp, masters_file_path=None)["closed"] is False

    # 4. Memoized _resolve_leaf_integrals avoids exponential O(2^N) blowup on fib18 DAG
    fib_target = tmp_path / "fib_target"
    fib_target.write_text("topoFib[18]\n", encoding="utf-8")
    fib_masters = tmp_path / "fib_masters"
    fib_masters.write_text("topoFib[1]\n", encoding="utf-8")
    fib_rules = tmp_path / "fib18.m"
    fib_rules.write_text(
        "{topoFib[2] -> topoFib[1], "
        + ", ".join(f"topoFib[{i}] -> topoFib[{i - 1}] + topoFib[{i - 2}]" for i in range(3, 19))
        + "}\n",
        encoding="utf-8",
    )
    calls = Counter()

    def _prof(frame, event, _arg):
        if event == "call" and frame.f_code.co_name == "_resolve_leaf_integrals":
            calls["n"] += 1

    sys.setprofile(_prof)
    try:
        fib_res = check_exported_rule_closure(fib_target, fib_rules, fib_masters)
    finally:
        sys.setprofile(None)
    assert fib_res["closed"] is True
    assert calls["n"] <= 40  # O(N) memoized vs 6,764 calls unmemoized!


def test_closure_loop_preserves_numeric_point_atomic_rollback_and_kinematics_cms_safety(tmp_path: Path) -> None:
    # 1. run_minimal_closure_loop preserves live numeric_point, preferred_masters, ordering=5, and run_firefly
    wdir = tmp_path / "preserve_numeric"
    (wdir / "config").mkdir(parents=True)
    (wdir / "config/integralfamilies.yaml").write_text(
        "integralfamilies:\n  - name: topoKeep\n    loop_momenta: [q1]\n    top_level_sectors: [1]\n"
        "    propagators:\n      - [q1, mb^2]\n",
        encoding="utf-8",
    )
    (wdir / "config/kinematics.yaml").write_text(
        "kinematics:\n  kinematic_invariants:\n    - [s, 2]\n    - [mb, 1]\n"
        "  scalarproduct_rules:\n    - [[p1, p1], s]\n",
        encoding="utf-8",
    )
    (wdir / "jobs.yaml").write_text(
        "jobs:\n  - reduce_sectors:\n      reduce:\n        - {topologies: [topoKeep], sectors: [1], r: 2, s: 0, d: 1}\n"
        "      select_integrals:\n        select_mandatory_list:\n          - [topoKeep, myintegrals]\n"
        "      preferred_masters: preferred_masters\n      integral_ordering: 5\n      run_firefly: true\n",
        encoding="utf-8",
    )
    (wdir / "myintegrals").write_text("topoKeep[2]\ntopoKeep[1]\n", encoding="utf-8")
    (wdir / "preferred_masters").write_text("topoKeep[1]\n", encoding="utf-8")

    apply_kinematics_mode(wdir, "numeric_point", {"s": "36", "mb": "2"})
    run_minimal_closure_loop(wdir, probe_fn=lambda *_: {"closed": True})

    kin_after = yaml.safe_load((wdir / "config/kinematics.yaml").read_text(encoding="utf-8"))["kinematics"]
    rs_after = yaml.safe_load((wdir / "jobs.yaml").read_text(encoding="utf-8"))["jobs"][0]["reduce_sectors"]
    assert kin_after.get("symbol_to_replace_by_one") == "mb"
    assert rs_after.get("preferred_masters") == "preferred_masters"
    assert rs_after.get("integral_ordering") == 5
    assert rs_after.get("run_firefly") is True
    assert rs_after["reduce"][0]["d"] == 1

    # 2. optimize_kira_family_dir rolls back atomically on mid-flight kinematics ValueError
    pdir = tmp_path / "atomic_rollback"
    (pdir / "config").mkdir(parents=True)
    orig_fam = (
        "integralfamilies:\n  - name: topoAtom\n    loop_momenta: [q1]\n    top_level_sectors: [3]\n"
        "    propagators:\n      - [q1, mb^2]\n      - [q1 - p1, 0]\n"
    )
    orig_kin = (
        "kinematics:\n  kinematic_invariants:\n    - [s, 2]\n    - [mb, 1]\n"
        "  scalarproduct_rules:\n    - [[p1, p1], s]\n"
    )
    orig_jobs = (
        "jobs:\n  - reduce_sectors:\n      reduce:\n        - {topologies: [topoAtom], sectors: [3], r: 3, s: 0}\n"
        "      select_integrals:\n        select_mandatory_list:\n          - [topoAtom, myintegrals]\n"
    )
    orig_myint = "topoAtom[1,1]\n"
    (pdir / "config/integralfamilies.yaml").write_text(orig_fam, encoding="utf-8")
    (pdir / "config/kinematics.yaml").write_text(orig_kin, encoding="utf-8")
    (pdir / "jobs.yaml").write_text(orig_jobs, encoding="utf-8")
    (pdir / "myintegrals").write_text(orig_myint, encoding="utf-8")

    with pytest.raises(ValueError):
        optimize_kira_family_dir(
            pdir,
            kinematics_mode="numeric_point",
            point_rationals={"mb": "2"},  # Missing 's'
            extra_target_integrals=["topoAtom[2,1]"],
        )
    assert (pdir / "config/integralfamilies.yaml").read_text(encoding="utf-8") == orig_fam
    assert (pdir / "config/kinematics.yaml").read_text(encoding="utf-8") == orig_kin
    assert (pdir / "jobs.yaml").read_text(encoding="utf-8") == orig_jobs
    assert (pdir / "myintegrals").read_text(encoding="utf-8") == orig_myint
    assert not (pdir / "kira_minimizer_manifest.json").exists()
    assert list(pdir.rglob("*.abiss_orig")) == []

    # 3. apply_kinematics_mode: reject unscaled bare literal 4, reject dim!=1 ref_mass="s", fold imunit^2 -> -1
    kdir = tmp_path / "kin_cms"
    (kdir / "config").mkdir(parents=True)
    (kdir / "config/integralfamilies.yaml").write_text(
        "integralfamilies:\n  - name: topoK\n    loop_momenta: [q1]\n    top_level_sectors: [1]\n"
        "    propagators:\n      - [q1, mb^2]\n",
        encoding="utf-8",
    )
    (kdir / "config/kinematics.yaml").write_text(
        "kinematics:\n  kinematic_invariants:\n    - [s, 2]\n    - [mb, 1]\n"
        "  scalarproduct_rules:\n    - [[p1, p1], s]\n    - [[p2, p2], 4]\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError):
        apply_kinematics_mode(kdir, "numeric_point", {"s": "4", "mb": "2"})

    (kdir / "config/kinematics.yaml.abiss_orig").unlink(missing_ok=True)
    (kdir / "config/integralfamilies.yaml.abiss_orig").unlink(missing_ok=True)
    (kdir / "config/kinematics.yaml").write_text(
        "kinematics:\n  kinematic_invariants:\n    - [s, 2]\n    - [mb, 1]\n    - [mw, 1]\n    - [mz, 1]\n"
        "  scalarproduct_rules:\n    - [[p1, p1], s]\n    - [[p3, p3], mw^2*mz^2]\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="dimension"):
        apply_kinematics_mode(kdir, "numeric_point", {"s": "4", "mb": "2", "mw": "2", "mz": "2"}, ref_mass="s")

    res_cms = apply_kinematics_mode(
        kdir, "numeric_point", {"s": "4", "mb": "2", "mw^2": "2 - I", "mz^2": "3 - 2*I"}
    )
    sp_rules = {tuple(lhs): str(rhs) for lhs, rhs in res_cms["scalarproduct_rules"]}
    # (2 - I)*(3 - 2*I) = (6 - 2) - 7*I = 4 - 7*I; divided by mb^4 = 16 -> (1/4 + (-7/16)*imunit)*mb^4
    assert "imunit^2" not in sp_rules[("p3", "p3")]
    assert sp_rules[("p3", "p3")] == "(1/4 + (-7/16)*imunit)*mb^4"

    # 4. postprocess_cms_kira_rules_wl rejects true 1 + imunit^2 pole while allowing removable factor
    bad_cms_file = tmp_path / "bad_cms.m"
    bad_cms_file.write_text("{topoK[2] -> (1/(d*(1 + imunit^2)))*topoK[1]}\n", encoding="utf-8")
    with pytest.raises(ValueError, match="imunit"):
        postprocess_cms_kira_rules_wl(bad_cms_file)

    removable_cms_file = tmp_path / "ok_removable_cms.m"
    removable_cms_file.write_text("{topoK[2] -> ((imunit^3 + imunit)/(1 + imunit^2))*topoK[1]}\n", encoding="utf-8")
    snippet = postprocess_cms_kira_rules_wl(removable_cms_file)
    assert "CMS_IMUNIT_SPECIALIZATION_POLE" in snippet


def test_dot_caps_pareto_staircase_ordering_5_isp_shifts_and_dag_pinching_memo(tmp_path: Path) -> None:
    # 1. SectorBlock dots (`d:`) support & exact seed count on Stage 4 F2_2380_mb_mz 2-block envelope
    s4_blocks = [
        SectorBlock("F2", 506, 9, 7, 9, 3, dots=2),
        SectorBlock("F2", 411, 9, 6, 7, 3, dots=1),
    ]
    assert estimate_kira_seed_count(9, s4_blocks, honor_dot_cap=True) == 106580
    assert estimate_kira_seed_count(9, [(506, 9, 3, 2), (411, 7, 3, 1)]) == 106580
    assert estimate_kira_seed_count(9, [(506, 9, 3), (411, 7, 3)]) == 766335

    jdoc = _build_kira_jobs_doc(
        topology="F2",
        target_filename="myintegrals",
        blocks=s4_blocks,
        use_preferred_masters=True,
        enable_firefly=True,
        conditional_resume=True,
        probe_only=False,
        integral_ordering=5,
    )
    rs = jdoc["jobs"][0]["reduce_sectors"]
    assert rs["preferred_masters"] == "preferred_masters"
    assert rs["integral_ordering"] == 5
    assert rs["reduce"][0]["d"] == 2 and rs["reduce"][1]["d"] == 1

    # Round-trip d: through jobs.yaml and _load_current_blocks_from_family_dir
    rt_dir = tmp_path / "rt_dots"
    rt_dir.mkdir()
    (rt_dir / "jobs.yaml").write_text(_dump_kira_yaml(jdoc), encoding="utf-8")
    reloaded_blocks = _load_current_blocks_from_family_dir(rt_dir, "F2", 9, {})
    assert [(b.sector_id, b.r, b.s, b.dots) for b in reloaded_blocks] == [(506, 9, 3, 2), (411, 7, 3, 1)]

    env_capped = compute_minimal_sector_envelope(["F2[2,1,1,0,0,0,0,0,0]"], cap_dots=True)
    assert env_capped.retained_blocks[0].dots == 1

    # 2. Same-sector Pareto staircase preserved without union-box bloat (36 == 36, not 66)
    incomp = [SectorBlock("T", 3, 3, 2, 4, 0, None), SectorBlock("T", 3, 3, 2, 2, 2, None)]
    pruned_incomp, dom_incomp = prune_dominated_sector_blocks(incomp)
    assert len(pruned_incomp) == 2 and len(dom_incomp) == 0
    assert estimate_kira_seed_count(3, pruned_incomp) == estimate_kira_seed_count(3, incomp) == 36

    # 3. Multi-dominator subsector escalation strictly increases seeds (no 204 -> 204 no-op loop)
    esc_dir = tmp_path / "esc_multi_dom"
    (esc_dir / "config").mkdir(parents=True)
    (esc_dir / "config/integralfamilies.yaml").write_text(
        "integralfamilies:\n  - name: T\n    loop_momenta: [q1]\n    top_level_sectors: [3, 5]\n"
        "    propagators:\n      - [q1, mb^2]\n      - [q1-p1, 0]\n      - [q1-p2, 0]\n",
        encoding="utf-8",
    )
    win_blocks = [SectorBlock("T", 3, 3, 2, 4, 1, None), SectorBlock("T", 5, 3, 2, 8, 2, None)]
    j_esc = _build_kira_jobs_doc(
        topology="T",
        target_filename="myintegrals",
        blocks=win_blocks,
        use_preferred_masters=False,
        enable_firefly=False,
        conditional_resume=True,
        probe_only=False,
        integral_ordering=5,
    )
    (esc_dir / "jobs.yaml").write_text(_dump_kira_yaml(j_esc), encoding="utf-8")
    (esc_dir / "jobs_probe.yaml").write_text(_dump_kira_yaml(j_esc), encoding="utf-8")
    (esc_dir / "myintegrals").write_text("T[1,1,0]\nT[1,0,1]\n", encoding="utf-8")
    (esc_dir / "kira_minimizer_manifest.json").write_text(
        json.dumps({"topology": "T", "propagator_count": 3, "target_filename": "myintegrals", "options": {"integral_ordering": 5}}),
        encoding="utf-8",
    )
    esc_res = run_minimal_closure_loop(
        esc_dir, max_escalations=1, probe_fn=lambda *_: {"closed": False, "unclosed_targets": ["T[3,0,0]"]}
    )
    seed_hist = [h["seed_estimate"] for h in esc_res["history"]]
    assert seed_hist[1] > seed_hist[0] == 204

    # 4. _isp_canonical_key canonicalizes shifted + slot-swapped ISPs at L=1, L=2 (M1), and L=3
    f_l1_a = CanonicalFamilySpec(
        "l1_a", ("q1",), ("p1",),
        (PropagatorDef("q1", "mb"), PropagatorDef("q1 + p1", "mb"), PropagatorDef("q1 + 2*p1", "mb")),
        scalar_product_rules={"p1^2": "s"},
    )
    f_l1_b = CanonicalFamilySpec(
        "l1_b", ("q1",), ("p1",),
        (PropagatorDef("q1", "mb"), PropagatorDef("q1 - p1", "mb"), PropagatorDef("q1 + p1", "mb")),
        scalar_product_rules={"p1^2": "s"},
    )
    assert (
        classify_integral_in_family(precompile_family_context(f_l1_a), (1, 1, -1))["canon_exact_id"]
        == classify_integral_in_family(precompile_family_context(f_l1_b), (1, 1, -1))["canon_exact_id"]
    )

    f_l2_a = CanonicalFamilySpec(
        "l2_a", ("q1", "q2"), ("p1", "p2", "p3"),
        (
            PropagatorDef("q1", "0"),
            PropagatorDef("q2", "mb"),
            PropagatorDef("q1 - q2", "mb"),
            PropagatorDef("q1 - p1", "0"),
            PropagatorDef("q2 - p3", "0"),
            PropagatorDef("q1 - p3", "0"),
        ),
        scalar_product_rules=SP_RULES_4PT_MASSIVE,
        momentum_conservation=CONS_4PT,
    )
    f_l2_b = CanonicalFamilySpec(
        "l2_b", ("q1", "q2"), ("p1", "p2", "p3"),
        (
            PropagatorDef("q1", "0"),
            PropagatorDef("q2", "mb"),
            PropagatorDef("q1 - q2 + p1", "mb"),
            PropagatorDef("q1 + p1", "0"),
            PropagatorDef("q2 - p3", "0"),
            PropagatorDef("q1 + p1 - p3", "0"),
        ),
        scalar_product_rules=SP_RULES_4PT_MASSIVE,
        momentum_conservation=CONS_4PT,
    )
    assert (
        classify_integral_in_family(precompile_family_context(f_l2_a), (1, 1, 1, 1, 1, -1))["canon_exact_id"]
        == classify_integral_in_family(precompile_family_context(f_l2_b), (1, 1, 1, 1, 1, -1))["canon_exact_id"]
    )

    f_l3_a = CanonicalFamilySpec(
        "l3_a", ("q1", "q2", "q3"), ("p1",),
        tuple(PropagatorDef(x, "mb") for x in ("q1", "q2", "q3", "q1 + p1")),
        scalar_product_rules={"p1^2": "s"},
    )
    f_l3_b = CanonicalFamilySpec(
        "l3_b", ("q1", "q2", "q3"), ("p1",),
        tuple(PropagatorDef(x, "mb") for x in ("q1 + p1", "q2", "q3", "q1 + 2*p1")),
        scalar_product_rules={"p1^2": "s"},
    )
    assert (
        classify_integral_in_family(precompile_family_context(f_l3_a), (1, 1, 1, -1))["canon_exact_id"]
        == classify_integral_in_family(precompile_family_context(f_l3_b), (1, 1, 1, -1))["canon_exact_id"]
    )

    # 5. compute_minimal_top_sector_dag exact polynomial pinching & 100% coverage
    ctx_box = precompile_family_context(
        CanonicalFamilySpec(
            "dag_box", ("q1", "q2"), ("p1", "p2", "p3"), _make_box_props("mb", "mz", "mb"),
            scalar_product_rules=SP_RULES_4PT_MASSIVE, momentum_conservation=CONS_4PT,
        )
    )
    items_dag = [
        classify_integral_in_family(ctx_box, (1, 1, 1, 1, 1, 1, 1, 0, 0)),
        classify_integral_in_family(ctx_box, (1, 1, 1, 0, 0, 1, 0, 0, 0)),
        classify_integral_in_family(ctx_box, (0, 1, 1, 0, 1, 0, 1, 0, 0)),
    ]
    dag = compute_minimal_top_sector_dag(items_dag, {"dag_box": ctx_box}, mode="exact")
    assert dag["coverage_verified_100pct"] is True
    assert dag["minimal_top_sector_count"] == 1
