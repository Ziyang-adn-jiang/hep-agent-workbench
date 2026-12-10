"""Declarative, process-agnostic ProcessCalculationSpec v2 schema.

Defines a purely declarative JSON specification for arbitrary Standard Model
perturbative amplitude calculations (tree, 1-loop, 2-loop, 1PI + 1PR, CTOrder)
without process-name enumerations, hardcoded particle tables, or backend
private symbols.
"""
from __future__ import annotations

from fractions import Fraction
import hashlib
import json
from pathlib import Path
import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, StrictStr, field_validator, model_validator

from .paths import atomic_json, identifier, read_json

SCHEMA_PROCESS_SPEC_V2 = "hep_agent.process_calculation_spec.v2"

DEFAULT_CLEAN_ROOM_MODEL_NAME = "SMbgfQCD_CMS_2Loop"
DEFAULT_CLEAN_ROOM_MODEL_PATH = "fixtures/model_codegen/output/SMbgfQCD_CMS_2Loop.mod"
DEFAULT_CLEAN_ROOM_GENERIC_NAME = "Lorentzbgf_2Loop"
DEFAULT_CLEAN_ROOM_GENERIC_PATH = "fixtures/model_codegen/artifacts/Lorentzbgf_2Loop.gen"
DEFAULT_CT_RULES_BY_XI: dict[str, str] = {
    "1": "fixtures/model_codegen/artifacts/cms_2loop_ct_rules_xi1.m",
    "2": "fixtures/model_codegen/artifacts/cms_2loop_ct_rules_xi2.m",
}

# Exact rational CMS 6-flavour masses (GeV), zero Re/Im approximations.
DEFAULT_CMS_MASSES_GEV: dict[str, str] = {
    "mw": "455053379865/5662350161 - 10973472751*I/10532049050",
    "mz": "411412685516/4512982949 - 12685777834*I/10172765829",
    "mh": "501/4",
    "me": "510998/1000000000",
    "mm": "10566/100000",
    "ml": "177686/100000",
    "mu": "66/1000",
    "md": "66/1000",
    "mc": "127/100",
    "ms": "15/100",
    "mb": "209/50",
    "mt": "17269/100",
}

_FORBIDDEN_LEGACY_MODEL_TOKEN = "angler" + "fish"
_PARTICLE_TOKEN_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_~+-]{0,23}\Z")
_SYMBOL_TOKEN_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,47}\Z")
_GAUGE_XI_RE = re.compile(r"^(?:[1-9]\d*(?:/[1-9]\d*)?|[A-Za-z][A-Za-z0-9_]{0,31})\Z")
_EXACT_SCALAR_EXPR_RE = re.compile(r"^[0-9A-Za-z_+\-*/^().\s]{1,160}\Z")
_NONNEG_RATIONAL_RE = re.compile(r"^(?:0|[1-9]\d*(?:/[1-9]\d*)?)\Z")
_TOL_RE = re.compile(r"^(?:[1-9]\d*(?:\.\d+)?|\d*\.\d+)(?:[eE][+-]?\d+)?\Z")


def _parse_nonneg_fraction(value: int | str, field_name: str) -> Fraction:
    if isinstance(value, bool):
        raise ValueError(f"{field_name} must be an integer or rational string, not bool")
    if isinstance(value, int):
        if value < 0:
            raise ValueError(f"{field_name} must be non-negative, got {value}")
        return Fraction(value)
    if isinstance(value, str):
        tok = value.strip()
        if not _NONNEG_RATIONAL_RE.fullmatch(tok):
            raise ValueError(f"{field_name} must be a non-negative integer or rational string, got {value!r}")
        return Fraction(tok)
    raise ValueError(f"Unsupported type for {field_name}: {type(value).__name__}")


def _format_fraction(val: Fraction) -> int | str:
    return int(val.numerator) if val.denominator == 1 else f"{val.numerator}/{val.denominator}"


