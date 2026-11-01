# BFM bottom-pair EW form factors: current numerical inputs

All experiment paths below are relative to `/mnt/WG1/ziyanghuang/agent_build`.
This work is a fixed-reference-point calculation at `s=6561`, `t=-956`,
`mb=209/50`, `mu=1 GeV`. It does not by itself establish a general-kinematics
profile or final scientific acceptance of the finite amplitude.

## Native source and scalar coverage

`experiments/bbbar_v1_20261031/ew_scalar_b/work/ew_feynarts.m` is the complete
219-diagram one-loop EW source, excluding external wavefunction topologies.
The open electron line is massless; closed lepton vacuum loops retain their
masses. `MU=MD=MS=MC=0` before FORM reduction. The native FormCalc choices are
`Dimension -> D`, `FermionChains -> Chiral`, `FermionOrder -> None`, and
`PaVeReduce -> True`. The amplitude and its abbreviation DAG are stored separately.

There are 55 distinct scalar PV functions. Of these, 46 match available native
unit-power masters by their exact masses and pairwise momentum-distance matrix,
allowing all propagator permutations. The remaining nine are supplied by exact
relations, not by zero filling or new numerical integration:

- On-shell and zero-momentum bubbles reduce to tadpoles; the fully scaleless
  bubble is zero as a total dimensionally regulated integral.
- The massless on-shell triangle and massive soft triangle reduce to existing
  bubbles and tadpoles, with their full epsilon-dependent coefficients retained.
- Three remaining triangle types were reduced with Kira 3 in isolated work
  directories, using the actual original families and preferred native masters.

The Kira evidence is `ew_scalar_ibp_a/report.json` (14.24 s for three families)
and `ew_massless_ibp_a/report.json` (4.33 s). The latter independently confirms
`C(0,s,0;0,0,0)=(1-2 epsilon) B(s;0,0)/(epsilon s)`.
The PV measure is the raw native master multiplied by
`(2 Pi mu)^(2 epsilon)/(I Pi^2)` at `D=4-2 epsilon`.

The numerical adapter reads original native MI data through epsilon^4 and
keeps PV replacements through epsilon^2 before extracting amplitude coefficients
through epsilon^0. The authoritative bare output is:

- `ew_numeric_d/work/numeric_report.json`: all 55 functions and 48 native spinor
  structures are covered and numerical.
- `ew_numeric_d/work/spinor_basis.m` and `spinor_basis.json`: explicit chain
  definitions, including the native negative projector codes for antisymmetrized
  chains.
- `ew_numeric_d/work/scalar_numeric_rules.wxf`: exact machine-readable Wolfram
  intermediate, checked by a same-expression WXF round trip.

Coefficients are stripped of `EL^4`, retain the ordered complex amplitude, and
have fixed external colour. They have not been spin averaged or multiplied by
`Nc` or `2 Re`. JSON display values have 40 decimal digits; this display precision
does not independently certify 40 physical digits.

## Explicit diagram partition and PRTS

`ew_sectors_a/work` contains independently reduced native amplitudes for:

| Sector | Original topology numbers | Graphs |
| --- | --- | ---: |
| Bottom vertex | 1 | 22 |
| Electron vertex | 2 | 9 |
| Boxes | 3, 4 | 9 |
| Neutral self-energy | 5, 7 | 123 |
| Zero-momentum insertions | 6 | 56 |

The four non-tadpole sector reports are
`ew_sector_numeric_a_{bottom_vertex,electron_vertex,boxes,neutral_selfenergy}/work/numeric_report.json`.
They use the same 48-structure basis as the full source.

The independent PRTS ledger is
`experiments/goal_5h_20261031/prts-a4/report.json` and its
`work/PRTS_counterterm_ledger.m`. It distinguishes 32 H insertions from 24
zero-MZ insertions; the latter vanish under the checked scalar reduction. The
H contribution requires the independently identified missing electron tadpole
completion and the full one-point PRTS counterterm. The completed tadpole sector
then cancels exactly. Removing the original 56-diagram contribution implements
that proven net replacement; it is not a claim that the original H source alone
vanishes, and no additional tadpole term from the archived nine-key CT library
is added.

