"""Backend-agnostic AmplitudeBackend ABC and Canonical Amplitude IR 4-piece contract.

Directly reuses WS-2B's validated downstream IR data structures from
``hep_agent.integral_dedup`` (``PropagatorDef``, ``CanonicalFamilySpec``,
``CanonicalFamilyBundle``, ``SCHEMA_CANONICAL_FAMILIES``, ``SCHEMA_CANONICAL_TARGETS``)
and ``hep_agent.series_assembler`` (``FamilyAssemblyInput``) so WS-1 output feeds
directly into WS-2B deduplication, Kira reduction, Tarasov dimension shifting,
AMFlow2 solving, and 320-digit Laurent series assembly with zero glue code.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
import ast
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from fractions import Fraction
import hashlib
import json
from pathlib import Path
import re
from typing import Any

from ..integral_dedup import (
    CanonicalFamilyBundle,
    CanonicalFamilySpec,
    PropagatorDef,
    SCHEMA_CANONICAL_FAMILIES,
    SCHEMA_CANONICAL_TARGETS,
    parse_linear_combination,
    sanitize_kira_topology_name,
    solve_external_dot_products,
)
from ..paths import atomic_json, read_json
from ..process_spec import ProcessCalculationSpec
from ..series_assembler import FamilyAssemblyInput

SCHEMA_DIAGRAMS_MANIFEST = "hep_agent.canonical_diagrams_manifest.v1"
SCHEMA_BORN_REFERENCE = "hep_agent.canonical_born_reference.v1"
SCHEMA_SCALAR_INTERFERENCES = "hep_agent.canonical_scalar_interferences.v1"
CANON_INT_HEAD = "CanonInt"

# Strict whitelist of non-System symbols allowed inside canonical_scalar_interferences/dim{4,6,8}/*.m
CANONICAL_IR_WHITELIST_SYMBOLS: frozenset[str] = frozenset(
    {
        # Canonical scalar integral head
        "CanonInt",
        # Wolfram System arithmetic / containers
        "Plus",
        "Times",
        "Power",
        "Rational",
        "Complex",
        "Integer",
        "List",
        "Rule",
        "RuleDelayed",
        "Association",
        "Pi",
        "I",
        "Sqrt",
        "E",
        "Log",
        # Dimensional & renormalization scale symbols
        "eps",
        "muR",
        # Standard Mandelstam invariants
        "s",
        "t",
        "u",
        # Electroweak & QCD couplings + Weinberg mixing angles (and CMS conjugates)
        "EL",
        "GS",
        "sw",
        "cw",
        "swC",
        "cwC",
        # Colour & flavour algebra
        "IndexDelta",
        "SUNT",
        "CKM",
        "CKMC",
        "CA",
        "CF",
        "TF",
        "Nc",
        "o1",
        "o2",
        # Standard Model masses & CMS conjugates
        "mw",
        "mz",
        "mh",
        "mwC",
        "mzC",
        "mhC",
        "me",
        "mm",
        "ml",
        "mu",
        "md",
        "mc",
        "ms",
        "mb",
        "mt",
        # Symbolic gauge parameters
        "xiQ",
        "xiBG",
        "xiG",
        # Standard 1-loop & 2-loop counterterm symbols (and CMS conjugates)
        "dZe1",
        "de1",
        "dSW1",
        "dCW1",
        "dSWsq1",
        "dCWsq1",
        "dMWsq1",
        "dMZsq1",
        "dMHsq1",
        "dT1",
        "dZAA1",
        "dZAZ1",
        "dZZA1",
        "dZZZ1",
        "dZW1",
        "dZH1",
        "dWFZ1",
        "dWFW1",
        "dWFH1",
        "dWFAZ1",
        "dZGG1",
        "dZgs1",
        "dMf1",
        "dZfL1",
        "dZfR1",
        "dCKM1",
        "dCKMC1",
        "dZe2",
        "de2",
        "dSW2",
        "dCW2",
        "dSWsq2",
        "dCWsq2",
        "dMWsq2",
        "dMZsq2",
        "dMHsq2",
        "dT2",
        "dZAA2",
        "dZAZ2",
        "dZZA2",
        "dZZZ2",
        "dZW2",
        "dZH2",
        "dWFZ2",
        "dWFW2",
        "dWFH2",
        "dWFAZ2",
        "dZGG2",
        "dZgs2",
        "dMf2",
        "dZfL2",
        "dZfR2",
        "dCKM2",
        "dCKMC2",
        "dMWsq1C",
        "dMZsq1C",
        "dMHsq1C",
        "dMf1C",
        "dZAA1C",
        "dZAZ1C",
        "dZZZ1C",
        "dZW1C",
        "dZH1C",
        "dZfL1C",
        "dZfR1C",
        "dSWsq1C",
        "de1C",
        "dMWsq2C",
        "dMZsq2C",
        "dMHsq2C",
        "dMf2C",
        "dZAA2C",
        "dZAZ2C",
        "dZZZ2C",
        "dZW2C",
        "dZH2C",
        "dZfL2C",
        "dZfR2C",
        "dSWsq2C",
        "de2C",
    }
)

# Forbidden raw backend / front-end symbols that must NEVER appear in canonical IR outputs.
_FORBIDDEN_CANONICAL_IR_TOKENS: tuple[str, ...] = (
    "user" + "Integral",
    "Kira" + "Propagator",
    "Prop" + "List",
    "SP" + "List",
    "SPq" + "List",
    "Inactive" + "DimCT",
    "FeynArts`",
    "FormCalc`",
    ("AB" + "ISS`"),
    ("Ab" + "iss`"),
    ("ab" + "iss`"),
    "Private`",
)


# ---------------------------------------------------------------------------
# Explicit Error Types (negative controls & invariants)
# ---------------------------------------------------------------------------
class TopologyClosureError(ValueError):
    """Raised when subsector diagram partitions fail exact closure against total diagrams (NC-1A)."""


class CanonicalIRRoundtripError(ValueError):
    """Raised when CanonInt inverse propagator reconstruction fails exact zero residual (NC-1B)."""


class CanonicalIRLeakageError(ValueError):
    """Raised when backend-private or non-whitelisted symbols leak into canonical IR files."""


class UpstreamImmutabilityError(RuntimeError):
    """Raised when an execution step mutates any upstream artifact in place."""


# ---------------------------------------------------------------------------
# Hash & Snapshot Utilities
# ---------------------------------------------------------------------------
def sha256_file(path: str | Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def snapshot_file_hashes(paths: Iterable[str | Path]) -> dict[str, str]:
    """Record SHA-256 hashes of existing files for immutability verification."""
    out: dict[str, str] = {}
    for raw in paths:
        p = Path(raw)
        if p.is_file():
            out[str(p.resolve())] = sha256_file(p)
    return out


def verify_upstream_immutability(before: Mapping[str, str]) -> dict[str, Any]:
    """Assert that every recorded upstream file still exists with the identical SHA-256."""
    mutated: list[dict[str, Any]] = []
    for path_str, old_hash in sorted(before.items()):
        p = Path(path_str)
        if not p.is_file():
            mutated.append({"path": path_str, "before": old_hash, "after": None, "reason": "deleted"})
            continue
        new_hash = sha256_file(p)
        if new_hash != old_hash:
            mutated.append({"path": path_str, "before": old_hash, "after": new_hash, "reason": "modified"})
    if mutated:
        raise UpstreamImmutabilityError(f"Upstream artifacts mutated in place: {mutated}")
    return {"passed": True, "checked_files": len(before), "mutated": []}


# ---------------------------------------------------------------------------
# Topology Closure Verification (G1-2 & NC-1A)
# ---------------------------------------------------------------------------
def verify_topology_closure(manifest: Mapping[str, Any]) -> dict[str, Any]:
    """Verify exact disjointness and completeness of subsector partitions against totals.

    Raises ``TopologyClosureError`` on any missing, extra, or duplicate diagram index
    or any mismatch between ``sum(subsector.diagram_count)`` and the category total.
    """
    if not isinstance(manifest, Mapping):
        raise TopologyClosureError("Manifest must be a mapping")
    if manifest.get("schema_version") != SCHEMA_DIAGRAMS_MANIFEST:
        raise TopologyClosureError(
            f"Unexpected manifest schema_version: {manifest.get('schema_version')!r}"
        )

    counts = manifest.get("diagram_counts")
    subsectors = manifest.get("subsectors")
    if not isinstance(counts, Mapping) or not isinstance(subsectors, Sequence):
        raise TopologyClosureError("Manifest missing 'diagram_counts' or 'subsectors'")

    expected_by_category: dict[str, int] = {}
    if "loop_1pi_total" in counts:
        expected_by_category["1pi"] = int(counts["loop_1pi_total"])
    if "loop_1pr_total" in counts:
        expected_by_category["1pr"] = int(counts["loop_1pr_total"])
    ct_by_order = counts.get("ct_by_order") or {}
    if isinstance(ct_by_order, Mapping):
        for ord_key, val in sorted(ct_by_order.items()):
            expected_by_category[f"ct{ord_key}"] = int(val)

    by_cat: dict[str, list[Mapping[str, Any]]] = {k: [] for k in expected_by_category}
    for sub in subsectors:
        if not isinstance(sub, Mapping):
            raise TopologyClosureError(f"Invalid subsector entry: {sub!r}")
        cat = str(sub.get("category", "")).strip()
        if cat not in by_cat:
            raise TopologyClosureError(f"Subsector {sub.get('subsector_id')!r} declares unknown category {cat!r}")
        by_cat[cat].append(sub)

    category_reports: dict[str, dict[str, Any]] = {}
    total_expected = 0
    total_subsector_sum = 0
    all_missing: dict[str, list[int]] = {}
    all_duplicates: dict[str, list[int]] = {}
    all_extra: dict[str, list[int]] = {}

    for cat, expected_n in sorted(expected_by_category.items()):
        total_expected += expected_n
        seen: list[int] = []
        sub_sum = 0
        for sub in by_cat[cat]:
            sid = str(sub.get("subsector_id", ""))
            d_cnt = int(sub.get("diagram_count", -1))
            d_idxs = [int(i) for i in (sub.get("diagram_indices") or [])]
            if d_cnt < 0 or len(d_idxs) != d_cnt:
                raise TopologyClosureError(
                    f"Subsector {sid!r} (category={cat}): diagram_count={d_cnt} != len(diagram_indices)={len(d_idxs)}"
                )
            sub_sum += d_cnt
            seen.extend(d_idxs)
        total_subsector_sum += sub_sum

        seen_counts: dict[int, int] = {}
        for idx in seen:
            seen_counts[idx] = seen_counts.get(idx, 0) + 1
        dups = sorted(k for k, c in seen_counts.items() if c > 1)
        expected_set = set(range(1, expected_n + 1))
        seen_set = set(seen)
        missing = sorted(expected_set - seen_set)
        extra = sorted(seen_set - expected_set)

        if dups:
            all_duplicates[cat] = dups
        if missing:
            all_missing[cat] = missing
        if extra:
            all_extra[cat] = extra

        category_reports[cat] = {
            "expected_total": expected_n,
            "subsector_sum": sub_sum,
            "subsector_count": len(by_cat[cat]),
            "duplicate_indices": dups,
            "missing_indices": missing,
            "extra_indices": extra,
            "closed": (sub_sum == expected_n and not dups and not missing and not extra),
        }

    # Also verify loop_total == loop_1pi_total + loop_1pr_total when present
    if "loop_total" in counts:
        loop_expected = int(counts["loop_total"])
        loop_parts = int(counts.get("loop_1pi_total", 0)) + int(counts.get("loop_1pr_total", 0))
        if loop_expected != loop_parts:
            raise TopologyClosureError(
                f"Loop total mismatch: loop_total={loop_expected} != loop_1pi_total + loop_1pr_total ({loop_parts})"
            )

    failures = [cat for cat, rep in category_reports.items() if not rep["closed"]]
    if failures or total_subsector_sum != total_expected:
        raise TopologyClosureError(
            f"Topology partition closure violated in categories={failures}: "
            f"expected_total={total_expected}, subsector_sum={total_subsector_sum}, "
            f"missing={all_missing}, duplicates={all_duplicates}, extra={all_extra}"
        )

    return {
        "passed": True,
        "expected_total": total_expected,
        "subsector_sum": total_subsector_sum,
        "categories": category_reports,
        "duplicate_diagram_indices": [],
        "missing_diagram_indices": [],
        "extra_diagram_indices": [],
    }


# ---------------------------------------------------------------------------
# Canonical Scalar Interference (.m) Whitelist & Zero-Leakage Auditor
# ---------------------------------------------------------------------------
def _strip_wl_comments(text: str) -> str:
    out: list[str] = []
    depth = 0
    in_str = False
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        nxt = text[i + 1] if i + 1 < n else ""
        if in_str:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(nxt)
                i += 2
                continue
            if ch == '"':
                in_str = False
            i += 1
            continue
        if depth > 0:
            if ch == "\n":
                out.append("\n")
                i += 1
                continue
            if ch == "(" and nxt == "*":
                depth += 1
                i += 2
                continue
            if ch == "*" and nxt == ")":
                depth -= 1
                i += 2
                continue
            i += 1
            continue
        if ch == "(" and nxt == "*":
            depth += 1
            i += 2
            continue
        if ch == '"':
            in_str = True
            out.append(ch)
            i += 1
            continue
        out.append(ch)
        i += 1
    return "".join(out)


_CANON_INT_CALL_RE = re.compile(
    r'\bCanonInt\s*\[\s*"([^"]+)"\s*,\s*\{([^{}]*)\}\s*\]'
)
_BARE_SYMBOL_RE = re.compile(r"\b([A-Za-z][A-Za-z0-9_]*)\b")
_CONTEXT_PREFIX_RE = re.compile(r"\b([A-Za-z][A-Za-z0-9_]*`)")


def extract_canon_ints_from_text(text: str) -> list[tuple[str, tuple[int, ...]]]:
    """Extract all ``CanonInt["family_id", {nu_1, ...}]`` occurrences from a canonical ``.m`` expression."""
    code = _strip_wl_comments(text)
    found: list[tuple[str, tuple[int, ...]]] = []
    for m in _CANON_INT_CALL_RE.finditer(code):
        fid = m.group(1)
        idx_raw = m.group(2).strip()
        if not idx_raw:
            raise CanonicalIRLeakageError(f"Empty index list in CanonInt[{fid!r}, {{}}]")
        parts = [p.strip() for p in idx_raw.split(",")]
        try:
            indices = tuple(int(p) for p in parts)
        except ValueError as exc:
            raise CanonicalIRLeakageError(f"Non-integer index in CanonInt[{fid!r}, {{{idx_raw}}}]") from exc
        found.append((fid, indices))
    return found


def audit_canonical_m_text(
    text: str,
    *,
    extra_allowed_symbols: Iterable[str] = (),
    forbidden_symbols: Iterable[str] = (),
    family_prop_counts: Mapping[str, int] | None = None,
    source_label: str = "<memory>",
) -> dict[str, Any]:
    """Verify a canonical scalar-interference ``.m`` expression contains ONLY ``CanonInt`` and whitelisted symbols."""
    for tok in _FORBIDDEN_CANONICAL_IR_TOKENS:
        if tok in text:
            raise CanonicalIRLeakageError(
                f"Forbidden backend/private token {tok!r} leaked into canonical IR {source_label}"
            )

    code = _strip_wl_comments(text)

    # Check for any backtick context leakage (e.g. Private`, backend`, etc.) outside string literals.
    code_no_strings = re.sub(r'"(?:\\.|[^"\\])*"', '""', code)
    ctx_hits = sorted(set(_CONTEXT_PREFIX_RE.findall(code_no_strings)))
    if ctx_hits:
        raise CanonicalIRLeakageError(
            f"Context-qualified symbols {ctx_hits} leaked into canonical IR {source_label}"
        )

    # Validate every CanonInt occurrence syntax & arity
    canon_calls = extract_canon_ints_from_text(code)
    total_canon_head = len(re.findall(r"\bCanonInt\b", code_no_strings))
    if total_canon_head != len(canon_calls):
        raise CanonicalIRLeakageError(
            f"Malformed CanonInt call in {source_label}: found {total_canon_head} heads but only {len(canon_calls)} valid CanonInt[\"fam\", {{ints}}]"
        )

    if family_prop_counts is not None:
        for fid, idxs in canon_calls:
            if fid not in family_prop_counts:
                raise CanonicalIRLeakageError(
                    f"Unknown family_id {fid!r} in CanonInt in {source_label}"
                )
            exp_len = family_prop_counts[fid]
            if len(idxs) != exp_len:
                raise CanonicalIRLeakageError(
                    f"CanonInt[{fid!r}, {list(idxs)}] index length {len(idxs)} != propagator count {exp_len} in {source_label}"
                )

    present_symbols = set(_BARE_SYMBOL_RE.findall(code_no_strings))
    forbidden_set = set(forbidden_symbols)
    if forbidden_set:
        leaked_forbidden = sorted(present_symbols & forbidden_set)
        if leaked_forbidden:
            raise CanonicalIRLeakageError(
                f"Zeroed/forbidden symbols {leaked_forbidden} leaked into canonical IR {source_label}"
            )

    # Check every non-string symbol against the strict whitelist
    allowed = (set(CANONICAL_IR_WHITELIST_SYMBOLS) | set(extra_allowed_symbols)) - forbidden_set
    unknown_symbols = sorted(sym for sym in present_symbols if sym not in allowed)
    if unknown_symbols:
        raise CanonicalIRLeakageError(
            f"Non-whitelisted symbols {unknown_symbols} detected in canonical IR {source_label}"
        )

    return {
        "passed": True,
        "source": source_label,
        "canon_int_count": len(canon_calls),
        "unique_canon_ints": len(set(canon_calls)),
        "unknown_symbols": [],
        "context_leaks": [],
    }


def audit_canonical_m_file(
    path: str | Path,
    *,
    extra_allowed_symbols: Iterable[str] = (),
    forbidden_symbols: Iterable[str] = (),
    family_prop_counts: Mapping[str, int] | None = None,
) -> dict[str, Any]:
    p = Path(path)
    return audit_canonical_m_text(
        p.read_text(encoding="utf-8"),
        extra_allowed_symbols=extra_allowed_symbols,
        forbidden_symbols=forbidden_symbols,
        family_prop_counts=family_prop_counts,
        source_label=str(p),
    )


# ---------------------------------------------------------------------------
# Pure-Python Exact Propagator Roundtrip Verifier (supports NC-1B offline & live)
# ---------------------------------------------------------------------------
_RESERVED_MATH_TOKENS: frozenset[str] = frozenset({"Sqrt", "Pi", "E", "I", "_sqrt_"})


def _rewrite_wl_sqrt_calls(expr: str) -> str:
    s = expr
    while True:
        m = re.search(r"\bSqrt\s*\[", s)
        if not m:
            break
        open_idx = s.index("[", m.start())
        depth = 1
        cur = open_idx + 1
        while cur < len(s) and depth > 0:
            if s[cur] == "[":
                depth += 1
            elif s[cur] == "]":
                depth -= 1
            cur += 1
        if depth != 0:
            raise ValueError(f"Unbalanced Sqrt[...] brackets in propagator mass {expr!r}")
        inner = s[open_idx + 1 : cur - 1]
        s = s[: m.start()] + f"_sqrt_({inner})" + s[cur:]
    return s


def parse_symbolic_mass_squared(mass_str: str) -> dict[str, Fraction]:
    """Validate symbolic ``PropagatorDef.mass`` and return exact monomial map of ``mass^2``.

    Rejects decimals, pure rationals/integers (``"209/50"``), negative literals (``"-5"``),
    and complex numbers (``"...*I..."``), while squaring composite gauge masses such as
    ``"Sqrt[2]*mw"`` -> ``{"mw^2": Fraction(2)}`` and ``"2*mw"`` -> ``{"mw^2": Fraction(4)}``
    without colliding ``"mw"`` with ``"mw2"``.
    """
    s = str(mass_str).strip()
    if not s or s == "0":
        return {}
    if (
        s.startswith("-")
        or re.search(r"\bI\b", s)
        or re.search(r"\d+\.\d*|\.\d+", s)
    ):
        raise ValueError(f"Corrupted non-symbolic or numeric propagator mass {mass_str!r}")

    rewritten = _rewrite_wl_sqrt_calls(s).replace("^", "**")
    if "[" in rewritten or "]" in rewritten:
        raise ValueError(f"Unsupported bracket expression in propagator mass {mass_str!r}")
    try:
        tree = ast.parse(rewritten, mode="eval").body
    except SyntaxError as exc:
        raise ValueError(f"Invalid propagator mass syntax {mass_str!r}") from exc

    def _combine_exps(a: Counter[str], b: Counter[str], sign: int = 1) -> Counter[str]:
        out: Counter[str] = Counter(a)
        for k, v in b.items():
            out[k] = out.get(k, 0) + sign * v
            if out[k] == 0:
                del out[k]
        return out

    def _scale_exps(a: Counter[str], power: int) -> Counter[str]:
        if power == 0:
            return Counter()
        return Counter({k: v * power for k, v in a.items() if v * power != 0})

    def _eval_linear(node: ast.AST) -> tuple[Fraction, Counter[str]]:
        if isinstance(node, ast.Constant) and isinstance(node.value, int) and not isinstance(node.value, bool):
            if node.value <= 0:
                raise ValueError(f"Non-positive constant inside propagator mass {mass_str!r}")
            return Fraction(node.value), Counter()
        if isinstance(node, ast.Name):
            if node.id in _RESERVED_MATH_TOKENS or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", node.id):
                raise ValueError(f"Invalid symbol {node.id!r} in propagator mass {mass_str!r}")
            return Fraction(1), Counter({node.id: 1})
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.UAdd):
            return _eval_linear(node.operand)
        if isinstance(node, ast.BinOp):
            if isinstance(node.op, ast.Mult):
                c1, e1 = _eval_linear(node.left)
                c2, e2 = _eval_linear(node.right)
                return c1 * c2, _combine_exps(e1, e2, +1)
            if isinstance(node.op, ast.Div):
                c1, e1 = _eval_linear(node.left)
                c2, e2 = _eval_linear(node.right)
                if c2 == 0:
                    raise ValueError(f"Division by zero in propagator mass {mass_str!r}")
                return c1 / c2, _combine_exps(e1, e2, -1)
            if isinstance(node.op, ast.Pow) and isinstance(node.right, ast.Constant) and isinstance(node.right.value, int):
                c1, e1 = _eval_linear(node.left)
                pw = int(node.right.value)
                return c1 ** pw, _scale_exps(e1, pw)
        raise ValueError(f"Corrupted or unsupported non-symbolic propagator mass {mass_str!r}")

    def _eval_sq(node: ast.AST) -> tuple[Fraction, Counter[str]]:
        if isinstance(node, ast.Constant) and isinstance(node.value, int) and not isinstance(node.value, bool):
            return Fraction(node.value) ** 2, Counter()
        if isinstance(node, ast.Name):
            if node.id in _RESERVED_MATH_TOKENS or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", node.id):
                raise ValueError(f"Invalid symbol {node.id!r} in propagator mass {mass_str!r}")
            return Fraction(1), Counter({node.id: 2})
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "_sqrt_"
            and len(node.args) == 1
            and not node.keywords
        ):
            return _eval_linear(node.args[0])
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.UAdd):
            return _eval_sq(node.operand)
        if isinstance(node, ast.BinOp):
            if isinstance(node.op, ast.Mult):
                c1, e1 = _eval_sq(node.left)
                c2, e2 = _eval_sq(node.right)
                return c1 * c2, _combine_exps(e1, e2, +1)
            if isinstance(node.op, ast.Div):
                c1, e1 = _eval_sq(node.left)
                c2, e2 = _eval_sq(node.right)
                if c2 == 0:
                    raise ValueError(f"Division by zero in propagator mass {mass_str!r}")
                return c1 / c2, _combine_exps(e1, e2, -1)
            if isinstance(node.op, ast.Pow) and isinstance(node.right, ast.Constant) and isinstance(node.right.value, int):
                c1, e1 = _eval_sq(node.left)
                pw = int(node.right.value)
                return c1 ** pw, _scale_exps(e1, pw)
        raise ValueError(f"Corrupted non-symbolic propagator mass {mass_str!r}")

    coeff_sq, exps_sq = _eval_sq(tree)
    exps_clean = {k: v for k, v in exps_sq.items() if v != 0}
    if coeff_sq <= 0 or not exps_clean or any(v < 0 for v in exps_clean.values()):
        raise ValueError(f"Corrupted non-symbolic numeric propagator mass {mass_str!r}")
    mon_key = "*".join(k if v == 1 else f"{k}^{v}" for k, v in sorted(exps_clean.items()))
    return {mon_key: coeff_sq}


def extract_symbolic_mass_identifiers(mass_str: str) -> set[str]:
    """Validate ``mass_str`` and return all symbolic identifiers appearing in ``mass_str``."""
    sq_map = parse_symbolic_mass_squared(mass_str)
    if not sq_map:
        return set()
    return {
        tok
        for tok in re.findall(r"[A-Za-z][A-Za-z0-9_]*", str(mass_str))
        if tok not in _RESERVED_MATH_TOKENS
    }


def _canonical_prop_quad_signature(
    prop: PropagatorDef,
    loop_momenta: Sequence[str],
    ext_momenta: Sequence[str],
    cons_sub: Mapping[str, Mapping[str, Fraction]],
    dot_products: Mapping[tuple[int, int], Mapping[str, Fraction]],
) -> tuple[tuple[tuple[str, Fraction], ...], tuple[tuple[str, Fraction], ...]]:
    """Compute exact canonical polynomial representation of ``sign * ((sum c_i q_i + sum d_a p_a)^2 - m^2)``."""
    basis = list(loop_momenta) + list(ext_momenta)
    lc = parse_linear_combination(prop.momentum, basis, cons_sub)
    l_vec = tuple((q, lc[q]) for q in loop_momenta if q in lc and lc[q] != 0)
    e_vec = {p: lc[p] for p in ext_momenta if p in lc and lc[p] != 0}

    # Canonicalize overall sign of momentum vector (since (-K)^2 == K^2)
    first_nz = l_vec[0][1] if l_vec else (next(iter(e_vec.values())) if e_vec else Fraction(1))
    if first_nz < 0:
        l_vec = tuple((q, -c) for q, c in l_vec)
        e_vec = {p: -c for p, c in e_vec.items()}

    # Compute exact scalar term: (sum d_a p_a)^2 - m^2
    idx_of = {p: i for i, p in enumerate(ext_momenta)}
    scalar: dict[str, Fraction] = {}
    for p1, c1 in e_vec.items():
        for p2, c2 in e_vec.items():
            i1, i2 = idx_of[p1], idx_of[p2]
            pair = (i1, i2) if i1 <= i2 else (i2, i1)
            for inv, coeff in dot_products.get(pair, {}).items():
                nv = scalar.get(inv, Fraction(0)) + c1 * c2 * coeff
                if nv == 0:
                    scalar.pop(inv, None)
                else:
                    scalar[inv] = nv

    if prop.mass and prop.mass != "0":
        for mon_key, m_coeff in parse_symbolic_mass_squared(prop.mass).items():
            nv = scalar.get(mon_key, Fraction(0)) - m_coeff
            if nv == 0:
                scalar.pop(mon_key, None)
            else:
                scalar[mon_key] = nv

    if prop.sign == -1:
        scalar = {k: -v for k, v in scalar.items()}
        # Mark inverted quadratic sign explicitly on loop vector
        l_vec = (("__sign__", Fraction(-1)),) + l_vec

    # Full momentum key includes loop + external linear coefficients
    mom_key = tuple(sorted(list(l_vec) + [(f"ext:{p}", c) for p, c in sorted(e_vec.items())]))
    return mom_key, tuple(sorted(scalar.items()))


def verify_family_bundle_propagator_roundtrip(
    bundle: CanonicalFamilyBundle,
    reference_bundle: CanonicalFamilyBundle,
) -> dict[str, Any]:
    """Reconstruct every ``CanonInt`` denominator product from ``bundle`` and compare exactly
    against ``reference_bundle``. Raises ``CanonicalIRRoundtripError`` on any discrepancy (NC-1B)."""
    ref_map = reference_bundle.family_map()
    cur_map = bundle.family_map()
    checked_integrals = 0
    mismatches: list[dict[str, Any]] = []

    for fid, cur_fam in sorted(cur_map.items()):
        if fid not in ref_map:
            raise CanonicalIRRoundtripError(f"Family {fid!r} missing from reference bundle")
        ref_fam = ref_map[fid]
        if len(cur_fam.propagators) != len(ref_fam.propagators):
            raise CanonicalIRRoundtripError(
                f"Propagator count mismatch for {fid!r}: {len(cur_fam.propagators)} != {len(ref_fam.propagators)}"
            )

        cons_cur = {
            k: parse_linear_combination(v, cur_fam.external_momenta, None)
            for k, v in cur_fam.momentum_conservation.items()
        }
        cons_ref = {
            k: parse_linear_combination(v, ref_fam.external_momenta, None)
            for k, v in ref_fam.momentum_conservation.items()
        }
        dots_cur = solve_external_dot_products(
            cur_fam.external_momenta, cur_fam.scalar_product_rules, cur_fam.momentum_conservation
        )
        dots_ref = solve_external_dot_products(
            ref_fam.external_momenta, ref_fam.scalar_product_rules, ref_fam.momentum_conservation
        )

        raw_dots_cur = getattr(dots_cur, "raw_dot_products", dots_cur)
        raw_dots_ref = getattr(dots_ref, "raw_dot_products", dots_ref)

        cur_sigs = [
            _canonical_prop_quad_signature(p, cur_fam.loop_momenta, cur_fam.external_momenta, cons_cur, raw_dots_cur)
            for p in cur_fam.propagators
        ]
        ref_sigs = [
            _canonical_prop_quad_signature(p, ref_fam.loop_momenta, ref_fam.external_momenta, cons_ref, raw_dots_ref)
            for p in ref_fam.propagators
        ]

        # Check all targets across all active dimensions (or all propagator slots if no explicit targets)
        all_targets: set[tuple[int, ...]] = set()
        for t_list in cur_fam.targets_by_d0.values():
            all_targets.update(t_list)
        if not all_targets:
            all_targets.add(tuple(1 for _ in cur_fam.propagators))

        for indices in sorted(all_targets):
            checked_integrals += 1
            cur_multiset = sorted(
                (cur_sigs[slot], exp) for slot, exp in enumerate(indices) if exp != 0
            )
            ref_multiset = sorted(
                (ref_sigs[slot], exp) for slot, exp in enumerate(indices) if exp != 0
            )
            if cur_multiset != ref_multiset:
                bad_slots = [
                    {
                        "slot": slot,
                        "exponent": exp,
                        "got_propagator": cur_fam.propagators[slot].to_dict(),
                        "expected_propagator": ref_fam.propagators[slot].to_dict(),
                    }
                    for slot, exp in enumerate(indices)
                    if exp != 0 and cur_sigs[slot] != ref_sigs[slot]
                ]
                mismatches.append(
                    {
                        "family_id": fid,
                        "indices": list(indices),
                        "bad_slots": bad_slots,
                    }
                )

    if mismatches:
        raise CanonicalIRRoundtripError(
            f"Canonical IR propagator roundtrip residual != 0 on {len(mismatches)} integral(s): {mismatches[:3]}"
        )
    return {
        "passed": True,
        "checked_family_count": len(cur_map),
        "checked_integral_count": checked_integrals,
        "mismatches": [],
    }


# ---------------------------------------------------------------------------
# Result Containers for the 4 AmplitudeBackend Methods
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class DiscoveryPartitionResult:
    manifest_path: Path
    manifest: dict[str, Any]
    closure_report: dict[str, Any]
    job_id: str | None = None
    backend_stage_dir: Path | None = None
    manifest_sha256: str = ""

    def __post_init__(self) -> None:
        if not self.manifest_sha256 and self.manifest_path.is_file():
            object.__setattr__(self, "manifest_sha256", sha256_file(self.manifest_path))


@dataclass(frozen=True)
class BornReferenceResult:
    report_path: Path
    report: dict[str, Any]
    born_expression_path: Path | None = None
    job_id: str | None = None
    report_sha256: str = ""

    def __post_init__(self) -> None:
        if not self.report_sha256 and self.report_path.is_file():
            object.__setattr__(self, "report_sha256", sha256_file(self.report_path))


@dataclass(frozen=True)
class ScalarInterferenceResult:
    ir_root_dir: Path
    interferences_dir: Path
    files_by_d0: dict[int, dict[str, Path]]
    sha256_by_relpath: dict[str, str]
    roundtrip_report: dict[str, Any]
    leakage_audit: dict[str, Any]
    immutability_report: dict[str, Any]
    raw_families_payload: dict[str, Any] = field(default_factory=dict)
    job_id: str | None = None


@dataclass(frozen=True)
class FamiliesAndTargetsResult:
    canonical_families_path: Path
    canonical_targets_path: Path
    bundle: CanonicalFamilyBundle
    families_sha256: str = ""
    targets_sha256: str = ""

    def __post_init__(self) -> None:
        if not self.families_sha256 and self.canonical_families_path.is_file():
            object.__setattr__(self, "families_sha256", sha256_file(self.canonical_families_path))
        if not self.targets_sha256 and self.canonical_targets_path.is_file():
            object.__setattr__(self, "targets_sha256", sha256_file(self.canonical_targets_path))

    def to_ws2b_bundle(self) -> CanonicalFamilyBundle:
        """Zero-glue reload into WS-2B's CanonicalFamilyBundle."""
        return CanonicalFamilyBundle.from_files(
            self.canonical_families_path,
            self.canonical_targets_path,
        )

    def to_ws2b_assembly_inputs(
        self,
        kira_rules_by_family: Mapping[str, str],
        mi_values_by_family_d0: Mapping[str, Mapping[int, str]],
        *,
        measure: str = "canonical_bare",
        expected_numeric_identity_by_family_d0: Mapping[str, Mapping[int, str]] | None = None,
    ) -> list[FamilyAssemblyInput]:
        """Construct WS-2B ``FamilyAssemblyInput`` records directly from WS-1 canonical families."""
        out: list[FamilyAssemblyInput] = []
        for fam in self.bundle.families:
            fid = fam.family_id
            if fid not in kira_rules_by_family:
                raise KeyError(f"Missing kira_rules_path for family {fid!r}")
            mi_map = {int(d): str(p) for d, p in (mi_values_by_family_d0.get(fid) or {}).items()}
            nid_map = {
                int(d): str(v)
                for d, v in ((expected_numeric_identity_by_family_d0 or {}).get(fid) or {}).items()
            }
            ordered = {
                int(d): [list(m) for m in m_list]
                for d, m_list in fam.masters_by_d0.items()
            }
            out.append(
                FamilyAssemblyInput(
                    family_id=fid,
                    kira_topology=fam.kira_topology or sanitize_kira_topology_name(fid),
                    kira_rules_path=str(kira_rules_by_family[fid]),
                    mi_values_by_d0=mi_map,
                    expected_numeric_identity_by_d0=nid_map,
                    ordered_masters_by_d0=ordered,
                    measure=measure,
                )
            )
        return out


