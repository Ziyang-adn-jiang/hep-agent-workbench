"""Optional Deep Agents research interface; no model request during bootstrap.

Model use is explicit. Missing configuration is reported as unconfigured,
never replaced by a simulated model presented as a live agent.
"""

from __future__ import annotations

import importlib.metadata
import os
from pathlib import Path
from typing import Any

from .paths import Workspace


def configuration_status() -> dict[str, Any]:
    versions = {}
    for package in ("deepagents", "langgraph", "langchain-openai"):
        try:
            versions[package] = importlib.metadata.version(package)
        except importlib.metadata.PackageNotFoundError:
            versions[package] = None
    return {
        "configured": bool(os.environ.get("HEP_MODEL") and os.environ.get("OPENAI_API_KEY")),
        "model": os.environ.get("HEP_MODEL") or None,
        "reasoning_effort": os.environ.get("HEP_REASONING_EFFORT") or None,
        "api_mode": "responses",
        "api_key_present": bool(os.environ.get("OPENAI_API_KEY")),
        "custom_endpoint_present": bool(os.environ.get("OPENAI_BASE_URL")),
        "packages": versions,
        "live_model_invoked": False,
    }


def build_research_model(*, settings: dict | None = None, timeout: float = 90, max_retries: int = 1,
                         max_output_tokens: int | None = None):
    """Build the configured Responses client; do not read env files or invoke it."""
    settings = os.environ if settings is None else settings
    if not settings.get("HEP_MODEL") or not settings.get("OPENAI_API_KEY"):
        raise RuntimeError(
            "MODEL_UNCONFIGURED: set HEP_MODEL and OPENAI_API_KEY in the process environment; "
            "the infrastructure and physics-tool smoke tests do not require a model."
        )
    from langchain_openai import ChatOpenAI

    effort = settings.get("HEP_REASONING_EFFORT") or None
    effective_timeout = float(timeout) if isinstance(timeout, (int, float)) else timeout
    return ChatOpenAI(
        model=settings["HEP_MODEL"],
        api_key=settings["OPENAI_API_KEY"],
        base_url=settings.get("OPENAI_BASE_URL") or None,
        use_responses_api=True,
        reasoning={"effort": effort} if effort else None,
        timeout=effective_timeout,
        max_retries=max_retries,
        max_tokens=max_output_tokens,
    )


def build_research_agent(root: Path | str, *, model: Any = None, checkpointer: Any = None):
    """Build a research agent without running it.

    ``model`` injection is for integration by an explicitly configured caller.
    The default OpenAI-compatible path requires HEP_MODEL and OPENAI_API_KEY.
    Deep Agents' default virtual filesystem stays in agent state; the only
    physical file tools below are bounded to this project's directory.
    """
    from deepagents import create_deep_agent
    from langchain_core.tools import tool

    root = Path(root).resolve()
    if not root.is_dir():
        raise ValueError("Research work directory must already exist")
    workspace = Workspace(root)
    root = workspace.root

    def inside(path: str) -> Path:
        try:
            return workspace.writable(path)
        except ValueError:
            raise ValueError("Artifact path is outside the work directory") from None

    @tool
    def read_artifact(path: str, offset: int = 0, limit: int = 12000) -> str:
        """Read a bounded text fragment of a project artifact, relative to work root."""
        if offset < 0 or not 1 <= limit <= 24000:
            raise ValueError("Invalid text window")
        target = inside(path)
        # Credentials and environment files must not enter model context.
        if target.name.startswith(".env") or target.suffix == ".env" or "secrets" in target.parts:
            raise ValueError("Credential files cannot be read by the research tool")
        with target.open("r", errors="replace") as handle:
            handle.seek(offset)
            return handle.read(limit)

    @tool
    def inspect_calculation(run_id: str) -> dict[str, Any]:
        """Read compact calculation status, checks and failure evidence; never advance or approve."""
        from .inspection import inspect_run

        return inspect_run(root, run_id)

    @tool
    def write_research_note(name: str, text: str) -> str:
        """Write a short research note under research/notes; never edit numerical outputs."""
        if Path(name).name != name or name in {"", ".", ".."}:
            raise ValueError("Use a filename without directories")
        if len(text) > 100000:
            raise ValueError("Note is too large")
        target = inside(f"research/notes/{name}")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)
        return str(target.relative_to(root))

    if model is None:
        model = build_research_model()
    return create_deep_agent(
        model=model,
        tools=[inspect_calculation, read_artifact, write_research_note],
        checkpointer=checkpointer,
        system_prompt=(
            "Advance the declared high-energy physics calculation through evidence-led experiments. "
            "When a run exists, start with inspect_calculation(run_id), then read the artifact fragments "
            "needed to identify the most valuable opportunity. Propose at most three candidates, stating "
            "the expected benefit, smallest real experiment, independent acceptance criterion, cost, and scope. "
            "Choose a preferred candidate; resolve routine reversible engineering choices within the "
            "approved physics and resource budget without asking for approval of each detail. Derive epsilon "
            "depth from the actual consumer coefficients. Bring unresolved physics conventions to the "
            "appropriate human gate with concrete options and consequences. "
            "Define acceptance before testing. Compare with a baseline, preserve failed experiments, and "
            "recommend adopting, revising, or abandoning the idea from observed results. Numerical settings "
            "may be explored while the agreed output acceptance remains fixed. Distinguish shared-input "
            "consistency, independent mathematical checks, and complete amplitude validation; process exit "
            "alone does not establish accuracy. Write a concise research note with the hypothesis, evidence "
            "paths, measured outcome, decision, and remaining scope. This factory exposes project inspection, "
            "bounded reading, and note writing only. Patching and job execution belong to the configured "
            "external workflow, and human review decisions belong to actual reviewers. Report actions as "
            "completed only when their real evidence is available."
        ),
    )
