"""Visible natural-language planning over explicitly registered physics capabilities.

The model proposes a PhysicsSpec; it cannot approve or launch a calculation.
Only public summaries and tool events are exposed, never private reasoning.
"""
from __future__ import annotations

import json
from contextlib import closing
from pathlib import Path
import time
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .bbbar_recipe import BBbarInput, PROFILE_ID as BBBAR_PROFILE_ID, recipe_profile
from .native_recipe import NativeBBbarInput, native_recipe_profile
from .native_assembly import PROFILE as NATIVE_PROFILE
from .compiler import CalculationInput
from .paths import Workspace


class PlannerError(RuntimeError):
    """Safe, user-visible model or planning failure."""


class TaskProposal(BaseModel):
    model_config = ConfigDict(extra='forbid')
    stage: str
    label: str
    purpose: str


class PhysicsProposal(BaseModel):
    model_config = ConfigDict(extra='forbid')
    schema_version: Literal[1] = 1
    process: str
    final_state: list[str]
    framework: Literal['background_field']
    model: str
    requested_contribution: Literal['born_gamma_z', 'single_qcd_vertex_benchmark', 'one_loop_qcd_ew_ordered_interference', 'mixed_qcd_ew_two_loop_virtual', 'other']
    loop_order: int = Field(ge=0, le=10)
    approximations: list[str]
    parameters: dict | None
    profile_id: Literal['ttbar_born_v1', 'ttbar_single_vertex_v1', 'bbbar_bfm_reference_v3', 'bbbar-native-nlo-fixedpoint-v1'] | None
    scope: str
    included_contributions: list[str]
    excluded_contributions: list[str]
    assumptions: list[str]
    human_checks: list[str]
    required_capabilities: list[str]
    missing_capabilities: list[str]
    unresolved_questions: list[str]
    executable: bool
    rationale: str = Field(max_length=6000)
    task_plan: list[TaskProposal]


TTBAR_PARAMETERS = CalculationInput().parameters()
BBBAR_PARAMETERS = {key: value for key, value in BBbarInput().parameters().items() if key != 'profile_id'}
TTBAR_APPROXIMATIONS = ['massless_electron', 'stable_on_shell_top', 'zero_Z_width']
BBBAR_APPROXIMATIONS = ['massless_external_electron', 'stable_on_shell_bottom',
                        'internal_lepton_masses_retained', 'unit_CKM', 'quantum_gauge_xi_1']
_bbbar_profile = recipe_profile(BBBAR_PROFILE_ID)

