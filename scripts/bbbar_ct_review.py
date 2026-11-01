#!/usr/bin/env python3
"""Audit actual BFM neutral-propagator and external-field counterterms."""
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
    parser.add_argument('--source-work', type=Path, required=True)
    args = parser.parse_args()
    root = args.root.resolve(strict=True)
    output = inside(root, args.output if args.output.is_absolute() else root / args.output)
    output.mkdir(parents=True, exist_ok=False)
    work = output / 'work'; work.mkdir(); (work / 'tmp').mkdir()
    env = dict(os.environ, HEP_AGENT_ROOT=str(root), HEP_PROBE_DIR=str(work),
               TMPDIR=str(work / 'tmp'), TMP=str(work / 'tmp'), TEMP=str(work / 'tmp'))
    env['HEP_CT_REVIEW_SOURCE'] = str(inside(root, args.source_work))
    report = {'passed': False, 'scope': 'Independent symbolic BFM neutral-propagator and external-field counterterm assembly',
              'scientific_acceptance': False, 'executions': [], 'cpu_affinity': sorted(os.sched_getaffinity(0))}
    report['source_work'] = env['HEP_CT_REVIEW_SOURCE']
    start = time.monotonic()
    try:
        report['executions'].append(execute([str(DEFAULT_WOLFRAM), '-noinit', '-script',
            str(Path(os.environ.get('HEP_CODE_ROOT', str(root))) / 'fixtures/bbbar_ct_review/check.wls')], work, env, 'ct_review'))
        report['evidence'] = json.loads((work / 'review_report.json').read_text())
        report['passed'] = report['evidence'].get('passed') is True
    except Exception as exc:
        report['error'] = f'{type(exc).__name__}: {exc}'
        if (work / 'review_report.json').exists():
            report['evidence'] = json.loads((work / 'review_report.json').read_text())
    report['elapsed_seconds'] = time.monotonic() - start
    (output / 'report.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps({'passed': report['passed'], 'report': str(output / 'report.json')}))
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
