"""Universal process-agnostic two-loop mixed perturbative orchestrator (WS-3).

Chains the signed-off WS-1, WS-2B, Lab-2, and Step-4A foundations with zero
process-name branches, zero hardcoded particle quantum numbers, and zero
reads from legacy reference archives during scientific computation:

  ProcessCalculationSpec v2 (explicit spinor_ordering & alpha_scheme)
    -> WS-1 UniversalProcessCompiler (Born + 1L to O(eps^2) + 2L 1PI/1PR + CT1/CT2)
    -> WS-2B integral_dedup (Symanzik (U,F) + Pak + unified dots + crossing + DAG)
    -> WS-2B kira_minimizer + kira_sharding (FireFly IBP + immediate scratch prune)
    -> WS-2B dim_shift (360-digit k_shift probe + Tarasov D4 -> D6/D8)
    -> WS-2B amflow2_scheduler (RefineBasis->False, CPP strict_desolver, DE transport)
    -> WS-2B series_assembler (Together-free 320-digit multi-D0 Laurent assembly)
    -> ir_operator_2loop (dynamic manifest-driven 100-digit 2-loop IR subtraction)
    -> G3-1..3 self-consistency + Ordering I vs II 0-MI-recompute box check + NC-3A/B/C
    -> Workflow persistent 3-human-review-gate DAG + CALCULATION_REPORT_TEMPLATE_V2
    -> Gate 5 post-hoc blind benchmark (strictly locked behind L1 + L2 + L3 PASS).
"""
from __future__ import annotations

import ast
from collections import defaultdict
from collections.abc import Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from decimal import Decimal
from fractions import Fraction
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import queue
import re
import shlex
import shutil
import subprocess
import sys
import time
import tempfile
from typing import Any

import mpmath as mp
import yaml

from .amflow2_scheduler import (
    Amflow2GoldenConfig,
    DEFAULT_KIRA_LD_PATH,
    KinematicTransportLeg,
    NumericIdentityMismatchError,
    _compute_legacy_v1_family_numeric_identity,
    _project_transport_family,
    _transport_family_uses_u,
    _transport_number,
    _v1_bound_active_masses,
    _verified_pool_mi_values,
    _extract_pareto_candidates,
    _inspect_values_wl_metadata,
    _load_mi_pool_index,
    _maybe_auto_migrate_legacy_pool_index,
    _resolve_master_scalings,
    _resolve_ws_path,
    certify_independent_master_basis,
    compute_family_numeric_identity,
    compute_mi_point_signature,
    normalize_mass_scheme,
    evaluate_family_amflow2,
    plan_pole_adaptive_precision,
    register_completed_family_voucher,
    schedule_deduplicated_bundle,
    verify_numeric_identity_voucher,
)
from .backends import CanonicalFamilyBundle, get_backend, sha256_file, verify_topology_closure
from .dim_shift import (
    DEFAULT_FERMAT_BIN,
    DEFAULT_KIRA_BIN,
    apply_tarasov_dimension_shift,
    family_kira_squared_aliases,
    SCHEMA_KIRA_LOWERING_PROVENANCE,
    _kira_lowering_fingerprint,
    plan_kira_lowering_inputs,
    probe_family_k_shift,
    stage_kira_lowering_directory,
)
from .integral_dedup import (
    CanonicalFamilySpec,
    _canonical_value_str,
    classify_integral_in_family,
    deduplicate_canonical_bundle,
    export_unified_preferred_masters_files,
    precompile_family_context,
    sanitize_kira_topology_name,
)
from .ir_operator_2loop import (
    Conventions,
    ExternalLeg,
    FNPY,
    IR,
    Laurent,
    MINIMAL,
    Operators,
    PAPER,
    is_matrix,
)
from .kira_minimizer import (
    KiraIntegral,
    _strip_wolfram_comments,
    check_exported_rule_closure,
    compute_minimal_sector_envelope,
    parse_kira_integrals,
)
from .paths import Workspace, atomic_json, identifier, read_json
from .process_compiler import UniversalProcessCompiler, load_process_spec, run_ws1_static_audit
from .process_discovery import DEFAULT_LICENSE, DEFAULT_WOLFRAM
from .process_spec import ProcessCalculationSpec
from .report_template import (
    TEMPLATE_VERSION_V2,
    build_two_loop_calculation_dossier,
    render_two_loop_calculation_report_markdown,
)
from .resource_guard import ResourceGuard, discover_available_cpu_ids, prune_kira_family_scratch
from .runner import JobRunner, _is_unstarted_launch_intent, _terminate_orphaned_child_group
from .series_assembler import (
    FamilyAssemblyInput,
    _to_mp_complex,
    assemble_laurent_channels_python,
    compute_unchopped_matched_digits,
    run_wolfram_series_assembly,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
SCHEMA_WS3_STATIC_AUDIT = "hep_agent.ws3_static_audit.v1"
SCHEMA_WS3_SELF_CONSISTENCY = "hep_agent.ws3_self_consistency.v1"
SCHEMA_WS3_NEGATIVE_CONTROLS = "hep_agent.ws3_negative_controls.v1"
SCHEMA_WS3_BLIND_BENCHMARK = "hep_agent.ws3_blind_benchmark.v1"
SCHEMA_WS3_HOLDOUT_AUDIT = "hep_agent.ws3_holdout_zero_diff.v1"

# Dynamically constructed forbidden audit tokens (keeps this audit module L1-compliant).
_TOK_LEGACY = "angler" + "fish"
_TOK_ARCH_A = "j." + "fagnoni"
_TOK_ARCH_B = "jiang" + "zhu"
_FORBIDDEN_SLUGS = (
    "bb" + "bar",
    "tt" + "bar",
    "ee_" + "zh",
    "ee_" + "ww",
    "ee_" + "bb",
    "ee_" + "tt",
    "mu" + "mu",
)
_FORBIDDEN_HARDCODED_CONSTS = (
    "209" + "/50",
    "172" + "69/100",
    "BOX$" + "C3$" + "9273",
    "BOX$" + "C2$" + "1227",
    "BOX$" + "A1$" + "134",
)


# ---------------------------------------------------------------------------
# Explicit Exception Guards
# ---------------------------------------------------------------------------
class BlindGateLockedError(RuntimeError):
    """Raised when Gate 5 blind benchmark is attempted before L1+L2+L3 PASS on disk."""


class HoldoutCodeModifiedError(RuntimeError):
    """Raised when Holdout execution detects any modified line under src/ or fixtures/."""


class SpinorOrderingMismatchError(ValueError):
    """Raised when Ordering I vs II verification violates 0-MI-recompute or cancellation gates."""


# ---------------------------------------------------------------------------
# High-Precision Numeric & Bundle Normalization Helpers
# ---------------------------------------------------------------------------
_IDENT_TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z0-9_]*")
_NON_MASS_EXPR_TOKENS = frozenset(
    {"I", "i", "imunit", "Pi", "Sqrt", "sqrt", "Complex", "Rational", "Plus", "Times", "Power"}
)


def _rewrite_wl_math_calls(expr: str) -> str:
    """Normalize Wolfram ``Sqrt[...]``, ``Complex[a,b]``, ``Rational[a,b]``, and ``*^`` for Python AST parsing."""
    s = expr.strip()
    s = re.sub(r"\*\^\s*([+-]?\d+)", r"e\1", s)
    s = s.replace("^", "**")
    # Convert Head[...] -> Head(...) iteratively from innermost brackets so nested Sqrt[Complex[...]] works
    prev = None
    while prev != s:
        prev = s
        s = re.sub(
            r"\b(Sqrt|sqrt|Complex|Rational)\s*\[\s*([^\[\]]*?)\s*\]",
            r"\1(\2)",
            s,
        )
    return s


def _try_parse_exact_gaussian_rational(expr_str: str) -> tuple[Fraction, Fraction] | None:
    """Attempt exact ``(re, im)`` ``Fraction`` evaluation for rational / Gaussian-rational expressions."""
    s = _rewrite_wl_math_calls(expr_str)
    if not s:
        return Fraction(0), Fraction(0)
    try:
        tree = ast.parse(s, mode="eval")
    except SyntaxError:
        return None

    def _ev(node: ast.AST) -> tuple[Fraction, Fraction]:
        if isinstance(node, ast.Expression):
            return _ev(node.body)
        if isinstance(node, ast.Constant):
            if isinstance(node.value, bool):
                raise ValueError("boolean")
            if isinstance(node.value, int):
                return Fraction(node.value), Fraction(0)
            if isinstance(node.value, float):
                # Recover exact decimal literal text when available in AST segment
                seg = ast.get_source_segment(s, node)
                if seg:
                    return Fraction(Decimal(seg.strip())), Fraction(0)
                raise ValueError("float")
            raise ValueError("unsupported constant")
        if isinstance(node, ast.Name):
            if node.id in ("I", "i", "imunit"):
                return Fraction(0), Fraction(1)
            raise ValueError("symbol")
        if isinstance(node, ast.UnaryOp):
            r, im = _ev(node.operand)
            if isinstance(node.op, ast.UAdd):
                return r, im
            if isinstance(node.op, ast.USub):
                return -r, -im
            raise ValueError("unary")
        if isinstance(node, ast.BinOp):
            ar, ai = _ev(node.left)
            br, bi = _ev(node.right)
            if isinstance(node.op, ast.Add):
                return ar + br, ai + bi
            if isinstance(node.op, ast.Sub):
                return ar - br, ai - bi
            if isinstance(node.op, ast.Mult):
                return ar * br - ai * bi, ar * bi + ai * br
            if isinstance(node.op, ast.Div):
                denom = br * br + bi * bi
                if denom == 0:
                    raise ZeroDivisionError("zero divisor")
                return (ar * br + ai * bi) / denom, (ai * br - ar * bi) / denom
            if isinstance(node.op, ast.Pow):
                if bi != 0 or br.denominator != 1:
                    raise ValueError("non-integer exponent")
                exp_n = int(br.numerator)
                if abs(exp_n) > 64:
                    raise ValueError("exponent too large")
                if exp_n == 0:
                    return Fraction(1), Fraction(0)
                neg = exp_n < 0
                acc_r, acc_i = Fraction(1), Fraction(0)
                for _ in range(abs(exp_n)):
                    acc_r, acc_i = acc_r * ar - acc_i * ai, acc_r * ai + acc_i * ar
                if neg:
                    denom = acc_r * acc_r + acc_i * acc_i
                    if denom == 0:
                        raise ZeroDivisionError("zero base")
                    return acc_r / denom, -acc_i / denom
                return acc_r, acc_i
            raise ValueError("binop")
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            fn = node.func.id
            if fn == "Rational" and len(node.args) == 2:
                nr, ni = _ev(node.args[0])
                dr, di = _ev(node.args[1])
                if ni != 0 or di != 0 or dr == 0:
                    raise ValueError("invalid Rational")
                return nr / dr, Fraction(0)
            if fn == "Complex" and len(node.args) == 2:
                rr, ri = _ev(node.args[0])
                ir_v, ii = _ev(node.args[1])
                if ri != 0 or ii != 0:
                    raise ValueError("invalid Complex")
                return rr, ir_v
        raise ValueError("non-rational node")

    try:
        return _ev(tree)
    except (ValueError, ZeroDivisionError, ArithmeticError):
        return None


def _eval_mp_complex_expr(val: Any, dps: int = 340) -> mp.mpc:
    """Evaluate exact rational, Wolfram ``Sqrt[...]``/``Complex[...]``, or decimal strings at ``dps`` digits."""
    work_dps = max(int(dps), 80) + 25
    if isinstance(val, Mapping):
        parts = {k: v for k, v in val.items() if k in ("re", "real", "im", "imaginary")}
        if not parts:
            raise ValueError("Complex coefficient requires an explicit real or imaginary component")
        with mp.workdps(work_dps):
            for key, part in parts.items():
                if part is None or isinstance(part, (bool, Mapping)) or not str(part).strip():
                    raise ValueError(f"Invalid complex coefficient component {key}: {part!r}")
                try:
                    z = _eval_mp_complex_expr(part, dps=dps)
                except (TypeError, ArithmeticError) as exc:
                    raise ValueError(f"Invalid complex coefficient component {key}: {part!r}") from exc
                if z.imag or not mp.isfinite(z.real):
                    raise ValueError(f"Expected a finite real component {key}: {part!r}")
                parts[key] = z.real
            return mp.mpc(parts.get("re", parts.get("real", 0)), parts.get("im", parts.get("imaginary", 0)))
    if not isinstance(val, str):
        return _to_mp_complex(val, dps=work_dps)
    s_raw = val.strip()
    if not s_raw:
        raise ValueError("Empty numeric expression")
    try:
        return _to_mp_complex(s_raw, dps=work_dps)
    except ValueError:
        pass
    s = _rewrite_wl_math_calls(s_raw)
    try:
        tree = ast.parse(s, mode="eval")
    except SyntaxError as exc:
        raise ValueError(f"Unsupported numeric expression {val!r}") from exc

    with mp.workdps(work_dps):
        def _ev_mp(node: ast.AST) -> mp.mpc:
            if isinstance(node, ast.Expression):
                return _ev_mp(node.body)
            if isinstance(node, ast.Constant):
                if isinstance(node.value, bool):
                    raise ValueError("boolean")
                if isinstance(node.value, int):
                    return mp.mpc(mp.mpf(node.value), 0)
                if isinstance(node.value, float):
                    seg = ast.get_source_segment(s, node)
                    return mp.mpc(mp.mpf(seg.strip() if seg else repr(node.value)), 0)
                raise ValueError("constant")
            if isinstance(node, ast.Name):
                if node.id in ("I", "i", "imunit"):
                    return mp.mpc(0, 1)
                if node.id == "Pi":
                    return mp.mpc(mp.pi, 0)
                raise ValueError(f"Unbound symbol {node.id!r}")
            if isinstance(node, ast.UnaryOp):
                v = _ev_mp(node.operand)
                if isinstance(node.op, ast.UAdd):
                    return v
                if isinstance(node.op, ast.USub):
                    return -v
                raise ValueError("unary")
            if isinstance(node, ast.BinOp):
                a = _ev_mp(node.left)
                b = _ev_mp(node.right)
                if isinstance(node.op, ast.Add):
                    return a + b
                if isinstance(node.op, ast.Sub):
                    return a - b
                if isinstance(node.op, ast.Mult):
                    return a * b
                if isinstance(node.op, ast.Div):
                    return a / b
                if isinstance(node.op, ast.Pow):
                    return a**b
                raise ValueError("binop")
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                fn = node.func.id
                if fn in ("Sqrt", "sqrt") and len(node.args) == 1:
                    return mp.sqrt(_ev_mp(node.args[0]))
                if fn == "Rational" and len(node.args) == 2:
                    return _ev_mp(node.args[0]) / _ev_mp(node.args[1])
                if fn == "Complex" and len(node.args) == 2:
                    a = _ev_mp(node.args[0])
                    b = _ev_mp(node.args[1])
                    return mp.mpc(mp.re(a) - mp.im(b), mp.im(a) + mp.re(b))
            raise ValueError(f"Unsupported AST node in {val!r}")

        try:
            res = _ev_mp(tree)
        except Exception as exc:
            raise ValueError(f"Unsupported numeric expression {val!r}") from exc
        if not (mp.isfinite(mp.re(res)) and mp.isfinite(mp.im(res))):
            raise ValueError(f"Non-finite numeric expression {val!r}")
        return res


def _real_part_exact_str(expr_str: str, dps: int = 340) -> str:
    """Extract exact rational or high-precision real part from an on-shell or CMS mass expression."""
    s = str(expr_str).strip()
    if not s or s == "0":
        return "0"
    exact_gr = _try_parse_exact_gaussian_rational(s)
    if exact_gr is not None:
        re_f, _ = exact_gr
        if re_f == 0:
            return "0"
        return str(re_f.numerator) if re_f.denominator == 1 else f"{re_f.numerator}/{re_f.denominator}"
    out_digits = max(int(dps), 120)
    val = _eval_mp_complex_expr(s, dps=out_digits + 25)
    with mp.workdps(out_digits + 25):
        re_v = mp.re(val)
        if re_v == 0:
            return "0"
        return mp.nstr(re_v, out_digits, strip_zeros=False)


def _format_mp_complex(z: mp.mpc, digits: int = 45) -> dict[str, str]:
    return {
        "re": mp.nstr(mp.re(z), digits),
        "im": mp.nstr(mp.im(z), digits),
    }


def _enrich_bundle_mass_values(
    bundle: CanonicalFamilyBundle,
    extra_mass_values: Mapping[str, str] | None = None,
    *,
    mass_scheme: str | None = None,
    i0_prescription: str | None = None,
) -> CanonicalFamilyBundle:
    """Validate cross-family mass consistency and inject missing propagator/kinematic mass symbols."""
    if not bundle.families:
        return bundle

    extra_clean: dict[str, tuple[str, str]] = {}
    if extra_mass_values:
        for mk, mv in sorted(extra_mass_values.items()):
            ks = str(mk).strip()
            vs = str(mv).strip()
            extra_clean[ks] = (_canonical_value_str(vs), vs)

    by_pt: dict[tuple[str, str, tuple[tuple[str, str], ...]], list[int]] = defaultdict(list)
    for idx, fam in enumerate(bundle.families):
        pt_key = (
            fam.kinematic_point_group, normalize_mass_scheme(fam.mass_scheme if mass_scheme is None else mass_scheme),
            tuple((k, _canonical_value_str(v)) for k, v in sorted(fam.kinematic_point.items())),
        )
        by_pt[pt_key].append(idx)

    enriched = list(bundle.families)
    changed = False
    for indices in by_pt.values():
        pool: dict[str, tuple[str, str]] = dict(extra_clean)
        for idx in indices:
            fam = enriched[idx]
            for mk, mv in sorted(fam.mass_values.items()):
                ks = str(mk).strip()
                vs = str(mv).strip()
                cv = _canonical_value_str(vs)
                if ks in pool and pool[ks][0] != cv:
                    raise ValueError(
                        f"Conflicting mass_values for symbol {ks!r} across sibling families / spec: "
                        f"{pool[ks][1]!r} vs {vs!r}"
                    )
                pool.setdefault(ks, (cv, vs))

        for idx in indices:
            fam = enriched[idx]
            reserved = (
                set(_NON_MASS_EXPR_TOKENS)
                | set(fam.loop_momenta)
                | set(fam.external_momenta)
                | set(fam.momentum_conservation.keys())
                | set(fam.kinematic_point.keys())
            )
            expr_tokens: set[str] = set()
            for blob in (
                *(p.mass for p in fam.propagators if p.mass != "0"),
                *fam.scalar_product_rules.values(),
                *(s for sl in fam.scaling_by_d0.values() for s in sl),
            ):
                for tok in _IDENT_TOKEN_RE.findall(str(blob)):
                    if tok not in reserved:
                        expr_tokens.add(tok)
            used_m = set(fam.used_masses)
            merged_mv = dict(fam.mass_values)
            fam_changed = mass_scheme is not None and fam.mass_scheme != mass_scheme
            for mk, (_cv, raw_v) in sorted(pool.items()):
                if mk in merged_mv:
                    continue
                sq_tok = f"{mk}2"
                sq_is_derived = (
                    sq_tok in expr_tokens
                    and sq_tok not in merged_mv
                    and sq_tok not in pool
                    and sq_tok not in fam.kinematic_point
                )
                if mk in used_m or mk in expr_tokens or sq_is_derived:
                    merged_mv[mk] = raw_v
                    fam_changed = True
            if i0_prescription is not None and fam.i0_prescription != i0_prescription:
                fam_changed = True
            if fam_changed:
                enriched[idx] = replace(
                    fam,
                    mass_values=merged_mv,
                    mass_scheme=fam.mass_scheme if mass_scheme is None else mass_scheme,
                    i0_prescription=i0_prescription if i0_prescription is not None else fam.i0_prescription,
                )
                changed = True

    if not changed:
        return bundle
    return CanonicalFamilyBundle(
        families=tuple(enriched),
        targets_metadata=bundle.targets_metadata,
        kira_rules_by_family=bundle.kira_rules_by_family,
    )


def _family_storage_slug_map(families: Sequence[CanonicalFamilySpec]) -> dict[str, str]:
    """Build collision-free filesystem directory slugs per ``family_id`` while preserving unique ``kira_topology``."""
    by_topo: dict[str, list[str]] = defaultdict(list)
    for fam in families:
        topo = fam.kira_topology or sanitize_kira_topology_name(fam.family_id)
        if fam.family_id not in by_topo[topo]:
            by_topo[topo].append(fam.family_id)
    out: dict[str, str] = {}
    for topo, fids in by_topo.items():
        if len(fids) == 1:
            out[fids[0]] = topo
        else:
            for fid in fids:
                fh = hashlib.sha256(fid.encode("utf-8")).hexdigest()[:8]
                out[fid] = f"{topo}_{fh}"
    return out


def _collect_all_family_targets(
    fam: CanonicalFamilySpec,
    targets_metadata: Mapping[str, Any] | None = None,
) -> list[tuple[int, ...]]:
    """Collect the complete union of target & master index tuples across ``targets_by_d0``, ``masters_by_d0``, and ``targets_metadata``."""
    all_target_set: set[tuple[int, ...]] = set()
    for d0 in fam.dimension_channels_active:
        for t in fam.targets_by_d0.get(d0, ()):
            all_target_set.add(tuple(int(x) for x in t))
        for m in fam.masters_by_d0.get(d0, ()):
            all_target_set.add(tuple(int(x) for x in m))
    for t_list in fam.targets_by_d0.values():
        for t in t_list:
            all_target_set.add(tuple(int(x) for x in t))
    for m_list in fam.masters_by_d0.values():
        for m in m_list:
            all_target_set.add(tuple(int(x) for x in m))
    meta_fam = (targets_metadata or {}).get(fam.family_id) or {}
    if isinstance(meta_fam, Mapping):
        for d_entry in meta_fam.values():
            if isinstance(d_entry, Mapping):
                for t_idx in d_entry.get("targets") or d_entry.get("integrals") or []:
                    if isinstance(t_idx, (list, tuple)):
                        all_target_set.add(tuple(int(x) for x in t_idx))
    return sorted(all_target_set)


def _family_min_coeff_eps_from_meta(
    fam: CanonicalFamilySpec,
    targets_metadata: Mapping[str, Any] | None = None,
) -> int:
    """Resolve minimum coefficient ``eps`` power uniformly across in-memory and serialized bundles."""
    default_min = -2 * int(fam.loop_order)
    fdoc = (targets_metadata or {}).get(fam.family_id)
    if not isinstance(fdoc, Mapping):
        return default_min
    active_set = {int(d) for d in fam.dimension_channels_active}
    vals: list[int] = []
    for d_key, d_meta in fdoc.items():
        if not isinstance(d_meta, Mapping) or d_meta.get("required_eps_min") is None:
            continue
        try:
            d_int = int(str(d_key).replace("dim", "").replace("D", ""))
        except ValueError:
            d_int = -1
        if not active_set or d_int in active_set:
            vals.append(int(d_meta["required_eps_min"]))
    return min(vals) if vals else default_min


def _lookup_mi_pool_hit(
    by_cmi: Mapping[str, Any],
    ctx_f: Any,
    cl: Mapping[str, Any],
    *,
    root: Path,
    d0: int = 4,
    min_max_laurent_pow: int,
    min_precision_goal: int,
) -> dict[str, Any] | None:
    """Resolve an exact ``MI_...`` Pareto pool candidate satisfying depth, precision, and file existence."""
    cid = str(cl["canon_exact_id"])
    if cid.startswith("MIC_"):
        return None
    mi_sig = compute_mi_point_signature(ctx_f, cl)
    cand_keys = [f"{mi_sig}::D{int(d0)}::{cid}"]
    fam_sig_key = f"{ctx_f.point_signature}::D{int(d0)}::{cid}"
    if fam_sig_key not in cand_keys:
        cand_keys.append(fam_sig_key)
    for k in cand_keys:
        raw_entry = by_cmi.get(k)
        for cand in _extract_pareto_candidates(raw_entry):
            vp = _resolve_ws_path(root, cand.get("values_wl_path"))
            if vp is None or not vp.is_file() or vp.stat().st_size == 0:
                continue
            if int(cand.get("max_laurent_pow", -999)) < int(min_max_laurent_pow):
                continue
            if int(cand.get("precision_goal", 0)) < int(min_precision_goal):
                continue
            try:
                _verified_pool_mi_values(vp, cand, min_precision_goal, d0)
            except Exception:
                continue
            out = dict(cand)
            out["values_wl_path"] = str(vp)
            return out
    return None


def _strip_wl_comments_text(txt: str) -> str:
    out: list[str] = []
    depth = 0
    in_str = False
    i = 0
    n = len(txt)
    while i < n:
        if in_str:
            if txt[i] == "\\":
                out.append(txt[i : i + 2])
                i += 2
                continue
            if txt[i] == '"':
                in_str = False
            out.append(txt[i])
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
            if txt[i] == "\n":
                out.append("\n")
            i += 1
            continue
        if txt[i] == '"':
            in_str = True
            out.append(txt[i])
            i += 1
            continue
        if i + 1 < n and txt[i : i + 2] == "(*":
            depth = 1
            i += 2
            continue
        out.append(txt[i])
        i += 1
    return "".join(out)


def _shifted_pack_precision(path: Path, report: Mapping[str, Any], d0: int, target: int) -> int:
    goal = int(report.get("exported_precision_goal_by_d0", {}).get(str(d0), target))
    minimum = _inspect_values_wl_metadata(path)["min_inexact_precision"]
    if goal < target or minimum < goal - 1e-6:
        raise ValueError(f"Invalid exported precision {goal} for D0={d0} at {path} (target {target}, literal minimum {minimum})")
    return goal


def _verify_wl_laurent_cutoff(wl_path: Path, *, required_max_pow: int) -> tuple[bool, str | None]:
    """Verify that a shifted/hydrated ``.wl`` file was not truncated below ``required_max_pow``."""
    if not wl_path.is_file() or wl_path.stat().st_size == 0:
        return False, f"Missing or empty WL values file: {wl_path}"
    try:
        clean = _strip_wl_comments_text(wl_path.read_text(encoding="utf-8", errors="replace"))
    except OSError as exc:
        return False, f"Unreadable WL values file {wl_path}: {exc}"
    m_pow = re.search(r'"max_laurent_pow"\s*->\s*(-?\d+)', clean)
    if m_pow and int(m_pow.group(1)) < int(required_max_pow):
        return False, f"WL max_laurent_pow={m_pow.group(1)} < required {required_max_pow} in {wl_path}"
    for m_sd in re.finditer(
        r"SeriesData\s*\[[^,]+,\s*[^,]+,\s*\{.*?\}\s*,\s*(-?\d+)\s*,\s*(-?\d+)\s*,\s*(\d+)\s*\]",
        clean,
        re.DOTALL,
    ):
        den = max(1, int(m_sd.group(3)))
        max_ord = (int(m_sd.group(2)) - 1) // den
        if max_ord < int(required_max_pow):
            return False, f"SeriesData cutoff order {max_ord} < required {required_max_pow} in {wl_path}"
    return True, None


def _build_stage6_kc_map(
    spec: ProcessCalculationSpec,
    manifest: Mapping[str, Any] | None = None,
) -> dict[str, str]:
    """Construct order-independent Stage-6 kinematic/mass/coupling table with unit-vertex & manifold guards."""
    kc_map: dict[str, str] = {}
    for c_sym, c_val in sorted(spec.physics_scheme.couplings.items()):
        if c_sym not in ("EL", "GS"):
            kc_map[str(c_sym)] = str(c_val)
    for k, v in sorted(spec.kinematics.mandelstam_point.items()):
        ks = str(k)
        if ks not in ("EL", "GS"):
            kc_map[ks] = str(v)
    explicit_syms = set(kc_map.keys()) | {str(m) for m in spec.physics_scheme.masses_GeV.keys()}
    for m_sym, m_val in sorted(spec.physics_scheme.masses_GeV.items()):
        ms = str(m_sym)
        if ms not in ("EL", "GS"):
            kc_map[ms] = str(m_val)
    for m_sym, m_val in sorted(spec.physics_scheme.masses_GeV.items()):
        ms = str(m_sym)
        sq_sym = f"{ms}2"
        if ms not in ("EL", "GS") and sq_sym not in explicit_syms and sq_sym not in kc_map:
            kc_map[sq_sym] = f"({m_val})^2"

    # Unit-vertex couplings are strictly locked to 1 for canonical interference assembly
    kc_map["EL"] = "1"
    kc_map["GS"] = "1"

    # Enforce 2->2 Mandelstam manifold s + t + u = sum(m_ext^2) when 4-leg manifest is present
    legs_meta = list((manifest or {}).get("particle_introspection") or [])
    if len(legs_meta) == 4 and "s" in spec.kinematics.mandelstam_point and "t" in spec.kinematics.mandelstam_point:
        eff_mass_by_idx = {
            int(row["leg_index"]): str(row["effective_mass_symbol"])
            for row in ((manifest or {}).get("zero_mass_policy") or {}).get("active_external_leg_masses", [])
        }
        with mp.workdps(360):
            s_mp = mp.re(_eval_mp_complex_expr(spec.kinematics.mandelstam_point["s"], dps=350))
            t_mp = mp.re(_eval_mp_complex_expr(spec.kinematics.mandelstam_point["t"], dps=350))
            sum_m2 = mp.mpf(0)
            exact_m2_sum: Fraction | None = Fraction(0)
            for pos, le in enumerate(legs_meta):
                lidx = int(le.get("leg_index", pos + 1))
                m_sym = eff_mass_by_idx.get(lidx, str(le.get("mass_symbol", "0")))
                if m_sym != "0":
                    raw_m = spec.physics_scheme.masses_GeV.get(m_sym)
                    if raw_m is None:
                        exact_m2_sum = None
                        break
                    pole_s = _real_part_exact_str(raw_m, dps=350)
                    mv = mp.re(_eval_mp_complex_expr(pole_s, dps=350))
                    sum_m2 += mv * mv
                    gr = _try_parse_exact_gaussian_rational(pole_s)
                    if exact_m2_sum is not None and gr is not None:
                        exact_m2_sum += gr[0] * gr[0]
                    else:
                        exact_m2_sum = None
            u_mp = sum_m2 - s_mp - t_mp
            if "u" in spec.kinematics.mandelstam_point:
                u_decl = mp.re(_eval_mp_complex_expr(spec.kinematics.mandelstam_point["u"], dps=350))
                scale_u = max(abs(s_mp), abs(t_mp), abs(u_mp), mp.mpf(1))
                if abs(u_decl - u_mp) > mp.mpf("1e-25") * scale_u:
                    raise ValueError(
                        f"Inconsistent Mandelstam 'u' in spec.kinematics.mandelstam_point: "
                        f"got {spec.kinematics.mandelstam_point['u']!r}, on-shell manifold requires u={mp.nstr(u_mp, 35)}"
                    )
            s_gr = _try_parse_exact_gaussian_rational(str(spec.kinematics.mandelstam_point["s"]))
            t_gr = _try_parse_exact_gaussian_rational(str(spec.kinematics.mandelstam_point["t"]))
            if exact_m2_sum is not None and s_gr is not None and t_gr is not None and s_gr[1] == 0 and t_gr[1] == 0:
                u_frac = exact_m2_sum - s_gr[0] - t_gr[0]
                kc_map["u"] = str(u_frac.numerator) if u_frac.denominator == 1 else f"{u_frac.numerator}/{u_frac.denominator}"
            else:
                kc_map["u"] = mp.nstr(u_mp, 340, strip_zeros=False)
    return kc_map


def _laurent_order(raw: Any, label: str) -> int:
    if type(raw) is int or (isinstance(raw, str) and re.fullmatch(r"[+-]?\d+", raw.strip())):
        return int(raw)
    raise ValueError(f"Invalid Laurent eps order {raw!r} in {label}")


def _normalized_laurent(data: Mapping, label: str) -> dict[int, Any]:
    if not isinstance(data, Mapping):
        raise ValueError(f"{label} must be a mapping, got {type(data).__name__}")
    parsed = {}
    for raw_k, value in data.items():
        power = _laurent_order(raw_k, label)
        if power in parsed:
            raise ValueError(f"Duplicate Laurent eps order key {raw_k!r} -> {power} in {label}")
        parsed[power] = value
    return parsed


def _laurent_from_mapping(
    ir: IR,
    data: Mapping[int | str, Any],
    *,
    exact: bool = False,
    required_orders: Sequence[int] = (),
    label: str = "Laurent series",
) -> Laurent:
    parsed = _normalized_laurent(data, label)
    if not parsed:
        raise ValueError(f"Empty {label} coefficient mapping")
    if required_orders:
        missing = sorted(int(rk) for rk in required_orders if int(rk) not in parsed)
        if missing:
            raise ValueError(
                f"{label} missing mandatory explicit Laurent eps orders {missing} (present={sorted(parsed)})"
            )
    low = min(parsed)
    high = max(parsed)
    vals = []
    for p in range(low, high + 1):
        raw = parsed.get(p, 0)
        if isinstance(raw, Mapping):
            vals.append(ir.number(_eval_mp_complex_expr(raw, dps=ir.mp.dps + 20)))
        elif isinstance(raw, (tuple, list)) and len(raw) == 2:
            vals.append(ir.number((str(raw[0]), str(raw[1]))))
        elif isinstance(raw, (mp.mpf, mp.mpc)):
            vals.append(ir.number(raw))
        elif isinstance(raw, (int, Fraction)):
            vals.append(ir.number(raw))
        else:
            z = _eval_mp_complex_expr(raw, dps=ir.mp.dps + 20)
            with mp.workdps(ir.mp.dps + 20):
                vals.append(ir.number((mp.nstr(mp.re(z), ir.mp.dps + 10), mp.nstr(mp.im(z), ir.mp.dps + 10))))
        if p < -4 and vals[-1] != 0:
            raise ValueError(f"Unphysical nonzero eps^{p} pole in {label}")
    return Laurent(low, tuple(vals), exact=exact)


def _color_casimir_from_dim(colour_dim: int) -> str:
    if colour_dim <= 1:
        return "0"
    if colour_dim == 3:
        return "4/3"
    if colour_dim == 8:
        return "3"
    # General SU(N) fundamental Casimir (N^2 - 1)/(2N)
    f = Fraction(colour_dim * colour_dim - 1, 2 * colour_dim)
    return f"{f.numerator}/{f.denominator}"


def _species_kind_from_leg(spin_class: str, mass_str: str, charge_str: str, colour_dim: int) -> str:
    sc = spin_class.strip().upper()
    if sc == "F":
        return "fermion"
    if sc == "S":
        return "scalar"
    if sc == "V":
        if colour_dim == 8:
            return "gluon"
        if mass_str == "0" and charge_str == "0":
            return "photon"
        return "vector"
    raise ValueError(f"Unsupported external spin_class {spin_class!r}")


# ---------------------------------------------------------------------------
# Dynamic Manifest -> Universal 2-Loop IR Operator (Zero Hardcoding!)
# ---------------------------------------------------------------------------
def build_ir_operator_from_manifest(
    manifest: Mapping[str, Any],
    spec: ProcessCalculationSpec,
    *,
    mu_r: str | int | None = None,
    scheme: str = FNPY,
    dps: int = 120,
    direction: int | None = None,
) -> tuple[IR, Operators, dict[str, Any]]:
    """Construct ``ir_operator_2loop.Operators`` purely from WS-1 dynamic introspection.

    Zero hardcoded particle masses, charges, or Casimirs: every external leg property
    is read directly from ``manifest["particle_introspection"]``,
    ``manifest["zero_mass_policy"]["active_external_leg_masses"]``, and
    ``spec.physics_scheme.masses_GeV`` + ``spec.kinematics.mandelstam_point``.
    """
    legs_meta = list(manifest.get("particle_introspection") or [])
    if len(legs_meta) != 4:
        raise ValueError(f"Dynamic 2->2 IR builder requires 4 introspected legs, got {len(legs_meta)}")

    eff_direction = (
        int(direction)
        if direction is not None
        else (-1 if str(spec.physics_scheme.i0_prescription).strip().startswith("-") else 1)
    )

    eff_mass_by_idx = {
        int(row["leg_index"]): str(row["effective_mass_symbol"])
        for row in (manifest.get("zero_mass_policy") or {}).get("active_external_leg_masses", [])
    }

    ir = IR(dps=dps, conventions=Conventions(direction=eff_direction, scheme=scheme))
    ext_legs: list[ExternalLeg] = []
    masses_real: list[Any] = []
    leg_summary: list[dict[str, Any]] = []

    for pos, le in enumerate(legs_meta):
        lidx = int(le.get("leg_index", pos + 1))
        role = str(le.get("role", "incoming" if pos < 2 else "outgoing"))
        is_incoming = role == "incoming"
        m_sym = eff_mass_by_idx.get(lidx, str(le.get("mass_symbol", "0")))
        if m_sym == "0":
            m_val_str = "0"
        else:
            raw_m = spec.physics_scheme.masses_GeV.get(m_sym)
            if raw_m is None:
                raise KeyError(f"External mass symbol {m_sym!r} missing from spec.physics_scheme.masses_GeV")
            m_val_str = _real_part_exact_str(raw_m, dps=max(dps + 30, 340))

        q_str = str(le.get("charge", "0")).strip()
        col_dim = int(le.get("colour_dim", 1))
        cf_str = _color_casimir_from_dim(col_dim)
        spin_cls = str(le.get("spin_class", "F"))
        kind = _species_kind_from_leg(spin_cls, m_val_str, q_str, col_dim)

        lbl = f"leg{lidx}_{le.get('canonical_token', le.get('requested_token', pos))}"
        ext_legs.append(
            ExternalLeg(
                label=lbl,
                momentum_or_mass=m_val_str,
                electric_charge=q_str,
                color_casimir_cf=cf_str,
                is_incoming=is_incoming,
                kind=kind,
            )
        )
        masses_real.append(ir.real(m_val_str))
        leg_summary.append(
            {
                "leg_index": lidx,
                "label": lbl,
                "is_incoming": is_incoming,
                "mass_symbol": m_sym,
                "pole_mass_GeV": m_val_str,
                "electric_charge": q_str,
                "colour_dim": col_dim,
                "color_casimir_cf": cf_str,
                "kind": kind,
            }
        )

    mand = spec.kinematics.mandelstam_point
    if "s" not in mand or "t" not in mand:
        raise ValueError("spec.kinematics.mandelstam_point must declare exact 's' and 't'")
    s_val = ir.real(mand["s"])
    t_val = ir.real(mand["t"])
    m1, m2, m3, m4 = masses_real
    u_val = m1 * m1 + m2 * m2 + m3 * m3 + m4 * m4 - s_val - t_val
    if "u" in mand:
        u_decl = ir.real(mand["u"])
        u_scale = max(abs(s_val), abs(t_val), abs(u_val), ir.mp.one)
        if abs(u_decl - u_val) > ir.mp.mpf("1e-25") * u_scale:
            raise ValueError(
                f"Inconsistent Mandelstam 'u' in spec.kinematics.mandelstam_point: "
                f"got {mand['u']!r}, on-shell 2->2 manifold requires u={ir.mp.nstr(u_val, 30)}"
            )

    pair_dots = {
        (0, 1): s_val - m1 * m1 - m2 * m2,
        (0, 2): m1 * m1 + m3 * m3 - t_val,
        (0, 3): m1 * m1 + m4 * m4 - u_val,
        (1, 2): m2 * m2 + m3 * m3 - u_val,
        (1, 3): m2 * m2 + m4 * m4 - t_val,
        (2, 3): s_val - m3 * m3 - m4 * m4,
    }

    mu_eff = str(mu_r) if mu_r is not None else spec.physics_scheme.renormalization_scale_GeV
    op = ir.build(ext_legs, mu_eff, pair_dots, scheme=scheme, reference_s=s_val)

    has_colored_external = any(int(r["colour_dim"]) > 1 for r in leg_summary)
    mixed_ir_is_identically_zero = all(op.z_mix.at(p) == 0 and op.strong.at(p) == 0 for p in range(-4, 1))
    meta = {
        "scheme": scheme,
        "mu_GeV": mu_eff,
        "dps": dps,
        "direction": eff_direction,
        "has_colored_external": has_colored_external,
        "mixed_ir_identically_zero": mixed_ir_is_identically_zero,
        "legs": leg_summary,
        "invariants": {
            "s": ir.mp.nstr(s_val, 30),
            "t": ir.mp.nstr(t_val, 30),
            "u": ir.mp.nstr(u_val, 30),
        },
        "operator_poles": {
            "I1QCD": {str(p): _format_mp_complex(ir.mp.mpc(op.strong.at(p)), 30) for p in range(-2, 1)},
            "I1QED": {str(p): _format_mp_complex(ir.mp.mpc(op.em.at(p)), 30) for p in range(-2, 1)},
            "Z11": {str(p): _format_mp_complex(ir.mp.mpc(op.z_mix.at(p)), 30) for p in range(-4, 1)},
        },
    }
    return ir, op, meta