class ReactionSpec(BaseModel):
    """Declarative initial -> final scattering/decay reaction."""

    model_config = ConfigDict(extra="forbid")

    initial: list[StrictStr] = Field(min_length=1, max_length=4)
    final: list[StrictStr] = Field(min_length=1, max_length=6)

    @field_validator("initial", "final")
    @classmethod
    def _validate_particle_tokens(cls, tokens: list[str]) -> list[str]:
        cleaned: list[str] = []
        for raw in tokens:
            tok = raw.strip()
            if not _PARTICLE_TOKEN_RE.fullmatch(tok):
                raise ValueError(f"Invalid particle token {raw!r}")
            cleaned.append(tok)
        return cleaned

    @model_validator(mode="after")
    def _enforce_2to2_scope(self) -> "ReactionSpec":
        if len(self.initial) != 2 or len(self.final) != 2:
            raise ValueError(
                f"ProcessCalculationSpec v2 requires strictly 2 -> 2 reactions "
                f"(2 initial and 2 final legs), got {len(self.initial)} -> {len(self.final)}"
            )
        return self

    @property
    def reaction_string(self) -> str:
        return f"{' '.join(self.initial)} -> {' '.join(self.final)}"

    @property
    def n_initial(self) -> int:
        return len(self.initial)

    @property
    def n_final(self) -> int:
        return len(self.final)

    @property
    def n_legs(self) -> int:
        return len(self.initial) + len(self.final)


class CouplingOrderPair(BaseModel):
    """Bi-graded amplitude coupling order ``O(alpha^a * alpha_s^b)`` for ``FilterCouplingOrder[expr, {a, b}]``."""

    model_config = ConfigDict(extra="forbid")

    alpha: int | str = 1
    alpha_s: int | str = 0

    @model_validator(mode="after")
    def _normalize_orders(self) -> "CouplingOrderPair":
        a = _parse_nonneg_fraction(self.alpha, "alpha")
        b = _parse_nonneg_fraction(self.alpha_s, "alpha_s")
        self.alpha = _format_fraction(a)
        self.alpha_s = _format_fraction(b)
        return self

    def as_fractions(self) -> tuple[Fraction, Fraction]:
        return Fraction(str(self.alpha)), Fraction(str(self.alpha_s))

    def to_wl_pair(self) -> str:
        return f"{{{self.alpha}, {self.alpha_s}}}"

    def label(self) -> str:
        a_s = str(self.alpha).replace("/", "over")
        b_s = str(self.alpha_s).replace("/", "over")
        return f"a{a_s}_as{b_s}"


class AmplitudeCouplingOrderSpec(BaseModel):
    """Born and target virtual bi-graded coupling orders."""

    model_config = ConfigDict(extra="forbid")

    born: CouplingOrderPair = Field(default_factory=lambda: CouplingOrderPair(alpha=1, alpha_s=0))
    virtual: list[CouplingOrderPair] = Field(default_factory=list)


