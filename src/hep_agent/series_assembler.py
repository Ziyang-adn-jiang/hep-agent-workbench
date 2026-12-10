"""Universal multi-family, multi-dimension (D4/D6/D8) 320-digit Laurent Series assembler.

Generalizes the validated Together-free 320-digit truncated Laurent ``Series`` expansion
architecture to arbitrary processes, arbitrary family counts, and arbitrary dimensional
channels ``D0 in {4, 6, 8, ...}`` with zero front-end coupling.

Built-in mathematical & physical invariants:
1. **Strictly Together-free 320-digit Series assembly**: specializes rational/CMS kinematic
   and coupling parameters to ``>= 320``-digit bigfloats first, compiles each family's Kira
   rule table once per ``D0`` into a truncated ``SeriesData`` ``Dispatch`` table, and expands
   scalar interference contributions without common-denominator polynomial swell.
2. **Theorem 1 (Canonical Bare vs AMFlow Loop Measure Bridge)**:
   ``I_Canon^(L, D0)(nu) = (i * pi^((D0 - 2*eps)/2))^L * I_AMF^(L, D0)(nu)``.
   Automatically converts ``measure == "amflow_raw"`` inputs or verifies exact ``> 300``-digit
   measure consistency.
3. **Theorem 2 (Dimensional Channel Renormalization-Scale Bridge ``mu_R^((D0 - 4)/2 * L)``)**:
   For ``L = 2``, ``((D0 - 4)/2) * L == D0 - 4`` (``0, 2, 4`` for ``D0 = 4, 6, 8``).
   Includes built-in automatic checks for both:
     (a) Exact bare renormalization-scale covariance ``W(eps; mu2) == (mu2/mu1)^(2*L*eps) * W(eps; mu1)``
         (or exact invariance when ``mu_R^(4-d)`` is carried inside the channel prefactor);
     (b) Exact ``mu_R^(((D0 - 4)/2) * L)`` dimensional-remainder bridge verification at
         non-trivial ``mu_R != 1``.
4. **Keyed / NumericIdentity-Guarded Contraction**: contracts master coefficients with master
   integral Laurent series strictly by canonical ``(family_id, indices)`` keys and validates
   ``NumericIdentity`` / ``D0`` / ordered-basis integrity before contraction (catching ``NC-2A``
   and ``NC-2B``).
"""
from __future__ import annotations

import ast
from collections.abc import Mapping, Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from decimal import Decimal
from fractions import Fraction
import hashlib
import json
import math
import multiprocessing
import os
from pathlib import Path
import re
import shlex
import shutil
import tempfile
import threading
from typing import Any

import mpmath as mp

from .amflow2_scheduler import NumericIdentityMismatchError, verify_numeric_identity_voucher
from .kira_minimizer import (
    _FORBIDDEN_RHS_IDENTIFIERS,
    _POISONED_WOLFRAM_RHS_RE,
    _RHS_KIRA_CALL_FINDER,
    _RHS_USER_INTEGRAL_FINDER,
    _WOLFRAM_BUILTIN_HEADS,
    _parse_single_integral_token,
    _split_wolfram_rules,
    _validated_rule_integrals,
)
from .paths import Workspace, atomic_json, identifier, is_strict_int, read_json
from .process_discovery import DEFAULT_LICENSE, DEFAULT_WOLFRAM
from .resource_guard import ResourceGuard, discover_available_cpu_ids
from .runner import JobRunner

REPO_ROOT = Path(__file__).resolve().parents[2]
GENERIC_SERIES_ASSEMBLE_WLS = REPO_ROOT / "fixtures/two_loop_engine/series_assemble_generic.wls"
SCHEMA_SERIES_ASSEMBLY = "hep_agent.ws2_series_assembly.v1"


@dataclass(frozen=True)
class FamilyAssemblyInput:
    """Per-family Kira reduction rules and per-``D0`` master-integral Laurent value files."""

    family_id: str
    kira_topology: str
    kira_rules_path: str
    mi_values_by_d0: dict[int, str]
    expected_numeric_identity_by_d0: dict[int, str] = field(default_factory=dict)
    ordered_masters_by_d0: dict[int, list[list[int]]] = field(default_factory=dict)
    measure: str = "canonical_bare"
    kira_squared_aliases: dict[str, str] | None = None

    def __post_init__(self) -> None:
        if self.measure not in ("canonical_bare", "amflow_raw"):
            raise ValueError(f"Unsupported MI measure {self.measure!r}; expected 'canonical_bare' or 'amflow_raw'")

    def to_dict(self) -> dict[str, Any]:
        return {
            "family_id": self.family_id,
            "kira_topology": self.kira_topology,
            "kira_rules_path": self.kira_rules_path,
            "mi_values_by_d0": {str(k): str(v) for k, v in sorted(self.mi_values_by_d0.items())},
            "expected_numeric_identity_by_d0": {
                str(k): str(v) for k, v in sorted(self.expected_numeric_identity_by_d0.items())
            },
            "ordered_masters_by_d0": {
                str(k): [list(m) for m in v] for k, v in sorted(self.ordered_masters_by_d0.items())
            },
            "measure": self.measure,
            **({"kira_squared_aliases": self.kira_squared_aliases} if self.kira_squared_aliases is not None else {}),
        }


# ---------------------------------------------------------------------------
# Pure-Python High-Precision Theorem 1 & Theorem 2 Oracles + Matched Digits
# ---------------------------------------------------------------------------
_BAD_WL_PREC_RE = re.compile(
    r"``\s*(?:-[0-9.]*|0(?:\.0*)?(?![0-9]))|(?<!`)`\s*(?:-[0-9.]*|0(?:\.0*)?(?![0-9]))"
)
_WL_PREC_TAG_RE = re.compile(r"`+[0-9]+(?:\.[0-9]*)?")
_WL_SCI_RE = re.compile(r"\*\s*\^\s*([+-]?\d+)")
_NUM_EXPR_TOKEN_RE = re.compile(
    r"\s+|(?P<NUM>(?:\d+\.\d*|\.\d+|\d+)(?:[eE][+-]?\d+)?)|(?P<POW>\*\*|\^)|(?P<OP>[+\-*/()])|(?P<IDENT>[A-Za-z_][A-Za-z0-9_]*)|(?P<BAD>.)"
)
_IMAG_TOKENS: frozenset[str] = frozenset({"I", "i", "j", "J"})


def _check_finite_mpc(z: mp.mpc, raw: Any) -> mp.mpc:
    if mp.isnan(mp.re(z)) or mp.isnan(mp.im(z)) or mp.isinf(mp.re(z)) or mp.isinf(mp.im(z)):
        raise ValueError(f"Non-finite numeric value: {raw!r}")
    return z


def _parse_mp_complex_str(raw: str, dps: int) -> mp.mpc:
    s = raw.strip()
    if not s:
        raise ValueError(f"Empty numeric expression: {raw!r}")
    if _BAD_WL_PREC_RE.search(s):
        raise ValueError(f"Zero or negative Wolfram precision/accuracy in {raw!r}")
    s = _WL_PREC_TAG_RE.sub("", s)
    s = _WL_SCI_RE.sub(r"e\1", s)

    tokens: list[tuple[str, str]] = []
    for m in _NUM_EXPR_TOKEN_RE.finditer(s):
        kind = m.lastgroup
        if kind is None:
            continue
        tok = m.group(kind)
        if kind == "BAD":
            raise ValueError(f"Unsupported character {tok!r} in numeric expression {raw!r}")
        if kind == "IDENT" and tok not in _IMAG_TOKENS:
            raise ValueError(f"Unsupported or non-finite identifier {tok!r} in numeric expression {raw!r}")
        tokens.append((kind, tok))

    if not tokens:
        raise ValueError(f"Empty numeric expression: {raw!r}")

    with mp.workdps(dps + 24):
        pos = 0

        def _peek() -> tuple[str, str] | None:
            return tokens[pos] if pos < len(tokens) else None

        def _consume() -> tuple[str, str]:
            nonlocal pos
            t = tokens[pos]
            pos += 1
            return t

        def _parse_expr() -> mp.mpc:
            val = _parse_term()
            while (nxt := _peek()) is not None and nxt[0] == "OP" and nxt[1] in ("+", "-"):
                op = _consume()[1]
                rhs = _parse_term()
                val = (val + rhs) if op == "+" else (val - rhs)
            return val

        def _parse_term() -> mp.mpc:
            val = _parse_unary()
            while (nxt := _peek()) is not None and nxt[0] == "OP" and nxt[1] in ("*", "/"):
                op = _consume()[1]
                rhs = _parse_unary()
                if op == "*":
                    val = val * rhs
                else:
                    if rhs == 0:
                        raise ValueError(f"Division by zero in numeric expression {raw!r}")
                    val = val / rhs
            return val

        def _parse_unary() -> mp.mpc:
            nxt = _peek()
            if nxt is not None and nxt[0] == "OP" and nxt[1] in ("+", "-"):
                op = _consume()[1]
                v = _parse_unary()
                return +v if op == "+" else -v
            return _parse_power()

        def _parse_power() -> mp.mpc:
            base = _parse_primary()
            nxt = _peek()
            if nxt is not None and nxt[0] == "POW":
                _consume()
                exp = _parse_unary()
                if base == 0 and (mp.im(exp) != 0 or mp.re(exp) <= 0):
                    raise ValueError(f"Invalid zero power in numeric expression {raw!r}")
                return mp.power(base, exp)
            return base

        def _parse_primary() -> mp.mpc:
            nxt = _peek()
            if nxt is None:
                raise ValueError(f"Unexpected end of numeric expression {raw!r}")
            kind, tok = nxt
            if kind == "NUM":
                _consume()
                mag = mp.mpf(tok)
                nxt2 = _peek()
                if nxt2 is not None and nxt2[0] == "IDENT":
                    _consume()
                    return mp.mpc(0, mag)
                return mp.mpc(mag, 0)
            if kind == "IDENT":
                _consume()
                return mp.mpc(0, 1)
            if kind == "OP" and tok == "(":
                _consume()
                inner = _parse_expr()
                end = _peek()
                if end is None or end != ("OP", ")"):
                    raise ValueError(f"Unclosed parenthesis in numeric expression {raw!r}")
                _consume()
                return inner
            raise ValueError(f"Unexpected token {tok!r} in numeric expression {raw!r}")

        res = _parse_expr()
        if pos != len(tokens):
            raise ValueError(f"Trailing token {tokens[pos][1]!r} in numeric expression {raw!r}")
        _check_finite_mpc(res, raw)

    with mp.workdps(dps):
        return _check_finite_mpc(+res, raw)


