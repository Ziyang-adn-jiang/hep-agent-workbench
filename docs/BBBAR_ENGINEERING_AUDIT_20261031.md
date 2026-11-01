# bbbar one-loop engineering audit — 2026-10-31

This is an inventory and implementation plan, not a fresh scientific validation. The remote paths below were read on 2026-10-31 after SSH was restored. No science calculation was started during the inventory. All new server output must remain under `/mnt/WG1/ziyanghuang/agent_build`.

## Findings in priority order

1. **Reuse the original one-loop coefficient files and same-point masters first.** Most original NLO components exist and are small. A baseline sector pole table at `s=6561, t=-956` can be assembled without redoing their IBP or master-integral calculation. This provides a reference for new full-amplitude work.
2. **The first shallow inventory missed existing nested NLO results; this is corrected.** `NLO/se/se1L/VV/{VVeL,VVnoeL}/result_dim{4,6}.m` and `NLO/combinations/se+vtx/se1LCT+vtx1LCT/VV1LCT+ee1LCT/result_dim4.m` exist, with April 2026 timestamps. The initial scan checked their parent directories and incorrectly called them empty. `combined_b` uses the independently generated self-energy instead, so this discovery does not create double counting. The direct original-NLO crosscheck and remaining coverage limits are recorded in `BBBAR_COVERAGE_AUDIT_20261031.md`.
3. **The saved `result_dim*.m` are Born interference components, not the full spinor amplitude.** The upstream production `10_ampsquare_export.wl` uses `AmpSquare[ampLoop,ampBorn,MeanOverInitialState->True,ColourAlgebra->True]`. A finite complex ordered interference does not determine all helicity/form-factor amplitudes. The full-amplitude target still needs uncontracted generation/projection and independent checks.
4. **There is a genuine older QCD/QED bridge to reuse for crosschecks.** It has real raw amplitudes, CT input, IBP/AMFlow results and soft-pole checks. Its complete QED ISR/initial-final subtraction and full EW amplitude are not implemented. Some README summaries are stale and one QED color prescription conflicts with the updated FSR branch.
5. **Current web profile assumptions are top-specific.** Changing only the process label or mass is insufficient: the hardcoded dimensionless-energy domain rejects a typical bbbar Z-pole point, and its two-master bare-vertex transport adapter is not a general one-loop solver.

## Original NLO coefficient coverage

Root: `/mnt/WG1/j.fagnoni/EW_QCD_BFM_WORK`.

| Contribution | Existing files | Interpretation / limitation |
|---|---|---|
| Born | `born/result_dim4.m` | Gamma/Z spin-averaged ordered squared expression; retains epsilon dependence. |
| Bottom QCD vertex | `NLO/vtx/vtx1L/bbg/result_dim{4,6}.m` | Bare QCD vertex interference. |
| Bottom EW vertex | `NLO/vtx/vtx1L/bbV+S/result_dim{4,6}.m` | Combined EW vertex; separate `bbA`, `bbZ`, `bbNS`, `bbCS`, `bbW` also exist; do not sum the combined and its pieces. |
| Electron EW vertex | `NLO/vtx/vtx1L/eeV/result_dim{4,6}.m` | Requires massless, one-heavy-mass bubble/triangle masters beyond the bottom-vertex set. |
| EW boxes | `NLO/box/box1L/{AA_ZA,ZZ,WW}/result_dim{4,6}.m` | AA and ZA separately also exist; avoid double counting. |
| Bottom field CT | `NLO/vtx/vtx1LCT/bb1LCT/result_dim4.m` | Contains `dZfL1[4,3,3]`, `dZfR1[4,3,3]`. |
| Electron field CT | `NLO/vtx/vtx1LCT/ee1LCT/result_dim4.m` | Contains `dZfL1[2,1,1]`, `dZfR1[2,1,1]`. |
| Neutral propagator/parameter CT | `NLO/se/se1LCT/VV1LCT/result_dim4.m` | Contains `dZe1`, `dSWsq1`, `dMZsq1`; does not supply the missing bare self-energy. |
| Bare neutral self-energy | `NLO/se/se1L/VV/{VVeL,VVnoeL}/result_dim{4,6}.m` | Found by the corrected nested scan; not added on top of fresh self-energy. |
| Combined neutral/electron CT | `NLO/combinations/se+vtx/se1LCT+vtx1LCT/VV1LCT+ee1LCT/result_dim4.m` | Exists; equals the two separately used CT sources symbolically. Not an additional term. |

