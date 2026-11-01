# High-precision physics workspace frontend

## Actual-run research notebook, 2026-10-31

The bbbar notebook now describes the saved `bbbar-recipe-v4-20261031-a` run:
actual plan/dependencies/reused phases, exact parameter conventions, all 219 EW
source graphs, line-numbered executed code, and Ward/UV/IR formulas and notes.
Narrative text is authored from the run evidence; it is not a claim of a new
server-model research execution. Scientific human approval is still unsigned.

`RunDossier.tsx` renders `public/notebooks/bbbar-v4.json`. The dossier is extracted
from original `ew_fields.m`, `ew_feynarts.m`, the sector report, `plan.json`, the
run API and `runs/.../code/`. Graph layouts are frontend SVGs of actual connectivity;
they are not FeynArts `Paint` exports. Every graph retains its original GraphID,
particle assignment, denominators and complete FeynAmp expression. Only the EW
source atlas is browsable in this first version; Born/QCD/CT have report links.
No per-graph finite numerical contributions were saved by the scientific run.

From the project root, rebuild the read-only dossier using:

```sh
python3 -B scripts/collect_research_dossier.py
python3 -B scripts/build_research_dossier.py
cd web
pnpm run build
node --test tests/researchDossier.test.ts tests/researchEvidence.test.ts tests/taskHistory.test.ts
```

Use pnpm 11 (the existing dependency store), not the system's pnpm 10 or npm.
KaTeX formulas, fonts and highlight.js are bundled locally. The dossier builder
does not evaluate Wolfram code: it extracts balanced generated expressions and
checks all 219 graph/field identities and sector counts. Numerical results still
come from the experiment API and are compared with the actual v4 report in tests.

Full-source evidence links use the existing manifest allowlist. The 14 added
entries point to saved run files and `experiments/notebook_v1_20261031/dossier.json`.
Deployment changes static assets and evidence registrations only, with no backend
restart, new science job, model call or review submission. The API/status records
and physical precision were preserved. A static dossier is explicitly tied to
this run, not a live universal notebook generator for new processes.

This private, same-origin React workbench accepts natural-language physics requests, displays the backend planner’s public events and PhysicsSpec, and opens validated calculation plans at the existing human review gate. Model configuration is read from `/api/profile`; the frontend never holds API credentials or calls a model provider directly. No scientific values or execution events are simulated. Available run profiles cover γ/Z Born and the single bare QCD vertex validation chain; neither represents a complete renormalized higher-order amplitude or cross section.

## Build and serve

From this directory, with Node.js and pnpm available:

```sh
pnpm install --frozen-lockfile
pnpm run build
```

Deploy `dist/` to the backend's configured `web/dist/` path. Do not copy `node_modules/` to the server. The FastAPI service serves both these local assets and `/api`; all fonts and assets are local, with no CDN dependency.

For frontend development, first expose the private backend on local `127.0.0.1:8766`, then run:

```sh
pnpm run dev
```

The development server at `127.0.0.1:5173` proxies `/api` to that backend. This is the real backend, so submitting a form or review changes a real run. `vite preview` is only for inspecting a built frontend; use the FastAPI service for a working same-origin application.

## Usage

1. Use the natural-language entry to describe the process, background-field method, requested contribution, kinematics, precision and checks. The optional example button explicitly inserts the Born plus single-vertex validation chain, not a complete two-loop calculation; the editor starts empty. The alternative parameter form remains available with √s = 500 GeV, cos θ = 1/3, mₜ = 172.69 GeV and 15 digits.
2. Inspect public events and the proposed PhysicsSpec: included/excluded contributions, approximations, assumptions, missing capabilities and human checks. Requests beyond available capability retain their original scope and stop at `NEEDS_CAPABILITY`; the UI never silently reduces a two-loop request to one graph.
3. For a `READY` proposal, click **生成计算计划**. This creates a run at the original plan review gate; it does not approve execution. Enter the actual reviewer’s name only after reviewing parameters and scope.
4. Inspect reports and logs through the workflow. For a vertex run, the Ward gate shows the correct-momentum zero projections and wrong-momentum nonzero controls. Read the actual Born result and separate bare-vertex Laurent coefficients where included. Their colour/interference normalizations differ. Precision is established by independent server checks, not displayed digit count.

The advanced `integration_test` purpose is explicitly labelled throughout the run. Only that mode permits the `test_harness` reviewer used for software acceptance. Research mode requires actual human review. Closing the page does not stop the backend controller. The current single controller slot remains occupied while its active run waits at a review gate.

Cancellation requests apply to a single job attempt. The UI reports cancellation only after the worker confirms it. Runtime retry preserves the previous attempt, and controller recovery reconnects the persisted workflow without approving a gate. Accepted pending actions disable repeat submissions until the backend processes them.

Theme and selected run/request IDs are stored in the browser; statuses, reports, decisions, and numerical values always come from the API. A disconnected page labels its retained data as stale. Desktop uses ReactFlow; narrow screens present the same actual tasks and dependencies as an accessible step list.

## Validation scope

