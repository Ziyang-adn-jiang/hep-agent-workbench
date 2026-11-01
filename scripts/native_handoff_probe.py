#!/usr/bin/env python3
"""Read real small native files and exercise their handoff contracts.

Run through JobRunner on one CPU. Original team data remain read-only; only
small JSON evidence and copied failure samples are written under --output.
No Kira reduction, AMFlow solve, or scientific result is recomputed.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import time

from hep_agent.paths import Workspace, atomic_json
from hep_agent.scientific_artifacts import (
    ContractError, bind_coefficient_artifact, merge_numeric_entries,
    ordered_permutation, publish_native_part, reorder_coefficients,
    validate_rule_coverage,
)


def sample_config() -> dict:
    f = Path('/mnt/WG1/j.fagnoni')
    base = f / 'AMFlow/NNLO/factorizable/se1L+vtx1L_vtx1LCT/VV+eeV_bb1LCT'
    electron = base / 'VVeL_bb1LCT/s_6561_t_minus_956'
    other = f / 'AMFlow_extra/VVeL_bb1LCT_s_1000mbsq_theta_pi_over_4'
    duplicate = base / 'VVnoeL+eeV_bb1LCT/s_6561_t_minus_956'
    se = f / 'AMFlow/NNLO/se/se1L1LCT/VV1L1LCT/s_6561_t_minus_956'
    tables = []
    for name, folder in [('electron_D4', electron/'masters'),
                         ('electron_D6', electron/'masters_dim6'),
                         ('other_point_D6', other/'masters_dim6'),
                         ('duplicate_a_D6', duplicate/'masters_dim6'),
                         ('duplicate_b_D6', se/'masters_dim6')]:
        runner = folder/'AMFlow_run_chunked.m'
        text = runner.read_text()
        dims = set(re.findall(r'dim\s*->\s*([468])\s*-\s*2', text))
        if len(dims) != 1:
            raise ContractError(f'Cannot establish D0 from native runner: {runner}')
        tables.append({'name': name, 'table': str(folder/'MIs_rep.m'),
                       'D0': int(next(iter(dims))), 'D0_source': str(runner),
                       'cards': [str(x) for x in sorted(folder.glob('*/param_card.m'))]})
    return {
        'masters': ['/mnt/WG1/jiangzhu/WWg_dim8_kira_together/dim8/Masters.m',
                    '/mnt/WG1/jiangzhu/WWg_together/coefficients/dim8/Masters.m'],
        'bad_part': '/mnt/WG1/jiangzhu/ZZg_kira_together/BOX_D2_6094/coefficients/BOX$D2$6094[-1, 0, 0, 1, 0, 1, 0, 2, 1]/coefficient.m',
        'nonfinite_table': '/mnt/WG1/jiangzhu/Justin_ckeck/AAg/table_dim6.m',
        'tables': tables,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--wolfram', default='/usr/local/bin/WolframKernel')
    args = parser.parse_args()
    workspace = Workspace(args.root)
    output = workspace.writable(args.output)
    output.mkdir(parents=True, exist_ok=False)
    start = time.monotonic()
    report = {'passed': False, 'checks': [], 'cpu_affinity': sorted(os.sched_getaffinity(0)),
              'scope': 'native small-file handoff regression; no physics recalculation',
              'limitations': ['Numeric identities are only as complete as the inspected native card and runner.',
                              '177 real master keys use synthetic coefficients to test permutation; historical WWg amplitudes are not judged.',
                              'This does not verify a Ward identity, UV cancellation, or a finite amplitude.']}
    checks = report['checks']
    def check(name, passed, **detail):
        checks.append({'name': name, 'passed': bool(passed), **detail})
        if not passed:
            raise ContractError(name)
    def rejects(name, callback):
        try:
            callback()
        except ContractError as exc:
            check(name, True, rejection=str(exc))
        else:
            check(name, False)
    try:
        config = sample_config()
        atomic_json(output/'inputs.json', config)
        env = dict(os.environ, HEP_HANDOFF_CONFIG=str(output/'inputs.json'),
                   HEP_HANDOFF_REPORT=str(output/'native_inspection.json'))
        script = Path(__file__).resolve().parents[1]/'fixtures/native_contracts/inspect_sources.wls'
        with (output/'wolfram.stdout.log').open('w') as stdout, (output/'wolfram.stderr.log').open('w') as stderr:
            result = subprocess.run([args.wolfram, '-noprompt', '-script', str(script)],
                                    cwd=output, env=env, stdout=stdout, stderr=stderr)
        check('native_inspection_exited', result.returncode == 0, exit_code=result.returncode)
        native = json.loads((output/'native_inspection.json').read_text())
        left, right = native['master_orders']
        perm = ordered_permutation(left, right)
        moved = sum(i != j for i,j in enumerate(perm))
        check('real_177_basis_same_set_28_positions_differ', len(perm) == 177 and moved == 28, moved=moved)
        values = list(range(1,178))
        reordered = reorder_coefficients(values,left,right)
        check('explicit_permutation_preserves_binding', dict(zip(left,values)) == dict(zip(right,reordered)))
        zero = native['zero_vector']
        bound = bind_coefficient_artifact('native-zero-expression',left,8,{'route':'native-dimensional-remainder'},native['zero_inspection'],right)
        check('zero_native_expression_has_177_coefficients',len(zero)==177 and set(zero)=={0})
        atomic_json(output/'coefficient_binding.json',bound)
        coverage=validate_rule_coverage(left,left,left)
        check('zero_rules_keep_all_lhs',coverage['zero_rules']==177)
        rejects('missing_zero_lhs_rejected',lambda:validate_rule_coverage(left,left[1:],left))
        pending=output/'pendingcache';pending.mkdir();(pending/'resume.marker').write_text('retain this unfinished attempt\n')
        for name, source, inspection in [
            ('unresolved_part', config['bad_part'], native['bad_part']['inspection']),
            ('nonfinite_table', config['nonfinite_table'], native['nonfinite_table']['inspection'])]:
            copied=output/(name+'.m');shutil.copyfile(source,copied)
            destination=output/'published'/(name+'.m')
            rejects(name+'_not_published',lambda:publish_native_part(args.root,copied,destination,inspection,[],pending_cache=pending))
            check(name+'_retains_pending_cache',not destination.exists() and (pending/'resume.marker').exists())
        check('actual_nonfinite_positions_4_10',native['nonfinite_table']['nonfinite_positions']==[4,10])
        tables={row['name']:row for row in native['tables']}
        for name,row in tables.items():
            entries=row['entries']
            check(name+'_native_complete_numeric', bool(entries) and len(entries)==len(row['inspection']['keys']) and
                  all(entry['finite'] and entry['resolved'] and entry['numeric_coefficients'] and entry['boundary_point_matches_card'] for entry in entries),
                  integral_count=len(entries))
            merge_numeric_entries(entries,(-2,0))
        rejects('same_lhs_cross_point_rejected',lambda:merge_numeric_entries(tables['electron_D6']['entries']+tables['other_point_D6']['entries']))
        rejects('same_lhs_cross_dimension_rejected',lambda:merge_numeric_entries(tables['electron_D4']['entries']+tables['electron_D6']['entries']))
        duplicates=tables['duplicate_a_D6']['entries']+tables['duplicate_b_D6']['entries']
        merged=merge_numeric_entries(duplicates,(-2,0))
        duplicated=[key for key,value in merged.items() if len(value['sources'])>1]
        check('same_point_dimension_legitimate_duplicates_accepted',len(duplicated)==5,duplicate_keys=duplicated)
        # A valid new part publishes, while its resumable source remains intact.
        valid=output/'valid-zero-rules.m';valid.write_text('{probeMI[1] -> 0, probeMI[2] -> 0}\n')
        pub=publish_native_part(args.root,valid,output/'published/valid-zero-rules.m',
            {'source':str(valid),'finite':True,'resolved':True,'keys':['probeMI[1]','probeMI[2]'],'zero_keys':['probeMI[1]','probeMI[2]']},
            ['probeMI[1]','probeMI[2]'],pending_cache=pending)
        check('valid_explicit_zero_part_published',Path(pub['path']).exists() and valid.exists())
        report['passed']=True
    except Exception as exc:
        report['error']=f'{type(exc).__name__}: {exc}'
    report['elapsed_seconds']=round(time.monotonic()-start,6)
    atomic_json(output/'report.json',report)
    print(json.dumps({'passed':report['passed'],'checks':len(checks),'report':str(output/'report.json')},ensure_ascii=False))
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
