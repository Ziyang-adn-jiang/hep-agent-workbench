# H30: nonzero D6/D8 master-integral numerical interfaces

This independent fixture generates new, nonzero tadpole/bubble absolute
boundaries in `D=6-2 delta` and `D=8-2 delta`, then transports each sample from
`s=-1` to `s=-2` at `m^2=1` with the same compact rational differential equation.
It checks both endpoints against independent Gamma functions and direct
Feynman-parameter integrals. It does not modify any D4 default or relabel D4
numerical values as higher-dimensional data.

## The installed official dimension interface

The installed AMFlow2 source is
`/home/ziyanghuang/ABISS/ABISS_beta-main/amflow-master-326bbb42/AMFlow.m`.
Its `SolveIntegrals` implementation explicitly performs

```wolfram
epslist = epslist0 + (4 - $D0)/2;              (* line2061 *)
sol = func[jints, epslist];                   (* line2065 *)
FitEps[epslist0, ..., leading]                (* line2066 *)
```

Thus the internal dimension remains `4-2 epsilon_AM`, while the target is
`D0-2 delta`:

\[
\epsilon_{\rm AM}=\delta+\frac{4-D_0}{2}.
\]

For D6 this is `epsilon_AM=delta-1`; for D8 it is `delta-2`.
`BlackBoxAMFlow` itself, defined at lines1972–1985, receives those values
directly and does not apply a second shift. This fixture follows that exact
interface explicitly. Merely setting `D0=6` and then passing unshifted nodes
to `BlackBoxAMFlow` would not implement the intended dimension.

The Laurent fit is always around **delta=0**, using the twelve small physical
delta coordinates. It must not fit the returned values around epsilon_AM=0.
Both ordered node lists are retained in the report and configuration files.

## Normalization and independent references

For each target dimension the measure is `d^Dk/(i pi^(D/2))`, with no extra
Euler-gamma factor. Let `h=(D0-4)/2`, `mu=m^2`, and `A(z)=mu-s z(1-z)-i0`.
The independent references are

\[
T_D=-\Gamma(\delta-h-1)\,\mu^{h+1-\delta},\qquad
B_D=\Gamma(\delta-h)\int_0^1 A(z)^{h-\delta}\,dz.
\]

At both tested Euclidean points `A>0`; the remaining parameter integrals are
smooth finite-interval integrals, without a contour or an omitted endpoint
tail. Their delta expansions use direct moments
`integral A^h log(A)^n dz`, n=0,...,3, together with the Gamma Laurent series.
No interpolation or transported value is used to construct this oracle.

The expected nonzero simple-pole coefficients at the seed `mu=1,s=-1` are:

| Dimension | Tadpole pole | Bubble pole |
|---|---:|---:|
| D6 | -1/2 | -7/6 |
| D8 | 1/6 | 41/60 |

At `s=-2` the bubble poles are respectively `-4/3` and `9/10`.
These values also check the dimension mapping and normalization explicitly.

If these normalized masters are later consumed as raw ABISS integrals, the
one-loop conversion is `I_raw=i*pi^(D0/2-delta)*I_AMFlow`. The D4-only factor
`i*pi^(2-delta)` cannot be reused for D6/D8. This fixture records that convention
but does not assemble an ABISS amplitude.

## Computation and fixed acceptance

One actual AMFlow call generates24 finite-epsilon nodes:12 for each dimension.
No analytic boundary is supplied. Strict C++ link and completed auxiliary-flow
logs are required, just as in H4. Each returned two-master boundary is passed
to one C++ `RegularRun` segment, for24 new standalone transport calls total.
The raw DE keeps its original epsilon_AM variable; the YAML numeric assignment
uses the shifted node appropriate to that dimension.

Working precision154, expansion order308, extra order50, and one numerical
thread are retained. At each dimension and endpoint, acceptance requires:

- Normalized finite-epsilon errors below `1e-40`.
- Every coefficient from delta^-1 through delta^2 below `1e-20`.
- The unchopped apparent delta^-2 coefficient below `1e-25`.
- Explicit nonzero leading coefficients agreeing with the table/formulas.

An allocated leading fit power of-2 leaves the false double pole observable;
it is not an assertion that these one-loop integrals have a double pole.

## Guarded execution

Deploy only `fixtures/dimension_shift/prepare.wls`,
`fixtures/dimension_shift/check.wls`, `scripts/dimension_shift_probe.py`, and
this document. The launcher reuses already-deployed helpers, the H4 strict C++
link guard and the existing vendor AMFlow package. No dependency or installed
scientific source is modified.

Use the confined JobRunner on CPU100 with a300-second outer timeout:

```text
python3 /mnt/WG1/ziyanghuang/agent_build/scripts/dimension_shift_probe.py
  --root /mnt/WG1/ziyanghuang/agent_build
  --output /mnt/WG1/ziyanghuang/agent_build/runs/dimension_shift_20261030_a
```

The output directory must be new. The enclosing runner owns cancellation,
process groups and the server write boundary. Wolfram keeps a job-local user
base and reads its existing license in place. The final `report.json` retains
both actual C++ evidence and the independent mathematical report.

The scientific scope is **nonzero D6/D8 numerical master interfaces**. It does
not make the zero D6/D8 channels in H6/H15 nontrivial, and does not validate
higher-dimensional graph coefficients, Ward identities, a physical scattering
region or a general two-loop family.

## Observed guarded result, 2026-10-30

`runs/dimension_shift_20261030_a/report.json` passed all six checks. The worker
completed in63.55056 seconds on CPU100; the script recorded63.345356 seconds.
All24 new standalone C++ segments completed. The absolute-boundary stage
retained two confirmed C++ link records and one completed auxiliary-flow log.
The consolidated record is `experiments/20261030_3h/H30_real_dimension_shift.json`.

| Target dimension and point | Largest observed coefficient error, delta^-1 through delta^2 | Fixed result |
|---|---:|---|
| D6, s=-1 |6.80529e-42|PASS below1e-20|
| D6, s=-2 |6.80529e-42|PASS below1e-20|
| D8, s=-1 |7.34050e-42|PASS below1e-20|
| D8, s=-2 |7.54511e-42|PASS below1e-20|

Every finite-epsilon sample passed the fixed `1e-40` comparison; the largest
observed residual was approximately `5.64e-105`. This is an observed oracle
residual, not105 certified digits. The largest false double pole was about
`1.95e-66`, below the unchanged `1e-25` limit. The explicitly nonzero simple
poles matched the values listed above at both endpoints.

This adds real numerical coverage for nonzero D6/D8 master integrals. It does
not add a nonzero high-dimensional ABISS graph coefficient, amplitude assembly
or Ward-identity acceptance result. The D4 and previous probe definitions and
their historical reports remain unchanged.
