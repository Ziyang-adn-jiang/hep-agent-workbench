#!/usr/bin/env python3
"""Fixed-point bbbar recipe adapters; execute through the confined JobRunner.

Each workflow task owns a new output directory. Multi-phase scientific adapters
stay within that directory, so retry never mutates a verified upstream result.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
import time

from hep_agent.bbbar_recipe import BBbarInput, LABELS, SCOPE, STAGES, profile_contract
from hep_agent.native_recipe import NativeBBbarInput, native_profile_contract
from hep_agent.native_assembly import PROFILE as NATIVE_PROFILE, NATIVE_SCOPE
from hep_agent.paths import atomic_json
from solver_probes import execute, inside, read_report


def execute_native(argv, work, env, label, native_output, report_name, report):
    """Keep the native failure evidence when a scientific adapter exits nonzero."""
    try:
        record = execute(argv, work, env, label)
    except Exception:
        execution = work / (label + ".execution.json")
        if execution.is_file():
            report["executions"].append(json.loads(execution.read_text()))
        failure = {"phase": label, "reports": [], "log_tails": []}
        for path in (native_output / report_name, native_output / "work" / report_name):
            if path.is_file() and path.stat().st_size <= 512 * 1024:
                try:
                    actual = json.loads(path.read_text())
                except (ValueError, OSError):
                    continue
                failure["reports"].append({"path": str(path), "report": actual})
                evidence = actual.get("evidence", actual.get("mathematical_evidence", actual))
                for check in actual.get("checks", evidence.get("checks", [])):
                    report["checks"].append({"phase": label, **check} if isinstance(check, dict)
                                            else {"phase": label, "native_check": check})
        logs = [work / (label + ".stdout.log"), work / (label + ".stderr.log")]
        native_work = native_output / "work"
        if native_work.is_dir():
            logs.extend(sorted(native_work.glob("*.stderr.log"))[-2:])
            logs.extend(sorted(native_work.glob("*.stdout.log"))[-2:])
        for path in logs:
            if path.is_file():
                with path.open("rb") as stream:
                    stream.seek(max(0, path.stat().st_size - 4096))
                    tail = stream.read().decode("utf-8", errors="replace")
                failure["log_tails"].append({"path": str(path), "text": tail})
        report.setdefault("native_failures", []).append(failure)
        report["checks"].append({"name": label + " native adapter completed", "passed": False})
        raise
    report["executions"].append(record)
    return record


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--stage", choices=STAGES, required=True)
    for key in STAGES:
        parser.add_argument("--" + key.replace("_", "-") + "-report", type=Path)
    args = parser.parse_args()
    root = args.root.resolve(strict=True)
    code_root = Path(os.environ.get("HEP_CODE_ROOT", str(root))).resolve(strict=True)
    input_path = inside(root, args.input if args.input.is_absolute() else root / args.input)
    data = json.loads(input_path.read_text())
    is_native = data.get('profile_id') == NATIVE_PROFILE
    point = (NativeBBbarInput if is_native else BBbarInput).model_validate(data).parameters()
    contract = native_profile_contract() if is_native else profile_contract(point["profile_id"])
    if args.stage not in contract["stages"]:
        raise ValueError("This stage is not registered in the input profile version")
    output = inside(root, args.output if args.output.is_absolute() else root / args.output)
    upstream = {}
    for key in contract["dependencies"][args.stage]:
        path = getattr(args, key + "_report")
        if path is None:
            raise ValueError(f"Missing explicit {key} report")
        path = inside(root, path if path.is_absolute() else root / path)
        result = read_report(path)
        if result.get("canonical_input") != point or result.get("recipe_stage") != key:
            raise ValueError(f"{key} report belongs to different benchmark inputs or stage")
        upstream[key] = result
    output.mkdir(parents=True, exist_ok=False)
    work = output / "work"
    work.mkdir()
    started = time.monotonic()
    report = {"passed": False, "scope": LABELS[args.stage], "recipe_scope": NATIVE_SCOPE if is_native else SCOPE, "recipe_stage": args.stage,
              "canonical_input": point, "checks": [], "executions": [], "artifacts": {},
              "scientific_acceptance": False, "full_helicity_amplitude_available": False,
              "pending_capabilities": list(contract["pending"]), "cpu_affinity": sorted(os.sched_getaffinity(0)),
              "inputs": {key: str(getattr(args, key + "_report")) for key in upstream}}
    env = dict(os.environ)
    env.update(OMP_NUM_THREADS="1", MKL_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", NUMEXPR_NUM_THREADS="1")
    native_reports = []

    def progress(phase):
        atomic_json(work / "progress.json", {"stage": args.stage, "phase": phase,
                    "elapsed_seconds": time.monotonic() - started,
                    "completed_native_reports": [str(p) for p in native_reports]})

    def run(script, native_output, *, phase=None, flags=(), report_name="report.json"):
        label = phase or script.removesuffix(".py")
        progress(label)
        argv = [sys.executable, str(code_root / "scripts" / script), "--root", str(root),
                "--output", str(native_output), *map(str, flags)]
        execute_native(argv, work, env, label, native_output, report_name, report)
        path = native_output / report_name
        actual = read_report(path)
        native_reports.append(path)
        evidence = actual.get("evidence", actual.get("mathematical_evidence", actual))
        report["scope"] = evidence.get("scope", actual.get("scope", LABELS[args.stage]))
        for check in actual.get("checks", evidence.get("checks", [])):
            report["checks"].append({"phase": label, **check} if isinstance(check, dict)
                                    else {"phase": label, "native_check": check})
        report["checks"].append({"name": label + " native mathematical report passed", "passed": True})
        report["artifacts"]["native_report"] = str(path)
        report["result_summary"] = actual.get("result_summary", evidence.get("result_summary", {}))
        return actual

    def native(key):
        return inside(root, Path(upstream[key]["artifacts"]["native_report"]))

    try:
        directory = output / "native"
        if args.stage == "baseline":
            run("bbbar_baseline_probe.py", directory)
        elif args.stage == "reference":
            run("bbbar_se_reference_check.py", directory)
        elif args.stage == "selfenergy":
            for phase in ("generate", "born_check", "project"):
                run("bbbar_selfenergy.py", directory, phase="selfenergy_" + phase,
                    flags=["--stage", phase], report_name=phase + "_report.json")
            report["artifacts"]["generated_work"] = str(directory / "work")
        elif args.stage == "selfenergy_integral":
            source = inside(root, Path(upstream["selfenergy"]["artifacts"]["generated_work"]))
            run("bbbar_se_assemble.py", directory, flags=["--source", source])
        elif args.stage == "factored":
            run("bbbar_factored_crosscheck.py", directory, flags=["--baseline-report", native("baseline")])
        elif args.stage in {"ward_aa", "ward_neutral"}:
            script = "bbbar_se_ward.py" if args.stage == "ward_aa" else "bbbar_neutral_ward.py"
            for phase in ("generate", "check"):
                run(script, directory, phase=args.stage + "_" + phase,
                    flags=["--stage", phase], report_name=phase + "_report.json")
        elif args.stage == "ward_photon_bb":
            source = None
            for phase in ("generate", "project", "reduce", "numeric"):
                destination = directory / phase
                flags = ["--stage", phase]
                if source is not None:
                    flags.extend(["--source", source])
                run("bbbar_ward.py", destination, phase="photon_bb_" + phase,
                    flags=flags, report_name=phase + "_report.json")
                source = destination / "work"
            report["artifacts"]["generated_bottom_selfenergy_work"] = str(directory / "generate" / "work")
            report["artifacts"]["numeric_report"] = str(directory / "numeric" / "work" / "numeric_report.json")
            report["artifacts"]["bare_identity_report"] = str(directory / "reduce" / "work" / "reduce_report.json")
        elif args.stage == "ward_z_bb":
            se_source = inside(root, Path(upstream["ward_photon_bb"]["artifacts"]["generated_bottom_selfenergy_work"]))
            source = None
            for phase in ("generate", "project", "reduce"):
                destination = directory / phase
                flags = ["--stage", phase]
                if source is not None:
                    flags.extend(["--source", source])
                if phase == "project":
                    flags.extend(["--selfenergy-source", se_source])
                run("bbbar_zward.py", destination, phase="z_bb_" + phase,
                    flags=flags, report_name=phase + "_report.json")
                source = destination / "work"
            run("bbbar_zward_ct.py", directory / "ct_numeric", phase="z_bb_ct_numeric",
                flags=["--source", source, "--project-source", directory / "project" / "work"])
            report["artifacts"]["bare_identity_report"] = str(directory / "reduce" / "work" / "reduce_report.json")
            report["artifacts"]["numeric_report"] = str(directory / "ct_numeric" / "work" / "ct_numeric_report.json")
        elif args.stage == "ward_lepton":
            source = None
            for phase in ("generate", "project", "reduce"):
                destination = directory / phase
                flags = ["--stage", phase]
                if source is not None:
                    flags.extend(["--source", source])
                run("lepton_ward.py", destination, phase="lepton_" + phase,
                    flags=flags, report_name=phase + "_report.json")
                source = destination / "work"
            report["artifacts"]["exact_ward_report"] = str(directory / "reduce" / "work" / "reduce_report.json")
        elif args.stage in {"uv_qcd", "uv_ew"}:
            script = "bbbar_formfactor_probe.py" if args.stage == "uv_qcd" else "bbbar_ew_uv_probe.py"
            run(script, directory)
        elif args.stage == "ward_review":
            progress("assemble_actual_review_evidence")
            evidence = {key: {"report": str(getattr(args, key + "_report")),
                        "scope": value["scope"], "checks": value["checks"],
                        "native_reports": value["artifacts"]["native_reports"]}
                        for key, value in upstream.items()}
            report["checks"] = [{"name": key + " validated report and fixed input match", "passed": True}
                                for key in evidence]
            report["review_evidence"] = evidence
            report["human_review_required"] = True
            report["human_review_completed"] = False
            report["scope"] = "Reviewable evidence for the registered Ward and UV adapters; each adapter's actual kinematic scope and unresolved finite/helicity scopes remain explicit"
            report["result_summary"] = {"ward_review": {"verified_components": list(evidence),
                "pending_components": list(contract["pending"]), "human_decision": "awaiting Workflow task-review gate"}}
        elif args.stage == "combined":
            run("bbbar_combined_check.py", directory, flags=["--baseline-report", native("baseline"),
                "--factored-report", native("factored"),
                "--fresh-selfenergy-report", native("selfenergy_integral")])
        report["passed"] = True
        report["artifacts"]["native_reports"] = [str(p) for p in native_reports]
        progress("program_validation_complete")
    except Exception as exc:
        report["error"] = f"{type(exc).__name__}: {exc}"
        report["artifacts"]["native_reports"] = [str(p) for p in native_reports]
        progress("failed_inspect_saved_evidence")
    report["elapsed_seconds"] = time.monotonic() - started
    atomic_json(output / "report.json", report)
    print(json.dumps({"passed": report["passed"], "stage": args.stage, "report": str(output / "report.json")}))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
