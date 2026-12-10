"""Exercise real graph persistence with clearly labelled fixture jobs/reviews."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from hep_agent.schemas import ProcessSpec
from hep_agent.workflow import Workflow
from hep_agent.presets import create_plan


class FixtureRunner:
    """A local deterministic tool fixture, not a physics or language model."""

    def __init__(self, root, *, running=False):
        self.root = Path(root)
        self.running = running
        self.submissions = []

    def submit(self, job_id, argv, cwd, env=None, timeout_seconds=120, cpu_ids=None):
        record = self.root / f"{job_id}.job.json"
        if record.exists():
            return json.loads(record.read_text())
        self.submissions.append(job_id)
        if self.running:
            data = {"job_id": job_id, "state": "RUNNING", "exit_code": None}
        else:
            result = subprocess.run(argv, cwd=cwd, env={**os.environ, **(env or {})},
                                    capture_output=True, text=True, timeout=timeout_seconds)
            data = {
                "job_id": job_id,
                "state": "SUCCEEDED" if result.returncode == 0 else "FAILED",
                "exit_code": result.returncode,
                "stdout": result.stdout,
                "stderr": result.stderr,
            }
        record.write_text(json.dumps(data))
        return data

    def status(self, job_id):
        return json.loads((self.root / f"{job_id}.job.json").read_text())

    def complete(self, job_id, state="SUCCEEDED"):
        (self.root / f"{job_id}.job.json").write_text(json.dumps({
            "job_id": job_id, "state": state, "exit_code": 0 if state == "SUCCEEDED" else 1,
        }))


class TimeoutFixtureRunner(FixtureRunner):
    """Real subprocess timeout with the executor's documented failure record."""

    def submit(self, job_id, *args, **kwargs):
        try:
            return super().submit(job_id, *args, **kwargs)
        except subprocess.TimeoutExpired:
            result = {"job_id": job_id, "state": "FAILED", "exit_code": 124,
                      "error": "Job time budget exceeded"}
            (self.root / f"{job_id}.job.json").write_text(json.dumps(result))
            return result


def task(root, name="fixture", *, passed=True, depends_on=None, exit_code=0):
    report = root / f"{name}.report.json"
    payload = {"passed": passed, "scope": "unit test fixture; no physics validation"}
    code = (
        "import json, pathlib; "
        f"pathlib.Path({str(report)!r}).write_text({json.dumps(payload)!r}); "
        f"raise SystemExit({exit_code})"
    )
    return {
        "task_id": name,
        "argv": [sys.executable, "-c", code],
        "cwd": str(root),
        "report_path": str(report),
        "depends_on": depends_on or [],
    }


def test_spec():
    return ProcessSpec(execution_mode="integration_test", scope="workflow regression fixture").model_dump()


test_spec.__test__ = False
APPROVE = {"approved": True, "reviewer": "test_harness", "note": "synthetic review for regression only"}


def test_checkpoint_resume_recreates_graph_without_duplicate_submission(tmp_path):
    runner = FixtureRunner(tmp_path)
    first = Workflow(tmp_path, runner).start("resume", test_spec(), [task(tmp_path)])
    assert first["status"] == "AWAITING_PLAN_REVIEW"
    assert runner.submissions == []

    second = Workflow(tmp_path, runner).resume("resume", APPROVE)
    assert second["status"] == "AWAITING_SCIENTIFIC_REVIEW"
    assert runner.submissions == ["resume--fixture"]

    third = Workflow(tmp_path, runner).resume("resume", APPROVE)
    assert third["status"] == "TEST_COMPLETE"
    assert third["state"]["scientific_review"]["synthetic"] is True
    assert runner.submissions == ["resume--fixture"]
    assert Workflow(tmp_path, runner).status("resume")["status"] == "TEST_COMPLETE"


def test_actual_new_process_reads_checkpoint(tmp_path):
    runner = FixtureRunner(tmp_path)
    Workflow(tmp_path, runner).start("newprocess", test_spec(), [task(tmp_path)])
    code = (
        "from hep_agent.workflow import Workflow; import json; "
        f"print(json.dumps(Workflow({str(tmp_path)!r}, runner=object()).status('newprocess')))"
    )
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert json.loads(result.stdout)["status"] == "AWAITING_PLAN_REVIEW"


