import { useEffect, useMemo, useRef, useState, type CSSProperties, type ReactNode } from 'react';
import type { Json } from './api';
import { createLightLayer, type LightLayer } from './vendor/lancer-light-ui';
import { currentAttemptEvents, eventKey, eventStage, eventText, launchStages, newEventKeys, previewEvents, stageStates, type EventCursor, type LaunchEvent, type LaunchRecord, type LaunchStage } from './launchEvents';
import './vendor/lancer-light-ui/running-border.css';

const border = <svg className="light-running-border" aria-hidden="true"><rect x="1" y="1" width="calc(100% - 2px)" height="calc(100% - 2px)" rx="13" pathLength="100" /></svg>;
const styleColor = (color: string) => ({ '--light-color': color }) as CSSProperties;
const stageDescriptions: Record<LaunchStage, string> = {
  request: '记录要研究的物理过程、贡献阶数、运动学点和精度目标。',
  planner: '模型解释请求，调用规划工具，形成可供审阅的计算方案。',
  capabilities: '读取服务器已注册的计算链和物理约定，核对哪些步骤能够执行。',
  spec: '保存 PhysicsSpec：过程、参数、贡献范围、所需能力和人工检查节点。',
  review: '计算计划生成后，由实际审核人决定是否执行；Ward 和最终结果另有审阅节点。',
};
function ModelChip({ model }: { model?: Json }) {
  return <div className="launch-model-chip"><span aria-hidden="true">✳</span><strong>{model?.model || '研究规划器'}</strong><span>{model?.reasoning_effort || '模型待配置'}</span></div>;
}

