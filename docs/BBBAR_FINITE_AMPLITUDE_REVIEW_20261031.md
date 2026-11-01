# Independent review of the finite-amplitude assembly

This review covers the actual QCD form-factor/helicity implementation and the new full-EW uncontracted amplitude. It records an actual counterterm defect found and repaired, the independent checks completed, and the scope still requiring the full EW comparison.

## Counterterms: an actual missing mass derivative was found and repaired

The first independent symbolic audit, `experiments/goal_5h_20261031/ct-review-a1`, failed against `ew_ct_c`. The code expanded `Den[p,m]` and replaced `MZ2` in the same `ReplaceAll`. The outer `Den` rule created a new `MZ2` in its output, which was not revisited in that pass. Consequently the Born expression did not depend on the differentiation variable `ecZ2`; its Z-mass derivative vanished. The missing contribution was proportional to \(\delta M_Z^2/(s-M_Z^2)^2\).

The owner fixed this by expanding the propagators and then replacing the mass symbol, in separate operations. No counterterm was fitted to a numerical pole. The independent repeat `ct-review-a2`, reading `experiments/bbbar_v1_20261031/ew_ct_e/work`, passed all **four checks**. The Wolfram calculation took 4.33 seconds; the launcher including startup took 9.92 seconds. The original failure remains on disk.

The exact audit uses the actual generated neutral propagator CT amplitude. Its BFM substitutions are

\[
\begin{aligned}
\mathrm{CT}_{AA}&=-s\,\delta Z_{AA},\\
\mathrm{CT}_{AZ}&=-\tfrac{s}{2}\delta Z_{AZ},\\
\mathrm{CT}_{ZZ}&=\delta M_Z^2-(s-M_Z^2)\delta Z_{ZZ},\\
\delta Z_{AA}&=-2\delta Z_e,\\
\delta Z_{AZ}&=-\frac{2\delta s_w^2}{c_ws_w},\\
\delta Z_{ZZ}&=-2\delta Z_e+
 \frac{c_w^2-s_w^2}{c_w^2s_w^2}\delta s_w^2.
\end{aligned}
\]

These follow the installed background-field model's renormalization definitions. The generated photon/Z fermion vertex CTs contain the diagonal fermion field constants; the BFM neutral field/parameter relation supplies the remaining parameter variation. After using \(c_w^2+s_w^2=1\), the actual generated AA/AZ/ZZ contribution equals the corrected Born parameter variation **exactly**. The chi-Z placeholder vanishes by the massless electron current in this process; the AA/AZ/ZZ placeholders must not all be discarded without the corresponding parameter CT.

The same audit proves that the actual four field-CT current diagrams already supply the external chiral field weights **once**. Adding another external LSZ factor would duplicate this contribution. The scalar coefficients of the gamma/Z Born amplitude have no bottom-mass parameter. Thus this tree process has no additional bottom-mass parameter derivative in those coefficients; the fixed on-shell external kinematics and external spinors are not differentiation variables for a mass CT. This is a statement about the present process and partition, not an assertion that mass counterterms are generally unnecessary.

The fourth audit is a negative control: omitting the neutral propagator CT produces a nonzero expression. Exact expressions are saved in `ct-review-a2/work/exact_evidence.m`.

## Dimensional loop algebra and the finite IR scheme

The actual QCD and EW loop calls use `CalcFeynAmp[..., Dimension -> D]`. Their numerical substitutions retain `Finite -> 1`. The installed FormCalc documentation/source identifies these finite terms with local contributions from dimension-dependent algebra multiplying divergent integrals. Changing the **loop** option to `Dimension -> 4` would select a different regularization treatment; it is not equivalent to evaluating physical external helicities in four dimensions. The implementation under review does not make that change.

The independent ordered-interference reference subtracts the IR operator from the **full d-dimensional Born expression**, through the finite coefficient. Therefore terms such as \(I_{-1}B_1\) and, for the QED double pole, \(I_{-2}B_2\), remain in that reference. A subtraction using only \(B_0\) would not define the same finite interference.

The helicity computation evaluates external four-dimensional spinors after amplitude-level subtraction. Its finite convention must continue to be checked against the stated ordered-interference convention. The loop option and `Finite -> 1` alone do not prove equivalence of all gamma5/evanescent prescriptions with ABISS's Kreimer treatment. The observed QCD finite-interference agreement is evidence at the actual reference point. Full-EW finite agreement, in addition to its Ward and pole checks, is a separate required numerical comparison.

## An independently checked finite component beyond the Born direction

