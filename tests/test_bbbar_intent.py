"""Offline tool-protocol and real compiler/gate tests; no model API or science run."""
import json
import os
from pathlib import Path
import socket

import pytest

from hep_agent.bbbar_recipe import PROFILE_ID, profile_contract
from hep_agent.intent_planner import PROFILES, capability_catalog, validate_proposal
from hep_agent.intent_service import IntentService
from hep_agent.runner import JobRunner
from hep_agent.web_service import Workbench
from hep_agent.workflow import Workflow


def proposal():
    cap = PROFILES[PROFILE_ID]
    return dict(schema_version=1, process=cap["process"], final_state=cap["final_state"],
        framework="background_field", model="SMbgfQCD_Anglerfish_Modified",
        requested_contribution=cap["requested_contribution"], loop_order=1,
        approximations=list(cap["fixed_approximations"]), parameters=dict(cap["default_parameters"]),
        profile_id=PROFILE_ID, scope="This model text is replaced by the validated capability scope",
        included_contributions=[], excluded_contributions=[], assumptions=[], human_checks=[],
        required_capabilities=[], missing_capabilities=[], unresolved_questions=[], executable=True,
        rationale="Offline scripted protocol fixture; no model reasoning or API call",
        task_plan=[dict(stage=s, label=s, purpose="Actual registered fixed-point adapter") for s in cap["stages"]])


def test_catalog_registers_bbbar_with_its_own_point_and_observable():
    catalog = capability_catalog()
    assert catalog["supported_processes"] == ["e- e+ -> t tbar", "e- e+ -> b bbar"]
    cap = catalog["profiles"][PROFILE_ID]
    assert len(cap["input_fields"]) == 11
    assert cap["default_parameters"]["s_GeV2"] == "6561"
    assert cap["default_parameters"]["mb_GeV"] == "209/50"
    assert cap["default_parameters"]["mu_GeV"] == "1"
    assert cap["stages"] == profile_contract(PROFILE_ID)["stages"]
    checked = validate_proposal(proposal())
    assert "fixed-colour ordered" in checked["scope"]
    assert "combined QCD/EW full helicity amplitude" in checked["excluded_contributions"]
    assert "ward_task_review" in checked["human_checks"]
    assert checked["assumptions"] == cap["fixed_assumptions"]


@pytest.mark.parametrize("field,value", [
    ("s_GeV2", "6562"), ("mu_GeV", "81"), ("mb_GeV", "172.69"),
    ("mass_scheme", "real"), ("normalization", "colour_summed"), ("target_digits", "15"),
])
def test_no_point_or_convention_is_silently_changed(field, value):
    data = proposal()
    data["parameters"][field] = value
    with pytest.raises(ValueError):
        validate_proposal(data)


def test_full_two_loop_request_does_not_become_bbbar_one_loop():
    data = proposal()
    data.update(requested_contribution="mixed_qcd_ew_two_loop_virtual", loop_order=2)
    with pytest.raises(ValueError, match="silently replaced"):
        validate_proposal(data)
    data.update(executable=False, missing_capabilities=["complete two-loop QCD/EW calculation"])
    checked = validate_proposal(data)
    assert checked["loop_order"] == 2 and not checked["executable"]


