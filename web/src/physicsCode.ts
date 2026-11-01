// Exact fragments of the executed snapshot, with whitespace-only formatting.
// Explanations are authored separately; these fragments are not runnable cells.
export const physicsCode = {
  topology: { source: 'generation', code: `CreateTopologies[1, 2 -> 2,
  ExcludeTopologies -> WFCorrections]` },
  ew: { source: 'generation', code: `ExcludeParticles -> {V[5], U[5]}` },
  electron: { source: 'generation', code: `If[FreeQ[amp, MatrixTrace],
  amp /. ME -> 0,
  amp /. (HoldPattern[DiracSpinor[mom_, ME, rest___]] /;
    !FreeQ[mom, Incoming]) :> DiracSpinor[mom, 0, rest]
]` },
  direct: { source: 'reduction', code: `enPVKey -> enRaw enMeasure` },
  bubble: { source: 'reduction', code: `B0i[bb0, MB2, 0, MB2] ->
  (1 - enEta) enA / (enM^2 (1 - 2 enEta))` },
  ibp: { source: 'reduction', code: `target = family @@ indices;
result = target /. rr;` },
  propagator: { source: 'counterterms', code: `{Den[p_, m_] :> 1/(p - m),
 Den[p_, m_, n_] :> (p - m)^(-n)}` },
  parameters: { source: 'counterterms', code: `ecParameterCT =
  2 dZe1 ecBornParam
  + dSWsq1 (D[ecBornParam, sw]/(2 sw)
    - D[ecBornParam, cw]/(2 cw))
  + dMZsq1 D[ecBornParam, ecZ2];` },
} as const;

/** Preserve string literals while ignoring presentation whitespace. */
export function codeTokens(code: string): string {
  return (code.match(/"(?:\\.|[^"\\])*"|[^\s]/g) || []).join('');
}

export function momentumTex(raw: string): string {
  // Only the finite momentum vocabulary in the saved graph atlas is accepted.
  const value = raw.replace(/FourMomentum\[Internal,\s*1\]/g, 'q')
    .replace(/FourMomentum\[Incoming,\s*1\]/g, 'p_1').replace(/FourMomentum\[Incoming,\s*2\]/g, 'p_2')
    .replace(/FourMomentum\[Outgoing,\s*1\]/g, 'p_3').replace(/FourMomentum\[Outgoing,\s*2\]/g, 'p_4');
  if (!/^[qp_1234\s+\-0]+$/.test(value)) throw new Error(`Unsupported graph momentum: ${raw}`);
  return value.trim();
}
export function massTex(raw: string): string {
  const masses: Record<string, string> = { '0': '0', MB: 'm_b', ME: 'm_e', MM: 'm_\\mu', ML: 'm_\\tau', MT: 'm_t', MH: 'M_H', MW: 'M_W', MZ: 'M_Z' };
  if (!(raw in masses)) throw new Error(`Unsupported graph mass: ${raw}`);
  return masses[raw];
}
export function denominatorTex(momentum: string, mass: string): string {
  return `\\left(${momentumTex(momentum)}\\right)^2${mass === '0' ? '' : `-${massTex(mass)}^2`}+i0`;
}
