"""Comprehensive WS-3 Track D boundary-cliff unit & integration test suite.

Covers all audited P0 and P1 boundary cliffs across:
- ``src/hep_agent/amflow2_scheduler.py``
- ``fixtures/two_loop_engine/amflow2_batch_and_transport.wls``
- ``fixtures/two_loop_engine/hydrate_family_d4_values.wls``
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import errno
import hashlib
import json
import multiprocessing as mp
import os
from pathlib import Path
import re
import shutil
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from hep_agent import amflow2_scheduler as a
from hep_agent.amflow2_scheduler import (
    MI_INDEX_RELPATH,
    Amflow2GoldenConfig,
    KinematicTransportLeg,
    NumericIdentityMismatchError,
    RefineBasisForbiddenError,
    UncertifiedSkipReductionError,
    _build_family_request_payload,
    _cleanup_incomplete_amflow_subsystems,
    _is_skip_reduction_abort,
    _load_mi_pool_index,
    certify_independent_master_basis,
    compute_family_numeric_identity,
    compute_mi_point_signature,
    evaluate_family_amflow2,
    lookup_completed_family_fast,
    migrate_mi_pool_index,
    prune_amflow_run_scratch,
    register_completed_family_voucher,
    schedule_deduplicated_bundle,
    verify_numeric_identity_voucher,
    verify_strict_cpp_desolver_evidence,
)
from hep_agent.integral_dedup import (
    CanonicalFamilyBundle,
    CanonicalFamilySpec,
    PropagatorDef,
    classify_integral_in_family,
    precompile_family_context,
)
from hep_agent.paths import atomic_json, read_json

REPO_ROOT = Path(__file__).resolve().parents[1]
MAIN_REPO_POOL_INDEX = REPO_ROOT / "runtime/ws2_mi_pool_index.json"

FAKE_HEALTHY_SNAP = SimpleNamespace(
    mem_available_gib=450.0,
    disk_free_gib=800.0,
    can_dispatch=True,
    to_dict=lambda: {"mem_available_gib": 450.0, "disk_free_gib": 800.0, "can_dispatch": True},
)


def _make_1l_bubble(
    fid: str = "fam_bub",
    *,
    mass_sym: str = "m",
    mass_val: str = "2",
    s_val: str = "6561",
    scaling: tuple[str, ...] | None = None,
    point_group: str = "default_point",
    kira_topology: str | None = None,
) -> CanonicalFamilySpec:
    return CanonicalFamilySpec(
        family_id=fid,
        kira_topology=kira_topology,
        loop_momenta=("q1",),
        external_momenta=("p1",),
        momentum_conservation={"p2": "-p1"},
        scalar_product_rules={"p1^2": "s"},
        propagators=(
            PropagatorDef("q1", "0", 1),
            PropagatorDef("q1 - p1", mass_sym, 1),
        ),
        kinematic_point={"s": s_val},
        kinematic_point_group=point_group,
        mass_values={k: mass_val for k in re.findall(r"[A-Za-z_][A-Za-z0-9_]*", mass_sym) if k != "Sqrt"} if mass_val else {},
        masters_by_d0={4: ((1, 1), (0, 1))},
        scaling_by_d0={4: scaling} if scaling else {},
    )


def _write_valid_wl(path: Path, *, fid: str, nid: str, masters=((1, 1),), prec: int = 80) -> Path:
    rules = ", ".join(
        f'CanonInt["{fid}", {{{", ".join(map(str, m))}}}] -> 1.25`{prec} + 0.5`{prec}*eps'
        for m in masters
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f'<|"schema_version" -> "hep_agent.ws2_mi_values.v1", "family_id" -> "{fid}", '
        f'"d0" -> 4, "loop_order" -> 1, "measure" -> "canonical_bare", '
        f'"precision_goal" -> {prec}, "max_laurent_pow" -> 2, '
        f'"numeric_identity" -> "{nid}", "canonical_rules" -> {{{rules}}}|>\n',
        encoding="utf-8",
    )
    return path


def _mp_pool_worker(args: tuple[str, int, int, int]) -> dict[str, object]:
    ws_str, proc_idx, n_threads, n_iters = args
    ws_root = Path(ws_str)
    errors: list[str] = []
    glitches: list[str] = []
    stop = False

    def _writer(tid: int) -> int:
        cnt = 0
        for it in range(n_iters):
            fid = f"fp{proc_idx}_t{tid}_i{it}"
            spec = _make_1l_bubble(fid, s_val=str(5000 + proc_idx * 100 + tid * 10 + it))
            rdir = ws_root / "runs" / fid
            nid = compute_family_numeric_identity(spec, d0=4, ordered_masters=[(1, 1)])
            vp = _write_valid_wl(rdir / "amflow2_values.wl", fid=fid, nid=nid, prec=80)
            try:
                register_completed_family_voucher(
                    ws_root,
                    rdir,
                    spec=spec,
                    numeric_identity=nid,
                    d0=4,
                    ordered_masters=[(1, 1)],
                    precision_goal=80,
                    eps_order=4,
                    max_laurent_pow=2,
                    values_wl_path=vp,
                    job_id=f"job-{fid}",
                )
                cnt += 1
            except Exception as exc:
                errors.append(f"{type(exc).__name__}: {exc}")
        return cnt

    def _reader() -> None:
        idx_p = ws_root / MI_INDEX_RELPATH
        while not stop:
            if idx_p.exists():
                try:
                    doc = json.loads(idx_p.read_text(encoding="utf-8"))
                    if not isinstance(doc, dict) or doc.get("schema") != 1:
                        glitches.append("bad_schema")
                except Exception as exc:
                    glitches.append(f"{type(exc).__name__}: {exc}")

    with ThreadPoolExecutor(max_workers=n_threads + 1) as pool:
        rf = pool.submit(_reader)
        wfs = [pool.submit(_writer, t) for t in range(n_threads)]
        wrote = sum(f.result() for f in wfs)
        stop = True
        rf.result()
    return {"wrote": wrote, "errors": errors, "glitches": glitches}


# ---------------------------------------------------------------------------
# 1. Static Clean-Room Compliance Audit
# ---------------------------------------------------------------------------
def test_track_d_static_clean_room_and_offline_guards() -> None:
    forbidden_patterns = [
        r"(?i)\babiss\b",
        r"(?i)\banglerfish\b",
        r"\buserIntegral\b",
        r"(?i)\bbbbar\b",
        r"(?i)\bttbar\b",
        r"(?i)\bee_zh\b",
        r"BOX\$C3\$9273",
        r"BOX\$C2\$1227",
        r"BOX\$A1\$134",
    ]
    files = [
        REPO_ROOT / "src/hep_agent/amflow2_scheduler.py",
        REPO_ROOT / "fixtures/two_loop_engine/amflow2_batch_and_transport.wls",
        REPO_ROOT / "fixtures/two_loop_engine/hydrate_family_d4_values.wls",
    ]
    for path in files:
        assert path.is_file(), f"Missing Track D file: {path}"
        txt = path.read_text(encoding="utf-8")
        for pat in forbidden_patterns:
            assert not re.findall(pat, txt), f"Forbidden pattern {pat!r} found in {path.name}"

    assert '"WOLFRAM_PACLET_ALLOW_INTERNET": "0"' in files[0].read_text(encoding="utf-8")
    assert "$AllowInternet = False;" in files[1].read_text(encoding="utf-8")
    assert "$AllowInternet = False;" in files[2].read_text(encoding="utf-8")
    assert "byPos" not in files[2].read_text(encoding="utf-8")
    assert "by_pos" not in files[2].read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# 2. [P0-D1,2] + [NEW-D3] + [P1-D3] Pool Wipe Protection, Pareto & Voucher Integrity
# ---------------------------------------------------------------------------
def test_mi_pool_fail_closed_no_wipe_and_multiprocess_safety(tmp_path: Path) -> None:
    ws = tmp_path / "ws_pool"
    ws.mkdir()

    # Empty workspace returns default dict cleanly
    assert _load_mi_pool_index(ws) == {"schema": 1, "by_numeric_identity": {}, "by_canonical_mi": {}}

    # 3 processes x 3 writer threads x 3 iters = 27 concurrent registrations + unlocked readers
    ctx = mp.get_context("spawn")
    with ctx.Pool(processes=3) as pool:
        outs = pool.map(_mp_pool_worker, [(str(ws), p, 3, 3) for p in range(3)])
    assert all(not r["errors"] and not r["glitches"] for r in outs)
    idx_before = read_json(ws / MI_INDEX_RELPATH)
    assert len(idx_before["by_numeric_identity"]) == 27

    # Transient EMFILE during register_completed_family_voucher MUST raise and preserve all 27 entries!
    spec_new = _make_1l_bubble("fam_emfile", s_val="9999")
    rdir_new = ws / "runs" / "fam_emfile"
    nid_new = compute_family_numeric_identity(spec_new, d0=4, ordered_masters=[(1, 1)])
    vp_new = _write_valid_wl(rdir_new / "amflow2_values.wl", fid="fam_emfile", nid=nid_new)
    with patch.object(a, "read_json", side_effect=OSError(errno.EMFILE, "Too many open files")):
        with pytest.raises(OSError):
            register_completed_family_voucher(
                ws,
                rdir_new,
                spec=spec_new,
                numeric_identity=nid_new,
                d0=4,
                ordered_masters=[(1, 1)],
                precision_goal=80,
                eps_order=4,
                max_laurent_pow=2,
                values_wl_path=vp_new,
                job_id="job-emfile",
            )
    assert len(read_json(ws / MI_INDEX_RELPATH)["by_numeric_identity"]) == 27

    # Truncated JSON on disk MUST raise immediately and NEVER overwrite the truncated index!
    ws_trunc = tmp_path / "ws_trunc"
    shutil.copytree(ws, ws_trunc)
    idx_file = ws_trunc / MI_INDEX_RELPATH
    truncated_bytes = idx_file.read_text(encoding="utf-8")[:-12]
    idx_file.write_text(truncated_bytes, encoding="utf-8")
    with pytest.raises(json.JSONDecodeError):
        register_completed_family_voucher(
            ws_trunc,
            rdir_new,
            spec=spec_new,
            numeric_identity=nid_new,
            d0=4,
            ordered_masters=[(1, 1)],
            precision_goal=80,
            eps_order=4,
            max_laurent_pow=2,
            values_wl_path=vp_new,
            job_id="job-trunc",
        )
    assert idx_file.read_text(encoding="utf-8") == truncated_bytes


def test_pareto_non_degrading_pool_and_corrupt_wl_rejection(tmp_path: Path) -> None:
    ws = tmp_path / "ws_pareto"
    ws.mkdir()
    spec = _make_1l_bubble("fam_mono")
    nid = compute_family_numeric_identity(spec, d0=4, ordered_masters=[(1, 1)])

    # 1. Register (pow=2, prec=110) then (pow=3, prec=70) -> NEITHER destroys the other!
    vp_110 = _write_valid_wl(ws / "runs/r110/amflow2_values.wl", fid="fam_mono", nid=nid, prec=110)
    register_completed_family_voucher(
        ws, vp_110.parent, spec=spec, numeric_identity=nid, d0=4, ordered_masters=[(1, 1)],
        precision_goal=110, eps_order=4, max_laurent_pow=2, values_wl_path=vp_110, job_id="j110",
    )
    vp_70 = _write_valid_wl(ws / "runs/r70/amflow2_values.wl", fid="fam_mono", nid=nid, prec=70)
    register_completed_family_voucher(
        ws, vp_70.parent, spec=spec, numeric_identity=nid, d0=4, ordered_masters=[(1, 1)],
        precision_goal=70, eps_order=5, max_laurent_pow=3, values_wl_path=vp_70, job_id="j70",
    )

    hit_hi, v_hi, ms_hi = lookup_completed_family_fast(
        ws, numeric_identity=nid, expected_d0=4, expected_ordered_masters=[(1, 1)],
        min_precision_goal=105, min_max_laurent_pow=2,
    )
    hit_deep, v_deep, _ = lookup_completed_family_fast(
        ws, numeric_identity=nid, expected_d0=4, expected_ordered_masters=[(1, 1)],
        min_precision_goal=70, min_max_laurent_pow=3,
    )
    assert hit_hi is True and v_hi is not None and v_hi["job_id"] == "j110"
    assert ms_hi < 5.0
    assert hit_deep is True and v_deep is not None and v_deep["job_id"] == "j70"

    idx = read_json(ws / MI_INDEX_RELPATH)
    cmi_rec = next(iter(idx["by_canonical_mi"].values()))
    assert cmi_rec["precision_goal"] == 110

    # 2. Reverse order: (pow=4, prec=70) then (pow=2, prec=110) -> 110-digit record is NOT starved!
    ws2 = tmp_path / "ws_starve"
    ws2.mkdir()
    vp_p4 = _write_valid_wl(ws2 / "runs/p4/amflow2_values.wl", fid="fam_mono", nid=nid, prec=70)
    register_completed_family_voucher(
        ws2, vp_p4.parent, spec=spec, numeric_identity=nid, d0=4, ordered_masters=[(1, 1)],
        precision_goal=70, eps_order=6, max_laurent_pow=4, values_wl_path=vp_p4, job_id="jp4",
    )
    vp_p2_110 = _write_valid_wl(ws2 / "runs/p2_110/amflow2_values.wl", fid="fam_mono", nid=nid, prec=110)
    register_completed_family_voucher(
        ws2, vp_p2_110.parent, spec=spec, numeric_identity=nid, d0=4, ordered_masters=[(1, 1)],
        precision_goal=110, eps_order=4, max_laurent_pow=2, values_wl_path=vp_p2_110, job_id="jp2_110",
    )
    hit_s110, _, _ = lookup_completed_family_fast(
        ws2, numeric_identity=nid, expected_d0=4, expected_ordered_masters=[(1, 1)],
        min_precision_goal=105, min_max_laurent_pow=2,
    )
    hit_sp4, _, _ = lookup_completed_family_fast(
        ws2, numeric_identity=nid, expected_d0=4, expected_ordered_masters=[(1, 1)],
        min_precision_goal=70, min_max_laurent_pow=4,
    )
    assert hit_s110 is True and hit_sp4 is True

    # 3. Reject non-finite, empty, bare-string, and MachinePrecision .wl files BEFORE indexing!
    for label, bad_content in [
        ("indeterminate", '<|"canonical_rules"->{CanonInt["fam_mono",{1,1}]->Indeterminate}|>\n'),
        ("complex_inf", '<|"canonical_rules"->{CanonInt["fam_mono",{1,1}]->ComplexInfinity}|>\n'),
        ("directed_inf", '<|"canonical_rules"->{CanonInt["fam_mono",{1,1}]->DirectedInfinity[1]}|>\n'),
        ("failed", '<|"canonical_rules"->{CanonInt["fam_mono",{1,1}]->$Failed}|>\n'),
        ("bare_string_rhs", '<|"canonical_rules"->{CanonInt["fam_mono",{1,1}]->"1.23456789"}|>\n'),
        ("machine_float", '<|"canonical_rules"->{CanonInt["fam_mono",{1,1}]->1.23456789}|>\n'),
        ("empty_0byte", ""),
    ]:
        bad_dir = ws / "runs" / f"bad_{label}"
        bad_dir.mkdir(parents=True, exist_ok=True)
        bad_vp = bad_dir / "amflow2_values.wl"
        bad_vp.write_text(bad_content, encoding="utf-8")
        with pytest.raises(ValueError):
            register_completed_family_voucher(
                ws, bad_dir, spec=spec, numeric_identity=nid, d0=4, ordered_masters=[(1, 1)],
                precision_goal=110, eps_order=4, max_laurent_pow=2, values_wl_path=bad_vp, job_id=f"j_{label}",
            )


def test_voucher_sha256_path_binding_passed_flag_and_relpath_resolution(tmp_path: Path) -> None:
    ws = (tmp_path / "ws_rel").resolve()
    ws.mkdir()
    spec = _make_1l_bubble("fam_rel")
    masters = list(spec.active_masters(4))
    nid = compute_family_numeric_identity(spec, d0=4, ordered_masters=masters)

    orig_cwd = Path.cwd()
    try:
        os.chdir(ws)
        rel_rdir = Path("runs/rel_job")
        vp = _write_valid_wl(ws / rel_rdir / "amflow2_values.wl", fid="fam_rel", nid=nid, masters=masters, prec=70)
        comp = register_completed_family_voucher(
            ws, rel_rdir, spec=spec, numeric_identity=nid, d0=4, ordered_masters=masters,
            precision_goal=70, eps_order=4, max_laurent_pow=2, values_wl_path=Path("runs/rel_job/amflow2_values.wl"),
            job_id="jrel",
        )
        os.chdir(tmp_path)
        hit_diff_cwd, v_diff, _ = lookup_completed_family_fast(
            ws, numeric_identity=nid, expected_d0=4, expected_ordered_masters=masters,
            min_precision_goal=70, min_max_laurent_pow=2,
        )
    finally:
        os.chdir(orig_cwd)

    saved_nid_rec = read_json(ws / MI_INDEX_RELPATH)["by_numeric_identity"][nid]
    assert Path(saved_nid_rec["completion_voucher_path"]).is_absolute()
    assert Path(saved_nid_rec["values_wl_path"]).is_absolute()
    assert hit_diff_cwd is True and v_diff is not None

    # Require voucher.get("passed") is True in verify_numeric_identity_voucher
    vdoc = read_json(comp)
    with pytest.raises(NumericIdentityMismatchError, match="passed"):
        verify_numeric_identity_voucher(
            {**vdoc, "passed": False},
            expected_numeric_identity=nid,
            expected_d0=4,
            expected_ordered_masters=masters,
        )
    with pytest.raises(NumericIdentityMismatchError, match="passed"):
        verify_numeric_identity_voucher(
            {k: v for k, v in vdoc.items() if k != "passed"},
            expected_numeric_identity=nid,
            expected_d0=4,
            expected_ordered_masters=masters,
        )

    # Same-size mutation of values.wl MUST miss lookup and fail verify_numeric_identity_voucher!
    orig_txt = vp.read_text(encoding="utf-8")
    mutated_txt = orig_txt.replace("1.25`70", "9.75`70")
    assert len(mutated_txt.encode("utf-8")) == len(orig_txt.encode("utf-8"))
    vp.write_text(mutated_txt, encoding="utf-8")
    hit_mut, _, _ = lookup_completed_family_fast(
        ws, numeric_identity=nid, expected_d0=4, expected_ordered_masters=masters,
        min_precision_goal=70, min_max_laurent_pow=2,
    )
    assert hit_mut is False
    vp.write_text(orig_txt, encoding="utf-8")

    # Unbound voucher values_wl_path pointing elsewhere MUST miss lookup!
    atomic_json(comp, {**vdoc, "values_wl_path": str(ws / "does_not_exist.wl")})
    hit_unbound, _, _ = lookup_completed_family_fast(
        ws, numeric_identity=nid, expected_d0=4, expected_ordered_masters=masters,
        min_precision_goal=70, min_max_laurent_pow=2,
    )
    assert hit_unbound is False

    # Corrupt completion.json MUST NOT raise uncaught JSONDecodeError in lookup_completed_family_fast!
    comp.write_text("{truncated", encoding="utf-8")
    hit_corrupt, v_corrupt, _ = lookup_completed_family_fast(
        ws, numeric_identity=nid, expected_d0=4, expected_ordered_masters=masters,
        min_precision_goal=70, min_max_laurent_pow=2,
    )
    assert hit_corrupt is False and v_corrupt is None


# ---------------------------------------------------------------------------
# 3. [NEW-D1] Per-MI Mass Signature, Foreign ID Rejection & Pool Migrator
# ---------------------------------------------------------------------------
def test_cross_mass_mi_segregation_and_foreign_mi_rejection(tmp_path: Path) -> None:
    ws = tmp_path / "ws_mass"
    ws.mkdir()
    spec_m2 = _make_1l_bubble("fam_bub", mass_sym="m", mass_val="2")
    spec_m3 = replace(spec_m2, mass_values={"m": "3"})
    spec_cms = replace(spec_m2, mass_values={"m": "455053379865/5662350161 - (10973472751*I)/10532049050"})
    masters = list(spec_m2.active_masters(4))

    vp = _write_valid_wl(ws / "runs/m2/amflow2_values.wl", fid="fam_bub", nid=compute_family_numeric_identity(spec_m2), masters=masters, prec=85)
    spec_other = _make_1l_bubble("fam_other", mass_sym="n", mass_val="99")
    foreign_id = classify_integral_in_family(
        precompile_family_context(spec_other), (1, 1), d0=4, enable_crossing=False
    )["canon_exact_id"]

    # Foreign MI_... or MIC_... caller IDs MUST raise ValueError!
    with pytest.raises(ValueError):
        register_completed_family_voucher(
            ws, vp.parent, spec=spec_m2, numeric_identity=compute_family_numeric_identity(spec_m2),
            d0=4, ordered_masters=masters, precision_goal=85, eps_order=6, max_laurent_pow=4,
            values_wl_path=vp, job_id="j_bad_foreign", canonical_mi_ids=(foreign_id, foreign_id),
        )
    with pytest.raises(ValueError, match="MIC_"):
        register_completed_family_voucher(
            ws, vp.parent, spec=spec_m2, numeric_identity=compute_family_numeric_identity(spec_m2),
            d0=4, ordered_masters=masters, precision_goal=85, eps_order=6, max_laurent_pow=4,
            values_wl_path=vp, job_id="j_bad_mic", canonical_mi_ids=("MIC_deadbeef", "MIC_deadbeef"),
        )

    # Missing active mass in non-empty mass_values MUST raise ValueError!
    spec_missing_mass = replace(spec_other, mass_values={"m": "2"})
    with pytest.raises(ValueError, match="missing propagator mass"):
        precompile_family_context(spec_missing_mass)
    ctx_sym = precompile_family_context(replace(spec_other, mass_values={}))
    cl_miss = classify_integral_in_family(ctx_sym, (1, 1), d0=4, enable_crossing=False)
    with pytest.raises(ValueError, match="missing from mass_values"):
        compute_mi_point_signature(replace(ctx_sym, spec=spec_missing_mass), cl_miss)

    # Register valid m=2 family and confirm m=3 and CMS complex m DO NOT falsely skip!
    register_completed_family_voucher(
        ws, vp.parent, spec=spec_m2, numeric_identity=compute_family_numeric_identity(spec_m2),
        d0=4, ordered_masters=masters, precision_goal=85, eps_order=6, max_laurent_pow=4,
        values_wl_path=vp, job_id="j_m2_ok",
    )
    with patch.object(a.ResourceGuard, "check", return_value=FAKE_HEALTHY_SNAP):
        plan_m2 = schedule_deduplicated_bundle(ws, CanonicalFamilyBundle((spec_m2,), {}), dry_run_plan_only=True)
        plan_m3 = schedule_deduplicated_bundle(ws, CanonicalFamilyBundle((spec_m3,), {}), dry_run_plan_only=True)
        plan_cms = schedule_deduplicated_bundle(ws, CanonicalFamilyBundle((spec_cms,), {}), dry_run_plan_only=True)

    assert plan_m2["skipped_unique_mi_count"] == 2 and plan_m2["pending_unique_mi_count"] == 0
    assert plan_m3["skipped_unique_mi_count"] == 0 and plan_m3["pending_unique_mi_count"] == 2
    assert plan_cms["skipped_unique_mi_count"] == 0 and plan_cms["pending_unique_mi_count"] == 2


def test_migrate_mi_pool_index_lossless_and_real_index_copy(tmp_path: Path) -> None:
    # Part A: Staged legacy workspace with relative path, MIC_ entries, and legacy NumericIdentity
    ws = (tmp_path / "ws_mig").resolve()
    run_dir = ws / "runs/legacy_alg_run"
    run_dir.mkdir(parents=True)
    spec_alg = _make_1l_bubble(
        "fam_alg",
        mass_sym="m",
        mass_val="3",
        scaling=("5", "7"),
        point_group="default_point",
    )
    masters = list(spec_alg.active_masters(4))
    old_legacy_nid = a._compute_legacy_v1_family_numeric_identity(spec_alg, d0=4, ordered_masters=masters)
    vp = _write_valid_wl(run_dir / "amflow2_values.wl", fid="fam_alg", nid=old_legacy_nid, masters=masters, prec=90)
    val_sha = hashlib.sha256(vp.read_bytes()).hexdigest()

    # Write read-only runs/ artifacts (completion.json with old_legacy_nid + amflow2_request.json)
    comp_path = run_dir / "completion.json"
    req_path = run_dir / "amflow2_request.json"
    atomic_json(comp_path, {
        "schema": "hep_agent.ws2_family_completion.v1",
        "passed": True,
        "family_id": "fam_alg",
        "kira_topology": "famUalg",
        "job_id": "legacy-job-1",
        "d0": 4,
        "loop_order": 1,
        "precision_goal": 90,
        "eps_order": 6,
        "max_laurent_pow": 4,
        "ordered_masters": [list(m) for m in masters],
        "numeric_identity": old_legacy_nid,
        "values_wl_path": "runs/legacy_alg_run/amflow2_values.wl",
        "values_wl_sha256": val_sha,
        "values_size": vp.stat().st_size,
    })
    req_payload = _build_family_request_payload(
        spec_alg,
        Amflow2GoldenConfig(precision_goal=90, eps_order=6),
        ordered_masters=masters,
        numeric_identity=old_legacy_nid,
        mode="batch_solve",
    )
    atomic_json(req_path, req_payload)

    comp_bytes_before = comp_path.read_bytes()
    req_bytes_before = req_path.read_bytes()
    val_bytes_before = vp.read_bytes()

    # Seed legacy ws2_mi_pool_index.json with relative completion_voucher_path and MIC_ keys
    (ws / "runtime").mkdir(parents=True, exist_ok=True)
    atomic_json(ws / MI_INDEX_RELPATH, {
        "schema": 1,
        "by_numeric_identity": {
            old_legacy_nid: {
                "family_id": "fam_alg",
                "job_id": "legacy-job-1",
                "d0": 4,
                "precision_goal": 90,
                "max_laurent_pow": 4,
                "completion_voucher_path": "runs/legacy_alg_run/completion.json",
                "values_wl_path": "runs/legacy_alg_run/amflow2_values.wl",
                "values_wl_sha256": val_sha,
                "values_size": vp.stat().st_size,
            }
        },
        "by_canonical_mi": {
            "deadbeef::D4::MIC_1234567890abcdef": {
                "canonical_mi_id": "MIC_1234567890abcdef",
                "numeric_identity": old_legacy_nid,
                "values_wl_path": str(vp),
                "precision_goal": 90,
                "max_laurent_pow": 4,
            }
        },
    })

    mig_rep = migrate_mi_pool_index(ws)
    assert mig_rep["migrated_family_records"] == 1
    assert mig_rep["purged_mic_count"] == 1
    assert mig_rep["quarantined_count"] == 0

    # Verify ZERO modifications to files under runs/!
    assert comp_path.read_bytes() == comp_bytes_before
    assert req_path.read_bytes() == req_bytes_before
    assert vp.read_bytes() == val_bytes_before

    upgraded_idx = read_json(ws / MI_INDEX_RELPATH)
    new_nid = compute_family_numeric_identity(spec_alg, d0=4, ordered_masters=masters)
    assert new_nid != old_legacy_nid
    assert new_nid in upgraded_idx["by_numeric_identity"]
    assert upgraded_idx["by_numeric_identity"][new_nid]["legacy_voucher_numeric_identity"] == old_legacy_nid
    assert all("MIC_" not in k for k in upgraded_idx["by_canonical_mi"])
    assert len(upgraded_idx["by_canonical_mi"]) == 2

    # Fast lookup under new_nid accepts read-only legacy voucher from a different CWD!
    hit, v_out, _ = lookup_completed_family_fast(
        ws,
        numeric_identity=new_nid,
        expected_d0=4,
        expected_ordered_masters=masters,
        min_precision_goal=80,
        min_max_laurent_pow=2,
    )
    assert hit is True and v_out is not None
    with patch.object(a.ResourceGuard, "check", return_value=FAKE_HEALTHY_SNAP):
        sched = schedule_deduplicated_bundle(ws, CanonicalFamilyBundle((spec_alg,), {}), dry_run_plan_only=True)
    assert sched["skipped_unique_mi_count"] == 2 and sched["pending_unique_mi_count"] == 0

    # Part B: Optional copy of runtime/ws2_mi_pool_index.json when present
    if MAIN_REPO_POOL_INDEX.is_file():
        ws_real_copy = tmp_path / "ws_real_copy"
        (ws_real_copy / "runtime").mkdir(parents=True)
        shutil.copyfile(MAIN_REPO_POOL_INDEX, ws_real_copy / MI_INDEX_RELPATH)
        orig_real_doc = read_json(MAIN_REPO_POOL_INDEX)
        orig_mic_cnt = sum(1 for k in orig_real_doc.get("by_canonical_mi", {}) if "::MIC_" in k)
        # Materialize one real-style relative entry inside ws_real_copy/runs/ while unmounted external entries quarantine cleanly
        rel_dir = ws_real_copy / "runs/materialized_sample"
        spec_mat = _make_1l_bubble("fam_mat", mass_sym="mb", mass_val="209/50")
        nid_mat = compute_family_numeric_identity(spec_mat, d0=4, ordered_masters=[(1, 1)])
        vp_mat = _write_valid_wl(rel_dir / "amflow2_values.wl", fid="fam_mat", nid=nid_mat, prec=105)
        sha_mat = hashlib.sha256(vp_mat.read_bytes()).hexdigest()
        atomic_json(rel_dir / "completion.json", {
            "schema": "hep_agent.ws2_family_completion.v1",
            "passed": True,
            "family_id": "fam_mat",
            "kira_topology": "famUmat",
            "job_id": "job-mat",
            "d0": 4,
            "loop_order": 1,
            "precision_goal": 105,
            "eps_order": 12,
            "max_laurent_pow": 10,
            "ordered_masters": [[1, 1]],
            "numeric_identity": nid_mat,
            "values_wl_path": "runs/materialized_sample/amflow2_values.wl",
            "values_wl_sha256": sha_mat,
            "values_size": vp_mat.stat().st_size,
        })
        atomic_json(
            rel_dir / "amflow2_request.json",
            _build_family_request_payload(
                spec_mat, Amflow2GoldenConfig(precision_goal=105, eps_order=12),
                ordered_masters=[(1, 1)], numeric_identity=nid_mat, mode="batch_solve",
            ),
        )
        copy_doc = read_json(ws_real_copy / MI_INDEX_RELPATH)
        copy_doc["by_numeric_identity"][nid_mat] = {
            "family_id": "fam_mat",
            "job_id": "job-mat",
            "d0": 4,
            "precision_goal": 105,
            "max_laurent_pow": 10,
            "completion_voucher_path": "runs/materialized_sample/completion.json",
            "values_wl_path": "runs/materialized_sample/amflow2_values.wl",
            "values_wl_sha256": sha_mat,
            "values_size": vp_mat.stat().st_size,
        }
        atomic_json(ws_real_copy / MI_INDEX_RELPATH, copy_doc)

        rep_real = migrate_mi_pool_index(ws_real_copy)
        assert rep_real["purged_mic_count"] == orig_mic_cnt
        assert rep_real["migrated_family_records"] >= 1
        migrated_doc = read_json(ws_real_copy / MI_INDEX_RELPATH)
        assert all("MIC_" not in k for k in migrated_doc["by_canonical_mi"])
        assert nid_mat in migrated_doc["by_numeric_identity"]
        assert Path(migrated_doc["by_numeric_identity"][nid_mat]["completion_voucher_path"]).is_absolute()


# ---------------------------------------------------------------------------
# 4. [NEW-D2,4,8] + [P1-D1] Scaling, Bundle Segregation, Cap & Core Allocation
# ---------------------------------------------------------------------------
def test_scaling_alignment_numeric_identity_and_bundle_scheduler(tmp_path: Path) -> None:
    spec_s = _make_1l_bubble("fam_sc", mass_sym="2*m", mass_val="2", scaling=("2*mw", "3"))
    spec_s = replace(spec_s, mass_values={"m": "2", "mw": "80"})
    masters = list(spec_s.active_masters(4))

    # NumericIdentity tracks scaling_by_d0, algebraic propagator mass 2*m, and scaling mass mw!
    assert compute_family_numeric_identity(spec_s) != compute_family_numeric_identity(
        replace(spec_s, scaling_by_d0={4: ("5*mw", "3")})
    )
    assert compute_family_numeric_identity(spec_s) != compute_family_numeric_identity(
        replace(spec_s, mass_values={"m": "999", "mw": "80"})
    )
    assert compute_family_numeric_identity(spec_s) != compute_family_numeric_identity(
        replace(spec_s, mass_values={"m": "2", "mw": "81"})
    )

    # Unit scaling omits scaling field so unit-scaled families keep identical canonical hash
    spec_unit_none = _make_1l_bubble("fam_u", scaling=None)
    spec_unit_ones = _make_1l_bubble("fam_u", scaling=("1", "1"))
    assert compute_family_numeric_identity(spec_unit_none) == compute_family_numeric_identity(spec_unit_ones)

    # Permuted & subset masters align scaling by tuple!
    req_perm = _build_family_request_payload(
        spec_s, Amflow2GoldenConfig(), ordered_masters=masters[::-1],
        numeric_identity="nid", mode="batch_solve",
    )
    req_sub = _build_family_request_payload(
        spec_s, Amflow2GoldenConfig(), ordered_masters=[masters[1]],
        numeric_identity="nid", mode="batch_solve",
    )
    assert req_perm["scaling"] == ["3", "2*mw"]
    assert req_sub["scaling"] == ["3"]

    # Explicit underscore in kira_topology is sanitized!
    spec_uscore = _make_1l_bubble("fam_us", kira_topology="topo_with_underscore")
    req_uscore = _build_family_request_payload(
        spec_uscore, Amflow2GoldenConfig(), ordered_masters=masters,
        numeric_identity="nid", mode="batch_solve",
    )
    assert "_" not in req_uscore["kira_topology"]

    # Bundle scheduler: duplicate family_id across two points s=10 & s=20 NEVER collapses!
    ws = tmp_path / "ws_sched"
    ws.mkdir()
    spec_pt1 = _make_1l_bubble("fam_dup_fid", s_val="10")
    spec_pt2 = _make_1l_bubble("fam_dup_fid", s_val="20")
    with patch.object(a.ResourceGuard, "check", return_value=FAKE_HEALTHY_SNAP):
        plan_2pt = schedule_deduplicated_bundle(
            ws, CanonicalFamilyBundle((spec_pt1, spec_pt2), {}), dry_run_plan_only=True
        )
    assert len(plan_2pt["family_batches"]) == 2
    by_sig = {b["point_signature"]: b for b in plan_2pt["family_batches"]}
    sig1 = precompile_family_context(spec_pt1).point_signature
    sig2 = precompile_family_context(spec_pt2).point_signature
    assert set(by_sig.keys()) == {sig1, sig2}
    assert by_sig[sig1]["numeric_identity"] == compute_family_numeric_identity(
        spec_pt1, ordered_masters=by_sig[sig1]["pending_masters"]
    )
    assert by_sig[sig2]["numeric_identity"] == compute_family_numeric_identity(
        spec_pt2, ordered_masters=by_sig[sig2]["pending_masters"]
    )

    # Cache skip enforces req_pow = max(req_pow, req_eo - 2*L)
    vp_pow0 = _write_valid_wl(ws / "runs/pow0/amflow2_values.wl", fid="fam_dup_fid", nid=compute_family_numeric_identity(spec_pt1), masters=spec_pt1.active_masters(4), prec=90)
    register_completed_family_voucher(
        ws, vp_pow0.parent, spec=spec_pt1, numeric_identity=compute_family_numeric_identity(spec_pt1),
        d0=4, ordered_masters=list(spec_pt1.active_masters(4)), precision_goal=90, eps_order=2, max_laurent_pow=0,
        values_wl_path=vp_pow0, job_id="j_pow0",
    )
    with patch.object(a.ResourceGuard, "check", return_value=FAKE_HEALTHY_SNAP):
        plan_hi_eo = schedule_deduplicated_bundle(
            ws, CanonicalFamilyBundle((spec_pt1,), {}),
            base_config=Amflow2GoldenConfig(eps_order=8),
            dry_run_plan_only=True,
        )
    assert plan_hi_eo["skipped_unique_mi_count"] == 0 and plan_hi_eo["pending_unique_mi_count"] == 2

    # In-memory vs serialized bundle required_eps_min = -2*L consistency + base_config forwarding
    spec_2l = CanonicalFamilySpec(
        family_id="fam_2l_cons",
        loop_momenta=("q1", "q2"),
        external_momenta=("p1",),
        propagators=(PropagatorDef("q1", "m", 1), PropagatorDef("q2", "m", 1), PropagatorDef("q1+q2-p1", "0", 1)),
        scalar_product_rules={"p1^2": "s"},
        kinematic_point={"s": "6561"},
        mass_values={"m": "2"},
        masters_by_d0={4: ((1, 1, 1),)},
    )
    b_mem = CanonicalFamilyBundle((spec_2l,), {})
    f_json, t_json = b_mem.write_to_dir(tmp_path / "ser_bundle")
    b_disk = CanonicalFamilyBundle.from_files(f_json, t_json)
    custom_cfg = Amflow2GoldenConfig(
        amf_mode=("Mass", "Propagator"),
        reduction_mode="Kira",
        prune_scratch_after_validation=False,
    )
    with patch.object(a.ResourceGuard, "check", return_value=FAKE_HEALTHY_SNAP):
        c_mem = schedule_deduplicated_bundle(ws, b_mem, base_config=custom_cfg, dry_run_plan_only=True)["family_batches"][0]["config"]
        c_disk = schedule_deduplicated_bundle(ws, b_disk, base_config=custom_cfg, dry_run_plan_only=True)["family_batches"][0]["config"]
    assert c_mem == c_disk
    assert c_mem["eps_order"] == 8 and c_mem["precision_goal"] == 90
    assert c_mem["amf_mode"] == ["Mass", "Propagator"]
    assert c_mem["reduction_mode"] == "Kira"
    assert c_mem["prune_scratch_after_validation"] is False

    # Preflight-reject ceil(2.5*eps_order + 2*L) > 100 (eps_order >= 39 at L=2)
    with patch.object(a.ResourceGuard, "check", return_value=FAKE_HEALTHY_SNAP):
        with pytest.raises(ValueError, match="sample cap exceeded"):
            schedule_deduplicated_bundle(
                ws, b_mem, target_amplitude_eps_order=35, dry_run_plan_only=True
            )

    # Full-core N_eps slice allocation (removes 24-core cap when 60 CPUs & 450 GiB RAM available)
    captured_cpus: list[list[int]] = []
    with (
        patch.object(a.ResourceGuard, "check", return_value=FAKE_HEALTHY_SNAP),
        patch.object(
            a,
            "evaluate_family_amflow2",
            side_effect=lambda root, sp, cfg, **kw: (
                captured_cpus.append(list(kw["cpu_ids"])),
                {"passed": True, "family_id": sp.family_id},
            )[1],
        ),
    ):
        schedule_deduplicated_bundle(
            ws,
            b_mem,
            k_shift_by_family={"fam_2l_cons": 5},  # eps_order = 13 -> N_eps = 37 > 24!
            cpu_ids=list(range(60)),
            dry_run_plan_only=False,
        )
    assert len(captured_cpus) == 1
    assert len(captured_cpus[0]) == 37


# ---------------------------------------------------------------------------
# 5. [NEW-D5,8] + [P0-D5,6] + [P1-D2,4] JobRunner Digest, Retry, Timeout & Certifiers
# ---------------------------------------------------------------------------
def test_jobrunner_request_digest_srfalse_reconnect_and_endpoint_nid(tmp_path: Path) -> None:
    ws = tmp_path / "ws_exec"
    ws.mkdir()

    stub_wolfram = ws / "stub_wolfram.py"
    stub_wolfram.write_text(
        "#!/usr/bin/env python3\n"
        "import json, os\n"
        "from pathlib import Path\n"
        "req_bytes = Path(os.environ['HEP_AMF2_REQUEST']).read_bytes()\n"
        "req = json.loads(req_bytes)\n"
        "out = Path(os.environ['HEP_AMF2_OUT'])\n"
        "ev = Path(os.environ['HEP_CPP_EVIDENCE_DIR'])\n"
        "ev.mkdir(parents=True, exist_ok=True)\n"
        "pid = os.getpid()\n"
        "job, attempt = os.environ['HEP_PARENT_JOB_ID'], os.environ['HEP_ATTEMPT_ID']\n"
        "nonce, ts = os.environ['HEP_ATTEMPT_NONCE'], int(os.environ['HEP_ATTEMPT_START_TS'])\n"
        "(ev / f'cpp_{pid}.json').write_text(json.dumps({'backend': 'CPP', 'link_is_object': True, 'process_id': pid, 'job_id': job, 'attempt_id': attempt, 'attempt_nonce': nonce, 'timestamp': ts}))\n"
        "print(f'HEP_CPP_LINK_CONFIRMED pid={pid} job_id={job} attempt_id={attempt} attempt_nonce={nonce} ts={ts}')\n"
        "if req['config'].get('skip_reduction'):\n"
        "    print('AMFSystemDifferentialEquation: target master integrals not included in the differential equations')\n"
        "    (out / 'amflow2_report.json').write_text(json.dumps({'passed': False, 'error': 'aborted'}))\n"
        "    raise SystemExit(2)\n"
        "fid = req['family_id']\n"
        "prec = req['config']['precision_goal']\n"
        "nid = req['numeric_identity']\n"
        "rules = ', '.join(f'CanonInt[\"{fid}\",{{{m[0]},{m[1]}}}]->1.25`{prec}' for m in req['ordered_masters'])\n"
        "pt_s = req['kinematic_point'].get('s', '?')\n"
        "(out / 'amflow2_values.wl').write_text(\n"
        "    f'<|\"family_id\"->\"{fid}\",\"s\"->\"{pt_s}\",\"d0\"->4,\"loop_order\"->1,'\n"
        "    f'\"measure\"->\"canonical_bare\",\"precision_goal\"->{prec},\"max_laurent_pow\"->2,'\n"
        "    f'\"numeric_identity\"->\"{nid}\",\"canonical_rules\"->{{{rules}}}|>\\n'\n"
        ")\n"
        "import hashlib\n"
        "values = out / 'amflow2_values.wl'\n"
        "sha = hashlib.sha256(values.read_bytes()).hexdigest()\n"
        "(out / 'amflow2_report.json').write_text(json.dumps({'passed': True, 'request_digest': req['request_digest'], "
        "'request_file_sha256': hashlib.sha256(req_bytes).hexdigest(), "
        "'request_sha256': req['request_digest'], 'values_wl_sha256': sha, 'outputs_sha256': {str(values): sha}}))\n",
        encoding="utf-8",
    )
    stub_wolfram.chmod(0o755)
    for fn in ("AMFlow.m", "strict.wl", "wls.wls"):
        (ws / fn).write_text("(* stub *)\n", encoding="utf-8")
    cpus = [min(os.sched_getaffinity(0))] if hasattr(os, "sched_getaffinity") else [0]

    spec1 = _make_1l_bubble("fam_jb", mass_sym="m", mass_val="2", s_val="6561")
    spec2 = _make_1l_bubble("fam_jb", mass_sym="m", mass_val="3", s_val="10000")

    with patch.object(a.ResourceGuard, "check", return_value=FAKE_HEALTHY_SNAP):
        # 1. Request-digest isolation: same (job_prefix, topo, mode, attempt), different point/mass/precision
        r1 = evaluate_family_amflow2(
            ws, spec1, Amflow2GoldenConfig(n_threads=1, precision_goal=70, eps_order=4, prune_scratch_after_validation=False),
            cpu_ids=cpus, job_prefix="dig", attempt="v1", allow_resume_skip=False,
            amflow_pkg=ws / "AMFlow.m", strict_desolver_wl=ws / "strict.wl",
            wolfram_bin=stub_wolfram, wls_script=ws / "wls.wls", license_file=ws / "no_lic",
        )
        r2 = evaluate_family_amflow2(
            ws, spec2, Amflow2GoldenConfig(n_threads=1, precision_goal=95, eps_order=6, prune_scratch_after_validation=False),
            cpu_ids=cpus, job_prefix="dig", attempt="v1", allow_resume_skip=False,
            amflow_pkg=ws / "AMFlow.m", strict_desolver_wl=ws / "strict.wl",
            wolfram_bin=stub_wolfram, wls_script=ws / "wls.wls", license_file=ws / "no_lic",
        )
        assert r1["passed"] is True and r2["passed"] is True
        assert r1["job_id"] != r2["job_id"]
        assert '"s"->"6561"' in Path(r1["values_wl_path"]).read_text(encoding="utf-8")
        assert '"s"->"10000"' in Path(r2["values_wl_path"]).read_text(encoding="utf-8")

        # 2. -srfalse terminal reconnect preserves amflow2_report.json on repeated calls!
        sr1 = evaluate_family_amflow2(
            ws, spec1, Amflow2GoldenConfig(n_threads=1, basis_certified_independent=True, prune_scratch_after_validation=False),
            cpu_ids=cpus, job_prefix="sr", attempt="v1", allow_resume_skip=False,
            amflow_pkg=ws / "AMFlow.m", strict_desolver_wl=ws / "strict.wl",
            wolfram_bin=stub_wolfram, wls_script=ws / "wls.wls", license_file=ws / "no_lic",
        )
        sr2 = evaluate_family_amflow2(
            ws, spec1, Amflow2GoldenConfig(n_threads=1, basis_certified_independent=True, prune_scratch_after_validation=False),
            cpu_ids=cpus, job_prefix="sr", attempt="v1", allow_resume_skip=False,
            amflow_pkg=ws / "AMFlow.m", strict_desolver_wl=ws / "strict.wl",
            wolfram_bin=stub_wolfram, wls_script=ws / "wls.wls", license_file=ws / "no_lic",
        )
        assert sr1["passed"] is True and sr2["passed"] is True
        assert sr1["job_id"] == sr2["job_id"] and sr2["job_id"].endswith("-srfalse")

        # 3. small_int_transport registers ENDPOINT NumericIdentity (s=10000, NEVER base_point s=6561!)
        ws_tr = tmp_path / "ws_tr_isolated"
        ws_tr.mkdir()
        spec_base = _make_1l_bubble("fam_tr_end", mass_sym="m", mass_val="2", s_val="6561")
        tr_res = evaluate_family_amflow2(
            ws_tr, spec_base, Amflow2GoldenConfig(n_threads=1, precision_goal=75, eps_order=4, prune_scratch_after_validation=False),
            mode="small_int_transport",
            base_point={"s": "6561"},
            transport_legs=[KinematicTransportLeg(var="s", start="6561", end="10000", fixed={})],
            cpu_ids=cpus, job_prefix="trend", attempt="v1",
            amflow_pkg=ws / "AMFlow.m", strict_desolver_wl=ws / "strict.wl",
            wolfram_bin=stub_wolfram, wls_script=ws / "wls.wls", license_file=ws / "no_lic",
        )
        nid_6561 = compute_family_numeric_identity(spec_base, d0=4)
        nid_10000 = compute_family_numeric_identity(spec_base, d0=4, kinematic_point={"s": "10000"})
        assert tr_res["passed"] is True
        assert tr_res["numeric_identity"] == nid_10000
        hit_6561, _, _ = lookup_completed_family_fast(
            ws_tr, numeric_identity=nid_6561, expected_d0=4, expected_ordered_masters=list(spec_base.active_masters(4)),
            min_precision_goal=70, min_max_laurent_pow=2,
        )
        hit_10000, _, _ = lookup_completed_family_fast(
            ws_tr, numeric_identity=nid_10000, expected_d0=4, expected_ordered_masters=list(spec_base.active_masters(4)),
            min_precision_goal=70, min_max_laurent_pow=2,
        )
        assert hit_6561 is False and hit_10000 is True


def test_timeout_scratch_preservation_skipred_cleanup_certifier_and_cpp_evidence(tmp_path: Path) -> None:
    # 1. _is_skip_reduction_abort full-log scan + escaped quote + non-SkipReduction negative checks
    p_pad = tmp_path / "padded.log"
    p_pad.write_text(
        '"AMFSystemDifferentialEquation: you have enabled \\"SkipReduction\\", please make sure..."\n'
        + ("Subkernel diagnostic line...\n" * 800),
        encoding="utf-8",
    )
    assert p_pad.stat().st_size > 16384
    assert _is_skip_reduction_abort(p_pad, {"passed": False, "error": "aborted"}) is True

    p_ft = tmp_path / "ft.log"
    p_ft.write_text('"FTSystemDifferentialEquation: inconsistent masters"\n', encoding="utf-8")
    assert _is_skip_reduction_abort(p_ft, {"passed": False, "error": "aborted"}) is False

    # 2. _cleanup_incomplete_amflow_subsystems preserves ending leaves (has_solution=True, has_diffeq=False)
    rdir = tmp_path / "run_leaf"
    amf = rdir / "cache/amf2topo_amflow"
    for s_id, files in [
        ("0", ["jobs.yaml"]),
        ("1", ["diffeq", "solution"]),
        ("2", ["globalconfig", "preferred", "config", "solution"]),  # ending leaf: NO diffeq!
        ("3", ["diffeq", "solution"]),
        ("4", ["globalconfig", "config"]),  # incomplete aborted system
    ]:
        d = amf / s_id
        d.mkdir(parents=True)
        for fn in files:
            (d / fn).write_text("data\n", encoding="utf-8")
    removed = _cleanup_incomplete_amflow_subsystems(rdir)
    assert sorted(removed) == ["cache/amf2topo_amflow/0", "cache/amf2topo_amflow/4"]
    assert (amf / "1/diffeq").is_file() and (amf / "2/solution").is_file() and (amf / "3/diffeq").is_file()

    # 3. prune_amflow_run_scratch preserves cache_bc & cache_de_* (minus Kira transients) and preserves diffeq on failure!
    rdir_pr = tmp_path / "run_prune"
    for p_rel in [
        "cache_bc/amf2_amflow/0/jobs.yaml",
        "cache_bc/amf2_amflow/1/diffeqsetup/tmp.bin",
        "cache_bc/amf2_amflow/1/solution",
        "cache_de_leg_1_s/sectormappings/map.bin",
        "cache_de_leg_1_s/diffeq",
        "cache/amf2_amflow/0/jobs.yaml",
        "cache/amf2_amflow/1/diffeqsetup/kira.bin",
        "cache/amf2_amflow/1/diffeq",
    ]:
        fp = rdir_pr / p_rel
        fp.parent.mkdir(parents=True, exist_ok=True)
        fp.write_text("payload\n", encoding="utf-8")

    prune_amflow_run_scratch(rdir_pr, preserve_de_cache=True, preserve_failed_amflow_cache=True)
    assert (rdir_pr / "cache/amf2_amflow/1/diffeq").is_file()
    assert not (rdir_pr / "cache/amf2_amflow/0").exists()
    assert not (rdir_pr / "cache/amf2_amflow/1/diffeqsetup").exists()

    prune_amflow_run_scratch(rdir_pr, preserve_de_cache=True, preserve_failed_amflow_cache=False)
    assert (rdir_pr / "cache_bc/amf2_amflow/1/solution").is_file()
    assert not (rdir_pr / "cache_bc/amf2_amflow/0").exists()
    assert not (rdir_pr / "cache_bc/amf2_amflow/1/diffeqsetup").exists()
    assert (rdir_pr / "cache_de_leg_1_s/diffeq").is_file()
    assert not (rdir_pr / "cache_de_leg_1_s/sectormappings").exists()
    assert not (rdir_pr / "cache").exists()

    # 4. certify_independent_master_basis active_set membership & topology enforcement
    myint = tmp_path / "myintegrals"
    rules = tmp_path / "rules.m"
    masters_f = tmp_path / "foreign_masters"
    myint.write_text("topoA[2, 1]\ntopoA[1, 1]\n", encoding="utf-8")
    rules.write_text("{topoA[2, 1] -> topoA[1, 1]}\n", encoding="utf-8")
    masters_f.write_text("foreignTopo[9, 9]\n", encoding="utf-8")

    assert certify_independent_master_basis([(7, 7)], kira_myintegrals_path=myint, kira_rules_path=rules)["certified"] is False
    assert certify_independent_master_basis([(1, 1)], expected_topology="topoB", kira_myintegrals_path=myint, kira_rules_path=rules)["certified"] is False
    assert certify_independent_master_basis([(1, 1)], expected_topology="topoA", kira_myintegrals_path=myint, kira_rules_path=rules)["certified"] is True
    assert certify_independent_master_basis([(9, 9)], kira_masters_path=masters_f)["certified"] is False
    assert certify_independent_master_basis([(9, 9)], expected_topology="topoA", kira_masters_path=masters_f)["certified"] is False
    assert certify_independent_master_basis([(9, 9)], expected_topology="foreignTopo", kira_masters_path=masters_f)["certified"] is True

    # 5. verify_strict_cpp_desolver_evidence requires active HEP_CPP_LINK_CONFIRMED run logs!
    ev_ws = tmp_path / "ev_ws"
    (ev_ws / "cpp_evidence").mkdir(parents=True)
    atomic_json(ev_ws / "cpp_evidence/cpp_777.json", {"backend": "CPP", "link_is_object": True, "process_id": 777, "attempt_nonce": "test", "timestamp": 100})
    ev_no_log = verify_strict_cpp_desolver_evidence(ev_ws)
    assert ev_no_log["verified"] is False and ev_no_log["confirmed_cache_log_count"] == 0

    run_log = ev_ws / "stdout.log"
    run_log.write_text("HEP_CPP_LINK_CONFIRMED pid=777 attempt_nonce=test ts=100\n", encoding="utf-8")
    ev_with_log = verify_strict_cpp_desolver_evidence(ev_ws, job_stdout_path=run_log)
    assert ev_with_log["verified"] is True and ev_with_log["confirmed_cache_log_count"] == 1

    # Post-prune reconnect: attestation preserves verification, while tampering cpp_*.json invalidates it!
    run_log.unlink()
    assert verify_strict_cpp_desolver_evidence(ev_ws)["verified"] is True
    atomic_json(ev_ws / "cpp_evidence/cpp_888.json", {"backend": "CPP", "link_is_object": True, "process_id": 888})
    assert verify_strict_cpp_desolver_evidence(ev_ws)["verified"] is False


# ---------------------------------------------------------------------------
# 6. Stage II: Wave-Quantized N_eps Sizing, Dynamic Full-Machine Pool & Light-Host k_shift Isolation
# ---------------------------------------------------------------------------
def test_stage2_wave_quantized_thread_selection_and_dynamic_bundle_pool(tmp_path: Path) -> None:
    assert a.schedule_amflow2_bundle is schedule_deduplicated_bundle

    # 1. Exact 1-wave, congested 2-wave, and k-wave quantization math
    assert a.select_optimal_amflow_threads(37, 256) == 37
    assert a.select_optimal_amflow_threads(38, 40) == 38
    assert a.select_optimal_amflow_threads(37, 96, prefer_two_waves=True) == 19
    assert a.select_optimal_amflow_threads(29, 96, prefer_two_waves=True) == 15
    assert a.select_optimal_amflow_threads(37, 24) == 19
    assert a.select_optimal_amflow_threads(37, 15) == 13

    # 2. Auto 1-wave N_eps thread discovery in evaluate_family_amflow2 vs explicit n_threads
    cfg_auto = Amflow2GoldenConfig(eps_order=13, precision_goal=100)
    cfg_explicit = Amflow2GoldenConfig(eps_order=13, precision_goal=100, n_threads=8)
    assert cfg_auto.n_threads == 24 and getattr(cfg_auto, "_auto_n_threads", False) is True
    assert cfg_explicit.n_threads == 8 and getattr(cfg_explicit, "_auto_n_threads", True) is False
    assert "_auto_n_threads" not in cfg_auto.to_dict()

    # 3. 256-core full-machine 1-wave concurrency: 6 independent 2-loop families (N_eps=39 each -> 234 <= 256)
    import threading

    fams_256 = tuple(
        CanonicalFamilySpec(
            family_id=f"fam_256_{i}",
            loop_momenta=("q1", "q2"),
            external_momenta=("p1",),
            propagators=(
                PropagatorDef("q1", f"m{i}", 1),
                PropagatorDef("q2", f"m{i}", 1),
                PropagatorDef("q1+q2-p1", "0", 1),
            ),
            scalar_product_rules={"p1^2": "s"},
            kinematic_point={"s": "6561"},
            mass_values={f"m{i}": str(10 + i)},
            masters_by_d0={4: ((1, 1, 1),)},
        )
        for i in range(6)
    )
    ws_256 = tmp_path / "ws_256"
    ws_256.mkdir()
    bar_6 = threading.Barrier(6, timeout=5.0)
    lock_256 = threading.Lock()
    active_slices_256: dict[str, list[int]] = {}
    peak_active_256 = 0
    in_flight_256: set[int] = set()
    overlap_detected_256 = False

    def _mock_eval_256(root, sp, cfg, **kw):
        nonlocal peak_active_256, overlap_detected_256
        sl = list(kw["cpu_ids"])
        with lock_256:
            if in_flight_256 & set(sl):
                overlap_detected_256 = True
            in_flight_256.update(sl)
            active_slices_256[sp.family_id] = sl
            peak_active_256 = max(peak_active_256, len(active_slices_256))
        bar_6.wait()
        with lock_256:
            in_flight_256.difference_update(sl)
        return {"passed": True, "family_id": sp.family_id, "cores_allocated": len(sl)}

    with (
        patch.object(a.ResourceGuard, "check", return_value=FAKE_HEALTHY_SNAP),
        patch.object(a, "discover_available_cpu_ids", return_value=list(range(256))),
        patch.object(a, "evaluate_family_amflow2", side_effect=_mock_eval_256),
    ):
        res_256 = a.schedule_amflow2_bundle(
            ws_256,
            CanonicalFamilyBundle(fams_256, {}),
            k_shift_by_family={f.family_id: 6 for f in fams_256},  # eps_order=14 -> N_eps=39
            dry_run_plan_only=False,
        )
    assert len(res_256["executions"]) == 6
    assert overlap_detected_256 is False
    assert peak_active_256 == 6
    assert all(len(sl) == 39 for sl in active_slices_256.values())

    # 4. 96-core congested 2-wave dispatch: 5 families with N_eps=[37, 37, 29, 29, 29] (sum=161 > 96)
    #    All 5 run simultaneously at [19, 19, 15, 15, 15] = 83 <= 96 cores, LPT-heaviest complex-mass first!
    fams_96 = []
    ks_96 = {}
    for i in range(5):
        is_heavy = i in (3, 4)  # put heavy complex-mass families last in input to verify LPT reordering!
        mval = f"{20 + i} - I" if is_heavy else str(20 + i)
        fid = f"fam_96_{i}"
        fams_96.append(
            CanonicalFamilySpec(
                family_id=fid,
                loop_momenta=("q1", "q2"),
                external_momenta=("p1",),
                propagators=(
                    PropagatorDef("q1", f"m{i}", 1),
                    PropagatorDef("q2", f"m{i}", 1),
                    PropagatorDef("q1+q2-p1", "0", 1),
                ),
                scalar_product_rules={"p1^2": "s"},
                kinematic_point={"s": "6561"},
                mass_values={f"m{i}": mval},
                masters_by_d0={4: ((1, 1, 1),)},
            )
        )
        ks_96[fid] = 5 if is_heavy else 2  # N_eps = 37 for heavy, 29 for light

    ws_96 = tmp_path / "ws_96"
    ws_96.mkdir()
    bar_5 = threading.Barrier(5, timeout=5.0)
    start_order_96: list[str] = []
    slices_96: dict[str, list[int]] = {}
    in_flight_96: set[int] = set()
    overlap_96 = False

    def _mock_eval_96(root, sp, cfg, **kw):
        nonlocal overlap_96
        sl = list(kw["cpu_ids"])
        with lock_256:
            if in_flight_96 & set(sl):
                overlap_96 = True
            in_flight_96.update(sl)
            start_order_96.append(sp.family_id)
            slices_96[sp.family_id] = sl
        bar_5.wait()
        with lock_256:
            in_flight_96.difference_update(sl)
        return {"passed": True, "family_id": sp.family_id}

    with (
        patch.object(a.ResourceGuard, "check", return_value=FAKE_HEALTHY_SNAP),
        patch.object(a, "evaluate_family_amflow2", side_effect=_mock_eval_96),
    ):
        a.schedule_amflow2_bundle(
            ws_96,
            CanonicalFamilyBundle(tuple(fams_96), {}),
            k_shift_by_family=ks_96,
            cpu_ids=list(range(112, 208)),  # 96 cores
            dry_run_plan_only=False,
        )
    assert overlap_96 is False
    assert set(start_order_96[:2]) == {"fam_96_3", "fam_96_4"}
    assert len(slices_96["fam_96_3"]) == 19 and len(slices_96["fam_96_4"]) == 19
    assert len(slices_96["fam_96_0"]) == 15 and len(slices_96["fam_96_1"]) == 15 and len(slices_96["fam_96_2"]) == 15

    # 5. Per-class cache check + pending-only k_shift isolation (light-host planar re-ranking synergy)
    ws_lh = tmp_path / "ws_lh"
    ws_lh.mkdir()
    sp_lh = {"p1^2": "s"}
    shared_p = (PropagatorDef("q1", "0"), PropagatorDef("q1 - p1", "m"))
    fam_light = CanonicalFamilySpec(
        family_id="fam_light_host",
        loop_momenta=("q1",),
        external_momenta=("p1",),
        scalar_product_rules=sp_lh,
        propagators=shared_p + (PropagatorDef("q1 + p1", "m"),),
        kinematic_point={"s": "6561"},
        mass_values={"m": "3"},
        masters_by_d0={4: ((1, 1, 1), (1, 1, 0))},
    )
    fam_heavy_sub = CanonicalFamilySpec(
        family_id="fam_heavy_consumer",
        loop_momenta=("q1",),
        external_momenta=("p1",),
        scalar_product_rules=sp_lh,
        propagators=shared_p,
        kinematic_point={"s": "6561"},
        mass_values={"m": "3"},
        masters_by_d0={4: ((1, 1),)},
    )
    # Cache heavy shared subsector MI at ks=4 (c_min=-2 -> prec=100, pow=6) AND light top MI at ks=1 (prec=85, pow=3)
    nid_sub = compute_family_numeric_identity(fam_heavy_sub, d0=4, ordered_masters=[(1, 1)])
    vp_sub = _write_valid_wl(ws_lh / "runs/sub/amflow2_values.wl", fid="fam_heavy_consumer", nid=nid_sub, masters=[(1, 1)], prec=105)
    register_completed_family_voucher(
        ws_lh, vp_sub.parent, spec=fam_heavy_sub, numeric_identity=nid_sub, d0=4,
        ordered_masters=[(1, 1)], precision_goal=105, eps_order=8, max_laurent_pow=6,
        values_wl_path=vp_sub, job_id="j_sub_ks4",
    )
    # Before caching light top MI: uncached (1,1,1) on fam_light_host MUST NOT inherit cached subsector ks=4!
    with patch.object(a.ResourceGuard, "check", return_value=FAKE_HEALTHY_SNAP):
        plan_partial = schedule_deduplicated_bundle(
            ws_lh,
            CanonicalFamilyBundle((fam_light, fam_heavy_sub), {}),
            base_config=Amflow2GoldenConfig(precision_goal=70, eps_order=2),
            k_shift_by_family={"fam_light_host": 1, "fam_heavy_consumer": 4},
            target_verified_digits=70,
            target_amplitude_eps_order=0,
            dry_run_plan_only=True,
        )
    assert plan_partial["skipped_unique_mi_count"] == 1
    assert plan_partial["pending_unique_mi_count"] == 1
    hb = next(b for b in plan_partial["family_batches"] if b["family_id"] == "fam_light_host")
    # 1-loop: c_min=-2, ks=1 -> req_max_pow = 0 - (-2) + 1 = 3 -> eps_order = 2 + 3 = 5 (NOT 8 from ks=4!)
    assert hb["config"]["eps_order"] == 5

    # Now cache (1,1,1) at ks=1 (prec=85, pow=3) -> BOTH MIs hit (zero false miss from ks=4)!
    nid_top = compute_family_numeric_identity(fam_light, d0=4, ordered_masters=[(1, 1, 1)])
    vp_top = _write_valid_wl(ws_lh / "runs/top/amflow2_values.wl", fid="fam_light_host", nid=nid_top, masters=[(1, 1, 1)], prec=85)
    register_completed_family_voucher(
        ws_lh, vp_top.parent, spec=fam_light, numeric_identity=nid_top, d0=4,
        ordered_masters=[(1, 1, 1)], precision_goal=85, eps_order=5, max_laurent_pow=3,
        values_wl_path=vp_top, job_id="j_top_ks1",
    )
    with patch.object(a.ResourceGuard, "check", return_value=FAKE_HEALTHY_SNAP):
        plan_all_hit = schedule_deduplicated_bundle(
            ws_lh,
            CanonicalFamilyBundle((fam_light, fam_heavy_sub), {}),
            base_config=Amflow2GoldenConfig(precision_goal=70, eps_order=2),
            k_shift_by_family={"fam_light_host": 1, "fam_heavy_consumer": 4},
            target_verified_digits=70,
            target_amplitude_eps_order=0,
            dry_run_plan_only=True,
        )
    assert plan_all_hit["skipped_unique_mi_count"] == 2
    assert plan_all_hit["pending_unique_mi_count"] == 0


# ---------------------------------------------------------------------------
# 7. Stage II: Wolfram -script Quoted C++ Evidence, Non-Destructive Timeout Seeding & Auto Pool Transport
# ---------------------------------------------------------------------------
def test_stage2_wolfram_script_quoted_cpp_evidence_and_spoof_rejection(tmp_path: Path) -> None:
    rdir = tmp_path / "run_q"
    (rdir / "cpp_evidence").mkdir(parents=True)
    (rdir / "cache/amf2_amflow/1").mkdir(parents=True)
    job_dir = tmp_path / "jobs/job-q1"
    job_dir.mkdir(parents=True)
    stdout = job_dir / "stdout.log"
    stdout.write_text("Wolfram script finished\n", encoding="utf-8")
    spec_p = job_dir / "spec.json"
    atomic_json(
        spec_p,
        {
            "job_id": "job-q1",
            "env": {
                "HEP_PARENT_JOB_ID": "job-q1",
                "HEP_ATTEMPT_ID": "att-q1",
                "HEP_ATTEMPT_NONCE": "nonce123",
                "HEP_ATTEMPT_START_TS": "1700000100",
            },
        },
    )
    os.utime(spec_p, (1700000100, 1700000100))

    for pid, ts in ((2490966, 1700000105), (2496449, 1700000112)):
        ev_f = rdir / f"cpp_evidence/cpp_{pid}.json"
        atomic_json(
            ev_f,
            {
                "backend": "CPP",
                "link_is_object": True,
                "process_id": pid,
                "job_id": "job-q1",
                "attempt_id": "att-q1",
                "attempt_nonce": "nonce123",
                "timestamp": ts,
            },
        )
        os.utime(ev_f, (ts, ts))

    border_log = rdir / "cache/amf2_amflow/1/border.log.out"
    border_log.write_text(
        '"HEP_CPP_LINK_CONFIRMED pid="2490966" job_id=""job-q1"" attempt_id=""att-q1"" attempt_nonce=""nonce123"" ts="1700000105\n',
        encoding="utf-8",
    )
    sol_log = rdir / "cache/amf2_amflow/1/solution.log.out"
    sol_log.write_text(
        '"\\"HEP_CPP_LINK_CONFIRMED pid=\\"2496449\\" job_id=\\"\\"job-q1\\"\\" attempt_id=\\"\\"att-q1\\"\\" attempt_nonce=\\"\\"nonce123\\"\\" ts=\\"1700000112\\n"\n',
        encoding="utf-8",
    )
    os.utime(border_log, (1700000106, 1700000106))
    os.utime(sol_log, (1700000113, 1700000113))

    ev_ok = verify_strict_cpp_desolver_evidence(rdir, job_stdout_path=stdout)
    assert ev_ok["verified"] is True
    assert ev_ok["link_count"] == 2
    assert ev_ok["confirmed_cache_log_count"] == 2

    # Quoted empty nonce MUST fail closed!
    sol_log.write_text(
        '"HEP_CPP_LINK_CONFIRMED pid="2496449" job_id=""job-q1"" attempt_id=""att-q1"" attempt_nonce=""" ts="1700000112\n',
        encoding="utf-8",
    )
    os.utime(sol_log, (1700000114, 1700000114))
    (rdir / "cpp_evidence/verified_log_attestation.json").unlink(missing_ok=True)
    assert verify_strict_cpp_desolver_evidence(rdir, job_stdout_path=stdout)["verified"] is False


