"""Compile the one validated bbbar benchmark, without widening its physics domain.

This is separate from the parameterized ttbar workbench. A compiled plan is not
a physics approval; Workflow starts at its usual human plan-review interrupt.
"""
from __future__ import annotations

from datetime import datetime, timezone
from fractions import Fraction
from pathlib import Path
import shutil
import sys
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, StrictStr, model_validator

from .paths import Workspace, atomic_json, identifier
from .schemas import ProcessSpec, TaskSpec


PROFILE_ID = "bbbar_bfm_reference_v3"
V4_PROFILE_ID = "bbbar_bfm_reference_v4"
V2_PROFILE_ID = "bbbar_bfm_reference_v2"
LEGACY_PROFILE_ID = "bbbar_bfm_reference_v1"
SCOPE = ("BFM bbbar one-loop QCD/EW benchmark at the original fixed reference point: "
         "spin-averaged fixed-colour ordered loop-times-Born-conjugate interference, "
         "named minimal-IR-poles finite remainder and explicitly listed Ward checks; "
         "not a full helicity amplitude, arbitrary-point engine or inclusive cross section.")
LEGACY_PENDING = ["Zbb/neutral-Goldstone vertex Ward adapter is not registered in this recipe version",
           "Full helicity amplitude reconstruction is not available",
           "Complete independent UV-only audit of every EW vertex and box is not registered",
           "Arbitrary kinematic points and a second-point cross-check are not supported by this recipe"]
LEGACY_STAGES = ["baseline", "reference", "selfenergy", "selfenergy_integral", "factored",
          "ward_aa", "ward_neutral", "ward_photon_bb", "ward_review", "combined"]
V2_STAGES = [*LEGACY_STAGES[:-2], "ward_z_bb", "uv_qcd", "uv_ew", *LEGACY_STAGES[-2:]]
V2_PENDING = ["Full helicity amplitude reconstruction is not available",
           "Fresh native UV checks do not independently certify archived finite gamma5/CMS conventions",
           "Arbitrary kinematic points and a second-point cross-check are not supported by this recipe"]
V3_STAGES = [*V2_STAGES[:-2], "ward_lepton", *V2_STAGES[-2:]]
STAGES = [*V3_STAGES, "fresh_helicity"]
V4_SCOPE = ("BFM bbbar fixed-point complete one-loop QCD/EW finite helicity candidate, "
            "with PRTS, parameter/field CT, independent IR and ordered Born interference cross-checks; "
            "native FormCalc D-dimensional algebra with a separate Kreimer reference; "
            "not arbitrary-point production, two-loop amplitudes or an inclusive cross section.")
V4_PENDING = ["Arbitrary points and a second-point cross-check are not supported",
              "Quantum gauge-parameter independence of the full amplitude has not been tested",
              "Finite components orthogonal to Born have no second independent loop-algorithm comparison",
              "Final scientific acceptance requires human review"]
V4_GAMMA5 = {
    "reference_gamma5": "Kreimer (original ABISS interference reference; input.gamma5 refers to this reference)",
    "native_gamma5": "FormCalc Dimension->D; Gamma5Test=False and ToEps=False defaults",
    "gamma5_scope": "The actual 219 diagrams have one-/two-point closed traces and no anomalous VVA triangle. The restricted odd-gamma5 trace check is not a proof of equivalence of the two complete prescriptions; no full-coefficient scheme transformation was performed.",
    "independent_finite_validation": "Full Born projection independently compared; Gram/Fierz verifies the complete external-state basis, not a second evaluation of loop coefficients"}
V4_NORMALIZATION = {
    "reference_observable": "input.normalization refers to spin-averaged fixed-colour ordered loop-times-Born-conjugate interference; initial 1/4, no Nc or 2Re",
    "native_helicity_observable": "Sixteen individual fixed-colour helicity amplitudes; no spin average or 1/4 applied to any amplitude",
    "helicity_coupling_factors_removed": "Born EL^2; QCD EL^2 GS^2; EW EL^4, with DeltaAlphaHad5/alpha kept as a separate coefficient"}
PENDING = ["Full combined QCD/EW helicity reconstruction is not available in this recipe",
           *V2_PENDING[1:], "Quantum gauge-parameter independence of the complete scattering amplitude has not been tested"]
