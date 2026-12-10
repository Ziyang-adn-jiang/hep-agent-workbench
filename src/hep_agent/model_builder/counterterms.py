"""Step 4A: 2-Loop CMS On-Shell LiteRed Counterterm Evaluator Driver.

Drives `fixtures/model_codegen/step4_onshell_litered_ct.wls` inside the confined
`JobRunner` using strictly the clean-room `SMbgfQCD_CMS_2Loop.mod` model.

Capabilities:
- Resolves read-only installations of `LiteRed`, `AMFlow`, `Kira`, `Fermat`,
  `FeynArts`, and `ABISS` without mutating external packages.
- Computes 1-loop (EW + QCD) and 2-loop (mixed O(alpha * alpha_s) and optional
  pure QCD O(alpha_s^2)) self-energies (`Sigma^{AA}`, `Sigma^{AZ}`, `Sigma^{ZZ}`,
  `Sigma^{WW}`, `Sigma^{HH}`, `Sigma^{f}` incl. `1L x 1LCT` insertions) and the
  Higgs tadpole `T^H` under PRTS + CMS (`mu_V^2 = M_V^2 - i M_V Gamma_V`, no `Re`).
- Applies automatic `LiteRed` Frobenius/Taylor expansion in `(k^2 - M^2)^n`
  (`n = 0, 1, 2`) around `k^2 -> mu_V^2`, `k^2 -> m_f^2`, and `k^2 -> 0` to
  cancel spurious `1/(k^2 - M^2)` poles before high-precision (>= 75 working
  digits, >= 70 verified digits) evaluation.
- Exports ABISS-compatible complex counterterm dictionaries for arbitrary
  quantum gauge parameters (`xi_Q = 1`, `xi_Q = 2`, etc.).
"""
from __future__ import annotations

import argparse
import ast
from dataclasses import asdict, dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import sys
from typing import Any, Mapping

import mpmath as mp

from ..analytic_benchmarks import parse_mp
from ..paths import Workspace, atomic_json, identifier, read_json
from ..runner import JobRunner
from .interface import (
    DEFAULT_ABISS_CANDIDATES,
    DEFAULT_FEYNARTS_CANDIDATES,
    DEFAULT_WOLFRAM_KERNEL,
    DEFAULT_WOLFRAM_LICENSE,
    sha256_file,
)

SCHEMA_VERSION = "bgf_cms_2loop.step4.counterterms.v1"

DEFAULT_MODEL_NAME = "SMbgfQCD_CMS_2Loop"
DEFAULT_MODEL_CANDIDATES = (
    "fixtures/model_codegen/output/SMbgfQCD_CMS_2Loop.mod",
    "runtime/model_codegen/step2_3/SMbgfQCD_CMS_2Loop.mod",
)
DEFAULT_GENERIC_CANDIDATES = (
    "fixtures/model_codegen/artifacts/Lorentzbgf_2Loop.gen",
    "runtime/model_codegen/step1/Lorentzbgf_2Loop.gen",
)

DEFAULT_LITERED_CANDIDATES = (
    "vendor/LiteRed2/LiteRed.m",
    "vendor/LiteRed2/LiteRed2026.m",
    "/opt/hep/LiteRed2/LiteRed.m",
    "/opt/hep/LiteRed2/LiteRed2026.m",
)
DEFAULT_AMFLOW_CANDIDATES = (
    "vendor/amflow2_boundary/AMFlow.m",
    "/opt/hep/amflow2/AMFlow.m",
)
DEFAULT_KIRA_CANDIDATES = (
    "vendor/bin/kira_boundary",
    "/opt/hep/kira3/bin/kira",
)
DEFAULT_FERMAT_CANDIDATES = (
    "vendor/bin/fer64",
    "/opt/hep/fermat/fer64",
)
DEFAULT_ORIGINAL_DESOLVER_CANDIDATES = (
    "/opt/hep/amflow2/diffeq_solver/DESolver.m",
)
DEFAULT_ORIGINAL_CPP_LINK_CANDIDATES = (
    "/opt/hep/amflow2/diffeq_solver/link",
)

# Exact rational CMS benchmark parameters (GeV), zero Re[...] approximations.
# mw^2 = (80.358)^2 - i*(80.358)*(2.084), mz^2 = (91.1535)^2 - i*(91.1535)*(2.4943).
DEFAULT_CMS_MASSES_ZERO_LIGHT_QUARKS: dict[str, str] = {
    "mw": "455053379865/5662350161 - 10973472751*I/10532049050",
    "mz": "411412685516/4512982949 - 12685777834*I/10172765829",
    "mh": "501/4",
    "me": "510998/1000000000",
    "mm": "10566/100000",
    "ml": "177686/100000",
    "mu": "0",
    "md": "0",
    "mc": "0",
    "ms": "0",
    "mb": "209/50",
    "mt": "17269/100",
}

# Pure alpha(0) massive 6-flavour closed-loop benchmark (every closed fermion massive,
# IR-finite at k^2 -> 0 without Re[...] or hadronic matching).
DEFAULT_CMS_MASSES_MASSIVE_6F: dict[str, str] = {
    **DEFAULT_CMS_MASSES_ZERO_LIGHT_QUARKS,
    "mu": "66/1000",
    "md": "66/1000",
    "ms": "15/100",
    "mc": "127/100",
}

SUPPORTED_CT_ORDERS: tuple[str, ...] = (
    "1L_EW",
    "1L_QCD",
    "2L_MIXED_EW_QCD",
    "2L_QCD",
)

REQUIRED_1L_CT_KEYS: tuple[str, ...] = (
    "dZe1",
    "de1",
    "dSW1",
    "dSWsq1",
    "dCW1",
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
    "dZWW1",
    "dZH1",
    "dWFZ1",
    "dWFW1",
    "dWFH1",
    "dWFAZ1",
    "dZfL1_e",
    "dZfR1_e",
    "dMf1_b",
    "dZfL1_b",
    "dZfR1_b",
    "dMf1_t",
    "dZfL1_t",
    "dZfR1_t",
)

