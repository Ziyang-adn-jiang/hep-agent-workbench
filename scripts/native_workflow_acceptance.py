#!/usr/bin/env python3
"""Explicit integration test: real native workflow, synthetic test-only gates.

Runs on one logical CPU through Workflow/JobRunner. Reconstructs the controller
between watches to check durable reconnect. It cannot approve a research run.
"""
import argparse
import json
from pathlib import Path
import time

from hep_agent.cli import compact
from hep_agent.native_recipe import compile_native_run, NativeBBbarInput
from hep_agent.paths import atomic_json
from hep_agent.web_service import Workbench
from hep_agent.workflow import Workflow


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--run-id', required=True)
    parser.add_argument('--cpu', type=int, default=103)
    args = parser.parse_args()
    root = args.root.resolve()
    run = root / 'runs' / args.run_id
    if not run.exists():
        compile_native_run(root, execution_mode='integration_test', run_id=args.run_id, cpu_ids=[args.cpu])
    spec = json.loads((run / 'spec.json').read_text())
    if spec['execution_mode'] != 'integration_test':
        raise ValueError('This test driver cannot supply human decisions to a research run')
    service = Workbench(root)
    service.create(NativeBBbarInput(title='bb̄ 原生链路 · 自动化验收').model_dump(),
                   execution_mode='integration_test', run_id=args.run_id)
    path = run / 'integration_acceptance.json'
    evidence = json.loads(path.read_text()) if path.exists() else {
        'run_id': args.run_id, 'execution_mode': 'integration_test',
        'human_scientific_acceptance': False, 'events': [], 'reconnections': 0}
    deadline = time.monotonic() + 1800
    while time.monotonic() < deadline:
        workflow = Workflow(root)
        state = workflow.status(args.run_id)
        if evidence.get('last_status') != state['status'] or evidence.get('jobs') != state['state'].get('jobs'):
            evidence['events'].append({'status': state['status'], 'jobs': state['state'].get('jobs'),
                                       'pending': compact(state)['pending']})
            print(json.dumps(evidence['events'][-1]), flush=True)
        evidence.update(last_status=state['status'], jobs=state['state'].get('jobs'))
        atomic_json(path, evidence)
        if state['status'] in {'AWAITING_PLAN_REVIEW', 'AWAITING_TASK_REVIEW', 'AWAITING_SCIENTIFIC_REVIEW'}:
            workflow.resume(args.run_id, {'approved': True, 'reviewer': 'test_harness',
                'note': 'Explicit integration_test approval to test the workflow only; not human scientific acceptance.'})
        elif state['status'] == 'WAITING_JOBS' or state.get('next'):
            workflow.watch(args.run_id, timeout_seconds=20, poll_interval=1)
            evidence['reconnections'] += 1
        else:
            break
    final = Workflow(root).status(args.run_id)
    evidence['final'] = compact(final)
    evidence['passed'] = final['status'] == 'TEST_COMPLETE'
    evidence['check_count'] = sum(len(r.get('checks', [])) for r in final['state'].get('reports', {}).values())
    atomic_json(path, evidence)
    print(json.dumps({'passed': evidence['passed'], 'status': final['status'], 'evidence': str(path)}), flush=True)
    return 0 if evidence['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