def _to_mp_complex(val: Any, dps: int = 340) -> mp.mpc:
    if isinstance(val, bool):
        raise TypeError(f"Unsupported boolean value: {val!r}")
    if isinstance(val, str):
        return _parse_mp_complex_str(val, dps)
    with mp.workdps(dps + 16):
        if hasattr(val, "_mpf_"):
            z = mp.mpc(mp.mpf(val._mpf_), 0)
            _check_finite_mpc(z, val)
        elif hasattr(val, "_mpc_"):
            re_t, im_t = val._mpc_
            z = mp.mpc(mp.mpf(re_t), mp.mpf(im_t))
            _check_finite_mpc(z, val)
        elif isinstance(val, Fraction):
            if val.denominator == 0:
                raise ValueError(f"Zero denominator in {val!r}")
            z = mp.mpc(mp.mpf(val.numerator) / mp.mpf(val.denominator), 0)
        elif isinstance(val, Decimal):
            if not val.is_finite():
                raise ValueError(f"Non-finite Decimal value: {val!r}")
            z = mp.mpc(mp.mpf(str(val)), 0)
        elif isinstance(val, int):
            z = mp.mpc(mp.mpf(val), 0)
        elif isinstance(val, float):
            if not math.isfinite(val):
                raise ValueError(f"Non-finite float value: {val!r}")
            z = mp.mpc(mp.mpf(repr(val)), 0)
        elif isinstance(val, complex):
            if not (math.isfinite(val.real) and math.isfinite(val.imag)):
                raise ValueError(f"Non-finite complex value: {val!r}")
            z = mp.mpc(mp.mpf(repr(val.real)), mp.mpf(repr(val.imag)))
        elif isinstance(val, Mapping) and any(k in val for k in ("re", "real", "im", "imaginary")):
            r_part = val.get("re", val.get("real", 0))
            i_part = val.get("im", val.get("imaginary", 0))
            z = _to_mp_complex(r_part, dps + 16) + mp.mpc(0, 1) * _to_mp_complex(i_part, dps + 16)
        else:
            raise TypeError(f"Unsupported numeric value type: {type(val)!r}")
    with mp.workdps(dps):
        return _check_finite_mpc(+z, val)


def theorem1_canonical_measure_series(
    d0: int,
    loop_order: int = 2,
    *,
    max_eps_order: int = 10,
    dps: int = 340,
) -> dict[int, mp.mpc]:
    """Expand ``(i * pi^((D0 - 2*eps)/2))^L = i^L * pi^(L*D0/2) * exp(-L * log(pi) * eps)``
    into exact truncated Taylor coefficients ``{eps_power: mp.mpc}`` at ``dps`` digits."""
    if d0 < 2 or d0 % 2 != 0:
        raise ValueError(f"Expected positive even dimension D0, got {d0!r}")
    if loop_order < 1:
        raise ValueError(f"loop_order must be >= 1, got {loop_order!r}")
    with mp.workdps(dps + 20):
        i_pow = mp.power(mp.mpc(0, 1), loop_order)
        pi_base = mp.power(mp.pi, Fraction(loop_order * d0, 2))
        pref0 = i_pow * pi_base
        alpha = -mp.mpf(loop_order) * mp.log(mp.pi)
        coeffs: dict[int, mp.mpc] = {}
        fact = mp.mpf(1)
        alpha_pow = mp.mpf(1)
        for k in range(max_eps_order + 1):
            if k > 0:
                fact *= k
                alpha_pow *= alpha
            coeffs[k] = +(pref0 * (alpha_pow / fact))
        return coeffs


