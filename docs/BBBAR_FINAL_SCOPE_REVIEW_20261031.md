# Final physics scope review: one-loop BFM bottom-pair amplitude

The deliverable can be described as a **complete assembled one-loop QCD and EW finite virtual amplitude at the declared reference point and mass/renormalization profile**, with all 16 helicities, pole coefficients, separate hadronic dependence, and the recorded independent checks. Numerical PASS is separate from the final human scientific acceptance. It is not a general-kinematics calculation, an inclusive cross section, a two-loop result, or a complete independent second calculation of every finite EW form factor.

The checks below concern the actual accepted experiments through `ew-finite-a3`, `ew-gram-a2`, `gamma5-scope-a1`, and `full_uv_coverage_b`. A fresh workflow run must earn its own PASS; its completion is not inferred here.

## Physics profile and normalization

The process has stable on-shell bottom quarks and a massless **open** electron line. The reference values are `s=6561 GeV^2`, `t=-956 GeV^2`, `mb=4.18 GeV`, and `mu=1 GeV`. The W/Z masses and weak couplings use the original rational complex-mass inputs; external quarks remain stable. The quantum gauge parameter is one. CKM is the identity, and internal u/d/s/c masses are zero. Closed charged-lepton vacuum-polarization loops retain their masses. These are explicit approximations defining the result, not numerical zero tests that can be removed without recomputation.

The charge and mass/field renormalization follow the original on-shell/CMS library, with the explicit PRTS one-point cancellation ledger. The strong coupling appears first in this one-loop correction, so this order does not require a strong-coupling counterterm multiplying a lower-order QCD correction. The numerical library's finite mass/field constants are input dependencies, not all freshly regenerated constants.

The amplitudes strip `EL^2` for Born, `EL^2 GS^2` for QCD, and `EL^4` for EW. They have fixed external colour and no spin average. The ordered interference averages initial spins by `1/4`, with no additional `Nc` or `2 Re`. The universal IR operator's `1/(16 Pi^2)` is already applied. The native scalar measure and dimensional rational terms are already included; adding another loop-measure factor would duplicate them.

The finite EW result is affine in `H=DeltaAlpha_had^(5)/alpha`. This dependence accounts for the original on-shell charge treatment of the light-quark vacuum polarization. Setting four light-quark masses to zero does not eliminate that hadronic input, nor does it authorize adding a second running-alpha correction. The draft supplies masses and widths, but does not assign numerical `alpha`, `alpha_s`, or `H`; its displayed loop coefficients strip couplings and retain H. Keeping those inputs explicit is therefore faithful to the available material. Substituting an `alpha_s(MZ)` value while silently retaining the calculation's `mu=1 GeV` convention would require a separate convention decision.

## The finite subtraction scheme is part of the answer

The delivered remainder subtracts only the specified **minimal Laurent poles**, after the stated measure and `S_epsilon` convention. It does not automatically equal a finite remainder defined by leaving an unexpanded scale factor or an additional zeta(2) term in the subtraction operator. The draft's displayed operators must be reconciled with this convention before comparing finite numbers. The independent ABISS comparison used here performs its own subtraction in the same explicitly stated minimal-pole convention.

Changing to another operator with the same poles shifts the finite amplitude by the corresponding finite universal operator times Born. It does not require changing the bare amplitude. The original interference reference retains the full d-dimensional Born expression while subtracting poles; the physical helicity result uses four-dimensional external states after dimensional loop evaluation. The successful finite comparison tests the compatibility of these particular constructions at this point.

Massless-electron soft/collinear poles are present and checked before subtraction. Their removal defines the virtual hard remainder; no real radiation, ISR convolution, electron-mass regulator conversion, or inclusive observable is included.

## Gamma5 and evanescent terms: what is actually established

The accurate label is:

> FormCalc D-dimensional Dirac algebra, followed by four-dimensional external spinors; independent comparison to the original ABISS Kreimer finite interference.

