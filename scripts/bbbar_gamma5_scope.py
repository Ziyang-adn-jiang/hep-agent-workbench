#!/usr/bin/env python3
"""Census actual closed traces and check their restricted odd-gamma5 integrals."""
import argparse
import json
import os
from pathlib import Path
import time
from solver_probes import DEFAULT_WOLFRAM, execute, inside

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    for k in ('root','source-work','output'):ap.add_argument('--'+k,type=Path,required=True)
    a=ap.parse_args();start=time.monotonic();root=a.root.resolve(strict=True);out=inside(root,a.output)
    out.mkdir(parents=True,exist_ok=False);work=out/'work';work.mkdir();(work/'tmp').mkdir()
    env=dict(os.environ,HEP_AGENT_ROOT=str(root),HEP_PROBE_DIR=str(work),
             HEP_GAMMA5_SOURCE=str(inside(root,a.source_work)),TMPDIR=str(work/'tmp'),TMP=str(work/'tmp'),TEMP=str(work/'tmp'))
    code_root=Path(env.get('HEP_CODE_ROOT',str(root)))
    report={'passed':False,'scientific_acceptance':False,'scope':'Restricted odd-gamma5 closed-loop scope proof; no general NDR/Kreimer conversion','executions':[]}
    try:
        report['executions'].append(execute([str(DEFAULT_WOLFRAM),'-noinit','-script',str(code_root/'fixtures/gamma5_scope/check.wls')],work,env,'gamma5'))
        report['evidence']=json.loads((work/'gamma5_report.json').read_text());report['passed']=report['evidence']['passed'] is True
    except Exception as exc:
        report['error']=f'{type(exc).__name__}: {exc}'
        if (work/'gamma5_report.json').exists():report['evidence']=json.loads((work/'gamma5_report.json').read_text())
    report['elapsed_seconds']=time.monotonic()-start
    (out/'report.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps({'passed':report['passed'],'report':str(out/'report.json')}))
    return 0 if report['passed'] else 2

if __name__=='__main__':raise SystemExit(main())
