import type { RunSummary } from './api';
import type { Intent } from './IntentWorkspace';
import type { ScienceExperiment } from './ExperimentWorkspace';
import type { WorkspaceTab } from './WorkspaceChrome';

export interface TaskGroup {
  id: string;
  title: string;
  members: WorkspaceTab[];
  preferred?: WorkspaceTab;
  labels?: Record<string, string>;
}
export interface ResearchTask {
  id: string;
  title: string;
  members: WorkspaceTab[];
  preferred: WorkspaceTab;
  updatedAt: number;
  searchText: string;
  labels: Record<string, string>;
}
export const recordKey = (ref: WorkspaceTab) => `${ref.kind}:${ref.id}`;

// Group only explicit provenance links. Equal processes, titles or points are
// not evidence that two records belong to the same research task.
export function buildTaskHistory(runs: RunSummary[], intents: Intent[], experiments: ScienceExperiment[], groups: TaskGroup[]): ResearchTask[] {
  const records = new Map<string, { ref: WorkspaceTab; title: string; search: string; updatedAt: number }>();
  function add(ref: WorkspaceTab, title: string, search: string, date: string) {
    records.set(recordKey(ref), { ref, title, search, updatedAt: Date.parse(date) || 0 });
  }
  runs.forEach(row => add({ kind: 'run', id: row.run_id }, row.title || row.run_id, row.run_id, row.updated_at || row.created_at));
  intents.forEach(row => add({ kind: 'intent', id: row.intent_id }, row.proposal?.process || row.prompt, row.prompt + ' ' + row.intent_id, row.updated_at || row.created_at));
  experiments.forEach(row => add({ kind: 'experiment', id: row.id }, row.title, row.id, row.updated_at));
  const parent = new Map<string, string>();
  records.forEach((_, key) => parent.set(key, key));
  function root(key: string): string { const next = parent.get(key)!; return next === key ? key : root(next); }
  function join(keys: string[]) {
    const available = keys.filter(key => records.has(key));
    if (!available.length) return;
    const first = root(available[0]);
    available.slice(1).forEach(key => parent.set(root(key), first));
  }
  groups.forEach(group => join(group.members.map(recordKey)));
  intents.forEach(row => { if (row.run_id) join([`intent:${row.intent_id}`, `run:${row.run_id}`]); });
  const components = new Map<string, string[]>();
  records.forEach((_, key) => { const id = root(key); components.set(id, [...(components.get(id) || []), key]); });
  return [...components.values()].map(keys => {
    const rows = keys.map(key => records.get(key)!);
    const group = groups.find(item => item.members.some(ref => keys.includes(recordKey(ref))));
    const intent = rows.find(row => row.ref.kind === 'intent');
    const latest = [...rows].sort((a, b) => b.updatedAt - a.updatedAt)[0];
    const preferred = group?.preferred && keys.includes(recordKey(group.preferred)) ? group.preferred :
      rows.find(row => row.ref.kind === 'run')?.ref || intent?.ref || latest.ref;
    return {
      id: group?.id || recordKey(intent?.ref || latest.ref),
      title: group?.title || intent?.title || latest.title,
      members: rows.map(row => row.ref), preferred,
      updatedAt: Math.max(...rows.map(row => row.updatedAt)),
      searchText: [group?.title || '', ...rows.map(row => `${row.title} ${row.search}`)].join(' ').toLowerCase(),
      labels: group?.labels || {},
    };
  }).sort((a, b) => b.updatedAt - a.updatedAt || a.id.localeCompare(b.id));
}
