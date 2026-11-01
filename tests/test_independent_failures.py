"""Real small-process DAGs, not scientific or LLM validation."""

import json
from pathlib import Path
import sys

import pytest

from hep_agent.runner import JobRunner
from hep_agent.workflow import Workflow


pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="Real confined server processes")
APPROVE = {"approved": True, "reviewer": "test_harness", "note": "synthetic DAG policy acceptance only"}


def branch_plan(root, bad_kind):
    plan = []
    for name, deps in [("bad", []), ("bad_child", ["bad"]), ("bad_grandchild", ["bad_child"]),
                       ("good", []), ("good_child", ["good"])]:
        output = root / name
        delay = 1.1 if name == "bad" and bad_kind == "timeout" else .4 if name == "good" else .02
        report = {"passed": not (name == "bad" and bad_kind == "report"), "scope": "branch-control fixture"}
        code = ("import pathlib,sys,time,json; out=pathlib.Path(sys.argv[1]);out.mkdir(); "
                f"time.sleep({delay}); " +
                ("" if name == "bad" and bad_kind == "missing_report" else
                 f"(out/'report.json').write_text({json.dumps(report)!r}); ") +
                f"raise SystemExit({7 if name == 'bad' and bad_kind == 'process' else 0})")
        plan.append({"task_id": name, "argv": [sys.executable, "-c", code, str(output)], "cwd": str(root),
                     "output_dir": str(output), "report_path": str(output / "report.json"), "depends_on": deps,
                     "timeout_seconds": 1 if name == "bad" and bad_kind == "timeout" else 10})
    return plan


@pytest.mark.parametrize("policy", ["stop", "continue_independent"])
@pytest.mark.parametrize("bad_kind", ["process", "report", "missing_report"])
def test_real_independent_branch_policy(tmp_path, policy, bad_kind):
    spec = {"execution_mode": "integration_test", "scope": "synthetic process DAG; no HEP claim"}
    if policy != "stop":  # Verify the original behavior remains the default.
        spec["failure_policy"] = policy
    workflow = Workflow(tmp_path)
    workflow.start("branches", spec, branch_plan(tmp_path, bad_kind))
    workflow.resume("branches", APPROVE)
    result = workflow.watch("branches", timeout_seconds=10, poll_interval=.02)
    jobs = result["state"]["jobs"]
    assert "bad_child" not in jobs and "bad_grandchild" not in jobs
    assert not (tmp_path / "bad_child").exists() and not (tmp_path / "bad_grandchild").exists()
    assert result["interrupts"] == [] and "scientific_review" not in result["state"]
    assert len(result["state"]["failures"]) == 1
    passed_reports = {name for name, report in result["state"]["reports"].items() if report["passed"]}
    if policy == "continue_independent":
        assert result["status"] == "PARTIAL_FAILED", result
        assert passed_reports == {"good", "good_child"}
        assert set(result["state"]["blocked_tasks"]) == {"bad_child", "bad_grandchild"}
        assert JobRunner(tmp_path).status(jobs["good_child"])["state"] == "SUCCEEDED"
    else:
        assert result["status"] == ("FAILED" if bad_kind == "process" else "VALIDATION_FAILED")
        assert "good_child" not in jobs
        # Default stop does not cancel an already launched independent root.
        assert JobRunner(tmp_path).wait(jobs["good"], 10)["state"] == "SUCCEEDED"
    (tmp_path / "policy_evidence.json").write_text(json.dumps({
        "policy": policy, "failure_kind": bad_kind, "status": result["status"],
        "submitted_tasks": list(jobs), "passed_reports": sorted(passed_reports),
        "blocked_tasks": result["state"].get("blocked_tasks", []), "scientific_review_reached": False,
    }, indent=2))


def test_partial_failed_timeout_can_retry_without_rerunning_good_chain(tmp_path):
    workflow = Workflow(tmp_path)
    plan = branch_plan(tmp_path, "timeout")
    workflow.start("partial_retry", {"execution_mode": "integration_test", "failure_policy": "continue_independent"}, plan)
    workflow.resume("partial_retry", APPROVE)
    partial = workflow.watch("partial_retry", timeout_seconds=10, poll_interval=.02)
    assert partial["status"] == "PARTIAL_FAILED"
    old_good_job = partial["state"]["jobs"]["good_child"]
    old_mtime = (tmp_path / "good_child/report.json").stat().st_mtime_ns
    workflow.retry_task("partial_retry", "bad", timeout_seconds=3)
    result = workflow.watch("partial_retry", timeout_seconds=10, poll_interval=.02)
    assert result["status"] == "AWAITING_SCIENTIFIC_REVIEW"
    assert result["state"]["jobs"]["good_child"] == old_good_job
    assert (tmp_path / "good_child/report.json").stat().st_mtime_ns == old_mtime
    assert result["state"]["attempts"]["good"] == result["state"]["attempts"]["good_child"] == 1
    assert result["state"]["attempts"]["bad"] == 2
    assert result["state"]["failures"] == [] and result["state"]["blocked_tasks"] == []
    assert all(report["passed"] for report in result["state"]["reports"].values())
    assert "scientific_review" not in result["state"]  # Still awaits a human decision.
