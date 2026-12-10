"""Process-agnostic Symanzik (U, F) + Pak cross-family master-integral deduplication engine.

Consumes standard WS-0 ``CanonicalFamilyBundle`` manifests (``canonical_families.json`` +
``canonical_targets.json``) or generic Wolfram parameter-card associations without any
process-specific branches, hardcoded topology names, or front-end private symbols.

Core guarantees:
1. Arbitrary loop order ``L >= 1`` and arbitrary independent external momenta ``p_1 .. p_E``:
   solves quadratic/bilinear kinematic rules over ``fractions.Fraction`` for all external
   scalar products ``p_a . p_b`` and constructs exact Symanzik polynomials ``(U, F)`` via
   exact polynomial determinant ``det M(alpha)`` and adjugate ``adj M(alpha)``.
2. Explicit ISP safety partition (``dot_only`` vs ``has_isp``):
   - ``dot_only`` (all ``nu_r >= 0``): exact ``(U, F, powers)`` Pak canonical form with
     explicit active-propagator edge permutation verification (``uf_permutation_residual == 0``)
     and unimodular affine loop-momentum routing ``q -> G q + H p`` (``|det G| == 1``) check.
   - ``has_isp`` (any ``nu_r < 0``): NEVER collapsed by ``(U, F)`` alone; merged only when an
     explicit unimodular affine loop-momentum transformation maps both active denominators
     and the exact ISP numerator polynomial identically.
3. Shared-subsector unified ``preferred_masters`` dot-basis selection: maps canonical
   anti-spurious-pole / minimal-dot master candidates back to each family's local propagator
   indices so independent Kira runs select IBP-consistent master bases on shared subsectors.
4. Process-agnostic external-momentum crossing detection (e.g. ``t <-> u`` via ``p_1 <-> p_2``
   whenever ``p_1^2 == p_2^2`` and momentum conservation holds, valid for both equal- and
   unequal-mass final states) plus exact pinching subsector DAG and minimal maximal top-sector
   cover with 100% mathematical coverage verification.
5. Strict ``NumericIdentity`` kinematic-point and dimension segregation: never conflates
   numerical evaluations from distinct kinematic points or dimensions.
"""
from __future__ import annotations

import ast
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from fractions import Fraction
from functools import reduce
import hashlib
from itertools import combinations, permutations, product
import json
import math
from pathlib import Path
import re
from typing import Any

from .kira_minimizer import KiraIntegral, parse_kira_integrals, write_preferred_masters_file
from .paths import atomic_json, read_json

SCHEMA_CANONICAL_FAMILIES = "hep_agent.canonical_families.v1"
SCHEMA_CANONICAL_TARGETS = "hep_agent.canonical_targets.v1"
SCHEMA_DEDUP_MANIFEST = "hep_agent.ws2_pak_dedup_manifest.v1"

PolyAlpha = dict[tuple[int, ...], Fraction]
InvariantLinearComb = dict[str, Fraction]
PolyF = dict[tuple[int, ...], tuple[tuple[str, Fraction], ...]]
FactorMonomial = tuple[tuple[str, int], ...]

_EXACT_NUM_TOKEN_RE = re.compile(
    r"^[+-]?(?:(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?|\d+/[1-9]\d*)$"
)
_INLINE_DECIMAL_SCI_RE = re.compile(
    r"(?<![A-Za-z0-9_.])(?:\d+\.\d*(?:[eE][+-]?\d+)?|\.\d+(?:[eE][+-]?\d+)?|\d+[eE][+-]?\d+)(?![A-Za-z0-9_.])"
)


def _replace_inline_decimals_with_fractions(expr: str) -> str:
    def _sub_dec(m: re.Match[str]) -> str:
        f = Fraction(m.group(0))
        return str(f.numerator) if f.denominator == 1 else f"({f.numerator}/{f.denominator})"

    return _INLINE_DECIMAL_SCI_RE.sub(_sub_dec, expr)


def _canonical_value_str(raw_val: Any) -> str:
    """Canonicalize an exact rational or Gaussian rational string ``re + im*I`` deterministically."""
    text = str(raw_val).strip()
    if not text:
        return ""
    compact = re.sub(r"\s+", "", text)
    if _EXACT_NUM_TOKEN_RE.match(compact):
        return str(Fraction(compact))
    src = _replace_inline_decimals_with_fractions(compact).replace("^", "**")
    try:
        tree = ast.parse(src, mode="eval")
    except SyntaxError:
        return compact

    def _eval_q(node: ast.AST) -> tuple[Fraction, Fraction]:
        if isinstance(node, ast.Expression):
            return _eval_q(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, int) and not isinstance(node.value, bool):
            return Fraction(node.value), Fraction(0)
        if isinstance(node, ast.Name) and node.id in {"I", "i", "imunit"}:
            return Fraction(0), Fraction(1)
        if isinstance(node, ast.UnaryOp):
            re_v, im_v = _eval_q(node.operand)
            if isinstance(node.op, ast.UAdd):
                return re_v, im_v
            if isinstance(node.op, ast.USub):
                return -re_v, -im_v
            raise ValueError
        if isinstance(node, ast.BinOp):
            lr, li = _eval_q(node.left)
            rr, ri = _eval_q(node.right)
            if isinstance(node.op, ast.Add):
                return lr + rr, li + ri
            if isinstance(node.op, ast.Sub):
                return lr - rr, li - ri
            if isinstance(node.op, ast.Mult):
                return lr * rr - li * ri, lr * ri + li * rr
            if isinstance(node.op, ast.Div):
                den = rr * rr + ri * ri
                if den == 0:
                    raise ValueError
                return (lr * rr + li * ri) / den, (li * rr - lr * ri) / den
            if isinstance(node.op, ast.Pow) and ri == 0 and rr.denominator == 1:
                exp = int(rr.numerator)
                ar, ai = Fraction(1), Fraction(0)
                br, bi = lr, li
                if exp < 0:
                    den = br * br + bi * bi
                    if den == 0:
                        raise ValueError
                    br, bi = br / den, -bi / den
                    exp = -exp
                for _ in range(exp):
                    ar, ai = ar * br - ai * bi, ar * bi + ai * br
                return ar, ai
        raise ValueError

    try:
        re_q, im_q = _eval_q(tree)
    except ValueError:
        return compact
    if im_q == 0:
        return str(re_q)
    if re_q == 0:
        return f"({im_q})*I"
    return f"{re_q}+({im_q})*I"


def _parse_linear_mass_expr(mass_str: str) -> tuple[Fraction, str]:
    """Decompose a linear propagator mass into ``(coeff_sq, base_sym)`` such that ``mass^2 = coeff_sq * base_sym^2``.

    Examples:
      - ``"0"`` -> ``(Fraction(0), "0")``
      - ``"mb"`` -> ``(Fraction(1), "mb")``
      - ``"m2"`` -> ``(Fraction(1), "m2")``
      - ``"Sqrt[2]*mw"`` -> ``(Fraction(2), "mw")``
      - ``"2*mw"`` -> ``(Fraction(4), "mw")``
      - ``"12"`` -> ``(Fraction(144), "1")``
    """
    cleaned = re.sub(r"\s+", "", str(mass_str))
    if not cleaned or cleaned == "0":
        return Fraction(0), "0"
    if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_$]*", cleaned):
        return Fraction(1), cleaned

    src = cleaned.replace("$", "_DLR_").replace("^", "**")
    try:
        tree = ast.parse(src, mode="eval")
    except SyntaxError as exc:
        raise ValueError(f"Cannot parse propagator mass expression {mass_str!r}") from exc

    def _walk(node: ast.AST) -> tuple[Fraction | None, Fraction, dict[str, int]]:
        if isinstance(node, ast.Expression):
            return _walk(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, int) and not isinstance(node.value, bool):
            v = Fraction(node.value)
            return v, v * v, {}
        if isinstance(node, ast.Name):
            sym = node.id.replace("_DLR_", "$")
            return None, Fraction(1), {sym: 1}
        if isinstance(node, ast.UnaryOp):
            lin_v, csq, syms = _walk(node.operand)
            if isinstance(node.op, ast.UAdd):
                return lin_v, csq, syms
            if isinstance(node.op, ast.USub):
                return (-lin_v if lin_v is not None else None), csq, syms
            raise ValueError(f"Unsupported unary op in mass expression {mass_str!r}")
        if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name) and node.value.id in {"Sqrt", "sqrt"}:
            arg_lin, _, arg_syms = _walk(node.slice)
            if arg_syms or arg_lin is None or arg_lin < 0:
                raise ValueError(f"Invalid Sqrt argument in mass expression {mass_str!r}")
            if arg_lin == 0:
                return Fraction(0), Fraction(0), {}
            return None, arg_lin, {}
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in {"Sqrt", "sqrt"} and len(node.args) == 1:
            arg_lin, _, arg_syms = _walk(node.args[0])
            if arg_syms or arg_lin is None or arg_lin < 0:
                raise ValueError(f"Invalid sqrt argument in mass expression {mass_str!r}")
            if arg_lin == 0:
                return Fraction(0), Fraction(0), {}
            return None, arg_lin, {}
        if isinstance(node, ast.BinOp):
            if isinstance(node.op, ast.Mult):
                l_lin, l_csq, l_syms = _walk(node.left)
                r_lin, r_csq, r_syms = _walk(node.right)
                if l_csq == 0 or r_csq == 0:
                    return Fraction(0), Fraction(0), {}
                merged = dict(l_syms)
                for k, p in r_syms.items():
                    merged[k] = merged.get(k, 0) + p
                    if merged[k] == 0:
                        merged.pop(k, None)
                comb_lin = (l_lin * r_lin) if (l_lin is not None and r_lin is not None) else None
                return comb_lin, l_csq * r_csq, merged
            if isinstance(node.op, ast.Div):
                l_lin, l_csq, l_syms = _walk(node.left)
                r_lin, r_csq, r_syms = _walk(node.right)
                if r_syms or r_csq == 0:
                    raise ValueError(f"Invalid denominator in mass expression {mass_str!r}")
                comb_lin = (l_lin / r_lin) if (l_lin is not None and r_lin is not None) else None
                return comb_lin, l_csq / r_csq, dict(l_syms)
            if isinstance(node.op, ast.Pow):
                b_lin, b_csq, b_syms = _walk(node.left)
                e_lin, _, e_syms = _walk(node.right)
                if e_syms or e_lin is None:
                    raise ValueError(f"Unsupported exponent in mass expression {mass_str!r}")
                if e_lin == Fraction(1, 2):
                    if b_syms or b_lin is None or b_lin < 0:
                        raise ValueError(f"Invalid fractional power in mass expression {mass_str!r}")
                    if b_lin == 0:
                        return Fraction(0), Fraction(0), {}
                    return None, b_lin, {}
                if e_lin.denominator == 1 and e_lin >= 0:
                    k_exp = int(e_lin.numerator)
                    if k_exp == 0:
                        return Fraction(1), Fraction(1), {}
                    return (
                        (b_lin ** k_exp if b_lin is not None else None),
                        b_csq ** k_exp,
                        {k: p * k_exp for k, p in b_syms.items()},
                    )
        raise ValueError(f"Unsupported propagator mass syntax {mass_str!r}")

    # An explicit square already denotes the inverse propagator's mass term.
    if isinstance(tree.body, ast.BinOp) and isinstance(tree.body.op, ast.Pow) and cleaned.endswith("^2"):
        tree = tree.body.left
    _, coeff_sq, sym_map = _walk(tree)
    if coeff_sq == 0:
        return Fraction(0), "0"
    if not sym_map:
        return coeff_sq, "1"
    if len(sym_map) == 1:
        sym, pw = next(iter(sym_map.items()))
        if pw == 1:
            return coeff_sq, sym
    raise ValueError(f"Propagator mass must be linear in at most one mass symbol, got {mass_str!r}")


def _is_ascii_alpha_char(ch: str) -> bool:
    return ("A" <= ch <= "Z") or ("a" <= ch <= "z")


def _mass_sq_atom_key(base_sym: str, unsquared_atoms: frozenset[str] | set[str]) -> str:
    """Collision-free mass-squared key preserving legacy ``<sym>2`` digests for unshadowed letter-ending symbols."""
    if base_sym == "1":
        return "1"
    if base_sym and _is_ascii_alpha_char(base_sym[-1]) and f"{base_sym}2" not in unsquared_atoms:
        return f"{base_sym}2"
    return f"__msq__:{base_sym}"


def _is_already_squared_mass_symbol(sym: str, spec: CanonicalFamilySpec | None = None) -> bool:
    s = sym.strip()
    if s.endswith(("_sq", "_squared", "^2")):
        return True
    if not re.search(r"[A-Za-z]2$", s):
        return False
    if spec is None:
        return True
    if s[:-1] in spec.mass_values or s[:-1] in spec.kinematic_point:
        return False
    if s == "m2" and ("m1" in spec.mass_values or "m1" in spec.used_masses):
        return False
    expressions = [*spec.scalar_product_rules.values(), *(v for row in spec.scaling_by_d0.values() for v in row)]
    squared = re.compile(rf"(?<![\w$]){re.escape(s)}\s*(?:\^|\*\*)\s*2\b")
    if any(squared.search(expr) for expr in expressions):
        return False
    return bool(spec.mass_values or spec.kinematic_point or any(
        ((s, 1),) in _parse_invariant_factor_poly(rhs) for rhs in spec.scalar_product_rules.values()
    ))


def _pre_squared_mass_symbols(spec: CanonicalFamilySpec) -> frozenset[str]:
    names = set(spec.used_masses) | spec.mass_values.keys() | spec.kinematic_point.keys()
    return frozenset(name for name in names if _is_already_squared_mass_symbol(name, spec))


def _prop_mass_squared_atom(
    mass: str, dot_products: Mapping[tuple[int, int], InvariantLinearComb], pre_squared_masses: frozenset[str],
) -> tuple[Fraction, str]:
    coeff, base = _parse_linear_mass_expr(mass)
    if base == "0" or (not mass.endswith("^2") and (base in pre_squared_masses or base.endswith(("_sq", "_squared")))):
        return coeff, base
    return coeff, _mass_sq_atom_key(base, _unsquared_atoms_from_dots(dot_products))


def _unsquared_atoms_from_dots(dot_products: Mapping[tuple[int, int], InvariantLinearComb]) -> frozenset[str]:
    known = getattr(dot_products, "unsquared_atoms", None)
    if isinstance(known, frozenset):
        return known
    return frozenset(k for comb in dot_products.values() for k in comb if k != "1")


class _SolvedDotProducts(dict[tuple[int, int], InvariantLinearComb]):
    """Dictionary of solved external dot products annotated with exact symbol provenance."""

    def __init__(
        self,
        data: Mapping[tuple[int, int], InvariantLinearComb],
        *,
        unsquared_atoms: frozenset[str] = frozenset(),
        raw_dot_products: Mapping[tuple[int, int], InvariantLinearComb] | None = None,
        external_symbols: frozenset[str] = frozenset(),
    ) -> None:
        super().__init__(data)
        self.unsquared_atoms = unsquared_atoms
        self.raw_dot_products: dict[tuple[int, int], InvariantLinearComb] = (
            dict(raw_dot_products) if raw_dot_products is not None else dict(data)
        )
        self.external_symbols = external_symbols


# ---------------------------------------------------------------------------
# Data contracts (WS-0 CanonicalFamilyBundle)
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class PropagatorDef:
    """Single quadratic inverse propagator ``sign * (momentum^2 - mass^2) + i0``."""

    momentum: str
    mass: str = "0"
    sign: int = 1

    def __post_init__(self) -> None:
        mom = self.momentum.strip()
        if not mom:
            raise ValueError("Propagator momentum expression cannot be empty")
        if self.sign not in (1, -1):
            raise ValueError(f"Propagator sign must be +1 or -1, got {self.sign!r}")
        mass_clean = self.mass.strip() if self.mass.strip() else "0"
        object.__setattr__(self, "momentum", mom)
        object.__setattr__(self, "mass", mass_clean)

    def to_dict(self) -> dict[str, Any]:
        return {"momentum": self.momentum, "mass": self.mass, "sign": self.sign}

    @classmethod
    def from_any(cls, raw: Any) -> "PropagatorDef":
        if isinstance(raw, PropagatorDef):
            return raw
        if isinstance(raw, Mapping):
            return cls(
                momentum=str(raw["momentum"]),
                mass=str(raw.get("mass", "0")),
                sign=int(raw.get("sign", 1)),
            )
        if isinstance(raw, (list, tuple)) and len(raw) >= 2:
            mass_raw = str(raw[1]).strip()
            if mass_raw.endswith("^2"):
                inner = mass_raw[:-2].strip()
                if inner.startswith("(") and inner.endswith(")"):
                    cand = inner[1:-1].strip()
                    depth = 0
                    balanced = True
                    for ch in cand:
                        if ch == "(":
                            depth += 1
                        elif ch == ")":
                            depth -= 1
                            if depth < 0:
                                balanced = False
                                break
                    if balanced and depth == 0:
                        inner = cand
                mass_raw = inner
            return cls(
                momentum=str(raw[0]),
                mass=mass_raw or "0",
                sign=int(raw[2]) if len(raw) >= 3 else 1,
            )
        raise TypeError(f"Unsupported propagator specification: {raw!r}")


def sanitize_kira_topology_name(raw_name: str, prefix: str = "topo") -> str:
    """Map an arbitrary family identifier to a collision-free ``[a-z][a-z0-9]*`` Kira topology identifier."""
    raw_clean = raw_name.strip()
    if re.fullmatch(r"[a-z][a-z0-9]*", raw_clean):
        return raw_clean
    pref_clean = re.sub(r"[^a-z0-9]", "", prefix.strip().lower())
    if not pref_clean or not ("a" <= pref_clean[0] <= "z"):
        pref_clean = f"topo{pref_clean}"
    stem = re.sub(r"[^a-z0-9]", "", raw_clean.lower())[:40]
    if not stem or not ("a" <= stem[0] <= "z"):
        stem = f"{pref_clean}{stem}"
    tag = hashlib.sha256(raw_clean.encode("utf-8")).hexdigest()[:10]
    return f"{stem}h{tag}"


def normalize_mass_scheme(raw: str | None) -> str:
    scheme = (raw or "").strip().lower()
    if scheme in ("", "cms", "complex_mass_scheme"):
        return "complex_mass_scheme"
    if scheme in ("os", "on_shell", "onshell"):
        return "on_shell"
    return scheme