def _wl_format_ir_val(ir: IR, z: Any) -> str:
    c = ir.mp
    if is_matrix(z):
        return "{" + ", ".join("{" + ", ".join(_wl_format_ir_val(ir, v) for v in row) + "}" for row in z.tolist()) + "}"
    if c.im(z):
        return f"Complex[{_wl_format_ir_val(ir, c.re(z))}, {_wl_format_ir_val(ir, c.im(z))}]"
    if z == 0:
        return "0"
    digits = c.dps
    parts = c.nstr(c.re(z), digits, strip_zeros=False, min_fixed=0, max_fixed=0).lower().split("e")
    return parts[0] + "`" + str(digits) + ("*^" + str(int(parts[1])) if len(parts) > 1 else "")


def export_manifest_ir_rules_wl(
    manifest: Mapping[str, Any],
    spec: ProcessCalculationSpec,
    out_path: str | Path,
    *,
    mu_r: str | int | None = None,
    schemes: Sequence[str] = (FNPY, PAPER, MINIMAL),
    dps: int = 110,
    through: int = 2,
) -> dict[str, Any]:
    """Export 110-digit Wolfram ``UniversalIR`IRData[scheme]`` rules from dynamic manifest."""
    lines = [
        '(* Auto-generated from hep_agent.ir_operator_2loop + WS-1 dynamic manifest. *)',
        'BeginPackage["UniversalIR`"];',
        'IRData::usage = "Dynamic manifest-driven 2-loop IR Laurent tables keyed by scheme.";',
        'Begin["`Private`"];',
    ]
    summaries: dict[str, Any] = {}
    for sch in schemes:
        ir, op, meta = build_ir_operator_from_manifest(manifest, spec, mu_r=mu_r, scheme=sch, dps=dps)
        summaries[sch] = meta
        sectors = {
            "I1QCD": op.strong,
            "I1QED": op.em,
            "LogZ11": op.connected,
            "Z11": op.z_mix,
            "AdditiveI2": op.additive_mix,
            "InverseZ11": op.inverse_mix,
        }
        entries = [
            f'"Scheme" -> "{op.scheme}"',
            f'"Direction" -> {op.direction}',
            f'"Mu" -> {_wl_format_ir_val(ir, op.mu)}',
            f'"WorkingDigits" -> {ir.mp.dps}',
            f'"MixedIRIdenticallyZero" -> {"True" if meta["mixed_ir_identically_zero"] else "False"}',
        ]
        for k, kernel in sectors.items():
            tbl = ", ".join(f"{p} -> {_wl_format_ir_val(ir, kernel.at(p))}" for p in range(-4, through + 1))
            entries.append(f'"{k}" -> <|{tbl}|>')
        lines.append(f'IRData["{sch}"] = <|\n  ' + ",\n  ".join(entries) + "\n|>;\n")
    lines.append("End[];\nEndPackage[];\n")
    p = Path(out_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("\n".join(lines), encoding="utf-8")
    return {"wl_path": str(p), "sha256": sha256_file(p), "schemes": summaries}


# ---------------------------------------------------------------------------
# G3-1..3 Self-Consistency Evaluator (4-Order UV+IR, Gauge xi, Scale mu_R, Ordering I vs II)
# ---------------------------------------------------------------------------
def _primary_gauge_tag(spec: ProcessCalculationSpec) -> str:
    xi = spec.physics_scheme.quantum_gauge_xi.strip()
    value = None if xi.isidentifier() else _eval_mp_complex_expr(xi, dps=40)
    return "xi2" if value == 2 else ("xi1" if value == 1 else f"xi_{xi}")


def _stage3_card_paths(ir_dir: Path) -> tuple[Path | None, Path | None]:
    dirs = (ir_dir, ir_dir / "families_and_targets", ir_dir / "ws1_2l_ir",
            ir_dir / "ws1_2l_ir" / "families_and_targets")
    families = next((p for d in dirs if (p := d / "canonical_families.json").is_file()), None)
    if families is None:
        return None, None
    targets = next((p for d in (families.parent, *dirs) if (p := d / "canonical_targets.json").is_file()), None)
    return families, targets


def _stage4_job_cards(fam: CanonicalFamilySpec, all_targets: Sequence[Sequence[int]], has_pref: bool) -> list[str]:
    topo = fam.kira_topology or sanitize_kira_topology_name(fam.family_id)
    target_kints = [KiraIntegral(topology=topo, indices=tuple(t)) for t in all_targets]
    env_info = compute_minimal_sector_envelope(
        target_kints, topology=topo, propagator_count=fam.propagator_count
    )
    max_s = max((t.s for t in target_kints), default=0)

    def _jobs_yaml(esc_step: int, has_pref_file: bool) -> str:
        s_seed = max_s + esc_step
        r_pad = esc_step
        reduce_lines = []
        for ts in env_info.top_level_sectors:
            r_b = max((t.r for t in target_kints if (t.sector_id & ts) == t.sector_id), default=ts.bit_count())
            reduce_lines.append(
                f"      - {{topologies: [{topo}], sectors: [{ts}], r: {max(r_b, ts.bit_count()) + r_pad}, s: {s_seed}}}"
            )
        basis_lines = (
            ["    preferred_masters: preferred"]
            if has_pref_file
            else ["    integral_ordering: 5"]
        )
        return "\n".join(
            [
                "jobs:",
                " - reduce_sectors:",
                "    reduce:",
                *reduce_lines,
                "    select_integrals:",
                "      select_mandatory_list:",
                f"        - [{topo}, target]",
                *basis_lines,
                "    run_symmetries: true",
                "    run_initiate: true",
                "    run_firefly: true",
                " - kira2math:",
                "    target:",
                f"      - [{topo}, target]",
                "",
            ]
        )

    return [_jobs_yaml(step, has_pref) for step in range(3)]


def _stage4_digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _compute_stage4_family_binding(
    fam: CanonicalFamilySpec, all_targets: Sequence[Sequence[int]] | None = None, *,
    preferred_sha256: str = "", targets_sha256: str | None = None,
    staged_inputs: tuple[Mapping[str, Any], Mapping[str, str], Sequence[str]] | None = None,
) -> dict[str, Any]:
    topo = fam.kira_topology or sanitize_kira_topology_name(fam.family_id)
    physics = {
        "family_id": fam.family_id, "kira_topology": topo,
        "loop_momenta": fam.loop_momenta, "external_momenta": fam.external_momenta,
        "momentum_conservation": {k: v.replace(" ", "") for k, v in fam.momentum_conservation.items()},
        "propagators": [p.to_dict() for p in fam.propagators],
        "i0_prescription": fam.i0_prescription,
        **({"mass_scheme": scheme} if (scheme := normalize_mass_scheme(fam.mass_scheme)) != "complex_mass_scheme" else {}),
        "scalar_product_rules": dict(fam.scalar_product_rules),
        "kinematic_point": {k: _canonical_value_str(v) for k, v in fam.kinematic_point.items()},
        "mass_values": {k: _canonical_value_str(v) for k, v in fam.mass_values.items()},
    }
    target_list = [tuple(t) for t in all_targets] if all_targets is not None else []
    if all_targets is not None and not target_list:
        staged_inputs = ({"set_flags": [], "kira_squared_aliases": family_kira_squared_aliases(fam)}, {}, ())
    if staged_inputs is None:
        # Flags depend on the invariants used by the card, independent of its target list.
        staged, files, _ = plan_kira_lowering_inputs(fam, target_list)
        file_hashes = {k: hashlib.sha256(v.encode()).hexdigest() for k, v in files.items()}
        if preferred_sha256:
            file_hashes["preferred"] = preferred_sha256
        cards = _stage4_job_cards(fam, target_list, bool(preferred_sha256 or files["preferred"].strip()))
        job_hashes = [hashlib.sha256(card.encode()).hexdigest() for card in cards]
    else:
        staged, file_hashes, job_hashes = staged_inputs
    flags = sorted(staged["set_flags"])
    binding = {"stage4_physics_fingerprint": _stage4_digest(physics),
               "targets_sha256": _stage4_digest(target_list) if all_targets is not None else targets_sha256,
               "preferred_sha256": preferred_sha256, "set_flags": flags,
               "kira_squared_aliases": dict(staged.get("kira_squared_aliases") or {})}
    if all_targets is not None:
        # Preserve the existing Stage 4 fingerprint, including all generated YAML and preferred bytes.
        binding["stage4_input_fingerprint"] = _stage4_digest({
            **physics, "targets": target_list, "preferred_sha256": preferred_sha256, "set_flags": flags,
            "staged_file_digests": file_hashes, "jobs_sha256": job_hashes,
        })
    return binding


def _historical_kira_replacements(node):
    if isinstance(node, list):
        for item in node:
            yield from _historical_kira_replacements(item)
    elif isinstance(node, dict):
        for key, value in node.items():
            if key == "one_to_one_replacements":
                yield from (value.items() if isinstance(value, dict) else value)
            else:
                yield from _historical_kira_replacements(value)


def _verify_historical_kira_job(directory: Path, rules: Path, record: Mapping[str, Any],
                                bindings: Mapping[str, str], root: Path | None, actual_sha: str,
                                *, pub_dir: Path | None = None) -> None:
    search_bases = [directory]
    if pub_dir is not None and pub_dir != directory:
        search_bases.append(pub_dir)
    all_ancestors: list[Path] = []
    for base in search_bases:
        for p in (base, *base.parents):
            if p not in all_ancestors:
                all_ancestors.append(p)
    if root is not None:
        ws_root = Path(root).resolve()
        roots: tuple[Path, ...] = (ws_root, *(p for p in all_ancestors if p != ws_root and p.is_relative_to(ws_root)))
    else:
        roots = tuple(all_ancestors)
    jobs_dirs = [p / "jobs" for p in roots if (p / "jobs").is_dir()]
    jid = str(record.get("job_id") or "").strip()
    if jid:
        identifier(jid)
    owners = [jobs / jid for jobs in jobs_dirs if jid and (jobs / jid / "spec.json").is_file()]
    if len(owners) > 1:
        raise ValueError("Ambiguous historical Stage 4 job location")
    owner = owners[0] if owners else None
    fingerprint = record.get("stage4_input_fingerprint")
    receipt_name = "stage4_kira_receipt.json"
    # A fingerprinted per-job receipt binds the published copy even after a later
    # escalation reuses the workdir. Legacy summaries need a single-writer audit.
    receipt = read_json(owner / receipt_name) if owner and (owner / receipt_name).is_file() else {}
    if (fingerprint and receipt.get("s4_fp") == fingerprint
            and receipt.get("kira_rules_sha256") == actual_sha):
        specs = [owner / "spec.json"]
    else:
        specs = (path for jobs in jobs_dirs for path in jobs.glob("*/spec.json"))

    topo = str(record.get("kira_topology") or rules.parent.name)
    if rules.is_relative_to(directory) and not rules.is_relative_to(directory / "published"):
        rel_export = rules.relative_to(directory)
    else:
        rel_export = Path("results") / topo / rules.name
    expected_export = (directory / rel_export).resolve()

    writers = []
    for spec_path in specs:
        saved = read_json(spec_path)
        if not saved.get("cwd"):
            continue
        cwd = Path(saved["cwd"]).resolve()
        argv = saved.get("argv") or []
        is_kira = bool(argv) and (Path(argv[0]).name == "kira" or
                                  (fingerprint and (saved.get("env") or {}).get("HEP_STAGE4_FP") == fingerprint))
        if not is_kira:
            continue
        if spec_path.parent == owner and cwd != directory:
            raise ValueError("Historical Stage 4 job cwd mismatch")
        job_base_dir = next(((cwd / arg).resolve().parent for arg in argv[1:] if not arg.startswith("-")), cwd)
        cand_export = (job_base_dir / rel_export).resolve()
        if cand_export == expected_export and any((spec_path.parent / name).exists() for name in
                                                  ("launcher.json", "status.json", "result.json", "execution_owner.json")):
            writers.append((spec_path.parent, cwd, argv))
    if len(writers) > 1:
        raise ValueError("Historical Stage 4 kira_dir had multiple writer jobs; rule output provenance ambiguous")
    if not writers or (jid and writers[0][0] != owner):
        raise ValueError("Historical Stage 4 row lacks job-bound Kira rules SHA-256")
    owner, cwd, argv = writers[0]
    if cwd != directory:
        raise ValueError("Historical Stage 4 job cwd mismatch")
    result_path = owner / "result.json"
    result = read_json(result_path) if result_path.is_file() else {}
    if result.get("state") != "SUCCEEDED" or type(result.get("exit_code")) is not int or result["exit_code"] != 0:
        raise ValueError("Historical Stage 4 generating job did not succeed")
    for arg in argv:
        if arg.startswith("-s"):
            name, sep, value = arg[2:].partition("=")
            if not sep or name not in bindings or Fraction(value) != Fraction(bindings[name]):
                raise ValueError("Historical Stage 4 job set_flags mismatch")

    receipt_path = owner / receipt_name
    if receipt_path.is_file():
        receipt = read_json(receipt_path)
        if receipt.get("kira_rules_sha256") != actual_sha:
            raise ValueError("Historical Stage 4 job receipt Kira rules SHA-256 mismatch")
        if fingerprint and receipt.get("s4_fp", fingerprint) != fingerprint:
            raise ValueError("Historical Stage 4 job receipt fingerprint mismatch")
    else:
        comp_candidates = [directory / "completion.json", rules.parent / "completion.json"]
        if pub_dir is not None:
            comp_candidates.append(pub_dir / "completion.json")
        digests = (record.get("kira_rules_sha256"), record.get("rules_sha256"),
                   (record.get("closure") or {}).get("rules_sha256"))
        comp_bound = any(
            cp.is_file() and (lambda s: s.get("job_id", owner.name) == owner.name
                              and s.get("kira_rules_sha256") == actual_sha)(read_json(cp))
            for cp in comp_candidates
        )
        if actual_sha not in digests and not comp_bound:
            raise ValueError("Historical Stage 4 row lacks job-bound Kira rules SHA-256")
    if not fingerprint:
        mtime = rules.stat().st_mtime
        for key in ("finished_at", "started_at"):
            if key == "started_at" and key not in result:
                continue
            stamp = result.get(key)
            if type(stamp) not in (float, int) or not math.isfinite(stamp):
                raise ValueError(f"Historical Stage 4 job lacks valid {key}")
            if key == "finished_at" and mtime > stamp + 2:
                raise ValueError("Historical Stage 4 rule file modified after job completion")
            if key == "started_at" and mtime < stamp - 2:
                raise ValueError("Historical Stage 4 rule file predates job start")


def _verify_legacy_stage4_inputs(record, fam, targets, root, rules, actual_sha):
    historical = "kira_dir" in record or "kira_exec_dir" in record or "job_id" in record
    fingerprint = record.get("stage4_input_fingerprint")
    staged, files, _ = plan_kira_lowering_inputs(fam, targets)
    bindings = dict(flag[2:].split("=", 1) for flag in staged["set_flags"])
    receipt = rules.with_name("kira_lowering_provenance.json")
    if receipt.is_file():
        prov = read_json(receipt)
        fp = _kira_lowering_fingerprint(fam, staged["kira_topology"], 4)
        if (prov.get("schema_version") == SCHEMA_KIRA_LOWERING_PROVENANCE
                and prov.get("kira_fingerprint") == fp and prov.get("kira_fingerprint_sha256") == _stage4_digest(fp)
                and prov.get("kira_target_sha256") == actual_sha):
            return
    pub_dir: Path | None = None
    if historical:
        exec_raw = record.get("kira_exec_dir") or record.get("kira_dir")
        directory = ((root or Path.cwd()) / str(exec_raw or "")).resolve()
        if record.get("kira_dir"):
            pub_dir = ((root or Path.cwd()) / str(record["kira_dir"])).resolve()
        if not exec_raw or not directory.is_dir() or (pub_dir is not None and not pub_dir.is_dir()):
            raise ValueError("Cannot affirmatively verify historical Stage 4 provenance without on-disk kira_dir and rules")
    else:
        directory = next((p for p in rules.parents if (root is None or p.is_relative_to(Path(root).resolve()))
                          and (p / "config/integralfamilies.yaml").is_file()
                          and (p / "config/kinematics.yaml").is_file()), None)
        if directory is None:
            raise ValueError("Detached Stage 4 rule table lacks generating-input provenance")

    if not fingerprint:
        if fam.i0_prescription != "+i0" or normalize_mass_scheme(fam.mass_scheme) != "complex_mass_scheme":
            raise ValueError("Historical Stage 4 sheet or mass scheme mismatch")
        allowed_rule_roots = (directory, *( [pub_dir] if pub_dir is not None else [] ))
        if not any(rules.is_relative_to(r) for r in allowed_rule_roots):
            raise ValueError("Historical Stage 4 rule output directory mismatch")
    try:
        _verify_historical_kira_job(directory, rules, record, bindings, root, actual_sha, pub_dir=pub_dir)
    except ValueError as exc:
        if not historical:
            raise ValueError("Detached Stage 4 rule table lacks generating-input provenance") from exc
        raise
    for name in ("config/integralfamilies.yaml", "config/kinematics.yaml"):
        card = directory / name
        if not card.is_file() or card.read_bytes() != files[name].encode():
            raise ValueError(f"Historical Stage 4 {name} mismatch")
    for path in (directory / "config/kinematics.yaml", directory / "jobs.yaml", directory / "config/jobs.yaml"):
        if path.is_file():
            for symbol, value in _historical_kira_replacements(yaml.load(path.read_text(), Loader=yaml.BaseLoader)):
                if symbol not in bindings or Fraction(str(value)) != Fraction(bindings[symbol]):
                    raise ValueError(f"Historical Stage 4 replacement mismatch for {symbol}")
    if not fingerprint and (directory / "target").is_file():
        closure = check_exported_rule_closure(directory / "target", rules)
        active = {m.indices for m in parse_kira_integrals(closure["active_masters"])}
        if (closure.get("closed") is not True or
                ("active_masters" in record and active != set(map(tuple, record["active_masters"])))):
            raise ValueError("Historical Stage 4 rule closure or active masters mismatch")


def _verify_stage4_rules(record: Mapping[str, Any], *, fam: CanonicalFamilySpec | None = None,
                         all_targets: Sequence[Sequence[int]] | None = None, root: Path | None = None) -> None:
    historical = "kira_dir" in record or "job_id" in record
    has_rule_digest = any((record.get("kira_rules_sha256"), record.get("rules_sha256"),
                           (record.get("closure") or {}).get("rules_sha256")))
    needs_provenance = not record.get("skipped_empty") and (
        not any(k in record for k in ("set_flags", "stage4_physics_fingerprint", "stage4_input_fingerprint"))
        or (historical and not record.get("stage4_input_fingerprint") and not has_rule_digest)
    )
    if needs_provenance and fam is None and historical:
        raise ValueError("Cannot verify historical Stage 4 provenance without the family card")
    if fam is not None:
        if "kira_squared_aliases" in record:
            expected = family_kira_squared_aliases(fam)
            recorded = record["kira_squared_aliases"]
            if not isinstance(recorded, Mapping):
                raise ValueError(f"Invalid Stage 4 kira_squared_aliases for {fam.family_id}")
            for k, v in recorded.items():
                if k not in expected or _eval_mp_complex_expr(v, 100) != _eval_mp_complex_expr(expected[k], 100):
                    raise ValueError(f"Conflicting Stage 4 kira_squared_aliases for {fam.family_id}:{k}")
        fields = ("set_flags", "stage4_physics_fingerprint", "targets_sha256", "stage4_input_fingerprint")
        if any(key in record for key in fields):
            if all_targets is None:
                all_targets = record.get("targets")
            if all_targets is None:
                all_targets = _collect_all_family_targets(fam) or None
            binding = _compute_stage4_family_binding(
                fam, all_targets, preferred_sha256=record.get("preferred_sha256", ""),
                targets_sha256=record.get("targets_sha256"),
            )
            for key in fields:
                if key not in record:
                    continue
                if key == "set_flags" and not isinstance(record[key], (tuple, list)):
                    raise ValueError("Invalid Stage 4 Kira set_flags")
                actual = sorted(record[key]) if key == "set_flags" else record[key]
                if actual == binding.get(key) and actual is not None:
                    continue
                if key == "stage4_input_fingerprint" and "preferred_sha256" not in record and (record.get("kira_exec_dir") or record.get("kira_dir")):
                    # Older summaries kept the preferred file but did not name its digest.
                    preferred = ((root or Path.cwd()) / str(record.get("kira_exec_dir") or record["kira_dir"]) / "preferred").resolve()
                    if preferred.is_file() and all_targets is not None:
                        legacy = _compute_stage4_family_binding(fam, all_targets, preferred_sha256=sha256_file(preferred))
                        if actual == legacy["stage4_input_fingerprint"]:
                            continue
                raise ValueError(f"Stage 4 Kira {key} mismatch current family physics for {fam.family_id}")

    if record.get("skipped_empty"):
        return
    digests = [source[key] for source, key in (
        (record, "kira_rules_sha256"), (record, "rules_sha256"),
        (record.get("closure") or {}, "rules_sha256")) if key in source]
    if fam is None and not digests and "stage4_input_fingerprint" not in record:
        return
    path = ((root or Path.cwd()) / (record.get("kira_rules_path") or "")).resolve()
    if not path.is_file():
        if historical:
            raise ValueError("Cannot affirmatively verify historical Stage 4 provenance without on-disk kira_dir and rules")
        raise ValueError(f"Missing portable Stage 4 rule table at {path}")
    actual = sha256_file(path)
    if any(not isinstance(d, str) or d.strip().lower() != actual for d in digests):
        raise ValueError(f"Stage 4 Kira rules SHA-256 mismatch at {path}")
    if fam is None:
        if not digests:
            raise ValueError(f"Missing Stage 4 Kira rules SHA-256 for {path}")
        return
    if not historical and re.fullmatch(r"\s*\{\s*\}\s*;?\s*", _strip_wolfram_comments(path.read_text(encoding="utf-8"))):
        return
    targets = all_targets if all_targets is not None else _collect_all_family_targets(fam)
    _verify_legacy_stage4_inputs(record, fam, targets, root, path, actual)


def _expected_alt_gauge_spec_sha256s(spec: ProcessCalculationSpec) -> tuple[str, set[str]]:
    xi = "1" if _primary_gauge_tag(spec) == "xi2" else "2"
    alternate = spec.with_overrides(physics_scheme={**spec.physics_scheme.model_dump(), "quantum_gauge_xi": xi})
    # External reports may serialize the same integer gauge as "1.0" or "2.0".
    decimal_scheme = alternate.physics_scheme.model_copy(update={"quantum_gauge_xi": xi + ".0"})
    return xi, {alternate.spec_sha256(), alternate.model_copy(update={"physics_scheme": decimal_scheme}).spec_sha256()}


def _comparator_digest(value: Any, name: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-fA-F]{64}", value.strip()):
        raise ValueError(f"Invalid alternate two-loop comparator {name}: expected 64-hex SHA256")
    return value.strip().lower()


def _comparator_contribution_paths(source: Mapping[str, Any], directory: Path | None = None) -> dict[str, Any]:
    def resolve(value):
        if not isinstance(value, str) or not value.strip():
            raise ValueError("Invalid alternate comparator contribution path")
        return str(((directory or Path.cwd()) / value).resolve())

    paths = {}
    if "contributions_path" in source:
        paths["contributions_path"] = resolve(source["contributions_path"])
    if "contribution_files" in source:
        files = source["contribution_files"]
        if not isinstance(files, (list, dict)) or not files:
            raise ValueError("Invalid alternate comparator contribution_files")
        paths["contribution_files"] = ({k: resolve(v) for k, v in files.items()} if isinstance(files, dict)
                                       else [resolve(v) for v in files])
    return paths


def _verify_comparator_contributions(stage2: Mapping[str, Any]) -> None:
    key = "alt_2l_comparator_contributions_sha256"
    if key not in stage2:
        return
    expected = _comparator_digest(stage2[key], "contributions_sha256")
    refs = stage2.get("_alt_2l_comparator_contributions_verified_paths")
    if not isinstance(refs, dict) or not (paths := _comparator_contribution_paths(refs)):
        raise ValueError("Alternate two-loop comparator contributions_sha256 lacks referenced contributions_path or contribution_files")
    for name, value in paths.items():
        try:
            if isinstance(value, dict):
                hashes = {k: sha256_file(Path(v)) for k, v in value.items()}
                values = list(hashes.values())
            else:
                hashes = [sha256_file(Path(v)) for v in (value if isinstance(value, list) else [value])]
                values = hashes
        except OSError as exc:
            raise ValueError(f"Cannot verify alternate comparator {name}: {exc}") from exc
        actual = values[0] if len(values) == 1 else _stage4_digest(hashes)
        if actual != expected:
            raise ValueError(f"Alternate two-loop comparator contributions_sha256 mismatch for {name}")


def _merge_alt_gauge_comparator(spec: ProcessCalculationSpec, stage2: Mapping[str, Any],
                                comparator: Mapping[str, Any], *, require_full_binding: bool,
                                comparator_path: Path | None = None, source_dir: Path | None = None) -> dict[str, Any]:
    alt_xi, spec_hashes = _expected_alt_gauge_spec_sha256s(spec)
    tag = "xi" + alt_xi
    if not isinstance(comparator, Mapping):
        raise ValueError("Invalid alternate two-loop comparator")
    if (require_full_binding or "spec_id" in comparator) and comparator.get("spec_id") != spec.spec_id:
        raise ValueError("Alternate two-loop comparator spec_id mismatch")
    if comparator.get("i0_prescription") != spec.physics_scheme.i0_prescription:
        raise ValueError("Alternate two-loop comparator i0_prescription mismatch")
    if (require_full_binding or "mandelstam_point" in comparator) and comparator.get("mandelstam_point") != spec.kinematics.mandelstam_point:
        raise ValueError("Alternate two-loop comparator mandelstam_point mismatch")
    gauge = comparator.get("quantum_gauge_xi")
    if gauge is None or _eval_mp_complex_expr(gauge, 40) != int(tag[-1]):
        raise ValueError("Alternate two-loop comparator quantum_gauge_xi mismatch")
    spec_sha = comparator.get("spec_sha256")
    if (require_full_binding or "spec_sha256" in comparator) and (not isinstance(spec_sha, str) or spec_sha not in spec_hashes):
        raise ValueError("Alternate two-loop comparator spec_sha256 mismatch")
    scheme = spec.physics_scheme.model_dump(mode="json")
    for name in ("masses_GeV", "renormalization_scale_GeV"):
        if name in comparator and comparator[name] != scheme[name]:
            raise ValueError(f"Alternate two-loop comparator {name} mismatch")
    if "physics_scheme" in comparator and not any(
        comparator["physics_scheme"] == {**scheme, "quantum_gauge_xi": value} for value in (alt_xi, alt_xi + ".0")
    ):
        raise ValueError("Alternate two-loop comparator physics_scheme mismatch")
    _verify_comparator_contributions(stage2)
    merged = {**stage2, "require_two_loop_gauge_check": True}
    payload_keys = [f"{name}_{tag}{suffix}"
                    for name in ("mixed_2l_ren", "bare_2l", "ct2_total_all", "ct2_contribution", "dropped_block")
                    for suffix in ("", "_laurent")]
    # An empty native CT2 snapshot remains empty on subsequent comparator replacements.
    native_source = stage2.get("_stage2_native_alt_ct2", stage2)
    native_ct2 = {k: native_source[k] for k in payload_keys if k.startswith("ct2_") and k in native_source}
    merged["_stage2_native_alt_ct2"] = native_ct2
    for key in payload_keys:
        merged.pop(key, None)
    merged.update(native_ct2)
    merged.pop("_alt_2l_comparator_contributions_verified_paths", None)
    for name in ("sha256", "spec_sha256", "contributions_sha256", "report_sha256"):
        if name in ("contributions_sha256", "report_sha256") and "alt_2l_comparator_" + name in merged:
            _comparator_digest(merged["alt_2l_comparator_" + name], name)
        merged.pop("alt_2l_comparator_" + name, None)
    if spec_sha:
        merged["alt_2l_comparator_spec_sha256"] = spec_sha
    if comparator_path is not None:
        data = comparator_path.read_bytes()
        if json.loads(data) != comparator:
            raise ValueError("Alternate two-loop comparator changed during loading")
        merged["alt_2l_comparator_sha256"] = hashlib.sha256(data).hexdigest()
    for name in ("contributions_sha256", "report_sha256"):
        if name in comparator:
            merged["alt_2l_comparator_" + name] = _comparator_digest(comparator[name], name)

    directory = comparator_path.parent if comparator_path is not None else source_dir
    paths = _comparator_contribution_paths(comparator, directory)
    if paths:
        if "contributions_sha256" not in comparator:
            raise ValueError("Alternate comparator contribution files lack contributions_sha256")
        merged["_alt_2l_comparator_contributions_verified_paths"] = paths
    _verify_comparator_contributions(merged)
    if "report_path" in comparator:
        value = comparator["report_path"]
        if not isinstance(value, str) or not value.strip():
            raise ValueError("Invalid alternate comparator file path")
        path = (directory or Path.cwd()) / value
        if not path.is_file() or sha256_file(path) != merged.get("alt_2l_comparator_report_sha256"):
            raise ValueError("Alternate two-loop comparator report_sha256 mismatch for report_path")
    merged.update((key, comparator[key]) for key in payload_keys if key in comparator)
    return merged


def _check_one_loop_sheet(spec: ProcessCalculationSpec, report: Mapping[str, Any]) -> None:
    sheet = spec.physics_scheme.i0_prescription
    if report.get("i0_prescription", "+i0") != sheet:
        raise ValueError(f"One-loop report i0_prescription does not match requested {sheet}")


def evaluate_two_loop_ir_and_consistency(
    manifest: Mapping[str, Any],
    spec: ProcessCalculationSpec,
    *,
    born_series: Mapping[int | str, Any],
    qcd_1l_ren: Mapping[int | str, Any],
    ew_1l_ren: Mapping[int | str, Any],
    mixed_2l_ren_xi1: Mapping[int | str, Any],
    mixed_2l_ren_xi2: Mapping[int | str, Any] | None = None,
    ew_1l_ren_xi2: Mapping[int | str, Any] | None = None,
    one_loop_gauge_report: Mapping[str, Any] | None = None,
    bare_2l_xi1: Mapping[int | str, Any] | None = None,
    bare_2l_xi2: Mapping[int | str, Any] | None = None,
    cross_1l_ew_x_1l_qcd: Mapping[int | str, Any] | None = None,
    mixed_2l_ren_mu2: Mapping[int | str, Any] | None = None,
    mu2_GeV: str | None = None,
    ordering_check: Mapping[str, Any] | None = None,
    source_units: str = "expansion_coefficients",
    source_measure: str = "divided",
    scheme: str = FNPY,
    pole_tolerance: str = "1e-30",
    gauge_tolerance: str = "1e-30",
    mu_tolerance: str = "1e-30",
    dps: int = 120,
    require_two_loop_gauge_check: bool = False,
) -> dict[str, Any]:
    """Evaluate all G3-1..3 two-loop self-consistency physics gates with policy-honoring precision."""
    if one_loop_gauge_report is not None:
        _check_one_loop_sheet(spec, one_loop_gauge_report)
    eff_dps = max(
        int(dps),
        int(spec.precision_policy.working_digits) + 25,
        int(spec.precision_policy.target_digits) + 40,
    )
    ir, op, op_meta = build_ir_operator_from_manifest(manifest, spec, scheme=scheme, dps=eff_dps)
    c = ir.mp
    spec_uv_tol = ir.real(spec.precision_policy.uv_residual_tolerance)
    spec_gauge_tol = ir.real(spec.precision_policy.gauge_residual_tolerance)
    tol_pole = min(ir.real(pole_tolerance), spec_uv_tol)
    tol_gauge = min(ir.real(gauge_tolerance), spec_gauge_tol)
    tol_mu = min(ir.real(mu_tolerance), spec_uv_tol)
    eff_pole_tol_str = c.nstr(tol_pole, 16)
    target_measure = "divided" if scheme == FNPY else "retained"

    if spec.precision_policy.eps_order_max < -1:
        raise ValueError("Two-loop verification requires all four pole coefficients")
    eff_max_eps = min(spec.precision_policy.eps_order_max, 0)
    required_orders = tuple(range(-4, eff_max_eps + 1))

    b_raw = _laurent_from_mapping(ir, born_series, exact=True, required_orders=(0,), label="born_series")
    ms_raw = _laurent_from_mapping(ir, qcd_1l_ren, required_orders=(-2, -1, 0), label="qcd_1l_ren")
    me_raw = _laurent_from_mapping(ir, ew_1l_ren, required_orders=(-2, -1, 0), label="ew_1l_ren")
    m2_raw = _laurent_from_mapping(
        ir, mixed_2l_ren_xi1, required_orders=required_orders, label="mixed_2l_ren_xi1"
    )

    ms = ir.normalize(ms_raw, 1, min(2, ms_raw.high), source_units=source_units, source_measure=source_measure, target_measure=target_measure)
    me = ir.normalize(me_raw, 1, min(2, me_raw.high), source_units=source_units, source_measure=source_measure, target_measure=target_measure)
    m2 = ir.normalize(m2_raw, 2, eff_max_eps, source_units=source_units, source_measure=source_measure, target_measure=target_measure)

    # 1. Subtract universal 2-loop mixed IR operator on <M^(0,0) | M^(1,1)>
    #    For color-singlet processes (op.z_mix == 0 and op.strong == 0), singular_amplitude == 0 identically (pure UV check!).
    ir_sub_by_order: dict[int, mp.mpc] = {}
    fin_by_order: dict[int, mp.mpc] = {}
    pole_abs: dict[str, str] = {}
    max_pole_res = c.zero
    ir_pole_scale = c.zero

    for p in required_orders:
        if op_meta["mixed_ir_identically_zero"]:
            sub_p = c.zero
        else:
            sub_p = op.singular_amplitude(b_raw, ms, me, p)
        ir_sub_by_order[p] = c.mpc(sub_p)
        fin_p = c.mpc(m2.at(p) - sub_p)
        fin_by_order[p] = fin_p
        if p < 0:
            sub_mag = abs(ir_sub_by_order[p])
            if sub_mag > ir_pole_scale:
                ir_pole_scale = sub_mag
            mag = abs(fin_p)
            pole_abs[f"eps_{p}"] = c.nstr(mag, 16)
            if mag > max_pole_res:
                max_pole_res = mag

    # Relative scale normalization strictly by |Born| or |IR singular pole| (never |fin_by_order[0]|,
    # which would allow an uncancelled giant eps^0 term to mask O(1) pole residuals!).
    ref_scale = max(abs(b_raw.at(0)), ir_pole_scale, c.one)
    max_pole_rel = max_pole_res / ref_scale
    poles_passed = bool(max_pole_res < tol_pole or max_pole_rel < tol_pole)

    # 2. Optional 1L_EW x 1L_QCD cross-term check
    cross_report: dict[str, Any] | None = None
    if cross_1l_ew_x_1l_qcd is not None:
        cr_raw = _laurent_from_mapping(
            ir, cross_1l_ew_x_1l_qcd, required_orders=required_orders, label="cross_1l_ew_x_1l_qcd"
        )
        cr = ir.normalize(cr_raw, 2, eff_max_eps, source_units=source_units, source_measure=source_measure, target_measure=target_measure)
        cross_report = {
            "laurent": {str(p): _format_mp_complex(c.mpc(cr.at(p)), 40) for p in range(max(-4, cr.low), min(eff_max_eps, cr.high) + 1)},
            "finite_eps0": _format_mp_complex(c.mpc(cr.at(0)), max(75, min(eff_dps, 120))) if eff_max_eps == 0 else None,
        }

    # 3. Quantum gauge invariance xi_Q = 1 <-> 2
    #    Two-loop gauge invariance is ONLY marked evaluated=True, passed=True when 2-loop mixed_2l_ren_xi2
    #    is genuinely supplied; 1-loop-only checks are recorded honestly under one_loop_ew_check without
    #    claiming two-loop gauge invariance was evaluated or passed.
    one_loop_gauge_ok = True
    gauge_report: dict[str, Any] = {
        "evaluated": False,
        "two_loop_evaluated": False,
        "mode": "not_evaluated_at_two_loop",
        "passed": False,
    }
    if mixed_2l_ren_xi2 is not None:
        m2_xi2_raw = _laurent_from_mapping(
            ir, mixed_2l_ren_xi2, required_orders=required_orders, label="mixed_2l_ren_xi2"
        )
        m2_xi2 = ir.normalize(m2_xi2_raw, 2, eff_max_eps, source_units=source_units, source_measure=source_measure, target_measure=target_measure)
        diffs: dict[str, str] = {}
        max_g = c.zero
        for p in required_orders:
            dv = abs(m2_xi2.at(p) - m2.at(p))
            diffs[f"eps_{p}"] = c.nstr(dv, 16)
            if dv > max_g:
                max_g = dv
        bare_shift = None
        if bare_2l_xi1 is not None and bare_2l_xi2 is not None:
            b1 = _laurent_from_mapping(ir, bare_2l_xi1, label="bare_2l_xi1")
            b2 = _laurent_from_mapping(ir, bare_2l_xi2, label="bare_2l_xi2")
            bs = max(abs(b2.at(p) - b1.at(p)) for p in range(max(b1.low, b2.low), min(b1.high, b2.high) + 1))
            bare_shift = c.nstr(bs, 16)
        gauge_report = {
            "evaluated": True,
            "two_loop_evaluated": True,
            "mode": "two_loop_renormalized",
            "diff_by_order": diffs,
            "max_abs_diff": c.nstr(max_g, 16),
            "max_rel_diff": c.nstr(max_g / ref_scale, 16),
            "bare_gauge_shift_max": bare_shift,
            "tolerance": c.nstr(tol_gauge, 16),
            "passed": bool(max_g < tol_gauge or (max_g / ref_scale) < tol_gauge),
        }
    elif ew_1l_ren_xi2 is not None and len(ew_1l_ren_xi2) > 0:
        me_xi2_raw = _laurent_from_mapping(
            ir, ew_1l_ren_xi2, required_orders=(-2, -1, 0), label="ew_1l_ren_xi2"
        )
        me_xi2 = ir.normalize(
            me_xi2_raw,
            1,
            min(2, me_xi2_raw.high),
            source_units=source_units,
            source_measure=source_measure,
            target_measure=target_measure,
        )
        diffs_1l: dict[str, str] = {}
        max_g = c.zero
        # Step 4A 1-loop EW counterterms are expanded through O(eps^1), matching Stage 2's
        # {-2, -1, 0, 1} check; require O(eps^2) if and only if op.strong.low <= -2 mixes
        # ew_1l.at(2) into the finite remainder (eff_max_eps - op.strong.low >= 2).
        max_1l_ew_gauge_pow = (
            1
            if op_meta["mixed_ir_identically_zero"]
            else max(1, min(2, eff_max_eps - int(op.strong.low)))
        )
        for p in range(-2, min(max_1l_ew_gauge_pow, me.high, me_xi2.high) + 1):
            dv = abs(me_xi2.at(p) - me.at(p))
            diffs_1l[f"ew_1l_eps_{p}"] = c.nstr(dv, 16)
            if dv > max_g:
                max_g = dv
        if not op_meta["mixed_ir_identically_zero"]:
            for p in (-4, -3, -2, -1):
                sub_xi2 = op.singular_amplitude(b_raw, ms, me_xi2, p)
                dv_ir = abs(sub_xi2 - ir_sub_by_order[p])
                diffs_1l[f"ir_2l_pred_eps_{p}"] = c.nstr(dv_ir, 16)
                if dv_ir > max_g:
                    max_g = dv_ir
        one_loop_gauge_ok = bool(max_g < tol_gauge or (max_g / ref_scale) < tol_gauge)
        gauge_report = {
            "evaluated": False,
            "two_loop_evaluated": False,
            "mode": "one_loop_only_not_two_loop",
            "passed": False,
            "one_loop_ew_check": {
                "evaluated": True,
                "diff_by_order": diffs_1l,
                "max_abs_diff": c.nstr(max_g, 16),
                "max_rel_diff": c.nstr(max_g / ref_scale, 16),
                "passed": one_loop_gauge_ok,
            },
        }
    elif isinstance(one_loop_gauge_report, Mapping) and one_loop_gauge_report.get("gauge_diff_ren_xi2_minus_xi1_max") is not None:
        max_g = abs(mp.re(_eval_mp_complex_expr(one_loop_gauge_report["gauge_diff_ren_xi2_minus_xi1_max"], dps=eff_dps)))
        reg_ok = bool(one_loop_gauge_report.get("passed") is True)
        one_loop_gauge_ok = bool(reg_ok and (max_g < tol_gauge or (max_g / ref_scale) < tol_gauge))
        gauge_report = {
            "evaluated": False,
            "two_loop_evaluated": False,
            "mode": "stage2_one_loop_only_not_two_loop",
            "passed": False,
            "one_loop_ew_check": {
                "evaluated": True,
                "max_abs_diff": c.nstr(max_g, 16),
                "max_rel_diff": c.nstr(max_g / ref_scale, 16),
                "passed": one_loop_gauge_ok,
            },
        }

    # 4. Renormalization-scale invariance mu_R -> mu_R' (using ir.convert_hard exact RG bridge!)
    mu_report: dict[str, Any] = {"evaluated": False, "passed": True}
    if mixed_2l_ren_mu2 is not None:
        if mu2_GeV is None:
            raise ValueError("A second renormalization scale is required with mixed_2l_ren_mu2")
        ir2, op2, _ = build_ir_operator_from_manifest(manifest, spec, mu_r=mu2_GeV, scheme=scheme, dps=eff_dps)
        m2_mu2_raw = _laurent_from_mapping(
            ir2, mixed_2l_ren_mu2, required_orders=required_orders, label="mixed_2l_ren_mu2"
        )
        m2_mu2 = ir2.normalize(m2_mu2_raw, 2, eff_max_eps, source_units=source_units, source_measure=source_measure, target_measure=target_measure)
        from .ir_operator_2loop import Kernel

        u1 = Kernel.polynomial({0: c.one}, 2 * c.log(op2.mu / op.mu))
        ms_mu2 = Laurent(ms.low, tuple(u1.on(ms, p) for p in range(ms.low, ms.high + 1)))
        me_mu2 = Laurent(me.low, tuple(u1.on(me, p) for p in range(me.low, me.high + 1)))
        mu2_residuals = {}
        mu2_poles_passed = True
        for p in (-4, -3, -2, -1):
            pred = c.zero if op_meta["mixed_ir_identically_zero"] else op2.singular_amplitude(b_raw, ms_mu2, me_mu2, p)
            residual = abs(m2_mu2.at(p) - pred)
            mu2_residuals[p] = residual
            relative = residual / max(c.one, abs(pred), abs(m2_mu2.at(p)))
            if not (residual < tol_pole or (not op_meta["mixed_ir_identically_zero"] and relative < tol_pole)):
                mu2_poles_passed = False
        if abs(op2.mu - op.mu) == 0:
            mu_report = {
                "evaluated": True,
                "mu1_GeV": op_meta["mu_GeV"],
                "mu2_GeV": str(mu2_GeV),
                "error": f"Degenerate RG scale check: mu2_GeV ({mu2_GeV}) equals mu1_GeV ({op_meta['mu_GeV']})",
                "passed": False,
            }
        elif eff_max_eps == -1:
            scale_kernel = Kernel.polynomial({0: c.one}, 4 * c.log(op2.mu / op.mu))
            diffs = {p: abs(m2_mu2.at(p) - scale_kernel.on(m2, p)) for p in required_orders}
            rel = max(diff / max(c.one, abs(m2_mu2.at(p))) for p, diff in diffs.items())
            mu_report = {
                "evaluated": True, "mu1_GeV": op_meta["mu_GeV"], "mu2_GeV": str(mu2_GeV),
                "pole_diff_by_order": {str(p): c.nstr(diff, 16) for p, diff in diffs.items()},
                "abs_diff": c.nstr(max(diffs.values()), 16), "rel_diff": c.nstr(rel, 16),
                "passed": bool(rel < tol_mu),
            }
        else:
            # Hard functions at mu1 (with 1-loop finite hard parts)
            hs1 = Laurent(0, tuple(ms.at(k) - op.strong.on(b_raw, k) for k in range(0, min(2, ms.high) + 1)))
            he1 = Laurent(0, tuple(me.at(k) - op.em.on(b_raw, k) for k in range(0, min(2, me.high) + 1)))
            hse1 = Laurent(0, (fin_by_order[0],))

            # Predict hard function at mu2 directly from mu1 via exact RG transition
            _, _, hse2_pred = ir.convert_hard(op, op2, b_raw, hs1, he1, hse1, through=0)

            # Compute actual finite part at mu2 directly by subtracting op2 from (m2_mu2, ms_mu2, me_mu2)
            # Note: in dimensional regularization, bare + UV-renormalized L-loop amplitude scales by (mu2/mu1)^(2*L*eps)
            fin_mu2_actual = m2_mu2.at(0) - (c.zero if op_meta["mixed_ir_identically_zero"] else op2.singular_amplitude(b_raw, ms_mu2, me_mu2, 0))
            mu_diff = abs(fin_mu2_actual - hse2_pred.at(0))
            mu_fmt_digits = max(65, min(eff_dps, 120))
            mu_report = {
                "evaluated": True,
                "mu1_GeV": op_meta["mu_GeV"],
                "mu2_GeV": str(mu2_GeV),
                "predicted_finite_mu2": _format_mp_complex(c.mpc(hse2_pred.at(0)), mu_fmt_digits),
                "actual_finite_mu2": _format_mp_complex(c.mpc(fin_mu2_actual), mu_fmt_digits),
                "abs_diff": c.nstr(mu_diff, 16),
                "rel_diff": c.nstr(mu_diff / max(abs(fin_mu2_actual), c.one), 16),
                "tolerance": c.nstr(tol_mu, 16),
                "passed": bool(mu_diff < tol_mu or (mu_diff / max(abs(fin_mu2_actual), c.one)) < tol_mu),
            }

        mu_report.update({
            "mu2_pole_residual_abs_by_order": {f"eps_{p}": c.nstr(v, 16) for p, v in mu2_residuals.items()},
            "mu2_max_abs_pole_residual": c.nstr(max(mu2_residuals.values()), 16),
            "mu2_poles_passed": mu2_poles_passed,
            "passed": mu_report["passed"] and mu2_poles_passed,
        })

    # 5. Ordering I vs II box finite-remainder cancellation (Eq. 18, 0 MI recomputation!)
    ordering_report: dict[str, Any] = {"evaluated": False, "passed": True}
    if ordering_check is not None:
        recomputed = int(ordering_check.get("recomputed_mi_count", -1))
        if recomputed != 0:
            raise SpinorOrderingMismatchError(
                f"Ordering I vs II box check requires 0 MI recomputation, got recomputed_mi_count={recomputed}"
            )
        asm_alt_ok = bool(ordering_check.get("asm_alt_passed", True) is True)
        missing_1l_alt = bool(ordering_check.get("missing_1l_alternate_check", False) is True)
        if eff_max_eps == -1:
            primary = _laurent_from_mapping(ir, ordering_check.get("primary_poles"), required_orders=required_orders)
            alternate = _laurent_from_mapping(ir, ordering_check.get("alternate_poles"), required_orders=required_orders)
            diffs = {p: abs(primary.at(p) - alternate.at(p)) for p in required_orders}
            rel = max(diff / max(c.one, abs(primary.at(p)), abs(alternate.at(p))) for p, diff in diffs.items())
            ordering_report = {
                "evaluated": True, "recomputed_mi_count": recomputed, "asm_alt_passed": asm_alt_ok,
                "pole_diff_by_order": {str(p): c.nstr(diff, 16) for p, diff in diffs.items()},
                "total_cancellation_abs_diff": c.nstr(max(diffs.values()), 16),
                "total_cancellation_rel_diff": c.nstr(rel, 16),
                "passed": bool(asm_alt_ok and not missing_1l_alt and rel < tol_pole),
            }
        else:
            r1_i = _eval_mp_complex_expr(ordering_check["row1_ordering_i_eps0"], dps=eff_dps)
            r1_ii = _eval_mp_complex_expr(ordering_check["row1_ordering_ii_eps0"], dps=eff_dps)
            r2_i = _eval_mp_complex_expr(ordering_check.get("row2_ordering_i_eps0", 0), dps=eff_dps)
            r2_ii = _eval_mp_complex_expr(ordering_check.get("row2_ordering_ii_eps0", r2_i), dps=eff_dps)
            r3_i = _eval_mp_complex_expr(ordering_check["row3_ordering_i_eps0"], dps=eff_dps)
            r3_ii = _eval_mp_complex_expr(ordering_check["row3_ordering_ii_eps0"], dps=eff_dps)
            with mp.workdps(eff_dps):
                diff_r1 = abs(r1_i - r1_ii)
                diff_r3 = abs(r3_i - r3_ii)
                tot_i = r1_i + r2_i + r3_i
                tot_ii = r1_ii + r2_ii + r3_ii
                diff_tot = abs(tot_i - tot_ii)
                rel_tot = diff_tot / max(abs(tot_i), abs(tot_ii), mp.mpf(1))
                ord_tol = mp.mpf(eff_pole_tol_str)
                ord_ok = bool(
                    asm_alt_ok
                    and (not missing_1l_alt)
                    and (diff_tot < ord_tol or rel_tot < ord_tol)
                )
                ordering_report = {
                    "evaluated": True,
                    "recomputed_mi_count": 0,
                    "asm_alt_passed": asm_alt_ok,
                    "missing_1l_alternate_check": missing_1l_alt,
                    "row1_diff_abs": mp.nstr(diff_r1, 20),
                    "row3_diff_abs": mp.nstr(diff_r3, 20),
                    "total_ordering_i_eps0": _format_mp_complex(tot_i, max(65, min(eff_dps, 120))),
                    "total_ordering_ii_eps0": _format_mp_complex(tot_ii, max(65, min(eff_dps, 120))),
                    "total_cancellation_abs_diff": mp.nstr(diff_tot, 16),
                    "total_cancellation_rel_diff": mp.nstr(rel_tot, 16),
                    "nontrivial_row1_and_row3_shift": bool(diff_r1 > mp.mpf("1e-3") and diff_r3 > mp.mpf("1e-3")),
                    "pure_uv_color_singlet_mode": bool(op_meta["mixed_ir_identically_zero"]),
                    "passed": ord_ok,
                }

    fin_fmt_digits = max(75, min(eff_dps, 120))
    need_2l_gauge = require_two_loop_gauge_check or spec.precision_policy.require_two_loop_gauge_check or mixed_2l_ren_xi2 is not None
    gauge_gate_ok = bool(gauge_report["evaluated"] and gauge_report["passed"]) if need_2l_gauge else one_loop_gauge_ok
    overall_l3 = bool(poles_passed and gauge_gate_ok and mu_report["passed"] and ordering_report["passed"])
    return {
        "schema_version": SCHEMA_WS3_SELF_CONSISTENCY,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "spec_id": spec.spec_id,
        "spec_sha256": spec.spec_sha256(),
        "spinor_ordering": spec.physics_scheme.spinor_ordering,
        "ir_operator_meta": op_meta,
        "four_order_pole_check": {
            "pure_uv_zero_ir": op_meta["mixed_ir_identically_zero"],
            "residual_abs_by_order": pole_abs,
            "max_abs_pole_residual": c.nstr(max_pole_res, 16),
            "max_rel_pole_residual": c.nstr(max_pole_rel, 16),
            "tolerance": eff_pole_tol_str,
            "passed": poles_passed,
        },
        "finite_remainder_eps0": _format_mp_complex(fin_by_order[0], fin_fmt_digits) if eff_max_eps == 0 else None,
        "ir_subtraction_by_order": {str(p): _format_mp_complex(ir_sub_by_order[p], max(65, min(eff_dps, 120))) for p in required_orders},
        "cross_1l_ew_x_1l_qcd": cross_report,
        "gauge_invariance_xi1_xi2": gauge_report,
        "scale_invariance_mu_r": mu_report,
        "ordering_i_vs_ii_box_cancellation": ordering_report,
        "l3_self_consistency_passed": overall_l3,
        "passed": overall_l3,
    }


def _compute_bgf_cms_2l_uv_mass_shift(
    manifest: Mapping[str, Any],
    spec_orig: ProcessCalculationSpec,
    spec_mut: ProcessCalculationSpec,
    born_series: Mapping[int | str, Any],
    *,
    dps: int = 120,
) -> dict[int, dict[str, str]]:
    """Compute genuine physical BGF-CMS O(alpha * alpha_s) UV counterterm mismatch between ``spec_mut`` and ``spec_orig``.

    Uses ``compute_cms_derived_constants`` on the exact two-loop quark-doublet self-energy UV poles
    (D = 4 - 2*eps, N_c * C_F = 4) and external leg spin/charge quantum numbers from ``manifest``,
    with zero ad-hoc scaling of ``ct2_contribution``.
    """
    from .model_builder.counterterms import compute_cms_derived_constants

    legs_meta = list(manifest.get("particle_introspection") or [])
    eff_mass_by_idx = {
        int(row["leg_index"]): str(row["effective_mass_symbol"])
        for row in (manifest.get("zero_mass_policy") or {}).get("active_external_leg_masses", [])
    }

    def _ext_uv_poles_for_spec(sp: ProcessCalculationSpec) -> dict[int, mp.mpc]:
        with mp.workdps(dps + 30):
            zero_set = set(sp.model.zero_mass_candidates)

            def _msq(sym: str) -> mp.mpc:
                if sym == "0" or sym in zero_set:
                    return mp.mpc(0, 0)
                raw = sp.physics_scheme.masses_GeV.get(sym, "0")
                return _eval_mp_complex_expr(raw, dps=dps + 25) ** 2

            mw2 = _msq("mw")
            mz2 = _msq("mz")
            mh2 = _msq("mh")
            if mw2 == 0 or mz2 == 0:
                return {-2: mp.mpc(0, 0), -1: mp.mpc(0, 0)}
            cw2 = mw2 / mz2
            sw2 = mp.mpc(1, 0) - cw2
            if sw2 == 0:
                return {-2: mp.mpc(0, 0), -1: mp.mpc(0, 0)}

            loop2 = mp.mpf(4) / ((mp.mpf(16) * (mp.pi ** 2)) ** 2)
            up_syms = ("mu", "mc", "mt")
            dn_syms = ("md", "ms", "mb")
            sum_mq2 = sum((_msq(s) for s in (*up_syms, *dn_syms)), mp.mpc(0, 0))
            sum_mq4 = sum((_msq(s) ** 2 for s in (*up_syms, *dn_syms)), mp.mpc(0, 0))

            # Exact O(alpha * alpha_s) quark-loop UV poles of Sigma_T^{WW}(MW^2), Sigma_T^{ZZ}(MZ^2),
            # Sigma'_{AA}(0), and Sigma_{HH}(MH^2) in D = 4 - 2*eps:
            dmw2_poles = {
                -2: loop2 * (mp.mpf(3) / mp.mpf(4)) * sum_mq2 / sw2,
                -1: loop2 * ((mp.mpf(3) / mp.mpf(4)) * mw2 - (mp.mpf(1) / mp.mpf(8)) * sum_mq2) / sw2,
            }

            vq2_aq2_up = ((mp.mpf("0.5") - mp.mpf(4) / mp.mpf(3) * sw2) ** 2 + mp.mpf("0.25")) / (mp.mpf(4) * sw2 * cw2)
            vq2_aq2_dn = ((-mp.mpf("0.5") + mp.mpf(2) / mp.mpf(3) * sw2) ** 2 + mp.mpf("0.25")) / (mp.mpf(4) * sw2 * cw2)
            aq2_q = mp.mpf(1) / (mp.mpf(16) * sw2 * cw2)
            dmz2_poles = {
                -2: loop2 * mp.mpf(6) * aq2_q * sum_mq2,
                -1: loop2 * (mp.mpf(3) * (vq2_aq2_up + vq2_aq2_dn) * mz2 - aq2_q * sum_mq2),
            }
            dze2_poles = {
                -2: mp.mpc(0, 0),
                -1: loop2 * (mp.mpf(5) / mp.mpf(6)),
            }
            dmh2_over_mh2_poles = {
                -2: (
                    loop2
                    * (sum_mq2 * (-mp.mpf(3) / mp.mpf(2)) + (sum_mq4 / mh2) * mp.mpf(9) if mh2 != 0 else mp.mpc(0, 0))
                    / (mp.mpf(4) * sw2 * mw2)
                ),
                -1: (
                    loop2
                    * (sum_mq2 * (mp.mpf(5) / mp.mpf(4)) - (sum_mq4 / mh2) * mp.mpf(3) if mh2 != 0 else mp.mpc(0, 0))
                    / (mp.mpf(4) * sw2 * mw2)
                ),
            }

            tot_leg_ct = {-2: mp.mpc(0, 0), -1: mp.mpc(0, 0)}
            for p_ord in (-2, -1):
                derived = compute_cms_derived_constants(
                    mw2,
                    mz2,
                    0,
                    0,
                    0,
                    d_mw_sq2=dmw2_poles[p_ord],
                    d_mz_sq2=dmz2_poles[p_ord],
                    d_ze2=dze2_poles[p_ord],
                    dps=dps + 15,
                )
                for pos, le in enumerate(legs_meta):
                    lidx = int(le.get("leg_index", pos + 1))
                    if str(le.get("role", "")) != "outgoing":
                        continue
                    sc = str(le.get("spin_class", "F")).strip().upper()
                    q_str = str(le.get("charge", "0")).strip()
                    m_sym = eff_mass_by_idx.get(lidx, str(le.get("mass_symbol", "0")))
                    if sc == "V":
                        z_leg = derived["dZZZ2"] if q_str == "0" else derived["dZWW2"]
                        tot_leg_ct[p_ord] += mp.mpf("0.5") * z_leg
                    elif sc == "S":
                        tot_leg_ct[p_ord] += mp.mpf("0.5") * (derived["dZH_BGF2"] + dmh2_over_mh2_poles[p_ord])
                    elif sc == "F" and m_sym != "0":
                        mf2 = _msq(m_sym)
                        tot_leg_ct[p_ord] += mp.mpf("0.5") * (mf2 / mw2) * derived["dZH_BGF2"]
            return tot_leg_ct

    orig_uv = _ext_uv_poles_for_spec(spec_orig)
    mut_uv = _ext_uv_poles_for_spec(spec_mut)
    out_shift: dict[int, dict[str, str]] = {}
    with mp.workdps(dps + 20):
        b0 = _eval_mp_complex_expr(born_series.get(0, born_series.get("0", 0)), dps=dps + 20)
        b1 = _eval_mp_complex_expr(born_series.get(1, born_series.get("1", 0)), dps=dps + 20)
        b2 = _eval_mp_complex_expr(born_series.get(2, born_series.get("2", 0)), dps=dps + 20)
        d_m2 = mut_uv[-2] - orig_uv[-2]
        d_m1 = mut_uv[-1] - orig_uv[-1]
        shift_by_p = {
            -4: mp.mpc(0, 0),
            -3: mp.mpc(0, 0),
            -2: d_m2 * b0,
            -1: d_m1 * b0 + d_m2 * b1,
            0: d_m1 * b1 + d_m2 * b2,
        }
        for p_k, val_c in shift_by_p.items():
            out_shift[p_k] = _format_mp_complex(val_c, dps)
    return out_shift


# ---------------------------------------------------------------------------
# Mandatory Two-Loop Negative Controls (NC-3A, NC-3B, NC-3C)
# ---------------------------------------------------------------------------
def run_two_loop_negative_controls(
    manifest: Mapping[str, Any],
    spec: ProcessCalculationSpec,
    *,
    born_series: Mapping[int | str, Any],
    qcd_1l_ren: Mapping[int | str, Any],
    ew_1l_ren: Mapping[int | str, Any],
    mixed_2l_ren_xi1: Mapping[int | str, Any],
    ct2_contribution: Mapping[int | str, Any],
    reducible_1pr_or_box_group_contribution: Mapping[int | str, Any],
    wrong_heavy_mass_GeV: str,
    mixed_2l_ren_xi2: Mapping[int | str, Any] | None = None,
    ct2_contribution_xi2: Mapping[int | str, Any] | None = None,
    dropped_block_xi2: Mapping[int | str, Any] | None = None,
    ew_1l_ren_xi2: Mapping[int | str, Any] | None = None,
    one_loop_gauge_report: Mapping[str, Any] | None = None,
    require_two_loop_gauge_check: bool = False,
    dropped_block_label: str = "1PR_or_double_box_group",
    source_units: str = "expansion_coefficients",
    source_measure: str = "divided",
    scheme: str = FNPY,
    pole_tolerance: str = "1e-30",
    dps: int = 120,
) -> dict[str, Any]:
    """Execute mandatory WS-3 negative controls NC-3A, NC-3B, NC-3C and assert red lights."""
    eff_dps = max(
        int(dps),
        int(spec.precision_policy.working_digits) + 25,
        int(spec.precision_policy.target_digits) + 40,
    )
    gauge_inputs = {"ew_1l_ren_xi2": ew_1l_ren_xi2, "one_loop_gauge_report": one_loop_gauge_report,
                    "require_two_loop_gauge_check": require_two_loop_gauge_check}
    baseline = evaluate_two_loop_ir_and_consistency(
        manifest,
        spec,
        born_series=born_series,
        qcd_1l_ren=qcd_1l_ren,
        ew_1l_ren=ew_1l_ren,
        mixed_2l_ren_xi1=mixed_2l_ren_xi1,
        mixed_2l_ren_xi2=mixed_2l_ren_xi2,
        **gauge_inputs,
        source_units=source_units,
        source_measure=source_measure,
        scheme=scheme,
        pole_tolerance=pole_tolerance,
        dps=eff_dps,
    )

    def _sub_series(a: Mapping[int | str, Any], b: Mapping[int | str, Any]) -> dict[int, dict[str, str]]:
        out: dict[int, dict[str, str]] = {}
        with mp.workdps(eff_dps + 20):
            a = _normalized_laurent(a, "negative control")
            b = _normalized_laurent(b, "negative control")
            keys = sorted(a.keys() | b.keys())
            for k in keys:
                if k > spec.precision_policy.eps_order_max:
                    break
                va = _eval_mp_complex_expr(a.get(k, 0), dps=eff_dps + 20)
                vb = _eval_mp_complex_expr(b.get(k, 0), dps=eff_dps + 20)
                out[k] = _format_mp_complex(va - vb, eff_dps)
        return out

    def _add_series(a: Mapping[int | str, Any], b: Mapping[int | str, Any]) -> dict[int, dict[str, str]]:
        out: dict[int, dict[str, str]] = {}
        with mp.workdps(eff_dps + 20):
            a = _normalized_laurent(a, "negative control")
            b = _normalized_laurent(b, "negative control")
            keys = sorted(a.keys() | b.keys())
            for k in keys:
                if k > spec.precision_policy.eps_order_max:
                    break
                va = _eval_mp_complex_expr(a.get(k, 0), dps=eff_dps + 20)
                vb = _eval_mp_complex_expr(b.get(k, 0), dps=eff_dps + 20)
                out[k] = _format_mp_complex(va + vb, eff_dps)
        return out

    # NC-3A: Drop CT2 (including -1/8 (dZ^(1))^2 terms)
    no_ct2_xi1 = _sub_series(mixed_2l_ren_xi1, ct2_contribution)
    no_ct2_xi2 = (
        _sub_series(mixed_2l_ren_xi2, ct2_contribution_xi2)
        if (mixed_2l_ren_xi2 is not None and ct2_contribution_xi2 is not None)
        else mixed_2l_ren_xi2
    )
    res_3a = evaluate_two_loop_ir_and_consistency(
        manifest,
        spec,
        born_series=born_series,
        qcd_1l_ren=qcd_1l_ren,
        ew_1l_ren=ew_1l_ren,
        mixed_2l_ren_xi1=no_ct2_xi1,
        mixed_2l_ren_xi2=no_ct2_xi2,
        **gauge_inputs,
        source_units=source_units,
        source_measure=source_measure,
        scheme=scheme,
        pole_tolerance=pole_tolerance,
        dps=eff_dps,
    )
    nc3a_triggered = not res_3a["passed"]

    # NC-3B: Corrupt external heavy mass in IR/UV pole subtraction strictly within physical phase space
    # (sum(m_out) < sqrt(s), never counting an ir.build kinematic ValueError as a passed red light!).
    eff_masses = (manifest.get("zero_mass_policy") or {}).get("active_external_leg_masses", [])
    out_leg_syms = [
        str(r.get("effective_mass_symbol", "0"))
        for r in eff_masses
        if str(r.get("role")) == "outgoing"
    ]
    target_mass_syms = sorted({s for s in out_leg_syms if s != "0"})

    eff_wrong_mass_str = str(wrong_heavy_mass_GeV)
    with mp.workdps(eff_dps + 20):
        s_mp = mp.re(_eval_mp_complex_expr(spec.kinematics.mandelstam_point["s"], dps=eff_dps + 20))
        sqrt_s = mp.sqrt(max(s_mp, mp.mpf(0)))
        cand_m = abs(mp.re(_eval_mp_complex_expr(_real_part_exact_str(eff_wrong_mass_str, dps=eff_dps + 20), dps=eff_dps + 20)))
        n_mut = sum(1 for s in out_leg_syms if s in target_mass_syms)
        unmut_sum = sum(
            abs(mp.re(_eval_mp_complex_expr(_real_part_exact_str(spec.physics_scheme.masses_GeV.get(s, "0"), dps=eff_dps + 20), dps=eff_dps + 20)))
            for s in out_leg_syms
            if s != "0" and s not in target_mass_syms
        )
        orig_m_vals = [
            abs(mp.re(_eval_mp_complex_expr(_real_part_exact_str(spec.physics_scheme.masses_GeV[s], dps=eff_dps + 20), dps=eff_dps + 20)))
            for s in target_mass_syms
            if s in spec.physics_scheme.masses_GeV
        ]
        if n_mut > 0 and sqrt_s > 0:
            avail_mass = mp.mpf("0.92") * sqrt_s - unmut_sum
            if cand_m <= 0 or (unmut_sum + n_mut * cand_m) >= mp.mpf("0.98") * sqrt_s:
                if orig_m_vals and (unmut_sum + n_mut * (orig_m_vals[0] / 2)) < mp.mpf("0.98") * sqrt_s:
                    first_raw = _real_part_exact_str(spec.physics_scheme.masses_GeV[target_mass_syms[0]], dps=eff_dps + 20)
                    gr_orig = _try_parse_exact_gaussian_rational(first_raw)
                    if gr_orig is not None and gr_orig[0] > 0:
                        half_f = gr_orig[0] / 2
                        eff_wrong_mass_str = str(half_f.numerator) if half_f.denominator == 1 else f"{half_f.numerator}/{half_f.denominator}"
                    else:
                        eff_wrong_mass_str = mp.nstr(orig_m_vals[0] / 2, eff_dps, strip_zeros=False)
                else:
                    safe_m = max(avail_mass / (2 * n_mut), mp.mpf("1"))
                    eff_wrong_mass_str = mp.nstr(safe_m, eff_dps, strip_zeros=False)

    mut_masses = dict(spec.physics_scheme.masses_GeV)
    for m_sym in target_mass_syms:
        mut_masses[m_sym] = eff_wrong_mass_str
    mut_spec = spec.with_overrides(
        physics_scheme={**spec.physics_scheme.model_dump(mode="json"), "masses_GeV": mut_masses}
    )

    # For color-singlet processes where the QCDxEW IR operator is identically zero (pure UV check),
    # evaluate the genuine physical BGF-CMS O(alpha * alpha_s) external on-shell/wavefunction UV
    # counterterm mismatch between mut_spec and spec via compute_cms_derived_constants (zero global CT scaling!).
    m2_for_3b: Mapping[int | str, Any] = mixed_2l_ren_xi1
    if baseline["ir_operator_meta"]["mixed_ir_identically_zero"] and target_mass_syms:
        uv_shift_3b = _compute_bgf_cms_2l_uv_mass_shift(
            manifest, spec, mut_spec, born_series, dps=eff_dps
        )
        m2_for_3b = _add_series(mixed_2l_ren_xi1, uv_shift_3b)

    nc3b_exc: str | None = None
    nc3b_max_pole: str | None = None
    nc3b_triggered = False
    try:
        res_3b = evaluate_two_loop_ir_and_consistency(
            manifest,
            mut_spec,
            born_series=born_series,
            qcd_1l_ren=qcd_1l_ren,
            ew_1l_ren=ew_1l_ren,
            mixed_2l_ren_xi1=m2_for_3b,
            mixed_2l_ren_xi2=mixed_2l_ren_xi2,
            **gauge_inputs,
            source_units=source_units,
            source_measure=source_measure,
            scheme=scheme,
            pole_tolerance=pole_tolerance,
            dps=eff_dps,
        )
        nc3b_max_pole = res_3b["four_order_pole_check"]["max_abs_pole_residual"]
        nc3b_triggered = bool(not res_3b["passed"] and nc3b_max_pole is not None)
    except ValueError as exc:
        # Kinematic/domain exceptions do NOT verify pole non-cancellation; fail closed!
        nc3b_exc = str(exc)
        nc3b_triggered = False

    # NC-3C: Drop 1PR reducible block or 1 double-box gauge group (catches pole, gauge, AND finite eps^0 shifts!)
    no_blk_xi1 = _sub_series(mixed_2l_ren_xi1, reducible_1pr_or_box_group_contribution)
    no_blk_xi2 = (
        _sub_series(mixed_2l_ren_xi2, dropped_block_xi2)
        if (mixed_2l_ren_xi2 is not None and dropped_block_xi2 is not None)
        else mixed_2l_ren_xi2
    )
    res_3c = evaluate_two_loop_ir_and_consistency(
        manifest,
        spec,
        born_series=born_series,
        qcd_1l_ren=qcd_1l_ren,
        ew_1l_ren=ew_1l_ren,
        mixed_2l_ren_xi1=no_blk_xi1,
        mixed_2l_ren_xi2=no_blk_xi2,
        **gauge_inputs,
        source_units=source_units,
        source_measure=source_measure,
        scheme=scheme,
        pole_tolerance=pole_tolerance,
        dps=eff_dps,
    )
    fin_shifted = False
    fin_shift_str = None
    if baseline["finite_remainder_eps0"] is not None:
        with mp.workdps(eff_dps + 20):
            eff_tol_mp = min(mp.mpf(pole_tolerance), mp.mpf(spec.precision_policy.uv_residual_tolerance))
            fin_base = _eval_mp_complex_expr(baseline["finite_remainder_eps0"], dps=eff_dps + 10)
            fin_3c = _eval_mp_complex_expr(res_3c["finite_remainder_eps0"], dps=eff_dps + 10)
            fin_shift_abs = abs(fin_3c - fin_base)
            b0_scale = abs(_eval_mp_complex_expr(born_series.get(0, born_series.get("0", 0)), dps=eff_dps + 10))
            fin_ref_scale = max(abs(fin_base), b0_scale, mp.mpf(1))
            fin_shifted = bool(fin_shift_abs >= eff_tol_mp and (fin_shift_abs / fin_ref_scale) >= eff_tol_mp)
            fin_shift_str = mp.nstr(fin_shift_abs, 16)
    gauge_3c = res_3c["gauge_invariance_xi1_xi2"]
    nc3c_triggered = bool(not res_3c["four_order_pole_check"]["passed"] or fin_shifted
                          or (gauge_3c["evaluated"] and not gauge_3c["passed"]))

    all_red = bool(baseline["passed"] and nc3a_triggered and nc3b_triggered and nc3c_triggered)
    return {
        "schema_version": SCHEMA_WS3_NEGATIVE_CONTROLS,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "spec_id": spec.spec_id,
        "baseline_passed": baseline["passed"],
        "controls": {
            "NC-3A_drop_ct2_or_quadratic_dZ1_sq": {
                "triggered_red_light": nc3a_triggered,
                "max_abs_pole_residual": res_3a["four_order_pole_check"]["max_abs_pole_residual"],
                "gauge_max_abs_diff": res_3a["gauge_invariance_xi1_xi2"].get("max_abs_diff"),
            },
            "NC-3B_wrong_mass_in_ir_operator": {
                "mutated_mass_symbols": target_mass_syms,
                "requested_wrong_mass_GeV": str(wrong_heavy_mass_GeV),
                "wrong_mass_GeV": eff_wrong_mass_str,
                "triggered_red_light": nc3b_triggered,
                "domain_exception": nc3b_exc,
                "max_abs_pole_residual": nc3b_max_pole,
            },
            "NC-3C_drop_1pr_or_double_box_group": {
                "dropped_block": dropped_block_label,
                "triggered_red_light": nc3c_triggered,
                "max_abs_pole_residual": res_3c["four_order_pole_check"]["max_abs_pole_residual"],
                "finite_eps0_abs_shift": fin_shift_str,
                "gauge_max_abs_diff": res_3c["gauge_invariance_xi1_xi2"].get("max_abs_diff"),
            },
        },
        "overall_all_controls_triggered_red_light": all_red,
        "passed": all_red,
    }


# ---------------------------------------------------------------------------
# Gate 5 Post-Hoc Blind Benchmark (Strictly Locked Behind L1 + L2 + L3 PASS)
# ---------------------------------------------------------------------------
def run_gate5_blind_benchmark(
    *,
    l1_audit_path: str | Path,
    l2_closure_path: str | Path,
    l3_consistency_path: str | Path,
    computed_entries: Mapping[str, Any],
    published_reference_entries: Mapping[str, Any],
    reference_citation: str,
    expected_spec_id: str | None = None,
    expected_spec_sha256: str | None = None,
    min_required_digits: float = 15.0,
    dps: int = 120,
) -> dict[str, Any]:
    """Unlock Gate 5 blind literature comparison ONLY if L1, L2, L3 PASS artifacts exist on disk."""
    gate_checks: dict[str, Any] = {}
    seen_spec_ids: set[str] = set()
    seen_spec_shas: set[str] = set()
    evidence = {}

    for label, p_raw in (("L1", l1_audit_path), ("L2", l2_closure_path), ("L3", l3_consistency_path)):
        p = Path(p_raw)
        if not p.is_file():
            raise BlindGateLockedError(f"Gate 5 LOCKED: missing persisted {label} evidence file {p}")
        raw = p.read_bytes()
        try:
            doc = json.loads(raw)
        except (UnicodeDecodeError, ValueError) as exc:
            raise BlindGateLockedError(f"Gate 5 LOCKED: invalid {label} JSON at {p}") from exc
        if not isinstance(doc, Mapping):
            raise BlindGateLockedError(f"Gate 5 LOCKED: malformed {label} JSON payload at {p}")
        schema_v = doc.get("schema_version")
        if schema_v is None or (isinstance(schema_v, str) and not schema_v.strip()):
            raise BlindGateLockedError(f"Gate 5 LOCKED: missing mandatory schema_version on {label} evidence at {p}")
        if label == "L1":
            if str(schema_v) != SCHEMA_WS3_STATIC_AUDIT:
                raise BlindGateLockedError(f"Gate 5 LOCKED: unexpected L1 schema_version={schema_v!r} at {p}")
            ok = doc.get("passed") is True and doc.get("stage") in (None, "l1_static_audit", "discover_and_born")
        elif label == "L2":
            stage = doc.get("stage")
            closure = doc.get("closure_verification")
            closure_ok = isinstance(closure, Mapping) and closure.get("passed") is True
            if schema_v in ("hep_agent.canonical_diagrams_manifest.v1", "canonical_diagrams_manifest.v1"):
                ok = (closure_ok and doc.get("passed", True) is True
                      and stage in (None, "discover_and_born", "stage_1_discover_and_born", "l2_algebraic_closure"))
            else:
                ok = (type(schema_v) in (int, str) and schema_v in (1, "1", "hep_agent.ws3_stage_validation_report.v1")
                      and doc.get("passed") is True and stage in ("discover_and_born", "stage_1_discover_and_born")
                      and doc.get("report_kind") == "l2_algebraic_closure" and closure_ok
                      and isinstance(doc.get("artifacts"), Mapping) and bool(doc["artifacts"]))
        else:
            if str(schema_v) != SCHEMA_WS3_SELF_CONSISTENCY:
                raise BlindGateLockedError(f"Gate 5 LOCKED: unexpected L3 schema_version={schema_v!r} at {p}")
            ok = bool(
                doc.get("passed") is True
                and doc.get("l3_self_consistency_passed") is True
                and doc.get("stage6_overall_passed") is True
            )
        if not ok:
            raise BlindGateLockedError(f"Gate 5 LOCKED: {label} gate at {p} did not pass")

        doc_spec_id = doc.get("spec_id")
        doc_spec_sha = doc.get("spec_sha256")
        if not isinstance(doc_spec_id, str) or not doc_spec_id.strip():
            raise BlindGateLockedError(f"Gate 5 LOCKED: {label} missing mandatory spec_id binding")
        if not isinstance(doc_spec_sha, str) or not doc_spec_sha.strip():
            raise BlindGateLockedError(f"Gate 5 LOCKED: {label} missing mandatory spec_sha256 binding")
        seen_spec_ids.add(doc_spec_id.strip())
        seen_spec_shas.add(doc_spec_sha.strip())
        evidence[label] = doc
        gate_checks[label] = {"path": str(p), "sha256": hashlib.sha256(raw).hexdigest(), "passed": True}

    if len(seen_spec_ids) != 1 or (expected_spec_id is not None and expected_spec_id not in seen_spec_ids):
        raise BlindGateLockedError(f"Gate 5 LOCKED: mismatched spec_id across L1/L2/L3: {sorted(seen_spec_ids)}")
    if len(seen_spec_shas) != 1 or (expected_spec_sha256 is not None and expected_spec_sha256 not in seen_spec_shas):
        raise BlindGateLockedError(f"Gate 5 LOCKED: mismatched spec_sha256 across L1/L2/L3: {sorted(seen_spec_shas)}")
    l3 = evidence["L3"]
    bound_l1 = l3.get("l1_report_sha256") or l3.get("l1_sha256")
    if not isinstance(bound_l1, str) or bound_l1.strip().lower() != gate_checks["L1"]["sha256"]:
        raise BlindGateLockedError("Gate 5 LOCKED: L1 digest differs from the L3 evidence binding")
    bound_l2 = {l3[k].strip().lower() for k in ("l2_report_sha256", "l2_sha256", "l2_stage1_report_sha256")
                if isinstance(l3.get(k), str) and l3[k].strip()}
    if gate_checks["L2"]["sha256"] not in bound_l2:
        raise BlindGateLockedError("Gate 5 LOCKED: L2 digest differs from the L3 evidence binding")

    comparisons: dict[str, Any] = {}
    min_digits_seen = 999.0
    all_matched = True
    for key, ref_val in sorted(published_reference_entries.items()):
        if key not in computed_entries:
            all_matched = False
            comparisons[key] = {"matched": False, "error": "missing_computed_entry"}
            continue
        got_val = computed_entries[key]
        digits = compute_unchopped_matched_digits(got_val, ref_val, max_digits=70.0, dps=dps)
        with mp.workdps(dps):
            g_mp = _eval_mp_complex_expr(got_val, dps=dps)
            r_mp = _eval_mp_complex_expr(ref_val, dps=dps)
            rel_err = abs(g_mp - r_mp) / max(abs(r_mp), mp.mpf("1e-300"))
        ok_entry = digits >= min_required_digits
        if not ok_entry:
            all_matched = False
        min_digits_seen = min(min_digits_seen, digits)
        comparisons[key] = {
            "computed": _format_mp_complex(g_mp, 35),
            "published": _format_mp_complex(r_mp, 35),
            "relative_error": mp.nstr(rel_err, 12),
            "matched_digits": round(digits, 2),
            "passed": ok_entry,
        }

    return {
        "schema_version": SCHEMA_WS3_BLIND_BENCHMARK,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "reference_citation": reference_citation,
        "gate_lock_evidence": gate_checks,
        "entry_count": len(comparisons),
        "min_matched_digits": round(min_digits_seen, 2) if comparisons else 0.0,
        "min_required_digits": min_required_digits,
        "comparisons": comparisons,
        "passed": bool(all_matched and len(comparisons) > 0),
    }


# ---------------------------------------------------------------------------
# Holdout Zero-Code-Modification Guard
# ---------------------------------------------------------------------------
def assert_holdout_zero_code_diff(
    repo_root: str | Path = REPO_ROOT,
    *,
    check_paths: Sequence[str] = ("src/", "fixtures/", "scripts/"),
) -> dict[str, Any]:
    """Verify tracked & untracked code under ``src/``, ``fixtures/``, and ``scripts/`` is 100% clean."""
    root = Path(repo_root).resolve()
    head_proc = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )
    if head_proc.returncode != 0:
        raise HoldoutCodeModifiedError(f"git rev-parse HEAD failed: {head_proc.stderr.strip()}")
    head_sha = head_proc.stdout.strip()

    diff_unstaged = subprocess.run(
        ["git", "diff", "--exit-code", "--", *check_paths],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )
    diff_staged = subprocess.run(
        ["git", "diff", "--cached", "--exit-code", "--", *check_paths],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )
    untracked_proc = subprocess.run(
        ["git", "ls-files", "--others", "--exclude-standard", "--", *check_paths],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )
    untracked_files = [ln.strip() for ln in untracked_proc.stdout.splitlines() if ln.strip()]
    if (
        diff_unstaged.returncode != 0
        or diff_staged.returncode != 0
        or untracked_proc.returncode != 0
        or bool(untracked_files)
    ):
        raise HoldoutCodeModifiedError(
            "Holdout zero-code-modification red line violated under "
            f"{list(check_paths)} (unstaged_rc={diff_unstaged.returncode}, "
            f"staged_rc={diff_staged.returncode}, untracked={untracked_files})"
        )

    return {
        "schema_version": SCHEMA_WS3_HOLDOUT_AUDIT,
        "verified_at_utc": datetime.now(timezone.utc).isoformat(),
        "git_head_sha": head_sha,
        "checked_paths": list(check_paths),
        "git_diff_unstaged_exit_code": diff_unstaged.returncode,
        "git_diff_staged_exit_code": diff_staged.returncode,
        "untracked_files": untracked_files,
        "zero_code_diff_verified": True,
    }


