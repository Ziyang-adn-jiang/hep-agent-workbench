# bbbar one-loop coverage and normalization audit — 2026-10-31

The frozen `combined_b` is a numerically assembled **candidate one-loop QCD/EW ordered Born interference at one reference point**. It includes all currently identified vertex, box, internal two-point and CT sectors. Its successful pole checks do **not** prove that the archived graph selection, PRTS implementation and complex-mass external-field prescription are complete and mutually consistent. Full-NLO scientific acceptance remains pending. The companion `BBBAR_COVERAGE_20261031.json` separates these statements for the workbench.

All remote writes for this audit are below `/mnt/WG1/ziyanghuang/agent_build`. The original coefficient, model and CT files remain unchanged. The frozen numerical result remains `experiments/bbbar_v1_20261031/combined_b/report.json`.

## What is actually summed

Let `E=/mnt/WG1/j.fagnoni/EW_QCD_BFM_WORK`. Each entry below is read once. A dimension pair means `result_dim4.m` and `result_dim6.m`, not two independent copies of the same integral contribution.

| Contribution | Actual input | Evidence and limits |
|---|---|---|
| Born | `E/born/result_dim4.m` | Full gamma/Z and crossed ordered terms. The fresh gamma/Z Born matches it symbolically. Initial spins averaged, external colour fixed. |
| QCD bottom vertex | `E/NLO/vtx/vtx1L/bbg/`, dimension pair | Combined with the `EL^4 GS^2` part of bottom field CT. No strong tree vertex exists in this process, so a separate strong-coupling CT would enter at a higher order. |
| EW bottom vertex | `E/NLO/vtx/vtx1L/bbV+S/`, dimension pair | Equals the archived `bbA+bbZ+bbW+bbNS+bbCS` sum algebraically. Those components are not added again. The labels alone do not certify a fresh graph census or reading-point convention. |
| EW electron vertex | `E/NLO/vtx/vtx1L/eeV/`, dimension pair | In `combined_b` evaluated with native exact-point AMFlow masters. The earlier transported-master result is retained only for comparison. |
| Photon/mixed boxes | `E/NLO/box/box1L/AA_ZA/`, dimension pair | Separate `AA` and `ZA` files are not added. Their equality to the combined source holds at the actual `mu=1`; a general-mu discrepancy is described below. Direct/crossed master families occur, but graph-level completeness remains unaudited. |
| Neutral/charged weak boxes | `E/NLO/box/box1L/{ZZ,WW}/`, dimension pairs | Each included once. No independent regeneration of all box insertions has yet been matched to these files. |
| Internal neutral self-energy and mixing | Fresh `selfenergy-a2` generation/projection, followed by `selfenergy-integrate-a1` | 135 bare amplitudes, two Born amplitudes, 270 ordered interferences in each dimensional channel. Includes AA, AZ/ZA, ZZ and generated scalar-vector channels; vanishing channels are retained in evidence. The archived self-energy is a comparison, not another addend. |
| Bottom external-field CT | `E/NLO/vtx/vtx1LCT/bb1LCT/result_dim4.m` | Exactly depends on `dZfL1[4,3,3]`, `dZfR1[4,3,3]`; setting both to one yields the full Born. QCD and EW terms are selected by coupling power, not duplicated as separate full CTs. |
| Electron external-field CT | `E/NLO/vtx/vtx1LCT/ee1LCT/result_dim4.m` | Exactly depends on `dZfL1[2,1,1]`, `dZfR1[2,1,1]`; setting both to one yields Born. Its complex-mass interpretation must be reconciled with the independently generated Ward objects. |
| Charge, weak-angle and neutral-mass CT | `E/NLO/se/se1LCT/VV1LCT/result_dim4.m` | Uses `dZe1`, `dSWsq1`, `dMZsq1`, with `dZe1=de1/EL`, `dSWsq1=-cw^2(dMWsq1/mw^2-dMZsq1/mz^2)`. BFM field/mixing identities relocate these terms; absence of an explicit `dZAZ1` symbol in this reduced file does not mean AZ mixing was omitted. |

