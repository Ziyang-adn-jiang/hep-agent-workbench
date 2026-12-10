"""Exact 50+ digit closed-form analytic 1-loop QCD/QED vertex, Born interference,
renormalization-scale (mu) transport & dipole invariance, and lepton-universality /
angular-crossing auditors for e- e+ -> f fbar in Denner BFM (xi_Q = 1) + CMS.

Conventions match the native WG1 pipeline (`common.wl`, `common_nlo.wl`,
`cms_counterterms.wls`, `heavy_quark_ir.wl`, `assemble_full_nlo.wls`) identically:
  - Stripped elementary couplings: EL = 1, GS = 1.
  - Initial-state e- e+ spin average: 1/4 (with m_e = 0 on external/open electron lines).
  - Final-state colour convention: fixed single external colour (`IndexDelta[o1, o2] -> 1`, NO implicit N_c = 3).
  - Interference convention: single ordered complex interference M_{1L} M_{Born}^* (NO implicit 2 Re).
  - Dimensional regularization: D = 4 - 2*eps with ABISS loop prefactor -i * mu^(2*eps) / (2*pi)^(4-2*eps),
    yielding the exact 1-loop measure factor (4*pi*mu^2 / m_Q^2)^eps * Gamma(1 + eps) / (16*pi^2).
"""
from __future__ import annotations

import math
import re
from typing import Any, Dict, List, Mapping, Optional, Tuple

import mpmath as mp

_WL_ACCURACY_ZERO_RE = re.compile(r"^[+-]?0(?:\.0*)?``[+-]?\d+(?:\.\d*)?(?:\*\^[+-]?\d+)?\Z")
_WL_PRECISION_MARK_RE = re.compile(r"``?[+-]?\d*(?:\.\d*)?")


def parse_mp(val: Any) -> mp.mpf | mp.mpc:
    """Convert int, float, rational string 'p/q', Wolfram InputForm string, complex dict, or mpmath value."""
    if isinstance(val, (mp.mpf, mp.mpc)):
        return +val
    if isinstance(val, dict):
        re_raw = val.get("real", val.get("re", "0"))
        im_raw = val.get("imaginary", val.get("imag", val.get("im", "0")))
        return mp.mpc(mp.re(parse_mp(re_raw)), mp.re(parse_mp(im_raw)))
    if isinstance(val, int):
        return mp.mpf(val)
    if isinstance(val, float):
        return mp.mpf(repr(val))
    if isinstance(val, complex):
        return mp.mpc(repr(val.real), repr(val.imag))
    if isinstance(val, str):
        s = val.strip()
        if "`" in s or "*^" in s:
            if _WL_ACCURACY_ZERO_RE.match(s):
                return mp.mpf(0)
            s = _WL_PRECISION_MARK_RE.sub("", s).replace("*^", "e")
        if "/" in s and not any(ch in s for ch in ("+", "j", "I")):
            if not s.startswith("-") and "-" not in s:
                num_s, den_s = s.split("/", 1)
                return mp.mpf(int(num_s.strip())) / mp.mpf(int(den_s.strip()))
            if s.startswith("-") and "-" not in s[1:]:
                num_s, den_s = s[1:].split("/", 1)
                return -mp.mpf(int(num_s.strip())) / mp.mpf(int(den_s.strip()))
        return mp.mpmathify(s)
    raise TypeError(f"Unsupported numeric input type: {type(val)!r}")


def normalized_error(lhs: Any, rhs: Any, dps: int = 65) -> mp.mpf:
    with mp.workdps(dps):
        a = parse_mp(lhs)
        b = parse_mp(rhs)
        denom = max(mp.mpf(1), abs(a), abs(b))
        return abs(a - b) / denom


def effective_digits(err: Any, cap: float = 65.0) -> float:
    e = float(err)
    if e <= 0.0:
        return cap
    return min(cap, max(0.0, -math.log10(e)))


def get_wg1_cms_ew_inputs(dps: int = 65) -> Dict[str, mp.mpf | mp.mpc]:
    """Return exact WG1 Complex-Mass Scheme (CMS) rational inputs evaluated to `dps` digits."""
    with mp.workdps(dps + 15):
        mw = (
            mp.mpf(455053379865) / mp.mpf(5662350161)
            - mp.j * mp.mpf(10973472751) / mp.mpf(10532049050)
        )
        mz = (
            mp.mpf(411412685516) / mp.mpf(4512982949)
            - mp.j * mp.mpf(126857777834 if False else 12685777834) / mp.mpf(10172765829)
        )
        cw = mw / mz
        sw = mp.sqrt(1 - cw * cw)
        return {
            "mw": +mw,
            "mz": +mz,
            "cw": +cw,
            "sw": +sw,
            "mh": mp.mpf(25038) / mp.mpf(200),
            "me_loop": mp.mpf(510998) / mp.mpf(10**9),
            "mmu_loop": mp.mpf(10566) / mp.mpf(100000),
            "mtau_loop": mp.mpf(177686) / mp.mpf(100000),
            "mb": mp.mpf(209) / mp.mpf(50),
            "mt": mp.mpf(17269) / mp.mpf(100),
            "mc": mp.mpf(127) / mp.mpf(100),
        }


CHANNEL_PRESETS: Dict[str, Dict[str, Any]] = {
    "b": {"flavor": "bottom", "charge": "-1/3", "i3": "-1/2", "nc": 3, "cf": "4/3", "default_mass": "209/50"},
    "bottom": {"flavor": "bottom", "charge": "-1/3", "i3": "-1/2", "nc": 3, "cf": "4/3", "default_mass": "209/50"},
    "c": {"flavor": "charm", "charge": "2/3", "i3": "1/2", "nc": 3, "cf": "4/3", "default_mass": "127/100"},
    "charm": {"flavor": "charm", "charge": "2/3", "i3": "1/2", "nc": 3, "cf": "4/3", "default_mass": "127/100"},
    "t": {"flavor": "top", "charge": "2/3", "i3": "1/2", "nc": 3, "cf": "4/3", "default_mass": "17269/100"},
    "top": {"flavor": "top", "charge": "2/3", "i3": "1/2", "nc": 3, "cf": "4/3", "default_mass": "17269/100"},
    "s": {"flavor": "strange", "charge": "-1/3", "i3": "-1/2", "nc": 3, "cf": "4/3", "default_mass": "93/1000"},
    "d": {"flavor": "down", "charge": "-1/3", "i3": "-1/2", "nc": 3, "cf": "4/3", "default_mass": "47/10000"},
    "u": {"flavor": "up", "charge": "2/3", "i3": "1/2", "nc": 3, "cf": "4/3", "default_mass": "22/10000"},
    "e": {"flavor": "electron", "charge": "-1", "i3": "-1/2", "nc": 1, "cf": "0", "default_mass": "510998/1000000000"},
    "mu": {"flavor": "muon", "charge": "-1", "i3": "-1/2", "nc": 1, "cf": "0", "default_mass": "10566/100000"},
    "muon": {"flavor": "muon", "charge": "-1", "i3": "-1/2", "nc": 1, "cf": "0", "default_mass": "10566/100000"},
    "tau": {"flavor": "tau", "charge": "-1", "i3": "-1/2", "nc": 1, "cf": "0", "default_mass": "177686/100000"},
    "tauon": {"flavor": "tau", "charge": "-1", "i3": "-1/2", "nc": 1, "cf": "0", "default_mass": "177686/100000"},
}