PROFILES = {
    'ttbar_born_v1': {
        'requested_contribution': 'born_gamma_z', 'loop_order': 0,
        'stages': ['born'],
        'scope': 'Stable on-shell ttbar gamma/Z Born squared amplitude only; no loop correction or cross section.',
        'included': ['gamma/Z Born and interference', 'independent Dirac-trace comparison'],
        'excluded': ['loop corrections', 'counterterms', 'real radiation', 'cross section'],
    },
    'ttbar_single_vertex_v1': {
        'requested_contribution': 'single_qcd_vertex_benchmark', 'loop_order': 1,
        'stages': ['born', 'vertex', 'ward', 'boundary', 'transport', 'assembly'],
        'scope': 'Stable on-shell ttbar gamma/Z Born plus one bare photon-mediated QCD vertex ordered interference; not a complete one-loop or two-loop amplitude.',
        'included': ['gamma/Z Born', 'one bare photon-mediated top QCD vertex', 'two local Ward projections with negative controls', 'reused validated Euclidean boundary', 'finite-epsilon C++ transport and independent MI checks'],
        'excluded': ['complete one-loop amplitude', 'two-loop amplitude', 'complete BFM Ward identity', 'counterterms', 'real radiation', 'cross section'],
    },
    BBBAR_PROFILE_ID: {
        'requested_contribution': 'one_loop_qcd_ew_ordered_interference', 'loop_order': 1,
        'stages': [task['task_id'] for task in _bbbar_profile['stages']],
        'scope': _bbbar_profile['scope'],
        'included': ['one-loop QCD/EW spin-averaged fixed-colour ordered Born interference at the original fixed point',
                     'archived original vertex, box and counterterm consumers plus freshly generated neutral self-energies',
                     'registered neutral two-point/Goldstone/tadpole, on-shell bottom and off-shell massless-electron Ward checks with local CMS field CTs',
                     'independent uncontracted QCD/EW vertex UV checks',
                     'predicted IR poles and named minimal-poles finite remainder'],
        'excluded': ['combined QCD/EW full helicity amplitude', 'arbitrary-point evaluation or parameter scans',
                     'two-loop amplitude', 'real radiation or inclusive cross section',
                     'full-scattering quantum gauge-parameter independence',
                     'independent archived finite gamma5/CMS matching from UV checks alone'],
        'process': 'e- e+ -> b bbar', 'final_state': ['b', 'bbar'],
        'fixed_approximations': BBBAR_APPROXIMATIONS,
        'input_fields': list(BBBAR_PARAMETERS), 'default_parameters': BBBAR_PARAMETERS,
        'parameter_rules': 'Only s=6561 GeV^2, t=-956 GeV^2, mb=209/50 GeV, mu=1 GeV and target_digits=15; all six scheme/normalization strings must match the catalog. Equivalent exact numerical strings are canonicalized.',
        'fixed_assumptions': ['This plan uses only the original fixed reference point; a different requested point is unsupported.',
                              'Complex masses use the original rational inputs; the tadpole scheme is PRTS and gamma5 is Kreimer.',
                              'The result is spin-averaged fixed-colour ordered interference, with no extra Nc or 2 Re.',
                              'EL, GS and hadronic DeltaAlpha/alpha retain the original symbolic convention.',
                              'The finite remainder uses minimal-poles subtraction; it is not an inclusive observable.'],
        'pending_capabilities': _bbbar_profile['pending_capabilities'],
        'validation_evidence': 'The shared thirteen-stage v2 chain executed completely; v3 adds an independently executed lepton adapter (77/77 checks) and tested version/DAG contracts. A full fourteen-stage v3 rerun is not claimed.',
    },
}

_native_profile = native_recipe_profile()
_native_parameters = {k: v for k, v in NativeBBbarInput().parameters().items() if k != 'profile_id'}
PROFILES[NATIVE_PROFILE] = {
    'requested_contribution': 'one_loop_qcd_ew_ordered_interference', 'loop_order': 1,
    'stages': [s['task_id'] for s in _native_profile['stages']],
    'scope': _native_profile['scope'],
    'included': ['original native ABISS one-loop coefficients including both neutral self-energy sectors in D4 and D6',
                 'same-point AMFlow master integrals and existing OS/CMS counterterms',
                 'separately scoped neutral, bottom and lepton Ward checks and independent vertex UV checks',
                 'ordered Born interference and named minimal-poles IR remainder'],
    'excluded': ['full helicity amplitudes', 'new-point generation or scans', 'two-loop amplitude',
                 'real radiation or inclusive cross section', 'regeneration of all archived NLO coefficients or CT constants'],
    'process': 'e- e+ -> b bbar', 'final_state': ['b', 'bbar'],
    'fixed_approximations': BBBAR_APPROXIMATIONS,
    'input_fields': list(_native_parameters), 'default_parameters': _native_parameters,
    'parameter_rules': PROFILES[BBBAR_PROFILE_ID]['parameter_rules'] + ' source_mode must be archived_native_coefficients.',
    'fixed_assumptions': [*PROFILES[BBBAR_PROFILE_ID]['fixed_assumptions'],
                          'Native sector coefficients are consumed directly; FormCalc remains an independent check branch.'],
    'pending_capabilities': _native_profile['pending_capabilities'],
    'validation_evidence': 'Run-local source manifests and native assembly reports record actual validation; final human acceptance is separate.',
    'preferred_for_native_abiss': True,
}