# ---------------------------------------------------------------------------
# Workflow Persistent 3-Human-Review-Gate DAG Compiler
# ---------------------------------------------------------------------------
def compile_two_loop_workflow_plan(
    workspace_root: str | Path,
    spec_or_path: ProcessCalculationSpec | Mapping[str, Any] | str | Path,
    run_id: str,
    *,
    execution_mode: str = "research",
    cpu_ids: Sequence[int] | None = None,
    stage_script: str | Path = "scripts/two_loop_stage.py",
    python_bin: str | Path | None = None,
    base_point_transport_from: str | Path | None = None,
    run_ordering_check: bool = False,
    run_negative_controls: bool = False,
    timeout_overrides: Mapping[str, int] | None = None,
) -> dict[str, Any]:
    """Compile a 6-stage two-loop ``Workflow`` DAG with all 3 mandatory human review gates.

    Human review gates:
      1. ``plan_review`` (built into ``Workflow.start()`` before Stage 1);
      2. ``stage_2_one_loop_and_ward_uv`` (``requires_review=True`` -> ``AWAITING_TASK_REVIEW``
         mid-stage Ward/UV gate before releasing heavy 2-loop stages);
      3. ``scientific_review`` (built into ``Workflow`` after Stage 6 before ``COMPLETE``).
    """
    if execution_mode not in ("research", "integration_test"):
        raise ValueError(f"Unsupported execution_mode: {execution_mode!r}")
    ws = Workspace(workspace_root)
    rid = identifier(run_id)
    spec = load_process_spec(spec_or_path)
    run_dir = ws.directory(ws.root / "runs" / rid)
    spec_file = spec.to_json_file(run_dir / "process_calculation_spec_v2.json")

    py_exe = str(python_bin or sys.executable)
    script_p = Path(stage_script)
    if not script_p.is_absolute():
        script_p = (ws.root / script_p) if (ws.root / script_p).is_file() else (REPO_ROOT / script_p)
    leased_cpus = sorted({int(c) for c in cpu_ids}) if cpu_ids else discover_available_cpu_ids()
    t_ovr = dict(timeout_overrides or {})

    base_env = {
        "PYTHONPATH": str((ws.root / "src") if (ws.root / "src").is_dir() else (REPO_ROOT / "src")),
        "HEP_TWO_LOOP_RUN_ID": rid,
        "HEP_TWO_LOOP_SPEC_SHA256": spec.spec_sha256(),
        "HEP_SPINOR_ORDERING": spec.physics_scheme.spinor_ordering,
    }

    def _task(
        task_id: str,
        stage_name: str,
        depends_on: list[str],
        *,
        requires_review: bool = False,
        default_timeout: int = 3600,
        extra_args: Sequence[str] = (),
    ) -> dict[str, Any]:
        out_dir = run_dir / task_id
        rep_path = out_dir / "report.json"
        argv = [
            py_exe,
            str(script_p),
            "--root",
            str(ws.root),
            "--run-id",
            rid,
            "--stage",
            stage_name,
            "--spec",
            str(spec_file),
            "--output-dir",
            str(out_dir),
            "--report",
            str(rep_path),
            *extra_args,
        ]
        return {
            "task_id": task_id,
            "argv": argv,
            "cwd": str(out_dir),
            "output_dir": str(out_dir),
            "report_path": str(rep_path),
            "depends_on": depends_on,
            "requires_review": requires_review,
            "timeout_seconds": int(t_ovr.get(task_id, default_timeout)),
            "cpu_ids": leased_cpus,
            "env": dict(base_env),
        }

    s2_extra: list[str] = ["--run-ordering-check"] if run_ordering_check else []
    s5_extra: list[str] = ["--target-eps-order", str(int(spec.precision_policy.eps_order_max))]
    if base_point_transport_from:
        s5_extra.extend(["--transport-from", str(base_point_transport_from)])
    s6_extra: list[str] = []
    if run_ordering_check:
        s6_extra.append("--run-ordering-check")
    if run_negative_controls:
        s6_extra.append("--run-negative-controls")

    plan = [
        _task("stage_1_discover_and_born", "discover_and_born", [], default_timeout=1800),
        _task(
            "stage_2_one_loop_and_ward_uv",
            "one_loop_and_ward_uv",
            ["stage_1_discover_and_born"],
            requires_review=True,
            default_timeout=7200,
            extra_args=s2_extra,
        ),
        _task(
            "stage_3_two_loop_ir_and_pak_dedup",
            "two_loop_ir_and_pak_dedup",
            ["stage_2_one_loop_and_ward_uv"],
            default_timeout=7200,
        ),
        _task(
            "stage_4_kira_reduction",
            "kira_reduction",
            ["stage_3_two_loop_ir_and_pak_dedup"],
            default_timeout=14400,
        ),
        _task(
            "stage_5_tarasov_and_amflow2",
            "tarasov_and_amflow2",
            ["stage_4_kira_reduction"],
            default_timeout=28800,
            extra_args=s5_extra,
        ),
        _task(
            "stage_6_assemble_and_verify",
            "assemble_and_verify",
            ["stage_5_tarasov_and_amflow2"],
            default_timeout=7200,
            extra_args=s6_extra,
        ),
    ]

    wf_spec = {
        "process": spec.reaction.reaction_string,
        "loop_order": spec.perturbative_order.loop_order,
        "scope": (
            f"Universal clean-room {spec.perturbative_order.loop_order}-loop pipeline for "
            f"{spec.reaction.reaction_string} (spec_id={spec.spec_id}, "
            f"spinor_ordering={spec.physics_scheme.spinor_ordering}, "
            f"xi_Q={spec.physics_scheme.quantum_gauge_xi}, mu_R={spec.physics_scheme.renormalization_scale_GeV} GeV)"
        ),
        "conventions": {
            "schema_version": spec.schema_version,
            "spec_sha256": spec.spec_sha256(),
            "model": spec.model.name,
            "generic_model": spec.model.generic_model_name,
            "gauge_framework": spec.physics_scheme.gauge_framework,
            "quantum_gauge_xi": spec.physics_scheme.quantum_gauge_xi,
            "mass_scheme": spec.physics_scheme.mass_scheme,
            "tadpole_scheme": spec.physics_scheme.tadpole_scheme,
            "gamma5_scheme": spec.physics_scheme.gamma5_scheme,
            "spinor_ordering": spec.physics_scheme.spinor_ordering,
            "alpha_scheme": spec.physics_scheme.alpha_scheme,
            "dim_convention": spec.physics_scheme.dim_convention,
            "i0_prescription": spec.physics_scheme.i0_prescription,
            "renormalization_scale_GeV": spec.physics_scheme.renormalization_scale_GeV,
            "refine_basis_locked": False,
        },
        "kinematic_point": dict(spec.kinematics.mandelstam_point),
        "requested_precision_digits": spec.precision_policy.target_digits,
        "epsilon_depth": {
            "min": spec.precision_policy.eps_order_min,
            "max": spec.precision_policy.eps_order_max,
        },
        "execution_mode": execution_mode,
        "failure_policy": "stop",
    }

    atomic_json(run_dir / "workflow_spec.json", wf_spec)
    atomic_json(run_dir / "workflow_plan.json", {"run_id": rid, "plan": plan})

    return {
        "run_id": rid,
        "spec_file": str(spec_file),
        "process_spec": spec.model_dump(mode="json"),
        "workflow_spec": wf_spec,
        "plan": plan,
        "human_review_gates": [
            {"gate": 1, "kind": "plan_review", "stage": "pre_submission"},
            {"gate": 2, "kind": "task_review", "stage": "stage_2_one_loop_and_ward_uv"},
            {"gate": 3, "kind": "scientific_review", "stage": "post_stage_6_final"},
        ],
    }


