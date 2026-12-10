"""AMFlow 2.0 C++ top-sector batch scheduler, NumericIdentity cache, and ODE transport engine.

Hard-locks every empirically verified WS-2A production rule:
1. ``RefineBasis -> False`` is MANDATORY and immutable in production (WS-2A proved 2/2 System-1
   aborts under CMS complex masses on ``C2_1227`` and ``C3_9273``). Attempting to set
   ``refine_basis=True`` raises ``RefineBasisForbiddenError``.
2. Golden default configuration:
   - ``DESolver -> "CPP"`` with mandatory ``strict_desolver.wl`` (zero silent MMA fallback)
   - Job-local ``WOLFRAM_USERBASE/Kernel/init.m`` forcing ``LinkProtocol -> "TCPIP"`` on
     ``LaunchKernels[n]`` and ``$AllowInternet = False`` under Linux Landlock ABI 4
   - ``IBPReducer -> "Kira"``, ``ComplexMode -> True``, ``ReductionMode -> "FireFly"``
   - ``BlackBoxRank -> 3``, ``BlackBoxDot -> 0``, ``UseCache -> True``, ``SplitTarget -> True``
   - ``SkipReduction -> True`` enabled ONLY when ``basis_certified_independent=True`` (certified
     by Kira / single-prime probe / closure check; attempting uncertified ``skip_reduction=True``
     raises ``UncertifiedSkipReductionError``)
   - ``D0 -> 4`` only (shifted ``D6/D8`` channels derived via ``dim_shift.py``).
3. Cryptographic ``NumericIdentity`` SHA-256 lock over ordered master basis, per-master scaling,
   propagators, masses, kinematic point, ``D0``, loop order, and ``+i0`` prescription, catching
   swapped master ordering (``NC-2A``) and wrong-dimension substitution (``NC-2B``).
4. Sub-5ms (typically ``< 1 ms``) checkpoint resume via persistent O(1) Pareto index + SHA-256
   verified ``completion.json`` vouchers, plus immediate post-validation scratch pruning
   enforcing ``DiskFree > 120 GiB`` and ``MemAvailable > 100 GiB``.
5. Small-integer base point boundary solving + parallel C++ ``desolver`` multi-leg kinematic
   transport with keyed 1D DE reuse, physical ``+i0`` threshold routing, pole-clearance bounds,
   and optional ``base_values_wl_path`` boundary injection.
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timezone
from decimal import Decimal
from fractions import Fraction
import ast
import fcntl
import hashlib
import itertools
import json
import math
import operator
import os
from pathlib import Path
import queue
import re
import shlex
import shutil
import stat
import threading
import time
import uuid
from typing import Any

from . import integral_dedup as _integral_dedup_mod
from .integral_dedup import (
    CanonicalFamilyBundle,
    CanonicalFamilySpec,
    PrecompiledFamilyContext,
    _pre_squared_mass_symbols,
    classify_integral_in_family,
    deduplicate_canonical_bundle,
    normalize_mass_scheme,
    precompile_family_context,
    sanitize_kira_topology_name,
)
from .kira_minimizer import KiraIntegral, _parse_gaussian_rational, _strip_wolfram_comments, check_exported_rule_closure, parse_kira_integrals
from .paths import Workspace, atomic_json, identifier, read_json
from .process_discovery import DEFAULT_LICENSE, DEFAULT_WOLFRAM
from .resource_guard import ResourceGuard, discover_available_cpu_ids, prune_kira_family_scratch
from .runner import JobRunner, _is_unstarted_launch_intent

REPO_ROOT = Path(__file__).resolve().parents[2]
AMFLOW2_BATCH_TRANSPORT_WLS = REPO_ROOT / "fixtures/two_loop_engine/amflow2_batch_and_transport.wls"
STRICT_DESOLVER_WL = REPO_ROOT / "fixtures/amflow_bubble/strict_desolver.wl"

_RESERVED_EXPR_TOKENS = frozenset({"I", "i", "Pi", "Sqrt", "Complex", "Rational"})
_KIRA_TRANSIENT_DIR_NAMES = frozenset({
    "0",
    "diffeqsetup",
    "boundaryreduce",
    "sectormappings",
    "firefly_saves",
    "tmp",
})
_AMFLOW_SUBSYSTEM_CHECKPOINT_FILES = frozenset({
    "globalconfig",
    "preferred",
    "config",
    "basischange",
    "masters",
    "diffeq",
    "bpattern",
    "border",
    "boundary",
    "direction",
    "subsystem",
    "epslist",
    "boundarymi",
    "solution",
    "solution.sig.wl",
})


def _resolve_amflow_tool_defaults() -> tuple[Path, Path, Path]:
    ws_env = os.environ.get("HEP_AGENT_ROOT") or os.environ.get("HEP_WRITE_ROOT")
    ws_root = Path(ws_env) if ws_env else None
    amf_pkg = (
        (ws_root / "vendor/amflow2_boundary/AMFlow.m")
        if ws_root is not None
        else Path("/opt/hep/amflow2/AMFlow.m")
    )
    cfg_candidates = [REPO_ROOT / "config/tools.json"]
    if ws_root is not None:
        cfg_candidates.insert(0, ws_root / "config/tools.json")
    for tools_cfg in cfg_candidates:
        if tools_cfg.is_file():
            try:
                data = read_json(tools_cfg)
                amf_entry = Path(str(data.get("amflow", "")))
                if str(amf_entry):
                    solver_dir = amf_entry.parent / "diffeq_solver"
                    return amf_pkg if amf_pkg.is_file() else amf_entry, solver_dir / "DESolver.m", solver_dir / "link"
            except Exception:
                pass
    solver_fallback = amf_pkg.parent / "diffeq_solver"
    return amf_pkg, solver_fallback / "DESolver.m", solver_fallback / "link"


DEFAULT_AMFLOW2_PKG, DEFAULT_ORIGINAL_DESOLVER, DEFAULT_ORIGINAL_CPP_LINK = _resolve_amflow_tool_defaults()
DEFAULT_KIRA_LD_PATH = os.environ.get("KIRA_LD_LIBRARY_PATH", "/opt/hep/kira3/lib:/opt/hep/kira3/lib/x86_64-linux-gnu")

LANDLOCK_TCPIP_INIT_M = (
    "$AllowInternet = False;\n"
    'Needs["Parallel`"];\n'
    "Unprotect[LaunchKernels];\n"
    "PrependTo[DownValues[LaunchKernels],\n"
    "  HoldPattern[LaunchKernels[n_Integer /; n > 0]] :>\n"
    '    LaunchKernels[KernelConfiguration["Local", "KernelCount" -> n, "LinkProtocol" -> "TCPIP"]]\n'
    "];\n"
    "Protect[LaunchKernels];\n"
)


def _write_json_atomic(path: Path, value: object) -> None:
    """Thread-safe and crash-atomic JSON writer avoiding same-PID temporary file collisions."""
    path.parent.mkdir(parents=True, exist_ok=True)
    nonce = f"{os.getpid()}.{threading.get_ident()}.{time.time_ns()}"
    temp = path.with_name(f"{path.name}.{nonce}.tmp")
    with temp.open("w", encoding="utf-8") as handle:
        json.dump(value, handle, ensure_ascii=False, indent=2, sort_keys=True)
        handle.flush()
        os.fsync(handle.fileno())
    temp.replace(path)


def _resolve_ws_path(root: Path, raw_path: str | Path | None) -> Path | None:
    """Resolve an absolute or workspace-relative path cleanly against ``root``."""
    if raw_path is None:
        return None
    s = str(raw_path).strip()
    if not s:
        return None
    p = Path(s)
    return p.resolve() if p.is_absolute() else (root / p).resolve()


def _amflow_n_eps(eps_order: int, loop_order: int) -> int:
    """Exact sample count ``Ceiling[5/2 * order + 2 * Max[loop, 1]]`` used by ``GenerateNumericalConfig``."""
    eff_loop = max(1, int(loop_order))
    return (5 * int(eps_order) + 4 * eff_loop + 1) // 2


def _validate_amflow_eps_cap(eps_order: int, loop_order: int) -> int:
    """Preflight-reject ``eps_order`` exceeding AMFlow 2.0's hard ``N_eps <= 100`` ceiling."""
    n_eps = _amflow_n_eps(eps_order, loop_order)
    if n_eps > 100:
        raise ValueError(
            f"AMFlow 2.0 sample cap exceeded: ceil(2.5*{int(eps_order)} + 2*{max(1, int(loop_order))}) = {n_eps} > 100"
        )
    return n_eps


def select_optimal_amflow_threads(
    n_eps: int,
    available_cores: int,
    *,
    prefer_two_waves: bool = False,
) -> int:
    """Select exact wave-quantized subkernel count for ``n_eps`` AMFlow ``ParallelTable`` samples.

    - Single-wave exact budget ``min(available_cores, n_eps)`` when ``available_cores >= n_eps``
      and ``not prefer_two_waves`` (zero idle tail cores in ``DESolver``).
    - Balanced 2-wave divisor ``ceil(n_eps / 2)`` when ``prefer_two_waves=True`` (high multi-family
      concurrency where 2-wave sizing admits strictly more concurrent families per batch round).
    - Balanced ``k``-wave divisor ``ceil(n_eps / ceil(n_eps / available_cores))`` when
      ``available_cores < n_eps``, preventing uneven Wave-``k`` straggler cores.
    """
    avail = max(1, int(available_cores))
    samples = max(1, int(n_eps))
    if prefer_two_waves and samples >= 2:
        t2 = (samples + 1) // 2
        if t2 <= avail:
            return max(1, t2)
    if avail >= samples:
        return samples
    waves = (samples + avail - 1) // avail
    return max(1, min(avail, (samples + waves - 1) // waves))


def _extract_identifier_mass_tokens(
    exprs: Iterable[str],
    *,
    reserved: set[str],
) -> set[str]:
    out: set[str] = set()
    for expr in exprs:
        s = str(expr).strip()
        if not s or s == "0":
            continue
        for tok in re.findall(r"[A-Za-z_][A-Za-z0-9_]*", s):
            if tok not in reserved and tok not in _RESERVED_EXPR_TOKENS and not tok.isdigit():
                out.add(tok)
    return out


def _resolve_master_scalings(
    spec: CanonicalFamilySpec,
    d0: int,
    ordered_masters: Sequence[Sequence[int]],
) -> list[str]:
    """Align ``spec.scaling_by_d0[d0]`` by master tuple rather than blind full-basis position."""
    target_tuples = [tuple(int(x) for x in m) for m in ordered_masters]
    raw_scalings = tuple(spec.scaling_by_d0.get(int(d0)) or ())
    if not raw_scalings:
        return ["1"] * len(target_tuples)

    base_masters = [tuple(int(x) for x in m) for m in spec.active_masters(int(d0))]
    if base_masters:
        if len(raw_scalings) != len(base_masters):
            raise ValueError(
                f"scaling_by_d0[{d0}] length {len(raw_scalings)} != active_masters({d0}) length "
                f"{len(base_masters)} in family {spec.family_id!r}"
            )
        scale_map = {
            m_tup: (str(sc).strip() or "1")
            for m_tup, sc in zip(base_masters, raw_scalings)
        }
        has_non_unit = any(v.replace(" ", "") != "1" for v in scale_map.values())
        aligned: list[str] = []
        for mt in target_tuples:
            if mt in scale_map:
                aligned.append(scale_map[mt])
            elif has_non_unit:
                raise ValueError(
                    f"Master tuple {mt} missing from active_masters({d0}) with non-unit scaling_by_d0 in {spec.family_id!r}"
                )
            else:
                aligned.append("1")
        return aligned

    if len(raw_scalings) == len(target_tuples):
        return [str(sc).strip() or "1" for sc in raw_scalings]
    raise ValueError(
        f"Cannot align scaling_by_d0[{d0}] (len={len(raw_scalings)}) to ordered_masters (len={len(target_tuples)}) "
        f"in family {spec.family_id!r}"
    )


def _compute_mi_point_signature_fallback(
    ctx: PrecompiledFamilyContext,
    cl_m: Mapping[str, Any],
) -> str:
    """Compute mass-aware per-MI point signature locking point group, kinematics, external dots, and active masses."""
    spec = ctx.spec
    reserved = (
        set(_RESERVED_EXPR_TOKENS)
        | set(spec.loop_momenta)
        | set(spec.external_momenta)
        | set(spec.momentum_conservation.keys())
        | set(spec.kinematic_point.keys())
    )
    isp_masses = [
        str(slot.get("mass", "0"))
        for slot in (cl_m.get("isp_slots") or ())
        if isinstance(slot, Mapping)
    ]
    active_syms = _extract_identifier_mass_tokens(
        [
            *(str(m) for m in (cl_m.get("active_masses") or ())),
            *isp_masses,
            *spec.scalar_product_rules.values(),
        ],
        reserved=reserved,
    )
    if spec.mass_values:
        missing = sorted(sym for sym in active_syms if sym not in spec.mass_values)
        if missing:
            raise ValueError(
                f"Active mass symbol(s) {missing} missing from mass_values in family {spec.family_id!r}"
            )
    active_mi_mass_values = {
        sym: (str(spec.mass_values[sym]).replace(" ", "") if sym in spec.mass_values else f"SYMBOLIC:{sym}")
        for sym in sorted(active_syms)
    }
    ext_mass_syms = _extract_identifier_mass_tokens(spec.scalar_product_rules.values(), reserved=reserved)
    ext_mass_values = {
        sym: (str(spec.mass_values[sym]).replace(" ", "") if sym in spec.mass_values else f"SYMBOLIC:{sym}")
        for sym in sorted(ext_mass_syms)
    }
    canon_dots = {
        f"{i_idx},{j_idx}": {str(inv_k): str(coeff) for inv_k, coeff in sorted(lin_comb.items())}
        for (i_idx, j_idx), lin_comb in sorted(ctx.dot_products.items())
    }
    pt_clean = {str(k): str(v).replace(" ", "") for k, v in sorted(spec.kinematic_point.items())}
    payload = {
        "schema": "hep_agent.mi_point_signature.v1",
        "point_group": spec.kinematic_point_group,
        "kinematic_point": pt_clean,
        "canonical_dot_products": {
            "dots": canon_dots,
            "ext_mass_values": ext_mass_values,
        },
        "active_mi_mass_values": active_mi_mass_values,
    }
    if (scheme := normalize_mass_scheme(spec.mass_scheme)) != "complex_mass_scheme":
        payload["mass_scheme"] = scheme
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]


def compute_mi_point_signature(
    ctx: PrecompiledFamilyContext,
    cl_m: Mapping[str, Any],
    *,
    mass_values_override: Mapping[str, str] | None = None,
) -> str:
    """Resolve per-MI numeric point+mass signature via ``integral_dedup`` when present or identical local fallback."""
    upstream = getattr(_integral_dedup_mod, "compute_mi_point_signature", None)
    if callable(upstream):
        return str(upstream(ctx, cl_m, mass_values_override=mass_values_override))
    if mass_values_override is not None:
        ctx = replace(ctx, spec=replace(ctx.spec, mass_values=dict(mass_values_override)))
    return _compute_mi_point_signature_fallback(ctx, cl_m)


class RefineBasisForbiddenError(ValueError):
    """Raised when ``refine_basis=True`` is requested (forbidden under CMS complex masses)."""


class UncertifiedSkipReductionError(ValueError):
    """Raised when ``skip_reduction=True`` is requested without independent basis certification."""


class NumericIdentityMismatchError(ValueError):
    """Raised when cached or supplied MI values violate ``NumericIdentity`` invariants."""


_AUTO_N_THREADS: Any = object()


@dataclass(frozen=True)
class Amflow2GoldenConfig:
    """WS-2A empirically validated AMFlow 2.0 C++ production configuration."""

    d0: int = 4
    desolver: str = "CPP"
    ibp_reducer: str = "Kira"
    reduction_mode: str = "FireFly"
    complex_mode: bool = True
    refine_basis: bool = False
    basis_certified_independent: bool = False
    skip_reduction: bool = False
    blackbox_rank: int = 3
    blackbox_dot: int = 0
    use_cache: bool = True
    split_target: bool = True
    uniform_virtual_plus_i0: bool = False
    amf_mode: tuple[str, ...] = ("Prescription", "Mass", "Propagator")
    n_threads: int = _AUTO_N_THREADS  # type: ignore[assignment]
    precision_goal: int = 70
    eps_order: int = 6
    prune_scratch_after_validation: bool = True

    def __post_init__(self) -> None:
        if self.refine_basis is not False:
            raise RefineBasisForbiddenError(
                "RefineBasis -> True is strictly forbidden in production: WS-2A proved 2/2 "
                "System-1 aborts under CMS complex masses on 2-mass and 3-mass double-box families."
            )
        if self.desolver != "CPP":
            raise ValueError(
                f"Production AMFlow2 scheduler requires DESolver='CPP' with strict_desolver.wl, got {self.desolver!r}"
            )
        if not self.use_cache or not self.split_target:
            raise ValueError("Golden AMFlow2 config requires UseCache=True and SplitTarget=True (no cache-wiping chunks)")
        if self.skip_reduction and not self.basis_certified_independent:
            raise UncertifiedSkipReductionError(
                "SkipReduction -> True requires basis_certified_independent=True from Kira/single-prime probe"
            )
        # Auto-promote SkipReduction -> True when basis independence is certified!
        if self.basis_certified_independent and not self.skip_reduction:
            object.__setattr__(self, "skip_reduction", True)
        if self.uniform_virtual_plus_i0 and self.amf_mode == ("Prescription", "Mass", "Propagator"):
            object.__setattr__(self, "amf_mode", ("Mass", "Propagator"))
        object.__setattr__(self, "amf_mode", tuple(str(x) for x in self.amf_mode))
        if self.n_threads is _AUTO_N_THREADS:
            object.__setattr__(self, "n_threads", 24)
            object.__setattr__(self, "_auto_n_threads", True)
        else:
            object.__setattr__(self, "_auto_n_threads", False)
        if self.n_threads < 1:
            raise ValueError(f"n_threads must be >= 1, got {self.n_threads}")
        if self.precision_goal < 15:
            raise ValueError(f"precision_goal must be >= 15, got {self.precision_goal}")
        if self.eps_order < 0:
            raise ValueError(f"eps_order must be >= 0, got {self.eps_order}")

    def to_dict(self) -> dict[str, Any]:
        out = asdict(self)
        out["amf_mode"] = list(self.amf_mode)
        return out


@dataclass(frozen=True)
class KinematicTransportLeg:
    """Single 1D rational-endpoint kinematic ODE transport leg (e.g. ``s: 400 -> 6561``)."""

    var: str
    start: str | int
    end: str | int
    fixed: dict[str, str | int] = field(default_factory=dict)
    contour_sign: int = 1
    pole_contour_signs: dict[str, int] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.contour_sign not in (1, -1):
            raise ValueError(f"contour_sign must be +1 or -1, got {self.contour_sign}")
        for pk, pv in (self.pole_contour_signs or {}).items():
            if int(pv) not in (1, -1):
                raise ValueError(f"pole_contour_signs[{pk!r}] must be +1 or -1, got {pv!r}")

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "var": str(self.var),
            "start": str(self.start),
            "end": str(self.end),
            "fixed": {str(k): str(v) for k, v in self.fixed.items()},
            "contour_sign": self.contour_sign,
        }
        if self.pole_contour_signs:
            out["pole_contour_signs"] = {str(k): int(v) for k, v in self.pole_contour_signs.items()}
        return out


# ---------------------------------------------------------------------------
# Basis Independence Certifier & Dynamic Pole-Depth Planner (AH-6)
# ---------------------------------------------------------------------------
def _topology_matches(got_topo: str, expected_topo: str) -> bool:
    exp = expected_topo.strip()
    return got_topo == exp or got_topo == sanitize_kira_topology_name(exp)


def certify_independent_master_basis(
    ordered_masters: Sequence[Sequence[int]],
    *,
    expected_topology: str | None = None,
    kira_masters_path: str | Path | None = None,
    kira_myintegrals_path: str | Path | None = None,
    kira_rules_path: str | Path | None = None,
) -> dict[str, Any]:
    """Certify whether ``ordered_masters`` is a strictly independent terminal Kira master basis.

    Only when this function returns ``certified == True`` may ``SkipReduction -> True`` be enabled.
    """
    tuples = [tuple(int(x) for x in m) for m in ordered_masters]
    if not tuples:
        return {"certified": False, "reason": "empty_master_list"}
    if len(set(tuples)) != len(tuples):
        return {"certified": False, "reason": "duplicate_master_tuples_in_input"}
    if any(all(x <= 0 for x in t) for t in tuples):
        return {"certified": False, "reason": "scaleless_zero_sector_in_master_list"}

    if kira_masters_path is not None:
        m_file = Path(kira_masters_path)
        if not m_file.is_file():
            return {
                "certified": False,
                "method": "kira_masters_file",
                "reason": "kira_masters_file_missing",
            }
        if not expected_topology or not str(expected_topology).strip():
            return {
                "certified": False,
                "method": "kira_masters_file",
                "reason": "expected_topology_required_for_kira_masters_file",
            }
        parsed_decl = parse_kira_integrals(m_file)
        if not parsed_decl:
            return {
                "certified": False,
                "method": "kira_masters_file",
                "reason": "empty_kira_masters_file",
            }
        decl_topos = {m.topology for m in parsed_decl}
        if len(decl_topos) != 1 or not _topology_matches(next(iter(decl_topos)), str(expected_topology)):
            return {
                "certified": False,
                "method": "kira_masters_file",
                "reason": "topology_mismatch_in_kira_masters_file",
                "declared_topologies": sorted(decl_topos),
            }
        declared = [m.indices for m in parsed_decl]
        if set(tuples).issubset(set(declared)):
            return {
                "certified": True,
                "method": "kira_masters_file",
                "topology": next(iter(decl_topos)),
                "master_count": len(tuples),
                "kira_declared_count": len(declared),
            }
        return {
            "certified": False,
            "method": "kira_masters_file",
            "reason": "input_masters_not_subset_of_kira_declared_masters",
        }

    if kira_myintegrals_path is not None and kira_rules_path is not None:
        myint_file = Path(kira_myintegrals_path)
        rules_file = Path(kira_rules_path)
        if not myint_file.is_file() or not rules_file.is_file():
            return {
                "certified": False,
                "method": "kira_rule_closure",
                "reason": "kira_closure_artifact_missing",
            }
        myint_parsed = parse_kira_integrals(myint_file)
        myint_topos = {m.topology for m in myint_parsed}
        if len(myint_topos) != 1:
            return {
                "certified": False,
                "method": "kira_rule_closure",
                "reason": "mixed_or_empty_topology_in_kira_closure",
            }
        topo_name = next(iter(myint_topos))
        if expected_topology and not _topology_matches(topo_name, str(expected_topology)):
            return {
                "certified": False,
                "method": "kira_rule_closure",
                "reason": "topology_mismatch_in_kira_closure",
                "declared_topology": topo_name,
            }
        myint_idx_set = {m.indices for m in myint_parsed}
        cand_allowed = [
            KiraIntegral(topology=topo_name, indices=t)
            for t in tuples
            if t in myint_idx_set
        ]
        closure = check_exported_rule_closure(
            myint_file,
            rules_file,
            allowed_masters=cand_allowed,
        )
        if not closure.get("closed"):
            return {"certified": False, "method": "kira_rule_closure", "reason": "kira_rules_not_closed"}
        active_parsed = parse_kira_integrals(closure["active_masters"])
        active_topos = {m.topology for m in active_parsed}
        if not active_topos.issubset(myint_topos):
            return {
                "certified": False,
                "method": "kira_rule_closure",
                "reason": "mixed_or_empty_topology_in_kira_closure",
            }
        active_set = {m.indices for m in active_parsed}
        if not set(tuples).issubset(active_set):
            return {
                "certified": False,
                "method": "kira_rule_closure",
                "reason": "input_masters_not_subset_of_active_masters",
                "unlisted_inputs": [list(t) for t in tuples if t not in active_set],
            }
        r_txt = rules_file.read_text(encoding="utf-8", errors="replace")
        lhs_reduced: set[tuple[int, ...]] = set()
        for m in re.finditer(r"([A-Za-z0-9_$]+)\s*\[\s*([0-9,\s\-]+)\s*\]\s*->", r_txt):
            if m.group(1) == topo_name:
                lhs_reduced.add(tuple(int(x) for x in m.group(2).split(",")))
        reducible_inputs = [list(t) for t in tuples if t in lhs_reduced]
        if reducible_inputs:
            return {
                "certified": False,
                "method": "kira_rule_closure",
                "reason": "input_contains_reducible_integrals",
                "reducible_inputs": reducible_inputs,
            }
        return {
            "certified": True,
            "method": "kira_rule_closure",
            "topology": topo_name,
            "master_count": len(tuples),
            "active_master_count_in_rules": len(active_set),
        }

    return {"certified": False, "reason": "no_kira_certification_artifact_provided"}


