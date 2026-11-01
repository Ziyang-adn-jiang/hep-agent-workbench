# H21: numerical edge checkpoints and a real interruption

The optional `--resume-from OLD_GRID_OUTPUT` mode of `bubble_grid_probe.py`
continues completed numerical edges into a **new** output directory. It does
not restart an old process or overwrite its evidence. The original equations,
ordered epsilon nodes, grid routes, default precision/order and independent
mathematical acceptance checks are unchanged.

Each successful C++ edge receives `completion.json` by an atomic rename only
after the solver exits0 and produces a nonempty solution. The marker contains
the exact edge parameters, input boundary text and output solution text. Its
meaning is limited to completed execution; the full-grid oracle must still
pass before the entire attempt is accepted.

## Reuse contract

A new attempt reruns preparation and compares `resume_contract.json` directly
with the old attempt. The contract includes:

- Master order, dimension and loop normalization, exact seed point and source
  report path, all selected real seed vectors, and both raw epsilon matrices.
- Ordered epsilon samples, working precision, series and extra-series orders,
  rationalization precision, run length, route and all edge coordinates.
- The copied preparation and independent-checker source text.
- Resolved solver path, file size, modification time and the installed AMFlow
  package version declaration. These are ordinary compatibility fields, **not
  a cryptographic or immutable-build proof**.

An incompatible contract fails before any C++ call in the new attempt. No hash
or signature scheme is introduced. After compatibility succeeds, an edge is
reused only when its marker, exit0 execution record, exact boundary text and
exact solution text all agree. Missing or incomplete markers are recomputed.
The new attempt copies file contents only; original logs and attempt files
remain intact. Its report separately counts `reused_cpp_edges` and
`new_cpp_calls`. The reported `completed_cpp_edges` is the total logical grid
edge count, including reuse.

For automatic retries, a real timeout can occur before preparation has written
`work/resume_contract.json`. When and only when that old contract does not
exist, the requested retry starts a fresh grid from its validated real seed.
The final report records `resume_request.mode="fresh"`, the requested old
output path, and `reason="previous_attempt_has_no_resume_contract"`. No old
edge is reused. An existing malformed or incompatible contract still fails;
the missing-contract case does not weaken compatibility checks.

## H24 early-timeout test

After deploying the frozen H24 script, submit a default-grid job into a new
attempt with a real one-second outer timeout on CPU100. Preserve its output and
confirm that `work/resume_contract.json` does not exist. If it unexpectedly
already exists, that attempt does not exercise this early-interruption case;
do not delete its contract to manufacture the condition.

Submit a second new attempt with `--resume-from` pointing to that interrupted
output and a180-second timeout. Require `resume_request.mode="fresh"`, the
explicit missing-contract reason, zero reused edges,108 new C++ calls, and all
unchanged independent grid checks passing. Compare its108 point-and-sample
files with the uninterrupted baseline. The expected cost is about one minute
plus the actual early-interruption cleanup; record the observed wall times.
The H21 existing-contract reuse and changed-budget rejection remain applicable
and must not be converted into a fresh-run fallback.

## Real experiment sequence

Use the existing actual H4 boundary and default12 samples / WP154 / order308.
All jobs stay on CPU100 and run serially after other experiments finish.

1. Submit `bubble_grid_probe.py --root ROOT --output
   ROOT/runs/grid_checkpoint_20261030_a/grid` with a **20–25 second real outer
   timeout**. Preserve the killed attempt. Confirm at least one completion
   marker exists and the full108-edge grid did not complete. Do not create
   markers or modify the scientific outputs to imitate interruption.
2. Submit `bubble_grid_probe.py --root ROOT --output
   ROOT/runs/grid_resume_20261030_a/grid --resume-from
   ROOT/runs/grid_checkpoint_20261030_a/grid` with a180-second outer timeout.
   Require the unchanged whole-grid oracle to pass, reused edges greater than
   zero, and new C++ calls fewer than108. Compare every point's raw vectors
   with the uninterrupted baseline under `runs/bubble_grid_20261030_a/grid`.
   Identical output text is an especially direct agreement check; if a textual
   difference occurs, compare the actual high-precision numbers instead of
   accepting or rejecting solely on formatting.
3. Submit a separate new output with the same `--resume-from` but
   `--samples 9`. Require an incompatible-resume failure before any C++ call.
   This tests that a changed epsilon budget cannot reuse wrongly numbered
   samples. The failed control remains separate from the successful result.

The full baseline takes roughly58 seconds in the earlier H8 measurement. The
interruption, resumed completion and rejected-budget control should take about
one to two minutes in total, but report actual measured times. Resuming reruns
preparation and validation, so its benefit is avoiding completed solver work
**after a failure**; it is not a speedup over an uninterrupted full run. Report
both the failed-attempt cost and resumed-attempt cost, and compare with the
alternative cost of the same interruption followed by a complete restart.

The script's default mode now emits execution markers but retains its original
mathematical behavior. No production grid or existing scientific result is
changed. The fixture tests only this small one-loop Euclidean grid; broader
production restart behavior needs its own validation.

## Observed result, 2026-10-30

The real interruption and resume experiment passed. Its consolidated evidence
is `/mnt/WG1/ziyanghuang/agent_build/experiments/20261030_3h/H21_real_resume.json`.
The frozen script was kept unchanged across all three attempts.

| Stage | Guarded wall time | Observed result |
|---|---:|---|
| Real25-second timeout, including cleanup |26.2505 s|45 completed edge markers preserved |
| New resumed attempt |38.8326 s|45 edges reused;63 new C++ calls; all original grid checks passed |
| Changed sample budget control |6.9500 s|Nine samples rejected against the old twelve-node contract; zero C++ calls |

All108 point-and-sample result files in the resumed grid were byte-for-byte
identical to their uninterrupted baseline counterparts. This demonstrates
reuse of completed numerical edges, rather than merely relaunching the whole
grid after the process stopped. The independent original oracle also passed.

The resumed stage saved18.9322 seconds compared with the measured57.7648-second
full restart. The interrupted attempt plus resumed attempt cost65.0831 seconds
in total, so this was **slower than the uninterrupted57.7648-second run**. The
benefit is recovery after failure: the measured alternative of the same
interruption followed by a complete restart would cost84.0153 seconds. The
separate6.9500-second incompatible-input control is a validation expense and
is not included in those operational recovery totals.

## H28: two real cancellations and repeated cross-attempt recovery

The subsequent combined workflow test exercised **two consecutive real
cancellation/retry cycles**. Evidence is retained in
`/mnt/WG1/ziyanghuang/agent_build/experiments/20261030_3h/H28_real_cancel_repeat_resume.json`.
Both cancellations stopped their process groups; neither cancellation caused
an automatic restart. A human explicitly requested each retry.

| Attempt | Preserved or reused work | Outcome |
|---|---|---|
|1|15 completed numerical edges preserved|Cancelled; cleanup approximately1.408 s |
|2|Reused15 edges; reached28 completed edges|Cancelled again; cleanup approximately1.409 s |
|3|Reused all28 completed edges; made80 new C++ calls|Completed and passed the original independent grid checks |

All108 final point-and-sample solution files were byte-for-byte identical to
the uninterrupted baseline. This tests that the second retry can reuse a
mixture of previously reused and newly completed edges from its immediate
predecessor. Copied old execution records are retained as provenance and are
not counted as new C++ calls.

The observed scope now includes one timeout recovery, early interruption
before a contract exists, and two successive cancellation/retry cycles on this
fixture. It does not establish recovery from arbitrary failures or an
unlimited number of interruptions, and it does not expand the fixture's
physics coverage.
