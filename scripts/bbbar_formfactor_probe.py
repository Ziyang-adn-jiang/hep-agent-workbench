#!/usr/bin/env python3
"""Explore native FormCalc form factors/UV residues without contracting with Born."""
import argparse
import json
import os
from pathlib import Path
import time

from solver_probes import DEFAULT_WOLFRAM, execute, inside


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root', type=Path, required=True)
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--scalar', action='store_true', help='Reduce the frozen QCD input to scalar PV integrals')
    p.add_argument('--numeric', action='store_true', help='Evaluate the frozen scalar QCD form factors and subtract IR')
    p.add_argument('--source', type=Path, help='Actual preceding-stage work directory (FA for scalar, scalar result for numeric)')
    args = p.parse_args()
    root = args.root.resolve(strict=True)
    output = inside(root, args.output if args.output.is_absolute() else root / args.output)
    output.mkdir(parents=True, exist_ok=False)
    work = output / 'work'; work.mkdir(); (work / 'tmp').mkdir()
    env = dict(os.environ, HEP_AGENT_ROOT=str(root), HEP_PROBE_DIR=str(work),
               TMPDIR=str(work / 'tmp'), TMP=str(work / 'tmp'), TEMP=str(work / 'tmp'))
    if args.source:
        env['HEP_FF_SOURCE'] = str(args.source.resolve(strict=True))
    code_root = Path(os.environ.get('HEP_CODE_ROOT', str(root)))
    report = {'passed': False, 'scope': 'Exploratory uncontracted QCD form-factor and UV adapter; no full EW or numerical-amplitude claim',
              'executions': [], 'cpu_affinity': sorted(os.sched_getaffinity(0))}
    start = time.monotonic()
    try:
        fixture = 'numeric.wls' if args.numeric else 'scalar.wls' if args.scalar else 'probe.wls'
        report['executions'].append(execute([str(DEFAULT_WOLFRAM), '-noinit', '-script',
            str(code_root / 'fixtures/bbbar_formfactor' / fixture)], work, env, 'formfactor'))
        report['evidence'] = json.loads((work / 'probe_report.json').read_text())
        report['passed'] = report['evidence'].get('passed') is True
    except Exception as exc:
        report['error'] = f'{type(exc).__name__}: {exc}'
    report['elapsed_seconds'] = time.monotonic() - start
    (output / 'report.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps({'passed': report['passed'], 'report': str(output / 'report.json')}))
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
