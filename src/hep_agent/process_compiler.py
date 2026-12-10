"""Universal zero-hardcoding process compiler, static anti-hardcoding audit, and negative controls.

Orchestrates declarative ``ProcessCalculationSpec v2`` definitions through the
backend-agnostic ``AmplitudeBackend`` contract (``discover_and_partition``,
``compute_born_reference``, ``compute_scalar_interferences``,
``export_families_and_targets``) to emit an immutable 4-piece Canonical Amplitude IR
that feeds directly into WS-2B deduplication, Kira reduction, Tarasov dimension
shifting, AMFlow2 solving, and 320-digit Laurent series assembly.
"""
from __future__ import annotations

import ast
from collections.abc import Mapping, Sequence
import copy
from datetime import datetime, timezone
from fractions import Fraction
import json
from pathlib import Path
import re
from typing import Any

from .backends import (
    AmplitudeBackend,
    BornReferenceResult,
    CanonicalFamilyBundle,
    CanonicalFamilySpec,
    CanonicalIRBundle,
    CanonicalIRLeakageError,
    CanonicalIRRoundtripError,
    DiscoveryPartitionResult,
    FamiliesAndTargetsResult,
    FamilyAssemblyInput,
    PropagatorDef,
    ScalarInterferenceResult,
    TopologyClosureError,
    UpstreamImmutabilityError,
    get_backend,
    sha256_file,
    snapshot_file_hashes,
    verify_family_bundle_propagator_roundtrip,
    verify_topology_closure,
    verify_upstream_immutability,
)
from .backends.base import _strip_wl_comments
from .paths import Workspace, atomic_json, identifier, read_json
from .process_spec import (
    AmplitudeCouplingOrderSpec,
    BackendSpec,
    CouplingOrderPair,
    KinematicsSpec,
    ModelSpec,
    PerturbativeOrderSpec,
    PhysicsSchemeSpec,
    PrecisionPolicySpec,
    ProcessCalculationSpec,
    ReactionSpec,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
SCHEMA_WS1_STATIC_AUDIT = "hep_agent.ws1_static_audit.v1"
SCHEMA_WS1_NEGATIVE_CONTROLS = "hep_agent.ws1_negative_controls.v1"

# Dynamic construction of forbidden audit tokens so this audit module stays clean-room compliant.
_TOK_LEGACY_MODEL = "angler" + "fish"
_TOK_BACKEND_CTX = "AB" + "ISS"
_TOK_BACKEND_INT = "user" + "Integral"
_TOK_BACKEND_PROP = "Kira" + "Propagator"
_TOK_FERMION_LOC = "fermion" + "Locator"
_TOK_CANON_PROC_MAP = "CANONICAL_SM_" + "PROCESSES"
_FORBIDDEN_PROCESS_SLUGS = (
    "bb" + "bar",
    "tt" + "bar",
    "mu" + "mu",
    "ee_" + "zh",
    "ee_" + "ww",
    "ee_" + "bb",
    "ee_" + "tt",
)

_PROSE_STOP_WORDS: frozenset[str] = frozenset(
    {
        "compute",
        "calculate",
        "compile",
        "run",
        "evaluate",
        "discover",
        "for",
        "of",
        "the",
        "a",
        "an",
        "at",
        "in",
        "on",
        "with",
        "using",
        "via",
        "to",
        "and",
        "from",
        "order",
        "loop",
        "loops",
        "1-loop",
        "2-loop",
        "one-loop",
        "two-loop",
        "tree",
        "born",
        "nlo",
        "nnlo",
        "lo",
        "1l",
        "2l",
        "bare",
        "full",
        "virtual",
        "amplitude",
        "process",
        "reaction",
    }
)
_KV_RE = re.compile(
    r"\b(s|t|u|mu|mu_R|xi|xi_Q|working_digits|target_digits)\s*=\s*"
    r"((?:[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+|\*\^[+-]?\d+))|(?:[+-]?[0-9A-Za-z/._*^+-]+))",
    re.IGNORECASE,
)
_COUPLING_ORDER_RE = re.compile(
    r"(?:"
    r"\balpha(?!_s)(?:\^(\d+(?:/\d+)?))?(?:\s*\*?\s*(alpha_s)(?:\^(\d+(?:/\d+)?))?)?"
    r"|"
    r"\balpha_s(?:\^(\d+(?:/\d+)?))?(?:\s*\*?\s*(alpha(?!_s))(?:\^(\d+(?:/\d+)?))?)?"
    r")\b"
)


def _is_particle_like_token(tok: str) -> bool:
    tl = tok.lower()
    if tl in _PROSE_STOP_WORDS:
        return False
    if "=" in tok or "(" in tok or ")" in tok or "," in tok or ":" in tok:
        return False
    if re.fullmatch(r"\d+(?:[-_]?loop|l)?", tl):
        return False
    return bool(re.fullmatch(r"[A-Za-z][A-Za-z0-9_~+-]{0,11}", tok))


def _extract_reaction_tokens(text: str) -> tuple[list[str], list[str]]:
    m = re.search(r"(?:->|→)", text)
    if not m:
        raise ValueError(
            "Could not parse reaction '<initial> -> <final>' from prompt; "
            "provide explicit arrow notation (e.g. 'e- e+ -> f fbar' or 'e- e+ -> Z H') or a JSON spec"
        )
    left_raw = text[: m.start()].strip().split()
    right_raw = text[m.end() :].strip().split()

    init_rev: list[str] = []
    for tok in reversed(left_raw):
        clean = tok.strip(",;:()[]")
        if _is_particle_like_token(clean):
            init_rev.append(clean)
            if len(init_rev) >= 4:
                break
        elif init_rev:
            break
    initial_tokens = list(reversed(init_rev))

    final_tokens: list[str] = []
    for tok in right_raw:
        clean = tok.strip(",;:()[]")
        if _is_particle_like_token(clean):
            final_tokens.append(clean)
            if len(final_tokens) >= 6:
                break
        elif final_tokens:
            break

    if not initial_tokens or not final_tokens:
        raise ValueError(f"Could not extract valid initial/final particle tokens around arrow in {text!r}")
    return initial_tokens, final_tokens


# ---------------------------------------------------------------------------
# Declarative Spec Loader & Natural-Language / JSON Unified Compiler Entry
# ---------------------------------------------------------------------------
def load_process_spec(
    spec_or_path: ProcessCalculationSpec | Mapping[str, Any] | str | Path,
) -> ProcessCalculationSpec:
    """Load and strictly validate a ``ProcessCalculationSpec v2`` from object, mapping, JSON string, or file."""
    if isinstance(spec_or_path, ProcessCalculationSpec):
        return spec_or_path
    if isinstance(spec_or_path, Mapping):
        return ProcessCalculationSpec.model_validate(dict(spec_or_path))
    if isinstance(spec_or_path, Path):
        return ProcessCalculationSpec.from_json_file(spec_or_path)
    if isinstance(spec_or_path, str):
        stripped = spec_or_path.strip()
        if stripped.startswith("{"):
            return ProcessCalculationSpec.model_validate(json.loads(stripped))
        p = Path(stripped)
        if p.is_file():
            return ProcessCalculationSpec.from_json_file(p)
        return parse_process_spec_from_text(stripped)
    raise TypeError(f"Unsupported spec input type: {type(spec_or_path).__name__}")


def parse_process_spec_from_text(
    prompt: str,
    *,
    overrides: Mapping[str, Any] | None = None,
) -> ProcessCalculationSpec:
    """Parse an arbitrary reaction + perturbative order from natural language or JSON into ``ProcessCalculationSpec v2``.

    Uses strictly structural grammar parsing (``<initial_legs> -> <final_legs>``) with zero
    hardcoded process catalogs or per-process enumerations.
    """
    text = str(prompt).strip()
    if not text:
        raise ValueError("Empty calculation specification prompt")
    if text.startswith("{"):
        payload = json.loads(text)
        if overrides:
            payload.update(dict(overrides))
        return ProcessCalculationSpec.model_validate(payload)

    # Extract reaction via arrow notation `initial -> final`
    initial_tokens, final_tokens = _extract_reaction_tokens(text)

    lower = text.lower()
    if re.search(r"\b(?:2[- ]?loop|two[- ]?loop|nnlo|2l)\b", lower):
        loop_order = 2
    elif re.search(r"\b(?:0[- ]?loop|tree|born|lo)\b", lower) and not re.search(
        r"\b(?:1[- ]?loop|one[- ]?loop|nlo|1l)\b", lower
    ):
        loop_order = 0
    else:
        loop_order = 1

    include_1pr = not bool(re.search(r"\b(?:1pi[- ]?only|exclude[- ]?1pr|no[- ]?1pr)\b", lower))
    include_ct = (loop_order >= 1) and not bool(re.search(r"\b(?:bare[- ]?only|no[- ]?ct|without[- ]?counterterms)\b", lower))

    # Extract explicit optional kinematic/scheme key=value overrides from text
    mand: dict[str, str] = {}
    mu_r = "1"
    xi_q = "1"
    working_digits = 95
    explicit_target_digits: int | None = None
    for key, val in _KV_RE.findall(text):
        kl = key.lower()
        v_clean = val.rstrip(",;)")
        if kl in ("s", "t", "u"):
            mand[kl] = v_clean
        elif kl in ("mu", "mu_r"):
            mu_r = v_clean
        elif kl in ("xi", "xi_q"):
            xi_q = v_clean
        elif kl == "working_digits":
            working_digits = int(v_clean)
        elif kl == "target_digits":
            explicit_target_digits = int(v_clean)

    # Extract explicit coupling order if stated like O(alpha^2 alpha_s^1), O(alpha_s^2), O(alpha_s^2 * alpha^1)
    born_pair = CouplingOrderPair(alpha=1, alpha_s=0)
    virtual_orders: list[CouplingOrderPair] = []
    for cm in _COUPLING_ORDER_RE.finditer(lower):
        g_a1, g_has_as1, g_as1, g_as2, g_has_a2, g_a2 = cm.groups()
        if cm.group(0).startswith("alpha_s"):
            b_val = g_as2 or "1"
            if g_has_a2 is not None:
                a_val: int | str = g_a2 or "1"
            else:
                b_frac = Fraction(b_val)
                l_frac = Fraction(loop_order)
                if loop_order >= 1 and b_frac <= l_frac:
                    rem = Fraction(1) + l_frac - b_frac
                    a_val = int(rem.numerator) if rem.denominator == 1 else f"{rem.numerator}/{rem.denominator}"
                else:
                    a_val = "0"
                    if b_frac >= l_frac:
                        b0 = b_frac - l_frac
                        born_pair = CouplingOrderPair(
                            alpha=0,
                            alpha_s=int(b0.numerator) if b0.denominator == 1 else f"{b0.numerator}/{b0.denominator}",
                        )
            pair = CouplingOrderPair(alpha=a_val, alpha_s=b_val)
            if pair not in virtual_orders:
                virtual_orders.append(pair)
        elif g_a1 is not None or g_has_as1 is not None:
            a_val = g_a1 or "1"
            b_val = (g_as1 or "1") if g_has_as1 is not None else "0"
            pair = CouplingOrderPair(alpha=a_val, alpha_s=b_val)
            if pair not in virtual_orders:
                virtual_orders.append(pair)

    chosen_target_digits = (
        explicit_target_digits if explicit_target_digits is not None else min(60, working_digits)
    )
    spec_payload: dict[str, Any] = {
        "reaction": ReactionSpec(initial=initial_tokens, final=final_tokens).model_dump(mode="json"),
        "perturbative_order": PerturbativeOrderSpec(
            loop_order=loop_order,
            amplitude_coupling_order=AmplitudeCouplingOrderSpec(
                born=born_pair,
                virtual=virtual_orders,
            ),
            include_reducible_1pr=include_1pr,
            include_counterterms=include_ct,
        ).model_dump(mode="json"),
        "model": ModelSpec().model_dump(mode="json"),
        "physics_scheme": PhysicsSchemeSpec(
            quantum_gauge_xi=xi_q,
            renormalization_scale_GeV=mu_r,
        ).model_dump(mode="json"),
        "kinematics": KinematicsSpec(mandelstam_point=mand).model_dump(mode="json"),
        "backend": BackendSpec(name="default").model_dump(mode="json"),
        "precision_policy": PrecisionPolicySpec(
            working_digits=working_digits,
            target_digits=chosen_target_digits,
        ).model_dump(mode="json"),
    }
    if overrides:
        for k, v in overrides.items():
            if isinstance(v, Mapping) and isinstance(spec_payload.get(k), dict):
                spec_payload[k] = {**spec_payload[k], **dict(v)}
            else:
                spec_payload[k] = v
    return ProcessCalculationSpec.model_validate(spec_payload)


# ---------------------------------------------------------------------------
# Universal Process Compiler Orchestrator
# ---------------------------------------------------------------------------
class UniversalProcessCompiler:
    """Backend-agnostic process compiler producing immutable 4-piece Canonical Amplitude IR."""

    def __init__(
        self,
        workspace_root: str | Path,
        *,
        backend: AmplitudeBackend | None = None,
        backend_name: str = "default",
        backend_kwargs: Mapping[str, Any] | None = None,
    ) -> None:
        self.workspace = Workspace(workspace_root)
        self.root = self.workspace.root
        self._injected_backend = backend is not None
        if backend is not None:
            self.backend = backend
        else:
            kwargs = {"workspace_root": self.root, **dict(backend_kwargs or {})}
            self.backend = get_backend(backend_name, **kwargs)

    def _resolve_backend(self, spec: ProcessCalculationSpec) -> AmplitudeBackend:
        if self._injected_backend:
            return self.backend
        req_name = spec.backend.name.strip().lower()
        if req_name in ("default", self.backend.backend_name.lower()):
            return self.backend
        return get_backend(req_name, workspace_root=self.root)

    def discover(
        self,
        spec_or_path: ProcessCalculationSpec | Mapping[str, Any] | str | Path,
        work_dir: str | Path,
        *,
        attempt: str = "v1",
    ) -> DiscoveryPartitionResult:
        spec = load_process_spec(spec_or_path)
        backend = self._resolve_backend(spec)
        out_dir = self.workspace.directory(work_dir)
        spec.to_json_file(out_dir / "process_calculation_spec_v2.json")
        res = backend.discover_and_partition(spec, out_dir, attempt=attempt)
        verify_topology_closure(res.manifest)
        return res

    def compile(
        self,
        spec_or_path: ProcessCalculationSpec | Mapping[str, Any] | str | Path,
        work_dir: str | Path,
        *,
        subsector_ids: Sequence[str] | None = None,
        attempt: str = "v1",
        resume_interferences_dir: Path | None = None,
        resume_interferences_dirs: Sequence[Path] | None = None,
        resume_step_b_dir: Path | None = None,
    ) -> CanonicalIRBundle:
        """Execute all 4 AmplitudeBackend stages and verify closure, immutability, zero leakage, and roundtrip."""
        spec = load_process_spec(spec_or_path)
        backend = self._resolve_backend(spec)
        out_dir = self.workspace.directory(work_dir)
        spec_file = spec.to_json_file(out_dir / "process_calculation_spec_v2.json")

        discovery = backend.discover_and_partition(spec, out_dir, attempt=attempt)
        verify_topology_closure(discovery.manifest)

        born = backend.compute_born_reference(spec, discovery, out_dir, attempt=attempt)

        upstream_before_interf = snapshot_file_hashes([spec_file, discovery.manifest_path, born.report_path])
        scalar_kwargs: dict[str, Any] = {"subsector_ids": subsector_ids, "attempt": attempt}
        if resume_interferences_dir is not None:
            scalar_kwargs["resume_interferences_dir"] = resume_interferences_dir
        if resume_interferences_dirs is not None:
            scalar_kwargs["resume_interferences_dirs"] = list(resume_interferences_dirs)
        if resume_step_b_dir is not None:
            scalar_kwargs["resume_step_b_dir"] = resume_step_b_dir
        scalar = backend.compute_scalar_interferences(
            spec,
            discovery,
            born,
            out_dir,
            **scalar_kwargs,
        )
        verify_upstream_immutability(upstream_before_interf)

        fams = backend.export_families_and_targets(spec, scalar, out_dir)
        verify_upstream_immutability(upstream_before_interf)

        return CanonicalIRBundle(
            spec=spec,
            ir_root_dir=out_dir,
            discovery=discovery,
            born=born,
            scalar_interferences=scalar,
            families_and_targets=fams,
        )

    def verify_idempotent_scalar_interferences(
        self,
        spec: ProcessCalculationSpec,
        discovery: DiscoveryPartitionResult,
        born: BornReferenceResult,
        work_dir_a: str | Path,
        work_dir_b: str | Path,
        *,
        subsector_ids: Sequence[str] | None = None,
        attempt_a: str = "idem-a",
        attempt_b: str = "idem-b",
    ) -> dict[str, Any]:
        """Run ``compute_scalar_interferences`` + ``export_families_and_targets`` twice and assert
        zero upstream mutation + byte-for-byte identical SHA-256 across all canonical IR outputs."""
        backend = self._resolve_backend(spec)
        dir_a = self.workspace.directory(work_dir_a)
        dir_b = self.workspace.directory(work_dir_b)

        upstream_paths: list[Path] = [discovery.manifest_path, born.report_path]
        if born.born_expression_path is not None:
            upstream_paths.append(born.born_expression_path)
        upstream_before = snapshot_file_hashes(upstream_paths)

        sc_a = backend.compute_scalar_interferences(
            spec, discovery, born, dir_a, subsector_ids=subsector_ids, attempt=attempt_a
        )
        fam_a = backend.export_families_and_targets(spec, sc_a, dir_a)
        immut_after_a = verify_upstream_immutability(upstream_before)

        sc_b = backend.compute_scalar_interferences(
            spec, discovery, born, dir_b, subsector_ids=subsector_ids, attempt=attempt_b
        )
        fam_b = backend.export_families_and_targets(spec, sc_b, dir_b)
        immut_after_b = verify_upstream_immutability(upstream_before)

        hashes_a = {
            **sc_a.sha256_by_relpath,
            "canonical_families.json": fam_a.families_sha256,
            "canonical_targets.json": fam_a.targets_sha256,
        }
        hashes_b = {
            **sc_b.sha256_by_relpath,
            "canonical_families.json": fam_b.families_sha256,
            "canonical_targets.json": fam_b.targets_sha256,
        }
        mismatches = [
            {"relpath": k, "sha256_run_a": hashes_a.get(k), "sha256_run_b": hashes_b.get(k)}
            for k in sorted(set(hashes_a) | set(hashes_b))
            if hashes_a.get(k) != hashes_b.get(k)
        ]

        return {
            "passed": (
                len(mismatches) == 0
                and len(hashes_a) > 0
                and immut_after_a["passed"]
                and immut_after_b["passed"]
            ),
            "compared_file_count": len(hashes_a),
            "mismatches": mismatches,
            "hashes_run_a": hashes_a,
            "hashes_run_b": hashes_b,
            "upstream_immutability_after_a": immut_after_a,
            "upstream_immutability_after_b": immut_after_b,
            "job_ids": [jid for jid in (sc_a.job_id, sc_b.job_id) if jid],
            "run_a_scalar": sc_a,
            "run_a_families": fam_a,
        }


# ---------------------------------------------------------------------------
# G1-1 Static Anti-Hardcoding, Zero-Legacy-Model & Zero-Backend-Leakage Audit
# ---------------------------------------------------------------------------
def _strip_python_comments_and_docstrings_for_code_scan(source: str) -> list[dict[str, Any]]:
    """Inspect Python AST for any hardcoded process-name branching, equality, or dispatch."""
    tree = ast.parse(source)
    hits: list[dict[str, Any]] = []
    seen_keys: set[tuple[int, str, str, str]] = set()

    def _const_strings(node: ast.AST | None) -> list[str]:
        if node is None:
            return []
        vals: list[str] = []
        for sub in ast.walk(node):
            if isinstance(sub, ast.Constant) and isinstance(sub.value, str):
                vals.append(sub.value)
        return vals

    def _record_from_expr(owner: ast.AST, expr: ast.AST | None) -> None:
        for s in _const_strings(expr):
            sl = s.lower()
            for slug in _FORBIDDEN_PROCESS_SLUGS:
                if slug in sl:
                    lineno = getattr(expr, "lineno", None) or getattr(owner, "lineno", 0)
                    ntype = type(owner).__name__
                    key = (lineno, ntype, slug, s[:120])
                    if key not in seen_keys:
                        seen_keys.add(key)
                        hits.append(
                            {
                                "line": lineno,
                                "node_type": ntype,
                                "matched_slug": slug,
                                "literal": s[:120],
                            }
                        )

    for node in ast.walk(tree):
        if isinstance(node, (ast.If, ast.IfExp)):
            _record_from_expr(node, node.test)
        elif isinstance(node, ast.Compare):
            _record_from_expr(node, node.left)
            for comp in node.comparators:
                _record_from_expr(node, comp)
        elif isinstance(node, ast.Match):
            _record_from_expr(node, node.subject)
            for case in node.cases:
                _record_from_expr(node, case.pattern)
                _record_from_expr(node, case.guard)
        elif isinstance(node, ast.Dict):
            for k in node.keys:
                _record_from_expr(node, k)
        elif isinstance(node, ast.Subscript):
            _record_from_expr(node, node.slice)
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in ("get", "setdefault", "pop", "__getitem__", "__contains__")
            and node.args
        ):
            _record_from_expr(node, node.args[0])
    return hits


