"""Regression tests for Codex Ultra Gate-1 Round-1 through Round-8 findings (P01..P17)."""
from __future__ import annotations

from dataclasses import replace
import hashlib
import json
import os
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from hep_agent import amflow2_scheduler as a
from hep_agent import two_loop_pipeline as tlp
from hep_agent.backends.base import (
    CanonicalIRRoundtripError,
    PropagatorDef,
    verify_family_bundle_propagator_roundtrip,
)
from hep_agent.dim_shift import stage_kira_lowering_directory
from hep_agent.integral_dedup import CanonicalFamilyBundle, CanonicalFamilySpec
from hep_agent.kira_minimizer import check_exported_rule_closure
from hep_agent.paths import atomic_json, read_json

FAKE_SNAP = SimpleNamespace(
    mem_available_gib=450.0,
    disk_free_gib=800.0,
    can_dispatch=True,
    to_dict=lambda: {"mem_available_gib": 450.0, "disk_free_gib": 800.0, "can_dispatch": True},
)


def test_p01_p13_migration_quarantines_tampered_request_and_voucher_binding(tmp_path: Path) -> None:
    ws = (tmp_path / "ws").resolve()
    run_dir = ws / "runs/tampered"
    run_dir.mkdir(parents=True)
    spec_m2 = CanonicalFamilySpec(
        family_id="fam_bub",
        loop_momenta=("q1",),
        external_momenta=("p1",),
        momentum_conservation={"p2": "-p1"},
        scalar_product_rules={"p1^2": "s"},
        propagators=(PropagatorDef("q1", "0", 1), PropagatorDef("q1 - p1", "m", 1)),
        kinematic_point={"s": "6561"},
        mass_values={"m": "2"},
        masters_by_d0={4: ((1, 1),)},
    )
    vp = run_dir / "amflow2_values.wl"
    nid_m2 = a.compute_family_numeric_identity(spec_m2, d0=4, ordered_masters=[(1, 1)])
    vp.write_text(f'<|"numeric_identity"->"{nid_m2}","family_id"->"fam_bub",'
                  '"canonical_rules"->{CanonInt["fam_bub",{1,1}]->1.25`80}|>\n', encoding="utf-8")
    val_sha = hashlib.sha256(vp.read_bytes()).hexdigest()
    atomic_json(run_dir / "completion.json", {
        "schema": "hep_agent.ws2_family_completion.v1",
        "passed": True,
        "family_id": "fam_bub",
        "d0": 4,
        "loop_order": 1,
        "precision_goal": 80,
        "eps_order": 4,
        "max_laurent_pow": 2,
        "ordered_masters": [[1, 1]],
        "numeric_identity": nid_m2,
        "values_wl_path": str(vp),
        "values_wl_sha256": val_sha,
        "values_size": vp.stat().st_size,
    })
    # Adjacent amflow2_request.json tampered to m=3 MUST be quarantined, NEVER relabeled to m=3!
    spec_m3 = replace(spec_m2, mass_values={"m": "3"})
    req_m3 = a._build_family_request_payload(
        spec_m3, a.Amflow2GoldenConfig(precision_goal=80, eps_order=4),
        ordered_masters=[(1, 1)], numeric_identity=nid_m2, mode="batch_solve",
    )
    atomic_json(run_dir / "amflow2_request.json", req_m3)
    (ws / "runtime").mkdir(parents=True)
    atomic_json(ws / a.MI_INDEX_RELPATH, {
        "schema": 1,
        "by_numeric_identity": {
            nid_m2: {
                "family_id": "fam_bub",
                "d0": 4,
                "precision_goal": 80,
                "max_laurent_pow": 2,
                "completion_voucher_path": str(run_dir / "completion.json"),
                "values_wl_path": str(vp),
                "values_wl_sha256": val_sha,
                "values_size": vp.stat().st_size,
            }
        },
        "by_canonical_mi": {},
    })
    mig = a.migrate_mi_pool_index(ws)
    assert mig["migrated_family_records"] == 0
    assert mig["quarantined_count"] == 1
    assert read_json(ws / a.MI_INDEX_RELPATH)["by_canonical_mi"] == {}

    # P13: Foreign numeric_identity and empty canonical_rules rejected on registration
    with pytest.raises(a.NumericIdentityMismatchError):
        a.register_completed_family_voucher(
            ws, run_dir, spec=spec_m2,
            numeric_identity=a.compute_family_numeric_identity(spec_m3, d0=4, ordered_masters=[(1, 1)]),
            d0=4, ordered_masters=[(1, 1)], precision_goal=80, eps_order=4, max_laurent_pow=2,
            values_wl_path=vp, job_id="j_mismatch",
        )
    vp_empty = run_dir / "empty_rules.wl"
    vp_empty.write_text('<|"canonical_rules"->{}|>\n', encoding="utf-8")
    with pytest.raises(ValueError, match="empty canonical_rules"):
        a.register_completed_family_voucher(
            ws, run_dir, spec=spec_m2, numeric_identity=nid_m2,
            d0=4, ordered_masters=[(1, 1)], precision_goal=80, eps_order=4, max_laurent_pow=2,
            values_wl_path=vp_empty, job_id="j_empty",
        )


def test_p02_dedup_scheduler_resolves_repeated_family_ids_across_points(tmp_path: Path) -> None:
    sp = {"p1^2": "s"}
    f1_pt1 = CanonicalFamilySpec(
        family_id="fam_shared_1", loop_momenta=("q1",), external_momenta=("p1",),
        scalar_product_rules=sp, propagators=(PropagatorDef("q1", "0"), PropagatorDef("q1-p1", "m1")),
        kinematic_point={"s": "10"}, mass_values={"m1": "2"}, masters_by_d0={4: ((1, 1),)},
    )
    f2_pt1 = CanonicalFamilySpec(
        family_id="fam_shared_2", loop_momenta=("q1",), external_momenta=("p1",),
        scalar_product_rules=sp, propagators=(PropagatorDef("q1", "0"), PropagatorDef("q1-p1", "m2")),
        kinematic_point={"s": "10"}, mass_values={"m2": "3"}, masters_by_d0={4: ((1, 1),)},
    )
    f1_pt2 = replace(f1_pt1, kinematic_point={"s": "20"})
    f2_pt2 = replace(f2_pt1, kinematic_point={"s": "20"})
    with patch.object(a.ResourceGuard, "check", return_value=FAKE_SNAP):
        plan = a.schedule_deduplicated_bundle(
            tmp_path, CanonicalFamilyBundle((f1_pt1, f2_pt1, f1_pt2, f2_pt2), {}), dry_run_plan_only=True
        )
    nids = {b["numeric_identity"] for b in plan["family_batches"]}
    assert len(nids) == 4
    expected = {
        a.compute_family_numeric_identity(f, d0=4, ordered_masters=[(1, 1)])
        for f in (f1_pt1, f2_pt1, f1_pt2, f2_pt2)
    }
    assert nids == expected


def test_p03_p04_p05_composite_mass_squaring_nc1b_and_kira_closure(tmp_path: Path) -> None:
    # P03: (2*m)^2 = 4*m^2 -> 36 when m=3 (NOT 2*m2 = 18!)
    fam_2m = CanonicalFamilySpec(
        family_id="fam_2m", loop_momenta=("q1",), external_momenta=("p1",),
        scalar_product_rules={"p1^2": "s"},
        propagators=(PropagatorDef("q1", "0"), PropagatorDef("q1 - p1", "2*m")),
        kinematic_point={"s": "100"}, mass_values={"m": "3"}, masters_by_d0={4: ((1, 1),)},
    )
    stage_kira_lowering_directory(tmp_path / "kira_2m", fam_2m, [(1, 1)])
    fam_yaml = (tmp_path / "kira_2m" / "config/integralfamilies.yaml").read_text(encoding="utf-8")
    assert "4*m2" in fam_yaml and "2*m2" not in fam_yaml

    # P03: Decimal vs exact Gaussian rational equivalence in _enrich_bundle_mass_values
    fam_dec = replace(fam_2m, mass_values={"m": "91.1535 - 0.0136*I"})
    enriched = tlp._enrich_bundle_mass_values(
        CanonicalFamilyBundle((fam_dec,), {}),
        extra_mass_values={"m": "182307/2000 - 17/1250*I"},
    )
    assert len(enriched.families) == 1

    # P04: NC-1B rejects independent symbol mw2 against mw^2
    ref_fam = CanonicalFamilySpec(
        family_id="f_ref", loop_momenta=("q1",), external_momenta=("p1",),
        scalar_product_rules={"p1^2": "mw^2"}, propagators=(PropagatorDef("q1+p1", "mw"),),
        targets_by_d0={4: ((1,),)}, masters_by_d0={4: ((1,),)},
    )
    cand_fam = replace(ref_fam, scalar_product_rules={"p1^2": "mw2"})
    with pytest.raises(CanonicalIRRoundtripError):
        verify_family_bundle_propagator_roundtrip(
            CanonicalFamilyBundle((cand_fam,), {}),
            CanonicalFamilyBundle((ref_fam,), {}),
        )

    # P05: Kira closure rejects Null, 1/0, (d+)*fam[1,1], and uncertified terminal leaves when masters_file_path=None
    t_file = tmp_path / "target"
    t_file.write_text("fam[2,1]\n", encoding="utf-8")
    m_file = tmp_path / "masters"
    m_file.write_text("fam[1,1]\n", encoding="utf-8")
    for bad_rhs in ("Null", "1/0*fam[1,1]", "(d+)*fam[1,1]"):
        r_file = tmp_path / "bad_rules.m"
        r_file.write_text(f"{{fam[2,1] -> {bad_rhs}}}\n", encoding="utf-8")
        res = check_exported_rule_closure(t_file, r_file, masters_file_path=m_file)
        assert res["closed"] is False
    r_inv = tmp_path / "inv_rules.m"
    r_inv.write_text("{fam[2,1] -> fam[5,5]}\n", encoding="utf-8")
    assert check_exported_rule_closure(t_file, r_inv, masters_file_path=None)["closed"] is False


def test_p10_p14_p16_cpp_attestation_l3_completeness_and_gate5_binding(tmp_path: Path) -> None:
    # P10: Partial PID confirmation rejected
    rdir = tmp_path / "amf_run"
    ev = rdir / "cpp_evidence"
    ev.mkdir(parents=True)
    (ev / "cpp_11.json").write_text(json.dumps({"backend": "CPP", "link_is_object": True, "process_id": 11, "attempt_nonce": "test", "timestamp": 100}), encoding="utf-8")
    (ev / "cpp_99.json").write_text(json.dumps({"backend": "CPP", "link_is_object": True, "process_id": 99, "attempt_nonce": "test", "timestamp": 100}), encoding="utf-8")
    log_p = tmp_path / "stdout.log"
    log_p.write_text("HEP_CPP_LINK_CONFIRMED pid=11 attempt_nonce=test ts=100\n", encoding="utf-8")
    cpp_res = a.verify_strict_cpp_desolver_evidence(rdir, job_stdout_path=log_p)
    assert cpp_res["verified"] is False

    # P16: Schema-less / spec-unbound JSONs rejected by run_gate5_blind_benchmark
    for nm in ("l1.json", "l2.json", "l3.json"):
        atomic_json(tmp_path / nm, {"passed": True})
    with pytest.raises(tlp.BlindGateLockedError):
        tlp.run_gate5_blind_benchmark(
            l1_audit_path=tmp_path / "l1.json",
            l2_closure_path=tmp_path / "l2.json",
            l3_consistency_path=tmp_path / "l3.json",
            computed_entries={"0": "1.0"},
            published_reference_entries={"0": "1.0"},
            reference_citation="test-ref",
            expected_spec_id="ws3-spec",
            expected_spec_sha256="deadbeef",
        )


# Round 2. External jobs are synchronous test doubles; the Python orchestrators,
# report readers, identity computations and checkpoint files are real.
@pytest.fixture
def bubble():
    return CanonicalFamilySpec(
        family_id="fam", loop_momenta=("q1",), external_momenta=("p1",),
        momentum_conservation={"p2": "p1"}, scalar_product_rules={"p1^2": "s"},
        propagators=(PropagatorDef("q1", "0"), PropagatorDef("q1-p1", "m")),
        mass_values={"m": "2"}, kinematic_point={"s": "7"},
        dimension_channels_active=(4,), masters_by_d0={4: ((1, 1),)},
        targets_by_d0={4: ((2, 1),)},
    )


def _pack(path, fam, nid, masters, *, rhs="1/3", precision=80, depth=6):
    path.parent.mkdir(parents=True, exist_ok=True)
    rules = ", ".join(f'CanonInt["{fam}",{{{",".join(map(str, m))}}}]->{rhs}' for m in masters)
    identity = f'"numeric_identity"->"{nid}",' if nid else ""
    path.write_text(f'<|{identity}"family_id"->"{fam}","d0"->4,"loop_order"->1,'
                    f'"measure"->"canonical_bare","precision_goal"->{precision},'
                    f'"max_laurent_pow"->{depth},"canonical_rules"->{{{rules}}}|>\n')


def _register(root, fam, path, masters, nid, precision=80, depth=6):
    return a.register_completed_family_voucher(
        root, path.parent, spec=fam, numeric_identity=nid, d0=4,
        ordered_masters=masters, precision_goal=precision, eps_order=depth + 2 * fam.loop_order,
        max_laurent_pow=depth, values_wl_path=path, job_id="synthetic",
    )


def _legacy_record(root, fam):
    (root / a.MI_INDEX_RELPATH).parent.mkdir(exist_ok=True)
    masters = fam.active_masters(4)
    nid = a._compute_legacy_v1_family_numeric_identity(fam, d0=4, ordered_masters=masters)
    path = root / fam.family_id / "amflow2_values.wl"
    _pack(path, fam.family_id, nid, masters)
    voucher = dict(schema="hep_agent.ws2_family_completion.v1", passed=True, family_id=fam.family_id,
                   d0=4, loop_order=1, precision_goal=80, eps_order=8, max_laurent_pow=6,
                   ordered_masters=masters, numeric_identity=nid, values_wl_path=str(path),
                   values_wl_sha256=tlp.sha256_file(path), values_size=path.stat().st_size)
    completion = path.with_name("completion.json")
    atomic_json(completion, voucher)
    request = a._build_family_request_payload(fam, a.Amflow2GoldenConfig(precision_goal=80, eps_order=8),
                                              ordered_masters=masters, numeric_identity=nid, mode="batch_solve")
    atomic_json(path.with_name("amflow2_request.json"), request)
    return nid, {**voucher, "completion_voucher_path": str(completion)}


@pytest.mark.parametrize("new_mass", ["3", "2-I"])
def test_round2_p01_unbound_composite_mass(tmp_path, bubble, new_mass):
    fam = replace(bubble, propagators=(bubble.propagators[0], PropagatorDef("q1-p1", "2*m")))
    nid, entry = _legacy_record(tmp_path, fam)
    req = tmp_path / "fam/amflow2_request.json"
    raw = read_json(req)
    raw["mass_values"]["m"] = new_mass
    atomic_json(req, raw)
    atomic_json(tmp_path / a.MI_INDEX_RELPATH, {"schema": 1, "by_numeric_identity": {nid: entry}, "by_canonical_mi": {}})
    report = a.migrate_mi_pool_index(tmp_path)
    assert (report["migrated_family_records"], report["quarantined_count"]) == (0, 1)


@pytest.mark.parametrize("version", [1, 2])
def test_round2_p01_pending_files_return(tmp_path, bubble, version):
    second = replace(bubble, family_id="second", mass_values={"m": "3"})
    entries = dict(_legacy_record(tmp_path, f) for f in (bubble, second))
    legacy_id, record = list(entries.items())[1]
    index = tmp_path / a.MI_INDEX_RELPATH
    atomic_json(index, {"schema": 1, "index_format_version": version, "by_numeric_identity": entries, "by_canonical_mi": {}})
    (tmp_path / "second").rename(tmp_path / "offline")
    a._maybe_auto_migrate_legacy_pool_index(tmp_path)
    first = read_json(index)
    assert first["index_format_version"] == 2
    assert legacy_id in first["pending_legacy_by_numeric_identity"]
    pending = first["pending_legacy_by_numeric_identity"][legacy_id]
    assert json.loads(json.dumps(record)) in pending["records"]
    assert len(first["by_numeric_identity"]) == 1
    (tmp_path / "offline").rename(tmp_path / "second")
    a._maybe_auto_migrate_legacy_pool_index(tmp_path)
    final = read_json(index)
    assert not final.get("pending_legacy_by_numeric_identity")
    assert set(final["by_numeric_identity"]) == {a.compute_family_numeric_identity(f, d0=4) for f in (bubble, second)}
    assert {row["source_family_id"] for row in final["by_canonical_mi"].values()} == {"fam", "second"}


def _wl(name):
    import re
    path = Path(__file__).resolve().parents[1] / "fixtures" / name
    return re.sub(r"\s+", "", re.sub(r"\(\*.*?\*\)", "", path.read_text(), flags=re.S))


def test_round2_p03_on_shell_squared_mass_and_symbol_mapping(tmp_path, bubble):
    from hep_agent.integral_dedup import classify_integral_in_family, compute_symanzik_polynomials, precompile_family_context

    fam = replace(bubble, mass_values={"mt2": "4"}, scalar_product_rules={"p1^2": "mt2"},
                  propagators=(bubble.propagators[0], PropagatorDef("q1-p1", "mt2")))
    ctx = precompile_family_context(fam)
    assert "mt2" in ctx.pre_squared_masses
    _, f_poly, _ = compute_symanzik_polynomials(
        [(*p, 1) for p in ctx.parsed_props], 1, ctx.dot_products, pre_squared_masses=ctx.pre_squared_masses)
    # Monomials are tuples of zero-based propagator slots. Only alpha_2 squared survives.
    assert f_poly == {(1, 1): (("mt2", 1),)}
    canonical = classify_integral_in_family(ctx, (1, 1), d0=4)["canon_exact"]
    assert "mt2" in repr(canonical) and "__msq__:mt2" not in repr(canonical)
    assert "-smt2=4" in stage_kira_lowering_directory(tmp_path, fam, [(1, 1)])["set_flags"]
    wl = _wl("two_loop_engine/amflow2_batch_and_transport.wls")
    assert ('StringStartsQ[name,"amfUsr"],Symbol["Global`amfUsrU"<>name],'
            'NameQ["System`"<>name],Symbol["Global`amfUsrS"<>name],True,Symbol["Global`"<>name]]') in wl


@pytest.mark.parametrize(("rhs", "closed"), [
    ("fam[1,1]^2", False), ("7", False), ("1+fam[1,1]", False),
    ("(1+(23*d-101)*(31*d-211)/(1-I*imunit))*fam[1,1]", False),
    ("0", True), ("((1+imunit^2)/(1+imunit^2)) fam[1,1]", True),
])
def test_round2_p05_exact_homogeneous_closure(tmp_path, rhs, closed):
    target, masters, rules = (tmp_path / n for n in ("target", "masters", "rules.m"))
    target.write_text("fam[2,1]\n")
    masters.write_text("fam[1,1]\n")
    rules.write_text("{fam[2,1]->" + rhs + "}")
    assert check_exported_rule_closure(target, rules, masters)["closed"] is closed


def _runner(monkeypatch, module, submit):
    class LocalRunner:
        def __init__(self, root):
            self.root = root

        def submit(self, job_id, **kwargs):
            submit(job_id, **kwargs)

        def wait(self, job_id, **kwargs):
            return {"state": "SUCCEEDED", "exit_code": 0, "elapsed_seconds": 0}

    monkeypatch.setattr(module, "JobRunner", LocalRunner)
    monkeypatch.setattr(a.ResourceGuard, "check", lambda *args, **kw: FAKE_SNAP)


def test_round2_p06_checkpoint_reuse(tmp_path, bubble, monkeypatch):
    orch = tlp.TwoLoopPipelineOrchestrator(tmp_path)
    monkeypatch.setattr(orch, "check_resources_or_raise", lambda label: None)
    calls = []
    zero = False

    def reduce(job, *, cwd, **kw):
        calls.append(job)
        job_spec = tmp_path / "jobs" / job / "spec.json"
        job_spec.parent.mkdir(parents=True, exist_ok=True)
        atomic_json(job_spec, {"argv": kw["argv"], "cwd": str(cwd)})
        out = cwd / "results/fam"
        out.mkdir(parents=True, exist_ok=True)
        (out / "masters").write_text("" if zero else "fam[1,1]\n")
        (out / "kira_target.m").write_text("{fam[2,1]->" + ("0" if zero else "2*fam[1,1]") + "}")
        atomic_json(job_spec.with_name("result.json"), {"state": "SUCCEEDED", "exit_code": 0, "finished_at": time.time()})

    _runner(monkeypatch, tlp, reduce)

    def run(fam, directory):
        result = orch.run_stage4_sharded_kira_reduction(CanonicalFamilyBundle((fam,)), {}, directory, threads=1)
        assert result["passed"]
        return result["families"]["fam"]

    run(bubble, "stage4")
    assert run(bubble, "stage4")["reused_checkpoint"]
    changed = replace(bubble, momentum_conservation={"p2": "-p1"})
    fresh = run(changed, "stage4")
    assert len(calls) == 2 and not fresh.get("reused_checkpoint")
    rules = Path(fresh["kira_rules_path"])
    completion = rules.parents[2] / "completion.json"
    rules.with_name("completion.json").unlink()
    doc = read_json(completion)
    doc.pop("stage4_input_fingerprint")
    atomic_json(completion, doc)
    assert run(changed, "stage4")["reused_checkpoint"]
    doc.pop("kira_rules_sha256")
    doc["closure"].pop("rules_sha256", None)
    atomic_json(completion, doc)
    rules.write_text("{fam[2,1]->999*fam[1,1]}")
    assert not run(changed, "stage4").get("reused_checkpoint")
    assert len(calls) == 3 and "999" not in rules.read_text()
    zero = True
    no_masters = replace(bubble, masters_by_d0={})
    fresh = run(no_masters, "zero")
    assert fresh["active_masters"] == [] and fresh["basis_certification"]["certified"]
    completion = Path(fresh["kira_rules_path"]).parents[2] / "completion.json"
    doc = read_json(completion)
    Path(fresh["kira_rules_path"]).with_name("completion.json").unlink()
    doc["basis_certification"]["certified"] = False
    atomic_json(completion, doc)
    assert not run(no_masters, "zero").get("reused_checkpoint")
    assert len(calls) == 5



@pytest.fixture
def process_card():
    from hep_agent.process_compiler import load_process_spec

    return load_process_spec(tlp.REPO_ROOT / "fixtures/two_loop_pipeline/specs/ee_zh_2loop_spec.json")


def test_round2_p07_transplanted_abiss_gauge(tmp_path, process_card):
    from hep_agent.backends.abiss.backend import AbissBackend

    manifest = dict(spec_id=process_card.spec_id, spec_sha256=process_card.spec_sha256(),
                    physics_scheme={"quantum_gauge_xi": "2"})
    path = tmp_path / "manifest.json"
    atomic_json(path, manifest)
    discovery = SimpleNamespace(manifest=manifest, manifest_path=path, manifest_sha256=tlp.sha256_file(path))
    with pytest.raises(ValueError, match="quantum_gauge_xi"):
        AbissBackend(tmp_path).compute_born_reference(process_card, discovery, tmp_path / "born")


@pytest.mark.parametrize("strip", [False, True])
def test_round2_p07_tarasov_output_binding(tmp_path, bubble, monkeypatch, strip):
    from hep_agent import dim_shift as ds

    base = tmp_path / "base.wl"
    base.write_text('<|"family_id"->"fam","d0"->4|>')
    probe = SimpleNamespace(independent_masters=((1, 1),), card_masters=((1, 1),), target_d0s=(6,),
                            base_d0=4, max_k_shift=1, kira_topology="fam", matrices_cache_wl_path=str(base),
                            kira_rules_path=str(base), u_terms_path=str(base), working_precision=360)

    def write_report(job, *, cwd, env, **kw):
        req = read_json(Path(env["HEP_DSHIFT_REQUEST"]))
        shifted = cwd / "shifted_values_d6.wl"
        shifted.write_text("1/3")
        digest = tlp.sha256_file(shifted)
        report = dict(passed=True, request_sha256=req["request_sha256"], shifted_files_by_d0={"6": str(shifted)},
                      outputs_sha256={str(shifted): digest})
        if not strip:
            report["shifted_files_sha256_by_d0"] = {"6": digest}
        atomic_json(Path(env["HEP_DSHIFT_REPORT_PATH"]), report)

    _runner(monkeypatch, ds, write_report)
    result = ds.apply_tarasov_dimension_shift(tmp_path, bubble, probe, base, cpu_ids=[0])
    assert result["passed"] is (not strip)


def _assemble(root, monkeypatch, families=(), *, null_digest=False, precision=80, floor=0, contributions=()):
    from hep_agent import series_assembler as sa

    def write_report(job, *, cwd, env, **kw):
        req = read_json(Path(env["HEP_SERIES_ASM_REQ"]))
        output = cwd / "assembled_coeffs_dim4.wl"
        output.write_text("0")
        atomic_json(Path(env["HEP_SERIES_ASM_REP"]), dict(
            passed=True, request_sha256=None if null_digest else req["request_sha256"],
            outputs_sha256={str(output): tlp.sha256_file(output)}))

    _runner(monkeypatch, sa, write_report)
    monkeypatch.setattr(a.ResourceGuard, "wait_until_safe", lambda *args, **kw: FAKE_SNAP)
    return sa.run_wolfram_series_assembly(root, families=families, active_d0s=(4,), contributions_by_d0={4: list(contributions)},
                                          kinematics_and_couplings={}, min_max_laurent_pow=floor, min_precision_goal=precision,
                                          require_numeric_identity=True, cpu_ids=[0])


def test_round2_p07_assembly_null_request_digest(tmp_path, monkeypatch):
    assert _assemble(tmp_path, monkeypatch)["passed"]
    report = _assemble(tmp_path, monkeypatch, null_digest=True)
    assert not report["passed"] and "request_sha256" in report["error"]


@pytest.mark.parametrize("fault", ["none", "null_digest", "changed_request", "changed_reference"])
def test_round2_p07_amflow_provenance(tmp_path, bubble, monkeypatch, fault):
    ref = tmp_path / "reference.wl"
    ref.write_text("1/3")
    original = tlp.sha256_file(ref)

    def write_report(job, *, cwd, env, **kw):
        req = read_json(Path(env["HEP_AMF2_REQUEST"]))
        assert req["reference_bc_sha256"] == original
        if fault == "changed_request":
            atomic_json(Path(env["HEP_AMF2_REQUEST"]), {**req, "scaling": ["7"]})
        values = cwd / "amflow2_values.wl"
        _pack(values, bubble.family_id, req["numeric_identity"], req["ordered_masters"])
        sha = tlp.sha256_file(values)
        atomic_json(cwd / "amflow2_report.json", dict(
            passed=True, request_digest=None if fault == "null_digest" else req["request_digest"],
            request_file_sha256=tlp.sha256_file(Path(env["HEP_AMF2_REQUEST"])),
            request_sha256=req["request_digest"], outputs_sha256={str(values): sha}, values_wl_sha256=sha,
            blind_verification=dict(valid=True, compared=True, reference_bc_sha256=original)))
        if fault == "changed_reference":
            ref.write_text("2/3")

    _runner(monkeypatch, a, write_report)
    monkeypatch.setattr(a, "verify_strict_cpp_desolver_evidence", lambda *args, **kw: {"verified": True})
    result = a.evaluate_family_amflow2(tmp_path, bubble, a.Amflow2GoldenConfig(n_threads=1, precision_goal=80,
                                     eps_order=8, prune_scratch_after_validation=False),
                                     reference_bc_path=ref, cpu_ids=[0], allow_resume_skip=False)
    assert result["passed"] is (fault == "none")


def _assembly_input(path, fam, masters, nid):
    from hep_agent.series_assembler import FamilyAssemblyInput

    rules = path.parent / "kira_target.m"
    rules.write_text("{}")
    return FamilyAssemblyInput(fam.family_id, fam.family_id, str(rules), {4: str(path)}, {4: nid},
                               {4: [list(m) for m in masters]})


def _refresh_digest(path, *documents):
    for doc in documents:
        doc.update(values_size=path.stat().st_size, values_wl_sha256=tlp.sha256_file(path))


@pytest.mark.parametrize("fault", ["wrong_basis", "foreign_family"])
def test_round2_p08_boundary_pack(tmp_path, bubble, monkeypatch, fault):
    bubble = replace(bubble, kinematic_point={"s": "7", "t": "-2"})
    basis = [(2, 1)] if fault == "wrong_basis" else [(1, 1)]
    nid = a.compute_family_numeric_identity(bubble, d0=4, ordered_masters=basis)
    path = tmp_path / "point1/amflow2_values.wl"
    _pack(path, "fam", nid, basis)
    _register(tmp_path, bubble, path, basis, nid)
    if fault == "foreign_family":
        path.write_text(path.read_text().replace('->1/3}', '->1/3,CanonInt["foreign",{1,1}]->1/3}'))
        completion = path.with_name("completion.json")
        doc = read_json(completion)
        _refresh_digest(path, doc)
        atomic_json(completion, doc)
    with pytest.raises(a.NumericIdentityMismatchError, match="(?i)master|family|foreign"):
        a.evaluate_family_amflow2(tmp_path, bubble, ordered_masters=[(1, 1)], mode="small_int_transport",
                                  base_point=bubble.kinematic_point, base_values_wl_path=path)

    stage5 = tlp.TwoLoopPipelineOrchestrator(tmp_path)
    monkeypatch.setattr(stage5, "check_resources_or_raise", lambda label: None)
    monkeypatch.setattr(tlp, "evaluate_family_amflow2", lambda *args, **kw: pytest.fail("Dispatched invalid boundary"))
    summary = tmp_path / "point1.json"
    atomic_json(summary, {"passed": True, "kinematic_point": bubble.kinematic_point,
                          "mi_values_by_family_d0": {"fam": {"4": str(path)}}})
    endpoint = replace(bubble, kinematic_point={"s": "11", "t": "-2"})
    with pytest.raises(a.NumericIdentityMismatchError, match="(?i)master|family|foreign"):
        stage5.run_stage5_tarasov_and_amflow2(
            CanonicalFamilyBundle((endpoint,)), {"families": {"fam": {"active_masters": [[1, 1]]}}},
            tmp_path / "stage5", transport_from=summary, n_threads=1)


