# H17: a genuine two-loop one-mass vacuum boundary

This fixture asks AMFlow to compute an absolute boundary for a nonfactorized
two-loop input. It independently checks twelve finite-epsilon values and the
Laurent coefficients from epsilon^-2 through epsilon^2. The analytic answer is
used only for validation, never supplied as an AMFlow boundary.

## Scientific definition and independent oracle

With D=4-2 epsilon and one factor `d^Dq/(i pi^(D/2))` per loop, define

\[
J(\mu,\epsilon)=\int\frac{d^Dq_1}{i\pi^{D/2}}
\frac{d^Dq_2}{i\pi^{D/2}}
\frac{1}{(q_1^2-\mu+i0)(q_2^2+i0)((q_1-q_2)^2+i0)}.
\]

Here mu=m^2=1, all propagator powers are one, there are no external momenta,
and no `exp(EulerGamma epsilon)` normalization is included. The denominator
containing q1-q2 couples both loop momenta; the original integral is not a
product of independent one-loop integrals.

Integrating the massless q2 bubble first gives

\[
(-q_1^2-i0)^{-\epsilon}
\frac{\Gamma(\epsilon)\Gamma(1-\epsilon)^2}{\Gamma(2-2\epsilon)}.
\]

The remaining generalized massive tadpole gives

\[
-\mu^{1-2\epsilon}
\frac{\Gamma(2-2\epsilon)\Gamma(2\epsilon-1)}{\Gamma(2-\epsilon)}.
\]

Their product is the independent oracle

\[
J=-\mu^{1-2\epsilon}
\frac{\Gamma(\epsilon)\Gamma(1-\epsilon)^2\Gamma(2\epsilon-1)}
{\Gamma(2-\epsilon)}
=\frac{\mu^{1-2\epsilon}\Gamma(1+\epsilon)\Gamma(1-\epsilon)
\Gamma(1+2\epsilon)}{2\epsilon^2(1-\epsilon)(1-2\epsilon)}.
\]

The overall sign can also be checked in the convergent domain 2<D<3:
Wick rotation of three propagator denominators gives a negative Euclidean
integral, matching the first expression. Analytic continuation toward epsilon=0
gives the positive leading coefficient `mu/(2 epsilon^2)`.

## What AMFlow is allowed to optimize

AMFlow 2.0's default ending schemes remain enabled. In the installed source
`amflow-master-326bbb42/AMFlow.m`, the `SingleMass` setup beginning near line1323
analytically integrates the unique massive line, lowers the loop count by one,
and sets the residual external momentum squared to -1. It may then perform
auxiliary-mass flow for the resulting one-loop problem.

Consequently, this is a real two-loop **input and absolute-value** test, but it
must not be described as a full two-loop coupled differential-equation test.
The report records original loop count2 and the actual generated recursive
systems' loop counts. We do not disable a correct analytic optimization to
force a desired backend label.

Mathematical acceptance and actual C++ execution are separate observations:

- If completed auxiliary-mass transport is logged, its child must confirm a
  real C++ WSTP `LinkObject`, explicit CPP configuration, and completed infinity
  and regular propagation. A Mathematica fallback is rejected.
- If AMFlow correctly ends analytically, numerical agreement may still pass;
  `cpp_transport_observed=false` explicitly records the untested backend goal.
  Link initialization by itself is insufficient proof of numerical transport.

## Fixed budget and checks

The twelve exact epsilon nodes are `(100+i)/31622700`, i=1,...,12. Working
precision154, expansion order308 and extra order50 match the preceding bubble
boundary fixture. The known actual lowest power is -2. We therefore specify
the node budget directly, rather than using the generic two-loop estimate -4.
Only the sample coordinates and known pole depth are used; no oracle values
enter AMFlow.

Acceptance requires normalized finite-epsilon errors below `1e-40` and each
coefficient epsilon^-2 through epsilon^2 below `1e-20`. The coefficients are
checked both with an unchopped interpolation of epsilon^2 J and with AMFlow's
own `FitEps`. Both Gamma representations must simplify to the same expression.
These tolerances concern this fixture and do not certify a ttbar amplitude.

## Execution contract

No new vendor package or server dependency is required. Deploy these new files:

- `fixtures/vacuum_sunset/run.wls`
- `scripts/vacuum_sunset_probe.py`
- this document

The launcher imports the existing `solver_probes.py` and
`absolute_boundary_probe.py`, and copies only the content of the existing
`fixtures/amflow_bubble/strict_desolver.wl` into its new work directory.
No old H4/H8 scientific file is modified.

Submit through the guarded JobRunner with CPU affinity `[100]`, one numerical
thread and a **600-second outer timeout**. The following is a **JobRunner
submission argv example**, shown across lines. The probe script does not create
a guarded worker or install confinement itself.

```text
/mnt/WG1/ziyanghuang/agent_build/.venv/bin/python /mnt/WG1/ziyanghuang/agent_build/scripts/vacuum_sunset_probe.py
  --root /mnt/WG1/ziyanghuang/agent_build
  --output /mnt/WG1/ziyanghuang/agent_build/runs/vacuum_sunset_NEW_RUN/sunset
```

The output directory must not exist. All created files remain under that
directory; the enclosing runner enforces the server write boundary. Children
inherit its process group and CPU affinity. A job-local `WOLFRAM_USERBASE`
avoids writes to the ordinary home cache. The existing license is read in
place through `WOLFRAMINIT`; its content is neither copied nor printed.

The primary result is `sunset/report.json`. Raw sample values, separate
mathematical evidence, actual recursive configurations, C++ link records,
transport logs and fits remain under `sunset/work/` for review.

## Observed guarded result, 2026-10-30

The real server run `runs/vacuum_sunset_20261030_a/sunset/report.json` passed.
The guarded job took67.227 seconds on CPU100; the probe report records
67.006092 seconds excluding the worker overhead. Both mathematical checks
passed, and `cpp_transport_observed=true` was supported by four confirmed
C++ link records and two completed auxiliary-flow logs.

Generated recursive configurations contained2,1,0 loop momenta. This records
AMFlow's actual recursive optimization and does not establish a general
two-loop coupled-DE benchmark. The leading double-pole coefficient agreed
with1/2 with normalized error `1.59e-62`. The largest retained coefficient
error was `2.47269e-39` at epsilon^2, well below the fixed `1e-20` criterion.
The raw sample comparison observed about `1.16e-103`; this finite oracle
residual is not a claim of103 certified physical digits. The tested acceptance
criterion remains `1e-40` for the sample values.
