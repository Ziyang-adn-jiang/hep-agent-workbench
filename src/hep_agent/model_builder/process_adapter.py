"""Step 4B: Zero-Mod-Edit Multi-Process Discovery & Adapter for SMbgfQCD_CMS_2Loop.

Dynamically introspects `M$ClassesDescription` of `SMbgfQCD_CMS_2Loop.mod` without
modifying a single byte of the `.mod` file, driving diagram generation, dynamic
mass zeroing (`SetZeroMassParticles`), `CTOrder = 0, 1, 2` counterterm insertion,
and arbitrary symbolic/numerical `GaugeXi` (`xi_Q = 1`, `xi_Q = 2`, ...) evaluation
across all five benchmark SM processes:
  - `e- e+ -> b bbar`  (`ee_bbbar`)
  - `e- e+ -> t tbar`  (`ee_ttbar`)
  - `e- e+ -> mu- mu+` (`ee_mumu`)
  - `e- e+ -> Z H`     (`ee_zh`)
  - `e- e+ -> W+ W-`   (`ee_ww`)
"""
from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import sys
from typing import Any, Mapping

from ..paths import Workspace, atomic_json, identifier, read_json
from ..runner import JobRunner
from .counterterms import (
    DEFAULT_CMS_MASSES_MASSIVE_6F,
    DEFAULT_CMS_MASSES_ZERO_LIGHT_QUARKS,
    Step4CountertermConfig,
    resolve_step4_tools,
    to_wl_expr,
)
from .interface import DEFAULT_WOLFRAM_KERNEL, DEFAULT_WOLFRAM_LICENSE, sha256_file

SCHEMA_VERSION = "bgf_cms_2loop.step4.multiprocess.v1"

ALL_BENCHMARK_PROCESS_IDS: tuple[str, ...] = (
    "ee_bbbar",
    "ee_ttbar",
    "ee_mumu",
    "ee_zh",
    "ee_ww",
)


@dataclass(frozen=True)
class ProcessSpec:
    process_id: str
    reaction: str
    initial_tokens: tuple[str, str]
    final_tokens: tuple[str, str]
    final_mass_symbols: tuple[str, str]
    expected_born_count: int
    has_qcd_1loop: bool
    external_boson_count: int
    benchmark_s_gev2: str
    benchmark_t_gev2: str
    benchmark_mu_gev: str


CANONICAL_SM_PROCESSES: dict[str, ProcessSpec] = {
    "ee_bbbar": ProcessSpec(
        process_id="ee_bbbar",
        reaction="e- e+ -> b bbar",
        initial_tokens=("e-", "e+"),
        final_tokens=("b", "bbar"),
        final_mass_symbols=("mb", "mb"),
        expected_born_count=2,
        has_qcd_1loop=True,
        external_boson_count=0,
        benchmark_s_gev2="6561",
        benchmark_t_gev2="-956",
        benchmark_mu_gev="1",
    ),
    "ee_ttbar": ProcessSpec(
        process_id="ee_ttbar",
        reaction="e- e+ -> t tbar",
        initial_tokens=("e-", "e+"),
        final_tokens=("t", "tbar"),
        final_mass_symbols=("mt", "mt"),
        expected_born_count=2,
        has_qcd_1loop=True,
        external_boson_count=0,
        benchmark_s_gev2="250000",
        benchmark_t_gev2="-65000",
        benchmark_mu_gev="17269/100",
    ),
    "ee_mumu": ProcessSpec(
        process_id="ee_mumu",
        reaction="e- e+ -> mu- mu+",
        initial_tokens=("e-", "e+"),
        final_tokens=("mu-", "mu+"),
        final_mass_symbols=("mm", "mm"),
        expected_born_count=2,
        has_qcd_1loop=False,
        external_boson_count=0,
        benchmark_s_gev2="6561",
        benchmark_t_gev2="-2187",
        benchmark_mu_gev="1",
    ),
    "ee_zh": ProcessSpec(
        process_id="ee_zh",
        reaction="e- e+ -> Z H",
        initial_tokens=("e-", "e+"),
        final_tokens=("Z", "H"),
        final_mass_symbols=("mz", "mh"),
        expected_born_count=1,
        has_qcd_1loop=False,
        external_boson_count=2,
        benchmark_s_gev2="62500",
        benchmark_t_gev2="-15000",
        benchmark_mu_gev="1",
    ),
    "ee_ww": ProcessSpec(
        process_id="ee_ww",
        reaction="e- e+ -> W+ W-",
        initial_tokens=("e-", "e+"),
        final_tokens=("W+", "W-"),
        final_mass_symbols=("mw", "mw"),
        expected_born_count=3,
        has_qcd_1loop=False,
        external_boson_count=2,
        benchmark_s_gev2="62500",
        benchmark_t_gev2="-16000",
        benchmark_mu_gev="1",
    ),
}