@pytest.mark.parametrize("change", [
    {"mass_values": {"m": "3"}}, {"mass_values": {"m": "2-I"}},
    {"scalar_product_rules": {"p1^2": "s+1"}}, {"scaling_by_d0": {4: ("s+1",)}},
    {"scalar_product_rules": {"p1^2": "2*s-7"}}, {"scaling_by_d0": {4: ("s-6",)}},
])
def test_round3_p08_rejects_foreign_card_before_dispatch(tmp_path, bubble, change):
    with pytest.raises(a.NumericIdentityMismatchError, match="numerical equivalence"):
        a.evaluate_family_amflow2(tmp_path, bubble, mode="small_int_transport",
                                  transport_card_spec=replace(bubble, **change))
    assert not (tmp_path / "jobs").exists()
    assert not (tmp_path / a.MI_INDEX_RELPATH).exists()
    wl = _wl("two_loop_engine/amflow2_batch_and_transport.wls")
    digest = 'ToLowerCase[FileHash[baseValPath,"SHA256","HexString"]]=!=expSha'
    assert wl.index(digest) < wl.index('failOut["Point-1boundarySHA256mismatch:') < wl.index("Get[baseValPath]")


def test_round2_p08_explicit_u_transport_handoff(tmp_path, bubble, monkeypatch):
    fam = replace(bubble, kinematic_point={"s": "10", "t": "-2", "u": "-8"})
    basis = fam.active_masters(4)
    card_nid = a.compute_family_numeric_identity(fam, d0=4)
    path = tmp_path / "transport/amflow2_values.wl"
    orch = tlp.TwoLoopPipelineOrchestrator(tmp_path)
    monkeypatch.setattr(orch, "check_resources_or_raise", lambda label: None)
    baseline = tmp_path / "point1.json"
    atomic_json(baseline, {"passed": True, "kinematic_point": {"s": "8", "t": "-1", "u": "-7"}})

    def transport(root, solver_fam, cfg, **kw):
        assert kw["transport_card_spec"].kinematic_point == fam.kinematic_point
        endpoint = replace(solver_fam, kinematic_point=kw["target_point"])
        native = a.compute_family_numeric_identity(endpoint, d0=4, ordered_masters=basis)
        assert native != card_nid
        depth = cfg.eps_order - 2 * fam.loop_order
        _pack(path, "fam", native, basis, precision=cfg.precision_goal, depth=depth)
        _register(root, endpoint, path, basis, native, cfg.precision_goal, depth)
        return {"passed": True, "numeric_identity": native, "values_wl_path": str(path)}

    monkeypatch.setattr(tlp, "evaluate_family_amflow2", transport)
    result = orch.run_stage5_tarasov_and_amflow2(CanonicalFamilyBundle((fam,)),
                 {"families": {"fam": {"active_masters": [[1, 1]]}}}, tmp_path / "s5",
                 transport_from=baseline, n_threads=1)
    assert result["passed"] and result["numeric_identity_by_family_d4"]["fam"] == card_nid
    voucher = read_json(path.with_name("completion.json"))
    index = read_json(tmp_path / a.MI_INDEX_RELPATH)
    assert a._inspect_values_wl_metadata(path)["embedded_numeric_identity"] == voucher["numeric_identity"] == card_nid
    assert index["by_numeric_identity"][card_nid]["values_wl_sha256"] == voucher["values_wl_sha256"] == tlp.sha256_file(path)
    assert _assemble(tmp_path, monkeypatch, [_assembly_input(path, fam, basis, card_nid)],
                     precision=voucher["precision_goal"])["passed"]


def _assert_payload_guards(tmp_path, bubble, monkeypatch, *, rhs="1/3", fault=None):
    masters = [(1, 1), (2, 1)]
    nid = a.compute_family_numeric_identity(bubble, d0=4, ordered_masters=masters)
    path = tmp_path / "mi/amflow2_values.wl"
    _pack(path, "fam", nid, masters)
    _register(tmp_path, bubble, path, masters, nid)
    _pack(path, "fam", "" if fault == "missing_identity" else nid,
          [(9, 9)] if fault == "wrong_tuples" else masters, rhs=rhs)
    if fault in ("wrong_dimension", "missing_dimension"):
        replacement = '"D0"->6,' if fault == "wrong_dimension" else ""
        path.write_text(path.read_text().replace('"d0"->4,', replacement))
    if fault == "bad_shift":
        path.write_text(path.read_text().rstrip()[:-2] +
                        ',"shifted_by_d0"-><|"4"->{CanonInt["fam",{1,1}]->N[7/11,20]}|>|>')
    if fault in ("bad_rhs", "bad_shift"):
        with pytest.raises(ValueError):
            a._inspect_values_wl_metadata(path)
    else:
        meta = a._inspect_values_wl_metadata(path)
        assert meta["embedded_d0"] == {"missing_dimension": None, "wrong_dimension": 6}.get(fault, 4)
    if fault is None:
        _register(tmp_path, bubble, path, masters, nid)
    else:
        with pytest.raises(ValueError):
            _register(tmp_path, bubble, path, masters, nid)
        # Give the tampered bytes valid digests so lookup/preflight must inspect the payload.
        completion, index_path = path.with_name("completion.json"), tmp_path / a.MI_INDEX_RELPATH
        doc, index = read_json(completion), read_json(index_path)
        _refresh_digest(path, doc, index["by_numeric_identity"][nid])
        atomic_json(completion, doc)
        atomic_json(index_path, index)
    hit, _, _ = a.lookup_completed_family_fast(tmp_path, numeric_identity=nid, expected_d0=4,
                       expected_ordered_masters=masters, min_precision_goal=80, min_max_laurent_pow=0)
    assert hit is (fault is None)
    inputs = [_assembly_input(path, bubble, masters, nid)]
    if fault is None:
        assert _assemble(tmp_path, monkeypatch, inputs)["passed"]
    else:
        with pytest.raises(a.NumericIdentityMismatchError):
            _assemble(tmp_path, monkeypatch, inputs)


@pytest.mark.parametrize("fault", [None, "wrong_tuples", "missing_identity", "low_precision", "missing_dimension"])
def test_round2_p13_payload_at_registration_lookup_and_preflight(tmp_path, bubble, monkeypatch, fault):
    _assert_payload_guards(tmp_path, bubble, monkeypatch, fault=fault, rhs="1.25`20" if fault == "low_precision" else "1/3")


@pytest.mark.parametrize(("rhs", "fault"), [
    ("N[1/3, 20]", "bad_rhs"), ("N[1/3]", "bad_rhs"), ("1/0", "bad_rhs"), ("0/0", "bad_rhs"),
    ("1/3", "bad_shift"), ("SeriesData[eps,0,{1},0,1,2]", "bad_rhs"),
    ("0``1", "low_precision"), ("0``80.", None),
    ("Rational[1, 0]", "bad_rhs"), ("1.25", "bad_rhs"), ("1/3", "wrong_dimension"),
    ("1/3", None), ("1.25`80", None), ("Complex[Rational[1,3],-2]", None),
    ("SeriesData[Global`eps,0,{1/3,I,-3.4`80*^-15},-1,2,1]", None),
    ("-6.6407`40.77*^-115", None), ("-6.6407`10*^-30", "low_precision"),
])
def test_round3_p13_restricted_laurent_payload(tmp_path, bubble, monkeypatch, rhs, fault):
    _assert_payload_guards(tmp_path, bubble, monkeypatch, rhs=rhs, fault=fault)
    loader = _wl("two_loop_engine/series_assemble_generic.wls").split("loadMIValueFile[", 1)[1]
    assert loader.index("If[TrueQ[x==0],Accuracy[x],Max[Precision[x],Accuracy[x]]]<minPrecGoal-10^-6") < loader.index("SetPrecision[rhs,wp]")


def test_round2_p10_worker_attestation_is_attempt_bound(tmp_path):
    import os

    ev = tmp_path / "cpp_evidence"
    ev.mkdir()
    atomic_json(ev / "cpp_42.json", {"backend": "CPP", "link_is_object": True, "process_id": 42, "attempt_nonce": "test", "timestamp": 1001, "job_id": "first", "attempt_id": "attempt1"})
    worker = tmp_path / "cache1/worker.log.out"
    worker.parent.mkdir()
    worker.write_text("HEP_CPP_LINK_CONFIRMED pid=42 job_id=first attempt_id=attempt1 attempt_nonce=test ts=1001\n")
    job = tmp_path / "jobs/first"
    job.mkdir(parents=True)
    stdout = job / "stdout.log"
    stdout.write_text("AMFlow worker finished\n")
    spec_path = job / "spec.json"
    atomic_json(spec_path, {"job_id": "first", "env": {"HEP_ATTEMPT_ID": "attempt1"}})
    os.utime(spec_path, (1000, 1000))
    os.utime(worker, (1001, 1001))

    def verified(job_id):
        return a.verify_strict_cpp_desolver_evidence(tmp_path, job_stdout_path=stdout, job_id=job_id)["verified"]

    assert verified("first")
    att = read_json(ev / "verified_log_attestation.json")
    assert att["job_stdout_sha256"] == tlp.sha256_file(stdout) and att["job_id"] == "first"
    worker.unlink()
    assert verified("first")
    assert not verified("second")
    stdout.write_text("unconfirmed new attempt\n")
    assert not verified("first")
    worker.write_text("HEP_CPP_LINK_CONFIRMED pid=42 job_id=first attempt_id=attempt1 attempt_nonce=test ts=1001\n")
    os.utime(worker, (999, 999))
    assert not verified("first")

    # Current output with a recycled PID cannot authenticate an older worker.
    stdout.write_text("HEP_CPP_LINK_CONFIRMED pid=42 job_id=first attempt_id=attempt1 attempt_nonce=test ts=1001\n")
    evidence = ev / "cpp_42.json"
    os.utime(evidence, (999, 999))
    assert not verified("first")
    doc = read_json(evidence)
    atomic_json(evidence, {**doc, "timestamp": 999})
    assert not verified("first")
    atomic_json(evidence, doc)
    stdout.write_text("HEP_CPP_LINK_CONFIRMED pid=42\n")
    assert not verified("first")


def test_round2_p11_precision_through_tarasov_contraction():
    wl = _wl("two_loop_engine/tarasov_dshift_generic.wls")
    clean = wl.split("cleanSeriesToWP[sd_", 1)[1].split("entryNonZeroQ[", 1)[0]
    assert "exactZeroQ[c_]:=TrueQ[c===0]||(ExactNumberQ[c]&&TrueQ[c==0])" in wl
    assert "ExactNumberQ[c]||Precision[c]>prec,SetPrecision[c,prec],True,c" in wl
    assert "cNum=capExactToWP[#,prec]&/@cs" in clean and "!TrueQ[z===0]" in clean
    assert "Precision[" not in clean and "Chop[" not in clean
    assert "If[TrueQ[leadC==0]||!TrueQ[Precision[leadC]>=2],Continue[]]" in wl
    strict = wl.split("strictNormalSeries[sdRaw_", 1)[1].split("loadBase", 1)[0]
    assert "If[TrueQ[rawC==0],Accuracy[rawC],Max[Precision[rawC],Accuracy[rawC]]]>=outPrecGoal-10^-6" in strict


def test_round2_p12_normal_zero_tail_certification():
    wl = _wl("two_loop_engine/series_assemble_generic.wls")
    cutoff = wl.split("rhsHasSD=!FreeQ[rhs,_SeriesData]", 1)[1].split("certAssoc[lhs]=isCert", 1)[0]
    assert "rhsHasSD,effPow=If[declaredMaxPow=!=Null,Min[declaredMaxPow,rhsActualPow],rhsActualPow];isCert=True" in cutoff
    assert "AssociationQ[raw]&&declaredMaxPow=!=Null,effPow=declaredMaxPow;isCert=True" in cutoff
    assert "rhs+=SeriesData[Global`eps,0,{},effPow+1,effPow+1,1]" in cutoff
    assert "True,effPow=If[rhsActualPow===Infinity,bridgeOrd,rhsActualPow];isCert=False" in cutoff
    assert "Series[SetPrecision[rhs,wp]*t1Factor,{Global`eps,0,effPow}]" in cutoff


def test_round2_p17_colour_powers_have_independent_contractions():
    from sympy import I, Matrix, Rational, diag, sqrt

    wl = _wl("process_compiler/ws1_common.wl")
    rules = wl.split('ws1IsHead[z,"SUNF"]&&Length[z]==4):>', 1)[1].split("applyCol[e_]", 1)[0]
    assert "Total[Table[Global`SUNF[z[[1]],z[[2]],ee]*Global`SUNF[z[[3]],z[[4]],ee],{ee,1,8}]]" in rules
    assert 'ws1IsHead[z,"SUNT"]&&Length[z]>3' in rules and "Total[Table[Global`SUNT[" in rules
    assert "SUNT[First[args],args[[-2]],cMid]" in rules
    assert "Join[args[[2;;-3]],{cMid,Last[args]}]),{cMid,1,3}]]" in rules
    assert "SumOver[" not in rules
    copies = "Power[b_,n_Integer]]/;n>=2&&boundIndices[b]=!={}):>independentCopies[b,n]"
    assert wl.index(copies) < wl.index("intColSums=DeleteDuplicates")
    assert 'Times@@Table[b/.Map[(#->Unique["ws1Col"])&,indices],{n}]' in wl

    # Tr(T_a T_b) = delta_ab/2. The diagonal commutator has zero trace
    # against each of the six off-diagonal generators.
    t4 = Matrix([[0, 0, 1], [0, 0, 0], [1, 0, 0]]) / 2
    t5 = Matrix([[0, 0, -I], [0, 0, 0], [I, 0, 0]]) / 2
    comm = t4 * t5 - t5 * t4
    assert comm.is_diagonal()
    weights = [(-2 * I * (comm * t).trace())**2 for t in (diag(1, -1, 0)/2, diag(1, 1, -2)/(2*sqrt(3)))]
    assert sum(weights)**2 == 1
    assert sum(w**2 for w in weights) == Rational(5, 8)


@pytest.fixture
def stage6(tmp_path, monkeypatch, process_card):
    from test_two_loop_pipeline_ws3 import _synthetic_manifest_for

    orch = tlp.TwoLoopPipelineOrchestrator(tmp_path)
    monkeypatch.setattr(orch, "check_resources_or_raise", lambda label: None)
    monkeypatch.setattr(tlp, "build_two_loop_calculation_dossier", lambda *args, **kw: {})
    monkeypatch.setattr(tlp, "render_two_loop_calculation_report_markdown", lambda *args, **kw: {})
    def run(*, spec=process_card, orders=None, stage2=None, l1=None, l2=None, assembly=None,
            stage4=None, stage5=None, assembly_calls=None, **options):
        def assemble(*args, **kw):
            if assembly_calls is not None:
                assembly_calls.append(kw)
            values = (assembly or {}).get(kw["mu_r"], {})
            powers = range(-4, kw["output_max_pow"] + 1) if orders is None else orders
            return dict(passed=True, job_id=kw["job_id"], assembled_laurent_series=[
                {"eps_order": p, **values.get(p, {"re": "0", "im": "0"})} for p in powers])

        monkeypatch.setattr(tlp, "run_wolfram_series_assembly", assemble)
        audit = tmp_path / "runs/offline/stage_1_discover_and_born/ws3_l1_static_audit.json"
        audit.parent.mkdir(parents=True, exist_ok=True)
        atomic_json(audit, dict(schema_version=tlp.SCHEMA_WS3_STATIC_AUDIT, passed=True, spec_id=spec.spec_id,
                                spec_sha256=spec.spec_sha256()) if l1 is None else l1)
        atomic_json(audit.with_name("report.json"), {"passed": True})
        zeros = {p: {"re": "0", "im": "0"} for p in range(-2, 3)}
        upstream = dict(born_laurent={0: "1"}, qcd_1l_ren_laurent=zeros, ew_1l_ren_xi1_laurent=zeros,
                        ew_1l_ren_xi2_laurent=zeros, ct2_total_all_xi1_laurent={0: {"re": "0", "im": "0"}})
        upstream.update(stage2 or {})
        return orch.run_stage6_assemble_and_verify(
            spec, {**_synthetic_manifest_for(spec), **(l2 or {})}, upstream, tmp_path / "ir",
            stage4 or {"passed": True, "families": {}}, stage5 or {"passed": True}, tmp_path / "s6", run_id="offline",
            mu2_GeV="2", **options)

    return orch, run


def test_round2_p14_explicit_poles_and_cutoff(stage6, process_card):
    _, run = stage6
    with pytest.raises(ValueError, match="missing explicit Laurent orders"):
        run(orders=[0])
    with pytest.raises(ValueError):
        tlp._laurent_from_mapping(SimpleNamespace(number=complex, mp=SimpleNamespace(dps=80)), {-4: {}})
    policy = process_card.precision_policy.model_dump()
    spec = process_card.with_overrides(precision_policy={**policy, "eps_order_max": -1})
    result = run(spec=spec, stage2={"ct2_total_all_xi1_laurent": {0: {"re": "7", "im": "0"}}})
    assert result["passed"]
    assert set(map(int, result["mixed_2l_ren_xi1"])) == {-4, -3, -2, -1}
    l3 = result["l3_consistency"]
    assert l3["finite_remainder_eps0"] is None
    assert set(map(int, l3["ir_subtraction_by_order"])) == {-4, -3, -2, -1}


def test_round2_p15_stage6_gauge_policy_and_xi2_only_drop(stage6, process_card):
    _, run = stage6
    standard = run()
    assert standard["passed"] and not standard["l3_consistency"]["gauge_invariance_xi1_xi2"]["evaluated"]
    policy = {**process_card.precision_policy.model_dump(), "require_two_loop_gauge_check": True}
    assert not run(spec=process_card.with_overrides(precision_policy=policy))["l3_consistency"]["passed"]
    xi2 = {p: {"re": "0", "im": "0"} for p in range(-4, 1)}
    discrepancy = run(stage2={"mixed_2l_ren_xi2_laurent": {**xi2, 0: {"re": "1", "im": "0"}}})
    assert not discrepancy["l3_consistency"]["gauge_invariance_xi1_xi2"]["passed"]
    assert not discrepancy["passed"]
    control = run(stage2={"mixed_2l_ren_xi2_laurent": xi2, "ct2_total_all_xi2_laurent": xi2,
                      "dropped_block_xi2_laurent": {0: {"re": "1", "im": "0"}}}, run_negative_controls=True)
    nc = control["negative_controls"]["controls"]["NC-3C_drop_1pr_or_double_box_group"]
    assert nc["triggered_red_light"] and float(nc["gauge_max_abs_diff"]) > 0
    assert float(nc["finite_eps0_abs_shift"]) == float(nc["max_abs_pole_residual"]) == 0


def test_round2_p16_stage6_evidence_and_stale_retry(stage6, tmp_path, process_card):
    _, run = stage6
    for invalid in ({"passed": True, "spec_id": process_card.spec_id, "spec_sha256": process_card.spec_sha256()},
                    {"passed": True, "schema_version": tlp.SCHEMA_WS3_STATIC_AUDIT}):
        result = run(l1=invalid)
        assert not result["passed"] and not result["l3_consistency"]["stage6_l1_passed"]
    result = run(l2={"spec_sha256": "foreign"})
    assert not result["passed"] and not result["l3_consistency"]["stage6_l2_passed"]
    path = tmp_path / "s6/ws3_l3_self_consistency.json"
    assert run()["passed"] and read_json(path)["stage6_overall_passed"]
    with pytest.raises(RuntimeError, match="upstream stage2"):
        run(stage2={"passed": False})
    assert not path.exists()


def test_round2_p16_gate5_requires_overall_stage6_pass(tmp_path):
    l1, l2, l3 = [tmp_path / name for name in ("l1.json", "l2.json", "l3.json")]
    binding = dict(passed=True, spec_id="offline", spec_sha256="abc")
    atomic_json(l1, {**binding, "schema_version": tlp.SCHEMA_WS3_STATIC_AUDIT})
    atomic_json(l2, {**binding, "schema_version": "canonical_diagrams_manifest.v1", "closure_verification": {"passed": True}})
    atomic_json(l3, {**binding, "schema_version": tlp.SCHEMA_WS3_SELF_CONSISTENCY, "l3_self_consistency_passed": True,
                     "l1_sha256": tlp.sha256_file(l1), "l2_sha256": tlp.sha256_file(l2)})
    with pytest.raises(tlp.BlindGateLockedError, match="L3 gate"):
        tlp.run_gate5_blind_benchmark(l1_audit_path=l1, l2_closure_path=l2, l3_consistency_path=l3,
                                     computed_entries={"0": "1"}, published_reference_entries={"0": "1"},
                                     reference_citation="synthetic", expected_spec_id="offline", expected_spec_sha256="abc")



def test_round2_p09_negative_sheet_through_export_and_alternate_ordering(tmp_path, monkeypatch, stage6, process_card, bubble):
    from hep_agent.backends.abiss.backend import AbissBackend
    from hep_agent.integral_dedup import classify_integral_in_family, precompile_family_context

    spec = process_card.with_overrides(physics_scheme={**process_card.physics_scheme.model_dump(), "i0_prescription": "-i0"})
    raw = bubble.to_dict()
    raw.pop("i0_prescription", None)
    raw["propagators"][1]["mass"] = "mb"
    exported = AbissBackend(tmp_path).export_families_and_targets(
        spec, SimpleNamespace(raw_families_payload={"families": [raw]}, roundtrip_report={"total_canon_ints_checked": 1}),
        tmp_path / "export")
    reloaded = CanonicalFamilyBundle.from_files(exported.canonical_families_path, exported.canonical_targets_path)
    minus, = reloaded.families
    assert minus.i0_prescription == "-i0"
    basis = [(1, 1)]
    plus = replace(minus, i0_prescription="+i0", masters_by_d0={4: tuple(basis)})
    nid = a.compute_family_numeric_identity(plus, d0=4, ordered_masters=basis)
    values = tmp_path / "plus/amflow2_values.wl"
    _pack(values, "fam", nid, basis, precision=200, depth=12)
    _register(tmp_path, plus, values, basis, nid, precision=200, depth=12)
    orch, run = stage6
    ctx = precompile_family_context(plus)
    pool = read_json(tmp_path / a.MI_INDEX_RELPATH)["by_canonical_mi"]
    mi = classify_integral_in_family(ctx, basis[0], d0=4, enable_crossing=False)
    assert tlp._lookup_mi_pool_hit(pool, ctx, mi, root=tmp_path, d0=4, min_max_laurent_pow=4, min_precision_goal=80)

    alt = SimpleNamespace(scalar_interferences=SimpleNamespace(interferences_dir=tmp_path / "alt"),
                          families_and_targets=SimpleNamespace(bundle=CanonicalFamilyBundle((plus,))))
    monkeypatch.setattr(tlp, "UniversalProcessCompiler", lambda *args, **kw: SimpleNamespace(compile=lambda *a, **k: alt))
    def reduce(bundle, *args, **kw):
        assert bundle.families[0].i0_prescription == kw["i0_prescription"] == "-i0"
        return {"passed": True, "families": {"fam": {"kira_topology": "fam", "kira_rules_path": str(tmp_path / "rules"),
                                                      "active_masters": [[1, 1]]}}}
    monkeypatch.setattr(orch, "run_stage4_sharded_kira_reduction", reduce)
    with pytest.raises(tlp.SpinorOrderingMismatchError, match="not in existing MI pool"):
        run(spec=spec, stage2={"i0_prescription": "-i0"}, run_ordering_check=True)


def test_round2_p09_opposed_pole_slopes_precede_override():
    infer = _wl("two_loop_engine/amflow2_batch_and_transport.wls").split("inferPolePlusI0Sign[", 1)[1]
    guard = "If[Length[thrSlopes]>1||(thrMatches==={}&&thrSq==={}&&Length[tlSlopes]>1)||eqOpp,Return[$Failed,Module]]"
    assert infer.index("eqOpp=AnyTrue[") < infer.index(guard) < infer.index("explicitHits=Select[")


@pytest.mark.parametrize(("rhs", "values", "factor", "total"), [
    ("mw^2+mw2+mw_sq", {"mw": "3", "mw2": "7", "mw_sq": "11"}, "mw_sq1", 27),
    ("mw^2*mz^2+mw2", {"mw": "3", "mw2": "7", "mz": "5"}, "mw_sq*mz2", 232),
    ("mw^2*mz^2+mw2+mw_sq", {"mw": "3", "mw2": "7", "mw_sq": "11", "mz": "5"}, "mw_sq1*mz2", 243),
])
def test_round3_p03_independent_mass_aliases(tmp_path, bubble, rhs, values, factor, total):
    import re
    from sympy import sympify

    fam = replace(bubble, mass_values=values, scalar_product_rules={"p1^2": rhs},
                  propagators=(PropagatorDef("q1", "0"),), masters_by_d0={4: ((1,),)}, targets_by_d0={4: ((1,),)})
    stage = stage_kira_lowering_directory(tmp_path, fam, [(1,)], masters_override=[(1,)])
    flags = dict(flag[2:].split("=", 1) for flag in stage["set_flags"])
    assert int(flags[factor.split("*")[0]]) == 9 and int(flags["mw2"]) == 7
    if "mw_sq" in values:
        assert int(flags["mw_sq"]) == 11
    card = (tmp_path / "config/kinematics.yaml").read_text()
    invariants, rules = card.split("scalarproduct_rules:")
    declared = set(re.findall(r"- \[([A-Za-z][A-Za-z_0-9]*), 2\]", invariants))
    expression = rules.split("[[p1, p1], ", 1)[1].split("]", 1)[0]
    assert factor in expression and "*" not in invariants and "__msq__:" not in card
    expr = sympify(expression)
    assert {str(key) for key in expr.free_symbols} <= declared
    assert expr.subs({key: int(flags[str(key)]) for key in expr.free_symbols}) == total


def test_round3_p07_assembly_uses_snapshot_and_rejects_changed_source(tmp_path, monkeypatch):
    from hep_agent import series_assembler as sa

    source = tmp_path / "contribution.m"
    source.write_text("2")

    def submit(job, *, cwd, env, **kw):
        req = read_json(Path(env["HEP_SERIES_ASM_REQ"]))
        copy = Path(req["contributions_by_d0"]["4"][0])
        source.write_text("3")
        assert copy != source and copy.read_text() == "2"
        assert req["expected_input_sha256"][str(copy)] == hashlib.sha256(b"2").hexdigest()
        coeffs = cwd / "assembled_coeffs_dim4.wl"
        coeffs.write_text("2")
        atomic_json(Path(env["HEP_SERIES_ASM_REP"]), {"passed": True, "request_sha256": req["request_sha256"],
                    "outputs_sha256": {str(coeffs): tlp.sha256_file(coeffs)}})

    _runner(monkeypatch, sa, submit)
    monkeypatch.setattr(a.ResourceGuard, "wait_until_safe", lambda *args, **kwargs: FAKE_SNAP)
    report = sa.run_wolfram_series_assembly(tmp_path, families=[], contributions_by_d0={4: [source]},
                                             kinematics_and_couplings={}, active_d0s=(4,), cpu_ids=[0])
    assert report["passed"] is False and report["changed_inputs"] == [str(source)]
    wl = _wl("two_loop_engine/series_assemble_generic.wls")
    reader = wl.split("verifiedGet[path_String", 1)[1].split("minPrecGoal=", 1)[0]
    assert reader.index('FileHash[path,"SHA256","HexString"]') < reader.index('failOut[') < reader.index('readParameterFile[')
    assert "verifiedGet[cf,kcEscapes]" in wl


def test_round3_p01_lookup_migrates_only_legacy_rows(tmp_path, bubble):
    modern = replace(bubble, family_id="modern", mass_values={"m": "5"})
    modern_id = a.compute_family_numeric_identity(modern)
    path = tmp_path / "modern/amflow2_values.wl"
    _pack(path, "modern", modern_id, modern.active_masters(4))
    _register(tmp_path, modern, path, modern.active_masters(4), modern_id)
    index = tmp_path / a.MI_INDEX_RELPATH
    original = read_json(index)
    available = replace(bubble, scaling_by_d0={4: ("5",)})
    offline = replace(available, family_id="offline", mass_values={"m": "3"})
    entries = dict(_legacy_record(tmp_path, fam) for fam in (available, offline))
    old, parked = entries
    entries[parked]["kinematic_point_group"] = offline.kinematic_point_group
    new = a.compute_family_numeric_identity(available)
    assert old != new
    mixed = read_json(index)
    mixed.update(index_format_version=2, pending_legacy_by_numeric_identity={})
    mixed["by_numeric_identity"].update(entries)
    stale = "deadbeef::MIC_legacy"
    mixed["by_canonical_mi"][stale] = {**entries[old], "numeric_identity": old}
    atomic_json(index, mixed)
    (tmp_path / "offline").rename(tmp_path / "unmounted")
    # A modern row whose files are also unmounted must survive untouched.
    path.parent.rename(tmp_path / "modern_unmounted")

    def lookup(fam):
        return a.lookup_completed_family_fast(tmp_path, numeric_identity=a.compute_family_numeric_identity(fam),
                    expected_d0=4, expected_ordered_masters=fam.active_masters(4), min_precision_goal=80,
                    min_max_laurent_pow=0)[0]

    assert lookup(available)
    migrated = read_json(index)
    assert set(migrated["by_numeric_identity"]) == {modern_id, new}
    assert set(migrated["pending_legacy_by_numeric_identity"]) == {parked}
    assert stale not in migrated["by_canonical_mi"]
    assert migrated["by_numeric_identity"][modern_id] == original["by_numeric_identity"][modern_id]
    for key, row in original["by_canonical_mi"].items():
        assert migrated["by_canonical_mi"][key] == row
    (tmp_path / "unmounted").rename(tmp_path / "offline")
    assert lookup(offline) and not read_json(index)["pending_legacy_by_numeric_identity"]


