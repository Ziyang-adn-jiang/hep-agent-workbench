# One physical graph across the ABISS-to-Kira adapter

This experiment follows the **same generated one-loop object** from a FeynArts amplitude to a Kira reduction and back into ABISS: the bare QCD correction to the top photon vertex in `e- e+ -> t tbar`, interfered with the photon Born graph. It is deliberately one vertex graph at a fixed, equal top/antitop external colour. It is not the complete one-loop amplitude and includes no counterterms.

## Concrete selection

- Process: `{F[2,{1}],-F[2,{1}]} -> {F[3,{3,1}],-F[3,{3,1}]}`.
- Model: the copied project model `SMbgfQCD_Anglerfish_Modified`, generic model `Lorentzbgf`.
- Born selection: background photon `V[10]`.
- One-loop topology selection: `ExcludeTopologies -> Loops[Except[3]]`, the installed FeynArts definition of `TrianglesOnly`.
- One-loop field selection: `LastSelections -> {V[5],V[10]}`. FeynArts documents this as fields that must appear, so both a gluon and background photon are required.
- Gauge parameter: 1. Electron mass: 0. Both external top legs have mass `mt`.
- The job must generate exactly one loop amplitude and one Born amplitude. It fails rather than arbitrarily taking the first diagram if the selection changes.

The process and kinematics are symbolic in `s`, `t`, and `mt`; no numerical phase-space point or finite-epsilon sampling is needed for this adapter experiment.

## Native path reused

The old scripts under `/home/ziyanghuang/my_kira_project/Script_package_make/ABISS_part/abiss_auto` establish the native sequence. The probe calls the same package interfaces in a fresh run directory:

1. `SquareAndSave` forms and saves the actual loop–Born interference.
2. `ComputeDimRemAndSave` separates the `dim4`, `dim6`, and `dim8` channels. Even channels expected to vanish are checked and retained.
3. `CompleteIntegralFamilies` starts from the old recommended empty one-loop seed (`userLoopMomenta={q1}`, no predefined families), then identifies the family from the generated propagators.
4. `ShiftAndSave` and `GenerateAndSaveKiraInput` produce the native scalar-integral expression and requested integral list.
5. `GenerateKiraRun[ExplicitMasses -> True]` generates the actual Kira configuration, reduction job and export job.
6. The installed Kira executable runs those generated jobs with one thread.
7. A fresh Wolfram process uses `ImportExplicitRules` and `SaveResult[ExplicitMasses -> True]` to export native coefficient/master vectors, then reconstructs this graph from those vectors.

The old wrappers' parallel kernels, broad directory deletion, amplitude-index defaults, counterterm solvers and production submissions are not invoked. The fresh run owns its complete output subtree; installed originals remain read-only.

## What is checked

Before Kira runs, each ABISS scalar-integral expression is inverted using **ABISS's generated propagator list, mass slots and integral exponents**. The resulting rational integrand must exactly equal the corresponding shifted ABISS expression. This checks that the actual numerator, mass-slot ordering, denominator powers and family mapping survive the export. It does not compare an IBP relation pointwise at the integrand level: that would be mathematically incorrect.

After Kira runs, the probe requires a nonempty real Mathematica export, nontrivial reduction rules, coverage of every requested integral, closure of all three dimensional channels on the exported master basis, and fewer remaining masters than original targets. The native ABISS import is used; the Kira result is not replaced by a hand-written rule.

These are scientific representation and adapter checks. They do not independently prove every Kira IBP relation or evaluate the loop amplitude numerically. No ultraviolet/infrared cancellation, physical colour-summed cross section, full one-loop result or two-loop result is claimed.

Kira reduction coefficients retain a generic dimension `d`. At later numerical evaluation it must be set to `4-2 eps`, `6-2 eps`, or `8-2 eps` for the corresponding channel; the adapter check itself does not evaluate these integrals.

## Running and inspecting

Run through the existing confined worker, with one CPU and an outer timeout:

The following is a **JobRunner submission argv example**, shown across lines
with the workspace as its working directory. The probe script does not create
a guarded worker or install confinement itself.

