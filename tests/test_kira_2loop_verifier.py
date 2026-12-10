"""Offline unit tests for 2-loop Kira basis-independent equivalence & Laurent verifiers."""
from __future__ import annotations

from fractions import Fraction
import json
import os
from pathlib import Path
import time

import mpmath as mp
import pytest

from hep_agent.kira_2loop_verifier import (
    AMFLOW2_2LOOP_WLS,
    DEFAULT_D_SAMPLES,
    LAURENT_2LOOP_ORDERS,
    VERIFY_2LOOP_WLS,
    compute_matched_digits,
    mu_bridge_power,
    run_wolfram_2loop_verification,
    run_wolfram_amflow2_2loop,
    summarize_benchmark_comparison,
    theorem1_abiss_measure_factor,
    verify_2loop_laurent_series_python,
    verify_basis_transfer_equivalence_python,
)
from hep_agent.symbolic_audit import _FORBIDDEN_PATCH_SNIPPETS, _check_wolfram_delimiters


def test_wolfram_scripts_exist_and_are_delimiter_balanced() -> None:
    for wls_path in (VERIFY_2LOOP_WLS, AMFLOW2_2LOOP_WLS):
        assert wls_path.is_file(), f"Missing Wolfram script: {wls_path}"
        source = wls_path.read_text(encoding="utf-8")
        # Raises ValueError on any unbalanced (), [], {}, string literal, or (* ... *) comment.
        _check_wolfram_delimiters(source)
        assert "$AllowInternet = False;" in source
        assert "Developer`ReadRawJSONFile" in source
        assert '"RawJSON"' in source
        for snippet in _FORBIDDEN_PATCH_SNIPPETS:
            assert snippet not in source, f"Forbidden snippet {snippet!r} found in {wls_path.name}"


def test_theorem1_two_loop_abiss_measure_identity() -> None:
    with mp.workdps(90):
        eps_val = mp.mpf(3) / mp.mpf(29)
        for d0 in (4, 6, 8):
            got = theorem1_abiss_measure_factor(d0, eps_val, loop_order=2, dps=85)
            expected = -mp.power(mp.pi, mp.mpf(d0) - 2 * eps_val)
            assert compute_matched_digits(got, expected, max_digits=70.0) == pytest.approx(70.0)


def test_theorem2_dim6_mu2_and_dim8_mu4_normalization_bridge() -> None:
    assert mu_bridge_power(4, loop_order=2) == 0
    assert mu_bridge_power(6, loop_order=2) == 2
    assert mu_bridge_power(8, loop_order=2) == 4
    assert mu_bridge_power(6, loop_order=1) == 1
    assert mu_bridge_power(8, loop_order=1) == 2

    masters = [
        "userIntegral[BOX$C1$37, {mb}, 1, 1, 0, 0, 0, 0, 1, 0, 0]",
        "userIntegral[BOX$C1$37, {mb}, 1, 1, 0, 0, 0, 1, 1, 0, 0]",
    ]
    # Current Abiss.m (2026-08-31): no 1/mu^2 in dim6, only overall \[Mu]^(4*eps)
    fresh_dim6 = [
        r"\[Mu]^(4*eps) * (3*d - 10) / ((d - 4) * s)",
        r"\[Mu]^(4*eps) * (d - 2) * mb^2 / ((d - 4)^2 * s^2)",
    ]
    # Archived Abiss.m (2026-02-09): carried extra (1/(Pi*\[Mu]))^2 -> \[Mu]^(-2) in dim6
    arch_dim6 = [
        r"\[Mu]^(-2 + 4*eps) * (3*d - 10) / ((d - 4) * s)",
        r"\[Mu]^(-2 + 4*eps) * (d - 2) * mb^2 / ((d - 4)^2 * s^2)",
    ]

    t0 = time.perf_counter()
    ok_d6 = verify_basis_transfer_equivalence_python(
        fresh_masters=masters,
        fresh_coeffs=fresh_dim6,
        arch_masters=masters,
        arch_coeffs=arch_dim6,
        d0=6,
        loop_order=2,
        archive_uses_legacy_mu=True,
        symbol_values={"mu": "209/50"},
    )
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    assert elapsed_ms < 50.0
    assert ok_d6.passed is True
    assert ok_d6.mu_bridge_power == 2
    assert ok_d6.basis_changed is False
    assert ok_d6.residual == Fraction(0)
    assert len(ok_d6.sample_evaluations) == len(DEFAULT_D_SAMPLES)

    # Omitting the Theorem 2 mu^2 bridge in dim6 at mu != 1 must be caught immediately!
    missing_mu2 = verify_basis_transfer_equivalence_python(
        fresh_masters=masters,
        fresh_coeffs=fresh_dim6,
        arch_masters=masters,
        arch_coeffs=arch_dim6,
        d0=6,
        loop_order=2,
        archive_uses_legacy_mu=False,
        symbol_values={"mu": "209/50"},
    )
    assert missing_mu2.passed is False
    assert missing_mu2.residual > Fraction(0)

    # dim8 (L = 2): current vs archived differs by exact mu^4
    fresh_dim8 = [
        r"\[Mu]^(4*eps) * (d + 2) / (d - 4)",
        r"\[Mu]^(4*eps) * (-7) / ((d - 4) * (s - 4*mb^2))",
    ]
    arch_dim8 = [
        r"\[Mu]^(-4 + 4*eps) * (d + 2) / (d - 4)",
        r"\[Mu]^(-4 + 4*eps) * (-7) / ((d - 4) * (s - 4*mb^2))",
    ]
    ok_d8 = verify_basis_transfer_equivalence_python(
        fresh_masters=masters,
        fresh_coeffs=fresh_dim8,
        arch_masters=masters,
        arch_coeffs=arch_dim8,
        d0=8,
        loop_order=2,
        archive_uses_legacy_mu=True,
        symbol_values={"mu": "17/5"},
    )
    assert ok_d8.passed is True
    assert ok_d8.mu_bridge_power == 4
    assert ok_d8.residual == Fraction(0)

    missing_mu4 = verify_basis_transfer_equivalence_python(
        fresh_masters=masters,
        fresh_coeffs=fresh_dim8,
        arch_masters=masters,
        arch_coeffs=arch_dim8,
        d0=8,
        loop_order=2,
        archive_uses_legacy_mu=False,
        symbol_values={"mu": "17/5"},
    )
    assert missing_mu4.passed is False
    assert missing_mu4.residual > Fraction(0)