`ew_decomposition_a/report.json` checks all 48 structures at epsilon powers
`-2,-1,0`: full 219-graph coefficients equal the four sectors plus the original
56-diagram contribution. All 144 comparisons pass at `1e-30`; the worst scaled
residual is `5.7234887961801759781014257769271011e-43`.

## Counterterms and accepted intermediate

Fresh tree generation produces nine CT graphs. The modified model leaves
neutral two-point terms as `CT1` placeholders. The chi-Z placeholder drops out
of the massless external electron current. The remaining physical parameter
counterterm is constructed independently by varying the same Born amplitude:

`2 delta_e/e + delta_sW2 [(2 sW)^-1 d_sW - (2 cW)^-1 d_cW] + delta_MZ2 d_MZ2`.

Conjugate-side parameters are held fixed when comparing ordered Born
interferences. `ew_ct_reference_b/report.json` proves that this variation agrees
exactly with the original neutral parameter CT expression for symbolic
kinematics and epsilon. Independently,
`experiments/goal_5h_20261031/ct-review-a2/report.json` checks the actual AA/AZ/ZZ
propagator CT mapping and the external chiral field weights: four checks pass,
including a negative control that omits the propagator CT.

The authoritative numerical CT/tadpole intermediate is
`ew_ct_f/work/numeric_report.json` (23 checks, 10.68 s). Its `form_factors`
dictionary contains `born`, `parameter_ct`, `field_ct`, and
`actual_source_tadpoles`; each has 48 basis rows and epsilon powers `-2,-1,0`,
with separate complex `constant` and `hadronic` coefficients.
`hadronic` multiplies the symbolic input `DeltaAlpha_had^(5)/alpha`.

The candidate renormalized amplitude is assembled as
`bare - actual_source_tadpoles + parameter_ct + field_ct`.
The independent EW minimal-pole IR operator is then applied to Born with its
explicit `1/(16 Pi^2)` factor. Final helicity, pole and finite-interference
validation is performed separately; this document does not mark it accepted.

## Preserved failed attempts

`ew_numeric_a` was cancelled after the scalar abbreviation replacement was found
to use expensive linear searches. `Dispatch` reduced the same numerical work
to seconds without a physics or precision change.

**`ew_ct_c` is invalid and must not be consumed**, despite its old local PASS
flag. Two concrete implementation defects were found by the independent finite
amplitude check:

1. A combined Wolfram replacement expanded `Den` before renaming `MZ2`; the new
   denominator was not revisited, so the mass-parameter derivative was zero.
   The fixed implementation performs two sequential replacements and requires
   all three parameter derivatives to be nonzero.
2. A text `Put` intermediate split a scientific-notation token across lines.
   `Get` returned `Null`, leaving an unevaluated replacement around the tadpole
   expression. Extracting coefficients from that failed object misleadingly
   returned zeros. The consumer now imports WXF, verifies all 55 rules, checks
   exact reconstruction before numerical substitution, forbids residual PV and
   replacement operations, and requires the actual H source to be nonzero.

The subsequent d/e attempts retained correct numerical objects but used an
unsuitable whole symbolic equality test on numerical precision-zero coefficients.
`ct_reconstruction_diagnostic/report.json` records these residuals explicitly
(approximately `0``67` through `0``73`), rather than hiding them with `Chop`.
The final f checks exact symbolic reconstruction before `N` and separately
checks the complete numerical polynomial and every exported Laurent coefficient.

The subsequent independent full check is
`experiments/goal_5h_20261031/ew-finite-a3/report.json`: all 72 checks pass,
including the 16-helicity pole checks, four-sector reconstruction, independent
Born and finite/hadronic comparisons, and wrong-CT/wrong-IR-sign negative
controls. The finite interference differs from the original accepted result by
approximately `-1.6884e-38 + 3.589e-39 I`; the hadronic coefficient difference is
approximately `1.78e-41`. The native 48-basis spinor evaluation was separately
checked against FormCalc `HelicityME` (197 checks).

This establishes the checked finite remainder at the reference point. It does
not by itself prove a general gamma5/Kreimer conversion at arbitrary kinematics
or replace the designated final human scientific review. The fresh rerun
contract and explicit fixed-input dependencies are documented in
`BBBAR_EW_FRESH_PIPELINE_IO_20261031.md`.