def test_round3_p05_cancel_per_master_before_cms_specialization(tmp_path):
    target, masters, rules = (tmp_path / name for name in ("target", "masters", "rules.m"))
    target.write_text("fam[2,1]\n")
    masters.write_text("fam[1,1]\n")
    for rhs, closed in [
        ("fam[1,1]/(1+imunit^2)+imunit^2*fam[1,1]/(1+imunit^2)", True),
        ("fam[1,1]/(1-I*imunit)", False), ("fam[1,1]/(1+I*imunit)", False),
    ]:
        rules.write_text("{fam[2,1]->" + rhs + "}")
        assert check_exported_rule_closure(target, rules, masters)["closed"] is closed

    tar = _wl("two_loop_engine/tarasov_dshift_generic.wls")
    assert 'If[kiraRules,Symbol["TarasovSym`imunit"],I]' in tar and 'loadIsolatedWL[kiraRulesPath,True]' in tar
    order = ["ck=Coefficient[expr,ik,1]", "row[[kiraPos[ik]]]=ck", "reduced=Cancel[Together[c]]",
             "den=Denominator[reduced]", "AnyTrue[{I,-I}", 'failOut["GenuineCMSimunitpole',
             "value=reduced/.TarasovSym`imunit->I"]
    offsets = [tar.index(fragment, tar.index("extractSparseRow[expr_")) for fragment in order]
    assert offsets == sorted(offsets)

    asm = _wl("two_loop_engine/series_assemble_generic.wls")
    assert '"imunit"):>Global`imunit' in asm and "cancelAndSpecializeImunit[e2/." in asm
    assert "coeffs=Coefficient[expr,#,1]&/@ints" in asm and "(specializeCmsCoefficient/@coeffs).ints" in asm
    assert "cancelCmsCoefficient[coefficient_]:=Cancel[Together[coefficient]]" in asm
    order = ["reduced=cancelCmsCoefficient[c]", "den=Denominator[reduced]", "AnyTrue[{I,-I}",
             'failOut["GenuineCMSimunitpole', "result=reduced/.Global`imunit->I"]
    offsets = [asm.index(fragment, asm.index("specializeCmsCoefficient[c_]")) for fragment in order]
    assert offsets == sorted(offsets)


def test_round3_p06_durable_shared_family_replay(tmp_path, bubble, monkeypatch):
    orch = tlp.TwoLoopPipelineOrchestrator(tmp_path)
    monkeypatch.setattr(orch, "check_resources_or_raise", lambda label: None)
    launches = []

    def kira(job, *, cwd, argv, **kwargs):
        spec_path = tmp_path / "jobs" / job / "spec.json"
        if spec_path.is_file():
            return  # Match JobRunner's durable reconnect semantics.
        out = cwd / "results/fam"
        assert not (out / "kira_target.m").exists()
        coefficient, = [arg.split("=")[1] for arg in argv if arg.startswith("-sm2=")]
        launches.append((job, coefficient))
        spec_path.parent.mkdir(parents=True)
        atomic_json(spec_path, {"argv": argv})
        out.mkdir(parents=True, exist_ok=True)
        (out / "masters").write_text("fam[1,1]\n")
        (out / "kira_target.m").write_text("{fam[2,1]->" + coefficient + "*fam[1,1]}")

    _runner(monkeypatch, tlp, kira)

    def run(m):
        fam = replace(bubble, mass_values={"m": str(m)})
        result = orch.run_stage4_sharded_kira_reduction(CanonicalFamilyBundle((fam,)), {}, "shared", threads=1)
        assert result["passed"]
        row = result["families"]["fam"]
        path = Path(row["kira_rules_path"])
        receipt = read_json(tmp_path / "jobs" / row["job_id"] / "stage4_kira_receipt.json")
        assert receipt["kira_rules_sha256"] == tlp.sha256_file(path)
        assert receipt["masters_sha256"] == tlp.sha256_file(path.with_name("masters"))
        assert path.read_text() == "{fam[2,1]->" + str(m*m) + "*fam[1,1]}"
        (path.parents[2] / "completion.json").unlink()
        return row["job_id"]

    first = run(2)
    assert run(2) == first
    foreign = run(3)
    repaired = run(2)
    assert repaired == first and repaired != foreign
    assert launches == [(first, "4"), (foreign, "9")]


