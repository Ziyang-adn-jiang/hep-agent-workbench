#!/usr/bin/env python3
"""Compare full 219-graph EW coefficients with independently reduced sectors."""
import argparse
import json
from pathlib import Path
import mpmath as mp
from bbbar_qcd_helicity import complex_number


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--root', type=Path, required=True)
    ap.add_argument('--output', type=Path, required=True)
    ap.add_argument('--ct', type=Path, required=True)
    ap.add_argument('--bare-report', type=Path)
    ap.add_argument('--sector-reports', type=Path, nargs=4,
                    metavar=('BOTTOM','ELECTRON','BOXES','NEUTRAL'))
    args = ap.parse_args()
    root = args.root.resolve(strict=True); out = args.output.resolve(); out.relative_to(root)
    out.mkdir(parents=True, exist_ok=False)
    base = root/'experiments/bbbar_v1_20261031'
    names = ['bottom_vertex','electron_vertex','boxes','neutral_selfenergy']
    sector_paths = args.sector_reports or [base/('ew_sector_numeric_a_'+p)/'work/numeric_report.json' for p in names]
    paths = {'bare':args.bare_report or base/'ew_numeric_d/work/numeric_report.json',
             'ct':args.ct, **dict(zip(names,sector_paths))}
    for path in paths.values():
        path.resolve(strict=True).relative_to(root)
    reports = {k:json.loads(p.read_text()) for k,p in paths.items()}
    if not all(x['passed'] is True for x in reports.values()):
        raise ValueError('Every source must have passed its own checks')
    mp.mp.dps = 60
    def values(rows, field):
        return {(r['basis'],c['epsilon_power']):complex_number(c[field])
                for r in rows for c in r['coefficients']}
    bare = values(reports['bare']['form_factors'],'value')
    tad = values(reports['ct']['form_factors']['actual_source_tadpoles'],'constant')
    components = [values(reports[p]['form_factors'],'value') for p in paths if p not in ['bare','ct']]
    rows = []
    for key,value in bare.items():
        reconstructed = tad[key]+sum(c[key] for c in components)
        error = abs(value-reconstructed)/max(1,abs(value))
        rows.append({'basis':key[0],'epsilon_power':key[1],'scaled_error':mp.nstr(error,35),
                     'passed':bool(error<mp.mpf('1e-30'))})
    report = {'passed':all(r['passed'] for r in rows), 'scope':'219 bare EW graphs = 163 four-sector graphs + 56 actual source tadpole insertions; coefficient-level equality',
              'threshold':'1e-30 (JSON coefficients contain 40 decimal digits)',
              'checks':rows,'sources':{k:str(v) for k,v in paths.items()},
              'worst_scaled_error':mp.nstr(max(mp.mpf(r['scaled_error']) for r in rows),35),
              'scientific_acceptance':False}
    (out/'report.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({'passed':report['passed'],'worst_scaled_error':report['worst_scaled_error'],'report':str(out/'report.json')}))
    return 0 if report['passed'] else 2


if __name__ == '__main__':
    raise SystemExit(main())