_PROCESS_ALIASES: dict[str, str] = {
    "ee_bbbar": "ee_bbbar",
    "eebbbar": "ee_bbbar",
    "bbbar": "ee_bbbar",
    "bb": "ee_bbbar",
    "b": "ee_bbbar",
    "ee_ttbar": "ee_ttbar",
    "eettbar": "ee_ttbar",
    "ttbar": "ee_ttbar",
    "tt": "ee_ttbar",
    "t": "ee_ttbar",
    "ee_mumu": "ee_mumu",
    "eemumu": "ee_mumu",
    "mumu": "ee_mumu",
    "mu": "ee_mumu",
    "muon": "ee_mumu",
    "ee_zh": "ee_zh",
    "eezh": "ee_zh",
    "zh": "ee_zh",
    "hz": "ee_zh",
    "ee_ww": "ee_ww",
    "eeww": "ee_ww",
    "ww": "ee_ww",
    "w+w-": "ee_ww",
    "wpwm": "ee_ww",
}

_GAUGE_XI_RE = re.compile(r"^(?:[1-9]\d*(?:/[1-9]\d*)?|[A-Za-z][A-Za-z0-9]*)\Z")


def canonicalize_process_id(raw: str) -> str:
    """Normalize a user reaction or slug to one of the 5 canonical SM process IDs."""
    text = str(raw).strip().lower()
    if "->" in text:
        text = text.split("->", 1)[1].strip()
    cleaned = re.sub(r"[\s_+-]+", "", text)
    if cleaned in _PROCESS_ALIASES:
        return _PROCESS_ALIASES[cleaned]
    cleaned_no_bar = cleaned.replace("bar", "")
    if cleaned_no_bar in _PROCESS_ALIASES:
        return _PROCESS_ALIASES[cleaned_no_bar]
    raise ValueError(
        f"Unsupported process {raw!r}; expected one of {list(ALL_BENCHMARK_PROCESS_IDS)} "
        "or a reaction like 'e- e+ -> Z H'"
    )


def build_zero_mass_policy(
    process_id: str,
    *,
    zero_incoming_electron: bool = True,
    zero_light_quarks: bool = True,
) -> dict[str, Any]:
    """Compute dynamic `SetZeroMassParticles` policy without editing the `.mod` file.

    Never zeros any active external massive particle (e.g. `mm` for `ee_mumu`,
    `mb` for `ee_bbbar`, `mt` for `ee_ttbar`, `mz/mh` for `ee_zh`, `mw` for `ee_ww`).
    """
    pid = canonicalize_process_id(process_id)
    spec = CANONICAL_SM_PROCESSES[pid]
    protected = {m for m in spec.final_mass_symbols if m and m != "0"}
    candidates: list[str] = []
    if zero_light_quarks:
        candidates.extend(["mu", "md", "mc", "ms"])
    if zero_incoming_electron:
        candidates.append("me")
    zeroed = [m for m in candidates if m not in protected]
    return {
        "process_id": pid,
        "protected_external_masses": sorted(protected),
        "zeroed_mass_symbols": zeroed,
        "abiss_zero_mass_wl": "{" + ", ".join(f"Global`{m} -> 0" for m in zeroed) + "}",
    }


