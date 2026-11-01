"""Native bbbar NLO assembly contract, independent of historical replay recipes.

The amplitude coefficients are original ABISS results.  Same-point AMFlow
libraries supply numerical masters; no amplitude is reconstructed from a
factorizable two-loop coefficient.  Preparation never launches a calculation.
"""
from __future__ import annotations

from pathlib import Path
import sys
import json
import shutil

from .schemas import TaskSpec

SOURCE = Path('/mnt/WG1/j.fagnoni/EW_QCD_BFM_WORK')
AMFLOW = Path('/mnt/WG1/j.fagnoni/AMFlow/NNLO')
POINT_FOLDER = 's_6561_t_minus_956'
PROFILE = 'bbbar-native-nlo-fixedpoint-v1'
NATIVE_SCOPE = ('Original ABISS bbbar NLO QCD/EW ordered Born interference, '
                'direct original neutral self energies, same-point native AMFlow masters, '
                'existing OS/CMS counterterms and minimal-poles IR remainder')


def native_bbbar_manifest() -> dict:
    """Return the single supported benchmark, with every source choice explicit."""
    noel = 'factorizable/se1L+vtx1L_vtx1LCT/VV+eeV_bb1LCT/VVnoeL+eeV_bb1LCT'
    el = 'factorizable/se1L+vtx1L_vtx1LCT/VV+eeV_bb1LCT/VVeL_bb1LCT'
    bottom = 'vtx/vtx1L1LCT/bbg+V+S1LCT'
    definitions = [
        ('born', 'born', [4], None),
        ('bottom_qcd_raw', 'NLO/vtx/vtx1L/bbg', [4, 6], bottom),
        ('bottom_ew_raw', 'NLO/vtx/vtx1L/bbV+S', [4, 6], bottom),
        ('electron_ew_raw', 'NLO/vtx/vtx1L/eeV', [4, 6], noel),
        ('neutral_selfenergy_closed_electron', 'NLO/se/se1L/VV/VVeL', [4, 6], el),
        ('neutral_selfenergy_other', 'NLO/se/se1L/VV/VVnoeL', [4, 6], noel),
        ('box_aaza_raw', 'NLO/box/box1L/AA_ZA', [4, 6], 'box/box1L1LCT/AA1LCT_ZA1LCT'),
        ('box_zz_raw', 'NLO/box/box1L/ZZ', [4, 6], 'box/box1L1LCT/ZZ1LCT'),
        ('box_ww_raw', 'NLO/box/box1L/WW', [4, 6], 'box/box1L1LCT/WW1LCT'),
        ('bottom_field_ct', 'NLO/vtx/vtx1LCT/bb1LCT', [4], None),
        ('electron_field_ct', 'NLO/vtx/vtx1LCT/ee1LCT', [4], None),
        ('neutral_parameter_ct', 'NLO/se/se1LCT/VV1LCT', [4], None),
    ]
    components = {}
    for name, relative, dimensions, mi_group in definitions:
        components[name] = {
            str(d): {'coefficient': str(SOURCE / relative / f'result_dim{d}.m'),
                     'masters': str(AMFLOW / mi_group / POINT_FOLDER /
                                    ('masters' if d == 4 else 'masters_dim6') /
                                    'MIs_rep.m') if mi_group else None,
                     'D0': d}
            for d in dimensions
        }
    return {
        'schema': 'native-bbbar-assembly-v1', 'profile_id': PROFILE, 'scope': NATIVE_SCOPE,
        'process': 'e- e+ -> b bbar',
        'point': {'s_GeV2': '6561', 't_GeV2': '-956', 'mu_GeV': '1'},
        'masses_GeV': {
            'me': '510998/1000000000', 'mm': '10566/100000', 'ml': '177686/100000',
            'mt': '17269/100', 'mb': '418/100', 'mh': '501/4',
            'mw': '455053379865/5662350161 - I*10973472751/10532049050',
            'mz': '411412685516/4512982949 - I*12685777834/10172765829',
            'mwC': 'complex_conjugate(mw)', 'mzC': 'complex_conjugate(mz)'},
        'components': components,
        'couplings': '/home/ziyanghuang/ABISS/Abiss-main/src/models/couplings_BGF.m',
        'counterterms': '/mnt/WG1/j.fagnoni/OS_CT_reps/1LCT_BFM/EW+QCD/1LCT_EW+QCD.m',
        'normalization': {
            'observable': 'A_one_loop A_Born_conjugate', 'initial_spin_average': '1/4 already in original coefficients',
            'external_color': 'fixed color; IndexDelta[o1,o2]=SUNT[o1,o2]=1',
            'additional_2Re': False, 'additional_Nc': False, 'CKM': 'unit CKM[3,3] and conjugate',
            'coupling_factors': {'Born': 'EL^4', 'QCD': 'EL^4 GS^2', 'EW': 'EL^6'},
            'loop_measure': 'Original ABISS coefficients paired with original AMFlow MIs_rep normalization',
            'dimension_remainders': 'Original result_dim4/result_dim6; coefficients already contain epsilon-dependent dimension-shift factors; mu=1 fixed',
            'i0': 'original AMFlow physical continuation; A_one_loop A_Born_conjugate'},
        'epsilon': {'D': 'D0-2*epsilon', 'D0': [4, 6], 'output_orders': [-2, -1, 0],
                    'born_orders_for_ir': [0, 1, 2], 'working_digits': 60,
                    'target_digits': 15, 'guard_digits': 5, 'pole_tolerance': '1e-20'},
        'ir': {'scheme': 'minimal_poles',
               'operator_source': 'fixtures/bbbar_one_loop/ir_operator.wl:BBbarIRData',
               'operator_reference': 'arXiv:2511.20365 Eqs. (6),(8)-(13), specialized massive-QCD/QED cusp',
               'S_epsilon': '(4 Pi Exp[-EulerGamma])^epsilon',
               'born': 'full d-dimensional Born through epsilon^2',
               'physical_region': 's>4mb^2, physical real t, stable bottom'},
        'counterterm_convention': {
            'library': 'existing September OS/CMS numerical replacement list; not regenerated',
            'hadronic': 'retain HoldForm[DeltaAlphaHad5/alpha] symbolically with the library sign unchanged',
            'hadronic_version_question': 'earlier component Numerical.m has a different written convention; no conversion inferred',
            'UV_IR_tags': False, 'general_ttbar_EW_available': False},
        'integral_aliases': [{'name': 'equal_mass_tadpole_translation',
                             'rule': 'box$A1$6,{m},0,0,1,0 -> box$A1$6,{m},0,1,0,0',
                             'reason': 'one-propagator tadpole is unchanged by loop-momentum translation'}],
        'independence': {'FormCalc': 'optional algebra/projection cross-check only; not a production dependency',
                         'legacy_combined': 'optional regression; shares native MI and CT inputs, not an independent numerical result'},
        'limitations': [
            'Ordered spin-averaged interference, not a full helicity amplitude or an inclusive cross section.',
            'Neutral off-shell self-energy plus parameter CT gives a separate UV check; other sectors provide joint renormalized-amplitude/IR pole consistency because CT inputs lack separate UV/IR tags.',
            'Ward identity is a separate scoped task and is not inferred from pole cancellation.',
            'This reuses archived native coefficients and boundary values; generation, IBP and boundary construction are not rerun.',
            'Historical graph selection and tadpole conventions are inherited; a new universal PRTS completion is not inferred.',
            'Final human scientific review remains required.'],
    }


