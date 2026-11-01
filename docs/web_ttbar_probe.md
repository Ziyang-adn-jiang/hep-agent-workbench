# Parameterized ttbar scientific stages

This adapter computes a full gamma/Z Born squared amplitude and **one bare photon-mediated top QCD vertex ordered interference**. These are separately normalized quantities. It does not produce the full renormalized one-loop amplitude, the two-loop amplitude, or a cross section.

Run through the confined JobRunner with one logical CPU, `MPS_JOBS=1`, and writes restricted to the authorized root. The launcher is `scripts/web_ttbar_probe.py`; all new science fixtures are in `fixtures/web_ttbar/`. Original accepted fixtures are unchanged.

## Input and CLI

```json
{"sqrt_s_GeV":"500","cos_theta":"1/3","mt_GeV":"172.69","target_digits":15}
```

Numeric inputs are exact decimal or rational strings, never arbitrary Wolfram code. The first profile accepts positive energy and mass, `-1 <= cos_theta <= 1`, and `4.01 <= (sqrt_s/mt)^2 <= 100`. The exact zero-width Z pole is excluded. This bounded domain supports the explicit contour and the stated oracle tail bound; each requested point must still pass its numerical checks.

All stages use:

```text
python scripts/web_ttbar_probe.py --root ROOT --input RUN/input.json \
  --stage STAGE --output NEW_OUTPUT
```

| Stage | Required upstream arguments | Actual work |
|---|---|---|
| `born` | none | Fresh FeynArts/ABISS gamma/Z generation, followed by requested-point evaluation and independent explicit Dirac traces |
| `vertex` | `--born-report` | Fresh real graph generation, ABISS export, Kira reduction, native coefficient import |
| `ward` | `--vertex-report` | Two exact on-shell Ward projections and incorrect-momentum negative controls, all using actual Kira reductions |
| `boundary` | `--ward-report` | Explicitly declares reuse of the already accepted actual CPP Euclidean T/B boundary |
| `transport` | `--boundary-report` | Twelve actual epsilon nodes, three upper-contour segments per node, independent physical MI oracle and Laurent checks |
| `assembly` | `--born-report --vertex-report --transport-report` | Actual generated consumer evaluated at the requested S/T, assembled and checked through the finite term |

Each report has a JSON boolean `passed`, nonempty `scope`, a list of actual `checks`, `canonical_point`, `artifacts`, and `result_summary`. The workflow places the human approval gate after Ward; the scientific script does not itself grant approval.

The default boundary provenance is `runs/absolute_boundary_20261030_c/boundary/report.json`. `boundary --seed-report PATH` can select another accepted actual CPP seed in the authorized root. A boundary stage is labelled **reused**, never a newly run absolute-boundary calculation.

## Kinematics and conventions

Let `S=s/mt^2`, `beta=sqrt(1-4/S)`, and

```text
T=t/mt^2 = 1 - S/2 (1 - beta cos_theta)
U=u/mt^2 = 2 - S - T.
```

The physical route is `-1 -> -1+i -> S+i -> S`, with mass squared normalized to one. This explicit upper contour selects the Feynman sheet. Official C++ `RegularRun` subdivides these segments; it does not choose the sheet.

The Born result uses `e=1`, massless electrons, stable top quarks, `MZ=91.1876 GeV`, `sin^2(thetaW)=0.23122`, zero Z width, initial-spin average and final colour/spin sum. Its photon-only fixed-colour value is also displayed separately.

The loop result uses `EL=GS=1`, fixed diagonal external colour with `CF=4/3`, and ordered loop times photon Born conjugate. No extra `Nc` or `2 Re` is included. The renormalization scale is **mu_R=mt**, represented as one after normalizing all loop masses and invariants by mt. The adapter checks exact mass homogeneity of both actual consumer coefficients: the tadpole coefficient scales as `1/mt^2`, the bubble coefficient as one; MI powers and `mu_R^(2 epsilon)` then cancel the remaining dimensionful factors. The raw-to-AMFlow measure conversion is checked explicitly.

The selected graph's actual coefficients require MI order `epsilon^1` for the finite term. The transport validates both masters through `epsilon^2`; graph assembly checks its simple pole and finite coefficient using sample-then-fit, MI-fit-then-assemble, and independent parameter-integral series.

## Numerical acceptance and continuation

The profile keeps the accepted 12 epsilon nodes, working precision 154, series order 308, and extra order 50. Fixed acceptance thresholds are `1e-40` for finite-epsilon samples, `1e-20` for checked Laurent coefficients, and `1e-25` for unchopped false higher poles. Requested target 15 digits is not inferred from working precision alone.

For `S>4`, the independent bubble oracle separates positive and negative Feynman-parameter intervals, retaining the `+i0` imaginary part. Direct logarithmic moments through order three validate the Laurent coefficients. The smooth endpoint integral is cut at 200. On the accepted S interval, both logarithm magnitudes at the omitted tail are bounded by `u+15`; the resulting explicit bound is below `1e-50`.

`transport --resume-from OLD_TRANSPORT_OUTPUT` always creates a new attempt. Compatible completed edge markers bind the exact epsilon/route/settings, actual boundary text, solution text and exit-zero execution record. A failed or unfinished edge is rerun. Direct equality of the small contract checks the physical input, seed contents, DE, numerical budget, fixture/launcher/helper contents, solver path/size/mtime and package declaration. These ordinary compatibility fields are not a cryptographic build identity. If the previous attempt has no contract yet, it is explicitly recorded as a fresh run; an existing incompatible contract is rejected before any C++ call.

Every completed or resumed transport still runs the full independent oracle. Checkpoint completion alone is not mathematical acceptance. Changing the endpoint, angle, mass, epsilon nodes or scientific source prevents silent reuse.

`result_summary` exposes decimal strings with separate `real` and `imaginary` fields, so clients do not parse Wolfram syntax. The final vertex coefficient rows identify `epsilon_power=-1,0`. `transport` reports `new_cpp_calls`, `reused_edges`, and `total_edges=36`. Ward summaries retain actual projection cases and exact residual expressions.

## Validation status

Two web-submitted runs passed all six stages on 2026-10-30: `web-20261030-053935-fe391f51` and `web-20261030-055156-0098383b`. Their inputs were (500 GeV, 1/3, 172.69 GeV) and (600 GeV, -1/2, 175 GeV). The second run's transport retry reused all 36 completed segments and repeated independent validation; actual cancellation occurred after numerical segments completed, before validation completed. Both runs used explicitly synthetic integration-test reviews. See `WEB_WORKBENCH_zh.md` and `experiments/web_v1_20261030/` for evidence and limitations.