def run_ws1_static_audit(repo_root: str | Path = REPO_ROOT) -> dict[str, Any]:
    """Execute Gate G1-1 static audit across all WS-1 modules and Wolfram scripts."""
    root = Path(repo_root).resolve()

    core_python_files = [
        root / "src/hep_agent/process_spec.py",
        root / "src/hep_agent/process_compiler.py",
        root / "src/hep_agent/backends/base.py",
        root / "src/hep_agent/backends/__init__.py",
    ]
    adapter_python_files = [
        root / "src/hep_agent/backends/abiss/__init__.py",
        root / "src/hep_agent/backends/abiss/backend.py",
    ]
    wolfram_files = sorted((root / "fixtures/process_compiler").glob("*.wl*"))
    all_ws1_code_files = core_python_files + adapter_python_files + wolfram_files

    missing_files = [str(p.relative_to(root)) for p in all_ws1_code_files if not p.is_file()]

    legacy_model_hits: list[dict[str, Any]] = []
    backend_leakage_hits: list[dict[str, Any]] = []
    process_branch_hits: list[dict[str, Any]] = []
    hardcoded_symbol_hits: list[dict[str, Any]] = []

    backend_leak_patterns = (
        re.compile(re.escape(_TOK_BACKEND_CTX) + r"`", re.IGNORECASE),
        re.compile(r"\b" + re.escape(_TOK_BACKEND_INT) + r"\b"),
        re.compile(r"\b" + re.escape(_TOK_BACKEND_PROP) + r"\b"),
        re.compile(r"\b" + re.escape(_TOK_BACKEND_CTX) + r"`Private`", re.IGNORECASE),
        re.compile(r"\b" + re.escape(_TOK_BACKEND_CTX) + r"`d\b", re.IGNORECASE),
    )
    hardcoded_patterns = (
        re.compile(r"\b" + re.escape(_TOK_FERMION_LOC) + r"\b"),
        re.compile(r"\b" + re.escape(_TOK_CANON_PROC_MAP) + r"\b"),
    )
    legacy_re = re.compile(re.escape(_TOK_LEGACY_MODEL), re.IGNORECASE)

    for p in all_ws1_code_files:
        if not p.is_file():
            continue
        rel = str(p.relative_to(root))
        txt = p.read_text(encoding="utf-8")

        # 1. Zero legacy model references across ALL WS-1 files
        for lineno, line in enumerate(txt.splitlines(), start=1):
            if legacy_re.search(line):
                legacy_model_hits.append({"file": rel, "line": lineno, "preview": line.strip()[:140]})

        # 2. Zero hardcoded particle locators or static process tables across ALL WS-1 files
        for pat in hardcoded_patterns:
            for lineno, line in enumerate(txt.splitlines(), start=1):
                if pat.search(line):
                    hardcoded_symbol_hits.append(
                        {"file": rel, "line": lineno, "pattern": pat.pattern, "preview": line.strip()[:140]}
                    )

        # 3. Zero process-name branches in Python AST and Wolfram code
        if p.suffix == ".py":
            for h in _strip_python_comments_and_docstrings_for_code_scan(txt):
                process_branch_hits.append({"file": rel, **h})
        else:
            wl_code = _strip_wl_comments(txt)
            for lineno, line in enumerate(wl_code.splitlines(), start=1):
                stripped = line.strip()
                if not stripped:
                    continue
                ll = stripped.lower()
                for slug in _FORBIDDEN_PROCESS_SLUGS:
                    if re.search(r'(?:"' + re.escape(slug) + r'"|\b' + re.escape(slug) + r'\b)', ll):
                        process_branch_hits.append(
                            {"file": rel, "line": lineno, "matched_slug": slug, "preview": stripped[:140]}
                        )

    # 4. Zero ABISS leakage outside backends/abiss/ (check core_python_files)
    for p in core_python_files:
        if not p.is_file():
            continue
        rel = str(p.relative_to(root))
        txt = p.read_text(encoding="utf-8")
        for pat in backend_leak_patterns:
            for lineno, line in enumerate(txt.splitlines(), start=1):
                if pat.search(line):
                    backend_leakage_hits.append(
                        {"file": rel, "line": lineno, "pattern": pat.pattern, "preview": line.strip()[:140]}
                    )

    # 5. Also verify all 5 declarative JSON specs contain zero legacy model references
    spec_files = sorted((root / "fixtures/process_compiler/specs").glob("*.json"))
    for sp in spec_files:
        rel = str(sp.relative_to(root))
        txt = sp.read_text(encoding="utf-8")
        if legacy_re.search(txt):
            legacy_model_hits.append({"file": rel, "line": 0, "preview": "legacy model ref in spec"})

    passed = (
        len(missing_files) == 0
        and len(legacy_model_hits) == 0
        and len(backend_leakage_hits) == 0
        and len(process_branch_hits) == 0
        and len(hardcoded_symbol_hits) == 0
        and len(wolfram_files) >= 5
        and len(spec_files) >= 5
    )

    return {
        "schema_version": SCHEMA_WS1_STATIC_AUDIT,
        "gate": "G1-1",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "passed": passed,
        "files_scanned": [str(p.relative_to(root)) for p in all_ws1_code_files if p.is_file()],
        "spec_files_scanned": [str(p.relative_to(root)) for p in spec_files],
        "missing_files": missing_files,
        "checks": {
            "zero_process_name_branches": len(process_branch_hits) == 0,
            "zero_hardcoded_locators_or_catalogs": len(hardcoded_symbol_hits) == 0,
            "zero_legacy_model_references": len(legacy_model_hits) == 0,
            "zero_backend_private_leakage_outside_adapter": len(backend_leakage_hits) == 0,
            "all_core_and_wolfram_files_present": len(missing_files) == 0 and len(wolfram_files) >= 5,
        },
        "hits": {
            "process_branch_hits": process_branch_hits,
            "hardcoded_symbol_hits": hardcoded_symbol_hits,
            "legacy_model_hits": legacy_model_hits,
            "backend_leakage_hits": backend_leakage_hits,
        },
    }


