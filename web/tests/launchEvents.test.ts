import { test } from 'node:test';
import assert from 'node:assert/strict';
import { currentAttemptEvents, eventKey, newEventKeys, stageStates, type LaunchRecord } from '../src/launchEvents.ts';

test('opening history and switching records never replay an old launch', () => {
  assert.deepEqual(newEventKeys(null, 'a', ['1', '2']), []);
  assert.deepEqual(newEventKeys({ recordId: 'a', keys: ['1', '2'] }, 'b', ['3']), []);
  assert.deepEqual(newEventKeys({ recordId: 'a', keys: ['1', '2'] }, 'a', ['1', '2']), []);
  assert.deepEqual(newEventKeys({ recordId: 'a', keys: ['1', '2'] }, 'a', ['1', '2', '3']), ['3']);
});
test('a failed provider request stops active borders without claiming tools ran', () => {
  const states = stageStates({ intent_id: 'a', status: 'FAILED', events: [
    { type: 'model_request', message: '' }, { type: 'model_error', message: '429' }, { type: 'failed', message: '' },
  ] });
  assert.equal(states.planner, 'attention');
  assert.equal(states.capabilities, 'waiting');
  assert.equal(states.spec, 'waiting');
  assert.ok(!Object.values(states).includes('running'));
});
test('retry shows only the current attempt, without inherited completed branches', () => {
  const record: LaunchRecord = { intent_id: 'a', status: 'PLANNING', attempt: 2, events: [
    { type: 'tool_result', message: '', attempt: 1, details: { tool: 'describe_capabilities' } },
    { type: 'planning_started', message: '', attempt: 2 },
  ] };
  assert.equal(currentAttemptEvents(record).length, 1);
  assert.equal(stageStates(record).capabilities, 'waiting');
  assert.equal(stageStates(record).planner, 'running');
});
test('proposal submission means waiting for human review, never approval', () => {
  const states = stageStates({ intent_id: 'a', status: 'SUBMITTED', events: [{ type: 'submitted', message: '' }] });
  assert.equal(states.spec, 'done');
  assert.equal(states.review, 'attention');
  assert.equal(states.capabilities, 'waiting'); // No evidence this tool was called.
});
test('an unsupported proposal is visible as needing attention', () => {
  assert.equal(stageStates({ intent_id: 'a', status: 'NEEDS_CAPABILITY', events: [] }).spec, 'attention');
});
test('events without server sequence numbers remain distinct', () => {
  const e = { type: 'model_request', message: '', attempt: 1, at: '2026-11-01T00:00:00Z' };
  assert.notEqual(eventKey(e, 1), eventKey({ ...e, at: '2026-11-01T00:00:01Z' }, 2));
  assert.equal(eventKey(e, 1), eventKey(e, 0)); // Server trims the oldest history entries.
});
