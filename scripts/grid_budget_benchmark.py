#!/usr/bin/env python3
"""Compare smaller numerical budgets against the unchanged bubble-grid oracle."""
import argparse
import json
import sys
from pathlib import Path

from hep_agent.paths import atomic_json
from hep_agent.runner import JobRunner


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--prefix', required=True)
    parser.add_argument('--seed-report', required=True)
    parser.add_argument('--samples', type=int, nargs='+', default=[8, 6])
    args = parser.parse_args()
    root = args.root.resolve()
    runner = JobRunner(root)
    results = []
    # Lower sample count is deliberately a potentially failing hypothesis.
    for count in args.samples:
        job_id = f'{args.prefix}_n{count}'
        output = root / 'runs' / job_id / 'grid'
        job = runner.submit(job_id, [sys.executable, str(root / 'scripts/bubble_grid_probe.py'),
                            '--root', str(root), '--seed-report', args.seed_report,
                            '--output', str(output), '--samples', str(count),
                            '--working-precision', '80', '--series-order', '160'],
                            root, timeout_seconds=600, cpu_ids=[100])
        while job['state'] not in {'FAILED', 'SUCCEEDED'}:
            job = runner.wait(job_id, timeout_seconds=30)
        report = json.loads((output / 'report.json').read_text())
        math = report.get('mathematical_evidence', report.get('mathematical_report', {}))
        row = {'job_id': job_id, 'sample_count': count, 'working_precision': 80,
               'series_order': 160, 'state': job['state'], 'passed': report['passed'],
               'wall_seconds': job.get('elapsed_seconds'),
               'report_path': str(output / 'report.json'), 'error': report.get('error'),
               'point_results': [{k: p[k] for k in ('point_id', 'passed', 'max_sample_normalized_error',
                                                  'max_coefficient_normalized_error')}
                                 for p in math.get('point_reports', [])],
               'tolerances': math.get('tolerances')}
        results.append(row)
        evidence = {'scope': 'Small Euclidean bubble benchmark only; original numerical defaults unchanged',
                    'same_seed': args.seed_report, 'acceptance_tolerances_changed': False,
                    'cases': results}
        atomic_json(root / 'experiments/20261030_3h' / f'H14_{args.prefix}.json', evidence)
        print(json.dumps(row), flush=True)


if __name__ == '__main__':
    main()
