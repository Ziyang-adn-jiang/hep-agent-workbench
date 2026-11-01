"""Compile real source snapshots and plan gates; no claimed science execution."""
import json
from pathlib import Path

from hep_agent.bbbar_recipe import compile_bbbar_run, V4_PROFILE_ID
from hep_agent.workflow import Workflow


def test_v4_freezes_owned_code_and_places_full_helicities_after_real_ward_and_combined(tmp_path):
    built = compile_bbbar_run(tmp_path, {"profile_id": V4_PROFILE_ID}, run_id="v4-contract")
    run = tmp_path / "runs/v4-contract"
    tasks = {row["task_id"]: row for row in built["plan"]}
    assert len(tasks) == 15
    assert tasks["ward_review"]["requires_review"] is True
    assert "ward_review" in tasks["combined"]["depends_on"]
    task = tasks["fresh_helicity"]
    assert task["depends_on"] == ["combined", "baseline", "uv_qcd", "ward_neutral"]
    assert task["resume_from_arg"] == "--resume-from"
    assert task["timeout_seconds"] == 1800
    assert task["argv"][1] == str(run / "code/scripts/bbbar_fresh_helicity.py")
    for row in tasks.values():
        assert row["env"]["HEP_CODE_ROOT"] == str(run / "code")
        assert row["env"]["PYTHONPATH"] == str(run / "code/src")
        assert Path(row["argv"][1]).is_file()
    manifest = json.loads((run / "code/source_manifest.json").read_text())
    assert manifest["copied_bytes"] < 5_000_000
    assert not (run / "code/vendor").exists()
    assert not (run / "code/experiments").exists()
    assert (run / "code/fixtures/bbbar_ew_scalar/numeric.wls").is_file()
    assert "full finite helicities" in built["title"]
    assert built["parameters"]["gamma5"] == "Kreimer"
    assert "Dimension->D" in built["spec"]["conventions"]["native_gamma5"]
    assert "reference" in built["spec"]["conventions"]["reference_gamma5"]
    assert "no spin average" in built["spec"]["conventions"]["native_helicity_observable"]
    assert "input.normalization" in built["spec"]["conventions"]["reference_observable"]
    assert "initial 1/4" in built["spec"]["conventions"]["reference_observable"]
    assert built["spec"]["conventions"]["gamma5"].startswith("route_dependent")
    assert "not a proof of equivalence" in built["spec"]["conventions"]["gamma5_scope"]
    assert "MatrixTrace" in built["spec"]["conventions"]["electron_mass_policy"]["formcalc_helicity"]
    assert (run / "code/fixtures/common/eeff_inputs.wl").is_file()
    workflow = Workflow(tmp_path, runner=object())
    snapshot = workflow.start(built["run_id"], built["spec"], built["plan"])
    assert snapshot["status"] == "AWAITING_PLAN_REVIEW"
    assert snapshot["state"]["jobs"] == {}
    assert snapshot["state"].get("reviews", []) == []


def test_v3_remains_default_without_changing_old_plan_or_sources(tmp_path):
    built = compile_bbbar_run(tmp_path, {}, run_id="v3-still-default")
    assert built["spec"]["profile_id"] == "bbbar_bfm_reference_v3"
    assert len(built["plan"]) == 14
    assert all(row["env"] == {} for row in built["plan"])
    assert not (tmp_path / "runs/v3-still-default/code").exists()