def resolve_channel(
    channel: str = "b",
    m_f: Any = None,
    charge: Any = None,
    i3: Any = None,
    cf: Any = None,
    nc: Optional[int] = None,
) -> Dict[str, Any]:
    key = channel.strip().lower()
    if key not in CHANNEL_PRESETS and (charge is None or i3 is None):
        raise ValueError(f"Unknown channel {channel!r}; supply explicit charge and i3 or use {sorted(CHANNEL_PRESETS)}.")
    base = CHANNEL_PRESETS.get(key, {"flavor": key, "charge": "0", "i3": "0", "nc": 3, "cf": "4/3", "default_mass": "0"})
    q_f = parse_mp(base["charge"] if charge is None else charge)
    i3_f = parse_mp(base["i3"] if i3 is None else i3)
    cf_val = parse_mp(base["cf"] if cf is None else cf)
    nc_val = int(base["nc"] if nc is None else nc)
    mass_val = parse_mp(base["default_mass"] if m_f is None else m_f)
    return {
        "channel": key,
        "flavor": base["flavor"],
        "q_f": q_f,
        "i3_f": i3_f,
        "cf": cf_val,
        "nc": nc_val,
        "m_f": mass_val,
    }


def resolve_kinematics(
    s: Any,
    m_f: Any,
    t: Any = None,
    cos_theta: Any = None,
) -> Dict[str, mp.mpf]:
    if (t is None) == (cos_theta is None):
        raise ValueError("Provide exactly one of `t` or `cos_theta`.")
    s_val = mp.re(parse_mp(s))
    m_val = mp.re(parse_mp(m_f))
    m2 = m_val * m_val
    if m_val < 0:
        raise ValueError(f"Fermion mass must be non-negative, got {m_val}.")
    if s_val <= 4 * m2:
        raise ValueError(f"Kinematics below/at threshold: s={s_val} <= 4*m^2={4*m2}.")
    beta = mp.sqrt(1 - 4 * m2 / s_val)
    if t is not None:
        t_val = mp.re(parse_mp(t))
        tm = m2 - t_val
        um = s_val - tm
        u_val = 2 * m2 - s_val - t_val
        cth = (1 - 2 * tm / s_val) / beta if beta > 0 else mp.mpf(0)
    else:
        cth = mp.re(parse_mp(cos_theta))
        tm = (s_val / 2) * (1 - beta * cth)
        um = (s_val / 2) * (1 + beta * cth)
        t_val = m2 - tm
        u_val = m2 - um
    return {
        "s": s_val,
        "t": t_val,
        "u": u_val,
        "m": m_val,
        "m2": m2,
        "beta": beta,
        "cos_theta": cth,
        "t_m": tm,
        "u_m": um,
    }


def _resolve_ew(ew_inputs: Optional[Mapping[str, Any]], work_dps: int) -> Dict[str, mp.mpf | mp.mpc]:
    ew = get_wg1_cms_ew_inputs(dps=work_dps)
    if ew_inputs:
        for k, v in ew_inputs.items():
            ew[k] = parse_mp(v)
        if ("mw" in ew_inputs or "mz" in ew_inputs) and "cw" not in ew_inputs:
            ew["cw"] = ew["mw"] / ew["mz"]
        if ("mw" in ew_inputs or "mz" in ew_inputs or "cw" in ew_inputs) and "sw" not in ew_inputs:
            ew["sw"] = mp.sqrt(1 - ew["cw"] ** 2)
    return ew


def _chiral_couplings(q_f: mp.mpf, i3_f: mp.mpf, ew: Mapping[str, Any]) -> Dict[str, mp.mpc]:
    cw = ew["cw"]
    sw = ew["sw"]
    q_e = mp.mpf(-1)
    g_ae = -q_e
    g_af = -q_f
    g_ze_l = (mp.mpf("-0.5") - q_e * sw * sw) / (cw * sw)
    g_ze_r = (-q_e * sw * sw) / (cw * sw)
    g_zf_l = (i3_f - q_f * sw * sw) / (cw * sw)
    g_zf_r = (-q_f * sw * sw) / (cw * sw)
    return {
        "q_e": q_e,
        "q_f": q_f,
        "g_ae": g_ae,
        "g_af": g_af,
        "g_ze_L": g_ze_l,
        "g_ze_R": g_ze_r,
        "g_zf_L": g_zf_l,
        "g_zf_R": g_zf_r,
        "v_ze": (g_ze_l + g_ze_r) / 2,
        "a_ze": (g_ze_l - g_ze_r) / 2,
        "v_zf": (g_zf_l + g_zf_r) / 2,
        "a_zf": (g_zf_l - g_zf_r) / 2,
    }


def compute_born(
    s: Any,
    t: Any = None,
    cos_theta: Any = None,
    channel: str = "b",
    m_f: Any = None,
    charge: Any = None,
    i3: Any = None,
    ew_inputs: Optional[Mapping[str, Any]] = None,
    dps: int = 65,
) -> Dict[str, Any]:
    """Compute exact D = 4 - 2*eps Born interference W_Born(eps) = W_0 + eps*W_1 + 0*eps^2."""
    with mp.workdps(dps + 20):
        ch = resolve_channel(channel=channel, m_f=m_f, charge=charge, i3=i3)
        kin = resolve_kinematics(s=s, m_f=ch["m_f"], t=t, cos_theta=cos_theta)
        ew = _resolve_ew(ew_inputs, dps + 20)
        coup = _chiral_couplings(ch["q_f"], ch["i3_f"], ew)

        s_v, tm, um, m2, beta = kin["s"], kin["t_m"], kin["u_m"], kin["m2"], kin["beta"]
        mz2 = ew["mz"] ** 2
        prop_g = 1 / s_v
        prop_z = 1 / (s_v - mz2)

        c_gam: Dict[Tuple[str, str], mp.mpc] = {}
        c_z: Dict[Tuple[str, str], mp.mpc] = {}
        c_tot: Dict[Tuple[str, str], mp.mpc] = {}
        for le in ("L", "R"):
            ge = coup[f"g_ze_{le}"]
            for lf in ("L", "R"):
                gf = coup[f"g_zf_{lf}"]
                cg = coup["g_ae"] * coup["g_af"] * prop_g
                cz = ge * gf * prop_z
                c_gam[(le, lf)] = cg
                c_z[(le, lf)] = cz
                c_tot[(le, lf)] = cg + cz

        def _contract_d_dim(
            c_left: Mapping[Tuple[str, str], mp.mpc],
            c_right: Mapping[Tuple[str, str], mp.mpc],
        ) -> Tuple[mp.mpc, mp.mpc]:
            w0 = (
                (c_left[("L", "L")] * mp.conj(c_right[("L", "L")]) + c_left[("R", "R")] * mp.conj(c_right[("R", "R")])) * (um ** 2)
                + (c_left[("L", "R")] * mp.conj(c_right[("L", "R")]) + c_left[("R", "L")] * mp.conj(c_right[("R", "L")])) * (tm ** 2)
                + (
                    c_left[("L", "L")] * mp.conj(c_right[("L", "R")])
                    + c_left[("L", "R")] * mp.conj(c_right[("L", "L")])
                    + c_left[("R", "L")] * mp.conj(c_right[("R", "R")])
                    + c_left[("R", "R")] * mp.conj(c_right[("R", "L")])
                )
                * m2
                * s_v
            )
            diag_sum = sum(c_left[k] * mp.conj(c_right[k]) for k in (("L", "L"), ("L", "R"), ("R", "L"), ("R", "R")))
            mass_mix = (
                c_left[("L", "L")] * mp.conj(c_right[("L", "R")])
                + c_left[("L", "R")] * mp.conj(c_right[("L", "L")])
                + c_left[("R", "L")] * mp.conj(c_right[("R", "R")])
                + c_left[("R", "R")] * mp.conj(c_right[("R", "L")])
            )
            w1 = -(s_v / 2) * ((s_v - 2 * m2) * diag_sum + 2 * m2 * mass_mix)
            return w0, w1

        w0_tot, w1_tot = _contract_d_dim(c_tot, c_tot)
        w0_gg, w1_gg = _contract_d_dim(c_gam, c_gam)
        w0_gz, w1_gz = _contract_d_dim(c_gam, c_z)
        w0_zg, w1_zg = _contract_d_dim(c_z, c_gam)
        w0_zz, w1_zz = _contract_d_dim(c_z, c_z)

        s_same = abs(c_tot[("L", "L")]) ** 2 + abs(c_tot[("R", "R")]) ** 2
        s_opp = abs(c_tot[("L", "R")]) ** 2 + abs(c_tot[("R", "L")]) ** 2
        s_mix = 2 * mp.re(c_tot[("L", "L")] * mp.conj(c_tot[("L", "R")]) + c_tot[("R", "L")] * mp.conj(c_tot[("R", "R")]))
        a0_poly = (s_v ** 2 / 4) * (s_same + s_opp) + s_mix * m2 * s_v
        a1_poly = (beta * s_v ** 2 / 2) * (s_same - s_opp)
        a2_poly = (beta ** 2 * s_v ** 2 / 4) * (s_same + s_opp)

    with mp.workdps(dps):
        return {
            "Born": +mp.re(w0_tot),
            "Born_complex": +w0_tot,
            "Born_colour_summed": +(ch["nc"] * mp.re(w0_tot)),
            "Born_eps1": +mp.re(w1_tot),
            "Born_eps2": mp.mpf(0),
            "channels": {
                "gamma_gamma": {"eps0": +w0_gg, "eps1": +w1_gg},
                "gamma_Z": {"eps0": +w0_gz, "eps1": +w1_gz},
                "Z_gamma": {"eps0": +w0_zg, "eps1": +w1_zg},
                "Z_Z": {"eps0": +w0_zz, "eps1": +w1_zz},
                "gamma_times_full_conj": {"eps0": +(w0_gg + w0_gz), "eps1": +(w1_gg + w1_gz)},
                "Z_times_full_conj": {"eps0": +(w0_zg + w0_zz), "eps1": +(w1_zg + w1_zz)},
            },
            "cos_theta_polynomial": {
                "A0_even_const": +a0_poly,
                "A1_odd_linear": +a1_poly,
                "A2_even_quad": +a2_poly,
            },
            "chiral_couplings": {f"{le}{lf}": +c_tot[(le, lf)] for le in ("L", "R") for lf in ("L", "R")},
            "kinematics": {k: +v for k, v in kin.items()},
            "fermion": {k: (+v if isinstance(v, (mp.mpf, mp.mpc)) else v) for k, v in ch.items()},
        }


