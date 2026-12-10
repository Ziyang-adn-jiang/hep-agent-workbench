"""Two-level autonomous symbolic audit & bounded sandbox adapter repair.

Level 1 (`audit_symbolic_stage`):
  Inspects generated Born / ABISS / Kira-coefficient / Ward stage artifacts inside
  `runs/<run_id>/` for malformed string serialization (e.g. literal `"0"`),
  uncontracted colour/spinor/Lorentz operators (`SUNT` with symbolic indices,
  `SUNF`, `SumOver`, `DiracTrace`, `MatrixTrace`, `DiracSpinor`, `FermionChain`,
  `FourVector`, `MetricTensor`, `Eps`, `$Failed`, `Indeterminate`), 1PI partition
  closure, and unresolved `Global` symbols after numeric substitution.

Level 2 (`propose_adapter_patch`):
  Applies a bounded text replacement strictly inside the run-isolated code snapshot
  `runs/<run_id>/code/` on an explicit allowlist of adapter scripts, hardware-blocking
  physics inputs (`input.json`, `spec.json`, `plan.json`), process cards, and all
  Ward/IR/counterterm/assembly verification oracles, while recording full unified
  diffs in `runs/<run_id>/adapter_patches.json` for human review gates.
"""
from __future__ import annotations

import ast
from datetime import datetime, timezone
import difflib
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil

from .paths import REPO_ROOT, Workspace, atomic_json, identifier, read_json
from .process_discovery import DEFAULT_LICENSE, DEFAULT_WOLFRAM
from .runner import JobRunner

AUDIT_STAGES = ("born", "abiss", "coefficients", "ward")
MAX_ADAPTER_PATCHES_PER_RUN = 6

ALLOWLISTED_ADAPTER_RELPATHS: tuple[str, ...] = (
    "fixtures/native_contribution/common.wl",
    "fixtures/native_contribution/born.wls",
    "fixtures/native_contribution/abiss_generate.wls",
    "fixtures/native_contribution/coefficients.wls",
    "fixtures/native_contribution/prepare_transport.wls",
    "fixtures/native_contribution/export_boundary_request.wls",
    "fixtures/native_nlo_full/common_nlo.wl",
    "fixtures/native_nlo_full/se_vv_generate_and_integrate.wls",
    "scripts/native_contribution_stage.py",
    "scripts/native_nlo_full_stage.py",
)

BLOCKED_VERIFICATION_ORACLES: tuple[str, ...] = (
    "input.json",
    "spec.json",
    "plan.json",
    "fixtures/common/heavy_quark_ir.wl",
    "fixtures/native_contribution/ward_verify.wls",
    "fixtures/native_contribution/ward_denner_bfm.wls",
    "fixtures/native_contribution/check_transport.wls",
    "fixtures/native_contribution/assemble.wls",
    "fixtures/native_nlo_full/cms_counterterms.wls",
    "fixtures/native_nlo_full/ward_full_bfm.wls",
    "fixtures/native_nlo_full/assemble_full_nlo.wls",
)

_FORBIDDEN_PATCH_SNIPPETS: tuple[str, ...] = (
    "Run[",
    "RunProcess",
    "StartProcess",
    'Import["!',
    'OpenRead["!',
    'OpenWrite["!',
    "DeleteFile",
    "DeleteDirectory",
    "RenameFile",
    "CopyFile",
    "os.system",
    "subprocess.Popen",
    "subprocess.run",
    "subprocess.call",
    "eval(",
    "exec(",
    "__import__",
    "shutil.rmtree",
)