for _name in ('ttbar_born_v1', 'ttbar_single_vertex_v1'):
    PROFILES[_name].update(process='e- e+ -> t tbar', final_state=['t', 'tbar'],
        fixed_approximations=TTBAR_APPROXIMATIONS, input_fields=list(TTBAR_PARAMETERS),
        default_parameters=TTBAR_PARAMETERS,
        parameter_rules='Exact decimal or rational strings; 4.01 <= (sqrt_s_GeV/mt_GeV)^2 <= 100; -1 <= cos_theta <= 1; target_digits=15.',
        fixed_conventions={'born_e': '1', 'MZ_GeV': '91.1876', 'sin2thetaW': '0.23122',
                           'vertex_EL_GS': '1', 'vertex_colour': 'fixed diagonal; CF=4/3',
                           'vertex_muR': 'mt', 'vertex_interference': 'ordered; no extra Nc or 2 Re'})


def capability_catalog() -> dict:
    return {
        'framework': 'background_field', 'model': 'SMbgfQCD_Anglerfish_Modified',
        'supported_processes': ['e- e+ -> t tbar', 'e- e+ -> b bbar'],
        'profiles': PROFILES,
        'parameter_policy': 'Conventions and input fields are profile-specific. Never transfer ttbar defaults to bbbar or silently move a requested point to the supported reference point.',
        'unimplemented': [
            'arbitrary e- e+ -> X X adapters', 'complete mixed QCD-EW two-loop virtual amplitude',
            'generic-process or full-scattering quantum gauge-parameter independence checks beyond the explicitly listed Ward nodes',
            'general new-family DE and absolute-boundary generation',
        ],
        'counterterm_evidence': 'Some symbolic second-order BFM counterterm vertices exist in the installed model; full constant providers, insertion coverage and validation are not established.',
        'review': 'A proposal never approves or submits science. An explicit UI action creates a plan; original human gates remain.',
    }


def validate_profile_parameters(profile_id: str, parameters: dict) -> dict:
    capability = PROFILES.get(profile_id)
    if capability is None:
        raise ValueError('Executable proposals require a registered profile.')
    if not isinstance(parameters, dict) or set(parameters) != set(capability['input_fields']):
        raise ValueError('Executable proposals need all explicit parameter fields for the selected profile.')
    if profile_id in {BBBAR_PROFILE_ID, NATIVE_PROFILE}:
        checked = (NativeBBbarInput if profile_id == NATIVE_PROFILE else BBbarInput).model_validate({**parameters, 'profile_id': profile_id}).parameters()
        return {key: value for key, value in checked.items() if key != 'profile_id'}
    return CalculationInput.model_validate({**parameters, 'profile_id': profile_id}).parameters()


def validate_proposal(data: dict) -> dict:
    proposal = PhysicsProposal.model_validate(data)
    if proposal.executable:
        if proposal.profile_id not in PROFILES:
            raise ValueError('Executable proposals require a registered profile.')
        capability = PROFILES[proposal.profile_id]
        if proposal.process != capability['process'] or proposal.final_state != capability['final_state']:
            raise ValueError('The process and final state must match the selected registered profile.')
        if proposal.model != 'SMbgfQCD_Anglerfish_Modified':
            raise ValueError('This executable profile requires the validated BFM model.')
        if (proposal.requested_contribution != capability['requested_contribution']
                or proposal.loop_order != capability['loop_order']):
            raise ValueError('The requested contribution cannot be silently replaced by a smaller profile.')
        required = set(capability['fixed_approximations'])
        if set(proposal.approximations) != required:
            raise ValueError('Executable approximations must match the validated profile approximations exactly.')
        if proposal.missing_capabilities or proposal.unresolved_questions:
            raise ValueError('Resolve missing capabilities and physical questions before an executable proposal.')
        proposal.parameters = validate_profile_parameters(proposal.profile_id, proposal.parameters)
        if [task.stage for task in proposal.task_plan] != capability['stages']:
            raise ValueError('Task stages must match the selected registered profile.')
        proposal.scope = capability['scope']
        proposal.included_contributions = list(capability['included'])
        proposal.excluded_contributions = list(capability['excluded'])
        if proposal.profile_id in {BBBAR_PROFILE_ID, NATIVE_PROFILE}:
            proposal.assumptions = list(capability['fixed_assumptions'])
        proposal.human_checks = ['plan_review', 'scientific_review'] if proposal.loop_order == 0 else ['plan_review', 'ward_task_review', 'scientific_review']
    elif not proposal.missing_capabilities and not proposal.unresolved_questions:
        raise ValueError('A non-executable proposal must identify the missing capability or unresolved physical input.')
    return proposal.model_dump()


