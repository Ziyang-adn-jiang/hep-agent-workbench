/** Presentation of public planner events. This module does not schedule work. */
export type LaunchStage = 'request' | 'planner' | 'capabilities' | 'spec' | 'review';
export type StageState = 'waiting' | 'running' | 'done' | 'attention';
export interface LaunchEvent {
  type: string; message: string; at?: string; attempt?: number; seq?: number;
  details?: Record<string, any>;
}
export interface LaunchRecord { intent_id: string; status: string; attempt?: number; events?: LaunchEvent[] }
export const launchStages: { id: LaunchStage; title: string; detail: string; glyph: string; color: string; x: number; y: number }[] = [
  { id: 'request', title: '物理请求', detail: '过程 · 参数 · 精度', glyph: '↗', color: '#727d78', x: 50, y: 9 },
  { id: 'planner', title: '研究规划器', detail: '理解范围，选择方案', glyph: '✳', color: '#4382a9', x: 50, y: 32 },
  { id: 'capabilities', title: '读取计算能力', detail: 'describe_capabilities', glyph: '⌘', color: '#9272ac', x: 24, y: 61 },
  { id: 'spec', title: '物理计算规格', detail: 'propose_calculation', glyph: '∮', color: '#3a8a76', x: 76, y: 61 },
  { id: 'review', title: '计算计划审阅', detail: '由你决定是否运行', glyph: '◇', color: '#aa8145', x: 50, y: 88 },
];
export function eventStage(event: LaunchEvent): LaunchStage {
  if (['queued', 'retry_requested'].includes(event.type)) return 'request';
  if (event.type === 'submitted') return 'review';
  if (event.type.startsWith('proposal') || event.type === 'planning_completed' || event.details?.tool === 'propose_calculation') return 'spec';
  if (event.details?.tool === 'describe_capabilities') return 'capabilities';
  return 'planner';
}
const eventLabels: Record<string, string> = {
  queued: '请求已记录，等待规划', retry_requested: '重新排队，等待规划', planning: '开始规划研究任务',
  planning_started: '解析过程、参数与物理范围', model_request: '向模型请求方案', model_response: '收到模型响应',
  proposal_ready: '计算规格已完成能力核对', submitted: '已生成计划，等待人工审阅',
};
export function eventText(event: LaunchEvent): string { return eventLabels[event.type] || event.message; }
export function currentAttemptEvents(record: LaunchRecord): LaunchEvent[] {
  const events = record.events || [];
  const attempt = record.attempt ?? Math.max(1, ...events.map(e => e.attempt ?? 1));
  return events.filter(e => (e.attempt ?? 1) === attempt);
}
export function stageStates(record?: LaunchRecord | null): Record<LaunchStage, StageState> {
  const states: Record<LaunchStage, StageState> = { request: 'waiting', planner: 'waiting', capabilities: 'waiting', spec: 'waiting', review: 'waiting' };
  if (!record) return states;
  states.request = 'done';
  for (const event of currentAttemptEvents(record)) {
    const stage = eventStage(event);
    if (['planning', 'planning_started', 'model_request', 'tool_call'].includes(event.type)) states[stage] = 'running';
    if (['model_response', 'tool_result', 'proposal', 'planning_completed', 'proposal_ready'].includes(event.type)) states[stage] = 'done';
    if (['model_error', 'failed', 'interrupted', 'proposal_rejected'].includes(event.type)) states[stage] = 'attention';
    // A submitted plan is awaiting a person, never an approved scientific result.
    if (event.type === 'submitted') states.review = 'attention';
  }
  if (['READY', 'SUBMITTED', 'NEEDS_CAPABILITY'].includes(record.status)) {
    states.planner = 'done';
    states.spec = record.status === 'NEEDS_CAPABILITY' ? 'attention' : 'done';
    if (record.status === 'SUBMITTED') states.review = 'attention';
  }
  if (!['QUEUED', 'PLANNING'].includes(record.status)) {
    for (const key of Object.keys(states) as LaunchStage[]) if (states[key] === 'running') states[key] = 'attention';
    if (['FAILED', 'INTERRUPTED'].includes(record.status)) states.planner = 'attention';
  }
  return states;
}
export function eventKey(event: LaunchEvent, index: number): string {
  return `${event.attempt ?? 1}:${event.seq ?? event.at ?? index}:${event.type}:${event.details?.tool ?? ''}`;
}
export interface EventCursor { recordId: string; keys: string[] }
/** History/restored sessions establish a baseline; only subsequent new events fly. */
export function newEventKeys(cursor: EventCursor | null, recordId: string, keys: string[]): string[] {
  if (!cursor || cursor.recordId !== recordId) return [];
  const seen = new Set(cursor.keys);
  return keys.filter(key => !seen.has(key));
}
export const previewEvents: LaunchEvent[] = [
  { type: 'queued', message: '示例请求进入规划。' },
  { type: 'model_request', message: '解析示例请求的物理范围。' },
  { type: 'tool_call', message: '读取可用的计算链与固定约定。', details: { tool: 'describe_capabilities' } },
  { type: 'tool_result', message: '示例能力目录已返回。', details: { tool: 'describe_capabilities' } },
  { type: 'model_request', message: '根据能力目录组织示例方案。' },
  { type: 'tool_call', message: '整理过程、参数和人工检查节点。', details: { tool: 'propose_calculation' } },
  { type: 'proposal_ready', message: '示例计算规格已就绪。' },
  { type: 'submitted', message: '示例路径停在计划审阅。' },
];
