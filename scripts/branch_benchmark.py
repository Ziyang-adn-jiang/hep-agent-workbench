#!/usr/bin/env python3
"""Real-process scheduling experiment; synthetic timings, no physics claims."""
import argparse
import json
import sys
from pathlib import Path

from hep_agent.paths import Workspace, atomic_json
from hep_agent.workflow import Workflow


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root', default='/mnt/WG1/ziyanghuang/agent_build')
    p.add_argument('--prefix', required=True)
    args = p.parse_args()
    workspace = Workspace(args.root)
    root = workspace.root
    evidence = workspace.directory('experiments/20261030_3h')
    results = {}
    for mode in ['barrier_reference', 'ready_branch', 'bad_report']:
        run_id = f'{args.prefix}_{mode}'
        output = workspace.writable(Path('runs') / run_id)
        output.mkdir()  # Each experimental attempt retains its own evidence.
        def task(name, delay, dependencies=(), passed=True):
            report = output / f'{name}.json'
            code = (
                'import time,json\nfrom pathlib import Path\n'
                f'start=time.time();time.sleep({delay!r})\n'
                f'Path({str(report)!r}).write_text(json.dumps('
                f'{{"passed":{passed!r},"scope":"synthetic scheduling experiment",'
                '"started_at":start,"finished_at":time.time()}))\n'
            )
            return dict(task_id=name, argv=[sys.executable, '-c', code], cwd=str(output),
                        report_path=str(report), depends_on=list(dependencies),
                        timeout_seconds=20, cpu_ids=[100])
        if mode == 'bad_report':
            plan = [task('first', .1, passed=False), task('downstream', .1, ['first'])]
        else:
            plan = [task('fast', .2), task('slow', 6),
                    task('downstream', .2, ['fast', 'slow'] if mode == 'barrier_reference' else ['fast'])]
        workflow = Workflow(root)
        workflow.start(run_id, {'execution_mode': 'integration_test',
                               'scope': 'Synthetic timing and failed-report experiment, no physics claim'}, plan)
        workflow.resume(run_id, dict(approved=True, reviewer='test_harness',
                                     note='Synthetic scheduling benchmark only'))
        final = workflow.watch(run_id, timeout_seconds=30, poll_interval=.05)
        reports = {f.stem: json.loads(f.read_text()) for f in output.glob('*.json')}
        results[mode] = dict(run_id=run_id, status=final['status'], reports=reports,
                             jobs=final['state']['jobs'])
        if mode == 'bad_report':
            assert final['status'] == 'VALIDATION_FAILED'
            assert set(final['state']['jobs']) == {'first'}
            assert workflow.runner.status(final['state']['jobs']['first'])['exit_code'] == 0
        else:
            assert final['status'] == 'AWAITING_SCIENTIFIC_REVIEW'
            workflow.resume(run_id, dict(approved=True, reviewer='test_harness',
                                         note='Synthetic timing assertions reviewed by test harness'))
    barrier, ready = [results[m]['reports'] for m in ['barrier_reference', 'ready_branch']]
    assert barrier['downstream']['started_at'] >= barrier['slow']['finished_at']
    assert ready['downstream']['finished_at'] < ready['slow']['finished_at']
    report = dict(passed=True, scope='Real confined processes; artificial sleep workload',
                  comparison='Barrier reference explicitly models the old all-running-jobs wait; it is not an execution of the old source build',
                  baseline_branch_latency_seconds=barrier['downstream']['started_at'] - barrier['fast']['finished_at'],
                  candidate_branch_latency_seconds=ready['downstream']['started_at'] - ready['fast']['finished_at'],
                  cases=results)
    atomic_json(evidence / f'H2_{args.prefix}.json', report)
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
