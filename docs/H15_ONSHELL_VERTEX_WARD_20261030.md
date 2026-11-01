# H15: two nontrivial Ward projections of the generated top vertex

The object is the same FeynArts photon-top QCD vertex saved by accepted H6_b,
not a separately constructed tree Ward identity. This experiment tests two
on-shell projections of its longitudinal part. Projector completeness and
general two-loop gauge invariance are not claimed.

## What identity applies

For the electromagnetic vector current, the Ward–Takahashi identity relates
the contracted vertex to a difference of inverse fermion propagators. At
one loop its correction is a difference of self-energies. See
[Banda Guzmán and Bashir, arXiv:2304.03719](https://arxiv.org/abs/2304.03719),
equations (1) and (9); the paper uses its stated metric convention, so overall
signs must be translated consistently before comparing components.

For the present pair-production crossing take incoming fermion momentum
\(p=-p_4\), outgoing momentum \(p'=p_3\), and photon momentum
\(q=p_3+p_4\). The actual saved graph has internal fermion momenta
\(A=k+p_3\), \(B=k-p_4\), with \(A-B=q\). The elementary identity

\[
\frac{1}{\not A-m}\not q\frac{1}{\not B-m}
=\frac{1}{\not B-m}-\frac{1}{\not A-m}
\]

explains why contraction gives two self-energy terms. This is a derivation of
the expected relation, not a replacement rule inserted into the computation.
In dimensional regularization the integrated self-energy is
\(\Sigma(p)=a(p^2)\not p+b(p^2)m\). At equal external masses on shell,
\(\bar u(p_3)\not p_3=m\bar u(p_3)\) and
\(\not p_4v(p_4)=-mv(p_4)\). The two crossed self-energy terms therefore
have the same matrix element and cancel.

Consequently this particular bare one-loop QCD vertex may be tested on shell
without adding counterterms to repair a residual. Off shell its contraction
need not vanish: it must match the self-energy difference. A full renormalized
amplitude has additional diagrams, wavefunction factors, and counterterms;
this probe does not test all of those relations. The photon couples to the
top line and the gluon carries no electromagnetic charge. This is not an
axial-current or massive-Z Ward identity.

## Actual graph extraction and projections

`fixtures/ward_vertex/generate.wls` reads the accepted
`runs/one_loop_adapter_20261030_b/generated/loop_feynarts.m` and identifies
the unique outgoing top `FermionChain`. It saves that original chain, its
photon matrix, and its three actual loop denominators. The electron chain and
the external photon propagator are excluded, so electron-current conservation
cannot make this check pass trivially.

The top photon `DiracMatrix[Index[Lorentz,2]]` is replaced by \(\not q\).
The original Feynman-gauge gluon metric contracts indices 3 and 4. The two
projected traces are

\[
P_R=\operatorname{Tr}[(\not p_3+m)\,q_\mu\Gamma^\mu_{\rm loop}
                     (\not p_4-m)R],\qquad
R\in\{1,\not p_1\}.
\]

ABISS evaluates the traces, retaining the actual internal numerators and
vertices. Explicit SU(3) generators evaluate the finite internal color sum.
Nonzero overall couplings `EL=GS=gAu=1` specialize this zero test without
altering relative terms. Native ABISS dimensional decomposition, family
shifting, and Kira export follow. A fresh Kira job runs only below the new
experiment directory; the accepted H6 files are read-only.

The detector must preserve and verify:

- The actual original current is nonempty and nonzero.
- Both correct projected integrands are nonzero before integration.
- Actual scalar-integral targets are exported and covered by Kira rules.
- Both correct projections become exactly zero after reduction, with
  `d=dimension-2 eps` in each dimensional channel.
- Negative controls use \(q_{\rm wrong}=p_3-p_4\) in the same extracted
  current, with the same two projections and reduction pipeline. At least one
  must remain nonzero after reduction.

No Ward identity is added to the substitution list. No nonzero term is dropped
to force agreement. Unresolved Dirac or color expressions produce failure.
Raw traces, unintegrated projections, generated scalar integrals, and reduced
results are retained, including failures.

## Execution and evidence

Run through the existing confined single-core worker:

The following is a **JobRunner submission argv example**, shown across lines
with the workspace as its working directory. The probe script does not create
a guarded worker or install confinement itself.

```text
.venv/bin/python scripts/ward_vertex_probe.py \
  --root /mnt/WG1/ziyanghuang/agent_build \
  --output runs/ward_vertex_NEW_RUN
```

The input report and generated directory can be selected explicitly with
`--h6-report` and `--h6-generated`. Fresh output is required. The runner invokes
`generate.wls`, actual Kira reduction/export, then `check.wls`. It does not
start production calculations or use a model API.

This document states the intended test. A result is accepted only after the
guarded execution produces a successful report with the non-degeneracy checks
and both correct projections.

## First adapter attempt

`runs/ward_vertex_20261030_a` failed before scalar-integral generation. It
correctly found two fermion chains, the unique nonzero top current, photon
index 2, and three loop propagators, but rejected unresolved Dirac expressions.
The installed `ComputeTrace` discovers traces using `Cases[..., Infinity]`,
which excludes a trace at the root of its argument. The fixture now places the
same trace inside a scalar product and divides that independent scalar out
afterwards. This is an API-shape repair; it changes no vertex or numerator.
The diagnostic trace is now saved before unresolved-algebra validation.
The original failed attempt remains available.

## Second attempt and dimension-context repair

`runs/ward_vertex_20261030_b` completed in 26.9101 seconds. It exported 14
actual scalar targets and imported 12 Kira rules. Both correct projections
were exactly zero in all three dimensional channels; both wrong-momentum
projections were nonzero in the four-dimensional channel. The nonzero
unintegrated projections and the negative controls rule out an empty trace or
the conserved electron current as explanations for the positive result.

Inspection found that this attempt's final dimension substitution targeted
``Global`d``, while the loaded ABISS package publicly defines ``ABISS`d`` and
``ABISS`eps``. Thus the saved negative-control expressions still contained
independent `d` and `eps`. The correct projections were already identically
zero in those independent symbols, but the negative controls needed the
physical dimension relation checked explicitly. The fixture now substitutes
the actual package symbol and records, for every channel, the relation used
and the absence of any remaining symbol named `d`. Attempt b is preserved;
a new attempt must validate this repair before it replaces b as final evidence.

The corrected full pipeline `runs/ward_vertex_20261030_c/report.json` passed
in 27.538491 seconds and is the preferred H15 evidence. All 12 channels
explicitly report their dimension relation and no residual `d` symbol. Both
correct projections remain exactly zero; both wrong-momentum projections
remain nonzero in the `4-2 eps` channel. The unchanged H15_b negative controls
were independently re-read and checked with the dimension relation in H20.