The NLO tree did not contain raw `OneLoopAmplitudes.m`, `BornAmplitudes.m`, or generation scripts in the bounded scan. The NNLO self-energy run has a misleading `OneLoopAmplitudes.m` filename: its `00_generate_amplitudes.wl` explicitly calls `CreateTopologies[2,...]`.

## Same-point master inputs and CT library

All ten following master files exist, each roughly 5–34 KB:

```text
/mnt/WG1/j.fagnoni/AMFlow/NNLO/
  box/box1L1LCT/{AA1LCT_ZA1LCT,ZZ1LCT,WW1LCT}/
    s_6561_t_minus_956/{masters,masters_dim6}/MIs_rep.m
  vtx/vtx1L1LCT/bbg+V+S1LCT/
    s_6561_t_minus_956/{masters,masters_dim6}/MIs_rep.m
  se/se1L1LCT/VV1L1LCT/
    s_6561_t_minus_956/{masters,masters_dim6}/MIs_rep.m
```

The last set contains only `box$A0$0[{0}]` and `box$A1$6[{mb|mt}]`; it is not the complete ordinary neutral self-energy or electron-vertex master set.

Additional D4 table library:
`/mnt/WG1/ziyanghuang/my_kira_project/Seasyde_result/NNLO_1L_1L/Justin_1L_result`.
Its `MANIFEST.tsv` lists 29 topologies, each 4275 points (150 BelleII + 4125 ZPole). It explicitly distinguishes independent AMFlow checks, closure/convergence, and `COMPLETENESS_ONLY`; many self-energy/vertex entries are only completeness-checked, and `checked.m` has `Verified -> False`. High stored precision is not independent physical validation.

Electron-vertex D4 families are present as `VVnoeL_A00`, `VVnoeL_A11mw`, `VVnoeL_A11mz`, `VVnoeL_A16mw`, `VVnoeL_A16mz`. Their `ZPole/s008100_c22.m` has `S->6561` and `TSkipped->True`. It is usable for an s-only master after proving that mapping; its t coordinate is not −956. For t-dependent boxes, substituting that grid point for the reference point would be wrong.

The `VVnoeL_*` provenance points to:
`/mnt/WG1/j.fagnoni/EW_QCD_BFM_WORK/NNLO/factorizable/se1L+vtx1L_vtx1LCT/VV+eeV_bb1LCT/VVnoeL+eeV_bb1LCT/masters/MIs_rep_s_1000mbsq_theta_pi_over_4.m`.
This anchor has `s=87362/5`, so it cannot be substituted directly at s6561.

Real CT library:
`/mnt/WG1/j.fagnoni/OS_CT_reps/1LCT_BFM/EW+QCD/1LCT_EW+QCD.m`.
The physics audit owns its symbol coverage and schemes. Do not substitute the local `CMS/BGF2L_QCD_QED/.../*1LCT*.m`: those contain mixed two-loop CT-insertion contributions, despite their filenames.

## Existing bridge with actual numerical reports

Root: `/mnt/WG1/ziyanghuang/my_kira_project/bridge_1L/ee_to_bb`.

| Branch | Real artifacts | Proven coverage |
|---|---|---|
| `step-1` | `self_energy/BottomQCDCounterterms.m`, `CountertermConsistencyChecks.m` | Bottom QCD self-energy and CT derivation. |
| `step-2` | `feynArts_amplitudes/{BornAmplitudes,OneLoopAmplitudes,CountertermAmplitudes}.m`; `renormalized/{UVPoleCheck,RenormalizedQCDVirtualTotal}.m` | QCD ordered Born interference with CT. |
| `step-2` IR | `ir_subtraction/CrossSectionIRRouteCheck.m`; `reports/qcd_1loop_validation_summary.md` | Actual PASS for massive-final-state QCD soft pole, tolerance 1e−20; `2 Re` pole 0.0167295885001149856806346 EL^4 GS^2 matches real-soft value. Not full complex amplitude subtraction. |
| `step-3/qed_fsr_process` | `VALIDATION_SUMMARY.md`, `renormalized/UVPoleCheck.m`, `68_qed_fsr_subtraction_diagnostic.wl` | Photon final-state subset; reported single-pole match 0.00046471079166986071335096 EL^6; excludes ISR and initial-final boxes. |
| `step-3/qed_process` | `VALIDATION_SUMMARY.md`, raw loop/CT, numerical results | Six photon diagrams and CT. Nonzero double/single poles remain; full ISR/initial-final subtraction not supplied. |

