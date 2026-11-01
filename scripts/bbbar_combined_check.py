#!/usr/bin/env python3
"""Assemble the complete archived/fresh bbbar one-loop ordered interference and check poles.

Preserves all original runs. The electron vertex is reevaluated using the full
same-point native AMFlow source; the old table-based result remains an explicit
comparison. The independent factored self-energy does not define the fresh one.
"""
from __future__ import annotations
import argparse
import json
import os
from pathlib import Path
import time
from solver_probes import DEFAULT_WOLFRAM, execute, inside, read_report


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root', type=Path, required=True)
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--baseline-report', type=Path, required=True)
    p.add_argument('--factored-report', type=Path, required=True)
    p.add_argument('--fresh-selfenergy-report', type=Path, required=True)
    p.add_argument('--wolfram', type=Path, default=DEFAULT_WOLFRAM)
    args = p.parse_args()
    root = args.root.resolve(strict=True)
    output = inside(root, args.output if args.output.is_absolute() else root / args.output)
    inputs = {key: inside(root, getattr(args, key.replace('-', '_'))) for key in
              ['baseline-report', 'factored-report', 'fresh-selfenergy-report']}
    output.mkdir(parents=True, exist_ok=False)
    work = output / 'work'; work.mkdir(); (work / 'tmp').mkdir()
    started = time.monotonic()
    report = {'passed': False, 'scope': 'Complete one-loop QCD/EW ordered Born interference: fresh neutral self-energy, original other sectors, native same-point electron-vertex masters, minimal IR poles',
              'checks': [], 'executions': [], 'target_digits': 15, 'guard_digits': 5,
              'scientific_acceptance': False, 'full_helicity_amplitude_available': False,
              'limitations': ['This is a spin-averaged fixed-colour ordered Born interference, not the full helicity amplitude.',
                              'Neutral self-energy UV cancellation and combined vertex UV/IR pole consistency are reported separately.',
                              'Hadronic DeltaAlpha/alpha remains an explicit symbolic input coefficient.',
                              'Finite remainder uses the named minimal-poles convention and is not an inclusive cross section.']}
    try:
        for value in inputs.values():
            read_report(value)
        env = dict(os.environ)
        env.update({'HEP_AGENT_ROOT': str(root), 'HEP_BBBAR_COMBINED_WORK': str(work),
                    'HEP_BBBAR_BASELINE_WORK': str(inputs['baseline-report'].parent / 'work'),
                    'HEP_BBBAR_FACTORED_WORK': str(inputs['factored-report'].parent / 'work'),
                    'HEP_BBBAR_FRESH_SE': str(inputs['fresh-selfenergy-report'].parent),
                    'TMPDIR': str(work / 'tmp'), 'TMP': str(work / 'tmp'), 'TEMP': str(work / 'tmp')})
        report['executions'].append(execute([str(args.wolfram), '-noinit', '-script', str(Path(os.environ.get('HEP_CODE_ROOT', str(root))) / 'fixtures/bbbar_one_loop/combined_check.wls')], work, env, 'combined_check'))
        native = json.loads((work / 'combined_check.json').read_text())
        report['mathematical_evidence'] = native
        report['checks'] = native.get('checks', [])
        report['result_summary'] = native.get('result_summary', {})
        report['passed'] = native.get('passed') is True
    except Exception as exc:
        report['error'] = f'{type(exc).__name__}: {exc}'
        if (work / 'combined_check.json').exists():
            report['mathematical_evidence'] = json.loads((work / 'combined_check.json').read_text())
    report['inputs'] = {key: str(value) for key, value in inputs.items()}
    report['elapsed_seconds'] = round(time.monotonic() - started, 6)
    report['artifacts'] = {'combined_check': str(work / 'combined_check.json'), 'combined_series': str(work / 'combined_series.m')}
    (output / 'report.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps({'passed': report['passed'], 'report': str(output / 'report.json')}))
    return 0 if report['passed'] else 1

if __name__ == '__main__':
    raise SystemExit(main())
