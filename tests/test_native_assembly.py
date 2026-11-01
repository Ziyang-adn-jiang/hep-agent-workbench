"""Preparation cannot execute a job or turn a stored replay into a dependency."""
from pathlib import Path
import pytest

from hep_agent.native_assembly import native_bbbar_manifest, prepare_native_assembly
from hep_agent.schemas import TaskSpec


def test_prepare_is_side_effect_free_and_regression_optional(tmp_path):
    before = set(tmp_path.rglob('*'))
    prepared = prepare_native_assembly(tmp_path, 'runs/native/assembly')
    task = TaskSpec.model_validate(prepared['task'])
    assert set(tmp_path.rglob('*')) == before
    assert '--regression-series' not in task.argv
    assert task.cpu_ids == [102]
    assert task.report_path == str(tmp_path / 'runs/native/assembly/report.json')
    assert prepared['manifest']['ir']['scheme'] == 'minimal_poles'
    assert prepared['manifest']['normalization']['additional_2Re'] is False


def test_prepare_rejects_workspace_escape(tmp_path):
    with pytest.raises(ValueError, match='authorized workspace'):
        prepare_native_assembly(tmp_path, '../outside')
    with pytest.raises(ValueError, match='authorized workspace'):
        prepare_native_assembly(tmp_path, tmp_path)


def test_native_se_and_eev_do_not_require_reconstructed_amplitudes():
    manifest = native_bbbar_manifest()
    for name, folder in [('neutral_selfenergy_closed_electron', 'VVeL'),
                         ('neutral_selfenergy_other', 'VVnoeL')]:
        for dimension in ('4', '6'):
            source = manifest['components'][name][dimension]
            assert source['coefficient'].endswith(f'/NLO/se/se1L/VV/{folder}/result_dim{dimension}.m')
            assert '/s_6561_t_minus_956/' in source['masters']
            assert source['D0'] == int(dimension)
    assert 's_only_tables' not in manifest
    for dimension in ('4', '6'):
        assert manifest['components']['electron_ew_raw'][dimension]['masters']
    assert manifest['counterterm_convention']['general_ttbar_EW_available'] is False


def test_optional_regression_and_code_snapshot_are_explicit(tmp_path):
    snapshot = tmp_path / 'snapshot'
    regression = tmp_path / 'old/combined_series.m'
    prepared = prepare_native_assembly(tmp_path, 'runs/native/assembly', code_root=snapshot,
                                       regression_series=regression, cpu_ids=[103])
    task = prepared['task']
    assert task['argv'][1] == str(snapshot / 'scripts/native_assembly_probe.py')
    assert task['argv'][-2:] == ['--regression-series', str(regression)]
    assert task['env']['HEP_CODE_ROOT'] == str(snapshot)
    assert task['cpu_ids'] == [103]


def test_freeze_retries_keep_original_consumed_inputs(tmp_path, monkeypatch):
    import copy
    import json
    import hep_agent.native_assembly as assembly
    source = tmp_path / 'team'
    card = source / 'masters/family/param_card.m'
    boundary = source / 'masters/family/BC/bcs_family.m'
    paths = [source / 'coeff.m', source / 'couplings.m', source / 'ct.m',
             source / 'masters/MIs_rep.m', source / 'masters/AMFlow_run_chunked.m', card, boundary]
    for path in paths:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('original:' + path.name)
    manifest = {'schema': 'native-bbbar-assembly-v1', 'point': native_bbbar_manifest()['point'],
                'components': {'sector': {'4': {'coefficient': str(paths[0]), 'masters': str(paths[3]), 'D0': 4}}},
                'couplings': str(paths[1]), 'counterterms': str(paths[2])}
    monkeypatch.setattr(assembly, 'native_bbbar_manifest', lambda: copy.deepcopy(manifest))
    workspace = tmp_path / 'workspace'; workspace.mkdir()
    frozen = assembly.freeze_native_sources(workspace, 'inputs')
    saved = json.loads(Path(frozen['manifest_path']).read_text())
    frozen_coefficient = Path(saved['components']['sector']['4']['coefficient'])
    assert frozen_coefficient.read_text() == 'original:coeff.m'
    assert str(boundary) in saved['boundary_files']
    paths[0].write_text('changed team file')
    again = assembly.freeze_native_sources(workspace, 'inputs')
    assert again['reused'] is True
    assert frozen_coefficient.read_text() == 'original:coeff.m'
    prepared = assembly.prepare_native_assembly(workspace, 'output', manifest_path=frozen['manifest_path'])
    assert '--manifest' in prepared['task']['argv']
    assert prepared['manifest']['frozen_inputs'] == saved['frozen_inputs']
