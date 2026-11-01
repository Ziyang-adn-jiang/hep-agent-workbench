#!/usr/bin/env python3
"""Exact external-state Gram reduction and independent eight-current contraction."""
import argparse
import json
import os
from pathlib import Path
import time
import mpmath as mp
from bbbar_qcd_helicity import complex_number, saved
from bbbar_spinors import Spinors
from solver_probes import DEFAULT_WOLFRAM, execute, inside


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    for name in ('root', 'output', 'scalar-work', 'ew-basis-work', 'qcd-basis-work', 'finite'):
        ap.add_argument('--'+name, type=Path, required=True)
    a = ap.parse_args(); start = time.monotonic()
    root = a.root.resolve(strict=True); out = inside(root, a.output)
    out.mkdir(parents=True, exist_ok=False); work = out/'work'; work.mkdir(); (work/'tmp').mkdir()
    env = dict(os.environ, HEP_AGENT_ROOT=str(root), HEP_PROBE_DIR=str(work),
               HEP_EW_SCALAR_SOURCE=str(inside(root,a.scalar_work)),
               HEP_EW_BASIS_SOURCE=str(inside(root,a.ew_basis_work)),
               HEP_QCD_BASIS_SOURCE=str(inside(root,a.qcd_basis_work)),
               TMPDIR=str(work/'tmp'), TMP=str(work/'tmp'), TEMP=str(work/'tmp'))
    report = {'passed':False, 'scope':'Exact external-state Gram projection of 48 EW structures and all-helicity reconstruction; no independent loop calculation',
              'scientific_acceptance':False, 'checks':[], 'executions':[]}
    try:
        report['executions'].append(execute([str(DEFAULT_WOLFRAM),'-noinit','-script',
            str(Path(os.environ.get('HEP_CODE_ROOT', str(root)))/'fixtures/ew_gram/project.wls')],work,env,'gram'))
        projection = json.loads((work/'projection.json').read_text())
        report['projection'] = projection
        if projection.get('passed') is not True: raise ValueError('Exact Gram projection failed')
        final = json.loads(a.finite.read_text())
        if final.get('passed') is not True: raise ValueError('Finite source has failed')
        bare_dir = Path(final['sources']['bare']); bare = json.loads((bare_dir/'report.json').read_text())
        bare_ff = json.loads(Path(bare['source']).read_text())
        ct = json.loads(Path(final['sources']['counterterms']).read_text())
        raw_values = json.loads((bare_dir/'basis_values.json').read_text())
        mp.mp.dps=80; spin=Spinors(); mapping=[[complex_number(z) for z in row] for row in projection['mapping']]
        selected=[i-1 for i in projection['selected_indices']]
        # Explicit simple-current formula, independent of the 48-chain parser.
        qvalues=[]
        for h in spin.helicities:
            u1,v2,u3,v4=[spin.states[i][hel] for i,hel in enumerate(h)]
            e=[[ (spin.bar(v2)*spin.projector[p]*g*u1)[0] for g in spin.gamma] for p in (6,7)]
            b=[[ (spin.bar(u3)*spin.projector[p]*g*v4)[0] for g in spin.gamma] for p in (6,7)]
            vals=[sum(spin.metric[k]*e[i][k]*b[j][k] for k in range(4)) for i,j in ((0,0),(0,1),(1,0),(1,1))]
            vals += [(spin.bar(u3)*spin.projector[pb]*v4)[0]*(spin.bar(v2)*spin.projector[pe]*spin.slash(spin.momenta[2])*u1)[0]
                     for pe,pb in ((6,6),(6,7),(7,6),(7,7))]
            qvalues.append([vals[i] for i in selected])
        ewvalues=[[complex_number(z) for z in raw_values[f'QAew{i+1}']] for i in range(48)]
        def check(name,error,tol='1e-20'):
            report['checks'].append({'name':name,'passed':bool(error<mp.mpf(tol)),
                                     'scaled_error':mp.nstr(error,30),'threshold':tol})
        for j in range(48):
            predicted=[sum(c*v for c,v in zip(mapping[j],qvalues[h])) for h in range(16)]
            error=max(abs(predicted[h]-ewvalues[j][h])/max(1,abs(ewvalues[j][h])) for h in range(16))
            check(f'Exact-trace compressed EW basis {j+1} all 16 helicities',error)
        coeff={part:[mp.mpc(0) for _ in range(48)] for part in ('constant','hadronic')}
        ingredients={part:[[] for _ in range(48)] for part in coeff}
        for row in bare_ff['form_factors']:
            i=int(row['basis'].removeprefix('ewB'))-1
            value=complex_number(next(c['value'] for c in row['coefficients'] if c['epsilon_power']==0))
            coeff['constant'][i]+=value; ingredients['constant'][i].append(value)
        for name,sgn in [('actual_source_tadpoles',-1),('parameter_ct',1),('field_ct',1)]:
            for row in ct['form_factors'][name]:
                i=int(row['basis'].removeprefix('ewB'))-1
                c=next(c for c in row['coefficients'] if c['epsilon_power']==0)
                for part in coeff:
                    value=sgn*complex_number(c[part]);coeff[part][i]+=value;ingredients[part][i].append(value)
        losses=[]; reduced={}
        for part in coeff:
            reduced[part]=[sum(coeff[part][j]*mapping[j][k] for j in range(48)) for k in range(len(selected))]
            for h in range(16):
                terms8=[c*v for c,v in zip(reduced[part],qvalues[h])]
                result=sum(terms8); expected=complex_number(final['helicity_amplitudes'][h]['EW_finite_over_EL4'][part])
                check(f'Compressed finite {part} helicity {spin.helicities[h]}',abs(result-expected)/max(1,abs(expected)))
                if abs(expected)>mp.mpf('1e-30'):
                    terms48=[coeff[part][j]*ewvalues[j][h] for j in range(48)]
                    assembly=[x*ewvalues[j][h] for j in range(48) for x in ingredients[part][j]]
                    def loss(terms):return max(mp.mpf(0),mp.log10(sum(abs(x) for x in terms)/abs(expected)))
                    losses.append({'helicities':list(spin.helicities[h]),'part':part,
                      'digits_lost_48_combined':mp.nstr(loss(terms48),20),
                      'digits_lost_full_assembly':mp.nstr(loss(assembly),20),
                      'digits_lost_compressed':mp.nstr(loss(terms8),20)})
        report.update({'rank':projection['rank'],'selected_candidate_indices':projection['selected_indices'],
          'reduced_finite_coefficients':{k:[saved(x) for x in v] for k,v in reduced.items()},'cancellation_diagnostics':losses,
          'maximum_full_assembly_digits_lost':max(float(x['digits_lost_full_assembly']) for x in losses),
          'source':str(a.finite),'sources':{'scalar_work':str(a.scalar_work),'ew_basis_work':str(a.ew_basis_work),'qcd_basis_work':str(a.qcd_basis_work)},
          'limitations':['Pointwise exact physical-state Gram identity, not a general symbolic Fierz library or a second loop calculation.',
          'All 16 helicities checked; cancellation digits exclude symmetry-zero amplitudes below 1e-30.',
          'Input coefficients and stored direct basis values have 40 printed digits; fixed acceptance remains 1e-20. Cancellation diagnostics are not certified accuracy estimates.',
          'Only external-state contractions use dimension four; frozen dimensional loop amplitudes are unchanged.']})
        report['passed']=all(c['passed'] for c in report['checks'])
    except Exception as exc:
        report['error']=f'{type(exc).__name__}: {exc}'
        if (work/'projection.json').exists():
            try: report['projection']=json.loads((work/'projection.json').read_text())
            except json.JSONDecodeError: report['projection_parse_error']='Wolfram projection.json is not valid JSON; raw file retained'
    report['elapsed_seconds']=time.monotonic()-start
    (out/'report.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({'passed':report['passed'],'report':str(out/'report.json'),'error':report.get('error')}))
    return 0 if report['passed'] else 2


if __name__=='__main__':raise SystemExit(main())
