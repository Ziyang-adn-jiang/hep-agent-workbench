"""Basis-independent two-loop Kira IBP reduction & 70-digit Laurent series verifier.

Implements the exact physics bridges documented in
`docs/deep_mining_20261109/WG1_PHYSICS_AND_PIPELINE_ATLAS.md`:

- **Theorem 1 (Raw ABISS vs AMFlow loop measure)**:
  In channel ``D = D0 - 2*eps`` (``D0 in {4, 6, 8}``) at loop order ``L``,
  ``I_ABISS^(L, D0)(n) = (i * pi^((D0 - 2*eps)/2))^L * I_AMF^(L, D0)(n)``.
  For ``L = 2``, ``(i * pi^((D0 - 2*eps)/2))^2 = -pi^(D0 - 2*eps)``.

- **Theorem 2 (Current ``Abiss.m`` vs archived WG1 ``dim6``/``dim8`` ``mu`` bridge)**:
  Current ``Abiss.m`` (2026-08-31) carries ``(1/pi)^L`` in ``dim6`` and ``(1/pi^2)^L``
  in ``dim8``, whereas archived ``2L_Tran_g_*`` / ``EW_QCD_BFM_WORK/NNLO`` outputs used
  ``(1/(pi*mu))^L`` in ``dim6`` and ``(1/(pi*mu)^2)^L`` in ``dim8``.
  Hence for ``L = 2``:
    - ``D0 = 4``: ``mu_bridge_power = 0``  (``1 * arch_D4``)
    - ``D0 = 6``: ``mu_bridge_power = 2``  (``mu^2 * arch_D6``)
    - ``D0 = 8``: ``mu_bridge_power = 4``  (``mu^4 * arch_D8``)

Provides:
1. ``compute_matched_digits`` and ``verify_2loop_laurent_series_python`` for 5-order
   (``eps^-4`` through ``eps^0``) high-precision physical Laurent verification.
2. ``verify_basis_transfer_equivalence_python``: a pure-Python exact Gaussian-rational
   (``Fraction``) evaluator over pole-free sample points ``d in {101/23, 103/23, 107/23}``
   that reconstructs the IBP basis-transfer matrix ``T(d)`` and verifies
   ``c_fresh(d) == c_arch_bridged(d) @ T(d)`` in ``< 10 ms`` without ``WolframKernel``.
3. ``run_wolfram_2loop_verification`` and ``run_wolfram_amflow2_2loop``: confined
   wrappers executing ``verify_2loop_equivalence.wls`` and ``run_amflow2_2loop_check.wls``
   with isolated ``WOLFRAM_USERBASE`` and zero Paclet internet access.
4. ``summarize_benchmark_comparison``: aggregates runtime, RSS, rule-byte, and equation
   reduction ratios alongside ``basis_changed``, ``min_matched_digits``, and ``passed``.
"""
from __future__ import annotations

import ast
from dataclasses import dataclass, field
from decimal import Decimal
from fractions import Fraction
import io
import json
import os
from pathlib import Path
import re
import shlex
import tokenize
from typing import Any, Callable, Mapping, Sequence

import mpmath as mp

from .analytic_benchmarks import parse_mp
from .paths import REPO_ROOT, Workspace, atomic_json, identifier, read_json
from .process_discovery import DEFAULT_LICENSE, DEFAULT_WOLFRAM
from .runner import JobRunner

VALID_D0_CHANNELS: tuple[int, ...] = (4, 6, 8)
LAURENT_2LOOP_ORDERS: tuple[int, ...] = (-4, -3, -2, -1, 0)
DEFAULT_D_SAMPLES: tuple[Fraction, ...] = (
    Fraction(101, 23),
    Fraction(103, 23),
    Fraction(107, 23),
)
FALLBACK_D_SAMPLES: tuple[Fraction, ...] = (
    Fraction(109, 23),
    Fraction(113, 23),
    Fraction(127, 29),
    Fraction(131, 29),
)
DEFAULT_MU_SAMPLE = Fraction(17, 5)
DEFAULT_AMFLOW2_PATH = Path(os.environ.get("HEP_AMFLOW2_PATH", "/opt/hep/amflow2/AMFlow.m"))
DEFAULT_ORIGINAL_DESOLVER = Path(os.environ.get("HEP_DESOLVER_M", "/opt/hep/amflow2/diffeq_solver/DESolver.m"))
DEFAULT_ORIGINAL_CPP_LINK = Path(os.environ.get("HEP_DESOLVER_LINK", "/opt/hep/amflow2/diffeq_solver/link"))
STRICT_DESOLVER_WL = REPO_ROOT / "fixtures/amflow_bubble/strict_desolver.wl"
VERIFY_2LOOP_WLS = REPO_ROOT / "fixtures/kira_2loop_verify/verify_2loop_equivalence.wls"
AMFLOW2_2LOOP_WLS = REPO_ROOT / "fixtures/kira_2loop_verify/run_amflow2_2loop_check.wls"

_USER_INTEGRAL_RE = re.compile(r"(?:Global`|ABISS`)?userIntegral\[[^\]]*\]")


def mu_bridge_power(
    d0: int,
    loop_order: int = 2,
    *,
    archive_uses_legacy_mu: bool = True,
) -> int:
    """Return Theorem 2 renormalization-scale bridge exponent `(D0 - 4)/2 * L`.

    For two-loop (`L = 2`) archived WG1 expressions:
      - `D0 = 4 -> 0`
      - `D0 = 6 -> 2` (`mu^2`)
      - `D0 = 8 -> 4` (`mu^4`)
    """
    if d0 not in VALID_D0_CHANNELS:
        raise ValueError(f"Invalid dimensional channel D0={d0!r}; expected one of {VALID_D0_CHANNELS}")
    if isinstance(loop_order, bool) or not isinstance(loop_order, int) or loop_order < 1:
        raise ValueError(f"loop_order must be a positive integer, got {loop_order!r}")
    if not archive_uses_legacy_mu:
        return 0
    return ((d0 - 4) // 2) * loop_order


def theorem1_abiss_measure_factor(
    d0: int,
    eps: Any,
    loop_order: int = 2,
    *,
    dps: int = 90,
) -> mp.mpc:
    """Evaluate Theorem 1 raw ABISS loop measure factor `(i * pi^((D0 - 2*eps)/2))^L`."""
    if d0 not in VALID_D0_CHANNELS:
        raise ValueError(f"Invalid dimensional channel D0={d0!r}; expected one of {VALID_D0_CHANNELS}")
    with mp.workdps(dps + 15):
        eps_mp = parse_mp(eps)
        exponent = (mp.mpf(d0) - 2 * eps_mp) / 2
        per_loop = mp.mpc(0, 1) * mp.power(mp.pi, exponent)
        return +mp.power(per_loop, loop_order)


def _to_mpc(val: Any, dps: int = 105) -> mp.mpc:
    """Parse Python complex/float/int/Fraction/Decimal/dict/Wolfram-string into `mp.mpc`."""
    with mp.workdps(dps):
        if isinstance(val, Fraction):
            return mp.mpc(mp.mpf(val.numerator) / mp.mpf(val.denominator), 0)
        if isinstance(val, Decimal):
            return mp.mpc(mp.mpf(str(val)), 0)
        if isinstance(val, QFraction):
            re_mp = mp.mpf(val.re.numerator) / mp.mpf(val.re.denominator)
            im_mp = mp.mpf(val.im.numerator) / mp.mpf(val.im.denominator)
            return mp.mpc(re_mp, im_mp)
        parsed = parse_mp(val)
        return mp.mpc(mp.re(parsed), mp.im(parsed))


def compute_matched_digits(
    val_a: complex | float | int | str | Fraction | Decimal | Mapping[str, Any] | mp.mpf | mp.mpc,
    val_b: complex | float | int | str | Fraction | Decimal | Mapping[str, Any] | mp.mpf | mp.mpc,
    zero_floor: float = 1e-65,
    max_digits: float = 70.0,
) -> float:
    """Compute effective matched decimal digits between `val_a` (fresh) and `val_b` (archive).

    Follows the WG1 70-digit Laurent verification rule:
      - `rel_error = |val_a - val_b| / max(|val_b|, min(zero_floor * 1e-10, 1e-75))`
      - If `|val_b| < zero_floor` and `|val_a| < zero_floor`, returns `max_digits` (70.0).
      - Otherwise returns `clamp(-log10(max(rel_error, 10^(-max_digits))), 0.0, max_digits)`.
    """
    if zero_floor <= 0:
        raise ValueError("zero_floor must be strictly positive")
    if max_digits <= 0:
        raise ValueError("max_digits must be strictly positive")
    work_dps = max(105, int(max_digits) + 35)
    with mp.workdps(work_dps):
        a = _to_mpc(val_a, dps=work_dps)
        b = _to_mpc(val_b, dps=work_dps)
        zf = mp.mpf(repr(zero_floor))
        if abs(a) < zf and abs(b) < zf:
            return float(max_digits)
        denom_floor = min(zf * mp.mpf("1e-10"), mp.mpf("1e-75"))
        rel_err = abs(a - b) / max(abs(b), denom_floor)
        min_err = mp.power(10, -mp.mpf(repr(max_digits)))
        digits = -mp.log10(max(rel_err, min_err))
        return float(max(mp.mpf(0), min(mp.mpf(repr(max_digits)), digits)))


@dataclass(frozen=True)
class LaurentOrderComparison:
    epsilon_power: int
    fresh_real: str
    fresh_imag: str
    arch_real: str
    arch_imag: str
    rel_error: str
    matched_digits: float
    passed: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "epsilon_power": self.epsilon_power,
            "fresh_coeff": {"real": self.fresh_real, "imaginary": self.fresh_imag},
            "arch_coeff": {"real": self.arch_real, "imaginary": self.arch_imag},
            "rel_error": self.rel_error,
            "matched_digits": self.matched_digits,
            "passed": self.passed,
        }


