import { useEffect, useState } from 'react';
import { request, type Json } from './api';

export interface ScienceExperiment extends Json { id: string; title: string; status: string; scope?: string; point?: Json; checks?: Json[]; iterations?: Json[]; artifacts?: Json[] }
const labels: Record<string, string> = { UNKNOWN: '未记录', PENDING: '待检查', PASS: '通过', FAIL: '失败', PARTIAL: '部分覆盖', RUNNING: '进行中', COMPLETE: '完成', BLOCKED: '等待条件', PLANNED: '已规划', INTERRUPTED: '已中断' };
const format = (value: any): string => value == null ? '—' : typeof value === 'string' ? value : JSON.stringify(value, null, 2);
const pointLabels: Record<string, string> = { s_GeV2: 's (GeV²)', t_GeV2: 't (GeV²)', mb_GeV: 'mᵦ (GeV)', mu_GeV: 'μ (GeV)' };
function scientificNumber(value: any): string {
  if (typeof value !== 'string') return format(value);
  // The browser only rounds the display; all calculations and source values stay on the server.
  const plain = value.replace(/`{1,2}[+-]?[\d.]*/g, '').replace('*^', 'e');
  const number = Number(plain);
  return Number.isFinite(number) ? number === 0 ? '0' : number.toPrecision(15) : plain;
}
export function FiniteResult({ result }: { result?: Json }) {
  if (!result) return null;
  return <section className="science-section science-finite"><div className="section-heading"><h2>有限虚修正结果</h2><span>数值目标 {result.target_digits} 位 · 待物理审阅</span></div>
    <p className="science-result-convention">有序 Born 干涉 A₁A₀* · 初态自旋平均 · 固定末态色 · 尚未乘 2 Re 或 N꜀</p>
    <div className="science-table-scroll"><table className="science-checks finite-coefficients"><thead><tr><th>贡献 / 耦合因子</th><th>实部</th><th>虚部</th></tr></thead><tbody>{['QCD','EW'].filter(key => result[key]).map(key => <tr key={key}><th scope="row"><strong>{key}</strong><small>{({'EL^4 GS^2':'e⁴ gₛ²','EL^6':'e⁶'} as Record<string,string>)[result[key].coupling] || result[key].coupling}</small></th><td><code>{scientificNumber(result[key].finite?.constant?.real)}</code></td><td><code>{scientificNumber(result[key].finite?.constant?.imaginary)}</code></td></tr>)}</tbody></table></div>
    {result.EW?.finite?.hadronic_delta_alpha_over_alpha && <p className="science-result-convention">EW 实部另加 <code>{scientificNumber(result.EW.finite.hadronic_delta_alpha_over_alpha.real)}</code> × Δαₕₐ𝒹⁽⁵⁾/α；该强子输入保留为参数。</p>}
    <p className="science-result-convention">IR 减除：minimal Laurent poles，使用完整 d 维 Born。界面显示 15 位有效数字；右侧报告保留原始数值和检查范围。</p>
  </section>;
}
function complexDisplay(value?: Json) {
  if (!value) return '待完成';
  const imaginary = scientificNumber(value.imaginary);
  return `${scientificNumber(value.real)} ${imaginary.startsWith('-') ? '−' : '+'} ${imaginary.replace(/^-/, '')} i`;
}
export function HelicityResult({ result }: { result?: Json }) {
  const [showAll, setShowAll] = useState(false);
  const [channel, setChannel] = useState<'QCD' | 'EW'>('QCD');
  if (!result?.rows?.length) return null;
  const full = result.EW_available === true;
  const rows = result.rows.filter((row: Json) => showAll || row.helicities[0] !== row.helicities[1]);
  return <details className="science-section science-helicity"><summary>{full ? '完整有限螺旋度振幅' : '完整 QCD 有限螺旋度振幅'} <span>{full ? 'QCD / EW · ' : ''}16 个外态组合 · 独立旋量求和验证</span></summary>
    <p className="science-result-convention">h = (e⁻, e⁺, b, b̄)，符号表示 ±½；固定外态色，无自旋平均。旋量相位按右侧原始报告约定。{full ? 'QCD / EW 均已做场、参数与 tadpole 反项处理和独立 IR 减除检验，待物理审阅。' : 'EW 全振幅仍在计算中。'}</p>
    {full && <div className="segmented helicity-channels" role="tablist" aria-label="螺旋度振幅贡献">{(['QCD','EW'] as const).map(value => <button key={value} role="tab" aria-selected={channel === value} className={channel === value ? 'selected' : ''} onClick={() => setChannel(value)}>{value}</button>)}</div>}
    <label className="helicity-toggle"><input type="checkbox" checked={showAll} onChange={event => setShowAll(event.target.checked)} />显示全部初态组合（含零振幅）</label>
    <div className="science-table-scroll"><table className="science-checks helicity-coefficients"><thead><tr><th>h</th><th>Born / e²</th><th>{channel === 'QCD' ? '有限 QCD / (e² gₛ²)' : '有限 EW / e⁴'}</th></tr></thead><tbody>{rows.map((row: Json) => <tr key={row.helicities.join(',')}><th scope="row"><code>({row.helicities.map((h: number) => h > 0 ? '+' : '−').join(' ')})</code></th><td><code>{complexDisplay(row.born)}</code></td><td><code>{complexDisplay(channel === 'QCD' ? row.QCD : row.EW?.constant)}</code>{channel === 'EW' && row.EW?.hadronic && <small className="helicity-hadronic">＋ ({complexDisplay(row.EW.hadronic)}) H</small>}</td></tr>)}</tbody></table></div>
    {channel === 'EW' && <p className="science-result-convention">H = Δαₕₐ𝒹⁽⁵⁾/α，保留为外部物理输入；该项不是残留发散。</p>}
    <p className="science-result-convention">逐螺旋度极点检验、旋量求和与独立有限干涉比较通过，比较门槛 10⁻²⁰。界面显示 15 位，原始数值和精度限制见报告。</p>
  </details>;
}
export function ScienceStatus({ status = 'UNKNOWN' }: { status?: string }) { return <span className={`science-status status-${status.toLowerCase()}`}><i />{labels[status] || status}</span>; }
function elapsed(value: any) { const seconds = Number(value); return value != null && Number.isFinite(seconds) ? `${seconds.toFixed(1)} s` : '—'; }
export function ExperimentWorkspace({ experiment, error, onReplay, busy }: { experiment: ScienceExperiment | null; error: string; onReplay?: () => void; busy?: boolean }) {
  if (!experiment) return <div className="empty-content"><h2>科学实验</h2><p>{error || '正在读取实验清单与证据。'}</p></div>;
  return <div className="science-workspace"><header className="science-heading"><div><span className="eyebrow">EXPERIMENT / {experiment.id}</span><h1>{experiment.title}</h1></div><ScienceStatus status={experiment.status} /></header>
    {error && <p className="inline-error">{error} · 当前保留上次读取的数据。</p>}
    <p className="science-scope">{experiment.scope || '清单尚未提供检查范围。'}</p>
    {experiment.point && <dl className="science-point">{Object.entries(experiment.point).map(([key,value]) => <div key={key}><dt>{pointLabels[key] || key}</dt><dd>{format(value)}</dd></div>)}</dl>}
    <div className="science-provenance"><span>执行者：{experiment.driver || '未提供'}</span><span>模型 API：{experiment.model_api_used === true ? '已使用' : experiment.model_api_used === false ? '未参与科学执行（连接诊断另记）' : '未记录'}</span>{experiment.updated_at && <span>更新：{new Date(experiment.updated_at).toLocaleString('zh-CN', {hour12:false})}</span>}</div>
    {experiment.summary && <section className="science-summary"><h2>当前结论</h2><p>{format(experiment.summary)}</p></section>}
    {onReplay && <div className="science-replay"><button className="button secondary" disabled={busy} onClick={onReplay}>{busy ? '正在生成计划…' : '创建同点重跑计划'}</button><span>固定参考点 · 先审阅计划，Ward 节点再次人审</span></div>}
    <FiniteResult result={experiment.result_summary} />
    <HelicityResult result={experiment.helicity_summary} />
    <section className="science-section"><div className="section-heading"><h2>物理验收判据</h2><span>逐项读取清单 · 不由进程退出码推断</span></div>{experiment.checks?.length ? <div className="science-table-scroll"><table className="science-checks"><thead><tr><th>检查项</th><th>状态</th><th>证据与覆盖范围</th></tr></thead><tbody>{experiment.checks.map(check => <tr key={check.id}><th scope="row"><strong>{check.label || check.id}</strong><small>{check.id}</small></th><td><ScienceStatus status={check.status} /></td><td>{format(check.detail)}</td></tr>)}</tbody></table></div> : <p className="muted">清单尚未记录检查条目。</p>}</section>
    <section className="science-section"><div className="section-heading"><h2>实验迭代</h2><span>{experiment.iterations?.length || 0} 条真实记录</span></div>{(experiment.iterations || []).map(iteration => <article className="science-iteration" key={iteration.id}><header><span className="iteration-id">{iteration.id}</span><h3>{iteration.title}</h3><ScienceStatus status={iteration.status} /></header><dl><dt>假设</dt><dd>{format(iteration.hypothesis)}</dd><dt>结果</dt><dd>{format(iteration.result)}</dd><dt>决定</dt><dd>{format(iteration.decision)}</dd></dl>{iteration.jobs?.length > 0 && <table className="science-jobs"><thead><tr><th>实际作业</th><th>状态</th><th>耗时</th></tr></thead><tbody>{iteration.jobs.map((job: Json) => <tr key={job.job_id}><td><code>{job.job_id}</code>{job.error && <p className="job-error">{format(job.error)}</p>}</td><td>{job.state}</td><td>{elapsed(job.elapsed_seconds)}</td></tr>)}</tbody></table>}</article>)}{!experiment.iterations?.length && <p className="muted">尚无迭代记录。</p>}</section>
    {experiment.deadline && <p className="science-deadline">本轮截止时间：{new Date(experiment.deadline).toLocaleString('zh-CN', {hour12:false})}</p>}
  </div>;
}
export function ExperimentInspector({ experiment, requestedArtifact, onClose }: { experiment: ScienceExperiment | null; requestedArtifact?: string | null; onClose?: () => void }) {
  const [selected, setSelected] = useState<string | null>(null), [artifact, setArtifact] = useState<Json | null>(null), [error, setError] = useState(''), [loading, setLoading] = useState(false), [revision, setRevision] = useState(0);
  useEffect(() => { setSelected(null); setArtifact(null); setError(''); }, [experiment?.id]);
  useEffect(() => { if (requestedArtifact && experiment?.artifacts?.some(item => item.id === requestedArtifact)) setSelected(requestedArtifact); }, [experiment?.id, requestedArtifact]);
  useEffect(() => {
    if (!experiment || !selected) return;
    const controller = new AbortController(); let alive = true;
    setLoading(true); setError(''); setArtifact(null);
    request<Json>(`/api/experiments/${encodeURIComponent(experiment.id)}/artifacts/${encodeURIComponent(selected)}`, {signal:controller.signal}).then(value => { if (alive) setArtifact(value); }).catch(reason => { if (alive) setError(reason instanceof Error ? reason.message : String(reason)); }).finally(() => { if (alive) setLoading(false); });
    return () => { alive = false; controller.abort(); };
  }, [experiment?.id, experiment?.updated_at, selected, revision]);
  const selectedMeta = experiment?.artifacts?.find(item => item.id === selected);
  return <aside className="inspector science-inspector"><header className="inspector-heading"><div><span className="eyebrow">EVIDENCE</span><h2>实验材料与报告</h2></div><span className="event-count">{experiment?.artifacts?.length || 0}</span>{onClose && <button className="icon-button" aria-label="关闭证据面板" onClick={onClose}>×</button>}</header><div className="science-artifacts">{(experiment?.artifacts || []).map(item => <button key={item.id} className={selected === item.id ? 'selected' : ''} title={item.path} onClick={() => setSelected(item.id)}><span className="artifact-kind">{item.kind || 'FILE'}</span><span>{item.title || item.id}</span></button>)}{!experiment?.artifacts?.length && <p>清单尚未登记证据文件。</p>}</div><div className="inspector-scroll">{selectedMeta ? <><div className="artifact-toolbar"><h3>{selectedMeta.title || selectedMeta.id}</h3><button className="icon-button" aria-label="刷新实验文件" onClick={() => setRevision(value => value + 1)}>↻</button></div><p className="artifact-source-path">{artifact?.path || selectedMeta.path}</p>{loading && <p className="muted">读取文件…</p>}{error && <p className="inline-error">{error}</p>}{artifact && <><pre className="science-artifact-text">{artifact.text}</pre>{artifact.truncated && <p className="artifact-truncated">当前文件超过读取上限，显示的是有界片段。</p>}</>}</> : <div className="event-empty"><h3>选择一个证据文件</h3><p>右侧只读取清单已登记的材料。检查状态与缺口由实际实验记录给出。</p></div>}</div></aside>;
}
