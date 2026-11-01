# Physical threshold and sheet-selection test for the bubble

This probe starts from the actual absolute AMFlow boundary at `(s,mu)=(-1,1)`
and transports the same two-master bubble family to `s=5`, above the physical
threshold `s=4 mu`. It tests physical-sheet selection explicitly; automatic
Taylor subdivision alone does not determine that sheet.

## What the installed C++ interface does

The inspected source root is
`/home/ziyanghuang/ABISS/ABISS_beta-main/amflow-master-326bbb42/diffeq_solver`.

- `src/apps.cpp:400` starts `RegularRun::RunJob`. It reads `StartPoint` and
  `EndPoint`, finds the DE poles, and calls `run_segment` (`apps.cpp:424`).
  It does not read a waypoint list or a `Direction` option.
- `src/diffeq.cpp:596` implements `run_segment`. It checks whether a pole is on
  the straight segment; such a segment returns empty. Otherwise it subdivides
  the same straight line using distances to the poles. This is not an automatic
  deformation around a physical threshold.
- `src/apps.cpp:183` reads `Direction` for the separate auxiliary-mass `AMFlow`
  job. `src/diffeq.cpp:676` uses that direction in `run_eta`. Adding `Direction`
  to a `RegularRun` YAML file does not provide its contour.
- The global `Prescription` option exists (`apps.cpp:55`), but its logarithm
  and power choices are used by singular expansions; see `src/series.cpp:276`.
  It does not turn a straight regular segment into a physical continuation.
- `MatchingRun` also rejects a straight line crossing its designated physical
  poles; see `src/diffeq.cpp:529`. Removing a true threshold from its physical
  pole list is not a substitute for choosing the correct analytic sheet.
- `src/io.cpp:126` parses complex endpoints. Use explicit imaginary coefficients
  such as `"-1+1*I"`, rather than relying on the shorthand `"-1+I"`.

These line references describe the installed source version, not an assertion
about future AMFlow releases.

## Explicit contours

With `mu=1`, the physical `+i0` bubble has denominator
`1-(s+i0) z(1-z)`. The upper half-plane of **s** therefore reaches the physical
sheet. This sign must not be confused with the negative-imaginary auxiliary-mass
eta direction used in a different AMFlow operation.

The prescribed routes are:

| Purpose | Ordered s points |
|---|---|
| Physical upper sheet | `-1 -> -1+1*I -> 5+1*I -> 5` |
| Opposite-sheet control | `-1 -> -1-1*I -> 5-1*I -> 5` |
| Return to real seed | `5 -> 5+1*I -> -1+1*I -> -1` |

Each segment is an independent official C++ `RegularRun` call, seeded by the
previous numerical output. The upper and lower routes both start from the same
actual AMFlow data; the return route starts from the computed upper endpoint.
There are twelve epsilon samples, hence 108 successful transport calls.

A final negative control attempts the real segment `5 -> 3`, crossing only
the physical pole at 4 rather than the apparent DE pole at 0. It must fail with
the solver's singularity diagnostic and produce no numerical solution. This is
an expected failure, recorded separately from successful computation. The
upstream executable throws an uncaught exception for this condition, so the
probe disables core dumps for its own process tree before running the control.

## Independent finite-epsilon oracle

For `s>4`, define

\[
\beta=\sqrt{1-4/s},\quad z_-=(1-\beta)/2,\quad
\rho=(1-\beta)/(1+\beta),
\]

\[
P(\epsilon)=\frac{2z_-}{1-\epsilon}
{}_2F_1(\epsilon,1;2-\epsilon;\rho),\qquad
N(\epsilon)=\beta(s-4)^{-\epsilon}
\mathrm B(1-\epsilon,1-\epsilon).
\]

Then the upper/lower boundary values are

\[
B_\pm(\epsilon)=\Gamma(\epsilon)
\left[P(\epsilon)+e^{\pm i\pi\epsilon}N(\epsilon)\right].
\]

This follows by splitting the Feynman-parameter interval into positive and
negative denominator regions. In the negative interval,
`z=z_-+beta u`, so `abs(D)=(s-4)u(1-u)` and `dz=beta du`. Thus the beta-function
factor has exactly the prefactor shown above. The hypergeometric argument is
real and between zero and one; the physical branch is isolated in the explicit
phase. No transported DE result is used to construct this oracle.

The simple-pole coefficient is 1. The physical finite term is

\[
B_0^+=2-\gamma_E-\beta\log\frac{1+\beta}{1-\beta}
+i\pi\beta.
\]

At `s=5`, its imaginary part must be **positive**, equal to `pi/sqrt(5)`.
The lower path gives the conjugate value and must fail the physical upper-sheet
comparison. The tadpole remains `-Gamma(epsilon-1)` throughout.

## Acceptance and invocation

Upper/lower values are checked against their respective finite-epsilon oracle
to normalized error `1e-40`. The reverse route must return to the actual seed
to `1e-40`; the two final paths must also be complex conjugates to `1e-40`.
Unchopped scaled interpolation reconstructs the simple pole and finite term,
which must agree to `1e-20`, including the positive finite imaginary part.
An apparent double pole must remain below `1e-25`.

Use a new output directory, one CPU, and a 600-second guarded outer timeout:

```text
/usr/bin/python3 ROOT/scripts/bubble_threshold_probe.py
  --root ROOT
  --seed-report ROOT/runs/absolute_boundary_20261030_c/boundary/report.json
  --output ROOT/runs/RUN_ID/threshold
```

The script inherits the boundary's twelve samples and 154/308 working settings.
It uses the same verified job-local Wolfram cache and read-only license setup.
The top-level result is `output/report.json`; raw paths, jobs, solutions,
reconstruction and expected rejection are retained under `output/work`.

This is a one-loop branch-continuation fixture. It does not establish a general
automatic contour planner or validate a two-loop top-pair amplitude.

## Observed server result, 2026-10-30

`runs/bubble_threshold_20261030_a/threshold/report.json` passed on CPU100 in
about **37 seconds** (the probe reports 36.716 seconds). All 108 successful
complex-contour segments and the expected real-axis rejection were observed.

The reconstructed physical finite imaginary part was
`1.40496294620814527863127492864...`, agreeing with `pi/sqrt(5)` and having the
required positive sign. The opposite route agreed with the lower-sheet oracle
and failed the physical upper-sheet comparison; its minimum finite-epsilon
imaginary mismatch against that physical oracle was about `2.80994`.

All pole/finite coefficients passed the fixed `1e-20` criterion; the largest
observed normalized coefficient error was below `6.2e-54`. The reverse path
returned to the actual numerical seed within the fixed `1e-40` criterion.
Observed sample/path differences were around `1e-102`–`1e-103`, which are
finite-precision comparison residuals rather than certified digit counts.

The direct `5 -> 3` job exited with `-6` (SIGABRT), contained the expected
singularity diagnostic and produced no numerical solution. That failure is
the intended control result; it did not cause the overall experiment to fail,
and core dumps were disabled for the probe process tree.
