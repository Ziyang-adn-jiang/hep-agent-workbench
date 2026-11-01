# Massless open-electron neutral Ward acceptance, 2026-10-31

This independent probe closes the neutral background-photon/background-Z vertex–selfenergy identities for the **actual complete generated one-loop open-electron graph sets**, together with their local CMS field-counterterm identities. It does not alter the electron masses in closed vacuum-polarization loops, and it does not prove the gauge-parameter independence of the complete scattering amplitude.

## Actual acceptance and reproducible chain

All paths below are relative to `/mnt/WG1/ziyanghuang/agent_build`.

| Stage | Output | Result | Wolfram-stage seconds |
|---|---|---|---:|
| Fresh generation | `experiments/goal_5h_20261031/lepton-ward-a1` | PASS | 8.934 |
| Off-shell operator projection | `experiments/goal_5h_20261031/lepton-ward-project-a2` | PASS | 9.243 |
| Exact denominator reduction and Ward checks | `experiments/goal_5h_20261031/lepton-ward-reduce-a1` | **77/77 PASS** | 41.204 |

The complete process was run on CPU100 through the confined JobRunner; these times describe the inner Wolfram stages, not deployment or total orchestration. Files outside `agent_build` were read only.

Frozen source files:

- `fixtures/lepton_ward/generate.wls`
- `fixtures/lepton_ward/project.wls`
- `fixtures/lepton_ward/reduce.wls`
- `scripts/lepton_ward.py`

CLI, each through JobRunner with a fresh output directory and a 300-second outer timeout:

```text
python scripts/lepton_ward.py --root ROOT --output GEN --stage generate
python scripts/lepton_ward.py --root ROOT --output PROJECT --stage project --source GEN/work
python scripts/lepton_ward.py --root ROOT --output REDUCE --stage reduce --source PROJECT/work
```

Each stage writes `OUTPUT/STAGE_report.json`; its mathematical evidence is under `OUTPUT/work/STAGE_report.json`. Final exact expressions, including the nonzero controls, are in `REDUCE/work/lepton_ward_exact_evidence.m`; all diagram-level reductions are in `reduced_diagrams.m`.

## Why an off-shell check is used

With massless external on-shell electrons, a longitudinal neutral current can vanish diagram by diagram simply because its open Dirac operator is made of external slash momenta. Deleting a required W graph may therefore leave an on-shell zero. That would be a weak completeness test.

Instead, the loop mass/Yukawa limit is consistently `ME=ME2=0`, with `dMf1[2,1]=0`, while the amputated external operators are kept off shell:

\[
q=p_2+p_3,\quad q^2=s,\quad p_2^2=x,\quad p_3^2=y.
\]

The four chiral structures `slash(p2) PL`, `slash(p2) PR`, `slash(p3) PL`, `slash(p3) PR` span this open massless neutral operator. The actual trace Gram matrix is checked exactly against

\[
G=\begin{pmatrix}
0&2x&0&2r\\2x&0&2r&0\\0&2r&0&2y\\2r&0&2y&0
\end{pmatrix},\qquad r=(s-x-y)/2,
\]

whose generic determinant is `16 (xy-r²)²`. No physical external spinor equation is imposed in the acceptance traces.

## Actual generated inputs and exact identities

The model is `SMbgfQCD_Anglerfish_Modified`, generic model `Lorentzbgf`, quantum gauge `xi=1`. Complete 1PI graph selection gives:

| Object | Before strict massless limit | Nonzero after zero-factor chain multilinearity |
|---|---:|---:|
| Ahat electron vertex | 6 | 3 |
| Zhat electron vertex | 14 | 4 |
| chihat electron vertex | 10 | 0 |
| Electron selfenergy | 6 | 3 |

A local CT object is generated for each vertex and selfenergy. Original massive expressions are retained next to the massless versions, so the chiral limit is inspectable.

