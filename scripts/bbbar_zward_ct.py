#!/usr/bin/env python3
"""Independent local counterterm and OS closure of the actual Z/chi Ward pair."""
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
    p.add_argument('--source', type=Path, required=True)
    p.add_argument('--project-source', type=Path, required=True)
    a = p.parse_args()
    root = a.root.resolve(strict=True)
    resolve = lambda path: inside(root, path if path.is_absolute() else root / path)
    output, source, project = map(resolve, [a.output, a.source, a.project_source])
    output.mkdir(parents=True, exist_ok=False)
    work = output / 'work'
    work.mkdir()
    env = dict(os.environ, HEP_PROBE_DIR=str(work), HEP_AGENT_ROOT=str(root),
               HEP_WARD_SOURCE=str(source), HEP_WARD_PROJECT_SOURCE=str(project),
               HEP_ABISS_PATH=str(root / 'vendor/Abiss/Abiss.m'))
    report = {'passed': False, 'source': str(source), 'project_source': str(project),
              'scope': 'Actual Z/chi local CT Ward and independent OS numerical closure',
              'executions': [], 'cpu_affinity': sorted(os.sched_getaffinity(0))}
    start = time.monotonic()
    try:
        report['executions'].append(execute([str(DEFAULT_WOLFRAM), '-noinit', '-script',
            str(Path(os.environ.get('HEP_CODE_ROOT', str(root))) / 'fixtures/bbbar_zward/ct_numeric.wls')], work, env, 'ct_numeric'))
        evidence = json.loads((work / 'ct_numeric_report.json').read_text())
        report['evidence'] = evidence
        report['passed'] = evidence.get('passed') is True
    except Exception as exc:
        report['error'] = f'{type(exc).__name__}: {exc}'
    report['elapsed_seconds'] = time.monotonic() - start
    (output / 'report.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps({'passed': report['passed'], 'report': str(output / 'report.json')}))
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