LABELS = {"baseline": "Archived NLO sectors", "reference": "Independent tensor reference QA",
          "selfenergy": "Fresh neutral self-energies", "selfenergy_integral": "Self-energy integration",
          "factored": "Independent archived self-energy extraction", "ward_aa": "Background AA Ward",
          "ward_neutral": "Neutral two-point / Goldstone Ward", "ward_photon_bb": "Background photon bbbar Ward",
          "ward_z_bb": "Background Z / Goldstone bbbar Ward",
          "ward_lepton": "Off-shell massless electron A / Z / Goldstone Ward",
          "uv_qcd": "Independent uncontracted QCD vertex UV", "uv_ew": "Independent uncontracted EW vertex UV",
          "ward_review": "Human review of Ward / UV evidence and gaps", "combined": "Combined finite ordered interference",
          "fresh_helicity": "Fresh complete QCD / EW finite helicities"}
LEGACY_DEPENDENCIES = {"baseline": [], "reference": [], "selfenergy": [],
                "selfenergy_integral": ["selfenergy", "reference"], "factored": ["baseline"],
                "ward_aa": [], "ward_neutral": [], "ward_photon_bb": [],
                "ward_review": ["ward_aa", "ward_neutral", "ward_photon_bb"],
                "combined": ["baseline", "selfenergy_integral", "factored", "ward_review"]}
V2_DEPENDENCIES = {**LEGACY_DEPENDENCIES, "ward_z_bb": ["ward_photon_bb"], "uv_qcd": [], "uv_ew": [],
                "ward_review": ["ward_aa", "ward_neutral", "ward_photon_bb", "ward_z_bb", "uv_qcd", "uv_ew"]}
DEPENDENCIES = {**V2_DEPENDENCIES, "ward_lepton": [],
                "ward_review": [*V2_DEPENDENCIES["ward_review"], "ward_lepton"]}
V4_DEPENDENCIES = {**DEPENDENCIES, "fresh_helicity": ["combined", "baseline", "uv_qcd", "ward_neutral"]}
BUDGETS = {"baseline": 300, "reference": 180, "selfenergy": 900, "selfenergy_integral": 300,
           "factored": 300, "ward_aa": 300, "ward_neutral": 600,
           "ward_photon_bb": 600, "ward_z_bb": 600, "ward_lepton": 600, "uv_qcd": 300, "uv_ew": 300,
           "ward_review": 30, "combined": 300, "fresh_helicity": 1800}


class BBbarInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    profile_id: Literal["bbbar_bfm_reference_v1", "bbbar_bfm_reference_v2", "bbbar_bfm_reference_v3", "bbbar_bfm_reference_v4"] = PROFILE_ID
    s_GeV2: StrictStr = "6561"
    t_GeV2: StrictStr = "-956"
    mb_GeV: StrictStr = "209/50"
    mu_GeV: StrictStr = "1"
    target_digits: Literal[15] = 15
    mass_scheme: Literal["complex_mass_original_rationals"] = "complex_mass_original_rationals"
    tadpole_scheme: Literal["PRTS"] = "PRTS"
    gamma5: Literal["Kreimer"] = Field(default="Kreimer", description="Reference ABISS prescription; v4 separately records the actual native FormCalc algebra in conventions")
    normalization: Literal["spin_averaged_fixed_colour_ordered_interference"] = Field(default="spin_averaged_fixed_colour_ordered_interference", description="Independent reference interference normalization; v4 native helicities have no spin average")
    coupling_scheme: Literal["symbolic_EL_GS_hadronic_DeltaAlpha"] = "symbolic_EL_GS_hadronic_DeltaAlpha"
    finite_scheme: Literal["minimal_poles"] = "minimal_poles"
    title: str = Field(default="", max_length=160)

    @model_validator(mode="after")
    def fixed_reference_only(self):
        for name, expected in {"s_GeV2": Fraction(6561), "t_GeV2": Fraction(-956),
                               "mb_GeV": Fraction(209, 50), "mu_GeV": Fraction(1)}.items():
            raw = getattr(self, name)
            try:
                actual = Fraction(raw) if len(raw) <= 80 else None
            except (ValueError, ZeroDivisionError):
                actual = None
            if actual != expected:
                raise ValueError(f"This recipe only supports {name}={expected}; an arbitrary-point adapter is not implemented")
        return self

    def parameters(self) -> dict:
        result = self.model_dump(exclude={"title"})
        for key in ("s_GeV2", "t_GeV2", "mb_GeV", "mu_GeV"):
            result[key] = str(Fraction(result[key]))
        return result


