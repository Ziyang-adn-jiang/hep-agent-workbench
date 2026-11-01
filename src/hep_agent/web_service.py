"""Persistent single-run controller for the fixed web workbench profile.

The browser submits explicit review decisions. A separate application thread
consumes those decisions and watches jobs; disconnecting never stops a job.
"""
from __future__ import annotations

from datetime import datetime, timezone
import fcntl
import json
from pathlib import Path
import threading
from uuid import uuid4

from .cli import compact
from .compiler import CalculationInput, LABELS, compile_run
from .bbbar_recipe import BBbarInput, LABELS as BBBAR_LABELS, compile_bbbar_run
from .native_recipe import NativeBBbarInput, LABELS as NATIVE_LABELS, compile_native_run
from .native_assembly import PROFILE as NATIVE_PROFILE
from .inspection import inspect_run
from .paths import Workspace, atomic_json, identifier
from .runner import JobRunner
from .schemas import ReviewDecision
from .workflow import Workflow

TERMINAL = {"COMPLETE", "TEST_COMPLETE", "REJECTED", "FAILED", "PARTIAL_FAILED", "VALIDATION_FAILED"}
HUMAN_GATES = {"plan_review", "task_review", "scientific_review"}


def now():
    return datetime.now(timezone.utc).isoformat()


class Conflict(ValueError):
    """The requested action no longer matches the current calculation state."""


