"""Offline regression tests for the sanitized paper benchmark ledgers (Tables III–V)."""
from __future__ import annotations

from pathlib import Path
import subprocess
import sys

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_verify_paper_benchmarks_script_passes_all_tables() -> None:
    script = REPO_ROOT / "scripts/verify_paper_benchmarks.py"
    assert script.is_file()
    proc = subprocess.run(
        [sys.executable, str(script)],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"verify_paper_benchmarks.py failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    assert '"passed": true' in proc.stdout
