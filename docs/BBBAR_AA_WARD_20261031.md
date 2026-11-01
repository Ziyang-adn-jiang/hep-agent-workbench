# Independent background-photon self-energy Ward check

This check regenerates the complete bare one-loop background-photon two-point
function in the installed `SMbgfQCD_Anglerfish_Modified` model, using
`Lorentzbgf`, no quark mixing, and quantum gauge parameter ξ = 1. It does not
insert the photon into an electron current and does not use a polarization
sum. The external momentum remains off shell and symbolic.

The actual FeynArts call is `CreateTopologies[1,1->1]`, followed by
`InsertFields[...,{V[10]}->{V[10]}]` and
`CreateFeynAmp[...,Truncated->True,GaugeRules->{_GaugeXi->1}]`.
The installed generic model's truncation rules remove external wavefunctions,
not the vertex Lorentz indices. The generation checks require both open
external indices and reject any surviving polarization vector.

The generated set has 17 diagrams: nine charged-fermion loops and eight
bosonic diagrams. The latter are the charged-W, charged-Goldstone, and two
charged-ghost bubbles with their four seagulls. No diagram is discarded on
the grounds that an external conserved current would kill its longitudinal
part.

The check contracts the actual open indices with qμqν before tracing, evaluates
the installed ABISS Dirac algebra, and integrates the resulting polynomials
exactly in arbitrary dimension d. For equal masses and routing
`D0=k²−m²`, `D1=(k−q)²−m²`, the reduction uses

```text
∫ 1/(D0 D1)       = B
∫ (k·q)/(D0 D1)   = s B/2
∫ k²/(D0 D1)      = A + m² B
∫ (k·q)²/(D0 D1)  = s A/2 + s² B/4
```

Here A and B are unevaluated raw tadpole and bubble integrals. These identities
follow by expressing k·q in terms of the denominators and shifting the loop
momentum in dimensional regularization. They retain all ε orders. Polynomial
integrals vanish in dimensional regularization; a massive tadpole is retained.
The common model prefactor `i EL² μ^(4−d)/(2π)^d` is factored out only after
the actual numerator is produced. Installed model coupling rules are applied.

The acceptance checks require the nine fermion contributions to vanish
separately and the W, Goldstone, and both ghost groups to vanish after adding
their seagulls. The total must be exactly zero. Removing all four real
seagulls must give a nonzero longitudinal result. This negative control also
rules out a vacuous zero caused by premature external-polarization projection.

With one external momentum, a covariant two-point tensor has the form
`gμν a(s) + qμqν b(s)`. At symbolic nonzero s, the tested scalar
`qμqν Πμν=0` therefore implies `qμ Πμν=0`. This is an AA Ward test; it does
not establish the mixed AZ/Goldstone identities, the full scattering Ward
identities, or independence from the quantum gauge parameter.

Files:

- `fixtures/bbbar_selfenergy/ward_aa_generate.wls`: fresh graph generation.
- `fixtures/bbbar_selfenergy/ward_aa_check.wls`: independent contraction and
  exact scalar integration.
- `scripts/bbbar_se_ward.py`: confined-runner entry point, stages `generate`
  and `check`.

All numerical and symbolic jobs are run through `JobRunner` on CPU 100 with
the write fence restricted to `agent_build`. Original packages are read only.
The generated amplitudes, exact per-diagram results, and failure reports are
retained separately.

Implementation evidence retained so far: attempt a2 generated all 17 diagrams,
but its index inspector assumed the wrong Mathematica symbol context; a3
generation passed after inspecting the actual `Index[Lorentz,...]` structure.
The first check attempt then correctly rejected an unresolved trace caused
by the same kind of context mismatch in a constructed `DiracSlash`. The
replacement now takes the head from the actual source amplitude. Neither
repair changes the model or the mathematics.

The corrected actual check passed all six acceptance checks on 2026-10-31:

- Generation: `experiments/goal_5h_20261031/ward-aa-a3`, five generation
  checks passed, 10.912 seconds in the Wolfram subprocess.
- Integration: `experiments/goal_5h_20261031/ward-aa-a4/check_report.json`,
  all six checks passed, 10.145 seconds in the Wolfram subprocess.
- Exact per-diagram evidence:
  `ward-aa-a4/work/ward_aa_exact_evidence.m`.

The nine charged-fermion results vanish separately. The four bosonic bubble
contributions are `−2sA`, `+2sA`, `+2sA`, and `−2sdA` for Goldstone,
ghost-minus, ghost-plus, and W, respectively. Each cancels its actual seagull.
The complete result is exactly zero in symbolic s, d, and the masses; no
numeric tolerance is needed. Removing the four seagulls leaves
`−2s(d−1)A0(MW)`, which is nonzero. The check remains a bare-AA, ξ = 1
result, not an assertion that every BFM identity has been tested.
