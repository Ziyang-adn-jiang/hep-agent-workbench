#!/usr/bin/env python3
"""Consume H6's actual vertex coefficients and H8's actual Euclidean AMFlow grid.

Run only through the confined worker. This executes one Wolfram analysis and
does not regenerate graphs, reduce integrals, or rerun AMFlow.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import time

from solver_probes import DEFAULT_WOLFRAM, execute, inside, read_report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--h6-report", type=Path)
    parser.add_argument("--h6-generated", type=Path)
    parser.add_argument("--grid-report", type=Path)
    parser.add_argument("--grid-work", type=Path)
    parser.add_argument("--wolfram", default=DEFAULT_WOLFRAM, type=Path)
    args = parser.parse_args()
    root = args.root.resolve(strict=True)
    output = inside(root, args.output if args.output.is_absolute() else root / args.output)
    output.mkdir(parents=True, exist_ok=False)
    work = output / "work"
    work.mkdir()
    report = {
        "passed": False,
        "scope": "H6 generated one-loop vertex coefficients assembled with H4/H8 actual AMFlow tadpole/bubble samples at nine Euclidean points",
        "executions": [], "checks": [],
        "limitations": [
            "All three assembly routes share the actual ABISS consumer coefficients; this is not an independent full-graph amplitude calculation.",
            "One bare ordered interference at fixed diagonal external colour, with initial spins averaged; no extra Nc or 2 Re factor.",
            "Euclidean analytic continuation only, not physical ttbar scattering, counterterms, or a cross section.",
        ],
    }
    started = time.monotonic()
    try:
        h6_report = inside(root, args.h6_report or root / "runs/one_loop_adapter_20261030_b/report.json")
        h6_generated = inside(root, args.h6_generated or h6_report.parent / "generated")
        grid_report = inside(root, args.grid_report or root / "runs/bubble_grid_20261030_a/grid/report.json")
        grid_work = inside(root, args.grid_work or grid_report.parent / "work")
        read_report(h6_report)
        read_report(h6_generated / "generation_report.json")
        read_report(h6_generated / "reduction_report.json")
        grid = read_report(grid_report)
        read_report(grid_work / "mathematical_report.json")
        if grid.get("actual_backend") != "CPP standalone RegularRun":
            raise RuntimeError("Expected the actual C++ grid, not a synthetic numerical fixture")
        manifest = json.loads((grid_work / "manifest.json").read_text())
        if len(manifest["points"]) != 9:
            raise RuntimeError("This bridge requires the accepted nine-point baseline grid")
        for point in manifest["points"]:
            for solution in point["solutions"]:
                if not inside(root, Path(solution)).is_file():
                    raise RuntimeError(f"Missing actual C++ solution: {solution}")
        fixture = Path(__file__).resolve().parents[1] / "fixtures/physics_bridge/check.wls"
        for required in (args.wolfram, fixture, h6_generated / "coefficients/dim4/Coefficients_1_1.m",
                         h6_generated / "coefficients/dim4/Masters.m"):
            if not required.is_file():
                raise RuntimeError(f"Missing required input: {required}")
        tmp = work / "tmp"
        tmp.mkdir()
        env = dict(os.environ)
        env.update({k: "1" for k in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS",
                                    "NUMEXPR_NUM_THREADS", "VECLIB_MAXIMUM_THREADS")})
        env.update({"HEP_AGENT_ROOT": str(root), "HEP_BRIDGE_WORK": str(work),
                    "HEP_BRIDGE_H6_GENERATED": str(h6_generated), "HEP_BRIDGE_GRID_WORK": str(grid_work),
                    "TMPDIR": str(tmp), "TMP": str(tmp), "TEMP": str(tmp)})
        report["inputs"] = {"h6_report": str(h6_report), "h6_generated": str(h6_generated),
                            "grid_report": str(grid_report), "grid_work": str(grid_work)}
        report["cpu_affinity"] = sorted(os.sched_getaffinity(0))
        report["executions"].append(execute(
            [str(args.wolfram), "-noinit", "-script", str(fixture)], work, env, "physics_bridge"))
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