def compute_qcd_form_factors(
    s: Any,
    m_Q: Any,
    mu: Any = 1,
    cf: Any = None,
    dps: int = 65,
) -> Dict[str, Any]:
    """Compute exact closed-form Li_2 1-loop massive-fermion QCD (or QED if cf=Q_f^2) form factors."""
    with mp.workdps(dps + 20):
        s_val = mp.re(parse_mp(s))
        m_val = mp.re(parse_mp(m_Q))
        mu_val = mp.re(parse_mp(mu))
        cf_val = mp.mpf(4) / mp.mpf(3) if cf is None else parse_mp(cf)
        if m_val <= 0:
            raise ValueError(f"Massive-quark formula requires m_Q > 0, got {m_val}.")
        if mu_val <= 0:
            raise ValueError(f"Renormalization scale mu must be positive, got {mu_val}.")
        m2 = m_val * m_val
        if s_val <= 4 * m2:
            raise ValueError(f"Kinematics below/at threshold: s={s_val} <= 4*m_Q^2={4*m2}.")

        beta = mp.sqrt(1 - 4 * m2 / s_val)
        y = (1 - beta) / (1 + beta)
        log_beta = mp.log(y) + mp.j * mp.pi
        cusp_ratio = (1 + beta * beta) / (2 * beta)
        k_tri = (
            mp.mpf("0.5") * (log_beta ** 2)
            - 2 * mp.polylog(2, y)
            - 2 * log_beta * mp.log(1 - y)
            - (mp.pi ** 2) / 6
        )

        ell_m = mp.log(4 * mp.pi) - mp.euler + mp.log((mu_val ** 2) / m2)
        pref = cf_val / (16 * mp.pi ** 2)

        f2_eps0 = pref * ((1 - beta * beta) / beta) * log_beta

        f1_c_m1 = 1 - ((1 + beta * beta) / beta) * log_beta
        f1_c_0 = -((1 + 2 * beta * beta) / beta) * log_beta - ((1 + beta * beta) / beta) * k_tri
        f1_bare_m1 = pref * f1_c_m1
        f1_bare_0 = pref * (f1_c_0 + f1_c_m1 * ell_m)

        fa_bare_m1 = f1_bare_m1
        fa_bare_0 = f1_bare_0 - f2_eps0

        dz_m1 = -3 * pref
        dz_0 = pref * (-4 - 3 * ell_m)

        qcd1 = -2 * cf_val * (1 + cusp_ratio * log_beta)
        f1_ren_m1 = qcd1 / (16 * mp.pi ** 2)
        f1_fin = f1_bare_0 + dz_0
        fa_ren_m1 = f1_ren_m1
        fa_fin = fa_bare_0 + dz_0

    with mp.workdps(dps):
        return {
            "beta": +beta,
            "y_conformal": +y,
            "L_beta": +log_beta,
            "K_tri": +k_tri,
            "ell_m": +ell_m,
            "qcd1_cusp": +qcd1,
            "F1_bare": {"eps_minus2": mp.mpf(0), "eps_minus1": +f1_bare_m1, "eps0": +f1_bare_0},
            "FA_bare": {"eps_minus2": mp.mpf(0), "eps_minus1": +fa_bare_m1, "eps0": +fa_bare_0},
            "F2": {"eps_minus2": mp.mpf(0), "eps_minus1": mp.mpf(0), "eps0": +f2_eps0},
            "dZf_QCD": {"eps_minus2": mp.mpf(0), "eps_minus1": +dz_m1, "eps0": +dz_0},
            "F1_ren": {"eps_minus2": mp.mpf(0), "eps_minus1": +f1_ren_m1, "eps0": +f1_fin},
            "FA_ren": {"eps_minus2": mp.mpf(0), "eps_minus1": +fa_ren_m1, "eps0": +fa_fin},
            "F1_fin": +f1_fin,
            "FA_fin": +fa_fin,
        }


