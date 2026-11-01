"""Small durable local executor, to be run on the calculation server.

An agent connects to the server CLI; it does not hold a shell open during jobs.
The existing production managers remain read-only sources for future adapters.
"""
from __future__ import annotations

import fcntl
import os
import subprocess
import sys
import time
from pathlib import Path

from .paths import Workspace, atomic_json, identifier, read_json


def _worker_alive(record: dict) -> bool:
    try:
        stat = Path(f"/proc/{record['worker_pid']}/stat").read_text()
        fields = stat[stat.rfind(')') + 2:].split()
        return fields[0] != "Z" and fields[19] == record["worker_start_ticks"]
    except (OSError, KeyError, IndexError):
        return False


class JobRunner:
    def __init__(self, root: str | Path):
        self.workspace = Workspace(root)
        self.root = self.workspace.root
        self.workspace.directory("jobs")

    def submit(self, job_id: str, argv: list[str], cwd: Path, env: dict | None = None,
               timeout_seconds: int = 120, cpu_ids: list[int] | None = None) -> dict:
        identifier(job_id)
        cwd = self.workspace.writable(cwd)
        if not cwd.is_dir():
            raise ValueError(f"Job directory is missing: {cwd}")
        if not argv or not all(isinstance(a, str) for a in argv):
            raise ValueError("argv must be a nonempty list of strings, without shell=True")
        if timeout_seconds < 1:
            raise ValueError("timeout_seconds must be positive")
        cpu_ids = cpu_ids if cpu_ids is not None else [min(os.sched_getaffinity(0))]
        if not cpu_ids or not set(cpu_ids).issubset(os.sched_getaffinity(0)):
            raise ValueError("Requested CPU affinity is unavailable")
        # Only non-secret scientific runtime settings belong in a job record.
        if any(any(word in key.upper() for word in ("KEY", "TOKEN", "PASSWORD", "SECRET")) for key in (env or {})):
            raise ValueError("Do not pass credentials in recorded job environments")
        jobdir = self.workspace.directory(Path("jobs") / job_id)
        payload = {"job_id": job_id, "argv": argv, "cwd": str(cwd), "env": env or {},
                   "timeout_seconds": timeout_seconds, "cpu_ids": list(cpu_ids)}
        with (jobdir / "submission.lock").open("a+") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            spec = jobdir / "spec.json"
            if spec.exists():
                if read_json(spec) != payload:
                    raise ValueError("Existing job_id has different inputs; use an explicit new attempt ID")
                state = self.status(job_id)
                if state["state"] != "QUEUED" or (jobdir / "launcher.json").exists():
                    return state
            else:
                atomic_json(spec, payload)
            # A worker-level lock also covers a lost submitter response/retry.
            log = (jobdir / "worker.log").open("ab", buffering=0)
            try:
                worker = subprocess.Popen([sys.executable, "-m", "hep_agent.worker", "--root", str(self.root), "--job", job_id],
                                          cwd=self.root, env=self.workspace.environment(), stdin=subprocess.DEVNULL,
                                          stdout=log, stderr=log, start_new_session=True, close_fds=True)
                launch = {"worker_pid": worker.pid, "worker_start_ticks": None,
                          "launched_at": time.time(), "worker_log": str(jobdir / "worker.log")}
                try:
                    stat = Path(f"/proc/{worker.pid}/stat").read_text()
                    launch["worker_start_ticks"] = stat[stat.rfind(')') + 2:].split()[19]
                except (OSError, IndexError):
                    launch["startup_error"] = "Worker exited before its process identity could be recorded"
                atomic_json(jobdir / "launcher.json", launch)
            except OSError as exc:
                atomic_json(jobdir / "launcher.json", {"startup_error": f"{type(exc).__name__}: {exc}",
                                                        "worker_log": str(jobdir / "worker.log")})
            finally:
                log.close()
        # Make RUNNING normally visible before returning, but do not block on work.
        for _ in range(20):
            state = self.status(job_id)
            if state["state"] != "QUEUED":
                return state
            time.sleep(0.05)
        return state

    def status(self, job_id: str) -> dict:
        identifier(job_id)
        jobdir = self.workspace.writable(Path("jobs") / job_id)
        if not (jobdir / "spec.json").exists():
            raise FileNotFoundError(job_id)
        result = jobdir / "result.json"
        if result.exists():
            return read_json(result)
        progress = jobdir / "status.json"
        if progress.exists():
            state = read_json(progress)
            if not _worker_alive(state):
                state = dict(state, state="FAILED", exit_code=None,
                             error="Worker disappeared without a completion record; inspect saved outputs before retry")
            return state
        pending = {"job_id": job_id, "state": "QUEUED", "exit_code": None,
                   "stdout": str(jobdir / "stdout.log"), "stderr": str(jobdir / "stderr.log")}
        launcher = jobdir / "launcher.json"
        if launcher.exists():
            launch = read_json(launcher)
            if not _worker_alive(launch) or launch.get("startup_error"):
                pending.update(state="FAILED", error=launch.get("startup_error") or
                               "Worker exited before writing its first status; inspect worker_log", launcher=launch)
        return pending

    def wait(self, job_id: str, timeout_seconds: float = 30) -> dict:
        until = time.monotonic() + timeout_seconds
        while True:
            state = self.status(job_id)
            if state["state"] in {"SUCCEEDED", "FAILED", "CANCELLED"} or time.monotonic() >= until:
                return state
            time.sleep(0.2)

    def cancel(self, job_id: str) -> dict:
        """Request cancellation; only the owning worker may confirm it stopped.

        Completed results are immutable. A request racing with natural completion
        can therefore return SUCCEEDED even though cancel_requested is true.
        """
        identifier(job_id)
        jobdir = self.workspace.writable(Path("jobs") / job_id)
        self.status(job_id)  # Reject unknown IDs without creating a job directory.
        request = jobdir / "cancel.request.json"
        with (jobdir / "submission.lock").open("a+") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            state = self.status(job_id)
            if state["state"] in {"QUEUED", "RUNNING"} and not request.exists():
                atomic_json(request, {"job_id": job_id, "requested_at": time.time()})
            state = self.status(job_id)
            return {**state, "cancel_requested": request.exists(),
                    "cancel_request": read_json(request) if request.exists() else None}