_FORBIDDEN_ALGEBRA_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("uncontracted_dirac_spinor", re.compile(r"\b(?:Global`|FeynArts`)?DiracSpinor\s*\[")),
    ("uncontracted_dirac_slash", re.compile(r"\b(?:Global`|FeynArts`)?DiracSlash\s*\[")),
    ("uncontracted_dirac_matrix", re.compile(r"\b(?:Global`|FeynArts`)?DiracMatrix\s*\[")),
    ("uncontracted_dirac_trace", re.compile(r"\b(?:Global`|FeynArts`)?(?:DiracTrace|MatrixTrace)\s*\[")),
    ("uncontracted_chirality", re.compile(r"\b(?:Global`|FeynArts`)?ChiralityProjector\s*\[")),
    ("uncontracted_fermion_chain", re.compile(r"\b(?:Global`|FeynArts`)?FermionChain\s*\[")),
    ("uncontracted_lorentz_vector", re.compile(r"\b(?:Global`|FeynArts`)?(?:FourVector|PolarizationVector|MetricTensor|Eps)\s*\[")),
    ("uncontracted_fain_index", re.compile(r"\b(?:ABISS`Private`)?FAIn\s*\[")),
    ("uncontracted_colour_sum", re.compile(r"\b(?:Global`|FeynArts`)?(?:SumOver|SUNF)\s*\[")),
    (
        "symbolic_sunt_generator",
        re.compile(
            r"\b(?:Global`|FeynArts`)?SUNT\s*\[\s*(?!(?:[1-8]\s*,\s*(?:[1-3]|(?:Global`)?o[12])\s*,\s*(?:[1-3]|(?:Global`)?o[12])|(?:[1-3]|(?:Global`)?o[12])\s*,\s*(?:[1-3]|(?:Global`)?o[12]))\s*\])"
        ),
    ),
    ("wolfram_evaluation_error", re.compile(r"\$Failed\b|\b(?:Indeterminate|ComplexInfinity|DirectedInfinity)\b")),
)

_QUOTED_EXPR_DEFECT = re.compile(
    r'(?:\A\s*"[^"]*"\s*\Z|->\s*"(?:0|Indeterminate|ComplexInfinity|\$Failed)"|\{\s*"0"(?:\s*,\s*"0")*\s*\})'
)
_GAUGE_XI_TAMPER = re.compile(r"GaugeXi[^\n]*->\s*(?!1\b)")


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _check_wolfram_delimiters(text: str) -> None:
    """Lightweight delimiter & string balance check on Wolfram `.wl` / `.wls` sources."""
    in_str = False
    comment_depth = 0
    stack: list[str] = []
    pairs = {"(": ")", "[": "]", "{": "}"}
    closers = {")": "(", "]": "[", "}": "{"}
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
        if ch in pairs:
            stack.append(ch)
        elif ch in closers:
            if not stack or stack[-1] != closers[ch]:
                raise ValueError(f"Unbalanced Wolfram delimiter '{ch}' at offset {i}")
            stack.pop()
        i += 1
    if in_str:
        raise ValueError("Unterminated string literal in Wolfram patch")
    if comment_depth != 0:
        raise ValueError("Unterminated (* ... *) comment in Wolfram patch")
    if stack:
        raise ValueError(f"Unclosed Wolfram delimiter '{stack[-1]}' in patched file")


def _collect_stage_expression_files(stage_dir: Path, stage: str, subsector: str | None) -> tuple[list[Path], Path | None]:
    expr_files: list[Path] = []
    work_dir: Path | None = None

    target_root = stage_dir / "subsectors" / subsector if subsector else stage_dir
    if (target_root / "work" / "point.json").is_file() and (target_root / "work" / "card.json").is_file():
        work_dir = target_root / "work"
    elif (stage_dir / "work" / "point.json").is_file() and (stage_dir / "work" / "card.json").is_file():
        work_dir = stage_dir / "work"

    if stage == "born":
        cand = stage_dir / "work" / "born_d_dim_interferences.m"
        if cand.is_file():
            expr_files.append(cand)
    elif stage == "abiss":
        if not subsector:
            se_proj = stage_dir / "se_vv_projected" / "interferences"
            for dim in ("dim4", "dim6", "dim8"):
                dpath = se_proj / dim
                if dpath.is_dir():
                    files = sorted(dpath.glob("Contribution_*.m"))
                    expr_files.extend(files[:6] + files[-2:] if len(files) > 8 else files)
        search_bases = [target_root] if subsector else [stage_dir, *sorted((stage_dir / "subsectors").glob("*"))]
        for base in search_bases:
            for gen in (base / "generated", base / "work" / "generated"):
                for sub_rel in ("interferences/dim4", "interferences/dim6", "interferences/dim8", "kira_input/dim4", "kira_input/dim6", "kira_input/dim8"):
                    dpath = gen / sub_rel
                    if dpath.is_dir():
                        files = sorted(dpath.glob("Contribution_*.m"))
                        expr_files.extend(files[:6] + files[-2:] if len(files) > 8 else files)
    elif stage == "coefficients":
        search_bases = [target_root] if subsector else [stage_dir, *sorted((stage_dir / "subsectors").glob("*"))]
        for base in search_bases:
            for croot in (base / "coefficients", base / "work" / "coefficients"):
                for dim in ("dim4", "dim6", "dim8"):
                    sc = croot / dim / "SectorCoefficients.m"
                    if sc.is_file():
                        expr_files.append(sc)
                    cfiles = sorted((croot / dim).glob("Coefficients_*.m")) if (croot / dim).is_dir() else []
                    expr_files.extend(cfiles[:4])
    elif stage == "ward":
        for cand_rel in ("work/ward_symbolic_residuals.m", "work/cms_ct/cms_counterterms_data.wl"):
            cand = target_root / cand_rel
            if cand.is_file():
                expr_files.append(cand)

    dedup: list[Path] = []
    seen: set[Path] = set()
    for p in expr_files:
        rp = p.resolve()
        if rp not in seen:
            seen.add(rp)
            dedup.append(p)
    return dedup, work_dir


