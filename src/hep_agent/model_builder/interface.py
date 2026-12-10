"""Step 1: Native FeynArts SMbgf+QCD Base Merger & ABISS Interface Contract.

Strictly read-only against installed FeynArts and ABISS trees. All caches,
Wolfram userbase files, logs, and generated artifacts stay inside the selected
writable workspace (`HEP_WRITE_ROOT`), and scientific WolframKernel execution
runs through the confined `JobRunner`.
"""
from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sys

from ..paths import Workspace, atomic_json, identifier, read_json
from ..runner import JobRunner

SCHEMA_VERSION = "bgf_cms_2loop.step1.interface_contract.v1"

DEFAULT_WOLFRAM_KERNEL = "/usr/local/bin/WolframKernel"
DEFAULT_WOLFRAM_LICENSE = os.environ.get("WOLFRAM_LICENSE_PATH", "")

DEFAULT_FEYNARTS_CANDIDATES = (
    "vendor/FeynArts-3.12",
    "/opt/hep/FeynArts-3.12",
)
DEFAULT_ABISS_CANDIDATES = (
    "vendor/OceaNN_Abiss/Abiss",
    "vendor/Abiss",
    "/opt/hep/oceann_abiss/Abiss",
    "/opt/hep/abiss",
)
DEFAULT_FORMCALC_CANDIDATES = (
    "vendor/FormCalc-9.10",
    "/opt/hep/FormCalc-9.10",
)

# Canonical native FeynArts SM/QCD symbol groups to audit against ABISS.
NATIVE_FEYNARTS_SYMBOLS: dict[str, list[str]] = {
    "ew_couplings": ["EL", "SW", "CW", "SW2", "CW2", "Alfa", "Alfa2"],
    "qcd_couplings": ["GS", "Alfas", "Alfas2"],
    "boson_masses": ["MW", "MZ", "MH", "MW2", "MZ2", "MH2"],
    "lepton_masses": ["ME", "MM", "ML", "ME2", "MM2", "ML2", "MLE"],
    "quark_masses": ["MU", "MD", "MS", "MC", "MB", "MT", "MU2", "MD2", "MS2", "MC2", "MB2", "MT2", "MQU", "MQD"],
    "colour_objects": ["SUNT", "SUNF", "IndexDelta", "Colour", "Gluon"],
    "mixing_and_gauge": ["CKM", "CKMC", "GaugeXi"],
}

ABISS_EXPECTED_LOWERCASE_SYMBOLS: dict[str, str] = {
    "SW": "sw",
    "CW": "cw",
    "MW": "mw",
    "MZ": "mz",
    "MH": "mh",
    "ME": "me",
    "MM": "mm",
    "ML": "ml",
    "MU": "mu",
    "MD": "md",
    "MS": "ms",
    "MC": "mc",
    "MB": "mb",
    "MT": "mt",
    "EL": "EL",
    "GS": "GS",
}


@dataclass(frozen=True)
class Step1Sources:
    feynarts_dir: str
    feynarts_models_dir: str
    smbgf_mod: str
    qcd_mod: str
    lorentzbgf_gen: str
    abiss_dir: str
    abiss_m: str
    formcalc_dir: str | None = None

    def checksums(self) -> dict[str, str]:
        paths = {
            "smbgf_mod": Path(self.smbgf_mod),
            "qcd_mod": Path(self.qcd_mod),
            "lorentzbgf_gen": Path(self.lorentzbgf_gen),
            "abiss_m": Path(self.abiss_m),
        }
        return {name: sha256_file(path) for name, path in paths.items()}