REQUIRED_2L_MIXED_CT_KEYS: tuple[str, ...] = (
    "dZe2",
    "de2",
    "dSW2",
    "dSWsq2",
    "dCW2",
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
    "dZWW2",
    "dZH2",
    "dWFZ2",
    "dWFW2",
    "dWFH2",
    "dWFAZ2",
    "dMf2_b",
    "dZfL2_b",
    "dZfR2_b",
    "dMf2_t",
    "dZfL2_t",
    "dZfR2_t",
)

_XI_RE = re.compile(r"^(?:[1-9]\d*(?:/[1-9]\d*)?|[A-Za-z][A-Za-z0-9]*)\Z")


@dataclass(frozen=True)
class Step4ToolPaths:
    model_mod: str
    model_name: str
    generic_gen: str
    generic_model_name: str
    feynarts_dir: str
    abiss_m: str
    litered_path: str
    amflow_m: str
    kira_bin: str
    fermat_bin: str
    strict_desolver_wl: str | None = None
    original_desolver_m: str | None = None
    original_cpp_link: str | None = None

    def checksums(self) -> dict[str, str]:
        out: dict[str, str] = {}
        for key, raw in (
            ("model_mod", self.model_mod),
            ("generic_gen", self.generic_gen),
            ("abiss_m", self.abiss_m),
            ("amflow_m", self.amflow_m),
        ):
            p = Path(raw)
            if p.is_file():
                out[key] = sha256_file(p)
        return out


@dataclass(frozen=True)
class Step4CountertermConfig:
    model_path: str | None = None
    generic_model_path: str | None = None
    feynarts_dir: str | None = None
    abiss_dir: str | None = None
    litered_path: str | None = None
    amflow_m: str | None = None
    kira_bin: str | None = None
    fermat_bin: str | None = None
    output_rel: str = "runtime/model_codegen/step4/counterterms"
    artifacts_rel: str = "fixtures/model_codegen/artifacts"
    script_rel: str = "fixtures/model_codegen/step4_onshell_litered_ct.wls"
    wolfram_kernel: str = DEFAULT_WOLFRAM_KERNEL
    wolfram_license_path: str = DEFAULT_WOLFRAM_LICENSE
    working_precision: int = 95
    amflow_precision_goal: int = 78
    verified_digits_target: int = 70
    xi_q_values: tuple[str, ...] = ("1", "2")
    orders: tuple[str, ...] = ("1L_EW", "1L_QCD", "2L_MIXED_EW_QCD")
    fermions: tuple[str, ...] = ("e", "mu", "b", "t")
    alpha_scheme: str = "alpha_0_massive_6f"
    retain_closed_light_quark_masses: bool = True
    mu_R: str = "1"
    masses: dict[str, str] | None = None
    timeout_seconds: int = 3600
    cpu_ids: tuple[int, ...] = (100,)


def validate_counterterm_config(config: Step4CountertermConfig) -> list[str]:
    """Validate precision, gauge parameter, and scheme invariants."""
    errors: list[str] = []
    if config.working_precision < 75:
        errors.append(
            f"working_precision must be >= 75 for >= 70 verified digits, got {config.working_precision}"
        )
    if config.amflow_precision_goal < 75:
        errors.append(
            f"amflow_precision_goal must be >= 75 for >= 70 verified digits, got {config.amflow_precision_goal}"
        )
    if config.verified_digits_target < 70:
        errors.append(
            f"verified_digits_target must be >= 70, got {config.verified_digits_target}"
        )
    if not config.xi_q_values:
        errors.append("xi_q_values must be non-empty")
    for xi in config.xi_q_values:
        if not _XI_RE.fullmatch(str(xi).strip()):
            errors.append(f"Invalid quantum gauge parameter xi_Q={xi!r}")
    if not config.orders:
        errors.append("orders must be non-empty")
    for ord_name in config.orders:
        if ord_name not in SUPPORTED_CT_ORDERS:
            errors.append(
                f"Unsupported counterterm order {ord_name!r}; supported: {list(SUPPORTED_CT_ORDERS)}"
            )
    if config.alpha_scheme not in {"alpha_0_massive_6f", "cms_mz_matched_4f", "alpha_0_4f"}:
        errors.append(f"Unsupported alpha_scheme {config.alpha_scheme!r}")
    if config.timeout_seconds < 30:
        errors.append(f"timeout_seconds must be >= 30, got {config.timeout_seconds}")
    return errors


def _first_existing_file(
    explicit: str | None,
    candidates: tuple[str, ...],
    *,
    root: Path | None = None,
    label: str,
) -> Path:
    search: list[str] = []
    if explicit:
        search.append(explicit)
    else:
        for cand in candidates:
            p = Path(cand)
            if not p.is_absolute() and root is not None:
                search.append(str(root / p))
            else:
                search.append(cand)
    checked: list[str] = []
    for raw in dict.fromkeys(search):
        p = Path(raw).resolve()
        checked.append(str(p))
        if p.is_file():
            return p
    raise FileNotFoundError(f"Could not locate required read-only {label}; checked: {checked}")


def _first_existing_dir(
    explicit: str | None,
    candidates: tuple[str, ...],
    required_rel: tuple[str, ...],
    *,
    root: Path | None = None,
    label: str,
) -> Path:
    search = [explicit] if explicit else list(candidates)
    if root is not None and not explicit:
        for rel in ("vendor/FeynArts-3.12", "vendor/Abiss"):
            if any(rel.split("/")[-1] in c for c in candidates):
                search.insert(0, str(root / rel))
    checked: list[str] = []
    for raw in dict.fromkeys(c for c in search if c):
        p = Path(raw).resolve()
        checked.append(str(p))
        if p.is_dir() and all((p / rel).is_file() for rel in required_rel):
            return p
    raise FileNotFoundError(
        f"Could not locate required read-only {label} containing {required_rel}; checked: {checked}"
    )