def _static_scan_expression_file(path: Path) -> list[dict]:
    findings: list[dict] = []
    text = path.read_text(errors="replace")
    stripped = text.strip()
    if not stripped:
        findings.append({"file": str(path), "defect": "empty_expression_file", "detail": "Expression file is empty"})
        return findings
    if _QUOTED_EXPR_DEFECT.search(stripped):
        findings.append({
            "file": str(path),
            "defect": "string_serialized_expression",
            "detail": f"Quoted string literal found where symbolic Wolfram expression was expected: {stripped[:120]}",
        })
    for defect_name, pattern in _FORBIDDEN_ALGEBRA_PATTERNS:
        match = pattern.search(text)
        if match:
            snippet = text[max(0, match.start() - 12): min(len(text), match.end() + 48)].replace("\n", " ")
            findings.append({
                "file": str(path),
                "defect": defect_name,
                "detail": f"Matched '{match.group(0)}' in {path.name}: ...{snippet}...",
            })
    return findings


def audit_symbolic_stage(
    root: str | Path,
    run_id: str,
    stage: str = "abiss",
    subsector: str | None = None,
    *,
    run_wolfram_check: bool = True,
    wolfram_bin: Path = DEFAULT_WOLFRAM,
    license_file: Path = DEFAULT_LICENSE,
    cpu_ids: list[int] | None = None,
    timeout_seconds: int = 120,
) -> dict:
    """Level-1 symbolic/algebraic audit of a stage's generated expressions and reports."""
    identifier(run_id)
    if stage not in AUDIT_STAGES:
        raise ValueError(f"stage must be one of {AUDIT_STAGES}")
    if subsector is not None:
        identifier(subsector)

    workspace = Workspace(root)
    run_dir = workspace.writable(Path("runs") / run_id)
    if not run_dir.is_dir():
        raise FileNotFoundError(f"Unknown run_id: {run_id}")

    attempt_dirs = sorted((run_dir / "attempts" / stage).glob("[0-9]*")) if (run_dir / "attempts" / stage).is_dir() else []
    stage_dir = attempt_dirs[-1] if attempt_dirs else (run_dir / stage)
    if not stage_dir.is_dir():
        raise ValueError(f"Stage '{stage}' has no output directory yet under run {run_id}")

    target_dir = stage_dir / "subsectors" / subsector if subsector else stage_dir
    report_path = target_dir / "report.json"
    findings: list[dict] = []
    checks: list[dict] = []

    if report_path.is_file():
        rep = read_json(report_path)
        rep_passed = rep.get("passed") is True
        checks.append({"name": "stage_report_passed", "passed": rep_passed})
        if not rep_passed:
            failed_names = [c.get("name") for c in rep.get("checks", []) if c.get("passed") is not True]
            findings.append({
                "file": str(report_path),
                "defect": "stage_report_not_passed",
                "detail": rep.get("error") or f"Failed stage checks: {failed_names}",
            })
        if stage == "abiss" and not subsector:
            part = (rep.get("result_summary", {}).get("native_generation") or {}).get("partition_summary")
            if isinstance(part, dict):
                total_1pi = part.get("total_1pi_diagrams")
                parts_sum = sum(
                    int(part.get(k, 0))
                    for k in ("se_vv", "vtx_qqg", "vtx_qqv", "vtx_eev_vector_bridge", "vtx_eev_scalar_bridge_vanishing", "boxes_total")
                )
                closed = (total_1pi == parts_sum)
                checks.append({"name": "partition_1pi_sum_closed", "passed": closed})
                if not closed:
                    findings.append({
                        "file": str(report_path),
                        "defect": "1pi_partition_mismatch",
                        "detail": f"Partition sum {parts_sum} != total_1pi_diagrams {total_1pi}",
                    })
    else:
        checks.append({"name": "stage_report_present", "passed": False})
        findings.append({
            "file": str(report_path),
            "defect": "missing_stage_report",
            "detail": f"No report.json found at {report_path}",
        })

    expr_files, work_dir = _collect_stage_expression_files(stage_dir, stage, subsector)
    checks.append({"name": "expression_artifacts_found", "passed": len(expr_files) > 0})
    if not expr_files:
        findings.append({
            "file": str(target_dir),
            "defect": "no_expression_artifacts",
            "detail": f"No symbolic `.m`/`.wl` artifacts found under {target_dir}",
        })

    static_defects: list[dict] = []
    for fpath in expr_files:
        static_defects.extend(_static_scan_expression_file(fpath))
    checks.append({"name": "static_ast_free_of_strings_and_uncontracted_operators", "passed": len(static_defects) == 0})
    findings.extend(static_defects)

    audits_dir = run_dir / "audits"
    audits_dir.mkdir(exist_ok=True)
    existing = sorted(audits_dir.glob("audit_*.json"))
    seq = len(existing) + 1
    while True:
        audit_id = f"audit-{seq:02d}-{stage}" + (f"-{subsector}" if subsector else "")
        cand_job_id = f"{run_id}-{audit_id}"[:78]
        if not (audits_dir / f"audit_{seq:02d}_{stage}.json").exists() and not (workspace.root / "jobs" / cand_job_id).exists():
            break
        seq += 1

    wolfram_executed = False
    code_root = run_dir / "code"
    audit_wls = REPO_ROOT / "fixtures/common/audit_symbolic_stage.wls"
    if not audit_wls.is_file():
        audit_wls = code_root / "fixtures/common/audit_symbolic_stage.wls"
    abiss_path = workspace.root / "vendor/Abiss/Abiss.m"
    if not abiss_path.is_file():
        abiss_path = REPO_ROOT / "vendor/Abiss/Abiss.m"

    if (
        run_wolfram_check
        and expr_files
        and work_dir is not None
        and wolfram_bin.is_file()
        and abiss_path.is_file()
        and audit_wls.is_file()
    ):
        w_dir = audits_dir / f"{audit_id}_work"
        w_dir.mkdir(exist_ok=True)
        tmp_dir = w_dir / "tmp"
        tmp_dir.mkdir(exist_ok=True)
        manifest_path = w_dir / "manifest.json"
        w_out = w_dir / "wolfram_audit.json"
        atomic_json(
            manifest_path,
            {
                "work_dir": str(work_dir),
                "sample_files": [str(p) for p in expr_files[:18]],
            },
        )
        userbase = workspace.isolated_wolfram_userbase(w_dir / "wolfram_userbase_noinit", noinit=True)
        base_env = {
            k: v
            for k, v in os.environ.items()
            if k in {"PATH", "HOME", "USER", "LOGNAME", "LANG", "LC_ALL", "LD_LIBRARY_PATH"}
        }
        env = {
            **base_env,
            "OMP_NUM_THREADS": "1",
            "MKL_NUM_THREADS": "1",
            "OPENBLAS_NUM_THREADS": "1",
            "NUMEXPR_NUM_THREADS": "1",
            "VECLIB_MAXIMUM_THREADS": "1",
            "MPS_JOBS": "1",
            "HEP_AGENT_ROOT": str(workspace.root),
            "HEP_ABISS_PATH": str(abiss_path),
            "HEP_CONTRIBUTION_WORK": str(work_dir),
            "HEP_AUDIT_MANIFEST": str(manifest_path),
            "HEP_AUDIT_OUT": str(w_out),
            "TMPDIR": str(tmp_dir),
            "TMP": str(tmp_dir),
            "TEMP": str(tmp_dir),
            "WOLFRAM_USERBASE": str(userbase),
        }
        if license_file.is_file():
            env["WOLFRAMINIT"] = "-pwfile " + shlex.quote(str(license_file))

        chosen_cpus = cpu_ids
        if chosen_cpus is None and hasattr(os, "sched_getaffinity"):
            avail = os.sched_getaffinity(0)
            chosen_cpus = [100] if 100 in avail else [min(avail)]

        runner = JobRunner(workspace.root)
        job_id = f"{run_id}-{audit_id}"[:78]
        runner.submit(
            job_id,
            [str(wolfram_bin), "-noinit", "-noprompt", "-script", str(audit_wls)],
            cwd=w_dir,
            env=env,
            timeout_seconds=timeout_seconds,
            cpu_ids=chosen_cpus,
        )
        runner.wait(job_id, timeout_seconds=timeout_seconds + 5)
        if w_out.is_file():
            wolfram_executed = True
            w_res = read_json(w_out)
            w_ok = w_res.get("passed") is True
            checks.append({"name": "wolfram_numeric_symbol_closure_verified", "passed": w_ok})
            findings.extend(w_res.get("findings", []))

    passed = bool(checks) and all(c["passed"] is True for c in checks) and len(findings) == 0
    audit_record = {
        "audit_id": audit_id,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "run_id": run_id,
        "stage": stage,
        "subsector": subsector,
        "passed": passed,
        "wolfram_closure_executed": wolfram_executed,
        "checked_file_count": len(expr_files),
        "checked_files": [str(p.relative_to(run_dir)) for p in expr_files[:20]],
        "checks": checks,
        "findings": findings,
        "allowlisted_adapter_targets": list(ALLOWLISTED_ADAPTER_RELPATHS),
    }
    out_file = audits_dir / f"audit_{seq:02d}_{stage}.json"
    atomic_json(out_file, audit_record)
    audit_record["audit_report_path"] = str(out_file)
    return audit_record


