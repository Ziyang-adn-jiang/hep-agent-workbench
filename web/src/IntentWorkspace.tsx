import { useEffect, useRef } from 'react';
import type { Json } from './api';
import { LaunchComposer, LaunchProgress } from './TaskLaunch';
import type { LaunchEvent } from './launchEvents';

export interface Intent extends Json { intent_id: string; prompt: string; status: string; proposal?: Json | null; events?: LaunchEvent[]; run_id?: string | null; error?: string | null; execution_mode?: string }
export const intentStatus: Record<string, string> = { QUEUED: '等待规划', PLANNING: '正在规划', READY: '方案可执行', NEEDS_CAPABILITY: '需要补充能力', FAILED: '规划失败', INTERRUPTED: '规划已中断', SUBMITTED: '已生成计划' };
export const examplePrompt = '在背景场方法（BFM）下计算稳定、在壳的 e⁻e⁺ → tt̄。先运行 γ/Z Born 和单个裸 QCD 光子顶点验证链，√s = 500 GeV、cos θ = 1/3、mₜ = 172.69 GeV，目标 15 位。保留 Ward 恒等式人工检查；这一步不作为完整两圈振幅。';
export function modelLabel(model: Json | undefined): string {
  if (!model) return '模型状态待返回';
  if (!model.configured) return '模型尚未配置';
  if (model.last_connection_probe?.passed === false) return `模型已配置 · 最近连接失败${String(model.last_connection_probe.error_message || '').includes('429') ? '（429）' : ''}`;
  return `模型已配置 · ${model.model || '未返回名称'}`;
}
function ModelProbe({ model }: { model?: Json }) {
  const probe = model?.last_connection_probe;
  if (!probe) return null;
  return <details className="connection-probe"><summary>最近连接检查 · {probe.passed ? '成功' : '失败'}</summary><p>{probe.model} · {probe.checked_at ? new Date(probe.checked_at).toLocaleString('zh-CN', { hour12: false }) : '时间未记录'}</p>{probe.error_message && <p>{probe.error_message}</p>}<p>这是历史检查记录；页面不会自动重试模型请求。</p></details>;
}
function text(value: any): string { return value == null ? '未提供' : typeof value === 'string' ? value : JSON.stringify(value, null, 2); }
function strings(value: any): string[] { return Array.isArray(value) ? value.map(text) : []; }
function IntentBadge({ status }: { status: string }) { return <span className={`intent-badge status-${status.toLowerCase()}`}><i />{intentStatus[status] || status}</span>; }
function Items({ title, items, className = '' }: { title: string; items: any; className?: string }) { const list = strings(items); return list.length ? <section className={`proposal-section ${className}`}><h3>{title}</h3><ul>{list.map((item, index) => <li key={index}>{item}</li>)}</ul></section> : null; }
const contributions: Record<string, string> = { born_gamma_z: 'γ/Z Born', single_qcd_vertex_benchmark: '单个 QCD 顶点验证链', one_loop_qcd_ew_ordered_interference: '一圈 QCD / EW · 有序 Born 干涉', mixed_qcd_ew_two_loop_virtual: '混合 QCD–EW 两圈虚修正', other: '其他贡献' };
const parameterLabels: Record<string, string> = {
  sqrt_s_GeV: '√s / GeV', cos_theta: 'cos θ', mt_GeV: 'mₜ / GeV', target_digits: '目标位数',
  s_GeV2: 's / GeV²', t_GeV2: 't / GeV²', mb_GeV: 'mᵦ / GeV', mu_GeV: 'μ / GeV',
  mass_scheme: '质量方案', tadpole_scheme: '蝌蚪图方案', gamma5: 'γ₅ 约定',
  normalization: '归一化', coupling_scheme: '耦合约定', finite_scheme: '有限余项',
};
const conventionLabels: Record<string, string> = {
  complex_mass_original_rationals: '复质量方案 · 原始有理输入',
  spin_averaged_fixed_colour_ordered_interference: '初态自旋平均 · 固定外部颜色 · 有序干涉',
  symbolic_EL_GS_hadronic_DeltaAlpha: 'EL、GS 与强子 Δα/α 保留符号输入',
  minimal_poles: '只减 Laurent 极点（minimal poles）',
};
function ProposalParameters({ parameters, profileId }: { parameters: Json; profileId?: string }) {
  const bbbar = profileId?.startsWith('bbbar_bfm_reference_') || 'mb_GeV' in parameters;
  const kinematicKeys = bbbar ? ['s_GeV2', 't_GeV2', 'mb_GeV', 'mu_GeV', 'target_digits'] : ['sqrt_s_GeV', 'cos_theta', 'mt_GeV', 'target_digits'];
  const remainingKeys = Object.keys(parameters).filter(key => !kinematicKeys.includes(key));
  const rows = (keys: string[]) => keys.filter(key => key in parameters).map(key => <div key={key} style={{ display: 'contents' }}><dt>{parameterLabels[key] || key}</dt><dd>{conventionLabels[String(parameters[key])] || text(parameters[key])}</dd></div>);
  return <><dl className="proposal-facts parameter-facts">{rows(kinematicKeys)}</dl>{remainingKeys.length > 0 && <section className="proposal-section"><h3>实际物理约定</h3><dl className="proposal-facts">{rows(remainingKeys)}</dl></section>}</>;
}