function LaunchBoard({ record, model, preview = false, paused, onPause, children }: {
  record?: LaunchRecord | null; model?: Json; preview?: boolean; paused: boolean; onPause: () => void; children?: ReactNode;
}) {
  const root = useRef<HTMLDivElement>(null), layer = useRef<LightLayer | null>(null);
  const cursor = useRef<EventCursor | null>(null), feed = useRef<HTMLDivElement>(null);
  const [selection, setSelection] = useState<LaunchStage | null>(null);
  const events = useMemo(() => record ? currentAttemptEvents(record) : [], [record]);
  const keys = events.map(eventKey), signature = keys.join('|'), recordId = record?.intent_id || 'draft';
  const states = stageStates(record);
  useEffect(() => {
    if (!root.current) return;
    const mounted = createLightLayer(root.current); layer.current = mounted;
    setSelection(null);
    if (feed.current) feed.current.scrollTop = feed.current.scrollHeight;
    return () => { mounted.destroy(); layer.current = null; };
  }, [recordId]);
  useEffect(() => { if (paused) layer.current?.pause(); else layer.current?.resume(); }, [paused, recordId]);
  useEffect(() => {
    const fresh = newEventKeys(cursor.current, recordId, keys);
    cursor.current = { recordId, keys };
    if (!fresh.length || !root.current || !layer.current) return;
    const panel = root.current;
    // A reconnect can deliver a large batch. Show its newest visible events.
    for (const key of fresh.slice(-4)) {
      const index = keys.indexOf(key), event = events[index], stage = eventStage(event);
      const node = launchStages.find(s => s.id === stage)!;
      layer.current.emit({ id: `${recordId}:${key}`, source: () => panel.querySelector(`[data-launch-event="${index}"]`), target: () => panel.querySelector(`[data-launch-stage="${stage}"]`), color: node.color, duration: 1450, seed: (index % 7) / 7 });
    }
    if (feed.current && feed.current.scrollHeight - feed.current.scrollTop - feed.current.clientHeight < 180) feed.current.scrollTop = feed.current.scrollHeight;
  }, [recordId, signature]);
  const selected = launchStages.find(s => s.id === selection);
  const latest = selected ? events.filter(e => eventStage(e) === selected.id).at(-1) : null;
  return <div ref={root} className={`launch-board ${paused ? 'light-motion-paused' : ''} ${preview ? 'is-preview' : ''}`}>
    <section className="launch-conversation">
      {children || <><header className="launch-pane-heading"><div><span className="launch-kicker">{preview ? 'INTERACTION PREVIEW' : 'PUBLIC ACTIVITY'}</span><h2>{preview ? '一次任务怎样展开' : '规划进展'}</h2></div><span>{preview ? '前端预览' : `${events.length} 条公开事件`}</span></header>
        <div className="launch-feed" ref={feed} aria-label={preview ? '动效示例事件' : '实际规划事件'}>
          {!events.length && <div className="launch-feed-empty"><span>↗</span><p>{preview ? '准备展示启动路径…' : '等待服务器返回公开事件…'}</p></div>}
          {events.map((event, index) => {
            const node = launchStages.find(s => s.id === eventStage(event))!;
            const active = index === events.length - 1 && states[node.id] === 'running';
            return <article key={keys[index]} data-launch-event={index} className={`launch-message ${active ? 'is-active' : ''}`} style={styleColor(node.color)}>
              <div><span className="launch-message-dot" /><strong>{node.title}</strong><time>{preview ? `示例 ${String(index + 1).padStart(2, '0')}` : event.at ? new Date(event.at).toLocaleTimeString('zh-CN', { hour12: false }) : ''}</time></div>
              <p>{preview ? event.message : eventText(event)}</p>{event.details?.tool && <code>{event.details.tool}</code>}{active && border}
            </article>;
          })}
        </div>
        <footer className="launch-feed-footer"><span className="launch-live-dot" />{preview ? '预览不会调用模型或提交计算' : '来自服务器记录 · 可关闭页面后重接'}</footer>
      </>}
    </section>
    <section className="launch-tree-pane" aria-label="任务启动工作树"><header className="launch-pane-heading"><div><span className="launch-kicker">TASK TREE</span><h2>任务工作树</h2></div><button type="button" className="launch-motion" onClick={onPause} aria-pressed={paused}>{paused ? '▷ 继续动效' : 'Ⅱ 暂停动效'}</button></header>
      <div className="launch-tree-caption"><span>{preview ? '示例路径 · 非真实执行' : record ? '实际规划环节' : '启动路径 · 尚未提交'}</span><span>点击节点查看</span></div>
      <div className="launch-tree">
        <svg className="launch-tree-edges" viewBox="0 0 400 400" preserveAspectRatio="none" aria-hidden="true">
          <path d="M200 36 L200 128" className={states.planner !== 'waiting' ? 'visited' : ''} />
          <path d="M200 128 C200 190 96 184 96 244" className={states.capabilities !== 'waiting' ? 'visited violet' : ''} />
          <path d="M200 128 C200 190 304 184 304 244" className={states.spec !== 'waiting' ? 'visited green' : ''} />
          <path d="M304 244 C304 310 200 290 200 352" className={states.review !== 'waiting' ? 'visited amber' : ''} />
        </svg>
        {launchStages.map(node => <button type="button" key={node.id} data-launch-stage={node.id} data-state={states[node.id]} className={`launch-node node-${node.id} ${selection === node.id ? 'is-selected' : ''}`} style={{ ...styleColor(node.color), left: `${node.x}%`, top: `${node.y}%` }} onClick={() => setSelection(selection === node.id ? null : node.id)} aria-pressed={selection === node.id} aria-label={`${node.title}：${states[node.id] === 'running' ? '进行中' : states[node.id] === 'done' ? '已记录' : states[node.id] === 'attention' ? '待处理' : '待开始'}`}>
          <span className="launch-node-icon">{node.glyph}</span><strong>{node.title}</strong><small>{node.detail}</small><span className="launch-node-state">{states[node.id] === 'done' ? '✓' : states[node.id] === 'attention' ? '◈' : '○'}</span>{states[node.id] === 'running' && border}
        </button>)}
      </div>
      {selected ? <div className="launch-node-detail" style={styleColor(selected.color)}><div><strong>{selected.title}</strong><button type="button" onClick={() => setSelection(null)} aria-label="关闭节点说明">×</button></div><p>{stageDescriptions[selected.id]}</p>{latest && <p className="launch-node-event">{preview ? '示例：' : '最近事件：'}{preview ? latest.message : eventText(latest)}</p>}</div> : <div className="launch-tree-note"><span>○ 待开始</span><span>◌ 进行中</span><span>✓ 已记录</span><span>◈ 待处理 / 人审</span></div>}
      <div className="launch-next"><span>计划审阅后</span><p>按方案进入图生成、积分约化、数值计算与物理检查。</p><div><code>ABISS</code><i>→</i><code>Kira</code><i>→</i><code>AMFlow</code><i>→</i><code>Ward / UV / IR</code></div></div>
    </section>
  </div>;
}

const bbbarExample = '在标准模型背景场方法 BFM 下，使用原生 ABISS 一圈装配算例（原团队系数与自能直接读入）：e⁻e⁺ → bb̄，s = 6561 GeV²，t = −956 GeV²，m_b = 4.18 GeV，μ = 1 GeV，目标 15 位。计算一圈 QCD / EW 有序 Born 干涉，包含对应反项、Ward 和 UV / IR 检查。先列明固定约定和可执行范围，生成计划后等待人工审阅。';

