# H20: independent trace and negative-control audit

H15 demonstrated two projected Ward cancellations after actual Kira reduction.
H20 checks whether its nonzero unintegrated traces also agree with independent
Dirac algebra. It reads the saved H15 inputs and outputs; it loads neither
ABISS nor FeynArts and does not rerun Kira.

## Generic dimension formulas

Use the actual original loop routing \(A=k+p_3\), \(B=k-p_4\),
\(q=p_3+p_4\), and external conditions \(p_3^2=p_4^2=m^2\).
Writing \(q\!\!/=A\!\!/-B\!\!/\) in the numerator and applying the
Clifford algebra gives the following two projected numerators before division
by the three loop denominators:

\[
N_1=8m(k\cdot q)[(d-2)k\cdot(p_3-p_4)+s-4m^2],
\]

\[
N_{p_1}=2(k\cdot q)[(2-d)T(k)+8m^2\Delta],
\]

where

\[
T(k)=4[(p_3\cdot k)(p_4\cdot p_1)
 +(p_3\cdot p_1)(p_4\cdot k)-(s/2)(k\cdot p_1)],\qquad
\Delta=p_1\cdot(p_4-p_3).
\]

For H15's specified couplings and fixed color, the actual vertex prefactor is
\((-i)(i)(-i)C_F=-4i/3\). H20 compares these formulas, multiplied by
that factor, with the saved ABISS trace for general `d,s,t,m` and arbitrary
loop scalar products. The formulas are only comparison oracles: no H15
numerator is replaced by them and no Ward relation is used to force a result.

## Independent explicit matrices

A separate interpreter evaluates the saved original `trace_before_evaluation`
using explicit Dirac-representation 4-by-4 gamma matrices, metric `(+---)`,
chiral projectors, and all eight SU(3) generators. It retains the actual matrix
ordering, both internal numerators, couplings, and internal color sums.

Use three exact rational on-shell configurations with `m=1`:

| Case | Beam energy | cos(theta) | General loop momentum |
|---|---:|---:|---|
| backward | 5/4 | -3/5 | (1/7,2/9,-1/5,1/11) |
| central | 5/4 | 0 | (2/7,-1/9,1/5,3/11) |
| forward | 13/12 | 3/5 | (-1/7,1/9,2/5,2/11) |

At each point compare all four actual traces: two projectors with the correct
`q=p3+p4`, and two with the deliberately wrong `q=p3-p4`. All comparisons are
exact rational identities at `d=4`. External on-shell conditions, nonzero loop
denominators, and nonzero sampled traces are also checked.

Finally read both saved wrong-momentum reductions in a fresh Wolfram context,
substitute `d=4-2 eps`, require no remaining `d`, and require nonzero master
coefficients. This independently checks the H15_b package-context issue; the
default source is deliberately b so the check sees the previously unsubstituted
dimension symbol. H15_c separately validates the corrected full pipeline.

## Running

Through the confined one-core worker:

The following is a **JobRunner submission argv example**, shown across lines
with the workspace as its working directory. The probe script does not create
a guarded worker or install confinement itself.

```text
.venv/bin/python scripts/ward_clifford_probe.py \
  --root /mnt/WG1/ziyanghuang/agent_build \
  --output runs/ward_clifford_NEW_RUN
```

Input locations are selectable with `--ward-report` and `--ward-generated`.
All new reports go under the fresh output directory. Source H15 files remain
unchanged. The fixture is `fixtures/ward_clifford/check.wls`.

This strengthens the two projected Ward checks. It does not prove projector
completeness, all electroweak identities, or a full two-loop amplitude.

## Actual result

`runs/ward_clifford_20261030_a/report.json` passed in 8.765376 seconds. All
five checks passed. Both generic-d Clifford formula residuals were exactly
zero, and all 12 explicit gamma-matrix comparisons were exactly zero. All
sampled traces were nonzero before integration. Each original H15_b negative
control, after the independent `d=4-2 eps` substitution, had no residual `d`
and retained two nonzero master coefficients.
