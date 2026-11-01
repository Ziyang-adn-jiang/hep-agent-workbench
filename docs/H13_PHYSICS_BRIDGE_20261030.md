# H13: one generated vertex, from reduction to numerical assembly

This experiment consumes the accepted H6_b graph coefficients and the accepted
H8 baseline grid. It does not regenerate a graph, repeat Kira, rerun AMFlow, or
claim a physical cross section. The same bare photon-mediated top QCD vertex
is now the object that connects the generation, reduction, and numerical stages.

## Why the generated family routing is legal

The FeynArts graph contains the three loop denominators

\[
k^2,\qquad (k+p_3)^2-m_t^2,\qquad(k-p_4)^2-m_t^2.
\]

Its actual generated kinematics retains massless incoming electrons,
\(p_1^2=p_2^2=0\), outgoing \(p_3^2=p_4^2=m_t^2\), and
\(p_4=p_1+p_2-p_3\). The generated family is

\[
D_1=q_1^2,\quad D_2=(q_1+p_1)^2-m_t^2,\quad
D_3=(q_1-p_2)^2-m_t^2,\quad D_4=(q_1+p_1-p_3)^2.
\]

Set \(k=q_1+p_1-p_3\). Then \(D_4=k^2\),
\(D_2=(k+p_3)^2-m_t^2\), and \(D_3=(k-p_4)^2-m_t^2\).
The first slot is an auxiliary denominator for numerator scalar products.
A massive propagator containing `p1` does not change the mass of the external
electron. The name `box$A1$6` labels the completed family, not the number of
physical lines in this selected triangle graph.

Evidence under `runs/one_loop_adapter_20261030_b/generated`:

- `loop_feynarts.m`: actual selected FeynArts amplitude.
- `interferences/dim4/no_shift/Contribution_1_1.m`: original loop routing.
- `interferences/dim4/Contribution_1_1.m`: shifted denominator signs.
- `input/kinematics.m`, `input/integral_families.m`, and
  `kira_run/box$A1$6_mt/config/{kinematics,integralfamilies}.yaml`.

This is an algebraic denominator-routing proof. H6's existing exact export
roundtrip starts with the already shifted expression. H13 does not promote that
check into an independent proof of the complete pre-shift numerator mapping.

## Master and normalization adapter

The actual Kira/ABISS basis order is

```wl
{userIntegral[box$A1$6,{mt},0,1,0,0],
 userIntegral[box$A1$6,{mt},0,1,1,0]}
```

After \(\ell=q_1+p_1\), these are the massive tadpole and equal-mass bubble
with external invariant \((p_1+p_2)^2=s\). They match H4/H8's two actual
AMFlow masters. The massless-gluon on-shell triangle is reducible to this basis;
its reduction has factors `d-4`, so positive epsilon orders of the bubble carry
information needed by the finite graph coefficient.

The installed ABISS source sets `PrefactorPerLoop -> 1/(I Pi^(dim/2))`
in `vendor/Abiss/Abiss.m` (line 2700 in the inspected copy), while
`src/templates/template_AMFlow.m` divides the AMFlow result by that prefactor
(line 47 in the inspected copy). The report records the actual matching source
lines dynamically. Thus at one loop,

\[
I_{\rm ABISS,raw}=i\pi^{2-\epsilon}I_{\rm AMFlow},\qquad d=4-2\epsilon.
\]

The original graph coefficients already contain the loop measure
\((2\pi)^{-d}\). Do not add it a second time. No extra
\(e^{\gamma_E\epsilon}\) is introduced.

The fixture explicitly evaluates all eight Gell-Mann generators
\(T^a=\lambda^a/2\). The residual fixed-color sum
\(\sum_{a,c}T^a_{1c}T^a_{c1}\) must equal \(4/3\) exactly. It does not
add another color sum, an `Nc` factor, or `2 Re`. The existing ABISS object is
an ordered loop/Born interference, with initial spin averaging.

## Fixed small benchmark

