# H27 input review: why the actual top-vertex triangle has a two-master basis

This is a read-only review of H6's saved graph, generated targets and actual
Kira output. It supplies an independent parameter derivation for the triangle
reduction; it does not change any accepted scientific report or claim a new
numerical test.

## The selected graph and the retained triangle sector

The saved `runs/one_loop_adapter_20261030_b/generated/loop_feynarts.m` contains
one amplitude with

```text
GraphID[Topology == 1, Generic == 1, Particles == 1, Number == 1]
```

Its top chain contains a gluon vertex, the numerator `m + slash(k+p3)`, the
photon vertex, `m + slash(k-p4)`, and the second gluon vertex. The gluon Lorentz
indices are contracted. Its actual loop denominators are

\[
k^2,\qquad (k+p_3)^2-m^2,\qquad (k-p_4)^2-m^2.
\]

The electron chain connects through an external photon propagator with
momentum `p3+p4`. The fixture uses FeynArts triangle topologies and
`LastSelections -> {V[5], V[10]}`, the gluon and background photon of the copied
model. The saved amplitude therefore is the stated photon-mediated QCD top
vertex. The raw graph is independently identifiable before any reduction.

ABISS's generated family, in `generated/input/integral_families.m`, is

```text
momenta = {q1, p1+q1, -p2+q1, p1-p3+q1}
masses  = {0,  m,      m,      0}
```

The shift `k=q1+p1-p3`, together with `p4=p1+p2-p3`, gives the three
denominators above. The first denominator `q1^2` supplies an auxiliary scalar
product. The actual requested integral list includes the scalar triangle
`{0,1,1,1}`, as well as triangle integrals with powers `-1` and `-2` of the
auxiliary denominator. The generated top-level sector is recorded as `b0111`.

The real Kira export

```text
generated/kira_run/box$A1$6_mt/results/box$A1$6/kira_myintegrals.m
```

contains a nonzero explicit rule for `{0,1,1,1}`. Writing

\[
T=I(0,1,0,0),\qquad B=I(0,1,1,0),\qquad C=I(0,1,1,1),
\]

that rule is exactly

\[
\boxed{C=\frac{2(d-3)B-(d-2)T/m^2}
{(d-4)(4m^2-s)}}.
\]

This rule is applied to the scalar triangle itself. The reduction to two
masters therefore does not rely on its coefficient vanishing in the
loop–Born interference. With `ell=q1+p1`, the first two masters are a massive
tadpole and an equal-mass bubble with external momentum `p1+p2` and invariant
`s`. This is the same master ordering used by H13 and H23.

## Independent parameter derivation

Use the normalized measure `d^d k/(i*pi^(d/2))`, `d=4-2 epsilon`,
`mu=m^2`, `p3^2=p4^2=mu`, and `s=(p3+p4)^2`. At a Euclidean value of `s`, put

\[
A(z)=\mu-sz(1-z),\qquad
T=-\Gamma(\epsilon-1)\mu^{1-\epsilon},\qquad
B=\Gamma(\epsilon)\int_0^1 A(z)^{-\epsilon}\,dz.
\]

For the triangle, let the two massive Feynman parameters be
`x=r z`, `y=r(1-z)`; the massless parameter is `1-r`. The denominator polynomial
is

\[
\mu(x+y)^2-sxy=r^2 A(z),\qquad dx\,dy=r\,dr\,dz.
\]

The radial integral gives the dimensional-regularization identity

\[
\begin{aligned}
C&=-\Gamma(1+\epsilon)\int_0^1 r^{-1-2\epsilon}dr
                   \int_0^1 A(z)^{-1-\epsilon}dz\\
 &=\frac{\Gamma(1+\epsilon)}{2\epsilon}
                   \int_0^1 A(z)^{-1-\epsilon}dz
 =-\frac{1}{2\epsilon}\frac{\partial B}{\partial\mu}.
\end{aligned}
\]

The radial integration converges initially for `Re(epsilon)<0`; the identities
extend meromorphically in epsilon. The mass derivative follows the on-shell
family `p3^2=p4^2=mu` at fixed `s`.

Integrating the derivative of `(2z-1) A(z)^(-epsilon)` over `[0,1]`, and using
`s(2z-1)^2=4A(z)-4mu+s`, gives

\[
\frac{\partial B}{\partial\mu}
 =\frac{2(d-3)B-(d-2)T/\mu}{4\mu-s}.
\]

Since `d-4=-2 epsilon`, this reproduces the actual Kira triangle rule. The
physical-sheet relation follows by consistent analytic continuation from the
Euclidean region. For `s+i0`, the bubble parameter logarithm is taken as
`log(A-i0)`; H11 and H23 select this sheet explicitly.

## Consequences and the next independent check

The `1/(d-4)` reduction coefficient explains why this basis requires the
positive-epsilon bubble coefficient to obtain the finite vertex term. The
`4m^2-s` denominator and the bubble's branch-dependent positive-epsilon
coefficients retain the threshold structure. Merely counting two masters does
not remove the triangle's infrared pole or establish that Coulomb terms are
absent.

A useful additional test is to evaluate the original scalar triangle's
parameter integral independently and compare it with the saved Kira rule
using actual AMFlow tadpole/bubble samples. That test checks the relation's
normalization and analytic continuation without sharing the original graph's
consumer coefficients. For physical points, direct integration must handle
the stronger parameter singularities of `A^(-1-epsilon)` consistently; a naive
real-axis quadrature is not an adequate oracle.

H23's three numerical assembly routes still share the H6 graph coefficients.
The next full graph-level scientific gate remains an independent transverse
`F1/F2` calculation, followed by the specified on-shell counterterms and a
comparison with a complete one-loop form-factor result. The two H15 Ward
projections constrain the longitudinal current; they do not determine those
transverse form factors.
