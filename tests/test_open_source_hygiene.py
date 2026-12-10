"""Static release-hygiene gate for the open-source LoopAgent package.

Verifies that:
1. No proprietary/third-party solver packages (e.g. ``Abiss.m`` or ``vendor/``) are bundled.
2. No live credentials (``config/model.env``), personal host paths (``/home/<user>``,
   ``/Users/<user>``, ``/mnt/WG1``), private server IP addresses, or hardcoded Wolfram
   ``mathpass`` paths exist anywhere in the release tree.
3. Required open-source companion files (``LICENSE``, ``README.md``,
   ``docs/INSTALLATION.md``, ``config/tools.example.json``, ``config/model.env.example``)
   exist and parse cleanly.
"""
from __future__ import annotations

import json
from pathlib import Path
import re

REPO_ROOT = Path(__file__).resolve().parents[1]


def _iter_release_files() -> list[Path]:
    skip_top = {".venv", ".pytest_cache", "runtime", "workspace", "vendor", "runs", "jobs", "state"}
    out: list[Path] = []
    for p in sorted(REPO_ROOT.rglob("*")):
        if not p.is_file():
            continue
        rel_parts = p.relative_to(REPO_ROOT).parts
        if rel_parts[0] in skip_top or "__pycache__" in rel_parts or p.name == ".DS_Store":
            continue
        if p.name.endswith(".egg-info") or any(part.endswith(".egg-info") for part in rel_parts):
            continue
        out.append(p)
    return out


def test_no_bundled_abiss_or_vendor_packages() -> None:
    assert not (REPO_ROOT / "vendor").exists(), "vendor/ must not be bundled in the open-source archive"
    for p in _iter_release_files():
        assert p.name.lower() != "abiss.m", f"Proprietary Abiss.m must never be bundled: {p}"


def test_no_credentials_personal_paths_ips_or_mathpass() -> None:
    assert not (REPO_ROOT / "config/model.env").exists(), "config/model.env must never be shipped"
    assert not (REPO_ROOT / "config/tools.json").exists(), "Host-specific config/tools.json must not be shipped"

    forbidden = re.compile(
        r"(/mnt/WG1|/home/[A-Za-z0-9_.-]+|/Users/[A-Za-z0-9_.-]+|WG1-dfcode|"
        r"211\.80\.\d+\.\d+|mathpass|sk-[A-Za-z0-9]{15,})",
        re.IGNORECASE,
    )
    violations: list[str] = []
    for p in _iter_release_files():
        if p.resolve() == Path(__file__).resolve():
            continue
        txt = p.read_text(encoding="utf-8", errors="ignore")
        hits = sorted(set(m.group(0) for m in forbidden.finditer(txt)))
        if hits:
            violations.append(f"{p.relative_to(REPO_ROOT)}: {hits}")
    assert not violations, "Release hygiene violations detected:\n" + "\n".join(violations)


def test_required_open_source_companion_files_and_templates() -> None:
    for rel in (
        "LICENSE",
        "README.md",
        "docs/INSTALLATION.md",
        "config/tools.example.json",
        "config/model.env.example",
        "pyproject.toml",
    ):
        assert (REPO_ROOT / rel).is_file(), f"Missing required release file: {rel}"

    tools_example = json.loads((REPO_ROOT / "config/tools.example.json").read_text(encoding="utf-8"))
    for key in ("wolfram", "abiss_original", "feynarts_original", "kira", "amflow", "desolver", "default_cpu_ids"):
        assert key in tools_example, f"Missing {key!r} in config/tools.example.json"

    pyproject_txt = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert "fastapi" not in pyproject_txt.lower()
    assert "uvicorn" not in pyproject_txt.lower()
