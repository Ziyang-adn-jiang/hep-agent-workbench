"""Process-agnostic Tarasov/Lee exact dimensional recurrence engine (D0 -> D0 + 2m).

Consumes WS-0 ``CanonicalFamilySpec`` / ``CanonicalFamilyBundle`` objects and executes:
1. Exact arbitrary-loop Symanzik raising operator ``U(j^+)`` construction via exact
   polynomial determinant ``det M(alpha)`` and Pochhammer raising weights.
2. Confined Kira 3 lowering-matrix reduction via ``JobRunner`` reusing ``kira_minimizer``'s
   ``keep_complex_mass_symbol + FireFly`` bivariate CMS strategy, automatic seed closure
   verification (``extra_rhs == 0``, ``unreduced == 0``, ``chained_rhs == 0``), and immediate
   post-export scratch pruning (``sectormappings/``, ``tmp/``, ``firefly_saves/``) guarded by
   ``ResourceGuard``.
3. Mandatory 360-digit ``k_shift`` pole-depth first-probe via
   ``fixtures/two_loop_engine/tarasov_dshift_generic.wls``, block-lower-triangular
   ``SeriesData`` inversion (``A . X == I`` residual ``< 10^-200``), and automatic elevation
   of ``D0 = 4`` ``EpsilonOrder`` and precision goal so shifted ``D0 in {6, 8, ...}`` values
   incur zero precision loss.
"""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from fractions import Fraction
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import threading
from typing import Any
import uuid

from .amflow2_scheduler import (
    NumericIdentityMismatchError,
    _inspect_values_wl_metadata,
    _verified_legacy_values_id,
    _verify_transport_card_spec_equivalence,
    compute_family_numeric_identity,
)
from .integral_dedup import (
    CanonicalFamilySpec,
    _is_already_squared_mass_symbol,
    _parse_invariant_factor_poly,
    _parse_linear_mass_expr,
    _pre_squared_mass_symbols,
    parse_linear_combination,
    precompile_family_context,
    sanitize_kira_topology_name,
)
from .kira_minimizer import (
    KiraIntegral,
    _parse_gaussian_rational,
    apply_kinematics_mode,
    compute_minimal_sector_envelope,
    parse_kira_integrals,
    write_preferred_masters_file,
)
from .paths import Workspace, atomic_json, read_json
from .process_discovery import DEFAULT_LICENSE, DEFAULT_WOLFRAM
from .resource_guard import ResourceGuard, prune_kira_family_scratch
from .runner import JobRunner, _is_unstarted_launch_intent

SCHEMA_DSHIFT_VALIDATION = "hep_agent.ws2_tarasov_dshift.v1"
SCHEMA_KIRA_LOWERING_PROVENANCE = "hep_agent.ws2_kira_lowering_provenance.v1"
TARASOV_CACHE_RELDIR = "runtime/tarasov_cache"
REPO_ROOT = Path(__file__).resolve().parents[2]
GENERIC_TARASOV_WLS = REPO_ROOT / "fixtures/two_loop_engine/tarasov_dshift_generic.wls"
DEFAULT_KIRA_BIN = Path(os.environ.get("HEP_KIRA_BIN", "/opt/hep/kira3/bin/kira"))
DEFAULT_FERMAT_BIN = Path(os.environ.get("HEP_FERMAT_BIN", "/opt/hep/fermat/fer64"))

_DISALLOWED_REUSE_ATTEMPT_RE = re.compile(
    r"(?:^|[-_.])(?:smoke|tmp|temp|debug|poison|poisoned|stale|wrong|wrongkin)(?:$|[-_.0-9])",
    re.IGNORECASE,
)