The bridge `step-2/00_generate_qcd_loop.wl` is a useful generation starting point: model `SMbgfQCD_Anglerfish_Modified`, process `{F[2,{1}],-F[2,{1}]}->{F[4,{3,o}],-F[4,{3,o}]}`, `CreateTopologies[1,2->2,ExcludeTopologies->WFCorrections]`; its `LastSelections->{V[5]}` deliberately limits it to QCD. CT generation separately excludes `WFCorrectionCTs`. It must be adapted in the new workspace, not executed in the historical directory.

The bridge documentation is inconsistent over time: top-level README says IR absent although actual QCD IR report passes. Full QED summary says residual `IndexDelta->3`; the later FSR summary says `IndexDelta->1` and identifies factor-three overcounting. The physics adapter must establish its own explicit convention from expressions, not copy a label or old PASS.

## Uncontracted local evidence

Under `/Users/slybgodh/Desktop/abiss-code/One-loop-self-energy calculation/ee-bb-1-loop/`:

- `feynArts_amplitudes/OneLoopAmplitudes.m` (76113 bytes) and `QCD/feynArts_amplitudes/OneLoopAmplitudes.m` (81593 bytes) contain real `FermionChain[DiracSpinor[...]]` and `FeynAmpDenominator` objects.
- The corresponding notebooks use `CreateTopologies[1,2->2,TrianglesOnly]`, so these are triangle subsets, not all NLO.
- Their models are older `SMbgf_Anglerfish` / `SMbgfQCD_Anglerfish`, not automatically the current Modified model.
- `BOX/feynArts_amplitudes/OneLoopAmplitudes.m` is only 73 bytes and contains the unevaluated symbol `myAmptriangleR`. It is not a usable raw-box result.
- `EE-BBct/.../OneLoopAmplitudes.m` has the same beginning/size as the ordinary triangle source; its name is not evidence of a CT amplitude.

Thus raw generation/form-factor work remains necessary for the requested finite scattering amplitude. The original numeric interference components can serve as a useful independent projection check.

## Minimal framework extension

Keep `Workflow`, `JobRunner`, checkpoints, explicit task review, retry and resource cap unchanged. Add one separate bbbar profile/adapter and a transparent source manifest.

- `compiler.py`: new discriminated input/profile with `mb_GeV`, CMS parameters and finite-remainder convention. Current `mt_GeV` domain `4.01<=s/mt²<=100` is specific to the ttbar test.
- `intent_planner.py`: add explicit `one_loop_qcd_ew_virtual` capability and bbbar process/final state. Unsupported full amplitudes must remain `NEEDS_CAPABILITY` until the corresponding adapter is implemented and checked.
- `web_service.py`: aggregate actual plan stages rather than the global six-stage ttbar `STAGES`; result summary must name `ordered_interference` versus `amplitude/form_factors` unambiguously.
- Preserve exact string kinematics and input-dependent source matching. A changed point/scheme requires a new run; only proven s-only masters can reuse a same-s table at different t.
- First runnable baseline candidate: source/input audit → per-sector raw and CT Laurent table → missing self-energy insertion → Ward/UV review gate → explicitly defined IR finite remainder → independent projection comparison → final human review. The initial baseline may remain incomplete and must report the missing neutral self-energy/full-amplitude capabilities directly.

No generic new plugin framework, scheduler, graph database, or mass-renaming layer is needed for this extension.

## New baseline execution after frontend v2 became usable

The new scoped adapter was executed through JobRunner, pinned to logical CPU100, under the workspace write confinement. It only read archived scientific inputs.

- Adapter: `scripts/bbbar_baseline_probe.py` and `fixtures/bbbar_one_loop/baseline.wls`.
- First run `bbbar-baseline-20261031-a`: failed correctly because the CT replacement introduced fresh external `SUNT`/`IndexDelta` after the colour projection. All master coverage and D6 analytic-residue checks passed. Its failure evidence is preserved.
- Corrected run `bbbar-baseline-20261031-b`: **SUCCEEDED**, adapter 10.754677 seconds, worker 10.984593 seconds, **72/72 checks passed**. Only the replacement order was corrected; the inherited fixed-colour convention was unchanged.
- Report: `/mnt/WG1/ziyanghuang/agent_build/experiments/bbbar_v1_20261031/baseline_b/report.json`.
- Scientific data: `work/sector_series.m`, `work/dimension_series.m`, `work/baseline.json` and `work/source_manifest.json` in the same run.
- Coverage: ten archived sectors, eleven nonzero Born/QCD/EW coupling channels; coefficients epsilon^-2, epsilon^-1 and epsilon^0. These checks verify numerical evaluability and input coverage, not Ward/UV/IR cancellation or full-amplitude accuracy.

