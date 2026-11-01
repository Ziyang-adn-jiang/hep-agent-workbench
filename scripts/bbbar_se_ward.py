#!/usr/bin/env python3
"""Generate and check the full off-shell BFM photon self-energy Ward identity."""
import argparse
import json
import os
from pathlib import Path
import time

from solver_probes import DEFAULT_WOLFRAM, execute, inside


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--stage', choices=['generate', 'check'], required=True)
    args = parser.parse_args()
    root = args.root.resolve(strict=True)
    output = inside(root, args.output if args.output.is_absolute() else root / args.output)
    output.mkdir(parents=True, exist_ok=True)
    work = output / 'work'; work.mkdir(exist_ok=True)
    report_path = output / (args.stage + '_report.json')
    if report_path.exists():
        raise RuntimeError('This stage has existing evidence; select a new attempt explicitly')
    env = dict(os.environ, HEP_PROBE_DIR=str(work), HEP_AGENT_ROOT=str(root),
               HEP_ABISS_PATH=str(root / 'vendor/Abiss/Abiss.m'))
    start = time.monotonic()
    report = {'passed': False, 'stage': args.stage, 'checks': [], 'executions': [],
              'scope': 'Full model-generated one-loop BFM photon AA self-energy transversality, off-shell external momentum',
              'cpu_affinity': sorted(os.sched_getaffinity(0))}
    try:
        fixture = Path(os.environ.get('HEP_CODE_ROOT', str(root))) / 'fixtures/bbbar_selfenergy' / ('ward_aa_' + args.stage + '.wls')
        report['executions'].append(execute(
            [str(DEFAULT_WOLFRAM), '-noinit', '-script', str(fixture)],
            work, env, args.stage))
        evidence = json.loads((work / (args.stage + '_report.json')).read_text())
        report['evidence'] = evidence
        report['checks'] = evidence.get('checks', [])
        report['passed'] = evidence.get('passed') is True
    except Exception as exc:
        report['error'] = f'{type(exc).__name__}: {exc}'
    report['elapsed_seconds'] = time.monotonic() - start
    report_path.write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps({'passed': report['passed'], 'report': str(report_path)}))
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
