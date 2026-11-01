"""All writable artifacts live below an explicitly selected workspace."""
from __future__ import annotations

import json
import os
import re
from pathlib import Path


def identifier(value: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,210}", value) or ".." in value:
        raise ValueError(f"Invalid identifier: {value!r}")
    return value


class Workspace:
    def __init__(self, root: str | Path):
        self.root = Path(root).resolve()
        fence = os.environ.get("HEP_WRITE_ROOT")
        if fence and not self.root.is_relative_to(Path(fence).resolve()):
            raise ValueError("Workspace is outside HEP_WRITE_ROOT")
        self.root.mkdir(parents=True, exist_ok=True)

    def writable(self, path: str | Path) -> Path:
        path = Path(path)
        resolved = (path if path.is_absolute() else self.root / path).resolve()
        if not resolved.is_relative_to(self.root):
            raise ValueError(f"Write outside workspace refused: {resolved}")
        return resolved

    def directory(self, path: str | Path) -> Path:
        out = self.writable(path)
        out.mkdir(parents=True, exist_ok=True)
        return out

    def environment(self, extra: dict | None = None) -> dict[str, str]:
        env = os.environ.copy()
        env.update({str(k): str(v) for k, v in (extra or {}).items()})
        # HOME and CODEX_HOME deliberately remain untouched.
        locations = {
            "TMPDIR": "runtime/tmp", "TMP": "runtime/tmp", "TEMP": "runtime/tmp",
            "XDG_CACHE_HOME": "runtime/cache", "XDG_CONFIG_HOME": "runtime/config",
            "XDG_DATA_HOME": "runtime/data", "XDG_STATE_HOME": "runtime/state",
            "PIP_CACHE_DIR": "runtime/cache/pip", "MPLCONFIGDIR": "runtime/config/matplotlib",
        }
        for key, rel in locations.items():
            env[key] = str(self.directory(rel))
        env.update(HEP_AGENT_ROOT=str(self.root), HEP_WRITE_ROOT=str(self.root),
                   PYTHONDONTWRITEBYTECODE="1", OMP_NUM_THREADS="1", MKL_NUM_THREADS="1",
                   OPENBLAS_NUM_THREADS="1", NUMEXPR_NUM_THREADS="1", MPS_JOBS="1",
                   LANGSMITH_TRACING="false", LANGCHAIN_TRACING_V2="false")
        return env


def atomic_json(path: Path, value: object) -> None:
    temp = path.with_name(path.name + f".{os.getpid()}.tmp")
    with temp.open("w", encoding="utf-8") as handle:
        json.dump(value, handle, ensure_ascii=False, indent=2)
        handle.flush()
        os.fsync(handle.fileno())
    temp.replace(path)


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))
