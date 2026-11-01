#!/usr/bin/env python3
"""Explicit live model/tool test; no scientific job submission or approval."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import time


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', required=True, type=Path)
    parser.add_argument('--run-id', required=True)
    args = parser.parse_args()
    from hep_agent.paths import Workspace, identifier
    workspace = Workspace(args.root)
    identifier(args.run_id)
    os.environ.update(workspace.environment())
    os.environ['TIKTOKEN_CACHE_DIR'] = str(workspace.directory('runtime/cache/tiktoken'))
    settings = {}
    for line in (workspace.root / 'config/model.env').read_text().splitlines():
        if line and not line.startswith('#'):
            name, value = line.split('=', 1)
            if name in {'HEP_MODEL', 'HEP_REASONING_EFFORT', 'OPENAI_BASE_URL', 'OPENAI_API_KEY'}:
                settings[name] = value
    os.environ.update(settings)
    stamp = datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')
    output = workspace.directory('experiments/live_research_' + stamp)
    note_name = 'live_model_' + stamp + '.md'
    record = {'scope': 'Live provider and Deep Agents tool integration only',
              'model': settings.get('HEP_MODEL'), 'reasoning_effort': settings.get('HEP_REASONING_EFFORT'),
              'api_mode': 'responses', 'run_id': args.run_id, 'passed': False,
              'scientific_jobs_submitted': False, 'human_approval_granted': False}
    started = time.monotonic()
    try:
        from hep_agent.research import build_research_agent, build_research_model
        from langchain_core.messages import HumanMessage, ToolMessage
        from langchain_core.callbacks import BaseCallbackHandler
        from hep_agent.workflow import Workflow
        workflow = Workflow(workspace.root)
        before = workflow.status(args.run_id)
        jobs_before = sorted(p.name for p in (workspace.root / 'jobs').iterdir())
        class Events(BaseCallbackHandler):
            def emit(self, name, **details):
                event = {'event': name, 'elapsed_seconds': round(time.monotonic() - started, 3), **details}
                with (output / 'events.jsonl').open('a') as handle:
                    handle.write(json.dumps(event) + '\n')
                print(json.dumps(event), flush=True)

            def on_chat_model_start(self, serialized, messages, **kwargs):
                self.emit('model_request', message_count=sum(len(x) for x in messages))

            def on_llm_end(self, response, **kwargs):
                self.emit('model_response')

            def on_tool_start(self, serialized, input_str, **kwargs):
                self.emit('tool_start', tool=serialized.get('name'))

            def on_tool_end(self, output, **kwargs):
                self.emit('tool_end')

            def on_llm_error(self, error, **kwargs):
                self.emit('model_error', error_type=type(error).__name__)

        model = build_research_model(timeout=150, max_retries=0, max_output_tokens=4096)
        record['request_budget'] = {'timeout_seconds': 150, 'max_retries': 0, 'max_output_tokens': 4096}
        agent = build_research_agent(workspace.root, model=model)
        prompt = (
            'This is an explicitly authorized live model/tool integration test, not a physics run. '
            f'First call inspect_calculation for run_id={args.run_id}. '
            'Then read at most 5000 characters from docs/web_ttbar_probe.md with read_artifact. '
            f'Use write_research_note to write {note_name}, in Chinese, with: the actual run status, '
            'the limited Born/single bare QCD vertex scope, which inputs are fixed by scripts, '
            'and what remains before a general two-loop agent exists. Cite actual project file paths. '
            'Do not claim human approval, do not start/retry/edit a calculation, and do not use subagents '
            'or unrelated tools. After the note is written, return a concise summary and its path.'
        )
        result = agent.invoke({'messages': [HumanMessage(content=prompt)]},
                              {'recursion_limit': 16, 'callbacks': [Events()]})
        messages = result['messages']
        tool_messages = [m for m in messages if isinstance(m, ToolMessage)]
        called = [m.name for m in tool_messages]
        usage = [m.usage_metadata for m in messages if getattr(m, 'usage_metadata', None)]
        content = messages[-1].content
        if isinstance(content, list):
            content = '\n'.join(x.get('text', '') for x in content if isinstance(x, dict) and x.get('type') in {'text', 'output_text'})
        summary = str(content).replace(settings['OPENAI_API_KEY'], '[REDACTED]')
        (output / 'model_summary.txt').write_text(summary)
        after = workflow.status(args.run_id)
        jobs_after = sorted(p.name for p in (workspace.root / 'jobs').iterdir())
        checks = {
            'actual_project_tools_called': {'inspect_calculation', 'read_artifact', 'write_research_note'} <= set(called),
            'project_tools_succeeded': all(getattr(m, 'status', 'success') == 'success' for m in tool_messages),
            'note_created': (workspace.root / 'research/notes' / note_name).is_file(),
            'workflow_unchanged': before == after,
            'jobs_unchanged': jobs_before == jobs_after,
        }
        record.update(checks=checks, passed=all(checks.values()), tool_calls=called, usage=usage,
                      note_path='research/notes/' + note_name, summary_path=str(output / 'model_summary.txt'))
    except Exception as exc:
        record['error'] = str(exc).replace(settings.get('OPENAI_API_KEY', '__NO_KEY__'), '[REDACTED]')[:2000]
        record['error_type'] = type(exc).__name__
    record['elapsed_seconds'] = round(time.monotonic() - started, 3)
    (output / 'report.json').write_text(json.dumps(record, ensure_ascii=False, indent=2))
    print(json.dumps(record, ensure_ascii=False))
    return 0 if record['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
