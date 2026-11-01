from dataclasses import replace
from pathlib import Path

import pytest

from hep_agent.native_abiss import (
    numerical_dimensions, prepare_native_attempt, status_native_stage,
    submit_native_stage, team_gz_spec, require_archive_compatibility,
)


@pytest.fixture
def native_source(tmp_path):
    source=tmp_path/"team"
    (source/"input").mkdir(parents=True)
    for name in ("kinematics.m","integral_families.m","equivalence_classes.m"):
        (source/"input"/name).write_text("{}\n")
    raw=source/"interferences/dim4/no_dimrem/Contribution_101_2.m"
    raw.parent.mkdir(parents=True)
    raw.write_text("raw_original\n")
    package=source/"Abiss.m"
    package.write_text("(* read-only package fixture *)\n")
    return team_gz_spec(source_project=source,abiss_path=str(package))


def test_raw_snapshot_is_immutable_across_prepare_and_retry(tmp_path,native_source):
    root=tmp_path/"workspace"
    first=prepare_native_attempt(root,"gZ","001",native_source)
    source=Path(first["raw_source"])
    source.write_text("source_later_changed\n")
    repeat=prepare_native_attempt(root,"gZ","001",native_source)
    assert Path(repeat["raw_snapshot"]).read_text()=="raw_original\n"
    second=prepare_native_attempt(root,"gZ","002",native_source)
    assert Path(second["raw_snapshot"]).read_text()=="source_later_changed\n"
    assert Path(first["raw_snapshot"]).read_text()=="raw_original\n"
    with pytest.raises(ValueError,match="different physics"):
        prepare_native_attempt(root,"gZ","001",replace(native_source,zero_mass_wl="{}"))


def test_dimrem_submits_raw_not_dim4_output_and_reconnects(tmp_path,native_source,monkeypatch):
    root=tmp_path/"workspace"
    manifest=prepare_native_attempt(root,"gZ","001",native_source)
    calls=[]
    class Runner:
        def __init__(self,root): pass
        def submit(self,*args):
            calls.append(args)
            return {"state":"RUNNING","worker_pid":91}
    monkeypatch.setattr("hep_agent.native_abiss.JobRunner",Runner)
    one=submit_native_stage(root,"gZ","001","dimrem")
    two=submit_native_stage(root,"gZ","001","dimrem")
    assert one["job_id"]==two["job_id"] and calls[0]==calls[1]
    assert calls[0][-1]==[100]
    import json
    config=json.loads((Path(one["directory"])/"config.json").read_text())
    assert config["stage_inputs"]["raw_path"]==manifest["raw_snapshot"]
    with pytest.raises(ValueError,match="different inputs"):
        submit_native_stage(root,"gZ","001","dimrem",{"raw_path":"changed.m"})


def test_zero_dim8_is_not_a_numerical_job():
    report={"passed":True,"channels":[{"dimension":4,"exact_zero":False},
        {"dimension":6,"exact_zero":False},{"dimension":8,"exact_zero":True}]}
    assert numerical_dimensions(report)==[4,6]
    with pytest.raises(ValueError,match="passed"):
        numerical_dimensions({**report,"passed":False})


def test_coefficient_stage_requires_explicit_ordered_basis(tmp_path,native_source):
    root=tmp_path/"workspace"
    prepare_native_attempt(root,"gZ","001",native_source)
    with pytest.raises(ValueError,match="ordered basis"):
        submit_native_stage(root,"gZ","001","coefficients")
    assert status_native_stage(root,"gZ","001","coefficients")["state"]=="prepared"


def test_native_success_does_not_hide_symbolic_mu_normalization_difference():
    report={"passed":True,"archive_compatible":False,
            "archive_comparisons":[{"dimension":6,"candidate_relation":"current_D6 = mu^2 * archived_D6",
                                     "candidate_exact_symbolic_match_for_positive_mu":True,"conversion_applied":False}]}
    with pytest.raises(ValueError,match="historical channel convention"):
        require_archive_compatibility(report)
    require_archive_compatibility({"archive_compatible":True})


def test_historical_coefficient_consumer_is_rejected_before_execution(tmp_path,native_source):
    import json
    root=tmp_path/"workspace"
    manifest=prepare_native_attempt(root,"gZ","001",native_source)
    folder=Path(manifest["directory"])
    for stage in ("route","dimrem"):
        (folder/stage).mkdir()
    dimrem=folder/"dimrem/native_report.json"
    dimrem.write_text(json.dumps({"passed":True,"archive_compatible":False}))
    (folder/"route/native_report.json").write_text(json.dumps({"passed":True,"dimrem_report_path":str(dimrem)}))
    with pytest.raises(ValueError,match="historical channel convention"):
        submit_native_stage(root,"gZ","001","coefficients",{
            "ordered_masters_path":"Masters.m","reduction_rule_paths":[],
            "basis_kind":"integral_evaluation_basis","consumer_convention":"archived_team"})
    assert not (root/"jobs/native-gZ-001-coefficients/spec.json").exists()


def test_passed_math_report_after_kernel_crash_is_not_published(tmp_path,native_source,monkeypatch):
    import json
    root=tmp_path/"workspace"
    manifest=prepare_native_attempt(root,"gZ","001",native_source)
    folder=Path(manifest["directory"])/"coefficients"
    folder.mkdir()
    (folder/"native_report.json").write_text(json.dumps({"passed":True}))
    class Runner:
        def __init__(self,root): pass
        def status(self,job_id): return {"state":"FAILED","exit_code":-11}
    monkeypatch.setattr("hep_agent.native_abiss.JobRunner",Runner)
    status=status_native_stage(root,"gZ","001","coefficients")
    assert status["passed"] is False
    assert status["coefficient_bindings"]==[]
