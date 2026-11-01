"""Small contracts at native Mathematica/Kira/AMFlow file boundaries.

Wolfram inspects expressions; Python binds the resulting small manifest to the
native file. This module deliberately does not parse or simplify Mathematica.
It validates data compatibility, not Ward identities or scientific acceptance.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path
import os
import shutil
from typing import Any, Iterable, Mapping, Sequence

from .paths import Workspace, atomic_json


class ContractError(ValueError):
    """Two scientific artifacts cannot be joined under the declared contract."""


def _unique(keys: Sequence[str], label: str) -> list[str]:
    result = list(keys)
    if not all(isinstance(key, str) and key for key in result):
        raise ContractError(f"{label}: canonical Wolfram keys must be nonempty strings")
    if len(result) != len(set(result)):
        raise ContractError(f"{label}: duplicate ordered basis entries")
    return result


def ordered_permutation(source_keys: Sequence[str], target_keys: Sequence[str]) -> list[int]:
    """Return zero-based indices: target_coefficients = source_coefficients[p]."""
    source = _unique(source_keys, "source basis")
    target = _unique(target_keys, "target basis")
    if set(source) != set(target):
        raise ContractError("Cannot permute bases with different integral sets")
    positions = {key: i for i, key in enumerate(source)}
    return [positions[key] for key in target]


def reorder_coefficients(values: Sequence[Any], source_keys: Sequence[str],
                         target_keys: Sequence[str]) -> list[Any]:
    if len(values) != len(source_keys):
        raise ContractError("Coefficient length does not match its source ordered basis")
    return [values[i] for i in ordered_permutation(source_keys, target_keys)]


def zero_coefficient_vector(basis: Sequence[str]) -> list[int]:
    """A zero contribution has one zero per master, including nonempty bases."""
    return [0 for _ in _unique(basis, "basis")]


def validate_rule_coverage(expected_lhs: Sequence[str], actual_lhs: Sequence[str],
                           zero_lhs: Sequence[str] = ()) -> dict:
    """Check explicit rules, including explicit zero RHS rules, cover every LHS.

    zero_lhs is a subset of actual_lhs, never permission to omit a zero rule.
    Duplicate rules need value/identity validation by merge_numeric_entries.
    """
    expected = set(expected_lhs)
    actual = set(actual_lhs)
    if not set(zero_lhs).issubset(actual):
        raise ContractError("A declared zero rule is missing its explicit LHS")
    if expected != actual:
        raise ContractError(f"Rule coverage mismatch: missing={sorted(expected-actual)}, "
                            f"unexpected={sorted(actual-expected)}")
    return {"expected": len(expected), "covered": len(actual),
            "zero_rules": len(set(zero_lhs)), "duplicate_lhs": len(actual_lhs)-len(actual)}


def validate_inspection(inspection: Mapping[str, Any], *, vector_length: int | None = None) -> None:
    for check in ("finite", "resolved"):
        if inspection.get(check) is not True:
            raise ContractError(f"Native expression inspection failed: {check}")
    if vector_length is not None:
        if inspection.get("is_vector") is not True or inspection.get("length") != vector_length:
            raise ContractError("Native coefficient artifact is not the expected length vector")


def bind_coefficient_artifact(path: str | Path, source_keys: Sequence[str], dimension: int,
                              normalization: Mapping[str, Any], inspection: Mapping[str, Any],
                              target_keys: Sequence[str] | None = None) -> dict:
    """Bind a native vector to its order; record, never silently apply, permutation.

    The consumer must use permutation_zero_based, or write a permuted native
    vector and bind that new file. path remains in source_order throughout.
    """
    source = _unique(source_keys, "coefficient basis")
    validate_inspection(inspection, vector_length=len(source))
    if dimension not in (4, 6, 8) or not normalization:
        raise ContractError("Declare D0 (4/6/8) and coefficient normalization")
    target = source if target_keys is None else list(target_keys)
    permutation = ordered_permutation(source, target)
    return {"schema": "hep.coefficient-vector.v1", "path": str(path), "D0": dimension,
            "normalization": dict(normalization), "source_order": source,
            "target_order": target, "permutation_zero_based": permutation,
            "requires_permutation": permutation != list(range(len(source))),
            "inspection": dict(inspection)}


@dataclass(frozen=True)
class NumericIdentity:
    """Per-family identity, from the actual card + runner D0 + BC point.

    All symbolic values use Wolfram InputForm strings. Scaling is keyed by the
    integral, not by positional slot. epsilon_range describes stored coverage;
    matching accepts deeper input when the consumer needs fewer orders.
    """
    family: str
    point: dict[str, str]
    D0: int
    mass_order: list[str]
    propagators: list[str]
    mass_values: dict[str, str]
    normalization: dict[str, Any]
    scaling: dict[str, str]
    epsilon_range: tuple[int, int]
    branch: dict[str, Any]

    @classmethod
    def from_dict(cls, value: Mapping[str, Any]) -> "NumericIdentity":
        names = tuple(cls.__dataclass_fields__)
        missing = [name for name in names if name not in value]
        if missing:
            raise ContractError(f"Incomplete numerical identity: {missing}")
        data = {name: value[name] for name in names}
        data["epsilon_range"] = tuple(data["epsilon_range"])
        result = cls(**data)
        if (result.D0 not in (4, 6, 8) or not result.family or not result.point
                or not result.propagators or len(result.propagators) != len(result.mass_order)
                or not result.normalization or not result.scaling or not result.branch
                or len(result.epsilon_range) != 2
                or not all(isinstance(x, int) for x in result.epsilon_range)
                or result.epsilon_range[0] > result.epsilon_range[1]):
            raise ContractError("Malformed numerical identity")
        return result

    def to_dict(self) -> dict:
        return asdict(self)


def _identity(value: NumericIdentity | Mapping[str, Any]) -> NumericIdentity:
    return value if isinstance(value, NumericIdentity) else NumericIdentity.from_dict(value)


def assert_numerical_identity(actual: NumericIdentity | Mapping[str, Any],
                              expected: NumericIdentity | Mapping[str, Any],
                              epsilon_range: tuple[int, int] | None = None) -> None:
    actual, expected = _identity(actual), _identity(expected)
    for field in NumericIdentity.__dataclass_fields__:
        if field != "epsilon_range" and getattr(actual, field) != getattr(expected, field):
            raise ContractError(f"Numerical identity mismatch: {field}")
    low, high = epsilon_range or expected.epsilon_range
    if low > high or actual.epsilon_range[0] > low or actual.epsilon_range[1] < high:
        raise ContractError(f"Insufficient epsilon coverage: {actual.epsilon_range} for {(low, high)}")


def merge_numeric_entries(entries: Iterable[Mapping[str, Any]],
                          required_range: tuple[int, int] | None = None) -> dict[str, dict]:
    """Merge per-MI records; exact repeated coefficients are legitimate.

    Different precision encodings require a separate Wolfram comparison first;
    this helper never treats approximately similar strings as equal. Restrict
    scaling to the current MI so valid family subsets may overlap.
    """
    merged: dict[str, dict] = {}
    for entry in entries:
        key = entry["key"]
        identity = _identity(entry["identity"])
        if key not in identity.scaling:
            raise ContractError(f"Missing scaling for {key}")
        identity = NumericIdentity.from_dict({**identity.to_dict(), "scaling": {key: identity.scaling[key]}})
        coefficients = {str(int(k)): str(v) for k, v in entry["coefficients"].items()}
        low, high = identity.epsilon_range
        if set(coefficients) != {str(i) for i in range(low, high + 1)}:
            raise ContractError(f"Incomplete declared epsilon coefficients for {key}")
        if key not in merged:
            merged[key] = {"key": key, "identity": identity.to_dict(),
                           "coefficients": coefficients, "sources": [entry.get("source")]}
            continue
        current = merged[key]
        old = _identity(current["identity"])
        overlap = max(low, old.epsilon_range[0]), min(high, old.epsilon_range[1])
        # Check physical identity independently of the depth of either source.
        for field in NumericIdentity.__dataclass_fields__:
            if field != "epsilon_range" and getattr(old, field) != getattr(identity, field):
                raise ContractError(f"Duplicate MI has different {field}: {key}")
        if overlap[0] > overlap[1]:
            raise ContractError(f"Duplicate MI has no common epsilon coefficients: {key}")
        for power in range(overlap[0], overlap[1] + 1):
            if current["coefficients"][str(power)] != coefficients[str(power)]:
                raise ContractError(f"Conflicting duplicate MI coefficient: {key}, epsilon^{power}")
        current["coefficients"].update(coefficients)
        current["identity"]["epsilon_range"] = [min(low, old.epsilon_range[0]), max(high, old.epsilon_range[1])]
        current["sources"].append(entry.get("source"))
    if required_range:
        for value in merged.values():
            assert_numerical_identity(value["identity"], value["identity"], required_range)
    return merged


def publish_native_part(root: str | Path, source: str | Path, destination: str | Path,
                         inspection: Mapping[str, Any], expected_keys: Sequence[str],
                         *, pending_cache: str | Path | None = None) -> dict:
    """Publish only inspected complete parts. Pending data/cache is never removed.

    The caller supplies a Wolfram inspection of source from the current attempt;
    it must not reuse a report for a modified file. A failure leaves destination
    untouched, so existence is not used as a scientific completion criterion.
    """
    workspace = Workspace(root)
    source_path = workspace.writable(source)
    target = workspace.writable(destination)
    if pending_cache is not None:
        workspace.writable(pending_cache)
    validate_inspection(inspection)
    validate_rule_coverage(expected_keys, inspection.get("keys", []), inspection.get("zero_keys", []))
    if inspection.get("source") and Path(inspection["source"]).resolve() != source_path:
        raise ContractError("Inspection belongs to a different source")
    if source_path.stat().st_size == 0:
        raise ContractError("Empty native part")
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(target.name + f".{os.getpid()}.pending")
    shutil.copyfile(source_path, temporary)
    temporary.replace(target)
    receipt = {"schema": "hep.published-part.v1", "path": str(target),
               "source": str(source_path), "inspection": dict(inspection),
               "pending_cache_retained": str(pending_cache) if pending_cache is not None else None}
    atomic_json(target.with_name(target.name + ".manifest.json"), receipt)
    return receipt