@dataclass(frozen=True)
class Step1Config:
    feynarts_dir: str | None = None
    abiss_dir: str | None = None
    formcalc_dir: str | None = None
    output_rel: str = "runtime/model_codegen/step1"
    artifacts_rel: str = "fixtures/model_codegen/artifacts"
    script_rel: str = "fixtures/model_codegen/step1_merge_base.wls"
    wolfram_kernel: str = DEFAULT_WOLFRAM_KERNEL
    wolfram_license_path: str = DEFAULT_WOLFRAM_LICENSE
    timeout_seconds: int = 300
    cpu_ids: tuple[int, ...] = (100,)
    emit_extended_generic_if_needed: bool = True


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _first_existing_dir(explicit: str | None, candidates: tuple[str, ...],
                        required_rel: tuple[str, ...]) -> Path:
    search = [explicit] if explicit else list(candidates)
    checked: list[str] = []
    for raw in search:
        if not raw:
            continue
        candidate = Path(raw).resolve()
        checked.append(str(candidate))
        if candidate.is_dir() and all((candidate / rel).is_file() for rel in required_rel):
            return candidate
    raise FileNotFoundError(
        f"Could not locate required read-only package containing {required_rel}; checked: {checked}"
    )


def resolve_readonly_sources(root: str | Path | None = None,
                             config: Step1Config | None = None) -> Step1Sources:
    """Locate official read-only FeynArts (`SMbgf.mod`, `QCD.mod`, `Lorentzbgf.gen`) and ABISS."""
    cfg = config or Step1Config()
    fa_candidates = list(DEFAULT_FEYNARTS_CANDIDATES)
    abiss_candidates = list(DEFAULT_ABISS_CANDIDATES)
    fc_candidates = list(DEFAULT_FORMCALC_CANDIDATES)
    if root is not None:
        base = Path(root).resolve()
        fa_candidates.insert(0, str(base / "vendor/FeynArts-3.12"))
        abiss_candidates.insert(0, str(base / "vendor/Abiss"))
        fc_candidates.insert(0, str(base / "vendor/FormCalc-9.10"))

    feynarts_dir = _first_existing_dir(
        cfg.feynarts_dir,
        tuple(dict.fromkeys(fa_candidates)),
        ("FeynArts.m", "Models/SMbgf.mod", "Models/Lorentzbgf.gen"),
    )
    models_dir = feynarts_dir / "Models"
    qcd_mod_path = models_dir / "QCD.mod"
    if not qcd_mod_path.is_file():
        qcd_mod_path = models_dir / "SMQCD.mod"
    if not qcd_mod_path.is_file():
        raise FileNotFoundError(
            f"Neither Models/QCD.mod nor Models/SMQCD.mod exists under {feynarts_dir}"
        )
    abiss_dir = _first_existing_dir(
        cfg.abiss_dir,
        tuple(dict.fromkeys(abiss_candidates)),
        ("Abiss.m",),
    )
    formcalc_dir: str | None = None
    try:
        fc = _first_existing_dir(
            cfg.formcalc_dir,
            tuple(dict.fromkeys(fc_candidates)),
            ("FormCalc.m",),
        )
        formcalc_dir = str(fc)
    except FileNotFoundError:
        formcalc_dir = None

    return Step1Sources(
        feynarts_dir=str(feynarts_dir),
        feynarts_models_dir=str(models_dir),
        smbgf_mod=str(models_dir / "SMbgf.mod"),
        qcd_mod=str(qcd_mod_path),
        lorentzbgf_gen=str(models_dir / "Lorentzbgf.gen"),
        abiss_dir=str(abiss_dir),
        abiss_m=str(abiss_dir / "Abiss.m"),
        formcalc_dir=formcalc_dir,
    )


def _strip_wl_comments(text: str) -> str:
    """Remove nested Wolfram (* ... *) comments safely."""
    out: list[str] = []
    depth = 0
    i = 0
    n = len(text)
    in_string = False
    while i < n:
        ch = text[i]
        if depth == 0 and ch == '"':
            in_string = not in_string
            out.append(ch)
            i += 1
            continue
        if in_string:
            if ch == "\\" and i + 1 < n:
                out.append(text[i : i + 2])
                i += 2
                continue
            out.append(ch)
            i += 1
            continue
        if text[i : i + 2] == "(*":
            depth += 1
            i += 2
            continue
        if depth > 0 and text[i : i + 2] == "*)":
            depth -= 1
            i += 2
            continue
        if depth == 0:
            out.append(ch)
        i += 1
    return "".join(out)


