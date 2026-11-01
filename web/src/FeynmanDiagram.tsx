import { useId } from 'react';

export type DiagramKind = 'born' | 'vertex' | 'selfenergy' | 'box' | 'counterterm';
const names: Record<DiagramKind, string> = { born: '光子或 Z 交换的树级拓扑', vertex: '末态顶点修正的代表性拓扑', selfenergy: '中性传播子自能插入的代表性拓扑', box: '四点盒图的代表性拓扑', counterterm: '反项插入的代表性拓扑' };

function wave(x1: number, y1: number, x2: number, y2: number) {
  const dx = x2 - x1, dy = y2 - y1, length = Math.hypot(dx, dy), cycles = Math.max(3, Math.round(length / 10));
  return Array.from({ length: cycles * 20 + 1 }, (_, i) => {
    const t = i / (cycles * 20), offset = 3 * Math.sin(t * cycles * 2 * Math.PI);
    return `${i ? 'L' : 'M'} ${(x1 + dx * t - dy / length * offset).toFixed(2)} ${(y1 + dy * t + dx / length * offset).toFixed(2)}`;
  }).join(' ');
}

/** Explanatory topology, not an exported graph or a contribution count. */
export function FeynmanDiagram({ kind, compact = false }: { kind: DiagramKind; compact?: boolean }) {
  const arrow = `fermion-${useId().replace(/:/g, '')}`;
  const fermion = (x1: number, y1: number, x2: number, y2: number) => <path d={`M${x1} ${y1} L${(x1 + x2) / 2} ${(y1 + y2) / 2} L${x2} ${y2}`} markerMid={`url(#${arrow})`} />;
  return <svg className={`feynman-diagram ${compact ? 'compact' : ''}`} viewBox="0 0 270 145" role="img" aria-label={`${names[kind]}（示意）`}>
    <title>{names[kind]}（示意）</title>
    <defs><marker id={arrow} markerWidth="6" markerHeight="6" refX="3" refY="3" orient="auto" markerUnits="userSpaceOnUse"><path d="M0 0 L6 3 L0 6 Z" fill="currentColor" stroke="none" /></marker></defs>
    <g className="diagram-lines" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinejoin="round">
      {kind === 'box' ? <>
        {fermion(22, 22, 95, 42)}{fermion(95, 102, 22, 122)}{fermion(95, 42, 95, 102)}
        {fermion(168, 42, 244, 22)}{fermion(244, 122, 168, 102)}{fermion(168, 102, 168, 42)}
        <path className="diagram-boson" d={wave(95, 42, 168, 42)} /><path className="diagram-boson" d={wave(95, 102, 168, 102)} />
      </> : <>
        {fermion(22, 22, 80, 72)}{fermion(80, 72, 22, 122)}
        {kind === 'vertex' ? <>
          <path className="diagram-boson" d={wave(80, 72, 148, 72)} />
          {fermion(148, 72, 190, 37)}{fermion(190, 107, 148, 72)}
          {fermion(190, 37, 244, 22)}{fermion(244, 122, 190, 107)}
          <path className="diagram-boson" d={wave(190, 37, 190, 107)} />
        </> : <>
          {fermion(190, 72, 244, 22)}{fermion(244, 122, 190, 72)}
          {kind === 'selfenergy' ? <>
            <path className="diagram-boson" d={wave(80, 72, 110, 72)} /><path className="diagram-boson" d={wave(160, 72, 190, 72)} />
            <path d="M110 72 Q120 38 135 46 Q150 38 160 72" markerMid={`url(#${arrow})`} />
            <path d="M160 72 Q150 106 135 98 Q120 106 110 72" markerMid={`url(#${arrow})`} />
          </> : <path className="diagram-boson" d={wave(80, 72, 190, 72)} />}
          {kind === 'counterterm' && <g className="diagram-insertion" strokeWidth="2.4"><path d="M130 64 L146 80 M130 80 L146 64" /></g>}
        </>}
      </>}
    </g>
    {!compact && <g className="diagram-labels" fill="currentColor"><text x="8" y="17">e⁻</text><text x="8" y="140">e⁺</text><text x="248" y="17">b</text><text x="246" y="140">b̄</text>{kind === 'born' && <text x="119" y="57">γ, Z</text>}{kind === 'selfenergy' && <text x="127" y="77">Π</text>}{kind === 'counterterm' && <text x="132" y="54">δ</text>}</g>}
  </svg>;
}