def _atomic_copyfile(src: Path, dst: Path) -> None:
    """Copy ``src`` to ``dst`` atomically with a PID/TID/UUID-isolated sibling temp file."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(
        f".{dst.name}.{os.getpid()}.{threading.get_ident()}.{uuid.uuid4().hex[:8]}.tmp"
    )
    shutil.copyfile(src, tmp)
    tmp.replace(dst)


@dataclass(frozen=True)
class KShiftProbeResult:
    """Result of mandatory 360-digit ``k_shift`` pole-depth probe and lowering-matrix inversion."""

    family_id: str
    kira_topology: str
    loop_order: int
    base_d0: int
    target_d0s: tuple[int, ...]
    master_count: int
    working_precision: int
    k_shift_by_target_d0: dict[int, int]
    max_k_shift: int
    recommended_base_eps_order: int
    recommended_base_precision_goal: int
    inverse_residuals_by_step_d0: dict[int, str]
    kira_rules_path: str
    u_terms_path: str
    matrices_cache_wl_path: str
    kira_job_id: str | None
    kshift_job_id: str
    kira_elapsed_seconds: float
    inversion_elapsed_seconds: float
    pruned_scratch_mib: float
    passed: bool
    independent_masters: tuple[tuple[int, ...], ...] = ()
    card_masters: tuple[tuple[int, ...], ...] = ()
    matrix_series_depth: int = 24
    cache_fingerprint: dict[str, Any] | None = None
    target_precision_goal: int | None = None
    probed_max_laurent_pow: int | None = None

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "family_id": self.family_id,
            "kira_topology": self.kira_topology,
            "loop_order": self.loop_order,
            "base_d0": self.base_d0,
            "target_d0s": list(self.target_d0s),
            "master_count": self.master_count,
            "working_precision": self.working_precision,
            "matrix_series_depth": self.matrix_series_depth,
            "k_shift_by_target_d0": {str(k): v for k, v in sorted(self.k_shift_by_target_d0.items())},
            "max_k_shift": self.max_k_shift,
            "recommended_base_eps_order": self.recommended_base_eps_order,
            "recommended_base_precision_goal": self.recommended_base_precision_goal,
            "target_precision_goal": self.target_precision_goal,
            "probed_max_laurent_pow": self.probed_max_laurent_pow,
            "inverse_residuals_by_step_d0": {str(k): v for k, v in sorted(self.inverse_residuals_by_step_d0.items())},
            "kira_rules_path": self.kira_rules_path,
            "u_terms_path": self.u_terms_path,
            "matrices_cache_wl_path": self.matrices_cache_wl_path,
            "kira_job_id": self.kira_job_id,
            "kshift_job_id": self.kshift_job_id,
            "kira_elapsed_seconds": self.kira_elapsed_seconds,
            "inversion_elapsed_seconds": self.inversion_elapsed_seconds,
            "pruned_scratch_mib": self.pruned_scratch_mib,
            "passed": self.passed,
            "independent_masters": [list(m) for m in self.independent_masters],
            "card_masters": [list(m) for m in self.card_masters],
        }
        if self.cache_fingerprint is not None:
            out["cache_fingerprint"] = dict(self.cache_fingerprint)
        return out


def _sha256_file(path: str | Path) -> str:
    p = Path(path)
    h = hashlib.sha256()
    with p.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _sha256_json(payload: Any) -> str:
    blob = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()


def _canon_gaussian_str(val: Any, label: str = "param") -> str:
    re_q, im_q = _parse_gaussian_rational(val, label)
    if im_q == 0:
        return str(re_q)
    if re_q == 0:
        return f"({im_q})*I"
    return f"({re_q})+({im_q})*I"


def _declared_spec_symbols(spec: CanonicalFamilySpec | None) -> set[str]:
    if spec is None:
        return set()
    fields = (*spec.mass_values, *spec.kinematic_point, *spec.scalar_product_rules.values(),
              *(v for values in spec.scaling_by_d0.values() for v in values),
              *spec.loop_momenta, *spec.external_momenta, *spec.momentum_conservation,
              *(p.mass for p in spec.propagators))
    return {token for field in fields for token in re.findall(r"[A-Za-z_][A-Za-z0-9_$]*", field)}


def _mass_squared_symbol_name(sym: str, spec: CanonicalFamilySpec | None = None) -> str:
    s = sym.strip()
    if s == "0" or not s:
        return "0"
    if s.endswith("^2"):
        base = s[:-2].strip()
        if base.startswith("(") and base.endswith(")"):
            base = base[1:-1].strip()
        return _mass_squared_symbol_name(base, spec)
    if _is_already_squared_mass_symbol(s, spec):
        return s
    declared = _declared_spec_symbols(spec)
    if f"{s}2" not in declared:
        return f"{s}2"
    alias = f"{s}_sq"
    suffix = 0
    while alias in declared:
        suffix += 1
        alias = f"{s}_sq{suffix}"
    return alias


def _format_kira_mass_squared_expr(
    mass_expr: str,
    spec: CanonicalFamilySpec | None = None,
    *,
    negated: bool = False,
) -> tuple[str, str | None]:
    """Square linear/composite mass expression once for Kira ``integralfamilies.yaml``."""
    s = str(mass_expr).strip()
    if not s or s == "0":
        return "0", None
    coeff_sq, base_sym = _parse_linear_mass_expr(s)
    if coeff_sq == 0 or base_sym == "0":
        return "0", None
    eff_c = -coeff_sq if negated else coeff_sq
    if base_sym == "1":
        if eff_c.denominator == 1:
            return str(eff_c.numerator), None
        return f"({eff_c.numerator}/{eff_c.denominator})", None
    msq_sym = _mass_squared_symbol_name(base_sym, spec)
    atom = f"{base_sym}^2" if s.endswith("^2") and _is_already_squared_mass_symbol(base_sym, spec) else msq_sym
    if eff_c == 1:
        return atom, msq_sym
    if eff_c == -1:
        return f"-{atom}", msq_sym
    if eff_c.denominator == 1:
        return f"{eff_c.numerator}*{atom}", msq_sym
    return f"({eff_c.numerator}/{eff_c.denominator})*{atom}", msq_sym


def _format_linear_momentum(comb: Mapping[str, Fraction]) -> str:
    if not comb:
        return "0"
    parts: list[str] = []
    for idx, (sym, coeff) in enumerate(comb.items()):
        if coeff == 0:
            continue
        neg = coeff < 0
        mag = -coeff if neg else coeff
        if mag == 1:
            term = sym
        elif mag.denominator == 1:
            term = f"{mag.numerator}*{sym}"
        else:
            term = f"({mag.numerator}/{mag.denominator})*{sym}"
        if idx == 0:
            parts.append(f"-{term}" if neg else term)
        else:
            parts.append(f"- {term}" if neg else f"+ {term}")
    return " ".join(parts) if parts else "0"


def _pochhammer_int(nu: int, m: int) -> int:
    acc = 1
    for step in range(m):
        acc *= nu + step
    return acc


def build_tarasov_raising_terms(
    spec: CanonicalFamilySpec,
    master_tuples: Sequence[Sequence[int]] | None = None,
    *,
    allow_negative_isp: bool = False,
) -> tuple[list[list[dict[str, Any]]], list[tuple[int, ...]]]:
    """Build exact ``L``-loop Symanzik ``U(j^+)`` raising terms for every master in ``spec``.

    When ``allow_negative_isp=False`` (default), refuses negative ISP indices (``nu_r < 0``).
    When ``allow_negative_isp=True``, applies the analytically continued Pochhammer rising
    operator ``(nu_r)_m = prod_{k=0}^{m-1} (nu_r + k)`` uniformly across all ``nu_r in Z``
    (exact identity ``I(nu; D-2) = (-1)^L U(j^+) I(nu; D)``, where ``(0)_m = 0`` for ``m >= 1``
    and ``(-1)_1 = -1``, ``(-1)_m = 0`` for ``m >= 2``).
    """
    ctx = precompile_family_context(spec)
    masters = [tuple(int(x) for x in m) for m in (master_tuples if master_tuples is not None else spec.active_masters(4))]
    if not masters:
        raise ValueError(f"Family {spec.family_id!r} has no master integrals to shift")

    p_cnt = spec.propagator_count
    l_cnt = spec.loop_order

    # Compute full-family U(alpha) = det M(alpha) over all P propagators with unit power
    from .integral_dedup import _poly_matrix_det_and_adj

    mat_m: list[list[dict[tuple[int, ...], Fraction]]] = [
        [defaultdict(Fraction) for _ in range(l_cnt)] for _ in range(l_cnt)
    ]
    for r, (a_vec, _, _, sgn) in enumerate(ctx.parsed_props):
        sgn_f = Fraction(sgn)
        for i in range(l_cnt):
            if a_vec[i] == 0:
                continue
            for j in range(l_cnt):
                if a_vec[j] == 0:
                    continue
                val = sgn_f * a_vec[i] * a_vec[j]
                if val != 0:
                    mat_m[i][j][(r,)] += val
    mat_clean = [
        [{m: c for m, c in mat_m[i][j].items() if c != 0} for j in range(l_cnt)]
        for i in range(l_cnt)
    ]
    u_poly, _ = _poly_matrix_det_and_adj(mat_clean)
    if not u_poly:
        raise ValueError(f"Family {spec.family_id!r} has identically zero Symanzik U polynomial")

    # Pre-convert monomials (r_1, ..., r_L) -> exponent map {r: multiplicity}
    u_monomials: list[tuple[dict[int, int], Fraction]] = []
    for mon, coeff in sorted(u_poly.items()):
        mult_map: dict[int, int] = defaultdict(int)
        for r in mon:
            mult_map[r] += 1
        u_monomials.append((dict(mult_map), coeff))

    per_master_terms: list[list[dict[str, Any]]] = []
    all_targets: set[tuple[int, ...]] = set()

    for mi_idx, tup in enumerate(masters):
        if len(tup) != p_cnt:
            raise ValueError(f"Master #{mi_idx} length {len(tup)} != propagator_count {p_cnt}")
        if not allow_negative_isp and any(a < 0 for a in tup):
            raise ValueError(
                f"Negative ISP exponent in master {tup} of {spec.family_id}; "
                "Tarasov parametric shift requires a dot-only master basis (all nu_r >= 0)"
            )
        # Positive-denominator subsector S_+ = {r : tup[r] > 0} must span all L loop momenta
        # (det M_{S_+}(alpha) != 0); otherwise at least one loop integration is pure polynomial -> 0.
        if not any(all(tup[r] > 0 for r in mult_map) for mult_map, _ in u_monomials):
            raise ValueError(f"Scaleless/zero U(j^+) raising expression on master {tup} in {spec.family_id}")

        all_targets.add(tup)
        terms: list[dict[str, Any]] = []
        for mult_map, coeff in u_monomials:
            # Pochhammer (0)_m = 0 vanishes automatically if any raised slot r has tup[r] == 0
            # (or if tup[r] < 0 and m_exp > -tup[r]).
            if any(tup[r] == 0 for r in mult_map):
                continue
            poch = 1
            for r, m_exp in mult_map.items():
                poch *= _pochhammer_int(tup[r], m_exp)
                if poch == 0:
                    break
            tot_coeff = coeff * poch
            if tot_coeff == 0:
                continue
            raised = list(tup)
            for r, m_exp in mult_map.items():
                raised[r] += m_exp
            rtup = tuple(raised)
            all_targets.add(rtup)
            c_val: int | str = int(tot_coeff.numerator) if tot_coeff.denominator == 1 else f"{tot_coeff.numerator}/{tot_coeff.denominator}"
            terms.append({"coeff": c_val, "raised_indices": list(rtup)})
        if not terms:
            raise ValueError(f"Scaleless/zero U(j^+) raising expression on master {tup} in {spec.family_id}")
        per_master_terms.append(terms)

    return per_master_terms, sorted(all_targets)


def compute_elevated_d4_config(
    *,
    loop_order: int,
    target_max_laurent_pow: int,
    target_precision_goal: int,
    max_k_shift: int,
) -> dict[str, int]:
    """Compute required base-dimension ``(eps_order, precision_goal)`` given measured ``k_shift``."""
    if max_k_shift < 0:
        raise ValueError(f"max_k_shift must be >= 0, got {max_k_shift}")
    req_max_pow = target_max_laurent_pow + max_k_shift
    req_eps_order = max(0, 2 * loop_order + req_max_pow)
    guard_digits = max(15, 5 * max_k_shift) if max_k_shift > 0 else 0
    req_prec = int(target_precision_goal) + guard_digits
    return {
        "base_max_laurent_pow": req_max_pow,
        "base_eps_order": req_eps_order,
        "base_precision_goal": req_prec,
        "guard_digits_added": guard_digits,
    }


def compute_initial_matrix_series_depth(
    *,
    base_d0: int,
    target_d0s: Sequence[int],
    target_max_laurent_pow: int,
    loop_order: int,
    max_k_shift_hint: int = 0,
    requested_depth: int | None = None,
) -> int:
    """Size initial ``SeriesData`` depth dynamically from output order, loops, steps, and pole margin."""
    if not target_d0s:
        raise ValueError("target_d0s must be non-empty")
    for td in target_d0s:
        if int(td) <= int(base_d0) or (int(td) - int(base_d0)) % 2 != 0:
            raise ValueError(f"Invalid target dimension {td} from base_d0={base_d0}; expected base_d0 + 2*m")
    if requested_depth is not None and int(requested_depth) <= 0:
        raise ValueError(f"matrix_series_depth must be positive when specified, got {requested_depth}")
    n_steps = max(1, (max(int(td) for td in target_d0s) - int(base_d0)) // 2)
    pole_margin = max(8 * n_steps, (3 * max(0, int(max_k_shift_hint)) + 4) * n_steps)
    dyn_depth = max(24, int(target_max_laurent_pow) + 2 * max(1, int(loop_order)) + pole_margin + 8)
    if requested_depth is not None:
        return max(int(requested_depth), dyn_depth)
    return dyn_depth


def _extract_point_rationals_and_complex_symbols(
    spec: CanonicalFamilySpec,
) -> tuple[dict[str, str], list[str], dict[str, str]]:
    """Classify real exact rationals vs complex CMS mass/kinematic symbols from ``spec``."""
    real_sq_rationals: dict[str, str] = {}
    complex_sq_symbols: list[str] = []
    mass_values_for_wl: dict[str, str] = {}

    for k, v in spec.kinematic_point.items():
        re_q, im_q = _parse_gaussian_rational(v, k)
        mass_values_for_wl[k] = str(v)
        if im_q == 0:
            real_sq_rationals[k] = str(re_q)
        else:
            if k not in complex_sq_symbols:
                complex_sq_symbols.append(k)

    used_m = set(spec.used_masses)
    linear_rhs_symbols = {
        sym for rhs in spec.scalar_product_rules.values()
        for monomial in _parse_invariant_factor_poly(rhs)
        for sym, power in monomial if power % 2
    }
    sp_blob = " ".join(spec.scalar_product_rules.values())
    for m_sym, m_val in spec.mass_values.items():
        mass_values_for_wl[m_sym] = str(m_val)
        already_sq = _is_already_squared_mass_symbol(m_sym, spec)
        msq_name = _mass_squared_symbol_name(m_sym, spec)
        base_alt = m_sym[:-1] if already_sq and m_sym.endswith("2") else None
        relevant = (
            m_sym in used_m
            or msq_name in used_m
            or (base_alt is not None and base_alt in used_m)
            or bool(re.search(rf"\b{re.escape(m_sym)}\b", sp_blob))
            or bool(re.search(rf"\b{re.escape(msq_name)}\b", sp_blob))
            or (base_alt is not None and bool(re.search(rf"\b{re.escape(base_alt)}\b", sp_blob)))
        )
        if not relevant:
            continue
        re_q, im_q = _parse_gaussian_rational(m_val, m_sym)
        if m_sym in linear_rhs_symbols:
            if im_q == 0:
                real_sq_rationals[m_sym] = str(re_q)
            elif m_sym not in complex_sq_symbols:
                complex_sq_symbols.append(m_sym)
        if im_q == 0:
            sq_val = re_q if already_sq else (re_q * re_q)
            real_sq_rationals[msq_name] = str(sq_val)
        else:
            if msq_name not in complex_sq_symbols:
                complex_sq_symbols.append(msq_name)

    return real_sq_rationals, complex_sq_symbols, mass_values_for_wl


def family_kira_squared_aliases(spec: CanonicalFamilySpec) -> dict[str, str]:
    """Bind the square symbols generated from this family's propagators and dot products."""
    aliases = {}
    for mass, raw in sorted(spec.mass_values.items()):
        alias = _mass_squared_symbol_name(mass, spec)
        value = _canon_gaussian_str(raw, mass)
        aliases[alias] = value if alias == mass else f"({value})^2"
    return aliases


