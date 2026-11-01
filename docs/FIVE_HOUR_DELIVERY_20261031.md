# Five-hour delivery: frontend v2 and the complete one-loop bbbar benchmark

Window: 2026-10-31 04:15–09:15, Asia/Shanghai. New scientific experiments stopped
at the deadline. The final process inventory contains no active owned scientific
workers. The local-only web service remains available on port 8766.

## Delivered result

At `s=6561 GeV²`, `t=-956 GeV²`, `mb=4.18 GeV`, `mu=1 GeV`, the candidate
contains all 16 external-helicity combinations of the Born amplitude and the
complete QCD and EW one-loop finite virtual remainder:

```
M_hard[h] = EL² B[h] + EL² GS² Q[h] + EL⁴ (E[h] + H EH[h]),
H = DeltaAlpha_had^(5)/alpha.
```

The coupling factors and hadronic input remain explicit, as in the original
reference calculation. Individual amplitudes have fixed external colour and no
spin average. All loop factors are already included.

- Data and usage: `experiments/goal_5h_20261031/finite_amplitude_package/`.
- `evaluate.py` evaluates the coefficients with explicitly supplied `--el`,
  `--gs` and `--h`, using only the Python standard library.
- The published coefficients reproduce the new workflow within `1e-20`; the
  largest observed absolute difference is about `1.5e-71`, from symmetry-zero
  rows. This is a reproducibility observation, not a 71-digit accuracy claim.
- Target accuracy is 15 digits, with a fixed `1e-20` comparison threshold.

The spin-averaged, fixed-colour ordered interference used as an independent
cross-check is:

```
QCD / (EL⁴ GS²) = -0.52583420341998465030 + 1.03339854037983525337 i
EW / EL⁶       = -2.56379808675539985941 - 1.19790871803843107377 i
                 + 0.29107238573884131984 H.
```

These values contain the initial `1/4` spin average, but neither `Nc` nor
`2 Re`. They supplement, rather than replace, the complete helicity data.

## Actual independent checks

| Check | Evidence and scope |
|---|---|
| Contribution coverage | 219 native EW graphs: 163 non-tadpole plus 56 insertions; actual sector decomposition and PRTS completion, including the omitted closed-electron Higgs tadpole and explicit one-point counterterm |
| Ward | Neutral two-point/Goldstone/Higgs, bottom photon and Z/Goldstone, and off-shell massless-electron identities; omitted-diagram, phase and CT negative controls |
| UV | Independent QCD/EW vertex-field CT checks; actual-source supplementary audit 68/68, including all 9 boxes, 2 extra zero electron graphs, 22+7 vector vertices and 123 neutral self-energy graphs |
| Neutral UV precision | Four nonzero current coefficients cancel against parameter CT at the reference point, without reading the IR operator; this part is a numerical same-point comparison, not a general symbolic MassRC proof |
| IR | Each helicity's double and single poles match the independent operator; actual CT omission and IR-sign controls fail |
| Finite amplitudes | QCD helicity 31 checks and EW finite 72 checks; independent original ABISS finite ordered interference agrees within the declared threshold |
| External-state basis | 48 structures, exact rank-eight Gram basis; 6 exact and 80 numerical checks, including scalar/Pauli deletion controls |
| QCD Pauli | Independent parameter integral and primary analytic form factor, 7 checks |
| gamma5 scope | Actual 107 closed traces have only one-/two-point structure; odd-gamma5 terms vanish after covariant tensor integration, 10 checks with nonzero controls |

Detailed qualifications and source references are in
`BBBAR_FINAL_SCOPE_REVIEW_20261031.md`,
`BBBAR_FULL_SOURCE_UV_COVERAGE_20261031.md` and
`BBBAR_FINITE_AMPLITUDE_REVIEW_20261031.md`.

## Reproducible workflow and recovery

The new explicit profile is `bbbar_bfm_reference_v4`. Its real acceptance run is
`bbbar-recipe-v4-20261031-a`:

- 15 tasks and 21 native phases completed, with 892 checks and 16 helicity rows.
- Owned code was copied to a run-local snapshot. Original MI data, scientific
  installations and external CT sources remain explicit read-only inputs.
  This replay does not regenerate the existing AMFlow boundary data.
- The workflow really stopped at the Ward gate. Reconnecting preserved the
  interrupt and job identities; downstream assembly had not been submitted.
