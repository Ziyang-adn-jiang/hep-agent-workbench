"""Persistent LangGraph workflow around externally managed calculation jobs.

The graph owns project phases and review decisions. The runner owns processes
and numerical checkpoints. Submission never shares a node with an interrupt.
"""

from __future__ import annotations

import contextlib
import fcntl
import json
import re
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, TypedDict

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.errors import GraphRecursionError
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from .paths import Workspace
from .schemas import ProcessSpec, ReviewDecision, TaskSpec, ValidationReport


class CalculationState(TypedDict, total=False):
    run_id: str
    spec: dict[str, Any]
    plan: list[dict[str, Any]]
    status: str
    plan_review: dict[str, Any]
    scientific_review: dict[str, Any]
    task_reviews: dict[str, dict[str, Any]]
    jobs: dict[str, str]
    job_states: dict[str, dict[str, Any]]
    reports: dict[str, dict[str, Any]]
    report_before: dict[str, list[int] | None]
    attempts: dict[str, int]
    retry_history: list[dict[str, Any]]
    failures: list[dict[str, Any]]
    blocked_tasks: list[str]
    created_at: str


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Workflow:
    """One persistent workflow store rooted in the permitted work directory.

    ``start`` and ``resume`` run until a review, an unfinished external job, or
    completion. ``status`` is read-only with respect to the calculation jobs.
    Failed calculations stay failed until an explicit task retry or new run.
    """

    def __init__(self, root: Path | str, runner: Any = None):
        self.workspace = Workspace(root)
        self.root = self.workspace.root
        self.state_dir = self._inside(self.root / "state")
        self.state_dir.mkdir(exist_ok=True)
        self.db_path = self._inside(self.state_dir / "workflow.sqlite")
        self.runner = runner
        if runner is None:
            from .runner import JobRunner

            self.runner = JobRunner(self.root)

    def _inside(self, value: str | Path) -> Path:
        try:
            return self.workspace.writable(value)
        except ValueError:
            raise ValueError(f"Path must stay under the work directory: {(self.root / value).resolve()}") from None

    @staticmethod
    def _run_id(run_id: str) -> str:
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,95}", run_id):
            raise ValueError("run_id must be a short path-free identifier")
        return run_id

    @contextlib.contextmanager
    def _graph(self, run_id: str):
        self._run_id(run_id)
        lock_path = self._inside(self.state_dir / f"{run_id}.lock")
        with lock_path.open("a+") as lock:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
            connection = sqlite3.connect(
                str(self.db_path), timeout=30, check_same_thread=False
            )
            try:
                connection.execute("PRAGMA journal_mode=WAL")
                saver = SqliteSaver(connection)
                yield self._build_graph(saver)
            finally:
                connection.close()

    def _build_graph(self, saver: SqliteSaver):
        graph = StateGraph(CalculationState)
        graph.add_node("plan_review", self._plan_review)
        graph.add_node("submit", self._submit)
        graph.add_node("await_jobs", self._await_jobs)
        graph.add_node("validation", self._validation)
        graph.add_node("scientific_review", self._scientific_review)
        graph.add_node("task_review", self._task_review)
        graph.add_node("finish", self._finish)
        graph.add_node("settled", self._settled)
        graph.add_edge(START, "plan_review")
        graph.add_conditional_edges(
            "plan_review", lambda s: "submit" if s["status"] == "APPROVED" else END
        )
        graph.add_edge("submit", "await_jobs")
        graph.add_conditional_edges("await_jobs", self._after_wait)
        graph.add_conditional_edges("validation", self._after_validation)
        graph.add_conditional_edges("task_review", lambda s: END if s["status"] == "REJECTED" else self._after_validation(s))
        graph.add_conditional_edges(
            "scientific_review",
            lambda s: "finish" if s["status"] == "REVIEW_ACCEPTED" else END,
        )
        graph.add_edge("finish", END)
        graph.add_edge("settled", END)
        return graph.compile(checkpointer=saver)

    def _review_decision(self, raw: Any, state: CalculationState) -> dict[str, Any]:
        decision = ReviewDecision.model_validate(raw).model_dump()
        if not decision["reviewer"].strip():
            raise ValueError("A review needs a named reviewer")
        synthetic = decision["reviewer"] == "test_harness"
        if synthetic and state["spec"]["execution_mode"] != "integration_test":
            raise ValueError("Synthetic approvals are only valid in integration_test mode")
        decision.update(at=utc_now(), synthetic=synthetic)
        return decision

    def _plan_review(self, state: CalculationState) -> dict[str, Any]:
        raw = interrupt(
            {
                "kind": "plan_review",
                "run_id": state["run_id"],
                "spec": state["spec"],
                "tasks": [
                    {**{k: task[k] for k in ("task_id", "depends_on", "report_path")},
                     "requires_review": task.get("requires_review", False)}
                    for task in state["plan"]
                ],
                "question": "Review the declared scope and task plan before submission.",
            }
        )
        decision = self._review_decision(raw, state)
        return {
            "plan_review": decision,
            "status": "APPROVED" if decision["approved"] else "REJECTED",
        }

    def _submit(self, state: CalculationState) -> dict[str, Any]:
        jobs = dict(state.get("jobs", {}))
        for task in self._ready_tasks(state):
            task_id = task["task_id"]
            attempt = state.get("attempts", {}).get(task_id, 1)
            job_id = f"{state['run_id']}--{task_id}" + (f"--attempt-{attempt}" if attempt > 1 else "")
            cwd = self._inside(task["cwd"])
            if task.get("output_dir"):
                output = self._inside(task["output_dir"])
                output.parent.mkdir(parents=True, exist_ok=True)
                # Some adapters create output_dir themselves with exist_ok=False.
                # Only create it here when it is also the command's working dir.
                if cwd.is_relative_to(output):
                    cwd.mkdir(parents=True, exist_ok=True)
            # Stable job identity makes a replay safe even if the process died
            # after runner.submit but before this graph checkpoint was saved.
            submit_env = task["env"]
            if task_id == "kira" or task_id.startswith("kira_") or task_id == "stage_4_kira_reduction":
                strat_path = self.root / "runs" / state["run_id"] / "kira_strategy.json"
                if strat_path.is_file():
                    submit_env = {**task["env"], "HEP_KIRA_STRATEGY_FILE": str(strat_path)}
            self.runner.submit(
                job_id,
                task["argv"],
                cwd,
                env=submit_env,
                timeout_seconds=task["timeout_seconds"],
                cpu_ids=task["cpu_ids"],
            )
            jobs[task_id] = job_id
        return {"jobs": jobs, "status": "JOBS_SUBMITTED"}

    def _await_jobs(self, state: CalculationState) -> dict[str, Any]:
        def read_states():
            return {
                task_id: self.runner.status(job_id)
                for task_id, job_id in state.get("jobs", {}).items()
            }

        continuing = state["spec"].get("failure_policy", "stop") == "continue_independent"
        previous_failures = {item["task_id"]: item for item in state.get("failures", [])}

        def failure_update(states):
            failed = {task_id: {"task_id": task_id, "job": result} for task_id, result in states.items()
                      if result.get("state") in {"FAILED", "CANCELLED", "LOST", "UNKNOWN"}}
            if failed and not continuing:
                return {"job_states": states, "status": "FAILED", "failures": list(failed.values())}
            if failed.keys() - previous_failures.keys():
                return {"job_states": states, "status": "JOBS_CHECKED",
                        "failures": list({**previous_failures, **failed}.values())}
            return None

        states = read_states()
        update = failure_update(states)
        if update:
            return update
        # Verify each completed task before waiting for unrelated running jobs.
        if any(result.get("state") == "SUCCEEDED" and task_id not in state.get("reports", {}) and task_id not in previous_failures
               for task_id, result in states.items()):
            return {"job_states": states, "status": "JOBS_CHECKED"}
        unfinished = [
            task_id for task_id, result in states.items()
            if result.get("state") not in {"SUCCEEDED", "FAILED", "CANCELLED", "LOST", "UNKNOWN"}
        ]
        if unfinished:
            event = interrupt(
                {
                    "kind": "jobs_pending",
                    "run_id": state["run_id"],
                    "jobs": {task_id: state["jobs"][task_id] for task_id in unfinished},
                    "resume_with": {"event": "jobs_ready"},
                    "human_approval": False,
                }
            )
            if not isinstance(event, dict) or event.get("event") != "jobs_ready":
                raise ValueError("Job waiting resumes with {'event': 'jobs_ready'}")
            # A completion event is a prompt to recheck actual job state, never
            # evidence that an external calculation really succeeded.
            states = read_states()
        return failure_update(states) or {"job_states": states, "status": "JOBS_CHECKED"}

    @staticmethod
    def _after_wait(state: CalculationState) -> str:
        if state["status"] == "FAILED":
            return END
        failed_ids = {item["task_id"] for item in state.get("failures", [])}
        if any(result.get("state") == "SUCCEEDED" and task_id not in state.get("reports", {}) and task_id not in failed_ids
               for task_id, result in state.get("job_states", {}).items()):
            return "validation"
        return Workflow._after_validation(state)

    @staticmethod
    def _released_tasks(state: CalculationState) -> set[str]:
        reports = state.get("reports", {})
        reviews = state.get("task_reviews", {})
        return {task["task_id"] for task in state["plan"]
                if reports.get(task["task_id"], {}).get("passed") is True and
                (not task.get("requires_review", False) or
                 (reviews.get(task["task_id"], {}).get("approved") is True and
                  reviews[task["task_id"]].get("attempt") == state.get("attempts", {}).get(task["task_id"], 1)))}

    @staticmethod
    def _pending_task_review(state: CalculationState) -> dict[str, Any] | None:
        released = Workflow._released_tasks(state)
        return next((task for task in state["plan"] if task.get("requires_review", False)
                     and state.get("reports", {}).get(task["task_id"], {}).get("passed") is True
                     and task["task_id"] not in released), None)

    @staticmethod
    def _ready_tasks(state: CalculationState) -> list[dict[str, Any]]:
        released = Workflow._released_tasks(state)
        ready = [task for task in state["plan"] if task["task_id"] not in state.get("jobs", {})
                 and all(dependency in released for dependency in task["depends_on"])]
        limit = state["spec"].get("max_concurrent_tasks")
        if limit is None:
            return ready
        # Missing status after a submit acknowledgement still occupies a slot.
        active = sum(state.get("job_states", {}).get(task_id, {}).get("state")
                     not in {"SUCCEEDED", "FAILED", "CANCELLED", "LOST", "UNKNOWN"}
                     for task_id in state.get("jobs", {}))
        return ready[:max(0, limit - active)]

    @staticmethod
    def _after_validation(state: CalculationState) -> str:
        if state["status"] == "VALIDATION_FAILED":
            return END
        if Workflow._pending_task_review(state) is not None:
            return "task_review"
        reports = state.get("reports", {})
        if len(reports) == len(state["plan"]) and not state.get("failures"):
            return "scientific_review"
        if Workflow._ready_tasks(state):
            return "submit"
        if (state["spec"].get("failure_policy", "stop") == "continue_independent" and state.get("failures")
                and all(result.get("state") in {"SUCCEEDED", "FAILED", "CANCELLED", "LOST", "UNKNOWN"}
                        for result in state.get("job_states", {}).values())):
            return "settled"
        return "await_jobs"

    def _validation(self, state: CalculationState) -> dict[str, Any]:
        reports = dict(state.get("reports", {}))
        continuing = state["spec"].get("failure_policy", "stop") == "continue_independent"
        failures = list(state.get("failures", [])) if continuing else []
        failed_ids = {item["task_id"] for item in failures}
        for task in state["plan"]:
            if (task["task_id"] in reports or task["task_id"] in failed_ids or
                    state.get("job_states", {}).get(task["task_id"], {}).get("state") != "SUCCEEDED"):
                continue
            report_path = self._inside(task["report_path"])
            try:
                before = state.get("report_before", {}).get(task["task_id"])
                if before is not None and before == self._report_marker(report_path):
                    raise ValueError("Validation report predates this run and was not rewritten")
                if report_path.stat().st_size > 2 * 1024 * 1024:
                    raise ValueError("Validation report exceeds 2 MiB; use references for large artifacts")
                data = json.loads(report_path.read_text())
                report = ValidationReport.model_validate(data).model_dump()
                reports[task["task_id"]] = report
                if not report["passed"]:
                    failures.append({"task_id": task["task_id"], "reason": "report_failed"})
            except (OSError, ValueError, TypeError) as exc:
                failures.append({"task_id": task["task_id"], "reason": str(exc)})
        return {
            "reports": reports,
            "failures": failures,
            "status": ("JOBS_CHECKED" if continuing else "VALIDATION_FAILED") if failures else "VALIDATION_PASSED",
        }

    @staticmethod
    def _settled(state: CalculationState) -> dict[str, Any]:
        # In a validated acyclic plan, tasks left unsubmitted after every
        # runnable task settles have an unmet failed dependency upstream.
        return {"status": "PARTIAL_FAILED" if any(report.get("passed") is True
                                                  for report in state.get("reports", {}).values()) else "FAILED",
                "blocked_tasks": [task["task_id"] for task in state["plan"] if task["task_id"] not in state.get("jobs", {})]}

    def _scientific_review(self, state: CalculationState) -> dict[str, Any]:
        raw = interrupt(
            {
                "kind": "scientific_review",
                "run_id": state["run_id"],
                "scope": state["spec"]["scope"],
                "reports": state["reports"],
                "question": "Review the evidence and limitations; job exit 0 alone is insufficient.",
            }
        )
        decision = self._review_decision(raw, state)
        return {
            "scientific_review": decision,
            "status": "REVIEW_ACCEPTED" if decision["approved"] else "REJECTED",
        }

    def _task_review(self, state: CalculationState) -> dict[str, Any]:
        task = self._pending_task_review(state)
        task_id = task["task_id"]
        attempt = state.get("attempts", {}).get(task_id, 1)
        raw = interrupt({
            "kind": "task_review", "run_id": state["run_id"], "task_id": task_id, "attempt": attempt,
            "report_path": task["report_path"], "scope": state["reports"][task_id]["scope"],
            "question": "This plan explicitly requires human review before releasing this result to downstream tasks.",
        })
        decision = self._review_decision(raw, state)
        decision.update(attempt=attempt, job_id=state["jobs"][task_id], report_path=task["report_path"])
        return {"task_reviews": {**state.get("task_reviews", {}), task_id: decision},
                "status": "TASK_REVIEW_ACCEPTED" if decision["approved"] else "REJECTED"}

    @staticmethod
    def _finish(state: CalculationState) -> dict[str, Any]:
        return {
            "status": "TEST_COMPLETE"
            if state["spec"]["execution_mode"] == "integration_test"
            else "COMPLETE"
        }

    def _normalize_plan(self, plan: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if not plan:
            raise ValueError("A workflow needs at least one explicit task")
        tasks = [TaskSpec.model_validate(item).model_dump() for item in plan]
        ids = [task["task_id"] for task in tasks]
        if len(ids) != len(set(ids)):
            raise ValueError("Task IDs must be unique")
        known = set(ids)
        for task in tasks:
            task["cwd"] = str(self._inside(task["cwd"]))
            task["report_path"] = str(self._inside(task["report_path"]))
            if task.get("output_dir"):
                task["output_dir"] = str(self._inside(task["output_dir"]))
                if not Path(task["report_path"]).is_relative_to(task["output_dir"]):
                    raise ValueError("Task report must be inside its declared output_dir")
            unknown = set(task["depends_on"]) - known
            if unknown:
                raise ValueError(f"Unknown dependencies: {sorted(unknown)}")
        if len({task["report_path"] for task in tasks}) != len(tasks):
            raise ValueError("Tasks must have distinct validation report paths")
        reached: set[str] = set()
        while len(reached) < len(known):
            ready = {
                task["task_id"] for task in tasks
                if set(task["depends_on"]) <= reached
            }
            if ready <= reached:
                raise ValueError("Task dependencies contain a cycle")
            reached |= ready
        return tasks

    @staticmethod
    def _report_marker(path: Path) -> list[int] | None:
        try:
            stat = path.stat()
            return [stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns]
        except FileNotFoundError:
            return None

    @staticmethod
    def _snapshot(graph, config: dict[str, Any], run_id: str) -> dict[str, Any]:
        snapshot = graph.get_state(config)
        if not snapshot.values:
            return {"run_id": run_id, "status": "NOT_FOUND", "interrupts": [], "state": {}}
        pending = [
            {"id": item.id, "value": item.value}
            for task in snapshot.tasks for item in task.interrupts
        ]
        node_errors = [
            {"node": task.name, "error": str(task.error)}
            for task in snapshot.tasks if task.error is not None
        ]
        status = snapshot.values.get("status", "UNKNOWN")
        if pending:
            kind = pending[0]["value"].get("kind")
            status = {
                "plan_review": "AWAITING_PLAN_REVIEW",
                "jobs_pending": "WAITING_JOBS",
                "scientific_review": "AWAITING_SCIENTIFIC_REVIEW",
                "task_review": "AWAITING_TASK_REVIEW",
            }.get(kind, status)
        elif node_errors:
            status = "CONTROLLER_ERROR"
        return {
            "run_id": run_id,
            "status": status,
            "next": list(snapshot.next),
            "interrupts": pending,
            "node_errors": node_errors,
            "machine_pending_reason": "ready_checkpoint" if snapshot.next and not pending and not node_errors else None,
            "state": snapshot.values,
        }

    @staticmethod
    def _invoke(graph, value, config: dict[str, Any]) -> None:
        """Yield a productive batch at the graph budget, retaining its checkpoint."""
        def completed(state):
            return set(state.get("reports", {})) | {item["task_id"] for item in state.get("failures", [])}

        before = completed(graph.get_state(config).values)
        try:
            graph.invoke(value, config=config)
        except GraphRecursionError:
            after = graph.get_state(config)
            # A large batch of genuinely completed jobs may use all 100 steps.
            # Do not hide a node error or a graph loop making no verified progress.
            if (not after.next or any(task.error is not None for task in after.tasks)
                    or not (completed(after.values) - before)):
                raise

    def start(self, run_id: str, spec: dict[str, Any], plan: list[dict[str, Any]]) -> dict[str, Any]:
        run_id = self._run_id(run_id)
        normalized_spec = ProcessSpec.model_validate(spec).model_dump()
        normalized_plan = self._normalize_plan(plan)
        config = {"configurable": {"thread_id": run_id}, "recursion_limit": 100}
        with self._graph(run_id) as graph:
            if graph.get_state(config).values:
                raise ValueError("Run already exists; inspect or resume it, or choose a new run_id")
            self._invoke(graph,
                {
                    "run_id": run_id, "spec": normalized_spec, "plan": normalized_plan,
                    "status": "CREATED", "jobs": {}, "job_states": {}, "reports": {},
                    "attempts": {task["task_id"]: 1 for task in normalized_plan}, "retry_history": [],
                    "task_reviews": {},
                    "report_before": {
                        task["task_id"]: self._report_marker(Path(task["report_path"]))
                        for task in normalized_plan
                    },
                    "failures": [], "blocked_tasks": [], "created_at": utc_now(),
                },
                config=config,
            )
            return self._snapshot(graph, config, run_id)

    def resume(
        self,
        run_id: str,
        decision: dict[str, Any],
        *,
        task_cpu_ids: dict[str, list[int] | tuple[int, ...]] | None = None,
        cpu_reason: str = "explicit runtime CPU reallocation on review release",
    ) -> dict[str, Any]:
        config = {"configurable": {"thread_id": self._run_id(run_id)}, "recursion_limit": 100}
        with self._graph(run_id) as graph:
            current = self._snapshot(graph, config, run_id)
            if current["status"] == "NOT_FOUND":
                raise ValueError("Unknown run_id")
            if not current["interrupts"]:
                raise ValueError("Run is not waiting for input; failed runs need a deliberate new attempt")
            kind = current["interrupts"][0]["value"].get("kind")
            if kind != "jobs_pending":
                # Reject malformed or synthetic production decisions before
                # adding a resume value to the persistent checkpoint.
                self._review_decision(decision, current["state"])
            elif decision != {"event": "jobs_ready"}:
                raise ValueError("Job waiting resumes with {'event': 'jobs_ready'}")

            state_update: dict[str, Any] | None = None
            if task_cpu_ids is not None:
                if kind == "jobs_pending":
                    raise ValueError("task_cpu_ids can only be supplied on a human review release")
                state = current["state"]
                known_ids = {item["task_id"] for item in state["plan"]}
                unknown = set(task_cpu_ids) - known_ids
                if unknown:
                    raise ValueError(f"Unknown task_id(s): {sorted(unknown)}")
                submitted = set(state.get("jobs", {}))
                already = set(task_cpu_ids) & submitted
                if already:
                    raise ValueError(f"Cannot reallocate cpu_ids for already-submitted task(s): {sorted(already)}")
                changes: list[dict[str, Any]] = []
                plan = []
                for item in state["plan"]:
                    tid = item["task_id"]
                    if tid in task_cpu_ids:
                        new_cpus = list(task_cpu_ids[tid])
                        changes.append({
                            "task_id": tid,
                            "previous_cpu_ids": item.get("cpu_ids"),
                            "cpu_ids": new_cpus,
                        })
                        plan.append({**item, "cpu_ids": new_cpus})
                    else:
                        plan.append(item)
                plan = self._normalize_plan(plan)
                history = list(state.get("retry_history", [])) + [{
                    "kind": "cpu_reallocation_on_resume",
                    "review_kind": kind,
                    "changes": changes,
                    "reason": cpu_reason,
                    "at": utc_now(),
                }]
                state_update = {"plan": plan, "retry_history": history}

            cmd = Command(resume=decision, update=state_update) if state_update is not None else Command(resume=decision)
            self._invoke(graph, cmd, config=config)
            return self._snapshot(graph, config, run_id)

    def status(self, run_id: str) -> dict[str, Any]:
        config = {"configurable": {"thread_id": self._run_id(run_id)}}
        with self._graph(run_id) as graph:
            return self._snapshot(graph, config, run_id)

    def retry_task(self, run_id: str, task_id: str, *, timeout_seconds: int | None = None,
                   cpu_ids: list[int] | tuple[int, ...] | None = None,
                   reason: str = "explicit runtime retry") -> dict[str, Any]:
        """Retry one failed task, preserving verified upstream work.

        Only runtime resource limits (``timeout_seconds`` and/or ``cpu_ids``) may
        change. The adapter's private output paths move to a fresh directory;
        science inputs, command semantics, and approval gates are unchanged.
        Other changes require a new run, rather than implicit invalidation.
        """
        config = {"configurable": {"thread_id": self._run_id(run_id)}, "recursion_limit": 100}
        with self._graph(run_id) as graph:
            current = self._snapshot(graph, config, run_id)
            if current["status"] not in {"FAILED", "VALIDATION_FAILED", "PARTIAL_FAILED"}:
                raise ValueError("Task retry requires a failed run; inspect or resume the current run")
            state = current["state"]
            failed_tasks = {failure["task_id"] for failure in state.get("failures", [])}
            if failed_tasks != {task_id}:
                raise ValueError("This initial retry interface requires exactly the selected task to have failed")
            task = next(task for task in state["plan"] if task["task_id"] == task_id)
            if not task.get("output_dir"):
                raise ValueError("Task retry needs a declared private output_dir; use a new run for this legacy task")
            if any(task_id in item["depends_on"] and item["task_id"] in state["jobs"] for item in state["plan"]):
                raise ValueError("A downstream task was already submitted; changed inputs require a new run")

            previous_attempt = state.get("attempts", {}).get(task_id, 1)
            attempt = previous_attempt + 1
            old_output = self._inside(task["output_dir"])
            new_output = self._inside(self.root / "runs" / run_id / "attempts" / task_id / f"{attempt:04d}")
            if new_output.exists():
                raise ValueError("Retry output directory already exists; inspect it before choosing a new run")

            def relocate(value: str) -> str:
                # Explicit, complete path values only; never rewrite code or
                # arbitrary substrings in a scientific expression/command.
                if value == str(old_output) or value.startswith(str(old_output) + "/"):
                    return str(new_output) + value[len(str(old_output)):]
                return value

            revised = {**task, "output_dir": str(new_output),
                       "argv": [relocate(value) for value in task["argv"]],
                       "cwd": relocate(task["cwd"]), "report_path": relocate(task["report_path"]),
                       "env": {key: relocate(value) for key, value in task["env"].items()}}
            resume_from = None
            if flag := task.get("resume_from_arg"):
                # Install after relocation: this input must keep the old path.
                # The adapter owns compatibility checks and numerical reuse.
                resume_from = str(old_output)
                if flag in revised["argv"]:
                    revised["argv"][revised["argv"].index(flag) + 1] = resume_from
                else:
                    revised["argv"].extend([flag, resume_from])
            if task_id == "kira" or task_id.startswith("kira_") or task_id == "stage_4_kira_reduction":
                revised["env"]["HEP_KIRA_PREVIOUS_OUTPUT"] = str(old_output)
                strat_path = self.root / "runs" / run_id / "kira_strategy.json"
                if strat_path.is_file():
                    revised["env"]["HEP_KIRA_STRATEGY_FILE"] = str(strat_path)
            if timeout_seconds is not None:
                revised["timeout_seconds"] = timeout_seconds
            if cpu_ids is not None:
                revised["cpu_ids"] = list(cpu_ids)
            plan = []
            relocated_inputs = []
            for item in state["plan"]:
                if item["task_id"] == task_id:
                    plan.append(revised)
                elif task_id in item["depends_on"] and item["task_id"] not in state["jobs"]:
                    # The dependency still names the same scientific result,
                    # now produced in a different attempt directory. Only its
                    # explicit input paths move; downstream outputs do not.
                    dependent = {**item, "argv": [relocate(value) for value in item["argv"]],
                                 "env": {key: relocate(value) for key, value in item["env"].items()}}
                    if dependent["argv"] != item["argv"] or dependent["env"] != item["env"]:
                        relocated_inputs.append(item["task_id"])
                    plan.append(dependent)
                else:
                    plan.append(item)
            plan = self._normalize_plan(plan)
            history = list(state.get("retry_history", [])) + [{
                "task_id": task_id, "previous_attempt": previous_attempt, "attempt": attempt,
                "previous_job_id": state["jobs"][task_id], "previous_report_path": task["report_path"],
                "previous_output_dir": str(old_output), "output_dir": str(new_output),
                "previous_timeout_seconds": task["timeout_seconds"],
                "timeout_seconds": revised["timeout_seconds"],
                "previous_cpu_ids": task.get("cpu_ids"),
                "cpu_ids": revised.get("cpu_ids"),
                "reason": reason, "at": utc_now(),
                "downstream_inputs_relocated": relocated_inputs,
                "resume_from": resume_from,
                "failures": state["failures"],
            }]
            graph.update_state(config, {
                "plan": plan, "status": "APPROVED", "failures": [], "blocked_tasks": [],
                "jobs": {key: value for key, value in state["jobs"].items() if key != task_id},
                "job_states": {key: value for key, value in state.get("job_states", {}).items() if key != task_id},
                "reports": {key: value for key, value in state.get("reports", {}).items() if key != task_id},
                "report_before": {**state.get("report_before", {}), task_id: None},
                "attempts": {**state.get("attempts", {}), task_id: attempt}, "retry_history": history,
            }, as_node="plan_review")
            # This reuses the original plan approval for a runtime-only change;
            # it neither creates nor bypasses a scientific review decision.
            self._invoke(graph, None, config=config)
            return self._snapshot(graph, config, run_id)

    def watch(self, run_id: str, *, timeout_seconds: float = 300,
              poll_interval: float = 1.0) -> dict[str, Any]:
        """Advance completed jobs until a real review, failure, or time budget.

        Unchanged job polls do not write graph checkpoints. Stopping this watcher
        leaves the detached jobs and their graph state available for another call.
        """
        if timeout_seconds < 0 or poll_interval <= 0:
            raise ValueError("Watch timeout must be nonnegative and poll interval positive")
        deadline = time.monotonic() + timeout_seconds
        while True:
            current = self.status(run_id)
            if current["status"] in {"FAILED", "PARTIAL_FAILED"}:
                state = current["state"]
                failed_ids = {item["task_id"] for item in state.get("failures", [])}
                if len(failed_ids) == 1:
                    task_id = next(iter(failed_ids))
                    task = next(item for item in state["plan"] if item["task_id"] == task_id)
                    job = state.get("job_states", {}).get(task_id, {})
                    # Exit 124 alone could also come from the program itself;
                    # require the executor's explicit time-budget diagnosis.
                    if (job.get("exit_code") == 124 and job.get("error") == "Job time budget exceeded"
                            and task.get("output_dir") and task.get("timeout_retry_seconds")
                            and state.get("attempts", {}).get(task_id, 1) - 1 < task.get("max_timeout_retries", 0)):
                        if time.monotonic() >= deadline:
                            return {**current, "watch_timed_out": True}
                        retry_budget = task["timeout_retry_seconds"]
                        if int(state.get("spec", {}).get("loop_order", 1) or 1) >= 2 and state.get("attempts", {}).get(task_id, 1) > 1:
                            retry_budget = max(int(retry_budget), min(86400, int(task["timeout_seconds"]) * 2))
                        self.retry_task(run_id, task_id, timeout_seconds=retry_budget,
                                        reason="configured timeout retry")
                        continue
            if current["status"] != "WAITING_JOBS":
                # A controller killed between nodes may leave a resumable next
                # node. Recorded controller errors need deliberate recovery.
                if (not current["interrupts"] and current.get("next") and
                        current["status"] != "CONTROLLER_ERROR"):
                    if time.monotonic() >= deadline:
                        return {**current, "watch_timed_out": True}
                    current = self.recover(run_id)
                    continue
                return current
            state = current["state"]
            changed = any(
                result.get("state") in {"SUCCEEDED", "FAILED", "CANCELLED", "LOST", "UNKNOWN"}
                and result.get("state") != state.get("job_states", {}).get(task_id, {}).get("state")
                for task_id, result in (
                    (task_id, self.runner.status(job_id))
                    for task_id, job_id in state.get("jobs", {}).items()
                )
            )
            if changed:
                self.resume(run_id, {"event": "jobs_ready"})
                continue
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return {**current, "watch_timed_out": True}
            time.sleep(min(poll_interval, remaining))

    def recover(self, run_id: str) -> dict[str, Any]:
        """Replay an unfinished node after a controller exception or restart.

        It does not supply approval decisions or restart a failed calculation.
        A submit replay reconnects via the same job IDs in the durable runner.
        """
        config = {"configurable": {"thread_id": self._run_id(run_id)}, "recursion_limit": 100}
        with self._graph(run_id) as graph:
            current = self._snapshot(graph, config, run_id)
            if current["status"] == "NOT_FOUND":
                raise ValueError("Unknown run_id")
            if current["interrupts"]:
                return current
            if current.get("next"):
                self._invoke(graph, None, config=config)
            return self._snapshot(graph, config, run_id)

    def kira_sharded_status(self, run_id: str) -> dict[str, Any]:
        """Read-only summary of sharded Kira family checkpoints (`kira_plan.json` + `completion.json`)."""
        run_id = self._run_id(run_id)
        run_dir = self._inside(self.root / "runs" / run_id)
        if not run_dir.is_dir():
            return {"run_id": run_id, "found": False, "families": []}

        attempt_dirs = (
            sorted((run_dir / "attempts/kira").glob("[0-9]*"))
            if (run_dir / "attempts/kira").is_dir()
            else sorted((run_dir / "attempts/stage_4_kira_reduction").glob("[0-9]*"))
            if (run_dir / "attempts/stage_4_kira_reduction").is_dir()
            else []
        )
        kira_stage_dir = (
            attempt_dirs[-1]
            if attempt_dirs
            else (run_dir / "kira")
            if (run_dir / "kira").is_dir()
            else (run_dir / "stage_4_kira_reduction")
        )
        candidates = [
            kira_stage_dir / "work/kira_run",
            kira_stage_dir / "kira_run",
            kira_stage_dir / "kira_families",
            *sorted(kira_stage_dir.glob("subsectors/*/work/kira_run")),
        ]
        found_roots = [c for c in candidates if c.is_dir()]
        families: list[dict[str, Any]] = []
        for kroot in found_roots:
            for fam_dir in sorted(kroot.iterdir()):
                if not fam_dir.is_dir() or fam_dir.name == "master_integrals" or fam_dir.name.startswith("."):
                    continue
                comp_path = fam_dir / "completion.json"
                comp_passed = False
                if comp_path.is_file():
                    try:
                        comp_passed = json.loads(comp_path.read_text(encoding="utf-8")).get("passed") is True
                    except (OSError, ValueError):
                        comp_passed = False
                families.append({
                    "family_name": fam_dir.name,
                    "family_dir": str(fam_dir),
                    "completed": comp_passed,
                    "has_kira_db": (fam_dir / "results/kira.db").is_file(),
                })
        strategy_path = run_dir / "kira_strategy.json"
        return {
            "run_id": run_id,
            "found": bool(found_roots),
            "family_count": len(families),
            "completed_count": sum(1 for f in families if f["completed"]),
            "kira_strategy_present": strategy_path.is_file(),
            "families": families,
        }