def test_dependency_jobs_are_submitted_in_order(tmp_path):
    runner = FixtureRunner(tmp_path)
    plan = [task(tmp_path, "second", depends_on=["first"]), task(tmp_path, "first")]
    Workflow(tmp_path, runner).start("dag", test_spec(), plan)
    result = Workflow(tmp_path, runner).resume("dag", APPROVE)
    assert result["status"] == "AWAITING_SCIENTIFIC_REVIEW"
    assert runner.submissions == ["dag--first", "dag--second"]


def test_machine_event_does_not_forge_job_success(tmp_path):
    runner = FixtureRunner(tmp_path, running=True)
    Workflow(tmp_path, runner).start("wait", test_spec(), [task(tmp_path)])
    assert Workflow(tmp_path, runner).resume("wait", APPROVE)["status"] == "WAITING_JOBS"
    still_waiting = Workflow(tmp_path, runner).resume("wait", {"event": "jobs_ready"})
    assert still_waiting["status"] == "WAITING_JOBS"
    assert runner.submissions == ["wait--fixture"]
    with pytest.raises(ValueError, match="Job waiting"):
        Workflow(tmp_path, runner).resume("wait", APPROVE)

    runner.complete("wait--fixture")
    # A successful exit without a validation report must still fail validation.
    result = Workflow(tmp_path, runner).resume("wait", {"event": "jobs_ready"})
    assert result["status"] == "VALIDATION_FAILED"
    assert result["state"]["failures"]


def test_failed_report_cannot_reach_scientific_approval(tmp_path):
    runner = FixtureRunner(tmp_path)
    Workflow(tmp_path, runner).start("badreport", test_spec(), [task(tmp_path, passed=False)])
    result = Workflow(tmp_path, runner).resume("badreport", APPROVE)
    assert result["status"] == "VALIDATION_FAILED"
    assert result["interrupts"] == []
    with pytest.raises(ValueError, match="not waiting"):
        Workflow(tmp_path, runner).resume("badreport", APPROVE)


def test_failed_process_cannot_be_hidden_by_passing_report(tmp_path):
    runner = FixtureRunner(tmp_path)
    Workflow(tmp_path, runner).start("badexit", test_spec(), [task(tmp_path, exit_code=2)])
    result = Workflow(tmp_path, runner).resume("badexit", APPROVE)
    assert result["status"] == "FAILED"
    assert result["state"]["failures"][0]["job"]["exit_code"] == 2


def test_rejected_plan_submits_nothing(tmp_path):
    runner = FixtureRunner(tmp_path)
    Workflow(tmp_path, runner).start("reject", test_spec(), [task(tmp_path)])
    result = Workflow(tmp_path, runner).resume("reject", {**APPROVE, "approved": False})
    assert result["status"] == "REJECTED"
    assert runner.submissions == []


def test_synthetic_decision_rejected_for_research_project(tmp_path):
    runner = FixtureRunner(tmp_path)
    Workflow(tmp_path, runner).start("research", {}, [task(tmp_path)])
    with pytest.raises(ValueError, match="Synthetic approvals"):
        Workflow(tmp_path, runner).resume("research", APPROVE)
    assert Workflow(tmp_path, runner).status("research")["status"] == "AWAITING_PLAN_REVIEW"
    assert runner.submissions == []


def test_duplicate_run_and_cyclic_plan_rejected(tmp_path):
    runner = FixtureRunner(tmp_path)
    graph = Workflow(tmp_path, runner)
    graph.start("existing", test_spec(), [task(tmp_path)])
    with pytest.raises(ValueError, match="already exists"):
        graph.start("existing", test_spec(), [task(tmp_path)])
    with pytest.raises(ValueError, match="cycle"):
        graph.start("cycle", test_spec(), [
            task(tmp_path, "one", depends_on=["two"]),
            task(tmp_path, "two", depends_on=["one"]),
        ])


def test_path_escape_and_string_true_reports_rejected(tmp_path):
    runner = FixtureRunner(tmp_path)
    bad = task(tmp_path)
    bad["report_path"] = str(tmp_path.parent / "outside.json")
    with pytest.raises(ValueError, match="work directory"):
        Workflow(tmp_path, runner).start("escape", test_spec(), [bad])
    plan = task(tmp_path)
    plan["argv"] = [sys.executable, "-c", "pass"]
    Path(plan["report_path"]).write_text(json.dumps({"passed": "true", "scope": "not boolean"}))
    Workflow(tmp_path, runner).start("strict", test_spec(), [plan])
    assert Workflow(tmp_path, runner).resume("strict", APPROVE)["status"] == "VALIDATION_FAILED"


