"""Clean-room BGF+CMS 2-loop FeynArts model builder package.

Step 1 (`interface.py`) extracts the ABISS / Lorentzbgf.gen interface contract
and merges official FeynArts `SMbgf.mod` + `QCD.mod` into a deterministic
1-loop base (`native_smbgfqcd_1loop_base.m`) without mutating installed
read-only HEP packages.
"""
from __future__ import annotations

from .interface import (
    Step1Config,
    Step1Sources,
    inspect_abiss_sources,
    inspect_generic_file_text,
    load_interface_contract,
    resolve_readonly_sources,
    run_step1,
    submit_step1,
    sync_step1_artifacts,
    validate_interface_contract,
)

__all__ = [
    "Step1Config",
    "Step1Sources",
    "inspect_abiss_sources",
    "inspect_generic_file_text",
    "load_interface_contract",
    "resolve_readonly_sources",
    "run_step1",
    "submit_step1",
    "sync_step1_artifacts",
    "validate_interface_contract",
]
