#!/usr/bin/env python3
"""H27: independently check the actual H6 triangle rule using real AMFlow data."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shlex
import time

from solver_probes import copy_fixture_tree, execute, inside, read_report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--seed-report", type=Path)
    parser.add_argument("--reduction-report", type=Path)
    parser.add_argument("--wolfram", type=Path, default=Path("/usr/local/bin/WolframKernel"))
    parser.add_argument("--license-file", type=Path, default=Path("/home/ziyanghuang/.Wolfram/Licensing/mathpass"))
    args = parser.parse_args()
    root = args.root.resolve(strict=True)
    output = inside(root, args.output if args.output.is_absolute() else root / args.output)
    output.mkdir(parents=True, exist_ok=False)
    work = output / "work"
    report = {
        "passed": False,
        "scope": "actual H6 on-shell scalar triangle Kira rule versus independent Euclidean parameter integrals",
        "checks": [], "executions": [], "new_kira_jobs": 0, "new_amflow_jobs": 0,
        "limitations": [
            "One scalar triangle relation at s=-1, m^2=1; not every H6 target or the complete graph numerator.",
            "The radial parameter factor is analytically continued before using positive epsilon samples.",
            "No physical-sheet, full amplitude, counterterm, or observable validation is claimed.",
        ],
    }
    started = time.monotonic()
    try:
        seed = args.seed_report or root / "runs/absolute_boundary_20261030_c/boundary/report.json"
        reduction = args.reduction_report or root / "runs/one_loop_adapter_20261030_b/generated/reduction_report.json"
        seed = inside(root, seed if seed.is_absolute() else root / seed)
        reduction = inside(root, reduction if reduction.is_absolute() else root / reduction)
        seed_evidence = read_report(seed)
        reduction_evidence = read_report(reduction)
        if seed_evidence.get("actual_backend") != "CPP":
            raise RuntimeError("The boundary report must confirm actual CPP execution.")
        for rule in reduction_evidence.get("rule_files", []):
            inside(root, Path(rule).resolve(strict=True))
        if not args.wolfram.is_file() or not os.access(args.wolfram, os.X_OK):
            raise RuntimeError("Wolfram executable unavailable.")
        if not args.license_file.is_file():
            raise RuntimeError("The configured read-only license file is unavailable.")
        copy_fixture_tree(Path(__file__).resolve().parents[1] / "fixtures/triangle_rule", work)
        (work / "tmp").mkdir()
        userbase = work / "wolfram_userbase"
        (userbase / "ApplicationData/ProcessLink/Streams").mkdir(parents=True)
        env = dict(os.environ)
        env.update({k: "1" for k in (
            "OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"
        )})
        env.update({
            "HEP_TRIANGLE_WORK": str(work), "HEP_TRIANGLE_SEED_REPORT": str(seed),
            "HEP_TRIANGLE_REDUCTION_REPORT": str(reduction),
            "TMPDIR": str(work / "tmp"), "TMP": str(work / "tmp"), "TEMP": str(work / "tmp"),
            "WOLFRAM_USERBASE": str(userbase),
            "WOLFRAMINIT": "-pwfile " + shlex.quote(str(args.license_file)),
        })
        report["sources"] = {"actual_cpp_boundary_report": str(seed), "actual_kira_reduction_report": str(reduction)}
        report["cpu_affinity"] = sorted(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else None
        report["executions"].append(execute(
            [str(args.wolfram), "-noprompt", "-script", str(work / "check.wls")],
            work, env, "triangle_rule",
        ))
        mathematics = read_report(work / "mathematical_report.json")
        report["mathematical_evidence"] = mathematics
        report["checks"].extend(mathematics["checks"])
        report["passed"] = True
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
