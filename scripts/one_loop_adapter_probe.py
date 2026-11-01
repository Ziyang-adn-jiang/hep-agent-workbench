#!/usr/bin/env python3
"""Real ABISS-generated ttbar photon QCD vertex -> native Kira export/reduction.

Run through the confined worker. This script does not alter the original tool
installations, create model API clients, or launch production calculations.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import time

from solver_probes import DEFAULT_FERMAT, DEFAULT_KIRA, DEFAULT_WOLFRAM
from solver_probes import execute, inside, read_report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--kira", type=Path, default=DEFAULT_KIRA)
    parser.add_argument("--fermat", type=Path, default=DEFAULT_FERMAT)
    parser.add_argument("--wolfram", type=Path, default=DEFAULT_WOLFRAM)
    args = parser.parse_args()
    root = args.root.resolve(strict=True)
    output = inside(root, args.output if args.output.is_absolute() else root / args.output)
    output.mkdir(parents=True, exist_ok=False)
    generated = output / "generated"
    generated.mkdir()
    fixtures = Path(__file__).resolve().parents[1] / "fixtures/one_loop_adapter"
    report = {
        "passed": False,
        "scope": "one real photon-mediated ttbar QCD vertex graph: ABISS generation, exact integral-export roundtrip, Kira reduction, native ABISS rule re-import",
        "executions": [],
        "checks": [],
        "limitations": [
            "Fixed diagonal external colour, one bare vertex graph, photon Born interference only.",
            "No complete one-loop or two-loop amplitude, counterterms, UV/IR cancellation, or cross-section validation.",
            "Kira closure is an adapter check, not an independent numerical validation of every IBP rule.",
        ],
    }
    start = time.monotonic()
    try:
        abiss = inside(root, root / "vendor/Abiss/Abiss.m")
        for required in (args.kira, args.fermat, args.wolfram, abiss,
                         fixtures / "generate.wls", fixtures / "check_reduction.wls"):
            if not required.is_file():
                raise RuntimeError(f"Missing required input: {required}")
        env = dict(os.environ)
        env.update({key: "1" for key in (
            "OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS",
            "NUMEXPR_NUM_THREADS", "VECLIB_MAXIMUM_THREADS",
        )})
        tmp = output / "tmp"
        tmp.mkdir()
        env.update({"TMPDIR": str(tmp), "TMP": str(tmp), "TEMP": str(tmp),
                    "HEP_AGENT_ROOT": str(root), "HEP_PROBE_DIR": str(generated),
                    "HEP_ABISS_PATH": str(abiss), "FERMATPATH": str(args.fermat)})
        kira_home = args.kira.resolve().parents[1]
        libraries = [str(kira_home / "lib"), str(kira_home / "lib/x86_64-linux-gnu")]
        if env.get("LD_LIBRARY_PATH"):
            libraries.append(env["LD_LIBRARY_PATH"])
        env["LD_LIBRARY_PATH"] = ":".join(libraries)
        report["cpu_affinity"] = sorted(os.sched_getaffinity(0))
        report["executions"].append(execute(
            [str(args.wolfram), "-noinit", "-script", str(fixtures / "generate.wls")],
            generated, env, "abiss_generate",
        ))
        generation = read_report(generated / "generation_report.json")
        report["checks"].append({"name": "real_graph_native_export_and_exact_roundtrip",
                                 "passed": True, "evidence": generation})
        folders = generation.get("kira_work_directories", [])
        if len(folders) != 1:
            raise RuntimeError("The selected single graph must export one concrete Kira family")
        for folder in folders:
            kira_work = inside(root, Path(folder))
            if not kira_work.is_relative_to(generated):
                raise RuntimeError("Generated Kira path escaped this fresh experiment")
            report["executions"].append(execute(
                [str(args.kira), "--parallel=1", "jobs.yaml"], kira_work, env, "kira_reduce"
            ))
            report["executions"].append(execute(
                [str(args.kira), "--parallel=1", "export.yaml"], kira_work, env, "kira_export"
            ))
        report["executions"].append(execute(
            [str(args.wolfram), "-noinit", "-script", str(fixtures / "check_reduction.wls")],
            generated, env, "abiss_import",
        ))
        reduction = read_report(generated / "reduction_report.json")
        report["checks"].append({"name": "actual_kira_reduction_native_import_and_closure",
                                 "passed": True, "evidence": reduction})
        report["passed"] = True
    except Exception as exc:
        report["error"] = f"{type(exc).__name__}: {exc}"
    report["elapsed_seconds"] = round(time.monotonic() - start, 6)
    (output / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({"passed": report["passed"], "report": str(output / "report.json")}))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