@dataclass(frozen=True)
class CanonicalIRBundle:
    """Complete immutable 4-piece Canonical Amplitude IR produced by a WS-1 compilation run."""

    spec: ProcessCalculationSpec
    ir_root_dir: Path
    discovery: DiscoveryPartitionResult
    born: BornReferenceResult
    scalar_interferences: ScalarInterferenceResult
    families_and_targets: FamiliesAndTargetsResult

    def all_ir_hashes(self) -> dict[str, str]:
        hashes: dict[str, str] = {
            "canonical_diagrams_manifest.json": self.discovery.manifest_sha256,
            "canonical_families.json": self.families_and_targets.families_sha256,
            "canonical_targets.json": self.families_and_targets.targets_sha256,
        }
        for rel, h in sorted(self.scalar_interferences.sha256_by_relpath.items()):
            hashes[rel] = h
        return hashes


# ---------------------------------------------------------------------------
# AmplitudeBackend Abstract Base Class (4 Mandatory Contract Methods)
# ---------------------------------------------------------------------------
class AmplitudeBackend(ABC):
    """Backend-agnostic amplitude generator & scalar-interference compiler interface."""

    backend_name: str = "abstract"

    @abstractmethod
    def discover_and_partition(
        self,
        spec: ProcessCalculationSpec,
        work_dir: Path,
        *,
        attempt: str = "v1",
    ) -> DiscoveryPartitionResult:
        """Introspect the model, generate Born/loop/CT diagrams, partition by topology+gauge, and verify closure."""

    @abstractmethod
    def compute_born_reference(
        self,
        spec: ProcessCalculationSpec,
        discovery: DiscoveryPartitionResult,
        work_dir: Path,
        *,
        attempt: str = "v1",
    ) -> BornReferenceResult:
        """Compute exact tree-level Born squared amplitude reference for normalization and interference."""

    @abstractmethod
    def compute_scalar_interferences(
        self,
        spec: ProcessCalculationSpec,
        discovery: DiscoveryPartitionResult,
        born: BornReferenceResult,
        work_dir: Path,
        *,
        subsector_ids: Sequence[str] | None = None,
        attempt: str = "v1",
    ) -> ScalarInterferenceResult:
        """Compute interference, Dirac/colour algebra, dimensional remainder, and emit immutable canonical .m files."""

    @abstractmethod
    def export_families_and_targets(
        self,
        spec: ProcessCalculationSpec,
        scalar_result: ScalarInterferenceResult,
        work_dir: Path,
    ) -> FamiliesAndTargetsResult:
        """Export WS-2B-compatible ``canonical_families.json`` and ``canonical_targets.json``."""