@dataclass(frozen=True)
class LaurentSeriesVerificationResult:
    passed: bool
    min_matched_digits: float
    min_required_digits: float
    mu_bridge_powers: dict[int, int]
    orders: list[LaurentOrderComparison]
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "passed": self.passed,
            "min_matched_digits": self.min_matched_digits,
            "min_required_digits": self.min_required_digits,
            "mu_bridge_power_by_d0": {str(k): v for k, v in self.mu_bridge_powers.items()},
            "orders": [row.to_dict() for row in self.orders],
            "error": self.error,
        }


def _format_mp_real(val: mp.mpf, digits: int = 45) -> str:
    if val == 0:
        return "0"
    return mp.nstr(val, digits)


def verify_2loop_laurent_series_python(
    fresh_by_d0: Mapping[int | str, Mapping[int | str, Any]],
    arch_by_d0: Mapping[int | str, Mapping[int | str, Any]],
    *,
    mu: Any = 1,
    loop_order: int = 2,
    archive_uses_legacy_mu: bool = True,
    min_required_digits: float = 35.0,
    zero_floor: float = 1e-65,
    max_digits: float = 70.0,
    orders: Sequence[int] = LAURENT_2LOOP_ORDERS,
) -> LaurentSeriesVerificationResult:
    """Verify 5-order (`eps^-4 .. eps^0`) physical Laurent series assembly in 100-digit `mpmath`.

    Assembles:
      - `W_tot_fresh(eps) = sum_{D0 in {4,6,8}} W_D0_fresh(eps)`
      - `W_tot_arch(eps)  = sum_{D0 in {4,6,8}} mu^(mu_bridge_power(D0, L)) * W_D0_arch(eps)`
    """
    work_dps = max(105, int(max_digits) + 35)
    bridge_map = {
        d0: mu_bridge_power(d0, loop_order, archive_uses_legacy_mu=archive_uses_legacy_mu)
        for d0 in VALID_D0_CHANNELS
    }

    def _lookup_channel(src: Mapping[int | str, Mapping[int | str, Any]], d0: int) -> Mapping[int | str, Any]:
        for key in (d0, str(d0), f"dim{d0}"):
            if key in src:
                return src[key]
        return {}

    def _lookup_power(ch_map: Mapping[int | str, Any], pw: int) -> Any:
        for key in (pw, str(pw)):
            if key in ch_map:
                return ch_map[key]
        return 0

    with mp.workdps(work_dps):
        mu_mp = _to_mpc(mu, dps=work_dps)
        zf = mp.mpf(repr(zero_floor))
        denom_floor = min(zf * mp.mpf("1e-10"), mp.mpf("1e-75"))

        rows: list[LaurentOrderComparison] = []
        min_digits = float(max_digits)
        all_ok = True

        for pw in orders:
            tot_fresh = mp.mpc(0, 0)
            tot_arch = mp.mpc(0, 0)
            for d0 in VALID_D0_CHANNELS:
                f_val = _to_mpc(_lookup_power(_lookup_channel(fresh_by_d0, d0), pw), dps=work_dps)
                a_val = _to_mpc(_lookup_power(_lookup_channel(arch_by_d0, d0), pw), dps=work_dps)
                tot_fresh += f_val
                tot_arch += mp.power(mu_mp, bridge_map[d0]) * a_val

            rel_err = abs(tot_fresh - tot_arch) / max(abs(tot_arch), denom_floor)
            m_digits = compute_matched_digits(
                tot_fresh,
                tot_arch,
                zero_floor=zero_floor,
                max_digits=max_digits,
            )
            min_digits = min(min_digits, m_digits)
            row_ok = m_digits >= min_required_digits
            if not row_ok:
                all_ok = False
            rows.append(
                LaurentOrderComparison(
                    epsilon_power=pw,
                    fresh_real=_format_mp_real(mp.re(tot_fresh), 45),
                    fresh_imag=_format_mp_real(mp.im(tot_fresh), 45),
                    arch_real=_format_mp_real(mp.re(tot_arch), 45),
                    arch_imag=_format_mp_real(mp.im(tot_arch), 45),
                    rel_error="0" if rel_err == 0 else mp.nstr(rel_err, 16),
                    matched_digits=m_digits,
                    passed=row_ok,
                )
            )

    return LaurentSeriesVerificationResult(
        passed=all_ok,
        min_matched_digits=min_digits,
        min_required_digits=min_required_digits,
        mu_bridge_powers=bridge_map,
        orders=rows,
        error=None if all_ok else f"min_matched_digits={min_digits:.3f} < {min_required_digits:.3f}",
    )


# ============================================================================
# Pure-Python Exact Gaussian-Rational (`QFraction`) Evaluator & T(d) Verifier
# ============================================================================


def _factor_positive_int(n: int) -> dict[int, int]:
    """Prime factorization of a positive integer `n >= 1`."""
    if n <= 0:
        raise ValueError(f"Expected positive integer for prime factorization, got {n}")
    factors: dict[int, int] = {}
    cnt = 0
    while (n & 1) == 0:
        cnt += 1
        n >>= 1
    if cnt:
        factors[2] = cnt
    d = 3
    while d * d <= n and d <= 100_000:
        if n % d == 0:
            c = 0
            while n % d == 0:
                c += 1
                n //= d
            factors[d] = c
        d += 2
    if n > 1:
        if d * d > n:
            factors[n] = factors.get(n, 0) + 1
        else:
            while d * d <= n:
                if n % d == 0:
                    c = 0
                    while n % d == 0:
                        c += 1
                        n //= d
                    factors[d] = c
                d += 2
            if n > 1:
                factors[n] = factors.get(n, 0) + 1
    return factors


def _factor_positive_fraction(val: Fraction) -> dict[int, int]:
    if val <= 0:
        raise ValueError(f"Fractional exponent requires positive rational base, got {val}")
    exps = _factor_positive_int(val.numerator)
    for p, c in _factor_positive_int(val.denominator).items():
        exps[p] = exps.get(p, 0) - c
        if exps[p] == 0:
            del exps[p]
    return exps


RadicalKey = frozenset[tuple[int, Fraction]]
_TRIVIAL_RADICAL: RadicalKey = frozenset()


