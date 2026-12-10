"""Declarative and natural-language ProcessCalculationSpec v2 planning interface.

The model or parser compiles a request into an immutable ProcessCalculationSpec v2;
it never approves review gates or launches scientific execution automatically.
"""
from __future__ import annotations

from contextlib import closing
import json
from pathlib import Path
import time

from .paths import Workspace
from .process_compiler import load_process_spec
from .process_spec import ProcessCalculationSpec, SCHEMA_PROCESS_SPEC_V2

UNIVERSAL_COMPILER_PROFILE = "universal_process_compiler_v2"


class PlannerError(RuntimeError):
    """Safe, user-visible model or planning failure."""


def compile_universal_process_spec(
    request: ProcessCalculationSpec | dict | str | Path,
    *,
    overrides: dict | None = None,
) -> dict:
    """Unified zero-hardcoding entry point compiling natural language or JSON into ProcessCalculationSpec v2.

    Supports arbitrary Standard Model external states (quarks, leptons, massive gauge/Higgs bosons)
    at tree, 1-loop, or 2-loop order using the clean-room SMbgfQCD_CMS_2Loop model without adding
    per-process enum branches.
    """
    spec = load_process_spec(request)
    if overrides:
        spec = spec.with_overrides(**overrides)
    loop_order = spec.perturbative_order.loop_order
    human_checks = (
        ["plan_review", "scientific_review"]
        if loop_order == 0
        else ["plan_review", "ward_task_review", "scientific_review"]
    )
    return {
        "schema_version": SCHEMA_PROCESS_SPEC_V2,
        "profile_id": UNIVERSAL_COMPILER_PROFILE,
        "spec_id": spec.spec_id,
        "spec_sha256": spec.spec_sha256(),
        "reaction": spec.reaction.reaction_string,
        "loop_order": loop_order,
        "model": spec.model.name,
        "generic_model": spec.model.generic_model_name,
        "backend": spec.backend.name,
        "spec": spec.model_dump(mode="json"),
        "human_checks": human_checks,
        "executable": True,
    }


def capability_catalog() -> dict:
    """Return the declarative capability catalog for the universal ProcessCalculationSpec v2 compiler."""
    return {
        "framework": "background_field",
        "model": "SMbgfQCD_CMS_2Loop",
        "universal_process_compiler_v2": {
            "enabled": True,
            "profile_id": UNIVERSAL_COMPILER_PROFILE,
            "schema_version": SCHEMA_PROCESS_SPEC_V2,
            "model": "SMbgfQCD_CMS_2Loop",
            "generic_model": "Lorentzbgf_2Loop",
            "entry_tool": "compile_process_spec_v2",
            "supports_arbitrary_sm_reactions": True,
            "supports_loop_orders": [0, 1, 2],
            "supports_1pr_and_ct_orders": True,
            "ir_contract": [
                "canonical_diagrams_manifest.json",
                "canonical_scalar_interferences/dim{4,6,8}/<subsector_id>.m",
                "canonical_families.json",
                "canonical_targets.json",
            ],
        },
        "review": "A compiled specification never approves or submits science; Gate 1, Gate 2, and Gate 3 require explicit human sign-off.",
    }


def private_settings(root: Path | str) -> dict[str, str]:
    path = Workspace(root).writable("config/model.env")
    if not path.is_file():
        raise PlannerError("Model configuration is missing in the private workspace settings.")
    settings: dict[str, str] = {}
    for line in path.read_text().splitlines():
        if line and not line.startswith("#") and "=" in line:
            name, value = line.split("=", 1)
            if name in {"HEP_MODEL", "HEP_REASONING_EFFORT", "OPENAI_BASE_URL", "OPENAI_API_KEY"}:
                settings[name] = value
    if not settings.get("HEP_MODEL") or not settings.get("OPENAI_API_KEY"):
        raise PlannerError("Model name or API credential is not configured.")
    return settings


def model_status(root: Path | str) -> dict:
    try:
        settings = private_settings(root)
    except PlannerError:
        settings = {}
    result: dict = {
        "configured": bool(settings),
        "model": settings.get("HEP_MODEL"),
        "reasoning_effort": settings.get("HEP_REASONING_EFFORT"),
        "api_mode": "responses",
    }
    path = Workspace(root).writable("runtime/model/last_connection_probe.json")
    try:
        probe = json.loads(path.read_text())
        if isinstance(probe, dict):
            public = {
                key: probe[key]
                for key in ("model", "checked_at", "error_type", "error_message")
                if isinstance(probe.get(key), str)
            }
            if isinstance(probe.get("passed"), bool):
                public["passed"] = probe["passed"]
            if public:
                result["last_connection_probe"] = public
    except (OSError, ValueError):
        pass
    return result


