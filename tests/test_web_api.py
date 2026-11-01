"""Real short process fixtures test web orchestration, never physics approval."""
import json
import os
from pathlib import Path
import sys
import time

from fastapi.testclient import TestClient
import pytest

from hep_agent.compiler import compile_run
from hep_agent.paths import atomic_json
from hep_agent.web_api import app_factory
from hep_agent.web_service import Workbench


FIXTURE = '''import argparse,json,time
from pathlib import Path
p=argparse.ArgumentParser();p.add_argument('--output');p.add_argument('--stage');p.add_argument('--input');a=p.parse_args()
out=Path(a.output);out.mkdir();data=json.loads(Path(a.input).read_text())
print('actual fixture output '+a.stage,flush=True)
(out/'progress.json').write_text(json.dumps({'stage':a.stage,'finished':False}))
time.sleep(2 if data['sqrt_s_GeV']=='501' and a.stage=='born' else .15)
passed=not (a.stage=='ward' and data['cos_theta']=='1/2')
(out/'report.json').write_text(json.dumps({'passed':passed,'scope':'web integration fixture; no physics claim','checks':[{'name':'fixture report','passed':passed}],'result_summary':{a.stage:{'value':'fixture-only'}}}))
(out/'progress.json').write_text(json.dumps({'stage':a.stage,'finished':True}))
'''


def fixture_compiler(root, inputs, **kwargs):
    built = compile_run(root, inputs, **kwargs)
    script = Path(root) / "fixture_web_adapter.py"
    if not script.exists():
        script.write_text(FIXTURE)
    plan = [task for task in built["plan"] if task["task_id"] in {"born", "ward", "assembly"}]
    for i, task in enumerate(plan):
        task["depends_on"] = [] if i == 0 else [plan[i - 1]["task_id"]]
        task["argv"] = [sys.executable, str(script), "--output", task["output_dir"], "--stage", task["task_id"],
                        "--input", str(Path(root) / "runs" / built["run_id"] / "input.json")]
        task["cpu_ids"] = [min(os.sched_getaffinity(0))]
    built["plan"] = plan
    built["spec"]["scope"] = "Web controller integration fixture; no scientific approval"
    return built


def until(predicate, timeout=20):
    end = time.monotonic() + timeout
    last = None
    while time.monotonic() < end:
        last = predicate()
        if last:
            return last
        time.sleep(.05)
    raise AssertionError(f"Condition did not finish; last={last!r}")


def approve(client, run_id, reviewer="test_harness"):
    run = client.get(f"/api/runs/{run_id}").json()
    reply = client.post(f"/api/runs/{run_id}/review", json={"approved": True, "reviewer": reviewer,
                         "note": "Explicit integration fixture review only", "interrupt_id": run["review"]["interrupt_id"]})
    assert reply.status_code == 200, reply.text
    return reply.json()


def test_api_rejects_untrusted_inputs_and_stale_or_synthetic_research_approvals(tmp_path):
    with TestClient(app_factory(tmp_path)) as client:
        assert client.get("/api/profile").json()["defaults"]["cos_theta"] == "1/3"
        assert client.post("/api/runs", json={"sqrt_s_GeV": "500;Run[]"}).status_code == 422
        assert client.post("/api/runs", json={}, headers={"Origin": "https://foreign.invalid"}).status_code == 403
        created = client.post("/api/runs", json={}).json()
        run_id = created["run_id"]
        assert created["execution_mode"] == "research"
        assert created["status"] == "AWAITING_PLAN_REVIEW"
        assert created["snapshot"]["jobs"] == {}
        body = {"approved": True, "reviewer": "test_harness", "interrupt_id": created["review"]["interrupt_id"]}
        assert client.post(f"/api/runs/{run_id}/review", json=body).status_code == 400
        body.update(reviewer="named person", interrupt_id="stale")
        assert client.post(f"/api/runs/{run_id}/review", json=body).status_code == 409
        assert client.post(f"/api/runs/{run_id}/cancel-job", json={"job_id": "someone-else"}).status_code == 400
        assert client.get(f"/api/runs/{run_id}/artifacts/born/arbitrary").status_code == 404
        assert client.get("/api/runs").json()["runs"][0]["run_id"] == run_id