# ---------------------------------------------------------------------------
# Backend Registry (decouples compiler from concrete backend implementations)
# ---------------------------------------------------------------------------
_BACKEND_REGISTRY: dict[str, type[AmplitudeBackend]] = {}
_DEFAULT_BACKEND_NAME: str | None = None


def register_backend(name: str, cls: type[AmplitudeBackend], *, default: bool = False) -> None:
    global _DEFAULT_BACKEND_NAME
    key = name.strip().lower()
    if not key:
        raise ValueError("Backend registration name cannot be empty")
    if not issubclass(cls, AmplitudeBackend):
        raise TypeError(f"Expected AmplitudeBackend subclass, got {cls!r}")
    _BACKEND_REGISTRY[key] = cls
    if default or _DEFAULT_BACKEND_NAME is None:
        _DEFAULT_BACKEND_NAME = key


def get_backend(name: str = "default", **kwargs: Any) -> AmplitudeBackend:
    key = name.strip().lower()
    if key == "default":
        if _DEFAULT_BACKEND_NAME is None:
            raise LookupError("No default AmplitudeBackend is registered")
        key = _DEFAULT_BACKEND_NAME
    cls = _BACKEND_REGISTRY.get(key)
    if cls is None:
        raise LookupError(f"Unknown AmplitudeBackend {name!r}; registered: {sorted(_BACKEND_REGISTRY)}")
    return cls(**kwargs)


