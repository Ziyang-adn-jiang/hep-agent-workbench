import json
from fractions import Fraction

import pytest
from pydantic import ValidationError

from hep_agent.compiler import CalculationInput, compile_run, exact_number, profile
from hep_agent.schemas import ProcessSpec, TaskSpec


def test_exact_input_is_consumed_by_fixed_scientific_plan(tmp_path):
    result = compile_run(tmp_path, {"sqrt_s_GeV": "500", "mt_GeV": "172.69", "cos_theta": "1/3"}, run_id="parameters")
    assert json.loads((tmp_path / "runs/parameters/input.json").read_text()) == {
        "sqrt_s_GeV": "500", "mt_GeV": "172.69", "cos_theta": "1/3", "target_digits": 15}
    assert exact_number("1/3") == Fraction(1, 3)
    assert ProcessSpec.model_validate(result["spec"]).execution_mode == "research"
    assert result["spec"]["max_concurrent_tasks"] == 1
    tasks = {task["task_id"]: TaskSpec.model_validate(task) for task in result["plan"]}
    assert list(tasks) == ["born", "vertex", "ward", "boundary", "transport", "assembly"]
    assert tasks["ward"].requires_review
    assert tasks["assembly"].depends_on == ["transport", "vertex", "born"]
    assert tasks["transport"].resume_from_arg == "--resume-from"
    for task in tasks.values():
        assert task.cpu_ids == [100]
        assert task.argv[task.argv.index("--input") + 1] == str(tmp_path / "runs/parameters/input.json")
        assert not (tmp_path / "runs/parameters" / task.task_id).exists()
    with pytest.raises(FileExistsError):
        compile_run(tmp_path, {}, run_id="parameters")


@pytest.mark.parametrize("bad", [{"sqrt_s_GeV": "1;Quit[]"}, {"sqrt_s_GeV": 500},
    {"mt_GeV": "0"}, {"cos_theta": "1/0"}, {"cos_theta": "2"}, {"sqrt_s_GeV": "300"},
    {"sqrt_s_GeV": "2000"}, {"target_digits": 30}, {"arbitrary_argv": ["rm"]}])
def test_unsupported_input_is_rejected(bad):
    with pytest.raises(ValidationError):
        CalculationInput.model_validate(bad)


def test_profile_exact_defaults_and_integration_mode_are_explicit(tmp_path):
    assert profile()["defaults"]["cos_theta"] == "1/3"
    assert profile()["defaults"]["mt_GeV"] == "172.69"
    built = compile_run(tmp_path, {}, execution_mode="integration_test")
    assert built["spec"]["execution_mode"] == "integration_test"
    assert "execution_mode" not in json.loads((tmp_path / "runs" / built["run_id"] / "input.json").read_text())


def test_born_profile_compiles_only_born_and_keeps_profile_out_of_physics_input(tmp_path):
    built = compile_run(tmp_path, {"profile_id": "ttbar_born_v1"})
    assert [task["task_id"] for task in built["plan"]] == ["born"]
    assert built["spec"]["profile_id"] == "ttbar_born_v1"
    assert built["spec"]["contribution"] == "gamma/Z Born"
    assert "no loop corrections" in built["spec"]["scope"]
    assert "profile_id" not in built["parameters"]
    assert {p["profile_id"] for p in profile()["profiles"]} == {"ttbar_born_v1", "ttbar_single_vertex_v1"}