def resolve_step4_tools(
    root: str | Path,
    config: Step4CountertermConfig | None = None,
    *,
    require_model: bool = True,
) -> Step4ToolPaths:
    """Resolve all read-only tool and model paths required by Step 4."""
    cfg = config or Step4CountertermConfig()
    base = Path(root).resolve()
    tools_cfg: dict[str, Any] = {}
    if (base / "config/tools.json").is_file():
        try:
            loaded_cfg = read_json(base / "config/tools.json")
            if isinstance(loaded_cfg, dict):
                tools_cfg = loaded_cfg
        except Exception:
            pass
    fa_cfg = str(tools_cfg.get("feynarts_original") or "").strip()
    ab_cfg = str(tools_cfg.get("abiss_original") or "").strip()
    amf_cfg = str(tools_cfg.get("amflow") or "").strip()
    de_cfg = str(tools_cfg.get("desolver") or "").strip()
    kira_cfg = str(tools_cfg.get("kira") or "").strip()
    ferm_cfg = str(tools_cfg.get("fermat") or "").strip()

    feynarts_dir = _first_existing_dir(
        cfg.feynarts_dir,
        (*DEFAULT_FEYNARTS_CANDIDATES, *([fa_cfg] if fa_cfg else [])),
        ("FeynArts.m", "Models/Lorentzbgf.gen"),
        root=base,
        label="FeynArts",
    )
    abiss_dir = _first_existing_dir(
        cfg.abiss_dir,
        (*DEFAULT_ABISS_CANDIDATES, *([str(Path(ab_cfg).parent)] if ab_cfg else [])),
        ("Abiss.m",),
        root=base,
        label="ABISS",
    )
    litered_file = _first_existing_file(
        cfg.litered_path,
        DEFAULT_LITERED_CANDIDATES,
        root=base,
        label="LiteRed",
    )
    amflow_file = _first_existing_file(
        cfg.amflow_m,
        (str(base / "vendor/amflow2_boundary/AMFlow.m"), *DEFAULT_AMFLOW_CANDIDATES, *([amf_cfg] if amf_cfg else [])),
        root=base,
        label="AMFlow",
    )
    kira_file = _first_existing_file(
        cfg.kira_bin,
        (str(base / "vendor/bin/kira_boundary"), *DEFAULT_KIRA_CANDIDATES, *([kira_cfg] if kira_cfg else [])),
        root=base,
        label="Kira",
    )
    fermat_file = _first_existing_file(
        cfg.fermat_bin,
        (*([ferm_cfg] if ferm_cfg else []), *DEFAULT_FERMAT_CANDIDATES),
        root=base,
        label="Fermat",
    )

    # Locate generated SMbgfQCD_CMS_2Loop.mod (clean-room output from Step 3).
    if cfg.model_path:
        model_file = Path(cfg.model_path).resolve()
        if require_model and not model_file.is_file():
            raise FileNotFoundError(f"Requested model not found: {model_file}")
    else:
        model_file = base / DEFAULT_MODEL_CANDIDATES[0]
        for rel in DEFAULT_MODEL_CANDIDATES:
            cand = (base / rel).resolve()
            if cand.is_file():
                model_file = cand
                break
        if require_model and not model_file.is_file():
            raise FileNotFoundError(
                f"Generated {DEFAULT_MODEL_NAME}.mod not found under {DEFAULT_MODEL_CANDIDATES}; "
                "run Steps 1-3 first."
            )

    # Locate extended Lorentzbgf_2Loop.gen if emitted by Step 1, else official Lorentzbgf.gen.
    if cfg.generic_model_path:
        generic_file = Path(cfg.generic_model_path).resolve()
        if not generic_file.is_file():
            raise FileNotFoundError(f"Requested generic model not found: {generic_file}")
    else:
        generic_file = feynarts_dir / "Models/Lorentzbgf.gen"
        for rel in DEFAULT_GENERIC_CANDIDATES:
            cand = (base / rel).resolve()
            if cand.is_file():
                generic_file = cand
                break

    strict_desolver = base / "fixtures/amflow_bubble/strict_desolver.wl"
    if not strict_desolver.is_file():
        strict_desolver = Path(__file__).resolve().parents[3] / "fixtures/amflow_bubble/strict_desolver.wl"
    orig_de_cands: list[str] = []
    orig_link_cands: list[str] = []
    if amf_cfg:
        orig_de_cands.append(str(Path(amf_cfg).parent / "diffeq_solver/DESolver.m"))
        orig_link_cands.append(str(Path(amf_cfg).parent / "diffeq_solver/link"))
    if de_cfg:
        orig_de_cands.append(str(Path(de_cfg).parent / "DESolver.m"))
        orig_link_cands.append(str(Path(de_cfg).parent / "link"))
    orig_de_cands.extend(DEFAULT_ORIGINAL_DESOLVER_CANDIDATES)
    orig_link_cands.extend(DEFAULT_ORIGINAL_CPP_LINK_CANDIDATES)
    orig_desolver: str | None = None
    for cand in orig_de_cands:
        if Path(cand).is_file():
            orig_desolver = str(Path(cand).resolve())
            break
    orig_cpp_link: str | None = None
    for cand in orig_link_cands:
        if Path(cand).is_file():
            orig_cpp_link = str(Path(cand).resolve())
            break
    return Step4ToolPaths(
        model_mod=str(model_file),
        model_name=model_file.stem,
        generic_gen=str(generic_file),
        generic_model_name=generic_file.stem,
        feynarts_dir=str(feynarts_dir),
        abiss_m=str(abiss_dir / "Abiss.m"),
        litered_path=str(litered_file),
        amflow_m=str(amflow_file),
        kira_bin=str(kira_file),
        fermat_bin=str(fermat_file),
        strict_desolver_wl=str(strict_desolver) if strict_desolver.is_file() else None,
        original_desolver_m=orig_desolver,
        original_cpp_link=orig_cpp_link,
    )


_WL_PREC_RE = re.compile(r"`\d+(?:\.\d+)?")
_WL_SCI_RE = re.compile(r"\*\^([+-]?\d+)")


