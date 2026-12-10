"""Small durable local executor, to be run on the calculation server.

An agent connects to the server CLI; it does not hold a shell open during jobs.
The existing production managers remain read-only sources for future adapters.
"""
from __future__ import annotations

import fcntl
import os
import signal
import subprocess
import sys
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from .paths import Workspace, atomic_json, identifier, is_strict_int, read_json
from .execution_window import require_open_window


def _process_identity(pid: int) -> str | None:
    if Path("/proc").is_dir():
        try:
            stat = Path(f"/proc/{pid}/stat").read_text()
            fields = stat[stat.rfind(')') + 2:].split()
            return fields[19] if fields[0] not in {"Z", "X"} else None
        except (OSError, IndexError):
            return None
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return None
    except PermissionError:
        pass
    try:
        out = subprocess.check_output(["/bin/ps", "-o", "stat=,lstart=", "-p", str(pid)],
                                      env={"LC_ALL": "C", "TZ": "UTC"},
                                      text=True, stderr=subprocess.DEVNULL)
        parts = out.strip().split(None, 1)
        if not parts or parts[0].startswith("Z"):
            return None
        return parts[1] if len(parts) > 1 else "alive"
    except subprocess.CalledProcessError as exc:
        return None if exc.returncode == 1 else "alive"
    except (OSError, subprocess.SubprocessError):
        return "alive"


def _worker_alive(record: dict) -> bool:
    pid = record.get("worker_pid")
    expected = record.get("worker_start_ticks")
    if not is_strict_int(pid) or not expected:
        return False
    return _process_identity(pid) == expected


def _lock_file_held(path: Path) -> bool:
    try:
        with path.open("r") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
            except BlockingIOError:
                return True
            fcntl.flock(lock, fcntl.LOCK_UN)
    except FileNotFoundError:
        return False
    return False


def _execution_lock_held(jobdir: Path) -> bool:
    return _lock_file_held(jobdir / "execution.lock")


def _is_unstarted_launch_intent(jobdir: Path) -> bool:
    if any((jobdir / name).exists() for name in ("result.json", "status.json", "execution_owner.json")):
        return False
    launcher = jobdir / "launcher.json"
    if not launcher.exists():
        return not (_lock_file_held(jobdir / "execution.lock") or _lock_file_held(jobdir / "worker.lock"))
    launch = read_json(launcher)
    if launch.get("launching") is not True or "worker_pid" in launch or launch.get("startup_error"):
        return False
    if _lock_file_held(jobdir / "execution.lock") or _lock_file_held(jobdir / "worker.lock"):
        return False
    return not any((jobdir / name).exists() for name in ("result.json", "status.json", "execution_owner.json"))


