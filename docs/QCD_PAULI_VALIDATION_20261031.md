# Independent QCD Pauli-component validation

The actual one-loop QCD amplitude passes an independent check of its electromagnetic Pauli component. This tests a finite structure beyond the Born-proportional Dirac part and complements the existing interference and helicity tests. It does not alone certify every axial or Dirac coefficient.

The guarded server run `experiments/goal_5h_20261031/qcd-pauli-a1` passed all **7 checks in 0.690 seconds** on CPU 100. It read the actual eight-structure result from `formfactor-numeric-a7/work/probe_report.json`; it did not regenerate or alter the master integrals.

## Convention and independent reference

The primary reference is [Bernreuther et al., hep-ph/0406046](https://arxiv.org/pdf/hep-ph/0406046), Eqs. (4), (13), and (20). The vertex convention is

\[
\Gamma^\mu=\gamma^\mu F_1+
\frac{i\sigma^{\mu\nu}q_\nu}{2m}F_2,
\qquad \sigma^{\mu\nu}=\frac{i}{2}[\gamma^\mu,\gamma^\nu].
\]

The paper expands in \(\alpha_s/(2\pi)\). With \(G_S^2=4\pi\alpha_s\), \(C_F=4/3\), \(\beta=\sqrt{1-4m^2/s}\), and \(y=(1-\beta)/(1+\beta)\), its physical-sheet one-loop expression is

\[
\frac{F_2}{G_S^2}
=\frac{C_F}{8\pi^2}\frac{2y}{1-y^2}
 [\log y+i\pi].
\]

A second, independently evaluated reference is the finite Feynman-parameter integral

\[
\frac{C_F}{8\pi^2}\int_0^1
\frac{m^2\,dz}{m^2-sz(1-z)-i0}.
\]

It is integrated directly with 80-digit mpmath arithmetic on the contour
\(z=u+0.3iu(1-u)(1-2u)\). This passes above the first pole and below the second and gives the physical \(+i0\) continuation. It does not reuse the AMFlow data. Its comparison with the published expression uses a fixed absolute threshold of **\(10^{-40}\)**.

## Extraction from the actual amplitude

`ffB5` through `ffB8` are the four scalar structures
\((\bar u_3P_bv_4)(\bar v_2P_e\not p_3u_1)\), ordered by
\((e,b)=(+,+),(+,-),(-,+),(-,-)\).
The known photon and Z couplings isolate the photon scalar coefficient:

\[
C_{\gamma,b}
=\frac{g_{Z\ell L}C_{Rb}-g_{Z\ell R}C_{Lb}}
 {g_{Z\ell L}-g_{Z\ell R}}.
\]

This is an algebraic projection using the model couplings, not a fit. The pair-production Gordon identity
\(\bar u i\sigma^{\mu\nu}q_\nu v
=\bar u[2m\gamma^\mu-(p_3-p_4)^\mu]v\)
and the conserved electron current give
\(F_2/G_S^2=msC_{\gamma,b}/(g_{A\ell}g_{Ab})\), with
\(g_{A\ell}g_{Ab}=1/3\) in the actual model convention.

At \(s=6561\,\mathrm{GeV}^2\), \(m_b=4.18\,\mathrm{GeV}\), both bottom-chirality projections give

```text
F2/GS^2 = -0.0005355789755379078500617968010223508146587
          +0.0002840775537084038773212552940846397493883 i
```

Both pass the fixed **relative \(10^{-20}\)** comparison. The report records smaller residuals, but the source contains only 40 printed digits; those residuals are not an additional precision certification. Equal scalar coefficients for the two bottom chiralities also pass. Reversing the contour gives the opposite imaginary part and fails, and reversing the Gordon/sigma sign fails: both negative controls are explicitly nonzero.

## Reproduction

Use the confined JobRunner, CPU 100, one thread, to execute:

```sh
ROOT/.venv/bin/python -B ROOT/scripts/qcd_pauli_check.py \
  --root ROOT \
  --source ROOT/experiments/goal_5h_20261031/formfactor-numeric-a7/work/probe_report.json \
  --output ROOT/experiments/goal_5h_20261031/qcd-pauli-NEW
```

Here `ROOT=/mnt/WG1/ziyanghuang/agent_build`. The script uses the existing server mpmath dependency and writes `report.json` in a new output directory. The reference formula, convention, numerical inputs, tolerances, and negative controls are included in that report.