def _contract_4d_form_factors_with_born(
    f1: mp.mpc,
    fa: mp.mpc,
    f2: mp.mpc,
    kin: Mapping[str, mp.mpf],
    coup: Mapping[str, mp.mpc],
    ew: Mapping[str, Any],
) -> mp.mpc:
    s_v, tm, um, m2 = kin["s"], kin["t_m"], kin["u_m"], kin["m2"]
    mz2 = ew["mz"] ** 2
    prop_g = 1 / s_v
    prop_z = 1 / (s_v - mz2)
    g_ae, g_af = coup["g_ae"], coup["g_af"]
    v_zf, a_zf = coup["v_zf"], coup["a_zf"]

    total = mp.mpc(0)
    for le in ("L", "R"):
        ge = coup[f"g_ze_{le}"]
        c0_l = g_ae * g_af * prop_g + ge * coup["g_zf_L"] * prop_z
        c0_r = g_ae * g_af * prop_g + ge * coup["g_zf_R"] * prop_z
        c1_l = g_ae * g_af * prop_g * f1 + ge * (v_zf * f1 + a_zf * fa) * prop_z
        c1_r = g_ae * g_af * prop_g * f1 + ge * (v_zf * f1 - a_zf * fa) * prop_z
        cp = (g_ae * g_af * prop_g + ge * v_zf * prop_z) * f2

        x_l, x_r = (um ** 2, tm ** 2) if le == "L" else (tm ** 2, um ** 2)
        c0_l_s, c0_r_s = mp.conj(c0_l), mp.conj(c0_r)

        dirac_axial = c1_l * c0_l_s * x_l + c1_r * c0_r_s * x_r + (c1_l * c0_r_s + c1_r * c0_l_s) * m2 * s_v
        pauli_term = cp * (c0_l_s * (x_l + tm * um) + c0_r_s * (x_r + tm * um))
        total += dirac_axial + pauli_term
    return total


def compute_qcd_vertex_full(
    s: Any,
    t: Any = None,
    cos_theta: Any = None,
    channel: str = "b",
    m_Q: Any = None,
    mu: Any = 1,
    cf: Any = None,
    charge: Any = None,
    i3: Any = None,
    ew_inputs: Optional[Mapping[str, Any]] = None,
    dps: int = 65,
) -> Dict[str, Any]:
    """Compute exact 50+ digit 1-loop QCD blocks matching `assembled_full_nlo.wl` identically."""
    with mp.workdps(dps + 20):
        ch = resolve_channel(channel=channel, m_f=m_Q, charge=charge, i3=i3, cf=cf)
        kin = resolve_kinematics(s=s, m_f=ch["m_f"], t=t, cos_theta=cos_theta)
        ew = _resolve_ew(ew_inputs, dps + 20)
        coup = _chiral_couplings(ch["q_f"], ch["i3_f"], ew)
        born = compute_born(
            s=kin["s"],
            t=kin["t"],
            channel=channel,
            m_f=ch["m_f"],
            charge=ch["q_f"],
            i3=ch["i3_f"],
            ew_inputs=ew,
            dps=dps + 20,
        )
        w0 = born["Born"]
        w1 = born["Born_eps1"]

        if ch["cf"] == 0:
            zero_s = {"eps_minus2": mp.mpf(0), "eps_minus1": mp.mpf(0), "eps0": mp.mpf(0)}
            with mp.workdps(dps):
                return {
                    "Born": +w0,
                    "Born_eps1": +w1,
                    "vtx_qqg": dict(zero_s),
                    "QQ1LCT_QCD": dict(zero_s),
                    "QCDRenormalized": dict(zero_s),
                    "HeavyQuarkIR_QCD": dict(zero_s),
                    "QCDIRSubtraction": dict(zero_s),
                    "QCDMinimalPoleRemainder": dict(zero_s),
                    "QCDFactorizedDipoleRemainder": dict(zero_s),
                    "form_factors": None,
                    "kinematics": {k: +v for k, v in kin.items()},
                    "mu": +mp.re(parse_mp(mu)),
                }

        ff = compute_qcd_form_factors(s=kin["s"], m_Q=ch["m_f"], mu=mu, cf=ch["cf"], dps=dps + 20)
        mu_val = mp.re(parse_mp(mu))
        ell_s = mp.log(4 * mp.pi) - mp.euler + mp.log((mu_val ** 2) / kin["s"])

        qcd_rem_eps0 = _contract_4d_form_factors_with_born(
            ff["F1_fin"], ff["FA_fin"], ff["F2"]["eps0"], kin, coup, ew
        )
        ir_coeff_m1 = ff["qcd1_cusp"] / (16 * mp.pi ** 2)
        qcd_ir_m1 = w0 * ir_coeff_m1
        qcd_ir_0 = w1 * ir_coeff_m1

        qcd_ren_m1 = qcd_ir_m1
        qcd_ren_0 = qcd_rem_eps0 + qcd_ir_0

        dz_m1 = ff["dZf_QCD"]["eps_minus1"]
        dz_0 = ff["dZf_QCD"]["eps0"]
        ct_qcd_m1 = dz_m1 * w0
        ct_qcd_0 = dz_0 * w0 + dz_m1 * w1

        vtx_m1 = qcd_ren_m1 - ct_qcd_m1
        vtx_0 = qcd_ren_0 - ct_qcd_0

        qcd_fac_dipole_rem_0 = qcd_rem_eps0 - w0 * ir_coeff_m1 * ell_s

    with mp.workdps(dps):
        return {
            "Born": +w0,
            "Born_colour_summed": +(ch["nc"] * w0),
            "Born_eps1": +w1,
            "vtx_qqg": {"eps_minus2": mp.mpf(0), "eps_minus1": +vtx_m1, "eps0": +vtx_0},
            "QQ1LCT_QCD": {"eps_minus2": mp.mpf(0), "eps_minus1": +ct_qcd_m1, "eps0": +ct_qcd_0},
            "QCDRenormalized": {"eps_minus2": mp.mpf(0), "eps_minus1": +qcd_ren_m1, "eps0": +qcd_ren_0},
            "HeavyQuarkIR_QCD": {"eps_minus2": mp.mpf(0), "eps_minus1": +qcd_ir_m1, "eps0": +qcd_ir_0},
            "QCDIRSubtraction": {"eps_minus2": mp.mpf(0), "eps_minus1": +qcd_ir_m1, "eps0": +qcd_ir_0},
            "QCDMinimalPoleRemainder": {"eps_minus2": mp.mpf(0), "eps_minus1": mp.mpf(0), "eps0": +qcd_rem_eps0},
            "QCDFactorizedDipoleRemainder": {
                "eps_minus2": mp.mpf(0),
                "eps_minus1": mp.mpf(0),
                "eps0": +qcd_fac_dipole_rem_0,
            },
            "form_factors": ff,
            "kinematics": {k: +v for k, v in kin.items()},
            "fermion": {k: (+v if isinstance(v, (mp.mpf, mp.mpc)) else v) for k, v in ch.items()},
            "mu": +mu_val,
        }


def predict_qcd_mu_scaling(
    qcd_ren_eps0_mu0: Any,
    qcd_rem_eps0_mu0: Any,
    s: Any,
    mu0: Any,
    mu: Any,
    t: Any = None,
    cos_theta: Any = None,
    channel: str = "b",
    m_Q: Any = None,
    cf: Any = None,
    ew_inputs: Optional[Mapping[str, Any]] = None,
    dps: int = 65,
) -> Dict[str, Any]:
    with mp.workdps(dps + 20):
        ch = resolve_channel(channel=channel, m_f=m_Q, cf=cf)
        kin = resolve_kinematics(s=s, m_f=ch["m_f"], t=t, cos_theta=cos_theta)
        born = compute_born(s=kin["s"], t=kin["t"], channel=channel, m_f=ch["m_f"], ew_inputs=ew_inputs, dps=dps + 20)
        w0, w1 = born["Born"], born["Born_eps1"]
        beta = kin["beta"]
        log_beta = mp.log((1 - beta) / (1 + beta)) + mp.j * mp.pi
        qcd1 = -2 * ch["cf"] * (1 + ((1 + beta * beta) / (2 * beta)) * log_beta)
        p_m1 = w0 * qcd1 / (16 * mp.pi ** 2)

        mu0_v = mp.re(parse_mp(mu0))
        mu_v = mp.re(parse_mp(mu))
        l_mu = mp.log((mu_v ** 2) / (mu0_v ** 2))
        shift = p_m1 * l_mu

        ren0 = parse_mp(qcd_ren_eps0_mu0)
        rem0 = parse_mp(qcd_rem_eps0_mu0)
        ell_s_mu = mp.log(4 * mp.pi) - mp.euler + mp.log((mu_v ** 2) / kin["s"])

    with mp.workdps(dps):
        return {
            "log_mu2_ratio": +l_mu,
            "QCDRenormalized_eps_minus1": +p_m1,
            "QCDRenormalized_eps0": +(ren0 + shift),
            "QCDIRSubtraction_eps_minus1": +p_m1,
            "QCDIRSubtraction_eps0": +(w1 * qcd1 / (16 * mp.pi ** 2)),
            "QCDMinimalPoleRemainder_eps0": +(rem0 + shift),
            "QCDMinimalPoleRemainder_shift": +shift,
            "QCDFactorizedDipoleRemainder_eps0": +(rem0 + shift - p_m1 * ell_s_mu),
        }