export function IntentWorkbench({ intent, loading, busy, connected, model, onCreate, onRetry, onSubmit, onOpenRun, onEdit, draft }: {
  intent: Intent | null; loading: boolean; busy: boolean; connected: boolean; model?: Json; draft: string;
  onCreate: (prompt: string, mode: string) => void; onRetry: () => void; onSubmit: () => void; onOpenRun: (id: string) => void; onEdit: (prompt: string) => void;
}) {
  if (loading && !intent) return <div className="empty-content"><h2>正在读取请求</h2><p>从服务器恢复公开轨迹和方案。</p></div>;
  if (!intent) return <LaunchComposer draft={draft} example={examplePrompt} busy={busy} connected={connected} model={model} onCreate={onCreate} />;
  const proposal = intent.proposal, parameters = proposal?.parameters;
  return <div className="intent-workbench"><div className="intent-heading"><div><span className="eyebrow">REQUEST · {intent.intent_id}</span><h1>{proposal?.process || '物理请求与方案'}</h1></div><IntentBadge status={intent.status} /></div>
    {intent.execution_mode === 'integration_test' && <span className="test-label">自动化验收</span>}
    <section className="request-original"><div className="section-heading"><h2>原始请求</h2><button className="text-button" disabled={busy} onClick={() => onEdit(intent.prompt)}>修改为新请求</button></div><p>{intent.prompt}</p></section>
    <LaunchProgress intent={intent} model={model} />
    {intent.error && <p className="inline-error" role="alert">{text(intent.error)}</p>}
    {['QUEUED', 'PLANNING'].includes(intent.status) && <div className="planning-notice" role="status"><span className="live-indicator" /><div><strong>{intent.status === 'QUEUED' ? '等待模型规划' : '正在核对需求与可用能力'}</strong><p>工作树跟随服务器公开事件；页面关闭后请求仍由后台处理。</p></div></div>}
    {intent.status === 'NEEDS_CAPABILITY' && <div className="capability-notice"><strong>当前能力尚不能覆盖这个请求</strong><p>原始物理范围保持不变。下方列出缺失能力与未决问题，暂不生成缩小范围的计算计划。</p></div>}
    {proposal && <>
      <section className="proposal-card"><div className="section-heading"><h2>PhysicsSpec · 模型提出的规范</h2><span>{proposal.executable && ['READY', 'SUBMITTED'].includes(intent.status) ? '后端已核对可执行性' : '尚不可执行'}</span></div><dl className="proposal-facts"><dt>过程</dt><dd>{text(proposal.process)}</dd><dt>方法</dt><dd>{proposal.framework === 'background_field' ? '背景场方法 · BFM / BGF' : text(proposal.framework)}</dd><dt>模型</dt><dd>{text(proposal.model)}</dd><dt>末态</dt><dd>{strings(proposal.final_state).join('、') || '未提供'}</dd><dt>请求贡献</dt><dd>{contributions[proposal.requested_contribution] || text(proposal.requested_contribution)}</dd><dt>圈数</dt><dd>{text(proposal.loop_order)}</dd></dl><p className="proposal-scope">{text(proposal.scope)}</p>
        {parameters && <ProposalParameters parameters={parameters} profileId={proposal.profile_id} />}
        <Items title="包含的贡献" items={proposal.included_contributions} /><Items title="排除的贡献" items={proposal.excluded_contributions} /><Items title="近似" items={proposal.approximations} /><Items title="明确的假设" items={proposal.assumptions} />
      </section>
      {(proposal.missing_capabilities?.length > 0 || proposal.unresolved_questions?.length > 0) && <section className="proposal-card missing-capabilities"><Items title="待补能力" items={proposal.missing_capabilities} /><Items title="待澄清问题" items={proposal.unresolved_questions} /></section>}
      <section className="proposal-card"><Items title="要求的人工检查" items={proposal.human_checks} /><Items title="所需能力" items={proposal.required_capabilities} />{proposal.rationale && <section className="proposal-section"><h3>公开的方案依据</h3><p>{text(proposal.rationale)}</p></section>}{Array.isArray(proposal.task_plan) && proposal.task_plan.length > 0 && <section className="proposal-section"><h3>提出的执行步骤</h3><ol className="proposed-tasks">{proposal.task_plan.map((step: Json, index: number) => <li key={index}><strong>{step.label || step.stage}</strong><p>{step.purpose}</p></li>)}</ol></section>}</section>
    </>}
    <div className="intent-actions">{intent.status === 'READY' && <><p>生成计算计划后进入原有人工审核门；此操作不批准科学计算。</p><button className="button primary" disabled={busy || !connected || proposal?.executable !== true} onClick={onSubmit}>{busy ? '正在生成…' : '生成计算计划'}<span aria-hidden="true">→</span></button></>}
      {['FAILED', 'INTERRUPTED'].includes(intent.status) && <button className="button secondary" disabled={busy || !connected} onClick={onRetry}>重试规划</button>}
      {intent.run_id && <button className="button primary" disabled={busy} onClick={() => onOpenRun(intent.run_id!)}>查看计算计划 →</button>}
    </div>
  </div>;
}