def test_nontrivial_ibp_basis_change_permutation_and_1e40_perturbation() -> None:
    """Synthetic 2-loop 2-master sector where M_WG1 = [I_corner, I_dot] and
    M_min = [I_corner, I_isp] are related by T(d) = [[1, 0], [(d-3)/(2*(d-4)), -1/(d-4)]],
    c_min = T(d)^T @ c_WG1, with master order permuted to [I_isp, I_corner].
    """
    m_wg1 = ["I_corner", "I_dot"]
    c_wg1 = [
        "(5*d^2 - 19*d + 18) / ((d - 4)^2 * s)",
        "(3*d - 11) * mb^2 / ((d - 4) * (s - 4*mb^2))",
    ]

    # c_min_unpermuted = T(d)^T @ c_wg1 on [I_corner, I_isp]:
    #   c_corner_min = c_wg1[0] + ((d - 3)/(2*(d - 4))) * c_wg1[1]
    #   c_isp_min    = (-1/(d - 4)) * c_wg1[1]
    c_corner_min = f"({c_wg1[0]}) + ((d - 3)/(2*(d - 4))) * ({c_wg1[1]})"
    c_isp_min = f"(-1/(d - 4)) * ({c_wg1[1]})"

    # Permute master order in the optimized minimal reduction output:
    m_min_permuted = ["I_isp", "I_corner"]
    c_min_permuted = [c_isp_min, c_corner_min]

    # 1. Without IBP bridge rules, naive/unbridged comparison fails cleanly:
    unbridged = verify_basis_transfer_equivalence_python(
        fresh_masters=m_min_permuted,
        fresh_coeffs=c_min_permuted,
        arch_masters=m_wg1,
        arch_coeffs=c_wg1,
        d0=4,
        loop_order=2,
    )
    assert unbridged.naive_positional_matches is False
    assert unbridged.basis_changed is True
    assert unbridged.passed is False
    assert unbridged.residual > Fraction(0)

    # 2. With the Kira IBP bridge rule I_dot -> (d-3)/(2*(d-4))*I_corner - 1/(d-4)*I_isp,
    #    T(d) is reconstructed onto the permuted target basis and residual == 0 identically!
    ibp_bridge = {
        "I_dot": "((d - 3)*I_corner - 2*I_isp) / (2*(d - 4))",
    }
    bridged = verify_basis_transfer_equivalence_python(
        fresh_masters=m_min_permuted,
        fresh_coeffs=c_min_permuted,
        arch_masters=m_wg1,
        arch_coeffs=c_wg1,
        d0=4,
        loop_order=2,
        bridge_rules=ibp_bridge,
    )
    assert bridged.passed is True
    assert bridged.basis_changed is True
    assert bridged.master_order_permuted is True
    assert bridged.naive_positional_matches is False
    assert bridged.residual == Fraction(0)
    assert bridged.common_masters == ["I_isp", "I_corner"]

    # Verify reconstructed T(d) at d = 101/23 on columns [I_isp, I_corner]:
    # Row 0 (I_corner): [0, 1]
    # Row 1 (I_dot):    [-1/(d-4), (d-3)/(2*(d-4))] at d = 101/23 -> [-23/9, 32/9]
    d0_sample = Fraction(101, 23)
    expected_t_row1 = [
        str(-Fraction(1, 1) / (d0_sample - 4)),
        str((d0_sample - 3) / (2 * (d0_sample - 4))),
    ]
    assert bridged.transfer_matrix_at_first_sample == [["0", "1"], expected_t_row1]

    # Also verify inverse direction: if bridge_rules instead reduces I_isp -> I_corner, I_dot,
    # exact Gauss-Jordan inversion reconstructs the exact same T(d) and residual == 0!
    inverse_ibp_bridge = {
        "I_isp": "((d - 3)/2)*I_corner - (d - 4)*I_dot",
    }
    bridged_inv = verify_basis_transfer_equivalence_python(
        fresh_masters=m_min_permuted,
        fresh_coeffs=c_min_permuted,
        arch_masters=m_wg1,
        arch_coeffs=c_wg1,
        d0=4,
        loop_order=2,
        bridge_rules=inverse_ibp_bridge,
    )
    assert bridged_inv.passed is True
    assert bridged_inv.basis_changed is True
    assert bridged_inv.residual == Fraction(0)
    assert bridged_inv.transfer_matrix_at_first_sample == [["0", "1"], expected_t_row1]

    # 3. Deliberate 10^-40 perturbation in one coefficient must be caught with zero float loss!
    c_min_perturbed = [c_isp_min + " + 1e-40", c_corner_min]
    perturbed = verify_basis_transfer_equivalence_python(
        fresh_masters=m_min_permuted,
        fresh_coeffs=c_min_perturbed,
        arch_masters=m_wg1,
        arch_coeffs=c_wg1,
        d0=4,
        loop_order=2,
        bridge_rules=ibp_bridge,
    )
    assert perturbed.passed is False
    assert perturbed.residual == Fraction(1, 10**40)