def private_settings(root: Path | str) -> dict[str, str]:
    path = Workspace(root).writable('config/model.env')
    if not path.is_file():
        raise PlannerError('Model configuration is missing in the private workspace settings.')
    settings = {}
    for line in path.read_text().splitlines():
        if line and not line.startswith('#'):
            name, value = line.split('=', 1)
            if name in {'HEP_MODEL', 'HEP_REASONING_EFFORT', 'OPENAI_BASE_URL', 'OPENAI_API_KEY'}:
                settings[name] = value
    if not settings.get('HEP_MODEL') or not settings.get('OPENAI_API_KEY'):
        raise PlannerError('Model name or API credential is not configured.')
    return settings


def model_status(root: Path | str) -> dict:
    try:
        settings = private_settings(root)
    except PlannerError:
        settings = {}
    result = {'configured': bool(settings), 'model': settings.get('HEP_MODEL'),
              'reasoning_effort': settings.get('HEP_REASONING_EFFORT'), 'api_mode': 'responses',
              'web_planning_enabled': True}
    path = Workspace(root).writable('runtime/model/last_connection_probe.json')
    try:
        probe = json.loads(path.read_text())
        if isinstance(probe, dict):
            public = {key: probe[key] for key in ('model', 'checked_at', 'error_type', 'error_message')
                      if isinstance(probe.get(key), str)}
            if isinstance(probe.get('passed'), bool):
                public['passed'] = probe['passed']
            if public:
                result['last_connection_probe'] = public
    except (OSError, ValueError):
        pass
    return result


