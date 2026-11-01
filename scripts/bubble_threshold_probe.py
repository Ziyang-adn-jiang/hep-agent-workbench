#!/usr/bin/env python3
"""Real-seeded physical bubble threshold continuation, with sheet controls."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import resource
import shlex
import shutil
import subprocess
import time

from solver_probes import copy_fixture_tree, execute, inside, read_report


DESOLVER = Path("/home/ziyanghuang/ABISS/ABISS_beta-main/amflow-master-326bbb42/diffeq_solver/desolver")
UPPER = ["-1", "-1+1*I", "5+1*I", "5"]
LOWER = ["-1", "-1-1*I", "5-1*I", "5"]
REVERSE = list(reversed(UPPER))


def yaml_job(matrix: Path, start: str, end: str, epsilon: str, config: dict) -> str:
    return "\n".join([
        "Job: RegularRun", "DiffEq: " + json.dumps(str(matrix)),
        "BoundaryValue: boundary", "Solution: solution", "Variable: s",
        "StartPoint: " + json.dumps(start), "EndPoint: " + json.dumps(end),
        "WorkingPre: " + str(config["working_precision"]),
        "XOrder: " + str(config["series_order"]),
        "ExtraXOrder: " + str(config["extra_series_order"]),
        "RationalizePre: 100", "RunLength: 1000", "NThread: 1",
        "Numeric:", "  eps: " + epsilon, "  mu: 1", "",
    ])


def expected_threshold_rejection(binary: Path, job: Path, env: dict[str, str]) -> dict:
    started = time.monotonic()
    with (job / "desolver.stdout.log").open("w") as stdout, (job / "desolver.stderr.log").open("w") as stderr:
        completed = subprocess.run([str(binary), str(job / "job.yaml")], cwd=job, env=env,
                                   stdout=stdout, stderr=stderr)
    logs = (job / "desolver.stdout.log").read_text(errors="replace") + (job / "desolver.stderr.log").read_text(errors="replace")
    solution = job / "solution"
    no_solution = not solution.exists() or not solution.read_text().strip()
    passed = completed.returncode != 0 and "Singularities encountered in between" in logs and no_solution
    evidence = {
        "passed": passed, "expected_failure": True, "exit_code": completed.returncode,
        "start": "5", "end": "3", "crossed_pole": "s=4",
        "diagnostic_matched": "Singularities encountered in between" in logs,
        "no_numerical_solution": no_solution, "core_dumps_disabled": True,
        "elapsed_seconds": round(time.monotonic() - started, 6),
        "stdout": str(job / "desolver.stdout.log"), "stderr": str(job / "desolver.stderr.log"),
    }
    (job / "expected_rejection.json").write_text(json.dumps(evidence, indent=2) + "\n")
    if not passed:
        raise RuntimeError("Direct real-axis crossing did not produce the expected threshold rejection.")
    return evidence


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--seed-report", type=Path)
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
        "scope": "physical bubble threshold with actual AMFlow boundary, explicit complex contours and opposite-sheet controls",
        "checks": [], "executions": [],
        "limitations": [
            "One-loop equal-mass bubble, mu=1 and endpoint s=5 only.",
            "The explicit contour selects the sheet; RegularRun only subdivides each regular segment.",
            "No two-loop ttbar amplitude or general automatic physical-contour selection is established.",
        ],
    }
    started = time.monotonic()
    try:
        seed = (args.seed_report or root / "runs/absolute_boundary_20261030_c/boundary/report.json").resolve(strict=True)
        if not seed.is_relative_to(root):
            raise ValueError("The seed report must be inside the authorized project root.")
        if read_report(seed).get("actual_backend") != "CPP":
            raise RuntimeError("Seed lacks confirmed CPP absolute-boundary provenance.")
        for binary in (args.desolver, args.wolfram):
            if not binary.is_file() or not os.access(binary, os.X_OK):
                raise RuntimeError(f"Required executable unavailable: {binary}")
        if not args.license_file.is_file():
            raise RuntimeError("Configured read-only license path is unavailable.")
        # The upstream CLI throws an uncaught exception for the intended negative
        # control. Disable core dumps for this process tree before running it.
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        copy_fixture_tree(Path(__file__).resolve().parents[1] / "fixtures/bubble_threshold", work)
        (work / "tmp").mkdir()
        userbase = work / "wolfram_userbase"
        (userbase / "ApplicationData/ProcessLink/Streams").mkdir(parents=True)
        env = dict(os.environ)
        env.update({k: "1" for k in (
            "OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"
        )})
        env.update({
            "HEP_THRESHOLD_WORK": str(work), "HEP_THRESHOLD_SEED_REPORT": str(seed),
            "TMPDIR": str(work / "tmp"), "TMP": str(work / "tmp"), "TEMP": str(work / "tmp"),
            "WOLFRAM_USERBASE": str(userbase),
            "WOLFRAMINIT": "-pwfile " + shlex.quote(str(args.license_file)),
        })
        report["seed_report"] = str(seed)
        report["cpu_affinity"] = sorted(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else None
        report["contours"] = {"upper_plus_i0": UPPER, "lower_minus_i0": LOWER, "return_along_upper": REVERSE}
        report["executions"].append(execute(
            [str(args.wolfram), "-noprompt", "-script", str(work / "prepare.wls")], work, env, "prepare",
        ))
        report["checks"].append({"name": "actual_amflow_seed", "passed": True,
                                  "evidence": read_report(work / "prepare_report.json")})
        config = json.loads((work / "config.json").read_text())
        report["numeric_configuration"] = config
        manifest = {"upper_solutions": [], "lower_solutions": [], "returned_solutions": [], "seed_solutions": []}
        completed_edges = 0
        for index, epsilon in enumerate(config["epsilon_samples"], 1):
            sample = work / f"eps_{index:03d}"
            sample.mkdir()
            seed_path = work / f"seed_{index:03d}.wl"
            manifest["seed_solutions"].append(str(seed_path))
            ends = {}
            for label, contour in (("upper", UPPER), ("lower", LOWER), ("returned", REVERSE)):
                boundary = ends["upper"] if label == "returned" else seed_path
                for edge, (begin, end) in enumerate(zip(contour, contour[1:]), 1):
                    job = sample / f"{label}_{edge}"
                    job.mkdir()
                    shutil.copyfile(boundary, job / "boundary")
                    (job / "job.yaml").write_text(yaml_job(work / "as.wl", begin, end, epsilon, config))
                    report["executions"].append(execute(
                        [str(args.desolver), str(job / "job.yaml")], job, env, "desolver",
                    ))
                    boundary = job / "solution"
                    if not boundary.is_file():
                        raise RuntimeError(f"Missing C++ output at {label} edge {edge}.")
                    completed_edges += 1
                    (work / "progress.json").write_text(json.dumps({
                        "phase": "complex_contour_transport", "completed_edges": completed_edges,
                        "total_successful_edges": 108, "epsilon_index": index, "contour": label,
                    }) + "\n")
                ends[label] = boundary
                manifest[label + "_solutions"].append(str(boundary))

        direct = work / "direct_real_threshold_control"
        direct.mkdir()
        shutil.copyfile(Path(manifest["upper_solutions"][0]), direct / "boundary")
        (direct / "job.yaml").write_text(yaml_job(work / "as.wl", "5", "3", config["epsilon_samples"][0], config))
        rejection = expected_threshold_rejection(args.desolver, direct, env)
        report["checks"].append({"name": "real_axis_threshold_crossing_is_rejected", "passed": True, "evidence": rejection})
        (work / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
        (work / "progress.json").write_text(json.dumps({"phase": "independent_sheet_validation"}) + "\n")
        report["executions"].append(execute(
            [str(args.wolfram), "-noprompt", "-script", str(work / "check_threshold.wls")], work, env, "check_threshold",
        ))
        mathematics = read_report(work / "mathematical_report.json")
        report["mathematical_evidence"] = mathematics
        report["checks"].extend(mathematics["checks"])
        report["completed_cpp_edges"] = completed_edges
        report["expected_rejected_cpp_jobs"] = 1
        report["actual_backend"] = "CPP standalone RegularRun"
        report["passed"] = True
        (work / "progress.json").write_text(json.dumps({"phase": "complete", "passed": True}) + "\n")
    except Exception as exc:
        report["error"] = f"{type(exc).__name__}: {exc}"
        for name in ("prepare_report.json", "mathematical_report.json"):
            path = work / name
            if path.exists():
                try:
                    report[name.removesuffix(".json")] = json.loads(path.read_text())
                except (ValueError, OSError):
                    pass
    report["elapsed_seconds"] = round(time.monotonic() - started, 6)
    (output / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({"passed": report["passed"], "report": str(output / "report.json")}))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