def prepare_native_assembly(root: str | Path, output: str | Path, *,
                            code_root: str | Path | None = None,
                            regression_series: str | Path | None = None,
                            manifest_path: str | Path | None = None,
                            task_id: str = 'native_assembly', cpu_ids: list[int] | None = None) -> dict:
    """Prepare a TaskSpec and scientific manifest without writing or executing."""
    root = Path(root).resolve()
    output = Path(output)
    output = (output if output.is_absolute() else root / output).resolve()
    if output == root or not output.is_relative_to(root):
        raise ValueError('Native assembly output must be a child of the authorized workspace')
    code = Path(code_root).resolve() if code_root else root
    python = root / '.venv/bin/python'
    argv = [str(python if python.exists() else Path(sys.executable)),
            str(code / 'scripts/native_assembly_probe.py'), '--root', str(root), '--output', str(output)]
    manifest = native_bbbar_manifest()
    if manifest_path is not None:
        manifest_path = Path(manifest_path).resolve()
        if not manifest_path.is_relative_to(root):
            raise ValueError('Frozen native manifest must be inside the authorized workspace')
        manifest = json.loads(manifest_path.read_text())
        if manifest.get('schema') != 'native-bbbar-assembly-v1' or manifest.get('point') != native_bbbar_manifest()['point']:
            raise ValueError('Unsupported native fixed-point input manifest')
        argv += ['--manifest', str(manifest_path)]
    if regression_series is not None:
        argv += ['--regression-series', str(Path(regression_series).resolve())]
    task = TaskSpec(task_id=task_id, argv=argv, cwd=str(root), report_path=str(output / 'report.json'),
                    output_dir=str(output), cpu_ids=[102] if cpu_ids is None else cpu_ids,
                    timeout_seconds=1200,
                    env={'HEP_CODE_ROOT': str(code), 'PYTHONPATH': str(code / 'src')})
    return {'task': task.model_dump(), 'manifest': manifest,
            'report_path': str(output / 'report.json'), 'series_path': str(output / 'work/assembled_series.m')}


