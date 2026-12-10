"""Topology-agnostic Kira minimal-footprint IBP optimizer and closure verifier.

Implements:
1. Arbitrary-topology ``myintegrals`` / ``userIntegral[...]`` parser with ``$`` support,
   propagator-count validation, and Kira 1-based LSB bitmask sector accounting.
2. Sector-wise ``(r, s)`` envelope construction, bitwise dominance pruning, and exact
   combinatorial seed counting (staircase inclusion on shared subsectors).
3. Anti-spurious-``(d-4)``-pole ``preferred_masters`` candidate ranking (corner -> single-ISP -> dots).
4. Symbolic vs fixed-point rational (``numeric_point``) kinematics rewriter using exact
   ``fractions.Fraction`` polynomials with Complex-Mass Scheme (CMS ``imunit``) support.
5. Idempotent family directory optimization (``*.abiss_orig`` backups, ``jobs.yaml``,
   ``jobs_probe.yaml``, ``export.yaml``, ``kira_minimizer_manifest.json``) and targeted
   per-sector ``+1`` bridge closure escalation.
"""
from __future__ import annotations

import ast
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from fractions import Fraction
import math
import os
from pathlib import Path
import re
import hashlib
import shutil
import subprocess
import time
from typing import Any, Literal

import sympy as sp
from sympy.polys.domains import QQ, QQ_I, ZZ, ZZ_I
from sympy.polys.fields import xfield
import yaml

from .paths import atomic_json, is_strict_int, read_json

MANIFEST_FILENAME = "kira_minimizer_manifest.json"
BACKUP_SUFFIX = ".abiss_orig"

_CONTEXT_PREFIX_RE = re.compile(r"^(?:[A-Za-z][A-Za-z0-9_]*`)+")
_TOPO_NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_$]*$")
_KIRA_CALL_RE = re.compile(
    r"^(?:[A-Za-z][A-Za-z0-9_]*`)*([A-Za-z][A-Za-z0-9_$]*)\s*\[\s*([^\[\]]*)\s*\]$"
)
_USER_INTEGRAL_RE = re.compile(
    r"^(?:[A-Za-z][A-Za-z0-9_]*`)*userIntegral\s*\[\s*"
    r"(?:[A-Za-z][A-Za-z0-9_]*`)*([A-Za-z][A-Za-z0-9_$]*)\s*,\s*"
    r"\{\s*([^{}]*)\s*\}\s*(?:,\s*([^\[\]{}]*))?\]$"
)
_RHS_USER_INTEGRAL_FINDER = re.compile(
    r"(?:[A-Za-z][A-Za-z0-9_]*`)*userIntegral\s*\[\s*"
    r"(?:[A-Za-z][A-Za-z0-9_]*`)*([A-Za-z][A-Za-z0-9_$]*)\s*,\s*"
    r"\{\s*([^{}]*)\s*\}\s*(?:,\s*([^\[\]{}]*))?\]"
)
_RHS_KIRA_CALL_FINDER = re.compile(
    r"(?<![A-Za-z0-9_$])(?:[A-Za-z][A-Za-z0-9_]*`)*([A-Za-z][A-Za-z0-9_$]*)\s*\[\s*"
    r"([+-]?\d+(?:\s*,\s*[+-]?\d+)*)\s*\]"
)
_WOLFRAM_BUILTIN_HEADS = frozenset({
    "Complex",
    "Rational",
    "Power",
    "Plus",
    "Times",
    "List",
    "Rule",
    "SeriesData",
    "DirectedInfinity",
    "Slot",
    "Part",
})
_EXACT_REAL_TOKEN_RE = re.compile(
    r"^[+-]?(?:(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?|\d+\s*/\s*[1-9]\d*)$"
)
_SQ_SUFFIXES = ("_sq", "_squared", "^2")


def _ensure_writable_path(path: str | Path) -> Path:
    resolved = Path(path).resolve()
    fence = os.environ.get("HEP_WRITE_ROOT")
    if fence and not resolved.is_relative_to(Path(fence).resolve()):
        raise ValueError(f"Write outside HEP_WRITE_ROOT refused: {resolved}")
    return resolved


def _atomic_write_text(path: Path, content: str) -> None:
    target = _ensure_writable_path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_name(f"{target.name}.{os.getpid()}.tmp")
    with temp.open("w", encoding="utf-8") as handle:
        handle.write(content)
        handle.flush()
        os.fsync(handle.fileno())
    temp.replace(target)


def _backup_once(path: Path) -> Path | None:
    if not path.is_file():
        return None
    backup = path.with_name(path.name + BACKUP_SUFFIX)
    _ensure_writable_path(backup)
    if not backup.exists():
        temp = backup.with_name(f"{backup.name}.{os.getpid()}.tmp")
        shutil.copyfile(path, temp)
        temp.replace(backup)
    return backup


class _FlowList(list):
    """YAML helper serialized in inline ``[...]`` flow style."""


class _FlowDict(dict):
    """YAML helper serialized in inline ``{...}`` flow style."""


class _KiraYamlDumper(yaml.SafeDumper):
    pass


_KiraYamlDumper.add_representer(
    _FlowList,
    lambda dumper, data: dumper.represent_sequence("tag:yaml.org,2002:seq", data, flow_style=True),
)
_KiraYamlDumper.add_representer(
    _FlowDict,
    lambda dumper, data: dumper.represent_mapping("tag:yaml.org,2002:map", data, flow_style=True),
)


def _dump_kira_yaml(data: object) -> str:
    return yaml.dump(
        data,
        Dumper=_KiraYamlDumper,
        sort_keys=False,
        default_flow_style=False,
        allow_unicode=True,
        width=1000,
    )


def format_sector_binary_lsb(sector_id: int, propagator_count: int) -> str:
    """Format Kira's left-to-right (LSB-first) propagator bitstring ``b<p1><p2>...<pP>``."""
    if not is_strict_int(sector_id) or sector_id < 0:
        raise ValueError(f"sector_id must be a non-negative integer, got {sector_id!r}")
    if not is_strict_int(propagator_count) or propagator_count < 1:
        raise ValueError(f"propagator_count must be >= 1, got {propagator_count!r}")
    return "b" + "".join("1" if ((sector_id >> i) & 1) else "0" for i in range(propagator_count))


def format_sector_binary_msb(sector_id: int, propagator_count: int) -> str:
    """Format standard MSB-first binary representation ``b<pP>...<p1>`` for cross-reference."""
    if not is_strict_int(sector_id) or sector_id < 0:
        raise ValueError(f"sector_id must be a non-negative integer, got {sector_id!r}")
    if not is_strict_int(propagator_count) or propagator_count < 1:
        raise ValueError(f"propagator_count must be >= 1, got {propagator_count!r}")
    return f"b{sector_id:0{propagator_count}b}"


def parse_sector_spec(spec: int | str) -> int:
    """Parse an integer sector ID or Kira LSB-first ``b...`` bitstring into an integer bitmask."""
    if is_strict_int(spec):
        if spec < 0:
            raise ValueError(f"Negative sector_id is invalid: {spec}")
        return int(spec)
    if isinstance(spec, str):
        token = spec.strip()
        if (token.startswith("b") or token.startswith("B")) and len(token) >= 2 and set(token[1:]) <= {"0", "1"}:
            return sum(1 << i for i, bit in enumerate(token[1:]) if bit == "1")
        if re.fullmatch(r"\d+", token):
            return int(token)
    raise ValueError(f"Unsupported Kira sector specification: {spec!r}")


@dataclass(frozen=True)
class KiraIntegral:
    """Immutable representation of a scalar loop integral ``topo[n1, ..., nP]``."""

    topology: str
    indices: tuple[int, ...]
    masses: tuple[str, ...] | None = None

    def __post_init__(self) -> None:
        clean_topo = _CONTEXT_PREFIX_RE.sub("", self.topology.strip())
        if not _TOPO_NAME_RE.match(clean_topo):
            raise ValueError(f"Invalid Kira topology name: {self.topology!r}")
        object.__setattr__(self, "topology", clean_topo)
        if not self.indices:
            raise ValueError(f"Topology {clean_topo} must have at least 1 propagator")
        normalized_idx = tuple(int(x) for x in self.indices)
        if any(not is_strict_int(x) for x in self.indices):
            raise ValueError(f"Integral indices must be strict integers: {self.indices!r}")
        object.__setattr__(self, "indices", normalized_idx)
        if self.masses is not None:
            object.__setattr__(
                self,
                "masses",
                tuple(_CONTEXT_PREFIX_RE.sub("", m.strip()) for m in self.masses if m.strip()),
            )

    @property
    def propagator_count(self) -> int:
        return len(self.indices)

    @property
    def sector_id(self) -> int:
        return sum(1 << i for i, n in enumerate(self.indices) if n > 0)

    @property
    def sector_binary(self) -> str:
        return "b" + "".join("1" if n > 0 else "0" for n in self.indices)

    @property
    def sector_binary_lsb(self) -> str:
        return self.sector_binary

    @property
    def sector_binary_msb(self) -> str:
        return format_sector_binary_msb(self.sector_id, len(self.indices))

    @property
    def t(self) -> int:
        return sum(1 for n in self.indices if n > 0)

    @property
    def r(self) -> int:
        return sum(n for n in self.indices if n > 0)

    @property
    def s(self) -> int:
        return sum(-n for n in self.indices if n < 0)

    @property
    def dots(self) -> int:
        return self.r - self.t

    def format_kira(self, *, compact: bool = True) -> str:
        sep = "," if compact else ", "
        return f"{self.topology}[{sep.join(str(n) for n in self.indices)}]"

    def format_user_integral(self, masses: Sequence[str] | None = None) -> str:
        m_list = list(masses) if masses is not None else list(self.masses or ())
        m_str = ", ".join(m_list)
        idx_str = ", ".join(str(n) for n in self.indices)
        return f"userIntegral[{self.topology}, {{{m_str}}}, {idx_str}]"

    def to_dict(self) -> dict[str, Any]:
        return {
            "topology": self.topology,
            "indices": list(self.indices),
            "masses": list(self.masses) if self.masses is not None else None,
            "propagator_count": self.propagator_count,
            "sector_id": self.sector_id,
            "sector_binary": self.sector_binary,
            "sector_binary_lsb": self.sector_binary_lsb,
            "sector_binary_msb": self.sector_binary_msb,
            "t": self.t,
            "r": self.r,
            "s": self.s,
            "dots": self.dots,
            "kira": self.format_kira(),
        }


@dataclass(frozen=True)
class SectorBlock:
    """Sector-level ``(r, s)`` reduction envelope block with optional Kira ``d`` dot cap."""

    topology: str
    sector_id: int
    propagator_count: int
    t: int
    r: int
    s: int
    dots: int | None = None
    target_count: int = 0

    @property
    def effective_dots(self) -> int:
        return int(self.dots) if self.dots is not None else (self.r - self.t)

    @property
    def sector_binary(self) -> str:
        return format_sector_binary_lsb(self.sector_id, self.propagator_count)

    @property
    def sector_binary_lsb(self) -> str:
        return self.sector_binary

    @property
    def sector_binary_msb(self) -> str:
        return format_sector_binary_msb(self.sector_id, self.propagator_count)

    def __getitem__(self, key: str) -> Any:
        mapping = {
            "topology": self.topology,
            "topologies": [self.topology],
            "sector_id": self.sector_id,
            "sectors": [self.sector_id],
            "sector_binary": self.sector_binary,
            "sector_binary_lsb": self.sector_binary_lsb,
            "sector_binary_msb": self.sector_binary_msb,
            "propagator_count": self.propagator_count,
            "t": self.t,
            "t_sec": self.t,
            "r": self.r,
            "r_max": self.r,
            "s": self.s,
            "s_max": self.s,
            "dots": self.dots,
            "dots_max": self.effective_dots,
            "target_count": self.target_count,
        }
        if key in mapping:
            return mapping[key]
        raise KeyError(key)

    def to_kira_reduce_entry(self, *, emit_dots: bool | None = None) -> _FlowDict:
        out: dict[str, Any] = {
            "topologies": _FlowList([self.topology]),
            "sectors": _FlowList([self.sector_id]),
            "r": int(self.r),
            "s": int(self.s),
        }
        use_d = (self.dots is not None) if emit_dots is None else (bool(emit_dots) and self.dots is not None)
        if use_d and self.dots is not None:
            out["d"] = int(self.dots)
        return _FlowDict(out)

    def to_dict(self) -> dict[str, Any]:
        return {
            "topology": self.topology,
            "sector_id": self.sector_id,
            "sector_binary": self.sector_binary,
            "sector_binary_lsb": self.sector_binary_lsb,
            "sector_binary_msb": self.sector_binary_msb,
            "propagator_count": self.propagator_count,
            "t": self.t,
            "r": self.r,
            "s": self.s,
            "dots": self.dots,
            "dots_max": self.effective_dots,
            "target_count": self.target_count,
        }


@dataclass(frozen=True)
class SectorEnvelope:
    """Result of sector grouping, dominance pruning, and exact seed-count comparison."""

    topology: str
    propagator_count: int
    total_targets: int
    scaleless_zero_sector_count: int
    active_sector_blocks: tuple[SectorBlock, ...]
    retained_blocks: tuple[SectorBlock, ...]
    dominated_blocks: tuple[SectorBlock, ...]
    top_level_sectors: tuple[int, ...]
    naive_top_sector: int
    naive_r_max: int
    naive_s_max: int
    naive_seed_estimate: int
    minimal_seed_estimate: int
    seed_reduction_ratio: float

    @property
    def naive_top_sector_binary_lsb(self) -> str:
        return format_sector_binary_lsb(self.naive_top_sector, self.propagator_count)

    @property
    def naive_top_sector_binary_msb(self) -> str:
        return format_sector_binary_msb(self.naive_top_sector, self.propagator_count)

    def __getitem__(self, key: str) -> Any:
        data = self.to_dict()
        if key in data:
            return data[key]
        raise KeyError(key)

    def to_dict(self) -> dict[str, Any]:
        return {
            "topology": self.topology,
            "propagator_count": self.propagator_count,
            "total_targets": self.total_targets,
            "scaleless_zero_sector_count": self.scaleless_zero_sector_count,
            "active_sector_blocks": [b.to_dict() for b in self.active_sector_blocks],
            "retained_blocks": [b.to_dict() for b in self.retained_blocks],
            "dominated_blocks": [b.to_dict() for b in self.dominated_blocks],
            "top_level_sectors": list(self.top_level_sectors),
            "top_level_sectors_binary_lsb": [
                format_sector_binary_lsb(sec, self.propagator_count) for sec in self.top_level_sectors
            ],
            "naive_top_sector": self.naive_top_sector,
            "naive_top_sector_binary_lsb": self.naive_top_sector_binary_lsb,
            "naive_top_sector_binary_msb": self.naive_top_sector_binary_msb,
            "naive_r_max": self.naive_r_max,
            "naive_s_max": self.naive_s_max,
            "naive_seed_estimate": self.naive_seed_estimate,
            "minimal_seed_estimate": self.minimal_seed_estimate,
            "seed_reduction_ratio": self.seed_reduction_ratio,
        }


def _strip_wolfram_comments(text: str) -> str:
    """Remove arbitrarily nested Wolfram ``(* ... *)`` comments while preserving newlines."""
    out: list[str] = []
    depth = 0
    i = 0
    n = len(text)
    while i < n:
        if i + 1 < n and text[i] == "(" and text[i + 1] == "*":
            depth += 1
            i += 2
            continue
        if depth > 0 and i + 1 < n and text[i] == "*" and text[i + 1] == ")":
            depth -= 1
            i += 2
            continue
        if depth == 0:
            out.append(text[i])
        elif text[i] == "\n":
            out.append("\n")
        i += 1
    if depth != 0:
        raise ValueError("Unclosed Wolfram comment (* ... *)")
    return "".join(out)


def _parse_int_tuple(csv_indices: str, context: str) -> tuple[int, ...]:
    parts = [tok.strip() for tok in csv_indices.split(",")]
    if not parts:
        raise ValueError(f"Expected >= 1 propagator index in {context!r}")
    out: list[int] = []
    for tok in parts:
        if not re.fullmatch(r"[+-]?\d+", tok):
            raise ValueError(f"Non-integer propagator exponent {tok!r} in {context!r}")
        out.append(int(tok))
    return tuple(out)


def _parse_single_integral_token(token: str) -> KiraIntegral:
    cleaned = token.strip().rstrip(",;").strip()
    m_user = _USER_INTEGRAL_RE.match(cleaned)
    if m_user:
        topo = m_user.group(1)
        masses_raw = m_user.group(2).strip()
        idx_raw = (m_user.group(3) or "").strip()
        if not idx_raw:
            raise ValueError(f"userIntegral missing propagator indices: {token!r}")
        masses = tuple(x.strip() for x in masses_raw.split(",") if x.strip()) if masses_raw else ()
        indices = _parse_int_tuple(idx_raw, token)
        return KiraIntegral(topology=topo, indices=indices, masses=masses)

    m_kira = _KIRA_CALL_RE.match(cleaned)
    if m_kira:
        topo = m_kira.group(1)
        if topo == "userIntegral":
            raise ValueError(f"Malformed userIntegral syntax: {token!r}")
        indices = _parse_int_tuple(m_kira.group(2), token)
        return KiraIntegral(topology=topo, indices=indices, masses=None)

    raise ValueError(f"Unrecognized Kira/ABISS integral specification: {token!r}")


def _split_top_level_items(text: str) -> list[str]:
    """Split newline- or top-level-comma-separated integral specifications."""
    items: list[str] = []
    for raw_line in _strip_wolfram_comments(text).splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if not line:
            continue
        if line.startswith("{"):
            line = line[1:].strip()
        if line.endswith("}"):
            line = line[:-1].strip()
        if not line:
            continue
        bracket_depth = 0
        brace_depth = 0
        start = 0
        for idx, ch in enumerate(line):
            if ch == "[":
                bracket_depth += 1
            elif ch == "]":
                bracket_depth -= 1
                if bracket_depth < 0:
                    raise ValueError(f"Unbalanced ']' in integral line: {raw_line!r}")
            elif ch == "{":
                brace_depth += 1
            elif ch == "}":
                brace_depth -= 1
                if brace_depth < 0:
                    raise ValueError(f"Unbalanced '}}' in integral line: {raw_line!r}")
            elif ch == "," and bracket_depth == 0 and brace_depth == 0:
                seg = line[start:idx].strip()
                if seg:
                    items.append(seg)
                start = idx + 1
        if bracket_depth != 0 or brace_depth != 0:
            raise ValueError(f"Unbalanced brackets in integral line: {raw_line!r}")
        tail = line[start:].strip()
        if tail:
            items.append(tail)
    return items