def _extract_balanced_block(text: str, start_idx: int, open_ch: str, close_ch: str) -> tuple[str, int]:
    depth = 0
    in_string = False
    i = start_idx
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == '"' and (i == 0 or text[i - 1] != "\\"):
            in_string = not in_string
        elif not in_string:
            if ch == open_ch:
                depth += 1
            elif ch == close_ch:
                depth -= 1
                if depth == 0:
                    return text[start_idx : i + 1], i + 1
        i += 1
    raise ValueError(f"Unbalanced {open_ch}...{close_ch} starting at index {start_idx}")


def inspect_generic_file_text(gen_path: str | Path) -> dict:
    """Static audit of a FeynArts `.gen` file's AnalyticalCoupling and M$TruncationRules.

    Detects every `AnalyticalCoupling[...]` definition, records field-type
    signatures and arity, inspects whether the coupling argument `c` is bound
    to a fixed number of CT slots (e.g. `c` vs `{c1, c2}` vs `{c1, c2, c3}` or
    explicit `Part`/slot access), and checks `M$TruncationRules`.
    """
    path = Path(gen_path).resolve(strict=True)
    raw = path.read_text(encoding="utf-8", errors="replace")
    clean = _strip_wl_comments(raw)

    couplings: list[dict] = []
    pos = 0
    marker = "AnalyticalCoupling["
    while True:
        idx = clean.find(marker, pos)
        if idx < 0:
            break
        # Find the bracketed LHS `AnalyticalCoupling[...]`.
        bracket_start = idx + len("AnalyticalCoupling")
        lhs_args, after_lhs = _extract_balanced_block(clean, bracket_start, "[", "]")
        # Expect `==` (or `:=` / `=`) followed by RHS up to next comma/newline at brace depth 0.
        rest = clean[after_lhs:]
        m_op = re.match(r"\s*(==|:=|=)\s*", rest)
        if not m_op:
            pos = after_lhs
            continue
        rhs_start = after_lhs + m_op.end()
        # Scan RHS until `,` or `}` at depth 0 across (), [], {}.
        depth_p = depth_b = depth_c = 0
        in_str = False
        j = rhs_start
        while j < len(clean):
            ch = clean[j]
            if ch == '"' and (j == 0 or clean[j - 1] != "\\"):
                in_str = not in_str
            elif not in_str:
                if ch == "(":
                    depth_p += 1
                elif ch == ")":
                    depth_p -= 1
                elif ch == "[":
                    depth_b += 1
                elif ch == "]":
                    depth_b -= 1
                elif ch == "{":
                    depth_c += 1
                elif ch == "}":
                    if depth_p == 0 and depth_b == 0 and depth_c == 0:
                        break
                    depth_c -= 1
                elif ch == "," and depth_p == 0 and depth_b == 0 and depth_c == 0:
                    break
            j += 1
        rhs = clean[rhs_start:j].strip()
        args_inner = lhs_args[1:-1].strip()
        field_tokens = re.findall(r"\b(SV|[SVFU])\s*\[", args_inner)
        # In FeynArts `.gen`, AnalyticalCoupling takes (s1 Field[j1, mom1, {li1}], ...)
        # and maps to G[sym][fields] . {kinematic basis tensors...}.
        arity = len(field_tokens)
        ct_order_match = re.search(r"\bCTOrder\s*->\s*(\d+)", args_inner)
        couplings.append({
            "signature": lhs_args.strip(),
            "field_types": field_tokens,
            "structure": "-".join(field_tokens),
            "arity": arity,
            "explicit_ct_order": int(ct_order_match.group(1)) if ct_order_match else None,
            "rhs": rhs,
            "has_momentum_flow_arg": bool(re.search(r"\bmom\d+\b", args_inner)),
            "mentions_g_dot_basis": bool(re.search(r"\bG\[\s*[-+]?1\s*\]", rhs)),
        })
        pos = j + 1

    # Inspect M$TruncationRules if present.
    trunc_match = re.search(r"M\$TruncationRules\s*=\s*\{", clean)
    truncation_rules_text = ""
    if trunc_match:
        block, _ = _extract_balanced_block(clean, trunc_match.end() - 1, "{", "}")
        truncation_rules_text = block

    # Inspect M$GenericPropagators and M$LastGenericRules for completeness.
    prop_match = re.search(r"M\$GenericPropagators\s*=\s*\{", clean)
    propagators_text = ""
    if prop_match:
        block, _ = _extract_balanced_block(clean, prop_match.end() - 1, "{", "}")
        propagators_text = block

    last_match = re.search(r"M\$LastGenericRules\s*=\s*\{", clean)
    last_rules_text = ""
    if last_match:
        block, _ = _extract_balanced_block(clean, last_match.end() - 1, "{", "}")
        last_rules_text = block

    # Detect any hard-coded CT order limits in the `.gen` text (e.g., `c[[1]]`, `CTOrder == 1`, `{c0_, c1_}`).
    ct_caps = re.findall(r"CTOrder\s*(?:==|<=|<|->)\s*\d+", clean)
    arity_counts: dict[str, int] = {}
    for entry in couplings:
        key = str(entry["arity"])
        arity_counts[key] = arity_counts.get(key, 0) + 1

    return {
        "path": str(path),
        "sha256": sha256_file(path),
        "analytical_coupling_count": len(couplings),
        "arity_counts": arity_counts,
        "analytical_couplings": couplings,
        "ct_order_guards_in_text": sorted(set(ct_caps)),
        "has_truncation_rules": bool(truncation_rules_text),
        "truncation_rules_preview": truncation_rules_text[:4000],
        "has_generic_propagators": bool(propagators_text),
        "has_last_generic_rules": bool(last_rules_text),
    }


