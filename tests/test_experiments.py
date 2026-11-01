import json

import pytest

from hep_agent.experiment_service import Experiments


def test_successful_process_keeps_ward_pending_and_serves_declared_evidence(tmp_path):
    work = tmp_path / 'experiments' / 'bbbar'
    work.mkdir(parents=True)
    (work / 'report.json').write_text('{"generated":135}')
    job = tmp_path / 'jobs' / 'generate'
    job.mkdir(parents=True)
    (job / 'spec.json').write_text('{}')
    (job / 'result.json').write_text(json.dumps({'job_id': 'generate', 'state': 'SUCCEEDED'}))
    manifest = {'id': 'bbbar', 'checks': [{'id': 'ward', 'status': 'PENDING'}],
                'iterations': [{'jobs': ['generate']}],
                'artifacts': [{'id': 'report', 'path': 'experiments/bbbar/report.json'}]}
    (work / 'manifest.json').write_text(json.dumps(manifest))
    service = Experiments(tmp_path)
    actual = service.detail('bbbar')
    assert actual['iterations'][0]['jobs'][0]['state'] == 'SUCCEEDED'
    assert actual['checks'][0]['status'] == 'PENDING'
    assert service.list()['experiments'][0]['check_counts'] == {'PENDING': 1}
    assert service.artifact('bbbar', 'report')['text'] == '{"generated":135}'
    with pytest.raises(FileNotFoundError):
        service.artifact('bbbar', 'not-listed')
    manifest['artifacts'][0]['path'] = 'config/model.env'
    (work / 'manifest.json').write_text(json.dumps(manifest))
    with pytest.raises(ValueError):
        service.artifact('bbbar', 'report')


def test_registered_workflow_report_is_readable_without_truncating_native_checks(tmp_path):
    work = tmp_path / 'experiments' / 'bbbar'
    work.mkdir(parents=True)
    report = tmp_path / 'runs' / 'v4' / 'attempts' / 'fresh' / '0002' / 'report.json'
    report.parent.mkdir(parents=True)
    content = json.dumps({'checks': [{'passed': True, 'detail': 'native check'}] * 5000})
    assert 120000 < len(content) < 1024 * 1024
    report.write_text(content)
    (work / 'manifest.json').write_text(json.dumps({'id': 'bbbar', 'artifacts': [
        {'id': 'v4-report', 'path': str(report.relative_to(tmp_path))}]}))
    result = Experiments(tmp_path).artifact('bbbar', 'v4-report')
    assert result['truncated'] is False
    assert json.loads(result['text']) == json.loads(content)
