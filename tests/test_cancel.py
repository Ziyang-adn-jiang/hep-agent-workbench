"""Real process cancellation: request delivery is distinct from confirmed stop."""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from hep_agent.paths import atomic_json
from hep_agent.runner import JobRunner


pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="Real server worker and process-group checks")


def _live(pid):
    try:
        stat = Path(f"/proc/{pid}/stat").read_text()
        return stat[stat.rfind(")") + 2:].split()[0] not in {"Z", "X"}
    except FileNotFoundError:
        return False


def test_cli_cancel_cleans_owned_descendants_and_is_idempotent(tmp_path):
    child = """import os,signal,time
from pathlib import Path
signal.signal(signal.SIGTERM, signal.SIG_IGN)
Path('background.pid').write_text(str(os.getpid()))
time.sleep(60)
"""
    command = f"""import os,subprocess,sys,time
from pathlib import Path
Path('foreground.pid').write_text(str(os.getpid()))
subprocess.Popen([sys.executable, '-c', {child!r}])
time.sleep(60)
"""
    unrelated = subprocess.Popen([sys.executable, "-c", "import time;time.sleep(60)"], start_new_session=True)
    runner = JobRunner(tmp_path)
    try:
        runner.submit("cancel_running", [sys.executable, "-c", command], tmp_path, timeout_seconds=60)
        deadline = time.monotonic() + 10
        while not (tmp_path / "background.pid").exists() and time.monotonic() < deadline:
            time.sleep(.02)
        assert (tmp_path / "background.pid").exists(), runner.status("cancel_running")
        before_cancel = time.monotonic()
        cli = subprocess.run([sys.executable, "-m", "hep_agent.cli", "--root", str(tmp_path),
                              "cancel-job", "cancel_running"], capture_output=True, text=True,
                             env=runner.workspace.environment(), timeout=10)
        assert cli.returncode == 0, cli.stdout + cli.stderr
        response = json.loads(cli.stdout)
        assert response["cancel_requested"] is True
        assert response["state"] in {"RUNNING", "CANCELLED"}
        request_path = tmp_path / "jobs/cancel_running/cancel.request.json"
        original_request = request_path.read_bytes()
        assert response["cancel_request"]["job_id"] == "cancel_running"
        assert runner.cancel("cancel_running")["cancel_requested"] is True
        result = runner.wait("cancel_running", 10)
        assert result["state"] == "CANCELLED", result
        assert result["exit_code"] == 130
        assert result["command_exit_code"] != 0
        assert result["process_cleanup"]["remaining_live_pids"] == []
        for name in ["foreground.pid", "background.pid"]:
            pid = int((tmp_path / name).read_text())
            assert pid in result["process_cleanup"]["initial_live_pids"]
            assert not _live(pid)
        assert unrelated.poll() is None, "Cancel must not signal another session"
        assert time.monotonic() - before_cancel < 15, "Cancellation must not wait for the 60-second timeout"
        result_path = tmp_path / "jobs/cancel_running/result.json"
        original_result = result_path.read_bytes()
        assert runner.cancel("cancel_running")["state"] == "CANCELLED"
        assert result_path.read_bytes() == original_result
        assert request_path.read_bytes() == original_request
    finally:
        if (tmp_path / "jobs/cancel_running/spec.json").exists():
            runner.cancel("cancel_running")
            runner.wait("cancel_running", 10)
        unrelated.terminate()
        unrelated.wait(timeout=5)


def test_completed_job_wins_and_queued_cancel_prevents_command_launch(tmp_path):
    runner = JobRunner(tmp_path)
    command = [sys.executable, "-c", "from pathlib import Path; p=Path('count'); p.write_text(str(int(p.read_text())+1) if p.exists() else '1')"]
    runner.submit("already_done", command, tmp_path)
    assert runner.wait("already_done", 10)["state"] == "SUCCEEDED"
    result_path = tmp_path / "jobs/already_done/result.json"
    original_result = result_path.read_bytes()
    for _ in range(2):
        response = runner.cancel("already_done")
        assert response["state"] == "SUCCEEDED"
        assert response["cancel_requested"] is False
        assert response["cancel_request"] is None
    assert result_path.read_bytes() == original_result
    assert not (tmp_path / "jobs/already_done/cancel.request.json").exists()
    assert runner.submit("already_done", command, tmp_path)["state"] == "SUCCEEDED"
    assert (tmp_path / "count").read_text() == "1"

    # A persisted QUEUED spec models cancellation before the launcher runs.
    queued_dir = runner.workspace.directory("jobs/cancel_queued")
    queued_command = [sys.executable, "-c", "from pathlib import Path; Path('must_not_run').touch()"]
    cpus = [min(os.sched_getaffinity(0))]
    atomic_json(queued_dir / "spec.json", {"job_id": "cancel_queued", "argv": queued_command,
                "cwd": str(tmp_path), "env": {}, "timeout_seconds": 60, "cpu_ids": cpus})
    assert runner.cancel("cancel_queued")["state"] == "QUEUED"
    runner.submit("cancel_queued", queued_command, tmp_path, timeout_seconds=60, cpu_ids=cpus)
    queued_result = runner.wait("cancel_queued", 10)
    assert queued_result["state"] == "CANCELLED", queued_result
    assert "child_pid" not in queued_result
    assert not (tmp_path / "must_not_run").exists()

    with pytest.raises(FileNotFoundError):
        runner.cancel("unknown")
    assert not (tmp_path / "jobs/unknown").exists()
    with pytest.raises(ValueError):
        runner.cancel("../outside")
