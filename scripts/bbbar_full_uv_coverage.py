#!/usr/bin/env python3
"""Independent full-source EW UV coverage check; preserves accepted workflow snapshots."""
import argparse
import json
import os
from pathlib import Path
import time
from solver_probes import DEFAULT_WOLFRAM, execute, inside


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--root',type=Path,required=True)
    ap.add_argument('--output',type=Path,required=True)
    ap.add_argument('--source-work',type=Path,required=True)
    ap.add_argument('--sectors-work',type=Path,required=True)
    ap.add_argument('--ct-work',type=Path,required=True)
    ap.add_argument('--basis-file',type=Path,required=True)
    ap.add_argument('--vertex-uv-work',type=Path,required=True)
    args = ap.parse_args()
    root=args.root.resolve(strict=True);out=inside(root,args.output);out.mkdir(parents=True,exist_ok=False)
    work=out/'work';work.mkdir();(work/'tmp').mkdir()
    selected=Path(os.environ.get('HEP_CODE_ROOT',root)).resolve(strict=True)
    code_root=root if selected==root else inside(root,selected)
    env=dict(os.environ,HEP_AGENT_ROOT=str(root),HEP_PROBE_DIR=str(work),TMPDIR=str(work/'tmp'),TMP=str(work/'tmp'),TEMP=str(work/'tmp'))
    for attr,key in [('source_work','SOURCE'),('sectors_work','SECTORS'),('ct_work','CT'),('basis_file','BASIS'),('vertex_uv_work','VERTEX')]:
        env['HEP_FULL_UV_'+key]=str(inside(root,getattr(args,attr)))
    report={'passed':False,'scope':'Independent native full-EW UV source coverage','inputs':{k:v for k,v in env.items() if k.startswith('HEP_FULL_UV_')},'executions':[]}
    start=time.monotonic()
    try:
        report['executions'].append(execute([str(DEFAULT_WOLFRAM),'-noinit','-script',str(code_root/'fixtures/bbbar_full_uv_coverage/check.wls')],work,env,'full_uv'))
        report['evidence']=json.loads((work/'uv_coverage_report.json').read_text());report['passed']=report['evidence']['passed'] is True
    except Exception as exc:
        report['error']=f'{type(exc).__name__}: {exc}'
        if (work/'uv_coverage_report.json').exists():report['evidence']=json.loads((work/'uv_coverage_report.json').read_text())
    report['elapsed_seconds']=time.monotonic()-start
    (out/'report.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({'passed':report['passed'],'report':str(out/'report.json')}))
    return 0 if report['passed'] else 2


if __name__=='__main__':raise SystemExit(main())