def test_round3_p07_one_loop_gauge_reconnect(tmp_path, monkeypatch):
    from hep_agent.backends.abiss.backend import AbissBackend, verify_1loop_regression_replay

    backend = AbissBackend(tmp_path)
    process_card = tlp.load_process_spec(tlp.REPO_ROOT / "fixtures/process_compiler/specs/ee_zh.json")
    tool = tmp_path / "synthetic.m"
    tool.write_text("(* test tool *)")
    monkeypatch.setattr(backend, "_resolve_abiss_m", lambda: tool)
    monkeypatch.setattr(backend, "_resolve_amflow_tools", lambda: {"amflow_m": str(tool)})
    launched = []

    def launch(*, job_id, work_dir, env_extra, **kwargs):
        req = read_json(Path(env_extra["HEP_WS1_REG1L_REQ"]))
        digest = req.pop("request_sha256")
        assert digest == hashlib.sha256(json.dumps(req, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        assert work_dir == tmp_path / "out" / f"scoped_{digest[:16]}"
        job_spec = tmp_path / "jobs" / job_id / "spec.json"
        if not job_spec.exists():
            launched.append(job_id)
            job_spec.parent.mkdir(parents=True)
            atomic_json(job_spec, {})
            atomic_json(Path(env_extra["HEP_WS1_REG1L_REP"]), dict(passed=True, request_sha256=digest,
                        spec_id=req["spec"]["spec_id"], spec_sha256=req["spec_sha256"],
                        xi=req["spec"]["physics_scheme"]["quantum_gauge_xi"]))
        return {"state": "SUCCEEDED", "job_id": job_id}

    monkeypatch.setattr(backend, "_run_wolfram_job", launch)
    reports = []
    for xi in ("1", "2", "1"):
        spec = process_card.with_overrides(physics_scheme={**process_card.physics_scheme.model_dump(), "quantum_gauge_xi": xi})
        path = tmp_path / "manifest.json"
        manifest = {"spec_id": spec.spec_id, "spec_sha256": spec.spec_sha256(), "quantum_gauge_xi": xi}
        atomic_json(path, manifest)
        (tmp_path / "discovery_stage.m").write_text("{}")
        discovery = SimpleNamespace(manifest=manifest, manifest_path=path, manifest_sha256=tlp.sha256_file(path),
                                    backend_stage_dir=tmp_path)
        rep = backend.run_1loop_uv_and_gauge_regression(spec, discovery, tmp_path / "out")
        assert rep["xi"] == xi and rep == read_json(tmp_path / "out/regress_1l_report.json")
        reports.append(rep)
    assert reports[0] == reports[2] and reports[0]["request_sha256"] != reports[1]["request_sha256"]
    assert launched == [reports[0]["job_id"], reports[1]["job_id"]]
    request = read_json(tmp_path / "out/regress_1l_request.json")
    assert verify_1loop_regression_replay(backend, tmp_path, spec, request, reports[-1], path)
    tool.write_text("(* changed dependency *)")
    assert not verify_1loop_regression_replay(backend, tmp_path, spec, request, reports[-1], path)


@pytest.mark.parametrize("attested", [None, "+i0"])
def test_round3_p09_negative_sheet_requires_attestation(stage6, process_card, attested):
    _, run = stage6
    spec = process_card.with_overrides(physics_scheme={**process_card.physics_scheme.model_dump(), "i0_prescription": "-i0"})
    with pytest.raises(ValueError, match="i0_prescription"):
        run(spec=spec, stage2={} if attested is None else {"i0_prescription": attested})
    assert run(spec=spec, stage2={"i0_prescription": "-i0"})["passed"]

    ws1 = _wl("process_compiler/ws1_1loop_regression.wls")
    ext = _wl("two_loop_pipeline/ws3_1loop_extended_and_ct.wls")
    worker = _wl("two_loop_pipeline/ws3_solve_one_1l_family.wls")
    for script, original in [(ws1, "{1,legSyms,propsShort,Sort[repShort],Sort[numShort],amfGoal}"),
                             (ext, "{1,d0,legSyms,propsShort,Sort[repShort],Sort[numShort],amfGoal,epsOrdAMF}")]:
        assert 'prescSign=If[i0PrescStr==="-i0",-1,1]' in script
        assert ('famKeyInput=' + original + ';If[i0PrescStr==="-i0",AppendTo[famKeyInput,"-i0"]];'
                'famKey=Hash[famKeyInput,"SHA256","HexString"]') in script
        assert '"i0_prescription"->i0PrescStr' in script
    assert 'AMFlowInfo["Prescription"]={prescSign}' in ws1
    assert '"prescription_sign"->prescSign' in ext and 'AMFlowInfo["Prescription"]={Round[Lookup[ns,"prescription_sign",1]]}' in ext
    assert 'AMFlowInfo["Prescription"]={Round[Lookup[fSpec,"prescription_sign",1]]}' in worker


def test_round3_p10_recycled_pid_and_tagged_multiworker(tmp_path):
    import os

    job, ev = tmp_path / "jobs/second", tmp_path / "cpp_evidence"
    job.mkdir(parents=True)
    ev.mkdir()
    spec = job / "spec.json"
    atomic_json(spec, {"job_id": "second", "env": {"HEP_PARENT_JOB_ID": "second", "HEP_ATTEMPT_ID": "two"}})
    os.utime(spec, (100, 100))
    log = job / "stdout.log"

    def evidence(pid, stamp, owner, attempt):
        path = ev / f"cpp_{pid}.json"
        atomic_json(path, dict(backend="CPP", link_is_object=True, process_id=pid, timestamp=stamp,
                               job_id=owner, attempt_id=attempt, attempt_nonce="test"))
        os.utime(path, (stamp, stamp))

    def verify():
        return a.verify_strict_cpp_desolver_evidence(tmp_path, job_stdout_path=log)

    evidence(11, 1, "first", "one")
    log.write_text("HEP_CPP_LINK_CONFIRMED pid=11\n")
    assert not verify()["verified"]
    evidence(11, 101, "second", "two")
    evidence(22, 102, "second", "two")
    assert not verify()["verified"]
    marker = "HEP_CPP_LINK_CONFIRMED pid={} job_id=second attempt_id=two attempt_nonce=test ts=102\n"
    log.write_text(marker.format(11))
    assert not verify()["verified"]
    log.write_text(marker.format(11) + marker.format(22))
    report = verify()
    assert report["verified"] and report["link_count"] == 2
    for bad_marker in ("attempt_nonce=stale ts=102", "attempt_nonce=test ts=99", "attempt_nonce=test ts=4000"):
        log.write_text(marker.format(11) + marker.format(22).replace("attempt_nonce=test ts=102", bad_marker))
        assert not verify()["verified"]


@pytest.mark.parametrize("literal_precision, report_goal, passed", [(70, 65, True), (64, 65, False), (70, 64, False)])
def test_round3_p11_output_goal_and_surviving_digits(tmp_path, bubble, monkeypatch, literal_precision, report_goal, passed):
    from hep_agent import dim_shift as ds

    base = tmp_path / "base.wl"
    basis = bubble.active_masters(4)
    _pack(base, "fam", a.compute_family_numeric_identity(bubble), basis, precision=80, rhs="1.25`80")
    probe = SimpleNamespace(independent_masters=basis, card_masters=basis, target_d0s=(6,),
                            base_d0=4, max_k_shift=1, kira_topology="fam", matrices_cache_wl_path=str(base),
                            kira_rules_path=str(base), u_terms_path=str(base), working_precision=360,
                            target_precision_goal=65)

    def write(job, *, cwd, env, **kwargs):
        req = read_json(Path(env["HEP_DSHIFT_REQUEST"]))
        assert req["output_precision_goal"] == 65
        assert a._inspect_values_wl_metadata(Path(req["base_values_wl_path"]))["min_inexact_precision"] == 80
        shifted = cwd / "shifted_values_d6.wl"
        _pack(shifted, "fam", req["numeric_identity_by_d0"]["6"], basis, precision=70, rhs=f"1.25`{literal_precision}")
        shifted.write_text(shifted.read_text().replace('"d0"->4', '"d0"->6'))
        sha = tlp.sha256_file(shifted)
        atomic_json(Path(env["HEP_DSHIFT_REPORT_PATH"]), dict(passed=True, request_sha256=req["request_sha256"],
                    shifted_files_by_d0={"6": str(shifted)}, shifted_files_sha256_by_d0={"6": sha},
                    output_precision_goal=report_goal, exported_precision_goal_by_d0={"6": 70}, outputs_sha256={str(shifted): sha}))

    _runner(monkeypatch, ds, write)
    report = ds.apply_tarasov_dimension_shift(tmp_path, bubble, probe, base, cpu_ids=[0])
    assert report["passed"] is passed
    if not passed:
        assert "precision" in report["error"]
        return
    shifted = Path(report["shifted_files_by_d0"]["6"])
    assert tlp._shifted_pack_precision(shifted, report, 6, 65) == 70
    shifted.write_text(shifted.read_text().replace("1.25`70", "1.25`10"))
    with pytest.raises(ValueError, match="precision"):
        tlp._shifted_pack_precision(shifted, report, 6, 65)
    wl = _wl("two_loop_engine/tarasov_dshift_generic.wls")
    assert 'outPrecGoal=Lookup[req,"output_precision_goal",basePrecGoal]' in wl
    assert 'If[TrueQ[rawC==0],Accuracy[rawC],Max[Precision[rawC],Accuracy[rawC]]]>=outPrecGoal-10^-6' in wl
    assert 'Min[basePrecGoal,Max[outPrecGoal,Floor[minSurvPrec]]]' in wl
    assert 'exportedPrecisionByD0[ToString[td]]=exportPrecision[expBundle["rules"],td]' in wl
    assert '"precision_goal"->exportedPrecisionByD0[ToString[td]]' in wl
    assert 'report["exported_precision_goal_by_d0"]=exportedPrecisionByD0' in wl


@pytest.mark.parametrize("channel", ["zh", "bbbar"])
def test_round3_p14_secondary_pole_hidden_by_finite_measure_shift(stage6, channel):
    from test_two_loop_pipeline_ws3 import _synthetic_manifest_for, _synthesize_consistent_2l_amplitudes

    _, run = stage6
    card = tlp.REPO_ROOT / "fixtures/two_loop_pipeline/specs" / f"ee_{channel}_2loop_spec.json"
    spec = tlp.load_process_spec(card)
    manifest = _synthetic_manifest_for(spec)
    born, qcd, ew, primary, secondary, _ = _synthesize_consistent_2l_amplitudes(manifest, spec, mu2_GeV="2")
    ir, _, _ = tlp.build_ir_operator_from_manifest(manifest, spec, dps=140)
    c = ir.mp

    def pair(z):
        return {"re": c.nstr(z.real, 100), "im": c.nstr(z.imag, 100)}

    def raw_series(series, loops):
        # Stage 6 consumes retained measure and unit vertices. The oracle is divided FNPY.
        orders = sorted(series)
        normalized = ir.series(orders[0], [(series[p]["re"], series[p]["im"]) for p in orders])
        retained = ir.normalize(normalized, loops, orders[-1], source_units="expansion_coefficients",
                                source_measure="divided", target_measure="retained")
        return {p: pair(retained.at(p) / (16*c.pi**2)**loops) for p in orders}

    raw_secondary = raw_series(secondary, 2)
    assemblies = {str(spec.physics_scheme.renormalization_scale_GeV): raw_series(primary, 2), "2": raw_secondary}
    inputs = {"born_laurent": born, "qcd_1l_ren_laurent": raw_series(qcd, 1),
              "ew_1l_ren_xi1_laurent": raw_series(ew, 1), "ew_1l_ren_xi2_laurent": raw_series(ew, 1)}
    assert run(spec=spec, stage2=inputs, assembly=assemblies)["passed"]
    # An extra raw 1/eps shifts the normalized finite part by -2 log(S_eps).
    # Compensate that shift so the finite RG comparison alone still passes.
    for power, delta in [(-1, c.one), (0, 2 * ir.log_s_eps)]:
        value = raw_secondary[power]
        raw_secondary[power] = pair(c.mpc(value["re"], value["im"]) + delta)
    result = run(spec=spec, stage2=inputs, assembly=assemblies)
    l3 = read_json(Path(result["l3_consistency_path"]))
    mu = l3["scale_invariance_mu_r"]
    assert l3["four_order_pole_check"]["passed"] and float(mu["abs_diff"]) < 1e-30
    assert float(mu["mu2_pole_residual_abs_by_order"]["eps_-1"]) > 1
    assert not mu["mu2_poles_passed"] and not mu["passed"]
    assert not l3["stage6_overall_passed"] and not result["passed"]


def test_round3_p15_primary_xi2_uses_its_counterterm_and_compares_to_xi1(stage6, process_card):
    _, run = stage6
    spec = process_card.with_overrides(physics_scheme={**process_card.physics_scheme.model_dump(), "quantum_gauge_xi": "2"})
    inputs = {"ct2_total_all_xi1_laurent": {0: "1"}, "ct2_total_all_xi2_laurent": {0: "-2"},
              "mixed_2l_ren_xi1_laurent": {p: str(int(p == 0)) for p in range(-4, 1)}}
    finite_three = {0: {"re": "3", "im": "0"}}
    assemblies = {str(spec.physics_scheme.renormalization_scale_GeV): finite_three, "2": finite_three}
    result = run(spec=spec, stage2=inputs, assembly=assemblies)
    assert result["passed"] and result["primary_xi_tag"] == "xi2"
    assert float(result["mixed_2l_ren_xi1"][0]["re"]) == 1  # Public primary slot, in unit-vertex units.
    import math
    normalized = result["l3_consistency"]["finite_remainder_eps0"]
    assert float(normalized["re"]) == pytest.approx((16 * math.pi**2)**2) and float(normalized["im"]) == 0
    assert result["l3_consistency"]["gauge_invariance_xi1_xi2"]["passed"]
    inputs["mixed_2l_ren_xi1_laurent"][0] = "4"
    red = run(spec=spec, stage2=inputs, assembly=assemblies)
    assert not red["passed"] and not red["l3_consistency"]["gauge_invariance_xi1_xi2"]["passed"]


@pytest.mark.parametrize("fault", [
    "stage2_as_l2", "L1:spec_id", "L1:spec_sha256", "L2:spec_id", "L2:spec_sha256",
    "L3:spec_id", "L3:spec_sha256", "l1_sha256", "l2_sha256",
])
def test_round3_p16_gate5_validates_kind_identity_and_composed_hashes(tmp_path, stage6, process_card, fault):
    from test_two_loop_pipeline_ws3 import _synthetic_manifest_for

    _, run = stage6
    l1 = tmp_path / "runs/offline/stage_1_discover_and_born/ws3_l1_static_audit.json"
    l2 = l1.parent / "ws1_ir/canonical_diagrams_manifest.json"
    l2.parent.mkdir(parents=True)
    atomic_json(l2, _synthetic_manifest_for(process_card))
    result = run()
    assert result["passed"]
    l3 = Path(result["l3_consistency_path"])
    composed = read_json(l3)
    assert (composed["l1_sha256"], composed["l2_sha256"]) == (tlp.sha256_file(l1), tlp.sha256_file(l2))

    def gate():
        return tlp.run_gate5_blind_benchmark(l1_audit_path=l1, l2_closure_path=l2, l3_consistency_path=l3,
                    computed_entries={"x": "1"}, published_reference_entries={"x": "1"}, reference_citation="synthetic")

    assert gate()["passed"]
    if fault == "stage2_as_l2":
        atomic_json(l2, dict(schema_version=1, stage="one_loop_and_ward_uv", passed=True, artifacts={},
                             spec_id=process_card.spec_id, spec_sha256=process_card.spec_sha256()))
        reason = "L2 gate"
    elif ":" in fault:
        label, field = fault.split(":")
        path = {"L1": l1, "L2": l2, "L3": l3}[label]
        doc = read_json(path)
        del doc[field]
        atomic_json(path, doc)
        reason = field
    else:
        path = l1 if fault == "l1_sha256" else l2
        # Same passing evidence, different bytes from the artifact Stage 6 actually checked.
        path.write_bytes(path.read_bytes() + b"\n")
        reason = "digest"
    with pytest.raises(tlp.BlindGateLockedError, match=reason):
        gate()


# Round 4. All job outputs are local fixtures; no solver licenses are required.
@pytest.mark.parametrize("goal", [70, 105])
def test_round4_wg1_raw_prec_cold_parse_and_pool_lookup(tmp_path, bubble, goal):
    masters = [(i, 1) for i in range(1, 41)]
    nid = a.compute_family_numeric_identity(bubble, ordered_masters=masters)

    def rules(precision):
        coefficient = "1." + "1234567890" * 17 + "123" + "`" + precision
        rhs = "SeriesData[eps,0,{" + ",".join([coefficient] * 32) + "},-2,30,1]"
        return "{" + ",".join(f'CanonInt["fam",{{{i},1}}]->{rhs}' for i, _ in masters) + "}"

    path = tmp_path / "amflow2_values.wl"
    path.write_text(f'<|"family_id"->"fam","numeric_identity"->"{nid}","d0"->4,'
                    f'"precision_goal"->{goal},"max_laurent_pow"->29,'
                    f'"canonical_rules"->{rules("157.6")},"amflow_raw_rules"->{rules("68.15")}|>')
    assert 465_000 <= path.stat().st_size <= 480_000
    a._VALIDATED_WL_META_BY_SHA.pop(tlp.sha256_file(path), None)
    start = time.perf_counter_ns()
    metadata = a._inspect_values_wl_metadata(path)
    elapsed_ms = (time.perf_counter_ns() - start) / 1e6
    assert elapsed_ms < 35, f"Cold parse took {elapsed_ms:.2f} ms"
    assert metadata["min_inexact_precision"] == pytest.approx(157.6)
    assert metadata["canon_int_rule_count"] == len(masters)
    _register(tmp_path, bubble, path, masters, nid, precision=goal, depth=29)
    hit, _, _ = a.lookup_completed_family_fast(tmp_path, numeric_identity=nid, expected_d0=4,
        expected_ordered_masters=masters, min_precision_goal=goal, min_max_laurent_pow=29)
    assert hit


def test_round4_p01_offline_unmarked_row_in_format_two(tmp_path, bubble):
    modern = replace(bubble, family_id="current", mass_values={"m": "9"})
    current = a.compute_family_numeric_identity(modern)
    path = tmp_path / "current/amflow2_values.wl"
    _pack(path, "current", current, modern.active_masters(4))
    _register(tmp_path, modern, path, modern.active_masters(4), current)
    legacy, row = _legacy_record(tmp_path, bubble)
    row["kinematic_point_group"] = bubble.kinematic_point_group
    assert "identity_version" not in row
    (tmp_path / "fam/amflow2_request.json").unlink()
    index = tmp_path / a.MI_INDEX_RELPATH
    doc = read_json(index)
    before = dict(doc["by_canonical_mi"])
    assert doc["by_numeric_identity"][current]["identity_version"] == 2
    assert all(rec["identity_version"] == 2 for rec in before.values())
    doc.update(index_format_version=2, pending_legacy_by_numeric_identity={})
    doc["by_numeric_identity"][legacy] = row
    doc["by_canonical_mi"]["legacy::D4::MI_offline"] = {**row, "numeric_identity": legacy}
    atomic_json(index, doc)
    path.parent.rename(tmp_path / "offline_current")
    a.migrate_mi_pool_index(tmp_path)
    after = read_json(index)
    assert after["by_numeric_identity"] == {current: doc["by_numeric_identity"][current]}
    assert after["by_canonical_mi"] == before
    assert json.loads(json.dumps(row)) in after["pending_legacy_by_numeric_identity"][legacy]["records"]


def test_round4_p01_mass_scheme_separates_all_numeric_keys(bubble):
    def keys(scheme):
        card = replace(bubble, mass_scheme=scheme)
        ctx = a.precompile_family_context(card)
        mi = a.classify_integral_in_family(ctx, (1, 1), d0=4, enable_crossing=False)
        return ctx.point_signature, a.compute_mi_point_signature(ctx, mi), a.compute_family_numeric_identity(card)

    cms = keys("CMS")
    assert keys("") == keys("complex_mass_scheme") == cms
    assert keys("OS") == keys("on_shell")
    assert all(os_key != cms_key for os_key, cms_key in zip(keys("OS"), cms))


def test_round4_p01_pt1_v2_default_schemes_keep_all_592_pool_keys():
    data = tlp.REPO_ROOT / "runtime/tmp/swarm_probes_gemini/b/data"
    if not data.is_dir():
        pytest.skip("External pt1-v2 canonical cards unavailable")
    bundle = CanonicalFamilyBundle.from_files(data / "canonical_families.json", data / "canonical_targets.json")
    process = read_json(data / "process_calculation_spec_v2.json")
    bundle = tlp._enrich_bundle_mass_values(bundle, extra_mass_values=process["physics_scheme"]["masses_GeV"])
    certified = read_json(data / "kira_reduction_summary.json")["families"]
    assert len(bundle.families) == 63
    assert sum(len(certified[f.family_id]["active_masters"]) for f in bundle.families) == 1687
    index = read_json(tlp.REPO_ROOT / a.MI_INDEX_RELPATH)["by_canonical_mi"]
    all_keys = set()
    for fam in bundle.families:
        basis = certified[fam.family_id]["active_masters"]
        cards = [replace(fam, mass_scheme=s, i0_prescription="+i0") for s in ("", "complex_mass_scheme")]
        ctx1, ctx2 = map(a.precompile_family_context, cards)
        assert ctx1.point_signature == ctx2.point_signature
        assert a.compute_family_numeric_identity(cards[0], ordered_masters=basis) == a.compute_family_numeric_identity(cards[1], ordered_masters=basis)
        for master in basis:
            keys = []
            for ctx in (ctx1, ctx2):
                mi = a.classify_integral_in_family(ctx, tuple(master), d0=4, enable_crossing=False)
                keys.append(f'{a.compute_mi_point_signature(ctx, mi)}::D4::{mi["canon_exact_id"]}')
            assert keys[0] == keys[1] and keys[0] in index
            all_keys.add(keys[0])
    assert len(all_keys) == len({key.split("::")[-1] for key in all_keys}) == 592


def test_round4_p03_cms_rule_alias_and_system_parameter(stage6, tmp_path, bubble, process_card):
    fam = replace(bubble, propagators=(bubble.propagators[0], PropagatorDef("q1-p1", "mw")),
                  mass_values={"mw": "3+I"})
    staged = stage_kira_lowering_directory(tmp_path, fam, [(2, 1)])
    scheme = process_card.physics_scheme.model_dump()
    spec = process_card.with_overrides(physics_scheme={**scheme, "couplings": {**scheme["couplings"], "mw2": "7", "E": "11"}})
    calls = []
    _, run = stage6
    run(spec=spec, assembly_calls=calls, stage4={"families": {"fam": {
        "kira_topology": "fam", "kira_rules_path": "rules.m", "kira_squared_aliases": staged["kira_squared_aliases"]}}})
    for call in calls:
        family, = call["families"]
        assert tlp._eval_mp_complex_expr(family.kira_squared_aliases["mw2"]) == 8 + 6j
        assert call["kinematics_and_couplings"]["mw2"] == "7"
        assert call["kinematics_and_couplings"]["E"] == "11"
    wl = _wl("two_loop_engine/series_assemble_generic.wls")
    assert wl.index("canonR/.aliasRules") < wl.index("rhs//.numSub") < wl.index("cExpr//.numSub")
    assert 'NameQ["System`"<>k]' in wl and 'StringStartsQ[k,"wsKira$"]' in wl
    assert '"wsKira$"<>StringRiffle[ToString/@ToCharacterCode[k],"$"]' in wl
    assert 'Symbol["Global`"<>parameterName[kStr]]' in wl and "verifiedGet[coupPath,kcEscapes]" in wl


def test_round4_p05_affine_rule_rejected_before_assembly(tmp_path, monkeypatch):
    from hep_agent.series_assembler import FamilyAssemblyInput

    rules = tmp_path / "kira_target.m"
    family = FamilyAssemblyInput("fam", "fam", str(rules), {})
    rules.write_text("{fam[2,1]->fam[1,1]+1}")
    with pytest.raises(ValueError, match="Invalid Kira RHS"):
        _assemble(tmp_path, monkeypatch, [family])
    rules.write_text("{fam[2,1]->2*fam[1,1]}")
    assert _assemble(tmp_path, monkeypatch, [family])["passed"]
    wl = _wl("two_loop_engine/series_assemble_generic.wls")
    assert "inhom=Cancel[rhs/.Thread[ints->0]]" in wl and "If[inhom=!=0||" in wl
    assert wl.index("Scan[validateKiraRHS[Last[#],fid]") < wl.index("canonR/.aliasRules")
    assert "redExpr/.Thread[mastersFound->0]" in wl and 'failOut["Integral-freeremainder' in wl


@pytest.mark.parametrize("saved_state", ["RUNNING", "SUCCEEDED", "UNLAUNCHED"])
def test_round4_p06_reattach_publish_and_detect_mutation(tmp_path, bubble, stage6, monkeypatch, saved_state):
    orch, assemble = stage6
    submissions, waits = [], []

    class KiraRunner:
        def __init__(self, root):
            self.root = root

        def submit(self, job_id, *, env, argv, cwd, **kwargs):
            submissions.append(job_id)
            job = self.root / "jobs" / job_id
            job.mkdir(parents=True, exist_ok=True)
            payload = {"env": env, "argv": argv, "cwd": str(cwd), **kwargs}
            if (job / "spec.json").exists():
                assert read_json(job / "spec.json") == payload
            atomic_json(job / "spec.json", payload)
            if saved_state == "UNLAUNCHED" and len(submissions) == 1:
                raise ConnectionError("synthetic disconnect before receipt")
            atomic_json(job / "status.json", {"state": "RUNNING" if saved_state == "UNLAUNCHED" else saved_state})
            square, = [arg.split("=")[1] for arg in argv if arg.startswith("-sm2=")]
            out = cwd / "results/fam"
            out.mkdir(parents=True)
            (out / "masters").write_text("fam[1,1]")
            (out / "kira_target.m").write_text(f"{{fam[2,1]->{square}*fam[1,1]}}")

        def wait(self, job_id, **kwargs):
            waits.append(job_id)
            if len(waits) == 1 and saved_state != "UNLAUNCHED":
                raise ConnectionError("synthetic disconnect before receipt")
            atomic_json(self.root / "jobs" / job_id / "result.json", {"state": "SUCCEEDED", "exit_code": 0})
            return {"state": "SUCCEEDED"}

    monkeypatch.setattr(tlp, "JobRunner", KiraRunner)

    def reduce(mass):
        fam = replace(bubble, mass_values={"m": str(mass)})
        return orch.run_stage4_sharded_kira_reduction(CanonicalFamilyBundle((fam,)), {}, "shared", threads=1)["families"]["fam"]

    with pytest.raises(ConnectionError, match="before receipt"):
        reduce(2)
    assert not (tmp_path / "jobs" / submissions[0] / "stage4_kira_receipt.json").exists()
    two = reduce(2)
    submit_count = 2 if saved_state == "UNLAUNCHED" else 1
    assert submissions == [two["job_id"]] * submit_count
    assert waits == [two["job_id"]] * (3 - submit_count)
    job = tmp_path / "jobs" / two["job_id"]
    assert read_json(job / "spec.json")["env"]["HEP_STAGE4_FP"] == two["stage4_input_fingerprint"]
    assert read_json(job / "stage4_kira_receipt.json")["kira_rules_sha256"] == two["kira_rules_sha256"]
    three = reduce(3)
    for row, square in ((two, 4), (three, 9)):
        directory = Path(row["kira_exec_dir"]).parent / "published" / row["stage4_input_fingerprint"][:16]
        rules = Path(row["kira_rules_path"])
        assert rules == directory / "kira_target.m" and rules.read_text() == f"{{fam[2,1]->{square}*fam[1,1]}}"
        assert tlp.sha256_file(directory / "masters") == row["kira_masters_sha256"]
        assert read_json(directory / "completion.json")["job_id"] == row["job_id"]
    assert two["kira_rules_path"] != three["kira_rules_path"]
    assert reduce(2)["reused_checkpoint"] and len(submissions) == submit_count + 1
    current = replace(bubble, mass_values={"m": "3"})
    targets = tlp._collect_all_family_targets(current)
    tlp._verify_stage4_rules(three, fam=current, all_targets=targets)
    for key in ("kira_squared_aliases", "set_flags", "stage4_input_fingerprint"):
        stale = {"kira_rules_path": two["kira_rules_path"], "kira_rules_sha256": two["kira_rules_sha256"], key: two[key]}
        with pytest.raises(ValueError, match=key):
            tlp._verify_stage4_rules(stale, fam=current, all_targets=targets)
    Path(two["kira_rules_path"]).write_text("{fam[2,1]->999*fam[1,1]}")
    with pytest.raises(ValueError, match="SHA-256"):
        assemble(stage4={"families": {"fam": two}})


def _round4_shift_probe(path, bubble):
    basis = bubble.active_masters(4)
    return SimpleNamespace(independent_masters=basis, card_masters=basis, target_d0s=(6,),
                           base_d0=4, max_k_shift=1, kira_topology="fam", matrices_cache_wl_path=str(path),
                           kira_rules_path=str(path), u_terms_path=str(path), working_precision=360)


def test_round4_p07_foreign_mass_base_and_digest_scoped_probe(tmp_path, bubble, monkeypatch):
    from hep_agent import dim_shift as ds

    base = tmp_path / "base.wl"
    _pack(base, "fam", a.compute_family_numeric_identity(bubble), bubble.active_masters(4))
    requests = []

    def worker(job_id, *, env, **kwargs):
        path = Path(env["HEP_DSHIFT_REQUEST"])
        req = read_json(path)
        assert req["mode"] == "k_shift_only"
        matrix = Path(req["matrices_cache_wl_path"])
        matrix.write_text(str(req["mass_values"]))
        digest = tlp.sha256_file(matrix)
        atomic_json(Path(env["HEP_DSHIFT_REPORT_PATH"]), dict(passed=True, request_sha256=req["request_sha256"],
                    matrices_cache_sha256=digest, outputs_sha256={str(matrix): digest}))
        requests.append((path, path.read_bytes(), matrix, matrix.read_bytes()))

    _runner(monkeypatch, ds, worker)
    heavy = replace(bubble, mass_values={"m": "3"})
    with pytest.raises(a.NumericIdentityMismatchError, match="NumericIdentity"):
        ds.apply_tarasov_dimension_shift(tmp_path, heavy, _round4_shift_probe(base, bubble), base, cpu_ids=[0])
    assert not requests
    rules = tmp_path / "lowering.m"
    rules.write_text("{fam[2,1]->fam[1,1],fam[1,2]->fam[1,1]}")
    for fam in (bubble, heavy):
        result = ds.probe_family_k_shift(tmp_path, fam, existing_kira_rules_path=rules, cpu_ids=[0])
        assert result.passed and result.matrices_cache_wl_path == str(requests[-1][2])
    first, second = requests
    assert first[0].name != second[0].name and first[2].name != second[2].name
    assert first[0].parent != second[0].parent
    assert first[0].read_bytes() == first[1] and first[2].read_bytes() == first[3]


@pytest.fixture
def round4_cli(tmp_path, monkeypatch, process_card):
    import importlib.util
    import sys

    mod_spec = importlib.util.spec_from_file_location("round4_cli", tlp.REPO_ROOT / "scripts/two_loop_stage.py")
    cli = importlib.util.module_from_spec(mod_spec)
    mod_spec.loader.exec_module(cli)
    monkeypatch.delenv("HEP_INTEGRATION_TEST_MODE", raising=False)
    monkeypatch.setenv("HEP_CPU_IDS", "0")
    monkeypatch.setattr(cli, "resolve_stage_cpu_ids", lambda _: [0])
    monkeypatch.delattr(cli.os, "sched_setaffinity", raising=False)
    monkeypatch.setattr(cli.ResourceGuard, "wait_until_safe", lambda *args, **kw: FAKE_SNAP)
    run_dir = tmp_path / "runs/offline"
    manifest = run_dir / "stage_1_discover_and_born/ws1_ir/canonical_diagrams_manifest.json"
    manifest.parent.mkdir(parents=True)
    atomic_json(manifest, {})

    def invoke(stage, out, spec=process_card):
        monkeypatch.setattr(cli, "load_process_spec", lambda _: spec)
        monkeypatch.setattr(sys, "argv", ["stage", "--root", str(tmp_path), "--run-id", "offline", "--spec", "fixture",
                            "--stage", stage, "--output-dir", str(out), "--report", str(out / "report.json")])
        return cli.main()

    return cli, run_dir, invoke


def test_round4_p07_stage2_replay_requires_matching_digests(round4_cli, monkeypatch):
    cli, run_dir, invoke = round4_cli
    fresh = []
    request_digest = "a" * 64

    def discover(spec, path, **kwargs):
        fresh.append(spec)
        path.mkdir(parents=True, exist_ok=True)
        manifest = path / "canonical_diagrams_manifest.json"
        atomic_json(manifest, {"spec_sha256": spec.spec_sha256()})
        return SimpleNamespace(manifest_path=manifest)

    def regress(spec, disc, path, **kwargs):
        path.mkdir(parents=True, exist_ok=True)
        report = dict(passed=True, spec_id=spec.spec_id, spec_sha256=spec.spec_sha256(), request_sha256=request_digest)
        atomic_json(path / "regress_1l_report.json", report)
        atomic_json(path / "regress_1l_request.json", dict(request_sha256=request_digest,
                    manifest_sha256=tlp.sha256_file(disc.manifest_path)))
        return report

    monkeypatch.setattr(cli, "get_backend", lambda *args, **kw: SimpleNamespace(
        discover_and_partition=discover, run_1loop_uv_and_gauge_regression=regress))
    monkeypatch.setattr(cli.TwoLoopPipelineOrchestrator, "run_stage2_extended_1l_and_ct",
                        lambda *args, **kw: {"passed": True})
    stage = "one_loop_and_ward_uv"
    prior = run_dir / "stage_2_one_loop_and_ward_uv"
    assert invoke(stage, prior) == invoke(stage, run_dir / "valid") == 0
    assert len(fresh) == 1
    for number, (file, field) in enumerate((("report", "spec_sha256"), ("report", "request_sha256"),
                                            ("request", "manifest_sha256")), start=2):
        source = prior / "one_loop_reg" / f"regress_1l_{file}.json"
        valid = read_json(source)
        atomic_json(source, {**valid, field: "0" * 64})
        assert invoke(stage, run_dir / f"invalid_{field}") == 0
        assert len(fresh) == number
        atomic_json(source, valid)


def test_round4_p08_transport_trajectory_scheme_basis_and_boundary_sha(bubble):
    card = replace(bubble, kinematic_point={"s": "10"})
    options = dict(d0=4, ordered_masters=[(1, 1)])
    for base in (None, {"s": "8"}):
        a._verify_transport_card_spec_equivalence(card, card, **options, base_point=base)
        for change in ({"scalar_product_rules": {"p1^2": "2*s-10"}}, {"mass_scheme": "OS"},
                       {"masters_by_d0": {4: ((2, 1),)}}, {"dimension_channels_active": (6,)}):
            with pytest.raises(a.NumericIdentityMismatchError):
                a._verify_transport_card_spec_equivalence(card, replace(card, **change), **options, base_point=base)
    wl = _wl("two_loop_engine/amflow2_batch_and_transport.wls")
    validation = wl[wl.index("baseValPath=SelectFirst"):wl.index("Get[baseValPath]")]
    assert '{"base_values_wl_path","boundary_values_wl_path"}' in validation
    assert '{"base_values_wl_sha256","boundary_values_wl_sha256"}' in validation
    assert 'If[!StringMatchQ[expSha,RegularExpression["[0-9a-fA-F]{64}"]],failOut[' in validation
    assert 'If[ToLowerCase[FileHash[baseValPath,"SHA256","HexString"]]=!=expSha,failOut[' in validation
    assert 'If[baseValPath=!="",verifyBoundaryHash[]]' in validation


@pytest.mark.parametrize("summary_sheet", ["+i0", "-i0"])
def test_round4_p09_stage6_checks_sheet_and_recomputes_card_identity(stage6, tmp_path, process_card, bubble, summary_sheet):
    _, run = stage6
    minus = process_card.with_overrides(physics_scheme={**process_card.physics_scheme.model_dump(), "i0_prescription": "-i0"})
    plus_card = replace(bubble, kinematic_point=dict(minus.kinematics.mandelstam_point))
    directory = tmp_path / "ir/families_and_targets"
    directory.mkdir(parents=True)
    atomic_json(directory / "canonical_families.json", {"families": [plus_card.to_dict()]})
    basis = [(1, 1)]
    nid = a.compute_family_numeric_identity(plus_card, ordered_masters=basis)
    s4 = {"families": {"fam": {"kira_topology": "fam", "kira_rules_path": "rules.m", "active_masters": basis}}}
    s5 = {"i0_prescription": summary_sheet, "mi_values_by_family_d0": {"fam": {"4": "plus.wl"}},
          "numeric_identity_by_family_d0": {"fam": {"4": nid}}}
    calls = []
    with pytest.raises(a.NumericIdentityMismatchError, match="i0_prescription" if summary_sheet == "+i0" else "NumericIdentity"):
        run(spec=minus, stage2={"i0_prescription": "-i0"}, stage4=s4, stage5=s5, assembly_calls=calls)
    assert not calls


def test_round4_p09_threshold_only_opposed_slope_guard():
    wl = _wl("two_loop_engine/amflow2_batch_and_transport.wls").split("inferPolePlusI0Sign[", 1)[1]
    guard = "Length[thrSlopes]>1||(thrMatches==={}&&thrSq==={}&&Length[tlSlopes]>1)||eqOpp"
    assert wl.index(guard) < wl.index("explicitHits=Select[")
    assert "Abs[#[[1,1]]-#[[2,1]]]" in wl and "Sign[#[[1,2]]]=!=Sign[#[[2,2]]]" in wl
    assert "thrSlopes=!={},pSgn*First[thrSlopes]" in wl
    assert "thrMatches==={}&&thrSq==={}&&tlSlopes=!={},pSgn*First[tlSlopes]" in wl


@pytest.mark.parametrize("json_nonce,marker_nonce,json_ts,marker_ts,valid", [
    ("fresh", "fresh", 100, 100, True), ("", "fresh", 100, 100, False),
    ("fresh", "", 100, 100, False), ("old", "old", 100, 100, False),
    ("fresh", "old", 100, 100, False), ("fresh", "fresh", 99, 100, False),
    ("fresh", "fresh", 100, 99, False), ("fresh", "fresh", 100, 3701, False),
    ("fresh", "fresh", None, 100, False), ("fresh", "fresh", 100, None, False),
])
def test_round4_p10_nonce_and_timestamp_bound_on_both_channels(
        tmp_path, json_nonce, marker_nonce, json_ts, marker_ts, valid):
    ev = tmp_path / "cpp_evidence"
    ev.mkdir()
    job = tmp_path / "jobs/reused"
    job.mkdir(parents=True)
    atomic_json(job / "spec.json", dict(job_id="reused", env=dict(HEP_ATTEMPT_ID="one",
                HEP_ATTEMPT_NONCE="fresh", HEP_ATTEMPT_START_TS="100")))
    doc = dict(backend="CPP", link_is_object=True, process_id=42, job_id="reused", attempt_id="one",
               attempt_nonce=json_nonce)
    if json_ts is not None:
        doc["timestamp"] = json_ts
    atomic_json(ev / "cpp_42.json", doc)
    stdout = job / "stdout.log"
    marker = f"HEP_CPP_LINK_CONFIRMED pid=42 job_id=reused attempt_id=one attempt_nonce={marker_nonce}"
    stdout.write_text(marker + (f" ts={marker_ts}" if marker_ts is not None else "") + "\n")
    assert a.verify_strict_cpp_desolver_evidence(tmp_path, job_stdout_path=stdout)["verified"] is valid
    wl = _wl("amflow_bubble/strict_desolver.wl")
    assert 'tsNow=UnixTime[]' in wl and 'Environment["HEP_ATTEMPT_NONCE"]' in wl
    assert '"attempt_nonce"->nonceStr,"timestamp"->tsNow' in wl and '"attempt_nonce=",nonceStr,"ts=",tsNow' in wl


def test_round4_p11_reconnected_shift_rechecks_actual_precision(tmp_path, bubble, monkeypatch):
    from hep_agent import dim_shift as ds

    base = tmp_path / "base.wl"
    basis = bubble.active_masters(4)
    _pack(base, "fam", a.compute_family_numeric_identity(bubble), basis)
    probe = _round4_shift_probe(base, bubble)
    requests = {}

    def submit(job_id, *, cwd, env, **kwargs):
        job = tmp_path / "jobs" / job_id / "spec.json"
        if job.exists():
            return
        job.parent.mkdir(parents=True)
        atomic_json(job, {"env": env})
        req = read_json(Path(env["HEP_DSHIFT_REQUEST"]))
        output = cwd / "shifted_values_d6.wl"
        _pack(output, "fam", req["numeric_identity_by_d0"]["6"], basis, precision=70, rhs="1.25`70")
        output.write_text(output.read_text().replace('"d0"->4', '"d0"->6'))
        sha = tlp.sha256_file(output)
        report = Path(env["HEP_DSHIFT_REPORT_PATH"])
        atomic_json(report, dict(passed=True, request_sha256=req["request_sha256"], output_precision_goal=70,
                    exported_precision_goal_by_d0={"6": 70}, actual_min_precision_by_d0={"6": 70},
                    shifted_files_by_d0={"6": str(output)}, shifted_files_sha256_by_d0={"6": sha}, outputs_sha256={str(output): sha}))
        requests[req["output_precision_goal"]] = (req["request_sha256"], report, output)

    _runner(monkeypatch, ds, submit)

    def apply(goal):
        return ds.apply_tarasov_dimension_shift(tmp_path, bubble, probe, base, cpu_ids=[0], output_precision_goal=goal)

    assert apply(64)["passed"] and apply(65)["passed"]
    digest, report, output = requests[65]
    assert digest != requests[64][0]
    output.write_text(output.read_text().replace("1.25`70", "1.25`64"))
    sha = tlp.sha256_file(output)
    atomic_json(report, {**read_json(report), "shifted_files_sha256_by_d0": {"6": sha}, "outputs_sha256": {str(output): sha}})
    result = apply(65)
    assert not result["passed"] and result["request_sha256"] == digest and "precision" in result["error"]


def test_round4_p12_positive_eps_valuation_voucher_reaches_contraction(tmp_path, bubble, monkeypatch):
    path = tmp_path / "mi/amflow2_values.wl"
    basis, nid = bubble.active_masters(4), a.compute_family_numeric_identity(bubble)
    _pack(path, "fam", nid, basis, rhs="SeriesData[eps,0,{1},-1,0,1]", depth=-1)
    _register(tmp_path, bubble, path, basis, nid, depth=-1)
    family = _assembly_input(path, bubble, basis, nid)
    contribution = tmp_path / "amplitude.m"
    contribution.write_text('eps*CanonInt["fam",{1,1}]')
    assert _assemble(tmp_path, monkeypatch, [family], floor=None, contributions=[contribution])["passed"]
    with pytest.raises(a.NumericIdentityMismatchError, match="max_laurent_pow"):
        _assemble(tmp_path, monkeypatch, [family], floor=0, contributions=[contribution])
    wl = _wl("two_loop_engine/series_assemble_generic.wls")
    assert "minNonZeroEpsPow[sd_SeriesData" in wl and "(sd[[4]]+First[pos]-1)/sd[[6]]" in wl
    assert "cMinP=minNonZeroEpsPow[totalAssoc[mKey]" in wl and "reqMIPow=outputMaxPow-cMinP" in wl
    assert "If[availMIPow<reqMIPow," in wl and "seriesTruncPow[chVal]<outputMaxPow" in wl


@pytest.mark.parametrize("rhs,fault", [("1/3", "bad_shift"), ("0``1", "low_precision"),
                                       ("0``80.", None), ("0", None), ("SeriesData[eps,0,{1},0,1,2]", "bad_rhs")])
def test_round4_p13_shifted_payload_accuracy_and_series_step(tmp_path, bubble, monkeypatch, rhs, fault):
    _assert_payload_guards(tmp_path, bubble, monkeypatch, rhs=rhs, fault=fault)
    wl = _wl("two_loop_engine/series_assemble_generic.wls")
    assert 'raw=raw["shifted_by_d0"][ToString[d0]]' in wl
    assert 'If[TrueQ[x==0],Accuracy[x],Max[Precision[x],Accuracy[x]]]<minPrecGoal' in wl
    assert 'den_/;den=!=1' in wl and 'failOut["FractionalSeriesDatapower' in wl


def test_round4_p14_duplicate_normalized_integer_orders():
    ir = SimpleNamespace(number=complex, mp=SimpleNamespace(dps=80))
    with pytest.raises(ValueError, match="Duplicate Laurent eps order"):
        tlp._laurent_from_mapping(ir, {"-1": "1", " -1": "0"})
    for key in (True, 1.5):
        with pytest.raises(ValueError, match="Invalid Laurent eps order"):
            tlp._laurent_from_mapping(ir, {key: "0"})


@pytest.mark.parametrize("channel", ["mu1", "mu2", "xi2"])
def test_round4_p14_unphysical_fifth_order_pole(stage6, process_card, channel):
    from test_two_loop_pipeline_ws3 import _synthetic_manifest_for

    zeros = {p: "0" for p in range(-4, 1)}
    bad = {**zeros, -5: "1"}
    one_loop = {p: "0" for p in range(-2, 3)}
    args = dict(born_series={0: "1"}, qcd_1l_ren=one_loop, ew_1l_ren=one_loop,
                mixed_2l_ren_xi1=zeros, mixed_2l_ren_mu2=zeros, mu2_GeV="2")
    args[{"mu1": "mixed_2l_ren_xi1", "mu2": "mixed_2l_ren_mu2", "xi2": "mixed_2l_ren_xi2"}[channel]] = bad
    with pytest.raises(ValueError, match=r"nonzero eps\^-5"):
        tlp.evaluate_two_loop_ir_and_consistency(_synthetic_manifest_for(process_card), process_card, **args)
    _, run = stage6
    with pytest.raises(ValueError, match=r"nonzero eps\^-5"):
        if channel == "xi2":
            run(stage2={"mixed_2l_ren_xi2_laurent": bad})
        else:
            mu = str(process_card.physics_scheme.renormalization_scale_GeV) if channel == "mu1" else "2"
            run(orders=range(-5, 1), assembly={mu: {-5: {"re": "1", "im": "0"}}})


def test_round4_p15_cli_discovers_bound_xi1_and_stage6_forwards_drop(round4_cli, stage6, process_card, monkeypatch):
    cli, run_dir, invoke = round4_cli
    spec = process_card.with_overrides(physics_scheme={**process_card.physics_scheme.model_dump(), "quantum_gauge_xi": "2"})
    for relative in ("stage_3_two_loop_ir_and_pak_dedup/ws1_2l_ir/canonical_families.json",
                     "stage_4_kira_reduction/kira_families/kira_reduction_summary.json",
                     "stage_5_tarasov_and_amflow2/amflow2_tarasov_summary.json",
                     "stage_2_one_loop_and_ward_uv/extended_1l_and_ct/ws3_stage2_report.json"):
        path = run_dir / relative
        path.parent.mkdir(parents=True)
        atomic_json(path, {})
    zeros = {str(p): "0" for p in range(-4, 1)}
    alt_spec = spec.with_overrides(physics_scheme={**spec.physics_scheme.model_dump(), "quantum_gauge_xi": "1"})
    comparator = dict(spec_id=spec.spec_id, spec_sha256=alt_spec.spec_sha256(), i0_prescription="+i0", quantum_gauge_xi="1",
                      mandelstam_point=spec.kinematics.mandelstam_point,
                      mixed_2l_ren_xi1_laurent=zeros, dropped_block_xi1_laurent={"0": "7"})
    artifact = run_dir / "alt_xi1_2l_comparator.json"
    atomic_json(artifact, comparator)
    collected = []

    class Capture:
        def check_resources_or_raise(self, stage):
            return FAKE_SNAP

        def run_stage6_assemble_and_verify(self, spec, manifest, stage2, *args, **kwargs):
            collected.append(stage2)
            return {"passed": True}

    monkeypatch.setattr(cli, "TwoLoopPipelineOrchestrator", lambda root: Capture())
    assert invoke("assemble_and_verify", run_dir / "s6_cli", spec) == 0
    merged, = collected
    assert merged["alt_2l_comparator_sha256"] == tlp.sha256_file(artifact)
    assert merged["alt_2l_comparator_spec_sha256"] == alt_spec.spec_sha256()
    assert merged["mixed_2l_ren_xi1_laurent"] == zeros and merged["dropped_block_xi1_laurent"] == {"0": "7"}
    _, run = stage6
    captured = {}

    def controls(*args, **kwargs):
        captured.update(kwargs)
        return {"passed": True}

    monkeypatch.setattr(tlp, "run_two_loop_negative_controls", controls)
    primary = {"ct2_total_all_xi2_laurent": {0: "0"}}
    result = run(spec=spec, stage2={**merged, **primary}, run_negative_controls=True)
    assert result["l3_consistency"]["alt_2l_comparator_sha256"] == tlp.sha256_file(artifact)
    assert result["l3_consistency"]["alt_2l_comparator_spec_sha256"] == alt_spec.spec_sha256()
    assert result["l3_consistency"]["gauge_invariance_xi1_xi2"]["two_loop_evaluated"]
    assert captured["mixed_2l_ren_xi2"] == zeros and captured["dropped_block_xi2"] == {"0": "7"}
    for key, wrong in (("i0_prescription", "-i0"), ("quantum_gauge_xi", "2"), ("mandelstam_point", {"s": "99"})):
        foreign = {**comparator, key: wrong}
        atomic_json(artifact, foreign)
        with pytest.raises(ValueError, match=key):
            invoke("assemble_and_verify", run_dir / "wrong", spec)
        with pytest.raises(ValueError, match=key):
            run(spec=spec, stage2={**primary, "alt_2l_comparator_meta": foreign})
    for change in ({"renormalization_scale_GeV": "372"}, {"masses_GeV": {"mw": "4+I"}}):
        foreign = alt_spec.with_overrides(physics_scheme={**alt_spec.physics_scheme.model_dump(), **change})
        with pytest.raises(ValueError, match="spec_sha256"):
            run(spec=spec, stage2=primary, alt_2l_comparator={**comparator, "spec_sha256": foreign.spec_sha256()})
    unsigned = {k: v for k, v in comparator.items() if k != "spec_sha256"}
    atomic_json(artifact, unsigned)
    with pytest.raises(ValueError, match="spec_sha256"):
        invoke("assemble_and_verify", run_dir / "unsigned", spec)
    assert len(collected) == 1


@pytest.mark.parametrize("fault,reason", [
    ("foreign_manifest_stage", "L2 gate"), ("unknown_schema", "L2 gate"), ("empty_artifacts", "L2 gate"),
    ("missing_closure", "L2 gate"), ("missing_l1_hash", "L1 digest"), ("missing_l2_hash", "L2 digest"),
])
def test_round4_p16_affirmative_l2_and_mandatory_l3_byte_bindings(tmp_path, fault, reason):
    l1, l2, l3 = [tmp_path / f"l{n}.json" for n in (1, 2, 3)]
    binding = dict(spec_id="synthetic", spec_sha256="a" * 64, passed=True)
    atomic_json(l1, {**binding, "schema_version": tlp.SCHEMA_WS3_STATIC_AUDIT})
    closure = dict(**binding, schema_version=1, stage="discover_and_born", report_kind="l2_algebraic_closure",
                   artifacts={"manifest": "manifest.json"}, closure_verification={"passed": True})
    atomic_json(l2, closure)
    evidence = dict(**binding, schema_version=tlp.SCHEMA_WS3_SELF_CONSISTENCY, l3_self_consistency_passed=True,
                    stage6_overall_passed=True, l1_sha256=tlp.sha256_file(l1), l2_sha256=tlp.sha256_file(l2))
    atomic_json(l3, evidence)

    def gate():
        return tlp.run_gate5_blind_benchmark(l1_audit_path=l1, l2_closure_path=l2, l3_consistency_path=l3,
            computed_entries={"x": "1"}, published_reference_entries={"x": "1"}, reference_citation="synthetic")

    assert gate()["passed"]
    alias_evidence = {k: v for k, v in evidence.items() if k not in ("l1_sha256", "l2_sha256")}
    atomic_json(l3, {**alias_evidence, "l1_report_sha256": evidence["l1_sha256"],
                     "l2_stage1_report_sha256": evidence["l2_sha256"]})
    assert gate()["passed"]
    if fault == "foreign_manifest_stage":
        closure.update(schema_version="hep_agent.canonical_diagrams_manifest.v1", stage="one_loop_and_ward_uv")
    elif fault == "unknown_schema":
        closure["schema_version"] = 999
    elif fault == "empty_artifacts":
        closure["artifacts"] = {}
    elif fault == "missing_closure":
        del closure["closure_verification"]
    if fault.startswith("missing_l"):
        del evidence[fault.split("_")[1] + "_sha256"]
    else:
        atomic_json(l2, closure)
        if fault != "foreign_manifest_stage":
            evidence["l2_sha256"] = tlp.sha256_file(l2)
    atomic_json(l3, evidence)
    with pytest.raises(tlp.BlindGateLockedError, match=reason):
        gate()


@pytest.fixture
def round4_wolfram(tmp_path):
    """Run Wolfram behavioral checks inside the confined runner on kernel-equipped hosts."""
    import shlex
    import shutil
    from hep_agent.dim_shift import DEFAULT_LICENSE, DEFAULT_WOLFRAM
    from hep_agent.paths import Workspace
    from hep_agent.runner import JobRunner

    kernel = shutil.which("WolframKernel") or str(DEFAULT_WOLFRAM)
    if not Path(kernel).is_file():
        pytest.skip("WolframKernel unavailable for native Wolfram evaluation")
    ws = Workspace(tmp_path)
    runner = JobRunner(tmp_path)

    def run(script, *, job="round4-kernel", **env):
        env["WOLFRAM_USERBASE"] = str(ws.wolfram_userbase(noinit=True))
        env["WOLFRAM_PACLET_ALLOW_INTERNET"] = "0"
        if DEFAULT_LICENSE.is_file():
            env["WOLFRAMINIT"] = "-pwfile " + shlex.quote(str(DEFAULT_LICENSE))
        runner.submit(job, argv=[kernel, "-nopaclet", "-noinit", "-noprompt", "-script", str(script)],
                      cwd=tmp_path, env=env, timeout_seconds=45)
        return runner.wait(job, timeout_seconds=55)
    return run


def test_round4_p09_native_noncoincident_and_coincident_thresholds(tmp_path, round4_wolfram):
    source = (tlp.REPO_ROOT / "fixtures/two_loop_engine/amflow2_batch_and_transport.wls").read_text()
    definition = source[source.index("\ninferPolePlusI0Sign["):source.index("\nsegPointDist[")]
    script = tmp_path / "thresholds.wls"
    script.write_text(definition + """
      signs = {
        inferPolePlusI0Sign[10,-1,x,{x,15-x},{10},<||>,1],
        inferPolePlusI0Sign[10,-1,x,{x,15-x},{10},<||>,-1],
        inferPolePlusI0Sign[10,1,x,{x,20-x},{10},<|10->1|>,1]
      };
      Exit[If[signs === {1,-1,$Failed},0,2]];
    """)
    assert round4_wolfram(script)["exit_code"] == 0


@pytest.mark.parametrize("case,expected", [
    ("family_alias_and_system_E", 26 + 6j), ("affine", "Affine or nonlinear"),
    ("positive_valuation", 1), ("negative_valuation", "Laurent order insufficient"),
    ("low_shifted_channel", "Insufficient MI precision/accuracy"), ("inexact_zero", "Insufficient MI precision/accuracy"),
    ("fractional_step", "Fractional SeriesData power"), ("exact_zero", 0), ("accurate_zero", 0),
    ("cancelled_pole_residual", 0), ("uncertified_small_literal", "Insufficient MI precision/accuracy"),
])
def test_round4_p03_p05_p12_p13_native_assembly(tmp_path, round4_wolfram, case, expected):
    rule_path, mi_path, contrib = [tmp_path / name for name in ("kira_target.m", "values.wl", "contribution.m")]
    req, report = tmp_path / "request.json", tmp_path / "report.json"
    rhs, rule, expr, depth = "1", "fam[1,1]", "fam[2,1]", 2
    if case == "family_alias_and_system_E":
        rule, expr = "mw2*fam[1,1]", "fam[2,1]+(mw2+E)*fam[1,1]"
    elif case == "affine":
        rule = "fam[1,1]+1"
    elif case in ("positive_valuation", "negative_valuation"):
        rhs, depth = "SeriesData[eps,0,{1},-1,0,1]", -1
        expr = "eps*fam[1,1]" if case == "positive_valuation" else "fam[1,1]/eps"
    elif case == "inexact_zero":
        rhs = "0``1"
    elif case == "cancelled_pole_residual":
        rhs = "-6.6407`40.77*^-115"
    elif case == "uncertified_small_literal":
        rhs = "-6.6407`10*^-30"
    elif case in ("exact_zero", "accurate_zero"):
        rhs = "0" if case == "exact_zero" else "0``80."
    elif case == "fractional_step":
        rhs = "SeriesData[eps,0,{1},0,1,2]"
    _pack(mi_path, "fam", "", [(1, 1)], rhs=rhs, depth=depth)
    if case == "low_shifted_channel":
        mi_path.write_text(mi_path.read_text().rstrip()[:-2] +
                           ',"shifted_by_d0"-><|"4"->{CanonInt["fam",{1,1}]->N[7/11,20]}|>|>')
    rule_path.write_text("{fam[2,1]->" + rule + "}")
    contrib.write_text(expr)
    atomic_json(req, dict(active_d0s=[4], loop_order=1, output_max_pow=0, min_precision_goal=65,
                kinematics_and_couplings={"mw2": "7", "E": "11"}, contributions_by_d0={"4": [str(contrib)]},
                families=[dict(family_id="fam", kira_topology="fam", kira_rules_path=str(rule_path),
                               kira_squared_aliases={"mw2": "(3+I)^2"}, mi_values_by_d0={"4": str(mi_path)})]))
    status = round4_wolfram(tlp.REPO_ROOT / "fixtures/two_loop_engine/series_assemble_generic.wls",
                            HEP_SERIES_ASM_REQ=str(req), HEP_SERIES_ASM_REP=str(report))
    doc = read_json(report)
    if isinstance(expected, str):
        assert status["exit_code"] == 2 and not doc["passed"] and expected in doc["error"]
    else:
        assert status["exit_code"] == 0 and doc["passed"]
        finite, = [row for row in doc["assembled_laurent_series"] if row["eps_order"] == 0]
        assert complex(float(finite["re"]), float(finite["im"])) == pytest.approx(expected)


@pytest.mark.parametrize("path_key,sha_fields", [
    ("base_values_wl_path", {}),
    ("base_values_wl_path", {"base_values_wl_sha256": ""}),
    ("boundary_values_wl_path", {"boundary_values_wl_sha256": None}),
])
def test_round4_p08_native_worker_refuses_unsigned_boundary(tmp_path, round4_wolfram, path_key, sha_fields):
    boundary, request = tmp_path / "base.wl", tmp_path / "request.json"
    boundary.write_text("<||>")
    atomic_json(request, {path_key: str(boundary), **sha_fields})
    result = round4_wolfram(tlp.REPO_ROOT / "fixtures/two_loop_engine/amflow2_batch_and_transport.wls",
                            HEP_AMF2_REQUEST=str(request), HEP_AMF2_OUT=str(tmp_path))
    report = read_json(tmp_path / "amflow2_report.json")
    assert result["exit_code"] == 2 and not report["passed"]
    assert "Missing or invalid Point-1 boundary SHA256" in report["error"]


@pytest.mark.parametrize("mass,old,new,old_square,new_square", [
    ("mw", "3+I", "4+I", 8+6j, 15+8j), ("m", "2", "3", 4, 9),
])
def test_round5_blocker1_stage4_foreign_mass_summary_and_alias_rejected(
        tmp_path, bubble, process_card, stage6, round4_cli, monkeypatch, mass, old, new, old_square, new_square):
    from test_two_loop_pipeline_ws3 import _synthetic_manifest_for

    process_card = process_card.with_overrides(kinematics={
        **process_card.kinematics.model_dump(), "mandelstam_point": {"s": "10", "t": "-3"},
    })
    orch, assemble = stage6
    cli, run_dir, _ = round4_cli
    task = "stage_4_kira_reduction"
    stage_dir = run_dir / task
    alias = mass + "2"

    def family(value):
        return replace(bubble, mass_values={mass: value}, kinematic_point=dict(process_card.kinematics.mandelstam_point),
                       propagators=(bubble.propagators[0], PropagatorDef("q1-p1", mass)))

    def spec(value):
        return process_card.with_overrides(physics_scheme={**process_card.physics_scheme.model_dump(),
                "masses_GeV": {**process_card.physics_scheme.masses_GeV, mass: value}})

    def reduce(job, *, cwd, argv, **kw):
        dest = cwd / "results/fam"
        dest.mkdir(parents=True)
        (dest / "masters").write_text("fam[1,1]")
        coeff = next((flag.split("=")[1] for flag in argv if flag.startswith("-s" + alias + "=")), alias)
        (dest / "kira_target.m").write_text("{fam[2,1]->" + coeff + "*fam[1,1]}")
        journal = tmp_path / "jobs" / job
        journal.mkdir(parents=True)
        atomic_json(journal / "spec.json", {"cwd": str(cwd), "argv": argv, "env": kw["env"]})
        atomic_json(journal / "result.json", {"state": "SUCCEEDED", "exit_code": 0})

    _runner(monkeypatch, tlp, reduce)

    def publish(value):
        doc = orch.run_stage4_sharded_kira_reduction(CanonicalFamilyBundle((family(value),)), {},
                                                     stage_dir / "kira_families", threads=1)
        assert doc["passed"]
        cli._write_validation_report(stage_dir / "report.json", stage="kira_reduction", run_id="offline",
                                     scope="integration test", passed=doc["passed"], checks=[],
                                     artifacts={"summary": doc["summary_path"]}, spec=spec(value))
        return read_json(Path(doc["summary_path"]))

    stale = publish(old)
    record = stale["families"]["fam"]
    assert record["kira_rules_sha256"] == tlp.sha256_file(Path(record["kira_rules_path"]))
    assert record["stage4_input_fingerprint"]
    assert tlp._eval_mp_complex_expr(record["kira_squared_aliases"][alias]) == old_square
    if mass == "m":
        assert "-sm2=4" in record["set_flags"]
    current = family(new)
    card_path = tmp_path / "ir/canonical_families.json"
    card_path.parent.mkdir()
    atomic_json(card_path, {"families": [current.to_dict()]})
    atomic_json(run_dir / "stage_1_discover_and_born/ws1_ir/canonical_diagrams_manifest.json",
                _synthetic_manifest_for(spec(new)))
    monkeypatch.setattr(tlp, "schedule_deduplicated_bundle", lambda *args, **kw: {"executions": []})

    def solve(root, fam, cfg, *, ordered_masters, **kw):
        assert fam.mass_values[mass] == new
        path = tmp_path / "mi/values.wl"
        nid = a.compute_family_numeric_identity(fam, d0=4, ordered_masters=ordered_masters)
        _pack(path, "fam", nid, ordered_masters, precision=cfg.precision_goal)
        return {"passed": True, "values_wl_path": str(path), "numeric_identity": nid}

    monkeypatch.setattr(tlp, "evaluate_family_amflow2", solve)

    def stage5(summary):
        return orch.run_stage5_tarasov_and_amflow2(CanonicalFamilyBundle((current,)), summary,
                                                   tmp_path / "s5", n_threads=1)

    with pytest.raises(ValueError, match="Stage 4"):
        stage5(stale)
    with pytest.raises(ValueError, match="Stage 4"):
        assemble(spec=spec(new), stage4=stale)
    if mass == "m":
        flags_only = {"families": {"fam": {key: record[key] for key in
                      ("kira_rules_path", "kira_rules_sha256", "set_flags")}}}
        with pytest.raises(ValueError, match="set_flags"):
            stage5(flags_only)
        with pytest.raises(ValueError, match="set_flags"):
            assemble(spec=spec(new), stage4=flags_only)
    with pytest.raises(ValueError, match="requested process spec"):
        cli._latest_stage_dir(run_dir, task, spec=spec(new))

    same = publish(new)
    assert publish(new)["families"]["fam"]["reused_checkpoint"]
    assert cli._latest_stage_dir(run_dir, task, spec=spec(new)) == stage_dir
    directory = tmp_path / "portable"
    staged = stage_kira_lowering_directory(directory, current, tlp._collect_all_family_targets(current))
    job = tmp_path / "jobs/portable-sym"
    job.mkdir(parents=True)
    symbolic = directory / "symbolic.m"
    (directory / "masters").write_text("fam[1,1]")
    flags = [flag for flag in staged["set_flags"] if not flag.startswith("-s" + alias + "=")]
    assert "-ss=10" in flags
    atomic_json(job / "spec.json", {"cwd": str(directory), "argv": ["kira", *flags, "jobs.yaml"]})
    symbolic.write_text("{fam[2,1]->" + alias + "*fam[1,1]}")
    atomic_json(job / "result.json", {"state": "SUCCEEDED", "exit_code": 0, "finished_at": time.time() + 1})
    portable = {"families": {"fam": dict(kira_dir=str(directory), job_id="portable-sym", kira_rules_path=str(symbolic), kira_rules_sha256=tlp.sha256_file(symbolic),
                                        active_masters=[[1, 1]], kira_topology="fam")}}
    detached = {k: v for k, v in portable["families"]["fam"].items() if k not in ("job_id", "kira_dir")}
    tlp._verify_stage4_rules(detached, fam=current, root=tmp_path)
    copied = tmp_path / "detached.m"
    copied.write_bytes(symbolic.read_bytes())
    detached["kira_rules_path"] = str(copied)
    with pytest.raises(ValueError, match="lacks generating-input provenance"):
        tlp._verify_stage4_rules(detached, fam=current, root=tmp_path)
    for summary in (same, portable):
        values = stage5(summary)
        assert values["passed"]
        calls = []
        assert assemble(spec=spec(new), stage4=summary, stage5=values, assembly_calls=calls)["passed"]
        assert calls
        for call in calls:
            item, = call["families"]
            assert tlp._eval_mp_complex_expr(item.kira_squared_aliases[alias]) == new_square


@pytest.mark.parametrize("initial", ["QUEUED", "ABANDONED", "RUNNING", "FAILED"])
def test_round5_blocker2_stage4_stranded_spec_launches_and_scopes_workdir(tmp_path, bubble, stage6, monkeypatch, initial):
    from hep_agent.runner import JobRunner

    monkeypatch.setenv("PYTHONPATH", str(tlp.REPO_ROOT / "src"))
    # Hold a real confined worker at a file barrier until the recovering client calls wait.
    kira = tmp_path / "test-kira"
    kira.write_text("#!/bin/sh\nset -eu\nwhile [ ! -f release ]; do sleep 0.05; done\n"
                    "echo launched >> starts\nmkdir -p results/fam\necho 'fam[1,1]' > results/fam/masters\n"
                    "echo '{fam[2,1]->4*fam[1,1]}' > results/fam/kira_target.m\n")
    kira.chmod(0o755)
    submits = []

    class RestartRunner(JobRunner):
        def submit(self, job_id, *, cwd, **kw):
            submits.append(job_id)
            if len(submits) == 1:
                if initial == "RUNNING":
                    super().submit(job_id, cwd=cwd, **kw)
                    deadline = time.monotonic() + 10
                    while self.status(job_id)["state"] == "QUEUED" and time.monotonic() < deadline:
                        time.sleep(0.05)
                else:
                    job = self.workspace.directory(Path("jobs") / job_id)
                    atomic_json(job / "spec.json", dict(job_id=job_id, cwd=str(cwd), **kw))
                    if initial == "FAILED":
                        atomic_json(job / "status.json", {"state": "RUNNING", "worker_start_ticks": "gone"})
                    elif initial == "ABANDONED":
                        atomic_json(job / "launcher.json", {"launching": True, "submitter_pid": -1})
                raise ConnectionError("interrupted submitter")
            return super().submit(job_id, cwd=cwd, **kw)

        def wait(self, job_id, **kw):
            job = self.root / "jobs" / job_id
            assert (job / "launcher.json").is_file(), "wait on a stranded spec"
            (Path(read_json(job / "spec.json")["cwd"]) / "release").touch()
            return super().wait(job_id, timeout_seconds=12)

    monkeypatch.setattr(tlp, "JobRunner", RestartRunner)
    orch, _ = stage6

    def run(directory):
        result = orch.run_stage4_sharded_kira_reduction(CanonicalFamilyBundle((bubble,)), {}, directory,
                                                       threads=1, kira_bin=kira, timeout_per_family=25)
        assert result["passed"]
        row = result["families"]["fam"]
        assert (Path(row["kira_dir"]) / "starts").read_text().splitlines() == ["launched"]
        return row["job_id"]

    with pytest.raises(ConnectionError, match="interrupted submitter"):
        run("first")
    stranded, = submits
    job = tmp_path / "jobs" / stranded
    if initial == "QUEUED":
        assert not any((job / name).exists() for name in ("launcher.json", "result.json", "status.json"))
    assert JobRunner(tmp_path).status(stranded)["state"] == ("QUEUED" if initial == "ABANDONED" else initial)
    other = run("second")
    assert other != stranded and not other.endswith("-r1")
    recovered = run("first")
    assert recovered == (stranded + "-r1" if initial == "FAILED" else stranded)
    assert submits == ([stranded, other] if initial == "RUNNING" else [stranded, other, recovered])
    assert JobRunner(tmp_path).status(recovered)["state"] == "SUCCEEDED"


def test_round5_blocker3_stage2_replay_tarasov_hashes_and_amflow_blackbox_rank(
        tmp_path, bubble, round4_cli, monkeypatch):
    from hep_agent.backends.abiss.backend import AbissBackend

    cli, run_dir, invoke = round4_cli
    backend = AbissBackend(tmp_path)
    abiss = tmp_path / "abiss.m"
    abiss.write_text("(* version A *)")
    launches = []
    monkeypatch.setattr(backend, "_resolve_abiss_m", lambda: abiss)
    monkeypatch.setattr(backend, "_resolve_amflow_tools", lambda: {"amflow_m": str(abiss)})

    def discover(spec, directory, **kwargs):
        stage = directory / "abiss_stage"
        stage.mkdir(parents=True)
        (stage / "discovery_stage.m").write_text("{}")
        path = directory / "canonical_diagrams_manifest.json"
        manifest = dict(spec_id=spec.spec_id, spec_sha256=spec.spec_sha256(),
                        quantum_gauge_xi=spec.physics_scheme.quantum_gauge_xi)
        atomic_json(path, manifest)
        return SimpleNamespace(manifest_path=path, manifest=manifest, manifest_sha256=tlp.sha256_file(path),
                               backend_stage_dir=stage)

    def launch(*, job_id, env_extra, **kwargs):
        req = read_json(Path(env_extra["HEP_WS1_REG1L_REQ"]))
        assert req["input_digests"][str(abiss.resolve())] == tlp.sha256_file(abiss)
        common_wl, = (Path(p) for p in req["input_digests"] if Path(p).name == "ws1_common.wl")
        assert req["common_wl_sha256"] == req["input_digests"][str(common_wl)] == tlp.sha256_file(common_wl)
        launches.append(job_id)
        atomic_json(Path(env_extra["HEP_WS1_REG1L_REP"]), dict(passed=True, spec_id=req["spec"]["spec_id"],
                    spec_sha256=req["spec_sha256"], request_sha256=req["request_sha256"]))
        return {"state": "SUCCEEDED", "job_id": job_id}

    monkeypatch.setattr(backend, "discover_and_partition", discover)
    monkeypatch.setattr(backend, "_run_wolfram_job", launch)
    monkeypatch.setattr(cli, "get_backend", lambda *args, **kw: backend)
    monkeypatch.setattr(cli.TwoLoopPipelineOrchestrator, "run_stage2_extended_1l_and_ct",
                        lambda *args, **kw: {"passed": True})
    prior = run_dir / "stage_2_one_loop_and_ward_uv"
    stage = "one_loop_and_ward_uv"
    assert invoke(stage, prior) == invoke(stage, run_dir / "unchanged") == 0
    assert len(launches) == 1
    abiss.write_text("(* version B *)")
    assert invoke(stage, run_dir / "new_abiss") == 0 and len(launches) == 2
    abiss.write_text("(* version A *)")
    req_path = prior / "one_loop_reg/regress_1l_request.json"
    atomic_json(req_path, {**read_json(req_path), "work_dir": "foreign-workdir"})
    assert invoke(stage, run_dir / "modified_request") == 0 and len(launches) == 3

    _round5_check_tarasov_requests_and_worker_read_order(tmp_path, bubble, monkeypatch)
    dispatches = []

    def amflow(job, *, cwd, env, **kw):
        req = read_json(Path(env["HEP_AMF2_REQUEST"]))
        dispatches.append((req["config"]["blackbox_rank"], req["request_digest"], cwd, job))
        values = cwd / "amflow2_values.wl"
        _pack(values, "fam", req["numeric_identity"], req["ordered_masters"])
        digest = tlp.sha256_file(values)
        atomic_json(cwd / "amflow2_report.json", dict(passed=True, request_digest=req["request_digest"],
                    request_file_sha256=tlp.sha256_file(Path(env["HEP_AMF2_REQUEST"])),
                    values_wl_sha256=digest, outputs_sha256={str(values): digest}))

    _runner(monkeypatch, a, amflow)
    monkeypatch.setattr(a, "verify_strict_cpp_desolver_evidence", lambda *args, **kw: {"verified": True})
    for rank in (3, 5, 3):
        cfg = a.Amflow2GoldenConfig(blackbox_rank=rank, n_threads=1, prune_scratch_after_validation=False)
        assert a.evaluate_family_amflow2(tmp_path, bubble, cfg, cpu_ids=[0], allow_resume_skip=False)["passed"]
    first, changed, repeat = dispatches
    assert first == repeat and (first[0], changed[0]) == (3, 5)
    assert all(x != y for x, y in zip(first[1:], changed[1:]))


def _round5_check_tarasov_requests_and_worker_read_order(tmp_path, bubble, monkeypatch):
    from hep_agent import dim_shift as ds

    base, kira, reference = (tmp_path / n for n in ("base.wl", "rules.m", "reference.wl"))
    _pack(base, "fam", a.compute_family_numeric_identity(bubble), bubble.active_masters(4))
    kira.write_text("{fam[2,1]->fam[1,1],fam[1,2]->fam[1,1]}")
    reference.write_text("{}")
    modes = []

    def worker(job, *, env, cwd, **kw):
        req = read_json(Path(env["HEP_DSHIFT_REQUEST"]))
        modes.append(req["mode"])
        assert req["kira_target_sha256"] == tlp.sha256_file(Path(req["kira_rules_path"]))
        assert req["u_terms_sha256"] == tlp.sha256_file(Path(req["tarasov_u_terms_path"]))
        matrix = Path(req["matrices_cache_wl_path"])
        report = dict(passed=True, request_sha256=req["request_sha256"])
        if req["mode"] == "k_shift_only":
            matrix.write_text("<||>")
            digest = tlp.sha256_file(matrix)
            report.update(matrices_cache_sha256=digest, outputs_sha256={str(matrix): digest})
        else:
            assert req["matrices_cache_sha256"] == tlp.sha256_file(matrix)
            assert req["reference_bc_sha256_by_d0"] == {"6": tlp.sha256_file(reference)}
            # Stop after capturing the dispatched apply request.
            report.update(passed=False, error="integration test completed request capture")
        atomic_json(Path(env["HEP_DSHIFT_REPORT_PATH"]), report)

    _runner(monkeypatch, ds, worker)
    probe = ds.probe_family_k_shift(tmp_path, bubble, target_d0s=(6,), existing_kira_rules_path=kira, cpu_ids=[0])
    assert probe.passed
    ds.apply_tarasov_dimension_shift(tmp_path, bubble, probe, base, reference_bc_by_d0={6: reference}, cpu_ids=[0])
    assert modes == ["k_shift_only", "apply"]
    wl = _wl("two_loop_engine/tarasov_dshift_generic.wls")
    for var, digest, load in (("kiraRulesPath", "kira_target_sha256", "loadIsolatedWL[kiraRulesPath"),
                              ("uTermsPath", "u_terms_sha256", "readRawJSON[uTermsPath")):
        guard = f'verifyInputFileHash[{var},Lookup[req,"{digest}"'
        assert wl.index(guard) < wl.index("Get[matCachePath]") < wl.rindex(guard) < wl.index(load)
    assert wl.index('verifyInputFileHash[matCachePath,Lookup[req,"matrices_cache_sha256"') < wl.index("Get[matCachePath]")
    assert wl.index('"reference_bc_sha256_by_d0"') < wl.index("verifyInputFileHash[refPath,expRefSha") < wl.index("loadIsolatedWL[refPath]")
    assert "fileSha256[path]" in wl[wl.index("verifyInputFileHash[path_String"):wl.index("decTokenToRationalStr[")]


@pytest.mark.parametrize("fault", ["wrong_hash", "missing_file", "appeared", "malformed_hash", "valid"])
def test_round5_blocker3_native_tarasov_hash_guard(tmp_path, round4_wolfram, fault):
    source = (tlp.REPO_ROOT / "fixtures/two_loop_engine/tarasov_dshift_generic.wls").read_text()
    guard = source[source.index("fileSha256[p_String]"):source.index("decTokenToRationalStr[")]
    path = tmp_path / "secondary.wl"
    path.write_text("1/3")
    expected = tlp.sha256_file(path).upper()
    if fault == "wrong_hash":
        path.write_text("2/3")
    elif fault == "missing_file":
        path.unlink()
    elif fault == "appeared":
        expected = "MISSING:" + str(path)
    elif fault == "malformed_hash":
        expected = "invalid"
    script = tmp_path / "guard.wls"
    script.write_text('failOut[msg_String] := (Print[msg]; Exit[2]);\n' + guard +
                      f'verifyInputFileHash[{json.dumps(str(path))},{json.dumps(expected)},"reference"]; Exit[0];')
    assert round4_wolfram(script)["exit_code"] == (0 if fault == "valid" else 2)


def test_round5_blocker4_transport_asymmetric_u_and_auxiliary_d4_basis(bubble):
    basis = ((1, 1),)
    target, base = {"s": "10", "t": "-3"}, {"s": "8", "t": "-3"}
    rules = {"p1^2": "0", "p2^2": "0", "p3^2": "2", "p4^2": "2",
             "(p1+p2)^2": "s", "(p1-p3)^2": "t"}
    card = replace(bubble, external_momenta=("p1", "p2", "p3"), momentum_conservation={"p4": "p1+p2-p3"},
                   kinematic_point=target, scalar_product_rules=rules, scaling_by_d0={4: ("u",)})
    solver = replace(card, scaling_by_d0={4: ("4-s-t",)})
    leg = a.KinematicTransportLeg(var="s", start="8", end="10", fixed={"t": "-3"})

    def verify(eff=solver, identity=card, start=base, card_start=base, masters=basis):
        return a._verify_transport_card_spec_equivalence(eff, identity, d0=4, ordered_masters=masters,
                   base_point=start, card_base_point=card_start, transport_legs=[leg])

    full_base = {**base, "u": "-1"}
    full_target = {**target, "u": "-3"}
    assert verify(card_start=full_base) == full_base
    assert verify(identity=replace(card, kinematic_point=full_target)) == full_base
    assert verify(eff=replace(solver, kinematic_point=full_target)) == base
    assert verify(start=full_base) == base
    redundant = replace(card, scalar_product_rules={**rules, "(p1-p4)^2": "u"})
    assert verify(identity=redundant) == base
    for bad in (dict(start={**base, "u": "0"}), dict(card_start={**base, "u": "0"}),
                dict(eff=replace(solver, kinematic_point={**target, "u": "0"})),
                dict(identity=replace(card, kinematic_point={**target, "u": "0"}))):
        with pytest.raises(a.NumericIdentityMismatchError, match="Off-manifold"):
            verify(**bad)
    with pytest.raises(a.NumericIdentityMismatchError, match="scalar products"):
        verify(identity=replace(card, scalar_product_rules={**rules, "(p1+p2)^2": "2*s-10"}))
    raw = replace(card, dimension_channels_active=(6,), masters_by_d0={6: basis}, scaling_by_d0={})
    certified = replace(raw, masters_by_d0={4: basis, 6: basis})
    for channels in ((6,), (4, 6)):
        assert verify(eff=replace(certified, dimension_channels_active=channels), identity=raw) == base
    for eff, requested in ((raw, basis), (certified, ((2, 1),)), (replace(certified, dimension_channels_active=(4,)), basis)):
        with pytest.raises(a.NumericIdentityMismatchError, match="masters|dimension"):
            verify(eff=eff, identity=raw, masters=requested)


def _round5_shifted_pack(path, bubble, case):
    basis = bubble.active_masters(4)
    ids = {d: a.compute_family_numeric_identity(bubble, d0=d, ordered_masters=basis) for d in (4, 6)}
    outer = 4 if case in {"same_d0_conflict", "foreign_family", "wrong_dimension"} else 6
    fid = "other" if case == "foreign_family" else "fam"
    inner_dim = 6 if case == "wrong_dimension" else 4
    inner_id = ids[6] if case in {"same_d0_conflict", "wrong_channel_id"} else ids[4]
    def entry(d, family, identity, coefficient):
        return (f'<|"d0"->{d},"family_id"->"{family}","numeric_identity"->"{identity}",'
                f'"max_laurent_pow"->2,"canonical_rules"->{{CanonInt["fam",{{1,1}}]->{coefficient}}}|>')
    four = entry(inner_dim, fid, inner_id, 4)
    six = entry(6, "fam", ids[6], 6)
    if case == "missing_inner_id":
        four = four.replace(f'"numeric_identity"->"{inner_id}",', "")
    top_rules = '{}' if case == "empty_outer" else '{CanonInt["fam",{1,1}]->99}'
    path.write_text(f'<|"schema_version"->1,"d0"->{outer},"family_id"->"fam","numeric_identity"->"{ids[outer]}",'
                    f'"canonical_rules"->{top_rules},"shifted_by_d0"-><|"4"->{four},"6"->{six}|>|>')
    return ids


@pytest.mark.parametrize("case,error", [
    ("valid", None), ("empty_outer", None), ("same_d0_conflict", "numeric_identity"),
    ("wrong_channel_id", "numeric_identity"), ("foreign_family", "family_id"),
    ("wrong_dimension", "dimension"), ("missing_inner_id", "numeric_identity"),
])
def test_round5_blocker5_nested_shifted_by_d0_numeric_identity_verified(tmp_path, bubble, monkeypatch, case, error):
    path = tmp_path / "multi.wl"
    ids = _round5_shifted_pack(path, bubble, case)
    family = _assembly_input(path, bubble, [(1, 1)], ids[4])
    family = replace(family, mi_values_by_d0={d: str(path) for d in ids}, expected_numeric_identity_by_d0=ids,
                     ordered_masters_by_d0={d: [[1, 1]] for d in ids})
    for d, nid in ids.items():
        voucher = dict(passed=True, d0=d, numeric_identity=nid, family_id="fam", ordered_masters=[[1, 1]],
                       precision_goal=80, max_laurent_pow=2, values_wl_path=str(path))
        _refresh_digest(path, voucher)
        atomic_json(tmp_path / f"completion_d{d}.json", voucher)

    def verify(d):
        meta = a._inspect_values_wl_metadata(path)
        a._verify_values_wl_against_expectation(meta, expected_d0=d, expected_numeric_identity=ids[d],
                expected_family_id="fam", expected_ordered_masters=[(1, 1)], min_precision_goal=80)

    if error:
        if case in ("same_d0_conflict", "foreign_family", "wrong_dimension"):
            with pytest.raises(ValueError, match=error):
                a._inspect_values_wl_metadata(path)
        with pytest.raises(ValueError, match=error):
            verify(4)
        with pytest.raises(a.NumericIdentityMismatchError, match=error):
            _assemble(tmp_path, monkeypatch, [family])
    else:
        for d in ids:
            verify(d)
        assert _assemble(tmp_path, monkeypatch, [family])["passed"]
        request, = (tmp_path / "runs").glob("*/series_assemble_request.json")
        row, = read_json(request)["families"]
        assert row["expected_numeric_identity_by_d0"] == {str(d): nid for d, nid in ids.items()}
    wl = _wl("two_loop_engine/series_assemble_generic.wls")
    assert 'Lookup[Lookup[f,"expected_numeric_identity_by_d0",<||>],ToString[d0],""]' in wl
    loader = wl[wl.index("loadMIValueFile[path_String"):wl.index("validateKiraRHS[rhs_")]
    assert loader.index('outerAssoc["family_id"]') < loader.index('raw=raw["shifted_by_d0"]')
    assert loader.index('!MemberQ[allowedNids,raw["numeric_identity"]]') < loader.index("rulesSource=Which[")


@pytest.mark.parametrize("case,d,error", [
    ("valid", 4, None), ("valid", 6, None), ("same_d0_conflict", 4, "Conflicting outer"),
    ("foreign_family", 4, "Shifted MI family_id"), ("wrong_dimension", 4, "MI file D0 mismatch"),
    ("wrong_channel_id", 4, "Shifted MI numeric_identity"), ("missing_inner_id", 4, "missing inner numeric_identity"),
])
def test_round5_blocker5_native_selected_channel(tmp_path, bubble, round4_wolfram, case, d, error):
    path = tmp_path / "multi.wl"
    ids = _round5_shifted_pack(path, bubble, case)
    rules, contribution = tmp_path / "rules.m", tmp_path / "amplitude.m"
    rules.write_text("{fam[2,1]->fam[1,1]}")
    contribution.write_text("fam[2,1]")
    req, rep = tmp_path / "req.json", tmp_path / "rep.json"
    atomic_json(req, dict(active_d0s=[d], loop_order=1, output_max_pow=0, min_precision_goal=65,
                contributions_by_d0={str(d): [str(contribution)]}, families=[dict(family_id="fam", kira_topology="fam",
                kira_rules_path=str(rules), mi_values_by_d0={str(d): str(path)},
                expected_numeric_identity_by_d0={str(d): ids[d]})], apply_theorem2_legacy_mu_bridge=False))
    st = round4_wolfram(tlp.REPO_ROOT / "fixtures/two_loop_engine/series_assemble_generic.wls",
                       HEP_SERIES_ASM_REQ=str(req), HEP_SERIES_ASM_REP=str(rep))
    doc = read_json(rep)
    if error:
        assert st["exit_code"] == 2 and not doc["passed"] and error in doc["error"]
    else:
        assert st["exit_code"] == 0 and doc["passed"]
        finite, = (r for r in doc["assembled_laurent_series"] if r["eps_order"] == 0)
        assert complex(float(finite["re"]), float(finite["im"])) == pytest.approx(d)


def test_round5_blocker6_alt_gauge_comparator_requires_exact_alt_spec_sha256(
        round4_cli, stage6, process_card, monkeypatch):
    from test_two_loop_pipeline_ws3 import _synthetic_manifest_for

    cli, run_dir, invoke = round4_cli
    primary = process_card.with_overrides(physics_scheme={**process_card.physics_scheme.model_dump(), "quantum_gauge_xi": "2"})
    alt = primary.with_overrides(physics_scheme={**primary.physics_scheme.model_dump(), "quantum_gauge_xi": "1"})
    atomic_json(run_dir / "stage_1_discover_and_born/ws1_ir/canonical_diagrams_manifest.json",
                _synthetic_manifest_for(primary))
    for name in ("stage_3_two_loop_ir_and_pak_dedup/ws1_2l_ir/canonical_families.json",
                 "stage_4_kira_reduction/kira_families/kira_reduction_summary.json",
                 "stage_5_tarasov_and_amflow2/amflow2_tarasov_summary.json",
                 "stage_2_one_loop_and_ward_uv/extended_1l_and_ct/ws3_stage2_report.json"):
        path = run_dir / name
        path.parent.mkdir(parents=True, exist_ok=True)
        atomic_json(path, {})
    captured = []

    def stage6_entry(spec, manifest, stage2_doc, *args, **kwargs):
        captured.append(stage2_doc)
        return {"passed": True}

    # Patch only the CLI instance; the stage6 fixture runs the real orchestrator.
    monkeypatch.setattr(cli, "TwoLoopPipelineOrchestrator", lambda root: SimpleNamespace(
        check_resources_or_raise=lambda stage: FAKE_SNAP,
        run_stage6_assemble_and_verify=stage6_entry))
    artifact = run_dir / "alt_xi1_2l_comparator.json"
    comparator = dict(spec_id=alt.spec_id, spec_sha256=alt.spec_sha256(), quantum_gauge_xi="1",
                      mandelstam_point=alt.kinematics.mandelstam_point, i0_prescription=alt.physics_scheme.i0_prescription,
                      mixed_2l_ren_xi1_laurent={str(p): "0" for p in range(-4, 1)}, dropped_block_xi1_laurent={"0": "7"})
    atomic_json(artifact, comparator)
    merged = tlp._merge_alt_gauge_comparator(primary, {}, comparator, require_full_binding=True, comparator_path=artifact)
    assert invoke("assemble_and_verify", run_dir / "valid", primary) == 0
    assert captured == [merged]
    _, assemble = stage6
    l3 = assemble(spec=primary, stage2={**merged, "ct2_total_all_xi2_laurent": {0: "0"}})["l3_consistency"]
    assert l3["gauge_invariance_xi1_xi2"]["passed"]
    assert l3["alt_2l_comparator_sha256"] == tlp.sha256_file(artifact)
    assert l3["alt_2l_comparator_spec_sha256"] == alt.spec_sha256()
    for field, value in (("masses_GeV", {**alt.physics_scheme.masses_GeV, "mw": "4+I"}),
                         ("renormalization_scale_GeV", "372")):
        foreign = alt.with_overrides(physics_scheme={**alt.physics_scheme.model_dump(), field: value})
        assert foreign.spec_sha256() != alt.spec_sha256()
        for sha in (foreign.spec_sha256(), "", None):
            bad = {**comparator, field: foreign.physics_scheme.model_dump(mode="json")[field]}
            if sha is None:
                del bad["spec_sha256"]
            else:
                bad["spec_sha256"] = sha
            atomic_json(artifact, bad)
            with pytest.raises(ValueError, match="spec_sha256"):
                tlp._merge_alt_gauge_comparator(primary, {}, bad, require_full_binding=True, comparator_path=artifact)
            with pytest.raises(ValueError, match="spec_sha256"):
                invoke("assemble_and_verify", run_dir / "rejected", primary)
    assert len(captured) == 1


def test_round6_blocker1_historical_stage4_row_without_fingerprint_verified(
        tmp_path, bubble, process_card, stage6, round4_cli):
    from test_two_loop_pipeline_ws3 import _synthetic_manifest_for

    cli, run_dir, _ = round4_cli
    orch, assemble = stage6
    original = replace(bubble, propagators=(bubble.propagators[0], PropagatorDef("q1-p1", "mb")),
                       mass_values={"mb": "209/50"}, kinematic_point=dict(process_card.kinematics.mandelstam_point))
    foreign = replace(original, mass_values={"mb": "15"})
    scheme = process_card.physics_scheme.model_dump()
    spec = process_card.with_overrides(physics_scheme={**scheme, "masses_GeV": {**(scheme["masses_GeV"] or {}), "mb": "15"}})
    atomic_json(run_dir / "stage_1_discover_and_born/ws1_ir/canonical_diagrams_manifest.json", _synthetic_manifest_for(spec))
    ir = tmp_path / "ir"
    ir.mkdir()
    atomic_json(ir / "canonical_families.json", {"families": [foreign.to_dict()]})
    directory = tmp_path / "legacy-kira"
    rules = directory / "kira_target.m"
    row = dict(passed=True, kira_dir=str(directory), job_id="historical", kira_rules_path=str(rules),
               kira_topology="fam", active_masters=[[1, 1]], closure={"closed": True})
    summary = dict(passed=True, families={"fam": row})
    targets = tlp._collect_all_family_targets(original)

    def reject_foreign(message):
        with pytest.raises(ValueError, match=message):
            tlp._verify_stage4_rules(row, fam=foreign, all_targets=targets, root=tmp_path)
        with pytest.raises(ValueError, match=message):
            orch.run_stage5_tarasov_and_amflow2(CanonicalFamilyBundle((foreign,)), summary, tmp_path / "s5", n_threads=1)
        with pytest.raises(ValueError, match=message):
            assemble(spec=spec, stage4=summary)

    reject_foreign("historical Stage 4 provenance")
    staged = stage_kira_lowering_directory(directory, original, targets)
    rules.write_text("{fam[2,1]->43681/2500*fam[1,1]}")
    rules.with_name("masters").write_text("fam[1,1]")
    job = tmp_path / "jobs/historical"
    job.mkdir(parents=True)
    atomic_json(job / "spec.json", {"cwd": str(directory), "argv": ["kira", *staged["set_flags"], "jobs.yaml"]})
    atomic_json(job / "result.json", {"state": "SUCCEEDED", "exit_code": 0, "finished_at": time.time() + 1})
    assert "-smb2=43681/2500" in staged["set_flags"]
    with pytest.raises(ValueError, match="lacks job-bound Kira rules SHA-256"):
        tlp._verify_stage4_rules(row, fam=original, all_targets=targets, root=tmp_path)
    atomic_json(job / "stage4_kira_receipt.json", {"kira_rules_sha256": tlp.sha256_file(rules)})
    tlp._verify_stage4_rules(row, fam=original, all_targets=targets, root=tmp_path)
    reject_foreign("Historical Stage 4 .*mismatch")
    other = tmp_path / "jobs/later-writer"
    other.mkdir()
    atomic_json(other / "spec.json", {"cwd": str(directory), "argv": ["kira", "-smb2=225", "jobs.yaml"]})
    atomic_json(other / "launcher.json", {"launching": True})
    with pytest.raises(ValueError, match="multiple writer jobs"):
        tlp._verify_stage4_rules(row, fam=original, all_targets=targets, root=tmp_path)
    (other / "launcher.json").unlink()
    finished = read_json(job / "result.json")
    atomic_json(job / "result.json", {**finished, "finished_at": rules.stat().st_mtime - 10})
    with pytest.raises(ValueError, match="modified after job completion"):
        tlp._verify_stage4_rules(row, fam=original, all_targets=targets, root=tmp_path)
    atomic_json(job / "result.json", finished)

    task = "stage_4_kira_reduction"
    out = run_dir / task
    (out / "kira_families").mkdir(parents=True)
    atomic_json(out / "report.json", {"passed": True, "spec_id": spec.spec_id})
    atomic_json(out / "kira_families/kira_reduction_summary.json", summary)
    cards = run_dir / "stage_3_two_loop_ir_and_pak_dedup/ws1_2l_ir"
    cards.mkdir(parents=True)
    atomic_json(cards / "canonical_families.json", {"families": [foreign.to_dict()]})
    with pytest.raises(ValueError, match="requested process spec"):
        cli._latest_stage_dir(run_dir, task, spec=spec)
    matching = spec.with_overrides(physics_scheme={**scheme, "masses_GeV": {**(scheme["masses_GeV"] or {}), "mb": "209/50"}})
    atomic_json(cards / "canonical_families.json", {"families": [original.to_dict()]})
    assert cli._latest_stage_dir(run_dir, task, spec=matching) == out

    data = tlp.REPO_ROOT / "runtime/tmp/swarm_probes_gemini/b/data"
    if data.is_dir():
        fid = "fam_BOX_A1_132_mb_9a956b12"
        archived = read_json(data / "kira_reduction_summary.json")["families"][fid]
        assert {"stage4_input_fingerprint", "set_flags", "rules_sha256"}.isdisjoint(archived)
        archive = CanonicalFamilyBundle.from_files(data / "canonical_families.json", data / "canonical_targets.json")
        card = archive.family_map()[fid]
        assert card.mass_values["mb"] == "209/50"
        changed = replace(card, mass_values={**card.mass_values, "mb": "15"})
        archived_targets = tlp._collect_all_family_targets(card, archive.targets_metadata)
        with pytest.raises(ValueError, match="Stage 4"):
            tlp._verify_stage4_rules(archived, fam=changed, root=tmp_path, all_targets=archived_targets)
        # Recreate the historical inputs under tmp_path even on hosts without the production mount.
        local = tmp_path / "archived-kira"
        staged = stage_kira_lowering_directory(local, card, archived_targets)
        archived_job = tmp_path / "jobs" / archived["job_id"]
        archived_job.mkdir()
        atomic_json(archived_job / "spec.json", {"cwd": str(local), "argv": ["kira", *staged["set_flags"], "jobs.yaml"]})
        local_rules = local / "kira_target.m"
        def integral(indices):
            return archived["kira_topology"] + "[" + ",".join(map(str, indices)) + "]"

        basis = [integral(indices) for indices in archived["active_masters"]]
        local_rules.with_name("masters").write_text("\n".join(basis))
        reduced = [integral(target) for target in archived_targets if integral(target) not in basis]
        local_rules.write_text("{" + ",".join(lhs + "->" + "+".join(basis) for lhs in reduced) + "}")
        atomic_json(archived_job / "result.json", {"state": "SUCCEEDED", "exit_code": 0, "finished_at": time.time() + 1})
        local_row = {**archived, "kira_dir": str(local), "kira_rules_path": str(local_rules)}
        with pytest.raises(ValueError, match="lacks job-bound Kira rules SHA-256"):
            tlp._verify_stage4_rules(local_row, fam=card, root=tmp_path, all_targets=archived_targets)
        local_row["kira_rules_sha256"] = tlp.sha256_file(local_rules)
        tlp._verify_stage4_rules(local_row, fam=card, root=tmp_path, all_targets=archived_targets)
        with pytest.raises(ValueError, match="Historical Stage 4 .*mismatch"):
            tlp._verify_stage4_rules(local_row, fam=changed, root=tmp_path, all_targets=archived_targets)


def test_round6_blocker2_stage4_revision_isolates_workdir_and_reaps_orphan_child(tmp_path, bubble, stage6, monkeypatch):
    import os
    import signal
    import subprocess
    import sys
    from hep_agent.runner import JobRunner, _process_identity

    orch, _ = stage6
    calls = []
    # Integration fixture: only the interrupted Kira executable is replaced.
    # The retry uses JobRunner.status and the real process-group termination path.
    sleeper = "import time; time.sleep(120)"
    child = subprocess.Popen([sys.executable, "-c",
        "import subprocess,sys,time; p=subprocess.Popen([sys.executable,'-c',sys.argv[1]]); "
        "print(p.pid, flush=True); time.sleep(120)", sleeper], stdout=subprocess.PIPE, text=True, start_new_session=True)
    try:
        descendant = int(child.stdout.readline())
        assert os.getpgid(descendant) == child.pid
        class InterruptedKira(JobRunner):
            def submit(self, job_id, *, cwd, argv, env, **kw):
                calls.append((job_id, cwd))
                job = self.workspace.directory(Path("jobs") / job_id)
                atomic_json(job / "spec.json", dict(argv=argv, cwd=str(cwd), env=env, job_id=job_id))
                if len(calls) == 1:
                    (cwd / "results").mkdir(exist_ok=True)
                    (cwd / "results/original-marker").write_text("revision zero")
                    stamp = _process_identity(child.pid)
                    assert stamp and stamp != "alive"
                    atomic_json(job / "status.json", dict(state="RUNNING", worker_pid=dead_pid, worker_start_ticks="gone",
                                                          child_pid=child.pid, child_start_ticks=stamp))
                    raise ConnectionError("interrupted while Kira child was live")
                assert child.wait(timeout=3) in (-signal.SIGTERM, -signal.SIGKILL)
                assert _process_identity(descendant) is None
                dest = cwd / "results/fam"
                dest.mkdir(parents=True)
                (dest / "masters").write_text("fam[1,1]")
                (dest / "kira_target.m").write_text("{fam[2,1]->4*fam[1,1]}")
                atomic_json(job / "result.json", dict(state="SUCCEEDED", exit_code=0))

        monkeypatch.setattr(tlp, "JobRunner", InterruptedKira)
        # Use a reaped process's actual PID for the missing worker.
        with subprocess.Popen([sys.executable, "-c", "pass"]) as worker:
            dead_pid = worker.pid
            assert worker.wait(timeout=5) == 0
        def reduce():
            return orch.run_stage4_sharded_kira_reduction(CanonicalFamilyBundle((bubble,)), {}, tmp_path / "s4", threads=1)

        with pytest.raises(ConnectionError, match="interrupted"):
            reduce()
        assert child.poll() is None
        result = reduce()
        (initial, family_dir), (retry, revision) = calls
        row = result["families"]["fam"]
        assert result["passed"] and retry == initial + "-r1" and row["job_id"] == retry
        assert revision == Path(row["kira_dir"]) == family_dir / "revisions/rev_1"
        assert (family_dir / "results/original-marker").read_text() == "revision zero"
        assert family_dir.name == "fp_" + row["stage4_input_fingerprint"][:16]
        published = family_dir.parent / "published" / row["stage4_input_fingerprint"][:16]
        assert Path(row["kira_rules_path"]) == published / "kira_target.m"
        assert read_json(published / "completion.json")["kira_rules_sha256"] == tlp.sha256_file(revision / "results/fam/kira_target.m")
        assert tlp.sha256_file(published / "kira_target.m") == row["kira_rules_sha256"]
    finally:
        try:
            os.killpg(child.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        child.wait(timeout=5)
        child.stdout.close()


def _round6_deeper_apply(root, bubble, monkeypatch, kernel=None):
    from hep_agent import dim_shift as ds

    # Exact one-master integration fixture. Both raised rows reduce to the same master.
    rules = root / "kira.m"
    rules.write_text("{fam[2,1]->fam[1,1],fam[1,2]->fam[1,1]}")
    base = root / "base.wl"
    _pack(base, "fam", a.compute_family_numeric_identity(bubble), [[1, 1]], depth=8)
    corrupt = False

    def worker(job, *, argv, env, cwd, **kw):
        req = read_json(Path(env["HEP_DSHIFT_REQUEST"]))
        report = Path(env["HEP_DSHIFT_REPORT_PATH"])
        if kernel is not None:
            status = kernel(Path(argv[-1]), job=job, **env)
            assert status["exit_code"] == 0, read_json(report) if report.exists() else status
            return
        # Synthetic worker for host-side request identity and post-run mutation detection.
        matrix = Path(req["matrices_cache_wl_path"])
        doc = dict(passed=True, request_sha256=req["request_sha256"], matrix_series_depth=req["matrix_series_depth"])
        if req["mode"] == "k_shift_only":
            matrix.write_text("probe depth 24")
            sha = tlp.sha256_file(matrix)
            doc.update(matrices_cache_sha256=sha, outputs_sha256={str(matrix): sha})
        else:
            assert req["matrix_series_depth"] == 25 and req["matrices_cache_sha256"] == tlp.sha256_file(matrix)
            rebuilt = cwd / "rebuilt_tarasov_matrices_d25.wl"
            rebuilt.write_text("apply depth 25")
            values = cwd / "shifted_values_d6.wl"
            values.write_text('<|"d0"->6,"canonical_rules"->{CanonInt["fam",{1,1}]->1/3}|>')
            sha = tlp.sha256_file(values)
            doc.update(matrices_cache_sha256=tlp.sha256_file(matrix), rebuilt_matrices_cache_wl_path=str(rebuilt),
                       rebuilt_matrices_cache_sha256=tlp.sha256_file(rebuilt), shifted_files_by_d0={"6": str(values)},
                       shifted_files_sha256_by_d0={"6": sha}, outputs_sha256={str(values): sha})
            if corrupt:
                matrix.write_text("unexpected overwrite")
        atomic_json(report, doc)

    _runner(monkeypatch, ds, worker)
    probe = ds.probe_family_k_shift(root, bubble, existing_kira_rules_path=rules, target_d0s=(6,),
                                    matrix_series_depth=24, cpu_ids=[0])
    assert probe.passed and probe.matrix_series_depth == 24
    matrix = Path(probe.matrices_cache_wl_path)
    original, digest = matrix.read_bytes(), tlp.sha256_file(matrix)

    def apply():
        return ds.apply_tarasov_dimension_shift(root, bubble, probe, base, matrix_series_depth=25,
                                                output_precision_goal=70, cpu_ids=[0])

    first = apply()
    assert first["passed"], first
    repeated = apply()
    assert repeated["passed"], repeated
    assert first["request_sha256"] == repeated["request_sha256"]
    assert first["apply_job_id"] == repeated["apply_job_id"]
    for doc in (first, repeated):
        assert doc["matrix_series_depth"] == 25
        apply_dir = Path(doc["shifted_files_by_d0"]["6"]).parent
        rebuilt = Path(doc["rebuilt_matrices_cache_wl_path"])
        assert rebuilt == apply_dir / "rebuilt_tarasov_matrices_d25.wl" and rebuilt != matrix
        assert doc["rebuilt_matrices_cache_sha256"] == tlp.sha256_file(rebuilt)
        assert doc["matrices_cache_sha256"] == digest
    assert matrix.read_bytes() == original and tlp.sha256_file(matrix) == digest
    if kernel is None:
        corrupt = True
        rejected = apply()
        assert not rejected["passed"] and "Input dependency mutated" in rejected["error"]


def _write_amflow_test_report(request, hash_mode="valid"):
    cwd = request.parent
    req = read_json(request)
    values = cwd / "amflow2_values.wl"
    cfg = req["config"]
    _pack(values, req["family_id"], req["numeric_identity"], req["ordered_masters"],
          precision=cfg["precision_goal"], depth=cfg["eps_order"] - 2 * len(req["loop_momenta"]))
    sha = tlp.sha256_file(values)
    doc = dict(passed=True, request_digest=req["request_digest"], request_sha256=req["request_digest"],
               values_wl_sha256=sha, outputs_sha256={str(values): sha})
    if hash_mode != "missing":
        doc["request_file_sha256"] = tlp.sha256_file(request) if hash_mode == "valid" else "0" * 64
    atomic_json(cwd / "amflow2_report.json", doc)


def _round6_amflow_worker(monkeypatch, hash_mode="valid"):
    def worker(job, *, env, **kw):
        _write_amflow_test_report(Path(env["HEP_AMF2_REQUEST"]), hash_mode)

    _runner(monkeypatch, a, worker)
    monkeypatch.setattr(a, "verify_strict_cpp_desolver_evidence", lambda *args, **kw: {"verified": True})


def test_round6_blocker3_tarasov_deeper_apply_immutability_abiss_common_wl_and_amflow_req_sha(
        tmp_path, bubble, monkeypatch, process_card):
    from hep_agent.backends.abiss.backend import AbissBackend, SCRIPT_COMMON_WL, verify_1loop_regression_replay

    _round6_deeper_apply(tmp_path, bubble, monkeypatch)
    wl = _wl("two_loop_engine/tarasov_dshift_generic.wls")
    apply_tail = wl[wl.index('report["mode"]="apply"'):]
    assert "persistMatrixCacheAtomically[matBundle,rebuiltMatPath]" in apply_tail
    assert "persistMatrixCacheAtomically[matBundle]" not in apply_tail
    amflow = _wl("two_loop_engine/amflow2_batch_and_transport.wls")
    assert amflow.index("ReadByteArray[reqPath]") < amflow.index('Hash[reqBytes,"SHA256"]') < amflow.index(
        'ImportByteArray[reqBytes,"RawJSON"]')

    backend = AbissBackend(tmp_path)
    common = tmp_path / SCRIPT_COMMON_WL
    common.parent.mkdir(parents=True, exist_ok=True)
    common.write_text("(* original *)")
    tool = tmp_path / "fixture.m"
    tool.write_text("{}")
    monkeypatch.setattr(backend, "_resolve_abiss_m", lambda: tool)
    monkeypatch.setattr(backend, "_resolve_amflow_tools", lambda: {"amflow_m": str(tool)})
    manifest = tmp_path / "manifest.json"
    metadata = dict(spec_id=process_card.spec_id, spec_sha256=process_card.spec_sha256(),
                    quantum_gauge_xi=process_card.physics_scheme.quantum_gauge_xi)
    atomic_json(manifest, metadata)
    discovery = SimpleNamespace(manifest=metadata, manifest_path=manifest, manifest_sha256=tlp.sha256_file(manifest),
                                backend_stage_dir=tmp_path)
    (tmp_path / "discovery_stage.m").write_text("{}")

    def regression(*, job_id, env_extra, **kw):
        req = read_json(Path(env_extra["HEP_WS1_REG1L_REQ"]))
        atomic_json(Path(env_extra["HEP_WS1_REG1L_REP"]), dict(passed=True, request_sha256=req["request_sha256"],
                    spec_id=process_card.spec_id, spec_sha256=process_card.spec_sha256()))
        return dict(state="SUCCEEDED", job_id=job_id)

    monkeypatch.setattr(backend, "_run_wolfram_job", regression)
    out = tmp_path / "regression"
    report = backend.run_1loop_uv_and_gauge_regression(process_card, discovery, out)
    request = read_json(out / "regress_1l_request.json")
    assert request["input_digests"][str(common.resolve())] == request["common_wl_sha256"] == tlp.sha256_file(common)
    assert verify_1loop_regression_replay(backend, tmp_path, process_card, request, report, manifest)
    common.write_text("(* changed *)")
    assert not verify_1loop_regression_replay(backend, tmp_path, process_card, request, report, manifest)

    for mode in ("valid", "missing", "mismatch"):
        _round6_amflow_worker(monkeypatch, mode)
        result = a.evaluate_family_amflow2(tmp_path / mode, bubble, a.Amflow2GoldenConfig(n_threads=1),
                                           cpu_ids=[0], allow_resume_skip=False)
        assert result["passed"] is (mode == "valid")


def test_round6_blocker3_native_deeper_apply(tmp_path, bubble, monkeypatch, round4_wolfram):
    _round6_deeper_apply(tmp_path, bubble, monkeypatch, kernel=round4_wolfram)


def test_round6_blocker3_native_amflow_hashes_imported_request_bytes(tmp_path, round4_wolfram):
    boundary = tmp_path / "unsigned.wl"
    boundary.write_text("{}")
    req = tmp_path / "request.json"
    doc = dict(base_values_wl_path=str(boundary), request_file_sha256="0" * 64)
    hashes = []
    for indent in (1, 4):
        req.write_bytes((json.dumps(doc, indent=indent) + "\n").encode())
        status = round4_wolfram(tlp.REPO_ROOT / "fixtures/two_loop_engine/amflow2_batch_and_transport.wls",
                                job=f"round6-amflow-{indent}", HEP_AMF2_REQUEST=str(req), HEP_AMF2_OUT=str(tmp_path))
        rep = read_json(tmp_path / "amflow2_report.json")
        assert status["exit_code"] == 2 and "boundary SHA256" in rep["error"]
        assert rep["request_file_sha256"] == tlp.sha256_file(req)
        hashes.append(rep["request_file_sha256"])
    assert hashes[0] != hashes[1]


@pytest.mark.parametrize("channels", [(4,), (4, 6), (6,), (4, 6, 8)])
def test_round6_blocker4_stage5_u_in_scaling_and_d4_d6_request_rebuild(tmp_path, bubble, monkeypatch, channels):
    import re
    from sympy import simplify, symbols

    basis = bubble.active_masters(4)
    target = {"s": "10", "t": "-3"}
    base = {"s": "8", "t": "-3", "u": "-1"}
    # The four external virtualities are 0, 0, 2, 2. Hence u=4-s-t along the leg.
    card = replace(bubble, external_momenta=("p1", "p2", "p3"), momentum_conservation={"p4": "p1+p2-p3"},
                   scalar_product_rules={"p1^2": "0", "p2^2": "0", "p3^2": "2", "p4^2": "2",
                                         "(p1+p2)^2": "s", "(p1-p3)^2": "t"},
                   kinematic_point=target, dimension_channels_active=channels,
                   masters_by_d0={ch: basis for ch in channels}, scaling_by_d0={4: ("u",)})
    nid = a.compute_family_numeric_identity(card, d0=4, ordered_masters=basis)
    _round6_amflow_worker(monkeypatch)
    if channels == (4,):
        orch = tlp.TwoLoopPipelineOrchestrator(tmp_path)
        monkeypatch.setattr(orch, "check_resources_or_raise", lambda stage: None)
        baseline = tmp_path / "base.json"
        atomic_json(baseline, {"passed": True, "kinematic_point": base})
        def dispatch(root, solver, cfg, **kw):
            assert solver.scaling_by_d0[4] != ("u",)
            assert kw["transport_card_spec"].scaling_by_d0 == card.scaling_by_d0
            assert kw["card_base_point"] == base and kw["target_point"] == target
            return a.evaluate_family_amflow2(root, solver, cfg, **kw)
        monkeypatch.setattr(tlp, "evaluate_family_amflow2", dispatch)
        result = orch.run_stage5_tarasov_and_amflow2(CanonicalFamilyBundle((card,)),
                     {"families": {"fam": {"active_masters": [[1, 1]]}}}, tmp_path / "stage5",
                     transport_from=baseline, n_threads=1)
        assert result["passed"], result
        assert result["numeric_identity_by_family_d4"]["fam"] == nid
    else:
        solver = replace(card, masters_by_d0={**card.masters_by_d0, 4: basis})
        result = a.evaluate_family_amflow2(tmp_path, solver, a.Amflow2GoldenConfig(n_threads=1),
                     mode="small_int_transport", transport_card_spec=card, base_point=base, target_point=target,
                     transport_legs=[a.KinematicTransportLeg(var="s", start="8", end="10", fixed={"t": "-3"})],
                     ordered_masters=basis, cpu_ids=[0])
        assert result["passed"] and result["numeric_identity"] == nid
    path, = (tmp_path / "runs").rglob("amflow2_request.json")
    req = read_json(path)
    voucher = read_json(path.with_name("completion.json"))
    assert req["numeric_identity"] == voucher["numeric_identity"] == nid
    assert req["kinematic_point"] == target and req["base_point"] == {"s": "8", "t": "-3"}
    assert req["card_base_point"] == base and req["transport_card_spec"]["scaling_by_d0"]["4"] == ["u"]
    scaling, = req["scaling"]
    s, t = symbols("s t")
    assert not re.search(r"\bu\b", scaling) and simplify(scaling) == 4 - s - t
    assert req["dimension_channels_active"] == list(channels) and req["solve_d0"] == 4
    if any(ch > 4 for ch in channels):
        assert req["auxiliary_d4_basis"] == [[1, 1]]
    restored, d0, masters = a._rebuild_spec_from_request_json(req, voucher, point_group=card.kinematic_point_group)
    assert (restored.to_dict(), d0, masters) == (req["transport_card_spec"], 4, [[1, 1]])
    assert restored.dimension_channels_active == channels and restored.scaling_by_d0 == card.scaling_by_d0
    if channels == (6,):
        bad = {**req, "full_active_masters": [], "auxiliary_d4_basis": [[2, 1]]}
        with pytest.raises(a.NumericIdentityMismatchError, match="basis"):
            a._rebuild_spec_from_request_json(bad, voucher, point_group=card.kinematic_point_group)


def _round6_legacy_assembly_inputs(root, bubble):
    fam = replace(bubble, scaling_by_d0={4: ("5",)})
    old, row = _legacy_record(root, fam)
    modern = a.compute_family_numeric_identity(fam)
    assert old != modern
    atomic_json(root / a.MI_INDEX_RELPATH, dict(schema=1, by_numeric_identity={old: row}, by_canonical_mi={}))
    assert a.migrate_mi_pool_index(root)["migrated_family_records"] == 1
    assert modern in read_json(root / a.MI_INDEX_RELPATH)["by_numeric_identity"]
    values = Path(row["values_wl_path"])
    assert a._inspect_values_wl_metadata(values)["embedded_numeric_identity"] == old
    assert read_json(values.with_name("completion.json"))["numeric_identity"] == old
    contrib = root / "contribution.m"
    contrib.write_text("3*fam[1,1]")
    return _assembly_input(values, fam, fam.active_masters(4), modern), old, modern, contrib


def test_round6_blocker5_verified_legacy_v1_embedded_identity_assembles_end_to_end(tmp_path, bubble, monkeypatch):
    family, old, new, contrib = _round6_legacy_assembly_inputs(tmp_path, bubble)
    assert _assemble(tmp_path, monkeypatch, [family], contributions=[contrib])["passed"]
    request, = (tmp_path / "runs").rglob("series_assemble_request.json")
    req = read_json(request)
    row, = req["families"]
    assert row["expected_numeric_identity_by_d0"] == {"4": new}
    assert row["authorized_numeric_identities_by_d0"] == {"4": sorted([old, new])}
    staged = row["mi_values_by_d0"]["4"]
    assert req["expected_input_sha256"][staged] == tlp.sha256_file(Path(family.mi_values_by_d0[4]))


def test_round6_blocker5_native_migrated_pack_and_foreign_identity(tmp_path, bubble, monkeypatch, round4_wolfram):
    from hep_agent import series_assembler as sa

    family, old, new, contrib = _round6_legacy_assembly_inputs(tmp_path, bubble)

    def native(job, *, argv, env, **kw):
        status = round4_wolfram(Path(argv[-1]), job=job, **env)
        assert status["exit_code"] == 0, read_json(Path(env["HEP_SERIES_ASM_REP"]))

    _runner(monkeypatch, sa, native)
    monkeypatch.setattr(a.ResourceGuard, "wait_until_safe", lambda *args, **kw: FAKE_SNAP)
    result = sa.run_wolfram_series_assembly(tmp_path, families=[family], contributions_by_d0={4: [contrib]},
                 active_d0s=(4,), loop_order=1, kinematics_and_couplings={}, require_numeric_identity=True, cpu_ids=[0])
    assert result["passed"], result
    finite, = (r for r in result["assembled_laurent_series"] if r["eps_order"] == 0)
    assert (float(finite["re"]), float(finite["im"])) == pytest.approx((1, 0))

    request, = (tmp_path / "runs").rglob("series_assemble_request.json")
    req = read_json(request)
    row, = req["families"]
    assert row["authorized_numeric_identities_by_d0"] == {"4": sorted([old, new])}
    foreign = tmp_path / "foreign.wl"
    _pack(foreign, "fam", "f" * 64, [(1, 1)])
    row["mi_values_by_d0"]["4"] = str(foreign)
    # Pin the foreign file's true bytes so rejection must come from its identity.
    req["expected_input_sha256"][str(foreign)] = tlp.sha256_file(foreign)
    req_path, rep_path = tmp_path / "foreign.json", tmp_path / "foreign-report.json"
    atomic_json(req_path, req)
    st = round4_wolfram(sa.GENERIC_SERIES_ASSEMBLE_WLS, job="round6-foreign-pack",
                        HEP_SERIES_ASM_REQ=str(req_path), HEP_SERIES_ASM_REP=str(rep_path))
    report = read_json(rep_path)
    assert st["exit_code"] == 2 and not report["passed"] and "MI numeric_identity mismatch" in report["error"]


def test_round6_blocker6_atomic_comparator_source_and_64hex_contributions_sha(
        tmp_path, round4_cli, stage6, process_card, monkeypatch):
    from test_two_loop_pipeline_ws3 import _synthetic_manifest_for

    cli, run_dir, invoke = round4_cli
    def gauge(xi):
        return process_card.with_overrides(physics_scheme={**process_card.physics_scheme.model_dump(), "quantum_gauge_xi": xi})
    primary, alt = gauge("2"), gauge("1")
    atomic_json(run_dir / "stage_1_discover_and_born/ws1_ir/canonical_diagrams_manifest.json", _synthetic_manifest_for(primary))
    for name in ("stage_3_two_loop_ir_and_pak_dedup/ws1_2l_ir/canonical_families.json",
                 "stage_4_kira_reduction/kira_families/kira_reduction_summary.json",
                 "stage_5_tarasov_and_amflow2/amflow2_tarasov_summary.json"):
        path = run_dir / name
        path.parent.mkdir(parents=True)
        atomic_json(path, {})
    binding = dict(spec_id=alt.spec_id, spec_sha256=alt.spec_sha256(), quantum_gauge_xi="1",
                   mandelstam_point=alt.kinematics.mandelstam_point, i0_prescription=alt.physics_scheme.i0_prescription)
    embedded = {**binding, "mixed_2l_ren_xi1_laurent": {"0": "8"}, "dropped_block_xi1_laurent": {"0": "7"}}
    s2 = run_dir / "stage_2_one_loop_and_ward_uv/extended_1l_and_ct/ws3_stage2_report.json"
    s2.parent.mkdir(parents=True)
    native_ct2 = {"0": "0"}
    embedded["ct2_total_all_xi1_laurent"] = {"0": "91"}
    atomic_json(s2, {"alt_2l_comparator": embedded, "ct2_total_all_xi1_laurent": native_ct2})
    contrib = run_dir / "contribution.m"
    contrib.write_text("0")
    digest = tlp.sha256_file(contrib)
    zeros = {str(i): "0" for i in range(-4, 1)}
    standalone = {**binding, "mixed_2l_ren_xi1_laurent": zeros, "contributions_path": contrib.name}
    artifact = run_dir / "alt_xi1_2l_comparator.json"
    captured = []
    def capture(spec, manifest, stage2_doc, *args, **kw):
        captured.append(stage2_doc)
        return {"passed": True}
    monkeypatch.setattr(cli, "TwoLoopPipelineOrchestrator", lambda root: SimpleNamespace(
        check_resources_or_raise=lambda stage: FAKE_SNAP, run_stage6_assemble_and_verify=capture))
    for bad in ("unverified", "", "1234", None, "0" * 64):
        atomic_json(artifact, {**standalone, "contributions_sha256": bad})
        with pytest.raises(ValueError, match="contributions_sha256"):
            invoke("assemble_and_verify", run_dir / "invalid", primary)
    atomic_json(artifact, {**binding, "bare_2l_xi1_laurent": zeros, "contributions_sha256": digest})
    with pytest.raises(ValueError, match="lacks referenced"):
        invoke("assemble_and_verify", run_dir / "unbacked", primary)
    assert not captured
    atomic_json(artifact, {**standalone, "contributions_sha256": digest})
    assert invoke("assemble_and_verify", run_dir / "valid", primary) == 0
    merged, = captured
    assert merged["mixed_2l_ren_xi1_laurent"] == zeros and "dropped_block_xi1_laurent" not in merged
    assert merged["ct2_total_all_xi1_laurent"] == native_ct2
    assert merged["alt_2l_comparator_sha256"] == tlp.sha256_file(artifact)
    _, assemble = stage6
    l3 = assemble(spec=primary, stage2={**merged, "ct2_total_all_xi2_laurent": {0: "0"}})["l3_consistency"]
    assert l3["alt_2l_comparator_contributions_sha256"] == digest
    assert l3["alt_2l_comparator_sha256"] == tlp.sha256_file(artifact)
    bare = tlp._merge_alt_gauge_comparator(primary, merged, {**binding, "bare_2l_xi1_laurent": zeros},
                                          require_full_binding=True)
    assert bare["ct2_total_all_xi1_laurent"] == native_ct2 and "mixed_2l_ren_xi1_laurent" not in bare
    contrib.write_text("changed")
    with pytest.raises(ValueError, match="contributions_sha256 mismatch"):
        assemble(spec=primary, stage2=merged)


def test_round7_blocker1_historical_single_writer_and_symbolic_kinematics_proof(tmp_path, bubble):
    finished = 1_700_000_000
    targets = [(1, 1), (2, 1)]

    def historical_row(card, name, coefficient, *, specialize):
        directory = tmp_path / name
        staged = stage_kira_lowering_directory(directory, card, targets)
        (directory / "jobs.yaml").write_text(tlp._stage4_job_cards(card, targets, has_pref=True)[0])
        rules = directory / "results/fam/kira_target.m"
        rules.parent.mkdir(parents=True)
        rules.with_name("masters").write_text("fam[1,1]")
        rules.write_text("{fam[2,1] -> " + coefficient + "*fam[1,1]}")
        os.utime(rules, (finished - 1, finished - 1))
        job = tmp_path / "jobs" / name
        job.mkdir(parents=True)
        flags = staged["set_flags"] if specialize else []
        atomic_json(job / "spec.json", {"cwd": str(directory), "argv": ["kira", *flags, "jobs.yaml"]})
        atomic_json(job / "result.json", {"state": "SUCCEEDED", "exit_code": 0,
                                          "started_at": finished - 10, "finished_at": finished})
        return {"kira_dir": str(directory), "job_id": name, "kira_rules_path": str(rules),
                "active_masters": [[1, 1]]}

    # Duplicate job IDs above the caller's workspace must never enter the writer audit.
    outer = tmp_path
    tmp_path = outer / "runtime/tmp/workspace"
    tmp_path.mkdir(parents=True)
    outside_job = outer / "jobs/bottom"
    outside_job.mkdir(parents=True)
    atomic_json(outside_job / "spec.json", {"cwd": str(tmp_path / "bottom"), "argv": ["kira", "jobs.yaml"]})

    def verify(row, card):
        tlp._verify_stage4_rules(row, fam=card, all_targets=targets, root=tmp_path)

    bottom = replace(bubble, propagators=(bubble.propagators[0], PropagatorDef("q1-p1", "mb")),
                     mass_values={"mb": "209/50"}, kinematic_point={"s": "10"})
    row = historical_row(bottom, "bottom", "43681/2500", specialize=True)
    assert "-smb2=43681/2500" in read_json(tmp_path / "jobs/bottom/spec.json")["argv"]
    with pytest.raises(ValueError, match="lacks job-bound Kira rules SHA-256"):
        verify(row, bottom)
    row["kira_rules_sha256"] = tlp.sha256_file(Path(row["kira_rules_path"]))
    parent = tmp_path / "jobs/orchestrator"
    parent.mkdir()
    atomic_json(parent / "spec.json", {"cwd": str(tmp_path), "argv": ["python", "two_loop_stage.py"]})
    atomic_json(parent / "launcher.json", {"worker_pid": 12345})
    verify(row, bottom)
    other = tmp_path / "jobs/another-point"
    other.mkdir()
    atomic_json(other / "spec.json", {"cwd": row["kira_dir"], "argv": ["kira", "-smb2=225", "jobs.yaml"]})
    atomic_json(other / "launcher.json", {"launching": True})
    with pytest.raises(ValueError, match="multiple writer jobs"):
        verify(row, bottom)
    (other / "launcher.json").unlink()
    rules = Path(row["kira_rules_path"])
    rules.write_text("{fam[2,1] -> 225*fam[1,1]}")
    os.utime(rules, (finished - 1, finished - 1))
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        verify(row, bottom)

    ten = replace(bubble, kinematic_point={"s": "10"})
    twenty = replace(ten, kinematic_point={"s": "20"})
    symbolic = historical_row(ten, "symbolic", "m2", specialize=False)
    atomic_json(tmp_path / "jobs/symbolic/stage4_kira_receipt.json",
                {"kira_rules_sha256": tlp.sha256_file(Path(symbolic["kira_rules_path"]))})
    detached = tmp_path / "portable.m"
    detached.write_bytes(Path(symbolic["kira_rules_path"]).read_bytes())
    assert read_json(tmp_path / "jobs/symbolic/spec.json")["argv"] == ["kira", "jobs.yaml"]
    for card in (ten, twenty):
        with pytest.raises(ValueError, match="lacks generating-input provenance"):
            verify({"kira_rules_path": str(detached)}, card)
        verify(symbolic, card)
    fixed = historical_row(ten, "fixed-s", "4", specialize=True)
    fixed["kira_rules_sha256"] = tlp.sha256_file(Path(fixed["kira_rules_path"]))
    verify(fixed, ten)
    with pytest.raises(ValueError, match="set_flags mismatch"):
        verify(fixed, twenty)
    cms = replace(bubble, propagators=(bubble.propagators[0], PropagatorDef("q1-p1", "mw")),
                  mass_values={"mw": "4 + I"}, kinematic_point={})
    planned, _, _ = tlp.plan_kira_lowering_inputs(cms, targets)
    assert planned["set_flags"] == []
    detached_row = {"kira_rules_path": str(detached), "set_flags": []}
    with pytest.raises(ValueError, match="Detached Stage 4 rule table lacks generating-input provenance"):
        verify(detached_row, cms)
    fp = tlp._kira_lowering_fingerprint(cms, planned["kira_topology"], 4)
    atomic_json(detached.with_name("kira_lowering_provenance.json"), {
        "schema_version": tlp.SCHEMA_KIRA_LOWERING_PROVENANCE, "kira_fingerprint": fp,
        "kira_fingerprint_sha256": tlp._stage4_digest(fp), "kira_target_sha256": tlp.sha256_file(detached),
    })
    verify(detached_row, cms)
    detached.write_text("{fam[2,1]->0}")
    with pytest.raises(ValueError, match="lacks generating-input provenance"):
        verify(detached_row, cms)


def _round7_worker_spawn(monkeypatch, execute):
    """Run a synthetic worker at the Popen boundary, keeping real JobRunner journals and reconnects."""
    from hep_agent import runner

    worker_pid = os.getpid() + 1_000_000
    identities = {os.getpid(): "test-submitter", worker_pid: "test-worker"}
    monkeypatch.setattr(runner, "_process_identity", identities.get)
    monkeypatch.setattr(runner.os, "sched_getaffinity", lambda pid: {0, 1}, raising=False)

    def spawn(argv, **kwargs):
        job = Path(argv[argv.index("--root") + 1]) / "jobs" / argv[argv.index("--job") + 1]
        execute(job, read_json(job / "spec.json"))
        atomic_json(job / "result.json", {"job_id": job.name, "state": "SUCCEEDED", "exit_code": 0})
        return SimpleNamespace(pid=worker_pid)

    monkeypatch.setattr(runner, "subprocess", SimpleNamespace(Popen=spawn, DEVNULL=runner.subprocess.DEVNULL))
    return identities


def test_round7_blocker2_stage4_revision0_fingerprint_isolated_across_masses(tmp_path, bubble, stage6, monkeypatch):
    from hep_agent import runner

    orch, _ = stage6
    launches = []
    marker_writes = []

    def journal(path, doc):
        atomic_json(path, doc)
        if path.name == "launcher.json":
            marker_writes.append((path.parent.name, dict(doc)))

    monkeypatch.setattr(runner, "atomic_json", journal)

    def finish(cwd, square):
        dest = cwd / "results/fam"
        dest.mkdir(parents=True)
        (dest / "masters").write_text("fam[1,1]")
        (dest / "kira_target.m").write_text(f"{{fam[2,1]->{square}*fam[1,1]}}")

    def worker(job, spec):
        cwd = Path(spec["cwd"])
        marker = read_json(job / "launcher.json")
        assert marker_writes[-1] == (job.name, marker)
        assert marker["launching"] is True and marker["submitter_pid"] == os.getpid()
        assert marker["submitter_start_ticks"] == "test-submitter" and marker["started_at"] > 0
        assert "worker_pid" not in marker and not (job / "status.json").exists()
        fingerprint = spec["env"]["HEP_STAGE4_FP"]
        assert cwd == tmp_path.resolve() / "shared/fam" / ("fp_" + fingerprint[:16])
        assert read_json(cwd / "stage4_working_job.json")["revision"] == 0
        launches.append((job, cwd, fingerprint))
        if len(launches) == 1:
            assert "-sm2=4" in spec["argv"]
            raise RuntimeError("submitter interrupted at spawn")
        assert "-sm2=9" in spec["argv"]
        finish(cwd, 9)

    identities = _round7_worker_spawn(monkeypatch, worker)

    def reduce(m):
        fam = replace(bubble, mass_values={"m": str(m)})
        summary = orch.run_stage4_sharded_kira_reduction(CanonicalFamilyBundle((fam,)), {}, "shared", threads=1)
        assert summary["passed"]
        return summary["families"]["fam"]

    with pytest.raises(RuntimeError, match="interrupted at spawn"):
        reduce(2)
    (first, first_cwd, first_fp), = launches
    reader = runner.JobRunner(tmp_path)
    assert reader.status(first.name)["state"] == "QUEUED"
    del identities[os.getpid()]
    assert reader.status(first.name)["state"] == "QUEUED"
    identities[os.getpid()] = "test-submitter"
    three = reduce(3)
    second, second_cwd, second_fp = launches[1]
    assert first_fp != second_fp and first_cwd != second_cwd
    assert second_cwd == Path(three["kira_exec_dir"]) and three["stage4_input_fingerprint"] == second_fp
    marker = read_json(second / "launcher.json")
    assert [jid for jid, _ in marker_writes] == [first.name, second.name, second.name]
    assert marker_writes[-1][1] == marker and marker["worker_start_ticks"] == identities[marker["worker_pid"]]

    # Let the delayed first child finish after the other point has published.
    finish(first_cwd, 4)
    atomic_json(first / "result.json", {"job_id": first.name, "state": "SUCCEEDED", "exit_code": 0})
    two = reduce(2)
    assert len(launches) == 2 and two["job_id"] == first.name and three["job_id"] == second.name
    for row, cwd, fingerprint, square in ((two, first_cwd, first_fp, 4), (three, second_cwd, second_fp, 9)):
        published = cwd.parent / "published" / fingerprint[:16] / "kira_target.m"
        assert Path(row["kira_rules_path"]) == published
        assert published.read_text() == (cwd / "results/fam/kira_target.m").read_text() == f"{{fam[2,1]->{square}*fam[1,1]}}"


@pytest.mark.parametrize("case", ["amflow", "tarasov", "rotation", "wolfram_path"])
def test_round7_blocker3_canonical_amflow_request_reconnect_and_tarasov_kira_reconnect(
        tmp_path, bubble, monkeypatch, case):
    from hep_agent import dim_shift as ds

    if case == "wolfram_path":
        source = _wl("two_loop_engine/tarasov_dshift_generic.wls")
        guard = source.index("FileNameSplit[DirectoryName[ExpandFileName[rebuiltMatPath]]]"
                             "=!=FileNameSplit[ExpandFileName[outDir]]")
        reject = source.index('failOut["Invalidapply-scopedrebuiltmatrixpath"]', guard)
        assert reject < source.index("persistMatrixCacheAtomically[matBundle,rebuiltMatPath]", reject)
        return

    monkeypatch.setattr(a.ResourceGuard, "check", lambda self: FAKE_SNAP)
    if case == "amflow":
        launches = []

        def amflow_worker(job, spec):
            request = Path(spec["env"]["HEP_AMF2_REQUEST"])
            launches.append((job.name, request))
            _write_amflow_test_report(request)

        _round7_worker_spawn(monkeypatch, amflow_worker)
        monkeypatch.setattr(a, "verify_strict_cpp_desolver_evidence", lambda *args, **kw: {"verified": True})
        cfg = a.Amflow2GoldenConfig(n_threads=1, prune_scratch_after_validation=False)

        def evaluate(config, point):
            return a.evaluate_family_amflow2(tmp_path, bubble, config, target_point=point,
                                             cpu_ids=list(range(config.n_threads)), allow_resume_skip=False)

        first = evaluate(cfg, {"s": "10", "t": "-3"})
        assert first["passed"] and not first["reused_checkpoint"]
        (job_id, request), = launches
        original = request.read_bytes()
        doc = json.loads(original)
        assert doc["kinematic_point"] == {"s": "10", "t": "-3"}
        assert doc["config"]["n_threads"] == 1 and "prune_scratch_after_validation" not in doc["config"]
        assert original == json.dumps(doc, ensure_ascii=False, indent=2, sort_keys=True).encode()
        digest = hashlib.sha256(original).hexdigest()
        os.utime(request, (1_700_000_000, 1_700_000_000))
        original_mtime = request.stat().st_mtime_ns

        monkeypatch.setattr(os, "sched_getaffinity", lambda pid: {1})
        replay = evaluate(replace(cfg, n_threads=2, prune_scratch_after_validation=True), {"t": "-3", "s": "10"})
        assert replay["passed"] and not replay["reused_checkpoint"]
        assert replay["config"]["n_threads"] == 2 and replay["config"]["prune_scratch_after_validation"]
        assert launches == [(job_id, request)] and first["job_id"] == replay["job_id"] == job_id
        assert request.read_bytes() == original and request.stat().st_mtime_ns == original_mtime
        assert first["wolfram_report"]["request_file_sha256"] == replay["wolfram_report"]["request_file_sha256"] == digest
        return

    kira_jobs, probe_jobs = [], []
    if case == "rotation":
        bubble = replace(bubble, masters_by_d0={4: ((0, 1), (2, 1))})

    def lowering_worker(job, spec):
        cwd = Path(spec["cwd"])
        env = spec["env"]
        if "HEP_DSHIFT_REQUEST" in env:
            probe_jobs.append(job.name)
            request = read_json(Path(env["HEP_DSHIFT_REQUEST"]))
            assert request["mode"] == "k_shift_only" and Path(request["kira_rules_path"]).is_file()
            matrix = Path(request["matrices_cache_wl_path"])
            matrix.write_text("synthetic probe matrix")
            digest = tlp.sha256_file(matrix)
            atomic_json(Path(env["HEP_DSHIFT_REPORT_PATH"]), {
                "passed": True, "request_sha256": request["request_sha256"], "matrix_series_depth": request["matrix_series_depth"],
                "k_shift_by_target_d0": {"6": 0}, "matrices_cache_sha256": digest, "outputs_sha256": {str(matrix): digest},
            })
        else:
            kira_jobs.append((job, cwd))
            results = cwd / "results/fam"
            results.mkdir(parents=True)
            targets = (cwd / "target").read_text().splitlines()
            kept = {"fam[0,1]", "fam[1,1]"} if case == "rotation" else {"fam[1,1]"}
            (results / "kira_target.m").write_text("{" + ",".join(t + "->fam[1,1]" for t in targets if t not in kept) + "}")
            (results / "worker-output").write_text(job.name)

    _round7_worker_spawn(monkeypatch, lowering_worker)

    def probe():
        return ds.probe_family_k_shift(tmp_path, bubble, target_d0s=(6,), threads=1, cpu_ids=[0])

    def disconnect_before_provenance(path, doc):
        if (path.name == "kira_lowering_provenance.json" or
                (case == "rotation" and path.name == "lowering_attempt.json" and doc["basis_round"] == 1)):
            raise ConnectionError("interrupted before lowering provenance")
        atomic_json(path, doc)

    with monkeypatch.context() as interrupted:
        interrupted.setattr(ds, "atomic_json", disconnect_before_provenance)
        with pytest.raises(ConnectionError, match="interrupted before lowering provenance"):
            probe()
    (job, cwd), = kira_jobs
    assert read_json(job / "result.json")["state"] == "SUCCEEDED"
    provenance = cwd / "kira_lowering_provenance.json"
    assert not provenance.exists() and not probe_jobs
    rules = cwd / "results/fam/kira_target.m"
    original = rules.read_bytes()
    marker = rules.with_name("worker-output")
    marker.write_text("retained after disconnect")

    completed = probe()
    if case == "rotation":
        assert completed.passed and completed.independent_masters == ((0, 1), (1, 1))
        assert len(kira_jobs) == 2 and "-r1-" in kira_jobs[1][0].name
        assert completed.kira_job_id == kira_jobs[1][0].name and probe_jobs == [completed.kshift_job_id]
        return
    assert completed.passed and completed.kira_job_id == job.name and probe_jobs == [completed.kshift_job_id]
    assert kira_jobs == [(job, cwd)] and Path(completed.kira_rules_path) == rules
    assert rules.read_bytes() == original and marker.read_text() == "retained after disconnect"
    receipt = read_json(provenance)
    assert receipt["kira_job_id"] == job.name and receipt["kira_target_sha256"] == hashlib.sha256(original).hexdigest()


def test_round7_blocker6_bare_comparator_preserves_stage2_ct2_and_requires_backed_contributions_sha(
        tmp_path, process_card, stage6, monkeypatch):
    _, assemble = stage6
    scheme = process_card.physics_scheme.model_dump()
    primary = process_card.with_overrides(physics_scheme={**scheme, "quantum_gauge_xi": "2"})
    alternate = process_card.with_overrides(physics_scheme={**scheme, "quantum_gauge_xi": "1"})
    binding = {"spec_id": alternate.spec_id, "spec_sha256": alternate.spec_sha256(), "quantum_gauge_xi": "1",
               "mandelstam_point": alternate.kinematics.mandelstam_point, "i0_prescription": alternate.physics_scheme.i0_prescription}
    native_ct2 = {"0": "5"}
    embedded = {**binding, "ct2_total_all_xi1_laurent": {"0": "91"}, "dropped_block_xi1_laurent": {"0": "7"}}
    stage2 = {"ct2_total_all_xi1_laurent": native_ct2, "ct2_total_all_xi2_laurent": {"0": "-2"},
              "alt_2l_comparator": embedded}
    bare = {**binding, "bare_2l_xi1_laurent": {str(p): "-4" if p == 0 else "0" for p in range(-4, 1)}}
    with pytest.raises(ValueError, match="lacks referenced"):
        assemble(spec=primary, stage2=stage2, alt_2l_comparator={**bare, "contributions_sha256": "a" * 64})
    with pytest.raises(ValueError, match="lacks referenced"):
        assemble(spec=primary, stage2={**stage2, "alt_2l_comparator_contributions_sha256": "a" * 64})

    contributions = tmp_path / "xi1-contributions.json"
    atomic_json(contributions, bare["bare_2l_xi1_laurent"])
    digest = tlp.sha256_file(contributions)
    standalone = tmp_path / "alt_xi1_2l_comparator.json"
    atomic_json(standalone, {**bare, "contributions_path": contributions.name, "contributions_sha256": digest})
    merges = []
    merge = tlp._merge_alt_gauge_comparator

    def observe_merge(*args, **kwargs):
        merged = merge(*args, **kwargs)
        merges.append(merged)
        return merged

    monkeypatch.setattr(tlp, "_merge_alt_gauge_comparator", observe_merge)
    finite_three = {0: {"re": "3", "im": "0"}}
    result = assemble(spec=primary, stage2=stage2, alt_2l_comparator=read_json(standalone),
                      assembly={str(primary.physics_scheme.renormalization_scale_GeV): finite_three, "2": finite_three})
    initial, final = merges
    assert initial["ct2_total_all_xi1_laurent"] == {"0": "91"} and "dropped_block_xi1_laurent" in initial
    assert final["ct2_total_all_xi1_laurent"] == native_ct2 and "dropped_block_xi1_laurent" not in final
    assert "mixed_2l_ren_xi1_laurent" not in final and final["bare_2l_xi1_laurent"] == bare["bare_2l_xi1_laurent"]
    assert result["passed"] and result["primary_xi_tag"] == "xi2"
    gauge = result["l3_consistency"]["gauge_invariance_xi1_xi2"]
    # xi2 gives 3 - 2; the independently supplied xi1 gives -4 + 5.
    assert gauge["two_loop_evaluated"] and gauge["passed"] and float(gauge["max_abs_diff"]) == 0
    assert float(gauge["bare_gauge_shift_max"]) == 7
    assert result["l3_consistency"]["alt_2l_comparator_contributions_sha256"] == digest


def test_round8_b1_job_bound_sha_ancestor_orchestrator_cwd_and_cms_detached_rules(tmp_path, bubble):
    outer = tmp_path / "outer"
    ws = outer / "runtime/tmp/inner"
    kira_dir = ws / "s4/fam"
    targets = [(1, 1), (2, 1)]
    staged = stage_kira_lowering_directory(kira_dir, bubble, targets)
    (kira_dir / "jobs.yaml").write_text(tlp._stage4_job_cards(bubble, targets, has_pref=True)[0])
    rules = kira_dir / "results/fam/kira_target.m"
    rules.parent.mkdir(parents=True)
    rules.with_name("masters").write_text("fam[1,1]")
    rules.write_text("{fam[2,1] -> 4*fam[1,1]}")
    finished = 1_700_000_000
    os.utime(rules, (finished - 1, finished - 1))

    def completed_job(root, name, cwd, argv):
        job = root / "jobs" / name
        job.mkdir(parents=True)
        atomic_json(job / "spec.json", {"cwd": str(cwd), "argv": argv})
        atomic_json(job / "result.json", {"state": "SUCCEEDED", "exit_code": 0,
                                          "started_at": finished - 10, "finished_at": finished})
        return job

    completed_job(outer, "parent_s4", outer, ["python", "two_loop_stage.py"])
    completed_job(ws, "parent_orchestrator", ws, ["python", "two_loop_stage.py"])
    completed_job(ws, "unrelated_kira", ws, ["kira", "other-family/jobs.yaml"])
    # Crossing the boundary would make the generating job ID ambiguous even with the CWD filter.
    completed_job(outer, "kira_fam", outer, ["kira", "jobs.yaml"])
    owner = completed_job(ws, "kira_fam", kira_dir, ["kira", *staged["set_flags"], "jobs.yaml"])
    row = {"job_id": owner.name, "kira_dir": str(kira_dir), "kira_rules_path": str(rules),
           "active_masters": [[1, 1]]}

    def verify(record, card=bubble):
        tlp._verify_stage4_rules(record, fam=card, all_targets=targets, root=ws)

    with pytest.raises(ValueError, match="Historical Stage 4 row lacks job-bound Kira rules SHA-256"):
        verify(row)
    digest = hashlib.sha256(rules.read_bytes()).hexdigest()
    verify({**row, "kira_rules_sha256": digest})
    atomic_json(owner / "stage4_kira_receipt.json", {"kira_rules_sha256": digest})
    verify(row)
    sub = kira_dir / "sub"
    sub.mkdir()
    completed_job(ws, "second_kira", sub, ["kira", "../jobs.yaml"])
    with pytest.raises(ValueError, match="multiple writer jobs"):
        verify(row)

    cms = replace(bubble, propagators=(bubble.propagators[0], PropagatorDef("q1-p1", "mw")),
                  mass_values={"mw": "4+I"}, kinematic_point={})
    plan, _, _ = tlp.plan_kira_lowering_inputs(cms, targets)
    assert plan["set_flags"] == []
    detached = ws / "detached.m"
    detached.write_text("{fam[2,1] -> 8*fam[1,1]}")
    portable = {"kira_rules_path": str(detached)}
    for record in (portable, {**portable, "set_flags": []}):
        with pytest.raises(ValueError, match="Detached Stage 4 rule table lacks generating-input provenance"):
            verify(record, cms)
    fp = tlp._kira_lowering_fingerprint(cms, plan["kira_topology"], 4)
    receipt = detached.with_name("kira_lowering_provenance.json")
    atomic_json(receipt, {"schema_version": tlp.SCHEMA_KIRA_LOWERING_PROVENANCE, "kira_fingerprint": fp,
                          "kira_fingerprint_sha256": tlp._stage4_digest(fp),
                          "kira_target_sha256": hashlib.sha256(detached.read_bytes()).hexdigest()})
    verify(portable, cms)
    receipt.unlink()
    detached.write_text("{}")
    verify(portable, cms)


def test_round8_b2_abandoned_pre_popen_launching_intent_resumes_same_job_id(tmp_path, bubble, stage6, monkeypatch):
    import fcntl
    from hep_agent import runner

    client = runner.JobRunner(tmp_path)
    submitted = []
    abandoned = {"launching": True, "submitter_pid": 999999, "submitter_start_ticks": "dead", "started_at": 1.0}
    kwargs = {"argv": ["synthetic-task"], "cwd": client.root, "cpu_ids": [0]}

    def seed(job_id, launcher):
        job = client.workspace.directory(Path("jobs") / job_id)
        atomic_json(job / "spec.json", {**kwargs, "cwd": str(client.root), "job_id": job_id,
                                        "timeout_seconds": 120, "env": {}})
        atomic_json(job / "launcher.json", launcher)

    def worker(job, spec):
        submitted.append(job.name)
        if "HEP_STAGE4_FP" in spec["env"]:
            results = Path(spec["cwd"]) / "results/fam"
            results.mkdir(parents=True)
            (results / "masters").write_text("fam[1,1]")
            (results / "kira_target.m").write_text("{fam[2,1]->4*fam[1,1]}")

    _round7_worker_spawn(monkeypatch, worker)
    seed("unstarted", abandoned)
    assert client.status("unstarted")["state"] == "QUEUED"
    with (client.root / "jobs/unstarted/worker.lock").open("a+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        assert client.submit("unstarted", **kwargs)["state"] == "QUEUED"
        assert not submitted
    result = client.submit("unstarted", **kwargs)
    assert (result["job_id"], result["state"]) == ("unstarted", "SUCCEEDED")
    seed("lost-worker", {"worker_pid": 999999, "worker_start_ticks": "dead"})
    assert client.status("lost-worker")["state"] == "FAILED"
    assert client.submit("lost-worker", **kwargs)["state"] == "FAILED"
    assert submitted == ["unstarted"]

    orch, _ = stage6

    def stage4():
        return orch.run_stage4_sharded_kira_reduction(CanonicalFamilyBundle((bubble,)), {}, "s4", threads=1)

    interrupted_ids = []

    def interrupt_before_spawn(path, doc):
        if path.name == "launcher.json" and doc.get("launching"):
            interrupted_ids.append(path.parent.name)
            atomic_json(path, abandoned)
            raise RuntimeError("interrupted before Popen")
        atomic_json(path, doc)

    with monkeypatch.context() as interrupt:
        interrupt.setattr(runner, "atomic_json", interrupt_before_spawn)
        with pytest.raises(RuntimeError, match="interrupted before Popen"):
            stage4()
    original_id, = interrupted_ids
    assert submitted == ["unstarted"] and client.status(original_id)["state"] == "QUEUED"
    # The synthetic worker finishes inside Popen. A reconnect that merely waits must fail immediately.
    monkeypatch.setattr(runner.JobRunner, "wait", lambda self, job_id, **kw: self.status(job_id))
    summary = stage4()
    assert summary["passed"] and summary["families"]["fam"]["job_id"] == original_id
    assert client.status(original_id)["state"] == "SUCCEEDED"
    assert submitted == ["unstarted", original_id]


def test_round8_b3a_durable_reconnect_precedes_linux_cpu_affinity_check(tmp_path, bubble, monkeypatch):
    from hep_agent import runner

    launches = []

    def worker(job, spec):
        launches.append((job.name, spec["cpu_ids"]))
        if "HEP_AMF2_REQUEST" in spec["env"]:
            _write_amflow_test_report(Path(spec["env"]["HEP_AMF2_REQUEST"]))

    _round7_worker_spawn(monkeypatch, worker)
    monkeypatch.setattr(os, "sched_getaffinity", lambda pid: {0})
    if not hasattr(os, "sched_setaffinity"):
        monkeypatch.setattr(os, "sched_setaffinity", lambda pid, cpus: None, raising=False)
    monkeypatch.setattr(a.ResourceGuard, "check", lambda self: FAKE_SNAP)
    monkeypatch.setattr(a, "verify_strict_cpp_desolver_evidence", lambda *args, **kw: {"verified": True})
    client = runner.JobRunner(tmp_path)
    kwargs = {"argv": ["synthetic-task"], "cwd": client.root, "cpu_ids": [0]}
    cfg = a.Amflow2GoldenConfig(n_threads=1, prune_scratch_after_validation=False)

    def amflow(cpu=0, attempt="v1"):
        return a.evaluate_family_amflow2(tmp_path, bubble, cfg, cpu_ids=[cpu], attempt=attempt, allow_resume_skip=False)

    direct = client.submit("durable", **kwargs)
    first = amflow()
    assert direct["state"] == "SUCCEEDED" and first["passed"]
    expected = [("durable", [0]), (first["job_id"], [0])]
    assert launches == expected

    # Keep a second AMFlow job queued on CPU 0 across the lease change.
    queued_specs = []

    def interrupt_at_spec(path, doc):
        atomic_json(path, doc)
        if path.name == "spec.json":
            queued_specs.append(path)
            raise RuntimeError("queued before launch")

    with monkeypatch.context() as interrupt:
        interrupt.setattr(runner, "atomic_json", interrupt_at_spec)
        with pytest.raises(RuntimeError, match="queued before launch"):
            amflow(attempt="queued")
    queued_spec, = queued_specs
    assert read_json(queued_spec)["cpu_ids"] == [0]

    monkeypatch.setattr(os, "sched_getaffinity", lambda pid: {1})
    assert client.submit("durable", **kwargs) == direct
    replay = amflow()
    assert replay["passed"] and not replay["reused_checkpoint"] and replay["job_id"] == first["job_id"]
    with pytest.raises(ValueError, match="Requested CPU affinity is unavailable"):
        client.submit("brand-new", **kwargs)
    assert launches == expected
    resumed = amflow(cpu=1, attempt="queued")
    assert resumed["passed"] and resumed["job_id"] == queued_spec.parent.name
    assert read_json(queued_spec)["cpu_ids"] == [1] and launches == [*expected, (resumed["job_id"], [1])]


def test_round8_b3b_tarasov_lowering_reconnect_adopts_completed_basis_rotation(tmp_path, bubble, monkeypatch):
    from hep_agent import dim_shift as ds

    initial = ((0, 1), (2, 1))
    rotated = ((0, 1), (1, 1))
    family = replace(bubble, masters_by_d0={4: initial})
    initial_terms, initial_targets = ds.build_tarasov_raising_terms(family, master_tuples=initial)
    rotated_terms, rotated_targets = ds.build_tarasov_raising_terms(family, master_tuples=rotated)
    assert initial_terms != rotated_terms
    round0_rules = b"{fam[2,1]->fam[1,1],fam[0,2]->fam[0,1],fam[3,1]->fam[1,1],fam[2,2]->fam[1,1]}"
    round1_rules = b"{fam[2,1]->fam[1,1],fam[0,2]->fam[0,1],fam[1,2]->fam[1,1]}"
    kira_jobs, probe_jobs = [], []

    def worker(job, spec):
        env = spec["env"]
        if "HEP_DSHIFT_REQUEST" in env:
            probe_jobs.append(job.name)
            request = read_json(Path(env["HEP_DSHIFT_REQUEST"]))
            assert list(map(tuple, request["ordered_masters"])) == list(rotated)
            assert read_json(Path(request["tarasov_u_terms_path"])) == rotated_terms
            matrix = Path(request["matrices_cache_wl_path"])
            matrix.write_text("synthetic probe matrix")
            sha = tlp.sha256_file(matrix)
            atomic_json(Path(env["HEP_DSHIFT_REPORT_PATH"]), {
                "passed": True, "request_sha256": request["request_sha256"],
                "matrix_series_depth": request["matrix_series_depth"], "k_shift_by_target_d0": {"6": 0},
                "matrices_cache_sha256": sha, "outputs_sha256": {str(matrix): sha},
            })
            return
        cwd = Path(spec["cwd"])
        cursor = read_json(cwd / "lowering_attempt.json")
        basis_round = cursor["basis_round"]
        assert basis_round == len(kira_jobs) and basis_round in (0, 1)
        assert cursor["job_id"] == job.name and "-retry" not in job.name
        if basis_round == 1:
            assert "-r1-" in job.name and tuple(map(tuple, cursor["masters"])) == rotated
            assert set((cwd / "target").read_text().splitlines()) == {
                f"fam[{i},{j}]" for i, j in set(rotated_targets) | set(initial)}
        kira_jobs.append((job.name, cwd))
        results = cwd / "results/fam"
        results.mkdir(parents=True)
        (results / "kira_target.m").write_bytes(round1_rules if basis_round else round0_rules)

    _round7_worker_spawn(monkeypatch, worker)
    monkeypatch.setattr(ds.ResourceGuard, "check", lambda self: FAKE_SNAP)

    def probe():
        return ds.probe_family_k_shift(tmp_path, family, target_d0s=(6,), cpu_ids=[0], threads=1)

    # Populate the real durable job, cursor and YAML, then interrupt before the parent reads closure.
    def interrupt_after_completion(self, job_id, **kw):
        assert self.status(job_id)["state"] == "SUCCEEDED"
        raise RuntimeError("interrupted after round zero")

    with monkeypatch.context() as interrupt:
        interrupt.setattr(ds.JobRunner, "wait", interrupt_after_completion)
        with pytest.raises(RuntimeError, match="interrupted after round zero"):
            probe()
    (original_id, kira_dir), = kira_jobs
    rules = kira_dir / "results/fam/kira_target.m"
    assert read_json(tmp_path / "jobs" / original_id / "result.json")["state"] == "SUCCEEDED"
    assert not (kira_dir / "kira_lowering_provenance.json").exists()
    closure = ds.verify_lowering_rules_closure(rules, "fam", sorted(set(initial_targets) | set(initial)), initial)
    assert not closure["closed_onto_exact_pref"] and tuple(map(tuple, closure["independent_masters"])) == rotated
    assert not any(closure[k] for k in ("unreduced_non_preferred", "chained_rhs_integrals", "stray_integrals_outside_rules"))

    # Round 1 legitimately restages the shared directory. Check round 0's bytes at basis adoption.
    build_terms = ds.build_tarasov_raising_terms
    adoptions = []

    def observe_adoption(spec, *, master_tuples, **kwargs):
        if tuple(master_tuples) == rotated:
            assert kira_jobs == [(original_id, kira_dir)] and rules.read_bytes() == round0_rules
            adoptions.append(tuple(master_tuples))
        return build_terms(spec, master_tuples=master_tuples, **kwargs)

    monkeypatch.setattr(ds, "build_tarasov_raising_terms", observe_adoption)
    result = probe()
    assert result.passed and result.card_masters == initial and result.independent_masters == rotated
    assert adoptions == [rotated] and read_json(Path(result.u_terms_path)) == rotated_terms
    assert kira_jobs == [(original_id, kira_dir), (result.kira_job_id, kira_dir)]
    assert probe_jobs == [result.kshift_job_id] and rules.read_bytes() == round1_rules


def test_round9_b1_copied_checkpoint_exec_dir_and_fp_child_isolation(tmp_path, bubble, monkeypatch):
    import shutil

    fam = replace(
        bubble,
        propagators=(bubble.propagators[0], PropagatorDef("q1-p1", "m")),
        mass_values={"m": "2"},
        kinematic_point={"s": "10"},
    )
    orch = tlp.TwoLoopPipelineOrchestrator(workspace_root=tmp_path)
    targets = tlp._collect_all_family_targets(fam)

    def reduce(job, *, cwd, argv, env=None, **kw):
        dest = cwd / "results/fam"
        dest.mkdir(parents=True, exist_ok=True)
        (dest / "masters").write_text("fam[1,1]")
        coeff = next((flag.split("=")[1] for flag in argv if flag.startswith("-sm2=")), "4")
        (dest / "kira_target.m").write_text(f"{{fam[2,1]->{coeff}*fam[1,1]}}")
        jdir = tmp_path / "jobs" / job
        jdir.mkdir(parents=True, exist_ok=True)
        now_ts = time.time()
        atomic_json(jdir / "spec.json", {"job_id": job, "cwd": str(cwd), "argv": list(argv), "env": dict(env or {})})
        atomic_json(jdir / "result.json", {"job_id": job, "state": "SUCCEEDED", "exit_code": 0, "started_at": now_ts - 1, "finished_at": now_ts + 1})

    _runner(monkeypatch, tlp, reduce)
    attempt1_root = tmp_path / "runs/attempt1/kira_families"
    doc1 = orch.run_stage4_sharded_kira_reduction(CanonicalFamilyBundle((fam,)), {}, attempt1_root, threads=1)
    assert doc1["passed"]
    rec1 = read_json(Path(doc1["summary_path"]))["families"]["fam"]

    # Simulate CLI Stage 4 checkpoint copy into a new attempt directory (`kira_dir` != `kira_exec_dir`).
    dst_fdir = tmp_path / "runs/attempt2/kira_families/fam"
    fp = rec1["stage4_input_fingerprint"]
    dst_pub = dst_fdir / "published" / fp[:16]
    dst_pub.mkdir(parents=True, exist_ok=True)
    src_rules = Path(rec1["kira_rules_path"])
    for src in (src_rules.parent / "target", src_rules.with_name("masters"), src_rules):
        if src.is_file():
            shutil.copyfile(src, dst_pub / src.name)
    seeded = {
        **rec1,
        "kira_dir": str(dst_fdir),
        "kira_rules_path": str(dst_pub / src_rules.name),
        "kira_exec_dir": rec1.get("kira_exec_dir") or rec1.get("kira_dir"),
    }
    atomic_json(dst_pub / "completion.json", seeded)
    atomic_json(dst_fdir / "completion.json", seeded)
    # Downstream Stage 5 / Stage 6 provenance verification must accept the copied checkpoint!
    tlp._verify_stage4_rules(seeded, fam=fam, all_targets=targets, root=tmp_path)

    # Also verify that an isolated `fp_*` subdirectory Kira job inside a historical `kira_dir`
    # is NOT counted as a competing writer to `kira_dir/results/fam/kira_target.m`.
    hist_dir = tmp_path / "hist_fam"
    staged = stage_kira_lowering_directory(hist_dir, fam, targets)
    hist_rules = hist_dir / "results/fam/kira_target.m"
    hist_rules.parent.mkdir(parents=True, exist_ok=True)
    hist_rules.write_text("{fam[2,1]->4*fam[1,1]}")
    (hist_dir / "results/fam/masters").write_text("fam[1,1]")
    now = time.time()
    j_hist = tmp_path / "jobs/hist-owner"
    j_hist.mkdir(parents=True, exist_ok=True)
    atomic_json(j_hist / "spec.json", {"cwd": str(hist_dir), "argv": ["kira", *staged["set_flags"], "jobs.yaml"]})
    atomic_json(j_hist / "result.json", {"state": "SUCCEEDED", "exit_code": 0, "started_at": now - 1, "finished_at": now + 1})

    fp_child_dir = hist_dir / "fp_isolated9999"
    fp_child_dir.mkdir(parents=True, exist_ok=True)
    j_fp = tmp_path / "jobs/fp-isolated"
    j_fp.mkdir(parents=True, exist_ok=True)
    atomic_json(j_fp / "spec.json", {"cwd": str(fp_child_dir), "argv": ["kira", "-sm2=9", "jobs.yaml"]})
    atomic_json(j_fp / "result.json", {"state": "SUCCEEDED", "exit_code": 0, "started_at": now, "finished_at": now + 1})

    hist_row = {
        "kira_dir": str(hist_dir),
        "job_id": "hist-owner",
        "kira_topology": "fam",
        "kira_rules_path": str(hist_rules),
        "kira_rules_sha256": tlp.sha256_file(hist_rules),
        "active_masters": [[1, 1]],
    }
    tlp._verify_stage4_rules(hist_row, fam=fam, all_targets=targets, root=tmp_path)


def test_round9_b2_execution_lock_contention_never_false_fails(tmp_path):
    import fcntl
    import sys
    from hep_agent.runner import JobRunner, _process_identity

    runner = JobRunner(tmp_path)
    jid = "b2-lock-race"
    jobdir = tmp_path / "jobs" / jid
    jobdir.mkdir(parents=True, exist_ok=True)
    atomic_json(
        jobdir / "spec.json",
        {
            "job_id": jid,
            "argv": [sys.executable, "-c", "pass"],
            "cwd": str(tmp_path),
            "env": {},
            "timeout_seconds": 30,
            "cpu_ids": [0],
        },
    )
    # Simulate replacement wrapper having exited on contention (`launcher.json` has a dead PID)
    # while original worker actively holds `execution.lock` BEFORE writing `status.json`.
    atomic_json(
        jobdir / "launcher.json",
        {"worker_pid": 99999999, "worker_start_ticks": "dead-replacement", "launched_at": time.time()},
    )
    with (jobdir / "execution.lock").open("a+") as lock_fh:
        fcntl.flock(lock_fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        st = runner.status(jid)
        assert st["state"] == "RUNNING"

    # Also verify `execution_owner.json` with live PID reports `RUNNING` before `status.json`.
    atomic_json(
        jobdir / "execution_owner.json",
        {
            "job_id": jid,
            "worker_pid": os.getpid(),
            "worker_start_ticks": _process_identity(os.getpid()) or "self",
            "claimed_at": time.time(),
        },
    )
    st_owner = runner.status(jid)
    assert st_owner["state"] == "RUNNING"
    assert st_owner["worker_pid"] == os.getpid()


def test_round10_b2_shared_probe_never_aborts_sole_worker_and_post_death_recheck(tmp_path, monkeypatch):
    import fcntl
    import subprocess
    import sys
    import threading
    from hep_agent import runner as runner_mod
    from hep_agent.runner import JobRunner

    runner = JobRunner(tmp_path)
    # 1. Real worker subprocess started while a reader briefly holds LOCK_SH on execution.lock
    jid = "b2-sole-worker-locksh"
    jobdir = tmp_path / "jobs" / jid
    jobdir.mkdir(parents=True, exist_ok=True)
    atomic_json(
        jobdir / "spec.json",
        {
            "job_id": jid,
            "argv": [sys.executable, "-c", "print('ran-sole-worker')"],
            "cwd": str(tmp_path),
            "env": {},
            "timeout_seconds": 30,
            "cpu_ids": [0],
        },
    )
    lock_path = jobdir / "execution.lock"
    lock_path.touch()
    held_ready = threading.Event()

    def transient_reader():
        with lock_path.open("r") as rfh:
            fcntl.flock(rfh, fcntl.LOCK_SH | fcntl.LOCK_NB)
            held_ready.set()
            time.sleep(0.05)
            fcntl.flock(rfh, fcntl.LOCK_UN)

    t = threading.Thread(target=transient_reader, daemon=True)
    t.start()
    assert held_ready.wait(timeout=2.0)
    env = dict(os.environ)
    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[1] / "src")
    proc = subprocess.Popen(
        [sys.executable, "-m", "hep_agent.worker", "--root", str(tmp_path), "--job", jid],
        cwd=str(tmp_path),
        env=env,
    )
    assert proc.wait(timeout=10.0) == 0
    t.join(timeout=2.0)
    st = runner.status(jid)
    assert st["state"] == "SUCCEEDED" and st["exit_code"] == 0
    assert "ran-sole-worker" in Path(st["stdout"]).read_text()

    # 2. Late dead-launcher branch re-evaluates execution.lock + execution_owner.json
    jid2 = "b2-late-recheck"
    jobdir2 = tmp_path / "jobs" / jid2
    jobdir2.mkdir(parents=True, exist_ok=True)
    atomic_json(
        jobdir2 / "spec.json",
        {
            "job_id": jid2,
            "argv": [sys.executable, "-c", "pass"],
            "cwd": str(tmp_path),
            "env": {},
            "timeout_seconds": 30,
            "cpu_ids": [0],
        },
    )
    atomic_json(
        jobdir2 / "launcher.json",
        {"worker_pid": 99999998, "worker_start_ticks": "dead-replacement", "launched_at": time.time()},
    )
    calls = {"n": 0}

    def delayed_lock_claim(_jd):
        calls["n"] += 1
        return calls["n"] >= 2

    monkeypatch.setattr(runner_mod, "_execution_lock_held", delayed_lock_claim)
    st2 = runner.status(jid2)
    assert calls["n"] >= 2
    assert st2["state"] == "RUNNING"


def test_stage3_ssv_uuv_vvv_coupling_order_extraction_native(tmp_path, round4_wolfram):
    """Derivative SSV/UUV/VVV vertices and IndexSum counterterms never collapse to a0_as0."""
    ws1_common = tlp.REPO_ROOT / "fixtures/process_compiler/ws1_common.wl"
    mod_file = tlp.REPO_ROOT / "fixtures/model_codegen/output/SMbgfQCD_CMS_2Loop.mod"
    mod_tail = mod_file.read_text()
    bi_idx = mod_tail.index("$UseCouplingOrderTags = False")
    ren_idx = mod_tail.index("Clear[RenConst]")
    bi_block = mod_tail[bi_idx:ren_idx]

    script = tmp_path / "check_coupl.wls"
    script.write_text(
        f'Get["{ws1_common}"];\n'
        + bi_block
        + "\n"
        + """
        ampSSV = I * EL^4 * GS^2 * (FourVector[-q2, mu1] - FourVector[q2, mu1]) *
                 (FourVector[q2, mu2] - FourVector[q2 + p1 + p2, mu2]) *
                 FermionChain[DiracSpinor[-p2, 0], NonCommutative[DiracMatrix[mu1], ChiralityProjector[-1]], DiracSpinor[p1, 0]];
        ampVVV = EL^4 * GS^2 * (
                 MetricTensor[mu1, mu2] * (FourVector[p1, mu3] - FourVector[p2, mu3]) +
                 MetricTensor[mu2, mu3] * (FourVector[p2, mu1] - FourVector[p3, mu1]) +
                 MetricTensor[mu3, mu1] * (FourVector[p3, mu2] - FourVector[p1, mu2]));
        ampAxial = EL^4 * GS^2 * FermionChain[
                 DiracSpinor[p3, mb],
                 NonCommutative[DiracMatrix[mu1], ChiralityProjector[-1]] - NonCommutative[DiracMatrix[mu1], ChiralityProjector[1]],
                 DiracSpinor[-p4, mb]];
        ampIdxSum = EL^2 * IndexSum[dZfL1[4, gn, 3] * IndexDelta[gn, 3], {gn, 3}];
        ampZero = EL^4 * GS^2 * (FourVector[q2, mu1] - FourVector[q2, mu1]);

        rSSV = ws1ExtractAmplitudeCouplingOrders[ampSSV];
        rVVV = ws1ExtractAmplitudeCouplingOrders[ampVVV];
        rAx  = ws1ExtractAmplitudeCouplingOrders[ampAxial];
        rIdx = ws1ExtractAmplitudeCouplingOrders[ampIdxSum];
        rZ   = ws1ExtractAmplitudeCouplingOrders[ampZero];

        ok = (rSSV === {{2, 1}}) && (rVVV === {{2, 1}}) && (rAx === {{2, 1}}) &&
             (rIdx === {{1, 1}, {2, 0}}) && (rZ === {});
        If[!ok, Print["FAIL: ", {rSSV, rVVV, rAx, rIdx, rZ}]];
        Exit[If[ok, 0, 2]];
        """
    )
    assert round4_wolfram(script, job="stage3-coupl-check")["exit_code"] == 0


def test_stage3_one_loop_ew_gauge_check_eps1_bound():
    """one_loop_ew_check verifies eps^-2..eps^1 + 2L IR poles without failing on unrenormalized eps^2."""
    from hep_agent.process_compiler import load_process_spec

    spec_bb = load_process_spec(tlp.REPO_ROOT / "fixtures/two_loop_pipeline/specs/ee_bbbar_2loop_spec.json")
    manifest = {
        "particle_introspection": [
            {"requested_token": "e-", "role": "incoming", "leg_index": 1, "spin_class": "F", "charge": "-1", "colour_dim": 1, "mass_symbol": "0"},
            {"requested_token": "e+", "role": "incoming", "leg_index": 2, "spin_class": "F", "charge": "1", "colour_dim": 1, "mass_symbol": "0"},
            {"requested_token": "b", "role": "outgoing", "leg_index": 3, "spin_class": "F", "charge": "-1/3", "colour_dim": 3, "mass_symbol": "mb"},
            {"requested_token": "bbar", "role": "outgoing", "leg_index": 4, "spin_class": "F", "charge": "1/3", "colour_dim": 3, "mass_symbol": "mb"},
        ],
        "zero_mass_policy": {
            "active_external_leg_masses": [
                {"leg_index": 1, "effective_mass_symbol": "0"},
                {"leg_index": 2, "effective_mass_symbol": "0"},
                {"leg_index": 3, "effective_mass_symbol": "mb"},
                {"leg_index": 4, "effective_mass_symbol": "mb"},
            ]
        },
    }
    ew_xi1 = {-2: "0", -1: "0", 0: "1.25", 1: "-0.5", 2: "10.0"}
    ew_xi2_ok = {-2: "0", -1: "0", 0: "1.25", 1: "-0.5", 2: "999.0"}
    ew_xi2_bad = {-2: "0", -1: "0", 0: "1.25", 1: "-0.4", 2: "10.0"}

    rep_ok = tlp.evaluate_two_loop_ir_and_consistency(
        manifest,
        spec_bb,
        born_series={0: "1", 1: "0", 2: "0", 3: "0", 4: "0"},
        qcd_1l_ren={-2: "0", -1: "0", 0: "0", 1: "0", 2: "0"},
        ew_1l_ren=ew_xi1,
        ew_1l_ren_xi2=ew_xi2_ok,
        mixed_2l_ren_xi1={-4: "0", -3: "0", -2: "0", -1: "0", 0: "0"},
        dps=80,
    )
    assert rep_ok["gauge_invariance_xi1_xi2"]["one_loop_ew_check"]["passed"] is True
    assert "ew_1l_eps_2" not in rep_ok["gauge_invariance_xi1_xi2"]["one_loop_ew_check"]["diff_by_order"]

    rep_bad = tlp.evaluate_two_loop_ir_and_consistency(
        manifest,
        spec_bb,
        born_series={0: "1", 1: "0", 2: "0", 3: "0", 4: "0"},
        qcd_1l_ren={-2: "0", -1: "0", 0: "0", 1: "0", 2: "0"},
        ew_1l_ren=ew_xi1,
        ew_1l_ren_xi2=ew_xi2_bad,
        mixed_2l_ren_xi1={-4: "0", -3: "0", -2: "0", -1: "0", 0: "0"},
        dps=80,
    )
    assert rep_bad["gauge_invariance_xi1_xi2"]["one_loop_ew_check"]["passed"] is False