The production build runs TypeScript checking and Vite bundling. Initial layout checks used an explicitly labelled offline browser fixture for empty/plan states only, with no scientific values; that fixture is not included in the app. Live workflow and scientific acceptance are recorded in the main project run reports, separately from frontend layout checks.

Natural-language integration uses `/api/intents` (create/list), `/api/intents/{id}` (details), and explicit `retry`/`submit` actions. Polling displays only persisted public events, never hidden chain-of-thought. Frontend build validation does not certify model planning quality; actual model and workflow acceptance are recorded separately by the backend.

## Workspace v2

The frontend now uses a compact desktop workspace inspired by the actual JanusX frontend. See [DESIGN_REFERENCE.md](./DESIGN_REFERENCE.md) for the inspected sources and attribution boundary. The backend is unchanged.

- The left tree filters real requests and runs. Opening an item adds a tab; closing a tab does not stop or delete its run.
- Drag the thin dividers to resize the sidebar or evidence pane. Focus a divider and use arrow keys for keyboard resizing. Top-bar buttons collapse either side.
- Open **活动 / 日志** in the bottom status bar to inspect public events or the selected task's stdout/stderr. The drawer can be resized vertically.
- The request editor starts empty. Its example button inserts the existing validated-chain example without calling the model. Submission remains explicit.
- Light paper/ink styling is the default; dark mode remains available. No independent agents or terminal sessions are implied by the panes.

Layout validation must check the actual sidebar/main/pane widths and usable controls, not just document scroll width: clipped flex children can hide overflow from that metric.

## Read-only science experiments

The **科学实验** section lists the server's real experiment manifests. A selected experiment opens a workspace tab with separate scope/Ward/UV/IR/finite-term checks, iteration hypotheses/results/decisions and actual job states. Process success is displayed separately and never promotes a scientific check to `PASS`.

The evidence pane reads only artifacts registered by that manifest. It displays source paths and explicitly marks truncated responses. The experiment view adds no submit, retry, approve, or scientific execution action; it uses only `GET /api/experiments`, `GET /api/experiments/{id}` and the registered artifact endpoint. `driver` and `model_api_used` are shown as provided by the server. A public-activity drawer can list the experiment's actual jobs.

## Task sidebar (2026-10-31)

The sidebar now presents one flat research-task list, with a single New Task
entry and search. Source records remain intact: request-to-run links come from
`Intent.run_id`, and the existing bbbar research campaign and ttbar validation
history are explicitly grouped in `src/researchTasks.json`. This file is UI
navigation metadata; it does not change scientific scope, approve a run, or
infer membership from a matching process name. Unlinked new records remain
separate tasks. A newly submitted intent and its run appear as one task.

Inside a task, the content bar switches between the available proposal,
calculation records, and research evidence. A selector retains access to older
versions and kinematic points. Per-task last-view choices are kept in the
browser; the original record selections still restore on reload. Native job
state and human approval gates continue to come from the existing endpoints.

Validation: `node --test web/tests/taskHistory.test.ts` (5 cases) and
`npm --prefix web run build` passed. Live browser verification covered searching
by a historical run ID, returning to the original proposal, selecting the 600
GeV run and restoring it after refresh, and opening the old bbbar research plan
with its AWAITING_PLAN_REVIEW state retained. Seven runs, two intents and one
research report are accessible through three task entries. No scientific jobs
or model requests were submitted. Screenshot: `docs/task_sidebar_20261031.png`.

## Physics research notebook prototype (2026-10-31)

The saved bbbar one-loop study now opens as an explanatory notebook:
physical question → contribution diagrams → calculation method → independent
checks → finite result. `ResearchNotebook.tsx` renders the reading interface;
`bbbarResearch.ts` contains the authored, scope-specific explanation and evidence
references. `FeynmanDiagram.tsx` draws explicitly labelled representative SVG
topologies, not exported graph IDs or the full generated diagram set. New studies
without this authored note retain their existing experiment view.

Result coefficients and check statuses still come from the experiment API.
The prose is a Codex-authored account of the recorded calculation, not a new live
model invocation. Physics conventions and the remaining EW Born-orthogonal,
additional-point and positive-epsilon validation scope are explicit. Final human
scientific acceptance is not inferred from completed jobs. The original source files,
iteration archive, workflow views, and raw evidence remain available.

The evidence inspector is hidden while reading. Contextual buttons open the
registered source report and can be closed without leaving the note. The service
now allows registered reports under `runs/`, alongside `experiments/` and `jobs/`;
JSON evidence can be read up to 1 MiB so the actual 21-phase v4 report is complete.
Other file limits and confinement to this workspace remain in force.

Validation: TypeScript/Vite build passed; 5 task-history tests, 2 evidence-link
checks and 2 server artifact tests passed. The real browser verified topology
selection, Ward report navigation, UV disclosure, original finite coefficients,
and the full v4 report (21 phases, scientific_acceptance=false). No model request,
scientific submission, or approval was made. The web service alone was restarted
after checking existing runs had no pending actions. Screenshots are in
`docs/research_notebook_intro_20261031.png` and
`docs/research_notebook_contributions_20261031.png`.
