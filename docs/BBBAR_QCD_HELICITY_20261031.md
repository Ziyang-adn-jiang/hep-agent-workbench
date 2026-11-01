# QCD finite helicity amplitude: independent construction and checks

The QCD component of the complete one-loop amplitude has now been calculated
before Born contraction. At the reference point, explicit spinors reproduce both
the archived ABISS Born spin sum and the independently assembled finite QCD Born
interference. The EW helicity component is a separate, unfinished calculation.

## Definition

- Process: stable on-shell `e- e+ -> b bbar`, massless open electron line.
- Point: `s=6561 GeV^2`, `t=-956 GeV^2`, `mb=209/50 GeV`, `mu=1 GeV`.
- Background-field model, original rational complex W/Z masses and couplings.
- Fixed external colour; no colour sum. No spin average on individual amplitudes.
- Born coefficients have `EL^2` removed; QCD one-loop coefficients have
  `EL^2 GS^2` removed.
- The finite remainder subtracts the stated minimal Laurent-pole IR operator.
  Its finite value depends on this convention; it is not an inclusive cross section.
- The scalar measure is `(2 Pi mu)^(2 epsilon)/(I Pi^2)` times the raw `d^D q`
  master integral. The original library and its positive epsilon coefficients are
  used without changing normalization or branch.

The eight spinor structures, with projectors placed **before** gamma matrices, are

```
B1..4 = (vbar2 P_e gamma^mu u1)(ubar3 P_b gamma_mu v4)
B5..8 = (ubar3 P_b v4)(vbar2 P_e slash(p3) u1)
(e,b) = (+,+), (+,-), (-,+), (-,-)
```

The report records explicit Dirac-representation spinors and phases. Helicity
labels are ordered `(e-, e+, b, bbar)` and are twice the physical helicity.

## Independent scalar reduction

For `D=4-2 epsilon`, the additional on-shell scalar integrals obey exact IBP
relations, in the raw measure:

```
B(m^2;0,m^2) = (1-epsilon) A(m^2) / [m^2 (1-2 epsilon)]
C(m^2,s,m^2;0,m^2,m^2)
  = [(1-2 epsilon) B(s;m^2,m^2) - (1-epsilon) A(m^2)/m^2]
    / [epsilon (s-4m^2)]
```

The latter follows from `(D-4) C = d B / d m^2`, differentiating both equal
internal masses. Positive-epsilon coefficients are retained because division by
epsilon contributes to the finite term. No missing coefficient is fitted to an
IR residual or to the target interference.

The bottom OS field CT is read in a private Mathematica context before extracting
its `GS^2` coefficient. This prevents FormCalc's `GS^2 -> 4 Pi Alfas` definition
from silently making that coefficient zero. The IR operator is independently
constructed from the massive cusp/leg terms already documented in
`fixtures/bbbar_one_loop/ir_operator.wl`.

## Actual acceptance

Server paths below are relative to `/mnt/WG1/ziyanghuang/agent_build`.

| Evidence | Actual output | Result |
|---|---|---|
| Independent uncontracted UV | `experiments/goal_5h_20261031/formfactor-a3/report.json` | 8/8 |
| Scalar PV reduction | `experiments/goal_5h_20261031/formfactor-scalar-a1/report.json` | 4/4 |
| Numeric finite form factors | `experiments/goal_5h_20261031/formfactor-numeric-a7/work/probe_report.json` | 21/21 |
| Explicit helicity contraction | `experiments/goal_5h_20261031/qcd-helicity-a2/report.json` | 31/31 |

The last test checks the Clifford algebra, all external Dirac equations, spin
completeness, the requested momentum transfer, and two independent physics
comparisons. At the point above:

```
(1/4) sum |M0 / EL^2|^2
  = 3.657723474799993568630757414402356976349...

(1/4) sum (F_QCD / (EL^2 GS^2)) conjugate(M0 / EL^2)
  = -0.5258342034199846503025010975473133576747...
    +1.033398540379835253365846106239353668887... i
```

Both comparisons pass `scaled_error < 1e-20`. The inputs printed in the JSON have
40 digits; mpmath uses 80-digit arithmetic, which does **not** turn them into
80-digit independent data. The project target remains 15 digits plus five guard
digits. No sign or normalization was fitted to the reference.

Example helicity `(-,+,-,+)` in the recorded phase convention:

```
M0 / EL^2 = 3.70457369371822088 + 0.59256738562843032 i
F_QCD / (EL^2 GS^2) = -0.699705567310951790 + 0.961392607414723380 i
```

The JSON contains all 16 helicity combinations and all eight finite form factors.

## Diagnosed failed attempts

- `formfactor-numeric-a1` originally returned process success but was rejected:
  `N[ffB[1]]` changed the integer index and made subsequent coefficient extraction
  vacuous. `quality_review.json` records rejection. Later attempts use atomic
  basis symbols plus nonzero and exact reconstruction checks.
- Attempts a2–a6 diagnosed unevaluated `Den`/`IGram`, the coupling-context CT
  issue, and the private-context `mu` alias. Each original output is retained.
- Omitting the actual field CT gives nonzero IR mismatch in the accepted a7
  check. All eight subtracted double/single poles vanish within the stated bound.
- The first helicity invocation failed because mpmath was absent. It is now an
  explicit `science` optional dependency (`mpmath==1.3.0`). Package installation
  belongs to workspace deployment: the scientific runner deliberately disallows
  pip's temporary-file rename operation. No runtime confinement was weakened.

## Reproduction

Run through `JobRunner`, CPU100, using fresh output directories:

```
.venv/bin/python scripts/bbbar_formfactor_probe.py --root ROOT --output OUTPUT --numeric
.venv/bin/python scripts/bbbar_qcd_helicity.py --root ROOT \
  --source OUTPUT/work/probe_report.json --output HELICITY_OUTPUT
```

The numeric stage currently references the frozen scalar reduction. This is a
validated research adapter, not yet an arbitrary-point amplitude engine.
Its tests do not replace final human scientific review or the unfinished EW
helicity/PRTS completeness work.
