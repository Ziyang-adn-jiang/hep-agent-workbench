import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Background, Controls, Handle, MarkerType, Position, ReactFlow, type NodeProps, type Node, type ReactFlowInstance } from '@xyflow/react';
import { ExperimentWorkspace, ExperimentInspector, FiniteResult, HelicityResult, type ScienceExperiment } from './ExperimentWorkspace';
import { ActivityDrawer, ResizeHandle, type WorkspaceTab } from './WorkspaceChrome';
import { IntentWorkbench, IntentInspector, intentStatus, modelLabel, type Intent } from './IntentWorkspace';
import { buildTaskHistory, recordKey, type ResearchTask, type TaskGroup } from './taskHistory';
import taskGroups from './researchTasks.json';
import { ResearchNotebook } from './ResearchNotebook';
import { bbbarResearchId } from './bbbarResearch';
import { initialParameters, post, rational, request, runPath, type Json, type Parameters, type RunDetail, type RunSummary, type Task } from './api';

type IconName = 'plus' | 'sun' | 'moon' | 'refresh' | 'arrow' | 'check' | 'clock' | 'pause' | 'close' | 'menu' | 'file' | 'activity' | 'chevron' | 'warning' | 'sidebar' | 'panel' | 'drawer' | 'folder' | 'search';
const paths: Record<IconName, string> = {
  sidebar: 'M3 4h18v16H3V4Zm5 0v16', panel: 'M3 4h18v16H3V4Zm13 0v16', drawer: 'M3 4h18v16H3V4Zm0 11h18', folder: 'M3 6h7l2 2h9v12H3V6Z', search: 'M16 16l5 5M18 10a8 8 0 1 1-16 0 8 8 0 0 1 16 0',
  plus: 'M12 5v14M5 12h14', sun: 'M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.4 1.4m11.2 11.2L19 19M5 19l1.4-1.4M17.6 6.4 19 5M16 12a4 4 0 1 1-8 0 4 4 0 0 1 8 0',
  moon: 'M20.5 13.3A8.5 8.5 0 0 1 10.7 3.5 8.5 8.5 0 1 0 20.5 13.3Z', refresh: 'M20 7v5h-5M4 17v-5h5M6 7a7 7 0 0 1 11.5-1L20 9M4 15l2.5 3A7 7 0 0 0 18 17',
  arrow: 'M5 12h14m-5-5 5 5-5 5', check: 'm5 12 4 4L19 6', clock: 'M12 7v5l3 2M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0', pause: 'M8 5v14M16 5v14',
  close: 'm6 6 12 12M6 18 18 6', menu: 'M4 6h16M4 12h16M4 18h16', file: 'M14 3H5v18h14V8l-5-5Zm0 0v5h5M8 12h8M8 16h6', activity: 'M3 12h4l3-8 4 16 3-8h4', chevron: 'm9 5 7 7-7 7', warning: 'm12 3 10 18H2L12 3Zm0 6v5m0 3v1',
};
function Icon({ name, size = 18, className = '' }: { name: IconName; size?: number; className?: string }) {
  return <svg className={className} width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={paths[name]} /></svg>;
}
const statusLabels: Record<string, string> = {
  AWAITING_PLAN_REVIEW: '等待计划审核', AWAITING_TASK_REVIEW: '等待物理审核', AWAITING_SCIENTIFIC_REVIEW: '等待结果审核', WAITING_JOBS: '计算中', JOBS_SUBMITTED: '已提交', APPROVED: '已批准',
  RUNNING: '运行中', QUEUED: '排队中', NOT_SUBMITTED: '待运行', PENDING: '待运行', SUCCEEDED: '进程完成', PASSED: '验证通过', COMPLETE: '已完成', TEST_COMPLETE: '工程测试通过', FAILED: '运行失败', VALIDATION_FAILED: '验证失败', PARTIAL_FAILED: '部分失败', CONTROLLER_ERROR: '控制器异常', CANCELLED: '已取消', TIMED_OUT: '超时', REJECTED: '已拒绝', REVIEW: '等待人审', BLOCKED: '依赖阻断', UNKNOWN: '状态未知', PLANNING: '正在规划', READY: '方案可执行', NEEDS_CAPABILITY: '需要补充能力', INTERRUPTED: '规划已中断', SUBMITTED: '已生成计划',
};
function tone(status = '') { return /FAILED|ERROR|REJECTED|TIMED_OUT/.test(status) ? 'danger' : /AWAITING|REVIEW|NEEDS_CAPABILITY|INTERRUPTED/.test(status) ? 'warning' : /COMPLETE|PASSED|READY/.test(status) ? 'success' : /RUNNING|WAITING_JOBS|SUBMITTED|APPROVED|PLANNING/.test(status) && status !== 'NOT_SUBMITTED' ? 'active' : 'neutral'; }
function Badge({ status, label }: { status?: string; label?: string }) { return <span className={`badge ${tone(status)}`}><span className="status-dot" />{label ?? statusLabels[status ?? ''] ?? status ?? '—'}</span>; }
const taskTitles: Record<string, string> = { ew_born: 'Born 振幅', born: 'Born 振幅', one_loop: '一圈图与约化', vertex: '一圈图与约化', ward: 'Ward 恒等式', boundary: 'AMFlow 边界', grid: 'Spine / ribs', transport: 'Spine / ribs', assembly: '振幅装配' };
const taskDescriptions: Record<string, string> = { ew_born: 'γ / Z · 独立 Dirac 迹', born: 'γ / Z · 独立 Dirac 迹', one_loop: 'ABISS → Kira', vertex: 'ABISS → Kira', ward: '两项投影与负对照', boundary: '复用已验收的绝对边界', grid: 'C++ 自动分段输运', transport: 'C++ 自动分段输运', assembly: 'Laurent 系数与精度检查' };
const translatedLabels: Record<string, string> = {
  'Archived NLO sectors': '原 NLO 结果基线',
  'Independent tensor reference QA': '独立张量积分对照',
  'Fresh neutral self-energies': '重新生成中性自能',
  'Self-energy integration': '自能积分与装配',
  'Independent archived self-energy extraction': '原自能结果交叉检查',
  'Background AA Ward': '光子自能 Ward',
  'Neutral two-point / Goldstone Ward': '中性混合与 Goldstone Ward',
  'Background photon bbbar Ward': '光子 bb̄ 顶点 Ward',
  'Background Z / Goldstone bbbar Ward': 'Z / Goldstone bb̄ Ward',
  'Off-shell massless electron A / Z / Goldstone Ward': '离壳电子 Ward',
  'Independent uncontracted QCD vertex UV': 'QCD 顶点 UV 抵消',
  'Independent uncontracted EW vertex UV': 'EW 顶点 UV 抵消',
  'Human review of Ward / UV evidence and gaps': '审阅 Ward 与 UV 证据',
  'Combined finite ordered interference': '有限 Born 干涉装配',
  'Fresh complete QCD / EW finite helicities': '完整 QCD / EW 有限振幅',
};
const labelFor = (task: Task) => (task.label && translatedLabels[task.label]) || task.label || taskTitles[task.task_id] || task.task_id;
function taskState(task: Task, run: RunDetail | null): string {
  if (task.process_state === 'CANCELLED') return 'CANCELLED';
  if (task.process_state === 'TIMED_OUT' || task.exit_code === 124) return 'TIMED_OUT';
  if (task.process_state === 'FAILED') return 'FAILED';
  if (task.blocked_by_failure) return 'BLOCKED';
  if (task.report?.passed === false || task.validation_state === 'FAILED') return 'VALIDATION_FAILED';
  if (run?.status === 'AWAITING_TASK_REVIEW' && (run.review?.task_id === task.task_id || run.snapshot?.pending_task?.task_id === task.task_id)) return 'REVIEW';
  if (task.validation_state === 'PASSED' || task.report?.passed === true) return 'PASSED';
  return task.process_state || 'NOT_SUBMITTED';
}
function elapsed(value: unknown) { const seconds = Number(value); return Number.isFinite(seconds) && value != null ? seconds < 60 ? `${seconds.toFixed(1)} 秒` : `${Math.floor(seconds / 60)} 分 ${Math.floor(seconds % 60)} 秒` : '—'; }
function printable(value: any): string { return value == null ? '—' : typeof value === 'string' ? value : JSON.stringify(value, null, 2); }
function reportFromArtifact(artifact: any): Json | null {
  if (!artifact || typeof artifact !== 'object') return null;
  if (artifact.kind && artifact.kind !== 'report') return null;
  if (typeof artifact.text === 'string') { try { return JSON.parse(artifact.text); } catch { return null; } }
  return artifact.report ?? artifact.data ?? artifact;
}
function collectChecks(report: any, depth = 0, group?: string): Json[] {
  if (!report || typeof report !== 'object' || depth > 5) return [];
  let result: Json[] = [];
  if (Array.isArray(report.checks)) result.push(...report.checks.filter((item: any) => item && typeof item === 'object').map((item: Json) => ({...item, group: group ?? item.phase})));
  else if (report.checks && typeof report.checks === 'object') result.push(...Object.entries(report.checks).map(([name, passed]) => ({ name, passed, group })));
  for (const key of ['mathematical_evidence', 'mathematics', 'generation_report', 'reduction_report', 'validation', 'evidence', 'ward', 'result_summary']) if (report[key] && typeof report[key] === 'object') result.push(...collectChecks(report[key], depth + 1, group));
  if (report.review_evidence && typeof report.review_evidence === 'object') for (const [name, evidence] of Object.entries(report.review_evidence)) result.push(...collectChecks(evidence, depth + 1, name));
  return result.filter((item, index, all) => all.findIndex(other => other.name === item.name && other.group === item.group) === index);
}