`combined_check.wls` forms QCD from `bottom_qcd_raw+bottom_field_ct`, selecting `EL^4 GS^2`. It forms EW from all non-Born, non-QCD baseline entries at `EL^6`, adds the fresh self-energy, and replaces the electron-vertex result by its native-source value. It does not add the factorizable extraction, the old direct NLO self-energy, or combined CT files as extra contributions.

## Correction to the inventory loop

The first audit scanned the parent directories too shallowly and incorrectly reported `NLO/se/se1L/VV` and the combined CT directory empty. Their existing April 2026 outputs are:

```text
E/NLO/se/se1L/VV/VVeL/result_dim{4,6}.m
E/NLO/se/se1L/VV/VVnoeL/result_dim{4,6}.m
E/NLO/combinations/se+vtx/se1LCT+vtx1LCT/VV1LCT+ee1LCT/result_dim4.m
```

The correction is an inventory failure, not a newly generated original result. The direct self-energy comparison uses corresponding native same-point AMFlow files from `AMFlow/NNLO/factorizable/se1L+vtx1L_vtx1LCT/VV+eeV_bb1LCT/{VVeL_bb1LCT,VVnoeL+eeV_bb1LCT}/s_6561_t_minus_956/{masters,masters_dim6}/MIs_rep.m`.

One exact alias is necessary: the two equal-mass tadpoles `userIntegral[box$A1$6,{m},0,0,1,0]` and `userIntegral[box$A1$6,{m},0,1,0,0]` differ only by a loop-momentum translation. The alias is applied to **both** the expression and MI rule keys. It changes neither the value nor the measure. Earlier failed audit attempts are preserved.

The final audit job `bbbar-coverage-20261031-c` passed **17/17 checks**: Wolfram evaluation **13.045588 seconds**, total worker **19.800672 seconds**, CPU100. Evidence is `experiments/bbbar_v1_20261031/coverage_c/coverage_check.json`; `direct_original_selfenergy.m` retains the four dimension/subsector contributions. The directly evaluated original NLO sum matches fresh self-energy at epsilon^-1 and epsilon^0 with precision-limited scaled residuals `0``63.9495` and `0``64.1106`, both below the required `1e-30`. These arithmetic residuals are not a claim of 64 independently certified physical digits.

The same run proves the two bottom-EW dimensional grouping identities, both photon-box identities at the actual `mu=1`, both unit-field-CT-to-Born identities, the combined-CT decomposition, and all four original-NLO/factorizable lineage identities. A single huge `Together` in attempt `coverage_a` hit its explicit per-check time cap; checking each independent master coefficient made the exact identities tractable. Attempts `a` and `b` also stopped on an unmatched tadpole slot before numerical evaluation; `c` applies the exact alias consistently. No failed result or original source was overwritten.

## Definitions inherited from the sources

- Fresh generation uses `SMbgfQCD_Anglerfish_Modified`, generic model `Lorentzbgf`, quantum gauge parameter one, unit CKM and massless external electron spinors. It retains internal electron/muon/tau masses in vacuum polarization and sets internal u/d/s/c masses to zero.
- All evaluated sectors use the same `couplings_BGF.m`, exact fixed mass inputs, and `cw=mw/mz`, `sw=Sqrt[1-cw^2]` with their conjugates. The shared Born and self-energy comparisons test consistency of these particular projected objects. They do not recover missing historical generation cards for other sectors.
- The nine-entry numerical CT library is `/mnt/WG1/j.fagnoni/OS_CT_reps/1LCT_BFM/EW+QCD/1LCT_EW+QCD.m`. The combined expression actually consumes charge, W/Z mass and electron/bottom field constants; the stored top/bottom mass constants are not independently added as Born external-leg insertions.
- Bare MI values use raw `integral d^D k`; the exported coefficients already include loop-measure factors and dimensional-shift factors. ABISS `Abiss.m:1565` defines `ComputeDimRem`, and lines 1586–1587 supply the powers of `1/Pi` for D6/D8. Do not add another `(2 Pi)^-D`, `1/(16 Pi^2)` or dimensional-shift factor to the assembled finite values. The IR operator alone has its explicitly recorded relative-coupling normalization.
- Archived one-loop inputs supply D4/D6. Fresh self-energy supplies D4/D6/D8 and D8 is zero. Absence of archived D8 files is not itself a proof that every original numerator's higher-dimensional remainder vanished.
- The stated Kreimer gamma5 prescription and PRTS scheme come from the draft/profile. This audit did not recover per-sector historical reading-point and tadpole-generation records. Their declarations and their demonstrated implementation must remain separate.

