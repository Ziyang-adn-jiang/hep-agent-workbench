"""Fixed physics contract and real persistent human-gate boundaries; no model calls."""
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from hep_agent.bbbar_recipe import BBbarInput, compile_bbbar_run, recipe_profile, profile_contract
from hep_agent.schemas import TaskSpec
from hep_agent.workflow import Workflow


def test_fixed_point_aliases_canonicalize_and_unsupported_science_is_rejected(tmp_path):
    assert BBbarInput(mb_GeV="4.18", s_GeV2="6561.0").parameters() == BBbarInput().parameters()
    for changed in ({"s_GeV2": "6562"}, {"t_GeV2": "-925.428"}, {"mb_GeV": "4.2"},
                    {"mu_GeV": "81"}, {"target_digits": 30}, {"mass_scheme": "real"},
                    {"normalization": "colour_summed"}, {"unknown_override": True}):
        with pytest.raises(ValidationError):
            compile_bbbar_run(tmp_path, changed, run_id="rejected")
        assert not (tmp_path / "runs/rejected").exists()


def test_complete_recipe_dependencies_are_explicit_private_and_human_gated(tmp_path):
    built = compile_bbbar_run(tmp_path, {}, run_id="bbbar-contract")
    tasks = {t["task_id"]: TaskSpec.model_validate(t) for t in built["plan"]}
    assert built["spec"]["execution_mode"] == "research"
    assert built["spec"]["physics_definition_confirmed"] is False
    assert built["spec"]["max_concurrent_tasks"] == 1
    assert tasks["ward_review"].requires_review
    assert tasks["ward_review"].depends_on == ["ward_aa", "ward_neutral", "ward_photon_bb", "ward_z_bb", "uv_qcd", "uv_ew", "ward_lepton"]
    assert "ward_review" in tasks["combined"].depends_on
    assert tasks["selfenergy"].timeout_seconds == 900
    for task in tasks.values():
        assert task.cpu_ids == [100]
        assert not Path(task.output_dir).exists()
        assert "--input" in task.argv
        for dependency in task.depends_on:
            assert str(tmp_path / "runs/bbbar-contract" / dependency / "report.json") in task.argv
    raw = json.loads((tmp_path / "runs/bbbar-contract/input.json").read_text())
    assert raw["mb_GeV"] == "209/50"
    assert "execution_mode" not in raw
    assert tasks["ward_z_bb"].depends_on == ["ward_photon_bb"]
    assert len(tasks) == 14
    assert tasks["ward_lepton"].depends_on == []
    assert built["spec"]["profile_id"] == "bbbar_bfm_reference_v3"
    assert not any("Zbb" in item for item in built["spec"]["pending_capabilities"])
    with pytest.raises(FileExistsError):
        compile_bbbar_run(tmp_path, {}, run_id="bbbar-contract")


def test_research_starts_at_real_persistent_plan_gate_and_rejects_test_reviewer(tmp_path):
    built = compile_bbbar_run(tmp_path, {}, run_id="research-gate")
    graph = Workflow(tmp_path, runner=object())
    snapshot = graph.start(built["run_id"], built["spec"], built["plan"])
    assert snapshot["status"] == "AWAITING_PLAN_REVIEW"
    with pytest.raises(ValueError, match="Synthetic"):
        graph.resume(built["run_id"], {"approved": True, "reviewer": "test_harness"})
    restored = Workflow(tmp_path, runner=object()).status(built["run_id"])
    assert restored["status"] == "AWAITING_PLAN_REVIEW"
    assert restored["state"]["jobs"] == {}


def test_aa_gate_acceptance_is_explicitly_limited_to_integration_tests(tmp_path):
    with pytest.raises(ValueError, match="integration_test"):
        compile_bbbar_run(tmp_path, {}, aa_gate_acceptance=True)
    built = compile_bbbar_run(tmp_path, {}, run_id="aa-smoke", execution_mode="integration_test", aa_gate_acceptance=True)
    assert [t["task_id"] for t in built["plan"]] == ["ward_aa"]
    assert built["plan"][0]["requires_review"] is True
    assert "no full benchmark" in built["spec"]["scope"]
    assert built["spec"]["aa_gate_acceptance"] is True


def test_legacy_profile_keeps_its_original_plan_and_scientific_scope(tmp_path):
    built = compile_bbbar_run(tmp_path, {"profile_id": "bbbar_bfm_reference_v1"}, run_id="legacy-v1")
    tasks = {t["task_id"]: t for t in built["plan"]}
    assert len(tasks) == 10
    assert "ward_z_bb" not in tasks
    assert "uv_ew" not in tasks
    assert tasks["ward_review"]["depends_on"] == ["ward_aa", "ward_neutral", "ward_photon_bb"]
    assert built["spec"]["profile_id"] == "bbbar_bfm_reference_v1"
    assert any("Zbb" in item for item in built["spec"]["pending_capabilities"])
    assert recipe_profile("bbbar_bfm_reference_v1")["ward_adapter_registration"]["zbb_goldstone"] == "pending_not_executed"
    assert recipe_profile()["ward_adapter_registration"]["zbb_goldstone"] == "validated_on_shell"


def test_v2_keeps_validated_thirteen_task_plan_and_v3_only_adds_lepton(tmp_path):
    built = compile_bbbar_run(tmp_path, {"profile_id": "bbbar_bfm_reference_v2"}, run_id="legacy-v2")
    tasks = {t["task_id"]: t for t in built["plan"]}
    assert len(tasks) == 13 and "ward_lepton" not in tasks
    assert tasks["ward_review"]["depends_on"] == ["ward_aa", "ward_neutral", "ward_photon_bb", "ward_z_bb", "uv_qcd", "uv_ew"]
    v2, v3 = (profile_contract(p) for p in ("bbbar_bfm_reference_v2", "bbbar_bfm_reference_v3"))
    assert [stage for stage in v3["stages"] if stage != "ward_lepton"] == v2["stages"]
    for stage in v2["stages"]:
        if stage != "ward_review":
            assert v2["dependencies"][stage] == v3["dependencies"][stage]
    assert recipe_profile("bbbar_bfm_reference_v2")["ward_adapter_registration"]["lepton_neutral"] == "not_registered_in_this_version"
    assert recipe_profile()["ward_adapter_registration"]["lepton_neutral"] == "validated_off_shell"
