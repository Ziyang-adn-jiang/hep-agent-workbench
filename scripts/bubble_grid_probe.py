#!/usr/bin/env python3
"""Actual AMFlow boundary -> physical bubble spine/ribs -> epsilon coefficients."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shlex
import shutil
import time

from solver_probes import copy_fixture_tree, execute, inside, read_report


DESOLVER = Path("/home/ziyanghuang/ABISS/ABISS_beta-main/amflow-master-326bbb42/diffeq_solver/desolver")
MU_VALUES = ["1", "6/5", "7/5"]
S_VALUES = ["-1", "-2", "-3"]


def grid_steps() -> list[tuple[str, ...]]:
    steps = [
        ("m1_s1", "m0_s1", "mu", "-1", "1", "6/5"),
        ("m2_s1", "m1_s1", "mu", "-1", "6/5", "7/5"),
    ]
    for m, mu in enumerate(MU_VALUES):
        steps.extend([
            (f"m{m}_s2", f"m{m}_s1", "s", mu, "-1", "-2"),
            (f"m{m}_s3", f"m{m}_s2", "s", mu, "-2", "-3"),
        ])
    steps.append(("alternative_m2_s3", "m0_s3", "mu", "-3", "1", "7/5"))
    return steps


def atomic_json(path: Path, data: dict) -> None:
    temporary = path.with_suffix(path.suffix + ".pending")
    temporary.write_text(json.dumps(data, indent=2) + "\n")
    temporary.replace(path)


def resume_contract(work: Path, config: dict, preparation: dict,
                    seed: Path, desolver: Path) -> dict:
    binary = desolver.resolve(strict=True)
    stat = binary.stat()
    source = binary.parent.parent / "AMFlow.m"
    release = None
    if source.is_file():
        release = next((line.strip() for line in source.read_text().splitlines()
                        if line.startswith("$PackageInfo = ")), None)
    inputs = ["as.wl", "amu.wl", "config.wl", "prepare.wls", "check_grid.wls"]
    inputs.extend(f"seed_{i:03d}.wl" for i in range(1, len(config["epsilon_samples"]) + 1))
    return {
        "schema": 1, "numeric_configuration": config,
        "master_order": preparation["master_order"], "seed_report": str(seed),
        "seed_point": {"s": "-1", "mu": "1"},
        "dimension": "D=4-2 epsilon", "normalization": "d^Dq/(i pi^(D/2)) per loop",
        "route": [list(step) for step in grid_steps()],
        "run_settings": {"job": "RegularRun", "rationalize_pre": 100, "run_length": 1000, "threads": 1},
        "solver_compatibility_fields": {
            "path": str(binary), "size": stat.st_size, "mtime_ns": stat.st_mtime_ns,
            "upstream_package_declaration": release,
            "limitation": "Ordinary compatibility fields, not a cryptographic identity or immutable build proof.",
        },
        "input_contents": {name: (work / name).read_text() for name in inputs},
    }


def reusable_edge(old_job: Path, descriptor: dict, boundary_text: str) -> bool:
    marker = old_job / "completion.json"
    if not marker.is_file():
        return False
    try:
        record = json.loads(marker.read_text())
        execution = json.loads((old_job / "desolver.execution.json").read_text())
        solution = (old_job / "solution").read_text()
        return (record.get("schema") == 1 and record.get("passed") is True
                and record.get("edge") == descriptor and record.get("exit_code") == 0
                and execution.get("exit_code") == 0
                and record.get("boundary_text") == boundary_text
                and (old_job / "boundary").read_text() == boundary_text
                and bool(solution.strip()) and record.get("solution_text") == solution)
    except (OSError, ValueError):
        return False


def job_yaml(matrix: Path, variable: str, fixed: str, epsilon: str, start: str,
             end: str, config: dict) -> str:
    fixed_name = "s" if variable == "mu" else "mu"
    return "\n".join([
        "Job: RegularRun", "DiffEq: " + json.dumps(str(matrix)),
        "BoundaryValue: boundary", "Solution: solution",
        "Variable: " + variable, "StartPoint: " + start, "EndPoint: " + end,
        "WorkingPre: " + str(config["working_precision"]),
        "XOrder: " + str(config["series_order"]),
        "ExtraXOrder: " + str(config["extra_series_order"]),
        "RationalizePre: 100", "RunLength: 1000", "NThread: 1", "Numeric:",
        "  eps: " + epsilon, "  " + fixed_name + ": " + fixed, "",
    ])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--seed-report", type=Path)
    parser.add_argument("--resume-from", type=Path, help="Read completed edges from a compatible old grid output; always create a new attempt")
    parser.add_argument("--samples", type=int, choices=range(6, 13), help="Experimental subset of the 12 real seed samples")
    parser.add_argument("--working-precision", type=int, help="Experimental transport precision; validation tolerances stay fixed")
    parser.add_argument("--series-order", type=int, help="Experimental local series order")
    parser.add_argument("--desolver", type=Path, default=DESOLVER)
    parser.add_argument("--wolfram", type=Path, default=Path("/usr/local/bin/WolframKernel"))
    parser.add_argument("--license-file", type=Path, default=Path("/home/ziyanghuang/.Wolfram/Licensing/mathpass"))
    args = parser.parse_args()
    root = args.root.resolve(strict=True)
    output = inside(root, args.output if args.output.is_absolute() else root / args.output)
    output.mkdir(parents=True, exist_ok=False)
    work = output / "work"
    report = {
        "passed": False,
        "scope": "actual absolute AMFlow boundary -> two-variable Euclidean bubble spine/ribs -> Laurent coefficients",
        "checks": [], "executions": [], "new_cpp_calls": 0, "reused_cpp_edges": 0,
        "limitations": [
            "One-loop tadpole/bubble family and nine Euclidean points; epsilon sample count is recorded below.",
            "No physical threshold continuation, ttbar amplitude, or Ward-identity claim.",
            "This small test does not establish production-grid performance or amplitude epsilon depth.",
        ],
    }
    started = time.monotonic()
    try:
        seed = args.seed_report or root / "runs/absolute_boundary_20261030_c/boundary/report.json"
        seed = seed.resolve(strict=True)
        if not seed.is_relative_to(root):
            raise ValueError("Seed report must be inside the authorized project root.")
        seed_report = read_report(seed)
        if seed_report.get("actual_backend") != "CPP":
            raise RuntimeError("Seed must come from a confirmed CPP absolute-boundary calculation.")
        for binary in (args.desolver, args.wolfram):
            if not binary.is_file() or not os.access(binary, os.X_OK):
                raise RuntimeError(f"Executable unavailable: {binary}")
        if not args.license_file.is_file():
            raise RuntimeError("The configured read-only license file is unavailable.")
        fixtures = Path(__file__).resolve().parents[1] / "fixtures/bubble_grid"
        copy_fixture_tree(fixtures, work)
        (work / "tmp").mkdir()
        userbase = work / "wolfram_userbase"
        (userbase / "ApplicationData/ProcessLink/Streams").mkdir(parents=True)
        env = dict(os.environ)
        env.update({k: "1" for k in (
            "OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"
        )})
        env.update({
            "HEP_GRID_WORK": str(work), "HEP_GRID_SEED_REPORT": str(seed),
            "TMPDIR": str(work / "tmp"), "TMP": str(work / "tmp"), "TEMP": str(work / "tmp"),
            "WOLFRAM_USERBASE": str(userbase),
            "WOLFRAMINIT": "-pwfile " + shlex.quote(str(args.license_file)),
        })
        for key, value in [("HEP_GRID_SAMPLE_COUNT", args.samples),
                           ("HEP_GRID_WORKING_PRECISION", args.working_precision),
                           ("HEP_GRID_SERIES_ORDER", args.series_order)]:
            if value is not None:
                if value <= 0:
                    raise ValueError("Numerical trial settings must be positive")
                env[key] = str(value)
        report["trial_settings"] = {"samples": args.samples, "working_precision": args.working_precision,
                                    "series_order": args.series_order, "validation_tolerances_changed": False}
        report["seed_report"] = str(seed)
        report["cpu_affinity"] = sorted(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else None
        report["executions"].append(execute(
            [str(args.wolfram), "-noprompt", "-script", str(work / "prepare.wls")],
            work, env, "prepare",
        ))
        preparation = read_report(work / "prepare_report.json")
        report["checks"].append({"name": "physical_de_and_real_seed", "passed": True, "evidence": preparation})
        config = json.loads((work / "config.json").read_text())
        report["numeric_configuration"] = config
        contract = resume_contract(work, config, preparation, seed, args.desolver)
        atomic_json(work / "resume_contract.json", contract)
        old_work = None
        if args.resume_from:
            previous = inside(root, args.resume_from if args.resume_from.is_absolute() else root / args.resume_from)
            previous_contract = previous / "work/resume_contract.json"
            report["resume_request"] = {"from": str(previous), "mode": "checking"}
            if not previous_contract.exists():
                report["resume_request"].update({
                    "mode": "fresh", "reason": "previous_attempt_has_no_resume_contract",
                    "explanation": "No old edge is reused; compute the full grid from the validated real seed.",
                })
            else:
                old_contract = json.loads(previous_contract.read_text())
                if old_contract != contract:
                    differences = sorted(key for key in set(old_contract) | set(contract)
                                         if old_contract.get(key) != contract.get(key))
                    report["resume_request"]["mode"] = "rejected"
                    report["resume_compatibility"] = {"passed": False, "different_fields": differences}
                    raise RuntimeError("Incompatible resume inputs: " + ", ".join(differences))
                old_work = previous / "work"
                report["resume_request"]["mode"] = "compatible_reuse"
                report["resume_from"] = str(previous)
                report["resume_compatibility"] = {"passed": True, "comparison": "direct field and input-content equality"}
                report["checks"].append({"name": "resume_inputs_compatible", "passed": True})
        point_solutions = {f"m{m}_s{s + 1}": [] for m in range(3) for s in range(3)}
        alternative = []
        completed = 0

        for sample_index, epsilon in enumerate(config["epsilon_samples"], 1):
            sample_dir = work / f"eps_{sample_index:03d}"
            sample_dir.mkdir()
            solutions = {"m0_s1": work / f"seed_{sample_index:03d}.wl"}
            for point_id, source_id, variable, fixed, begin, end in grid_steps():
                job = sample_dir / point_id
                job.mkdir()
                shutil.copyfile(solutions[source_id], job / "boundary")
                matrix = work / ("amu.wl" if variable == "mu" else "as.wl")
                (job / "job.yaml").write_text(job_yaml(matrix, variable, fixed, epsilon, begin, end, config))
                descriptor = {"sample_index": sample_index, "epsilon": epsilon, "point_id": point_id,
                              "source_id": source_id, "variable": variable, "fixed": fixed,
                              "start": begin, "end": end, "matrix": matrix.name,
                              "numeric_configuration": config,
                              "run_settings": contract["run_settings"]}
                boundary_text = (job / "boundary").read_text()
                old_job = old_work / sample_dir.name / point_id if old_work else None
                reuse = old_job is not None and reusable_edge(old_job, descriptor, boundary_text)
                if reuse:
                    for filename in ("solution", "desolver.execution.json", "desolver.stdout.log", "desolver.stderr.log"):
                        if (old_job / filename).is_file():
                            shutil.copyfile(old_job / filename, job / filename)
                    report["reused_cpp_edges"] += 1
                else:
                    report["new_cpp_calls"] += 1
                    report["executions"].append(execute(
                        [str(args.desolver), str(job / "job.yaml")], job, env, "desolver",
                    ))
                if not (job / "solution").is_file():
                    raise RuntimeError(f"C++ did not produce a solution for {point_id}.")
                solution_text = (job / "solution").read_text()
                if not solution_text.strip():
                    raise RuntimeError(f"C++ produced an empty solution for {point_id}.")
                atomic_json(job / "completion.json", {
                    "schema": 1, "passed": True, "exit_code": 0, "edge": descriptor,
                    "boundary_text": boundary_text, "solution_text": solution_text,
                    "reused_from": str(old_job) if reuse else None,
                    "meaning": "The C++ edge completed with exit0; whole-grid mathematical validation is separate.",
                })
                solutions[point_id] = job / "solution"
                completed += 1
                (work / "progress.json").write_text(json.dumps({
                    "phase": "cpp_spine_ribs", "completed_edges": completed,
                    "total_edges": 9 * len(config["epsilon_samples"]), "epsilon_index": sample_index, "point_id": point_id,
                    "new_cpp_calls": report["new_cpp_calls"], "reused_cpp_edges": report["reused_cpp_edges"],
                }) + "\n")
            for point_id in point_solutions:
                point_solutions[point_id].append(str(solutions[point_id]))
            alternative.append(str(solutions["alternative_m2_s3"]))

        manifest = {
            "points": [{"point_id": f"m{m}_s{s + 1}", "s": ss, "mu": mu,
                        "solutions": point_solutions[f"m{m}_s{s + 1}"]}
                       for m, mu in enumerate(MU_VALUES) for s, ss in enumerate(S_VALUES)],
            "normal_endpoint_solutions": point_solutions["m2_s3"],
            "alternative_endpoint_solutions": alternative,
            "seed_report": str(seed), "completed_cpp_edges": completed,
            "new_cpp_calls": report["new_cpp_calls"], "reused_cpp_edges": report["reused_cpp_edges"],
        }
        (work / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
        (work / "progress.json").write_text(json.dumps({"phase": "independent_grid_validation",
                                                        "completed_edges": completed}) + "\n")
        report["executions"].append(execute(
            [str(args.wolfram), "-noprompt", "-script", str(work / "check_grid.wls")],
            work, env, "check_grid",
        ))
        mathematics = read_report(work / "mathematical_report.json")
        report["mathematical_evidence"] = mathematics
        report["checks"].extend(mathematics["checks"])
        report["completed_cpp_edges"] = completed
        report["actual_backend"] = "CPP standalone RegularRun"
        report["passed"] = True
        (work / "progress.json").write_text(json.dumps({"phase": "complete", "passed": True}) + "\n")
    except Exception as exc:
        report["error"] = f"{type(exc).__name__}: {exc}"
        for name in ("prepare_report.json", "mathematical_report.json"):
            partial = work / name
            if partial.exists():
                try:
                    report[name.removesuffix(".json")] = json.loads(partial.read_text())
                except (ValueError, OSError):
                    pass
    report["elapsed_seconds"] = round(time.monotonic() - started, 6)
    (output / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({"passed": report["passed"], "report": str(output / "report.json")}))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