def test_stage2_non_destructive_timeout_checkpoint_seeding_and_pt2_auto_pool(tmp_path: Path) -> None:
    ws = tmp_path / "ws_retry_pt2"
    ws.mkdir()
    for fn in ("AMFlow.m", "strict.wl", "wls.wls"):
        (ws / fn).write_text("(* stub *)\n", encoding="utf-8")

    stub_retry = ws / "stub_retry_pt2.py"
    stub_retry.write_text(
        "#!/usr/bin/env python3\n"
        "import hashlib, json, os\n"
        "from pathlib import Path\n"
        "req_bytes = Path(os.environ['HEP_AMF2_REQUEST']).read_bytes()\n"
        "req = json.loads(req_bytes)\n"
        "out = Path(os.environ['HEP_AMF2_OUT'])\n"
        "ev = Path(os.environ['HEP_CPP_EVIDENCE_DIR'])\n"
        "ev.mkdir(parents=True, exist_ok=True)\n"
        "pid = os.getpid()\n"
        "job, attempt = os.environ['HEP_PARENT_JOB_ID'], os.environ['HEP_ATTEMPT_ID']\n"
        "nonce, ts = os.environ['HEP_ATTEMPT_NONCE'], int(os.environ['HEP_ATTEMPT_START_TS'])\n"
        "amf = out / 'cache/amf2_amflow'\n"
        "if 'v1' in job and req['mode'] == 'batch_solve':\n"
        "    for sid, files in [('0', ['jobs.yaml']), ('1', ['globalconfig', 'diffeq', 'solution', 'solution.sig.wl']), ('2', ['globalconfig', 'diffeq']), ('3', ['config'])]:\n"
        "        d = amf / sid\n"
        "        d.mkdir(parents=True, exist_ok=True)\n"
        "        for f in files:\n"
        "            (d / f).write_text('checkpoint_payload\\n')\n"
        "    (amf / '3/diffeq').write_text('')\n"
        "    (amf / '2/diffeqsetup').mkdir(parents=True, exist_ok=True)\n"
        "    (amf / '2/diffeqsetup/tmp.bin').write_text('scratch\\n')\n"
        "    os.mkfifo(amf / '2/fermat.fifo')\n"
        "    (out / 'amflow2_report.json').write_text(json.dumps({'passed': False, 'error': 'simulated_timeout'}))\n"
        "    raise SystemExit(124)\n"
        "seeded_ok = (amf / '1/solution').is_file() and (amf / '2/diffeq').is_file() and not (amf / '3').exists()\n"
        "(ev / f'cpp_{pid}.json').write_text(json.dumps({'backend': 'CPP', 'link_is_object': True, 'process_id': pid, 'job_id': job, 'attempt_id': attempt, 'attempt_nonce': nonce, 'timestamp': ts}))\n"
        "print(f'\"HEP_CPP_LINK_CONFIRMED pid=\"{pid}\" job_id=\"\"{job}\"\" attempt_id=\"\"{attempt}\"\" attempt_nonce=\"\"{nonce}\"\" ts=\"{ts}')\n"
        "fid = req['family_id']\n"
        "prec = req['config']['precision_goal']\n"
        "nid = req['numeric_identity']\n"
        "rules = ', '.join(f'CanonInt[\"{fid}\",{{{m[0]},{m[1]}}}]->1.25`{prec}' for m in req['ordered_masters'])\n"
        "values = out / 'amflow2_values.wl'\n"
        "values.write_text(f'<|\"family_id\"->\"{fid}\",\"d0\"->4,\"loop_order\"->1,\"measure\"->\"canonical_bare\",\"precision_goal\"->{prec},\"max_laurent_pow\"->2,\"numeric_identity\"->\"{nid}\",\"canonical_rules\"->{{{rules}}}|>\\n')\n"
        "sha = hashlib.sha256(values.read_bytes()).hexdigest()\n"
        "(out / 'amflow2_report.json').write_text(json.dumps({'passed': True, 'seeded_ok': seeded_ok, 'de_cache_env': os.environ.get('HEP_AMF2_DE_CACHE_DIR', ''), 'auto_pool_flag': bool(req.get('auto_pool_base_values')), 'base_wl': req.get('base_values_wl_path', ''), 'request_digest': req['request_digest'], 'request_file_sha256': hashlib.sha256(req_bytes).hexdigest(), 'request_sha256': req['request_digest'], 'values_wl_sha256': sha, 'outputs_sha256': {str(values): sha}}))\n",
        encoding="utf-8",
    )
    stub_retry.chmod(0o755)
    cpus = [min(os.sched_getaffinity(0))] if hasattr(os, "sched_getaffinity") else [0]
    spec_pt1 = _make_1l_bubble("fam_seed", mass_sym="m", mass_val="2", s_val="6561")

    with patch.object(a.ResourceGuard, "check", return_value=FAKE_HEALTHY_SNAP):
        # Attempt v1 fails/times out -> preserves 1/solution & 2/diffeq, purges 0/, 3/ (0-byte diffeq), diffeqsetup, and fermat.fifo!
        r_v1 = evaluate_family_amflow2(
            ws, spec_pt1, Amflow2GoldenConfig(n_threads=1, precision_goal=80, eps_order=4),
            cpu_ids=cpus, job_prefix="tmo", attempt="v1", allow_resume_skip=False,
            amflow_pkg=ws / "AMFlow.m", strict_desolver_wl=ws / "strict.wl",
            wolfram_bin=stub_retry, wls_script=ws / "wls.wls", license_file=ws / "no_lic",
        )
        assert r_v1["passed"] is False
        v1_dir = Path(r_v1["values_wl_path"]).parent
        assert (v1_dir / "cache/amf2_amflow/1/solution").is_file()
        assert (v1_dir / "cache/amf2_amflow/2/diffeq").is_file()
        assert not (v1_dir / "cache/amf2_amflow/2/diffeqsetup").exists()
        assert not (v1_dir / "cache/amf2_amflow/2/fermat.fifo").exists()
        assert not (v1_dir / "cache/amf2_amflow/3").exists()

        # Attempt v2 automatically seeds 1/ & 2/ from v1 before Wolfram starts!
        r_v2 = evaluate_family_amflow2(
            ws, spec_pt1, Amflow2GoldenConfig(n_threads=1, precision_goal=80, eps_order=4),
            cpu_ids=cpus, job_prefix="tmo", attempt="v2", allow_resume_skip=False,
            amflow_pkg=ws / "AMFlow.m", strict_desolver_wl=ws / "strict.wl",
            wolfram_bin=stub_retry, wls_script=ws / "wls.wls", license_file=ws / "no_lic",
        )
        assert r_v2["passed"] is True
        assert r_v2["seeded_from_prior_cache"]["seeded"] is True
        assert r_v2["seeded_from_prior_cache"]["copied_subsystems"] == 2
        assert r_v2["wolfram_report"]["seeded_ok"] is True
        assert r_v2["wolfram_report"]["de_cache_env"] == str((ws / "runtime/amflow2_de_cache").resolve())

        # Now run pt2 small_int_transport (subset master [(1, 1)]) WITHOUT base_values_wl_path:
        # automatically discovers & attests Point-1 voucher from ws2_mi_pool_index.json in milliseconds!
        r_pt2 = evaluate_family_amflow2(
            ws, spec_pt1, Amflow2GoldenConfig(n_threads=1, precision_goal=80, eps_order=4),
            ordered_masters=[(1, 1)],
            mode="small_int_transport",
            base_point={"s": "6561"},
            target_point={"s": "10000"},
            transport_legs=[KinematicTransportLeg(var="s", start="6561", end="10000", fixed={})],
            cpu_ids=cpus, job_prefix="pt2auto", attempt="v1",
            amflow_pkg=ws / "AMFlow.m", strict_desolver_wl=ws / "strict.wl",
            wolfram_bin=stub_retry, wls_script=ws / "wls.wls", license_file=ws / "no_lic",
        )
        assert r_pt2["passed"] is True
        assert r_pt2["auto_injected_pool_boundary"] is True
        assert r_pt2["auto_pool_lookup_milliseconds"] < 25.0
        assert r_pt2["wolfram_report"]["auto_pool_flag"] is True
        assert r_pt2["wolfram_report"]["base_wl"] == r_v2["values_wl_path"]
