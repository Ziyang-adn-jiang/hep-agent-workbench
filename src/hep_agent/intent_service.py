"""Durable, single-concurrency natural-language planning for supported profiles.

Planning produces a proposal. Only an explicit submit creates a calculation,
and that calculation still waits at the existing human plan-review checkpoint.
"""
from __future__ import annotations

import json
from pathlib import Path
import threading
from uuid import uuid4

from .intent_planner import PROFILES, validate_profile_parameters
from .paths import atomic_json, identifier
from .web_service import Conflict, now


def _plan(root, prompt, on_event):
    from .intent_planner import plan_intent
    return plan_intent(root, prompt, on_event)


def _validate(proposal):
    from .intent_planner import validate_proposal
    return validate_proposal(proposal)


class IntentService:
    def __init__(self, workbench, *, planner=None, validator=None, poll_seconds=.2):
        self.workbench = workbench
        self.root = workbench.root
        self.records = workbench.workspace.directory("web/state/intents")
        self.planner = planner or _plan
        self.validator = validator or _validate
        self.poll_seconds = poll_seconds
        self.lock = threading.RLock()
        self.stop_event = threading.Event()
        self.thread = None

    def _path(self, intent_id):
        return self.records / (identifier(intent_id) + ".json")

    def _read(self, intent_id):
        path = self._path(intent_id)
        if not path.is_file():
            raise FileNotFoundError("Unknown planning request")
        return json.loads(path.read_text())

    def _save(self, record):
        record["updated_at"] = now()
        atomic_json(self._path(record["intent_id"]), record)

    @staticmethod
    def _event(record, kind, message, details=None):
        event = {"type": str(kind)[:80], "message": str(message)[:2000], "at": now(), "attempt": record["attempt"]}
        if details is not None:
            # The planner emits public evidence, never its hidden reasoning.
            serialized = json.dumps(details, ensure_ascii=False)
            event["details"] = details if len(serialized) <= 16000 else {"omitted": "Event detail exceeds display limit"}
        record["events"].append(event)
        record["events"] = record["events"][-200:]

    def start(self):
        with self.lock:
            for path in self.records.glob("*.json"):
                record = json.loads(path.read_text())
                if record["status"] == "PLANNING":
                    record["status"] = "INTERRUPTED"
                    record["error"] = "Service restarted during planning; retry explicitly to request a new model call."
                    self._event(record, "interrupted", record["error"])
                    self._save(record)
        self.stop_event.clear()
        self.thread = threading.Thread(target=self._loop, name="hep-intent-planner", daemon=True)
        self.thread.start()

    def close(self):
        self.stop_event.set()
        if self.thread:
            # An in-flight provider call cannot hold HTTP shutdown indefinitely.
            # Late callbacks/results are discarded; restart exposes INTERRUPTED.
            self.thread.join(timeout=1)
            self.thread = None

    def create(self, prompt, execution_mode="research"):
        if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 12000:
            raise ValueError("Provide a nonempty planning request of at most 12000 characters")
        if execution_mode not in {"research", "integration_test"}:
            raise ValueError("Unsupported execution mode")
        with self.lock:
            record = {"intent_id": "intent-" + uuid4().hex, "prompt": prompt.strip(),
                      "execution_mode": execution_mode, "status": "QUEUED", "proposal": None,
                      "events": [], "run_id": None, "error": None, "attempt": 1,
                      "created_at": now(), "queued_at": now()}
            self._event(record, "queued", "Planning request recorded; no calculation has been submitted.")
            self._save(record)
            return record

    def detail(self, intent_id):
        with self.lock:
            return self._read(intent_id)

    def list_intents(self):
        with self.lock:
            records = [json.loads(path.read_text()) for path in self.records.glob("*.json")]
            return {"intents": sorted(records, key=lambda item: item["created_at"], reverse=True)}

    def retry(self, intent_id):
        with self.lock:
            record = self._read(intent_id)
            if record["status"] not in {"FAILED", "INTERRUPTED", "NEEDS_CAPABILITY"}:
                raise Conflict("Only failed, interrupted, or unsupported planning requests can be retried")
            record.update(status="QUEUED", error=None, proposal=None, attempt=record["attempt"] + 1, queued_at=now())
            self._event(record, "retry_requested", "An explicit planning retry was requested.")
            self._save(record)
            return record

    def _checked_proposal(self, raw):
        proposal = self.validator(raw)
        if not isinstance(proposal, dict):
            raise ValueError("Planner validation must return a proposal object")
        executable = proposal.get("executable") is True
        if executable:
            if proposal.get("profile_id") not in PROFILES or proposal.get("parameters") is None:
                raise ValueError("Executable proposal requires a supported profile and complete parameters")
            if proposal.get("missing_capabilities") or proposal.get("unresolved_questions"):
                raise ValueError("Executable proposal still has unresolved capabilities or questions")
            proposal["parameters"] = validate_profile_parameters(proposal["profile_id"], proposal["parameters"])
            stages = [item["stage"] for item in proposal.get("task_plan", [])]
            if stages != PROFILES[proposal["profile_id"]]["stages"]:
                raise ValueError("Proposal task stages do not match the supported profile")
        return proposal

    def submit(self, intent_id):
        with self.lock:
            record = self._read(intent_id)
            if record["run_id"]:
                return {"intent": record, "run_id": record["run_id"], "run": self.workbench.detail(record["run_id"])}
            if record["status"] != "READY":
                raise Conflict("Only a validated executable proposal can be submitted")
            proposal = self._checked_proposal(record["proposal"])
            if not proposal["executable"]:
                record.update(status="NEEDS_CAPABILITY", proposal=proposal)
                self._save(record)
                raise Conflict("The proposal requires a capability or clarification before submission")
            run_id = record.get("submission_run_id") or "web-" + record["intent_id"]
            record["submission_run_id"] = run_id
            self._save(record)  # The same submission reconnects after a lost ACK.
            run = self.workbench.create({**proposal["parameters"], "profile_id": proposal["profile_id"]},
                                        execution_mode=record["execution_mode"], run_id=run_id)
            record.update(status="SUBMITTED", run_id=run_id, error=None)
            self._event(record, "submitted", "Calculation created and awaiting the human plan review.",
                        {"run_id": run_id, "profile_id": proposal["profile_id"]})
            self._save(record)
            return {"intent": record, "run_id": run_id, "run": run}

    def _next(self):
        with self.lock:
            queued = [json.loads(path.read_text()) for path in self.records.glob("*.json")]
            queued = [item for item in queued if item["status"] == "QUEUED"]
            if not queued:
                return None
            record = min(queued, key=lambda item: item["queued_at"])
            record.update(status="PLANNING", error=None)
            self._event(record, "planning", "Model planning started; scientific execution remains separate.")
            self._save(record)
            return record

    def _process(self, record):
        intent_id, attempt = record["intent_id"], record["attempt"]

        def on_event(kind, message, details=None):
            with self.lock:
                current = self._read(intent_id)
                if self.stop_event.is_set() or current["attempt"] != attempt or current["status"] != "PLANNING":
                    return
                self._event(current, kind, message, details)
                self._save(current)

        try:
            proposal = self._checked_proposal(self.planner(self.root, record["prompt"], on_event))
            with self.lock:
                current = self._read(intent_id)
                if self.stop_event.is_set() or current["attempt"] != attempt or current["status"] != "PLANNING":
                    return
                current.update(status="READY" if proposal["executable"] else "NEEDS_CAPABILITY", proposal=proposal, error=None)
                self._event(current, "proposal_ready", "Proposal checked against the supported calculation capabilities.",
                            {"executable": proposal["executable"], "profile_id": proposal.get("profile_id"),
                             "missing_capabilities": proposal.get("missing_capabilities", [])})
                self._save(current)
        except Exception as exc:
            with self.lock:
                current = self._read(intent_id)
                if self.stop_event.is_set() or current["attempt"] != attempt or current["status"] != "PLANNING":
                    return
                # PlannerError is the planner's explicitly sanitized provider
                # message. Other SDK exception bodies can contain credentials.
                safe = str(exc)[:2000] if type(exc).__name__ == "PlannerError" else "Planning failed; inspect configuration or proposal validity before an explicit retry."
                current.update(status="FAILED", error=f"{type(exc).__name__}: {safe}")
                self._event(current, "failed", current["error"])
                self._save(current)

    def _loop(self):
        while not self.stop_event.is_set():
            record = self._next()
            if record is None:
                self.stop_event.wait(self.poll_seconds)
            else:
                self._process(record)
