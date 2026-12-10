"""An operator's absolute experiment deadline, shared by model and job entry points.

Workspaces without a configured window retain their existing behaviour. Once a
window is configured, expiration stays effective until the operator opens a new
one; a UI refresh or process restart cannot extend it.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import math
from pathlib import Path
import time
from uuid import uuid4

from .paths import Workspace, atomic_json, identifier, read_json


class ExecutionWindowClosed(RuntimeError):
    """No new computation is authorized in the configured experiment window."""


def _utc_iso(ts: float | None = None) -> str:
    moment = datetime.now(timezone.utc) if ts is None else datetime.fromtimestamp(ts, timezone.utc)
    return moment.isoformat()


def _append_history(workspace: Workspace, entry: dict) -> None:
    history = workspace.directory("runtime") / "execution_window_history.jsonl"
    with history.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry, ensure_ascii=False) + "\n")


def deadline_timestamp(window: dict) -> float:
    parsed = datetime.fromisoformat(window["deadline"].replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("Execution window deadline must include a time zone")
    return parsed.timestamp()


def remaining_seconds(window: dict | None, *, now: float | None = None) -> float:
    if window is None:
        return math.inf
    return deadline_timestamp(window) - (time.time() if now is None else now)


def require_open_window(root: str | Path, *, now: float | None = None) -> dict | None:
    path = Path(root) / "runtime/execution_window.json"
    if not path.is_file():
        return None
    window = read_json(path)
    if window.get("status") == "ARCHIVED":
        return None
    if window.get("status") != "ACTIVE" or remaining_seconds(window, now=now) <= 0:
        raise ExecutionWindowClosed(
            f"Experiment window {window.get('id', 'unnamed')} is closed (deadline {window.get('deadline')}); "
            "saved evidence remains readable. Archive the historical window (`hep-agent window archive`) "
            "for interactive work or open a new window (`hep-agent window open --hours ...`).")
    return window


def window_status(root: str | Path, *, now: float | None = None) -> dict:
    path = Path(root) / "runtime/execution_window.json"
    if not path.is_file():
        return {"configured": False, "status": "NONE", "blocking": False, "remaining_seconds": None}
    window = read_json(path)
    raw_status = window.get("status", "UNKNOWN")
    if raw_status == "ARCHIVED":
        return {
            "configured": False,
            "status": "ARCHIVED",
            "blocking": False,
            "id": window.get("id"),
            "deadline": window.get("deadline"),
            "purpose": window.get("purpose"),
            "archived_at": window.get("archived_at"),
            "remaining_seconds": None,
        }
    rem = remaining_seconds(window, now=now)
    active = raw_status == "ACTIVE" and rem > 0
    effective_status = "ACTIVE" if active else ("EXPIRED" if raw_status == "ACTIVE" else raw_status)
    return {
        "configured": True,
        "status": effective_status,
        "blocking": not active,
        "id": window.get("id"),
        "deadline": window.get("deadline"),
        "purpose": window.get("purpose"),
        "remaining_seconds": round(rem, 3),
    }


def open_window(root: str | Path, *, hours: float, window_id: str | None = None,
                purpose: str = "", now: float | None = None) -> dict:
    if isinstance(hours, bool) or not isinstance(hours, (int, float)) or not math.isfinite(hours) or hours <= 0:
        raise ValueError("Window duration hours must be a positive finite number")
    workspace = Workspace(root)
    runtime = workspace.directory("runtime")
    path = runtime / "execution_window.json"
    current_ts = time.time() if now is None else now
    wid = identifier(window_id) if window_id else f"window-{datetime.fromtimestamp(current_ts, timezone.utc).strftime('%Y%m%d-%H%M%S')}-{uuid4().hex[:6]}"
    if path.is_file():
        _append_history(workspace, {"event": "replaced_by_open", "at": _utc_iso(current_ts), "previous": read_json(path)})
    deadline_dt = datetime.fromtimestamp(current_ts, timezone.utc) + timedelta(hours=float(hours))
    record = {
        "id": wid,
        "status": "ACTIVE",
        "opened_at": _utc_iso(current_ts),
        "deadline": deadline_dt.isoformat(),
        "purpose": purpose.strip(),
    }
    atomic_json(path, record)
    return window_status(workspace.root, now=current_ts)


def archive_window(root: str | Path, *, note: str = "", now: float | None = None) -> dict:
    workspace = Workspace(root)
    path = workspace.directory("runtime") / "execution_window.json"
    if not path.is_file():
        return window_status(workspace.root, now=now)
    current = read_json(path)
    ts = _utc_iso(now)
    if current.get("status") != "ARCHIVED":
        _append_history(workspace, {"event": "archived", "at": ts, "note": note.strip(), "window": current})
        updated = {**current, "previous_status": current.get("status"), "status": "ARCHIVED",
                   "archived_at": ts, "archive_note": note.strip()}
        atomic_json(path, updated)
    return window_status(workspace.root, now=now)


def close_window(root: str | Path, *, note: str = "", now: float | None = None) -> dict:
    workspace = Workspace(root)
    path = workspace.directory("runtime") / "execution_window.json"
    if not path.is_file():
        raise FileNotFoundError("No execution window is configured")
    current = read_json(path)
    ts = _utc_iso(now)
    _append_history(workspace, {"event": "closed", "at": ts, "note": note.strip(), "window": current})
    updated = {**current, "status": "CLOSED", "closed_at": ts, "close_note": note.strip()}
    atomic_json(path, updated)
    return window_status(workspace.root, now=now)