def theorem2_mu_bridge_exponent(
    d0: int,
    loop_order: int = 2,
    *,
    legacy_dimrem_mu_convention: bool = False,
) -> int:
    """Return Theorem 2 channel renormalization-scale exponent ``((D0 - 4) // 2) * L``.

    - In canonical IR (``legacy_dimrem_mu_convention=False``): dimensional remainder uses
      pure ``(1/pi)^(((D0-4)/2)*L)`` so ``W_tot = sum_{D0} W_{D0}`` directly (exponent ``0``).
    - When bridging legacy dimensional-remainder archives (``legacy_dimrem_mu_convention=True``):
      ``D0 = 4 -> 0``, ``D0 = 6 -> L`` (``mu_R^2`` for ``L=2``), ``D0 = 8 -> 2*L`` (``mu_R^4`` for ``L=2``),
      which for two loops (``L = 2``) equals ``D0 - 4``!
    """
    if d0 < 4 or (d0 - 4) % 2 != 0:
        raise ValueError(f"Invalid shifted dimension channel D0={d0!r}; expected 4 + 2*m")
    if loop_order < 1:
        raise ValueError(f"loop_order must be >= 1, got {loop_order!r}")
    if not legacy_dimrem_mu_convention:
        return 0
    return ((d0 - 4) // 2) * loop_order


def verify_theorem1_and_theorem2_identities(
    *,
    loop_order: int = 2,
    active_d0s: Sequence[int] = (4, 6, 8),
    mu_r: str | Fraction | int = Fraction(17, 5),
    dps: int = 320,
) -> dict[str, Any]:
    """Run high-precision mathematical verification of Theorem 1 and Theorem 2."""
    with mp.workdps(dps + 20):
        mu_val = _to_mp_complex(mu_r, dps=dps + 20)
        eps_probe = mp.mpf(1) / mp.mpf(29)
        t1_max_rel_err = mp.mpf(0)
        for d0 in active_d0s:
            ser = theorem1_canonical_measure_series(d0, loop_order=loop_order, max_eps_order=45, dps=dps + 20)
            approx = sum(c * mp.power(eps_probe, k) for k, c in ser.items())
            exact = mp.power(mp.mpc(0, 1) * mp.power(mp.pi, (mp.mpf(d0) - 2 * eps_probe) / 2), loop_order)
            rel = abs(approx - exact) / abs(exact)
            if rel > t1_max_rel_err:
                t1_max_rel_err = rel

        # Verify Theorem 2: ((1/pi)^m * expr) == mu_R^(m * L) * ((1/(pi * mu_R))^m * expr)
        t2_exponents: dict[str, int] = {}
        t2_max_rel_err = mp.mpf(0)
        for d0 in active_d0s:
            m_steps = (d0 - 4) // 2
            exp_pow = theorem2_mu_bridge_exponent(d0, loop_order=loop_order, legacy_dimrem_mu_convention=True)
            t2_exponents[str(d0)] = exp_pow
            canon_pref = mp.power(1 / mp.pi, m_steps * loop_order)
            legacy_pref = mp.power(1 / (mp.pi * mu_val), m_steps * loop_order)
            bridged = mp.power(mu_val, exp_pow) * legacy_pref
            rel2 = abs(canon_pref - bridged) / abs(canon_pref)
            if rel2 > t2_max_rel_err:
                t2_max_rel_err = rel2
            if loop_order == 2 and exp_pow != (d0 - 4):
                raise AssertionError(f"Two-loop Theorem 2 exponent must equal D0 - 4, got {exp_pow} for D0={d0}")

        return {
            "passed": bool(t1_max_rel_err < mp.mpf("1e-60") and t2_max_rel_err < mp.mpf("1e-280")),
            "loop_order": loop_order,
            "mu_r_tested": str(mu_r),
            "theorem1_series_max_rel_error": mp.nstr(t1_max_rel_err, 12),
            "theorem2_bridge_exponents_by_d0": t2_exponents,
            "theorem2_bridge_identity_max_rel_error": mp.nstr(t2_max_rel_err, 12),
        }


def compute_unchopped_matched_digits(
    val_got: Any,
    val_ref: Any,
    *,
    reference_scale: Any = 0,
    max_digits: float = 70.0,
    dps: int = 120,
) -> float:
    """Compute effective matched decimal digits WITHOUT pre-comparison ``Chop`` (AH-7)."""
    with mp.workdps(dps):
        g = _to_mp_complex(val_got, dps=dps)
        r = _to_mp_complex(val_ref, dps=dps)
        scale = abs(_to_mp_complex(reference_scale, dps=dps))
        mag = max(abs(g), abs(r))
        diff = abs(g - r)
        if scale > 0 and mag < scale * mp.mpf("1e-60"):
            if diff == 0:
                return float(max_digits)
            return float(min(mp.mpf(max_digits), max(mp.mpf(0), -mp.log10(diff / scale))))
        if diff == 0:
            return float(max_digits)
        if mag == 0:
            return float(max_digits)
        return float(min(mp.mpf(max_digits), max(mp.mpf(0), -mp.log10(diff / mag))))


def assemble_laurent_channels_python(
    coeffs_by_d0: Mapping[int, Mapping[tuple[str, tuple[int, ...]], Mapping[int, Any]]],
    mi_values_by_d0: Mapping[int, Mapping[tuple[str, tuple[int, ...]], Mapping[int, Any]]],
    *,
    loop_order: int = 2,
    mu_r: Any = 1,
    legacy_dimrem_mu_convention: bool = False,
    mi_measure: str = "canonical_bare",
    output_orders: Sequence[int] = (-4, -3, -2, -1, 0),
    working_dps: int = 320,
) -> dict[str, Any]:
    """Pure-Python 320-digit multi-family, multi-dimension truncated Laurent series assembler.

    Contracts ``C_{fam, idx}^{(D0)}(eps)`` with ``I_{fam, idx}^{(D0)}(eps)`` strictly by
    ``(family_id, indices)`` dictionary keys (never positional dot product!), applying
    Theorem 1 (when ``mi_measure == "amflow_raw"``) and Theorem 2 (``mu_R^(((D0-4)/2)*L)``
    when ``legacy_dimrem_mu_convention == True``).
    """
    if working_dps < 320:
        raise ValueError(f"WS-2B requires >= 320-digit working precision, got {working_dps}")
    if mi_measure not in ("canonical_bare", "amflow_raw"):
        raise ValueError(f"Invalid mi_measure {mi_measure!r}")

    min_ord = min(output_orders)
    max_ord = max(output_orders)

    with mp.workdps(working_dps):
        mu_mp = _to_mp_complex(mu_r, dps=working_dps)
        total_by_ord: dict[int, mp.mpc] = {pw: mp.mpc(0, 0) for pw in output_orders}
        channel_totals: dict[str, dict[str, str]] = {}
        mu_powers_used: dict[str, int] = {}

        for d0 in sorted(coeffs_by_d0):
            c_map = coeffs_by_d0[d0]
            i_map = mi_values_by_d0.get(d0)
            if i_map is None:
                raise KeyError(f"Missing MI values for active dimension channel D0={d0}")

            mu_pow = theorem2_mu_bridge_exponent(
                d0, loop_order=loop_order, legacy_dimrem_mu_convention=legacy_dimrem_mu_convention
            )
            mu_powers_used[str(d0)] = mu_pow
            mu_fac = mp.power(mu_mp, mu_pow)

            t1_ser = (
                theorem1_canonical_measure_series(d0, loop_order=loop_order, max_eps_order=max_ord - min_ord + 6, dps=working_dps)
                if mi_measure == "amflow_raw"
                else None
            )

            ch_by_ord: dict[int, mp.mpc] = {pw: mp.mpc(0, 0) for pw in output_orders}
            for mi_key, c_laurent in c_map.items():
                if mi_key not in i_map:
                    raise KeyError(f"Unbound master integral {mi_key} in D0={d0} MI value table")
                raw_i_laurent = i_map[mi_key]

                # Convert raw AMFlow measure -> canonical bare measure if requested (Theorem 1)
                if t1_ser is not None:
                    i_parsed = {int(k): _to_mp_complex(v, dps=working_dps) for k, v in raw_i_laurent.items()}
                    i_min = min(i_parsed, default=0)
                    i_max = max(i_parsed, default=0)
                    conv_i: dict[int, mp.mpc] = {}
                    for p_out in range(i_min, max_ord + 6):
                        acc_i = mp.mpc(0, 0)
                        for p_a, v_a in i_parsed.items():
                            t_k = p_out - p_a
                            if t_k in t1_ser:
                                acc_i += v_a * t1_ser[t_k]
                        conv_i[p_out] = acc_i
                else:
                    conv_i = {int(k): _to_mp_complex(v, dps=working_dps) for k, v in raw_i_laurent.items()}

                c_parsed = {int(k): _to_mp_complex(v, dps=working_dps) for k, v in c_laurent.items()}
                for pw in output_orders:
                    acc = mp.mpc(0, 0)
                    for p_c, v_c in c_parsed.items():
                        p_i = pw - p_c
                        if p_i in conv_i:
                            acc += v_c * conv_i[p_i]
                    ch_by_ord[pw] += mu_fac * acc

            channel_totals[str(d0)] = {
                str(pw): f"{mp.nstr(mp.re(ch_by_ord[pw]), 75)} + ({mp.nstr(mp.im(ch_by_ord[pw]), 75)})*I"
                for pw in output_orders
            }
            for pw in output_orders:
                total_by_ord[pw] += ch_by_ord[pw]

        th_check = verify_theorem1_and_theorem2_identities(
            loop_order=loop_order,
            active_d0s=tuple(sorted(coeffs_by_d0)),
            mu_r=mu_r if _to_mp_complex(mu_r, dps=40) != 1 else Fraction(17, 5),
            dps=working_dps,
        )

        return {
            "schema_version": SCHEMA_SERIES_ASSEMBLY,
            "working_dps": working_dps,
            "together_used": False,
            "loop_order": loop_order,
            "mu_r": str(mu_r),
            "mi_measure_input": mi_measure,
            "legacy_dimrem_mu_convention": legacy_dimrem_mu_convention,
            "mu_bridge_powers_by_d0": mu_powers_used,
            "theorem1_and_2_check": th_check,
            "channel_laurent_series": channel_totals,
            "total_laurent_series": {
                str(pw): {
                    "re": mp.nstr(mp.re(total_by_ord[pw]), 75),
                    "im": mp.nstr(mp.im(total_by_ord[pw]), 75),
                }
                for pw in output_orders
            },
            "passed": bool(th_check["passed"]),
        }


def audit_no_together_in_assembler(wls_path: Path = GENERIC_SERIES_ASSEMBLE_WLS, *, source: bytes | None = None) -> dict[str, Any]:
    """Detect Together outside the isolated exact CMS coefficient operation."""
    txt = (source if source is not None else wls_path.read_bytes()).decode("utf-8")
    out: list[str] = []
    depth = 0
    in_str = False
    i = 0
    n = len(txt)
    while i < n:
        if in_str:
            if txt[i] == "\\":
                i += 2
                continue
            if txt[i] == '"':
                in_str = False
                out.append(" ")
            i += 1
            continue
        if depth > 0:
            if i + 1 < n and txt[i : i + 2] == "(*":
                depth += 1
                i += 2
                continue
            if i + 1 < n and txt[i : i + 2] == "*)":
                depth -= 1
                if depth == 0:
                    out.append(" ")
                i += 2
                continue
            i += 1
            continue
        # Outside strings and comments (depth == 0)
        if txt[i] == '"':
            in_str = True
            out.append(" ")
            i += 1
            continue
        if i + 1 < n and txt[i : i + 2] == "(*":
            depth = 1
            i += 2
            continue
        out.append(txt[i])
        i += 1
    code_only = "".join(out)
    # The sole exception is exact CMS coefficient cancellation before specialization.
    code_only = re.sub(r"\bcancelCmsCoefficient\s*\[coefficient_\]\s*:=\s*Cancel\[Together\[coefficient\]\];",
                       "", code_only, count=1)
    hits = re.findall(r"\bTogether\b", code_only)
    return {"passed": len(hits) == 0, "together_code_hits": len(hits), "script": str(wls_path)}


# ---------------------------------------------------------------------------
# Confined Wolfram Multi-Family Multi-D0 320-Digit Series Assembler Runner
# ---------------------------------------------------------------------------
def _default_cpu_ids(count: int | None = None) -> list[int]:
    avail = discover_available_cpu_ids()
    if count is None:
        return avail
    return avail[: max(1, min(count, len(avail)))]


def _resolve_mi_voucher_path(val_file: Path, d0_k: int) -> Path:
    for cand in (
        val_file.parent / f"completion_d{d0_k}.json",
        val_file.with_suffix(".completion.json"),
        val_file.parent / "completion.json",
    ):
        if cand.is_file():
            return cand
    return val_file.parent / "completion.json"


_KIRA_MOD_P = 2305843009213693921  # Prime p == 1 (mod 4)
_KIRA_MOD_IOTA = 583529827753931384  # (iota^2 + 1) % p == 0
_KIRA_RHS_VALIDATOR_SCHEMA = "hep_agent.speedup_e.kira_rhs_valid.v1"
_KIRA_D0_CACHE_SCHEMA = "hep_agent.speedup_e.kira_d0_cache.v1"
_MI_D0_CACHE_SCHEMA = "hep_agent.speedup_e.mi_d0_cache.v1"
_VALIDATED_KIRA_RULE_SHAS: set[str] = set()
_VALIDATED_KIRA_LOCK = threading.Lock()

_IMPLICIT_NUM_MUL_RE = re.compile(r"(?<![\w$])(\d+)(?=[A-Za-z])")
_CTX_STRIP_RE = re.compile(r"(?:[A-Za-z][A-Za-z0-9_]*`)+([A-Za-z][A-Za-z0-9_$]*)")
_RATIONAL_EXPR_RE = re.compile(r"\bRational\s*\[\s*([+-]?\d+)\s*,\s*([+-]?\d+)\s*\]")
_COMPLEX_EXPR_RE = re.compile(r"\bComplex\s*\[\s*([^,\[\]]+)\s*,\s*([^,\[\]]+)\s*\]")
_KIRA_RHS_TOK_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_$]*|\d+|\*\*|[^\s]")
_LEX_SCAN_RE = re.compile(rb'\\.|"|\(\*|\*\)|[()\[\]{},+-]')
_NON_SUM_PREV_BYTES = frozenset(b"*^`+-/=:<>&|,;~")