def test_same_basis_permuted_order_sets_basis_changed_false_and_handles_cms_imunit() -> None:
    m_arch = ["I_1", "I_2"]
    c_arch = ["1 / (1 - I*(d - 4))", "(d - 2) / mz"]
    m_fresh = ["I_2", "I_1"]
    c_fresh = ["(d - 2) / mz", "(1 + imunit*(d - 4)) / (1 + (d - 4)^2)"]

    res = verify_basis_transfer_equivalence_python(
        fresh_masters=m_fresh,
        fresh_coeffs=c_fresh,
        arch_masters=m_arch,
        arch_coeffs=c_arch,
        d0=4,
        loop_order=2,
    )
    assert res.passed is True
    assert res.basis_changed is False
    assert res.master_order_permuted is True
    assert res.naive_positional_matches is False
    assert res.residual == Fraction(0)


def test_5_order_laurent_matched_digits_and_exact_zero_poles() -> None:
    # Exact 0 == 0 and sub-zero_floor poles
    assert compute_matched_digits(0j, 0j) == pytest.approx(70.0)
    assert compute_matched_digits("0", "0") == pytest.approx(70.0)
    assert compute_matched_digits("1e-68 - 3e-69j", "0") == pytest.approx(70.0)
    # Spurious pole when archive is 0 must fail cleanly with 0.0 matched digits
    assert compute_matched_digits("1e-30", "0") == pytest.approx(0.0)

    # High-precision 42-digit agreement (>= 35 digits) vs 26-digit agreement (< 35 digits)
    with mp.workdps(90):
        base = mp.pi**4 + mp.mpc(0, 1) * mp.zeta(3)
        good_42 = base * (1 + mp.mpf("1e-42"))
        bad_26 = base * (1 + mp.mpf("1e-26"))
        assert compute_matched_digits(good_42, base) == pytest.approx(42.0, abs=0.05)
        assert compute_matched_digits(bad_26, base) == pytest.approx(26.0, abs=0.05)

        mu_val = mp.mpf(209) / mp.mpf(50)
        arch_d4 = {
            -4: mp.mpf(0),
            -3: mp.mpc("-12.345678901234567890123456789012345678901234567890123", "4.5"),
            -2: mp.pi**3 - mp.mpc(0, 7),
            -1: -mp.zeta(3) * mp.mpf(19),
            0: mp.pi**4 / 7 + mp.mpc(0, 1) * mp.log(2) * 11,
        }
        arch_d6 = {
            -4: mp.mpf(0),
            -3: mp.mpf(0),
            -2: mp.mpf(3) / mp.mpf(13),
            -1: mp.pi**2 / 5 - mp.mpc(0, 2),
            0: mp.zeta(5) * 3 + mp.mpc(0, 1) * mp.pi,
        }
        # Fresh current Abiss.m includes mu^2 inside dim6 directly:
        fresh_d4 = {pw: val * (1 + (mp.mpf("1e-45") if pw == 0 else 0)) for pw, val in arch_d4.items()}
        fresh_d6 = {pw: (mu_val**2) * val for pw, val in arch_d6.items()}

        ver_ok = verify_2loop_laurent_series_python(
            fresh_by_d0={4: fresh_d4, 6: fresh_d6},
            arch_by_d0={4: arch_d4, 6: arch_d6},
            mu=Fraction(209, 50),
            loop_order=2,
            min_required_digits=35.0,
        )
        assert ver_ok.passed is True
        assert [r.epsilon_power for r in ver_ok.orders] == list(LAURENT_2LOOP_ORDERS)
        assert ver_ok.orders[0].matched_digits == pytest.approx(70.0)  # eps^-4 exact 0 == 0
        assert ver_ok.min_matched_digits >= 44.5

        # Degrade eps^-1 to 28 digits -> must fail < 35.0 threshold cleanly
        fresh_d4_degraded = dict(fresh_d4)
        fresh_d4_degraded[-1] = arch_d4[-1] + mp.mpf("1e-27")
        ver_fail = verify_2loop_laurent_series_python(
            fresh_by_d0={4: fresh_d4_degraded, 6: fresh_d6},
            arch_by_d0={4: arch_d4, 6: arch_d6},
            mu=Fraction(209, 50),
            loop_order=2,
            min_required_digits=35.0,
        )
        assert ver_fail.passed is False
        assert ver_fail.min_matched_digits < 35.0