def plan_kira_lowering_inputs(
    spec: CanonicalFamilySpec, all_targets: Sequence[tuple[int, ...]], *,
    use_minimizer_kinematics_rewrite: bool = False,
    masters_override: Sequence[tuple[int, ...]] | None = None,
) -> tuple[dict[str, Any], dict[str, str], dict[str, str] | None]:
    """Render the exact Kira inputs in memory for staging and provenance checks."""
    topo = spec.kira_topology or sanitize_kira_topology_name(spec.family_id)
    ctx = precompile_family_context(spec)
    masters = list(masters_override) if masters_override is not None else list(spec.active_masters(4))

    target_kints = [KiraIntegral(topology=topo, indices=t) for t in all_targets]
    envelope = compute_minimal_sector_envelope(
        target_kints,
        topology=topo,
        propagator_count=spec.propagator_count,
    )
    top_secs = list(envelope.top_level_sectors)
    union_sec = 0
    for s in top_secs:
        union_sec |= s
    if union_sec.bit_count() <= 7 and len(top_secs) > 1:
        top_secs = [union_sec]

    ext = list(dict.fromkeys(spec.external_momenta))
    cons_items = list(spec.momentum_conservation.items())
    primary_cons_lhs = [cons_items[0][0]] if cons_items else []
    all_kira_legs = list(dict.fromkeys([*ext, *primary_cons_lhs]))
    basis_moms = list(dict.fromkeys([*spec.loop_momenta, *all_kira_legs]))

    extra_cons_sub: dict[str, dict[str, Fraction]] = {}
    for dep_lhs, dep_rhs in cons_items[1:]:
        extra_cons_sub[dep_lhs.strip()] = parse_linear_combination(dep_rhs, basis_moms, extra_cons_sub)

    prop_lines = []
    prop_msq_syms: list[str] = []
    for p in spec.propagators:
        m2, msq_sym = _format_kira_mass_squared_expr(p.mass, spec, negated=False)
        if msq_sym and msq_sym not in prop_msq_syms:
            prop_msq_syms.append(msq_sym)
        pos_comb = parse_linear_combination(p.momentum, basis_moms, extra_cons_sub or None)
        mom_str = _format_linear_momentum(pos_comb) if extra_cons_sub else p.momentum
        if p.sign == 1:
            prop_lines.append(f'      - [ "{mom_str}", "{m2}" ]')
        elif p.sign == -1:
            # In Kira, `{ bilinear: [ [ p_a, p_b ], m2_term ] }` encodes `(p_a . p_b) - m2_term`.
            # Passing `[-k, k]` and `-m2` encodes `(-k . k) - (-m^2) = -(k^2 - m^2)` identically.
            neg_comb = {sym: -val for sym, val in pos_comb.items()}
            neg_mom_str = _format_linear_momentum(neg_comb)
            neg_m2, _ = _format_kira_mass_squared_expr(p.mass, spec, negated=True)
            prop_lines.append(f'      - {{ bilinear: [ [ "{neg_mom_str}", "{mom_str}" ], "{neg_m2}" ] }}')
        else:
            raise ValueError(f"Unsupported propagator sign {p.sign!r} in {spec.family_id}")

    fam_yaml = "\n".join([
        "integralfamilies:",
        f'  - name: "{topo}"',
        f"    loop_momenta: [{', '.join(spec.loop_momenta)}]",
        f"    top_level_sectors: [{', '.join(str(s) for s in top_secs)}]",
        "    propagators:",
        *prop_lines,
        "",
    ])


    # Build kinematics.yaml directly from solved external dot products (100% process-agnostic!)
    inv_set: list[str] = []
    sp_lines: list[str] = []
    dot_rules = getattr(ctx.dot_products, "raw_dot_products", ctx.dot_products)
    for (i, j), comb in sorted(dot_rules.items()):
        pa, pb = ext[i], ext[j]
        if not comb:
            sp_lines.append(f"    - [[{pa}, {pb}], 0]")
        else:
            terms_str: list[str] = []
            for inv_name, coeff in sorted(comb.items()):
                factors = []
                for factor in inv_name.split("*"):
                    base, _, exponent = factor.partition("^")
                    power = int(exponent or 1)
                    if base.startswith("__msq__:"):
                        base = _mass_squared_symbol_name(base.removeprefix("__msq__:"), spec)
                    elif (power % 2 == 0 and (base in spec.mass_values or base in spec.used_masses)
                          and not _is_already_squared_mass_symbol(base, spec)):
                        base = _mass_squared_symbol_name(base, spec)
                        power //= 2
                    if base != "1" and base not in inv_set:
                        inv_set.append(base)
                    factors.append(base if power == 1 else f"{base}^{power}")
                inv_name = "*".join(factors)
                if inv_name == "1":
                    terms_str.append(f"({coeff})")
                elif coeff == 1:
                    terms_str.append(inv_name)
                elif coeff == -1:
                    terms_str.append(f"-{inv_name}")
                else:
                    terms_str.append(f"({coeff})*{inv_name}")
            expr_rhs = " + ".join(terms_str).replace("+ -", "- ")
            sp_lines.append(f"    - [[{pa}, {pb}], {expr_rhs}]")

    for msq_s in prop_msq_syms:
        if msq_s != "0" and msq_s not in inv_set:
            inv_set.append(msq_s)
    for m_sym in spec.used_masses:
        m2 = _mass_squared_symbol_name(m_sym, spec)
        if m2 != "0" and m2 not in inv_set:
            inv_set.append(m2)

    kin_lines = ["kinematics:"]
    if len(all_kira_legs) >= 2:
        kin_lines.append(f"  incoming_momenta: [{all_kira_legs[0]}, {all_kira_legs[1]}]")
        rem_out = all_kira_legs[2:]
        if rem_out:
            kin_lines.append(f"  outgoing_momenta: [{', '.join(rem_out)}]")
    elif all_kira_legs:
        kin_lines.append(f"  incoming_momenta: [{', '.join(all_kira_legs)}]")
    if cons_items:
        dep_lhs, dep_rhs = cons_items[0]
        if extra_cons_sub:
            rhs_comb = parse_linear_combination(dep_rhs, all_kira_legs, extra_cons_sub)
            dep_rhs_fmt = _format_linear_momentum(rhs_comb).replace(" ", "")
        else:
            dep_rhs_fmt = dep_rhs.replace(" ", "")
        kin_lines.append(f"  momentum_conservation: [{dep_lhs}, {dep_rhs_fmt}]")
    kin_lines.append("  kinematic_invariants:")
    for inv in inv_set:
        kin_lines.append(f"    - [{inv}, 2]")
    kin_lines.append("  scalarproduct_rules:")
    kin_lines.extend(sp_lines)
    kin_lines.append("")
    pref_kints = parse_kira_integrals([KiraIntegral(topology=topo, indices=m) for m in masters])
    files = {
        "config/integralfamilies.yaml": fam_yaml,
        "config/kinematics.yaml": "\n".join(kin_lines),
        "preferred": "".join(m.format_kira(compact=True) + "\n" for m in pref_kints),
        "target": "\n".join(t.format_kira(compact=True) for t in target_kints) + "\n",
    }
    pt_input = None
    real_sq, complex_sq, _ = _extract_point_rationals_and_complex_symbols(spec)
    set_flags: list[str] = []
    if use_minimizer_kinematics_rewrite and real_sq:
        pt_input = {k: v for k, v in real_sq.items()}
        for k_sym, k_val in spec.kinematic_point.items():
            if k_sym in complex_sq:
                rk, ik = _parse_gaussian_rational(k_val, k_sym)
                pt_input[k_sym] = f"{rk} + ({ik})*I"
        for m_sym, m_val in spec.mass_values.items():
            msq_name = _mass_squared_symbol_name(m_sym, spec)
            if m_sym in complex_sq:
                pt_input[m_sym] = str(m_val)
            if msq_name in complex_sq:
                rm, im = _parse_gaussian_rational(m_val, m_sym)
                if _is_already_squared_mass_symbol(m_sym, spec):
                    pt_input[msq_name] = f"{rm} + ({im})*I"
                else:
                    pt_input[msq_name] = f"{rm * rm - im * im} + ({2 * rm * im})*I"
    else:
        # Pass exact rational specializations via Kira -s flags while keeping complex_sq symbolic for FireFly!
        for inv in inv_set:
            if inv in complex_sq:
                continue
            if inv in real_sq:
                set_flags.append(f"-s{inv}={real_sq[inv]}")

    sec_max_dots: dict[int, int] = defaultdict(int)
    for t in target_kints:
        sec_max_dots[t.sector_id] = max(sec_max_dots[t.sector_id], t.dots)
    env_by_top: dict[int, tuple[int, int]] = {}
    for ts in top_secs:
        t_props = ts.bit_count()
        max_d = max((dv for sid, dv in sec_max_dots.items() if (sid & ts) == sid), default=0)
        max_r = max((sid.bit_count() + dv for sid, dv in sec_max_dots.items() if (sid & ts) == sid), default=t_props)
        env_by_top[ts] = (max(max_r, t_props + min(max_d, 2)), max_d)

    max_s = max((sum(-a for a in t.indices if a < 0) for t in target_kints), default=0)
    return {
        "kira_topology": topo,
        "kira_squared_aliases": family_kira_squared_aliases(spec),
        "top_level_sectors": top_secs,
        "env_by_top": env_by_top,
        "set_flags": set_flags,
        "complex_symbolic_invariants": complex_sq,
        "target_count": len(target_kints),
        "master_count": len(masters),
        "max_s": max_s,
    }, files, pt_input


def _write_planned_kira_lowering_files(
    kira_dir: Path,
    files: Mapping[str, str],
    pt_input: Mapping[str, str] | None,
) -> None:
    """Write pre-planned Kira config, preferred, and target files without recomputing envelopes."""
    cfg_dir = kira_dir / "config"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    for name, content in files.items():
        if name == "preferred":
            write_preferred_masters_file(kira_dir / name, content.splitlines())
        else:
            (kira_dir / name).write_text(content, encoding="utf-8")
    if pt_input is not None:
        apply_kinematics_mode(
            kira_dir,
            kinematics_mode="numeric_point",
            point_rationals=dict(pt_input),
            cms_mode="keep_complex_mass_symbol",
            update_export_yaml=False,
        )


def stage_kira_lowering_directory(
    kira_dir: str | Path,
    spec: CanonicalFamilySpec,
    all_targets: Sequence[tuple[int, ...]],
    *,
    use_minimizer_kinematics_rewrite: bool = False,
    masters_override: Sequence[tuple[int, ...]] | None = None,
) -> dict[str, Any]:
    """Write ``config/{integralfamilies,kinematics}.yaml``, ``preferred``, and ``target`` for Kira 3."""
    kdir = Path(kira_dir)
    staged, files, pt_input = plan_kira_lowering_inputs(
        spec, all_targets, use_minimizer_kinematics_rewrite=use_minimizer_kinematics_rewrite,
        masters_override=masters_override,
    )
    _write_planned_kira_lowering_files(kdir, files, pt_input)
    return staged


def _write_lowering_jobs_yaml(
    kira_dir: Path,
    topo: str,
    env_by_top: Mapping[int, tuple[int, int]],
    *,
    s_seed: int,
    d_pad: int,
    use_firefly: bool = True,
) -> Path:
    reduce_lines = [
        f"      - {{topologies: [{topo}], sectors: [{ts}], r: {r_b + d_pad}, s: {s_seed}, d: {d_b + d_pad}}}"
        for ts, (r_b, d_b) in sorted(env_by_top.items())
    ]
    lines = [
        "jobs:",
        " - reduce_sectors:",
        "    reduce:",
        *reduce_lines,
        "    select_integrals:",
        "      select_mandatory_list:",
        f"        - [{topo}, target]",
        "    preferred_masters: preferred",
        "    integral_ordering: 5",
        "    run_symmetries: true",
        "    run_initiate: true",
    ]
    if use_firefly:
        lines.append("    run_firefly: true")
    else:
        lines.extend(["    run_triangular: true", "    run_back_substitution: true"])
    lines.extend([
        " - kira2math:",
        "    target:",
        f"      - [{topo}, target]",
    ])
    jobs_path = kira_dir / "jobs.yaml"
    jobs_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return jobs_path


def _strip_wl_comments(text: str) -> str:
    """Strip nested Mathematica ``(* ... *)`` comments while preserving other text."""
    out: list[str] = []
    depth = 0
    i = 0
    n = len(text)
    while i < n:
        if i + 1 < n and text[i] == "(" and text[i + 1] == "*":
            depth += 1
            i += 2
            continue
        if depth > 0 and i + 1 < n and text[i] == "*" and text[i + 1] == ")":
            depth -= 1
            i += 2
            continue
        if depth == 0:
            out.append(text[i])
        i += 1
    return "".join(out)


