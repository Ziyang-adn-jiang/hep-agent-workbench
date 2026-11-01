# Physical bubble spine/ribs grid seeded by an actual AMFlow calculation

This probe connects the successful absolute-boundary experiment to two-variable
transport and Laurent reconstruction. Its boundary vectors are read directly
from the real AMFlow output of `absolute_boundary_20261030_c`; analytic formulae
are used only for checking the equations and final values.

## Family and differential equations

Use the same measure and `+i0` propagators as the absolute-boundary probe, with
`D=4-2 epsilon`, `mu=m^2`, and master vector `F=(T,B)`:

\[
T=-\Gamma(\epsilon-1)\mu^{1-\epsilon},\qquad
B=\Gamma(\epsilon)\int_0^1[\mu-sz(1-z)]^{-\epsilon}\,dz.
\]

The physical DE matrices are

\[
\partial_sF=A_sF,\quad A_s=\begin{pmatrix}
0&0\\
\dfrac{2(1-\epsilon)}{s(4\mu-s)}&\dfrac{\epsilon s-2\mu}{s(4\mu-s)}
\end{pmatrix},
\]

\[
\partial_\mu F=A_\mu F,\quad A_\mu=\begin{pmatrix}
\dfrac{1-\epsilon}{\mu}&0\\
-\dfrac{2(1-\epsilon)}{\mu(4\mu-s)}&\dfrac{2(1-2\epsilon)}{4\mu-s}
\end{pmatrix}.
\]

They follow from parameter integration by parts. With `D(z)=mu-s z(1-z)`,
integrating the derivative of `(2z-1) D(z)^(-epsilon)` gives

\[
2\mu^{-\epsilon}=(2-4\epsilon)\int_0^1D(z)^{-\epsilon}dz
+\epsilon(4\mu-s)\int_0^1D(z)^{-\epsilon-1}dz.
\]

Combining this identity with
`mu d_mu B + s d_s B = -epsilon B` yields both rows. Before transporting, the
probe requires the exact matrix identity
`d_mu As - d_s Amu + As.Amu - Amu.As = 0`, and checks derivatives independently
by differentiating the parameter integral at two finite epsilon values.

## Route and inherited precision

The real boundary point is `(s,mu)=(-1,1)`. The spine follows
`mu=1 -> 6/5 -> 7/5` at `s=-1`. At each anchor, a rib follows
`s=-1 -> -2 -> -3`. This gives nine points. At the last point, a second route
first follows the rib at `mu=1`, then transports from `mu=1` directly to `7/5`
at `s=-3`. The grid lies wholly in a regular Euclidean domain.

Each of the twelve epsilon samples uses eight grid edges and one alternative
edge: **108 actual standalone C++ RegularRun calls**. Every child uses one
thread and inherits the outer CPU affinity. Equations retain their rational
epsilon dependence; `Numeric` substitutions evaluate epsilon and the fixed
kinematic variable only for the individual C++ call.

Working precision and expansion orders are read from the actual boundary
configuration: the accepted seed used 154 working digits, order308, and
extra order50. No analytic value replaces any input boundary.

## Acceptance and evidence

At all nine points, the independently evaluated parameter integral must agree
with every finite-epsilon sample within normalized error `1e-40`. Independent
scaled interpolation of `epsilon^2 F` must reproduce coefficients from
`epsilon^-1` through `epsilon^2` within `1e-20`. Its unchopped apparent double
pole must remain below `1e-25`. The two routes to `(-3,7/5)` must agree within
`1e-40`. Normalized error means `abs(value-reference)/max(1,abs(reference))`.

The independent coefficient oracle uses parameter-integral logarithmic moments
and the analytic gamma-function series. No `Chop` is applied to the fitted
grid coefficients. All matrices, inherited seeds, individual C++ jobs and
solutions, reconstructed coefficients, and validation reports are retained.

Submit through the guarded runner, with one CPU and a 600-second outer limit:

```text
/usr/bin/python3 ROOT/scripts/bubble_grid_probe.py
  --root ROOT
  --output runs/RUN_ID/grid
  --seed-report ROOT/runs/absolute_boundary_20261030_c/boundary/report.json
```

Only a new output directory is accepted. The top-level `report.json` records
the seed provenance, mathematical preparation checks, all subprocess commands,
and final grid comparison. `work/progress.json` provides bounded edge progress.
This is still a one-loop integration fixture, with no claim about two-loop
top-pair amplitudes, physical thresholds, production runtime, or epsilon depth
required by a full amplitude.
