#!/usr/bin/env python3
"""Extract an independent archived neutral self-energy interference using unit chiral field CTs.

The extraction is accepted only after the archived bottom CT projected with
both chiral field constants equal to one is proven equal to the original Born.
No fresh self-energy target values or fitted multipliers enter this calculation.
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
    baseline = inside(root, args.baseline_report)
    output.mkdir(parents=True, exist_ok=False)
    work = output / 'work'; work.mkdir(); (work / 'tmp').mkdir()
    started = time.monotonic()
    report = {'passed': False, 'scope': 'Independent archived factorizable projection extraction of the bare neutral self-energy ordered Born interference',
              'checks': [], 'executions': [], 'scientific_acceptance': False,
              'limitations': ['The CT-to-Born identity is checked at the archived interference level, not by reconstructing a complete spinor amplitude.',
                              'This extraction reuses archived algebra and numerical masters; it is an independent comparison route for the fresh generated self-energy.',
                              'No fresh self-energy numeric target or fitted sign/multiplier is used.']}
    try:
        read_report(baseline)
        env = dict(os.environ)
        env.update({'HEP_AGENT_ROOT': str(root), 'HEP_BBBAR_FACTORED_WORK': str(work),
                    'HEP_BBBAR_BASELINE_WORK': str(baseline.parent / 'work'),
                    'TMPDIR': str(work / 'tmp'), 'TMP': str(work / 'tmp'), 'TEMP': str(work / 'tmp')})
        report['executions'].append(execute([str(args.wolfram), '-noinit', '-script', str(Path(os.environ.get('HEP_CODE_ROOT', str(root))) / 'fixtures/bbbar_one_loop/factored_crosscheck.wls')], work, env, 'factored_crosscheck'))
        native = json.loads((work / 'factored_crosscheck.json').read_text())
        report['mathematical_evidence'] = native
        report['checks'] = native.get('checks', [])
        report['result_summary'] = native.get('result_summary', {})
        report['passed'] = native.get('passed') is True
    except Exception as exc:
        report['error'] = f'{type(exc).__name__}: {exc}'
        if (work / 'factored_crosscheck.json').exists():
            report['mathematical_evidence'] = json.loads((work / 'factored_crosscheck.json').read_text())
    report['elapsed_seconds'] = round(time.monotonic() - started, 6)
    report['artifacts'] = {'crosscheck': str(work / 'factored_crosscheck.json'), 'extracted_selfenergy': str(work / 'extracted_selfenergy.m')}
    (output / 'report.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps({'passed': report['passed'], 'report': str(output / 'report.json')}))
    return 0 if report['passed'] else 1

if __name__ == '__main__':
    raise SystemExit(main())
