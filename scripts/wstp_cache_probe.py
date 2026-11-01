#!/usr/bin/env python3
"""H32: persistent official WSTP cache for eight identical validated short runs."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shlex
import shutil
import time

from absolute_boundary_probe import ORIGINAL
from solver_probes import copy_fixture_tree, execute, inside, read_report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--grid-report", type=Path)
    parser.add_argument("--wolfram", type=Path, default=Path("/usr/local/bin/WolframKernel"))
    parser.add_argument("--license-file", type=Path, default=Path("/home/ziyanghuang/.Wolfram/Licensing/mathpass"))
    args = parser.parse_args()
    root = args.root.resolve(strict=True)
    output = inside(root, args.output if args.output.is_absolute() else root / args.output)
    output.mkdir(parents=True, exist_ok=False)
    work = output / "work"
    scaffold = Path(__file__).resolve().parents[1]
    report = {"passed": False,
              "scope": "one official persistent CPP WSTP cache, eight identical H8 short transports",
              "checks": [], "executions": [],
              "limitations": ["Microbenchmark only; no production grid change or end-to-end speedup claim."]}
    started = time.monotonic()
    try:
        source = args.grid_report or root / "runs/bubble_grid_20261030_a/grid/report.json"
        source = inside(root, source if source.is_absolute() else root / source)
        read_report(source)
        source_work = source.parent / "work"
        cpp_link = ORIGINAL / "diffeq_solver/link"
        interface = ORIGINAL / "diffeq_solver/DESolver.m"
        for p in (args.wolfram, args.license_file, cpp_link, interface):
            if not p.is_file():
                raise RuntimeError(f"Required file missing: {p}")
        copy_fixture_tree(scaffold / "fixtures/wstp_cache", work)
        shutil.copyfile(scaffold / "fixtures/amflow_bubble/strict_desolver.wl", work / "strict_desolver.wl")
        shutil.copyfile(source_work / "eps_001/m1_s1/job.yaml", work / "source_job.yaml")
        (work / "tmp").mkdir()
        (work / "cpp_evidence").mkdir()
        userbase = work / "wolfram_userbase"
        (userbase / "ApplicationData/ProcessLink/Streams").mkdir(parents=True)
        env = dict(os.environ)
        env.update({k: "1" for k in (
            "OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"
        )})
        env.update({"HEP_CACHE_WORK": str(work), "HEP_CACHE_SOURCE_WORK": str(source_work),
                    "HEP_ORIGINAL_DESOLVER": str(interface), "HEP_ORIGINAL_CPP_LINK": str(cpp_link),
                    "HEP_CPP_EVIDENCE_DIR": str(work / "cpp_evidence"),
                    "TMPDIR": str(work / "tmp"), "TMP": str(work / "tmp"), "TEMP": str(work / "tmp"),
                    "WOLFRAM_USERBASE": str(userbase),
                    "WOLFRAMINIT": "-pwfile " + shlex.quote(str(args.license_file))})
        report["cpu_affinity"] = sorted(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else None
        report["mps_jobs_environment"] = env.get("MPS_JOBS")
        report["mps_jobs_policy"] = "Inherited unchanged; no hidden root-finder thread setting in this probe."
        report["source_grid_report"] = str(source)
        report["executions"].append(execute(
            [str(args.wolfram), "-noprompt", "-script", str(work / "run.wls")],
            work, env, "cached_wstp",
        ))
        mathematics = read_report(work / "mathematical_report.json")
        links = [json.loads(p.read_text()) for p in sorted((work / "cpp_evidence").glob("cpp_*.json"))]
        if len(links) != 1 or links[0].get("backend") != "CPP" or links[0].get("link_is_object") is not True:
            raise RuntimeError("Expected exactly one confirmed real CPP WSTP link.")
        report["mathematical_evidence"] = mathematics
        report["checks"].extend(mathematics["checks"])
        report["checks"].append({"name": "one_confirmed_cpp_link", "passed": True, "evidence": links})
        report["passed"] = all(check.get("passed") is True for check in report["checks"])
    except Exception as exc:
        report["error"] = f"{type(exc).__name__}: {exc}"
        partial = work / "mathematical_report.json"
        if partial.exists():
            try:
                report["mathematical_evidence"] = json.loads(partial.read_text())
            except (ValueError, OSError):
                pass
    report["elapsed_seconds"] = round(time.monotonic() - started, 6)
    (output / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({"passed": report["passed"], "report": str(output / "report.json")}))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
