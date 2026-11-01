"""Physics-scope checks for model proposals; no live model is called."""
import json

import pytest

from hep_agent.intent_planner import PROFILES, model_status, validate_proposal


def proposal(profile="ttbar_born_v1"):
    cap = PROFILES[profile]
    return dict(schema_version=1, process="e- e+ -> t tbar", final_state=["t", "tbar"],
        framework="background_field", model="SMbgfQCD_Anglerfish_Modified",
        requested_contribution=cap["requested_contribution"], loop_order=cap["loop_order"],
        approximations=["massless_electron", "stable_on_shell_top", "zero_Z_width"],
        parameters=dict(sqrt_s_GeV="500", cos_theta="1/3", mt_GeV="172.69", target_digits=15),
        profile_id=profile, scope="model-proposed scope", included_contributions=[],
        excluded_contributions=[], assumptions=[], human_checks=[], required_capabilities=[],
        missing_capabilities=[], unresolved_questions=[], executable=True, rationale="offline fixture",
        task_plan=[dict(stage=s, label=s, purpose="offline fixture") for s in cap["stages"]])


def test_full_two_loop_cannot_be_executed_as_single_vertex():
    value = proposal("ttbar_single_vertex_v1")
    value.update(requested_contribution="mixed_qcd_ew_two_loop_virtual", loop_order=2)
    with pytest.raises(ValueError, match="silently replaced"):
        validate_proposal(value)
    value.update(executable=False, missing_capabilities=["complete BFM two-loop contributions"])
    checked = validate_proposal(value)
    assert checked["loop_order"] == 2 and not checked["executable"]


@pytest.mark.parametrize("changes", [
    {"final_state": ["b", "bbar"]}, {"model": "other_model"},
    {"parameters": {"sqrt_s_GeV": "500"}},
    {"approximations": ["finite_width_top"]},
    {"task_plan": []}, {"unresolved_questions": ["renormalization scheme?"]},
])
def test_unimplemented_physics_or_missing_inputs_cannot_execute(changes):
    value = proposal()
    value.update(changes)
    with pytest.raises(ValueError):
        validate_proposal(value)


def test_scope_and_checks_come_from_actual_execution_capability():
    value = proposal("ttbar_single_vertex_v1")
    value.update(scope="complete two-loop result", included_contributions=["full BFM Ward"], human_checks=[])
    actual = validate_proposal(value)
    assert "not a complete" in actual["scope"]
    assert "complete BFM Ward identity" in actual["excluded_contributions"]
    assert "ward_task_review" in actual["human_checks"]


def test_model_status_never_returns_credentials_or_endpoint(tmp_path):
    (tmp_path / "config").mkdir()
    (tmp_path / "config/model.env").write_text("HEP_MODEL=gpt-6-astra\nHEP_REASONING_EFFORT=max\nOPENAI_API_KEY=offline-secret\nOPENAI_BASE_URL=https://offline.invalid/v1\n")
    result = model_status(tmp_path)
    assert result["configured"] and result["model"] == "gpt-6-astra"
    assert "offline-secret" not in json.dumps(result) and "offline.invalid" not in json.dumps(result)


def test_deepagent_repairs_rejected_type_and_stops_at_accepted_proposal(tmp_path, monkeypatch):
    """Real SDK tool loop with scripted offline messages, not live reasoning."""
    import socket
    from langchain_core.language_models.chat_models import BaseChatModel
    from langchain_core.messages import AIMessage, ToolMessage
    from langchain_core.outputs import ChatGeneration, ChatResult
    from hep_agent import intent_planner, research

    def forbid_network(*args, **kwargs):
        raise AssertionError("Offline proposal correction must not access a network")

    monkeypatch.setattr(socket, "create_connection", forbid_network)
    monkeypatch.setattr(socket.socket, "connect", forbid_network)
    monkeypatch.setattr(intent_planner, "private_settings", lambda root: {
        "HEP_MODEL": "offline-scripted-protocol", "HEP_REASONING_EFFORT": "max",
        "OPENAI_API_KEY": "offline-placeholder"})
    calls, events = [], []
    feedback = {}

    class ScriptedProposalModel(BaseChatModel):
        @property
        def _llm_type(self):
            return "offline-proposal-correction-fixture"

        def bind_tools(self, tools, **kwargs):
            return self

        def get_num_tokens(self, text):
            return max(1, len(text) // 4)

        def _generate(self, messages, stop=None, run_manager=None, **kwargs):
            stage = len(calls)
            calls.append(stage)
            replies = [message for message in messages if isinstance(message, ToolMessage)]
            if stage == 0:
                name, args = "describe_capabilities", {}
            elif stage == 1:
                assert replies[-1].name == "describe_capabilities"
                wrong = proposal()
                wrong["parameters"]["target_digits"] = "15"
                name, args = "propose_calculation", {"proposal": wrong}
            elif stage == 2:
                assert replies[-1].name == "propose_calculation"
                feedback.update(json.loads(replies[-1].content))
                assert feedback["accepted"] is False
                assert "target_digits" in feedback["error"]
                name, args = "propose_calculation", {"proposal": proposal()}
            else:
                raise AssertionError("Accepted proposal must not trigger an extra model summary call")
            return ChatResult(generations=[ChatGeneration(message=AIMessage(
                content="Offline scripted tool protocol only",
                tool_calls=[{"name": name, "args": args, "id": f"fixture-{stage}", "type": "tool_call"}]))])

    monkeypatch.setattr(research, "build_research_model", lambda **kwargs: ScriptedProposalModel())
    result = intent_planner.plan_intent(tmp_path, "Offline Born planning fixture; no science approval",
                                       lambda kind, message, details=None: events.append({"type": kind, "details": details}))
    assert calls == [0, 1, 2]
    assert result["parameters"]["target_digits"] == 15
    assert result["executable"] is True and result["profile_id"] == "ttbar_born_v1"
    assert "proposal_rejected" in [event["type"] for event in events]
    assert events[-1]["type"] == "planning_completed"
    assert events[-1]["details"]["model_calls"] == 3
    assert not (tmp_path / "runs").exists() and not (tmp_path / "jobs").exists()