@dataclass(frozen=True)
class QFraction:
    """Exact Gaussian rational `re + i * im` extended over positive rational radicals.

    Supports both `Q(i)` rational functions of `d` and exact ABISS dimensional
    prefactors such as `mu^(-2 + 4*eps)` and `(2*Pi)^(-2*d)` at rational `d`
    with zero floating-point rounding.
    """

    re: Fraction
    im: Fraction = Fraction(0)
    extra_radicals: tuple[tuple[RadicalKey, Fraction, Fraction], ...] = ()

    @classmethod
    def from_terms(cls, terms: Mapping[RadicalKey, tuple[Fraction, Fraction]]) -> "QFraction":
        cleaned = {k: (r, i) for k, (r, i) in terms.items() if r != 0 or i != 0}
        base_re, base_im = cleaned.pop(_TRIVIAL_RADICAL, (Fraction(0), Fraction(0)))
        if not cleaned:
            return cls(base_re, base_im, ())
        sorted_extra = tuple(
            (k, cleaned[k][0], cleaned[k][1])
            for k in sorted(cleaned, key=lambda rk: sorted(rk))
        )
        return cls(base_re, base_im, sorted_extra)

    def _term_map(self) -> dict[RadicalKey, tuple[Fraction, Fraction]]:
        out: dict[RadicalKey, tuple[Fraction, Fraction]] = {}
        if self.re != 0 or self.im != 0:
            out[_TRIVIAL_RADICAL] = (self.re, self.im)
        for rk, r_v, i_v in self.extra_radicals:
            if r_v != 0 or i_v != 0:
                out[rk] = (r_v, i_v)
        return out

    @classmethod
    def from_any(cls, val: Any) -> "QFraction":
        if isinstance(val, QFraction):
            return val
        if isinstance(val, bool):
            raise TypeError("Boolean is not a valid rational value")
        if isinstance(val, int):
            return cls(Fraction(val), Fraction(0))
        if isinstance(val, Fraction):
            return cls(val, Fraction(0))
        if isinstance(val, Decimal):
            return cls(Fraction(str(val)), Fraction(0))
        if isinstance(val, float):
            return cls(Fraction(repr(val)), Fraction(0))
        if isinstance(val, complex):
            return cls(Fraction(repr(val.real)), Fraction(repr(val.imag)))
        raise TypeError(f"Cannot convert {type(val)!r} directly to QFraction")

    def is_zero(self) -> bool:
        return self.re == 0 and self.im == 0 and not self.extra_radicals

    def is_pure_rational(self) -> bool:
        return not self.extra_radicals and self.im == 0

    def abs_l1(self) -> Fraction:
        """Exact rational L1 norm across all linearly independent radical components."""
        total = abs(self.re) + abs(self.im)
        for _, r_v, i_v in self.extra_radicals:
            total += abs(r_v) + abs(i_v)
        return total

    def __add__(self, other: "QFraction") -> "QFraction":
        if not self.extra_radicals and not other.extra_radicals:
            return QFraction(self.re + other.re, self.im + other.im)
        t_a = self._term_map()
        for rk, (r_b, i_b) in other._term_map().items():
            r_a, i_a = t_a.get(rk, (Fraction(0), Fraction(0)))
            t_a[rk] = (r_a + r_b, i_a + i_b)
        return QFraction.from_terms(t_a)

    def __sub__(self, other: "QFraction") -> "QFraction":
        return self + (-other)

    def __neg__(self) -> "QFraction":
        if not self.extra_radicals:
            return QFraction(-self.re, -self.im)
        return QFraction(
            -self.re,
            -self.im,
            tuple((rk, -r_v, -i_v) for rk, r_v, i_v in self.extra_radicals),
        )

    def __pos__(self) -> "QFraction":
        return self

    @staticmethod
    def _mul_radicals(rk1: RadicalKey, rk2: RadicalKey) -> tuple[Fraction, RadicalKey]:
        if not rk1:
            return Fraction(1), rk2
        if not rk2:
            return Fraction(1), rk1
        merged: dict[int, Fraction] = dict(rk1)
        carry = Fraction(1)
        for p, nu2 in rk2:
            tot = merged.get(p, Fraction(0)) + nu2
            if tot >= 1:
                carry *= p
                tot -= 1
            if tot == 0:
                merged.pop(p, None)
            else:
                merged[p] = tot
        return carry, frozenset(merged.items())

    def __mul__(self, other: "QFraction") -> "QFraction":
        if not self.extra_radicals and not other.extra_radicals:
            return QFraction(
                self.re * other.re - self.im * other.im,
                self.re * other.im + self.im * other.re,
            )
        t_a = self._term_map()
        t_b = other._term_map()
        if not t_a or not t_b:
            return QFraction(Fraction(0), Fraction(0))
        acc: dict[RadicalKey, tuple[Fraction, Fraction]] = {}
        for rk1, (r1, i1) in t_a.items():
            for rk2, (r2, i2) in t_b.items():
                carry, rk_prod = QFraction._mul_radicals(rk1, rk2)
                pr = carry * (r1 * r2 - i1 * i2)
                pi = carry * (r1 * i2 + i1 * r2)
                cur_r, cur_i = acc.get(rk_prod, (Fraction(0), Fraction(0)))
                acc[rk_prod] = (cur_r + pr, cur_i + pi)
        return QFraction.from_terms(acc)

    def __truediv__(self, other: "QFraction") -> "QFraction":
        if not other.extra_radicals:
            denom = other.re * other.re + other.im * other.im
            if denom == 0:
                raise ZeroDivisionError("Exact rational pole encountered during evaluation")
            inv_other = QFraction(other.re / denom, -other.im / denom)
            return self * inv_other
        t_b = other._term_map()
        if len(t_b) == 1:
            ((rk, (rb, ib)),) = t_b.items()
            denom = rb * rb + ib * ib
            if denom == 0:
                raise ZeroDivisionError("Exact rational pole encountered during evaluation")
            scale = Fraction(1)
            inv_rad: dict[int, Fraction] = {}
            for p, nu in rk:
                scale /= p
                inv_rad[p] = Fraction(1) - nu
            inv_term = QFraction.from_terms(
                {frozenset(inv_rad.items()): (scale * rb / denom, -scale * ib / denom)}
            )
            return self * inv_term
        raise ValueError("Division by multi-radical sum is unsupported in rational verifier")

    def pow_rational(self, exp: Fraction) -> "QFraction":
        if exp.denominator == 1:
            return self ** int(exp.numerator)
        if not self.is_pure_rational() or self.re <= 0:
            raise ValueError(
                f"Fractional exponent {exp} requires a positive rational base, got {self.format_exact()}"
            )
        prime_exps = _factor_positive_fraction(self.re)
        coeff = Fraction(1)
        rad_items: dict[int, Fraction] = {}
        for p, mult in prime_exps.items():
            tot = Fraction(mult) * exp
            k_floor = tot.numerator // tot.denominator
            nu = tot - k_floor
            if k_floor > 0:
                coeff *= Fraction(p) ** k_floor
            elif k_floor < 0:
                coeff /= Fraction(p) ** (-k_floor)
            if nu != 0:
                rad_items[p] = nu
        return QFraction.from_terms({frozenset(rad_items.items()): (coeff, Fraction(0))})

    def __pow__(self, power: int) -> "QFraction":
        if not isinstance(power, int):
            raise ValueError(f"Non-integer exponent {power!r} in QFraction.__pow__")
        if power == 0:
            return QFraction(Fraction(1), Fraction(0))
        if power < 0:
            return QFraction(Fraction(1), Fraction(0)) / (self ** (-power))
        result = QFraction(Fraction(1), Fraction(0))
        base = self
        exp = power
        while exp > 0:
            if exp & 1:
                result = result * base
            base = base * base
            exp >>= 1
        return result

    def format_exact(self) -> str:
        if not self.extra_radicals:
            if self.im == 0:
                return str(self.re)
            if self.re == 0:
                return f"{self.im}*I"
            sign = "+" if self.im > 0 else "-"
            return f"{self.re} {sign} {abs(self.im)}*I"
        parts: list[str] = []
        for rk, r_v, i_v in [(_TRIVIAL_RADICAL, self.re, self.im), *self.extra_radicals]:
            if r_v == 0 and i_v == 0:
                continue
            c_str = QFraction(r_v, i_v).format_exact()
            if not rk:
                parts.append(c_str)
            else:
                rad_str = "*".join(f"{p}^({nu})" for p, nu in sorted(rk))
                parts.append(f"({c_str})*{rad_str}")
        return " + ".join(parts) if parts else "0"


