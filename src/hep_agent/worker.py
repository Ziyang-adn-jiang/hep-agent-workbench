"""Detached, single-core job worker with real exit status and write confinement."""
from __future__ import annotations

import argparse
import fcntl
import os
import signal
import subprocess
import time
import traceback
from pathlib import Path

from .confinement import restrict_writes
from .paths import Workspace, atomic_json, identifier, read_json
from .execution_window import ExecutionWindowClosed, deadline_timestamp, require_open_window
from .runner import _process_identity


def _child_exited_without_reaping(process: subprocess.Popen) -> bool:
    if hasattr(os, "waitid") and hasattr(os, "WNOWAIT"):
        try:
            return bool(os.waitid(os.P_PID, process.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT))
        except (NotImplementedError, OSError):
            pass
    return process.poll() is not None


def _wait_without_reaping(process: subprocess.Popen, timeout: float, cancel_request: Path,
                          window_deadline: float | None = None) -> str:
    """Keep the session leader's PID reserved until its group is cleaned up."""
    deadline = time.monotonic() + timeout
    while True:
        if _child_exited_without_reaping(process):
            return "completed"
        if cancel_request.exists():
            return "cancelled"
        if window_deadline is not None and time.time() >= window_deadline:
            return "window_expired"
        if time.monotonic() >= deadline:
            return "timeout"
        time.sleep(0.05)


def _live_group_members(process: subprocess.Popen) -> list[int]:
    # Popen(start_new_session=True) created this session/group. The unreaped
    # leader reserves its PID, so the PGID cannot have been reused by another job.
    if Path("/proc").is_dir():
        leader_stat = Path(f"/proc/{process.pid}/stat").read_text()
        fields = leader_stat[leader_stat.rfind(")") + 2:].split()
        if int(fields[2]) != process.pid or int(fields[3]) != process.pid:
            raise RuntimeError("Refusing to signal a process group not owned by this worker")
        members = []
        for entry in Path("/proc").iterdir():
            if not entry.name.isdigit():
                continue
            try:
                stat = (entry / "stat").read_text()
                member = stat[stat.rfind(")") + 2:].split()
            except (OSError, IndexError):
                continue  # A process may exit during the snapshot.
            if member[0] not in {"Z", "X"} and int(member[2]) == process.pid and int(member[3]) == process.pid:
                members.append(int(entry.name))
        return members
    out = subprocess.check_output(["/bin/ps", "-axo", "pid=,pgid=,stat="], text=True)
    leader_pgid = None
    members = []
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 3 and parts[0].isdigit() and parts[1].isdigit():
            pid, pgid, state = int(parts[0]), int(parts[1]), parts[2]
            if pid == process.pid:
                leader_pgid = pgid
            if pgid == process.pid and not state.startswith("Z"):
                members.append(pid)
    if leader_pgid is not None and leader_pgid != process.pid:
        raise RuntimeError("Refusing to signal a process group not owned by this worker")
    return members


def _stop_group(process: subprocess.Popen) -> dict:
    """Signal only our still-reserved PGID, including TERM-ignoring descendants."""
    initial = _live_group_members(process)
    for sig, grace in [(signal.SIGTERM, 1.0), (signal.SIGKILL, 3.0)]:
        if not _live_group_members(process):
            break
        try:
            os.killpg(process.pid, sig)
        except ProcessLookupError:
            break
        deadline = time.monotonic() + grace
        while _live_group_members(process) and time.monotonic() < deadline:
            time.sleep(0.05)
    remaining = _live_group_members(process)
    if remaining:
        raise RuntimeError(f"Job process group still has live processes after SIGKILL: {remaining}")
    return {"process_group": process.pid, "initial_live_pids": initial, "remaining_live_pids": []}


