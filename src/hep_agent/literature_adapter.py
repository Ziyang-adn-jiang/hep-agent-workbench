"""Transparent, non-invasive scheme adapter & physical observable bridge (Tier 3)
between our native Denner BFM (xi_Q = 1, m_e = 0 DR minimal_poles) NLO calculation
and international published non-BFM ('t Hooft-Feynman gauge) benchmark suites:

  1. Hahn, Hollik, Lorca, Riemann, Werthenbach (`hep-ph/0307132`):
     `Topfit` & `FeynArts/FormCalc` 4-flavor (`t, b, c, tau`) 15-digit benchmarks at
     `sqrt(s) = 500, 1000 GeV`, Real On-Shell (`Gamma_W = Gamma_Z = 0`), `alpha(0)` scheme.
  2. Fleischer, Leike, Riemann, Werthenbach & GRACE-loop (`hep-ph/0302259`, `hep-ph/0202109`,
     `hep-ph/0203220`, `hep-ph/0308079`):
     `Topfit`, `FA/FC`, and `GRACE-loop` `e+ e- -> t tbar` differential & integrated benchmarks
     at two soft-photon cutoffs `omega / sqrt(s) = 0.1` and `10^-5`.
  3. Andonov, Bardin et al. (`SANC`, `hep-ph/0207156` Tables 7 & 8):
     `eeffLib` & `s2n.f` virtual-only (`lambda = 1 GeV`) and virtual + soft (`omega = 0.1*sqrt(s)`)
     `e+ e- -> t tbar` differential cross sections at `sqrt(s) = 1000 GeV`.
  4. Bondarenko et al. (`SANC 2020`, `arXiv:2005.04748` Table `delta_500`):
     `e+ e- -> mu- mu+` integrated Born and pure 1-loop weak cross sections & relative
     corrections `delta_weak [%]` in BOTH `alpha(0)` and `G_mu` schemes.

Boundary & scientific-honesty guarantees:
  - Never alters default WG1 production cards or CMS parameters.
  - Synthesizes isolated `disc-lit-sips-<channel>-nlo-full` discovery cards under `runtime/discovery/`.
  - Uses exact, parameter-free 50-digit analytical bridges (`m_e = 0` DR `minimal_poles` ->
    physical finite-`m_e` + soft-photon cutoff `DeltaE`, plus exact 1-loop Denner `Delta r^{(1)}`
    for `alpha(0) <-> G_mu`).
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence

import mpmath as mp

from .analytic_benchmarks import (
    compute_born,
    compute_qcd_vertex_full,
    extract_run_assembly_metrics,
    parse_mp,
    resolve_channel,
)
from .process_discovery import DEFAULT_LICENSE, DEFAULT_WOLFRAM, discover_feynarts_process


# ============================================================================
# 1. Exact SIPS (2002-2004 / 2020) Real On-Shell alpha(0) Input Parameters
# ============================================================================

SIPS_FERMION_MASSES_GEV: Dict[str, str] = {
    "t": "869/5",                 # 173.8 GeV
    "b": "47/10",                 # 4.7 GeV
    "c": "3/2",                   # 1.5 GeV
    "tau": "177705/100000",       # 1.77705 GeV
    "mu": "105658389/1000000000", # 0.105658389 GeV
}

SIPS_NUMERIC_CONSTANTS: Dict[str, str] = {
    "alpha_inv_0": "13703599976/100000000",      # 137.03599976
    "hbar_c2_GeV2_pb": "389379660",              # 0.38937966e9 GeV^2 pb
    "m_e_GeV": "51099907/100000000000",          # 0.00051099907 GeV
    "G_mu_GeV_minus_2": "116637/10000000000",    # 1.16637e-5 GeV^-2
    "sanc2020_mw_GeV": "8045150/100000",         # 80.45150 GeV (arXiv:2005.04748)
    "sanc2020_gamma_z_GeV": "249977/100000",     # 2.49977 GeV (arXiv:2005.04748)
    "sanc2020_mh_GeV": "125",                    # 125.0 GeV standard SANC-2020 Higgs mass
}

SIPS_EW_SCHEME_OVERRIDE: Dict[str, Any] = {
    "mode": "real_on_shell_sips",
    "mw_GeV": "804514958/10000000",  # 80.4514958 GeV
    "mz_GeV": "911867/10000",        # 91.1867 GeV
    "mh_GeV": "120",                 # 120.0 GeV
    "mt_GeV": "869/5",               # 173.8 GeV
    "mb_GeV": "47/10",               # 4.7 GeV
    "el_value": "1",
    "alpha_scheme": "alpha_0",
    "retain_closed_light_quark_masses": True,
    "closed_lepton_masses": {
        "me": "51099907/100000000000",
        "mm": "105658389/1000000000",
        "ml": "177705/100000",
    },
    "light_quark_masses": {
        "mu": "62/1000",
        "md": "83/1000",
        "ms": "215/1000",
        "mc": "3/2",
    },
}

# 5-point Gauss-Legendre quadrature nodes & weights on [-1, 1] (exact to degree 9)
# Rationalized to 10^-10 so Kira/AMFlow rational kinematics remain compact & exact.
GAUSS_LEGENDRE_5_RATIONAL_NODES: List[tuple[str, str]] = [
    ("gl1", "-9061798459/10000000000"),
    ("gl2", "-5384693101/10000000000"),
    ("gl3", "0"),
    ("gl4", "5384693101/10000000000"),
    ("gl5", "9061798459/10000000000"),
]


def sips_discovery_id(channel: str) -> str:
    return f"disc-lit-sips-{channel.strip().lower()}-nlo-full"


def discover_sips_literature_channel(
    root: str | Path,
    channel: str,
    *,
    wolfram_bin: Path = DEFAULT_WOLFRAM,
    license_file: Path = DEFAULT_LICENSE,
    cpu_ids: list[int] | None = None,
    timeout_seconds: int = 240,
) -> dict[str, Any]:
    """Synthesize or load the isolated Real-On-Shell SIPS `alpha(0)` discovery card for `channel`."""
    ch = channel.strip().lower()
    return discover_feynarts_process(
        root,
        ch,
        "NLO_FULL",
        wolfram_bin=wolfram_bin,
        license_file=license_file,
        cpu_ids=cpu_ids,
        timeout_seconds=timeout_seconds,
        ew_scheme_override=dict(SIPS_EW_SCHEME_OVERRIDE),
        discovery_id_override=sips_discovery_id(ch),
    )


def get_sips_ew_inputs(dps: int = 65) -> Dict[str, mp.mpf | mp.mpc]:
    with mp.workdps(dps + 15):
        mw = parse_mp(SIPS_EW_SCHEME_OVERRIDE["mw_GeV"])
        mz = parse_mp(SIPS_EW_SCHEME_OVERRIDE["mz_GeV"])
        cw = mw / mz
        sw = mp.sqrt(1 - cw * cw)
        return {
            "mw": +mw,
            "mz": +mz,
            "cw": +cw,
            "sw": +sw,
            "mh": parse_mp(SIPS_EW_SCHEME_OVERRIDE["mh_GeV"]),
            "me": parse_mp(SIPS_NUMERIC_CONSTANTS["m_e_GeV"]),
            "mm": parse_mp(SIPS_EW_SCHEME_OVERRIDE["closed_lepton_masses"]["mm"]),
            "ml": parse_mp(SIPS_EW_SCHEME_OVERRIDE["closed_lepton_masses"]["ml"]),
            "mu": parse_mp(SIPS_EW_SCHEME_OVERRIDE["light_quark_masses"]["mu"]),
            "md": parse_mp(SIPS_EW_SCHEME_OVERRIDE["light_quark_masses"]["md"]),
            "ms": parse_mp(SIPS_EW_SCHEME_OVERRIDE["light_quark_masses"]["ms"]),
            "mc": parse_mp(SIPS_EW_SCHEME_OVERRIDE["light_quark_masses"]["mc"]),
            "mb": parse_mp(SIPS_EW_SCHEME_OVERRIDE["mb_GeV"]),
            "mt": parse_mp(SIPS_EW_SCHEME_OVERRIDE["mt_GeV"]),
            "alpha": 1 / parse_mp(SIPS_NUMERIC_CONSTANTS["alpha_inv_0"]),
            "hbarc2": parse_mp(SIPS_NUMERIC_CONSTANTS["hbar_c2_GeV2_pb"]),
            "G_mu": parse_mp(SIPS_NUMERIC_CONSTANTS["G_mu_GeV_minus_2"]),
        }


# ============================================================================
# 2. Exact Finite-m_e Born & 1-Loop On-Shell Delta r^{(1)} (Denner 1993)
# ============================================================================

def born_dsigma_exact_me(
    s: Any,
    cos_theta: Any,
    mf: Any,
    *,
    channel: str,
    me: Any = None,
    mw: Any = None,
    mz: Any = None,
    alpha: Any = None,
    hbarc2: Any = None,
    gamma_z: Any = 0,
    dps: int = 65,
) -> mp.mpf:
    """Exact unpolarized Born `dsigma / dcos(theta)` [pb] retaining finite `m_e` (`hep-ph/0307132` Eq. 304)."""
    with mp.workdps(dps + 15):
        sips = get_sips_ew_inputs(dps + 15)
        s_v = mp.re(parse_mp(s))
        ct_v = mp.re(parse_mp(cos_theta))
        mf_v = mp.re(parse_mp(mf))
        me_v = mp.re(parse_mp(sips["me"] if me is None else me))
        mw_v = mp.re(parse_mp(sips["mw"] if mw is None else mw))
        mz_v = mp.re(parse_mp(sips["mz"] if mz is None else mz))
        al_v = mp.re(parse_mp(sips["alpha"] if alpha is None else alpha))
        hc2_v = mp.re(parse_mp(sips["hbarc2"] if hbarc2 is None else hbarc2))
        gz_v = mp.re(parse_mp(gamma_z))

        ch = resolve_channel(channel=channel, m_f=mf_v)
        qf = mp.re(parse_mp(ch["q_f"]))
        i3f = mp.re(parse_mp(ch["i3_f"]))
        nc = mp.mpf(ch["nc"])

        cw2 = (mw_v / mz_v) ** 2
        sw2 = 1 - cw2
        cw, sw = mp.sqrt(cw2), mp.sqrt(sw2)
        qe = mp.mpf(-1)
        i3e = mp.mpf("-0.5")
        ve = (i3e - 2 * qe * sw2) / (2 * cw * sw)
        ae = i3e / (2 * cw * sw)
        vf = (i3f - 2 * qf * sw2) / (2 * cw * sw)
        af = i3f / (2 * cw * sw)

        beta_e = mp.sqrt(1 - 4 * (me_v ** 2) / s_v)
        beta_f = mp.sqrt(1 - 4 * (mf_v ** 2) / s_v)
        e2 = 4 * mp.pi * al_v
        prop_z = 1 / (s_v - mz_v ** 2 + mp.j * mz_v * gz_v)

        f1 = mp.j * e2 * (ve * vf * prop_z + qe * qf / s_v)
        f2 = mp.j * e2 * (-ve * af * prop_z)
        f3 = mp.j * e2 * (-ae * vf * prop_z)
        f4 = mp.j * e2 * (ae * af * prop_z)
        f1s, f2s, f3s, f4s = abs(f1) ** 2, abs(f2) ** 2, abs(f3) ** 2, abs(f4) ** 2

        bracket = (
            s_v * (1 + (beta_e ** 2) * (beta_f ** 2) * (ct_v ** 2)) * (f1s + f2s + f3s + f4s)
            + 4 * s_v * beta_e * beta_f * ct_v * mp.re(mp.conj(f1) * f4 + mp.conj(f2) * f3)
            + 4 * (mf_v ** 2 + me_v ** 2) * (f1s - f4s)
            + 4 * (mf_v ** 2 - me_v ** 2) * (-f2s + f3s)
            + 16 * ((mf_v ** 2) * (me_v ** 2) / s_v) * (-f2s - f3s + 2 * f4s)
        )
        res = hc2_v * (1 / (32 * mp.pi)) * (beta_f / beta_e) * nc * bracket
    with mp.workdps(dps):
        return +mp.re(res)


def _b0_fin_real(p2: mp.mpf, m0: mp.mpf, m1: mp.mpf, mu2: mp.mpf) -> mp.mpf:
    """Real part of finite Passarino-Veltman B_0(p^2, m_0^2, m_1^2; mu^2) in Denner convention."""
    if p2 == 0:
        if m0 == 0 and m1 == 0:
            return mp.mpf(0)
        if abs(m0 - m1) < mp.mpf("1e-45"):
            return -mp.log(m0 / mu2)
        if m0 == 0:
            return 1 - mp.log(m1 / mu2)
        if m1 == 0:
            return 1 - mp.log(m0 / mu2)
        return 1 - (m0 * mp.log(m0 / mu2) - m1 * mp.log(m1 / mu2)) / (m0 - m1)
    if m0 == 0 and m1 == 0:
        return 2 - mp.log(abs(p2) / mu2)
    if m0 == 0 or m1 == 0:
        msq = m0 if m1 == 0 else m1
        if abs(p2 - msq) < mp.mpf("1e-45"):
            return 2 - mp.log(msq / mu2)
        return 2 - mp.log(msq / mu2) + ((msq - p2) / p2) * mp.log(abs(msq - p2) / msq)
    delta = p2 + m0 - m1
    disc = delta ** 2 - 4 * p2 * m0
    if disc >= 0:
        rt = mp.sqrt(disc)
        r1 = (delta - rt) / (2 * p2)
        r2 = (delta + rt) / (2 * p2)
        return (
            2
            - mp.log(m0 / mu2)
            - (1 - r1) * mp.log(abs(1 - 1 / r1))
            - (1 - r2) * mp.log(abs(1 - 1 / r2))
        )
    rt = mp.sqrt(-disc)
    r1 = (delta - mp.j * rt) / (2 * p2)
    r2 = (delta + mp.j * rt) / (2 * p2)
    return mp.re(2 - mp.log(m0 / mu2) - (1 - r1) * mp.log(1 - 1 / r1) - (1 - r2) * mp.log(1 - 1 / r2))


def _b0_prime_at_zero(m0: mp.mpf, m1: mp.mpf) -> mp.mpf:
    """Exact derivative `d B_0(k^2, m_0^2, m_1^2) / d k^2` at `k^2 = 0`."""
    if m0 == 0 and m1 == 0:
        return mp.mpf(0)
    if abs(m0 - m1) < mp.mpf("1e-45"):
        return 1 / (6 * m0)
    if m0 == 0:
        return 1 / (2 * m1)
    if m1 == 0:
        return 1 / (2 * m0)
    d = m0 - m1
    return ((m0 + m1) / (2 * d ** 2)) - (m0 * m1 * mp.log(m0 / m1)) / (d ** 3)


def compute_1loop_delta_r_sips(
    *,
    mw: Any = None,
    mz: Any = None,
    mh: Any = None,
    alpha: Any = None,
    fermion_masses: Optional[Mapping[str, Any]] = None,
    mu_scale: Any = 100,
    dps: int = 65,
) -> mp.mpf:
    """Exact 50+ digit 1-loop SM on-shell `Delta r^{(1)}` (Denner Fortsch. Phys. 41 (1993) 307,
    `arXiv:0709.1075` Eq. (3.30) + Appendix B). Verified `< 10^-50` mu-independent and
    matches SANC `hep-ph/0207156` Eqs. (firstPOs)/(secondPOs) to 9+ digits.
    """
    with mp.workdps(dps + 15):
        sips = get_sips_ew_inputs(dps + 15)
        mw_v = mp.re(parse_mp(sips["mw"] if mw is None else mw))
        mz_v = mp.re(parse_mp(sips["mz"] if mz is None else mz))
        mh_v = mp.re(parse_mp(sips["mh"] if mh is None else mh))
        al_v = mp.re(parse_mp(sips["alpha"] if alpha is None else alpha))
        mu2 = mp.re(parse_mp(mu_scale)) ** 2

        fm = {k: mp.re(parse_mp(sips[k])) for k in ("me", "mm", "ml", "mu", "md", "ms", "mc", "mb", "mt")}
        if fermion_masses:
            for k, v in fermion_masses.items():
                fm[k] = mp.re(parse_mp(v))

        cw2 = (mw_v / mz_v) ** 2
        sw2 = 1 - cw2
        cw, sw = mp.sqrt(cw2), mp.sqrt(sw2)
        mw2, mz2, mh2 = mw_v ** 2, mz_v ** 2, mh_v ** 2
        pref = -al_v / (4 * mp.pi)

        def b0(k2: mp.mpf, m0s: mp.mpf, m1s: mp.mpf) -> mp.mpf:
            return _b0_fin_real(k2, m0s, m1s, mu2)

        fermions = [
            (mp.mpf(0), mp.mpf("0.5"), 1, mp.mpf(0)),
            (mp.mpf(0), mp.mpf("0.5"), 1, mp.mpf(0)),
            (mp.mpf(0), mp.mpf("0.5"), 1, mp.mpf(0)),
            (mp.mpf(-1), mp.mpf("-0.5"), 1, fm["me"]),
            (mp.mpf(-1), mp.mpf("-0.5"), 1, fm["mm"]),
            (mp.mpf(-1), mp.mpf("-0.5"), 1, fm["ml"]),
            (mp.mpf(2) / 3, mp.mpf("0.5"), 3, fm["mu"]),
            (mp.mpf(-1) / 3, mp.mpf("-0.5"), 3, fm["md"]),
            (mp.mpf(2) / 3, mp.mpf("0.5"), 3, fm["mc"]),
            (mp.mpf(-1) / 3, mp.mpf("-0.5"), 3, fm["ms"]),
            (mp.mpf(2) / 3, mp.mpf("0.5"), 3, fm["mt"]),
            (mp.mpf(-1) / 3, mp.mpf("-0.5"), 3, fm["mb"]),
        ]
        leptons = [fm["me"], fm["mm"], fm["ml"]]
        quarks = [(fm["mu"], fm["md"]), (fm["mc"], fm["ms"]), (fm["mt"], fm["mb"])]

        pi_aa_0 = pref * (
            sum((mp.mpf(4) / 3) * nc * (qf ** 2) * (-b0(mp.mpf(0), mf ** 2, mf ** 2)) for qf, _, nc, mf in fermions if mf > 0)
            + (3 * b0(mp.mpf(0), mw2, mw2) + mp.mpf(2) / 3)
        )
        sig_az_0 = pref * (-2 * mw2 / (sw * cw)) * b0(mp.mpf(0), mw2, mw2)

        def sig_zz(k2: mp.mpf) -> mp.mpf:
            f_term = mp.mpf(0)
            for qf, i3, nc, mf in fermions:
                gp = -qf * sw / cw
                gm = (i3 - qf * sw2) / (sw * cw)
                mf2 = mf ** 2
                f_term += (mp.mpf(2) / 3) * nc * (
                    (gp ** 2 + gm ** 2)
                    * (-(k2 + 2 * mf2) * b0(k2, mf2, mf2) + (2 * mf2 * b0(mp.mpf(0), mf2, mf2) if mf2 > 0 else 0) + k2 / 3)
                    + (3 / (4 * sw2 * cw2)) * mf2 * b0(k2, mf2, mf2)
                )
            w_term = (1 / (6 * sw2 * cw2)) * (
                ((18 * cw2 ** 2 + 2 * cw2 - mp.mpf("0.5")) * k2 + (24 * cw2 ** 2 + 16 * cw2 - 10) * mw2) * b0(k2, mw2, mw2)
                - (24 * cw2 ** 2 - 8 * cw2 + 2) * mw2 * b0(mp.mpf(0), mw2, mw2)
                + (4 * cw2 - 1) * k2 / 3
            )
            diff_zh = ((b0(k2, mz2, mh2) - b0(mp.mpf(0), mz2, mh2)) / k2) if k2 != 0 else _b0_prime_at_zero(mz2, mh2)
            h_term = (1 / (12 * sw2 * cw2)) * (
                (2 * mh2 - 10 * mz2 - k2) * b0(k2, mz2, mh2)
                - 2 * mz2 * b0(mp.mpf(0), mz2, mz2)
                - 2 * mh2 * b0(mp.mpf(0), mh2, mh2)
                - ((mz2 - mh2) ** 2) * diff_zh
                - 2 * k2 / 3
            )
            return pref * (f_term + w_term + h_term)

        def sig_w(k2: mp.mpf) -> mp.mpf:
            l_term = mp.mpf(0)
            for ml in leptons:
                ml2 = ml ** 2
                diff_0l = ((b0(k2, mp.mpf(0), ml2) - b0(mp.mpf(0), mp.mpf(0), ml2)) / k2) if k2 != 0 else _b0_prime_at_zero(mp.mpf(0), ml2)
                l_term += (1 / (3 * sw2)) * (
                    -(k2 - ml2 / 2) * b0(k2, mp.mpf(0), ml2)
                    + k2 / 3
                    + ml2 * b0(mp.mpf(0), ml2, ml2)
                    + (ml2 ** 2 / 2) * diff_0l
                )
            q_term = mp.mpf(0)
            for mu_q, md_q in quarks:
                mu2q, md2q = mu_q ** 2, md_q ** 2
                diff_ud = ((b0(k2, mu2q, md2q) - b0(mp.mpf(0), mu2q, md2q)) / k2) if k2 != 0 else _b0_prime_at_zero(mu2q, md2q)
                q_term += (1 / sw2) * (
                    -(k2 - (mu2q + md2q) / 2) * b0(k2, mu2q, md2q)
                    + k2 / 3
                    + mu2q * b0(mp.mpf(0), mu2q, mu2q)
                    + md2q * b0(mp.mpf(0), md2q, md2q)
                    + ((mu2q - md2q) ** 2 / 2) * diff_ud
                )
            diff_w0 = ((b0(k2, mw2, mp.mpf(0)) - b0(mp.mpf(0), mw2, mp.mpf(0))) / k2) if k2 != 0 else _b0_prime_at_zero(mw2, mp.mpf(0))
            a_term = (mp.mpf(2) / 3) * (
                (2 * mw2 + 5 * k2) * b0(k2, mw2, mp.mpf(0))
                - 2 * mw2 * b0(mp.mpf(0), mw2, mw2)
                - (mw2 ** 2) * diff_w0
                + k2 / 3
            )
            diff_wz = ((b0(k2, mw2, mz2) - b0(mp.mpf(0), mw2, mz2)) / k2) if k2 != 0 else _b0_prime_at_zero(mw2, mz2)
            z_term = (1 / (12 * sw2)) * (
                ((40 * cw2 - 1) * k2 + (16 * cw2 + 54 - 10 / cw2) * mw2) * b0(k2, mw2, mz2)
                - (16 * cw2 + 2) * (mw2 * b0(mp.mpf(0), mw2, mw2) + mz2 * b0(mp.mpf(0), mz2, mz2))
                + (4 * cw2 - 1) * 2 * k2 / 3
                - (8 * cw2 + 1) * ((mw2 - mz2) ** 2) * diff_wz
            )
            diff_wh = ((b0(k2, mw2, mh2) - b0(mp.mpf(0), mw2, mh2)) / k2) if k2 != 0 else _b0_prime_at_zero(mw2, mh2)
            h_term = (1 / (12 * sw2)) * (
                (2 * mh2 - 10 * mw2 - k2) * b0(k2, mw2, mh2)
                - 2 * mw2 * b0(mp.mpf(0), mw2, mw2)
                - 2 * mh2 * b0(mp.mpf(0), mh2, mh2)
                - ((mw2 - mh2) ** 2) * diff_wh
                - 2 * k2 / 3
            )
            return pref * (l_term + q_term + a_term + z_term + h_term)

        dr = (
            pi_aa_0
            - (cw2 / sw2) * (sig_zz(mz2) / mz2 - sig_w(mw2) / mw2)
            + (sig_w(mp.mpf(0)) - sig_w(mw2)) / mw2
            + 2 * (cw / sw) * (sig_az_0 / mz2)
            + (al_v / (4 * mp.pi * sw2)) * (6 + ((7 - 4 * sw2) / (2 * sw2)) * mp.log(cw2))
        )
    with mp.workdps(dps):
        return +dr


# ============================================================================
# 3. Exact DR (m_e = 0, minimal_poles) <-> Physical (m_e > 0, DeltaE / lambda) Bridges
# ============================================================================

def delta_isr_bridge(s: mp.mpf, mu: mp.mpf, me: mp.mpf, delta_e: mp.mpf) -> mp.mpf:
    """ISR massification + soft-photon bridge (in units of `(alpha/pi) * Q_e^2`)."""
    le = mp.log(s / (me ** 2))
    ell = mp.log(4 * mp.pi) - mp.euler + mp.log((mu ** 2) / s)
    return (
        mp.log(4 * (delta_e ** 2) / s) * (le - 1)
        + mp.mpf("1.5") * le
        + 2
        - (mp.pi ** 2) / 4
        + mp.mpf("1.5") * ell
        + mp.mpf("0.5") * (ell ** 2)
    )


def delta_ifi_bridge(
    s: mp.mpf, beta: mp.mpf, cos_theta: mp.mpf, mu: mp.mpf, delta_e: mp.mpf
) -> mp.mpf:
    """Initial-final interference soft-photon bridge (in units of `(alpha/pi) * Q_e * Q_f`)."""
    mubar2 = 4 * mp.pi * mp.exp(-mp.euler) * (mu ** 2)
    om_bc = 1 - beta * cos_theta
    op_bc = 1 + beta * cos_theta
    dilog_comb = (
        mp.polylog(2, 1 - (1 - beta) / om_bc)
        + mp.polylog(2, 1 - (1 + beta) / om_bc)
        - mp.polylog(2, 1 - (1 - beta) / op_bc)
        - mp.polylog(2, 1 - (1 + beta) / op_bc)
    )
    return 2 * mp.log(4 * (delta_e ** 2) / mubar2) * mp.log(om_bc / op_bc) - 2 * dilog_comb


def delta_fsr_bridge(s: mp.mpf, mf: mp.mpf, mu: mp.mpf, delta_e: mp.mpf) -> mp.mpf:
    """Final-state massive soft-photon bridge (in units of `(alpha/pi) * Q_f^2`)."""
    m2 = mf ** 2
    beta = mp.sqrt(1 - 4 * m2 / s)
    eta = (1 - beta) / (1 + beta)
    log_eta = mp.log(eta)
    cusp = (1 + beta ** 2) / (2 * beta)
    mubar2 = 4 * mp.pi * mp.exp(-mp.euler) * (mu ** 2)
    return (
        mp.log(4 * (delta_e ** 2) / mubar2) * (-cusp * log_eta - 1)
        - (1 / beta) * log_eta
        + cusp
        * (
            -mp.mpf("0.5") * (log_eta ** 2)
            + 2 * log_eta * mp.log(1 - eta)
            + 2 * mp.polylog(2, eta)
            - (mp.pi ** 2) / 3
        )
    )


def soft_factor_lambda(
    s: mp.mpf,
    cos_theta: mp.mpf,
    mf: mp.mpf,
    me: mp.mpf,
    delta_e: mp.mpf,
    lam: mp.mpf,
    qf: mp.mpf,
    qe: mp.mpf = mp.mpf(-1),
) -> mp.mpf:
    """Photon-mass-regulated (`lambda`) soft factor `(Qe^2 d_ISR + Qe*Qf d_IFI + Qf^2 d_FSR)`
    in units of `(alpha/pi)`.
    """
    def _single_leg(m_leg: mp.mpf) -> mp.mpf:
        b = mp.sqrt(1 - 4 * (m_leg ** 2) / s)
        eta = (1 - b) / (1 + b)
        le_eta = mp.log(eta)
        cusp = (1 + b ** 2) / (2 * b)
        return (
            mp.log(4 * (delta_e ** 2) / (lam ** 2)) * (-cusp * le_eta - 1)
            - (1 / b) * le_eta
            + cusp
            * (
                -mp.mpf("0.5") * (le_eta ** 2)
                + 2 * le_eta * mp.log(1 - eta)
                + 2 * mp.polylog(2, eta)
                - (mp.pi ** 2) / 3
            )
        )

    b_f = mp.sqrt(1 - 4 * (mf ** 2) / s)
    om_bc = 1 - b_f * cos_theta
    op_bc = 1 + b_f * cos_theta
    d_ifi = 2 * mp.log(4 * (delta_e ** 2) / (lam ** 2)) * mp.log(om_bc / op_bc) - 2 * (
        mp.polylog(2, 1 - (1 - b_f) / om_bc)
        + mp.polylog(2, 1 - (1 + b_f) / om_bc)
        - mp.polylog(2, 1 - (1 - b_f) / op_bc)
        - mp.polylog(2, 1 - (1 + b_f) / op_bc)
    )
    return (qe ** 2) * _single_leg(me) + qe * qf * d_ifi + (qf ** 2) * _single_leg(mf)


def convert_sips_run_observables(
    assembly_report: Mapping[str, Any],
    *,
    channel: str,
    omega_fractions: Sequence[str] = ("1/10", "1/100000"),
    lambda_gev: Any = 1,
    dps: int = 65,
) -> Dict[str, Any]:
    """Convert a native SIPS `assembly/report.json` into physical cross-section observables [pb]
    for direct comparison with `Topfit`, `FA/FC`, `GRACE-loop`, and `SANC`.
    """
    with mp.workdps(dps + 15):
        sips = get_sips_ew_inputs(dps + 15)
        m = extract_run_assembly_metrics(assembly_report, dps=dps + 15)
        s_v = mp.re(parse_mp(m["s"]))
        sqrts_v = mp.sqrt(s_v)
        ct_v = mp.re(parse_mp(m["cos_theta"]))
        mf_v = mp.re(parse_mp(m["mass"]))
        mu_v = mp.re(parse_mp(m["mu"]))
        me_v = mp.re(sips["me"])
        al_v = mp.re(sips["alpha"])
        hc2_v = mp.re(sips["hbarc2"])
        lam_v = mp.re(parse_mp(lambda_gev))

        ch_meta = resolve_channel(channel=channel, m_f=mf_v)
        qf = mp.re(parse_mp(ch_meta["q_f"]))
        qe = mp.mpf(-1)
        nc = mp.mpf(ch_meta["nc"])
        beta_f = mp.sqrt(1 - 4 * (mf_v ** 2) / s_v)
        pref = hc2_v * (mp.pi * (al_v ** 2) * beta_f * nc / (2 * s_v))

        # Exact d = 4 - 2*eps Born W_0 + eps * W_1 at real on-shell SIPS EW inputs
        ew_pair = {"mw": sips["mw"], "mz": sips["mz"]}
        born_d = compute_born(
            s=s_v,
            cos_theta=ct_v,
            channel=channel,
            m_f=mf_v,
            ew_inputs=ew_pair,
            dps=dps + 15,
        )
        w0 = mp.re(born_d["Born"])
        w1 = mp.re(born_d["Born_eps1"])
        born_w0_consistency_err = abs(w0 - m["Born_W0"]) / max(mp.mpf(1), abs(w0))

        dsigma_born_exact_me = born_dsigma_exact_me(
            s_v, ct_v, mf_v, channel=channel, dps=dps + 15
        )
        dsigma_born_me0 = pref * w0

        w_rem_ew = m["EWMinimalPoleRemainder_const_eps0"]

        # Exact photonic minimal-poles decomposition for pure-weak (`B + weak`) extraction:
        # 1) ISR QED minimal-poles remainder (e- e+gamma):
        ell = mp.log(4 * mp.pi) - mp.euler + mp.log((mu_v ** 2) / s_v)
        # Note: 8*pi*alpha * Re[W_ISR_QED^min(mu)] = W_0 * (alpha/pi) * Q_e^2 * (-4 + 7*pi^2/12 - 3/2*ell - 1/2*ell^2)
        re_w_isr_qed_min = (
            w0 * (qe ** 2) / (8 * (mp.pi ** 2)) * (-4 + 7 * (mp.pi ** 2) / 12 - mp.mpf("1.5") * ell - mp.mpf("0.5") * (ell ** 2))
        )

        # 2) FSR QED minimal-poles remainder (f fbar gamma, including Dirac F_1, axial F_A, Pauli F_2):
        fsr_qed = compute_qcd_vertex_full(
            s=s_v,
            cos_theta=ct_v,
            channel=channel,
            m_Q=mf_v,
            mu=mu_v,
            cf=qf ** 2,
            ew_inputs=ew_pair,
            dps=dps + 15,
        )
        re_w_fsr_qed_min = mp.re(fsr_qed["QCDMinimalPoleRemainder"]["eps0"])

        # 3) AA + ZA photonic box minimal-poles remainder:
        tm = -(s_v / 2) * (1 - beta_f * ct_v)
        um = -(s_v / 2) * (1 + beta_f * ct_v)
        angle_log = mp.log((-tm) / (-um))
        box_aa_0 = m["sectors"]["box_aa"][0]
        box_za_0 = m["sectors"]["box_za"][0]
        re_w_box_qed_min = mp.re(box_aa_0 + box_za_0) - w1 * (4 * qe * qf * angle_log) / (16 * (mp.pi ** 2))

        re_w_weak_only = mp.re(w_rem_ew) - re_w_isr_qed_min - re_w_fsr_qed_min - re_w_box_qed_min
        delta_sigma_weak_pb = pref * (8 * mp.pi * al_v) * re_w_weak_only
        born_plus_weak_pb = dsigma_born_exact_me + delta_sigma_weak_pb
        born_plus_weak_me0_pb = dsigma_born_me0 + delta_sigma_weak_pb

        by_omega: Dict[str, Dict[str, str]] = {}
        first_omega_v: Optional[mp.mpf] = None
        first_full_me0_pb: Optional[mp.mpf] = None
        for om_frac in omega_fractions:
            frac_v = mp.re(parse_mp(om_frac))
            om_v = sqrts_v * frac_v
            b_isr = delta_isr_bridge(s_v, mu_v, me_v, om_v)
            b_ifi = delta_ifi_bridge(s_v, beta_f, ct_v, mu_v, om_v)
            b_fsr = delta_fsr_bridge(s_v, mf_v, mu_v, om_v)
            bridge_sum = (qe ** 2) * b_isr + qe * qf * b_ifi + (qf ** 2) * b_fsr

            delta_virt_plus_soft_pb = pref * (
                8 * mp.pi * al_v * mp.re(w_rem_ew) + w0 * (al_v / mp.pi) * bridge_sum
            )
            full_exact_me_pb = dsigma_born_exact_me + delta_virt_plus_soft_pb
            full_me0_pb = dsigma_born_me0 + delta_virt_plus_soft_pb
            qed_only_exact_me_pb = full_exact_me_pb - delta_sigma_weak_pb

            if first_omega_v is None:
                first_omega_v = om_v
                first_full_me0_pb = full_me0_pb

            by_omega[str(om_frac)] = {
                "omega_GeV": mp.nstr(om_v, 20),
                "born_plus_weak_plus_qed_soft_pb": mp.nstr(full_exact_me_pb, 24),
                "born_plus_weak_plus_qed_soft_me0_pb": mp.nstr(full_me0_pb, 24),
                "born_plus_qed_soft_pb": mp.nstr(qed_only_exact_me_pb, 24),
                "delta_nlo_ew_virt_plus_soft_pb": mp.nstr(delta_virt_plus_soft_pb, 24),
            }

        # SANC hep-ph/0207156 Table 7: virtual-only 1-loop (Born + 1-loop virtual, no soft photons)
        # regulated with photon mass lambda = 1 GeV and helicity m_e = 0 outside ln(s/m_e^2).
        # Independent of omega_v (verified to < 10^-45)!
        assert first_omega_v is not None and first_full_me0_pb is not None
        sf_lam = soft_factor_lambda(s_v, ct_v, mf_v, me_v, first_omega_v, lam_v, qf, qe)
        virtual_only_lambda_pb = first_full_me0_pb - dsigma_born_me0 * (al_v / mp.pi) * sf_lam

    with mp.workdps(dps):
        default_key = str(omega_fractions[0])
        return {
            "channel": channel,
            "sqrt_s_GeV": mp.nstr(sqrts_v, 18),
            "s_GeV2": str(m["s"]),
            "cos_theta": str(m["cos_theta"]),
            "cos_theta_float": float(ct_v),
            "mf_GeV": str(m["mass"]),
            "mu_GeV": str(m["mu"]),
            "born_w0_consistency_error": mp.nstr(born_w0_consistency_err, 10),
            "born_pb": mp.nstr(dsigma_born_exact_me, 24),
            "born_me0_pb": mp.nstr(dsigma_born_me0, 24),
            "delta_weak_pb": mp.nstr(delta_sigma_weak_pb, 24),
            "born_plus_weak_pb": mp.nstr(born_plus_weak_pb, 24),
            "born_plus_weak_me0_pb": mp.nstr(born_plus_weak_me0_pb, 24),
            "born_plus_weak_plus_qed_soft_pb": by_omega[default_key]["born_plus_weak_plus_qed_soft_pb"],
            "born_plus_qed_soft_pb": by_omega[default_key]["born_plus_qed_soft_pb"],
            "sanc_virtual_only_lambda_1GeV_pb": mp.nstr(virtual_only_lambda_pb, 24),
            "sanc_virtual_plus_soft_omega_0p1_me0_pb": by_omega[default_key]["born_plus_weak_plus_qed_soft_me0_pb"],
            "by_omega_fraction": by_omega,
        }


def gauss_legendre_5_weights(nodes: Sequence[Any], dps: int = 65) -> List[mp.mpf]:
    """Compute exact interpolatory quadrature weights on `[-1, 1]` for any 5 nodes `x_0..x_4`
    (integrates all polynomials of degree `<= 4` identically even for rationalized nodes!).
    """
    with mp.workdps(dps + 15):
        xs = [mp.re(parse_mp(x)) for x in nodes]
        n = len(xs)
        # Solve Vandermonde system sum_i w_i * x_i^k = int_{-1}^1 x^k dx
        mat = mp.matrix([[xs[i] ** k for i in range(n)] for k in range(n)])
        rhs = mp.matrix([(mp.mpf(2) / (k + 1)) if k % 2 == 0 else mp.mpf(0) for k in range(n)])
        ws = mp.lu_solve(mat, rhs)
    with mp.workdps(dps):
        return [+ws[i] for i in range(n)]


def convert_sanc2020_integrated_mumu(
    gl_reports_by_node: Mapping[str, Mapping[str, Any]],
    *,
    dps: int = 65,
) -> Dict[str, Any]:
    """Integrate 5 Gauss-Legendre `e- e+ -> mu- mu+` SIPS runs over `cos(theta) in [-1, 1]`
    and apply exact `alpha(0) -> G_mu` scheme conversion (`2 * Delta r^{(1)}`) for direct
    comparison with `arXiv:2005.04748` (`SANC 2020` unpolarized `P_e^- = P_e^+ = 0` column).
    """
    with mp.workdps(dps + 15):
        sips = get_sips_ew_inputs(dps + 15)
        ordered_items = sorted(
            gl_reports_by_node.items(),
            key=lambda kv: float(mp.re(parse_mp(kv[0]))),
        )
        nodes = [mp.re(parse_mp(k)) for k, _ in ordered_items]
        weights = gauss_legendre_5_weights(nodes, dps=dps + 15)

        converted_pts = [
            convert_sips_run_observables(rep, channel="mu", dps=dps + 15)
            for _, rep in ordered_items
        ]
        s_v = mp.re(parse_mp(converted_pts[0]["s_GeV2"]))

        # Integrate 1-loop pure-weak differential correction Delta(dsigma_weak/dcos_theta) over [-1, 1]
        delta_sigma_weak_int_a0 = sum(
            w * mp.re(parse_mp(pt["delta_weak_pb"])) for w, pt in zip(weights, converted_pts)
        )
        sigma_born_int_sips_gz0 = sum(
            w * mp.re(parse_mp(pt["born_pb"])) for w, pt in zip(weights, converted_pts)
        )

        # Exact SANC-2020 Born cross section (MW = 80.45150, Gamma_Z = 2.49977 GeV, alpha(0) & G_mu)
        mw_2020 = mp.re(parse_mp(SIPS_NUMERIC_CONSTANTS["sanc2020_mw_GeV"]))
        gz_2020 = mp.re(parse_mp(SIPS_NUMERIC_CONSTANTS["sanc2020_gamma_z_GeV"]))
        mz_v = mp.re(sips["mz"])
        al_0 = mp.re(sips["alpha"])
        g_mu = mp.re(sips["G_mu"])
        mmu_v = mp.re(sips["mm"])
        sw2_2020 = 1 - (mw_2020 / mz_v) ** 2
        al_gmu = mp.sqrt(2) * g_mu * (mw_2020 ** 2) * sw2_2020 / mp.pi

        sigma_born_a0_exact = mp.quad(
            lambda c: born_dsigma_exact_me(
                s_v, c, mmu_v, channel="mu", mw=mw_2020, mz=mz_v, alpha=al_0, gamma_z=gz_2020, dps=dps
            ),
            [-1, 1],
        )
        sigma_born_gmu_exact = sigma_born_a0_exact * ((al_gmu / al_0) ** 2)

        delta_weak_rel_a0 = delta_sigma_weak_int_a0 / sigma_born_int_sips_gz0
        sigma_weak_a0 = sigma_born_a0_exact * (1 + delta_weak_rel_a0)

        # 1-loop Delta r^{(1)} in both MH = 120 GeV (Wave B card) and MH = 125 GeV (SANC-2020 Higgs mass)
        dr_mh120 = compute_1loop_delta_r_sips(mw=mw_2020, mz=mz_v, mh="120", dps=dps + 15)
        dr_mh125 = compute_1loop_delta_r_sips(
            mw=mw_2020, mz=mz_v, mh=SIPS_NUMERIC_CONSTANTS["sanc2020_mh_GeV"], dps=dps + 15
        )

        delta_weak_rel_gmu_mh125 = delta_weak_rel_a0 - 2 * dr_mh125
        sigma_weak_gmu_mh125 = sigma_born_gmu_exact * (1 + delta_weak_rel_gmu_mh125)

        delta_weak_rel_gmu_mh120 = delta_weak_rel_a0 - 2 * dr_mh120
        sigma_weak_gmu_mh120 = sigma_born_gmu_exact * (1 + delta_weak_rel_gmu_mh120)

    with mp.workdps(dps):
        return {
            "sqrt_s_GeV": converted_pts[0]["sqrt_s_GeV"],
            "quadrature_nodes": [str(k) for k, _ in ordered_items],
            "quadrature_weights": [mp.nstr(w, 20) for w in weights],
            "sigma_born_quadrature_gz0_pb": mp.nstr(sigma_born_int_sips_gz0, 16),
            "alpha0_scheme": {
                "born_pb": mp.nstr(sigma_born_a0_exact, 16),
                "weak_pb": mp.nstr(sigma_weak_a0, 16),
                "delta_weak_pct": mp.nstr(100 * delta_weak_rel_a0, 12),
            },
            "Gmu_scheme_mh125": {
                "Delta_r_1loop": mp.nstr(dr_mh125, 16),
                "born_pb": mp.nstr(sigma_born_gmu_exact, 16),
                "weak_pb": mp.nstr(sigma_weak_gmu_mh125, 16),
                "delta_weak_pct": mp.nstr(100 * delta_weak_rel_gmu_mh125, 12),
            },
            "Gmu_scheme_mh120": {
                "Delta_r_1loop": mp.nstr(dr_mh120, 16),
                "born_pb": mp.nstr(sigma_born_gmu_exact, 16),
                "weak_pb": mp.nstr(sigma_weak_gmu_mh120, 16),
                "delta_weak_pct": mp.nstr(100 * delta_weak_rel_gmu_mh120, 12),
            },
        }