def freeze_native_sources(root: str | Path, destination: str | Path) -> dict:
    """Copy only consumed native inputs; retries reuse the completed snapshot.

    No hashes and no entire numerical tree. Cards and producer scripts retain
    their original text. boundary_files maps their absolute BC references into
    this snapshot, so the scientific consumer never falls back to live BCs.
    """
    root = Path(root).resolve()
    destination = Path(destination)
    destination = (destination if destination.is_absolute() else root / destination).resolve()
    if destination == root or not destination.is_relative_to(root):
        raise ValueError('Frozen native sources must be inside the authorized workspace')
    manifest_path = destination / 'source_manifest.json'
    if manifest_path.exists():
        saved = json.loads(manifest_path.read_text())
        return {'manifest_path': str(manifest_path), 'reused': True,
                'file_count': len(saved['frozen_inputs']),
                'total_bytes': sum(row['bytes'] for row in saved['frozen_inputs'])}
    manifest = native_bbbar_manifest()
    files = {Path(manifest['couplings']), Path(manifest['counterterms'])}
    boundaries = set()
    for dimensions in manifest['components'].values():
        for entry in dimensions.values():
            files.add(Path(entry['coefficient']))
            if entry['masters']:
                masters = Path(entry['masters'])
                files.update([masters, masters.parent / 'AMFlow_run_chunked.m'])
                for card in masters.parent.glob('*/param_card.m'):
                    files.add(card)
                    boundaries.add(card.parent / 'BC' / f'bcs_{card.parent.name}.m')
    files.update(boundaries)
    # Check the selected small input set before creating its private snapshot.
    sizes = {source: source.stat().st_size for source in files}
    destination.mkdir(parents=True, exist_ok=False)
    copied = {}
    for source in sorted(files):
        target = destination / 'sources' / source.relative_to('/')
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        copied[str(source)] = str(target)
    manifest['origin_manifest'] = native_bbbar_manifest()
    for dimensions in manifest['components'].values():
        for entry in dimensions.values():
            entry['coefficient'] = copied[entry['coefficient']]
            if entry['masters']:
                entry['masters'] = copied[entry['masters']]
    for key in ('couplings', 'counterterms'):
        manifest[key] = copied[manifest[key]]
    manifest['boundary_files'] = {str(source): copied[str(source)] for source in sorted(boundaries)}
    manifest['frozen_inputs'] = [{'origin': str(source), 'path': copied[str(source)], 'bytes': sizes[source]}
                                 for source in sorted(files)]
    from .paths import atomic_json
    atomic_json(manifest_path, manifest)
    return {'manifest_path': str(manifest_path), 'reused': False,
            'file_count': len(files), 'total_bytes': sum(sizes.values())}


def submit_native_assembly(root: str | Path, output: str | Path, job_id: str, **kwargs) -> dict:
    """Submit the prepared command through the existing confined durable runner."""
    from .runner import JobRunner
    prepared = prepare_native_assembly(root, output, **kwargs)
    task = prepared['task']
    return {'prepared': prepared, 'job': JobRunner(root).submit(
        job_id, task['argv'], Path(task['cwd']), env=task['env'],
        timeout_seconds=task['timeout_seconds'], cpu_ids=task['cpu_ids'])}