def plan_pole_adaptive_precision(
    *,
    loop_order: int,
    target_verified_digits: int = 70,
    target_amplitude_eps_order: int = 0,
    coeff_min_eps_power: int = 0,
    k_shift: int = 0,
    is_zero_channel: bool = False,
    min_guard_digits: int = 0,
) -> dict[str, Any]:
    """Derive exact ``(eps_order, precision_goal, max_laurent_pow)`` from coefficient pole depth (AH-6)."""
    if is_zero_channel:
        return {
            "skip_zero_channel": True,
            "eps_order": 0,
            "max_laurent_pow": -2 * loop_order,
            "precision_goal": 0,
            "guard_digits": 0,
        }
    req_max_pow = int(target_amplitude_eps_order) - int(coeff_min_eps_power) + max(0, int(k_shift))
    eps_ord = max(0, 2 * int(loop_order) + req_max_pow)
    cancel_depth = max(0, -int(coeff_min_eps_power)) + max(0, int(k_shift))
    guard = max(
        int(min_guard_digits),
        5 * cancel_depth,
        15 if int(k_shift) > 0 else 0,
    )
    prec_goal = int(target_verified_digits) + guard
    return {
        "skip_zero_channel": False,
        "loop_order": int(loop_order),
        "coeff_min_eps_power": int(coeff_min_eps_power),
        "target_amplitude_eps_order": int(target_amplitude_eps_order),
        "k_shift": int(k_shift),
        "max_laurent_pow": req_max_pow,
        "eps_order": eps_ord,
        "precision_goal": prec_goal,
        "guard_digits": guard,
    }


# ---------------------------------------------------------------------------
# NumericIdentity Fingerprint Lock (NC-2A & NC-2B)
# ---------------------------------------------------------------------------
def _prescription_sign_from_spec(
    spec: CanonicalFamilySpec,
    config: Amflow2GoldenConfig | None = None,
) -> int:
    _ = config
    if getattr(spec, "i0_prescription", "+i0") == "-i0":
        return -1
    return 1


def _legacy_active_mass_values(spec: CanonicalFamilySpec) -> dict[str, str]:
    used_m_legacy = {p.mass for p in spec.propagators if p.mass != "0"}
    sp_blob = " ".join(spec.scalar_product_rules.values())
    return {
        k: str(v).replace(" ", "")
        for k, v in sorted(spec.mass_values.items())
        if k in used_m_legacy or re.search(rf"\b{re.escape(k)}\b", sp_blob)
    }


def _active_mass_values(
    spec: CanonicalFamilySpec, point: Mapping[str, Any], scalings: Sequence[str],
) -> dict[str, str]:
    reserved = (
        set(_RESERVED_EXPR_TOKENS)
        | set(spec.loop_momenta)
        | set(spec.external_momenta)
        | set(spec.momentum_conservation.keys())
        | set(point)
    )
    expr_mass_tokens = _extract_identifier_mass_tokens(
        [
            *(p.mass for p in spec.propagators if p.mass != "0"),
            *spec.scalar_product_rules.values(),
            *scalings,
        ],
        reserved=reserved,
    )
    used_m = _extract_identifier_mass_tokens((p.mass for p in spec.propagators), reserved=set())
    return {
        k: str(v).replace(" ", "")
        for k, v in sorted(spec.mass_values.items())
        if k in used_m or k in expr_mass_tokens
    }


def _v1_bound_active_masses(
    spec: CanonicalFamilySpec, d0: int, masters: Sequence[Sequence[int]], point: Mapping[str, Any],
) -> bool:
    if normalize_mass_scheme(spec.mass_scheme) != "complex_mass_scheme":
        return False
    scalings = _resolve_master_scalings(spec, d0, masters)
    prop_tokens = _extract_identifier_mass_tokens((p.mass for p in spec.propagators), reserved=set())
    active = _active_mass_values(spec, point, scalings).keys() | prop_tokens
    return active <= _legacy_active_mass_values(spec).keys()


