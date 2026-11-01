"""Offline planning-controller fixtures; no provider or scientific execution."""
import threading
import time

from fastapi.testclient import TestClient
import pytest

from hep_agent.compiler import CalculationInput, PROFILES
from hep_agent.web_api import app_factory
from hep_agent.intent_planner import validate_proposal


def proposal(profile_id="ttbar_born_v1", *, executable=True):
    return {"schema_version": 1, "process": "e- e+ -> t tbar", "final_state": ["t", "tbar"],
            "framework": "background_field", "model": "SMbgfQCD_Anglerfish_Modified",
            "requested_contribution": "born_gamma_z" if profile_id == "ttbar_born_v1" else "single_qcd_vertex_benchmark",
            "loop_order": 0 if profile_id == "ttbar_born_v1" else 1,
            "approximations": ["massless_electron", "stable_on_shell_top", "zero_Z_width"], "parameters": CalculationInput().parameters(),
            "profile_id": profile_id, "scope": "Offline controller fixture; no model or scientific validation",
            "included_contributions": ["fixture Born"], "excluded_contributions": ["two-loop amplitude"],
            "assumptions": [], "human_checks": ["original plan review"], "required_capabilities": [],
            "missing_capabilities": [] if executable else ["full two-loop process"], "unresolved_questions": [],
            "executable": executable, "rationale": "Explicit test fixture, not live model output",
            "task_plan": [{"stage": stage, "label": stage, "purpose": "controller fixture"}
                          for stage in PROFILES.get(profile_id, {}).get("stages", [])]}


def fixture_app(tmp_path, planner, **kwargs):
    return app_factory(tmp_path, planner=planner, proposal_validator=validate_proposal,
                       planning_model_status=lambda root: {"configured": False, "model": None, "reasoning_effort": None,
                                                          "api_mode": "responses", "web_planning_enabled": True},
                       poll_seconds=.02, **kwargs)


def until(predicate, timeout=5):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(.02)
    raise AssertionError("Offline fixture condition timed out")


def test_planning_is_background_serial_and_submission_is_idempotent_human_gated(tmp_path, monkeypatch):
    release = threading.Event()
    entered = threading.Event()
    calls = []
    concurrent = peak = 0

    def planner(root, prompt, on_event):
        nonlocal concurrent, peak
        concurrent += 1
        peak = max(peak, concurrent)
        calls.append(prompt)
        on_event("tool_start", "Read offline capability fixture", {"tool": "fixture_capability", "source": "offline_test"})
        if len(calls) == 1:
            entered.set()
            assert release.wait(5)
        concurrent -= 1
        return proposal()

    app = fixture_app(tmp_path, planner)
    with TestClient(app) as client:
        assert client.get("/api/profile").json()["model_status"]["configured"] is False
        first = client.post("/api/intents", json={"prompt": "offline Born fixture", "execution_mode": "integration_test"}).json()
        assert entered.wait(5)
        second = client.post("/api/intents", json={"prompt": "offline second fixture"}).json()
        assert app.state.intents.detail(second["intent_id"])["status"] == "QUEUED"
        assert calls == ["offline Born fixture"]
        release.set()
        # No further HTTP requests are needed for either proposal to finish.
        until(lambda: app.state.intents.detail(second["intent_id"])["status"] == "READY")
        assert peak == 1
        assert app.state.workbench.list_runs()["runs"] == []
        endpoint = f"/api/intents/{first['intent_id']}/submit"
        submitted = client.post(endpoint).json()
        assert submitted["run"]["status"] == "AWAITING_PLAN_REVIEW"
        assert submitted["run"]["execution_mode"] == "integration_test"
        assert [task["task_id"] for task in submitted["run"]["tasks"]] == ["born"]
        assert submitted["run"]["snapshot"]["jobs"] == {}
        assert client.post(endpoint).json()["run_id"] == submitted["run_id"]
        assert len(client.get("/api/runs").json()["runs"]) == 1
        assert client.post(f"/api/intents/{first['intent_id']}/retry").status_code == 409
        assert len(client.get("/api/intents").json()["intents"]) == 2


