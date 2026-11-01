#!/usr/bin/env python3
"""Integrate freshly projected BFM self energies using independent tensor moments."""
import argparse
import json
import os
from pathlib import Path
import time

from solver_probes import DEFAULT_WOLFRAM, execute, inside


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root', type=Path, required=True)
    p.add_argument('--source', type=Path, required=True)
    p.add_argument('--output', type=Path, required=True)
    args = p.parse_args()
    root = args.root.resolve(strict=True)
    source = inside(root, args.source if args.source.is_absolute() else root / args.source)
    output = inside(root, args.output if args.output.is_absolute() else root / args.output)
    output.mkdir(parents=True, exist_ok=False)
    env = dict(os.environ, HEP_AGENT_ROOT=str(root), HEP_BB_SE_SOURCE=str(source),
               HEP_BB_SE_OUTPUT=str(output))
    report = {'passed': False, 'scope': 'Fresh BFM internal self energies, ordered Born interference',
              'cpu_affinity': sorted(os.sched_getaffinity(0)), 'executions': []}
    start = time.monotonic()
    try:
        report['executions'].append(execute([str(DEFAULT_WOLFRAM), '-noinit', '-script',
                                            str(Path(os.environ.get('HEP_CODE_ROOT', str(root))) / 'fixtures/bbbar_selfenergy/assemble.wls')],
                                           output, env, 'assemble'))
        actual = json.loads((output / 'assembly.json').read_text())
        report['evidence'] = actual
        report['passed'] = actual.get('passed') is True
    except Exception as exc:
        report['error'] = f'{type(exc).__name__}: {exc}'
    report['elapsed_seconds'] = time.monotonic() - start
    (output / 'report.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps({'passed': report['passed'], 'report': str(output / 'report.json')}))
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