Electron-vertex D6 is evaluated only through its required UV residue, with an explicit check that each coefficient vanishes at epsilon=0. `fixtures/bbbar_one_loop/eev_dim6_pole_rules.wl` independently derives the four residues and the adapter compares them against the original different-point boundary. It computes `sum c_i'(0) * residue_i`; it does not manufacture missing finite master coefficients.

At this inherited reference point, the Born coefficient is 3.6577234747999935686307574144 multiplying EL^4. The QCD raw-plus-bottom-field-CT single pole is approximately `(0.30408211200929455 - 0.19405103913102361 I) EL^4 GS^2`. The EW double pole is entirely in the electron bare vertex, approximately `-0.046325608987887498 EL^6`. These values have been passed to the independent IR audit, not declared cancelled. The neutral-parameter CT finite term retains a separate coefficient `0.29107238573884132 EL^6` of the still unspecified `DeltaAlpha_had^(5)/alpha` input.

## Independent IR comparison and negative controls

After the baseline, `scripts/bbbar_ir_check.py` and `fixtures/bbbar_one_loop/ir_check.wls` consumed its actual series and the independently derived `ir_operator.wl`. The original Born was re-read with its full epsilon polynomial; its epsilon^2 coefficient is genuinely zero. Operator orientation follows the original `AmpSquare[loop,Born]` order, with no phase fit.

Job `bbbar-ir-check-20261031-a` succeeded on CPU100: adapter 8.586300 seconds, **6/6 checks passed**. Report: `/mnt/WG1/ziyanghuang/agent_build/experiments/bbbar_v1_20261031/ir_check_a/report.json`.

- QCD loop plus CT matches the independent complex IR poles. The epsilon^-2 residual is zero and epsilon^-1 residual is a precision-carrying numerical zero with Wolfram absolute accuracy about 56.5. This is a joint pole-consistency result; it does not independently tag UV versus IR or establish 56 physical digits.
- In the explicitly defined minimal-poles scheme, the QCD finite **ordered interference** is `(-0.5258342034199846503025011 + 1.0333985403798352533658461 I) EL^4 GS^2`. It is not a helicity amplitude or inclusive cross section.
- Omitting the CT leaves a detectable epsilon^-1 residual `+0.09265121797577499553 EL^4 GS^2`.
- Reversing the IR subtraction sign leaves `(0.60816422401858909442 - 0.38810207826204721913 I) EL^4 GS^2`.
- The incomplete EW sum agrees with the universal double pole. Its single-pole residual is `(2.45268158493556542141 + 0.38794067080685634385 I) EL^6`, equal to the saved neutral-parameter CT pole. The missing bare neutral self-energy must be computed independently; the residual is a comparison target, not an input from which to construct that missing term.

The new scripts remain explicit that complete EW, independent UV-only proof, final scientific approval, and full helicity amplitudes are unavailable at this stage.

## Expanded same-point source inventory and self-energy integrator QA

A further provenance-directed read found the complete ordinary self-energy/electron-vertex master set at the exact target point:

```text
/mnt/WG1/j.fagnoni/AMFlow/NNLO/factorizable/se1L+vtx1L_vtx1LCT/
  VV+eeV_bb1LCT/VVnoeL+eeV_bb1LCT/s_6561_t_minus_956/
    masters/MIs_rep.m       (30385 bytes)
    masters_dim6/MIs_rep.m  (31111 bytes)
```

This supersedes the earlier inventory limitation about availability of additional same-point electron-vertex masters. The already completed baseline used valid same-s transported D4 values and independently derived D6 residues; the newly located files provide a direct original-AMFlow crosscheck and a simpler source for future adapters.

The corresponding original `EW_QCD_BFM_WORK/NNLO/factorizable/.../VVnoeL+eeV_bb1LCT/result_dim4.m` (840579 bytes) and `result_dim6.m` (20432 bytes) exist. D4 contains more than bottom field constants: `dMWsq1`, `dMf1[4,3]`, `dSWsq1`, `dZH1`, `dZe1` occur as well as bottom `dZfL/R1`. D6 contains only bottom `dZfL/R1`. Extracting a bare one-loop result by simply dividing the entire factorizable expression by a field CT is therefore not justified. No uncontracted raw amplitude file was found in that contribution directory.