def predict_ew_mu_scaling(
    ew_ren_const_eps0_mu0: Any,
    ew_ir_sub_eps0_mu0: Any,
    ew_rem_const_eps0_mu0: Any,
    s: Any,
    mu0: Any,
    mu: Any,
    t: Any = None,
    cos_theta: Any = None,
    channel: str = "b",
    m_f: Any = None,
    charge: Any = None,
    i3: Any = None,
    ew_inputs: Optional[Mapping[str, Any]] = None,
    dps: int = 65,
) -> Dict[str, Any]:
    with mp.workdps(dps + 20):
        ch = resolve_channel(channel=channel, m_f=m_f, charge=charge, i3=i3)
        kin = resolve_kinematics(s=s, m_f=ch["m_f"], t=t, cos_theta=cos_theta)
        born = compute_born(
            s=kin["s"], t=kin["t"], channel=channel, m_f=ch["m_f"],
            charge=ch["q_f"], i3=ch["i3_f"], ew_inputs=ew_inputs, dps=dps + 20,
        )
        w0, w1 = born["Born"], born["Born_eps1"]
        q_e = mp.mpf(-1)
        q_f = ch["q_f"]
        beta = kin["beta"]
        cusp_ratio = (1 + beta * beta) / (2 * beta)
        log_x = mp.log((1 - beta) / (1 + beta)) + mp.j * mp.pi
        angle_log = mp.log(kin["t_m"] / kin["u_m"])

        mu0_v = mp.re(parse_mp(mu0))
        mu_v = mp.re(parse_mp(mu))
        l_mu = mp.log((mu_v ** 2) / (mu0_v ** 2))
        ell0 = mp.log(4 * mp.pi) - mp.euler + mp.log((mu0_v ** 2) / kin["s"])
        ell = ell0 + l_mu

        qed2 = -2 * (q_e ** 2)
        qed1 = -(q_e ** 2) * (3 + 2 * mp.j * mp.pi) - 2 * (q_f ** 2) * (1 + cusp_ratio * log_x) + 4 * q_e * q_f * angle_log
        qed_pole1_mu0 = qed1 + qed2 * ell0

        e_m2 = w0 * qed2 / (16 * mp.pi ** 2)
        e_m1_mu0 = (w0 * qed_pole1_mu0 + w1 * qed2) / (16 * mp.pi ** 2)
        e_m1_mu = e_m1_mu0 + e_m2 * l_mu

        ren0 = parse_mp(ew_ren_const_eps0_mu0)
        ir0 = parse_mp(ew_ir_sub_eps0_mu0)
        rem0 = parse_mp(ew_rem_const_eps0_mu0)

        ren_shift = e_m1_mu0 * l_mu + mp.mpf("0.5") * e_m2 * (l_mu ** 2)
        ir_shift = (w1 * qed2 / (16 * mp.pi ** 2)) * l_mu
        rem_shift = (w0 / (16 * mp.pi ** 2)) * (qed_pole1_mu0 * l_mu + mp.mpf("0.5") * qed2 * (l_mu ** 2))

        cand_minus_min_mu = (q_e ** 2) * mp.zeta(2) + qed1 * ell + mp.mpf("0.5") * qed2 * (ell ** 2)
        ew_fac_dipole_rem_0 = (rem0 + rem_shift) - (w0 / (16 * mp.pi ** 2)) * cand_minus_min_mu

    with mp.workdps(dps):
        return {
            "log_mu2_ratio": +l_mu,
            "EWRenormalized_const": {
                "eps_minus2": +e_m2,
                "eps_minus1": +e_m1_mu,
                "eps0": +(ren0 + ren_shift),
                "eps0_shift": +ren_shift,
            },
            "EWIRSubtraction": {
                "eps_minus2": +e_m2,
                "eps_minus1": +e_m1_mu,
                "eps0": +(ir0 + ir_shift),
                "eps0_shift": +ir_shift,
            },
            "EWMinimalPoleRemainder_const": {
                "eps0": +(rem0 + rem_shift),
                "eps0_shift": +rem_shift,
            },
            "EWFactorizedDipoleRemainder_const": {
                "eps0": +ew_fac_dipole_rem_0,
            },
        }


def compute_lepton_qed_collinear_diff(
    s: Any,
    cos_theta: Any,
    mu: Any = 1,
    m_heavy: Any = None,
    m_light: Any = None,
    ew_inputs: Optional[Mapping[str, Any]] = None,
    dps: int = 65,
) -> Dict[str, Any]:
    with mp.workdps(dps + 20):
        ew = _resolve_ew(ew_inputs, dps + 20)
        mh_val = mp.re(parse_mp(CHANNEL_PRESETS["tau"]["default_mass"] if m_heavy is None else m_heavy))
        ml_val = mp.re(parse_mp(CHANNEL_PRESETS["mu"]["default_mass"] if m_light is None else m_light))
        s_val = mp.re(parse_mp(s))
        cth_val = mp.re(parse_mp(cos_theta))
        mu_val = mp.re(parse_mp(mu))

        q_l = mp.mpf(-1)
        c_4pi = mp.log(4 * mp.pi) - mp.euler
        delta_f_coll = (
            (q_l ** 2)
            / (16 * mp.pi ** 2)
            * mp.log((ml_val ** 2) / (mh_val ** 2))
            * (mp.log((mu_val ** 4) / ((mh_val ** 2) * (ml_val ** 2))) + 1 + 2 * c_4pi)
        )

        born_m0 = compute_born(
            s=s_val, cos_theta=cth_val, channel="tau", m_f=0, ew_inputs=ew, dps=dps + 20
        )
        w0_m0 = born_m0["Born"]
        asy_shift = delta_f_coll * w0_m0

        qed_heavy = compute_qcd_vertex_full(
            s=s_val, cos_theta=cth_val, channel="tau", m_Q=mh_val, mu=mu_val, cf=q_l ** 2, ew_inputs=ew, dps=dps + 20
        )
        qed_light = compute_qcd_vertex_full(
            s=s_val, cos_theta=cth_val, channel="mu", m_Q=ml_val, mu=mu_val, cf=q_l ** 2, ew_inputs=ew, dps=dps + 20
        )
        exact_qed_vtx_diff = qed_heavy["QCDMinimalPoleRemainder"]["eps0"] - qed_light["QCDMinimalPoleRemainder"]["eps0"]

        dm2_over_s = (mh_val ** 2 - ml_val ** 2) / s_val
        yukawa_scale = (mh_val ** 2 - ml_val ** 2) / (16 * (mp.pi ** 2) * abs(ew["sw"] ** 2) * abs(ew["mw"] ** 2))

    with mp.workdps(dps):
        return {
            "Born_massless": +w0_m0,
            "delta_F_qed_collinear": +delta_f_coll,
            "asymptotic_collinear_shift": +asy_shift,
            "exact_qed_vertex_remainder_diff": +exact_qed_vtx_diff,
            "power_scales": {
                "delta_m2_over_s": +dm2_over_s,
                "kinematic_log_enhanced_scale": +(dm2_over_s * (mp.log(s_val / (mh_val ** 2)) ** 2)),
                "ew_yukawa_nonuniversality_scale": +yukawa_scale,
            },
        }