## Specific unresolved coverage questions

1. **Graph census and conventions:** the archived vertex/box outputs lack an attached generation manifest listing topology exclusions, insertion counts, model version and gamma5 reading points. Algebraic sums of archived subgroups establish composition, not that no permitted diagrams were omitted from all subgroups.
2. **PRTS tadpoles:** fresh self-energy generation uses `SelfEnergiesOnly`; its one-propagator seagull integrals are not a proof about one-point tadpole insertions. The CT library has no explicit `dTH1` or scheme provenance. The model does define `RenConst[dTH1]:=TadpoleRC[S[10]]` at line 1478, but that alone does not prove how the saved constants account for or cancel tadpoles. A scheme-level generation/CT comparison is required before this gap is closed.
3. **Complex-mass external-field convention:** current independent Ward work finds a residual proportional to `EL gAd mb s ((ZL-ZR)-Conjugate[ZL-ZR])` when self-energy CTs contain conjugated field constants and vertex CTs do not. This is an open convention/implementation investigation, not a failed finite-interference calculation repaired by hand. The issue must be settled without fitting the numerical answer.
4. **Independent UV:** the neutral off-shell two-point plus parameter-CT subset has a separate UV pole check. A new native FormCalc calculation now separately verifies both EW external-current vertices before Born contraction, as recorded below. This is fresh symbolic evidence; matching its finite prescription and graph list to every original archived vertex remains separate work. No explicit UV/IR labels occur in the numerical CT library, so those saved total poles cannot be uniquely separated after numerical evaluation.
5. **Generality:** only the declared reference point and fixed CT mass set have been assembled here. `AA/ZA` D6 files use `mu^(-1+2 epsilon)`, while their combined `AA_ZA` file uses `mu^(2 epsilon)`. This has no effect at `mu=1`, but must be traced before exposing arbitrary renormalization-scale input. Mass changes require regenerated CTs and matching MIs, not only a new display parameter.
6. **Requested observable:** all current values are an ordered Born interference. They do not determine independent helicity/form-factor amplitudes. A finite hard remainder also does not include real radiation or define an inclusive physical cross section.

## Shortest independent UV-only route

The installed `/home/ziyanghuang/ABISS/ABISS_beta-main/FormCalc-9.10/FormCalc.m` documents `UVDivergentPart` at lines 1294–1306 and implements it at 4608–4616. It replaces symbolic PV integrals with their UV parts and keeps a separate `Divergence=2/(4-D)` symbol. The model supplies `MassRC` and chiral `FieldRC` definitions at lines 1452–1458, plus the BFM mixing relations at 1466–1486.

1. Generate the required electron/bottom two-point and vertex objects with the same model. Keep symbolic PV integrals and mass/kinematic dependence; do not reduce scaleless on-shell integrals to zero before separating UV from IR.
2. Apply `UVDivergentPart` to the symbolic self-energy-derived CTs and actual bare vertex expressions, retaining `Divergence` as an independent UV marker. If necessary use a nonexceptional off-shell momentum to avoid conflating the IR limit; UV coefficients are then compared before that limit. Match normalization against the already checked raw scalar convention.
3. Compare bare-plus-CT UV coefficients per chiral structure, without subtracting the IR operator in this test. The on-shell numerical Laurent constants cannot serve as a substitute for the symbolic UV-only rules.
4. Separately verify the CMS field-conjugation and PRTS choices above, then reproduce the total stored pole and existing finite interference as a regression check. The following experiment implements the vertex portion of this route, without asserting the remaining coverage conditions.

