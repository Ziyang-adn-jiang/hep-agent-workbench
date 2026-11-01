# Native scientific data handoff: implemented and checked

The adapter keeps original Mathematica files intact. Wolfram reads and inspects
their expressions; Python checks a small JSON description before using or
publishing an artifact. This is a compatibility check, not a claim that a Ward
identity or a complete physical amplitude has been validated.

## Implemented interfaces

`src/hep_agent/scientific_artifacts.py` exports:

| Interface | Contract |
| --- | --- |
| `ordered_permutation(source_keys, target_keys)` | Exact, unique integral sets must agree. Returns zero-based indices mapping a coefficient vector to the target order. |
| `reorder_coefficients(values, source_keys, target_keys)` | Applies that permutation, preserving the integral–coefficient association. |
| `bind_coefficient_artifact(path, source_keys, dimension, normalization, inspection, target_keys=None)` | Attaches the actual source order, D0, normalization and inspection to a native coefficient file. An optional target order records the required permutation; it does not silently rewrite the file. |
| `zero_coefficient_vector(basis)` | Returns exactly one zero per basis element. |
| `validate_rule_coverage(expected_lhs, actual_lhs, zero_lhs=())` | Explicit zero rules count as coverage; omitting their LHS does not. |
| `NumericIdentity.from_dict(data)` | Requires point, D0, ordered propagators/masses, mass values, normalization, scaling, epsilon range and branch information for a family. Symbolic fields use canonical Wolfram `InputForm`. |
| `assert_numerical_identity(actual, expected, epsilon_range=None)` | Rejects a changed physical identity. A deeper epsilon expansion can serve a shallower consumer. |
| `merge_numeric_entries(entries, required_range=None)` | Accepts repeated identical coefficients from the same numerical identity; rejects cross-point/cross-D0 collisions and conflicting values. Scaling is restricted to the current integral, so legitimate overlaps between family subsets are accepted. |
| `publish_native_part(root, source, destination, inspection, expected_keys, pending_cache=None)` | Requires complete, resolved, finite data before writing the published file and its manifest. Never deletes pending input or cache. |

The Wolfram helper is `fixtures/native_contracts/contract_helpers.wl`:

```wl
NativeCoefficientVector[expr, masters]
NativeInspectVector[vector, masters]
NativeInspectRules[rules]
```

The zero case uses `Coefficient[expr, #] & /@ masters`. It does not index a
nonexistent entry of `CoefficientRules[0, ...]`. A source coefficient vector and
its ordered master list remain a pair throughout a handoff.

`NumericIdentity` does not infer a point or dimension from a directory name.
The real probe extracts point/masses/propagators/scaling from native cards,
checks the point on actual BC equalities, and extracts D0 from the producer's
explicit `dim -> D0 - 2 epsilon` conversion. Original `.m` expressions are not
parsed or simplified by Python.

## Real server regression

Job: `native-handoff-contracts-20261101-b`.

- CPU affinity: logical CPU 101, one thread.
- Runner confinement: Landlock + seccomp; writable root is only
  `/mnt/WG1/ziyanghuang/agent_build`.
- Scientific inspection: 5.95 seconds; 20 checks passed.
- Python unit tests: 23 passed in 0.04 seconds, including the saved native
  177-master fixture. No test was skipped in the final run.

| Actual input | Observed behavior |
| --- | --- |
| `WWg_dim8_kira_together/dim8/Masters.m` and `WWg_together/coefficients/dim8/Masters.m` | Both contain 177 unique keys; 28 positions differ. Explicit permutation preserves the association of synthetic coefficient values with these real keys. |
| Zero expression on that actual 177-element basis | Native Wolfram extraction returns 177 zeros, and all 177 zero-rule LHS remain covered. |
| `ZZg_kira_together/BOX_D2_6094/coefficients/BOX$D2$6094[-1, 0, 0, 1, 0, 1, 0, 2, 1]/coefficient.m` | Its unresolved `{0}[[2]]` is rejected; no published artifact appears. |
| `Justin_ckeck/AAg/table_dim6.m` | Entries 4 and 10 contain `ComplexInfinity`; publication is rejected. |
| Electron-loop `VVeL_bb1LCT` tables at the original and second points | Identical integral keys do not permit a merge across different points. |
| Original electron-loop D4 and D6 tables | Identical integral keys do not permit a merge across dimensions. |
| Same-point D6 `VVnoeL+eeV_bb1LCT` and `VV1L1LCT` | Five physically identical overlapping entries are accepted; duplicate LHS are not automatically errors. |
| Valid explicit zero-rule part | Publishes with a manifest; its pending source and cache marker remain intact. |

The five small numerical tables contain 36 entries in total. Their actual BC
points agree with their cards, their coefficients are numeric and finite, and
their epsilon dependence has the declared Laurent form. The two electron-loop
points are

```text
(s,t) = (6561, -956)
(s,t) = (87362/5,
 -165114656070177455065034459478166421316040754037210286 /
  64657825211755908094769742145900992773641099128275)
```

The first attempt, `native-handoff-contracts-20261101-a`, correctly passed the
order/zero/bad-file checks but rejected valid approximate Laurent polynomials:
the inspection had compared an approximate arithmetic zero with the integer
zero using `SameQ`. The corrected inspection checks Laurent structure directly
with `PolynomialQ` and exponent bounds. No `Chop`, tolerance relaxation, or
alteration of scientific values was introduced. Both attempt reports are kept.

Evidence:

- Server: `runs/native-handoff-contracts-20261101-b/report.json` and
  `native_inspection.json` under the authorized root.
- Local: `real_handoff_evidence_20261101.json` in this directory, including
  inputs, both attempt reports, the job completion record and unit-test output.

## Integration and limits

`native_abiss.status_native_stage` calls `bind_coefficient_artifact` after the
native coefficient stage has produced and inspected a vector.
`scripts/native_assembly_probe.py` calls `NumericIdentity`,
`assert_numerical_identity` and `validate_rule_coverage` on real family-card and
consumer data. These are production adapter calls, not tests alone.

`publish_native_part` is currently exercised by the real handoff probe and unit
tests. No existing AMFlow production/chunk runner has been migrated to this
publisher. Existing production files therefore do not acquire this gate merely
because the helper exists.

At the time of this review, the native ABISS contribution interface and the
archived NLO numerical assembly are separate routes. There is no implemented
consumer joining newly generated native coefficients to historical MI tables.
`require_archive_compatibility` detects the observed dimensional-normalization
incompatibility when called, but initially has no runtime caller outside tests.
A future join must require that check or an explicit validated conversion; the
helper alone must not be reported as an already enforced end-to-end gate.

Original production files and caches were not modified. Failure samples were
copied into the new probe attempt to exercise publication failure and cache
retention. The presence of an old invalid intermediate does not show that it
was consumed by a published historical amplitude. The WWg basis permutation
regression likewise does not allege a historical WWg error: its existing
50-stage script already establishes a common basis before writing coefficients.

This implementation does not establish that every arbitrary list labelled
`Masters` is an independent IBP basis; `SkipReduction` still needs that separate
precondition. Duplicate numerical records with different precision encodings
require an explicit Wolfram numerical comparison; the merger accepts exact
canonical coefficient equality and never silently rounds conflicting inputs.

The caller must inspect the current source in the same attempt before invoking
`publish_native_part`. The helper does not prove the provenance of an arbitrary
hand-written inspection dictionary. A run-local source-code snapshot freezes
our implementation, while external native coefficient/MI/CT files remain
referenced inputs unless that adapter explicitly snapshots them.
