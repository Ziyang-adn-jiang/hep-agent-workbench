"""Replay saved real failed evidence; this is an adapter test, not a Ward rerun."""
import importlib.util
import json
import os
from pathlib import Path
import shutil
import sys

import pytest


def test_actual_failed_ward_report_survives_native_nonzero_exit(tmp_path, monkeypatch):
    root = Path(__file__).resolve().parents[1]
    historical = root / "experiments/goal_5h_20261031/zward-reduce-a1"
    if not (historical / "work/reduce_report.json").is_file():
        pytest.skip("Requires the preserved server Ward failure; no synthetic physics substituted")
    monkeypatch.syspath_prepend(str(root / "scripts"))
    spec = importlib.util.spec_from_file_location("bbbar_failure_adapter", root / "scripts/bbbar_recipe_stage.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    native = tmp_path / "native"
    (native / "work").mkdir(parents=True)
    for relative in ("reduce_report.json", "work/reduce_report.json"):
        shutil.copyfile(historical / relative, native / relative)
    original = json.loads((native / "work/reduce_report.json").read_text())
    assert original["passed"] is False
    assert any(check.get("passed") is False for check in original["checks"])
    work = tmp_path / "work"
    work.mkdir()
    (native / "work/reduce.stderr.log").write_text("native diagnostic remains visible\n")
    report = {"passed": False, "executions": [], "checks": []}
    with pytest.raises(RuntimeError, match="exit code 2"):
        module.execute_native([sys.executable, "-c", "print('replaying saved failed report'); raise SystemExit(2)"],
                              work, dict(os.environ), "ward_reduce", native, "reduce_report.json", report)
    assert report["passed"] is False
    assert report["executions"][0]["exit_code"] == 2
    saved = report["native_failures"][0]
    assert saved["reports"][1]["report"] == original
    assert any(row.get("passed") is False and "native adapter" not in row.get("name", "")
               for row in report["checks"])
    assert any("native diagnostic remains visible" in row["text"] for row in saved["log_tails"])
    assert json.loads((historical / "work/reduce_report.json").read_text()) == original