def inspect_abiss_sources(abiss_dir: str | Path) -> dict:
    """Read-only static inspection of ABISS (`Abiss.m` and helper `.m` files).

    Documents `ExtractAmplitude`, `SetZeroMassParticles`, colour/Dirac algebra
    expectations, expected physics symbol names, and particle IDs referenced by
    ABISS. Explicitly skips any model `.mod` files.
    """
    base = Path(abiss_dir).resolve(strict=True)
    m_files = sorted(
        p for p in base.rglob("*.m")
        if p.is_file()
        and p.suffix == ".m"
        and "example" not in {part.lower() for part in p.parts}
        and "models" not in {part.lower() for part in p.relative_to(base).parts}
    )
    scanned_files: list[dict] = []
    function_defs: dict[str, list[str]] = {}
    target_functions = (
        "ExtractAmplitude",
        "SetZeroMassParticles",
        "ComputeColourFactor",
        "ColourAlgebra",
        "ColorAlgebra",
        "AmpSquare",
        "DiracAlgebra",
        "ComputeDimRem",
        "GenerateDiagrams",
        "InsertFields",
        "CreateFeynAmp",
        "CreateCTTopologies",
        "LoadModel",
    )
    symbol_hits: dict[str, list[str]] = {}
    particle_id_hits: set[str] = set()
    probe_symbols = sorted(
        set(
            list(ABISS_EXPECTED_LOWERCASE_SYMBOLS.keys())
            + list(ABISS_EXPECTED_LOWERCASE_SYMBOLS.values())
            + ["SUNT", "SUNF", "IndexDelta", "Colour", "Gluon", "CKM", "CKMC", "GaugeXi",
               "SW2", "CW2", "sw2", "cw2", "MW2", "MZ2", "MH2", "mw2", "mz2", "mh2",
               "NonCommutative", "DiracSpinor", "ChiralityProjector", "DiracMatrix",
               "FourVector", "MetricTensor", "SumOver", "Index"]
        )
    )

    for path in m_files:
        rel = str(path.relative_to(base))
        raw = path.read_text(encoding="utf-8", errors="replace")
        clean = _strip_wl_comments(raw)
        scanned_files.append({"relative_path": rel, "bytes": path.stat().st_size, "sha256": sha256_file(path)})

        for fn in target_functions:
            if re.search(rf"\b{re.escape(fn)}\s*\[", clean):
                function_defs.setdefault(fn, []).append(rel)

        for sym in probe_symbols:
            if re.search(rf"(?<![A-Za-z0-9`$]){re.escape(sym)}(?![A-Za-z0-9`$])", clean):
                symbol_hits.setdefault(sym, []).append(rel)

        for m in re.finditer(r"\b([VSUF])\[(\d+(?:\s*,\s*[^\]]+)?)\]", clean):
            head, arg = m.group(1), re.sub(r"\s+", "", m.group(2))
            if len(arg) <= 24:
                particle_id_hits.add(f"{head}[{arg}]")

    return {
        "abiss_dir": str(base),
        "scanned_files": scanned_files,
        "functions_found": function_defs,
        "symbol_occurrences": {k: sorted(set(v)) for k, v in sorted(symbol_hits.items())},
        "particle_ids_referenced": sorted(particle_id_hits),
        "canonical_symbol_map": dict(ABISS_EXPECTED_LOWERCASE_SYMBOLS),
    }


