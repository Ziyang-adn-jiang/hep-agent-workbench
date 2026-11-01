import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { bbbarResearchId, contributionNotes, calculationNotes, validationNotes } from '../src/bbbarResearch.ts';

const manifest = JSON.parse(readFileSync(new URL('../../experiments/goal_5h_20261031/manifest.json', import.meta.url), 'utf8'));
test('every explanation links to evidence registered for the actual study', () => {
  assert.equal(bbbarResearchId, manifest.id);
  const artifacts = new Set(manifest.artifacts.map((item: { id: string }) => item.id));
  for (const note of [...contributionNotes, ...calculationNotes, ...validationNotes]) {
    for (const ref of note.evidence) assert.ok(artifacts.has(ref.id), `Missing evidence: ${ref.id}`);
  }
});

test('the four physical validations map to separate saved check records', () => {
  const checks = new Map(manifest.checks.map((item: { id: string; status: string }) => [item.id, item]));
  assert.equal(new Set(validationNotes.map(item => item.id)).size, 4);
  for (const note of validationNotes) assert.ok(checks.has(note.id), `Unmapped validation: ${note.id}`);
});
