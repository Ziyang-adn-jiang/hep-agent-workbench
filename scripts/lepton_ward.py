#!/usr/bin/env python3
"""Confined complete massless-open-electron neutral Ward probe."""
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
    p.add_argument('--stage', choices=['generate', 'project', 'reduce'], required=True)
    p.add_argument('--source', type=Path)
    a = p.parse_args()
    root = a.root.resolve(strict=True)
    resolve = lambda path: inside(root, path if path.is_absolute() else root / path)
    output = resolve(a.output)
    output.mkdir(parents=True, exist_ok=True)
    work = output / 'work'
    work.mkdir(exist_ok=True)
    source = resolve(a.source) if a.source else work
    report_path = output / (a.stage + '_report.json')
    if report_path.exists():
        raise RuntimeError('Existing evidence: choose a new attempt')
    env = dict(os.environ, HEP_PROBE_DIR=str(work), HEP_AGENT_ROOT=str(root),
               HEP_WARD_SOURCE=str(source), HEP_ABISS_PATH=str(root / 'vendor/Abiss/Abiss.m'))
    report = {'passed': False, 'stage': a.stage, 'source': str(source),
              'scope': 'Complete actual massless-open-electron neutral Ward objects; stage-scoped acceptance',
              'executions': [], 'cpu_affinity': sorted(os.sched_getaffinity(0))}
    start = time.monotonic()
    try:
        report['executions'].append(execute([str(DEFAULT_WOLFRAM), '-noinit', '-script',
            str(Path(os.environ.get('HEP_CODE_ROOT', str(root))) / 'fixtures/lepton_ward' / (a.stage + '.wls'))], work, env, a.stage))
        evidence = json.loads((work / (a.stage + '_report.json')).read_text())
        report['evidence'] = evidence
        report['passed'] = evidence.get('passed') is True
    except Exception as exc:
        report['error'] = f'{type(exc).__name__}: {exc}'
    report['elapsed_seconds'] = time.monotonic() - start
    report_path.write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps({'passed': report['passed'], 'report': str(report_path)}))
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