def build_gauge_xi_spec(xi_q: str | int) -> dict[str, Any]:
    """Validate and normalize an arbitrary symbolic or numerical quantum `GaugeXi` value."""
    token = str(xi_q).strip()
    if not _GAUGE_XI_RE.fullmatch(token):
        raise ValueError(
            f"Invalid quantum gauge parameter xi_Q={xi_q!r}; expected positive integer, rational, or WL symbol"
        )
    is_numeric = bool(re.fullmatch(r"[1-9]\d*(?:/[1-9]\d*)?", token))
    return {
        "token": token,
        "is_numeric": is_numeric,
        "wl_expr": token if is_numeric else f"Global`{token}",
    }


@dataclass(frozen=True)
class Step4MultiProcessConfig:
    model_path: str | None = None
    generic_model_path: str | None = None
    feynarts_dir: str | None = None
    abiss_dir: str | None = None
    litered_path: str | None = None
    amflow_m: str | None = None
    kira_bin: str | None = None
    fermat_bin: str | None = None
    ct_rules_by_xi: dict[str, str] | None = None
    processes: tuple[str, ...] = ALL_BENCHMARK_PROCESS_IDS
    xi_q_values: tuple[str, ...] = ("1", "2")
    symbolic_xi_probe: str = "xiQ"
    ct_orders: tuple[int, ...] = (0, 1, 2)
    compute_1loop_gauge_check: bool = True
    retain_closed_light_quark_masses: bool = True
    working_precision: int = 95
    output_rel: str = "runtime/model_codegen/step4/multiprocess"
    artifacts_rel: str = "fixtures/model_codegen/artifacts"
    script_rel: str = "fixtures/model_codegen/step4_multiprocess_probe.wls"
    wolfram_kernel: str = DEFAULT_WOLFRAM_KERNEL
    wolfram_license_path: str = DEFAULT_WOLFRAM_LICENSE
    timeout_seconds: int = 1800
    cpu_ids: tuple[int, ...] = (100,)


def validate_multiprocess_report(
    report: Mapping[str, Any],
    *,
    expected_model_sha256: str | None = None,
) -> list[str]:
    """Validate zero-mod-edit invariant, 5-process coverage, CTOrder 0/1/2, and GaugeXi checks."""
    errors: list[str] = []
    if not isinstance(report, Mapping):
        return ["Multi-process report must be a JSON object"]
    if report.get("schema_version") != SCHEMA_VERSION:
        errors.append(f"Unexpected schema_version: {report.get('schema_version')!r}")
    if report.get("passed") is not True:
        errors.append(f"Report passed is not True (error={report.get('error')!r})")

    sha_before = report.get("model_sha256_before")
    sha_after = report.get("model_sha256_after")
    if not sha_before or sha_before != sha_after:
        errors.append(f"Zero-mod-edit invariant violated: before={sha_before!r}, after={sha_after!r}")
    if expected_model_sha256 and sha_after != expected_model_sha256:
        errors.append(
            f"Model SHA-256 mismatch against expected {expected_model_sha256}: got {sha_after}"
        )

    checks = report.get("checks") or []
    failed_checks = [c.get("name") for c in checks if not c.get("passed")]
    if failed_checks:
        errors.append(f"Failed multi-process checks: {failed_checks}")

    procs = report.get("processes")
    if not isinstance(procs, Mapping):
        errors.append("Missing processes map in report")
        return errors

    for pid in report.get("requested_processes") or ALL_BENCHMARK_PROCESS_IDS:
        pdata = procs.get(pid)
        if not isinstance(pdata, Mapping):
            errors.append(f"Missing process result for {pid}")
            continue
        if pdata.get("passed") is not True:
            errors.append(f"Process {pid} did not pass: {pdata.get('error')!r}")
        spec = CANONICAL_SM_PROCESSES.get(pid)
        if spec is not None:
            born_n = pdata.get("born_count")
            if born_n != spec.expected_born_count:
                errors.append(
                    f"Process {pid}: expected {spec.expected_born_count} Born diagrams, got {born_n}"
                )
        counts = pdata.get("ct_order_counts") or {}
        for order_key in ("0", "1", "2"):
            if order_key not in counts or not isinstance(counts[order_key], int) or counts[order_key] <= 0:
                errors.append(f"Process {pid}: invalid diagram count for CTOrder={order_key}: {counts}")
        if pdata.get("symbolic_xi_present_in_bare_1loop") is not True:
            errors.append(f"Process {pid}: symbolic GaugeXi did not appear in bare 1-loop amplitudes")
        if pdata.get("zero_mass_policy_applied") is not True:
            errors.append(f"Process {pid}: dynamic SetZeroMassParticles check failed")

    return errors


