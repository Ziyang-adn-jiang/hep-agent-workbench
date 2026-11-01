#!/usr/bin/env python3
"""Create the connected single-vertex benchmark with a selected Ward review gate."""
import argparse
import json
from pathlib import Path
import sys

from hep_agent.paths import atomic_json
from hep_agent.presets import create_plan


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--run', required=True)
    args = parser.parse_args()
    root = args.root.resolve()
    spec, plan = create_plan(root, args.run, 'connected')
    run = root / 'runs' / args.run
    one_loop = next(task for task in plan if task['task_id'] == 'one_loop')
    ward = {
        'task_id': 'ward',
        'argv': [sys.executable, str(root / 'scripts/ward_vertex_probe.py'),
                 '--root', str(root), '--h6-report', str(run / 'one_loop/report.json'),
                 '--output', str(run / 'ward')],
        'cwd': str(run), 'output_dir': str(run / 'ward'),
        'report_path': str(run / 'ward/report.json'), 'depends_on': ['one_loop'],
        'requires_review': True, 'timeout_seconds': 240, 'cpu_ids': one_loop['cpu_ids'],
    }
    plan.insert(2, ward)
    next(task for task in plan if task['task_id'] == 'boundary')['depends_on'] = ['ward']
    spec.update(
        suite='connected_with_ward_review',
        scope='One bare photon-top QCD vertex: actual generation/reduction, two on-shell Ward projections with an explicit human checkpoint, and Euclidean numerical assembly; not a complete renormalized ttbar amplitude',
        review_gate='The two Ward projections must be inspected before boundary/grid/assembly jobs are submitted.',
    )
    spec['task_scopes']['ward'] = 'Two nontrivial on-shell electromagnetic vertex Ward projections and wrong-momentum controls; projector completeness is not claimed'
    atomic_json(run / 'spec.json', spec)
    atomic_json(run / 'plan.json', plan)
    print(json.dumps({'run_id': args.run, 'submitted': False,
                      'spec': str(run / 'spec.json'), 'plan': str(run / 'plan.json'),
                      'review_task': 'ward', 'scope': spec['scope']}, indent=2))


if __name__ == '__main__':
    main()