def validate_interface_contract(contract: dict) -> list[str]:
    """Return a list of schema/contract errors (empty list means valid)."""
    errors: list[str] = []
    if not isinstance(contract, dict):
        return ["Contract must be a JSON object"]

    if contract.get("schema_version") != SCHEMA_VERSION:
        errors.append(f"Unexpected schema_version: {contract.get('schema_version')!r}")

    for section in ("provenance", "generic_model", "abiss_contract", "merged_base", "verification"):
        if not isinstance(contract.get(section), dict):
            errors.append(f"Missing or invalid top-level section: {section}")

    prov = contract.get("provenance") or {}
    for key in ("smbgf_mod", "qcd_mod", "lorentzbgf_gen", "abiss_m"):
        if not prov.get(key):
            errors.append(f"provenance missing {key}")

    gen = contract.get("generic_model") or {}
    if not gen.get("active_generic_model_path"):
        errors.append("generic_model missing active_generic_model_path")
    if not isinstance(gen.get("ct_order_support"), dict):
        errors.append("generic_model missing ct_order_support")
    else:
        for struct_key in ("S", "V-V", "F-F", "S-S", "V-S", "3-point", "4-point"):
            entry = gen["ct_order_support"].get(struct_key)
            if not isinstance(entry, dict) or entry.get("ct2_supported") is not True:
                errors.append(f"generic_model ct_order_support[{struct_key!r}] does not confirm ct2_supported=True")

    abiss = contract.get("abiss_contract") or {}
    sym_map = abiss.get("native_to_abiss_symbols")
    if not isinstance(sym_map, dict):
        errors.append("abiss_contract missing native_to_abiss_symbols")
    else:
        for req in ("SW", "CW", "MW", "MZ", "MH", "ME", "MM", "ML", "MU", "MD", "MS", "MC", "MB", "MT", "EL", "GS"):
            if req not in sym_map:
                errors.append(f"abiss_contract.native_to_abiss_symbols missing {req}")
    if not isinstance(abiss.get("particle_ids"), dict) or not abiss["particle_ids"]:
        errors.append("abiss_contract missing particle_ids")

    base = contract.get("merged_base") or {}
    if not base.get("path"):
        errors.append("merged_base missing path")
    if not isinstance(base.get("classes_count"), int) or base["classes_count"] <= 0:
        errors.append("merged_base classes_count must be positive int")
    if not isinstance(base.get("couplings_count"), int) or base["couplings_count"] <= 0:
        errors.append("merged_base couplings_count must be positive int")
    if not isinstance(base.get("ct1_nonzero_count"), int) or base["ct1_nonzero_count"] <= 0:
        errors.append("merged_base ct1_nonzero_count must be positive int")

    verif = contract.get("verification") or {}
    if verif.get("passed") is not True:
        errors.append("verification.passed is not True")
    if verif.get("warning_count", 1) != 0:
        errors.append(f"verification.warning_count must be 0, got {verif.get('warning_count')!r}")

    return errors


