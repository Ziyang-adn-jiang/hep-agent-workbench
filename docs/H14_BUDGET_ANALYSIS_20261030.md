# H14: epsilon-sample budget analysis, 2026-10-30

For this small, independently checked bubble grid, the useful optional setting
is **`--samples 9`, retaining the original working precision154 and order308**.
It passed unchanged numerical criteria with about five orders of coefficient
margin and reduced the measured job wall time by **21.47% (1.273× speedup)**.
The default twelve-sample baseline remains unchanged. This is not a precision
policy for two-loop top-pair production.

## What was actually changed and checked

The physical equations, nine Euclidean points, master order, contour routes,
independent analytic references and all acceptance tolerances remained fixed.
Optional settings changed only the sample subset and transport/interpolation
working settings. The source absolute boundary still came from the original
high-precision, twelve-sample AMFlow calculation.

`Round[Subdivide[1,12,N-1]]` selects sample indices. The epsilon list and seed
matrix are sliced by the same indices, then seeds are renumbered consecutively;
both `config.json` and `config.wl` carry the new ordered list. The checker reads
all N solutions at each point and constructs an N×N interpolation matrix. It
does not pad missing samples or silently revert to twelve.

| N | Original one-based sample indices |
|---|---|
| 6 | 1, 3, 5, 8, 10, 12 |
| 8 | 1, 3, 4, 6, 7, 9, 10, 12 |
| 9 | 1, 2, 4, 5, 6, 8, 9, 11, 12 |
| 12 | 1 through 12 |

