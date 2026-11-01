"""Bounded controller progress with real jobs and deliberately late submit ACKs."""

import json
import os
import sqlite3
import sys

import pytest
from langgraph.errors import GraphRecursionError

from hep_agent.runner import JobRunner
from hep_agent.workflow import Workflow


pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="Real server workers")
APPROVE = {"approved": True, "reviewer": "test_harness", "note": "synthetic controller-scale test"}


class LateAckRunner(JobRunner):
    def submit(self, *args, **kwargs):
        super().submit(*args, **kwargs)
        return self.wait(args[0], timeout_seconds=15)


def tiny_tasks(root, count):
    code = (
        "import json,pathlib,sys; out=pathlib.Path(sys.argv[1]);out.mkdir();"
        "(out/'report.json').write_text(json.dumps({'passed':True,'scope':'controller fixture; no physics claim'}))"
    )
    cpu = 100 if 100 in os.sched_getaffinity(0) else min(os.sched_getaffinity(0))
    return [{"task_id": f"tiny_{index:03d}", "argv": [sys.executable, "-c", code, str(root / f"tiny_{index:03d}")],
             "cwd": str(root), "output_dir": str(root / f"tiny_{index:03d}"),
             "report_path": str(root / f"tiny_{index:03d}/report.json"), "cpu_ids": [cpu], "timeout_seconds": 10}
            for index in range(count)]


def test_real_64_late_ack_jobs_yield_then_watch_reaches_human_gate(tmp_path):
    runner = LateAckRunner(tmp_path)
    workflow = Workflow(tmp_path, runner)
    workflow.start("large", {"execution_mode": "integration_test", "max_concurrent_tasks": 1}, tiny_tasks(tmp_path, 64))
    yielded = workflow.resume("large", APPROVE)
    assert yielded["machine_pending_reason"] == "ready_checkpoint"
    assert not yielded["interrupts"] and not yielded["node_errors"]
    assert 0 < len(yielded["state"]["reports"]) < 64

    with sqlite3.connect(tmp_path / "state/workflow.sqlite") as connection:
        checkpoints = connection.execute("select count(*) from checkpoints").fetchone()[0]
    for _ in range(2):
        paused = workflow.watch("large", timeout_seconds=0)
        assert paused["watch_timed_out"] is True
        assert paused["state"] == yielded["state"]
    with sqlite3.connect(tmp_path / "state/workflow.sqlite") as connection:
        assert connection.execute("select count(*) from checkpoints").fetchone()[0] == checkpoints

    final = Workflow(tmp_path, LateAckRunner(tmp_path)).watch("large", timeout_seconds=60, poll_interval=.02)
    assert final["status"] == "AWAITING_SCIENTIFIC_REVIEW"
    assert final["machine_pending_reason"] is None
    assert len(final["state"]["reports"]) == 64
    assert len(list((tmp_path / "jobs").iterdir())) == 64
    assert all(runner.status(job_id)["state"] == "SUCCEEDED" for job_id in final["state"]["jobs"].values())
    assert "scientific_review" not in final["state"]
    (tmp_path / "controller_yield_evidence.json").write_text(json.dumps({
        "passed": True, "yielded_job_count": len(yielded["state"]["jobs"]),
        "yielded_report_count": len(yielded["state"]["reports"]), "final_report_count": 64,
        "final_status": final["status"], "duplicate_job_count": 0,
        "scope": "Real workers with delayed ACK timing; no scientific approval",
    }, indent=2))


def test_graph_loop_without_verified_progress_still_raises(tmp_path):
    class LoopingWorkflow(Workflow):
        @staticmethod
        def _after_wait(state):
            return "await_jobs"  # Intentional test defect: never validates its result.

    workflow = LoopingWorkflow(tmp_path, LateAckRunner(tmp_path))
    workflow.start("bad_loop", {"execution_mode": "integration_test", "max_concurrent_tasks": 1}, tiny_tasks(tmp_path, 1))
    with pytest.raises(GraphRecursionError):
        workflow.resume("bad_loop", APPROVE)
    assert workflow.status("bad_loop")["state"]["reports"] == {}