type WorkflowNode = Node<{ task: Task; index: number; state: string }, 'workflow'>;
function WorkflowStep({ data, selected }: NodeProps<WorkflowNode>) {
  return <div className={`workflow-node ${selected ? 'is-selected' : ''} ${tone(data.state)}`}>
    {([['top', Position.Top], ['bottom', Position.Bottom], ['left', Position.Left], ['right', Position.Right]] as const).flatMap(([id, position]) => [<Handle key={`in-${id}`} type="target" id={`in-${id}`} position={position} />, <Handle key={`out-${id}`} type="source" id={`out-${id}`} position={position} />])}
    <div className="node-top"><span className="step-number">{String(data.index + 1).padStart(2, '0')}</span><Badge status={data.state} /></div>
    <strong>{labelFor(data.task)}</strong><span className="node-description">{taskDescriptions[data.task.task_id] || data.task.task_id}</span>
    {data.task.requires_review && <span className="review-mark">人工检查点</span>}
  </div>;
}
const nodeTypes = { workflow: WorkflowStep };
function WorkflowCanvas({ run, selected, onSelect, theme }: { run: RunDetail; selected: string | null; onSelect: (id: string) => void; theme: 'light' | 'dark' }) {
  const tasks = run.tasks || [];
  const frameRef = useRef<HTMLDivElement>(null), flowRef = useRef<Pick<ReactFlowInstance<WorkflowNode>, 'fitView'> | null>(null);
  useEffect(() => {
    const frame = frameRef.current; if (!frame) return;
    let timer: ReturnType<typeof setTimeout>;
    const observer = new ResizeObserver(() => { clearTimeout(timer); timer = setTimeout(() => { if (frame.clientWidth && frame.clientHeight) flowRef.current?.fitView({ padding: .16, maxZoom: 1, duration: 0 }); }, 100); });
    observer.observe(frame); return () => { observer.disconnect(); clearTimeout(timer); };
  }, [run.run_id]);
  const graph = useMemo(() => {
    const positions = [[0, 0], [290, 0], [290, 166], [0, 166], [0, 332], [290, 332]];
    if (tasks.length > 6) {
      const depths = new Map<string, number>();
      const depth = (id: string): number => {
        if (depths.has(id)) return depths.get(id)!;
        const task = tasks.find(item => item.task_id === id);
        const value = task?.depends_on?.length ? 1 + Math.max(...task.depends_on.map(depth)) : 0;
        depths.set(id, value); return value;
      };
      tasks.forEach(task => depth(task.task_id));
      let row = 0;
      for (let level = 0; level <= Math.max(...depths.values()); level++) {
        const group = tasks.map((task,index) => ({ task,index })).filter(item => depths.get(item.task.task_id) === level);
        group.forEach((item,offset) => {
          const inRow = Math.min(3, group.length - Math.floor(offset / 3) * 3);
          positions[item.index] = [(offset % 3) * 280 + (3 - inRow) * 140, (row + Math.floor(offset / 3)) * 166];
        });
        row += Math.ceil(group.length / 3);
      }
    }
    const nodes: WorkflowNode[] = tasks.map((task, index) => ({ id: task.task_id, type: 'workflow', position: { x: positions[index]?.[0] ?? 0, y: positions[index]?.[1] ?? index * 130 }, data: { task, index, state: taskState(task, run) }, selected: selected === task.task_id, draggable: false, selectable: true, ariaLabel: `${labelFor(task)}，${statusLabels[taskState(task, run)] ?? taskState(task, run)}` }));
    const edges = tasks.flatMap((task, targetIndex) => (task.depends_on || []).filter(id => tasks.some(t => t.task_id === id)).map(source => {
      const sourceIndex = tasks.findIndex(t => t.task_id === source), from = nodes[sourceIndex].position, to = nodes[targetIndex].position;
      const forward = to.x > from.x, sameRow = to.y === from.y, sameColumn = to.x === from.x;
      return { id: `${source}-${task.task_id}`, source, target: task.task_id, sourceHandle: sameRow ? `out-${forward ? 'right' : 'left'}` : sameColumn ? 'out-bottom' : 'out-bottom', targetHandle: sameRow ? `in-${forward ? 'left' : 'right'}` : 'in-top', type: 'smoothstep', animated: task.process_state === 'RUNNING', style: { stroke: taskState(task, run) === 'PASSED' ? 'var(--primary)' : 'var(--border-edge)', strokeWidth: 1.5 }, markerEnd: { type: MarkerType.ArrowClosed, color: 'var(--border-edge)' } };
    }));
    return { nodes, edges };
  }, [tasks, run.status, run.review, selected]);
  return <div className="graph-frame" ref={frameRef} aria-label="实际计算依赖图">
    <div className="mobile-step-list">{tasks.map((task, index) => <button key={task.task_id} className={`mobile-step ${selected === task.task_id ? 'selected' : ''}`} onClick={() => onSelect(task.task_id)}><span className="step-number">{String(index + 1).padStart(2, '0')}</span><div><strong>{labelFor(task)}</strong><small>{task.depends_on?.length ? `依赖：${task.depends_on.map(id => labelFor(tasks.find(t => t.task_id === id) || { task_id: id })).join('、')}` : '计算入口'}</small></div><Badge status={taskState(task, run)} /><Icon name="chevron" size={13} /></button>)}</div>
    <ReactFlow key={run.run_id} onInit={instance => { flowRef.current = instance; }} nodes={graph.nodes} edges={graph.edges} nodeTypes={nodeTypes} onNodeClick={(_, node) => onSelect(node.id)} fitView fitViewOptions={{ padding: .16, maxZoom: 1 }} minZoom={.45} maxZoom={1.4} nodesDraggable={false} nodesConnectable={false} elementsSelectable deleteKeyCode={null} colorMode={theme} proOptions={{ hideAttribution: false }}>
      <Background gap={20} size={1} color="var(--graph-dot)" /><Controls showInteractive={false} />
    </ReactFlow>
    {!tasks.length && <div className="graph-empty">等待后端返回任务计划</div>}
  </div>;
}

function NewRun({ busy, connected, onCreate, profile }: { busy: boolean; connected: boolean; onCreate: (parameters: Parameters) => void; profile: Json | null }) {
  const [values, setValues] = useState<Parameters>({ ...initialParameters, execution_mode: 'research' }), [error, setError] = useState('');
  const energy = rational(values.sqrt_s_GeV), mass = rational(values.mt_GeV), angle = rational(values.cos_theta), dimensionless = (energy / mass) ** 2;
  function submit(event: React.FormEvent) {
    event.preventDefault();
    if (![energy, mass, angle].every(Number.isFinite) || mass <= 0 || energy <= 0 || angle < -1 || angle > 1 || dimensionless < 4.01 || dimensionless > 100 || energy === 91.1876) { setError('请满足 mₜ > 0、−1 ≤ cos θ ≤ 1，且 4.01 ≤ s/mₜ² ≤ 100。避开零宽度 Z 极点 √s = 91.1876 GeV。支持 1/3 这样的分数。'); return; }
    setError(''); onCreate(values);
  }
  return <div className="new-run-view"><div className="new-intro"><span className="eyebrow">PARAMETRIC BENCHMARK</span><h1>从一个运动学点开始</h1><p>e⁻e⁺ → tt̄ · 生成、约化、验证与数值输运</p></div>
    <form className="parameter-form" onSubmit={submit}>
      <div className="section-heading"><h2>运动学参数</h2><span>稳定、在壳 top</span></div>
      <label>质心能量 <span>√s / GeV</span><input name="sqrt_s_GeV" value={values.sqrt_s_GeV} onChange={e => setValues({ ...values, sqrt_s_GeV: e.target.value })} inputMode="decimal" autoComplete="off" required /></label>
      <label>散射角 <span>cos θ</span><input name="cos_theta" value={values.cos_theta} onChange={e => setValues({ ...values, cos_theta: e.target.value })} autoComplete="off" required /><small>可输入精确分数，例如 1/3。</small></label>
      <label>Top 质量 <span>mₜ / GeV</span><input name="mt_GeV" value={values.mt_GeV} onChange={e => setValues({ ...values, mt_GeV: e.target.value })} inputMode="decimal" autoComplete="off" required /></label>
      <div className="precision-row"><span>目标精度</span><strong>15 位</strong><span className="muted">由独立检查验收</span></div>
      <p className="field-hint">当前支持 4.01 ≤ s/mₜ² ≤ 100。{Number.isFinite(dimensionless) && mass > 0 && <span> 输入对应 S = {dimensionless.toFixed(6)}。</span>}</p>
      <details className="advanced-settings"><summary>高级 · 运行用途</summary><label>运行模式<select value={values.execution_mode} onChange={e => setValues({ ...values, execution_mode: e.target.value as Parameters['execution_mode'] })}><option value="research">研究运行 · 真实人工审核</option><option value="integration_test">自动化链路验收 · 明确标记</option></select></label><p>{values.execution_mode === 'integration_test' ? '用于验证软件链路；全程显示验收标签，可使用 test_harness 审核。它不代表人已批准物理结论。' : '实际审核人确认计划、Ward 检查和最终结果。'}</p></details>
      {error && <p role="alert" className="inline-error">{error}</p>}
      <button className="button primary full-width" disabled={busy || !connected} type="submit">{busy ? '正在创建…' : '创建计算计划'}<Icon name="arrow" /></button>
      <p className="form-footnote">先审阅计划；Ward 检查通过后仍需人工确认。</p>
    </form>
    <p className="new-scope">{profile?.scope || '本算例验证 Born 振幅与一个裸 QCD 顶点有序干涉项。它不包含完整两圈振幅、重整化或物理截面。'}</p>
  </div>;
}

