#!/usr/bin/env python3
"""Independent Clifford/4x4-matrix audit of saved H15 traces and controls."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import time

from solver_probes import DEFAULT_WOLFRAM, execute, inside, read_report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--ward-report", type=Path)
    parser.add_argument("--ward-generated", type=Path)
    parser.add_argument("--wolfram", type=Path, default=DEFAULT_WOLFRAM)
    args = parser.parse_args()
    root = args.root.resolve(strict=True)
    output = inside(root, args.output if args.output.is_absolute() else root / args.output)
    output.mkdir(parents=True, exist_ok=False)
    work = output / "work"
    work.mkdir()
    report = {"passed": False, "executions": [], "checks": [],
              "scope": "Independent generic Clifford formulas and explicit 4x4 gamma evaluation of the saved actual H15 trace, plus physical-dimension negative controls",
              "limitations": [
                  "The 4x4 gamma comparison is at d=4; generic-d comparison uses two analytically derived projected numerator formulas.",
                  "Two projections of one on-shell vector-current graph, not completeness of all Ward identities.",
                  "Reads H15 outputs without altering or replacing their original numerator or reduction.",
              ]}
    started = time.monotonic()
    try:
        source_report = inside(root, args.ward_report or root / "runs/ward_vertex_20261030_b/report.json")
        source = inside(root, args.ward_generated or source_report.parent / "generated")
        read_report(source_report)
        for name in ("correct_scalar", "correct_slash_p1", "wrong_scalar", "wrong_slash_p1"):
            if not (source / f"{name}_trace_diagnostic.wl").is_file():
                raise RuntimeError(f"Missing actual saved trace: {name}")
        fixture = Path(__file__).resolve().parents[1] / "fixtures/ward_clifford/check.wls"
        tmp = work / "tmp"
        tmp.mkdir()
        env = dict(os.environ)
        env.update({k: "1" for k in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS",
                                    "NUMEXPR_NUM_THREADS", "VECLIB_MAXIMUM_THREADS")})
        env.update({"HEP_CLIFFORD_WORK": str(work), "HEP_CLIFFORD_SOURCE": str(source),
                    "TMPDIR": str(tmp), "TMP": str(tmp), "TEMP": str(tmp)})
        report["inputs"] = {"ward_report": str(source_report), "ward_generated": str(source)}
        report["cpu_affinity"] = sorted(os.sched_getaffinity(0))
        report["executions"].append(execute(
            [str(args.wolfram), "-noinit", "-script", str(fixture)], work, env, "ward_clifford"))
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
