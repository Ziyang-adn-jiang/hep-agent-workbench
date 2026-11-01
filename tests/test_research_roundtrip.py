"""Offline scripted SDK/tool protocol test; no model reasoning or physics claim."""

import json
import socket
import sys

import pytest

from hep_agent.research import build_research_agent, configuration_status
from hep_agent.workflow import Workflow


@pytest.mark.skipif(sys.platform != "linux", reason="Actual server workflow integration")
def test_offline_scripted_deepagent_tool_roundtrip_preserves_human_gate(tmp_path, monkeypatch):
    pytest.importorskip("deepagents")
    from langchain_core.language_models.chat_models import BaseChatModel
    from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
    from langchain_core.outputs import ChatGeneration, ChatResult

    monkeypatch.delenv("HEP_MODEL", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setenv("LANGSMITH_TRACING", "false")
    monkeypatch.setenv("LANGCHAIN_TRACING_V2", "false")

    def forbid_network(*args, **kwargs):
        raise AssertionError("The offline scripted roundtrip must not access a network")

    monkeypatch.setattr(socket, "create_connection", forbid_network)
    monkeypatch.setattr(socket.socket, "connect", forbid_network)

    run_id = "offline_research_roundtrip"
    workflow = Workflow(tmp_path)
    before = workflow.start(run_id, {
        "execution_mode": "integration_test",
        "scope": "Offline scripted tool protocol only; no live model or physics validation",
    }, [{
        "task_id": "awaiting_human",
        "argv": [sys.executable, "-c", "raise AssertionError('Human gate must prevent execution')"],
        "cwd": str(tmp_path), "report_path": str(tmp_path / "never_created.json"),
    }])
    assert before["status"] == "AWAITING_PLAN_REVIEW"
    assert before["state"]["jobs"] == {}
    jobs_before = sorted(path.name for path in (tmp_path / "jobs").iterdir())
    fragment = "ACTUAL_LOCAL_ARTIFACT_FRAGMENT"
    prefix = "This prefix is outside the requested read window.\n"
    artifact = tmp_path / "roundtrip_artifact.txt"
    artifact.write_text(prefix + fragment + "\nUNREQUESTED_SUFFIX")
    observed = {}
    model_calls = []
    bound_names = set()

    class ScriptedOfflineModel(BaseChatModel):
        """Four deterministic protocol responses; not a mock physics/model result."""

        @property
        def _llm_type(self):
            return "offline_scripted_protocol_fixture"

        def bind_tools(self, tools, **kwargs):
            for tool in tools:
                bound_names.add(tool.name if hasattr(tool, "name") else tool.get("name"))
            return self

        def get_num_tokens(self, text):
            # Keep SDK context budgeting local; no tokenizer/model downloads.
            return max(1, len(text) // 4)

        def _generate(self, messages, stop=None, run_manager=None, **kwargs):
            replies = [message for message in messages if isinstance(message, ToolMessage)]
            stage = len(replies)
            model_calls.append(stage)
            if stage == 0:
                name, args = "inspect_calculation", {"run_id": run_id}
            elif stage == 1:
                assert replies[-1].name == "inspect_calculation"
                observed["inspection"] = json.loads(replies[-1].content)
                assert observed["inspection"]["status"] == "AWAITING_PLAN_REVIEW"
                assert observed["inspection"]["tasks"][0]["process_state"] == "NOT_SUBMITTED"
                name, args = "read_artifact", {"path": artifact.name, "offset": len(prefix), "limit": len(fragment)}
            elif stage == 2:
                assert replies[-1].name == "read_artifact"
                observed["fragment"] = replies[-1].content
                assert observed["fragment"] == fragment
                observed["note"] = ("Offline scripted protocol test; no live model reasoning.\n"
                                    f"status={observed['inspection']['status']}\n"
                                    f"fragment={observed['fragment']}\n")
                name, args = "write_research_note", {"name": "offline_roundtrip.md", "text": observed["note"]}
            elif stage == 3:
                assert replies[-1].name == "write_research_note"
                assert replies[-1].content == "research/notes/offline_roundtrip.md"
                return ChatResult(generations=[ChatGeneration(message=AIMessage(
                    content="OFFLINE_SCRIPTED_ROUNDTRIP_COMPLETE; no live model or physics claim"))])
            else:
                raise AssertionError(f"Unexpected extra model call at stage {stage}")
            return ChatResult(generations=[ChatGeneration(message=AIMessage(
                content="Offline scripted tool request",
                tool_calls=[{"name": name, "args": args, "id": f"offline_{stage}", "type": "tool_call"}]))])

    assert configuration_status()["configured"] is False
    agent = build_research_agent(tmp_path, model=ScriptedOfflineModel())
    result = agent.invoke({"messages": [HumanMessage(content="Run the offline scripted protocol fixture.")]},
                          {"recursion_limit": 30})
    assert model_calls == [0, 1, 2, 3]
    assert {"inspect_calculation", "read_artifact", "write_research_note"} <= bound_names
    replies = [message for message in result["messages"] if isinstance(message, ToolMessage)]
    assert [message.name for message in replies] == ["inspect_calculation", "read_artifact", "write_research_note"]
    assert all(getattr(message, "status", "success") == "success" for message in replies)
    assert result["messages"][-1].content.startswith("OFFLINE_SCRIPTED_ROUNDTRIP_COMPLETE")
    assert (tmp_path / "research/notes/offline_roundtrip.md").read_text() == observed["note"]
    assert artifact.read_text() == prefix + fragment + "\nUNREQUESTED_SUFFIX"
    assert workflow.status(run_id) == before
    assert sorted(path.name for path in (tmp_path / "jobs").iterdir()) == jobs_before
    assert not (tmp_path / "never_created.json").exists()
    assert configuration_status()["configured"] is False
    (tmp_path / "offline_roundtrip_evidence.json").write_text(json.dumps({
        "offline_scripted_protocol_only": True, "live_model_invoked": False,
        "model_response_count": len(model_calls), "tools": [message.name for message in replies],
        "observed_status": observed["inspection"]["status"], "human_gate_unchanged": True,
        "jobs_unchanged": True, "bounded_fragment": observed["fragment"],
        "note_path": "research/notes/offline_roundtrip.md",
    }, indent=2))


@pytest.mark.parametrize("effort", [None, "max"])
def test_configured_model_builds_responses_tool_payload_offline(monkeypatch, effort):
    """Check the real SDK payload; no credentials file or model request is used."""
    from langchain_core.messages import HumanMessage
    from hep_agent.research import build_research_model

    monkeypatch.setenv("HEP_MODEL", "gpt-6-astra")
    monkeypatch.setenv("OPENAI_API_KEY", "offline-placeholder")
    monkeypatch.setenv("OPENAI_BASE_URL", "http://127.0.0.1:1/v1")
    if effort is None:
        monkeypatch.delenv("HEP_REASONING_EFFORT", raising=False)
    else:
        monkeypatch.setenv("HEP_REASONING_EFFORT", effort)

    def forbid_network(*args, **kwargs):
        raise AssertionError("Offline payload construction must not access a network")

    monkeypatch.setattr(socket, "create_connection", forbid_network)
    monkeypatch.setattr(socket.socket, "connect", forbid_network)
    model = build_research_model()
    bound = model.bind_tools([{
        "type": "function", "function": {"name": "inspect_fixture", "description": "Offline schema fixture",
        "parameters": {"type": "object", "properties": {"run_id": {"type": "string"}}, "required": ["run_id"]}}}])
    payload = model._get_request_payload([HumanMessage(content="Prepare an offline inspection payload")], **bound.kwargs)
    assert model.use_responses_api is True
    assert "input" in payload and "messages" not in payload
    assert payload.get("reasoning") == ({"effort": effort} if effort else None)
    assert "reasoning_effort" not in payload
    assert payload["tools"][0]["type"] == "function"
    assert payload["tools"][0]["name"] == "inspect_fixture"
    assert payload["tools"][0]["parameters"]["required"] == ["run_id"]
    status = configuration_status()
    assert status["api_mode"] == "responses" and status["reasoning_effort"] == effort
    assert status["live_model_invoked"] is False
    assert "offline-placeholder" not in json.dumps(status)
