# Actual full-source EW UV coverage

The independent probe
`experiments/bbbar_v1_20261031/full_uv_coverage_b/report.json`
passes **68/68 checks** in **65.12 seconds** on CPU100. It reads the actual
accepted 219-diagram FeynArts source and the independently reduced four-sector
sources. It does not read an IR operator or the final finite-amplitude result.
The accepted calculations and the running v4 source snapshot were not modified.

## Results and evidence strength

| Actual source | Result | How checked |
| --- | --- | --- |
| Nine boxes, original graph numbers 32–40 | Every individual UV contribution is exactly zero | Fresh per-diagram `CalcFeynAmp`, then native `UVDivergentPart`; exact algebra with `S+T+U=2 MB^2` |
| Two additional electron diagrams, original graph numbers 23–24 | Each native amplitude is literally zero, and its UV part is zero | Fresh individual FormCalc evaluation of the actual HZZ/HWW-induced electron-Higgs source |
| All nine electron diagrams | Their UV equals the actual seven vector-exchange diagrams exactly | Compare native UV expressions before Born contraction |
| Actual 22 bottom and seven vector-electron diagrams | Their UV expressions equal the sources used in the independently verified chiral field-CT checks exactly | Compare uncontracted symbolic expressions against `ew_uv_b/work/individual_vertex_uv.m` |
| Actual 123 neutral self-energy diagrams | Their native UV plus the parameter CT cancels in every spinor structure at the reference point | Apply `UVDivergentPart` before numerical evaluation, project onto the common 48-structure basis, compare with the independently constructed parameter CT UV coefficients |
| Original 56 zero-momentum insertions | Covered by the separate completed PRTS ledger | The exact original-source + missing-electron completion + full one-point CT cancellation is established by `prts-a4`; these contributions are not added a second time |

The neutral comparison has four nonzero current coefficients (`ewB23`, `ewB34`,
`ewB46`, `ewB47`). All pass a scaled `1e-30` threshold; the stored residuals are
precision zeros with accuracies around 71–72 digits. This residual metadata is
not a claim of independently certified 72 physical digits. Omitting the
parameter CT leaves a nonzero native UV expression, providing a negative control.

The parameter CT is the already independently verified Born variation in
`delta e/e`, `delta sW^2` and `delta MZ^2`, with its actual numerical mass/charge
renormalization constants. The neutral test therefore consists of symbolic
**bare UV-only extraction followed by a reference-point numerical CT comparison**.
It is not a new symbolic derivation of every `MassRC`/charge constant at arbitrary
kinematics. The independently checked fermion-current field CT cancellation,
by contrast, is symbolic before numerical evaluation.

Together these statements cover the actual 163 non-tadpole graphs and the
separately completed 56-graph PRTS sector in the accepted approximation. They
do not rely solely on superficial power counting or on a total Laurent pole
matching an IR formula. The scope remains quantum gauge parameter `xi=1`,
massless open electron lines, massive closed leptons, and the stated reference
point for the neutral numerical comparison.

## Artifacts

Under `full_uv_coverage_b/work/`:

- `individual_diagram_uv.m`: the actual extracted expressions for all nine
  boxes and two extra electron diagrams.
- `actual_sector_uv.m`: full bottom, electron and neutral UV expressions.
- `uv_coverage_evidence.m`: source-to-source comparisons and neutral projected
  UV/CT expressions.
- `uv_coverage_evidence.wxf`: numerical neutral UV and parameter CT interchange.
- `uv_coverage_report.json`: all 68 checks, actual graph IDs and four nonzero
  neutral-current comparisons.

The first attempt `full_uv_coverage_a` is preserved. It omitted the on-shell
Mandelstam relation when simplifying the individual box UV coefficients. The
remaining expressions contained `S+T+U-2 MB^2`; applying this physical identity
in the second fresh evaluation gives exact zeros. No numerical threshold, pole
definition, or UV expression was adjusted.

## Reproduction and fresh-run inputs

The new independent files are:

- `scripts/bbbar_full_uv_coverage.py`
- `fixtures/bbbar_full_uv_coverage/check.wls`

Run through the existing confined `JobRunner` on CPU100:

```text
python bbbar_full_uv_coverage.py
  --root ROOT --output NEW_OUTPUT
  --source-work FULL_SOURCE/work
  --sectors-work FOUR_SECTORS/work
  --ct-work COUNTERTERMS/work
  --basis-file BARE/work/spinor_basis.m
  --vertex-uv-work INDEPENDENT_VERTEX_UV/work
```

`--source-work` must contain the actual 219-graph `ew_feynarts.m`;
`--sectors-work` contains the four native sector subdirectories;
`--ct-work` contains `ct_and_tadpole_formfactors.wxf`;
`--vertex-uv-work` contains `individual_vertex_uv.m` from the independent
field-CT calculation. The wrapper supports `HEP_CODE_ROOT` and records all
explicit input paths. A later fresh recipe can supply its own artifacts without
changing the accepted source files or reading an old successful report as a
substitute for a new calculation.

## Fresh v4 run supplement

The completed fresh recipe `bbbar-recipe-v4-20261031-a`, attempt
`fresh_helicity/0002`, was checked again with its own newly generated full
source, four sectors, counterterms, 48-structure basis and independent
vertex-UV output. The supplemental job
`v4-fresh-full-uv-20261031-a` passed **68/68 checks in 52.141667 seconds** on
CPU100. Its authoritative report is
`runs/bbbar-recipe-v4-20261031-a/supplemental_uv/attempt0001/report.json`.

The supplemental probe has a separate source copy under
`runs/bbbar-recipe-v4-20261031-a/supplemental_uv/source`; it did not change the
original v4 source snapshot, plan or 21-phase history. This is a new
calculation against the fresh inputs, with the same symbolic-versus-numerical
scope distinctions listed above.