def submit_step4_multiprocess(
    root: str | Path,
    *,
    attempt: str = "v1",
    config: Step4MultiProcessConfig | None = None,
) -> dict[str, Any]:
    """Submit Step 4B (`step4_multiprocess_probe.wls`) via the confined JobRunner."""
    cfg = config or Step4MultiProcessConfig()
    if cfg.working_precision < 75:
        raise ValueError(f"working_precision must be >= 75, got {cfg.working_precision}")

    canonical_pids = tuple(canonicalize_process_id(p) for p in cfg.processes)
    xi_specs = [build_gauge_xi_spec(x) for x in cfg.xi_q_values]
    sym_xi = build_gauge_xi_spec(cfg.symbolic_xi_probe)
    if sym_xi["is_numeric"]:
        raise ValueError(f"symbolic_xi_probe must be a symbolic name, got {cfg.symbolic_xi_probe!r}")

    workspace = Workspace(root)
    ct_cfg = Step4CountertermConfig(
        model_path=cfg.model_path,
        generic_model_path=cfg.generic_model_path,
        feynarts_dir=cfg.feynarts_dir,
        abiss_dir=cfg.abiss_dir,
        litered_path=cfg.litered_path,
        amflow_m=cfg.amflow_m,
        kira_bin=cfg.kira_bin,
        fermat_bin=cfg.fermat_bin,
    )
    tools = resolve_step4_tools(workspace.root, ct_cfg, require_model=True)
    model_sha_before = sha256_file(Path(tools.model_mod))

    script_path = (workspace.root / cfg.script_rel).resolve(strict=True)
    job_id = identifier(f"model-codegen-step4-mp-{identifier(attempt)}")
    work_dir = workspace.directory(cfg.output_rel)
    tmp_dir = workspace.directory(work_dir / "tmp")
    userbase_rel = work_dir / f"wolfram_userbase_{identifier(attempt)}"
    if (userbase_rel / "Paclets").exists() and not (workspace.root / "jobs" / job_id).exists():
        shutil.rmtree(userbase_rel / "Paclets", ignore_errors=True)
    userbase = workspace.isolated_wolfram_userbase(userbase_rel, noinit=True)

    # Auto-discover Step 4A counterterm rule files if not explicitly supplied.
    ct_rules_map: dict[str, str] = dict(cfg.ct_rules_by_xi or {})
    if not ct_rules_map:
        for xi_tok in cfg.xi_q_values:
            for base_dir in (
                workspace.root / "runtime/model_codegen/step4/counterterms",
                workspace.root / "fixtures/model_codegen/artifacts",
            ):
                cand = base_dir / f"cms_2loop_ct_rules_xi{xi_tok}.m"
                if cand.is_file():
                    ct_rules_map[xi_tok] = str(cand.resolve())
                    break

    masses = dict(
        DEFAULT_CMS_MASSES_MASSIVE_6F
        if cfg.retain_closed_light_quark_masses
        else DEFAULT_CMS_MASSES_ZERO_LIGHT_QUARKS
    )
    process_payloads = []
    for pid in canonical_pids:
        spec = CANONICAL_SM_PROCESSES[pid]
        policy = build_zero_mass_policy(pid)
        process_payloads.append({**asdict(spec), "zero_mass_policy": policy})

    run_config = {
        "schema_version": SCHEMA_VERSION,
        "workspace_root": str(workspace.root),
        "output_dir": str(work_dir),
        "tools": asdict(tools),
        "model_sha256_before": model_sha_before,
        "requested_processes": list(canonical_pids),
        "process_specs": process_payloads,
        "xi_q_specs": xi_specs,
        "symbolic_xi_probe": sym_xi,
        "ct_orders": list(cfg.ct_orders),
        "ct_rules_by_xi": ct_rules_map,
        "compute_1loop_gauge_check": cfg.compute_1loop_gauge_check,
        "retain_closed_light_quark_masses": cfg.retain_closed_light_quark_masses,
        "working_precision": cfg.working_precision,
        "masses": masses,
    }
    config_path = work_dir / "step4_multiprocess_config.json"
    atomic_json(config_path, run_config)
    config_wl_path = work_dir / "step4_multiprocess_config.m"
    config_wl_path.write_text(to_wl_expr(run_config) + "\n", encoding="utf-8")

    base_env = {
        k: v
        for k, v in os.environ.items()
        if k in {"PATH", "HOME", "USER", "LOGNAME", "LANG", "LC_ALL", "LD_LIBRARY_PATH"}
    }
    env = {
        **base_env,
        "HEP_AGENT_ROOT": str(workspace.root),
        "HEP_STEP4_MP_CONFIG": str(config_path),
        "HEP_STEP4_MP_CONFIG_WL": str(config_wl_path),
        "HEP_ABISS_PATH": tools.abiss_m,
        "HEP_AMFLOW2_PATH": tools.amflow_m,
        "HEP_WOLFRAM_KERNEL": cfg.wolfram_kernel,
        "WOLFRAM_USERBASE": str(userbase),
        "TMPDIR": str(tmp_dir),
        "TMP": str(tmp_dir),
        "TEMP": str(tmp_dir),
        "OMP_NUM_THREADS": "1",
        "OPENBLAS_NUM_THREADS": "1",
        "MKL_NUM_THREADS": "1",
        "NUMEXPR_NUM_THREADS": "1",
    }
    if cfg.wolfram_license_path and Path(cfg.wolfram_license_path).is_file():
        env["WOLFRAMINIT"] = f"-pwfile {shlex.quote(cfg.wolfram_license_path)}"
    if (
        tools.strict_desolver_wl
        and tools.original_desolver_m
        and tools.original_cpp_link
        and Path(tools.strict_desolver_wl).is_file()
        and Path(tools.original_desolver_m).is_file()
        and Path(tools.original_cpp_link).is_file()
    ):
        cpp_ev_dir = workspace.directory(work_dir / "cpp_evidence")
        strict_dst = work_dir / "strict_desolver.wl"
        shutil.copyfile(tools.strict_desolver_wl, strict_dst)
        env["HEP_STRICT_DESOLVER"] = str(strict_dst)
        env["HEP_ORIGINAL_DESOLVER"] = tools.original_desolver_m
        env["HEP_ORIGINAL_CPP_LINK"] = tools.original_cpp_link
        env["HEP_CPP_EVIDENCE_DIR"] = str(cpp_ev_dir)

    job_id = identifier(f"model-codegen-step4-mp-{identifier(attempt)}")
    argv = [cfg.wolfram_kernel, "-noinit", "-noprompt", "-script", str(script_path)]
    job = JobRunner(workspace.root).submit(
        job_id,
        argv,
        work_dir,
        env,
        timeout_seconds=cfg.timeout_seconds,
        cpu_ids=list(cfg.cpu_ids),
    )
    return {
        "job_id": job_id,
        "work_dir": str(work_dir),
        "config_path": str(config_path),
        "model_sha256_before": model_sha_before,
        "tools": asdict(tools),
        "job": job,
    }