def _fast_validate_large_kira_rhs_no_imunit(rhs: str, prop_counts: Mapping[str, int]) -> None:
    """Validate homogeneous linear Kira RHS over Q(i)(scalars) via exact ring homomorphism
    with fallback to SymPy ``_validated_rule_integrals`` on any non-trivial scalar/zero-mod-p branch."""
    if _POISONED_WOLFRAM_RHS_RE.search(rhs) or "_INT_" in rhs:
        raise ValueError("Invalid symbol in Kira RHS")
    integrals: set[str] = set()
    names: dict[tuple[str, tuple[int, ...]], str] = {}

    def replace_integral(match: re.Match[str]) -> str:
        if match.group(1) in _WOLFRAM_BUILTIN_HEADS:
            return match.group()
        integral = _parse_single_integral_token(match.group())
        if prop_counts.get(integral.topology) != integral.propagator_count:
            raise ValueError(f"Undeclared family or invalid arity in {match.group()}")
        name = names.setdefault((integral.topology, integral.indices), f"_INT_{len(names)}")
        integrals.add(name)
        return f" {name} "

    rhs_norm = _IMPLICIT_NUM_MUL_RE.sub(r"\1 ", rhs)
    expr = _RHS_USER_INTEGRAL_FINDER.sub(replace_integral, rhs_norm)
    expr = _RHS_KIRA_CALL_FINDER.sub(replace_integral, expr)
    expr = _CTX_STRIP_RE.sub(r"\1", expr)
    expr = _RATIONAL_EXPR_RE.sub(r"((\1)/(\2))", expr)
    expr = _COMPLEX_EXPR_RE.sub(r"((\1)+(\2)*I)", expr)

    tokens = _KIRA_RHS_TOK_RE.findall(expr)
    src: list[str] = []
    scalar_names: dict[str, str] = {}
    prev_atom = False
    for tok in tokens:
        atom = tok[0].isalnum() or tok[0] == "_"
        if not atom and tok not in {"+", "-", "*", "/", "^", "**", "(", ")"}:
            raise ValueError(f"Invalid Kira RHS token {tok!r}")
        if prev_atom and (atom or tok == "("):
            src.append("*")
        if atom and not tok.isdigit() and tok not in integrals:
            if tok in _FORBIDDEN_RHS_IDENTIFIERS:
                raise ValueError(f"Invalid RHS symbol {tok}")
            tok = scalar_names.setdefault(tok, f"_SCALAR_{len(scalar_names)}")
        src.append("**" if tok == "^" else tok)
        prev_atom = atom or tok == ")"
    try:
        tree = ast.parse(" ".join(src), mode="eval")
    except SyntaxError as exc:
        raise ValueError("Malformed Kira RHS") from exc

    sym_mod: dict[str, int] = {}
    for orig_name, alias in scalar_names.items():
        if orig_name in {"I", "i"}:
            sym_mod[alias] = _KIRA_MOD_IOTA
        else:
            hv = int.from_bytes(hashlib.sha256(f"kira_fp1:{orig_name}".encode("utf-8")).digest()[:8], "big")
            sym_mod[alias] = (hv % (_KIRA_MOD_P - 3)) + 2

    def _exact_scalar_is_zero(sub_node: ast.AST) -> bool:
        import sympy as sp

        sp_syms = {alias: sp.I if orig in {"I", "i"} else sp.Symbol(orig) for orig, alias in scalar_names.items()}
        s_stack: list[tuple[ast.AST, bool]] = [(sub_node, False)]
        s_vals: list[sp.Expr] = []
        while s_stack:
            nd, vis = s_stack.pop()
            if not vis:
                if isinstance(nd, ast.Constant) and is_strict_int(nd.value):
                    s_vals.append(sp.Integer(nd.value))
                elif isinstance(nd, ast.Name):
                    s_vals.append(sp.S.Zero if nd.id in integrals else sp_syms[nd.id])
                elif isinstance(nd, ast.UnaryOp) and isinstance(nd.op, (ast.UAdd, ast.USub)):
                    s_stack.append((nd, True))
                    s_stack.append((nd.operand, False))
                elif isinstance(nd, ast.BinOp):
                    s_stack.append((nd, True))
                    s_stack.append((nd.right, False))
                    s_stack.append((nd.left, False))
                else:
                    raise ValueError("Unsupported Kira RHS syntax")
                continue
            if isinstance(nd, ast.UnaryOp):
                v0 = s_vals.pop()
                s_vals.append(-v0 if isinstance(nd.op, ast.USub) else v0)
                continue
            assert isinstance(nd, ast.BinOp)
            rv_s, lv_s = s_vals.pop(), s_vals.pop()
            if isinstance(nd.op, ast.Add):
                s_vals.append(lv_s + rv_s)
            elif isinstance(nd.op, ast.Sub):
                s_vals.append(lv_s - rv_s)
            elif isinstance(nd.op, ast.Mult):
                s_vals.append(sp.S.Zero if (lv_s == 0 or rv_s == 0) else lv_s * rv_s)
            elif isinstance(nd.op, ast.Div):
                d_can = sp.cancel(rv_s, extension=sp.I)
                if d_can == 0:
                    raise ValueError("Identically zero divisor in Kira RHS")
                s_vals.append(sp.S.Zero if lv_s == 0 else lv_s / d_can)
            elif isinstance(nd.op, ast.Pow):
                e_can = sp.cancel(rv_s, extension=sp.I)
                if not e_can.is_Integer:
                    raise ValueError("Nonlinear integral or invalid operation in Kira RHS")
                e_i = int(e_can)
                if e_i == 0:
                    s_vals.append(sp.S.One)
                elif e_i < 0 and sp.cancel(lv_s, extension=sp.I) == 0:
                    raise ValueError("Negative power of zero in Kira RHS")
                else:
                    s_vals.append(lv_s ** e_i)
            else:
                raise ValueError("Unsupported Kira RHS syntax")
        return sp.cancel(s_vals[-1], extension=sp.I) == 0

    # Iterative post-order evaluation: state = (kind, val_mod_p, exact_small_int)
    # kind 0: syntactic zero; kind 1: pure scalar; kind 2: homogeneous linear integral; kind 3: affine (int + scalar)
    stack: list[tuple[ast.AST, bool]] = [(tree.body, False)]
    vals: list[tuple[int, int, int | None]] = []
    while stack:
        node, visited = stack.pop()
        if not visited:
            if isinstance(node, ast.Constant):
                if is_strict_int(node.value):
                    iv = int(node.value)
                    vals.append((0, 0, 0) if iv == 0 else (1, iv % _KIRA_MOD_P, iv if abs(iv) <= 10**9 else None))
                    continue
                raise ValueError("Unsupported Kira RHS syntax")
            if isinstance(node, ast.Name):
                if node.id in integrals:
                    vals.append((2, 0, None))
                else:
                    vals.append((1, sym_mod[node.id], None))
                continue
            if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
                stack.append((node, True))
                stack.append((node.operand, False))
                continue
            if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Pow)):
                stack.append((node, True))
                stack.append((node.right, False))
                stack.append((node.left, False))
                continue
            raise ValueError("Unsupported Kira RHS syntax")

        if isinstance(node, ast.UnaryOp):
            k, v, ei = vals.pop()
            if isinstance(node.op, ast.USub):
                vals.append((k, (-v) % _KIRA_MOD_P if k in (1, 3) else 0, (-ei) if ei is not None else None))
            else:
                vals.append((k, v, ei))
            continue

        assert isinstance(node, ast.BinOp)
        r_kind, r_val, r_int = vals.pop()
        l_kind, l_val, l_int = vals.pop()
        op = node.op
        if isinstance(op, (ast.Add, ast.Sub)):
            r_signed = (-r_val) % _KIRA_MOD_P if isinstance(op, ast.Sub) else r_val
            if l_kind == 0:
                if r_kind in (1, 3):
                    vals.append((r_kind, r_signed, (-r_int) if (isinstance(op, ast.Sub) and r_int is not None) else r_int))
                else:
                    vals.append((r_kind, 0, r_int))
            elif r_kind == 0:
                vals.append((l_kind, l_val, l_int))
            elif l_kind == 2 and r_kind == 2:
                vals.append((2, 0, None))
            elif l_kind == 1 and r_kind == 1:
                nv = (l_val + r_signed) % _KIRA_MOD_P
                ni: int | None = None
                if l_int is not None and r_int is not None and abs(l_int) <= 10**9 and abs(r_int) <= 10**9:
                    ni = (l_int + r_int) if isinstance(op, ast.Add) else (l_int - r_int)
                vals.append((1, nv, ni))
            else:
                c0_l = l_val if l_kind in (1, 3) else 0
                c0_r = r_signed if r_kind in (1, 3) else 0
                vals.append((3, (c0_l + c0_r) % _KIRA_MOD_P, None))
        elif isinstance(op, ast.Mult):
            if l_kind in (2, 3) and r_kind in (2, 3):
                raise ValueError("Nonlinear integral or invalid operation in Kira RHS")
            if l_kind == 0 or r_kind == 0:
                vals.append((0, 0, 0))
            elif l_kind == 2 or r_kind == 2:
                vals.append((2, 0, None))
            elif l_kind == 3 or r_kind == 3:
                vals.append((3, (l_val * r_val) % _KIRA_MOD_P, None))
            else:
                ni = (
                    (l_int * r_int)
                    if (l_int is not None and r_int is not None and abs(l_int) <= 10**4 and abs(r_int) <= 10**4)
                    else None
                )
                vals.append((1, (l_val * r_val) % _KIRA_MOD_P, ni))
        elif isinstance(op, ast.Div):
            if r_kind in (2, 3):
                raise ValueError("Nonlinear integral or invalid operation in Kira RHS")
            if r_kind == 0:
                raise ValueError("Identically zero divisor in Kira RHS")
            if r_val == 0:
                if _exact_scalar_is_zero(node.right):
                    raise ValueError("Identically zero divisor in Kira RHS")
                # Unlucky mod-p root on non-zero divisor: evaluate subtree fallback cleanly
                _validated_rule_integrals(rhs, prop_counts)
                return
            inv_r = pow(r_val, _KIRA_MOD_P - 2, _KIRA_MOD_P)
            if l_kind == 0:
                vals.append((0, 0, 0))
            elif l_kind == 2:
                vals.append((2, 0, None))
            elif l_kind == 3:
                vals.append((3, (l_val * inv_r) % _KIRA_MOD_P, None))
            else:
                vals.append((1, (l_val * inv_r) % _KIRA_MOD_P, None))
        elif isinstance(op, ast.Pow):
            if r_kind in (2, 3) or r_int is None:
                _validated_rule_integrals(rhs, prop_counts)
                return
            exp = r_int
            if exp == 0:
                vals.append((1, 1, 1))
            elif exp == 1:
                vals.append((l_kind, l_val, l_int))
            elif l_kind in (2, 3):
                raise ValueError("Nonlinear integral or invalid operation in Kira RHS")
            elif l_kind == 0:
                if exp < 0:
                    raise ValueError("Negative power of zero in Kira RHS")
                vals.append((0, 0, 0))
            else:
                if exp < 0:
                    if l_val == 0:
                        if _exact_scalar_is_zero(node.left):
                            raise ValueError("Negative power of zero in Kira RHS")
                        _validated_rule_integrals(rhs, prop_counts)
                        return
                    inv_l = pow(l_val, _KIRA_MOD_P - 2, _KIRA_MOD_P)
                    vals.append((1, pow(inv_l, -exp, _KIRA_MOD_P), None))
                else:
                    vals.append((1, pow(l_val, exp, _KIRA_MOD_P), None))

    rk, rv, _ = vals[-1]
    if rk in (1, 3):
        if rv != 0 or not _exact_scalar_is_zero(tree.body):
            raise ValueError("Nonzero scalar term in Kira RHS")