- A controlled cancellation after four QCD phases cleaned up three owned
  processes. Retry created attempt 2, reused those four verified phases and
  regenerated the interrupted EW phase. All 14 upstream tasks were retained.
- The current tasks' elapsed times sum to 924.17 seconds on logical CPU100;
  the cancelled attempt used another 29.45 seconds. Reuse saved 26.29 seconds.
- Supplementary checks used this same fresh run's inputs: UV 68/68 and gamma5
  10/10 passed. Original run history and numerical outputs were preserved.
- Final status is `TEST_COMPLETE`, with `scientific_acceptance=false`.
  All synthetic approvals were explicitly `integration_test/test_harness`.
  No research run was scientifically approved on the user's behalf.

Acceptance records are `recipe_v4_completion_a1.json` and
`recipe_v4_supplements_a1.json` under `experiments/goal_5h_20261031/`.
See `BBBAR_V4_FRESH_PIPELINE_20261031.md` for the input/output contract.

## Frontend and execution access

The frontend references JanusX's workspace organisation while retaining the
existing backend: adjustable navigation/evidence panes, document tabs, actual
dependency graphs, light/dark themes, activity/log drawer, grouped Ward checks,
phase reuse evidence, and QCD/EW helicity tables.

Open the locally forwarded `http://127.0.0.1:8766/`, select the bbbar experiment
or the full finite-helicity acceptance run. The experiment's replay button
creates an explicit v4 plan and waits for real human review. For compatibility,
the general compiler default and natural-language capability catalogue still
use v3; v4 is available explicitly and through this replay entry.

The full fresh report is 192,807 bytes. The report viewer was adjusted to read
up to 1 MiB so it can display this report intact; log-tail limits are unchanged.

The last real model probe used `gpt-6-astra`, effort `max`, zero retries and the
configured Responses endpoint. It returned `429: The usage limit has been
reached` after 4.595 seconds. The frontend distinguishes configured credentials
from this failed connection check. The science loop was driven by the current
Codex session and the deterministic executor, not a successful server-side
Deep Agents model loop.

## Diagnoses that changed the implementation

1. A shallow source inventory missed nested original self-energy results.
   Recursive source inspection recovered the independent reference.
2. A negative-momentum positron pattern escaped the massless-open-electron
   replacement. Actual spinor inspection caught and corrected it.
3. Numerical evaluation changed basis labels, producing a vacuous zero
   extraction. Atomic labels, exact reconstruction and nonzero checks fixed it.
4. A simultaneous propagator/mass replacement omitted the Z-mass derivative
   in the parameter counterterm. Sequential replacement restored the term.
5. A textual intermediate broke a numerical exponent across a line boundary,
   returning `Null` and a false zero tadpole. Exact WXF round-trip checks fixed
   the interchange and rejected the old attempt.
6. Aggregating intermediate summaries left obsolete missing-sector labels in
   the final UI. Final assembly now replaces those intermediate summaries.
7. The original UI showed only report-wiring checks at the Ward gate. The new
   viewer exposes the grouped native physics evidence and negative controls.

Failed attempts remain available. Acceptance thresholds were not loosened.

## Boundaries and next experiment

This is a fixed-point, fixed-mass CMS/PRTS, quantum-gauge-parameter-one result,
with massless open electrons, massive closed leptons, massless u/d/s/c and unit
CKM. It is a minimal-Laurent-pole finite virtual amplitude, not an inclusive
cross section or automatically the draft's other finite-subtraction convention.

The new amplitudes use FormCalc D-dimensional algebra and physical 4D external
spinors, with the original ABISS/Kreimer finite Born projection as a separate
check. Gram reconstruction establishes kinematic completeness, not a second
independent evaluation of the finite EW loop coefficients orthogonal to Born.
There is no general gamma5-scheme conversion or arbitrary-gauge/kinematic scan.
The epsilon-zero package must not be used as unverified positive-epsilon input
to NNLO subtraction.

A next independent calculation was designed but **not started**: a Born-
orthogonal finite projection of the complete 22-graph bottom EW subset using
ABISS/Kreimer and independent tensor reduction. Its material/interface audit
is ready; it is not counted as a completed check in this delivery.

Final human scientific review and restoration of the upstream model quota are
still outstanding. Neither is silently replaced by an engineering PASS.
