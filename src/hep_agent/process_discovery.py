"""Live FeynArts BFM process discovery and dynamic card synthesis for e- e+ -> f fbar.

Executes `fixtures/common/inspect_feynarts_process.wls` inside the confined
`JobRunner` so an agent can introspect `SMbgfQCD_Anglerfish_Modified` quantum numbers,
colour representation, 1PI diagram counts, and 1PI partition closure before compiling
an uncarded equal-mass massive fermion-pair calculation (`m_f > 0`).
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shlex
from typing import Callable

from .paths import REPO_ROOT, Workspace, identifier, read_json
from .runner import JobRunner

DEFAULT_WOLFRAM = Path("/usr/local/bin/WolframKernel")
DEFAULT_LICENSE = Path(os.environ.get("WOLFRAM_LICENSE_PATH", "/etc/wolfram/license_file"))
DYNAMIC_FFBAR_PROFILE = "native_ee_ffbar_dynamic_v1"
SUPPORTED_DISCOVERY_SECTORS = ("NLO_FULL", "AA", "ZA", "ZZ", "WW")

_FERMION_ALIASES: dict[str, str] = {
    "mu": "mu",
    "muon": "mu",
    "mumu": "mu",
    "tau": "tau",
    "tauon": "tau",
    "tautau": "tau",
    "u": "u",
    "up": "u",
    "uu": "u",
    "c": "c",
    "charm": "c",
    "cc": "c",
    "t": "t",
    "top": "t",
    "tt": "t",
    "d": "d",
    "down": "d",
    "dd": "d",
    "s": "s",
    "strange": "s",
    "ss": "s",
    "b": "b",
    "bottom": "b",
    "bb": "b",
    "e": "e",
    "ee": "e",
    "electron": "e",
    "positron": "e",
    "nu": "nu",
    "nue": "nu",
    "numu": "nu",
    "nutau": "nu",
    "neutrino": "nu",
}

DEFAULT_FERMION_MASSES_GEV: dict[str, str] = {
    "mu": "10566/100000",
    "tau": "177686/100000",
    "c": "127/100",
    "s": "93/1000",
    "b": "209/50",
    "t": "172.69",
    "u": "216/100000",
    "d": "467/100000",
}

RECOMMENDED_BENCHMARK_PARAMETERS: dict[str, dict[str, object]] = {
    "mu": {
        "fermion_mass_GeV": "10566/100000",
        "sqrt_s_GeV": "10",
        "cos_theta": "1/3",
        "mu_GeV": "1",
        "target_digits": 15,
    },
    "tau": {
        "fermion_mass_GeV": "177686/100000",
        "sqrt_s_GeV": "20",
        "cos_theta": "1/3",
        "mu_GeV": "1",
        "target_digits": 15,
    },
    "c": {
        "fermion_mass_GeV": "127/100",
        "sqrt_s_GeV": "10",
        "cos_theta": "1/3",
        "mu_GeV": "1",
        "target_digits": 15,
    },
    "s": {
        "fermion_mass_GeV": "93/1000",
        "sqrt_s_GeV": "2",
        "cos_theta": "1/3",
        "mu_GeV": "1",
        "target_digits": 15,
    },
    "b": {
        "fermion_mass_GeV": "209/50",
        "s_GeV2": "6561",
        "t_GeV2": "-956",
        "mu_GeV": "1",
        "target_digits": 15,
    },
    "t": {
        "fermion_mass_GeV": "172.69",
        "sqrt_s_GeV": "500",
        "cos_theta": "1/3",
        "mu_GeV": "172.69",
        "target_digits": 15,
    },
    "u": {
        "fermion_mass_GeV": "216/100000",
        "sqrt_s_GeV": "1",
        "cos_theta": "1/3",
        "mu_GeV": "1",
        "target_digits": 15,
    },
    "d": {
        "fermion_mass_GeV": "467/100000",
        "sqrt_s_GeV": "1",
        "cos_theta": "1/3",
        "mu_GeV": "1",
        "target_digits": 15,
    },
}


def canonicalize_fermion_token(raw: str) -> str:
    cleaned = re.sub(r"(?:e-\s*e\+\s*->|->|\+|-|bar|anti|[\s_~])", "", str(raw).lower())
    if cleaned in _FERMION_ALIASES:
        return _FERMION_ALIASES[cleaned]
    if len(cleaned) >= 2 and len(cleaned) % 2 == 0:
        half = cleaned[: len(cleaned) // 2]
        if half * 2 == cleaned and half in _FERMION_ALIASES:
            return _FERMION_ALIASES[half]
    slug = re.sub(r"[^a-z0-9]+", "", str(raw).lower())[:20]
    return slug or "unknown"


def canonicalize_sector_code(raw: str | None) -> str:
    val = (raw or "NLO_FULL").strip().upper()
    aliases = {
        "FULL": "NLO_FULL",
        "NLO": "NLO_FULL",
        "FULL_NLO": "NLO_FULL",
        "NLO_FULL": "NLO_FULL",
        "QED_BOX": "AA",
        "BOX_AA": "AA",
        "AA": "AA",
        "BOX_ZA": "ZA",
        "ZA": "ZA",
        "BOX_ZZ": "ZZ",
        "ZZ": "ZZ",
        "BOX_WW": "WW",
        "WW": "WW",
    }
    return aliases.get(val, val)


def make_discovery_id(final_state_fermion: str, requested_sector: str = "NLO_FULL") -> str:
    ftok = canonicalize_fermion_token(final_state_fermion)
    sec = canonicalize_sector_code(requested_sector).lower().replace("_", "-")
    disc_id = f"disc-{ftok}-{sec}"
    identifier(disc_id)
    return disc_id


def _format_discovery_packet(disc_id: str, disc_dir: Path, report: dict, *, reused: bool) -> dict:
    fermion_meta = report.get("fermion_metadata") or {}
    canonical = fermion_meta.get("canonical_fermion") or canonicalize_fermion_token(
        str(report.get("requested_final_state", ""))
    )
    return {
        "discovery_id": disc_id,
        "passed": bool(report.get("passed")),
        "reused_cached_discovery": reused,
        "recommended_profile_id": DYNAMIC_FFBAR_PROFILE if report.get("passed") else None,
        "process": report.get("process"),
        "final_state": report.get("final_state"),
        "requested_sector": report.get("requested_sector"),
        "model": report.get("model", "SMbgfQCD_Anglerfish_Modified"),
        "generic_model": report.get("generic_model", "Lorentzbgf"),
        "fermion_metadata": fermion_meta,
        "default_fermion_mass_GeV": DEFAULT_FERMION_MASSES_GEV.get(canonical),
        "recommended_benchmark_parameters": dict(RECOMMENDED_BENCHMARK_PARAMETERS.get(canonical, {})),
        "partition_summary": report.get("partition_summary"),
        "subsector_keys": report.get("subsector_keys", []),
        "active_card_relpath": report.get("active_card_relpath"),
        "checks": report.get("checks", []),
        "error": report.get("error"),
        "report_path": str(disc_dir / "discovery_report.json"),
    }


def _discovery_artifacts_valid(disc_dir: Path, report: dict) -> bool:
    if report.get("passed") is not True:
        return False
    active_rel = report.get("active_card_relpath")
    if not isinstance(active_rel, str) or not (disc_dir / active_rel).is_file():
        return False
    if report.get("requested_sector") == "NLO_FULL":
        parent = json.loads((disc_dir / active_rel).read_text())
        for sub in parent.get("subsectors", []):
            if not (disc_dir / sub["card_relpath"]).is_file():
                return False
    return True


def load_verified_discovery(root: str | Path, discovery_id: str) -> tuple[Path, dict]:
    identifier(discovery_id)
    workspace = Workspace(root)
    disc_dir = workspace.writable(Path("runtime/discovery") / discovery_id)
    report_path = disc_dir / "discovery_report.json"
    if not report_path.is_file():
        raise ValueError(
            f"Discovery '{discovery_id}' does not exist under runtime/discovery; call inspect_feynarts_process first"
        )
    report = read_json(report_path)
    if not _discovery_artifacts_valid(disc_dir, report):
        err = report.get("error") or "synthesized cards missing or discovery checks failed"
        raise ValueError(f"Discovery '{discovery_id}' is not verified: {err}")
    return disc_dir, report


def discover_feynarts_process(
    root: str | Path,
    final_state_fermion: str,
    requested_sector: str = "NLO_FULL",
    *,
    wolfram_bin: Path = DEFAULT_WOLFRAM,
    license_file: Path = DEFAULT_LICENSE,
    cpu_ids: list[int] | None = None,
    timeout_seconds: int = 180,
    probe_runner: Callable[[Path, str, str], dict] | None = None,
    ew_scheme_override: dict[str, object] | None = None,
    discovery_id_override: str | None = None,
) -> dict:
    """Introspect FeynArts SMbgfQCD_Anglerfish_Modified for `e- e+ -> f fbar` and synthesize cards."""
    workspace = Workspace(root)
    sec = canonicalize_sector_code(requested_sector)
    if sec not in SUPPORTED_DISCOVERY_SECTORS:
        return {
            "discovery_id": None,
            "passed": False,
            "reused_cached_discovery": False,
            "recommended_profile_id": None,
            "requested_sector": sec,
            "error": f"Unsupported requested_sector '{requested_sector}'; supported: {list(SUPPORTED_DISCOVERY_SECTORS)}",
            "checks": [],
        }

    ftok = canonicalize_fermion_token(final_state_fermion)
    if ftok == "e":
        return {
            "discovery_id": None,
            "passed": False,
            "reused_cached_discovery": False,
            "recommended_profile_id": None,
            "requested_sector": sec,
            "error": (
                "e- e+ -> e- e+ (Bhabha scattering) has massless external electrons (me=0) and t-channel exchange, "
                "outside the massive s-channel fermion-pair scope (p1^2=p2^2=0, p3^2=p4^2=m_f^2>0)."
            ),
            "checks": [],
        }
    if ftok == "nu":
        return {
            "discovery_id": None,
            "passed": False,
            "reused_cached_discovery": False,
            "recommended_profile_id": None,
            "requested_sector": sec,
            "error": "Neutrino final states are massless (m_nu=0) in SMbgfQCD_Anglerfish_Modified and outside massive pair scope (m_f > 0).",
            "checks": [],
        }
    if ftok not in DEFAULT_FERMION_MASSES_GEV:
        return {
            "discovery_id": None,
            "passed": False,
            "reused_cached_discovery": False,
            "recommended_profile_id": None,
            "requested_sector": sec,
            "error": (
                f"Unsupported or non-fermion final state '{final_state_fermion}'; "
                "expected an equal-mass massive Standard Model fermion pair (mu, tau, c, s, b, t)."
            ),
            "checks": [],
        }

    if discovery_id_override:
        identifier(discovery_id_override)
        disc_id = discovery_id_override
    else:
        disc_id = make_discovery_id(ftok, sec)
    disc_dir = workspace.directory(Path("runtime/discovery") / disc_id)
    report_path = disc_dir / "discovery_report.json"

    if report_path.is_file():
        cached = read_json(report_path)
        if _discovery_artifacts_valid(disc_dir, cached):
            return _format_discovery_packet(disc_id, disc_dir, cached, reused=True)

    if probe_runner is not None:
        report = probe_runner(disc_dir, ftok, sec)
        return _format_discovery_packet(disc_id, disc_dir, report, reused=False)

    script_path = (workspace.root / "fixtures/common/inspect_feynarts_process.wls")
    if not script_path.is_file():
        script_path = REPO_ROOT / "fixtures/common/inspect_feynarts_process.wls"
    abiss_path = workspace.root / "vendor/Abiss/Abiss.m"
    if not abiss_path.is_file():
        abiss_path = REPO_ROOT / "vendor/Abiss/Abiss.m"

    if not wolfram_bin.is_file() or not abiss_path.is_file():
        return {
            "discovery_id": disc_id,
            "passed": False,
            "reused_cached_discovery": False,
            "recommended_profile_id": None,
            "requested_sector": sec,
            "error": (
                f"Live FeynArts discovery runtime unavailable on this host "
                f"(wolfram_exists={wolfram_bin.is_file()}, abiss_exists={abiss_path.is_file()})."
            ),
            "checks": [],
        }

    tmp_dir = disc_dir / "tmp"
    tmp_dir.mkdir(exist_ok=True)
    userbase = workspace.isolated_wolfram_userbase(disc_dir / "wolfram_userbase_noinit", noinit=True)
    base_env = {
        k: v
        for k, v in os.environ.items()
        if k in {"PATH", "HOME", "USER", "LOGNAME", "LANG", "LC_ALL", "LD_LIBRARY_PATH"}
    }
    env = {
        **base_env,
        "OMP_NUM_THREADS": "1",
        "MKL_NUM_THREADS": "1",
        "OPENBLAS_NUM_THREADS": "1",
        "NUMEXPR_NUM_THREADS": "1",
        "VECLIB_MAXIMUM_THREADS": "1",
        "MPS_JOBS": "1",
        "HEP_AGENT_ROOT": str(workspace.root),
        "HEP_ABISS_PATH": str(abiss_path),
        "HEP_DISCOVERY_OUT": str(disc_dir),
        "HEP_DISCOVERY_FINAL_STATE": ftok,
        "HEP_DISCOVERY_SECTOR": sec,
        "TMPDIR": str(tmp_dir),
        "TMP": str(tmp_dir),
        "TEMP": str(tmp_dir),
        "WOLFRAM_USERBASE": str(userbase),
    }
    if ew_scheme_override is not None:
        env["HEP_DISCOVERY_EW_SCHEME_JSON"] = json.dumps(ew_scheme_override, sort_keys=True)
    if license_file.is_file():
        env["WOLFRAMINIT"] = "-pwfile " + shlex.quote(str(license_file))

    chosen_cpus = cpu_ids
    if chosen_cpus is None and hasattr(os, "sched_getaffinity"):
        avail = os.sched_getaffinity(0)
        chosen_cpus = [100] if 100 in avail else [min(avail)]

    runner = JobRunner(workspace.root)
    base_job = f"feynarts-{disc_id}"
    argv = [str(wolfram_bin), "-noinit", "-noprompt", "-script", str(script_path)]
    job_id = base_job
    job_state: dict = {}
    for sig_retry in range(1, 4):
        attempt = 1
        job_id = base_job if sig_retry == 1 else f"{base_job}-s{sig_retry}"
        while (workspace.root / "jobs" / job_id / "spec.json").exists():
            prev = runner.status(job_id)
            if prev["state"] in {"QUEUED", "RUNNING"}:
                break
            attempt += 1
            job_id = f"{base_job}-a{attempt}"
        tag = f"run{sig_retry}"
        sub_tmp = workspace.directory(disc_dir / "tmp" / tag)
        sub_ub = workspace.isolated_wolfram_userbase(disc_dir / "wolfram_userbase_noinit" / tag, noinit=True)
        sub_xdg = workspace.directory(disc_dir / "xdg" / tag)
        run_env = {
            **env,
            "TMPDIR": str(sub_tmp),
            "TMP": str(sub_tmp),
            "TEMP": str(sub_tmp),
            "WOLFRAM_USERBASE": str(sub_ub),
            "XDG_CACHE_HOME": str(workspace.directory(sub_xdg / "cache")),
            "XDG_CONFIG_HOME": str(workspace.directory(sub_xdg / "config")),
            "XDG_DATA_HOME": str(workspace.directory(sub_xdg / "data")),
            "XDG_STATE_HOME": str(workspace.directory(sub_xdg / "state")),
        }
        runner.submit(job_id, argv, cwd=disc_dir, env=run_env, timeout_seconds=timeout_seconds, cpu_ids=chosen_cpus)
        job_state = runner.wait(job_id, timeout_seconds=timeout_seconds + 5)
        if job_state.get("exit_code") not in (-11, 139):
            break

    if report_path.is_file():
        report = read_json(report_path)
        if job_state.get("state") != "SUCCEEDED" and report.get("passed") is True:
            report["passed"] = False
            report["error"] = job_state.get("error") or f"Discovery job ended in state {job_state.get('state')}"
        return _format_discovery_packet(disc_id, disc_dir, report, reused=False)

    return {
        "discovery_id": disc_id,
        "passed": False,
        "reused_cached_discovery": False,
        "recommended_profile_id": None,
        "requested_sector": sec,
        "job_id": job_id,
        "job_state": job_state.get("state"),
        "error": job_state.get("error") or f"FeynArts discovery exited without discovery_report.json (exit_code={job_state.get('exit_code')})",
        "checks": [],
    }