The actual QCD `ffB5`–`ffB8` scalar structures yield the electromagnetic Pauli form factor. `qcd-pauli-a1` passed seven checks using an independent direct Feynman-parameter integral and the published one-loop result, including opposite-sheet and wrong-Gordon-sign negative controls. The actual extraction is accepted at relative \(10^{-20}\), rather than interpreting the smaller printed residual as a certified precision. See [QCD_PAULI_VALIDATION_20261031.md](QCD_PAULI_VALIDATION_20261031.md).

This closes a useful gap left by checking only the Born interference: the finite scalar/Pauli part is independently constrained. It does not itself certify every axial/Dirac coefficient. Independent numerical spinors, completeness checks, and FormCalc basis-contraction comparisons test the external spinor implementation; they do not replace a physics comparison of the loop coefficients.

## Tadpoles and the scope of the full EW result

The PRTS audit is an explicit cancellation ledger, not an instruction to discard all tadpole-looking diagrams. The source's 56 reducible diagrams consist of 32 Higgs attachments and 24 zero-momentum neutral-vector/Goldstone attachments. Each of the two Higgs attachment classes has 16 actual one-point diagrams; the source selection omitted the closed electron-Higgs graph. The audit supplies that missing bare graph and constructs the complete 17-diagram complex one-point counterterm. For each attachment the completed bare contribution plus the local PRTS CT cancels exactly. The remaining neutral-vector/Goldstone subset has zero actual scalar contribution. No real-part operation discards absorptive contributions.

Thus subtracting the actual source's 56-diagram scalar subset from the 219-diagram bare amplitude is justified only together with that completed ledger. It does not add a second tadpole contribution from the archived CT library. See [BBBAR_PRTS_TADPOLE_LEDGER_20261031.md](BBBAR_PRTS_TADPOLE_LEDGER_20261031.md).

These are independent assembly checks. Transversality/Ward identities, UV cancellation, universal IR poles, and the finite remainder are distinct tests and must retain distinct reporting.

## Subsequent full-EW acceptance and precision review

The later real report `experiments/goal_5h_20261031/ew-finite-a3/report.json` passes all **72 checks**. It uses the corrected CT source `ew_ct_f`, the explicit PRTS ledger, and the independently derived IR operator. It verifies all 16 helicity pole cancellations, the separate hadronic coefficient, reconstruction from the four actual native sectors, and the finite ordered interference against the original d-dimensional ABISS reference. The finite interference is

\[
(-2.5637980867553998594-1.1979087180384310738i)
+0.29107238573884131984\,H,
\quad H=\Delta\alpha_{\mathrm{had}}^{(5)}/\alpha,
\]

after stripping \(E_L^6\). This is an ordered interference: initial-spin average \(1/4\), fixed external colour, no extra \(N_c\) or \(2\operatorname{Re}\). The individual Born, QCD finite and EW finite amplitudes respectively have \(E_L^2\), \(E_L^2G_S^2\), and \(E_L^4\) stripped. The reference point uses \(\mu=1\,\mathrm{GeV}\); the archived CMS and flavour approximations remain part of the fixed scientific profile.

The acceptance uses scaled \(10^{-20}\) comparisons. Forty printed source digits and the smaller observed residuals do not establish a corresponding 39–40-digit accuracy. The independent `ew-gram-a2` check subsequently establishes the exact rank-eight external-state reduction of all 48 structures and reconstructs all finite helicities, including Born-orthogonal directions. Its maximum final-assembly cancellation loss is 2.82465 digits. See [EW_GRAM_VALIDATION_20261031.md](EW_GRAM_VALIDATION_20261031.md).

The reports deliberately retain `scientific_acceptance: false` until the workflow's human scientific review. Their numerical `passed: true` values must not silently override that review. A fresh workflow must bind the corrected CT source and its own new sector/basis results explicitly. Old `ew_ct_c` is invalid due to the documented mass-derivative defect. The original `combined_b` may remain an independent fixed reference; it should be recorded as such rather than described as freshly regenerated. These are concrete source-version distinctions, not a request to recompute the unchanged reference.

## Repeating the exact CT audit

Through the confined JobRunner on CPU 100:

```sh
ROOT/.venv/bin/python -B ROOT/scripts/bbbar_ct_review.py \
  --root ROOT \
  --source-work ROOT/experiments/bbbar_v1_20261031/ew_ct_e/work \
  --output ROOT/experiments/goal_5h_20261031/ct-review-NEW
```

Here `ROOT=/mnt/WG1/ziyanghuang/agent_build`. This consumes `ct_expanded.m`, `born_expanded.m`, and `parameter_CT_from_Born_variation.m`, and writes a new report and exact residual file. It does not modify the source CT amplitude or the original installed model.