def _terminate_orphaned_child_group(state: Mapping[str, Any]) -> bool:
    """Signal only the recorded child session, including descendants after its leader exits."""
    pid = state.get("child_pid")
    stamp = state.get("child_start_ticks")
    if not is_strict_int(pid) or pid <= 1 or pid == os.getpgrp() or _worker_alive(state):
        return False

    def owned_group_alive() -> bool:
        identity = _process_identity(pid)
        if identity is not None and (not stamp or identity != stamp or identity == "alive"):
            return False
        try:
            listing = subprocess.check_output(
                ["/bin/ps", "-axo", "pid=,pgid=,uid=,stat="], text=True, stderr=subprocess.DEVNULL)
            members = [row.split() for row in listing.splitlines()]
            group = [(int(p), int(uid)) for p, pg, uid, stat in members
                     if int(pg) == pid and not stat.startswith(("Z", "X"))]
            if not group or any(uid != os.getuid() for _, uid in group):
                return False
            if identity is None and any(member == pid for member, _ in group):
                return False
            present = False
            for member, _ in group:
                try:
                    if os.getsid(member) != pid:
                        return False
                    present = True
                except ProcessLookupError:
                    continue
            if not present:
                return False
            # Recheck the leader after enumerating the group, before each signal.
            current = _process_identity(pid)
            return current is None or (stamp is not None and current == stamp and current != "alive")
        except (OSError, ValueError, subprocess.SubprocessError):
            return False

    try:
        if not owned_group_alive():
            return False
        os.killpg(pid, signal.SIGTERM)
        deadline = time.monotonic() + 0.3
        while time.monotonic() < deadline:
            if not owned_group_alive():
                break
            time.sleep(0.03)
        if owned_group_alive():
            os.killpg(pid, signal.SIGKILL)
        return True
    except ProcessLookupError:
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
        # Only non-secret scientific runtime settings belong in a job record.
        if any(any(word in key.upper() for word in ("KEY", "TOKEN", "PASSWORD", "SECRET")) for key in (env or {})):
            raise ValueError("Do not pass credentials in recorded job environments")
        if cpu_ids is not None and (not isinstance(cpu_ids, Sequence) or not cpu_ids
                                    or any(not is_strict_int(c) or c < 0 for c in cpu_ids)):
            raise ValueError("Requested CPU affinity is unavailable")
        jobdir = self.workspace.directory(Path("jobs") / job_id)
        payload = {"job_id": job_id, "argv": argv, "cwd": str(cwd), "env": env or {},
                   "timeout_seconds": timeout_seconds}
        parent_job_id: str | None = None
        raw_parent = os.environ.get("HEP_PARENT_JOB_ID", "").strip()
        if raw_parent:
            try:
                cand_parent = identifier(raw_parent)
                if cand_parent != job_id and (self.root / "jobs" / cand_parent / "spec.json").is_file():
                    parent_job_id = cand_parent
            except ValueError:
                parent_job_id = None
        with (jobdir / "submission.lock").open("a+") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if parent_job_id is not None:
                parent_jobdir = self.workspace.writable(Path("jobs") / parent_job_id)
                subjobs_dir = self.workspace.directory(parent_jobdir / "subjobs")
                atomic_json(
                    subjobs_dir / f"{job_id}.json",
                    {"job_id": job_id, "parent_job_id": parent_job_id, "registered_at": time.time()},
                )
            spec = jobdir / "spec.json"
            saved = {}
            if spec.exists():
                saved = read_json(spec)
                if {k: v for k, v in saved.items() if k not in ("execution_window", "cpu_ids")} != payload:
                    raise ValueError("Existing job_id has different inputs; use an explicit new attempt ID")
                state = self.status(job_id)
                if state["state"] != "QUEUED" or not _is_unstarted_launch_intent(jobdir):
                    return state
            window = require_open_window(self.root)
            if hasattr(os, "sched_getaffinity"):
                available = os.sched_getaffinity(0)
                cpus = list(cpu_ids) if cpu_ids is not None else ([min(available)] if available else [])
                if not cpus or not set(cpus).issubset(available):
                    raise ValueError("Requested CPU affinity is unavailable")
            else:
                cpus = list(cpu_ids) if cpu_ids is not None else [0]
            payload["cpu_ids"] = cpus
            if "execution_window" in saved or window is not None:
                payload["execution_window"] = saved.get("execution_window", window)
            if saved != payload:
                atomic_json(spec, payload)
            if parent_job_id is not None:
                parent_jobdir = self.workspace.writable(Path("jobs") / parent_job_id)
                child_cancel = jobdir / "cancel.request.json"
                if (
                    not child_cancel.exists()
                    and (
                        (parent_jobdir / "cancel.request.json").exists()
                        or (parent_jobdir / "result.json").exists()
                    )
                ):
                    atomic_json(
                        child_cancel,
                        {"job_id": job_id, "requested_at": time.time(), "reason": f"parent_stopped:{parent_job_id}"},
                    )
            # A worker-level lock also covers a lost submitter response/retry.
            log = (jobdir / "worker.log").open("ab", buffering=0)
            try:
                worker_env = {
                    k: v for k, v in self.workspace.environment().items() if k != "HEP_PARENT_JOB_ID"
                }
                atomic_json(jobdir / "launcher.json", {
                    "launching": True, "submitter_pid": os.getpid(),
                    "submitter_start_ticks": _process_identity(os.getpid()), "started_at": time.time(),
                })
                worker = subprocess.Popen([sys.executable, "-m", "hep_agent.worker", "--root", str(self.root), "--job", job_id],
                                          cwd=self.root, env=worker_env, stdin=subprocess.DEVNULL,
                                          stdout=log, stderr=log, start_new_session=True, close_fds=True)
                identity = _process_identity(worker.pid)
                launch = {"worker_pid": worker.pid, "worker_start_ticks": identity,
                          "launched_at": time.time(), "worker_log": str(jobdir / "worker.log")}
                if parent_job_id is not None:
                    launch["parent_job_id"] = parent_job_id
                if identity is None:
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
        progress = jobdir / "status.json"
        owner_file = jobdir / "execution_owner.json"

        def _read_active_or_terminal() -> dict | None:
            if result.exists():
                return read_json(result)
            if progress.exists():
                state = read_json(progress)
                if not _worker_alive(state):
                    if result.exists():
                        return read_json(result)
                    _terminate_orphaned_child_group(state)
                    state = dict(state, state="FAILED", exit_code=None,
                                 error="Worker disappeared without a completion record; inspect saved outputs before retry")
                return state
            return None

        pending = {"job_id": job_id, "state": "QUEUED", "exit_code": None,
                   "stdout": str(jobdir / "stdout.log"), "stderr": str(jobdir / "stderr.log")}

        def _resolve_non_launcher_state() -> dict | None:
            resolved = _read_active_or_terminal()
            if resolved is not None:
                return resolved
            if owner_file.exists():
                owner = read_json(owner_file)
                if _worker_alive(owner):
                    return {**pending, **owner, "job_id": job_id, "state": "RUNNING", "exit_code": None}
            if _execution_lock_held(jobdir):
                resolved = _read_active_or_terminal()
                if resolved is not None:
                    return resolved
                owner = read_json(owner_file) if owner_file.exists() else {}
                return {**pending, **owner, "job_id": job_id, "state": "RUNNING", "exit_code": None}
            # Re-check journals after observing execution.lock unheld so a worker finishing
            # right before lock release is never misclassified as FAILED.
            resolved = _read_active_or_terminal()
            if resolved is not None:
                return resolved
            if owner_file.exists():
                owner = read_json(owner_file)
                if _worker_alive(owner):
                    return {**pending, **owner, "job_id": job_id, "state": "RUNNING", "exit_code": None}
                return {
                    **pending,
                    "state": "FAILED",
                    "error": "Worker exited after claiming execution.lock before writing status; inspect worker_log",
                    "execution_owner": owner,
                }
            return None

        resolved = _resolve_non_launcher_state()
        if resolved is not None:
            return resolved
        launcher = jobdir / "launcher.json"
        if launcher.exists():
            launch = read_json(launcher)
            if launch.get("startup_error") or ("worker_pid" in launch and not _worker_alive(launch)):
                resolved = _resolve_non_launcher_state()
                if resolved is not None:
                    return resolved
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
