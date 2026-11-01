"""Native producer selection, real review persistence and scientific input binding."""
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from hep_agent.native_recipe import NativeBBbarInput, STAGES, CHECKS, compile_native_run
from hep_agent.native_assembly import PROFILE
from hep_agent.intent_planner import PROFILES, validate_profile_parameters
from hep_agent.web_api import app_factory
from hep_agent.workflow import Workflow


@pytest.fixture(autouse=True)
def small_source_snapshot(monkeypatch):
    # Unit tests need no collaborator filesystem. The real integration run uses
    # freeze_native_sources unchanged and checks all 146 copied inputs.
    from hep_agent.native_assembly import native_bbbar_manifest
    def freeze(root, destination):
        destination.mkdir(parents=True)
        path = destination / 'source_manifest.json'
        path.write_text(json.dumps(native_bbbar_manifest()))
        return {'manifest_path': str(path), 'reused': False, 'file_count': 0, 'total_bytes': 0}
    monkeypatch.setattr('hep_agent.native_recipe.freeze_native_sources', freeze)


def test_native_plan_uses_original_coefficients_and_independent_checks(tmp_path):
    result = compile_native_run(tmp_path, {'mb_GeV': '4.18'}, run_id='native-contract')
    assert [t['task_id'] for t in result['plan']] == STAGES
    tasks = {t['task_id']: t for t in result['plan']}
    assert tasks['ward_review']['requires_review'] is True
    assert tasks['ward_review']['depends_on'] == CHECKS
    assert tasks['native_assembly']['depends_on'] == ['ward_review']
    assert '--manifest' in tasks['native_assembly']['argv']
    assert not {'baseline', 'factored', 'selfenergy', 'fresh_helicity'} & tasks.keys()
    assert result['parameters']['mb_GeV'] == '209/50'
    code = tmp_path / 'runs/native-contract/code'
    assert (code / 'scripts/native_assembly_probe.py').is_file()
    assert (code / 'scripts/bbbar_recipe_stage.py').is_file()
    sources = json.loads((tmp_path / 'runs/native-contract/native_sources.json').read_text())
    assert len(sources['components']) == 12
    for name in ['neutral_selfenergy_closed_electron', 'neutral_selfenergy_other']:
        assert set(sources['components'][name]) == {'4', '6'}
    for task in tasks.values():
        assert task['env']['HEP_CODE_ROOT'] == str(code)
        assert task['cpu_ids'] == [100]
        assert not Path(task['output_dir']).exists()


def test_fixed_input_and_planner_do_not_relabel_a_changed_point(tmp_path):
    assert validate_profile_parameters(PROFILE, PROFILES[PROFILE]['default_parameters'])['s_GeV2'] == '6561'
    for changed in ({'mu_GeV': '2'}, {'s_GeV2': '6562'}, {'finite_scheme': 'full_catani'},
                    {'source_mode': 'fresh_generated'}, {'normalization': 'colour_summed'}):
        with pytest.raises(ValidationError):
            compile_native_run(tmp_path, changed, run_id='bad')
        assert not (tmp_path / 'runs/bad').exists()


def test_native_review_persists_without_starting_jobs(tmp_path):
    built = compile_native_run(tmp_path, run_id='native-gate')
    graph = Workflow(tmp_path, runner=object())
    assert graph.start(built['run_id'], built['spec'], built['plan'])['status'] == 'AWAITING_PLAN_REVIEW'
    with pytest.raises(ValueError, match='Synthetic'):
        graph.resume(built['run_id'], {'approved': True, 'reviewer': 'test_harness'})
    restored = Workflow(tmp_path, runner=object()).status(built['run_id'])
    assert restored['status'] == 'AWAITING_PLAN_REVIEW'
    assert restored['state']['jobs'] == {}


def test_native_http_create_and_reconnect_without_model(tmp_path):
    # No application startup controller: read/create/reconnect should require no model or scientific process.
    app = app_factory(tmp_path, planning_model_status=lambda root: {'configured': False})
    with TestClient(app) as client:
        profile = client.get('/api/native/bbbar/profile')
        assert profile.status_code == 200
        assert profile.json()['profile_id'] == PROFILE
        created = client.post('/api/native/bbbar/runs', json={'title': 'native evidence'})
        assert created.status_code == 201, created.text
        detail = created.json()
        assert detail['status'] == 'AWAITING_PLAN_REVIEW'
        restored = client.get('/api/runs/' + detail['run_id']).json()
        assert len(restored['tasks']) == 9
        assert restored['parameters']['source_mode'] == 'archived_native_coefficients'
        assert restored['snapshot']['jobs'] == {}
        again = app.state.workbench.create(NativeBBbarInput(title='native evidence').model_dump(), run_id=detail['run_id'])
        assert again['run_id'] == detail['run_id']
        bad = client.post('/api/native/bbbar/runs', json={'t_GeV2': '-1000'})
        assert bad.status_code == 422