def _normalize_wolfram_expr_to_python_tokens(
    raw: str,
    master_placeholders: Mapping[str, str] | None = None,
) -> str:
    s = raw.strip()
    if master_placeholders:
        for m_str in sorted(master_placeholders, key=len, reverse=True):
            if m_str in s:
                s = s.replace(m_str, f" {master_placeholders[m_str]} ")
    s = (
        s.replace(r"\[Mu]", "_wg1_mu_")
        .replace(r"\[Epsilon]", "eps")
        .replace("Global`", "")
        .replace("ABISS`", "")
        .replace("*^", "e")
        .replace("^", "**")
    )
    out_tokens: list[str] = []
    prev_end = (1, 0)
    reader = io.StringIO(s).readline
    for tok in tokenize.generate_tokens(reader):
        if tok.type in (tokenize.ENCODING, tokenize.ENDMARKER, tokenize.NL, tokenize.NEWLINE):
            continue
        tok_str = tok.string
        if tok.type == tokenize.NUMBER:
            if tok_str.endswith(("j", "J")):
                num_part = tok_str[:-1] or "1"
                replacement = f"(_NUM_({num_part!r}) * I)"
            else:
                replacement = f"_NUM_({tok_str!r})"
        else:
            replacement = tok_str
        out_tokens.append(replacement)
        prev_end = tok.end
    _ = prev_end
    return " ".join(out_tokens)


def _eval_ast_node(node: ast.AST, env: Mapping[str, QFraction]) -> QFraction:
    if isinstance(node, ast.Expression):
        return _eval_ast_node(node.body, env)
    if isinstance(node, ast.Constant):
        if isinstance(node.value, (int, float)):
            return QFraction.from_any(node.value)
        raise ValueError(f"Unsupported constant {node.value!r}")
    if isinstance(node, ast.Call):
        if (
            isinstance(node.func, ast.Name)
            and node.func.id == "_NUM_"
            and len(node.args) == 1
            and isinstance(node.args[0], ast.Constant)
            and isinstance(node.args[0].value, str)
        ):
            return QFraction(Fraction(node.args[0].value), Fraction(0))
        raise ValueError(f"Function calls are disallowed in rational expressions: {ast.dump(node)}")
    if isinstance(node, ast.Name):
        name = node.id
        if name in env:
            return env[name]
        if name in ("I", "imunit"):
            return QFraction(Fraction(0), Fraction(1))
        raise KeyError(f"Unbound symbol {name!r} in rational expression")
    if isinstance(node, ast.UnaryOp):
        operand = _eval_ast_node(node.operand, env)
        if isinstance(node.op, ast.UAdd):
            return +operand
        if isinstance(node.op, ast.USub):
            return -operand
        raise ValueError(f"Unsupported unary operator {type(node.op).__name__}")
    if isinstance(node, ast.BinOp):
        left = _eval_ast_node(node.left, env)
        if isinstance(node.op, ast.Pow):
            right = _eval_ast_node(node.right, env)
            if not right.is_pure_rational():
                raise ValueError(f"Rational evaluator requires rational exponent, got {right.format_exact()}")
            return left.pow_rational(right.re)
        right = _eval_ast_node(node.right, env)
        if isinstance(node.op, ast.Add):
            return left + right
        if isinstance(node.op, ast.Sub):
            return left - right
        if isinstance(node.op, ast.Mult):
            return left * right
        if isinstance(node.op, ast.Div):
            return left / right
        raise ValueError(f"Unsupported binary operator {type(node.op).__name__}")
    raise ValueError(f"Unsupported AST syntax node {type(node).__name__}")


def eval_rational_expr(
    expr: Any,
    bindings: Mapping[str, QFraction],
    *,
    d_val: Fraction | None = None,
) -> QFraction:
    """Evaluate a rational coefficient expression (`str`, `Fraction`, `int`, `Decimal`, or callable)."""
    if callable(expr):
        if d_val is None:
            raise ValueError("Callable rational expression requires d_val")
        out = expr(d_val)
        return eval_rational_expr(out, bindings, d_val=d_val)
    if isinstance(expr, (QFraction, int, Fraction, Decimal, float, complex)) and not isinstance(expr, bool):
        return QFraction.from_any(expr)
    if isinstance(expr, str):
        norm = _normalize_wolfram_expr_to_python_tokens(expr)
        tree = ast.parse(norm, mode="eval")
        return _eval_ast_node(tree, bindings)
    raise TypeError(f"Unsupported rational coefficient object: {type(expr)!r}")


def _extract_master_tokens_from_rule_str(rule_str: str, known_masters: Sequence[str]) -> list[str]:
    found: list[str] = []
    for m in known_masters:
        if m in rule_str and m not in found:
            found.append(m)
    for m in _USER_INTEGRAL_RE.findall(rule_str):
        if m not in found:
            found.append(m)
    # Also scan bare identifier tokens that start with `I_` or `M_` or `j_`
    cleaned = _USER_INTEGRAL_RE.sub(" ", rule_str)
    for ident in re.findall(r"\b[A-Za-z_][A-Za-z0-9_$]*\b", cleaned):
        if ident in {
            "d", "dim", "eps", "mu", "s", "t", "u", "mb", "mt", "mz", "mw", "mh",
            "I", "imunit", "Pi", "Global", "ABISS",
        }:
            continue
        if ident not in found and (ident.startswith(("I_", "M_", "MI_", "int_", "master_")) or "$" in ident):
            found.append(ident)
    return found


def _eval_rule_linear_comb(
    rule_rhs: Mapping[str, Any] | str,
    known_masters: Sequence[str],
    bindings: Mapping[str, QFraction],
    d_val: Fraction,
) -> dict[str, QFraction]:
    """Evaluate one IBP rule RHS into `{master_name: QFraction}` at sample `d_val`."""
    if isinstance(rule_rhs, Mapping):
        out: dict[str, QFraction] = {}
        for m_key, coeff_expr in rule_rhs.items():
            val = eval_rational_expr(coeff_expr, bindings, d_val=d_val)
            if not val.is_zero():
                out[str(m_key)] = out.get(str(m_key), QFraction(Fraction(0))) + val
        return {k: v for k, v in out.items() if not v.is_zero()}

    if isinstance(rule_rhs, str):
        cands = _extract_master_tokens_from_rule_str(rule_rhs, known_masters)
        placeholders = {m: f"_wg1_master_{idx}_" for idx, m in enumerate(cands)}
        norm = _normalize_wolfram_expr_to_python_tokens(rule_rhs, master_placeholders=placeholders)
        tree = ast.parse(norm, mode="eval")
        zero_env = {**bindings, **{ph: QFraction(Fraction(0)) for ph in placeholders.values()}}
        inhomogeneous = _eval_ast_node(tree, zero_env)
        if not inhomogeneous.is_zero():
            raise ValueError(
                f"IBP bridge rule {rule_rhs!r} has non-zero master-free inhomogeneous term {inhomogeneous.format_exact()}"
            )
        coeffs: dict[str, QFraction] = {}
        check_env = dict(bindings)
        expected_probe = QFraction(Fraction(0))
        for idx, (m_name, ph) in enumerate(placeholders.items()):
            unit_env = {**zero_env, ph: QFraction(Fraction(1))}
            c_val = _eval_ast_node(tree, unit_env)
            probe_weight = QFraction(Fraction(idx + 3))
            check_env[ph] = probe_weight
            expected_probe = expected_probe + c_val * probe_weight
            if not c_val.is_zero():
                coeffs[m_name] = c_val
        actual_probe = _eval_ast_node(tree, check_env)
        if not (actual_probe - expected_probe).is_zero():
            raise ValueError(f"IBP bridge rule {rule_rhs!r} is non-linear in master integrals")
        return coeffs

    raise TypeError(f"Unsupported bridge_rules entry type: {type(rule_rhs)!r}")


