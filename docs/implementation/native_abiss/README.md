# Native ABISS contribution adapter

This entry point reuses the team's actual ABISS diagram generation, ordered
Born interference and dimensional-remnant functions. It does not use the
custom external-spinor replacement from the earlier demonstration. The tested
configuration is a **two-loop gZ triangle contribution** to
`e- e+ -> b bbar` in Jiang's existing project. `(101, 2)` tests the archived
raw decomposition with nonzero D6; `(142, 1)` tests fresh generation followed
by a small native interference. It is not the complete two-loop amplitude and is not the independently
assembled one-loop fixed-point result.

## Physics inputs and execution stages

`NativeAbissSpec` makes the process, loop order, BFM model, generic model,
diagram selection, gauge choice, native `SetZeroMassParticles` rules,
projection and normalization explicit. The input directory is copied from
`/mnt/WG1/jiangzhu/2L_Tran_g_Z/input`; it contains the actual `kinematics.m`
and ordered propagator-family definitions. In this team's gZ prescription,
both the external kinematic rules and native zeroMass rules are supplied:

```wl
SP[p1,p1] -> 0
SP[p2,p2] -> 0
SetZeroMassParticles[{mu->0,md->0,mc->0,ms->0,me->0}]
```

They are independent inputs. The adapter does not infer the internal-mass
prescription from whether a graph contains a closed trace. The Latin `mu` in
the zeroMass list is the up-quark mass; it is not ABISS's Greek `\[Mu]`
renormalization scale used below.

| Stage | Native operation | Output and meaning |
|---|---|---|
| `generate` | `CreateTopologies`, `InsertFields`, `CreateFeynAmp`, `ExtractAmplitude` | The selected gZ graph set and two Born amplitudes; the selected pair is compared with the team's stored amplitudes. |
| `interference` | `AmpSquare[loop[[101]], born[[2]], MeanOverInitialState->True, ColourAlgebra->True]` | Immutable bare ordered interference `raw.m`; no extra `2 Re`, UV or IR subtraction. |
| `dimrem` | `ComputeDimRem[raw]` | Separate D4, D6 and D8 files. The raw expression is not overwritten. Exact zero channels are marked as requiring no numerical job. |
| `route` | `ShiftAndSave`, `GenerateAndSaveKiraInput` | Native momentum routing and scalar-integral expressions, in a new stage directory. No Kira solve is launched. |
| `coefficients` | `ImportRules`, `ApplyRules`, ordered coefficient extraction | Coefficients bound to the exact ordered basis; the vector reconstructs the reduced expression. Generic reduction-rule dimension is evaluated at `d = D0 - 2 eps`. |

The coefficient stage requires explicit `ordered_masters_path`,
`reduction_rule_paths`, `consumer_convention` (`native_current` or
`archived_team`), and `basis_kind` (`independent_ibp_masters` or
`integral_evaluation_basis`). A set of unresolved but evaluable integrals may
be a valid evaluation basis; the adapter does not claim its IBP independence
or silently enable AMFlow `SkipReduction`. An unexecuted stage remains
`prepared`; a process exit alone does not establish a scientific check.

## API

Use the explicitly configured small `(142, 1)` contribution for the first
fresh-chain run. From the server workspace:

```sh
.venv/bin/hep-agent --root /mnt/WG1/ziyanghuang/agent_build \
  native-contribution prepare my-small-gz 001 \
  --spec fixtures/native_abiss/team_gz_142_1.json

.venv/bin/hep-agent --root /mnt/WG1/ziyanghuang/agent_build \
  native-contribution run my-small-gz 001 --stage generate

.venv/bin/hep-agent --root /mnt/WG1/ziyanghuang/agent_build \
  native-contribution status my-small-gz 001 --stage generate
```

After the preceding stage reports `passed: true`, run `interference`, then
`dimrem`, then `route` with the same `run_id` and attempt. The small fixture
selects `(142, 1)` from the actual gZ graph set; its native interference and
dimensional decomposition were verified in this round. Intermittent model
initialization crashes remain a runtime limitation, as recorded below.
The `--fixture team-gz` shortcut and `team_gz_spec()` defaults select `(101, 2)`;
its fresh interference exceeded the current 300-second budget. Use that
contribution primarily as the demonstrated archived-raw D6 normalization and
routing sample, not as the first small fresh-chain example.

```python
from hep_agent.native_abiss import (
    prepare_native_attempt, submit_native_stage, status_native_stage,
    team_gz_spec, numerical_dimensions, require_archive_compatibility,
)

root = "/mnt/WG1/ziyanghuang/agent_build"
spec = team_gz_spec(contribution=(142, 1), mode="native_selected_contribution")
prepare_native_attempt(root, "my-gz-contribution", "001", spec)
submit_native_stage(root, "my-gz-contribution", "001", "generate")
# After that stage passes:
submit_native_stage(root, "my-gz-contribution", "001", "interference")
# After the interference passes:
submit_native_stage(root, "my-gz-contribution", "001", "dimrem")
result = status_native_stage(root, "my-gz-contribution", "001", "dimrem")
```

