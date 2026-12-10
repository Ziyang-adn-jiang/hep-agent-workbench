"""All writable artifacts live below an explicitly selected workspace."""
from __future__ import annotations

from collections.abc import Iterable
import json
import os
import re
from pathlib import Path
import threading
import uuid


REPO_ROOT = Path(__file__).resolve().parents[2]


def is_strict_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def redact_secrets(text: str, *, root: str | Path | None = None,
                   extra: Iterable[str | None] = ()) -> str:
    candidates: set[str] = {s for s in extra if isinstance(s, str) and len(s) >= 4}
    for key, value in os.environ.items():
        if value and len(value) >= 6 and any(w in key.upper() for w in ("KEY", "TOKEN", "PASSWORD", "SECRET")):
            candidates.add(value)
    if root is not None:
        env_path = Path(root) / "config/model.env"
        try:
            if env_path.is_file():
                for line in env_path.read_text(encoding="utf-8").splitlines():
                    if "=" in line and not line.startswith("#"):
                        name, val = line.split("=", 1)
                        if name.strip() in {"OPENAI_API_KEY", "OPENAI_BASE_URL"} and len(val.strip()) >= 4:
                            candidates.add(val.strip())
        except OSError:
            pass
    for secret in sorted(candidates, key=len, reverse=True):
        text = text.replace(secret, "[REDACTED]")
    text = re.sub(r"(?i)(bearer\s+)\S+", r"\1[REDACTED]", text)
    text = re.sub(r"\bsk-[A-Za-z0-9_-]{12,}\b", "[REDACTED]", text)
    return text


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
        fence = os.environ.get("HEP_WRITE_ROOT")
        if fence and not resolved.is_relative_to(Path(fence).resolve()):
            raise ValueError(f"Write outside HEP_WRITE_ROOT refused: {resolved}")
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

    def isolated_wolfram_userbase(self, target: str | Path, *, noinit: bool = False) -> Path:
        if noinit:
            # Mathematica 14.3 -noinit skips PacletManager initialization and
            # segfaults during FeynArts nested LoadModel if Paclets/*.pmd3 exist.
            userbase = self.directory(target)
            self.directory(userbase / "ApplicationData/ProcessLink/Streams")
            return userbase
        userbase = self.directory(target)
        for sub in (
            "ApplicationData/ProcessLink/Streams",
            "Autoload/PacletManager/Configuration/FrontEnd",
            "Kernel",
        ):
            self.directory(userbase / sub)
        init_m = userbase / "Kernel/init.m"
        setting = "$AllowInternet = False;"
        existing = init_m.read_text(encoding="utf-8") if init_m.is_file() else ""
        if "$AllowInternet" not in existing:
            prefix = "" if not existing or existing.endswith("\n") else "\n"
            updated = existing + prefix + setting + "\n"
            temp = init_m.with_name(
                f".init.m.{os.getpid()}.{threading.get_ident()}.{uuid.uuid4().hex[:8]}.tmp"
            )
            temp.write_text(updated, encoding="utf-8")
            temp.replace(init_m)
        return userbase

    def wolfram_userbase(self, *, noinit: bool = False) -> Path:
        rel = "runtime/wolfram_userbase_noinit" if noinit else "runtime/wolfram_userbase"
        return self.isolated_wolfram_userbase(rel, noinit=noinit)


def atomic_json(path: Path, value: object) -> None:
    path = Path(path)
    fence = os.environ.get("HEP_WRITE_ROOT")
    if fence:
        resolved = path.resolve()
        if not resolved.is_relative_to(Path(fence).resolve()):
            raise ValueError(f"Write outside HEP_WRITE_ROOT refused: {resolved}")
    temp = path.with_name(
        f".{path.name}.{os.getpid()}.{threading.get_ident()}.{uuid.uuid4().hex[:8]}.tmp"
    )
    with temp.open("w", encoding="utf-8") as handle:
        json.dump(value, handle, ensure_ascii=False, indent=2)
        handle.flush()
        os.fsync(handle.fileno())
    temp.replace(path)


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))
