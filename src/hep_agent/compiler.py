"""Compile the explicitly supported ttbar probe profile into real adapter inputs."""

from datetime import datetime, timezone
from fractions import Fraction
from pathlib import Path
import re
import sys
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, StrictStr, model_validator

from .paths import Workspace, atomic_json, identifier


PROFILE_ID = "ttbar_single_vertex_v1"
SCOPE = ("Stable on-shell ttbar: gamma/Z Born and one bare photon-mediated QCD vertex; "
         "not a complete one-loop or two-loop amplitude, renormalized observable, or cross section.")
STAGES = ["born", "vertex", "ward", "boundary", "transport", "assembly"]
PROFILES = {
    "ttbar_born_v1": {"label": "ttbar gamma/Z Born", "stages": ["born"],
        "scope": "Stable on-shell ttbar gamma/Z Born only; no loop corrections or cross section.",
        "contribution": "gamma/Z Born"},
    PROFILE_ID: {"label": "ttbar single-vertex workbench", "stages": STAGES,
                 "scope": SCOPE, "contribution": "gamma/Z Born plus single bare photon-mediated QCD vertex"},
}
LABELS = {"born": "γ/Z Born", "vertex": "ABISS → Kira vertex", "ward": "Ward identity",
          "boundary": "AMFlow boundary", "transport": "Physical-point transport", "assembly": "Bare vertex assembly"}


def exact_number(value: str) -> Fraction:
    if not re.fullmatch(r"[+-]?(?:\d+/\d+|\d+(?:\.\d*)?|\.\d+)", value):
        raise ValueError("Use an exact decimal or integer fraction, for example 172.69 or 1/3")
    try:
        return Fraction(value)
    except (ValueError, ZeroDivisionError):
        raise ValueError("Invalid exact numeric value") from None


class CalculationInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    profile_id: Literal["ttbar_born_v1", "ttbar_single_vertex_v1"] = PROFILE_ID
    sqrt_s_GeV: StrictStr = Field(default="500", max_length=80)
    cos_theta: StrictStr = Field(default="1/3", max_length=80)
    mt_GeV: StrictStr = Field(default="172.69", max_length=80)
    target_digits: Literal[15] = 15
    title: str = Field(default="", max_length=160)

    @model_validator(mode="after")
    def physical_domain(self):
        energy, angle, mass = map(exact_number, (self.sqrt_s_GeV, self.cos_theta, self.mt_GeV))
        if energy <= 0 or mass <= 0:
            raise ValueError("sqrt_s_GeV and mt_GeV must be positive")
        if not -1 <= angle <= 1:
            raise ValueError("cos_theta must be between -1 and 1")
        if not Fraction(401, 100) <= (energy / mass) ** 2 <= 100:
            raise ValueError("This profile supports 4.01 <= (sqrt_s_GeV/mt_GeV)^2 <= 100")
        return self

    def parameters(self):
        return self.model_dump(exclude={"title", "profile_id"})


def profile() -> dict:
    return {"profile_id": PROFILE_ID, "label": "ttbar single-vertex workbench", "scope": SCOPE,
            "defaults": CalculationInput().model_dump(), "schema": CalculationInput.model_json_schema(),
            "constraints": {"dimensionless_s_min": "4.01", "dimensionless_s_max": "100",
                            "cos_theta_min": "-1", "cos_theta_max": "1", "target_digits": 15},
            "stages": [{"task_id": stage, "label": LABELS[stage], "requires_review": stage == "ward"} for stage in STAGES],
            "profiles": [{"profile_id": key, **value} for key, value in PROFILES.items()],
            "resources": {"cpu_ids": [100], "max_concurrent_tasks": 1, "max_active_runs": 1},
            "execution_mode": "research", "reviewer_identity": "Recorded name; not authenticated identity"}


def compile_run(root: str | Path, inputs: CalculationInput | dict, *,
                execution_mode: Literal["research", "integration_test"] = "research", run_id: str | None = None) -> dict:
    inputs = CalculationInput.model_validate(inputs)
    if execution_mode not in {"research", "integration_test"}:
        raise ValueError("Unsupported execution mode")
    workspace = Workspace(root)
    run_id = run_id or "web-" + datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-") + uuid4().hex[:8]
    identifier(run_id)
    run = workspace.writable(Path("runs") / run_id)
    workspace.directory("runs")
    run.mkdir()  # Never overwrite another calculation's inputs.
    parameters = inputs.parameters()
    atomic_json(run / "input.json", parameters)
    script = workspace.root / "scripts/web_ttbar_probe.py"
    python = workspace.root / ".venv/bin/python"
    python = str(python if python.is_file() else Path(sys.executable))
    budgets = {"born": 300, "vertex": 300, "ward": 300, "boundary": 1800, "transport": 600, "assembly": 300}
    dependencies = {"born": [], "vertex": ["born"], "ward": ["vertex"], "boundary": ["ward"],
                    "transport": ["boundary"], "assembly": ["transport", "vertex", "born"]}
    selected = PROFILES[inputs.profile_id]
    plan = []
    for stage in selected["stages"]:
        output = run / stage
        argv = [python, str(script), "--root", str(workspace.root), "--input", str(run / "input.json"),
                "--stage", stage, "--output", str(output)]
        for dependency in dependencies[stage]:
            argv.extend([f"--{dependency}-report", str(run / dependency / "report.json")])
        task = {"task_id": stage, "argv": argv, "cwd": str(run), "output_dir": str(output),
                "report_path": str(output / "report.json"), "depends_on": dependencies[stage],
                "requires_review": stage == "ward", "timeout_seconds": budgets[stage], "cpu_ids": [100]}
        if stage == "transport":
            task["resume_from_arg"] = "--resume-from"
        plan.append(task)
    spec = {"process": "e- e+ -> t tbar", "contribution": selected["contribution"],
            "framework": "background_field", "model": "SMbgfQCD_Anglerfish_Modified",
            "approximations": ["massless_electron", "stable_on_shell_top", "zero_Z_width"],
            "execution_mode": execution_mode, "profile_id": inputs.profile_id, "scope": selected["scope"],
            "approximation": "stable on-shell top; physical region above threshold",
            "target_digits": 15, "dimension_bases": [4], "parameters": parameters,
            "max_concurrent_tasks": 1, "failure_policy": "stop",
            "conventions": {"parameter_representation": "exact decimal or rational strings",
                            "result_normalization": "Explicitly declared by the validated scientific adapter"}}
    atomic_json(run / "spec.json", spec)
    atomic_json(run / "plan.json", plan)
    return {"run_id": run_id, "spec": spec, "plan": plan, "parameters": parameters,
            "title": inputs.title.strip() or f"ttbar √s={inputs.sqrt_s_GeV} GeV, cosθ={inputs.cos_theta}"}