`bbbar-se-reference-20261031-a` tested the independent self-energy reference integrator against these actual original AMFlow numbers, at `s=6561`:

- Source code under test: `fixtures/bbbar_selfenergy/integrate_reference.wl`, unchanged by the QA author.
- QA driver: `scripts/bbbar_se_reference_check.py`; fixture `fixtures/bbbar_selfenergy/reference_check.wls`.
- Four mass groups: massless, equal bottom masses, equal complex W masses, and mixed real Higgs/complex Z masses.
- Both D=4−2epsilon and D=6−2epsilon.
- **32 scalar comparisons**: bubble and available tadpole coefficients at epsilon^-1 and epsilon^0, against same-point original AMFlow. All passed the scaled-error criterion 1e−30; their residuals were precision-limited numerical zeros at about the 70-digit stored source precision. This is agreement with those inputs, not a claim of an independently certified 70-digit amplitude.
- **32 tensor denominator checks**: vector and trace identities at epsilon^-1 and epsilon^0. Largest displayed nonzero scaled residual was approximately 2.63e−78.
- **Two negative controls**: the opposite massless logarithm branch and opposite raw measure sign were both rejected.
- **66/66 total checks passed**, adapter 4.917533 seconds, worker 5.092005 seconds, CPU100.

Report: `/mnt/WG1/ziyanghuang/agent_build/experiments/bbbar_v1_20261031/se_reference_a/report.json`. `work/reference_values.m` preserves the computed tensor coefficients and log moments. This verifies raw integration measure/sign/branch and identities; it does not verify completeness of generated diagrams or a full BFM Ward identity.

## Independent archived self-energy extraction

The factorizable extraction was subsequently executed with an explicit algebraic prerequisite, rather than dividing an expression by an assumed CT normalization:

1. `Together[bottom_field_CT /. {dZL->1,dZR->1} - Born]` is **exactly zero** using the original NLO files, before numerical substitution. No half-factor or fitted multiplier was introduced.
2. For each archived D4/D6 `VVnoeL+eeV_bb1LCT` and `VVeL_bb1LCT` expression, other CTs were set to zero and the coefficients of left/right bottom field constants were extracted independently. Subtracting those two linear terms left exact zero.
3. Both chiral coefficients were evaluated with original same-point AMFlow masters and inherited couplings/measure. The two archive sectors were summed, then the independently archived electron vertex was subtracted.
4. The freshly generated self-energy result and its target pole were never read by this extraction.

Job `bbbar-factored-20261031-a`: **16/16 checks passed**, adapter 26.105791 seconds, CPU100. Script `scripts/bbbar_factored_crosscheck.py`; fixture `fixtures/bbbar_one_loop/factored_crosscheck.wls`.

The extracted bare neutral self-energy **ordered interference**, after removing EL^6, is:

```text
epsilon^-2:  precision-limited zero (~58.6 absolute accuracy)
epsilon^-1: -2.45268158493556542141077405960907457684
             -0.38794067080685634384997738498566701923 I
epsilon^0:  26.76740426998545373727268241304717882407
             +7.92187118405806057456346983313734004413 I
```

This supplies the previously missing archived comparison target; its pole independently has the sign needed by the incomplete EW sum. It remains an interference-level reconstruction, not a complete spinor-amplitude reconstruction.

Report: `/mnt/WG1/ziyanghuang/agent_build/experiments/bbbar_v1_20261031/factored_a/report.json`. Its `work/extracted_selfenergy.m` retains the separate dimension/chiral source pieces and exposes `ExtractedSelfEnergyCoefficientEL6` for comparison with fresh generation.

## Complete ordered-interference assembly and source-precision diagnosis

The fresh neutral self-energy was independently generated and integrated under `experiments/goal_5h_20261031/selfenergy-integrate-a1/`. The combined check consumes its `report.json` and `selfenergy_series.m`, the archived baseline, and the independent factorizable extraction. It replaces the baseline electron-vertex master inputs with the complete native same-point AMFlow set identified above; it does not overwrite any previous result or source table.

The final authoritative run is **`bbbar-combined-20261031-b`**, with **22/22 checks passed**, adapter **6.812078 seconds**, worker **7.026325 seconds**, on CPU100. Its report is:

```text
/mnt/WG1/ziyanghuang/agent_build/experiments/bbbar_v1_20261031/combined_b/report.json
```

