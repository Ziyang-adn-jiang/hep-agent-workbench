#!/usr/bin/env python3
"""Validate a real two-loop one-mass vacuum boundary against a Gamma oracle.

Use the confined JobRunner on CPU100 with a 600-second outer timeout. AMFlow's
SingleMass optimization remains enabled. Mathematical success and observation
of actual C++ transport are separate facts in the resulting report.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import time

from absolute_boundary_probe import ORIGINAL, verify_cpp_evidence
from solver_probes import copy_fixture_tree, execute, inside


def observe_backend(work: Path) -> dict:
    """Require positive C++ evidence if transport occurs; allow analytic endings."""
    completed = []
    for path in sorted((work / "cache").rglob("*.log.out")):
        if path.stat().st_size > 20_000_000:
            raise RuntimeError(f"Unexpectedly large probe log: {path}")
        content = path.read_text(errors="replace")
        if "Use traditional solver instead" in content or re.search(
            r'"?Solver"?\s*->\s*"?MMA"?', content
        ):
            raise RuntimeError(f"Unrequested Mathematica fallback detected: {path}")
        if "AMFlow: regular running finished" in content:
            completed.append(str(path))
    if completed:
        evidence = verify_cpp_evidence(work)
        return {"cpp_transport_observed": True, **evidence}
    links = [json.loads(p.read_text()) for p in sorted((work / "cpp_evidence").glob("cpp_*.json"))]
    return {
        "backend": "AMFlow analytic/recursive ending; no completed CPP transport observed",
        "cpp_transport_observed": False,
        "confirmed_link_initializations": links,
        "policy": "Link initialization alone is not counted as completed C++ transport. Correct analytic endings are allowed.",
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
    scaffold = Path(__file__).resolve().parents[1]
    report = {
        "passed": False,
        "scope": "nonfactorized two-loop one-mass vacuum absolute boundary and double-pole Laurent reconstruction",
        "checks": [], "executions": [],
        "limitations": [
            "Only one vacuum master at mass squared mu=1; no external kinematics.",
            "AMFlow SingleMass may reduce the original two-loop input to a one-loop recursive flow; this is not a full two-loop coupled-DE test.",
            "No ttbar amplitude, physical threshold continuation, or Ward identity is tested.",
            "A mathematical PASS does not imply C++ transport occurred; inspect cpp_transport_observed and backend_evidence.",
            "Twelve explicit epsilon nodes use the analytically known lowest power -2; this is not a generic pole-depth discovery algorithm.",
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
        copy_fixture_tree(scaffold / "fixtures/vacuum_sunset", work)
        shutil.copyfile(scaffold / "fixtures/amflow_bubble/strict_desolver.wl", work / "strict_desolver.wl")
        for name in ("cpp_evidence", "cache", "tmp"):
            (work / name).mkdir()
        userbase = work / "wolfram_userbase"
        (userbase / "ApplicationData/ProcessLink/Streams").mkdir(parents=True)
        env = dict(os.environ)
        env.update({k: "1" for k in (
            "OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"
        )})
        env.update({
            "TMPDIR": str(work / "tmp"), "TMP": str(work / "tmp"), "TEMP": str(work / "tmp"),
            "HEP_SUNSET_WORK": str(work), "HEP_AMFLOW_PACKAGE": str(package),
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
            work, env, "vacuum_sunset",
        ))
        mathematics = json.loads((work / "mathematical_report.json").read_text())
        report["mathematical_evidence"] = mathematics
        report["checks"].extend(mathematics.get("checks", []))
        if mathematics.get("passed") is not True:
            raise RuntimeError("Absolute values or Laurent reconstruction failed mathematical checks.")
        backend = observe_backend(work)
        report["backend_evidence"] = backend
        report["cpp_transport_observed"] = backend["cpp_transport_observed"]
        report["actual_backend"] = backend["backend"]
        if backend["cpp_transport_observed"]:
            report["checks"].append({"name": "actual_cpp_recursive_mass_flow", "passed": True,
                                     "evidence": backend})
        report["numeric_configuration"] = json.loads((work / "numeric_config.json").read_text())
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
