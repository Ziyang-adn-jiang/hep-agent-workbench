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


def _wait_without_reaping(process: subprocess.Popen, timeout: float, cancel_request: Path) -> str:
    """Keep the session leader's PID reserved until its group is cleaned up."""
    deadline = time.monotonic() + timeout
    while True:
        if os.waitid(os.P_PID, process.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT):
            return "completed"
        if cancel_request.exists():
            return "cancelled"
        if time.monotonic() >= deadline:
            return "timeout"
        time.sleep(0.05)


def _live_group_members(process: subprocess.Popen) -> list[int]:
    # Popen(start_new_session=True) created this session/group. The unreaped
    # leader reserves its PID, so the PGID cannot have been reused by another job.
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


def _stop_group(process: subprocess.Popen) -> dict:
    """Signal only our still-reserved PGID, including TERM-ignoring descendants."""
    initial = _live_group_members(process)
    for sig, grace in [(signal.SIGTERM, 1.0), (signal.SIGKILL, 3.0)]:
        if not _live_group_members(process):
            break
        os.killpg(process.pid, sig)
        deadline = time.monotonic() + grace
        while _live_group_members(process) and time.monotonic() < deadline:
            time.sleep(0.05)
    remaining = _live_group_members(process)
    if remaining:
        raise RuntimeError(f"Job process group still has live processes after SIGKILL: {remaining}")
    return {"process_group": process.pid, "initial_live_pids": initial, "remaining_live_pids": []}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", required=True)
    parser.add_argument("--job", required=True)
    args = parser.parse_args()
    workspace = Workspace(args.root)
    jobdir = workspace.writable(Path("jobs") / identifier(args.job))
    with (jobdir / "execution.lock").open("a+") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return 0  # Another worker already owns this exact logical job.
        if (jobdir / "result.json").exists():
            return 0
        # A previous worker may have died while its child is still alive. Never
        # silently replay it; status reports FAILED and a deliberate new attempt is needed.
        if (jobdir / "status.json").exists():
            return 0
        spec = read_json(jobdir / "spec.json")
        started = time.time()
        stat = Path(f"/proc/{os.getpid()}/stat").read_text()
        record = {"job_id": args.job, "state": "RUNNING", "exit_code": None,
                  "worker_pid": os.getpid(), "worker_start_ticks": stat[stat.rfind(')') + 2:].split()[19],
                  "started_at": started, "stdout": str(jobdir / "stdout.log"),
                  "stderr": str(jobdir / "stderr.log"), "cpu_ids": spec["cpu_ids"]}
        atomic_json(jobdir / "status.json", record)
        process = None
        cancel_request = jobdir / "cancel.request.json"
        cancelled = False
        try:
            env = workspace.environment(spec["env"])
            os.sched_setaffinity(0, spec["cpu_ids"])
            guard = restrict_writes(workspace.root)
            record["confinement"] = guard
            with (jobdir / "stdout.log").open("wb") as out, (jobdir / "stderr.log").open("wb") as err:
                if cancel_request.exists():
                    cancelled, code = True, 130
                    record["error"] = "Job cancellation requested before command launch"
                else:
                    process = subprocess.Popen(spec["argv"], cwd=workspace.writable(spec["cwd"]), env=env,
                                               stdin=subprocess.DEVNULL, stdout=out, stderr=err,
                                               start_new_session=True, close_fds=True)
                    record["child_pid"] = process.pid
                    atomic_json(jobdir / "status.json", record)
                    outcome = _wait_without_reaping(process, spec["timeout_seconds"], cancel_request)
                    if outcome in {"timeout", "cancelled"}:
                        record["process_cleanup"] = _stop_group(process)
                        record["command_exit_code"] = process.wait()
                        cancelled = outcome == "cancelled"
                        record["error"] = "Job cancellation requested" if cancelled else "Job time budget exceeded"
                        code = 130 if cancelled else 124
                    elif _live_group_members(process):
                        record["process_cleanup"] = _stop_group(process)
                        process.wait()
                        record["error"] = "Job command exited but left background processes in its process group"
                        code = 125
                    else:
                        code = process.wait()
            record.update(state="CANCELLED" if cancelled else "SUCCEEDED" if code == 0 else "FAILED", exit_code=code)
        except Exception as exc:
            if process is not None and process.returncode is None:
                try:
                    record["process_cleanup"] = _stop_group(process)
                    process.wait(timeout=1)
                except Exception as cleanup_exc:
                    record["cleanup_error"] = f"{type(cleanup_exc).__name__}: {cleanup_exc}"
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