def parse_kira_integrals(
    text_or_path: str | Path | Iterable[str | KiraIntegral],
) -> list[KiraIntegral]:
    """Parse Kira ``topo[n1,...,nP]`` and ABISS ``userIntegral[topo,{m...},n1,...,nP]`` items.

    Ignores blank lines and ``#`` / ``(* ... *)`` comments, validates consistent propagator
    count ``P >= 1`` per topology, and deduplicates ``(topology, indices)`` deterministically.
    """
    raw_items: list[str | KiraIntegral] = []
    if isinstance(text_or_path, Path):
        text = text_or_path.read_text(encoding="utf-8")
        raw_items.extend(_split_top_level_items(text))
    elif isinstance(text_or_path, str):
        s = text_or_path
        is_existing_file = False
        if "\n" not in s and "\r" not in s and len(s) <= 1024:
            try:
                is_existing_file = Path(s).is_file()
            except OSError:
                is_existing_file = False
        if is_existing_file:
            text = Path(s).read_text(encoding="utf-8")
        elif "\n" not in s and "\r" not in s and ("/" in s or "\\" in s) and "[" not in s:
            raise FileNotFoundError(f"Integral list file does not exist: {s}")
        else:
            text = s
        raw_items.extend(_split_top_level_items(text))
    elif isinstance(text_or_path, Iterable):
        for entry in text_or_path:
            if isinstance(entry, KiraIntegral):
                raw_items.append(entry)
            elif isinstance(entry, str):
                raw_items.extend(_split_top_level_items(entry))
            else:
                raise TypeError(f"Unsupported integral entry type: {type(entry).__name__}")
    else:
        raise TypeError(f"Unsupported text_or_path type: {type(text_or_path).__name__}")

    prop_counts: dict[str, int] = {}
    seen_with_masses: dict[tuple[str, tuple[str, ...], tuple[int, ...]], KiraIntegral] = {}
    seen_without_masses: dict[tuple[str, tuple[int, ...]], KiraIntegral] = {}
    ordered: list[KiraIntegral] = []

    for item in raw_items:
        parsed = item if isinstance(item, KiraIntegral) else _parse_single_integral_token(item)
        p_len = parsed.propagator_count
        expected_p = prop_counts.get(parsed.topology)
        if expected_p is None:
            prop_counts[parsed.topology] = p_len
        elif expected_p != p_len:
            raise ValueError(
                f"Inconsistent propagator count for topology {parsed.topology}: "
                f"expected {expected_p}, got {p_len}"
            )

        bare_key = (parsed.topology, parsed.indices)
        if parsed.masses is not None:
            full_key = (parsed.topology, parsed.masses, parsed.indices)
            if full_key in seen_with_masses:
                continue
            prev_bare = seen_without_masses.pop(bare_key, None)
            if prev_bare is not None:
                idx_pos = ordered.index(prev_bare)
                seen_with_masses[full_key] = parsed
                ordered[idx_pos] = parsed
            else:
                seen_with_masses[full_key] = parsed
                ordered.append(parsed)
        else:
            already_present = (
                bare_key in seen_without_masses
                or any(t == parsed.topology and idx == parsed.indices for (t, _m, idx) in seen_with_masses)
            )
            if not already_present:
                seen_without_masses[bare_key] = parsed
                ordered.append(parsed)

    return ordered


def _block_dominates(dom: SectorBlock, sub: SectorBlock) -> bool:
    """Return True iff ``dom`` covers every seeded integral tuple generated by ``sub``."""
    if dom.topology != sub.topology:
        return False
    if (sub.sector_id & dom.sector_id) != sub.sector_id:
        return False
    if sub.s > dom.s:
        return False
    if sub.dots is None and dom.dots is None:
        return sub.r <= dom.r
    for t_sub in range(1, sub.t + 1):
        eff_sub = min(sub.r, t_sub + sub.dots) if sub.dots is not None else sub.r
        if eff_sub < t_sub:
            continue
        eff_dom = min(dom.r, t_sub + dom.dots) if dom.dots is not None else dom.r
        if eff_sub > eff_dom:
            return False
    return True


def prune_dominated_sector_blocks(
    blocks: Sequence[SectorBlock],
) -> tuple[list[SectorBlock], list[SectorBlock]]:
    """Prune dominated sector blocks while preserving same-sector Pareto staircases.

    Merges only exact duplicate ``(topology, sector_id, r, s, dots)`` blocks (preserving
    incomparable ``(r, s)`` Pareto staircases on the same sector without bounding-box bloat),
    then removes strictly dominated blocks and returns ``(retained, dominated)`` sorted
    deterministically by ``(-t_sec, sector_id, -r, -s)``.
    """
    if not blocks:
        return [], []

    deduped: dict[tuple[str, int, int, int, int | None], SectorBlock] = {}
    for blk in blocks:
        if blk.sector_id <= 0:
            continue
        key = (blk.topology, blk.sector_id, blk.r, blk.s, blk.dots)
        prev = deduped.get(key)
        if prev is None:
            deduped[key] = blk
        else:
            deduped[key] = SectorBlock(
                topology=blk.topology,
                sector_id=blk.sector_id,
                propagator_count=blk.propagator_count,
                t=blk.t,
                r=blk.r,
                s=blk.s,
                dots=blk.dots,
                target_count=prev.target_count + blk.target_count,
            )

    unique_blocks = sorted(
        deduped.values(),
        key=lambda b: (-b.t, b.sector_id, -b.r, -b.s, b.dots if b.dots is not None else 10**9),
    )
    retained: list[SectorBlock] = []
    dominated: list[SectorBlock] = []

    for idx, cand in enumerate(unique_blocks):
        is_dom = any(
            j != idx and _block_dominates(other, cand)
            for j, other in enumerate(unique_blocks)
        )
        if is_dom:
            dominated.append(cand)
        else:
            retained.append(cand)

    return retained, dominated


