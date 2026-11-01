import { test } from 'node:test';
import assert from 'node:assert/strict';
import { buildTaskHistory, recordKey } from '../src/taskHistory.ts';

test('a request keeps one stable task when its calculation appears', () => {
  const intent = { intent_id: 'i1', prompt: 'Compute a loop', status: 'READY' };
  const before = buildTaskHistory([], [intent], [], []);
  const after = buildTaskHistory([{ run_id: 'r1', status: 'AWAITING_PLAN_REVIEW' }], [{ ...intent, run_id: 'r1' }], [], []);
  assert.equal(after.length, 1);
  assert.equal(after[0].id, before[0].id);
  assert.deepEqual(after[0].members.map(recordKey).sort(), ['intent:i1', 'run:r1']);
});

test('explicit grouping retains every source and its own record ID', () => {
  const runs = [{ run_id: 'v2', status: 'TEST_COMPLETE' }, { run_id: 'v4', status: 'TEST_COMPLETE' }, { run_id: 'waiting', status: 'AWAITING_PLAN_REVIEW' }];
  const experiment = { id: 'e1', title: 'Loop study', status: 'COMPLETE' };
  const rows = buildTaskHistory(runs, [], [experiment], [{ id: 'study', title: 'One loop', preferred: { kind: 'experiment', id: 'e1' }, members: [{ kind: 'experiment', id: 'e1' }, ...runs.map(row => ({ kind: 'run' as const, id: row.run_id }))] }]);
  assert.equal(rows.length, 1);
  assert.equal(rows[0].members.length, 4);
  assert.equal(recordKey(rows[0].preferred), 'experiment:e1');
  assert.equal(runs[2].status, 'AWAITING_PLAN_REVIEW');
  assert.ok(rows[0].searchText.includes('v2'));
});

test('same title or process never silently merges separate research tasks', () => {
  const rows = buildTaskHistory([{ run_id: 'a', title: 'ttbar', status: 'TEST_COMPLETE' }, { run_id: 'b', title: 'ttbar', status: 'FAILED' }], [{ intent_id: 'c', prompt: 'ttbar', status: 'FAILED' }], [], []);
  assert.equal(rows.length, 3);
});

test('partial polling preserves group identity and never opens a missing record', () => {
  const groups = [{ id: 'study', title: 'Study', members: [{ kind: 'run' as const, id: 'r1' }, { kind: 'experiment' as const, id: 'e1' }], preferred: { kind: 'experiment' as const, id: 'e1' } }];
  const rows = buildTaskHistory([{ run_id: 'r1', status: 'RUNNING' }], [], [], groups);
  assert.equal(rows[0].id, 'study');
  assert.equal(recordKey(rows[0].preferred), 'run:r1');
});

test('an intent linked to a grouped run joins that same task', () => {
  const rows = buildTaskHistory([{ run_id: 'r1', status: 'AWAITING_PLAN_REVIEW' }], [{ intent_id: 'i1', run_id: 'r1', prompt: 'Fresh request', status: 'SUBMITTED' }], [], [{ id: 'study', title: 'Study', members: [{ kind: 'run', id: 'r1' }] }]);
  assert.equal(rows.length, 1);
  assert.equal(rows[0].id, 'study');
  assert.equal(rows[0].members.length, 2);
});