`work/combined_check.json` records the mathematical comparisons and effective input provenance. `work/combined_series.m` preserves the fresh and both factorizable self-energy versions, original/native electron vertices, QCD/EW renormalized expressions, both minimal-pole remainders, and the neutral self-energy-plus-CT subset. The driver and fixture are `scripts/bbbar_combined_check.py` and `fixtures/bbbar_one_loop/combined_check.wls`.

### Why the initial finite comparison stopped at approximately 24 digits

Fresh versus archived-extraction self-energy initially agreed to **24.6212085 digits** in its finite coefficient: absolute difference `6.6777460260e-24`, scaled difference `2.3921670233e-25`. The discrepancy was entirely D4; D6 was already a precision-limited numerical zero.

The final check reconstructs the original baseline's ordered replacement list and records the **first effective source** of every electron-vertex master. Twenty-four differing epsilon coefficients come from these four transported table files:

```text
/mnt/WG1/ziyanghuang/my_kira_project/Seasyde_result/NNLO_1L_1L/
  Justin_1L_result/results/VVnoeL_A11mw/ZPole/s008100_c22.m
  Justin_1L_result/results/VVnoeL_A11mz/ZPole/s008100_c22.m
  Justin_1L_result/results/VVnoeL_A16mw/ZPole/s008100_c22.m
  Justin_1L_result/results/VVnoeL_A16mz/ZPole/s008100_c22.m
```

Their stored Wolfram precision is approximately **300 digits**, while comparison with the direct same-point AMFlow values exposes differences at roughly `1e-24` to `1e-28` in the checked coefficients. This is an observed numerical source discrepancy, not evidence that two original AMFlow boundary libraries disagree. The comparison does not determine which earlier transport operation caused it.

Re-evaluating the full electron vertex changes its finite coefficient by approximately `-6.6622247671e-24 + 4.5503092270e-25 I`, which quantitatively explains the entire self-energy comparison difference. With the same native electron-vertex source on both sides, fresh versus factorizable self-energy becomes a precision-limited zero: absolute `0``53.6988`, scaled `0``55.1447`. Source matching includes the same-s dependence of these masters; no different-t value of a t-dependent master was substituted.

The original and native electron vertices agree to **23.4424325 digits**, comfortably passing the explicit **15 target digits plus 5 guard digits**, scaled error `<1e-20`, for this comparison. Stored precision alone is not the acceptance test. The direct scalar integrals' measure and branch were independently checked against the reference integrator in the 66-check QA above. The final `combined_b` provenance diagnosis supersedes the preliminary attribution in `combined_a`; the two runs' QCD/EW scientific result objects are identical.

### Finite values and cancellation evidence

At `s=6561 GeV^2`, `t=-956 GeV^2`, `mu=1 GeV`, the strict **minimal Laurent IR-poles convention**, using the full d-dimensional Born expression and the recorded S-epsilon convention, gives:

```text
QCD finite / (EL^4 GS^2)
  = -0.52583420341998465030250109754731336
    +1.03339854037983525336584610623935367 I

EW finite / EL^6
  = -2.56379808675539985941086859980991144
    -1.19790871803843107377386750211857695 I
    +0.29107238573884131984113422100170635 (DeltaAlpha_had^(5)/alpha)
```

These are the **ordered `A1 A0*` Born interferences**, with initial spins averaged and fixed external colour. No factor `Nc` or `2 Re` is included. The hadronic input remains symbolic. Extra displayed digits identify reproducible outputs; they do not establish a 35-digit complete physical result.

- The neutral off-shell self-energy plus neutral parameter CT has zero double pole and a precision-limited single-pole residual `0``57.0484`. This is the separately checked UV cancellation subset.
- The complete renormalized QCD ordered interference matches the independent IR operator; its single-pole residual is `0``56.4970`.
- The complete renormalized EW ordered interference matches the independent IR double and single poles, with residuals `0``58.3542` and `0``54.8052`.
- Removing the neutral self-energy leaves the nonzero EW single pole `2.45268158493556542141 + 0.38794067080685634385 I`.
- Removing CTs leaves `-2.18900396210280681731 - 0.38349859726402208821 I`. Both negative controls are rejected.

Precision-carrying numerical zeros record the arithmetic limit, not independently established physical digits. Vertex UV/IR agreement is a joint renormalized pole check; the report does not promote it to a separate proof of every UV subgraph. A full BFM Ward check, helicity/form-factor amplitudes, and final human scientific approval remain outstanding. The report explicitly retains `scientific_acceptance=false` and `full_helicity_amplitude_available=false`.
