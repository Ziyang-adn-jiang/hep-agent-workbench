#!/usr/bin/env python3
"""Current-source whole-grid A/B; change only the nested MPSolve thread env."""

import json
import os
from pathlib import Path
import sys
import time

from hep_agent.paths import Workspace, atomic_json
from hep_agent.runner import JobRunner


ROOT = Path('/mnt/WG1/ziyanghuang/agent_build')


def main():
    workspace = Workspace(ROOT)
    assert workspace.environment().get('MPS_JOBS') == '1'
    evidence = workspace.writable('experiments/20261030_3h/H32_current_source_ab.json')
    if evidence.exists():
        raise SystemExit('Current-source A/B evidence already exists; retain it')
    baseline = ROOT / 'runs/bubble_grid_20261030_a/grid/work'
    expected = {str(path.relative_to(baseline)): path.read_bytes() for path in baseline.glob('eps_*/*/solution')}
    assert len(expected) == 108
    seed = ROOT / 'runs/absolute_boundary_20261030_c/boundary/report.json'
    runner = JobRunner(ROOT)
    prefix = time.strftime('h32_ab_%Y%m%d_%H%M%S', time.gmtime())
    script = ROOT / 'scripts/bubble_grid_probe.py'
    original_source = script.read_bytes()
    report = {'passed': False, 'scope': 'Same frozen current source, whole Euclidean bubble grid; no legacy D6/D8 extrapolation',
              'seed_report': str(seed), 'baseline_work': str(baseline), 'source': str(script),
              'cpu_ids': [100], 'samples': 12, 'working_precision': 154, 'series_order': 308,
              'only_runtime_difference': 'MPS_JOBS unset versus 1', 'cases': []}
    for mode in ['default', 'mps_jobs1']:
        job_id = prefix + '_' + mode
        output = ROOT / 'runs' / job_id / 'grid'
        command = [str(ROOT / '.venv/bin/python'), '-B', str(script), '--root', str(ROOT),
                   '--seed-report', str(seed), '--output', str(output)]
        if mode == 'default':
            command = ['/usr/bin/env', '-u', 'MPS_JOBS'] + command
        job = runner.submit(job_id, command, ROOT, timeout_seconds=180, cpu_ids=[100])
        while job['state'] not in {'SUCCEEDED', 'FAILED', 'CANCELLED'}:
            job = runner.wait(job_id, timeout_seconds=30)
        data = json.loads((output / 'report.json').read_text())
        actual = {str(path.relative_to(output / 'work')): path.read_bytes()
                  for path in (output / 'work').glob('eps_*/*/solution')}
        mismatches = [name for name, content in expected.items() if actual.get(name) != content]
        cpp = [item for item in data['executions'] if Path(item['argv'][0]).name == 'desolver']
        other = {Path(item['stdout']).name: item['elapsed_seconds'] for item in data['executions'] if item not in cpp}
        row = {'mode': mode, 'job_id': job_id, 'state': job['state'], 'report_path': str(output / 'report.json'),
               'job_elapsed_seconds': job['elapsed_seconds'], 'probe_elapsed_seconds': data['elapsed_seconds'],
               'mathematics_passed': data['passed'], 'solution_count': len(actual),
               'all_108_solutions_byte_match': len(actual) == 108 and not mismatches,
               'mismatches': mismatches, 'cpp_count': len(cpp),
               'cpp_wall_sum': sum(item['elapsed_seconds'] for item in cpp), 'other_stages': other,
               'numeric_configuration': data['numeric_configuration'],
               'source_unchanged': script.read_bytes() == original_source,
               'passed': job['state'] == 'SUCCEEDED' and data['passed'] is True
                         and len(actual) == 108 and not mismatches and script.read_bytes() == original_source}
        report['cases'].append(row)
        atomic_json(evidence, report)
        print(json.dumps(row, indent=2), flush=True)
    a, b = report['cases']
    report['passed'] = all(item['passed'] for item in report['cases']) and a['numeric_configuration'] == b['numeric_configuration']
    report['job_wall_speedup'] = a['job_elapsed_seconds'] / b['job_elapsed_seconds']
    report['probe_wall_speedup'] = a['probe_elapsed_seconds'] / b['probe_elapsed_seconds']
    atomic_json(evidence, report)
    print(json.dumps({'passed': report['passed'], 'evidence': str(evidence),
                      'job_wall_speedup': report['job_wall_speedup']}), flush=True)
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