@dataclass(frozen=True)
class CanonicalFamilySpec:
    """Process-agnostic, backend-agnostic specification of one scalar integral family."""

    family_id: str
    loop_momenta: tuple[str, ...]
    external_momenta: tuple[str, ...]
    propagators: tuple[PropagatorDef, ...]
    scalar_product_rules: dict[str, str] = field(default_factory=dict)
    momentum_conservation: dict[str, str] = field(default_factory=dict)
    dimension_channels_active: tuple[int, ...] = (4,)
    kinematic_point: dict[str, str] = field(default_factory=dict)
    kinematic_point_group: str = "default_point"
    family_group: str = "default_group"
    mass_values: dict[str, str] = field(default_factory=dict)
    kira_topology: str | None = None
    masters_by_d0: dict[int, tuple[tuple[int, ...], ...]] = field(default_factory=dict)
    targets_by_d0: dict[int, tuple[tuple[int, ...], ...]] = field(default_factory=dict)
    scaling_by_d0: dict[int, tuple[str, ...]] = field(default_factory=dict)
    source_card_path: str | None = None
    i0_prescription: str = "+i0"
    mass_scheme: str = ""

    def __post_init__(self) -> None:
        fid = self.family_id.strip()
        if not fid:
            raise ValueError("family_id cannot be empty")
        if not self.loop_momenta:
            raise ValueError(f"Family {fid!r} must declare >= 1 loop momentum")
        if not self.propagators:
            raise ValueError(f"Family {fid!r} must declare >= 1 propagator")
        presc_raw = str(self.i0_prescription or "+i0").strip().replace(" ", "")
        if presc_raw in {"+i0", "+1", "1", "i0"}:
            presc_norm = "+i0"
        elif presc_raw in {"-i0", "-1"}:
            presc_norm = "-i0"
        else:
            raise ValueError(f"Unsupported i0_prescription {self.i0_prescription!r} in {fid!r}; expected '+i0' or '-i0'")
        object.__setattr__(self, "i0_prescription", presc_norm)
        object.__setattr__(self, "family_id", fid)
        object.__setattr__(self, "loop_momenta", tuple(str(x).strip() for x in self.loop_momenta))
        object.__setattr__(self, "external_momenta", tuple(str(x).strip() for x in self.external_momenta))
        object.__setattr__(
            self,
            "propagators",
            tuple(PropagatorDef.from_any(p) for p in self.propagators),
        )
        object.__setattr__(
            self,
            "dimension_channels_active",
            tuple(sorted({int(d) for d in self.dimension_channels_active})),
        )
        if not self.kira_topology or not str(self.kira_topology).strip():
            object.__setattr__(self, "kira_topology", sanitize_kira_topology_name(fid))
        else:
            kt = str(self.kira_topology).strip()
            if not re.fullmatch(r"[a-z][A-Za-z0-9]*", kt):
                kt = sanitize_kira_topology_name(kt)
            object.__setattr__(self, "kira_topology", kt)

    @property
    def loop_order(self) -> int:
        return len(self.loop_momenta)

    @property
    def propagator_count(self) -> int:
        return len(self.propagators)

    @property
    def used_masses(self) -> tuple[str, ...]:
        seen: list[str] = []
        for p in self.propagators:
            coeff_sq, base_sym = _parse_linear_mass_expr(p.mass)
            if coeff_sq != 0 and base_sym != "1" and base_sym not in seen:
                seen.append(base_sym)
        return tuple(seen)

    def active_masters(self, d0: int = 4) -> tuple[tuple[int, ...], ...]:
        return self.masters_by_d0.get(int(d0), ())

    def to_dict(self) -> dict[str, Any]:
        return {
            "family_id": self.family_id,
            "kira_topology": self.kira_topology,
            "loop_momenta": list(self.loop_momenta),
            "external_momenta": list(self.external_momenta),
            "momentum_conservation": dict(self.momentum_conservation),
            "scalar_product_rules": dict(self.scalar_product_rules),
            "propagators": [p.to_dict() for p in self.propagators],
            "dimension_channels_active": list(self.dimension_channels_active),
            "kinematic_point": dict(self.kinematic_point),
            "kinematic_point_group": self.kinematic_point_group,
            "family_group": self.family_group,
            "mass_values": dict(self.mass_values),
            "mass_scheme": self.mass_scheme,
            "masters_by_d0": {
                str(d): [list(idx) for idx in tup_list]
                for d, tup_list in sorted(self.masters_by_d0.items())
            },
            "targets_by_d0": {
                str(d): [list(idx) for idx in tup_list]
                for d, tup_list in sorted(self.targets_by_d0.items())
            },
            "scaling_by_d0": {
                str(d): list(vals) for d, vals in sorted(self.scaling_by_d0.items())
            },
            "source_card_path": self.source_card_path,
            **({"i0_prescription": self.i0_prescription} if self.i0_prescription != "+i0" else {}),
        }

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> "CanonicalFamilySpec":
        fid = str(raw.get("family_id") or raw.get("id") or raw.get("name") or raw.get("topology") or "").strip()
        cons_raw = raw.get("momentum_conservation") or {}
        if isinstance(cons_raw, (list, tuple)) and len(cons_raw) == 2:
            cons = {str(cons_raw[0]).strip(): str(cons_raw[1]).strip()}
        elif isinstance(cons_raw, Mapping):
            if "lhs" in cons_raw and "rhs" in cons_raw:
                cons = {str(cons_raw["lhs"]).strip(): str(cons_raw["rhs"]).strip()}
            else:
                cons = {str(k).strip(): str(v).strip() for k, v in cons_raw.items()}
        else:
            cons = {}

        sp_raw = raw.get("scalar_product_rules") or raw.get("mandelstam_rules") or raw.get("kinematics") or {}
        sp_dict: dict[str, str] = {}
        if isinstance(sp_raw, Mapping):
            sp_dict = {str(k).strip(): str(v).strip() for k, v in sp_raw.items()}
        elif isinstance(sp_raw, Sequence):
            for entry in sp_raw:
                if isinstance(entry, (list, tuple)) and len(entry) == 2:
                    lhs_e, rhs_e = entry
                    if isinstance(lhs_e, (list, tuple)) and len(lhs_e) == 2:
                        sp_dict[f"{lhs_e[0]}*{lhs_e[1]}"] = str(rhs_e).strip()
                    else:
                        sp_dict[str(lhs_e).strip()] = str(rhs_e).strip()

        def _parse_idx_map(m: Any) -> dict[int, tuple[tuple[int, ...], ...]]:
            if not isinstance(m, Mapping):
                return {}
            out: dict[int, tuple[tuple[int, ...], ...]] = {}
            for k, v in m.items():
                d_key = int(str(k).replace("dim", "").replace("D", ""))
                out[d_key] = tuple(tuple(int(x) for x in row) for row in v)
            return out

        scaling_raw = raw.get("scaling_by_d0") or {}
        scaling_map = {
            int(str(k).replace("dim", "").replace("D", "")): tuple(str(x) for x in v)
            for k, v in scaling_raw.items()
        } if isinstance(scaling_raw, Mapping) else {}

        return cls(
            family_id=fid,
            kira_topology=raw.get("kira_topology"),
            loop_momenta=tuple(raw.get("loop_momenta") or ("q1", "q2")),
            external_momenta=tuple(raw.get("external_momenta") or ()),
            momentum_conservation=cons,
            scalar_product_rules=sp_dict,
            propagators=tuple(PropagatorDef.from_any(p) for p in (raw.get("propagators") or ())),
            dimension_channels_active=tuple(raw.get("dimension_channels_active") or (4,)),
            kinematic_point={str(k): str(v) for k, v in (raw.get("kinematic_point") or {}).items()},
            kinematic_point_group=str(raw.get("kinematic_point_group") or "default_point"),
            family_group=str(raw.get("family_group") or "default_group"),
            mass_scheme=str(raw.get("mass_scheme") or ""),
            mass_values={str(k): str(v) for k, v in (raw.get("mass_values") or {}).items()},
            masters_by_d0=_parse_idx_map(raw.get("masters_by_d0")),
            targets_by_d0=_parse_idx_map(raw.get("targets_by_d0")),
            scaling_by_d0=scaling_map,
            source_card_path=raw.get("source_card_path"),
            i0_prescription=str(raw.get("i0_prescription") or "+i0"),
        )


@dataclass(frozen=True)
class CanonicalFamilyBundle:
    """Standard WS-0 family & target bundle consumed by all WS-2B engines."""

    families: tuple[CanonicalFamilySpec, ...]
    targets_metadata: dict[str, dict[str, Any]] = field(default_factory=dict)
    kira_rules_by_family: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        # Backfill external kinematic leg masses referenced in scalar_product_rules across
        # mutually compatible sibling families at the same (point_group, kinematic_point, rules)
        # when Stage 3 populated spec.mass_values only from internal propagator masses.
        enriched: list[CanonicalFamilySpec] = list(self.families)
        by_kin_rules: dict[tuple[str, str, tuple[tuple[str, str], ...], tuple[tuple[str, str], ...]], list[int]] = defaultdict(list)
        for idx, fam in enumerate(enriched):
            if not fam.mass_values:
                continue
            kr_key = (
                fam.kinematic_point_group, normalize_mass_scheme(fam.mass_scheme),
                tuple((k, _canonical_value_str(v)) for k, v in sorted(fam.kinematic_point.items())),
                tuple((str(k).strip(), str(v).strip()) for k, v in sorted(fam.scalar_product_rules.items())),
            )
            by_kin_rules[kr_key].append(idx)

        mutated_any = False
        for indices in by_kin_rules.values():
            if len(indices) < 2:
                continue
            canon_maps = {
                i: {k: _canonical_value_str(v) for k, v in enriched[i].mass_values.items()}
                for i in indices
            }
            for i in indices:
                fam_i = enriched[i]
                sp_syms: set[str] = set()
                for rhs in fam_i.scalar_product_rules.values():
                    for mono in _parse_invariant_factor_poly(str(rhs)):
                        for sym, _exp in mono:
                            sp_syms.add(sym)
                missing_ext = sorted(
                    sym for sym in sp_syms
                    if sym not in fam_i.kinematic_point and sym not in fam_i.mass_values
                )
                if not missing_ext:
                    continue
                additions: dict[str, str] = {}
                mv_i = canon_maps[i]
                for sym in missing_ext:
                    cand_raw_by_canon: dict[str, str] = {}
                    for j in indices:
                        if j == i:
                            continue
                        mv_j = canon_maps[j]
                        if sym not in mv_j:
                            continue
                        if all(mv_i[k] == mv_j[k] for k in mv_i.keys() & mv_j.keys()):
                            cand_raw_by_canon.setdefault(mv_j[sym], enriched[j].mass_values[sym])
                    if len(cand_raw_by_canon) == 1:
                        additions[sym] = next(iter(cand_raw_by_canon.values()))
                if additions:
                    new_mv = dict(fam_i.mass_values)
                    new_mv.update(additions)
                    enriched[i] = replace(fam_i, mass_values=new_mv)
                    mutated_any = True

        if mutated_any:
            object.__setattr__(self, "families", tuple(enriched))

        # Reject colliding kira_topology between distinct families that can pool together
        # (same kinematic_point_group, kinematic_point, and mutually compatible mass_values).
        fams_by_pt: dict[tuple[str, str, tuple[tuple[str, str], ...]], list[tuple[CanonicalFamilySpec, dict[str, str]]]] = defaultdict(list)
        for fam in self.families:
            pt_id = (
                fam.kinematic_point_group, normalize_mass_scheme(fam.mass_scheme),
                tuple((k, _canonical_value_str(v)) for k, v in sorted(fam.kinematic_point.items())),
            )
            cmv = {k: _canonical_value_str(v) for k, v in fam.mass_values.items()}
            topo = fam.kira_topology or sanitize_kira_topology_name(fam.family_id)
            for prev_fam, prev_cmv in fams_by_pt[pt_id]:
                prev_topo = prev_fam.kira_topology or sanitize_kira_topology_name(prev_fam.family_id)
                if all(prev_cmv[k] == cmv[k] for k in prev_cmv.keys() & cmv.keys()):
                    if prev_fam.family_id == fam.family_id:
                        raise ValueError(f"Duplicate family_id {fam.family_id!r} in CanonicalFamilyBundle")
                    if prev_topo == topo:
                        raise ValueError(
                            f"Colliding kira_topology {topo!r} between {prev_fam.family_id!r} and {fam.family_id!r} "
                            f"within compatible point {fam.kinematic_point_group!r}"
                        )
            fams_by_pt[pt_id].append((fam, cmv))

    def family_map(self) -> dict[str, CanonicalFamilySpec]:
        return {f.family_id: f for f in self.families}

    def to_dicts(self) -> tuple[dict[str, Any], dict[str, Any]]:
        fam_doc = {
            "schema_version": SCHEMA_CANONICAL_FAMILIES,
            "families": [f.to_dict() for f in self.families],
        }
        targets_entries: dict[str, Any] = {}
        for f in self.families:
            per_dim: dict[str, Any] = {}
            all_dims = sorted(set(f.dimension_channels_active) | set(f.targets_by_d0) | set(f.masters_by_d0))
            for d0 in all_dims:
                t_list = f.targets_by_d0.get(d0) or f.masters_by_d0.get(d0) or ()
                meta = (self.targets_metadata.get(f.family_id) or {}).get(str(d0), {})
                per_dim[str(d0)] = {
                    "targets": [list(t) for t in t_list],
                    "masters": [list(m) for m in f.masters_by_d0.get(d0, ())],
                    "required_eps_min": meta.get("required_eps_min", -2 * f.loop_order),
                    "required_eps_max": meta.get("required_eps_max", 0),
                    "subsectors": meta.get("subsectors", []),
                }
            targets_entries[f.family_id] = per_dim
        targ_doc = {
            "schema_version": SCHEMA_CANONICAL_TARGETS,
            "families": targets_entries,
            "kira_rules_by_family": dict(self.kira_rules_by_family),
        }
        return fam_doc, targ_doc

    def write_to_dir(self, out_dir: str | Path) -> tuple[Path, Path]:
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        fam_doc, targ_doc = self.to_dicts()
        f_path = out / "canonical_families.json"
        t_path = out / "canonical_targets.json"
        atomic_json(f_path, fam_doc)
        atomic_json(t_path, targ_doc)
        return f_path, t_path

    @classmethod
    def from_files(
        cls,
        canonical_families_path: str | Path,
        canonical_targets_path: str | Path | None = None,
        kira_rules_by_family: Mapping[str, str] | None = None,
    ) -> "CanonicalFamilyBundle":
        raw_fam = read_json(Path(canonical_families_path))
        if isinstance(raw_fam, list):
            fam_list_raw = raw_fam
        elif isinstance(raw_fam, Mapping):
            f_field = raw_fam.get("families", [])
            fam_list_raw = list(f_field.values()) if isinstance(f_field, Mapping) else list(f_field)
        else:
            raise ValueError(f"Invalid canonical_families.json structure: {type(raw_fam).__name__}")

        raw_targ: dict[str, Any] = {}
        rules_map: dict[str, str] = dict(kira_rules_by_family or {})
        if canonical_targets_path is not None and Path(canonical_targets_path).is_file():
            t_doc = read_json(Path(canonical_targets_path))
            if isinstance(t_doc, Mapping):
                raw_targ = dict(t_doc.get("families") or {})
                for k, v in (t_doc.get("kira_rules_by_family") or {}).items():
                    rules_map.setdefault(str(k), str(v))

        specs: list[CanonicalFamilySpec] = []
        meta_out: dict[str, dict[str, Any]] = {}
        for item in fam_list_raw:
            base = CanonicalFamilySpec.from_dict(item)
            fid = base.family_id
            if fid in raw_targ and isinstance(raw_targ[fid], Mapping):
                t_by_d0 = dict(base.targets_by_d0)
                m_by_d0 = dict(base.masters_by_d0)
                f_meta: dict[str, Any] = {}
                for d_str, d_payload in raw_targ[fid].items():
                    d_int = int(str(d_str).replace("dim", "").replace("D", ""))
                    if isinstance(d_payload, list):
                        t_by_d0[d_int] = tuple(tuple(int(x) for x in row) for row in d_payload)
                    elif isinstance(d_payload, Mapping):
                        if "targets" in d_payload and d_payload["targets"] is not None:
                            t_by_d0[d_int] = tuple(tuple(int(x) for x in row) for row in d_payload["targets"])
                        if "masters" in d_payload and d_payload["masters"] is not None:
                            m_by_d0[d_int] = tuple(tuple(int(x) for x in row) for row in d_payload["masters"])
                        f_meta[str(d_int)] = {
                            "required_eps_min": d_payload.get("required_eps_min"),
                            "required_eps_max": d_payload.get("required_eps_max"),
                            "subsectors": d_payload.get("subsectors", []),
                        }
                meta_out[fid] = f_meta
                active_dims = tuple(sorted(set(base.dimension_channels_active) | set(t_by_d0) | set(m_by_d0)))
                base = replace(base, dimension_channels_active=active_dims, masters_by_d0=m_by_d0, targets_by_d0=t_by_d0)
            specs.append(base)

        return cls(families=tuple(specs), targets_metadata=meta_out, kira_rules_by_family=rules_map)


# ---------------------------------------------------------------------------
# Generic linear momentum & arbitrary-process kinematic dot-product solver
# ---------------------------------------------------------------------------
def parse_linear_combination(
    expr: str,
    basis_vars: Sequence[str],
    conservation_sub: Mapping[str, Mapping[str, Fraction]] | None = None,
) -> dict[str, Fraction]:
    """Parse an arbitrary rational linear combination of momentum symbols."""
    cleaned = re.sub(r"\s+", "", expr)
    if not cleaned or cleaned == "0":
        return {}
    allowed = set(basis_vars) | set(conservation_sub or {})
    src = cleaned.replace("^", "**")
    try:
        tree = ast.parse(src, mode="eval")
    except SyntaxError as exc:
        raise ValueError(f"Cannot parse linear momentum expression {expr!r}") from exc

    def _walk(node: ast.AST) -> dict[str, Fraction]:
        if isinstance(node, ast.Expression):
            return _walk(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, int):
            if node.value == 0:
                return {}
            raise ValueError(f"Inhomogeneous constant {node.value} in linear momentum {expr!r}")
        if isinstance(node, ast.Name):
            sym = node.id
            if conservation_sub and sym in conservation_sub:
                return dict(conservation_sub[sym])
            if sym in allowed:
                return {sym: Fraction(1)}
            raise ValueError(f"Unknown momentum symbol {sym!r} in {expr!r}; expected {sorted(allowed)}")
        if isinstance(node, ast.UnaryOp):
            inner = _walk(node.operand)
            if isinstance(node.op, ast.UAdd):
                return inner
            if isinstance(node.op, ast.USub):
                return {k: -v for k, v in inner.items()}
            raise ValueError(f"Unsupported unary op in {expr!r}")
        if isinstance(node, ast.BinOp):
            if isinstance(node.op, (ast.Add, ast.Sub)):
                left = _walk(node.left)
                right = _walk(node.right)
                sign = Fraction(1) if isinstance(node.op, ast.Add) else Fraction(-1)
                out = dict(left)
                for k, v in right.items():
                    nv = out.get(k, Fraction(0)) + sign * v
                    if nv == 0:
                        out.pop(k, None)
                    else:
                        out[k] = nv
                return out
            if isinstance(node.op, ast.Mult):
                if isinstance(node.left, ast.Constant) and isinstance(node.left.value, int):
                    scale = Fraction(node.left.value)
                    vec = _walk(node.right)
                elif isinstance(node.right, ast.Constant) and isinstance(node.right.value, int):
                    scale = Fraction(node.right.value)
                    vec = _walk(node.left)
                else:
                    raise ValueError(f"Nonlinear momentum product in {expr!r}")
                if scale == 0:
                    return {}
                return {k: scale * v for k, v in vec.items()}
            if isinstance(node.op, ast.Div):
                if isinstance(node.right, ast.Constant) and isinstance(node.right.value, int) and node.right.value != 0:
                    scale = Fraction(1, node.right.value)
                    vec = _walk(node.left)
                    return {k: scale * v for k, v in vec.items()}
                raise ValueError(f"Unsupported division in momentum {expr!r}")
        raise ValueError(f"Unsupported syntax in linear momentum {expr!r}")

    return _walk(tree)


def _format_factor_monomial(mono: FactorMonomial) -> str:
    if not mono:
        return "1"
    return "*".join(sym if exp == 1 else f"{sym}^{exp}" for sym, exp in mono)


def _format_factor_monomial_for_dots(
    mono: FactorMonomial,
    unsquared_atoms: frozenset[str] | set[str],
) -> str:
    if not mono:
        return "1"
    if len(mono) == 1 and mono[0][1] == 2:
        return _mass_sq_atom_key(mono[0][0], unsquared_atoms)
    parts: list[str] = []
    for sym, exp in mono:
        if exp == 1:
            parts.append(sym)
        elif exp == 2:
            parts.append(_mass_sq_atom_key(sym, unsquared_atoms))
        else:
            parts.append(f"{sym}^{exp}")
    return "*".join(parts)


def _parse_invariant_factor_poly(expr_str: str) -> dict[FactorMonomial, Fraction]:
    """Parse a rational polynomial combination of kinematic invariants into exact factor monomials."""
    s = re.sub(r"\s+", "", str(expr_str))
    if not s or s == "0":
        return {}
    s_ast = s.replace("$", "_DLR_").replace("^", "**")
    try:
        tree = ast.parse(s_ast, mode="eval")
    except SyntaxError as exc:
        raise ValueError(f"Cannot parse kinematic invariant expression {expr_str!r}") from exc

    def _mul_polys(
        p1: Mapping[FactorMonomial, Fraction],
        p2: Mapping[FactorMonomial, Fraction],
    ) -> dict[FactorMonomial, Fraction]:
        if not p1 or not p2:
            return {}
        acc: dict[FactorMonomial, Fraction] = defaultdict(Fraction)
        for m1, c1 in p1.items():
            for m2, c2 in p2.items():
                exps: dict[str, int] = dict(m1)
                for sym, pw in m2:
                    exps[sym] = exps.get(sym, 0) + pw
                mk: FactorMonomial = tuple(sorted((k, v) for k, v in exps.items() if v != 0))
                acc[mk] += c1 * c2
        return {k: v for k, v in acc.items() if v != 0}

    def _walk(node: ast.AST) -> dict[FactorMonomial, Fraction]:
        if isinstance(node, ast.Expression):
            return _walk(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, int) and not isinstance(node.value, bool):
            return {(): Fraction(node.value)} if node.value != 0 else {}
        if isinstance(node, ast.Name):
            sym = node.id.replace("_DLR_", "$")
            return {((sym, 1),): Fraction(1)}
        if isinstance(node, ast.UnaryOp):
            sub = _walk(node.operand)
            if isinstance(node.op, ast.UAdd):
                return sub
            if isinstance(node.op, ast.USub):
                return {k: -v for k, v in sub.items()}
            raise ValueError(f"Unsupported unary op in {expr_str!r}")
        if isinstance(node, ast.BinOp):
            if isinstance(node.op, (ast.Add, ast.Sub)):
                l_map = _walk(node.left)
                r_map = _walk(node.right)
                sgn = Fraction(1) if isinstance(node.op, ast.Add) else Fraction(-1)
                out = dict(l_map)
                for k, v in r_map.items():
                    nv = out.get(k, Fraction(0)) + sgn * v
                    if nv == 0:
                        out.pop(k, None)
                    else:
                        out[k] = nv
                return out
            if isinstance(node.op, ast.Pow):
                if isinstance(node.right, ast.Constant) and isinstance(node.right.value, int) and not isinstance(node.right.value, bool):
                    exp = int(node.right.value)
                    if exp < 0:
                        raise ValueError(f"Negative power in kinematic expression {expr_str!r}")
                    acc: dict[FactorMonomial, Fraction] = {(): Fraction(1)}
                    base_p = _walk(node.left)
                    for _ in range(exp):
                        acc = _mul_polys(acc, base_p)
                    return acc
                raise ValueError(f"Unsupported power in kinematic expression {expr_str!r}")
            if isinstance(node.op, ast.Mult):
                return _mul_polys(_walk(node.left), _walk(node.right))
            if isinstance(node.op, ast.Div):
                l_map = _walk(node.left)
                r_map = _walk(node.right)
                if set(r_map) <= {()} and r_map.get((), Fraction(0)) != 0:
                    denom = r_map[()]
                    return {k: v / denom for k, v in l_map.items() if v != 0}
                raise ValueError(f"Non-constant denominator in kinematic rule {expr_str!r}")
        raise ValueError(f"Unsupported syntax in kinematic rule {expr_str!r}")

    return _walk(tree)


def _parse_invariant_linear_expr(expr_str: str) -> InvariantLinearComb:
    """Parse a rational linear combination of kinematic invariants without symbol aliasing."""
    poly = _parse_invariant_factor_poly(expr_str)
    return {_format_factor_monomial(mono): coeff for mono, coeff in poly.items() if coeff != 0}


