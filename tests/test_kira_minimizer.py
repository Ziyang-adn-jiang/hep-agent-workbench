"""Comprehensive unit tests for src/hep_agent/kira_minimizer.py."""
from __future__ import annotations

from fractions import Fraction
import itertools
import json
from pathlib import Path
import pytest
import yaml

from hep_agent.kira_minimizer import (
    KiraIntegral,
    SectorBlock,
    apply_kinematics_mode,
    check_exported_rule_closure,
    compute_minimal_sector_envelope,
    estimate_kira_seed_count,
    format_sector_binary_lsb,
    optimize_kira_family_dir,
    parse_kira_integrals,
    parse_sector_spec,
    postprocess_cms_kira_rules_wl,
    prune_dominated_sector_blocks,
    rank_preferred_masters,
    run_minimal_closure_loop,
    write_preferred_masters_file,
)


def _write_abiss_family_fixture(
    family_dir: Path,
    *,
    topo: str,
    loop_momenta: list[str],
    top_level_sectors: list[int | str],
    propagators: list[list[object]],
    kinematic_invariants: list[list[object]],
    scalarproduct_rules: list[list[object]],
    myintegrals_lines: list[str],
) -> Path:
    (family_dir / "config").mkdir(parents=True, exist_ok=True)
    (family_dir / "config/integralfamilies.yaml").write_text(
        yaml.safe_dump(
            {
                "integralfamilies": [
                    {
                        "name": topo,
                        "loop_momenta": loop_momenta,
                        "top_level_sectors": top_level_sectors,
                        "propagators": propagators,
                    }
                ]
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    (family_dir / "config/kinematics.yaml").write_text(
        yaml.safe_dump(
            {
                "kinematics": {
                    "incoming_momenta": ["p1", "p2"],
                    "outgoing_momenta": ["p3", "p4"],
                    "momentum_conservation": ["p4", "p1 + p2 - p3"],
                    "kinematic_invariants": kinematic_invariants,
                    "scalarproduct_rules": scalarproduct_rules,
                }
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    (family_dir / "jobs.yaml").write_text(
        yaml.safe_dump(
            {
                "jobs": [
                    {
                        "reduce_sectors": {
                            "reduce": [
                                {
                                    "topologies": [topo],
                                    "sectors": top_level_sectors,
                                    "r": 9,
                                    "s": 3,
                                }
                            ],
                            "select_integrals": {
                                "select_mandatory_recursively": [
                                    {"topologies": [topo], "sectors": top_level_sectors, "r": 9, "s": 3}
                                ]
                            },
                            "run_symmetries": True,
                            "run_initiate": True,
                            "run_triangular": True,
                            "run_back_substitution": True,
                        }
                    }
                ]
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    (family_dir / "export.yaml").write_text(
        yaml.safe_dump(
            {"jobs": [{"kira2math": {"target": [[topo, "myintegrals"]]}}]},
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    (family_dir / "myintegrals").write_text("\n".join(myintegrals_lines) + "\n", encoding="utf-8")
    return family_dir


def test_parse_box_c1_37_162_targets_and_box_a2_6820_isp_formats(tmp_path: Path) -> None:
    # Build 162 unique targets in active subsectors of BOX$C1$37 (sectors 67 and 99 and subsectors)
    # matching the 143 (dim4) + 19 (dim6) = 162 target structure of Contribution_73_2.
    c1_lines: list[str] = ["# ABISS generated targets for BOX$C1$37_mb", ""]
    generated_tuples: list[tuple[int, ...]] = []
    # Active propagators on {0, 1, 5, 6} -> sector_id = 1 + 2 + 32 + 64 = 99
    for d0 in (1, 2, 3):
        for d1 in (1, 2, 3):
            for d5 in (0, 1, 2):
                for d6 in (1, 2, 3):
                    for isp2 in (0, -1, -2):
                        for isp3 in (0, -1):
                            if len(generated_tuples) < 162:
                                generated_tuples.append((d0, d1, isp2, isp3, 0, d5, d6, 0, 0))
    assert len(generated_tuples) == 162

    for idx, tup in enumerate(generated_tuples):
        if idx % 5 == 0:
            c1_lines.append(f"userIntegral[BOX$C1$37, {{mb}}, {', '.join(str(x) for x in tup)}]")
        else:
            c1_lines.append(f"BOX$C1$37[{', '.join(str(x) for x in tup)}] # target {idx}")
    # Add deliberate duplicates in both formats and Wolfram comments
    c1_lines.append("(* duplicate check *)")
    c1_lines.append(f"BOX$C1$37[{','.join(str(x) for x in generated_tuples[0])}]")
    c1_lines.append(f"userIntegral[BOX$C1$37, {{mb}}, {', '.join(str(x) for x in generated_tuples[1])}]")

    myint_file = tmp_path / "myintegrals"
    myint_file.write_text("\n".join(c1_lines) + "\n", encoding="utf-8")

    parsed_c1 = parse_kira_integrals(myint_file)
    assert len(parsed_c1) == 162
    assert [p.indices for p in parsed_c1] == generated_tuples
    assert all(p.topology == "BOX$C1$37" and p.propagator_count == 9 for p in parsed_c1)

    # Check BOX$A2$6820 with '$' in name, dual masses {mb, mz}, negative ISPs, and scaleless 0-sector
    a2_text = """
    # Mixed QCD-EW Z-boson 2-loop family
    Global`userIntegral[Global`BOX$A2$6820, {mb, mz}, 1, 0, 0, 0, 0, 0, 0, 0, 1]
    BOX$A2$6820[0, 1, 1, 0, 0, 1, -1, 2, -2]
    BOX$A2$6820[0, 0, -1, 0, 0, 0, 0, 0, 0]
    """
    parsed_a2 = parse_kira_integrals(a2_text)
    assert len(parsed_a2) == 3

    first = parsed_a2[0]
    assert first.topology == "BOX$A2$6820"
    assert first.masses == ("mb", "mz")
    assert first.sector_id == (1 << 0) + (1 << 8) == 257
    assert first.sector_binary == "b100000001"
    assert first.sector_binary_lsb == "b100000001"
    assert parse_sector_spec(first.sector_binary) == 257
    assert first.t == 2 and first.r == 2 and first.dots == 0 and first.s == 0

    second = parsed_a2[1]
    assert second.sector_id == (1 << 1) + (1 << 2) + (1 << 5) + (1 << 7) == 166
    assert second.t == 4
    assert second.r == 1 + 1 + 1 + 2 == 5
    assert second.dots == 1
    assert second.s == 1 + 2 == 3

    zero_sec = parsed_a2[2]
    assert zero_sec.sector_id == 0
    assert zero_sec.sector_binary == "b000000000"
    assert zero_sec.t == 0 and zero_sec.r == 0 and zero_sec.s == 1

    with pytest.raises(ValueError, match="Inconsistent propagator count"):
        parse_kira_integrals("BOX$A2$6820[1, 0, 1]\nBOX$A2$6820[1, 0, 1, 0]\n")


def test_box_a1_293_prunes_32mi_top_sector_with_massive_seed_reduction() -> None:
    # Real Contribution_79_2 structure on BOX$A1$293:
    # Active targets live strictly inside subsectors of:
    #   sec_166 = 166 (MSB b010100110, LSB b011001010, t=4)
    #   sec_289 = 289 (MSB b100100001, LSB b100001001, t=3)
    # Notice 166 | 289 == 423 (Kira LSB bitstring b111001011), while full 9-prop family is 511!
    lines = [
        # The 6 genuine D0=4 master integrals of Contribution_79_2:
        "userIntegral[BOX$A1$293, {mb}, 1, 0, 0, 0, 0, 0, 0, 0, 1]",  # sec 257 (sub of 289)
        "userIntegral[BOX$A1$293, {mb}, 0, 1, 1, 0, 0, 0, 0, 1, 0]",  # sec 134 (sub of 166)
        "userIntegral[BOX$A1$293, {mb}, 0, 1, 1, 0, 0, 1, 0, 0, 0]",  # sec 38  (sub of 166)
        "userIntegral[BOX$A1$293, {mb}, 0, 1, 1, 0, 0, 1, 0, 1, 0]",  # sec 166 (MSB b010100110)
        "userIntegral[BOX$A1$293, {mb}, 0, 1, 2, 0, 0, 1, 0, 0, 0]",  # sec 38, r=4
        "userIntegral[BOX$A1$293, {mb}, 1, 0, 0, 0, 0, 1, 0, 0, 1]",  # sec 289 (MSB b100100001)
        # High-(r <= 7, s <= 2) targets inside those two branches:
        "BOX$A1$293[0, 2, 2, -1, 0, 2, -1, 1, 0]",  # sec 166, r=7, s=2
        "BOX$A1$293[2, 0, 0, -1, 0, 1, 0, 0, 1]",   # sec 289, r=4, s=1
        "BOX$A1$293[0, 1, 2, 0, -1, 1, 0, 0, 0]",   # sec 38,  r=4, s=1 (dominated by 166)
        "BOX$A1$293[2, 0, 0, 0, 0, 0, -1, 0, 2]",   # sec 257, r=4, s=1 (dominated by 289)
    ]
    integrals = parse_kira_integrals(lines)

    # Verify bitwise relationship between 166, 289, and b111001011 (423)
    assert format_sector_binary_lsb(166 | 289, 9) == "b111001011"
    assert parse_sector_spec("b111001011") == 423

    env_union = compute_minimal_sector_envelope(
        integrals,
        existing_top_sectors=["b111001011"],
    )
    retained_ids = [b.sector_id for b in env_union.retained_blocks]
    assert retained_ids == [166, 289]
    assert list(env_union.top_level_sectors) == [166, 289]
    assert 423 not in retained_ids
    assert env_union.retained_blocks[0].sector_binary_msb == "b010100110"
    assert env_union.retained_blocks[1].sector_binary_msb == "b100100001"
    assert env_union.naive_top_sector == 423
    assert env_union.naive_top_sector_binary_lsb == "b111001011"
    # Dominated subsectors 134, 38, 257 were all pruned cleanly
    assert sorted(b.sector_id for b in env_union.dominated_blocks) == [38, 134, 257]
    assert env_union.naive_seed_estimate == 45815
    assert env_union.minimal_seed_estimate == 10695
    assert env_union.seed_reduction_ratio > 4.2

    # Against a full 9-propagator ABISS top sector (511 = b111111111), reduction ratio is > 35x!
    env_full9 = compute_minimal_sector_envelope(
        integrals,
        existing_top_sectors=["b111111111"],
    )
    assert [b.sector_id for b in env_full9.retained_blocks] == [166, 289]
    assert env_full9.naive_top_sector == 511
    assert env_full9.seed_reduction_ratio > 35.0


def test_dominance_pruning_keeps_high_dot_d8_subsector_without_inflating_parent() -> None:
    # 7-line parent sector (bits 0..6 -> sec_parent = 127) has only r=7, s=1,
    # while a 4-line Tarasov D0=8 shifted subsector (bits 0..3 -> sec_d8 = 15) has r=8, s=0,
    # and a 3-line subsector (bits 0..2 -> sec_sub = 7) has r=5, s=1 (dominated by parent).
    lines = [
        "BOX$D8$TEST[1, 1, 1, 1, 1, 1, 1, -1, 0]",  # sec 127 (t=7, r=7, s=1)
        "BOX$D8$TEST[3, 2, 2, 1, 0, 0, 0, 0, 0]",   # sec 15  (t=4, r=8 > 7, s=0) -> D0=8 dots!
        "BOX$D8$TEST[2, 2, 1, 0, 0, 0, 0, -1, 0]",  # sec 7   (t=3, r=5 <= 7, s=1 <= 1) -> dominated!
    ]
    env = compute_minimal_sector_envelope(lines)
    by_sec = {b.sector_id: b for b in env.retained_blocks}

    assert list(by_sec) == [127, 15]
    assert by_sec[127].r == 7 and by_sec[127].s == 1  # Parent NOT inflated to r=8!
    assert by_sec[15].r == 8 and by_sec[15].s == 0    # Subsector keeps localized r=8 block!
    assert [b.sector_id for b in env.dominated_blocks] == [7]
    # Geometric top_level_sectors for integralfamilies.yaml has only maximal sector 127
    assert list(env.top_level_sectors) == [127]

    # Exactness cross-check of estimate_kira_seed_count against brute-force Z^P enumeration on P=5
    p_small = 5
    staircase_blocks = [
        SectorBlock("T", sector_id=31, propagator_count=p_small, t=5, r=6, s=2, dots=1),
        SectorBlock("T", sector_id=7, propagator_count=p_small, t=3, r=8, s=0, dots=5),
    ]
    pruned_small, _ = prune_dominated_sector_blocks(staircase_blocks)
    assert len(pruned_small) == 2

    brute_tuples: set[tuple[int, ...]] = set()
    for tup in itertools.product(range(-2, 9), repeat=p_small):
        sec = sum(1 << i for i, n in enumerate(tup) if n > 0)
        if sec == 0:
            continue
        r_val = sum(n for n in tup if n > 0)
        s_val = sum(-n for n in tup if n < 0)
        if any((sec & b.sector_id) == sec and r_val <= b.r and s_val <= b.s for b in pruned_small):
            brute_tuples.add(tup)

    assert estimate_kira_seed_count(p_small, pruned_small) == len(brute_tuples)


def test_apply_kinematics_mode_numeric_point_real_and_cms_complex(tmp_path: Path) -> None:
    # 1. Real kinematics (s, t, mb) -> univariate d with only [mb, 1] + reconstruct_mass: true
    real_dir = _write_abiss_family_fixture(
        tmp_path / "BOX$C1$37_mb",
        topo="BOX$C1$37",
        loop_momenta=["q1", "q2"],
        top_level_sectors=["b110001100"],
        propagators=[
            ["q1", "mb^2"],
            ["q2", 0],
            ["q1 - q2", "mb^2"],
            ["-p1 + q1", "0"],
            ["-p1 + q2", "0"],
            ["-p1 - p2 + q1", "mb^2"],
            ["-p1 - p2 + q2", "0"],
            ["-p3 + q1", "0"],
            ["-p3 + q2", "0"],
        ],
        kinematic_invariants=[["s", 2], ["t", 2], ["mb", 1]],
        scalarproduct_rules=[
            [["p1", "p1"], 0],
            [["p2", "p2"], 0],
            [["p3", "p3"], "mb^2"],
            [["p1 + p2", "p1 + p2"], "s"],
            [["p1 - p3", "p1 - p3"], "t"],
            [["p1 - p4", "p1 - p4"], "2*mb^2 - s - t"],
        ],
        myintegrals_lines=["BOX$C1$37[1,1,0,0,0,1,1,0,0]"],
    )

    res_real = apply_kinematics_mode(
        real_dir,
        "numeric_point",
        {"s": "87362/625", "t": "-43681/2500", "mb": "209/50"},
    )
    assert res_real["ref_mass"] == "mb"
    assert res_real["reconstruct_mass"] is True
    assert res_real["kinematic_invariants"] == [["mb", 1]]

    kin_loaded = yaml.safe_load((real_dir / "config/kinematics.yaml").read_text(encoding="utf-8"))["kinematics"]
    assert kin_loaded["kinematic_invariants"] == [["mb", 1]]
    assert kin_loaded["symbol_to_replace_by_one"] == "mb"
    sp_dict = {tuple(lhs): rhs for lhs, rhs in kin_loaded["scalarproduct_rules"]}
    assert sp_dict[("p1", "p1")] == 0
    assert sp_dict[("p3", "p3")] == "mb^2"
    assert sp_dict[("p1 + p2", "p1 + p2")] == "8*mb^2"
    assert sp_dict[("p1 - p3", "p1 - p3")] == "-mb^2"
    assert sp_dict[("p1 - p4", "p1 - p4")] == "-5*mb^2"

    exp_loaded = yaml.safe_load((real_dir / "export.yaml").read_text(encoding="utf-8"))
    assert exp_loaded["jobs"][0]["kira2math"]["reconstruct_mass"] is True
    assert (real_dir / "config/kinematics.yaml.abiss_orig").is_file()

    # 2. CMS complex mass mz on BOX$A2$6820_mb_mz with algebraic_imunit + Wolfram restoration
    cms_dir = _write_abiss_family_fixture(
        tmp_path / "BOX$A2$6820_mb_mz",
        topo="BOX$A2$6820",
        loop_momenta=["q1", "q2"],
        top_level_sectors=[511],
        propagators=[
            ["q1", "mb^2"],
            ["q2", "mz^2"],
            ["q1 - q2", "mb^2"],
            ["-p1 + q1", "0"],
            ["-p1 + q2", "0"],
            ["-p1 - p2 + q1", "mb^2"],
            ["-p1 - p2 + q2", "mz^2"],
            ["-p3 + q1", "0"],
            ["-p3 + q2", "0"],
        ],
        kinematic_invariants=[["s", 2], ["t", 2], ["mb", 1], ["mz", 1]],
        scalarproduct_rules=[
            [["p1", "p1"], 0],
            [["p2", "p2"], 0],
            [["p3", "p3"], "mb^2"],
            [["p1 + p2", "p1 + p2"], "s"],
            [["p1 - p3", "p1 - p3"], "t"],
        ],
        myintegrals_lines=["BOX$A2$6820[1,1,0,0,0,1,1,0,0]"],
    )

    mz_re = "169260397600865056/20367015097967401"
    mz_im = "-12685777834/10172765829"
    res_cms = apply_kinematics_mode(
        cms_dir,
        kinematics_mode="numeric_point",
        point_rationals={
            "s": "6561",
            "t": "-956",
            "mb": "209/50",
            "mz_sq": (mz_re, mz_im),
        },
        cms_mode="algebraic_imunit",
    )
    mb_sq = Fraction(209, 50) ** 2
    expected_alpha_re = Fraction(mz_re) / mb_sq
    expected_alpha_im = Fraction(mz_im) / mb_sq
    expected_mz_prop = f"({expected_alpha_re} + ({expected_alpha_im})*imunit)*mb^2"

    assert res_cms["kinematic_invariants"] == [["mb", 1], ["imunit", 0]]
    assert res_cms["reconstruct_mass"] is True

    cms_fam = yaml.safe_load((cms_dir / "config/integralfamilies.yaml").read_text(encoding="utf-8"))
    cms_props = cms_fam["integralfamilies"][0]["propagators"]
    assert cms_props[0] == ["q1", "mb^2"]
    assert cms_props[1] == ["q2", expected_mz_prop]
    assert cms_props[6] == ["-p1 - p2 + q2", expected_mz_prop]

    # Also verify string "a - b*I" parsing gives identical result and Wolfram I^2 -> -1 snippet
    res_cms_str = apply_kinematics_mode(
        cms_dir,
        kinematics_mode="numeric_point",
        point_rationals={
            "s": "6561",
            "t": "-956",
            "mb": "209/50",
            "mz_sq": f"{mz_re} - {mz_im.lstrip('-')}*I",
        },
        cms_mode="algebraic_imunit",
    )
    assert res_cms_str["complex_masses"]["mz"] == res_cms["complex_masses"]["mz"]

    wl_snippet = postprocess_cms_kira_rules_wl(cms_dir / "results/BOX$A2$6820/kira_myintegrals.m")
    assert 'Symbol["Global`imunit"] -> I' in wl_snippet
    assert "I^2] -> -1" in wl_snippet
    assert "Together" in wl_snippet

    # Verify cms_mode="keep_complex_mass_symbol" keeps [mz, 1] and "mz^2" while substituting real s, t
    res_keep = apply_kinematics_mode(
        cms_dir,
        kinematics_mode="numeric_point",
        point_rationals={
            "s": "6561",
            "t": "-956",
            "mb": "209/50",
            "mz_sq": (mz_re, mz_im),
        },
        cms_mode="keep_complex_mass_symbol",
    )
    assert res_keep["kinematic_invariants"] == [["mb", 1], ["mz", 1]]
    keep_fam = yaml.safe_load((cms_dir / "config/integralfamilies.yaml").read_text(encoding="utf-8"))
    assert keep_fam["integralfamilies"][0]["propagators"][1] == ["q2", "mz^2"]

    # Switching back to symbolic restores original symbolic kinematics cleanly
    res_sym = apply_kinematics_mode(cms_dir, "symbolic")
    assert res_sym["reconstruct_mass"] is False
    restored_kin = yaml.safe_load((cms_dir / "config/kinematics.yaml").read_text(encoding="utf-8"))
    assert restored_kin["kinematics"]["kinematic_invariants"] == [["s", 2], ["t", 2], ["mb", 1], ["mz", 1]]


def test_preferred_masters_ranks_corner_and_single_isp_before_dotted_propagators(tmp_path: Path) -> None:
    targets = [
        "BOX$A1$293[0, 2, 1, 0, 0, 1, 0, 1, 0]",   # dots=1, s=0 in sector 166
        "BOX$A1$293[0, 1, 3, 0, 0, 1, 0, 1, 0]",   # dots=2, s=0 in sector 166
    ]
    ranked = rank_preferred_masters("BOX$A1$293", targets, max_per_sector=6)
    assert len(ranked) == 6
    # Rank #0 MUST be the corner integral (dots=0, s=0)
    assert ranked[0].indices == (0, 1, 1, 0, 0, 1, 0, 1, 0)
    assert ranked[0].dots == 0 and ranked[0].s == 0
    # Ranks #1..#5 MUST all be single-ISP (dots=0, s=1) on the 5 inactive slots,
    # strictly ahead of any dotted propagator (dots >= 1)
    for cand in ranked[1:]:
        assert cand.sector_id == 166
        assert cand.dots == 0 and cand.s == 1

    # On a fully-occupied sector (all P propagators positive -> 0 ISP slots), corner is #1 and single-dots follow
    top_ranked = rank_preferred_masters("tad4", ["tad4[3, 1, 1, 1]"], max_per_sector=3)
    assert top_ranked[0].indices == (1, 1, 1, 1)
    assert all(c.dots == 1 and c.s == 0 for c in top_ranked[1:])

    out_pref = write_preferred_masters_file(tmp_path / "preferred_masters", ranked)
    re_parsed = parse_kira_integrals(out_pref)
    assert [c.indices for c in re_parsed] == [c.indices for c in ranked]


def test_check_exported_rule_closure_and_minimal_closure_loop(tmp_path: Path) -> None:
    sec_a = (1 << 1) + (1 << 2) + (1 << 5) + (1 << 7)  # 166 (t=4)
    sec_b = (1 << 0) + (1 << 5) + (1 << 8)             # 289 (t=3)
    target_a_corner = "BOX$A1$293[0,1,1,0,0,1,0,1,0]"
    target_a_high = "BOX$A1$293[0,2,1,0,0,1,0,1,0]"    # r=5, s=0 in sec_A
    target_b_corner = "BOX$A1$293[1,0,0,0,0,1,0,0,1]"
    target_b_dot = "BOX$A1$293[1,0,0,0,0,2,0,0,1]"     # r=4, s=0 in sec_B

    fam_dir = _write_abiss_family_fixture(
        tmp_path / "BOX$A1$293_mb",
        topo="BOX$A1$293",
        loop_momenta=["q1", "q2"],
        top_level_sectors=["b111001011"],
        propagators=[
            ["q1", "mb^2"],
            ["q2", 0],
            ["q1 - q2", "mb^2"],
            ["-p1 + q1", 0],
            ["-p1 + q2", 0],
            ["-p1 - p2 + q1", "mb^2"],
            ["-p2 + q1 - q2", 0],
            ["-p3 + q1", 0],
            ["-p3 + q2", "mb^2"],
        ],
        kinematic_invariants=[["s", 2], ["t", 2], ["mb", 1]],
        scalarproduct_rules=[
            [["p1", "p1"], 0],
            [["p2", "p2"], 0],
            [["p3", "p3"], "mb^2"],
            [["p1 + p2", "p1 + p2"], "s"],
            [["p1 - p3", "p1 - p3"], "t"],
        ],
        myintegrals_lines=[target_a_corner, target_a_high, target_b_corner],
    )

    orig_jobs_bytes = (fam_dir / "jobs.yaml").read_bytes()
    orig_fam_bytes = (fam_dir / "config/integralfamilies.yaml").read_bytes()
    orig_myint_bytes = (fam_dir / "myintegrals").read_bytes()

    manifest = optimize_kira_family_dir(
        fam_dir,
        kinematics_mode="numeric_point",
        point_rationals={"s": "87362/625", "t": "-43681/2500", "mb": "209/50"},
        use_preferred_masters=True,
        extra_target_integrals=[f"userIntegral[BOX$A1$293, {{mb}}, 1, 0, 0, 0, 0, 2, 0, 0, 1]"],
    )
    assert manifest["extra_targets_added"] == [target_b_dot]
    assert (fam_dir / "preferred_masters").is_file()
    assert (fam_dir / "jobs_probe.yaml").is_file()

    # Pure-Python rule closure checker: first incomplete, then complete
    results_dir = fam_dir / "results/BOX$A1$293"
    results_dir.mkdir(parents=True, exist_ok=True)
    masters_file = results_dir / "masters"
    masters_file.write_text(f"{target_a_corner} # MI 1\n{target_b_corner} # MI 2\n", encoding="utf-8")
    rule_file = results_dir / "kira_myintegrals.m"

    # Simulated probe_fn: sec_A requires r >= 6 (one +1 bridge escalation above initial r=5),
    # while sec_B closes immediately at its initial r=4 and must remain untouched!
    probe_calls: list[dict[int, tuple[int, int]]] = []

    def simulated_probe(fdir: Path, blocks: list[SectorBlock]) -> None:
        rs_by_sec = {b.sector_id: (b.r, b.s) for b in blocks}
        probe_calls.append(rs_by_sec)
        if rs_by_sec[sec_a][0] < 6:
            # Write partial rule file missing target_a_high
            rule_file.write_text(
                "{\n"
                f"  {target_b_dot} -> ((d - 3)*{target_b_corner})/(2*mb^2)\n"
                "}\n",
                encoding="utf-8",
            )
        else:
            # Write fully closed rule file
            rule_file.write_text(
                "(* Kira exported rules *)\n{\n"
                f"  {target_a_high} -> ((d - 4)*{target_a_corner})/(4*mb^2),\n"
                f"  {target_b_dot} -> ((d - 3)*{target_b_corner})/(2*mb^2)\n"
                "}\n",
                encoding="utf-8",
            )
        return None  # Exercises automatic check_exported_rule_closure inspection!

    loop_res = run_minimal_closure_loop(fam_dir, probe_fn=simulated_probe, max_escalations=3)
    assert loop_res["closed"] is True
    assert loop_res["escalations_used"] == 1
    assert len(probe_calls) == 2
    assert probe_calls[0] == {sec_a: (5, 0), sec_b: (4, 0)}
    assert probe_calls[1] == {sec_a: (6, 0), sec_b: (4, 0)}  # sec_B completely untouched!

    # Verify rewritten jobs.yaml and jobs_probe.yaml match final blocks
    final_jobs = yaml.safe_load((fam_dir / "jobs.yaml").read_text(encoding="utf-8"))
    reduce_list = final_jobs["jobs"][0]["reduce_sectors"]["reduce"]
    assert reduce_list == [
        {"topologies": ["BOX$A1$293"], "sectors": [sec_a], "r": 6, "s": 0},
        {"topologies": ["BOX$A1$293"], "sectors": [sec_b], "r": 4, "s": 0},
    ]

    # Direct check_exported_rule_closure validation on final exported file
    closure_check = check_exported_rule_closure(
        fam_dir / "myintegrals",
        rule_file,
        masters_file,
    )
    assert closure_check["closed"] is True
    assert closure_check["unclosed_targets"] == []
    assert sorted(closure_check["active_masters"]) == sorted([target_a_corner, target_b_corner])

    # Verify *.abiss_orig backups were preserved byte-for-byte throughout optimization & escalations
    assert (fam_dir / "jobs.yaml.abiss_orig").read_bytes() == orig_jobs_bytes
    assert (fam_dir / "config/integralfamilies.yaml.abiss_orig").read_bytes() == orig_fam_bytes
    assert (fam_dir / "myintegrals.abiss_orig").read_bytes() == orig_myint_bytes

    saved_manifest = json.loads((fam_dir / "kira_minimizer_manifest.json").read_text(encoding="utf-8"))
    assert saved_manifest["closure_loop"]["closed"] is True
    assert saved_manifest["closure_loop"]["escalations_used"] == 1


def test_massless_mscale_firefly_cms_keep_mode_and_multi_step_s_escalation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 1. Massless family -> synthesizes [mscale, 1] with reconstruct_mass: true + FireFly job option
    massless_dir = _write_abiss_family_fixture(
        tmp_path / "box$A0$0_0",
        topo="box$A0$0",
        loop_momenta=["q1"],
        top_level_sectors=[15],
        propagators=[
            ["q1", 0],
            ["-p1 + q1", 0],
            ["-p1 - p2 + q1", 0],
            ["-p3 + q1", 0],
        ],
        kinematic_invariants=[["s", 2], ["t", 2]],
        scalarproduct_rules=[
            [["p1", "p1"], 0],
            [["p2", "p2"], 0],
            [["p3", "p3"], 0],
            [["p1 + p2", "p1 + p2"], "s"],
            [["p1 - p3", "p1 - p3"], "t"],
        ],
        myintegrals_lines=[
            "box$A0$0[1, 1, 1, 1]",
            "box$A0$0[1, 2, 0, -1]",  # sec 3 (subsector of 15), r=3, s=1
        ],
    )
    manifest = optimize_kira_family_dir(
        massless_dir,
        kinematics_mode="numeric_point",
        point_rationals={"s": "6561", "t": "-956"},
        enable_firefly=True,
        conditional_resume=False,
    )
    assert manifest["kinematics"]["ref_mass"] == "mscale"
    assert manifest["kinematics"]["synthesized_mscale"] is True
    assert manifest["kinematics"]["kinematic_invariants"] == [["mscale", 1]]

    ff_jobs = yaml.safe_load((massless_dir / "jobs.yaml").read_text(encoding="utf-8"))
    rs_cfg = ff_jobs["jobs"][0]["reduce_sectors"]
    assert rs_cfg["run_firefly"] is True
    assert "run_back_substitution" not in rs_cfg
    assert "conditional" not in rs_cfg

    # 2. Subsector s>0 escalation & honest exhaustion check:
    # Notice sec 3 has target box$A0$0[1,2,0,-1] (s=1), initially retained alongside sec 15 (r=4, s=0).
    steps_seen: list[dict[int, tuple[int, int]]] = []

    def s_escalating_probe(_fdir: Path, blocks: list[SectorBlock]) -> dict[str, object]:
        state = {b.sector_id: (b.r, b.s) for b in blocks}
        steps_seen.append(state)
        # Require sec 3 to escalate twice before closing, while sec 15 stays at (4, 0)
        if state[3][0] < 5:
            return {"closed": False, "unclosed_targets": ["box$A0$0[1,2,0,-1]"]}
        return {"closed": True}

    res = run_minimal_closure_loop(massless_dir, probe_fn=s_escalating_probe, max_escalations=3)
    assert res["closed"] is True
    assert res["escalations_used"] == 2
    assert steps_seen == [
        {15: (4, 0), 3: (3, 1)},
        {15: (4, 0), 3: (4, 2)},  # +1 on both r and s because target had s > 0
        {15: (4, 0), 3: (5, 3)},
    ]

    # 3. Exhausting max_escalations reports closed=False honestly without fabricating closure
    res_fail = run_minimal_closure_loop(
        massless_dir,
        probe_fn=lambda _d, _b: {"closed": False, "unclosed_sector_ids": [15]},
        max_escalations=1,
    )
    assert res_fail["closed"] is False
    assert res_fail["escalations_used"] == 1
    assert res_fail["unclosed_sector_ids"] == [15]

    # 4. Unreduced RHS / identity-on-nonmaster detection in check_exported_rule_closure
    bad_rules = tmp_path / "bad_rules.m"
    masters_txt = tmp_path / "masters"
    masters_txt.write_text("box$A0$0[1,1,1,1]\n", encoding="utf-8")
    bad_rules.write_text(
        "{\n"
        "  box$A0$0[1,2,0,-1] -> (d - 4)*box$A0$0[1,2,0,0]\n"
        "}\n",
        encoding="utf-8",
    )
    bad_check = check_exported_rule_closure(massless_dir / "myintegrals", bad_rules, masters_txt)
    assert bad_check["closed"] is False
    assert bad_check["unclosed_targets"] == ["box$A0$0[1,2,0,-1]"]
    assert bad_check["unreduced_rhs_integrals"] == ["box$A0$0[1,2,0,0]"]

    # 5. Dominated subsector breakout + 2nd-escalation s+=1 when target had s == 0
    dom_dir = _write_abiss_family_fixture(
        tmp_path / "dom_breakout",
        topo="box$dom",
        loop_momenta=["q1"],
        top_level_sectors=[15],
        propagators=[["q1", "mb^2"], ["-p1 + q1", 0], ["-p1 - p2 + q1", 0], ["-p3 + q1", 0]],
        kinematic_invariants=[["s", 2], ["t", 2], ["mb", 1]],
        scalarproduct_rules=[[["p1 + p2", "p1 + p2"], "s"], [["p1 - p3", "p1 - p3"], "t"]],
        myintegrals_lines=[
            "box$dom[1, 1, 1, 1]",  # sec 15 (r=4, s=0)
            "box$dom[2, 1, 0, 0]",  # sec 3  (r=3, s=0) -> initially dominated by sec 15!
        ],
    )
    dom_steps: list[dict[int, tuple[int, int]]] = []

    def dom_probe(_fdir: Path, blocks: list[SectorBlock]) -> dict[str, object]:
        st = {b.sector_id: (b.r, b.s) for b in blocks}
        dom_steps.append(st)
        if st.get(3, (0, 0)) < (6, 1):
            return {"closed": False, "unclosed_targets": ["box$dom[2, 1, 0, 0]"]}
        return {"closed": True}

    dom_res = run_minimal_closure_loop(dom_dir, probe_fn=dom_probe, max_escalations=3)
    assert dom_res["closed"] is True
    assert dom_res["escalations_used"] == 2
    assert dom_steps == [
        {15: (4, 0)},             # Initial: sec 3 dominated by sec 15
        {15: (4, 0), 3: (5, 0)},  # 1st escalation (s==0): sec 3 breaks out at r=5, s=0; sec 15 stays r=4
        {15: (4, 0), 3: (6, 1)},  # 2nd escalation: triggers s+=1 -> (6, 1) while sec 15 stays (4, 0)
    ]

    # 6. HEP_WRITE_ROOT fence enforcement
    fenced_root = tmp_path / "allowed_fence"
    fenced_root.mkdir()
    monkeypatch.setenv("HEP_WRITE_ROOT", str(fenced_root))
    with pytest.raises(ValueError, match="HEP_WRITE_ROOT"):
        write_preferred_masters_file(tmp_path / "outside_fence", ["box$A0$0[1,1,1,1]"])