def sync_step4_multiprocess_artifacts(
    root: str | Path,
    work_dir: str | Path,
    artifacts_rel: str = "fixtures/model_codegen/artifacts",
) -> dict[str, str]:
    """Copy Step 4B multi-process probe report and process cards into repo artifacts."""
    workspace = Workspace(root)
    src_dir = workspace.writable(work_dir)
    dst_dir = workspace.directory(artifacts_rel)
    copied: dict[str, str] = {}
    for pattern in ("step4_multiprocess_report.json", "process_card_*.json"):
        for src in sorted(src_dir.glob(pattern)):
            if src.is_file():
                dst = workspace.writable(dst_dir / src.name)
                shutil.copyfile(src, dst)
                copied[src.name] = str(dst)
    return copied


def run_step4_multiprocess(
    root: str | Path,
    *,
    attempt: str = "v1",
    config: Step4MultiProcessConfig | None = None,
    sync_artifacts: bool = True,
) -> dict[str, Any]:
    """Run Step 4B end-to-end, verify zero `.mod` edits, and sync outputs."""
    cfg = config or Step4MultiProcessConfig()
    workspace = Workspace(root)
    submission = submit_step4_multiprocess(workspace.root, attempt=attempt, config=cfg)
    runner = JobRunner(workspace.root)
    job = runner.wait(submission["job_id"], timeout_seconds=cfg.timeout_seconds + 30)
    work_dir = Path(submission["work_dir"])

    if job.get("state") != "SUCCEEDED":
        stderr_path = Path(job.get("stderr", ""))
        stdout_path = Path(job.get("stdout", ""))
        stderr_tail = stderr_path.read_text(errors="replace")[-2500:] if stderr_path.is_file() else ""
        stdout_tail = stdout_path.read_text(errors="replace")[-2500:] if stdout_path.is_file() else ""
        raise RuntimeError(
            f"Step 4B multi-process job {submission['job_id']} did not succeed "
            f"(state={job.get('state')}, exit_code={job.get('exit_code')}):\n"
            f"STDOUT:\n{stdout_tail}\nSTDERR:\n{stderr_tail}"
        )

    report_path = work_dir / "step4_multiprocess_report.json"
    if not report_path.is_file():
        raise FileNotFoundError(f"Step 4B succeeded but did not emit {report_path}")

    report = read_json(report_path)
    model_sha_after = sha256_file(Path(submission["tools"]["model_mod"]))
    report["model_sha256_before"] = submission["model_sha256_before"]
    report["model_sha256_after"] = model_sha_after
    atomic_json(report_path, report)

    errors = validate_multiprocess_report(
        report, expected_model_sha256=submission["model_sha256_before"]
    )
    if errors:
        raise ValueError("Step 4B multi-process validation failed:\n- " + "\n- ".join(errors))

    synced = (
        sync_step4_multiprocess_artifacts(workspace.root, work_dir, cfg.artifacts_rel)
        if sync_artifacts
        else {}
    )
    return {
        "job": job,
        "work_dir": str(work_dir),
        "report_path": str(report_path),
        "synced_artifacts": synced,
        "report": report,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run Step 4B: Zero-Mod-Edit Multi-Process Discovery & GaugeXi Probe"
    )
    parser.add_argument("--root", default=".", help="Writable workspace root")
    parser.add_argument("--attempt", default="v1", help="Unique attempt ID for JobRunner")
    parser.add_argument("--model-path", default=None, help="Path to SMbgfQCD_CMS_2Loop.mod")
    parser.add_argument("--generic-model-path", default=None, help="Path to Lorentzbgf[_2Loop].gen")
    parser.add_argument(
        "--processes",
        nargs="+",
        default=list(ALL_BENCHMARK_PROCESS_IDS),
        help="Target SM processes",
    )
    parser.add_argument("--xi-q", nargs="+", default=["1", "2"], help="Quantum gauge xi_Q values")
    parser.add_argument("--no-1loop-gauge-check", action="store_true", help="Skip 1L amplitude gauge check")
    parser.add_argument("--cpu", type=int, default=100, help="CPU core ID")
    parser.add_argument("--timeout", type=int, default=1800, help="Timeout in seconds")
    parser.add_argument("--no-sync", action="store_true", help="Do not sync artifacts")
    args = parser.parse_args(argv)

    cfg = Step4MultiProcessConfig(
        model_path=args.model_path,
        generic_model_path=args.generic_model_path,
        processes=tuple(args.processes),
        xi_q_values=tuple(args.xi_q),
        compute_1loop_gauge_check=not args.no_1loop_gauge_check,
        timeout_seconds=args.timeout,
        cpu_ids=(args.cpu,),
    )
    res = run_step4_multiprocess(args.root, attempt=args.attempt, config=cfg, sync_artifacts=not args.no_sync)
    rep = res["report"]
    summary = {
        "job_id": res["job"]["job_id"],
        "state": res["job"]["state"],
        "passed": rep.get("passed"),
        "zero_mod_edit_verified": rep.get("model_sha256_before") == rep.get("model_sha256_after"),
        "processes_passed": {
            pid: (rep.get("processes") or {}).get(pid, {}).get("passed")
            for pid in rep.get("requested_processes") or []
        },
        "synced_artifacts": res["synced_artifacts"],
        "elapsed_seconds": rep.get("elapsed_seconds"),
    }
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