def test_summarize_benchmark_comparison_and_confined_wrappers(tmp_path: Path) -> None:
    baseline = {
        "wall_seconds": 140.0,
        "peak_rss_kb": 4_000_000,
        "rule_bytes": 10_000_000,
        "total_equations": 250_000,
    }
    optimized = {
        "wall_seconds": 14.0,
        "peak_rss_kb": 800_000,
        "rule_bytes": 500_000,
        "total_equations": 25_000,
    }
    ver_pass = {
        "passed": True,
        "basis_changed": True,
        "min_matched_digits": 62.4,
        "min_required_digits": 35.0,
    }
    summary = summarize_benchmark_comparison(baseline, optimized, ver_pass)
    assert summary["passed"] is True
    assert summary["speedup_factor"] == pytest.approx(10.0)
    assert summary["peak_rss_reduction_ratio"] == pytest.approx(0.80)
    assert summary["rule_bytes_reduction_ratio"] == pytest.approx(0.95)
    assert summary["equation_reduction_ratio"] == pytest.approx(0.90)
    assert summary["basis_changed"] is True
    assert summary["min_matched_digits"] == pytest.approx(62.4)

    summary_low_digits = summarize_benchmark_comparison(
        baseline,
        optimized,
        {"passed": True, "basis_changed": False, "min_matched_digits": 29.9, "min_required_digits": 35.0},
    )
    assert summary_low_digits["passed"] is False

    # Test confined Wolfram invocation wrappers with an offline stub runner
    orig_home = os.environ.get("HOME")

    def _fake_verify_runner(argv: list[str], cwd: Path, env: dict[str, str]) -> int:
        assert "-noinit" in argv and "-noprompt" in argv and "-script" in argv
        assert Path(env["WOLFRAM_USERBASE"]).is_relative_to(tmp_path.resolve())
        assert Path(env["TMPDIR"]).is_relative_to(tmp_path.resolve())
        assert env.get("HOME") == orig_home
        req = json.loads(Path(env["HEP_VERIFY_2L_REQUEST"]).read_text(encoding="utf-8"))
        assert req["loop_order"] == 2
        Path(env["HEP_VERIFY_2L_REPORT"]).write_text(
            json.dumps({"passed": True, "basis_changed": True, "min_matched_digits": 68.5}),
            encoding="utf-8",
        )
        return 0

    rep_verify = run_wolfram_2loop_verification(
        tmp_path,
        {"loop_order": 2, "channels": {}},
        job_id="unit-verify-2l",
        command_runner=_fake_verify_runner,
    )
    assert rep_verify["passed"] is True
    assert rep_verify["basis_changed"] is True
    assert rep_verify["min_matched_digits"] == pytest.approx(68.5)

    def _fake_amflow_runner(argv: list[str], cwd: Path, env: dict[str, str]) -> int:
        assert "-noinit" in argv and "-noprompt" in argv
        assert env["HEP_AMFLOW2_PATH"].endswith("AMFlow.m")
        req = json.loads(Path(env["HEP_AMFLOW2_2L_REQUEST"]).read_text(encoding="utf-8"))
        assert req["family_name"] == "BOX$C1$37_mb"
        (cwd / "amflow2_2loop_values.wl").write_text("<|4 -> {}, 6 -> {}|>\n", encoding="utf-8")
        Path(env["HEP_AMFLOW2_2L_REPORT"]).write_text(
            json.dumps({"passed": True, "active_d0s": [4, 6]}),
            encoding="utf-8",
        )
        return 0

    rep_amf = run_wolfram_amflow2_2loop(
        tmp_path,
        {"family_name": "BOX$C1$37_mb", "active_d0s": [4, 6]},
        job_id="unit-amf2-2l",
        command_runner=_fake_amflow_runner,
    )
    assert rep_amf["passed"] is True
    assert Path(rep_amf["values_wl_path"]).is_file()


