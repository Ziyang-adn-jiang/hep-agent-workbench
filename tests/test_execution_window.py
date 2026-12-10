import json
import os
import sys
import time
from datetime import datetime, timezone

import pytest

from hep_agent.execution_window import ExecutionWindowClosed, require_open_window, remaining_seconds
from hep_agent.paths import atomic_json
from hep_agent.runner import JobRunner


def set_window(root, deadline, status="ACTIVE"):
    (root / "runtime").mkdir(exist_ok=True)
    record = {"id": "deadline-test", "status": status,
              "deadline": datetime.fromtimestamp(deadline, timezone.utc).isoformat()}
    atomic_json(root / "runtime/execution_window.json", record)
    return record


def test_absolute_cutoff_and_explicit_close(tmp_path):
    assert require_open_window(tmp_path) is None
    set_window(tmp_path, 120)
    window = require_open_window(tmp_path, now=100)
    assert remaining_seconds(window, now=100) == 20
    for moment in [120, 121]:
        with pytest.raises(ExecutionWindowClosed):
            require_open_window(tmp_path, now=moment)
    set_window(tmp_path, 120, "CLOSED")
    with pytest.raises(ExecutionWindowClosed):
        require_open_window(tmp_path, now=100)


def test_expired_window_prevents_new_process_but_allows_reconnection(tmp_path, monkeypatch):
    monkeypatch.setattr(os, "sched_getaffinity", lambda _: {0}, raising=False)
    monkeypatch.setattr("hep_agent.runner.subprocess.Popen", lambda *a, **k: pytest.fail("Must not launch"))
    set_window(tmp_path, time.time() - 1)
    runner = JobRunner(tmp_path)
    with pytest.raises(ExecutionWindowClosed):
        runner.submit("new", ["true"], tmp_path, cpu_ids=[0])
    assert not (tmp_path / "jobs/new/spec.json").exists()
    job = tmp_path / "jobs/done"
    job.mkdir()
    atomic_json(job / "spec.json", {"job_id": "done", "argv": ["true"], "cwd": str(tmp_path),
                                   "env": {}, "timeout_seconds": 120, "cpu_ids": [0],
                                   "execution_window": {"id": "older", "deadline": "2000-01-01T00:00:00Z"}})
    atomic_json(job / "result.json", {"job_id": "done", "state": "SUCCEEDED", "exit_code": 0})
    assert runner.submit("done", ["true"], tmp_path, cpu_ids=[0])["state"] == "SUCCEEDED"


def test_deadline_stops_only_its_owned_job_and_keeps_checkpoint(tmp_path):
    set_window(tmp_path, time.time() + 2)
    runner = JobRunner(tmp_path)
    command = [sys.executable, "-c", "from pathlib import Path; import time; Path('checkpoint').write_text('saved'); time.sleep(30)"]
    runner.submit("window", command, tmp_path, timeout_seconds=60)
    result = runner.wait("window", 12)
    assert result["state"] == "CANCELLED", result
    assert result["error"] == "Experiment window ended"
    assert result["process_cleanup"]["remaining_live_pids"] == []
    assert (tmp_path / "checkpoint").read_text() == "saved"
    assert json.loads((tmp_path / "jobs/window/spec.json").read_text())["execution_window"]["id"] == "deadline-test"


def test_queued_job_cannot_gain_time_from_a_later_window(tmp_path):
    set_window(tmp_path, time.time() + 100)
    job = tmp_path / "jobs/old"
    job.mkdir(parents=True)
    cpus = [min(os.sched_getaffinity(0))] if hasattr(os, "sched_getaffinity") else [0]
    atomic_json(job / "spec.json", {"job_id": "old", "argv": [sys.executable, "-c", "from pathlib import Path; Path('wrong').touch()"],
        "cwd": str(tmp_path), "env": {}, "timeout_seconds": 60, "cpu_ids": cpus,
        "execution_window": {"id": "old", "deadline": "2000-01-01T00:00:00Z"}})
    import subprocess
    result = subprocess.run([sys.executable, "-m", "hep_agent.worker", "--root", str(tmp_path), "--job", "old"],
                            env=JobRunner(tmp_path).workspace.environment(), capture_output=True, timeout=10)
    assert result.returncode == 1
    record = json.loads((job / "result.json").read_text())
    assert record["state"] == "FAILED" and "original experiment window" in record["error"]
    assert "child_pid" not in record and not (tmp_path / "wrong").exists()
