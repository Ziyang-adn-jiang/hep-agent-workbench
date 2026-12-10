"""QCD x QED amplitude IR subtraction at bidegrees (1,0), (0,1), (1,1).

s precedes e in order labels. Inputs use future-directed physical momenta and
physical (un-crossed) electric charges. Each IR instance owns its mp context.
See DERIVATION_NOTES.md for the logarithm of Z and definitions of the schemes.
"""

from dataclasses import dataclass
from fractions import Fraction
from itertools import combinations
from math import factorial
from collections.abc import Mapping

from mpmath import mp


FNPY = "fnpy_massive_2loop_s_eps"
MINIMAL = "minimal_poles"
PAPER = "eq9_factorized"


@dataclass(frozen=True)
class Conventions:
    dimension: str = "4-2*eps"
    s_epsilon: str = "(4*pi*exp(-EulerGamma))**eps"
    coupling_basis: str = "alpha_s/(4*pi),alpha/(4*pi)"
    direction: int = 1  # +1 = loop times Born-conjugate
    scheme: str = FNPY

    def __post_init__(self):
        if (
            self.dimension != "4-2*eps"
            or self.s_epsilon != "(4*pi*exp(-EulerGamma))**eps"
            or self.coupling_basis != "alpha_s/(4*pi),alpha/(4*pi)"
        ):
            raise ValueError("Unsupported normalization. Convert input units before evaluation.")
        if self.direction not in (-1, 1) or self.scheme not in (FNPY, MINIMAL, PAPER):
            raise ValueError("Unknown i0 orientation or subtraction scheme")


@dataclass(frozen=True)
class Momentum:
    """Real pole mass and four future-directed components in (+---) metric."""

    mass: object
    components: tuple


@dataclass(frozen=True)
class Collinear:
    """Optional per-leg non-cusp anomalous dimensions in the stated coupling basis."""

    qcd: object
    qed: object
    mixed: object


@dataclass(frozen=True)
class ExternalLeg:
    label: str
    momentum_or_mass: object
    electric_charge: object
    color_casimir_cf: object
    is_incoming: bool
    kind: str = "fermion"
    collinear: Collinear | None = None


@dataclass(frozen=True)
class DiracFlavor:
    """Active massless Dirac multiplet. index is its QCD trace normalization."""

    charge: object
    color_dimension: int
    index: object
    casimir: object


@dataclass(frozen=True)
class GaugeTheory:
    """Needed only for massless external gauge fields. Excludes decoupled heavy flavors."""

    adjoint_casimir: object
    active_dirac: tuple


@dataclass(frozen=True)
class Laurent:
    """Dense known coefficients starting at low. Only exact polynomials have a zero tail."""

    low: int
    values: tuple
    exact: bool = False

    def __post_init__(self):
        if not isinstance(self.low, int) or not self.values:
            raise ValueError("Provide an integer starting order and known coefficients")

    @property
    def high(self):
        return self.low + len(self.values) - 1

    def require(self, power):
        if power > self.high and not self.exact:
            raise ValueError(f"epsilon^{power} is required, series ends at epsilon^{self.high}")

    def at(self, power):
        self.require(power)
        if self.low <= power <= self.high:
            return self.values[power - self.low]
        return self.values[0] * 0


@dataclass(frozen=True)
class Kernel:
    """A finite sum of coefficient * eps**power * exp(weight * eps)."""

    terms: tuple

    @classmethod
    def polynomial(cls, coefficients, weight=0):
        return cls(tuple((p, weight, v) for p, v in coefficients.items() if not is_zero(v)))

    @property
    def low(self):
        return min((p for p, _, _ in self.terms), default=0)

    def at(self, n):
        return sum(
            v * (w ** (n - p)) / factorial(n - p)
            for p, w, v in self.terms
            if p <= n and (w or n == p)
        )

    def __add__(self, other):
        return Kernel(self.terms + other.terms)

    def __neg__(self):
        return Kernel(tuple((p, w, -v) for p, w, v in self.terms))

    def __sub__(self, other):
        return self + (-other)

    def __mul__(self, other):
        return Kernel(
            tuple((p + q, w + u, v * b) for p, w, v in self.terms for q, u, b in other.terms)
        )

    def shifted(self, log_factor):
        return Kernel(tuple((p, w + log_factor, v) for p, w, v in self.terms))

    def on(self, series, power, *, minimum=None):
        start = self.low if minimum is None else minimum
        total = series.values[0] * 0
        for k in range(start, power - series.low + 1):
            value = self.at(k)
            if not is_zero(value):
                total += value * series.at(power - k)
        return total