@pytest.mark.skipif(sys.platform != "linux", reason="Real server process controller")
def test_controller_survives_restart_holds_ward_and_serializes_two_runs(tmp_path):
    app = app_factory(tmp_path, compiler=fixture_compiler, poll_seconds=.02)
    with TestClient(app) as client:
        first = client.post("/api/runs", json={"execution_mode": "integration_test"}).json()["run_id"]
        second = client.post("/api/runs", json={"execution_mode": "integration_test"}).json()["run_id"]
        approve(client, first)
        approve(client, second)
        until(lambda: app.state.workbench.workflow.status(first)["state"].get("jobs"))
    # No connected browser/request is needed for the restarted server to watch.
    fresh = app_factory(tmp_path, compiler=fixture_compiler, poll_seconds=.02)
    with TestClient(fresh) as client:
        until(lambda: fresh.state.workbench.workflow.status(first)["status"] == "AWAITING_TASK_REVIEW")
        gated = client.get(f"/api/runs/{first}").json()
        assert gated["review"]["task_id"] == "ward"
        assert set(gated["snapshot"]["jobs"]) == {"born", "ward"}
        assert client.get(f"/api/runs/{second}").json()["queued"]
        assert fresh.state.workbench.workflow.status(second)["state"]["jobs"] == {}
        # Even a lost acknowledgement must never approve the following gate.
        registry = fresh.state.workbench._record(first)
        registry["pending_action"] = registry["last_action"]
        fresh.state.workbench._save(registry)
        until(lambda: fresh.state.workbench._record(first)["pending_action"] is None)
        assert fresh.state.workbench.workflow.status(first)["status"] == "AWAITING_TASK_REVIEW"
        approve(client, first)
        until(lambda: fresh.state.workbench.workflow.status(first)["status"] == "AWAITING_SCIENTIFIC_REVIEW")
        assert fresh.state.workbench.workflow.status(second)["state"]["jobs"] == {}
        approve(client, first)
        until(lambda: fresh.state.workbench.workflow.status(second)["status"] == "AWAITING_TASK_REVIEW")
        assert fresh.state.workbench.workflow.status(first)["status"] == "TEST_COMPLETE"
        assert len(list((tmp_path / "jobs").glob(first + "*"))) == 3
        second_detail = client.get(f"/api/runs/{second}").json()
        response = client.post(f"/api/runs/{second}/review", json={"approved": False, "reviewer": "test_harness",
                               "interrupt_id": second_detail["review"]["interrupt_id"]})
        assert response.status_code == 200
        until(lambda: fresh.state.workbench.workflow.status(second)["status"] == "REJECTED")
        assert "assembly" not in fresh.state.workbench.workflow.status(second)["state"]["jobs"]


@pytest.mark.skipif(sys.platform != "linux", reason="Real server process controller")
def test_scientific_failure_is_visible_and_artifacts_are_bounded_to_own_run(tmp_path):
    app = app_factory(tmp_path, compiler=fixture_compiler, poll_seconds=.02)
    with TestClient(app) as client:
        run = client.post("/api/runs", json={"execution_mode": "integration_test", "cos_theta": "1/2"}).json()
        run_id = run["run_id"]
        approve(client, run_id)
        until(lambda: app.state.workbench.workflow.status(run_id)["status"] == "VALIDATION_FAILED")
        failed = client.get(f"/api/runs/{run_id}").json()
        ward = next(row for row in failed["tasks"] if row["task_id"] == "ward")
        assert ward["process_state"] == "SUCCEEDED"
        assert ward["validation_state"] == "FAILED"
        assert "ward" not in failed["results"]
        assert "assembly" not in failed["snapshot"]["jobs"]
        report = client.get(f"/api/runs/{run_id}/artifacts/ward/report").json()
        assert json.loads(report["text"])["passed"] is False
        log = tmp_path / "jobs" / ward["job_id"] / "stdout.log"
        log.write_text("x" * 100000 + "actual tail")
        tail = client.get(f"/api/runs/{run_id}/artifacts/ward/stdout").json()
        assert tail["truncated"] and len(tail["text"]) == 65536 and tail["text"].endswith("actual tail")
        private = tmp_path / "private.config"
        private.write_text("must not be served")
        path = Path(ward["report_path"])
        path.unlink(); path.symlink_to(private)
        blocked = client.get(f"/api/runs/{run_id}/artifacts/ward/report")
        assert blocked.status_code == 400


@pytest.mark.skipif(sys.platform != "linux", reason="Real server lost-ack resource test")
def test_lost_submit_ack_keeps_global_slot_and_explicit_recover_reconnects(tmp_path, monkeypatch):
    app = app_factory(tmp_path, compiler=fixture_compiler, poll_seconds=.02)
    service = app.state.workbench
    actual_submit = service.workflow.runner.submit
    lost_once = False

    def lose_ack(job_id, *args, **kwargs):
        nonlocal lost_once
        result = actual_submit(job_id, *args, **kwargs)
        if not lost_once:
            lost_once = True
            raise RuntimeError("Fixture: submit acknowledgement lost after actual launch")
        return result

    monkeypatch.setattr(service.workflow.runner, "submit", lose_ack)
    with TestClient(app) as client:
        first = client.post("/api/runs", json={"execution_mode": "integration_test", "sqrt_s_GeV": "501"}).json()["run_id"]
        second = client.post("/api/runs", json={"execution_mode": "integration_test"}).json()["run_id"]
        approve(client, first)
        approve(client, second)
        until(lambda: service._record(first).get("controller_error"))
        assert service.runner.status(first + "--born")["state"] == "RUNNING"
        assert service.workflow.status(first)["state"]["jobs"] == {}, "Lost ACK has not reached graph state"
        assert service.active_run_id == first, "A live durable attempt still owns the global slot"
        assert service.workflow.status(second)["state"]["jobs"] == {}
        response = client.post(f"/api/runs/{first}/recover", json={})
        assert response.status_code == 200, response.text
        until(lambda: service.workflow.status(first)["status"] == "AWAITING_TASK_REVIEW")
        assert service._record(first)["controller_error"] is None
        assert len(list((tmp_path / "jobs").glob(first + "--born*"))) == 1
        assert service.workflow.status(second)["state"]["jobs"] == {}
