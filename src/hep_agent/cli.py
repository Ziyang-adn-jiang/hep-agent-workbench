"""Command-line interface; automatic progress never supplies human approvals."""
from __future__ import annotations

import argparse
import ctypes
import importlib.metadata
import json
import os
import platform
import shutil
import sys
from pathlib import Path

from .paths import Workspace, atomic_json, read_json
from .presets import create_plan
from .inspection import inspect_run, summarize_report
from .research import configuration_status
from .runner import JobRunner
from .workflow import Workflow
from .execution_window import archive_window, close_window, open_window, window_status


def doctor(root: Path) -> dict:
    tools = read_json(root / "config/tools.json")
    versions = {}
    for name in ["langgraph", "langgraph-checkpoint-sqlite", "deepagents", "langchain-openai", "pydantic"]:
        try:
            versions[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            versions[name] = None
    abi = None
    if sys.platform == "linux":
        abi = ctypes.CDLL(None, use_errno=True).syscall(444, 0, 0, 1)
    return {"root": str(root), "python": sys.version, "platform": platform.platform(),
            "dependencies": versions, "landlock_abi": abi,
            "tools": {key: {"path": value, "exists": Path(value).exists()}
                      for key, value in tools.items() if isinstance(value, str)},
            "vendor_abiss_exists": (
                (root / "vendor/Abiss/Abiss.m").is_file()
                or (root / "vendor/OceaNN_Abiss/Abiss/Abiss.m").is_file()
            ),
            "cpu_affinity": sorted(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else [0],
            "free_disk_GiB": shutil.disk_usage(root).free / 2**30,
            "model": configuration_status(),
            "execution_window": window_status(root),
            "scope": "Read-only inventory; executable presence is not numerical validation"}


def smoke_plan(root: Path, run_id: str) -> tuple[dict, list]:
    """Compatibility entry point for the original two-probe plan."""
    return create_plan(root, run_id, "smoke")


def compact(snapshot: dict) -> dict:
    state = snapshot.get("state", {})
    paths = {task["task_id"]: task["report_path"] for task in state.get("plan", [])}
    reports = {task_id: summarize_report(report, report_path=paths.get(task_id),
                                         elapsed_seconds=state.get("job_states", {}).get(task_id, {}).get("elapsed_seconds"))
               for task_id, report in state.get("reports", {}).items()}
    return {"run_id": snapshot.get("run_id"), "status": snapshot.get("status"),
            "pending": [x["value"].get("kind") for x in snapshot.get("interrupts", [])],
            "pending_task": next(({"task_id": item["value"]["task_id"], "attempt": item["value"]["attempt"]}
                                  for item in snapshot.get("interrupts", []) if item["value"].get("kind") == "task_review"), None),
            "jobs": state.get("jobs", {}), "failures": state.get("failures", []),
            "blocked_tasks": state.get("blocked_tasks", []),
            "attempts": state.get("attempts", {}), "retry_history": state.get("retry_history", []),
            "task_reviews": state.get("task_reviews", {}),
            "node_errors": snapshot.get("node_errors", []),
            "machine_pending_reason": snapshot.get("machine_pending_reason"),
            "watch_timed_out": snapshot.get("watch_timed_out", False),
            "reports": reports, "scope": state.get("spec", {}).get("scope"),
            "reviews": {k: state.get(k) for k in ["plan_review", "scientific_review"]}}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root",
        default=os.environ.get("HEP_AGENT_ROOT") or os.environ.get("HEP_WRITE_ROOT") or "./workspace",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("doctor")
    sub.add_parser("model-status")
    p = sub.add_parser("smoke-plan"); p.add_argument("run_id")
    p = sub.add_parser("plan"); p.add_argument("run_id"); p.add_argument("--suite", choices=["smoke", "extended", "connected"], default="smoke")
    p = sub.add_parser(
        "two-loop-plan",
        help="Compile a declarative ProcessCalculationSpec v2 JSON card into a 6-stage confined workflow plan",
    )
    p.add_argument("run_id")
    p.add_argument("--spec", type=Path, required=True, help="Path to ProcessCalculationSpec v2 JSON card")
    p.add_argument("--execution-mode", choices=["research", "integration_test"], default="research")
    p.add_argument("--transport-from", dest="transport_from", default=None)
    p.add_argument("--no-ordering-check", action="store_true")
    p.add_argument("--no-negative-controls", action="store_true")
    p = sub.add_parser("start"); p.add_argument("run_id"); p.add_argument("--spec"); p.add_argument("--plan"); p.add_argument("--full", action="store_true")
    for command in ["status", "advance", "recover"]:
        p = sub.add_parser(command); p.add_argument("run_id"); p.add_argument("--full", action="store_true")
    p = sub.add_parser("watch"); p.add_argument("run_id"); p.add_argument("--full", action="store_true")
    p.add_argument("--timeout", type=float, default=300, help="Watcher time budget in seconds; running jobs survive its expiry")
    p.add_argument("--poll-interval", type=float, default=1, help="Read-only job polling interval in seconds")
    p = sub.add_parser("retry-task"); p.add_argument("run_id"); p.add_argument("task_id")
    p.add_argument("--timeout", type=int, help="New task timeout in seconds; no physics parameters are changed")
    p.add_argument("--reason", default="explicit runtime retry"); p.add_argument("--full", action="store_true")
    p = sub.add_parser("review"); p.add_argument("run_id"); p.add_argument("--reviewer", required=True)
    p.add_argument("--full", action="store_true")
    choice = p.add_mutually_exclusive_group(required=True)
    choice.add_argument("--approve", action="store_true"); choice.add_argument("--reject", action="store_true")
    p.add_argument("--note", default="")
    p = sub.add_parser("job-status"); p.add_argument("job_id")
    p = sub.add_parser("cancel-job", help="Request cancellation of one job attempt; inspect its state to confirm it stopped")
    p.add_argument("job_id")
    p = sub.add_parser("inspect"); p.add_argument("run_id")
    p = sub.add_parser("window", help="Inspect, open, close, or archive an operator execution window")
    p.add_argument("action", choices=["status", "open", "archive", "close"])
    p.add_argument("--hours", type=float, help="Window duration in hours (required for open)")
    p.add_argument("--id", dest="window_id", help="Optional explicit window identifier for open")
    p.add_argument("--purpose", default="", help="Purpose recorded when opening a window")
    p.add_argument("--note", default="", help="Operator note recorded when archiving or closing a window")
    args = parser.parse_args()
    workspace = Workspace(args.root)
    root = workspace.root
    os.environ.update(workspace.environment())
    if args.command == "doctor":
        result = doctor(root)
    elif args.command == "model-status":
        result = configuration_status()
    elif args.command == "window":
        if args.action == "status":
            result = window_status(root)
        elif args.action == "open":
            if args.hours is None:
                parser.error("window open requires --hours")
            result = open_window(root, hours=args.hours, window_id=args.window_id, purpose=args.purpose)
        elif args.action == "archive":
            result = archive_window(root, note=args.note)
        else:
            result = close_window(root, note=args.note)
    elif args.command == "two-loop-plan":
        from .two_loop_pipeline import compile_two_loop_workflow_plan

        compiled = compile_two_loop_workflow_plan(
            root,
            args.spec,
            args.run_id,
            execution_mode=args.execution_mode,
            run_ordering_check=not args.no_ordering_check,
            run_negative_controls=not args.no_negative_controls,
            base_point_transport_from=args.transport_from,
        )
        run_dir = workspace.directory(Path("runs") / args.run_id)
        spec_out = run_dir / "spec.json"
        plan_out = run_dir / "plan.json"
        atomic_json(spec_out, compiled["workflow_spec"])
        atomic_json(plan_out, compiled["plan"])
        result = {
            "run_id": args.run_id,
            "submitted": False,
            "execution_mode": args.execution_mode,
            "spec_sha256": compiled["workflow_spec"]["conventions"]["spec_sha256"],
            "spec": str(spec_out),
            "plan": str(plan_out),
            "tasks": [t["task_id"] for t in compiled["plan"]],
        }
    elif args.command in {"smoke-plan", "plan"}:
        suite = args.suite if args.command == "plan" else "smoke"
        spec, tasks = create_plan(root, args.run_id, suite)
        result = {"run_id": args.run_id, "spec": str(root / "runs" / args.run_id / "spec.json"),
                  "plan": str(root / "runs" / args.run_id / "plan.json"), "submitted": False,
                  "suite": suite, "scope": spec["scope"], "task_scopes": spec.get("task_scopes", {}),
                  "max_concurrent_tasks": spec.get("max_concurrent_tasks"),
                  "tasks": [{key: task.get(key, []) for key in ("task_id", "depends_on", "timeout_seconds", "cpu_ids")}
                            for task in tasks]}
    elif args.command == "job-status":
        result = JobRunner(root).status(args.job_id)
    elif args.command == "cancel-job":
        result = JobRunner(root).cancel(args.job_id)
    elif args.command == "inspect":
        result = inspect_run(root, args.run_id)
    else:
        workflow = Workflow(root)
        if args.command == "start":
            spec_path = args.spec or f"runs/{args.run_id}/spec.json"
            plan_path = args.plan or f"runs/{args.run_id}/plan.json"
            snapshot = workflow.start(args.run_id, read_json(workspace.writable(spec_path)), read_json(workspace.writable(plan_path)))
        elif args.command == "review":
            before = workflow.status(args.run_id)
            if before["status"] not in {"AWAITING_PLAN_REVIEW", "AWAITING_TASK_REVIEW", "AWAITING_SCIENTIFIC_REVIEW"}:
                raise ValueError("This run is not waiting for human review")
            snapshot = workflow.resume(args.run_id, {"approved": args.approve, "reviewer": args.reviewer, "note": args.note})
        elif args.command == "advance":
            before = workflow.status(args.run_id)
            snapshot = workflow.resume(args.run_id, {"event": "jobs_ready"}) if before["status"] == "WAITING_JOBS" else before
        elif args.command == "recover":
            snapshot = workflow.recover(args.run_id)
        elif args.command == "watch":
            snapshot = workflow.watch(args.run_id, timeout_seconds=args.timeout, poll_interval=args.poll_interval)
        elif args.command == "retry-task":
            snapshot = workflow.retry_task(args.run_id, args.task_id, timeout_seconds=args.timeout, reason=args.reason)
        else:
            snapshot = workflow.status(args.run_id)
        result = snapshot if getattr(args, "full", False) else compact(snapshot)
    print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
    return 1 if result.get("status", result.get("state")) in {"FAILED", "PARTIAL_FAILED", "VALIDATION_FAILED", "CONTROLLER_ERROR"} else 0


if __name__ == "__main__":
    raise SystemExit(main())
