"""Regression tests for Track E boundary cliffs across `series_assembler`, `resource_guard`,
`two_loop_stage`, `paths`, `runner`/`worker`, `workflow`, and `report_template`."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from fractions import Fraction
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from unittest import mock

import mpmath as mp
import pytest

from hep_agent.amflow2_scheduler import NumericIdentityMismatchError
from hep_agent.ir_operator_2loop import IR
from hep_agent.paths import Workspace, atomic_json, read_json
from hep_agent.process_spec import ProcessCalculationSpec
from hep_agent.report_template import (
    build_two_loop_calculation_dossier,
    render_two_loop_calculation_report_markdown,
)
from hep_agent.resource_guard import (
    ResourceGuard,
    classify_kira_family_tier,
    discover_available_cpu_ids,
    parse_proc_meminfo,
    prune_completed_run_scratch,
    prune_kira_family_scratch,
)
from hep_agent.runner import JobRunner, _process_identity
from hep_agent.process_discovery import DEFAULT_WOLFRAM
from hep_agent.series_assembler import (
    FamilyAssemblyInput,
    GENERIC_SERIES_ASSEMBLE_WLS,
    _KIRA_RHS_VALIDATOR_SCHEMA,
    _VALIDATED_KIRA_RULE_SHAS,
    _compute_top_level_list_byte_ranges,
    _compute_top_level_sum_byte_ranges,
    _to_mp_complex,
    _validate_single_kira_rule_file,
    assemble_laurent_channels_python,
    audit_no_together_in_assembler,
    compute_unchopped_matched_digits,
    run_wolfram_series_assembly,
)
from hep_agent.two_loop_pipeline import run_ws3_static_audit
from hep_agent.workflow import Workflow

REPO_ROOT = Path(__file__).resolve().parents[1]
STAGE_SCRIPT = REPO_ROOT / "scripts" / "two_loop_stage.py"


def _load_stage_module():
    spec = importlib.util.spec_from_file_location("two_loop_stage_test_mod", STAGE_SCRIPT)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ---------------------------------------------------------------------------
# 1. `_to_mp_complex` 340-dps Fidelity, MPContext, Python `(a+bj)`, & Rejections
# ---------------------------------------------------------------------------
def test_to_mp_complex_full_340dps_fidelity_and_mpcontext() -> None:
    with mp.workdps(350):
        # 1a. 320-digit decimal string preserves > 315 digits (zero IEEE-754 float truncation!)
        pi_320 = mp.nstr(mp.pi, 325)
        got_pi = _to_mp_complex(pi_320, dps=340)
        assert abs(mp.re(got_pi) - mp.pi) < mp.mpf("1e-320")
        assert mp.im(got_pi) == 0

        # 1b. Subnormal/extreme exponents never underflow to 0.0 or overflow float
        tiny = _to_mp_complex("1.2345e-325", dps=340)
        assert tiny != 0
        assert abs(mp.re(tiny) - mp.mpf("1.2345e-325")) < mp.mpf("1e-650")
        wl_sci = _to_mp_complex("-4.5*^-20 + 2.25`320.*^-310*I", dps=340)
        assert abs(mp.re(wl_sci) - mp.mpf("-4.5e-20")) < mp.mpf("1e-350")
        assert abs(mp.im(wl_sci) - mp.mpf("2.25e-310")) < mp.mpf("1e-630")

        # 1c. Python complex strings emitted by `mp.nstr(mpc, 65)` (`NEW-E1`: `"(... + 0.0j)"` & `"(a-bj)"`)
        ratio_s = f"({mp.nstr(mp.sqrt(2), 80)} + 0.0j)"
        got_ratio = _to_mp_complex(ratio_s, dps=120)
        assert abs(mp.re(got_ratio) - mp.sqrt(2)) < mp.mpf("1e-78")
        assert mp.im(got_ratio) == 0

        neg_j = _to_mp_complex("(1.25 - 3.5e-250j)", dps=340)
        assert mp.re(neg_j) == mp.mpf("1.25")
        assert abs(mp.im(neg_j) + mp.mpf("3.5e-250")) < mp.mpf("1e-580")

        # 1d. Exact rationals and Wolfram CMS algebraic expressions
        cms_sq = _to_mp_complex("(911535/10000 - 136/10000*I)^2", dps=340)
        ref_cms = (mp.mpf(911535) / 10000 - mp.mpc(0, 1) * mp.mpf(136) / 10000) ** 2
        assert abs(cms_sq - ref_cms) < mp.mpf("1e-335")

        # 1e. Separate `MPContext` (e.g. `IR(dps=120).mp`) never raises TypeError
        ir = IR(dps=120)
        ctx_mpf = ir.mp.mpf("1." + "0" * 95 + "9")
        ctx_mpc = ir.mp.mpc(ctx_mpf, ir.mp.mpf("-7.5e-180"))
        assert abs(mp.re(_to_mp_complex(ctx_mpf, dps=340)) - mp.mpf("1." + "0" * 95 + "9")) < mp.mpf("1e-115")
        conv_mpc = _to_mp_complex(ctx_mpc, dps=340)
        assert abs(mp.im(conv_mpc) + mp.mpf("7.5e-180")) < mp.mpf("1e-295")

        # 1f. `compute_unchopped_matched_digits` distinguishes 18-digit string mismatch (no 70.0 false pass!)
        s_a = "3.14159265358979323846264338327950288419716939937510"
        s_b = "3.14159265358979323999999999999999999999999999999999"
        digs = compute_unchopped_matched_digits(s_a, s_b, max_digits=70.0, dps=120)
        assert 18.0 < digs < 19.0

        # 1g. Python 320-dps assembler preserves 150-digit cancellation on string inputs too
        asm = assemble_laurent_channels_python(
            coeffs_by_d0={
                4: {
                    ("FamA", (1, 1)): {0: "1"},
                    ("FamA", (1, 0)): {0: "1." + "0" * 149 + "1"},
                }
            },
            mi_values_by_d0={
                4: {
                    ("FamA", (1, 0)): {0: "1"},
                    ("FamA", (1, 1)): {0: "-1"},
                }
            },
            working_dps=320,
        )
        assert Decimal(asm["total_laurent_series"]["0"]["re"]) == Decimal("1e-150")


@pytest.mark.parametrize(
    "bad_val",
    [
        "",
        "   ",
        "NaN",
        "nan",
        "inf",
        "-inf",
        "Infinity",
        "-Infinity",
        "Indeterminate",
        "ComplexInfinity",
        "DirectedInfinity[1]",
        "1/0",
        "0^-2",
        "0``-20",
        "1.0`0",
        "not_a_number",
        float("nan"),
        float("inf"),
        complex(float("inf"), 0.0),
        Decimal("NaN"),
        Decimal("Infinity"),
    ],
)
def test_to_mp_complex_rejects_nonfinite_and_garbage(bad_val: object) -> None:
    with pytest.raises(ValueError):
        _to_mp_complex(bad_val, dps=120)


def test_to_mp_complex_rejects_mpcontext_nan_inf_and_bool() -> None:
    ir = IR(dps=80)
    with pytest.raises(ValueError):
        _to_mp_complex(ir.mp.nan, dps=80)
    with pytest.raises(ValueError):
        _to_mp_complex(ir.mp.inf, dps=80)
    with pytest.raises(TypeError):
        _to_mp_complex(True, dps=80)


# ---------------------------------------------------------------------------
# 2. String-Aware `Together` Audit, Mandatory Vouchers & `-noinit` Cold-Start
# ---------------------------------------------------------------------------
def test_audit_no_together_is_string_literal_aware(tmp_path: Path) -> None:
    assert audit_no_together_in_assembler(GENERIC_SERIES_ASSEMBLE_WLS)["passed"] is True

    sneak = tmp_path / "sneak.wls"
    sneak.write_text('Print["(*"]; x = Together[a + b]; Print["*)"];\n', encoding="utf-8")
    res_sneak = audit_no_together_in_assembler(sneak)
    assert res_sneak["passed"] is False
    assert res_sneak["together_code_hits"] == 1

    benign = tmp_path / "benign.wls"
    benign.write_text('Print["No Together used here"]; (* Together[x] *)\n', encoding="utf-8")
    res_benign = audit_no_together_in_assembler(benign)
    assert res_benign["passed"] is True
    assert res_benign["together_code_hits"] == 0


def test_mandatory_voucher_verification_and_noinit_cold_start(tmp_path: Path) -> None:
    mi_dir = tmp_path / "mi_fam"
    mi_dir.mkdir(parents=True)
    mi_wl = mi_dir / "Fam1_d4.wl"
    mi_wl.write_text('<|"d0"->4,"numeric_identity"->"EXP_NID_123","canonical_rules"->{CanonInt["Fam1",{1,0}]->1}|>\n', encoding="utf-8")
    kira_rules = mi_dir / "kira_target.m"
    kira_rules.write_text("{}", encoding="utf-8")
    fam = FamilyAssemblyInput(
        family_id="Fam1",
        kira_topology="Fam1",
        kira_rules_path=str(kira_rules),
        mi_values_by_d0={4: str(mi_wl)},
        expected_numeric_identity_by_d0={4: "EXP_NID_123"},
        ordered_masters_by_d0={4: [[1, 0]]},
    )

    # 1. Missing completion.json MUST raise NumericIdentityMismatchError (never silently skip!)
    with pytest.raises(NumericIdentityMismatchError, match="Missing mandatory completion.json"):
        run_wolfram_series_assembly(
            tmp_path / "ws1",
            families=[fam],
            contributions_by_d0={4: []},
            kinematics_and_couplings={"s": "6561"},
        )

    # 2. Corrupted completion.json -> NumericIdentityMismatchError
    (mi_dir / "completion.json").write_text("{corrupt", encoding="utf-8")
    with pytest.raises(NumericIdentityMismatchError, match="Corrupted completion.json"):
        run_wolfram_series_assembly(
            tmp_path / "ws2",
            families=[fam],
            contributions_by_d0={4: []},
            kinematics_and_couplings={"s": "6561"},
        )

    # 3. `passed: False` or tampered SHA256 or insufficient precision_goal / max_laurent_pow -> rejected!
    good_sha = hashlib.sha256(mi_wl.read_bytes()).hexdigest()
    base_voucher = {
        "passed": True,
        "d0": 4,
        "numeric_identity": "EXP_NID_123",
        "ordered_masters": [[1, 0]],
        "precision_goal": 70,
        "max_laurent_pow": 2,
        "values_wl_path": str(mi_wl),
        "values_wl_sha256": good_sha,
    }
    for bad_patch, match_str in [
        ({"passed": False}, "passed=False"),
        ({"values_wl_sha256": "0000_bad"}, "SHA256 mismatch"),
        ({"precision_goal": 20}, "precision_goal"),
        ({"max_laurent_pow": -1}, "max_laurent_pow"),
    ]:
        atomic_json(mi_dir / "completion.json", {**base_voucher, **bad_patch})
        with pytest.raises(NumericIdentityMismatchError, match=match_str):
            run_wolfram_series_assembly(
                tmp_path / "ws3",
                families=[fam],
                contributions_by_d0={4: []},
                kinematics_and_couplings={"s": "6561"},
                output_max_pow=0,
                min_max_laurent_pow=0,
                min_precision_goal=60,
            )

    # 4. Verify `-noinit` + `WOLFRAM_PACLET_ALLOW_INTERNET=0` + `wolfram_userbase_noinit` passed to JobRunner
    atomic_json(mi_dir / "completion.json", base_voucher)
    captured_submit: dict[str, object] = {}

    class _MockRunner:
        def __init__(self, _root: Path) -> None:
            pass

        def submit(self, job_id: str, argv: list[str], cwd: Path, env: dict | None = None, **kw: object) -> dict:
            captured_submit["job_id"] = job_id
            captured_submit["argv"] = argv
            captured_submit["env"] = env or {}
            captured_submit["cpu_ids"] = kw.get("cpu_ids")
            request = read_json(Path((env or {})["HEP_SERIES_ASM_REQ"]))
            digests = {}
            for dim in request["active_d0s"]:
                output = cwd / f"assembled_coeffs_dim{dim}.wl"
                output.write_text("<||>")
                digests[str(output)] = hashlib.sha256(output.read_bytes()).hexdigest()
            atomic_json(
                Path((env or {})["HEP_SERIES_ASM_REP"]),
                {"passed": True, "request_sha256": request["request_sha256"], "outputs_sha256": digests,
                 "assembled_laurent_series": []},
            )
            return {"state": "SUCCEEDED"}

        def wait(self, _job_id: str, timeout_seconds: float = 30.0) -> dict:
            return {"state": "SUCCEEDED"}

    with mock.patch("hep_agent.series_assembler.ResourceGuard") as m_rg, mock.patch(
        "hep_agent.series_assembler.JobRunner", _MockRunner
    ):
        inst = m_rg.return_value
        snap_ok = mock.MagicMock(can_dispatch=True)
        snap_ok.to_dict.return_value = {"can_dispatch": True}
        inst.wait_until_safe.return_value = snap_ok
        inst.check.return_value = snap_ok
        rep = run_wolfram_series_assembly(
            tmp_path / "ws_ok",
            families=[fam],
            contributions_by_d0={4: []},
            kinematics_and_couplings={"s": "6561"},
            job_id="test-noinit-job",
        )
    assert rep["passed"] is True
    argv_used = list(captured_submit["argv"])  # type: ignore[arg-type]
    env_used = dict(captured_submit["env"])  # type: ignore[arg-type]
    assert "-nopaclet" in argv_used
    assert "-noinit" in argv_used
    assert "-noprompt" in argv_used
    assert env_used["WOLFRAM_PACLET_ALLOW_INTERNET"] == "0"
    assert env_used["WOLFRAM_USERBASE"].endswith("wolfram_userbase_noinit")


# ---------------------------------------------------------------------------
# 3. `ResourceGuard`: Hysteresis Backoff, Thread Reservation, `/proc/meminfo`, Pruner
# ---------------------------------------------------------------------------
def test_resource_guard_wait_until_safe_and_thread_reservation(tmp_path: Path) -> None:
    # 1. Defaults match unified server policy: min_mem=130, hard_mem=100, min_disk=120
    rg_def = ResourceGuard(tmp_path / "deep" / "uncreated" / "leaf")
    assert rg_def.min_mem_available_gib == 130.0
    assert rg_def.hard_mem_redline_gib == 100.0
    assert rg_def.min_disk_free_gib == 120.0
    # Multi-level uncreated check_path walks ancestors cleanly without FileNotFoundError
    tot_d, free_d = ResourceGuard._default_disk_gib(tmp_path / "a" / "b" / "c" / "d")
    assert tot_d > 0.0 and free_d >= 0.0

    # 2. `wait_until_safe` rides out transient single-sample dips (including < 100 GiB spikes)
    seq = iter([(3024.0, 73.82), (3024.0, 118.0), (3024.0, 2500.0), (3024.0, 2510.0)])
    rg_dip = ResourceGuard(
        tmp_path,
        mem_reader=lambda: next(seq, (3024.0, 2510.0)),
        disk_reader=lambda _: (4000.0, 800.0),
    )
    snap_recovered = rg_dip.wait_until_safe(
        max_wait_seconds=2.0, poll_interval_seconds=0.01, required_consecutive_ok=2
    )
    assert snap_recovered.can_dispatch is True
    assert snap_recovered.mem_available_gib == 2510.0

    # Persistent exhaustion raises RuntimeError by default
    rg_stuck = ResourceGuard(
        tmp_path,
        mem_reader=lambda: (3024.0, 95.0),
        disk_reader=lambda _: (4000.0, 800.0),
    )
    with pytest.raises(RuntimeError, match="timed out"):
        rg_stuck.wait_until_safe(max_wait_seconds=0.03, poll_interval_seconds=0.01)

    # 3. `can_admit_kira_family` enforces `min_mem_available_gib` AND thread-safe `reserve_kira_family`
    tier_s = classify_kira_family_tier(500, 2, 7, available_cpus=96)
    tier_l = classify_kira_family_tier(30_000, 3, 9, available_cpus=96)
    rg_115 = ResourceGuard(
        tmp_path,
        min_mem_available_gib=130.0,
        hard_mem_redline_gib=105.0,
        mem_reader=lambda: (3024.0, 115.0),
        disk_reader=lambda _: (4000.0, 800.0),
    )
    ok_115, snap_115, _ = rg_115.can_admit_kira_family(tier_s)
    assert snap_115.can_dispatch is False
    assert ok_115 is False

    # Concurrent 2 x 48 GiB Tier-L workers on 175 GiB host (hard=105): at most ONE can reserve simultaneously!
    rg_race = ResourceGuard(
        tmp_path,
        min_mem_available_gib=130.0,
        hard_mem_redline_gib=105.0,
        mem_reader=lambda: (3024.0, 175.0),
        disk_reader=lambda _: (4000.0, 800.0),
    )

    def _worker_try(_i: int) -> bool:
        try:
            with rg_race.reserve_kira_family(tier_l, wait=False):
                time.sleep(0.05)
                return True
        except RuntimeError:
            return False

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(_worker_try, range(2)))
    assert sorted(outcomes) == [False, True]
    assert rg_race.reserved_mem_gib == 0.0


def test_parse_proc_meminfo_shmem_and_ws3_scratch_pruning(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="MemTotal"):
        parse_proc_meminfo("MemAvailable: 1000 kB\n")
    assert parse_proc_meminfo("MemTotal: 268435456 kB\nMemAvailable: CORRUPT\n") == (256.0, 0.0)

    shmem_txt = (
        f"MemTotal:       {256 * 1024 * 1024} kB\n"
        f"MemFree:        {25 * 1024 * 1024} kB\n"
        f"Buffers:        {5 * 1024 * 1024} kB\n"
        f"Cached:         {150 * 1024 * 1024} kB\n"
        f"Shmem:          {148 * 1024 * 1024} kB\n"
    )
    tot, avail = parse_proc_meminfo(shmem_txt)
    assert tot == 256.0
    assert avail == 32.0  # 25 + 5 + (150 - 148) = 32 GiB (not 180 GiB!)

    # `prune_kira_family_scratch` accepts WS-3 `results/*/kira_target.m`
    fdir = tmp_path / "kira_ws3"
    (fdir / "results" / "Topo1").mkdir(parents=True)
    (fdir / "results" / "Topo1" / "kira_target.m").write_text("{Topo1[1,1] -> 1}\n", encoding="utf-8")
    (fdir / "firefly_saves").mkdir()
    (fdir / "firefly_saves" / "ff.save").write_bytes(b"a" * 4096)
    pr_fam = prune_kira_family_scratch(fdir, require_verified_export=True)
    assert pr_fam["reclaimed_bytes"] == 4096
    assert (fdir / "results" / "Topo1" / "kira_target.m").is_file()

    # `prune_completed_run_scratch` cleans WS-3 `stage_*` & `attempts/stage_*/*` scratch while keeping rules
    ws_p = tmp_path / "ws_prune"
    s4_f = ws_p / "runs" / "r1" / "stage_4_kira_reduction" / "kira_families" / "T1"
    s4_a = ws_p / "runs" / "r1" / "attempts" / "stage_4_kira_reduction" / "0002" / "kira_families" / "T1"
    (s4_f / "results" / "T1").mkdir(parents=True)
    (s4_f / "results" / "T1" / "kira_target.m").write_text("{}\n", encoding="utf-8")
    (s4_f / "firefly_saves").mkdir(parents=True)
    (s4_f / "firefly_saves" / "x.bin").write_bytes(b"x" * 8192)
    (s4_a / "tmp").mkdir(parents=True)
    (s4_a / "tmp" / "y.bin").write_bytes(b"y" * 8192)
    pr_run = prune_completed_run_scratch(ws_p, "r1")
    assert pr_run["reclaimed_bytes"] == 16384
    assert (s4_f / "results" / "T1" / "kira_target.m").is_file()
    assert not (s4_f / "firefly_saves").exists()
    assert not (s4_a / "tmp").exists()


# ---------------------------------------------------------------------------
# 4. `two_loop_stage.py`, `paths.py`, `runner.py`/`worker.py`, `workflow.py`, `report_template.py`
# ---------------------------------------------------------------------------
def test_two_loop_stage_cpu_discovery_confinement_and_latest_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert run_ws3_static_audit(REPO_ROOT)["passed"] is True
    mod = _load_stage_module()

    monkeypatch.delenv("HEP_CPU_IDS", raising=False)
    all_cpus = discover_available_cpu_ids()
    assert len(all_cpus) >= 1
    assert mod.resolve_stage_cpu_ids("") == all_cpus
    assert mod.resolve_stage_cpu_ids("0,2-4") == [0, 2, 3, 4]

    # `_latest_stage_dir` ignores crashed (no report.json) and failed (`passed: False`) retry attempts
    run_dir = tmp_path / "runs" / "r_lat"
    tid = "stage_3_two_loop_ir_and_pak_dedup"
    att1 = run_dir / tid
    att2 = run_dir / "attempts" / tid / "0002"
    att1.mkdir(parents=True)
    att2.mkdir(parents=True)
    atomic_json(att1 / "report.json", {"passed": True})
    assert mod._latest_stage_dir(run_dir, tid) == att1
    atomic_json(att2 / "report.json", {"passed": False})
    assert mod._latest_stage_dir(run_dir, tid) == att1
    atomic_json(att2 / "report.json", {"passed": True})
    assert mod._latest_stage_dir(run_dir, tid) == att2

    # CLI `--report` outside `--root` AND bogus `--stage` in HEP_INTEGRATION_TEST_MODE=1 MUST fail closed!
    ws_in = tmp_path / "ws_in"
    ws_out = tmp_path / "ws_out"
    ws_in.mkdir()
    ws_out.mkdir()
    sp = ProcessCalculationSpec.model_validate(
        {
            "spec_id": "stage_cli_guard",
            "reaction": {"initial": ["e-", "e+"], "final": ["b", "b~"]},
            "perturbative_order": {"loop_order": 2},
            "kinematics": {"mandelstam_point": {"s": "6561", "t": "-956"}},
        }
    )
    sp_path = ws_in / "spec.json"
    sp.to_json_file(sp_path)

    escaped_rep = ws_out / "escaped.json"
    p_esc = subprocess.run(
        [
            sys.executable,
            str(STAGE_SCRIPT),
            "--root",
            str(ws_in),
            "--run-id",
            "r1",
            "--stage",
            "discover_and_born",
            "--spec",
            str(sp_path),
            "--output-dir",
            str(ws_in / "out"),
            "--report",
            str(escaped_rep),
        ],
        capture_output=True,
        text=True,
        env={**os.environ, "HEP_INTEGRATION_TEST_MODE": "1"},
    )
    assert p_esc.returncode != 0
    assert not escaped_rep.exists()

    p_bad_stage = subprocess.run(
        [
            sys.executable,
            str(STAGE_SCRIPT),
            "--root",
            str(ws_in),
            "--run-id",
            "r2",
            "--stage",
            "bogus_stage_name",
            "--spec",
            str(sp_path),
            "--output-dir",
            str(ws_in / "out2"),
            "--report",
            str(ws_in / "out2" / "rep.json"),
        ],
        capture_output=True,
        text=True,
        env={**os.environ, "HEP_INTEGRATION_TEST_MODE": "1"},
    )
    assert p_bad_stage.returncode != 0
    assert not (ws_in / "out2" / "rep.json").exists()


def test_atomic_json_thread_safety_and_hep_write_root_confinement(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fenced = tmp_path / "fenced"
    outside = tmp_path / "outside"
    fenced.mkdir()
    outside.mkdir()
    monkeypatch.setenv("HEP_WRITE_ROOT", str(fenced))

    ws = Workspace(fenced / "sub")
    with pytest.raises(ValueError, match="HEP_WRITE_ROOT"):
        atomic_json(outside / "escape.json", {"bad": 1})

    target = ws.root / "concurrent.json"
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(lambda i: atomic_json(target, {"idx": i}), range(32)))
    assert "idx" in read_json(target)


def test_nested_jobrunner_cancellation_and_timeout_propagate_to_subjobs(tmp_path: Path) -> None:
    ws_dir = tmp_path / "jr_nested"
    work = ws_dir / "work"
    work.mkdir(parents=True)
    runner = JobRunner(ws_dir)

    inner_pid_file = work / "inner.pid"
    inner_py = work / "inner.py"
    inner_py.write_text(
        "import os, pathlib, signal, time\n"
        "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
        f"pathlib.Path({str(inner_pid_file)!r}).write_text(str(os.getpid()))\n"
        "time.sleep(60)\n",
        encoding="utf-8",
    )
    outer_py = work / "outer.py"
    outer_py.write_text(
        "import pathlib, sys\n"
        f"sys.path.insert(0, {str(REPO_ROOT / 'src')!r})\n"
        "from hep_agent.runner import JobRunner\n"
        f"r = JobRunner({str(ws_dir)!r})\n"
        f"r.submit('inner-job-1', argv=[{sys.executable!r}, {str(inner_py)!r}], cwd=pathlib.Path({str(work)!r}), timeout_seconds=60)\n"
        "r.wait('inner-job-1', timeout_seconds=60)\n",
        encoding="utf-8",
    )
    runner.submit("outer-job-1", argv=[sys.executable, str(outer_py)], cwd=work, timeout_seconds=60)
    deadline = time.monotonic() + 10.0
    while not inner_pid_file.is_file() and time.monotonic() < deadline:
        time.sleep(0.05)
    assert inner_pid_file.is_file()
    inner_pid = int(inner_pid_file.read_text().strip())
    assert _process_identity(inner_pid) is not None

    runner.cancel("outer-job-1")
    outer_st = runner.wait("outer-job-1", timeout_seconds=15.0)
    assert outer_st["state"] == "CANCELLED"
    inner_st = runner.status("inner-job-1")
    assert inner_st["state"] == "CANCELLED"
    assert _process_identity(inner_pid) is None


def test_workflow_stage4_retry_passes_previous_output_and_report_template_gates_nc(tmp_path: Path) -> None:
    # 1. `Workflow.retry_task` sets `HEP_KIRA_PREVIOUS_OUTPUT` on `stage_4_kira_reduction`
    ws_wf = tmp_path / "ws_wf"
    out_s4 = ws_wf / "runs" / "r_s4" / "stage_4_kira_reduction"
    plan = [
        {
            "task_id": "stage_4_kira_reduction",
            "argv": [sys.executable, "-c", "import sys; sys.exit(2)"],
            "cwd": str(out_s4),
            "output_dir": str(out_s4),
            "report_path": str(out_s4 / "report.json"),
            "depends_on": [],
            "timeout_seconds": 30,
            "cpu_ids": [discover_available_cpu_ids()[0]],
            "env": {},
        }
    ]
    wf = Workflow(ws_wf)
    wf.start(
        "r_s4",
        {
            "process": "e- e+ -> Z H",
            "loop_order": 2,
            "scope": "stage4 retry env check",
            "conventions": {"scheme": "CMS"},
            "execution_mode": "integration_test",
        },
        plan,
    )
    wf.resume("r_s4", {"approved": True, "reviewer": "test_harness", "note": "ok"})
    st_fail = wf.watch("r_s4", timeout_seconds=15.0, poll_interval=0.05)
    assert st_fail["status"] == "FAILED"
    st_retried = wf.retry_task("r_s4", "stage_4_kira_reduction", reason="retry s4")
    wf.watch("r_s4", timeout_seconds=15.0, poll_interval=0.05)
    s4_task = st_retried["state"]["plan"][0]
    assert s4_task["env"]["HEP_KIRA_PREVIOUS_OUTPUT"] == str(out_s4.resolve())

    # 2. `report_template.py` locks `gate5_unlocked` when `negative_controls.passed` is False!
    dossier_failed_nc = build_two_loop_calculation_dossier(
        ws_wf,
        "r_s4",
        consistency_gates={
            "l1_anti_hardcoding_passed": True,
            "l2_algebraic_closure_passed": True,
            "l3_self_consistency_passed": True,
        },
        negative_controls={"passed": False, "controls": {}},
        blind_benchmark={"passed": True},
    )
    assert dossier_failed_nc["consistency_gates"]["gate5_unlocked"] is False
    assert dossier_failed_nc["blind_benchmark"]["status"] == "LOCKED"
    rep_md = render_two_loop_calculation_report_markdown(
        ws_wf, "r_s4", dossier=dossier_failed_nc, write_files=False
    )
    assert rep_md["gate5_unlocked"] is False


# ---------------------------------------------------------------------------
# 5. Stage II `speedup-e`: Byte-Range Splitters, Fast Homomorphism Validator,
#    Content-Addressed `.mx` Cache Reuse, & Multi-Kernel Parallel Assembly
# ---------------------------------------------------------------------------
def test_top_level_sum_and_list_byte_range_splitters() -> None:
    # 1. Sum splitter preserves scientific notation, Wolfram precision tags, comments, strings, & E+x
    raw_sum = (
        b"(* header + - *)\n"
        b'((-1.25e-5 + 3.5*^-20)*CanonInt["fam_a", {1, 1}])'
        b' + (2.0`320^-4 * E + CanonInt["fam_b", {1, 0}])'
        b' - ((7/3)*CanonInt["fam_c", {0, 1}])\n'
    )
    sum_ranges = _compute_top_level_sum_byte_ranges(raw_sum, min_chunk_bytes=20)
    assert len(sum_ranges) >= 2
    slices = [raw_sum[s - 1 : e].decode("utf-8").strip() for s, e in sum_ranges]
    assert len(slices) == len(sum_ranges)
    assert slices[1].startswith("+") or slices[1].startswith("-")

    # Outer-parenthesized sum unwraps cleanly and splits inner top-level terms
    wrapped_sum = b"(" + b" + ".join(f'({k}/7)*CanonInt["fam", {{1, 1}}]'.encode() for k in range(1, 12)) + b");\n"
    w_ranges = _compute_top_level_sum_byte_ranges(wrapped_sum, min_chunk_bytes=30)
    assert len(w_ranges) >= 3
    rejoined = "".join(wrapped_sum[s - 1 : e].decode("utf-8") for s, e in w_ranges)
    assert "CanonInt" in rejoined and not rejoined.endswith(";")

    # E+CanonInt splits cleanly when E is a symbol, while 1.5E+3 does NOT split mid-literal
    sym_e = b"E+CanonInt[\"f\",{1,1}]+1.5E+3*CanonInt[\"f\",{1,0}]-2.5e-4*CanonInt[\"f\",{0,1}]"
    e_ranges = _compute_top_level_sum_byte_ranges(sym_e, min_chunk_bytes=8)
    assert len(e_ranges) >= 2
    for s, e in e_ranges:
        frag = sym_e[s - 1 : e].decode("utf-8")
        assert not frag.endswith(("1.5E", "2.5e"))

    # Unbalanced expression returns []
    assert _compute_top_level_sum_byte_ranges(b"(a + b + c", min_chunk_bytes=2) == []

    # 2. Kira rule list splitter splits only at outer `{ ... }` commas (never inside `fam[1, 1]`)
    rule_items = [f"fam[{k}, 1] -> ((d - {k})/(2*d - 8))*fam[1, 1]" for k in range(2, 14)]
    raw_list = ("{\n" + ",\n".join(rule_items) + "\n};\n").encode("utf-8")
    list_ranges = _compute_top_level_list_byte_ranges(raw_list, min_chunk_bytes=45)
    assert len(list_ranges) >= 3
    reconstructed_items = []
    for s, e in list_ranges:
        seg = raw_list[s - 1 : e].decode("utf-8").strip()
        assert seg and not seg.startswith(",") and not seg.endswith(",")
        reconstructed_items.extend(x.strip() for x in seg.split(",\n") if x.strip())
    assert reconstructed_items == rule_items


def test_fast_large_kira_rhs_validator_and_sha256_cache(tmp_path: Path) -> None:
    stamp_dir = tmp_path / "validated_kira_rules"
    stamp_dir.mkdir(parents=True)

    # Build > 4 KiB homogeneous linear Kira rule (exercises _fast_validate_large_kira_rhs_no_imunit)
    terms = [f"(({k}*d^2 + s - {k}*t)/((2*d - {k + 3})*(s + {k}*mb2)))*fam[1, {1 + (k % 2)}]" for k in range(1, 90)]
    valid_text = "{fam[3, 2] -> " + " + ".join(terms) + "}\n"
    valid_bytes = valid_text.encode("utf-8")
    assert len(valid_bytes) > 4096
    valid_sha = hashlib.sha256(valid_bytes).hexdigest()

    assert _validate_single_kira_rule_file(valid_bytes, valid_sha, "valid_kira.m", stamp_dir) is False
    assert _validate_single_kira_rule_file(valid_bytes, valid_sha, "valid_kira.m", stamp_dir) is True

    # Persistent disk SHA256 stamp also satisfies fresh-process cache lookup when in-memory set is cleared
    atomic_json(
        stamp_dir / f"{valid_sha}.json",
        {"schema": _KIRA_RHS_VALIDATOR_SCHEMA, "kira_rules_sha256": valid_sha},
    )
    _VALIDATED_KIRA_RULE_SHAS.discard(valid_sha)
    assert _validate_single_kira_rule_file(valid_bytes, valid_sha, "valid_kira.m", stamp_dir) is True

    # Exact algebraic zero scalar cancellation `(d - d)` on > 4 KiB rule still passes via exact fallback!
    zero_cancel_bytes = ("{fam[3, 2] -> " + " + ".join(terms) + " + (d - d)}\n").encode("utf-8")
    zc_sha = hashlib.sha256(zero_cancel_bytes).hexdigest()
    assert _validate_single_kira_rule_file(zero_cancel_bytes, zc_sha, "zc_kira.m", None) is False

    # Rejects > 4 KiB inhomogeneous affine RHS, nonlinear integral, zero divisor, and poisoned symbols!
    for bad_tail, err_pat in [
        (" + 1", "Invalid Kira RHS"),
        (" + fam[1, 1]*fam[1, 2]", "Nonlinear integral"),
        (" + fam[1, 1]/(d - d)", "zero divisor"),
        (" + ComplexInfinity*fam[1, 1]", "Invalid symbol"),
    ]:
        bad_bytes = ("{fam[3, 2] -> " + " + ".join(terms) + bad_tail + "}\n").encode("utf-8")
        bad_sha = hashlib.sha256(bad_bytes).hexdigest()
        with pytest.raises(ValueError, match=err_pat):
            _validate_single_kira_rule_file(bad_bytes, bad_sha, "bad_kira.m", None)


@pytest.mark.skipif(not DEFAULT_WOLFRAM.is_file(), reason="Requires native WolframKernel")
def test_native_precompiled_mx_cache_reuse_tamper_guard_and_parallel_chunks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    snap_ok = mock.MagicMock(can_dispatch=True)
    snap_ok.to_dict.return_value = {"can_dispatch": True}
    monkeypatch.setattr("hep_agent.series_assembler.ResourceGuard.wait_until_safe", lambda *a, **kw: snap_ok)
    monkeypatch.setattr("hep_agent.series_assembler.ResourceGuard.check", lambda *a, **kw: snap_ok)

    ws_root = tmp_path / "ws_speedup_e"
    cache_dir = ws_root / "custom_kira_cache"
    src_dir = tmp_path / "inputs"
    src_dir.mkdir(parents=True)

    # Build multi-rule Kira table with CMS `imunit` cancellation + squared-mass alias `mw2`
    kira_rules = src_dir / "kira_target.m"
    rule_lines = [
        "fam[2, 1] -> ((d - 3)/(d - 4))*fam[1, 1] + (mw2/(s + t))*fam[1, 0]",
        "fam[3, 1] -> (fam[1, 1]/(1 + imunit^2) + imunit^2*fam[1, 1]/(1 + imunit^2)) + ((2*d - 5)/s)*fam[1, 0]",
    ]
    for k in range(4, 14):
        rule_lines.append(f"fam[{k}, 1] -> (({k} + d)/(s - {k}))*fam[1, 1] - ({k}/(s + mb2))*fam[1, 0]")
    kira_rules.write_text("{\n" + ",\n".join(rule_lines) + "\n}\n", encoding="utf-8")

    # Certified 320-digit MI pack (`fam[1,1]` starts at eps^-3 so `1/(d-4)*fam[1,1]` hits eps^-4!)
    mi_wl = src_dir / "fam_d4.wl"
    mi_wl.write_text(
        '<|"d0" -> 4, "numeric_identity" -> "NID_SPEEDUP_E_D4", "max_laurent_pow" -> 6, '
        '"canonical_rules" -> {'
        'CanonInt["fam", {1, 1}] -> SeriesData[eps, 0, {3/7, -5/11, 2, 13/17, 1, 1/3, 1/5, 1/7, 1/9, 1/11}, -3, 7, 1], '
        'CanonInt["fam", {1, 0}] -> SeriesData[eps, 0, {1/5, 2/9, -1/3, 4/7, 1 + 10^-180, -1/2, 1/4, 1/6, 1/8, 1/10}, -3, 7, 1]'
        '}|>\n',
        encoding="utf-8",
    )
    mi_sha = hashlib.sha256(mi_wl.read_bytes()).hexdigest()
    atomic_json(
        src_dir / "completion.json",
        {
            "passed": True,
            "d0": 4,
            "numeric_identity": "NID_SPEEDUP_E_D4",
            "ordered_masters": [[1, 1], [1, 0]],
            "precision_goal": 100,
            "max_laurent_pow": 6,
            "values_wl_path": str(mi_wl),
            "values_wl_sha256": mi_sha,
        },
    )
    fam = FamilyAssemblyInput(
        family_id="fam",
        kira_topology="fam",
        kira_rules_path=str(kira_rules),
        mi_values_by_d0={4: str(mi_wl)},
        expected_numeric_identity_by_d0={4: "NID_SPEEDUP_E_D4"},
        ordered_masters_by_d0={4: [[1, 1], [1, 0]]},
        kira_squared_aliases={"mw2": "(3 + I)^2"},
    )

    # Multi-term contribution file exercising:
    # - top-level sum chunking across subkernels
    # - cross-chunk cancelling scalar terms (+19 in first term and -19 in last term!)
    # - `E` symbol escaping + `muR^(4*eps)` scale dependence + 180-digit cancellation
    contrib = src_dir / "1pr_heavy_test.m"
    c_terms = [
        '19 + (muR^(4*eps) * (E + mw2/s)) * CanonInt["fam", {2, 1}]',
        '(muR^(4*eps) * (3/5)) * CanonInt["fam", {3, 1}]',
        '(-muR^(4*eps)) * CanonInt["fam", {1, 0}]',
        '(muR^(4*eps)) * CanonInt["fam", {1, 0}]',
    ]
    for k in range(4, 14):
        c_terms.append(f'(muR^(4*eps) * ({k}/13) * (1 + eps/{k})) * CanonInt["fam", {{{k}, 1}}]')
    c_terms.append("-19")
    contrib.write_text(" + ".join(c_terms) + "\n", encoding="utf-8")

    kc = {"s": "6561", "t": "-956", "mb": "209/50", "mw2": "7", "E": "11"}

    # 1. Cold `mu1` single-kernel baseline (`parallel_kernels=1`) -> populates precompiled `.mx` cache
    rep_serial_mu1 = run_wolfram_series_assembly(
        ws_root,
        families=[fam],
        contributions_by_d0={4: [contrib]},
        kinematics_and_couplings=kc,
        active_d0s=(4,),
        loop_order=2,
        working_precision=320,
        output_max_pow=0,
        min_precision_goal=80,
        require_numeric_identity=True,
        strict_unknown_families=True,
        mu_r="81",
        parallel_kernels=1,
        precompiled_kira_cache_dir=cache_dir,
        job_id="test-serial-mu1",
    )
    assert rep_serial_mu1["passed"] is True
    assert rep_serial_mu1["together_used"] is True
    assert rep_serial_mu1["kira_cache"]["kira_misses"] == 1
    assert rep_serial_mu1["kira_cache"]["kira_hits"] == 0

    # 2. Warm `mu2` (`mu_r="162"`, `parallel_kernels=2`) -> 100% Kira & MI `.mx` cache HIT + parallel chunking!
    rep_par_mu2 = run_wolfram_series_assembly(
        ws_root,
        families=[fam],
        contributions_by_d0={4: [contrib]},
        kinematics_and_couplings=kc,
        active_d0s=(4,),
        loop_order=2,
        working_precision=320,
        output_max_pow=0,
        min_precision_goal=80,
        require_numeric_identity=True,
        strict_unknown_families=True,
        mu_r="162",
        parallel_kernels=2,
        precompiled_kira_cache_dir=cache_dir,
        job_id="test-par-mu2",
    )
    assert rep_par_mu2["passed"] is True
    assert rep_par_mu2["kira_cache"]["kira_hits"] == 1
    assert rep_par_mu2["kira_cache"]["kira_misses"] == 0
    assert rep_par_mu2["kira_cache"]["mi_hits"] == 1
    assert rep_par_mu2["kira_cache"]["parallel_kernels_launched"] == 2

    # Verify exact 300+ digit RG covariance: W(eps; mu2) == (mu2/mu1)^(4*eps) * W(eps; mu1)
    with mp.workdps(340):
        ser1 = {
            int(r["eps_order"]): _to_mp_complex({"re": r["re"], "im": r["im"]}, dps=340)
            for r in rep_serial_mu1["assembled_laurent_series"]
        }
        ser2 = {
            int(r["eps_order"]): _to_mp_complex({"re": r["re"], "im": r["im"]}, dps=340)
            for r in rep_par_mu2["assembled_laurent_series"]
        }
        ell = mp.mpf(4) * mp.log(mp.mpf(162) / mp.mpf(81))
        for pw in range(-4, 1):
            expected_mu2 = mp.mpc(0, 0)
            fact = mp.mpf(1)
            epow = mp.mpf(1)
            for n in range(0, pw + 5):
                if n > 0:
                    fact *= n
                    epow *= ell
                if (pw - n) in ser1:
                    expected_mu2 += ser1[pw - n] * (epow / fact)
            assert abs(ser2[pw] - expected_mu2) < mp.mpf("1e-310"), f"eps^{pw} diff={abs(ser2[pw] - expected_mu2)}"

    # 3. Cold parallel compilation (`parallel_kernels=2`) on fresh cache_dir2 matches serial `mu1` to < 10^-315,
    #    and `precompiled_kira_cache_dir` outside workspace_root is strictly refused!
    with pytest.raises(ValueError, match="Write outside workspace refused"):
        run_wolfram_series_assembly(
            ws_root / "sub_par",
            families=[fam],
            contributions_by_d0={4: [contrib]},
            kinematics_and_couplings=kc,
            precompiled_kira_cache_dir=ws_root / "escaped_cache",
        )

    cache_dir2 = ws_root / "sub_par" / "custom_kira_cache_cold_par"
    rep_par_mu1 = run_wolfram_series_assembly(
        ws_root / "sub_par",
        families=[fam],
        contributions_by_d0={4: [contrib]},
        kinematics_and_couplings=kc,
        active_d0s=(4,),
        loop_order=2,
        working_precision=320,
        output_max_pow=0,
        min_precision_goal=80,
        require_numeric_identity=True,
        strict_unknown_families=True,
        mu_r="81",
        parallel_kernels=2,
        precompiled_kira_cache_dir=cache_dir2,
        job_id="test-par-cold-mu1",
    )
    assert rep_par_mu1["passed"] is True
    assert rep_par_mu1["together_used"] is True
    assert rep_par_mu1["kira_cache"]["kira_misses"] == 1
    assert rep_par_mu1["kira_cache"]["parallel_kernels_launched"] == 2
    with mp.workdps(340):
        for r_ser, r_par in zip(
            rep_serial_mu1["assembled_laurent_series"], rep_par_mu1["assembled_laurent_series"], strict=True
        ):
            assert r_ser["eps_order"] == r_par["eps_order"]
            v_s = _to_mp_complex({"re": r_ser["re"], "im": r_ser["im"]}, dps=340)
            v_p = _to_mp_complex({"re": r_par["re"], "im": r_par["im"]}, dps=340)
            assert abs(v_s - v_p) < mp.mpf("1e-315")

    # 3b. Unit renormalization scale `mu_r="1"` with `muR^(4*eps)` expands cleanly without `1.`320^(4*eps) stall!
    rep_par_mu_unit = run_wolfram_series_assembly(
        ws_root / "sub_par",
        families=[fam],
        contributions_by_d0={4: [contrib]},
        kinematics_and_couplings=kc,
        active_d0s=(4,),
        loop_order=2,
        working_precision=320,
        output_max_pow=0,
        min_precision_goal=80,
        require_numeric_identity=True,
        strict_unknown_families=True,
        mu_r="1",
        parallel_kernels=2,
        precompiled_kira_cache_dir=cache_dir2,
        job_id="test-par-warm-mu-unit",
    )
    assert rep_par_mu_unit["passed"] is True
    assert rep_par_mu_unit["kira_cache"]["kira_hits"] == 1
    with mp.workdps(340):
        ser_unit = {
            int(r["eps_order"]): _to_mp_complex({"re": r["re"], "im": r["im"]}, dps=340)
            for r in rep_par_mu_unit["assembled_laurent_series"]
        }
        ell_u = mp.mpf(4) * mp.log(mp.mpf(81))
        for pw in range(-4, 1):
            exp_u = mp.mpc(0, 0)
            fact = mp.mpf(1)
            epow = mp.mpf(1)
            for n in range(0, pw + 5):
                if n > 0:
                    fact *= n
                    epow *= ell_u
                if (pw - n) in ser_unit:
                    exp_u += ser_unit[pw - n] * (epow / fact)
            assert abs(ser1[pw] - exp_u) < mp.mpf("1e-310")

    # 4. Tamper 1 byte of cached `.mx` file -> `FileHash` guard fails closed!
    mx_files = sorted(cache_dir.glob("kira_*.mx"))
    assert len(mx_files) == 1
    orig_mx = mx_files[0].read_bytes()
    mx_files[0].write_bytes(orig_mx[:-1] + bytes([orig_mx[-1] ^ 0xFF]))
    rep_tampered = run_wolfram_series_assembly(
        ws_root,
        families=[fam],
        contributions_by_d0={4: [contrib]},
        kinematics_and_couplings=kc,
        active_d0s=(4,),
        loop_order=2,
        working_precision=320,
        output_max_pow=0,
        min_precision_goal=80,
        require_numeric_identity=True,
        strict_unknown_families=True,
        mu_r="243",
        parallel_kernels=1,
        precompiled_kira_cache_dir=cache_dir,
        job_id="test-tampered-cache",
    )
    assert rep_tampered["passed"] is False
    assert "Precompiled cache SHA256 mismatch" in str(rep_tampered.get("error", ""))