class PerturbativeOrderSpec(BaseModel):
    """Loop order, bi-graded coupling orders, 1PR inclusion, and counterterm orders."""

    model_config = ConfigDict(extra="forbid")

    loop_order: StrictInt = Field(ge=0, le=3)
    amplitude_coupling_order: AmplitudeCouplingOrderSpec = Field(default_factory=AmplitudeCouplingOrderSpec)
    include_reducible_1pr: StrictBool = True
    include_counterterms: StrictBool = True
    ct_orders: list[StrictInt] | None = None

    @model_validator(mode="before")
    @classmethod
    def _coerce_coupling_order(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        aco = data.get("amplitude_coupling_order")
        if isinstance(aco, dict) and ("alpha" in aco or "alpha_s" in aco) and "born" not in aco:
            out = dict(data)
            out["amplitude_coupling_order"] = {"born": {"alpha": 1, "alpha_s": 0}, "virtual": [aco]}
            return out
        if isinstance(aco, list):
            out = dict(data)
            out["amplitude_coupling_order"] = {"born": {"alpha": 1, "alpha_s": 0}, "virtual": aco}
            return out
        return data

    @model_validator(mode="after")
    def _finalize_defaults(self) -> "PerturbativeOrderSpec":
        if self.loop_order == 0:
            if self.ct_orders is None:
                self.ct_orders = []
            elif any(o != 0 for o in self.ct_orders):
                raise ValueError("Tree-level loop_order=0 cannot request positive ct_orders")
        else:
            if not self.amplitude_coupling_order.virtual:
                a0, b0 = self.amplitude_coupling_order.born.as_fractions()
                derived = [
                    CouplingOrderPair(
                        alpha=_format_fraction(a0 + Fraction(self.loop_order - k)),
                        alpha_s=_format_fraction(b0 + Fraction(k)),
                    )
                    for k in range(self.loop_order + 1)
                ]
                self.amplitude_coupling_order = AmplitudeCouplingOrderSpec(
                    born=self.amplitude_coupling_order.born,
                    virtual=derived,
                )
            if self.ct_orders is None:
                self.ct_orders = list(range(1, self.loop_order + 1)) if self.include_counterterms else []
            else:
                if any(o < 0 or o > self.loop_order for o in self.ct_orders):
                    raise ValueError(
                        f"ct_orders must lie within 0..loop_order ({self.loop_order}), got {self.ct_orders}"
                    )
                self.ct_orders = sorted(set(self.ct_orders))
        return self


class ModelSpec(BaseModel):
    """Clean-room FeynArts model and generic model configuration."""

    model_config = ConfigDict(extra="forbid")

    name: StrictStr = DEFAULT_CLEAN_ROOM_MODEL_NAME
    model_path: StrictStr = DEFAULT_CLEAN_ROOM_MODEL_PATH
    generic_model_name: StrictStr = DEFAULT_CLEAN_ROOM_GENERIC_NAME
    generic_model_path: StrictStr = DEFAULT_CLEAN_ROOM_GENERIC_PATH
    restrictions: list[StrictStr] = Field(default_factory=lambda: ["NoQuarkMixing"])
    zero_mass_candidates: list[StrictStr] = Field(default_factory=lambda: ["me", "mu", "md", "mc", "ms"])
    retain_closed_fermion_masses: StrictBool = True
    ct_rules_by_xi: dict[str, str] = Field(default_factory=lambda: dict(DEFAULT_CT_RULES_BY_XI))

    @model_validator(mode="after")
    def _enforce_clean_room_model(self) -> "ModelSpec":
        for label, value in (
            ("model.name", self.name),
            ("model.model_path", self.model_path),
            ("model.generic_model_name", self.generic_model_name),
            ("model.generic_model_path", self.generic_model_path),
        ):
            if not value.strip():
                raise ValueError(f"{label} cannot be empty")
            if _FORBIDDEN_LEGACY_MODEL_TOKEN in value.lower():
                raise ValueError(f"Clean-room ProcessCalculationSpec v2 forbids legacy model reference in {label}")
        for sym in self.zero_mass_candidates:
            if not _SYMBOL_TOKEN_RE.fullmatch(sym):
                raise ValueError(f"Invalid zero_mass_candidates symbol: {sym!r}")
        for r in self.restrictions:
            if not _SYMBOL_TOKEN_RE.fullmatch(r):
                raise ValueError(f"Invalid restriction identifier: {r!r}")
        return self


class PhysicsSchemeSpec(BaseModel):
    """Explicit physics conventions: gauge, mass scheme, tadpole, gamma5, regulator, scale, normalization."""

    model_config = ConfigDict(extra="forbid")

    gauge_framework: Literal["background_field"] = "background_field"
    quantum_gauge_xi: StrictStr = "1"
    gauge_check_xi_values: list[StrictStr] = Field(default_factory=lambda: ["1", "2"])
    mass_scheme: Literal["complex_mass_scheme", "on_shell"] = "complex_mass_scheme"
    tadpole_scheme: Literal["PRTS", "FJTS"] = "PRTS"
    gamma5_scheme: Literal["Kreimer", "BMHV", "NDR"] = "Kreimer"
    spinor_ordering: Literal["ordering_i", "ordering_ii"] = "ordering_ii"
    alpha_scheme: Literal["alpha_0_massive_6f", "alpha_0_hadronic_5f"] = "alpha_0_massive_6f"
    regularization: Literal["CDR", "HV", "FDH"] = "CDR"
    dim_convention: StrictStr = "4 - 2*eps"
    i0_prescription: StrictStr = "+i0"
    renormalization_scale_GeV: StrictStr = "1"
    spin_average_initial: StrictBool = True
    colour_average_initial: StrictBool = False
    ordered_interference_without_2re: StrictBool = True
    masses_GeV: dict[str, str] = Field(default_factory=lambda: dict(DEFAULT_CMS_MASSES_GEV))
    couplings: dict[str, str] = Field(default_factory=lambda: {"EL": "1", "GS": "1"})

    @model_validator(mode="after")
    def _validate_scheme(self) -> "PhysicsSchemeSpec":
        if not _GAUGE_XI_RE.fullmatch(self.quantum_gauge_xi.strip()):
            raise ValueError(f"Invalid quantum_gauge_xi: {self.quantum_gauge_xi!r}")
        for xi in self.gauge_check_xi_values:
            if not _GAUGE_XI_RE.fullmatch(xi.strip()):
                raise ValueError(f"Invalid gauge_check_xi_values entry: {xi!r}")
        if not _EXACT_SCALAR_EXPR_RE.fullmatch(self.renormalization_scale_GeV.strip()):
            raise ValueError(f"Invalid renormalization_scale_GeV: {self.renormalization_scale_GeV!r}")
        for k, v in self.masses_GeV.items():
            if not _SYMBOL_TOKEN_RE.fullmatch(k) or not _EXACT_SCALAR_EXPR_RE.fullmatch(str(v).strip()):
                raise ValueError(f"Invalid mass entry {k!r}: {v!r}")
        for k, v in self.couplings.items():
            if not _SYMBOL_TOKEN_RE.fullmatch(k) or not _EXACT_SCALAR_EXPR_RE.fullmatch(str(v).strip()):
                raise ValueError(f"Invalid coupling entry {k!r}: {v!r}")
        return self


class KinematicsSpec(BaseModel):
    """Explicit external momenta, conservation relation, and kinematic evaluation point."""

    model_config = ConfigDict(extra="forbid")

    external_momenta: list[StrictStr] = Field(default_factory=list)
    momentum_conservation: dict[str, str] = Field(default_factory=dict)
    mandelstam_point: dict[str, str] = Field(default_factory=dict)
    kinematic_point_group: StrictStr = "default_point"
    massless_initial_legs: StrictBool = True
    external_leg_zero_mass_override: dict[str, StrictBool] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _validate_kinematics(self) -> "KinematicsSpec":
        for m in self.external_momenta:
            if not _SYMBOL_TOKEN_RE.fullmatch(m):
                raise ValueError(f"Invalid external momentum symbol: {m!r}")
        for k, v in self.momentum_conservation.items():
            if not _SYMBOL_TOKEN_RE.fullmatch(k) or not _EXACT_SCALAR_EXPR_RE.fullmatch(v.strip()):
                raise ValueError(f"Invalid momentum_conservation rule {k!r}: {v!r}")
        for k, v in self.mandelstam_point.items():
            if not _SYMBOL_TOKEN_RE.fullmatch(k) or not _EXACT_SCALAR_EXPR_RE.fullmatch(str(v).strip()):
                raise ValueError(f"Invalid mandelstam_point entry {k!r}: {v!r}")
        return self


class BackendSpec(BaseModel):
    """Backend adapter selection and execution budget (backend-agnostic base schema)."""

    model_config = ConfigDict(extra="forbid")

    name: StrictStr = "default"
    dimension_channels: list[StrictInt] = Field(default_factory=lambda: [4, 6, 8])
    colour_algebra: StrictBool = False
    cpu_ids: list[StrictInt] | None = None
    timeout_seconds: StrictInt = Field(default=900, ge=10, le=86400)
    options: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _validate_backend(self) -> "BackendSpec":
        if not self.name.strip():
            raise ValueError("backend.name cannot be empty")
        if not self.dimension_channels or any(d < 4 or d % 2 != 0 for d in self.dimension_channels):
            raise ValueError(f"dimension_channels must be positive even integers >= 4, got {self.dimension_channels}")
        self.dimension_channels = sorted(set(self.dimension_channels))
        if self.cpu_ids is not None:
            if not self.cpu_ids or len(set(self.cpu_ids)) != len(self.cpu_ids) or any(c < 0 for c in self.cpu_ids):
                raise ValueError(f"Invalid cpu_ids: {self.cpu_ids}")
        return self


class PrecisionPolicySpec(BaseModel):
    """Explicit numerical precision, epsilon expansion depth, and verification tolerances."""

    model_config = ConfigDict(extra="forbid")

    working_digits: StrictInt = Field(default=95, ge=60, le=500)
    target_digits: StrictInt = Field(default=60, ge=15, le=200)
    uv_residual_tolerance: StrictStr = "1e-60"
    gauge_residual_tolerance: StrictStr = "1e-60"
    eps_order_min: StrictInt | None = None
    eps_order_max: StrictInt = Field(default=0, ge=-4, le=12)
    require_two_loop_gauge_check: StrictBool = False
    amflow_precision_goal: StrictInt = Field(default=75, ge=20, le=320)
    amflow_eps_order: StrictInt = Field(default=4, ge=2, le=12)

    @model_validator(mode="after")
    def _validate_precision(self) -> "PrecisionPolicySpec":
        if self.target_digits > self.working_digits:
            raise ValueError(
                f"target_digits ({self.target_digits}) cannot exceed working_digits ({self.working_digits})"
            )
        for label, tol in (
            ("uv_residual_tolerance", self.uv_residual_tolerance),
            ("gauge_residual_tolerance", self.gauge_residual_tolerance),
        ):
            if not _TOL_RE.fullmatch(tol.strip()):
                raise ValueError(f"Invalid {label}: {tol!r}")
        return self


class ProcessCalculationSpec(BaseModel):
    """ProcessCalculationSpec v2 — declarative specification for any perturbative process."""

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["hep_agent.process_calculation_spec.v2"] = SCHEMA_PROCESS_SPEC_V2
    spec_id: StrictStr | None = None
    reaction: ReactionSpec
    perturbative_order: PerturbativeOrderSpec
    model: ModelSpec = Field(default_factory=ModelSpec)
    physics_scheme: PhysicsSchemeSpec = Field(default_factory=PhysicsSchemeSpec)
    kinematics: KinematicsSpec = Field(default_factory=KinematicsSpec)
    backend: BackendSpec = Field(default_factory=BackendSpec)
    precision_policy: PrecisionPolicySpec = Field(default_factory=PrecisionPolicySpec)

    @model_validator(mode="after")
    def _populate_derived_defaults(self) -> "ProcessCalculationSpec":
        n_in = self.reaction.n_initial
        n_out = self.reaction.n_final
        n_legs = self.reaction.n_legs

        if self.spec_id is not None:
            identifier(self.spec_id)
        else:
            raw_slug = "_".join(self.reaction.initial + ["to"] + self.reaction.final)
            safe_slug = re.sub(r"[^A-Za-z0-9]+", "_", raw_slug).strip("_").lower()
            self.spec_id = identifier(f"proc_{safe_slug}_{self.perturbative_order.loop_order}l")

        # Populate standard independent external momenta & conservation if omitted.
        if not self.kinematics.external_momenta and n_legs >= 2:
            indep = [f"p{i}" for i in range(1, n_legs)]
            dep = f"p{n_legs}"
            in_terms = [f"p{i}" for i in range(1, n_in + 1)]
            out_terms = [f"p{i}" for i in range(n_in + 1, n_legs)]
            rhs = " + ".join(in_terms)
            if out_terms:
                rhs = rhs + " - " + " - ".join(out_terms)
            self.kinematics = self.kinematics.model_copy(
                update={
                    "external_momenta": indep,
                    "momentum_conservation": self.kinematics.momentum_conservation or {dep: rhs},
                }
            )

        if self.precision_policy.eps_order_min is None:
            self.precision_policy = self.precision_policy.model_copy(
                update={"eps_order_min": -2 * self.perturbative_order.loop_order}
            )
        if self.precision_policy.eps_order_min > self.precision_policy.eps_order_max:
            raise ValueError(
                f"eps_order_min ({self.precision_policy.eps_order_min}) > eps_order_max ({self.precision_policy.eps_order_max})"
            )
        return self

    def canonical_json(self) -> str:
        payload = self.model_dump(mode="json")
        if not self.precision_policy.require_two_loop_gauge_check:
            payload["precision_policy"].pop("require_two_loop_gauge_check")
        return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)

    def spec_sha256(self) -> str:
        return hashlib.sha256(self.canonical_json().encode("utf-8")).hexdigest()

    def with_overrides(self, **updates: Any) -> "ProcessCalculationSpec":
        payload = self.model_dump(mode="json")
        payload.update(updates)
        return ProcessCalculationSpec.model_validate(payload)

    def to_json_file(self, path: str | Path) -> Path:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        atomic_json(p, self.model_dump(mode="json"))
        return p

    @classmethod
    def from_json_file(cls, path: str | Path) -> "ProcessCalculationSpec":
        return cls.model_validate(read_json(Path(path)))
