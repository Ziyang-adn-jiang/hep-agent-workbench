"""Inspect real confined Python failures; these are not HEP validation tests."""

import json
import sys
from pathlib import Path

import pytest

from hep_agent.inspection import inspect_run
from hep_agent.workflow import Workflow


pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="Real server worker/confinement integration")
APPROVE = {"approved": True, "reviewer": "test_harness", "note": "inspection integration fixture only"}


def report_task(root, name, passed, depends_on=None):
    output = root / name
    report = {"passed": passed, "scope": "inspection fixture; no physics claim",
              "checks": [{"name": "fixture_difference", "passed": passed,
                          "evidence": {"nested": "DO_NOT_EXPORT_NESTED_PAYLOAD" * 2000}}]}
    stdout = ("STDOUT_HEAD_MUST_BE_TRUNCATED" + "x" * 4500 + "STDOUT_TAIL: quoted red herring: program not found") if not passed else "SUCCESS_LOG_MUST_BE_OMITTED"
    code = ("from pathlib import Path; import sys; "
            f"Path({str(output)!r}).mkdir(); Path({str(output / 'report.json')!r}).write_text({json.dumps(report)!r}); "
            f"print({stdout!r}); print('STDERR_TAIL: fixture difference',file=sys.stderr)")
    return {"task_id": name, "argv": [sys.executable, "-c", code], "cwd": str(root),
            "output_dir": str(output), "report_path": str(output / "report.json"),
            "depends_on": depends_on or [], "timeout_seconds": 15}


def test_inspection_keeps_real_failed_report_and_log_tail_without_false_diagnosis(tmp_path):
    workflow = Workflow(tmp_path)
    workflow.start("inspect_bad_report", {"execution_mode": "integration_test"}, [
        report_task(tmp_path, "good", True), report_task(tmp_path, "bad", False, ["good"]),
    ])
    workflow.resume("inspect_bad_report", APPROVE)
    assert workflow.watch("inspect_bad_report", timeout_seconds=15, poll_interval=.05)["status"] == "VALIDATION_FAILED"
    before = workflow.status("inspect_bad_report")
    packet = inspect_run(tmp_path, "inspect_bad_report")
    good, bad = packet["tasks"]
    assert good["validation_state"] == "PASSED"
    assert "logs" not in good
    assert bad["process_state"] == "SUCCEEDED" and bad["exit_code"] == 0
    assert bad["validation_state"] == "FAILED"
    assert bad["report"]["checks"] == [{"name": "fixture_difference", "passed": False}]
    assert bad["report"]["failed_check_count"] == 1
    assert bad["logs"]["stdout"]["truncated"] is True
    assert "STDOUT_TAIL" in bad["logs"]["stdout"]["text"]
    assert "STDERR_TAIL" in bad["logs"]["stderr"]["text"]
    assert len(bad["logs"]["stdout"]["text"]) <= 2000
    assert [item["candidate"] for item in packet["next_steps"]] == ["investigate_validation"]
    serialized = json.dumps(packet)
    assert "DO_NOT_EXPORT_NESTED_PAYLOAD" not in serialized
    assert "SUCCESS_LOG_MUST_BE_OMITTED" not in serialized
    assert "STDOUT_HEAD_MUST_BE_TRUNCATED" not in serialized
    assert len(serialized) < 16000
    assert workflow.status("inspect_bad_report") == before


def test_inspection_exposes_actual_worker_error_instead_of_inventing_a_cause(tmp_path):
    workflow = Workflow(tmp_path)
    missing = tmp_path / "actual_missing_executable"
    workflow.start("inspect_worker_error", {"execution_mode": "integration_test"}, [{
        "task_id": "launch", "argv": [str(missing)], "cwd": str(tmp_path),
        "report_path": str(tmp_path / "report.json"), "timeout_seconds": 10,
    }])
    workflow.resume("inspect_worker_error", APPROVE)
    assert workflow.watch("inspect_worker_error", timeout_seconds=10, poll_interval=.05)["status"] == "FAILED"
    packet = inspect_run(tmp_path, "inspect_worker_error")
    row = packet["tasks"][0]
    assert row["process_state"] == "FAILED" and row["exit_code"] is None
    assert row["executor_error"].startswith("FileNotFoundError:")
    assert "FileNotFoundError" in row["logs"]["worker_error"]["text"]
    assert str(missing) in row["logs"]["worker_error"]["text"]
    assert packet["next_steps"][0]["candidate"] == "inspect_execution_error"
    assert packet["live_model_invoked"] is False
    assert row["attempt"] == 1
