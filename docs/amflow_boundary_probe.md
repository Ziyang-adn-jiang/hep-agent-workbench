# Real AMFlow absolute-boundary and epsilon reconstruction probe

This test adds the missing boundary-generation step to the existing normalized
tadpole transport probe. It asks **AMFlow itself** to compute two absolute
one-loop integrals. No analytic boundary value is supplied to AMFlow. The
analytic formulae below are used only after the calculation for validation.

Use one CPU (the current test plan uses logical CPU100) and a guarded outer
timeout of 1800 seconds. The intended workload is small; its elapsed time must
be measured rather than inferred from the earlier standalone C++ timing.

The probe sets the documented `WOLFRAM_USERBASE` environment variable to
`work/wolfram_userbase`, while leaving HOME unchanged. Wolfram's `ProcessLink`
creates stdout/stderr stream files under `$UserBaseDirectory/ApplicationData/`;
moving only TMPDIR is insufficient. The parent and generated child kernels
verify and record that they adopted the job-local user base. See the official
[kernel environment-variable documentation](https://reference.wolfram.com/language/ref/program/WolframKernel.html.en).
The server's license exists only in the original user base, so the probe also
sets `WOLFRAMINIT=-pwfile /home/ziyanghuang/.Wolfram/Licensing/mathpass` for parent
and child kernels. This is a read-only reference to the existing license:
the probe neither reads its contents into reports nor copies it into the
project. Override the path with `--license-file` on another installation.

## Mathematical definition

The convention is

\[
D=4-2\epsilon,\quad
I_{a,b}=\int\frac{d^Dq}{i\pi^{D/2}}
\frac{1}{(q^2-m^2+i0)^a((q+p)^2-m^2+i0)^b},
\qquad m^2=1,\ p^2=-1.
\]

There is no additional exponential Euler-gamma factor. The two targets are
`j[probeBubble,1,0]` and `j[probeBubble,1,1]`. The Euclidean point avoids threshold
and branch-continuation ambiguities. Their independent references are

\[
T(\epsilon)=-\Gamma(\epsilon-1),\qquad
B(\epsilon)=\Gamma(\epsilon)\int_0^1
[1+z(1-z)]^{-\epsilon}\,dz.
\]

Both simple-pole coefficients are 1. Their finite terms are respectively

\[
1-\gamma_E,\qquad
2-\gamma_E-2\sqrt5\operatorname{artanh}(1/\sqrt5).
\]

The coefficient oracle integrates powers of `Log[1+z(1-z)]` independently and
multiplies them by the gamma-function series. It does not fit the AMFlow values
to manufacture the reference.

## Numerical procedure and acceptance

The code follows the installed official
`examples/automatic_vs_manual/run.wl` interface:

1. `GenerateNumericalConfig[25,4]` generates twelve rational epsilon samples,
   working precision, Taylor order, and the generic one-loop leading fit power
   `-2`. The second argument is **not** the final highest epsilon power: here
   `4 + (-2) = 2` is the final retained power.
2. `BlackBoxAMFlow` performs the reduction, builds auxiliary-mass differential
   equations, determines their boundary conditions, and obtains both integrals
   at all twelve epsilon values. It uses the Kira interface and C++ DE backend.
3. All raw absolute values are saved before fitting. Their errors against the
   references must obey `abs(value-reference)/max(1,abs(reference)) < 1e-40`.
4. The official `FitEps` result and a separate scaled interpolation of
   `epsilon^2 I(epsilon)` must both reproduce coefficients from `epsilon^-1`
   through `epsilon^2` to a normalized error below `1e-20`.
5. The independent interpolation is **not Chopped**. Its apparent
   `epsilon^-2` coefficient must have magnitude below `1e-25`.

The upstream `FitEps` applies its own final `Chop`; the separate interpolation
prevents that operation from hiding a spurious double pole in this test.

## Confirming actual C++ execution

The installed upstream `DESolver.m` normally falls back to Mathematica when a
WSTP link cannot be loaded. That would give misleading evidence for this task.

`strict_desolver.wl` loads the original interface read only and replaces only
its runtime `LoadLink` policy: failure exits with status97; a successful
`LinkObject` is recorded with the child PID and executable. The link uses an
explicit `TCPIP` transport because the default WSTP handshake is incompatible
with the current write confinement. Mathematical
algorithms are unchanged. AMFlow-generated child scripts explicitly request
`Solver -> CPP`. The Python verifier also requires a child log containing both
that strict link marker and completed infinity/regular auxiliary-mass transport.
A link-load-only preflight does not count as a successful numerical test.

## Vendor preparation (only inside the authorized root)

Let `ROOT=/mnt/WG1/ziyanghuang/agent_build` and
`SOURCE=/home/ziyanghuang/ABISS/ABISS_beta-main/amflow-master-326bbb42`.
The deployment controller prepares these files before entering the restricted
scientific execution environment:

| Source beneath `SOURCE` | Destination beneath `ROOT` |
|---|---|
| `AMFlow.m` | `vendor/amflow2_boundary/AMFlow.m` |
| `ibp_interface/Kira/interface.m` | `vendor/amflow2_boundary/ibp_interface/Kira/interface.m` |
| `ibp_interface/Kira/install.m` | `vendor/amflow2_boundary/ibp_interface/Kira/install.m` |
| `ibp_interface/FiniteFlow+LiteRed/interface.m` | `vendor/amflow2_boundary/ibp_interface/FiniteFlow+LiteRed/interface.m` |
| `ibp_interface/FiniteFlow+LiteRed/install.m` | `vendor/amflow2_boundary/ibp_interface/FiniteFlow+LiteRed/install.m` |

The default FiniteFlow interface is loaded for dependency reporting during
AMFlow initialization, then the job selects Kira before calculating anything.
FiniteFlow is not executed by this test.

Replace only the **vendored** Kira `install.m` with:

```wl
$KiraExecutable = "/mnt/WG1/ziyanghuang/agent_build/vendor/bin/kira_boundary";
$FermatExecutable = "/home/lixinchen/WG1/kira3/fermat/fer64";
$RatracerExecutable = "";
```

Create the executable `ROOT/vendor/bin/kira_boundary` with:

```sh
#!/bin/sh
exec /home/lixinchen/WG1/kira3/kira_install/bin/kira "$@"
```

The wrapper must preserve its caller's current directory. Kira's AMFlow
interface checks its version with the executable directory as working directory;
placing the wrapper inside ROOT prevents that check from creating `kira.log`
under the external installation. Set its executable mode during deployment,
since the execution sandbox blocks metadata-changing syscalls.

The original `diffeq_solver/DESolver.m` and `diffeq_solver/link` are read and
executed in place. They are never edited; there is no installation, compilation,
or shell-profile change. Their paths are explicit probe arguments/environment
inputs and are recorded in the evidence.

## Guarded invocation and outputs

Submit this argument vector through `JobRunner`, with a new output directory:

```text
/usr/bin/python3 ROOT/scripts/absolute_boundary_probe.py
  --root ROOT
  --output runs/RUN_ID/absolute_boundary
```

The report is `runs/RUN_ID/absolute_boundary/report.json`. Detailed evidence is
under `work/`: `progress.json`, raw `absolute_samples.wl`, numeric configuration,
both reconstructed Laurent series, mathematical report, strict C++ link records,
and the full new AMFlow cache/logs. No old cache is accepted as fresh evidence.

This tests one specific one-loop family and Euclidean point. It establishes
neither two-loop top-pair accuracy nor physical threshold continuation, gauge
identities, epsilon-depth sufficiency for an amplitude, or a production grid.

## Observed server result, 2026-10-30

Run `runs/absolute_boundary_20261030_c/boundary/report.json` passed on CPU100
in **45.215 seconds**. The log records two master integrals, actual auxiliary-mass
system/boundary construction, and C++ propagation from infinity. Both generated
WSTP child processes recorded TCPIP links and the inherited job-local user base.

All twelve samples and eight retained Laurent coefficients passed the stated
tolerances. The largest observed coefficient difference was `8.94e-42`; the
largest unchopped apparent double-pole coefficient was `2.47e-66`. The observed
sample difference was smaller than `2e-102`, but this is an observed comparison
against a finite-precision oracle, not a certification of 102 correct digits.

Two earlier failed runs are retained as useful installation evidence:

- Run `a`: ProcessLink tried to create its stream files in the old user base;
  the resulting `RunProcess` error misleadingly said the Kira executable was
  missing. The job-local `WOLFRAM_USERBASE` fixed the real cause.
- Run `b`: moving the user base hid the only available license, so the kernel
  exited with status70. Referencing the existing license through `WOLFRAMINIT`
  fixed this without copying or exposing its contents.