# ---------------------------------------------------------------------------
# G1-NC Mandatory Negative Controls (NC-1A & NC-1B)
# ---------------------------------------------------------------------------
def run_nc1a_missing_diagram_closure_control(manifest: Mapping[str, Any]) -> dict[str, Any]:
    """NC-1A: Delete 1 diagram from a verified manifest and assert TopologyClosureError red light."""
    baseline = verify_topology_closure(manifest)
    mutated = copy.deepcopy(dict(manifest))
    target_sub = next(
        (sub for sub in mutated.get("subsectors", []) if int(sub.get("diagram_count", 0)) >= 1),
        None,
    )
    if target_sub is None:
        raise ValueError("Cannot execute NC-1A: manifest contains no non-empty subsector")

    removed_index = target_sub["diagram_indices"].pop()
    target_sub["diagram_count"] = len(target_sub["diagram_indices"])

    triggered = False
    exc_type = None
    exc_msg = None
    try:
        verify_topology_closure(mutated)
    except TopologyClosureError as exc:
        triggered = True
        exc_type = type(exc).__name__
        exc_msg = str(exc)

    return {
        "control_id": "NC-1A",
        "description": "Delete 1 diagram from a verified subsector partition -> must trigger topology closure red light",
        "baseline_closure_passed": baseline["passed"],
        "mutated_subsector_id": target_sub["subsector_id"],
        "removed_diagram_index": removed_index,
        "triggered_red_light": triggered,
        "exception_type": exc_type,
        "exception_message": exc_msg,
    }