def propose_adapter_patch(
    root: str | Path,
    run_id: str,
    target_relpath: str,
    old_text: str,
    new_text: str,
    rationale: str,
) -> dict:
    """Level-2 bounded sandbox patch strictly inside `runs/<run_id>/code/`."""
    identifier(run_id)
    workspace = Workspace(root)
    run_dir = workspace.writable(Path("runs") / run_id)
    if not run_dir.is_dir():
        raise FileNotFoundError(f"Unknown run_id: {run_id}")
    code_root = (run_dir / "code").resolve()
    if not code_root.is_dir():
        raise ValueError(f"Run {run_id} has no isolated code snapshot directory")

    norm_rel = target_relpath.strip().lstrip("./").replace("\\", "/")
    if norm_rel in BLOCKED_VERIFICATION_ORACLES or any(norm_rel.endswith("/" + b) for b in ("input.json", "spec.json", "plan.json")):
        raise ValueError(
            f"Hardware-blocked target '{norm_rel}': physics inputs, renormalization schemes, and Ward/IR/assembly verification oracles are immutable."
        )
    if norm_rel not in ALLOWLISTED_ADAPTER_RELPATHS:
        raise ValueError(
            f"Target '{norm_rel}' is outside the allowlisted adapter sandbox; allowed targets: {list(ALLOWLISTED_ADAPTER_RELPATHS)}"
        )
    if not isinstance(rationale, str) or len(rationale.strip()) < 8:
        raise ValueError("rationale must clearly state the diagnosed adapter defect being repaired")
    if not isinstance(old_text, str) or not old_text:
        raise ValueError("old_text must be a non-empty exact substring of the target adapter file")
    if not isinstance(new_text, str) or old_text == new_text:
        raise ValueError("new_text must differ from old_text")
    if len(new_text) > 16000:
        raise ValueError("Adapter patch exceeds maximum bounded snippet size (16 KB)")

    for forbidden in _FORBIDDEN_PATCH_SNIPPETS:
        if forbidden in new_text:
            raise ValueError(f"Forbidden unsafe or archive-access primitive '{forbidden}' in adapter patch")
    if _GAUGE_XI_TAMPER.search(new_text):
        raise ValueError("Hardware-blocked: altering quantum gauge parameter GaugeXi away from 1 is forbidden")

    target_file = (code_root / norm_rel).resolve()
    if not target_file.is_relative_to(code_root) or not target_file.is_file():
        raise ValueError(f"Allowlisted adapter file missing inside run snapshot: {norm_rel}")

    patches_path = run_dir / "adapter_patches.json"
    patches: list[dict] = read_json(patches_path) if patches_path.is_file() else []
    if len(patches) >= MAX_ADAPTER_PATCHES_PER_RUN:
        raise ValueError(f"Reached maximum bounded adapter patches ({MAX_ADAPTER_PATCHES_PER_RUN}) for run {run_id}")

    current = target_file.read_text()
    occurrences = current.count(old_text)
    if occurrences == 0:
        raise ValueError(f"old_text was not found in runs/{run_id}/code/{norm_rel}")
    if occurrences > 1:
        raise ValueError(f"old_text matched {occurrences} locations in {norm_rel}; provide unique surrounding context")

    updated = current.replace(old_text, new_text, 1)
    if norm_rel.endswith(".py"):
        try:
            ast.parse(updated, filename=norm_rel)
        except SyntaxError as exc:
            raise ValueError(f"Patched Python adapter failed syntax validation: {exc}") from exc
    elif norm_rel.endswith((".wl", ".wls")):
        _check_wolfram_delimiters(updated)

    baseline_file = code_root / ".baseline" / norm_rel
    if not baseline_file.is_file():
        baseline_file.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(target_file, baseline_file)

    before_sha = _sha256_bytes(current.encode("utf-8"))
    after_bytes = updated.encode("utf-8")
    after_sha = _sha256_bytes(after_bytes)

    diff_lines = list(
        difflib.unified_diff(
            current.splitlines(keepends=True),
            updated.splitlines(keepends=True),
            fromfile=f"a/runs/{run_id}/code/{norm_rel}",
            tofile=f"b/runs/{run_id}/code/{norm_rel}",
            n=3,
        )
    )
    unified_diff = "".join(diff_lines)

    tmp_target = target_file.with_name(f".{target_file.name}.patch.tmp")
    tmp_target.write_bytes(after_bytes)
    os.replace(tmp_target, target_file)

    manifest_path = code_root / "source_manifest.json"
    if manifest_path.is_file():
        manifest = read_json(manifest_path)
        for entry in manifest.get("files", []):
            if entry.get("path") == norm_rel:
                entry["sha256"] = after_sha
                entry["bytes"] = len(after_bytes)
                entry["sandbox_patched"] = True
        atomic_json(manifest_path, manifest)

    seq = len(patches) + 1
    patch_id = f"patch-{seq:02d}"
    record = {
        "patch_id": patch_id,
        "seq": seq,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "run_id": run_id,
        "target_relpath": norm_rel,
        "rationale": rationale.strip(),
        "sha256_before": before_sha,
        "sha256_after": after_sha,
        "unified_diff": unified_diff,
        "isolated_to_run_snapshot": True,
    }
    patches.append(record)
    atomic_json(patches_path, patches)
    return {
        **record,
        "patches_log_path": str(patches_path),
        "total_patches_in_run": len(patches),
    }


def list_symbolic_audits(run_dir: Path) -> list[dict]:
    audits_dir = run_dir / "audits"
    if not audits_dir.is_dir():
        return []
    out: list[dict] = []
    for f in sorted(audits_dir.glob("audit_*.json")):
        try:
            rec = read_json(f)
            out.append({
                "audit_id": rec.get("audit_id"),
                "stage": rec.get("stage"),
                "subsector": rec.get("subsector"),
                "passed": rec.get("passed"),
                "checked_file_count": rec.get("checked_file_count"),
                "finding_count": len(rec.get("findings", [])),
                "findings": rec.get("findings", [])[:5],
                "created_at": rec.get("created_at"),
                "audit_report_path": str(f),
            })
        except (OSError, ValueError):
            continue
    return out


def list_adapter_patches(run_dir: Path) -> list[dict]:
    patches_path = run_dir / "adapter_patches.json"
    if not patches_path.is_file():
        return []
    try:
        raw = read_json(patches_path)
        return raw if isinstance(raw, list) else []
    except (OSError, ValueError):
        return []
