# Exact EW Gram projection and complete external-state reconstruction

The real guarded run `experiments/goal_5h_20261031/ew-gram-a2` passed **6 exact checks and 80 numerical checks in 22.63 seconds**. This independently tests the external-state reduction of the actual 48-structure EW amplitude, including directions that do not appear in the Born interference. It does not recalculate the loop coefficients with another integral algorithm.

## Exact check

The eight candidates are the already documented QCD current structures:

\[
B_{eb}^{V}=(\bar v_2P_e\gamma^\mu u_1)
 (\bar u_3P_b\gamma_\mu v_4),\qquad
B_{eb}^{S}=(\bar u_3P_bv_4)
 (\bar v_2P_e\not p_3u_1),
\]

with \((e,b)=(+,+),(+,-),(-,+),(-,-)\). All eight already occur among the 48 actual EW structures. The script reads the actual generated definitions; it does not infer them from the finite amplitude coefficients.

At the exact rational point \(s=6561\), \(t=-956\), \(m_b=209/50\), FormCalc/FORM computes the **full 48 by 48 physical spin Gram matrix**. Each entry is the final-spin sum and initial-spin average of two structures. There are 2304 exact traces. Only these external-state traces use dimension four; no loop `CalcFeynAmp` option or frozen loop source is changed.

For the eight candidates, \(G_{ab}=\langle B_a,B_b\rangle\) has **exact rank 8** and is Hermitian. For each EW structure \(E_i\), its projection is determined from exact traces:

\[
C_{ia}=\langle E_i,B_b\rangle(G^{-1})_{ba},\qquad
\|E_i-C_{ia}B_a\|^2
=\langle E_i,E_i\rangle-
C_{ia}\langle B_a,E_i\rangle.
\]

All **48 self-norm residuals are exactly zero**. These physical spin sums are sums of nonnegative squared amplitudes, so this establishes the external-state identity for every helicity at this point. It is a pointwise exact identity, not a general symbolic Fierz-reduction library.

The negative control projects onto only the four vector-current structures and omits the four scalar/Pauli structures. **26 of the 48 structures then have nonzero self-norm residuals.** This demonstrates that the check covers information beyond the four Born-current directions.

## Independent contraction of the reduced amplitude

The Python stage evaluates the eight simple currents directly with explicit Dirac spinors and matrix products. It does not use the generic parser for the 48 long Dirac chains. It shares the already tested elementary spinors/gamma matrices with the existing evaluator; the independent reduction information comes from the exact FORM Gram calculation.

It checks:

- All 48 compressed structures against their original direct values for all 16 helicities.
- The complete finite EW amplitude reconstructed from the eight coefficients, for all 16 helicities, both the constant part and the coefficient of \(H=\Delta\alpha_{\mathrm{had}}^{(5)}/\alpha\).

All comparisons pass the unchanged **scaled \(10^{-20}\)** threshold. The largest recorded scaled differences are approximately \(3.37\times10^{-40}\) for individual structures and \(6.37\times10^{-39}\) for the assembled finite amplitude. These smaller residuals are not a claim of 39-digit accuracy: the saved numerical sources have 40 printed digits.

The checked finite source is `ew-finite-a3/report.json`, with the corrected full CT source `ew_ct_f/work/numeric_report.json` and the independently certified `prts-a4` ledger. No original source file is modified.

## Numerical cancellation

For each nonzero helicity and each constant/hadronic component, the diagnostic is

\[
L=\max\left(0,\log_{10}\frac{\sum_k|a_k|}{|\sum_k a_k|}\right).
\]

The maximum observed losses are:

| Assembly representation | Maximum lost digits |
|---|---:|
| Full bare, tadpole removal, field CT and parameter CT ingredients | 2.82465 |
| 48 structures after coefficient assembly | 0.53760 |
| Eight compressed structures | 0.36745 |

The full-assembly ratio is about 668. Symmetry-zero amplitudes below \(10^{-30}\) are excluded from this relative diagnostic, while their absolute reconstruction checks remain included. The diagnostic measures only this final assembly; it does not certify master-integral accuracy or quantify every earlier symbolic/numerical reduction.

## Files and reproduction

New, independent sources:

- `fixtures/ew_gram/project.wls`
- `scripts/bbbar_ew_gram.py`

Use the confined JobRunner on CPU 100, with a new output directory:

```sh
ROOT/.venv/bin/python -B ROOT/scripts/bbbar_ew_gram.py \
  --root ROOT --output OUTPUT \
  --scalar-work EW_SCALAR_WORK \
  --ew-basis-work EW_NUMERIC_WORK \
  --qcd-basis-work QCD_NUMERIC_WORK \
  --finite EW_FINITE_REPORT_JSON
```

Here `ROOT=/mnt/WG1/ziyanghuang/agent_build`. `--scalar-work` supplies `ew_feynarts.m`; both basis directories supply their actual `spinor_basis.m`. The finite report supplies the bare and CT paths, and the bare report supplies the actual EW coefficient source and saved direct basis values.

Outputs are `report.json`, `work/projection.json`, `work/exact_projection.m`, and `work/full_gram_traces.m`. The exact file retains the Gram matrix, rank, selected candidate indices, projection coefficients, and both positive/negative-control residuals.

The first attempt, `ew-gram-a1`, retained its failure: Wolfram `FirstPosition` searched expression heads while selecting pivot columns and returned index zero. The repair explicitly uses `Heads -> False`. The complete trace calculation was rerun in `a2`; no physics condition or numerical threshold was relaxed.
