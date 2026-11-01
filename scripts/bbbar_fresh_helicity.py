#!/usr/bin/env python3
"""Fresh run-local bbbar helicity phases; invoke only through the confined runner."""
from __future__ import annotations

import argparse
import copy
import json
import os
from pathlib import Path
import sys
import time

from hep_agent.bbbar_recipe import BBbarInput, V4_PROFILE_ID, V4_SCOPE, V4_PENDING, V4_GAMMA5, V4_NORMALIZATION
from hep_agent.paths import atomic_json
from solver_probes import DEFAULT_WOLFRAM, inside, read_report
from bbbar_recipe_stage import execute_native


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("root", "input", "output", "combined-report", "baseline-report", "uv-qcd-report", "ward-neutral-report"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--resume-from", type=Path)
    args = parser.parse_args()
    root = args.root.resolve(strict=True)
    code = inside(root, Path(os.environ["HEP_CODE_ROOT"]))
    point = BBbarInput.model_validate(json.loads(args.input.read_text())).parameters()
    if point["profile_id"] != V4_PROFILE_ID:
        raise ValueError("Fresh full helicity phases require the explicit v4 profile")
    upstream = {}
    paths = {}
    for key in ("combined", "baseline", "uv_qcd", "ward_neutral"):
        path = inside(root, getattr(args, key + "_report"))
        actual = read_report(path)
        if actual.get("canonical_input") != point or actual.get("recipe_stage") != key:
            raise ValueError(f"The {key} input is not from this fixed v4 calculation")
        upstream[key] = actual
        paths[key] = str(path)
    output = inside(root, args.output)
    output.mkdir(parents=True, exist_ok=False)
    work = output / "work"
    work.mkdir()
    started = time.monotonic()
    report = {"passed": False, "recipe_stage": "fresh_helicity", "scope": V4_SCOPE,
              "canonical_input": point, "inputs": paths, "code_root": str(code),
              "source_manifest": str(code / "source_manifest.json"),
              "checks": [], "executions": [], "phases": [], "artifacts": {},
              "scientific_acceptance": False, "pending_capabilities": V4_PENDING,
              "algebra_conventions": V4_GAMMA5,
              "normalization_conventions": V4_NORMALIZATION,
              "reuse_policy": "New graph/form-factor/CT/sector/helicity calculations; original native MI values and fixed package installations are explicit read-only inputs, not regenerated boundaries"}
    env = dict(os.environ, OMP_NUM_THREADS="1", MKL_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", NUMEXPR_NUM_THREADS="1")
    resumed = {}
    if args.resume_from:
        previous = inside(root, args.resume_from)
        checkpoint = json.loads((previous / "work/phase_state.json").read_text())
        if checkpoint["canonical_input"] != point or checkpoint["code_root"] != str(code) or checkpoint["inputs"] != paths:
            raise ValueError("Resume requires the same run-local code snapshot and exact upstream reports")
        resumed = {row["phase"]: row for row in checkpoint["phases"] if row.get("passed") is True}

    def save(phase):
        atomic_json(work / "phase_state.json", {"canonical_input": point, "code_root": str(code),
                    "inputs": paths, "phases": report["phases"]})
        atomic_json(work / "progress.json", {"phase": phase, "completed_phases": len(report["phases"]),
                    "elapsed_seconds": time.monotonic() - started})

    def phase(name, script=None, flags=(), direct=None, extra_env=None):
        save(name)
        if name in resumed:
            entry = resumed[name]
            destination = inside(root, Path(entry["output"]))
            actual = read_report(inside(root, Path(entry["report"])))
            entry = {**entry, "reused_verified_phase": True}
        else:
            destination = output / "phases" / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            local_env = {**env, **(extra_env or {})}
            if direct:
                destination.mkdir()
                (destination / "tmp").mkdir()
                local_env.update(HEP_SPINOR_QA_DIR=str(destination), HEP_AGENT_ROOT=str(root),
                                 TMPDIR=str(destination / "tmp"), TMP=str(destination / "tmp"), TEMP=str(destination / "tmp"))
                argv = [str(DEFAULT_WOLFRAM), "-noinit", "-script", str(code / direct)]
            else:
                argv = [sys.executable, str(code / "scripts" / script), "--root", str(root),
                        "--output", str(destination), *map(str, flags)]
            execute_native(argv, work, local_env, name, destination, "report.json", report)
            actual = read_report(destination / "report.json")
            entry = {"phase": name, "passed": True, "output": str(destination),
                     "report": str(destination / "report.json"), "reused_verified_phase": False}
        evidence = actual.get("evidence", actual.get("mathematical_evidence", actual))
        checks = actual.get("checks", evidence.get("checks", []))
        report["checks"].extend({"phase": name, **check} for check in checks if isinstance(check, dict))
        report["checks"].append({"name": name + " native report passed", "passed": True})
        report["phases"].append(entry)
        save(name + " complete")
        return destination

    def native(key):
        return inside(root, Path(upstream[key]["artifacts"]["native_report"]))

    try:
        qcd_generated = native("uv_qcd").parent / "work"
        neutral_generated = native("ward_neutral").parent / "work"
        qscalar = phase("qcd_scalar", "bbbar_formfactor_probe.py", ["--scalar", "--source", qcd_generated])
        qnumeric = phase("qcd_numeric", "bbbar_formfactor_probe.py", ["--numeric", "--source", qscalar / "work"])
        qreport = qnumeric / "work/probe_report.json"
        qhelicity = phase("qcd_helicity", "bbbar_qcd_helicity.py", ["--source", qreport,
                          "--baseline", native("baseline"), "--combined", native("combined")])
        phase("qcd_pauli", "qcd_pauli_check.py", ["--source", qreport])
        generated = phase("ew_generated", "bbbar_ew_scalar_probe.py")
        ibp = phase("ew_ibp", "bbbar_ew_scalar_ibp.py")
        inventory = generated / "work/scalar_report.json"
        bare = phase("ew_bare", "bbbar_ew_numeric.py", ["--stage", "bare", "--source-work", generated / "work",
                     "--inventory-report", inventory, "--ibp-output", ibp, "--derive-basis"])
        basis = bare / "work/spinor_basis.m"
        prts = phase("prts", "bbbar_prts_probe.py", ["--source-work", generated / "work", "--tadpole-work", neutral_generated])
        sectors = phase("ew_sectors", "bbbar_ew_numeric.py", ["--stage", "sectors", "--source-work", generated / "work", "--prts-output", prts])
        sector_reports = {}
        for name in ("bottom_vertex", "electron_vertex", "boxes", "neutral_selfenergy"):
            target = phase("ew_" + name, "bbbar_ew_numeric.py", ["--stage", "bare", "--source-work", sectors / "work" / name,
                           "--inventory-report", inventory, "--ibp-output", ibp, "--basis-file", basis])
            sector_reports[name] = str(target / "work/numeric_report.json")
        atomic_json(work / "sector_reports.json", sector_reports)
        ct = phase("ew_ct", "bbbar_ew_numeric.py", ["--stage", "ct", "--prts-output", prts,
                   "--basis-file", basis, "--pv-file", bare / "work/scalar_numeric_rules.wxf"])
        phase("ct_reference", "bbbar_ew_numeric.py", ["--stage", "ct-reference"])
        phase("ct_review", "bbbar_ct_review.py", ["--source-work", ct / "work"])
        phase("ew_decomposition", "bbbar_ew_decomposition_check.py", ["--bare-report", bare / "work/numeric_report.json",
              "--ct", ct / "work/numeric_report.json", "--sector-reports", *sector_reports.values()])
        qa = phase("basis_qa", direct="fixtures/bbbar_formfactor/ew_basis_qa.wls", extra_env={
                   "HEP_EW_FA_SOURCE": str(generated / "work"), "HEP_EW_BASIS_SOURCE": str(bare / "work"),
                   "HEP_QCD_NUMERIC_SOURCE": str(qnumeric / "work")})
        ehelicity = phase("ew_helicity", "bbbar_ew_helicity.py", ["--basis-qa", qa, "--source", bare / "work/numeric_report.json",
                          "--qcd-formfactors", qreport, "--qcd-helicity", qhelicity / "report.json"])
        finite = phase("ew_finite", "bbbar_ew_finite.py", ["--bare", ehelicity, "--counterterms", ct / "work/numeric_report.json",
                       "--prts", prts / "report.json", "--reference", native("combined"), "--sectors", work / "sector_reports.json"])
        phase("ew_gram", "bbbar_ew_gram.py", ["--scalar-work", generated / "work", "--ew-basis-work", bare / "work",
              "--qcd-basis-work", qnumeric / "work", "--finite", finite / "report.json"])
        q = read_report(qhelicity / "report.json")
        e = read_report(finite / "report.json")
        by_helicity = {tuple(row["helicities"]): row for row in q["helicity_amplitudes"]}
        rows = []
        for row in e["helicity_amplitudes"]:
            other = by_helicity[tuple(row["helicities"])]
            rows.append({"helicities": row["helicities"], "born": row["born_over_EL2"],
                         "QCD": other["qcd_finite_over_EL2_GS2"], "EW": row["EW_finite_over_EL4"]})
        if len(rows) != 16 or len(by_helicity) != 16:
            raise ValueError("Expected all 16 declared external helicity combinations")
        summary = copy.deepcopy(upstream["combined"]["result_summary"])
        summary.update(full_helicity_amplitude_available=True, scope=V4_SCOPE,
                       algebra_conventions=V4_GAMMA5,
                       normalization_conventions=V4_NORMALIZATION,
                       helicity_summary={"QCD_available": True, "EW_available": True, "rows": rows,
                                         "scientific_acceptance": False, "normalization": e["normalization"]})
        report.update(passed=True, full_helicity_amplitude_available=True, result_summary=summary)
        report["artifacts"] = {"QCD_helicities": str(qhelicity / "report.json"), "EW_helicities": str(finite / "report.json"),
                               "native_reports": [row["report"] for row in report["phases"]]}
        save("program validation complete; final human review remains required")
    except Exception as exc:
        report["error"] = f"{type(exc).__name__}: {exc}"
        save("failed; completed native phases retained")
    report["elapsed_seconds"] = time.monotonic() - started
    atomic_json(output / "report.json", report)
    print(json.dumps({"passed": report["passed"], "completed_phases": len(report["phases"]), "report": str(output / "report.json")}))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
