"""Read-only contract against the actual accepted v2 run, not mock physics data."""
import json
from pathlib import Path

import pytest

from hep_agent.web_service import Workbench
from hep_agent.workflow import Workflow


ROOT = Path(__file__).resolve().parents[1]
RUN_ID = "bbbar-recipe-v2-20261031-a"
RUN = ROOT / "runs" / RUN_ID


@pytest.mark.skipif(not (RUN / "combined/report.json").is_file(),
                    reason="Requires the actual server v2 acceptance run; no replacement values are generated")
def test_real_completed_bbbar_detail_uses_final_summary_without_stale_missing_se():
    before = Workflow(ROOT).status(RUN_ID)
    baseline_path = RUN / "baseline/report.json"
    combined_path = RUN / "combined/report.json"
    original_bytes = {p: p.read_bytes() for p in (baseline_path, combined_path)}
    baseline = json.loads(original_bytes[baseline_path])
    combined = json.loads(original_bytes[combined_path])
    assert baseline["result_summary"]["missing_components"] == ["bare_neutral_self_energy"]
    assert combined["passed"] is True

    workbench = Workbench(ROOT)
    detail = workbench.detail(RUN_ID)
    assert detail["status"] == "TEST_COMPLETE"
    assert detail["execution_mode"] == "integration_test"
    assert len(detail["tasks"]) == 13
    assert detail["results"] == {**combined["result_summary"], "scope": detail["scope"]}
    assert "missing_components" not in detail["results"]
    assert "sector_laurent_coefficients" not in detail["results"]
    assert detail["results"]["scientific_acceptance"] is False
    assert detail["results"]["QCD"] == combined["result_summary"]["QCD"]
    assert detail["results"]["EW"] == combined["result_summary"]["EW"]

    archived_view = workbench.artifact(RUN_ID, "baseline", "report")
    assert not archived_view["truncated"]
    assert json.loads(archived_view["text"])["result_summary"] == baseline["result_summary"]
    assert Workflow(ROOT).status(RUN_ID)["state"] == before["state"]
    assert all(p.read_bytes() == data for p, data in original_bytes.items())