def test_offline_tools_to_actual_bbbar_plan_stop_at_human_review(tmp_path, monkeypatch):
    """Scripted local model exercises real SDK tools, service, compiler and graph."""
    from langchain_core.language_models.chat_models import BaseChatModel
    from langchain_core.messages import AIMessage, ToolMessage
    from langchain_core.outputs import ChatGeneration, ChatResult
    from hep_agent import intent_planner, research

    def forbidden(*args, **kwargs):
        raise AssertionError("This offline acceptance cannot call a network or submit scientific jobs")

    monkeypatch.setattr(socket, "create_connection", forbidden)
    monkeypatch.setattr(socket.socket, "connect", forbidden)
    monkeypatch.setattr(JobRunner, "submit", forbidden)
    monkeypatch.setattr(intent_planner, "private_settings", lambda root: {
        "HEP_MODEL": "offline-scripted-bbbar-protocol", "HEP_REASONING_EFFORT": "max",
        "OPENAI_API_KEY": "offline-placeholder-not-a-key"})
    calls, received_catalog, rejected = [], {}, {}

    class ScriptedModel(BaseChatModel):
        @property
        def _llm_type(self):
            return "offline-bbbar-capability-protocol"

        def bind_tools(self, tools, **kwargs):
            return self

        def get_num_tokens(self, text):
            return max(1, len(text) // 4)

        def _generate(self, messages, stop=None, run_manager=None, **kwargs):
            step = len(calls)
            calls.append(step)
            replies = [item for item in messages if isinstance(item, ToolMessage)]
            if step == 0:
                name, args = "describe_capabilities", {}
            elif step == 1:
                assert replies[-1].name == "describe_capabilities"
                received_catalog.update(json.loads(replies[-1].content))
                assert PROFILE_ID in received_catalog["profiles"]
                wrong = proposal()
                wrong["parameters"]["s_GeV2"] = "6562"
                name, args = "propose_calculation", {"proposal": wrong}
            elif step == 2:
                assert replies[-1].name == "propose_calculation"
                rejected.update(json.loads(replies[-1].content))
                assert rejected["accepted"] is False
                assert "s_GeV2" in rejected["error"]
                valid = proposal()
                valid["parameters"]["mb_GeV"] = "4.18"
                name, args = "propose_calculation", {"proposal": valid}
            else:
                raise AssertionError("No extra model call after accepted proposal")
            message = AIMessage(content="Offline scripted protocol only", tool_calls=[
                {"name": name, "args": args, "id": f"bbbar-offline-{step}", "type": "tool_call"}])
            return ChatResult(generations=[ChatGeneration(message=message)])

    monkeypatch.setattr(research, "build_research_model", lambda **kwargs: ScriptedModel())
    actual_root = os.environ.get("HEP_BBBAR_INTENT_ACCEPTANCE_ROOT")
    root = Path(actual_root) if actual_root else tmp_path
    workbench = Workbench(root)
    service = IntentService(workbench)
    # Never queue this offline fixture for the existing online planner thread.
    service.records = tmp_path / "isolated_offline_intents"
    service.records.mkdir()
    created = service.create("OFFLINE SCRIPTED INTEGRATION TEST: explicitly use the original bbbar fixed point and registered ordered-interference chain", "integration_test")
    service._process(service._next())
    ready = service.detail(created["intent_id"])
    assert ready["status"] == "READY"
    assert calls == [0, 1, 2]
    assert ready["proposal"]["parameters"]["mb_GeV"] == "209/50"
    assert "proposal_rejected" in [event["type"] for event in ready["events"]]
    assert ready["run_id"] is None
    submitted = service.submit(created["intent_id"])
    run = submitted["run"]
    assert run["status"] == "AWAITING_PLAN_REVIEW"
    assert run["execution_mode"] == "integration_test"
    assert run["snapshot"]["jobs"] == {}
    assert [task["task_id"] for task in run["tasks"]] == PROFILES[PROFILE_ID]["stages"]
    assert len(run["tasks"]) == 14
    snapshot = Workflow(root).status(run["run_id"])
    assert snapshot["state"].get("plan_review", {}) == {}
    assert snapshot["state"]["task_reviews"] == {}
    assert snapshot["state"]["spec"]["profile_id"] == PROFILE_ID
    actual_input = json.loads((root / "runs" / run["run_id"] / "input.json").read_text())
    assert actual_input["s_GeV2"] == "6561" and actual_input["mb_GeV"] == "209/50"
    assert actual_input["normalization"] == "spin_averaged_fixed_colour_ordered_interference"
    for task in snapshot["state"]["plan"]:
        assert task["argv"][1].endswith("scripts/bbbar_recipe_stage.py")
        assert not Path(task["output_dir"]).exists()
        if actual_root:
            assert Path(task["argv"][1]).is_file()
    again = service.submit(created["intent_id"])
    assert again["run_id"] == run["run_id"]
    assert again["run"]["review"]["interrupt_id"] == run["review"]["interrupt_id"]
    assert Workflow(root).status(run["run_id"])["state"] == snapshot["state"]
    (tmp_path / "bbbar_intent_acceptance.json").write_text(json.dumps({
        "passed": True, "scope": "Offline scripted DeepAgents protocol -> actual registered bbbar compiler -> persistent plan review only",
        "model_api_called": False, "model_reasoning_quality_tested": False, "scientific_jobs_submitted": False,
        "run_id": run["run_id"], "profile_id": PROFILE_ID, "status": run["status"],
        "execution_mode": run["execution_mode"], "actual_server_root": bool(actual_root),
        "tool_sequence": ["describe_capabilities", "propose_calculation(rejected wrong point)", "propose_calculation(accepted)"],
        "tasks": len(run["tasks"]), "human_approval_supplied": False,
        "original_review_gate_preserved_on_repeat_submit": True,
    }, indent=2) + "\n")