def verify_lowering_rules_closure(
    rules_path: Path,
    topo: str,
    target_tuples: Sequence[tuple[int, ...]],
    preferred_tuples: Sequence[tuple[int, ...]],
) -> dict[str, Any]:
    """Verify that Kira's exported lowering rules close 100% onto ``preferred_tuples`` without chains."""
    if not rules_path.is_file() or rules_path.stat().st_size == 0:
        return {"closed_onto_exact_pref": False, "error": f"Missing or empty {rules_path}"}
    raw_txt = rules_path.read_text(encoding="utf-8", errors="replace")
    txt = _strip_wl_comments(raw_txt)

    call_pat = re.compile(rf"(?<![A-Za-z0-9_$]){re.escape(topo)}\s*\[\s*([0-9,\s+\-]+)\s*\]")
    lhs_pat = re.compile(rf"(?<![A-Za-z0-9_$]){re.escape(topo)}\s*\[\s*([0-9,\s+\-]+)\s*\]\s*:?->")

    lhs_matches = list(lhs_pat.finditer(txt))
    lhs_list: list[tuple[int, ...]] = []
    lhs: set[tuple[int, ...]] = set()
    duplicate_lhs: set[tuple[int, ...]] = set()
    rhs_seen: set[tuple[int, ...]] = set()

    stray_before_first = False
    if lhs_matches:
        if call_pat.search(txt[: lhs_matches[0].start()]):
            stray_before_first = True
        for idx, m_lhs in enumerate(lhs_matches):
            tup = tuple(int(x) for x in m_lhs.group(1).split(","))
            lhs_list.append(tup)
            if tup in lhs:
                duplicate_lhs.add(tup)
            lhs.add(tup)
            rhs_end = lhs_matches[idx + 1].start() if idx + 1 < len(lhs_matches) else len(txt)
            rhs_chunk = txt[m_lhs.end() : rhs_end]
            for m_rhs in call_pat.finditer(rhs_chunk):
                rhs_seen.add(tuple(int(x) for x in m_rhs.group(1).split(",")))
    else:
        if call_pat.search(txt):
            stray_before_first = True

    chained_rhs = sorted(rhs_seen & lhs)
    rhs_masters = rhs_seen - lhs
    pref_set = {tuple(int(x) for x in p) for p in preferred_tuples}
    targ_set = {tuple(int(x) for x in t) for t in target_tuples}
    extra_rhs = sorted(rhs_seen - pref_set)
    unreduced_non_pref = sorted((targ_set - lhs) - pref_set)
    indep_masters = sorted((pref_set - lhs) | rhs_masters) if not chained_rhs and not stray_before_first else []

    closed_exact = (
        not stray_before_first
        and len(duplicate_lhs) == 0
        and len(chained_rhs) == 0
        and len(extra_rhs) == 0
        and len(unreduced_non_pref) == 0
        and len(indep_masters) == len(pref_set)
    )
    return {
        "target_count": len(targ_set),
        "lhs_reduced_count": len(lhs),
        "rhs_master_count": len(rhs_masters),
        "expected_master_count": len(pref_set),
        "chained_rhs_integrals": [list(x) for x in chained_rhs],
        "duplicate_lhs_integrals": [list(x) for x in sorted(duplicate_lhs)],
        "stray_integrals_outside_rules": stray_before_first,
        "extra_rhs_masters": [list(x) for x in extra_rhs],
        "unreduced_non_preferred": [list(x) for x in unreduced_non_pref],
        "independent_masters": [list(x) for x in indep_masters],
        "closed_onto_exact_pref": closed_exact,
    }


def _is_usable_lowering_closure(c_info: Mapping[str, Any] | None,
                                current_masters: Sequence[tuple[int, ...]]) -> bool:
    if c_info is None or c_info.get("error"):
        return False
    if c_info.get("closed_onto_exact_pref"):
        return True
    if any(c_info.get(key) for key in ("unreduced_non_preferred", "chained_rhs_integrals",
                                        "stray_integrals_outside_rules")):
        return False
    independent = {tuple(int(x) for x in m) for m in (c_info.get("independent_masters") or [])}
    return not independent or independent != set(current_masters)


def _default_cpu_ids(count: int) -> list[int]:
    if hasattr(os, "sched_getaffinity"):
        avail = sorted(os.sched_getaffinity(0))
        return avail[: max(1, min(count, len(avail)))]
    return list(range(max(1, count)))


def _build_effective_seed_schedule(
    seed_schedule: Sequence[tuple[int, int]],
    max_s: int,
) -> list[tuple[int, int]]:
    """Build deduplicated ``(s_seed, d_pad)`` schedule relative to ``max_s`` without clamping waste."""
    if not seed_schedule:
        return [(max(1, max_s), 0)]
    min_s0 = min(int(s0) for s0, _ in seed_schedule)
    out: list[tuple[int, int]] = []
    for s0, d_pad in seed_schedule:
        delta_s = max(0, int(s0) - min_s0)
        eff_s = max(int(s0), int(max_s) + delta_s)
        eff_d = max(0, int(d_pad))
        pair = (eff_s, eff_d)
        if any(ps >= eff_s and pd >= eff_d for ps, pd in out):
            continue
        out.append(pair)
    return out


def _kira_lowering_fingerprint(spec: CanonicalFamilySpec, topo: str, base_d0: int) -> dict[str, Any]:
    real_sq, complex_sq, _ = _extract_point_rationals_and_complex_symbols(spec)
    return {
        "family_id": spec.family_id,
        "kira_topology": topo,
        "loop_momenta": list(spec.loop_momenta),
        "external_momenta": list(spec.external_momenta),
        "momentum_conservation": {str(k): str(v) for k, v in sorted(spec.momentum_conservation.items())},
        "scalar_product_rules": {str(k): str(v) for k, v in sorted(spec.scalar_product_rules.items())},
        "propagators": [p.to_dict() for p in spec.propagators],
        "kinematic_point": {str(k): _canon_gaussian_str(v, k) for k, v in sorted(spec.kinematic_point.items())},
        "real_sq_rationals": dict(sorted(real_sq.items())),
        "complex_sq_symbols": sorted(complex_sq),
        "base_d0": int(base_d0),
    }


def _family_recurrence_spec_fingerprint(spec: CanonicalFamilySpec, topo: str, base_d0: int) -> dict[str, Any]:
    return {
        "kira_lowering": _kira_lowering_fingerprint(spec, topo, base_d0),
        "mass_scheme": str(getattr(spec, "mass_scheme", "complex_mass_scheme")),
        "i0_prescription": str(getattr(spec, "i0_prescription", "+i0")),
        "pre_squared_masses": sorted(_pre_squared_mass_symbols(spec)),
        "mass_squared_aliases": family_kira_squared_aliases(spec),
    }


def _is_disallowed_reuse_attempt(attempt_suffix: str) -> bool:
    if not attempt_suffix:
        return True
    return bool(_DISALLOWED_REUSE_ATTEMPT_RE.search(attempt_suffix))


def _iter_verified_candidate_dirs(
    runs_dir: Path,
    *,
    job_prefix: str,
    topo: str,
    current_work_dir: Path,
) -> list[Path]:
    """Return candidate run directories for ``(job_prefix, topo)``, strictly excluding ``_smoke-*``/foreign dirs."""
    out: list[Path] = []
    if current_work_dir.is_dir() and not _is_disallowed_reuse_attempt(current_work_dir.name):
        out.append(current_work_dir)
    if not runs_dir.is_dir():
        return out
    prefix = f"{job_prefix}_{topo}_"
    for cand in reversed(sorted(runs_dir.glob(f"{prefix}*"))):
        if cand == current_work_dir or not cand.is_dir():
            continue
        suffix = cand.name[len(prefix) :]
        if _is_disallowed_reuse_attempt(suffix):
            continue
        out.append(cand)
    return out


