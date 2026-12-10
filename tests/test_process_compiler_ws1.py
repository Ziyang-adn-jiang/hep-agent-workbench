"""Comprehensive unit, IR contract, WS-2B zero-glue handoff, static audit, and negative-control tests for WS-1.

Covers:
1. G1-1 Static anti-hardcoding, zero legacy model, and zero ABISS leakage audit.
2. ProcessCalculationSpec v2 Pydantic schema validation across all 5 declarative JSON specs
   plus clean-room model guard and arbitrary-reaction natural-language compilation.
3. AmplitudeBackend ABC contract, backend registry, and mock backend end-to-end 4-stage pipeline.
4. Canonical IR 4-piece contract:
   - canonical_diagrams_manifest.json topology closure verification,
   - canonical_scalar_interferences/dim{4,6,8}/<subsector_id>.m strict CanonInt + whitelist audit,
   - canonical_families.json & canonical_targets.json zero-glue handoff into WS-2B's
     CanonicalFamilyBundle, deduplicate_canonical_bundle, and FamilyAssemblyInput!
5. Upstream immutability & idempotent repeat-run byte-for-byte SHA-256 verification.
6. Mandatory negative controls:
   - NC-1A: delete 1 diagram -> TopologyClosureError red light,
   - NC-1B: corrupt 1 active propagator mass -> CanonicalIRRoundtripError red light.
7. Unified universal compiler entry in intent_planner.py (zero regression to legacy profiles).
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from hep_agent.backends import (
    AmplitudeBackend,
    BornReferenceResult,
    CanonicalFamilyBundle,
    CanonicalFamilySpec,
    CanonicalIRLeakageError,
    CanonicalIRRoundtripError,
    DiscoveryPartitionResult,
    FamiliesAndTargetsResult,
    FamilyAssemblyInput,
    PropagatorDef,
    SCHEMA_CANONICAL_FAMILIES,
    SCHEMA_CANONICAL_TARGETS,
    SCHEMA_DIAGRAMS_MANIFEST,
    ScalarInterferenceResult,
    TopologyClosureError,
    UpstreamImmutabilityError,
    audit_canonical_m_file,
    audit_canonical_m_text,
    get_backend,
    list_backends,
    sanitize_kira_topology_name,
    sha256_file,
    snapshot_file_hashes,
    verify_family_bundle_propagator_roundtrip,
    verify_topology_closure,
    verify_upstream_immutability,
)
from hep_agent.integral_dedup import deduplicate_canonical_bundle
from hep_agent.intent_planner import (
    UNIVERSAL_COMPILER_PROFILE,
    capability_catalog,
    compile_universal_process_spec,
)
from hep_agent.paths import atomic_json, read_json
from hep_agent.process_compiler import (
    UniversalProcessCompiler,
    load_process_spec,
    parse_process_spec_from_text,
    run_nc1a_missing_diagram_closure_control,
    run_nc1b_corrupted_propagator_mass_control,
    run_ws1_static_audit,
)
from hep_agent.process_spec import (
    DEFAULT_CLEAN_ROOM_GENERIC_NAME,
    DEFAULT_CLEAN_ROOM_MODEL_NAME,
    ProcessCalculationSpec,
    SCHEMA_PROCESS_SPEC_V2,
)
from hep_agent.series_assembler import assemble_laurent_channels_python

REPO_ROOT = Path(__file__).resolve().parents[1]
SPECS_DIR = REPO_ROOT / "fixtures/process_compiler/specs"


def _manifest_provenance(spec: ProcessCalculationSpec) -> dict[str, str]:
    return {"spec_id": spec.spec_id, "spec_sha256": spec.spec_sha256(),
            "quantum_gauge_xi": spec.physics_scheme.quantum_gauge_xi}


def _discovery_for(spec: ProcessCalculationSpec, disc: DiscoveryPartitionResult) -> DiscoveryPartitionResult:
    manifest = {**disc.manifest, **_manifest_provenance(spec)}
    path = disc.manifest_path.parent / f"manifest_{spec.spec_sha256()}.json"
    atomic_json(path, manifest)
    return replace(disc, manifest_path=path, manifest=manifest, manifest_sha256=sha256_file(path))


# ---------------------------------------------------------------------------
# Deterministic Mock AmplitudeBackend for offline 4-stage pipeline testing
# ---------------------------------------------------------------------------
class _DeterministicMockBackend(AmplitudeBackend):
    backend_name = "mock_canonical"

    def discover_and_partition(
        self,
        spec: ProcessCalculationSpec,
        work_dir: Path,
        *,
        attempt: str = "v1",
    ) -> DiscoveryPartitionResult:
        work_dir.mkdir(parents=True, exist_ok=True)
        manifest = {
            "schema_version": SCHEMA_DIAGRAMS_MANIFEST,
            **_manifest_provenance(spec),
            "backend": self.backend_name,
            "model": {
                "name": spec.model.name,
                "generic_model_name": spec.model.generic_model_name,
                "class_count": 26,
            },
            "reaction": {
                "initial": list(spec.reaction.initial),
                "final": list(spec.reaction.final),
                "reaction_string": spec.reaction.reaction_string,
            },
            "particle_introspection": [
                {"leg_index": i + 1, "requested_token": tok, "role": "incoming" if i < 2 else "outgoing"}
                for i, tok in enumerate(spec.reaction.initial + spec.reaction.final)
            ],
            "zero_mass_policy": {
                "protected_external_masses": ["mb"],
                "zeroed_mass_symbols": ["me", "mu", "md", "mc", "ms"],
                "retain_closed_fermion_masses": True,
            },
            "perturbative_order": spec.perturbative_order.model_dump(mode="json"),
            "diagram_counts": {
                "born": 2,
                "loop_1pi_total": 3,
                "loop_1pr_total": 2,
                "loop_total": 5,
                "ct_by_order": {"1": 2},
                "grand_total_partitioned": 7,
            },
            "subsectors": [
                {
                    "subsector_id": "1pi_box_1l_a2_as0_V1",
                    "category": "1pi",
                    "topology_class": "box_1l",
                    "coupling_order": {"alpha": "2", "alpha_s": "0"},
                    "gauge_subset": ["V1"],
                    "diagram_indices": [1, 2],
                    "diagram_count": 2,
                },
                {
                    "subsector_id": "1pi_box_1l_a2_as0_V2",
                    "category": "1pi",
                    "topology_class": "box_1l",
                    "coupling_order": {"alpha": "2", "alpha_s": "0"},
                    "gauge_subset": ["V2"],
                    "diagram_indices": [3],
                    "diagram_count": 1,
                },
                {
                    "subsector_id": "1pr_triangle_bridge_1l_a1_as1_V5",
                    "category": "1pr",
                    "topology_class": "triangle_bridge_1l",
                    "coupling_order": {"alpha": "1", "alpha_s": "1"},
                    "gauge_subset": ["V5"],
                    "diagram_indices": [1, 2],
                    "diagram_count": 2,
                },
                {
                    "subsector_id": "ct1_ct_tree_v1_ord1_a2_as0_V10",
                    "category": "ct1",
                    "topology_class": "ct_tree_v1_ord1",
                    "coupling_order": {"alpha": "2", "alpha_s": "0"},
                    "gauge_subset": ["V10"],
                    "diagram_indices": [1, 2],
                    "diagram_count": 2,
                },
            ],
            "closure_verification": {
                "passed": True,
                "expected_total": 7,
                "subsector_sum": 7,
                "zero_mod_edit_verified": True,
            },
        }
        m_path = work_dir / "canonical_diagrams_manifest.json"
        atomic_json(m_path, manifest)
        closure = verify_topology_closure(manifest)
        return DiscoveryPartitionResult(
            manifest_path=m_path,
            manifest=manifest,
            closure_report=closure,
            job_id=f"mock-disc-{attempt}",
        )

    def compute_born_reference(
        self,
        spec: ProcessCalculationSpec,
        discovery: DiscoveryPartitionResult,
        work_dir: Path,
        *,
        attempt: str = "v1",
    ) -> BornReferenceResult:
        work_dir.mkdir(parents=True, exist_ok=True)
        b_expr = work_dir / "canonical_born_squared.m"
        b_expr.write_text("(EL^4 * (s^2 + 2*t^2 + 2*s*t)) / s^2\n", encoding="utf-8")
        rep = {
            "schema_version": "hep_agent.canonical_born_reference.v1",
            "passed": True,
            "spec_id": spec.spec_id,
            "born_diagram_count": 2,
            "born_expression_path": str(b_expr),
            "born_eps0_abs": "1.23456789",
        }
        r_path = work_dir / "born_reference.json"
        atomic_json(r_path, rep)
        return BornReferenceResult(
            report_path=r_path,
            report=rep,
            born_expression_path=b_expr,
            job_id=f"mock-born-{attempt}",
        )

    def compute_scalar_interferences(
        self,
        spec: ProcessCalculationSpec,
        discovery: DiscoveryPartitionResult,
        born: BornReferenceResult,
        work_dir: Path,
        *,
        subsector_ids: Sequence[str] | None = None,
        attempt: str = "v1",
    ) -> ScalarInterferenceResult:
        upstream = snapshot_file_hashes([discovery.manifest_path, born.report_path])
        work_dir.mkdir(parents=True, exist_ok=True)
        interf_dir = work_dir / "canonical_scalar_interferences"
        files_by_d0: dict[int, dict[str, Path]] = {}
        sha_by_rel: dict[str, str] = {}
        fam_id = "fam_boxA1_mb"

        expr_by_d0 = {
            4: f'(EL^6 * (2 - eps) / (s * t)) * CanonInt["{fam_id}", {{1, 1, 1, 1}}] + (EL^6 / s) * CanonInt["{fam_id}", {{1, 0, 1, 0}}]\n',
            6: f'(EL^6 / Pi) * CanonInt["{fam_id}", {{1, 1, 1, 1}}]\n',
            8: "0\n",
        }
        chosen_subs = list(subsector_ids) if subsector_ids else ["1pi_box_1l_a2_as0_V1"]
        for d0 in (4, 6, 8):
            d_dir = interf_dir / f"dim{d0}"
            d_dir.mkdir(parents=True, exist_ok=True)
            files_by_d0[d0] = {}
            for sid in chosen_subs:
                fpath = d_dir / f"{sid}.m"
                fpath.write_text(expr_by_d0[d0], encoding="utf-8")
                audit_canonical_m_file(fpath, family_prop_counts={fam_id: 4})
                files_by_d0[d0][sid] = fpath
                sha_by_rel[str(fpath.relative_to(work_dir))] = sha256_file(fpath)

        immut = verify_upstream_immutability(upstream)
        raw_payload = {
            "families": [
                {
                    "family_id": fam_id,
                    "loop_momenta": ["q1"],
                    "external_momenta": list(spec.kinematics.external_momenta),
                    "momentum_conservation": dict(spec.kinematics.momentum_conservation),
                    "scalar_product_rules": {
                        "p1^2": "0",
                        "p2^2": "0",
                        "p3^2": "mb^2",
                        "(p1+p2)^2": "s",
                        "(p1-p3)^2": "t",
                        "(p2-p3)^2": "2*mb^2 - s - t",
                    },
                    "propagators": [
                        {"momentum": "q1", "mass": "0", "sign": 1},
                        {"momentum": "q1 - p1", "mass": "0", "sign": 1},
                        {"momentum": "q1 - p1 - p2", "mass": "0", "sign": 1},
                        {"momentum": "q1 - p3", "mass": "mb", "sign": 1},
                    ],
                    "dimension_channels_active": [4, 6],
                    "kinematic_point": dict(spec.kinematics.mandelstam_point) or {"s": "6561", "t": "-956"},
                    "kinematic_point_group": spec.kinematics.kinematic_point_group,
                    "family_group": spec.spec_id,
                    "targets_by_d0": {
                        "4": [[1, 0, 1, 0], [1, 1, 1, 1]],
                        "6": [[1, 1, 1, 1]],
                    },
                    "subsectors_by_d0": {
                        "4": chosen_subs,
                        "6": chosen_subs,
                    },
                }
            ]
        }
        return ScalarInterferenceResult(
            ir_root_dir=work_dir,
            interferences_dir=interf_dir,
            files_by_d0=files_by_d0,
            sha256_by_relpath=sha_by_rel,
            roundtrip_report={"passed": True, "total_canon_ints_checked": 3},
            leakage_audit={"passed": True, "files_audited": len(sha_by_rel)},
            immutability_report=immut,
            raw_families_payload=raw_payload,
            job_id=f"mock-interf-{attempt}",
        )

    def export_families_and_targets(
        self,
        spec: ProcessCalculationSpec,
        scalar_result: ScalarInterferenceResult,
        work_dir: Path,
    ) -> FamiliesAndTargetsResult:
        raw = scalar_result.raw_families_payload["families"][0]
        fam = CanonicalFamilySpec(
            family_id=raw["family_id"],
            kira_topology=sanitize_kira_topology_name(raw["family_id"]),
            loop_momenta=tuple(raw["loop_momenta"]),
            external_momenta=tuple(raw["external_momenta"]),
            momentum_conservation=raw["momentum_conservation"],
            scalar_product_rules=raw["scalar_product_rules"],
            propagators=tuple(PropagatorDef.from_any(p) for p in raw["propagators"]),
            dimension_channels_active=(4, 6),
            kinematic_point=raw["kinematic_point"],
            kinematic_point_group=raw["kinematic_point_group"],
            family_group=raw["family_group"],
            mass_values={"mb": spec.physics_scheme.masses_GeV["mb"]},
            masters_by_d0={
                4: ((1, 0, 1, 0), (1, 1, 1, 1)),
                6: ((1, 1, 1, 1),),
            },
            targets_by_d0={
                4: ((1, 0, 1, 0), (1, 1, 1, 1)),
                6: ((1, 1, 1, 1),),
            },
        )
        bundle = CanonicalFamilyBundle(
            families=(fam,),
            targets_metadata={
                fam.family_id: {
                    "4": {"required_eps_min": -2, "required_eps_max": 0, "subsectors": ["1pi_box_1l_a2_as0_V1"]},
                    "6": {"required_eps_min": -2, "required_eps_max": 0, "subsectors": ["1pi_box_1l_a2_as0_V1"]},
                }
            },
        )
        f_path, t_path = bundle.write_to_dir(work_dir)
        reloaded = CanonicalFamilyBundle.from_files(f_path, t_path)
        return FamiliesAndTargetsResult(
            canonical_families_path=f_path,
            canonical_targets_path=t_path,
            bundle=reloaded,
        )


# ---------------------------------------------------------------------------
# 1. G1-1 Static Anti-Hardcoding, Zero Legacy Model, Zero Backend Leakage
# ---------------------------------------------------------------------------
def test_g1_1_static_anti_hardcoding_and_clean_room_audit() -> None:
    audit = run_ws1_static_audit(REPO_ROOT)
    assert audit["passed"] is True, f"G1-1 static audit failed: {audit['hits']}"
    assert all(audit["checks"].values())
    assert audit["hits"]["process_branch_hits"] == []
    assert audit["hits"]["hardcoded_symbol_hits"] == []
    assert audit["hits"]["legacy_model_hits"] == []
    assert audit["hits"]["backend_leakage_hits"] == []
    assert len(audit["spec_files_scanned"]) >= 5


# ---------------------------------------------------------------------------
# 2. ProcessCalculationSpec v2 Schema & Clean-Room Validation
# ---------------------------------------------------------------------------
def test_process_spec_v2_loads_all_five_declarative_json_specs() -> None:
    spec_paths = sorted(SPECS_DIR.glob("*.json"))
    assert len(spec_paths) == 5
    seen_ids = set()
    for p in spec_paths:
        spec = ProcessCalculationSpec.from_json_file(p)
        assert spec.schema_version == SCHEMA_PROCESS_SPEC_V2
        assert spec.model.name == DEFAULT_CLEAN_ROOM_MODEL_NAME
        assert spec.model.generic_model_name == DEFAULT_CLEAN_ROOM_GENERIC_NAME
        assert spec.perturbative_order.loop_order == 1
        assert spec.perturbative_order.include_reducible_1pr is True
        assert spec.perturbative_order.include_counterterms is True
        assert spec.kinematics.external_momenta == ["p1", "p2", "p3"]
        assert spec.kinematics.momentum_conservation == {"p4": "p1 + p2 - p3"}
        assert len(spec.spec_sha256()) == 64
        seen_ids.add(spec.spec_id)
    assert len(seen_ids) == 5


def test_process_spec_v2_rejects_legacy_model_and_arbitrary_2loop_defaults() -> None:
    legacy_tok = "SMbgfQCD_" + "Angler" + "fish_Modified"
    with pytest.raises(ValueError, match="forbids legacy model"):
        ProcessCalculationSpec.model_validate(
            {
                "reaction": {"initial": ["e-", "e+"], "final": ["tau-", "tau+"]},
                "perturbative_order": {"loop_order": 1},
                "model": {"name": legacy_tok},
            }
        )

    # Arbitrary new reaction & 2-loop order auto-derives all bi-graded coupling orders & CT orders [1, 2]
    spec_2l = ProcessCalculationSpec.model_validate(
        {
            "reaction": {"initial": ["e-", "e+"], "final": ["c", "cbar"]},
            "perturbative_order": {"loop_order": 2},
        }
    )
    assert spec_2l.perturbative_order.ct_orders == [1, 2]
    assert len(spec_2l.perturbative_order.amplitude_coupling_order.virtual) == 3
    assert spec_2l.precision_policy.eps_order_min == -4


def test_natural_language_parser_and_intent_planner_universal_entry() -> None:
    spec_zh = parse_process_spec_from_text("Compute e- e+ -> Z H at 1-loop with s=62500 t=-15000 xi_Q=2")
    assert spec_zh.reaction.initial == ["e-", "e+"]
    assert spec_zh.reaction.final == ["Z", "H"]
    assert spec_zh.perturbative_order.loop_order == 1
    assert spec_zh.kinematics.mandelstam_point == {"s": "62500", "t": "-15000"}
    assert spec_zh.physics_scheme.quantum_gauge_xi == "2"

    spec_ww_2l = parse_process_spec_from_text("e- e+ -> W+ W- two-loop O(alpha^3)")
    assert spec_ww_2l.reaction.final == ["W+", "W-"]
    assert spec_ww_2l.perturbative_order.loop_order == 2
    assert spec_ww_2l.perturbative_order.ct_orders == [1, 2]

    # Unified intent_planner entry compiles arbitrary reactions without enum branches
    compiled = compile_universal_process_spec("e- e+ -> tau- tau+ 1-loop")
    assert compiled["profile_id"] == UNIVERSAL_COMPILER_PROFILE
    assert compiled["model"] == DEFAULT_CLEAN_ROOM_MODEL_NAME
    assert compiled["executable"] is True
    assert compiled["reaction"] == "e- e+ -> tau- tau+"

    cat = capability_catalog()
    assert cat["universal_process_compiler_v2"]["enabled"] is True
    assert cat["universal_process_compiler_v2"]["profile_id"] == UNIVERSAL_COMPILER_PROFILE


# ---------------------------------------------------------------------------
# 3. Canonical IR Whitelist, Leakage Rejection & Immutability Guards
# ---------------------------------------------------------------------------
def test_canonical_m_auditor_accepts_clean_ir_and_rejects_backend_leakage() -> None:
    clean = '(EL^4 * (4 - 2*eps) / (s * t)) * CanonInt["fam_A1_mb", {1, 1, 1, 1}] + (GS^2 * CF) * CanonInt["fam_A1_mb", {1, 0, 1, 0}]'
    res = audit_canonical_m_text(clean, family_prop_counts={"fam_A1_mb": 4})
    assert res["passed"] is True
    assert res["canon_int_count"] == 2

    # Reject ABISS`d leakage
    leaked_d = f'({("AB" + "ISS")}`d - 4) * CanonInt["fam_A1_mb", {{1, 1, 1, 1}}]'
    with pytest.raises(CanonicalIRLeakageError):
        audit_canonical_m_text(leaked_d)

    # Reject ABISS`Private` leakage
    leaked_priv = f'{("AB" + "ISS")}`Private`foo * CanonInt["fam_A1_mb", {{1, 1, 1, 1}}]'
    with pytest.raises(CanonicalIRLeakageError):
        audit_canonical_m_text(leaked_priv)

    # Reject userIntegral leakage
    leaked_uint = f'{("user" + "Integral")}[boxA1, {{mb}}, 1, 1, 1, 1]'
    with pytest.raises(CanonicalIRLeakageError):
        audit_canonical_m_text(leaked_uint)

    # Reject wrong propagator arity
    with pytest.raises(CanonicalIRLeakageError):
        audit_canonical_m_text('CanonInt["fam_A1_mb", {1, 1, 1}]', family_prop_counts={"fam_A1_mb": 4})


def test_upstream_immutability_guard_detects_in_place_mutation(tmp_path: Path) -> None:
    f = tmp_path / "upstream.json"
    f.write_text('{"x": 1}\n', encoding="utf-8")
    snap = snapshot_file_hashes([f])
    assert verify_upstream_immutability(snap)["passed"] is True

    f.write_text('{"x": 2}\n', encoding="utf-8")
    with pytest.raises(UpstreamImmutabilityError):
        verify_upstream_immutability(snap)


# ---------------------------------------------------------------------------
# 4. End-to-End 4-Stage Compilation, Idempotency & Zero-Glue WS-2B Handoff
# ---------------------------------------------------------------------------
def test_compiler_4stage_idempotency_and_zero_glue_ws2b_handoff(tmp_path: Path) -> None:
    assert "abiss" in list_backends()
    abiss_inst = get_backend("abiss", workspace_root=tmp_path)
    assert abiss_inst.backend_name == "abiss"

    spec = load_process_spec(SPECS_DIR / "ee_bbbar.json")
    compiler = UniversalProcessCompiler(tmp_path, backend=_DeterministicMockBackend())

    bundle = compiler.compile(spec, tmp_path / "run_compile", attempt="c1")
    assert bundle.discovery.closure_report["passed"] is True
    assert bundle.scalar_interferences.leakage_audit["passed"] is True
    assert bundle.scalar_interferences.immutability_report["passed"] is True

    # Verify exact WS-2B schema versions on disk
    fam_doc = read_json(bundle.families_and_targets.canonical_families_path)
    targ_doc = read_json(bundle.families_and_targets.canonical_targets_path)
    assert fam_doc["schema_version"] == SCHEMA_CANONICAL_FAMILIES
    assert targ_doc["schema_version"] == SCHEMA_CANONICAL_TARGETS

    # Zero-glue handoff directly into WS-2B's CanonicalFamilyBundle + Pak dedup engine!
    ws2b_bundle = bundle.families_and_targets.to_ws2b_bundle()
    dedup_manifest = deduplicate_canonical_bundle(ws2b_bundle, base_d0=4, enable_crossing=True)
    assert dedup_manifest["safeguards"]["isp_non_collapse_passed"] is True
    assert dedup_manifest["safeguards"]["different_mass_non_collapse_passed"] is True

    # Zero-glue handoff directly into WS-2B's FamilyAssemblyInput & 320-digit Laurent assembler!
    fam_id = ws2b_bundle.families[0].family_id
    asm_inputs = bundle.families_and_targets.to_ws2b_assembly_inputs(
        kira_rules_by_family={fam_id: str(tmp_path / "kira_rules.m")},
        mi_values_by_family_d0={fam_id: {4: str(tmp_path / "mi_d4.wl"), 6: str(tmp_path / "mi_d6.wl")}},
    )
    assert len(asm_inputs) == 1
    assert isinstance(asm_inputs[0], FamilyAssemblyInput)
    assert asm_inputs[0].family_id == fam_id

    laurent = assemble_laurent_channels_python(
        coeffs_by_d0={4: {(fam_id, (1, 1, 1, 1)): {0: "2"}}},
        mi_values_by_d0={4: {(fam_id, (1, 1, 1, 1)): {-1: "1", 0: "3"}}},
        loop_order=1,
        output_orders=(-2, -1, 0),
        working_dps=320,
    )
    assert laurent["passed"] is True

    # Repeat compute_scalar_interferences twice -> zero upstream mutation + identical SHA-256!
    idem = compiler.verify_idempotent_scalar_interferences(
        spec,
        bundle.discovery,
        bundle.born,
        tmp_path / "idem_run_a",
        tmp_path / "idem_run_b",
    )
    assert idem["passed"] is True
    assert idem["mismatches"] == []
    assert idem["compared_file_count"] >= 5


# ---------------------------------------------------------------------------
# 5. Mandatory Negative Controls (NC-1A & NC-1B)
# ---------------------------------------------------------------------------
def test_negative_controls_nc1a_and_nc1b_trigger_red_lights(tmp_path: Path) -> None:
    spec = load_process_spec(SPECS_DIR / "ee_bbbar.json")
    compiler = UniversalProcessCompiler(tmp_path, backend=_DeterministicMockBackend())
    bundle = compiler.compile(spec, tmp_path / "nc_run", attempt="nc1")

    # NC-1A: delete 1 diagram from subsector -> TopologyClosureError red light!
    nc1a = run_nc1a_missing_diagram_closure_control(bundle.discovery.manifest)
    assert nc1a["baseline_closure_passed"] is True
    assert nc1a["triggered_red_light"] is True
    assert nc1a["exception_type"] == "TopologyClosureError"

    # NC-1B: corrupt 1 active propagator mass -> CanonicalIRRoundtripError red light!
    nc1b = run_nc1b_corrupted_propagator_mass_control(bundle.families_and_targets.bundle)
    assert nc1b["baseline_roundtrip_passed"] is True
    assert nc1b["triggered_red_light"] is True
    assert nc1b["python_verifier"]["exception_type"] == "CanonicalIRRoundtripError"
    assert nc1b["mutation"]["original_mass"] != nc1b["mutation"]["corrupted_mass"]

    # Double-check unmutated bundle still passes exact roundtrip
    rt_ok = verify_family_bundle_propagator_roundtrip(
        bundle.families_and_targets.bundle,
        bundle.families_and_targets.bundle,
    )
    assert rt_ok["passed"] is True


# ---------------------------------------------------------------------------
# 6. Track A Cliff Regressions & OceaNN/Abiss Upgrade Contract Tests
# ---------------------------------------------------------------------------
def test_oceann_abiss_resolution_and_canonical_ir_sunf_context_guards(tmp_path: Path) -> None:
    from hep_agent.backends.abiss.backend import AbissBackend

    # Default repo resolution prefers vendor/OceaNN_Abiss/Abiss/Abiss.m when present on host
    oceann_host = REPO_ROOT / "vendor/OceaNN_Abiss/Abiss/Abiss.m"
    if oceann_host.is_file():
        resolved_default = AbissBackend(workspace_root=tmp_path)._resolve_abiss_m()
        assert "OceaNN_Abiss/Abiss/Abiss.m" in str(resolved_default)

    # Isolated unit-test workspace with only synthetic mock vendor/Abiss/Abiss.m falls back cleanly
    ws_mock = tmp_path / "ws_legacy_mock"
    mock_leg = ws_mock / "vendor/Abiss/Abiss.m"
    mock_leg.parent.mkdir(parents=True, exist_ok=True)
    mock_leg.write_text('BeginPackage["ABISS`"]; EndPackage[];\n', encoding="utf-8")
    assert AbissBackend(workspace_root=ws_mock)._resolve_abiss_m() == mock_leg.resolve()

    # Isolated workspace with BOTH OceaNN_Abiss and legacy Abiss prefers OceaNN_Abiss
    mock_oce = ws_mock / "vendor/OceaNN_Abiss/Abiss/Abiss.m"
    mock_oce.parent.mkdir(parents=True, exist_ok=True)
    mock_oce.write_text('BeginPackage["Abiss`"]; EndPackage[];\n', encoding="utf-8")
    assert AbissBackend(workspace_root=ws_mock)._resolve_abiss_m() == mock_oce.resolve()

    # Reject OceaNN/Abiss context tokens, unreduced SUNF, and multi-channel o3/o4/g1 symbols
    for bad_expr in (
        f'({("Ab" + "iss")}`d - 4) * CanonInt["fam_a", {{1}}]',
        f'{("Ab" + "iss")}`Private`foo * CanonInt["fam_a", {{1}}]',
        'SUNF[1, 2, 3] * CanonInt["fam_a", {1}]',
        'IndexDelta[o3, o4] * CanonInt["fam_a", {1}]',
        'SUNT[g1, o1, o2] * CanonInt["fam_a", {1}]',
    ):
        with pytest.raises(CanonicalIRLeakageError):
            audit_canonical_m_text(bad_expr, family_prop_counts={"fam_a": 1})

    # Reject forbidden zeroed mass symbols via forbidden_symbols ([A-P0-7])
    with pytest.raises(CanonicalIRLeakageError, match="Zeroed/forbidden"):
        audit_canonical_m_text(
            '(mc^2 / s) * CanonInt["fam_a", {1}]',
            forbidden_symbols={"mc", "me"},
            family_prop_counts={"fam_a": 1},
        )


def test_scope_boundaries_2to2_colour_and_vector_spectrum(tmp_path: Path) -> None:
    from hep_agent.backends.abiss.backend import _validate_manifest_scope_boundaries

    # [A-ACCEPT-1]: Reject 1 -> 2 decay and 2 -> 3 reactions at entry
    with pytest.raises(ValueError, match="2 -> 2"):
        parse_process_spec_from_text("Compute H -> b bbar at 1-loop")
    with pytest.raises(ValueError, match="2 -> 2"):
        ProcessCalculationSpec.model_validate(
            {
                "reaction": {"initial": ["e-", "e+"], "final": ["b", "bbar", "g"]},
                "perturbative_order": {"loop_order": 1},
            }
        )

    spec_no_col = ProcessCalculationSpec.model_validate(
        {
            "reaction": {"initial": ["u", "ubar"], "final": ["t", "tbar"]},
            "perturbative_order": {"loop_order": 1},
            "backend": {"colour_algebra": False},
        }
    )
    spec_col = spec_no_col.with_overrides(backend={"colour_algebra": True})
    four_quark_manifest = {
        **_manifest_provenance(spec_no_col),
        "particle_introspection": [
            {"requested_token": "u", "spin_class": "F", "fa_type": 3, "colour_dim": 3, "has_colour": True},
            {"requested_token": "ubar", "spin_class": "F", "fa_type": 3, "colour_dim": 3, "has_colour": True},
            {"requested_token": "t", "spin_class": "F", "fa_type": 3, "colour_dim": 3, "has_colour": True},
            {"requested_token": "tbar", "spin_class": "F", "fa_type": 3, "colour_dim": 3, "has_colour": True},
        ]
    }
    # [A-ACCEPT-2]: 4 external quarks rejected when colour_algebra=False, allowed when True
    with pytest.raises(ValueError, match="colour_algebra=True"):
        _validate_manifest_scope_boundaries(spec_no_col, four_quark_manifest)
    _validate_manifest_scope_boundaries(
        spec_col,
        {**four_quark_manifest, **_manifest_provenance(spec_col)},
    )

    # [A-ACCEPT-2]: External gluons rejected when colour_algebra=False
    gluon_manifest = {
        **_manifest_provenance(spec_no_col),
        "particle_introspection": [
            {"requested_token": "g", "spin_class": "V", "fa_type": 50, "colour_dim": 8, "has_colour": False},
            {"requested_token": "g", "spin_class": "V", "fa_type": 50, "colour_dim": 8, "has_colour": False},
            {"requested_token": "t", "spin_class": "F", "fa_type": 3, "colour_dim": 3, "has_colour": True},
            {"requested_token": "tbar", "spin_class": "F", "fa_type": 3, "colour_dim": 3, "has_colour": True},
        ]
    }
    with pytest.raises(ValueError, match="External gluon"):
        _validate_manifest_scope_boundaries(spec_no_col, gluon_manifest)

    # [A-ACCEPT-3]: Unknown vector V[4] rejected even when colour_algebra=True
    unknown_vec_manifest = {
        **_manifest_provenance(spec_col),
        "particle_introspection": [
            {"requested_token": "e-", "spin_class": "F", "fa_type": 2, "colour_dim": 1},
            {"requested_token": "e+", "spin_class": "F", "fa_type": 2, "colour_dim": 1},
            {"requested_token": "Zp", "spin_class": "V", "fa_type": 4, "colour_dim": 1},
            {"requested_token": "H", "spin_class": "S", "fa_type": 10, "colour_dim": 1},
        ]
    }
    with pytest.raises(ValueError, match="V\\[4\\]"):
        _validate_manifest_scope_boundaries(
            spec_col,
            unknown_vec_manifest,
        )


def test_mass_signatures_composite_masses_and_cancelled_family_export(tmp_path: Path) -> None:
    from fractions import Fraction
    from hep_agent.backends.abiss.backend import AbissBackend
    from hep_agent.backends.base import _canonical_prop_quad_signature

    # [A-NEW-P0-3]: "mw" != "mw2", and "Sqrt[2]*mw" / "2*mw" square accurately
    sig_mw = _canonical_prop_quad_signature(PropagatorDef("q1", "mw"), ("q1",), (), {}, {})
    sig_mw2 = _canonical_prop_quad_signature(PropagatorDef("q1", "mw2"), ("q1",), (), {}, {})
    sig_sqrt2 = _canonical_prop_quad_signature(PropagatorDef("q1", "Sqrt[2]*mw"), ("q1",), (), {}, {})
    sig_2mw = _canonical_prop_quad_signature(PropagatorDef("q1", "2*mw"), ("q1",), (), {}, {})
    assert sig_mw != sig_mw2
    assert dict(sig_sqrt2[1]) == {"mw^2": Fraction(-2)}
    assert dict(sig_2mw[1]) == {"mw^2": Fraction(-4)}

    backend = AbissBackend(workspace_root=tmp_path)
    spec_xi2 = ProcessCalculationSpec.model_validate(
        {
            "reaction": {"initial": ["e-", "e+"], "final": ["b", "bbar"]},
            "perturbative_order": {"loop_order": 1},
            "physics_scheme": {"quantum_gauge_xi": "2", "i0_prescription": "-i0"},
            "kinematics": {"mandelstam_point": {"s": "6561", "t": "-956"}},
        }
    )

    def _mk_sc(root: Path, fams: list[dict[str, Any]], checked: int = 1) -> ScalarInterferenceResult:
        return ScalarInterferenceResult(
            ir_root_dir=root,
            interferences_dir=root / "canonical_scalar_interferences",
            files_by_d0={},
            sha256_by_relpath={},
            roundtrip_report={"passed": True, "total_canon_ints_checked": checked, "checks": []},
            leakage_audit={"passed": True, "files_audited": 0, "details": []},
            immutability_report={"passed": True, "checked_files": 0, "mutated": []},
            raw_families_payload={"families": fams},
            job_id="unit-sc",
        )

    fam_xi2 = {
        "family_id": "fam_xi2_test",
        "loop_momenta": ["q1"],
        "external_momenta": ["p1", "p2", "p3"],
        "momentum_conservation": {"p4": "p1 + p2 - p3"},
        "scalar_product_rules": {
            "p1^2": "0",
            "p2^2": "0",
            "p3^2": "mb^2",
            "(p1+p2)^2": "s",
            "(p1-p3)^2": "t",
            "(p2-p3)^2": "2*mb^2 - s - t",
        },
        "propagators": [
            {"momentum": "q1", "mass": "Sqrt[2]*mw", "sign": 1},
            {"momentum": "q1 + p1", "mass": "0", "sign": 1},
        ],
        "dimension_channels_active": [4, 6],
        "kinematic_point": {"s": "6561", "t": "-956"},
        "kinematic_point_group": "pt_xi2",
        "family_group": spec_xi2.spec_id,
        "targets_by_d0": {"6": [[1, 1]]},
        "subsectors_by_d0": {"6": ["1pi_xi2"]},
    }
    res_xi2 = backend.export_families_and_targets(spec_xi2, _mk_sc(tmp_path / "xi2", [fam_xi2]), tmp_path / "xi2")
    assert sorted(res_xi2.bundle.families[0].mass_values.keys()) == ["mb", "mw"]
    assert res_xi2.bundle.families[0].i0_prescription == "-i0"
    reloaded = CanonicalFamilyBundle.from_files(res_xi2.canonical_families_path, res_xi2.canonical_targets_path)
    assert reloaded.families[0].i0_prescription == "-i0"
    # Only d0=6 has targets; empty d0=4 is NOT invented
    assert res_xi2.bundle.families[0].dimension_channels_active == (6,)

    # [A-P0-6]: Missing required mass in masses_GeV raises ValueError
    spec_missing_mw = spec_xi2.with_overrides(physics_scheme={"quantum_gauge_xi": "2", "masses_GeV": {"mb": "209/50"}})
    with pytest.raises(ValueError, match="Missing required mass"):
        backend.export_families_and_targets(spec_missing_mw, _mk_sc(tmp_path / "miss", [fam_xi2]), tmp_path / "miss")

    # [A-P0-5]: Reject decimal, rational, negative, and complex propagator masses
    for bad_mass in ("4.18", "209/50", "-5", "455053379865/5662350161 - 10973472751*I/10532049050"):
        bad_fam = {
            **fam_xi2,
            "family_id": "fam_bad_mass",
            "propagators": [{"momentum": "q1", "mass": bad_mass, "sign": 1}],
            "targets_by_d0": {"4": [[1]]},
        }
        with pytest.raises(ValueError, match="propagator mass"):
            backend.export_families_and_targets(spec_xi2, _mk_sc(tmp_path / "badm", [bad_fam]), tmp_path / "badm")

    # [A-P1-6]: Pairwise-cancelled 0-target family is dropped; vanishing subsector (checked==0) exports empty bundle
    cancelled_fam = {**fam_xi2, "family_id": "fam_cancelled", "targets_by_d0": {}}
    res_keep_one = backend.export_families_and_targets(
        spec_xi2,
        _mk_sc(tmp_path / "mix_can", [fam_xi2, cancelled_fam], checked=1),
        tmp_path / "mix_can",
    )
    assert [f.family_id for f in res_keep_one.bundle.families] == ["fam_xi2_test"]

    res_vanish = backend.export_families_and_targets(
        spec_xi2,
        _mk_sc(tmp_path / "vanish", [cancelled_fam], checked=0),
        tmp_path / "vanish",
    )
    assert res_vanish.bundle.families == ()

    with pytest.raises(ValueError, match="zero active families"):
        backend.export_families_and_targets(
            spec_xi2,
            _mk_sc(tmp_path / "bad_vanish", [cancelled_fam], checked=2),
            tmp_path / "bad_vanish",
        )


def test_resume_provenance_job_payload_hashing_and_failfast_status(tmp_path: Path) -> None:
    from unittest.mock import patch
    from hep_agent.backends.abiss.backend import AbissBackend

    mock_mod = tmp_path / "m.mod"
    mock_gen = tmp_path / "g.gen"
    mock_abiss = tmp_path / "Abiss.m"
    stage_dir = tmp_path / "disc/abiss_stage"
    stage_dir.mkdir(parents=True, exist_ok=True)
    for fp in (mock_mod, mock_gen, mock_abiss, stage_dir / "discovery_stage.m"):
        fp.write_text("1\n", encoding="utf-8")

    manifest_path = tmp_path / "disc/canonical_diagrams_manifest.json"
    manifest_data = {
        "schema_version": SCHEMA_DIAGRAMS_MANIFEST,
        "diagram_counts": {"loop_1pi_total": 1, "loop_1pr_total": 0, "loop_total": 1},
        "subsectors": [
            {
                "subsector_id": "1pi_box_1l_a2_as0_V1",
                "category": "1pi",
                "topology_class": "box_1l",
                "coupling_order": {"alpha": "2", "alpha_s": "0"},
                "gauge_subset": ["V1"],
                "diagram_indices": [1],
                "diagram_count": 1,
            }
        ],
        "zero_mass_policy": {
            "protected_external_masses": ["mb"],
            "zeroed_mass_symbols": ["me", "mu", "md", "mc", "ms"],
            "retain_closed_fermion_masses": True,
        },
    }
    atomic_json(manifest_path, manifest_data)
    disc = DiscoveryPartitionResult(
        manifest_path=manifest_path,
        manifest=manifest_data,
        closure_report={"passed": True},
        backend_stage_dir=stage_dir,
    )
    born_rep_p = tmp_path / "born_ref.json"
    atomic_json(born_rep_p, {"passed": True})
    born = BornReferenceResult(report_path=born_rep_p, report={"passed": True})

    spec_xi1 = ProcessCalculationSpec.model_validate(
        {
            "reaction": {"initial": ["e-", "e+"], "final": ["b", "bbar"]},
            "perturbative_order": {"loop_order": 2},
            "model": {"model_path": str(mock_mod), "generic_model_path": str(mock_gen)},
            "physics_scheme": {"quantum_gauge_xi": "1"},
            "backend": {"name": "abiss", "cpu_ids": [0, 1]},
        }
    )
    disc = _discovery_for(spec_xi1, disc)
    spec_xi2 = spec_xi1.with_overrides(physics_scheme={"quantum_gauge_xi": "2"})
    backend = AbissBackend(workspace_root=tmp_path, abiss_m=mock_abiss)

    # [A-NEW-P0-5]: Job IDs differentiate xi=1 vs xi=2 while remaining deterministic on identical payloads
    seen_job_ids: list[str] = []

    def _mock_born_ok(*, job_id: str, script_rel: str, work_dir: Path, env_extra: Any, timeout_seconds: int, cpu_ids: Any = None) -> dict[str, Any]:
        seen_job_ids.append(job_id)
        b_m = work_dir / "canonical_born_squared.m"
        b_m.write_text("EL^4 / s\n", encoding="utf-8")
        atomic_json(Path(env_extra["HEP_WS1_BORN_REP"]), {"passed": True, "born_expression_path": str(b_m),
                    "request_sha256": sha256_file(Path(env_extra["HEP_WS1_BORN_REQ"])),
                    "outputs_sha256": {str(b_m): sha256_file(b_m)}})
        return {"state": "SUCCEEDED", "exit_code": 0, "job_id": job_id}

    with patch.object(backend, "_run_wolfram_job", side_effect=_mock_born_ok):
        backend.compute_born_reference(spec_xi1, disc, tmp_path / "b_xi1_a", attempt="v1")
        backend.compute_born_reference(spec_xi1, disc, tmp_path / "b_xi1_a", attempt="v1")
        with pytest.raises(ValueError, match="provenance mismatch"):
            backend.compute_born_reference(spec_xi2, disc, tmp_path / "transplant")
        backend.compute_born_reference(spec_xi2, _discovery_for(spec_xi2, disc), tmp_path / "b_xi1_a", attempt="v1")
    assert seen_job_ids[0] == seen_job_ids[1]
    assert seen_job_ids[0] != seen_job_ids[2]

    # [A-P0-7]: Born rejects zeroed mass leakage (mc)
    def _mock_born_leak(*, job_id: str, script_rel: str, work_dir: Path, env_extra: Any, timeout_seconds: int, cpu_ids: Any = None) -> dict[str, Any]:
        b_m = work_dir / "canonical_born_squared.m"
        b_m.write_text("mc^2 * EL^4 / s^2\n", encoding="utf-8")
        atomic_json(Path(env_extra["HEP_WS1_BORN_REP"]), {"passed": True, "born_expression_path": str(b_m),
                    "request_sha256": sha256_file(Path(env_extra["HEP_WS1_BORN_REQ"])),
                    "outputs_sha256": {str(b_m): sha256_file(b_m)}})
        return {"state": "SUCCEEDED", "exit_code": 0, "job_id": job_id}

    with patch.object(backend, "_run_wolfram_job", side_effect=_mock_born_leak):
        with pytest.raises(CanonicalIRLeakageError, match="mc"):
            backend.compute_born_reference(spec_xi1, disc, tmp_path / "b_leak", attempt="v1")

    # [A-P0-4 -> P1] & [A-NEW-P1-1]: Reject passed=False on exit 0 AND reject FAILED job with stale passed=True report
    def _mock_born_passed_false(*, job_id: str, script_rel: str, work_dir: Path, env_extra: Any, timeout_seconds: int, cpu_ids: Any = None) -> dict[str, Any]:
        b_m = work_dir / "canonical_born_squared.m"
        b_m.write_text("0\n", encoding="utf-8")
        atomic_json(Path(env_extra["HEP_WS1_BORN_REP"]), {"passed": False, "error": "zero born", "born_expression_path": str(b_m)})
        return {"state": "SUCCEEDED", "exit_code": 0, "job_id": job_id}

    with patch.object(backend, "_run_wolfram_job", side_effect=_mock_born_passed_false):
        with pytest.raises(RuntimeError, match="zero born"):
            backend.compute_born_reference(spec_xi1, disc, tmp_path / "b_pfalse", attempt="v1")

    rt_dir = tmp_path / "rt_stale_check"
    stale_scratch = rt_dir / "rt_scratch_v1"
    stale_scratch.mkdir(parents=True, exist_ok=True)
    atomic_json(stale_scratch / "rt_report.json", {"passed": True, "stale": True})
    with patch.object(backend, "_run_wolfram_job", return_value={"state": "FAILED", "exit_code": 1, "job_id": "failed-rt"}):
        with pytest.raises(CanonicalIRRoundtripError):
            backend.verify_ir_roundtrip_live(spec_xi1, disc, tmp_path / "fams.json", [], rt_dir, attempt="v1")

    # [A-P0-1] & [A-P0-2]: Strict resume_step_b_dir and resume_interferences_dir provenance & shard-count checks
    bad_rb = tmp_path / "bad_step_b"
    bad_rb.mkdir(parents=True, exist_ok=True)
    (bad_rb / "step_b_00.m").write_text('<|"all_roundtrips_ok" -> True|>\n', encoding="utf-8")
    # Missing step_b_meta.json -> must raise ValueError
    with pytest.raises(ValueError, match="step_b_meta.json"):
        backend.compute_scalar_interferences(spec_xi1, disc, born, tmp_path / "s3_no_meta", resume_step_b_dir=bad_rb)

    common_sha = sha256_file(REPO_ROOT / "fixtures/process_compiler/ws1_common.wl")
    # Incomplete shard count (expected 2, only 1 file present) -> must raise ValueError
    atomic_json(
        bad_rb / "step_b_meta.json",
        {
            "expected_shards": 2,
            "completed_shards": 2,
            "spec_sha256": spec_xi1.spec_sha256(),
            "ws1_common_sha256": common_sha,
            "xi_Q": "1",
            "spinor_ordering": "ordering_ii",
            "subsector_ids": [],
        },
    )
    with pytest.raises(ValueError, match="shard count/name mismatch"):
        backend.compute_scalar_interferences(spec_xi1, disc, born, tmp_path / "s3_inc", resume_step_b_dir=bad_rb)

    # Cross-scheme xi_Q mismatch -> must raise ValueError
    (bad_rb / "step_b_01.m").write_text('<|"all_roundtrips_ok" -> True|>\n', encoding="utf-8")
    with pytest.raises(ValueError, match="provenance mismatch"):
        backend.compute_scalar_interferences(spec_xi2, _discovery_for(spec_xi2, disc), born, tmp_path / "s3_xi_mis", resume_step_b_dir=bad_rb)

    # resume_interferences_dir missing interferences_meta.json or wrong spinor_ordering -> must raise ValueError
    bad_ri = tmp_path / "bad_interf"
    bad_ri.mkdir(parents=True, exist_ok=True)
    with pytest.raises(ValueError, match="interferences_meta.json"):
        backend.compute_scalar_interferences(spec_xi1, disc, born, tmp_path / "s3_ri_nometa", resume_interferences_dir=bad_ri)
    atomic_json(
        bad_ri / "interferences_meta.json",
        {
            "expected_shards": 2,
            "completed_shards": 2,
            "spec_sha256": spec_xi1.spec_sha256(),
            "ws1_common_sha256": common_sha,
            "xi_Q": "1",
            "spinor_ordering": "ordering_i",
            "subsector_ids": [],
        },
    )
    with pytest.raises(ValueError, match="spinor_ordering"):
        backend.compute_scalar_interferences(spec_xi1, disc, born, tmp_path / "s3_ri_ord", resume_interferences_dir=bad_ri)


def test_prompt_parser_scientific_literals_and_static_audit_ast_wl_comments() -> None:
    from hep_agent.backends.base import _strip_wl_comments
    from hep_agent.process_compiler import _strip_python_comments_and_docstrings_for_code_scan

    # [A-NEW-P1-4] & [A-P1-7]: Scientific/Wolfram literals, case-insensitive keys, O(alpha_s^2), and target_digits > working_digits
    sp_sci = parse_process_spec_from_text("Compute e- e+ -> b b~ at 2-loop O(alpha_s^2) s=1e+4 t=-956/3 u=1*^2")
    assert sp_sci.kinematics.mandelstam_point == {"s": "1e+4", "t": "-956/3", "u": "1*^2"}
    assert [p.model_dump() for p in sp_sci.perturbative_order.amplitude_coupling_order.virtual] == [
        {"alpha": 1, "alpha_s": 2}
    ]

    sp_upper = parse_process_spec_from_text("e- e+ -> Z H 1-loop S=62500 T=-15000 O(alpha_s^1 * alpha^1)")
    assert sp_upper.kinematics.mandelstam_point == {"s": "62500", "t": "-15000"}
    assert [p.model_dump() for p in sp_upper.perturbative_order.amplitude_coupling_order.virtual] == [
        {"alpha": 1, "alpha_s": 1}
    ]

    with pytest.raises(ValueError, match="target_digits"):
        parse_process_spec_from_text("e- e+ -> b b~ 2-loop working_digits=70 target_digits=80")

    # [A-NEW-P1-5]: Python AST catches dict/method dispatch without false-flagging log calls inside if body
    slug = "bb" + "bar"
    assert len(_strip_python_comments_and_docstrings_for_code_scan(f'r = {{"{slug}": run_special}}[proc]')) == 1
    assert len(_strip_python_comments_and_docstrings_for_code_scan(f'r = dispatch.get("{slug}")')) == 1
    assert _strip_python_comments_and_docstrings_for_code_scan(f'if ready:\n    log("{slug}")\n') == []

    # [A-NEW-P1-5]: Wolfram comment stripper removes multiline (* ... *) while preserving line numbers & inline code
    wl_src = f'(* multiline\n{slug}\n*)\n(* inline *) If[proc === "{slug}", special[]]'
    stripped_lines = _strip_wl_comments(wl_src).splitlines()
    assert len(stripped_lines) == 4
    assert slug not in stripped_lines[1]
    assert slug in stripped_lines[3]


def test_wolfram_env_paclet_offline_and_scalar_interf_mass_leak_audit(tmp_path: Path) -> None:
    from unittest.mock import patch
    from hep_agent.backends.abiss.backend import AbissBackend

    fake_wk = tmp_path / "WolframKernel"
    fake_wk.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    mock_mod = tmp_path / "m.mod"
    mock_gen = tmp_path / "g.gen"
    mock_abiss = tmp_path / "Abiss.m"
    stage_dir = tmp_path / "disc/abiss_stage"
    stage_dir.mkdir(parents=True, exist_ok=True)
    for fp in (mock_mod, mock_gen, mock_abiss, stage_dir / "discovery_stage.m"):
        fp.write_text("1\n", encoding="utf-8")

    backend = AbissBackend(workspace_root=tmp_path, wolfram_bin=fake_wk, abiss_m=mock_abiss)

    # [A-P1-4]: Verify WOLFRAM_PACLET_ALLOW_INTERNET=0 is passed to JobRunner.submit
    captured_envs: list[dict[str, str]] = []
    with patch("hep_agent.backends.abiss.backend.JobRunner") as mock_jr_cls:
        jr_inst = mock_jr_cls.return_value
        jr_inst.submit.side_effect = lambda jid, **kw: captured_envs.append(dict(kw["env"])) or {"state": "RUNNING"}
        jr_inst.wait.return_value = {"state": "SUCCEEDED", "exit_code": 0}
        backend._run_wolfram_job(
            job_id="test-paclet-env",
            script_rel="fixtures/process_compiler/ws1_discover_and_partition.wls",
            work_dir=tmp_path / "wjob",
            env_extra={"FOO": "1"},
            timeout_seconds=30,
            cpu_ids=[0],
        )
    assert len(captured_envs) == 1
    assert captured_envs[0].get("WOLFRAM_PACLET_ALLOW_INTERNET") == "0"

    # [A-P0-7]: Spec-driven zeroed-mass leakage audit per emitted <sid>.m file
    manifest_p = tmp_path / "disc/canonical_diagrams_manifest.json"
    manifest_d = {
        "schema_version": SCHEMA_DIAGRAMS_MANIFEST,
        "diagram_counts": {"loop_1pi_total": 1, "loop_1pr_total": 0, "loop_total": 1},
        "subsectors": [
            {
                "subsector_id": "1pi_box_1l_a2_as0_V1",
                "category": "1pi",
                "topology_class": "box_1l",
                "coupling_order": {"alpha": "2", "alpha_s": "0"},
                "gauge_subset": ["V1"],
                "diagram_indices": [1],
                "diagram_count": 1,
            }
        ],
        "zero_mass_policy": {
            "protected_external_masses": ["mb"],
            "zeroed_mass_symbols": ["me", "mu", "md", "mc", "ms"],
            "retain_closed_fermion_masses": True,
        },
    }
    atomic_json(manifest_p, manifest_d)
    disc = DiscoveryPartitionResult(
        manifest_path=manifest_p,
        manifest=manifest_d,
        closure_report={"passed": True},
        backend_stage_dir=stage_dir,
    )
    born_rep = tmp_path / "born.json"
    atomic_json(born_rep, {"passed": True})
    born = BornReferenceResult(report_path=born_rep, report={"passed": True})
    spec_1l = ProcessCalculationSpec.model_validate(
        {
            "reaction": {"initial": ["e-", "e+"], "final": ["b", "bbar"]},
            "perturbative_order": {"loop_order": 1},
            "model": {"model_path": str(mock_mod), "generic_model_path": str(mock_gen)},
            "backend": {"name": "abiss", "cpu_ids": [0]},
        }
    )

    disc = _discovery_for(spec_1l, disc)

    def _make_interf_runner(expr_str: str, fam_prop_mass: str):
        def _run(*, job_id: str, script_rel: str, work_dir: Path, env_extra: Any, timeout_seconds: int, cpu_ids: Any = None) -> dict[str, Any]:
            req_d = read_json(Path(env_extra["HEP_WS1_INTERF_REQ"]))
            ir_r = Path(req_d["ir_root_dir"])
            d4 = ir_r / "canonical_scalar_interferences/dim4"
            d4.mkdir(parents=True, exist_ok=True)
            m_f = d4 / "1pi_box_1l_a2_as0_V1.m"
            m_f.write_text(expr_str, encoding="utf-8")
            families = [{
                "family_id": "fam_t1",
                "propagators": [{"momentum": "q1", "mass": fam_prop_mass, "sign": 1}],
            }]
            family_file = work_dir / "extracted_families.json"
            atomic_json(family_file, families)
            atomic_json(
                Path(env_extra["HEP_WS1_INTERF_REP"]),
                {
                    "passed": True,
                    "request_sha256": sha256_file(Path(env_extra["HEP_WS1_INTERF_REQ"])),
                    "outputs_sha256": {str(p): sha256_file(p) for p in (m_f, family_file)},
                    "all_roundtrips_residual_zero": True,
                    "total_canon_ints_checked": 1,
                    "roundtrip_checks": [],
                    "emitted_files_by_d0": {"4": {"1pi_box_1l_a2_as0_V1": str(m_f)}},
                    "families": families,
                },
            )
            return {"state": "SUCCEEDED", "exit_code": 0, "job_id": job_id}

        return _run

    # Case 1: mc appears in coefficient while family only has mass "mb" -> MUST fail CanonicalIRLeakageError!
    with patch.object(backend, "_run_wolfram_job", side_effect=_make_interf_runner('(mc^2 / s) * CanonInt["fam_t1", {1}]\n', "mb")):
        with pytest.raises(CanonicalIRLeakageError, match="mc"):
            backend.compute_scalar_interferences(spec_1l, disc, born, tmp_path / "ir_leak_mc", attempt="v1")

    # Case 2: mc appears in closed-charm-loop subsector where fam_t1 has propagator mass "mc" and retain_closed=True -> passes!
    with patch.object(backend, "_run_wolfram_job", side_effect=_make_interf_runner('(mc^2 / s) * CanonInt["fam_t1", {1}]\n', "mc")):
        sc_ok = backend.compute_scalar_interferences(spec_1l, disc, born, tmp_path / "ir_ok_mc", attempt="v1")
        assert sc_ok.leakage_audit["passed"] is True

    # Case 3: When masses_GeV["mc"] == "0" explicitly in spec, even fam_t1 with "mc" is forbidden -> fails!
    spec_mc_zero = spec_1l.with_overrides(
        physics_scheme={"masses_GeV": {**spec_1l.physics_scheme.masses_GeV, "mc": "0"}}
    )
    with patch.object(backend, "_run_wolfram_job", side_effect=_make_interf_runner('(mc^2 / s) * CanonInt["fam_t1", {1}]\n', "mc")):
        with pytest.raises(CanonicalIRLeakageError, match="mc"):
            backend.compute_scalar_interferences(spec_mc_zero, _discovery_for(spec_mc_zero, disc), born, tmp_path / "ir_zero_mc", attempt="v1")


def test_stage2_speedup_a_phase0_precompile_provenance_and_dynamic_queue_bijection(tmp_path: Path) -> None:
    from unittest.mock import patch
    from hep_agent.backends.abiss.backend import AbissBackend

    mock_mod = tmp_path / "m.mod"
    mock_gen = tmp_path / "g.gen"
    mock_abiss = tmp_path / "Abiss.m"
    stage_dir = tmp_path / "disc/abiss_stage"
    stage_dir.mkdir(parents=True, exist_ok=True)
    for fp in (mock_mod, mock_gen, mock_abiss, stage_dir / "discovery_stage.m"):
        fp.write_text("1\n", encoding="utf-8")

    manifest_p = tmp_path / "disc/canonical_diagrams_manifest.json"
    manifest_d = {
        "schema_version": SCHEMA_DIAGRAMS_MANIFEST,
        "diagram_counts": {"loop_1pi_total": 3, "loop_1pr_total": 0, "loop_total": 3},
        "subsectors": [
            {
                "subsector_id": "1pi_box_1l_a2_as0_V1",
                "category": "1pi",
                "topology_class": "box_1l",
                "coupling_order": {"alpha": "2", "alpha_s": "0"},
                "gauge_subset": ["V1"],
                "diagram_indices": [1, 2, 3],
                "diagram_count": 3,
            }
        ],
        "zero_mass_policy": {
            "protected_external_masses": ["mb"],
            "zeroed_mass_symbols": ["me", "mu", "md", "mc", "ms"],
            "retain_closed_fermion_masses": True,
        },
    }
    atomic_json(manifest_p, manifest_d)
    disc_base = DiscoveryPartitionResult(
        manifest_path=manifest_p,
        manifest=manifest_d,
        closure_report={"passed": True},
        backend_stage_dir=stage_dir,
    )
    born_rep = tmp_path / "born.json"
    atomic_json(born_rep, {"passed": True})
    born = BornReferenceResult(report_path=born_rep, report={"passed": True})

    # Multi-core 1-loop (and 2-loop) spec automatically triggers Phase-0 + sharded dynamic queue
    spec_sharded = ProcessCalculationSpec.model_validate(
        {
            "reaction": {"initial": ["e-", "e+"], "final": ["b", "bbar"]},
            "perturbative_order": {"loop_order": 1},
            "model": {"model_path": str(mock_mod), "generic_model_path": str(mock_gen)},
            "backend": {"name": "abiss", "cpu_ids": [0, 1]},
        }
    )
    disc = _discovery_for(spec_sharded, disc_base)
    backend = AbissBackend(workspace_root=tmp_path, abiss_m=mock_abiss)

    seen_p0_keys: list[str] = []
    seen_job_ids: list[str] = []
    corrupt_queue_mode: str | None = None

    def _mock_sharded_wolfram(*, job_id: str, script_rel: str, work_dir: Path, env_extra: Any, timeout_seconds: int, cpu_ids: Any = None) -> dict[str, Any]:
        seen_job_ids.append(job_id)
        req_p = Path(env_extra["HEP_WS1_INTERF_REQ"])
        rep_p = Path(env_extra["HEP_WS1_INTERF_REP"])
        req_d = read_json(req_p)
        mode = req_d["mode"]
        scratch = Path(req_d["scratch_dir"])

        if mode == "precompile_step_a":
            seen_p0_keys.append(req_d["precompile_key_sha256"])
            b_path = Path(req_d["precompiled_bundle_path"])
            b_path.parent.mkdir(parents=True, exist_ok=True)
            b_path.write_text("mx-bundle\n", encoding="utf-8")
            b_sha = sha256_file(b_path)
            atomic_json(
                rep_p,
                {
                    "passed": True,
                    "mode": mode,
                    "request_sha256": sha256_file(req_p),
                    "outputs_sha256": {str(b_path): b_sha},
                    "bundle_path": str(b_path),
                    "bundle_sha256": b_sha,
                    "active_pair_count": 3,
                },
            )
        elif mode == "shard_step_a":
            assert Path(req_d["precompiled_bundle_path"]).is_file()
            assert req_d["precompiled_bundle_sha256"] == sha256_file(Path(req_d["precompiled_bundle_path"]))
            assert req_d["precompile_key_sha256"] == seen_p0_keys[-1]
            idx = int(req_d["shard_index"])
            s_out = Path(req_d["shard_step_a_json"])
            if corrupt_queue_mode == "drop_step_a":
                claimed = [1] if idx == 0 else [2]  # drops index 3!
            else:
                claimed = [1, 3] if idx == 0 else [2]
            pairs = [[c, 1, "1pi_box_1l_a2_as0_V1"] for c in claimed]
            out_files = [s_out]
            prop_map: dict[str, list[str]] = {}
            for slot, j, _ in pairs:
                c_name = f"Contribution_{slot}_{j}.m"
                prop_map[c_name] = ["Abiss`PropList[KiraPropagator[q1, mb]]"]
                for dd in (4, 6, 8):
                    cf = scratch / "interferences" / f"dim{dd}" / c_name
                    cf.parent.mkdir(parents=True, exist_ok=True)
                    cf.write_text("{1, 1}\n" if dd == 4 else "{0, 0}\n", encoding="utf-8")
                    out_files.append(cf)
            atomic_json(
                s_out,
                {
                    "passed": True,
                    "shard_index": idx,
                    "claimed_indices": claimed,
                    "nonzero_pairs": pairs,
                    "prop_lists_by_file": prop_map,
                },
            )
            atomic_json(
                rep_p,
                {
                    "passed": True,
                    "mode": mode,
                    "request_sha256": sha256_file(req_p),
                    "outputs_sha256": {str(p): sha256_file(p) for p in out_files},
                    "claimed_indices": claimed,
                },
            )
        elif mode == "complete_families":
            assert Path(req_d["prop_lists_index_path"]).is_file()
            in_dir = scratch / "input"
            in_dir.mkdir(parents=True, exist_ok=True)
            f_m = in_dir / "integral_families.m"
            f_m.write_text("userIntegralFamiliesNames = {fam1};\n", encoding="utf-8")
            atomic_json(
                rep_p,
                {
                    "passed": True,
                    "mode": mode,
                    "request_sha256": sha256_file(req_p),
                    "outputs_sha256": {str(f_m): sha256_file(f_m)},
                },
            )
        elif mode == "shard_step_b":
            idx = int(req_d["shard_index"])
            s_m = Path(req_d["shard_step_b_m"])
            s_m.parent.mkdir(parents=True, exist_ok=True)
            s_m.write_text('<|"all_roundtrips_ok" -> True|>\n', encoding="utf-8")
            claimed_b = [1] if corrupt_queue_mode == "dup_step_b" else ([1, 3] if idx == 0 else [2])
            atomic_json(
                rep_p,
                {
                    "passed": True,
                    "mode": mode,
                    "request_sha256": sha256_file(req_p),
                    "outputs_sha256": {str(s_m): sha256_file(s_m)},
                    "claimed_indices": claimed_b,
                },
            )
        elif mode == "finalize_ir":
            ir_r = Path(req_d["ir_root_dir"])
            d4 = ir_r / "canonical_scalar_interferences/dim4"
            d4.mkdir(parents=True, exist_ok=True)
            m_f = d4 / "1pi_box_1l_a2_as0_V1.m"
            m_f.write_text('(EL^4 / s) * CanonInt["fam_t1", {1}]\n', encoding="utf-8")
            families = [{"family_id": "fam_t1", "propagators": [{"momentum": "q1", "mass": "mb", "sign": 1}]}]
            fam_f = scratch / "extracted_families.json"
            atomic_json(fam_f, families)
            atomic_json(
                rep_p,
                {
                    "passed": True,
                    "request_sha256": sha256_file(req_p),
                    "outputs_sha256": {str(p): sha256_file(p) for p in (m_f, fam_f)},
                    "all_roundtrips_residual_zero": True,
                    "total_canon_ints_checked": 1,
                    "roundtrip_checks": [],
                    "emitted_files_by_d0": {"4": {"1pi_box_1l_a2_as0_V1": str(m_f)}},
                    "families": families,
                },
            )
        return {"state": "SUCCEEDED", "exit_code": 0, "job_id": job_id}

    with patch.object(backend, "_run_wolfram_job", side_effect=_mock_sharded_wolfram):
        res1 = backend.compute_scalar_interferences(spec_sharded, disc, born, tmp_path / "sh_ok", attempt="a1")
        assert res1.raw_families_payload["parallel_stage3_telemetry"]["num_shards_step_a"] == 2
        assert "step_p0_precompile_seconds" in res1.raw_families_payload["parallel_stage3_telemetry"]
        jobs_first = list(seen_job_ids)
        seen_job_ids.clear()

        # Idempotent repeat submission produces identical deterministic job IDs & precompile_key_sha256!
        backend.compute_scalar_interferences(spec_sharded, disc, born, tmp_path / "sh_ok", attempt="a1")
        assert sorted(seen_job_ids) == sorted(jobs_first)
        assert seen_p0_keys[0] == seen_p0_keys[1]

        # Mutating model file or xi_Q produces a distinct Phase-0 precompile_key_sha256
        mock_mod.write_text("2\n", encoding="utf-8")
        backend.compute_scalar_interferences(spec_sharded, disc, born, tmp_path / "sh_mod2", attempt="a1")
        assert seen_p0_keys[-1] != seen_p0_keys[0]

        # Dropped Step-A queue item fails fast with RuntimeError
        corrupt_queue_mode = "drop_step_a"
        with pytest.raises(RuntimeError, match="Step-A dynamic queue partition mismatch"):
            backend.compute_scalar_interferences(spec_sharded, disc, born, tmp_path / "sh_bad_a", attempt="a2")

        # Duplicated/incomplete Step-B queue item fails fast with RuntimeError
        corrupt_queue_mode = "dup_step_b"
        with pytest.raises(RuntimeError, match="Step-B dynamic queue partition mismatch"):
            backend.compute_scalar_interferences(spec_sharded, disc, born, tmp_path / "sh_bad_b", attempt="a3")