def _eval_mpc_ast(node: ast.AST, dps: int) -> mp.mpc:
    if isinstance(node, ast.Expression):
        return _eval_mpc_ast(node.body, dps)
    if isinstance(node, ast.Constant):
        if isinstance(node.value, (int, float)):
            return mp.mpc(mp.mpf(repr(node.value)), 0)
        if isinstance(node.value, complex):
            return mp.mpc(mp.mpf(repr(node.value.real)), mp.mpf(repr(node.value.imag)))
        raise ValueError(f"Unsupported constant in complex expression: {node.value!r}")
    if isinstance(node, ast.Name):
        if node.id in {"I", "i", "j", "J"}:
            return mp.mpc(0, 1)
        raise ValueError(f"Unsupported symbol in complex expression: {node.id!r}")
    if isinstance(node, ast.UnaryOp):
        val = _eval_mpc_ast(node.operand, dps)
        if isinstance(node.op, ast.UAdd):
            return +val
        if isinstance(node.op, ast.USub):
            return -val
        raise ValueError(f"Unsupported unary operator: {type(node.op).__name__}")
    if isinstance(node, ast.BinOp):
        left = _eval_mpc_ast(node.left, dps)
        right = _eval_mpc_ast(node.right, dps)
        if isinstance(node.op, ast.Add):
            return left + right
        if isinstance(node.op, ast.Sub):
            return left - right
        if isinstance(node.op, ast.Mult):
            return left * right
        if isinstance(node.op, ast.Div):
            return left / right
        if isinstance(node.op, ast.Pow):
            return left**right
        raise ValueError(f"Unsupported binary operator: {type(node.op).__name__}")
    raise ValueError(f"Unsupported AST node in complex expression: {type(node).__name__}")


def _to_mpc(val: Any, dps: int = 105) -> mp.mpc:
    """Parse Python numbers, `{real, imaginary}` dicts, or Wolfram rational/complex strings."""
    with mp.workdps(dps):
        if isinstance(val, mp.mpc):
            return +val
        if isinstance(val, mp.mpf):
            return mp.mpc(val, 0)
        if isinstance(val, Mapping) and "real" in val and "imaginary" in val:
            return mp.mpc(
                mp.re(_to_mpc(val["real"], dps=dps)),
                mp.re(_to_mpc(val["imaginary"], dps=dps)),
            )
        if isinstance(val, str):
            text = _WL_PREC_RE.sub("", val.strip())
            text = _WL_SCI_RE.sub(r"e\1", text)
            text = text.replace("^", "**")
            # Preserve exact arbitrary-precision decimal literals by wrapping them in rational/string forms
            # when parsing simple single-literal decimals, otherwise evaluate AST with exact ints/decimals.
            if re.fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?", text):
                return mp.mpc(mp.mpf(text), 0)
            # Replace decimal float literals with exact Rational-equivalent integer/power expressions
            # so Python float64 never truncates 80-digit strings during ast.parse.
            def _dec_to_ratio(match: re.Match[str]) -> str:
                lit = match.group(0)
                if "e" in lit.lower():
                    mant, exp_s = re.split(r"[eE]", lit, maxsplit=1)
                    exp = int(exp_s)
                else:
                    mant, exp = lit, 0
                if "." in mant:
                    int_part, frac_part = mant.split(".", 1)
                    exp -= len(frac_part)
                    digits = (int_part + frac_part).lstrip("0") or "0"
                else:
                    digits = mant.lstrip("0") or "0"
                if exp >= 0:
                    return f"({digits} * 10**{exp})"
                return f"({digits} / 10**{-exp})"

            exact_text = re.sub(
                r"(?<![A-Za-z0-9_])(?:\d+\.\d*|\.\d+)(?:[eE][+-]?\d+)?|(?<![A-Za-z0-9_.])\d+[eE][+-]?\d+",
                _dec_to_ratio,
                text,
            )
            tree = ast.parse(exact_text, mode="eval")
            return +_eval_mpc_ast(tree, dps)
        parsed = parse_mp(val)
        return mp.mpc(mp.re(parsed), mp.im(parsed))


