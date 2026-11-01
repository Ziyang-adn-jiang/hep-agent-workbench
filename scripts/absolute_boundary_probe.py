#!/usr/bin/env python3
"""Real AMFlow absolute bubble boundary + finite-epsilon reconstruction probe.

Run through JobRunner: one CPU, 1800-second outer timeout. New scientific files
are confined below --root by that runner. No model interface is involved.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import shlex
import time

from solver_probes import copy_fixture_tree, execute, inside


ORIGINAL = Path("/home/ziyanghuang/ABISS/ABISS_beta-main/amflow-master-326bbb42")


def verify_cpp_evidence(work: Path) -> dict:
    links = [json.loads(p.read_text()) for p in sorted((work / "cpp_evidence").glob("cpp_*.json"))]
    if not links or any(r.get("backend") != "CPP" or r.get("link_is_object") is not True for r in links):
        raise RuntimeError("Missing confirmed C++ WSTP LinkObject evidence.")
    finished = []
    for path in sorted((work / "cache").rglob("*.log.out")):
        if path.stat().st_size > 20_000_000:
            raise RuntimeError(f"Unexpectedly large probe log: {path}")
        content = path.read_text(errors="replace")
        if "Use traditional solver instead" in content or re.search(r'"?Solver"?\s*->\s*"?MMA"?', content):
            raise RuntimeError(f"Mathematica fallback detected: {path}")
        if "AMFlow: regular running finished" in content:
            if "HEP_CPP_LINK_CONFIRMED" not in content:
                raise RuntimeError(f"Transport log lacks strict C++ link confirmation: {path}")
            if "AMFlow: Infinity solved" not in content:
                raise RuntimeError(f"Transport log lacks completed infinity boundary propagation: {path}")
            if not re.search(r'"?Solver"?\s*->\s*"?CPP"?', content):
                raise RuntimeError(f"Transport log lacks explicit CPP solver configuration: {path}")
            finished.append(str(path))
    if not finished:
        raise RuntimeError("No completed auxiliary-mass flow with confirmed C++ link was observed.")
    return {
        "backend": "CPP", "confirmed_links": links,
        "completed_auxiliary_mass_flow_logs": finished,
        "policy": "Strict LoadLink aborts on failure; successful infinity and regular transport logged in the same child.",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--amflow-package", type=Path)
    parser.add_argument("--original-desolver", type=Path, default=ORIGINAL / "diffeq_solver/DESolver.m")
    parser.add_argument("--cpp-link", type=Path, default=ORIGINAL / "diffeq_solver/link")
    parser.add_argument("--wolfram", type=Path, default=Path("/usr/local/bin/WolframKernel"))
    parser.add_argument("--license-file", type=Path, default=Path("/home/ziyanghuang/.Wolfram/Licensing/mathpass"))
    args = parser.parse_args()
    root = args.root.resolve(strict=True)
    output = inside(root, args.output if args.output.is_absolute() else root / args.output)
    output.mkdir(parents=True, exist_ok=False)
    work = output / "work"
    fixtures = Path(__file__).resolve().parents[1] / "fixtures/amflow_bubble"
    report = {
        "passed": False,
        "scope": "AMFlow2 absolute one-loop equal-mass bubble boundary and finite-epsilon reconstruction",
        "checks": [], "executions": [],
        "limitations": [
            "One-loop tadpole and bubble at the Euclidean point m^2=1, s=-1 only.",
            "No two-loop ttbar amplitude, physical threshold continuation, or Ward identity is tested.",
            "This verifies twelve sampled values and coefficients epsilon^-1 through epsilon^2 for this family only.",
        ],
    }
    started = time.monotonic()
    try:
        package = args.amflow_package or root / "vendor/amflow2_boundary/AMFlow.m"
        for path in (package, args.original_desolver, args.cpp_link, args.wolfram, args.license_file):
            if not path.is_file():
                raise RuntimeError(f"Required file unavailable: {path}")
        if not os.access(args.cpp_link, os.X_OK) or not os.access(args.wolfram, os.X_OK):
            raise RuntimeError("C++ link or Wolfram executable is not executable.")
        copy_fixture_tree(fixtures, work)
        (work / "cpp_evidence").mkdir()
        (work / "cache").mkdir()
        (work / "tmp").mkdir()
        userbase = work / "wolfram_userbase"
        (userbase / "ApplicationData/ProcessLink/Streams").mkdir(parents=True)
        env = dict(os.environ)
        env.update({k: "1" for k in (
            "OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"
        )})
        env.update({
            "TMPDIR": str(work / "tmp"), "TMP": str(work / "tmp"), "TEMP": str(work / "tmp"),
            "HEP_BOUNDARY_WORK": str(work), "HEP_AMFLOW_PACKAGE": str(package),
            "HEP_WOLFRAM_KERNEL": str(args.wolfram),
            "HEP_ORIGINAL_DESOLVER": str(args.original_desolver),
            "HEP_ORIGINAL_CPP_LINK": str(args.cpp_link),
            "HEP_CPP_EVIDENCE_DIR": str(work / "cpp_evidence"),
            "WOLFRAM_USERBASE": str(userbase),
            "WOLFRAMINIT": "-pwfile " + shlex.quote(str(args.license_file)),
        })
        libraries = ["/home/lixinchen/WG1/kira3/kira_install/lib",
                     "/home/lixinchen/WG1/kira3/kira_install/lib/x86_64-linux-gnu"]
        if env.get("LD_LIBRARY_PATH"):
            libraries.append(env["LD_LIBRARY_PATH"])
        env["LD_LIBRARY_PATH"] = ":".join(libraries)
        report["cpu_affinity"] = sorted(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else None
        report["package"] = str(package)
        report["license_file_read_only"] = str(args.license_file)
        report["executions"].append(execute(
            [str(args.wolfram), "-noprompt", "-script", str(work / "run.wls")],
            work, env, "absolute_boundary",
        ))
        mathematics = json.loads((work / "mathematical_report.json").read_text())
        report["mathematical_evidence"] = mathematics
        if mathematics.get("passed") is not True:
            raise RuntimeError("Absolute values or Laurent reconstruction failed mathematical checks.")
        report["checks"].extend(mathematics["checks"])
        backend = verify_cpp_evidence(work)
        report["checks"].append({"name": "actual_cpp_auxiliary_mass_flow",
                                  "passed": True, "evidence": backend})
        report["numeric_configuration"] = json.loads((work / "numeric_config.json").read_text())
        report["actual_backend"] = "CPP"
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
