# HEP agent v0 work rules

Server write scope is exclusively `/mnt/WG1/ziyanghuang/agent_build`.
Outside files, original HEP packages, existing production and results are read-only.
Do not alter HOME or CODEX_HOME. Keep caches, temp files, virtual environment and
logs under this workspace. Execute scientific commands through the confined runner.

Keep physics definitions, normalization, epsilon depth, i0 and requested precision
explicit. Changing them is a scientific decision, not an automatic error recovery.
Never infer Ward/UV/IR acceptance from exit code 0 or fabricate a human decision.
Synthetic approvals are allowed only in explicitly labeled integration tests.
The user configured a live model API on 2026-10-30. Model invocation remains
explicit; configuration and a successful API probe do not establish an
autonomous scientific workflow. Do not claim a complete ttbar one-/two-loop
result from smoke probes. Keep credentials out of source, reports and prompts.

Reuse existing software through isolated adapters. Long jobs must expose stable
job IDs. A repeated submission must reconnect to the same job, not rerun it.
Keep large expressions and results as files; model and graph state hold references.

## Current experimental development mode

The user has now authorized a new five-hour loop on 2026-10-31, from 04:15
to 09:15 Asia/Shanghai. Follow `docs/GOAL_5H_20261031.md`: frontend v2 first,
then the complete declared BFM bbbar one-loop scope with counterterms,
separate Ward/UV/IR checks and a specified finite IR-subtracted remainder.
Read-only physics inventory may proceed alongside the frontend. The timebox
does not authorize silently narrowing physics or marking partial work complete.
The earlier three-hour schedule below is historical, not the current deadline.

The user authorized a roughly three-hour improvement loop on 2026-10-30,
ending at 07:24 Asia/Shanghai. Favor useful hypotheses, small implementations,
real experiments and evidence-based selection over additional defensive layers.
Choose routine reversible implementation details autonomously. Simplify repeated
checks and abstractions when they add no demonstrated value. Keep the explicit
server write boundary, honest scientific reporting and genuine human review.
Trial physics parameters and numerical strategies may be explored in clearly
labeled experiments; do not silently change the definition of a production result.
Record failed hypotheses as findings. Do not repeat unchanged tests to fill time.