def _reduce_masters_to_terminal(
    masters: Sequence[str],
    evaluated_rules: Mapping[str, Mapping[str, QFraction]],
    max_depth: int = 16,
) -> dict[str, dict[str, QFraction]]:
    """Apply `evaluated_rules` transitively to expand each master in terminal masters."""
    expanded: dict[str, dict[str, QFraction]] = {}
    for m in masters:
        current: dict[str, QFraction] = {m: QFraction(Fraction(1))}
        for _ in range(max_depth):
            changed = False
            nxt: dict[str, QFraction] = {}
            for k, weight in current.items():
                if k in evaluated_rules:
                    changed = True
                    for tgt, r_coeff in evaluated_rules[k].items():
                        prod = weight * r_coeff
                        nxt[tgt] = nxt.get(tgt, QFraction(Fraction(0))) + prod
                else:
                    nxt[k] = nxt.get(k, QFraction(Fraction(0))) + weight
            current = {k: v for k, v in nxt.items() if not v.is_zero()}
            if not changed:
                break
        else:
            raise ValueError(f"Cyclic or overly deep bridge_rules starting from {m!r}")
        expanded[m] = current
    return expanded


def _invert_qfraction_matrix(mat: list[list[QFraction]]) -> list[list[QFraction]] | None:
    """Exact Gauss-Jordan matrix inverse over `QFraction`, returning `None` if singular."""
    n = len(mat)
    if n == 0:
        return []
    if any(len(row) != n for row in mat):
        return None
    aug = [
        [mat[i][j] for j in range(n)]
        + [QFraction(Fraction(1 if i == j else 0)) for j in range(n)]
        for i in range(n)
    ]
    for col in range(n):
        pivot = next((r for r in range(col, n) if not aug[r][col].is_zero()), None)
        if pivot is None:
            return None
        if pivot != col:
            aug[col], aug[pivot] = aug[pivot], aug[col]
        piv_val = aug[col][col]
        aug[col] = [val / piv_val for val in aug[col]]
        for r in range(n):
            if r != col and not aug[r][col].is_zero():
                factor = aug[r][col]
                aug[r] = [aug[r][c] - factor * aug[col][c] for c in range(2 * n)]
    return [row[n:] for row in aug]


def _matmul_vec_mat(vec: Sequence[QFraction], mat: Sequence[Sequence[QFraction]], n_cols: int) -> list[QFraction]:
    out = [QFraction(Fraction(0)) for _ in range(n_cols)]
    for i, v_i in enumerate(vec):
        if v_i.is_zero():
            continue
        row = mat[i]
        for k in range(n_cols):
            if not row[k].is_zero():
                out[k] = out[k] + v_i * row[k]
    return out


def _matmul_mat_mat(
    a: Sequence[Sequence[QFraction]],
    b: Sequence[Sequence[QFraction]],
    n_cols: int,
) -> list[list[QFraction]]:
    return [_matmul_vec_mat(row_a, b, n_cols) for row_a in a]


@dataclass(frozen=True)
class BasisSampleEvaluation:
    d_sample: str
    eps_sample: str
    transfer_matrix: list[list[str]]
    fresh_on_common: list[str]
    arch_bridged_on_common: list[str]
    residuals: list[str]
    max_abs_residual: Fraction
    exact_zero: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "d_sample": self.d_sample,
            "eps_sample": self.eps_sample,
            "transfer_matrix": self.transfer_matrix,
            "fresh_on_common": self.fresh_on_common,
            "arch_bridged_on_common": self.arch_bridged_on_common,
            "residuals": self.residuals,
            "max_abs_residual": str(self.max_abs_residual),
            "exact_zero": self.exact_zero,
        }


@dataclass(frozen=True)
class BasisEquivalenceResult:
    passed: bool
    d0: int
    loop_order: int
    mu_bridge_power: int
    mu_sample_value: str
    basis_changed: bool
    master_order_permuted: bool
    naive_positional_matches: bool
    fresh_masters: list[str]
    arch_masters: list[str]
    common_masters: list[str]
    transfer_matrix_at_first_sample: list[list[str]] = field(default_factory=list)
    max_abs_residual: Fraction = Fraction(0)
    sample_evaluations: list[BasisSampleEvaluation] = field(default_factory=list)
    error: str | None = None

    @property
    def residual(self) -> Fraction:
        return self.max_abs_residual

    def to_dict(self) -> dict[str, Any]:
        return {
            "passed": self.passed,
            "d0": self.d0,
            "loop_order": self.loop_order,
            "mu_bridge_power": self.mu_bridge_power,
            "mu_sample_value": self.mu_sample_value,
            "basis_changed": self.basis_changed,
            "master_order_permuted": self.master_order_permuted,
            "naive_positional_matches": self.naive_positional_matches,
            "fresh_masters": list(self.fresh_masters),
            "arch_masters": list(self.arch_masters),
            "common_masters": list(self.common_masters),
            "transfer_matrix_at_first_sample": self.transfer_matrix_at_first_sample,
            "max_abs_residual": str(self.max_abs_residual),
            "sample_evaluations": [s.to_dict() for s in self.sample_evaluations],
            "error": self.error,
        }


