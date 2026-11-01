#!/usr/bin/env python3
"""Assemble and independently test the finite EW helicity amplitude at one point."""
import argparse
import json
from pathlib import Path
import time

import mpmath as mp
from bbbar_qcd_helicity import complex_number,saved


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root',type=Path,required=True)
    p.add_argument('--bare',type=Path,required=True)
    p.add_argument('--counterterms',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--prts',type=Path,help='Actual accepted PRTS report')
    p.add_argument('--reference',type=Path,help='Actual independent combined interference report')
    p.add_argument('--sectors',type=Path,help='JSON mapping the four native sector names to actual numeric report paths')
    args=p.parse_args();start=time.monotonic();root=args.root.resolve(strict=True)
    args.output.resolve().relative_to(root);args.output.mkdir(parents=True,exist_ok=False)
    bare=json.loads((args.bare/'report.json').read_text())
    ct=json.loads(args.counterterms.read_text())
    prts_path=args.prts or root/'experiments/goal_5h_20261031/prts-a4/report.json'
    prts=json.loads(prts_path.read_text())
    if any(d.get('passed') is not True for d in [bare,ct,prts]):raise ValueError('A required source has failed acceptance')
    mp.mp.dps=70
    values={k:[complex_number(z) for z in val] for k,val in json.loads((args.bare/'basis_values.json').read_text()).items()}
    helicities=[row['helicities'] for row in bare['helicity_amplitudes']]
    born=[complex_number(row['born_over_EL2']) for row in bare['helicity_amplitudes']]
    bare_values={power:[complex_number(next(c['value'] for c in row['bare_EW_over_EL4'] if c['epsilon_power']==power)) for row in bare['helicity_amplitudes']] for power in (-2,-1,0)}
    def contraction(rows):
        result={power:{part:[mp.mpc(0) for _ in range(16)] for part in ('constant','hadronic')} for power in (-2,-1,0)}
        for row in rows:
            key='QAew'+row['basis'].removeprefix('ewB')
            for c in row['coefficients']:
                for part in ('constant','hadronic'):
                    number=complex_number(c[part]);v=result[c['epsilon_power']][part]
                    result[c['epsilon_power']][part]=[a+number*b for a,b in zip(v,values[key])]
        return result
    sectors={name:contraction(rows) for name,rows in ct['form_factors'].items()}
    checks=[]
    def check(name,error,threshold='1e-20'):
        checks.append({'name':name,'passed':bool(error<mp.mpf(threshold)),'scaled_error':mp.nstr(error,30),'threshold':threshold})
    check('Independent tree CT generation reproduces all Born helicities',max(abs(a-b) for a,b in zip(born,sectors['born'][0]['constant'])))
    s,t,m=mp.mpf(6561),mp.mpf(-956),mp.mpf(209)/50;u=2*m*m-s-t
    beta=mp.sqrt(1-4*m*m/s);ratio=(1+beta*beta)/(2*beta)
    logx=mp.log((1-beta)/(1+beta))+mp.j*mp.pi
    logtu=mp.log((m*m-t)/(m*m-u));ell=mp.log(4*mp.pi)-mp.euler+mp.log(1/s)
    qe,qb=-mp.mpf(1),-mp.mpf(1)/3
    ir2=-2*qe*qe/(16*mp.pi**2)
    ir1=(-qe*qe*(3+2*mp.j*mp.pi)-2*qb*qb*(1+ratio*logx)+4*qe*qb*logtu-2*qe*qe*ell)/(16*mp.pi**2)
    ren={power:{part:[] for part in ('constant','hadronic')} for power in (-2,-1,0)}
    for power in (-2,-1,0):
        for part in ('constant','hadronic'):
            for i in range(16):
                value=(bare_values[power][i] if part=='constant' else 0)
                value-=sectors['actual_source_tadpoles'][power][part][i]
                value+=sectors['parameter_ct'][power][part][i]+sectors['field_ct'][power][part][i]
                ren[power][part].append(value)
    native_sectors={}
    sector_paths=json.loads(args.sectors.read_text()) if args.sectors else {}
    for name in ('bottom_vertex','electron_vertex','boxes','neutral_selfenergy'):
        path=Path(sector_paths[name]) if args.sectors else root/f'experiments/bbbar_v1_20261031/ew_sector_numeric_a_{name}/work/numeric_report.json'
        data=json.loads(path.read_text())
        if data.get('passed') is not True:raise ValueError(f'Native sector failed: {name}')
        rows=[{'basis':row['basis'],'coefficients':[{'epsilon_power':c['epsilon_power'],'constant':c['value'],'hadronic':{'real':'0','imaginary':'0'}} for c in row['coefficients']]} for row in data['form_factors']]
        native_sectors[name]=contraction(rows)
    for power in (-2,-1,0):
        residual=[bare_values[power][i]-sectors['actual_source_tadpoles'][power]['constant'][i]-sum(value[power]['constant'][i] for value in native_sectors.values()) for i in range(16)]
        check(f'Actual four native sectors plus PRTS source reconstruct whole bare epsilon^{power}',max(abs(x) for x in residual)/max(1,max(abs(x) for x in bare_values[power])))
    for i,h in enumerate(helicities):
        for power,ir in [(-2,ir2),(-1,ir1)]:
            check(f'Helicity {h} renormalized EW minus independent IR epsilon^{power}',abs(ren[power]['constant'][i]-ir*born[i])/max(1,abs(born[i])))
            check(f'Helicity {h} hadronic epsilon^{power}',abs(ren[power]['hadronic'][i])/max(1,abs(born[i])))
    no_ct=[bare_values[-1][i]-sectors['actual_source_tadpoles'][-1]['constant'][i]-ir1*born[i] for i in range(16)]
    checks.append({'name':'Negative control: omitting actual parameter and field CT fails IR closure','passed':bool(max(abs(x) for x in no_ct)>mp.mpf('1e-8')),'max_residual':mp.nstr(max(abs(x) for x in no_ct),40)})
    wrong_ir=[ren[-1]['constant'][i]+ir1*born[i] for i in range(16)]
    checks.append({'name':'Negative control: reversing IR sign fails','passed':bool(max(abs(x) for x in wrong_ir)>mp.mpf('1e-8'))})
    interference={part:sum(ren[0][part][i]*mp.conj(born[i]) for i in range(16))/4 for part in ('constant','hadronic')}
    original=json.loads((args.reference or root/'experiments/bbbar_v1_20261031/combined_b/report.json').read_text())['result_summary']['EW']['finite']
    expected={'constant':complex_number(original['constant']),'hadronic':complex_number(original['hadronic_delta_alpha_over_alpha'])}
    for part in ('constant','hadronic'):
        check('Independent original full d-dimensional finite Born interference '+part,abs(interference[part]-expected[part])/max(1,abs(expected[part])))
    rows=[]
    for i,h in enumerate(helicities):
        rows.append({'helicities':h,'born_over_EL2':saved(born[i]),'EW_finite_over_EL4':{part:saved(ren[0][part][i]) for part in ('constant','hadronic')},
                     'subtracted_poles':[{'epsilon_power':power,'value':saved(ren[power]['constant'][i]-ir*born[i])} for power,ir in [(-2,ir2),(-1,ir1)]]})
    sector_interferences={name:[{'epsilon_power':power,**{part:saved(sum(value[power][part][i]*mp.conj(born[i]) for i in range(16))/4) for part in ('constant','hadronic')}} for power in (-2,-1,0)] for name,value in {**sectors,**native_sectors}.items()}
    report={'passed':all(c['passed'] for c in checks),'checks':checks,'elapsed_seconds':time.monotonic()-start,'helicity_amplitudes':rows,'sector_ordered_interferences':sector_interferences,'bare_ordered_interference':bare['bare_ordered_interference'],
            'ordered_interference':{part:saved(v) for part,v in interference.items()},'reference_interference':{part:saved(v) for part,v in expected.items()},
            'difference':{part:saved(interference[part]-expected[part]) for part in ('constant','hadronic')},
            'independent_IR_operator':{'epsilon_minus2':saved(ir2),'epsilon_minus1':saved(ir1)},
            'sources':{'bare':str(args.bare),'counterterms':str(args.counterterms),'PRTS':str(prts_path)},
            'finite_scheme':'Minimal Laurent poles at amplitude level with four-dimensional external helicities; independently compared to original d-dimensional Born interference after its own pole subtraction.',
            'normalization':'Born EL^2, EW finite EL^4 removed; fixed external colour; H=DeltaAlpha_had5/alpha explicit. Interference initial 1/4, no Nc or 2Re.',
            'scientific_acceptance':False,'scope':'Full EW helicity candidate with explicit PRTS ledger, parameter/field CT and independent IR. Acceptance requires all checks plus human review.'}
    (args.output/'report.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({'passed':report['passed'],'failed':[c for c in checks if not c['passed']],'difference':report['difference'],'report':str(args.output/'report.json')}))
    return 0 if report['passed'] else 2


if __name__=='__main__':raise SystemExit(main())