The nine-sample tie at 6.5 rounds to6, matching Wolfram's documented
[ties-to-even behavior](https://reference.wolfram.com/language/ref/Round.html).

The unchanged criteria are normalized finite-epsilon errors below `1e-40`,
coefficients from epsilon^-1 through epsilon^2 below `1e-20`, an unchopped
apparent double pole below `1e-25`, and swapped-path agreement below `1e-40`.
`WorkingPrecision=80` never changes these limits.

## Measured single-CPU results

Times below are the guarded job wall times; the JSON reports also retain the
slightly smaller probe-only times. These are individual small-fixture timings,
not a statistically established performance model.

| Samples | Working digits / order | Job seconds | Worst coefficient error | Result |
|---|---:|---:|---:|---|
| 12, baseline | 154 / 308 | 57.7648 | 9.11234e-42 | PASS |
| 12 | 80 / 160 | 56.8599 | 9.12154e-42 | PASS |
| 9 | 80 / 160 | 45.4440 | 1.07557e-25 | PASS |
| **9** | **154 / 308** | **45.3637** | **1.07557e-25** | **Preferred optional experiment** |
| 8 | 80 / 160 | 41.5006 | 9.96609e-21 | PASS with almost no margin |
| 6 | 80 / 160 | 33.2005 | 1.84491e-10 | FAIL |

Reducing working precision/order alone changed this runtime by only about1.6%,
which is insufficient evidence of a useful gain from that change. Nine samples
give essentially the same time and coefficient error at both working settings.
The isolated useful change is the sample count, so the optional setting retains
the original working digits and expansion order.

Server evidence is under
`/mnt/WG1/ziyanghuang/agent_build/runs/`, in
`bubble_grid_20261030_a`, `grid_budget_20261030_a_n6`,
`grid_budget_20261030_a_n8`, `grid_budget_20261030_b_n9`,
`grid_budget_20261030_b_n12`, and `grid_budget_20261030_c_n9`.
Each contains `grid/report.json` and the full raw jobs/results.

## Why six fails and eight is marginal

The nodes are `epsilon_i=(100+i)/31622700`, about `3.2e-6` to `3.5e-6`.
The code interpolates `g(epsilon)=epsilon^2 I(epsilon)` by a polynomial of
degree N-1, then reads its epsilon^4 coefficient to obtain the integral's
epsilon^2 coefficient. If the first omitted term is `g_N epsilon^N`, its leading
coefficient error is proportional to

\[
g_N\,[\epsilon^4]\prod_{i=1}^{N}(\epsilon-\epsilon_i)
=(-1)^{N-4}c_{N-2}\,e_{N-4}(\epsilon_1,\ldots,\epsilon_N),
\]

where `e_k` is an elementary symmetric polynomial. Its approximate size is
`binomial(N,4) h^(N-4)` times the omitted integral coefficient. Thus N6 gives
an h^2 effect, N8 an h^4 effect, and N9 an h^5 effect. More working digits cannot
remove this truncation error at fixed sample count and placement.

An independent local calculation replaced **every raw ODE output** by direct
Gamma/hypergeometric function values and performed the same interpolation:

| N | Analytic-input predicted worst error | Worst coefficient/location |
|---|---:|---|
| 6 | 1.84491357639393e-10 | Bubble, epsilon^2, s=-3, mu=7/5 |
| 8 | 9.96608885894383e-21 | Bubble, epsilon^2, s=-3, mu=7/5 |
| 9 | 1.07557216642046e-25 | Tadpole, epsilon^2, mu=7/5; independent of s |
| 12 | 9.11234211535326e-42 | Bubble, epsilon^2, s=-3, mu=7/5 |

These predictions reproduce the observed six/eight/nine-sample results and the
high-precision baseline. Their dominant errors are therefore interpolation
truncation, rather than failed DE transport. The lower-precision twelve-sample
run differs from its analytic-input prediction by about0.1%, still far below
the required coefficient tolerance; at that depth numerical effects begin to
perturb the otherwise tiny truncation residual.

## Cancellation and interpretation

Scaling nodes by their first epsilon value helps numerical conditioning, but
does not eliminate extrapolation from positive samples to epsilon=0.

| N | log10 infinity-norm condition number | log10 raw-relative-error amplification into epsilon^2 coefficient |
|---|---:|---:|
| 6 | 9.62 | 24.89 |
| 8 | 13.95 | 29.36 |
| 9 | 15.85 | 31.21 |
| 12 | 21.91 | 36.95 |

The amplification column is the sum of absolute linear interpolation weights
times the actual analytic tadpole values at mu=1, expressed as a bound from
individual relative input errors to absolute coefficient error. It is a worst-
case bound, not a prediction for correlated transport errors. The JSON output
also records the maximum normalized bound across the entire grid.

Passing a `1e-40` raw-value criterion alone therefore does not establish a
`1e-20` coefficient result. The independent coefficient check remains essential.
For a proposed budget, require that check, several orders of margin, and
stability under a nearby sample count. Eight samples barely pass and fail the
margin criterion; nine pass with useful margin in this particular fixture.

## Reproduction without new server dependencies

`scripts/epsilon_fit_budget_analysis.py` is an optional **local-only** tool,
requiring a Python environment with `mpmath`. It runs no external scientific
executables, starts no server job, and changes no server dependency.

```text
python3 -B /Users/slybgodh/Desktop/abiss-code/Seasyde_claude/agent_build_v0_20261030/scripts/epsilon_fit_budget_analysis.py --output /Users/slybgodh/Desktop/abiss-code/Seasyde_claude/agent_build_v0_20261030/docs/H14_BUDGET_ANALYSIS_20261030.json
```

The command above was actually executed twice on 2026-10-30, at05:17 and05:19
Beijing time, with exit0; the original tool records also show a successful
`mpmath 1.3.0` import at05:11. The JSON is script-generated, not a hand-entered
prediction. **The original command did not capture `sys.executable`, so its
absolute Python interpreter path is not known.** A subsequent check found no
mpmath in either the then-current PATH Python or the bundled runtime. The cause
of that environment difference is unverified; no dependency was installed to
hide this reproducibility gap. The archived JSON records these facts under
`generation_provenance`. Future script executions record Python's absolute
executable, version and mpmath module path automatically. A fresh rerun requires
an independently available mpmath environment. The separate H14 server reports
remain the primary evidence for the actual transport timings and tolerances.

The default uses110 decimal digits. Add repeated `--compare-report` arguments
for locally copied `grid/report.json` files. The script computes independent
analytic values and log-moment coefficient references, reproduces Wolfram's
sample selection exactly, and emits interpolation errors, condition numbers,
noise-amplification bounds and the archived measured comparisons.

The source boundary-generation cost was **not reduced**: H4 computed twelve
samples at its original high precision, and these tests selected subsets of
that existing result. The measured21.47% gain applies to this grid stage,
including its checks, and must not be quoted as an end-to-end AMFlow boundary
plus grid saving or extrapolated to two-loop top-pair production.