export function IntentInspector({ intent, model, error }: { intent: Intent | null; model?: Json; error: string }) {
  const scrollRef = useRef<HTMLDivElement>(null), events = intent?.events || [];
  useEffect(() => { const element = scrollRef.current; if (element && element.scrollHeight - element.scrollTop - element.clientHeight < 180) element.scrollTop = element.scrollHeight; }, [events.length]);
  return <aside className="inspector intent-inspector"><header className="inspector-heading"><div><span className="eyebrow">PUBLIC ACTIVITY</span><h2>公开执行轨迹</h2></div><span className="event-count">{events.length}</span></header><div className="intent-model"><strong>{modelLabel(model)}</strong>{model?.configured && <span>{[model.api_mode, model.reasoning_effort && `reasoning effort: ${model.reasoning_effort}`].filter(Boolean).join(' · ')}</span>}<ModelProbe model={model} /><p>记录公开步骤、工具调用状态与结论，不展示模型隐藏思维。</p></div><div className="inspector-scroll event-scroll" ref={scrollRef}>{error && <p className="inline-error" role="alert">{error}</p>}{events.length ? <ol className="public-events">{events.map((event: Json, index: number) => <li key={`${event.seq}-${index}`}><div className="event-meta"><span>{event.type || 'event'}</span><time>{event.at ? new Date(event.at).toLocaleTimeString('zh-CN', { hour12: false }) : ''}</time></div><p>{event.message}</p>{event.details && <details><summary>公开事件详情</summary><pre>{text(event.details)}</pre></details>}</li>)}</ol> : <div className="event-empty"><h3>{intent ? '等待首条公开事件' : '从请求到可检查的计划'}</h3><p>{intent ? '事件来自后端，界面不会补造执行轨迹。' : '提交后，这里会显示读取能力、工具执行状态、范围核对及最终方案。'}</p></div>}</div></aside>;
}
