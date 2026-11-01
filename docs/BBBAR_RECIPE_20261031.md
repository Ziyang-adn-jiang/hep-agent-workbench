# Fixed-point bbbar BFM research recipe

This recipe connects the verified scientific adapters to the existing durable
`Workflow` and confined `JobRunner`. It does not call a model. Its output is the
spin-averaged, fixed-colour **ordered** loop-times-Born-conjugate interference at
one reference point, with a named minimal-poles IR subtraction. It is not a full
helicity amplitude or an inclusive cross section; no extra colour factor or
`2 Re` is silently applied.

The supported input is exactly `s=6561 GeV²`, `t=-956 GeV²`,
`mb=209/50 GeV`, `mu=1 GeV`, target 15 digits, original rational complex masses,
PRTS, Kreimer gamma5, and the original symbolic `EL`, `GS`, hadronic
`DeltaAlpha/alpha` conventions. Equivalent numeric strings such as `4.18` are
canonicalized. Other points or physics conventions are rejected before creating
a run. D4/D6 refer to integral dimensions, not EFT operator dimensions.

## Registered plan

The latest recommended/default profile is `bbbar_bfm_reference_v3`. Its 14 tasks are:

| Task | Actual computation / input | Release condition |
|---|---|---|
| `baseline` | Reevaluate original archived vertex, box and CT consumers | Native mathematical report |
| `reference` | Independent tensor-integral reference against actual same-point AMFlow values | Native numerical checks |
| `selfenergy` | Fresh 135-diagram neutral self-energy generation, exact archived Born match, projection | All three phases pass |
| `selfenergy_integral` | Integrate the new self-energy with the verified reference interface | Explicit upstream reports |
| `factored` | Independently extract the archived factored self-energy expression | Baseline report |
| `ward_aa` | Fresh open-index background-photon two-point Ward check | Actual symbolic identities and controls |
| `ward_neutral` | Neutral two-point / Goldstone / tadpole Ward identities | Actual symbolic identities |
| `ward_photon_bb` | Complete model-generated on-shell photon–bbbar longitudinal Ward, local CMS field CT, independent OS numerical closure | Scalar/pseudoscalar checks and negative controls |
| `ward_z_bb` | Fresh Z/Goldstone–bbbar Ward, reusing the actual seven bottom self-energies from `ward_photon_bb`, local CT and numerical closure | Bare and CT/native checks |
| `uv_qcd` | Independent uncontracted QCD vertex UV check | Fresh native FormCalc result |
| `uv_ew` | Independent uncontracted electron/bottom EW vertex UV checks | Fresh native FormCalc result |
| `ward_lepton` | Fresh massless open-electron A/Z/Goldstone operators off shell, local CMS field CT, omitted-W controls | Four-component operator identities and exact local CT checks |
| `ward_review` | Collect the five Ward and two UV reports with exact scope, checks and original report references | **Named human review** |
| `combined` | Assemble archived sectors and the fresh self-energy; independently compare factored self-energy and evaluate the named finite remainder | Ward review and all required reports |

There is also plan review before any job and final scientific review after
`combined`. A program's `passed=true` does not supply either decision. On-shell
longitudinal scalar/pseudoscalar completeness is the bottom Ward scope. The
massless open-electron adapter instead uses a complete four-component off-shell
operator basis, with a nonzero self-energy RHS and omitted-W controls. These
checks do not prove every off-shell Slavnov–Taylor identity or the full
scattering amplitude's independence of the quantum gauge parameter. Fresh
native UV checks do not independently certify the archived finite gamma5/CMS
conventions. This recipe does not provide combined QCD/EW helicities or arbitrary
points; the separately validated QCD helicity experiment is not silently added
to its ordered-interference output.

Version `bbbar_bfm_reference_v1` is retained for already compiled ten-task plans.
It has no Z/Goldstone vertex or UV stages and preserves that limitation in its
saved spec. Version `bbbar_bfm_reference_v2` keeps the thirteen-task plan without
the open-electron Ward adapter. Updating the compiler does not silently enlarge
an existing run's scientific scope.

## Usage on the server

All paths and outputs remain under `/mnt/WG1/ziyanghuang/agent_build`.
These commands control the workflow; its scientific tasks execute through the
existing confined runner, with CPU affinity `[100]`, one task at a time.

```bash
cd /mnt/WG1/ziyanghuang/agent_build
.venv/bin/python scripts/bbbar_recipe.py --root "$PWD" --profile
.venv/bin/python scripts/bbbar_recipe.py --root "$PWD" --run-id BBBAR_NEW_RUN
.venv/bin/hep-agent --root "$PWD" status BBBAR_NEW_RUN
```

The new run stops at `AWAITING_PLAN_REVIEW`. After inspecting its input, spec and
plan, the human reviewer can use the UI or the following command with their own
name and actual decision:

```bash
.venv/bin/hep-agent --root "$PWD" review BBBAR_NEW_RUN \
  --reviewer YOUR_NAME --approve --note 'Reviewed the fixed-point scope and conventions.'
.venv/bin/hep-agent --root "$PWD" watch BBBAR_NEW_RUN --timeout 300
```

