#!/usr/bin/env python3
"""Prepare the strictly fixed-point bbbar benchmark and stop at human plan review."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from hep_agent.bbbar_recipe import compile_bbbar_run, recipe_profile
from hep_agent.workflow import Workflow


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--profile", action="store_true", help="Read the fixed scientific profile and do not create a run")
    parser.add_argument("--input", type=Path, help="Strict fixed-point physics JSON; defaults select the verified original point")
    parser.add_argument("--run-id")
    parser.add_argument("--execution-mode", choices=["research", "integration_test"], default="research")
    parser.add_argument("--aa-gate-acceptance", action="store_true", help="Integration-test-only shortened actual AA Ward and human-gate acceptance")
    parser.add_argument("--compile-only", action="store_true", help="Write reviewable input/spec/plan, without starting Workflow")
    args = parser.parse_args()
    if args.profile:
        print(json.dumps(recipe_profile(), ensure_ascii=False, indent=2))
        return 0
    inputs = json.loads(args.input.read_text()) if args.input else {}
    built = compile_bbbar_run(args.root, inputs, execution_mode=args.execution_mode,
                             run_id=args.run_id, aa_gate_acceptance=args.aa_gate_acceptance)
    result = {"run_id": built["run_id"], "scope": built["spec"]["scope"],
              "execution_mode": built["spec"]["execution_mode"], "parameters": built["parameters"],
              "tasks": [task["task_id"] for task in built["plan"]],
              "pending_capabilities": built["spec"]["pending_capabilities"],
              "plan": str(args.root.resolve() / "runs" / built["run_id"] / "plan.json")}
    if args.compile_only:
        result["status"] = "COMPILED_NOT_STARTED"
    else:
        snapshot = Workflow(args.root).start(built["run_id"], built["spec"], built["plan"])
        result.update(status=snapshot["status"], interrupts=snapshot["interrupts"])
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