def verify_s_channel_angular_identities(
    samples: Mapping[Any, Any],
    dps: int = 65,
) -> Dict[str, Any]:
    with mp.workdps(dps + 15):
        parsed = [(mp.re(parse_mp(k)), parse_mp(v)) for k, v in samples.items()]
        pos_pairs: Dict[str, Tuple[mp.mpf, mp.mpc, mp.mpc]] = {}
        for c_k, val_k in parsed:
            if c_k > 0:
                for c_m, val_m in parsed:
                    if abs(c_k + c_m) < mp.mpf("1e-25"):
                        pos_pairs[mp.nstr(c_k, 25)] = (c_k, val_k, val_m)
                        break
        ordered = sorted(pos_pairs.values(), key=lambda row: row[0])
        if len(ordered) < 2:
            raise ValueError("Need at least two +/-cos_theta pairs to verify constant C-odd FB slope.")
        slopes = [(vp - vm) / (2 * c) for (c, vp, vm) in ordered]
        evens = [(c, (vp + vm) / 2) for (c, vp, vm) in ordered]
        max_slope_diff = max(abs(sk - slopes[0]) for sk in slopes[1:])

        curvatures = []
        for idx in range(len(evens) - 1):
            c1, e1 = evens[idx]
            c2, e2 = evens[idx + 1]
            curvatures.append((e1 - e2) / (c1 ** 2 - c2 ** 2))
        # Also include c = 0 if present in samples
        for c_0, val_0 in parsed:
            if abs(c_0) < mp.mpf("1e-25"):
                for c_p, e_p in evens:
                    curvatures.append((e_p - val_0) / (c_p ** 2))
        max_curv_diff = max((abs(ck - curvatures[0]) for ck in curvatures[1:]), default=mp.mpf(0))
        a2_est = curvatures[0]
        a0_est = evens[0][1] - a2_est * (evens[0][0] ** 2)

    with mp.workdps(dps):
        return {
            "A0_even_const": +a0_est,
            "A1_odd_linear": +slopes[0],
            "A2_even_quad": +a2_est,
            "max_odd_slope_discrepancy": +max_slope_diff,
            "max_even_curvature_discrepancy": +max_curv_diff,
            "num_symmetric_pairs": len(ordered),
        }


# ============================================================================
# Native Assembly Report Parsers & High-Precision Run Auditors
# ============================================================================

def extract_run_assembly_metrics(assembly_report: Mapping[str, Any], dps: int = 65) -> Dict[str, Any]:
    """Extract 35-45 digit complex quantities and kinematics from `assembly/report.json`."""
    math_ev = assembly_report.get("mathematical_evidence") or assembly_report.get("result_summary") or {}
    c_pt = assembly_report.get("canonical_point") or {}
    exact = c_pt.get("exact") or {}
    kin_s = math_ev.get("kinematics") or {}

    sec_map: Dict[str, Dict[str, Any]] = {}
    for row in math_ev.get("sector_breakdown") or []:
        sec_map[row["key"]] = row

    qcd_blk = math_ev.get("qcd_contribution") or {}
    ew_blk = math_ev.get("ew_contribution") or {}
    phys = math_ev.get("physics_verification") or {}
    wg1_cc = phys.get("wg1_archive_crosscheck")

    with mp.workdps(dps):
        def _sec_laurent(key: str) -> Dict[int, mp.mpc]:
            row = sec_map.get(key)
            if not row:
                return {-2: mp.mpc(0), -1: mp.mpc(0), 0: mp.mpc(0)}
            return {
                -2: parse_mp(row["eps_minus2"]),
                -1: parse_mp(row["eps_minus1"]),
                0: parse_mp(row["eps_0"]),
            }

        qcd_rem_0 = (
            parse_mp(qcd_blk["uv_ir_finite_remainder"]["finite_eps0"])
            if "uv_ir_finite_remainder" in qcd_blk
            else _sec_laurent("QCDMinimalPoleRemainder")[0]
        )
        qcd_dip_0 = (
            parse_mp(qcd_blk["mu_invariant_dipole_remainder"]["finite_eps0"])
            if "mu_invariant_dipole_remainder" in qcd_blk
            else _sec_laurent("QCDDipoleRemainder")[0]
        )
        ew_rem_0 = (
            parse_mp(ew_blk["uv_ir_finite_remainder"]["finite_eps0"])
            if "uv_ir_finite_remainder" in ew_blk
            else _sec_laurent("EWMinimalPoleRemainder_const")[0]
        )
        ew_dip_0 = (
            parse_mp(ew_blk["mu_invariant_dipole_remainder"]["finite_eps0"])
            if "mu_invariant_dipole_remainder" in ew_blk
            else _sec_laurent("EWDipoleRemainder_const")[0]
        )
        ew_had_0 = (
            parse_mp(ew_blk["hadronic_delta_alpha_over_alpha_eps0"])
            if "hadronic_delta_alpha_over_alpha_eps0" in ew_blk
            else _sec_laurent("VV1LCT_hadronic")[0]
        )
        born_ser = _sec_laurent("born")

        return {
            "exact": dict(exact),
            "kinematics": dict(kin_s),
            "s": exact.get("s") or kin_s.get("s_GeV2"),
            "t": exact.get("t") or kin_s.get("t_GeV2"),
            "cos_theta": exact.get("cosine") or kin_s.get("cos_theta"),
            "mass": exact.get("mass") or kin_s.get("mass_GeV"),
            "mu": exact.get("mu") or kin_s.get("renormalization_scale_GeV"),
            "Born_W0": mp.re(born_ser[0]),
            "sectors": {k: _sec_laurent(k) for k in sec_map},
            "QCDMinimalPoleRemainder_eps0": qcd_rem_0,
            "QCDDipoleRemainder_eps0": qcd_dip_0,
            "EWMinimalPoleRemainder_const_eps0": ew_rem_0,
            "EWDipoleRemainder_const_eps0": ew_dip_0,
            "EWHadronic_coeff_eps0": ew_had_0,
            "wg1_archive_crosscheck": wg1_cc,
        }