def test_pole_avoidance_projective_3to2_bridge_and_wolfram_precision_marks() -> None:
    # 1. Pole at d = 101/23 in denominator (23*d - 101): fallback sample 109/23 kicks in cleanly
    m_list = ["I_1"]
    c_pole = ["(d + 5) / (23*d - 101)"]
    pole_res = verify_basis_transfer_equivalence_python(
        fresh_masters=m_list,
        fresh_coeffs=c_pole,
        arch_masters=m_list,
        arch_coeffs=c_pole,
        d0=4,
        loop_order=2,
    )
    assert pole_res.passed is True
    assert pole_res.residual == Fraction(0)
    assert len(pole_res.sample_evaluations) == 3
    assert "101/23" not in [ev.d_sample for ev in pole_res.sample_evaluations]

    # 2. Projective 3 -> 2 non-square basis reduction (|M_arch| = 3 -> |M_common| = 2)
    #    with 2-step transitive IBP rules: I_extra -> I_dot + I_corner, I_dot -> ...
    m_arch_3 = ["I_corner", "I_dot", "I_extra"]
    c_arch_3 = ["7 / (d - 4)", "3*d / (d - 4)", "(-5) / ((d - 4) * s)"]
    bridge_3to2 = {
        "I_extra": "((d - 2)/(d - 4))*I_dot + 2*I_corner",
        "I_dot": "((d - 3)/(2*(d - 4)))*I_corner - (1/(d - 4))*I_isp",
    }
    # Effective I_extra = ((d-2)/(d-4))*(((d-3)/(2*(d-4)))*I_corner - (1/(d-4))*I_isp) + 2*I_corner
    c_corner_2 = (
        f"({c_arch_3[0]}) + ((d - 3)/(2*(d - 4)))*({c_arch_3[1]}) + "
        f"(((d - 2)*(d - 3))/(2*(d - 4)^2) + 2)*({c_arch_3[2]})"
    )
    c_isp_2 = f"(-1/(d - 4))*({c_arch_3[1]}) + (-(d - 2)/(d - 4)^2)*({c_arch_3[2]})"

    proj_res = verify_basis_transfer_equivalence_python(
        fresh_masters=["I_corner", "I_isp"],
        fresh_coeffs=[c_corner_2, c_isp_2],
        arch_masters=m_arch_3,
        arch_coeffs=c_arch_3,
        d0=4,
        loop_order=2,
        bridge_rules=bridge_3to2,
    )
    assert proj_res.passed is True
    assert proj_res.basis_changed is True
    assert proj_res.residual == Fraction(0)
    assert len(proj_res.transfer_matrix_at_first_sample) == 3
    assert len(proj_res.transfer_matrix_at_first_sample[0]) == 2

    # 3. Wolfram accuracy-zero and precision-mark InputForm strings in compute_matched_digits
    assert compute_matched_digits("0``70.", "0``72.5") == pytest.approx(70.0)
    wl_a = "9.86960440108935861883449099987615113531369940724079`70.*^-3"
    wl_b = "9.86960440108935861883449099987615113531369940724000`70.*^-3"
    assert compute_matched_digits(wl_a, wl_b) > 45.0

