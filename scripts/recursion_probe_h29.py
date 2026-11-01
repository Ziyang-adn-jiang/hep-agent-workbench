#!/usr/bin/env python3
"""One-off real-process recursion experiment; no HEP validation claims."""

import json
import os
from pathlib import Path
import sys
import time
import traceback

from hep_agent.paths import Workspace, atomic_json
from hep_agent.runner import JobRunner
from hep_agent.workflow import Workflow


ROOT = Path('/mnt/WG1/ziyanghuang/agent_build')


class LateAckRunner(JobRunner):
    """Real executor, returning its acknowledgement after actual completion."""

    def submit(self, *args, **kwargs):
        super().submit(*args, **kwargs)
        return self.wait(args[0], timeout_seconds=15)


def run_case(root, run_id, count, late_ack):
    runner = LateAckRunner(root) if late_ack else JobRunner(root)
    workflow = Workflow(root, runner=runner)
    plan = []
    code = (
        "import pathlib,json,sys,os; out=pathlib.Path(sys.argv[1]);out.mkdir();"
        "(out/'report.json').write_text(json.dumps({'passed':True,"
        "'scope':'tiny real-process controller experiment; no physics validation',"
        "'cpu_ids':sorted(os.sched_getaffinity(0))}))"
    )
    for index in range(count):
        task_id = f'task_{index:03d}'
        output = root / 'runs' / run_id / task_id
        plan.append({'task_id': task_id, 'argv': [sys.executable, '-c', code, str(output)],
                     'cwd': str(root), 'output_dir': str(output), 'report_path': str(output / 'report.json'),
                     'cpu_ids': [100], 'timeout_seconds': 10})
    started = time.monotonic()
    error = None
    phase = 'start'
    try:
        workflow.start(run_id, {'execution_mode': 'integration_test', 'max_concurrent_tasks': 1,
                                'scope': 'H29 controller-scale experiment, no scientific approval'}, plan)
        phase = 'plan_approval'
        workflow.resume(run_id, {'approved': True, 'reviewer': 'test_harness',
                                 'note': 'Synthetic timing experiment only'})
        phase = 'watch'
        workflow.watch(run_id, timeout_seconds=120, poll_interval=.01)
    except Exception as exc:
        error = {'type': type(exc).__name__, 'message': str(exc), 'phase': phase,
                 'traceback': traceback.format_exc()}
    snapshot = workflow.status(run_id)
    jobdirs = sorted((root / 'jobs').glob(run_id + '--*'))
    states = [runner.wait(path.name, timeout_seconds=15) for path in jobdirs]
    summary = {'run_id': run_id, 'requested_tasks': count, 'late_ack': late_ack,
               'elapsed_seconds': time.monotonic() - started, 'error': error,
               'workflow_status': snapshot['status'], 'next': snapshot['next'],
               'jobs_on_disk': len(jobdirs), 'jobs_in_graph': len(snapshot['state'].get('jobs', {})),
               'validated_reports': len(snapshot['state'].get('reports', {})),
               'passing_reports_on_disk': sum(json.loads(Path(task['report_path']).read_text()).get('passed') is True
                                              for task in plan if Path(task['report_path']).is_file()),
               'all_submitted_jobs_succeeded': all(item['state'] == 'SUCCEEDED' for item in states),
               'job_states': {item['job_id']: item['state'] for item in states},
               'plan_review': snapshot['state'].get('plan_review'),
               'scientific_review': snapshot['state'].get('scientific_review')}
    print(json.dumps({key: value for key, value in summary.items()
                      if key not in {'job_states', 'plan_review', 'error'}}, indent=2), flush=True)
    if error:
        print(json.dumps({'error_type': error['type'], 'error_phase': error['phase']}), flush=True)
    return summary


def main():
    if ROOT.resolve() != ROOT:
        raise SystemExit('Expected designated workspace')
    workspace = Workspace(ROOT)
    os.environ.update(workspace.environment())
    os.sched_setaffinity(0, [100])
    evidence = workspace.writable('experiments/20261030_3h/H29_real_recursion.json')
    if evidence.exists():
        raise SystemExit('Evidence exists; retain it and choose a new experiment')
    prefix = time.strftime('h29_%Y%m%d_%H%M%S', time.gmtime())
    cases = [run_case(ROOT, prefix + '_normal32', 32, False),
             run_case(ROOT, prefix + '_late64', 64, True)]
    report = {'scope': 'Actual confined workers; only submission ACK timing is experimentally delayed',
              'production_workflow_changed': False, 'cpu_ids': [100], 'cases': cases,
              'recursion_risk_reproduced': any(case['error'] and case['error']['type'] == 'GraphRecursionError'
                                             for case in cases)}
    atomic_json(evidence, report)
    print(json.dumps({'evidence': str(evidence), 'recursion_risk_reproduced': report['recursion_risk_reproduced']}), flush=True)


if __name__ == '__main__':
    main()