def plan_intent(root: Path | str, prompt: str, on_event) -> dict:
    """Run an optional Deep Agents proposal loop compiling natural language into ProcessCalculationSpec v2."""
    from deepagents import create_deep_agent
    from langchain_core.callbacks import BaseCallbackHandler
    from langchain_core.messages import HumanMessage
    from langchain_core.tools import tool

    from .research import build_research_model

    settings = private_settings(root)
    accepted: list[dict] = []
    started = time.monotonic()
    calls = 0

    @tool
    def describe_capabilities() -> dict:
        """Read supported BFM+CMS conventions and ProcessCalculationSpec v2 schema rules."""
        on_event("tool_result", "Read ProcessCalculationSpec v2 capability catalog", {"tool": "describe_capabilities"})
        return capability_catalog()

    @tool
    def compile_process_spec_v2(request_json_or_text: str) -> dict:
        """Compile natural language or declarative ProcessCalculationSpec v2 JSON into a validated specification."""
        try:
            compiled = compile_universal_process_spec(request_json_or_text)
        except (ValueError, TypeError) as exc:
            on_event("tool_result", "Specification validation failed", {"tool": "compile_process_spec_v2", "error": str(exc)[:600]})
            return {"accepted": False, "error": str(exc), "spec_schema": ProcessCalculationSpec.model_json_schema()}
        accepted.append(compiled)
        on_event(
            "proposal",
            "Compiled validated ProcessCalculationSpec v2",
            {
                "spec_id": compiled["spec_id"],
                "reaction": compiled["reaction"],
                "loop_order": compiled["loop_order"],
                "model": compiled["model"],
            },
        )
        return {"accepted": True, **compiled}

    class Events(BaseCallbackHandler):
        def on_chat_model_start(self, serialized, messages, **kwargs):
            nonlocal calls
            calls += 1
            on_event(
                "model_request",
                "Requesting model specification proposal",
                {"call": calls, "model": settings["HEP_MODEL"], "reasoning_effort": settings.get("HEP_REASONING_EFFORT")},
            )

        def on_llm_end(self, response, **kwargs):
            on_event("model_response", "Model response received", {"call": calls})

        def on_tool_start(self, serialized, input_str, **kwargs):
            on_event("tool_call", "Model invoked planning tool", {"tool": serialized.get("name")})

    system = (
        "You compile natural-language multi-loop Standard Model requests into reviewable "
        "ProcessCalculationSpec v2 JSON specifications under the Background-Field Method (BFM) "
        "and Complex-Mass Scheme (CMS) using SMbgfQCD_CMS_2Loop. "
        "Call `describe_capabilities` and `compile_process_spec_v2`. "
        "Never fabricate physics approvals or silently alter user-specified kinematics. "
        "ProcessCalculationSpec JSON Schema: "
        + json.dumps(ProcessCalculationSpec.model_json_schema(), ensure_ascii=False)
    )
    on_event("planning_started", "Parsing natural-language physics request", model_status(root))
    try:
        model = build_research_model(settings=settings, timeout=120, max_retries=1, max_output_tokens=16384)
        agent = create_deep_agent(
            model=model,
            tools=[describe_capabilities, compile_process_spec_v2],
            system_prompt=system,
        )
        with closing(
            agent.stream(
                {"messages": [HumanMessage(content=prompt)]},
                {"recursion_limit": 12, "callbacks": [Events()]},
                stream_mode="updates",
            )
        ) as updates:
            for _ in updates:
                if accepted:
                    break
        if not accepted:
            raise PlannerError("The model finished without a validated ProcessCalculationSpec v2.")
        on_event(
            "planning_completed",
            "Specification compiled; awaiting Gate 1 human review",
            {"elapsed_seconds": round(time.monotonic() - started, 3), "model_calls": calls},
        )
        return accepted[-1]
    except PlannerError:
        raise
    except Exception as exc:
        name = type(exc).__name__
        raise PlannerError(f"Model planning invocation failed ({name}); no calculation submitted.") from None