def load_interface_contract(path: str | Path) -> dict:
    contract = read_json(Path(path))
    errors = validate_interface_contract(contract)
    if errors:
        raise ValueError("Invalid Step 1 interface contract:\n- " + "\n- ".join(errors))
    return contract


def submit_step1(
    root: str | Path,
    *,
    attempt: str = "v1",
    config: Step1Config | None = None,
) -> dict:
    """Submit Step 1 (`step1_merge_base.wls`) through the confined JobRunner."""
    cfg = config or Step1Config()
    workspace = Workspace(root)
    sources = resolve_readonly_sources(workspace.root, cfg)

    script_path = (workspace.root / cfg.script_rel).resolve(strict=True)
    work_dir = workspace.directory(cfg.output_rel)
    tmp_dir = workspace.directory(work_dir / "tmp")
    userbase = workspace.wolfram_userbase(noinit=True)

    run_config = {
        "schema_version": SCHEMA_VERSION,
        "workspace_root": str(workspace.root),
        "output_dir": str(work_dir),
        "sources": asdict(sources),
        "source_checksums": sources.checksums(),
        "emit_extended_generic_if_needed": cfg.emit_extended_generic_if_needed,
    }
    config_path = work_dir / "step1_config.json"
    atomic_json(config_path, run_config)

    # Also write static inspection snapshot so Step 1 Wolfram output can be enriched cleanly.
    static_audit = {
        "generic_static": inspect_generic_file_text(sources.lorentzbgf_gen),
        "abiss_static": inspect_abiss_sources(sources.abiss_dir),
    }
    atomic_json(work_dir / "step1_static_audit.json", static_audit)

    env = {
        "HEP_STEP1_CONFIG": str(config_path),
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
        env["WOLFRAMINIT"] = f"-pwfile {cfg.wolfram_license_path}"
    job_id = identifier(f"model-codegen-step1-{identifier(attempt)}")
    argv = [cfg.wolfram_kernel, "-noinit", "-script", str(script_path)]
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
        "sources": asdict(sources),
        "job": job,
    }


def sync_step1_artifacts(root: str | Path, work_dir: str | Path,
                         artifacts_rel: str = "fixtures/model_codegen/artifacts") -> dict[str, str]:
    """Copy Step 1 deliverables from runtime directory into repo artifacts directory."""
    workspace = Workspace(root)
    src_dir = workspace.writable(work_dir)
    dst_dir = workspace.directory(artifacts_rel)
    copied: dict[str, str] = {}
    for name in (
        "interface_contract.json",
        "native_smbgfqcd_1loop_base.m",
        "Lorentzbgf_2Loop.gen",
    ):
        src = src_dir / name
        if src.is_file():
            dst = workspace.writable(dst_dir / name)
            shutil.copyfile(src, dst)
            copied[name] = str(dst)
    return copied


