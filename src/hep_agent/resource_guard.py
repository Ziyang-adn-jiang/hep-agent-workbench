"""Runtime server resource safety guard and surgical post-run transient scratch pruner.

Enforces hard server safety redlines during high-concurrency (up to 256 logical CPUs)
phase-space scans inside the confined `$HEP_AGENT_ROOT` workspace:
- Memory: pause dispatching new jobs if `MemAvailable < min_mem_available_gib` (default 130 GiB),
  and trigger emergency throttle if `MemAvailable <= hard_mem_redline_gib` (default 105 GiB,
  strictly protecting the user's `> 100 GB` requirement).
- Disk: pause dispatching new jobs if free disk on workspace root `< min_disk_free_gib`
  (default 120 GiB, i.e. > 128.8 GB decimal), and trigger emergency stop if `<= hard_disk_redline_gib`
  (default 105 GiB, strictly protecting the user's `> 100 GB` requirement).
- Post-run scratch pruning: removes transient Kira/FireFly, AMFlow2, and per-edge C++ desolver
  working directories inside completed runs while strictly preserving `code/`, all `report.json`
  files, `CONTRIBUTION_SEED_FILES` (`absolute_samples.wl`, `numeric_config.wl`,
  `boundary_request.wl`, `diffeq_systems.wl`), `transport_values.wl`, `kira_run/*/results`,
  `assembled_*.wl`, and structured calculation reports.
"""
from __future__ import annotations

from collections.abc import Iterator
import contextlib
from dataclasses import asdict, dataclass
import os
from pathlib import Path
import re
import shutil
import subprocess
import threading
import time
from typing import Callable, Literal

GIB = float(1024 ** 3)
_MEMINFO_RE = re.compile(r"^([A-Za-z0-9_()]+):\s+(\d+)\s*kB\b", re.MULTILINE | re.IGNORECASE)
KIRA_FAMILY_TRANSIENT_DIRS: tuple[str, ...] = ("sectormappings", "tmp", "firefly_saves")


def discover_available_cpu_ids() -> list[int]:
    """Return sorted logical CPU IDs available to the current process."""
    if hasattr(os, "sched_getaffinity"):
        avail = sorted(os.sched_getaffinity(0))
        if avail:
            return avail
    return list(range(max(1, os.cpu_count() or 1)))


@dataclass(frozen=True)
class KiraFamilyTier:
    """Asymmetric S/M/L resource allocation tier for a single Kira integral family."""

    tier: Literal["S", "M", "L"]
    parallel_threads: int
    max_concurrent_families: int
    estimated_mem_gib: float
    timeout_seconds: int
    estimated_seeds: int = 0
    scale_count: int = 0
    propagator_count: int = 0

    def to_dict(self) -> dict:
        return asdict(self)


def classify_kira_family_tier(
    estimated_seeds: int,
    scale_count: int,
    propagator_count: int,
    available_cpus: int = 256,
) -> KiraFamilyTier:
    """Classify a Kira family into asymmetric S / M / L resource & timeout tiers."""
    cpus = max(1, int(available_cpus))
    seeds = max(0, int(estimated_seeds))
    scales = max(0, int(scale_count))
    props = max(0, int(propagator_count))

    if seeds > 25_000 or (props >= 9 and scales >= 3 and seeds > 5_000):
        return KiraFamilyTier(
            tier="L",
            parallel_threads=min(32, cpus),
            max_concurrent_families=2,
            estimated_mem_gib=48.0,
            timeout_seconds=43200,
            estimated_seeds=seeds,
            scale_count=scales,
            propagator_count=props,
        )
    if seeds <= 2_000 and scales <= 2:
        return KiraFamilyTier(
            tier="S",
            parallel_threads=min(2, cpus),
            max_concurrent_families=32,
            estimated_mem_gib=2.0,
            timeout_seconds=900,
            estimated_seeds=seeds,
            scale_count=scales,
            propagator_count=props,
        )
    return KiraFamilyTier(
        tier="M",
        parallel_threads=min(8, cpus),
        max_concurrent_families=8,
        estimated_mem_gib=12.0,
        timeout_seconds=7200,
        estimated_seeds=seeds,
        scale_count=scales,
        propagator_count=props,
    )