def profile_contract(profile_id: str) -> dict:
    if profile_id == LEGACY_PROFILE_ID:
        return {"stages": LEGACY_STAGES, "dependencies": LEGACY_DEPENDENCIES, "pending": LEGACY_PENDING}
    if profile_id == V2_PROFILE_ID:
        return {"stages": V2_STAGES, "dependencies": V2_DEPENDENCIES, "pending": V2_PENDING}
    if profile_id == PROFILE_ID:
        return {"stages": V3_STAGES, "dependencies": DEPENDENCIES, "pending": PENDING}
    if profile_id == V4_PROFILE_ID:
        return {"stages": STAGES, "dependencies": V4_DEPENDENCIES, "pending": V4_PENDING}
    raise ValueError(f"Unsupported bbbar profile: {profile_id}")


def recipe_profile(profile_id: str = PROFILE_ID) -> dict:
    contract = profile_contract(profile_id)
    return {"profile_id": profile_id, "label": "bbbar BFM fixed-point one-loop benchmark",
            "scope": V4_SCOPE if profile_id == V4_PROFILE_ID else SCOPE, "defaults": BBbarInput(profile_id=profile_id).model_dump(),
            "schema": BBbarInput.model_json_schema(), "pending_capabilities": list(contract["pending"]),
            "stages": [{"task_id": s, "label": LABELS[s], "depends_on": contract["dependencies"][s],
                        "requires_review": s == "ward_review"} for s in contract["stages"]],
            "resources": {"cpu_ids": [100], "max_concurrent_tasks": 1},
            "ward_adapter_registration": {"photon_bb": "validated", "neutral_two_point": "validated",
                                           "zbb_goldstone": "validated_on_shell" if profile_id != LEGACY_PROFILE_ID else "pending_not_executed",
                                           "independent_vertex_UV": "validated" if profile_id != LEGACY_PROFILE_ID else "pending_not_executed",
                                           "lepton_neutral": "validated_off_shell" if profile_id in {PROFILE_ID, V4_PROFILE_ID} else "not_registered_in_this_version"}}


def snapshot_sources(destination: Path) -> dict:
    """Freeze the small owned implementation; packages and native MI data stay read-only inputs."""
    source = Path(__file__).resolve().parents[2]
    records = []
    suffixes = {".py", ".wl", ".wls", ".m", ".yaml", ".yml", ".in", ".json"}
    for folder in ("src/hep_agent", "scripts", "fixtures"):
        for path in sorted((source / folder).rglob("*")):
            if not path.is_file() or path.suffix not in suffixes or "__pycache__" in path.parts:
                continue
            if path.is_symlink():
                raise ValueError(f"Source snapshot does not accept symlinks: {path}")
            relative = path.relative_to(source)
            target = destination / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target)
            records.append({"path": str(relative), "bytes": path.stat().st_size})
    manifest = {"source_root": str(source), "code_root": str(destination), "files": records,
                "copied_bytes": sum(row["bytes"] for row in records),
                "not_copied": ["vendor scientific packages", "original native MI data", "external CT/coupling sources"],
                "policy": "Run-local owned code snapshot; explicit scientific inputs remain referenced read-only"}
    atomic_json(destination / "source_manifest.json", manifest)
    return manifest


