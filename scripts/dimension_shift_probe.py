#!/usr/bin/env python3
"""H30: actual nonzero D6/D8 T/B boundaries and compact-DE short transport."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shlex
import shutil
import time

from absolute_boundary_probe import ORIGINAL, verify_cpp_evidence
from bubble_grid_probe import DESOLVER, job_yaml
from solver_probes import copy_fixture_tree, execute, inside, read_report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--amflow-package", type=Path)
    parser.add_argument("--desolver", type=Path, default=DESOLVER)
    parser.add_argument("--original-desolver", type=Path, default=ORIGINAL / "diffeq_solver/DESolver.m")
    parser.add_argument("--cpp-link", type=Path, default=ORIGINAL / "diffeq_solver/link")
    parser.add_argument("--wolfram", type=Path, default=Path("/usr/local/bin/WolframKernel"))
    parser.add_argument("--license-file", type=Path, default=Path("/home/ziyanghuang/.Wolfram/Licensing/mathpass"))
    args = parser.parse_args()
    root = args.root.resolve(strict=True)
    output = inside(root, args.output if args.output.is_absolute() else root / args.output)
    output.mkdir(parents=True, exist_ok=False)
    work = output / "work"
    scaffold = Path(__file__).resolve().parents[1]
    report = {
        "passed": False,
        "scope": "actual nonzero D6/D8 absolute master boundaries and one Euclidean DE segment, with physical-delta Laurent validation",
        "checks": [], "executions": [], "completed_cpp_segments": 0,
        "limitations": [
            "Only the one-loop equal-mass tadpole/bubble family at m^2=1 and s=-1,-2.",
            "No nonzero ABISS D6/D8 graph coefficient or Ward channel is tested.",
            "No physical threshold, higher-dimensional ttbar amplitude or general two-loop claim.",
        ],
    }
    started = time.monotonic()
    try:
        package = args.amflow_package or root / "vendor/amflow2_boundary/AMFlow.m"
        for path in (package, args.original_desolver, args.cpp_link, args.desolver, args.wolfram, args.license_file):
            if not path.is_file():
                raise RuntimeError(f"Required file unavailable: {path}")
        for binary in (args.cpp_link, args.desolver, args.wolfram):
            if not os.access(binary, os.X_OK):
                raise RuntimeError(f"Executable unavailable: {binary}")
        copy_fixture_tree(scaffold / "fixtures/dimension_shift", work)
        shutil.copyfile(scaffold / "fixtures/amflow_bubble/strict_desolver.wl", work / "strict_desolver.wl")
        for name in ("cache", "cpp_evidence", "tmp"):
            (work / name).mkdir()
        userbase = work / "wolfram_userbase"
        (userbase / "ApplicationData/ProcessLink/Streams").mkdir(parents=True)
        env = dict(os.environ)
        env.update({k: "1" for k in (
            "OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"
        )})
        env.update({
            "HEP_DIMENSION_WORK": str(work), "HEP_AMFLOW_PACKAGE": str(package),
            "HEP_WOLFRAM_KERNEL": str(args.wolfram),
            "HEP_ORIGINAL_DESOLVER": str(args.original_desolver),
            "HEP_ORIGINAL_CPP_LINK": str(args.cpp_link),
            "HEP_CPP_EVIDENCE_DIR": str(work / "cpp_evidence"),
            "TMPDIR": str(work / "tmp"), "TMP": str(work / "tmp"), "TEMP": str(work / "tmp"),
            "WOLFRAM_USERBASE": str(userbase),
            "WOLFRAMINIT": "-pwfile " + shlex.quote(str(args.license_file)),
        })
        libraries = ["/home/lixinchen/WG1/kira3/kira_install/lib",
                     "/home/lixinchen/WG1/kira3/kira_install/lib/x86_64-linux-gnu"]
        if env.get("LD_LIBRARY_PATH"):
            libraries.append(env["LD_LIBRARY_PATH"])
        env["LD_LIBRARY_PATH"] = ":".join(libraries)
        report["cpu_affinity"] = sorted(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else None
        report["executions"].append(execute(
            [str(args.wolfram), "-noprompt", "-script", str(work / "prepare.wls")],
            work, env, "absolute_boundaries",
        ))
        preparation = read_report(work / "prepare_report.json")
        report["checks"].extend(preparation["checks"])
        backend = verify_cpp_evidence(work)
        report["checks"].append({"name": "actual_cpp_shifted_absolute_boundaries", "passed": True, "evidence": backend})
        report["backend_evidence"] = backend
        config = json.loads((work / "config.json").read_text())
        report["numeric_configuration"] = config
        segments = []
        for dimension, epsilon_nodes in zip(config["dimensions"], config["amflow_epsilon_samples_by_dimension"]):
            for i, epsilon_am in enumerate(epsilon_nodes, 1):
                job = work / f"d{dimension}_eps_{i:03d}"
                job.mkdir()
                seed = work / f"seed_d{dimension}_{i:03d}.wl"
                shutil.copyfile(seed, job / "boundary")
                (job / "job.yaml").write_text(job_yaml(work / "as.wl", "s", "1", epsilon_am, "-1", "-2", config))
                report["executions"].append(execute(
                    [str(args.desolver), str(job / "job.yaml")], job, env, "desolver",
                ))
                if not (job / "solution").is_file():
                    raise RuntimeError(f"No transported solution for D{dimension}, sample {i}.")
                segments.append({"dimension": dimension, "sample_index": i,
                                 "physical_delta": config["physical_delta_samples"][i - 1],
                                 "amflow_epsilon": epsilon_am, "seed": str(seed),
                                 "start_s": "-1", "end_s": "-2", "solution": str(job / "solution")})
                report["completed_cpp_segments"] += 1
        (work / "manifest.json").write_text(json.dumps({"segments": segments}, indent=2) + "\n")
        report["executions"].append(execute(
            [str(args.wolfram), "-noprompt", "-script", str(work / "check.wls")],
            work, env, "independent_dimension_checks",
        ))
        mathematics = read_report(work / "mathematical_report.json")
        report["mathematical_evidence"] = mathematics
        report["checks"].extend(mathematics["checks"])
        report["actual_backend"] = "CPP auxiliary mass flow and standalone RegularRun"
        report["passed"] = True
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
