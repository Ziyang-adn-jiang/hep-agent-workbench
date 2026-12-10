"""Small read-only evidence packets for people and future research agents."""

import json
from pathlib import Path
import time

from .paths import Workspace, identifier
from .runner import JobRunner
from .symbolic_audit import list_adapter_patches, list_symbolic_audits
from .workflow import Workflow


def _clip(value, limit=600):
    text = str(value)
    return text if len(text) <= limit else text[:limit] + "…"


def summarize_report(report: dict, *, report_path=None, elapsed_seconds=None) -> dict:
    checks = report.get("checks", [])
    if isinstance(checks, dict):
        checks = [{"name": key, "passed": value} for key, value in checks.items()]
    if not isinstance(checks, list):
        checks = []
    brief = [{"name": _clip(item.get("name", "unnamed check"), 160),
              "passed": item.get("passed") if isinstance(item.get("passed"), bool) else None}
             if isinstance(item, dict) else {"name": _clip(item, 160), "passed": None}
             for item in checks]
    brief.sort(key=lambda item: item["passed"] is not False)
    limitations = report.get("limitations", [])
    if not isinstance(limitations, list):
        limitations = []
    elapsed_seconds = elapsed_seconds if elapsed_seconds is not None else report.get("elapsed_seconds")
    summary = {"passed": report.get("passed") if isinstance(report.get("passed"), bool) else None,
            "scope": _clip(report.get("scope", "")),
            "elapsed_seconds": round(elapsed_seconds, 3) if isinstance(elapsed_seconds, (float, int)) else None,
            "check_count": len(brief), "failed_check_count": sum(item["passed"] is False for item in brief),
            "checks": brief[:8], "checks_omitted": max(0, len(brief) - 8),
            "error": _clip(report["error"], 1000) if report.get("error") else None,
            "limitations": [_clip(item, 220) for item in limitations[:3]]}
    if report_path is not None:
        summary["report_path"] = str(report_path)
    return summary


def _compact_result_summary(state: dict) -> dict:
    merged: dict = {}
    for rep in (state.get("reports") or {}).values():
        if isinstance(rep, dict) and rep.get("passed") is True and isinstance(rep.get("result_summary"), dict):
            merged.update(rep["result_summary"])
    if not merged:
        return {}
    out: dict = {}
    for key in ("input", "kinematics", "ward", "transport", "contribution", "physics_verification", "channel_breakdown", "family_breakdown"):
        if key in merged:
            out[key] = merged[key]
    if isinstance(merged.get("born"), dict):
        b = merged["born"]
        out["born"] = {k: b[k] for k in ("value", "fixed_colour_total", "photon_times_gamma_Z_fixed_colour", "normalization") if k in b}
    if isinstance(merged.get("coefficients"), dict):
        c = merged["coefficients"]
        out["coefficients"] = {k: c[k] for k in ("family", "target_count", "master_count", "ordered_native_masters") if k in c}
    elif isinstance(merged.get("vertex"), dict):
        out["vertex"] = merged["vertex"]
    if isinstance(merged.get("boundary"), dict):
        bnd = merged["boundary"]
        out["boundary"] = {k: bnd[k] for k in ("reused", "requested_policy", "actual_execution", "s_over_m2", "t_over_m2", "active_d0s", "source_run_id", "reason") if k in bnd}
    text = json.dumps(out, ensure_ascii=False)
    return out if len(text) <= 5000 else {"note": "result_summary exceeds compact limit; read stage report_path"}


