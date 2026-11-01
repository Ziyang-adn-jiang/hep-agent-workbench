#!/usr/bin/env python3
"""Run the real, deliberately tiny Kira -> DE -> AMFlow C++ chain.

Invoke through the scaffold's confined JobRunner. This script creates outputs
only below --root, but filesystem containment of external tools is the runner's
responsibility. Children inherit the runner's process group and CPU affinity.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import time


KIRA_HOME = Path("/home/lixinchen/WG1/kira3/kira_install")
DEFAULT_KIRA = KIRA_HOME / "bin/kira"
DEFAULT_FERMAT = Path("/home/lixinchen/WG1/kira3/fermat/fer64")
DEFAULT_DESOLVER = Path(
    "/home/ziyanghuang/ABISS/ABISS_beta-main/"
    "amflow-master-326bbb42/diffeq_solver/desolver"
)
DEFAULT_WOLFRAM = Path("/usr/local/bin/WolframKernel")


def inside(root: Path, path: Path) -> Path:
    resolved = path.resolve()
    if resolved == root or not resolved.is_relative_to(root):
        raise ValueError(f"Output must be a child of the authorized root: {path}")
    return resolved


def read_report(path: Path) -> dict:
    result = json.loads(path.read_text())
    if result.get("passed") is not True:
        raise RuntimeError(f"Mathematical check failed: {path}: {result}")
    return result


def copy_fixture_tree(source: Path, destination: Path) -> None:
    """Copy content only; the execution sandbox prohibits metadata syscalls."""
    destination.mkdir()
    for item in sorted(source.rglob("*")):
        if item.is_symlink():
            raise ValueError(f"Fixture symlinks are not accepted: {item}")
        target = destination / item.relative_to(source)
        if item.is_dir():
            target.mkdir()
        elif item.is_file():
            shutil.copyfile(item, target)


def execute(argv: list[str], cwd: Path, env: dict[str, str], label: str) -> dict:
    start = time.monotonic()
    with (cwd / f"{label}.stdout.log").open("w") as stdout, (
        cwd / f"{label}.stderr.log"
    ).open("w") as stderr:
        # The outer JobRunner owns the timeout and process-group cleanup.
        completed = subprocess.run(argv, cwd=cwd, env=env, stdout=stdout, stderr=stderr)
    record = {
        "argv": argv,
        "cwd": str(cwd),
        "exit_code": completed.returncode,
        "elapsed_seconds": round(time.monotonic() - start, 6),
        "stdout": str(cwd / f"{label}.stdout.log"),
        "stderr": str(cwd / f"{label}.stderr.log"),
    }
    (cwd / f"{label}.execution.json").write_text(json.dumps(record, indent=2) + "\n")
    if completed.returncode:
        raise RuntimeError(f"{label} failed with exit code {completed.returncode}; see {cwd}")
    return record


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--kira", type=Path, default=DEFAULT_KIRA)
    parser.add_argument("--fermat", type=Path, default=DEFAULT_FERMAT)
    parser.add_argument("--desolver", type=Path, default=DEFAULT_DESOLVER)
    parser.add_argument("--wolfram", type=Path, default=DEFAULT_WOLFRAM)
    args = parser.parse_args()
    root = args.root.resolve(strict=True)
    output = inside(root, args.output if args.output.is_absolute() else root / args.output)
    # Never accept an old scientific result as evidence for a new execution.
    output.mkdir(parents=True, exist_ok=False)
    fixtures = Path(__file__).resolve().parents[1] / "fixtures"
    report = {
        "passed": False,
        "scope": "real Kira massive tadpole IBP -> generated DE -> AMFlow2 C++ RegularRun",
        "executions": [],
        "checks": [],
        "limitations": [
            "One-loop, one-master, nonsingular positive-real mass path only.",
            "Exact normalized boundary F(1)=1; AMFlow auxiliary-mass boundary generation is not tested.",
            "Two finite epsilon values test transport, not Laurent reconstruction.",
            "No ttbar two-loop amplitude, gauge identity, threshold continuation, or production precision claim.",
        ],
    }
    start = time.monotonic()
    try:
        for binary in (args.kira, args.fermat, args.desolver, args.wolfram):
            if not binary.is_file() or not os.access(binary, os.X_OK):
                raise RuntimeError(f"Required executable unavailable: {binary}")
        env = dict(os.environ)
        env.update({key: "1" for key in (
            "OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS",
            "NUMEXPR_NUM_THREADS", "VECLIB_MAXIMUM_THREADS",
        )})
        tmp = output / "tmp"
        tmp.mkdir()
        env["TMPDIR"] = str(tmp)
        env["TMP"] = str(tmp)
        env["TEMP"] = str(tmp)
        env["FERMATPATH"] = str(args.fermat)
        kira_home = args.kira.resolve().parents[1]
        libpaths = [str(kira_home / "lib"), str(kira_home / "lib/x86_64-linux-gnu")]
        if env.get("LD_LIBRARY_PATH"):
            libpaths.append(env["LD_LIBRARY_PATH"])
        env["LD_LIBRARY_PATH"] = ":".join(libpaths)
        report["cpu_affinity"] = sorted(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else None
        report["thread_environment"] = {key: env[key] for key in (
            "OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"
        )}

        kira_work = output / "kira"
        copy_fixture_tree(fixtures / "kira_tadpole", kira_work)
        report["executions"].append(execute(
            [str(args.kira), "--parallel=1", "jobs.yaml"], kira_work, env, "kira"
        ))
        env["HEP_PROBE_WORK"] = str(kira_work)
        report["executions"].append(execute(
            [str(args.wolfram), "-noprompt", "-script", str(kira_work / "check_and_export.wls")],
            kira_work, env, "check_kira",
        ))
        report["checks"].append({"name": "kira_exact_ibp_and_generated_de", "passed": True,
                                 "evidence": read_report(kira_work / "kira_check.json")})

        de_work = output / "desolver"
        de_work.mkdir()
        shutil.copyfile(kira_work / "diffeq", de_work / "diffeq")
        template = (fixtures / "desolver/job.yaml.in").read_text()
        samples = []
        for name, epsilon in (("epsilon_1_100", "1/100"), ("epsilon_1_200", "1/200")):
            sample = de_work / name
            sample.mkdir()
            shutil.copyfile(fixtures / "desolver/boundary", sample / "boundary")
            (sample / "job.yaml").write_text(template.replace("EPSILON_VALUE", epsilon))
            report["executions"].append(execute(
                [str(args.desolver), str(sample / "job.yaml")], sample, env, "desolver"
            ))
            env["HEP_PROBE_WORK"] = str(sample)
            env["HEP_PROBE_EPSILON"] = epsilon
            report["executions"].append(execute(
                [str(args.wolfram), "-noprompt", "-script", str(fixtures / "desolver/check_solution.wls")],
                sample, env, "check_solution",
            ))
            samples.append(read_report(sample / "desolver_check.json"))
        for sample in samples:
            report["checks"].append({"name": "desolver_epsilon_" + sample["epsilon"],
                                     "passed": True, "evidence": sample})
        report["passed"] = True
    except Exception as exc:
        report["error"] = f"{type(exc).__name__}: {exc}"
    report["elapsed_seconds"] = round(time.monotonic() - start, 6)
    (output / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({"passed": report["passed"], "report": str(output / "report.json")}))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