def run_nc1b_corrupted_propagator_mass_control(
    bundle: CanonicalFamilyBundle,
    *,
    live_verifier: Any | None = None,
    work_dir: Path | None = None,
) -> dict[str, Any]:
    """NC-1B: Mutate 1 active propagator mass in canonical_families.json and assert IR roundtrip red light."""
    baseline_py = verify_family_bundle_propagator_roundtrip(bundle, bundle)

    mutated_families: list[CanonicalFamilySpec] = []
    mutated_info: dict[str, Any] = {}
    did_mutate = False

    for fam in bundle.families:
        if not did_mutate:
            # Pick a propagator slot that is active (exponent != 0) in at least one target!
            active_slots: set[int] = set()
            for t_list in fam.targets_by_d0.values():
                for idx_vec in t_list:
                    for slot, exp in enumerate(idx_vec):
                        if exp != 0:
                            active_slots.add(slot)
            chosen_slot = min(active_slots) if active_slots else 0
            orig_prop = fam.propagators[chosen_slot]
            wrong_mass = "mw" if orig_prop.mass != "mw" else "mz"
            new_props = list(fam.propagators)
            new_props[chosen_slot] = PropagatorDef(
                momentum=orig_prop.momentum,
                mass=wrong_mass,
                sign=orig_prop.sign,
            )
            mutated_families.append(
                CanonicalFamilySpec(
                    family_id=fam.family_id,
                    kira_topology=fam.kira_topology,
                    loop_momenta=fam.loop_momenta,
                    external_momenta=fam.external_momenta,
                    momentum_conservation=fam.momentum_conservation,
                    scalar_product_rules=fam.scalar_product_rules,
                    propagators=tuple(new_props),
                    dimension_channels_active=fam.dimension_channels_active,
                    kinematic_point=fam.kinematic_point,
                    kinematic_point_group=fam.kinematic_point_group,
                    family_group=fam.family_group,
                    mass_values=fam.mass_values,
                    masters_by_d0=fam.masters_by_d0,
                    targets_by_d0=fam.targets_by_d0,
                    scaling_by_d0=fam.scaling_by_d0,
                    source_card_path=fam.source_card_path,
                )
            )
            mutated_info = {
                "family_id": fam.family_id,
                "propagator_slot": chosen_slot,
                "momentum": orig_prop.momentum,
                "original_mass": orig_prop.mass,
                "corrupted_mass": wrong_mass,
            }
            did_mutate = True
        else:
            mutated_families.append(fam)

    if not did_mutate:
        raise ValueError("Cannot execute NC-1B: bundle has 0 families")

    mutated_bundle = CanonicalFamilyBundle(
        families=tuple(mutated_families),
        targets_metadata=bundle.targets_metadata,
        kira_rules_by_family=bundle.kira_rules_by_family,
    )

    py_triggered = False
    py_exc_type = None
    py_exc_msg = None
    try:
        verify_family_bundle_propagator_roundtrip(mutated_bundle, bundle)
    except CanonicalIRRoundtripError as exc:
        py_triggered = True
        py_exc_type = type(exc).__name__
        py_exc_msg = str(exc)

    live_result: dict[str, Any] | None = None
    if live_verifier is not None and work_dir is not None:
        mut_dir = Path(work_dir) / "nc1b_mutated_ir"
        mut_fam_path, _ = mutated_bundle.write_to_dir(mut_dir)
        live_triggered = False
        live_exc_type = None
        live_exc_msg = None
        try:
            live_verifier(mut_fam_path)
        except CanonicalIRRoundtripError as exc:
            live_triggered = True
            live_exc_type = type(exc).__name__
            live_exc_msg = str(exc)
        live_result = {
            "mutated_families_path": str(mut_fam_path),
            "triggered_red_light": live_triggered,
            "exception_type": live_exc_type,
            "exception_message": live_exc_msg,
        }

    overall_triggered = py_triggered and (True if live_result is None else bool(live_result["triggered_red_light"]))
    return {
        "control_id": "NC-1B",
        "description": "Corrupt 1 active propagator mass in canonical_families.json -> must trigger IR roundtrip red light",
        "baseline_roundtrip_passed": baseline_py["passed"],
        "mutation": mutated_info,
        "python_verifier": {
            "triggered_red_light": py_triggered,
            "exception_type": py_exc_type,
            "exception_message": py_exc_msg,
        },
        "wolfram_live_verifier": live_result,
        "triggered_red_light": overall_triggered,
    }


__all__ = [
    "SCHEMA_WS1_NEGATIVE_CONTROLS",
    "SCHEMA_WS1_STATIC_AUDIT",
    "UniversalProcessCompiler",
    "load_process_spec",
    "parse_process_spec_from_text",
    "run_nc1a_missing_diagram_closure_control",
    "run_nc1b_corrupted_propagator_mass_control",
    "run_ws1_static_audit",
]
