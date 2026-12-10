"""Step 2 & Step 3: Clean-Room 2-Loop BGF + CMS Algebraic Renormalization Compiler.

Consumes Step 1's `interface_contract.json` and `native_smbgfqcd_1loop_base.m`
(merged strictly from official FeynArts `SMbgf.mod` + `SMQCD.mod` + `Lorentzbgf.gen`)
and runs `fixtures/model_codegen/step2_3_upgrade_cms_2loop.wls` through the confined
`JobRunner` to:
  1. Perform Step 2 table-wide 1-loop renormalization calibration verifying 100%
     exact symbolic zero residual (`Simplify[R1_Auto - Official_CT1] === 0`).
  2. Perform Step 3 CMS analytic cleansing (zero illegal `Re`/`Im`/`Conjugate`
     outside `CKM`) + exact 2-loop matrix square-root (`Z^{1/2}`), PRTS tadpole,
     quantum `1L x 1LCT` extension, and bi-graded coupling-order codegen emitting
     `SMbgfQCD_CMS_2Loop.mod`.
  3. Audit the generated model independently in Python (delimiter balance, AST-safe
     CMS cleanliness, required sections) and validate `step2_step3_compile_report.json`
     explicitly (never inferring physics acceptance from exit code 0).
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import json
from pathlib import Path
import re
import shutil
import sys
from typing import Any

from ..paths import Workspace, atomic_json, identifier, read_json
from ..runner import JobRunner
from ..symbolic_audit import _check_wolfram_delimiters
from .interface import (
    DEFAULT_WOLFRAM_KERNEL,
    DEFAULT_WOLFRAM_LICENSE,
    load_interface_contract,
    sha256_file,
)

SCHEMA_VERSION = "bgf_cms_2loop.step2_3.compile_report.v1"

_ILLEGAL_CMS_FUNC_RE = re.compile(
    r"(?<![A-Za-z0-9`$])(Re|Im|Conjugate|ComplexConjugate|Abs|ConjugateTranspose)\s*\["
)
_ALLOWED_CKM_CONJ_RE = re.compile(
    r"^\s*(?:(?:Global`|FeynArts`)?(?:CKM|CKMC))\s*(?:\[[^\]]*\])?\s*$"
)
_MINUS_ONE_EIGHTH_DZ1_SQ_RE = re.compile(
    r"-\s*(?:\(\s*1\s*/\s*8\s*\)\s*\*?\s*dZ[A-Za-z0-9_]+(?:\[[^\]]*\])?\s*\^\s*2"
    r"|dZ[A-Za-z0-9_]+(?:\[[^\]]*\])?\s*\^\s*2\s*/\s*8\b)"
)

REQUIRED_MODEL_MARKERS: tuple[str, ...] = (
    "M$ClassesDescription",
    "M$CouplingMatrices",
    "M$CMSRelations",
    "M$BGF1LoopIdentities",
    "M$BGF2LoopIdentities",
    "M$BGFIdentities",
    "M$BiGradedCouplingOrderRules",
    "CouplingOrderTag",
    "FilterCouplingOrder",
)

REQUIRED_EXPLICIT_RC_SYMBOLS: tuple[str, ...] = (
    "dZe1",
    "dZe2",
    "dSW1",
    "dSW2",
    "dCW1",
    "dCW2",
    "dMWsq1",
    "dMWsq2",
    "dMZsq1",
    "dMZsq2",
    "dMHsq1",
    "dMHsq2",
    "dT1",
    "dT2",
    "dZAA1",
    "dZAA2",
    "dZZZ1",
    "dZZZ2",
    "dZAZ1",
    "dZAZ2",
    "dZZA1",
    "dZZA2",
    "dZW1",
    "dZW2",
    "dZH1",
    "dZH2",
    "dMf1",
    "dMf2",
    "dZfL1",
    "dZfL2",
    "dZfR1",
    "dZfR2",
    "dZgs1",
    "dZgs2",
    "dZGG1",
    "dZGG2",
)


@dataclass(frozen=True)
class Step23Config:
    interface_contract_rel: str = "fixtures/model_codegen/artifacts/interface_contract.json"
    output_rel: str = "runtime/model_codegen/step2_3"
    final_output_rel: str = "fixtures/model_codegen/output"
    script_rel: str = "fixtures/model_codegen/step2_3_upgrade_cms_2loop.wls"
    wolfram_kernel: str = DEFAULT_WOLFRAM_KERNEL
    wolfram_license_path: str = DEFAULT_WOLFRAM_LICENSE
    timeout_seconds: int = 600
    cpu_ids: tuple[int, ...] = (100,)
    skip_live_feynarts_abiss_check: bool = False


def strip_wolfram_comments_and_strings(text: str) -> str:
    """Strip nested Wolfram (* ... *) comments and string literals for AST-safe scanning."""
    out: list[str] = []
    comment_depth = 0
    in_str = False
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        nxt = text[i + 1] if i + 1 < n else ""
        if in_str:
            if ch == "\\" and i + 1 < n:
                i += 2
                continue
            if ch == '"':
                in_str = False
                out.append('""')
            i += 1
            continue
        if comment_depth > 0:
            if ch == "(" and nxt == "*":
                comment_depth += 1
                i += 2
                continue
            if ch == "*" and nxt == ")":
                comment_depth -= 1
                i += 2
                continue
            if ch == "\n":
                out.append("\n")
            i += 1
            continue
        if ch == "(" and nxt == "*":
            comment_depth += 1
            i += 2
            continue
        if ch == '"':
            in_str = True
            i += 1
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _extract_balanced_bracket_arg(text: str, open_bracket_idx: int) -> tuple[str, int]:
    if text[open_bracket_idx] != "[":
        raise ValueError(f"Expected '[' at offset {open_bracket_idx}")
    depth = 0
    i = open_bracket_idx
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
            if depth == 0:
                return text[open_bracket_idx + 1 : i], i + 1
        i += 1
    raise ValueError(f"Unclosed '[' at offset {open_bracket_idx}")


def scan_illegal_cms_constructs(text: str, source_label: str = "<memory>") -> list[dict[str, str]]:
    """AST-safe static scan for illegal Re/Im/Conjugate/Abs outside CKM/CKMC."""
    clean = strip_wolfram_comments_and_strings(text)
    hits: list[dict[str, str]] = []
    for match in _ILLEGAL_CMS_FUNC_RE.finditer(clean):
        fn = match.group(1)
        bracket_idx = match.end() - 1
        arg, _ = _extract_balanced_bracket_arg(clean, bracket_idx)
        if fn in {"Conjugate", "ComplexConjugate"} and _ALLOWED_CKM_CONJ_RE.match(arg):
            continue
        hits.append({
            "source": source_label,
            "head": fn,
            "argument": arg.strip()[:200],
        })
    return hits


def audit_generated_model_text(text: str, source_label: str = "SMbgfQCD_CMS_2Loop.mod") -> dict[str, Any]:
    """Independent Python static audit of generated SMbgfQCD_CMS_2Loop.mod text."""
    errors: list[str] = []

    try:
        _check_wolfram_delimiters(text)
        delimiters_ok = True
    except Exception as exc:  # noqa: BLE001
        delimiters_ok = False
        errors.append(f"Wolfram delimiter/string balance error in {source_label}: {exc}")

    illegal_cms_hits = scan_illegal_cms_constructs(text, source_label=source_label)
    if illegal_cms_hits:
        errors.append(
            f"Found {len(illegal_cms_hits)} illegal Re/Im/Conjugate/Abs constructs outside CKM "
            f"(first: {illegal_cms_hits[0]})"
        )

    clean = strip_wolfram_comments_and_strings(text)
    missing_markers = [m for m in REQUIRED_MODEL_MARKERS if m not in clean]
    if missing_markers:
        errors.append(f"Missing required model sections/markers: {missing_markers}")

    # Isolate M$CouplingMatrices section for RC presence checks.
    cm_start = clean.find("M$CouplingMatrices")
    cm_end = clean.find("M$LastModelRules", cm_start) if cm_start >= 0 else -1
    cm_body = clean[cm_start:cm_end] if (cm_start >= 0 and cm_end > cm_start) else clean

    missing_rcs = [
        sym for sym in REQUIRED_EXPLICIT_RC_SYMBOLS
        if not re.search(rf"(?<![A-Za-z0-9_`$]){re.escape(sym)}(?![A-Za-z0-9_])", cm_body)
    ]
    if missing_rcs:
        errors.append(f"Missing explicit uncollapsed RC symbols in M$CouplingMatrices: {missing_rcs}")

    minus_eighth_matches = len(_MINUS_ONE_EIGHTH_DZ1_SQ_RE.findall(cm_body))
    if minus_eighth_matches == 0:
        errors.append("Expected explicit -1/8 (dZ^(1))^2 terms in M$CouplingMatrices, found 0")

    return {
        "source": source_label,
        "bytes": len(text.encode("utf-8")),
        "delimiters_balanced": delimiters_ok,
        "illegal_cms_count": len(illegal_cms_hits),
        "illegal_cms_hits": illegal_cms_hits[:20],
        "missing_markers": missing_markers,
        "missing_rc_symbols": missing_rcs,
        "minus_one_eighth_dz1_sq_count": minus_eighth_matches,
        "errors": errors,
        "passed": len(errors) == 0,
    }


def validate_compile_report(report: dict[str, Any], *, require_live_checks: bool = True) -> list[str]:
    """Explicit scientific & schema validation of step2_step3_compile_report.json.

    Never infers acceptance from process exit code 0; inspects Step 2 calibration,
    Step 3 coverage metrics, and every self-check explicitly.
    """
    errors: list[str] = []
    if not isinstance(report, dict):
        return ["Compile report must be a JSON object"]

    if report.get("schema_version") != SCHEMA_VERSION:
        errors.append(f"Unexpected schema_version: {report.get('schema_version')!r}")

    if report.get("passed") is not True:
        errors.append(f"Top-level passed is not True (passed={report.get('passed')!r}, error={report.get('error')!r})")

    step2 = report.get("step2_calibration")
    if not isinstance(step2, dict):
        errors.append("Missing step2_calibration section")
    else:
        if step2.get("passed") is not True:
            errors.append("step2_calibration.passed is not True")
        if step2.get("mismatch_count", -1) != 0:
            errors.append(f"step2_calibration.mismatch_count must be 0, got {step2.get('mismatch_count')!r}")
        total_ct1 = step2.get("official_nonzero_ct1_total", 0)
        matched_ct1 = step2.get("official_nonzero_ct1_matched_with_l971_diag", 0)
        if not isinstance(total_ct1, int) or total_ct1 <= 0:
            errors.append(f"step2_calibration.official_nonzero_ct1_total must be > 0, got {total_ct1!r}")
        elif matched_ct1 != total_ct1:
            errors.append(f"step2_calibration matched {matched_ct1}/{total_ct1} official CT1 entries")

    step3 = report.get("step3_codegen")
    if not isinstance(step3, dict):
        errors.append("Missing step3_codegen section")
    else:
        for metric in (
            "classes_count",
            "total_couplings",
            "ct1_nonzero_count",
            "ct2_nonzero_count",
            "higgs_scalar_ct2_nonzero_count",
            "gauge_3v4v_ct2_nonzero_count",
            "fermion_ct2_nonzero_count",
        ):
            val = step3.get(metric)
            if not isinstance(val, int) or val <= 0:
                errors.append(f"step3_codegen.{metric} must be positive int, got {val!r}")

    self_checks = report.get("self_checks")
    if not isinstance(self_checks, dict):
        errors.append("Missing self_checks section")
    else:
        required_always = ("gate2_1_ast_cms_clean", "bi_graded_coupling_order_algebra")
        required_live = (
            "gate0_2_feynarts_abiss_ct012",
            "gate2_2_propagator_sign_calibration",
            "internal_gate3_2loop_bgf_ward",
        )
        for key in required_always + (required_live if require_live_checks else ()):
            entry = self_checks.get(key)
            if not isinstance(entry, dict) or entry.get("passed") is not True:
                errors.append(f"self_checks[{key!r}] did not pass: {entry!r}")

        if require_live_checks:
            g02 = self_checks.get("gate0_2_feynarts_abiss_ct012") or {}
            if g02.get("warning_count", 1) != 0:
                errors.append(
                    f"gate0_2_feynarts_abiss_ct012.warning_count must be 0, got {g02.get('warning_count')!r}"
                )

    py_audit = report.get("python_static_audit")
    if isinstance(py_audit, dict) and py_audit.get("passed") is not True:
        errors.append(f"python_static_audit failed: {py_audit.get('errors')}")

    return errors


def _resolve_step1_artifact_path(declared_path: str, contract_dir: Path, fallback_name: str) -> Path:
    """Resolve a Step 1 artifact path, falling back to sibling under contract_dir if relocated."""
    if declared_path:
        candidate = Path(declared_path)
        if candidate.is_file():
            return candidate.resolve()
    sibling = contract_dir / fallback_name
    if sibling.is_file():
        return sibling.resolve()
    raise FileNotFoundError(
        f"Cannot locate Step 1 artifact {fallback_name!r}; checked {declared_path!r} and {sibling}"
    )


def submit_step2_3(
    root: str | Path,
    *,
    attempt: str = "v1",
    config: Step23Config | None = None,
) -> dict[str, Any]:
    """Submit Step 2 & Step 3 (`step2_3_upgrade_cms_2loop.wls`) via confined JobRunner."""
    cfg = config or Step23Config()
    workspace = Workspace(root)

    contract_path = (workspace.root / cfg.interface_contract_rel).resolve(strict=True)
    contract = load_interface_contract(contract_path)
    contract_dir = contract_path.parent

    native_base_path = _resolve_step1_artifact_path(
        str((contract.get("merged_base") or {}).get("path", "")),
        contract_dir,
        "native_smbgfqcd_1loop_base.m",
    )
    generic_model_path = _resolve_step1_artifact_path(
        str((contract.get("generic_model") or {}).get("active_generic_model_path", "")),
        contract_dir,
        "Lorentzbgf_2Loop.gen",
    )

    script_path = (workspace.root / cfg.script_rel).resolve(strict=True)
    attempt_id = identifier(attempt)
    work_dir = workspace.directory(f"{cfg.output_rel}/{attempt_id}")
    tmp_dir = workspace.directory(work_dir / "tmp")
    userbase = workspace.wolfram_userbase(noinit=True)

    prov = contract.get("provenance") or {}
    model_output_path = work_dir / "SMbgfQCD_CMS_2Loop.mod"
    r1_auto_output_path = work_dir / "step2_r1_auto.m"
    report_output_path = work_dir / "step2_step3_compile_report.json"

    run_config = {
        "schema_version": SCHEMA_VERSION,
        "workspace_root": str(workspace.root),
        "output_dir": str(work_dir),
        "interface_contract_path": str(contract_path),
        "native_base_m_path": str(native_base_path),
        "generic_model_path": str(generic_model_path),
        "feynarts_dir": str(prov.get("feynarts_dir", "")),
        "abiss_dir": str(prov.get("abiss_dir", "")),
        "abiss_m": str(prov.get("abiss_m", "")),
        "wolfram_kernel": str(cfg.wolfram_kernel),
        "model_output_path": str(model_output_path),
        "r1_auto_output_path": str(r1_auto_output_path),
        "report_output_path": str(report_output_path),
        "skip_live_feynarts_abiss_check": cfg.skip_live_feynarts_abiss_check,
    }
    config_path = work_dir / "step2_3_config.json"
    atomic_json(config_path, run_config)

    env = {
        "HEP_STEP23_CONFIG": str(config_path),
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
    job_id = identifier(f"model-codegen-step23-{identifier(attempt)}")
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
        "model_output_path": str(model_output_path),
        "r1_auto_output_path": str(r1_auto_output_path),
        "report_output_path": str(report_output_path),
        "job": job,
    }


def sync_step2_3_outputs(
    root: str | Path,
    work_dir: str | Path,
    final_output_rel: str = "fixtures/model_codegen/output",
) -> dict[str, str]:
    """Copy verified Step 2 & Step 3 deliverables into fixtures/model_codegen/output."""
    workspace = Workspace(root)
    src_dir = workspace.writable(work_dir)
    dst_dir = workspace.directory(final_output_rel)
    copied: dict[str, str] = {}
    for name in (
        "SMbgfQCD_CMS_2Loop.mod",
        "step2_r1_auto.m",
        "step2_step3_compile_report.json",
    ):
        src = src_dir / name
        if src.is_file():
            dst = workspace.writable(dst_dir / name)
            shutil.copyfile(src, dst)
            copied[name] = str(dst)
    return copied


def run_step2_3(
    root: str | Path,
    *,
    attempt: str = "v1",
    config: Step23Config | None = None,
    sync_outputs: bool = True,
) -> dict[str, Any]:
    """Execute Step 2 & Step 3 to completion, run independent Python audit, and validate."""
    cfg = config or Step23Config()
    workspace = Workspace(root)
    submission = submit_step2_3(workspace.root, attempt=attempt, config=cfg)
    runner = JobRunner(workspace.root)
    job = runner.wait(submission["job_id"], timeout_seconds=cfg.timeout_seconds + 30)
    work_dir = Path(submission["work_dir"])

    report_path = Path(submission["report_output_path"])
    model_path = Path(submission["model_output_path"])
    r1_auto_path = Path(submission["r1_auto_output_path"])

    if job.get("state") != "SUCCEEDED":
        stderr_path = Path(job.get("stderr", ""))
        stdout_path = Path(job.get("stdout", ""))
        stderr_tail = stderr_path.read_text(errors="replace")[-3000:] if stderr_path.is_file() else ""
        stdout_tail = stdout_path.read_text(errors="replace")[-3000:] if stdout_path.is_file() else ""
        report_hint = ""
        if report_path.is_file():
            try:
                report_hint = f"\nREPORT_ERROR: {read_json(report_path).get('error')}"
            except Exception:  # noqa: BLE001
                pass
        raise RuntimeError(
            f"Step 2/3 job {submission['job_id']} did not succeed (state={job.get('state')}, "
            f"exit_code={job.get('exit_code')}){report_hint}\nSTDOUT:\n{stdout_tail}\nSTDERR:\n{stderr_tail}"
        )

    if not report_path.is_file():
        raise FileNotFoundError(f"Step 2/3 finished without writing {report_path}")
    if not model_path.is_file():
        raise FileNotFoundError(f"Step 2/3 finished without writing {model_path}")

    report = read_json(report_path)
    model_text = model_path.read_text(encoding="utf-8", errors="replace")
    py_audit = audit_generated_model_text(model_text, source_label=model_path.name)
    report["python_static_audit"] = py_audit
    report["checksums"] = {
        "SMbgfQCD_CMS_2Loop.mod": sha256_file(model_path),
        "step2_r1_auto.m": sha256_file(r1_auto_path) if r1_auto_path.is_file() else None,
        "step2_3_upgrade_cms_2loop.wls": sha256_file((workspace.root / cfg.script_rel).resolve()),
    }
    report["job_id"] = submission["job_id"]
    if not py_audit["passed"]:
        report["passed"] = False
        report["error"] = "Python static audit failed: " + "; ".join(py_audit["errors"])
    atomic_json(report_path, report)

    errors = validate_compile_report(
        report,
        require_live_checks=not cfg.skip_live_feynarts_abiss_check,
    )
    if errors:
        raise ValueError("Step 2/3 compile report validation failed:\n- " + "\n- ".join(errors))

    synced = sync_step2_3_outputs(workspace.root, work_dir, cfg.final_output_rel) if sync_outputs else {}
    return {
        "job": job,
        "work_dir": str(work_dir),
        "model_path": str(model_path),
        "r1_auto_path": str(r1_auto_path),
        "report_path": str(report_path),
        "synced_outputs": synced,
        "report": report,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run Step 2 & Step 3: Clean-Room 2-Loop BGF + CMS Renormalization Compiler"
    )
    parser.add_argument("--root", default=".", help="Writable workspace root")
    parser.add_argument("--attempt", default="v1", help="Unique attempt identifier for JobRunner")
    parser.add_argument(
        "--interface-contract",
        default="fixtures/model_codegen/artifacts/interface_contract.json",
        help="Project-relative path to Step 1 interface_contract.json",
    )
    parser.add_argument("--cpu", type=int, default=100, help="CPU core ID for JobRunner")
    parser.add_argument("--timeout", type=int, default=600, help="Timeout seconds")
    parser.add_argument(
        "--skip-live-check",
        action="store_true",
        help="Skip live FeynArts+ABISS self-check inside Wolfram script",
    )
    parser.add_argument(
        "--no-sync",
        action="store_true",
        help="Do not copy outputs to fixtures/model_codegen/output",
    )
    args = parser.parse_args(argv)

    cfg = Step23Config(
        interface_contract_rel=args.interface_contract,
        timeout_seconds=args.timeout,
        cpu_ids=(args.cpu,),
        skip_live_feynarts_abiss_check=args.skip_live_check,
    )
    result = run_step2_3(
        args.root,
        attempt=args.attempt,
        config=cfg,
        sync_outputs=not args.no_sync,
    )
    rep = result["report"]
    s2 = rep.get("step2_calibration") or {}
    s3 = rep.get("step3_codegen") or {}
    sc = rep.get("self_checks") or {}
    summary = {
        "job_id": result["job"]["job_id"],
        "state": result["job"]["state"],
        "passed": rep.get("passed"),
        "step2_matched_ct1": f"{s2.get('official_nonzero_ct1_matched_with_l971_diag')}/{s2.get('official_nonzero_ct1_total')}",
        "step2_mismatch_count": s2.get("mismatch_count"),
        "total_couplings": s3.get("total_couplings"),
        "ct1_nonzero_count": s3.get("ct1_nonzero_count"),
        "ct2_nonzero_count": s3.get("ct2_nonzero_count"),
        "higgs_scalar_ct2_nonzero_count": s3.get("higgs_scalar_ct2_nonzero_count"),
        "gauge_3v4v_ct2_nonzero_count": s3.get("gauge_3v4v_ct2_nonzero_count"),
        "self_checks_passed": {k: v.get("passed") for k, v in sc.items()},
        "checksums": rep.get("checksums"),
        "synced_outputs": result["synced_outputs"],
    }
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
