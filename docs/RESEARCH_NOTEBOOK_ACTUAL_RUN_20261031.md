# Actual-run research notebook — first version

The live private frontend at http://127.0.0.1:8766/ now connects its bbbar
research narrative to `bbbar-recipe-v4-20261031-a`.

## Delivered

1. **Actual scope and plan:** fixed-point one-loop QCD/EW specification,
   exact masses and conventions, 15 saved tasks with dependencies, process/report
   results and attempt numbers. The 21 native phases identify four reused QCD
   phases and seventeen phases executed in attempt 2. Existing MI/RC reuse is
   stated separately. Integration-test gate decisions are distinguished from
   unsigned human scientific review.
2. **Actual EW graph atlas:** all 219 original FeynAmp records joined to their
   FeynArts topology and particle insertions, checked against the original sector
   report (22 bottom vertices, 9 electron vertices, 9 boxes, 123 neutral
   self-energy graphs, 56 reducible one-point insertions). Each entry exposes
   GraphID, internal fields/masses, momentum denominators and full bare amplitude.
   The SVG uses actual connectivity with frontend-chosen positions, not FeynArts
   Paint output. Open-line electron masses display zero; closed-loop electrons
   retain ME, matching the actual amplitude processing.
3. **Executed code:** eight literal source excerpts with line numbers, syntax
   highlighting, copy controls and links to the full immutable run snapshot.
   The main sequence explains generation, scalar/MI matching and reduction,
   counterterms and finite helicity assembly, with input/output files.
4. **Formulas and notes:** locally rendered TeX for BFM Ward identities,
   Born parameter variation, PRTS, UV residues, explicit QCD/QED IR poles and
   finite-scheme differences. Literature identities, local specializations and
   reconstructed algebra notes are identified separately. Notes cover the
   tensor-denominator identities and the Z-propagator mass derivative.
5. **Existing numerical results:** the actual experiment API remains the source
   of finite results and validation statuses. These were compared with the saved
   v4 report; physical acceptance remains false/unsigned.

## Verification evidence

- TypeScript and Vite production build passed.
- `node --test tests/researchDossier.test.ts tests/researchEvidence.test.ts
  tests/taskHistory.test.ts`: **12 passed**.
- Exact source comparisons cover 219 graph expressions and all 8 source slices;
  counts, resume provenance, synthetic review meaning, TeX parsing and numerical
  consistency are checked independently of the UI renderer.
- All **14** newly registered artifact endpoints returned their full content;
  none was truncated, including the 854,805-byte dossier.
- Live browser checked graph switching (including WW box #36), original
  propagator/amplitude expansion, executable source retrieval, plan expansion,
  Ward/UV/IR tabs, and actual code formatting. Open electron line #32 shows mass
  zero, closed electron bubble #161 retains ME. Browser console: no errors.
- Screenshots: `notebook_actual_graph_20261031.png`,
  `notebook_executed_code_20261031.png`, `notebook_ward_formulas_20261031.png`.

## Implementation and boundaries

Read-only collection: `scripts/collect_research_dossier.py`.
Reproducible extraction: `scripts/build_research_dossier.py`.
Rendering: `web/src/ResearchNotebook.tsx`, `web/src/RunDossier.tsx`,
`web/src/research.css`. Dataset: `web/public/notebooks/bbbar-v4.json`.

Server changes were confined to `/mnt/WG1/ziyanghuang/agent_build`: static
frontend files, source/docs, a presentation dossier and additions to the existing
artifact allowlist. No physics jobs, model calls, gate submissions or backend
restart were needed. Original scientific files and outside workspaces were not
modified.

This is a concrete notebook for the saved v4 calculation, not yet an automatic
notebook generator for arbitrary future processes. The interactive atlas covers
EW source graphs; Born/QCD/counterterm evidence remains linked through reports.
Individual diagram finite numbers are not invented: the run saved sector-level
coefficients. The new explanatory notes do not establish a new independent loop
calculation or final human scientific acceptance. The bundled math/highlighting
adds frontend weight; Vite reports a large JS chunk (about 918 kB uncompressed),
which does not block the build or the checked page interactions.

Physics references shown at the relevant equations:

- Denner, Weiglein, Dittmaier, [hep-ph/9410338](https://arxiv.org/pdf/hep-ph/9410338),
  equations (24)–(30), (37), (41)–(42).
- Armadillo et al., [arXiv:2511.20365](https://arxiv.org/html/2511.20365v1#S2),
  section 2; the code specializes charges, physical branch and minimal-pole
  convention explicitly rather than claiming the literature finite scheme.