def compute_cms_derived_constants(
    mw_sq: Any,
    mz_sq: Any,
    d_mw_sq1: Any,
    d_mz_sq1: Any,
    d_ze1: Any,
    *,
    d_mw_sq2: Any = 0,
    d_mz_sq2: Any = 0,
    d_ze2: Any = 0,
    dps: int = 105,
) -> dict[str, mp.mpc]:
    """Exact analytic 1-loop and 2-loop CMS + BFM derived counterterms (zero Re[...]).

    Uses exact algebraic series expansion of (FeynArts SMbgf convention W^3 = c_W Z - s_W A):
      cw0^2 = (mw^2 + dMWsq1 + dMWsq2) / (mz^2 + dMZsq1 + dMZsq2),
      sw0^2 = 1 - cw0^2,
      Z_AA^{1/2} = e / e0,
      Z_ZA^{1/2} = 0,
      Z_AZ^{1/2} = +(e / e0) * (cw0^2 - cw^2) / (cw * sw) = -(e / e0) * (sw0^2 - sw^2) / (cw * sw),
      Z_ZZ^{1/2} = (e / e0) * (cw0 * sw0) / (cw * sw),
      Z_W^{1/2}  = (e / e0) * (sw0 / sw),
      Z_Phi_BGF  = Z_W * (mw0^2 / mw^2).
    """
    with mp.workdps(dps + 15):
        mw2 = _to_mpc(mw_sq, dps=dps + 15)
        mz2 = _to_mpc(mz_sq, dps=dps + 15)
        cw2 = mw2 / mz2
        sw2 = 1 - cw2
        cw = mp.sqrt(cw2)
        sw = mp.sqrt(sw2)

        dmw1 = _to_mpc(d_mw_sq1, dps=dps + 15)
        dmz1 = _to_mpc(d_mz_sq1, dps=dps + 15)
        dze1 = _to_mpc(d_ze1, dps=dps + 15)

        dmw2 = _to_mpc(d_mw_sq2, dps=dps + 15)
        dmz2 = _to_mpc(d_mz_sq2, dps=dps + 15)
        dze2 = _to_mpc(d_ze2, dps=dps + 15)

        r_w1 = dmw1 / mw2
        r_z1 = dmz1 / mz2
        r_w2 = dmw2 / mw2
        r_z2 = dmz2 / mz2

        # cw0^2 = cw^2 * (1 + r_w1 + r_w2) / (1 + r_z1 + r_z2)
        dcw2_1 = cw2 * (r_w1 - r_z1)
        dcw2_2 = cw2 * (r_w2 - r_z2 - r_w1 * r_z1 + r_z1 * r_z1)
        dsw2_1 = -dcw2_1
        dsw2_2 = -dcw2_2

        dsw1 = dsw2_1 / (2 * sw)
        dsw2 = (dsw2_2 - dsw1 * dsw1) / (2 * sw)
        dcw1 = dcw2_1 / (2 * cw)
        dcw2 = (dcw2_2 - dcw1 * dcw1) / (2 * cw)

        # BFM background field renormalization constants:
        # Z_AA = (e/e0)^2 = (1 + dze1 + dze2)^(-2) = 1 - 2 dze1 + (-2 dze2 + 3 dze1^2)
        dzaa1 = -2 * dze1
        dzaa2 = -2 * dze2 + 3 * dze1 * dze1

        # Z_ZA = 0 to all orders in BFM
        dzza1 = mp.mpc(0, 0)
        dzza2 = mp.mpc(0, 0)

        # Official FeynArts SMbgf convention (W^3 = c_W Z - s_W A):
        # Z_AZ^{1/2} = (e / e0) * (cw0^2 - cw^2) / (cw * sw) = (1 - dze1 + ...) * (dcw2_1 + dcw2_2) / (cw * sw)
        # Writing matrix_sqrt Z^{1/2} = I + 1/2 dZ^(1) + 1/2 dZ^(2) - 1/8 (dZ^(1))^2,
        # where dZ^(1) = [[dZAA1, dZAZ1], [0, dZZZ1]]:
        # (dZ^(1))^2_{1,2} = dZAZ1 * (dZAA1 + dZZZ1)
        dzaz1 = 2 * dcw2_1 / (cw * sw)
        dzzz1 = -2 * dze1 + ((cw2 - sw2) / (cw2 * sw2)) * dsw2_1
        dzw1 = -2 * dze1 + dsw2_1 / sw2

        # Exact Z^{1/2}_{1,2} at 2nd order = (dcw2_2 - dze1 * dcw2_1) / (cw * sw)
        # Match against 1/2 dZAZ2 - 1/8 * dZAZ1 * (dZAA1 + dZZZ1):
        z12_half_2 = (dcw2_2 - dze1 * dcw2_1) / (cw * sw)
        dzaz2 = 2 * z12_half_2 + mp.mpf("0.25") * dzaz1 * (dzaa1 + dzzz1)

        # Exact Z_ZZ = (e/e0)^2 * (cw0^2 * sw0^2) / (cw^2 * sw^2)
        a1 = dcw2_1 / cw2 + dsw2_1 / sw2
        a2 = dcw2_2 / cw2 + dsw2_2 / sw2 + (dcw2_1 / cw2) * (dsw2_1 / sw2)
        dzzz2 = dzaa2 + a2 + dzaa1 * a1

        # Exact Z_W = (e/e0)^2 * (sw0^2 / sw^2) = 1 + dZW1 + dZW2
        b1 = dsw2_1 / sw2
        b2 = dsw2_2 / sw2
        dzw2 = dzaa2 + b2 + dzaa1 * b1

        # BGF scalar doublet Z_Phi = Z_W * (mw0^2 / mw^2)
        dzh_bgf1 = dzw1 + r_w1
        dzh_bgf2 = dzw2 + r_w2 + dzw1 * r_w1

        return {
            "cw2": +cw2,
            "sw2": +sw2,
            "dCWsq1": +dcw2_1,
            "dCWsq2": +dcw2_2,
            "dSWsq1": +dsw2_1,
            "dSWsq2": +dsw2_2,
            "dSW1": +dsw1,
            "dSW2": +dsw2,
            "dCW1": +dcw1,
            "dCW2": +dcw2,
            "dZAA1": +dzaa1,
            "dZAA2": +dzaa2,
            "dZZA1": +dzza1,
            "dZZA2": +dzza2,
            "dZAZ1": +dzaz1,
            "dZAZ2": +dzaz2,
            "dZZZ1": +dzzz1,
            "dZZZ2": +dzzz2,
            "dZW1": +dzw1,
            "dZW2": +dzw2,
            "dZWW1": +dzw1,
            "dZWW2": +dzw2,
            "dZH_BGF1": +dzh_bgf1,
            "dZH_BGF2": +dzh_bgf2,
        }


def _relative_diff_digits(a: mp.mpc, b: mp.mpc, dps: int = 95, zero_floor: str = "1e-65") -> float:
    with mp.workdps(dps + 15):
        zf = mp.mpf(zero_floor)
        if abs(a) < zf and abs(b) < zf:
            return float(dps)
        denom = max(abs(b), mp.mpf("1e-75"))
        rel = abs(a - b) / denom
        if rel == 0:
            return float(dps)
        return float(max(mp.mpf(0), min(mp.mpf(dps), -mp.log10(rel))))


