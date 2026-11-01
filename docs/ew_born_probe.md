# Complete neutral-current Born cross-check

This experiment extends the earlier photon-only test to the complete tree-level `e- e+ -> t tbar` neutral-current amplitude. The old accepted fixture is unchanged. The new probe generates the photon and Z amplitudes with the installed, project-modified FeynArts model and computes their ordered interferences with ABISS. It compares them to an independent calculation using explicit `4 x 4` Dirac matrices, chiral projectors, and the electroweak quantum numbers of the electron and top.

## Fixed benchmark

| Parameter | Value |
|---|---:|
| Centre-of-mass energy | 500 GeV |
| Stable top mass | 172.69 GeV |
| Z mass | 91.1876 GeV |
| Electron mass | 0 |
| Z width | 0 |
| Weak mixing parameter `sin^2(thetaW)` | 0.23122 |
| Electromagnetic coupling `e` | 1 |
| Physical angular points `cos(theta)` | -3/5, 0, +3/5 |

The angle is between the incoming electron and outgoing top in the centre-of-mass frame. All inputs are exact rationals; four-vectors may contain exact square roots. Initial spins are averaged, final spins and colours are summed. This is a fixed algebraic benchmark, not a declaration of the mass or coupling scheme for the future renormalized two-loop calculation.

For each physical point the test checks four quantities separately: `gamma_gamma`, `gamma_Z`, `Z_gamma`, and `Z_Z`, followed by their sum. Keeping both ordered mixed terms prevents an accidental factor of two in the interference from passing unnoticed. It also checks that the photon term is even under angle reversal and that the full parity-odd angular difference is nonzero and matches the independent result.

Two additional checks use the same `cos(theta)=+3/5` point with artificial Z couplings. Setting both electron and top `gL=gR=1` selects vector currents; setting `gL=1,gR=-1` selects axial currents. They isolate vector/axial normalization and massive-top trace behavior. These controls are not Standard Model predictions.

## Independence and colour treatment

`ew_born_reference.wls` constructs gamma matrices with metric `(+, -, -, -)` and `gamma5 = i gamma0 gamma1 gamma2 gamma3`. It verifies the chiral-projector algebra. The reference derives weak couplings from `Qe=-1`, `T3e=-1/2`, `Qt=2/3`, `T3t=1/2`; it does not read the generated amplitude or the project's `couplings_BGF.m` as an answer.

For a current vertex `Gamma`, the conjugate vertex is computed as `gamma0 ConjugateTranspose[Gamma] gamma0`. Electron and top traces are contracted with the metric and the real photon/Z propagators. This supplies an independent implementation of the chiral, mass and interference structure.

The ABISS side explicitly generates all nine external top/antitop colour pairs. Each diagonal pair must contain one photon and one Z diagram; each off-diagonal pair must have none. The squared contributions are added after generation. No factor of `Nc` is fitted to the result. This avoids conflating a fixed-colour amplitude with a colour-summed observable.

The old `1LTEST.abiss` explicitly used fixed, equal external colour labels and separately specified `loop_and_real_soft_qcd = nc cf`, `nc=3`, `cf=4/3`. Consequently the colour normalization discovered in the earlier Born probe is a convention that must be tracked, not evidence that the old bbbar calculation omitted a factor.

## Execution and evidence

Run `fixtures/ew_born_probe.wls` through the existing confined worker with the same environment as the earlier Born test:

```text
HEP_AGENT_ROOT=/mnt/WG1/ziyanghuang/agent_build
HEP_ABISS_PATH=/mnt/WG1/ziyanghuang/agent_build/vendor/Abiss/Abiss.m
HEP_PROBE_DIR=/mnt/WG1/ziyanghuang/agent_build/runs/NEW_RUN/ew_born
```

Use a new output directory, one CPU, and a bounded timeout. The sibling `ew_born_reference.wls` must be deployed with it. Keep the existing vendor-only FeynArts compatibility and FormCalc TCP WSTP fixes; retain the filesystem write boundary. This script launches no parallel Wolfram kernels.

The report must have `passed=true` and every listed assertion must pass. Every contribution is checked by an exact zero residual; reported decimal values and scaled residuals are diagnostic outputs, not a replacement for the exact check. Important artifacts are:

- `colour_channels.m`: actual generated amplitudes and ordered interferences for each colour pair.
- `gamma_Z_colour_summed_interferences.m`: symbolic ABISS results before benchmark substitution.
- `exact_comparisons.m`: exact reference values, actual values and residuals for every case.
- `report.json`: machine-readable assertions, numerical values, parameters and scope.
- `progress.json`: most recently reached stage, useful for diagnosing a timeout.

## What this does not validate

The experiment is tree-level and four-dimensional. It does not establish a dimensionally regulated gamma5 prescription, a loop Ward/Slavnov-Taylor identity, complex-mass continuation, UV renormalization, infrared cancellation, master-integral accuracy, or the completeness of a two-loop contribution. Agreement at three physical angles is a targeted regression check; it is not a proof over all kinematics.

This is useful before the expensive calculation because it exercises the top field, weak charges, axial structure, relative photon/Z sign, interference normalization and external-colour convention that the photon-only probe could not test.

## First-run integration finding

The first run, `ew_born_20261030_a`, correctly failed because the axial contributions still contained `SP4[p_i,p_j]` rather than numbers. The pure-vector control already agreed exactly. This was an incomplete Born kinematics adapter, not demonstrated disagreement in the physics.

ABISS defines external momenta to live in the four-dimensional subspace (`Abiss.m`, around lines 635–636), but initializes its `ExternalMomenta` list inside the integral-family import branch (around lines 435–445). This Born probe deliberately skips integral-family generation, so that automatic simplification did not apply. The adapter now evaluates both `SP` and `SP4` products directly from the explicitly supplied external four-vectors. Unrecognized momenta remain unresolved and fail the numerical check. It does not globally equate four-dimensional and d-dimensional loop products, which would destroy dimensional-remnant information in a loop calculation. The first failed report is preserved.

## Observed server result

Run `ew_born_20261030_b` passed all **39 assertions** on 2026-10-30. The fixture took 6.920 seconds; the complete worker job, including kernel startup, took 13.164 seconds. Every ordered contribution and total had an exact zero residual at all three physical angles and both coupling controls.

| `cos(theta)` | Colour-summed, spin-averaged total squared amplitude, `e=1` |
|---:|---:|
| -0.6 | 1.3697529465066356262893859765684973939163 |
| 0 | 2.3267402228196543255568849346745013656879 |
| +0.6 | 3.9737545134784335614873521466022430163126 |

The forward-minus-backward point difference is `2.6040015669717979351979661700337456223962`. This is a squared-amplitude difference at two angles, not a cross section or an integrated asymmetry. Full exact expressions and additional digits are retained in `/mnt/WG1/ziyanghuang/agent_build/runs/ew_born_20261030_b/`.