def _validate_kira_rule_text_chunk(chunk_text: str, rules_path: str) -> None:
    pairs = _split_wolfram_rules(chunk_text)
    for lhs, rhs in pairs:
        integral = _parse_single_integral_token(lhs)
        prop_counts = {integral.topology: integral.propagator_count}
        try:
            if "imunit" in rhs:
                _validated_rule_integrals(rhs, prop_counts)
            else:
                _fast_validate_large_kira_rhs_no_imunit(rhs, prop_counts)
        except ValueError as exc:
            raise ValueError(f"Invalid Kira RHS for {lhs} in {rules_path}: {exc}") from exc


def _check_kira_rule_cached(rules_sha256: str, existing_stamp_dir: Path | None) -> bool:
    with _VALIDATED_KIRA_LOCK:
        if rules_sha256 in _VALIDATED_KIRA_RULE_SHAS:
            return True
    if existing_stamp_dir is not None:
        stamp = existing_stamp_dir / f"{rules_sha256}.json"
        if stamp.is_file():
            try:
                doc = read_json(stamp)
                if (
                    isinstance(doc, Mapping)
                    and doc.get("schema") == _KIRA_RHS_VALIDATOR_SCHEMA
                    and doc.get("kira_rules_sha256") == rules_sha256
                ):
                    with _VALIDATED_KIRA_LOCK:
                        _VALIDATED_KIRA_RULE_SHAS.add(rules_sha256)
                    return True
            except Exception:
                pass
    return False


def _validate_single_kira_rule_file(
    raw_bytes: bytes,
    rules_sha256: str,
    rules_path: str | Path,
    existing_stamp_dir: Path | None,
) -> bool:
    """Validate all rules in ``raw_bytes``. Returns ``True`` if satisfied from verified SHA256 cache."""
    if _check_kira_rule_cached(rules_sha256, existing_stamp_dir):
        return True
    _validate_kira_rule_text_chunk(raw_bytes.decode("utf-8"), str(rules_path))
    with _VALIDATED_KIRA_LOCK:
        _VALIDATED_KIRA_RULE_SHAS.add(rules_sha256)
    return False


def _is_valid_sum_split(data: bytes, pos: int, body_start: int, body_end: int) -> bool:
    prev_idx = pos - 1
    while prev_idx >= body_start and data[prev_idx] <= 32:
        prev_idx -= 1
    if prev_idx < body_start:
        return False
    prev_ch = data[prev_idx]
    if prev_ch in _NON_SUM_PREV_BYTES:
        return False
    if prev_ch in (101, 69) and prev_idx == pos - 1:  # 'e' or 'E' directly before +/-
        tok_s = prev_idx - 1
        while tok_s >= body_start and (
            48 <= data[tok_s] <= 57
            or 65 <= data[tok_s] <= 90
            or 97 <= data[tok_s] <= 122
            or data[tok_s] in (95, 36, 46)
        ):
            tok_s -= 1
        tok_first = data[tok_s + 1]
        if 48 <= tok_first <= 57 or tok_first == 46:  # numeric literal scientific exponent
            return False
    nxt_ch = data[pos + 1] if pos + 1 < body_end else 0
    if nxt_ch in (62, 61, 43, 45):  # ->, +=, -=, ++, --
        return False
    return True


def _compute_top_level_sum_byte_ranges(data: bytes, *, min_chunk_bytes: int) -> list[list[int]]:
    """Return 1-based inclusive ``[start_byte, end_byte]`` chunks splitting a Wolfram sum at top-level ``+/-``."""
    n = len(data)
    body_start = 0
    while body_start < n and data[body_start] <= 32:
        body_start += 1
    body_end = n
    while body_end > body_start and data[body_end - 1] <= 32:
        body_end -= 1
    if body_end > body_start and data[body_end - 1] == 59:  # trailing ';'
        body_end -= 1
        while body_end > body_start and data[body_end - 1] <= 32:
            body_end -= 1
    if body_end - body_start < max(min_chunk_bytes * 2, 16):
        return []

    c_depth = 0
    in_str = False
    b_depth = 0
    returned_zero_early = False
    seen_outer_open = False
    cuts_d0: list[int] = []
    cuts_d1: list[int] = []
    last_cut_d0 = body_start
    last_cut_d1 = body_start + 1

    for m in _LEX_SCAN_RE.finditer(data, body_start, body_end):
        tok = m.group(0)
        pos = m.start()
        if in_str:
            if tok == b'"':
                in_str = False
            continue
        if c_depth > 0:
            if tok == b"(*":
                c_depth += 1
            elif tok == b"*)":
                c_depth -= 1
            continue
        if tok.startswith(b"\\"):
            continue
        if tok == b'"':
            in_str = True
            continue
        if tok == b"(*":
            c_depth = 1
            continue
        if tok in (b"(", b"[", b"{"):
            if b_depth == 0 and pos == body_start and tok == b"(":
                seen_outer_open = True
            b_depth += 1
            continue
        if tok in (b")", b"]", b"}"):
            b_depth -= 1
            if b_depth < 0:
                return []
            if b_depth == 0 and pos < body_end - 1:
                returned_zero_early = True
            continue
        if tok in (b"+", b"-"):
            if b_depth == 0 and (pos - last_cut_d0) >= min_chunk_bytes:
                if _is_valid_sum_split(data, pos, body_start, body_end):
                    cuts_d0.append(pos)
                    last_cut_d0 = pos
            elif seen_outer_open and not returned_zero_early and b_depth == 1 and (pos - last_cut_d1) >= min_chunk_bytes:
                if _is_valid_sum_split(data, pos, body_start + 1, body_end - 1):
                    cuts_d1.append(pos)
                    last_cut_d1 = pos

    if in_str or c_depth != 0 or b_depth != 0:
        return []

    if cuts_d0:
        pts = [body_start, *cuts_d0, body_end]
    elif seen_outer_open and not returned_zero_early and data[body_end - 1] == 41 and cuts_d1:
        pts = [body_start + 1, *cuts_d1, body_end - 1]
    else:
        return []

    ranges = [[pts[i] + 1, pts[i + 1]] for i in range(len(pts) - 1) if pts[i + 1] > pts[i]]
    return ranges if len(ranges) >= 2 else []


def _compute_top_level_list_byte_ranges(data: bytes, *, min_chunk_bytes: int) -> list[list[int]]:
    """Return 1-based inclusive ``[start_byte, end_byte]`` slices of top-level comma items inside ``{ ... }``."""
    n = len(data)
    body_start = 0
    while body_start < n and data[body_start] <= 32:
        body_start += 1
    body_end = n
    while body_end > body_start and data[body_end - 1] <= 32:
        body_end -= 1
    if body_end > body_start and data[body_end - 1] == 59:
        body_end -= 1
        while body_end > body_start and data[body_end - 1] <= 32:
            body_end -= 1
    if body_end - body_start < max(min_chunk_bytes * 2, 16):
        return []
    if data[body_start] != 123 or data[body_end - 1] != 125:  # '{' ... '}'
        return []

    c_depth = 0
    in_str = False
    b_depth = 0
    ranges: list[list[int]] = []
    seg_start = body_start + 1
    last_cut = seg_start

    for m in _LEX_SCAN_RE.finditer(data, body_start, body_end):
        tok = m.group(0)
        pos = m.start()
        if in_str:
            if tok == b'"':
                in_str = False
            continue
        if c_depth > 0:
            if tok == b"(*":
                c_depth += 1
            elif tok == b"*)":
                c_depth -= 1
            continue
        if tok.startswith(b"\\"):
            continue
        if tok == b'"':
            in_str = True
            continue
        if tok == b"(*":
            c_depth = 1
            continue
        if tok in (b"(", b"[", b"{"):
            b_depth += 1
            continue
        if tok in (b")", b"]", b"}"):
            b_depth -= 1
            if b_depth < 0 or (b_depth == 0 and pos < body_end - 1):
                return []
            continue
        if tok == b"," and b_depth == 1 and (pos - last_cut) >= min_chunk_bytes:
            if pos > seg_start and data[seg_start:pos].strip():
                ranges.append([seg_start + 1, pos])
                seg_start = pos + 1
                last_cut = seg_start

    if in_str or c_depth != 0 or b_depth != 0:
        return []
    tail_end = body_end - 1
    if tail_end > seg_start and data[seg_start:tail_end].strip():
        ranges.append([seg_start + 1, tail_end])
    return ranges if len(ranges) >= 2 else []