@dataclass(frozen=True)
class ResourceSnapshot:
    mem_total_gib: float
    mem_available_gib: float
    disk_total_gib: float
    disk_free_gib: float
    min_mem_available_gib: float
    hard_mem_redline_gib: float
    min_disk_free_gib: float
    hard_disk_redline_gib: float
    mem_ok: bool
    disk_ok: bool
    can_dispatch: bool
    emergency_stop: bool
    reason: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)


def parse_proc_meminfo(text: str) -> tuple[float, float]:
    """Return `(mem_total_gib, mem_available_gib)` from Linux `/proc/meminfo` text."""
    kv = {m.group(1): int(m.group(2)) for m in _MEMINFO_RE.finditer(text)}
    if "MemTotal" not in kv or kv["MemTotal"] <= 0:
        raise ValueError("MemTotal missing or non-positive in /proc/meminfo")
    total_gib = kv["MemTotal"] / (1024.0 * 1024.0)
    if "MemAvailable" in kv:
        avail_gib = kv["MemAvailable"] / (1024.0 * 1024.0)
    else:
        reclaimable_cache_kb = max(
            0,
            kv.get("Cached", 0) + kv.get("SReclaimable", 0) - kv.get("Shmem", 0),
        )
        free_kb = max(0, kv.get("MemFree", 0) + kv.get("Buffers", 0) + reclaimable_cache_kb)
        avail_gib = free_kb / (1024.0 * 1024.0)
    return round(total_gib, 4), round(avail_gib, 4)


def _host_memory_gib(meminfo_path: Path = Path("/proc/meminfo")) -> tuple[float, float]:
    if meminfo_path.is_file():
        return parse_proc_meminfo(meminfo_path.read_text())
    # macOS / BSD fallback for local developer workstation tests
    try:
        total_bytes = int(
            subprocess.check_output(["sysctl", "-n", "hw.memsize"], text=True, timeout=5).strip()
        )
        vm_out = subprocess.check_output(["vm_stat"], text=True, timeout=5)
        page_size = 4096
        m_ps = re.search(r"page size of (\d+) bytes", vm_out)
        if m_ps:
            page_size = int(m_ps.group(1))
        pages_avail = 0
        for key in ("Pages free", "Pages inactive", "Pages speculative"):
            m = re.search(rf"{re.escape(key)}:\s+(\d+)\.", vm_out)
            if m:
                pages_avail += int(m.group(1))
        return round(total_bytes / GIB, 4), round((pages_avail * page_size) / GIB, 4)
    except Exception:
        return 0.0, 0.0