The actual loop calls use `Dimension -> D` and retain `Finite -> 1`. The installed FormCalc 9.10 source declares `Gamma5Test -> False` and `Gamma5ToEps -> False`; its dimensional-regularization treatment uses anticommuting gamma5. The [official FormCalc guide](https://feynarts.de/formcalc/FC8Guide.pdf) distinguishes this from `Dimension -> 4`, which selects a different loop regularization treatment. The latter was not used for the loop calculation. The rank-eight Gram test uses four dimensions only for external-state traces.

Kreimer also uses anticommuting gamma5 but defines the treatment of closed odd-gamma5 traces with reading points. The [original prescription](https://arxiv.org/pdf/hep-ph/9401354) and [a modern analysis, Section 2](https://arxiv.org/pdf/2304.13814) distinguish these closed traces from open fermion chains and even-gamma5 chains. The present evidence does not implement a universal NDR-to-Kreimer conversion of all form factors.

A small exact probe now supports the restricted use in this specific one-loop process. `gamma5-scope-a1` passes **10/10 checks in 7.96 seconds**. It reads the actual 219 FeynArts diagrams and finds exactly 107 closed traces: 36 one-point and 71 two-point traces. Every trace contains one or two fermion numerators, at most one gamma matrix per vertex, and only one independent external total momentum. There is no closed VVA three-point subgraph.

For arbitrary masses and vector/axial or scalar/pseudoscalar couplings, the probe checks the applicable odd-gamma5 traces. The vector-vector numerator can be nonzero before integration, but is proportional to an antisymmetric tensor containing the loop momentum and the single external momentum. Covariant tensor integration has the form

\[
\int q^\mu f=B_1p^\mu,\qquad
\int q^\mu q^\nu f=B_{00}g^{\mu\nu}+B_{11}p^\mu p^\nu.
\]

Thus its contraction with the four-dimensional gamma5 epsilon tensor is zero. The scalar functions remain arbitrary **D-dimensional** functions, including poles and complex masses; the proof does not evaluate the loop in four dimensions. All 32 vector-vector odd components integrate to exact zero; 23 scalar/vector and one-point odd traces vanish directly. An even-gamma5 anticommutation sanity check also passes. As negative controls, the unintegrated vector-vector odd numerator is nonzero, and replacing its first moment by an unrelated vector produces a nonzero result. This is not a test that sets every gamma5 trace to zero by definition.

These results, the actual axial Z/chi Ward identities, and the finite ABISS projection comparison provide substantive one-loop evidence. They do not justify adding a finite HV/Larin axial-current counterterm merely because the scheme names differ. They also do not establish a general higher-loop gamma5 prescription.

### Important boundary for the high-loop agent

This package validates the one-loop result through epsilon^0. The draft explicitly discusses differences between Kreimer spinor orderings beginning at positive epsilon powers and their multiplication by IR poles in the two-loop finite remainder. Consequently this finite helicity package must **not** be advertised as a ready substitute for the one-loop epsilon/epsilon^2 input required by NNLO subtraction. Those coefficients, their evanescent definition, and their scheme compatibility require a separate calculation and acceptance step.

## Ward, UV and IR remain different validations

The recorded Ward tests include the full background photon two-point set, the neutral mixing/Goldstone identities with the explicit tadpole, and the bottom/electron current identities with the required chiral self-energy and CMS CT conventions. They use the quantum gauge parameter one. They do not amount to a scan over that gauge parameter, or to a proof of every identity of the complete Standard Model. The present external process has only fermions; there is no external gauge polarization for which replacing a polarization by its momentum would alone test the whole scattering amplitude.

Independent UV checks use symbolic UV residues/field constants without reading the numerical IR operator for the QCD and EW current vertices. The neutral two-point contribution has nonzero external momentum and no soft/collinear divergence; its cancellation against the parameter CT is therefore a distinct UV check. The full-amplitude IR comparison then tests the remaining universal soft/collinear poles separately.

The original independent EW vertex UV probe covers 22 bottom and seven vector-mediated electron graphs. The complete source has two additional electron graphs, numbers 23 and 24, with HZZ/HWW-induced electron-Higgs vertices. The final actual-source audit `experiments/bbbar_v1_20261031/full_uv_coverage_b/report.json` passes **68/68 checks in 65.12 seconds**. It establishes that these two extra native amplitudes are literally zero and that the nine-electron UV expression equals the seven-vector expression. It identifies the actual 22/7 vertex UV expressions with the independently field-renormalized expressions.

All nine actual box diagrams have exactly zero separately extracted UV residues after imposing the physical relation `S+T+U=2 MB^2`. This is an actual graph-level extraction, not just power counting. The same audit symbolically extracts the 123 neutral diagrams' bare UV residues and compares their four nonzero uncontracted current coefficients with the mass/charge parameter CT at the reference point, passing `1e-30` without reading the IR operator. Those parameter CT numbers still come from the accepted library/parameter-variation adapter; the check is not a fresh derivation of every symbolic `MassRC`. Together with the separate PRTS ledger for the 56 one-point insertions, the actual full EW source now has explicit UV coverage independent of the IR subtraction. The initially omitted kinematic relation and its failed attempt are retained.

## All helicities, phases and independent information

All 16 helicity amplitudes are explicitly computed. The spinor representation, momentum directions, and external helicity labels define their phase convention. A change of external-spinor phases changes individual complex rows while leaving the correspondingly constructed interferences unchanged. Cross-package comparisons of complex rows must align the Born spinor convention first; a mismatch must not be repaired by fitting loop phases.

The native 48-structure evaluator passes the FORM spin-contraction checks. The independent exact Gram test proves rank eight and zero physical self-norm residual for all 48 structures; a direct eight-current evaluation reconstructs all 16 helicities. Deleting the scalar/Pauli directions breaks 26 identities. This tests the entire external-state space, including Born-orthogonal directions.

It is still one loop-coefficient calculation: the exact Gram map does not independently recompute the EW finite coefficients. The independent finite physics comparisons are the full original ABISS Born projection and the QCD Pauli form factor. The finite EW components orthogonal to Born do not yet have a second integral/Dirac-algebra calculation. That is a clear validation boundary, not evidence of a missing contribution or a reason to discard the computed helicities.

## Precision and remaining useful work

The fixed numerical acceptance is scaled `1e-20`, supporting the stated 10–15 digit target at the checked point. Forty printed coefficient digits and residuals around `1e-39` are not independent 39-digit certificates. The observed final-assembly loss is at most 2.82465 decimal digits for nonzero helicities. Symmetry-zero helicities retain absolute checks and are excluded from relative cancellation estimates.

No further heavy calculation is needed to describe the current fixed-profile one-loop deliverable honestly. The most useful next independent physics test would be one EW finite projector orthogonal to Born, evaluated through the original ABISS/Kreimer path before the existing master substitution. This directly targets the remaining independent-algorithm gap. A second kinematic point, a gauge-parameter comparison, and positive-epsilon scheme matching are separate expansions of coverage; none is implied by the present single-point PASS.

For the new restricted gamma5 probe, use the confined JobRunner on CPU 100:

```sh
ROOT/.venv/bin/python -B CODE/scripts/bbbar_gamma5_scope.py \
  --root ROOT --source-work EW_SCALAR_WORK --output NEW_OUTPUT
```

`CODE` may be the run's source snapshot via `HEP_CODE_ROOT`. The only scientific input is `ew_feynarts.m`; outputs include `report.json`, `work/gamma5_report.json`, and `work/exact_evidence.m`. No frozen loop amplitude, original installation, or external data is changed.
