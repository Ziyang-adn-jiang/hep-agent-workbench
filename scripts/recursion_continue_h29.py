#!/usr/bin/env python3
"""Continue the recorded H29 checkpoint and repeat the delayed-ACK experiment."""

import importlib.util
import json
import os
from pathlib import Path
import time
import traceback

from hep_agent.paths import Workspace, atomic_json
from hep_agent.workflow import Workflow


ROOT = Path('/mnt/WG1/ziyanghuang/agent_build')


def main():
    workspace = Workspace(ROOT)
    os.environ.update(workspace.environment())
    os.sched_setaffinity(0, [100])
    directory = workspace.writable('experiments/20261030_3h')
    destination = directory / 'H29_after_fix.json'
    if destination.exists():
        raise SystemExit('After-fix evidence exists; retain it')
    spec = importlib.util.spec_from_file_location('h29_probe', directory / 'H29_recursion_probe.py')
    probe = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(probe)
    original = json.loads((directory / 'H29_real_recursion.json').read_text())
    old = next(case for case in original['cases'] if case['late_ack'])
    run_id = old['run_id']
    runner = probe.LateAckRunner(ROOT)
    workflow = Workflow(ROOT, runner)
    before = workflow.status(run_id)
    saved = {path: path.read_text() for job_id in before['state']['jobs'].values()
             for path in [ROOT / 'jobs' / job_id / 'result.json', ROOT / 'jobs' / job_id / 'launcher.json']}
    error = None
    started = time.monotonic()
    try:
        workflow.recover(run_id)
        workflow.watch(run_id, timeout_seconds=120, poll_interval=.01)
    except Exception as exc:
        error = {'type': type(exc).__name__, 'message': str(exc), 'traceback': traceback.format_exc()}
    after = workflow.status(run_id)
    recovery = {'run_id': run_id, 'elapsed_seconds': time.monotonic() - started,
                'before_jobs': len(before['state']['jobs']), 'before_reports': len(before['state']['reports']),
                'after_jobs': len(after['state']['jobs']), 'after_reports': len(after['state']['reports']),
                'jobs_on_disk': len(list((ROOT / 'jobs').glob(run_id + '--*'))),
                'old_result_and_launcher_records_unchanged': all(path.read_text() == text for path, text in saved.items()),
                'status': after['status'], 'error': error,
                'all_jobs_succeeded': all(runner.status(job_id)['state'] == 'SUCCEEDED'
                                          for job_id in after['state']['jobs'].values()),
                'scientific_review': after['state'].get('scientific_review')}
    print(json.dumps({'recovery': recovery}, indent=2), flush=True)
    fresh = probe.run_case(ROOT, time.strftime('h29_%Y%m%d_%H%M%S_fresh64late', time.gmtime()), 64, True)
    passed = (error is None and recovery['status'] == 'AWAITING_SCIENTIFIC_REVIEW'
              and recovery['after_jobs'] == recovery['after_reports'] == recovery['jobs_on_disk'] == 64
              and recovery['old_result_and_launcher_records_unchanged'] and recovery['all_jobs_succeeded']
              and fresh['error'] is None and fresh['workflow_status'] == 'AWAITING_SCIENTIFIC_REVIEW'
              and fresh['jobs_on_disk'] == fresh['validated_reports'] == 64 and fresh['all_submitted_jobs_succeeded'])
    report = {'passed': passed, 'scope': 'Real confined jobs; delayed submit ACK only; no final scientific approval',
              'recursion_limit': 100, 'recovery': recovery, 'fresh': fresh}
    atomic_json(destination, report)
    print(json.dumps({'passed': passed, 'evidence': str(destination)}), flush=True)
    return 0 if passed else 1


if __name__ == '__main__':
    raise SystemExit(main())
