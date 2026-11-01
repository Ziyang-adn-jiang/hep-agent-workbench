# Connected Kira → differential equation → AMFlow C++ probe

This is a real scientific-tool smoke test with an analytic oracle. It does not
mock Kira or the numerical solver. Execute it through the scaffold's confined
`JobRunner`, using one CPU and an outer timeout of 180 seconds. All new files go
under the specified output directory; external installations are read only.

The prototype uses these server installations, discovered from the installed
source/examples rather than assumed command names:

| Tool | Executable |
|---|---|
| Kira 3 | `/home/lixinchen/WG1/kira3/kira_install/bin/kira` |
| Fermat | `/home/lixinchen/WG1/kira3/fermat/fer64` |
| AMFlow 2 C++ | `/home/ziyanghuang/ABISS/ABISS_beta-main/amflow-master-326bbb42/diffeq_solver/desolver` |
| Wolfram Kernel | `/usr/local/bin/WolframKernel` |

The old `/home/ziyanghuang/setup_kira3.sh` is not sourced: it runs commands as
well as setting environment variables. The probe sets only the required
library/Fermat paths and single-thread settings, in its own process.

## What is connected

For the Minkowski propagator convention,

\[
I_a(m^2)=\int d^d k\,(k^2-m^2+i0)^{-a},
\qquad I_2=\frac{d-2}{2m^2}I_1.
\]

1. Kira generates and reduces the one-loop massive tadpole family. Its actual
   Mathematica export must reduce `tadpole[2]` to the formula above.
2. Wolfram checks the symbolic difference is **exactly zero**, then substitutes
   `d=4-2 eps`, `m2=x` into that exported coefficient and writes the DE matrix.
   The derivative identity is `d I1 / d m2 = I2` for this denominator sign.
3. The C++ executable runs `RegularRun` on the generated DE,
   `F'(x)=(1-eps) F(x)/x`, with the exact normalized boundary `F(1)=1`.
4. At `eps=1/100` and `eps=1/200`, it transports from `x=1` to `x=2`.
   A separate Wolfram check parses the output and compares it against
   `2^(1-eps)`. Both relative errors must be below `1e-40`.

Wolfram performs symbolic/export and independent analytic checks; the actual
DE transport is performed by the official C++ backend. No numerical `Chop`
is used. The job uses 100 working digits and Taylor order 120, with the C++
solver selecting the regular transport segments.

## Invocation and evidence

The guarded job's argument vector is equivalent to:

```text
python3 scripts/solver_probes.py
  --root /mnt/WG1/ziyanghuang/agent_build
  --output runs/RUN_ID/solver_chain
```

The output directory must be new. An old solution is never reused as evidence
of a new run. The caller supplies CPU affinity and an outer timeout; subprocesses
inherit the caller's process group so its process cleanup covers the chain.

`report.json` contains `passed`, `scope`, executable argument vectors, timings,
CPU affinity, all mathematical check results, and limitations. Each command has
separate stdout/stderr logs and execution metadata. Kira's exact reduction and
the generated DE remain under `kira/`; each finite-epsilon C++ result remains
under `desolver/epsilon_*`.

A zero executable exit code alone never produces a passing scientific report.
The script returns nonzero if a binary, rule, solution, or mathematical check is
missing or fails. An outer timeout is a failed/unfinished task, not a scientific
success, even when no final report has yet been written.

## Scope limits

This verifies one-master IBP/export conventions, a mass derivative connection,
the installed C++ `RegularRun` interface, and numerical transport along a path
without singularities. It uses an analytic normalized boundary. It does **not**
exercise AMFlow auxiliary-mass boundary generation, Laurent reconstruction,
threshold or complex-path continuation, multi-master stiff systems, or the
two-loop top-pair amplitude. Two finite epsilon samples cannot establish the
epsilon depth or final precision required for that amplitude.

The next integration fixture should add an independently computed AMFlow
boundary and a nontrivial multi-master family; physical Ward/Slavnov–Taylor and
renormalization checks remain separate workflow gates.