## Executed independent EW vertex UV check

`fixtures/bbbar_ew_uv/probe.wls`, driven by `scripts/bbbar_ew_uv_probe.py`, independently generates the BFM EW triangle diagrams with FeynArts and evaluates native FormCalc chiral D-dimensional spinor chains. Gluons and electron Yukawa field points are excluded for this declared EW, massless-external-electron subset. There are no vacuum-polarization loops in this triangle test, so its electron massless limit does not delete the internal vacuum masses retained by the separate self-energy calculation.

It generates **29 loop diagrams** and **four background gamma/Z vertex CT diagrams**. The actual loop propagators partition these into **22 bottom** and **seven electron** diagrams; the CT field symbols partition the CTs into two per external current. `FieldRC` independently derives bottom and electron self-energy expressions from six and three diagrams respectively. `UVDivergentPart` extracts only their UV coefficients, with a distinct `Divergence` marker. The numerical CT library and IR operator are never read.

After expanding FormCalc abbreviations before changing process, the test inserts the corresponding left/right `delta Z_UV` into the native CT vertices and compares uncontracted amplitudes. Both bottom and electron UV residuals are **exactly zero individually**, as is their sum. Omitting field CTs leaves a nonzero UV expression. For example the independently generated electron coefficients are

```text
delta Z_e,L^UV = -Alfa Divergence/(4 Pi)
                  (gAl^2 + gZlL^2 + gWlN gWNl)
delta Z_e,R^UV = -Alfa Divergence/(4 Pi) (gAl^2 + gZlR^2).
```

Run `bbbar-ew-uv-20261031-b` passed **11/11 checks**, adapter **19.976415 seconds**, worker **20.265561 seconds**, CPU100. Authoritative report:

```text
/mnt/WG1/ziyanghuang/agent_build/experiments/bbbar_v1_20261031/ew_uv_b/report.json
```

Its `work/` preserves FeynArts insertions/amplitudes, native form factors, expanded UV/CT expressions, independent field UV constants and individual zero residuals. The first seven-check aggregate test is preserved as `ew_uv_a`; `ew_uv_b` adds individual-current cancellation and graph-partition checks.

This establishes an independent **fresh symbolic EW vertex UV cancellation**, not merely renormalized total-pole/IR consistency. It uses real symbolic masses; analytic continuation of UV relations must retain a consistent CMS field convention. It does not establish finite FormCalc/Kreimer matching, remedy the separate conjugation issue, test box UV or replace the neutral self-energy/parameter-CT calculation. The full-NLO coverage verdict therefore remains pending.

## A conversion interface that preserves the current result

No output convention is chosen on the user's behalf. A small derived-view interface can accept:

```json
{
  "source_report": "combined_b/report.json",
  "output_convention": "ordered_fixed_colour",
  "alpha_em": null,
  "alpha_s": null,
  "hadronic_delta_alpha_over_alpha": null
}
```

Allowed views would be `ordered_fixed_colour`, `two_re_fixed_colour`, and `two_re_colour_summed`. The current default preserves the complex ordered coefficients. For real couplings in the inherited charge scheme, set `EL^2=4 Pi alpha_em`, `GS^2=4 Pi alpha_s`. The colour-summed virtual interference would be

```text
3 * 2 Re[ (4 Pi alpha_em)^2 (4 Pi alpha_s) C_QCD
          + (4 Pi alpha_em)^3 (C_EW + C_had * H) ],
H = DeltaAlpha_had^(5)/alpha.
```

Initial-spin averaging is already included; do not divide by four again. The factor three is a final-colour sum for this already computed SU(3) result, not a free `Nc` parameter changing the internal group theory. Null couplings/hadronic input retain symbolic factors. Supplying numerical couplings requires their actual values and matching scheme/scale; changing the fixed scale or masses is not a display conversion. None of these views reconstructs helicity amplitudes. A differential cross section would additionally require an explicitly requested phase-space convention and is outside this proposed display conversion.
