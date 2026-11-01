#!/usr/bin/env python3
"""Independent one-loop Pauli check of the actual QCD scalar form factors."""
import argparse
import json
from pathlib import Path
import time
import mpmath as mp
from bbbar_qcd_helicity import complex_number, saved


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--root', required=True, type=Path)
    ap.add_argument('--output', required=True, type=Path)
    ap.add_argument('--source', required=True, type=Path)
    a = ap.parse_args(); start = time.monotonic()
    root = a.root.resolve(strict=True); out = a.output.resolve(); out.relative_to(root)
    out.mkdir(parents=True, exist_ok=False)
    source = json.loads(a.source.read_text())
    if source.get('passed') is not True:
        raise ValueError('Actual QCD numerical form factors have not passed')
    mp.mp.dps = 80
    rows = {r['basis']:r for r in source['form_factors']}
    s, m, cf = mp.mpf(6561), mp.mpf(209)/50, mp.mpf(4)/3
    mw = mp.mpf(455053379865)/5662350161-mp.j*mp.mpf(10973472751)/10532049050
    mz = mp.mpf(411412685516)/4512982949-mp.j*mp.mpf(12685777834)/10172765829
    cw = mw/mz; sw = mp.sqrt(1-cw*cw)
    gl = (-mp.mpf(1)/2+sw*sw)/(cw*sw); gr=sw/cw
    photon_charge_product = mp.mpf(1)/3
    c = [complex_number(rows[f'ffB{i}']['finite']) for i in range(5,9)]
    # Fixed by the known gamma/Z current couplings, not by a numerical fit.
    photon = [(gl*c[b+2]-gr*c[b])/(gl-gr) for b in range(2)]
    extracted = [v*m*s/photon_charge_product for v in photon]
    beta = mp.sqrt(1-4*m*m/s)
    y = (1-beta)/(1+beta)
    # Bernreuther et al., hep-ph/0406046, Eqs4,13,20, x=-y+i0.
    published = cf/(8*mp.pi**2)*(2*y/(1-y*y))*(mp.log(y)+mp.j*mp.pi)
    zminus,zplus=(1-beta)/2,(1+beta)/2
    def integral(kappa):
        def f(u):
            z=u+mp.j*kappa*u*(1-u)*(1-2*u)
            dz=1+mp.j*kappa*(1-6*u+6*u*u)
            return dz*m*m/(m*m-s*z*(1-z))
        return mp.quad(f,[0,zminus,mp.mpf('.1'),mp.mpf('.5'),mp.mpf('.9'),zplus,1])*cf/(8*mp.pi**2)
    parameter=integral(mp.mpf('.3')); wrong_sheet=integral(-mp.mpf('.3'))
    checks=[]
    def check(name,error,tol):
        checks.append({'name':name,'passed':bool(error<mp.mpf(tol)),
                       'error':mp.nstr(error,35),'threshold':tol})
    check('independent_parameter_contour_matches_published_F2',abs(parameter-published), '1e-40')
    for b in range(2):
        check(f'actual_photon_Pauli_from_bottom_chirality_{b}',
              abs(extracted[b]-published)/max(abs(published),mp.mpf('1e-50')),'1e-20')
    check('actual_scalar_pair_equal_for_electron_chirality_plus',abs(c[0]-c[1]),'1e-20')
    check('actual_scalar_pair_equal_for_electron_chirality_minus',abs(c[2]-c[3]),'1e-20')
    checks.append({'name':'opposite_Feynman_sheet_is_nonzero_negative_control',
                   'passed':bool(abs(wrong_sheet-published)>mp.mpf('1e-8')),
                   'difference':saved(wrong_sheet-published)})
    checks.append({'name':'wrong_Gordon_sigma_sign_is_nonzero_negative_control',
                   'passed':bool(abs(-extracted[0]-published)>mp.mpf('1e-8')),
                   'difference':saved(-extracted[0]-published)})
    report={'passed':all(x['passed'] for x in checks),'checks':checks,
      'scope':'Independent finite one-loop electromagnetic Pauli component of actual QCD eight-structure amplitude; fixed external colour',
      'source':str(a.source),'point':{'s':'6561','mb':'4.18'},
      'normalization':'F2/GS^2, CF=4/3; vertex gamma^mu F1 + i sigma^{mu nu} q_nu F2/(2m), sigma=i[gamma,gamma]/2',
      'reference_source':'https://arxiv.org/pdf/hep-ph/0406046 (Eq4,13,20; physical x=-y+i0)',
      'extraction':'Cgamma_b=(gZlL*Cscalar_Rb-gZlR*Cscalar_Lb)/(gZlL-gZlR); F2=m*s*Cgamma/(gAl*gAd)',
      'parameter_integral':'CF/(8*pi^2) integral_0^1 dz m^2/[m^2-s*z*(1-z)-i0]; z=u+0.3i*u*(1-u)*(1-2u)',
      'published_F2_over_GS2':saved(published),'independent_parameter_F2_over_GS2':saved(parameter),
      'actual_extracted_F2_over_GS2':[saved(v) for v in extracted],
      'limitations':['This checks the Pauli component independently; it does not by itself certify every axial/Dirac finite structure.',
      'Stored input has 40 printed digits; acceptance is 1e-20, not the smaller internal oracle residual.',
      'No new MI or ODE production, and no original form-factor files were modified.'],
      'elapsed_seconds':time.monotonic()-start}
    (out/'report.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({'passed':report['passed'],'report':str(out/'report.json'),
                      'failed':[c['name'] for c in checks if not c['passed']]}))
    return 0 if report['passed'] else 2

if __name__=='__main__':
    raise SystemExit(main())