def probe_family_k_shift(
    workspace_root: str | Path,
    spec: CanonicalFamilySpec,
    *,
    base_d0: int = 4,
    target_d0s: Sequence[int] = (6, 8),
    target_max_laurent_pow: int = 2,
    target_precision_goal: int = 70,
    working_precision: int = 360,
    matrix_series_depth: int | None = None,
    existing_kira_rules_path: str | Path | None = None,
    threads: int = 16,
    cpu_ids: Sequence[int] | None = None,
    seed_schedule: Sequence[tuple[int, int]] = ((1, 0), (2, 0), (2, 1), (3, 0)),
    job_prefix: str = "ws2b-dshift",
    attempt: str = "v1",
    kira_bin: Path = DEFAULT_KIRA_BIN,
    fermat_bin: Path = DEFAULT_FERMAT_BIN,
    wolfram_bin: Path = DEFAULT_WOLFRAM,
    license_file: Path = DEFAULT_LICENSE,
    wls_script: Path = GENERIC_TARASOV_WLS,
) -> KShiftProbeResult:
    """Run (or reuse provenance-verified) Kira 3 lowering rules + mandatory >=360-digit ``k_shift`` probe."""
    if working_precision < 360:
        raise ValueError(f"WS-2B requires working_precision >= 360 for Tarasov inversion, got {working_precision}")
    if not target_d0s:
        raise ValueError(f"target_d0s must be non-empty for {spec.family_id!r}")
    target_d0_tuple = tuple(sorted(int(td) for td in target_d0s))
    if len(set(target_d0_tuple)) != len(target_d0_tuple):
        target_d0_tuple = tuple(sorted(set(target_d0_tuple)))
    for td in target_d0_tuple:
        if td <= base_d0 or (td - base_d0) % 2 != 0:
            raise ValueError(f"Invalid target dimension {td} from base_d0={base_d0}; expected base_d0 + 2*m")

    eff_series_depth = compute_initial_matrix_series_depth(
        base_d0=base_d0,
        target_d0s=target_d0_tuple,
        target_max_laurent_pow=target_max_laurent_pow,
        loop_order=spec.loop_order,
        requested_depth=matrix_series_depth,
    )

    ws = Workspace(workspace_root)
    runner = JobRunner(ws.root)
    rg = ResourceGuard(ws.root, min_mem_available_gib=130.0, hard_mem_redline_gib=105.0, min_disk_free_gib=120.0)
    snap_pre = rg.check()
    if not snap_pre.can_dispatch:
        raise RuntimeError(f"ResourceGuard blocked Tarasov dispatch: {snap_pre.reason}")

    topo = spec.kira_topology or sanitize_kira_topology_name(spec.family_id)
    card_masters = [tuple(int(x) for x in m) for m in spec.active_masters(base_d0)]
    masters = list(card_masters)
    expected_kira_fp = _kira_lowering_fingerprint(spec, topo, base_d0)
    expected_kira_fp_sha = _sha256_json(expected_kira_fp)
    family_spec_fp = _family_recurrence_spec_fingerprint(spec, topo, base_d0)
    family_spec_fp_sha = _sha256_json(family_spec_fp)
    kira_cache_key = {
        "family_spec": family_spec_fp,
        "mass_values": {str(k): _canon_gaussian_str(v, k) for k, v in sorted(spec.mass_values.items())},
        "card_masters": [list(m) for m in card_masters],
    }
    kira_cache_sha = _sha256_json(kira_cache_key)
    work_sha = _sha256_json({"kira": expected_kira_fp_sha, "masters": card_masters,
                             "rules": str(existing_kira_rules_path or "")})
    work_dir = ws.directory(f"runs/{job_prefix}_{topo}_{attempt}_{work_sha[:12]}")
    u_terms_path = work_dir / "tarasov_u_terms.json"
    cache_root = ws.writable(TARASOV_CACHE_RELDIR)
    cache_root.mkdir(parents=True, exist_ok=True)
    allow_cache_reuse = not _is_disallowed_reuse_attempt(attempt)

    def _get_raising_terms(basis_tuples: Sequence[tuple[int, ...]]) -> tuple[dict[str, Any], list[tuple[int, ...]]]:
        u_key_sha = _sha256_json(
            {
                "family_spec_sha256": family_spec_fp_sha,
                "masters": [list(m) for m in basis_tuples],
                "allow_negative_isp": True,
            }
        )
        u_cache_file = cache_root / "u_terms" / f"{u_key_sha}.json"
        if allow_cache_reuse and u_cache_file.is_file():
            try:
                cached_u = read_json(u_cache_file)
                if (
                    isinstance(cached_u, Mapping)
                    and cached_u.get("u_key_sha256") == u_key_sha
                    and isinstance(cached_u.get("u_terms"), Mapping)
                    and isinstance(cached_u.get("all_targets"), list)
                ):
                    return dict(cached_u["u_terms"]), [tuple(int(x) for x in t) for t in cached_u["all_targets"]]
            except (OSError, ValueError, TypeError):
                pass
        built_u, built_targets = build_tarasov_raising_terms(
            spec, master_tuples=basis_tuples, allow_negative_isp=True
        )
        if allow_cache_reuse:
            u_cache_file.parent.mkdir(parents=True, exist_ok=True)
            atomic_json(
                u_cache_file,
                {
                    "u_key_sha256": u_key_sha,
                    "u_terms": built_u,
                    "all_targets": [list(t) for t in built_targets],
                },
            )
        return built_u, built_targets

    def _get_closure_info(
        cand_rules: Path,
        kt_list: Sequence[tuple[int, ...]],
        basis_tuples: Sequence[tuple[int, ...]],
        *,
        rules_sha: str,
    ) -> dict[str, Any]:
        c_key_sha = _sha256_json(
            {
                "rules_sha256": rules_sha,
                "topo": topo,
                "kira_targets": [list(t) for t in kt_list],
                "masters": [list(m) for m in basis_tuples],
            }
        )
        c_cache_file = cache_root / "closure" / f"{c_key_sha}.json"
        if allow_cache_reuse and c_cache_file.is_file():
            try:
                cached_c = read_json(c_cache_file)
                if (
                    isinstance(cached_c, Mapping)
                    and cached_c.get("closure_key_sha256") == c_key_sha
                    and isinstance(cached_c.get("info"), Mapping)
                ):
                    info_out = dict(cached_c["info"])
                    if "independent_masters" in info_out and isinstance(info_out["independent_masters"], list):
                        info_out["independent_masters"] = [tuple(int(x) for x in m) for m in info_out["independent_masters"]]
                    return info_out
            except (OSError, ValueError, TypeError):
                pass
        info = verify_lowering_rules_closure(cand_rules, topo, kt_list, basis_tuples)
        if (
            allow_cache_reuse
            and not info.get("chained_rhs_integrals")
            and not info.get("stray_integrals_outside_rules")
        ):
            c_cache_file.parent.mkdir(parents=True, exist_ok=True)
            serializable_info = dict(info)
            for k_ser, v_ser in list(serializable_info.items()):
                if isinstance(v_ser, list) and v_ser and isinstance(v_ser[0], tuple):
                    serializable_info[k_ser] = [list(x) for x in v_ser]
            atomic_json(c_cache_file, {"closure_key_sha256": c_key_sha, "info": serializable_info})
        return info

    u_terms, all_targets = _get_raising_terms(masters)
    kira_targets = sorted(set(all_targets) | set(card_masters))
    atomic_json(u_terms_path, u_terms)

    kira_jid: str | None = None
    kira_elapsed = 0.0
    pruned_mib = 0.0
    verified_rules_sha: str | None = None

    def _try_accept_candidate_rules(
        cand_rules: Path,
        *,
        hinted_independent_masters: Sequence[Sequence[int]] | None = None,
        cand_rules_sha: str | None = None,
    ) -> bool:
        nonlocal masters, u_terms, all_targets, kira_targets, verified_rules_sha
        r_sha = cand_rules_sha or _sha256_file(cand_rules)
        c_info = _get_closure_info(cand_rules, kira_targets, masters, rules_sha=r_sha)
        if c_info.get("closed_onto_exact_pref"):
            verified_rules_sha = r_sha
            return True
        if c_info.get("chained_rhs_integrals") or c_info.get("stray_integrals_outside_rules"):
            return False
        candidate_bases: list[list[tuple[int, ...]]] = []
        if hinted_independent_masters:
            h_indep = [tuple(int(x) for x in m) for m in hinted_independent_masters]
            if h_indep and set(h_indep) != set(masters):
                candidate_bases.append(h_indep)
        cand_indep = [tuple(int(x) for x in m) for m in (c_info.get("independent_masters") or [])]
        if cand_indep and set(cand_indep) != set(masters) and cand_indep not in candidate_bases:
            candidate_bases.append(cand_indep)
        for basis_cand in candidate_bases:
            try:
                u_ind, t_ind = _get_raising_terms(basis_cand)
            except ValueError:
                continue
            kt_ind = sorted(set(t_ind) | set(card_masters))
            c_ind = _get_closure_info(cand_rules, kt_ind, basis_cand, rules_sha=r_sha)
            if c_ind.get("closed_onto_exact_pref"):
                masters = basis_cand
                u_terms, all_targets, kira_targets = u_ind, t_ind, kt_ind
                atomic_json(u_terms_path, u_terms)
                verified_rules_sha = r_sha
                return True
        return False

    if existing_kira_rules_path is not None:
        rules_path = Path(existing_kira_rules_path)
        if not _try_accept_candidate_rules(rules_path):
            c_fail = verify_lowering_rules_closure(rules_path, topo, kira_targets, masters)
            raise RuntimeError(f"Supplied Kira rules did not close onto exact preferred masters: {c_fail}")
    else:
        reused_rules_path: Path | None = None
        reused_source_tag: str | None = None

        # 1. Check workspace-scoped content-addressed Kira lowering cache first
        ca_kira_dir = ws.writable(f"{TARASOV_CACHE_RELDIR}/kira/{kira_cache_sha}")
        ca_prov_path = ca_kira_dir / "kira_lowering_provenance.json"
        ca_rules_path = ca_kira_dir / "kira_target.m"
        if not _is_disallowed_reuse_attempt(attempt) and ca_prov_path.is_file() and ca_rules_path.is_file():
            try:
                ca_prov = read_json(ca_prov_path)
            except (OSError, ValueError):
                ca_prov = {}
            ca_r_sha = _sha256_file(ca_rules_path) if isinstance(ca_prov, Mapping) else ""
            if (
                isinstance(ca_prov, Mapping)
                and ca_prov.get("schema_version") == SCHEMA_KIRA_LOWERING_PROVENANCE
                and ca_prov.get("kira_fingerprint") == expected_kira_fp
                and ca_prov.get("kira_cache_key") == kira_cache_key
                and ca_prov.get("kira_target_sha256") == ca_r_sha
                and _try_accept_candidate_rules(
                    ca_rules_path,
                    hinted_independent_masters=ca_prov.get("independent_masters"),
                    cand_rules_sha=ca_r_sha,
                )
            ):
                reused_rules_path = ca_rules_path
                reused_source_tag = f"cache-{kira_cache_sha[:12]}"

        # 2. Otherwise check provenance-verified non-smoke run directories
        if reused_rules_path is None and not _is_disallowed_reuse_attempt(attempt):
            runs_dir = ws.root / "runs"
            for cand_dir in _iter_verified_candidate_dirs(
                runs_dir, job_prefix=job_prefix, topo=topo, current_work_dir=work_dir
            ):
                prov_path = cand_dir / "kira" / "kira_lowering_provenance.json"
                cand_rules = cand_dir / "kira" / "results" / topo / "kira_target.m"
                if not (prov_path.is_file() and cand_rules.is_file()):
                    continue
                try:
                    prov = read_json(prov_path)
                except (OSError, ValueError):
                    continue
                cand_r_sha = _sha256_file(cand_rules) if isinstance(prov, Mapping) else ""
                if (
                    not isinstance(prov, Mapping)
                    or prov.get("schema_version") != SCHEMA_KIRA_LOWERING_PROVENANCE
                    or prov.get("kira_fingerprint") != expected_kira_fp
                    or prov.get("kira_target_sha256") != cand_r_sha
                ):
                    continue
                if _try_accept_candidate_rules(
                    cand_rules,
                    hinted_independent_masters=prov.get("independent_masters"),
                    cand_rules_sha=cand_r_sha,
                ):
                    reused_rules_path = cand_rules
                    reused_source_tag = cand_dir.name
                    # Backfill verified historical run rules into content-addressed cache
                    rules_sha_hist = cand_r_sha
                    hist_prov = {
                        "schema_version": SCHEMA_KIRA_LOWERING_PROVENANCE,
                        "kira_fingerprint": expected_kira_fp,
                        "kira_fingerprint_sha256": expected_kira_fp_sha,
                        "kira_cache_key": kira_cache_key,
                        "kira_cache_sha256": kira_cache_sha,
                        "kira_target_sha256": rules_sha_hist,
                        "independent_masters": [list(m) for m in masters],
                        "card_masters": [list(m) for m in card_masters],
                        "kira_job_id": prov.get("kira_job_id"),
                    }
                    ca_kira_dir.mkdir(parents=True, exist_ok=True)
                    _atomic_copyfile(cand_rules, ca_rules_path)
                    atomic_json(ca_prov_path, hist_prov)
                    break

        if reused_rules_path is not None:
            rules_path = reused_rules_path
            kira_jid = f"reused-{reused_source_tag}"
        else:
            kira_dir = ws.directory(work_dir / "kira")
            rules_path = kira_dir / "results" / topo / "kira_target.m"
            kira_env = {
                "FERMATPATH": str(fermat_bin),
                "LD_LIBRARY_PATH": f"{kira_bin.parents[1] / 'lib'}:{kira_bin.parents[1] / 'lib/x86_64-linux-gnu'}",
            }
            leased_cpus = list(cpu_ids) if cpu_ids else _default_cpu_ids(threads)

            cursor_path = kira_dir / "lowering_attempt.json"

            def run_lowering_seed(base_jid: str, staged: Mapping[str, Any], staged_files: Mapping[str, str],
                                  pt_input: Mapping[str, str] | None, eff_s: int, d_pad: int, basis_round: int):
                """Resume the durable attempt before modifying any of its Kira inputs or outputs."""
                retry = 0
                jobs_root = ws.root / "jobs"
                while (jobs_root / f"{base_jid}-retry{retry + 1}" / "spec.json").is_file():
                    retry += 1
                while True:
                    cand_jid = f"{base_jid}-retry{retry}" if retry else base_jid
                    job_dir = jobs_root / cand_jid
                    spec_path = job_dir / "spec.json"
                    fresh = not spec_path.is_file()
                    saved = {} if fresh else read_json(spec_path)
                    state = "QUEUED"
                    if not fresh:
                        if Path(saved.get("cwd", kira_dir)).resolve() != kira_dir.resolve():
                            raise ValueError(f"Tarasov lowering job {cand_jid} has a different workdir")
                        if hasattr(runner, "status"):
                            state = runner.status(cand_jid)["state"]
                        else:
                            state = next((read_json(job_dir / name)["state"] for name in ("result.json", "status.json")
                                          if (job_dir / name).is_file()), "QUEUED")
                        if state in ("FAILED", "CANCELLED") or (state == "SUCCEEDED" and not rules_path.is_file()):
                            retry += 1
                            continue
                    unlaunched = _is_unstarted_launch_intent(job_dir)
                    if fresh:
                        atomic_json(cursor_path, {"basis_round": basis_round, "masters": masters,
                                                  "seed": [eff_s, d_pad], "job_id": cand_jid})
                        for sub in ("tmp", "results", "firefly_saves", "sectormappings"):
                            shutil.rmtree(kira_dir / sub, ignore_errors=True)
                        _write_planned_kira_lowering_files(kira_dir, staged_files, pt_input)
                    if fresh or (unlaunched and state in ("QUEUED", "PENDING", "SUBMITTED")):
                        jobs_yaml = kira_dir / "jobs.yaml"
                        if fresh or not jobs_yaml.is_file():
                            _write_lowering_jobs_yaml(kira_dir, topo, staged["env_by_top"], s_seed=eff_s, d_pad=d_pad)
                        argv = [str(kira_bin), f"-p{len(leased_cpus)}", jobs_yaml.name, *staged["set_flags"]]
                        runner.submit(cand_jid, argv=saved.get("argv", argv), cwd=kira_dir,
                                      env=saved.get("env", kira_env), cpu_ids=leased_cpus,
                                      timeout_seconds=saved.get("timeout_seconds", 3600))
                    st_k = runner.wait(cand_jid, timeout_seconds=saved.get("timeout_seconds", 3600) + 20)
                    if st_k["state"] not in ("SUCCEEDED", "FAILED", "CANCELLED"):
                        raise TimeoutError(f"Tarasov lowering job {cand_jid} is still active")
                    c_info = None
                    if st_k["state"] == "SUCCEEDED" and rules_path.is_file():
                        try:
                            if fresh or all((kira_dir / name).read_bytes() == staged_files[name].encode()
                                            for name in ("config/integralfamilies.yaml", "config/kinematics.yaml")):
                                c_info = verify_lowering_rules_closure(rules_path, topo, kira_targets, masters)
                        except (OSError, ValueError):
                            if fresh:
                                raise
                    if fresh or _is_usable_lowering_closure(c_info, masters):
                        return cand_jid, st_k, c_info, fresh
                    retry += 1

            with (kira_dir / "lowering.lock").open("a") as lowering_lock:
                fcntl.flock(lowering_lock, fcntl.LOCK_EX)
                # Re-enter the seed that owns this mutable directory, including a refined basis.
                cursor = read_json(cursor_path) if cursor_path.is_file() else {}
                first_round = int(cursor.get("basis_round", 0))
                if cursor:
                    masters = [tuple(m) for m in cursor["masters"]]
                    u_terms, all_targets = build_tarasov_raising_terms(spec, master_tuples=masters, allow_negative_isp=True)
                    kira_targets = sorted(set(all_targets) | set(card_masters))
                    atomic_json(u_terms_path, u_terms)
                closed = False
                for basis_round in range(first_round, 3):
                    staged, staged_files, pt_input = plan_kira_lowering_inputs(
                        spec, kira_targets, masters_override=masters
                    )
                    eff_schedule = _build_effective_seed_schedule(seed_schedule, int(staged.get("max_s", 0)))
                    if cursor and basis_round == first_round:
                        previous_seed = tuple(cursor["seed"])
                        if previous_seed in eff_schedule:
                            eff_schedule = eff_schedule[eff_schedule.index(previous_seed):]
                        else:
                            eff_schedule.insert(0, previous_seed)
                    basis_refined = False
                    for eff_s, d_pad in eff_schedule:
                        round_tag = f"-r{basis_round}" if basis_round > 0 else ""
                        cand_jid = (
                            f"{job_prefix}-{topo.lower()}-kira-s{eff_s}d{d_pad}{round_tag}-"
                            f"{attempt}-{work_sha[:10]}"
                        )
                        cand_jid, st_k, c_info, fresh = run_lowering_seed(
                            cand_jid, staged, staged_files, pt_input, eff_s, d_pad, basis_round)
                        if c_info is not None:
                            if c_info.get("closed_onto_exact_pref"):
                                kira_jid = cand_jid
                                kira_elapsed += float(st_k.get("elapsed_seconds") or 0.0)
                                closed = True
                                break
                            if _is_usable_lowering_closure(c_info, masters):
                                indep_raw = c_info.get("independent_masters") or []
                                if len(indep_raw) == 0:
                                    raise ValueError(
                                        f"All preferred masters in {spec.family_id!r} reduced to identically zero in Kira"
                                    )
                                indep = [tuple(int(x) for x in m) for m in indep_raw]
                                kira_elapsed += float(st_k.get("elapsed_seconds") or 0.0)
                                masters = indep
                                u_terms, all_targets = build_tarasov_raising_terms(
                                    spec, master_tuples=masters, allow_negative_isp=True
                                )
                                kira_targets = sorted(set(all_targets) | set(card_masters))
                                atomic_json(u_terms_path, u_terms)
                                basis_refined = True
                                break
                    if closed or not basis_refined:
                        break
                if not closed:
                    raise RuntimeError(f"Kira lowering reduction failed closure for {spec.family_id}")

                rules_sha = _sha256_file(rules_path)
                prov_payload = {
                    "schema_version": SCHEMA_KIRA_LOWERING_PROVENANCE,
                    "kira_fingerprint": expected_kira_fp,
                    "kira_fingerprint_sha256": expected_kira_fp_sha,
                    "kira_cache_key": kira_cache_key,
                    "kira_cache_sha256": kira_cache_sha,
                    "kira_target_sha256": rules_sha,
                    "independent_masters": [list(m) for m in masters],
                    "card_masters": [list(m) for m in card_masters],
                    "kira_job_id": kira_jid,
                }
                atomic_json(kira_dir / "kira_lowering_provenance.json", prov_payload)
                if not _is_disallowed_reuse_attempt(attempt):
                    ca_kira_dir.mkdir(parents=True, exist_ok=True)
                    _atomic_copyfile(rules_path, ca_rules_path)
                    atomic_json(ca_prov_path, prov_payload)

                if fresh:
                    prune_rep = prune_kira_family_scratch(kira_dir, require_verified_export=False)
                    pruned_mib = float(prune_rep["reclaimed_mib"])
                snap_mid = rg.check()
                if snap_mid.disk_free_gib < 120.0:
                    raise RuntimeError(f"DiskFree dropped below 120 GiB after Kira run: {snap_mid.disk_free_gib:.2f} GiB")

    # Run (or reuse content-addressed) >=360-digit k_shift probe & SeriesData matrix inversion
    userbase = ws.wolfram_userbase(noinit=True)
    _, _, mass_vals_wl = _extract_point_rationals_and_complex_symbols(spec)
    kin_point_wl = {str(k): str(v) for k, v in sorted(spec.kinematic_point.items())}

    wls_sha = _sha256_file(wls_script)
    kira_rules_sha = verified_rules_sha or _sha256_file(rules_path)
    u_terms_sha = _sha256_file(u_terms_path)

    probe_physics_key = {
        "family_spec": family_spec_fp,
        "family_spec_sha256": family_spec_fp_sha,
        "pre_squared_masses": sorted(_pre_squared_mass_symbols(spec)),
        "mass_squared_aliases": {m: _mass_squared_symbol_name(m, spec) for m in spec.mass_values},
        "family_id": spec.family_id,
        "kira_topology": topo,
        "tarasov_wls_sha256": wls_sha,
        "kira_target_sha256": kira_rules_sha,
        "u_terms_sha256": u_terms_sha,
        "kinematic_point": {str(k): _canon_gaussian_str(v, k) for k, v in sorted(spec.kinematic_point.items())},
        "mass_values": {str(k): _canon_gaussian_str(v, k) for k, v in sorted(mass_vals_wl.items())},
        "ordered_masters": [list(m) for m in masters],
        "projected_card_masters": [list(m) for m in card_masters],
        "base_d0": int(base_d0),
        "target_d0s": list(target_d0_tuple),
        "loop_order": int(spec.loop_order),
        "working_precision": int(working_precision),
    }
    probe_key_sha = _sha256_json(probe_physics_key)
    req_payload: dict[str, Any] = {
        "mode": "k_shift_only",
        "family_id": spec.family_id,
        "kira_topology": topo,
        "family_spec_sha256": family_spec_fp_sha,
        "loop_order": spec.loop_order,
        "base_d0": base_d0,
        "target_d0s": list(target_d0_tuple),
        "ordered_masters": [list(m) for m in masters],
        "projected_card_masters": [list(m) for m in card_masters],
        "kinematic_point": kin_point_wl,
        "mass_values": mass_vals_wl,
        "pre_squared_masses": sorted(_pre_squared_mass_symbols(spec)),
        "mass_squared_aliases": {m: _mass_squared_symbol_name(m, spec) for m in spec.mass_values},
        "kira_rules_path": str(rules_path),
        "tarasov_u_terms_path": str(u_terms_path),
        "tarasov_wls_sha256": wls_sha,
        "kira_target_sha256": kira_rules_sha,
        "u_terms_sha256": u_terms_sha,
        "working_precision": working_precision,
        "matrix_series_depth": eff_series_depth,
        "target_max_laurent_pow": target_max_laurent_pow,
    }
    probe_sha = _sha256_json(req_payload)
    kshift_dir = ws.directory(work_dir / f"kshift_probe_{probe_sha[:12]}")
    matrices_cache_path = kshift_dir / f"matrices_cache_{probe_sha[:12]}.wl"
    rep_path = kshift_dir / f"tarasov_probe_report_{probe_sha[:10]}.json"
    req_payload["matrices_cache_wl_path"] = str(matrices_cache_path)
    ca_probe_family_dir = ws.writable(f"{TARASOV_CACHE_RELDIR}/probes/{probe_key_sha}")

    if not _is_disallowed_reuse_attempt(attempt) and ca_probe_family_dir.is_dir():
        cand_depth_dirs: list[tuple[int, Path]] = []
        for sub_p in ca_probe_family_dir.iterdir():
            if not sub_p.is_dir() or not sub_p.name.startswith("d"):
                continue
            try:
                d_val = int(sub_p.name[1:])
            except ValueError:
                continue
            if d_val >= eff_series_depth:
                cand_depth_dirs.append((d_val, sub_p))
        cand_depth_dirs.sort(key=lambda item: item[0])

        for _, cand_pdir in cand_depth_dirs:
            ca_probe_meta = cand_pdir / "probe_provenance.json"
            ca_probe_rep = cand_pdir / "tarasov_dshift_report.json"
            ca_probe_mat = cand_pdir / "tarasov_matrices.wl"
            if not (ca_probe_meta.is_file() and ca_probe_rep.is_file() and ca_probe_mat.is_file()):
                continue
            try:
                p_meta = read_json(ca_probe_meta)
                p_rep = read_json(ca_probe_rep)
                cached_depth = int(p_rep.get("matrix_series_depth") or 0)
                probed_pow_cached = int(p_rep.get("target_max_laurent_pow_probed", target_max_laurent_pow))
                actual_mat_sha = _sha256_file(ca_probe_mat)
                actual_rep_sha = _sha256_file(ca_probe_rep)
            except (OSError, ValueError, TypeError):
                continue
            expected_depth_fp_sha = _sha256_json({**probe_physics_key, "matrix_series_depth": cached_depth})
            if (
                isinstance(p_meta, Mapping)
                and isinstance(p_rep, Mapping)
                and p_meta.get("probe_physics_key") == probe_physics_key
                and p_meta.get("probe_fingerprint_sha256") == expected_depth_fp_sha
                and p_rep.get("passed") is True
                and cached_depth >= eff_series_depth
                and probed_pow_cached >= int(target_max_laurent_pow)
                and bool(actual_mat_sha)
                and p_meta.get("matrices_cache_sha256") == p_rep.get("matrices_cache_sha256") == actual_mat_sha
                and p_meta.get("report_sha256") == actual_rep_sha
                and bool(p_meta.get("request_sha256"))
                and p_rep.get("request_sha256") == p_meta["request_sha256"]
                and p_rep.get("outputs_sha256") == {p_meta.get("matrix_output_path"): p_rep["matrices_cache_sha256"]}
            ):
                if ca_probe_mat.resolve() != matrices_cache_path.resolve():
                    _atomic_copyfile(ca_probe_mat, matrices_cache_path)
                if ca_probe_rep.resolve() != rep_path.resolve():
                    atomic_json(rep_path, p_rep)
                k_by_target = {int(k): int(v) for k, v in (p_rep.get("k_shift_by_target_d0") or {}).items()}
                max_ks = max(k_by_target.values(), default=0)
                elev = compute_elevated_d4_config(
                    loop_order=spec.loop_order,
                    target_max_laurent_pow=target_max_laurent_pow,
                    target_precision_goal=target_precision_goal,
                    max_k_shift=max_ks,
                )
                inv_res = {int(k): str(v) for k, v in (p_rep.get("inverse_residuals_by_step_d0") or {}).items()}
                return KShiftProbeResult(
                    family_id=spec.family_id,
                    kira_topology=topo,
                    loop_order=spec.loop_order,
                    base_d0=base_d0,
                    target_d0s=target_d0_tuple,
                    master_count=len(masters),
                    working_precision=working_precision,
                    k_shift_by_target_d0=k_by_target,
                    max_k_shift=max_ks,
                    recommended_base_eps_order=elev["base_eps_order"],
                    recommended_base_precision_goal=elev["base_precision_goal"],
                    target_precision_goal=target_precision_goal,
                    probed_max_laurent_pow=probed_pow_cached,
                    inverse_residuals_by_step_d0=inv_res,
                    kira_rules_path=str(rules_path),
                    u_terms_path=str(u_terms_path),
                    matrices_cache_wl_path=str(matrices_cache_path),
                    kira_job_id=kira_jid,
                    kshift_job_id=f"reused-cache-{probe_key_sha[:12]}",
                    kira_elapsed_seconds=round(kira_elapsed, 3),
                    inversion_elapsed_seconds=0.0,
                    pruned_scratch_mib=round(pruned_mib, 3),
                    passed=True,
                    independent_masters=tuple(masters),
                    card_masters=tuple(card_masters),
                    matrix_series_depth=cached_depth,
                    cache_fingerprint=p_rep.get("cache_fingerprint"),
                )

    req_sha = _sha256_json(req_payload)
    req_payload["request_sha256"] = req_sha
    req_path = kshift_dir / f"tarasov_probe_request_{probe_sha[:10]}.json"
    atomic_json(req_path, req_payload)

    wolfram_argv = [str(wolfram_bin), "-nopaclet", "-noinit", "-noprompt", "-script", str(wls_script)]
    base_kshift_jid = f"{job_prefix}-{topo.lower()}-kshift-{attempt}-{req_sha[:10]}"
    kshift_jid = base_kshift_jid
    for retry_idx in range(16):
        cand_jid = base_kshift_jid if retry_idx == 0 else f"{base_kshift_jid}-r{retry_idx}"
        cand_spec_p = ws.root / "jobs" / cand_jid / "spec.json"
        if not cand_spec_p.exists():
            kshift_jid = cand_jid
            break
        saved_spec = read_json(cand_spec_p)
        res_p = cand_spec_p.with_name("result.json")
        if ("argv" not in saved_spec or saved_spec.get("argv") == wolfram_argv) and (
            not res_p.is_file() or read_json(res_p).get("state") == "SUCCEEDED"
        ):
            kshift_jid = cand_jid
            break
    if not (ws.root / "jobs" / kshift_jid / "spec.json").exists():
        rep_path.unlink(missing_ok=True)
        matrices_cache_path.unlink(missing_ok=True)

    wl_env = {
        "HEP_DSHIFT_REQUEST": str(req_path),
        "HEP_DSHIFT_OUT": str(kshift_dir),
        "HEP_DSHIFT_REPORT_PATH": str(rep_path),
        "WOLFRAM_USERBASE": str(userbase),
        "WOLFRAM_PACLET_ALLOW_INTERNET": "0",
    }
    if license_file.is_file():
        wl_env["WOLFRAMINIT"] = "-pwfile " + shlex.quote(str(license_file))

    wl_cpus = (list(cpu_ids)[:2] if cpu_ids else _default_cpu_ids(2))
    runner.submit(
        kshift_jid,
        argv=wolfram_argv,
        cwd=kshift_dir,
        env=wl_env,
        timeout_seconds=1800,
        cpu_ids=wl_cpus,
    )
    st_wl = runner.wait(kshift_jid, timeout_seconds=1820)
    if st_wl.get("state") != "SUCCEEDED" or st_wl.get("exit_code") != 0 or not rep_path.is_file():
        raise RuntimeError(f"Wolfram k_shift probe failed for {spec.family_id}: {st_wl}")
    rep = read_json(rep_path)
    if rep.get("request_sha256") != req_sha:
        raise RuntimeError(f"Stale or mismatched k_shift report digest for {spec.family_id}: {rep}")
    if (rep.get("passed") is not True or not matrices_cache_path.is_file()
            or rep.get("matrices_cache_sha256") != _sha256_file(matrices_cache_path)
            or rep.get("outputs_sha256") != {str(matrices_cache_path): rep["matrices_cache_sha256"]}):
        raise RuntimeError(f"Wolfram k_shift validation failed: {rep}")

    actual_depth = int(rep.get("matrix_series_depth") or eff_series_depth)
    if not _is_disallowed_reuse_attempt(attempt):
        ca_probe_dir = ws.writable(f"{TARASOV_CACHE_RELDIR}/probes/{probe_key_sha}/d{actual_depth:04d}")
        ca_probe_dir.mkdir(parents=True, exist_ok=True)
        ca_probe_mat = ca_probe_dir / "tarasov_matrices.wl"
        ca_probe_rep = ca_probe_dir / "tarasov_dshift_report.json"
        ca_probe_meta = ca_probe_dir / "probe_provenance.json"
        _atomic_copyfile(matrices_cache_path, ca_probe_mat)
        rep_cached = dict(rep, target_max_laurent_pow_probed=int(target_max_laurent_pow))
        atomic_json(ca_probe_rep, rep_cached)
        atomic_json(
            ca_probe_meta,
            {
                "probe_physics_key": probe_physics_key,
                "probe_fingerprint_sha256": _sha256_json(
                    {**probe_physics_key, "matrix_series_depth": actual_depth}
                ),
                "matrix_series_depth": actual_depth,
                "matrices_cache_sha256": _sha256_file(ca_probe_mat),
                "report_sha256": _sha256_file(ca_probe_rep),
                "source_attempt": attempt,
                "request_sha256": req_sha,
                "matrix_output_path": str(matrices_cache_path),
            },
        )

    k_by_target = {int(k): int(v) for k, v in (rep.get("k_shift_by_target_d0") or {}).items()}
    max_ks = max(k_by_target.values(), default=0)
    elev = compute_elevated_d4_config(
        loop_order=spec.loop_order,
        target_max_laurent_pow=target_max_laurent_pow,
        target_precision_goal=target_precision_goal,
        max_k_shift=max_ks,
    )
    inv_res = {int(k): str(v) for k, v in (rep.get("inverse_residuals_by_step_d0") or {}).items()}

    return KShiftProbeResult(
        family_id=spec.family_id,
        kira_topology=topo,
        loop_order=spec.loop_order,
        base_d0=base_d0,
        target_d0s=target_d0_tuple,
        master_count=len(masters),
        working_precision=working_precision,
        k_shift_by_target_d0=k_by_target,
        max_k_shift=max_ks,
        recommended_base_eps_order=elev["base_eps_order"],
        recommended_base_precision_goal=elev["base_precision_goal"],
        target_precision_goal=target_precision_goal,
        probed_max_laurent_pow=int(target_max_laurent_pow),
        inverse_residuals_by_step_d0=inv_res,
        kira_rules_path=str(rules_path),
        u_terms_path=str(u_terms_path),
        matrices_cache_wl_path=str(matrices_cache_path),
        kira_job_id=kira_jid,
        kshift_job_id=kshift_jid,
        kira_elapsed_seconds=round(kira_elapsed, 3),
        inversion_elapsed_seconds=round(float(rep.get("matrix_inversion_seconds") or 0.0), 3),
        pruned_scratch_mib=round(pruned_mib, 3),
        passed=True,
        independent_masters=tuple(masters),
        card_masters=tuple(card_masters),
        matrix_series_depth=actual_depth,
        cache_fingerprint=rep.get("cache_fingerprint"),
    )


