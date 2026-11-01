"""Real processes test checkpoint transport, without claiming physics validity."""

import json
from pathlib import Path
import sys

import pytest

from hep_agent.workflow import Workflow


pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="Real server worker integration")
APPROVE = {"approved": True, "reviewer": "test_harness", "note": "synthetic checkpoint integration test"}


def checkpoint_plan(root, pieces):
    adapter = root / "checkpoint_adapter.py"
    adapter.write_text('''import argparse, json, time
from pathlib import Path
p=argparse.ArgumentParser()
p.add_argument('--output', type=Path)
p.add_argument('--seed-report', type=Path)
p.add_argument('--pieces', type=int)
p.add_argument('--resume-from', type=Path)
a=p.parse_args()
a.output.mkdir()
seed=json.loads(a.seed_report.read_text())['seed']
done=[]
if a.resume_from:
    checkpoint=json.loads((a.resume_from/'checkpoint.json').read_text())
    assert checkpoint['seed'] == seed
    done=checkpoint['completed']
done.append(len(done)+1)
(a.output/'checkpoint.json').write_text(json.dumps({'seed':seed,'completed':done}))
if len(done) < a.pieces:
    time.sleep(30)
assert done == list(range(1,a.pieces+1))
(a.output/'report.json').write_text(json.dumps({
    'passed':True,'scope':'checkpoint data-flow fixture; no physics claim',
    'seed':seed,'completed':done,'resume_from':str(a.resume_from)}))
''')
    upstream = root / "seed"
    numeric = root / "numeric"
    downstream = root / "consumer"
    seed_code = (
        "import json,pathlib,sys; o=pathlib.Path(sys.argv[1]);o.mkdir();"
        "(o/'report.json').write_text(json.dumps({'passed':True,'scope':'seed fixture','seed':1729}))"
    )
    consumer_code = (
        "import json,pathlib,sys; source=pathlib.Path(sys.argv[1]);data=json.loads(source.read_text());"
        f"assert data['completed']==list(range(1,{pieces + 1}));assert data['seed']==1729;"
        "o=pathlib.Path(sys.argv[2]);o.mkdir();"
        "(o/'report.json').write_text(json.dumps({'passed':True,'scope':'consumed resumed fixture',"
        "'input_report':str(source),'completed':data['completed']}))"
    )
    return [
        {"task_id": "seed", "argv": [sys.executable, "-c", seed_code, str(upstream)],
         "cwd": str(root), "output_dir": str(upstream), "report_path": str(upstream / "report.json")},
        {"task_id": "numeric", "argv": [sys.executable, str(adapter), "--output", str(numeric),
                                        "--seed-report", str(upstream / "report.json"), "--pieces", str(pieces)],
         "cwd": str(root), "output_dir": str(numeric), "report_path": str(numeric / "report.json"),
         "depends_on": ["seed"], "timeout_seconds": 1, "resume_from_arg": "--resume-from"},
        {"task_id": "consumer", "argv": [sys.executable, "-c", consumer_code, str(numeric / "report.json"), str(downstream)],
         "cwd": str(root), "output_dir": str(downstream), "report_path": str(downstream / "report.json"),
         "depends_on": ["numeric"]},
    ]


def test_watch_timeout_resumes_checkpoint_and_relocates_downstream(tmp_path):
    plan = checkpoint_plan(tmp_path, 2)
    plan[1].update(timeout_retry_seconds=10, max_timeout_retries=1)
    workflow = Workflow(tmp_path)
    workflow.start("auto_resume", {"execution_mode": "integration_test"}, plan)
    workflow.resume("auto_resume", APPROVE)
    result = workflow.watch("auto_resume", timeout_seconds=20, poll_interval=.02)
    assert result["status"] == "AWAITING_SCIENTIFIC_REVIEW"
    state = result["state"]
    resumed = tmp_path / "runs/auto_resume/attempts/numeric/0002"
    assert state["reports"]["numeric"]["completed"] == [1, 2]
    assert state["reports"]["numeric"]["resume_from"] == str(tmp_path / "numeric")
    assert state["reports"]["consumer"]["input_report"] == str(resumed / "report.json")
    assert state["retry_history"][0]["resume_from"] == str(tmp_path / "numeric")
    assert state["retry_history"][0]["downstream_inputs_relocated"] == ["consumer"]
    assert state["attempts"] == {"seed": 1, "numeric": 2, "consumer": 1}
    assert len(list((tmp_path / "jobs").glob("auto_resume--seed*"))) == 1
    # Reconnecting after completion cannot rerun either task or reuse a new source.
    assert Workflow(tmp_path).watch("auto_resume", timeout_seconds=.1)["state"]["jobs"] == state["jobs"]


def test_repeated_retry_reads_immediate_previous_attempt_without_duplicate_flag(tmp_path):
    plan = checkpoint_plan(tmp_path, 3)
    workflow = Workflow(tmp_path)
    workflow.start("repeat_resume", {"execution_mode": "integration_test"}, plan)
    workflow.resume("repeat_resume", APPROVE)
    first = workflow.watch("repeat_resume", timeout_seconds=20, poll_interval=.02)
    assert first["status"] == "FAILED"
    assert first["state"]["job_states"]["numeric"]["exit_code"] == 124
    seed_mtime = Path(plan[0]["report_path"]).stat().st_mtime_ns
    workflow.retry_task("repeat_resume", "numeric", timeout_seconds=1)
    second = workflow.watch("repeat_resume", timeout_seconds=20, poll_interval=.02)
    assert second["status"] == "FAILED"
    assert second["state"]["job_states"]["numeric"]["exit_code"] == 124
    workflow.retry_task("repeat_resume", "numeric", timeout_seconds=10)
    result = workflow.watch("repeat_resume", timeout_seconds=20, poll_interval=.02)
    assert result["status"] == "AWAITING_SCIENTIFIC_REVIEW"
    state = result["state"]
    task = next(item for item in state["plan"] if item["task_id"] == "numeric")
    previous = tmp_path / "runs/repeat_resume/attempts/numeric/0002"
    latest = tmp_path / "runs/repeat_resume/attempts/numeric/0003"
    assert task["argv"].count("--resume-from") == 1
    assert task["argv"][task["argv"].index("--resume-from") + 1] == str(previous)
    assert state["reports"]["numeric"]["completed"] == [1, 2, 3]
    assert state["reports"]["numeric"]["resume_from"] == str(previous)
    assert state["reports"]["consumer"]["input_report"] == str(latest / "report.json")
    assert [item["resume_from"] for item in state["retry_history"]] == [str(tmp_path / "numeric"), str(previous)]
    assert Path(plan[0]["report_path"]).stat().st_mtime_ns == seed_mtime
    assert len(list((tmp_path / "jobs").glob("repeat_resume--seed*"))) == 1
