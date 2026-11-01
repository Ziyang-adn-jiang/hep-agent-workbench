# H27: independent validation of the actual on-shell triangle reduction

This check reads H6's actual Kira rule for `box$A1$6[0,1,1,1]` and combines it
with the twelve actual H4 AMFlow C++ tadpole/bubble samples. It compares the
resulting triangle values and Laurent terms with independently evaluated
Feynman-parameter integrals. The oracle calls neither Kira nor a differential
equation solver, and no handwritten reduction rule replaces the real export.

## Integral and sign conventions

With one factor `d^Dk/(i pi^(D/2))`, D=4-2 epsilon, all denominators carry +i0:

\[
C=\int\frac{d^Dk}{i\pi^{D/2}}
\frac{1}{k^2\,[(k+p_3)^2-m^2]\,[(k-p_4)^2-m^2]},
\quad p_3^2=p_4^2=m^2,\quad (p_3+p_4)^2=s.
\]

For the two massive Feynman weights, set y=r z and w=r(1-z).
The quadratic form is `r^2 A(z)`, where `A(z)=m^2-s z(1-z)-i0`, and the
parameter Jacobian is r. The normalized three-denominator integral is

\[
-\Gamma(1+\epsilon)\int_0^1 r^{-1-2\epsilon}dr
\int_0^1 A(z)^{-1-\epsilon}dz
=\frac{\Gamma(1+\epsilon)}{2\epsilon}
\int_0^1 A(z)^{-1-\epsilon}dz.
\]

The radial integral is initially defined for Re(epsilon)<0 and analytically
continued to `-1/(2 epsilon)`. We do **not** numerically integrate this divergent
radial expression at positive epsilon. At the tested point m^2=1,s=-1 the
remaining angular integral is smooth and directly evaluated at high precision.
No Euler-gamma normalization factor is included.

The actual Kira export has

\[
C=\frac{2(d-3)B-(d-2)T/m^2}{(d-4)(4m^2-s)},
\]

where `T=box$A1$6[0,1,0,0]` and `B=box$A1$6[0,1,1,0]`. The check reads this
expression from the original H6 `kira_myintegrals.m`, verifies its exact
agreement with the parameter-derived relation, then evaluates that actual
rule on the real AMFlow data. The common loop normalization cancels from an
IBP relation. The shifted physical propagators and the general-d derivation
are documented separately by the H6 graph audit.

## Independent checks and acceptance

All twelve finite-epsilon comparisons must have normalized error below
`1e-40`. Direct angular moments

\[
M_0=\int_0^1\frac{dz}{A(z)},\qquad
M_1=\int_0^1\frac{\log A(z)}{A(z)}dz
\]

give `C[-1]=M0/2` and `C[0]=-(EulerGamma M0+M1)/2`. These independent references
must agree with an unchopped fit of the actual-rule samples to `1e-20`.
The fitted false epsilon^-2 coefficient must remain below `1e-25`.

The negative control deliberately substitutes `d=4+2 epsilon` into the actual
Kira rule while retaining the true D=4-2 epsilon numerical masters. This is a
realistic dimension-convention mistake. Every resulting sample must disagree
with the independent triangle oracle by more than `1e-3`; its expected failure
is recorded separately from the passing physical convention. Thresholds are
fixed before execution and are not loosened after a failure.

The same actual relation also shows that its finite triangle coefficient
depends on the positive epsilon^1 master coefficients. At m^2=1,s=-1 the
sensitivities are `dC[0]/dT[1]=1/5` and `dC[0]/dB[1]=-1/5`. Reduction to two
masters therefore does not remove the need to check the consumer's epsilon
depth.

## Execution

Deploy only the new files `fixtures/triangle_rule/check.wls`,
`scripts/triangle_rule_probe.py`, and this document. Existing scientific
fixtures and reports are untouched. No new dependency, Kira reduction or
AMFlow boundary generation is needed.

Through the guarded CPU100 JobRunner with a120-second outer timeout:

The following is a **JobRunner submission argv example**, shown across lines.
The probe script does not create a guarded worker or install confinement itself.

```text
/mnt/WG1/ziyanghuang/agent_build/.venv/bin/python /mnt/WG1/ziyanghuang/agent_build/scripts/triangle_rule_probe.py
  --root /mnt/WG1/ziyanghuang/agent_build
  --output /mnt/WG1/ziyanghuang/agent_build/runs/triangle_rule_NEW_RUN
```

Defaults read H4 `runs/absolute_boundary_20261030_c/boundary/report.json` and
H6 `runs/one_loop_adapter_20261030_b/generated/reduction_report.json`.
They can be supplied explicitly with `--seed-report` and `--reduction-report`.
The output directory must be new. Wolfram uses its job-local user base and
reads the existing license in place. The enclosing runner enforces write and
CPU limits.

This validates one scalar IBP relation at one Euclidean point. It does not
independently validate every H6 target, the complete graph numerator, the
physical threshold/Coulomb region, counterterms or a renormalized amplitude.

## Observed guarded result, 2026-10-30

`runs/triangle_rule_20261030_a/report.json` passed all six checks. The guarded
worker took6.99894 seconds on CPU100; the script recorded6.84761 seconds.
The consolidated evidence is
`experiments/20261030_3h/H27_real_triangle.json`, relative to the authorized
server root. The original H6 Kira export and H4 AMFlow samples were read
without modification; no new Kira or AMFlow calculation was launched.

| Check | Observed normalized residual or control | Fixed acceptance |
|---|---:|---:|
| All12 actual-rule triangle samples versus direct parameter integral | Maximum2.32028e-97 | Below1e-40 |
| Simple-pole coefficient |3.77211e-60|Below1e-20|
| Finite coefficient |6.16612e-54|Below1e-20|
| Unchopped false double pole |1.05754e-66 absolute|Below1e-25|
| Wrong `d=4+2 epsilon` convention | Minimum discrepancy1.07065|Above1e-3, so the error is detected |

The actual rule also matched the parameter-derived relation exactly, and its
finite-term sensitivities to `T[1]` and `B[1]` were exactly `{1/5,-1/5}`.
These results independently validate this one scalar reduction relation and
its required positive epsilon depth. The tiny observed residuals are not a
claim of97 certified digits; the numerical claim is that the fixed sample
and Laurent thresholds passed for the stated object and point.