def test_deep_agent_configuration_does_not_call_model(monkeypatch, tmp_path):
    monkeypatch.delenv("HEP_MODEL", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    from hep_agent.research import configuration_status

    result = configuration_status()
    assert result["configured"] is False
    assert result["live_model_invoked"] is False
    assert "api_key" not in result
    pytest.importorskip("deepagents")
    from hep_agent.research import build_research_agent

    with pytest.raises(RuntimeError, match="MODEL_UNCONFIGURED"):
        build_research_agent(tmp_path)


def test_deep_agent_factory_uses_real_sdk_without_model_request(tmp_path, monkeypatch):
    deepagents = pytest.importorskip("deepagents")
    from langchain_core.language_models.chat_models import BaseChatModel
    from hep_agent.research import build_research_agent

    class NoNetworkChatModel(BaseChatModel):
        """Factory fixture only; any actual generation fails the test."""

        @property
        def _llm_type(self):
            return "offline_factory_fixture"

        def _generate(self, messages, stop=None, run_manager=None, **kwargs):
            raise AssertionError("This test must never invoke a language model")

        def bind_tools(self, tools, **kwargs):
            return self

    original_factory = deepagents.create_deep_agent
    supplied_tools = {}

    def capture_factory(**kwargs):
        supplied_tools.update({item.name: item for item in kwargs["tools"]})
        return original_factory(**kwargs)

    monkeypatch.setattr(deepagents, "create_deep_agent", capture_factory)
    agent = build_research_agent(tmp_path, model=NoNetworkChatModel())
    assert callable(agent.invoke)
    assert agent.get_graph().nodes
    assert "inspect_calculation" in supplied_tools
    workflow = Workflow(tmp_path, runner=object())
    before = workflow.start("factory_inspect", test_spec(), [task(tmp_path)])
    evidence = supplied_tools["inspect_calculation"].invoke({"run_id": "factory_inspect"})
    assert evidence["status"] == "AWAITING_PLAN_REVIEW"
    assert evidence["tasks"][0]["process_state"] == "NOT_SUBMITTED"
    assert evidence["live_model_invoked"] is False
    assert workflow.status("factory_inspect") == before
    # Actual SDK factory and structured inspection tool; no generation or repair.


def test_workflow_respects_outer_write_fence(tmp_path, monkeypatch):
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    monkeypatch.setenv("HEP_WRITE_ROOT", str(allowed))
    with pytest.raises(ValueError, match="HEP_WRITE_ROOT"):
        Workflow(tmp_path / "outside", runner=object())
    assert not (tmp_path / "outside").exists()


def test_stale_passing_report_is_not_new_validation(tmp_path):
    runner = FixtureRunner(tmp_path)
    plan = task(tmp_path)
    plan["argv"] = [sys.executable, "-c", "pass"]
    Path(plan["report_path"]).write_text(json.dumps({"passed": True, "scope": "old report"}))
    Workflow(tmp_path, runner).start("stale", test_spec(), [plan])
    result = Workflow(tmp_path, runner).resume("stale", APPROVE)
    assert result["status"] == "VALIDATION_FAILED"
    assert "predates" in result["state"]["failures"][0]["reason"]


def test_recovery_after_submit_ack_loss_does_not_resubmit_job(tmp_path):
    class LostAcknowledgementRunner(FixtureRunner):
        def submit(self, *args, **kwargs):
            super().submit(*args, **kwargs)
            raise RuntimeError("simulated controller failure after accepted submission")

    first_runner = LostAcknowledgementRunner(tmp_path)
    graph = Workflow(tmp_path, first_runner)
    graph.start("lostack", test_spec(), [task(tmp_path)])
    with pytest.raises(RuntimeError, match="simulated controller failure"):
        graph.resume("lostack", APPROVE)
    assert first_runner.submissions == ["lostack--fixture"]

    new_runner = FixtureRunner(tmp_path)
    recovered = Workflow(tmp_path, new_runner).recover("lostack")
    assert recovered["status"] == "AWAITING_SCIENTIFIC_REVIEW"
    assert new_runner.submissions == []
    # Recover cannot turn a pending scientific review into an approval.
    assert Workflow(tmp_path, new_runner).recover("lostack")["status"] == "AWAITING_SCIENTIFIC_REVIEW"


def test_fast_validated_branch_advances_before_unrelated_slow_job(tmp_path):
    class MixedRunner(FixtureRunner):
        def submit(self, job_id, *args, **kwargs):
            self.running = job_id.endswith("--slow")
            return super().submit(job_id, *args, **kwargs)

    runner = MixedRunner(tmp_path)
    plan = [task(tmp_path, "fast"), task(tmp_path, "slow"),
            task(tmp_path, "next", depends_on=["fast"])]
    workflow = Workflow(tmp_path, runner)
    workflow.start("branches", test_spec(), plan)
    result = workflow.resume("branches", APPROVE)
    assert result["status"] == "WAITING_JOBS"
    assert runner.submissions == ["branches--fast", "branches--slow", "branches--next"]
    assert runner.status("branches--slow")["state"] == "RUNNING"
    assert set(result["state"]["reports"]) == {"fast", "next"}


def test_failed_report_blocks_downstream_even_when_process_exits_zero(tmp_path):
    runner = FixtureRunner(tmp_path)
    workflow = Workflow(tmp_path, runner)
    workflow.start("block", test_spec(), [task(tmp_path, "first", passed=False),
                                         task(tmp_path, "next", depends_on=["first"])])
    result = workflow.resume("block", APPROVE)
    assert result["status"] == "VALIDATION_FAILED"
    assert runner.submissions == ["block--first"]
    assert runner.status("block--first")["exit_code"] == 0


def test_watch_waits_without_checkpoints_then_restarts_without_duplicate_jobs(tmp_path):
    runner = FixtureRunner(tmp_path, running=True)
    workflow = Workflow(tmp_path, runner)
    plan = task(tmp_path)
    workflow.start("watchrestart", test_spec(), [plan])
    workflow.resume("watchrestart", APPROVE)
    import sqlite3

    def checkpoint_count():
        with sqlite3.connect(tmp_path / "state/workflow.sqlite") as connection:
            return connection.execute("select count(*) from checkpoints").fetchone()[0]

    before = checkpoint_count()
    paused = workflow.watch("watchrestart", timeout_seconds=.03, poll_interval=.01)
    assert paused["status"] == "WAITING_JOBS"
    assert paused["watch_timed_out"] is True
    assert checkpoint_count() == before
    Path(plan["report_path"]).write_text(json.dumps({"passed": True, "scope": "watch fixture"}))
    runner.complete("watchrestart--fixture")

    restarted_runner = FixtureRunner(tmp_path)
    result = Workflow(tmp_path, restarted_runner).watch("watchrestart", timeout_seconds=1, poll_interval=.01)
    assert result["status"] == "AWAITING_SCIENTIFIC_REVIEW"
    assert runner.submissions == ["watchrestart--fixture"]
    assert restarted_runner.submissions == []
    assert "scientific_review" not in result["state"]


def test_watch_never_supplies_human_decisions(tmp_path):
    runner = FixtureRunner(tmp_path)
    workflow = Workflow(tmp_path, runner)
    workflow.start("watchreview", test_spec(), [task(tmp_path)])
    assert workflow.watch("watchreview", timeout_seconds=1)["status"] == "AWAITING_PLAN_REVIEW"
    assert runner.submissions == []


def test_timeout_retry_uses_new_output_and_preserves_verified_upstream(tmp_path):
    runner = TimeoutFixtureRunner(tmp_path)
    workflow = Workflow(tmp_path, runner)
    born = task(tmp_path, "born")
    output = tmp_path / "solver_output"
    code = (
        "import json,pathlib,sys,time; out=pathlib.Path(sys.argv[1]); out.mkdir(); "
        "assert pathlib.Path(sys.argv[2]).is_file(); (out/'partial.txt').write_text('started'); "
        "time.sleep(1.1); (out/'report.json').write_text(json.dumps({'passed':True,'scope':'retry fixture'}))"
    )
    solver = {"task_id": "solver", "argv": [sys.executable, "-c", code, str(output), born["report_path"]],
              "cwd": str(tmp_path), "report_path": str(output / "report.json"), "output_dir": str(output),
              "depends_on": ["born"], "timeout_seconds": 1}
    workflow.start("retrytimeout", test_spec(), [born, solver])
    failed = workflow.resume("retrytimeout", APPROVE)
    assert failed["status"] == "FAILED"
    assert failed["state"]["reports"]["born"]["passed"] is True
    assert runner.status("retrytimeout--solver")["exit_code"] == 124
    assert (output / "partial.txt").is_file()

    with pytest.raises(ValueError):
        workflow.retry_task("retrytimeout", "solver", timeout_seconds=0)
    assert workflow.status("retrytimeout")["state"]["attempts"]["solver"] == 1

    retried = workflow.retry_task("retrytimeout", "solver", timeout_seconds=180, reason="increase execution time only")
    assert retried["status"] == "AWAITING_SCIENTIFIC_REVIEW"
    assert runner.submissions == ["retrytimeout--born", "retrytimeout--solver", "retrytimeout--solver--attempt-2"]
    assert retried["state"]["attempts"] == {"born": 1, "solver": 2}
    assert retried["state"]["plan_review"] == failed["state"]["plan_review"]
    assert "scientific_review" not in retried["state"]
    revised = next(item for item in retried["state"]["plan"] if item["task_id"] == "solver")
    assert revised["timeout_seconds"] == 180
    assert revised["argv"][:3] == solver["argv"][:3]
    assert revised["argv"][-1] == born["report_path"]
    assert Path(revised["output_dir"]) == tmp_path / "runs/retrytimeout/attempts/solver/0002"
    assert Path(revised["report_path"]).is_file()
    assert runner.status("retrytimeout--solver")["exit_code"] == 124
    assert len(retried["state"]["retry_history"]) == 1
    assert retried["state"]["retry_history"][0]["previous_job_id"] == "retrytimeout--solver"
    with pytest.raises(ValueError, match="failed run"):
        workflow.retry_task("retrytimeout", "solver", timeout_seconds=180)
    assert len(runner.submissions) == 3


def test_retry_rejects_legacy_task_without_private_output_dir(tmp_path):
    runner = FixtureRunner(tmp_path)
    workflow = Workflow(tmp_path, runner)
    workflow.start("legacyretry", test_spec(), [task(tmp_path, exit_code=7)])
    assert workflow.resume("legacyretry", APPROVE)["status"] == "FAILED"
    with pytest.raises(ValueError, match="private output_dir"):
        workflow.retry_task("legacyretry", "fixture", timeout_seconds=180)
    assert runner.submissions == ["legacyretry--fixture"]


def timeout_policy_task(root, *, retry_seconds=180, delay=1.1, passed=True, exit_code=0):
    output = root / "solver_output"
    report = json.dumps({"passed": passed, "scope": "deterministic retry-policy fixture"})
    code = (
        "import pathlib,sys,time; out=pathlib.Path(sys.argv[1]); out.mkdir(); "
        f"time.sleep({delay!r}); (out/'report.json').write_text({report!r}); raise SystemExit({exit_code})"
    )
    return {"task_id": "solver", "argv": [sys.executable, "-c", code, str(output)],
            "cwd": str(root), "report_path": str(output / "report.json"), "output_dir": str(output),
            "timeout_seconds": 1, "timeout_retry_seconds": retry_seconds, "max_timeout_retries": 1}


def test_one_watch_recovers_configured_timeout_without_repeating_upstream(tmp_path):
    runner = TimeoutFixtureRunner(tmp_path)
    workflow = Workflow(tmp_path, runner)
    solver = {**timeout_policy_task(tmp_path), "depends_on": ["born"]}
    workflow.start("autotimeout", test_spec(), [task(tmp_path, "born"), solver])
    assert workflow.resume("autotimeout", APPROVE)["status"] == "FAILED"
    # An exhausted watcher budget must not launch another attempt.
    assert workflow.watch("autotimeout", timeout_seconds=0)["watch_timed_out"] is True
    assert runner.submissions == ["autotimeout--born", "autotimeout--solver"]

    result = workflow.watch("autotimeout", timeout_seconds=10, poll_interval=.01)
    assert result["status"] == "AWAITING_SCIENTIFIC_REVIEW"
    assert runner.submissions == ["autotimeout--born", "autotimeout--solver", "autotimeout--solver--attempt-2"]
    assert result["state"]["attempts"] == {"born": 1, "solver": 2}
    assert result["state"]["retry_history"][0]["reason"] == "configured timeout retry"
    assert "scientific_review" not in result["state"]


@pytest.mark.parametrize("case", ["budget_exhausted", "scientific_failure", "program_exit_124"])
def test_timeout_policy_stops_at_budget_or_non_timeout_failure(tmp_path, case):
    runner = TimeoutFixtureRunner(tmp_path)
    workflow = Workflow(tmp_path, runner)
    settings = {
        "budget_exhausted": {"retry_seconds": 1},
        "scientific_failure": {"delay": 0, "passed": False},
        "program_exit_124": {"delay": 0, "exit_code": 124},
    }[case]
    workflow.start("policy_stop", test_spec(), [timeout_policy_task(tmp_path, **settings)])
    workflow.resume("policy_stop", APPROVE)
    result = workflow.watch("policy_stop", timeout_seconds=10, poll_interval=.01)
    assert result["status"] == ("VALIDATION_FAILED" if case == "scientific_failure" else "FAILED")
    expected_attempts = 2 if case == "budget_exhausted" else 1
    assert len(runner.submissions) == expected_attempts
    assert result["state"]["attempts"]["solver"] == expected_attempts
    assert len(result["state"]["retry_history"]) == expected_attempts - 1


def test_retry_reconnects_direct_downstream_to_new_boundary_data(tmp_path):
    runner = TimeoutFixtureRunner(tmp_path)
    workflow = Workflow(tmp_path, runner)
    born = task(tmp_path, "born")
    boundary_output = tmp_path / "boundary_output"
    boundary_code = (
        "import pathlib,sys,json,time; out=pathlib.Path(sys.argv[1]); out.mkdir(); (out/'work').mkdir(); "
        "(out/'work/constant.txt').write_text('7'); "
        "(out/'report.json').write_text(json.dumps({'passed':True,'scope':'partial fixture; process must also succeed','seed':[0,0]})); "
        "time.sleep(1.1); "
        "(out/'report.json').write_text(json.dumps({'passed':True,'scope':'completed boundary fixture','seed':[2,3]}))"
    )
    boundary = {"task_id": "boundary", "argv": [sys.executable, "-c", boundary_code, str(boundary_output)],
                "cwd": str(tmp_path), "output_dir": str(boundary_output), "report_path": str(boundary_output / "report.json"),
                "depends_on": ["born"], "timeout_seconds": 1}
    grid_output = tmp_path / "grid_output"
    grid_code = (
        "import pathlib,sys,json,os; seed=pathlib.Path(sys.argv[1]); out=pathlib.Path(sys.argv[2]); out.mkdir(); "
        "work=pathlib.Path(os.environ['BOUNDARY_WORK']); "
        "value=sum(json.loads(seed.read_text())['seed'])+int((work/'constant.txt').read_text()); "
        "(out/'report.json').write_text(json.dumps({'passed':value==12,'scope':'dependent data fixture','value':value,"
        "'seed_report':str(seed),'boundary_work':str(work)}))"
    )
    grid = {"task_id": "grid", "argv": [sys.executable, "-c", grid_code, boundary["report_path"], str(grid_output)],
            "cwd": str(tmp_path), "output_dir": str(grid_output), "report_path": str(grid_output / "report.json"),
            "depends_on": ["boundary"], "env": {"BOUNDARY_WORK": str(boundary_output / "work"),
                                                 "NOTE": "Text mentioning " + str(boundary_output)}}
    workflow.start("retry_data", test_spec(), [born, boundary, grid])
    failed = workflow.resume("retry_data", APPROVE)
    assert failed["status"] == "FAILED"
    born_mtime = Path(born["report_path"]).stat().st_mtime_ns
    assert json.loads(Path(boundary["report_path"]).read_text())["seed"] == [0, 0]
    assert "retry_data--grid" not in runner.submissions

    retried = workflow.retry_task("retry_data", "boundary", timeout_seconds=180)
    assert retried["status"] == "AWAITING_SCIENTIFIC_REVIEW"
    assert runner.submissions == ["retry_data--born", "retry_data--boundary", "retry_data--boundary--attempt-2", "retry_data--grid"]
    assert Path(born["report_path"]).stat().st_mtime_ns == born_mtime
    new_boundary = tmp_path / "runs/retry_data/attempts/boundary/0002"
    report = retried["state"]["reports"]["grid"]
    assert report["value"] == 12
    assert report["seed_report"] == str(new_boundary / "report.json")
    assert report["boundary_work"] == str(new_boundary / "work")
    assert json.loads(Path(boundary["report_path"]).read_text())["seed"] == [0, 0]
    revised_grid = next(item for item in retried["state"]["plan"] if item["task_id"] == "grid")
    assert revised_grid["output_dir"] == grid["output_dir"]
    assert revised_grid["env"]["NOTE"] == grid["env"]["NOTE"]
    assert retried["state"]["retry_history"][0]["downstream_inputs_relocated"] == ["grid"]


@pytest.mark.parametrize("failed_task", ["one_loop", "grid"])
def test_connected_preset_assembly_consumes_retried_input_without_rerunning_upstream(tmp_path, failed_task):
    (tmp_path / "config").mkdir()
    (tmp_path / "config/tools.json").write_text(json.dumps({"default_cpu_ids": [100]}))
    run_id = "connected_retry_" + failed_task
    spec, plan = create_plan(tmp_path, run_id, "connected")
    assert [item["task_id"] for item in plan] == ["ew_born", "one_loop", "boundary", "grid", "assembly"]
    assert plan[-1]["depends_on"] == ["one_loop", "grid"]
    assert plan[-1]["timeout_seconds"] == 180 and plan[-1]["cpu_ids"] == [100]
    assert plan[3]["resume_from_arg"] == "--resume-from"
    assert plan[3].get("max_timeout_retries", 0) == 0
    assert not Path(plan[-1]["output_dir"]).exists()
    argv = plan[-1]["argv"]
    assert argv[argv.index("--h6-report") + 1] == plan[1]["report_path"]
    assert argv[argv.index("--grid-report") + 1] == plan[3]["report_path"]
    assert "--h6-generated" not in argv and "--grid-work" not in argv

    # Keep the preset's actual argument paths and dependency graph, but replace
    # physics executables with explicit file-producing fixtures for this test.
    producer = (
        "import argparse,json,pathlib,time; p=argparse.ArgumentParser(); "
        "p.add_argument('--output');p.add_argument('--value',type=int);p.add_argument('--delay',type=float); "
        "a,_=p.parse_known_args();out=pathlib.Path(a.output);out.mkdir(exist_ok=True); "
        "r=out/'report.json';r.write_text(json.dumps({'passed':True,'scope':'partial data fixture','value':0})); "
        "time.sleep(a.delay);r.write_text(json.dumps({'passed':True,'scope':'completed data fixture','value':a.value}))"
    )
    assembly = (
        "import argparse,json,pathlib;p=argparse.ArgumentParser(); "
        "p.add_argument('--output');p.add_argument('--h6-report');p.add_argument('--grid-report'); "
        "a,_=p.parse_known_args();h6=json.loads(pathlib.Path(a.h6_report).read_text()); "
        "grid=json.loads(pathlib.Path(a.grid_report).read_text());out=pathlib.Path(a.output);out.mkdir(); "
        "value=h6['value']+grid['value'];(out/'report.json').write_text(json.dumps({"
        "'passed':value==12,'scope':'connected preset data fixture','value':value,"
        "'h6_report':a.h6_report,'grid_report':a.grid_report}))"
    )
    values = {"ew_born": 1, "one_loop": 7, "boundary": 9, "grid": 5}
    for item in plan:
        task_id = item["task_id"]
        if task_id == "assembly":
            item["argv"] = [sys.executable, "-c", assembly] + item["argv"][2:]
        else:
            arguments = ["--output", item["output_dir"]] if task_id == "ew_born" else item["argv"][2:]
            item["argv"] = [sys.executable, "-c", producer] + arguments + [
                "--value", str(values[task_id]), "--delay", "1.1" if task_id == failed_task else "0"]
        if task_id == failed_task:
            item["timeout_seconds"] = 1
    spec["scope"] = "Unit fixture for connected preset paths; no physics execution"
    runner = TimeoutFixtureRunner(tmp_path)
    workflow = Workflow(tmp_path, runner)
    workflow.start(run_id, spec, plan)
    failed = workflow.resume(run_id, APPROVE)
    assert failed["status"] == "FAILED"
    assert f"{run_id}--assembly" not in runner.submissions
    mtimes = {item["task_id"]: Path(item["report_path"]).stat().st_mtime_ns
              for item in plan if item["task_id"] in failed["state"]["reports"]}

    result = workflow.retry_task(run_id, failed_task, timeout_seconds=180)
    assert result["status"] == "AWAITING_SCIENTIFIC_REVIEW"
    assert result["state"]["reports"]["assembly"]["value"] == 12
    retried_report = tmp_path / "runs" / run_id / "attempts" / failed_task / "0002/report.json"
    key = "h6_report" if failed_task == "one_loop" else "grid_report"
    assert result["state"]["reports"]["assembly"][key] == str(retried_report)
    assert result["state"]["retry_history"][0]["downstream_inputs_relocated"] == ["assembly"]
    for item in plan:
        if item["task_id"] in mtimes:
            assert Path(item["report_path"]).stat().st_mtime_ns == mtimes[item["task_id"]]
            assert runner.submissions.count(f"{run_id}--{item['task_id']}") == 1


class RecordingCpuRunner(FixtureRunner):
    """Records exact cpu_ids submitted for every job_id."""

    def __init__(self, root):
        super().__init__(root)
        self.cpu_by_job: dict[str, list[int] | None] = {}

    def submit(self, job_id, argv, cwd, env=None, timeout_seconds=120, cpu_ids=None):
        self.cpu_by_job[job_id] = list(cpu_ids) if cpu_ids is not None else None
        return super().submit(job_id, argv, cwd, env=env, timeout_seconds=timeout_seconds, cpu_ids=cpu_ids)


def test_retry_task_accepts_runtime_cpu_ids_override(tmp_path):
    runner = RecordingCpuRunner(tmp_path)
    out_dir = tmp_path / "runs/cpu_retry/step1"
    out_dir.mkdir(parents=True)
    report = out_dir / "report.json"
    code = (
        "import json, pathlib, sys; "
        "out = pathlib.Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True); "
        "ok = '0002' in str(out); "
        "(out / 'report.json').write_text(json.dumps({'passed': ok, 'scope': 'cpu retry fixture'})); "
        "raise SystemExit(0 if ok else 1)"
    )
    plan = [{
        "task_id": "step1",
        "argv": [sys.executable, "-c", code, str(out_dir)],
        "cwd": str(out_dir),
        "output_dir": str(out_dir),
        "report_path": str(report),
        "depends_on": [],
        "cpu_ids": [0, 1],
    }]
    wf = Workflow(tmp_path, runner)
    wf.start("cpu_retry", test_spec(), plan)
    failed = wf.resume("cpu_retry", APPROVE)
    assert failed["status"] == "FAILED"
    assert runner.cpu_by_job["cpu_retry--step1"] == [0, 1]

    retried = wf.retry_task("cpu_retry", "step1", cpu_ids=[10, 11, 12, 13], reason="expand to 4 idle CPUs")
    assert retried["status"] == "AWAITING_SCIENTIFIC_REVIEW"
    assert runner.cpu_by_job["cpu_retry--step1--attempt-2"] == [10, 11, 12, 13]
    hist = retried["state"]["retry_history"][-1]
    assert hist["previous_cpu_ids"] == [0, 1]
    assert hist["cpu_ids"] == [10, 11, 12, 13]


def test_resume_task_review_allows_unsubmitted_downstream_cpu_reallocation(tmp_path):
    runner = RecordingCpuRunner(tmp_path)
    t1 = {**task(tmp_path, "stage2"), "requires_review": True, "cpu_ids": [0, 1]}
    t2 = {**task(tmp_path, "stage3", depends_on=["stage2"]), "cpu_ids": [0, 1]}
    wf = Workflow(tmp_path, runner)
    wf.start("gate2_cpu", test_spec(), [t1, t2])
    paused = wf.resume("gate2_cpu", APPROVE)
    assert paused["status"] == "AWAITING_TASK_REVIEW"
    assert runner.cpu_by_job == {"gate2_cpu--stage2": [0, 1]}

    with pytest.raises(ValueError, match="already-submitted"):
        wf.resume("gate2_cpu", APPROVE, task_cpu_ids={"stage2": [4, 5]})

    # Still paused at Gate 2 after rejected reallocation!
    still_paused = wf.status("gate2_cpu")
    assert still_paused["status"] == "AWAITING_TASK_REVIEW"
    assert "gate2_cpu--stage3" not in runner.cpu_by_job

    resumed = wf.resume(
        "gate2_cpu",
        APPROVE,
        task_cpu_ids={"stage3": [20, 21, 22, 23]},
        cpu_reason="64-core 2L scale-up at Gate 2 release",
    )
    assert resumed["status"] == "AWAITING_SCIENTIFIC_REVIEW"
    assert runner.cpu_by_job["gate2_cpu--stage3"] == [20, 21, 22, 23]
    assert resumed["state"]["retry_history"][-1]["kind"] == "cpu_reallocation_on_resume"