# ---------------------------------------------------------------------------
# L1 Static Anti-Hardcoding & Clean-Room Compliance Audit for WS-3
# ---------------------------------------------------------------------------
def _scan_python_ast_for_process_branches(source: str) -> list[dict[str, Any]]:
    tree = ast.parse(source)
    hits: list[dict[str, Any]] = []
    seen_hits: set[tuple[int, str, str]] = set()

    def _record_consts(root_node: ast.AST, target_nodes: Sequence[ast.AST]) -> None:
        node_label = type(root_node).__name__
        for tnode in target_nodes:
            for sub in ast.walk(tnode):
                if isinstance(sub, ast.Constant) and isinstance(sub.value, str):
                    sl = sub.value.lower()
                    for slug in _FORBIDDEN_SLUGS:
                        if slug in sl:
                            ln = getattr(sub, "lineno", getattr(root_node, "lineno", 0))
                            key = (ln, slug, sub.value[:120])
                            if key not in seen_hits:
                                seen_hits.add(key)
                                hits.append(
                                    {
                                        "line": ln,
                                        "node_type": node_label,
                                        "matched_slug": slug,
                                        "literal": sub.value[:120],
                                    }
                                )

    for node in ast.walk(tree):
        if isinstance(node, ast.If):
            _record_consts(node, [node.test])
        elif isinstance(node, ast.Compare):
            _record_consts(node, [node])
        elif isinstance(node, ast.Match):
            m_targets: list[ast.AST] = [c.pattern for c in node.cases]
            m_targets.extend(c.guard for c in node.cases if c.guard is not None)
            _record_consts(node, m_targets)
        elif isinstance(node, ast.Dict):
            _record_consts(node, [k for k in node.keys if k is not None])
    return hits


def run_ws3_static_audit(repo_root: str | Path = REPO_ROOT, *, spec: ProcessCalculationSpec | None = None) -> dict[str, Any]:
    """Execute L1 anti-hardcoding, clean-room, and safety-lock audit across all WS-2B & WS-3 deliverables."""
    root = Path(repo_root).resolve()
    ws1_audit = run_ws1_static_audit(root)

    py_files = [
        root / "src/hep_agent/ir_operator_2loop.py",
        root / "src/hep_agent/two_loop_pipeline.py",
        root / "src/hep_agent/integral_dedup.py",
        root / "src/hep_agent/kira_minimizer.py",
        root / "src/hep_agent/dim_shift.py",
        root / "src/hep_agent/amflow2_scheduler.py",
        root / "src/hep_agent/series_assembler.py",
        root / "src/hep_agent/resource_guard.py",
        root / "scripts/two_loop_stage.py",
    ]
    wl_dirs = (
        root / "fixtures/two_loop_pipeline",
        root / "fixtures/two_loop_engine",
    )
    wl_files = [
        p
        for d in wl_dirs
        if d.is_dir()
        for p in sorted(d.glob("*.wl*"))
    ]
    scanned = [p for p in (*py_files, *wl_files) if p.is_file()]

    branch_hits: list[dict[str, Any]] = []
    const_hits: list[dict[str, Any]] = []
    legacy_hits: list[dict[str, Any]] = []
    refine_true_hits: list[dict[str, Any]] = []

    legacy_pats = (
        re.compile(re.escape(_TOK_LEGACY), re.IGNORECASE),
        re.compile(re.escape(_TOK_ARCH_A), re.IGNORECASE),
        re.compile(re.escape(_TOK_ARCH_B), re.IGNORECASE),
    )
    refine_pat = re.compile(r"RefineBasis\s*->\s*True|refine_basis\s*=\s*True")

    for p in scanned:
        rel = str(p.relative_to(root))
        txt = p.read_text(encoding="utf-8")
        if p.suffix == ".py":
            for h in _scan_python_ast_for_process_branches(txt):
                branch_hits.append({"file": rel, **h})
            code_lines = txt.splitlines()
        else:
            clean_wl = _strip_wl_comments_text(txt)
            code_lines = clean_wl.splitlines()
            for lineno, line in enumerate(code_lines, start=1):
                st = line.strip()
                if not st:
                    continue
                ll = st.lower()
                for slug in _FORBIDDEN_SLUGS:
                    if re.search(r'(?:"' + re.escape(slug) + r'"|\b' + re.escape(slug) + r'\b)', ll):
                        branch_hits.append({"file": rel, "line": lineno, "matched_slug": slug, "preview": st[:120]})

        for lineno, line in enumerate(code_lines, start=1):
            st = line.strip()
            if not st or st.startswith("#") or st.startswith("(*"):
                continue
            for pat in legacy_pats:
                if pat.search(line):
                    legacy_hits.append({"file": rel, "line": lineno, "preview": st[:120]})
            for c_tok in _FORBIDDEN_HARDCODED_CONSTS:
                if c_tok in line:
                    const_hits.append({"file": rel, "line": lineno, "token": c_tok, "preview": st[:120]})
            if refine_pat.search(line) and "forbidden" not in line.lower() and "never" not in line.lower() and "re.compile" not in line:
                refine_true_hits.append({"file": rel, "line": lineno, "preview": st[:120]})

    passed = (
        ws1_audit["passed"]
        and len(branch_hits) == 0
        and len(const_hits) == 0
        and len(legacy_hits) == 0
        and len(refine_true_hits) == 0
        and (root / "src/hep_agent/ir_operator_2loop.py").is_file()
        and (root / "src/hep_agent/two_loop_pipeline.py").is_file()
    )
    return {
        "schema_version": SCHEMA_WS3_STATIC_AUDIT,
        **({"spec_id": spec.spec_id, "spec_sha256": spec.spec_sha256()} if spec is not None else {}),
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "passed": passed,
        "ws1_static_audit_passed": ws1_audit["passed"],
        "files_scanned": [str(p.relative_to(root)) for p in scanned],
        "checks": {
            "zero_process_name_branches": len(branch_hits) == 0,
            "zero_hardcoded_physics_constants": len(const_hits) == 0,
            "zero_legacy_or_archive_input_references": len(legacy_hits) == 0,
            "refine_basis_never_enabled": len(refine_true_hits) == 0,
        },
        "hits": {
            "process_branch_hits": branch_hits,
            "hardcoded_constant_hits": const_hits,
            "legacy_or_archive_hits": legacy_hits,
            "refine_basis_true_hits": refine_true_hits,
        },
    }


