"""Native ABISS stages with immutable raw inputs and explicit physics configuration.

The existing-team-project mode is deliberately a contribution adapter, not a claim
to have generated or reduced a complete amplitude. Scientific execution is always
submitted to JobRunner; original team directories remain read-only inputs.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
import shutil

from .paths import Workspace, atomic_json, identifier, read_json
from .runner import JobRunner

STAGES = ("generate", "interference", "dimrem", "route", "coefficients")


@dataclass(frozen=True)
class NativeAbissSpec:
    source_project: str
    abiss_path: str
    process_wl: str
    model: str
    generic_model: str
    loops: int
    zero_mass_wl: str
    diagram_selection: dict
    projection: dict
    physical_scope: str
    formcalc_runtime_path: str = "/mnt/WG1/ziyanghuang/agent_build/vendor/FormCalc-9.10/FormCalc.m"
    contribution: tuple[int, int] = (101, 2)
    mode: str = "existing_raw_contribution"
    input_files: tuple[str, ...] = ("kinematics.m", "integral_families.m", "equivalence_classes.m")
    raw_relative: str = "interferences/dim4/no_dimrem/Contribution_101_2.m"
    gamma5_convention: str = "Native ABISS AmpSquare trace convention; no scheme conversion"
    normalization: dict = field(default_factory=lambda: {
        "integrals": "native ABISS unnormalised loop integrals",
        "dimensional_regulator": "D = D0 - 2 eps, D0 in {4,6,8}",
        "dimrem_factor": "Native ComputeDimRem includes (1/Pi)^L for D6 and (1/Pi^2)^L for D8; epsilon factors remain in coefficients",
        "interference": "ordered loop amplitude times conjugate Born; initial-state mean; colour algebra as configured",
    })

    def validate(self) -> None:
        if self.mode not in {"existing_raw_contribution", "native_selected_contribution"}:
            raise ValueError("Unknown native ABISS mode")
        if self.loops not in (1, 2) or len(self.contribution) != 2 or min(self.contribution) < 1:
            raise ValueError("Native fixture supports one/two loops and positive contribution indices")
        if self.projection.get("kind") != "ordered_born_interference":
            raise ValueError("Only the native ordered Born-interference projection is implemented")
        if not self.process_wl or not self.zero_mass_wl or not self.physical_scope:
            raise ValueError("Process, zeroMass prescription and physical scope must be explicit")
        for name in self.input_files:
            if Path(name).name != name:
                raise ValueError("Native input filenames must be simple names")
        if Path(self.raw_relative).is_absolute() or ".." in Path(self.raw_relative).parts:
            raise ValueError("raw_relative must be relative to the source project")


def team_gz_spec(source_project="/mnt/WG1/jiangzhu/2L_Tran_g_Z", **changes) -> NativeAbissSpec:
    """Audited team gZ configuration; this is an explicit fixture, not process inference."""
    values = dict(
        source_project=str(source_project),
        abiss_path="/home/ziyanghuang/ABISS/Abiss-main/Abiss.m",
        process_wl="{F[2,{1}],-F[2,{1}]} -> {F[4,{3,o}],-F[4,{3,o}]}",
        model="SMbgfQCD_Anglerfish_Modified", generic_model="Lorentzbgf", loops=2,
        zero_mass_wl="{mu->0,md->0,mc->0,ms->0,me->0}",
        diagram_selection={
            "topology_options_wl": "TrianglesOnly",
            "born_exclude_wl": "{}", "born_last_wl": "{V[10|20]}",
            "loop_exclude_wl": "{V[1|3],S[10|20|30]}", "loop_last_wl": "{V[5],V[2]}",
            "restrictions_wl": "{ExcludeFieldPoints->{FieldPoint[0|1][-F[2,{1}],F[2,{1}],S[1|10]],FieldPoint[0|1][-F[2,{1}],F[2,{1}],S[2|20]],FieldPoint[0|1][-F[2,{1}],F[1,{1}],S[3|30]]},NoQuarkMixing}",
            "gauge_rules_wl": "{_GaugeXi->1}",
            "expected_loop_count": 142, "expected_born_count": 2,
        },
        projection={"kind": "ordered_born_interference", "mean_over_initial_state": True,
                    "colour_algebra": True, "multiply_by_2_re": False},
        physical_scope="One selected two-loop gZ triangle contribution to e- e+ -> b bbar in the team's BFM prescription; bare ordered Born interference, not a complete renormalised amplitude.",
    )
    values.update(changes)
    if "contribution" in changes and "raw_relative" not in changes:
        i, j = changes["contribution"]
        values["raw_relative"] = f"interferences/dim4/no_dimrem/Contribution_{i}_{j}.m"
    return NativeAbissSpec(**values)


def _attempt(workspace: Workspace, run_id: str, attempt: str) -> Path:
    return workspace.writable(Path("runs") / identifier(run_id) / "native_abiss" / "attempts" / identifier(attempt))


def prepare_native_attempt(root: str | Path, run_id: str, attempt: str,
                           spec: NativeAbissSpec) -> dict:
    spec.validate()
    workspace = Workspace(root)
    folder = _attempt(workspace, run_id, attempt)
    payload = asdict(spec)
    # JSON round trip normalises tuple/list representation on a repeated prepare.
    import json
    payload = json.loads(json.dumps(payload))
    if (folder / "spec.json").exists():
        if read_json(folder / "spec.json") != payload:
            raise ValueError("Attempt already has different physics inputs; use a new attempt ID")
        return read_json(folder / "manifest.json")
    source = Path(spec.source_project).resolve(strict=True)
    Path(spec.abiss_path).resolve(strict=True)
    inputs = [(source / "input" / name).resolve(strict=True) for name in spec.input_files]
    raw = (source / spec.raw_relative).resolve(strict=True)
    # Only small input cards/raw contributions are copied. No production rules/results tree.
    for path in [*inputs, raw]:
        if path.stat().st_size > 16 * 1024 * 1024:
            raise ValueError(f"Single contribution input is too large for this adapter: {path}")
    workspace.directory(folder / "source_input")
    records = []
    for path in inputs:
        target = folder / "source_input" / path.name
        shutil.copyfile(path, target)
        records.append({"source": str(path), "snapshot": str(target), "bytes": target.stat().st_size})
    shutil.copyfile(raw, folder / "raw_original.m")
    manifest = {"run_id": run_id, "attempt": attempt, "directory": str(folder),
                "mode": spec.mode, "physical_scope": spec.physical_scope,
                "source_inputs": records, "raw_source": str(raw),
                "raw_snapshot": str(folder / "raw_original.m"),
                "stages": {name: {"state": "prepared"} for name in STAGES},
                "full_amplitude_complete": False}
    atomic_json(folder / "spec.json", payload)
    atomic_json(folder / "manifest.json", manifest)
    return manifest


def submit_native_stage(root: str | Path, run_id: str, attempt: str, stage: str,
                        stage_inputs: dict | None = None, *, timeout_seconds: int = 300,
                        cpu_ids: list[int] | None = None,
                        wolfram="/usr/local/bin/WolframKernel") -> dict:
    """Run/reconnect one stage. Dependencies are immutable paths, never implicit overwrites.

    Optional stage_inputs: raw_path / generation_directory / dimrem_directory /
    route_directory; coefficients additionally needs ordered_masters_path and
    reduction_rule_paths (may be empty for an explicitly declared integral basis).
    """
    if stage not in STAGES:
        raise ValueError(f"Unknown stage: {stage}")
    workspace = Workspace(root)
    folder = _attempt(workspace, run_id, attempt)
    spec = read_json(folder / "spec.json")
    inputs = dict(stage_inputs or {})
    if stage == "interference":
        inputs.setdefault("generation_directory", str(folder / "generate"))
    elif stage == "dimrem":
        inputs.setdefault("raw_path", str(folder / "raw_original.m") if spec["mode"] == "existing_raw_contribution"
                          else str(folder / "interference" / "raw.m"))
    elif stage == "route":
        inputs.setdefault("dimrem_directory", str(folder / "dimrem"))
    elif stage == "coefficients":
        inputs.setdefault("route_directory", str(folder / "route"))
        if "ordered_masters_path" not in inputs or "reduction_rule_paths" not in inputs:
            raise ValueError("Coefficient stage needs an explicit ordered basis and explicit reduction rule paths")
        if inputs.get("basis_kind") not in {"independent_ibp_masters", "integral_evaluation_basis"}:
            raise ValueError("Declare whether basis independence has been established")
        if inputs.get("consumer_convention") not in {"native_current", "archived_team"}:
            raise ValueError("Declare consumer_convention: native_current or archived_team")
    dependency = None
    if stage == "interference":
        dependency = Path(inputs["generation_directory"])
    elif stage == "dimrem" and spec["mode"] == "native_selected_contribution":
        dependency = Path(inputs["raw_path"]).parent
    elif stage == "route":
        dependency = Path(inputs["dimrem_directory"])
    elif stage == "coefficients":
        dependency = Path(inputs["route_directory"])
    if dependency is not None:
        report_path = dependency / "native_report.json"
        if not report_path.exists() or not read_json(report_path).get("passed"):
            raise ValueError(f"Native stage dependency has not passed: {dependency}")
        if stage == "coefficients":
            dimrem_path = Path(read_json(report_path)["dimrem_report_path"])
            dimrem_report = read_json(dimrem_path)
            if not dimrem_report.get("passed"):
                raise ValueError("Upstream native dimensional decomposition has not passed")
            inputs["dimrem_report_path"] = str(dimrem_path)
            if inputs["consumer_convention"] == "archived_team":
                require_archive_compatibility(dimrem_report)
    work = workspace.directory(folder / stage)
    config = {"stage": stage, "spec": spec, "stage_inputs": inputs,
              "attempt_directory": str(folder), "work_directory": str(work)}
    config_path = work / "config.json"
    if config_path.exists() and read_json(config_path) != config:
        raise ValueError("Stage already has different inputs; use a new attempt ID")
    if not config_path.exists():
        workspace.directory(work / "input")
        # Family cache is copied last so native ImportInput can use it without regeneration.
        for name in spec["input_files"]:
            shutil.copyfile(folder / "source_input" / name, work / "input" / name)
        fixture = Path(__file__).resolve().parents[2] / "fixtures" / "native_abiss" / "stage.wls"
        shutil.copyfile(fixture, work / "stage.wls")
        atomic_json(config_path, config)
    for sub in ("tmp", "wolfram_userbase/ApplicationData/ProcessLink/Streams"):
        workspace.directory(work / sub)
    env = {"HEP_NATIVE_CONFIG": str(config_path), "WOLFRAM_USERBASE": str(work / "wolfram_userbase"),
           "WOLFRAMINIT": "-pwfile /home/ziyanghuang/.Wolfram/Licensing/mathpass",
           "TMPDIR": str(work / "tmp"), "TMP": str(work / "tmp"), "TEMP": str(work / "tmp"),
           **{k: "1" for k in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS")}}
    job_id = identifier(f"native-{run_id}-{attempt}-{stage}")
    result = JobRunner(root).submit(job_id, [wolfram, "-noinit", "-script", str(work / "stage.wls")],
                                   work, env, timeout_seconds, cpu_ids or [100])
    return {"job_id": job_id, "stage": stage, "directory": str(work), "job": result}


def status_native_stage(root: str | Path, run_id: str, attempt: str, stage: str) -> dict:
    workspace = Workspace(root)
    folder = _attempt(workspace, run_id, attempt)
    job_id = identifier(f"native-{run_id}-{attempt}-{stage}")
    report_path = folder / stage / "native_report.json"
    try:
        job = JobRunner(root).status(job_id)
    except FileNotFoundError:
        return {"stage": stage, "state": "prepared", "passed": False}
    report = read_json(report_path) if report_path.exists() else None
    bindings = []
    if stage == "coefficients" and job["state"] == "SUCCEEDED" and report and report.get("passed"):
        from .scientific_artifacts import bind_coefficient_artifact
        spec = read_json(folder / "spec.json")
        for channel in report["channels"]:
            binding = bind_coefficient_artifact(
                channel["coefficients_path"], report["ordered_keys"], channel["dimension"],
                spec["normalization"], channel["inspection"])
            binding["producer"] = {"adapter": "native_abiss", "package": spec["abiss_path"],
                                   "run_id": run_id, "attempt": attempt,
                                   "basis_kind": report["basis_kind"]}
            binding["consumer_convention"] = report["consumer_convention"]
            binding["archive_compatible"] = report["archive_compatible"]
            binding["historical_consumer_reuse_allowed"] = report["historical_consumer_reuse_allowed"]
            binding["dimrem_report_path"] = report["dimrem_report_path"]
            bindings.append(binding)
    return {"stage": stage, "state": job["state"], "job": job, "report": report,
            "passed": job["state"] == "SUCCEEDED" and bool(report and report.get("passed")),
            "coefficient_bindings": bindings}


def numerical_dimensions(report: dict) -> list[int]:
    """Only channels actually checked to be nonzero are numerical work candidates."""
    if not report.get("passed"):
        raise ValueError("A passed dimensional decomposition report is required")
    return [c["dimension"] for c in report["channels"] if c["exact_zero"] is False]


def require_archive_compatibility(report: dict) -> None:
    """A successful native stage alone does not authorise reuse with an old consumer."""
    if report.get("archive_compatible") is not True:
        raise ValueError("Native output is not compatible with the historical channel convention; no conversion was applied")
