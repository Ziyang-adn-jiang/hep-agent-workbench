# bbbar capability in the natural-language planner

The planner can now describe and select `bbbar_bfm_reference_v3`, and its explicit
submit action compiles the real fourteen-task recipe. The existing ttbar Born
and single-vertex profiles retain their parameter validation and execution paths.
This change adds no model provider, automatic approval or scientific calculation.

## Registered scientific meaning

The new contribution identifier is `one_loop_qcd_ew_ordered_interference`, with
process `e- e+ -> b bbar` and loop order 1. It denotes the fixed-colour,
spin-averaged ordered Born interference and named minimal-poles finite remainder
at the original reference point. It includes the registered Ward, UV and IR
checks. It does not mean a two-loop result, combined QCD/EW helicity amplitude,
inclusive cross section, arbitrary-point engine or quantum-gauge-parameter scan.

The catalog supplies profile-specific conventions. No ttbar top-mass, zero-width
or unit-coupling defaults are transferred to bbbar. All eleven parameters must
be explicit in an executable proposal:

```json
{
  "s_GeV2": "6561",
  "t_GeV2": "-956",
  "mb_GeV": "209/50",
  "mu_GeV": "1",
  "target_digits": 15,
  "mass_scheme": "complex_mass_original_rationals",
  "tadpole_scheme": "PRTS",
  "gamma5": "Kreimer",
  "normalization": "spin_averaged_fixed_colour_ordered_interference",
  "coupling_scheme": "symbolic_EL_GS_hadronic_DeltaAlpha",
  "finite_scheme": "minimal_poles"
}
```

Required approximations are `massless_external_electron`,
`stable_on_shell_bottom`, `internal_lepton_masses_retained`, `unit_CKM`, and
`quantum_gauge_xi_1`. Equivalent exact numbers such as `mb_GeV="4.18"` are
canonicalized; a different point, scheme or requested perturbative contribution
is rejected. Unsupported requests must retain their requested scope in a
non-executable proposal instead of falling back to this smaller capability.

The planner's included/excluded contributions, scope, fixed assumptions and human
checkpoints are set from the registered capability after validation. Required
limitations outside this requested observable remain visible as exclusions;
they are not silently described as completed capabilities.

## Execution boundary

`describe_capabilities` exposes the actual registry. `propose_calculation`
validates a proposal and records public events only. An explicit intent submit
then uses the existing Workbench dispatch, `compile_bbbar_run` and persistent
Workflow. It stops at `AWAITING_PLAN_REVIEW`, before any scientific job. Later
Ward and final review gates are unchanged. Registry/version details and science
acceptance are documented in `docs/BBBAR_RECIPE_20261031.md`.

Modified production files are only `src/hep_agent/intent_planner.py` and
`src/hep_agent/intent_service.py`. The old ttbar `compiler.py`, science scripts,
existing runs, pending research approvals and model settings were not edited.

## Observed acceptance: offline protocol, not model reasoning

On the actual server, `jobs/bbbar-intent-capability-tests-a1` passed **36 tests**
in 5.93 seconds (pytest 4.11 seconds), including old ttbar compiler and intent
regressions. The new test exercises the real Deep Agents tool protocol with a
local scripted model:

1. Read the actual capability catalog.
2. Submit an invalid bbbar point `s=6562`; receive a rejection.
3. Submit the supported point; receive an accepted canonical proposal.
4. Submit through the real IntentService/Workbench/compiler.
5. Reconnect to the same persisted human plan-review gate, with no jobs or
   approval decisions.

The actual created plan is
`runs/web-intent-1500c8ee87ea4bb0b71d6e95bb0404b6`, explicitly marked
`integration_test`; it has fourteen real adapter tasks and remains
`AWAITING_PLAN_REVIEW`. No scientific stage was executed. The offline intent
record was kept in an isolated test directory so the running online planner
could not consume it. Network connections and scientific job submission were
explicitly forbidden inside this test.

Stable acceptance evidence:
`experiments/goal_5h_20261031/bbbar_intent_capability_acceptance_a1.json`.
The test is `tests/test_bbbar_intent.py`.

No model API was called. This proves registry/tool/service/compiler/checkpoint
integration, not a live model's natural-language interpretation or reasoning
quality. The service must reload the new code before live planning can see this
capability.