For an archived raw input, use `mode="existing_raw_contribution"` and submit
`dimrem` directly. The CLI in `scripts/native_abiss_probe.py` exposes the same
methods. Stages have stable job IDs. Repeating a submission reconnects; changed
physics or stage inputs require a new attempt. Each stage runs through
`JobRunner` with CPU 100, one thread and a 300-second initial timeout. New
attempts retain earlier results and failures. Outputs are under
`runs/<run-id>/native_abiss/attempts/<attempt>/` inside the authorised root.

## A real normalization incompatibility found during validation

Current `Abiss-main/Abiss.m:1586–1587` multiplies the shifted channels by
`(1/Pi)^L` and `(1/Pi^2)^L`. The saved older package
`Abiss-main.backup-20260901T102124Z/Abiss.m:1585–1586` (also the `Abiss-main_speed_up`
copy) instead uses `(1/(Pi*mu))^L` and `(1/(Pi*mu)^2)^L`.

For the tested two-loop contribution, the current and historical D4 channels
agree exactly. The D6 comparison gives the exact symbolic relation

\[
 C_{6,\mathrm{current}}=\mu^2 C_{6,\mathrm{archive}}.
\]

The report checks this relation at symbolic positive renormalization scale,
without setting `mu=1`, and records `conversion_applied=false`. D8 is exactly
zero in this example. The source formulas would predict a `mu^4` difference
for a nonzero two-loop D8 channel, but this example cannot test that factor.

The native stage may pass while `archive_compatible=false`.
Submitting the coefficient stage for `consumer_convention="archived_team"`
reads the upstream dimensional report and calls
`require_archive_compatibility(report)` before starting a job. The Wolfram
stage repeats that check. Current-convention coefficient bindings carry the
actual archive-compatibility finding and its source report.
No normalization conversion is applied automatically. The original one-loop
archived assembly and its conventions are a separate entry point.

## Runtime failures preserved during development

The original FormCalc `Install[$ReadForm]` attempted the shared-memory
MathLink transport and stalled in the confined worker. The explicit deployed
FormCalc runtime changes only that transport to
`Install[LinkLaunch[$ReadForm, LinkProtocol -> "TCPIP"]]`; original ABISS
remains unmodified. A trial that preloaded FormCalc before FeynArts crashed
when loading the generic model. Preserving the original order—FeynArts,
then FormCalc, then ABISS—produced one successful 142-graph generation, but
a later generation attempt with the same order crashed again. Therefore
model loading remains an intermittent kernel/runtime issue; the root cause
has not been established. The successful generated list was reused for the
small 142_1 interference. The 101_2 fresh interference reached the 300-second
budget and its owned process group was stopped. These attempts and logs
remain recorded; they are not failed physics comparisons.

Wolfram `CopyFile` also attempted metadata operations forbidden by the
confined worker. Routing now writes new expression files with `Put[Get[...]]`
and calls native `ShiftAndSave[..., Overwrite->True]` only on those fresh
stage-local copies. The raw input and preceding dimensional outputs remain
unchanged. The earlier routing attempt and its permission messages are kept.

The read-only team files, original packages and production runs are untouched.
No complete two-loop Kira run, AMFlow job, Ward test, counterterm sum, or finite
amplitude is inferred from these contribution-stage checks.

## Recorded execution results (2026-11-01)

| Test | Actual result |
|---|---|
| Fresh generation of original gZ selection | 142 loop graphs and 2 Born graphs; selected original expressions agree; 17.65 s. |
| Fresh 142_1 native interference | Exact agreement with the team's raw interference; 13.62 s. |
| Fresh 142_1 dimensional decomposition | D4 nonzero; D6 and D8 zero; 7.38 s. |
| 101_2 immutable-raw decomposition | D4/D6 nonzero, D8 zero; two successful attempts, 21.41/21.61 s; all three output files byte-identical. |
| 101_2 native routing and Kira input generation | 93 D4 integrals, 13 D6 integrals, no D8 integrals; union is 105 integrals; 142.47 s. |
| Ordered coefficient extraction in this 105-integral evaluation basis | Three vectors of length 105; all reconstruct their expressions exactly; D8 is the full zero vector; accepted attempt 8.11 s. No IBP solve was performed. |
| Historical-convention submission | Rejected from the actual dimensional report before any coefficient job was created. |
| Reconnect and retry | Repeated submission reuses the stable job record; a fresh attempt leaves earlier raw/output evidence intact and agrees byte-for-byte. |

The first coefficient attempt wrote a passed mathematical report but the
kernel crashed while exiting. It is kept as a failed job, not a published
binding. Only a subsequent attempt with both a successful job and successful
mathematical checks is consumable. `evidence.json` contains the job identities,
reports, repeat comparisons and source-normalization excerpts.

The initial standalone pytest invocation used
`/tmp/pytest-of-ziyanghuang/pytest-0`; that invocation's directory and its
`pytest-current` symlink were removed. Subsequent test runs use explicit
`agent_build/runtime/native_abiss_pytest` paths. This exception is distinct
from the scientific jobs, all of which ran inside JobRunner confinement.
