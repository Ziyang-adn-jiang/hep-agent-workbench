"""Expose a saved public observation; never perform an API connection test."""
import json

from hep_agent.intent_planner import model_status


def test_last_probe_is_optional_public_whitelist_and_not_current_connectivity(tmp_path):
    assert 'last_connection_probe' not in model_status(tmp_path)
    path = tmp_path / 'runtime/model/last_connection_probe.json'
    path.parent.mkdir(parents=True)
    public = {'model': 'example-model', 'checked_at': '2026-10-31T00:00:00Z', 'passed': False,
              'error_type': 'RateLimitError', 'error_message': 'The usage limit has been reached.'}
    path.write_text(json.dumps({**public, 'private_extra': 'must never leave status', 'raw_response': {'secret': 'hidden'}}))
    result = model_status(tmp_path)
    assert result['last_connection_probe'] == public
    assert result['configured'] is False
    assert 'private_extra' not in repr(result)
    path.write_text('{broken')
    assert 'last_connection_probe' not in model_status(tmp_path)