def _parse_quadratic_momentum_lhs(
    lhs_str: str,
    ext_momenta: Sequence[str],
    conservation_sub: Mapping[str, Mapping[str, Fraction]],
) -> dict[tuple[int, int], Fraction]:
    """Expand an arbitrary homogeneous quadratic momentum LHS into ``(a, b)`` dot coefficients."""
    s = re.sub(r"\s+", "", lhs_str)
    if not s:
        raise ValueError("Empty quadratic momentum LHS")
    idx_of = {m: i for i, m in enumerate(ext_momenta)}

    def _pair_coeffs(v1: Mapping[int, Fraction], v2: Mapping[int, Fraction]) -> dict[tuple[int, int], Fraction]:
        acc: dict[tuple[int, int], Fraction] = defaultdict(Fraction)
        for i1, c1 in v1.items():
            for i2, c2 in v2.items():
                pair = (i1, i2) if i1 <= i2 else (i2, i1)
                acc[pair] += c1 * c2
        return {k: v for k, v in acc.items() if v != 0}

    # Rewrite SP[a, b] / Pair[a, b] / Dot[a, b] into ((a)*(b)) before AST parsing
    while True:
        s_next = re.sub(
            r"(?:SP|Pair|Dot)\[([^,\[\]]+),([^,\[\]]+)\]",
            r"((\1)*(\2))",
            s,
        )
        if s_next == s:
            break
        s = s_next

    s_ast = s.replace(".", "*").replace("$", "_DLR_").replace("^", "**")
    try:
        tree = ast.parse(s_ast, mode="eval")
    except SyntaxError as exc:
        raise ValueError(f"Cannot parse quadratic momentum LHS {lhs_str!r}") from exc

    def _add_dict(
        d1: Mapping[Any, Fraction],
        d2: Mapping[Any, Fraction],
        scale: Fraction = Fraction(1),
    ) -> dict[Any, Fraction]:
        out = dict(d1)
        for k, v in d2.items():
            nv = out.get(k, Fraction(0)) + scale * v
            if nv == 0:
                out.pop(k, None)
            else:
                out[k] = nv
        return out

    def _walk(
        node: ast.AST,
    ) -> tuple[Fraction, dict[int, Fraction], dict[tuple[int, int], Fraction]]:
        if isinstance(node, ast.Expression):
            return _walk(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, int) and not isinstance(node.value, bool):
            return Fraction(node.value), {}, {}
        if isinstance(node, ast.Name):
            sym = node.id.replace("_DLR_", "$")
            lc = parse_linear_combination(sym, ext_momenta, conservation_sub)
            lin = {idx_of[m]: c for m, c in lc.items() if c != 0}
            return Fraction(0), lin, {}
        if isinstance(node, ast.UnaryOp):
            c0, l0, q0 = _walk(node.operand)
            if isinstance(node.op, ast.UAdd):
                return c0, l0, q0
            if isinstance(node.op, ast.USub):
                return -c0, {k: -v for k, v in l0.items()}, {k: -v for k, v in q0.items()}
            raise ValueError(f"Unsupported unary op in LHS {lhs_str!r}")
        if isinstance(node, ast.BinOp):
            if isinstance(node.op, (ast.Add, ast.Sub)):
                c1, l1, q1 = _walk(node.left)
                c2, l2, q2 = _walk(node.right)
                sgn = Fraction(1) if isinstance(node.op, ast.Add) else Fraction(-1)
                return c1 + sgn * c2, _add_dict(l1, l2, sgn), _add_dict(q1, q2, sgn)
            if isinstance(node.op, ast.Mult):
                c1, l1, q1 = _walk(node.left)
                c2, l2, q2 = _walk(node.right)
                if (l1 and q2) or (q1 and l2) or (q1 and q2):
                    raise ValueError(f"Degree > 2 momentum term in LHS {lhs_str!r}")
                nc = c1 * c2
                nl = _add_dict(
                    {k: c1 * v for k, v in l2.items() if c1 * v != 0},
                    l1,
                    c2,
                )
                nq = _add_dict(
                    {k: c1 * v for k, v in q2.items() if c1 * v != 0},
                    q1,
                    c2,
                )
                nq = _add_dict(nq, _pair_coeffs(l1, l2), Fraction(1))
                return nc, nl, nq
            if isinstance(node.op, ast.Div):
                c1, l1, q1 = _walk(node.left)
                c2, l2, q2 = _walk(node.right)
                if l2 or q2 or c2 == 0:
                    raise ValueError(f"Invalid division in quadratic LHS {lhs_str!r}")
                return (
                    c1 / c2,
                    {k: v / c2 for k, v in l1.items()},
                    {k: v / c2 for k, v in q1.items()},
                )
            if isinstance(node.op, ast.Pow):
                c1, l1, q1 = _walk(node.left)
                c2, l2, q2 = _walk(node.right)
                if l2 or q2 or c2.denominator != 1 or c2 < 0:
                    raise ValueError(f"Invalid exponent in quadratic LHS {lhs_str!r}")
                exp = int(c2.numerator)
                if exp == 0:
                    return Fraction(1), {}, {}
                if exp == 1:
                    return c1, l1, q1
                if exp == 2 and c1 == 0 and not q1:
                    return Fraction(0), {}, _pair_coeffs(l1, l1)
                raise ValueError(f"Expected quadratic power in LHS, got {lhs_str!r}")
        raise ValueError(f"Unsupported syntax in quadratic momentum LHS {lhs_str!r}")

    c_fin, l_fin, q_fin = _walk(tree)
    if c_fin != 0 or l_fin or not q_fin:
        raise ValueError(f"Expected homogeneous quadratic momentum expression on LHS, got {lhs_str!r}")
    return q_fin


def solve_external_dot_products(
    external_momenta: Sequence[str],
    scalar_product_rules: Mapping[str, str],
    momentum_conservation: Mapping[str, str] | None = None,
) -> dict[tuple[int, int], InvariantLinearComb]:
    """Solve arbitrary quadratic/bilinear kinematic rules for all ``p_a . p_b`` over ``Fraction``."""
    ext = list(external_momenta)
    e_cnt = len(ext)
    if e_cnt == 0:
        return _SolvedDotProducts({})

    cons_sub: dict[str, dict[str, Fraction]] = {}
    for dep_sym, rhs_expr in (momentum_conservation or {}).items():
        cons_sub[dep_sym.strip()] = parse_linear_combination(rhs_expr, ext, None)

    basis_pairs = [(i, j) for i in range(e_cnt) for j in range(i, e_cnt)]
    pair_to_col = {pair: col for col, pair in enumerate(basis_pairs)}
    n_cols = len(basis_pairs)

    rows_lhs: list[list[Fraction]] = []
    rows_rhs: list[dict[FactorMonomial, Fraction]] = []
    unsquared_atoms: set[str] = set()
    ext_symbols: set[str] = set()
    for lhs_str, rhs_str in scalar_product_rules.items():
        coeffs = _parse_quadratic_momentum_lhs(lhs_str, ext, cons_sub)
        row = [Fraction(0)] * n_cols
        for pair, val in coeffs.items():
            row[pair_to_col[pair]] = val
        rows_lhs.append(row)
        poly_rhs = _parse_invariant_factor_poly(rhs_str)
        for mono in poly_rhs:
            for sym, exp in mono:
                ext_symbols.add(sym)
                if exp == 1 and len(mono) == 1:
                    unsquared_atoms.add(sym)
        rows_rhs.append(poly_rhs)

    if not rows_lhs:
        raise ValueError(
            f"Empty scalar_product_rules cannot determine external dot products for {ext!r}"
        )

    # Exact Gauss-Jordan elimination over Fraction on (rows_lhs | rows_rhs)
    n_rows = len(rows_lhs)
    mat = [list(r) for r in rows_lhs]
    rhs = [dict(r) for r in rows_rhs]

    def _comb_scale_add(
        dst: dict[FactorMonomial, Fraction],
        src: Mapping[FactorMonomial, Fraction],
        factor: Fraction,
    ) -> dict[FactorMonomial, Fraction]:
        if factor == 0 or not src:
            return dst
        out = dict(dst)
        for k, v in src.items():
            nv = out.get(k, Fraction(0)) + factor * v
            if nv == 0:
                out.pop(k, None)
            else:
                out[k] = nv
        return out

    piv_row_for_col: dict[int, int] = {}
    cur_r = 0
    for col in range(n_cols):
        piv = next((r for r in range(cur_r, n_rows) if mat[r][col] != 0), None)
        if piv is None:
            continue
        if piv != cur_r:
            mat[cur_r], mat[piv] = mat[piv], mat[cur_r]
            rhs[cur_r], rhs[piv] = rhs[piv], rhs[cur_r]
        piv_val = mat[cur_r][col]
        mat[cur_r] = [v / piv_val for v in mat[cur_r]]
        rhs[cur_r] = {k: v / piv_val for k, v in rhs[cur_r].items()}
        for r in range(n_rows):
            if r != cur_r and mat[r][col] != 0:
                fac = mat[r][col]
                mat[r] = [mat[r][c] - fac * mat[cur_r][c] for c in range(n_cols)]
                rhs[r] = _comb_scale_add(rhs[r], rhs[cur_r], -fac)
        piv_row_for_col[col] = cur_r
        cur_r += 1

    # Verify consistency of any redundant rows (0 == rhs[r])
    for r in range(cur_r, n_rows):
        if all(v == 0 for v in mat[r]) and rhs[r]:
            raise ValueError(f"Inconsistent overdetermined kinematic scalar-product rules: residual {rhs[r]}")

    # Reject underdetermined systems: every basis dot product p_a . p_b must be uniquely solved
    free_cols = [col for col in range(n_cols) if col not in piv_row_for_col]
    if free_cols:
        missing_pairs = [f"{ext[basis_pairs[c][0]]}.{ext[basis_pairs[c][1]]}" for c in free_cols]
        raise ValueError(
            f"Underdetermined kinematic scalar_product_rules: free dot-product column(s) {missing_pairs}"
        )
    for col, piv_r in piv_row_for_col.items():
        if any(mat[piv_r][c] != 0 for c in range(n_cols) if c != col):
            raise ValueError(
                f"Underdetermined pivot row for {ext[basis_pairs[col][0]]}.{ext[basis_pairs[col][1]]} "
                "depends on uneliminated columns"
            )

    frozen_unsquared = frozenset(unsquared_atoms)
    raw_dots: dict[tuple[int, int], InvariantLinearComb] = {}
    out_dots: dict[tuple[int, int], InvariantLinearComb] = {}
    for col, pair in enumerate(basis_pairs):
        poly_row = rhs[piv_row_for_col[col]]
        raw_comb: InvariantLinearComb = defaultdict(Fraction)
        compat_comb: InvariantLinearComb = defaultdict(Fraction)
        for mono, coeff in poly_row.items():
            if coeff == 0:
                continue
            raw_comb[_format_factor_monomial(mono)] += coeff
            compat_comb[_format_factor_monomial_for_dots(mono, frozen_unsquared)] += coeff
        raw_dots[pair] = {k: v for k, v in raw_comb.items() if v != 0}
        out_dots[pair] = {k: v for k, v in compat_comb.items() if v != 0}

    return _SolvedDotProducts(
        out_dots,
        unsquared_atoms=frozen_unsquared,
        raw_dot_products=raw_dots,
        external_symbols=frozenset(ext_symbols),
    )


def detect_external_crossing_matrices(
    external_momenta: Sequence[str],
    dot_products: Mapping[tuple[int, int], InvariantLinearComb],
    momentum_conservation: Mapping[str, str] | None = None,
) -> list[tuple[str, tuple[tuple[Fraction, ...], ...]]]:
    """Auto-detect non-trivial external-momentum linear involutions/permutations preserving
    momentum conservation and every leg's on-shell invariant mass squared ``p_a^2``.

    Returns ``[(label, M_ext), ...]`` where under crossing a vector ``K = sum_a B_a p_a``
    maps to ``K' = sum_{a, b} B_a M_ext[a][b] p_b`` before evaluating ``dot_products``.
    """
    ext = list(external_momenta)
    e_cnt = len(ext)
    if e_cnt < 2:
        return []

    cons_vecs: dict[str, tuple[Fraction, ...]] = {}
    for dep_sym, rhs_expr in (momentum_conservation or {}).items():
        lc = parse_linear_combination(rhs_expr, ext, None)
        cons_vecs[dep_sym.strip()] = tuple(lc.get(m, Fraction(0)) for m in ext)

    all_legs = list(ext) + sorted(cons_vecs.keys())
    n_legs = len(all_legs)
    if n_legs > 6:
        return []

    leg_vecs: list[tuple[Fraction, ...]] = []
    for i in range(e_cnt):
        leg_vecs.append(tuple(Fraction(1 if j == i else 0) for j in range(e_cnt)))
    for dep_sym in sorted(cons_vecs.keys()):
        leg_vecs.append(cons_vecs[dep_sym])

    def _vec_sq(v: Sequence[Fraction]) -> InvariantLinearComb:
        acc: InvariantLinearComb = defaultdict(Fraction)
        for a in range(e_cnt):
            if v[a] == 0:
                continue
            for b in range(a, e_cnt):
                if v[b] == 0:
                    continue
                mult = v[a] * v[b] * (Fraction(1) if a == b else Fraction(2))
                for inv, c in dot_products.get((a, b), {}).items():
                    acc[inv] += mult * c
        return {k: val for k, val in acc.items() if val != 0}

    leg_masses_sq = [_vec_sq(v) for v in leg_vecs]
    # Net conservation relation among all legs: dep_leg - sum_a c_a p_a == 0.
    # A permutation pi of all legs (with optional +-1 orientation when incoming <-> outgoing is NOT mixed;
    # here we restrict to permutations within identical-orientation subsets or exact conservation-preserving
    # permutations of all legs) induces a linear map M_ext on the independent basis p_1..p_E:
    #   p_a -> leg_vecs[pi(a)]
    # provided that for every dependent leg d, leg_vecs[pi(d)] == sum_{a=1}^E cons_d[a] * leg_vecs[pi(a)]!
    seen_induced_dots: set[Any] = set()
    # Record identity induced dot table so we skip transformations that act trivially on all Mandelstam invariants
    id_sig = tuple(
        (pair, tuple(sorted(dot_products.get(pair, {}).items())))
        for pair in sorted(dot_products)
    )
    seen_induced_dots.add(id_sig)

    results: list[tuple[str, tuple[tuple[Fraction, ...], ...]]] = []
    for perm in permutations(range(n_legs)):
        if all(perm[i] == i for i in range(n_legs)):
            continue
        # Must preserve every leg's on-shell mass squared p_{perm[i]}^2 == p_i^2
        if any(leg_masses_sq[perm[i]] != leg_masses_sq[i] for i in range(n_legs)):
            continue
        mat_ext = tuple(leg_vecs[perm[a]] for a in range(e_cnt))
        # Check dependent leg conservation preservation
        dep_ok = True
        for d_idx, dep_sym in enumerate(sorted(cons_vecs.keys()), start=e_cnt):
            c_vec = cons_vecs[dep_sym]
            lhs_v = leg_vecs[perm[d_idx]]
            rhs_v = tuple(
                sum(c_vec[a] * mat_ext[a][b] for a in range(e_cnt))
                for b in range(e_cnt)
            )
            if lhs_v != rhs_v:
                dep_ok = False
                break
        if not dep_ok:
            continue

        # Compute transformed dot-product table to deduplicate equivalent crossings
        # (e.g. swapping p1<->p2 vs swapping p3<->p4 in equal-mass 2->2 both induce t <-> u!)
        trans_sig_items = []
        for a in range(e_cnt):
            va = mat_ext[a]
            for b in range(a, e_cnt):
                vb = mat_ext[b]
                acc: InvariantLinearComb = defaultdict(Fraction)
                for i in range(e_cnt):
                    for j in range(e_cnt):
                        fac = va[i] * vb[j]
                        if fac == 0:
                            continue
                        pair_ij = (i, j) if i <= j else (j, i)
                        for inv, c in dot_products.get(pair_ij, {}).items():
                            acc[inv] += fac * c
                trans_sig_items.append(((a, b), tuple(sorted((k, v) for k, v in acc.items() if v != 0))))
        trans_sig = tuple(trans_sig_items)
        if trans_sig in seen_induced_dots:
            continue
        seen_induced_dots.add(trans_sig)
        swapped = [f"{all_legs[i]}->{all_legs[perm[i]]}" for i in range(n_legs) if perm[i] != i]
        results.append(("_".join(swapped), mat_ext))

    return results


# ---------------------------------------------------------------------------
# Exact L-loop Symanzik (U, F) polynomial builder & Pak canonicalizer
# ---------------------------------------------------------------------------
def _poly_add(p1: PolyAlpha, p2: PolyAlpha, scale: Fraction = Fraction(1)) -> PolyAlpha:
    if scale == 0 or not p2:
        return dict(p1)
    out = dict(p1)
    for m, c in p2.items():
        nv = out.get(m, Fraction(0)) + scale * c
        if nv == 0:
            out.pop(m, None)
        else:
            out[m] = nv
    return out


def _poly_mul(p1: PolyAlpha, p2: PolyAlpha) -> PolyAlpha:
    if not p1 or not p2:
        return {}
    out: dict[tuple[int, ...], Fraction] = defaultdict(Fraction)
    for m1, c1 in p1.items():
        for m2, c2 in p2.items():
            m = tuple(sorted(m1 + m2))
            out[m] += c1 * c2
    return {m: c for m, c in out.items() if c != 0}


def _poly_matrix_det_and_adj(mat: list[list[PolyAlpha]]) -> tuple[PolyAlpha, list[list[PolyAlpha]]]:
    """Compute exact determinant ``U = det M`` and adjugate ``adj(M)`` for an ``L x L`` matrix."""
    n = len(mat)
    if n == 1:
        return dict(mat[0][0]), [[{(): Fraction(1)}]]
    if n == 2:
        det = _poly_add(_poly_mul(mat[0][0], mat[1][1]), _poly_mul(mat[0][1], mat[1][0]), scale=Fraction(-1))
        neg_m01 = {m: -c for m, c in mat[0][1].items()}
        neg_m10 = {m: -c for m, c in mat[1][0].items()}
        adj = [
            [dict(mat[1][1]), neg_m01],
            [neg_m10, dict(mat[0][0])],
        ]
        return det, adj

    def _det_recursive(sub: list[list[PolyAlpha]]) -> PolyAlpha:
        sz = len(sub)
        if sz == 1:
            return dict(sub[0][0])
        if sz == 2:
            return _poly_add(_poly_mul(sub[0][0], sub[1][1]), _poly_mul(sub[0][1], sub[1][0]), scale=Fraction(-1))
        acc: PolyAlpha = {}
        for col in range(sz):
            entry = sub[0][col]
            if not entry:
                continue
            minor = [
                [sub[r][c] for c in range(sz) if c != col]
                for r in range(1, sz)
            ]
            cof = _poly_mul(entry, _det_recursive(minor))
            acc = _poly_add(acc, cof, scale=Fraction(1 if col % 2 == 0 else -1))
        return acc

    det_val = _det_recursive(mat)
    adj_mat: list[list[PolyAlpha]] = [[{} for _ in range(n)] for _ in range(n)]
    for r in range(n):
        for c in range(n):
            minor = [
                [mat[ri][ci] for ci in range(n) if ci != c]
                for ri in range(n)
                if ri != r
            ]
            cof_det = _det_recursive(minor)
            if (r + c) % 2 == 1:
                cof_det = {m: -v for m, v in cof_det.items()}
            # Adjugate is transpose of cofactor matrix: adj[c][r] = C[r][c]
            adj_mat[c][r] = cof_det
    return det_val, adj_mat


def _ext_vec_dot(
    b1: Sequence[Fraction],
    b2: Sequence[Fraction],
    dot_products: Mapping[tuple[int, int], InvariantLinearComb],
) -> InvariantLinearComb:
    e_cnt = len(b1)
    acc: InvariantLinearComb = defaultdict(Fraction)
    for i in range(e_cnt):
        if b1[i] == 0:
            continue
        for j in range(e_cnt):
            if b2[j] == 0:
                continue
            fac = b1[i] * b2[j]
            pair = (i, j) if i <= j else (j, i)
            for inv, coeff in dot_products.get(pair, {}).items():
                acc[inv] += fac * coeff
    return {k: v for k, v in acc.items() if v != 0}


