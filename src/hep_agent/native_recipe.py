"""Native archived NLO assembly with independently scoped Ward/UV checks.

The production amplitude comes from the team's original ABISS sectors.  The
independent check branch may use FormCalc; it does not replace the producer.
Fresh contribution generation is the separate native_abiss stage interface.
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import sys
from typing import Literal
from uuid import uuid4

from .bbbar_recipe import BBbarInput, BUDGETS, LABELS as CHECK_LABELS, snapshot_sources
from .native_assembly import PROFILE, NATIVE_SCOPE, native_bbbar_manifest, prepare_native_assembly, freeze_native_sources
from .paths import Workspace, atomic_json, identifier
from .schemas import ProcessSpec, TaskSpec

CHECKS = ['ward_aa', 'ward_neutral', 'ward_photon_bb', 'ward_z_bb',
          'ward_lepton', 'uv_qcd', 'uv_ew']
STAGES = [*CHECKS, 'ward_review', 'native_assembly']
DEPENDENCIES = {key: (['ward_photon_bb'] if key == 'ward_z_bb' else []) for key in CHECKS}
DEPENDENCIES.update(ward_review=CHECKS, native_assembly=['ward_review'])
LABELS = {**CHECK_LABELS, 'native_assembly': '原生 NLO 系数、主积分与反项装配'}


class NativeBBbarInput(BBbarInput):
    profile_id: Literal['bbbar-native-nlo-fixedpoint-v1'] = PROFILE
    source_mode: Literal['archived_native_coefficients'] = 'archived_native_coefficients'


def native_profile_contract() -> dict:
    return {'stages': STAGES, 'dependencies': DEPENDENCIES,
            'pending': native_bbbar_manifest()['limitations']}


def native_recipe_profile() -> dict:
    manifest = native_bbbar_manifest()
    return {'profile_id': PROFILE, 'label': 'bb̄ BFM · 原生 ABISS 一圈干涉',
            'scope': NATIVE_SCOPE, 'defaults': NativeBBbarInput().model_dump(),
            'schema': NativeBBbarInput.model_json_schema(), 'manifest': manifest,
            'pending_capabilities': manifest['limitations'],
            'stages': [{'task_id': s, 'label': LABELS[s], 'depends_on': DEPENDENCIES[s],
                        'requires_review': s == 'ward_review'} for s in STAGES],
            'resources': {'cpu_ids': [100], 'max_concurrent_tasks': 1},
            'source_policy': 'Original ABISS NLO coefficient files including all four neutral self-energy files; same-point AMFlow masters and the existing CT library.',
            'check_policy': 'Independent registered Ward/UV adapters; their reports specify their own kinematics and algebra. Passing these does not establish a universal gamma5 scheme conversion.'}


def compile_native_run(root: str | Path, inputs: NativeBBbarInput | dict | None = None, *,
                       execution_mode: Literal['research', 'integration_test'] = 'research',
                       run_id: str | None = None, cpu_ids: list[int] | None = None) -> dict:
    inputs = NativeBBbarInput.model_validate(inputs or {})
    if execution_mode not in {'research', 'integration_test'}:
        raise ValueError('Unsupported execution mode')
    workspace = Workspace(root)
    run_id = run_id or 'native-bbbar-' + datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S-') + uuid4().hex[:6]
    identifier(run_id)
    if len(run_id) > 60:
        raise ValueError('Native run_id must be at most 60 characters')
    run = workspace.writable(Path('runs') / run_id)
    code = run / 'code'
    cpus = [100] if cpu_ids is None else cpu_ids
    python = workspace.root / '.venv/bin/python'
    python = str(python if python.is_file() else Path(sys.executable))
    parameters = inputs.parameters()
    manifest = native_bbbar_manifest()
    workspace.directory('runs')
    run.mkdir()
    frozen = freeze_native_sources(workspace.root, run / 'inputs')
    snapshot_sources(code)
    plan = []
    for stage in STAGES:
        output = run / stage
        if stage == 'native_assembly':
            task = prepare_native_assembly(workspace.root, output, code_root=code,
                                           cpu_ids=cpus, manifest_path=frozen['manifest_path'])['task']
            task['depends_on'] = DEPENDENCIES[stage]
        else:
            argv = [python, str(code / 'scripts/bbbar_recipe_stage.py'), '--root', str(workspace.root),
                    '--input', str(run / 'input.json'), '--stage', stage, '--output', str(output)]
            for dependency in DEPENDENCIES[stage]:
                argv += ['--' + dependency.replace('_', '-') + '-report', str(run / dependency / 'report.json')]
            task = TaskSpec(task_id=stage, argv=argv, cwd=str(run), output_dir=str(output),
                            report_path=str(output / 'report.json'), depends_on=DEPENDENCIES[stage],
                            requires_review=stage == 'ward_review', timeout_seconds=BUDGETS[stage],
                            cpu_ids=cpus, env={'HEP_CODE_ROOT': str(code), 'PYTHONPATH': str(code / 'src')}).model_dump()
        plan.append(TaskSpec.model_validate(task).model_dump())
    spec = ProcessSpec(process='e- e+ -> b bbar', contribution='One-loop QCD/EW ordered Born interference',
                       profile_id=PROFILE, execution_mode=execution_mode,
                       framework='background_field', model='SMbgfQCD_Anglerfish_Modified',
                       approximation='Native sector-specific SetZeroMassParticles and kinematics; massless incoming electrons; stable massive bottom; unit CKM',
                       scope=NATIVE_SCOPE, target_digits=15, dimension_bases=[4, 6], parameters=parameters,
                       max_concurrent_tasks=1, failure_policy='stop', physics_definition_confirmed=False,
                       conventions={**manifest['normalization'], 'gamma5': 'Kreimer in original ABISS interference coefficients',
                                    'mass_scheme': inputs.mass_scheme, 'tadpole_scheme': inputs.tadpole_scheme,
                                    'finite_remainder': inputs.finite_scheme,
                                    'amplitude_generation': 'archived native ABISS coefficients',
                                    'FormCalc': manifest['independence']['FormCalc']},
                       dimension_requirements='Original D4/D6 coefficient consumers with explicit MI coverage and Laurent checks',
                       epsilon_depth=manifest['epsilon'], pending_capabilities=manifest['limitations'],
                       source_manifest=frozen['manifest_path'], frozen_inputs=frozen).model_dump()
    atomic_json(run / 'input.json', parameters)
    atomic_json(run / 'native_sources.json', manifest)
    atomic_json(run / 'spec.json', spec)
    atomic_json(run / 'plan.json', plan)
    return {'run_id': run_id, 'spec': spec, 'plan': plan, 'parameters': parameters,
            'title': inputs.title.strip() or 'bb̄ BFM · 原生 ABISS 一圈干涉 · s=6561, t=−956'}