def validate_counterterm_report(report: Mapping[str, Any]) -> list[str]:
    """Validate a Step 4 counterterm evaluator report and cross-check CMS algebra."""
    errors: list[str] = []
    if not isinstance(report, Mapping):
        return ["Report must be a JSON object"]
    if report.get("schema_version") != SCHEMA_VERSION:
        errors.append(f"Unexpected schema_version: {report.get('schema_version')!r}")
    if report.get("passed") is not True:
        errors.append(f"Report passed is not True (error={report.get('error')!r})")

    wp = report.get("working_precision", 0)
    if not isinstance(wp, int) or wp < 75:
        errors.append(f"working_precision must be >= 75, got {wp!r}")

    checks = report.get("checks") or []
    failed_checks = [c.get("name") for c in checks if not c.get("passed")]
    if failed_checks:
        errors.append(f"Failed checks: {failed_checks}")

    by_xi = report.get("results_by_xi_q")
    if not isinstance(by_xi, Mapping) or not by_xi:
        errors.append("Missing results_by_xi_q")
        return errors

    for xi_key, xi_data in by_xi.items():
        if not isinstance(xi_data, Mapping):
            errors.append(f"results_by_xi_q[{xi_key!r}] must be an object")
            continue
        spurious = xi_data.get("spurious_pole_checks") or {}
        if not spurious or not all(bool(v) for v in spurious.values()):
            errors.append(f"xi_Q={xi_key}: spurious pole cancellation checks failed: {spurious}")

        ct_1l = xi_data.get("counterterms_1l") or {}
        missing_1l = [k for k in REQUIRED_1L_CT_KEYS if k not in ct_1l]
        if missing_1l:
            errors.append(f"xi_Q={xi_key}: missing 1L counterterms: {missing_1l}")

        # Verify zero Re/Im/Conjugate AST contamination flag
        if xi_data.get("has_illegal_real_part_or_conjugate") is not False:
            errors.append(f"xi_Q={xi_key}: illegal Re/Im/Conjugate detected in CMS evaluation")

        # Cross-check CMS derived angle/field CTs at eps^-1 and eps^0 against independent mpmath algebra.
        masses = report.get("masses_resolved") or {}
        if "mw" in masses and "mz" in masses and all(k in ct_1l for k in ("dMWsq1", "dMZsq1", "dZe1", "dSWsq1", "dZAZ1")):
            with mp.workdps(max(100, int(wp) + 10)):
                mw_sq = _to_mpc(masses["mw"], dps=105) ** 2
                mz_sq = _to_mpc(masses["mz"], dps=105) ** 2
                for eps_key in ("-1", "0"):
                    if eps_key in ct_1l["dMWsq1"] and eps_key in ct_1l["dMZsq1"] and eps_key in ct_1l["dZe1"]:
                        derived = compute_cms_derived_constants(
                            mw_sq,
                            mz_sq,
                            ct_1l["dMWsq1"][eps_key],
                            ct_1l["dMZsq1"][eps_key],
                            ct_1l["dZe1"][eps_key],
                            dps=105,
                        )
                        for sym in ("dSWsq1", "dSW1", "dCWsq1", "dCW1", "dZAA1", "dZAZ1", "dZZA1", "dZZZ1", "dZW1", "dZWW1"):
                            if sym in ct_1l and eps_key in ct_1l[sym]:
                                actual = _to_mpc(ct_1l[sym][eps_key], dps=105)
                                digits = _relative_diff_digits(actual, derived[sym], dps=95)
                                if digits < 70.0:
                                    errors.append(
                                        f"xi_Q={xi_key} eps^{eps_key} {sym} CMS consistency only {digits:.2f} digits (< 70)"
                                    )
                        if "dZH1" in ct_1l and eps_key in ct_1l["dZH1"]:
                            actual_zh = _to_mpc(ct_1l["dZH1"][eps_key], dps=105)
                            digits_zh = _relative_diff_digits(actual_zh, derived["dZH_BGF1"], dps=95)
                            if digits_zh < 70.0:
                                errors.append(
                                    f"xi_Q={xi_key} eps^{eps_key} dZH1 BGF doublet consistency only {digits_zh:.2f} digits (< 70)"
                                )

        if "2L_MIXED_EW_QCD" in (report.get("orders") or []):
            ct_2l = xi_data.get("counterterms_2l_mixed") or {}
            missing_2l = [k for k in REQUIRED_2L_MIXED_CT_KEYS if k not in ct_2l]
            if missing_2l:
                errors.append(f"xi_Q={xi_key}: missing 2L mixed counterterms: {missing_2l}")
            elif "mw" in masses and "mz" in masses:
                with mp.workdps(max(100, int(wp) + 10)):
                    mw_sq = _to_mpc(masses["mw"], dps=105) ** 2
                    mz_sq = _to_mpc(masses["mz"], dps=105) ** 2
                    for eps_key in ("-2", "-1", "0"):
                        if eps_key in ct_2l["dMWsq2"] and eps_key in ct_2l["dMZsq2"] and eps_key in ct_2l["dZe2"]:
                            # Pure O(EL^2 GS^2) linear part (1L products are O(EL^4), zero at O(EL^2 GS^2))
                            derived2 = compute_cms_derived_constants(
                                mw_sq,
                                mz_sq,
                                0,
                                0,
                                0,
                                d_mw_sq2=ct_2l["dMWsq2"][eps_key],
                                d_mz_sq2=ct_2l["dMZsq2"][eps_key],
                                d_ze2=ct_2l["dZe2"][eps_key],
                                dps=105,
                            )
                            for sym in ("dSWsq2", "dSW2", "dCWsq2", "dCW2", "dZAA2", "dZAZ2", "dZZA2", "dZZZ2", "dZW2", "dZWW2"):
                                if sym in ct_2l and eps_key in ct_2l[sym]:
                                    actual = _to_mpc(ct_2l[sym][eps_key], dps=105)
                                    digits = _relative_diff_digits(actual, derived2[sym], dps=95)
                                    if digits < 70.0:
                                        errors.append(
                                            f"xi_Q={xi_key} eps^{eps_key} {sym} 2L CMS consistency only {digits:.2f} digits (< 70)"
                                        )
                            if "dZH2" in ct_2l and eps_key in ct_2l["dZH2"]:
                                actual_zh2 = _to_mpc(ct_2l["dZH2"][eps_key], dps=105)
                                digits_zh2 = _relative_diff_digits(actual_zh2, derived2["dZH_BGF2"], dps=95)
                                if digits_zh2 < 70.0:
                                    errors.append(
                                        f"xi_Q={xi_key} eps^{eps_key} dZH2 BGF doublet consistency only {digits_zh2:.2f} digits (< 70)"
                                    )

        abiss_file = xi_data.get("abiss_ct_rules_path")
        if not isinstance(abiss_file, str) or not abiss_file:
            errors.append(f"xi_Q={xi_key}: missing abiss_ct_rules_path")

    return errors