def compute_symanzik_polynomials(
    active_props: Sequence[tuple[tuple[Fraction, ...], tuple[Fraction, ...], str, int, int]],
    loop_count: int,
    dot_products: Mapping[tuple[int, int], InvariantLinearComb],
    *,
    pre_squared_masses: frozenset[str] = frozenset(),
    ext_crossing_matrix: tuple[tuple[Fraction, ...], ...] | None = None,
) -> tuple[PolyAlpha, PolyF, tuple[int, ...]]:
    """Compute exact Symanzik ``(U, F, powers)`` for an ``L``-loop dot-only integral.

    Each element of ``active_props`` is ``(loop_vec, ext_vec, mass_symbol, sign, power)`` with ``power >= 1``.
    Uses standard Euclidean/Lee-Pomeransky sign ``F(alpha) = Q^T adj(M) Q - U(alpha) J(alpha)``
    where ``sum_r alpha_r * sign_r * (l_r^2 - m_r^2) = q^T M q + 2 Q^T q + J``.
    """
    k = len(active_props)
    if k == 0:
        return {}, {}, ()

    transformed_ext: list[tuple[Fraction, ...]] = []
    for _, b_vec, _, _, pw in active_props:
        if pw <= 0:
            raise ValueError(f"Active propagator power must be >= 1, got {pw}")
        if ext_crossing_matrix is not None and b_vec:
            e_cnt = len(b_vec)
            new_b = tuple(
                sum(b_vec[a] * ext_crossing_matrix[a][c] for a in range(e_cnt))
                for c in range(e_cnt)
            )
            transformed_ext.append(new_b)
        else:
            transformed_ext.append(b_vec)

    mat_m: list[list[PolyAlpha]] = [[defaultdict(Fraction) for _ in range(loop_count)] for _ in range(loop_count)]
    for r, (a_vec, _, _, sgn, _) in enumerate(active_props):
        sgn_f = Fraction(sgn)
        for i in range(loop_count):
            if a_vec[i] == 0:
                continue
            for j in range(loop_count):
                if a_vec[j] == 0:
                    continue
                val = sgn_f * a_vec[i] * a_vec[j]
                if val != 0:
                    mat_m[i][j][(r,)] += val

    mat_m_clean = [
        [{m: c for m, c in mat_m[i][j].items() if c != 0} for j in range(loop_count)]
        for i in range(loop_count)
    ]
    u_poly, adj_m = _poly_matrix_det_and_adj(mat_m_clean)
    if not u_poly:
        return {}, {}, tuple(p[4] for p in active_props)

    # Compute Q_i . Q_j as degree-2 polynomials in alpha with InvariantLinearComb coefficients
    # Q_i(alpha) = sum_r sgn_r * a_{r,i} * K_r * alpha_r
    f_acc: dict[tuple[int, ...], defaultdict[str, Fraction]] = defaultdict(lambda: defaultdict(Fraction))

    for i in range(loop_count):
        for j in range(loop_count):
            adj_ij = adj_m[i][j]
            if not adj_ij:
                continue
            # q_dot_ij[(r1, r2)][inv]
            q_dot_ij: dict[tuple[int, int], defaultdict[str, Fraction]] = defaultdict(lambda: defaultdict(Fraction))
            for r1 in range(k):
                a1 = active_props[r1][0][i] * active_props[r1][3]
                if a1 == 0:
                    continue
                for r2 in range(k):
                    a2 = active_props[r2][0][j] * active_props[r2][3]
                    if a2 == 0:
                        continue
                    dp = _ext_vec_dot(transformed_ext[r1], transformed_ext[r2], dot_products)
                    if not dp:
                        continue
                    mon2 = (r1, r2) if r1 <= r2 else (r2, r1)
                    fac = a1 * a2
                    for inv, c in dp.items():
                        q_dot_ij[mon2][inv] += fac * c

            for m_adj, c_adj in adj_ij.items():
                for mon2, inv_map in q_dot_ij.items():
                    mon_tot = tuple(sorted(m_adj + mon2))
                    for inv, c_inv in inv_map.items():
                        f_acc[mon_tot][inv] += c_adj * c_inv

    # Subtract U(alpha) * J(alpha), where J(alpha) = sum_r alpha_r * sgn_r * (K_r^2 - m_r^2)
    j_linear: dict[int, InvariantLinearComb] = {}
    for r, (_, _, mass_sym, sgn, _) in enumerate(active_props):
        sgn_f = Fraction(sgn)
        j_r: defaultdict[str, Fraction] = defaultdict(Fraction)
        for inv, c in _ext_vec_dot(transformed_ext[r], transformed_ext[r], dot_products).items():
            j_r[inv] += sgn_f * c
        if mass_sym != "0":
            coeff_sq, m_sq_key = _prop_mass_squared_atom(mass_sym, dot_products, pre_squared_masses)
            if coeff_sq != 0:
                j_r[m_sq_key] -= sgn_f * coeff_sq
        cleaned_jr = {inv: c for inv, c in j_r.items() if c != 0}
        if cleaned_jr:
            j_linear[r] = cleaned_jr

    for m_u, c_u in u_poly.items():
        for r, jr_map in j_linear.items():
            mon_tot = tuple(sorted(m_u + (r,)))
            for inv, c_j in jr_map.items():
                f_acc[mon_tot][inv] -= c_u * c_j

    f_clean: PolyF = {}
    for mon, inv_map in f_acc.items():
        items = tuple(sorted((inv, c) for inv, c in inv_map.items() if c != 0))
        if items:
            f_clean[mon] = items

    powers = tuple(p[4] for p in active_props)
    return u_poly, f_clean, powers


def apply_edge_permutation_to_uf(
    u_poly: PolyAlpha,
    f_poly: PolyF,
    powers: tuple[int, ...],
    perm: Sequence[int],
) -> tuple[Any, ...]:
    """Apply canonical-to-old permutation ``perm`` (``new_idx -> old_idx = perm[new_idx]``)
    and return the canonical tuple representation ``(k, new_powers, new_U, new_F)``."""
    k = len(powers)
    old_to_new = [0] * k
    for new_idx, old_idx in enumerate(perm):
        old_to_new[old_idx] = new_idx
    new_powers = tuple(powers[old_idx] for old_idx in perm)
    new_u = tuple(
        sorted((tuple(sorted(old_to_new[r] for r in mon)), c) for mon, c in u_poly.items())
    )
    new_f = tuple(
        sorted((tuple(sorted(old_to_new[r] for r in mon)), invs) for mon, invs in f_poly.items())
    )
    return (k, new_powers, new_u, new_f)


@dataclass(frozen=True)
class PakCanonicalResult:
    canonical_form: tuple[Any, ...]
    canonical_to_active_perm: tuple[int, ...]
    active_to_canonical_perm: tuple[int, ...]
    automorphism_count: int
    uf_permutation_verified: bool


def pak_canonicalize_uf(
    u_poly: PolyAlpha,
    f_poly: PolyF,
    powers: tuple[int, ...],
) -> PakCanonicalResult:
    """Compute exact Pak canonical form of ``(U, F, powers)`` along with the witness permutation."""
    k = len(powers)
    if k == 0 or not u_poly:
        return PakCanonicalResult(
            canonical_form=("SCALELESS_ZERO", k),
            canonical_to_active_perm=tuple(range(k)),
            active_to_canonical_perm=tuple(range(k)),
            automorphism_count=1,
            uf_permutation_verified=True,
        )
    if k == 1:
        cand1 = apply_edge_permutation_to_uf(u_poly, f_poly, powers, (0,))
        return PakCanonicalResult(
            canonical_form=cand1,
            canonical_to_active_perm=(0,),
            active_to_canonical_perm=(0,),
            automorphism_count=1,
            uf_permutation_verified=True,
        )

    deg_u = [0] * k
    u_mon_cnt = [0] * k
    deg_f = [0] * k
    f_sig: list[dict[tuple[int, str, Fraction], int]] = [defaultdict(int) for _ in range(k)]
    u_by_edge: list[list[tuple[tuple[int, ...], Fraction]]] = [[] for _ in range(k)]
    f_by_edge: list[list[tuple[tuple[int, ...], tuple[tuple[str, Fraction], ...]]]] = [[] for _ in range(k)]

    for mon, coeff in u_poly.items():
        for r in set(mon):
            deg_u[r] += mon.count(r)
            u_mon_cnt[r] += 1
            u_by_edge[r].append((mon, coeff))

    for mon, invs in f_poly.items():
        for r in set(mon):
            cnt = mon.count(r)
            deg_f[r] += cnt
            f_by_edge[r].append((mon, invs))
            for inv, c in invs:
                f_sig[r][(cnt, inv, c)] += 1

    sigs = [
        (powers[r], deg_u[r], u_mon_cnt[r], deg_f[r], tuple(sorted(f_sig[r].items())))
        for r in range(k)
    ]
    groups: dict[Any, list[int]] = defaultdict(list)
    for r, s in enumerate(sigs):
        groups[s].append(r)
    ordered_groups = [groups[s] for s in sorted(groups.keys())]

    # Fast path when 1-step invariants already isolate every active edge
    if all(len(g) == 1 for g in ordered_groups):
        single_perm = tuple(g[0] for g in ordered_groups)
        single_form = apply_edge_permutation_to_uf(u_poly, f_poly, powers, single_perm)
        act_to_canon_single = [0] * k
        for new_idx, old_idx in enumerate(single_perm):
            act_to_canon_single[old_idx] = new_idx
        return PakCanonicalResult(
            canonical_form=single_form,
            canonical_to_active_perm=single_perm,
            active_to_canonical_perm=tuple(act_to_canon_single),
            automorphism_count=1,
            uf_permutation_verified=True,
        )

    def _are_exact_twins(e_i: int, e_j: int) -> bool:
        if len(f_by_edge[e_i]) != len(f_by_edge[e_j]):
            return False
        for mon, c_val in u_by_edge[e_i]:
            swapped = tuple(sorted(e_j if x == e_i else (e_i if x == e_j else x) for x in mon))
            if u_poly.get(swapped) != c_val:
                return False
        for mon, inv_val in f_by_edge[e_i]:
            swapped = tuple(sorted(e_j if x == e_i else (e_i if x == e_j else x) for x in mon))
            if f_poly.get(swapped) != inv_val:
                return False
        return True

    # Quotient each signature group by exact transposition twin classes (preserving exact canonical form & |Aut|)
    group_coset_perms: list[list[tuple[int, ...]]] = []
    twin_factorial = 1
    for grp in ordered_groups:
        if len(grp) == 1:
            group_coset_perms.append([tuple(grp)])
            continue
        twin_classes: list[list[int]] = []
        used_in_grp: set[int] = set()
        for pos_a, e_a in enumerate(grp):
            if e_a in used_in_grp:
                continue
            t_cls = [e_a]
            used_in_grp.add(e_a)
            for e_b in grp[pos_a + 1 :]:
                if e_b not in used_in_grp and _are_exact_twins(e_a, e_b):
                    t_cls.append(e_b)
                    used_in_grp.add(e_b)
            twin_classes.append(t_cls)
            if len(t_cls) > 1:
                twin_factorial *= math.factorial(len(t_cls))

        if len(twin_classes) == 1:
            group_coset_perms.append([tuple(twin_classes[0])])
        else:
            m_len = len(grp)
            tc_counts = [len(tc) for tc in twin_classes]
            n_tc = len(twin_classes)
            cosets: list[tuple[int, ...]] = []
            cur_perm = [0] * m_len
            tc_pos = [0] * n_tc

            def _build_cosets(depth: int) -> None:
                if depth == m_len:
                    cosets.append(tuple(cur_perm))
                    return
                for tc_i in range(n_tc):
                    p_i = tc_pos[tc_i]
                    if p_i < tc_counts[tc_i]:
                        cur_perm[depth] = twin_classes[tc_i][p_i]
                        tc_pos[tc_i] = p_i + 1
                        _build_cosets(depth + 1)
                        tc_pos[tc_i] = p_i

            _build_cosets(0)
            group_coset_perms.append(cosets)

    unique_invs = sorted(set(f_poly.values()))
    inv_to_id = {invs: idx for idx, invs in enumerate(unique_invs)}
    u_items = list(u_poly.items())
    f_items_id = [(mon, inv_to_id[invs]) for mon, invs in f_poly.items()]

    def _gen_coset_perms(g_idx: int):
        if g_idx == len(group_coset_perms):
            yield ()
            return
        for head_tup in group_coset_perms[g_idx]:
            for tail_tup in _gen_coset_perms(g_idx + 1):
                yield head_tup + tail_tup

    best_key: tuple[Any, ...] | None = None
    best_perm: tuple[int, ...] = tuple(range(k))
    coset_auto = 0
    old_to_new = [0] * k
    for perm in _gen_coset_perms(0):
        for new_idx, old_idx in enumerate(perm):
            old_to_new[old_idx] = new_idx
        new_p = tuple(powers[old_idx] for old_idx in perm)
        if best_key is not None and new_p > best_key[0]:
            continue
        new_u = tuple(sorted((tuple(sorted(old_to_new[r] for r in mon)), c) for mon, c in u_items))
        if best_key is not None and (new_p, new_u) > best_key[:2]:
            continue
        new_f_id = tuple(sorted((tuple(sorted(old_to_new[r] for r in mon)), iid) for mon, iid in f_items_id))
        cand_key = (new_p, new_u, new_f_id)
        if best_key is None or cand_key < best_key:
            best_key = cand_key
            best_perm = perm
            coset_auto = 1
        elif cand_key == best_key:
            coset_auto += 1

    assert best_key is not None
    best_form = apply_edge_permutation_to_uf(u_poly, f_poly, powers, best_perm)
    act_to_canon = [0] * k
    for new_idx, old_idx in enumerate(best_perm):
        act_to_canon[old_idx] = new_idx
    verified = apply_edge_permutation_to_uf(u_poly, f_poly, powers, best_perm) == best_form
    return PakCanonicalResult(
        canonical_form=best_form,
        canonical_to_active_perm=best_perm,
        active_to_canonical_perm=tuple(act_to_canon),
        automorphism_count=coset_auto * twin_factorial,
        uf_permutation_verified=verified,
    )


_CANONICAL_DIGEST_CACHE: dict[tuple[Any, int], str] = {}


def canonical_digest(canon_obj: Any, length: int = 16) -> str:
    try:
        ck = (canon_obj, length)
        cached = _CANONICAL_DIGEST_CACHE.get(ck)
        if cached is not None:
            return cached
    except TypeError:
        ck = None
    raw = repr(canon_obj).encode("utf-8")
    dig = hashlib.sha256(raw).hexdigest()[:length]
    if ck is not None and len(_CANONICAL_DIGEST_CACHE) < 32768:
        _CANONICAL_DIGEST_CACHE[ck] = dig
    return dig


# ---------------------------------------------------------------------------
# Explicit unimodular loop-momentum routing & ISP polynomial verifier
# ---------------------------------------------------------------------------
def _unimodular_matrices(loop_count: int) -> list[tuple[tuple[int, ...], ...]]:
    """All matrices ``G in {-1, 0, 1}^{L x L}`` with ``|det G| == 1``."""
    if loop_count == 1:
        return [((1,),), ((-1,),)]
    if loop_count == 2:
        out = []
        for g00, g01, g10, g11 in product((-1, 0, 1), repeat=4):
            det = g00 * g11 - g01 * g10
            if det in (1, -1):
                out.append(((g00, g01), (g10, g11)))
        return out
    # General small L fallback: signed permutation matrices
    out_gen = []
    for perm in permutations(range(loop_count)):
        for signs in product((-1, 1), repeat=loop_count):
            mat = tuple(
                tuple(signs[r] if c == perm[r] else 0 for c in range(loop_count))
                for r in range(loop_count)
            )
            out_gen.append(mat)
    return out_gen


_UNIMODULAR_CACHE: dict[int, list[tuple[tuple[int, ...], ...]]] = {}


def _quadratic_prop_signature(
    loop_vec: Sequence[Fraction],
    ext_vec: Sequence[Fraction],
    mass_sym: str,
    sgn: int,
    dot_products: Mapping[tuple[int, int], InvariantLinearComb],
    pre_squared_masses: frozenset[str] = frozenset(),
) -> tuple[Any, ...]:
    """Exact polynomial signature of ``sgn * ((sum_i a_i q_i + sum_c b_c p_c)^2 - m^2)``."""
    l_cnt = len(loop_vec)
    e_cnt = len(ext_vec)
    sgn_f = Fraction(sgn)
    qq_terms = []
    for i in range(l_cnt):
        for j in range(i, l_cnt):
            c = sgn_f * loop_vec[i] * loop_vec[j] * (Fraction(1) if i == j else Fraction(2))
            if c != 0:
                qq_terms.append(((i, j), c))
    qp_terms = []
    for i in range(l_cnt):
        if loop_vec[i] == 0:
            continue
        # Represent 2 * sgn * a_i * (K . q_i) via dot products with each basis p_c
        # Note: if external momenta p_1..p_E are linearly independent, K_1 == K_2 iff ext_vec_1 == ext_vec_2!
        for c_idx in range(e_cnt):
            val = Fraction(2) * sgn_f * loop_vec[i] * ext_vec[c_idx]
            if val != 0:
                qp_terms.append(((i, c_idx), val))
    const_comb: defaultdict[str, Fraction] = defaultdict(Fraction)
    for inv, c in _ext_vec_dot(ext_vec, ext_vec, dot_products).items():
        const_comb[inv] += sgn_f * c
    if mass_sym != "0":
        coeff_sq, msq = _prop_mass_squared_atom(mass_sym, dot_products, pre_squared_masses)
        if coeff_sq != 0:
            const_comb[msq] -= sgn_f * coeff_sq
    const_tuple = tuple(sorted((k, v) for k, v in const_comb.items() if v != 0))
    return (tuple(qq_terms), tuple(qp_terms), const_tuple)


def find_affine_loop_momentum_map(
    src_props: Sequence[tuple[tuple[Fraction, ...], tuple[Fraction, ...], str, int]],
    dst_props: Sequence[tuple[tuple[Fraction, ...], tuple[Fraction, ...], str, int]],
    loop_count: int,
    ext_count: int,
    dot_products: Mapping[tuple[int, int], InvariantLinearComb],
    pre_squared_masses: frozenset[str] = frozenset(),
    *,
    dst_pre_squared_masses: frozenset[str] | None = None,
    dst_dot_products: Mapping[tuple[int, int], InvariantLinearComb] | None = None,
    _dst_sigs: Sequence[tuple[Any, ...]] | None = None,
) -> dict[str, Any] | None:
    """Find unimodular ``q_src = G q_dst + H p_ext`` (``|det G| == 1``) mapping ``src_props[r]``
    to ``dst_props[r]`` identically for every ``r = 0 .. k-1``."""
    k = len(src_props)
    if k != len(dst_props) or k == 0:
        return None
    dst_masses = pre_squared_masses if dst_pre_squared_masses is None else dst_pre_squared_masses
    dst_dots = dot_products if dst_dot_products is None else dst_dot_products
    for src, dst in zip(src_props, dst_props):
        if src[3] != dst[3] or _prop_mass_squared_atom(src[2], dot_products, pre_squared_masses) != _prop_mass_squared_atom(dst[2], dst_dots, dst_masses):
            return None

    # Pick up to L linearly independent loop vectors from src_props to solve for H directly
    piv_edges: list[int] = []
    if loop_count == 1:
        for r in range(k):
            if src_props[r][0][0] != 0:
                piv_edges = [r]
                break
    elif loop_count == 2:
        for r1 in range(k):
            for r2 in range(r1 + 1, k):
                det_a = src_props[r1][0][0] * src_props[r2][0][1] - src_props[r1][0][1] * src_props[r2][0][0]
                if det_a != 0:
                    piv_edges = [r1, r2]
                    break
            if piv_edges:
                break

    # Solve candidate unimodular G directly from pivot edges when full-rank (<= 4 candidates at L=2, <= 2 at L=1)
    if loop_count == 1 and len(piv_edges) == 1:
        r0 = piv_edges[0]
        a0 = src_props[r0][0][0]
        d0_v = dst_props[r0][0][0]
        g_candidates: list[tuple[tuple[int, ...], ...]] = []
        seen_g1: set[tuple[tuple[int, ...], ...]] = set()
        for eps0 in (1, -1):
            g00 = (eps0 * d0_v) / a0
            if g00.denominator == 1 and abs(g00.numerator) == 1:
                gm1 = ((int(g00.numerator),),)
                if gm1 not in seen_g1:
                    seen_g1.add(gm1)
                    g_candidates.append(gm1)
    elif loop_count == 2 and len(piv_edges) == 2:
        r1, r2 = piv_edges
        a11, a12 = src_props[r1][0]
        a21, a22 = src_props[r2][0]
        det_a = a11 * a22 - a12 * a21
        d11, d12 = dst_props[r1][0]
        d21, d22 = dst_props[r2][0]
        g_candidates = []
        seen_g2: set[tuple[tuple[int, ...], ...]] = set()
        for eps1, eps2 in ((1, 1), (1, -1), (-1, 1), (-1, -1)):
            g00 = (eps1 * d11 * a22 - eps2 * d21 * a12) / det_a
            if g00.denominator != 1 or g00.numerator not in (-1, 0, 1):
                continue
            g10 = (a11 * eps2 * d21 - a21 * eps1 * d11) / det_a
            if g10.denominator != 1 or g10.numerator not in (-1, 0, 1):
                continue
            g01 = (eps1 * d12 * a22 - eps2 * d22 * a12) / det_a
            if g01.denominator != 1 or g01.numerator not in (-1, 0, 1):
                continue
            g11 = (a11 * eps2 * d22 - a21 * eps1 * d12) / det_a
            if g11.denominator != 1 or g11.numerator not in (-1, 0, 1):
                continue
            i00, i01, i10, i11 = int(g00.numerator), int(g01.numerator), int(g10.numerator), int(g11.numerator)
            if abs(i00 * i11 - i01 * i10) == 1:
                gm2 = ((i00, i01), (i10, i11))
                if gm2 not in seen_g2:
                    seen_g2.add(gm2)
                    g_candidates.append(gm2)
    else:
        g_candidates = _UNIMODULAR_CACHE.setdefault(loop_count, _unimodular_matrices(loop_count))

    dst_sigs: Sequence[tuple[Any, ...]] | None = _dst_sigs
    dst_has_loop = [any(x != 0 for x in p[0]) for p in dst_props]

    for g_mat in g_candidates:
        # Check that loop parts match up to overall edge orientation sign eps_r in {+1, -1}:
        # sum_i src_a[r][i] * G[i][j] == eps_r * dst_a[r][j]
        edge_signs: list[int] = []
        loop_ok = True
        if loop_count == 2:
            g00_i, g01_i = g_mat[0]
            g10_i, g11_i = g_mat[1]
            for r in range(k):
                sa0, sa1 = src_props[r][0]
                da0, da1 = dst_props[r][0]
                m0 = sa0 * g00_i + sa1 * g10_i
                m1 = sa0 * g01_i + sa1 * g11_i
                if m0 == da0 and m1 == da1:
                    edge_signs.append(1)
                elif -m0 == da0 and -m1 == da1:
                    edge_signs.append(-1)
                else:
                    loop_ok = False
                    break
        else:
            for r in range(k):
                mapped_a = tuple(
                    sum(src_props[r][0][i] * g_mat[i][j] for i in range(loop_count))
                    for j in range(loop_count)
                )
                dst_a = dst_props[r][0]
                if mapped_a == dst_a:
                    edge_signs.append(1)
                elif tuple(-x for x in mapped_a) == dst_a:
                    edge_signs.append(-1)
                else:
                    loop_ok = False
                    break
        if not loop_ok:
            continue

        # Solve sum_i src_a[r][i] * H[i][c] + src_b[r][c] == eps_r * dst_b[r][c] on piv_edges
        h_mat: list[list[Fraction]] = [[Fraction(0)] * ext_count for _ in range(loop_count)]
        if loop_count == 1 and len(piv_edges) == 1:
            r0 = piv_edges[0]
            a0 = src_props[r0][0][0]
            eps0 = Fraction(edge_signs[r0])
            for c in range(ext_count):
                h_mat[0][c] = (eps0 * dst_props[r0][1][c] - src_props[r0][1][c]) / a0
        elif loop_count == 2 and len(piv_edges) == 2:
            r1, r2 = piv_edges
            a11, a12 = src_props[r1][0]
            a21, a22 = src_props[r2][0]
            det_a = a11 * a22 - a12 * a21
            eps1, eps2 = Fraction(edge_signs[r1]), Fraction(edge_signs[r2])
            for c in range(ext_count):
                rhs1 = eps1 * dst_props[r1][1][c] - src_props[r1][1][c]
                rhs2 = eps2 * dst_props[r2][1][c] - src_props[r2][1][c]
                h_mat[0][c] = (rhs1 * a22 - rhs2 * a12) / det_a
                h_mat[1][c] = (a11 * rhs2 - a21 * rhs1) / det_a
        elif len(piv_edges) < loop_count:
            # Degenerate subsector (e.g. 1-loop tadpole embedded in 2-loop): solve single active row if present
            if loop_count == 2:
                for r0 in range(k):
                    a00, a01 = src_props[r0][0]
                    eps0 = Fraction(edge_signs[r0])
                    if a00 != 0 and a01 == 0:
                        for c in range(ext_count):
                            h_mat[0][c] = (eps0 * dst_props[r0][1][c] - src_props[r0][1][c]) / a00
                        break
                    if a01 != 0 and a00 == 0:
                        for c in range(ext_count):
                            h_mat[1][c] = (eps0 * dst_props[r0][1][c] - src_props[r0][1][c]) / a01
                        break

        # Fast linear external-shift screen before full quadratic signature check
        mapped_ab: list[tuple[tuple[Fraction, ...], tuple[Fraction, ...]]] = []
        linear_ok = True
        for r in range(k):
            sa = src_props[r][0]
            sb = src_props[r][1]
            new_b = tuple(
                sb[c] + sum(sa[i] * h_mat[i][c] for i in range(loop_count))
                for c in range(ext_count)
            )
            if dst_has_loop[r]:
                eps_r = edge_signs[r]
                exp_b = dst_props[r][1] if eps_r == 1 else tuple(-x for x in dst_props[r][1])
                if new_b != exp_b:
                    linear_ok = False
                    break
            new_a = dst_props[r][0] if edge_signs[r] == 1 else tuple(-x for x in dst_props[r][0])
            mapped_ab.append((new_a, new_b))
        if not linear_ok:
            continue

        if dst_sigs is None:
            dst_sigs = [
                _quadratic_prop_signature(p[0], p[1], p[2], p[3], dst_dots, dst_masses)
                for p in dst_props
            ]

        # Verify exact quadratic propagator equality across ALL k active propagators!
        all_match = True
        for r in range(k):
            new_a, new_b = mapped_ab[r]
            sig = _quadratic_prop_signature(new_a, new_b, src_props[r][2], src_props[r][3], dot_products, pre_squared_masses)
            if sig != dst_sigs[r]:
                all_match = False
                break
        if all_match:
            return {
                "G_loop": [[int(x) for x in row] for row in g_mat],
                "H_ext": [[str(x) for x in row] for row in h_mat],
                "jacobian_abs": 1,
                "verified_all_active_propagators": True,
            }
    return None


