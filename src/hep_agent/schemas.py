"""Small, explicit contracts for the research workflow.

These contracts describe a calculation; they do not establish that it is
physically complete or that a Ward identity has passed.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, model_validator


class ProcessSpec(BaseModel):
    model_config = ConfigDict(extra="allow")

    process: str = "e- e+ -> t tbar"
    contribution: str = "Born x two-loop mixed QCD-EW finite interference"
    execution_mode: Literal["research", "integration_test"] = "research"
    failure_policy: Literal["stop", "continue_independent"] = "stop"
    max_concurrent_tasks: int | None = Field(default=None, ge=1)
    approximation: str = "stable on-shell top; continuum"
    target_digits: int = Field(default=15, ge=1)
    dimension_bases: list[int] = Field(default_factory=lambda: [4, 6, 8])
    dimension_requirements: str = "pending audit of actual amplitude coefficients"
    epsilon_depth: dict[str, Any] = Field(default_factory=dict)
    conventions: dict[str, Any] = Field(default_factory=dict)
    physics_definition_confirmed: bool = False
    scope: str = "infrastructure scaffold; full ttbar physics not yet validated"


class TaskSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    task_id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,95}$")
    argv: list[str] = Field(min_length=1)
    cwd: str
    report_path: str
    # Optional private output tree, enabling a retry in a fresh directory.
    # Adapters must use explicit path arguments/env values for this tree.
    output_dir: str | None = None
    depends_on: list[str] = Field(default_factory=list)
    requires_review: StrictBool = False
    env: dict[str, str] = Field(default_factory=dict)
    timeout_seconds: int = Field(default=120, ge=1)
    timeout_retry_seconds: int | None = Field(default=None, ge=1)
    max_timeout_retries: int = Field(default=0, ge=0)
    # Opt-in adapter flag accepting the previous attempt's private output tree.
    resume_from_arg: str | None = Field(default=None, pattern=r"^--[A-Za-z][A-Za-z0-9_-]*$")
    cpu_ids: list[int] | None = None

    @model_validator(mode="after")
    def no_self_dependency(self) -> "TaskSpec":
        if self.task_id in self.depends_on:
            raise ValueError("A task cannot depend on itself")
        if self.max_timeout_retries and (not self.output_dir or self.timeout_retry_seconds is None):
            raise ValueError("Automatic timeout retry needs output_dir and timeout_retry_seconds")
        if self.resume_from_arg:
            flag = self.resume_from_arg
            if not self.output_dir:
                raise ValueError("Numerical resume needs a declared private output_dir")
            if (self.argv.count(flag) > 1 or
                    (flag in self.argv and self.argv.index(flag) == len(self.argv) - 1) or
                    any(arg.startswith(flag + "=") for arg in self.argv)):
                raise ValueError("Numerical resume flag must use one separate flag/path pair")
        if any(not arg or "\0" in arg for arg in self.argv):
            raise ValueError("argv entries must be nonempty and contain no NUL")
        if any(
            any(word in key.upper() for word in ("KEY", "TOKEN", "PASSWORD", "SECRET"))
            for key in self.env
        ):
            raise ValueError("Credentials must not be stored in workflow task environments")
        return self


class ReviewDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    approved: StrictBool
    reviewer: str = Field(min_length=1, max_length=128)
    note: str = ""


class ValidationReport(BaseModel):
    model_config = ConfigDict(extra="allow")

    passed: StrictBool
    scope: str = Field(min_length=1)
    checks: list[Any] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