def test_unsupported_proposal_is_preserved_without_silent_profile_fallback(tmp_path):
    unsupported = proposal(None, executable=False)
    unsupported.update(process="e- e+ -> unknown", final_state=["unknown"], requested_contribution="mixed_qcd_ew_two_loop_virtual", loop_order=2, parameters=None)
    app = fixture_app(tmp_path, lambda *args: unsupported)
    with TestClient(app) as client:
        intent = client.post("/api/intents", json={"prompt": "A full two-loop unknown process"}).json()
        intent_id = intent["intent_id"]
        until(lambda: app.state.intents.detail(intent_id)["status"] == "NEEDS_CAPABILITY")
        actual = client.get(f"/api/intents/{intent_id}").json()
        assert actual["proposal"] == unsupported
        assert actual["run_id"] is None
        assert client.post(f"/api/intents/{intent_id}/submit").status_code == 409
        assert client.get("/api/runs").json()["runs"] == []


def test_failed_model_call_is_not_retried_until_explicit_request(tmp_path):
    calls = []

    class PlannerError(RuntimeError):
        pass

    def planner(root, prompt, on_event):
        calls.append(prompt)
        if len(calls) == 1:
            on_event("model_error", "Provider rate limit", {"http_status": 429, "source": "provider_http"})
            raise PlannerError("Provider returned HTTP 429; retry explicitly later")
        return proposal()

    app = fixture_app(tmp_path, planner)
    with TestClient(app) as client:
        intent_id = client.post("/api/intents", json={"prompt": "offline rate-limit fixture"}).json()["intent_id"]
        until(lambda: app.state.intents.detail(intent_id)["status"] == "FAILED")
        time.sleep(.1)
        assert len(calls) == 1
        failed = client.get(f"/api/intents/{intent_id}").json()
        assert "429" in failed["error"]
        assert any(event.get("details", {}).get("http_status") == 429 for event in failed["events"])
        assert client.post(f"/api/intents/{intent_id}/retry").status_code == 202
        until(lambda: app.state.intents.detail(intent_id)["status"] == "READY")
        assert len(calls) == 2
        assert app.state.intents.detail(intent_id)["attempt"] == 2


def test_restart_marks_inflight_planning_interrupted_without_automatic_recall(tmp_path):
    entered, release = threading.Event(), threading.Event()

    def old_planner(root, prompt, on_event):
        entered.set()
        release.wait(5)
        return proposal()

    old = fixture_app(tmp_path, old_planner)
    with TestClient(old) as client:
        intent_id = client.post("/api/intents", json={"prompt": "offline interrupted fixture"}).json()["intent_id"]
        assert entered.wait(5)
    release.set()
    calls = []

    def restarted_planner(root, prompt, on_event):
        calls.append(prompt)
        return proposal()

    fresh = fixture_app(tmp_path, restarted_planner)
    with TestClient(fresh) as client:
        interrupted = client.get(f"/api/intents/{intent_id}").json()
        assert interrupted["status"] == "INTERRUPTED"
        assert calls == [] and interrupted["run_id"] is None
        assert client.post(f"/api/intents/{intent_id}/retry").status_code == 202
        until(lambda: fresh.state.intents.detail(intent_id)["status"] == "READY")
        assert len(calls) == 1


def test_submit_lost_ack_reconnects_same_run_and_same_plan_gate(tmp_path, monkeypatch):
    app = fixture_app(tmp_path, lambda *args: proposal())
    original_create = app.state.workbench.create
    first = True

    def lose_ack(*args, **kwargs):
        nonlocal first
        result = original_create(*args, **kwargs)
        if first:
            first = False
            raise RuntimeError("Fixture: response lost after durable run creation")
        return result

    monkeypatch.setattr(app.state.workbench, "create", lose_ack)
    with TestClient(app, raise_server_exceptions=False) as client:
        intent_id = client.post("/api/intents", json={"prompt": "offline submission fixture"}).json()["intent_id"]
        until(lambda: app.state.intents.detail(intent_id)["status"] == "READY")
        endpoint = f"/api/intents/{intent_id}/submit"
        assert client.post(endpoint).status_code == 500
        before = app.state.workbench.list_runs()["runs"][0]
        gate = before["review"]["interrupt_id"]
        response = client.post(endpoint)
        assert response.status_code == 200, response.text
        actual = response.json()
        assert actual["run_id"] == before["run_id"]
        assert actual["run"]["review"]["interrupt_id"] == gate
        assert actual["run"]["snapshot"]["jobs"] == {}
        assert len(app.state.workbench.list_runs()["runs"]) == 1
