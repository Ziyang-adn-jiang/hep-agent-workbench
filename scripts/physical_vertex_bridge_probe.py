#!/usr/bin/env python3
"""H23: H6 bare vertex assembled from H11 physical-sheet AMFlow samples."""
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
    parser.add_argument("--threshold-report", type=Path)
    parser.add_argument("--threshold-work", type=Path)
    parser.add_argument("--wolfram", type=Path, default=DEFAULT_WOLFRAM)
    args = parser.parse_args()
    root = args.root.resolve(strict=True)
    output = inside(root, args.output if args.output.is_absolute() else root / args.output)
    output.mkdir(parents=True, exist_ok=False)
    work = output / "work"
    work.mkdir()
    report = {"passed": False, "executions": [], "checks": [],
              "scope": "Same H6 bare ordered vertex interference at physical s=5,m^2=1,t=-3/2, with independently checked positive-epsilon MI orders",
              "limitations": [
                  "All assembly routes share the actual H6 ABISS consumer coefficients; no independent complete amplitude calculation is claimed.",
                  "One bare graph, fixed diagonal color, no extra Nc or 2 Re, no UV renormalization or IR subtraction.",
                  "One physical kinematic point and the existing explicitly selected H11 upper sheet.",
              ]}
    started = time.monotonic()
    try:
        h6_report = inside(root, args.h6_report or root / "runs/one_loop_adapter_20261030_b/report.json")
        h6 = inside(root, args.h6_generated or h6_report.parent / "generated")
        threshold_report = inside(root, args.threshold_report or root / "runs/bubble_threshold_20261030_a/threshold/report.json")
        threshold = inside(root, args.threshold_work or threshold_report.parent / "work")
        read_report(h6_report)
        read_report(h6 / "generation_report.json")
        read_report(h6 / "reduction_report.json")
        accepted = read_report(threshold_report)
        read_report(threshold / "mathematical_report.json")
        if accepted.get("actual_backend") != "CPP standalone RegularRun":
            raise RuntimeError("Require the actual accepted C++ threshold data")
        manifest = json.loads((threshold / "manifest.json").read_text())
        if len(manifest["upper_solutions"]) != 12:
            raise RuntimeError("Require the original twelve physical-sheet epsilon samples")
        for path in manifest["upper_solutions"]:
            if not inside(root, Path(path)).is_file():
                raise RuntimeError(f"Missing actual physical-sheet sample: {path}")
        fixture = Path(__file__).resolve().parents[1] / "fixtures/physical_vertex_bridge/check.wls"
        tmp = work / "tmp"
        tmp.mkdir()
        env = dict(os.environ)
        env.update({key: "1" for key in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS",
                                        "NUMEXPR_NUM_THREADS", "VECLIB_MAXIMUM_THREADS")})
        env.update({"HEP_PHYSICAL_WORK": str(work), "HEP_PHYSICAL_H6": str(h6),
                    "HEP_PHYSICAL_THRESHOLD": str(threshold), "TMPDIR": str(tmp), "TMP": str(tmp), "TEMP": str(tmp)})
        report["inputs"] = {"h6_report": str(h6_report), "h6_generated": str(h6),
                            "threshold_report": str(threshold_report), "threshold_work": str(threshold)}
        report["cpu_affinity"] = sorted(os.sched_getaffinity(0))
        report["executions"].append(execute(
            [str(args.wolfram), "-noinit", "-script", str(fixture)], work, env, "physical_bridge"))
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
