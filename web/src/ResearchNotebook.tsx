import { useEffect, useRef, useState } from 'react';
import { FiniteResult, HelicityResult, ScienceStatus, type ScienceExperiment } from './ExperimentWorkspace';
import { FeynmanDiagram } from './FeynmanDiagram';
import { validationNotes, type EvidenceRef } from './bbbarResearch';
import { GraphExplorer, type RunDossier } from './RunDossier';
import { MathFormula } from './NotebookMath';
import { RunScope, ExecutedSteps, PhysicsDerivations, FiniteComparison, RunRecordAppendix } from './PhysicsNotes';

const sections = [{ id:'question', label:'物理设定' }, { id:'contributions', label:'图与贡献' }, { id:'calculation', label:'振幅构造' }, { id:'validation', label:'恒等式与极点' }, { id:'result', label:'有限结果' }];

export function ResearchNotebook({ experiment, error, onEvidence, onOpenCalculation, onReplay, busy }: {
  experiment: ScienceExperiment; error: string; onEvidence: (id?: string) => void;
  onOpenCalculation?: () => void; onReplay: () => void; busy: boolean;
}) {
  const [dossier, setDossier] = useState<RunDossier|null>(null);
  const [dossierError, setDossierError] = useState('');
  useEffect(() => {
    const controller = new AbortController();
    fetch('/notebooks/bbbar-v4.json', {signal:controller.signal}).then(async response => {
      if (!response.ok) throw new Error(`材料读取失败：${response.status}`);
      return response.json();
    }).then(setDossier).catch(reason => { if (!controller.signal.aborted) setDossierError(String(reason)); });
    return () => controller.abort();
  }, []);
  const [section, setSection] = useState('question');
  const container = useRef<HTMLDivElement>(null);
  const anchors = useRef<Record<string, HTMLElement | null>>({});
  const point = experiment.point || {};
  const checked = (id: string) => experiment.checks?.find(item => item.id === id);
  function jump(id: string) {
    setSection(id);
    const scroller = container.current, anchor = anchors.current[id];
    if (!scroller || !anchor) return;
    const outlineHeight = scroller.querySelector('nav')?.getBoundingClientRect().height || 48;
    const top = scroller.scrollTop + anchor.getBoundingClientRect().top - scroller.getBoundingClientRect().top - outlineHeight - 12;
    scroller.scrollTo({ top, behavior: 'instant' });
  }
  function followScroll() {
    const top = container.current?.getBoundingClientRect().top || 0;
    const current = sections.filter(item => (anchors.current[item.id]?.getBoundingClientRect().top ?? Infinity) - top < 135).at(-1);
    if (current) setSection(current.id);
  }
  function Evidence({ items }: { items: EvidenceRef[] }) {
    return <div className="note-evidence-links">{items.map(item => {
      const available = experiment.artifacts?.some(artifact => artifact.id === item.id);
      return <button key={item.id} type="button" disabled={!available} onClick={() => onEvidence(item.id)} title={available ? '打开对应的原始报告' : '这份证据尚未登记'}>{item.label}<span aria-hidden="true">↗</span></button>;
    })}</div>;
  }
  return <div className="research-notebook" ref={container} onScroll={followScroll}>
    <nav className="notebook-outline" aria-label="研究记录章节">{sections.map((item, index) => <button key={item.id} className={section === item.id ? 'selected' : ''} aria-current={section === item.id ? 'location' : undefined} onClick={() => jump(item.id)}><span>{String(index + 1).padStart(2, '0')}</span>{item.label}</button>)}</nav>
    <article className="notebook-paper">
      <header className="notebook-header"><div className="notebook-byline"><span>研究笔记 · 一圈虚修正</span><span className="notebook-review-state">待物理审阅</span></div>
        <div className="notebook-hero"><div><h1>e⁻e⁺ <span>→</span> bb̄</h1><p className="notebook-deck">在背景场方法下，构造一圈有限振幅。</p><p className="notebook-intro">从物理设定和实际费曼图出发，说明主积分约化、反项构造与红外减除，并给出各项检验的依据和结果。</p></div><figure><FeynmanDiagram kind="born" /><figcaption>树级 γ / Z 交换 · 拓扑示意</figcaption></figure></div>

      </header>
      {error && <p className="inline-error" role="alert">{error}；当前保留上次读取的研究记录。</p>}

      <section className="notebook-section" ref={node => { anchors.current.question = node; }}>
        <div className="note-section-heading"><span>01</span><h2>过程、输入与计算范围</h2></div>
        <dl className="notebook-kinematics"><div><dt>s</dt><dd>{point.s_GeV2 ?? '—'} <small>GeV²</small></dd></div><div><dt>t</dt><dd>{point.t_GeV2 ?? '—'} <small>GeV²</small></dd></div><div><dt>m<sub>b</sub></dt><dd>{point.mb_GeV ?? '—'} <small>GeV</small></dd></div><div><dt>μ</dt><dd>{point.mu_GeV ?? '—'} <small>GeV</small></dd></div></dl>
        {dossier ? <RunScope data={dossier} onEvidence={onEvidence}/> : <p role="status">{dossierError || "正在读取物理设定…"}</p>}
      </section>

      <section className="notebook-section" ref={node => { anchors.current.contributions = node; }}>
        <div className="note-section-heading"><span>02</span><h2>从实际图到物理贡献</h2></div>
        {dossier ? <GraphExplorer data={dossier} onEvidence={onEvidence}/> : <p>{dossierError || "正在读取实际图集…"}</p>}
      </section>

      <section className="notebook-section" ref={node => { anchors.current.calculation = node; }}>
        <div className="note-section-heading"><span>03</span><h2>振幅怎样一步步构造？</h2></div>
        {dossier ? <ExecutedSteps data={dossier} onEvidence={onEvidence}/> : <p>{dossierError || "正在读取执行代码…"}</p>}
      </section>

      <section className="notebook-section" ref={node => { anchors.current.validation = node; }}>
        <div className="note-section-heading"><span>04</span><h2>恒等式、极点与独立验证</h2></div>
        {dossier ? <PhysicsDerivations data={dossier} onEvidence={onEvidence}/> : <p>{dossierError || "正在读取公式与检查笔记…"}</p>}
        <details className="note-details validation-records">        <summary>展开全部检验记录与适用范围</summary>
        <div className="validation-story">{validationNotes.map(item => <details key={item.id} className="validation-note"><summary><div><h3>{item.title}</h3><p>{item.question}</p></div><span className={checked(item.id)?.status === 'PASS' ? 'note-check-pass' : 'note-check-pending'}>{checked(item.id)?.status === 'PASS' ? '记录通过' : checked(item.id)?.status === 'FAIL' ? '需处理' : '待确认'}</span></summary><div className="validation-body"><p>{item.text}</p><p className="note-scope"><strong>适用范围</strong>{item.limit}</p><Evidence items={item.evidence} /><details className="note-source-detail"><summary>查看清单中的检查记录</summary><p>{checked(item.id)?.detail || '尚未登记。'}</p></details></div></details>)}</div></details>
      </section>

      <section className="notebook-section" ref={node => { anchors.current.result = node; }}>
        <div className="note-section-heading"><span>05</span><h2>参考点的有限振幅</h2></div>
        <p>对每个外态螺旋度组合 h，有限振幅按下面的耦合结构保存。B<sub>h</sub> 是 Born 系数，Q<sub>h</sub> 与 E<sub>h</sub> 分别给出 QCD 和电弱有限修正；E<sub>H,h</sub> 保留强子真空极化输入的依赖。</p>
        <MathFormula tex={String.raw`\mathcal M_h^{\mathrm{hard}}=e^2B_h+e^2g_s^2Q_h+e^4(E_h+H E_{H,h}),\qquad H=\Delta\alpha_{\mathrm{had}}^{(5)}/\alpha`}/>
        <p>下面先展示用于独立交叉检查的有序 Born 干涉；逐外态的完整振幅可在表格下方展开。耦合因子已提出，数值读取当前保存的计算结果。</p>
        <FiniteResult result={experiment.result_summary} />
        <HelicityResult result={experiment.helicity_summary} />
        <FiniteComparison onEvidence={onEvidence} />
        <Evidence items={[{id:'finite-amplitudes',label:'完整振幅数据'},{id:'ew-helicity',label:'有限干涉比较报告'}]} />
        <p className="note-scope">使用这些系数时须统一耦合、颜色和有限减除约定。可观测截面还需要实辐射与相应初态处理；最终物理审阅尚待完成。</p>
        {onOpenCalculation && <button className="note-action" onClick={onOpenCalculation}>查看计算记录 ↗</button>}
      </section>

      <footer className="notebook-sources">{dossier && <RunRecordAppendix data={dossier} onEvidence={onEvidence} />}<details className="note-details"><summary>来源、执行记录与复现</summary><div className="note-details-body"><p>本页说明由 Codex 根据已保存的计算与检查报告整理；数值及检查状态读取服务器记录。原始研究清单更新于 {experiment.updated_at ? new Date(experiment.updated_at).toLocaleString('zh-CN', {hour12:false}) : '未记录时间'}。</p><p>本轮由 {experiment.driver || '记录中的执行者'} 组织。{experiment.model_api_used === false ? '服务器配置的模型 API 未承担本轮科学执行，连接诊断另行保存。' : '模型使用情况以执行记录为准。'}最终人工科学审阅尚未登记。</p><Evidence items={[{id:'recipe-v4',label:'重算与续算说明'},{id:'v4-report',label:'计算报告'},{id:'model-connection',label:'模型连接记录'}]} /><div className="note-reproduce"><button type="button" className="note-action" onClick={() => onEvidence()}>浏览全部证据</button><button type="button" className="note-action" onClick={onReplay} disabled={busy}>{busy ? '正在创建…' : '在此点创建重算计划'}</button></div><p className="note-caption">重算使用已有 v4 计算流程；创建后先审阅计划，Ward 节点再次停等。</p></div></details>
        <details className="note-details note-iteration-archive"><summary>实验迭代存档 · {experiment.iterations?.length || 0} 条记录</summary><div className="note-details-body">{(experiment.iterations || []).map(item => <details key={item.id}><summary>{item.title} <ScienceStatus status={item.status} /></summary><dl><dt>假设</dt><dd>{item.hypothesis}</dd><dt>结果</dt><dd>{item.result}</dd><dt>决定</dt><dd>{item.decision}</dd></dl>{(item.jobs || []).map((job: any) => <p className="note-caption" key={job.job_id}>{job.job_id} · {job.state}{job.elapsed_seconds != null ? ` · ${Number(job.elapsed_seconds).toFixed(1)} s` : ''}</p>)}</details>)}</div></details>
      </footer>
    </article>
  </div>;
}