def verify_basis_transfer_equivalence_python(
    fresh_masters: Sequence[str],
    fresh_coeffs: Sequence[Any],
    arch_masters: Sequence[str],
    arch_coeffs: Sequence[Any],
    *,
    d0: int = 4,
    loop_order: int = 2,
    archive_uses_legacy_mu: bool = True,
    bridge_rules: Mapping[str, Mapping[str, Any] | str] | None = None,
    transfer_matrix: Sequence[Sequence[Any]] | None = None,
    transfer_matrix_target_masters: Sequence[str] | None = None,
    symbol_values: Mapping[str, Any] | None = None,
    d_samples: Sequence[Fraction | str] = DEFAULT_D_SAMPLES,
) -> BasisEquivalenceResult:
    """Pure-Python exact `Fraction` verifier for `c_fresh(d) == c_arch_bridged(d) @ T(d)`.

    Evaluates rational coefficient vectors and IBP basis-transfer rules across exact
    pole-avoiding rational dimensions `d in {101/23, 103/23, 107/23}` (with automatic
    fallback primes if a kinematic pole coincides with a sample), applying Theorem 2's
    `mu^((D0 - 4)/2 * L)` normalization bridge (`1` in D4, `mu^2` in D6, `mu^4` in D8
    for `L = 2`) and handling arbitrary master-integral permutations and basis changes.
    """
    if len(fresh_masters) != len(fresh_coeffs):
        raise ValueError(
            f"fresh_masters length ({len(fresh_masters)}) != fresh_coeffs length ({len(fresh_coeffs)})"
        )
    if len(arch_masters) != len(arch_coeffs):
        raise ValueError(
            f"arch_masters length ({len(arch_masters)}) != arch_coeffs length ({len(arch_coeffs)})"
        )

    mu_pow = mu_bridge_power(d0, loop_order, archive_uses_legacy_mu=archive_uses_legacy_mu)

    default_kinematics: dict[str, QFraction] = {
        "s": QFraction(Fraction(87362, 625)),
        "t": QFraction(Fraction(-43681, 2500)),
        "mb": QFraction(Fraction(209, 50)),
        "mt": QFraction(Fraction(17269, 100)),
        "mh": QFraction(Fraction(501, 4)),
        "mz": QFraction(Fraction(411412685516, 4512982949), Fraction(-12685777834, 10172765829)),
        "mw": QFraction(Fraction(455053379865, 5662350161), Fraction(-10973472751, 10532049050)),
        "EL": QFraction(Fraction(1)),
        "GS": QFraction(Fraction(1)),
        "Pi": QFraction(Fraction(355, 113)),
        "mu": QFraction(DEFAULT_MU_SAMPLE),
        "_wg1_mu_": QFraction(DEFAULT_MU_SAMPLE),
    }
    if symbol_values:
        for k, v in symbol_values.items():
            qv = eval_rational_expr(v, default_kinematics)
            default_kinematics[k] = qv
            if k in ("mu", r"\[Mu]", "mu_scale"):
                default_kinematics["mu"] = qv
                default_kinematics["_wg1_mu_"] = qv

    mu_val = default_kinematics["_wg1_mu_"]
    mu_bridge_factor = mu_val ** mu_pow

    ordered_fresh = list(dict.fromkeys(str(m) for m in fresh_masters))
    ordered_arch = list(dict.fromkeys(str(m) for m in arch_masters))
    all_known_masters = list(dict.fromkeys([*ordered_arch, *ordered_fresh]))

    requested_d = [Fraction(s) if not isinstance(s, Fraction) else s for s in d_samples]
    if not requested_d:
        raise ValueError("d_samples must be non-empty")
    candidate_pool = [*requested_d, *(pt for pt in FALLBACK_D_SAMPLES if pt not in requested_d)]
    needed_count = len(requested_d)

    sample_evals: list[BasisSampleEvaluation] = []
    naive_matches_all = len(fresh_coeffs) == len(arch_coeffs)
    active_fresh_union: set[str] = set()
    active_arch_union: set[str] = set()
    detected_common_masters: list[str] = []
    max_res = Fraction(0)

    for d_cand in candidate_pool:
        if len(sample_evals) >= needed_count:
            break
        eps_cand = (Fraction(d0) - d_cand) / 2
        bindings = {
            **default_kinematics,
            "d": QFraction(d_cand),
            "dim": QFraction(d_cand),
            "eps": QFraction(eps_cand),
        }
        try:
            fresh_map: dict[str, QFraction] = {m: QFraction(Fraction(0)) for m in ordered_fresh}
            for m, expr in zip(fresh_masters, fresh_coeffs):
                fresh_map[str(m)] = fresh_map[str(m)] + eval_rational_expr(expr, bindings, d_val=d_cand)

            arch_bridged_map: dict[str, QFraction] = {m: QFraction(Fraction(0)) for m in ordered_arch}
            for m, expr in zip(arch_masters, arch_coeffs):
                raw_c = eval_rational_expr(expr, bindings, d_val=d_cand)
                arch_bridged_map[str(m)] = arch_bridged_map[str(m)] + (mu_bridge_factor * raw_c)

            if naive_matches_all:
                for f_expr, a_expr in zip(fresh_coeffs, arch_coeffs):
                    fv = eval_rational_expr(f_expr, bindings, d_val=d_cand)
                    av = mu_bridge_factor * eval_rational_expr(a_expr, bindings, d_val=d_cand)
                    if not (fv - av).is_zero():
                        naive_matches_all = False
                        break

            for m, v in fresh_map.items():
                if not v.is_zero():
                    active_fresh_union.add(m)
            for m, v in arch_bridged_map.items():
                if not v.is_zero():
                    active_arch_union.add(m)

            if transfer_matrix is not None:
                tgt_masters = [
                    str(m)
                    for m in (
                        transfer_matrix_target_masters
                        if transfer_matrix_target_masters is not None
                        else ordered_fresh
                    )
                ]
                if len(transfer_matrix) != len(ordered_arch):
                    raise ValueError(
                        f"transfer_matrix row count ({len(transfer_matrix)}) != arch master count ({len(ordered_arch)})"
                    )
                t_raw = [
                    [eval_rational_expr(cell, bindings, d_val=d_cand) for cell in row]
                    for row in transfer_matrix
                ]
                if any(len(row) != len(tgt_masters) for row in t_raw):
                    raise ValueError("transfer_matrix column count does not match target masters")
                common_masters = list(dict.fromkeys([*ordered_fresh, *tgt_masters]))
                col_pos = {m: idx for idx, m in enumerate(common_masters)}
                t_arch_mat = [
                    [QFraction(Fraction(0)) for _ in range(len(common_masters))]
                    for _ in range(len(ordered_arch))
                ]
                for i in range(len(ordered_arch)):
                    for j, m_tgt in enumerate(tgt_masters):
                        t_arch_mat[i][col_pos[m_tgt]] = t_arch_mat[i][col_pos[m_tgt]] + t_raw[i][j]
                t_fresh_mat = [
                    [QFraction(Fraction(1 if ordered_fresh[r] == common_masters[c] else 0)) for c in range(len(common_masters))]
                    for r in range(len(ordered_fresh))
                ]
                report_t_mat = t_arch_mat

            elif bridge_rules:
                eval_rules = {
                    str(lhs): _eval_rule_linear_comb(rhs, all_known_masters, bindings, d_cand)
                    for lhs, rhs in bridge_rules.items()
                }
                extra_rule_masters = [
                    m
                    for rhs_map in eval_rules.values()
                    for m in rhs_map
                    if m not in all_known_masters
                ]
                all_seeds = list(dict.fromkeys([*ordered_arch, *ordered_fresh, *extra_rule_masters]))
                expanded = _reduce_masters_to_terminal(all_seeds, eval_rules)
                terminal_seen: list[str] = []
                for m in [*ordered_fresh, *ordered_arch]:
                    for term_m in expanded[m]:
                        if term_m not in terminal_seen:
                            terminal_seen.append(term_m)
                common_masters = terminal_seen
                t_arch_mat = [
                    [expanded[m_a].get(m_c, QFraction(Fraction(0))) for m_c in common_masters]
                    for m_a in ordered_arch
                ]
                t_fresh_mat = [
                    [expanded[m_f].get(m_c, QFraction(Fraction(0))) for m_c in common_masters]
                    for m_f in ordered_fresh
                ]
                # When fresh_masters itself forms an invertible basis over common_masters,
                # T_arch_to_fresh = T_arch @ inv(T_fresh) gives the direct |M_arch| x |M_fresh| matrix.
                if len(ordered_fresh) == len(common_masters):
                    inv_fresh = _invert_qfraction_matrix(t_fresh_mat)
                    if inv_fresh is not None:
                        common_masters = list(ordered_fresh)
                        report_t_mat = _matmul_mat_mat(t_arch_mat, inv_fresh, len(common_masters))
                        t_arch_mat = report_t_mat
                        t_fresh_mat = [
                            [QFraction(Fraction(1 if r == c else 0)) for c in range(len(common_masters))]
                            for r in range(len(ordered_fresh))
                        ]
                    else:
                        report_t_mat = t_arch_mat
                else:
                    report_t_mat = t_arch_mat

            else:
                common_masters = list(dict.fromkeys([*ordered_fresh, *ordered_arch]))
                t_arch_mat = [
                    [QFraction(Fraction(1 if ordered_arch[r] == common_masters[c] else 0)) for c in range(len(common_masters))]
                    for r in range(len(ordered_arch))
                ]
                t_fresh_mat = [
                    [QFraction(Fraction(1 if ordered_fresh[r] == common_masters[c] else 0)) for c in range(len(common_masters))]
                    for r in range(len(ordered_fresh))
                ]
                report_t_mat = t_arch_mat

        except ZeroDivisionError:
            continue

        detected_common_masters = common_masters
        c_arch_vec = [arch_bridged_map[m] for m in ordered_arch]
        c_fresh_vec = [fresh_map[m] for m in ordered_fresh]
        arch_on_common = _matmul_vec_mat(c_arch_vec, t_arch_mat, len(common_masters))
        fresh_on_common = _matmul_vec_mat(c_fresh_vec, t_fresh_mat, len(common_masters))
        diff_vec = [f_c - a_c for f_c, a_c in zip(fresh_on_common, arch_on_common)]
        sample_max_res = max((d_v.abs_l1() for d_v in diff_vec), default=Fraction(0))
        max_res = max(max_res, sample_max_res)

        sample_evals.append(
            BasisSampleEvaluation(
                d_sample=str(d_cand),
                eps_sample=str(eps_cand),
                transfer_matrix=[[cell.format_exact() for cell in row] for row in report_t_mat],
                fresh_on_common=[v.format_exact() for v in fresh_on_common],
                arch_bridged_on_common=[v.format_exact() for v in arch_on_common],
                residuals=[v.format_exact() for v in diff_vec],
                max_abs_residual=sample_max_res,
                exact_zero=(sample_max_res == 0),
            )
        )

    if len(sample_evals) < needed_count:
        return BasisEquivalenceResult(
            passed=False,
            d0=d0,
            loop_order=loop_order,
            mu_bridge_power=mu_pow,
            mu_sample_value=mu_val.format_exact(),
            basis_changed=(active_fresh_union != active_arch_union),
            master_order_permuted=(ordered_fresh != ordered_arch),
            naive_positional_matches=False,
            fresh_masters=ordered_fresh,
            arch_masters=ordered_arch,
            common_masters=detected_common_masters,
            max_abs_residual=Fraction(1),
            sample_evaluations=sample_evals,
            error="Insufficient pole-free rational sample points for evaluation",
        )

    basis_changed = active_fresh_union != active_arch_union
    order_permuted = list(fresh_masters) != list(arch_masters)
    all_zero = all(ev.exact_zero for ev in sample_evals) and max_res == 0
    err_msg = None
    if not all_zero:
        if basis_changed and not bridge_rules and transfer_matrix is None:
            err_msg = (
                "Active master sets differ between fresh and archive without bridge_rules/transfer_matrix; "
                f"max_abs_residual={max_res}"
            )
        else:
            err_msg = f"Non-zero coefficient residual detected: max_abs_residual={max_res}"

    return BasisEquivalenceResult(
        passed=all_zero,
        d0=d0,
        loop_order=loop_order,
        mu_bridge_power=mu_pow,
        mu_sample_value=mu_val.format_exact(),
        basis_changed=basis_changed,
        master_order_permuted=order_permuted,
        naive_positional_matches=naive_matches_all,
        fresh_masters=ordered_fresh,
        arch_masters=ordered_arch,
        common_masters=detected_common_masters,
        transfer_matrix_at_first_sample=sample_evals[0].transfer_matrix if sample_evals else [],
        max_abs_residual=max_res,
        sample_evaluations=sample_evals,
        error=err_msg,
    )