function NativeRun({ busy, connected, onCreate }: { busy: boolean; connected: boolean; onCreate: () => void }) {
  return <div className="new-run-view"><div className="new-intro"><span className="eyebrow">NATIVE ABISS</span><h1>从原生一圈贡献开始</h1><p>e⁻e⁺ → bb̄ · BFM · 有序 Born 干涉</p></div>
    <div className="parameter-form"><div className="section-heading"><h2>固定参考点</h2><span>原团队的成套输入</span></div>
      <RunParameters parameters={{ s_GeV2: '6561', t_GeV2: '-956', mb_GeV: '4.18', mu_GeV: '1', target_digits: 15 }}/>
      <p>直接使用原生 ABISS 的顶点、盒图、自能与反项系数，并匹配同点、同维数的 AMFlow 主积分。原有中性自能直接读入。</p>
      <p>独立检查背景场 Ward 恒等式与顶点 UV 极点；审阅这些证据后，装配 QCD／EW 干涉并按 minimal-poles 方案减除红外极点。</p>
      <p>结果包含初态自旋平均，固定外态色，尚未乘 2 Re 或 N꜀。这是既有系数的原生装配，不重新生成全套图、主积分或反项常数。</p>
      <button className="button primary full-width" disabled={busy || !connected} onClick={onCreate}>{busy ? '正在创建…' : '创建原生计算计划'}<Icon name="arrow"/></button>
      <p className="form-footnote">先查看实际计划和输入来源，再决定执行。自然语言模型连接不是此入口的前提。</p>
    </div></div>;
}

function RunParameters({ parameters = {} }: { parameters?: Json }) {
  const rows = parameters.s_GeV2
    ? [['s', `${parameters.s_GeV2} GeV²`], ['t', `${parameters.t_GeV2} GeV²`], ['mᵦ', `${parameters.mb_GeV} GeV`], ['μ', `${parameters.mu_GeV} GeV`]]
    : [['√s', `${parameters.sqrt_s_GeV} GeV`], ['cos θ', parameters.cos_theta], ['mₜ', `${parameters.mt_GeV} GeV`]];
  return <div className="parameter-strip">{rows.map(([label,value]) => <span key={label}>{label} <b>{value}</b></span>)}<span>目标 <b>{parameters.target_digits || 15} 位</b></span></div>;
}

function Results({ results, run }: { results?: Json; run: RunDetail }) {
  if (!results || !Object.keys(results).some(key => key !== 'scope' && key !== 'input')) return <div className="empty-content"><Icon name="activity" size={30} /><h2>结果尚未就绪</h2><p>完成当前配方后，这里会展示实际数值、归一化约定与检查范围。</p><Badge status={run.status} /></div>;
  if (Array.isArray(results.assembled_laurent)) {
    const rows = results.assembled_laurent;
    const finite = (channel: string) => rows.find((row: Json) => row.sector === `${channel}MinimalPoleRemainder`)?.coefficients?.find((row: Json) => row.epsilon_power === 0);
    const qcd = finite('QCD'), ew = finite('EW');
    if (qcd && ew) return <div className="results-view"><FiniteResult result={{ target_digits: 15, QCD: { coupling: 'EL^4 GS^2', finite: qcd }, EW: { coupling: 'EL^6', finite: ew } }}/><p className="scope-note">原生 ABISS 的一圈干涉系数，包含原有中性自能、场与参数反项。同点主积分和反项常数已随本次计划保存。</p><details className="note-details"><summary>查看重整化、IR 减除与有限余项的逐阶数据</summary><pre className="json-view">{printable(rows)}</pre></details></div>;
  }
  if (results.QCD && results.EW) return <div className="results-view"><FiniteResult result={results} /><HelicityResult result={results.helicity_summary} /><p className="scope-note">{results.scope}</p></div>;
  const born = results.born, vertex = results.vertex || results.bare_vertex;
  return <div className="results-view">
    <div className="section-heading"><h2>数值结果</h2><span>后端实际计算数据</span></div>
    {results.error && <p className="inline-error">{printable(results.error)}</p>}
    {born && <section className="result-card"><span className="eyebrow">BORN · γ / Z</span><h3>颜色求和的树级振幅平方</h3><div className="numerical-value">{printable(born.value ?? born.value_real ?? born.total ?? born)}</div><p>{born.normalization || '初态自旋平均、末态自旋与颜色求和。'}</p>{born.source && <small className="source-path">来源：{printable(born.source)}</small>}</section>}
    {vertex && <section className="result-card"><span className="eyebrow">ONE BARE QCD VERTEX</span><h3>单个裸顶点 · 有序干涉</h3><p>{vertex.normalization || '固定对角颜色；不额外乘 Nc 或 2 Re。'}</p>
      {Array.isArray(vertex.coefficients) ? <div className="coefficient-list">{vertex.coefficients.map((row: Json, index: number) => <div className="coefficient" key={index}><span className="epsilon-label">ε<sup>{row.epsilon_power ?? row.power}</sup></span><dl><dt>实部</dt><dd>{printable(row.real ?? row.re)}</dd><dt>虚部</dt><dd>{printable(row.imaginary ?? row.imag ?? row.im)}</dd></dl></div>)}</div> : <pre className="json-view">{printable(vertex)}</pre>}
      {vertex.source && <small className="source-path">来源：{printable(vertex.source)}</small>}
    </section>}
    {!born && !vertex && <pre className="json-view">{printable(results)}</pre>}
    <p className="scope-note">{born && vertex?.coefficients && '两项采用不同的颜色和干涉约定，请分别读取。'}{results.scope || '本结果未组成完整重整化振幅或物理截面。'}</p>
  </div>;
}

function Checks({ checks }: { checks: Json[] }) { return checks.length ? <ul className="checks-list">{checks.map((check, index) => <li key={`${check.name}-${index}`}><span className={`check-icon ${check.passed === true ? 'success' : check.passed === false ? 'danger' : 'neutral'}`}><Icon name={check.passed === true ? 'check' : check.passed === false ? 'close' : 'clock'} size={14} /></span><div><span>{check.label || check.name || '未命名检查'}</span>{check.detail && <small>{printable(check.detail)}</small>}{check.evidence && <details><summary>查看检查证据</summary><pre>{printable(check.evidence)}</pre></details>}</div><b>{check.passed === true ? '通过' : check.passed === false ? '失败' : '未判定'}</b></li>)}</ul> : <p className="muted">尚无检查报告。</p>; }

function ReviewEvidence({ report, checks }: { report: Json | null | undefined; checks: Json[] }) {
  const groups = report?.review_evidence ?? (Array.isArray(report?.phases) ? Object.fromEntries(report.phases.map((item: Json) => [item.phase, item])) : null);
  if (!groups) return <Checks checks={checks} />;
  return <div className="review-evidence-groups"><h3>{report?.review_evidence ? '独立物理检查与负对照' : '各原生阶段的实际检查'}</h3>{Object.entries(groups).map(([name,value]) => {
    const evidence = value as Json, rows = checks.filter(item => item.group === name);
    return <details className="review-evidence-group" key={name}><summary><strong>{evidence.label || name}</strong><span>{rows.length ? `${rows.filter(row => row.passed === true).length}/${rows.length} 通过` : evidence.passed === true ? '原生报告通过' : '详情见原生报告'}</span></summary><p>{evidence.reused_verified_phase ? '复用同次运行中已验证的阶段；原始产物保留。' : evidence.scope || '本次重新执行；适用范围见原始报告。'}</p><Checks checks={rows} /></details>;
  })}<details className="review-evidence-group"><summary>报告来源与输入一致性检查</summary><Checks checks={checks.filter(item => !item.group)} /></details></div>;
}

