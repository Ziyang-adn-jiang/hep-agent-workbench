#!/usr/bin/env python3
"""Independent scalar-AMFlow and tensor-identity checks of the self-energy reference integrator."""
from __future__ import annotations
import argparse
import json
import os
from pathlib import Path
import time
from solver_probes import DEFAULT_WOLFRAM, execute, inside


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--wolfram', type=Path, default=DEFAULT_WOLFRAM)
    args = parser.parse_args()
    root = args.root.resolve(strict=True)
    output = inside(root, args.output if args.output.is_absolute() else root / args.output)
    output.mkdir(parents=True, exist_ok=False)
    work = output / 'work'; work.mkdir(); (work / 'tmp').mkdir()
    started = time.monotonic()
    report = {'passed': False, 'scope': 'Independent same-point AMFlow scalar bubble/tadpole comparison and tensor denominator identities in D4/D6',
              'checks': [], 'executions': [], 'scientific_acceptance': False,
              'limitations': ['Checks integral measure, sign, physical branch and tensor identities; not the completeness or gauge invariance of a self-energy amplitude.',
                              'Independent scalar comparison target is 30 relative digits where original numerical precision permits.']}
    try:
        env = dict(os.environ)
        env.update({'HEP_AGENT_ROOT': str(root), 'HEP_BBBAR_SE_QA_WORK': str(work),
                    'TMPDIR': str(work / 'tmp'), 'TMP': str(work / 'tmp'), 'TEMP': str(work / 'tmp')})
        report['executions'].append(execute([str(args.wolfram), '-noinit', '-script', str(Path(os.environ.get('HEP_CODE_ROOT', str(root))) / 'fixtures/bbbar_selfenergy/reference_check.wls')], work, env, 'se_reference_check'))
        native = json.loads((work / 'reference_check.json').read_text())
        report['mathematical_evidence'] = native
        report['checks'] = native.get('checks', [])
        report['result_summary'] = native.get('result_summary', {})
        report['passed'] = native.get('passed') is True
    except Exception as exc:
        report['error'] = f'{type(exc).__name__}: {exc}'
        if (work / 'reference_check.json').exists():
            report['mathematical_evidence'] = json.loads((work / 'reference_check.json').read_text())
    report['elapsed_seconds'] = round(time.monotonic() - started, 6)
    report['artifacts'] = {'reference_check': str(work / 'reference_check.json'), 'reference_values': str(work / 'reference_values.m')}
    (output / 'report.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps({'passed': report['passed'], 'report': str(output / 'report.json')}))
    return 0 if report['passed'] else 1

if __name__ == '__main__':
    raise SystemExit(main())