def list_backends() -> list[str]:
    return sorted(_BACKEND_REGISTRY)


__all__ = [
    "AmplitudeBackend",
    "BornReferenceResult",
    "CANONICAL_IR_WHITELIST_SYMBOLS",
    "CANON_INT_HEAD",
    "CanonicalFamilyBundle",
    "CanonicalFamilySpec",
    "CanonicalIRBundle",
    "CanonicalIRLeakageError",
    "CanonicalIRRoundtripError",
    "DiscoveryPartitionResult",
    "FamiliesAndTargetsResult",
    "FamilyAssemblyInput",
    "PropagatorDef",
    "SCHEMA_BORN_REFERENCE",
    "SCHEMA_CANONICAL_FAMILIES",
    "SCHEMA_CANONICAL_TARGETS",
    "SCHEMA_DIAGRAMS_MANIFEST",
    "SCHEMA_SCALAR_INTERFERENCES",
    "ScalarInterferenceResult",
    "TopologyClosureError",
    "UpstreamImmutabilityError",
    "audit_canonical_m_file",
    "audit_canonical_m_text",
    "extract_canon_ints_from_text",
    "extract_symbolic_mass_identifiers",
    "get_backend",
    "list_backends",
    "parse_symbolic_mass_squared",
    "register_backend",
    "sanitize_kira_topology_name",
    "sha256_file",
    "snapshot_file_hashes",
    "verify_family_bundle_propagator_roundtrip",
    "verify_topology_closure",
    "verify_upstream_immutability",
]
