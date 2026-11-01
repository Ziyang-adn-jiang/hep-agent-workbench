#!/usr/bin/env python3
"""Evaluate archived bbbar NLO ordered Born interferences at their exact reference point.

This baseline is an input-reuse and sector Laurent audit. It does not supply the
missing bare neutral self-energy, reconstruct helicity amplitudes, or claim UV/IR
cancellation. Run through JobRunner; historical source directories are read-only.
"""
from __future__ import annotations
import argparse
import json
import os
from pathlib import Path
import time
from solver_probes import DEFAULT_WOLFRAM, execute, inside

SOURCE = Path('/mnt/WG1/j.fagnoni/EW_QCD_BFM_WORK')
AMFLOW = Path('/mnt/WG1/j.fagnoni/AMFlow/NNLO')
TABLES = Path('/mnt/WG1/ziyanghuang/my_kira_project/Seasyde_result/NNLO_1L_1L')


def source_manifest() -> dict:
    components = {'born': ('born', [4]), 'bottom_qcd_raw': ('NLO/vtx/vtx1L/bbg', [4, 6]),
                  'bottom_ew_raw': ('NLO/vtx/vtx1L/bbV+S', [4, 6]),
                  'electron_ew_raw': ('NLO/vtx/vtx1L/eeV', [4, 6]),
                  'box_aaza_raw': ('NLO/box/box1L/AA_ZA', [4, 6]),
                  'box_zz_raw': ('NLO/box/box1L/ZZ', [4, 6]),
                  'box_ww_raw': ('NLO/box/box1L/WW', [4, 6]),
                  'bottom_field_ct': ('NLO/vtx/vtx1LCT/bb1LCT', [4]),
                  'electron_field_ct': ('NLO/vtx/vtx1LCT/ee1LCT', [4]),
                  'neutral_parameter_ct': ('NLO/se/se1LCT/VV1LCT', [4])}
    mi_groups = ['box/box1L1LCT/AA1LCT_ZA1LCT', 'box/box1L1LCT/ZZ1LCT',
                 'box/box1L1LCT/WW1LCT', 'vtx/vtx1L1LCT/bbg+V+S1LCT',
                 'se/se1L1LCT/VV1L1LCT']
    tops = ['VVnoeL_A00', 'VVnoeL_A11mw', 'VVnoeL_A11mz', 'VVnoeL_A16mw', 'VVnoeL_A16mz']
    return {
        'point': {'s_GeV2': '6561', 't_GeV2': '-956', 'mu_GeV': '1'},
        'components': {key: {str(d): str(SOURCE / rel / f'result_dim{d}.m') for d in dims}
                       for key, (rel, dims) in components.items()},
        'master_files': {str(d): [str(AMFLOW / group / 's_6561_t_minus_956' /
                                  ('masters' if d == 4 else 'masters_dim6') / 'MIs_rep.m')
                                for group in mi_groups] for d in [4, 6]},
        's_only_tables': [{'topology': top, 'point': str(TABLES / 'Justin_1L_result/results' / top / 'ZPole/s008100_c22.m'),
                          'provenance': str(TABLES / top / '_provenance.m'),
                          'boundary': str(TABLES / top / 'BC' / f'bcs_{top.split("_")[-1]}.m')}
                         for top in tops],
        'couplings': '/home/ziyanghuang/ABISS/Abiss-main/src/models/couplings_BGF.m',
        'counterterms': '/mnt/WG1/j.fagnoni/OS_CT_reps/1LCT_BFM/EW+QCD/1LCT_EW+QCD.m',
        'eev_d6_reference': str(SOURCE / 'NNLO/factorizable/se1L+vtx1L_vtx1LCT/VV+eeV_bb1LCT/VVnoeL+eeV_bb1LCT/masters_dim6/MIs_rep_s_1000mbsq_theta_pi_over_4.m'),
        'missing_components': ['bare_neutral_self_energy'],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--wolfram', type=Path, default=DEFAULT_WOLFRAM)
    args = parser.parse_args()
    root = args.root.resolve(strict=True)
    output = inside(root, args.output if args.output.is_absolute() else root / args.output)
    output.mkdir(parents=True, exist_ok=False)
    work = output / 'work'; work.mkdir()
    started = time.monotonic()
    report = {'passed': False, 'scope': 'Archived bbbar sector Laurent baseline: ordered loop-times-Born-conjugate interference, initial spins averaged, fixed external colour; incomplete NLO',
              'checks': [], 'executions': [], 'full_amplitude_available': False,
              'full_nlo_available': False, 'scientific_acceptance': False,
              'limitations': ['Bare neutral self-energy is missing from the historical NLO archive.',
                              'This is an ordered interference, not a helicity amplitude or physical cross section.',
                              'No complete Ward, UV or IR cancellation is asserted by this baseline.',
                              'The hadronic DeltaAlpha/alpha input remains a symbolic coefficient.']}
    manifest = source_manifest()
    (work / 'source_manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
    try:
        tmp = work / 'tmp'; tmp.mkdir()
        env = dict(os.environ)
        env.update({'HEP_BBBAR_WORK': str(work), 'HEP_AGENT_ROOT': str(root),
                    'TMPDIR': str(tmp), 'TMP': str(tmp), 'TEMP': str(tmp)})
        fixture = Path(os.environ.get('HEP_CODE_ROOT', str(root))) / 'fixtures/bbbar_one_loop/baseline.wls'
        report['executions'].append(execute([str(args.wolfram), '-noinit', '-script', str(fixture)], work, env, 'bbbar_baseline'))
        result = json.loads((work / 'baseline.json').read_text())
        report['mathematical_evidence'] = result
        report['checks'] = result.get('checks', [])
        report['result_summary'] = result.get('result_summary', {})
        report['passed'] = result.get('passed') is True
        if not report['passed']:
            report['error'] = result.get('error', 'One or more baseline evaluation checks failed')
    except Exception as exc:
        report['error'] = f'{type(exc).__name__}: {exc}'
        if (work / 'baseline.json').exists():
            report['mathematical_evidence'] = json.loads((work / 'baseline.json').read_text())
    report['elapsed_seconds'] = round(time.monotonic() - started, 6)
    report['artifacts'] = {'source_manifest': str(work / 'source_manifest.json'),
                           'baseline': str(work / 'baseline.json'), 'sector_series': str(work / 'sector_series.m')}
    (output / 'report.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps({'passed': report['passed'], 'report': str(output / 'report.json')}))
    return 0 if report['passed'] else 1

if __name__ == '__main__':
    raise SystemExit(main())
