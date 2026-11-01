"""The bbbar route creates the actual recipe and preserves its human checkpoint."""
from fastapi.testclient import TestClient

from hep_agent.bbbar_recipe import PROFILE_ID, V3_STAGES
from hep_agent.web_api import app_factory


def test_bbbar_web_creates_reviewable_real_plan_without_starting_jobs(tmp_path):
    with TestClient(app_factory(tmp_path)) as client:
        profile = client.get('/api/bbbar/profile').json()
        assert profile['profile_id'] == PROFILE_ID
        assert client.post('/api/bbbar/runs', json={'s_GeV2': '10000'}).status_code == 422
        reply = client.post('/api/bbbar/runs', json={})
        assert reply.status_code == 201, reply.text
        run = reply.json()
        assert run['status'] == 'AWAITING_PLAN_REVIEW'
        assert run['execution_mode'] == 'research'
        assert run['profile_id'] == PROFILE_ID
        assert run['parameters']['s_GeV2'] == '6561'
        # The default remains the interference profile. Full helicities belong
        # to the explicitly selected v4 recipe, not to every bbbar request.
        assert [row['task_id'] for row in run['tasks']] == V3_STAGES
        assert not any(row.get('job_id') for row in run['tasks'])
        assert [row['task_id'] for row in run['tasks'] if row['requires_review']] == ['ward_review']
        assert client.get('/api/runs/' + run['run_id']).json()['review'] == run['review']
        assert client.get('/api/profile').json()['profile_id'] == 'ttbar_single_vertex_v1'
