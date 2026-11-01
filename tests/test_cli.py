"""Check the watch CLI against persistent state without model or physics claims."""

import json
import sys

import pytest

from hep_agent import cli
from hep_agent.workflow import Workflow
from hep_agent.presets import create_plan


def test_watch_command_stops_at_existing_review(tmp_path, monkeypatch, capsys):
    Workflow(tmp_path, runner=object()).start("cli_watch", {"execution_mode": "integration_test"}, [{
        "task_id": "not_submitted", "argv": [sys.executable, "-c", "raise AssertionError('not approved')"],
        "cwd": str(tmp_path), "report_path": str(tmp_path / "report.json"),
    }])
    # CLI configures its child environment; restore it after this in-process call.
    monkeypatch.setattr(cli.os, "environ", dict(cli.os.environ))
    monkeypatch.setattr(sys, "argv", ["hep-agent", "--root", str(tmp_path), "watch", "cli_watch", "--timeout", ".1"])
    assert cli.main() == 0
    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "AWAITING_PLAN_REVIEW"
    assert result["pending"] == ["plan_review"]
    assert result["jobs"] == {}
    assert result["watch_timed_out"] is False


def test_extended_plan_and_start_need_no_manual_paths(tmp_path, monkeypatch, capsys):
    (tmp_path / "config").mkdir()
    (tmp_path / "config/tools.json").write_text(json.dumps({"default_cpu_ids": [100]}))
    monkeypatch.setattr(cli.os, "environ", dict(cli.os.environ))
    monkeypatch.setattr(sys, "argv", ["hep-agent", "--root", str(tmp_path), "plan", "extended_cli", "--suite", "extended"])
    assert cli.main() == 0
    planned = json.loads(capsys.readouterr().out)
    assert planned["submitted"] is False
    assert planned["suite"] == "extended"
    assert planned["max_concurrent_tasks"] == 1
    assert set(planned["task_scopes"]) == {"ew_born", "one_loop", "boundary", "grid"}
    run = tmp_path / "runs/extended_cli"
    tasks = json.loads((run / "plan.json").read_text())
    assert [item["task_id"] for item in tasks] == ["ew_born", "one_loop", "boundary", "grid"]
    assert [item.get("depends_on", []) for item in tasks] == [[], ["ew_born"], ["one_loop"], ["boundary"]]
    assert [item["timeout_seconds"] for item in tasks] == [180, 240, 1800, 600]
    assert all(item["cpu_ids"] == [100] for item in tasks)
    assert (run / "ew_born").is_dir()
    assert all(not (run / name).exists() for name in ("one_loop", "boundary", "grid"))
    grid_argv = tasks[-1]["argv"]
    assert grid_argv[grid_argv.index("--seed-report") + 1] == tasks[2]["report_path"]
    assert tasks[-1]["resume_from_arg"] == "--resume-from"
    assert tasks[-1].get("max_timeout_retries", 0) == 0
    assert "--resume-from" not in grid_argv  # Fresh submissions do not request old data.

    monkeypatch.setattr(sys, "argv", ["hep-agent", "--root", str(tmp_path), "start", "extended_cli"])
    assert cli.main() == 0
    started = json.loads(capsys.readouterr().out)
    assert started["status"] == "AWAITING_PLAN_REVIEW"
    assert started["jobs"] == {}
    state = Workflow(tmp_path, runner=object()).status("extended_cli")["state"]
    assert state["spec"]["execution_mode"] == "integration_test"
    assert state["spec"]["max_concurrent_tasks"] == 1
    assert "Only boundary -> grid" in state["spec"]["dependency_meaning"]


def test_original_smoke_plan_remains_available_and_does_not_overwrite(tmp_path):
    (tmp_path / "config").mkdir()
    (tmp_path / "config/tools.json").write_text(json.dumps({"default_cpu_ids": [100]}))
    spec, legacy = cli.smoke_plan(tmp_path, "legacy")
    _, default = create_plan(tmp_path, "default")
    assert spec["suite"] == "smoke"
    assert [item["task_id"] for item in legacy] == ["born", "solver"]
    assert [item["task_id"] for item in default] == ["born", "solver"]
    before = (tmp_path / "runs/legacy/plan.json").read_text()
    with pytest.raises(ValueError, match="already exists"):
        create_plan(tmp_path, "legacy", "extended")
    assert (tmp_path / "runs/legacy/plan.json").read_text() == before


@pytest.mark.skipif(sys.platform != "linux", reason="Real server worker integration")
def test_default_cli_reports_are_brief_and_full_preserves_execution_evidence(tmp_path, monkeypatch, capsys):
    report_path = tmp_path / "report.json"
    code = (
        "import pathlib,json; "
        "data={'passed':True,'scope':'compact CLI fixture','elapsed_seconds':1.25,"
        "'checks':[{'name':'fixture','passed':True}],"
        "'executions':[{'index':i,'stdout':'EXECUTION_DETAILS_'*100} for i in range(108)]}; "
        f"pathlib.Path({str(report_path)!r}).write_text(json.dumps(data))"
    )
    workflow = Workflow(tmp_path)
    workflow.start("compact_cli", {"execution_mode": "integration_test"}, [{
        "task_id": "fixture", "argv": [sys.executable, "-c", code], "cwd": str(tmp_path),
        "report_path": str(report_path), "timeout_seconds": 10,
    }])
    workflow.resume("compact_cli", {"approved": True, "reviewer": "test_harness"})
    assert workflow.watch("compact_cli", timeout_seconds=10, poll_interval=.05)["status"] == "AWAITING_SCIENTIFIC_REVIEW"
    monkeypatch.setattr(cli.os, "environ", dict(cli.os.environ))
    monkeypatch.setattr(sys, "argv", ["hep-agent", "--root", str(tmp_path), "status", "compact_cli"])
    assert cli.main() == 0
    compact_text = capsys.readouterr().out
    compact_result = json.loads(compact_text)
    brief = compact_result["reports"]["fixture"]
    assert brief["passed"] is True
    assert brief["report_path"] == str(report_path)
    assert brief["elapsed_seconds"] is not None
    assert brief["checks"] == [{"name": "fixture", "passed": True}]
    assert "EXECUTION_DETAILS" not in compact_text
    assert "executions" not in brief

    monkeypatch.setattr(sys, "argv", ["hep-agent", "--root", str(tmp_path), "status", "compact_cli", "--full"])
    assert cli.main() == 0
    full_text = capsys.readouterr().out
    full_result = json.loads(full_text)
    assert len(full_result["state"]["reports"]["fixture"]["executions"]) == 108
    assert "EXECUTION_DETAILS" in full_text
    assert len(compact_text) < len(full_text) / 10