Use the accepted H8 baseline `runs/bubble_grid_20261030_a/grid`, not a later
budget-reduction trial. It has 12 finite epsilon samples and nine Euclidean
points: \(s=-1,-2,-3\), \(m_t^2=1,6/5,7/5\). Choose
\(t=u=m_t^2-s/2\). Set `EL=GS=1`, `gAl=1`, `gAu=-2/3`, and the
renormalization scale \(\mu_R=1\). Grid variable `mu` means mass squared;
it is distinct from the ABISS renormalization scale.

After substituting `d=4-2 eps`, the fixture computes the exact generic epsilon
valuation of each rational consumer coefficient. The inspected denominators
have at most a simple epsilon pole. Therefore MI coefficients through `+1`
suffice for the finite term; H8's retained `+2` covers the requirement.
The exact reported valuations, rather than this static bound, are the final
evidence. A generic residue check also verifies cancellation of the apparent
double pole between the two master contributions.

For every point compare three routes:

1. Substitute the actual finite-epsilon AMFlow samples into the consumer,
   then fit the graph Laurent series.
2. Fit the same actual MI samples first, then convolve the fitted coefficients
   with the epsilon-dependent consumer coefficients.
3. Use independent tadpole gamma functions and bubble Feynman parameter
   integrals, then assemble with the same consumer coefficients.

Finite-epsilon values must agree to normalized error `1e-40`; simple-pole and
finite Laurent coefficients to `1e-20`. Unchopped spurious `eps^-3` and
`eps^-2` coefficients must be below `1e-25`. The raw fitted polynomials and
all comparisons are saved. No pole is set to zero to make a check pass.

All routes share the ABISS consumer coefficients. Agreement establishes the
numerical assembly, epsilon-depth, and normalization interfaces. It does not
independently validate the full graph amplitude, the Feynman rules, the complete
one-loop correction, renormalization, or an observable. Physical top-pair
production additionally needs continuation above \(s=4m_t^2\), the specified
\(+i0\) branch, and the missing diagrams and counterterms.

## Confined execution

Run through the existing guarded worker on one CPU, with a fresh output
directory. The script only invokes a Wolfram analysis; source inputs are read
in place and all output stays below `--output`.

The following is a **JobRunner submission argv example**, shown across lines
with the workspace as its working directory. The probe script does not create
a guarded worker or install confinement itself.

```text
.venv/bin/python scripts/physics_bridge_probe.py \
  --root /mnt/WG1/ziyanghuang/agent_build \
  --output runs/physics_bridge_NEW_RUN \
  --h6-report /mnt/WG1/ziyanghuang/agent_build/runs/one_loop_adapter_20261030_b/report.json \
  --h6-generated /mnt/WG1/ziyanghuang/agent_build/runs/one_loop_adapter_20261030_b/generated \
  --grid-report /mnt/WG1/ziyanghuang/agent_build/runs/bubble_grid_20261030_a/grid/report.json \
  --grid-work /mnt/WG1/ziyanghuang/agent_build/runs/bubble_grid_20261030_a/grid/work
```

Implementation: `scripts/physics_bridge_probe.py` and
`fixtures/physics_bridge/check.wls`. This document describes the experiment;
a successful result must be established by a fresh guarded execution report.

## Actual result

The guarded CPU100 run `runs/physics_bridge_20261030_a/report.json` passed in
9.5945 seconds. All seven checks passed, including all nine points and the
three numerical assembly routes, exact normalization conversion, explicit
fixed-color `CF=4/3`, and cancellation of the apparent double pole. This is
the first accepted bridge between the same H6 generated graph's actual
reduction coefficients and the H4/H8 actual AMFlow numerical values.
Both generic consumer epsilon valuations were exactly `-1`, so both masters
are needed through `+1` for the finite term.

Provenance detail: this initial report's `normalization_source.line` is the
nonempty-line ordinal produced by `ReadList[..., String]` (2384 and 30), not
the physical editor line number. The matching source text and paths are
correct; physical line numbers in the inspected files are 2700 and 47.
Attempt `runs/physics_bridge_20261030_b/report.json` fixed this metadata with
newline counting and passed again in 12.5228 seconds. It reports physical
source lines 2700 and 47 and is the preferred complete H13 evidence. No
scientific formula, precision, input, or acceptance threshold changed.

The result remains a Euclidean graph-assembly and adapter check. It does not
by itself provide an independent calculation of the graph coefficients or a
physical cross section.
