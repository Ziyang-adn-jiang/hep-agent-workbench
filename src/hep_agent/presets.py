"""Explicit benchmark plans; this is not a production physics planner."""

from pathlib import Path
import sys

from .paths import Workspace, atomic_json, identifier, read_json


def create_plan(root: Path, run_id: str, suite: str = "smoke") -> tuple[dict, list]:
    if suite not in {"smoke", "extended", "connected"}:
        raise ValueError("Unknown benchmark suite")
    identifier(run_id)
    workspace = Workspace(root)
    root = workspace.root
    run = workspace.directory(Path("runs") / run_id)
    if (run / "spec.json").exists() or (run / "plan.json").exists():
        raise ValueError("A plan already exists for this run_id; inspect it or choose a new ID")
    tools = read_json(root / "config/tools.json")
    cpu = [tools["default_cpu_ids"][0]]  # Benchmarks run sequentially on one logical CPU.
    wolfram = tools.get("wolfram", "/usr/local/bin/WolframKernel")
    spec = {"suite": suite, "contribution": "infrastructure and isolated mathematical checks",
            "execution_mode": "integration_test", "dimension_bases": [4], "target_digits": 30,
            "max_concurrent_tasks": 1,
            "physics_definition_confirmed": False,
            "scheduling": "sequential benchmark on one configured logical CPU; no model invocation"}

    if suite == "smoke":
        workspace.directory(run / "born")
        spec.update(
            process="e- e+ -> t tbar Born probe and independent one-loop tadpole solver probe",
            scope="Real FeynArts/ABISS Born test plus Kira->DE->AMFlow C++ tadpole test; not a complete ttbar one-loop or two-loop calculation",
        )
        tasks = [
            {"task_id": "born", "argv": [wolfram, "-noinit", "-script", str(root / "fixtures/abiss_born_probe.wls")],
             "cwd": str(run / "born"), "report_path": str(run / "born/report.json"),
             "output_dir": str(run / "born"),
             "env": {"HEP_PROBE_DIR": str(run / "born"), "HEP_ABISS_PATH": str(root / "vendor/Abiss/Abiss.m")},
             "timeout_seconds": 120, "cpu_ids": cpu},
            {"task_id": "solver", "argv": [sys.executable, str(root / "scripts/solver_probes.py"), "--root", str(root), "--output", str(run / "solver")],
             "cwd": str(run), "report_path": str(run / "solver/report.json"), "output_dir": str(run / "solver"),
             "depends_on": ["born"], "timeout_seconds": 180, "cpu_ids": cpu},
        ]
    else:
        workspace.directory(run / "ew_born")
        spec.update(
            process="HEP benchmark suite: ttbar Born/vertex probes and an independent one-loop bubble family",
            scope="Sequential single-CPU benchmark of four real probes; not one complete ttbar amplitude chain, not a two-loop result, and not autonomous model research",
            task_scopes={
                "ew_born": "Full gamma/Z Born square and ordered interference versus independent chiral traces, including external colour sum",
                "one_loop": "One photon-mediated ttbar QCD vertex graph: ABISS integral export, Kira reduction and native rule re-import; not a complete one-loop amplitude",
                "boundary": "Absolute AMFlow C++ boundary for a Euclidean one-loop equal-mass bubble family with finite-epsilon reconstruction",
                "grid": "The boundary bubble family transported over a small Euclidean spine/ribs grid and reconstructed in epsilon; no ttbar amplitude or physical-threshold claim",
            },
            dependency_meaning="Serial edges enforce the single-CPU benchmark order. Only boundary -> grid transfers numerical data.",
        )
        tasks = [
            {"task_id": "ew_born", "argv": [wolfram, "-noinit", "-script", str(root / "fixtures/ew_born_probe.wls")],
             "cwd": str(run / "ew_born"), "report_path": str(run / "ew_born/report.json"),
             "output_dir": str(run / "ew_born"),
             "env": {"HEP_PROBE_DIR": str(run / "ew_born"), "HEP_ABISS_PATH": str(root / "vendor/Abiss/Abiss.m")},
             "timeout_seconds": 180, "cpu_ids": cpu},
            {"task_id": "one_loop", "argv": [sys.executable, str(root / "scripts/one_loop_adapter_probe.py"),
                                             "--root", str(root), "--output", str(run / "one_loop")],
             "cwd": str(run), "report_path": str(run / "one_loop/report.json"), "output_dir": str(run / "one_loop"),
             "depends_on": ["ew_born"], "timeout_seconds": 240, "cpu_ids": cpu},
            {"task_id": "boundary", "argv": [sys.executable, str(root / "scripts/absolute_boundary_probe.py"),
                                             "--root", str(root), "--output", str(run / "boundary")],
             "cwd": str(run), "report_path": str(run / "boundary/report.json"), "output_dir": str(run / "boundary"),
             "depends_on": ["one_loop"], "timeout_seconds": 1800, "cpu_ids": cpu},
            {"task_id": "grid", "argv": [sys.executable, str(root / "scripts/bubble_grid_probe.py"), "--root", str(root),
                                         "--seed-report", str(run / "boundary/report.json"), "--output", str(run / "grid")],
             "cwd": str(run), "report_path": str(run / "grid/report.json"), "output_dir": str(run / "grid"),
             "resume_from_arg": "--resume-from",
             "depends_on": ["boundary"], "timeout_seconds": 600, "cpu_ids": cpu},
        ]
        if suite == "connected":
            spec.update(
                process="Connected single bare QCD vertex benchmark at nine Euclidean points",
                scope="Generated coefficients of one bare photon-mediated ttbar QCD vertex assembled with the tadpole/bubble grid at nine Euclidean points; not a complete ttbar amplitude, not a two-loop result, and no Ward acceptance or autonomous model research claim",
                dependency_meaning="Serial edges control the single-CPU benchmark order. boundary -> grid and one_loop/grid -> assembly transfer numerical or coefficient data.",
            )
            spec["task_scopes"]["assembly"] = "One bare ordered QCD vertex interference, with the probe's stated spin/colour normalization, assembled with actual AMFlow tadpole/bubble samples at nine Euclidean points; no complete amplitude or two-loop claim"
            tasks.append({
                "task_id": "assembly", "argv": [sys.executable, str(root / "scripts/physics_bridge_probe.py"),
                    "--root", str(root), "--h6-report", str(run / "one_loop/report.json"),
                    "--grid-report", str(run / "grid/report.json"), "--output", str(run / "assembly")],
                "cwd": str(run), "report_path": str(run / "assembly/report.json"), "output_dir": str(run / "assembly"),
                "depends_on": ["one_loop", "grid"], "timeout_seconds": 180, "cpu_ids": cpu,
            })
    atomic_json(run / "spec.json", spec)
    atomic_json(run / "plan.json", tasks)
    return spec, tasks
