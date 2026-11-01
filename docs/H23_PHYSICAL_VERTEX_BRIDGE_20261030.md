# H23: positive epsilon depth and the physical bare-vertex bridge

H11's accepted Laurent checks cover only the simple pole and finite MI terms.
H13 shows that H6's actual consumer coefficients have a simple epsilon pole,
so the finite graph term also needs the MI coefficient of epsilon^1. H23 closes
that specific gap using the existing twelve actual H11 upper-sheet solutions.
No analytic values are substituted for their numerical seeds or samples.

Use `s=5`, `m^2=1`, `t=u=-3/2` (cos(theta)=0), the actual H6 coefficients,
and the same fixed-color ordered-interference conventions as H13. This remains
one bare graph; it is not a renormalized full amplitude or a cross section.

## Independent physical-sheet epsilon coefficients

For `A(z)=1-5z(1-z)`, `beta=1/sqrt(5)`, `z-=(1-beta)/2`, and
`rho=(1-beta)/(1+beta)`, define

\[
M_n=2\int_0^{z_-}\log[A(z)]^n dz+
\int_{z_-}^{z_+}(\log[-A(z)]-i\pi)^n dz,
\qquad
B(\epsilon)=\Gamma(\epsilon)\sum_{n=0}^3
\frac{(-\epsilon)^n M_n}{n!}+O(\epsilon^3).
\]

The `-i pi` logarithm is the physical `+i0` denominator prescription. The
first four moments independently determine the MI series through epsilon^2.
For stable endpoint integration the fixture uses exact changes of variables:

\[
M_n^+=2z_-\int_0^\infty e^{-u}
[-u+\log(1-\rho+\rho e^{-u})]^n du,
\]

\[
M_n^-=\beta\int_0^\infty e^{-u}
[\log((s-4)/2)-u+\log(1-e^{-u}/2)-i\pi]^n du.
\]

These are smooth, exponentially decaying direct parameter integrals, not a
fit to AMFlow samples. Their finite term is separately checked against H11's
known expression, including positive imaginary part `pi/sqrt(5)`.
The finite-epsilon oracle remains the independently derived H11
Gamma/hypergeometric/Beta expression.

## Acceptance

Check both MIs at epsilon powers `-1,0,+1,+2` against the direct moment series
with normalized error `1e-20`. Only after recording that depth check, compare
the physical graph by the three H13 routes: actual samples then fit, fitted
MIs then convolution, and parameter-moment MIs with the same consumer.
Graph pole and finite coefficients must agree to `1e-20`; sample comparisons
to `1e-40`. Keep all unchopped false higher poles and require `1e-25`.

The conversion is `I_ABISS_raw=i*pi^(2-eps)*I_AMFlow`; the original graph
already carries its loop measure. Explicit SU(3) gives fixed-color `CF=4/3`.
No extra `Nc`, `2 Re`, Euler-gamma factor, counterterm, or subtraction is added.
All three graph routes share the H6 consumer, so they do not independently
verify its full graph coefficients.

## Execution

Through the existing confined CPU100 worker, timeout 180 seconds:

The following is a **JobRunner submission argv example**, shown across lines
with the workspace as its working directory. The probe script does not create
a guarded worker or install confinement itself.

```text
.venv/bin/python scripts/physical_vertex_bridge_probe.py \
  --root /mnt/WG1/ziyanghuang/agent_build \
  --output runs/physical_vertex_bridge_NEW_RUN
```

Choose a new output directory for each attempt; existing evidence is preserved.
H6 and H11 locations are explicit optional arguments. The new fixture is
`fixtures/physical_vertex_bridge/check.wls`. It reads all historical results
without changing them and invokes only a new Wolfram postprocessing job.
Accepted H11 and H13 definitions and reports remain unchanged.

## Bounded-oracle repair after the first attempt

Attempt `runs/physical_vertex_bridge_20261030_a` reached the direct log moments
but exceeded the 180-second guarded budget (182.8811 seconds including cleanup,
exit 124). Its original infinite-interval integration requested 85 accuracy
digits; no scientific result was accepted from that timeout.

The next attempt keeps the same formulas and all acceptance tolerances, but
integrates the smooth transformed integrands over the segments
`{0,1,5,20,50,200}` with working precision 80 and accuracy/precision goals 50.
For `u>=200`, both logarithm moduli are bounded by `u+5`. The two region weights
sum to one, so for every retained moment `n<=3` the absolute omitted tail is at
most

\[
e^{-200}[205^3+3(205)^2+6(205)+6]\approx1.21\times10^{-80}.
\]

This is a truncation bound, not a claimed bound on numerical quadrature error.
The report records the integration settings, each moment's elapsed time, and
the tail bound. The independent finite-term closed form must still agree to
`1e-40`, and the original MI and graph acceptance thresholds are unchanged.
No interpolation is used as an oracle.

## Actual accepted result

`runs/physical_vertex_bridge_20261030_b/report.json` passed all 12 checks in
6.791011 seconds. The three moment integrations took approximately 0.085,
0.054, and 0.055 seconds; the common absolute tail bound was
`1.20986268156e-80`.

Both physical MIs were independently verified through epsilon^2, including
the required epsilon^1 coefficients. The bubble epsilon^1 coefficient was
approximately `-0.308811449664 + 1.99895927126 I`; its normalized comparison
error was about `1.02e-48`. The finite graph term agreed between the three
assembly routes, with the largest observed normalized difference about
`2.36e-46`. These are observed residuals; the accepted Laurent threshold is
still `1e-20`, not a claim of 46 certified physical digits.

This closes the H11 positive-epsilon-depth gap for this particular H6 consumer
at this one physical point. It adds no counterterms and does not promote the
bare ordered interference into a complete renormalized amplitude.
