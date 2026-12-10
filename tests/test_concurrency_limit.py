"""Measure run-local submission limits using real confined processes."""

import json
import os
import subprocess
import sys

import pytest

from hep_agent.paths import Workspace
from hep_agent.workflow import Workflow


APPROVE = {"approved": True, "reviewer": "test_harness", "note": "synthetic scheduling experiment only"}


def timed_task(root, name, delay, *, passed=True, depends_on=()):
    output = root / name
    code = (
        "import json,pathlib,sys,time,os; out=pathlib.Path(sys.argv[1]);out.mkdir();start=time.time();"
        f"time.sleep({delay});"
        f"(out/'report.json').write_text(json.dumps({{'passed':{passed!r},"
        "'scope':'real process with artificial timing; no HEP claim',"
        "'started_at':start,'finished_at':time.time(),'cpu_ids':sorted(os.sched_getaffinity(0)) if hasattr(os,'sched_getaffinity') else [0]}))"
    )
    cpus = [min(os.sched_getaffinity(0))] if hasattr(os, "sched_getaffinity") else [0]
    return {"task_id": name, "argv": [sys.executable, "-c", code, str(output)], "cwd": str(root),
            "output_dir": str(output), "report_path": str(output / "report.json"),
            "depends_on": list(depends_on), "cpu_ids": cpus, "timeout_seconds": 15}


def peak_processes(reports):
    events = sorted((report[key], change) for report in reports.values()
                    for key, change in [("started_at", 1), ("finished_at", -1)])
    active = peak = 0
    for _, change in events:
        active += change
        peak = max(peak, active)
    return peak


def test_default_and_limited_real_process_peak_with_new_cli_resume(tmp_path):
    cases = {}
    for name, limit in [("default", None), ("limited", 2)]:
        root = tmp_path / name
        workflow = Workflow(root)
        spec = {"execution_mode": "integration_test"}
        if limit is not None:
            spec["max_concurrent_tasks"] = limit
        plan = [timed_task(root, "a", 2), timed_task(root, "b", 5), timed_task(root, "c", 2)]
        workflow.start(name, spec, plan)
        initial = workflow.resume(name, APPROVE)
        assert set(initial["state"]["jobs"]) == ({"a", "b", "c"} if limit is None else {"a", "b"})
        if limit is not None:
            assert workflow.watch(name, timeout_seconds=0)["watch_timed_out"] is True
            # A different controller process fills later slots from persisted state.
            result = subprocess.run([sys.executable, "-m", "hep_agent.cli", "--root", str(root),
                                     "watch", name, "--timeout", "20", "--poll-interval", ".02"],
                                    cwd=root, env=Workspace(root).environment(), capture_output=True,
                                    text=True, timeout=25)
            assert result.returncode == 0, result.stdout + result.stderr
            assert json.loads(result.stdout)["status"] == "AWAITING_SCIENTIFIC_REVIEW"
            finished = workflow.status(name)
        else:
            finished = workflow.watch(name, timeout_seconds=20, poll_interval=.02)
        assert finished["status"] == "AWAITING_SCIENTIFIC_REVIEW"
        reports = finished["state"]["reports"]
        assert len(list((root / "jobs").iterdir())) == 3
        assert peak_processes(reports) == (3 if limit is None else 2)
        assert all(report["cpu_ids"] == plan[0]["cpu_ids"] for report in reports.values())
        cases[name] = {"max_concurrent_tasks": limit, "peak_processes": peak_processes(reports),
                       "reports": reports, "jobs": finished["state"]["jobs"]}
    limited = cases["limited"]["reports"]
    assert limited["c"]["started_at"] >= limited["a"]["finished_at"]
    assert limited["c"]["started_at"] < limited["b"]["finished_at"]
    (tmp_path / "concurrency_evidence.json").write_text(json.dumps({
        "passed": True, "scope": "Single-run process count, not a physical-core or cross-run budget",
        "cases": cases,
    }, indent=2))


def test_failed_report_releases_limited_slot_for_independent_chain(tmp_path):
    workflow = Workflow(tmp_path)
    workflow.start("limited_failure", {"execution_mode": "integration_test", "max_concurrent_tasks": 1,
                                        "failure_policy": "continue_independent"}, [
        timed_task(tmp_path, "bad", 1, passed=False),
        timed_task(tmp_path, "bad_child", .05, depends_on=["bad"]),
        timed_task(tmp_path, "good", .05),
        timed_task(tmp_path, "good_child", .05, depends_on=["good"]),
    ])
    initial = workflow.resume("limited_failure", APPROVE)
    assert set(initial["state"]["jobs"]) == {"bad"}
    finished = workflow.watch("limited_failure", timeout_seconds=10, poll_interval=.02)
    state = finished["state"]
    assert finished["status"] == "PARTIAL_FAILED"
    assert set(state["jobs"]) == {"bad", "good", "good_child"}
    assert state["blocked_tasks"] == ["bad_child"]
    assert not (tmp_path / "bad_child").exists()
    assert state["reports"]["good_child"]["passed"] is True
    assert peak_processes(state["reports"]) == 1
    assert "scientific_review" not in state and finished["interrupts"] == []