@dataclass(frozen=True)
class Operators:
    strong: Kernel
    em: Kernel
    connected: Kernel  # (1,1) coefficient of log Z
    gamma_s: object  # anomalous dimensions at requested mu
    gamma_e: object
    gamma_se: object
    slope_s: object  # d Gamma / d ln mu
    slope_e: object
    mu: object
    measure_log: object  # per loop, wrt S-divided amplitudes
    scheme: str
    direction: int
    dimension: int
    process_data: tuple  # equality guards finite scheme/scale transitions

    @property
    def z_mix(self):
        return self.strong * self.em + self.connected

    @property
    def additive_mix(self):
        """Coefficient acting on Born when the 1L inputs are UV-renormalized."""
        return self.connected - self.strong * self.em

    @property
    def inverse_mix(self):
        return -self.additive_mix

    def singular_amplitude(self, born, qcd, ew, power):
        return (
            self.strong.on(ew, power) + self.em.on(qcd, power) + self.additive_mix.on(born, power)
        )


def is_matrix(x):
    return hasattr(x, "rows") and hasattr(x, "cols")


def is_zero(x):
    return all(v == 0 for v in x) if is_matrix(x) else x == 0


class IR:
    def __init__(self, dps=100, conventions=None, theory=None):
        if not isinstance(dps, int) or dps < 15:
            raise ValueError("Use at least 15 decimal working digits")
        self.mp = mp.clone()
        self.mp.dps = dps
        self.conventions = conventions or Conventions()
        self.theory = theory

    def real(self, x):
        c = self.mp
        if isinstance(x, (float, complex)):
            raise TypeError("Use integer, rational or decimal strings for precision")
        if isinstance(x, Fraction) or (isinstance(x, str) and "/" in x):
            f = Fraction(x)
            return c.mpf(f.numerator) / f.denominator
        y = c.mpf(x)
        if not c.isfinite(y):
            raise ValueError("Finite input required")
        return y

    def number(self, x):
        if is_matrix(x):
            return self.matrix(x.tolist())
        if isinstance(x, (tuple, list)) and len(x) == 2:
            return self.mp.mpc(self.real(x[0]), self.real(x[1]))
        if hasattr(x, "_mpc_"):
            return self.mp.mpc(self.real(x.real), self.real(x.imag))
        return self.real(x)

    def matrix(self, rows):
        return self.mp.matrix([[self.number(v) for v in row] for row in rows])

    def series(self, low, values, *, exact=False):
        return Laurent(low, tuple(self.number(v) for v in values), exact)

    @property
    def log_s_eps(self):
        return self.mp.log(4 * self.mp.pi) - self.mp.euler

    def normalize(self, series, loops, through, *, source_units, source_measure, target_measure):
        """Convert loop units and the per-loop S measure, with exact epsilon convolution."""
        measure = {"divided": 0, "retained": 1}
        if (
            source_units not in ("unit_vertices", "expansion_coefficients")
            or loops < 0
            or not isinstance(loops, int)
        ):
            raise ValueError("Unknown source units or nonintegral loop order")
        w = loops * (measure[target_measure] - measure[source_measure]) * self.log_s_eps
        unit = (16 * self.mp.pi**2) ** loops if source_units == "unit_vertices" else self.mp.one
        k = Kernel.polynomial({0: unit}, w)
        return Laurent(series.low, tuple(k.on(series, p) for p in range(series.low, through + 1)))

    def _leg_data(self, leg):
        c = self.mp
        if not isinstance(leg.is_incoming, bool):
            raise ValueError("is_incoming must be a boolean")
        mass_or_p = leg.momentum_or_mass
        p = None
        if isinstance(mass_or_p, (Momentum, tuple, list)):
            v = mass_or_p.components if isinstance(mass_or_p, Momentum) else mass_or_p
            if len(v) != 4:
                raise ValueError("Four momentum components required")
            p = tuple(self.real(x) for x in v)
            if p[0] <= 0:
                raise ValueError("Supply positive energies before crossing")
            p2 = self.dot(p, p)
            if isinstance(mass_or_p, Momentum):
                mass = self.real(mass_or_p.mass)
                if abs(p2 - mass**2) > 128 * c.eps * max(1, p[0] ** 2, mass**2):
                    raise ValueError(f"Off-shell momentum for {leg.label}")
            else:
                if p2 < 0:
                    raise ValueError(
                        "Spacelike leg; use Momentum(m, components) for a declared on-shell mass"
                    )
                mass = c.sqrt(p2)
        else:
            mass = self.real(mass_or_p)
        charge = self.real(leg.electric_charge)
        casimir = self.real(leg.color_casimir_cf)
        if mass < 0 or casimir < 0:
            raise ValueError("Nonnegative pole mass and quadratic Casimir required")
        sign = -1 if leg.is_incoming else 1
        return mass, p, sign * charge, casimir, sign

    def dot(self, p, q):
        return p[0] * q[0] - self.mp.fsum(p[i] * q[i] for i in (1, 2, 3))

    def _colors(self, casimirs, supplied):
        c = self.mp
        hot = [i for i, x in enumerate(casimirs) if x]
        pairs = list(combinations(hot, 2))
        if len(hot) == 1:
            raise ValueError("A lone colored leg cannot be an invariant amplitude")
        if supplied is None:
            if len(hot) > 3:
                raise ValueError("Provide color-space dipoles for four or more colored legs")
            colors = {
                (i, j): (sum(casimirs) - 2 * (casimirs[i] + casimirs[j])) / 2 for i, j in pairs
            }
        else:
            if set(supplied) != set(pairs):
                raise ValueError("Supply one ordered-index pair (i,j), i<j, for each colored pair")
            colors = {
                k: self.matrix(v) if isinstance(v, (tuple, list)) else self.number(v)
                for k, v in supplied.items()
            }
        matrix_values = [v for v in colors.values() if is_matrix(v)]
        dim = matrix_values[0].rows if matrix_values else 1
        if any(v.rows != dim or v.cols != dim for v in matrix_values):
            raise ValueError("All dipoles must be square in the same basis")
        unit = c.eye(dim) if matrix_values else c.one
        for k, v in colors.items():
            if not is_matrix(v):
                v = v * unit
            colors[k] = v.conjugate() if self.conventions.direction == -1 else v
        for i in hot:
            row = [v for k, v in colors.items() if i in k]
            defect = sum(row, casimirs[i] * unit)
            if self.norm(defect) > 256 * c.eps * max(1, casimirs[i], *(self.norm(v) for v in row)):
                raise ValueError("Color conservation failed in the supplied invariant subspace")
        return colors, unit, dim

    @staticmethod
    def norm(x):
        return max((abs(v) for v in x), default=0) if is_matrix(x) else abs(x)

    def _collinear(self, leg, mass, q, casimir):
        c = self.mp
        if leg.collinear is not None:
            return tuple(
                self.real(x) for x in (leg.collinear.qcd, leg.collinear.qed, leg.collinear.mixed)
            )
        if mass:
            return -2 * casimir, -2 * q * q, c.zero
        if leg.kind in ("gluon", "photon"):
            if self.theory is None:
                raise ValueError(
                    "Provide the active GaugeTheory for massless external gauge bosons"
                )
            ca = self.real(self.theory.adjoint_casimir)
            flavors = self.theory.active_dirac
            if leg.kind == "gluon":
                if q or casimir != ca:
                    raise ValueError(
                        "A gluon is electrically neutral and in the adjoint representation"
                    )
                return (
                    -(11 * ca - 4 * sum(self.real(f.index) for f in flavors)) / 3,
                    c.zero,
                    4 * sum(self.real(f.index) * self.real(f.charge) ** 2 for f in flavors),
                )
            if q or casimir:
                raise ValueError("A photon carries neither electric nor color charge")
            trace = [f.color_dimension * self.real(f.charge) ** 2 for f in flavors]
            return (
                c.zero,
                4 * sum(trace) / 3,
                4 * sum(t * self.real(f.casimir) for t, f in zip(trace, flavors)),
            )
        if not casimir and not q:
            return c.zero, c.zero, c.zero
        if leg.kind != "fermion":
            raise ValueError("Supply Collinear(qcd,qed,mixed) for this massless matter species")
        abelian = -c.mpf(3) / 2 + 2 * c.pi**2 - 24 * c.zeta(3)
        return -3 * casimir, -3 * q * q, 2 * casimir * q * q * abelian

    def build(self, legs, mu, pair_dots=None, *, color_dipoles=None, scheme=None, reference_s=None):
        """pair_dots[(i,j)] = 2 p_i.p_j, future-directed, indices start at zero.

        A color-singlet current may supply momentum to the listed legs. For the
        five e+e- channels only masses, charges and pair invariants are needed.
        """
        c = self.mp
        legs = tuple(legs)
        if not legs or len({v.label for v in legs}) != len(legs):
            raise ValueError("Provide a nonempty list of uniquely labeled legs")
        mu = self.real(mu)
        scheme = self.conventions.scheme if scheme is None else scheme
        if mu <= 0 or scheme not in (FNPY, MINIMAL, PAPER):
            raise ValueError("Invalid renormalization scale or scheme")
        info = [self._leg_data(leg) for leg in legs]
        masses, momenta, charges, casimirs, signs = zip(*info)
        if abs(c.fsum(charges)) > 64 * c.eps * max(1, sum(map(abs, charges))):
            raise ValueError("Physical charges after crossing must sum to zero")
        colors, unit, dim = self._colors(casimirs, color_dipoles)
        col = [
            self._collinear(leg, m, q, cf) for leg, m, q, cf in zip(legs, masses, charges, casimirs)
        ]
        gs = sum(v[0] for v in col) * unit
        ge = sum(v[1] for v in col) * unit
        gse = sum(v[2] for v in col) * unit
        ds = -4 * sum(x for x, m in zip(casimirs, masses) if not m) * unit
        de = -4 * sum(q * q for q, m in zip(charges, masses) if not m) * unit
        direction = self.conventions.direction
        if pair_dots is not None:
            valid_keys = set(combinations(range(len(legs)), 2))
            if not isinstance(pair_dots, Mapping) or not set(pair_dots) <= valid_keys:
                raise ValueError("Invalid 2 p_i.p_j map. Use zero-based pairs i<j.")
        invariants = []
        for i, j in combinations(range(len(legs)), 2):
            color = colors.get((i, j))
            electric = charges[i] * charges[j]
            if color is None and not electric:
                continue
            if pair_dots is not None and (i, j) in pair_dots:
                d = self.real(pair_dots[i, j])
            elif momenta[i] is not None and momenta[j] is not None:
                d = 2 * self.dot(momenta[i], momenta[j])
            else:
                raise ValueError(f"Missing 2 p_i.p_j for {legs[i].label}, {legs[j].label}")
            if d <= 0:
                raise ValueError("A positive non-collinear invariant is required")
            invariants.append((i, j, d))
            same = signs[i] == signs[j]
            mi, mj = masses[i], masses[j]
            phase = c.j * direction * c.pi if same else c.zero
            if mi and mj:
                w = d / (2 * mi * mj)
                if w < 1 or (same and w == 1):
                    raise ValueError(
                        "Heavy pair is below the on-shell domain or exactly at pair threshold"
                    )
                rapidity = 2 * c.asinh(c.sqrt((w - 1) / 2))
                kernel = -c.one if w == 1 else -(rapidity - phase) * w / c.sqrt((w - 1) * (w + 1))
            elif mi or mj:
                kernel = c.log((mi or mj) * mu / d) + phase
            else:
                kernel = c.log(mu**2 / d) + phase
            if color is not None:
                gs += 4 * kernel * color
            ge += 4 * kernel * electric * unit
        measure = c.zero if scheme == FNPY else self.log_s_eps
        shift, weight = c.zero, c.zero
        if scheme == MINIMAL:
            shift = measure / 2  # Gamma(mu*sqrt(4pi*exp(-gamma_E)))
        elif scheme == PAPER:
            s0 = self.real(reference_s) if reference_s is not None else c.zero
            if s0 <= 0:
                raise ValueError("eq9_factorized requires a positive reference_s")
            shift = c.log(s0 / mu**2) / 2
            weight = measure - 2 * shift

        def one_loop(g, slope):
            return Kernel.polynomial({-2: slope / 4, -1: (g + slope * shift) / 2}, weight)

        basis = tuple(
            (pair, tuple(value) if is_matrix(value) else value)
            for pair, value in sorted(colors.items())
        )
        process_data = (masses, charges, casimirs, signs, tuple(col), tuple(invariants), basis)
        return Operators(
            one_loop(gs, ds),
            one_loop(ge, de),
            Kernel.polynomial({-1: gse / 4}, 2 * weight),
            gs,
            ge,
            gse,
            ds,
            de,
            mu,
            measure,
            scheme,
            direction,
            dim,
            process_data,
        )

    def interference(self, op, born, qcd, ew, *, metric=None, through=-1):
        """Return mixed virtual pole counterterms to subtract from 2 Re(B†Mse+Me†Ms).

        through=0 also returns the finite part of this subtraction prescription.
        Pass one helicity vector or one scalar amplitude per call and sum with
        the desired averages. A regular Laurent metric can supply a d-dimensional
        spin/Gram contraction. Born-projected interference data are insufficient.
        """
        if through not in (-1, 0) or born.low < 0 or min(qcd.low, ew.low) < -2:
            raise ValueError(
                "Use regular Born, one-loop amplitudes starting >= -2, through=-1 or 0"
            )
        for amp in (qcd, ew):
            amp.require(2)
        born.require(through + 4)
        dim = op.dimension
        vector = is_matrix(born.values[0])
        for amp in (born, qcd, ew):
            for value in amp.values:
                if is_matrix(value) != vector or (vector and (value.rows, value.cols) != (dim, 1)):
                    raise ValueError("Use consistent color column vectors for every coefficient")
        if not vector and dim != 1:
            raise ValueError("Color vectors are required for a multidimensional operator")

        if metric is None:
            metric = Laurent(0, (self.mp.eye(dim),), True)
        elif not isinstance(metric, Laurent):
            metric = Laurent(0, (metric,), True)
        if metric.low < 0:
            raise ValueError("The spin/color Gram series must be regular")
        metric.require(through + 4)
        grams = {}
        for k in range(metric.low, min(metric.high, through + 4) + 1):
            g = metric.at(k)
            if is_matrix(g):
                g = self.number(g)
            elif isinstance(g, (tuple, list)):
                g = self.matrix(g)
            else:
                g = self.real(g) * self.mp.eye(dim)
            if (g.rows, g.cols) != (dim, dim) or self.norm(g - g.H) > 128 * self.mp.eps * max(
                1, self.norm(g)
            ):
                raise ValueError("Supply a Hermitian Gram matrix in the amplitude basis")
            if not is_zero(g):
                grams[k] = g

        def inner(left, g, right):
            if not vector:
                return self.mp.conj(left) * g[0, 0] * right
            return (left.H * g * right)[0, 0]

        result = {}
        for n in range(-4, through + 1):
            total = self.mp.zero
            for k, g in grams.items():
                p = n - k
                total += sum(
                    inner(born.at(j), g, op.singular_amplitude(born, qcd, ew, p - j))
                    for j in range(born.low, p + 5)
                )
                total += sum(
                    inner(ew.at(j), g, qcd.at(p - j)) for j in range(ew.low, p - qcd.low + 1)
                )
            result[n] = 2 * self.mp.re(total)
        return result

    def hard_transition(self, source, target):
        """Return (log u, R_s, R_e, R_se) with R = Z_target^-1 D_u(Z_source).

        D_u includes the dimensional scale evolution if the two mu's differ.
        The caller supplies the same kinematics, color basis and active theory.
        """
        if source.dimension != target.dimension or source.direction != target.direction:
            raise ValueError("Scale/scheme changes require a common color space and orientation")
        if source.process_data != target.process_data:
            raise ValueError(
                "Scheme/scale conversion requires identical kinematics, charges and dipoles"
            )
        ell = target.measure_log - source.measure_log + 2 * self.mp.log(target.mu / source.mu)
        rs = source.strong.shifted(ell) - target.strong
        re = source.em.shifted(ell) - target.em
        rse = source.connected.shifted(2 * ell) - target.connected + rs * re
        return ell, rs, re, rse

    def convert_hard(self, source, target, born, h_s, h_e, h_se, through=0):
        if through < 0 or any(a.low < 0 for a in (born, h_s, h_e, h_se)):
            raise ValueError("Supply finite hard amplitudes and nonnegative depth")
        ell, rs, re, rse = self.hard_transition(source, target)
        u = Kernel.polynomial({0: self.mp.one}, ell)
        u2 = u * u
        # These R kernels are regular by the pole identities in DERIVATION_NOTES.
        # Evaluate their Taylor coefficients only. Tests inspect unprojected poles.
        s, e, se = [], [], []
        for n in range(through + 1):
            s.append(u.on(h_s, n) + rs.on(born, n, minimum=0))
            e.append(u.on(h_e, n) + re.on(born, n, minimum=0))
            se.append(
                u2.on(h_se, n)
                + (rs * u).on(h_e, n, minimum=0)
                + (re * u).on(h_s, n, minimum=0)
                + rse.on(born, n, minimum=0)
            )
        return tuple(Laurent(0, tuple(x)) for x in (s, e, se))

    def pure_anomalous(self, casimir, adjoint, matter_trace):
        """One- and two-loop coefficients for a single group and Dirac matter.

        For QED take casimir=Q_i^2, adjoint=0 and matter_trace=sum d_f Q_f^2.
        Heavy flavors are decoupled from the IR coupling.
        """
        c = self.mp
        cf, ca, tr = map(self.real, (casimir, adjoint, matter_trace))
        pi2, z3 = c.pi**2, c.zeta(3)
        cusp1 = (c.mpf(268) / 9 - 4 * pi2 / 3) * ca - 80 * tr / 9
        heavy1 = cf * (ca * (-c.mpf(98) / 9 + 2 * pi2 / 3 - 4 * z3) + 40 * tr / 9)
        light1 = cf * (
            cf * (-c.mpf(3) / 2 + 2 * pi2 - 24 * z3)
            + ca * (-c.mpf(961) / 54 - 11 * pi2 / 6 + 26 * z3)
            + tr * (c.mpf(130) / 27 + 2 * pi2 / 3)
        )
        return {
            "cusp": (c.mpf(4), cusp1),
            "heavy": (-2 * cf, heavy1),
            "light_fermion": (-3 * cf, light1),
        }

    def massive_cusp(self, angle, adjoint, matter_trace):
        """FNPY velocity cusp, coefficients of a and a^2 (Casimir stripped).

        angle=acosh(v_i.v_j)-i*pi on the outgoing timelike sheet; use
        Re(angle)>=0. The exact zero-recoil value is the spacelike limit.
        """
        c = self.mp
        b, ca, tr = self.number(angle), self.real(adjoint), self.real(matter_trace)
        if c.re(b) < 0:
            raise ValueError("Use the rapidity branch Re(angle)>=0")
        if b == 0:
            h0, h1 = self.pure_anomalous(1, ca, tr)["heavy"]
            return -2 * h0, -2 * h1
        # Compensate cancellation of the coth^2 term near zero recoil.
        extra = max(0, int(-3 * c.log10(abs(b))) + 8)
        with c.extradps(extra + 12):
            r = c.coth(b)
            cusp1 = self.pure_anomalous(1, ca, tr)["cusp"][1]
            value = cusp1 * b * r
            if ca:
                z = c.exp(-2 * b)
                li2, li3 = c.polylog(2, z), c.polylog(3, z)
                p, z3 = c.pi**2 / 6, c.zeta(3)
                shape = (
                    r * r * (li3 + b * li2 - z3 + p * b + b**3 / 3)
                    + r * (li2 - 2 * b * c.log1p(-z) - p * (1 + b) - b * b - b**3 / 3)
                    + p
                    + z3
                    + b * b
                )
                value += 8 * ca * shape
            first = 4 * b * r
        return +first, +value
