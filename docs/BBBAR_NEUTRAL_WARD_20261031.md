# Actual neutral BFM Ward identities, 2026-10-31

The new independent check passed all nine checks using 116 freshly generated
one-loop diagrams. It covers AZ, Aχ, AH, ZZ, Zχ, χχ and the separate Higgs
tadpole. The existing AA calculation and its files remain frozen.

## Definition and phases

The primary convention is [Denner, Weiglein and Dittmaier,
hep-ph/9410338](https://arxiv.org/pdf/hep-ph/9410338), Eq. (24)–(30):
all vertex-function momenta are incoming; the vector leg carries q. For the
loop parts, the relevant projections are

```text
ΓVV,qq = −i s ΣVV,L
ΓZχ,q  =  i s ΣZχ
Γχχ    =  i Σχχ
ΓH     =  i TH
```

Thus the checks on actual amputated amplitudes use

```text
ΓAZ,qq = ΓAχ,q = ΓAH,q = 0
ΓZZ,qq + i MZ ΓZχ,q = 0
ΓZχ,q − i MZ Γχχ + i e ΓH/(2 cw sw) = 0
```

The phases were fixed before the calculation. The installed model agrees
with the paper's χ–fermion and ZχH tree vertices: the down-type χ vertex has
left/right coefficients `−e mf/(2 sw MW)` and `+e mf/(2 sw MW)`, and the
ZχH vertex is `e(pχ−pH)/(2 cw sw)`. No sign was fitted to a residual.

The paper's 1PI self-energies omit reducible tadpole insertions and keep TH
explicit. The new generator follows that definition. It does **not** set the
bare TH to zero using a renormalized tadpole convention.

## Actual graph inventory

| Object | Diagrams | Fermion loops | One-denominator diagrams |
|---|---:|---:|---:|
| AZ | 17 | 9 | 4 |
| Aχ | 9 | 9 | 0 |
| AH | 13 | 9 | 0 |
| ZZ | 26 | 12 | 6 |
| Zχ | 13 | 9 | 0 |
| χχ | 21 | 9 | 8 |
| TH | 17 | 9 | 17 |

FeynArts uses the installed `SMbgfQCD_Anglerfish_Modified`/`Lorentzbgf` model,
no quark mixing and quantum gauge ξQ = 1. Two-point generation uses
`ExcludeTopologies->{Tadpoles}`. The installed `Topology.m` defines this as
`Loops[1]`, according to the number of legs attached to the collapsed loop.
The two-point seagulls, whose collapsed loop has two attached legs, remain.
The one-point TH set is generated separately with `CreateTopologies[1,1->0]`.

No external on-shell condition, polarization sum or conserved electron
current is used. All required external vector indices must be present in
the fresh amplitudes. For scalar external fields, internal Lorentz indices
are not mistaken for external indices.

## Independent exact integration

The fixture evaluates the real generated numerators with the installed
ABISS trace algebra and contracts only actual external vector indices.
It preserves dimension d. Every contracted numerator is reduced to scalar
tadpole and bubble placeholders A(m) and B(m0,m1), with no numerical
evaluation or matching to counterterms.

For routing `D0=k²−m0²`, `D1=(k−q)²−m1²`, let
`Δ=s+m0²−m1²`. The exact moments used are

```text
∫ 1/(D0 D1)      = B
∫ k²/(D0 D1)     = A(m1)+m0² B
∫ (k·q)/(D0 D1)  = [A(m1)−A(m0)+Δ B]/2
∫ (k·q)²/(D0D1)  = [(2s+Δ)A(m1)−Δ A(m0)+Δ² B]/4
```

These follow directly by expanding `2 k·q=D0−D1+Δ` and shifting the loop
momentum in dimensionally regulated tadpoles. The scalar bubble is symmetric
under interchange of its two masses. The common prefactor
`i μ^(4−d)/(2π)^d` is removed consistently from every loop object; the
different powers of e in the tadpole and two-point functions are retained.

Parameter reduction uses only `MW=cw MZ` and `cw²+sw²=1`, with the installed
coupling rules. These algebraic bare identities are holomorphic and admit
the complex-mass continuation used by the project. No mass conjugation is
inserted into a 1PI function. Fermion masses, s and d remain symbolic.

## Observed results and controls

All five physical residuals are exactly zero. Three negative controls are
nonzero:

- Removing the actual AZ seagulls leaves
  `e² s A(MW) [−1−2cw²+2cw² d]/(cw sw)` after imposing `MW=cw MZ`.
- Removing the separately generated TH leaves the nonzero tadpole expression
  required by the broken-symmetry identity.
- Reversing the fixed Zχ phase makes the ZZ–Zχ residual nonzero.

Every one of the 116 generated diagrams is accounted for. The source
generation passed eight checks in 16.168 seconds; the contraction and exact
integration passed nine checks in 12.250 seconds, including Wolfram startup.
Both used CPU 100 and the confined JobRunner with writes limited to
`agent_build`.

Server evidence:

```text
experiments/goal_5h_20261031/ward-neutral-a1/generate_report.json
experiments/goal_5h_20261031/ward-neutral-a1/check_report.json
experiments/goal_5h_20261031/ward-neutral-a1/work/neutral_ward_exact_evidence.m
```

The work directory also retains each object's actual FeynArts amplitude,
field insertion list, contracted per-diagram numerator and integrated
expression. Entry points are `scripts/bbbar_neutral_ward.py` and the two
`fixtures/bbbar_selfenergy/ward_neutral_*.wls` files.

## Scope

Together with the separate AA result, this verifies the **bare neutral
two-point identities** of the installed one-loop BFM model at ξQ = 1. It
does not establish the charged W identities, every three-point Ward identity,
the full scattering amplitude, or a scan over the quantum gauge parameter.
It also does not establish the provenance of the archived numerical CT
library or independently validate every renormalization prescription. Those
are separate checks; in particular a PRTS renormalized tadpole condition is
not a reason to discard TH from this bare identity.