# ============================================================================
# Benchmark Summary & Confined Wolfram Execution Orchestrators
# ============================================================================


def _pick_metric_number(metrics: Mapping[str, Any], keys: Sequence[str]) -> float | None:
    for key in keys:
        if key in metrics and metrics[key] is not None and not isinstance(metrics[key], bool):
            val = float(metrics[key])
            if key.endswith("_kb"):
                return val * 1024.0
            if key.endswith("_mb"):
                return val * 1024.0 * 1024.0
            return val
    return None


def _reduction_ratio(base_val: float | None, opt_val: float | None) -> float | None:
    if base_val is None or opt_val is None:
        return None
    if base_val == 0.0:
        return 0.0 if opt_val == 0.0 else None
    return (base_val - opt_val) / base_val


def summarize_benchmark_comparison(
    baseline_metrics: Mapping[str, Any],
    optimized_metrics: Mapping[str, Any],
    verification: Mapping[str, Any],
) -> dict[str, Any]:
    """Summarize baseline vs optimized 2-loop Kira reduction metrics and physics verification.

    Computes:
      - `speedup_factor` (`t_baseline / t_optimized`)
      - `peak_rss_reduction_ratio` (`(rss_base - rss_opt) / rss_base`)
      - `rule_bytes_reduction_ratio` (`(bytes_base - bytes_opt) / bytes_base`)
      - `equation_reduction_ratio` (`(eqs_base - eqs_opt) / eqs_base`)
      - `basis_changed`, `min_matched_digits`, and overall `passed`.
    """
    time_keys = ("wall_seconds", "elapsed_seconds", "runtime_seconds", "duration_seconds", "wall_time_s")
    rss_keys = ("peak_rss_bytes", "max_rss_bytes", "peak_rss_kb", "max_rss_kb", "peak_rss_mb", "peak_rss")
    rule_keys = (
        "rule_bytes",
        "kira_rule_bytes",
        "rules_size_bytes",
        "exported_rule_bytes",
        "output_rule_bytes",
    )
    eq_keys = (
        "total_equations",
        "equation_count",
        "num_equations",
        "equations",
        "generated_equations",
        "ibp_equations",
    )

    t_base = _pick_metric_number(baseline_metrics, time_keys)
    t_opt = _pick_metric_number(optimized_metrics, time_keys)
    speedup = (t_base / t_opt) if (t_base is not None and t_opt is not None and t_opt > 0.0) else None

    rss_base = _pick_metric_number(baseline_metrics, rss_keys)
    rss_opt = _pick_metric_number(optimized_metrics, rss_keys)
    rss_red = _reduction_ratio(rss_base, rss_opt)

    bytes_base = _pick_metric_number(baseline_metrics, rule_keys)
    bytes_opt = _pick_metric_number(optimized_metrics, rule_keys)
    bytes_red = _reduction_ratio(bytes_base, bytes_opt)

    eq_base = _pick_metric_number(baseline_metrics, eq_keys)
    eq_opt = _pick_metric_number(optimized_metrics, eq_keys)
    eq_red = _reduction_ratio(eq_base, eq_opt)

    mode1 = verification.get("mode1_symbolic")
    mode2 = verification.get("mode2_laurent")

    if "basis_changed" in verification and verification["basis_changed"] is not None:
        basis_changed = bool(verification["basis_changed"])
    elif isinstance(mode1, Mapping) and mode1.get("basis_changed") is not None:
        basis_changed = bool(mode1["basis_changed"])
    else:
        basis_changed = False

    raw_min_digits = verification.get("min_matched_digits")
    if raw_min_digits is None and isinstance(mode2, Mapping):
        raw_min_digits = mode2.get("min_matched_digits")
    min_matched_digits = float(raw_min_digits) if raw_min_digits is not None else None
    min_req_digits = float(verification.get("min_required_digits", 35.0))

    ver_passed = verification.get("passed") is True
    digits_ok = True if min_matched_digits is None else (min_matched_digits >= min_req_digits)
    baseline_timed_out = bool(baseline_metrics.get("timed_out", False))
    baseline_ok = (baseline_metrics.get("passed") is not False) or baseline_timed_out
    runs_ok = baseline_ok and (optimized_metrics.get("passed") is not False)
    passed = bool(ver_passed and digits_ok and runs_ok)

    return {
        "passed": passed,
        "baseline_timed_out": baseline_timed_out,
        "speedup_factor": speedup,
        "peak_rss_reduction_ratio": rss_red,
        "rule_bytes_reduction_ratio": bytes_red,
        "equation_reduction_ratio": eq_red,
        "basis_changed": basis_changed,
        "min_matched_digits": min_matched_digits,
        "min_required_digits": min_req_digits,
        "baseline_wall_seconds": t_base,
        "optimized_wall_seconds": t_opt,
        "baseline_peak_rss_bytes": rss_base,
        "optimized_peak_rss_bytes": rss_opt,
        "baseline_rule_bytes": bytes_base,
        "optimized_rule_bytes": bytes_opt,
        "baseline_equations": eq_base,
        "optimized_equations": eq_opt,
    }


def _build_confined_wolfram_env(
    workspace: Workspace,
    work_dir: Path,
    extra_env: Mapping[str, str],
    *,
    license_file: Path = DEFAULT_LICENSE,
    noinit: bool = True,
) -> dict[str, str]:
    tmp_dir = workspace.directory(work_dir / "tmp")
    xdg_root = workspace.directory(work_dir / "xdg")
    for sub in ("cache", "config", "data", "state"):
        workspace.directory(xdg_root / sub)
    ub_name = "wolfram_userbase_noinit" if noinit else "wolfram_userbase"
    userbase = workspace.isolated_wolfram_userbase(work_dir / ub_name, noinit=noinit)

    keep_keys = {"PATH", "HOME", "USER", "LOGNAME", "LANG", "LC_ALL", "LD_LIBRARY_PATH"}
    base_env = {k: v for k, v in os.environ.items() if k in keep_keys}
    env: dict[str, str] = {
        **base_env,
        "OMP_NUM_THREADS": "1",
        "MKL_NUM_THREADS": "1",
        "OPENBLAS_NUM_THREADS": "1",
        "NUMEXPR_NUM_THREADS": "1",
        "VECLIB_MAXIMUM_THREADS": "1",
        "MPS_JOBS": "1",
        "HEP_AGENT_ROOT": str(workspace.root),
        "HEP_WRITE_ROOT": str(workspace.root),
        "TMPDIR": str(tmp_dir),
        "TMP": str(tmp_dir),
        "TEMP": str(tmp_dir),
        "XDG_CACHE_HOME": str(xdg_root / "cache"),
        "XDG_CONFIG_HOME": str(xdg_root / "config"),
        "XDG_DATA_HOME": str(xdg_root / "data"),
        "XDG_STATE_HOME": str(xdg_root / "state"),
        "WOLFRAM_USERBASE": str(userbase),
        **{str(k): str(v) for k, v in extra_env.items()},
    }
    if license_file.is_file():
        env["WOLFRAMINIT"] = "-pwfile " + shlex.quote(str(license_file))
    return env


