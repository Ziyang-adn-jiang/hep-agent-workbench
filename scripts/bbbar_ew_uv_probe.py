#!/usr/bin/env python3
"""Run the native BFM EW vertex UV-only comparison without modifying prior results."""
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
    args = parser.parse_args()
    root = args.root.resolve(strict=True)
    selected_code = Path(os.environ.get('HEP_CODE_ROOT',root)).resolve(strict=True)
    code_root = root if selected_code == root else inside(root,selected_code)
    output = inside(root, args.output if args.output.is_absolute() else root / args.output)
    output.mkdir(parents=True, exist_ok=False)
    work = output / 'work'; work.mkdir(); (work / 'tmp').mkdir()
    env = dict(os.environ, HEP_AGENT_ROOT=str(root), HEP_PROBE_DIR=str(work),
               TMPDIR=str(work / 'tmp'), TMP=str(work / 'tmp'), TEMP=str(work / 'tmp'))
    report = {'passed': False, 'scope': 'Independent uncontracted BFM EW vertex UV-only comparison',
              'scientific_acceptance': False, 'executions': [],
              'cpu_affinity': sorted(os.sched_getaffinity(0))}
    start = time.monotonic()
    try:
        report['executions'].append(execute([str(DEFAULT_WOLFRAM), '-noinit', '-script',
            str(code_root / 'fixtures/bbbar_ew_uv/probe.wls')], work, env, 'ew_uv'))
        report['evidence'] = json.loads((work / 'uv_report.json').read_text())
        report['passed'] = report['evidence'].get('passed') is True
    except Exception as exc:
        report['error'] = f'{type(exc).__name__}: {exc}'
        if (work / 'uv_report.json').exists():
            report['evidence'] = json.loads((work / 'uv_report.json').read_text())
    report['elapsed_seconds'] = time.monotonic() - start
    (output / 'report.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps({'passed': report['passed'], 'report': str(output / 'report.json')}))
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
