# Full-EW reducible-tadpole ledger, 2026-10-31

The actual zero-momentum one-point insertions in the full-EW raw amplitude are now accounted for by an explicit PRTS counterterm ledger. This includes the closed-electron Higgs tadpole omitted by the original global electron–scalar selection rule. The vendor model, original raw amplitude and archived counterterm library are unchanged.

## Evidence and source census

Successful run: `/mnt/WG1/ziyanghuang/agent_build/experiments/goal_5h_20261031/prts-a4`.

**13/13 checks passed**, with 5.782 seconds in the Wolfram stage. This is exact symbolic acceptance in the native one-loop scalar representation, including FormCalc's finite rational terms; it is not a numerical digit claim or a proof of arbitrary positive epsilon orders.

Inputs:

- `experiments/bbbar_v1_20261031/ew_scalar_b/work/ew_feynarts.m`: actual 219-graph uncontracted EW source. The c copy is identical.
- `experiments/goal_5h_20261031/ward-neutral-a1/work/TH_feynarts.m`: independently generated complete 17-graph background-H one-point function.

The 56 topology-6 diagrams are **not all Higgs tadpoles**. Their source GraphID numbers are 59 through 114, listed explicitly in the report. Actual propagators/vertices identify 32 zero-H insertions (two attachment classes, each 16 graphs) and 24 zero-MZ insertions. The latter contain both pseudoscalar chi and vector-Z one-point graphs; connector mass alone cannot distinguish those fields. Their entire actual scalar contribution is exactly zero.

The H classes are an H insertion in the ZZ exchange and an H insertion in the Z–chi channel. The ZZ class is nonzero. The Z–chi class vanishes in the physical massless-electron scattering scalar representation; it is retained and checked, not omitted by name.

## Independent factorization and explicit missing-electron completion

For each H class, a real massive-muon loop is cut from the actual scattering graph. Dividing by the independently generated corresponding H–muon one-point graph gives a tree attachment with no remaining loop momentum, closed trace or loop denominator. Independent dummy Lorentz indices are renamed before attaching the other one-point graphs.

The frozen H source uses the common prefactor `mu^(4-d)/(2 Pi)^d`, whereas the full-EW FeynArts source uses `1/(16 Pi^4)`. Only this common source-prefactor convention is aligned. Native FormCalc subsequently evaluates tensor traces in D dimensions and retains the rational finite terms. The original source numerical defaults are not altered.

Attaching the 16 one-point graphs present in the scattering source reproduces each actual class exactly. The 17th graph is the closed-electron H tadpole. It was excluded by the original global `ExcludeFieldPoints[e,e,H]` rule; it is **not physically zero** when ME is retained in closed loops. The ledger adds this missing graph to each tree attachment explicitly. In the nonzero ZZ channel its scalar contribution is itself nonzero.

The local PRTS condition is

\[
\Gamma_H^{\rm loop}+i\delta T_H=0,
\qquad \delta T_H=i\Gamma_H^{\rm loop},
\]

using `Gamma_H=i T_H`. It is applied to the complete independent 17-graph one-point function. For each class the accepted relation is

\[
\mathcal A_{\rm actual\,16}
+\mathcal A_{\rm missing\,electron}
+\mathcal A_{\rm explicit\,CT\,17}=0.
\]

The full complex one-point coefficient is used. There is no `ReTilde`, real-part projection, mass conjugation or fitted cancellation coefficient. The symbolic relation continues analytically to complex W/Z masses.

The installed modified model declares `RenConst[dTH1] := TadpoleRC[S[10]]`, but contains no one-point `C[S[10]]` CT coupling. Consequently the local one-point counterterm here is an **explicit documented ledger**, not a claim that the unchanged vendor generator produced that vertex. The archived nine-key OS library also supplies no independent `dTH1` entry. This ledger must be counted once, separately from that library.

## Consumer contract

Frozen sources:

```text
scripts/bbbar_prts_probe.py
fixtures/bbbar_prts/probe.wls
```

Invocation, through JobRunner on CPU100 with a fresh output and 300-second outer timeout:

```text
python scripts/bbbar_prts_probe.py --root ROOT --output OUT \
  --source-work ROOT/experiments/bbbar_v1_20261031/ew_scalar_b/work \
  --tadpole-work ROOT/experiments/goal_5h_20261031/ward-neutral-a1/work
```

`OUT/report.json` wraps `OUT/work/prts_report.json`. The latter contains the 13 checks, actual graph IDs and per-attachment results.

`work/PRTS_counterterm_ledger.m` has keys `H_ZZ`, `H_Zchi`, each containing:

- `actual_source_scalar`
- `missing_electron_bare_completion`
- `complete_bare_scalar`
- `explicit_PRTS_counterterm_scalar`
- `formal_local_counterterm_before_integration`
- `factorization_residual`
- `completed_PRTS_residual`

The exact actual source subset is retained in `actual_reducible_feynarts.m`; independent tree attachments, one-point source and local counterterm definition are saved separately. A consumer may subtract this actual subset from the unchanged 219-graph scalar amplitude after recording the completion-plus-CT ledger and its zero net contribution. It must not simply omit topology 6 without this accounting, and it must not add the same one-point CT again elsewhere.

Negative controls are nonzero if the PRTS CT is omitted or its sign is reversed. The missing-electron ZZ contribution is explicitly nonzero, so its completion check is not vacuous.

## Preserved development evidence and limits

Attempt a1 is the census diagnostic, not a physics PASS. Attempts a2/a3 encountered an interface error in constructing the independent attachment: unevaluated differently factored Dirac traces did not cancel, then independent loop dummy indices collided with the tree indices because the actual Lorentz symbol was in a different context. These attempts are retained. Attempt a4 evaluates the isolated closed trace before the cut and renames the actual loop-index head; it passes without changing physics inputs or acceptance conditions.

This evidence completes the reducible one-point accounting relevant to this raw scattering source. It does not prove that the archived OS constants were originally generated with every declared scheme option, nor does it replace the separate full-amplitude UV/IR/finite comparison. It also does not establish general quantum-gauge-parameter independence.
