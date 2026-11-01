# Workspace v2 design reference

The user requested JanusX as the frontend reference. This workbench uses an independent React implementation over its existing HEP API; it does not import or run the JanusX backend, Electron application, terminal engines, or agent orchestration.

Reference inspected on 2026-10-31:

- [JanusX repository](https://github.com/TreeX-xx/JanusX), main revision `4f1ed94250abd57ceb766f2616f2381fb069a4f2`.
- [README overview screenshot](https://raw.githubusercontent.com/TreeX-xx/JanusX/v0.9.3/wiki/assets/readme/janus-overview.png).
- [Blueprint workspace screenshot](https://raw.githubusercontent.com/TreeX-xx/JanusX/v0.9.3/wiki/assets/readme/features/feature-blueprint-workbench.png).
- `src/renderer/src/components/Sidebar.module.css`, `TerminalArea.module.css`, and `styles/themes.generated.css` in that repository.

The observed light reference uses paper-coloured continuous surfaces, dark ink, a restrained vermilion accent, small tabs, thin pane boundaries, a compact project tree and bottom drawers. Its source defines the planche theme around paper `#EFE4C5`, ink `#1C343B` and accent `#D43D2A`; default chrome is about 40 px and tree rows about 32–36 px. This workbench adapts those visual principles with its own tokens and markup.

Implemented interactions:

- Request/run history, text filtering and persistent open tabs.
- Collapsible sidebar and evidence pane; pointer/keyboard resizing of sidebar, evidence pane and activity drawer.
- A document-like physics request editor, flat PhysicsSpec sections and numerical tables.
- A bottom drawer for the actual public events or the selected job's bounded stdout/stderr.
- Existing plan, Ward and final-review actions; real server state remains authoritative.

Only layout preferences and selected/open IDs are stored in the browser. Tabs are views of real requests and runs, not independent AI agents. No simulated terminal, agent count or scientific results are added.

JanusX is [MIT licensed](https://github.com/TreeX-xx/JanusX/blob/main/LICENSE), copyright 2026 TREE_X_X. The reference images and source were inspected as design references and are not redistributed in this web bundle. No JanusX source code was copied into the implementation.
