#!/usr/bin/env python3
"""Parameterized real ttbar demonstration; run only through confined JobRunner.

One bare QCD photon-top vertex, not the complete one-loop amplitude. Scientific
parameters drive both the C++ endpoint and the freshly generated consumer.
"""
from __future__ import annotations

import argparse
from fractions import Fraction
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import sys
import time

from solver_probes import copy_fixture_tree, execute, inside, read_report
from bubble_grid_probe import atomic_json, reusable_edge
from bubble_threshold_probe import DESOLVER, yaml_job

STAGES = ("born", "vertex", "ward", "boundary", "transport", "assembly")
NUMERIC = re.compile(r"[+-]?(?:(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?|\d+/[1-9]\d*)\Z")
SCOPE = "Parameterized stable on-shell e- e+ -> ttbar: Born and one bare photon-mediated QCD vertex"


def point_input(path: Path) -> dict:
    raw = json.loads(path.read_text())
    defaults = {"sqrt_s_GeV": "500", "cos_theta": "1/3", "mt_GeV": "172.69"}
    values, shown = {}, {}
    for name, default in defaults.items():
        value = raw.get(name, default)
        if not isinstance(value, str) or len(value) > 80 or not NUMERIC.fullmatch(value):
            raise ValueError(f"{name} must be an exact decimal or rational string")
        values[name] = Fraction(value)
        shown[name] = value
    target = raw.get("target_digits", 15)
    if isinstance(target, bool) or target != 15:
        raise ValueError("This validated profile supports target_digits=15 only")
    shown["target_digits"] = 15
    energy, mass, cosine = (values[k] for k in ("sqrt_s_GeV", "mt_GeV", "cos_theta"))
    if energy <= 0 or mass <= 0 or not -1 <= cosine <= 1:
        raise ValueError("Require positive energy/mass and -1<=cos_theta<=1")
    if energy == Fraction(227969, 2500):
        raise ValueError("The zero-width Born profile excludes the exact Z pole")
    normalized_s = (energy / mass) ** 2
    if not Fraction(401, 100) <= normalized_s <= 100:
        raise ValueError("This first profile requires 4.01 <= (sqrt_s/mt)^2 <= 100")
    return {"input": shown, "exact": {"sqrt_s": str(energy), "mass": str(mass),
            "s": str(energy ** 2), "cosine": str(cosine), "normalized_s": str(normalized_s)}}


def checked_upstream(root: Path, path: Path | None, point: dict, label: str) -> dict:
    if path is None:
        raise ValueError(f"--{label}-report is required")
    result = read_report(inside(root, path))
    if result.get("canonical_point") != point:
        raise ValueError(f"{label} report belongs to different physical input")
    return result


def make_environment(root: Path, work: Path, license_file: Path) -> dict:
    env = dict(os.environ)
    for key in ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS",
                "NUMEXPR_NUM_THREADS", "VECLIB_MAXIMUM_THREADS", "MPS_JOBS"):
        env[key] = "1"
    tmp = work / "tmp"
    tmp.mkdir()
    userbase = work / "wolfram_userbase"
    (userbase / "ApplicationData/ProcessLink/Streams").mkdir(parents=True)
    env.update({"HEP_AGENT_ROOT": str(root), "HEP_WEB_WORK": str(work),
                "HEP_ABISS_PATH": str(root / "vendor/Abiss/Abiss.m"),
                "TMPDIR": str(tmp), "TMP": str(tmp), "TEMP": str(tmp),
                "WOLFRAM_USERBASE": str(userbase),
                "WOLFRAMINIT": "-pwfile " + shlex.quote(str(license_file))})
    return env


