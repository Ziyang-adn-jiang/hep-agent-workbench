# Fixed-point bbbar v4: fresh finite helicities

The explicit profile `bbbar_bfm_reference_v4` adds complete one-loop QCD/EW
finite helicity assembly after the accepted v3 Ward review and independent
ordered Born interference. The default remains v3 until the new full-chain
integration run is accepted. Existing v1–v3 run records are unchanged.

The supported point and physics conventions remain strictly fixed:
`s=6561`, `t=-956`, `mb=209/50`, `mu=1`, CMS with the original rational mass
definitions, PRTS, fixed external colour and minimal Laurent-pole IR
subtraction. This is not a two-loop result or an arbitrary-point engine.

`input.gamma5=Kreimer` identifies the original ABISS interference reference.
Fresh uncontracted coefficients actually use FormCalc `Dimension -> D`, with
`Gamma5Test` and `ToEps` left at their default `False` settings. New v4 specs
record these two prescriptions separately. The actual 219-diagram set contains
only one-/two-point closed traces and no anomalous VVA triangle; both methods
use anticommuting gamma5 in this scope. This supports the present calculation,
but is not a universal conversion of all coefficients between schemes.

The finite Born projection has an independent original-loop calculation.
Gram/Fierz tests verify external-state completeness and contractions. Finite
components orthogonal to Born have not been recomputed by a second independent
loop algorithm; this is a validation boundary, not an observed discrepancy.

## Execution and source provenance

Compilation copies the small owned `src/hep_agent`, `scripts` and `fixtures`
sources into `runs/RUN/code`. `source_manifest.json` records the copied paths
and sizes. Every v4 task receives `HEP_CODE_ROOT` and uses this run-local
implementation. The compiler does not copy large scientific packages, old
amplitude results or native MI data into this source tree.

Vendor packages, original MI values, coupling definitions and OS counterterm
libraries remain explicit read-only input dependencies. Their numerical
boundaries are reused; v4 does **not** regenerate AMFlow boundaries. The new
four small Kira families are actually reduced again. A saved run plus its code
snapshot still requires those external scientific installations and input data.

The 14 v3 tasks run first. `fresh_helicity` then runs 21 native phases:

1. Reduce the same run's fresh QCD diagrams to scalar form factors, evaluate
   them using the original native MIs, assemble 16 helicities and test the
   independent Pauli form factor.
2. Generate 219 fresh EW diagrams and a strict scalar inventory; reduce four
   Kira families; derive the 48-structure basis from this run's expressions.
3. Evaluate bare form factors; derive the actual PRTS source subset using this
   run's fresh neutral tadpole; independently generate and evaluate all four
   native sectors.
4. Generate/evaluate CTs, check an independent parameter-variation expression,
   review the actual chiral field/propagator CTs and check the full sector
   decomposition.
5. Recalculate FORM basis traces, evaluate helicities, verify UV-renormalized
   poles against the independent IR operator, and compare finite interference
   with this run's separate d-dimensional calculation.
6. Verify the exact rank-eight external-state Gram reduction of the 48
   structures, including omitted-scalar negative controls and finite helicity
   reconstruction.

Each phase records its actual report, execution, checks and elapsed time.
Failure preserves native checks and bounded log tails in the outer task report;
nonzero exits remain failures. Retry uses the same source snapshot and exact
upstream reports. Only phases with passed reports from that run's previous
attempt can be reused, and each such reuse is marked explicitly. It does not
load historical successful amplitude reports as newly computed phases.

## Review and interpretation

The workflow still stops at plan review, the actual Ward/UV evidence review,
and final scientific review. Ordinary research runs require a real reviewer.
An explicit `integration_test` may use `test_harness`; its terminal state is
`TEST_COMPLETE`, not scientific acceptance.

The final summary retains independently checked ordered Born interference and
adds the 16 Born/QCD/EW complex helicity rows. Born is divided by `EL^2`, QCD
by `EL^2 GS^2`, and EW by `EL^4`; the hadronic vacuum-polarization coefficient
is separate. Helicity amplitudes have no spin average; the interference check
uses the initial `1/4` average and adds neither `Nc` nor `2 Re`.

Runtime evidence is stored in the new run's `input.json`, `plan.json`,
`code/source_manifest.json`, native phase reports and Workflow checkpoints.
No complete v4 science success is inferred from compile-only tests.

## Actual integration run

`bbbar-recipe-v4-20261031-a` completed all 15 workflow tasks and 21 fresh
helicity phases. The new native result has 16 helicity rows and 892 recorded
native/phase checks. These are heterogeneous checks, not 892 independent
calculations. The final 192,807-byte report is in
`runs/bbbar-recipe-v4-20261031-a/attempts/fresh_helicity/0002/report.json`.

The first fresh task was deliberately cancelled after its four QCD phases
passed, while EW generation had begun. Cancellation was confirmed after
2.504 seconds and all three owned processes were removed. `Workflow.retry_task`
created attempt 2, retained all upstream job IDs, reused precisely those four
passed phases, and regenerated the unfinished EW phase in a new directory.
Reusing those phases avoided 26.285 seconds of repeated native execution;
this is not a speed comparison against an uninterrupted run. Attempt 2 took
262.46 seconds, with the 15 current task jobs totaling 924.17 seconds of wall
time; the cancelled attempt separately consumed 29.45 seconds.

The real Ward and final review interrupts survived reconnect. Explicit
`test_harness` engineering decisions led to `TEST_COMPLETE`. The original
research plans were not approved. Registering this completed run in the web
workbench left its Workflow state unchanged.

Evidence: `experiments/goal_5h_20261031/recipe_v4_completion_a1.json`,
`recipe_v4_ward_gate_acceptance_a1.json`, `recipe_v4_cancel_request_a1.json`
and `recipe_v4_retry_started_a1.json`. The historical run predates the final
metadata clarification: its original input/spec/code remain unchanged and
`runs/bbbar-recipe-v4-20261031-a/scientific_scope_clarification.json` records
the native/reference gamma5 and amplitude/interference distinctions above.

This run used Codex-directed Workflow/JobRunner execution, with no model API
call. A separate real API probe returned a usage-limit 429; offline protocol
integration tests do not establish live Deep Agents reasoning performance.

Two independent supplements subsequently used this run's fresh input files,
without changing its plan, code snapshot or 21-phase history. The gamma5-scope
probe passed 10 checks in 6.50 seconds. Full-source UV coverage passed 68 checks
in 52.14 seconds: the box/vertex statements are symbolic, while the four
neutral-propagator coefficient checks are numerical at this point. Their paths
are recorded in `recipe_v4_supplements_a1.json` and the run's scope clarification.
Neither supplement provides a second complete finite-loop calculation.
