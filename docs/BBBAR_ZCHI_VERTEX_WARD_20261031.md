# Actual Z/χ → bb̄ Ward verification

The complete bare one-loop background-Z/background-Goldstone vertex identity
passed 49 checks. The separate local-counterterm and numerical on-shell
closure passed 13 checks. Both use actual newly generated vertices, not a
single selected diagram or a zero inferred from a conserved electron current.

## Objects and convention

The generator uses `SMbgfQCD_Anglerfish_Modified`, `Lorentzbgf`, no quark
mixing and quantum gauge ξQ = 1. It retains every one-particle-irreducible
diagram: 15 Zbb̄ diagrams and 13 χbb̄ diagrams. It also generates both tree
vertices and both local CT vertices. The matching seven actual bb
self-energy diagrams are read from the previously verified Ahat Ward
generation without modification.

The convention follows [hep-ph/9410338, Eq. (24) and
(37)](https://arxiv.org/pdf/hep-ph/9410338). The actual FeynArts amplitude
normalization and outgoing spinor orientation give the tested combination

```text
q·VZ − i MZ Vχ
  + e [ S(pb)(gL PL+gR PR) − (gR PL+gL PR) S(−pbbar) ] = 0.
```

Here gL/gR are the installed `gZdL`/`gZdR`. The matrix at the right of the
first self-energy and the matrix at the left of the second are inserted
into the actual fermion chains **before** taking traces. Multiplying the
old photon self-energy projection by a scalar charge would not implement
this axial identity. The relative χ phase is fixed by the original tree
vertices and independently passes the tree-level on-shell identity.

The external bottoms are on shell, with `q=pb+pbbar`, `q²=s` and
`pb²=pbbar²=mb²`. Both independent scalar and pseudoscalar projections are
tested. Their directly computed Gram matrix is
`diag(2(s−4mb²),2s)`, which is nondegenerate at the benchmark. No external
electron current appears in this calculation.

## Bare exact check

The direct trace and exact colour machinery are copied from the frozen
verified Ahat projector into separate new files. The new projector keeps
all coupling factors, the original chiral order, and the installed ABISS
Kreimer trace prescription. Every projected bare object is also passed
through the existing dimension-remainder decomposition. All 42 projected
objects—the 28 vertices and the seven self-energies on two sides—have exactly
zero D6/D8 remainder in this particular longitudinal test.

The new denominator reducer permits unequal masses on the two outer
triangle propagators. It retains six independent scalar triangle functions
alongside bubble and tadpole functions. Their coefficients cancel only after
forming the actual complete Ward combination. No Ward equation is used as
a substitution rule and no surviving integral is discarded. Scalar triangle
symmetry under exchange of the two equal-mass external legs is implemented
by the corresponding loop shift.

The final scalar and pseudoscalar residuals are both exactly zero at symbolic
s and masses. The wrong χ phase and omission of the real χ vertex both give
nonzero residuals. The axial self-energy RHS is itself nonzero; the test
therefore does not assert that a massive Z vertex is transverse by itself.

Attempt a1 exposed an interface issue: a few source vertices contain the
explicit FeynArts names `CW`/`SW`, whereas the coupling file uses `cw`/`sw`.
The residual consisted only of those unmatched aliases. Attempt a2 adds the
explicit alias map and preserves the original a1 evidence. No phase,
coupling value or acceptance criterion was changed.

## Local CT identity and numerical closure

The installed model's `RenConst` definitions at lines 1468–1480 imply

```text
dZH1 = −2 de1/EL + dSWsq1/sw² + dMWsq1/mw².
```

This relation removes the pure-parameter bracket in the actual χbb CT,
leaving the mass and fermion-field CT terms. It is derived from the source
BFM field relations, not adjusted to match the numerical result. The exact
local CT Ward identity passes after applying the already documented,
isolated CMS continuation of diagonal bottom field counterterms to the
two-point CT. The original model stays unchanged. Keeping the original
Hermitian conjugates or dropping the BFM Higgs-field relation gives nonzero
negative controls.

For the independent numerical check, the complete `q·VZ−iMZVχ` combination
contains only bubbles and tadpoles. These are evaluated with the independent
Feynman-parameter reference integrator at working precision 100 and goal 65.
The comparison uses the original archived OS constants from

```text
/mnt/WG1/j.fagnoni/OS_CT_reps/1LCT_BFM/EW+QCD/1LCT_EW+QCD.m
```

The point is `s=6561 GeV²`, `mb=4.18 GeV`, `μ=1 GeV`, with the original
complex W/Z masses. The raw measure and `μ^(2ε)/(2π)^D` prefactors are retained.
Generated external colour is fixed to 1,1. The archived two-index external
colour identities in the mass CT therefore equal one; no final-colour sum
or factor Nc is introduced, and three-index colour generators are untouched.

The EW `EL³` and QCD `EL GS²` sectors are tested separately in both
projections at ε⁻¹ and ε⁰, using the fixed scaled-error criterion `1e-15`.
All eight comparisons pass. Representative pseudoscalar bare combinations,
whose CT contributions have the opposite sign, are:

| Sector | ε⁻¹ | ε⁰ |
|---|---|---|
| EW | 1142.9212605766 + 70.3375723016 i | −8006.0532758236 − 571.6451947934 i |
| QCD | 1669.2117769041 + 2.9655670488 i | 711.9512428278 + 1.2648719445 i |

These are projected Ward combinations with the stated couplings stripped,
not cross sections or physical form factors. The numerical residuals are
zero at the retained arithmetic precision; this is reported as passing the
fixed 15-digit criterion, not as a new 60-digit accuracy certification.
Omitting the local CT gives a nonzero result. The first numeric attempt is
retained: it was rejected because the archived external colour identities
had not yet been evaluated, rather than accepting symbolic `Re`/`Im`
expressions as numerical output.

## Evidence and runtime

All server paths below are under `/mnt/WG1/ziyanghuang/agent_build`:

```text
experiments/goal_5h_20261031/zward-a1/generate_report.json
experiments/goal_5h_20261031/zward-project-a1/project_report.json
experiments/goal_5h_20261031/zward-reduce-a2/reduce_report.json
experiments/goal_5h_20261031/zward-reduce-a2/work/zward_reduced.m
experiments/goal_5h_20261031/zward-ct-a2/report.json
experiments/goal_5h_20261031/zward-ct-a2/work/zward_ct_numeric_evidence.m
```

Successful stage wall times, including the launcher/Wolfram startup, were
approximately 11.17 s generation, 25.97 s projection, 75.53 s exact
reduction, and 16.93 s CT/numerical checking. Jobs used CPU 100 and the
confined JobRunner. Source files are `fixtures/bbbar_zward/*.wls`,
`scripts/bbbar_zward.py`, and `scripts/bbbar_zward_ct.py`. The existing Ahat,
AA, neutral two-point and reference-integrator files were not changed.

## Scope and remaining distinctions

This verifies the full generated **on-shell longitudinal Z/χ bb̄ pair**,
including its local CT identity and independent numerical on-shell closure
through ε⁰. It is not a complete off-shell tensor-form-factor proof, a
quantum-gauge-parameter scan, or a complete scattering-amplitude Ward audit.
The 1PI vertices and self-energies consistently exclude reducible Higgs
tadpole insertions. Unlike the neutral χχ identity, this vertex identity has
no separate explicit TH term.

The numerical CT library is validated here as supplied; its original
generation card and every claimed scheme label are not reconstructed by
this test. For a future massless-electron check, me must be set consistently
in the corresponding open-electron-chain vertex and self-energy sector.
Then χee and the on-shell RHS simplify to zero. Merely zeroing external
spinors while leaving a different electron mass in that same open chain is
not the same exact Ward problem.