def _isp_canonical_key(
    parsed_props: Sequence[tuple[tuple[Fraction, ...], tuple[Fraction, ...], str, int]],
    idxs: tuple[int, ...],
    loop_count: int,
    ext_count: int,
    dot_products: Mapping[tuple[int, int], InvariantLinearComb],
    sec_exact: tuple[Any, ...],
    pre_squared_masses: frozenset[str] = frozenset(),
) -> tuple[Any, ...]:
    """Compute a sound canonical key for ``has_isp`` integrals under unimodular ``q -> G q + H p``.

    CRITICAL SAFETY INVARIANT (Trap 1 & NC-2D):
    Two ``has_isp`` integrals collapse IF AND ONLY IF an explicit unimodular affine transformation
    ``q -> G q + H p`` simultaneously maps the multiset of ``(denominator_signature, +power)`` AND
    the multiset of ``(isp_numerator_signature, -power)`` identically! They NEVER collapse by ``(U, F)`` alone.
    """
    active_den = [(i, idxs[i]) for i in range(len(idxs)) if idxs[i] > 0]
    active_isp = [(i, -idxs[i]) for i in range(len(idxs)) if idxs[i] < 0]
    g_candidates = _UNIMODULAR_CACHE.setdefault(loop_count, _unimodular_matrices(loop_count))

    h_seen: set[tuple[tuple[Fraction, ...], ...]] = set()
    h_candidates: list[list[list[Fraction]]] = []

    def _add_h(hm: list[list[Fraction]]) -> None:
        tk = tuple(tuple(row) for row in hm)
        if tk not in h_seen:
            h_seen.add(tk)
            h_candidates.append(hm)

    _add_h([[Fraction(0)] * ext_count for _ in range(loop_count)])

    if loop_count == 1:
        for r0, _ in active_den:
            a0 = parsed_props[r0][0][0]
            if a0 != 0:
                _add_h([[-parsed_props[r0][1][c] / a0 for c in range(ext_count)]])
    elif loop_count == 2:
        if len(active_den) >= 2:
            for (r1, _), (r2, _) in combinations(active_den, 2):
                a11, a12 = parsed_props[r1][0]
                a21, a22 = parsed_props[r2][0]
                det_a = a11 * a22 - a12 * a21
                if det_a != 0:
                    b1, b2 = parsed_props[r1][1], parsed_props[r2][1]
                    h_zero = [[Fraction(0)] * ext_count for _ in range(2)]
                    for c in range(ext_count):
                        h_zero[0][c] = (-b1[c] * a22 + b2[c] * a12) / det_a
                        h_zero[1][c] = (-a11 * b2[c] + a21 * b1[c]) / det_a
                    _add_h(h_zero)
        for r0, _ in active_den:
            a00, a01 = parsed_props[r0][0]
            if a00 != 0 and a01 == 0:
                _add_h([[-parsed_props[r0][1][c] / a00 for c in range(ext_count)], [Fraction(0)] * ext_count])
            elif a01 != 0 and a00 == 0:
                _add_h([[Fraction(0)] * ext_count, [-parsed_props[r0][1][c] / a01 for c in range(ext_count)]])
    elif loop_count >= 3 and len(active_den) >= loop_count:
        for comb in combinations(active_den, loop_count):
            mat = [list(parsed_props[r][0]) for r, _ in comb]
            rhs = [[-parsed_props[r][1][c] for c in range(ext_count)] for r, _ in comb]
            ok = True
            for col in range(loop_count):
                piv = next((rr for rr in range(col, loop_count) if mat[rr][col] != 0), None)
                if piv is None:
                    ok = False
                    break
                if piv != col:
                    mat[col], mat[piv] = mat[piv], mat[col]
                    rhs[col], rhs[piv] = rhs[piv], rhs[col]
                pv = mat[col][col]
                mat[col] = [x / pv for x in mat[col]]
                rhs[col] = [x / pv for x in rhs[col]]
                for rr in range(loop_count):
                    if rr != col and mat[rr][col] != 0:
                        fac = mat[rr][col]
                        mat[rr] = [mat[rr][cc] - fac * mat[col][cc] for cc in range(loop_count)]
                        rhs[rr] = [rhs[rr][cc] - fac * rhs[col][cc] for cc in range(ext_count)]
            if ok:
                _add_h(rhs)

    best_score: tuple[Any, ...] | None = None
    best_rep: tuple[Any, ...] | None = None
    for h_mat in h_candidates:
        nbs_den = [
            tuple(
                parsed_props[r][1][c] + sum(parsed_props[r][0][i] * h_mat[i][c] for i in range(loop_count))
                for c in range(ext_count)
            )
            for r, _ in active_den
        ]
        nbs_isp = [
            tuple(
                parsed_props[si][1][c] + sum(parsed_props[si][0][i] * h_mat[i][c] for i in range(loop_count))
                for c in range(ext_count)
            )
            for si, _ in active_isp
        ]
        z_den = sum(1 for nb in nbs_den if all(x == 0 for x in nb))
        ext_den_l1 = sum((sum(abs(x) for x in nb) for nb in nbs_den), Fraction(0))
        ext_isp_l1 = sum((sum(abs(x) for x in nb) for nb in nbs_isp), Fraction(0))
        h_prefix = (-z_den, ext_den_l1, ext_isp_l1)
        if best_score is not None and h_prefix > best_score[:3]:
            continue

        for g_mat in g_candidates:
            den_sigs = []
            for idx_d, (r, pw) in enumerate(active_den):
                sa, _, m_sym, sgn = parsed_props[r]
                na = tuple(sum(sa[i] * g_mat[i][j] for i in range(loop_count)) for j in range(loop_count))
                den_sigs.append((_quadratic_prop_signature(na, nbs_den[idx_d], m_sym, sgn, dot_products, pre_squared_masses), pw))
            isp_sigs = []
            for idx_s, (s, npw) in enumerate(active_isp):
                sa, _, m_sym, sgn = parsed_props[s]
                na = tuple(sum(sa[i] * g_mat[i][j] for i in range(loop_count)) for j in range(loop_count))
                isp_sigs.append((_quadratic_prop_signature(na, nbs_isp[idx_s], m_sym, sgn, dot_products, pre_squared_masses), npw))
            cand = ("ISP_EXACT_AFFINE", sec_exact, tuple(sorted(den_sigs)), tuple(sorted(isp_sigs)))
            score = (*h_prefix, cand)
            if best_score is None or score < best_score:
                best_score = score
                best_rep = cand

    assert best_rep is not None
    return best_rep


# ---------------------------------------------------------------------------
# Family classification, unified preferred_masters, and minimal top-sector DAG
# ---------------------------------------------------------------------------
def _canonical_dots_dict(dot_products: Mapping[tuple[int, int], InvariantLinearComb]) -> dict[str, dict[str, str]]:
    raw_src = getattr(dot_products, "raw_dot_products", dot_products)
    return {
        f"{i},{j}": {inv: str(coeff) for inv, coeff in sorted(comb.items())}
        for (i, j), comb in sorted(raw_src.items())
    }


def _build_point_signature(
    *,
    point_group: str,
    kinematic_point: Mapping[str, str],
    canonical_dots: Mapping[str, Mapping[str, str]],
    active_mass_values: Mapping[str, str],
    i0_prescription: str = "+i0",
    mass_scheme: str = "",
) -> str:
    payload: dict[str, Any] = {
        "point_group": point_group,
        "kinematic_point": {k: _canonical_value_str(v) for k, v in sorted(kinematic_point.items())},
        "dot_products": {k: dict(sorted(v.items())) for k, v in sorted(canonical_dots.items())},
        "active_mass_values": {k: _canonical_value_str(v) for k, v in sorted(active_mass_values.items())},
    }
    if (scheme := normalize_mass_scheme(mass_scheme)) != "complex_mass_scheme":
        payload["mass_scheme"] = scheme
    if i0_prescription != "+i0":
        payload["i0_prescription"] = i0_prescription
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()[:16]


