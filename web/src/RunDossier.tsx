import { useState } from 'react';
import { MathFormula, SourceCode } from './NotebookMath';
import { denominatorTex } from './physicsCode';

export interface Snippet { id:string; path:string; first:number; last:number; title:string; code:string; language:string; explanation:string; inputs:string; outputs:string }
export interface Graph { number:number; topology:number; generic:number; particle:number; graph_id:string; sector:string; edges:{kind:string; a:number; b:number; field:number; particle:string}[]; denominators:{momentum:string;mass:string}[]; expression:string; source_line:number }
export interface RunDossier { run_id:string; server_root:string; status:string; scientific_acceptance:boolean; source_note:string; input:Record<string,unknown>; tasks:any[]; phases:any[]; graph_source:string; field_source:string; graphs:Graph[]; snippets:Snippet[] }
type Evidence = (id:string) => void;

const sectorInfo:Record<string,{title:string;note:string}>={
  bottom_vertex:{title:'底夸克顶点',note:'这组图修正末态底夸克流，与初态电子流经 γ/Z 背景传播子相连。保留手征及标量/Pauli 结构，再加入底夸克场反项。'},
  electron_vertex:{title:'电子顶点',note:'这组图修正无质量初态电子流。标量积分与内部 W/ν 等贡献保持一致，电子端 Ward 检查使用相应离壳对象。'},
  boxes:{title:'盒图',note:'这些四点图同时连接初态和末态，保留 t/u 角度依赖与额外旋量结构。本轮九张盒图在 s+t+u=2mᵦ² 后 UV 残数为零。'},
  neutral_selfenergy:{title:'中性自能',note:'γγ、γZ、ZZ 及相关中性结构进入传播子修正。泡图和四点顶点的圈图均保留；它们与参数反项共同进入 UV 检查。'},
  tadpole:{title:'一点函数插入',note:'56 张原始插入由 32 张 Higgs、8 张 χ 与 16 张 Z 插入构成。两类 Higgs 附着各 16 图，还需补闭合电子 Higgs 环再加完整 17 图反项；其余 24 图约化后为零。'}
};
function fieldLabel(raw:string){
  const m=raw.match(/(-?)([FVSU]+)\[(\d+)(?:,\s*\{(\d+))?/);if(!m)return raw;
  const [,sign,type,n,g]=m;const num=+n;const gen=+(g||'1');
  if(type==='F'){const names:Record<number,string[]>={1:['νₑ','νμ','ντ'],2:['e','μ','τ'],3:['u','c','t'],4:['d','s','b']};return (names[num]?.[gen-1]||raw)+(sign?'̄':'');}
  if(type==='V')return ({1:'γ',2:'Z',3:'W',10:'γ̂',20:'Ẑ',30:'Ŵ',5:'g'} as Record<number,string>)[num]+(num%10===3?(sign?'⁻':'⁺'):'');
  if(type==='S')return ({1:'H',2:'χ',3:'φ',10:'Ĥ',20:'χ̂',30:'φ̂'} as Record<number,string>)[num]+(num%10===3?(sign?'⁻':'⁺'):'');
  return `u${n}${sign?'̄':''}`;
}
function massLabel(raw:string,graph:Graph){
  const m=raw.match(/([FVSU]+)\[(\d+)(?:,\s*\{(\d+))?/);if(!m)return '见原式';const [,t,n,g]=m;const k=+n;
  if(t==='F'&&k===2&&+(g||'1')===1&&!graph.expression.includes('MatrixTrace'))return '0（开电子线）';
  if(t==='F')return ({1:['0','0','0'],2:['mₑ','mμ','mτ'],3:['0','0','mₜ'],4:['0','0','mᵦ']} as Record<number,string[]>)[k]?.[+(g||'1')-1]||'见原式';
  if(t==='V')return k===1||k===10?'0':k===2||k===20?'mZ':'mW';
  if(t==='S')return k===1||k===10?'mH':k===2||k===20?'mZ':'mW';
  return k===1?'0':k===2?'mZ':'mW';
}
function ActualGraph({graph}:{graph:Graph}){
  const pos:Record<number,[number,number]>={1:[38,55],2:[38,215],3:[562,55],4:[562,215]};
  const layouts:Record<number,Record<number,[number,number]>>={1:{5:[155,135],6:[430,75],7:[430,195],8:[315,135]},2:{5:[170,75],6:[170,195],7:[445,135],8:[285,135]},3:{5:[180,75],6:[180,195],7:[420,75],8:[420,195]},4:{5:[180,75],6:[180,195],7:[420,75],8:[420,195]},5:{5:[145,135],6:[455,135],7:[300,135]},6:{5:[140,170],6:[460,170],7:[300,170],8:[300,95]},7:{5:[130,135],6:[470,135],7:[240,135],8:[360,135]}};
  Object.assign(pos,layouts[graph.topology]);
  return <svg className="actual-feynman" viewBox="0 0 600 275" role="img" aria-label={`实际 EW 图 ${graph.number}，${sectorInfo[graph.sector].title}`}><title>{graph.graph_id}</title>{graph.edges.map(edge=>{
    const a=pos[edge.a],b=pos[edge.b];const pair=graph.edges.filter(e=>e.a===edge.a&&e.b===edge.b);const curvature=pair.length===2?(pair[0].field===edge.field?-48:48):0;
    const self=edge.a===edge.b;const wave=/^-?V\[/.test(edge.particle);const scalar=/^-?S\[/.test(edge.particle);const ghost=/^-?U\[/.test(edge.particle);
    const dx=b[0]-a[0],dy=b[1]-a[1],len=Math.hypot(dx,dy)||1;
    const normal=[-dy/len,dx/len];const points=Array.from({length:101},(_,i)=>{
      const t=i/100;const wiggle=wave?3*Math.sin(t*Math.PI*2*(self?14:Math.max(5,Math.round(len/12)))):0;
      if(self){const angle=Math.PI/2+t*2*Math.PI;return [a[0]+(34+wiggle)*Math.cos(angle),a[1]-34+(34+wiggle)*Math.sin(angle)];}
      return [a[0]+t*dx+normal[0]*(4*t*(1-t)*curvature+wiggle),a[1]+t*dy+normal[1]*(4*t*(1-t)*curvature+wiggle)];
    });const midpoint=self?[a[0]+51,a[1]-36]:[(a[0]+b[0])/2+normal[0]*(curvature-12),(a[1]+b[1])/2+normal[1]*(curvature-12)];
    const external=edge.field<=4;
    return <g key={edge.field}><path d={points.map((p,i)=>`${i?'L':'M'}${p[0].toFixed(1)},${p[1].toFixed(1)}`).join(' ')} fill="none" stroke={wave?'var(--primary)':'currentColor'} strokeWidth="1.7" strokeDasharray={scalar?'6 4':ghost?'2 4':undefined}/><text x={midpoint[0]} y={midpoint[1]} textAnchor="middle">{external?(['e⁻ · p₁','e⁺ · p₂','b · p₃','b̄ · p₄'][edge.field-1]):`${fieldLabel(edge.particle)} · ${edge.field}`}</text></g>;
  })}{Object.entries(pos).filter(([id])=>+id>4).map(([id,p])=><circle key={id} cx={p[0]} cy={p[1]} r="2.7" fill="currentColor" />)}</svg>;
}
export function GraphExplorer({data,onEvidence}:{data:RunDossier;onEvidence:Evidence}) {
  const [sector,setSector]=useState('bottom_vertex'),[number,setNumber]=useState(1);
  const graphs=data.graphs.filter(g=>g.sector===sector), graph=graphs.find(g=>g.number===number)||graphs[0];
  return <>
    <p>电弱源图按物理贡献分为底夸克顶点、电子顶点、盒图、中性自能和一点函数插入，共 219 图。下面的连接关系、内部粒子与传播子均来自实际生成的图；QCD、Born 和反项另行计入。</p>
    <div className="graph-sector-tabs" role="tablist" aria-label="实际 EW 图分类">{Object.entries(sectorInfo).map(([key,item])=><button key={key} role="tab" aria-selected={sector===key} onClick={()=>setSector(key)}>{item.title}<span>{data.graphs.filter(g=>g.sector===key).length}</span></button>)}</div>
    <div className="graph-reader"><header><div><span className="note-review-kicker">{sectorInfo[sector].title}</span><h3>图 {graph.number}</h3></div><label>选择费曼图 <select value={graph.number} onChange={e=>setNumber(+e.target.value)}>{graphs.map(g=><option key={g.number} value={g.number}>#{g.number} · {g.edges.filter(e=>e.kind.startsWith('Loop')).map(e=>fieldLabel(e.particle)).join(' / ')}</option>)}</select></label></header>
    <ActualGraph graph={graph}/><p>{sectorInfo[sector].note}</p>
    <p>圈内粒子：<strong>{graph.edges.filter(e=>e.kind.startsWith('Loop')).map(e=>fieldLabel(e.particle)).join('、')}</strong>。圈动量 q 取原始振幅的定义；p₁、p₂ 为入射动量，p₃、p₄ 为出射动量。</p>
    <h4 className="dossier-subtitle">这张图的积分结构</h4>
    <MathFormula tex={`\\mathcal M_{${graph.number}}=\\int[d^dq]\\,\\mathcal N_{${graph.number}}(q)\\prod_{a=1}^{${graph.denominators.length}}D_a^{-1}`}/>
    <div className="graph-denominators">{graph.denominators.map((d,i)=><div key={i}><MathFormula tex={`D_{${i+1}}=${denominatorTex(d.momentum,d.mass)}`}/><span>{d.momentum.includes('Internal')?'圈内传播子':'交换 / 连接传播子'}</span></div>)}</div>
    <p className="note-caption">分母逐项读取原式；𝒩 包含顶点、旋量／张量分子及整体因子。图上的编号用于区分内部线，传播子编号 Dₐ 按原式顺序排列。</p>
    {graph.number===1&&<div className="graph-numerator"><h4>例：Higgs 圈修正的 Dirac 结构</h4><MathFormula tex={String.raw`\mathcal N_1=C_1\,[\bar v(p_2)\gamma^\mu u(p_1)]\,[\bar u(p_3)(\not q+\not p_3+m_b)\gamma_\mu(\not q-\not p_4+m_b)v(p_4)]`}/><p>两个 Higgs–底夸克顶点为标量结构；圈内两条底夸克传播子的分子夹住光子顶点。C₁ 汇集原式的耦合、颜色和整体归一化因子；上式用于解释 Dirac 结构，完整因子保留在下方原式中。</p></div>}
    <details className="note-details"><summary>查看粒子、质量与原始表达式</summary><div className="dossier-table-scroll"><table className="dossier-table"><thead><tr><th>内部线</th><th>FeynArts 对象</th><th>质量</th></tr></thead><tbody>{graph.edges.filter(e=>e.field>4).map(e=><tr key={e.field}><th>{e.field} · {fieldLabel(e.particle)}</th><td><code>{e.particle}</code></td><td>{massLabel(e.particle,graph)}</td></tr>)}</tbody></table></div><p className="note-caption">{graph.graph_id}</p><details className="note-details full-code"><summary>展开完整 Mathematica 振幅</summary><SourceCode code={graph.expression} path={data.graph_source} first={graph.source_line}/></details></details>
    </div><div className="note-evidence-links"><button onClick={()=>onEvidence('actual-ew-fields')}>实际图与粒子插入 ↗</button><button onClick={()=>onEvidence('actual-ew-sectors')}>各类图的覆盖与分解 ↗</button><button onClick={()=>onEvidence('prts')}>一点函数补齐与反项 ↗</button></div>
  </>;
}