def run_step1(
    root: str | Path,
    *,
    attempt: str = "v1",
    config: Step1Config | None = None,
    sync_artifacts: bool = True,
) -> dict:
    """Run Step 1 to completion, merge static+Wolfram contract data, and validate."""
    cfg = config or Step1Config()
    workspace = Workspace(root)
    submission = submit_step1(workspace.root, attempt=attempt, config=cfg)
    runner = JobRunner(workspace.root)
    job = runner.wait(submission["job_id"], timeout_seconds=cfg.timeout_seconds + 30)
    work_dir = Path(submission["work_dir"])

    if job.get("state") != "SUCCEEDED":
        stderr_path = Path(job.get("stderr", ""))
        stdout_path = Path(job.get("stdout", ""))
        stderr_tail = stderr_path.read_text(errors="replace")[-2000:] if stderr_path.is_file() else ""
        stdout_tail = stdout_path.read_text(errors="replace")[-2000:] if stdout_path.is_file() else ""
        raise RuntimeError(
            f"Step 1 job {submission['job_id']} did not succeed (state={job.get('state')}, "
            f"exit_code={job.get('exit_code')}):\nSTDOUT:\n{stdout_tail}\nSTDERR:\n{stderr_tail}"
        )

    contract_path = work_dir / "interface_contract.json"
    if not contract_path.is_file():
        raise FileNotFoundError(f"Step 1 succeeded but did not emit {contract_path}")

    contract = read_json(contract_path)
    static_audit_path = work_dir / "step1_static_audit.json"
    if static_audit_path.is_file():
        static_audit = read_json(static_audit_path)
        contract.setdefault("static_audit", static_audit)
        # Re-hash generated outputs deterministically.
        base_path = work_dir / "native_smbgfqcd_1loop_base.m"
        if base_path.is_file():
            contract.setdefault("merged_base", {})["sha256"] = sha256_file(base_path)
        ext_gen = work_dir / "Lorentzbgf_2Loop.gen"
        if ext_gen.is_file():
            contract.setdefault("generic_model", {})["extended_generic_sha256"] = sha256_file(ext_gen)
        atomic_json(contract_path, contract)

    errors = validate_interface_contract(contract)
    if errors:
        raise ValueError("Step 1 contract validation failed:\n- " + "\n- ".join(errors))

    synced = sync_step1_artifacts(workspace.root, work_dir, cfg.artifacts_rel) if sync_artifacts else {}
    return {
        "job": job,
        "work_dir": str(work_dir),
        "contract_path": str(contract_path),
        "synced_artifacts": synced,
        "contract": contract,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run Step 1: Official SMbgf+QCD Base Merger & ABISS Contract")
    parser.add_argument("--root", default=".", help="Writable workspace root")
    parser.add_argument("--attempt", default="v1", help="Unique attempt identifier for JobRunner")
    parser.add_argument("--feynarts-dir", default=None, help="Explicit read-only FeynArts directory")
    parser.add_argument("--abiss-dir", default=None, help="Explicit read-only ABISS directory")
    parser.add_argument("--formcalc-dir", default=None, help="Explicit read-only FormCalc directory")
    parser.add_argument("--cpu", type=int, default=100, help="CPU core ID for JobRunner")
    parser.add_argument("--timeout", type=int, default=300, help="Timeout seconds")
    parser.add_argument("--no-sync", action="store_true", help="Do not copy artifacts to fixtures/model_codegen/artifacts")
    args = parser.parse_args(argv)

    cfg = Step1Config(
        feynarts_dir=args.feynarts_dir,
        abiss_dir=args.abiss_dir,
        formcalc_dir=args.formcalc_dir,
        timeout_seconds=args.timeout,
        cpu_ids=(args.cpu,),
    )
    result = run_step1(args.root, attempt=args.attempt, config=cfg, sync_artifacts=not args.no_sync)
    summary = {
        "job_id": result["job"]["job_id"],
        "state": result["job"]["state"],
        "work_dir": result["work_dir"],
        "synced_artifacts": result["synced_artifacts"],
        "classes_count": result["contract"]["merged_base"]["classes_count"],
        "couplings_count": result["contract"]["merged_base"]["couplings_count"],
        "ct1_nonzero_count": result["contract"]["merged_base"]["ct1_nonzero_count"],
        "extended_generic_emitted": result["contract"]["generic_model"].get("extended_generic_emitted"),
        "warning_count": result["contract"]["verification"]["warning_count"],
    }
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