Using the actual extracted amplitude signs and the model coupling definitions, the accepted open-operator identities are

\[
q\cdot V_A+e g_{Al}[S(p_2)-S(-p_3)]=0,
\]
\[
q\cdot V_Z+e\{S(p_2)(g_LP_L+g_RP_R)
 -(g_RP_L+g_LP_R)S(-p_3)\}=0,
\qquad V_\chi=0.
\]

The chiral charge matrices are inserted into the actual selfenergy chains before tracing. Each A and Z residual is exactly `{0,0,0,0}`. The actual chi amplitudes vanish as **full operators**, not only under the four chosen trace projectors.

The reducer integrates loop scalar products by exact denominator identities. Scalar tadpoles, bubbles and any individual scalar triangle coefficients remain symbolic; no Ward identity is used as a replacement rule and no numerical cancellation threshold is involved. Different off-shell legs are not incorrectly identified by an equal-leg triangle symmetry. All 54 projected bare vertex/charge-weighted selfenergy objects have exactly absent D6/D8 remainders.

The local CMS continuation is restricted to the generated diagonal electron field constants:

```text
Conjugate[dZfL1[2,1,1]] -> dZfL1[2,1,1]
Conjugate[dZfR1[2,1,1]] -> dZfR1[2,1,1]
```

It implements the same analytic CMS two-point convention previously checked for the bottom field, without changing scattering-amplitude conjugation or the original model. All four A and all four Z CT residuals are exactly zero. No numerical electron OS CT library is reconstructed in this probe.

## Negative controls and retained failed evidence

- Deleting actual `A_bare_6` while retaining the full electron selfenergy RHS gives **two nonzero chiral residuals**.
- Deleting actual `Z_bare_9` and `Z_bare_14` gives **two nonzero residuals**. These are identified from the generated W/neutrino sectors, not invented test terms.
- Leaving the original Hermitian conjugation on diagonal field CTs gives **four nonzero components for each A/Z identity** before the isolated CMS continuation.
- `lepton-ward-project-a1` is retained as a failed inspector attempt. FeynArts leaves products such as `FermionChain[...,0,...]` unevaluated after `ME->0`; the traces were already zero, but a literal whole-expression comparison failed. Attempt a2 applies the exact multilinearity rule “a chain with a zero factor is zero.” No numerical tolerance or physics input changed.

## What this adds to the full scattering acceptance

The currently validated Ward nodes relevant to the neutral-current bbbar process are:

| Node | Observed scope |
|---|---|
| AA transversality | Complete charged-fermion, W, Goldstone, ghost and seagull set, symbolic bare identity; omitted-seagull control |
| AZ, Achi, AH | Complete symbolic neutral two-point zero identities |
| ZZ/Zchi/chichi | Coupled symbolic bare identities with independently generated explicit H tadpole and phase checks |
| Ahat bbbar | Full on-shell scalar/pseudoscalar projections, bottom selfenergy matching and local CMS CT check |
| Zhat/chihat bbbar | Full on-shell scalar/pseudoscalar identity, ordered axial charges, local CT and independent numerical closure |
| Ahat/Zhat/chihat ee | This stronger off-shell massless open-operator check, exact local CT consistency and omitted-W controls |

These checks do **not** establish the complete scattering amplitude's independence of the **quantum** gauge parameter. That requires either a general-xi calculation or a separate complete-amplitude comparison at different xi values, keeping boxes, selfenergies, vertices, CTs, external-state factors and tadpole conventions together. This process has no external photon/Z polarization, so replacing an external polarization by momentum is not a direct full-2→2 Ward test. No unrelated charged-current SM Ward catalog is needed merely to claim the neutral nodes above.

Full amplitude UV cancellation, predicted QED/QCD IR poles and the specified finite subtraction are separate acceptance conditions; passing them is not interchangeable with a Ward proof. In particular, a scaleless massless electron selfenergy cannot be interpreted as separately vanishing UV and IR terms.