def run_wolfram_series_assembly(
    workspace_root: str | Path,
    *,
    families: Sequence[FamilyAssemblyInput],
    contributions_by_d0: Mapping[int, Sequence[str | Path]],
    kinematics_and_couplings: Mapping[str, str | int],
    couplings_file_path: str | Path | None = None,
    loop_order: int = 2,
    active_d0s: Sequence[int] = (4, 6, 8),
    working_precision: int = 320,
    series_eps_order: int = 8,
    output_max_pow: int = 0,
    mu_r: str | int = "1",
    apply_theorem2_legacy_mu_bridge: bool = False,
    strict_unknown_families: bool = False,
    min_precision_goal: int = 60,
    min_max_laurent_pow: int | None = None,
    reference_comparison: Mapping[str, Any] | None = None,
    cpu_ids: Sequence[int] | None = None,
    parallel_kernels: int | None = None,
    precompiled_kira_cache_dir: str | Path | None = None,
    timeout_seconds: int = 1800,
    job_id: str = "ws2b-series-assemble-v1",
    require_numeric_identity: bool = False,
    wolfram_bin: Path = DEFAULT_WOLFRAM,
    license_file: Path = DEFAULT_LICENSE,
    wls_script: Path = GENERIC_SERIES_ASSEMBLE_WLS,
) -> dict[str, Any]:
    """Execute 320-digit multi-family, multi-``D0`` assembly via ``JobRunner``."""
    if working_precision < 320:
        raise ValueError(f"Series assembler requires working_precision >= 320, got {working_precision}")
    if parallel_kernels is not None and (not is_strict_int(parallel_kernels) or parallel_kernels < 1):
        raise ValueError(f"parallel_kernels must be a positive integer, got {parallel_kernels!r}")
    inputs: dict[Path, tuple[bytes, str]] = {}

    def snapshot(path: str | Path) -> tuple[bytes, str]:
        src = Path(path).absolute()
        if src not in inputs:
            data = src.read_bytes()
            inputs[src] = data, hashlib.sha256(data).hexdigest()
        return inputs[src]

    no_tog = audit_no_together_in_assembler(wls_script, source=snapshot(wls_script)[0])
    if not no_tog["passed"]:
        raise RuntimeError(f"Together token detected in {wls_script}: {no_tog}")

    eff_min_pow = -2 * int(loop_order) if min_max_laurent_pow is None else int(min_max_laurent_pow)

    # Mandatory pre-flight NumericIdentity voucher verification on every family supplying expected_numeric_identity_by_d0!
    from .amflow2_scheduler import (_inspect_values_wl_metadata, _verified_legacy_values_id,
                                    _load_mi_pool_index_readonly, _extract_pareto_candidates, _resolve_ws_path)

    authorized_by_family: list[dict[str, list[str]]] = [{} for _ in families]
    for idx, fam in enumerate(families):
        if require_numeric_identity and fam.mi_values_by_d0:
            missing_nids = sorted(
                int(dk)
                for dk in fam.mi_values_by_d0
                if int(dk) not in fam.expected_numeric_identity_by_d0
                or not str(fam.expected_numeric_identity_by_d0[int(dk)]).strip()
            )
            if missing_nids:
                raise NumericIdentityMismatchError(
                    f"Family {fam.family_id} missing mandatory expected_numeric_identity_by_d0 for D0={missing_nids}"
                )
        # Unvouchered legacy inputs can also supply a dimension-indexed rule pack.
        for dim, filename in fam.mi_values_by_d0.items():
            if dim in fam.expected_numeric_identity_by_d0:
                continue
            path = Path(filename)
            data = snapshot(path)[0]
            if b'"shifted_by_d0"' in data:
                try:
                    meta = _inspect_values_wl_metadata(path, raw=data)
                    shifted = meta["shifted_by_d0_meta"]
                    if shifted is not None:
                        sub = shifted.get(str(dim))
                        if not sub or not sub["rule_keys"] or sub["min_inexact_precision"] < min_precision_goal - 1e-6:
                            raise ValueError("Missing dimension or insufficient shifted MI precision")
                        if (meta["embedded_family_id"] not in ("", fam.family_id)
                                or sub["embedded_family_id"] not in ("", fam.family_id)
                                or any(fid != fam.family_id for sm in shifted.values() for fid, _ in sm["rule_keys"])):
                            raise ValueError("Conflicting shifted MI family_id")
                except ValueError as exc:
                    raise NumericIdentityMismatchError(f"Invalid shifted MI pack {path}: {exc}") from exc
        for d0_raw, exp_nid in sorted(fam.expected_numeric_identity_by_d0.items()):
            d0_k = int(d0_raw)
            if not str(exp_nid).strip():
                raise NumericIdentityMismatchError(
                    f"Empty expected_numeric_identity_by_d0[{d0_k}] for family {fam.family_id}"
                )
            if d0_k not in fam.mi_values_by_d0:
                raise NumericIdentityMismatchError(
                    f"Missing mi_values_by_d0[{d0_k}] for family {fam.family_id} with expected NumericIdentity"
                )
            val_file = Path(fam.mi_values_by_d0[d0_k])
            if not val_file.is_file():
                raise NumericIdentityMismatchError(
                    f"Missing MI values file {val_file} for family {fam.family_id} D0={d0_k}"
                )
            comp_cand = _resolve_mi_voucher_path(val_file, d0_k)
            if not comp_cand.is_file():
                raise NumericIdentityMismatchError(
                    f"Missing mandatory completion.json voucher at {comp_cand} for family {fam.family_id} D0={d0_k}"
                )
            try:
                voucher = read_json(comp_cand)
            except Exception as exc:
                raise NumericIdentityMismatchError(
                    f"Corrupted completion.json voucher at {comp_cand} for family {fam.family_id} D0={d0_k}: {exc}"
                ) from exc
            if not isinstance(voucher, Mapping):
                raise NumericIdentityMismatchError(
                    f"Invalid completion.json payload at {comp_cand} for family {fam.family_id} D0={d0_k}"
                )
            if (
                voucher.get("d0") != d0_k
                and isinstance(voucher.get("vouchers_by_d0"), Mapping)
                and str(d0_k) in voucher["vouchers_by_d0"]
            ):
                voucher = voucher["vouchers_by_d0"][str(d0_k)]
            if "passed" in voucher and voucher.get("passed") is not True:
                raise NumericIdentityMismatchError(
                    f"Voucher at {comp_cand} for family {fam.family_id} D0={d0_k} has passed={voucher.get('passed')!r}"
                )
            try:
                wl_meta = _inspect_values_wl_metadata(val_file, raw=snapshot(val_file)[0])
            except Exception as exc:
                raise NumericIdentityMismatchError(
                    f"Invalid MI values file {val_file} for family {fam.family_id} D0={d0_k}: {exc}"
                ) from exc
            exp_masters = fam.ordered_masters_by_d0.get(
                d0_k,
                fam.ordered_masters_by_d0.get(4, voucher.get("ordered_masters") or []),
            )
            exp_sha = voucher.get("values_wl_sha256")
            if not isinstance(exp_sha, str) or not exp_sha.strip():
                raise NumericIdentityMismatchError(
                    f"Voucher {comp_cand} missing required values_wl_sha256 for family {fam.family_id} D0={d0_k}"
                )
            got_sha = str(wl_meta["sha256"])
            if got_sha != exp_sha.strip().lower():
                raise NumericIdentityMismatchError(
                    f"MI values SHA256 mismatch for {val_file}: voucher={exp_sha}, actual={got_sha}"
                )
            migrated_same_id = False
            if wl_meta["embedded_d0"] is None and voucher.get("numeric_identity") == exp_nid:
                root = Path(workspace_root).resolve()
                entry = _load_mi_pool_index_readonly(root)["by_numeric_identity"].get(exp_nid)
                migrated_same_id = any(
                    r.get("legacy_voucher_numeric_identity") == exp_nid and r.get("values_wl_sha256") == got_sha
                    and _resolve_ws_path(root, r.get("completion_voucher_path")) == comp_cand.resolve()
                    for r in _extract_pareto_candidates(entry))
            legacy_nids = _verified_legacy_values_id(
                comp_cand, voucher, str(exp_nid).strip(), fam.family_id, migrated_same_id=migrated_same_id
            )
            verify_numeric_identity_voucher(
                voucher,
                expected_numeric_identity=str(exp_nid).strip(),
                expected_d0=d0_k,
                expected_ordered_masters=exp_masters,
                min_precision_goal=int(min_precision_goal),
                min_max_laurent_pow=eff_min_pow,
                expected_values_wl_path=val_file,
                workspace_root=workspace_root,
                require_values_sha256=True,
                expected_family_id=fam.family_id,
                _values_metadata=wl_meta,
                accepted_legacy_numeric_identities=legacy_nids,
            )
            authorized_by_family[idx][str(d0_k)] = sorted({
                str(exp_nid).strip(), *(str(nid).strip() for nid in legacy_nids if str(nid).strip()),
            })

    raw_cache_hint = (
        Path(precompiled_kira_cache_dir)
        if precompiled_kira_cache_dir is not None
        else Path(os.environ.get("HEP_SERIES_ASSEMBLE_CACHE_DIR", "runtime/series_assemble_cache"))
    )
    cand_ws_root = Path(workspace_root).resolve()
    cand_cache_dir = (raw_cache_hint if raw_cache_hint.is_absolute() else cand_ws_root / raw_cache_hint).resolve()
    existing_stamp_dir = (
        cand_cache_dir / "validated_kira_rules"
        if cand_cache_dir.is_relative_to(cand_ws_root) and (cand_cache_dir / "validated_kira_rules").is_dir()
        else None
    )

    newly_validated_kira_shas: list[str] = []
    pending_kira_files: list[tuple[bytes, str, str]] = []
    seen_kira_shas: set[str] = set()
    for fam in families:
        if fam.kira_rules_path:
            k_data, k_sha = snapshot(fam.kira_rules_path)
            if k_sha not in seen_kira_shas:
                seen_kira_shas.add(k_sha)
                if not _check_kira_rule_cached(k_sha, existing_stamp_dir):
                    pending_kira_files.append((k_data, k_sha, str(fam.kira_rules_path)))

    pending_kira_bytes = sum(len(x[0]) for x in pending_kira_files)
    avail_val_cpus = len(cpu_ids) if cpu_ids else len(_default_cpu_ids())
    if pending_kira_bytes >= 1_048_576 and avail_val_cpus >= 2:
        val_chunks: list[tuple[str, str]] = []
        for k_data, _k_sha, k_path in pending_kira_files:
            if len(k_data) >= 2_097_152:
                lr = _compute_top_level_list_byte_ranges(k_data, min_chunk_bytes=1_048_576)
                if lr:
                    for s_b, e_b in lr:
                        val_chunks.append(("{" + k_data[s_b - 1 : e_b].decode("utf-8") + "}", k_path))
                    continue
            val_chunks.append((k_data.decode("utf-8"), k_path))
        val_chunks.sort(key=lambda item: len(item[0]), reverse=True)
        n_val_workers = min(24, avail_val_cpus, max(1, len(val_chunks)))
        if n_val_workers >= 2:
            mp_ctx = multiprocessing.get_context("fork" if "fork" in multiprocessing.get_all_start_methods() and threading.active_count() == 1 else "spawn")
            with ProcessPoolExecutor(max_workers=n_val_workers, mp_context=mp_ctx) as pool:
                futs = [pool.submit(_validate_kira_rule_text_chunk, c_txt, c_path) for c_txt, c_path in val_chunks]
                for fut in futs:
                    fut.result()
        else:
            for c_txt, c_path in val_chunks:
                _validate_kira_rule_text_chunk(c_txt, c_path)
        with _VALIDATED_KIRA_LOCK:
            for _k_data, k_sha, _k_path in pending_kira_files:
                _VALIDATED_KIRA_RULE_SHAS.add(k_sha)
                newly_validated_kira_shas.append(k_sha)
    else:
        for k_data, k_sha, k_path in pending_kira_files:
            was_cached = _validate_single_kira_rule_file(k_data, k_sha, k_path, existing_stamp_dir)
            if not was_cached:
                newly_validated_kira_shas.append(k_sha)

    ws = Workspace(workspace_root)
    cache_dir = ws.directory(raw_cache_hint)
    if newly_validated_kira_shas:
        stamp_dir = ws.directory(cache_dir / "validated_kira_rules")
        for k_sha in newly_validated_kira_shas:
            stamp_file = stamp_dir / f"{k_sha}.json"
            if not stamp_file.is_file():
                atomic_json(stamp_file, {"schema": _KIRA_RHS_VALIDATOR_SCHEMA, "kira_rules_sha256": k_sha})

    rg = ResourceGuard(ws.root, min_mem_available_gib=130.0, hard_mem_redline_gib=100.0, min_disk_free_gib=120.0)
    wait_sec = float(os.environ.get("HEP_RESOURCE_WAIT_SECONDS", "1800"))
    snap_pre = rg.wait_until_safe(max_wait_seconds=wait_sec, raise_on_timeout=False)
    if not snap_pre.can_dispatch:
        raise RuntimeError(f"ResourceGuard blocked series assembly {job_id}: {snap_pre.reason}")

    def input_sha(path: str | Path | None) -> str:
        return snapshot(path)[1] if path else ""

    ref_cmp_digests: dict[str, Any] = {}
    if isinstance(reference_comparison, Mapping):
        for rk in ("archived_masters_by_d0", "archived_coeffs_by_d0", "bc_files_by_d0"):
            sub_m = reference_comparison.get(rk)
            if isinstance(sub_m, Mapping):
                ref_cmp_digests[rk] = {
                    str(dk): input_sha(vp) for dk, vp in sorted(sub_m.items(), key=lambda kv: str(kv[0]))
                }

    wls_sha = input_sha(wls_script)
    coup_sha = input_sha(couplings_file_path)
    asm_digest_basis = {
        "loop_order": int(loop_order),
        "active_d0s": [int(d) for d in active_d0s],
        "working_precision": int(working_precision),
        "series_eps_order": int(series_eps_order),
        "output_max_pow": int(output_max_pow),
        "mu_r": str(mu_r),
        "apply_theorem2_legacy_mu_bridge": bool(apply_theorem2_legacy_mu_bridge),
        "min_precision_goal": int(min_precision_goal),
        "strict_unknown_families": bool(strict_unknown_families),
        "couplings_file_path": str(couplings_file_path) if couplings_file_path else "",
        "couplings_file_sha256": coup_sha,
        "wls_sha256": wls_sha,
        "kinematics_and_couplings": {str(k): str(v) for k, v in sorted(kinematics_and_couplings.items())},
        "families": [
            {
                **f.to_dict(),
                **({"authorized_numeric_identities_by_d0": authorized}
                   if any(len(ids) > 1 for ids in authorized.values()) else {}),
                "kira_rules_sha256": input_sha(f.kira_rules_path),
                "mi_values_sha256_by_d0": {
                    str(dk): input_sha(vp) for dk, vp in sorted(f.mi_values_by_d0.items())
                },
            }
            for f, authorized in zip(families, authorized_by_family, strict=True)
        ],
        "contributions_by_d0": {
            str(d0): [{"path": str(p), "sha256": input_sha(p)} for p in paths]
            for d0, paths in sorted(contributions_by_d0.items())
        },
        "reference_comparison": dict(reference_comparison) if reference_comparison else None,
        "reference_comparison_digests": ref_cmp_digests,
    }
    asm_req_sha = hashlib.sha256(
        json.dumps(asm_digest_basis, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    eff_job_id = identifier(f"{job_id}-{asm_req_sha[:10]}")
    work_dir = ws.directory(f"runs/{eff_job_id.replace('-', '_')}")
    cas_root = ws.directory(cache_dir / "staged_cas")
    userbase = ws.wolfram_userbase(noinit=True)
    staged_paths: dict[Path, str] = {}
    expected_hashes: dict[str, str] = {}
    for src, (data, digest) in inputs.items():
        dest = work_dir / "staged_inputs" / digest / src.name
        dest.parent.mkdir(parents=True, exist_ok=True)
        if not dest.exists():
            cas_blob = cas_root / digest / src.name
            cas_blob.parent.mkdir(parents=True, exist_ok=True)
            if not cas_blob.exists() or cas_blob.stat().st_size != len(data):
                with tempfile.NamedTemporaryFile(dir=cas_blob.parent, delete=False) as tmp:
                    temporary = Path(tmp.name)
                    try:
                        tmp.write(data)
                        tmp.flush()
                        os.fchmod(tmp.fileno(), 0o444)
                        try:
                            os.replace(temporary, cas_blob)
                        except OSError:
                            pass
                    finally:
                        temporary.unlink(missing_ok=True)
            try:
                os.link(cas_blob, dest)
            except FileExistsError:
                pass
            except OSError:
                with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as tmp2:
                    temp2 = Path(tmp2.name)
                    try:
                        shutil.copyfileobj(cas_blob.open("rb"), tmp2)
                        tmp2.flush()
                        os.fchmod(tmp2.fileno(), 0o444)
                        try:
                            os.link(temp2, dest)
                        except FileExistsError:
                            pass
                    finally:
                        temp2.unlink(missing_ok=True)
        if hashlib.sha256(dest.read_bytes()).hexdigest() != digest:
            raise ValueError(f"Staged input SHA256 mismatch: {dest}")
        staged_paths[src] = str(dest)
        expected_hashes[str(dest)] = digest

    def staged(path: str | Path | None) -> str:
        return staged_paths[Path(path).absolute()] if path else ""

    staged_wls = staged(wls_script)
    staged_reference = dict(reference_comparison or {})
    for key in ref_cmp_digests:
        staged_reference[key] = {str(dim): staged(path) for dim, path in staged_reference[key].items()}

    leased = list(cpu_ids) if cpu_ids else _default_cpu_ids()
    if parallel_kernels is not None:
        eff_parallel_kernels = min(int(parallel_kernels), 48)
    else:
        eff_parallel_kernels = max(1, min(len(leased), 24))

    # Build mu_R-independent content-addressed cache keys per (family, D0)
    kc_no_mur = {
        str(k): str(v)
        for k, v in sorted(kinematics_and_couplings.items())
        if str(k) not in ("muR", "\u03bc")
    }
    kc_no_mur_sha = hashlib.sha256(
        json.dumps(kc_no_mur, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    eff_eps_ord = max(4, int(series_eps_order))
    eff_loop_ord = max(1, int(loop_order))
    eff_bridge_ord = eff_eps_ord + max(4, 2 * eff_loop_ord)
    active_d0_ints = [int(d) for d in active_d0s]

    total_kira_bytes = sum(len(snapshot(f.kira_rules_path)[0]) for f in families if f.kira_rules_path)
    kira_min_chunk = (
        max(64, min(1_048_576, total_kira_bytes // max(2, 2 * eff_parallel_kernels)))
        if parallel_kernels is not None and eff_parallel_kernels >= 2
        else max(524_288, min(2_097_152, total_kira_bytes // max(1, 2 * eff_parallel_kernels)))
    )
    kira_rule_byte_ranges: dict[str, list[list[int]]] = {}

    families_req: list[dict[str, Any]] = []
    for f, authorized in zip(families, authorized_by_family, strict=True):
        k_sha = input_sha(f.kira_rules_path)
        aliases_sha = hashlib.sha256(
            json.dumps(f.kira_squared_aliases, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        kira_keys_by_d0: dict[str, str] = {}
        mi_keys_by_d0: dict[str, str] = {}
        for d0_i in active_d0_ints:
            k_basis = {
                "schema": _KIRA_D0_CACHE_SCHEMA,
                "wls_sha256": wls_sha,
                "family_id": f.family_id,
                "kira_topology": f.kira_topology,
                "kira_rules_sha256": k_sha,
                "family_kira_aliases_sha256": aliases_sha,
                "kinematics_masses_sha256": kc_no_mur_sha,
                "couplings_file_sha256": coup_sha,
                "d0": d0_i,
                "working_precision": int(working_precision),
                "bridge_ord": eff_bridge_ord,
                "output_max_pow": int(output_max_pow),
                "strict_unknown_families": bool(strict_unknown_families),
            }
            kira_keys_by_d0[str(d0_i)] = hashlib.sha256(
                json.dumps(k_basis, sort_keys=True, separators=(",", ":")).encode("utf-8")
            ).hexdigest()
            if d0_i in f.mi_values_by_d0 and f.mi_values_by_d0[d0_i]:
                mi_p = f.mi_values_by_d0[d0_i]
                mi_basis = {
                    "schema": _MI_D0_CACHE_SCHEMA,
                    "wls_sha256": wls_sha,
                    "family_id": f.family_id,
                    "kira_topology": f.kira_topology,
                    "mi_packs_sha256": input_sha(mi_p),
                    "d0": d0_i,
                    "measure": f.measure,
                    "expected_numeric_identity": str(f.expected_numeric_identity_by_d0.get(d0_i, "")),
                    "authorized_numeric_identities": authorized.get(str(d0_i), []),
                    "min_precision_goal": int(min_precision_goal),
                    "working_precision": int(working_precision),
                    "loop_order": eff_loop_ord,
                    "bridge_ord": eff_bridge_ord,
                    "strict_unknown_families": bool(strict_unknown_families),
                }
                mi_keys_by_d0[str(d0_i)] = hashlib.sha256(
                    json.dumps(mi_basis, sort_keys=True, separators=(",", ":")).encode("utf-8")
                ).hexdigest()

        st_kira_path = staged(f.kira_rules_path)
        if st_kira_path and eff_parallel_kernels >= 2 and st_kira_path not in kira_rule_byte_ranges:
            k_bytes = snapshot(f.kira_rules_path)[0]
            if len(k_bytes) >= kira_min_chunk * 2:
                k_ranges = _compute_top_level_list_byte_ranges(k_bytes, min_chunk_bytes=kira_min_chunk)
                if k_ranges:
                    kira_rule_byte_ranges[st_kira_path] = k_ranges

        families_req.append(
            {
                **f.to_dict(),
                "kira_rules_path": st_kira_path,
                "authorized_numeric_identities_by_d0": authorized,
                "mi_values_by_d0": {str(dim): staged(path) for dim, path in f.mi_values_by_d0.items()},
                "kira_cache_keys_by_d0": kira_keys_by_d0,
                "mi_cache_keys_by_d0": mi_keys_by_d0,
            }
        )

    total_contrib_bytes = sum(
        len(snapshot(p)[0]) for paths in contributions_by_d0.values() for p in paths
    )
    contrib_min_chunk = (
        max(32, min(524_288, total_contrib_bytes // max(2, 2 * eff_parallel_kernels)))
        if parallel_kernels is not None and eff_parallel_kernels >= 2
        else max(262_144, min(1_048_576, total_contrib_bytes // max(1, 3 * eff_parallel_kernels)))
    )
    contrib_byte_ranges: dict[str, list[list[int]]] = {}
    if eff_parallel_kernels >= 2:
        for paths in contributions_by_d0.values():
            for p in paths:
                st_cf = staged(p)
                if st_cf and st_cf not in contrib_byte_ranges:
                    c_bytes = snapshot(p)[0]
                    if len(c_bytes) >= max(contrib_min_chunk * 2, 16):
                        c_ranges = _compute_top_level_sum_byte_ranges(c_bytes, min_chunk_bytes=contrib_min_chunk)
                        if c_ranges:
                            contrib_byte_ranges[st_cf] = c_ranges

    req_payload = {
        "request_sha256": asm_req_sha,
        "loop_order": int(loop_order),
        "active_d0s": active_d0_ints,
        "working_precision": int(working_precision),
        "series_eps_order": int(series_eps_order),
        "output_max_pow": int(output_max_pow),
        "mu_r": str(mu_r),
        "apply_theorem2_legacy_mu_bridge": bool(apply_theorem2_legacy_mu_bridge),
        "min_precision_goal": int(min_precision_goal),
        "strict_unknown_families": bool(strict_unknown_families),
        "couplings_file_path": staged(couplings_file_path),
        "expected_input_sha256": expected_hashes,
        "kinematics_and_couplings": {str(k): str(v) for k, v in kinematics_and_couplings.items()},
        "families": families_req,
        "contributions_by_d0": {
            str(d0): [staged(p) for p in paths] for d0, paths in sorted(contributions_by_d0.items())
        },
        "contribution_byte_ranges": contrib_byte_ranges,
        "kira_rule_byte_ranges": kira_rule_byte_ranges,
        "precompiled_kira_cache_dir": str(cache_dir),
        "parallel_kernels": eff_parallel_kernels,
        "parallel_kernels_explicit": bool(parallel_kernels is not None),
        "reference_comparison": staged_reference or None,
        "out_dir": str(work_dir),
    }
    req_path = work_dir / "series_assemble_request.json"
    rep_path = work_dir / "series_assemble_report.json"
    if not (ws.root / "jobs" / eff_job_id / "spec.json").exists():
        rep_path.unlink(missing_ok=True)
        atomic_json(req_path, req_payload)
    elif not req_path.is_file():
        atomic_json(req_path, req_payload)

    env = {
        "HEP_SERIES_ASM_REQ": str(req_path),
        "HEP_SERIES_ASM_REP": str(rep_path),
        "WOLFRAM_USERBASE": str(userbase),
        "WOLFRAM_PACLET_ALLOW_INTERNET": "0",
        "WOLFRAMINIT": (
            "-nopaclet -noinit -pwfile " + shlex.quote(str(license_file))
            if license_file.is_file()
            else "-nopaclet -noinit"
        ),
    }

    runner = JobRunner(ws.root)
    runner.submit(
        eff_job_id,
        argv=[str(wolfram_bin), "-nopaclet", "-noinit", "-noprompt", "-script", str(staged_wls)],
        cwd=work_dir,
        env=env,
        timeout_seconds=timeout_seconds,
        cpu_ids=leased,
    )
    st = runner.wait(eff_job_id, timeout_seconds=float(timeout_seconds + 20))

    rep = read_json(rep_path) if rep_path.is_file() else {"passed": False, "error": f"Missing report; state={st['state']}"}
    rep_req_sha = rep.get("request_sha256")
    req_sha_ok = isinstance(rep_req_sha, str) and bool(rep_req_sha.strip()) and rep_req_sha == asm_req_sha
    coeff_paths = [work_dir / f"assembled_coeffs_dim{int(d)}.wl" for d in active_d0s]
    outputs_ok = bool(coeff_paths) and all(p.is_file() for p in coeff_paths) and rep.get("outputs_sha256") == {
        str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in coeff_paths
    }
    changed_inputs = []
    for path, (_, expected) in inputs.items():
        try:
            actual = hashlib.sha256(path.read_bytes()).hexdigest()
        except OSError:
            actual = None
        if actual != expected:
            changed_inputs.append(str(path))
    if changed_inputs:
        rep["error"] = "Assembly input SHA256 changed during execution"
        rep["changed_inputs"] = changed_inputs
    if not outputs_ok and (st["state"] == "SUCCEEDED" or not rep.get("error")):
        rep["error"] = "Missing or mismatched assembled coefficient digests"
    if not req_sha_ok and (st["state"] == "SUCCEEDED" or not rep.get("error")):
        rep["error"] = f"Mismatched report request_sha256: expected {asm_req_sha}, got {rep_req_sha}"
    py_th_check = verify_theorem1_and_theorem2_identities(
        loop_order=loop_order,
        active_d0s=active_d0s,
        mu_r=mu_r if _to_mp_complex(mu_r, dps=40) != 1 else Fraction(17, 5),
        dps=working_precision,
    )
    snap_post = rg.check()
    rep["job_id"] = eff_job_id
    rep["requested_job_id"] = job_id
    rep["job_state"] = st["state"]
    rep["python_theorem1_and_2_check"] = py_th_check
    rep["no_together_audit"] = no_tog
    rep["resource_pre"] = snap_pre.to_dict()
    rep["resource_post"] = snap_post.to_dict()
    rep["passed"] = bool(
        st["state"] == "SUCCEEDED"
        and req_sha_ok
        and not changed_inputs
        and outputs_ok
        and rep.get("passed") is True
        and py_th_check["passed"]
        and no_tog["passed"]
    )
    atomic_json(rep_path, rep)
    return rep