def _pareto_rs_staircase(bounds: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """Reduce ``(r, s)`` bounds on a fixed subsector to strictly increasing ``r`` / strictly decreasing ``s``."""
    pruned: list[tuple[int, int]] = []
    for r_val, s_val in sorted(set(bounds), key=lambda pair: (-pair[0], -pair[1])):
        if not pruned or s_val > pruned[-1][1]:
            pruned.append((r_val, s_val))
    pruned.reverse()
    return pruned


def estimate_kira_seed_count(
    propagator_count: int,
    blocks: Iterable[
        SectorBlock | Mapping[str, object] | tuple[int, int, int] | tuple[int, int, int, int | None]
    ],
    *,
    honor_dot_cap: bool = False,
) -> int:
    """Compute exact combinatorial number of seeded ``(n_1, ..., n_P)`` tuples across ``blocks``.

    Enumerates the exact union of active subsectors ``sub > 0`` with ``(sub & sec) == sub``
    and evaluates exact positive-propagator / ISP weak-composition counts (handling multi-block
    Pareto staircases and optional Kira ``d`` dot caps ``r_sub <= min(r, t_sub + d)``).
    """
    if not is_strict_int(propagator_count) or propagator_count < 1:
        raise ValueError(f"propagator_count must be >= 1, got {propagator_count!r}")

    mask_limit = (1 << propagator_count) - 1
    normalized_blocks: list[tuple[int, int, int, int | None]] = []
    for item in blocks:
        d_val: int | None = None
        if isinstance(item, SectorBlock):
            sec_ids = [item.sector_id]
            r_val, s_val = item.r, item.s
            if honor_dot_cap and item.dots is not None:
                d_val = int(item.dots)
        elif isinstance(item, tuple) and len(item) in (3, 4):
            sec_ids = [parse_sector_spec(item[0])]
            r_val, s_val = int(item[1]), int(item[2])
            if len(item) == 4 and item[3] is not None:
                d_val = int(item[3])
        elif isinstance(item, Mapping):
            if "sectors" in item and isinstance(item["sectors"], Iterable) and not isinstance(item["sectors"], str):
                sec_ids = [parse_sector_spec(x) for x in item["sectors"]]
            elif "sector_id" in item:
                sec_ids = [parse_sector_spec(item["sector_id"])]
            else:
                raise ValueError(f"Block mapping missing 'sector_id' or 'sectors': {item!r}")
            r_val = int(item["r"])  # type: ignore[arg-type]
            s_val = int(item["s"])  # type: ignore[arg-type]
            if "d" in item and item["d"] is not None:
                d_val = int(item["d"])  # type: ignore[arg-type]
        else:
            raise TypeError(f"Unsupported seed block specification: {item!r}")

        for sec in sec_ids:
            if sec < 0 or sec > mask_limit:
                raise ValueError(
                    f"Sector ID {sec} exceeds {propagator_count}-propagator bitmask {mask_limit}"
                )
            if sec > 0 and s_val >= 0:
                normalized_blocks.append((sec, r_val, s_val, d_val))

    if not normalized_blocks:
        return 0

    subsector_bounds: dict[int, list[tuple[int, int]]] = {}
    for sec, r_bound, s_bound, d_bound in normalized_blocks:
        sub = sec
        while sub > 0:
            t_sub = sub.bit_count()
            eff_r = min(r_bound, t_sub + d_bound) if d_bound is not None else r_bound
            if eff_r >= t_sub:
                subsector_bounds.setdefault(sub, []).append((eff_r, s_bound))
            sub = (sub - 1) & sec

    total_seeds = 0
    for sub, rs_list in subsector_bounds.items():
        t_sub = sub.bit_count()
        q_sub = propagator_count - t_sub
        staircase = _pareto_rs_staircase(rs_list)
        prev_r_count = 0
        for r_val, s_val in staircase:
            # Exact sum_{r = t_sub}^{r_val} comb(r - 1, t_sub - 1) == comb(r_val, t_sub)
            r_count = math.comb(r_val, t_sub)
            # Exact sum_{s = 0}^{s_val} comb(q_sub + s - 1, s) == comb(q_sub + s_val, q_sub)
            s_count = math.comb(q_sub + s_val, q_sub)
            total_seeds += (r_count - prev_r_count) * s_count
            prev_r_count = r_count

    return total_seeds


def _bitwise_maximal_sectors(sector_ids: Iterable[int]) -> tuple[int, ...]:
    unique = sorted({int(s) for s in sector_ids if int(s) > 0}, key=lambda s: (-s.bit_count(), s))
    maximal = [
        sec
        for sec in unique
        if not any(other != sec and (sec & other) == sec for other in unique)
    ]
    return tuple(maximal)


def compute_minimal_sector_envelope(
    integrals: str | Path | Sequence[KiraIntegral],
    *,
    topology: str | None = None,
    propagator_count: int | None = None,
    existing_top_sectors: Iterable[int | str] | None = None,
    cap_dots: bool = False,
) -> SectorEnvelope:
    """Group target integrals by ``sector_id > 0``, prune dominated blocks, and estimate seed savings."""
    parsed = (
        list(integrals)
        if isinstance(integrals, Sequence) and not isinstance(integrals, (str, Path)) and all(isinstance(x, KiraIntegral) for x in integrals)
        else parse_kira_integrals(integrals)
    )

    if topology is not None:
        clean_topo = _CONTEXT_PREFIX_RE.sub("", topology.strip())
        filtered = [it for it in parsed if it.topology == clean_topo]
    else:
        topos = sorted({it.topology for it in parsed})
        if len(topos) > 1:
            raise ValueError(f"Multiple topologies in integrals ({topos}); pass topology=... explicitly")
        clean_topo = topos[0] if topos else "unknown_topology"
        filtered = parsed

    if filtered:
        p_count = filtered[0].propagator_count
        if propagator_count is not None and propagator_count != p_count:
            raise ValueError(
                f"Propagator count mismatch for {clean_topo}: config has {propagator_count}, "
                f"integrals have {p_count}"
            )
    else:
        if propagator_count is None or propagator_count < 1:
            raise ValueError("Cannot infer propagator_count from empty integrals; pass propagator_count >= 1")
        p_count = propagator_count

    zero_sec_count = sum(1 for it in filtered if it.sector_id == 0)
    by_sector: dict[int, list[KiraIntegral]] = {}
    for it in filtered:
        if it.sector_id > 0:
            by_sector.setdefault(it.sector_id, []).append(it)

    active_blocks: list[SectorBlock] = []
    or_active = 0
    for sec_id, sec_ints in by_sector.items():
        or_active |= sec_id
        t_sec = sec_id.bit_count()
        r_max = max(it.r for it in sec_ints)
        s_max = max(it.s for it in sec_ints)
        active_blocks.append(
            SectorBlock(
                topology=clean_topo,
                sector_id=sec_id,
                propagator_count=p_count,
                t=t_sec,
                r=r_max,
                s=s_max,
                dots=(r_max - t_sec) if cap_dots else None,
                target_count=len(sec_ints),
            )
        )
    active_blocks.sort(key=lambda b: (-b.t, b.sector_id))

    retained, dominated = prune_dominated_sector_blocks(active_blocks)
    top_sectors = _bitwise_maximal_sectors(b.sector_id for b in retained)

    cfg_or = 0
    if existing_top_sectors is not None:
        for spec in existing_top_sectors:
            sec_val = parse_sector_spec(spec)
            if sec_val > (1 << p_count) - 1:
                raise ValueError(
                    f"existing_top_sectors entry {spec!r} ({sec_val}) exceeds {p_count}-propagator mask"
                )
            cfg_or |= sec_val

    if active_blocks:
        naive_top = or_active | cfg_or
        naive_r = max(max(b.r for b in active_blocks), naive_top.bit_count())
        naive_s = max(b.s for b in active_blocks)
        naive_seeds = estimate_kira_seed_count(p_count, [(naive_top, naive_r, naive_s)])
        minimal_seeds = estimate_kira_seed_count(p_count, retained, honor_dot_cap=cap_dots)
    else:
        naive_top = cfg_or
        naive_r = 0
        naive_s = 0
        naive_seeds = 0
        minimal_seeds = 0

    ratio = float(naive_seeds) / float(max(1, minimal_seeds)) if naive_seeds > 0 else 1.0
    return SectorEnvelope(
        topology=clean_topo,
        propagator_count=p_count,
        total_targets=len(filtered),
        scaleless_zero_sector_count=zero_sec_count,
        active_sector_blocks=tuple(active_blocks),
        retained_blocks=tuple(retained),
        dominated_blocks=tuple(dominated),
        top_level_sectors=top_sectors,
        naive_top_sector=naive_top,
        naive_r_max=naive_r,
        naive_s_max=naive_s,
        naive_seed_estimate=naive_seeds,
        minimal_seed_estimate=minimal_seeds,
        seed_reduction_ratio=ratio,
    )


def expand_pinched_sector_corners(
    topo: str,
    integrals_or_sectors: str | Path | Sequence[KiraIntegral] | Iterable[int | str | KiraIntegral],
    *,
    propagator_count: int | None = None,
    min_t: int = 1,
) -> list[KiraIntegral]:
    """Enumerate corner integrals ``n_i in {0, 1}`` across the full downward pinching closure.

    Kira ranks every integral listed in ``preferred_masters`` strictly ahead of any unlisted
    integral across all sectors. Including all pinched subsector corners prevents lower-``t``
    subsector corners from being inverted into dotted or higher-sector integrals.
    """
    if not is_strict_int(min_t) or min_t < 1:
        raise ValueError(f"min_t must be >= 1, got {min_t!r}")

    clean_topo = _CONTEXT_PREFIX_RE.sub("", topo.strip())
    if not _TOPO_NAME_RE.match(clean_topo):
        raise ValueError(f"Invalid topology name: {topo!r}")

    seed_sectors: set[int] = set()
    inferred_p: int | None = propagator_count
    masses: tuple[str, ...] | None = None

    if isinstance(integrals_or_sectors, (str, Path)):
        parsed_ints = parse_kira_integrals(integrals_or_sectors)
        matching_ints = [it for it in parsed_ints if it.topology == clean_topo]
        if not matching_ints:
            if parsed_ints:
                raise ValueError(f"No integrals found for topology {clean_topo!r}")
            return []
        inferred_p = matching_ints[0].propagator_count
        if propagator_count is not None and propagator_count != inferred_p:
            raise ValueError(
                f"Propagator count mismatch for {clean_topo}: expected {propagator_count}, got {inferred_p}"
            )
        masses = next((it.masses for it in matching_ints if it.masses is not None), None)
        for it in matching_ints:
            if it.sector_id > 0:
                seed_sectors.add(it.sector_id)
    else:
        saw_other_topo = False
        saw_matching_topo = False
        for item in integrals_or_sectors:
            if isinstance(item, KiraIntegral):
                if item.topology != clean_topo:
                    saw_other_topo = True
                    continue
                saw_matching_topo = True
                if inferred_p is None:
                    inferred_p = item.propagator_count
                elif inferred_p != item.propagator_count:
                    raise ValueError(
                        f"Propagator count mismatch for {clean_topo}: expected {inferred_p}, got {item.propagator_count}"
                    )
                if masses is None and item.masses is not None:
                    masses = item.masses
                if item.sector_id > 0:
                    seed_sectors.add(item.sector_id)
            elif is_strict_int(item):
                sec_val = parse_sector_spec(int(item))
                if sec_val > 0:
                    seed_sectors.add(sec_val)
            elif isinstance(item, str):
                tok = item.strip()
                if (tok.startswith("b") or tok.startswith("B")) and len(tok) >= 2 and set(tok[1:]) <= {"0", "1"}:
                    if inferred_p is None:
                        inferred_p = len(tok) - 1
                    elif inferred_p != len(tok) - 1:
                        raise ValueError(
                            f"Sector bitstring {tok!r} length {len(tok) - 1} != propagator_count {inferred_p}"
                        )
                    sec_val = parse_sector_spec(tok)
                    if sec_val > 0:
                        seed_sectors.add(sec_val)
                elif re.fullmatch(r"\d+", tok):
                    sec_val = int(tok)
                    if sec_val > 0:
                        seed_sectors.add(sec_val)
                else:
                    for it in parse_kira_integrals(tok):
                        if it.topology != clean_topo:
                            saw_other_topo = True
                            continue
                        saw_matching_topo = True
                        if inferred_p is None:
                            inferred_p = it.propagator_count
                        elif inferred_p != it.propagator_count:
                            raise ValueError(
                                f"Propagator count mismatch for {clean_topo}: expected {inferred_p}, got {it.propagator_count}"
                            )
                        if masses is None and it.masses is not None:
                            masses = it.masses
                        if it.sector_id > 0:
                            seed_sectors.add(it.sector_id)
            else:
                raise TypeError(f"Unsupported sector/integral entry: {item!r}")
        if saw_other_topo and not saw_matching_topo and not seed_sectors:
            raise ValueError(f"No integrals found for topology {clean_topo!r}")

    if not seed_sectors:
        return []
    if inferred_p is None or not is_strict_int(inferred_p) or inferred_p < 1:
        raise ValueError(
            f"propagator_count >= 1 is required when expanding raw sector IDs for {clean_topo!r}"
        )
    mask_limit = (1 << inferred_p) - 1
    pinched_sectors: set[int] = set()
    for sec in seed_sectors:
        if sec > mask_limit:
            raise ValueError(f"Sector ID {sec} exceeds {inferred_p}-propagator mask {mask_limit}")
        sub = sec
        while sub > 0:
            if sub.bit_count() >= min_t:
                pinched_sectors.add(sub)
            sub = (sub - 1) & sec

    return [
        KiraIntegral(
            topology=clean_topo,
            indices=tuple(1 if ((sub >> i) & 1) else 0 for i in range(inferred_p)),
            masses=masses,
        )
        for sub in sorted(pinched_sectors, key=lambda s: (s.bit_count(), s))
    ]


def build_cache_aware_preferred_masters(
    topo: str,
    integrals: str | Path | Sequence[KiraIntegral],
    *,
    pinned_masters: str | Path | Iterable[str | KiraIntegral] | None = None,
    propagator_count: int | None = None,
    include_pinched_corners: bool = True,
    min_pinched_t: int = 1,
    allow_uncached_dots: bool = False,
    max_per_sector: int = 4,
) -> list[KiraIntegral]:
    """Build cache-aware ``preferred_masters`` pairing pinned cached MIs with dotless uncached selection.

    Design invariants (validated against Kira ``integral_ordering: 5`` + FireFly):
    1. Every cached master in ``pinned_masters`` is preserved unconditionally in its sector so
       cached pool entries are never invalidated.
    2. When ``include_pinched_corners=True`` (default), every pinched subsector corner ``(1,...,1)``
       down to ``min_pinched_t`` is included so lower-``t`` corners are never inverted by Kira's
       global ``preferred_masters`` priority rule.
    3. On uncached sectors (``allow_uncached_dots=False``), dotted guesses ``(2,1,...,1)`` and
       large ``s >= 1`` ISP candidate lists are both omitted so native ``integral_ordering: 5``
       selects minimal dotless ISP masters without blowing up FireFly reconstruction.
    """
    if not is_strict_int(max_per_sector) or max_per_sector < 1:
        raise ValueError(f"max_per_sector must be >= 1, got {max_per_sector!r}")
    if not is_strict_int(min_pinched_t) or min_pinched_t < 1:
        raise ValueError(f"min_pinched_t must be >= 1, got {min_pinched_t!r}")

    clean_topo = _CONTEXT_PREFIX_RE.sub("", topo.strip())
    if not _TOPO_NAME_RE.match(clean_topo):
        raise ValueError(f"Invalid topology name: {topo!r}")

    parsed = (
        list(integrals)
        if isinstance(integrals, Sequence)
        and not isinstance(integrals, (str, Path))
        and all(isinstance(x, KiraIntegral) for x in integrals)
        else parse_kira_integrals(integrals)
    )
    matching = [it for it in parsed if it.topology == clean_topo]
    if parsed and not matching:
        raise ValueError(f"No integrals found for topology {clean_topo!r}")

    parsed_pinned: list[KiraIntegral] = []
    if pinned_masters is not None:
        raw_pinned = (
            list(pinned_masters)
            if isinstance(pinned_masters, Sequence)
            and not isinstance(pinned_masters, (str, Path))
            and all(isinstance(x, KiraIntegral) for x in pinned_masters)
            else parse_kira_integrals(pinned_masters)
        )
        matching_pinned = [it for it in raw_pinned if it.topology == clean_topo]
        if raw_pinned and not matching_pinned:
            raise ValueError(f"No pinned_masters found for topology {clean_topo!r}")
        parsed_pinned = matching_pinned

    p_count = propagator_count
    if matching:
        m_p = matching[0].propagator_count
        if p_count is not None and p_count != m_p:
            raise ValueError(
                f"Propagator count mismatch for {clean_topo}: expected {p_count}, got {m_p}"
            )
        p_count = m_p
    if parsed_pinned:
        pm_p = parsed_pinned[0].propagator_count
        if p_count is not None and p_count != pm_p:
            raise ValueError(
                f"Pinned master propagator count mismatch for {clean_topo}: expected {p_count}, got {pm_p}"
            )
        p_count = pm_p

    if not matching and not parsed_pinned:
        return []
    assert p_count is not None and p_count >= 1

    masses = next(
        (it.masses for it in (matching + parsed_pinned) if it.masses is not None),
        None,
    )
    pinned_by_sector: dict[int, list[KiraIntegral]] = {}
    pinned_seen_by_sec: dict[int, set[tuple[int, ...]]] = {}
    for pm in parsed_pinned:
        if pm.sector_id > 0:
            seen_s = pinned_seen_by_sec.setdefault(pm.sector_id, set())
            if pm.indices not in seen_s:
                seen_s.add(pm.indices)
                pinned_by_sector.setdefault(pm.sector_id, []).append(
                    pm if pm.masses is not None or masses is None else KiraIntegral(clean_topo, pm.indices, masses)
                )

    seed_sectors = {it.sector_id for it in matching if it.sector_id > 0} | set(pinned_by_sector.keys())
    if not seed_sectors:
        return []

    all_sectors: set[int] = set(seed_sectors)
    if include_pinched_corners:
        for sec in seed_sectors:
            sub = sec
            while sub > 0:
                if sub.bit_count() >= min_pinched_t:
                    all_sectors.add(sub)
                sub = (sub - 1) & sec

    ranked_all: list[KiraIntegral] = []
    for sec_id in sorted(all_sectors, key=lambda s: (s.bit_count(), s)):
        corner_idx = tuple(1 if ((sec_id >> i) & 1) else 0 for i in range(p_count))
        sec_pinned = pinned_by_sector.get(sec_id, [])
        sec_out: list[KiraIntegral] = []
        seen_idx: set[tuple[int, ...]] = set()

        for pm in sec_pinned:
            if pm.indices not in seen_idx:
                seen_idx.add(pm.indices)
                sec_out.append(pm)

        if corner_idx not in seen_idx:
            seen_idx.add(corner_idx)
            sec_out.append(KiraIntegral(topology=clean_topo, indices=corner_idx, masses=masses))

        if not sec_pinned and allow_uncached_dots and len(sec_out) < max_per_sector:
            for i in range(p_count):
                if (sec_id >> i) & 1:
                    dotted = list(corner_idx)
                    dotted[i] = 2
                    d_tup = tuple(dotted)
                    if d_tup not in seen_idx:
                        seen_idx.add(d_tup)
                        sec_out.append(KiraIntegral(topology=clean_topo, indices=d_tup, masses=masses))
                        if len(sec_out) >= max_per_sector:
                            break

        ranked_all.extend(sec_out)

    return ranked_all


def rank_preferred_masters(
    topo: str,
    integrals: str | Path | Sequence[KiraIntegral],
    max_per_sector: int = 4,
    *,
    include_pinched_corners: bool = False,
    pinned_masters: str | Path | Iterable[str | KiraIntegral] | None = None,
) -> list[KiraIntegral]:
    """Generate anti-spurious-``(d-4)``-pole master candidates per active sector.

    Within each active sector, builds the natural candidate pool (corner ``n_i in {0, 1}``,
    single-ISP ``s=1, dots=0`` numerators, single-dot ``dots=1, s=0`` propagators, plus
    actual targets in ``integrals``), sorted by ``(dots > 0, dots + s, dots, s, indices)``
    so corner and numerator-ISP masters are strictly preferred over dotted propagators.
    When ``pinned_masters`` or ``include_pinched_corners=True`` is supplied, pinned cached
    masters take top priority in their sectors and pinched subsector corners are included.
    """
    if not is_strict_int(max_per_sector) or max_per_sector < 1:
        raise ValueError(f"max_per_sector must be >= 1, got {max_per_sector!r}")

    if pinned_masters is not None:
        return build_cache_aware_preferred_masters(
            topo,
            integrals,
            pinned_masters=pinned_masters,
            include_pinched_corners=include_pinched_corners,
            allow_uncached_dots=False,
            max_per_sector=max_per_sector,
        )

    clean_topo = _CONTEXT_PREFIX_RE.sub("", topo.strip())
    if not _TOPO_NAME_RE.match(clean_topo):
        raise ValueError(f"Invalid topology name: {topo!r}")

    parsed = (
        list(integrals)
        if isinstance(integrals, Sequence) and not isinstance(integrals, (str, Path)) and all(isinstance(x, KiraIntegral) for x in integrals)
        else parse_kira_integrals(integrals)
    )
    matching = [it for it in parsed if it.topology == clean_topo]
    if not matching:
        if parsed:
            raise ValueError(f"No integrals found for topology {clean_topo!r}")
        return []

    p_count = matching[0].propagator_count
    masses = next((it.masses for it in matching if it.masses is not None), None)

    by_sector: dict[int, list[KiraIntegral]] = {}
    for it in matching:
        if it.sector_id > 0:
            by_sector.setdefault(it.sector_id, []).append(it)

    all_sectors: set[int] = set(by_sector.keys())
    if include_pinched_corners:
        for sec in list(by_sector.keys()):
            sub = sec
            while sub > 0:
                all_sectors.add(sub)
                sub = (sub - 1) & sec

    ranked_all: list[KiraIntegral] = []
    for sec_id in sorted(all_sectors, key=lambda s: (s.bit_count(), s)):
        corner = tuple(1 if ((sec_id >> i) & 1) else 0 for i in range(p_count))
        if sec_id not in by_sector:
            ranked_all.append(KiraIntegral(topology=clean_topo, indices=corner, masses=masses))
            continue

        pool: set[tuple[int, ...]] = {corner}

        # Single-ISP (s=1, dots=0) candidates on inactive slots
        for j in range(p_count):
            if not ((sec_id >> j) & 1):
                isp = list(corner)
                isp[j] = -1
                pool.add(tuple(isp))

        # Single-dot (dots=1, s=0) candidates on active slots
        for i in range(p_count):
            if (sec_id >> i) & 1:
                dotted = list(corner)
                dotted[i] = 2
                pool.add(tuple(dotted))

        # Actual target tuples appearing in this sector
        for target in by_sector[sec_id]:
            pool.add(target.indices)

        candidates = [
            KiraIntegral(topology=clean_topo, indices=tup, masses=masses)
            for tup in pool
        ]
        candidates.sort(
            key=lambda c: (c.dots > 0, c.dots + c.s, c.dots, c.s, c.indices)
        )
        ranked_all.extend(candidates[:max_per_sector])

    return ranked_all


def write_preferred_masters_file(
    path: str | Path,
    candidates: Sequence[KiraIntegral | str],
) -> Path:
    """Write deduplicated ``topo[n1,...,nP]`` lines cleanly to ``preferred_masters``."""
    target = _ensure_writable_path(path)
    parsed = parse_kira_integrals(candidates)
    lines = [cand.format_kira(compact=True) for cand in parsed]
    content = ("\n".join(lines) + "\n") if lines else ""
    _atomic_write_text(target, content)
    return target


def _parse_exact_fraction(value: object, name: str = "value") -> Fraction:
    if isinstance(value, Fraction):
        return value
    if is_strict_int(value):
        return Fraction(int(value), 1)
    if isinstance(value, str):
        compact = re.sub(r"\s+", "", value)
        if not compact or len(compact) > 200 or not _EXACT_REAL_TOKEN_RE.match(compact):
            raise ValueError(f"Expected exact rational or decimal string for {name}, got {value!r}")
        return Fraction(compact)
    raise ValueError(f"Unsupported exact rational type for {name}: {value!r} (floats are refused)")


def _parse_gaussian_rational(value: object, name: str = "value") -> tuple[Fraction, Fraction]:
    """Parse an exact real or Gaussian rational ``re + I*im`` into ``(Fraction, Fraction)``."""
    if isinstance(value, (Fraction, int)) and not isinstance(value, bool):
        return _parse_exact_fraction(value, name), Fraction(0)
    if isinstance(value, (tuple, list)) and len(value) == 2:
        return _parse_exact_fraction(value[0], f"{name}.re"), _parse_exact_fraction(value[1], f"{name}.im")
    if isinstance(value, Mapping) and "re" in value and "im" in value:
        return _parse_exact_fraction(value["re"], f"{name}.re"), _parse_exact_fraction(value["im"], f"{name}.im")
    if not isinstance(value, str):
        raise ValueError(f"Unsupported Gaussian rational specification for {name}: {value!r}")

    text = value.strip()
    if not text:
        raise ValueError(f"Empty rational specification for {name}")

    # Fast path for pure real rational/decimal
    compact = re.sub(r"\s+", "", text)
    if _EXACT_REAL_TOKEN_RE.match(compact):
        return Fraction(compact), Fraction(0)

    # Convert inline exact decimal / scientific literals to exact (num/den) before AST eval
    def _dec_to_frac_src(s_in: str) -> str:
        return re.sub(
            r"(?<![A-Za-z0-9_.])(?:\d+\.\d*(?:[eE][+-]?\d+)?|\.\d+(?:[eE][+-]?\d+)?|\d+[eE][+-]?\d+)(?![A-Za-z0-9_.])",
            lambda m: (
                str(Fraction(m.group(0)).numerator)
                if Fraction(m.group(0)).denominator == 1
                else f"({Fraction(m.group(0)).numerator}/{Fraction(m.group(0)).denominator})"
            ),
            s_in,
        )

    # Safe AST evaluation over exact Fractions and imaginary unit I / imunit
    expr_src = _dec_to_frac_src(re.sub(r"\^", "**", text))
    try:
        tree = ast.parse(expr_src, mode="eval")
    except SyntaxError as exc:
        raise ValueError(f"Cannot parse Gaussian rational {value!r} for {name}") from exc

    def _eval_gauss(node: ast.AST) -> tuple[Fraction, Fraction]:
        if isinstance(node, ast.Expression):
            return _eval_gauss(node.body)
        if isinstance(node, ast.Constant):
            if is_strict_int(node.value):
                return Fraction(int(node.value), 1), Fraction(0)
            raise ValueError(f"Float constants are not exact rationals in {value!r}; pass exact fraction string")
        if isinstance(node, ast.Name):
            if node.id in {"I", "i", "imunit"}:
                return Fraction(0), Fraction(1)
            raise ValueError(f"Unexpected symbol {node.id!r} in numeric rational {value!r}")
        if isinstance(node, ast.UnaryOp):
            re_v, im_v = _eval_gauss(node.operand)
            if isinstance(node.op, ast.UAdd):
                return re_v, im_v
            if isinstance(node.op, ast.USub):
                return -re_v, -im_v
            raise ValueError(f"Unsupported unary operator in {value!r}")
        if isinstance(node, ast.BinOp):
            l_re, l_im = _eval_gauss(node.left)
            r_re, r_im = _eval_gauss(node.right)
            if isinstance(node.op, ast.Add):
                return l_re + r_re, l_im + r_im
            if isinstance(node.op, ast.Sub):
                return l_re - r_re, l_im - r_im
            if isinstance(node.op, ast.Mult):
                return l_re * r_re - l_im * r_im, l_re * r_im + l_im * r_re
            if isinstance(node.op, ast.Div):
                denom = r_re * r_re + r_im * r_im
                if denom == 0:
                    raise ZeroDivisionError(f"Division by zero in {value!r}")
                return (l_re * r_re + l_im * r_im) / denom, (l_im * r_re - l_re * r_im) / denom
            if isinstance(node.op, ast.Pow):
                if r_im != 0 or r_re.denominator != 1:
                    raise ValueError(f"Non-integer exponent in Gaussian rational {value!r}")
                exp = int(r_re.numerator)
                acc_re, acc_im = Fraction(1), Fraction(0)
                b_re, b_im = l_re, l_im
                if exp < 0:
                    denom = b_re * b_re + b_im * b_im
                    if denom == 0:
                        raise ZeroDivisionError(f"Zero to negative power in {value!r}")
                    b_re, b_im = b_re / denom, -b_im / denom
                    exp = -exp
                for _ in range(exp):
                    acc_re, acc_im = acc_re * b_re - acc_im * b_im, acc_re * b_im + acc_im * b_re
                return acc_re, acc_im
        raise ValueError(f"Unsupported syntax in Gaussian rational {value!r}")

    return _eval_gauss(tree)


MonomialKey = tuple[tuple[str, int], ...]


class _SparsePoly:
    """Exact sparse multivariate polynomial over ``Fraction`` with ``imunit^2 -> -1`` folding."""

    def __init__(
        self,
        terms: Mapping[MonomialKey, Fraction] | None = None,
        *,
        imunit_symbols: frozenset[str] = frozenset({"imunit"}),
    ) -> None:
        cleaned: dict[MonomialKey, Fraction] = {}
        for mono, coeff in (terms or {}).items():
            if coeff == 0:
                continue
            eff_coeff = coeff
            kept_factors: list[tuple[str, int]] = []
            for sym, exp in mono:
                if exp == 0:
                    continue
                if sym in imunit_symbols and exp >= 2:
                    rem = exp % 4
                    if rem in (2, 3):
                        eff_coeff = -eff_coeff
                    if rem in (1, 3):
                        kept_factors.append((sym, 1))
                else:
                    kept_factors.append((sym, exp))
            if eff_coeff != 0:
                norm_key = tuple(sorted(kept_factors))
                cleaned[norm_key] = cleaned.get(norm_key, Fraction(0)) + eff_coeff
                if cleaned[norm_key] == 0:
                    del cleaned[norm_key]
        self._imunit_symbols = imunit_symbols
        self.terms = cleaned

    def fold_imunit(self, imunit_symbol: str = "imunit") -> _SparsePoly:
        return _SparsePoly(self.terms, imunit_symbols=self._imunit_symbols | {imunit_symbol})

    @classmethod
    def const(cls, value: Fraction | int) -> _SparsePoly:
        frac = value if isinstance(value, Fraction) else Fraction(int(value), 1)
        return cls({(): frac} if frac != 0 else {})

    @classmethod
    def symbol(cls, name: str, power: int = 1, coeff: Fraction | int = 1) -> _SparsePoly:
        frac = coeff if isinstance(coeff, Fraction) else Fraction(int(coeff), 1)
        if frac == 0:
            return cls()
        return cls({((name, power),): frac} if power != 0 else {(): frac})

    def is_zero(self) -> bool:
        return not self.terms

    def symbols(self) -> set[str]:
        return {sym for mono in self.terms for sym, _ in mono}

    def __add__(self, other: _SparsePoly) -> _SparsePoly:
        merged = dict(self.terms)
        for mono, coeff in other.terms.items():
            merged[mono] = merged.get(mono, Fraction(0)) + coeff
        return _SparsePoly(merged)

    def __sub__(self, other: _SparsePoly) -> _SparsePoly:
        merged = dict(self.terms)
        for mono, coeff in other.terms.items():
            merged[mono] = merged.get(mono, Fraction(0)) - coeff
        return _SparsePoly(merged)

    def __neg__(self) -> _SparsePoly:
        return _SparsePoly({mono: -coeff for mono, coeff in self.terms.items()})

    def __mul__(self, other: _SparsePoly) -> _SparsePoly:
        if self.is_zero() or other.is_zero():
            return _SparsePoly()
        acc: dict[MonomialKey, Fraction] = {}
        for m1, c1 in self.terms.items():
            for m2, c2 in other.terms.items():
                exps: dict[str, int] = dict(m1)
                for sym, pw in m2:
                    exps[sym] = exps.get(sym, 0) + pw
                key = tuple(sorted((s, p) for s, p in exps.items() if p != 0))
                acc[key] = acc.get(key, Fraction(0)) + c1 * c2
        return _SparsePoly(acc)

    def div_scalar(self, denom: _SparsePoly) -> _SparsePoly:
        if len(denom.terms) != 1 or () not in denom.terms:
            raise ValueError("Non-constant polynomial denominator in kinematic invariant expression")
        c = denom.terms[()]
        if c == 0:
            raise ZeroDivisionError("Zero denominator in kinematic invariant expression")
        return _SparsePoly({mono: coeff / c for mono, coeff in self.terms.items()})

    def pow_int(self, exp: int) -> _SparsePoly:
        if exp < 0:
            if len(self.terms) == 1 and () in self.terms:
                return _SparsePoly.const(Fraction(1, 1) / (self.terms[()] ** (-exp)))
            raise ValueError("Negative symbolic exponent in kinematic invariant expression")
        acc = _SparsePoly.const(1)
        base = self
        n = exp
        while n > 0:
            if n & 1:
                acc = acc * base
            base = base * base
            n >>= 1
        return acc


def _format_fraction_coeff(frac: Fraction, *, wrap_non_int: bool = True) -> str:
    if frac.denominator == 1:
        return str(frac.numerator)
    s = f"{frac.numerator}/{frac.denominator}"
    return f"({s})" if wrap_non_int else s


def _format_kira_poly(
    poly: _SparsePoly,
    *,
    ref_mass: str,
    imunit_symbol: str = "imunit",
    preserve_int_zero: bool = False,
) -> int | str:
    if poly.is_zero():
        return 0 if preserve_int_zero else "0"

    # Special canonical formatting for (alpha_re + (alpha_im)*imunit)*ref_mass^p
    if poly.symbols() <= {ref_mass, imunit_symbol} and imunit_symbol in poly.symbols():
        ref_powers: set[int] = set()
        im_powers: set[int] = set()
        for mono in poly.terms:
            d = dict(mono)
            ref_powers.add(d.get(ref_mass, 0))
            im_powers.add(d.get(imunit_symbol, 0))
        if len(ref_powers) == 1 and im_powers <= {0, 1}:
            p_ref = next(iter(ref_powers))
            re_key = ((ref_mass, p_ref),) if p_ref != 0 else ()
            im_elems = [(imunit_symbol, 1)] + ([(ref_mass, p_ref)] if p_ref != 0 else [])
            im_key = tuple(sorted(im_elems))
            alpha_re = poly.terms.get(re_key, Fraction(0))
            alpha_im = poly.terms.get(im_key, Fraction(0))
            scale_suffix = "" if p_ref == 0 else (f"*{ref_mass}" if p_ref == 1 else f"*{ref_mass}^{p_ref}")
            return f"({alpha_re} + ({alpha_im})*{imunit_symbol}){scale_suffix}"

    # Single-monomial fast path (e.g. "mb^2", "-mb^2", "8*mb^2", "(16402500/43681)*mb^2")
    if len(poly.terms) == 1:
        mono, coeff = next(iter(poly.terms.items()))
        if not mono:
            return _format_fraction_coeff(coeff, wrap_non_int=False)
        factors = [sym if pw == 1 else f"{sym}^{pw}" for sym, pw in mono]
        var_part = "*".join(factors)
        if coeff == 1:
            return var_part
        if coeff == -1:
            return f"-{var_part}"
        return f"{_format_fraction_coeff(coeff, wrap_non_int=True)}*{var_part}"

    # General deterministic multi-term formatting
    ordered_items = sorted(poly.terms.items(), key=lambda kv: (kv[0]))
    pieces: list[str] = []
    for idx, (mono, coeff) in enumerate(ordered_items):
        sign = "-" if coeff < 0 else "+"
        abs_c = abs(coeff)
        if not mono:
            term_body = _format_fraction_coeff(abs_c, wrap_non_int=False)
        else:
            var_part = "*".join(sym if pw == 1 else f"{sym}^{pw}" for sym, pw in mono)
            if abs_c == 1:
                term_body = var_part
            else:
                term_body = f"{_format_fraction_coeff(abs_c, wrap_non_int=True)}*{var_part}"
        if idx == 0:
            pieces.append(f"-{term_body}" if sign == "-" else term_body)
        else:
            pieces.append(f" {sign} {term_body}")
    return "".join(pieces)


def _normalize_algebraic_src(expr_str: str) -> str:
    s = re.sub(r"\s+", " ", expr_str.strip()).replace("$", "_DLR_")
    s = re.sub(r"\^", "**", s)
    # Normalize Mathematica implicit / whitespace multiplication: "(a) (b)", "2(a)", ")x", "2 mb^2", "a b c"
    prev = None
    while prev != s:
        prev = s
        s = re.sub(r"(\))\s*(\()", r"\1*\2", s)
        s = re.sub(r"(\d)\s*(\()", r"\1*\2", s)
        s = re.sub(r"(\d|\))\s*([A-Za-z_])", r"\1*\2", s)
        s = re.sub(r"([A-Za-z_][A-Za-z0-9_]*)\s+(\()", r"\1*\2", s)
        s = re.sub(r"([A-Za-z0-9_]+)\s+([A-Za-z_][A-Za-z0-9_]*)", r"\1*\2", s)
    return s


def _eval_kira_expr_to_poly(
    raw_expr: int | str,
    *,
    symbol_map: Mapping[str, _SparsePoly],
    squared_symbol_map: Mapping[str, _SparsePoly],
) -> _SparsePoly:
    if is_strict_int(raw_expr):
        return _SparsePoly.const(int(raw_expr))
    if not isinstance(raw_expr, str):
        raise ValueError(f"Unsupported Kira kinematic expression: {raw_expr!r}")
    src = _normalize_algebraic_src(raw_expr)
    if not src:
        return _SparsePoly.const(0)
    try:
        tree = ast.parse(src, mode="eval")
    except SyntaxError as exc:
        raise ValueError(f"Cannot parse Kira kinematic expression: {raw_expr!r}") from exc

    def _walk(node: ast.AST) -> _SparsePoly:
        if isinstance(node, ast.Expression):
            return _walk(node.body)
        if isinstance(node, ast.Constant):
            if is_strict_int(node.value):
                return _SparsePoly.const(int(node.value))
            raise ValueError(f"Non-exact float literal in Kira expression {raw_expr!r}")
        if isinstance(node, ast.Name):
            sym = node.id.replace("_DLR_", "$")
            if sym in symbol_map:
                return symbol_map[sym]
            if sym in squared_symbol_map:
                raise ValueError(
                    f"Symbol {sym!r} appeared at odd power in {raw_expr!r}, "
                    f"but only {sym}^2 was specified in point_rationals"
                )
            raise ValueError(
                f"Kinematic invariant {sym!r} in expression {raw_expr!r} has no value in point_rationals"
            )
        if isinstance(node, ast.UnaryOp):
            val = _walk(node.operand)
            if isinstance(node.op, ast.UAdd):
                return val
            if isinstance(node.op, ast.USub):
                return -val
            raise ValueError(f"Unsupported unary operator in {raw_expr!r}")
        if isinstance(node, ast.BinOp):
            if isinstance(node.op, ast.Pow):
                if not (isinstance(node.right, ast.Constant) and is_strict_int(node.right.value)):
                    if (
                        isinstance(node.right, ast.UnaryOp)
                        and isinstance(node.right.op, ast.USub)
                        and isinstance(node.right.operand, ast.Constant)
                        and is_strict_int(node.right.operand.value)
                    ):
                        exp = -int(node.right.operand.value)
                    else:
                        raise ValueError(f"Non-integer power in {raw_expr!r}")
                else:
                    exp = int(node.right.value)
                if isinstance(node.left, ast.Name):
                    base_sym = node.left.id.replace("_DLR_", "$")
                    if base_sym in squared_symbol_map:
                        if exp % 2 != 0:
                            raise ValueError(
                                f"Complex/squared mass symbol {base_sym!r} raised to odd power {exp} in {raw_expr!r}"
                            )
                        return squared_symbol_map[base_sym].pow_int(exp // 2)
                return _walk(node.left).pow_int(exp)

            lhs = _walk(node.left)
            rhs = _walk(node.right)
            if isinstance(node.op, ast.Add):
                return lhs + rhs
            if isinstance(node.op, ast.Sub):
                return lhs - rhs
            if isinstance(node.op, ast.Mult):
                return lhs * rhs
            if isinstance(node.op, ast.Div):
                return lhs.div_scalar(rhs)
        raise ValueError(f"Unsupported syntax in Kira expression {raw_expr!r}")

    return _walk(tree)


def _validated_rule_integrals(
    rhs: str, prop_counts: Mapping[str, int], imunit_symbol: str = "imunit",
) -> list[KiraIntegral]:
    """Parse a homogeneous linear form over Q(i)(d, imunit, ...) and return its nonzero leaves."""
    if _POISONED_WOLFRAM_RHS_RE.search(rhs) or "_INT_" in rhs:
        raise ValueError("Invalid symbol in Kira RHS")
    integrals: dict[str, KiraIntegral] = {}
    names: dict[tuple[str, tuple[int, ...]], str] = {}

    def replace_integral(match: re.Match[str]) -> str:
        if match.group(1) in _WOLFRAM_BUILTIN_HEADS:
            return match.group()
        integral = _parse_single_integral_token(match.group())
        if prop_counts.get(integral.topology) != integral.propagator_count:
            raise ValueError(f"Undeclared family or invalid arity in {match.group()}")
        name = names.setdefault((integral.topology, integral.indices), f"_INT_{len(names)}")
        integrals[name] = integral
        return f" {name} "

    rhs = re.sub(r"(?<![\w$])(\d+)(?=[A-Za-z])", r"\1 ", rhs)
    expr = _RHS_USER_INTEGRAL_FINDER.sub(replace_integral, rhs)
    expr = _RHS_KIRA_CALL_FINDER.sub(replace_integral, expr)
    expr = re.sub(r"(?:[A-Za-z][A-Za-z0-9_]*`)+([A-Za-z][A-Za-z0-9_$]*)", r"\1", expr)
    expr = re.sub(r"\bRational\s*\[\s*([+-]?\d+)\s*,\s*([+-]?\d+)\s*\]", r"((\1)/(\2))", expr)
    expr = re.sub(r"\bComplex\s*\[\s*([^,\[\]]+)\s*,\s*([^,\[\]]+)\s*\]", r"((\1)+(\2)*I)", expr)

    # Token boundaries matter for implicit multiplication and identifiers such as p1x.
    tokens = re.findall(r"[A-Za-z_][A-Za-z0-9_$]*|\d+|\*\*|[^\s]", expr)
    src = []
    scalar_names: dict[str, str] = {}
    prev_atom = False
    for tok in tokens:
        atom = tok[0].isalnum() or tok[0] == "_"
        if not atom and tok not in {"+", "-", "*", "/", "^", "**", "(", ")"}:
            raise ValueError(f"Invalid Kira RHS token {tok!r}")
        if prev_atom and (atom or tok == "("):
            src.append("*")
        if atom and not tok.isdigit() and tok not in integrals:
            if tok in _FORBIDDEN_RHS_IDENTIFIERS:
                raise ValueError(f"Invalid RHS symbol {tok}")
            tok = scalar_names.setdefault(tok, f"_SCALAR_{len(scalar_names)}")
        src.append("**" if tok == "^" else tok)
        prev_atom = atom or tok == ")"
    try:
        tree = ast.parse(" ".join(src), mode="eval")
    except SyntaxError as exc:
        raise ValueError("Malformed Kira RHS") from exc

    has_imag_unit = ("I" in scalar_names) or ("i" in scalar_names)
    poly_items = [(name, alias) for name, alias in scalar_names.items() if name not in {"I", "i"}]

    if poly_items:
        base_dom = ZZ_I if has_imag_unit else ZZ
        fld, gens = xfield(tuple(alias for _, alias in poly_items), base_dom)
        zero_elem: Any = fld.zero
        one_elem: Any = fld.one
        symbols: dict[str, Any] = {alias: gen for (_, alias), gen in zip(poly_items, gens)}
        if has_imag_unit:
            imag_elem = fld.domain.convert(sp.I) * one_elem
            for i_tok in ("I", "i"):
                if i_tok in scalar_names:
                    symbols[scalar_names[i_tok]] = imag_elem

        def _const_int(val: int) -> Any:
            return one_elem * int(val)
    else:
        base_q = QQ_I if has_imag_unit else QQ
        zero_elem = base_q.zero
        one_elem = base_q.one
        symbols = {}
        if has_imag_unit:
            imag_q = base_q.convert(sp.I)
            for i_tok in ("I", "i"):
                if i_tok in scalar_names:
                    symbols[scalar_names[i_tok]] = imag_q

        def _const_int(val: int) -> Any:
            return base_q.convert(int(val))

    # Each subtree is an affine form over the exact rational function field; "" denotes the scalar term.
    def walk(node: ast.AST) -> dict[str, Any]:
        if isinstance(node, ast.Constant) and is_strict_int(node.value):
            return {"": _const_int(int(node.value))}
        if isinstance(node, ast.Name):
            if node.id in integrals:
                return {node.id: one_elem}
            return {"": symbols[node.id]}
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            form = walk(node.operand)
            return {k: -v for k, v in form.items()} if isinstance(node.op, ast.USub) else form
        if not isinstance(node, ast.BinOp):
            raise ValueError("Unsupported Kira RHS syntax")
        left, right = walk(node.left), walk(node.right)
        if isinstance(node.op, (ast.Add, ast.Sub)):
            is_sub = isinstance(node.op, ast.Sub)
            for key, val in right.items():
                prev = left.get(key)
                if prev is None:
                    left[key] = -val if is_sub else val
                else:
                    left[key] = (prev - val) if is_sub else (prev + val)
            return left
        if isinstance(node.op, ast.Mult):
            if not left or not right:
                if left.keys() <= {""} and right.keys() <= {""}:
                    return {}
                # Even 0 * (nonlinear) was already validated when walking children; linear * 0 == 0
                return {}
            if right.keys() != {""}:
                left, right = right, left
            if right.keys() == {""}:
                r_sc = right[""]
                if r_sc == zero_elem:
                    return {}
                return {k: v * r_sc for k, v in left.items()}
        if isinstance(node.op, ast.Div):
            if not right:
                raise ValueError("Identically zero divisor in Kira RHS")
            if right.keys() == {""}:
                divisor = right[""]
                if divisor == zero_elem:
                    raise ValueError("Identically zero divisor in Kira RHS")
                if not left:
                    return {}
                return {k: v / divisor for k, v in left.items()}
        if isinstance(node.op, ast.Pow):
            if not right:
                return {"": one_elem}
            if right.keys() == {""}:
                r_val = right[""]
                # Check integer literal exponent on AST right node directly
                exp_int: int | None = None
                if isinstance(node.right, ast.Constant) and is_strict_int(node.right.value):
                    exp_int = int(node.right.value)
                elif (
                    isinstance(node.right, ast.UnaryOp)
                    and isinstance(node.right.op, (ast.UAdd, ast.USub))
                    and isinstance(node.right.operand, ast.Constant)
                    and is_strict_int(node.right.operand.value)
                ):
                    raw_e = int(node.right.operand.value)
                    exp_int = -raw_e if isinstance(node.right.op, ast.USub) else raw_e
                else:
                    r_expr = r_val.as_expr() if poly_items else sp.sympify(r_val)
                    if r_expr.is_Integer:
                        exp_int = int(r_expr)
                if exp_int is not None:
                    if exp_int == 0:
                        return {"": one_elem}
                    if exp_int == 1:
                        return left
                    if not left:
                        if exp_int < 0:
                            raise ValueError("Negative power of zero in Kira RHS")
                        return {"": zero_elem}
                    if left.keys() == {""}:
                        base_val = left[""]
                        if exp_int < 0 and base_val == zero_elem:
                            raise ValueError("Negative power of zero in Kira RHS")
                        return {"": base_val ** exp_int}
        raise ValueError("Nonlinear integral or invalid operation in Kira RHS")

    im_alias = scalar_names.get(imunit_symbol)
    im_sym = sp.Symbol(im_alias) if im_alias is not None else None
    leaves = []
    for name, coeff in walk(tree.body).items():
        if coeff == zero_elem:
            continue
        if not name:
            raise ValueError("Nonzero scalar term in Kira RHS")
        if poly_items and im_sym is not None and not coeff.denom.is_ground:
            den_expr = coeff.denom.as_expr()
            if den_expr.has(im_sym) and any(den_expr.subs(im_sym, sign).expand() == 0 for sign in (sp.I, -sp.I)):
                raise ValueError(f"CMS {imunit_symbol} specialization pole")
        leaves.append(integrals[name])
    return leaves


def postprocess_cms_kira_rules_wl(
    rule_file_path: str | Path,
    *,
    output_path: str | Path | None = None,
    imunit_symbol: str = "imunit",
) -> str:
    """Generate a Wolfram Language snippet importing ``kira_myintegrals.m`` with ``Global`imunit -> I``.

    Substitutes ``Global`imunit -> I`` and ``I^2 -> -1`` (automatic on ``Complex[0, 1]`` in Wolfram),
    simplifies every master-integral rational coefficient via ``Together``, and aborts with non-zero
    exit status if any ``1 + imunit^2`` denominator pole produces ``Indeterminate`` / ``ComplexInfinity``.
    When ``rule_file_path`` already exists on disk, also validates immediately in pure Python that no
    exported rule RHS has an ``imunit -> +/-I`` (``1 + imunit^2``) specialization pole.
    """
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", imunit_symbol):
        raise ValueError(f"Invalid imunit_symbol: {imunit_symbol!r}")
    r_path = Path(rule_file_path)
    if r_path.is_file():
        pairs = _split_wolfram_rules(r_path.read_text(encoding="utf-8"))
        lhs_integrals = [_parse_single_integral_token(lhs) for lhs, _ in pairs]
        masters_path = r_path.parent / "masters"
        if masters_path.is_file():
            lhs_integrals.extend(parse_kira_integrals(masters_path))
        prop_counts = {m.topology: m.propagator_count for m in lhs_integrals}
        for lhs, rhs in pairs:
            try:
                _validated_rule_integrals(rhs, prop_counts, imunit_symbol)
            except ValueError as exc:
                raise ValueError(f"Invalid CMS rule for {lhs} in {r_path}: {exc}") from exc
    escaped_in = str(rule_file_path).replace("\\", "\\\\").replace('"', '\\"')
    lines = [
        "Module[{rawRules, cmsSub, evalCoeff, simplifiedRules},",
        f'  rawRules = Get["{escaped_in}"];',
        f'  cmsSub = {{Symbol["Global`{imunit_symbol}"] -> I, {imunit_symbol} -> I, HoldPattern[I^2] -> -1}};',
        "  evalCoeff[c_] := Module[{reduced, den, res},",
        "    reduced = Cancel[Together[c], Extension -> I];",
        "    den = Denominator[reduced];",
        f"    If[AnyTrue[{{I, -I}}, Expand[den /. {imunit_symbol} -> #] === 0 &],",
        '      WriteString["stderr", "CMS_IMUNIT_SPECIALIZATION_POLE\\n"]; Exit[1]',
        "    ];",
        "    res = Quiet[Check[Together[reduced /. cmsSub], $Failed]];",
        "    If[!FreeQ[res, Indeterminate | ComplexInfinity | _DirectedInfinity | $Failed | $Aborted],",
        '      WriteString["stderr", "CMS_IMUNIT_SPECIALIZATION_POLE\\n"]; Exit[1]',
        "    ];",
        "    res",
        "  ];",
        "  simplifiedRules = Replace[",
        "    rawRules,",
        "    Rule[lhs_, rhs_] :> Rule[",
        "      lhs,",
        "      Collect[rhs, _userIntegral | _[___Integer], evalCoeff]",
        "    ],",
        "    {1}",
        "  ];",
    ]
    if output_path is not None:
        escaped_out = str(output_path).replace("\\", "\\\\").replace('"', '\\"')
        lines.append(f'  Put[simplifiedRules, "{escaped_out}"];')
    lines.append("  simplifiedRules")
    lines.append("]")
    return "\n".join(lines)


def _format_kinematics_yaml_struct(kin_doc: Mapping[str, Any]) -> dict[str, Any]:
    kin = dict(kin_doc.get("kinematics") or {})
    out_kin: dict[str, Any] = {}
    for key, val in kin.items():
        if key in {"incoming_momenta", "outgoing_momenta", "momentum_conservation"} and isinstance(val, list):
            out_kin[key] = _FlowList(val)
        elif key == "kinematic_invariants" and isinstance(val, list):
            out_kin[key] = [_FlowList(item) if isinstance(item, list) else item for item in val]
        elif key == "scalarproduct_rules" and isinstance(val, list):
            if not val:
                out_kin[key] = _FlowList([])
            else:
                formatted_rules = []
                for item in val:
                    if isinstance(item, list) and len(item) == 2:
                        lhs = _FlowList(item[0]) if isinstance(item[0], list) else item[0]
                        formatted_rules.append(_FlowList([lhs, item[1]]))
                    else:
                        formatted_rules.append(item)
                out_kin[key] = formatted_rules
        else:
            out_kin[key] = val
    return {"kinematics": out_kin}


def _format_integralfamilies_yaml_struct(fam_doc: Mapping[str, Any]) -> dict[str, Any]:
    fams = list(fam_doc.get("integralfamilies") or [])
    out_fams = []
    for fam in fams:
        entry = dict(fam)
        if isinstance(entry.get("loop_momenta"), list):
            entry["loop_momenta"] = _FlowList(entry["loop_momenta"])
        if isinstance(entry.get("top_level_sectors"), list):
            entry["top_level_sectors"] = _FlowList(entry["top_level_sectors"])
        if isinstance(entry.get("propagators"), list):
            props = []
            for p in entry["propagators"]:
                if isinstance(p, list):
                    props.append(_FlowList(p))
                elif isinstance(p, dict):
                    props.append(_FlowDict(p))
                else:
                    props.append(p)
            entry["propagators"] = props
        out_fams.append(entry)
    return {"integralfamilies": out_fams}


def apply_kinematics_mode(
    family_dir: str | Path,
    kinematics_mode: Literal["symbolic", "numeric_point"] = "symbolic",
    point_rationals: Mapping[str, object] | None = None,
    *,
    cms_mode: Literal["algebraic_imunit", "keep_complex_mass_symbol"] = "algebraic_imunit",
    ref_mass: str | None = None,
    imunit_symbol: str = "imunit",
    update_export_yaml: bool = True,
) -> dict[str, Any]:
    """Rewrite ``config/kinematics.yaml`` and ``config/integralfamilies.yaml`` for ``symbolic`` or ``numeric_point`` mode."""
    if kinematics_mode not in {"symbolic", "numeric_point"}:
        raise ValueError(f"Unsupported kinematics_mode: {kinematics_mode!r}")
    if cms_mode not in {"algebraic_imunit", "keep_complex_mass_symbol"}:
        raise ValueError(f"Unsupported cms_mode: {cms_mode!r}")

    fdir = _ensure_writable_path(family_dir)
    kin_path = fdir / "config/kinematics.yaml"
    fam_path = fdir / "config/integralfamilies.yaml"
    exp_path = fdir / "export.yaml"

    if not kin_path.is_file() or not fam_path.is_file():
        raise FileNotFoundError(
            f"Missing config/kinematics.yaml or config/integralfamilies.yaml in {fdir}"
        )

    kin_orig = _backup_once(kin_path) or kin_path
    fam_orig = _backup_once(fam_path) or fam_path
    if exp_path.is_file():
        _backup_once(exp_path)

    base_kin_doc = yaml.safe_load(kin_orig.read_text(encoding="utf-8")) or {}
    base_fam_doc = yaml.safe_load(fam_orig.read_text(encoding="utf-8")) or {}
    # Preserve any top_level_sectors already updated in live integralfamilies.yaml while taking
    # original symbolic propagator masses from fam_orig!
    live_fam_doc = yaml.safe_load(fam_path.read_text(encoding="utf-8")) or {}
    live_sectors_by_name = {
        str(entry.get("name")): entry.get("top_level_sectors")
        for entry in (live_fam_doc.get("integralfamilies") or [])
        if isinstance(entry, Mapping) and "name" in entry
    }
    for entry in base_fam_doc.get("integralfamilies") or []:
        name = str(entry.get("name"))
        if name in live_sectors_by_name and live_sectors_by_name[name] is not None:
            entry["top_level_sectors"] = live_sectors_by_name[name]

    if kinematics_mode == "symbolic":
        _atomic_write_text(kin_path, _dump_kira_yaml(_format_kinematics_yaml_struct(base_kin_doc)))
        _atomic_write_text(fam_path, _dump_kira_yaml(_format_integralfamilies_yaml_struct(base_fam_doc)))
        reconstruct_mass = bool((base_kin_doc.get("kinematics") or {}).get("symbol_to_replace_by_one"))
        if update_export_yaml and exp_path.is_file():
            exp_doc = yaml.safe_load(exp_path.read_text(encoding="utf-8")) or {}
            for job in exp_doc.get("jobs") or []:
                if isinstance(job, dict) and isinstance(job.get("kira2math"), dict):
                    job["kira2math"]["reconstruct_mass"] = reconstruct_mass
            _atomic_write_text(exp_path, _dump_kira_yaml(exp_doc))
        return {
            "kinematics_mode": "symbolic",
            "cms_mode": None,
            "ref_mass": None,
            "ref_mass_value": None,
            "reconstruct_mass": reconstruct_mass,
            "kinematic_invariants": list((base_kin_doc.get("kinematics") or {}).get("kinematic_invariants") or []),
            "complex_masses": {},
            "wolfram_cms_postprocess_snippet": None,
        }

    if not point_rationals:
        raise ValueError("point_rationals must be provided when kinematics_mode='numeric_point'")

    kin_section = dict(base_kin_doc.get("kinematics") or {})
    declared_invs: list[tuple[str, int]] = []
    inv_dims: dict[str, int] = {}
    for item in kin_section.get("kinematic_invariants") or []:
        if isinstance(item, (list, tuple)) and len(item) == 2:
            sym_name = str(item[0]).strip()
            dim_val = int(item[1])
            declared_invs.append((sym_name, dim_val))
            inv_dims[sym_name] = dim_val

    # Parse all entries in point_rationals into direct symbol values and squared-mass values
    direct_vals: dict[str, tuple[Fraction, Fraction]] = {}
    squared_vals: dict[str, tuple[Fraction, Fraction]] = {}
    for raw_key, raw_val in point_rationals.items():
        key = str(raw_key).strip()
        re_q, im_q = _parse_gaussian_rational(raw_val, key)
        matched_sq_base: str | None = None
        for suf in _SQ_SUFFIXES:
            if key.endswith(suf) and len(key) > len(suf):
                matched_sq_base = key[: -len(suf)]
                break
        if matched_sq_base is not None:
            squared_vals[matched_sq_base] = (re_q, im_q)
            direct_vals[key] = (re_q, im_q)
        else:
            direct_vals[key] = (re_q, im_q)

    # Identify symbols appearing in propagator mass-squared entries
    prop_text_blob = " ".join(
        str(p[1])
        for fam in (base_fam_doc.get("integralfamilies") or [])
        for p in (fam.get("propagators") or [])
        if isinstance(p, (list, tuple)) and len(p) >= 2
    )
    prop_tokens = set(re.findall(r"[A-Za-z][A-Za-z0-9_$]*", prop_text_blob))

    # Select positive real dimension-1 reference mass symbol (or synthesize mscale = 1 if massless)
    synthesized_mscale = False
    chosen_ref: str | None = ref_mass.strip() if isinstance(ref_mass, str) and ref_mass.strip() else None
    if chosen_ref is not None:
        if (
            (chosen_ref in inv_dims and inv_dims[chosen_ref] != 1)
            or chosen_ref in {"s", "t", "u"}
            or any(chosen_ref.endswith(suf) for suf in _SQ_SUFFIXES)
        ):
            raise ValueError(
                f"Reference mass {chosen_ref!r} must have mass dimension 1, "
                f"got dim={inv_dims.get(chosen_ref, 'non-mass')}"
            )
        if chosen_ref in direct_vals:
            ref_re, ref_im = direct_vals[chosen_ref]
            if ref_im != 0 or ref_re <= 0:
                raise ValueError(f"Reference mass {chosen_ref!r} must be strictly positive real, got {(ref_re, ref_im)}")
            m_ref = ref_re
        else:
            raise ValueError(f"Explicit ref_mass={chosen_ref!r} not found in point_rationals")
    else:
        dim1_candidates: list[str] = [
            sym
            for sym, dim in declared_invs
            if dim == 1 and sym in direct_vals and direct_vals[sym][1] == 0 and direct_vals[sym][0] > 0
        ]
        # Prefer one that appears in integralfamilies.yaml propagators
        prop_dim1 = [sym for sym in dim1_candidates if sym in prop_tokens]
        if prop_dim1:
            chosen_ref = prop_dim1[0]
            m_ref = direct_vals[chosen_ref][0]
        elif dim1_candidates:
            chosen_ref = dim1_candidates[0]
            m_ref = direct_vals[chosen_ref][0]
        else:
            # Check remaining positive real mass-like keys in point_rationals (excluding s, t, u, *_sq)
            mandelstam_like = {"s", "t", "u"}
            fallback_candidates = [
                k
                for k, (re_q, im_q) in direct_vals.items()
                if k not in mandelstam_like
                and inv_dims.get(k, 1) == 1
                and not any(k.endswith(suf) for suf in _SQ_SUFFIXES)
                and im_q == 0
                and re_q > 0
            ]
            if fallback_candidates:
                chosen_ref = sorted(fallback_candidates)[0]
                m_ref = direct_vals[chosen_ref][0]
            else:
                chosen_ref = "mscale"
                m_ref = Fraction(1, 1)
                synthesized_mscale = True

    m_ref_sq = m_ref * m_ref
    symbol_map: dict[str, _SparsePoly] = {chosen_ref: _SparsePoly.symbol(chosen_ref, 1)}
    squared_symbol_map: dict[str, _SparsePoly] = {}
    complex_masses_report: dict[str, dict[str, str]] = {}
    kept_complex_symbols: list[str] = []
    used_imunit = False

    # Populate substitution maps for all declared and point invariants
    all_symbols = list(dict.fromkeys([sym for sym, _ in declared_invs] + list(direct_vals) + list(squared_vals)))
    for sym in all_symbols:
        if sym == chosen_ref or (sym not in inv_dims and any(sym.endswith(suf) for suf in _SQ_SUFFIXES)):
            continue
        dim = inv_dims.get(sym, 2 if sym in {"s", "t", "u"} else 1)

        if sym in squared_vals and sym not in direct_vals:
            re_sq, im_sq = squared_vals[sym]
            if im_sq == 0:
                squared_symbol_map[sym] = _SparsePoly.symbol(chosen_ref, 2, coeff=re_sq / m_ref_sq)
            else:
                alpha_re = re_sq / m_ref_sq
                alpha_im = im_sq / m_ref_sq
                complex_masses_report[sym] = {
                    "re_sq": str(re_sq),
                    "im_sq": str(im_sq),
                    "alpha_re": str(alpha_re),
                    "alpha_im": str(alpha_im),
                }
                if cms_mode == "algebraic_imunit":
                    used_imunit = True
                    squared_symbol_map[sym] = (
                        _SparsePoly.symbol(chosen_ref, 2, coeff=alpha_re)
                        + _SparsePoly.symbol(imunit_symbol, 1, coeff=alpha_im) * _SparsePoly.symbol(chosen_ref, 2)
                    )
                else:
                    kept_complex_symbols.append(sym)
                    symbol_map[sym] = _SparsePoly.symbol(sym, 1)
            continue

        if sym in direct_vals:
            re_v, im_v = direct_vals[sym]
            if dim == 2:
                if im_v == 0:
                    symbol_map[sym] = _SparsePoly.symbol(chosen_ref, 2, coeff=re_v / m_ref_sq)
                else:
                    alpha_re = re_v / m_ref_sq
                    alpha_im = im_v / m_ref_sq
                    used_imunit = True
                    symbol_map[sym] = (
                        _SparsePoly.symbol(chosen_ref, 2, coeff=alpha_re)
                        + _SparsePoly.symbol(imunit_symbol, 1, coeff=alpha_im) * _SparsePoly.symbol(chosen_ref, 2)
                    )
            elif dim == 1:
                if im_v == 0:
                    symbol_map[sym] = _SparsePoly.symbol(chosen_ref, 1, coeff=re_v / m_ref)
                else:
                    # Complex mass given at dim=1: sym^2 = (re^2 - im^2) + I*(2*re*im)
                    re_sq = re_v * re_v - im_v * im_v
                    im_sq = 2 * re_v * im_v
                    alpha_re = re_sq / m_ref_sq
                    alpha_im = im_sq / m_ref_sq
                    complex_masses_report[sym] = {
                        "re_sq": str(re_sq),
                        "im_sq": str(im_sq),
                        "alpha_re": str(alpha_re),
                        "alpha_im": str(alpha_im),
                    }
                    if cms_mode == "algebraic_imunit":
                        used_imunit = True
                        squared_symbol_map[sym] = (
                            _SparsePoly.symbol(chosen_ref, 2, coeff=alpha_re)
                            + _SparsePoly.symbol(imunit_symbol, 1, coeff=alpha_im) * _SparsePoly.symbol(chosen_ref, 2)
                        )
                    else:
                        kept_complex_symbols.append(sym)
                        symbol_map[sym] = _SparsePoly.symbol(sym, 1)
            elif dim == 0:
                if im_v == 0:
                    symbol_map[sym] = _SparsePoly.const(re_v)
                else:
                    used_imunit = True
                    symbol_map[sym] = _SparsePoly.const(re_v) + _SparsePoly.symbol(imunit_symbol, 1, coeff=im_v)

    scale_dim_by_sym: dict[str, int] = {chosen_ref: 1}
    for c_sym in kept_complex_symbols:
        scale_dim_by_sym[c_sym] = inv_dims.get(c_sym, 1)

    def _validate_dimensionful_poly(poly: _SparsePoly, raw_expr: object, context: str) -> _SparsePoly:
        folded = poly.fold_imunit(imunit_symbol)
        if folded.is_zero():
            return folded
        for mono in folded.terms:
            s_dim = sum(pw * scale_dim_by_sym.get(sym, 0) for sym, pw in mono if sym != imunit_symbol)
            if s_dim <= 0:
                raise ValueError(
                    f"Dimensionful {context} {raw_expr!r} contains unscaled bare numeric constant "
                    "without scale dimension in numeric_point mode"
                )
        return folded

    # Rewrite scalarproduct_rules in config/kinematics.yaml
    rewritten_sp_rules = []
    for entry in kin_section.get("scalarproduct_rules") or []:
        if not (isinstance(entry, list) and len(entry) == 2):
            rewritten_sp_rules.append(entry)
            continue
        lhs_sp, rhs_sp = entry
        poly = _validate_dimensionful_poly(
            _eval_kira_expr_to_poly(
                rhs_sp,
                symbol_map=symbol_map,
                squared_symbol_map=squared_symbol_map,
            ),
            rhs_sp,
            "scalarproduct_rules RHS",
        )
        formatted_rhs = _format_kira_poly(
            poly,
            ref_mass=chosen_ref,
            imunit_symbol=imunit_symbol,
            preserve_int_zero=is_strict_int(rhs_sp),
        )
        rewritten_sp_rules.append([lhs_sp, formatted_rhs])

    # Rewrite propagator mass-squared expressions in config/integralfamilies.yaml
    for fam_entry in base_fam_doc.get("integralfamilies") or []:
        new_props = []
        for prop in fam_entry.get("propagators") or []:
            if isinstance(prop, list) and len(prop) == 2:
                mom_expr, mass_sq_expr = prop
                poly = _validate_dimensionful_poly(
                    _eval_kira_expr_to_poly(
                        mass_sq_expr,
                        symbol_map=symbol_map,
                        squared_symbol_map=squared_symbol_map,
                    ),
                    mass_sq_expr,
                    "propagator mass-squared",
                )
                formatted_msq = _format_kira_poly(
                    poly,
                    ref_mass=chosen_ref,
                    imunit_symbol=imunit_symbol,
                    preserve_int_zero=is_strict_int(mass_sq_expr),
                )
                new_props.append([mom_expr, formatted_msq])
            else:
                new_props.append(prop)
        fam_entry["propagators"] = new_props

    new_invariants: list[list[Any]] = [[chosen_ref, 1]]
    if used_imunit:
        new_invariants.append([imunit_symbol, 0])
    for c_sym in kept_complex_symbols:
        new_invariants.append([c_sym, inv_dims.get(c_sym, 1)])

    kin_section["kinematic_invariants"] = new_invariants
    kin_section["scalarproduct_rules"] = rewritten_sp_rules
    kin_section["symbol_to_replace_by_one"] = chosen_ref
    out_kin_doc = {"kinematics": kin_section}

    _atomic_write_text(kin_path, _dump_kira_yaml(_format_kinematics_yaml_struct(out_kin_doc)))
    _atomic_write_text(fam_path, _dump_kira_yaml(_format_integralfamilies_yaml_struct(base_fam_doc)))

    if update_export_yaml and exp_path.is_file():
        exp_doc = yaml.safe_load(exp_path.read_text(encoding="utf-8")) or {}
        for job in exp_doc.get("jobs") or []:
            if isinstance(job, dict) and isinstance(job.get("kira2math"), dict):
                job["kira2math"]["reconstruct_mass"] = True
        _atomic_write_text(exp_path, _dump_kira_yaml(exp_doc))

    topo_name = str(((base_fam_doc.get("integralfamilies") or [{}])[0]).get("name", "topology"))
    default_rule_path = fdir / "results" / topo_name / "kira_myintegrals.m"
    cms_snippet = (
        postprocess_cms_kira_rules_wl(default_rule_path, imunit_symbol=imunit_symbol)
        if used_imunit
        else None
    )

    return {
        "kinematics_mode": "numeric_point",
        "cms_mode": cms_mode if complex_masses_report else None,
        "ref_mass": chosen_ref,
        "ref_mass_value": str(m_ref),
        "synthesized_mscale": synthesized_mscale,
        "reconstruct_mass": True,
        "symbol_to_replace_by_one": chosen_ref,
        "kinematic_invariants": new_invariants,
        "scalarproduct_rules": rewritten_sp_rules,
        "complex_masses": complex_masses_report,
        "imunit_symbol": imunit_symbol if used_imunit else None,
        "wolfram_cms_postprocess_snippet": cms_snippet,
    }


def _detect_target_list_filename(fdir: Path, jobs_orig_doc: Mapping[str, Any] | None) -> str:
    if (fdir / "myintegrals").is_file() or (fdir / f"myintegrals{BACKUP_SUFFIX}").is_file():
        return "myintegrals"
    if jobs_orig_doc:
        for job in jobs_orig_doc.get("jobs") or []:
            if isinstance(job, Mapping) and isinstance(job.get("reduce_sectors"), Mapping):
                sel = job["reduce_sectors"].get("select_integrals") or {}
                if isinstance(sel, Mapping):
                    for item in sel.get("select_mandatory_list") or []:
                        if isinstance(item, list) and len(item) == 2 and (fdir / str(item[1])).is_file():
                            return str(item[1])
                        if isinstance(item, list) and len(item) == 1 and (fdir / str(item[0])).is_file():
                            return str(item[0])
    return "myintegrals"


def _extract_orig_integral_ordering(jobs_orig_doc: Mapping[str, Any] | None) -> int | None:
    if not jobs_orig_doc:
        return None
    for job in jobs_orig_doc.get("jobs") or []:
        if isinstance(job, Mapping) and isinstance(job.get("reduce_sectors"), Mapping):
            ord_val = job["reduce_sectors"].get("integral_ordering")
            if is_strict_int(ord_val):
                return int(ord_val)
    return None


def _build_kira_jobs_doc(
    *,
    topology: str,
    target_filename: str,
    blocks: Sequence[SectorBlock],
    use_preferred_masters: bool,
    enable_firefly: bool,
    conditional_resume: bool,
    probe_only: bool,
    integral_ordering: int | None = None,
    preferred_masters_filename: str = "preferred_masters",
    emit_dot_cap: bool | None = None,
) -> dict[str, Any]:
    reduce_entries = [blk.to_kira_reduce_entry(emit_dots=emit_dot_cap) for blk in blocks]
    rs_body: dict[str, Any] = {
        "reduce": reduce_entries,
        "select_integrals": {
            "select_mandatory_list": [_FlowList([topology, target_filename])],
        },
    }
    if use_preferred_masters:
        rs_body["preferred_masters"] = preferred_masters_filename
    eff_ordering = int(integral_ordering) if integral_ordering is not None else (5 if use_preferred_masters else None)
    if eff_ordering is not None:
        rs_body["integral_ordering"] = eff_ordering
    if conditional_resume:
        rs_body["conditional"] = True

    rs_body["run_symmetries"] = True
    rs_body["run_initiate"] = True
    if probe_only:
        rs_body["run_triangular"] = False
        rs_body["run_back_substitution"] = False
    else:
        rs_body["run_triangular"] = True
        if enable_firefly:
            rs_body["run_firefly"] = True
        else:
            rs_body["run_back_substitution"] = True

    return {"jobs": [{"reduce_sectors": rs_body}]}


def _build_kira_export_doc(
    *,
    topology: str,
    target_filename: str,
    reconstruct_mass: bool,
) -> dict[str, Any]:
    return {
        "jobs": [
            {
                "kira2math": {
                    "target": [_FlowList([topology, target_filename])],
                    "reconstruct_mass": bool(reconstruct_mass),
                }
            }
        ]
    }


def optimize_kira_family_dir(
    family_dir: str | Path,
    *,
    kinematics_mode: Literal["symbolic", "numeric_point"] = "symbolic",
    point_rationals: Mapping[str, object] | None = None,
    cms_mode: Literal["algebraic_imunit", "keep_complex_mass_symbol"] = "algebraic_imunit",
    ref_mass: str | None = None,
    use_preferred_masters: bool = False,
    max_preferred_per_sector: int = 4,
    enable_firefly: bool = False,
    conditional_resume: bool = True,
    extra_target_integrals: Iterable[str | KiraIntegral] | None = None,
    cap_dots: bool = False,
    integral_ordering: int | None = None,
    prefer_dotless_uncached: bool = False,
    pinned_masters: str | Path | Iterable[str | KiraIntegral] | None = None,
    include_pinched_corners: bool = False,
) -> dict[str, Any]:
    """Optimize an ABISS/Kira family directory in place with idempotent ``*.abiss_orig`` backups."""
    if integral_ordering is not None and (
        not is_strict_int(integral_ordering) or int(integral_ordering) < 1 or int(integral_ordering) > 8
    ):
        raise ValueError(f"integral_ordering must be an integer in 1..8, got {integral_ordering!r}")

    fdir = _ensure_writable_path(family_dir)
    if not fdir.is_dir():
        raise FileNotFoundError(f"Kira family directory does not exist: {fdir}")

    jobs_path = fdir / "jobs.yaml"
    export_path = fdir / "export.yaml"
    fam_path = fdir / "config/integralfamilies.yaml"
    kin_path = fdir / "config/kinematics.yaml"
    pref_file_path = fdir / "preferred_masters"

    for required in (jobs_path, fam_path, kin_path):
        if not required.is_file():
            raise FileNotFoundError(f"Required Kira file missing: {required}")

    # Snapshot pre-existing files so any mid-flight validation error rolls back atomically
    tracked_paths = [jobs_path, export_path, fam_path, kin_path, pref_file_path]
    pre_snapshots: dict[Path, bytes | None] = {
        p: (p.read_bytes() if p.is_file() else None) for p in tracked_paths
    }
    pre_backups_existed: dict[Path, bool] = {
        p.with_name(p.name + BACKUP_SUFFIX): p.with_name(p.name + BACKUP_SUFFIX).exists()
        for p in tracked_paths
    }

    try:
        # 1. Idempotent one-time backups (*.abiss_orig)
        jobs_backup = _backup_once(jobs_path) or jobs_path
        _backup_once(export_path)
        fam_backup = _backup_once(fam_path) or fam_path
        _backup_once(kin_path)

        jobs_orig_doc = yaml.safe_load(jobs_backup.read_text(encoding="utf-8")) or {}
        target_filename = _detect_target_list_filename(fdir, jobs_orig_doc)
        myintegrals_path = fdir / target_filename
        if not myintegrals_path.is_file():
            raise FileNotFoundError(f"Target integral list missing: {myintegrals_path}")
        if myintegrals_path not in pre_snapshots:
            pre_snapshots[myintegrals_path] = myintegrals_path.read_bytes()
            my_bak = myintegrals_path.with_name(myintegrals_path.name + BACKUP_SUFFIX)
            pre_backups_existed[my_bak] = my_bak.exists()
        _backup_once(myintegrals_path)

        # 2. Load topology metadata from original integralfamilies.yaml
        fam_orig_doc = yaml.safe_load(fam_backup.read_text(encoding="utf-8")) or {}
        fam_entries = list(fam_orig_doc.get("integralfamilies") or [])
        if not fam_entries:
            raise ValueError(f"No integralfamilies entries in {fam_backup}")
        primary_fam = dict(fam_entries[0])
        topo_name = _CONTEXT_PREFIX_RE.sub("", str(primary_fam["name"]).strip())
        propagators = list(primary_fam.get("propagators") or [])
        p_count = len(propagators)
        if p_count < 1:
            raise ValueError(f"Topology {topo_name} has zero propagators in {fam_backup}")
        orig_top_sectors = list(primary_fam.get("top_level_sectors") or [])

        # 3. Parse target integrals and validate optional extra_target_integrals & pinned_masters in memory first
        base_integrals = parse_kira_integrals(myintegrals_path)
        for it in base_integrals:
            if it.topology != topo_name or it.propagator_count != p_count:
                raise ValueError(
                    f"Integral {it.format_kira()} does not match family {topo_name} (P={p_count})"
                )

        added_extras: list[KiraIntegral] = []
        if extra_target_integrals is not None:
            seen_keys = {(it.topology, it.indices) for it in base_integrals}
            for extra in parse_kira_integrals(extra_target_integrals):
                if extra.topology != topo_name or extra.propagator_count != p_count:
                    raise ValueError(
                        f"Extra target {extra.format_kira()} does not match family {topo_name} (P={p_count})"
                    )
                key = (extra.topology, extra.indices)
                if key not in seen_keys:
                    seen_keys.add(key)
                    base_integrals.append(extra)
                    added_extras.append(extra)

        pinned_list: list[KiraIntegral] = []
        if pinned_masters is not None:
            for pm in parse_kira_integrals(pinned_masters):
                if pm.topology != topo_name or pm.propagator_count != p_count:
                    raise ValueError(
                        f"Pinned master {pm.format_kira()} does not match family {topo_name} (P={p_count})"
                    )
                pinned_list.append(pm)

        # 4. Compute minimal sector envelope (including pinned_list so cap_dots never clips pinned masters!)
        envelope_inputs = (list(base_integrals) + pinned_list) if pinned_list else base_integrals
        envelope = compute_minimal_sector_envelope(
            envelope_inputs,
            topology=topo_name,
            propagator_count=p_count,
            existing_top_sectors=orig_top_sectors,
            cap_dots=bool(cap_dots),
        )

        # 5. Apply kinematics mode BEFORE mutating target list so errors roll back cleanly
        live_fam_doc = yaml.safe_load(fam_backup.read_text(encoding="utf-8")) or {}
        live_fam_doc["integralfamilies"][0]["top_level_sectors"] = list(envelope.top_level_sectors)
        _atomic_write_text(fam_path, _dump_kira_yaml(_format_integralfamilies_yaml_struct(live_fam_doc)))

        kin_result = apply_kinematics_mode(
            fdir,
            kinematics_mode=kinematics_mode,
            point_rationals=point_rationals,
            cms_mode=cms_mode,
            ref_mass=ref_mass,
            update_export_yaml=False,
        )
        reconstruct_mass = bool(kin_result["reconstruct_mass"])

        if added_extras:
            _atomic_write_text(
                myintegrals_path,
                "\n".join(it.format_kira(compact=True) for it in base_integrals) + "\n",
            )

        # 6. Optional / cache-aware preferred_masters generation
        preferred_candidates: list[KiraIntegral] = []
        preferred_path: Path | None = None
        eff_use_preferred = bool(use_preferred_masters)

        if prefer_dotless_uncached:
            if pinned_list or use_preferred_masters:
                preferred_candidates = build_cache_aware_preferred_masters(
                    topo_name,
                    base_integrals,
                    pinned_masters=pinned_list if pinned_list else None,
                    propagator_count=p_count,
                    include_pinched_corners=True,
                    allow_uncached_dots=False,
                    max_per_sector=max_preferred_per_sector,
                )
                preferred_path = write_preferred_masters_file(
                    pref_file_path,
                    preferred_candidates,
                )
                eff_use_preferred = True
            else:
                eff_use_preferred = False
        elif pinned_list:
            preferred_candidates = build_cache_aware_preferred_masters(
                topo_name,
                base_integrals,
                pinned_masters=pinned_list,
                propagator_count=p_count,
                include_pinched_corners=True,
                allow_uncached_dots=True,
                max_per_sector=max_preferred_per_sector,
            )
            preferred_path = write_preferred_masters_file(
                pref_file_path,
                preferred_candidates,
            )
            eff_use_preferred = True
        elif use_preferred_masters:
            preferred_candidates = rank_preferred_masters(
                topo_name,
                base_integrals,
                max_per_sector=max_preferred_per_sector,
                include_pinched_corners=include_pinched_corners,
            )
            preferred_path = write_preferred_masters_file(
                pref_file_path,
                preferred_candidates,
            )

        # 7. Write jobs.yaml, jobs_probe.yaml, and export.yaml
        orig_integral_ordering = _extract_orig_integral_ordering(jobs_orig_doc)
        if integral_ordering is not None:
            eff_integral_ordering: int | None = int(integral_ordering)
        elif prefer_dotless_uncached:
            eff_integral_ordering = 5
        elif orig_integral_ordering is not None:
            eff_integral_ordering = orig_integral_ordering
        elif eff_use_preferred:
            eff_integral_ordering = 5
        else:
            eff_integral_ordering = None

        jobs_doc = _build_kira_jobs_doc(
            topology=topo_name,
            target_filename=target_filename,
            blocks=envelope.retained_blocks,
            use_preferred_masters=eff_use_preferred,
            enable_firefly=enable_firefly,
            conditional_resume=conditional_resume,
            probe_only=False,
            integral_ordering=eff_integral_ordering,
        )
        jobs_probe_doc = _build_kira_jobs_doc(
            topology=topo_name,
            target_filename=target_filename,
            blocks=envelope.retained_blocks,
            use_preferred_masters=eff_use_preferred,
            enable_firefly=enable_firefly,
            conditional_resume=conditional_resume,
            probe_only=True,
            integral_ordering=eff_integral_ordering,
        )
        export_doc = _build_kira_export_doc(
            topology=topo_name,
            target_filename=target_filename,
            reconstruct_mass=reconstruct_mass,
        )

        jobs_probe_path = fdir / "jobs_probe.yaml"
        _atomic_write_text(jobs_path, _dump_kira_yaml(jobs_doc))
        _atomic_write_text(jobs_probe_path, _dump_kira_yaml(jobs_probe_doc))
        _atomic_write_text(export_path, _dump_kira_yaml(export_doc))

        manifest_options: dict[str, Any] = {
            "kinematics_mode": kinematics_mode,
            "cms_mode": cms_mode if kinematics_mode == "numeric_point" else None,
            "use_preferred_masters": eff_use_preferred,
            "preferred_masters_filename": "preferred_masters" if eff_use_preferred else None,
            "integral_ordering": eff_integral_ordering,
            "max_preferred_per_sector": max_preferred_per_sector if eff_use_preferred else None,
            "enable_firefly": enable_firefly,
            "conditional_resume": conditional_resume,
            "cap_dots": bool(cap_dots),
            "prefer_dotless_uncached": bool(prefer_dotless_uncached),
            "pinned_master_count": len(pinned_list),
        }

        manifest: dict[str, Any] = {
            "schema_version": 1,
            "family_dir": str(fdir),
            "topology": topo_name,
            "propagator_count": p_count,
            "target_filename": target_filename,
            "extra_targets_added": [it.format_kira() for it in added_extras],
            "options": manifest_options,
            "envelope": envelope.to_dict(),
            "kinematics": kin_result,
            "preferred_masters": {
                "enabled": eff_use_preferred,
                "path": str(preferred_path) if preferred_path is not None else None,
                "count": len(preferred_candidates),
                "pinned_count": len(pinned_list),
                "candidates": [c.format_kira() for c in preferred_candidates],
            },
            "files": {
                "jobs_yaml": str(jobs_path),
                "jobs_probe_yaml": str(jobs_probe_path),
                "export_yaml": str(export_path),
                "integralfamilies_yaml": str(fam_path),
                "kinematics_yaml": str(kin_path),
                "myintegrals": str(myintegrals_path),
            },
        }
        atomic_json(fdir / MANIFEST_FILENAME, manifest)
        return manifest
    except Exception:
        for orig_p, orig_bytes in pre_snapshots.items():
            if orig_bytes is not None:
                orig_p.write_bytes(orig_bytes)
            elif orig_p.exists():
                orig_p.unlink()
        for bak_p, existed in pre_backups_existed.items():
            if not existed and bak_p.exists():
                bak_p.unlink()
        raise


_POISONED_WOLFRAM_RHS_RE = re.compile(
    r"(?:\$Failed|\$Aborted|\bNull\b|\bIndeterminate\b|\bDirectedInfinity\b|\bComplexInfinity\b|\bInfinity\b|\bMissing\b)"
)
_FORBIDDEN_RHS_IDENTIFIERS: frozenset[str] = frozenset(
    {"Null", "Indeterminate", "DirectedInfinity", "ComplexInfinity", "Infinity", "Missing", "True", "False"}
)


def _extract_integrals_from_wolfram_expr(
    expr_text: str,
    known_prop_counts: Mapping[str, int],
    *,
    strict_arity: bool = False,
) -> list[KiraIntegral]:
    found: list[KiraIntegral] = []
    seen: set[tuple[str, tuple[int, ...]]] = set()

    for m in _RHS_USER_INTEGRAL_FINDER.finditer(expr_text):
        topo = m.group(1)
        if topo in _WOLFRAM_BUILTIN_HEADS:
            continue
        idx_raw = (m.group(3) or "").strip()
        if not idx_raw:
            if strict_arity:
                raise ValueError(f"userIntegral missing propagator indices on RHS: {m.group(0)!r}")
            continue
        indices = _parse_int_tuple(idx_raw, m.group(0))
        if topo in known_prop_counts and len(indices) != known_prop_counts[topo]:
            if strict_arity:
                raise ValueError(
                    f"Wrong propagator arity on RHS for {topo}: expected {known_prop_counts[topo]}, got {len(indices)}"
                )
            continue
        key = (topo, indices)
        if key not in seen:
            seen.add(key)
            found.append(KiraIntegral(topology=topo, indices=indices))

    # Strip userIntegral[...] spans before scanning plain topo[n1,...,nP] calls
    scrubbed = _RHS_USER_INTEGRAL_FINDER.sub(" ", expr_text)
    for m in _RHS_KIRA_CALL_FINDER.finditer(scrubbed):
        topo = m.group(1)
        if topo in _WOLFRAM_BUILTIN_HEADS or topo == "userIntegral":
            continue
        indices = _parse_int_tuple(m.group(2), m.group(0))
        if topo in known_prop_counts and len(indices) != known_prop_counts[topo]:
            if strict_arity:
                raise ValueError(
                    f"Wrong propagator arity on RHS for {topo}: expected {known_prop_counts[topo]}, got {len(indices)}"
                )
            continue
        key = (topo, indices)
        if key not in seen:
            seen.add(key)
            found.append(KiraIntegral(topology=topo, indices=indices))

    return found


def _split_wolfram_rules(rule_text: str) -> list[tuple[str, str]]:
    """Parse top-level Wolfram ``{lhs -> rhs, ...}`` rule lists without invoking Mathematica."""
    stripped = _strip_wolfram_comments(rule_text).strip()
    if not stripped:
        return []
    if stripped.endswith(";"):
        stripped = stripped[:-1].strip()
    if stripped.startswith("{") and stripped.endswith("}"):
        body = stripped[1:-1].strip()
    else:
        body = stripped
    if not body:
        return []

    entries: list[str] = []
    b_square = 0
    b_round = 0
    b_curly = 0
    start = 0
    for idx, ch in enumerate(body):
        if ch == "[":
            b_square += 1
        elif ch == "]":
            b_square -= 1
        elif ch == "(":
            b_round += 1
        elif ch == ")":
            b_round -= 1
        elif ch == "{":
            b_curly += 1
        elif ch == "}":
            b_curly -= 1
        elif ch == "," and b_square == 0 and b_round == 0 and b_curly == 0:
            seg = body[start:idx].strip()
            if seg:
                entries.append(seg)
            start = idx + 1
    tail = body[start:].strip()
    if tail:
        entries.append(tail)

    pairs: list[tuple[str, str]] = []
    for entry in entries:
        if entry == "Null":
            continue
        # Locate top-level '->' or ':>' or 'Rule[lhs, rhs]'
        b_sq = 0
        b_rd = 0
        b_cu = 0
        arrow_pos = -1
        i = 0
        while i < len(entry):
            ch = entry[i]
            if ch == "[":
                b_sq += 1
            elif ch == "]":
                b_sq -= 1
            elif ch == "(":
                b_rd += 1
            elif ch == ")":
                b_rd -= 1
            elif ch == "{":
                b_cu += 1
            elif ch == "}":
                b_cu -= 1
            elif (
                b_sq == 0
                and b_rd == 0
                and b_cu == 0
                and i + 1 < len(entry)
                and entry[i : i + 2] in {"->", ":>"}
            ):
                arrow_pos = i
                break
            i += 1

        if arrow_pos >= 0:
            pairs.append((entry[:arrow_pos].strip(), entry[arrow_pos + 2 :].strip()))
            continue

        if entry.startswith("Rule[") and entry.endswith("]"):
            inner = entry[5:-1]
            b_sq = b_rd = b_cu = 0
            comma_pos = -1
            for j, ch in enumerate(inner):
                if ch == "[":
                    b_sq += 1
                elif ch == "]":
                    b_sq -= 1
                elif ch == "(":
                    b_rd += 1
                elif ch == ")":
                    b_rd -= 1
                elif ch == "{":
                    b_cu += 1
                elif ch == "}":
                    b_cu -= 1
                elif ch == "," and b_sq == 0 and b_rd == 0 and b_cu == 0:
                    comma_pos = j
                    break
            if comma_pos >= 0:
                pairs.append((inner[:comma_pos].strip(), inner[comma_pos + 1 :].strip()))
                continue

        raise ValueError(f"Malformed Wolfram rule entry: {entry[:120]!r}")

    return pairs


def check_exported_rule_closure(
    myintegrals_path: str | Path,
    rule_file_path: str | Path,
    masters_file_path: str | Path | None = None,
    *,
    allowed_masters: Sequence[KiraIntegral | str] | None = None,
) -> dict[str, Any]:
    """Verify in pure Python whether every target in ``myintegrals`` reduced onto the master basis."""
    my_path = Path(myintegrals_path)
    targets = parse_kira_integrals(my_path)
    active_targets = [t for t in targets if t.sector_id > 0]
    prop_counts = {t.topology: t.propagator_count for t in targets}

    r_path = Path(rule_file_path)
    declared_masters: dict[tuple[str, tuple[int, ...]], KiraIntegral] | None = None
    if masters_file_path is not None:
        m_path = Path(masters_file_path)
        if not m_path.is_file():
            raise FileNotFoundError(f"Kira masters file does not exist: {m_path}")
        m_parsed = parse_kira_integrals(m_path)
        declared_masters = {(m.topology, m.indices): m for m in m_parsed}
        for m in m_parsed:
            if m.topology in prop_counts and prop_counts[m.topology] != m.propagator_count:
                raise ValueError(
                    f"Inconsistent propagator count in masters file for {m.topology}: "
                    f"expected {prop_counts[m.topology]}, got {m.propagator_count}"
                )
            prop_counts.setdefault(m.topology, m.propagator_count)
    elif allowed_masters is not None:
        m_parsed = [
            m if isinstance(m, KiraIntegral) else _parse_single_integral_token(str(m))
            for m in allowed_masters
        ]
        declared_masters = {(m.topology, m.indices): m for m in m_parsed}
        for m in m_parsed:
            if m.topology in prop_counts and prop_counts[m.topology] != m.propagator_count:
                raise ValueError(
                    f"Inconsistent propagator count in allowed_masters for {m.topology}: "
                    f"expected {prop_counts[m.topology]}, got {m.propagator_count}"
                )
            prop_counts.setdefault(m.topology, m.propagator_count)
    else:
        # Auto-discover <fam_dir>/results/<topo>/masters if adjacent to rule_file_path or myintegrals_path
        auto_candidates: list[Path] = [r_path.parent / "masters"]
        if len(prop_counts) == 1:
            only_topo = next(iter(prop_counts))
            auto_candidates.append(my_path.parent / "results" / only_topo / "masters")
        for cand_m in auto_candidates:
            if cand_m.is_file():
                m_parsed = parse_kira_integrals(cand_m)
                declared_masters = {(m.topology, m.indices): m for m in m_parsed}
                for m in m_parsed:
                    prop_counts.setdefault(m.topology, m.propagator_count)
                break

    if not r_path.is_file() or r_path.stat().st_size == 0:
        unclosed_by_sec: dict[int, list[str]] = {}
        for t in active_targets:
            unclosed_by_sec.setdefault(t.sector_id, []).append(t.format_kira())
        return {
            "closed": len(active_targets) == 0,
            "rule_file_exists": False,
            "target_count": len(targets),
            "active_target_count": len(active_targets),
            "rule_count": 0,
            "declared_master_count": len(declared_masters) if declared_masters is not None else None,
            "active_masters": [],
            "unclosed_targets": [t.format_kira() for t in active_targets],
            "unclosed_sector_ids": sorted(unclosed_by_sec),
            "unclosed_by_sector": {str(k): v for k, v in sorted(unclosed_by_sec.items())},
            "missing_from_rules": [t.format_kira() for t in active_targets],
            "unreduced_rhs_integrals": [],
        }

    rule_bytes = r_path.read_bytes()
    raw_pairs = _split_wolfram_rules(rule_bytes.decode("utf-8"))
    lhs_rhs_map: dict[tuple[str, tuple[int, ...]], list[KiraIntegral]] = {}
    lhs_integrals: dict[tuple[str, tuple[int, ...]], KiraIntegral] = {}
    identity_keys: set[tuple[str, tuple[int, ...]]] = set()
    invalid_lhs_keys: set[tuple[str, tuple[int, ...]]] = set()
    seen_lhs_keys: set[tuple[str, tuple[int, ...]]] = set()
    corrupted_rule_count = 0

    for lhs_str, rhs_str in raw_pairs:
        lhs_int = _parse_single_integral_token(lhs_str)
        lhs_key = (lhs_int.topology, lhs_int.indices)
        lhs_integrals[lhs_key] = lhs_int

        if lhs_int.propagator_count != prop_counts.get(lhs_int.topology):
            invalid_lhs_keys.add(lhs_key)
            corrupted_rule_count += 1
            lhs_rhs_map.setdefault(lhs_key, [])
            continue

        # Duplicate LHS rule check
        if lhs_key in seen_lhs_keys:
            invalid_lhs_keys.add(lhs_key)
            corrupted_rule_count += 1
            continue
        seen_lhs_keys.add(lhs_key)

        try:
            rhs_ints = _validated_rule_integrals(rhs_str, prop_counts)
        except ValueError:
            invalid_lhs_keys.add(lhs_key)
            corrupted_rule_count += 1
            lhs_rhs_map[lhs_key] = []
            continue

        lhs_rhs_map[lhs_key] = rhs_ints
        # Reject self-tautologies T -> T and any self-referential rule T -> ... T ...
        if any((r_int.topology, r_int.indices) == lhs_key for r_int in rhs_ints):
            identity_keys.add(lhs_key)
            invalid_lhs_keys.add(lhs_key)

    valid_reduction_lhs = set(lhs_rhs_map) - invalid_lhs_keys
    all_rhs_integrals: dict[tuple[str, tuple[int, ...]], KiraIntegral] = {}
    for key in valid_reduction_lhs:
        for r_int in lhs_rhs_map[key]:
            all_rhs_integrals[(r_int.topology, r_int.indices)] = r_int

    # Never admit undeclared/invented RHS leaves, self-tautologies, or invalid LHS integrals into terminal_master_keys
    if declared_masters is not None:
        terminal_master_keys = set(declared_masters) - set(lhs_rhs_map)
    else:
        terminal_master_keys = set()

    # Memoized DAG leaf resolver (O(N + E) instead of exponential O(2^N))
    leaf_memo: dict[tuple[str, tuple[int, ...]], frozenset[tuple[str, tuple[int, ...]]]] = {}
    cycle_keys: set[tuple[str, tuple[int, ...]]] = set()

    def _resolve_leaf_integrals(
        key: tuple[str, tuple[int, ...]],
        visiting: frozenset[tuple[str, tuple[int, ...]]] = frozenset(),
    ) -> frozenset[tuple[str, tuple[int, ...]]]:
        cached = leaf_memo.get(key)
        if cached is not None:
            return cached
        if key in visiting:
            cycle_keys.add(key)
            return frozenset({key})
        if key in valid_reduction_lhs:
            leaves: set[tuple[str, tuple[int, ...]]] = set()
            next_visiting = visiting | {key}
            hit_cycle = False
            for child in lhs_rhs_map[key]:
                c_key = (child.topology, child.indices)
                c_leaves = _resolve_leaf_integrals(c_key, next_visiting)
                if c_key in visiting or (c_leaves & next_visiting):
                    hit_cycle = True
                leaves.update(c_leaves)
            res = frozenset(leaves)
            if not hit_cycle:
                leaf_memo[key] = res
            else:
                cycle_keys.add(key)
            return res
        res_leaf = frozenset({key})
        leaf_memo[key] = res_leaf
        return res_leaf

    unclosed_targets: list[KiraIntegral] = []
    missing_targets: list[KiraIntegral] = []
    unresolved_rhs_map: dict[tuple[str, tuple[int, ...]], KiraIntegral] = {}
    active_master_map: dict[tuple[str, tuple[int, ...]], KiraIntegral] = {}

    all_known_objs: dict[tuple[str, tuple[int, ...]], KiraIntegral] = {}
    all_known_objs.update(all_rhs_integrals)
    all_known_objs.update(lhs_integrals)
    if declared_masters:
        all_known_objs.update(declared_masters)
    for t in targets:
        all_known_objs.setdefault((t.topology, t.indices), t)

    for target in active_targets:
        t_key = (target.topology, target.indices)
        if t_key in invalid_lhs_keys:
            unclosed_targets.append(target)
            unresolved_rhs_map[t_key] = target
            continue

        covered = (t_key in valid_reduction_lhs) or (t_key in terminal_master_keys)
        if not covered:
            missing_targets.append(target)
            unclosed_targets.append(target)
            continue

        leaves = _resolve_leaf_integrals(t_key)
        bad_leaves = [lk for lk in leaves if lk not in terminal_master_keys or lk in cycle_keys]
        if bad_leaves or t_key in cycle_keys:
            unclosed_targets.append(target)
            for lk in bad_leaves:
                unresolved_rhs_map[lk] = all_known_objs[lk]
        else:
            for lk in leaves:
                active_master_map[lk] = all_known_objs[lk]

    unclosed_by_sec: dict[int, list[str]] = {}
    for t in unclosed_targets:
        unclosed_by_sec.setdefault(t.sector_id, []).append(t.format_kira())

    sorted_masters = sorted(active_master_map.values(), key=lambda m: (m.topology, m.sector_id, m.indices))
    sorted_bad_rhs = sorted(unresolved_rhs_map.values(), key=lambda m: (m.topology, m.sector_id, m.indices))

    return {
        "closed": len(unclosed_targets) == 0 and corrupted_rule_count == 0,
        "rule_file_exists": True,
        "rules_sha256": hashlib.sha256(rule_bytes).hexdigest(),
        "target_count": len(targets),
        "active_target_count": len(active_targets),
        "rule_count": len(raw_pairs),
        "declared_master_count": len(declared_masters) if declared_masters is not None else None,
        "active_masters": [m.format_kira() for m in sorted_masters],
        "unclosed_targets": [t.format_kira() for t in unclosed_targets],
        "unclosed_sector_ids": sorted(unclosed_by_sec),
        "unclosed_by_sector": {str(k): v for k, v in sorted(unclosed_by_sec.items())},
        "missing_from_rules": [t.format_kira() for t in missing_targets],
        "unreduced_rhs_integrals": [m.format_kira() for m in sorted_bad_rhs],
    }


def _load_current_blocks_from_family_dir(
    fdir: Path,
    topo_name: str,
    p_count: int,
    target_counts_by_sec: Mapping[int, int],
) -> list[SectorBlock]:
    jobs_doc = yaml.safe_load((fdir / "jobs.yaml").read_text(encoding="utf-8")) or {}
    blocks: list[SectorBlock] = []
    for job in jobs_doc.get("jobs") or []:
        if not (isinstance(job, Mapping) and isinstance(job.get("reduce_sectors"), Mapping)):
            continue
        for entry in job["reduce_sectors"].get("reduce") or []:
            if not isinstance(entry, Mapping):
                continue
            r_val = int(entry["r"])
            s_val = int(entry["s"])
            d_raw = entry.get("d", entry.get("dots"))
            d_val = int(d_raw) if is_strict_int(d_raw) else None
            for sec_spec in entry.get("sectors") or []:
                sec_id = parse_sector_spec(sec_spec)
                if sec_id > 0:
                    t_sec = sec_id.bit_count()
                    blocks.append(
                        SectorBlock(
                            topology=topo_name,
                            sector_id=sec_id,
                            propagator_count=p_count,
                            t=t_sec,
                            r=r_val,
                            s=s_val,
                            dots=d_val,
                            target_count=target_counts_by_sec.get(sec_id, 0),
                        )
                    )
    retained, _ = prune_dominated_sector_blocks(blocks)
    return retained


def _normalize_probe_outcome(
    raw_outcome: dict[str, Any] | None,
    *,
    fdir: Path,
    topo_name: str,
    target_filename: str,
    targets_by_sector: Mapping[int, list[KiraIntegral]],
) -> tuple[bool, list[KiraIntegral], set[int], dict[str, Any]]:
    myintegrals_path = fdir / target_filename
    rule_path = fdir / "results" / topo_name / "kira_myintegrals.m"
    masters_path = fdir / "results" / topo_name / "masters"

    if raw_outcome is None:
        closure = check_exported_rule_closure(
            myintegrals_path,
            rule_path,
            masters_path if masters_path.is_file() else None,
        )
        unclosed_ints = parse_kira_integrals(closure["unclosed_targets"])
        return bool(closure["closed"]), unclosed_ints, set(closure["unclosed_sector_ids"]), closure

    rc = raw_outcome.get("returncode")
    rc_ok = rc is None or (is_strict_int(rc) and int(rc) == 0)
    closed = bool(raw_outcome.get("closed", False)) and rc_ok
    if closed:
        return True, [], set(), dict(raw_outcome)

    unclosed_ints: list[KiraIntegral] = []
    raw_targets = raw_outcome.get("unclosed_targets") or raw_outcome.get("unclosed_integrals") or []
    if raw_targets:
        unclosed_ints = parse_kira_integrals(raw_targets)

    raw_secs = raw_outcome.get("unclosed_sector_ids") or raw_outcome.get("unclosed_sectors") or []
    unclosed_secs: set[int] = {parse_sector_spec(s) for s in raw_secs if parse_sector_spec(s) > 0}
    for it in unclosed_ints:
        if it.sector_id > 0:
            unclosed_secs.add(it.sector_id)

    if not rc_ok and not unclosed_secs:
        unclosed_secs = set(targets_by_sector.keys())

    if not unclosed_ints and unclosed_secs:
        for sec in sorted(unclosed_secs):
            unclosed_ints.extend(targets_by_sector.get(sec, []))

    return False, unclosed_ints, unclosed_secs, dict(raw_outcome)


def _run_kira_cli_probe(
    fdir: Path,
    *,
    kira_bin: str | Path,
    parallel: int,
    topo_name: str,
    target_filename: str,
    blocks: Sequence[SectorBlock],
    all_targets: Sequence[KiraIntegral],
    env: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    rule_path = fdir / "results" / topo_name / "kira_myintegrals.m"
    masters_path = fdir / "results" / topo_name / "masters"

    kira_p = Path(kira_bin)
    probe_env = dict(os.environ) if env is None else dict(env)
    probe_env.setdefault("OMP_NUM_THREADS", "1")
    try:
        kira_res = kira_p.resolve()
        cand_libs = [
            kira_res.parents[1] / "lib",
            kira_res.parents[1] / "lib/x86_64-linux-gnu",
        ]
        existing_libs = [str(p) for p in cand_libs if p.is_dir()]
        if existing_libs:
            cur_ld = probe_env.get("LD_LIBRARY_PATH", "")
            parts = existing_libs + ([cur_ld] if cur_ld else [])
            probe_env["LD_LIBRARY_PATH"] = ":".join(dict.fromkeys(parts))
        if not probe_env.get("FERMATPATH"):
            cand_fermat = kira_res.parents[2] / "fermat/fer64"
            if cand_fermat.is_file():
                probe_env["FERMATPATH"] = str(cand_fermat)
    except (OSError, IndexError):
        pass

    pre_rule_sig = (
        (rule_path.stat().st_mtime_ns, rule_path.stat().st_size)
        if rule_path.is_file()
        else None
    )

    t0 = time.monotonic()
    proc = subprocess.run(
        [str(kira_bin), f"--parallel={max(1, int(parallel))}", "jobs_probe.yaml"],
        cwd=str(fdir),
        env=probe_env,
        capture_output=True,
        text=True,
        check=False,
    )
    probe_wall = round(time.monotonic() - t0, 4)
    log_text = (proc.stdout or "") + "\n" + (proc.stderr or "")
    _atomic_write_text(fdir / "kira_probe.log", log_text)

    active_targets = [t for t in all_targets if t.sector_id > 0]

    # Check returncode == 0 BEFORE inspecting any output files (never trust stale kira_myintegrals.m!)
    if proc.returncode != 0:
        return {
            "closed": False,
            "returncode": proc.returncode,
            "probe_wall_seconds": probe_wall,
            "unclosed_targets": [u.format_kira() for u in active_targets],
            "unclosed_sector_ids": sorted({u.sector_id for u in active_targets}),
        }

    post_rule_sig = (
        (rule_path.stat().st_mtime_ns, rule_path.stat().st_size)
        if rule_path.is_file()
        else None
    )
    if post_rule_sig is not None and post_rule_sig[1] > 0 and post_rule_sig != pre_rule_sig:
        closure = check_exported_rule_closure(
            fdir / target_filename,
            rule_path,
            masters_path if masters_path.is_file() else None,
        )
        closure["returncode"] = proc.returncode
        closure["probe_wall_seconds"] = probe_wall
        return closure

    # Numeric initiate probe (jobs_probe.yaml runs run_initiate without kira2math):
    # require results/<topo>/masters when active targets exist, and verify bridge headroom
    # whenever a non-corner target (dots > 0 or s > 0) remains unreduced in masters.
    if active_targets and not masters_path.is_file():
        return {
            "closed": False,
            "returncode": proc.returncode,
            "probe_wall_seconds": probe_wall,
            "declared_master_count": None,
            "unclosed_targets": [u.format_kira() for u in active_targets],
            "unclosed_sector_ids": sorted({u.sector_id for u in active_targets}),
        }

    init_masters = parse_kira_integrals(masters_path) if masters_path.is_file() else []
    init_master_keys = {(m.topology, m.indices) for m in init_masters}

    unclosed: list[KiraIntegral] = []
    seen_unclosed: set[tuple[str, tuple[int, ...]]] = set()
    for t in active_targets:
        t_key = (t.topology, t.indices)
        covered = any(
            (t.sector_id & b.sector_id) == t.sector_id
            and t.r <= (min(b.r, t.t + b.dots) if b.dots is not None else b.r)
            and t.s <= b.s
            for b in blocks
        )
        if not covered:
            seen_unclosed.add(t_key)
            unclosed.append(t)
            continue
        if t_key in init_master_keys and (t.dots > 0 or t.s > 0):
            has_bridge_headroom = any(
                (t.sector_id & b.sector_id) == t.sector_id
                and (min(b.r, t.t + b.dots) if b.dots is not None else b.r) >= t.r + 1
                and b.s >= t.s + (1 if t.s > 0 else 0)
                for b in blocks
            )
            if not has_bridge_headroom:
                seen_unclosed.add(t_key)
                unclosed.append(t)

    if re.search(r"(?i)(not\s+reduced|unreduced\s+integral|mandatory.*not\s+found)", log_text):
        mentioned = _extract_integrals_from_wolfram_expr(log_text, {topo_name: all_targets[0].propagator_count}) if all_targets else []
        if mentioned:
            for m in mentioned:
                if (m.topology, m.indices) not in seen_unclosed:
                    seen_unclosed.add((m.topology, m.indices))
                    unclosed.append(m)
        elif not unclosed:
            unclosed = list(active_targets)

    return {
        "closed": len(unclosed) == 0 and proc.returncode == 0,
        "returncode": proc.returncode,
        "probe_wall_seconds": probe_wall,
        "declared_master_count": len(init_masters) if masters_path.is_file() else None,
        "active_masters": [m.format_kira() for m in init_masters],
        "unclosed_targets": [u.format_kira() for u in unclosed],
        "unclosed_sector_ids": sorted({u.sector_id for u in unclosed}),
    }


def _bootstrap_closure_manifest_preserving_live_state(fdir: Path) -> dict[str, Any]:
    """Bootstrap ``jobs_probe.yaml`` and ``kira_minimizer_manifest.json`` without wiping live
    ``numeric_point`` kinematics, ``preferred_masters``, or ``run_firefly`` settings!"""
    kin_path = fdir / "config/kinematics.yaml"
    fam_path = fdir / "config/integralfamilies.yaml"
    jobs_path = fdir / "jobs.yaml"
    export_path = fdir / "export.yaml"

    for required in (jobs_path, fam_path, kin_path):
        if not required.is_file():
            raise FileNotFoundError(f"Required Kira file missing: {required}")

    live_kin_doc = yaml.safe_load(kin_path.read_text(encoding="utf-8")) or {}
    live_jobs_doc = yaml.safe_load(jobs_path.read_text(encoding="utf-8")) or {}
    live_kin_sec = dict(live_kin_doc.get("kinematics") or {})
    live_is_numeric = bool(live_kin_sec.get("symbol_to_replace_by_one"))

    live_rs: dict[str, Any] = {}
    for job in live_jobs_doc.get("jobs") or []:
        if isinstance(job, Mapping) and isinstance(job.get("reduce_sectors"), Mapping):
            live_rs = dict(job["reduce_sectors"])
            break

    live_pref_val = live_rs.get("preferred_masters")
    live_use_pref = bool(live_pref_val)
    live_pref_filename = str(live_pref_val).strip() if live_use_pref else "preferred_masters"
    live_firefly = bool(live_rs.get("run_firefly", False))
    live_cond = bool(live_rs["conditional"]) if "conditional" in live_rs else True
    live_ord = _extract_orig_integral_ordering(live_jobs_doc)
    live_has_dot_cap = any(
        isinstance(e, Mapping) and ("d" in e or "dots" in e)
        for e in (live_rs.get("reduce") or [])
    )

    # Only delegate to symbolic optimize_kira_family_dir when none of numeric_point / preferred / firefly / ordering / dot_cap is active
    if not live_is_numeric and not live_use_pref and not live_firefly and live_ord is None and not live_has_dot_cap:
        return optimize_kira_family_dir(fdir)

    _backup_once(jobs_path)
    _backup_once(fam_path)
    _backup_once(kin_path)
    if export_path.is_file():
        _backup_once(export_path)

    live_fam_doc = yaml.safe_load(fam_path.read_text(encoding="utf-8")) or {}
    fam_entries = list(live_fam_doc.get("integralfamilies") or [])
    if not fam_entries:
        raise ValueError(f"No integralfamilies entries in {fam_path}")
    primary_fam = dict(fam_entries[0])
    topo_name = _CONTEXT_PREFIX_RE.sub("", str(primary_fam["name"]).strip())
    p_count = len(primary_fam.get("propagators") or [])
    if p_count < 1:
        raise ValueError(f"Topology {topo_name} has zero propagators in {fam_path}")
    orig_top_sectors = list(primary_fam.get("top_level_sectors") or [])

    target_filename = _detect_target_list_filename(fdir, live_jobs_doc)
    myintegrals_path = fdir / target_filename
    if not myintegrals_path.is_file():
        raise FileNotFoundError(f"Target integral list missing: {myintegrals_path}")
    _backup_once(myintegrals_path)

    base_integrals = parse_kira_integrals(myintegrals_path)
    envelope = compute_minimal_sector_envelope(
        base_integrals,
        topology=topo_name,
        propagator_count=p_count,
        existing_top_sectors=orig_top_sectors,
    )

    target_counts = {b.sector_id: b.target_count for b in envelope.active_sector_blocks}
    existing_blocks = _load_current_blocks_from_family_dir(fdir, topo_name, p_count, target_counts)
    blocks_to_use = existing_blocks if existing_blocks else list(envelope.retained_blocks)
    top_sectors = _bitwise_maximal_sectors(b.sector_id for b in blocks_to_use) or envelope.top_level_sectors

    live_fam_doc["integralfamilies"][0]["top_level_sectors"] = list(top_sectors)
    _atomic_write_text(fam_path, _dump_kira_yaml(_format_integralfamilies_yaml_struct(live_fam_doc)))

    eff_ord = live_ord if live_ord is not None else (5 if live_use_pref else None)
    jobs_doc = _build_kira_jobs_doc(
        topology=topo_name,
        target_filename=target_filename,
        blocks=blocks_to_use,
        use_preferred_masters=live_use_pref,
        enable_firefly=live_firefly,
        conditional_resume=live_cond,
        probe_only=False,
        integral_ordering=eff_ord,
        preferred_masters_filename=live_pref_filename,
    )
    jobs_probe_doc = _build_kira_jobs_doc(
        topology=topo_name,
        target_filename=target_filename,
        blocks=blocks_to_use,
        use_preferred_masters=live_use_pref,
        enable_firefly=live_firefly,
        conditional_resume=live_cond,
        probe_only=True,
        integral_ordering=eff_ord,
        preferred_masters_filename=live_pref_filename,
    )
    jobs_probe_path = fdir / "jobs_probe.yaml"
    _atomic_write_text(jobs_path, _dump_kira_yaml(jobs_doc))
    _atomic_write_text(jobs_probe_path, _dump_kira_yaml(jobs_probe_doc))
    if not export_path.is_file():
        export_doc = _build_kira_export_doc(
            topology=topo_name,
            target_filename=target_filename,
            reconstruct_mass=live_is_numeric,
        )
        _atomic_write_text(export_path, _dump_kira_yaml(export_doc))

    manifest: dict[str, Any] = {
        "schema_version": 1,
        "family_dir": str(fdir),
        "topology": topo_name,
        "propagator_count": p_count,
        "target_filename": target_filename,
        "extra_targets_added": [],
        "options": {
            "kinematics_mode": "numeric_point" if live_is_numeric else "symbolic",
            "use_preferred_masters": live_use_pref,
            "preferred_masters_filename": live_pref_filename if live_use_pref else None,
            "integral_ordering": eff_ord,
            "enable_firefly": live_firefly,
            "conditional_resume": live_cond,
        },
        "envelope": envelope.to_dict(),
        "files": {
            "jobs_yaml": str(jobs_path),
            "jobs_probe_yaml": str(jobs_probe_path),
            "export_yaml": str(export_path),
            "integralfamilies_yaml": str(fam_path),
            "kinematics_yaml": str(kin_path),
            "myintegrals": str(myintegrals_path),
        },
    }
    atomic_json(fdir / MANIFEST_FILENAME, manifest)
    return manifest


def run_minimal_closure_loop(
    family_dir: str | Path,
    *,
    probe_fn: Callable[[Path, list[SectorBlock]], dict[str, Any] | None] | None = None,
    kira_bin: str | Path | None = None,
    parallel: int = 1,
    max_escalations: int = 3,
    env: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Verify target reduction closure and escalate only unclosed sectors up to ``max_escalations``."""
    if not is_strict_int(max_escalations) or max_escalations < 0:
        raise ValueError(f"max_escalations must be >= 0, got {max_escalations!r}")
    if probe_fn is None and kira_bin is None:
        raise ValueError("Provide either probe_fn or kira_bin to run_minimal_closure_loop")

    fdir = _ensure_writable_path(family_dir)
    manifest_path = fdir / MANIFEST_FILENAME
    if not manifest_path.is_file() or not (fdir / "jobs_probe.yaml").is_file():
        manifest = _bootstrap_closure_manifest_preserving_live_state(fdir)
    else:
        manifest = read_json(manifest_path)

    topo_name = str(manifest["topology"])
    p_count = int(manifest["propagator_count"])
    target_filename = str(manifest.get("target_filename", "myintegrals"))
    opts = dict(manifest.get("options") or {})
    use_preferred = bool(opts.get("use_preferred_masters", False))
    pref_filename = str(opts.get("preferred_masters_filename") or "preferred_masters")
    enable_firefly = bool(opts.get("enable_firefly", False))
    conditional_resume = bool(opts.get("conditional_resume", True))

    all_targets = parse_kira_integrals(fdir / target_filename)
    targets_by_sector: dict[int, list[KiraIntegral]] = {}
    for t in all_targets:
        if t.sector_id > 0:
            targets_by_sector.setdefault(t.sector_id, []).append(t)
    target_counts_by_sec = {sec: len(lst) for sec, lst in targets_by_sector.items()}

    blocks = _load_current_blocks_from_family_dir(fdir, topo_name, p_count, target_counts_by_sec)
    escalation_counts: dict[int, int] = {}
    history: list[dict[str, Any]] = []

    for step in range(max_escalations + 1):
        if probe_fn is not None:
            raw_probe = probe_fn(fdir, list(blocks))
        else:
            assert kira_bin is not None
            raw_probe = _run_kira_cli_probe(
                fdir,
                kira_bin=kira_bin,
                parallel=parallel,
                topo_name=topo_name,
                target_filename=target_filename,
                blocks=blocks,
                all_targets=all_targets,
                env=env,
            )

        closed, unclosed_ints, unclosed_secs, detail = _normalize_probe_outcome(
            raw_probe,
            fdir=fdir,
            topo_name=topo_name,
            target_filename=target_filename,
            targets_by_sector=targets_by_sector,
        )
        history.append({
            "step": step,
            "closed": closed,
            "blocks": [b.to_dict() for b in blocks],
            "seed_estimate": estimate_kira_seed_count(p_count, blocks),
            "unclosed_sector_ids": sorted(unclosed_secs),
            "unclosed_targets": [u.format_kira() for u in unclosed_ints],
            "probe_detail": detail,
        })

        if closed:
            manifest["closure_loop"] = {
                "closed": True,
                "escalations_used": step,
                "final_blocks": [b.to_dict() for b in blocks],
                "final_seed_estimate": estimate_kira_seed_count(p_count, blocks),
                "history": history,
            }
            atomic_json(manifest_path, manifest)
            return {
                "closed": True,
                "escalations_used": step,
                "topology": topo_name,
                "blocks": blocks,
                "blocks_dict": [b.to_dict() for b in blocks],
                "unclosed_targets": [],
                "unclosed_sector_ids": [],
                "history": history,
            }

        if step == max_escalations:
            break

        if not unclosed_secs:
            raise ValueError("Probe reported closed=False without identifying any unclosed sectors or targets")

        # Group unclosed integrals by sector to decide s-escalation per unclosed sector
        unclosed_by_sec_ints: dict[int, list[KiraIntegral]] = {}
        for u in unclosed_ints:
            if u.sector_id > 0:
                unclosed_by_sec_ints.setdefault(u.sector_id, []).append(u)

        updated_blocks = list(blocks)
        for sec_u in sorted(unclosed_secs):
            escalation_counts[sec_u] = escalation_counts.get(sec_u, 0) + 1
            esc_num = escalation_counts[sec_u]
            sec_unclosed = unclosed_by_sec_ints.get(sec_u) or targets_by_sector.get(sec_u, [])
            had_positive_s = any(t.s > 0 for t in sec_unclosed)

            t_u = sec_u.bit_count()
            own_blocks = [b for b in updated_blocks if b.sector_id == sec_u]
            covering_blocks = [b for b in updated_blocks if (sec_u & b.sector_id) == sec_u]
            had_dot_cap = any(b.dots is not None for b in (own_blocks or covering_blocks))

            if own_blocks:
                updated_blocks = [b for b in updated_blocks if b.sector_id != sec_u]
                for ob in own_blocks:
                    nr = ob.r + 1
                    ns = ob.s + (1 if (had_positive_s or esc_num >= 2) else 0)
                    nd = (nr - t_u) if ob.dots is not None else None
                    cand_blk = SectorBlock(
                        topology=topo_name,
                        sector_id=sec_u,
                        propagator_count=p_count,
                        t=t_u,
                        r=nr,
                        s=ns,
                        dots=nd,
                        target_count=target_counts_by_sec.get(sec_u, 0),
                    )
                    while any(_block_dominates(other, cand_blk) for other in updated_blocks):
                        nr += 1
                        nd = (nr - t_u) if ob.dots is not None else None
                        cand_blk = SectorBlock(
                            topology=topo_name,
                            sector_id=sec_u,
                            propagator_count=p_count,
                            t=t_u,
                            r=nr,
                            s=ns,
                            dots=nd,
                            target_count=target_counts_by_sec.get(sec_u, 0),
                        )
                    updated_blocks.append(cand_blk)
            else:
                req_r = max((t.r for t in sec_unclosed), default=t_u)
                req_s = max((t.s for t in sec_unclosed), default=0)
                dominators = [
                    b for b in covering_blocks
                    if (min(b.r, t_u + b.dots) if b.dots is not None else b.r) >= req_r and b.s >= req_s
                ]
                curr_r = max(
                    ((min(b.r, t_u + b.dots) if b.dots is not None else b.r) for b in dominators),
                    default=req_r,
                )
                curr_s = max((b.s for b in dominators), default=req_s)
                new_r = curr_r + 1
                new_s = curr_s + (1 if (had_positive_s or esc_num >= 2) else 0)
                new_d = (new_r - t_u) if had_dot_cap else None
                cand_blk = SectorBlock(
                    topology=topo_name,
                    sector_id=sec_u,
                    propagator_count=p_count,
                    t=t_u,
                    r=new_r,
                    s=new_s,
                    dots=new_d,
                    target_count=target_counts_by_sec.get(sec_u, 0),
                )
                while any(_block_dominates(other, cand_blk) for other in updated_blocks):
                    new_r += 1
                    new_d = (new_r - t_u) if had_dot_cap else None
                    cand_blk = SectorBlock(
                        topology=topo_name,
                        sector_id=sec_u,
                        propagator_count=p_count,
                        t=t_u,
                        r=new_r,
                        s=new_s,
                        dots=new_d,
                        target_count=target_counts_by_sec.get(sec_u, 0),
                    )
                updated_blocks.append(cand_blk)

        blocks, _ = prune_dominated_sector_blocks(updated_blocks)
        top_sectors = _bitwise_maximal_sectors(b.sector_id for b in blocks)

        # Rewrite integralfamilies.yaml top_level_sectors, jobs.yaml, jobs_probe.yaml
        fam_path = fdir / "config/integralfamilies.yaml"
        live_fam_doc = yaml.safe_load(fam_path.read_text(encoding="utf-8")) or {}
        if live_fam_doc.get("integralfamilies"):
            live_fam_doc["integralfamilies"][0]["top_level_sectors"] = list(top_sectors)
            _atomic_write_text(fam_path, _dump_kira_yaml(_format_integralfamilies_yaml_struct(live_fam_doc)))

        orig_ord = opts.get("integral_ordering")
        eff_ord = int(orig_ord) if is_strict_int(orig_ord) else (5 if use_preferred else None)
        jobs_doc = _build_kira_jobs_doc(
            topology=topo_name,
            target_filename=target_filename,
            blocks=blocks,
            use_preferred_masters=use_preferred,
            enable_firefly=enable_firefly,
            conditional_resume=conditional_resume,
            probe_only=False,
            integral_ordering=eff_ord,
            preferred_masters_filename=pref_filename,
        )
        jobs_probe_doc = _build_kira_jobs_doc(
            topology=topo_name,
            target_filename=target_filename,
            blocks=blocks,
            use_preferred_masters=use_preferred,
            enable_firefly=enable_firefly,
            conditional_resume=conditional_resume,
            probe_only=True,
            integral_ordering=eff_ord,
            preferred_masters_filename=pref_filename,
        )
        _atomic_write_text(fdir / "jobs.yaml", _dump_kira_yaml(jobs_doc))
        _atomic_write_text(fdir / "jobs_probe.yaml", _dump_kira_yaml(jobs_probe_doc))

    last = history[-1]
    manifest["closure_loop"] = {
        "closed": False,
        "escalations_used": max_escalations,
        "final_blocks": [b.to_dict() for b in blocks],
        "final_seed_estimate": estimate_kira_seed_count(p_count, blocks),
        "unclosed_sector_ids": last["unclosed_sector_ids"],
        "unclosed_targets": last["unclosed_targets"],
        "history": history,
    }
    atomic_json(manifest_path, manifest)
    return {
        "closed": False,
        "escalations_used": max_escalations,
        "topology": topo_name,
        "blocks": blocks,
        "blocks_dict": [b.to_dict() for b in blocks],
        "unclosed_targets": last["unclosed_targets"],
        "unclosed_sector_ids": last["unclosed_sector_ids"],
        "history": history,
    }