def _default_single_cpu(cpu_ids: list[int] | None) -> list[int]:
    if cpu_ids is not None:
        if not cpu_ids or len(cpu_ids) > 4:
            raise ValueError("cpu_ids must specify between 1 and 4 logical CPUs")
        return list(cpu_ids)
    if hasattr(os, "sched_getaffinity"):
        avail = sorted(os.sched_getaffinity(0))
        if avail:
            return [avail[0]]
    return [0]


def run_wolfram_2loop_verification(
    workspace_root: str | Path,
    request_payload: Mapping[str, Any],
    *,
    work_dir: str | Path | None = None,
    job_id: str = "verify-2loop-equivalence",
    wolfram_bin: Path = DEFAULT_WOLFRAM,
    script_path: Path | None = None,
    license_file: Path = DEFAULT_LICENSE,
    cpu_ids: list[int] | None = None,
    timeout_seconds: int = 300,
    command_runner: Callable[[list[str], Path, dict[str, str]], int] | None = None,
) -> dict[str, Any]:
    """Execute `verify_2loop_equivalence.wls` inside confined `JobRunner` with `-noinit -noprompt`."""
    identifier(job_id)
    workspace = Workspace(workspace_root)
    target_dir = workspace.directory(work_dir if work_dir is not None else Path("runtime/kira_2loop_verify") / job_id)
    wls_path = script_path or (
        workspace.root / "fixtures/kira_2loop_verify/verify_2loop_equivalence.wls"
        if (workspace.root / "fixtures/kira_2loop_verify/verify_2loop_equivalence.wls").is_file()
        else VERIFY_2LOOP_WLS
    )
    if not wls_path.is_file():
        raise FileNotFoundError(f"Wolfram verifier script missing: {wls_path}")
    if command_runner is None and not wolfram_bin.is_file():
        raise FileNotFoundError(f"WolframKernel binary not available on this host: {wolfram_bin}")

    req_file = target_dir / "verify_2loop_request.json"
    rep_file = target_dir / "verify_2loop_report.json"
    atomic_json(req_file, dict(request_payload))

    env = _build_confined_wolfram_env(
        workspace,
        target_dir,
        {
            "HEP_VERIFY_2L_REQUEST": str(req_file),
            "HEP_VERIFY_2L_REPORT": str(rep_file),
        },
        license_file=license_file,
        noinit=True,
    )
    argv = [str(wolfram_bin), "-noinit", "-noprompt", "-script", str(wls_path)]

    if command_runner is not None:
        exit_code = command_runner(argv, target_dir, env)
        job_state: dict[str, Any] = {"job_id": job_id, "state": "SUCCEEDED" if exit_code == 0 else "FAILED", "exit_code": exit_code}
    else:
        chosen_cpus = _default_single_cpu(cpu_ids)
        runner = JobRunner(workspace.root)
        runner.submit(
            job_id,
            argv=argv,
            cwd=target_dir,
            env=env,
            timeout_seconds=timeout_seconds,
            cpu_ids=chosen_cpus,
        )
        job_state = runner.wait(job_id, timeout_seconds=float(timeout_seconds + 15))

    if rep_file.is_file():
        report = read_json(rep_file)
    else:
        report = {
            "passed": False,
            "error": f"Verifier exited without writing {rep_file.name}: state={job_state.get('state')}",
        }
    report["job"] = job_state
    report["request_path"] = str(req_file)
    report["report_path"] = str(rep_file)
    return report


def run_wolfram_amflow2_2loop(
    workspace_root: str | Path,
    request_payload: Mapping[str, Any],
    *,
    work_dir: str | Path | None = None,
    job_id: str = "amflow2-2loop-check",
    amflow2_path: Path = DEFAULT_AMFLOW2_PATH,
    wolfram_bin: Path = DEFAULT_WOLFRAM,
    script_path: Path | None = None,
    license_file: Path = DEFAULT_LICENSE,
    cpu_ids: list[int] | None = None,
    timeout_seconds: int = 900,
    command_runner: Callable[[list[str], Path, dict[str, str]], int] | None = None,
) -> dict[str, Any]:
    """Execute `run_amflow2_2loop_check.wls` inside confined `JobRunner` with isolated `WOLFRAM_USERBASE`."""
    identifier(job_id)
    workspace = Workspace(workspace_root)
    target_dir = workspace.directory(work_dir if work_dir is not None else Path("runtime/amflow2_2loop") / job_id)
    wls_path = script_path or (
        workspace.root / "fixtures/kira_2loop_verify/run_amflow2_2loop_check.wls"
        if (workspace.root / "fixtures/kira_2loop_verify/run_amflow2_2loop_check.wls").is_file()
        else AMFLOW2_2LOOP_WLS
    )
    if not wls_path.is_file():
        raise FileNotFoundError(f"Wolfram AMFlow2 2-loop script missing: {wls_path}")
    if command_runner is None and not wolfram_bin.is_file():
        raise FileNotFoundError(f"WolframKernel binary not available on this host: {wolfram_bin}")

    chosen_cpus = _default_single_cpu(cpu_ids)
    payload = dict(request_payload)
    payload.setdefault("n_thread", len(chosen_cpus))

    req_file = target_dir / "amflow2_2loop_request.json"
    rep_file = target_dir / "amflow2_2loop_report.json"
    atomic_json(req_file, payload)

    extra_amf_env: dict[str, str] = {
        "HEP_AMFLOW2_PATH": str(amflow2_path),
        "HEP_WOLFRAM_KERNEL": str(wolfram_bin),
        "HEP_AMFLOW2_2L_REQUEST": str(req_file),
        "HEP_AMFLOW2_2L_OUT": str(target_dir),
        "HEP_AMFLOW2_2L_REPORT": str(rep_file),
    }
    strict_src = (
        workspace.root / "fixtures/amflow_bubble/strict_desolver.wl"
        if (workspace.root / "fixtures/amflow_bubble/strict_desolver.wl").is_file()
        else STRICT_DESOLVER_WL
    )
    if (
        strict_src.is_file()
        and DEFAULT_ORIGINAL_DESOLVER.is_file()
        and DEFAULT_ORIGINAL_CPP_LINK.is_file()
    ):
        import shutil

        cpp_ev_dir = workspace.directory(target_dir / "cpp_evidence")
        strict_dst = target_dir / "strict_desolver.wl"
        shutil.copyfile(strict_src, strict_dst)
        extra_amf_env.update(
            {
                "HEP_STRICT_DESOLVER": str(strict_dst),
                "HEP_ORIGINAL_DESOLVER": str(DEFAULT_ORIGINAL_DESOLVER),
                "HEP_ORIGINAL_CPP_LINK": str(DEFAULT_ORIGINAL_CPP_LINK),
                "HEP_CPP_EVIDENCE_DIR": str(cpp_ev_dir),
            }
        )

    import shutil

    staged_wls = target_dir / wls_path.name
    if staged_wls.resolve() != wls_path.resolve():
        shutil.copyfile(wls_path, staged_wls)

    env = _build_confined_wolfram_env(
        workspace,
        target_dir,
        extra_amf_env,
        license_file=license_file,
        noinit=True,
    )
    argv = [str(wolfram_bin), "-noinit", "-noprompt", "-script", str(staged_wls)]

    if command_runner is not None:
        exit_code = command_runner(argv, target_dir, env)
        job_state: dict[str, Any] = {"job_id": job_id, "state": "SUCCEEDED" if exit_code == 0 else "FAILED", "exit_code": exit_code}
    else:
        runner = JobRunner(workspace.root)
        runner.submit(
            job_id,
            argv=argv,
            cwd=target_dir,
            env=env,
            timeout_seconds=timeout_seconds,
            cpu_ids=chosen_cpus,
        )
        job_state = runner.wait(job_id, timeout_seconds=float(timeout_seconds + 15))

    if rep_file.is_file():
        report = read_json(rep_file)
    else:
        report = {
            "passed": False,
            "error": f"AMFlow2 2-loop evaluator exited without writing {rep_file.name}: state={job_state.get('state')}",
        }
    report["job"] = job_state
    report["request_path"] = str(req_file)
    report["report_path"] = str(rep_file)
    report["values_wl_path"] = str(target_dir / "amflow2_2loop_values.wl")
    return report
