#!/usr/bin/env python3
"""Consume original ABISS NLO sectors and native same-point MI through JobRunner."""
from __future__ import annotations
import argparse
import json
import os
from pathlib import Path
import time
from hep_agent.native_assembly import native_bbbar_manifest
from hep_agent.scientific_artifacts import NumericIdentity, assert_numerical_identity, validate_rule_coverage
from solver_probes import DEFAULT_WOLFRAM, execute, inside


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--regression-series', type=Path)
    parser.add_argument('--manifest', type=Path)
    parser.add_argument('--wolfram', type=Path, default=DEFAULT_WOLFRAM)
    args = parser.parse_args()
    root = args.root.resolve(strict=True)
    output = inside(root, args.output if args.output.is_absolute() else root / args.output)
    output.mkdir(parents=True, exist_ok=False)
    work = output / 'work'; work.mkdir(); (work / 'tmp').mkdir()
    manifest = json.loads(inside(root, args.manifest).read_text()) if args.manifest else native_bbbar_manifest()
    (work / 'source_manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
    code = Path(os.environ.get('HEP_CODE_ROOT', root))
    report = {'passed': False, 'scope': manifest['scope'], 'profile_id': manifest['profile_id'],
              'scientific_acceptance': False, 'full_helicity_amplitude_available': False,
              'checks': [], 'executions': [], 'limitations': manifest['limitations'],
              'producer_mode': 'original_ABISS_coefficients_and_native_boundary_reuse',
              'cpu_affinity': sorted(os.sched_getaffinity(0)) if hasattr(os, 'sched_getaffinity') else None}
    start = time.monotonic()
    try:
        env = dict(os.environ)
        env.update(HEP_NATIVE_ASSEMBLY_WORK=str(work),
                   HEP_NATIVE_IR_OPERATOR=str(code / 'fixtures/bbbar_one_loop/ir_operator.wl'),
                   HEP_NATIVE_REGRESSION_SERIES=str(args.regression_series or ''),
                   TMPDIR=str(work / 'tmp'), TMP=str(work / 'tmp'), TEMP=str(work / 'tmp'))
        report['executions'].append(execute([str(args.wolfram), '-noinit', '-script',
                                            str(code / 'fixtures/native_assembly/assemble.wls')],
                                           work, env, 'native_assembly'))
        native = json.loads((work / 'native_assembly.json').read_text())
        for card in native['card_identities']:
            actual = NumericIdentity.from_dict(card)
            expected = NumericIdentity.from_dict({
                **card, 'point': {'s': '6561', 't': '-956'},
                'mass_values': card['expected_mass_values'],
                'normalization': {'prefactor_per_loop': card['expected_prefactor'], 'loop_count': 1},
                'scaling': {key: '1' for key in card['scaling']},
                'epsilon_range': [-2, 2]})
            assert_numerical_identity(actual, expected, epsilon_range=(-2, 2))
            validate_rule_coverage(card['ordered_master_lhs'], card['actual_master_lhs'],
                                   card['actual_zero_master_lhs'])
        for row in native['master_sources']:
            needed = set(row['required_lhs'])
            actual = [key for key in row['actual_lhs'] if key in needed]
            validate_rule_coverage(row['required_lhs'], actual)
        report['identity_validation'] = {'passed': True, 'family_card_count': len(native['card_identities']),
                                         'consumer_dimension_count': len(native['master_sources']),
                                         'epsilon_consumer_bound': 'coefficients >= epsilon^-2, one-loop MIs >= epsilon^-2, declared input through epsilon^2 or deeper'}
        report['checks'] = native['checks'] + [{'name': 'Per-family native numerical identities and actual rule coverage', 'passed': True}]
        report['evidence_scope'] = native['evidence_scope']
        report['result_summary'] = {'point': manifest['point'], 'finite_scheme': manifest['ir']['scheme'],
                                    'normalization': manifest['normalization'],
                                    'assembled_laurent': native['assembled_laurent']}
        report['passed'] = native['passed'] is True
    except Exception as exc:
        report['error'] = f'{type(exc).__name__}: {exc}'
    if (work / 'native_assembly.json').exists():
        report['mathematical_evidence'] = json.loads((work / 'native_assembly.json').read_text())
        if not report['checks']:
            report['checks'] = report['mathematical_evidence'].get('checks', [])
    report['elapsed_seconds'] = round(time.monotonic() - start, 6)
    report['artifacts'] = {name: str(work / name) for name in
                           ['source_manifest.json', 'native_assembly.json', 'sector_series.m',
                            'dimension_series.m', 'assembled_series.m']}
    (output / 'report.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps({'passed': report['passed'], 'report': str(output / 'report.json')}))
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