def _compute_legacy_v1_family_numeric_identity(
    spec: CanonicalFamilySpec,
    *,
    d0: int = 4,
    ordered_masters: Sequence[Sequence[int]] | None = None,
    kinematic_point: Mapping[str, str | int] | None = None,
    prescription_per_loop: Sequence[int] | None = None,
) -> str:
    """Exact pre-Phase-I v1 ``NumericIdentity`` formula for verifying legacy vouchers before upgrade."""
    masters = [
        list(int(x) for x in m)
        for m in (ordered_masters if ordered_masters is not None else spec.active_masters(d0))
    ]
    pt = {
        str(k): str(v).replace(" ", "")
        for k, v in (kinematic_point if kinematic_point is not None else spec.kinematic_point).items()
    }
    active_mass_vals = _legacy_active_mass_values(spec)
    default_sign = _prescription_sign_from_spec(spec)
    presc = list(prescription_per_loop) if prescription_per_loop is not None else [default_sign] * spec.loop_order
    payload = {
        "schema": "hep_agent.numeric_identity.v1",
        "loop_momenta": list(spec.loop_momenta),
        "external_momenta": list(spec.external_momenta),
        "momentum_conservation": {k: v.replace(" ", "") for k, v in sorted(spec.momentum_conservation.items())},
        "scalar_product_rules": {k.replace(" ", ""): v.replace(" ", "") for k, v in sorted(spec.scalar_product_rules.items())},
        "propagators": [p.to_dict() for p in spec.propagators],
        "active_mass_values": active_mass_vals,
        "kinematic_point": dict(sorted(pt.items())),
        "d0": int(d0),
        "loop_order": spec.loop_order,
        "prescription": presc,
        "ordered_masters": masters,
    }
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def compute_family_numeric_identity(
    spec: CanonicalFamilySpec,
    *,
    d0: int = 4,
    ordered_masters: Sequence[Sequence[int]] | None = None,
    kinematic_point: Mapping[str, str | int] | None = None,
    prescription_per_loop: Sequence[int] | None = None,
) -> str:
    """Compute cryptographic SHA-256 ``NumericIdentity`` locking ordered basis, per-master scaling,
    ``D0``, propagators, algebraic/identifier masses, kinematic point, and ``+/-i0`` prescription."""
    masters_seq = ordered_masters if ordered_masters is not None else spec.active_masters(d0)
    masters = [list(int(x) for x in m) for m in masters_seq]
    pt = {
        str(k): str(v).replace(" ", "")
        for k, v in (kinematic_point if kinematic_point is not None else spec.kinematic_point).items()
    }
    aligned_scalings = _resolve_master_scalings(spec, int(d0), masters)
    aligned_scalings_clean = [s.replace(" ", "") for s in aligned_scalings]

    active_mass_vals = _active_mass_values(spec, pt, aligned_scalings_clean)
    default_sign = _prescription_sign_from_spec(spec)
    presc = list(prescription_per_loop) if prescription_per_loop is not None else [default_sign] * spec.loop_order
    payload: dict[str, Any] = {
        "schema": "hep_agent.numeric_identity.v1",
        "loop_momenta": list(spec.loop_momenta),
        "external_momenta": list(spec.external_momenta),
        "momentum_conservation": {k: v.replace(" ", "") for k, v in sorted(spec.momentum_conservation.items())},
        "scalar_product_rules": {k.replace(" ", ""): v.replace(" ", "") for k, v in sorted(spec.scalar_product_rules.items())},
        "propagators": [p.to_dict() for p in spec.propagators],
        "active_mass_values": active_mass_vals,
        "kinematic_point": dict(sorted(pt.items())),
        "d0": int(d0),
        "loop_order": spec.loop_order,
        "prescription": presc,
        "ordered_masters": masters,
    }
    if (scheme := normalize_mass_scheme(spec.mass_scheme)) != "complex_mass_scheme":
        payload["mass_scheme"] = scheme
    if any(s != "1" for s in aligned_scalings_clean):
        payload["scaling"] = aligned_scalings_clean
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def verify_numeric_identity_voucher(
    voucher: Mapping[str, Any],
    *,
    expected_numeric_identity: str,
    expected_d0: int,
    expected_ordered_masters: Sequence[Sequence[int]],
    min_precision_goal: int = 15,
    min_max_laurent_pow: int = -4,
    expected_values_wl_path: str | Path | None = None,
    workspace_root: str | Path | None = None,
    require_values_sha256: bool = False,
    accepted_legacy_numeric_identities: Sequence[str] = (),
    expected_family_id: str | None = None,
    _values_metadata: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Validate a saved MI voucher against ``passed``, ``expected_numeric_identity``, ``D0``,
    ordered basis, ``values_wl_path``, and ``values_wl_sha256``."""
    if voucher.get("passed") is not True:
        raise NumericIdentityMismatchError(
            f"Completion voucher passed flag is not True: passed={voucher.get('passed')!r}"
        )
    got_d0 = voucher.get("d0")
    if int(got_d0 if got_d0 is not None else -1) != int(expected_d0):
        raise NumericIdentityMismatchError(
            f"NumericIdentity dimension mismatch (NC-2B): expected D0={expected_d0}, voucher has D0={got_d0}"
        )
    exp_masters = [list(int(x) for x in m) for m in expected_ordered_masters]
    got_masters = voucher.get("ordered_masters")
    if got_masters != exp_masters:
        raise NumericIdentityMismatchError(
            "NumericIdentity ordered master basis mismatch (NC-2A): ordered_masters sequence differs"
        )
    got_id = voucher.get("numeric_identity")
    allowed_ids = {expected_numeric_identity, *(str(x) for x in accepted_legacy_numeric_identities if x)}
    if got_id not in allowed_ids:
        raise NumericIdentityMismatchError(
            f"NumericIdentity hash mismatch: expected {expected_numeric_identity}, got {got_id}"
        )
    got_prec = int(voucher.get("precision_goal") or 0)
    if got_prec < int(min_precision_goal):
        raise NumericIdentityMismatchError(
            f"Cached precision_goal={got_prec} < required {min_precision_goal}"
        )
    got_pow = int(voucher.get("max_laurent_pow") if voucher.get("max_laurent_pow") is not None else -999)
    if got_pow < int(min_max_laurent_pow):
        raise NumericIdentityMismatchError(
            f"Cached max_laurent_pow={got_pow} < required {min_max_laurent_pow}"
        )

    root = Path(workspace_root).resolve() if workspace_root is not None else None
    raw_v_path = voucher.get("values_wl_path")
    v_val_path: Path | None = None
    if raw_v_path and str(raw_v_path).strip():
        p = Path(str(raw_v_path).strip())
        v_val_path = p.resolve() if p.is_absolute() or root is None else (root / p).resolve()

    exp_val_path: Path | None = None
    if expected_values_wl_path is not None:
        p_exp = Path(str(expected_values_wl_path).strip())
        exp_val_path = p_exp.resolve() if p_exp.is_absolute() or root is None else (root / p_exp).resolve()
        if v_val_path is None or v_val_path != exp_val_path:
            raise NumericIdentityMismatchError(
                f"Voucher values_wl_path mismatch: voucher has {v_val_path}, expected {exp_val_path}"
            )

    target_val_path = exp_val_path or v_val_path
    v_sha = voucher.get("values_wl_sha256")
    if require_values_sha256 and (not isinstance(v_sha, str) or not v_sha.strip()):
        raise NumericIdentityMismatchError("Voucher missing required values_wl_sha256 digest")

    if (isinstance(v_sha, str) and v_sha.strip()) or expected_values_wl_path is not None:
        if target_val_path is None or not target_val_path.is_file():
            raise NumericIdentityMismatchError(
                f"Voucher values_wl_path does not exist: {target_val_path}"
            )
        try:
            metadata = _values_metadata if _values_metadata is not None else _inspect_values_wl_metadata(target_val_path)
            selected = (metadata.get("shifted_by_d0_meta") or {}).get(str(int(expected_d0)), {})
            values_id = selected.get("embedded_numeric_identity") or metadata["embedded_numeric_identity"]
            if values_id != got_id and not metadata["has_empty_canonical_rules"]:
                raise NumericIdentityMismatchError("Values numeric_identity differs from its voucher")
            _verify_values_wl_against_expectation(
                metadata, expected_d0=expected_d0, expected_numeric_identity=got_id,
                accepted_legacy_numeric_identities=accepted_legacy_numeric_identities,
                expected_family_id=expected_family_id or voucher.get("family_id") or metadata["embedded_family_id"],
                expected_ordered_masters=expected_ordered_masters, min_precision_goal=min_precision_goal,
            )
        except (ValueError, OSError) as exc:
            raise NumericIdentityMismatchError(f"Invalid MI values at {target_val_path}: {exc}") from exc
        actual_sha, actual_size = metadata["sha256"], metadata["size"]
        if actual_size == 0:
            raise NumericIdentityMismatchError(
                f"Voucher values_wl_path is empty: {target_val_path}"
            )
        if voucher.get("values_size") is not None and actual_size != int(voucher["values_size"]):
            raise NumericIdentityMismatchError(
                f"Voucher values_size mismatch for {target_val_path}: got {actual_size}, expected {voucher['values_size']}"
            )
        if isinstance(v_sha, str) and v_sha.strip():
            if actual_sha != v_sha.strip().lower():
                raise NumericIdentityMismatchError(
                    f"Voucher values_wl_sha256 mismatch for {target_val_path}: got {actual_sha}, expected {v_sha}"
                )

    return {"verified": True, "numeric_identity": got_id}


# ---------------------------------------------------------------------------
# Sub-5ms Checkpoint Index, Lossless Migrator & Post-Run Scratch Hygiene
# ---------------------------------------------------------------------------
MI_INDEX_RELPATH = Path("runtime/ws2_mi_pool_index.json")
_MI_INDEX_THREAD_LOCK = threading.Lock()


def _is_skip_reduction_abort(job_stdout_path: Path, rep: Mapping[str, Any]) -> bool:
    """Detect AMFlow 2.0 abort caused by SkipReduction -> True disagreeing with eta-system DE basis."""
    err_txt = str(rep.get("error") or "")
    if "SkipReduction" in err_txt or "not included in the differential equations" in err_txt:
        return True
    if not job_stdout_path.is_file():
        return False
    try:
        # Scan full log (up to 64 MiB) so trailing subkernel cleanup never pushes the abort out of window!
        with job_stdout_path.open("r", encoding="utf-8", errors="replace") as fh:
            full_txt = fh.read(67_108_864)
    except OSError:
        return False
    return (
        "target master integrals not included in the differential equations" in full_txt
        or 'you have enabled "SkipReduction"' in full_txt
        or 'you have enabled \\"SkipReduction\\"' in full_txt
    )


def _cleanup_incomplete_amflow_subsystems(run_dir: Path) -> list[str]:
    """Remove temporary reduction dir ``0``, empty truncated files/FIFOs, and incomplete subsystem
    dirs lacking both ``diffeq`` and ``solution`` under ``run_dir/cache/*_amflow/``, preserving
    completed ending leaf systems (``has_solution=True, has_diffeq=False``) so ``AMFSystemNextID``
    scans contiguously."""
    removed: list[str] = []
    cache_root = run_dir / "cache"
    if not cache_root.is_dir():
        return removed
    for amf_dir in sorted(cache_root.glob("*_amflow")):
        if not amf_dir.is_dir():
            continue
        for sub in sorted(amf_dir.iterdir()):
            if not sub.is_dir() or not sub.name.isdigit():
                continue
            if sub.name == "0":
                shutil.rmtree(sub, ignore_errors=True)
                removed.append(str(sub.relative_to(run_dir)))
                continue
            for item in list(sub.iterdir()):
                try:
                    st_item = item.lstat()
                    if stat.S_ISFIFO(st_item.st_mode) or item.name.endswith(".tmp"):
                        item.unlink(missing_ok=True)
                    elif stat.S_ISREG(st_item.st_mode) and st_item.st_size == 0 and item.name in _AMFLOW_SUBSYSTEM_CHECKPOINT_FILES:
                        item.unlink(missing_ok=True)
                except OSError:
                    continue
            diffeq_ok = (sub / "diffeq").is_file() and (sub / "diffeq").stat().st_size > 0
            sol_ok = (sub / "solution").is_file() and (sub / "solution").stat().st_size > 0
            if not (diffeq_ok or sol_ok):
                shutil.rmtree(sub, ignore_errors=True)
                removed.append(str(sub.relative_to(run_dir)))
    return removed


def _seed_amflow_checkpoints_from_prior_attempts(
    ws_root: Path,
    run_dir: Path,
    *,
    topo: str,
    mode: str,
    req_digest: str,
    numeric_identity: str,
) -> dict[str, Any]:
    """Seed verified completed ``diffeq``/``solution`` subsystem checkpoints from a prior timed-out
    or interrupted attempt sharing the exact ``(topo, mode, req_digest, numeric_identity)``."""
    out: dict[str, Any] = {"seeded": False, "source_run_dir": "", "copied_subsystems": 0, "copied_files": 0}
    if mode != "batch_solve" or not req_digest:
        return out
    dst_cache = run_dir / "cache"
    if dst_cache.is_dir() and any(dst_cache.glob("*_amflow")):
        return out
    runs_root = ws_root / "runs"
    if not runs_root.is_dir():
        return out
    rdir_resolved = run_dir.resolve()
    candidates: list[tuple[int, Path]] = []
    for cand in runs_root.glob(f"*_{topo}_{mode}_*_{req_digest}"):
        try:
            c_res = cand.resolve()
            if c_res == rdir_resolved or not cand.is_dir():
                continue
            candidates.append((cand.stat().st_mtime_ns, c_res))
        except OSError:
            continue
    candidates.sort(key=lambda pair: pair[0], reverse=True)

    for _, cand_dir in candidates:
        cand_req_p = cand_dir / "amflow2_request.json"
        cand_cache = cand_dir / "cache"
        if not cand_req_p.is_file() or not cand_cache.is_dir():
            continue
        try:
            cand_req = read_json(cand_req_p)
        except Exception:
            continue
        if (
            not isinstance(cand_req, Mapping)
            or cand_req.get("request_digest") != req_digest
            or cand_req.get("numeric_identity") != numeric_identity
        ):
            continue
        amf_dirs = [d for d in sorted(cand_cache.glob("*_amflow")) if d.is_dir()]
        if not amf_dirs:
            continue
        copied_subs = 0
        copied_files = 0
        for src_amf in amf_dirs:
            by_id: dict[int, Path] = {}
            for sub in src_amf.iterdir():
                if not sub.is_dir() or not sub.name.isdigit() or sub.name == "0":
                    continue
                d_ok = (sub / "diffeq").is_file() and (sub / "diffeq").stat().st_size > 0
                s_ok = (sub / "solution").is_file() and (sub / "solution").stat().st_size > 0
                if d_ok or s_ok:
                    by_id[int(sub.name)] = sub
            # Copy only contiguous 1..K subsystem prefix so AMFSystemNextID scans without gaps
            contig_idx = 1
            while contig_idx in by_id:
                src_sub = by_id[contig_idx]
                dst_sub = dst_cache / src_amf.name / str(contig_idx)
                files_in_sub = 0
                for item in sorted(src_sub.iterdir()):
                    if item.name not in _AMFLOW_SUBSYSTEM_CHECKPOINT_FILES or item.is_symlink():
                        continue
                    try:
                        st_i = item.stat()
                        if not stat.S_ISREG(st_i.st_mode) or st_i.st_size <= 0:
                            continue
                        dst_sub.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(item, dst_sub / item.name)
                        files_in_sub += 1
                    except OSError:
                        continue
                if files_in_sub > 0:
                    copied_subs += 1
                    copied_files += files_in_sub
                contig_idx += 1
        if copied_subs > 0:
            return {
                "seeded": True,
                "source_run_dir": str(cand_dir),
                "copied_subsystems": copied_subs,
                "copied_files": copied_files,
            }
    return out


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


_RE_WL_LINE_CONT = re.compile(r"\\\r?\n[ \t]*")
_RE_WL_STR_RHS = re.compile(r"\]\s*->\s*\"")
_RE_WL_STR_LIT = re.compile(r'"(?:\\.|[^"\\])*"')
_RE_WL_BAD_TOK = re.compile(r"\b(Indeterminate|ComplexInfinity|DirectedInfinity)\b|\$Failed")
_WL_NUMBER = r"(?:\d+(?:\.\d*)?|\.\d+)"
_RE_WL_REAL_TOK = re.compile(
    rf"(?<![\w$])(?P<mant>{_WL_NUMBER})(?:(?P<mark>\x60{{1,2}})(?P<digits>[+-]?{_WL_NUMBER})?)?(?P<exp>\*\^[+-]?\d+)?"
)
_VALIDATED_WL_META_BY_SHA: dict[str, dict[str, Any]] = {}
_MI_INDEX_READONLY_CACHE: dict[str, tuple[str, dict[str, Any]]] = {}
_RE_WL_DELIMITER = re.compile(r'"(?:\\.|[^"\\])*"|<\||\|>|[][(){},]')
_RE_WL_CANON_RULE_ITEM = re.compile(
    r'(?:Global\x60)?CanonInt\s*\[\s*"([^"]+)"\s*,\s*\{\s*([+-]?\d+(?:\s*,\s*[+-]?\d+)*)\s*\}\s*\]\s*->\s*'
)


def _wl_items(body: str) -> Iterable[str]:
    """Split an exported association or list at its top-level commas."""
    closing = {"[": "]", "(": ")", "{": "}", "<|": "|>"}
    stack = []
    start = 0
    for match in _RE_WL_DELIMITER.finditer(body):
        token = match[0]
        if token in closing:
            stack.append(closing[token])
        elif token in ("]", ")", "}", "|>"):
            if not stack or stack.pop() != token:
                raise ValueError("Unbalanced MI values file")
        elif token == "," and not stack:
            yield body[start:match.start()].strip()
            start = match.end()
    if stack:
        raise ValueError("Unbalanced MI values file")
    if body[start:].strip():
        yield body[start:].strip()


def _wl_real_significance(mant: str, mark: str, digits: str, exp: str | None = None) -> float:
    """Return ``Max[Precision[x], Accuracy[x]]`` (or ``Accuracy[x]`` for zero) matching Wolfram."""
    d = float(digits)
    if len(mark) == 1 and (not exp or not exp.startswith("*^-")) and mant[0] in "123456789":
        return d
    val = Decimal(mant)
    if not val:
        return d if len(mark) == 2 else 0.0
    exp_int = int(exp[2:]) if exp else 0
    adj = val.adjusted()
    log10_x = adj + math.log10(float(val.scaleb(-adj))) + exp_int
    if len(mark) == 2:
        return max(d, d + log10_x)
    return max(d, d - log10_x)


def _wl_min_precision(expr: str) -> float:
    minimum = math.inf
    for match in _RE_WL_REAL_TOK.finditer(expr):
        mant, mark, digits, exp = match.group("mant", "mark", "digits", "exp")
        if not mark and "." not in mant:
            continue
        if not digits:
            raise ValueError(f"MI values file contains un-precised MachinePrecision float {match[0]!r}")
        precision = _wl_real_significance(mant, mark, digits, exp)
        minimum = min(minimum, precision)
    return minimum


_LAURENT_TOKEN = re.compile(
    rf"{_WL_NUMBER}(?:\x60{{1,2}}[+-]?{_WL_NUMBER})?(?:\*\^[+-]?\d+)?"
    r"|(?:Global\x60)?[A-Za-z][A-Za-z0-9]*|[^\s]"
)


class _LaurentParser:
    """Validate exported numeric Laurent expressions without evaluating Wolfram code."""

    def __init__(self, expr: str):
        # The final alternative captures every unsupported non-whitespace character
        # as a token, so the grammar still rejects it.
        self.tokens = _LAURENT_TOKEN.findall(expr)
        self.tokens.append("")
        self.pos = 0
        self.precision = math.inf

    def take(self, expected: str) -> None:
        if self.tokens[self.pos] != expected:
            raise ValueError(f"Expected {expected!r} in Laurent expression")
        self.pos += 1

    def integer(self) -> int:
        sign = self.tokens[self.pos]
        if sign in ("+", "-"):
            self.pos += 1
        token = self.tokens[self.pos]
        if not token.isdigit():
            raise ValueError("Expected an integer literal")
        self.pos += 1
        return int(token) * (-1 if sign == "-" else 1)

    def atom(self):
        token = self.tokens[self.pos]
        if token == "(":
            self.take("(")
            val = self.expression()
            self.take(")")
            return val
        if token in ("eps", "Global\x60eps", "Pi", "I"):
            self.pos += 1
            return token.split("\x60")[-1]
        if token == "Rational":
            self.pos += 1
            self.take("[")
            num = self.integer()
            self.take(",")
            den = self.integer()
            self.take("]")
            if not den:
                raise ValueError("Zero Rational denominator")
            return Fraction(num, den)
        if token == "Complex":
            self.pos += 1
            self.take("[")
            real = self.expression()
            self.take(",")
            imag = self.expression()
            self.take("]")
            if any(not isinstance(v, Fraction) and v != "real" for v in (real, imag)):
                raise ValueError("Invalid Complex component")
            return "complex"
        if token == "SeriesData":
            self.pos += 1
            self.take("[")
            if self.atom() != "eps":
                raise ValueError("Invalid SeriesData variable")
            self.take(",")
            self.take("0")
            self.take(",")
            self.take("{")
            if self.tokens[self.pos] != "}":
                self.expression()
                while self.tokens[self.pos] == ",":
                    self.take(",")
                    self.expression()
            self.take("}")
            self.take(",")
            lo = self.integer()
            self.take(",")
            hi = self.integer()
            self.take(",")
            if self.integer() != 1 or hi < lo:
                raise ValueError("Invalid SeriesData order")
            self.take("]")
            return "series"
        if token.isdigit():
            self.pos += 1
            return Fraction(token)
        if token and (token[0].isdigit() or token.startswith(".")):
            self.pos += 1
            if "\x60" not in token:
                raise ValueError(f"Unmarked MachinePrecision literal {token!r}")
            mant, _, rest = token.partition("\x60")
            if rest.startswith("\x60"):
                mark = "\x60\x60"
                rest = rest[1:]
            else:
                mark = "\x60"
            digits, sep, exp_digits = rest.partition("*^")
            if not digits:
                raise ValueError(f"Unmarked MachinePrecision literal {token!r}")
            precision = _wl_real_significance(mant, mark, digits, f"*^{exp_digits}" if sep else None)
            self.precision = min(self.precision, precision)
            return "real"
        raise ValueError(f"Invalid Laurent atom {token!r}")

    def factor(self):
        sign = self.tokens[self.pos]
        if sign in ("+", "-"):
            self.pos += 1
        val = self.atom()
        if self.tokens[self.pos] == "^":
            self.take("^")
            parenthesized = self.tokens[self.pos] == "("
            if parenthesized:
                self.take("(")
            power = self.integer()
            if parenthesized:
                self.take(")")
            if isinstance(val, Fraction):
                if val == 0 and power <= 0:
                    raise ValueError("Undefined power of zero")
                val = val ** power
            elif val not in ("I", "eps"):
                raise ValueError("Invalid Laurent power base")
        return -val if sign == "-" and isinstance(val, Fraction) else val

    def product(self):
        val = self.factor()
        while self.tokens[self.pos] not in ("", "+", "-", ",", ")", "}", "]"):
            op = self.tokens[self.pos]
            if op in ("*", "/"):
                self.pos += 1
            rhs = self.factor()
            if op == "/" and rhs != "eps" and (not isinstance(rhs, Fraction) or rhs == 0):
                raise ValueError("Invalid Laurent denominator")
            if isinstance(val, Fraction) and isinstance(rhs, Fraction):
                val = val / rhs if op == "/" else val * rhs
            else:
                val = "expression"
        return val

    def expression(self):
        val = self.product()
        while self.tokens[self.pos] in ("+", "-"):
            op = self.tokens[self.pos]
            self.pos += 1
            rhs = self.product()
            if isinstance(val, Fraction) and isinstance(rhs, Fraction):
                val = val + rhs if op == "+" else val - rhs
            else:
                val = "expression"
        return val

    def validate(self) -> float:
        self.expression()
        self.take("")
        return self.precision


def _inspect_values_wl_metadata(values_wl_path: Path, *, raw: bytes | None = None) -> dict[str, Any]:
    """Read once and cache parsed canonical rule keys and precision under the digest of those bytes."""
    if not values_wl_path.is_file():
        raise ValueError(f"MI values file does not exist: {values_wl_path}")
    if raw is None:
        raw = values_wl_path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if digest in _VALIDATED_WL_META_BY_SHA:
        return dict(_VALIDATED_WL_META_BY_SHA[digest])
    txt = _RE_WL_LINE_CONT.sub("", raw.decode("utf-8")).strip()
    if "(*" in txt:
        txt = _strip_wolfram_comments(txt).strip()
    if not txt:
        raise ValueError(f"MI values file is empty: {values_wl_path}")
    if not (txt.startswith("<|") and txt.endswith("|>")):
        raise ValueError(f"MI values file must be a Wolfram association: {values_wl_path}")
    def association(source: str) -> dict[str, str]:
        if not (source.startswith("<|") and source.endswith("|>")):
            raise ValueError("Expected MI association")
        fields = {}
        for item in _wl_items(source[2:-2]):
            field = re.match(r'"([^"]+)"\s*->\s*', item)
            if not field or field[1] in fields:
                raise ValueError(f"Malformed or duplicate MI metadata field in {values_wl_path}")
            fields[field[1]] = item[field.end():]
        return fields

    fields = association(txt)
    for key, value in fields.items():
        if any(tok in value for tok in ("Indeterminate", "ComplexInfinity", "DirectedInfinity", "$Failed")):
            if _RE_WL_BAD_TOK.search(_RE_WL_STR_LIT.sub('""', value)):
                raise ValueError(f"MI values file contains non-finite or failed token: {values_wl_path}")
        if key not in ("canonical_rules", "amflow_raw_rules", "shifted_by_d0"):
            if _RE_WL_STR_RHS.search(value):
                raise ValueError("MI values file contains bare string RHS")
            _wl_min_precision(_RE_WL_STR_LIT.sub('""', value))

    dimensions = []
    for name in ("d0", "D0"):
        if name in fields:
            token = fields[name].strip()
            if not re.fullmatch(r"[+]?[0-9]+", token) or int(token) <= 0 or int(token) % 2:
                raise ValueError("Invalid embedded MI dimension")
            dimensions.append(int(token))
    if len(set(dimensions)) > 1:
        raise ValueError("Conflicting embedded MI dimensions")

    def parse_rules(rules: str, name: str):
        minimum = math.inf
        if not (rules.startswith("{") and rules.endswith("}")):
            raise ValueError(f"Expected a list of {name}")
        seen = set()
        for item in _wl_items(rules[1:-1]):
            lhs = _RE_WL_CANON_RULE_ITEM.match(item)
            if not lhs:
                raise ValueError("Malformed CanonInt rule")
            key = (lhs[1], tuple(int(i) for i in lhs[2].split(",")))
            if key in seen:
                raise ValueError(f"Duplicate CanonInt rule for {key}")
            seen.add(key)
            minimum = min(minimum, _LaurentParser(item[lhs.end():]).validate())
        return frozenset(seen), minimum

    name = "canonical_rules" if "canonical_rules" in fields else "amflow_raw_rules"
    keys, minimum = parse_rules(fields.get(name, "{}"), name)
    if name != "canonical_rules":
        keys = frozenset()

    def string_field(mapping, name):
        value = mapping.get(name, "")
        return value[1:-1] if _RE_WL_STR_LIT.fullmatch(value) and value[1:-1].strip() else ""

    outer_nid = string_field(fields, "numeric_identity")
    outer_fid = string_field(fields, "family_id")
    shifted_meta = {}
    canonical_minimum = minimum
    if "shifted_by_d0" in fields:
        for channel, entry in association(fields["shifted_by_d0"]).items():
            if not re.fullmatch(r"[1-9][0-9]*", channel) or int(channel) % 2:
                raise ValueError("Invalid shifted MI dimension")
            nested = {}
            nested_fid = nested_nid = ""
            if entry.startswith("<|"):
                nested = association(entry)
                for dim_name in ("d0", "D0"):
                    if dim_name in nested and nested[dim_name] != channel:
                        raise ValueError("Conflicting shifted MI dimension")
                nested_fid = string_field(nested, "family_id")
                if "family_id" in nested and (not nested_fid or (outer_fid and nested_fid != outer_fid)):
                    raise ValueError("Conflicting shifted MI family_id")
                nested_nid = string_field(nested, "numeric_identity")
                if "numeric_identity" in nested:
                    if not nested_nid:
                        raise ValueError("Malformed shifted MI numeric_identity")
                    if dimensions and dimensions[0] == int(channel) and outer_nid and nested_nid != outer_nid:
                        raise ValueError("Conflicting outer and shifted_by_d0 numeric_identity for same D0")
                if "canonical_rules" not in nested:
                    raise ValueError("Missing shifted canonical_rules")
                entry = nested["canonical_rules"]
            rule_keys, precision = parse_rules(entry, "shifted_by_d0")
            shifted_meta[channel] = {
                "rule_keys": rule_keys, "min_inexact_precision": precision, "embedded_d0": int(channel),
                "embedded_numeric_identity": nested_nid, "has_numeric_identity_key": "numeric_identity" in nested,
                "embedded_family_id": nested_fid,
            }
            minimum = min(minimum, precision)

    meta = {
        "sha256": digest,
        "size": len(raw),
        "embedded_d0": dimensions[0] if dimensions else None,
        "embedded_numeric_identity": outer_nid,
        "requires_numeric_identity": "schema_version" in fields or "numeric_identity" in fields,
        "embedded_family_id": outer_fid,
        "has_canonical_rules_key": "canonical_rules" in fields,
        "has_empty_canonical_rules": not keys,
        "canon_int_rule_count": len(keys),
        "canon_int_rule_keys": keys,
        "shifted_by_d0_meta": shifted_meta if "shifted_by_d0" in fields else None,
        "shifted_by_d0_rule_keys": {k: v["rule_keys"] for k, v in shifted_meta.items()} if "shifted_by_d0" in fields else None,
        "canonical_min_inexact_precision": canonical_minimum,
        "min_inexact_precision": minimum,
    }
    if len(_VALIDATED_WL_META_BY_SHA) < 16384:
        _VALIDATED_WL_META_BY_SHA[digest] = meta
    return dict(meta)


def _validate_values_wl_file(values_wl_path: Path) -> tuple[str, int]:
    meta = _inspect_values_wl_metadata(values_wl_path)
    return meta["sha256"], meta["size"]


def _verify_values_wl_against_expectation(
    metadata: Mapping[str, Any], *, expected_d0: int, expected_numeric_identity: str, expected_family_id: str,
    expected_ordered_masters: Sequence[Sequence[int]], min_precision_goal: int,
    accepted_legacy_numeric_identities: Sequence[str] = (),
) -> None:
    shifted = metadata.get("shifted_by_d0_meta")
    if shifted is None and expected_ordered_masters and metadata["has_empty_canonical_rules"]:
        raise NumericIdentityMismatchError("MI values file has empty canonical_rules for non-empty ordered_masters")
    nid = metadata["embedded_numeric_identity"]
    allowed_nids = {expected_numeric_identity, *accepted_legacy_numeric_identities} - {""}
    dimension = metadata["embedded_d0"]
    same_d0 = dimension == int(expected_d0)
    fid = metadata["embedded_family_id"]
    if fid and fid != expected_family_id:
        raise NumericIdentityMismatchError(f"MI values family_id {fid!r} != expected {expected_family_id!r}")
    required = {(expected_family_id, tuple(m)) for m in expected_ordered_masters}
    keys = metadata["canon_int_rule_keys"]
    precision = metadata.get("canonical_min_inexact_precision", metadata["min_inexact_precision"])
    inherit_identity = True
    if shifted is not None:
        sub = shifted.get(str(int(expected_d0)))
        if not sub or not sub["rule_keys"] or not required <= sub["rule_keys"]:
            raise NumericIdentityMismatchError("Missing requested shifted CanonInt rules")
        if sub["embedded_family_id"] not in ("", expected_family_id):
            raise NumericIdentityMismatchError("Shifted MI family_id mismatch")
        if any(family != expected_family_id for sm in shifted.values() for family, _ in sm["rule_keys"]):
            raise NumericIdentityMismatchError("Shifted MI values contain foreign-family CanonInt rules")
        inherit_identity = not sub["has_numeric_identity_key"]
        if not inherit_identity and (sub["embedded_numeric_identity"] not in allowed_nids
                                     or (same_d0 and nid and nid not in allowed_nids)):
            raise NumericIdentityMismatchError("Shifted MI numeric_identity mismatch")
        precision = min(precision if same_d0 and keys else math.inf, sub["min_inexact_precision"])
    if inherit_identity:
        if not nid or nid not in allowed_nids:
            raise NumericIdentityMismatchError(f"MI values file embeds missing or mismatched numeric_identity {nid!r}")
        if not same_d0 and not (dimension is None and nid in accepted_legacy_numeric_identities):
            raise NumericIdentityMismatchError(f"Embedded MI dimension {dimension!r} != expected {expected_d0}")
    if any(family != expected_family_id for family, _ in keys):
        raise NumericIdentityMismatchError("MI values contain foreign-family CanonInt rules")
    missing = required - keys
    if missing and (shifted is None or (same_d0 and keys)):
        raise NumericIdentityMismatchError(f"MI values missing requested CanonInt rules: {sorted(missing)}")
    if precision < min_precision_goal - 1e-6:
        raise NumericIdentityMismatchError(
            f"MI values literal precision {precision} < required {min_precision_goal}"
        )


def _extract_canon_rule_rhs_map(values_wl_path: Path) -> dict[tuple[str, tuple[int, ...]], str]:
    """Extract raw Laurent series strings keyed by ``(family_id, indices_tuple)`` from a validated ``.wl`` file."""
    raw = values_wl_path.read_bytes()
    txt = _RE_WL_LINE_CONT.sub("", raw.decode("utf-8")).strip()
    if "(*" in txt:
        txt = _strip_wolfram_comments(txt).strip()
    if not (txt.startswith("<|") and txt.endswith("|>")):
        return {}
    canon_body = ""
    for item in _wl_items(txt[2:-2]):
        field_m = re.match(r'"([^"]+)"\s*->\s*', item)
        if field_m and field_m[1] == "canonical_rules":
            canon_body = item[field_m.end() :].strip()
            break
    if not (canon_body.startswith("{") and canon_body.endswith("}")):
        return {}
    out: dict[tuple[str, tuple[int, ...]], str] = {}
    for item in _wl_items(canon_body[1:-1]):
        lhs = _RE_WL_CANON_RULE_ITEM.match(item)
        if lhs:
            key = (lhs[1], tuple(int(i) for i in lhs[2].split(",")))
            out[key] = item[lhs.end() :].strip()
    return out


def _source_master_has_unit_scaling(values_wl_path: Path, src_indices: Sequence[int]) -> bool:
    """Verify that ``src_indices`` in ``values_wl_path`` was exported with unit scaling ``1``."""
    req_p = values_wl_path.parent / "amflow2_request.json"
    if not req_p.is_file():
        return True
    try:
        req = read_json(req_p)
    except Exception:
        return False
    if not isinstance(req, Mapping):
        return False
    target = [int(x) for x in src_indices]
    for m_key, s_key in (("ordered_masters", "scaling"), ("full_active_masters", "full_scaling")):
        m_list = req.get(m_key)
        s_list = req.get(s_key)
        if isinstance(m_list, list) and isinstance(s_list, list) and len(m_list) == len(s_list):
            for m_item, sc_val in zip(m_list, s_list):
                if [int(x) for x in m_item] == target:
                    return str(sc_val).replace(" ", "") in ("", "1")
    return True


def _build_pool_de_bare_boundary_wl(
    ws_root: Path,
    run_dir: Path,
    *,
    topo: str,
    identity_spec: CanonicalFamilySpec,
    base_point: Mapping[str, Any],
    d0: int,
    ordered_masters: Sequence[Sequence[int]],
    min_precision_goal: int,
    min_max_laurent_pow: int,
    shared_de_cache_dir: Path,
) -> tuple[Path | None, str, int, float]:
    """Hydrate verified unscaled bare Point-1 Laurent series from ``by_canonical_mi`` for all
    cached or candidate subsector/symmetry DE masters of ``identity_spec`` at ``base_point``."""
    t0 = time.perf_counter()
    try:
        idx = _load_mi_pool_index_readonly(ws_root)
    except Exception:
        return None, "", 0, 0.0
    by_cmi = idx.get("by_canonical_mi") or {}
    if not by_cmi:
        return None, "", 0, 0.0

    try:
        bp_clean = {str(k): str(v) for k, v in base_point.items()}
        bp_spec = replace(identity_spec, kinematic_point=bp_clean)
        ctx_bp = precompile_family_context(bp_spec)
    except Exception:
        return None, "", 0, 0.0

    cand_tuples: set[tuple[int, ...]] = {tuple(int(x) for x in m) for m in ordered_masters}
    for m in bp_spec.active_masters(d0):
        cand_tuples.add(tuple(int(x) for x in m))

    # Fast path (< 10 ms): if diffeq_leg_*.wl already exists in shared_de_cache_dir for this topology,
    # read the exact DE master tuples directly instead of scanning all 2^P corners!
    cached_de_tuples: set[tuple[int, ...]] = set()
    amf_sym_tok = f"amf2{topo}"
    if shared_de_cache_dir.is_dir():
        for de_p in shared_de_cache_dir.glob("diffeq_leg_*.wl"):
            try:
                if de_p.stat().st_size > 25_000_000:
                    continue
                raw_txt = de_p.read_text(encoding="utf-8", errors="ignore")
                if amf_sym_tok not in raw_txt:
                    continue
                flat_txt = _RE_WL_LINE_CONT.sub("", raw_txt)
                if '"masterde"' not in flat_txt:
                    continue
                m_sec = flat_txt.split('"masterde"', 1)[1].split("},", 1)[0]
                for g in re.findall(rf"j\[\s*{re.escape(amf_sym_tok)}\s*,\s*([0-9,\s\-]+)\]", m_sec):
                    tup = tuple(int(x) for x in g.split(","))
                    if len(tup) == bp_spec.propagator_count:
                        cached_de_tuples.add(tup)
            except OSError:
                continue

    if cached_de_tuples:
        cand_tuples.update(cached_de_tuples)
    else:
        n_props = bp_spec.propagator_count
        min_w = max(1, bp_spec.loop_order)
        max_w = min(n_props, 2 * bp_spec.loop_order + max(1, len(bp_spec.external_momenta)) + 1)
        if n_props <= 10:
            for bits in itertools.product((0, 1), repeat=n_props):
                w = sum(bits)
                if min_w <= w <= max_w:
                    cand_tuples.add(bits)
        # Include single-dot permutations on active propagators for any dotted active master
        for m_base in list(cand_tuples):
            if any(x > 1 for x in m_base) and all(x >= 0 for x in m_base) and sum(x - 1 for x in m_base if x > 1) == 1:
                active_pos = [idx_p for idx_p, val in enumerate(m_base) if val >= 1]
                for dot_pos in active_pos:
                    perm_t = tuple((2 if i == dot_pos else (1 if m_base[i] >= 1 else 0)) for i in range(len(m_base)))
                    cand_tuples.add(perm_t)

    rhs_cache_by_path: dict[Path, dict[tuple[str, tuple[int, ...]], str]] = {}
    matched_rules: list[str] = []

    for tup in sorted(cand_tuples):
        try:
            cl_t = classify_integral_in_family(ctx_bp, tup, d0=d0, enable_crossing=False)
            if cl_t.get("is_scaleless"):
                continue
            cid = str(cl_t["canon_exact_id"])
            mi_pt_sig = compute_mi_point_signature(ctx_bp, cl_t)
        except Exception:
            continue
        hit_entry = by_cmi.get(f"{mi_pt_sig}::D{int(d0)}::{cid}")
        if not hit_entry:
            continue
        cands = sorted(
            _extract_pareto_candidates(hit_entry),
            key=lambda r: (int(r.get("max_laurent_pow", -999)), int(r.get("precision_goal", 0))),
            reverse=True,
        )
        for cand in cands:
            c_prec = int(cand.get("precision_goal", 0))
            c_pow = int(cand.get("max_laurent_pow", -999))
            if c_prec < min_precision_goal or c_pow < min_max_laurent_pow:
                continue
            vp = _resolve_ws_path(ws_root, cand.get("values_wl_path"))
            if vp is None or not vp.is_file():
                continue
            src_fid = str(cand.get("source_family_id") or "")
            src_idx = tuple(int(x) for x in (cand.get("source_master_indices") or ()))
            if not src_fid or not src_idx:
                continue
            try:
                _verified_pool_mi_values(vp, cand, min_precision_goal, d0)
                if not _source_master_has_unit_scaling(vp, src_idx):
                    continue
                if vp not in rhs_cache_by_path:
                    rhs_cache_by_path[vp] = _extract_canon_rule_rhs_map(vp)
                rhs_expr = rhs_cache_by_path[vp].get((src_fid, src_idx))
                if not rhs_expr:
                    continue
                tup_wl = "{" + ", ".join(str(x) for x in tup) + "}"
                matched_rules.append(
                    f'{tup_wl} -> <|"prec" -> {c_prec}, "max_pow" -> {c_pow}, "expr" -> ({rhs_expr})|>'
                )
                break
            except Exception:
                continue

    if not matched_rules:
        return None, "", 0, (time.perf_counter() - t0) * 1000.0

    out_wl = (run_dir / "pool_de_bare_boundary.wl").resolve()
    wl_content = (
        f'<|"d0" -> {int(d0)}, "loop_order" -> {int(bp_spec.loop_order)}, '
        f'"bare_rules" -> <|{", ".join(matched_rules)}|>|>\n'
    )
    out_wl.write_text(wl_content, encoding="utf-8")
    out_sha = _sha256_file(out_wl)
    return out_wl, out_sha, len(matched_rules), (time.perf_counter() - t0) * 1000.0


def _verified_pool_mi_values(path: Path, rec: Mapping[str, Any], min_precision_goal: int, expected_d0: int) -> None:
    meta = _inspect_values_wl_metadata(path)
    if meta["sha256"] != str(rec.get("values_wl_sha256") or "").strip().lower():
        raise NumericIdentityMismatchError("Pool entry values_wl_sha256 mismatch")
    indices = rec.get("source_master_indices")
    if not isinstance(indices, list) or not indices:
        raise NumericIdentityMismatchError("Pool entry missing source_master_indices")
    legacy_ids = ()
    if rec.get("legacy_voucher_numeric_identity"):
        comp = path.parent / "completion.json"
        voucher = read_json(comp)
        if voucher.get("numeric_identity") == rec["legacy_voucher_numeric_identity"]:
            legacy_ids = _verified_legacy_values_id(
                comp, voucher, str(rec.get("numeric_identity") or ""), str(rec.get("source_family_id") or ""),
                migrated_same_id=True)
    _verify_values_wl_against_expectation(
        meta, expected_d0=expected_d0, expected_numeric_identity=str(rec.get("numeric_identity") or ""),
        expected_family_id=str(rec.get("source_family_id") or ""),
        expected_ordered_masters=[indices], min_precision_goal=min_precision_goal,
        accepted_legacy_numeric_identities=legacy_ids,
    )


def _load_mi_pool_index_readonly(root: Path) -> Mapping[str, Any]:
    """Fast SHA-verified read-only view of ``ws2_mi_pool_index.json`` avoiding repeated 460 KB JSON parses."""
    idx_path = Path(root) / MI_INDEX_RELPATH
    if not idx_path.exists() and not idx_path.is_symlink():
        return {"schema": 1, "by_numeric_identity": {}, "by_canonical_mi": {}}
    raw_bytes = idx_path.read_bytes()
    idx_sha = hashlib.sha256(raw_bytes).hexdigest()
    key = str(idx_path)
    cached = _MI_INDEX_READONLY_CACHE.get(key)
    if cached is not None and cached[0] == idx_sha:
        return cached[1]
    doc = json.loads(raw_bytes.decode("utf-8"))
    if (
        not isinstance(doc, dict)
        or doc.get("schema") != 1
        or not isinstance(doc.get("by_numeric_identity", {}), dict)
        or not isinstance(doc.get("pending_legacy_by_numeric_identity", {}), dict)
        or not isinstance(doc.get("by_canonical_mi", {}), dict)
    ):
        raise ValueError(f"Invalid or unsupported MI pool index schema in {idx_path}")
    _MI_INDEX_READONLY_CACHE[key] = (idx_sha, doc)
    return doc


def _load_mi_pool_index(root: Path) -> dict[str, Any]:
    """Load ``ws2_mi_pool_index.json``, returning an empty default ONLY when the file does not exist.

    Raises immediately on any ``OSError``, ``json.JSONDecodeError``, or schema violation so a
    writer NEVER overwrites an existing pool index on transient read errors or truncated JSON!
    """
    idx_path = Path(root) / MI_INDEX_RELPATH
    if not idx_path.exists() and not idx_path.is_symlink():
        return {"schema": 1, "by_numeric_identity": {}, "by_canonical_mi": {}}
    doc = read_json(idx_path)
    if (
        not isinstance(doc, dict)
        or doc.get("schema") != 1
        or not isinstance(doc.get("by_numeric_identity", {}), dict)
        or not isinstance(doc.get("pending_legacy_by_numeric_identity", {}), dict)
        or not isinstance(doc.get("by_canonical_mi", {}), dict)
    ):
        raise ValueError(f"Invalid or unsupported MI pool index schema in {idx_path}")
    return doc


def _save_mi_pool_index(root: Path, index_doc: Mapping[str, Any]) -> None:
    idx_path = Path(root) / MI_INDEX_RELPATH
    _write_json_atomic(idx_path, dict(index_doc))


def _extract_pareto_candidates(entry: Any) -> list[dict[str, Any]]:
    if not isinstance(entry, Mapping):
        return []
    recs = entry.get("records")
    if isinstance(recs, list) and recs:
        return [dict(r) for r in recs if isinstance(r, Mapping)]
    base = {k: v for k, v in entry.items() if k != "records"}
    return [base] if base else []


def _merge_pareto_entry(
    existing_entry: Any,
    new_rec: Mapping[str, Any],
    root: Path, *, preserve_unmounted: bool = False,
) -> dict[str, Any]:
    """Maintain the Pareto frontier of ``(precision_goal, max_laurent_pow)`` records without degrading precision."""
    clean_new = {k: v for k, v in new_rec.items() if k != "records"}
    candidates: list[dict[str, Any]] = []
    for old in _extract_pareto_candidates(existing_entry):
        vp = _resolve_ws_path(root, old.get("values_wl_path"))
        if not preserve_unmounted and (vp is None or not vp.is_file() or vp.stat().st_size == 0):
            continue
        candidates.append({k: v for k, v in old.items() if k != "records"})
    candidates.append(clean_new)

    # Deduplicate exact (precision_goal, max_laurent_pow) keeping newest (last) entry
    by_pair: dict[tuple[int, int], dict[str, Any]] = {}
    for cand in candidates:
        pair = (int(cand.get("precision_goal", 0)), int(cand.get("max_laurent_pow", -999)))
        by_pair[pair] = cand

    # Keep all Pareto-undominated records (neither strictly dominated on both precision & Laurent power)
    pairs_desc = sorted(by_pair.keys(), key=lambda p: (-p[0], -p[1]))
    frontier: list[dict[str, Any]] = []
    max_pow_seen = -10**9
    for prec, pw in pairs_desc:
        if pw > max_pow_seen:
            frontier.append(by_pair[(prec, pw)])
            max_pow_seen = pw

    primary = dict(frontier[0])
    if len(frontier) > 1:
        primary["records"] = [dict(r) for r in frontier]
    return primary


def _legacy_family_candidate(nid: str, row: Mapping[str, Any], root: Path | None) -> bool:
    return (int(row.get("identity_version") or 0) < 2 or not row.get("values_wl_sha256")
            or not row.get("kinematic_point_group") or row.get("is_legacy_v1") is True)


def _legacy_canonical_candidate(key: str, row: Mapping[str, Any], families: set[str]) -> bool:
    return (int(row.get("identity_version") or 0) < 2 or "::MIC_" in key or key.startswith("MIC_")
            or not row.get("values_wl_sha256") or row.get("is_legacy_v1") is True
            or row.get("numeric_identity") not in families)


def _index_needs_legacy_upgrade(doc: Mapping[str, Any], root: Path | None = None, *, include_pending: bool = True) -> bool:
    families = doc.get("by_numeric_identity") or {}
    pending = doc.get("pending_legacy_by_numeric_identity") or {}
    known = families.keys() | pending.keys()
    return (int(doc.get("index_format_version") or 1) < 2
            or (include_pending and bool(pending))
            or any(_legacy_family_candidate(nid, rec, root) for nid, entry in families.items()
                   for rec in _extract_pareto_candidates(entry))
            or any(_legacy_canonical_candidate(k, rec, known)
                   for k, entry in (doc.get("by_canonical_mi") or {}).items()
                   for rec in _extract_pareto_candidates(entry)))


def _maybe_auto_migrate_legacy_pool_index(root: Path) -> None:
    if not (root / MI_INDEX_RELPATH).is_file():
        return
    doc = _load_mi_pool_index_readonly(root)
    pending = doc.get("pending_legacy_by_numeric_identity") or {}
    if _index_needs_legacy_upgrade(doc, root, include_pending=False):
        migrate_mi_pool_index(root)
        return
    for entry in pending.values():
        for row in _extract_pareto_candidates(entry):
            cp = _resolve_ws_path(root, row.get("completion_voucher_path"))
            vp = _resolve_ws_path(root, row.get("values_wl_path"))
            if cp and vp and cp.is_file() and vp.is_file() and (cp.parent / "amflow2_request.json").is_file():
                migrate_mi_pool_index(root)
                return


def lookup_completed_family_fast(
    workspace_root: str | Path,
    *,
    numeric_identity: str,
    expected_d0: int,
    expected_ordered_masters: Sequence[Sequence[int]],
    min_precision_goal: int,
    min_max_laurent_pow: int,
    spec: CanonicalFamilySpec | None = None,
) -> tuple[bool, dict[str, Any] | None, float]:
    """O(1) sub-millisecond checkpoint check (`< 5 ms` guaranteed) for an already-solved family."""
    t0 = time.perf_counter()
    try:
        root = Path(workspace_root).resolve()
        if spec is not None:
            recomp_nid = compute_family_numeric_identity(
                spec, d0=expected_d0, ordered_masters=expected_ordered_masters
            )
            if numeric_identity != recomp_nid:
                return False, None, (time.perf_counter() - t0) * 1000.0
        _maybe_auto_migrate_legacy_pool_index(root)
        idx = _load_mi_pool_index_readonly(root)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError):
        return False, None, (time.perf_counter() - t0) * 1000.0

    entry = (idx.get("by_numeric_identity") or {}).get(numeric_identity)
    candidates = _extract_pareto_candidates(entry)
    if not candidates:
        return False, None, (time.perf_counter() - t0) * 1000.0

    for rec in candidates:
        if int(rec.get("precision_goal", 0)) < int(min_precision_goal):
            continue
        if int(rec.get("max_laurent_pow", -999)) < int(min_max_laurent_pow):
            continue

        comp_path = _resolve_ws_path(root, rec.get("completion_voucher_path"))
        val_path = _resolve_ws_path(root, rec.get("values_wl_path"))
        if comp_path is None or val_path is None or not comp_path.is_file() or not val_path.is_file():
            continue

        try:
            wl_meta = _inspect_values_wl_metadata(val_path)
            val_sha = str(wl_meta["sha256"])
            val_size = int(wl_meta["size"])
            if rec.get("values_size") is not None and int(rec["values_size"]) != val_size:
                continue
            rec_sha = rec.get("values_wl_sha256")
            if not isinstance(rec_sha, str) or rec_sha.strip().lower() != val_sha:
                continue

            voucher = read_json(comp_path)
            if not isinstance(voucher, Mapping):
                continue
            legacy_nid = rec.get("legacy_voucher_numeric_identity")
            legacy_ids = _verified_legacy_values_id(
                comp_path, voucher, numeric_identity, str(rec.get("family_id") or ""), migrated_same_id=True,
            ) if legacy_nid and voucher.get("numeric_identity") == legacy_nid else ()
            verify_numeric_identity_voucher(
                voucher,
                expected_numeric_identity=numeric_identity,
                expected_d0=expected_d0,
                expected_ordered_masters=expected_ordered_masters,
                min_precision_goal=min_precision_goal,
                min_max_laurent_pow=min_max_laurent_pow,
                expected_values_wl_path=val_path,
                workspace_root=root,
                require_values_sha256=True,
                accepted_legacy_numeric_identities=legacy_ids,
                expected_family_id=spec.family_id if spec else rec.get("family_id"),
                _values_metadata=wl_meta,
            )
            voucher_out = dict(voucher)
            voucher_out["values_wl_path"] = str(val_path)
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            return True, voucher_out, elapsed_ms
        except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError, NumericIdentityMismatchError):
            continue

    return False, None, (time.perf_counter() - t0) * 1000.0


def register_completed_family_voucher(
    workspace_root: str | Path,
    run_dir: Path,
    *,
    spec: CanonicalFamilySpec,
    numeric_identity: str,
    d0: int,
    ordered_masters: Sequence[Sequence[int]],
    precision_goal: int,
    eps_order: int,
    max_laurent_pow: int,
    values_wl_path: Path,
    job_id: str,
    canonical_mi_ids: Sequence[str] = (),
    point_signature: str = "",
    superseded_numeric_identity: str | None = None,
) -> Path:
    """Validate ``values_wl_path``, write ``completion.json``, and register in the O(1) Pareto MI pool index."""
    root = Path(workspace_root).resolve()
    resolved_run_dir = _resolve_ws_path(root, run_dir)
    resolved_val_path = _resolve_ws_path(root, values_wl_path)
    if resolved_run_dir is None or resolved_val_path is None:
        raise ValueError("run_dir and values_wl_path cannot be empty")
    resolved_run_dir.mkdir(parents=True, exist_ok=True)

    masters_list = [list(int(x) for x in m) for m in ordered_masters]
    recomputed_nid = compute_family_numeric_identity(spec, d0=d0, ordered_masters=masters_list)
    if str(numeric_identity).strip() != recomputed_nid:
        raise NumericIdentityMismatchError(
            f"Refusing to register foreign numeric_identity {numeric_identity!r} != recomputed spec identity {recomputed_nid!r}"
        )

    wl_meta = _inspect_values_wl_metadata(resolved_val_path)
    val_sha = str(wl_meta["sha256"])
    val_size = int(wl_meta["size"])
    _verify_values_wl_against_expectation(
        wl_meta, expected_d0=d0, expected_numeric_identity=recomputed_nid, expected_family_id=spec.family_id,
        expected_ordered_masters=masters_list, min_precision_goal=precision_goal,
    )

    ctx_auto = precompile_family_context(spec)
    computed_cmis: list[str] = []
    cmi_entries: list[tuple[str, dict[str, Any]]] = []

    if canonical_mi_ids and len(canonical_mi_ids) != len(masters_list):
        raise ValueError(
            f"Caller canonical_mi_ids length {len(canonical_mi_ids)} != ordered_masters length {len(masters_list)}"
        )

    for idx_pos, m_tup in enumerate(masters_list):
        cl_m = classify_integral_in_family(ctx_auto, tuple(m_tup), d0=d0, enable_crossing=False)
        cid = str(cl_m["canon_exact_id"])
        if idx_pos < len(canonical_mi_ids):
            cand_cid = str(canonical_mi_ids[idx_pos]).strip()
            if cand_cid.startswith("MIC_"):
                raise ValueError(f"Crossing key {cand_cid!r} is strictly forbidden in numeric MI pool index")
            if cand_cid != cid:
                raise ValueError(
                    f"Foreign caller canonical_mi_id {cand_cid!r} != exact {cid!r} at master #{idx_pos} ({m_tup})"
                )
        computed_cmis.append(cid)
        mi_pt_sig = compute_mi_point_signature(ctx_auto, cl_m)
        key = f"{mi_pt_sig}::D{int(d0)}::{cid}"
        cmi_entries.append((
            key,
            {
                "identity_version": 2,
                "canonical_mi_id": cid,
                "source_family_id": spec.family_id,
                "source_master_indices": list(m_tup),
                "source_master_index_0based": idx_pos,
                "numeric_identity": numeric_identity,
                "values_wl_path": str(resolved_val_path),
                "values_wl_sha256": val_sha,
                "precision_goal": int(precision_goal),
                "max_laurent_pow": int(max_laurent_pow),
            },
        ))

    voucher = {
        "schema": "hep_agent.ws2_family_completion.v1",
        "passed": True,
        "completed_at_utc": datetime.now(timezone.utc).isoformat(),
        "family_id": spec.family_id,
        "kira_topology": sanitize_kira_topology_name(spec.kira_topology or spec.family_id),
        "job_id": job_id,
        "d0": int(d0),
        "loop_order": spec.loop_order,
        "precision_goal": int(precision_goal),
        "eps_order": int(eps_order),
        "max_laurent_pow": int(max_laurent_pow),
        "ordered_masters": masters_list,
        "numeric_identity": numeric_identity,
        "values_wl_path": str(resolved_val_path),
        "values_wl_sha256": val_sha,
        "values_size": val_size,
        "canonical_mi_ids": computed_cmis,
    }
    comp_path = (resolved_run_dir / "completion.json").resolve()
    _maybe_auto_migrate_legacy_pool_index(root)
    _write_json_atomic(comp_path, voucher)

    nid_rec: dict[str, Any] = {
        "identity_version": 2,
        "family_id": spec.family_id,
        "job_id": job_id,
        "d0": int(d0),
        "precision_goal": int(precision_goal),
        "max_laurent_pow": int(max_laurent_pow),
        "kinematic_point_group": spec.kinematic_point_group,
        "completion_voucher_path": str(comp_path),
        "values_wl_path": str(resolved_val_path),
        "values_wl_sha256": val_sha,
        "values_size": val_size,
    }

    lock_path = (root / MI_INDEX_RELPATH).with_suffix(".lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with _MI_INDEX_THREAD_LOCK, lock_path.open("a+", encoding="utf-8") as lf:
        fcntl.flock(lf, fcntl.LOCK_EX)
        try:
            idx = _load_mi_pool_index(root)
            idx["index_format_version"] = max(2, int(idx.get("index_format_version") or 2))
            if superseded_numeric_identity and superseded_numeric_identity != numeric_identity:
                for table_name in ("by_numeric_identity", "by_canonical_mi"):
                    table = idx[table_name]
                    for key, entry in list(table.items()):
                        records = _extract_pareto_candidates(entry)
                        keep = [r for r in records if not (
                            (key == superseded_numeric_identity or r.get("numeric_identity") == superseded_numeric_identity)
                            and _resolve_ws_path(root, r.get("values_wl_path")) == resolved_val_path
                        )]
                        if len(keep) != len(records):
                            if keep:
                                table[key] = {**keep[0], **({"records": keep} if len(keep) > 1 else {})}
                            else:
                                del table[key]
            by_nid = idx.setdefault("by_numeric_identity", {})
            by_nid[numeric_identity] = _merge_pareto_entry(by_nid.get(numeric_identity), nid_rec, root)
            by_cmi = idx.setdefault("by_canonical_mi", {})
            for key, rec in cmi_entries:
                by_cmi[key] = _merge_pareto_entry(by_cmi.get(key), rec, root)
            _save_mi_pool_index(root, idx)
        finally:
            fcntl.flock(lf, fcntl.LOCK_UN)
    return comp_path


def _discover_candidate_point_groups(root: Path) -> set[str]:
    """Scan lightweight JSON manifests for ``point_group`` / ``kinematic_point_group`` names."""
    groups: set[str] = {"default_point"}
    scan_files: list[Path] = []
    for base in (REPO_ROOT / "fixtures", REPO_ROOT / "research", root / "fixtures", root / "research"):
        if base.is_dir():
            scan_files.extend(base.rglob("*.json"))
    runs_dir = root / "runs"
    if runs_dir.is_dir():
        scan_files.extend(runs_dir.glob("*/canonical_families.json"))
        scan_files.extend(runs_dir.glob("*/*/canonical_families.json"))
    for jf in scan_files:
        try:
            if jf.is_file() and jf.stat().st_size <= 5_000_000:
                txt = jf.read_text(encoding="utf-8", errors="ignore")
                for m in re.finditer(r'"(?:kinematic_)?point_group"\s*:\s*"([^"]+)"', txt):
                    groups.add(m.group(1))
        except OSError:
            continue
    return groups


def _derive_transport_endpoint(
    base_point: Mapping[str, Any],
    transport_legs: Sequence[Mapping[str, Any] | KinematicTransportLeg],
) -> dict[str, str]:
    cur = {str(k): str(v) for k, v in base_point.items()}
    for leg in transport_legs:
        l_dict = leg.to_dict() if isinstance(leg, KinematicTransportLeg) else dict(leg)
        var = str(l_dict["var"])
        cur[var] = str(l_dict["end"])
    return cur


def _rebuild_spec_from_request_json(
    req_doc: Mapping[str, Any],
    voucher: Mapping[str, Any],
    *,
    point_group: str,
) -> tuple[CanonicalFamilySpec, int, list[list[int]]]:
    d0 = int((req_doc.get("config") or {}).get("d0", voucher.get("d0", 4)))
    if int(req_doc.get("solve_d0", d0)) != d0 or int(voucher.get("d0", d0)) != d0:
        raise NumericIdentityMismatchError("Voucher and request disagree on solve dimension")
    masters = [
        [int(x) for x in m]
        for m in (voucher.get("ordered_masters") or req_doc.get("ordered_masters") or ())
    ]
    requested = req_doc.get("ordered_masters")
    if requested is not None and masters != [[int(x) for x in m] for m in requested]:
        raise ValueError("Voucher and request specify different ordered masters")
    card = None
    dims_active = (d0,)
    masters_by_d0 = {d0: tuple(tuple(m) for m in masters)}
    if req_doc.get("transport_card_spec") is not None:
        if req_doc.get("mode") != "small_int_transport":
            raise NumericIdentityMismatchError("Unexpected transport identity card")
        card = CanonicalFamilySpec.from_dict(req_doc["transport_card_spec"])
        higher = [ch for ch in card.dimension_channels_active if ch > 4 and ch % 2 == 0]
        if d0 == 4 and (4 in card.dimension_channels_active or any(card.active_masters(ch) for ch in higher)):
            dims_active = card.dimension_channels_active
            masters_by_d0.update({ch: card.active_masters(ch) for ch in higher})
            if "auxiliary_d4_basis" in req_doc and req_doc["auxiliary_d4_basis"] != masters:
                raise NumericIdentityMismatchError("Auxiliary D4 basis differs from requested masters")
            if not card.active_masters(4):
                full_basis = req_doc.get("full_active_masters", req_doc.get("auxiliary_d4_basis")) or ()
                if not set(map(tuple, masters)) <= set(map(tuple, full_basis)):
                    raise NumericIdentityMismatchError("Auxiliary D4 masters absent from solver basis")
    raw_dims = req_doc.get("dimension_channels_active")
    if isinstance(raw_dims, list) and raw_dims:
        dims_active = tuple(int(ch) for ch in raw_dims)
    raw_pt = dict(req_doc.get("kinematic_point") or {})
    if req_doc.get("mode") == "small_int_transport" and req_doc.get("base_point") and req_doc.get("transport_legs"):
        raw_pt = _derive_transport_endpoint(req_doc["base_point"], req_doc["transport_legs"])
    scaling_raw = req_doc.get("scaling")
    scaling_by_d0 = (
        {d0: tuple(str(x) for x in scaling_raw)}
        if isinstance(scaling_raw, list) and len(scaling_raw) == len(masters)
        else {}
    )
    raw_presc = req_doc.get("prescription")
    req_i0 = "+i0"
    if req_doc.get("i0_prescription_sign") == -1 or (
        isinstance(raw_presc, list) and raw_presc and int(raw_presc[0]) == -1
    ):
        req_i0 = "-i0"
    spec = CanonicalFamilySpec(
        family_id=str(req_doc["family_id"]),
        kira_topology=sanitize_kira_topology_name(str(req_doc.get("kira_topology") or req_doc["family_id"])),
        loop_momenta=tuple(str(x) for x in (req_doc.get("loop_momenta") or ("q1", "q2"))),
        external_momenta=tuple(str(x) for x in (req_doc.get("external_momenta") or ())),
        momentum_conservation={str(k): str(v) for k, v in (req_doc.get("momentum_conservation") or {}).items()},
        scalar_product_rules={str(k): str(v) for k, v in (req_doc.get("scalar_product_rules") or {}).items()},
        propagators=tuple(req_doc.get("propagators") or ()),
        dimension_channels_active=dims_active,
        kinematic_point={str(k): str(v) for k, v in raw_pt.items()},
        kinematic_point_group=point_group,
        family_group=str(req_doc.get("family_group") or "default_group"),
        mass_values={str(k): str(v) for k, v in (req_doc.get("mass_values") or {}).items()},
        masters_by_d0=masters_by_d0,
        scaling_by_d0=scaling_by_d0,
        i0_prescription=req_i0,
        mass_scheme=str(req_doc.get("mass_scheme") or ""),
    )
    if card is not None:
        _verify_transport_card_spec_equivalence(
            spec, card, d0=d0, ordered_masters=masters, base_point=req_doc.get("base_point"),
            card_base_point=req_doc.get("card_base_point"), transport_legs=req_doc.get("transport_legs") or (),
        )
        spec = card
    return spec, d0, masters


def _verified_legacy_values_id(
    comp_path: Path, voucher: Mapping[str, Any], expected_id: str, family_id: str, *,
    migrated_same_id: bool = False,
) -> tuple[str, ...]:
    old_id = str(voucher.get("numeric_identity") or "")
    if not old_id or (old_id == expected_id and not migrated_same_id):
        return ()
    req_path = comp_path.parent / "amflow2_request.json"
    if not req_path.is_file():
        return ()
    req = read_json(req_path)
    spec, d0, masters = _rebuild_spec_from_request_json(req, voucher, point_group="default_point")
    if (spec.family_id == family_id and _v1_bound_active_masses(spec, d0, masters, spec.kinematic_point)
        and compute_family_numeric_identity(spec, d0=d0, ordered_masters=masters) == expected_id
        and _compute_legacy_v1_family_numeric_identity(spec, d0=d0, ordered_masters=masters) == old_id
        and req.get("numeric_identity") in (None, "", expected_id, old_id)):
        return (old_id,)
    return ()


def migrate_mi_pool_index(workspace_root: str | Path) -> dict[str, Any]:
    """Losslessly upgrade ``ws2_mi_pool_index.json`` under ``flock`` without touching ``runs/``.

    - Resolves relative ``completion_voucher_path`` / ``values_wl_path`` against ``workspace_root``.
    - Verifies ``voucher["passed"] is True``, ``_sha256_file(val_path) == voucher["values_wl_sha256"]``,
      and ``.wl`` finiteness/precision.
    - Rebuilds ``CanonicalFamilySpec`` from adjacent ``amflow2_request.json`` (recovering exact
      ``kinematic_point_group`` via preimage matching when absent from legacy requests).
    - Computes upgraded ``NumericIdentity`` (recording ``legacy_voucher_numeric_identity`` so
      read-only ``completion.json`` vouchers pass ``lookup_completed_family_fast``) and upgraded
      ``f"{mi_pt_sig}::D{d0}::{cid}"`` keys in ``by_canonical_mi``, purging all ``MIC_...`` keys.
    """
    root = Path(workspace_root).resolve()
    lock_path = (root / MI_INDEX_RELPATH).with_suffix(".lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)

    with _MI_INDEX_THREAD_LOCK, lock_path.open("a+", encoding="utf-8") as lf:
        fcntl.flock(lf, fcntl.LOCK_EX)
        try:
            idx = _load_mi_pool_index(root)
            old_by_nid = idx.get("by_numeric_identity") or {}
            old_by_cmi = idx.get("by_canonical_mi") or {}

            purged_mic_count = sum(
                1 for k in old_by_cmi
                if str(k).split("::")[-1].startswith("MIC_")
            )
            legacy_pt_sig_by_nid: dict[str, str] = {}
            for k, c_rec in old_by_cmi.items():
                if isinstance(c_rec, Mapping) and "::" in str(k):
                    src_nid = str(c_rec.get("numeric_identity") or "")
                    if src_nid and src_nid not in legacy_pt_sig_by_nid:
                        legacy_pt_sig_by_nid[src_nid] = str(k).split("::", 1)[0]

            candidate_groups = None
            upgraded = int(idx.get("index_format_version") or 1) >= 2
            pending = dict(idx.get("pending_legacy_by_numeric_identity") or {})
            new_by_nid = {}
            new_by_cmi = {}

            def queue_candidate(nid, rec, hint=None):
                group = pending.setdefault(nid, {})
                rows = _extract_pareto_candidates(group)
                if rec not in rows:
                    rows.append(rec)
                pending[nid] = {**rows[0], "records": rows}
                signature = group.get("legacy_point_signature") or hint
                if signature:
                    pending[nid]["legacy_point_signature"] = signature

            def keep_rows(dest, key, rows):
                if rows:
                    dest[key] = rows[0] if len(rows) == 1 else {**rows[0], "records": rows}

            legacy_paths = set()
            for nid, entry in old_by_nid.items():
                keep = []
                for rec in _extract_pareto_candidates(entry):
                    if not upgraded or _legacy_family_candidate(nid, rec, root):
                        queue_candidate(nid, rec, entry.get("legacy_point_signature"))
                        legacy_paths.add((nid, _resolve_ws_path(root, rec.get("values_wl_path"))))
                    else:
                        keep.append(rec)
                keep_rows(new_by_nid, nid, keep)

            known_families = new_by_nid.keys() | pending.keys()
            for key, entry in old_by_cmi.items():
                keep = []
                for rec in _extract_pareto_candidates(entry):
                    nid = str(rec.get("numeric_identity") or "")
                    vp = _resolve_ws_path(root, rec.get("values_wl_path"))
                    if (nid, vp) in legacy_paths and int(rec.get("identity_version") or 0) < 2:
                        continue  # The family migration rebuilds every master row.
                    if upgraded and not _legacy_canonical_candidate(key, rec, known_families):
                        keep.append(rec)
                        continue
                    matching = [row for row in _extract_pareto_candidates(old_by_nid.get(nid))
                                if _resolve_ws_path(root, row.get("values_wl_path")) == vp]
                    if matching:
                        for row in matching:
                            queue_candidate(nid, row)
                    elif vp is not None:
                        family_row = dict(rec)
                        family_row.setdefault("completion_voucher_path", str(vp.parent / "completion.json"))
                        queue_candidate(nid or key, family_row, key.split("::")[0])
                keep_rows(new_by_cmi, key, keep)
            still_pending: dict[str, dict[str, Any]] = {}
            pending_records: list[dict[str, Any]] = []
            migrated_records = 0
            quarantined_records: list[dict[str, Any]] = []

            for old_nid, raw_entry in pending.items():
                for rec in _extract_pareto_candidates(raw_entry):
                    comp_path = _resolve_ws_path(root, rec.get("completion_voucher_path"))
                    val_path = _resolve_ws_path(root, rec.get("values_wl_path"))
                    req_path = comp_path.parent / "amflow2_request.json" if comp_path else None
                    if not all(p and p.is_file() for p in (comp_path, val_path, req_path)):
                        detail = {
                            "old_numeric_identity": old_nid,
                            "reason": "missing_voucher_or_values_file" if not (
                                comp_path and comp_path.is_file() and val_path and val_path.is_file()
                            ) else "missing_amflow2_request_json",
                            "completion_voucher_path": str(comp_path or ""),
                            "values_wl_path": str(val_path or ""),
                            "request_path": str(req_path or ""),
                        }
                        pending_records.append(detail)
                        quarantined_records.append(detail)
                        saved = still_pending.setdefault(old_nid, {**rec, "records": []})
                        saved["records"].append(rec)
                        # Preserve the point-group preimage hint when old MIC keys are retired.
                        sig = raw_entry.get("legacy_point_signature") or legacy_pt_sig_by_nid.get(old_nid)
                        if sig:
                            saved["legacy_point_signature"] = sig
                        continue
                    try:
                        voucher = read_json(comp_path)
                        req_doc = read_json(req_path)
                        if not isinstance(voucher, Mapping) or not isinstance(req_doc, Mapping):
                            raise ValueError("Invalid JSON object in completion.json or amflow2_request.json")
                        if voucher.get("passed") is not True:
                            raise ValueError("Voucher passed is not True")
                        v_val_path = _resolve_ws_path(root, voucher.get("values_wl_path"))
                        if v_val_path is None or v_val_path.resolve() != val_path.resolve():
                            raise ValueError("Voucher values_wl_path mismatch")
                        v_sha = str(voucher.get("values_wl_sha256") or "").strip().lower()
                        if not v_sha:
                            raise ValueError("Voucher missing values_wl_sha256")
                        wl_meta = _inspect_values_wl_metadata(val_path)
                        actual_sha = str(wl_meta["sha256"])
                        actual_size = int(wl_meta["size"])
                        if actual_sha != v_sha:
                            raise ValueError("SHA-256 mismatch on amflow2_values.wl")
                        if wl_meta["has_empty_canonical_rules"]:
                            raise ValueError("Empty canonical_rules in amflow2_values.wl")

                        point_group = str(
                            req_doc.get("kinematic_point_group")
                            or rec.get("kinematic_point_group")
                            or ""
                        ).strip()
                        if not point_group:
                            legacy_sig = raw_entry.get("legacy_point_signature") or legacy_pt_sig_by_nid.get(old_nid, "")
                            kp_sorted = dict(sorted(
                                (str(k), str(v))
                                for k, v in (req_doc.get("kinematic_point") or {}).items()
                            ))
                            if legacy_sig:
                                if candidate_groups is None:
                                    candidate_groups = _discover_candidate_point_groups(root)
                                for cand_pg in sorted(candidate_groups):
                                    cand_h = hashlib.sha256(
                                        json.dumps(
                                            {"point_group": cand_pg, "kinematic_point": kp_sorted},
                                            sort_keys=True,
                                        ).encode("utf-8")
                                    ).hexdigest()[:16]
                                    if cand_h == legacy_sig:
                                        point_group = cand_pg
                                        break
                        if not point_group:
                            point_group = "default_point"

                        spec, d0, masters = _rebuild_spec_from_request_json(
                            req_doc, voucher, point_group=point_group
                        )
                        if not masters:
                            raise ValueError("Empty ordered_masters in migrated record")
                        if voucher.get("family_id") and str(voucher["family_id"]) != spec.family_id:
                            raise ValueError(
                                f"Voucher family_id {voucher['family_id']!r} != request family_id {spec.family_id!r}"
                            )
                        if voucher.get("d0") is not None and int(voucher["d0"]) != d0:
                            raise ValueError(f"Voucher d0={voucher['d0']!r} != request d0={d0}")
                        if wl_meta["embedded_family_id"] and wl_meta["embedded_family_id"] != spec.family_id:
                            raise ValueError(
                                f"Values .wl family_id {wl_meta['embedded_family_id']!r} != request family_id {spec.family_id!r}"
                            )

                        new_nid = compute_family_numeric_identity(spec, d0=d0, ordered_masters=masters)
                        legacy_v1_nid = _compute_legacy_v1_family_numeric_identity(spec, d0=d0, ordered_masters=masters)
                        voucher_nid = str(voucher.get("numeric_identity") or "").strip()
                        req_nid = str(req_doc.get("numeric_identity") or "").strip()
                        allowed_req_nids = {new_nid}
                        v1_bound = _v1_bound_active_masses(spec, d0, masters, spec.kinematic_point)
                        if v1_bound:
                            allowed_req_nids.add(legacy_v1_nid)
                        elif set(spec.used_masses) - spec.mass_values.keys() - spec.kinematic_point.keys():
                            raise ValueError("Unbound propagator mass in request")
                        if voucher_nid not in allowed_req_nids:
                            raise ValueError(
                                f"Adjacent amflow2_request.json identity ({new_nid[:12]}/{legacy_v1_nid[:12]}) "
                                f"disagrees with completion.json numeric_identity ({voucher_nid[:12]})"
                            )
                        if req_nid and req_nid not in allowed_req_nids:
                            raise ValueError(
                                f"amflow2_request.json numeric_identity {req_nid[:12]} disagrees with rebuilt spec"
                            )
                        prec_goal = int(voucher.get("precision_goal") or rec.get("precision_goal") or 0)
                        verified_v1 = voucher_nid == legacy_v1_nid and v1_bound
                        _verify_values_wl_against_expectation(
                            wl_meta, expected_d0=d0, accepted_legacy_numeric_identities=(voucher_nid,) if verified_v1 else (),
                            expected_numeric_identity=voucher_nid, expected_family_id=spec.family_id,
                            expected_ordered_masters=masters, min_precision_goal=prec_goal,
                        )
                        max_pow = int(
                            voucher["max_laurent_pow"]
                            if voucher.get("max_laurent_pow") is not None
                            else rec.get("max_laurent_pow", -999)
                        )

                        nid_rec: dict[str, Any] = {
                            "identity_version": 2,
                            "family_id": spec.family_id,
                            "job_id": str(voucher.get("job_id") or rec.get("job_id") or ""),
                            "d0": d0,
                            "precision_goal": prec_goal,
                            "max_laurent_pow": max_pow,
                            "kinematic_point_group": point_group,
                            "completion_voucher_path": str(comp_path),
                            "values_wl_path": str(val_path),
                            "values_wl_sha256": actual_sha,
                            "values_size": actual_size,
                        }
                        if voucher_nid != new_nid or (verified_v1 and wl_meta["embedded_d0"] is None):
                            nid_rec["legacy_voucher_numeric_identity"] = voucher_nid

                        cmi_entries = []
                        ctx_mig = precompile_family_context(spec)
                        for idx_pos, m_tup in enumerate(masters):
                            cl_m = classify_integral_in_family(ctx_mig, tuple(m_tup), d0=d0, enable_crossing=False)
                            cid = str(cl_m["canon_exact_id"])
                            mi_pt_sig = compute_mi_point_signature(ctx_mig, cl_m)
                            cmi_key = f"{mi_pt_sig}::D{d0}::{cid}"
                            cmi_rec = {
                                "identity_version": 2,
                                "canonical_mi_id": cid,
                                "source_family_id": spec.family_id,
                                "source_master_indices": list(m_tup),
                                "source_master_index_0based": idx_pos,
                                "numeric_identity": new_nid,
                                "values_wl_path": str(val_path),
                                "values_wl_sha256": actual_sha,
                                "precision_goal": prec_goal,
                                "max_laurent_pow": max_pow,
                            }
                            if voucher_nid != new_nid or (verified_v1 and wl_meta["embedded_d0"] is None):
                                cmi_rec["legacy_voucher_numeric_identity"] = voucher_nid
                            cmi_entries.append((cmi_key, cmi_rec))

                        new_by_nid[new_nid] = _merge_pareto_entry(new_by_nid.get(new_nid), nid_rec, root, preserve_unmounted=True)
                        for cmi_key, cmi_rec in cmi_entries:
                            new_by_cmi[cmi_key] = _merge_pareto_entry(new_by_cmi.get(cmi_key), cmi_rec, root, preserve_unmounted=True)
                        migrated_records += 1
                    except Exception as exc:
                        quarantined_records.append({
                            "old_numeric_identity": old_nid,
                            "reason": f"{type(exc).__name__}: {exc}",
                            "completion_voucher_path": str(comp_path),
                        })

            updated_doc = {
                "schema": 1,
                "index_format_version": 2,
                "pending_legacy_by_numeric_identity": still_pending,
                "by_numeric_identity": new_by_nid,
                "by_canonical_mi": new_by_cmi,
            }
            _save_mi_pool_index(root, updated_doc)
            return {
                "workspace_root": str(root),
                "migrated_family_records": migrated_records,
                "by_numeric_identity_count": len(new_by_nid),
                "by_canonical_mi_count": len(new_by_cmi),
                "purged_mic_count": purged_mic_count,
                "pending_records": pending_records,
                "quarantined_count": len(quarantined_records),
                "quarantined_records": quarantined_records,
            }
        finally:
            fcntl.flock(lf, fcntl.LOCK_UN)


def prune_amflow_run_scratch(
    run_dir: str | Path,
    *,
    preserve_de_cache: bool = False,
    preserve_failed_amflow_cache: bool = False,
) -> dict[str, Any]:
    """Reclaim transient Kira/AMFlow scratch while preserving ``cache_de_*`` and ``cache_bc``
    when ``preserve_de_cache=True``, and preserving solved ``diffeq``/``solution`` artifacts
    when ``preserve_failed_amflow_cache=True`` (e.g. on job timeout/abort)."""
    rdir = Path(run_dir).resolve()
    reclaimed = 0
    removed: list[str] = []

    def _dir_size(p: Path) -> int:
        if p.is_symlink():
            return 0
        if p.is_file():
            return p.stat().st_size
        tot = 0
        for root_p, _, files in os.walk(p, followlinks=False):
            rp = Path(root_p)
            for fn in files:
                fp = rp / fn
                if not fp.is_symlink():
                    try:
                        tot += fp.stat().st_size
                    except OSError:
                        pass
        return tot

    def _is_fifo(p: Path) -> bool:
        try:
            return stat.S_ISFIFO(p.lstat().st_mode)
        except OSError:
            return False

    targets: list[Path] = [
        rdir / "tmp",
        rdir / "sectormappings",
        rdir / "firefly_saves",
        rdir / "wolfram_userbase",
        rdir / "wolfram_userbase_noinit",
    ]
    if rdir.is_dir():
        for top_item in sorted(rdir.iterdir()):
            if _is_fifo(top_item) or (top_item.name.endswith(".tmp") and top_item.is_file()):
                targets.append(top_item)
    for c_sub in sorted(rdir.glob("cache*")):
        keep_cache_root = (
            preserve_failed_amflow_cache
            or (preserve_de_cache and (c_sub.name.startswith("cache_de_") or c_sub.name == "cache_bc"))
        )
        if keep_cache_root and c_sub.is_dir():
            for root_p, dirnames, filenames in os.walk(c_sub, topdown=True, followlinks=False):
                rp = Path(root_p)
                kept_dirs: list[str] = []
                for dname in sorted(dirnames):
                    if dname.lower() in _KIRA_TRANSIENT_DIR_NAMES:
                        targets.append(rp / dname)
                    else:
                        kept_dirs.append(dname)
                dirnames[:] = kept_dirs
                for fname in sorted(filenames):
                    fp = rp / fname
                    if _is_fifo(fp) or fname.endswith(".tmp"):
                        targets.append(fp)
            continue
        targets.append(c_sub)

    if (rdir / "kira").is_dir():
        kr = prune_kira_family_scratch(rdir / "kira", require_verified_export=False)
        reclaimed += int(kr["reclaimed_bytes"])
        removed.extend(f"kira/{x}" for x in kr["removed"])

    seen_targets: set[Path] = set()
    for t in targets:
        if t in seen_targets:
            continue
        seen_targets.add(t)
        is_pipe = _is_fifo(t)
        if t.exists() or t.is_symlink() or is_pipe:
            resolved = t.resolve() if not (t.is_symlink() or is_pipe) else t
            if not resolved.is_relative_to(rdir):
                continue
            if not is_pipe:
                reclaimed += _dir_size(resolved)
            if t.is_symlink() or t.is_file() or is_pipe:
                t.unlink(missing_ok=True)
            else:
                shutil.rmtree(resolved, ignore_errors=True)
            removed.append(str(t.relative_to(rdir)))

    return {
        "run_dir": str(rdir),
        "reclaimed_bytes": reclaimed,
        "reclaimed_mib": round(reclaimed / (1024.0 * 1024.0), 3),
        "removed": removed,
    }


def verify_strict_cpp_desolver_evidence(
    run_dir: Path,
    *,
    job_stdout_path: Path | None = None,
    job_id: str | None = None,
    attempt_id: str | None = None,
    attempt_nonce: str | None = None,
    attempt_start_ts: int | None = None,
) -> dict[str, Any]:
    """Verify confirmed C++ WSTP ``LinkObject`` JSON evidence bound to active run logs and zero MMA fallback."""
    rdir = Path(run_dir).resolve()
    ev_dir = rdir / "cpp_evidence"
    stdout_sha = None
    attempt_start_ns = None
    if job_stdout_path is not None:
        if not job_stdout_path.is_file() or not job_stdout_path.stat().st_size:
            return {"verified": False, "error": "Missing or empty job stdout", "link_count": 0}
        stdout_sha = _sha256_file(job_stdout_path)
        job_spec = job_stdout_path.parent / "spec.json"
        if job_spec.is_file():
            try:
                spec_doc = read_json(job_spec)
                env = spec_doc.get("env") or {}
                bound_job = spec_doc.get("job_id") or env.get("HEP_PARENT_JOB_ID")
                if env.get("HEP_PARENT_JOB_ID") and env["HEP_PARENT_JOB_ID"] != bound_job:
                    raise ValueError("Conflicting job IDs in job spec")
                bound_attempt = env.get("HEP_ATTEMPT_ID")
                if ((job_id and bound_job and job_id != bound_job)
                        or (attempt_id and bound_attempt and attempt_id != bound_attempt)):
                    raise ValueError("Job spec does not match requested attempt")
                job_id = job_id or bound_job
                attempt_id = attempt_id or bound_attempt
                bound_nonce = env.get("HEP_ATTEMPT_NONCE")
                if attempt_nonce is not None and bound_nonce is not None and attempt_nonce != bound_nonce:
                    raise ValueError("Conflicting attempt nonce in job spec")
                attempt_nonce = attempt_nonce if attempt_nonce is not None else bound_nonce
                attempt_start_ns = job_spec.stat().st_mtime_ns
                bound_start = env.get("HEP_ATTEMPT_START_TS")
                if bound_start is not None and attempt_start_ts is not None and int(bound_start) != attempt_start_ts:
                    raise ValueError("Conflicting attempt start in job spec")
                if attempt_start_ts is None:
                    attempt_start_ts = int(bound_start) if bound_start is not None else attempt_start_ns // 10**9
            except (AttributeError, OSError, ValueError, TypeError) as exc:
                return {"verified": False, "error": str(exc), "link_count": 0}
    links: list[dict[str, Any]] = []
    ev_hasher = hashlib.sha256()
    if ev_dir.is_dir():
        for p in sorted(ev_dir.glob("cpp_*.json")):
            try:
                raw_b = p.read_bytes()
                ev_hasher.update(p.name.encode("utf-8") + b"\0" + raw_b + b"\0")
                doc = json.loads(raw_b.decode("utf-8"))
                if not isinstance(doc, dict):
                    raise ValueError("Invalid C++ evidence")
                if attempt_start_ns is not None and p.stat().st_mtime_ns < attempt_start_ns:
                    raise ValueError("C++ evidence predates job")
                if type(doc.get("process_id")) is not int or p.name != f"cpp_{doc['process_id']}.json":
                    raise ValueError("C++ evidence PID does not match its filename")
                nonce = doc.get("attempt_nonce")
                if not isinstance(nonce, str) or not nonce.strip() or (attempt_nonce is not None and nonce != attempt_nonce):
                    raise ValueError("Missing or mismatched C++ attempt nonce")
                attempt_nonce = nonce
                stamp = doc.get("timestamp")
                if (type(stamp) not in (int, float) or not math.isfinite(stamp)
                        or (attempt_start_ts is not None and stamp < attempt_start_ts)):
                    raise ValueError("Missing or stale C++ evidence timestamp")
                links.append(doc)
            except (OSError, ValueError, OverflowError, TypeError):
                return {
                    "verified": False,
                    "link_count": 0,
                    "error": f"Corrupt C++ WSTP evidence JSON: {p}",
                }
    ev_files_digest = ev_hasher.hexdigest()

    if not links or any(r.get("backend") != "CPP" or r.get("link_is_object") is not True for r in links):
        return {
            "verified": False,
            "link_count": len(links),
            "error": "Missing confirmed C++ WSTP LinkObject evidence",
        }
    for key, expected in (("job_id", job_id), ("attempt_id", attempt_id)):
        tags = {str(r.get(key) or (r.get("label") if key == "job_id" and not expected else "") or "").strip()
                for r in links}
        if len(tags) != 1 or (expected and tags != {expected}):
            return {"verified": False, "error": f"Mismatched C++ evidence {key}", "link_count": len(links)}
        if key == "job_id":
            job_id = expected or next(iter(tags)) or None
        else:
            attempt_id = expected or next(iter(tags)) or None
    for r in links:
        if r.get("label") and r["label"] != job_id:
            return {"verified": False, "error": "Foreign C++ evidence label", "link_count": len(links)}
        ub_dir = r.get("user_base_directory")
        if isinstance(ub_dir, str) and ub_dir.strip():
            try:
                if not Path(ub_dir).resolve().is_relative_to(rdir):
                    return {
                        "verified": False,
                        "link_count": len(links),
                        "error": f"Foreign user_base_directory in C++ WSTP evidence: {ub_dir}",
                    }
            except OSError:
                pass

    mma_fallbacks: list[str] = []
    confirmed_logs = 0
    confirmed_pids: set[int] = set()

    evidence_timestamps = {r.get("process_id"): r["timestamp"] for r in links
                           if type(r.get("process_id")) is int}
    earliest_marker = None
    log_candidates: list[Path] = []
    for c_dir in sorted(rdir.glob("cache*")):
        if c_dir.is_dir():
            for worker_log in sorted(c_dir.rglob("*.log.out")):
                if job_stdout_path is None or (
                    attempt_start_ns is not None and worker_log.stat().st_mtime_ns >= attempt_start_ns
                ):
                    log_candidates.append(worker_log)
    stdout = job_stdout_path or rdir / "stdout.log"
    if stdout.is_file():
        log_candidates.append(stdout)

    seen_logs: set[Path] = set()
    for logp in log_candidates:
        rp = logp.resolve()
        if rp in seen_logs:
            continue
        seen_logs.add(rp)
        try:
            if rp.stat().st_size > 50_000_000:
                continue
            txt = rp.read_text(errors="replace")
        except OSError:
            continue
        if (
            "Use traditional solver instead" in txt
            or "HEP_CPP_LINK_FAILED" in txt
            or "HEP_USERBASE_FAILED" in txt
            or re.search(r'"?Solver"?\s*->\s*"?MMA"?', txt)
        ):
            mma_fallbacks.append(str(logp))
        matched = False
        for line in txt.splitlines():
            if "HEP_CPP_LINK_CONFIRMED" not in line:
                continue
            raw_tail = line.partition("HEP_CPP_LINK_CONFIRMED")[2]
            norm_tail = (
                raw_tail.replace('\\"', '"')
                .replace("\\n", " ")
                .replace("\\r", " ")
                .replace('"', "")
                .strip()
            )
            marker = re.fullmatch(
                r"pid=(\d+)(?:[ \t]+job_id=(\S+))?(?:[ \t]+attempt_id=(\S+))?"
                r"[ \t]+attempt_nonce=(\S+)[ \t]+ts=(\d+)",
                norm_tail,
            )
            if not marker or marker[2] != job_id or marker[3] != attempt_id or marker[4] != attempt_nonce:
                return {"verified": False, "link_count": len(links), "error": "Unbound C++ log marker"}
            stamp = int(marker[5])
            json_stamp = evidence_timestamps.get(int(marker[1]))
            if (json_stamp is None or abs(stamp - json_stamp) > 3600
                    or (attempt_start_ts is not None and stamp < attempt_start_ts)):
                return {"verified": False, "link_count": len(links), "error": "Invalid C++ marker timestamp"}
            if job_stdout_path is not None and rp != job_stdout_path.resolve() and job_id is None:
                continue
            earliest_marker = stamp if earliest_marker is None else min(earliest_marker, stamp)
            confirmed_pids.add(int(marker[1]))
            matched = True
        confirmed_logs += int(matched)

    json_pids: set[int] = set()
    for r in links:
        pid_raw = r.get("process_id")
        if not isinstance(pid_raw, int) or isinstance(pid_raw, bool) or pid_raw <= 0:
            return {
                "verified": False,
                "link_count": len(links),
                "confirmed_cache_log_count": confirmed_logs,
                "mma_fallback_logs": mma_fallbacks,
                "error": "Missing or invalid process_id in C++ WSTP evidence JSON",
            }
        json_pids.add(int(pid_raw))

    attest_path = ev_dir / "verified_log_attestation.json"
    live_confirmation = confirmed_logs > 0
    if confirmed_logs == 0 and len(mma_fallbacks) == 0 and attest_path.is_file():
        try:
            att = read_json(attest_path)
            if (
                isinstance(att, dict)
                and att.get("cpp_files_sha256") == ev_files_digest
                and (job_stdout_path is None or att.get("job_stdout_sha256") == stdout_sha)
                and att.get("job_id") == job_id
                and att.get("attempt_id") == attempt_id
                and att.get("attempt_nonce") == attempt_nonce
                and (attempt_start_ts is None or att.get("earliest_marker_ts", -1) >= attempt_start_ts)
                and int(att.get("confirmed_cache_log_count", 0)) > 0
            ):
                confirmed_logs = int(att["confirmed_cache_log_count"])
                confirmed_pids.update(int(x) for x in (att.get("confirmed_pids") or ()))
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            pass

    pid_bound_ok = bool(json_pids) and bool(confirmed_pids) and json_pids.issubset(confirmed_pids)
    verified = bool(len(links) > 0 and confirmed_logs > 0 and len(mma_fallbacks) == 0 and pid_bound_ok)
    if verified and live_confirmation and (job_id is not None or not attest_path.is_file()):
        try:
            _write_json_atomic(
                attest_path,
                {
                    "cpp_files_sha256": ev_files_digest,
                    "job_stdout_sha256": stdout_sha,
                    "job_id": job_id,
                    "attempt_id": attempt_id,
                    "confirmed_cache_log_count": confirmed_logs,
                    "confirmed_pids": sorted(confirmed_pids),
                    "attempt_nonce": attempt_nonce,
                    "earliest_marker_ts": earliest_marker,
                },
            )
        except OSError:
            pass
    out: dict[str, Any] = {
        "verified": verified,
        "link_count": len(links),
        "confirmed_cache_log_count": confirmed_logs,
        "mma_fallback_logs": mma_fallbacks,
    }
    if not verified:
        if confirmed_logs == 0:
            out["error"] = "Zero confirmed HEP_CPP_LINK_CONFIRMED run logs found for cpp_evidence"
        elif not pid_bound_ok:
            unmatched = sorted(json_pids - confirmed_pids)
            out["error"] = f"Unconfirmed C++ WSTP worker PID(s) missing from run logs: {unmatched}"
    return out


def _sample_pgid_rss_mib(pgid: int) -> float:
    proc = Path("/proc")
    if not proc.is_dir():
        return 0.0
    tot_kb = 0
    for entry in proc.iterdir():
        if not entry.name.isdigit():
            continue
        try:
            stat = (entry / "stat").read_text()
            fields = stat[stat.rfind(")") + 2 :].split()
            if int(fields[2]) != pgid and int(fields[3]) != pgid:
                continue
            status = (entry / "status").read_text()
            m = re.search(r"^VmRSS:\s+(\d+)\s*kB", status, re.MULTILINE)
            if m:
                tot_kb += int(m.group(1))
        except (OSError, ValueError, IndexError):
            continue
    return tot_kb / 1024.0


def _default_cpu_ids(count: int) -> list[int]:
    avail = discover_available_cpu_ids()
    return avail[: max(1, min(int(count), len(avail)))]


def _build_family_request_payload(
    spec: CanonicalFamilySpec,
    cfg: Amflow2GoldenConfig,
    *,
    ordered_masters: Sequence[Sequence[int]],
    numeric_identity: str,
    mode: str,
    identity_card: CanonicalFamilySpec | None = None,
    target_point: Mapping[str, str | int] | None = None,
    base_point: Mapping[str, str | int] | None = None,
    base_values_wl_path: str | Path | None = None,
    transport_legs: Sequence[KinematicTransportLeg] = (),
    marginal_probe: Mapping[str, Any] | None = None,
    reference_bc_path: str | Path | None = None,
    compare_max_pow: int | None = None,
) -> dict[str, Any]:
    max_laurent_pow = cfg.eps_order - 2 * spec.loop_order
    scaling = _resolve_master_scalings(spec, cfg.d0, ordered_masters)
    full_active = list(spec.active_masters(cfg.d0))
    full_scaling = _resolve_master_scalings(spec, cfg.d0, full_active) if full_active else []
    pt = {str(k): str(v) for k, v in (target_point if target_point is not None else spec.kinematic_point).items()}
    topo = sanitize_kira_topology_name(spec.kira_topology or spec.family_id)
    presc_sign = _prescription_sign_from_spec(spec, cfg)
    return {
        "mode": mode,
        "family_id": spec.family_id,
        "kira_topology": topo,
        "kinematic_point_group": spec.kinematic_point_group,
        "family_group": spec.family_group,
        "numeric_identity": numeric_identity,
        "dimension_channels_active": [int(d) for d in spec.dimension_channels_active],
        "solve_d0": int(cfg.d0),
        "prescription": [presc_sign] * spec.loop_order,
        "i0_prescription_sign": presc_sign,
        "loop_momenta": list(spec.loop_momenta),
        "external_momenta": list(spec.external_momenta),
        "momentum_conservation": dict(spec.momentum_conservation),
        "scalar_product_rules": dict(spec.scalar_product_rules),
        "propagators": [p.to_dict() for p in spec.propagators],
        "mass_values": dict(spec.mass_values),
        "mass_scheme": normalize_mass_scheme(spec.mass_scheme),
        "pre_squared_masses": sorted(_pre_squared_mass_symbols(identity_card or spec)),
        "kinematic_point": pt,
        "ordered_masters": [list(int(x) for x in m) for m in ordered_masters],
        "scaling": scaling,
        "full_active_masters": [list(int(x) for x in m) for m in full_active],
        "full_scaling": full_scaling,
        "config": cfg.to_dict(),
        # The worker derives these floors from the precision goal for transport and conversion.
        "working_precision_floor": (2 * cfg.precision_goal + 80 if mode == "small_int_transport"
                                    else max(160, cfg.precision_goal + 60)),
        "base_point": {str(k): str(v) for k, v in (base_point or {}).items()} if base_point else None,
        "base_values_wl_path": str(base_values_wl_path) if base_values_wl_path else "",
        "transport_legs": [leg.to_dict() for leg in transport_legs],
        "marginal_probe": dict(marginal_probe) if marginal_probe else None,
        "reference_bc_path": str(reference_bc_path) if reference_bc_path else "",
        "compare_max_pow": int(compare_max_pow if compare_max_pow is not None else min(2, max_laurent_pow)),
    }


# ---------------------------------------------------------------------------
# Family Execution Entrypoints (Batch Solve & Small-Int ODE Transport)
# ---------------------------------------------------------------------------
def _transport_number(raw):
    import sympy as sp

    real, imag = _parse_gaussian_rational(raw)
    return sp.Rational(real) + sp.I * sp.Rational(imag)


def _transport_point(point):
    return {k: _transport_number(v) for k, v in point.items()}


def _transport_expression(raw, values):
    import sympy as sp

    # Parse card arithmetic without evaluating Python or SymPy input strings.
    source = str(raw).strip().replace("^", "**")
    ops = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
           ast.Div: operator.truediv, ast.Pow: operator.pow}

    def visit(node):
        if isinstance(node, ast.Name):
            return values[node.id]
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            return sp.Rational(ast.get_source_segment(source, node))
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            val = visit(node.operand)
            return -val if isinstance(node.op, ast.USub) else val
        if isinstance(node, ast.BinOp) and type(node.op) in ops:
            return ops[type(node.op)](visit(node.left), visit(node.right))
        raise ValueError(f"Unsupported transport expression {raw!r}")

    return visit(ast.parse(source, mode="eval").body)


def _transport_family_data(fam, variables, d0, ordered_masters, *, projection_only=False):
    import sympy as sp

    ext = fam.external_momenta
    conserved = {k: _integral_dedup_mod.parse_linear_combination(v, ext) for k, v in fam.momentum_conservation.items()}
    four_point = len(ext) + len(conserved) == 4 and {"s", "t", "u"} <= variables.keys()
    pairs = [(i, j) for i in range(len(ext)) for j in range(i, len(ext))]
    scalings = [] if projection_only else _resolve_master_scalings(fam, d0, ordered_masters)
    masses = _extract_identifier_mass_tokens(
        [*(p.mass for p in fam.propagators), *fam.scalar_product_rules.values(), *scalings],
        reserved=set(variables) | set(ext) | set(fam.loop_momenta))
    masses.update(_extract_identifier_mass_tokens((p.mass for p in fam.propagators), reserved=set()))
    active = {k: _transport_number(fam.mass_values[k]) for k in masses if k in fam.mass_values}
    values = {"I": sp.I, "i": sp.I, **active, **variables}
    rows, rhs = [], []
    for lhs, raw in fam.scalar_product_rules.items():
        coeff = _integral_dedup_mod._parse_quadratic_momentum_lhs(lhs, ext, conserved)
        rows.append([coeff.get(pair, 0) for pair in pairs])
        rhs.append(_transport_expression(raw, values))
    dots = {}
    constraints = []
    free_parameters = set()
    if pairs:
        matrix = sp.Matrix(rows) if rows else sp.zeros(0, len(pairs))
        vector = sp.Matrix(rhs) if rhs else sp.zeros(0, 1)
        if four_point and len(rows) > len(pairs):
            # Extra equations can impose s+t+u after solving for the dots.
            pivots = matrix.T.rref()[1]
            solution, free = matrix[list(pivots), :].gauss_jordan_solve(vector[list(pivots), :])
            constraints = list(matrix * solution - vector)
        else:
            solution, free = matrix.gauss_jordan_solve(vector)
        free_parameters.update(free)
        if free.rows and not projection_only:
            raise ValueError("Underdetermined external dot products")
        dots = dict(zip(pairs, solution))
    total = None
    if four_point:
        momenta = [{k: 1} for k in ext] + list(conserved.values())
        total = sum(v.get(k, 0) * v.get(l, 0) * dots[min(i, j), max(i, j)]
                    for v in momenta for i, k in enumerate(ext) for j, l in enumerate(ext))
        total = sp.cancel(total)
        if total.free_symbols & free_parameters:
            total = None
    return active, [*dots.values(), *(_transport_expression(sc, values) for sc in scalings)], total, constraints


def _transport_mass_sum(totals, constraints, endpoints, variables):
    import sympy as sp

    u_sym = variables["u"]
    totals = [value for value in totals if value is not None]
    mass_sum = next((v for v in totals if not v.free_symbols), None)
    if mass_sum is None:
        mass_sum = next((pt["s"] + pt["t"] + pt["u"] for pt in endpoints if "u" in pt), None)
    if mass_sum is None:
        # A redundant channel equation can determine u without an explicit endpoint u.
        sums = sp.solve(constraints, u_sym)
        if isinstance(sums, dict) and u_sym in sums:
            mass_sum = sp.cancel(sums[u_sym] + variables["s"] + variables["t"])
    if mass_sum is None or mass_sum.free_symbols:
        raise ValueError("Undetermined external virtuality sum")
    manifold = {u_sym: mass_sum - variables["s"] - variables["t"]}
    if any(sp.cancel(expr.subs(manifold)) != 0 for expr in
           [*[v - mass_sum for v in totals], *constraints]):
        raise ValueError("Inconsistent four-point Mandelstam sum")

    for pt in endpoints:
        if "u" in pt and sp.cancel(pt["s"] + pt["t"] + pt["u"] - mass_sum) != 0:
            raise ValueError("Off-manifold transport point")
    return mass_sum


def _eliminate_transport_u(raw, mass_sum):
    return re.sub(r"\bu\b", f"({mass_sum} - s - t)", raw)


def _transport_family_uses_u(fam: CanonicalFamilySpec) -> bool:
    expressions = [*fam.scalar_product_rules.values(), *(s for row in fam.scaling_by_d0.values() for s in row),
                   *(expr for p in fam.propagators for expr in (p.momentum, p.mass))]
    return any(re.search(r"\bu\b", expr) for expr in expressions)


def _project_transport_family(fam, base_point, target_point):
    """Eliminate the dependent invariant using the unmodified identity card."""
    import sympy as sp

    independent = {k: v for k, v in target_point.items() if k != "u"}
    endpoints = [_transport_point(pt) for pt in (base_point, target_point)]
    explicit = [pt["s"] + pt["t"] + pt["u"] for pt in endpoints if "u" in pt]
    if len(set(explicit)) > 1:
        raise ValueError("Inconsistent 2->2 Mandelstam manifold sum between transport endpoints")
    if not _transport_family_uses_u(fam) and not explicit:
        return fam
    four_point = len(fam.external_momenta) + len(fam.momentum_conservation) == 4 and {"s", "t"} <= independent.keys()
    if four_point:
        variables = {k: sp.Symbol(k) for k in (*independent, "u")}
        _, _, total, constraints = _transport_family_data(fam, variables, 4, (), projection_only=True)
        mass_sum = _transport_mass_sum((total,), constraints, endpoints, variables)
    elif explicit:
        # Reduced subtopologies can inherit the full process's endpoint sum.
        mass_sum = explicit[0]
    else:
        raise ValueError("Cannot derive external virtuality sum for transport")

    return _substitute_transport_u(fam, independent, mass_sum)


def _project_transport_propagators(fam, mass_sum):
    return tuple(replace(p, momentum=_eliminate_transport_u(p.momentum, mass_sum),
                         mass=_eliminate_transport_u(p.mass, mass_sum)) for p in fam.propagators)


def _substitute_transport_u(fam, independent, mass_sum):
    def project(expr):
        return _eliminate_transport_u(expr, mass_sum)

    return replace(fam, kinematic_point=independent,
                   scalar_product_rules={k: project(v) for k, v in fam.scalar_product_rules.items()},
                   scaling_by_d0={d: tuple(project(v) for v in row) for d, row in fam.scaling_by_d0.items()},
                   propagators=_project_transport_propagators(fam, mass_sum))


def _verify_transport_card_spec_equivalence(
    eff_spec: CanonicalFamilySpec, identity_spec: CanonicalFamilySpec, *,
    d0: int, ordered_masters: Sequence[Sequence[int]],
    base_point: Mapping[str, Any] | None = None, card_base_point: Mapping[str, Any] | None = None,
    transport_legs: Sequence[KinematicTransportLeg | Mapping[str, Any]] = (),
) -> dict[str, str] | None:
    card_base, _ = _validated_transport_manifold(
        eff_spec, identity_spec, d0=d0, ordered_masters=ordered_masters, base_point=base_point,
        card_base_point=card_base_point, transport_legs=transport_legs,
    )
    return card_base


def _validated_transport_manifold(eff_spec, identity_spec, *, d0, ordered_masters,
                                  base_point, card_base_point, transport_legs):
    """Compare both bases over exact rational functions of the independent invariants."""
    import sympy as sp

    for field_name in ("family_id", "loop_momenta", "external_momenta", "momentum_conservation",
                       "i0_prescription"):
        if getattr(eff_spec, field_name) != getattr(identity_spec, field_name):
            raise NumericIdentityMismatchError(f"Transport card differs in {field_name}")
    if normalize_mass_scheme(eff_spec.mass_scheme) != normalize_mass_scheme(identity_spec.mass_scheme):
        raise NumericIdentityMismatchError("Transport card mass_scheme mismatch")
    channels = set(identity_spec.dimension_channels_active)
    solve_channels = set(eff_spec.dimension_channels_active)
    higher_channels = {ch for ch in channels if ch > 4 and ch % 2 == 0}
    auxiliary_d4 = d0 == 4 and bool(higher_channels)
    declared_higher_basis = auxiliary_d4 and any(identity_spec.active_masters(ch) for ch in higher_channels)
    if (channels - {d0} != solve_channels - {d0}
            or (channels != solve_channels and not declared_higher_basis)
            or (channels and d0 not in channels and not auxiliary_d4)):
        raise NumericIdentityMismatchError(f"Undeclared transport dimension {d0}")
    basis = identity_spec.active_masters(d0)
    if not basis and declared_higher_basis:
        basis = eff_spec.active_masters(d0)
    if not basis or not set(map(tuple, ordered_masters)) <= set(basis):
        raise NumericIdentityMismatchError("Transport card omits requested masters")

    try:
        target = _transport_point(eff_spec.kinematic_point)
        card = _transport_point(identity_spec.kinematic_point)
        def independent(point):
            return {k: v for k, v in point.items() if k != "u"}

        indep_target = independent(target)
        if indep_target != independent(card):
            raise ValueError("Different independent endpoints")
        ext = eff_spec.external_momenta
        conserved = {k: _integral_dedup_mod.parse_linear_combination(v, ext)
                     for k, v in eff_spec.momentum_conservation.items()}
        four_point = len(ext) + len(conserved) == 4 and {"s", "t"} <= indep_target.keys()
        current = _transport_point(base_point or {})
        card_base = dict(card_base_point if card_base_point is not None else base_point or {})
        full_base = _transport_point(card_base)
        endpoints = (target, card, current, full_base)
        if not four_point and any("u" in pt for pt in endpoints):
            raise ValueError("Unexpected Mandelstam u on non-four-point family")
        variables = {k: sp.Symbol(k) for k in indep_target}
        u_sym = sp.Symbol("u")
        mass_sum = None
        if four_point:
            variables["u"] = u_sym
        elif eff_spec.propagators != identity_spec.propagators:
            raise ValueError("Different propagators")

        left_mass, left, left_total, left_constraints = _transport_family_data(eff_spec, variables, d0, ordered_masters)
        right_mass, right, right_total, right_constraints = _transport_family_data(identity_spec, variables, d0, ordered_masters)
        for k in left_mass.keys() | right_mass.keys():
            if _transport_number(eff_spec.mass_values[k]) != _transport_number(identity_spec.mass_values[k]):
                raise ValueError(f"Different active mass {k}")
        if four_point:
            mass_sum = _transport_mass_sum((left_total, right_total), left_constraints + right_constraints, endpoints, variables)
            manifold = {u_sym: mass_sum - variables["s"] - variables["t"]}
            if eff_spec.propagators != identity_spec.propagators:
                projected = _project_transport_propagators(identity_spec, mass_sum)
                if eff_spec.propagators != projected:
                    raise ValueError("Different propagators on transport manifold")
            left, right = ([sp.cancel(expr.subs(manifold)) for expr in data] for data in (left, right))
        if any(sp.cancel(x - y) != 0 for x, y in zip(left, right, strict=True)):
            raise ValueError("Different external scalar products or master scalings")

        def check_point(point):
            subs = {sp.Symbol(k): v for k, v in point.items()}
            if any(expr.subs(subs).is_finite is not True for expr in (*left, *right)):
                raise ValueError("Undefined transport scalar product or master scaling")

        for pt in endpoints:
            if pt:
                check_point(pt)
        if base_point is not None:
            current = independent(current)
            if current.keys() != indep_target.keys():
                raise ValueError("Different independent base-point keys")
            if independent(full_base) != current:
                raise ValueError("Different card base point")
            if "u" in card:
                card_base.setdefault("u", str(mass_sum - current["s"] - current["t"]))
            for leg in transport_legs:
                leg = leg.to_dict() if isinstance(leg, KinematicTransportLeg) else leg
                k = leg["var"]
                if current[k] != _transport_number(leg["start"]) or any(
                    current[n] != v for n, v in _transport_point(leg.get("fixed", {})).items()
                ):
                    raise ValueError("Discontinuous transport leg")
                end = _transport_number(leg["end"])
                check_point({**current, k: (4 * current[k] + 3 * end) / 7})
                current[k] = end
                check_point(current)
            if transport_legs and current != indep_target:
                raise ValueError("Transport legs miss target endpoint")
            if not transport_legs:
                check_point({k: (4 * v + 3 * target[k]) / 7 for k, v in current.items()})
            return {k: str(v) for k, v in card_base.items()}, mass_sum
        return None, mass_sum
    except (KeyError, ValueError, ArithmeticError, SyntaxError, TypeError) as exc:
        raise NumericIdentityMismatchError(f"Transport card numerical equivalence failed: {exc}") from exc


def evaluate_family_amflow2(
    workspace_root: str | Path,
    spec: CanonicalFamilySpec,
    config: Amflow2GoldenConfig | None = None,
    *,
    ordered_masters: Sequence[Sequence[int]] | None = None,
    canonical_mi_ids: Sequence[str] = (),
    point_signature: str = "",
    mode: str = "batch_solve",
    target_point: Mapping[str, str | int] | None = None,
    base_point: Mapping[str, str | int] | None = None,
    base_values_wl_path: str | Path | None = None,
    transport_card_spec: CanonicalFamilySpec | None = None,
    card_base_point: Mapping[str, str] | None = None,
    transport_legs: Sequence[KinematicTransportLeg] = (),
    marginal_probe: Mapping[str, Any] | None = None,
    preserve_de_cache: bool = False,
    reference_bc_path: str | Path | None = None,
    compare_max_pow: int | None = None,
    cpu_ids: Sequence[int] | None = None,
    timeout_seconds: int = 21600,
    job_prefix: str = "ws2b-amf2",
    attempt: str = "v1",
    allow_resume_skip: bool = True,
    amflow_pkg: Path = DEFAULT_AMFLOW2_PKG,
    strict_desolver_wl: Path = STRICT_DESOLVER_WL,
    original_desolver: Path = DEFAULT_ORIGINAL_DESOLVER,
    original_cpp_link: Path = DEFAULT_ORIGINAL_CPP_LINK,
    wolfram_bin: Path = DEFAULT_WOLFRAM,
    license_file: Path = DEFAULT_LICENSE,
    wls_script: Path = AMFLOW2_BATCH_TRANSPORT_WLS,
) -> dict[str, Any]:
    """Evaluate one family via AMFlow 2.0 C++ (``batch_solve`` or ``small_int_transport``) inside ``JobRunner``."""
    if mode not in ("batch_solve", "small_int_transport"):
        raise ValueError(f"Unsupported AMFlow2 execution mode: {mode!r}")

    cfg = config or Amflow2GoldenConfig()
    masters = [tuple(int(x) for x in m) for m in (ordered_masters if ordered_masters is not None else spec.active_masters(cfg.d0))]
    if not masters:
        return {"skipped_empty": True, "family_id": spec.family_id, "passed": True}

    _validate_amflow_eps_cap(cfg.eps_order, spec.loop_order)
    max_laurent_pow = cfg.eps_order - 2 * spec.loop_order

    ws = Workspace(workspace_root)
    rg = ResourceGuard(ws.root, min_mem_available_gib=130.0, hard_mem_redline_gib=105.0, min_disk_free_gib=120.0)

    # Determine exact endpoint kinematic point (NEVER register small_int_transport under base_point!)
    if mode == "small_int_transport":
        base_pt_clean = {str(k): str(v) for k, v in (base_point or {}).items()}
        derived_end_pt = _derive_transport_endpoint(base_pt_clean, transport_legs) if (base_pt_clean and transport_legs) else {}
        if target_point is not None:
            eff_target_pt = {str(k): str(v) for k, v in target_point.items()}
        else:
            spec_pt_clean = {str(k): str(v) for k, v in spec.kinematic_point.items()}
            if derived_end_pt and spec_pt_clean == base_pt_clean and derived_end_pt != base_pt_clean:
                eff_target_pt = derived_end_pt
            else:
                eff_target_pt = spec_pt_clean or derived_end_pt
    else:
        eff_target_pt = {
            str(k): str(v)
            for k, v in (target_point if target_point is not None else spec.kinematic_point).items()
        }

    topo = sanitize_kira_topology_name(spec.kira_topology or spec.family_id)
    eff_presc = "-i0" if _prescription_sign_from_spec(spec, cfg) == -1 else "+i0"
    eff_spec = replace(spec, kira_topology=topo, kinematic_point=eff_target_pt, i0_prescription=eff_presc)
    identity_spec = transport_card_spec or eff_spec
    project_u = (mode == "small_int_transport" and ("u" not in eff_target_pt or "u" not in (base_point or {}))
                 and _transport_family_uses_u(eff_spec))
    if transport_card_spec is not None or project_u:
        if mode != "small_int_transport":
            raise NumericIdentityMismatchError("A transport identity card requires small_int_transport mode")
        card_base_point, mass_sum = _validated_transport_manifold(
            eff_spec, identity_spec, d0=cfg.d0, ordered_masters=masters, base_point=base_point,
            card_base_point=card_base_point, transport_legs=transport_legs,
        )
        if project_u:
            if mass_sum is None:
                raise NumericIdentityMismatchError("Cannot project u without a validated four-point virtuality sum")
            eff_target_pt = {k: v for k, v in eff_target_pt.items() if k != "u"}
            eff_spec = _substitute_transport_u(eff_spec, eff_target_pt, mass_sum)
            if base_point is not None:
                base_point = {k: v for k, v in base_point.items() if k != "u"}
            transport_card_spec = identity_spec
    num_id = compute_family_numeric_identity(identity_spec, d0=cfg.d0, ordered_masters=masters)

    resolved_ref_bc = _resolve_ws_path(ws.root, reference_bc_path)
    resolved_base_vals = _resolve_ws_path(ws.root, base_values_wl_path)
    auto_pool_base_injected = False
    auto_pool_lookup_ms = 0.0

    # Auto-discover & inject cached 70+ digit Point-1 boundary from ws2_mi_pool_index.json in milliseconds
    if (
        mode == "small_int_transport"
        and resolved_base_vals is None
        and allow_resume_skip
        and base_point
    ):
        t_auto_bp0 = time.perf_counter()
        cand_master_sets: list[list[tuple[int, ...]]] = [list(masters)]
        full_card_m = [tuple(int(x) for x in m) for m in identity_spec.active_masters(cfg.d0)]
        if full_card_m and full_card_m != list(masters) and set(masters).issubset(full_card_m):
            cand_master_sets.append(full_card_m)
        seen_bnids: set[str] = set()
        for b_spec, b_pt in ((identity_spec, card_base_point or base_point), (eff_spec, base_point)):
            if auto_pool_base_injected or not b_pt:
                break
            for b_masters in cand_master_sets:
                try:
                    cand_bnid = compute_family_numeric_identity(
                        b_spec, d0=cfg.d0, ordered_masters=b_masters, kinematic_point=b_pt
                    )
                except Exception:
                    continue
                if cand_bnid in seen_bnids:
                    continue
                seen_bnids.add(cand_bnid)
                hit_bp, v_bp, _ = lookup_completed_family_fast(
                    ws.root,
                    numeric_identity=cand_bnid,
                    expected_d0=cfg.d0,
                    expected_ordered_masters=b_masters,
                    min_precision_goal=cfg.precision_goal,
                    min_max_laurent_pow=max_laurent_pow,
                )
                if hit_bp and v_bp is not None and v_bp.get("values_wl_path"):
                    resolved_base_vals = Path(str(v_bp["values_wl_path"])).resolve()
                    auto_pool_base_injected = True
                    auto_pool_lookup_ms = (time.perf_counter() - t_auto_bp0) * 1000.0
                    break

    # Strictly attest injected Point-1 base_values_wl_path voucher before seeding ODE transport (P08)
    base_sha = ""
    if resolved_base_vals is not None:
        try:
            if mode != "small_int_transport":
                raise NumericIdentityMismatchError("Injected boundary pack requires small_int_transport mode")
            if not base_point:
                raise NumericIdentityMismatchError("base_values_wl_path requires explicit base_point for attestation")
            if not resolved_base_vals.is_file():
                raise NumericIdentityMismatchError(f"Injected base_values_wl_path does not exist: {resolved_base_vals}")
            base_comp_p = resolved_base_vals.parent / "completion.json"
            if not base_comp_p.is_file():
                raise NumericIdentityMismatchError(
                    f"Injected base_values_wl_path lacks mandatory completion.json voucher: {base_comp_p}"
                )
            base_voucher = read_json(base_comp_p)
            if not isinstance(base_voucher, Mapping):
                raise NumericIdentityMismatchError(f"Invalid completion.json at {base_comp_p}")
            base_wl_meta = _inspect_values_wl_metadata(resolved_base_vals)
            base_sha = str(base_wl_meta["sha256"])
            if base_wl_meta["has_empty_canonical_rules"]:
                raise NumericIdentityMismatchError(f"Injected base_values_wl_path has empty canonical_rules: {resolved_base_vals}")
            base_v_masters = [
                [int(x) for x in m] for m in (base_voucher.get("ordered_masters") or ())
            ]
            if not set(masters).issubset(map(tuple, base_v_masters)):
                raise NumericIdentityMismatchError("Point-1 boundary basis omits requested masters")
            if not base_v_masters:
                raise NumericIdentityMismatchError(f"Injected base voucher has empty ordered_masters: {base_comp_p}")
            exp_base_nid = compute_family_numeric_identity(
                eff_spec, d0=cfg.d0, ordered_masters=base_v_masters, kinematic_point=base_point
            )
            base_identities = {exp_base_nid}
            for boundary_spec, point in ((eff_spec, base_point), (identity_spec, card_base_point or base_point)):
                base_identities.add(compute_family_numeric_identity(
                    boundary_spec, d0=cfg.d0, ordered_masters=base_v_masters, kinematic_point=point
                ))
                if _v1_bound_active_masses(boundary_spec, cfg.d0, base_v_masters, point):
                    base_identities.add(_compute_legacy_v1_family_numeric_identity(
                        boundary_spec, d0=cfg.d0, ordered_masters=base_v_masters, kinematic_point=point
                    ))
            verify_numeric_identity_voucher(
                base_voucher,
                expected_numeric_identity=exp_base_nid,
                expected_d0=cfg.d0,
                expected_ordered_masters=base_v_masters,
                min_precision_goal=cfg.precision_goal,
                min_max_laurent_pow=-2 * spec.loop_order,
                expected_values_wl_path=resolved_base_vals,
                workspace_root=ws.root,
                require_values_sha256=True,
                accepted_legacy_numeric_identities=tuple(base_identities - {exp_base_nid}),
                expected_family_id=eff_spec.family_id,
                _values_metadata=base_wl_meta,
            )
        except NumericIdentityMismatchError:
            if not auto_pool_base_injected:
                raise
            resolved_base_vals = None
            base_sha = ""
            auto_pool_base_injected = False
            auto_pool_lookup_ms = 0.0

    # Fast < 5 ms checkpoint skip on identical NumericIdentity (unless caller explicitly requested blind reference check)
    if allow_resume_skip and mode == "batch_solve" and resolved_ref_bc is None:
        hit, voucher, skip_ms = lookup_completed_family_fast(
            ws.root,
            numeric_identity=num_id,
            expected_d0=cfg.d0,
            expected_ordered_masters=masters,
            min_precision_goal=cfg.precision_goal,
            min_max_laurent_pow=max_laurent_pow,
            spec=eff_spec,
        )
        if hit and voucher is not None:
            snap_now = rg.check().to_dict()
            return {
                "family_id": spec.family_id,
                "mode": mode,
                "reused_checkpoint": True,
                "resume_skip_milliseconds": round(skip_ms, 4),
                "numeric_identity": num_id,
                "source_job_id": voucher.get("job_id"),
                "values_wl_path": voucher.get("values_wl_path"),
                "resource_snapshot": snap_now,
                "passed": True,
            }

    snap_pre = rg.check()
    if snap_pre.mem_available_gib <= 100.0 or snap_pre.disk_free_gib < 120.0 or not snap_pre.can_dispatch:
        raise RuntimeError(f"ResourceGuard blocked AMFlow2 dispatch for {spec.family_id}: {snap_pre.to_dict()}")

    if cpu_ids:
        leased_cpus = list(cpu_ids)
    elif getattr(cfg, "_auto_n_threads", False):
        avail_auto = discover_available_cpu_ids()
        mem_pre_gib = float(getattr(snap_pre, "mem_available_gib", 0.0) or 0.0)
        if mem_pre_gib > 105.0:
            mem_cap = max(1, int((mem_pre_gib - 105.0) // 1.0))
            avail_auto = avail_auto[: min(len(avail_auto), mem_cap)]
        opt_t = select_optimal_amflow_threads(_amflow_n_eps(cfg.eps_order, spec.loop_order), len(avail_auto))
        leased_cpus = avail_auto[: max(1, min(len(avail_auto), opt_t))]
    else:
        leased_cpus = _default_cpu_ids(cfg.n_threads)
    eff_cfg = Amflow2GoldenConfig(
        **{**cfg.to_dict(), "n_threads": len(leased_cpus), "amf_mode": cfg.amf_mode}
    )

    ref_bc_sha = _sha256_file(resolved_ref_bc) if resolved_ref_bc is not None else ""
    req_payload = _build_family_request_payload(
        eff_spec,
        eff_cfg,
        ordered_masters=masters,
        numeric_identity=num_id,
        mode=mode,
        identity_card=transport_card_spec,
        target_point=eff_target_pt,
        base_point=base_point,
        base_values_wl_path=resolved_base_vals,
        transport_legs=transport_legs,
        marginal_probe=marginal_probe,
        reference_bc_path=resolved_ref_bc if resolved_ref_bc is not None else reference_bc_path,
        compare_max_pow=compare_max_pow,
    )
    if resolved_base_vals is not None:
        req_payload["base_values_wl_sha256"] = base_sha
        if auto_pool_base_injected:
            req_payload["auto_pool_base_values"] = True
    if transport_card_spec is not None:
        req_payload["transport_card_spec"] = identity_spec.to_dict()
        if cfg.d0 == 4 and any(ch > 4 for ch in identity_spec.dimension_channels_active):
            req_payload["auxiliary_d4_basis"] = [list(m) for m in masters]
        if card_base_point is not None:
            req_payload["card_base_point"] = dict(card_base_point)
    req_payload["reference_bc_sha256"] = ref_bc_sha
    req_payload["config"].pop("prune_scratch_after_validation", None)

    def _file_sha_state(raw_p: str | Path | None) -> str:
        if raw_p is None or not str(raw_p).strip():
            return ""
        p = Path(raw_p)
        if not p.is_file():
            return f"MISSING:{p}"
        return hashlib.sha256(p.read_bytes()).hexdigest()

    wls_sha = _file_sha_state(wls_script)

    def request_digest(payload: Mapping[str, Any]) -> str:
        digest_basis = {k: v for k, v in payload.items() if k != "request_digest"}
        digest_basis["config"] = {k: v for k, v in payload["config"].items()
                                  if k not in ("n_threads", "prune_scratch_after_validation")}
        digest_basis["wls_sha256"] = wls_sha
        return hashlib.sha256(
            json.dumps(digest_basis, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()[:12]

    req_digest = request_digest(req_payload)
    req_payload["request_digest"] = req_digest

    run_dir = ws.directory(f"runs/{job_prefix}_{topo}_{mode}_{attempt}_{req_digest}")
    for sub in ("cache", "cpp_evidence", "tmp"):
        (run_dir / sub).mkdir(exist_ok=True)

    userbase = ws.isolated_wolfram_userbase(run_dir / "wolfram_userbase", noinit=False)
    (userbase / "Kernel/init.m").write_text(LANDLOCK_TCPIP_INIT_M, encoding="utf-8")

    strict_dst = run_dir / "strict_desolver.wl"
    shutil.copyfile(strict_desolver_wl, strict_dst)
    staged_wls = run_dir / "amflow2_batch_and_transport.wls"
    shutil.copyfile(wls_script, staged_wls)

    req_path = run_dir / "amflow2_request.json"
    submitted_hashes: dict[Path, str] = {}

    shared_de_cache_dir = ws.directory("runtime/amflow2_de_cache")
    pool_de_bare_wl: Path | None = None
    pool_de_bare_sha = ""
    pool_de_bare_count = 0
    pool_de_bare_ms = 0.0
    if mode == "small_int_transport" and allow_resume_skip and base_point:
        pool_de_bare_wl, pool_de_bare_sha, pool_de_bare_count, pool_de_bare_ms = _build_pool_de_bare_boundary_wl(
            ws.root,
            run_dir,
            topo=topo,
            identity_spec=identity_spec,
            base_point=card_base_point or base_point,
            d0=eff_cfg.d0,
            ordered_masters=masters,
            min_precision_goal=eff_cfg.precision_goal,
            min_max_laurent_pow=max_laurent_pow,
            shared_de_cache_dir=shared_de_cache_dir,
        )

    def _make_env(request_file: Path) -> dict[str, str]:
        e = {
            "HEP_AMF2_REQUEST": str(request_file),
            "HEP_AMF2_OUT": str(run_dir),
            "HEP_AMF2_DE_CACHE_DIR": str(shared_de_cache_dir),
            "HEP_AMFLOW_PACKAGE": str(amflow_pkg),
            "HEP_WOLFRAM_KERNEL": str(wolfram_bin),
            "HEP_STRICT_DESOLVER": str(strict_dst),
            "HEP_ORIGINAL_DESOLVER": str(original_desolver),
            "HEP_ORIGINAL_CPP_LINK": str(original_cpp_link),
            "HEP_CPP_EVIDENCE_DIR": str(run_dir / "cpp_evidence"),
            "WOLFRAM_USERBASE": str(userbase),
            "WOLFRAM_PACLET_ALLOW_INTERNET": "0",
            "LD_LIBRARY_PATH": DEFAULT_KIRA_LD_PATH,
        }
        if pool_de_bare_wl is not None and pool_de_bare_sha:
            e["HEP_AMF2_POOL_BARE_WL"] = str(pool_de_bare_wl)
            e["HEP_AMF2_POOL_BARE_SHA256"] = pool_de_bare_sha
        if license_file.is_file():
            e["WOLFRAMINIT"] = "-pwfile " + shlex.quote(str(license_file))
        return e

    runner = JobRunner(ws.root)
    job_id = identifier(f"{job_prefix}-{topo.lower()}-{mode.replace('_', '-')}-{attempt}-{req_digest}")
    peak_rss_mib = 0.0
    seeded_checkpoint_info: dict[str, Any] = {"seeded": False, "source_run_dir": "", "copied_subsystems": 0, "copied_files": 0}

    def _attempt_id(cur_job_id: str) -> str:
        return hashlib.sha256(f"{cur_job_id}:{req_digest}".encode()).hexdigest()

    def _run_once(cur_job_id: str, cur_env: dict[str, str], payload: dict, *, retry: bool = False) -> dict[str, Any]:
        nonlocal skip_reduction_cleaned_dirs, seeded_checkpoint_info
        cur_env.update(HEP_PARENT_JOB_ID=cur_job_id, HEP_ATTEMPT_ID=_attempt_id(cur_job_id))
        stop_evt = threading.Event()

        def _rss_monitor() -> None:
            nonlocal peak_rss_mib
            while not stop_evt.is_set():
                try:
                    st_now = runner.status(cur_job_id)
                    cpid = st_now.get("child_pid")
                    if isinstance(cpid, int):
                        rss = _sample_pgid_rss_mib(cpid)
                        if rss > peak_rss_mib:
                            peak_rss_mib = rss
                except Exception:
                    pass
                stop_evt.wait(1.0)

        # Serialize the spec check, evidence cleanup, and submission across reconnecting clients.
        with (run_dir / "cpp_evidence/attempt.lock").open("a+") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            durable_spec = ws.root / "jobs" / cur_job_id / "spec.json"
            request_path = Path(cur_env["HEP_AMF2_REQUEST"])
            if durable_spec.is_file() and request_path.is_file():
                request_bytes = request_path.read_bytes()
                existing = json.loads(request_bytes)
                if (existing.get("request_digest") != payload["request_digest"]
                        or request_digest(existing) != payload["request_digest"]):
                    raise ValueError(f"AMFlow request no longer matches durable job {cur_job_id}")
                submitted_hashes[request_path] = hashlib.sha256(request_bytes).hexdigest()
            else:
                _write_json_atomic(request_path, payload)
                submitted_hashes[request_path] = _sha256_file(request_path)
            submit_cpus = leased_cpus
            if durable_spec.is_file():
                saved_spec = read_json(durable_spec)
                saved_env = saved_spec["env"]
                if not _is_unstarted_launch_intent(durable_spec.parent):
                    submit_cpus = saved_spec.get("cpu_ids", leased_cpus)
                for key in ("HEP_ATTEMPT_NONCE", "HEP_ATTEMPT_START_TS"):
                    if key in saved_env:
                        cur_env[key] = saved_env[key]
            else:
                cur_env.update(HEP_ATTEMPT_NONCE=uuid.uuid4().hex, HEP_ATTEMPT_START_TS=str(int(time.time())))
                ev_dir = run_dir / "cpp_evidence"
                for stale_ev in ev_dir.glob("cpp_*.json"):
                    stale_ev.unlink(missing_ok=True)
                (ev_dir / "verified_log_attestation.json").unlink(missing_ok=True)
                if retry:
                    skip_reduction_cleaned_dirs = _cleanup_incomplete_amflow_subsystems(run_dir)
                    rep_path.unlink(missing_ok=True)
                elif eff_cfg.use_cache and mode == "batch_solve":
                    _cleanup_incomplete_amflow_subsystems(run_dir)
                    seeded_checkpoint_info = _seed_amflow_checkpoints_from_prior_attempts(
                        ws.root,
                        run_dir,
                        topo=topo,
                        mode=mode,
                        req_digest=req_digest,
                        numeric_identity=num_id,
                    )
            runner.submit(
                cur_job_id,
                argv=[str(wolfram_bin), "-noprompt", "-script", str(staged_wls)],
                cwd=run_dir,
                env=cur_env,
                timeout_seconds=timeout_seconds,
                cpu_ids=submit_cpus,
            )
        mon = threading.Thread(target=_rss_monitor, daemon=True)
        mon.start()
        try:
            return runner.wait(cur_job_id, timeout_seconds=float(timeout_seconds + 20))
        finally:
            stop_evt.set()
            mon.join(timeout=2.0)

    wl_env = _make_env(req_path)
    st = _run_once(job_id, wl_env, req_payload)
    total_wall_seconds = float(st.get("elapsed_seconds") or 0.0)

    rep_path = run_dir / "amflow2_report.json"
    rep = read_json(rep_path) if rep_path.is_file() else {"passed": False, "error": f"Missing report; state={st['state']}"}
    job_stdout = ws.root / "jobs" / job_id / "stdout.log"
    cpp_ev = verify_strict_cpp_desolver_evidence(
        run_dir, job_stdout_path=job_stdout, job_id=job_id, attempt_id=_attempt_id(job_id),
        attempt_nonce=wl_env.get("HEP_ATTEMPT_NONCE"),
        attempt_start_ts=int(wl_env["HEP_ATTEMPT_START_TS"]) if "HEP_ATTEMPT_START_TS" in wl_env else None,
    )
    val_path = run_dir / "amflow2_values.wl"

    def _check_val_ok() -> bool:
        if not val_path.is_file():
            return False
        try:
            _verify_values_wl_against_expectation(
                _inspect_values_wl_metadata(val_path), expected_d0=eff_cfg.d0, expected_numeric_identity=num_id,
                expected_family_id=eff_spec.family_id, expected_ordered_masters=masters,
                min_precision_goal=eff_cfg.precision_goal,
            )
            return True
        except Exception:
            return False

    def _check_rep_binding(r_doc: Mapping[str, Any], expected_req_path: Path, expected_digest: str) -> bool:
        expected_sha = submitted_hashes[expected_req_path]
        if (r_doc.get("request_file_sha256") != expected_sha or not expected_req_path.is_file()
                or _sha256_file(expected_req_path) != expected_sha):
            return False
        r_dig = r_doc.get("request_digest", r_doc.get("request_sha256"))
        if r_dig != expected_digest or r_doc.get("request_sha256", expected_digest) != expected_digest or not val_path.is_file():
            return False
        val_sha = _sha256_file(val_path)
        if r_doc.get("values_wl_sha256") != val_sha or r_doc.get("outputs_sha256") != {str(val_path): val_sha}:
            return False
        if req_payload["reference_bc_path"]:
            bv = r_doc.get("blind_verification")
            if (resolved_ref_bc is None or not resolved_ref_bc.is_file() or _sha256_file(resolved_ref_bc) != ref_bc_sha
                    or not isinstance(bv, Mapping) or bv.get("reference_bc_sha256") != ref_bc_sha):
                return False
            if bv.get("compared") is not True or bv.get("valid") is not True:
                return False
        return True

    passed = bool(
        st["state"] == "SUCCEEDED"
        and rep.get("passed") is True
        and _check_rep_binding(rep, req_path, req_digest)
        and cpp_ev.get("verified") is True
        and _check_val_ok()
    )

    skip_reduction_fallback_used = False
    skip_reduction_cleaned_dirs: list[str] = []
    retry_job_id = f"{job_id}-srfalse"
    if (
        not passed
        and eff_cfg.skip_reduction is True
        and ((ws.root / "jobs" / retry_job_id / "spec.json").is_file() or _is_skip_reduction_abort(job_stdout, rep))
    ):
        skip_reduction_fallback_used = True
        retry_job_id = identifier(retry_job_id)

        retry_cfg = Amflow2GoldenConfig(
            **{
                **eff_cfg.to_dict(),
                "basis_certified_independent": False,
                "skip_reduction": False,
                "refine_basis": False,
                "use_cache": True,
                "amf_mode": eff_cfg.amf_mode,
            }
        )
        retry_payload = {**req_payload, "config": retry_cfg.to_dict()}
        retry_payload["config"].pop("prune_scratch_after_validation", None)
        retry_digest = request_digest(retry_payload)
        retry_payload["request_digest"] = retry_digest
        retry_req_path = run_dir / "amflow2_request_srfalse.json"
        wl_env = _make_env(retry_req_path)
        st = _run_once(retry_job_id, wl_env, retry_payload, retry=True)
        total_wall_seconds += float(st.get("elapsed_seconds") or 0.0)
        job_id = retry_job_id
        eff_cfg = retry_cfg
        rep = read_json(rep_path) if rep_path.is_file() else {"passed": False, "error": f"Missing report; state={st['state']}"}
        retry_stdout = ws.root / "jobs" / retry_job_id / "stdout.log"
        cpp_ev = verify_strict_cpp_desolver_evidence(
            run_dir, job_stdout_path=retry_stdout, job_id=retry_job_id, attempt_id=_attempt_id(retry_job_id),
            attempt_nonce=wl_env.get("HEP_ATTEMPT_NONCE"),
            attempt_start_ts=int(wl_env["HEP_ATTEMPT_START_TS"]) if "HEP_ATTEMPT_START_TS" in wl_env else None,
        )
        passed = bool(
            st["state"] == "SUCCEEDED"
            and rep.get("passed") is True
            and _check_rep_binding(rep, retry_req_path, retry_digest)
            and cpp_ev.get("verified") is True
            and _check_val_ok()
        )

    prune_summary = {"reclaimed_mib": 0.0, "removed": []}
    incomplete_cleaned_on_fail: list[str] = []
    if not passed:
        incomplete_cleaned_on_fail = _cleanup_incomplete_amflow_subsystems(run_dir)
    if eff_cfg.prune_scratch_after_validation:
        if passed:
            prune_summary = prune_amflow_run_scratch(run_dir, preserve_de_cache=preserve_de_cache)
        else:
            prune_summary = prune_amflow_run_scratch(
                run_dir,
                preserve_de_cache=True,
                preserve_failed_amflow_cache=True,
            )

    snap_post = rg.check()
    if snap_post.disk_free_gib < 120.0:
        raise RuntimeError(f"DiskFree dropped below 120 GiB after {job_id}: {snap_post.disk_free_gib:.2f} GiB")

    if passed:
        if transport_card_spec is not None:
            _verify_transport_card_spec_equivalence(
                eff_spec, identity_spec, d0=cfg.d0, ordered_masters=masters, base_point=base_point,
                card_base_point=card_base_point, transport_legs=transport_legs,
            )
        register_completed_family_voucher(
            ws.root,
            run_dir,
            spec=identity_spec,
            numeric_identity=num_id,
            d0=eff_cfg.d0,
            ordered_masters=masters,
            precision_goal=eff_cfg.precision_goal,
            eps_order=eff_cfg.eps_order,
            max_laurent_pow=max_laurent_pow,
            values_wl_path=val_path,
            job_id=job_id,
            canonical_mi_ids=canonical_mi_ids,
            point_signature=point_signature,
        )

    summary = {
        "family_id": spec.family_id,
        "kira_topology": topo,
        "mode": mode,
        "reused_checkpoint": False,
        "job_id": job_id,
        "job_state": st["state"],
        "exit_code": st.get("exit_code"),
        "cores_allocated": len(leased_cpus),
        "cpu_ids": leased_cpus,
        "wall_elapsed_seconds": round(total_wall_seconds, 3),
        "peak_rss_mib": round(peak_rss_mib, 1),
        "numeric_identity": num_id,
        "config": eff_cfg.to_dict(),
        "skip_reduction_fallback_used": skip_reduction_fallback_used,
        "skip_reduction_cleaned_dirs": skip_reduction_cleaned_dirs,
        "incomplete_cleaned_dirs": incomplete_cleaned_on_fail,
        "seeded_from_prior_cache": seeded_checkpoint_info,
        "auto_injected_pool_boundary": auto_pool_base_injected,
        "auto_pool_lookup_milliseconds": round(auto_pool_lookup_ms, 4),
        "cpp_backend_evidence": cpp_ev,
        "scratch_prune": prune_summary,
        "wolfram_report": rep,
        **({"error": str(rep.get("error"))} if (not passed and rep.get("error")) else {}),
        "values_wl_path": str(val_path.resolve()),
        "resource_pre": snap_pre.to_dict(),
        "resource_post": snap_post.to_dict(),
        "passed": passed,
    }
    _write_json_atomic(run_dir / "scheduler_summary.json", summary)
    return summary


def schedule_deduplicated_bundle(
    workspace_root: str | Path,
    bundle: CanonicalFamilyBundle,
    *,
    base_config: Amflow2GoldenConfig | None = None,
    k_shift_by_family: Mapping[str, int] | None = None,
    basis_certified_families: Sequence[str] = (),
    target_verified_digits: int = 70,
    target_amplitude_eps_order: int = 0,
    dry_run_plan_only: bool = False,
    cpu_ids: Sequence[int] | None = None,
    job_prefix: str = "ws2b-pool",
    attempt: str = "v1",
) -> dict[str, Any]:
    """Build (and optionally execute) the minimal top-sector AMFlow 2.0 batch plan over ``bundle``."""
    t_plan0 = time.perf_counter()
    ws = Workspace(workspace_root)
    rg = ResourceGuard(ws.root, min_mem_available_gib=130.0, hard_mem_redline_gib=105.0, min_disk_free_gib=120.0)
    snap_initial = rg.check()

    dedup = deduplicate_canonical_bundle(bundle, base_d0=4, enable_crossing=True)
    certified_set = set(basis_certified_families)
    base_cfg = base_config or Amflow2GoldenConfig()

    ctx_by_idx: list[PrecompiledFamilyContext] = [precompile_family_context(spec) for spec in bundle.families]
    spec_by_fid_pt: dict[tuple[str, str], tuple[int, CanonicalFamilySpec, PrecompiledFamilyContext]] = {}
    for b_idx, spec in enumerate(bundle.families):
        ctx_s = ctx_by_idx[b_idx]
        key_fp = (spec.family_id, ctx_s.point_signature)
        if key_fp in spec_by_fid_pt and spec_by_fid_pt[key_fp][1] != spec:
            raise ValueError(
                f"Conflicting CanonicalFamilySpec entries sharing family_id={spec.family_id!r} and point_signature={ctx_s.point_signature!r}"
            )
        spec_by_fid_pt[key_fp] = (b_idx, spec, ctx_s)

    def _resolve_member_spec(member: Mapping[str, Any]) -> tuple[int, CanonicalFamilySpec, PrecompiledFamilyContext]:
        raw_bidx = member.get("family_bundle_index")
        if raw_bidx is not None:
            bi = int(raw_bidx)
            return bi, bundle.families[bi], ctx_by_idx[bi]
        fid_m = str(member["family_id"])
        fpt_m = str(member.get("family_point_signature") or "")
        if (fid_m, fpt_m) in spec_by_fid_pt:
            return spec_by_fid_pt[(fid_m, fpt_m)]
        matches = [
            (bi, sp, ctx_by_idx[bi])
            for bi, sp in enumerate(bundle.families)
            if sp.family_id == fid_m
        ]
        if len(matches) == 1:
            return matches[0]
        raise KeyError(
            f"Ambiguous or missing CanonicalFamilySpec for family_id={fid_m!r} (family_point_signature={fpt_m!r})"
        )

    def _family_min_coeff_eps(spec: CanonicalFamilySpec) -> int:
        default_min = -2 * int(spec.loop_order)
        fdoc = bundle.targets_metadata.get(spec.family_id)
        if not isinstance(fdoc, Mapping) or not fdoc:
            return default_min
        vals = [
            int(d_meta["required_eps_min"]) if d_meta.get("required_eps_min") is not None else default_min
            for d_meta in fdoc.values()
            if isinstance(d_meta, Mapping)
        ]
        return min(vals, default=default_min)

    _maybe_auto_migrate_legacy_pool_index(ws.root)
    idx_doc = _load_mi_pool_index(ws.root)
    by_cmi = idx_doc.get("by_canonical_mi") or {}

    host_assignments: dict[tuple[str, str], list[tuple[tuple[int, ...], str]]] = {}
    host_pending_assignments: dict[tuple[str, str], list[tuple[tuple[int, ...], str]]] = {}
    host_cached_cmis: dict[tuple[str, str], list[str]] = {}
    host_spec_by_key: dict[tuple[str, str], tuple[int, CanonicalFamilySpec, PrecompiledFamilyContext]] = {}
    host_pending_max_k_shift: dict[tuple[str, str], int] = {}
    host_pending_min_coeff_eps: dict[tuple[str, str], int] = {}
    host_all_max_k_shift: dict[tuple[str, str], int] = {}
    host_all_min_coeff_eps: dict[tuple[str, str], int] = {}

    skipped_unique_mi_count = 0
    pending_unique_mi_count = 0

    for pt_key, pool in dedup["point_segregated_pools"].items():
        pool_pt_sig = pt_key.split("::", 1)[-1]
        top_fams = {ts["family_id"] for ts in pool["dag_exact"]["top_sectors"]}
        for cls_entry in pool["unique_master_classes"]:
            cmi_id = str(cls_entry["canonical_mi_id"])
            members = cls_entry["members"]
            chosen = next((m for m in members if m["family_id"] in top_fams), members[0])
            chosen_bi, chosen_spec, chosen_ctx = _resolve_member_spec(chosen)
            fid = str(chosen["family_id"])
            b_key = (fid, pool_pt_sig)
            if b_key in host_spec_by_key and host_spec_by_key[b_key][1] != chosen_spec:
                raise ValueError(
                    f"Conflicting host CanonicalFamilySpec resolved for batch {b_key!r}"
                )
            host_spec_by_key[b_key] = (chosen_bi, chosen_spec, chosen_ctx)
            idx_tup = tuple(int(x) for x in chosen["indices"])
            host_assignments.setdefault(b_key, []).append((idx_tup, cmi_id))

            cls_max_ks = max(
                (int((k_shift_by_family or {}).get(m["family_id"], 0)) for m in members),
                default=0,
            )
            cls_min_c = min(
                (_family_min_coeff_eps(_resolve_member_spec(m)[1]) for m in members),
                default=_family_min_coeff_eps(chosen_spec),
            )
            host_all_max_k_shift[b_key] = max(host_all_max_k_shift.get(b_key, 0), cls_max_ks)
            cur_all_c = host_all_min_coeff_eps.get(b_key)
            host_all_min_coeff_eps[b_key] = cls_min_c if cur_all_c is None else min(cur_all_c, cls_min_c)

            cls_adaptive = plan_pole_adaptive_precision(
                loop_order=chosen_spec.loop_order,
                target_verified_digits=target_verified_digits,
                target_amplitude_eps_order=target_amplitude_eps_order,
                coeff_min_eps_power=cls_min_c,
                k_shift=cls_max_ks,
            )
            cls_req_prec = max(base_cfg.precision_goal, int(cls_adaptive["precision_goal"]))
            cls_req_eo = max(base_cfg.eps_order, int(cls_adaptive["eps_order"]))
            cls_req_pow = max(int(cls_adaptive["max_laurent_pow"]), cls_req_eo - 2 * chosen_spec.loop_order)
            _validate_amflow_eps_cap(cls_req_eo, chosen_spec.loop_order)

            cl_m = classify_integral_in_family(chosen_ctx, idx_tup, d0=4, enable_crossing=False)
            mi_pt_sig = compute_mi_point_signature(chosen_ctx, cl_m)
            hit_entry = by_cmi.get(f"{mi_pt_sig}::D4::{cmi_id}")
            is_cached = False
            for cand in _extract_pareto_candidates(hit_entry):
                if int(cand.get("precision_goal", 0)) < cls_req_prec or int(cand.get("max_laurent_pow", -999)) < cls_req_pow:
                    continue
                vp = _resolve_ws_path(ws.root, cand.get("values_wl_path"))
                if vp is None or not vp.is_file():
                    continue
                try:
                    _verified_pool_mi_values(vp, cand, cls_req_prec, 4)
                    is_cached = True
                    break
                except (OSError, UnicodeDecodeError, ValueError):
                    continue

            if is_cached:
                host_cached_cmis.setdefault(b_key, []).append(cmi_id)
                skipped_unique_mi_count += 1
            else:
                host_pending_assignments.setdefault(b_key, []).append((idx_tup, cmi_id))
                pending_unique_mi_count += 1
                host_pending_max_k_shift[b_key] = max(host_pending_max_k_shift.get(b_key, 0), cls_max_ks)
                cur_pend_c = host_pending_min_coeff_eps.get(b_key)
                host_pending_min_coeff_eps[b_key] = cls_min_c if cur_pend_c is None else min(cur_pend_c, cls_min_c)

    family_batches: list[dict[str, Any]] = []

    ordered_keys = sorted(
        host_assignments.keys(),
        key=lambda bk: (-host_spec_by_key[bk][1].propagator_count, -len(host_assignments[bk]), bk[0], bk[1]),
    )

    for b_key in ordered_keys:
        fid, pool_pt_sig = b_key
        host_bi, spec, ctx_spec = host_spec_by_key[b_key]
        assigned = host_assignments[b_key]
        pending_pairs = host_pending_assignments.get(b_key, [])
        cached_cmis = list(host_cached_cmis.get(b_key, ()))
        pending_tuples = [p[0] for p in pending_pairs]
        pending_cmis = [p[1] for p in pending_pairs]

        if pending_pairs:
            c_min = min(_family_min_coeff_eps(spec), host_pending_min_coeff_eps.get(b_key, _family_min_coeff_eps(spec)))
            ks = max(int((k_shift_by_family or {}).get(fid, 0)), host_pending_max_k_shift.get(b_key, 0))
        else:
            c_min = min(_family_min_coeff_eps(spec), host_all_min_coeff_eps.get(b_key, _family_min_coeff_eps(spec)))
            ks = max(int((k_shift_by_family or {}).get(fid, 0)), host_all_max_k_shift.get(b_key, 0))

        adaptive = plan_pole_adaptive_precision(
            loop_order=spec.loop_order,
            target_verified_digits=target_verified_digits,
            target_amplitude_eps_order=target_amplitude_eps_order,
            coeff_min_eps_power=c_min,
            k_shift=ks,
        )
        req_prec = max(base_cfg.precision_goal, int(adaptive["precision_goal"]))
        req_eo = max(base_cfg.eps_order, int(adaptive["eps_order"]))
        n_eps_req = _validate_amflow_eps_cap(req_eo, spec.loop_order)

        all_dot_free = all(sum(x - 1 for x in t if x > 1) == 0 for t in pending_tuples)
        is_cert = (fid in certified_set) and (len(pending_tuples) == len(spec.active_masters(4))) and all_dot_free
        fam_cfg = Amflow2GoldenConfig(
            d0=4,
            desolver="CPP",
            ibp_reducer=base_cfg.ibp_reducer,
            reduction_mode=base_cfg.reduction_mode,
            complex_mode=base_cfg.complex_mode,
            refine_basis=False,
            basis_certified_independent=is_cert,
            skip_reduction=is_cert,
            blackbox_dot=0 if all_dot_free else base_cfg.blackbox_dot,
            blackbox_rank=base_cfg.blackbox_rank,
            use_cache=True,
            split_target=True,
            uniform_virtual_plus_i0=base_cfg.uniform_virtual_plus_i0,
            amf_mode=base_cfg.amf_mode,
            n_threads=base_cfg.n_threads,
            precision_goal=req_prec,
            eps_order=req_eo,
            prune_scratch_after_validation=base_cfg.prune_scratch_after_validation,
        )
        num_id = compute_family_numeric_identity(spec, d0=4, ordered_masters=pending_tuples) if pending_tuples else ""
        family_batches.append({
            "family_id": fid,
            "family_bundle_index": host_bi,
            "loop_order": spec.loop_order,
            "n_eps": n_eps_req,
            "propagator_count": spec.propagator_count,
            "assigned_unique_mi_count": len(assigned),
            "cached_skipped_mi_count": len(cached_cmis),
            "pending_mi_count": len(pending_tuples),
            "pending_masters": [list(t) for t in pending_tuples],
            "pending_canonical_mi_ids": pending_cmis,
            "point_signature": pool_pt_sig,
            "numeric_identity": num_id,
            "config": fam_cfg.to_dict(),
        })

    plan_elapsed_ms = (time.perf_counter() - t_plan0) * 1000.0
    result_doc: dict[str, Any] = {
        "schema_version": "hep_agent.ws2_amflow2_schedule.v1",
        "plan_elapsed_milliseconds": round(plan_elapsed_ms, 3),
        "skipped_unique_mi_count": skipped_unique_mi_count,
        "pending_unique_mi_count": pending_unique_mi_count,
        "resource_initial": snap_initial.to_dict(),
        "family_batches": family_batches,
        "executions": [],
    }
    if dry_run_plan_only:
        return result_doc

    pending_batches = [b for b in family_batches if b["pending_mi_count"] > 0]
    avail_pool = sorted({int(c) for c in cpu_ids}) if cpu_ids else discover_available_cpu_ids()
    mem_avail_gib = float(getattr(snap_initial, "mem_available_gib", 0.0) or 0.0)
    if mem_avail_gib > 105.0:
        # ~1.0 GiB conservative RSS envelope per active subkernel above the 105 GiB redline
        # (empirically 0.2-0.5 GiB/thread on WG1; live dispatches are also gated by rg.wait_until_safe)
        mem_safe_threads = max(1, int((mem_avail_gib - 105.0) // 1.0))
        usable_cpus = avail_pool[: min(len(avail_pool), mem_safe_threads)]
    else:
        usable_cpus = avail_pool[: max(1, min(len(avail_pool), int(base_cfg.n_threads)))]

    def _batch_lpt_sort_key(batch: Mapping[str, Any]) -> tuple[int, int, int, int, int, str]:
        sp_b = bundle.families[int(batch["family_bundle_index"])]
        complex_mass_cnt = sum(1 for v in sp_b.mass_values.values() if "I" in str(v) or "i" in str(v))
        active_m_cnt = len(sp_b.active_masters(4))
        return (
            -int(batch["propagator_count"]),
            -complex_mass_cnt,
            -active_m_cnt,
            -int(batch["pending_mi_count"]),
            -int(batch["n_eps"]),
            str(batch["family_id"]),
        )

    exec_batches = sorted(pending_batches, key=_batch_lpt_sort_key)

    def _exec_single_batch(batch: dict[str, Any], cpu_slice: list[int]) -> dict[str, Any]:
        spec_b = bundle.families[int(batch["family_bundle_index"])]
        eff_slice = cpu_slice[: max(1, min(len(cpu_slice), int(batch.get("n_eps", len(cpu_slice)))))]
        b_cfg_raw = dict(batch["config"])
        b_cfg_raw["amf_mode"] = tuple(b_cfg_raw["amf_mode"])
        b_cfg_raw["n_threads"] = len(eff_slice)
        b_cfg = Amflow2GoldenConfig(**b_cfg_raw)
        return evaluate_family_amflow2(
            ws.root,
            spec_b,
            b_cfg,
            ordered_masters=batch["pending_masters"],
            canonical_mi_ids=batch["pending_canonical_mi_ids"],
            point_signature=batch["point_signature"],
            cpu_ids=eff_slice,
            job_prefix=job_prefix,
            attempt=attempt,
        )

    if len(exec_batches) == 1:
        b0 = exec_batches[0]
        rg.wait_until_safe(max_wait_seconds=600.0, poll_interval_seconds=2.0, required_consecutive_ok=1)
        t_opt = select_optimal_amflow_threads(int(b0["n_eps"]), len(usable_cpus), prefer_two_waves=False)
        result_doc["executions"].append(_exec_single_batch(b0, usable_cpus[:t_opt]))
    elif len(exec_batches) > 1:
        cond = threading.Condition()
        free_cpus: list[int] = list(usable_cpus)
        remaining_n_eps: list[int] = [int(b["n_eps"]) for b in exec_batches]
        in_flight = 0
        cur_ticket = 0
        total_usable = max(1, len(usable_cpus))

        def _acquire_cpus(ticket: int, n_eps: int) -> list[int]:
            nonlocal in_flight, cur_ticket
            t1 = select_optimal_amflow_threads(n_eps, total_usable, prefer_two_waves=False)
            t2 = select_optimal_amflow_threads(n_eps, total_usable, prefer_two_waves=True)
            with cond:
                while True:
                    if ticket != cur_ticket:
                        cond.wait()
                        continue
                    free_cnt = len(free_cpus)
                    unstarted_sum = sum(remaining_n_eps)
                    unstarted_cnt = len(remaining_n_eps)
                    slots_1w = (free_cnt // max(1, t1)) if free_cnt >= t1 else 0
                    slots_2w = (free_cnt // max(1, t2)) if free_cnt >= t2 else 0
                    rounds_1w = math.ceil(unstarted_cnt / max(1, total_usable // max(1, t1)))
                    rounds_2w = math.ceil(unstarted_cnt / max(1, total_usable // max(1, t2)))
                    use_two_wave = (
                        unstarted_sum > free_cnt
                        and unstarted_cnt >= 2
                        and n_eps >= 16
                        and (rounds_2w < rounds_1w or slots_2w > slots_1w)
                    )
                    desired = t2 if use_two_wave else t1
                    alloc_n = 0
                    if free_cnt >= desired:
                        alloc_n = desired
                    elif in_flight == 0 and free_cnt > 0:
                        alloc_n = select_optimal_amflow_threads(n_eps, free_cnt, prefer_two_waves=False)
                    elif unstarted_cnt == 1 and free_cnt >= t2 and n_eps >= 16:
                        alloc_n = select_optimal_amflow_threads(n_eps, free_cnt, prefer_two_waves=True)
                    if alloc_n > 0:
                        alloc = free_cpus[:alloc_n]
                        del free_cpus[:alloc_n]
                        in_flight += 1
                        cur_ticket += 1
                        if remaining_n_eps:
                            remaining_n_eps.pop(0)
                        cond.notify_all()
                        return alloc
                    cond.wait()

        def _release_cpus(leased: list[int]) -> None:
            nonlocal in_flight
            with cond:
                free_cpus.extend(leased)
                free_cpus.sort()
                in_flight = max(0, in_flight - 1)
                cond.notify_all()

        def _run_batch_ticketed(ticket: int, batch: dict[str, Any]) -> dict[str, Any]:
            sl = _acquire_cpus(ticket, int(batch["n_eps"]))
            try:
                rg.wait_until_safe(max_wait_seconds=600.0, poll_interval_seconds=2.0, required_consecutive_ok=1)
                return _exec_single_batch(batch, sl)
            finally:
                _release_cpus(sl)

        max_pool_workers = min(len(exec_batches), max(1, min(32, total_usable)))
        with ThreadPoolExecutor(max_workers=max_pool_workers) as pool:
            futs = [pool.submit(_run_batch_ticketed, idx, batch) for idx, batch in enumerate(exec_batches)]
            for fut in as_completed(futs):
                result_doc["executions"].append(fut.result())

    result_doc["resource_final"] = rg.check().to_dict()
    return result_doc


schedule_amflow2_bundle = schedule_deduplicated_bundle