def inspect_run(root: Path | str, run_id: str) -> dict:
    """Read current process evidence without resuming, retrying, or approving."""
    workspace = Workspace(root)
    snapshot = Workflow(workspace.root).status(run_id)
    state = snapshot.get("state", {})
    spec = state.get("spec", {}) if isinstance(state.get("spec"), dict) else {}
    runner = JobRunner(workspace.root)
    raw_audits: list[dict] = []
    raw_patches: list[dict] = []
    try:
        run_dir = workspace.root / "runs" / identifier(run_id)
        if run_dir.is_dir():
            raw_audits = list_symbolic_audits(run_dir)
            raw_patches = list_adapter_patches(run_dir)
    except ValueError:
        pass
    compact_audits = [
        {
            "audit_id": item.get("audit_id"),
            "stage": item.get("stage"),
            "subsector": item.get("subsector"),
            "passed": item.get("passed"),
            "finding_count": item.get("finding_count", 0),
            "findings": item.get("findings", [])[:5],
            "created_at": item.get("created_at"),
        }
        for item in raw_audits[-5:]
    ]
    compact_patches = [
        {
            "patch_id": item.get("patch_id"),
            "target_relpath": item.get("target_relpath"),
            "rationale": _clip(item.get("rationale", ""), 300),
            "created_at": item.get("created_at"),
            "sha256_after": item.get("sha256_after"),
            "unified_diff": _clip(item.get("unified_diff", ""), 2400),
        }
        for item in raw_patches[-5:]
    ]
    packet = {"run_id": run_id, "status": snapshot["status"],
              "scope": _clip(spec.get("scope", "")),
              "physics": {k: spec.get(k) for k in ("profile_id", "process", "contribution", "parameters", "boundary_policy") if spec.get(k) is not None},
              "result_summary": _compact_result_summary(state),
              "execution_mode": spec.get("execution_mode"),
              "reviews": {"plan": state.get("plan_review"),
                          "tasks": state.get("task_reviews", {}),
                          "final": state.get("scientific_review")},
              "symbolic_audits": compact_audits,
              "adapter_patches": compact_patches,
              "live_model_invoked": False, "tasks": [], "next_steps": [],
              "blocked_tasks": state.get("blocked_tasks", []),
              "node_errors": [{"node": item["node"], "error": _clip(item["error"], 1000)}
                              for item in snapshot.get("node_errors", [])[:3]],
              "limits": {"tail_bytes_per_file": 2000, "total_log_bytes": 12000,
                         "checks_per_report": 8, "report_evidence": "nested evidence omitted"}}
    log_budget = 12000

    def tail(path):
        nonlocal log_budget
        if not path:
            return None
        try:
            path = workspace.writable(path)
            size = path.stat().st_size
            amount = min(2000, log_budget)
            if not amount:
                return {"path": str(path), "omitted": "packet log budget exhausted"}
            with path.open("rb") as stream:
                stream.seek(max(0, size - amount))
                data = stream.read(amount)
            log_budget -= len(data)
            return {"path": str(path), "text": data.decode("utf-8", errors="replace"), "truncated": size > amount}
        except (OSError, ValueError) as exc:
            return {"path": str(path), "unavailable": _clip(exc, 250)}

    validation_failures = {item["task_id"]: item for item in state.get("failures", []) if "reason" in item}
    for task in state.get("plan", []):
        task_id = task["task_id"]
        job_id = state.get("jobs", {}).get(task_id)
        job = {"state": "NOT_SUBMITTED"}
        if job_id:
            try:
                job = runner.status(job_id)
            except (OSError, ValueError) as exc:
                job = {"state": "UNKNOWN", "error": _clip(exc, 1000)}
        elapsed = job.get("elapsed_seconds")
        if elapsed is None and job.get("state") == "RUNNING" and job.get("started_at"):
            elapsed = max(0, time.time() - job["started_at"])
        cached_report = state.get("reports", {}).get(task_id)
        report = cached_report
        report_issue = None
        if report is None:
            try:
                path = workspace.writable(task["report_path"])
                if path.is_file():
                    if path.stat().st_size > 2 * 1024 * 1024:
                        report_issue = "Report exceeds the 2 MiB inspection read limit"
                    else:
                        report = json.loads(path.read_text())
                        if not isinstance(report, dict):
                            report_issue, report = "Report is not a JSON object", None
            except (OSError, ValueError) as exc:
                report_issue = _clip(exc, 500)
        validated = (job.get("state") == "SUCCEEDED" and isinstance(cached_report, dict)
                     and cached_report.get("passed") is True)
        failed_report = (isinstance(report, dict) and report.get("passed") is False
                         and job.get("state") in {"SUCCEEDED", "FAILED"})
        validation_failed = ((isinstance(cached_report, dict) and cached_report.get("passed") is False)
                             or task_id in validation_failures)
        row = {"task_id": task_id, "attempt": state.get("attempts", {}).get(task_id, 1),
               "requires_review": task.get("requires_review", False),
               "task_review": state.get("task_reviews", {}).get(task_id),
               "blocked_by_failure": task_id in state.get("blocked_tasks", []),
               "job_id": job_id, "process_state": job.get("state"), "exit_code": job.get("exit_code"),
               "elapsed_seconds": round(elapsed, 3) if isinstance(elapsed, (float, int)) else None,
               "report_path": task["report_path"],
               "validation_state": "PASSED" if validated else "FAILED" if validation_failed else "NOT_YET_VALIDATED",
               "report": summarize_report(report) if isinstance(report, dict) else None,
               "report_issue": report_issue,
               "previous_job_ids": [item["previous_job_id"] for item in state.get("retry_history", []) if isinstance(item, dict) and item.get("task_id") == task_id and "previous_job_id" in item]}
        failed_process = job.get("state") in {"FAILED", "CANCELLED", "LOST", "UNKNOWN"}
        if failed_process or validation_failed or failed_report:
            row["executor_error"] = _clip(job["error"], 1000) if job.get("error") else None
            if task_id in validation_failures:
                row["validation_error"] = _clip(validation_failures[task_id].get("reason"), 1000)
            if job_id:
                job_dir = workspace.root / "jobs" / job_id
                row["logs"] = {
                    "stdout": tail(job.get("stdout") or job_dir / "stdout.log"),
                    "stderr": tail(job.get("stderr") or job_dir / "stderr.log"),
                    "worker_error": tail(job_dir / "worker_error.txt"),
                    "worker_log": tail(job_dir / "worker.log"),
                }
            if job.get("exit_code") == 124 and job.get("error") == "Job time budget exceeded":
                packet["next_steps"].append({"task_id": task_id, "candidate": "runtime_timeout_retry" if task.get("output_dir") else "new_run_with_runtime_budget",
                                             "current_timeout_seconds": task["timeout_seconds"],
                                             "configured_retry_seconds": task.get("timeout_retry_seconds"),
                                             "note": "Sync workflow state first if pending; review execution budget. This is not evidence to change physics or precision."})
            elif validation_failed or failed_report:
                packet["next_steps"].append({"task_id": task_id, "candidate": "investigate_validation",
                                             "note": "Inspect the failed checks/report and recorded logs; successful process exit is not scientific acceptance."})
            else:
                packet["next_steps"].append({"task_id": task_id, "candidate": "inspect_execution_error",
                                             "note": "Use the executor error and worker logs above; no cause has been inferred from log keywords."})
        packet["tasks"].append(row)
    if snapshot["status"] in {"AWAITING_PLAN_REVIEW", "AWAITING_TASK_REVIEW", "AWAITING_SCIENTIFIC_REVIEW"}:
        pending_task = next((item["value"].get("task_id") for item in snapshot.get("interrupts", [])
                             if item["value"].get("kind") == "task_review"), None)
        patch_note = (
            f" Includes {len(raw_patches)} sandbox adapter patch(es) in runs/{run_id}/code/; review unified_diff in adapter_patches."
            if raw_patches
            else ""
        )
        packet["next_steps"].append({"candidate": "human_review", "stage": snapshot["status"], "task_id": pending_task,
                                     "adapter_patch_count": len(raw_patches),
                                     "note": "A person must review the declared scope and evidence; this command does not approve." + patch_note})
    elif snapshot["status"] == "WAITING_JOBS":
        packet["next_steps"].append({"candidate": "watch", "note": "Continue observing and let the workflow validate completed tasks; inspect itself does not advance."})
    elif snapshot["status"] == "CONTROLLER_ERROR":
        packet["next_steps"].append({"candidate": "inspect_controller_error", "note": "Check node_errors before explicit recover; no jobs were restarted by inspection."})
    return packet