def plan_intent(root: Path | str, prompt: str, on_event) -> dict:
    """Run a real Deep Agents proposal loop with evidence-only public events."""
    from deepagents import create_deep_agent
    from langchain_core.callbacks import BaseCallbackHandler
    from langchain_core.messages import HumanMessage
    from langchain_core.tools import tool
    from .research import build_research_model

    settings = private_settings(root)
    accepted = []
    started = time.monotonic()
    calls = 0

    @tool
    def describe_capabilities() -> dict:
        """Read the actual executable profiles, fixed conventions and missing physics capabilities."""
        on_event('tool_result', '读取已验证的计算能力和固定物理约定', {'tool': 'describe_capabilities', 'profiles': list(PROFILES)})
        return capability_catalog()

    @tool
    def propose_calculation(proposal: dict) -> dict:
        """Validate and record one PhysicsProposal. This does not run or approve any science."""
        try:
            value = validate_proposal(proposal)
        except ValueError as exc:
            on_event('proposal_rejected', '计算规格校验未通过，返回模型修正', {'validation_error': str(exc)[:1800]})
            return {'accepted': False, 'error': str(exc), 'proposal_schema': PhysicsProposal.model_json_schema()}
        accepted.append(value)
        on_event('proposal', '模型已提交可审阅的物理计算规格', {'executable': value['executable'], 'profile_id': value['profile_id'], 'rationale': value['rationale']})
        return {'accepted': True, 'executable': value['executable'], 'profile_id': value['profile_id'],
                'instruction': 'Proposal recorded. Finish with one short user-facing sentence; no further tool calls.'}

    class Events(BaseCallbackHandler):
        def on_chat_model_start(self, serialized, messages, **kwargs):
            nonlocal calls
            calls += 1
            on_event('model_request', '请求模型选择计算方案', {'call': calls, 'model': settings['HEP_MODEL'],
                     'reasoning_effort': settings.get('HEP_REASONING_EFFORT')})

        def on_llm_end(self, response, **kwargs):
            on_event('model_response', '模型响应已返回', {'call': calls})

        def on_tool_start(self, serialized, input_str, **kwargs):
            on_event('tool_call', '模型调用规划工具', {'tool': serialized.get('name')})

    system = (
        'You prepare reviewable physics calculation specifications for a high-energy physics workbench. '
        'Only background-field (BGF/BFM) calculations are in scope. First call describe_capabilities. '
        'Then interpret the user request exactly, and call propose_calculation with the schema below. '
        'Preserve the requested process, loop order, contribution and physical assumptions. '
        'Use the registered Born-only profile for a Born-only request. The six-stage profile is only '
        'for an explicitly requested single bare QCD vertex benchmark, never a substitute for full one/two-loop physics. '
        'The bbbar reference profile is a fixed-point one-loop QCD/EW ordered-interference chain with its listed Ward/UV/IR checks. '
        'Use it only for an explicitly accepted original reference point and this observable; never replace a full-helicity, arbitrary-point or two-loop request with it. '
        'Unknown final states, full two-loop calculations, unregistered Ward scopes or unavailable conventions '
        'must produce executable=false, missing_capabilities or unresolved_questions, and an honest task_plan. '
        'Never claim complete Ward validation from the two local benchmark projections. '
        'Use the selected profile input_fields and parameter_rules; numeric kinematics are exact decimal or rational strings, and target_digits is the JSON integer 15. '
        'Use default numerical parameters only when the user asks for defaults; '
        'otherwise record missing parameters as unresolved. The fixed profile conventions from the catalog '
        'may be used when compatible with the request, but list them as explicit assumptions. '
        'Use only describe_capabilities and propose_calculation. Do not use filesystem, task or unrelated tools. '
        'You cannot approve, execute, edit code or create physical results. Write rationale and explanations '
        'in concise Chinese. Give public decision summaries, not private chain-of-thought. '
        'After an accepted proposal finish briefly. PhysicsProposal JSON Schema: '
        + json.dumps(PhysicsProposal.model_json_schema(), ensure_ascii=False)
    )
    on_event('planning_started', '开始解析自然语言请求', model_status(root))
    try:
        model = build_research_model(settings=settings, timeout=120, max_retries=0, max_output_tokens=6000)
        agent = create_deep_agent(model=model, tools=[describe_capabilities, propose_calculation], system_prompt=system)
        # The accepted proposal is the result. No extra model call is needed
        # merely to paraphrase it; a timeout there must not discard valid work.
        with closing(agent.stream({'messages': [HumanMessage(content=prompt)]},
                                  {'recursion_limit': 12, 'callbacks': [Events()]}, stream_mode='updates')) as updates:
            for _ in updates:
                if accepted:
                    break
        if not accepted:
            raise PlannerError('The model finished without a validated physics proposal.')
        on_event('planning_completed', '物理规格已保存；等待创建计划和人工审阅',
                 {'elapsed_seconds': round(time.monotonic() - started, 3), 'model_calls': calls})
        return accepted[-1]
    except PlannerError:
        raise
    except Exception as exc:
        name = type(exc).__name__
        status = getattr(exc, 'status_code', None)
        if status == 429 or 'RateLimit' in name:
            message = '模型网关返回 429 额度或限流错误；没有自动重试或提交计算。'
            source = 'provider_http'
        elif 'Timeout' in name:
            message = '模型请求超过客户端 120 秒等待上限；仅凭此不能区分网关排队、上游推理或网络延迟。'
            source = 'client_timeout'
        else:
            message = f'模型规划调用失败（{name}）；未提交科学计算。'
            source = 'provider_http' if status else 'client_or_framework'
        on_event('model_error', message, {'error_type': name, 'http_status': status, 'source': source,
                                        'elapsed_seconds': round(time.monotonic() - started, 3)})
        raise PlannerError(message) from None
