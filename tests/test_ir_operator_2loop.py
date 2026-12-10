"""Production regression suite for universal massive mixed QCD-EW two-loop IR operator.

Migrated cleanly from certified Lab-2 (`experiments/universal_2l_ir_lab/ir_operator_2loop.py`,
SHA-256 bb713adf1920b05b18b6d30c544449ba4b555732c6bdd0477fd279de530b45b0) into
`src/hep_agent/ir_operator_2loop.py`.
Runs cleanly on both local workstation and WG1 server `.venv` (zero sympy requirement).
"""
from __future__ import annotations

from dataclasses import replace
from decimal import Decimal, localcontext
from functools import lru_cache
import hashlib
from itertools import combinations
from pathlib import Path
from random import Random
import re

import pytest

from hep_agent.ir_operator_2loop import (
    Collinear,
    Conventions,
    DiracFlavor,
    ExternalLeg,
    FNPY,
    GaugeTheory,
    IR,
    Kernel,
    Laurent,
    MINIMAL,
    Momentum,
    PAPER,
    is_matrix,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
IR_MODULE_PATH = REPO_ROOT / "src/hep_agent/ir_operator_2loop.py"
EXPECTED_LAB2_SHA256 = "bb713adf1920b05b18b6d30c544449ba4b555732c6bdd0477fd279de530b45b0"
TOL = "1e-75"

# Five generic test channel cards (never hardcoded in src/hep_agent/ir_operator_2loop.py).
ELECTRON = ("e-", 0, -1, 0, "fermion")
POSITRON = ("e+", 0, 1, 0, "fermion")
CHANNELS = {
    "bb": (
        6561,
        -956,
        ("b", "209/50", "-1/3", "4/3", "fermion"),
        ("bbar", "209/50", "1/3", "4/3", "fermion"),
    ),
    "tt": (
        250000,
        -65000,
        ("t", "172.69", "2/3", "4/3", "fermion"),
        ("tbar", "172.69", "-2/3", "4/3", "fermion"),
    ),
    "mumu": (
        6561,
        -2187,
        ("mu-", "0.105660", -1, 0, "fermion"),
        ("mu+", "0.105660", 1, 0, "fermion"),
    ),
    "ZH": (62500, -15000, ("Z", "91.1535", 0, 0, "vector"), ("H", "125.1", 0, 0, "scalar")),
    "WW": (62500, -16000, ("W+", "80.3580", 1, 0, "vector"), ("W-", "80.3580", -1, 0, "vector")),
}

# Locked Lab-2 reference benchmark inputs (arXiv:2611.17171 Table I + NLO benchmark).
REF = {
    "MZ_pole_GeV": "91.1535",
    "born0": {
        "real": "3.65772347479999356863075741440235697634912131",
        "imaginary": "0.",
    },
    "born1": "-5.5028344975570385339900296790572368",
    "born2": "0",
    "qcd_ren": [
        {
            "epsilon_power": -2,
            "real": "-0.00000000000000000000000000000000000000000000000000000000008940240983564034226855677789948261851596",
            "imaginary": "-0.00000000000000000000000000000000000000000000000000000000002277534282793634078839838508283919253590",
        },
        {
            "epsilon_power": -1,
            "real": "0.3040821120092945472075294759575586445112",
            "imaginary": "-0.1940510391310236095651474596429321235775",
        },
        {
            "epsilon_power": 0,
            "real": "-0.9833082436483119770761508531046418351434",
            "imaginary": "1.325337162797260378714312161994179618968",
        },
    ],
    "ew_ren": [
        {
            "epsilon_power": -2,
            "real": "-0.04632560898788749776588136295821564652788",
            "imaginary": "0.0000000000000000000000000000000000000000000000000000000001083147408140243744397283894290332231017",
        },
        {
            "epsilon_power": -1,
            "real": "0.2882187223821499471139877125901461763979",
            "imaginary": "-0.1617071127970059607176627321377641857169",
        },
        {
            "epsilon_power": 0,
            "real": "-2.892555636801629332807467297130506588383",
            "imaginary": "-0.9546296716779434139215984379243396740472",
        },
    ],
    "ew_had": {
        "real": "0.2910723857388413198411342210017063508375",
        "imaginary": "0.",
    },
    "paper_qcd_hard_eps1": [
        "-1383.07076954076883113542370436951",
        "338.556888894579881133282445581853",
    ],
    "table_i_published": {
        "r2_-3": ["96.0374448313433847541171432268", "-61.2866236749924468940553952081"],
        "r2_-2": ["-1039.99871537577438129779093702", "1135.43392566315541196550978211"],
        "r2_-1": ["4615.6738545989896322390967459", "-10104.2147016345237628632516080"],
        "r3_-2": ["490.35173441450795255059930236", "-92.52405886965106370664477706"],
        "r3_-1_const": ["2752.6967843339241011416246106", "4752.5686336634197639490937592"],
        "r3_-1_had": ["-603.4210623033668745288841917", "385.0752134013571344891444095"],
    },
    "table_i_row1": {
        "-3": ["-96.0374448313433847541171432268", "61.2866236749924468940553952081"],
        "-2": ["549.64698096126642874719163466", "-1042.90986679350434825886500505"],
        "-1_const": ["-7368.3706389329137333807213566", "5351.6460679711039989141578487"],
        "-1_had": ["603.4210623033668745288841917", "-385.0752134013571344891444095"],
    },
    "table_i_archived_native": {
        "r2_-3": ["96.037444831343384754117143226766", "-61.286623674992446894055395208109"],
        "r2_-2": ["-1039.9987153757743812977909370189", "1135.4339256631554119655097821076"],
        "r2_-1": ["4615.6738545989896322390967459318", "-10104.214701634523762863251607950"],
        "r3_-2": ["490.35173441450795255059930236097", "-92.524058869651063706644777056709"],
        "r3_-1_const": ["2752.6967843339241011416246106220", "4752.5686336634197639490937592252"],
        "r3_-1_had": ["-603.4210623033668745288841916897", "385.0752134013571344891444095335"],
    },
    "suite_analytic_Li2_QCD_minimal_eps0": {
        "real": "-0.525834203419984650302501097547313358",
        "imag": "1.03339854037983525336584610623935367",
    },
}


def legs_for(*particles):
    return [
        ExternalLeg(name, mass, charge, color, i < 2, kind)
        for i, (name, mass, charge, color, kind) in enumerate(particles)
    ]


def dots_22(ir, s, t, m3, m4):
    s, t, m3, m4 = map(ir.real, (s, t, m3, m4))
    u = m3 * m3 + m4 * m4 - s - t
    return {
        (0, 1): s,
        (0, 2): m3 * m3 - t,
        (0, 3): m4 * m4 - u,
        (1, 2): m3 * m3 - u,
        (1, 3): m4 * m4 - t,
        (2, 3): s - m3 * m3 - m4 * m4,
    }


def point(ir, name):
    s, t, a, b = CHANNELS[name]
    return legs_for(ELECTRON, POSITRON, a, b), dots_22(ir, s, t, a[1], b[1])


def channel_at(ir, name, mu=1, scheme=FNPY):
    legs, dots = point(ir, name)
    return ir.build(legs, mu, dots, scheme=scheme, reference_s=dots[0, 1])


def pair(ir, mass, charge, color, s, mu=1, scheme=FNPY):
    m, s = ir.real(mass), ir.real(s)
    legs = [
        ExternalLeg("particle", m, charge, color, False),
        ExternalLeg("antiparticle", m, -ir.real(charge), color, False),
    ]
    return ir.build(legs, mu, {(0, 1): s - 2 * m * m}, scheme=scheme, reference_s=s)


def four_colored(ir):
    a = [["-3/4", 0], [0, "1/4"]]
    b = [[0, "3/4"], ["1/4", "-1/2"]]
    d = [[0, "-3/4"], ["-1/4", "-1/2"]]
    colors = {(0, 1): a, (2, 3): a, (0, 2): b, (1, 3): b, (0, 3): d, (1, 2): d}
    legs = [
        ExternalLeg(str(i), 0, q, "3/4", i < 2)
        for i, q in enumerate(("1/3", "-1/3", "1/3", "-1/3"))
    ]
    return legs, dots_22(ir, 100, -21, 0, 0), colors


def raw(c, x):
    if is_matrix(x):
        return [[raw(c, x[i, j]) for j in range(x.cols)] for i in range(x.rows)]
    if c.im(x):
        return {"re": c.nstr(c.re(x), c.dps), "im": c.nstr(c.im(x), c.dps)}
    return c.nstr(c.re(x), c.dps)


def test_0_promoted_lab2_sha256_and_zero_hardcoding():
    """Verify promoted src/hep_agent/ir_operator_2loop.py matches certified Lab-2 SHA-256 and has zero hardcoded channels."""
    assert IR_MODULE_PATH.is_file()
    digest = hashlib.sha256(IR_MODULE_PATH.read_bytes()).hexdigest()
    assert digest == EXPECTED_LAB2_SHA256
    src = IR_MODULE_PATH.read_text(encoding="utf-8")
    for forbidden in (r"(?i)\bbbbar\b", r"(?i)\bttbar\b", r"(?i)\bee_zh\b", r"209/50", r"-1/3", r"\bm_b\b", r"\bmb\b"):
        assert not re.findall(forbidden, src), f"Forbidden hardcoded token {forbidden!r} in ir_operator_2loop.py"


@lru_cache(None)
def _check_rg():
    ir = IR()
    c = ir.mp
    rng = Random(20261129)
    rgmax = dict.fromkeys(("s", "e", "se"), c.zero)
    inverse = additive = c.zero
    for j in range(10):
        mass = rng.randint(1, 24) if j % 3 else 0
        s = 4 * mass**2 + rng.randint(200, 53000)
        cosine = c.mpf(rng.randint(-87, 87)) / 100
        t = mass**2 - s * (1 - c.sqrt(1 - 4 * c.mpf(mass) ** 2 / s) * cosine) / 2
        mu = rng.randint(1, 190)
        _, _, a, b = CHANNELS["bb"]
        legs = legs_for(ELECTRON, POSITRON, (a[0], mass, *a[2:]), (b[0], mass, *b[2:]))
        dots = dots_22(ir, s, t, mass, mass)

        def at_mu(lnmu):
            return ir.build(legs, c.exp(lnmu), dots)

        base = at_mu(c.log(mu))

        def log_coeff(op, kind, p):
            if kind == "se":
                return op.z_mix.at(p) - (op.strong * op.em + op.em * op.strong).at(p) / 2
            return (op.strong if kind == "s" else op.em).at(p)

        for kind, L, gamma in (
            ("s", 1, base.gamma_s),
            ("e", 1, base.gamma_e),
            ("se", 2, base.gamma_se),
        ):
            for p in range(-4, 1):
                slope = c.diff(lambda x: log_coeff(at_mu(x), kind, p), c.log(mu))
                resid = slope - 2 * L * log_coeff(base, kind, p - 1) + (gamma if p == 0 else 0)
                rgmax[kind] = max(rgmax[kind], abs(resid))
        inv = base.z_mix + base.inverse_mix - base.strong * base.em - base.em * base.strong
        sub = base.additive_mix + base.strong * base.em + base.em * base.strong - base.z_mix
        inverse = max(inverse, *(abs(inv.at(p)) for p in range(-4, 1)))
        additive = max(additive, *(abs(sub.at(p)) for p in range(-4, 1)))

    legs, dots, colors = four_colored(ir)

    def op_at(x):
        return ir.build(legs, c.exp(x), dots, color_dipoles=colors)

    op = op_at(c.zero)
    matres = c.zero
    for a_i in range(2):
        for b_i in range(2):
            for kind, L, g in (("s", 1, op.gamma_s), ("e", 1, op.gamma_e), ("se", 2, op.gamma_se)):

                def entry(op0, p):
                    v = (
                        op0.z_mix.at(p) - (op0.strong * op0.em + op0.em * op0.strong).at(p) / 2
                        if kind == "se"
                        else (op0.strong if kind == "s" else op0.em).at(p)
                    )
                    return v[a_i, b_i] if is_matrix(v) else 0

                for p in (-4, -3, -2, -1, 0):
                    r = (
                        c.diff(lambda x: entry(op_at(x), p), c.zero)
                        - 2 * L * entry(op, p - 1)
                        + (g[a_i, b_i] if p == 0 else 0)
                    )
                    matres = max(matres, abs(r))
    return raw(c, max(*rgmax.values(), matres, inverse, additive))


def test_1_rg_and_inverse():
    assert Decimal(_check_rg()) < Decimal(TOL)


def _triangle_finite_real(c, v):
    y = (1 - v) / (1 + v)
    logx = c.log(y) + c.j * c.pi
    tri = logx**2 / 2 - 2 * c.polylog(2, y) - 2 * logx * c.log(1 - y) - c.pi**2 / 6
    residue = -2 - (1 + v * v) * logx / v
    return c.re(
        -(1 + 2 * v * v) * logx / v
        - (1 + v * v) * tri / v
        - 4
        + residue * (c.log(4 * c.pi) - c.euler)
    )


def test_2_physical_limits_zh_zero_and_ttbar_poles():
    ir = IR(310)
    c = ir.mp
    cf, q, mu = ir.real("4/3"), ir.real("-1/3"), ir.real(7)
    mass, s = ir.real("1e-48"), ir.real(100)
    h, l = pair(ir, mass, q, cf, s, mu), pair(ir, 0, q, cf, s, mu)
    errors = {}
    for name, weight in (("gamma_s", cf), ("gamma_e", q * q)):
        errors["small_mass_" + name] = abs(
            getattr(h, name) - getattr(l, name) - 2 * weight * (4 * c.log(mu / mass) + 1)
        )
    ab = -c.mpf(3) / 2 + 2 * c.pi**2 - 24 * c.zeta(3)
    errors["small_mass_connected_matching"] = abs(h.gamma_se - l.gamma_se + 4 * cf * q * q * ab)

    v = ir.real("1e-86")
    threshold_s = 4 / (1 - v * v)
    h_thr = pair(ir, 1, q, cf, threshold_s)
    errors["threshold_phase"] = abs(v * c.im(h_thr.strong.at(-1)) / cf + c.pi)
    errors["threshold_real_soft_constant"] = abs(c.re(h_thr.strong.at(-1)) / (cf * v * v) - c.mpf(8) / 3)
    errors["threshold_mixed_double_pole"] = abs(v * v * h_thr.z_mix.at(-2) / (cf * q * q) + c.pi**2)
    errors["threshold_real_finite_Coulomb"] = abs(v * _triangle_finite_real(c, v) - c.pi**2)

    # ZH strictly zero mixed operator (pure UV check) and ttbar dynamic non-zero mixed poles
    for singlet in ("mumu", "ZH", "WW"):
        op_sing = channel_at(ir, singlet)
        assert all(op_sing.strong.at(p) == 0 and op_sing.z_mix.at(p) == 0 for p in range(-4, 1))
    zh = channel_at(ir, "ZH")
    errors["ZH_initial_only"] = abs(
        zh.em.at(-1) - (-3 - 2 * c.j * c.pi - 2 * c.log(1 / ir.real(CHANNELS["ZH"][0])))
    )
    tt = channel_at(ir, "tt")
    assert tt.z_mix.at(-4) == 0
    assert abs(tt.z_mix.at(-3)) > 1
    assert abs(tt.z_mix.at(-2)) > 1
    assert tt.z_mix.at(-1) == 0
    tt_paper = channel_at(ir, "tt", scheme=PAPER)
    assert tt_paper.z_mix.at(-4) == 0
    assert abs(tt_paper.z_mix.at(-3)) > 1
    assert abs(tt_paper.z_mix.at(-2)) > 1
    assert abs(tt_paper.z_mix.at(-1)) > 1

    # Pure 2-loop cusp quadrature
    ir2 = IR(125)
    d = ir2.mp
    ca, tr = ir2.real(3), ir2.real("5/2")
    p2, z3 = d.pi**2 / 6, d.zeta(3)
    a0 = ir2.real("1.13")
    z = d.exp(-2 * a0)
    li2 = d.quad(lambda t: -d.log1p(-z * t) / t, [0, 1])
    li3 = d.quad(lambda t: d.log(t) * d.log1p(-z * t) / t, [0, 1])

    def cusp_ref(b):
        r = d.coth(b)
        k = (d.mpf(268) / 9 - 8 * p2) * ca - 80 * tr / 9
        return k * b * r + 8 * ca * (
            r * r * (li3 + b * li2 - z3 + p2 * b + b**3 / 3)
            + r * (li2 - 2 * b * d.log(1 - z) - p2 * (1 + b) - b * b - b**3 / 3)
            + p2
            + z3
            + b * b
        )

    for b in (a0, a0 - d.j * d.pi):
        assert abs(ir2.massive_cusp(b, ca, tr)[1] - cusp_ref(b)) < ir2.real("1e-100")
    assert max(errors.values()) < ir.real(TOL)


def _benchmark_input(ir):
    def number(v):
        return ir.number((v["real"], v["imaginary"]))

    born = Laurent(0, (number(REF["born0"]), ir.real(REF["born1"]), ir.real(REF["born2"])), True)

    def loop(key):
        rows = REF[key]
        return ir.normalize(
            Laurent(-2, tuple(number(x) for x in rows)),
            1,
            0,
            source_units="unit_vertices",
            source_measure="retained",
            target_measure="retained",
        )

    had = ir.normalize(
        Laurent(0, (number(REF["ew_had"]),)),
        1,
        0,
        source_units="unit_vertices",
        source_measure="retained",
        target_measure="retained",
    )
    return born, loop("qcd_ren"), loop("ew_ren"), had


def test_3_table_i_28_to_30_digit_match():
    ir = IR()
    c = ir.mp
    born, ms, me, had = _benchmark_input(ir)
    op = channel_at(ir, "bb", scheme=PAPER)
    hs = [ms.at(i) - op.strong.on(born, i) for i in range(-2, 1)]
    he = [me.at(i) - op.em.on(born, i) for i in range(-2, 1)]
    hs.append(ir.number(REF["paper_qcd_hard_eps1"]))
    hs, he = Laurent(-2, tuple(hs)), Laurent(-2, tuple(he))
    computed = {f"r2_{p}": -op.z_mix.on(born, p) for p in (-3, -2, -1)}
    computed["r3_-2"] = -op.em.on(hs, -2) - op.strong.on(he, -2)
    computed["r3_-1_const"] = -op.em.on(hs, -1) - op.strong.on(he, -1)
    computed["r3_-1_had"] = -op.strong.on(had, -1)

    with localcontext() as dc:
        dc.prec = 110
        for key, v in computed.items():
            paper = REF["table_i_published"][key]
            z = ir.number(paper)
            assert abs(v - z) / abs(z) < ir.real("5e-29")
            historical = ir.number(REF["table_i_archived_native"][key])
            assert abs(v - historical) / abs(historical) < ir.real("1e-30")
            for x, t_str in zip((v.real, v.imag), paper):
                t = Decimal(t_str)
                assert Decimal(c.nstr(x, 90)).quantize(Decimal(1).scaleb(t.as_tuple().exponent)) == t

    minimal = channel_at(ir, "bb", scheme=MINIMAL)
    native_h0 = (ms.at(0) - minimal.strong.on(born, 0)) / (16 * c.pi**2)
    check = REF["suite_analytic_Li2_QCD_minimal_eps0"]
    assert abs(native_h0 - ir.number((check["real"], check["imag"]))) < ir.real("1e-34")


def test_4_gate42b_fnpy_linear_operator_100_digits():
    """Verify FNPY heavy-quark pair operator against explicit exact heavy-quark soft anomalous dimension."""
    for direction in (1, -1):
        ir = IR(110, Conventions(direction=direction))
        c = ir.mp
        s = ir.real("6561")
        m = ir.real("209/50")
        q = ir.real("-1/3")
        cf = ir.real("4/3")
        beta = c.sqrt(1 - 4 * m * m / s)
        gamma_soft = -2 * (1 + ((1 + beta * beta) / (2 * beta)) * (c.log((1 - beta) / (1 + beta)) + direction * c.j * c.pi))
        i10 = q * q * gamma_soft
        i01 = cf * gamma_soft
        op = pair(ir, "209/50", "-1/3", "4/3", "6561")
        assert abs(op.strong.at(-1) - i01) < ir.real("1e-100")
        assert abs(op.em.at(-1) - i10) < ir.real("1e-100")
        assert abs(op.inverse_mix.at(-2) - i10 * i01) < ir.real("1e-100")
        for p in (-4, -3, -1, 0):
            assert abs(op.inverse_mix.at(p)) < ir.real("1e-100")


def test_5_scheme_and_scale_roundtrip():
    ir = IR()
    c = ir.mp
    mz = ir.real(REF["MZ_pole_GeV"])
    scales = [ir.real(1), mz / 2, mz, 2 * mz]
    b = ir.series(0, [("3/2", "1/2"), "-1/3", "2/5"], exact=True)
    h = (
        ir.series(0, [2, ("-1/7", 3), 5]),
        ir.series(0, [1, -7, ("3/2", 1)]),
        ir.series(0, [(-3, 1), 6, ("2/5", 3)]),
    )

    def error(got, want):
        return max(abs(v.at(k) - w.at(k)) for v, w in zip(got, want) for k in range(3))

    legs, dots = point(ir, "bb")
    start = ir.build(legs, 1, dots, scheme=FNPY, reference_s=dots[0, 1])
    for mu in scales:
        for scheme in (FNPY, MINIMAL, PAPER):
            end = ir.build(legs, mu, dots, scheme=scheme, reference_s=dots[0, 1])
            direct = ir.convert_hard(start, end, b, *h, through=2)
            back = ir.convert_hard(end, start, b, *direct, through=2)
            assert error(back, h) < ir.real(TOL)
            _, *kernels = ir.hard_transition(start, end)
            assert all(abs(k.at(p)) < ir.real(TOL) for k in kernels for p in range(-4, 0))


def test_6_negative_controls_wrong_charge_mass_and_measure():
    ir = IR()
    c = ir.mp
    legs, dots = point(ir, "bb")
    b, _, ew, _ = _benchmark_input(ir)

    # NC-Lab2A: wrong final charge Q_b -> 2/3
    mutant = [*legs[:2], replace(legs[2], electric_charge="2/3"), replace(legs[3], electric_charge="-2/3")]
    alt = ir.build(mutant, 1, dots, scheme=PAPER, reference_s=dots[0, 1])
    target = ir.number(REF["table_i_published"]["r2_-2"])
    assert abs(-alt.z_mix.on(b, -2) - target) > ir.real("100")

    # NC-Lab2B: wrong mass m_t at bbbar point -> unphysical domain rejection + above-threshold shift
    mt = ir.real(CHANNELS["tt"][2][1])
    mutated = [*legs[:2], replace(legs[2], momentum_or_mass=mt), replace(legs[3], momentum_or_mass=mt)]
    with pytest.raises(ValueError):
        ir.build(mutated, 1, dots_22(ir, 6561, -956, mt, mt))
    ss = ir.real(250000)

    def _fixed_angle(m):
        t_val = m * m - ss * (1 - c.sqrt(1 - 4 * m * m / ss) / 3) / 2
        ll = [*legs[:2], replace(legs[2], momentum_or_mass=m), replace(legs[3], momentum_or_mass=m)]
        return ir.build(ll, 1, dots_22(ir, ss, t_val, m, m))

    assert abs(_fixed_angle(mt).strong.at(-1) - _fixed_angle(ir.real("4.18")).strong.at(-1)) > ir.real("10")

    # NC-Lab2C: missing S_eps division on EW 1L amplitude
    correct = ir.normalize(ew, 1, -1, source_units="expansion_coefficients", source_measure="retained", target_measure="divided")
    gate = channel_at(ir, "bb")
    assert abs(correct.at(-1) - gate.em.on(b, -1)) < ir.real("1e-30")
    assert abs(ew.at(-1) - gate.em.on(b, -1)) > ir.real("10")


def test_7_interference_four_poles_and_guards():
    ir = IR()
    c = ir.mp
    legs, dots, colors = four_colored(ir)
    op = ir.build(legs, 1, dots, color_dipoles=colors)
    v = lambda x, y: ir.matrix([[x], [y]])
    b = Laurent(0, (v(1, (2, 1)), v((-1, 2), 3), v(2, 0), v(1, -1), v(1, 4)), True)
    hs = Laurent(0, (v(2, -1), v((3, -1), 2), v(2, 4)), True)
    he = Laurent(0, (v((-1, 2), 5), v(4, 2), v(1, (-1, 2))), True)
    ms = Laurent(-2, tuple(op.strong.on(b, p) + hs.at(p) for p in range(-2, 3)))
    me = Laurent(-2, tuple(op.em.on(b, p) + he.at(p) for p in range(-2, 3)))
    metric = ir.matrix([[1, 0], [0, 3]])
    out = ir.interference(op, b, ms, me, metric=metric, through=0)
    assert all(out[p] != 0 for p in (-4, -3, -2, -1))
    with pytest.raises(ValueError, match=r"epsilon\^2"):
        ir.interference(op, b, Laurent(-2, ms.values[:-1]), me, metric=metric)
    with pytest.raises(ValueError, match="Hermitian"):
        ir.interference(op, b, ms, me, metric=[[1, 3], [0, 1]])


def test_8_general_species_and_momenta_invariance():
    ir = IR(105)
    ps = [(10, 0, 0, 10), (10, 0, 0, -10), (5, 5, 0, 0), (5, -5, 0, 0), (5, 0, 5, 0), (5, 0, -5, 0)]
    legs = [ExternalLeg(str(i), Momentum(0, p), 1 if i % 2 else -1, 0, i < 2) for i, p in enumerate(ps)]
    a = ir.build(legs, 3)
    dots = {(i, j): 2 * ir.dot(ps[i], ps[j]) for i, j in combinations(range(6), 2)}
    b = ir.build([replace(v, momentum_or_mass=0) for v in legs], 3, dots)
    assert abs(a.em.at(-1) - b.em.at(-1)) < ir.real(TOL)
    flavors = (DiracFlavor("2/3", 3, "1/2", "4/3"), DiracFlavor(-1, 1, 0, 0))
    ir_gt = IR(theory=GaugeTheory(3, flavors))
    aa = [ExternalLeg(str(i), 0, 0, 0, False, "photon") for i in range(2)]
    gg = [ExternalLeg(str(i), 0, 0, 3, False, "gluon") for i in range(2)]
    assert abs(ir_gt.build(aa, 1, {}).gamma_se - ir_gt.real("128/9")) < ir_gt.real(TOL)
    assert abs(ir_gt.build(gg, 1, {(0, 1): 10}).gamma_se - ir_gt.real("16/9")) < ir_gt.real(TOL)
