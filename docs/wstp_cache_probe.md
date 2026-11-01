# H32: one persistent official C++ matrix cache

This isolated microbenchmark repeats the same already-validated H8 segment
eight times: `eps_001/m1_s1`, varying mu from1 to6/5 at fixed s=-1. All eight
runs start from the original actual AMFlow boundary, not the preceding run's
endpoint. It uses the official C++ WSTP interface without changing installed
code or the existing grid default.

## Official signatures and cache evidence

The installed `DESolver.m` exposes:

```wolfram
LoadSystem[id, de, boundary, initialPoint]
RegularRun[id, {initialPoint, finalPoint}]
BC[id]
P[id]
```

`LoadSystem` calls `diffeqcache` at line1170. `RegularRun` calls `calcrun` with
a `Null` matrix and the same system identifier at line1216. The installed
`src/link.cxx` stores the prepared system at lines176–195. In `calcrun`,
lines303–311 select the cached system and reset it; a cache miss instead calls
`setupDE`. This fixture loads exactly once, then restores only the documented
public `BC[id]` and `P[id]` state before each of eight calls. A successful CPP
call with the `Null` matrix and this identifier follows the cached branch.

The existing strict wrapper requires a real TCPIP C++ `LinkObject` and aborts
instead of falling back to Mathematica. Exactly one confirmed link record is
required. The matrices and numerical boundary are read from the original H8
files. Every result must agree both with H8's standalone result and with the
independent Gamma/parameter oracle to normalized error below `1e-40`.

## Numerical settings and a public-interface distinction

Working precision154, order308, extra order50 and rationalization precision100
are retained. The unmodified official `WSTPOptions` at DESolver.m:155 passes
`RunLength=0`; this explicit point-list operation does not call `run_segment`.
The standalone YAML uses `RunLength=1000` for segment construction. The tested
safe short interval has the same start/end list. This distinction is recorded
rather than silently rewriting the upstream interface to hide it.

The independent oracle is outside the timed transport section. The report
separately records package import, strict link/default-option initialization,
one `LoadSystem`, all eight `RegularRun` wall times, and the last-seven median.
The outer report also retains the full kernel/process elapsed time. Per-call
warm timings alone are not an end-to-end speedup measurement.

## Root-finder thread confound

The companion standalone profiling experiment identified heavy system CPU
and voluntary context switches outside `regular_run`. It also tests the
official MPSolve `MPS_JOBS` environment setting. This cache microbenchmark
**inherits that variable unchanged** and records its actual value, including
null when unset. It never silently sets it. The two effects—controlling the
root-finder's thread count and retaining a prepared matrix—must be compared
with their settings stated explicitly. A gain relative to an oversubscribed
standalone baseline is not evidence that a persistent cache remains necessary
after the thread setting is corrected.

## Execution

Deploy the new `fixtures/wstp_cache/run.wls`, `scripts/wstp_cache_probe.py` and
this document. The existing strict-link fixture and helper modules are read
without modification. Through the confined CPU100 JobRunner, timeout120s:

```text
python3 /mnt/WG1/ziyanghuang/agent_build/scripts/wstp_cache_probe.py
  --root /mnt/WG1/ziyanghuang/agent_build
  --output /mnt/WG1/ziyanghuang/agent_build/runs/wstp_cache_20261030_a
```

The output must be new. The source defaults to
`runs/bubble_grid_20261030_a/grid/report.json`; `--grid-report` can specify it
explicitly. Outputs, kernel caches and link evidence remain in the new attempt.
The old scientific results are read-only. No production workflow or grid
policy is switched by this test.

This evaluates reuse of one two-master matrix for one epsilon and one segment.
It does not yet measure a full grid, multiple epsilon caches, changing fixed
invariants, memory growth or worker recovery.

## First attempt and isolated oracle repair

Attempt `runs/wstp_cache_20261030_a` retained a real CPP link and eight results
agreeing with the standalone values, but the overall check correctly failed:
the independent parameter integral remained unevaluated. The first diagnostic
was `NIntegrate::seprec`. The imported official DESolver sets global
`$MaxExtraPrecision=Infinity` at DESolver.m:150; NIntegrate's singularity handler
requires a finite real extra-precision value or Automatic. Later formatting
of the unevaluated error expression converted its option integers to padded
reals, which was a downstream symptom rather than the original call settings.

The sole repair locally sets `$MaxExtraPrecision=50` inside the independent
oracle's `Block`, computes the angular integral first, requires `NumberQ`, then
multiplies by Gamma and checks the final numerical vector. The package-global
setting and all solver operations remain unchanged. Working precision110,
accuracy/precision goals85 and the final `1e-40` acceptance criterion are
unchanged. Attempt a remains failed evidence; the repaired attempt uses a new
output directory.

## Accepted second attempt and bounded performance interpretation

`runs/wstp_cache_20261030_b/report.json` passed all three checks. Eight repeated
results agreed with both the original standalone result and the independent
parameter oracle below the unchanged normalized `1e-40` threshold. The actual
environment was **`MPS_JOBS=1`**, and one strict official CPP link was confirmed.
The consolidated evidence is
`experiments/20261030_3h/H32_real_wstp_cache_b.json` under the server root.

| Measured component | Wall time |
|---|---:|
| Entire guarded worker, including startup and validation |7.101968 s|
| Strict TCPIP link and default-option initialization |0.491221 s|
| One `LoadSystem` |0.006038 s|
| Sum of all eight `RegularRun` calls |0.143788 s|
| Median of calls2–8 |0.002552 s|

Calls1,6 and7 showed approximately0.043–0.0445-second spikes. The warm median
therefore does not describe the total cost of these eight calls, and neither
measure includes the cold link and kernel startup by itself. The source of
the spikes was not established in this test.

This establishes that the official persistent cache interface is usable for
this one validated segment. **It remains a candidate; the grid's default
backend is not switched.** Its warm median must not be quoted as a whole-grid
speedup. The standalone comparison must use the same `MPS_JOBS=1` condition,
and a future adoption decision would need a complete rib/cache test including
setup and lifecycle costs. The installed package and all numerical thresholds
remain unchanged.

The successful result also retains the public-interface distinction stated
above: WSTP uses `RunLength=0` with an explicit two-endpoint list, while the
standalone job uses `RunLength=1000` when constructing that safe short segment.
This experiment does not establish identical automatic route construction
between the two interfaces.