function WardCases({ ward }: { ward: Json | undefined }) {
  if (!Array.isArray(ward?.cases)) return null;
  return <section className="ward-cases"><h3>正投影与负对照</h3>{ward.cases.map((item: Json, index: number) => <div className="ward-case" key={index}><div><strong>{item.name}</strong><span>{item.expected_zero ? '正确动量 · 预期为零' : '错误动量 · 预期非零'}</span></div><Badge status={typeof item.all_channels_zero === 'boolean' && item.all_channels_zero === item.expected_zero ? 'PASSED' : 'UNKNOWN'} label={item.all_channels_zero === true ? '精确为零' : item.all_channels_zero === false ? '保留非零项' : '未返回'} /><details><summary>查看各积分维数的实际证据</summary>{(item.channels || []).map((channel: Json, channelIndex: number) => <div className="ward-channel" key={channelIndex}><b>D{channel.dimension} · {channel.reduced_zero === true ? '约化后为零' : channel.reduced_zero === false ? '约化后非零' : '未判定'}</b><pre>{printable(channel.reduced_expression)}</pre></div>)}</details></div>)}<p>{ward.scope || '仅检验该在壳顶点的两个投影，不证明完整 Ward 基。'}</p></section>;
}

function RetryEvidence({ run, task, report }: { run: RunDetail; task?: Task; report?: Json | null }) {
  const history = (run.snapshot?.retry_history || []).filter((item: Json) => item.task_id === task?.task_id);
  const reused = (report?.phases || []).filter((item: Json) => item.reused_verified_phase === true);
  if (!history.length && !reused.length) return null;
  return <section className="retry-evidence"><h3>尝试与续算记录</h3>{history.map((item: Json) => <details key={item.attempt}><summary>Attempt {item.previous_attempt} → {item.attempt}{item.resume_from ? ' · 从已保存阶段续算' : ' · 重新运行'}</summary><p>{item.reason}</p><p>原作业：<code>{item.previous_job_id}</code></p><p>旧输出保留：<code>{item.previous_output_dir}</code></p>{item.failures?.length > 0 && <pre className="json-view">{printable(item.failures)}</pre>}</details>)}{reused.length > 0 && <p>本次实际复用了 {reused.length} 个已验证阶段：{reused.map((item: Json) => item.phase).join('、')}。其余阶段的执行记录见原始报告。</p>}</section>;
}

function ReviewCard({ run, checks, busy, connected, onReview }: { run: RunDetail; checks: Json[]; busy: boolean; connected: boolean; onReview: (approved: boolean, reviewer: string, note: string) => void }) {
  const [reviewer, setReviewer] = useState(''), [note, setNote] = useState(''), [inspected, setInspected] = useState(false);
  const kind = run.status === 'AWAITING_PLAN_REVIEW' ? 'plan' : run.status === 'AWAITING_TASK_REVIEW' ? 'ward' : 'scientific';
  useEffect(() => { setInspected(false); setNote(''); }, [run.run_id, run.review?.interrupt_id, run.status]);
  return <section className={`review-card ${kind === 'plan' ? 'plan-review' : ''}`}><div className="section-heading"><h3>{kind === 'plan' ? '计划审核' : kind === 'ward' ? '物理检查审核' : '结果审核'}</h3><span className="review-tag">HUMAN IN THE LOOP</span></div>
    <p>{kind === 'plan' ? '核对参数、计算范围与资源后开始。' : kind === 'ward' ? '请核对各恒等式的适用范围、反项约定及非零负对照，再批准后续计算。' : '请核对实际系数、独立检查与归一化后记录决定。'}</p>
    {kind === 'ward' && <div className="review-check-count">当前可见 {checks.length} 项实际检查{!checks.length && ' · 等待读取报告'}</div>}
    <label className="checkbox-label"><input type="checkbox" checked={inspected} onChange={e => setInspected(e.target.checked)} />我已查看{kind === 'plan' ? '参数和计划' : '实际报告及检查范围'}</label>
    <label className="compact-label">审核人<input value={reviewer} onChange={e => setReviewer(e.target.value)} placeholder="填写实际审核人姓名" autoComplete="name" /></label>
    <label className="compact-label">审核备注 <span>可选</span><textarea value={note} onChange={e => setNote(e.target.value)} rows={2} placeholder="记录判断或需要补充的检查" /></label>
    <div className="review-actions"><button className="button secondary" disabled={busy || !connected || !reviewer.trim()} onClick={() => onReview(false, reviewer.trim(), note)}>拒绝</button><button className="button primary" disabled={busy || !connected || !reviewer.trim() || !inspected || (kind === 'ward' && !checks.length)} onClick={() => onReview(true, reviewer.trim(), note)}>批准并继续<Icon name="arrow" size={16} /></button></div>
    <small>姓名用于审核记录。模型不会代替此决定。</small>
  </section>;
}

function Inspector({ run, task, tab, setTab, busy, connected, artifact, artifactLoading, artifactError, loadArtifact, onReview, onRetry, onCancel, showReview, modelState, nativeEntry = false }: {
  run: RunDetail | null; task: Task | undefined; tab: string; setTab: (tab: string) => void; busy: boolean; connected: boolean; artifact: Json | string | null; artifactLoading: boolean; artifactError: string; loadArtifact: (kind: string) => void; onReview: (approved: boolean, reviewer: string, note: string) => void; onRetry: (timeout: number) => void; onCancel: () => void; showReview: boolean; modelState: string; nativeEntry?: boolean;
}) {
  const [timeout, setTimeoutValue] = useState('600');
  useEffect(() => setTimeoutValue(String(task?.timeout_seconds || 600)), [task?.task_id, task?.timeout_seconds]);
  const fullReport = reportFromArtifact(artifact);
  const report = tab === 'report' ? fullReport ?? task?.report : task?.report;
  const ward = fullReport?.result_summary?.ward ?? task?.report?.result_summary?.ward ?? ((task?.task_id === run?.review?.task_id || task?.task_id === 'ward') ? run?.results?.ward : undefined);
  const checks = collectChecks(report);
  const isFailed = task && /FAILED|ERROR|CANCELLED|TIMED_OUT/.test(taskState(task, run));
  const isRunning = task && ['RUNNING', 'QUEUED'].includes(task.process_state || '') && task.job_id;
  return <aside className="inspector"><header className="inspector-heading"><div><span className="eyebrow">INSPECTOR</span><h2>{task ? labelFor(task) : run ? '运行规范' : '算例范围'}</h2></div><Icon name="file" /></header>
    {run && <div className="detail-tabs" role="tablist" aria-label="任务详情">{[['overview', '概览'], ['input', '输入'], ['report', '报告'], ['logs', '日志']].map(([id, title]) => <button role="tab" aria-selected={tab === id} className={tab === id ? 'selected' : ''} key={id} onClick={() => setTab(id)}>{title}</button>)}</div>}
    <div className="inspector-scroll">
      {!run && nativeEntry ? <><div className="scope-block"><h3>原生 ABISS 一圈装配</h3><p>读取原团队的顶点、盒图、中性自能和反项系数，匹配同点、同维数主积分。</p></div><ol className="scope-stages">{['保存本次实际使用的输入','独立 Ward 与顶点 UV 检查','审阅物理检查证据','原始 NLO 部门与反项装配','IR 极点检查与有限干涉','最终科学审阅'].map(text => <li key={text}>{text}</li>)}</ol><div className="scope-block"><h3>本次输出</h3><p>初态自旋平均、固定外态色的 QCD／EW 有序 Born 干涉；minimal-poles 有限余项。</p><p>参数固定为原参考点。此入口复用已有系数与主积分；不重新生成全套边界。</p></div></> : !run ? <><div className="scope-block"><h3>一条可检查的计算链</h3><p>从生成费曼图到有限 ε 数值装配，检查与数据保留在每一步。</p></div><ol className="scope-stages">{['Born 振幅与独立对照', '单个 QCD 顶点与 IBP 约化', '两个非平凡 Ward 投影', 'AMFlow 绝对边界', 'C++ 自动分段输运', '裸顶点 Laurent 系数装配'].map(text => <li key={text}>{text}</li>)}</ol><div className="scope-block"><h3>明确的计算范围</h3><p>无质量电子、稳定在壳 top、零 Z 宽度。EL = GS = 1，μᵣ = mₜ。</p><p>当前包含一个裸 QCD 顶点，不是完整一圈或两圈物理截面。</p></div><span className="model-note">{modelState}</span></> : <>
        {showReview && run.status === 'AWAITING_PLAN_REVIEW' && <ReviewCard run={run} checks={[]} busy={busy} connected={connected} onReview={onReview} />}
        {tab === 'overview' && <>
          <div className="detail-status"><Badge status={task ? taskState(task, run) : run.status} />{task && <span>Attempt {task.attempt || 1}</span>}</div>
          <dl className="metadata-list"><dt>对象</dt><dd>{task?.task_id || run.run_id}</dd>{task?.job_id && <><dt>Job ID</dt><dd>{task.job_id}</dd></>}<dt>用时</dt><dd>{elapsed(task?.elapsed_seconds ?? task?.report?.elapsed_seconds)}</dd><dt>检查范围</dt><dd>{task?.report?.scope || task?.scope || run.scope || '读取后端报告以查看范围'}</dd></dl>
          {task?.progress && <section className="detail-section"><h3>运行进度</h3><Progress value={task.progress} /></section>}
          {task?.report && <section className="detail-section"><div className="section-heading"><h3>检查摘要</h3><button className="text-button" onClick={() => setTab('report')}>完整报告<Icon name="chevron" size={13} /></button></div><Checks checks={checks.slice(0, 5)} />{checks.length > 5 && <small className="muted">另有 {checks.length - 5} 项检查</small>}</section>}
          {Array.isArray(task?.report?.limitations) && <div className="scope-block"><h3>适用范围</h3>{task.report.limitations.map((item: string, index: number) => <p key={index}>{item}</p>)}</div>}
          <RetryEvidence run={run} task={task} report={fullReport} />
          {(task?.error || task?.executor_error || task?.validation_error || task?.report?.error || task?.report_issue) && <p className="inline-error">{[task?.error, task?.executor_error, task?.validation_error, task?.report?.error, task?.report_issue].filter(Boolean).map(printable).join('\n')}</p>}
          {isRunning && <button className="button secondary full-width" disabled={busy || !connected} onClick={onCancel}><Icon name="pause" size={16} />请求取消此任务</button>}
          {isFailed && <section className="retry-card"><h3>重试此任务</h3><p>创建新 attempt，保留原结果与科学输入。</p><label className="compact-label">执行预算 / 秒<input type="number" min="1" max="7200" value={timeout} onChange={e => setTimeoutValue(e.target.value)} /></label><button className="button secondary full-width" disabled={busy || !connected || !Number.isInteger(Number(timeout)) || Number(timeout) < 1 || Number(timeout) > 7200} onClick={() => onRetry(Number(timeout))}><Icon name="refresh" size={15} />按此预算重试</button></section>}
        </>}
        {tab === 'input' && <><div className="section-heading"><h3>本次实际输入</h3></div><pre className="json-view">{printable(task?.input ?? task?.inputs ?? run.parameters)}</pre><div className="scope-block"><p>从 API 读取。更改物理参数请创建新的运行。</p></div></>}
        {tab === 'report' && <>
          <div className="section-heading"><h3>实际检查报告</h3>{task && <button className="icon-button" onClick={() => loadArtifact('report')} aria-label="刷新报告"><Icon name="refresh" size={15} /></button>}</div>
          {artifactLoading && <p className="muted">正在读取报告…</p>}{artifactError && <p role="alert" className="inline-error">{artifactError}</p>}
          <ReviewEvidence report={report} checks={checks} />
          <RetryEvidence run={run} task={task} report={report} />
          <WardCases ward={ward} />
          {typeof artifact === 'object' && artifact?.truncated && <p className="inline-error">报告超过读取上限，当前片段不完整。请查看服务器完整报告后审核。</p>}
          {report && <details className="raw-details"><summary>原始报告数据</summary><pre className="json-view">{printable(report)}</pre></details>}
          {!task && <p className="muted">选择流程节点以查看它的报告。</p>}
        </>}
        {tab === 'logs' && <>
          <div className="log-toolbar"><h3>日志尾部</h3><button className="button small" onClick={() => loadArtifact('stdout')} disabled={!task}>stdout</button><button className="button small" onClick={() => loadArtifact('stderr')} disabled={!task}>stderr</button></div>
          {artifactLoading && <p className="muted">正在读取…</p>}{artifactError && <p role="alert" className="inline-error">{artifactError}</p>}
          <pre className="log-view">{typeof artifact === 'string' ? artifact : artifact?.text ?? artifact?.content ?? (artifact ? printable(artifact) : '选择日志来源。')}</pre>
          {typeof artifact === 'object' && artifact?.truncated && <small className="muted">显示有界日志片段；完整日志保存在服务器。</small>}
        </>}
        {showReview && tab !== 'report' && <WardCases ward={ward} />}
        {showReview && run.status !== 'AWAITING_PLAN_REVIEW' && <ReviewCard run={run} checks={collectChecks(fullReport ?? { ...task?.report, ward })} busy={busy || artifactLoading || Boolean(typeof artifact === 'object' && artifact?.truncated)} connected={connected} onReview={onReview} />}
      </>}
    </div>
  </aside>;
}