def _cleanup_nested_subjobs(workspace: Workspace, jobdir: Path) -> list[dict]:
    """Propagate cancellation/timeout stop to nested child JobRunner sessions."""
    subjobs_dir = jobdir / "subjobs"
    if not subjobs_dir.is_dir():
        return []
    from .runner import JobRunner

    runner = JobRunner(workspace.root)
    cleaned: list[dict] = []
    for marker in sorted(subjobs_dir.glob("*.json")):
        try:
            sub_id = identifier(read_json(marker)["job_id"])
            st = runner.status(sub_id)
        except Exception:
            continue
        if st.get("state") in {"QUEUED", "RUNNING"}:
            try:
                runner.cancel(sub_id)
                final_st = runner.wait(sub_id, timeout_seconds=8.0)
            except Exception as exc:
                final_st = {"job_id": sub_id, "state": "UNKNOWN", "error": str(exc)}
            sub_status_path = workspace.root / "jobs" / sub_id / "status.json"
            if final_st.get("state") not in {"SUCCEEDED", "FAILED", "CANCELLED"} and sub_status_path.is_file():
                try:
                    child_pid = read_json(sub_status_path).get("child_pid")
                    if isinstance(child_pid, int) and child_pid > 0 and _process_identity(child_pid) is not None:
                        os.killpg(child_pid, signal.SIGKILL)
                except Exception:
                    pass
            cleaned.append({"job_id": sub_id, "final_state": final_st.get("state")})
    return cleaned


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", required=True)
    parser.add_argument("--job", required=True)
    args = parser.parse_args()
    workspace = Workspace(args.root)
    jobdir = workspace.writable(Path("jobs") / identifier(args.job))
    with (jobdir / "execution.lock").open("a+") as lock:
        while True:
            if any((jobdir / name).exists() for name in ("result.json", "status.json", "execution_owner.json")):
                return 0
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                # Wait briefly in case a status() reader holds a transient LOCK_SH probe,
                # or exit cleanly once an active execution owner records its journal.
                time.sleep(0.002)
        if (jobdir / "result.json").exists():
            return 0
        # A previous worker may have died while its child is still alive. Never
        # silently replay it; status reports FAILED and a deliberate new attempt is needed.
        if (jobdir / "status.json").exists() or (jobdir / "execution_owner.json").exists():
            return 0
        owner_ticks = _process_identity(os.getpid()) or "self"
        atomic_json(
            jobdir / "execution_owner.json",
            {
                "job_id": args.job,
                "worker_pid": os.getpid(),
                "worker_start_ticks": owner_ticks,
                "claimed_at": time.time(),
            },
        )
        spec = read_json(jobdir / "spec.json")
        started = time.time()
        record = {"job_id": args.job, "state": "RUNNING", "exit_code": None,
                  "worker_pid": os.getpid(), "worker_start_ticks": owner_ticks,
                  "started_at": started, "stdout": str(jobdir / "stdout.log"),
                  "stderr": str(jobdir / "stderr.log"), "cpu_ids": spec["cpu_ids"]}
        atomic_json(jobdir / "status.json", record)
        process = None
        cancel_request = jobdir / "cancel.request.json"
        cancelled = False
        try:
            current_window = require_open_window(workspace.root)
            # A later window must not extend this job's original deadline.
            windows = [window for window in [spec.get("execution_window"), current_window] if window is not None]
            window_deadline = min(map(deadline_timestamp, windows)) if windows else None
            if window_deadline is not None and time.time() >= window_deadline:
                raise ExecutionWindowClosed("The job's original experiment window has ended")
            if window_deadline is not None:
                record["execution_window_deadline"] = window_deadline
            env = workspace.environment(spec["env"])
            env["HEP_PARENT_JOB_ID"] = args.job
            if hasattr(os, "sched_setaffinity"):
                os.sched_setaffinity(0, spec["cpu_ids"])
            guard = restrict_writes(workspace.root)
            record["confinement"] = guard
            with (jobdir / "stdout.log").open("wb") as out, (jobdir / "stderr.log").open("wb") as err:
                if cancel_request.exists():
                    cancelled, code = True, 130
                    record["error"] = "Job cancellation requested before command launch"
                else:
                    if window_deadline is not None and time.time() >= window_deadline:
                        raise ExecutionWindowClosed("Experiment deadline reached before command launch")
                    process = subprocess.Popen(spec["argv"], cwd=workspace.writable(spec["cwd"]), env=env,
                                               stdin=subprocess.DEVNULL, stdout=out, stderr=err,
                                               start_new_session=True, close_fds=True)
                    record["child_pid"] = process.pid
                    record["child_start_ticks"] = _process_identity(process.pid)
                    atomic_json(jobdir / "status.json", record)
                    outcome = _wait_without_reaping(process, spec["timeout_seconds"], cancel_request, window_deadline)
                    if outcome in {"timeout", "cancelled", "window_expired"}:
                        record["process_cleanup"] = _stop_group(process)
                        record["command_exit_code"] = process.wait()
                        sub_clean = _cleanup_nested_subjobs(workspace, jobdir)
                        if sub_clean:
                            record["nested_subjob_cleanup"] = sub_clean
                        cancelled = outcome in {"cancelled", "window_expired"}
                        record["error"] = ("Experiment window ended" if outcome == "window_expired" else
                                           "Job cancellation requested" if cancelled else "Job time budget exceeded")
                        code = 130 if cancelled else 124
                    elif _live_group_members(process):
                        record["process_cleanup"] = _stop_group(process)
                        process.wait()
                        sub_clean = _cleanup_nested_subjobs(workspace, jobdir)
                        if sub_clean:
                            record["nested_subjob_cleanup"] = sub_clean
                        record["error"] = "Job command exited but left background processes in its process group"
                        code = 125
                    else:
                        code = process.wait()
                        if code != 0:
                            sub_clean = _cleanup_nested_subjobs(workspace, jobdir)
                            if sub_clean:
                                record["nested_subjob_cleanup"] = sub_clean
            record.update(state="CANCELLED" if cancelled else "SUCCEEDED" if code == 0 else "FAILED", exit_code=code)
        except Exception as exc:
            if process is not None and process.returncode is None:
                try:
                    record["process_cleanup"] = _stop_group(process)
                    process.wait(timeout=1)
                except Exception as cleanup_exc:
                    record["cleanup_error"] = f"{type(cleanup_exc).__name__}: {cleanup_exc}"
            try:
                sub_clean = _cleanup_nested_subjobs(workspace, jobdir)
                if sub_clean:
                    record["nested_subjob_cleanup"] = sub_clean
            except Exception:
                pass
            record.update(state="FAILED", exit_code=None, error=f"{type(exc).__name__}: {exc}")
            (jobdir / "worker_error.txt").write_text(traceback.format_exc())
        record.update(finished_at=time.time(), elapsed_seconds=time.time() - started,
                      completion_evidence=("Actual command exit and absence of live processes in its owned process group"
                                           if record["state"] == "SUCCEEDED" else
                                           "Cancellation confirmed: command not launched or owned process group cleaned"
                                           if record["state"] == "CANCELLED" else "Failure and process cleanup diagnostics recorded"))
        atomic_json(jobdir / "result.json", record)
    return 0 if record["state"] == "SUCCEEDED" else 1


if __name__ == "__main__":
    raise SystemExit(main())