```text
.venv/bin/python -B scripts/one_loop_adapter_probe.py
  --root /mnt/WG1/ziyanghuang/agent_build
  --output runs/one_loop_adapter_NEW_RUN
```

The output path must not already exist. The script uses the copied `vendor/Abiss/Abiss.m`, the installed Kira/Fermat binaries already exercised by the earlier solver probe, and the existing Wolfram executable. `HOME` and `CODEX_HOME` stay unchanged. Temporary paths stay in the run directory; the parent worker enforces the filesystem write boundary and CPU limit for all descendants.

The top-level `report.json` links both generation and reduction evidence. Under `generated/` are:

- `born_feynarts.m`, `loop_feynarts.m`: freshly generated amplitudes.
- `interferences/`, `kira_input/`: native intermediate representations, including zero dimensional channels.
- `input/integral_families.m`: the family found by ABISS itself.
- `generated_targets.m`, `scalar_integrals.m`: integrals actually requested by the graph.
- `kira_run/`: generated configurations and actual Kira outputs/logs.
- `generation_report.json`, `reduction_report.json`: exact roundtrip and import/closure checks.
- `reduced_dim4.m`, `reduced_dim6.m`, `reduced_dim8.m`: the graph after native Kira-rule import.
- `coefficients/dim*/`: native `SaveResult` coefficient vectors and their ordered master lists.

An exit code alone is insufficient. Both scientific subreports and the top-level `passed` field must be true. Failed runs are retained as evidence; an incomplete or timed-out graph is never reported as a completed calculation.

## First-run findings

Run `one_loop_adapter_20261030_a` generated exactly one loop graph and one Born graph. ABISS found 15 scalar integrals in one family; all three dimensional channels passed exact exponent/propagator roundtrips. The `dim6` and `dim8` channels were zero for this graph. Real Kira reduction and export succeeded in approximately 3.35 and 1.07 seconds and reduced the 15 targets to two masters.

The overall run correctly failed at coefficient re-import. `ImportExplicitRules` had imported rules with the actual `{mt}` mass, while the installed `ApplyRules` helper first rewrites masses to generic `{m1}` placeholders. Those expressions therefore did not match. The existing coefficient-export script instead uses `SaveResult[ExplicitMasses -> True]`, whose explicit-mass branch applies the imported rules directly. The probe now uses that native interface and checks that its written coefficient/master vectors reconstruct the result of the actual Kira rules exactly. No Kira coefficients or ABISS package sources are rewritten.

The first run also exposed metadata-copy warnings when ABISS tried to preserve original interference files. The write guard intentionally blocks metadata mutation. The fixture now preserves the pre-dimension-split and pre-shift files with explicit binary reads/writes, checks byte-for-byte equality, and calls the native operations with `Overwrite -> True` to skip their internal backup copies. All preserved files remain inside this fresh experiment; the guard stays enabled.

## Observed successful run

Run `one_loop_adapter_20261030_b` completed the complete chain in **50.876 seconds** on one CPU. Its seven generation checks and ten reduction/import checks all passed:

- One real QCD vertex graph and one photon Born graph were generated.
- ABISS detected `box$A1$6` and requested 15 scalar integrals. The four-denominator family contains the auxiliary denominator needed for the vertex numerator; this is not a claim that the selected Feynman graph is a box.
- All dimensional-channel export/inverse-propagator residuals were exactly zero. `dim6` and `dim8` were zero for this selected graph.
- Real Kira produced 13 nontrivial rules and a two-master basis.
- Native explicit-mass coefficient export reconstructed the actual Kira reduction with exact zero residual in each channel and no unresolved target integrals.
- Four pre-operation snapshots were preserved with exact byte equality.

The two resulting masters are `userIntegral[box$A1$6,{mt},0,1,0,0]` and `userIntegral[box$A1$6,{mt},0,1,1,0]`. The original failed run remains separate. Successful evidence is under `/mnt/WG1/ziyanghuang/agent_build/runs/one_loop_adapter_20261030_b/`.