def compile_bbbar_run(root: str | Path, inputs: BBbarInput | dict | None = None, *,
                      execution_mode: Literal["research", "integration_test"] = "research",
                      run_id: str | None = None, aa_gate_acceptance: bool = False) -> dict:
    inputs = BBbarInput.model_validate(inputs or {})
    if execution_mode not in {"research", "integration_test"}:
        raise ValueError("Unsupported execution mode")
    if aa_gate_acceptance and execution_mode != "integration_test":
        raise ValueError("The shortened AA/gate acceptance is an explicitly labelled integration_test only")
    workspace = Workspace(root)
    run_id = run_id or "bbbar-" + datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-") + uuid4().hex[:8]
    identifier(run_id)
    if len(run_id) > 60:
        raise ValueError("bbbar run_id must be at most 60 characters, leaving room for stable task/attempt job IDs")
    contract = profile_contract(inputs.profile_id)
    selected = ["ward_aa"] if aa_gate_acceptance else contract["stages"]
    parameters = inputs.parameters()
    run = workspace.writable(Path("runs") / run_id)
    full = inputs.profile_id == V4_PROFILE_ID
    code_root = run / "code" if full else workspace.root
    script = code_root / "scripts/bbbar_recipe_stage.py"
    python = workspace.root / ".venv/bin/python"
    python = str(python if python.is_file() else Path(sys.executable))
    plan = []
    for stage in selected:
        output = run / stage
        if stage == "fresh_helicity":
            argv = [python, str(code_root / "scripts/bbbar_fresh_helicity.py"), "--root", str(workspace.root),
                    "--input", str(run / "input.json"), "--output", str(output)]
        else:
            argv = [python, str(script), "--root", str(workspace.root), "--input", str(run / "input.json"),
                    "--stage", stage, "--output", str(output)]
        for dependency in contract["dependencies"][stage]:
            argv.extend(["--" + dependency.replace("_", "-") + "-report", str(run / dependency / "report.json")])
        plan.append(TaskSpec.model_validate({"task_id": stage, "argv": argv, "cwd": str(run),
                    "output_dir": str(output), "report_path": str(output / "report.json"),
                    "depends_on": contract["dependencies"][stage], "requires_review": aa_gate_acceptance or stage == "ward_review",
                    "timeout_seconds": BUDGETS[stage], "cpu_ids": [100],
                    "env": {"HEP_CODE_ROOT": str(code_root), "PYTHONPATH": str(code_root / "src")} if full else {},
                    "resume_from_arg": "--resume-from" if stage == "fresh_helicity" else None}).model_dump())
    spec = ProcessSpec.model_validate({"process": "e- e+ -> b bbar", "execution_mode": execution_mode,
        "contribution": "AA Ward and human-gate integration acceptance only" if aa_gate_acceptance else "One-loop QCD/EW full finite helicities" if full else "One-loop QCD/EW ordered Born interference",
        "profile_id": inputs.profile_id, "framework": "background_field", "model": "SMbgfQCD_Anglerfish_Modified",
        "approximation": "massless external electron; massive stable bottom; internal lepton masses retained; unit CKM",
        "scope": "AA Ward adapter and review-checkpoint integration test only; no full benchmark result" if aa_gate_acceptance else V4_SCOPE if full else SCOPE,
        "target_digits": 15, "dimension_bases": [4, 6], "parameters": parameters,
        "max_concurrent_tasks": 1, "failure_policy": "stop", "physics_definition_confirmed": False,
        "dimension_requirements": "Existing exact consumer audit and guarded D6 residue contribution for eeV",
        "pending_capabilities": list(contract["pending"]), "aa_gate_acceptance": aa_gate_acceptance,
        "conventions": {"CMS": "original rational complex masses, diagonal bottom anti-field CT analytically continued",
                        "tadpole": "PRTS", "gamma5": "Kreimer", "finite_remainder": "minimal_poles",
                        "observable": "spin-averaged fixed-colour ordered interference; no added Nc or 2Re",
                        "couplings": "EL and GS factors; DeltaAlphaHad5/alpha remains symbolic"}}).model_dump()
    if full:
        spec["conventions"]["gamma5"] = "route_dependent; see reference_gamma5 and native_gamma5"
        spec["conventions"]["amplitude_generation"] = "FeynArts/FormCalc helicity branch, compared with a separate archived ABISS interference reference"
        spec["conventions"]["electron_mass_policy"] = {
            "external_kinematics": "p1^2=p2^2=0",
            "abiss_selfenergy": "Native kinematics.m plus explicit massless incoming spinors; me excluded from global zero-mass rules",
            "formcalc_helicity": "Historical graph-level MatrixTrace condition: ME->0 for graphs without a closed trace; incoming-spinor mass only otherwise",
            "scalar_vertex_filter": "Global electron-scalar exclusion; missing closed electron Higgs tadpole restored explicitly in PRTS",
            "reuse_status": "Historical fixed-point adapter; not the canonical general-process generation policy",
        }
        spec["conventions"].update(V4_GAMMA5)
        spec["conventions"].update(V4_NORMALIZATION)
        spec["conventions"]["observable"] = "Sixteen fixed-colour helicity amplitudes without spin averaging, plus independently checked spin-averaged ordered Born interference"
    workspace.directory("runs")
    run.mkdir()
    if full:
        snapshot_sources(code_root)
    atomic_json(run / "input.json", parameters)
    atomic_json(run / "spec.json", spec)
    atomic_json(run / "plan.json", plan)
    return {"run_id": run_id, "spec": spec, "plan": plan, "parameters": parameters,
            "title": inputs.title.strip() or ("bbbar BFM · s=6561, t=−956 · full finite helicities" if full else "bbbar BFM · s=6561, t=−956 · ordered interference")}