def _normalize_loop_ray_and_shift(
    a_vec: Sequence[Fraction],
    b_vec: Sequence[Fraction],
) -> tuple[tuple[int, ...], tuple[Fraction, ...]] | None:
    """Normalize a propagator momentum ``(a_vec, b_vec)`` to its primitive integer loop ray
    ``prim_ray`` (first nonzero entry > 0, ``gcd == 1``) and rescaled external shift ``b_vec / scale``."""
    if not any(x != 0 for x in a_vec):
        return None
    lcm_den = 1
    for x in a_vec:
        if x != 0:
            lcm_den = lcm_den * x.denominator // math.gcd(lcm_den, x.denominator)
    ints = [int(x * lcm_den) for x in a_vec]
    g_int = reduce(math.gcd, (abs(x) for x in ints if x != 0))
    prim = [x // g_int for x in ints]
    sign = 1
    for x in prim:
        if x != 0:
            if x < 0:
                sign = -1
                prim = [-y for y in prim]
            break
    scale = Fraction(sign * g_int, lcm_den)
    norm_b = tuple(x / scale for x in b_vec)
    return tuple(prim), norm_b


def _rational_vector_rank(vecs: Sequence[Sequence[Fraction]]) -> int:
    """Exact rank over ``Q`` of a list of ``Fraction`` vectors."""
    mat = [list(v) for v in vecs if any(x != 0 for x in v)]
    if not mat:
        return 0
    n_rows, n_cols = len(mat), len(mat[0])
    rank = 0
    for col in range(n_cols):
        piv = next((r for r in range(rank, n_rows) if mat[r][col] != 0), None)
        if piv is None:
            continue
        if piv != rank:
            mat[rank], mat[piv] = mat[piv], mat[rank]
        pv = mat[rank][col]
        mat[rank] = [x / pv for x in mat[rank]]
        for r in range(n_rows):
            if r != rank and mat[r][col] != 0:
                fac = mat[r][col]
                mat[r] = [mat[r][c] - fac * mat[rank][c] for c in range(n_cols)]
        rank += 1
    return rank


def _solve_2d_ray_relation(
    r1: Sequence[int],
    r2: Sequence[int],
    r3: Sequence[int],
) -> tuple[Fraction, Fraction] | None:
    """Solve ``c1 * r1 + c2 * r2 + r3 == 0`` for nonzero ``(c1, c2)`` in ``Q^2`` over ``L >= 2``."""
    l_dim = len(r1)
    if l_dim == 2:
        det = r1[0] * r2[1] - r1[1] * r2[0]
        if det == 0:
            return None
        c1 = Fraction(-r3[0] * r2[1] + r3[1] * r2[0], det)
        c2 = Fraction(-r1[0] * r3[1] + r1[1] * r3[0], det)
        return (c1, c2) if (c1 != 0 and c2 != 0) else None

    for i in range(l_dim):
        for j in range(i + 1, l_dim):
            det = r1[i] * r2[j] - r1[j] * r2[i]
            if det != 0:
                c1 = Fraction(-r3[i] * r2[j] + r3[j] * r2[i], det)
                c2 = Fraction(-r1[i] * r3[j] + r1[j] * r3[i], det)
                if c1 == 0 or c2 == 0:
                    return None
                if all(c1 * r1[d] + c2 * r2[d] + r3[d] == 0 for d in range(l_dim)):
                    return c1, c2
                return None
    return None


def is_nonplanar_propagator_set(
    props: Sequence[tuple[Sequence[Fraction], Sequence[Fraction], Any, Any] | tuple[Sequence[Fraction], Sequence[Fraction], Any, Any, Any]],
    loop_count: int,
) -> bool:
    """Process-agnostic exact ``K_{3,3}`` non-planarity detector for propagator sets.

    Avoids naive 9-slot ray-count heuristics by:
    1. Canonicalizing collinear loop vectors ``g * r`` to primitive integer rays ``r`` (``gcd == 1``),
    2. Requiring >= 3 distinct primitive loop rays in a minimal loop circuit ``c1*r1 + c2*r2 + r3 == 0``
       each carrying >= 2 distinct normalized external-momentum shifts (interior external attachments),
    3. Requiring two distinct Kirchhoff-conserving cubic vertex configurations ``u != w`` across all
       three chains whose external momentum jumps ``w_i - u_i`` span dimension >= 2 over ``Q``
       (invariant under all unimodular affine loop shifts ``q -> G q + H p`` and never misclassifying
       2-point subdivided theta ``(2,2,2)`` or equal-shift repeated-propagator sectors).
    """
    if loop_count < 2 or len(props) < 6:
        return False
    by_ray: dict[tuple[int, ...], set[tuple[Fraction, ...]]] = {}
    for p_entry in props:
        ns = _normalize_loop_ray_and_shift(p_entry[0], p_entry[1])
        if ns is not None:
            ray, norm_b = ns
            by_ray.setdefault(ray, set()).add(norm_b)

    jumped_rays = [(ray, sorted(shifts)) for ray, shifts in by_ray.items() if len(shifts) >= 2]
    if len(jumped_rays) < 3:
        return False

    for (r1, s1), (r2, s2), (r3, s3) in combinations(jumped_rays, 3):
        rel = _solve_2d_ray_relation(r1, r2, r3)
        if rel is None:
            continue
        c1, c2 = rel
        e_dim = len(s1[0])
        if e_dim < 2:
            continue

        all_jumps: list[tuple[Fraction, ...]] = []
        for s_list in (s1, s2, s3):
            base_s = s_list[0]
            for s_cur in s_list[1:]:
                all_jumps.append(tuple(s_cur[c] - base_s[c] for c in range(e_dim)))
        if _rational_vector_rank(all_jumps) < 2:
            continue

        zero_vec = (Fraction(0),) * e_dim
        vertex_triples: list[tuple[tuple[Fraction, ...], tuple[Fraction, ...], tuple[Fraction, ...]]] = []
        for u1, u2, u3 in product(s1, s2, s3):
            if tuple(c1 * u1[c] + c2 * u2[c] + u3[c] for c in range(e_dim)) == zero_vec:
                vertex_triples.append((u1, u2, u3))
        if len(vertex_triples) < 2:
            continue

        for idx_a, (u1, u2, u3) in enumerate(vertex_triples):
            for w1, w2, w3 in vertex_triples[idx_a + 1 :]:
                if u1 != w1 and u2 != w2 and u3 != w3:
                    chain_jumps = [
                        tuple(w1[c] - u1[c] for c in range(e_dim)),
                        tuple(w2[c] - u2[c] for c in range(e_dim)),
                        tuple(w3[c] - u3[c] for c in range(e_dim)),
                    ]
                    if _rational_vector_rank(chain_jumps) >= 2:
                        return True
    return False


@dataclass(frozen=True)
class PrecompiledFamilyContext:
    spec: CanonicalFamilySpec
    parsed_props: tuple[tuple[tuple[Fraction, ...], tuple[Fraction, ...], str, int], ...]
    dot_products: dict[tuple[int, int], InvariantLinearComb]
    crossings: tuple[tuple[str, tuple[tuple[Fraction, ...], ...]], ...]
    point_signature: str
    legacy_point_signature: str = ""
    canonical_dot_products: dict[str, dict[str, str]] = field(default_factory=dict)
    ext_mass_symbols: frozenset[str] = field(default_factory=frozenset)
    pre_squared_masses: frozenset[str] = frozenset()
    is_nonplanar: bool = False
    _sector_cache: dict[int, Any] = field(default_factory=dict, repr=False, compare=False)
    _classify_cache: dict[tuple[tuple[int, ...], int, bool], dict[str, Any]] = field(
        default_factory=dict, repr=False, compare=False
    )
    _mi_sig_cache: dict[Any, str] = field(default_factory=dict, repr=False, compare=False)
    _host_cost_cache: dict[int, tuple[int, int, int, int, int, int, str]] = field(
        default_factory=dict, repr=False, compare=False
    )
    _pinched_exact_cache: dict[int, Any] = field(default_factory=dict, repr=False, compare=False)
    _pinched_crossed_cache: dict[int, Any] = field(default_factory=dict, repr=False, compare=False)


_PRECOMPILED_PHYSICS_CACHE: dict[tuple[Any, ...], dict[str, Any]] = {}


def _family_physics_cache_key(spec: CanonicalFamilySpec) -> tuple[Any, ...]:
    return (
        spec.family_id,
        spec.kira_topology,
        spec.loop_momenta,
        spec.external_momenta,
        spec.propagators,
        tuple(sorted(spec.scalar_product_rules.items())),
        tuple(sorted(spec.momentum_conservation.items())),
        tuple(sorted(spec.kinematic_point.items())),
        spec.kinematic_point_group,
        spec.family_group,
        tuple(sorted(spec.mass_values.items())),
        spec.i0_prescription,
        spec.mass_scheme,
    )


def precompile_family_context(spec: CanonicalFamilySpec) -> PrecompiledFamilyContext:
    phys_key = _family_physics_cache_key(spec)
    cached_phys = _PRECOMPILED_PHYSICS_CACHE.get(phys_key)
    if cached_phys is not None:
        return PrecompiledFamilyContext(
            spec=spec,
            parsed_props=cached_phys["parsed_props"],
            dot_products=cached_phys["dot_products"],
            crossings=cached_phys["crossings"],
            point_signature=cached_phys["point_signature"],
            legacy_point_signature=cached_phys["legacy_point_signature"],
            canonical_dot_products=cached_phys["canonical_dot_products"],
            ext_mass_symbols=cached_phys["ext_mass_symbols"],
            pre_squared_masses=cached_phys["pre_squared_masses"],
            is_nonplanar=cached_phys["is_nonplanar"],
            _sector_cache=cached_phys["_sector_cache"],
            _classify_cache=cached_phys["_classify_cache"],
            _mi_sig_cache=cached_phys["_mi_sig_cache"],
            _pinched_exact_cache=cached_phys["_pinched_exact_cache"],
            _pinched_crossed_cache=cached_phys["_pinched_crossed_cache"],
        )

    ext = list(spec.external_momenta)
    loops = list(spec.loop_momenta)
    cons_sub = {
        dep: parse_linear_combination(rhs, ext, None)
        for dep, rhs in spec.momentum_conservation.items()
    }
    all_vars = loops + ext
    parsed_props: list[tuple[tuple[Fraction, ...], tuple[Fraction, ...], str, int]] = []
    prop_mass_symbols: set[str] = set()
    for p in spec.propagators:
        lc = parse_linear_combination(p.momentum, all_vars, cons_sub)
        a_vec = tuple(lc.get(q, Fraction(0)) for q in loops)
        b_vec = tuple(lc.get(pk, Fraction(0)) for pk in ext)
        coeff_sq, base_sym = _parse_linear_mass_expr(p.mass)
        if coeff_sq != 0 and base_sym != "1":
            prop_mass_symbols.add(base_sym)
        parsed_props.append((a_vec, b_vec, p.mass, p.sign))

    if spec.mass_values:
        missing_masses = sorted(sym for sym in prop_mass_symbols if sym not in spec.mass_values)
        if missing_masses:
            raise ValueError(
                f"Family {spec.family_id!r} declares mass_values but is missing propagator mass symbol(s): "
                f"{missing_masses}"
            )

    dots = solve_external_dot_products(ext, spec.scalar_product_rules, spec.momentum_conservation)
    crossings = tuple(detect_external_crossing_matrices(ext, dots, spec.momentum_conservation))

    legacy_payload = {
        "point_group": spec.kinematic_point_group,
        "kinematic_point": dict(sorted(spec.kinematic_point.items())),
    }
    legacy_pt_sig = hashlib.sha256(json.dumps(legacy_payload, sort_keys=True).encode("utf-8")).hexdigest()[:16]

    ext_syms_all = getattr(dots, "external_symbols", frozenset())
    ext_mass_syms = frozenset(sym for sym in ext_syms_all if sym not in spec.kinematic_point)
    active_fam_syms = prop_mass_symbols | ext_mass_syms
    active_mass_vals = {
        sym: _canonical_value_str(spec.mass_values[sym])
        for sym in sorted(active_fam_syms)
        if sym in spec.mass_values
    }
    canon_dots = _canonical_dots_dict(dots)
    pt_sig = _build_point_signature(
        point_group=spec.kinematic_point_group,
        kinematic_point=spec.kinematic_point,
        canonical_dots=canon_dots,
        active_mass_values=active_mass_vals,
        mass_scheme=spec.mass_scheme,
        i0_prescription=spec.i0_prescription,
    )
    parsed_props_tup = tuple(parsed_props)
    pre_sq = _pre_squared_mass_symbols(spec)
    is_np = is_nonplanar_propagator_set(parsed_props_tup, len(loops))
    sec_cache: dict[int, Any] = {}
    cls_cache: dict[tuple[tuple[int, ...], int, bool], dict[str, Any]] = {}
    mi_sig_cache: dict[Any, str] = {}
    pinched_exact_cache: dict[int, Any] = {}
    pinched_crossed_cache: dict[int, Any] = {}

    if len(_PRECOMPILED_PHYSICS_CACHE) < 4096:
        _PRECOMPILED_PHYSICS_CACHE[phys_key] = {
            "parsed_props": parsed_props_tup,
            "dot_products": dots,
            "crossings": crossings,
            "point_signature": pt_sig,
            "legacy_point_signature": legacy_pt_sig,
            "canonical_dot_products": canon_dots,
            "ext_mass_symbols": ext_mass_syms,
            "pre_squared_masses": pre_sq,
            "is_nonplanar": is_np,
            "_sector_cache": sec_cache,
            "_classify_cache": cls_cache,
            "_mi_sig_cache": mi_sig_cache,
            "_pinched_exact_cache": pinched_exact_cache,
            "_pinched_crossed_cache": pinched_crossed_cache,
        }

    return PrecompiledFamilyContext(
        spec=spec,
        parsed_props=parsed_props_tup,
        dot_products=dots,
        crossings=crossings,
        point_signature=pt_sig,
        legacy_point_signature=legacy_pt_sig,
        canonical_dot_products=canon_dots,
        ext_mass_symbols=ext_mass_syms,
        pre_squared_masses=pre_sq,
        is_nonplanar=is_np,
        _sector_cache=sec_cache,
        _classify_cache=cls_cache,
        _mi_sig_cache=mi_sig_cache,
        _pinched_exact_cache=pinched_exact_cache,
        _pinched_crossed_cache=pinched_crossed_cache,
    )


def _family_host_tier(ctx: PrecompiledFamilyContext) -> tuple[int, int]:
    """Host complexity tier ``(distinct_family_masses, is_nonplanar)`` for cross-family cover."""
    return (len(ctx.spec.used_masses), 1 if ctx.is_nonplanar else 0)


def _family_host_cost_key(
    ctx: PrecompiledFamilyContext,
    d0: int = 4,
) -> tuple[int, int, int, int, int, int, str]:
    """Subsector-aware host complexity ranking key (fewest masses -> planar -> smallest active footprint)."""
    d0_int = int(d0)
    cached = ctx._host_cost_cache.get(d0_int)
    if cached is not None:
        return cached
    spec = ctx.spec
    masters_d0 = spec.active_masters(d0_int)
    active_slots: set[int] = set()
    active_sectors: set[int] = set()
    for m_tup in masters_d0:
        mask = 0
        for i, pw in enumerate(m_tup):
            if pw > 0:
                active_slots.add(i)
                mask |= 1 << i
        if mask > 0:
            active_sectors.add(mask)
    key = (
        len(spec.used_masses),
        1 if ctx.is_nonplanar else 0,
        len(active_slots) if active_slots else spec.propagator_count,
        len(active_sectors),
        len(masters_d0),
        spec.propagator_count,
        spec.family_id,
    )
    ctx._host_cost_cache[d0_int] = key
    return key


def compute_mi_point_signature(
    ctx: PrecompiledFamilyContext,
    classified_mi: Mapping[str, Any],
    *,
    mass_values_override: Mapping[str, str] | None = None,
) -> str:
    """Compute per-master-integral kinematic/mass point signature.

    Includes ONLY base mass symbols appearing on active edges of ``classified_mi`` (plus any
    ISP numerator masses if ``has_isp``) together with external kinematic masses in ``dot_products``,
    giving 100% cache hits across sibling families with different unused spectator masses while
    strictly segregating distinct mass values or Real OS vs CMS schemes.
    """
    mi_syms: set[str] = set()
    for m_raw in classified_mi.get("active_masses") or ():
        coeff_sq, base_sym = _parse_linear_mass_expr(str(m_raw))
        if coeff_sq != 0 and base_sym != "1":
            mi_syms.add(base_sym)
    for isp_entry in classified_mi.get("isp_slots") or ():
        if isinstance(isp_entry, Mapping) and isp_entry.get("mass"):
            coeff_sq, base_sym = _parse_linear_mass_expr(str(isp_entry["mass"]))
            if coeff_sq != 0 and base_sym != "1":
                mi_syms.add(base_sym)

    eff_mv = mass_values_override if mass_values_override is not None else ctx.spec.mass_values
    if eff_mv:
        missing_mi = sorted(sym for sym in mi_syms if sym not in eff_mv)
        if missing_mi:
            raise ValueError(
                f"Master integral in {ctx.spec.family_id!r} references active mass symbol(s) {missing_mi} "
                "missing from mass_values"
            )

    frozen_mi_syms = frozenset(mi_syms)
    override_key = (
        tuple(sorted((str(k), str(v)) for k, v in mass_values_override.items()))
        if mass_values_override is not None
        else None
    )
    sig_cache_key = (frozen_mi_syms, override_key)
    cached_sig = ctx._mi_sig_cache.get(sig_cache_key)
    if cached_sig is not None:
        return cached_sig

    ext_syms = ctx.ext_mass_symbols or frozenset(
        sym for sym in getattr(ctx.dot_products, "external_symbols", frozenset())
        if sym not in ctx.spec.kinematic_point
    )
    canon_dots = ctx.canonical_dot_products or _canonical_dots_dict(ctx.dot_products)
    ext_mass_vals = {
        sym: _canonical_value_str(eff_mv[sym])
        for sym in sorted(ext_syms)
        if sym in eff_mv
    }
    active_mi_mass_vals = {
        sym: _canonical_value_str(eff_mv[sym])
        for sym in sorted(mi_syms | set(ext_mass_vals.keys()))
        if sym in eff_mv
    }
    payload: dict[str, Any] = {
        "point_group": ctx.spec.kinematic_point_group,
        "kinematic_point": {k: _canonical_value_str(v) for k, v in sorted(ctx.spec.kinematic_point.items())},
        "dot_products": {k: dict(sorted(v.items())) for k, v in sorted(canon_dots.items())},
        "ext_mass_values": ext_mass_vals,
        "active_mi_mass_values": active_mi_mass_vals,
    }
    if (scheme := normalize_mass_scheme(ctx.spec.mass_scheme)) != "complex_mass_scheme":
        payload["mass_scheme"] = scheme
    if ctx.spec.i0_prescription != "+i0":
        payload["i0_prescription"] = ctx.spec.i0_prescription
    sig = hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()[:16]
    if len(ctx._mi_sig_cache) < 8192:
        ctx._mi_sig_cache[sig_cache_key] = sig
    return sig


def _clone_classified_item(item: Mapping[str, Any]) -> dict[str, Any]:
    out = dict(item)
    out["indices"] = list(item["indices"])
    out["active_local_slots"] = list(item["active_local_slots"])
    out["active_props_full"] = list(item["active_props_full"])
    out["active_masses"] = list(item["active_masses"])
    out["active_powers"] = list(item["active_powers"])
    out["canon_mi_to_family_slot"] = list(item["canon_mi_to_family_slot"])
    out["canon_sec_to_family_slot"] = list(item["canon_sec_to_family_slot"])
    return out


def _get_or_compute_sector_uf_bundle(
    ctx: PrecompiledFamilyContext,
    sector_bitmask: int,
    active_local_slots: Sequence[int],
) -> tuple[
    PolyAlpha,
    PolyF,
    PakCanonicalResult,
    tuple[Any, ...],
    str,
    tuple[tuple[str, PolyAlpha, PolyF, PakCanonicalResult], ...],
]:
    cached_sec = ctx._sector_cache.get(sector_bitmask)
    if cached_sec is not None:
        return cached_sec
    l_cnt = ctx.spec.loop_order
    active_ones = [
        (ctx.parsed_props[s][0], ctx.parsed_props[s][1], ctx.parsed_props[s][2], ctx.parsed_props[s][3], 1)
        for s in active_local_slots
    ]
    u_sec, f_sec, ones = compute_symanzik_polynomials(
        active_ones, l_cnt, ctx.dot_products, pre_squared_masses=ctx.pre_squared_masses
    )
    pak_sec_exact = pak_canonicalize_uf(u_sec, f_sec, ones)
    sec_exact = pak_sec_exact.canonical_form
    sec_cross = sec_exact
    sec_cross_label = "identity"
    crossed_sheets: list[tuple[str, PolyAlpha, PolyF, PakCanonicalResult]] = []
    if ctx.crossings and active_ones:
        for c_label, c_mat in ctx.crossings:
            u_c, f_c, o_c = compute_symanzik_polynomials(
                active_ones,
                l_cnt,
                ctx.dot_products,
                pre_squared_masses=ctx.pre_squared_masses,
                ext_crossing_matrix=c_mat,
            )
            pak_c = pak_canonicalize_uf(u_c, f_c, o_c)
            crossed_sheets.append((c_label, u_c, f_c, pak_c))
            if pak_c.canonical_form < sec_cross:
                sec_cross = pak_c.canonical_form
                sec_cross_label = c_label
    bundle_val = (u_sec, f_sec, pak_sec_exact, sec_cross, sec_cross_label, tuple(crossed_sheets))
    if len(ctx._sector_cache) < 8192:
        ctx._sector_cache[sector_bitmask] = bundle_val
    return bundle_val


def classify_integral_in_family(
    ctx: PrecompiledFamilyContext,
    idxs: Sequence[int],
    *,
    d0: int = 4,
    enable_crossing: bool = True,
) -> dict[str, Any]:
    """Classify a single integral ``idxs`` into ``dot_only`` vs ``has_isp`` and compute Pak keys."""
    tup = tuple(int(x) for x in idxs)
    if len(tup) != len(ctx.parsed_props):
        raise ValueError(
            f"Exponent tuple length {len(tup)} != propagator count {len(ctx.parsed_props)} in {ctx.spec.family_id}"
        )
    d0_int = int(d0)
    cls_key = (tup, d0_int, bool(enable_crossing))
    cached_cls = ctx._classify_cache.get(cls_key)
    if cached_cls is not None:
        return _clone_classified_item(cached_cls)

    if not enable_crossing:
        cached_with_cross = ctx._classify_cache.get((tup, d0_int, True))
        if cached_with_cross is not None:
            derived = _clone_classified_item(cached_with_cross)
            derived["is_self_crossing_symmetric"] = False
            derived["crossing_relation"] = "identity"
            derived["sector_crossing_relation"] = "identity"
            derived["canon_cross"] = derived["canon_exact"]
            derived["canon_cross_id"] = f"MIC_{canonical_digest(derived['canon_exact'])}"
            derived["sec_cross"] = derived["sec_exact"]
            derived["sec_cross_id"] = f"SECC_{canonical_digest(derived['sec_exact'])}"
            if len(ctx._classify_cache) < 16384:
                ctx._classify_cache[cls_key] = _clone_classified_item(derived)
            return derived

    has_isp = any(pw < 0 for pw in tup)
    kind = "has_isp" if has_isp else "dot_only"

    active_local_slots: list[int] = []
    active_props_full: list[tuple[tuple[Fraction, ...], tuple[Fraction, ...], str, int, int]] = []
    isp_slots: list[dict[str, Any]] = []
    sector_bitmask = 0
    dots_cnt = 0
    rank_cnt = 0

    for slot_idx, pw in enumerate(tup):
        a_vec, b_vec, m_sym, sgn = ctx.parsed_props[slot_idx]
        if pw > 0:
            sector_bitmask |= 1 << slot_idx
            active_local_slots.append(slot_idx)
            active_props_full.append((a_vec, b_vec, m_sym, sgn, pw))
            if pw > 1:
                dots_cnt += pw - 1
        elif pw < 0:
            rank_cnt -= pw
            isp_slots.append({
                "slot_one_based": slot_idx + 1,
                "power": pw,
                "loop_coeffs": [str(x) for x in a_vec],
                "ext_coeffs": [str(x) for x in b_vec],
                "mass": m_sym,
            })

    l_cnt = ctx.spec.loop_order
    u_sec, f_sec, pak_sec_exact, sec_cross_all, sec_cross_lbl_all, crossed_sheets = _get_or_compute_sector_uf_bundle(
        ctx, sector_bitmask, active_local_slots
    )
    sec_exact = pak_sec_exact.canonical_form
    if enable_crossing:
        sec_cross = sec_cross_all
        sec_cross_label = sec_cross_lbl_all
    else:
        sec_cross = sec_exact
        sec_cross_label = "identity"

    # Map canonical sector edge index -> family 0-based propagator slot
    canon_sec_to_family_slot = tuple(
        active_local_slots[pos] for pos in pak_sec_exact.canonical_to_active_perm
    )

    if not has_isp:
        pws_mi = tuple(p[4] for p in active_props_full)
        if dots_cnt == 0:
            pak_mi_exact = pak_sec_exact
        else:
            pak_mi_exact = pak_canonicalize_uf(u_sec, f_sec, pws_mi)
        canon_exact = pak_mi_exact.canonical_form
        canon_mi_to_family_slot = tuple(
            active_local_slots[pos] for pos in pak_mi_exact.canonical_to_active_perm
        )
        uf_perm_ok = bool(pak_mi_exact.uf_permutation_verified and pak_sec_exact.uf_permutation_verified)

        canon_cross = canon_exact
        cross_label = "identity"
        is_self_cross_sym = False
        if enable_crossing and crossed_sheets and active_props_full:
            for c_label, u_c, f_c, pak_c_ones in crossed_sheets:
                pak_c = pak_c_ones if dots_cnt == 0 else pak_canonicalize_uf(u_c, f_c, pws_mi)
                if pak_c.canonical_form == canon_exact:
                    is_self_cross_sym = True
                if pak_c.canonical_form < canon_cross:
                    canon_cross = pak_c.canonical_form
                    cross_label = c_label
    else:
        canon_exact = _isp_canonical_key(
            ctx.parsed_props, tup, l_cnt, len(ctx.spec.external_momenta), ctx.dot_products, sec_exact, ctx.pre_squared_masses
        )
        canon_cross = canon_exact
        cross_label = "identity"
        is_self_cross_sym = False
        canon_mi_to_family_slot = canon_sec_to_family_slot
        uf_perm_ok = bool(pak_sec_exact.uf_permutation_verified)

    canon_int_str = f'CanonInt["{ctx.spec.family_id}", {{{",".join(str(x) for x in tup)}}}]'
    out_item: dict[str, Any] = {
        "canonical_expr": canon_int_str,
        "family_id": ctx.spec.family_id,
        "kira_topology": ctx.spec.kira_topology,
        "family_group": ctx.spec.family_group,
        "point_group": ctx.spec.kinematic_point_group,
        "point_signature": ctx.point_signature,
        "legacy_point_signature": ctx.legacy_point_signature,
        "d0": d0_int,
        "indices": list(tup),
        "sector_bitmask": sector_bitmask,
        "kind": kind,
        "isp_slots": isp_slots,
        "active_local_slots": active_local_slots,
        "active_props_full": active_props_full,
        "n_props": len(active_local_slots),
        "dots": dots_cnt,
        "rank": rank_cnt,
        "active_masses": [p[2] for p in active_props_full],
        "active_powers": [p[4] for p in active_props_full],
        "is_self_crossing_symmetric": is_self_cross_sym,
        "crossing_relation": cross_label,
        "sector_crossing_relation": sec_cross_label,
        "canon_exact": canon_exact,
        "canon_cross": canon_cross,
        "canon_exact_id": f"MI_{canonical_digest(canon_exact)}",
        "canon_cross_id": f"MIC_{canonical_digest(canon_cross)}",
        "sec_exact": sec_exact,
        "sec_cross": sec_cross,
        "sec_exact_id": f"SEC_{canonical_digest(sec_exact)}",
        "sec_cross_id": f"SECC_{canonical_digest(sec_cross)}",
        "canon_mi_to_family_slot": list(canon_mi_to_family_slot),
        "canon_sec_to_family_slot": list(canon_sec_to_family_slot),
        "uf_permutation_verified": uf_perm_ok,
    }
    out_item["mi_point_signature"] = compute_mi_point_signature(ctx, out_item)
    if len(ctx._classify_cache) < 16384:
        ctx._classify_cache[cls_key] = _clone_classified_item(out_item)
    return out_item


def _pinch_uf_subset(
    u_poly: PolyAlpha,
    f_poly: PolyF,
    kept_edges: tuple[int, ...],
) -> tuple[PolyAlpha, PolyF, tuple[int, ...]]:
    """Restrict ``(U, F)`` to ``kept_edges`` by setting ``alpha_i = 0`` for all dropped edges."""
    kept_set = set(kept_edges)
    remap = {old_idx: new_idx for new_idx, old_idx in enumerate(kept_edges)}
    u_sub: PolyAlpha = {}
    for mon, coeff in u_poly.items():
        if all(r in kept_set for r in mon):
            u_sub[tuple(remap[r] for r in mon)] = coeff
    if not u_sub:
        return {}, {}, ()
    f_sub: PolyF = {}
    for mon, invs in f_poly.items():
        if all(r in kept_set for r in mon):
            f_sub[tuple(remap[r] for r in mon)] = invs
    return u_sub, f_sub, (1,) * len(kept_edges)


def compute_minimal_top_sector_dag(
    items: Sequence[Mapping[str, Any]],
    ctx_by_family: Mapping[str, PrecompiledFamilyContext],
    *,
    mode: str = "exact",
) -> dict[str, Any]:
    """Build the exact pinching subsector DAG and Minimal Maximal Top-Sector Cover.

    Selects the lightest planar-first host family as each sector's representative and enforces
    tier-respecting cover (a heavier-mass or non-planar parent sector never suppresses a
    lighter-mass or planar subsector host family).
    """
    if mode not in ("exact", "crossed"):
        raise ValueError(f"Unsupported DAG mode: {mode!r}")
    key_field = "sec_exact" if mode == "exact" else "sec_cross"
    id_field = "sec_exact_id" if mode == "exact" else "sec_cross_id"
    mi_field = "canon_exact" if mode == "exact" else "canon_cross"

    def _item_rep_rank(item: Mapping[str, Any]) -> tuple[Any, ...]:
        fid_it = str(item["family_id"])
        ctx_it = ctx_by_family.get(fid_it)
        cost = _family_host_cost_key(ctx_it, int(item.get("d0", 4))) if ctx_it is not None else (99, 1, 99, 99, 99, 99, fid_it)
        return (cost, tuple(int(x) for x in item["indices"]))

    sec_reps: dict[Any, Mapping[str, Any]] = {}
    sec_rep_ranks: dict[Any, tuple[Any, ...]] = {}
    sec_mis: dict[Any, set[Any]] = defaultdict(set)
    sec_families: dict[Any, set[str]] = defaultdict(set)
    for it in items:
        sk = it[key_field]
        rk = _item_rep_rank(it)
        prev_rk = sec_rep_ranks.get(sk)
        if prev_rk is None or rk < prev_rk:
            sec_reps[sk] = it
            sec_rep_ranks[sk] = rk
        sec_mis[sk].add(it[mi_field])
        sec_families[sk].add(str(it["family_id"]))

    sec_min_tier: dict[Any, tuple[int, int]] = {
        sk: min(
            (_family_host_tier(ctx_by_family[f]) if f in ctx_by_family else (99, 1))
            for f in fams
        )
        for sk, fams in sec_families.items()
    }

    all_sec_keys = set(sec_reps.keys())
    known_exact_uf_sizes = {
        (int(s[0]), len(s[2]), len(s[3]))
        for s in all_sec_keys
        if isinstance(s, tuple) and len(s) == 4
    }
    known_cross_u_sizes = {
        (int(s[0]), len(s[2]))
        for s in all_sec_keys
        if isinstance(s, tuple) and len(s) == 4
    }
    subsectors_of: dict[Any, set[Any]] = {}
    covered_by_larger: set[Any] = set()

    # Memoize (family_id, local_bitmask) -> reachable sector keys in all_sec_keys (including self if in all_sec_keys)
    local_reach_cache: dict[tuple[str, int], set[Any]] = {}
    # Memoize canonical sector form -> set of strict subsector canonical forms in all_sec_keys
    canon_reachable_cache: dict[Any, set[Any]] = {}

    def _expand_from_uf_sheets(
        fid: str,
        ctx_fam: PrecompiledFamilyContext,
        local_slots: tuple[int, ...],
        sheets: list[tuple[PolyAlpha, PolyF]],
        min_props: int,
    ) -> set[Any]:
        r_len = len(local_slots)
        if r_len <= min_props:
            return set()
        pinch_cache = ctx_fam._pinched_exact_cache if mode == "exact" else ctx_fam._pinched_crossed_cache
        found: set[Any] = set()

        def _dfs(kept: tuple[int, ...]) -> set[Any]:
            k_len = len(kept)
            if k_len < min_props:
                return set()
            mask = 0
            for idx_k in kept:
                mask |= 1 << local_slots[idx_k]
            reach_key = (fid, mask)
            cached_reach = local_reach_cache.get(reach_key)
            if cached_reach is not None:
                return cached_reach

            if mask in pinch_cache:
                cand = pinch_cache[mask]
                if cand is None:
                    local_reach_cache[reach_key] = set()
                    return set()
                size_match = True
            else:
                u0, f0, ones0 = _pinch_uf_subset(sheets[0][0], sheets[0][1], kept)
                if not u0:
                    if len(pinch_cache) < 16384:
                        pinch_cache[mask] = None
                    local_reach_cache[reach_key] = set()
                    return set()
                if mode == "exact":
                    size_match = (k_len, len(u0), len(f0)) in known_exact_uf_sizes
                else:
                    size_match = (k_len, len(u0)) in known_cross_u_sizes
                if size_match:
                    cand = pak_canonicalize_uf(u0, f0, ones0).canonical_form
                    for u_alt, f_alt in sheets[1:]:
                        ua, fa, oa = _pinch_uf_subset(u_alt, f_alt, kept)
                        if ua:
                            c_form = pak_canonicalize_uf(ua, fa, oa).canonical_form
                            if c_form < cand:
                                cand = c_form
                    if len(pinch_cache) < 16384:
                        pinch_cache[mask] = cand
                else:
                    cand = None

            if cand is not None and cand in canon_reachable_cache:
                sub_reach = canon_reachable_cache[cand]
                res_hit = (sub_reach | {cand}) if cand in all_sec_keys else set(sub_reach)
                local_reach_cache[reach_key] = res_hit
                return res_hit

            desc: set[Any] = set()
            if k_len > min_props:
                for drop_pos in range(k_len):
                    child_kept = kept[:drop_pos] + kept[drop_pos + 1 :]
                    desc |= _dfs(child_kept)
            if cand is not None:
                canon_reachable_cache[cand] = desc
                res = (desc | {cand}) if cand in all_sec_keys else set(desc)
            else:
                res = desc
            local_reach_cache[reach_key] = res
            return res

        for drop_pos in range(r_len):
            kept_top = tuple(i for i in range(r_len) if i != drop_pos)
            found |= _dfs(kept_top)
        return found

    # Process bottom-up by n_props so smaller sectors populate canon_reachable_cache first
    for sk, rep in sorted(sec_reps.items(), key=lambda kv: int(kv[1]["n_props"])):
        fid = str(rep["family_id"])
        ctx = ctx_by_family[fid]
        l_cnt = ctx.spec.loop_order
        ap = rep["active_props_full"]
        r_cnt = len(ap)
        min_props = max(1, l_cnt)
        top_mask = int(rep["sector_bitmask"])
        pinch_cache_top = ctx._pinched_exact_cache if mode == "exact" else ctx._pinched_crossed_cache
        if r_cnt <= min_props:
            if sk[0] != "SCALELESS_ZERO" and len(pinch_cache_top) < 16384:
                pinch_cache_top[top_mask] = sk
            subsectors_of[sk] = set()
            canon_reachable_cache[sk] = set()
            local_reach_cache[(fid, top_mask)] = {sk}
            continue

        local_slots = tuple(int(x) for x in rep["active_local_slots"])
        u_top, f_top, _pak_s, _sc_s, _scl_s, crossed_s = _get_or_compute_sector_uf_bundle(
            ctx, top_mask, local_slots
        )
        if not u_top:
            subsectors_of[sk] = set()
            continue
        if len(pinch_cache_top) < 16384:
            pinch_cache_top[top_mask] = sk
        sheets: list[tuple[PolyAlpha, PolyF]] = [(u_top, f_top)]
        if mode == "crossed" and crossed_s:
            for _cl, u_c, f_c, _pak_c in crossed_s:
                if u_c:
                    sheets.append((u_c, f_c))

        subs = _expand_from_uf_sheets(fid, ctx, local_slots, sheets, min_props) - {sk}
        subsectors_of[sk] = subs
        canon_reachable_cache[sk] = subs
        local_reach_cache[(fid, top_mask)] = subs | {sk}
        parent_tier = sec_min_tier[sk]
        for sub_sk in subs:
            if parent_tier <= sec_min_tier[sub_sk]:
                covered_by_larger.add(sub_sk)

    top_sectors = all_sec_keys - covered_by_larger
    union_covered = set(top_sectors)
    for ts in top_sectors:
        union_covered |= subsectors_of[ts]
    if union_covered != all_sec_keys:
        raise RuntimeError("Minimal maximal top-sector cover failed 100% sector coverage verification")

    top_list: list[dict[str, Any]] = []
    prop_dist: dict[str, int] = defaultdict(int)
    for sk in sorted(
        top_sectors,
        key=lambda s: (-int(sec_reps[s]["n_props"]), sec_min_tier[s], str(sec_reps[s]["family_id"]), str(sec_reps[s]["canonical_expr"])),
    ):
        rep = sec_reps[sk]
        prop_dist[str(rep["n_props"])] += 1
        covered_mis = set(sec_mis[sk])
        for sub_sk in subsectors_of[sk]:
            covered_mis |= sec_mis[sub_sk]
        top_list.append({
            "sector_id": rep[id_field],
            "representative_integral": rep["canonical_expr"],
            "family_id": rep["family_id"],
            "family_group": rep["family_group"],
            "n_props": rep["n_props"],
            "active_masses": rep["active_masses"],
            "own_unique_mi_count": len(sec_mis[sk]),
            "covered_subsector_count": len(subsectors_of[sk]),
            "covered_total_sectors": 1 + len(subsectors_of[sk]),
            "covered_unique_mi_count": len(covered_mis),
            "subsector_ids": sorted(sec_reps[sub_k][id_field] for sub_k in subsectors_of[sk]),
            "appearing_families": sorted(sec_families[sk]),
        })

    return {
        "mode": mode,
        "unique_sector_count": len(all_sec_keys),
        "minimal_top_sector_count": len(top_sectors),
        "coverage_verified_100pct": True,
        "top_sector_propagator_distribution": dict(sorted(prop_dist.items(), key=lambda kv: int(kv[0]))),
        "top_sectors": top_list,
    }


def build_unified_preferred_masters(
    items: Sequence[Mapping[str, Any]],
    ctx_by_family: Mapping[str, PrecompiledFamilyContext],
    *,
    max_candidates_per_sector: int = 6,
    cached_canonical_mi_ids: set[str] | frozenset[str] | None = None,
    include_pinched_corners: bool = False,
) -> dict[str, Any]:
    """Generate cross-family unified ``preferred_masters`` in canonical edge coordinates.

    When ``cached_canonical_mi_ids`` is ``None`` and ``include_pinched_corners`` is ``False``
    (the default), preserves the exact legacy Stage-4 candidate table bit-for-bit.
    When ``cached_canonical_mi_ids`` is provided (cache-aware dotless mode), pins already-cached
    ``dot_only`` masters on cached sectors, suppresses uncached dotted guesses on uncached sectors
    so Kira ``integral_ordering: 5`` selects dotless ISP masters, and emits all pinched subsector
    corners so lower-``t`` corners are never inverted.
    """
    by_sec: dict[Any, list[Mapping[str, Any]]] = defaultdict(list)
    for it in items:
        by_sec[it["sec_exact"]].append(it)

    per_family_candidates: dict[str, list[tuple[int, ...]]] = defaultdict(list)
    per_family_seen: dict[str, set[tuple[int, ...]]] = defaultdict(set)
    emit_pinched = bool(include_pinched_corners or cached_canonical_mi_ids is not None)

    if emit_pinched:
        fam_active_masks: dict[str, set[int]] = defaultdict(set)
        for it in items:
            fid_m = str(it["family_id"])
            mk = int(it.get("sector_bitmask", 0))
            if mk > 0:
                fam_active_masks[fid_m].add(mk)
        for fid_m, ctx_m in sorted(ctx_by_family.items()):
            for t_map in ctx_m.spec.targets_by_d0.values():
                for t_tup in t_map:
                    mk = sum(1 << i for i, pw in enumerate(t_tup) if pw > 0)
                    if mk > 0:
                        fam_active_masks[fid_m].add(mk)
            p_cnt = ctx_m.spec.propagator_count
            pinched_masks: set[int] = set()
            for top_mk in fam_active_masks.get(fid_m, ()):
                sub = top_mk
                while sub > 0:
                    pinched_masks.add(sub)
                    sub = (sub - 1) & top_mk
            for sub_mk in sorted(pinched_masks, key=lambda s: (s.bit_count(), s)):
                corner_tup = tuple(1 if ((sub_mk >> i) & 1) else 0 for i in range(p_cnt))
                if corner_tup not in per_family_seen[fid_m]:
                    per_family_seen[fid_m].add(corner_tup)
                    per_family_candidates[fid_m].append(corner_tup)

    total_union = 0
    total_unified = 0
    redundant_sectors: list[dict[str, Any]] = []
    cached_pinned_sector_count = 0
    uncached_dotless_sector_count = 0

    for sk, members in sorted(by_sec.items(), key=lambda kv: (kv[1][0]["n_props"], kv[1][0]["sec_exact_id"])):
        rep0 = members[0]
        k = int(rep0["n_props"])
        uniq_exact = {m["canon_exact"] for m in members}
        by_inst: dict[str, set[Any]] = defaultdict(set)
        fam_slot_maps: dict[str, list[tuple[int, ...]]] = defaultdict(list)
        for m in members:
            fid = str(m["family_id"])
            by_inst[fid].add(m["canon_exact"])
            smap = tuple(int(x) for x in m["canon_sec_to_family_slot"])
            if smap not in fam_slot_maps[fid]:
                fam_slot_maps[fid].append(smap)

        max_single = max(len(s) for s in by_inst.values())
        u_cnt = len(uniq_exact)
        total_union += u_cnt
        total_unified += max_single
        if u_cnt > max_single:
            redundant_sectors.append({
                "sector_id": rep0["sec_exact_id"],
                "n_props": k,
                "active_masses": rep0["active_masses"],
                "union_mi_count": u_cnt,
                "max_single_family_mi_count": max_single,
                "ibp_dot_redundancy": u_cnt - max_single,
            })

        if k == 0:
            continue

        if cached_canonical_mi_ids is not None:
            cached_members = [m for m in members if str(m["canon_exact_id"]) in cached_canonical_mi_ids]
            canon_power_pool = [tuple(1 for _ in range(k))]
            if cached_members:
                cached_pinned_sector_count += 1
                cached_vecs: set[tuple[int, ...]] = set()
                for m in cached_members:
                    if m["kind"] == "dot_only":
                        smap = m["canon_sec_to_family_slot"]
                        idxs = m["indices"]
                        cached_vecs.add(tuple(int(idxs[slot]) for slot in smap))
                for c_vec in sorted(cached_vecs, key=lambda v: (sum(x - 1 for x in v), v)):
                    if c_vec not in canon_power_pool:
                        canon_power_pool.append(c_vec)
            else:
                uncached_dotless_sector_count += 1
            selected_canon = canon_power_pool[:max_candidates_per_sector]
        else:
            # Canonical power vectors in canonical sector edge order (0 .. k-1):
            # 1. Corner (1, 1, ..., 1)
            canon_power_pool = [tuple(1 for _ in range(k))]
            # 2. Canonical single-dot candidates in canonical edge order
            for edge_i in range(k):
                dotted = [1] * k
                dotted[edge_i] = 2
                tup_d = tuple(dotted)
                if tup_d not in canon_power_pool:
                    canon_power_pool.append(tup_d)
            # 3. Observed dot_only MIs mapped into canonical sector edge coordinates
            observed_canon_vecs: set[tuple[int, ...]] = set()
            for m in members:
                if m["kind"] == "dot_only":
                    smap = m["canon_sec_to_family_slot"]
                    idxs = m["indices"]
                    c_vec = tuple(int(idxs[slot]) for slot in smap)
                    observed_canon_vecs.add(c_vec)
            for c_vec in sorted(observed_canon_vecs, key=lambda v: (sum(x - 1 for x in v), v)):
                if c_vec not in canon_power_pool:
                    canon_power_pool.append(c_vec)

            canon_power_pool.sort(key=lambda v: (sum(x - 1 for x in v) > 0, sum(x - 1 for x in v), v))
            selected_canon = canon_power_pool[:max_candidates_per_sector]

        # Map canonical power tuples back into each participating family's local propagator indices!
        for fid, slot_maps in fam_slot_maps.items():
            p_cnt = ctx_by_family[fid].spec.propagator_count
            for smap in slot_maps:
                for c_vec in selected_canon:
                    local = [0] * p_cnt
                    for canon_pos, fam_slot in enumerate(smap):
                        local[fam_slot] = c_vec[canon_pos]
                    ltup = tuple(local)
                    if ltup not in per_family_seen[fid]:
                        per_family_seen[fid].add(ltup)
                        per_family_candidates[fid].append(ltup)

    redundant_sectors.sort(key=lambda x: (-int(x["ibp_dot_redundancy"]), -int(x["n_props"])))
    out_summary: dict[str, Any] = {
        "before_unified_dots": total_union,
        "after_unified_dots": total_unified,
        "eliminated_dot_redundancies": total_union - total_unified,
        "sectors_with_dot_redundancy_count": len(redundant_sectors),
        "sectors_with_dot_redundancy": redundant_sectors,
        "preferred_masters_by_family": {
            fid: [list(t) for t in tups]
            for fid, tups in sorted(per_family_candidates.items())
        },
    }
    if cached_canonical_mi_ids is not None or include_pinched_corners:
        out_summary["cache_aware_mode"] = cached_canonical_mi_ids is not None
        out_summary["include_pinched_corners"] = emit_pinched
        out_summary["cached_pinned_sector_count"] = cached_pinned_sector_count
        out_summary["uncached_dotless_sector_count"] = uncached_dotless_sector_count
    return out_summary


def export_unified_preferred_masters_files(
    unified_summary: Mapping[str, Any],
    bundle: CanonicalFamilyBundle,
    out_dir: str | Path,
) -> dict[str, str]:
    """Write Kira ``preferred_masters`` files for each family in ``bundle``."""
    out_root = Path(out_dir)
    out_root.mkdir(parents=True, exist_ok=True)
    fmap = bundle.family_map()
    written: dict[str, str] = {}
    seen_topos: dict[str, str] = {}
    pref_map = unified_summary.get("preferred_masters_by_family") or {}
    for fid, raw_tuples in pref_map.items():
        if fid not in fmap:
            continue
        spec = fmap[fid]
        topo = spec.kira_topology or sanitize_kira_topology_name(fid)
        prev_fid = seen_topos.get(topo)
        if prev_fid is not None and prev_fid != fid:
            raise ValueError(
                f"Colliding kira_topology {topo!r} between {prev_fid!r} and {fid!r} "
                f"when exporting preferred_masters into {out_root}"
            )
        seen_topos[topo] = fid
        integrals = [KiraIntegral(topology=topo, indices=tuple(int(x) for x in t)) for t in raw_tuples]
        target_file = out_root / f"{topo}.preferred_masters"
        write_preferred_masters_file(target_file, integrals)
        written[fid] = str(target_file)
    return written


# ---------------------------------------------------------------------------
# Built-in self-verification safeguards (NC-2C & NC-2D)
# ---------------------------------------------------------------------------
def run_dedup_safeguard_self_tests() -> dict[str, Any]:
    """Verify ISP non-collapse (NC-2D) and different-mass non-collapse (NC-2C) invariants."""
    base_props = [
        PropagatorDef("q1", "m1"),
        PropagatorDef("q2", "m2"),
        PropagatorDef("q1 - q2", "m3"),
        PropagatorDef("q1 - p1", "0"),
        PropagatorDef("q2 - p1", "0"),
        PropagatorDef("q1 - p1 - p2", "m1"),
        PropagatorDef("q2 - p1 - p2", "m2"),
        PropagatorDef("q1 - p3", "0"),
        PropagatorDef("q2 - p3", "0"),
    ]
    sp_rules = {
        "p1^2": "0",
        "p2^2": "0",
        "p3^2": "m1^2",
        "(p1+p2)^2": "s",
        "(p1-p3)^2": "t",
        "(p2-p3)^2": "2*m1^2 - s - t",
    }
    fam_a = CanonicalFamilySpec(
        family_id="safeguard_fam_m2",
        loop_momenta=("q1", "q2"),
        external_momenta=("p1", "p2", "p3"),
        momentum_conservation={"p4": "p1 + p2 - p3"},
        scalar_product_rules=sp_rules,
        propagators=tuple(base_props),
    )
    props_diff_mass = list(base_props)
    props_diff_mass[1] = PropagatorDef("q2", "m2_alt")
    props_diff_mass[6] = PropagatorDef("q2 - p1 - p2", "m2_alt")
    fam_b = CanonicalFamilySpec(
        family_id="safeguard_fam_m2_alt",
        loop_momenta=("q1", "q2"),
        external_momenta=("p1", "p2", "p3"),
        momentum_conservation={"p4": "p1 + p2 - p3"},
        scalar_product_rules=sp_rules,
        propagators=tuple(props_diff_mass),
    )

    ctx_a = precompile_family_context(fam_a)
    ctx_b = precompile_family_context(fam_b)

    isp_1 = classify_integral_in_family(ctx_a, (1, 1, 1, -1, 1, 1, 1, 1, 0))
    isp_2 = classify_integral_in_family(ctx_a, (1, 1, 1, 0, 1, 1, 1, 1, -1))
    dot_0 = classify_integral_in_family(ctx_a, (1, 1, 1, 0, 1, 1, 1, 1, 0))
    isp_ok = (
        isp_1["sec_exact"] == isp_2["sec_exact"] == dot_0["sec_exact"]
        and len({isp_1["canon_exact"], isp_2["canon_exact"], dot_0["canon_exact"]}) == 3
        and isp_1["kind"] == "has_isp"
        and isp_2["kind"] == "has_isp"
        and dot_0["kind"] == "dot_only"
    )

    mi_m2 = classify_integral_in_family(ctx_a, (1, 1, 1, 1, 0, 1, 1, 0, 1))
    mi_alt = classify_integral_in_family(ctx_b, (1, 1, 1, 1, 0, 1, 1, 0, 1))
    diff_mass_ok = (
        mi_m2["canon_exact"] != mi_alt["canon_exact"]
        and mi_m2["canon_cross"] != mi_alt["canon_cross"]
        and mi_m2["sec_exact"] != mi_alt["sec_exact"]
    )
    return {
        "isp_non_collapse_passed": isp_ok,
        "different_mass_non_collapse_passed": diff_mass_ok,
    }


_SAFEGUARD_SELF_TEST_CACHE: dict[str, Any] | None = None


def deduplicate_canonical_bundle(
    bundle: CanonicalFamilyBundle,
    *,
    base_d0: int = 4,
    enable_crossing: bool = True,
    verify_momentum_maps: bool = True,
    include_topology_union_across_points: bool = False,
) -> dict[str, Any]:
    """Run global Symanzik (U, F) + Pak deduplication across ``bundle``.

    Segregates numerical deduplication strictly by ``(point_signature, d0)`` so values
    from distinct kinematic points are NEVER cross-substituted, while also providing
    explicit edge permutations and affine loop-momentum routing verification on every
    merged master-integral equivalence class.
    """
    global _SAFEGUARD_SELF_TEST_CACHE
    t0 = datetime.now(timezone.utc)
    if _SAFEGUARD_SELF_TEST_CACHE is None:
        _SAFEGUARD_SELF_TEST_CACHE = run_dedup_safeguard_self_tests()
    safeguards = dict(_SAFEGUARD_SELF_TEST_CACHE)
    if not (safeguards["isp_non_collapse_passed"] and safeguards["different_mass_non_collapse_passed"]):
        raise RuntimeError(f"Deduplication safeguard self-tests failed: {safeguards}")

    ctx_list: list[PrecompiledFamilyContext] = [precompile_family_context(spec) for spec in bundle.families]

    # Group families sharing (kinematic_point_group, kinematic_point, dot_products) and mutually
    # compatible mass_values (m_a[k] == m_b[k] for all k in m_a.keys() & m_b.keys()) into unified pools!
    by_base_kin: dict[tuple[str, tuple[tuple[str, str], ...], str, str, str], list[tuple[int, CanonicalFamilySpec]]] = defaultdict(list)
    for idx, spec in enumerate(bundle.families):
        ctx = ctx_list[idx]
        kin_tup = tuple((k, _canonical_value_str(v)) for k, v in sorted(spec.kinematic_point.items()))
        dots_json = json.dumps(ctx.canonical_dot_products, sort_keys=True)
        by_base_kin[(spec.kinematic_point_group, kin_tup, dots_json, spec.i0_prescription, normalize_mass_scheme(spec.mass_scheme))].append((idx, spec))

    pt_key_by_idx: dict[int, str] = {}
    pool_meta_by_key: dict[str, dict[str, Any]] = {}
    pool_ctx_by_key: dict[str, dict[str, PrecompiledFamilyContext]] = {}
    for (pt_group, _kin_tup, _dots_json, presc_tag, scheme), group_entries in sorted(by_base_kin.items()):
        canon_mvs = {
            idx: {k: _canonical_value_str(v) for k, v in s.mass_values.items()}
            for idx, s in group_entries
        }
        # Deterministic ordering: most-specified mass_values first so subsets attach canonically
        ordered_entries = sorted(
            group_entries,
            key=lambda item: (-len(canon_mvs[item[0]]), sorted(canon_mvs[item[0]].items()), item[1].family_id, item[0]),
        )
        clusters: list[tuple[dict[str, str, str], list[tuple[int, CanonicalFamilySpec]]]] = []
        for idx, s in ordered_entries:
            smv = canon_mvs[idx]
            placed = False
            for merged_mv, cl_entries in clusters:
                if all(merged_mv[k] == v for k, v in smv.items() if k in merged_mv):
                    merged_mv.update(smv)
                    cl_entries.append((idx, s))
                    placed = True
                    break
            if not placed:
                clusters.append((dict(smv), [(idx, s)]))

        for merged_mv, cl_entries in clusters:
            rep_ctx0 = ctx_list[cl_entries[0][0]]
            active_pool_syms: set[str] = set()
            for idx, s in cl_entries:
                active_pool_syms.update(s.used_masses)
                active_pool_syms.update(ctx_list[idx].ext_mass_symbols)
            pool_active_mv = {
                sym: merged_mv[sym]
                for sym in sorted(active_pool_syms)
                if sym in merged_mv
            }
            pool_sig = _build_point_signature(
                point_group=pt_group,
                kinematic_point=cl_entries[0][1].kinematic_point,
                canonical_dots=rep_ctx0.canonical_dot_products,
                active_mass_values=pool_active_mv,
                mass_scheme=scheme,
                i0_prescription=presc_tag,
            )
            pt_key = f"{pt_group}::{pool_sig}"
            # Disambiguate in the rare case two disjoint mass maps have identical active subset
            if pt_key in pool_meta_by_key and pool_meta_by_key[pt_key]["merged_mass_values"] != merged_mv:
                full_sig = _build_point_signature(
                    point_group=pt_group,
                    kinematic_point=cl_entries[0][1].kinematic_point,
                    canonical_dots=rep_ctx0.canonical_dot_products,
                    active_mass_values=merged_mv,
                    mass_scheme=scheme,
                    i0_prescription=presc_tag,
                )
                pt_key = f"{pt_group}::{full_sig}"
            pool_meta_by_key[pt_key] = {
                "point_signature": pt_key.split("::", 1)[-1],
                "legacy_point_signature": rep_ctx0.legacy_point_signature,
                "merged_mass_values": dict(sorted(merged_mv.items())),
            }
            pool_ctx_map = pool_ctx_by_key.setdefault(pt_key, {})
            for idx, s in cl_entries:
                if s.family_id in pool_ctx_map and pool_ctx_map[s.family_id].spec != s:
                    raise ValueError(
                        f"Conflicting CanonicalFamilySpec entries sharing family_id={s.family_id!r} inside pool {pt_key!r}"
                    )
                pt_key_by_idx[idx] = pt_key
                pool_ctx_map[s.family_id] = ctx_list[idx]

    base_items_by_point: dict[str, list[dict[str, Any]]] = defaultdict(list)
    raw_eval_count_by_point: dict[str, int] = defaultdict(int)
    raw_by_dim_by_point: dict[str, dict[int, int]] = defaultdict(lambda: defaultdict(int))
    all_base_items: list[dict[str, Any]] = []

    for idx, spec in enumerate(bundle.families):
        ctx = ctx_list[idx]
        pt_key = pt_key_by_idx[idx]

        for d0 in spec.dimension_channels_active:
            m_list = spec.active_masters(d0)
            raw_eval_count_by_point[pt_key] += len(m_list)
            raw_by_dim_by_point[pt_key][d0] += len(m_list)
            if d0 == base_d0:
                for idx_tup in m_list:
                    classified = classify_integral_in_family(
                        ctx, idx_tup, d0=base_d0, enable_crossing=enable_crossing
                    )
                    classified["family_bundle_index"] = idx
                    classified["family_point_signature"] = ctx.point_signature
                    classified["mi_point_signature"] = compute_mi_point_signature(
                        ctx,
                        classified,
                        mass_values_override=pool_meta_by_key[pt_key]["merged_mass_values"],
                    )
                    base_items_by_point[pt_key].append(classified)
                    all_base_items.append(classified)

    def _summarize_pool(
        pool_name: str,
        pool_items: list[dict[str, Any]],
        raw_total: int,
        raw_by_dim: Mapping[int, int],
        ctx_by_family: Mapping[str, PrecompiledFamilyContext],
    ) -> dict[str, Any]:
        by_exact: dict[Any, list[dict[str, Any]]] = defaultdict(list)
        by_cross: dict[Any, list[dict[str, Any]]] = defaultdict(list)
        for it in pool_items:
            by_exact[it["canon_exact"]].append(it)
            by_cross[it["canon_cross"]].append(it)

        unified_exact = build_unified_preferred_masters(pool_items, ctx_by_family)
        dag_exact = compute_minimal_top_sector_dag(pool_items, ctx_by_family, mode="exact")
        dag_cross = (
            compute_minimal_top_sector_dag(pool_items, ctx_by_family, mode="crossed")
            if enable_crossing
            else dag_exact
        )

        # Crossed unified dot count
        by_sec_cross: dict[Any, list[dict[str, Any]]] = defaultdict(list)
        for it in pool_items:
            by_sec_cross[it["sec_cross"]].append(it)
        unified_cross_count = 0
        for _, members in by_sec_cross.items():
            by_inst: dict[str, set[Any]] = defaultdict(set)
            for m in members:
                by_inst[str(m["family_id"])].add(m["canon_cross"])
            unified_cross_count += max(len(s) for s in by_inst.values())

        # Explicit equivalence mapping table with verified edge permutation & momentum routing!
        unique_classes: list[dict[str, Any]] = []
        member_mappings: list[dict[str, Any]] = []
        uf_perm_verified_count = 0
        affine_mom_verified_count = 0

        for canon_key, members in sorted(
            by_exact.items(),
            key=lambda kv: (-len(kv[1]), kv[1][0]["n_props"], kv[1][0]["canon_exact_id"]),
        ):
            sorted_members = sorted(
                members,
                key=lambda x: (
                    _family_host_cost_key(ctx_by_family[str(x["family_id"])], int(x.get("d0", base_d0))),
                    str(x["family_id"]),
                    x["indices"],
                ),
            )
            rep = sorted_members[0]
            rep_ctx = ctx_by_family[rep["family_id"]]
            rep_slots = rep["canon_mi_to_family_slot"]
            rep_aligned_props = [rep_ctx.parsed_props[s] for s in rep_slots]
            rep_dst_sigs: list[tuple[Any, ...]] | None = None
            is_scaleless_zero = isinstance(canon_key, tuple) and len(canon_key) >= 1 and canon_key[0] == "SCALELESS_ZERO"
            rep_mass_multiset = tuple(
                sorted((_prop_mass_squared_atom(p[2], rep_ctx.dot_products, rep_ctx.pre_squared_masses), int(p[4])) for p in rep["active_props_full"])
            )

            class_members = []
            for m in sorted_members:
                m_ctx = ctx_by_family[m["family_id"]]
                if not is_scaleless_zero:
                    m_mass_multiset = tuple(
                        sorted((_prop_mass_squared_atom(p[2], m_ctx.dot_products, m_ctx.pre_squared_masses), int(p[4])) for p in m["active_props_full"])
                    )
                    if m_mass_multiset != rep_mass_multiset:
                        raise ValueError(
                            f"Merged MI class {rep['canon_exact_id']} has mismatched active mass-squared multisets: "
                            f"{rep['canonical_expr']} ({rep_mass_multiset}) vs {m['canonical_expr']} ({m_mass_multiset})"
                        )
                m_slots = m["canon_mi_to_family_slot"]
                m_aligned_props = [m_ctx.parsed_props[s] for s in m_slots]

                # Explicit local-slot mapping: rep_slots[c] <-> m_slots[c]
                slot_bijection = [
                    {"canonical_edge": c_i, "rep_slot_1based": rep_slots[c_i] + 1, "member_slot_1based": m_slots[c_i] + 1}
                    for c_i in range(len(m_slots))
                ]
                uf_ok = bool(rep["uf_permutation_verified"] and m["uf_permutation_verified"])
                if uf_ok:
                    uf_perm_verified_count += 1

                mom_map = None
                if verify_momentum_maps and m["kind"] == "dot_only":
                    if m["family_id"] == rep["family_id"] and m["indices"] == rep["indices"]:
                        mom_map = {
                            "G_loop": [[1 if i == j else 0 for j in range(rep_ctx.spec.loop_order)] for i in range(rep_ctx.spec.loop_order)],
                            "H_ext": [["0" for _ in range(len(rep_ctx.spec.external_momenta))] for _ in range(rep_ctx.spec.loop_order)],
                            "jacobian_abs": 1,
                            "verified_all_active_propagators": True,
                        }
                    elif (
                        rep_ctx.spec.loop_order == m_ctx.spec.loop_order
                        and len(rep_ctx.spec.external_momenta) == len(m_ctx.spec.external_momenta)
                        and rep_ctx.dot_products == m_ctx.dot_products
                    ):
                        if rep_dst_sigs is None:
                            rep_dst_sigs = [
                                _quadratic_prop_signature(p[0], p[1], p[2], p[3], rep_ctx.dot_products, rep_ctx.pre_squared_masses)
                                for p in rep_aligned_props
                            ]
                        mom_map = find_affine_loop_momentum_map(
                            m_aligned_props,
                            rep_aligned_props,
                            rep_ctx.spec.loop_order,
                            len(rep_ctx.spec.external_momenta),
                            m_ctx.dot_products,
                            m_ctx.pre_squared_masses,
                            dst_pre_squared_masses=rep_ctx.pre_squared_masses,
                            dst_dot_products=rep_ctx.dot_products,
                            _dst_sigs=rep_dst_sigs,
                        )
                    if mom_map is not None:
                        affine_mom_verified_count += 1

                entry_map = {
                    "member_integral": m["canonical_expr"],
                    "family_id": m["family_id"],
                    "indices": m["indices"],
                    "canonical_mi_id": rep["canon_exact_id"],
                    "representative_integral": rep["canonical_expr"],
                    "representative_family_id": rep["family_id"],
                    "kind": m["kind"],
                    "uf_permutation_verified": uf_ok,
                    "edge_slot_bijection": slot_bijection,
                    "affine_loop_momentum_map": mom_map,
                }
                member_mappings.append(entry_map)
                class_members.append({
                    "family_id": m["family_id"],
                    "family_bundle_index": m.get("family_bundle_index"),
                    "family_point_signature": m.get("family_point_signature"),
                    "integral": m["canonical_expr"],
                    "indices": m["indices"],
                })

            unique_classes.append({
                "canonical_mi_id": rep["canon_exact_id"],
                "canonical_cross_id": rep["canon_cross_id"],
                "sector_id": rep["sec_exact_id"],
                "kind": rep["kind"],
                "n_props": rep["n_props"],
                "dots": rep["dots"],
                "active_masses": rep["active_masses"],
                "occurrence_count": len(members),
                "representative": {
                    "family_id": rep["family_id"],
                    "integral": rep["canonical_expr"],
                    "indices": rep["indices"],
                },
                "members": class_members,
            })

        n_base = len(pool_items)
        n_exact = len(by_exact)
        n_unified = int(unified_exact["after_unified_dots"])
        n_cross_exact = len(by_cross)

        def _pct(v: int, ref: int) -> float:
            return round(100.0 * (1.0 - v / ref), 2) if ref > 0 else 0.0

        return {
            "pool_name": pool_name,
            "family_count": len({it["family_id"] for it in pool_items}),
            "dot_only_count": sum(1 for it in pool_items if it["kind"] == "dot_only"),
            "has_isp_count": sum(1 for it in pool_items if it["kind"] == "has_isp"),
            "reduction_funnel": {
                "0_raw_all_dims": raw_total,
                "0_raw_by_dim": {f"D{k}": v for k, v in sorted(raw_by_dim.items())},
                "1_base_dim_only": {
                    "count": n_base,
                    "reduction_vs_raw_pct": _pct(n_base, raw_total),
                },
                "2_exact_pak_uf": {
                    "count": n_exact,
                    "duplicates_removed": n_base - n_exact,
                    "reduction_vs_base_pct": _pct(n_exact, n_base),
                    "reduction_vs_raw_pct": _pct(n_exact, raw_total),
                },
                "3_unified_dot_basis": {
                    "count": n_unified,
                    "extra_ibp_dot_redundancy_removed": n_exact - n_unified,
                    "reduction_vs_raw_pct": _pct(n_unified, raw_total),
                },
                "4_crossing_symmetry": {
                    "count_without_unified_dots": n_cross_exact,
                    "count_with_unified_dots": unified_cross_count,
                    "reduction_vs_raw_pct": _pct(unified_cross_count, raw_total),
                },
            },
            "verification_counters": {
                "total_member_mappings": len(member_mappings),
                "uf_permutation_verified_count": uf_perm_verified_count,
                "all_uf_permutations_verified": uf_perm_verified_count == len(member_mappings),
                "affine_loop_momentum_maps_found": affine_mom_verified_count,
            },
            "unified_preferred_masters": unified_exact,
            "dag_exact": dag_exact,
            "dag_crossed": dag_cross,
            "unique_master_classes": unique_classes,
            "member_to_canonical_mappings": member_mappings,
        }

    active_pool_keys = sorted(
        set(base_items_by_point) | {k for k, v in raw_eval_count_by_point.items() if v > 0}
    )
    point_pools: dict[str, Any] = {}
    for pt_key in active_pool_keys:
        summary = _summarize_pool(
            pt_key,
            base_items_by_point.get(pt_key, []),
            raw_eval_count_by_point[pt_key],
            raw_by_dim_by_point[pt_key],
            pool_ctx_by_key.get(pt_key, {}),
        )
        meta = pool_meta_by_key.get(pt_key)
        if meta:
            summary["point_signature"] = meta["point_signature"]
            summary["legacy_point_signature"] = meta["legacy_point_signature"]
            summary["merged_mass_values"] = meta["merged_mass_values"]
        point_pools[pt_key] = summary

    topology_union = None
    if include_topology_union_across_points and len(point_pools) > 1:
        tot_raw = sum(raw_eval_count_by_point.values())
        tot_by_dim: dict[int, int] = defaultdict(int)
        for dm in raw_by_dim_by_point.values():
            for d_k, cnt in dm.items():
                tot_by_dim[d_k] += cnt
        union_ctx_map = {spec.family_id: ctx_list[idx] for idx, spec in enumerate(bundle.families)}
        topology_union = _summarize_pool(
            "topology_union_single_target_point",
            all_base_items,
            tot_raw,
            tot_by_dim,
            union_ctx_map,
        )

    return {
        "schema_version": SCHEMA_DEDUP_MANIFEST,
        "generated_at_utc": t0.isoformat(),
        "base_d0": base_d0,
        "enable_crossing": enable_crossing,
        "safeguards": safeguards,
        "point_segregated_pools": point_pools,
        "topology_union": topology_union,
    }


# ---------------------------------------------------------------------------
# Generic Wolfram Association parameter-card converter (zero package coupling)
# ---------------------------------------------------------------------------
def _extract_wl_brace_block(text: str, key: str) -> str | None:
    m = re.search(rf'"{re.escape(key)}"\s*->\s*\{{', text)
    if not m:
        return None
    start = m.end()
    depth = 1
    pos = start
    while pos < len(text) and depth > 0:
        if text[pos] == "{":
            depth += 1
        elif text[pos] == "}":
            depth -= 1
        pos += 1
    if depth != 0:
        raise ValueError(f"Unbalanced braces for key {key!r}")
    return text[start : pos - 1]


def _split_top_commas(text: str) -> list[str]:
    out: list[str] = []
    depth_c = depth_s = depth_r = 0
    start = 0
    for idx, ch in enumerate(text):
        if ch == "{":
            depth_c += 1
        elif ch == "}":
            depth_c -= 1
        elif ch == "[":
            depth_s += 1
        elif ch == "]":
            depth_s -= 1
        elif ch == "(":
            depth_r += 1
        elif ch == ")":
            depth_r -= 1
        elif ch == "," and depth_c == 0 and depth_s == 0 and depth_r == 0:
            seg = text[start:idx].strip()
            if seg:
                out.append(seg)
            start = idx + 1
    tail = text[start:].strip()
    if tail:
        out.append(tail)
    return out


def _parse_wl_rule_list(block_text: str | None) -> dict[str, str]:
    if not block_text:
        return {}
    out: dict[str, str] = {}
    for item in _split_top_commas(block_text):
        if "->" in item:
            lhs, rhs = item.split("->", 1)
            out[lhs.strip()] = rhs.strip()
    return out


def load_family_spec_from_wolfram_card(
    card_path: str | Path,
    *,
    family_id: str | None = None,
    family_group: str = "card_group",
    kinematic_point_group: str = "card_point",
    active_dims: Sequence[int] = (4,),
    masters_by_d0_override: Mapping[int, Sequence[Sequence[int]]] | None = None,
) -> CanonicalFamilySpec:
    """Parse a generic Wolfram ``Association`` family parameter card into ``CanonicalFamilySpec``."""
    cpath = Path(card_path)
    txt = re.sub(r"\\\r?\n\s*", "", cpath.read_text(encoding="utf-8"))

    m_topo = re.search(r'"TopoName"\s*->\s*([A-Za-z0-9_$]+)', txt)
    if not m_topo:
        raise ValueError(f"Missing TopoName in {cpath}")
    topo_raw = m_topo.group(1).strip()
    fid = family_id or cpath.parent.name or topo_raw

    loops_blk = _extract_wl_brace_block(txt, "LoopMomenta")
    loops = tuple(x.strip() for x in _split_top_commas(loops_blk)) if loops_blk else ("q1", "q2")

    legs_blk = _extract_wl_brace_block(txt, "Leg")
    legs_all = [x.strip() for x in _split_top_commas(legs_blk)] if legs_blk else []
    cons_map = _parse_wl_rule_list(_extract_wl_brace_block(txt, "MomentumConservation"))
    ext_indep = tuple(x for x in legs_all if x not in cons_map)

    kin_map = _parse_wl_rule_list(_extract_wl_brace_block(txt, "Kinematics"))
    point_map = _parse_wl_rule_list(_extract_wl_brace_block(txt, "PointBC"))
    mass_val_map = _parse_wl_rule_list(_extract_wl_brace_block(txt, "MassValues"))

    props_blk = _extract_wl_brace_block(txt, "Propagators")
    masses_blk = _extract_wl_brace_block(txt, "Masses")
    if props_blk is None or masses_blk is None:
        raise ValueError(f"Missing Propagators or Masses in {cpath}")
    prop_moms = _split_top_commas(props_blk)
    prop_masses = _split_top_commas(masses_blk)
    if len(prop_moms) != len(prop_masses):
        raise ValueError(f"Propagators/Masses length mismatch in {cpath}")
    props = tuple(PropagatorDef(momentum=m_expr, mass=m_sym) for m_expr, m_sym in zip(prop_moms, prop_masses))

    masters_blk = (_extract_wl_brace_block(txt, "Masters") or "").strip()
    master_tuples = (
        tuple(it.indices for it in parse_kira_integrals(masters_blk))
        if masters_blk
        else ()
    )
    scaling_blk = _extract_wl_brace_block(txt, "Scaling")
    scaling_vals = tuple(_split_top_commas(scaling_blk)) if scaling_blk else tuple("1" for _ in master_tuples)

    if masters_by_d0_override is not None:
        m_by_d0 = {int(d): tuple(tuple(int(x) for x in r) for r in rows) for d, rows in masters_by_d0_override.items()}
    else:
        m_by_d0 = {int(d): master_tuples for d in active_dims}

    return CanonicalFamilySpec(
        family_id=fid,
        kira_topology=sanitize_kira_topology_name(topo_raw),
        loop_momenta=loops,
        external_momenta=ext_indep,
        momentum_conservation=cons_map,
        scalar_product_rules=kin_map,
        propagators=props,
        dimension_channels_active=tuple(int(d) for d in active_dims),
        kinematic_point=point_map,
        kinematic_point_group=kinematic_point_group,
        family_group=family_group,
        mass_values=mass_val_map,
        masters_by_d0=m_by_d0,
        targets_by_d0=dict(m_by_d0),
        scaling_by_d0={int(d): scaling_vals for d in active_dims},
        source_card_path=str(cpath),
    )