def to_wl_expr(obj: Any) -> str:
    """Serialize JSON-compatible Python data into a Wolfram Language expression (.m)
    so WG1 Wolfram 14 scripts can load config via Get[...] without calling Import[...,"RawJSON"]
    before Get[Abiss.m] + InitializeModel (which triggers SIGSEGV on Wolfram 14)."""
    if obj is None:
        return "None"
    if isinstance(obj, bool):
        return "True" if obj else "False"
    if isinstance(obj, int):
        return str(obj)
    if isinstance(obj, float):
        return repr(obj)
    if isinstance(obj, str):
        escaped = (
            obj.replace("\\", "\\\\")
            .replace('"', '\\"')
            .replace("\n", "\\n")
            .replace("\r", "\\r")
            .replace("\t", "\\t")
        )
        return f'"{escaped}"'
    if isinstance(obj, (list, tuple)):
        return "{" + ", ".join(to_wl_expr(x) for x in obj) + "}"
    if isinstance(obj, Mapping):
        items = [f"{to_wl_expr(str(k))} -> {to_wl_expr(v)}" for k, v in obj.items()]
        return "<|" + ", ".join(items) + "|>"
    raise TypeError(f"Unsupported type for Wolfram serialization: {type(obj).__name__}")


def submit_step4_counterterms(
    root: str | Path,
    *,
    attempt: str = "v1",
    config: Step4CountertermConfig | None = None,
) -> dict[str, Any]:
    """Submit Step 4A (`step4_onshell_litered_ct.wls`) through the confined JobRunner."""
    cfg = config or Step4CountertermConfig()
    cfg_errors = validate_counterterm_config(cfg)
    if cfg_errors:
        raise ValueError("Invalid Step 4 counterterm config:\n- " + "\n- ".join(cfg_errors))

    workspace = Workspace(root)
    tools = resolve_step4_tools(workspace.root, cfg, require_model=True)
    script_path = (workspace.root / cfg.script_rel).resolve(strict=True)

    job_id = identifier(f"model-codegen-step4-ct-{identifier(attempt)}")
    work_dir = workspace.directory(cfg.output_rel)
    cache_dir = workspace.directory(Path(cfg.output_rel) / "cache")
    tmp_dir = workspace.directory(work_dir / "tmp")
    userbase_rel = work_dir / f"wolfram_userbase_{identifier(attempt)}"
    if (userbase_rel / "Paclets").exists() and not (workspace.root / "jobs" / job_id).exists():
        shutil.rmtree(userbase_rel / "Paclets", ignore_errors=True)
    userbase = workspace.isolated_wolfram_userbase(userbase_rel, noinit=True)

    default_masses = (
        DEFAULT_CMS_MASSES_MASSIVE_6F
        if cfg.retain_closed_light_quark_masses
        else DEFAULT_CMS_MASSES_ZERO_LIGHT_QUARKS
    )
    masses = dict(default_masses)
    if cfg.masses:
        masses.update(cfg.masses)

    run_config = {
        "schema_version": SCHEMA_VERSION,
        "workspace_root": str(workspace.root),
        "output_dir": str(work_dir),
        "cache_dir": str(cache_dir),
        "tools": asdict(tools),
        "tool_checksums": tools.checksums(),
        "wolfram_kernel": cfg.wolfram_kernel,
        "working_precision": cfg.working_precision,
        "amflow_precision_goal": cfg.amflow_precision_goal,
        "verified_digits_target": cfg.verified_digits_target,
        "xi_q_values": list(cfg.xi_q_values),
        "orders": list(cfg.orders),
        "fermions": list(cfg.fermions),
        "alpha_scheme": cfg.alpha_scheme,
        "retain_closed_light_quark_masses": cfg.retain_closed_light_quark_masses,
        "mu_R": cfg.mu_R,
        "masses": masses,
    }
    config_path = work_dir / "step4_ct_config.json"
    atomic_json(config_path, run_config)
    config_wl_path = work_dir / "step4_ct_config.m"
    config_wl_path.write_text(to_wl_expr(run_config) + "\n", encoding="utf-8")

    base_env = {
        k: v
        for k, v in os.environ.items()
        if k in {"PATH", "HOME", "USER", "LOGNAME", "LANG", "LC_ALL", "LD_LIBRARY_PATH"}
    }
    env = {
        **base_env,
        "HEP_AGENT_ROOT": str(workspace.root),
        "HEP_STEP4_CT_CONFIG": str(config_path),
        "HEP_STEP4_CT_CONFIG_WL": str(config_wl_path),
        "HEP_ABISS_PATH": tools.abiss_m,
        "HEP_AMFLOW2_PATH": tools.amflow_m,
        "HEP_WOLFRAM_KERNEL": cfg.wolfram_kernel,
        "WOLFRAM_USERBASE": str(userbase),
        "TMPDIR": str(tmp_dir),
        "TMP": str(tmp_dir),
        "TEMP": str(tmp_dir),
        "OMP_NUM_THREADS": "1",
        "OPENBLAS_NUM_THREADS": "1",
        "MKL_NUM_THREADS": "1",
        "NUMEXPR_NUM_THREADS": "1",
    }
    if cfg.wolfram_license_path and Path(cfg.wolfram_license_path).is_file():
        env["WOLFRAMINIT"] = f"-pwfile {shlex.quote(cfg.wolfram_license_path)}"
    if (
        tools.strict_desolver_wl
        and tools.original_desolver_m
        and tools.original_cpp_link
        and Path(tools.strict_desolver_wl).is_file()
        and Path(tools.original_desolver_m).is_file()
        and Path(tools.original_cpp_link).is_file()
    ):
        cpp_ev_dir = workspace.directory(work_dir / "cpp_evidence")
        strict_dst = work_dir / "strict_desolver.wl"
        shutil.copyfile(tools.strict_desolver_wl, strict_dst)
        env["HEP_STRICT_DESOLVER"] = str(strict_dst)
        env["HEP_ORIGINAL_DESOLVER"] = tools.original_desolver_m
        env["HEP_ORIGINAL_CPP_LINK"] = tools.original_cpp_link
        env["HEP_CPP_EVIDENCE_DIR"] = str(cpp_ev_dir)
    elif tools.original_desolver_m and Path(tools.original_desolver_m).is_file():
        env["HEP_ORIGINAL_DESOLVER"] = tools.original_desolver_m

    job_id = identifier(f"model-codegen-step4-ct-{identifier(attempt)}")
    argv = [cfg.wolfram_kernel, "-noinit", "-noprompt", "-script", str(script_path)]
    job = JobRunner(workspace.root).submit(
        job_id,
        argv,
        work_dir,
        env,
        timeout_seconds=cfg.timeout_seconds,
        cpu_ids=list(cfg.cpu_ids),
    )
    return {
        "job_id": job_id,
        "work_dir": str(work_dir),
        "config_path": str(config_path),
        "tools": asdict(tools),
        "job": job,
    }