class ResourceGuard:
    """Hard runtime safety guard for high-concurrency scientific batch execution."""

    def __init__(
        self,
        check_path: str | Path,
        *,
        min_mem_available_gib: float = 130.0,
        hard_mem_redline_gib: float = 100.0,
        min_disk_free_gib: float = 120.0,
        hard_disk_redline_gib: float = 105.0,
        mem_reader: Callable[[], tuple[float, float]] | None = None,
        disk_reader: Callable[[Path], tuple[float, float]] | None = None,
    ) -> None:
        if hard_mem_redline_gib < 100.0 or min_mem_available_gib < hard_mem_redline_gib:
            raise ValueError("Memory thresholds must satisfy min_mem_available_gib >= hard_mem_redline_gib >= 100.0 GiB")
        if hard_disk_redline_gib < 100.0 or min_disk_free_gib < 120.0 or min_disk_free_gib < hard_disk_redline_gib:
            raise ValueError("Disk thresholds must satisfy min_disk_free_gib >= 120.0 GiB and hard_disk_redline_gib >= 100.0 GiB")
        self.check_path = Path(check_path).resolve()
        self.min_mem_available_gib = float(min_mem_available_gib)
        self.hard_mem_redline_gib = float(hard_mem_redline_gib)
        self.min_disk_free_gib = float(min_disk_free_gib)
        self.hard_disk_redline_gib = float(hard_disk_redline_gib)
        self._mem_reader = mem_reader or _host_memory_gib
        self._disk_reader = disk_reader or self._default_disk_gib
        self._lock = threading.Lock()
        self._reserved_mem_gib: float = 0.0
        self._reserved_families: int = 0

    @property
    def reserved_mem_gib(self) -> float:
        with self._lock:
            return self._reserved_mem_gib

    @staticmethod
    def _default_disk_gib(path: Path) -> tuple[float, float]:
        target = Path(path)
        while not target.exists() and target.parent != target:
            target = target.parent
        st = os.statvfs(target)
        total_gib = (st.f_blocks * st.f_frsize) / GIB
        free_gib = (st.f_bavail * st.f_frsize) / GIB
        return round(total_gib, 4), round(free_gib, 4)

    def check(self, check_path: str | Path | None = None) -> ResourceSnapshot:
        eff_path = Path(check_path).resolve() if check_path is not None else self.check_path
        mem_total, mem_avail = self._mem_reader()
        disk_total, disk_free = self._disk_reader(eff_path)
        mem_ok = mem_avail >= self.min_mem_available_gib
        disk_ok = disk_free >= self.min_disk_free_gib
        emergency = mem_avail <= self.hard_mem_redline_gib or disk_free <= self.hard_disk_redline_gib
        reasons: list[str] = []
        if not mem_ok:
            reasons.append(
                f"MemAvailable={mem_avail:.2f} GiB < threshold {self.min_mem_available_gib:.2f} GiB"
            )
        if not disk_ok:
            reasons.append(
                f"DiskFree={disk_free:.2f} GiB < threshold {self.min_disk_free_gib:.2f} GiB"
            )
        return ResourceSnapshot(
            mem_total_gib=mem_total,
            mem_available_gib=mem_avail,
            disk_total_gib=disk_total,
            disk_free_gib=disk_free,
            min_mem_available_gib=self.min_mem_available_gib,
            hard_mem_redline_gib=self.hard_mem_redline_gib,
            min_disk_free_gib=self.min_disk_free_gib,
            hard_disk_redline_gib=self.hard_disk_redline_gib,
            mem_ok=mem_ok,
            disk_ok=disk_ok,
            can_dispatch=bool(mem_ok and disk_ok and not emergency),
            emergency_stop=emergency,
            reason="; ".join(reasons) if reasons else None,
        )

    def wait_until_safe(
        self,
        check_path: str | Path | None = None,
        *,
        max_wait_seconds: float = 1800.0,
        poll_interval_seconds: float = 10.0,
        required_consecutive_ok: int = 2,
        raise_on_timeout: bool = True,
    ) -> ResourceSnapshot:
        """Wait gracefully through transient server memory/disk dips instead of single-sample aborts."""
        need_ok = max(1, int(required_consecutive_ok))
        max_wait = max(0.0, float(max_wait_seconds))
        poll_iv = max(0.001, float(poll_interval_seconds))
        start = time.monotonic()
        deadline = start + max_wait
        consecutive_ok = 0
        had_dip = False

        while True:
            snap = self.check(check_path)
            if snap.can_dispatch:
                consecutive_ok += 1
                if consecutive_ok >= need_ok:
                    return snap
                # If already healthy on initial sample, confirm rapidly without stalling healthy runs;
                # if recovering from an actual dip, honor poll_interval_seconds hysteresis.
                confirm_sleep = poll_iv if had_dip else min(poll_iv, 0.02)
                rem = deadline - time.monotonic()
                if rem <= 0.0 and had_dip:
                    break
                if rem > 0.0:
                    time.sleep(min(confirm_sleep, rem))
                continue

            had_dip = True
            consecutive_ok = 0
            # Fast-fail when physical capacity itself is below the configured floor (e.g. laptop workstation).
            if (0.0 < snap.mem_total_gib < self.min_mem_available_gib) or (
                0.0 < snap.disk_total_gib < self.min_disk_free_gib
            ):
                break
            rem = deadline - time.monotonic()
            if rem <= 0.0:
                break
            time.sleep(min(poll_iv, rem))

        if raise_on_timeout:
            waited = time.monotonic() - start
            raise RuntimeError(
                f"ResourceGuard wait_until_safe timed out after {waited:.2f}s: {snap.reason}"
            )
        return snap

    def _can_admit_kira_family_unlocked(
        self,
        tier: KiraFamilyTier,
        in_flight_mem_gib: float = 0.0,
    ) -> tuple[bool, ResourceSnapshot, str | None]:
        if float(in_flight_mem_gib) < 0.0:
            raise ValueError("in_flight_mem_gib must be non-negative")
        snap = self.check()
        mem_redline = max(100.0, self.hard_mem_redline_gib)
        disk_floor = max(120.0, self.min_disk_free_gib)
        in_flight = float(in_flight_mem_gib) + self._reserved_mem_gib
        tier_mem = max(0.0, float(tier.estimated_mem_gib))
        projected_mem = snap.mem_available_gib - in_flight - tier_mem

        reasons: list[str] = []
        if snap.emergency_stop or snap.mem_available_gib <= mem_redline:
            reasons.append(
                f"MemAvailable={snap.mem_available_gib:.2f} GiB <= hard redline {mem_redline:.2f} GiB"
            )
        elif not snap.mem_ok or snap.mem_available_gib < self.min_mem_available_gib:
            reasons.append(
                f"MemAvailable={snap.mem_available_gib:.2f} GiB < threshold {self.min_mem_available_gib:.2f} GiB"
            )
        if not snap.disk_ok or snap.disk_free_gib < disk_floor:
            reasons.append(
                f"DiskFree={snap.disk_free_gib:.2f} GiB < threshold {disk_floor:.2f} GiB"
            )
        if projected_mem < mem_redline:
            reasons.append(
                f"Projected MemAvailable={projected_mem:.2f} GiB "
                f"(avail={snap.mem_available_gib:.2f} - in_flight={in_flight:.2f} "
                f"- tier_{tier.tier}={tier_mem:.2f}) < hard redline {mem_redline:.2f} GiB"
            )
        if reasons:
            return False, snap, "; ".join(reasons)
        return True, snap, None

    def can_admit_kira_family(
        self,
        tier: KiraFamilyTier,
        in_flight_mem_gib: float = 0.0,
    ) -> tuple[bool, ResourceSnapshot, str | None]:
        """Thread-safe tier-aware admission check for sharded Kira family execution."""
        with self._lock:
            return self._can_admit_kira_family_unlocked(tier, in_flight_mem_gib=in_flight_mem_gib)

    @contextlib.contextmanager
    def reserve_kira_family(
        self,
        tier: KiraFamilyTier,
        *,
        in_flight_mem_gib: float = 0.0,
        wait: bool = False,
        max_wait_seconds: float = 1800.0,
        poll_interval_seconds: float = 10.0,
    ) -> Iterator[ResourceSnapshot]:
        """Atomically admit and reserve estimated Kira family RAM across concurrent worker threads."""
        tier_mem = max(0.0, float(tier.estimated_mem_gib))
        deadline = time.monotonic() + max(0.0, float(max_wait_seconds))
        poll_iv = max(0.001, float(poll_interval_seconds))

        while True:
            with self._lock:
                ok, snap, reason = self._can_admit_kira_family_unlocked(
                    tier, in_flight_mem_gib=in_flight_mem_gib
                )
                if ok:
                    self._reserved_mem_gib += tier_mem
                    self._reserved_families += 1
                    break
            if not wait:
                raise RuntimeError(f"ResourceGuard denied Kira family ({tier.tier}): {reason}")
            if (0.0 < snap.mem_total_gib < self.min_mem_available_gib) or (
                0.0 < snap.disk_total_gib < self.min_disk_free_gib
            ):
                raise RuntimeError(f"ResourceGuard denied Kira family ({tier.tier}): {reason}")
            rem = deadline - time.monotonic()
            if rem <= 0.0:
                raise RuntimeError(f"ResourceGuard denied Kira family ({tier.tier}): {reason}")
            time.sleep(min(poll_iv, rem))

        try:
            yield snap
        finally:
            with self._lock:
                self._reserved_mem_gib = max(0.0, self._reserved_mem_gib - tier_mem)
                self._reserved_families = max(0, self._reserved_families - 1)