def audit_qcd_vertex_run(
    assembly_report: Mapping[str, Any],
    *,
    channel: str,
    ew_inputs: Optional[Mapping[str, Any]] = None,
    min_digits: float = 25.0,
    dps: int = 65,
) -> Dict[str, Any]:
    """Tier 2a auditor: cross-check native quark run against independent closed-form Li2 QCD vertex."""
    with mp.workdps(dps):
        m = extract_run_assembly_metrics(assembly_report, dps=dps)
        t_arg = m["t"] if "t" in (m["exact"] or {}) else None
        c_arg = None if t_arg is not None else m["cos_theta"]
        pred = compute_qcd_vertex_full(
            s=m["s"],
            t=t_arg,
            cos_theta=c_arg,
            channel=channel,
            m_Q=m["mass"],
            mu=m["mu"],
            ew_inputs=ew_inputs,
            dps=dps,
        )
        comparisons = [
            ("Born_W0", m["Born_W0"], pred["Born"]),
            ("vtx_qqg_eps_minus1", m["sectors"]["vtx_qqg"][-1], pred["vtx_qqg"]["eps_minus1"]),
            ("vtx_qqg_eps0", m["sectors"]["vtx_qqg"][0], pred["vtx_qqg"]["eps0"]),
            ("QQ1LCT_QCD_eps_minus1", m["sectors"]["QQ1LCT_QCD"][-1], pred["QQ1LCT_QCD"]["eps_minus1"]),
            ("QQ1LCT_QCD_eps0", m["sectors"]["QQ1LCT_QCD"][0], pred["QQ1LCT_QCD"]["eps0"]),
            ("QCDRenormalized_eps_minus1", m["sectors"]["QCDRenormalized"][-1], pred["QCDRenormalized"]["eps_minus1"]),
            ("QCDRenormalized_eps0", m["sectors"]["QCDRenormalized"][0], pred["QCDRenormalized"]["eps0"]),
            ("QCDMinimalPoleRemainder_eps0", m["QCDMinimalPoleRemainder_eps0"], pred["QCDMinimalPoleRemainder"]["eps0"]),
            ("QCDDipoleRemainder_eps0", m["QCDDipoleRemainder_eps0"], pred["QCDFactorizedDipoleRemainder"]["eps0"]),
        ]
        rows = []
        max_err = mp.mpf(0)
        for name, got, expected in comparisons:
            err = normalized_error(got, expected, dps=dps)
            max_err = max(max_err, err)
            digs = effective_digits(err)
            rows.append({
                "quantity": name,
                "normalized_error": mp.nstr(err, 12),
                "effective_digits": round(digs, 2),
                "passed": digs >= min_digits,
            })
        min_obs_digits = round(effective_digits(max_err), 2)
        return {
            "channel": channel,
            "s_GeV2": str(m["s"]),
            "cos_theta": str(m["cos_theta"]),
            "mu_GeV": str(m["mu"]),
            "max_normalized_error": mp.nstr(max_err, 12),
            "min_effective_digits": min_obs_digits,
            "passed": all(r["passed"] for r in rows),
            "native_QCDMinimalPoleRemainder_eps0": {
                "real": mp.nstr(mp.re(m["QCDMinimalPoleRemainder_eps0"]), 36),
                "imag": mp.nstr(mp.im(m["QCDMinimalPoleRemainder_eps0"]), 36),
            },
            "analytic_Li2_QCDMinimalPoleRemainder_eps0": {
                "real": mp.nstr(mp.re(pred["QCDMinimalPoleRemainder"]["eps0"]), 36),
                "imag": mp.nstr(mp.im(pred["QCDMinimalPoleRemainder"]["eps0"]), 36),
            },
            "rows": rows,
        }


def audit_mu_scale_group(
    reports_by_label: Mapping[str, Mapping[str, Any]],
    *,
    channel: str,
    central_key: str = "central",
    ew_inputs: Optional[Mapping[str, Any]] = None,
    min_digits: float = 25.0,
    dps: int = 65,
) -> Dict[str, Any]:
    """Tier 2b auditor: verify strict mu-invariance of DipoleRemainders and exact analytic log(mu) transport."""
    with mp.workdps(dps):
        extracted = {k: extract_run_assembly_metrics(rep, dps=dps) for k, rep in reports_by_label.items()}
        ref = extracted[central_key]
        ch_meta = resolve_channel(channel=channel, m_f=ref["mass"])
        has_qcd = ch_meta["cf"] != 0

        ew_dips = [m["EWDipoleRemainder_const_eps0"] for m in extracted.values()]
        ew_dip_spread = max(normalized_error(v, ew_dips[0], dps=dps) for v in ew_dips[1:])
        ew_min_rems = [m["EWMinimalPoleRemainder_const_eps0"] for m in extracted.values()]
        ew_min_variation = max(normalized_error(v, ew_min_rems[0], dps=dps) for v in ew_min_rems[1:])

        qcd_dip_spread = mp.mpf(0)
        qcd_min_variation = mp.mpf(0)
        if has_qcd:
            qcd_dips = [m["QCDDipoleRemainder_eps0"] for m in extracted.values()]
            qcd_dip_spread = max(normalized_error(v, qcd_dips[0], dps=dps) for v in qcd_dips[1:])
            qcd_min_rems = [m["QCDMinimalPoleRemainder_eps0"] for m in extracted.values()]
            qcd_min_variation = max(normalized_error(v, qcd_min_rems[0], dps=dps) for v in qcd_min_rems[1:])

        transport_checks = []
        max_transport_err = mp.mpf(0)
        t_arg = ref["t"] if "t" in (ref["exact"] or {}) else None
        c_arg = None if t_arg is not None else ref["cos_theta"]

        for key, cur in extracted.items():
            if key == central_key:
                continue
            ew_pred = predict_ew_mu_scaling(
                ew_ren_const_eps0_mu0=ref["sectors"]["EWRenormalized_const"][0],
                ew_ir_sub_eps0_mu0=ref["sectors"]["EWIRSubtraction"][0],
                ew_rem_const_eps0_mu0=ref["EWMinimalPoleRemainder_const_eps0"],
                s=ref["s"],
                t=t_arg,
                cos_theta=c_arg,
                mu0=ref["mu"],
                mu=cur["mu"],
                channel=channel,
                m_f=ref["mass"],
                ew_inputs=ew_inputs,
                dps=dps,
            )
            err_ew_rem = normalized_error(
                cur["EWMinimalPoleRemainder_const_eps0"],
                ew_pred["EWMinimalPoleRemainder_const"]["eps0"],
                dps=dps,
            )
            max_transport_err = max(max_transport_err, err_ew_rem)
            row_out: Dict[str, Any] = {
                "scale_point": key,
                "mu_GeV": str(cur["mu"]),
                "ew_minimal_pole_transport_error": mp.nstr(err_ew_rem, 12),
                "ew_minimal_pole_transport_digits": round(effective_digits(err_ew_rem), 2),
            }
            if has_qcd:
                qcd_pred = predict_qcd_mu_scaling(
                    qcd_ren_eps0_mu0=ref["sectors"]["QCDRenormalized"][0],
                    qcd_rem_eps0_mu0=ref["QCDMinimalPoleRemainder_eps0"],
                    s=ref["s"],
                    t=t_arg,
                    cos_theta=c_arg,
                    mu0=ref["mu"],
                    mu=cur["mu"],
                    channel=channel,
                    m_Q=ref["mass"],
                    ew_inputs=ew_inputs,
                    dps=dps,
                )
                err_qcd_rem = normalized_error(
                    cur["QCDMinimalPoleRemainder_eps0"],
                    qcd_pred["QCDMinimalPoleRemainder_eps0"],
                    dps=dps,
                )
                max_transport_err = max(max_transport_err, err_qcd_rem)
                row_out["qcd_minimal_pole_transport_error"] = mp.nstr(err_qcd_rem, 12)
                row_out["qcd_minimal_pole_transport_digits"] = round(effective_digits(err_qcd_rem), 2)
            transport_checks.append(row_out)

        worst_err = max(ew_dip_spread, qcd_dip_spread, max_transport_err)
        min_obs_digits = round(effective_digits(worst_err), 2)
        return {
            "channel": channel,
            "s_GeV2": str(ref["s"]),
            "cos_theta": str(ref["cos_theta"]),
            "scales_GeV": {k: str(v["mu"]) for k, v in extracted.items()},
            "ew_minimal_pole_variation_across_mu": mp.nstr(ew_min_variation, 8),
            "ew_dipole_remainder_max_spread": mp.nstr(ew_dip_spread, 12),
            "ew_dipole_invariance_digits": round(effective_digits(ew_dip_spread), 2),
            "qcd_minimal_pole_variation_across_mu": mp.nstr(qcd_min_variation, 8) if has_qcd else None,
            "qcd_dipole_remainder_max_spread": mp.nstr(qcd_dip_spread, 12) if has_qcd else None,
            "qcd_dipole_invariance_digits": round(effective_digits(qcd_dip_spread), 2) if has_qcd else None,
            "analytic_mu_transport_checks": transport_checks,
            "min_effective_digits": min_obs_digits,
            "passed": (
                min_obs_digits >= min_digits
                and ew_min_variation > mp.mpf("1e-5")  # confirms mu actually varied non-trivially before cancellation!
            ),
        }