def transport(args, root, output, work, point, env, report, upstream, run):
    seed = inside(root, Path(upstream["artifacts"]["seed_report"]))
    if read_report(seed).get("actual_backend") != "CPP":
        raise ValueError("Boundary provenance does not establish actual CPP")
    env["HEP_WEB_SEED_REPORT"] = str(seed)
    run("prepare_transport.wls", "prepare")
    preparation = read_report(work / "prepare_report.json")
    config = json.loads((work / "config.json").read_text())
    if len(config["epsilon_samples"]) != 12:
        raise ValueError("The web scientific profile requires all twelve real boundary nodes")
    end = point["exact"]["normalized_s"]
    route = ["-1", "-1+1*I", end + "+1*I", end]
    solver = args.desolver.resolve(strict=True)
    stat = solver.stat()
    package = solver.parent.parent / "AMFlow.m"
    package_version = next((line.strip() for line in package.read_text().splitlines()
                            if line.startswith("$PackageInfo = ")), None) if package.is_file() else None
    files = ["as.wl", "config.wl", "common.wls", "prepare_transport.wls", "check_transport.wls"]
    files += [f"seed_{i:03d}.wl" for i in range(1, 13)]
    contract = {"schema": 1, "canonical_point": point, "route": route,
                "numeric_configuration": config, "master_order": preparation["master_order"],
                "seed_report": str(seed), "dimension": "4-2 epsilon", "mass_squared": "1",
                "normalization": "d^Dq/(i pi^(D/2)); physical mu_R=mt",
                "run_settings": {"job": "RegularRun", "rationalize_pre": 100,
                                  "run_length": 1000, "threads": 1, "MPS_JOBS": "1"},
                "solver_compatibility_fields": {"path": str(solver), "size": stat.st_size,
                    "mtime_ns": stat.st_mtime_ns, "upstream_package_declaration": package_version,
                    "limitation": "Ordinary compatibility metadata, not cryptographic build identity"},
                "input_contents": {name: (work / name).read_text() for name in files},
                "launcher_contents": Path(__file__).read_text(),
                "helper_contents": {name: (Path(__file__).parent / name).read_text()
                                    for name in ("bubble_grid_probe.py", "bubble_threshold_probe.py", "solver_probes.py")}}
    atomic_json(work / "resume_contract.json", contract)
    old_work = None
    if args.resume_from:
        previous = inside(root, args.resume_from)
        old_contract = previous / "work/resume_contract.json"
        report["resume_request"] = {"from": str(previous), "mode": "checking"}
        if not old_contract.exists():
            report["resume_request"].update(mode="fresh", reason="previous_attempt_has_no_resume_contract")
        else:
            old = json.loads(old_contract.read_text())
            if old != contract:
                differences = sorted(k for k in set(old) | set(contract) if old.get(k) != contract.get(k))
                report["resume_request"].update(mode="rejected", different_fields=differences)
                raise ValueError("Incompatible numerical continuation: " + ", ".join(differences))
            report["resume_request"]["mode"] = "compatible_reuse"
            old_work = previous / "work"
    report.update(new_cpp_calls=0, reused_edges=0, total_edges=36)
    solutions = []
    for index, epsilon in enumerate(config["epsilon_samples"], 1):
        sample = work / f"eps_{index:03d}"
        sample.mkdir()
        boundary = work / f"seed_{index:03d}.wl"
        for segment, (begin, finish) in enumerate(zip(route, route[1:]), 1):
            job = sample / f"segment_{segment:02d}"
            job.mkdir()
            shutil.copyfile(boundary, job / "boundary")
            (job / "job.yaml").write_text(yaml_job(work / "as.wl", begin, finish, epsilon, config))
            descriptor = {"epsilon_index": index, "epsilon": epsilon, "segment": segment,
                          "start": begin, "end": finish, "matrix": "as.wl", "mass_squared": "1",
                          "numeric_configuration": config, "run_settings": contract["run_settings"]}
            boundary_text = (job / "boundary").read_text()
            old_job = old_work / sample.name / job.name if old_work else None
            reuse = old_job is not None and reusable_edge(old_job, descriptor, boundary_text)
            if reuse:
                for name in ("solution", "desolver.execution.json", "desolver.stdout.log", "desolver.stderr.log"):
                    if (old_job / name).is_file():
                        shutil.copyfile(old_job / name, job / name)
                report["reused_edges"] += 1
            else:
                report["new_cpp_calls"] += 1
                report["executions"].append(execute([str(solver), str(job / "job.yaml")], job, env, "desolver"))
            solution = (job / "solution").read_text()
            if not solution.strip():
                raise RuntimeError("C++ returned an empty solution")
            atomic_json(job / "completion.json", {"schema": 1, "passed": True, "exit_code": 0,
                        "edge": descriptor, "boundary_text": boundary_text, "solution_text": solution,
                        "reused_from": str(old_job) if reuse else None,
                        "meaning": "Completed CPP segment; independent physical oracle is checked after all samples"})
            boundary = job / "solution"
            atomic_json(work / "progress.json", {"phase": "cpp_physical_transport", "epsilon_index": index,
                         "completed_edges": (index - 1) * 3 + segment, "total_edges": 36,
                         "new_cpp_calls": report["new_cpp_calls"], "reused_edges": report["reused_edges"]})
            atomic_json(output / "report.json", report)
        solutions.append(str(boundary))
    atomic_json(work / "manifest.json", {"upper_solutions": solutions, "route": route,
                "seed_report": str(seed), "physical_endpoint": end, "mass_squared": "1"})
    run("check_transport.wls", "physical_oracle")
    math = read_report(work / "mathematical_report.json")
    report["checks"].extend(math["checks"])
    report["mathematical_evidence"] = math
    report["numeric_configuration"] = config
    report["actual_backend"] = "CPP standalone RegularRun"
    report["result_summary"].update(kinematics=math["kinematics"], transport={
        "new_cpp_calls": report["new_cpp_calls"], "reused_edges": report["reused_edges"],
        "total_edges": 36, "endpoint_s_over_mt2": end, "sheet": "+i0 upper contour"})
    report["artifacts"].update(work=str(work), values=str(work / "transport_values.wl"),
                               mathematical_report=str(work / "mathematical_report.json"))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--stage", choices=STAGES, required=True)
    parser.add_argument("--output", type=Path, required=True)
    for stage in STAGES[:-1]:
        parser.add_argument(f"--{stage}-report", type=Path)
    parser.add_argument("--resume-from", type=Path)
    parser.add_argument("--seed-report", type=Path)
    parser.add_argument("--desolver", type=Path, default=DESOLVER)
    parser.add_argument("--wolfram", type=Path, default=Path("/usr/local/bin/WolframKernel"))
    parser.add_argument("--license-file", type=Path, default=Path("/home/ziyanghuang/.Wolfram/Licensing/mathpass"))
    args = parser.parse_args()
    root = args.root.resolve(strict=True)
    output = inside(root, args.output if args.output.is_absolute() else root / args.output)
    output.mkdir(parents=True, exist_ok=False)
    source = Path(__file__).resolve().parents[1]
    work = output / "work"
    copy_fixture_tree(source / "fixtures/web_ttbar", work)
    began = time.monotonic()
    report = {"passed": False, "scope": SCOPE + ": " + args.stage, "stage": args.stage,
              "checks": [], "executions": [], "artifacts": {}, "result_summary": {},
              "limitations": ["One bare QCD photon-top vertex; no complete one-loop or two-loop amplitude, counterterms, or cross section.",
                 "Born contains gamma/Z and colour sum; vertex is photon ordered interference at fixed diagonal colour. These are distinct displayed quantities.",
                 "Stable on-shell top, massless electron, real electroweak parameters, mu_R=mt; 4.01<=s/mt^2<=100.",
                 "The user-defined upper contour chooses the physical sheet; automatic segment subdivision does not select the sheet."]}
    try:
        point = point_input(inside(root, args.input))
        report.update(input=point["input"], canonical_point=point)
        report["result_summary"]["input"] = point["input"]
        atomic_json(work / "point.json", point)
        env = make_environment(root, work, args.license_file)
        report["thread_environment"] = {key: env[key] for key in ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "MPS_JOBS")}
        report["cpu_affinity"] = sorted(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else None

        def run(script, label):
            report["executions"].append(execute([str(args.wolfram), "-noinit", "-script", str(work / script)], work, env, label))

        def upstream(label):
            value = checked_upstream(root, getattr(args, label + "_report"), point, label)
            report["result_summary"].update(value.get("result_summary", {}))
            return value

        if args.stage == "born":
            tool = output / "tool"
            tool.mkdir()
            env["HEP_PROBE_DIR"] = str(tool)
            report["executions"].append(execute([str(args.wolfram), "-noinit", "-script", str(source / "fixtures/ew_born_probe.wls")], tool, env, "abiss_born"))
            native = read_report(tool / "report.json")
            report["checks"].append({"name": "fresh_ABISS_gamma_Z_generation_and_existing_controls", "passed": True, "evidence": str(tool / "report.json")})
            env["HEP_WEB_BORN"] = str(tool)
            run("born_point.wls", "requested_point")
            math = read_report(work / "born_point_report.json")
            report["checks"].extend(math["checks"])
            report["result_summary"].update(kinematics=math["kinematics"], born=math["born"])
            report["artifacts"].update(native_report=str(tool / "report.json"), generated=str(tool),
                                       mathematical_report=str(work / "born_point_report.json"))
        elif args.stage == "vertex":
            upstream("born")
            tool = output / "tool"
            report["executions"].append(execute([sys.executable, str(source / "scripts/one_loop_adapter_probe.py"), "--root", str(root), "--output", str(tool)], work, env, "vertex_adapter"))
            native = read_report(tool / "report.json")
            report["checks"].extend(native["checks"])
            report["result_summary"]["vertex"] = {"scope": native["scope"], "status": "symbolic_coefficients_generated"}
            report["artifacts"].update(native_report=str(tool / "report.json"), generated=str(tool / "generated"))
        elif args.stage == "ward":
            vertex = upstream("vertex")
            tool = output / "tool"
            report["executions"].append(execute([sys.executable, str(source / "scripts/ward_vertex_probe.py"), "--root", str(root), "--output", str(tool),
                "--h6-report", vertex["artifacts"]["native_report"], "--h6-generated", vertex["artifacts"]["generated"]], work, env, "ward_adapter"))
            native = read_report(tool / "report.json")
            report["checks"].extend(native["checks"])
            evidence = native["ward_evidence"]
            report["result_summary"]["ward"] = {key: evidence[key] for key in ("scope", "cases", "checks", "conditions", "counterterm_scope")}
            report["artifacts"].update(native_report=str(tool / "report.json"), generated=str(tool / "generated"))
        elif args.stage == "boundary":
            upstream("ward")
            seed = inside(root, args.seed_report or root / "runs/absolute_boundary_20261030_c/boundary/report.json")
            native = read_report(seed)
            if native.get("actual_backend") != "CPP":
                raise ValueError("Reused boundary did not establish actual CPP execution")
            for name in ("absolute_samples.wl", "numeric_config.wl"):
                if not (seed.parent / "work" / name).is_file():
                    raise ValueError("Missing actual Euclidean seed data")
            report["checks"].append({"name": "confirmed_actual_CPP_Euclidean_seed_available", "passed": True, "evidence": str(seed)})
            report.update(reused_boundary=True, actual_backend="CPP (previous accepted absolute-boundary run)")
            report["result_summary"]["boundary"] = {"reused": True, "source_report": str(seed), "s_over_mt2": "-1", "mass_squared": "1", "epsilon_samples": 12}
            report["artifacts"].update(seed_report=str(seed), seed_work=str(seed.parent / "work"))
        elif args.stage == "transport":
            boundary = upstream("boundary")
            transport(args, root, output, work, point, env, report, boundary, run)
        elif args.stage == "assembly":
            upstream("born")
            vertex = upstream("vertex")
            numerical = upstream("transport")
            env["HEP_WEB_VERTEX_GENERATED"] = vertex["artifacts"]["generated"]
            env["HEP_WEB_TRANSPORT_WORK"] = numerical["artifacts"]["work"]
            run("assemble.wls", "assemble")
            math = read_report(work / "mathematical_report.json")
            report["checks"].extend(math["checks"])
            report["mathematical_evidence"] = math
            report["result_summary"].update(kinematics=math["kinematics"], vertex=math["vertex"])
            report["artifacts"].update(coefficients=str(work / "physical_graph_result.wl"),
                                       mathematical_report=str(work / "mathematical_report.json"))
        report["passed"] = bool(report["checks"]) and all(c.get("passed") is True for c in report["checks"])
    except Exception as exc:
        report["error"] = f"{type(exc).__name__}: {exc}"
    report["elapsed_seconds"] = round(time.monotonic() - began, 6)
    atomic_json(output / "report.json", report)
    print(json.dumps({"passed": report["passed"], "stage": args.stage, "report": str(output / "report.json")}))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