def _dir_bytes(path: Path) -> int:
    if path.is_symlink():
        return 0
    if path.is_file():
        try:
            return path.stat().st_size
        except OSError:
            return 0
    total = 0
    if path.is_dir():
        for root_dir, _, files in os.walk(path, followlinks=False):
            rpath = Path(root_dir)
            for fname in files:
                fp = rpath / fname
                if not fp.is_symlink():
                    try:
                        total += fp.stat().st_size
                    except OSError:
                        pass
    return total


def prune_kira_family_scratch(
    family_dir: str | Path,
    *,
    require_verified_export: bool = True,
) -> dict:
    """Surgically delete transient scratch inside one exported Kira family directory.

    Removes `sectormappings/`, `tmp/`, and `firefly_saves/` while preserving
    `results/`, `jobs*.yaml`, `export*.yaml`, `myintegrals`, `config/`,
    `completion.json`, and `kira_minimizer_manifest.json`.
    """
    raw_dir = Path(family_dir)
    if raw_dir.is_symlink():
        raise ValueError(f"Refusing to prune symlinked Kira family directory: {raw_dir}")
    fdir = raw_dir.resolve()
    if not fdir.is_dir():
        raise ValueError(f"Invalid Kira family directory for scratch pruning: {fdir}")

    if require_verified_export:
        exported = [
            p
            for pat in ("results/*/kira_myintegrals.m", "results/*/kira_target.m")
            for p in sorted(fdir.glob(pat))
            if p.is_file() and not p.is_symlink() and p.stat().st_size > 0
        ]
        if not exported:
            raise ValueError(
                f"Refusing to prune Kira family scratch before non-empty results/*/kira_myintegrals.m or results/*/kira_target.m exists: {fdir}"
            )

    reclaimed_bytes = 0
    removed: list[str] = []
    for sub_name in KIRA_FAMILY_TRANSIENT_DIRS:
        cand = fdir / sub_name
        if not cand.exists() and not cand.is_symlink():
            continue
        if cand.is_symlink():
            try:
                cand.unlink()
            except OSError:
                pass
            removed.append(sub_name)
            continue
        resolved = cand.resolve()
        if not resolved.is_relative_to(fdir) or resolved == fdir:
            raise ValueError(f"Refusing to prune path outside Kira family directory: {resolved}")
        reclaimed_bytes += _dir_bytes(resolved)
        shutil.rmtree(resolved, ignore_errors=True)
        removed.append(sub_name)

    return {
        "family_dir": str(fdir),
        "reclaimed_bytes": reclaimed_bytes,
        "reclaimed_mib": round(reclaimed_bytes / (1024.0 * 1024.0), 3),
        "removed": removed,
    }


