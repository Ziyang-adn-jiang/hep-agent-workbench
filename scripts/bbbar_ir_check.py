#!/usr/bin/env python3
"""Compare archived bbbar sectors with an independent complex IR pole operator.

QCD is a complete known subset; EW remains incomplete until the missing neutral
self-energy is supplied. Neither a physical cross section nor helicity amplitude
is manufactured from the ordered Born interference.
"""
from __future__ import annotations
import argparse
import json
import os
from pathlib import Path
import time
from solver_probes import DEFAULT_WOLFRAM, execute, inside, read_report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--baseline-report', type=Path, required=True)
    parser.add_argument('--wolfram', type=Path, default=DEFAULT_WOLFRAM)
    args = parser.parse_args()
    root = args.root.resolve(strict=True)
    output = inside(root, args.output if args.output.is_absolute() else root / args.output)
    baseline_path = inside(root, args.baseline_report)
    output.mkdir(parents=True, exist_ok=False)
    work = output / 'work'; work.mkdir()
    started = time.monotonic()
    report = {'passed': False, 'scope': 'Independent complex QCD IR-pole check of archived ordered Born interference; EW only partial pole diagnostics',
              'checks': [], 'executions': [], 'full_nlo_available': False,
              'scientific_acceptance': False, 'uv_independently_proven': False,
              'limitations': ['QCD loop-plus-CT agreement with the IR operator is a combined pole consistency check, not an independent UV-only proof.',
                              'EW missing bare neutral self-energy; no complete EW finite remainder is asserted.',
                              'Minimal-poles finite ordered interference, not a helicity amplitude or inclusive cross section.']}
    try:
        baseline = read_report(baseline_path)
        baseline_work = inside(root, baseline_path.parent / 'work')
        for filename in ('sector_series.m', 'source_manifest.json'):
            if not (baseline_work / filename).is_file():
                raise RuntimeError(f'Missing baseline artifact: {filename}')
        tmp = work / 'tmp'; tmp.mkdir()
        env = dict(os.environ)
        env.update({'HEP_BBBAR_IR_WORK': str(work), 'HEP_BBBAR_BASELINE_WORK': str(baseline_work),
                    'HEP_AGENT_ROOT': str(root), 'TMPDIR': str(tmp), 'TMP': str(tmp), 'TEMP': str(tmp)})
        fixture = root / 'fixtures/bbbar_one_loop/ir_check.wls'
        report['executions'].append(execute([str(args.wolfram), '-noinit', '-script', str(fixture)], work, env, 'bbbar_ir_check'))
        evidence = json.loads((work / 'ir_check.json').read_text())
        report['mathematical_evidence'] = evidence
        report['checks'] = evidence.get('checks', [])
        report['result_summary'] = evidence.get('result_summary', {})
        report['passed'] = evidence.get('passed') is True
        if not report['passed']:
            report['error'] = evidence.get('error', 'Pole consistency checks failed')
    except Exception as exc:
        report['error'] = f'{type(exc).__name__}: {exc}'
        if (work / 'ir_check.json').exists():
            report['mathematical_evidence'] = json.loads((work / 'ir_check.json').read_text())
    report['baseline_report'] = str(baseline_path)
    report['elapsed_seconds'] = round(time.monotonic() - started, 6)
    report['artifacts'] = {'ir_check': str(work / 'ir_check.json'), 'finite_remainders': str(work / 'finite_remainders.m')}
    (output / 'report.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps({'passed': report['passed'], 'report': str(output / 'report.json')}))
    return 0 if report['passed'] else 1

if __name__ == '__main__':
    raise SystemExit(main())
