import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from hep_agent.paths import Workspace
from hep_agent.runner import JobRunner


@pytest.mark.skipif(sys.platform != "linux", reason="Server Linux confinement test")
def test_repeat_submit_does_not_duplicate_and_survives_new_runner(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    command = [sys.executable, "-c", "from pathlib import Path; import time; p=Path('count'); p.write_text(str(int(p.read_text())+1) if p.exists() else '1'); time.sleep(.4)"]
    runner = JobRunner(root)
    runner.submit("once", command, root)
    runner.submit("once", command, root)
    result = JobRunner(root).wait("once", 10)
    assert result["state"] == "SUCCEEDED", result
    assert (root / "count").read_text() == "1"
    assert runner.submit("once", command, root)["state"] == "SUCCEEDED"
    assert (root / "count").read_text() == "1"
    with pytest.raises(ValueError, match="different inputs"):
        runner.submit("once", [sys.executable, "-c", "print('changed')"], root)


@pytest.mark.skipif(sys.platform != "linux", reason="Server Linux confinement test")
def test_external_and_symlink_writes_and_metadata_are_denied(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    outside = tmp_path / "outside.txt"
    outside.write_text("untouched")
    original_mode = outside.stat().st_mode
    (root / "escape").symlink_to(outside)
    code = """from pathlib import Path
import os,json
blocked=[]
for name,action in [('absolute',lambda:Path(OUTSIDE).write_text('bad')),('symlink',lambda:Path('escape').write_text('bad')),('metadata',lambda:os.chmod(OUTSIDE,0o777)),('unlink',lambda:Path(OUTSIDE).unlink())]:
 try: action()
 except PermissionError: blocked.append(name)
Path('guard_result.json').write_text(json.dumps(blocked))
assert len(blocked)==4,blocked
""".replace("OUTSIDE", repr(str(outside)))
    runner = JobRunner(root)
    runner.submit("guard", [sys.executable, "-c", code], root)
    result = runner.wait("guard", 10)
    assert result["state"] == "SUCCEEDED", result
    assert outside.read_text() == "untouched"
    assert outside.stat().st_mode == original_mode
    assert len(json.loads((root / "guard_result.json").read_text())) == 4


@pytest.mark.skipif(sys.platform != "linux", reason="Server Linux confinement test")
def test_nonzero_exit_and_timeout_do_not_become_success(tmp_path):
    runner = JobRunner(tmp_path)
    runner.submit("bad", [sys.executable, "-c", "raise SystemExit(7)"], tmp_path)
    assert runner.wait("bad", 10)["exit_code"] == 7
    runner.submit("slow", [sys.executable, "-c", "import time;time.sleep(20)"], tmp_path, timeout_seconds=1)
    result = runner.wait("slow", 10)
    assert result["state"] == "FAILED"
    assert result["exit_code"] == 124


def test_write_paths_and_secret_recording_are_rejected(tmp_path):
    runner = JobRunner(tmp_path)
    with pytest.raises(ValueError):
        runner.workspace.writable("../bad")
    with pytest.raises(ValueError):
        runner.submit("secret", ["true"], tmp_path, env={"OPENAI_API_KEY": "not-a-real-key"})


def _is_live(pid):
    try:
        stat = Path(f"/proc/{pid}/stat").read_text()
        return stat[stat.rfind(")") + 2:].split()[0] not in {"Z", "X"}
    except FileNotFoundError:
        return False


@pytest.mark.skipif(sys.platform != "linux", reason="Server Linux process-group test")
@pytest.mark.parametrize("parent_exits", [False, True])
def test_background_children_are_cleaned_without_killing_other_groups(tmp_path, parent_exits):
    child = """import os,signal,time
from pathlib import Path
signal.signal(signal.SIGTERM,signal.SIG_IGN)
Path('background.pid').write_text(str(os.getpid()))
time.sleep(30)
"""
    command = f"""import subprocess,sys,time
from pathlib import Path
subprocess.Popen([sys.executable,'-c',{child!r}])
while not Path('background.pid').exists(): time.sleep(.02)
{'pass' if parent_exits else 'time.sleep(30)'}
"""
    unrelated = subprocess.Popen([sys.executable, "-c", "import time;time.sleep(30)"], start_new_session=True)
    try:
        runner = JobRunner(tmp_path)
        runner.submit("background", [sys.executable, "-c", command], tmp_path, timeout_seconds=2)
        result = runner.wait("background", 12)
        assert result["state"] == "FAILED", result
        assert result["exit_code"] == (125 if parent_exits else 124), result
        assert result["process_cleanup"]["remaining_live_pids"] == []
        assert not _is_live(int((tmp_path / "background.pid").read_text()))
        assert unrelated.poll() is None, "Cleanup must not signal unrelated process groups"
    finally:
        unrelated.terminate()
        unrelated.wait(timeout=5)


@pytest.mark.skipif(sys.platform != "linux", reason="Server Linux launcher test")
def test_worker_failure_before_first_status_is_failed_not_queued(tmp_path, monkeypatch):
    from hep_agent import runner as runner_module
    original_popen = subprocess.Popen

    def fail_startup(argv, **kwargs):
        return original_popen([sys.executable, "-c", "raise SystemExit(42)"], **kwargs)

    monkeypatch.setattr(runner_module.subprocess, "Popen", fail_startup)
    runner = JobRunner(tmp_path)
    command = [sys.executable, "-c", "raise AssertionError('must not execute')"]
    runner.submit("startup_failure", command, tmp_path)
    result = runner.wait("startup_failure", 5)
    assert result["state"] == "FAILED", result
    assert "first status" in result["error"] or "process identity" in result["error"]
    assert (tmp_path / "jobs/startup_failure/launcher.json").is_file()
    assert not (tmp_path / "jobs/startup_failure/status.json").exists()
    # The same ID reconnects to the failed attempt; it must not launch it again.
    monkeypatch.setattr(runner_module.subprocess, "Popen", lambda *a, **kw: pytest.fail("Duplicate launch"))
    assert runner.submit("startup_failure", command, tmp_path)["state"] == "FAILED"


@pytest.mark.skipif(sys.platform != "linux", reason="Server Linux CLI integration test")
def test_job_status_cli_exit_code_reflects_failed_state(tmp_path):
    runner = JobRunner(tmp_path)
    runner.submit("cli_failed", [sys.executable, "-c", "raise SystemExit(7)"], tmp_path)
    assert runner.wait("cli_failed", 10)["state"] == "FAILED"
    query = subprocess.run([sys.executable, "-m", "hep_agent.cli", "--root", str(tmp_path),
                            "job-status", "cli_failed"], capture_output=True, text=True,
                           env=runner.workspace.environment(), timeout=10)
    assert query.returncode == 1, query.stdout + query.stderr
    assert json.loads(query.stdout)["state"] == "FAILED"
