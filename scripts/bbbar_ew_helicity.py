#!/usr/bin/env python3
"""Validate EW Dirac bases against FORM, then contract actual bare coefficients."""
import argparse
import json
from pathlib import Path
import time

import mpmath as mp
from bbbar_qcd_helicity import complex_number,saved
from bbbar_spinors import Spinors


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root',type=Path,required=True)
    p.add_argument('--basis-qa',type=Path,required=True)
    p.add_argument('--source',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--qcd-formfactors',type=Path,help='Actual numerical QCD native report')
    p.add_argument('--qcd-helicity',type=Path,help='Actual independent QCD helicity report')
    args=p.parse_args();start=time.monotonic();root=args.root.resolve(strict=True)
    args.output.resolve().relative_to(root);args.output.mkdir(parents=True,exist_ok=False)
    qa=json.loads((args.basis_qa/'report.json').read_text())
    basis=json.loads((args.basis_qa/'basis.json').read_text())
    source=json.loads(args.source.read_text())
    if qa.get('passed') is not True or source.get('passed') is not True:raise ValueError('Inputs have failed acceptance')
    mp.mp.dps=70;spin=Spinors();values=spin.evaluate_all(basis)
    checks=[]
    def check(name,error,threshold='1e-20'):
        checks.append({'name':name,'passed':bool(error<mp.mpf(threshold)),'scaled_error':mp.nstr(error,30),'threshold':threshold})
    for key,alias in qa.get('aliases',{}).items():
        check(f'Exact declared shared basis {key} = {alias}',max(abs(a-b) for a,b in zip(values[key],values[alias])))
    for row in qa['traces']:
        left,right=values[row['loop_basis']],values[row['tree_basis']]
        calculated=sum(a*mp.conj(b) for a,b in zip(left,right))/4
        expected=complex_number(row['value'])
        check(f"FORM trace {row['loop_basis']} x {row['tree_basis']}*",abs(calculated-expected)/max(1,abs(expected)))
    qcd=json.loads((args.qcd_formfactors or root/'experiments/goal_5h_20261031/formfactor-numeric-a7/work/probe_report.json').read_text())
    born=[sum(complex_number(qcd['form_factors'][j]['born'])*values[f'QAqcd{j+1}'][i] for j in range(4)) for i in range(16)]
    previous=json.loads((args.qcd_helicity or root/'experiments/goal_5h_20261031/qcd-helicity-a2/report.json').read_text())
    check('Generic basis evaluator reproduces all frozen Born helicities',max(abs(a-complex_number(row['born_over_EL2'])) for a,row in zip(born,previous['helicity_amplitudes'])))
    bare={order:[mp.mpc(0) for _ in range(16)] for order in (-2,-1,0)}
    for row in source['form_factors']:
        key='QAew'+row['basis'].removeprefix('ewB')
        for coefficient in row['coefficients']:
            order=coefficient['epsilon_power'];number=complex_number(coefficient['value'])
            bare[order]=[a+number*b for a,b in zip(bare[order],values[key])]
    rows=[]
    for i,h in enumerate(spin.helicities):
        rows.append({'helicities':list(h),'born_over_EL2':saved(born[i]),'bare_EW_over_EL4':[{'epsilon_power':order,'value':saved(bare[order][i])} for order in (-2,-1,0)]})
    interference=[{'epsilon_power':order,'value':saved(sum(bare[order][i]*mp.conj(born[i]) for i in range(16))/4)} for order in (-2,-1,0)]
    report={'passed':all(r['passed'] for r in checks),'checks':checks,'elapsed_seconds':time.monotonic()-start,
            'helicity_amplitudes':rows,'bare_ordered_interference':interference,'source':str(args.source),'basis_qa':str(args.basis_qa),
            'scope':'Bare EW only; tadpole completion/PRTS, field and parameter CT, and IR subtraction pending. Spin-sum here is 4D, so raw finite interference need not equal archived d-dimensional Born contraction before subtraction.',
            'normalization':'Born EL^2 removed, bare EW EL^4 removed; fixed colour; individual amplitudes unaveraged; interference initial 1/4, no Nc or 2Re.',
            'scientific_acceptance':False}
    (args.output/'report.json').write_text(json.dumps(report,indent=2)+'\n')
    (args.output/'basis_values.json').write_text(json.dumps({key:[saved(v) for v in val] for key,val in values.items()},indent=2)+'\n')
    print(json.dumps({'passed':report['passed'],'checks':len(checks),'failed':[r for r in checks if not r['passed']][:4],'interference':interference,'report':str(args.output/'report.json')}))
    return 0 if report['passed'] else 2


if __name__=='__main__':raise SystemExit(main())