def sync_step4_counterterm_artifacts(
    root: str | Path,
    work_dir: str | Path,
    artifacts_rel: str = "fixtures/model_codegen/artifacts",
) -> dict[str, str]:
    """Copy Step 4A counterterm dictionaries and report into repo artifacts."""
    workspace = Workspace(root)
    src_dir = workspace.writable(work_dir)
    dst_dir = workspace.directory(artifacts_rel)
    copied: dict[str, str] = {}
    for pattern in (
        "step4_counterterms_report.json",
        "cms_2loop_ct_rules_xi*.m",
        "cms_2loop_ct_dict.json",
    ):
        for src in sorted(src_dir.glob(pattern)):
            if src.is_file():
                dst = workspace.writable(dst_dir / src.name)
                shutil.copyfile(src, dst)
                copied[src.name] = str(dst)
    return copied


def run_step4_counterterms(
    root: str | Path,
    *,
    attempt: str = "v1",
    config: Step4CountertermConfig | None = None,
    sync_artifacts: bool = True,
) -> dict[str, Any]:
    """Run Step 4A to completion, validate 70-digit CMS consistency, and sync outputs."""
    cfg = config or Step4CountertermConfig()
    workspace = Workspace(root)
    submission = submit_step4_counterterms(workspace.root, attempt=attempt, config=cfg)
    runner = JobRunner(workspace.root)
    job = runner.wait(submission["job_id"], timeout_seconds=cfg.timeout_seconds + 30)
    work_dir = Path(submission["work_dir"])

    if job.get("state") != "SUCCEEDED":
        stderr_path = Path(job.get("stderr", ""))
        stdout_path = Path(job.get("stdout", ""))
        stderr_tail = stderr_path.read_text(errors="replace")[-2500:] if stderr_path.is_file() else ""
        stdout_tail = stdout_path.read_text(errors="replace")[-2500:] if stdout_path.is_file() else ""
        raise RuntimeError(
            f"Step 4A counterterm job {submission['job_id']} did not succeed "
            f"(state={job.get('state')}, exit_code={job.get('exit_code')}):\n"
            f"STDOUT:\n{stdout_tail}\nSTDERR:\n{stderr_tail}"
        )

    report_path = work_dir / "step4_counterterms_report.json"
    if not report_path.is_file():
        raise FileNotFoundError(f"Step 4A succeeded but did not emit {report_path}")

    report = read_json(report_path)
    errors = validate_counterterm_report(report)
    if errors:
        raise ValueError("Step 4A counterterm validation failed:\n- " + "\n- ".join(errors))

    synced = (
        sync_step4_counterterm_artifacts(workspace.root, work_dir, cfg.artifacts_rel)
        if sync_artifacts
        else {}
    )
    return {
        "job": job,
        "work_dir": str(work_dir),
        "report_path": str(report_path),
        "synced_artifacts": synced,
        "report": report,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run Step 4A: 2-Loop CMS On-Shell LiteRed Counterterm Evaluator"
    )
    parser.add_argument("--root", default=".", help="Writable workspace root")
    parser.add_argument("--attempt", default="v1", help="Unique attempt ID for JobRunner")
    parser.add_argument("--model-path", default=None, help="Path to SMbgfQCD_CMS_2Loop.mod")
    parser.add_argument("--generic-model-path", default=None, help="Path to Lorentzbgf[_2Loop].gen")
    parser.add_argument("--litered-path", default=None, help="Path to LiteRed init.m / LiteRed.m")
    parser.add_argument("--amflow-m", default=None, help="Path to AMFlow.m")
    parser.add_argument("--xi-q", nargs="+", default=["1", "2"], help="Quantum gauge xi_Q values")
    parser.add_argument(
        "--orders",
        nargs="+",
        default=["1L_EW", "1L_QCD", "2L_MIXED_EW_QCD"],
        help="Perturbative orders to evaluate",
    )
    parser.add_argument("--working-precision", type=int, default=95, help="Working digits (>= 75)")
    parser.add_argument("--amflow-precision", type=int, default=78, help="AMFlow precision goal (>= 75)")
    parser.add_argument("--alpha-scheme", default="alpha_0_massive_6f", help="EW alpha scheme")
    parser.add_argument("--zero-light-quarks", action="store_true", help="Set mu=md=mc=ms=0 in closed loops")
    parser.add_argument("--mu-r", default="1", help="Renormalization scale mu_R in GeV")
    parser.add_argument("--cpu", type=int, default=100, help="CPU core ID")
    parser.add_argument("--timeout", type=int, default=3600, help="Timeout in seconds")
    parser.add_argument("--no-sync", action="store_true", help="Do not copy outputs to fixtures/model_codegen/artifacts")
    args = parser.parse_args(argv)

    cfg = Step4CountertermConfig(
        model_path=args.model_path,
        generic_model_path=args.generic_model_path,
        litered_path=args.litered_path,
        amflow_m=args.amflow_m,
        working_precision=args.working_precision,
        amflow_precision_goal=args.amflow_precision,
        xi_q_values=tuple(args.xi_q),
        orders=tuple(args.orders),
        alpha_scheme=args.alpha_scheme,
        retain_closed_light_quark_masses=not args.zero_light_quarks,
        mu_R=args.mu_r,
        timeout_seconds=args.timeout,
        cpu_ids=(args.cpu,),
    )
    res = run_step4_counterterms(args.root, attempt=args.attempt, config=cfg, sync_artifacts=not args.no_sync)
    rep = res["report"]
    summary = {
        "job_id": res["job"]["job_id"],
        "state": res["job"]["state"],
        "work_dir": res["work_dir"],
        "passed": rep.get("passed"),
        "working_precision": rep.get("working_precision"),
        "xi_q_values": list((rep.get("results_by_xi_q") or {}).keys()),
        "synced_artifacts": res["synced_artifacts"],
        "elapsed_seconds": rep.get("elapsed_seconds"),
    }
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
