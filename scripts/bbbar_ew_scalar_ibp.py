#!/usr/bin/env python3
"""Isolated exact Kira reductions for three unmatched EW scalar triangles."""
import argparse
import json
import os
from pathlib import Path
import time
from solver_probes import DEFAULT_KIRA, DEFAULT_FERMAT, execute, inside


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--root', type=Path, required=True)
    ap.add_argument('--output', type=Path, required=True)
    ap.add_argument('--families', nargs='+', choices=['A18','B18','A263','A0'])
    args = ap.parse_args()
    root = args.root.resolve(strict=True)
    output = inside(root, args.output); output.mkdir(parents=True, exist_ok=False)
    env = dict(os.environ, FERMATPATH=str(DEFAULT_FERMAT))
    kh = DEFAULT_KIRA.resolve().parents[1]
    env['LD_LIBRARY_PATH'] = ':'.join([str(kh/'lib'), str(kh/'lib/x86_64-linux-gnu'), env.get('LD_LIBRARY_PATH', '')])
    report = {'passed': False, 'scope': 'Exact Kira IBP to original native master basis; no numerical approximation', 'executions': []}
    start = time.monotonic()
    families = [
        ('A18', 'box$A1$8', 'p1-p3+q1', ['0','0','0','mb^2'],
         [[0,0,0,1],[0,1,1,0],[0,1,1,1],[1,0,0,1],[1,1,1,1]], [[1,0,1,1],[1,1,0,1]]),
        ('B18', 'box$B1$8', '-p2+p3+q1', ['0','0','0','mb^2'],
         [[0,0,0,1],[0,1,1,0],[0,1,1,1],[1,0,0,1],[1,1,1,1]], [[1,0,1,1],[1,1,0,1]]),
        ('A263', 'box$A2$63', 'p1-p3+q1', ['0','0','mz^2','mb^2'],
         [[0,0,0,1],[0,0,1,0],[0,0,1,1],[0,1,1,0],[0,1,1,1],[1,0,0,1],[1,0,1,1],[1,1,1,1]], [[1,1,1,0]]),
        ('A0', 'box$A0$0', 'p1-p3+q1', ['0','0','0','0'], [[0,1,1,0]], [[1,1,1,0]])]
    if args.families is not None:
        families = [f for f in families if f[0] in args.families]
    try:
        for short, family, last, masses, masters, targets in families:
            work = output/short; (work/'config').mkdir(parents=True); (work/'tmp').mkdir()
            env.update(TMPDIR=str(work/'tmp'), TMP=str(work/'tmp'), TEMP=str(work/'tmp'))
            props = '\n'.join(f'      - ["{p}", {m}]' for p,m in zip(['q1','p1+q1','-p2+q1',last], masses))
            (work/'config/integralfamilies.yaml').write_text(f'integralfamilies:\n  - name: "{family}"\n    loop_momenta: [q1]\n    top_level_sectors: [15]\n    propagators:\n{props}\n')
            (work/'config/kinematics.yaml').write_text('''kinematics:
  incoming_momenta: [p1,p2]
  outgoing_momenta: [p3,p4]
  momentum_conservation: [p4,+p1+p2-p3]
  kinematic_invariants:
    - [s,2]
    - [t,2]
    - [mb,1]
    - [mz,1]
  scalarproduct_rules:
    - [[p1,p1],0]
    - [[p2,p2],0]
    - [[p3,p3],mb^2]
    - [[p4,p4],mb^2]
    - [[p1+p2,p1+p2],s]
    - [[p1-p3,p1-p3],t]
    - [[p1-p4,p1-p4],2*mb^2-s-t]
''')
            fmt = lambda indices: family+'['+','.join(map(str,indices))+']\n'
            (work/'preferred_masters').write_text(''.join(map(fmt, masters)))
            (work/'myintegrals').write_text(''.join(map(fmt, targets)))
            (work/'jobs.yaml').write_text('''jobs:
  - reduce_sectors:
      reduce:
        - {sectors: [15], r: 5, s: 2}
      select_integrals:
        select_mandatory_list:
          - [myintegrals]
      preferred_masters: preferred_masters
      integral_ordering: 2
      run_initiate: true
      run_triangular: true
      run_back_substitution: true
  - kira2math:
      target:
        - [myintegrals]
''')
            report['executions'].append(execute([str(DEFAULT_KIRA),'--parallel=1','jobs.yaml'], work, env, 'kira'))
            files = sorted(str(p.relative_to(output)) for p in (work/'results').rglob('*') if p.is_file())
            report.setdefault('families', []).append({'family':family, 'targets':targets, 'results':files})
        report['passed'] = True
    except Exception as exc:
        report['error'] = f'{type(exc).__name__}: {exc}'
    report['elapsed_seconds'] = time.monotonic()-start
    (output/'report.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({'passed':report['passed'], 'report':str(output/'report.json')}))
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