function Progress({ value }: { value: any }) {
  if (typeof value !== 'object' || value === null) return <p className="muted">{printable(value)}</p>;
  const done = value.completed ?? value.completed_edges ?? value.completed_cpp_edges, total = value.total ?? value.total_edges ?? value.total_cpp_edges;
  return <div className="progress-detail">{value.stage && <p>{value.stage}</p>}{Number.isFinite(Number(done)) && Number(total) > 0 ? <><div className="progress-track"><span style={{ width: `${Math.min(100, 100 * Number(done) / Number(total))}%` }} /></div><small>{done} / {total} {value.total_edges != null || value.total_cpp_edges != null ? '数值段已完成' : '步骤已完成'}</small></> : <pre>{printable(value)}</pre>}</div>;
}

export default function App() {
  const [theme, setTheme] = useState<'light' | 'dark'>(() => { const saved = localStorage.getItem('app-shell-theme'); return saved === 'dark' || saved === 'light' ? saved : 'light'; });
  const [runs, setRuns] = useState<RunSummary[]>([]), [selected, setSelected] = useState<string | null>(() => localStorage.getItem('hep-selected-run')), [detail, setDetail] = useState<RunDetail | null>(null), [profile, setProfile] = useState<Json | null>(null);
  const [newRun, setNewRun] = useState(() => Boolean(localStorage.getItem('hep-selected-intent') || localStorage.getItem('hep-selected-experiment'))), [selectedTask, setSelectedTask] = useState<string | null>(null), [tab, setTab] = useState('overview'), [view, setView] = useState('workflow');
  const [connection, setConnection] = useState<'loading' | 'online' | 'offline'>('loading'), [updated, setUpdated] = useState<Date | null>(null), [revision, setRevision] = useState(0), [error, setError] = useState(''), [networkError, setNetworkError] = useState(''), [busy, setBusy] = useState('');
  const [artifact, setArtifact] = useState<any>(null), [artifactError, setArtifactError] = useState(''), [artifactLoading, setArtifactLoading] = useState(false), [sidebarOpen, setSidebarOpen] = useState(false), [mobilePanel, setMobilePanel] = useState('canvas');
  const [entryMode, setEntryMode] = useState('intent'), [intents, setIntents] = useState<Intent[]>([]), [selectedIntent, setSelectedIntent] = useState<string | null>(() => localStorage.getItem('hep-selected-intent'));
  const [intentDetail, setIntentDetail] = useState<Intent | null>(null), [intentError, setIntentError] = useState(''), [intentDraft, setIntentDraft] = useState('');
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false), [inspectorVisible, setInspectorVisible] = useState(true), [drawerOpen, setDrawerOpen] = useState(false), [drawerTab, setDrawerTab] = useState('activity');
  const [navWidth, setNavWidth] = useState(() => Math.max(180, Math.min(340, Number(localStorage.getItem('hep-nav-width')) || 224))), [inspectorWidth, setInspectorWidth] = useState(() => Math.max(280, Math.min(520, Number(localStorage.getItem('hep-inspector-width')) || 336))), [drawerHeight, setDrawerHeight] = useState(190);
  const [historyQuery, setHistoryQuery] = useState('');
  const [taskViews, setTaskViews] = useState<Record<string, WorkspaceTab>>(() => { try { return JSON.parse(localStorage.getItem('hep-task-views') || '{}') || {}; } catch { return {}; } });
  const [experiments, setExperiments] = useState<ScienceExperiment[]>([]), [selectedExperiment, setSelectedExperiment] = useState<string | null>(() => localStorage.getItem('hep-selected-experiment'));
  const [experimentDetail, setExperimentDetail] = useState<ScienceExperiment | null>(null), [experimentError, setExperimentError] = useState('');
  const activeExperiment = experimentDetail?.id === selectedExperiment ? experimentDetail : null;
  const showExperiment = Boolean(selectedExperiment);
  const isResearchNotebook = selectedExperiment === bbbarResearchId;
  const [experimentEvidenceOpen, setExperimentEvidenceOpen] = useState(false);
  const [requestedEvidence, setRequestedEvidence] = useState<string | null>(null);
  const [intentEvidenceOpen, setIntentEvidenceOpen] = useState(false);
  function openExperimentEvidence(id?: string) { setRequestedEvidence(id || null); setExperimentEvidenceOpen(true); setMobilePanel('detail'); }
  function closeExperimentEvidence() { setExperimentEvidenceOpen(false); setMobilePanel('canvas'); }
  function toggleEvidence() { if (isResearchNotebook) { if (experimentEvidenceOpen) closeExperimentEvidence(); else openExperimentEvidence(); } else if (showIntent) setIntentEvidenceOpen(!intentEvidenceOpen); else setInspectorVisible(!inspectorVisible); }
  const model = profile?.model_status;
  useEffect(() => { localStorage.setItem('hep-task-views', JSON.stringify(taskViews)); }, [taskViews]);
  useEffect(() => { localStorage.setItem('hep-nav-width', String(navWidth)); }, [navWidth]);
  useEffect(() => { localStorage.setItem('hep-inspector-width', String(inspectorWidth)); }, [inspectorWidth]);

  const [drawerArtifact, setDrawerArtifact] = useState<any>(null), [drawerError, setDrawerError] = useState(''), [drawerLoading, setDrawerLoading] = useState(false);
  const drawerSequence = useRef(0);
  const selectedRef = useRef(selected), artifactSequence = useRef(0);
  const activeDetail = !newRun && !selectedIntent && !selectedExperiment && detail?.run_id === selected ? detail : null;
  const activeIntent = intentDetail?.intent_id === selectedIntent ? intentDetail : null;
  const loadingRun = Boolean(selected && !newRun && !selectedIntent && !selectedExperiment && !activeDetail);
  const showIntent = !activeDetail && !loadingRun && !showExperiment && entryMode === 'intent';
  const evidenceVisible = isResearchNotebook ? experimentEvidenceOpen : showIntent ? intentEvidenceOpen : inspectorVisible;
  const task = activeDetail?.tasks?.find(item => item.task_id === selectedTask);
  const showReview = Boolean(activeDetail?.status?.startsWith('AWAITING_') && (activeDetail.status !== 'AWAITING_TASK_REVIEW' || task?.task_id === activeDetail.review?.task_id || task?.task_id === activeDetail.snapshot?.pending_task?.task_id));
  useEffect(() => { document.documentElement.dataset.theme = theme; localStorage.setItem('app-shell-theme', theme); }, [theme]);
  function rememberSelection(id: string | null) {
    selectedRef.current = id;
    if (id) localStorage.setItem('hep-selected-run', id); else localStorage.removeItem('hep-selected-run');
    setSelected(id);
  }
  useEffect(() => { request<Json>('/api/profile').then(setProfile).catch(() => {}); }, [revision]);
  useEffect(() => {
    let alive = true, timer: ReturnType<typeof setTimeout>; const controller = new AbortController();
    async function poll() {
      try {
        const list = await request<{ runs: RunSummary[] }>('/api/runs', { signal: controller.signal });
        if (!alive) return;
        setRuns(list.runs || []);
        if (selected && !(list.runs || []).some(item => item.run_id === selected)) { rememberSelection(null); setDetail(null); }
        else if (selected) {
          const value = await request<RunDetail>(runPath(selected), { signal: controller.signal });
          if (!alive) return;
          setDetail(value);
        }
        setConnection('online'); setNetworkError(''); setUpdated(new Date());
      } catch (reason) { if (alive) { setConnection('offline'); setNetworkError(reason instanceof Error ? reason.message : String(reason)); } }
      finally { if (alive) timer = setTimeout(poll, 2500); }
    }
    poll(); return () => { alive = false; controller.abort(); clearTimeout(timer); };
  }, [selected, revision]);
  useEffect(() => {
    let alive = true, timer: ReturnType<typeof setTimeout>; const controller = new AbortController();
    async function pollIntents() {
      try {
        const list = await request<{ intents: Intent[] }>('/api/intents', { signal: controller.signal });
        if (!alive) return;
        setIntents(list.intents || []);
        if (selectedIntent) {
          const value = await request<Intent>(`/api/intents/${encodeURIComponent(selectedIntent)}`, { signal: controller.signal });
          if (!alive) return;
          setIntentDetail(value);
        }
        setIntentError('');
      } catch (reason) { if (alive) setIntentError(reason instanceof Error ? reason.message : String(reason)); }
      finally { if (alive) timer = setTimeout(pollIntents, 2500); }
    }
    pollIntents(); return () => { alive = false; controller.abort(); clearTimeout(timer); };
  }, [selectedIntent, revision]);
  useEffect(() => {
    let alive = true, timer: ReturnType<typeof setTimeout>; const controller = new AbortController();
    async function pollExperiments() {
      try {
        const list = await request<{experiments: ScienceExperiment[]}>('/api/experiments', {signal:controller.signal});
        if (!alive) return; setExperiments(list.experiments || []);
        if (selectedExperiment) { const value = await request<ScienceExperiment>(`/api/experiments/${encodeURIComponent(selectedExperiment)}`, {signal:controller.signal}); if (!alive) return; setExperimentDetail(value); }
        setExperimentError('');
      } catch (reason) { if (alive) setExperimentError(reason instanceof Error ? reason.message : String(reason)); }
      finally { if (alive) timer = setTimeout(pollExperiments, 4000); }
    }
    pollExperiments(); return () => { alive = false; controller.abort(); clearTimeout(timer); };
  }, [selectedExperiment, revision]);
  function rememberExperiment(id: string | null) { if (id) localStorage.setItem('hep-selected-experiment', id); else localStorage.removeItem('hep-selected-experiment'); setSelectedExperiment(id); }
  function chooseExperiment(id: string) { setExperimentEvidenceOpen(false); setRequestedEvidence(null); rememberIntent(null); rememberExperiment(id); setNewRun(true); setDrawerTab('activity'); setSidebarOpen(false); setMobilePanel('canvas'); setError(''); }
  function rememberIntent(id: string | null) {
    if (id) localStorage.setItem('hep-selected-intent', id); else localStorage.removeItem('hep-selected-intent');
    setSelectedIntent(id);
  }
  function chooseIntent(id: string) { rememberExperiment(null); setDrawerTab('activity'); rememberIntent(id); setEntryMode('intent'); setNewRun(true); setSidebarOpen(false); setMobilePanel('canvas'); setError(''); }
  async function intentAction(kind: 'create' | 'retry' | 'submit', prompt?: string, executionMode = 'research') {
    setBusy(`intent-${kind}`); setError('');
    try {
      const path = kind === 'create' ? '/api/intents' : `/api/intents/${encodeURIComponent(selectedIntent!)}/${kind}`;
      const value = await post<any>(path, kind === 'create' ? { prompt, execution_mode: executionMode } : {});
      if (kind === 'submit') { setIntentDetail(value.intent ?? null); selectRun(value.run_id); if (value.run) setDetail(value.run); }
      else { const record = value.intent ?? value; setIntentDetail(record); chooseIntent(record.intent_id); }
      setRevision(value => value + 1);
    } catch (reason) { setError(reason instanceof Error ? reason.message : String(reason)); }
    finally { setBusy(''); }
  }
  useEffect(() => { setArtifact(null); setArtifactError(''); artifactSequence.current++; if (activeDetail?.tasks?.length && !activeDetail.tasks.some(item => item.task_id === selectedTask)) setSelectedTask(activeDetail.review?.task_id || activeDetail.tasks[0].task_id); }, [activeDetail?.run_id]);
  const loadArtifact = useCallback(async (kind: string) => {
    if (!selected || !selectedTask) return;
    const sequence = ++artifactSequence.current; setArtifactLoading(true); setArtifactError('');
    try { const value = await request<any>(`${runPath(selected)}/artifacts/${encodeURIComponent(selectedTask)}/${kind}`); if (sequence === artifactSequence.current) setArtifact(value); }
    catch (reason) { if (sequence === artifactSequence.current) setArtifactError(reason instanceof Error ? reason.message : String(reason)); }
    finally { if (sequence === artifactSequence.current) setArtifactLoading(false); }
  }, [selected, selectedTask]);
  useEffect(() => { artifactSequence.current++; setArtifact(null); setArtifactError(''); setArtifactLoading(false); if (tab === 'report') loadArtifact('report'); if (tab === 'logs') loadArtifact('stdout'); }, [selected, selectedTask, tab, task?.process_state, activeDetail?.status]);
  const loadDrawerArtifact = useCallback(async (kind: string) => {
    if (!selected || !selectedTask || !['stdout', 'stderr'].includes(kind)) return;
    const sequence = ++drawerSequence.current; setDrawerLoading(true); setDrawerError('');
    try { const value = await request<any>(`${runPath(selected)}/artifacts/${encodeURIComponent(selectedTask)}/${kind}`); if (sequence === drawerSequence.current) setDrawerArtifact(value); }
    catch (reason) { if (sequence === drawerSequence.current) setDrawerError(reason instanceof Error ? reason.message : String(reason)); }
    finally { if (sequence === drawerSequence.current) setDrawerLoading(false); }
  }, [selected, selectedTask]);
  useEffect(() => { drawerSequence.current++; setDrawerArtifact(null); setDrawerError(''); setDrawerLoading(false); if (drawerOpen && selectedTask && ['stdout', 'stderr'].includes(drawerTab)) loadDrawerArtifact(drawerTab); }, [selected, selectedTask, drawerTab, drawerOpen, task?.process_state]);
  async function action(name: string, path: string, body: Json) {
    setBusy(name); setError('');
    try {
      const response = await post<any>(path, body);
      if (name === 'create') { rememberExperiment(null); rememberIntent(null); rememberSelection(response.run_id); setNewRun(false); setSelectedTask(null); setView('workflow'); setMobilePanel('canvas'); }
      const returned = response.run || (response.run_id && response.tasks ? response : null);
      if (returned && (returned.run_id === selectedRef.current || name === 'create')) setDetail(returned);
      setRevision(value => value + 1);
    } catch (reason) { setError(reason instanceof Error ? reason.message : String(reason)); }
    finally { setBusy(''); }
  }
  function selectRun(id: string) { rememberExperiment(null); setDrawerTab('activity'); rememberIntent(null); rememberSelection(id); setNewRun(false); setSelectedTask(null); setTab('overview'); setView('workflow'); setSidebarOpen(false); setMobilePanel('canvas'); setError(''); }
  function reviewFocus() { if (!activeDetail) return; setInspectorVisible(true); const id = activeDetail.review?.task_id || activeDetail.snapshot?.pending_task?.task_id; if (id) { setSelectedTask(id); setTab('report'); } else { setTab('overview'); if (activeDetail.status === 'AWAITING_SCIENTIFIC_REVIEW') setView('results'); } setMobilePanel('detail'); }
  const mutationsBusy = !!busy || Boolean(activeDetail?.action_pending);
  const backendError = activeDetail?.controller_error || (activeDetail?.snapshot?.node_errors?.length ? activeDetail.snapshot.node_errors : null) || (activeDetail?.errors?.length ? activeDetail.errors : null);
  const completed = activeDetail?.tasks?.filter(item => item.validation_state === 'PASSED' || item.report?.passed === true).length || 0, total = activeDetail?.tasks?.length || 0;
  const activeKey = selectedExperiment ? `experiment:${selectedExperiment}` : selectedIntent ? `intent:${selectedIntent}` : selected && !newRun ? `run:${selected}` : 'new';
  const researchTasks = useMemo(() => buildTaskHistory(runs, intents, experiments, taskGroups as TaskGroup[]), [runs, intents, experiments]);
  const activeResearchTask = researchTasks.find(item => item.members.some(ref => recordKey(ref) === activeKey));
  const filteredTasks = researchTasks.filter(item => item.searchText.includes(historyQuery.trim().toLowerCase()));
  const currentKind = activeKey.split(':')[0];
  const currentRecords = activeResearchTask?.members.filter(ref => ref.kind === currentKind) || [];
  const recordTitle = (ref: WorkspaceTab) => activeResearchTask?.labels[recordKey(ref)] || (ref.kind === 'experiment' ? experiments.find(row => row.id === ref.id)?.title : ref.kind === 'run' ? runs.find(row => row.run_id === ref.id)?.title : intents.find(row => row.intent_id === ref.id)?.prompt) || ref.id;
  function openRecord(ref: WorkspaceTab) { if (ref.kind === 'experiment') chooseExperiment(ref.id); else if (ref.kind === 'intent') chooseIntent(ref.id); else selectRun(ref.id); }
  function openResearchTask(item: ResearchTask) { const saved = taskViews[item.id]; openRecord(saved && item.members.some(ref => recordKey(ref) === recordKey(saved)) ? saved : item.preferred); }
  useEffect(() => {
    const ref = activeResearchTask?.members.find(item => recordKey(item) === activeKey);
    if (!activeResearchTask || !ref) return;
    const id = activeResearchTask.id;
    setTaskViews(previous => previous[id] && recordKey(previous[id]) === activeKey ? previous : { ...previous, [id]: ref });
  }, [activeResearchTask?.id, activeKey]);
  function startRequest() { rememberExperiment(null); setDrawerTab('activity'); rememberIntent(null); setIntentDraft(''); setEntryMode('intent'); setNewRun(true); setSidebarOpen(false); setMobilePanel('canvas'); setError(''); }
  return <div className={`app-window workspace-v2 ${sidebarCollapsed ? 'nav-collapsed' : ''} ${evidenceVisible ? '' : 'evidence-collapsed'} ${isResearchNotebook ? 'research-mode' : ''} ${showIntent ? 'launch-mode' : ''}`} style={{ '--nav-width': `${navWidth}px`, '--inspector-width': `${inspectorWidth}px`, '--drawer-height': `${drawerHeight}px` } as React.CSSProperties}>
    <header className="titlebar"><div className="titlebar-brand"><button className="icon-button" aria-label="切换工作区侧栏" onClick={() => { if (window.innerWidth <= 950) setSidebarOpen(!sidebarOpen); else setSidebarCollapsed(!sidebarCollapsed); }}><Icon name="sidebar" size={16} /></button><span className="brand-symbol">∮</span><strong>Loop</strong><span className="titlebar-divider" /><span>Physics workspace</span></div><div className="titlebar-context"><span className="status-dot" />{isResearchNotebook ? '研究记录' : activeExperiment ? activeExperiment.driver || '科学实验' : model?.configured ? model.model : '模型状态待配置'}<span className="context-separator">/</span>{isResearchNotebook ? 'BFM · 一圈虚修正' : activeExperiment?.model_api_used === false ? '在线规划器未参与科学执行' : 'Background field method'}</div><div className="titlebar-actions"><span className={`connection ${connection}`} role="status"><i />{connection === 'online' ? '连接正常' : connection === 'offline' ? '连接中断' : '连接中'}</span><button className="icon-button" aria-label="刷新实际状态" onClick={() => setRevision(value => value + 1)}><Icon name="refresh" size={15} className={busy ? 'spinning' : ''} /></button><button className={`icon-button ${evidenceVisible ? 'selected' : ''}`} aria-label="切换证据面板" onClick={toggleEvidence}><Icon name="panel" size={16} /></button><button className="icon-button" aria-label={theme === 'light' ? '切换深色主题' : '切换浅色主题'} onClick={() => setTheme(theme === 'light' ? 'dark' : 'light')}><Icon name={theme === 'light' ? 'moon' : 'sun'} size={15} /></button></div></header>
    <div className={`app-shell ${sidebarOpen ? 'sidebar-open' : ''}`}>
      {sidebarOpen && <button className="sidebar-scrim" aria-label="关闭任务列表" onClick={() => setSidebarOpen(false)} />}
      <nav className="sidebar task-sidebar" aria-label="研究任务">
        <button className="new-request-row" onClick={startRequest}><Icon name="plus" size={15} /><span>新建任务</span></button>
        <label className="history-search"><Icon name="search" size={13} /><input aria-label="搜索任务" placeholder="搜索任务…" value={historyQuery} onChange={event => setHistoryQuery(event.target.value)} /></label>
        <div className="run-list task-history">{filteredTasks.map(item => <button key={item.id} title={item.title} aria-current={activeResearchTask?.id === item.id ? 'page' : undefined} className={`research-task ${activeResearchTask?.id === item.id ? 'selected' : ''}`} onClick={() => openResearchTask(item)}><span>{item.title}</span><time dateTime={item.updatedAt ? new Date(item.updatedAt).toISOString() : undefined}>{item.updatedAt ? new Date(item.updatedAt).toLocaleDateString('zh-CN', { month: 'numeric', day: 'numeric' }) : ''}</time></button>)}
          {!filteredTasks.length && <p className="sidebar-empty">{historyQuery ? '没有匹配的任务' : '从一个新的研究任务开始。'}</p>}
          {(intentError || experimentError) && <p className="sidebar-empty" role="status">部分记录读取失败，正在重连。</p>}
        </div>
      </nav><ResizeHandle label="调整侧栏宽度" value={navWidth} min={180} max={340} onChange={setNavWidth} />
      <main className={`workspace mobile-${mobilePanel}`}>
        <div className="task-contextbar">
          <span className="task-context-title" title={activeResearchTask?.title}>{activeResearchTask?.title || '新建任务'}</span>
          {activeResearchTask && <div className="task-record-views" role="tablist" aria-label="任务内容">{([{kind:'intent', label:'需求与方案'}, {kind:'run', label:'计算记录'}, {kind:'experiment', label:'研究记录'}] as const).map(({kind, label}) => {
            const refs = activeResearchTask.members.filter(ref => ref.kind === kind);
            return refs.length > 0 && <button key={kind} role="tab" aria-selected={currentKind === kind} className={currentKind === kind ? 'selected' : ''} onClick={() => openRecord(refs[0])}>{label}</button>;
          })}</div>}
          {currentRecords.length > 1 && <select aria-label="选择任务内记录" value={activeKey} onChange={event => { const ref = currentRecords.find(item => recordKey(item) === event.target.value); if (ref) openRecord(ref); }}>{currentRecords.map(ref => <option key={recordKey(ref)} value={recordKey(ref)}>{recordTitle(ref)}</option>)}</select>}
        </div>
        {(error || networkError) && <div className="error-banner" role="alert"><Icon name="warning" size={17} /><span>{error || networkError}{connection === 'offline' && updated ? '；当前展示上次成功读取的数据。' : ''}</span><button className="icon-button" aria-label="关闭错误提示" onClick={() => { setError(''); setNetworkError(''); }}><Icon name="close" size={15} /></button></div>}
        {activeDetail && <header className="workspace-header"><div><div className="breadcrumb">RUN / {activeDetail.run_id}</div><h1>{activeDetail.title || '物理计算运行'}</h1><div className="run-subtitle"><Badge status={activeDetail.queued ? 'QUEUED' : activeDetail.status} />{activeDetail.execution_mode === 'integration_test' && <span className="test-label">自动化验收</span>}<span>{updated ? `${updated.toLocaleTimeString('zh-CN')} 更新` : '等待状态'}</span></div></div></header>}
        {activeDetail && <RunParameters parameters={activeDetail.parameters} />}
        {activeDetail?.status?.startsWith('AWAITING_') && <div className="gate-banner"><Icon name="pause" size={16} /><span>{activeDetail.status === 'AWAITING_TASK_REVIEW' ? '物理检查已返回，等待人工审阅后继续。' : activeDetail.status === 'AWAITING_PLAN_REVIEW' ? '计算计划已就绪，等待审核。' : '计算已完成，等待最终结果审核。'}</span><button className="text-button" onClick={reviewFocus}>查看审核<Icon name="arrow" size={15} /></button></div>}
        {activeDetail?.queued && <div className="queue-note">当前运行已排队。先行运行在人工审核期间也保留槽位，结束后继续。{activeDetail.active_run_id && ` 先行任务：${activeDetail.active_run_id}`}</div>}
        {activeDetail?.action_pending && <div className="queue-note" role="status">操作已接受，等待控制器处理。当前审核状态以服务器确认为准。</div>}
        {activeDetail && backendError && <div className="error-banner" role="alert"><Icon name="warning" size={16} /><span>{printable(backendError)}</span>{activeDetail.controller_error && <button className="button small" disabled={mutationsBusy || connection !== 'online'} onClick={() => action('recover', `${runPath(activeDetail.run_id)}/recover`, {})}>重接控制流程</button>}</div>}
        <div className="workspace-body"><section className="main-canvas">
          {showExperiment ? isResearchNotebook && activeExperiment ? <ResearchNotebook experiment={activeExperiment} error={experimentError} busy={!!busy || connection !== 'online'} onEvidence={openExperimentEvidence} onOpenCalculation={() => { const ref = activeResearchTask?.members.find(item => item.kind === 'run'); if (ref) openRecord(ref); }} onReplay={() => action('create', '/api/bbbar/runs', {profile_id: activeExperiment.replay_profile_id || 'bbbar_bfm_reference_v4'})} /> : <ExperimentWorkspace experiment={activeExperiment} error={experimentError} busy={!!busy || connection !== 'online'} onReplay={() => action('create', '/api/bbbar/runs', {profile_id: activeExperiment?.replay_profile_id || 'bbbar_bfm_reference_v3'})} /> : loadingRun ? <div className="empty-content"><h2>正在读取计算记录</h2><p>恢复这个任务的进度与结果。</p></div> : !activeDetail ? <><div className="entry-toolbar segmented" role="tablist" aria-label="创建方式"><button role="tab" aria-selected={entryMode === 'intent'} className={entryMode === 'intent' ? 'selected' : ''} onClick={() => setEntryMode('intent')}>自然语言请求</button><button role="tab" aria-selected={entryMode === 'parameters'} className={entryMode === 'parameters' ? 'selected' : ''} onClick={() => { rememberIntent(null); setEntryMode('parameters'); }}>tt̄ 参数算例</button><button role="tab" aria-selected={entryMode === 'native'} className={entryMode === 'native' ? 'selected' : ''} onClick={() => { rememberIntent(null); setEntryMode('native'); }}>bb̄ 原生 ABISS</button></div>{showIntent ? <IntentWorkbench intent={activeIntent} loading={Boolean(selectedIntent && !activeIntent)} busy={!!busy} connected={connection === 'online'} model={model} draft={intentDraft} onCreate={(prompt, mode) => intentAction('create', prompt, mode)} onRetry={() => intentAction('retry')} onSubmit={() => intentAction('submit')} onOpenRun={selectRun} onEdit={prompt => { setIntentDraft(prompt); rememberIntent(null); }} /> : entryMode === 'native' ? <NativeRun busy={!!busy} connected={connection === 'online'} onCreate={() => action('create', '/api/native/bbbar/runs', {})}/> : <NewRun profile={profile} busy={!!busy} connected={connection === 'online'} onCreate={parameters => action('create', '/api/runs', parameters)} />}</> : <>
            <div className="canvas-toolbar"><div className="segmented" role="tablist" aria-label="运行视图"><button role="tab" aria-selected={view === 'workflow'} className={view === 'workflow' ? 'selected' : ''} onClick={() => setView('workflow')}>计算流程</button><button role="tab" aria-selected={view === 'results'} className={view === 'results' ? 'selected' : ''} onClick={() => setView('results')}>数值结果</button></div><span className="canvas-progress">{completed} / {total} 程序验证通过</span></div>
            {view === 'workflow' ? <WorkflowCanvas run={activeDetail} selected={selectedTask} theme={theme} onSelect={id => { setSelectedTask(id); setTab('overview'); setInspectorVisible(true); setMobilePanel('detail'); }} /> : <Results results={activeDetail.results} run={activeDetail} />}
            <footer className="canvas-footer"><span>{activeDetail.tasks?.some(item => item.task_id === 'fresh_helicity') ? 'BFM 一圈 · 完整有限振幅与独立检查' : activeDetail.tasks?.some(item => ['combined', 'native_assembly'].includes(item.task_id)) ? 'BFM 一圈 · 有序 Born 干涉与独立检查' : activeDetail.tasks?.some(item => item.task_id === 'vertex') ? '单个裸 QCD 顶点 · 非完整两圈振幅' : 'γ/Z Born · 非完整高阶振幅'}</span><span>实际状态由服务器提供</span></footer>
          </>}
        </section><ResizeHandle label="调整证据面板宽度" value={inspectorWidth} min={280} max={520} onChange={setInspectorWidth} reverse /><div className="evidence-pane">{showExperiment ? <ExperimentInspector experiment={activeExperiment} requestedArtifact={requestedEvidence} onClose={isResearchNotebook ? closeExperimentEvidence : undefined} /> : showIntent ? <IntentInspector intent={activeIntent} model={model} error={intentError} /> : <Inspector nativeEntry={!activeDetail && entryMode === 'native'} modelState={modelLabel(model)} run={activeDetail} task={task} tab={tab} setTab={setTab} busy={mutationsBusy} connected={connection === 'online'} artifact={artifact} artifactLoading={artifactLoading} artifactError={artifactError} loadArtifact={loadArtifact} showReview={showReview}
          onReview={(approved, reviewer, note) => selected && action('review', `${runPath(selected)}/review`, { approved, reviewer, note, interrupt_id: activeDetail?.review?.interrupt_id })}
          onRetry={timeout_seconds => selected && selectedTask && action('retry', `${runPath(selected)}/retry`, { task_id: selectedTask, timeout_seconds, reason: 'User requested runtime retry from workbench' })}
          onCancel={() => selected && task?.job_id && action('cancel', `${runPath(selected)}/cancel-job`, { job_id: task.job_id })} />}</div>
        </div>
        {drawerOpen && <><ResizeHandle label="调整活动抽屉高度" orientation="horizontal" value={drawerHeight} min={110} max={380} onChange={setDrawerHeight} reverse /><ActivityDrawer intent={activeIntent} run={activeDetail} experiment={activeExperiment} task={task} tab={drawerTab} onTab={setDrawerTab} onClose={() => setDrawerOpen(false)} artifact={drawerArtifact} artifactError={drawerError} artifactLoading={drawerLoading} loadArtifact={loadDrawerArtifact} /></>}
        {(activeDetail || showIntent || showExperiment) && <nav className="mobile-view-tabs" aria-label="移动端视图"><button className={mobilePanel === 'canvas' ? 'selected' : ''} onClick={() => setMobilePanel('canvas')}>{showExperiment ? '研究记录' : showIntent ? '请求 / 方案' : '流程 / 结果'}</button><button className={mobilePanel === 'detail' ? 'selected' : ''} onClick={() => { if (isResearchNotebook) openExperimentEvidence(); else { if (showIntent) setIntentEvidenceOpen(true); else setInspectorVisible(true); setMobilePanel('detail'); } }}>{showExperiment ? '证据文件' : showIntent ? '公开轨迹' : '任务详情'}{showReview ? ' · 待审' : ''}</button></nav>}
      </main>
    </div>
    <footer className="workbench-statusbar"><div><span className={`connection ${connection}`}><i />{connection === 'online' ? '服务器已连接' : connection === 'offline' ? '连接中断 · 数据可能过期' : '连接中'}</span><span className="statusbar-divider" /><span>{activeExperiment ? `${(activeExperiment.checks || []).filter(item => item.status === 'PASS').length}/${activeExperiment.checks?.length || 0} 检查 PASS` : activeDetail ? `${completed}/${total} 程序检查` : activeIntent ? intentStatus[activeIntent.status] || activeIntent.status : '工作区就绪'}</span></div><div><button className={drawerOpen ? 'selected' : ''} onClick={() => setDrawerOpen(!drawerOpen)}><Icon name="drawer" size={12} />活动 / 日志{activeIntent?.events?.length ? ` · ${activeIntent.events.length}` : ''}</button>{activeDetail?.tasks?.some(item => item.cpu_ids?.length) ? <span>逻辑 CPU ID {[...new Set(activeDetail.tasks.flatMap(item => item.cpu_ids || []))].join(', ')}</span> : !activeDetail && <span>单任务 · 1 线程</span>}<span>{showExperiment ? '研究记录 · 待物理审阅' : <>BFM · {(activeDetail?.execution_mode || activeIntent?.execution_mode) === 'integration_test' ? '测试审批' : '人工审核'}</>}</span></div></footer>
  </div>;
}