export function LaunchComposer({ draft, example, busy, connected, model, onCreate }: { draft: string; example: string; busy: boolean; connected: boolean; model?: Json; onCreate: (prompt: string, mode: string) => void }) {
  const [prompt, setPrompt] = useState(draft), [mode, setMode] = useState('research');
  const [preview, setPreview] = useState(false), [tick, setTick] = useState(0), [session, setSession] = useState(0), [paused, setPaused] = useState(false);
  useEffect(() => { setPrompt(draft); }, [draft]);
  useEffect(() => {
    if (!preview || paused || tick >= previewEvents.length) return;
    const timer = setTimeout(() => setTick(n => n + 1), tick === 0 ? 250 : 1800);
    return () => clearTimeout(timer);
  }, [preview, paused, tick]);
  const previewRecord: LaunchRecord | null = preview ? { intent_id: `preview-${session}`, status: tick === previewEvents.length ? 'SUBMITTED' : 'PLANNING', events: previewEvents.slice(0, tick) } : null;
  const canSubmit = !busy && connected && Boolean(prompt.trim()) && Boolean(model?.configured) && model?.web_planning_enabled !== false;
  function startPreview() { setTick(0); setSession(n => n + 1); setPaused(false); setPreview(true); }
  const status = !connected ? '服务器连接中断' : !model?.configured ? '模型待配置' : model?.web_planning_enabled === false ? '在线规划尚未启用' : model.last_connection_probe?.passed === false ? '模型已配置 · 最近连接检查失败' : '模型已配置';
  return <div className="launch-studio">
    <header className="launch-hero"><div><span className="launch-kicker">A NEW INVESTIGATION</span><h1>从一个物理问题开始<span>。</span></h1><p>定义你想计算什么，观察方案如何一步步形成。</p></div><ModelChip model={model} /></header>
    <div className="launch-section-bar"><div><span className="launch-section-index">01</span><strong>{preview ? '启动交互预览' : '描述研究任务'}</strong></div><div>{preview && <span className="launch-preview-label">纯前端 · 无计算</span>}<button type="button" className="launch-preview-button" onClick={preview ? () => { setPreview(false); setPaused(false); } : startPreview}>{preview ? '← 返回编辑' : '▷ 预览启动动效'}</button>{preview && <button type="button" className="launch-motion" onClick={startPreview}>重播</button>}</div></div>
    <LaunchBoard record={previewRecord} model={model} preview={preview} paused={paused} onPause={() => setPaused(!paused)}>
      {!preview && <form className="launch-composer" onSubmit={event => { event.preventDefault(); if (canSubmit) onCreate(prompt.trim(), mode); }}>
        <label htmlFor="physics-request" className="launch-composer-label"><span>你的研究请求</span><span>REQUEST</span></label>
        <textarea id="physics-request" value={prompt} onChange={event => setPrompt(event.target.value)} maxLength={12000} required placeholder={'例如：在背景场方法下计算 e⁻e⁺ → bb̄ 的一圈虚修正…\n\n给定运动学点与精度，包含反项，并在 Ward 检查后等待我审阅。'} />
        <div className="launch-prompt-guide"><span>过程与阶数</span><span>运动学参数</span><span>物理约定</span><span>精度与检查</span><small>{prompt.length} / 12000</small></div>
        <div className="launch-examples"><span>从已有算例开始</span><button type="button" onClick={() => setPrompt(bbbarExample)}>bb̄ · 原生 ABISS 一圈 <span>↗</span></button><button type="button" onClick={() => setPrompt(example)}>tt̄ · Born + 单顶点验证 <span>↗</span></button></div>
        <div className="launch-composer-bottom"><details className="launch-mode-select"><summary>{mode === 'research' ? '研究运行 · 人工审阅' : '自动化链路验收'}</summary><label>运行用途<select value={mode} onChange={e => setMode(e.target.value)}><option value="research">研究运行 · 真实人工审核</option><option value="integration_test">自动化链路验收 · 明确标记</option></select></label>{mode === 'integration_test' && <p>保留验收标签；不代表人工批准物理结论。</p>}</details><button className="launch-submit" type="submit" disabled={!canSubmit}>{busy ? '正在提交…' : '开始规划'}<span aria-hidden="true">↗</span></button></div>
        <div className="launch-connection"><span className={connected && model?.configured ? 'configured' : ''} />{status}<span className="launch-connection-note">生成计划后，由你审阅</span></div>
      </form>}
    </LaunchBoard>
    <footer className="launch-bottom-note"><span>一个任务，保留完整研究轨迹。</span><span>请求 → 方案 → 人工审阅 → 计算与验证</span></footer>
  </div>;
}

export function LaunchProgress({ intent, model }: { intent: LaunchRecord; model?: Json }) {
  const [paused, setPaused] = useState(false);
  return <div className="launch-progress"><LaunchBoard record={intent} model={model} paused={paused} onPause={() => setPaused(!paused)} /><p className="launch-progress-note">动效只跟随新增公开事件；暂停动效不暂停服务器任务。分支表示规划工具，不表示多个 agent 正在并行运行。</p></div>;
}