def apply_tarasov_dimension_shift(
    workspace_root: str | Path,
    spec: CanonicalFamilySpec,
    probe: KShiftProbeResult,
    base_values_wl_path: str | Path,
    *,
    output_max_laurent_pow: int = 2,
    output_precision_goal: int | None = None,
    projected_family_spec: CanonicalFamilySpec | None = None,
    matrix_series_depth: int | None = None,
    reference_bc_by_d0: Mapping[int, str | Path] | None = None,
    cpu_ids: Sequence[int] | None = None,
    job_prefix: str = "ws2b-dshift",
    attempt: str = "v1",
    wolfram_bin: Path = DEFAULT_WOLFRAM,
    license_file: Path = DEFAULT_LICENSE,
    wls_script: Path = GENERIC_TARASOV_WLS,
) -> dict[str, Any]:
    """Apply pre-verified Tarasov shift matrices to elevated ``D0 = base_d0`` values via ``JobRunner``."""
    if not probe.target_d0s:
        raise ValueError(f"probe.target_d0s must be non-empty for {spec.family_id!r}")
    for td in probe.target_d0s:
        if int(td) <= int(probe.base_d0) or (int(td) - int(probe.base_d0)) % 2 != 0:
            raise ValueError(f"Invalid target dimension {td} from base_d0={probe.base_d0}")

    ws = Workspace(workspace_root)
    runner = JobRunner(ws.root)
    rg = ResourceGuard(ws.root, min_mem_available_gib=130.0, hard_mem_redline_gib=105.0, min_disk_free_gib=120.0)
    snap_pre = rg.check()
    if not snap_pre.can_dispatch:
        raise RuntimeError(f"ResourceGuard blocked Tarasov apply: {snap_pre.reason}")

    topo = probe.kira_topology
    userbase = ws.wolfram_userbase(noinit=True)
    _, _, mass_vals_wl = _extract_point_rationals_and_complex_symbols(spec)
    kin_point_wl = {str(k): str(v) for k, v in sorted(spec.kinematic_point.items())}
    masters = list(probe.independent_masters) if probe.independent_masters else list(spec.active_masters(probe.base_d0))
    proj_card_masters = list(probe.card_masters) if probe.card_masters else list(masters)
    family_spec_fp_sha = _sha256_json(_family_recurrence_spec_fingerprint(spec, topo, probe.base_d0))

    probed_depth = int(getattr(probe, "matrix_series_depth", 24) or 24)
    probed_max_pow = getattr(probe, "probed_max_laurent_pow", None)
    if matrix_series_depth is not None or (
        probed_max_pow is not None and int(output_max_laurent_pow) > int(probed_max_pow)
    ):
        dyn_apply_depth = compute_initial_matrix_series_depth(
            base_d0=probe.base_d0,
            target_d0s=probe.target_d0s,
            target_max_laurent_pow=output_max_laurent_pow,
            loop_order=spec.loop_order,
            max_k_shift_hint=probe.max_k_shift,
            requested_depth=matrix_series_depth,
        )
        eff_apply_depth = max(probed_depth, dyn_apply_depth)
    else:
        eff_apply_depth = probed_depth

    base_val_p = Path(base_values_wl_path).resolve()
    base_meta = _inspect_values_wl_metadata(base_val_p)
    expected_base_nid = compute_family_numeric_identity(spec, d0=probe.base_d0, ordered_masters=masters)
    allowed_base_ids = {expected_base_nid}
    if projected_family_spec is not None:
        projected_nid = compute_family_numeric_identity(projected_family_spec, d0=probe.base_d0, ordered_masters=masters)
        if projected_nid != expected_base_nid or projected_family_spec.family_id != spec.family_id:
            _verify_transport_card_spec_equivalence(
                spec, projected_family_spec, d0=probe.base_d0, ordered_masters=masters,
            )
        allowed_base_ids.add(projected_nid)
    embedded_nid = base_meta["embedded_numeric_identity"]
    voucher_path = base_val_p.parent / "completion.json"
    if voucher_path.is_file():
        voucher = read_json(voucher_path)
        if isinstance(voucher.get("vouchers_by_d0"), dict):
            voucher = voucher["vouchers_by_d0"].get(str(probe.base_d0), {})
        voucher_nid = voucher.get("numeric_identity")
        if not voucher_nid or voucher_nid != embedded_nid:
            raise NumericIdentityMismatchError("Tarasov base pack and completion voucher disagree on NumericIdentity")
        if voucher.get("values_wl_sha256", base_meta["sha256"]) != base_meta["sha256"]:
            raise NumericIdentityMismatchError("Tarasov base completion voucher SHA256 mismatch")
        if voucher_nid not in allowed_base_ids:
            for candidate in tuple(allowed_base_ids):
                allowed_base_ids.update(_verified_legacy_values_id(voucher_path, voucher, candidate, spec.family_id))
    if (base_meta["requires_numeric_identity"] or voucher_path.is_file()) and embedded_nid not in allowed_base_ids:
        raise NumericIdentityMismatchError(f"Tarasov base NumericIdentity {embedded_nid!r} differs from requested family")
    wls_p = Path(wls_script)
    mat_p = Path(probe.matrices_cache_wl_path)
    kira_p = Path(probe.kira_rules_path)
    uterms_p = Path(probe.u_terms_path)

    ref_map = {str(k): str(v) for k, v in sorted((reference_bc_by_d0 or {}).items(), key=lambda kv: str(kv[0]))}
    input_digests = {
        "wls_sha256": _sha256_file(wls_p) if wls_p.is_file() else "MISSING",
        "base_values_sha256": base_meta["sha256"],
        "matrices_cache_sha256": _sha256_file(mat_p) if mat_p.is_file() else "MISSING",
        "kira_target_sha256": _sha256_file(kira_p) if kira_p.is_file() else "MISSING",
        "u_terms_sha256": _sha256_file(uterms_p) if uterms_p.is_file() else "MISSING",
        "ref_sha256": {
            k: (_sha256_file(v) if Path(v).is_file() else f"MISSING:{v}")
            for k, v in sorted(ref_map.items())
        },
    }
    req_payload: dict[str, Any] = {
        "mode": "apply",
        "family_id": spec.family_id,
        "kira_topology": topo,
        "family_spec_sha256": family_spec_fp_sha,
        "loop_order": spec.loop_order,
        "base_d0": probe.base_d0,
        "target_d0s": list(probe.target_d0s),
        "ordered_masters": [list(m) for m in masters],
        "projected_card_masters": [list(m) for m in proj_card_masters],
        "numeric_identity_by_d0": {
            str(dim): compute_family_numeric_identity(
                projected_family_spec or spec, d0=dim, ordered_masters=proj_card_masters
            )
            for dim in (probe.base_d0, *probe.target_d0s)
        },
        "kinematic_point": kin_point_wl,
        "mass_values": mass_vals_wl,
        "pre_squared_masses": sorted(_pre_squared_mass_symbols(spec)),
        "mass_squared_aliases": {m: _mass_squared_symbol_name(m, spec) for m in spec.mass_values},
        "kira_rules_path": probe.kira_rules_path,
        "tarasov_u_terms_path": probe.u_terms_path,
        "matrices_cache_wl_path": probe.matrices_cache_wl_path,
        "base_values_wl_path": str(base_val_p),
        "base_values_sha256": base_meta["sha256"],
        "expected_base_numeric_identity": embedded_nid or expected_base_nid,
        "reference_bc_by_d0": ref_map,
        "reference_bc_sha256_by_d0": input_digests["ref_sha256"],
        "matrices_cache_sha256": input_digests["matrices_cache_sha256"],
        "tarasov_wls_sha256": input_digests["wls_sha256"],
        "kira_target_sha256": input_digests["kira_target_sha256"],
        "u_terms_sha256": input_digests["u_terms_sha256"],
        "working_precision": probe.working_precision,
        "matrix_series_depth": eff_apply_depth,
        "target_max_laurent_pow": output_max_laurent_pow,
    }
    if output_precision_goal is None:
        output_precision_goal = getattr(probe, "target_precision_goal", None)
    eff_out_prec = int(output_precision_goal or 0)
    if eff_out_prec > 0:
        req_payload["output_precision_goal"] = eff_out_prec
    req_sha = _sha256_json({"req": req_payload, "inputs": input_digests})
    req_payload["request_sha256"] = req_sha

    apply_dir = ws.directory(f"runs/{job_prefix}_{topo}_{attempt}/apply_shift_{req_sha[:12]}")
    wolfram_argv = [str(wolfram_bin), "-nopaclet", "-noinit", "-noprompt", "-script", str(wls_script)]
    base_apply_jid = f"{job_prefix}-{topo.lower()}-apply-{attempt}-{req_sha[:10]}"
    apply_jid = base_apply_jid
    for retry_idx in range(16):
        cand_jid = base_apply_jid if retry_idx == 0 else f"{base_apply_jid}-r{retry_idx}"
        cand_spec_p = ws.root / "jobs" / cand_jid / "spec.json"
        if not cand_spec_p.exists():
            apply_jid = cand_jid
            break
        saved_spec = read_json(cand_spec_p)
        res_p = cand_spec_p.with_name("result.json")
        if ("argv" not in saved_spec or saved_spec.get("argv") == wolfram_argv) and (
            not res_p.is_file() or read_json(res_p).get("state") == "SUCCEEDED"
        ):
            apply_jid = cand_jid
            break
    rep_path = apply_dir / f"tarasov_dshift_report_{req_sha[:10]}.json"
    legacy_rep_path = apply_dir / "tarasov_dshift_report.json"
    req_path = apply_dir / f"tarasov_apply_request_{req_sha[:10]}.json"
    atomic_json(req_path, req_payload)

    if not (ws.root / "jobs" / apply_jid / "spec.json").exists():
        rep_path.unlink(missing_ok=True)
        legacy_rep_path.unlink(missing_ok=True)

    wl_env = {
        "HEP_DSHIFT_REQUEST": str(req_path),
        "HEP_DSHIFT_OUT": str(apply_dir),
        "HEP_DSHIFT_REPORT_PATH": str(rep_path),
        "WOLFRAM_USERBASE": str(userbase),
        "WOLFRAM_PACLET_ALLOW_INTERNET": "0",
    }
    if license_file.is_file():
        wl_env["WOLFRAMINIT"] = "-pwfile " + shlex.quote(str(license_file))

    wl_cpus = (list(cpu_ids)[:2] if cpu_ids else _default_cpu_ids(2))
    runner.submit(
        apply_jid,
        argv=wolfram_argv,
        cwd=apply_dir,
        env=wl_env,
        timeout_seconds=1800,
        cpu_ids=wl_cpus,
    )
    st = runner.wait(apply_jid, timeout_seconds=1820)
    snap_post = rg.check()

    dependencies = [
        (path, input_digests[key], "MISSING") for path, key in (
            (base_val_p, "base_values_sha256"), (mat_p, "matrices_cache_sha256"),
            (kira_p, "kira_target_sha256"), (uterms_p, "u_terms_sha256"), (wls_p, "wls_sha256"),
        )
    ]
    dependencies.extend((Path(v), input_digests["ref_sha256"][k], f"MISSING:{v}") for k, v in ref_map.items())
    mutated = []
    for path, expected, missing in dependencies:
        try:
            current = _sha256_file(path) if path.is_file() else missing
        except OSError:
            current = None
        if current != expected:
            mutated.append(str(path))

    job_succeeded = st.get("state") == "SUCCEEDED" and st.get("exit_code") == 0
    cand_rep_file = rep_path if rep_path.is_file() else (legacy_rep_path if legacy_rep_path.is_file() else None)
    loaded_rep: dict[str, Any] | None = None
    if cand_rep_file is not None:
        raw_r = read_json(cand_rep_file)
        if isinstance(raw_r, dict) and raw_r.get("request_sha256") == req_sha:
            loaded_rep = dict(raw_r)

    if mutated:
        rep = dict(loaded_rep or {}, passed=False, request_sha256=req_sha,
                   error="Input dependency mutated during Tarasov apply: " + ", ".join(mutated))
        atomic_json(rep_path, rep)
        atomic_json(legacy_rep_path, rep)
    elif not job_succeeded or loaded_rep is None:
        rep: dict[str, Any] = {
            "passed": False,
            "error": (
                loaded_rep.get("error")
                if (loaded_rep is not None and loaded_rep.get("error"))
                else f"Apply job did not succeed cleanly; state={st.get('state')}, exit_code={st.get('exit_code')}"
            ),
            "request_sha256": req_sha,
        }
        if loaded_rep is not None and "checks" in loaded_rep:
            rep["checks"] = loaded_rep["checks"]
    else:
        rep = loaded_rep
        if rep.get("passed") is not True:
            rep["passed"] = False
        else:
            files_map = dict(rep.get("shifted_files_by_d0") or {})
            prev_shas = dict(rep.get("shifted_files_sha256_by_d0") or {})
            verified_shas: dict[str, str] = {}
            files_ok = bool(files_map)
            for td in probe.target_d0s:
                if str(td) not in files_map:
                    files_ok = False
                    rep["error"] = f"Missing target D0={td} in shifted_files_by_d0"
                    break
            if files_ok:
                for dk, fpath_str in sorted(files_map.items()):
                    fp_obj = Path(fpath_str)
                    if fp_obj != apply_dir / f"shifted_values_d{dk}.wl" or not fp_obj.is_file() or fp_obj.stat().st_size == 0:
                        files_ok = False
                        rep["error"] = f"Missing or empty shifted output file for D0={dk}: {fp_obj}"
                        break
                    try:
                        if eff_out_prec > 0:
                            meta = _inspect_values_wl_metadata(fp_obj)
                            cur_sha = meta["sha256"]
                            exported_goal = int(rep.get("exported_precision_goal_by_d0", {}).get(dk, eff_out_prec))
                            report_goal = int(rep.get("output_precision_goal", eff_out_prec))
                            reported_min = float(rep.get("actual_min_precision_by_d0", {}).get(dk, meta["min_inexact_precision"]))
                            if (meta["has_empty_canonical_rules"] or report_goal < eff_out_prec
                                    or exported_goal < eff_out_prec or not (reported_min >= eff_out_prec - 1e-6)
                                    or meta["min_inexact_precision"] < eff_out_prec - 1e-6):
                                raise ValueError(f"D0={dk} output does not certify {eff_out_prec} digits")
                        else:
                            cur_sha = _sha256_file(fp_obj)
                    except (OSError, ValueError, TypeError, AttributeError, OverflowError) as exc:
                        files_ok = False
                        rep["error"] = f"Invalid shifted output precision for {fp_obj}: {exc}"
                        break
                    if (prev_shas.get(dk) != cur_sha or not isinstance(rep.get("outputs_sha256"), dict)
                            or rep["outputs_sha256"].get(str(fp_obj)) != cur_sha):
                        files_ok = False
                        rep["error"] = f"Tampered shifted output SHA256 for D0={dk}: {fp_obj}"
                        break
                    verified_shas[dk] = cur_sha
            if not files_ok:
                rep["passed"] = False
            else:
                rep["shifted_files_by_d0"] = files_map
                rep["shifted_files_sha256_by_d0"] = verified_shas
                rep.setdefault("shifted_values_by_d0", dict(files_map))
                atomic_json(rep_path, rep)
                if legacy_rep_path != rep_path:
                    atomic_json(legacy_rep_path, rep)

    rep["apply_job_id"] = apply_jid
    rep["apply_job_state"] = st.get("state")
    rep["apply_job_exit_code"] = st.get("exit_code")
    rep["apply_job_elapsed_seconds"] = st.get("elapsed_seconds")
    rep["resource_pre"] = snap_pre.to_dict()
    rep["resource_post"] = snap_post.to_dict()
    return rep
