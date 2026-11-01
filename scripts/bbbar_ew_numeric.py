#!/usr/bin/env python3
"""Evaluate the full bare EW native scalar form factors using original MI data."""
import argparse
import json
import os
from pathlib import Path
import time
from solver_probes import DEFAULT_WOLFRAM, execute, inside


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--root', type=Path, required=True)
    ap.add_argument('--output', type=Path, required=True)
    ap.add_argument('--stage', choices=['bare', 'ct', 'ct-reference', 'sectors'], default='bare')
    ap.add_argument('--source-work', type=Path)
    ap.add_argument('--inventory-report', type=Path)
    ap.add_argument('--ibp-output', type=Path)
    basis = ap.add_mutually_exclusive_group()
    basis.add_argument('--basis-file', type=Path)
    basis.add_argument('--derive-basis', action='store_true')
    ap.add_argument('--prts-output', type=Path)
    ap.add_argument('--pv-file', type=Path)
    args = ap.parse_args()
    root = args.root.resolve(strict=True); output = inside(root, args.output)
    output.mkdir(parents=True, exist_ok=False)
    work = output/'work'; work.mkdir(); (work/'tmp').mkdir()
    selected_code = Path(os.environ.get('HEP_CODE_ROOT', root)).resolve(strict=True)
    code_root = root if selected_code == root else inside(root, selected_code)
    env = {k:v for k,v in os.environ.items() if not k.startswith('HEP_EW_')}
    env.update(HEP_AGENT_ROOT=str(root), HEP_PROBE_DIR=str(work), TMPDIR=str(work/'tmp'), TMP=str(work/'tmp'), TEMP=str(work/'tmp'))
    bindings = {'source_work':'HEP_EW_SOURCE','inventory_report':'HEP_EW_INVENTORY',
                'ibp_output':'HEP_EW_IBP','basis_file':'HEP_EW_BASIS',
                'prts_output':'HEP_EW_PRTS','pv_file':'HEP_EW_PV'}
    inputs = {}
    for attr,key in bindings.items():
        value = getattr(args,attr)
        if value is not None:
            inputs[attr] = str(inside(root,value)); env[key] = inputs[attr]
    if args.derive_basis:
        env['HEP_EW_DERIVE_BASIS'] = '1'
    scope = {'bare':'Uncontracted bare EW numerical coefficients',
             'ct':'Uncontracted Born, field/parameter CT and actual PRTS-source coefficients',
             'ct-reference':'Independent symbolic Born-variation counterterm crosscheck',
             'sectors':'Independent native four-sector EW scalar generation'}[args.stage]
    report = {'passed':False, 'scope':scope, 'stage':args.stage, 'inputs':inputs,
              'derive_basis':args.derive_basis, 'code_root':str(code_root), 'executions':[]}
    start = time.monotonic()
    try:
        fixture = {'bare':'numeric.wls','ct':'counterterms.wls','ct-reference':'ct_reference.wls','sectors':'sectors.wls'}[args.stage]
        report['executions'].append(execute([str(DEFAULT_WOLFRAM),'-noinit','-script',str(code_root/'fixtures/bbbar_ew_scalar'/fixture)],work,env,'ew_numeric'))
        report['evidence'] = json.loads((work/'numeric_report.json').read_text()); report['passed'] = report['evidence']['passed'] is True
    except Exception as exc:
        report['error'] = f'{type(exc).__name__}: {exc}'
        if (work/'numeric_report.json').exists(): report['evidence'] = json.loads((work/'numeric_report.json').read_text())
    report['elapsed_seconds'] = time.monotonic()-start
    (output/'report.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({'passed':report['passed'],'report':str(output/'report.json')}))
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