`watch` may be repeated. Its expiry does not kill detached scientific jobs.
When it returns `AWAITING_TASK_REVIEW`, inspect
`runs/BBBAR_NEW_RUN/ward_review/report.json` and the referenced native reports.
Use `review` again only for the current real gate. The next computation is
`combined`; its result then waits for the final scientific review.

Failures retain original logs and reports. An explicit retry uses a new private
attempt directory and rewrites downstream dependency paths without altering
verified upstream work:

```bash
.venv/bin/hep-agent --root "$PWD" retry-task BBBAR_NEW_RUN TASK_ID \
  --timeout 900 --reason 'Reviewed runtime failure; science inputs unchanged.'
.venv/bin/hep-agent --root "$PWD" cancel-job ACTUAL_JOB_ID
```

Cancellation is a request for one actual job attempt, not a whole-run pause.
Check `job-status` for confirmation. The 900-second self-energy task budget
includes generation, Born matching and projection; it is not a precision setting.

## Engineering acceptance and evidence

`--execution-mode integration_test` labels an engineering run in its saved spec.
Only that mode permits reviewer `test_harness`. Such a decision tests checkpoint
release and persistence; it is not a human scientific approval. The shortened
`--aa-gate-acceptance` is also restricted to that mode and explicitly excludes
the full benchmark. Normal runs default to `research` and reject synthetic
reviewers.

Actual server acceptance already recorded:

- `jobs/bbrecipe-contract-tests-v2-a1`: five contract/persistence tests passed,
  including version preservation, fixed input rejection and refusal of a
  synthetic reviewer in research mode.
- `runs/bbbar-aa-gate-20261031-a`: actual AA generation/check passed and stopped at
  the task-review gate. Reconstructing `Workflow` preserved the same interrupt
  and job ID; no task approval was fabricated.
- `experiments/goal_5h_20261031/recipe_aa_gate_acceptance_a1.json`: saved evidence
  for that real execution and reconnect.
- `runs/bbbar-recipe-full-20261031-a`: all ten v1 tasks passed on CPU 100,
  including newly generated self-energies and all registered Ward adapters.
  The combined task was absent before the task-review decision. Both the task
  and final review interrupts survived reconstructing `Workflow`. Explicit
  `test_harness` decisions in `integration_test` produced the intentionally
  separate terminal state `TEST_COMPLETE`, not scientific acceptance.
- `experiments/goal_5h_20261031/recipe_full_completion_a2.json`: full v1
  acceptance evidence. The previous `a1` acceptance checker had expected the
  wrong terminal string `COMPLETE`; `a2` records the actual `TEST_COMPLETE`.
  No scientific report was changed or recomputed for that correction. The ten
  jobs took about 646 seconds in total while sharing CPU 100; fresh self-energy
  generation/Born matching/projection accounted for about 404 seconds.
- `runs/bbbar-recipe-v2-20261031-a`: the actual full thirteen-task v2 chain passed,
  including new Z/Goldstone generation, projection using this run's bottom
  self-energies, reduction, local CT/numerical checks and both UV adapters. The
  thirteen jobs totalled 631.25 seconds on CPU 100. Both review gates were
  reconnected before explicit synthetic engineering decisions, and the final
  state is `TEST_COMPLETE` with `scientific_acceptance=false`.
- `experiments/goal_5h_20261031/recipe_v2_completion_a1.json`: v2 full-chain and
  gate evidence. `recipe_v2_web_registration_a1.json` proves registering that
  existing run in the workbench preserved its entire workflow state and job IDs.
- `jobs/bbrecipe-real-view-contract-a1`: a read-only test of that actual completed
  v2 workbench entry passed. The final displayed summary now comes from
  `combined`, so the earlier baseline's `missing bare neutral self-energy`
  label and intermediate Laurent values do not leak into the final summary.
  Baseline data remain available in their own task report; the test also verifies
  both original report bytes and the complete workflow state are unchanged.

The v3 extension is validated incrementally: version/DAG contracts plus actual
execution of its new lepton adapter. It does not rerun the thirteen unchanged
v2 tasks merely to relabel their evidence. A complete v3 fourteen-task execution
must not be inferred from those incremental tests.

- `jobs/bbrecipe-contract-tests-v3-a1`: six contract tests passed, including
  unchanged v1/v2 plans and the single additional v3 lepton dependency.
- `jobs/bbbar-v3-lepton-adapter-a1`: actual new adapter passed in 68.65 seconds,
  with all three phases run under confinement on CPU 100. The native reduction
  checks are **77/77 passed**. The fourteen-task plan was compiled, but only
  `ward_lepton` was executed for this incremental acceptance; no full v3 workflow
  or human review was started.
- `experiments/goal_5h_20261031/recipe_v3_lepton_stage_acceptance_a1.json`:
  explicitly records the executed task, unexecuted full chain, original native
  report paths and scientific scope. The operator basis, local CMS continuation
  and omitted-W controls are explained in
  `docs/LEPTON_NEUTRAL_WARD_20261031.md`.
