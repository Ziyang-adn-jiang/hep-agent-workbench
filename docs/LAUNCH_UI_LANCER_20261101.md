# Task launch UI · 2026-11-01

The launch page now pairs a physics-request composer with an event-linked task tree. This is a frontend change; the intent endpoints, planner, scientific executor and human-review gates are unchanged.

## Interaction

- New task: edit the request or fill a bbbar fixed-point / ttbar single-vertex example. Start planning uses the existing explicit request submission.
- Task tree: inspect the request, planner, capability lookup, PhysicsSpec and plan-review nodes. These are planner/tool stages, not newly spawned agents. The downstream software row is a possible execution outline; the reviewed plan determines the actual tasks.
- Public events: new events send a colored light trail to their corresponding nodes. Active borders reflect running states. Opening history establishes a baseline rather than replaying old execution. The current retry attempt has its own state; old events remain accessible in the original evidence panel.
- Preview launch animation: local demonstration events only. It supports pause/resume, replay and return to the preserved draft. It makes no network requests or scientific submissions.
- Model errors and interruptions stop running borders. A submitted plan is shown as needing human review, never as approved.
- Reduced-motion preference is respected. Destroying a board cancels its flights and listeners. Idle boards run no animation frame loop. Pausing live animation does not pause backend work.

## Reference and license

Reference: https://github.com/raylee-ai/lancer/tree/main/packages/light-ui
Pinned source: 4dd8fe7134cd663a85f9a815ad90bb2685760da9.
The extracted light layer, SVG renderer, geometry and running-border CSS are reused under MIT, with LICENSE and NOTICE in web/src/vendor/lancer-light-ui. The distributed notice is also available at /licenses/lancer-light-ui.txt. The application layout, request composer, event mapping and physics labels are implemented for Loop. No Lancer backend, model gateway, artwork or multi-agent scheduler was imported.

## Verification

- TypeScript and production Vite build pass (existing large-bundle advisory remains).
- 18 frontend tests pass: 6 launch-state tests plus 12 existing task-history and research-evidence tests. The launch tests cover history baselines, event deduplication, retry isolation, provider failures, missing capabilities, and pending human review.
- Browser checks: preview motion, pause/resume/replay, draft preservation, example input, node explanation, raw evidence panel, existing failed request, existing submitted request, light/dark themes and 390px layout without horizontal overflow.
- No live model request, new scientific run, approval or retry is submitted during these UI checks.

Implementation: web/src/TaskLaunch.tsx, launchEvents.ts, launch.css, IntentWorkspace.tsx and App.tsx. Existing scientific research notebook and result evidence remain intact.
