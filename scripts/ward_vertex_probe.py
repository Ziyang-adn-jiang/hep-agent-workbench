#!/usr/bin/env python3
"""Two nontrivial on-shell Ward projections of the actual H6 vertex graph.

Invoke through the confined worker; all fresh Kira data lives in --output.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import time

from solver_probes import DEFAULT_FERMAT, DEFAULT_KIRA, DEFAULT_WOLFRAM, execute, inside, read_report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--h6-report", type=Path)
    parser.add_argument("--h6-generated", type=Path)
    parser.add_argument("--kira", type=Path, default=DEFAULT_KIRA)
    parser.add_argument("--fermat", type=Path, default=DEFAULT_FERMAT)
    parser.add_argument("--wolfram", type=Path, default=DEFAULT_WOLFRAM)
    args = parser.parse_args()
    root = args.root.resolve(strict=True)
    output = inside(root, args.output if args.output.is_absolute() else root / args.output)
    output.mkdir(parents=True, exist_ok=False)
    generated = output / "generated"
    generated.mkdir()
    report = {"passed": False, "executions": [], "checks": [],
              "scope": "Two nontrivial on-shell Ward projections of the same actual H6 photon-top QCD vertex",
              "limitations": [
                  "Two tested trace projections, not a proof that a complete projector basis or all gauge identities pass.",
                  "Bare on-shell electromagnetic vector current at one QCD loop, equal external masses, dimensional regularization, Feynman gluon gauge.",
                  "No electron current is used; no Ward relation or counterterm is inserted to force zero.",
              ]}
    started = time.monotonic()
    try:
        h6_report = inside(root, args.h6_report or root / "runs/one_loop_adapter_20261030_b/report.json")
        h6_generated = inside(root, args.h6_generated or h6_report.parent / "generated")
        read_report(h6_report)
        abiss = inside(root, root / "vendor/Abiss/Abiss.m")
        fixtures = Path(__file__).resolve().parents[1] / "fixtures/ward_vertex"
        for required in (abiss, args.kira, args.fermat, args.wolfram,
                         h6_generated / "loop_feynarts.m", fixtures / "generate.wls", fixtures / "check.wls"):
            if not required.is_file():
                raise RuntimeError(f"Missing required input: {required}")
        (generated / "input").mkdir()
        for name in ("kinematics.m", "integral_families.m"):
            shutil.copyfile(h6_generated / "input" / name, generated / "input" / name)
        tmp = output / "tmp"
        tmp.mkdir()
        env = dict(os.environ)
        env.update({key: "1" for key in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS",
                                        "NUMEXPR_NUM_THREADS", "VECLIB_MAXIMUM_THREADS")})
        env.update({"TMPDIR": str(tmp), "TMP": str(tmp), "TEMP": str(tmp),
                    "HEP_AGENT_ROOT": str(root), "HEP_PROBE_DIR": str(generated),
                    "HEP_ABISS_PATH": str(abiss), "HEP_WARD_H6_GENERATED": str(h6_generated),
                    "FERMATPATH": str(args.fermat)})
        kira_home = args.kira.resolve().parents[1]
        libs = [str(kira_home / "lib"), str(kira_home / "lib/x86_64-linux-gnu")]
        if env.get("LD_LIBRARY_PATH"):
            libs.append(env["LD_LIBRARY_PATH"])
        env["LD_LIBRARY_PATH"] = ":".join(libs)
        report["cpu_affinity"] = sorted(os.sched_getaffinity(0))
        report["inputs"] = {"h6_report": str(h6_report), "h6_generated": str(h6_generated)}
        report["executions"].append(execute(
            [str(args.wolfram), "-noinit", "-script", str(fixtures / "generate.wls")],
            generated, env, "ward_generate"))
        generation = read_report(generated / "generation_report.json")
        report["generation_evidence"] = generation
        report["checks"].extend(generation["checks"])
        for folder in generation["kira_work_directories"]:
            kira_work = inside(root, Path(folder))
            if not kira_work.is_relative_to(generated):
                raise RuntimeError("Fresh Ward Kira path escaped this experiment")
            report["executions"].append(execute([str(args.kira), "--parallel=1", "jobs.yaml"], kira_work, env, "kira_reduce"))
            report["executions"].append(execute([str(args.kira), "--parallel=1", "export.yaml"], kira_work, env, "kira_export"))
        report["executions"].append(execute(
            [str(args.wolfram), "-noinit", "-script", str(fixtures / "check.wls")],
            generated, env, "ward_check"))
        reduction = read_report(generated / "ward_report.json")
        report["ward_evidence"] = reduction
        report["checks"].extend(reduction["checks"])
        report["passed"] = True
    except Exception as exc:
        report["error"] = f"{type(exc).__name__}: {exc}"
        for name in ("generation_report.json", "ward_report.json"):
            partial = generated / name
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