def prune_completed_run_scratch(root: str | Path, run_id: str) -> dict:
    """Surgically prune transient solver scratch inside `runs/<run_id>` after completion.

    Preserves 100% of:
    - `code/` snapshot (required by `native_boundary_reuse.py` script verification)
    - All `report.json`, `mathematical_report.json`, `calculation_dossier.json`, `calculation_report.md`
    - All verified boundary seed artifacts (`absolute_samples.wl`, `numeric_config.wl`,
      `boundary_request.wl`, `diffeq_systems.wl`, `bridge_report.json`, `reuse_decision.json`)
    - All transported master integrals (`transport_values.wl`, `transport_manifest.json`, `transport_config.json`)
    - All exported Kira rule tables (`kira_run/*/results/*`)
    - All assembled amplitudes (`assembled_contribution.wl`, `assembled_full_nlo.wl`, `se_vv_data.wl`, `cms_counterterms_data.wl`)
    """
    ws_root = Path(root).resolve()
    run_dir = (ws_root / "runs" / run_id).resolve()
    if not run_dir.is_dir() or run_dir.parent != ws_root / "runs":
        raise ValueError(f"Invalid run directory for scratch pruning: {run_dir}")

    removed_paths: list[str] = []
    reclaimed_bytes = 0

    def _remove(target: Path) -> None:
        nonlocal reclaimed_bytes
        if not target.exists() and not target.is_symlink():
            return
        resolved = target.resolve()
        if not resolved.is_relative_to(run_dir):
            raise ValueError(f"Refusing to prune path outside run directory: {resolved}")
        reclaimed_bytes += _dir_bytes(resolved)
        if resolved.is_dir() and not resolved.is_symlink():
            shutil.rmtree(resolved, ignore_errors=True)
        else:
            try:
                resolved.unlink()
            except OSError:
                pass
        removed_paths.append(str(resolved.relative_to(run_dir)))

    # 1. Kira transient scratch (keep `results/`, `jobs.yaml`, `export.yaml`, `myintegrals`, `report.json`)
    kira_bases = [run_dir / "kira", *sorted((run_dir / "kira/subsectors").glob("*"))]
    for kbase in kira_bases:
        kwork = kbase / "work"
        if not kwork.is_dir():
            continue
        _remove(kwork / "tmp")
        krun = kwork / "kira_run"
        if krun.is_dir():
            for fam_dir in sorted(krun.iterdir()):
                if not fam_dir.is_dir():
                    continue
                for sub_name in ("sectormappings", "tmp", "firefly_saves"):
                    _remove(fam_dir / sub_name)

    # 2. Boundary transient AMFlow2 solver cache (`cache/`, `tmp/`; keep `cpp_evidence` JSONs? Note
    #    `native_boundary_reuse.py` checks `report.json` + `CONTRIBUTION_SEED_FILES`, NOT `cpp_evidence`,
    #    while `cache/` holds the large Kira/AMFlow IBP scratch). Keep `cpp_evidence` (tiny JSONs) and
    #    all `CONTRIBUTION_SEED_FILES` (`absolute_samples.wl`, `numeric_config.wl`, `boundary_request.wl`, `diffeq_systems.wl`).
    b_bases = [run_dir / "boundary", *sorted((run_dir / "boundary/subsectors").glob("*"))]
    for bbase in b_bases:
        bwork = bbase / "work"
        if not bwork.is_dir():
            continue
        _remove(bwork / "cache")
        _remove(bwork / "tmp")

    # 3. Transport per-edge desolver intermediate dirs (`amfFam*`, `tmp/`, `seed_amfFam*.wl`, `aRidge_*.wl`, `aAngle_*.wl`);
    #    keep `transport_values.wl`, `mathematical_report.json`, `prepare_report.json`, `transport_config.json`, `transport_manifest.json`.
    t_bases = [run_dir / "transport", *sorted((run_dir / "transport/subsectors").glob("*"))]
    for tbase in t_bases:
        twork = tbase / "work"
        if not twork.is_dir():
            continue
        _remove(twork / "tmp")
        for item in sorted(twork.iterdir()):
            if item.is_dir() and item.name.startswith("amfFam"):
                _remove(item)
            elif item.is_file() and (
                item.name.startswith("seed_amfFam")
                or item.name.startswith("aRidge_amfFam")
                or item.name.startswith("aAngle_amfFam")
            ):
                _remove(item)

    # 4. Ward & Counterterms temporary ABISS scratch directories
    wwork = run_dir / "ward/work"
    if wwork.is_dir():
        _remove(wwork / "tmp")
        _remove(wwork / "cms_ct/abiss_ct_scratch")
        for mod_sub in ("neutral_2pt", "lepton_3pt", "heavy_quark_3pt"):
            _remove(wwork / mod_sub)
            _remove(wwork / f"mod_{mod_sub}")
    for wsub in sorted((run_dir / "ward/subsectors").glob("*")):
        _remove(wsub / "work/tmp")
        if (wsub / "work/kira_ward").is_dir():
            _remove(wsub / "work/kira_ward")

    # 5. Per-stage isolated Wolfram PacletManager userbases (~4 MiB .pmd3 each)
    for stage_name in ("born", "abiss", "kira", "ward", "boundary", "transport", "assembly"):
        s_bases = [run_dir / stage_name, *sorted((run_dir / stage_name / "subsectors").glob("*"))]
        for sbase in s_bases:
            swork = sbase / "work"
            if not swork.is_dir():
                continue
            _remove(swork / "wolfram_userbase")
            _remove(swork / "wolfram_userbase_noinit")

    # 6. WS-3 two-loop pipeline `stage_*` and `attempts/stage_*/*` transient solver scratch
    ws3_stage_dirs = [
        p
        for p in [*sorted(run_dir.glob("stage_*")), *sorted(run_dir.glob("attempts/stage_*/*"))]
        if p.is_dir() and not p.is_symlink()
    ]
    for sdir in ws3_stage_dirs:
        _remove(sdir / "tmp")
        _remove(sdir / "wolfram_userbase")
        _remove(sdir / "wolfram_userbase_noinit")
        for kroot in [sdir / "kira_families", *sorted(sdir.glob("alt_*_delta_kira"))]:
            if not kroot.is_dir() or kroot.is_symlink():
                continue
            for fam_dir in sorted(kroot.iterdir()):
                if not fam_dir.is_dir() or fam_dir.is_symlink():
                    continue
                for sub_name in KIRA_FAMILY_TRANSIENT_DIRS:
                    _remove(fam_dir / sub_name)
        for scr in sorted(sdir.glob("ws1_*/abiss_interf_scratch_*")):
            if scr.is_dir() and not scr.is_symlink():
                _remove(scr / "tmp")
                _remove(scr / "wolfram_userbase")
                _remove(scr / "wolfram_userbase_noinit")

    return {
        "run_id": run_id,
        "removed_count": len(removed_paths),
        "reclaimed_bytes": reclaimed_bytes,
        "reclaimed_mib": round(reclaimed_bytes / (1024.0 * 1024.0), 3),
        "removed_paths": removed_paths,
    }
