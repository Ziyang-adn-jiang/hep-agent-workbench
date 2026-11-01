"""Real small jobs exercising explicitly selected human review checkpoints."""

import json
from pathlib import Path
import subprocess
import sys

import pytest

from hep_agent.paths import Workspace
from hep_agent.workflow import Workflow


pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="Real server worker and process restart")
APPROVE = {"approved": True, "reviewer": "test_harness", "note": "integration fixture, not a physical approval"}


def review_task(root, name, *, requires_review=False, depends_on=None):
    output = root / name
    code = (
        "import pathlib,json,sys; out=pathlib.Path(sys.argv[1]);out.mkdir(); "
        "(out/'report.json').write_text(json.dumps({'passed':True,'scope':'review-control fixture, not a Ward test',"
        "'checks':[{'name':'fixture_completed','passed':True}]}))"
    )
    return {"task_id": name, "argv": [sys.executable, "-c", code, str(output)], "cwd": str(root),
            "output_dir": str(output), "report_path": str(output / "report.json"), "timeout_seconds": 10,
            "requires_review": requires_review, "depends_on": depends_on or []}


@pytest.mark.parametrize("approved", [True, False])
def test_selected_task_review_survives_restart_and_controls_downstream(tmp_path, approved):
    workflow = Workflow(tmp_path)
    workflow.start("task_gate", {"execution_mode": "integration_test", "failure_policy": "continue_independent"}, [
        review_task(tmp_path, "gate", requires_review=True),
        review_task(tmp_path, "after", depends_on=["gate"]),
    ])
    workflow.resume("task_gate", APPROVE)
    waiting = workflow.watch("task_gate", timeout_seconds=10, poll_interval=.02)
    assert waiting["status"] == "AWAITING_TASK_REVIEW"
    assert waiting["state"]["reports"]["gate"]["passed"] is True
    assert set(waiting["state"]["jobs"]) == {"gate"}
    assert waiting["state"]["task_reviews"] == {}
    assert not (tmp_path / "after").exists()

    base = [sys.executable, "-m", "hep_agent.cli", "--root", str(tmp_path)]
    env = Workspace(tmp_path).environment()
    new_process = subprocess.run(base + ["watch", "task_gate", "--timeout", ".1"],
                                 cwd=tmp_path, env=env, capture_output=True, text=True, timeout=10)
    assert new_process.returncode == 0, new_process.stderr
    resumed = json.loads(new_process.stdout)
    assert resumed["status"] == "AWAITING_TASK_REVIEW"
    assert resumed["pending_task"] == {"task_id": "gate", "attempt": 1}
    assert set(resumed["jobs"]) == {"gate"}

    decision = subprocess.run(base + ["review", "task_gate", "--approve" if approved else "--reject",
                                     "--reviewer", "test_harness", "--note", "synthetic integration decision only"],
                              cwd=tmp_path, env=env, capture_output=True, text=True, timeout=10)
    assert decision.returncode == 0, decision.stdout + decision.stderr
    result = workflow.watch("task_gate", timeout_seconds=10, poll_interval=.02)
    record = result["state"]["task_reviews"]["gate"]
    assert record["approved"] is approved
    assert record["reviewer"] == "test_harness" and record["synthetic"] is True
    assert record["attempt"] == 1 and record["job_id"] == "task_gate--gate"
    assert record["report_path"] == str(tmp_path / "gate/report.json")
    assert "scientific_review" not in result["state"]
    if approved:
        assert result["status"] == "AWAITING_SCIENTIFIC_REVIEW"
        assert set(result["state"]["jobs"]) == {"gate", "after"}
        assert result["state"]["reports"]["after"]["passed"] is True
    else:
        assert result["status"] == "REJECTED"  # Human rejection overrides continue_independent.
        assert set(result["state"]["jobs"]) == {"gate"}
        assert not (tmp_path / "after").exists()
    (tmp_path / "task_review_evidence.json").write_text(json.dumps({
        "approved": approved, "waiting_status": waiting["status"], "restart_status": resumed["status"],
        "final_status": result["status"], "jobs": result["state"]["jobs"], "review": record,
        "synthetic_fixture_only": True,
    }, indent=2))