class Workbench:
    def __init__(self, root, *, compiler=compile_run, poll_seconds=.5):
        self.workspace = Workspace(root)
        self.root = self.workspace.root
        self.records = self.workspace.directory("web/state/runs")
        self.controller_path = self.workspace.writable("web/state/controller.json")
        self.workflow = Workflow(self.root)
        self.runner = JobRunner(self.root)
        self.compiler = compiler
        self.poll_seconds = poll_seconds
        self.lock = threading.RLock()
        self.stop_event = threading.Event()
        self.thread = None
        self.file_lock = None
        self.active_run_id = None
        if self.controller_path.is_file():
            self.active_run_id = json.loads(self.controller_path.read_text()).get("active_run_id")

    def start(self):
        self.file_lock = self.workspace.writable("web/state/service.lock").open("a+")
        try:
            fcntl.flock(self.file_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self.file_lock.close()
            self.file_lock = None
            raise RuntimeError("Another workbench controller already owns this workspace") from None
        self.stop_event.clear()
        self.thread = threading.Thread(target=self._loop, name="hep-workbench-controller", daemon=True)
        self.thread.start()

    def close(self):
        self.stop_event.set()
        if self.thread:
            self.thread.join()  # Watch budgets are short; submitted jobs remain detached.
            self.thread = None
        if self.file_lock:
            fcntl.flock(self.file_lock, fcntl.LOCK_UN)
            self.file_lock.close()
            self.file_lock = None

    def _path(self, run_id):
        return self.records / (identifier(run_id) + ".json")

    def _record(self, run_id):
        path = self._path(run_id)
        if not path.is_file():
            raise FileNotFoundError("Unknown web calculation")
        return json.loads(path.read_text())

    def _save(self, record):
        record["updated_at"] = now()
        atomic_json(self._path(record["run_id"]), record)

    def _set_active(self, run_id):
        self.active_run_id = run_id
        atomic_json(self.controller_path, {"active_run_id": run_id, "updated_at": now()})

    @staticmethod
    def _gate(snapshot):
        for item in snapshot.get("interrupts", []):
            value = item["value"]
            if value.get("kind") in HUMAN_GATES:
                return {"interrupt_id": item["id"], "kind": value["kind"],
                        **{key: value[key] for key in ("task_id", "attempt") if key in value}}
        return None

    def create(self, inputs, *, execution_mode="research", run_id=None):
        with self.lock:
            is_bbbar = inputs.get("profile_id", "").startswith("bbbar_bfm_reference_")
            is_native = inputs.get('profile_id') == NATIVE_PROFILE
            requested = (NativeBBbarInput if is_native else BBbarInput if is_bbbar else CalculationInput).model_validate(inputs)
            compiler = compile_native_run if is_native else compile_bbbar_run if is_bbbar else self.compiler
            fallback_title = ("bbbar BFM · 原生 ABISS 一圈干涉" if is_native else "bbbar BFM · fixed-point ordered interference" if is_bbbar else
                              f"ttbar √s={requested.sqrt_s_GeV} GeV, cosθ={requested.cos_theta}")
            if run_id is not None:
                identifier(run_id)
                run = self.workspace.writable(Path("runs") / run_id)
                if run.exists():
                    try:
                        saved_input = json.loads((run / "input.json").read_text())
                        spec = json.loads((run / "spec.json").read_text())
                        plan = json.loads((run / "plan.json").read_text())
                    except (OSError, ValueError) as exc:
                        raise Conflict("An incomplete compiled run already exists; inspect it before retrying submission") from exc
                    if (saved_input != requested.parameters() or spec.get("profile_id") != requested.profile_id
                            or spec.get("execution_mode") != execution_mode):
                        raise Conflict("Existing run_id belongs to different calculation inputs")
                    if self._path(run_id).is_file():
                        return self.detail(run_id)
                    built = {"run_id": run_id, "spec": spec, "plan": plan, "parameters": saved_input,
                             "title": requested.title.strip() or fallback_title}
                else:
                    built = compiler(self.root, inputs, execution_mode=execution_mode, run_id=run_id)
            else:
                built = compiler(self.root, inputs, execution_mode=execution_mode)
            if self.workflow.status(built["run_id"])["status"] == "NOT_FOUND":
                self.workflow.start(built["run_id"], built["spec"], built["plan"])
            record = {key: built[key] for key in ("run_id", "title", "parameters")}
            record.update(created_at=now(), scope=built["spec"]["scope"], execution_mode=execution_mode,
                          profile_id=built["spec"].get("profile_id"), pending_action=None, controller_error=None)
            self._save(record)
            return self.detail(built["run_id"])

    def _summary(self, record, snapshot=None):
        snapshot = snapshot or self.workflow.status(record["run_id"])
        return {**{key: record.get(key) for key in ("run_id", "title", "parameters", "scope", "profile_id", "execution_mode", "created_at", "updated_at", "controller_error")},
                "status": snapshot["status"], "queued": bool(record.get("pending_action") and self.active_run_id != record["run_id"]),
                "action_pending": bool(record.get("pending_action") or record.get("recover_requested")), "active_run_id": self.active_run_id,
                "review": self._gate(snapshot)}

    def list_runs(self):
        with self.lock:
            records = [json.loads(path.read_text()) for path in self.records.glob("*.json")]
            return {"runs": [self._summary(record) for record in sorted(records, key=lambda x: x["created_at"], reverse=True)]}

    def detail(self, run_id):
        with self.lock:
            record = self._record(run_id)
            snapshot = self.workflow.status(run_id)
            state = snapshot.get("state", {})
            inspection = inspect_run(self.root, run_id)
            plan = {task["task_id"]: task for task in state.get("plan", [])}
            rows = []
            for row in inspection["tasks"]:
                task = plan[row["task_id"]]
                progress = None
                try:
                    artifact = self.artifact(run_id, task["task_id"], "progress")
                    if not artifact["truncated"]:
                        progress = json.loads(artifact["text"])
                except (FileNotFoundError, ValueError):
                    pass
                labels = NATIVE_LABELS if record.get('profile_id') == NATIVE_PROFILE else BBBAR_LABELS if record.get("profile_id", "").startswith("bbbar_bfm_reference_") else LABELS
                rows.append({**row, "label": labels.get(row["task_id"], row["task_id"]),
                             "cpu_ids": task.get('cpu_ids'),
                             "depends_on": task["depends_on"], "timeout_seconds": task["timeout_seconds"],
                             "input": record["parameters"], "progress": progress,
                             "artifacts": ["report", "stdout", "stderr", "progress"]})
            results = {"scope": record["scope"]}
            for stage in plan:
                report = state.get("reports", {}).get(stage, {})
                if report.get("passed") is True and isinstance(report.get("result_summary"), dict):
                    if (record.get("profile_id", "").startswith("bbbar_bfm_reference_") and stage == "combined") or (record.get('profile_id') == NATIVE_PROFILE and stage == 'native_assembly'):
                        # Earlier summaries describe incomplete, separate sectors.
                        # The final assembly must not inherit their missing-sector
                        # labels or unqualified intermediate Laurent coefficients.
                        # Those summaries remain available in each task's report.
                        results = {}
                    results.update(report["result_summary"])
            # The scope is controlled by the profile, never inferred from values.
            results["scope"] = record["scope"]
            return {**self._summary(record, snapshot), "snapshot": compact(snapshot), "inspection": inspection,
                    "tasks": rows, "results": results}

    def review(self, run_id, decision, *, interrupt_id):
        with self.lock:
            record = self._record(run_id)
            if record.get("pending_action"):
                raise Conflict("A recorded action is already pending")
            snapshot = self.workflow.status(run_id)
            gate = self._gate(snapshot)
            if not gate or gate["interrupt_id"] != interrupt_id:
                raise Conflict("Review is stale; reload the current review checkpoint")
            decision = ReviewDecision.model_validate(decision).model_dump()
            decision["reviewer"] = decision["reviewer"].strip()
            if not decision["reviewer"]:
                raise ValueError("A review needs a named reviewer")
            if decision["reviewer"] == "test_harness" and record["execution_mode"] != "integration_test":
                raise ValueError("test_harness reviews require explicit integration_test mode")
            record["pending_action"] = {"action_id": uuid4().hex, "kind": "review", "gate": gate,
                                        "decision": decision, "requested_at": now()}
            record["controller_error"] = None
            self._save(record)
            return self.detail(run_id)

    def retry(self, run_id, task_id, *, timeout_seconds=None, reason="explicit runtime retry"):
        with self.lock:
            record = self._record(run_id)
            if record.get("pending_action"):
                raise Conflict("A recorded action is already pending")
            snapshot = self.workflow.status(run_id)
            state = snapshot.get("state", {})
            if snapshot["status"] not in {"FAILED", "PARTIAL_FAILED", "VALIDATION_FAILED"}:
                raise Conflict("Only a failed calculation can request a task retry")
            if {item["task_id"] for item in state.get("failures", [])} != {task_id}:
                raise Conflict("Retry must select the single failed task")
            if timeout_seconds is not None and not 1 <= timeout_seconds <= 7200:
                raise ValueError("Retry timeout must be from 1 to 7200 seconds")
            record["pending_action"] = {"action_id": uuid4().hex, "kind": "retry", "task_id": task_id,
                                        "attempt": state["attempts"][task_id], "timeout_seconds": timeout_seconds,
                                        "reason": reason, "requested_at": now()}
            record["controller_error"] = None
            self._save(record)
            return {"action": "retry_requested", "result": record["pending_action"], "run": self.detail(run_id)}

    def recover(self, run_id):
        with self.lock:
            record = self._record(run_id)
            snapshot = self.workflow.status(run_id)
            if not record.get("controller_error") and snapshot["status"] != "CONTROLLER_ERROR":
                raise Conflict("No controller error requires recovery")
            record["controller_error"] = None
            record["recover_requested"] = now()
            self._save(record)
            return {"action": "controller_recovery_requested", "run": self.detail(run_id)}

    def cancel(self, run_id, job_id):
        with self.lock:
            self._record(run_id)
            state = self.workflow.status(run_id).get("state", {})
            owned = set(state.get("jobs", {}).values()) | {item["previous_job_id"] for item in state.get("retry_history", [])}
            if job_id not in owned:
                raise ValueError("Job is not an attempt of this calculation")
            result = self.runner.cancel(job_id)
            return {"action": "cancellation_requested", "result": result, "run": self.detail(run_id)}

    def artifact(self, run_id, task_id, kind):
        with self.lock:
            self._record(run_id)
            state = self.workflow.status(run_id).get("state", {})
            task = next((task for task in state.get("plan", []) if task["task_id"] == task_id), None)
            if not task:
                raise FileNotFoundError("Unknown task")
            allowed = self.workspace.writable(Path("runs") / run_id)
            limit = 65536
            if kind == "report":
                # The real full-helicity report is about 193 KB. Keep it whole
                # for human review; log tails retain their smaller bound.
                limit = 1024 * 1024
                path = Path(task["report_path"])
            elif kind == "progress":
                limit = 32768
                output = Path(task["output_dir"])
                path = next((item for item in [output / "progress.json", output / "work/progress.json"] if item.is_file()), output / "progress.json")
            elif kind in {"stdout", "stderr"}:
                job_id = state.get("jobs", {}).get(task_id)
                if not job_id:
                    raise FileNotFoundError("Task has not been submitted")
                allowed = self.workspace.writable(Path("jobs") / identifier(job_id))
                path = allowed / (kind + ".log")
            else:
                raise FileNotFoundError("Unknown artifact kind")
            path = self.workspace.writable(path)
            if not path.is_relative_to(allowed):
                raise ValueError("Artifact does not belong to this calculation or its job")
            if not path.is_file():
                raise FileNotFoundError("Artifact is not available yet")
            size = path.stat().st_size
            with path.open("rb") as stream:
                if kind in {"stdout", "stderr"}:
                    stream.seek(max(0, size - limit))
                data = stream.read(limit)
            return {"kind": kind, "path": str(path), "text": data.decode("utf-8", errors="replace"),
                    "truncated": size > limit, "total_bytes": size}

    def _live_jobs(self, snapshot):
        job_ids = set(snapshot.get("state", {}).get("jobs", {}).values())
        # A durable submit can launch before its graph acknowledgement commits.
        # Keep that run's slot while any such recorded attempt is still alive.
        prefix = identifier(snapshot["run_id"]) + "--"
        job_ids.update(path.name for path in (self.root / "jobs").glob(prefix + "*")
                       if (path / "spec.json").is_file())
        return any(self.runner.status(job_id)["state"] in {"QUEUED", "RUNNING"}
                   for job_id in job_ids)

    def tick(self):
        """Consume at most one recorded decision, then observe the selected run."""
        with self.lock:
            records = [json.loads(path.read_text()) for path in self.records.glob("*.json")]
            # Rejecting an unstarted plan does not need a scientific resource slot.
            for record in records:
                action = record.get("pending_action")
                if (action and action["kind"] == "review" and not action["decision"]["approved"]
                        and action["gate"]["kind"] == "plan_review"):
                    self._apply(record)
            if self.active_run_id is None:
                candidates = [record for record in records if (record.get("pending_action") or record.get("recover_requested")) and not record.get("controller_error")]
                if candidates:
                    self._set_active(min(candidates, key=lambda x: (x.get("pending_action") or {}).get("requested_at", x.get("recover_requested")))["run_id"])
            if self.active_run_id is None:
                return
            record = self._record(self.active_run_id)
            if record.get("controller_error"):
                return
            if record.get("recover_requested"):
                self.workflow.recover(record["run_id"])
                record["recover_requested"] = None
                self._save(record)
            if record.get("pending_action"):
                self._apply(record)
            if record.get("controller_error"):
                return
            snapshot = self.workflow.watch(record["run_id"], timeout_seconds=.15, poll_interval=.05)
            if snapshot["status"] in TERMINAL and not self._live_jobs(snapshot):
                self._set_active(None)

    def _apply(self, record):
        action = record["pending_action"]
        snapshot = self.workflow.status(record["run_id"])
        if action["kind"] == "review":
            # After a crash, a decision may already have reached its checkpoint.
            # Never replay it into the next human gate.
            if self._gate(snapshot) == action["gate"]:
                self.workflow.resume(record["run_id"], action["decision"])
        elif snapshot.get("state", {}).get("attempts", {}).get(action["task_id"]) == action["attempt"]:
            self.workflow.retry_task(record["run_id"], action["task_id"],
                                     timeout_seconds=action["timeout_seconds"], reason=action["reason"])
        record["last_action"] = action
        record["pending_action"] = None
        self._save(record)

    def _loop(self):
        while not self.stop_event.is_set():
            try:
                self.tick()
            except Exception as exc:
                # A controller error stays visible and never becomes a physics pass.
                with self.lock:
                    if self.active_run_id:
                        record = self._record(self.active_run_id)
                        record["controller_error"] = f"{type(exc).__name__}: {exc}"[:2000]
                        self._save(record)
                        # Independent queued work may proceed only after the
                        # failed controller has no live jobs consuming its slot.
                        try:
                            if not self._live_jobs(self.workflow.status(self.active_run_id)):
                                self._set_active(None)
                        except (OSError, ValueError):
                            pass
            self.stop_event.wait(self.poll_seconds)