def audit_lepton_universality_and_crossing(
    energy_pairs: List[Tuple[str, Mapping[str, Any], Mapping[str, Any]]],
    angular_scans_by_channel: Mapping[str, Mapping[str, Mapping[str, Any]]],
    *,
    dps: int = 65,
) -> Dict[str, Any]:
    """Tier 2c auditor: verify (tau - mu) collinear-subtracted power scaling and s-channel angular crossing."""
    with mp.workdps(dps):
        universality_rows = []
        for e_label, mu_rep, tau_rep in energy_pairs:
            m_mu = extract_run_assembly_metrics(mu_rep, dps=dps)
            m_tau = extract_run_assembly_metrics(tau_rep, dps=dps)
            coll = compute_lepton_qed_collinear_diff(
                s=m_tau["s"],
                cos_theta=m_tau["cos_theta"],
                mu=m_tau["mu"],
                m_heavy=m_tau["mass"],
                m_light=m_mu["mass"],
                dps=dps,
            )
            w0 = coll["Born_massless"]
            raw_diff = m_tau["EWMinimalPoleRemainder_const_eps0"] - m_mu["EWMinimalPoleRemainder_const_eps0"]
            sub_diff = raw_diff - coll["exact_qed_vertex_remainder_diff"]

            # Also evaluate pure non-photonic weak boxes (ZZ + WW), which have ZERO collinear QED logs!
            zz_ww_mu = m_mu["sectors"]["box_zz"][0] + m_mu["sectors"]["box_ww"][0]
            zz_ww_tau = m_tau["sectors"]["box_zz"][0] + m_tau["sectors"]["box_ww"][0]
            zz_ww_rel_diff = abs(zz_ww_tau - zz_ww_mu) / max(mp.mpf("1e-30"), abs(w0))

            raw_rel = abs(raw_diff) / abs(w0)
            sub_rel = abs(sub_diff) / abs(w0)
            dm2_s = coll["power_scales"]["delta_m2_over_s"]
            yuk_scale = coll["power_scales"]["ew_yukawa_nonuniversality_scale"]

            universality_rows.append({
                "energy_label": e_label,
                "s_GeV2": str(m_tau["s"]),
                "cos_theta": str(m_tau["cos_theta"]),
                "raw_ew_diff_over_born": mp.nstr(raw_rel, 8),
                "collinear_subtracted_ew_diff_over_born": mp.nstr(sub_rel, 8),
                "suppression_factor_after_collinear_subtraction": round(float(raw_rel / max(sub_rel, mp.mpf("1e-30"))), 2),
                "zz_plus_ww_box_diff_over_born": mp.nstr(zz_ww_rel_diff, 8),
                "delta_m2_over_s": mp.nstr(dm2_s, 8),
                "sm_yukawa_nonuniversality_floor": mp.nstr(yuk_scale, 8),
            })

        # 1. Verify strict monotonic O((m_tau^2 - m_mu^2)/s) power scaling of collinear-subtracted EW virtual diff across all s
        sub_vals = [parse_mp(r["collinear_subtracted_ew_diff_over_born"]) for r in universality_rows]
        monotone_collinear_power = all(sub_vals[i] > sub_vals[i + 1] for i in range(len(sub_vals) - 1))
        order_one_power_ratio = all(
            mp.mpf("0.1") <= (parse_mp(r["collinear_subtracted_ew_diff_over_born"]) / parse_mp(r["delta_m2_over_s"])) <= mp.mpf("10.0")
            for r in universality_rows
        )
        # 2. Verify high-energy continuum (s >= 4*M_Z^2 > 35000 GeV^2, away from s<<M_W^2 decoupling and s=M_Z^2 Z-pole Born resonance)
        #    monotonic power suppression of non-resonant (ZZ+WW) boxes
        continuum_zz_ww = [
            parse_mp(r["zz_plus_ww_box_diff_over_born"])
            for r in universality_rows
            if parse_mp(r["s_GeV2"]) >= mp.mpf(35000)
        ]
        monotone_zz_ww = all(continuum_zz_ww[i] > continuum_zz_ww[i + 1] for i in range(len(continuum_zz_ww) - 1))
        # 3. Verify collinear subtraction suppresses the O(1) QED log mismatch at high energy (>= 91.2 GeV)
        high_e_suppressed = all(
            r["suppression_factor_after_collinear_subtraction"] > 5.0
            for r in universality_rows
            if parse_mp(r["s_GeV2"]) >= mp.mpf(8000)
        )

        crossing_rows = []
        all_crossing_ok = True
        for ch, ang_map in angular_scans_by_channel.items():
            born_samples = {}
            se_samples = {}
            eev_samples = {}
            qqv_samples = {}
            for ang_str, rep in ang_map.items():
                em = extract_run_assembly_metrics(rep, dps=dps)
                born_samples[ang_str] = em["Born_W0"]
                se_samples[ang_str] = em["sectors"]["se_vv"][0]
                eev_samples[ang_str] = em["sectors"]["vtx_eev"][0]
                qqv_samples[ang_str] = em["sectors"]["vtx_qqv"][0]
            b_id = verify_s_channel_angular_identities(born_samples, dps=dps)
            se_id = verify_s_channel_angular_identities(se_samples, dps=dps)
            eev_id = verify_s_channel_angular_identities(eev_samples, dps=dps)
            qqv_id = verify_s_channel_angular_identities(qqv_samples, dps=dps)
            max_disc = max(
                b_id["max_odd_slope_discrepancy"],
                b_id["max_even_curvature_discrepancy"],
                se_id["max_odd_slope_discrepancy"],
                se_id["max_even_curvature_discrepancy"],
                eev_id["max_odd_slope_discrepancy"],
                eev_id["max_even_curvature_discrepancy"],
                qqv_id["max_odd_slope_discrepancy"],
                qqv_id["max_even_curvature_discrepancy"],
            )
            digs = round(effective_digits(max_disc), 2)
            ok = digs >= 25.0
            all_crossing_ok = all_crossing_ok and ok
            crossing_rows.append({
                "channel": ch,
                "max_s_channel_polynomial_crossing_residual": mp.nstr(max_disc, 12),
                "effective_digits": digs,
                "passed": ok,
            })

        return {
            "passed": bool(monotone_collinear_power and order_one_power_ratio and monotone_zz_ww and high_e_suppressed and all_crossing_ok),
            "monotone_collinear_subtracted_power_scaling": monotone_collinear_power,
            "order_one_delta_m2_over_s_scaling": order_one_power_ratio,
            "monotone_zz_ww_power_scaling": monotone_zz_ww,
            "high_energy_collinear_log_cancellation": high_e_suppressed,
            "universality_energy_scaling": universality_rows,
            "angular_crossing_identities": crossing_rows,
        }