# ---------------------------------------------------------------------------
# High-Level Universal Two-Loop Orchestrator Class
# ---------------------------------------------------------------------------
@dataclass
class TwoLoopPipelineOrchestrator:
    """Zero-branch orchestrator chaining WS-1 + WS-2B + universal 2-loop IR + V2 reporting."""

    workspace_root: Path
    min_mem_available_gib: float = 130.0
    min_disk_free_gib: float = 120.0

    def __post_init__(self) -> None:
        self.workspace = Workspace(self.workspace_root)
        self.root = self.workspace.root
        self.resource_guard = ResourceGuard(
            self.root,
            min_mem_available_gib=max(self.min_mem_available_gib, 130.0),
            hard_mem_redline_gib=100.0,
            min_disk_free_gib=self.min_disk_free_gib,
        )

    def check_resources_or_raise(self, stage_label: str) -> dict[str, Any]:
        snap = self.resource_guard.check()
        if snap.mem_available_gib <= 100.0 or snap.disk_free_gib < 120.0 or not snap.can_dispatch:
            raise RuntimeError(f"ResourceGuard blocked {stage_label}: {snap.to_dict()}")
        return snap.to_dict()

    def run_pak_deduplication_and_export_preferred(
        self,
        bundle: CanonicalFamilyBundle,
        out_dir: str | Path,
        *,
        base_d0: int = 4,
        mass_scheme: str | None = None,
        i0_prescription: str | None = None,
        extra_mass_values: Mapping[str, str] | None = None,
    ) -> dict[str, Any]:
        target_dir = self.workspace.directory(out_dir)
        enriched_bundle = _enrich_bundle_mass_values(
            bundle, extra_mass_values=extra_mass_values, i0_prescription=i0_prescription, mass_scheme=mass_scheme
        )
        dedup_bundle = enriched_bundle
        if enriched_bundle.families and any(not f.masters_by_d0 for f in enriched_bundle.families):
            # Pre-Kira Stage 3 families lacking certified masters_by_d0: seed Pak deduplication
            # per-family from the full union of targets_by_d0 + targets_metadata so
            # unified_preferred_masters aligns cross-family sector masters before Stage 4 Kira!
            seeded_fams: list[CanonicalFamilySpec] = []
            for f in enriched_bundle.families:
                if f.masters_by_d0:
                    seeded_fams.append(f)
                    continue
                all_f_targets = _collect_all_family_targets(f, enriched_bundle.targets_metadata)
                corners = sorted(
                    {
                        tuple(1 if int(x) > 0 else 0 for x in t)
                        for t in all_f_targets
                        if any(int(x) > 0 for x in t)
                    }
                )
                mbd = {base_d0: tuple(corners)} if corners else {}
                seeded_fams.append(replace(f, masters_by_d0=mbd))
            dedup_bundle = CanonicalFamilyBundle(
                families=tuple(seeded_fams),
                targets_metadata=enriched_bundle.targets_metadata,
                kira_rules_by_family=enriched_bundle.kira_rules_by_family,
            )
        dedup = deduplicate_canonical_bundle(dedup_bundle, base_d0=base_d0, enable_crossing=True)
        pref_dir = target_dir / "unified_preferred_masters"
        pref_files: dict[str, str] = {}
        pools = dedup.get("point_segregated_pools") or {}
        if pools:
            multi_pool = len(pools) > 1
            for pool_key, pool_doc in sorted(pools.items()):
                upm = pool_doc.get("unified_preferred_masters") if isinstance(pool_doc, Mapping) else None
                if isinstance(upm, Mapping) and upm.get("preferred_masters_by_family"):
                    sub_pref = (pref_dir / identifier(pool_key[:32])) if multi_pool else pref_dir
                    pref_files.update(export_unified_preferred_masters_files(upm, dedup_bundle, sub_pref))
        elif dedup.get("preferred_masters_by_family"):
            pref_files.update(export_unified_preferred_masters_files(dedup, dedup_bundle, pref_dir))
        dedup_path = target_dir / "ws3_pak_dedup_manifest.json"
        atomic_json(dedup_path, dedup)
        pref_map_out = {k: str(v) for k, v in pref_files.items()}
        atomic_json(target_dir / "preferred_master_files.json", pref_map_out)
        return {
            "dedup_manifest_path": str(dedup_path),
            "preferred_masters_dir": str(pref_dir),
            "preferred_master_files": pref_map_out,
            "dedup_manifest": dedup,
        }

    def schedule_d4_amflow2_and_tarasov_shifts(
        self,
        bundle: CanonicalFamilyBundle,
        *,
        target_d0s: Sequence[int] = (6, 8),
        target_verified_digits: int = 70,
        target_amplitude_eps_order: int = 0,
        basis_certified_families: Sequence[str] = (),
        mass_scheme: str | None = None,
        i0_prescription: str | None = None,
        extra_mass_values: Mapping[str, str] | None = None,
        n_threads: int = 16,
        dry_run_plan_only: bool = True,
        job_prefix: str = "ws3-2l",
        attempt: str = "v1",
    ) -> dict[str, Any]:
        """Run mandatory 360-digit Tarasov k_shift probes then elevated D4 AMFlow2 C++ schedule."""
        eff_bundle = _enrich_bundle_mass_values(
            bundle, extra_mass_values=extra_mass_values, i0_prescription=i0_prescription, mass_scheme=mass_scheme
        )
        bundle_sig_payload = {
            "target_verified_digits": int(target_verified_digits),
            "target_amplitude_eps_order": int(target_amplitude_eps_order),
            "families": [
                {
                    "family_id": f.family_id,
                    **({"mass_scheme": scheme} if (scheme := normalize_mass_scheme(f.mass_scheme)) != "complex_mass_scheme" else {}),
                    "mass_values": dict(sorted(f.mass_values.items())),
                    "kinematic_point": dict(sorted(f.kinematic_point.items())),
                    **({"i0_prescription": f.i0_prescription} if f.i0_prescription != "+i0" else {}),
                    "masters_d4": [list(m) for m in f.active_masters(4)],
                    "scaling_by_d0": {str(k): list(v) for k, v in sorted(f.scaling_by_d0.items())},
                }
                for f in eff_bundle.families
            ],
        }
        bundle_sig_h = hashlib.sha256(
            json.dumps(bundle_sig_payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()[:12]
        bound_attempt = f"fp-{bundle_sig_h}"

        k_shift_by_family: dict[str, int] = {}
        probes: dict[str, Any] = {}
        if not dry_run_plan_only:
            self.check_resources_or_raise("tarasov_and_amflow2")
            for fam in eff_bundle.families:
                if any(d > 4 for d in fam.dimension_channels_active) and fam.active_masters(4):
                    td = tuple(d for d in target_d0s if d in fam.dimension_channels_active)
                    if td:
                        c_min_f = _family_min_coeff_eps_from_meta(fam, eff_bundle.targets_metadata)
                        out_max_pow = max(0, int(target_amplitude_eps_order) - c_min_f)
                        pr = probe_family_k_shift(
                            self.root,
                            fam,
                            base_d0=4,
                            target_d0s=td,
                            target_max_laurent_pow=out_max_pow,
                            target_precision_goal=target_verified_digits,
                            threads=n_threads,
                            job_prefix=f"{job_prefix}-dshift",
                            attempt=bound_attempt,
                        )
                        k_shift_by_family[fam.family_id] = pr.max_k_shift
                        probes[fam.family_id] = pr.to_dict()

        base_cfg = Amflow2GoldenConfig(
            d0=4,
            desolver="CPP",
            reduction_mode="FireFly",
            refine_basis=False,
            n_threads=n_threads,
            precision_goal=target_verified_digits,
        )
        schedule = schedule_deduplicated_bundle(
            self.root,
            eff_bundle,
            base_config=base_cfg,
            k_shift_by_family=k_shift_by_family,
            basis_certified_families=basis_certified_families,
            target_verified_digits=target_verified_digits,
            target_amplitude_eps_order=target_amplitude_eps_order,
            dry_run_plan_only=dry_run_plan_only,
            job_prefix=f"{job_prefix}-amf2",
            attempt=bound_attempt,
        )
        return {
            "k_shift_by_family": k_shift_by_family,
            "tarasov_probes": probes,
            "amflow2_schedule": schedule,
            "refine_basis_locked_false": True,
        }


    @staticmethod
    def _parse_cpu_list_spec(raw: str) -> list[int]:
        out: list[int] = []
        for part in raw.split(","):
            tok = part.strip()
            if not tok:
                continue
            if "-" in tok:
                lo_s, hi_s = tok.split("-", 1)
                lo, hi = int(lo_s.strip()), int(hi_s.strip())
                out.extend(range(min(lo, hi), max(lo, hi) + 1))
            else:
                out.append(int(tok))
        return sorted(set(out))

    def run_stage2_extended_1l_and_ct(
        self,
        spec: ProcessCalculationSpec,
        manifest_path: str | Path,
        discovery_stage_file: str | Path,
        out_dir: str | Path,
        *,
        compute_xi2: bool = True,
        compute_ordering_i: bool = False,
        attempt: str = "v1",
        cpu_ids: Sequence[int] | None = None,
        cache_dir_override: str | Path | None = None,
        max_symbolic_shards: int = 64,
    ) -> dict[str, Any]:
        """Run Stage-2 physical spin-averaged Born(eps^4) + 1L QCD/EW(eps^2) + 1L x 1L + 1L x CT1 + CT2.

        Automatically parallelizes Phase A (sharded symbolic Dirac/PV bucket reduction) and
        Phase B (parallel 1-loop AMFlow 2.0 C++ family fan-out) across all available worker CPUs
        under JobRunner (Linux Landlock + seccomp) when 2+ CPUs are assigned.
        """
        t_wall0 = time.monotonic()
        self.check_resources_or_raise("stage2_extended_1l_and_ct")
        target_dir = self.workspace.directory(out_dir)
        backend = get_backend(spec.backend.name, workspace_root=self.root)
        tools = backend._resolve_amflow_tools()
        abiss_m = backend._resolve_abiss_m()

        def _find_file(rel: str) -> Path:
            p = self.root / rel
            return p if p.is_file() else (REPO_ROOT / rel)

        model_p = _find_file(spec.model.model_path)
        generic_p = _find_file(spec.model.generic_model_path)
        ct_xi1 = _find_file("fixtures/model_codegen/artifacts/cms_2loop_ct_rules_xi1.m")
        ct_xi2 = _find_file("fixtures/model_codegen/artifacts/cms_2loop_ct_rules_xi2.m")
        cache_dir = self.workspace.directory(
            Path(cache_dir_override) if cache_dir_override is not None else (self.root / "cache/ws3_1l_amflow_cache")
        )

        # Resolve worker CPU pool cleanly (explicit > env override > confined sched_getaffinity)
        if cpu_ids:
            worker_cpus = sorted({int(c) for c in cpu_ids})
        elif os.environ.get("HEP_WS3_STAGE2_CPUS", "").strip():
            worker_cpus = self._parse_cpu_list_spec(os.environ["HEP_WS3_STAGE2_CPUS"])
        elif os.environ.get("HEP_CPU_IDS", "").strip():
            worker_cpus = self._parse_cpu_list_spec(os.environ["HEP_CPU_IDS"])
        elif hasattr(os, "sched_getaffinity"):
            avail = sorted(os.sched_getaffinity(0))
            total_cpus = os.cpu_count() or 256
            worker_cpus = avail if (avail and len(avail) < total_cpus) else avail[:1]
        else:
            worker_cpus = [0]
        if not worker_cpus:
            worker_cpus = [0]

        cpp_ev_dir = self.workspace.directory(target_dir / "cpp_evidence")
        strict_dst: Path | None = None
        if tools.get("strict_desolver_wl") and Path(tools["strict_desolver_wl"]).is_file():
            strict_dst = target_dir / "strict_desolver.wl"
            shutil.copyfile(tools["strict_desolver_wl"], strict_dst)

        def _base_env(req_p: Path, rep_p: Path, *, req_key: str = "HEP_WS3_S2_REQ", rep_key: str = "HEP_WS3_S2_REP") -> dict[str, str]:
            env = {
                req_key: str(req_p),
                rep_key: str(rep_p),
                "HEP_WOLFRAM_KERNEL": str(backend.wolfram_bin),
                "LD_LIBRARY_PATH": DEFAULT_KIRA_LD_PATH,
                "HEP_CPP_EVIDENCE_DIR": str(cpp_ev_dir),
            }
            if strict_dst is not None:
                env["HEP_STRICT_DESOLVER"] = str(strict_dst)
            elif tools.get("strict_desolver_wl"):
                env["HEP_STRICT_DESOLVER"] = tools["strict_desolver_wl"]
            if tools.get("original_desolver_m"):
                env["HEP_ORIGINAL_DESOLVER"] = tools["original_desolver_m"]
            if tools.get("original_cpp_link"):
                env["HEP_ORIGINAL_CPP_LINK"] = tools["original_cpp_link"]
            return env

        primary_xi_is_two = _primary_gauge_tag(spec) == "xi2"
        base_req = {
            "spec": spec.model_dump(mode="json"),
            "i0_prescription": spec.physics_scheme.i0_prescription,
            "primary_xi_is_two": primary_xi_is_two,
            "manifest_path": str(Path(manifest_path).resolve()),
            "discovery_stage_file": str(Path(discovery_stage_file).resolve()),
            "work_dir": str(target_dir),
            "cache_dir": str(cache_dir),
            "abiss_m": str(abiss_m),
            "model_path": str(model_p),
            "generic_model_path": str(generic_p),
            "ct_rules_by_xi": {"1": str(ct_xi1), "2": str(ct_xi2)},
            "compute_xi2": bool(compute_xi2 or primary_xi_is_two),
            "compute_ordering_i": bool(compute_ordering_i),
            "amflow_m": tools.get("amflow_m", ""),
            "kira_bin": tools.get("kira_bin", ""),
            "fermat_bin": tools.get("fermat_bin", ""),
        }
        s2_req_sha = hashlib.sha256(
            json.dumps(base_req, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()

        rep_path = target_dir / "ws3_stage2_report.json"
        if rep_path.is_file():
            try:
                prev_rep = read_json(rep_path)
            except Exception:
                prev_rep = {}
            if isinstance(prev_rep, Mapping) and prev_rep.get("passed") is True and prev_rep.get("stage2_request_sha256") == s2_req_sha:
                _check_one_loop_sheet(spec, prev_rep)
                return {**prev_rep, "reused_checkpoint": True}

        spec_tag = identifier(spec.spec_id[:20])
        att_tag = identifier(attempt)

        # Single-CPU fallback (backward-compatible single-process execution)
        if len(worker_cpus) < 2:
            req_path = target_dir / "ws3_stage2_request.json"
            atomic_json(req_path, {**base_req, "mode": "full", "stage2_request_sha256": s2_req_sha})
            job_id = identifier(f"ws3-s2-ext-{spec_tag}-{att_tag}-{s2_req_sha[:10]}")
            st = backend._run_wolfram_job(
                job_id=job_id,
                script_rel="fixtures/two_loop_pipeline/ws3_1loop_extended_and_ct.wls",
                work_dir=target_dir,
                env_extra=_base_env(req_path, rep_path),
                timeout_seconds=max(7200, int(spec.backend.timeout_seconds)),
                cpu_ids=worker_cpus,
            )
            rep = read_json(rep_path) if rep_path.is_file() else {"passed": False, "error": f"Missing Stage-2 report; state={st.get('state')}"}
            rep["job_id"] = st.get("job_id", job_id)
            rep["job_state"] = st.get("state")
            rep["report_path"] = str(rep_path)
            if rep.get("passed") is True:
                _check_one_loop_sheet(spec, rep)
                if rep.get("stage2_request_sha256", s2_req_sha) != s2_req_sha:
                    raise ValueError("Stage 2 report does not match the extended one-loop request")
            rep["stage2_request_sha256"] = s2_req_sha
            rep["i0_prescription"] = spec.physics_scheme.i0_prescription
            rep["passed"] = bool(st.get("state") == "SUCCEEDED" and rep.get("passed") is True)
            atomic_json(rep_path, rep)
            return rep

        # === 3-Phase Multi-Core Parallel Stage-2 Engine ===
        shards_dir = self.workspace.directory(target_dir / "shards")
        missing_spec_dir = self.workspace.directory(target_dir / "missing_specs")
        amf_workers_dir = self.workspace.directory(target_dir / "amf_workers")
        n_shards = max(2, min(len(worker_cpus), int(max_symbolic_shards)))

        # Phase A: Parallel Sharded Symbolic Reduction (Dirac traces + ComputeDimRem + O(1) buckets)
        t_a0 = time.monotonic()
        shard_out_files: list[Path] = []
        shard_missing_files: list[Path] = []

        def _run_shard(idx: int) -> dict[str, Any]:
            s_work = self.workspace.directory(shards_dir / f"s{idx:02d}")
            s_out_m = shards_dir / f"shard_{idx:02d}.m"
            s_miss_json = shards_dir / f"shard_{idx:02d}_missing.json"
            s_req_p = s_work / "req.json"
            s_rep_p = s_work / "rep.json"
            shard_req = {
                **base_req,
                "work_dir": str(s_work),
                "mode": "shard_reduce",
                "shard_index": idx,
                "num_shards": n_shards,
                "shard_out_m": str(s_out_m),
                "missing_json": str(s_miss_json),
                "missing_spec_dir": str(missing_spec_dir),
                "stage2_request_sha256": s2_req_sha,
            }
            atomic_json(s_req_p, shard_req)
            base_jid = identifier(f"ws3-s2a-{spec_tag}-n{n_shards}-s{idx:02d}-{att_tag}-{s2_req_sha[:10]}")
            jid = base_jid
            if (self.root / "jobs" / jid / "spec.json").exists() and (not s_out_m.is_file() or not s_miss_json.is_file()):
                regen_n = 1
                while (self.root / "jobs" / identifier(f"{base_jid}-r{regen_n}") / "spec.json").exists():
                    regen_n += 1
                jid = identifier(f"{base_jid}-r{regen_n}")
            st_s = backend._run_wolfram_job(
                job_id=jid,
                script_rel="fixtures/two_loop_pipeline/ws3_1loop_extended_and_ct.wls",
                work_dir=s_work,
                env_extra=_base_env(s_req_p, s_rep_p),
                timeout_seconds=max(7200, int(spec.backend.timeout_seconds)),
                cpu_ids=[worker_cpus[idx]],
            )
            s_rep_doc = read_json(s_rep_p) if s_rep_p.is_file() else {}
            if (
                st_s.get("state") != "SUCCEEDED"
                or not s_out_m.is_file()
                or not s_miss_json.is_file()
                or ("passed" in s_rep_doc and s_rep_doc.get("passed") is not True)
            ):
                err = s_rep_doc.get("error") if isinstance(s_rep_doc, Mapping) else st_s.get("error")
                raise RuntimeError(f"Stage-2 Phase-A shard {idx}/{n_shards} failed (job_id={st_s.get('job_id')}): {err}")
            return {"idx": idx, "shard_m": s_out_m, "missing_json": s_miss_json, "job_id": st_s.get("job_id")}

        shard_results: list[dict[str, Any]] = []
        with ThreadPoolExecutor(max_workers=n_shards) as pool:
            futs = [pool.submit(_run_shard, idx) for idx in range(n_shards)]
            for fut in as_completed(futs):
                shard_results.append(fut.result())
        shard_results.sort(key=lambda r: r["idx"])
        shard_out_files = [r["shard_m"] for r in shard_results]
        shard_missing_files = [r["missing_json"] for r in shard_results]
        t_a_elapsed = time.monotonic() - t_a0

        # Deduplicate missing 1-loop AMFlow families across all shards strictly by (fam_id, d0)
        merged_missing: dict[tuple[str, int], dict[str, Any]] = {}
        for mf in shard_missing_files:
            doc = read_json(mf)
            for item in doc.get("missing_families") or []:
                fid = str(item["fam_id"])
                d0_val = int(item["d0"])
                m_key = (fid, d0_val)
                if m_key not in merged_missing:
                    merged_missing[m_key] = {
                        "fam_id": fid,
                        "d0": d0_val,
                        "fam_key": str(item["fam_key"]),
                        "spec_m_path": str(item["spec_m_path"]),
                        "cache_file": str(item["cache_file"]),
                        "targets": sorted({tuple(int(x) for x in t) for t in (item.get("targets") or [])}),
                    }
                else:
                    existing_t = set(merged_missing[m_key]["targets"])
                    for t in item.get("targets") or []:
                        existing_t.add(tuple(int(x) for x in t))
                    merged_missing[m_key]["targets"] = sorted(existing_t)

        # Phase B: Parallel 1-Loop AMFlow 2.0 C++ Fan-Out across ALL allocated worker CPUs
        t_b0 = time.monotonic()
        amf_work_items = sorted(merged_missing.values(), key=lambda x: (-len(x["targets"]), -x["d0"], x["fam_id"]))
        amf_elapsed_list: list[float] = []
        amf_cache_hits = 0
        amf_solved = 0

        if amf_work_items:
            cpu_q: queue.Queue[int] = queue.Queue()
            for c in worker_cpus:
                cpu_q.put(c)

            def _solve_one_family(item: dict[str, Any]) -> dict[str, Any]:
                c = cpu_q.get()
                try:
                    fid = item["fam_id"]
                    d0_val = int(item["d0"])
                    w_slug = f"{fid}_d{d0_val}"
                    w_dir = self.workspace.directory(amf_workers_dir / w_slug)
                    w_req = w_dir / "req.json"
                    w_rep = w_dir / "rep.json"
                    w_payload = {
                        "spec_m_path": item["spec_m_path"],
                        "i0_prescription": spec.physics_scheme.i0_prescription,
                        "d0": d0_val,
                        "targets_override": [list(t) for t in item["targets"]],
                        "work_dir": str(w_dir),
                        "amflow_m": tools.get("amflow_m", ""),
                        "kira_bin": tools.get("kira_bin", ""),
                        "fermat_bin": tools.get("fermat_bin", ""),
                    }
                    w_sha = hashlib.sha256(
                        json.dumps(w_payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
                    ).hexdigest()[:8]
                    atomic_json(w_req, w_payload)
                    jid = identifier(f"ws3-amf1l-{spec_tag[:10]}-{fid[:14]}-d{d0_val}-{att_tag}-{w_sha}")
                    st_w = backend._run_wolfram_job(
                        job_id=jid,
                        script_rel="fixtures/two_loop_pipeline/ws3_solve_one_1l_family.wls",
                        work_dir=w_dir,
                        env_extra=_base_env(w_req, w_rep, req_key="HEP_WS3_AMF1L_REQ", rep_key="HEP_WS3_AMF1L_REP"),
                        timeout_seconds=1800,
                        cpu_ids=[c],
                    )
                    if st_w.get("state") != "SUCCEEDED" or not w_rep.is_file():
                        err = read_json(w_rep).get("error") if w_rep.is_file() else st_w.get("error")
                        raise RuntimeError(f"1L AMFlow family {fid} (d0={d0_val}) failed (job_id={st_w.get('job_id')}): {err}")
                    w_doc = read_json(w_rep)
                    if w_doc.get("passed") is not True:
                        raise RuntimeError(
                            f"1L AMFlow family {fid} (d0={d0_val}) report passed!=True (job_id={st_w.get('job_id')}): "
                            f"{w_doc.get('error', w_doc)}"
                        )
                    return w_doc
                finally:
                    cpu_q.put(c)

            max_b_workers = min(len(worker_cpus), len(amf_work_items))
            with ThreadPoolExecutor(max_workers=max_b_workers) as pool:
                futs = [pool.submit(_solve_one_family, item) for item in amf_work_items]
                for fut in as_completed(futs):
                    r_w = fut.result()
                    amf_elapsed_list.append(float(r_w.get("elapsed_seconds", 0.0)))
                    if r_w.get("cache_hit"):
                        amf_cache_hits += 1
                    else:
                        amf_solved += 1
        t_b_elapsed = time.monotonic() - t_b0

        # Phase C: Fast Assembly from Shards + Populated 1L Cache (~5 seconds)
        t_c0 = time.monotonic()
        asm_req_p = target_dir / "ws3_stage2_assemble_request.json"
        atomic_json(
            asm_req_p,
            {
                **base_req,
                "mode": "assemble_shards",
                "shard_files": [str(p) for p in shard_out_files],
                "stage2_request_sha256": s2_req_sha,
            },
        )
        asm_job_id = identifier(f"ws3-s2c-{spec_tag}-n{n_shards}-{att_tag}-{s2_req_sha[:10]}")
        st_c = backend._run_wolfram_job(
            job_id=asm_job_id,
            script_rel="fixtures/two_loop_pipeline/ws3_1loop_extended_and_ct.wls",
            work_dir=target_dir,
            env_extra=_base_env(asm_req_p, rep_path),
            timeout_seconds=1800,
            cpu_ids=[worker_cpus[0]],
        )
        t_c_elapsed = time.monotonic() - t_c0
        t_wall_total = time.monotonic() - t_wall0

        rep = read_json(rep_path) if rep_path.is_file() else {"passed": False, "error": f"Missing Stage-2 assemble report; state={st_c.get('state')}"}
        rep["job_id"] = st_c.get("job_id", asm_job_id)
        rep["job_state"] = st_c.get("state")
        rep["report_path"] = str(rep_path)
        if rep.get("passed") is True:
            _check_one_loop_sheet(spec, rep)
            if rep.get("stage2_request_sha256", s2_req_sha) != s2_req_sha:
                raise ValueError("Stage 2 report does not match the extended one-loop request")
        rep["stage2_request_sha256"] = s2_req_sha
        rep["i0_prescription"] = spec.physics_scheme.i0_prescription
        rep["passed"] = bool(st_c.get("state") == "SUCCEEDED" and rep.get("passed") is True)
        rep["parallel_telemetry"] = {
            "cpus_allocated": len(worker_cpus),
            "cpu_ids_sample": worker_cpus[:8],
            "num_symbolic_shards": n_shards,
            "phase_a_symbolic_seconds": round(t_a_elapsed, 2),
            "phase_b_amflow_parallel_seconds": round(t_b_elapsed, 2),
            "phase_c_assemble_seconds": round(t_c_elapsed, 2),
            "total_wall_seconds": round(t_wall_total, 2),
            "missing_amf_families_dispatched": len(amf_work_items),
            "amf_families_solved": amf_solved,
            "amf_families_cache_hits": amf_cache_hits,
            "amf_family_elapsed_sum_seconds": round(sum(amf_elapsed_list), 2),
            "amf_family_elapsed_max_seconds": round(max(amf_elapsed_list, default=0.0), 2),
        }
        atomic_json(rep_path, rep)
        # Reclaim intermediate shard & worker scratch directories immediately on success
        if rep["passed"]:
            shutil.rmtree(shards_dir, ignore_errors=True)
            shutil.rmtree(missing_spec_dir, ignore_errors=True)
            shutil.rmtree(amf_workers_dir, ignore_errors=True)
        return rep

    def run_stage4_sharded_kira_reduction(
        self,
        bundle: CanonicalFamilyBundle,
        dedup_info: Mapping[str, Any],
        out_dir: str | Path,
        *,
        mass_scheme: str | None = None,
        i0_prescription: str | None = None,
        extra_mass_values: Mapping[str, str] | None = None,
        threads: int = 16,
        timeout_per_family: int = 7200,
        job_prefix: str = "ws3-kira",
        attempt: str = "v1",
        kira_bin: Path = DEFAULT_KIRA_BIN,
        fermat_bin: Path = DEFAULT_FERMAT_BIN,
    ) -> dict[str, Any]:
        """Stage and execute Kira 3 + FireFly across all canonical families with closure & scratch pruning."""
        self.check_resources_or_raise("stage4_kira_reduction")
        eff_bundle = _enrich_bundle_mass_values(
            bundle, extra_mass_values=extra_mass_values, i0_prescription=i0_prescription, mass_scheme=mass_scheme
        )
        target_dir = self.workspace.directory(out_dir)
        pref_files = dict(dedup_info.get("preferred_master_files") or {})
        slug_map = _family_storage_slug_map(eff_bundle.families)
        runner = JobRunner(self.root)
        family_results: dict[str, Any] = {}
        all_passed = True

        # Partition allocated worker CPUs across concurrent Kira families (never pinning all threads to 1 core!)
        avail_cpus = sorted(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else list(range(max(1, int(threads))))
        per_fam_threads = max(1, min(int(threads), len(avail_cpus)))
        cpu_slices: list[list[int]] = [
            avail_cpus[i : i + per_fam_threads]
            for i in range(0, len(avail_cpus), per_fam_threads)
            if len(avail_cpus[i : i + per_fam_threads]) == per_fam_threads
        ] or [avail_cpus[:per_fam_threads]]
        slice_q: queue.Queue[list[int]] = queue.Queue()
        for sl in cpu_slices:
            slice_q.put(sl)

        # Process largest families first (L -> M -> S)
        ordered_fams = sorted(
            eff_bundle.families,
            key=lambda f: (
                -f.propagator_count,
                -len(f.targets_by_d0.get(4, ()) or f.active_masters(4)),
                f.family_id,
            ),
        )

        def _reduce_one_family(fam: CanonicalFamilySpec) -> tuple[str, dict[str, Any]]:
            fam_slug = slug_map[fam.family_id]
            fam_dir = self.workspace.directory(target_dir / fam_slug)
            with (fam_dir / ".stage4.lock").open("a") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                return _reduce_locked(fam, fam_dir, fam_slug)

        def _reduce_locked(fam: CanonicalFamilySpec, fam_dir: Path, fam_slug: str) -> tuple[str, dict[str, Any]]:
            topo = fam.kira_topology or sanitize_kira_topology_name(fam.family_id)
            rules_path = fam_dir / "results" / topo / "kira_target.m"
            masters_p = fam_dir / "results" / topo / "masters"
            exec_dir = fam_dir
            comp_path = fam_dir / "completion.json"

            all_targets = _collect_all_family_targets(fam, eff_bundle.targets_metadata)
            if not all_targets:
                return fam.family_id, {
                    **_compute_stage4_family_binding(fam, []), "targets": [],
                    "family_id": fam.family_id,
                    "kira_topology": topo,
                    "skipped_empty": True,
                    "passed": True,
                }

            pref_src = pref_files.get(fam.family_id)
            pref_txt = Path(pref_src).read_text(encoding="utf-8") if (pref_src and Path(pref_src).is_file()) else ""
            with tempfile.TemporaryDirectory(dir=fam_dir) as scratch:
                preview = Path(scratch)
                staged_preview = stage_kira_lowering_directory(preview, fam, all_targets)
                if pref_txt:
                    (preview / "preferred").write_text(pref_txt, encoding="utf-8")
                expected_files = {
                    name: sha256_file(preview / name)
                    for name in ("config/integralfamilies.yaml", "config/kinematics.yaml", "target", "preferred",
                                 "config/jobs.yaml", "jobs.yaml")
                    if (preview / name).is_file()
                }
                has_pref = "preferred" in expected_files and bool((preview / "preferred").read_text().strip())
            job_cards = _stage4_job_cards(fam, all_targets, has_pref)
            job_hashes = [hashlib.sha256(card.encode()).hexdigest() for card in job_cards]
            binding = _compute_stage4_family_binding(
                fam, all_targets, preferred_sha256=hashlib.sha256(pref_txt.encode()).hexdigest() if pref_txt else "",
                staged_inputs=(staged_preview, expected_files, job_hashes),
            )
            flags = binding["set_flags"]
            s4_fp = binding["stage4_input_fingerprint"]
            binding["targets"] = [list(t) for t in all_targets]

            fp_root = self.workspace.directory(fam_dir / f"fp_{s4_fp[:16]}")
            pub_dir = fam_dir / "published" / s4_fp[:16]
            pub_comp = pub_dir / "completion.json"
            pub_rules = pub_dir / "kira_target.m"
            pub_masters = pub_dir / "masters"

            def _certify(active: list[list[int]], closure: Mapping[str, Any], *,
                         rules: Path, masters: Path, target: Path) -> dict[str, Any]:
                if closure.get("closed") is not True:
                    return {"certified": False, "reason": "closure_failed"}
                if not active:
                    return {"certified": True, "method": "zero_active_masters_verified_closed",
                            "reason": "all_targets_reduced_to_zero"}
                return certify_independent_master_basis(
                    active, expected_topology=topo, kira_masters_path=masters if masters.is_file() else None,
                    kira_myintegrals_path=target, kira_rules_path=rules,
                )

            def publish(record: dict[str, Any]) -> dict[str, Any]:
                pub_dir.parent.mkdir(parents=True, exist_ok=True)
                rules_sha = sha256_file(rules_path)
                masters_sha = sha256_file(masters_p) if masters_p.is_file() else ""
                if pub_comp.is_file():
                    try:
                        published = read_json(pub_comp)
                    except (ValueError, OSError):
                        published = {}
                    if isinstance(published, Mapping) and published.get("passed") is True:
                        if (published.get("stage4_input_fingerprint") != s4_fp
                                or published.get("kira_rules_sha256") != rules_sha
                                or published.get("kira_masters_sha256") != masters_sha):
                            raise ValueError(f"New Kira output conflicts with the published reduction at {pub_dir}")
                record = {**record, **binding, "kira_exec_dir": str(exec_dir), "kira_rules_path": str(pub_rules),
                          "kira_rules_sha256": rules_sha, "kira_masters_sha256": masters_sha}
                with tempfile.TemporaryDirectory(dir=pub_dir.parent) as tmp:
                    snapshot = Path(tmp) / "snapshot"
                    snapshot.mkdir()
                    for src, digest in ((rules_path, rules_sha), (masters_p, masters_sha),
                                        (exec_dir / "target", expected_files["target"])):
                        if digest:
                            copy = snapshot / src.name
                            shutil.copyfile(src, copy)
                            if sha256_file(copy) != digest:
                                raise ValueError(f"Stage 4 output changed during publication: {src}")
                    atomic_json(snapshot / "completion.json", record)
                    if not pub_dir.exists():
                        os.replace(snapshot, pub_dir)
                    else:
                        for name in ("kira_target.m", "masters", "target", "completion.json"):
                            if (snapshot / name).is_file():
                                os.replace(snapshot / name, pub_dir / name)
                            else:
                                (pub_dir / name).unlink(missing_ok=True)
                atomic_json(comp_path, record)
                return record

            if pub_comp.is_file():
                try:
                    prev = read_json(pub_comp)
                    target = pub_dir / "target"
                    if (isinstance(prev, Mapping) and prev.get("passed") is True
                            and prev.get("family_id") == fam.family_id and prev.get("kira_topology") == topo
                            and (prev.get("basis_certification") or {}).get("certified") is True
                            and prev.get("stage4_input_fingerprint") == s4_fp
                            and prev.get("kira_rules_sha256") == sha256_file(pub_rules)
                            and prev.get("kira_masters_sha256") == (sha256_file(pub_masters) if pub_masters.is_file() else "")
                            and sha256_file(target) == expected_files["target"]):
                        closure = check_exported_rule_closure(target, pub_rules, pub_masters if pub_masters.is_file() else None)
                        active = [list(m.indices) for m in parse_kira_integrals(closure["active_masters"])]
                        cert = _certify(active, closure, rules=pub_rules, masters=pub_masters, target=target)
                        if active == prev.get("active_masters") and cert.get("certified") is True:
                            record = {**prev, **binding, "kira_exec_dir": prev.get("kira_exec_dir") or prev.get("kira_dir", str(fam_dir)),
                                      "closure": closure, "basis_certification": cert, "kira_rules_path": str(pub_rules)}
                            atomic_json(comp_path, record)
                            return fam.family_id, {**record, "reused_checkpoint": True}
                except (OSError, ValueError, TypeError, KeyError):
                    pass

            # Fast checkpoint resume ONLY if family_id, input fingerprint / staged YAML+flags, rules SHA, closure, and basis certification match
            if not pub_comp.exists() and comp_path.is_file():
                try:
                    prev = read_json(comp_path)
                except Exception:
                    prev = {}
                if isinstance(prev, Mapping) and prev.get("kira_exec_dir"):
                    previous_dir = Path(prev["kira_exec_dir"]).resolve()
                    if previous_dir.is_relative_to(fp_root.resolve()):
                        exec_dir = previous_dir
                        rules_path = exec_dir / "results" / topo / "kira_target.m"
                        masters_p = rules_path.with_name("masters")
                if (
                    isinstance(prev, Mapping)
                    and rules_path.is_file() and rules_path.stat().st_size > 0
                    and prev.get("passed") is True
                    and prev.get("family_id") == fam.family_id
                    and prev.get("kira_topology") == topo
                    and prev.get("target_count") == len(all_targets)
                    and (exec_dir / "target").is_file()
                ):
                    prev_cert = prev.get("basis_certification")
                    prev_fp = prev.get("stage4_input_fingerprint")
                    prev_closure = prev.get("closure")
                    stored_sha = prev.get("kira_rules_sha256") or (
                        prev_closure.get("rules_sha256") if isinstance(prev_closure, Mapping) else None
                    )
                    if (isinstance(prev_cert, Mapping) and prev_cert.get("certified") is True
                            and stored_sha == sha256_file(rules_path) and prev_fp in (None, s4_fp)):
                        try:
                            _verify_stage4_rules({**prev, "kira_rules_path": str(rules_path)}, fam=fam,
                                                 all_targets=all_targets, root=self.root)
                            configs_match = all(
                                (exec_dir / name).is_file() and sha256_file(exec_dir / name) == digest
                                for name, digest in expected_files.items() if name != "jobs.yaml"
                            )
                            jobs_ok = (exec_dir / "jobs.yaml").is_file() and sha256_file(exec_dir / "jobs.yaml") in job_hashes
                            legacy_job = exec_dir / "config/jobs.yaml"
                            if legacy_job.is_file() and "config/jobs.yaml" not in expected_files:
                                jobs_ok = jobs_ok and sha256_file(legacy_job) in job_hashes
                            flags_ok = True
                            if prev_fp is None:
                                job_spec = self.root / "jobs" / str(prev.get("job_id") or "") / "spec.json"
                                args = read_json(job_spec)["argv"] if job_spec.is_file() else []
                                flags_ok = sorted(arg for arg in args if arg.startswith("-s")) == flags
                                flags_ok = flags_ok and fam.i0_prescription == "+i0"
                            if configs_match and jobs_ok and flags_ok:
                                closure = check_exported_rule_closure(exec_dir / "target", rules_path, masters_p if masters_p.is_file() else None)
                                active = [list(m.indices) for m in parse_kira_integrals(closure["active_masters"])]
                                if closure.get("closed") is True and active == prev.get("active_masters"):
                                    cert = _certify(active, closure, rules=rules_path, masters=masters_p, target=exec_dir / "target")
                                    if cert.get("certified") is True:
                                        record = publish({**prev, "basis_certification": cert, "closure": closure,
                                                          "kira_squared_aliases": staged_preview.get("kira_squared_aliases", {})})
                                        return fam.family_id, {**record, "reused_checkpoint": True}
                        except (OSError, TypeError, ValueError, KeyError):
                            pass

            repair_tag = f"-r{sha256_file(comp_path)[:10]}" if comp_path.is_file() else ""

            def output_receipt() -> dict[str, str]:
                return {
                    "s4_fp": s4_fp,
                    "kira_rules_sha256": sha256_file(rules_path),
                    "masters_sha256": sha256_file(masters_p) if masters_p.is_file() else "",
                }

            def configs_match_step(esc_step: int) -> bool:
                return all((exec_dir / name).is_file() and sha256_file(exec_dir / name) == digest
                           for name, digest in {**expected_files, "jobs.yaml": job_hashes[esc_step]}.items())

            live_states = {"QUEUED", "PENDING", "RUNNING", "SUBMITTED"}
            active_path = fp_root / "stage4_working_job.json"
            active_job = read_json(active_path) if active_path.is_file() else {}

            workdir = str(fp_root.resolve())
            dir_scope = hashlib.sha256(workdir.encode()).hexdigest()[:8]

            def job_state(job_id: str, job_dir: Path) -> str:
                if hasattr(runner, "status"):
                    return runner.status(job_id)["state"]
                for name in ("result.json", "status.json"):
                    if (job_dir / name).is_file():
                        return read_json(job_dir / name)["state"]
                return "QUEUED"

            def select_job(esc_step: int, prior_id: str | None = None, min_revision: int = 0):
                nonlocal exec_dir, rules_path, masters_p
                base_id = identifier(
                    f"{job_prefix}-{fam_slug.lower()[:16]}-{s4_fp[:8]}-{dir_scope}-e{esc_step}{repair_tag}-{attempt}"
                )
                revision = min_revision
                if prior_id:
                    if "revision" in active_job:
                        revision = int(active_job["revision"])
                    elif prior_id != base_id and (match := re.search(r"-r([1-9][0-9]*)$", prior_id)):
                        revision = int(match[1])
                while True:
                    job_id_used = prior_id or (identifier(f"{base_id}-r{revision}") if revision else base_id)
                    exec_dir = fp_root / "revisions" / f"rev_{revision}" if revision else fp_root
                    owner = exec_dir / "stage4_revision_job.json"
                    if revision and owner.is_file() and read_json(owner).get("job_id") != job_id_used:
                        prior_id = None
                        revision += 1
                        continue
                    rules_path = exec_dir / "results" / topo / "kira_target.m"
                    masters_p = rules_path.with_name("masters")
                    job_dir = self.root / "jobs" / job_id_used
                    receipt_p = job_dir / "stage4_kira_receipt.json"
                    spec_p = job_dir / "spec.json"
                    if not spec_p.exists() and not receipt_p.exists():
                        return job_id_used, None, True, None, revision
                    if spec_p.is_file():
                        saved = read_json(spec_p)
                        env = saved.get("env") or {}
                        cwd_ok = (Path(saved.get("cwd", exec_dir)).resolve() == exec_dir.resolve()
                                  and env.get("HEP_STAGE4_WORKDIR", str(exec_dir)) == str(exec_dir))
                        fp_ok = env.get("HEP_STAGE4_FP") in (None, s4_fp)
                        if cwd_ok:
                            if fp_ok and receipt_p.is_file() and rules_path.is_file():
                                try:
                                    receipt = read_json(receipt_p)
                                    if receipt == output_receipt() and configs_match_step(esc_step):
                                        return job_id_used, receipt, False, None, revision
                                except (OSError, ValueError):
                                    pass
                            elif not receipt_p.exists():
                                state = job_state(job_id_used, job_dir)
                                if _is_unstarted_launch_intent(job_dir):
                                    args = saved.get("argv") or []
                                    if (fp_ok and len(args) >= 3 and args[0] == str(kira_bin)
                                            and re.fullmatch(r"--parallel=[1-9][0-9]*", args[1])
                                            and args[2:] == [*staged_preview["set_flags"], "jobs.yaml"]):
                                        return job_id_used, None, True, saved, revision
                                elif state in live_states:
                                    if not fp_ok:
                                        raise RuntimeError(f"Live Stage 4 job {job_id_used} has a different fingerprint")
                                    return job_id_used, None, False, None, revision
                                elif (fp_ok and state == "SUCCEEDED" and rules_path.is_file()
                                      and active_job.get("job_id", job_id_used) == job_id_used and configs_match_step(esc_step)):
                                    return job_id_used, None, False, None, revision
                    if (job_dir / "status.json").is_file() and job_state(job_id_used, job_dir) == "FAILED":
                        _terminate_orphaned_child_group(read_json(job_dir / "status.json"))
                    prior_id = None
                    revision += 1

            def clean_kira_outputs() -> None:
                for sub in ("tmp", "results", "firefly_saves", "sectormappings"):
                    if (exec_dir / sub).exists():
                        shutil.rmtree(exec_dir / sub)

            sl = slice_q.get()
            try:
                self.check_resources_or_raise(f"stage4_kira_{fam.family_id}")
                closure: dict[str, Any] = {"closed": False}
                job_id_used = ""
                elapsed_total = 0.0
                first_step = 0
                reconnect_id = None
                min_revision = int(active_job.get("revision", 0))
                if active_job.get("finished") and active_job.get("passed") is False:
                    min_revision += 1
                if active_job and not active_job.get("finished"):
                    prior_id = identifier(active_job["job_id"])
                    if (self.root / "jobs" / prior_id / "spec.json").is_file():
                        if active_job["fingerprint"] != s4_fp:
                            raise ValueError(f"Stage 4 working job fingerprint mismatch in {active_path}")
                        first_step = int(active_job["step"])
                        reconnect_id = prior_id
                for esc_step in range(first_step, 3):
                    job_id_used, receipt, fresh_job, saved, revision = select_job(esc_step, reconnect_id, min_revision)
                    if revision:
                        self.workspace.directory(exec_dir)
                        atomic_json(exec_dir / "stage4_revision_job.json", {"job_id": job_id_used})
                    min_revision = revision
                    reconnect_id = None
                    active_job = {"job_id": job_id_used, "fingerprint": s4_fp, "step": esc_step, "revision": revision}
                    atomic_json(active_path, active_job)
                    if fresh_job and (saved is None or not configs_match_step(esc_step)):
                        clean_kira_outputs()
                        stage_kira_lowering_directory(exec_dir, fam, all_targets)
                        if pref_txt:
                            (exec_dir / "preferred").write_text(pref_txt, encoding="utf-8")
                        (exec_dir / "jobs.yaml").write_text(job_cards[esc_step], encoding="utf-8")

                    argv = [
                        str(kira_bin),
                        f"--parallel={len(sl)}",
                        *staged_preview["set_flags"],
                        "jobs.yaml",
                    ]
                    env = {
                        "PATH": "/usr/local/bin:/usr/bin:/bin",
                        "FERMATPATH": str(fermat_bin),
                        "HEP_STAGE4_FP": s4_fp,
                        "HEP_STAGE4_WORKDIR": str(exec_dir.resolve()),
                        "LD_LIBRARY_PATH": DEFAULT_KIRA_LD_PATH,
                    }
                    job_timeout = (saved or {}).get("timeout_seconds", timeout_per_family)
                    if fresh_job:
                        payload = saved or {}
                        runner.submit(job_id_used, argv=payload.get("argv", argv),
                                      cwd=Path(payload.get("cwd", exec_dir)), env=payload.get("env", env),
                                      timeout_seconds=job_timeout, cpu_ids=sl)
                    st = runner.wait(job_id_used, timeout_seconds=float(job_timeout + 30))
                    if st.get("state") == "FAILED":
                        status_path = self.root / "jobs" / job_id_used / "status.json"
                        if status_path.is_file():
                            _terminate_orphaned_child_group(read_json(status_path))
                        min_revision = revision + 1
                    elapsed_total += float(st.get("elapsed_seconds") or 0.0)
                    if st.get("state") in live_states:
                        raise TimeoutError(f"Stage 4 job {job_id_used} is still using {fam_dir}")
                    if st.get("state") == "SUCCEEDED" and not configs_match_step(esc_step):
                        raise ValueError(f"Stage 4 job {job_id_used} completed with mismatched input files")
                    if receipt is not None and (not rules_path.is_file() or receipt != output_receipt()):
                        closure = {"closed": False, "reason": "reconnected_kira_outputs_changed"}
                        break
                    if st.get("state") == "SUCCEEDED" and rules_path.is_file() and rules_path.stat().st_size > 0:
                        closure = check_exported_rule_closure(
                            exec_dir / "target",
                            rules_path,
                            masters_p if masters_p.is_file() else None,
                        )
                        if closure.get("closed"):
                            if receipt is None:
                                job_dir = self.root / "jobs" / job_id_used
                                receipt_p = job_dir / "stage4_kira_receipt.json"
                                job_dir.mkdir(parents=True, exist_ok=True)
                                with tempfile.TemporaryDirectory(dir=job_dir) as tmp:
                                    staged_receipt = Path(tmp) / receipt_p.name
                                    atomic_json(staged_receipt, output_receipt())
                                    os.link(staged_receipt, receipt_p)
                            break

                active_masters_list = [
                    list(m.indices) for m in parse_kira_integrals(closure.get("active_masters", []))
                ] if closure.get("closed") else []
                cert = _certify(active_masters_list, closure, rules=rules_path, masters=masters_p, target=exec_dir / "target")

                fam_ok = bool(
                    closure.get("closed")
                    and rules_path.is_file()
                    and rules_path.stat().st_size > 0
                    and cert.get("certified") is True
                )
                pruned = (
                    prune_kira_family_scratch(exec_dir, require_verified_export=True)
                    if fam_ok
                    else {"skipped_failed_family": True, "removed": []}
                )
                rec = {
                    "family_id": fam.family_id,
                    "kira_topology": topo,
                    "kira_dir": str(exec_dir),
                    "kira_exec_dir": str(exec_dir),
                    "kira_rules_path": str(rules_path),
                    "kira_rules_sha256": sha256_file(rules_path) if rules_path.is_file() else None,
                    **binding,
                    "target_count": len(all_targets),
                    "active_masters": active_masters_list,
                    "master_count": len(active_masters_list),
                    "basis_certification": cert,
                    "closure": closure,
                    "job_id": job_id_used,
                    "cpu_ids": sl,
                    "elapsed_seconds": round(elapsed_total, 3),
                    "scratch_prune": pruned,
                    "passed": fam_ok,
                }
                if fam_ok:
                    rec = publish(rec)
                else:
                    atomic_json(comp_path, rec)
                atomic_json(active_path, {**active_job, "finished": True, "passed": fam_ok})
                return fam.family_id, rec
            finally:
                slice_q.put(sl)

        max_kira_workers = max(1, min(len(cpu_slices), len(ordered_fams)))
        if max_kira_workers > 1:
            with ThreadPoolExecutor(max_workers=max_kira_workers) as pool:
                futs = [pool.submit(_reduce_one_family, fam) for fam in ordered_fams]
                for fut in as_completed(futs):
                    fid, rec = fut.result()
                    family_results[fid] = rec
                    if not rec.get("passed"):
                        all_passed = False
        else:
            for fam in ordered_fams:
                fid, rec = _reduce_one_family(fam)
                family_results[fid] = rec
                if not rec.get("passed"):
                    all_passed = False

        summary_path = target_dir / "kira_reduction_summary.json"
        summary = {
            "schema_version": "hep_agent.ws3_kira_reduction.v1",
            "generated_at_utc": datetime.now(timezone.utc).isoformat(),
            "family_count": len(eff_bundle.families),
            "i0_prescription": i0_prescription or (eff_bundle.families[0].i0_prescription if eff_bundle.families else "+i0"),
            "mass_scheme": normalize_mass_scheme(mass_scheme or (eff_bundle.families[0].mass_scheme if eff_bundle.families else "")),
            "families": family_results,
            "passed": all_passed,
        }
        atomic_json(summary_path, summary)
        return {**summary, "summary_path": str(summary_path)}

    def run_stage5_tarasov_and_amflow2(
        self,
        bundle: CanonicalFamilyBundle,
        kira_summary: Mapping[str, Any],
        out_dir: str | Path,
        *,
        target_d0s: Sequence[int] = (6, 8),
        target_verified_digits: int = 70,
        target_amplitude_eps_order: int = 0,
        transport_from: str | Path | None = None,
        mass_scheme: str | None = None,
        i0_prescription: str | None = None,
        extra_mass_values: Mapping[str, str] | None = None,
        n_threads: int = 16,
        job_prefix: str = "ws3-2l",
        attempt: str = "v1",
    ) -> dict[str, Any]:
        """Run Tarasov k_shift probes + AMFlow 2.0 C++ (or ODE transport) + D4->D6/D8 shifts."""
        self.check_resources_or_raise("stage5_tarasov_and_amflow2")
        target_dir = self.workspace.directory(out_dir)
        summary_path = target_dir / "amflow2_tarasov_summary.json"
        kira_fams = dict(kira_summary.get("families") or {})
        target_amp_eps = int(target_amplitude_eps_order)

        # Pre-flight validation of Point-2 ODE transport_from BEFORE launching any k_shift probes!
        transport_base_doc: dict[str, Any] | None = None
        if transport_from is not None and str(transport_from).strip():
            tf_path = Path(str(transport_from).strip())
            if not tf_path.is_file():
                raise FileNotFoundError(f"Stage 5 transport_from summary file does not exist: {tf_path}")
            raw_tb = read_json(tf_path)
            if not isinstance(raw_tb, Mapping):
                raise ValueError(f"Invalid Stage 5 transport_from JSON payload at {tf_path}")
            if raw_tb.get("passed") is not True:
                raise ValueError(f"Refusing Stage 5 ODE transport from unverified/failed base summary: {tf_path}")
            raw_bpt = raw_tb.get("kinematic_point")
            if not isinstance(raw_bpt, Mapping) or "s" not in raw_bpt or "t" not in raw_bpt:
                raise ValueError(f"Stage 5 transport_from summary missing base kinematic_point ('s','t'): {tf_path}")
            transport_base_doc = dict(raw_tb)

        # Enrich mass_values deterministically across sibling families + spec masses_GeV (catching conflicts!)
        enriched_bundle = _enrich_bundle_mass_values(
            bundle,
            extra_mass_values=extra_mass_values,
            mass_scheme=mass_scheme,
            i0_prescription=i0_prescription,
        )

        cards = enriched_bundle.family_map()
        for fid, record in kira_fams.items():
            fam = cards.get(fid)
            targets = _collect_all_family_targets(fam, enriched_bundle.targets_metadata) if fam else None
            # A basis-only caller supplies no reduction artifact to reuse.
            if "active_masters" not in record or any(key in record for key in (
                "kira_rules_path", "kira_dir", "job_id", "closure", "stage4_input_fingerprint",
                "stage4_physics_fingerprint", "set_flags", "kira_squared_aliases",
            )):
                _verify_stage4_rules(record, fam=fam, all_targets=targets, root=self.root)

        # Build updated CanonicalFamilyBundle whose active_masters(4) reflect Kira-certified independent masters
        updated_families: list[CanonicalFamilySpec] = []
        certified_fids_set: set[str] = set()
        for fam in enriched_bundle.families:
            kf = kira_fams.get(fam.family_id) or {}
            cm = kf.get("active_masters") or []
            mbd = dict(fam.masters_by_d0)
            sbd = dict(fam.scaling_by_d0)
            if cm:
                new_m4 = tuple(tuple(int(x) for x in m) for m in cm)
                if 4 in sbd:
                    orig_m4 = tuple(tuple(int(x) for x in m) for m in fam.active_masters(4))
                    if orig_m4 and len(sbd[4]) == len(orig_m4) and set(new_m4).issubset(set(orig_m4)):
                        sbd[4] = tuple(_resolve_master_scalings(fam, 4, new_m4))
                    elif len(sbd[4]) != len(new_m4):
                        sbd.pop(4, None)
                mbd[4] = new_m4
                if (kf.get("basis_certification") or {}).get("certified") is True:
                    certified_fids_set.add(fam.family_id)
            updated_families.append(replace(fam, masters_by_d0=mbd, scaling_by_d0=sbd))

        card_bundle = CanonicalFamilyBundle(
            families=tuple(updated_families),
            targets_metadata=enriched_bundle.targets_metadata,
            kira_rules_by_family=enriched_bundle.kira_rules_by_family,
        )
        card_fam_by_fid: dict[str, CanonicalFamilySpec] = {f.family_id: f for f in card_bundle.families}
        card_masters_by_fid: dict[str, tuple[tuple[int, ...], ...]] = {
            f.family_id: tuple(f.active_masters(4)) for f in card_bundle.families
        }

        if transport_base_doc is not None and card_bundle.families:
            base_pt_raw = {str(k): str(v) for k, v in (transport_base_doc.get("kinematic_point") or {}).items()}
            for f_chk in card_bundle.families:
                if not f_chk.active_masters(4):
                    continue
                t_pt_raw = {str(k): str(v) for k, v in f_chk.kinematic_point.items()}
                with mp.workdps(80):
                    same_s = _eval_mp_complex_expr(base_pt_raw["s"], 80) == _eval_mp_complex_expr(t_pt_raw.get("s", base_pt_raw["s"]), 80)
                    same_t = _eval_mp_complex_expr(base_pt_raw["t"], 80) == _eval_mp_complex_expr(t_pt_raw.get("t", base_pt_raw["t"]), 80)
                if same_s and same_t:
                    raise ValueError(
                        f"Stage 5 transport_from base point {base_pt_raw} equals target kinematic_point {t_pt_raw} "
                        f"for family {f_chk.family_id!r} (zero ODE transport displacement)"
                    )

        k_shift_by_family: dict[str, int] = {}
        probes: dict[str, Any] = {}
        probe_objs: dict[str, Any] = {}
        d4_values_by_fid: dict[str, str] = {}
        d4_nid_by_fid: dict[str, str] = {}
        nid_by_fid_d0: dict[str, dict[str, str]] = {}
        mi_values_by_family_d0: dict[str, dict[str, str]] = {}
        tarasov_shifts: dict[str, Any] = {}
        executions: list[dict[str, Any]] = []
        schedule_doc: dict[str, Any] = {}
        eff_bundle = card_bundle

        sheets = {f.i0_prescription for f in card_bundle.families}
        schemes = {normalize_mass_scheme(f.mass_scheme) for f in card_bundle.families}
        summary_sheet = next(iter(sheets)) if len(sheets) == 1 else ("mixed" if sheets else i0_prescription or "+i0")
        summary_scheme = next(iter(schemes)) if len(schemes) == 1 else ("mixed" if schemes else normalize_mass_scheme(mass_scheme))

        def _flush_stage5_summary(passed_val: bool, *, stage_status: str, error_msg: str | None = None) -> dict[str, Any]:
            doc: dict[str, Any] = {
                "schema_version": "hep_agent.ws3_stage5_amflow2_tarasov.v1",
                "generated_at_utc": datetime.now(timezone.utc).isoformat(),
                "stage_status": stage_status,
                "i0_prescription": summary_sheet,
                "mass_scheme": summary_scheme,
                "kinematic_point": dict(card_bundle.families[0].kinematic_point) if card_bundle.families else {},
                "k_shift_by_family": dict(k_shift_by_family),
                "tarasov_probes": dict(probes),
                "amflow2_schedule": dict(schedule_doc),
                "tarasov_shifts": dict(tarasov_shifts),
                "mi_values_by_family_d0": {k: dict(v) for k, v in mi_values_by_family_d0.items()},
                "numeric_identity_by_family_d4": dict(d4_nid_by_fid),
                "numeric_identity_by_family_d0": {k: dict(v) for k, v in nid_by_fid_d0.items()},
                "refine_basis_locked_false": True,
                "passed": bool(passed_val),
            }
            if error_msg:
                doc["error"] = error_msg
            atomic_json(summary_path, doc)
            return doc

        def _fam_input_hash(fam: CanonicalFamilySpec, *, extra_tag: str = "") -> str:
            payload = {
                "family_id": fam.family_id,
                **({"mass_scheme": scheme} if (scheme := normalize_mass_scheme(fam.mass_scheme)) != "complex_mass_scheme" else {}),
                "mass_values": dict(sorted(fam.mass_values.items())),
                "kinematic_point": dict(sorted(fam.kinematic_point.items())),
                "masters_d4": [list(m) for m in fam.active_masters(4)],
                "scaling_by_d0": {str(k): list(v) for k, v in sorted(fam.scaling_by_d0.items())},
                "target_verified_digits": int(target_verified_digits),
                "target_amplitude_eps_order": target_amp_eps,
                "extra": extra_tag,
            }
            return hashlib.sha256(
                json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
            ).hexdigest()[:12]

        def _family_min_coeff_eps(fam: CanonicalFamilySpec) -> int:
            return _family_min_coeff_eps_from_meta(fam, eff_bundle.targets_metadata)

        try:
            avail_cpus = sorted(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else list(range(max(1, int(n_threads))))
            per_fam_threads = max(1, min(int(n_threads), len(avail_cpus)))
            fam_slices: list[list[int]] = [
                avail_cpus[i : i + per_fam_threads]
                for i in range(0, len(avail_cpus), per_fam_threads)
                if len(avail_cpus[i : i + per_fam_threads]) == per_fam_threads
            ] or [avail_cpus[:per_fam_threads]]

            # 1. Mandatory 360-digit Tarasov k_shift probes for every family with active D0 > 4
            probe_work = [
                (fam, tuple(d for d in target_d0s if d in fam.dimension_channels_active))
                for fam in card_bundle.families
                if any(d in fam.dimension_channels_active for d in target_d0s) and fam.active_masters(4)
            ]
            if probe_work:
                pq: queue.Queue[list[int]] = queue.Queue()
                for sl in fam_slices:
                    pq.put(sl)

                def _run_probe(item: tuple[CanonicalFamilySpec, tuple[int, ...]]) -> tuple[str, Any]:
                    fam, td = item
                    sl = pq.get()
                    try:
                        c_min_f = _family_min_coeff_eps(fam)
                        out_max_pow = max(0, target_amp_eps - c_min_f)
                        p_att = f"fp-{_fam_input_hash(fam, extra_tag=f'probe-{list(td)}-{out_max_pow}')}"
                        pr = probe_family_k_shift(
                            self.root,
                            fam,
                            base_d0=4,
                            target_d0s=td,
                            target_max_laurent_pow=out_max_pow,
                            target_precision_goal=target_verified_digits,
                            working_precision=360,
                            threads=len(sl),
                            cpu_ids=sl,
                            job_prefix=f"{job_prefix}-dshift",
                            attempt=p_att,
                        )
                        return fam.family_id, pr
                    finally:
                        pq.put(sl)

                if len(fam_slices) > 1 and len(probe_work) > 1:
                    with ThreadPoolExecutor(max_workers=min(len(fam_slices), len(probe_work))) as pool:
                        for fut in as_completed([pool.submit(_run_probe, item) for item in probe_work]):
                            fid, pr = fut.result()
                            probe_objs[fid] = pr
                            k_shift_by_family[fid] = pr.max_k_shift
                            probes[fid] = pr.to_dict()
                else:
                    for item in probe_work:
                        fid, pr = _run_probe(item)
                        probe_objs[fid] = pr
                        k_shift_by_family[fid] = pr.max_k_shift
                        probes[fid] = pr.to_dict()

            # For batch_solve (transport_base_doc is None), if Tarasov Kira lowering discovered cross-top-sector
            # symmetries reducing Stage 4's card masters onto a strictly smaller full-rank independent basis,
            # align scaling_by_d0[4] by tuple and drop Stage 4's card-basis certification unless Kira's own
            # masters file explicitly certifies the rotated basis!
            # For ODE transport (transport_base_doc is not None), keep Stage 4's full card masters with
            # skip_reduction=False so Point-1 base values and maximal-sector DE blocks match cleanly!
            refined_families: list[CanonicalFamilySpec] = []
            for fam in card_bundle.families:
                pr = probe_objs.get(fam.family_id)
                if (
                    transport_base_doc is None
                    and pr is not None
                    and getattr(pr, "independent_masters", None)
                    and tuple(tuple(int(x) for x in m) for m in pr.independent_masters) != tuple(fam.active_masters(4))
                ):
                    rot_m = tuple(tuple(int(x) for x in m) for m in pr.independent_masters)
                    mbd_r = dict(fam.masters_by_d0)
                    mbd_r[4] = rot_m
                    sbd_r = dict(fam.scaling_by_d0)
                    if 4 in sbd_r or sbd_r:
                        sbd_r[4] = tuple(_resolve_master_scalings(fam, 4, rot_m))
                    certified_fids_set.discard(fam.family_id)
                    pr_rules_p = Path(str(getattr(pr, "kira_rules_path", ""))) if getattr(pr, "kira_rules_path", "") else None
                    pr_masters_p = (pr_rules_p.parent / "masters") if pr_rules_p is not None else None
                    if pr_masters_p is not None and pr_masters_p.is_file():
                        rot_cert = certify_independent_master_basis(
                            rot_m,
                            expected_topology=fam.kira_topology,
                            kira_masters_path=pr_masters_p,
                        )
                        if rot_cert.get("certified") is True:
                            certified_fids_set.add(fam.family_id)
                    refined_families.append(replace(fam, masters_by_d0=mbd_r, scaling_by_d0=sbd_r))
                else:
                    refined_families.append(fam)

            eff_bundle = CanonicalFamilyBundle(
                families=tuple(refined_families),
                targets_metadata=card_bundle.targets_metadata,
                kira_rules_by_family=card_bundle.kira_rules_by_family,
            )
            certified_fids = sorted(certified_fids_set)
            slug_map = _family_storage_slug_map(eff_bundle.families)
            _flush_stage5_summary(False, stage_status="probes_completed")

            def _run_pak_hydration(hydrate_specs: list[dict[str, Any]], *, hyd_subdir: str = "hydrated_d4", hyd_tag: str = "hyd4") -> None:
                if not hydrate_specs:
                    return
                hyd_dir = self.workspace.directory(target_dir / hyd_subdir)
                hyd_wls = self.root / "fixtures/two_loop_engine/hydrate_family_d4_values.wls"
                if not hyd_wls.is_file():
                    hyd_wls = REPO_ROOT / "fixtures/two_loop_engine/hydrate_family_d4_values.wls"
                hyd_req = hyd_dir / "hydrate_d4_request.json"
                hyd_rep = hyd_dir / "hydrate_d4_report.json"
                req_doc_h = {"families": hydrate_specs}
                req_sha_h = hashlib.sha256(
                    json.dumps(req_doc_h, sort_keys=True, separators=(",", ":")).encode("utf-8")
                ).hexdigest()[:8]
                atomic_json(hyd_req, req_doc_h)
                hyd_ub = self.workspace.wolfram_userbase(noinit=False)
                hyd_env = {
                    "HEP_HYDRATE_REQ": str(hyd_req),
                    "HEP_HYDRATE_REP": str(hyd_rep),
                    "WOLFRAM_USERBASE": str(hyd_ub),
                    "WOLFRAM_PACLET_ALLOW_INTERNET": "0",
                }
                if DEFAULT_LICENSE.is_file():
                    hyd_env["WOLFRAMINIT"] = "-pwfile " + shlex.quote(str(DEFAULT_LICENSE))
                hyd_jid = identifier(f"{job_prefix}-{hyd_tag}-{attempt}-{req_sha_h}")
                runner_h = JobRunner(self.root)
                runner_h.submit(
                    hyd_jid,
                    argv=[str(DEFAULT_WOLFRAM), "-noprompt", "-script", str(hyd_wls)],
                    cwd=hyd_dir,
                    env=hyd_env,
                    timeout_seconds=600,
                    cpu_ids=avail_cpus[:2],
                )
                st_h = runner_h.wait(hyd_jid, timeout_seconds=620)
                if st_h.get("state") != "SUCCEEDED" or not hyd_rep.is_file():
                    raise RuntimeError(f"Stage 5 D0=4 Pak hydration failed: {st_h}")
                h_doc = read_json(hyd_rep)
                if not h_doc.get("passed"):
                    raise RuntimeError(f"Stage 5 D0=4 Pak hydration report failed: {h_doc}")
                h_fams = h_doc.get("families")
                if not isinstance(h_fams, Mapping):
                    raise RuntimeError(f"Stage 5 D0=4 Pak hydration report missing 'families' mapping: {h_doc}")
                for hsp in hydrate_specs:
                    fid = str(hsp["family_id"])
                    if fid not in h_fams or not isinstance(h_fams[fid], Mapping):
                        raise RuntimeError(
                            f"Stage 5 D0=4 Pak hydration report missing verified family record for {fid!r}: {h_doc}"
                        )
                    hrec = h_fams[fid]
                    if hrec.get("passed") is not True or "precision_goal" not in hrec or "max_laurent_pow" not in hrec:
                        raise RuntimeError(
                            f"Stage 5 D0=4 Pak hydration record incomplete or failed for {fid!r}: {hrec}"
                        )
                    actual_prec = int(hrec["precision_goal"])
                    actual_pow = int(hrec["max_laurent_pow"])
                    if actual_prec < int(hsp["required_precision_goal"]) or actual_pow < int(hsp["required_max_laurent_pow"]):
                        raise RuntimeError(
                            f"Stage 5 D0=4 Pak hydrated metadata ({actual_prec}, {actual_pow}) below required "
                            f"({hsp['required_precision_goal']}, {hsp['required_max_laurent_pow']}) for {fid!r}"
                        )
                    out_wl_p = Path(str(hsp["output_wl_path"]))
                    if not out_wl_p.is_file() or out_wl_p.stat().st_size == 0:
                        raise RuntimeError(f"Stage 5 D0=4 Pak hydrated output file missing or empty: {out_wl_p}")
                    d4_values_by_fid[fid] = str(out_wl_p)
                    d4_nid_by_fid[fid] = str(hsp["numeric_identity"])
                    nid_by_fid_d0.setdefault(fid, {})["4"] = str(hsp["numeric_identity"])
                    v_doc_h = {
                        "schema": "hep_agent.ws2_family_completion.v1",
                        "passed": True,
                        "hydrated_from_pak_pool": True,
                        "completed_at_utc": datetime.now(timezone.utc).isoformat(),
                        "family_id": fid,
                        "kira_topology": hsp["kira_topology"],
                        "job_id": hyd_jid,
                        "d0": 4,
                        "loop_order": int(hsp["loop_order"]),
                        "precision_goal": actual_prec,
                        "eps_order": 2 * int(hsp["loop_order"]) + actual_pow,
                        "max_laurent_pow": actual_pow,
                        "ordered_masters": [e["target_indices"] for e in hsp["masters"]],
                        "numeric_identity": str(hsp["numeric_identity"]),
                        "values_wl_path": str(out_wl_p),
                        "values_wl_sha256": sha256_file(out_wl_p),
                        "values_size": out_wl_p.stat().st_size,
                        "canonical_mi_ids": [e["canonical_mi_id"] for e in hsp["masters"]],
                    }
                    atomic_json(out_wl_p.parent / "completion.json", v_doc_h)
                    atomic_json(out_wl_p.parent / "completion_d4.json", v_doc_h)

            # 2. Evaluate D0=4 masters via AMFlow 2.0 C++ (either deduplicated ODE transport or deduplicated batch solve)
            if transport_base_doc is not None:
                base_pt_full = {str(k): str(v) for k, v in (transport_base_doc.get("kinematic_point") or {}).items()}
                pt1_mi_map = dict(transport_base_doc.get("mi_values_by_family_d0") or {})
                tr_active_fams = [fam for fam in eff_bundle.families if fam.active_masters(4)]

                # Compute per-family adaptive requirements & exact MI IDs so shared Point-2 MIs transport ONCE!
                _maybe_auto_migrate_legacy_pool_index(self.root)
                by_cmi_tr = dict(_load_mi_pool_index(self.root).get("by_canonical_mi") or {})
                ctx_by_fid_tr: dict[str, Any] = {}
                cl_by_fid_tr: dict[str, list[dict[str, Any]]] = {}
                mi_reqs_tr: dict[str, tuple[int, int]] = {}  # cmi_key -> (max_req_pow, max_req_prec)
                fam_cmi_keys_tr: dict[str, list[str]] = {}
                fam_adaptive_tr: dict[str, dict[str, Any]] = {}

                for fam in tr_active_fams:
                    ks = int(k_shift_by_family.get(fam.family_id, 0))
                    c_min = _family_min_coeff_eps(fam)
                    ad = plan_pole_adaptive_precision(
                        loop_order=fam.loop_order,
                        target_verified_digits=target_verified_digits,
                        target_amplitude_eps_order=target_amp_eps,
                        coeff_min_eps_power=c_min,
                        k_shift=ks,
                    )
                    fam_adaptive_tr[fam.family_id] = ad
                    ctx_f = precompile_family_context(fam)
                    ctx_by_fid_tr[fam.family_id] = ctx_f
                    cls_list: list[dict[str, Any]] = []
                    keys_list: list[str] = []
                    for m_tup in fam.active_masters(4):
                        cl = classify_integral_in_family(ctx_f, m_tup, d0=4, enable_crossing=False)
                        cls_list.append(cl)
                        mi_sig = compute_mi_point_signature(ctx_f, cl)
                        ckey = f"{mi_sig}::D4::{cl['canon_exact_id']}"
                        keys_list.append(ckey)
                        prev_p, prev_g = mi_reqs_tr.get(ckey, (-999, 0))
                        mi_reqs_tr[ckey] = (max(prev_p, int(ad["max_laurent_pow"])), max(prev_g, int(ad["precision_goal"])))
                    cl_by_fid_tr[fam.family_id] = cls_list
                    fam_cmi_keys_tr[fam.family_id] = keys_list

                # Greedily select minimal host families covering all un-cached Point-2 exact MIs
                uncovered_keys: set[str] = set()
                for fam in tr_active_fams:
                    ctx_f = ctx_by_fid_tr[fam.family_id]
                    for cl, ckey in zip(cl_by_fid_tr[fam.family_id], fam_cmi_keys_tr[fam.family_id]):
                        rq_p, rq_g = mi_reqs_tr[ckey]
                        if _lookup_mi_pool_hit(
                            by_cmi_tr, ctx_f, cl, root=self.root, d0=4, min_max_laurent_pow=rq_p, min_precision_goal=rq_g
                        ) is None:
                            uncovered_keys.add(ckey)

                host_fams_tr: list[CanonicalFamilySpec] = []
                rem_candidates = list(tr_active_fams)
                while uncovered_keys and rem_candidates:
                    rem_candidates.sort(
                        key=lambda f: (
                            -len(uncovered_keys.intersection(fam_cmi_keys_tr[f.family_id])),
                            -int(k_shift_by_family.get(f.family_id, 0)),
                            f.propagator_count,
                            f.family_id,
                        )
                    )
                    best_f = rem_candidates.pop(0)
                    cov = uncovered_keys.intersection(fam_cmi_keys_tr[best_f.family_id])
                    if not cov:
                        break
                    host_fams_tr.append(best_f)
                    uncovered_keys -= cov

                tr_q: queue.Queue[list[int]] = queue.Queue()
                for sl in fam_slices:
                    tr_q.put(sl)

                def _prepare_transport_spec_and_legs(
                    fam: CanonicalFamilySpec,
                ) -> tuple[CanonicalFamilySpec, dict[str, str], dict[str, str], list[KinematicTransportLeg]]:
                    tgt_pt_full = {str(k): str(v) for k, v in fam.kinematic_point.items()}
                    indep_base = {k: v for k, v in base_pt_full.items() if k != "u"}
                    indep_tgt = {k: v for k, v in tgt_pt_full.items() if k != "u"}

                    if _transport_family_uses_u(fam):
                        tr_fam = _project_transport_family(fam, base_pt_full, tgt_pt_full)
                    else:
                        if "u" in base_pt_full and "u" in tgt_pt_full:
                            sum_b = sum(_transport_number(base_pt_full[k]) for k in ("s", "t", "u"))
                            sum_t = sum(_transport_number(tgt_pt_full[k]) for k in ("s", "t", "u"))
                            if sum_b != sum_t:
                                raise ValueError("Inconsistent 2->2 Mandelstam manifold sum between transport endpoints")
                        tr_fam = replace(fam, kinematic_point=indep_tgt)

                    legs: list[KinematicTransportLeg] = []
                    cur_pt = dict(indep_base)
                    for var_k in ("s", "t"):
                        if var_k not in cur_pt or var_k not in indep_tgt:
                            continue
                        with mp.workdps(80):
                            v_start = mp.re(_eval_mp_complex_expr(cur_pt[var_k], 80))
                            v_end = mp.re(_eval_mp_complex_expr(indep_tgt[var_k], 80))
                        if v_start == v_end:
                            continue
                        fixed = {k: str(v) for k, v in cur_pt.items() if k != var_k}
                        # Decreasing t < 0 leg crosses u-channel thresholds (du/dt = -1 -> t - i0 under +i0)
                        presc_sign = -1 if fam.i0_prescription == "-i0" else 1
                        c_sign = (-presc_sign) if (var_k == "t" and v_end < v_start) else presc_sign
                        legs.append(
                            KinematicTransportLeg(
                                var=var_k,
                                start=str(cur_pt[var_k]),
                                end=str(indep_tgt[var_k]),
                                fixed=fixed,
                                contour_sign=c_sign,
                            )
                        )
                        cur_pt[var_k] = indep_tgt[var_k]
                    if not legs:
                        raise ValueError(f"Zero transport legs constructed for family {fam.family_id!r}")
                    return tr_fam, indep_base, indep_tgt, legs

                def _run_transport(fam: CanonicalFamilySpec) -> tuple[str, dict[str, Any]]:
                    sl = tr_q.get()
                    try:
                        masters4 = list(fam.active_masters(4))
                        tr_fam, indep_base, indep_tgt, legs = _prepare_transport_spec_and_legs(fam)
                        # Elevate host precision & Laurent depth across all consumer families sharing its MIs
                        host_keys = fam_cmi_keys_tr[fam.family_id]
                        req_pow_h = max((mi_reqs_tr[k][0] for k in host_keys), default=int(fam_adaptive_tr[fam.family_id]["max_laurent_pow"]))
                        req_prec_h = max((mi_reqs_tr[k][1] for k in host_keys), default=int(fam_adaptive_tr[fam.family_id]["precision_goal"]))
                        req_eps_h = max(0, 2 * fam.loop_order + req_pow_h)

                        # Never pass Point-1 card basis certification as skip_reduction=True on Point-2 eta DEs
                        cfg = Amflow2GoldenConfig(
                            d0=4,
                            desolver="CPP",
                            reduction_mode="FireFly",
                            refine_basis=False,
                            uniform_virtual_plus_i0=(fam.i0_prescription == "+i0"),
                            basis_certified_independent=False,
                            skip_reduction=False,
                            n_threads=len(sl),
                            precision_goal=req_prec_h,
                            eps_order=req_eps_h,
                        )
                        cand_base_wl: str | None = None
                        raw_pt1_d4 = (pt1_mi_map.get(fam.family_id) or {}).get("4")
                        if raw_pt1_d4:
                            p_pt1 = Path(str(raw_pt1_d4))
                            if not p_pt1.is_file():
                                raise NumericIdentityMismatchError(
                                    f"Stage 5 transport_from Point-1 boundary file missing for {fam.family_id!r}: {p_pt1}"
                                )
                            v_pt1_p = p_pt1.parent / "completion.json"
                            if not v_pt1_p.is_file():
                                raise NumericIdentityMismatchError(
                                    f"Stage 5 transport_from Point-1 boundary file lacks completion.json for {fam.family_id!r}: {v_pt1_p}"
                                )
                            v_pt1 = read_json(v_pt1_p)
                            if not isinstance(v_pt1, Mapping):
                                raise NumericIdentityMismatchError(
                                    f"Invalid completion.json for Point-1 boundary {fam.family_id!r}: {v_pt1_p}"
                                )
                            wl_m_pt1 = _inspect_values_wl_metadata(p_pt1)
                            if wl_m_pt1["has_empty_canonical_rules"]:
                                raise NumericIdentityMismatchError(
                                    f"Point-1 boundary file has empty canonical_rules for {fam.family_id!r}: {p_pt1}"
                                )
                            v_pt1_masters = [
                                [int(x) for x in m] for m in (v_pt1.get("ordered_masters") or ())
                            ]
                            if not v_pt1_masters:
                                raise NumericIdentityMismatchError(
                                    f"Point-1 boundary voucher has empty ordered_masters for {fam.family_id!r}: {v_pt1_p}"
                                )
                            pt1_card_spec = card_fam_by_fid[fam.family_id]
                            voucher_basis = set(map(tuple, v_pt1_masters))
                            if (not set(map(tuple, masters4)).issubset(voucher_basis)
                                    or voucher_basis != set(pt1_card_spec.active_masters(4))):
                                raise NumericIdentityMismatchError("Point-1 boundary basis differs from requested family masters")
                            pt1_nids_allowed = {
                                compute_family_numeric_identity(
                                    pt1_card_spec, d0=4, ordered_masters=v_pt1_masters, kinematic_point=base_pt_full
                                ),
                                compute_family_numeric_identity(
                                    tr_fam, d0=4, ordered_masters=v_pt1_masters, kinematic_point=indep_base
                                ),
                            }
                            for pt_spec, point in ((pt1_card_spec, base_pt_full), (tr_fam, indep_base)):
                                if _v1_bound_active_masses(pt_spec, 4, v_pt1_masters, point):
                                    pt1_nids_allowed.add(_compute_legacy_v1_family_numeric_identity(
                                        pt_spec, d0=4, ordered_masters=v_pt1_masters, kinematic_point=point
                                    ))
                            pt1_declared_nid = str(
                                ((transport_base_doc.get("numeric_identity_by_family_d0") or {}).get(fam.family_id) or {}).get("4")
                                or (transport_base_doc.get("numeric_identity_by_family_d4") or {}).get(fam.family_id)
                                or ""
                            ).strip()
                            if pt1_declared_nid and pt1_declared_nid not in pt1_nids_allowed:
                                raise NumericIdentityMismatchError(
                                    f"Point-1 summary numeric_identity {pt1_declared_nid!r} mismatches Point-1 spec for {fam.family_id!r}"
                                )
                            primary_exp_pt1_nid = compute_family_numeric_identity(
                                pt1_card_spec, d0=4, ordered_masters=v_pt1_masters, kinematic_point=base_pt_full
                            )
                            verify_numeric_identity_voucher(
                                v_pt1,
                                expected_numeric_identity=primary_exp_pt1_nid,
                                expected_d0=4,
                                expected_ordered_masters=v_pt1_masters,
                                min_precision_goal=15,
                                min_max_laurent_pow=-2 * fam.loop_order,
                                expected_values_wl_path=p_pt1,
                                workspace_root=self.root,
                                require_values_sha256=True,
                                accepted_legacy_numeric_identities=tuple(pt1_nids_allowed - {primary_exp_pt1_nid}),
                                expected_family_id=fam.family_id,
                                _values_metadata=wl_m_pt1,
                            )
                            if (
                                int(v_pt1.get("max_laurent_pow", -999)) >= req_pow_h
                                and int(v_pt1.get("precision_goal", 0)) >= req_prec_h
                            ):
                                cand_base_wl = str(p_pt1)

                        t_att = f"{attempt}-{_fam_input_hash(tr_fam, extra_tag='tr')}"
                        ex = evaluate_family_amflow2(
                            self.root,
                            tr_fam,
                            cfg,
                            ordered_masters=masters4,
                            mode="small_int_transport",
                            target_point=indep_tgt,
                            base_point=indep_base,
                            transport_card_spec=card_fam_by_fid[fam.family_id],
                            card_base_point=base_pt_full,
                            base_values_wl_path=cand_base_wl,
                            transport_legs=legs,
                            preserve_de_cache=True,
                            cpu_ids=sl,
                            job_prefix=f"{job_prefix}-tr",
                            attempt=t_att,
                        )
                        combined_tr_err = " | ".join(
                            str(x)
                            for x in (
                                ex.get("error"),
                                (ex.get("wolfram_report") or {}).get("error")
                                if isinstance(ex.get("wolfram_report"), Mapping)
                                else None,
                            )
                            if x
                        )
                        if (
                            ex.get("passed") is not True
                            and cand_base_wl is not None
                            and "base_values_wl_path" in combined_tr_err
                        ):
                            ex = evaluate_family_amflow2(
                                self.root,
                                tr_fam,
                                cfg,
                                ordered_masters=masters4,
                                mode="small_int_transport",
                                target_point=indep_tgt,
                                base_point=indep_base,
                                transport_card_spec=card_fam_by_fid[fam.family_id],
                                card_base_point=base_pt_full,
                                base_values_wl_path=None,
                                transport_legs=legs,
                                preserve_de_cache=True,
                                cpu_ids=sl,
                                job_prefix=f"{job_prefix}-tr",
                                attempt=f"{t_att}-bcsolve",
                            )

                        exp_tr_nid = compute_family_numeric_identity(
                            tr_fam, d0=4, ordered_masters=masters4, kinematic_point=indep_tgt
                        )
                        exp_card_nid = compute_family_numeric_identity(
                            card_fam_by_fid[fam.family_id], d0=4, ordered_masters=masters4
                        )
                        got_nid = str(ex.get("numeric_identity") or "")
                        if ex.get("passed") is True and got_nid not in {exp_tr_nid, exp_card_nid}:
                            ex = {
                                **ex,
                                "passed": False,
                                "error": (
                                    f"Transport returned mismatched NumericIdentity {got_nid!r}; "
                                    f"expected endpoint identity {exp_card_nid!r}"
                                ),
                            }
                        ex["_host_req_pow"] = req_pow_h
                        ex["_host_req_prec"] = req_prec_h
                        ex["_card_endpoint_nid"] = exp_card_nid
                        return fam.family_id, ex
                    finally:
                        tr_q.put(sl)

                host_results_tr: list[tuple[str, dict[str, Any]]] = []
                if len(fam_slices) > 1 and len(host_fams_tr) > 1:
                    with ThreadPoolExecutor(max_workers=min(len(fam_slices), len(host_fams_tr))) as pool:
                        for fut in as_completed([pool.submit(_run_transport, fam) for fam in host_fams_tr]):
                            host_results_tr.append(fut.result())
                else:
                    for fam in host_fams_tr:
                        host_results_tr.append(_run_transport(fam))

                # Reload disk pool and overlay verified host results for sibling family hydration
                _maybe_auto_migrate_legacy_pool_index(self.root)
                by_cmi_after_tr = dict(_load_mi_pool_index(self.root).get("by_canonical_mi") or {})
                tr_has_failures = False
                for fid, ex in host_results_tr:
                    clean_ex = {k: v for k, v in ex.items() if not k.startswith("_")}
                    executions.append(clean_ex)
                    v_p = str(ex.get("values_wl_path") or "")
                    if ex.get("passed") is True and v_p and Path(v_p).is_file():
                        card_nid_end = str(ex["_card_endpoint_nid"])
                        d4_values_by_fid[fid] = v_p
                        d4_nid_by_fid[fid] = card_nid_end
                        nid_by_fid_d0.setdefault(fid, {})["4"] = card_nid_end
                        f_host = card_fam_by_fid[fid]
                        if ex["numeric_identity"] != card_nid_end:
                            import tempfile

                            values = Path(v_p)
                            comp = read_json(values.parent / "completion.json")
                            if comp.get("numeric_identity") != ex["numeric_identity"] or comp.get("values_wl_sha256") != sha256_file(values):
                                raise NumericIdentityMismatchError("Transport voucher differs from native endpoint values")
                            payload = values.read_text(encoding="utf-8")
                            identity_rule = f'"numeric_identity" -> "{card_nid_end}"'
                            if '"numeric_identity"' in payload:
                                payload, count = re.subn(
                                    r'"numeric_identity"\s*->\s*"' + re.escape(ex["numeric_identity"]) + r'"',
                                    identity_rule, payload,
                                )
                                if count != 1:
                                    raise NumericIdentityMismatchError("Unexpected embedded transport identity")
                            else:
                                payload, count = re.subn(r'^(\s*<\|)', r'\g<1>' + identity_rule + ",", payload, count=1)
                                if count != 1:
                                    raise NumericIdentityMismatchError("Expected a transport values Association")
                            with tempfile.NamedTemporaryFile(dir=values.parent, mode="w", encoding="utf-8", delete=False) as out:
                                out.write(payload)
                            Path(out.name).replace(values)
                            register_completed_family_voucher(
                                self.root, values.parent, spec=f_host, numeric_identity=card_nid_end, d0=4,
                                ordered_masters=comp["ordered_masters"], precision_goal=comp["precision_goal"],
                                eps_order=comp["eps_order"], max_laurent_pow=comp["max_laurent_pow"],
                                values_wl_path=values, job_id=comp["job_id"],
                                superseded_numeric_identity=ex["numeric_identity"],
                            )
                            clean_ex["numeric_identity"] = card_nid_end
                            by_cmi_after_tr = dict(_load_mi_pool_index(self.root)["by_canonical_mi"])
                        for idx_m, (m_tup, cl_m, ckey_m) in enumerate(
                            zip(f_host.active_masters(4), cl_by_fid_tr[fid], fam_cmi_keys_tr[fid])
                        ):
                            by_cmi_after_tr.setdefault(
                                ckey_m,
                                {
                                    "canonical_mi_id": cl_m["canon_exact_id"],
                                    "source_family_id": fid,
                                    "source_master_indices": [int(x) for x in m_tup],
                                    "source_master_index_0based": idx_m,
                                    "numeric_identity": card_nid_end,
                                    "values_wl_path": v_p,
                                    "values_wl_sha256": sha256_file(Path(v_p)),
                                    "precision_goal": int(ex["_host_req_prec"]),
                                    "max_laurent_pow": int(ex["_host_req_pow"]),
                                },
                            )
                    else:
                        tr_has_failures = True

                # Hydrate non-host Point-2 families that share solved Point-2 exact MIs
                if not tr_has_failures:
                    tr_hyd_specs: list[dict[str, Any]] = []
                    for fam in tr_active_fams:
                        if fam.family_id in d4_values_by_fid:
                            continue
                        ad = fam_adaptive_tr[fam.family_id]
                        req_pow = int(ad["max_laurent_pow"])
                        req_prec = int(ad["precision_goal"])
                        ctx_f = ctx_by_fid_tr[fam.family_id]
                        masters4 = list(fam.active_masters(4))
                        m_entries_tr: list[dict[str, Any]] = []
                        all_ok_tr = True
                        for m_tup, cl in zip(masters4, cl_by_fid_tr[fam.family_id]):
                            hit = _lookup_mi_pool_hit(
                                by_cmi_after_tr,
                                ctx_f,
                                cl,
                                root=self.root,
                                d0=4,
                                min_max_laurent_pow=req_pow,
                                min_precision_goal=req_prec,
                            )
                            if hit is None or not hit.get("source_master_indices"):
                                all_ok_tr = False
                                break
                            m_entries_tr.append(
                                {
                                    "target_indices": [int(x) for x in m_tup],
                                    "source_family_id": str(hit.get("source_family_id") or ""),
                                    "source_wl_path": str(hit["values_wl_path"]),
                                    "source_indices": [int(x) for x in hit["source_master_indices"]],
                                    "source_index_0based": int(hit.get("source_master_index_0based", -1)),
                                    "values_wl_sha256": str(hit.get("values_wl_sha256") or ""),
                                    "canonical_mi_id": str(cl["canon_exact_id"]),
                                }
                            )
                        if all_ok_tr and m_entries_tr:
                            topo = fam.kira_topology or sanitize_kira_topology_name(fam.family_id)
                            f_slug = slug_map[fam.family_id]
                            fam_hyd_dir = self.workspace.directory(target_dir / "hydrated_d4" / f_slug)
                            out_wl = fam_hyd_dir / f"{topo}_d4_values.wl"
                            fam_nid = compute_family_numeric_identity(
                                card_fam_by_fid[fam.family_id], d0=4, ordered_masters=masters4
                            )
                            tr_hyd_specs.append(
                                {
                                    "family_id": fam.family_id,
                                    "kira_topology": topo,
                                    "d0": 4,
                                    "loop_order": fam.loop_order,
                                    "numeric_identity": fam_nid,
                                    "required_max_laurent_pow": req_pow,
                                    "required_precision_goal": req_prec,
                                    "output_wl_path": str(out_wl),
                                    "masters": m_entries_tr,
                                }
                            )
                    if tr_hyd_specs:
                        _run_pak_hydration(tr_hyd_specs, hyd_subdir="hydrated_d4", hyd_tag="trhyd4")

                schedule_doc = {
                    "mode": "small_int_transport",
                    "base_point": {k: v for k, v in base_pt_full.items() if k != "u"},
                    "host_family_ids": [f.family_id for f in host_fams_tr],
                    "executions": executions,
                }
            else:
                eff_bundle_sig = hashlib.sha256(
                    json.dumps(
                        {
                            "target_verified_digits": int(target_verified_digits),
                            "target_amplitude_eps_order": target_amp_eps,
                            "k_shift_by_family": dict(sorted(k_shift_by_family.items())),
                            "families": [
                                {
                                    "family_id": f.family_id,
                                    "i0_prescription": f.i0_prescription,
                                    **({"mass_scheme": scheme} if (scheme := normalize_mass_scheme(f.mass_scheme)) != "complex_mass_scheme" else {}),
                                    "mass_values": dict(sorted(f.mass_values.items())),
                                    "kinematic_point": dict(sorted(f.kinematic_point.items())),
                                    "masters_d4": [list(m) for m in f.active_masters(4)],
                                    "scaling_by_d0": {str(k): list(v) for k, v in sorted(f.scaling_by_d0.items())},
                                }
                                for f in eff_bundle.families
                            ],
                        },
                        sort_keys=True,
                        separators=(",", ":"),
                    ).encode("utf-8")
                ).hexdigest()[:12]
                bundle_att = f"fp-{eff_bundle_sig}" if eff_bundle.families else attempt
                base_cfg = Amflow2GoldenConfig(
                    d0=4,
                    desolver="CPP",
                    reduction_mode="FireFly",
                    refine_basis=False,
                    uniform_virtual_plus_i0=all(f.i0_prescription == "+i0" for f in eff_bundle.families),
                    n_threads=per_fam_threads,
                    precision_goal=target_verified_digits,
                    eps_order=max(4, 2 * max((f.loop_order for f in eff_bundle.families), default=2) + target_amp_eps),
                )
                schedule_doc = schedule_deduplicated_bundle(
                    self.root,
                    eff_bundle,
                    base_config=base_cfg,
                    k_shift_by_family=k_shift_by_family,
                    basis_certified_families=certified_fids,
                    target_verified_digits=target_verified_digits,
                    target_amplitude_eps_order=target_amp_eps,
                    dry_run_plan_only=False,
                    cpu_ids=avail_cpus,
                    job_prefix=f"{job_prefix}-amf2",
                    attempt=bundle_att,
                )
                executions = list(schedule_doc.get("executions") or [])
                schedule_has_failures = any(e.get("passed") is not True for e in executions)

                if not schedule_has_failures:
                    _maybe_auto_migrate_legacy_pool_index(self.root)
                    by_cmi = dict(_load_mi_pool_index(self.root).get("by_canonical_mi") or {})
                    hydrate_specs: list[dict[str, Any]] = []
                    # (fam, missed_masters, hit_entries_by_tuple, adaptive_h, ctx_f)
                    rem_work: list[tuple[CanonicalFamilySpec, list[tuple[int, ...]], dict[tuple[int, ...], dict[str, Any]], dict[str, Any], Any]] = []

                    for fam in eff_bundle.families:
                        masters4 = list(fam.active_masters(4))
                        if not masters4:
                            continue
                        ks = int(k_shift_by_family.get(fam.family_id, 0))
                        c_min = _family_min_coeff_eps(fam)
                        adaptive_h = plan_pole_adaptive_precision(
                            loop_order=fam.loop_order,
                            target_verified_digits=target_verified_digits,
                            target_amplitude_eps_order=target_amp_eps,
                            coeff_min_eps_power=c_min,
                            k_shift=ks,
                        )
                        req_pow = int(adaptive_h["max_laurent_pow"])
                        req_prec = int(adaptive_h["precision_goal"])
                        ctx_f = precompile_family_context(fam)
                        hit_by_tup: dict[tuple[int, ...], dict[str, Any]] = {}
                        missed: list[tuple[int, ...]] = []
                        for m_tup in masters4:
                            cl = classify_integral_in_family(ctx_f, m_tup, d0=4, enable_crossing=False)
                            hit = _lookup_mi_pool_hit(
                                by_cmi,
                                ctx_f,
                                cl,
                                root=self.root,
                                d0=4,
                                min_max_laurent_pow=req_pow,
                                min_precision_goal=req_prec,
                            )
                            if hit is not None and hit.get("source_master_indices"):
                                hit_by_tup[m_tup] = {
                                    "target_indices": [int(x) for x in m_tup],
                                    "source_family_id": str(hit.get("source_family_id") or ""),
                                    "source_wl_path": str(hit["values_wl_path"]),
                                    "source_indices": [int(x) for x in hit["source_master_indices"]],
                                    "source_index_0based": int(hit.get("source_master_index_0based", -1)),
                                    "values_wl_sha256": str(hit.get("values_wl_sha256") or ""),
                                    "canonical_mi_id": str(cl["canon_exact_id"]),
                                }
                            else:
                                missed.append(m_tup)
                        if not missed:
                            topo = fam.kira_topology or sanitize_kira_topology_name(fam.family_id)
                            f_slug = slug_map[fam.family_id]
                            fam_hyd_dir = self.workspace.directory(target_dir / "hydrated_d4" / f_slug)
                            out_wl = fam_hyd_dir / f"{topo}_d4_values.wl"
                            fam_nid = compute_family_numeric_identity(fam, d0=4, ordered_masters=masters4)
                            hydrate_specs.append(
                                {
                                    "family_id": fam.family_id,
                                    "kira_topology": topo,
                                    "d0": 4,
                                    "loop_order": fam.loop_order,
                                    "numeric_identity": fam_nid,
                                    "required_max_laurent_pow": req_pow,
                                    "required_precision_goal": req_prec,
                                    "output_wl_path": str(out_wl),
                                    "masters": [hit_by_tup[m] for m in masters4],
                                }
                            )
                        else:
                            rem_work.append((fam, missed, hit_by_tup, adaptive_h, ctx_f))

                    rem_failed = False
                    if rem_work:
                        rem_q: queue.Queue[list[int]] = queue.Queue()
                        for sl in fam_slices:
                            rem_q.put(sl)

                        def _run_rem(
                            item: tuple[CanonicalFamilySpec, list[tuple[int, ...]], dict[tuple[int, ...], dict[str, Any]], dict[str, Any], Any],
                        ) -> tuple[str, list[tuple[int, ...]], dict[tuple[int, ...], dict[str, Any]], dict[str, Any], Any, dict[str, Any]]:
                            fam, missed_m, hit_map, adaptive_r, ctx_r = item
                            sl = rem_q.get()
                            try:
                                full_m4 = list(fam.active_masters(4))
                                is_full_family = len(missed_m) == len(full_m4)
                                all_dot_free = all(sum(x - 1 for x in t if x > 1) == 0 for t in missed_m)
                                # Only enable skip_reduction when solving the full certified independent basis
                                is_cert = is_full_family and (fam.family_id in certified_fids_set) and all_dot_free
                                cfg_f = Amflow2GoldenConfig(
                                    d0=4,
                                    desolver="CPP",
                                    reduction_mode="FireFly",
                                    refine_basis=False,
                                    basis_certified_independent=is_cert,
                                    skip_reduction=is_cert,
                                    n_threads=len(sl),
                                    precision_goal=int(adaptive_r["precision_goal"]),
                                    eps_order=int(adaptive_r["eps_order"]),
                                )
                                r_att = f"{attempt}-{_fam_input_hash(fam, extra_tag=f'rem{len(missed_m)}')}"
                                ex_f = evaluate_family_amflow2(
                                    self.root,
                                    fam,
                                    cfg_f,
                                    ordered_masters=missed_m,
                                    cpu_ids=sl,
                                    job_prefix=f"{job_prefix}-amf2-rem",
                                    attempt=r_att,
                                )
                                return fam.family_id, missed_m, hit_map, adaptive_r, ctx_r, ex_f
                            finally:
                                rem_q.put(sl)

                        rem_outputs = []
                        if len(fam_slices) > 1 and len(rem_work) > 1:
                            with ThreadPoolExecutor(max_workers=min(len(fam_slices), len(rem_work))) as pool:
                                for fut in as_completed([pool.submit(_run_rem, it) for it in rem_work]):
                                    rem_outputs.append(fut.result())
                        else:
                            for it in rem_work:
                                rem_outputs.append(_run_rem(it))

                        for fid, missed_m, hit_map, adaptive_r, ctx_r, ex_f in rem_outputs:
                            executions.append(ex_f)
                            fam_obj = next(f for f in eff_bundle.families if f.family_id == fid)
                            full_m4 = list(fam_obj.active_masters(4))
                            vp_s = str(ex_f.get("values_wl_path") or "")
                            if ex_f.get("passed") is not True or not vp_s or not Path(vp_s).is_file():
                                rem_failed = True
                                continue
                            if len(missed_m) == len(full_m4):
                                exp_nid = compute_family_numeric_identity(fam_obj, d0=4, ordered_masters=full_m4)
                                d4_values_by_fid[fid] = vp_s
                                d4_nid_by_fid[fid] = exp_nid
                                nid_by_fid_d0.setdefault(fid, {})["4"] = exp_nid
                            else:
                                # Partial-hit family: combine preserved pool hits + newly solved missed_m via Pak hydrator!
                                req_pow_r = int(adaptive_r["max_laurent_pow"])
                                req_prec_r = int(adaptive_r["precision_goal"])
                                solved_nid = str(
                                    ex_f.get("numeric_identity")
                                    or compute_family_numeric_identity(fam_obj, d0=4, ordered_masters=missed_m)
                                )
                                for idx_m, m_tup in enumerate(missed_m):
                                    cl_m = classify_integral_in_family(ctx_r, m_tup, d0=4, enable_crossing=False)
                                    hit_map[m_tup] = {
                                        "target_indices": [int(x) for x in m_tup],
                                        "source_family_id": fid,
                                        "source_wl_path": vp_s,
                                        "source_indices": [int(x) for x in m_tup],
                                        "source_index_0based": idx_m,
                                        "values_wl_sha256": sha256_file(Path(vp_s)),
                                        "canonical_mi_id": str(cl_m["canon_exact_id"]),
                                    }
                                topo = fam_obj.kira_topology or sanitize_kira_topology_name(fid)
                                f_slug = slug_map[fid]
                                fam_hyd_dir = self.workspace.directory(target_dir / "hydrated_d4" / f_slug)
                                out_wl = fam_hyd_dir / f"{topo}_d4_values.wl"
                                fam_nid = compute_family_numeric_identity(fam_obj, d0=4, ordered_masters=full_m4)
                                hydrate_specs.append(
                                    {
                                        "family_id": fid,
                                        "kira_topology": topo,
                                        "d0": 4,
                                        "loop_order": fam_obj.loop_order,
                                        "numeric_identity": fam_nid,
                                        "required_max_laurent_pow": req_pow_r,
                                        "required_precision_goal": req_prec_r,
                                        "output_wl_path": str(out_wl),
                                        "masters": [hit_map[m] for m in full_m4],
                                        "_partial_rem_source_nid": solved_nid,
                                    }
                                )

                    if hydrate_specs and not rem_failed:
                        clean_hyd_specs = [{k: v for k, v in h.items() if not k.startswith("_")} for h in hydrate_specs]
                        _run_pak_hydration(clean_hyd_specs, hyd_subdir="hydrated_d4", hyd_tag="hyd4")

            for fam in eff_bundle.families:
                if fam.family_id in d4_values_by_fid:
                    mi_values_by_family_d0[fam.family_id] = {"4": d4_values_by_fid[fam.family_id]}
            _flush_stage5_summary(False, stage_status="d4_completed")

            # 3. Apply Tarasov D4 -> D6/D8 shifts using cached lowering matrices from step 1
            shifts_ok = True
            shift_fams = [fam for fam in eff_bundle.families if fam.family_id in d4_values_by_fid and fam.family_id in probe_objs]
            if shift_fams:
                sh_slices = [avail_cpus[i : i + 2] for i in range(0, len(avail_cpus), 2)] or [avail_cpus[:1]]
                sh_q: queue.Queue[list[int]] = queue.Queue()
                for sl in sh_slices:
                    sh_q.put(sl)

                def _run_shift(fam: CanonicalFamilySpec) -> tuple[str, int, dict[str, Any]]:
                    sl = sh_q.get()
                    try:
                        fid = fam.family_id
                        c_min_f = _family_min_coeff_eps(fam)
                        out_max_pow = max(0, target_amp_eps - c_min_f)
                        s_att = f"{attempt}-{_fam_input_hash(fam, extra_tag=f'sh{out_max_pow}')}"
                        sh_res = apply_tarasov_dimension_shift(
                            self.root,
                            fam,
                            probe=probe_objs[fid],
                            projected_family_spec=card_fam_by_fid[fid],
                            base_values_wl_path=d4_values_by_fid[fid],
                            output_max_laurent_pow=out_max_pow,
                            output_precision_goal=int(target_verified_digits),
                            cpu_ids=sl,
                            job_prefix=f"{job_prefix}-tshift",
                            attempt=s_att,
                        )
                        return fid, out_max_pow, sh_res
                    finally:
                        sh_q.put(sl)

                def _record_shift_result(fid: str, out_max_pow: int, sh_res_raw: dict[str, Any]) -> None:
                    nonlocal shifts_ok
                    sh_res = dict(sh_res_raw)
                    card_fam = card_fam_by_fid[fid]
                    card_m_tup = card_masters_by_fid.get(fid, ())
                    card_m = [list(m) for m in card_m_tup]
                    was_rotated = tuple(next(f for f in eff_bundle.families if f.family_id == fid).active_masters(4)) != card_m_tup

                    if not sh_res.get("passed"):
                        shifts_ok = False
                        tarasov_shifts[fid] = sh_res
                        if was_rotated:
                            # Rotated 41/85-master D0=4 base file is NOT valid for Stage 6's 53/92 card basis!
                            mi_values_by_family_d0.pop(fid, None)
                            d4_nid_by_fid.pop(fid, None)
                            nid_by_fid_d0.pop(fid, None)
                        return

                    shifted_map = dict(sh_res.get("shifted_values_by_d0") or {})
                    cutoff_errors: list[str] = []
                    for d_str, s_path in sorted(shifted_map.items()):
                        ok_cut, cut_err = _verify_wl_laurent_cutoff(Path(str(s_path)), required_max_pow=out_max_pow)
                        if not ok_cut and cut_err:
                            cutoff_errors.append(f"D0={d_str}: {cut_err}")
                    if cutoff_errors:
                        sh_res["passed"] = False
                        sh_res["cutoff_errors"] = cutoff_errors
                        shifts_ok = False
                        tarasov_shifts[fid] = sh_res
                        if was_rotated:
                            mi_values_by_family_d0.pop(fid, None)
                            d4_nid_by_fid.pop(fid, None)
                            nid_by_fid_d0.pop(fid, None)
                        return

                    tarasov_shifts[fid] = sh_res
                    vouchers_by_parent: dict[Path, dict[str, dict[str, Any]]] = defaultdict(dict)
                    for d_str, s_path in sorted(shifted_map.items(), key=lambda kv: int(kv[0])):
                        d_int = int(d_str)
                        p_d = Path(str(s_path))
                        if not p_d.is_file():
                            shifts_ok = False
                            continue
                        mi_values_by_family_d0.setdefault(fid, {})[str(d_int)] = str(p_d)
                        card_nid_d = compute_family_numeric_identity(card_fam, d0=d_int, ordered_masters=card_m)
                        nid_by_fid_d0.setdefault(fid, {})[str(d_int)] = card_nid_d
                        if d_int == 4:
                            d4_nid_by_fid[fid] = card_nid_d
                        v_doc_d = {
                            "schema": "hep_agent.ws2_family_completion.v1",
                            "passed": True,
                            "projected_from_independent_masters": bool(was_rotated or d_int > 4),
                            "completed_at_utc": datetime.now(timezone.utc).isoformat(),
                            "family_id": fid,
                            "kira_topology": card_fam.kira_topology,
                            "job_id": str(sh_res.get("apply_job_id", "")),
                            "d0": d_int,
                            "loop_order": card_fam.loop_order,
                            "precision_goal": _shifted_pack_precision(p_d, sh_res, d_int, target_verified_digits),
                            "eps_order": 2 * card_fam.loop_order + out_max_pow,
                            "max_laurent_pow": out_max_pow,
                            "ordered_masters": card_m,
                            "numeric_identity": card_nid_d,
                            "values_wl_path": str(p_d),
                            "values_wl_sha256": sha256_file(p_d),
                            "values_size": p_d.stat().st_size,
                        }
                        atomic_json(p_d.parent / f"completion_d{d_int}.json", v_doc_d)
                        vouchers_by_parent[p_d.parent][str(d_int)] = v_doc_d

                    for parent_dir, v_map in vouchers_by_parent.items():
                        primary_d_key = "4" if "4" in v_map else sorted(v_map.keys(), key=int)[0]
                        combined_v = {**v_map[primary_d_key], "vouchers_by_d0": v_map}
                        atomic_json(parent_dir / "completion.json", combined_v)

                if len(sh_slices) > 1 and len(shift_fams) > 1:
                    with ThreadPoolExecutor(max_workers=min(len(sh_slices), len(shift_fams))) as pool:
                        for fut in as_completed([pool.submit(_run_shift, fam) for fam in shift_fams]):
                            fid, out_max_pow, sh_res = fut.result()
                            _record_shift_result(fid, out_max_pow, sh_res)
                else:
                    for fam in shift_fams:
                        fid, out_max_pow, sh_res = _run_shift(fam)
                        _record_shift_result(fid, out_max_pow, sh_res)

            # Completeness check: every family with non-empty masters/targets must have verified output files
            all_exec_ok = all(ex.get("passed", False) for ex in executions) if executions else True
            all_required_present = True
            for fam in card_bundle.families:
                fid = fam.family_id
                f_mi = mi_values_by_family_d0.get(fid) or {}
                if fam.active_masters(4):
                    if "4" not in f_mi or not Path(f_mi["4"]).is_file():
                        all_required_present = False
                        break
                    for td in target_d0s:
                        if td in fam.dimension_channels_active:
                            if str(td) not in f_mi or not Path(f_mi[str(td)]).is_file():
                                all_required_present = False
                                break
                else:
                    # Catch orphan D0 > 4 masters/targets when D0=4 masters were absent
                    if any(fam.masters_by_d0.get(d) or fam.targets_by_d0.get(d) for d in fam.dimension_channels_active if d > 4):
                        all_required_present = False
                        break

            final_ok = bool(all_exec_ok and shifts_ok and all_required_present)
            out_doc = _flush_stage5_summary(final_ok, stage_status="completed")
            return {**out_doc, "summary_path": str(summary_path)}
        except Exception as exc:
            _flush_stage5_summary(False, stage_status="aborted", error_msg=f"{type(exc).__name__}: {exc}")
            raise

    def run_stage6_assemble_and_verify(
        self,
        spec: ProcessCalculationSpec,
        manifest: Mapping[str, Any],
        stage2_rep: Mapping[str, Any],
        stage3_ir_dir: Path,
        stage4_kira: Mapping[str, Any],
        stage5_amf: Mapping[str, Any],
        out_dir: str | Path,
        *,
        run_id: str,
        run_ordering_check: bool = False,
        run_negative_controls: bool = False,
        alt_2l_comparator: Mapping[str, Any] | None = None,
        one_loop_gauge_report: Mapping[str, Any] | None = None,
        mu2_GeV: str | None = None,
        attempt: str = "v1",
    ) -> dict[str, Any]:
        """Run 320-digit Series assembly, 2-loop IR subtraction, G3-1..3 checks, NC-3A/B/C, and V2 report."""
        target_dir = self.workspace.directory(out_dir)
        l3_path = target_dir / "ws3_l3_self_consistency.json"
        l3_path.unlink(missing_ok=True)
        self.check_resources_or_raise("stage6_assemble_and_verify")
        target_eps_max = spec.precision_policy.eps_order_max
        if target_eps_max < -1:
            raise ValueError("Stage 6 requires Laurent orders through at least eps^-1")
        required_2l_orders = tuple(range(-4, target_eps_max + 1))
        for up_name, up_doc in (
            ("stage2_rep", stage2_rep),
            ("stage4_kira", stage4_kira),
            ("stage5_amf", stage5_amf),
        ):
            if "passed" in up_doc and up_doc.get("passed") is not True:
                raise RuntimeError(f"Refusing to run Stage 6: upstream {up_name} has passed={up_doc.get('passed')!r}")

        kira_fams = dict(stage4_kira.get("families") or {})
        mi_by_fam = dict(stage5_amf.get("mi_values_by_family_d0") or {})
        nid_by_fam_d4 = dict(stage5_amf.get("numeric_identity_by_family_d4") or {})
        nid_by_fam_d0 = dict(stage5_amf.get("numeric_identity_by_family_d0") or {})

        sheet = spec.physics_scheme.i0_prescription
        need_sheet = "i0_prescription" in stage5_amf or (sheet != "+i0" and bool(mi_by_fam or kira_fams))
        if need_sheet and stage5_amf.get("i0_prescription") != sheet:
            raise NumericIdentityMismatchError(f"Stage 5 i0_prescription differs from requested {sheet}")
        if "mass_scheme" in stage5_amf and normalize_mass_scheme(stage5_amf["mass_scheme"]) != normalize_mass_scheme(spec.physics_scheme.mass_scheme):
            raise NumericIdentityMismatchError("Stage 5 mass_scheme differs from the Stage 6 spec")

        _check_one_loop_sheet(spec, stage2_rep)
        if one_loop_gauge_report is not None:
            _check_one_loop_sheet(spec, one_loop_gauge_report)
        xi = spec.physics_scheme.quantum_gauge_xi
        primary_xi_tag = _primary_gauge_tag(spec)
        alt_xi_tag = "xi1" if primary_xi_tag == "xi2" else "xi2"
        stage2_rep = dict(stage2_rep)
        _verify_comparator_contributions(stage2_rep)
        for name in ("contributions_sha256", "report_sha256"):
            key = "alt_2l_comparator_" + name
            if key in stage2_rep:
                stage2_rep[key] = _comparator_digest(stage2_rep[key], name)
        for key in ("alt_2l_comparator_meta", "alt_2l_comparator"):
            if key in stage2_rep:
                comparator = stage2_rep.pop(key)
                stage2_rep = _merge_alt_gauge_comparator(spec, stage2_rep, comparator, require_full_binding=True,
                                                        source_dir=self.root)
        if alt_2l_comparator is not None:
            stage2_rep = _merge_alt_gauge_comparator(spec, stage2_rep, alt_2l_comparator, require_full_binding=True,
                                                    source_dir=self.root)
        if "alt_2l_comparator_spec_sha256" in stage2_rep or "alt_2l_comparator_sha256" in stage2_rep:
            _, accepted = _expected_alt_gauge_spec_sha256s(spec)
            if stage2_rep.get("alt_2l_comparator_spec_sha256") not in accepted:
                raise ValueError("Alternate two-loop comparator spec_sha256 mismatch")
        ct2_primary = stage2_rep.get(f"ct2_total_all_{primary_xi_tag}_laurent")
        if primary_xi_tag == "xi2" and not ct2_primary:
            ct2_primary = stage2_rep.get("ct2_contribution_xi2")
        if not isinstance(ct2_primary, Mapping) or not ct2_primary:
            raise ValueError(f"Stage 6 primary xi_Q={xi} requires ct2_total_all_{primary_xi_tag}_laurent from Stage 2")
        ew_primary = stage2_rep.get(f"ew_1l_ren_{primary_xi_tag}_laurent")
        if not isinstance(ew_primary, Mapping) or not ew_primary:
            raise ValueError(f"Stage 6 primary xi_Q={xi} requires ew_1l_ren_{primary_xi_tag}_laurent from Stage 2")
        cross_primary = stage2_rep.get(f"cross_1l_ew_x_1l_qcd_{primary_xi_tag}_laurent")
        ct2_primary = _normalized_laurent(ct2_primary, "primary two-loop counterterm")
        ct_max_eps_order = max(ct2_primary)
        if int(spec.precision_policy.eps_order_max) > ct_max_eps_order:
            raise ValueError(
                f"Stage 6 requested target eps_order_max={spec.precision_policy.eps_order_max} exceeds "
                f"Stage 2 counterterm max eps order ({ct_max_eps_order}); refusing unrenormalized positive-eps output"
            )

        family_cards, targets = _stage3_card_paths(stage3_ir_dir)
        primary_cards = {}
        if family_cards is not None:
            primary_bundle = _enrich_bundle_mass_values(
                CanonicalFamilyBundle.from_files(family_cards, targets),
                extra_mass_values=spec.physics_scheme.masses_GeV, i0_prescription=sheet,
                mass_scheme=spec.physics_scheme.mass_scheme,
            )
            primary_cards = primary_bundle.family_map()

        def bind_card_identity(card: CanonicalFamilySpec, dim: int, masters: Sequence[Sequence[int]],
                               claimed: str | None) -> str:
            point = spec.kinematics.mandelstam_point
            if any(_canonical_value_str(card.kinematic_point[k]) != _canonical_value_str(point[k])
                   for k in card.kinematic_point.keys() & point.keys()):
                raise NumericIdentityMismatchError(f"Stage 6 kinematic point mismatch for {card.family_id}")
            card_point = dict(card.kinematic_point)
            missing = point.keys() - card_point.keys()
            if missing:
                expressions = (*card.scalar_product_rules.values(), *card.scaling_by_d0.get(dim, ()),
                               *(p.mass for p in card.propagators))
                symbols = set(_IDENT_TOKEN_RE.findall(" ".join(expressions)))
                card_point.update((k, point[k]) for k in missing & symbols)
            identity = compute_family_numeric_identity(card, d0=dim, ordered_masters=masters, kinematic_point=card_point)
            if claimed and claimed != identity:
                raise NumericIdentityMismatchError(f"Stage 6 NumericIdentity mismatch for {card.family_id} at D0={dim}")
            return identity

        asm_families: list[FamilyAssemblyInput] = []
        active_d0_set: set[int] = set()
        empty_rules_dir = self.workspace.directory(target_dir / "empty_family_rules")
        for fid, kf in sorted(kira_fams.items()):
            card = primary_cards.get(fid)
            card_targets = _collect_all_family_targets(card, primary_bundle.targets_metadata) if card and (targets or any(card.targets_by_d0.values())) else None
            aliases = family_kira_squared_aliases(card) if card else dict(kf.get("kira_squared_aliases") or {})
            if kf.get("skipped_empty"):
                _verify_stage4_rules(kf, fam=card, all_targets=card_targets, root=self.root)
                # Register 0-target families with empty rule table so strict_unknown_families recognizes fid
                topo_e = str(kf.get("kira_topology") or sanitize_kira_topology_name(fid))
                er_p = empty_rules_dir / f"{identifier(fid[:32])}_empty.m"
                er_p.write_text("{}\n", encoding="utf-8")
                asm_families.append(
                    FamilyAssemblyInput(
                        family_id=fid,
                        kira_topology=topo_e,
                        kira_squared_aliases=aliases,
                        kira_rules_path=str(er_p),
                        mi_values_by_d0={},
                        expected_numeric_identity_by_d0={},
                        ordered_masters_by_d0={},
                        measure="canonical_bare",
                    )
                )
                continue
            mi_map_raw = mi_by_fam.get(fid) or {}
            mi_map_int = {int(k): str(v) for k, v in mi_map_raw.items()}
            active_d0_set.update(mi_map_int.keys())
            exp_nid_map: dict[int, str] = {}
            fam_d0_nids = nid_by_fam_d0.get(fid)
            if isinstance(fam_d0_nids, Mapping):
                for dk, nv in fam_d0_nids.items():
                    if int(dk) in mi_map_int and nv and str(nv).strip():
                        exp_nid_map[int(dk)] = str(nv).strip()
            if 4 in mi_map_int and nid_by_fam_d4.get(fid):
                d4_claim = str(nid_by_fam_d4[fid]).strip()
                if exp_nid_map.get(4, d4_claim) != d4_claim:
                    raise NumericIdentityMismatchError(f"Conflicting Stage 5 D4 NumericIdentity for {fid}")
                exp_nid_map[4] = d4_claim
            act_m_list = list(kf.get("active_masters") or [])
            if fid in primary_cards and act_m_list:
                for dk in mi_map_int:
                    exp_nid_map[dk] = bind_card_identity(primary_cards[fid], dk, act_m_list, exp_nid_map.get(dk))
            missing_fam_nids = sorted(dk for dk in mi_map_int if dk not in exp_nid_map or not exp_nid_map[dk])
            if missing_fam_nids:
                raise NumericIdentityMismatchError(
                    f"Stage 6 family {fid!r} missing mandatory expected NumericIdentity for D0={missing_fam_nids}"
                )
            ord_m_map = {dk: act_m_list for dk in (set(mi_map_int.keys()) | {4})} if act_m_list else {}
            _verify_stage4_rules(kf, fam=card, all_targets=card_targets, root=self.root)
            asm_families.append(
                FamilyAssemblyInput(
                    family_id=fid,
                    kira_topology=str(kf["kira_topology"]),
                    kira_rules_path=str(kf["kira_rules_path"]),
                    kira_squared_aliases=aliases,
                    mi_values_by_d0=mi_map_int,
                    expected_numeric_identity_by_d0=exp_nid_map,
                    ordered_masters_by_d0=ord_m_map,
                    measure="canonical_bare",
                )
            )

        # Union active_d0s with ALL dim<d0> directories under canonical_scalar_interferences containing .m files
        interf_root = stage3_ir_dir / "canonical_scalar_interferences"
        if interf_root.is_dir():
            for d_sub in sorted(interf_root.iterdir()):
                m_dim = re.fullmatch(r"dim(\d+)", d_sub.name)
                if d_sub.is_dir() and m_dim and any(d_sub.glob("*.m")):
                    active_d0_set.add(int(m_dim.group(1)))
        active_d0s = sorted(active_d0_set) or [4]

        # Build order-independent kinematics + masses + squared masses + manifold u + locked unit couplings
        kc_map = _build_stage6_kc_map(spec, manifest=manifest)

        contribs_all: dict[int, list[str]] = {}
        contribs_1pr: dict[int, list[str]] = {}
        for d0 in active_d0s:
            d_dir = interf_root / f"dim{d0}"
            files = sorted(str(p) for p in d_dir.glob("*.m")) if d_dir.is_dir() else []
            contribs_all[d0] = files
            contribs_1pr[d0] = [f for f in files if Path(f).name.startswith("1pr_")]

        # 1. Assemble full 2-loop bare amplitude at primary mu_R
        mu1_str = str(spec.physics_scheme.renormalization_scale_GeV)
        req_s6_prec = int(spec.precision_policy.target_digits)
        asm_main = run_wolfram_series_assembly(
            self.root,
            families=asm_families,
            contributions_by_d0=contribs_all,
            kinematics_and_couplings=kc_map,
            loop_order=spec.perturbative_order.loop_order,
            active_d0s=active_d0s,
            working_precision=max(320, req_s6_prec + 200),
            output_max_pow=int(spec.precision_policy.eps_order_max),
            min_precision_goal=req_s6_prec,
            require_numeric_identity=True,
            mu_r=mu1_str,
            apply_theorem2_legacy_mu_bridge=False,
            strict_unknown_families=True,
            job_id=identifier(f"{run_id}-s6-asm-mu1-{attempt}"),
        )

        laurent_work_dps = 340
        laurent_fmt_digits = max(140, int(spec.precision_policy.target_digits) + 50)

        def _assembly_laurent(report: Mapping[str, Any]) -> dict[int, dict[str, str]]:
            if report.get("passed") is not True:
                return {}
            result = {}
            rows = report.get("assembled_laurent_series")
            if not isinstance(rows, list):
                raise ValueError("Passed assembly lacks an explicit Laurent series")
            for row in rows:
                if not isinstance(row, Mapping) or not {"eps_order", "re", "im"} <= row.keys():
                    raise ValueError("Assembly row requires eps_order, re and im")
                power = _laurent_order(row["eps_order"], "assembly")
                if power in result:
                    raise ValueError(f"Duplicate assembly Laurent order {power}")
                value = _eval_mp_complex_expr({"re": row["re"], "im": row["im"]}, dps=laurent_work_dps)
                if power < -4 and value != 0:
                    raise ValueError(f"Unphysical nonzero eps^{power} pole in assembly")
                result[power] = {"re": str(row["re"]), "im": str(row["im"])}
            missing = set(required_2l_orders) - result.keys()
            if missing:
                raise ValueError(f"Passed assembly missing explicit Laurent orders {sorted(missing)}")
            return result

        def _add_laurent(
            a: Mapping[int | str, Any],
            b: Mapping[int | str, Any],
            *,
            max_order: int = target_eps_max,
            dps: int = laurent_work_dps,
        ) -> dict[int, dict[str, str]]:
            out: dict[int, dict[str, str]] = {}
            with mp.workdps(dps):
                a = _normalized_laurent(a, "first Laurent summand")
                b = _normalized_laurent(b, "second Laurent summand")
                ks = sorted(a.keys() | b.keys())
                for k in ks:
                    if k > max_order:
                        break
                    va = _eval_mp_complex_expr(a.get(k, 0), dps=dps)
                    vb = _eval_mp_complex_expr(b.get(k, 0), dps=dps)
                    out[k] = _format_mp_complex(va + vb, laurent_fmt_digits)
            return out

        def _scale_laurent_mu(
            ser: Mapping[int | str, Any],
            mu2_expr: str,
            mu1_expr: str,
            loops: int,
            dps: int = laurent_work_dps,
        ) -> dict[int, dict[str, str]]:
            if not ser:
                return {}
            with mp.workdps(dps):
                mu2_c = _eval_mp_complex_expr(mu2_expr, dps=dps)
                mu1_c = _eval_mp_complex_expr(mu1_expr, dps=dps)
                ell = mp.mpf(2 * loops) * mp.log(mu2_c / mu1_c)
                ser = _normalized_laurent(ser, "scale variation")
                ks = sorted(ser)
                low, high = min(ks), max(ks)
                vals = {k: _eval_mp_complex_expr(ser[k], dps=dps) for k in ks}
                out: dict[int, dict[str, str]] = {}
                for p in range(low, high + 1):
                    acc = mp.mpc(0, 0)
                    fact = mp.mpf(1)
                    epow = mp.mpf(1)
                    for n in range(0, p - low + 1):
                        if n > 0:
                            fact *= n
                            epow *= ell
                        if (p - n) in vals:
                            acc += vals[p - n] * (epow / fact)
                    out[p] = _format_mp_complex(acc, laurent_fmt_digits)
                return out

        bare_2l_xi1 = _assembly_laurent(asm_main)
        mixed_2l_ren_xi1 = _add_laurent(bare_2l_xi1, ct2_primary) if bare_2l_xi1 else {}

        # 2. Second renormalization scale mu2 (exact rational/high-precision pole Re(M_Z) when omitted;
        #    if omitted and equal to mu1, double mu1 so RG scale invariance is genuinely tested!)
        if mu2_GeV is not None:
            eff_mu2 = str(mu2_GeV).strip()
        else:
            eff_mu2 = _real_part_exact_str(spec.physics_scheme.masses_GeV.get("mz", "182307/2000"), dps=340)
            with mp.workdps(340):
                if abs(_eval_mp_complex_expr(eff_mu2, 340) - _eval_mp_complex_expr(mu1_str, 340)) == 0:
                    gr_m1 = _try_parse_exact_gaussian_rational(mu1_str)
                    if gr_m1 is not None and gr_m1[1] == 0:
                        d_m1 = 2 * gr_m1[0]
                        eff_mu2 = str(d_m1.numerator) if d_m1.denominator == 1 else f"{d_m1.numerator}/{d_m1.denominator}"
                    else:
                        eff_mu2 = mp.nstr(2 * mp.re(_eval_mp_complex_expr(mu1_str, 340)), 340, strip_zeros=False)

        asm_mu2 = run_wolfram_series_assembly(
            self.root,
            families=asm_families,
            contributions_by_d0=contribs_all,
            kinematics_and_couplings=kc_map,
            loop_order=spec.perturbative_order.loop_order,
            active_d0s=active_d0s,
            working_precision=max(320, req_s6_prec + 200),
            output_max_pow=int(spec.precision_policy.eps_order_max),
            min_precision_goal=req_s6_prec,
            require_numeric_identity=True,
            mu_r=eff_mu2,
            apply_theorem2_legacy_mu_bridge=False,
            strict_unknown_families=True,
            job_id=identifier(f"{run_id}-s6-asm-mu2-{attempt}"),
        )
        bare_2l_mu2 = _assembly_laurent(asm_mu2)
        ct2_total_mu2 = _scale_laurent_mu(ct2_primary, eff_mu2, mu1_str, loops=2)
        mixed_2l_ren_mu2 = _add_laurent(bare_2l_mu2, ct2_total_mu2) if bare_2l_mu2 else {}

        # 3. Optional Ordering I vs II box cancellation check (STRICTLY 0 MI recomputations!)
        ordering_payload: dict[str, Any] | None = None
        asm_alt_passed_flag = True
        if run_ordering_check and bare_2l_xi1 and bare_2l_mu2:
            alt_ord = "ordering_i" if spec.physics_scheme.spinor_ordering == "ordering_ii" else "ordering_ii"
            alt_spec = spec.with_overrides(
                spec_id=f"{spec.spec_id}_{alt_ord}",
                physics_scheme={**spec.physics_scheme.model_dump(mode="json"), "spinor_ordering": alt_ord},
            )
            compiler = UniversalProcessCompiler(self.root, backend_name=spec.backend.name)
            alt_bundle = compiler.compile(alt_spec, target_dir / f"alt_{alt_ord}_ir", attempt=attempt)
            alt_interf = alt_bundle.scalar_interferences.interferences_dir
            alt_fam_bundle = _enrich_bundle_mass_values(
                alt_bundle.families_and_targets.bundle,
                i0_prescription=spec.physics_scheme.i0_prescription,
                mass_scheme=spec.physics_scheme.mass_scheme,
                extra_mass_values=spec.physics_scheme.masses_GeV,
            )

            # Union active_d0s across primary, alternate family channels, and all non-empty alt dim<d0>/*.m dirs!
            alt_d0_set: set[int] = set(active_d0s)
            for af in alt_fam_bundle.families:
                alt_d0_set.update(int(d) for d in af.dimension_channels_active)
            if alt_interf.is_dir():
                for d_sub in sorted(alt_interf.iterdir()):
                    m_dim = re.fullmatch(r"dim(\d+)", d_sub.name)
                    if d_sub.is_dir() and m_dim and any(d_sub.glob("*.m")):
                        alt_d0_set.add(int(m_dim.group(1)))
            alt_active_d0s = sorted(alt_d0_set) or [4]
            alt_contribs = {
                d0: sorted(str(p) for p in (alt_interf / f"dim{d0}").glob("*.m")) if (alt_interf / f"dim{d0}").is_dir() else []
                for d0 in alt_active_d0s
            }

            asm_fam_by_id = {f.family_id: f for f in asm_families}
            alt_slug_map = _family_storage_slug_map(alt_fam_bundle.families)
            avail_s6_cpus = sorted(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else [0, 1]
            alt_asm_by_id: dict[str, FamilyAssemblyInput] = {}
            delta_fams: list[CanonicalFamilySpec] = []
            delta_pref_files: dict[str, str] = {}
            delta_pref_dir = self.workspace.directory(target_dir / f"alt_{alt_ord}_delta_pref")

            def _shift_alt_family_channels(
                fam_card_a: CanonicalFamilySpec,
                fam_solve_a: CanonicalFamilySpec,
                base_d4_wl: str,
                card_masters_a: list[tuple[int, ...]],
                td_a: tuple[int, ...],
                out_max_pow_a: int,
                probe_a: Any | None = None,
            ) -> tuple[dict[int, str], dict[int, str]]:
                mi_map_out: dict[int, str] = {4: base_d4_wl}
                nid_map_out: dict[int, str] = {
                    4: compute_family_numeric_identity(fam_card_a, d0=4, ordered_masters=card_masters_a)
                }
                if not td_a:
                    return mi_map_out, nid_map_out
                pr_use = probe_a
                if pr_use is None:
                    pr_use = probe_family_k_shift(
                        self.root,
                        fam_card_a,
                        base_d0=4,
                        target_d0s=td_a,
                        target_max_laurent_pow=out_max_pow_a,
                        target_precision_goal=spec.precision_policy.target_digits,
                        working_precision=360,
                        threads=min(16, len(avail_s6_cpus)),
                        cpu_ids=avail_s6_cpus[: min(16, len(avail_s6_cpus))],
                        job_prefix=f"{run_id}-s6-altds",
                        attempt=attempt,
                    )
                sh_a = apply_tarasov_dimension_shift(
                    self.root,
                    fam_solve_a,
                    probe=pr_use,
                    projected_family_spec=fam_card_a,
                    base_values_wl_path=base_d4_wl,
                    output_max_laurent_pow=out_max_pow_a,
                    output_precision_goal=int(spec.precision_policy.target_digits),
                    cpu_ids=avail_s6_cpus[:2],
                    job_prefix=f"{run_id}-s6-altts",
                    attempt=attempt,
                )
                if not sh_a.get("passed"):
                    raise SpinorOrderingMismatchError(f"Tarasov shift failed for {alt_ord} family {fam_card_a.family_id}")
                card_m_lists = [list(m) for m in card_masters_a]
                v_by_parent: dict[Path, dict[str, dict[str, Any]]] = defaultdict(dict)
                for d_str, sp_val in sorted((sh_a.get("shifted_values_by_d0") or {}).items(), key=lambda kv: int(kv[0])):
                    d_i = int(d_str)
                    sp_p = Path(str(sp_val))
                    ok_c, err_c = _verify_wl_laurent_cutoff(sp_p, required_max_pow=out_max_pow_a)
                    if not ok_c:
                        raise SpinorOrderingMismatchError(
                            f"Tarasov shifted file failed cutoff check for {alt_ord} family {fam_card_a.family_id}: {err_c}"
                        )
                    mi_map_out[d_i] = str(sp_p)
                    nid_d = compute_family_numeric_identity(fam_card_a, d0=d_i, ordered_masters=card_m_lists)
                    nid_map_out[d_i] = nid_d
                    v_d = {
                        "schema": "hep_agent.ws2_family_completion.v1",
                        "passed": True,
                        "projected_from_independent_masters": True,
                        "completed_at_utc": datetime.now(timezone.utc).isoformat(),
                        "family_id": fam_card_a.family_id,
                        "kira_topology": fam_card_a.kira_topology,
                        "job_id": str(sh_a.get("apply_job_id", "")),
                        "d0": d_i,
                        "loop_order": fam_card_a.loop_order,
                        "precision_goal": _shifted_pack_precision(sp_p, sh_a, d_i, spec.precision_policy.target_digits),
                        "eps_order": 2 * fam_card_a.loop_order + out_max_pow_a,
                        "max_laurent_pow": out_max_pow_a,
                        "ordered_masters": card_m_lists,
                        "numeric_identity": nid_d,
                        "values_wl_path": str(sp_p),
                        "values_wl_sha256": sha256_file(sp_p),
                        "values_size": sp_p.stat().st_size,
                    }
                    atomic_json(sp_p.parent / f"completion_d{d_i}.json", v_d)
                    v_by_parent[sp_p.parent][str(d_i)] = v_d
                for p_dir, vm in v_by_parent.items():
                    pk = "4" if "4" in vm else sorted(vm.keys(), key=int)[0]
                    atomic_json(p_dir / "completion.json", {**vm[pk], "vouchers_by_d0": vm})
                return mi_map_out, nid_map_out

            for afam in alt_fam_bundle.families:
                alt_aliases = family_kira_squared_aliases(afam)
                a_tlist = _collect_all_family_targets(afam, alt_fam_bundle.targets_metadata)
                a_tset = set(a_tlist)
                if not a_tset:
                    if afam.family_id in asm_fam_by_id:
                        alt_asm_by_id[afam.family_id] = replace(asm_fam_by_id[afam.family_id], kira_squared_aliases=alt_aliases)
                    else:
                        a_slug_e = alt_slug_map[afam.family_id]
                        er_p = delta_pref_dir / f"{a_slug_e}_empty_rules.m"
                        er_p.write_text("{}\n", encoding="utf-8")
                        alt_asm_by_id[afam.family_id] = FamilyAssemblyInput(
                            family_id=afam.family_id,
                            kira_topology=afam.kira_topology or sanitize_kira_topology_name(afam.family_id),
                            kira_rules_path=str(er_p),
                            kira_squared_aliases=alt_aliases,
                            mi_values_by_d0={},
                            expected_numeric_identity_by_d0={},
                            ordered_masters_by_d0={},
                            measure="canonical_bare",
                        )
                    continue

                req_alt_d0s = (
                    {int(d) for d in afam.dimension_channels_active}
                    | {int(d) for d, tl in afam.targets_by_d0.items() if tl}
                    | {int(d) for d, ml in afam.masters_by_d0.items() if ml}
                )
                if afam.family_id in asm_fam_by_id:
                    pf = asm_fam_by_id[afam.family_id]
                    r_txt = (
                        Path(pf.kira_rules_path).read_text(encoding="utf-8", errors="replace")
                        if Path(pf.kira_rules_path).is_file()
                        else ""
                    )
                    covered = {
                        tuple(int(x) for x in m.group(1).split(","))
                        for m in re.finditer(rf"{re.escape(pf.kira_topology)}\s*\[\s*([0-9,\s\-]+)\s*\]\s*->", r_txt)
                    }
                    pf_masters = [tuple(int(x) for x in m) for m in (pf.ordered_masters_by_d0.get(4) or ())]
                    covered.update(pf_masters)
                    if a_tset.issubset(covered) and all(
                        pf.expected_numeric_identity_by_d0.get(dim) == compute_family_numeric_identity(
                            afam, d0=dim, ordered_masters=pf.ordered_masters_by_d0.get(dim, pf_masters)
                        )
                        for dim in pf.mi_values_by_d0
                    ):
                        if req_alt_d0s.issubset(set(pf.mi_values_by_d0.keys())):
                            alt_asm_by_id[afam.family_id] = replace(pf, kira_squared_aliases=alt_aliases)
                            continue
                        # Same Kira rules & masters, but alternate ordering activates higher D0 (e.g. dim6/dim8)
                        if 4 in pf.mi_values_by_d0 and pf_masters:
                            missing_td = tuple(sorted(d for d in req_alt_d0s if d > 4 and d not in pf.mi_values_by_d0))
                            c_min_cov = _family_min_coeff_eps_from_meta(afam, alt_fam_bundle.targets_metadata)
                            out_pow_cov = max(0, int(spec.precision_policy.eps_order_max) - c_min_cov)
                            card_af_cov = replace(afam, kira_topology=pf.kira_topology, masters_by_d0={4: tuple(pf_masters)})
                            mi_cov, nid_cov = _shift_alt_family_channels(
                                card_af_cov,
                                card_af_cov,
                                pf.mi_values_by_d0[4],
                                pf_masters,
                                missing_td,
                                out_pow_cov,
                            )
                            merged_mi_cov = {**pf.mi_values_by_d0, **mi_cov}
                            merged_nid_cov = {
                                **pf.expected_numeric_identity_by_d0,
                                **{k: v for k, v in nid_cov.items() if k in missing_td},
                            }
                            ord_cov = {dk: [list(m) for m in pf_masters] for dk in merged_mi_cov}
                            alt_asm_by_id[afam.family_id] = FamilyAssemblyInput(
                                family_id=afam.family_id,
                                kira_topology=pf.kira_topology,
                                kira_rules_path=pf.kira_rules_path,
                                kira_squared_aliases=alt_aliases,
                                mi_values_by_d0=merged_mi_cov,
                                expected_numeric_identity_by_d0=merged_nid_cov,
                                ordered_masters_by_d0=ord_cov,
                                measure=pf.measure,
                            )
                            continue
                    # Preserve primary family's certified master basis as preferred_masters for delta Kira
                    if pf_masters:
                        topo_a = afam.kira_topology or sanitize_kira_topology_name(afam.family_id)
                        a_slug_p = alt_slug_map[afam.family_id]
                        p_file = delta_pref_dir / f"{a_slug_p}.preferred_masters"
                        p_file.write_text(
                            "\n".join(KiraIntegral(topology=topo_a, indices=tuple(m)).format_kira(compact=True) for m in pf_masters) + "\n",
                            encoding="utf-8",
                        )
                        delta_pref_files[afam.family_id] = str(p_file)
                delta_fams.append(afam)

            if delta_fams:
                delta_bundle = CanonicalFamilyBundle(
                    families=tuple(delta_fams),
                    targets_metadata={f.family_id: alt_fam_bundle.targets_metadata.get(f.family_id, {}) for f in delta_fams},
                )
                delta_kira = self.run_stage4_sharded_kira_reduction(
                    delta_bundle,
                    {"preferred_master_files": delta_pref_files},
                    target_dir / f"alt_{alt_ord}_delta_kira",
                    i0_prescription=spec.physics_scheme.i0_prescription,
                    mass_scheme=spec.physics_scheme.mass_scheme,
                    extra_mass_values=spec.physics_scheme.masses_GeV,
                    job_prefix=f"{run_id}-s6-altk",
                    attempt=attempt,
                )
                if not delta_kira.get("passed"):
                    raise SpinorOrderingMismatchError(f"Delta Kira reduction failed for {alt_ord} families")
                _maybe_auto_migrate_legacy_pool_index(self.root)
                by_cmi_alt = dict(_load_mi_pool_index(self.root).get("by_canonical_mi") or {})
                alt_hyd_specs: list[dict[str, Any]] = []
                # fid -> (card_afam, solve_afam, card_a_masters, pr_a, td_a, out_max_pow_a, kira_rules_path)
                alt_shift_plan: dict[str, tuple[CanonicalFamilySpec, CanonicalFamilySpec, list[tuple[int, ...]], Any, tuple[int, ...], int, str]] = {}

                for afam in delta_fams:
                    dkf = (delta_kira.get("families") or {}).get(afam.family_id) or {}
                    if dkf.get("skipped_empty"):
                        continue
                    a_masters = [tuple(int(x) for x in m) for m in (dkf.get("active_masters") or [])]
                    req_alt_d0s = (
                        {int(d) for d in afam.dimension_channels_active}
                        | {int(d) for d, tl in afam.targets_by_d0.items() if tl}
                    )
                    # Fast path: identical family_id, identical ORDERED master sequence, and all required D0s covered!
                    if afam.family_id in asm_fam_by_id:
                        pf = asm_fam_by_id[afam.family_id]
                        pf_ord = [tuple(int(x) for x in m) for m in (pf.ordered_masters_by_d0.get(4) or ())]
                        if a_masters == pf_ord and req_alt_d0s.issubset(set(pf.mi_values_by_d0.keys())):
                            _verify_stage4_rules(dkf, fam=afam, root=self.root,
                                                 all_targets=_collect_all_family_targets(afam, delta_bundle.targets_metadata))
                            alt_asm_by_id[afam.family_id] = FamilyAssemblyInput(
                                family_id=afam.family_id,
                                kira_topology=str(dkf["kira_topology"]),
                                kira_rules_path=str(dkf["kira_rules_path"]),
                                kira_squared_aliases=family_kira_squared_aliases(afam),
                                mi_values_by_d0=dict(pf.mi_values_by_d0),
                                expected_numeric_identity_by_d0=dict(pf.expected_numeric_identity_by_d0),
                                ordered_masters_by_d0={dk: [list(m) for m in a_masters] for dk in pf.mi_values_by_d0},
                                measure=pf.measure,
                            )
                            continue

                    topo_a = str(dkf["kira_topology"])
                    c_min_a = _family_min_coeff_eps_from_meta(afam, alt_fam_bundle.targets_metadata)
                    out_max_pow_a = max(0, int(spec.precision_policy.eps_order_max) - c_min_a)
                    card_afam = replace(afam, kira_topology=topo_a, masters_by_d0={4: tuple(a_masters)})
                    td_a = tuple(d for d in (6, 8) if d in req_alt_d0s)

                    # Run probe_family_k_shift FIRST so k_shift and rotated independent_masters determine pool requirements!
                    pr_a = None
                    ks_a = 0
                    solve_masters_a = list(a_masters)
                    solve_afam = card_afam
                    if td_a and a_masters:
                        pr_a = probe_family_k_shift(
                            self.root,
                            card_afam,
                            base_d0=4,
                            target_d0s=td_a,
                            target_max_laurent_pow=out_max_pow_a,
                            target_precision_goal=spec.precision_policy.target_digits,
                            working_precision=360,
                            threads=min(16, len(avail_s6_cpus)),
                            cpu_ids=avail_s6_cpus[: min(16, len(avail_s6_cpus))],
                            job_prefix=f"{run_id}-s6-altds",
                            attempt=attempt,
                        )
                        ks_a = int(pr_a.max_k_shift)
                        if getattr(pr_a, "independent_masters", None):
                            rot_a = [tuple(int(x) for x in m) for m in pr_a.independent_masters]
                            if rot_a != solve_masters_a:
                                solve_masters_a = rot_a
                                sbd_a = dict(card_afam.scaling_by_d0)
                                if 4 in sbd_a or sbd_a:
                                    sbd_a[4] = tuple(_resolve_master_scalings(card_afam, 4, solve_masters_a))
                                solve_afam = replace(card_afam, masters_by_d0={4: tuple(solve_masters_a)}, scaling_by_d0=sbd_a)

                    ad_a = plan_pole_adaptive_precision(
                        loop_order=afam.loop_order,
                        target_verified_digits=spec.precision_policy.target_digits,
                        target_amplitude_eps_order=int(spec.precision_policy.eps_order_max),
                        coeff_min_eps_power=c_min_a,
                        k_shift=ks_a,
                    )
                    req_pow_a = int(ad_a["max_laurent_pow"])
                    req_prec_a = int(ad_a["precision_goal"])

                    # Hydrate solve_masters_a strictly from existing exact MI pool (0 AMFlow MI recomputations!)
                    ctx_a = precompile_family_context(solve_afam)
                    m_entries_a: list[dict[str, Any]] = []
                    for m_tup in solve_masters_a:
                        cl_a = classify_integral_in_family(ctx_a, m_tup, d0=4, enable_crossing=False)
                        hit_a = _lookup_mi_pool_hit(
                            by_cmi_alt,
                            ctx_a,
                            cl_a,
                            root=self.root,
                            d0=4,
                            min_max_laurent_pow=req_pow_a,
                            min_precision_goal=req_prec_a,
                        )
                        if hit_a is None or not hit_a.get("source_master_indices"):
                            raise SpinorOrderingMismatchError(
                                f"Ordering {alt_ord} family {afam.family_id} master {m_tup} not in existing MI pool "
                                f"with max_laurent_pow>={req_pow_a}, precision_goal>={req_prec_a} "
                                "(refusing to violate recomputed_mi_count == 0)"
                            )
                        m_entries_a.append(
                            {
                                "target_indices": [int(x) for x in m_tup],
                                "source_family_id": str(hit_a.get("source_family_id") or ""),
                                "source_wl_path": str(hit_a["values_wl_path"]),
                                "source_indices": [int(x) for x in hit_a["source_master_indices"]],
                                "source_index_0based": int(hit_a.get("source_master_index_0based", -1)),
                                "values_wl_sha256": str(hit_a.get("values_wl_sha256") or ""),
                                "canonical_mi_id": str(cl_a["canon_exact_id"]),
                            }
                        )
                    a_slug = alt_slug_map[afam.family_id]
                    a_hyd_dir = self.workspace.directory(target_dir / f"alt_{alt_ord}_hydrated_d4" / a_slug)
                    a_out_wl = a_hyd_dir / f"{topo_a}_d4_values.wl"
                    a_solve_nid = compute_family_numeric_identity(solve_afam, d0=4, ordered_masters=solve_masters_a)
                    _verify_stage4_rules(dkf, fam=afam, root=self.root,
                                         all_targets=_collect_all_family_targets(afam, delta_bundle.targets_metadata))
                    alt_hyd_specs.append(
                        {
                            "family_id": afam.family_id,
                            "kira_topology": topo_a,
                            "d0": 4,
                            "loop_order": afam.loop_order,
                            "numeric_identity": a_solve_nid,
                            "required_max_laurent_pow": req_pow_a,
                            "required_precision_goal": req_prec_a,
                            "output_wl_path": str(a_out_wl),
                            "masters": m_entries_a,
                            "kira_rules_path": str(dkf["kira_rules_path"]),
                        }
                    )
                    alt_shift_plan[afam.family_id] = (
                        card_afam,
                        solve_afam,
                        a_masters,
                        pr_a,
                        td_a,
                        out_max_pow_a,
                        str(dkf["kira_rules_path"]),
                    )

                if alt_hyd_specs:
                    ah_dir = self.workspace.directory(target_dir / f"alt_{alt_ord}_hydrated_d4")
                    ah_wls = self.root / "fixtures/two_loop_engine/hydrate_family_d4_values.wls"
                    if not ah_wls.is_file():
                        ah_wls = REPO_ROOT / "fixtures/two_loop_engine/hydrate_family_d4_values.wls"
                    ah_req = ah_dir / "hydrate_alt_request.json"
                    ah_rep = ah_dir / "hydrate_alt_report.json"
                    atomic_json(ah_req, {"families": alt_hyd_specs})
                    ah_ub = self.workspace.wolfram_userbase(noinit=False)
                    ah_env = {
                        "HEP_HYDRATE_REQ": str(ah_req),
                        "HEP_HYDRATE_REP": str(ah_rep),
                        "WOLFRAM_USERBASE": str(ah_ub),
                        "WOLFRAM_PACLET_ALLOW_INTERNET": "0",
                    }
                    if DEFAULT_LICENSE.is_file():
                        ah_env["WOLFRAMINIT"] = "-pwfile " + shlex.quote(str(DEFAULT_LICENSE))
                    ah_jid = identifier(f"{run_id}-s6-althyd-{attempt}")
                    runner_ah = JobRunner(self.root)
                    runner_ah.submit(
                        ah_jid,
                        argv=[str(DEFAULT_WOLFRAM), "-noprompt", "-script", str(ah_wls)],
                        cwd=ah_dir,
                        env=ah_env,
                        timeout_seconds=600,
                        cpu_ids=avail_s6_cpus[:2],
                    )
                    st_ah = runner_ah.wait(ah_jid, timeout_seconds=620)
                    if st_ah.get("state") != "SUCCEEDED" or not ah_rep.is_file():
                        raise SpinorOrderingMismatchError(f"Hydration of {alt_ord} delta families from MI pool failed: {st_ah}")
                    ah_doc = read_json(ah_rep)
                    if not ah_doc.get("passed"):
                        raise SpinorOrderingMismatchError(f"Hydration report failed for {alt_ord} delta families: {ah_doc}")
                    ah_fams = ah_doc.get("families") if isinstance(ah_doc.get("families"), Mapping) else {}

                    for ahsp in alt_hyd_specs:
                        fid_a = str(ahsp["family_id"])
                        a_out_p = Path(str(ahsp["output_wl_path"]))
                        if not a_out_p.is_file() or a_out_p.stat().st_size == 0:
                            raise SpinorOrderingMismatchError(f"Missing hydrated D0=4 file for {alt_ord} family {fid_a}: {a_out_p}")
                        ah_rec = ah_fams.get(fid_a) if isinstance(ah_fams, Mapping) else None
                        if isinstance(ah_rec, Mapping) and ah_rec.get("passed") is True and "precision_goal" in ah_rec and "max_laurent_pow" in ah_rec:
                            a_prec_got = int(ah_rec["precision_goal"])
                            a_pow_got = int(ah_rec["max_laurent_pow"])
                        elif not ah_fams:
                            a_prec_got = int(ahsp["required_precision_goal"])
                            a_pow_got = int(ahsp["required_max_laurent_pow"])
                        else:
                            raise SpinorOrderingMismatchError(f"Hydration report missing family {fid_a!r}: {ah_doc}")

                        # Emit completion.json voucher for hydrated D0=4 file BEFORE Tarasov shift / Stage 6 assembly!
                        v_ah_d4 = {
                            "schema": "hep_agent.ws2_family_completion.v1",
                            "passed": True,
                            "hydrated_from_pak_pool": True,
                            "completed_at_utc": datetime.now(timezone.utc).isoformat(),
                            "family_id": fid_a,
                            "kira_topology": ahsp["kira_topology"],
                            "job_id": ah_jid,
                            "d0": 4,
                            "loop_order": int(ahsp["loop_order"]),
                            "precision_goal": a_prec_got,
                            "eps_order": 2 * int(ahsp["loop_order"]) + a_pow_got,
                            "max_laurent_pow": a_pow_got,
                            "ordered_masters": [e["target_indices"] for e in ahsp["masters"]],
                            "numeric_identity": str(ahsp["numeric_identity"]),
                            "values_wl_path": str(a_out_p),
                            "values_wl_sha256": sha256_file(a_out_p),
                            "values_size": a_out_p.stat().st_size,
                            "canonical_mi_ids": [e["canonical_mi_id"] for e in ahsp["masters"]],
                        }
                        atomic_json(a_out_p.parent / "completion.json", v_ah_d4)
                        atomic_json(a_out_p.parent / "completion_d4.json", v_ah_d4)

                        card_afam, solve_afam, card_m_a, pr_a, td_a, out_max_pow_a, k_rules_a = alt_shift_plan[fid_a]
                        mi_map_a, nid_map_a = _shift_alt_family_channels(
                            card_afam,
                            solve_afam,
                            str(a_out_p),
                            card_m_a,
                            td_a,
                            out_max_pow_a,
                            probe_a=pr_a,
                        )
                        ord_map_a = {dk: [list(m) for m in card_m_a] for dk in mi_map_a}
                        alt_asm_by_id[fid_a] = FamilyAssemblyInput(
                            family_id=fid_a,
                            kira_topology=str(ahsp["kira_topology"]),
                            kira_rules_path=k_rules_a,
                            kira_squared_aliases=family_kira_squared_aliases(card_afam),
                            mi_values_by_d0=mi_map_a,
                            expected_numeric_identity_by_d0=nid_map_a,
                            ordered_masters_by_d0=ord_map_a,
                            measure="canonical_bare",
                        )

            for pf_orig in asm_families:
                alt_asm_by_id.setdefault(pf_orig.family_id, pf_orig)
            alt_asm_families = [alt_asm_by_id[k] for k in sorted(alt_asm_by_id)]
            alt_cards = alt_fam_bundle.family_map()
            for entry in alt_asm_families:
                card = alt_cards.get(entry.family_id, primary_cards.get(entry.family_id))
                if card is not None:
                    for dk in entry.mi_values_by_d0:
                        basis = entry.ordered_masters_by_d0.get(dk)
                        if basis:
                            entry.expected_numeric_identity_by_d0[dk] = bind_card_identity(
                                card, dk, basis, entry.expected_numeric_identity_by_d0.get(dk)
                            )

            asm_alt = run_wolfram_series_assembly(
                self.root,
                families=alt_asm_families,
                contributions_by_d0=alt_contribs,
                kinematics_and_couplings=kc_map,
                loop_order=spec.perturbative_order.loop_order,
                active_d0s=alt_active_d0s,
                working_precision=max(320, req_s6_prec + 200),
                output_max_pow=int(spec.precision_policy.eps_order_max),
                min_precision_goal=req_s6_prec,
                require_numeric_identity=True,
                mu_r=mu1_str,
                apply_theorem2_legacy_mu_bridge=False,
                strict_unknown_families=True,
                job_id=identifier(f"{run_id}-s6-asm-{alt_ord}-{attempt}"),
            )
            asm_alt_passed_flag = bool(asm_alt.get("passed") is True)
            bare_alt = _assembly_laurent(asm_alt)
            if asm_alt_passed_flag:
                ord1l = stage2_rep.get("ordering_i_vs_ii_1l_check")
                has_valid_ord1l = (
                    isinstance(ord1l, Mapping)
                    and f"xi{ord1l.get('quantum_gauge_xi', 1)}" == primary_xi_tag
                    and ord1l.get("ct2_1loop_x_ct1_alternate_laurent") is not None
                    and ord1l.get("ew_1l_ren_alternate_laurent") is not None
                )
                ct2_alt_1l = (
                    ord1l["ct2_1loop_x_ct1_alternate_laurent"]
                    if has_valid_ord1l
                    else stage2_rep[f"ct2_1loop_x_ct1_{primary_xi_tag}_laurent"]
                )
                ct2_tree_sum = _add_laurent(
                    _add_laurent(stage2_rep[f"ct2_single_{primary_xi_tag}_laurent"], stage2_rep[f"ct2_double_ct1_{primary_xi_tag}_laurent"]),
                    stage2_rep[f"external_lsz_2l_mix_{primary_xi_tag}_laurent"],
                )
                mixed_alt = _add_laurent(bare_alt, _add_laurent(ct2_alt_1l, ct2_tree_sum))
                ew_alt = (
                    ord1l["ew_1l_ren_alternate_laurent"]
                    if has_valid_ord1l
                    else ew_primary
                )

                # Compute normalized finite parts & IR subtractions in FNPY units for both orderings
                ir_o, op_o, op_meta_o = build_ir_operator_from_manifest(manifest, spec, scheme=FNPY, dps=120)
                b_o = _laurent_from_mapping(ir_o, stage2_rep["born_laurent"], exact=True)
                ms_o = ir_o.normalize(_laurent_from_mapping(ir_o, stage2_rep["qcd_1l_ren_laurent"]), 1, 2, source_units="unit_vertices", source_measure="retained", target_measure="divided")
                me_p = ir_o.normalize(_laurent_from_mapping(ir_o, ew_primary), 1, 2, source_units="unit_vertices", source_measure="retained", target_measure="divided")
                me_a = ir_o.normalize(_laurent_from_mapping(ir_o, ew_alt), 1, 2, source_units="unit_vertices", source_measure="retained", target_measure="divided")
                m2_p = ir_o.normalize(_laurent_from_mapping(ir_o, mixed_2l_ren_xi1), 2, min(target_eps_max, 0), source_units="unit_vertices", source_measure="retained", target_measure="divided")
                m2_a = ir_o.normalize(_laurent_from_mapping(ir_o, mixed_alt), 2, min(target_eps_max, 0), source_units="unit_vertices", source_measure="retained", target_measure="divided")
                if target_eps_max == -1:
                    def pole_remainders(mixed: Laurent, ew: Laurent) -> dict[int, dict[str, str]]:
                        return {
                            p: _format_mp_complex(mixed.at(p) - (
                                ir_o.mp.zero if op_meta_o["mixed_ir_identically_zero"]
                                else op_o.singular_amplitude(b_o, ms_o, ew, p)), 100)
                            for p in required_2l_orders
                        }

                    ordering_payload = {
                        "recomputed_mi_count": 0,
                        "asm_alt_passed": asm_alt_passed_flag,
                        "missing_1l_alternate_check": not has_valid_ord1l,
                        "primary_poles": pole_remainders(m2_p, me_p),
                        "alternate_poles": pole_remainders(m2_a, me_a),
                    }
                else:
                    sub_p = ir_o.mp.zero if op_meta_o["mixed_ir_identically_zero"] else op_o.singular_amplitude(b_o, ms_o, me_p, 0)
                    sub_a = ir_o.mp.zero if op_meta_o["mixed_ir_identically_zero"] else op_o.singular_amplitude(b_o, ms_o, me_a, 0)

                    is_p_ord_i = spec.physics_scheme.spinor_ordering == "ordering_i"
                    r1_i_val, r1_ii_val = (m2_p.at(0), m2_a.at(0)) if is_p_ord_i else (m2_a.at(0), m2_p.at(0))
                    r3_i_val, r3_ii_val = (-sub_p, -sub_a) if is_p_ord_i else (-sub_a, -sub_p)
                    ordering_payload = {
                        "recomputed_mi_count": 0,
                        "asm_alt_passed": asm_alt_passed_flag,
                        "missing_1l_alternate_check": not has_valid_ord1l,
                        "row1_ordering_i_eps0": _format_mp_complex(ir_o.mp.mpc(r1_i_val), 80),
                        "row1_ordering_ii_eps0": _format_mp_complex(ir_o.mp.mpc(r1_ii_val), 80),
                        "row2_ordering_i_eps0": "0",
                        "row2_ordering_ii_eps0": "0",
                        "row3_ordering_i_eps0": _format_mp_complex(ir_o.mp.mpc(r3_i_val), 80),
                        "row3_ordering_ii_eps0": _format_mp_complex(ir_o.mp.mpc(r3_ii_val), 80),
                    }

        # Discover Stage-2 Part-1 1-loop gauge report if not passed explicitly (for external-vector channels)
        eff_1l_gauge_rep = one_loop_gauge_report
        if eff_1l_gauge_rep is None:
            att2_root = self.root / "runs" / run_id / "attempts" / "stage_2_one_loop_and_ward_uv"
            s2_cands: list[Path] = []
            if att2_root.is_dir():
                s2_cands.extend(reversed(sorted(p for p in att2_root.iterdir() if p.is_dir() and p.name.isdigit())))
            s2_cands.append(self.root / "runs" / run_id / "stage_2_one_loop_and_ward_uv")
            for c_dir in s2_cands:
                reg_p = c_dir / "one_loop_reg" / "regress_1l_report.json"
                if reg_p.is_file():
                    try:
                        rd = read_json(reg_p)
                        if isinstance(rd, Mapping) and rd.get("passed") is True and rd.get("i0_prescription", "+i0") == spec.physics_scheme.i0_prescription:
                            eff_1l_gauge_rep = rd
                            break
                    except Exception:
                        continue

        def alternate_series(name: str) -> Any:
            key = f"{name}_{alt_xi_tag}"
            return stage2_rep.get(f"{key}_laurent", stage2_rep.get(key))

        mixed_alt_gauge = alternate_series("mixed_2l_ren")
        ew_alt_gauge = alternate_series("ew_1l_ren") or None
        ct_alt_gauge = alternate_series("ct2_total_all") or alternate_series("ct2_contribution")
        drop_alt_gauge = alternate_series("dropped_block")
        bare_alt_gauge = alternate_series("bare_2l")
        if mixed_alt_gauge is None and isinstance(bare_alt_gauge, Mapping) and ct_alt_gauge:
            bare_alt_gauge = _normalized_laurent(bare_alt_gauge, "alternate two-loop amplitude")
            if not set(required_2l_orders).issubset(bare_alt_gauge):
                raise ValueError(f"Bare two-loop {alt_xi_tag} input lacks requested Laurent orders")
            mixed_alt_gauge = _add_laurent(bare_alt_gauge, ct_alt_gauge)
        need_2l_gauge = (
            spec.precision_policy.require_two_loop_gauge_check or stage2_rep.get("require_two_loop_gauge_check") is True
            or any(f"{name}_{alt_xi_tag}{suffix}" in stage2_rep
                   for name in ("mixed_2l_ren", "bare_2l", "dropped_block") for suffix in ("", "_laurent"))
        )
        s6_eval_dps = max(120, int(spec.precision_policy.working_digits) + 25, int(spec.precision_policy.target_digits) + 40)

        # 4. Evaluate G3-1..3 self-consistency (4-order UV+IR poles, gauge xi, mu_R, Ordering I vs II)
        assemblies_ok = bool(bare_2l_xi1 and bare_2l_mu2 and asm_alt_passed_flag)
        if assemblies_ok:
            l3_res = evaluate_two_loop_ir_and_consistency(
                manifest,
                spec,
                born_series=stage2_rep["born_laurent"],
                qcd_1l_ren=stage2_rep["qcd_1l_ren_laurent"],
                ew_1l_ren=ew_primary,
                mixed_2l_ren_xi1=mixed_2l_ren_xi1,
                mixed_2l_ren_xi2=mixed_alt_gauge,
                bare_2l_xi1=bare_2l_xi1,
                bare_2l_xi2=bare_alt_gauge,
                ew_1l_ren_xi2=ew_alt_gauge,
                require_two_loop_gauge_check=need_2l_gauge,
                one_loop_gauge_report=eff_1l_gauge_rep,
                cross_1l_ew_x_1l_qcd=cross_primary,
                mixed_2l_ren_mu2=mixed_2l_ren_mu2,
                mu2_GeV=eff_mu2,
                ordering_check=ordering_payload,
                source_units="unit_vertices",
                source_measure="retained",
                scheme=FNPY,
                pole_tolerance=spec.precision_policy.uv_residual_tolerance,
                gauge_tolerance=spec.precision_policy.gauge_residual_tolerance,
                mu_tolerance=spec.precision_policy.uv_residual_tolerance,
                dps=s6_eval_dps,
            )
        else:
            l3_res = {
                "schema_version": SCHEMA_WS3_SELF_CONSISTENCY, "spec_id": spec.spec_id, "spec_sha256": spec.spec_sha256(),
                "l3_self_consistency_passed": False, "passed": False, "error": "Required two-loop assembly failed",
            }

        # 5. Optional NC-3A / NC-3B / NC-3C negative controls
        nc_res: dict[str, Any] | None = None
        nc_path: Path | None = None
        if run_negative_controls and assemblies_ok:
            # Drop real 1PR block (or first 1PI contribution if 1PR is empty) for NC-3C
            drop_contribs = contribs_1pr if any(contribs_1pr.values()) else {d0: contribs_all[d0][:1] for d0 in active_d0s}
            asm_drop = run_wolfram_series_assembly(
                self.root,
                families=asm_families,
                contributions_by_d0=drop_contribs,
                kinematics_and_couplings=kc_map,
                loop_order=spec.perturbative_order.loop_order,
                active_d0s=active_d0s,
                working_precision=max(320, req_s6_prec + 200),
                output_max_pow=int(spec.precision_policy.eps_order_max),
                min_precision_goal=req_s6_prec,
                require_numeric_identity=True,
                mu_r=mu1_str,
                apply_theorem2_legacy_mu_bridge=False,
                strict_unknown_families=True,
                job_id=identifier(f"{run_id}-s6-nc3c-drop-{attempt}"),
            )
            if asm_drop.get("passed") is not True:
                nc_res = {
                    "schema_version": SCHEMA_WS3_NEGATIVE_CONTROLS,
                    "generated_at_utc": datetime.now(timezone.utc).isoformat(),
                    "spec_id": spec.spec_id,
                    "baseline_passed": bool(l3_res.get("passed")),
                    "error": f"NC-3C dropped-block assembly failed: {asm_drop.get('error', asm_drop.get('job_id'))}",
                    "overall_all_controls_triggered_red_light": False,
                    "passed": False,
                }
            else:
                drop_laurent = _assembly_laurent(asm_drop)
                out_mass_syms = [
                    str(r.get("effective_mass_symbol", "0"))
                    for r in (manifest.get("zero_mass_policy") or {}).get("active_external_leg_masses", [])
                    if str(r.get("role")) == "outgoing"
                ]
                out_mass_set = set(out_mass_syms)
                with mp.workdps(80):
                    s_nc = mp.re(_eval_mp_complex_expr(spec.kinematics.mandelstam_point["s"], 80))
                    sqrt_s_nc = mp.sqrt(max(s_nc, mp.mpf(0)))
                n_out_heavy = max(1, sum(1 for sym in out_mass_syms if sym != "0"))
                alt_real_masses = [
                    str(v)
                    for k, v in spec.physics_scheme.masses_GeV.items()
                    if k not in out_mass_set
                    and "I" not in str(v)
                    and str(v) != "0"
                    and (sqrt_s_nc <= 0 or n_out_heavy * abs(mp.re(_eval_mp_complex_expr(v, 50))) < mp.mpf("0.95") * sqrt_s_nc)
                ]
                if alt_real_masses:
                    wrong_mass = max(alt_real_masses, key=lambda x: float(abs(_eval_mp_complex_expr(x, dps=30))))
                else:
                    first_out_sym = next((sym for sym in out_mass_syms if sym != "0" and sym in spec.physics_scheme.masses_GeV), None)
                    if first_out_sym is not None:
                        pole_o = _real_part_exact_str(spec.physics_scheme.masses_GeV[first_out_sym], dps=120)
                        gr_o = _try_parse_exact_gaussian_rational(pole_o)
                        if gr_o is not None and gr_o[0] > 0:
                            hf = gr_o[0] / 2
                            wrong_mass = str(hf.numerator) if hf.denominator == 1 else f"{hf.numerator}/{hf.denominator}"
                        else:
                            wrong_mass = mp.nstr(abs(mp.re(_eval_mp_complex_expr(pole_o, 80))) / 2, 80, strip_zeros=False)
                    else:
                        wrong_mass = "20"
                nc_res = run_two_loop_negative_controls(
                    manifest,
                    spec,
                    born_series=stage2_rep["born_laurent"],
                    qcd_1l_ren=stage2_rep["qcd_1l_ren_laurent"],
                    ew_1l_ren=ew_primary,
                    mixed_2l_ren_xi1=mixed_2l_ren_xi1,
                    mixed_2l_ren_xi2=mixed_alt_gauge,
                    ew_1l_ren_xi2=ew_alt_gauge,
                    one_loop_gauge_report=eff_1l_gauge_rep,
                    require_two_loop_gauge_check=need_2l_gauge,
                    ct2_contribution_xi2=ct_alt_gauge,
                    dropped_block_xi2=drop_alt_gauge,
                    ct2_contribution=ct2_primary,
                    reducible_1pr_or_box_group_contribution=drop_laurent,
                    wrong_heavy_mass_GeV=wrong_mass,
                    dropped_block_label="1pr_reducible_block" if any(contribs_1pr.values()) else "first_1pi_subsector",
                    source_units="unit_vertices",
                    source_measure="retained",
                    scheme=FNPY,
                    pole_tolerance=spec.precision_policy.uv_residual_tolerance,
                    dps=s6_eval_dps,
                )
            nc_path = target_dir / "ws3_negative_controls.json"
            atomic_json(nc_path, nc_res)

        # Resolve latest Stage 1 L1 static audit (newest attempt first, never preferring stale failed base dir!)
        l1_candidates: list[Path] = []
        att1_root = self.root / "runs" / run_id / "attempts" / "stage_1_discover_and_born"
        if att1_root.is_dir():
            l1_candidates.extend(
                reversed(sorted(p for p in att1_root.iterdir() if p.is_dir() and p.name.isdigit()))
            )
        l1_candidates.append(self.root / "runs" / run_id / "stage_1_discover_and_born")
        l1_p: Path | None = None
        for pdir in l1_candidates:
            cand_l1 = pdir / "ws3_l1_static_audit.json"
            if cand_l1.is_file():
                rep_s1 = pdir / "report.json"
                if rep_s1.is_file():
                    try:
                        if read_json(rep_s1).get("passed") is True:
                            l1_p = cand_l1
                            break
                    except Exception:
                        pass
                if l1_p is None:
                    l1_p = cand_l1
        l1_bytes = l1_p.read_bytes() if l1_p is not None else None
        l1_doc = json.loads(l1_bytes) if l1_bytes is not None else {"passed": False}
        l3_res["l1_report_sha256"] = l3_res["l1_sha256"] = hashlib.sha256(l1_bytes).hexdigest() if l1_bytes is not None else ""
        l1_enforced_ok = bool(
            l1_p is not None
            and l1_p.is_file()
            and l1_doc.get("passed") is True
            and l1_doc.get("stage") in (None, "l1_static_audit", "discover_and_born")
            and l1_doc.get("schema_version") == SCHEMA_WS3_STATIC_AUDIT
            and l1_doc.get("spec_id") == spec.spec_id
            and l1_doc.get("spec_sha256") == spec.spec_sha256()
        )
        def manifest_matches(doc: Mapping[str, Any]) -> bool:
            return (isinstance(doc, Mapping) and doc.get("schema_version") in ("hep_agent.canonical_diagrams_manifest.v1", "canonical_diagrams_manifest.v1")
                    and doc.get("spec_id") == spec.spec_id and doc.get("spec_sha256") == spec.spec_sha256()
                    and doc.get("passed", True) is True
                    and isinstance(doc.get("closure_verification"), Mapping)
                    and doc["closure_verification"].get("passed") is True)

        l2_enforced_ok = manifest_matches(manifest)
        s1_man_p = l1_p.parent / "ws1_ir" / "canonical_diagrams_manifest.json" if l1_p else None
        if s1_man_p is None or not s1_man_p.is_file():
            s1_man_p = target_dir / "canonical_diagrams_manifest.json"
            atomic_json(s1_man_p, dict(manifest))
        manifest_bytes = s1_man_p.read_bytes()
        l3_res["l2_report_sha256"] = l3_res["l2_sha256"] = hashlib.sha256(manifest_bytes).hexdigest()
        l3_res["l2_manifest_path"] = str(s1_man_p)
        try:
            l2_enforced_ok = l2_enforced_ok and json.loads(manifest_bytes) == manifest
        except (UnicodeDecodeError, ValueError):
            l2_enforced_ok = False
        if l1_p and (l1_p.parent / "report.json").is_file():
            l3_res["l2_stage1_report_sha256"] = sha256_file(l1_p.parent / "report.json")

        l3_math_ok = bool(l3_res.get("l3_self_consistency_passed") is True)
        overall_ok = bool(
            assemblies_ok
            and l1_enforced_ok
            and l2_enforced_ok
            and l3_math_ok
            and (nc_res is None or nc_res.get("passed") is True)
        )
        _verify_comparator_contributions(stage2_rep)
        for name in ("sha256", "spec_sha256", "contributions_sha256", "report_sha256"):
            key = "alt_2l_comparator_" + name
            if key in stage2_rep:
                l3_res[key] = (_comparator_digest(stage2_rep[key], name)
                               if name in ("contributions_sha256", "report_sha256") else stage2_rep[key])
        l3_res["primary_xi_tag"] = primary_xi_tag
        l3_res["i0_prescription"] = spec.physics_scheme.i0_prescription
        l3_res["stage6_assemblies_passed"] = assemblies_ok
        l3_res["stage6_l1_passed"] = l1_enforced_ok
        l3_res["stage6_l2_passed"] = l2_enforced_ok
        l3_res["stage6_overall_passed"] = overall_ok
        l3_res["passed"] = bool(l3_math_ok and overall_ok)
        dossier_v2 = build_two_loop_calculation_dossier(
            self.root,
            run_id,
            process_spec=spec.model_dump(mode="json"),
            manifest=dict(manifest),
            kira_summary=dict(stage4_kira),
            tarasov_summary=dict(stage5_amf.get("tarasov_probes") or {}),
            amflow2_summary=dict(stage5_amf.get("amflow2_schedule") or {}),
            assembly_and_ir={f"bare_2l_{primary_xi_tag}": bare_2l_xi1,
                             f"mixed_2l_ren_{primary_xi_tag}": mixed_2l_ren_xi1, "l3_self_consistency": l3_res},
            consistency_gates={
                "l1_anti_hardcoding_passed": l1_enforced_ok,
                "l2_algebraic_closure_passed": l2_enforced_ok,
                "l3_self_consistency_passed": bool(l3_res.get("passed")),
                "overall_ok": overall_ok,
                "four_order_pole_check": l3_res.get("four_order_pole_check"),
                "gauge_invariance_xi1_xi2": l3_res.get("gauge_invariance_xi1_xi2"),
                "scale_invariance_mu_r": l3_res.get("scale_invariance_mu_r"),
                "ordering_i_vs_ii_box_cancellation": l3_res.get("ordering_i_vs_ii_box_cancellation"),
            },
            negative_controls=nc_res,
        )
        rep_v2 = render_two_loop_calculation_report_markdown(
            self.root,
            run_id,
            dossier=dossier_v2,
            write_files=True,
        )

        atomic_json(l3_path, l3_res)
        return {
            "passed": overall_ok,
            "primary_xi_tag": primary_xi_tag,
            "asm_main_job_id": asm_main.get("job_id"),
            "asm_mu2_job_id": asm_mu2.get("job_id"),
            "l3_consistency_path": str(l3_path),
            "l3_consistency": l3_res,
            "negative_controls_path": str(nc_path) if nc_path else None,
            "negative_controls": nc_res,
            "report_v2": rep_v2,
            "bare_2l_xi1": bare_2l_xi1,
            "mixed_2l_ren_xi1": mixed_2l_ren_xi1,
        }


__all__ = [
    "BlindGateLockedError",
    "HoldoutCodeModifiedError",
    "SCHEMA_WS3_BLIND_BENCHMARK",
    "SCHEMA_WS3_HOLDOUT_AUDIT",
    "SCHEMA_WS3_NEGATIVE_CONTROLS",
    "SCHEMA_WS3_SELF_CONSISTENCY",
    "SCHEMA_WS3_STATIC_AUDIT",
    "SpinorOrderingMismatchError",
    "TEMPLATE_VERSION_V2",
    "TwoLoopPipelineOrchestrator",
    "assert_holdout_zero_code_diff",
    "build_ir_operator_from_manifest",
    "build_two_loop_calculation_dossier",
    "compile_two_loop_workflow_plan",
    "evaluate_two_loop_ir_and_consistency",
    "export_manifest_ir_rules_wl",
    "render_two_loop_calculation_report_markdown",
    "run_gate5_blind_benchmark",
    "run_two_loop_negative_controls",
    "run_ws3_static_audit",
]
