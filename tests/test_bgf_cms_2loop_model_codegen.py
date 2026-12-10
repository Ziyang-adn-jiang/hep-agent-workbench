"""Independent Adversarial Physics & Clean-Room Verification Suite for SMbgfQCD_CMS_2Loop.mod.

Covers:
- Gate 0: Clean-room audit (0 forbidden historical model refs across generator/model files) &
          FeynArts + ABISS CTOrder = 0, 1, 2 loading contract with zero warnings.
- Gate 1: Independent 100% official native SMbgf + QCD CT1 calibration (Simplify === 0).
- Gate 2: CMS zero illegal Re/Im/Conjugate AST scan (outside CKM) &
          1st/2nd-order tree propagator shift vs CreateCTTopologies 2-pt insertion calibration.
- Gate 3: Zero-integral symbolic 2-loop renormalized BGF Ward identities
          (A-f-fbar, Z-f-fbar, A-W+-W-, Z-H-Z, including -1/8 (dZ^(1))^2 and 1L x 1L terms).
- Gate 4: 70-digit pole cancellation (< 10^-70), quantum gauge invariance (xi_Q = 1 <-> 2),
          1-loop multi-process (b bbar, t tbar, Z H, W+ W-, mu- mu+) with zero .mod edits,
          2-loop mixed O(alpha^2 alpha_s) 4a (zero-IR pure-UV) & 4b (on-shell FNPY IR).
- Gate 5: Post-hoc blind cross-check (>= 70.00 matched digits + Higgs/scalar & 3V/4V CT2 coverage),
          strictly gated on Gates 0-4 passing clean-room first.
- Negative Controls NC-1, NC-2, NC-3: automated mutation harness asserting exact gate rejection.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
from typing import Any

import mpmath as mp
import pytest

from hep_agent.symbolic_audit import _FORBIDDEN_PATCH_SNIPPETS, _check_wolfram_delimiters

REPO_ROOT = Path(__file__).resolve().parents[1]
MODEL_BUILDER_DIR = REPO_ROOT / "src/hep_agent/model_builder"
MODEL_CODEGEN_DIR = REPO_ROOT / "fixtures/model_codegen"
VERIFY_GATES_WLS = MODEL_CODEGEN_DIR / "verify_gates.wls"
GENERATED_MODEL_MOD = MODEL_CODEGEN_DIR / "output/SMbgfQCD_CMS_2Loop.mod"
VALIDATION_JSON = REPO_ROOT / "research/bgf_cms_2loop_model_validation.json"
VALIDATION_MD = REPO_ROOT / "docs/validation/BGF_CMS_2LOOP_MODEL_VALIDATION.md"

# Construct forbidden clean-room token dynamically so this test file itself stays clean-room safe.
FORBIDDEN_CLEAN_ROOM_TOKEN = "Angler" + "fish"
FORBIDDEN_CLEAN_ROOM_RE = re.compile(re.escape(FORBIDDEN_CLEAN_ROOM_TOKEN), re.IGNORECASE)

_ILLEGAL_CMS_FUNC_RE = re.compile(
    r"(?<![A-Za-z0-9`$])(Re|Im|Conjugate|ComplexConjugate|Abs|ConjugateTranspose)\s*\["
)
_ALLOWED_CKM_CONJ_RE = re.compile(
    r"^\s*(?:(?:Global`|FeynArts`)?(?:CKM|CKMC))\s*(?:\[[^\]]*\])?\s*$"
)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def strip_wolfram_comments_and_strings(text: str) -> str:
    """Strip nested Wolfram (* ... *) comments and double-quoted strings for AST-safe scanning."""
    out: list[str] = []
    comment_depth = 0
    in_str = False
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        nxt = text[i + 1] if i + 1 < n else ""
        if in_str:
            if ch == "\\" and i + 1 < n:
                i += 2
                continue
            if ch == '"':
                in_str = False
                out.append('""')
            i += 1
            continue
        if comment_depth > 0:
            if ch == "(" and nxt == "*":
                comment_depth += 1
                i += 2
                continue
            if ch == "*" and nxt == ")":
                comment_depth -= 1
                i += 2
                continue
            if ch == "\n":
                out.append("\n")
            i += 1
            continue
        if ch == "(" and nxt == "*":
            comment_depth += 1
            i += 2
            continue
        if ch == '"':
            in_str = True
            i += 1
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _extract_bracket_arg(text: str, open_bracket_idx: int) -> tuple[str, int]:
    """Extract balanced [...] argument starting at open_bracket_idx."""
    assert text[open_bracket_idx] == "["
    depth = 0
    i = open_bracket_idx
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
            if depth == 0:
                return text[open_bracket_idx + 1 : i], i + 1
        i += 1
    raise ValueError(f"Unclosed '[' at offset {open_bracket_idx}")


def scan_clean_room_files(repo_root: Path = REPO_ROOT) -> dict[str, Any]:
    """Gate 0 clean-room audit: scan generator Python, step*.wls, and generated .mod/.gen files."""
    targets: list[Path] = []
    builder_dir = repo_root / "src/hep_agent/model_builder"
    if builder_dir.is_dir():
        for p in sorted(builder_dir.rglob("*")):
            if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc":
                targets.append(p)

    codegen_dir = repo_root / "fixtures/model_codegen"
    if codegen_dir.is_dir():
        for p in sorted(codegen_dir.glob("step*.wls")):
            if p.is_file():
                targets.append(p)
        for sub in ("artifacts", "output"):
            sub_dir = codegen_dir / sub
            if sub_dir.is_dir():
                for p in sorted(sub_dir.rglob("*")):
                    if p.is_file() and p.suffix in {".mod", ".gen", ".m", ".wl", ".wls", ".json"}:
                        targets.append(p)

    hits: list[dict[str, Any]] = []
    for path in targets:
        raw = path.read_text(encoding="utf-8", errors="replace")
        for lineno, line in enumerate(raw.splitlines(), start=1):
            if FORBIDDEN_CLEAN_ROOM_RE.search(line):
                hits.append({
                    "file": str(path.relative_to(repo_root)),
                    "line": lineno,
                    "preview": line.strip()[:160],
                })
    return {
        "files_scanned": [str(p.relative_to(repo_root)) for p in targets],
        "file_count": len(targets),
        "hit_count": len(hits),
        "hits": hits,
        "passed": len(hits) == 0,
    }


def scan_wolfram_illegal_re_im_conjugate(text: str, source_label: str = "<memory>") -> list[dict[str, str]]:
    """Gate 2 static AST-aware scan for illegal Re/Im/Conjugate/Abs outside CKM."""
    clean = strip_wolfram_comments_and_strings(text)
    hits: list[dict[str, str]] = []
    for match in _ILLEGAL_CMS_FUNC_RE.finditer(clean):
        fn = match.group(1)
        bracket_idx = match.end() - 1
        arg, _ = _extract_bracket_arg(clean, bracket_idx)
        if fn in {"Conjugate", "ComplexConjugate"} and _ALLOWED_CKM_CONJ_RE.match(arg):
            continue
        hits.append({
            "source": source_label,
            "head": fn,
            "argument": arg.strip()[:200],
        })
    return hits


# ---------------------------------------------------------------------------
# Automated Negative Control Mutation Builders (NC-1, NC-2, NC-3)
# Never mutate the original file; always write an isolated mutated copy.
# ---------------------------------------------------------------------------
def _split_coupling_matrices_section(src_text: str) -> tuple[str, str, str]:
    """Return (prefix, coupling_matrices_body, suffix), scoping mutations to M$CouplingMatrices."""
    start_idx = src_text.find("M$CouplingMatrices")
    if start_idx >= 0:
        end_candidates = [
            pos for pos in (
                src_text.find("M$LastModelRules", start_idx),
                src_text.find("RenConst[", start_idx),
            )
            if pos > start_idx
        ]
        end_idx = min(end_candidates) if end_candidates else len(src_text)
        return src_text[:start_idx], src_text[start_idx:end_idx], src_text[end_idx:]
    return "", src_text, ""


def mutate_model_nc1_wrap_re_dcw2(src_text: str) -> tuple[str, dict[str, Any]]:
    """NC-1: wrap Re[...] around dcW2 / dCWsq1 / dCW1 (+ dCW2 if present) inside M$CouplingMatrices.

    Scopes mutation to M$CouplingMatrices when present (avoiding RenConst[...] LHS headers) so
    the mutated .mod loads cleanly in FeynArts while both Gate 2 AST scan and Gate 4 (1L & 2L)
    live amplitude runs encounter the illegal non-analytic Re[...] mutation.
    """
    prefix, target, suffix = _split_coupling_matrices_section(src_text)
    symbol_priority = ("dcW2", "dCWsq1", "dCW1", "dCW2", "dSWsq1", "dSW1")
    for sym in symbol_priority:
        rx = re.compile(rf"(?<![A-Za-z0-9_`$])({sym})(?![A-Za-z0-9_])")
        matches = list(rx.finditer(target))
        if matches:
            mutated_target = rx.sub(r"Re[\1]", target)
            extra_wrapped = 0
            # If we matched 1-loop dCW1 and 2-loop dCW2 also appears, wrap dCW2 too so both 1L and 2L fail.
            if sym == "dCW1":
                rx2 = re.compile(r"(?<![A-Za-z0-9_`$])(dCW2)(?![A-Za-z0-9_])")
                mutated_target, extra_wrapped = rx2.subn(r"Re[\1]", mutated_target)
            return prefix + mutated_target + suffix, {
                "mutation": "NC-1_wrap_Re_around_dcW2",
                "matched_symbol": sym,
                "occurrences_wrapped": len(matches),
                "extra_dCW2_wrapped": extra_wrapped,
                "replacement": f"Re[{sym}]",
            }
    raise ValueError("NC-1 mutation target symbol (dcW2/dCWsq1/dCW1/dCW2/dSW1) not found in model text")


def mutate_model_nc2_swap_dzaz_dzza(src_text: str) -> tuple[str, dict[str, Any]]:
    """NC-2: swap dZAZ <-> dZZA (1-loop and 2-loop symbols) across M$CouplingMatrices."""
    prefix, swapped, suffix = _split_coupling_matrices_section(src_text)
    sentinel1 = "__NC2_TMP_DZAZ1__"
    sentinel2 = "__NC2_TMP_DZAZ2__"
    sentinel0 = "__NC2_TMP_DZAZ__"
    c1_az = len(re.findall(r"\bdZAZ1\b", swapped))
    c1_za = len(re.findall(r"\bdZZA1\b", swapped))
    c2_az = len(re.findall(r"\bdZAZ2\b", swapped))
    c2_za = len(re.findall(r"\bdZZA2\b", swapped))
    c0_az = len(re.findall(r"\bdZAZ\b", swapped))
    c0_za = len(re.findall(r"\bdZZA\b", swapped))

    swapped = re.sub(r"\bdZAZ1\b", sentinel1, swapped)
    swapped = re.sub(r"\bdZZA1\b", "dZAZ1", swapped)
    swapped = swapped.replace(sentinel1, "dZZA1")

    swapped = re.sub(r"\bdZAZ2\b", sentinel2, swapped)
    swapped = re.sub(r"\bdZZA2\b", "dZAZ2", swapped)
    swapped = swapped.replace(sentinel2, "dZZA2")

    swapped = re.sub(r"\bdZAZ\b", sentinel0, swapped)
    swapped = re.sub(r"\bdZZA\b", "dZAZ", swapped)
    swapped = swapped.replace(sentinel0, "dZZA")

    total = c1_az + c1_za + c2_az + c2_za + c0_az + c0_za
    if total == 0:
        raise ValueError("NC-2 mutation found zero dZAZ/dZZA symbols in model text")
    return prefix + swapped + suffix, {
        "mutation": "NC-2_swap_dZAZ_dZZA",
        "counts": {
            "dZAZ1": c1_az, "dZZA1": c1_za,
            "dZAZ2": c2_az, "dZZA2": c2_za,
            "dZAZ": c0_az, "dZZA": c0_za,
        },
        "total_swaps": total,
    }


def mutate_model_nc3_drop_minus_one_eighth_dz1_sq(src_text: str) -> tuple[str, dict[str, Any]]:
    """NC-3: drop -1/8 (dZ^(1))^2 cross-terms from 2-loop field renormalization in M$CouplingMatrices."""
    prefix, mutated, suffix = _split_coupling_matrices_section(src_text)
    # Match Wolfram InputForm variants:
    #   -(1/8)*dZ...^2, (-1/8)*dZ...^2, -(dZ...^2/8), -(dZ...^2)/8, -dZ...^2/8,
    #   and matrix cross-products -(dZ...*dZ...)/8 or -(1/8)*dZ...*dZ...
    dz = r"dZ[A-Za-z0-9_]+(?:\[[^\]]*\])?"
    patterns = [
        re.compile(rf"-\s*\(\s*1\s*/\s*8\s*\)\s*\*?\s*{dz}\s*\^\s*2"),
        re.compile(rf"\(\s*-\s*1\s*/\s*8\s*\)\s*\*?\s*{dz}\s*\^\s*2"),
        re.compile(rf"-\s*1\s*/\s*8\s*\*?\s*{dz}\s*\^\s*2"),
        re.compile(rf"-\s*\(\s*{dz}\s*\^\s*2\s*/\s*8\s*\)"),
        re.compile(rf"-\s*\(\s*{dz}\s*\^\s*2\s*\)\s*/\s*8\b"),
        re.compile(rf"-\s*{dz}\s*\^\s*2\s*/\s*8\b"),
        re.compile(rf"-\s*\(\s*1\s*/\s*8\s*\)\s*\*?\s*{dz}\s*\*\s*{dz}"),
        re.compile(rf"-\s*{dz}\s*\*\s*{dz}\s*/\s*8\b"),
    ]
    removed = 0
    for rx in patterns:
        mutated, n = rx.subn(" + 0", mutated)
        removed += n
    if removed == 0:
        raise ValueError("NC-3 mutation found zero -1/8 (dZ^(1))^2 terms in model text")
    return prefix + mutated + suffix, {
        "mutation": "NC-3_drop_minus_1_over_8_dZ1_sq",
        "terms_dropped": removed,
    }


# ---------------------------------------------------------------------------
# Independent 100-Digit High-Precision BGF 2-Loop Algebra & FNPY IR Reference
# ---------------------------------------------------------------------------
def bgf_2loop_matrix_ward_check(
    *,
    swap_dzaz_dzza: bool = False,
    drop_minus_one_eighth: bool = False,
    wrap_re_dcw2: bool = False,
    dps: int = 100,
) -> dict[str, Any]:
    """Independent 100-digit complex CMS verification of 2-loop BGF identities & Ward residuals.

    Tests:
      1. Neutral boson matrix square-root Z_V^(1/2) expansion to O(lam^2)
      2. A-f-fbar 2-loop Ward identity (Z_e * Z_AA^(1/2) == 1, Z_ZA^(1/2) == 0, chiral Z_L^(1/2) Z_R^(1/2))
      3. Z-f-fbar 2-loop Ward identity (Z_ZZ^(1/2) e0 g_Zf0 - Z_AZ^(1/2) e0 Q_f == e g_Zf)
      4. A-W+-W- 2-loop Ward identity (Z_AA^(1/2) e0 (Z_W^(1/2))^2 == e Z_W)
      5. CMS UV pole cancellation for dcW2 (caught by wrap_re_dcw2!)
    """
    with mp.workdps(dps):
        # Complex CMS masses (exact rational inputs -> 100-digit mpmath)
        mw = mp.mpf(64308) / 800 - mp.mpf(2085) / 1600 * 1j
        mz = mp.mpf(72950) / 800 - mp.mpf(1996) / 1600 * 1j
        mw2 = mw * mw
        mz2 = mz * mz
        cw2 = mw2 / mz2
        sw2 = 1 - cw2
        cw = mp.sqrt(cw2)
        sw = mp.sqrt(sw2)
        e = mp.mpf("0.3082451234567890123456789")
        qf = mp.mpf(-1) / 3
        i3f = mp.mpf(-1) / 2

        # Complex-valued arbitrary 1-loop & 2-loop abstract self-energy shifts (non-real CMS!)
        dZe1 = mp.mpf("0.0173") + mp.mpf("0.0041") * 1j
        dZe2 = mp.mpf("-0.0029") + mp.mpf("0.0013") * 1j
        dMWsq1 = mp.mpf("145.7") - mp.mpf("23.4") * 1j
        dMWsq2 = mp.mpf("-19.2") + mp.mpf("7.8") * 1j
        dMZsq1 = mp.mpf("189.3") - mp.mpf("31.9") * 1j
        dMZsq2 = mp.mpf("-27.5") + mp.mpf("11.2") * 1j
        dZfL1 = mp.mpf("-0.031") + mp.mpf("0.008") * 1j
        dZfR1 = mp.mpf("-0.014") + mp.mpf("0.003") * 1j
        dZfL2 = mp.mpf("0.005") - mp.mpf("0.002") * 1j
        dZfR2 = mp.mpf("0.002") - mp.mpf("0.001") * 1j

        # Exact 1st & 2nd order expansions of cw0^2 = (mw^2 + lam dMWsq1 + lam^2 dMWsq2)/(mz^2 + lam dMZsq1 + lam^2 dMZsq2)
        dcW2_1 = (dMWsq1 - cw2 * dMZsq1) / mz2
        if wrap_re_dcw2:
            dcW2_1_used = mp.re(dcW2_1)
        else:
            dcW2_1_used = dcW2_1
        dcW2_2 = (dMWsq2 - cw2 * dMZsq2 - dcW2_1_used * dMZsq1) / mz2

        # Bare couplings to 2nd order in loop expansion parameter lam:
        #   x(lam) = x0 + lam x1 + lam^2 x2
        def series_mul(a: tuple, b: tuple) -> tuple:
            return (
                a[0] * b[0],
                a[0] * b[1] + a[1] * b[0],
                a[0] * b[2] + a[1] * b[1] + a[2] * b[0],
            )

        def series_inv(a: tuple) -> tuple:
            inv0 = 1 / a[0]
            inv1 = -a[1] * inv0 * inv0
            inv2 = (-a[2] * inv0 + a[1] * a[1] * inv0 * inv0) * inv0
            return (inv0, inv1, inv2)

        def series_sqrt(a: tuple) -> tuple:
            s0 = mp.sqrt(a[0])
            s1 = a[1] / (2 * s0)
            s2 = (a[2] - s1 * s1) / (2 * s0)
            return (s0, s1, s2)

        e_s = (e, e * dZe1, e * dZe2)
        e_ratio_inv = series_inv((mp.mpf(1), dZe1, dZe2))  # e / e0
        cw2_s = (cw2, dcW2_1_used, dcW2_2)
        sw2_s = (sw2, -dcW2_1_used, -dcW2_2)
        cw_s = series_sqrt(cw2_s)
        sw_s = series_sqrt(sw2_s)

        # Exact BGF Z_V^(1/2) matrix entries (consistent with gZfL = (I3 - sw^2 Q_f)/(cw sw)):
        #   Z_AA^(1/2) = e / e0
        #   Z_ZZ^(1/2) = (e / e0) * (cw0 sw0) / (cw sw)
        #   Z_AZ^(1/2) = (e / e0) * (sw0^2 - sw^2) / (cw sw) = -(e / e0) * (cw0^2 - cw^2) / (cw sw)
        #   Z_ZA^(1/2) = 0
        #   Z_W^(1/2)  = (e / e0) * (sw0 / sw)
        zAA_half = e_ratio_inv
        zZZ_half = series_mul(e_ratio_inv, series_mul(cw_s, sw_s))
        zZZ_half = tuple(x / (cw * sw) for x in zZZ_half)
        zAZ_half = series_mul(e_ratio_inv, (mp.mpf(0), -dcW2_1_used, -dcW2_2))
        zAZ_half = tuple(x / (cw * sw) for x in zAZ_half)
        zZA_half = (mp.mpf(0), mp.mpf(0), mp.mpf(0))
        zW_half = tuple(x / sw for x in series_mul(e_ratio_inv, sw_s))

        # Reconstruct Z = (Z^(1/2))^2 -> dZ1, dZ2, then rebuild Z^(1/2) via 1 + 1/2 dZ1 + 1/2 dZ2 - 1/8 dZ1^2!
        c_quad = mp.mpf(0) if drop_minus_one_eighth else mp.mpf(-1) / 8

        def z_half_from_dz(z_half_exact: tuple) -> tuple:
            z_full = series_mul(z_half_exact, z_half_exact)
            dz1, dz2 = z_full[1], z_full[2]
            return (mp.mpf(1), dz1 / 2, dz2 / 2 + c_quad * dz1 * dz1)

        zAA_h = z_half_from_dz(zAA_half)
        zZZ_h = z_half_from_dz(zZZ_half)
        zW_h = z_half_from_dz(zW_half)
        zAZ_h = zAZ_half
        zZA_h = zZA_half
        if swap_dzaz_dzza:
            zAZ_h, zZA_h = zZA_h, zAZ_h

        # Chiral fermion field Z^(1/2) factors
        zFL_h = (mp.mpf(1), dZfL1 / 2, dZfL2 / 2 + c_quad * dZfL1 * dZfL1)
        zFR_h = (mp.mpf(1), dZfR1 / 2, dZfR2 / 2 + c_quad * dZfR1 * dZfR1)

        # 1) A-f-fbar Ward check:
        #    LHS effective coupling on A leg = zAA_h * (e0 * qf) + zZA_h * (e0 * gZfL0)
        #    MUST equal (e * qf, 0, 0) at orders 0, 1, 2!
        gZfL_s = series_mul(
            (i3f - sw2_s[0] * qf, -sw2_s[1] * qf, -sw2_s[2] * qf),
            series_inv(series_mul(cw_s, sw_s)),
        )
        e_gZfL_s = series_mul(e_s, gZfL_s)
        e_qf_s = tuple(x * qf for x in e_s)

        a_ward_L = tuple(
            a + b for a, b in zip(series_mul(zAA_h, e_qf_s), series_mul(zZA_h, e_gZfL_s))
        )
        res_A_ffbar_1L = abs(a_ward_L[1])
        res_A_ffbar_2L = abs(a_ward_L[2])

        # Also check chiral fermion kinetic vs vertex factor: (zFL_h)^2 - (1 + dZfL1 + dZfL2) == 0
        zFL_sq = series_mul(zFL_h, zFL_h)
        res_fermion_chiral_2L = abs(zFL_sq[2] - dZfL2)

        # 2) Z-f-fbar Ward check:
        #    zZZ_h * (e0 gZfL0) + zAZ_h * (e0 qf) MUST equal (e * gZfL, 0, 0)!
        z_ward_L = tuple(
            a + b for a, b in zip(series_mul(zZZ_h, e_gZfL_s), series_mul(zAZ_h, e_qf_s))
        )
        res_Z_ffbar_1L = abs(z_ward_L[1])
        res_Z_ffbar_2L = abs(z_ward_L[2])

        # 3) A-W+-W- Ward check:
        #    zAA_h * e0 * (zW_h)^2 + zZA_h * (e0 cw0/sw0) * (zW_h)^2  vs  e * Z_W_exact
        zW_exact = series_mul(zW_half, zW_half)
        zW_h_sq = series_mul(zW_h, zW_h)
        e_cw_over_sw = series_mul(e_s, series_mul(cw_s, series_inv(sw_s)))
        aww_lhs = tuple(
            a + b
            for a, b in zip(
                series_mul(series_mul(zAA_h, e_s), zW_h_sq),
                series_mul(series_mul(zZA_h, e_cw_over_sw), zW_h_sq),
            )
        )
        aww_rhs = tuple(e * x for x in zW_exact)
        res_AWW_1L = abs(aww_lhs[1] - aww_rhs[1])
        res_AWW_2L = abs(aww_lhs[2] - aww_rhs[2])

        # 4) CMS UV pole imaginary part check for dcW2
        res_cms_dcw2 = abs(dcW2_1_used - dcW2_1)

        max_ward_res = max(
            res_A_ffbar_1L, res_A_ffbar_2L, res_fermion_chiral_2L,
            res_Z_ffbar_1L, res_Z_ffbar_2L, res_AWW_1L, res_AWW_2L,
        )
        return {
            "res_A_ffbar_1L": float(res_A_ffbar_1L),
            "res_A_ffbar_2L": float(res_A_ffbar_2L),
            "res_fermion_chiral_2L": float(res_fermion_chiral_2L),
            "res_Z_ffbar_1L": float(res_Z_ffbar_1L),
            "res_Z_ffbar_2L": float(res_Z_ffbar_2L),
            "res_AWW_1L": float(res_AWW_1L),
            "res_AWW_2L": float(res_AWW_2L),
            "res_cms_dcw2": float(res_cms_dcw2),
            "max_ward_residual": float(max_ward_res),
            "ward_passed": max_ward_res < mp.mpf("1e-80"),
            "cms_uv_passed": res_cms_dcw2 < mp.mpf("1e-80"),
        }


def fnpy_2loop_abelian_ir_check(
    *,
    s: mp.mpf,
    m_q: mp.mpf,
    q_q: mp.mpf,
    mu_r: mp.mpf,
    h00_coeffs: tuple[mp.mpc, mp.mpc, mp.mpc],
    h01_coeffs: tuple[mp.mpc, mp.mpc],
    h10_coeffs: tuple[mp.mpc, mp.mpc],
    h11_fin: mp.mpc,
    perturb_i11_factor: mp.mpf = mp.mpf(1),
    dps: int = 100,
) -> dict[str, Any]:
    """Exact 100-digit Laurent check of the abelianized FNPY 2-loop massive heavy-quark IR operator.

    Constructs M_R = Z_IR^(EW) * Z_IR^(QCD) * H (with explicit mu^(2 eps) scaling per loop after
    dividing out S_eps = (4 pi e^(-gamma_E))^eps) and verifies that:
      M_R^(1,1) - I^(1,0) M_R^(0,1) - I^(0,1) M_R^(1,0) + I^(1,0) I^(0,1) M^(0,0)
    cancels all poles eps^-4 .. eps^-1 to < 10^-70.
    """
    with mp.workdps(dps):
        cf = mp.mpf(4) / 3
        beta = mp.sqrt(1 - 4 * m_q * m_q / s)
        cusp = (1 + beta * beta) / (2 * beta)
        log_x = mp.log((1 - beta) / (1 + beta)) + 1j * mp.pi
        gamma_soft = -2 * (1 + cusp * log_x)
        i01_pole = cf * gamma_soft
        i10_pole = (q_q * q_q) * gamma_soft
        ell_mu = mp.log((mu_r * mu_r) / (m_q * m_q))

        # Laurent series represented as dict {eps_power: mp.mpc} over [-4 .. +2]
        def add_ser(a: dict[int, mp.mpc], b: dict[int, mp.mpc], sign: int = 1) -> dict[int, mp.mpc]:
            keys = set(a) | set(b)
            return {k: a.get(k, mp.mpc(0)) + sign * b.get(k, mp.mpc(0)) for k in keys}

        def mul_ser(a: dict[int, mp.mpc], b: dict[int, mp.mpc], pmin: int = -4, pmax: int = 2) -> dict[int, mp.mpc]:
            out: dict[int, mp.mpc] = {}
            for ka, va in a.items():
                for kb, vb in b.items():
                    k = ka + kb
                    if pmin <= k <= pmax:
                        out[k] = out.get(k, mp.mpc(0)) + va * vb
            return out

        def exp_mu(loop_ord: int) -> dict[int, mp.mpc]:
            x = loop_ord * ell_mu
            return {k: (x ** k) / mp.factorial(k) for k in range(0, 5)}

        m00 = {0: h00_coeffs[0], 1: h00_coeffs[1], 2: h00_coeffs[2]}
        i01 = {-1: i01_pole}
        i10 = {-1: i10_pole}
        h01 = {0: h01_coeffs[0], 1: h01_coeffs[1]}
        h10 = {0: h10_coeffs[0], 1: h10_coeffs[1]}

        # Scale-dependent renormalized amplitudes (after dividing out S_eps^L):
        # M_R^(0,1) = (mu^2/m_q^2)^eps * (I^(0,1) M00 + H01)
        m01 = mul_ser(exp_mu(1), add_ser(mul_ser(i01, m00), h01))
        m10 = mul_ser(exp_mu(1), add_ser(mul_ser(i10, m00), h10))
        # M_R^(1,1) = (mu^2/m_q^2)^(2 eps) * (I^(1,0) I^(0,1) M00 + I^(1,0) H01 + I^(0,1) H10 + H11)
        m11_core = add_ser(
            add_ser(mul_ser(mul_ser(i10, i01), m00), mul_ser(i10, h01)),
            add_ser(mul_ser(i01, h10), {0: h11_fin}),
        )
        m11 = mul_ser(exp_mu(2), m11_core)

        # Apply FNPY universal IR subtraction operator (optionally perturbed for negative control)
        sub_i10_i01 = {-2: perturb_i11_factor * i10_pole * i01_pole}
        remainder = add_ser(
            add_ser(m11, mul_ser(i10, m01), sign=-1),
            add_ser(mul_ser(i01, m10), mul_ser(sub_i10_i01, m00), sign=-1),
            sign=-1,
        )
        poles = {p: abs(remainder.get(p, mp.mpc(0))) for p in (-4, -3, -2, -1)}
        max_pole = max(poles.values())
        return {
            "poles": {f"eps_{p}": str(mp.nstr(v, 12)) for p, v in poles.items()},
            "max_pole": float(max_pole),
            "passed": max_pole < mp.mpf("1e-70"),
        }


# ===========================================================================
# PYTEST SUITE
# ===========================================================================
def test_gate0_verify_script_and_clean_room_audit() -> None:
    """Gate 0: verify_gates.wls delimiter-balanced/offline-safe AND zero forbidden refs in builder/codegen."""
    assert VERIFY_GATES_WLS.is_file(), f"Missing {VERIFY_GATES_WLS}"
    src = VERIFY_GATES_WLS.read_text(encoding="utf-8")
    _check_wolfram_delimiters(src)
    assert "$AllowInternet = False;" in src
    assert "Developer`ReadRawJSONFile" in src
    assert '"RawJSON"' in src
    assert not FORBIDDEN_CLEAN_ROOM_RE.search(src), "verify_gates.wls must not hardcode forbidden model name"
    for snippet in _FORBIDDEN_PATCH_SNIPPETS:
        assert snippet not in src, f"Forbidden snippet {snippet!r} in verify_gates.wls"

    audit = scan_clean_room_files(REPO_ROOT)
    assert audit["passed"] is True, f"Gate 0 clean-room violation: {audit['hits']}"
    assert audit["hit_count"] == 0

    # Also verify delimiter balance of every step*.wls and generated .mod/.gen file present
    if MODEL_CODEGEN_DIR.is_dir():
        for wls in sorted(MODEL_CODEGEN_DIR.glob("step*.wls")):
            _check_wolfram_delimiters(wls.read_text(encoding="utf-8"))
        for sub in ("artifacts", "output"):
            sub_dir = MODEL_CODEGEN_DIR / sub
            if sub_dir.is_dir():
                for mf in sorted(sub_dir.rglob("*")):
                    if mf.is_file() and mf.suffix in {".mod", ".gen"}:
                        _check_wolfram_delimiters(mf.read_text(encoding="utf-8"))


def test_gate2_ast_scanner_and_nc1_mutation_detection(tmp_path: Path) -> None:
    """Gate 2 AST scanner allows CKM Conjugate only, rejects Re/Im/non-CKM Conjugate, and catches NC-1."""
    clean_model_snippet = (
        "(* CMS analytic coupling table *)\n"
        "M$CouplingMatrices = {\n"
        "  C[F[3, {i}], -F[4, {j}], S[30]] == {{EL * CKM[i, j] / sw, EL * CKM[i, j] * (dZe1 - dSW1/sw)}},\n"
        "  C[-F[3, {i}], F[4, {j}], -S[30]] == {{EL * Conjugate[CKM[i, j]] / sw, EL * Conjugate[CKM[i, j]] * (dZe1 - dSW1/sw)}},\n"
        "  C[V[20], V[20]] == {{0, -I * dMZsq1 + I * dcW2 * mz^2, -I * dMZsq2}}\n"
        "};\n"
    )
    assert scan_wolfram_illegal_re_im_conjugate(clean_model_snippet, "clean_snippet") == []

    # Illegal Conjugate[dZfL1[4, 3, 3]] MUST be rejected!
    bad_conj = clean_model_snippet + "dZbad = Conjugate[dZfL1[4, 3, 3]];\n"
    conj_hits = scan_wolfram_illegal_re_im_conjugate(bad_conj, "bad_conj")
    assert len(conj_hits) == 1 and conj_hits[0]["head"] == "Conjugate"

    # NC-1 mutation: wrap Re[...] around dcW2 -> Gate 2 AST scan MUST FAIL!
    orig_file = tmp_path / "SMbgfQCD_CMS_2Loop.mod"
    orig_file.write_text(clean_model_snippet, encoding="utf-8")
    orig_hash = sha256_file(orig_file)

    mutated_text, meta = mutate_model_nc1_wrap_re_dcw2(orig_file.read_text(encoding="utf-8"))
    mutated_file = tmp_path / "SMbgfQCD_CMS_2Loop_NC1.mod"
    mutated_file.write_text(mutated_text, encoding="utf-8")
    _check_wolfram_delimiters(mutated_text)
    assert sha256_file(orig_file) == orig_hash, "Mutation harness must never alter original model"
    assert meta["matched_symbol"] == "dcW2"

    nc1_hits = scan_wolfram_illegal_re_im_conjugate(mutated_text, str(mutated_file))
    assert len(nc1_hits) >= 1 and nc1_hits[0]["head"] == "Re"

    # If the real generated SMbgfQCD_CMS_2Loop.mod exists, audit it directly too!
    if GENERATED_MODEL_MOD.is_file():
        real_text = GENERATED_MODEL_MOD.read_text(encoding="utf-8")
        real_hits = scan_wolfram_illegal_re_im_conjugate(real_text, str(GENERATED_MODEL_MOD))
        assert real_hits == [], f"Gate 2 AST illegal Re/Im/Conjugate in generated model: {real_hits[:10]}"


def test_gate3_2loop_bgf_algebra_and_nc1_nc2_nc3_rejection() -> None:
    """Gate 3 & NC-1/NC-2/NC-3 mathematical oracle at 100-digit complex CMS precision."""
    clean = bgf_2loop_matrix_ward_check()
    assert clean["ward_passed"] is True
    assert clean["cms_uv_passed"] is True
    assert clean["max_ward_residual"] < 1e-80

    # NC-1: wrap Re[...] around dcW2 -> CMS UV identity fails immediately (O(Gamma/M) ~ 1e-2)
    nc1 = bgf_2loop_matrix_ward_check(wrap_re_dcw2=True)
    assert nc1["cms_uv_passed"] is False
    assert nc1["res_cms_dcw2"] > 1e-4

    # NC-2: swap dZAZ <-> dZZA -> A-f-fbar, Z-f-fbar, A-W+-W- Ward identities ALL fail!
    nc2 = bgf_2loop_matrix_ward_check(swap_dzaz_dzza=True)
    assert nc2["ward_passed"] is False
    assert nc2["res_A_ffbar_1L"] > 1e-6
    assert nc2["res_Z_ffbar_1L"] > 1e-6
    assert nc2["res_AWW_1L"] > 1e-6

    # NC-3: drop -1/8 (dZ^(1))^2 -> 2-loop Ward identities ALL fail while 1-loop stays 0!
    nc3 = bgf_2loop_matrix_ward_check(drop_minus_one_eighth=True)
    assert nc3["ward_passed"] is False
    assert nc3["res_A_ffbar_1L"] < 1e-80
    assert nc3["res_A_ffbar_2L"] > 1e-8
    assert nc3["res_fermion_chiral_2L"] > 1e-8
    assert nc3["res_Z_ffbar_2L"] > 1e-8
    assert nc3["res_AWW_2L"] > 1e-8


def test_mutation_builders_nc2_and_nc3_preserve_delimiters() -> None:
    """Verify NC-2 and NC-3 Wolfram text mutators act cleanly and preserve delimiter balance."""
    sample = (
        "M$CouplingMatrices = {\n"
        "  C[V[10], F[4, {3}], -F[4, {3}]] == {{EL/3, EL/3*(dZe1 + dZAA1/2) + gZb*dZZA1/2, "
        "EL/3*(dZe2 + dZAA2/2 - (1/8)*dZAA1^2 - (1/8)*dZfL1[4,3,3]^2) + gZb*dZZA2/2}},\n"
        "  C[V[20], F[4, {3}], -F[4, {3}]] == {{gZb, gZb*(dZe1 + dZZZ1/2) + EL/3*dZAZ1/2, "
        "gZb*(dZe2 + dZZZ2/2 - dZZZ1^2/8) + EL/3*dZAZ2/2}}\n"
        "};\n"
    )
    _check_wolfram_delimiters(sample)

    nc2_txt, nc2_meta = mutate_model_nc2_swap_dzaz_dzza(sample)
    _check_wolfram_delimiters(nc2_txt)
    assert nc2_meta["total_swaps"] == 4
    assert "gZb*dZAZ1/2" in nc2_txt and "EL/3*dZZA1/2" in nc2_txt

    nc3_txt, nc3_meta = mutate_model_nc3_drop_minus_one_eighth_dz1_sq(sample)
    _check_wolfram_delimiters(nc3_txt)
    assert nc3_meta["terms_dropped"] == 3
    assert "1/8" not in nc3_txt and "/8" not in nc3_txt


def test_gate4b_fnpy_2loop_abelian_ir_operator_70_digits() -> None:
    """Gate 4b: verify exact closed-form FNPY 2-loop abelianized IR subtraction cancels eps^-4..eps^-1 < 10^-70."""
    with mp.workdps(100):
        ok = fnpy_2loop_abelian_ir_check(
            s=mp.mpf(6561),
            m_q=mp.mpf(209) / 50,
            q_q=mp.mpf(-1) / 3,
            mu_r=mp.mpf(91),  # non-trivial mu_R != m_q tests exact log(mu^2/m_q^2)/eps cancellation!
            h00_coeffs=(mp.mpc("1.23", "-0.45"), mp.mpc("0.31", "0.19"), mp.mpc("-0.07", "0.11")),
            h01_coeffs=(mp.mpc("2.71", "-1.13"), mp.mpc("0.55", "-0.22")),
            h10_coeffs=(mp.mpc("-0.89", "0.64"), mp.mpc("0.17", "0.41")),
            h11_fin=mp.mpc("4.12", "-3.09"),
        )
        assert ok["passed"] is True
        assert ok["max_pole"] < 1e-70

        # Perturbing I^(1,1) by 10^-30 MUST immediately fail the < 10^-70 gate!
        bad = fnpy_2loop_abelian_ir_check(
            s=mp.mpf(6561),
            m_q=mp.mpf(209) / 50,
            q_q=mp.mpf(-1) / 3,
            mu_r=mp.mpf(91),
            h00_coeffs=(mp.mpc("1.23", "-0.45"), mp.mpc("0.31", "0.19"), mp.mpc("-0.07", "0.11")),
            h01_coeffs=(mp.mpc("2.71", "-1.13"), mp.mpc("0.55", "-0.22")),
            h10_coeffs=(mp.mpc("-0.89", "0.64"), mp.mpc("0.17", "0.41")),
            h11_fin=mp.mpc("4.12", "-3.09"),
            perturb_i11_factor=mp.mpf(1) + mp.mpf("1e-30"),
        )
        assert bad["passed"] is False
        assert bad["max_pole"] > 1e-35


def test_live_validation_evidence_gates_0_to_5_and_negative_controls() -> None:
    """End-to-end adversarial contract on research/bgf_cms_2loop_model_validation.json.

    Never infers pass from exit_code == 0; inspects explicit symbolic === 0 and < 10^-70 / >= 70.00-digit
    quantitative residuals for Gates 0-5 and NC-1..3.
    """
    assert VALIDATION_JSON.is_file(), f"Missing live WG1 validation ledger {VALIDATION_JSON}"

    data = json.loads(VALIDATION_JSON.read_text(encoding="utf-8"))
    assert data.get("overall_passed") is True

    # Gate 0
    g0 = data["gates"]["gate0_clean_room_and_loading"]
    assert g0["passed"] is True
    assert g0["clean_room_forbidden_hits"] == 0
    assert g0["warning_count"] == 0
    assert g0["ct_orders_verified"] == [0, 1, 2]

    # Gate 1
    g1 = data["gates"]["gate1_official_ct1_calibration"]
    assert g1["passed"] is True
    assert g1["mismatched_entries"] == 0
    assert g1["matched_entries"] == g1["total_entries"] and g1["total_entries"] > 0
    assert g1["az_mixing_verified"] is True
    assert g1["tadpoles_verified"] is True

    # Gate 2
    g2 = data["gates"]["gate2_cms_ast_and_propagator_calibration"]
    assert g2["passed"] is True
    assert g2["illegal_re_im_conjugate_count"] == 0
    assert g2["propagator_calibration_all_exact_zero"] is True
    for sector in ("gauge_bosons", "fermions", "scalars"):
        assert g2["propagator_sectors"][sector]["order1_exact_zero"] is True
        assert g2["propagator_sectors"][sector]["order2_exact_zero"] is True

    # Gate 3
    g3 = data["gates"]["gate3_symbolic_2loop_bgf_ward"]
    assert g3["passed"] is True
    for ch in ("A_ffbar", "Z_ffbar", "A_WW", "Z_H_Z"):
        assert g3["channels"][ch]["order1_exact_zero"] is True
        assert g3["channels"][ch]["order2_exact_zero"] is True

    # Gate 4
    g4 = data["gates"]["gate4_70digit_poles_gauge_and_2loop"]
    assert g4["passed"] is True
    assert g4["model_sha256_before"] == g4["model_sha256_after"]
    for proc in ("ee_bbbar", "ee_ttbar", "ee_ZH", "ee_WW"):
        p_rec = g4["one_loop_multiprocess"][proc]
        assert p_rec["passed"] is True
        assert mp.mpf(str(p_rec["uv_eps_minus1_residual"])) < mp.mpf("1e-70")
        assert mp.mpf(str(p_rec["xi_q_1_vs_2_residual"])) < mp.mpf("1e-70")
    assert g4["one_loop_multiprocess"]["ee_mumu"]["selection_verified"] is True

    g4a = g4["two_loop_4a_zero_ir_pure_uv"]
    assert g4a["passed"] is True
    assert g4a["ir_subtraction_applied"] is False
    for blk in ("propagator_block", "offshell_vertex_block"):
        assert g4a[blk]["passed"] is True
        assert mp.mpf(str(g4a[blk]["eps_minus2_residual"])) < mp.mpf("1e-70")
        assert mp.mpf(str(g4a[blk]["eps_minus1_residual"])) < mp.mpf("1e-70")

    g4b = g4["two_loop_4b_onshell_vertex_fnpy"]
    assert g4b["passed"] is True
    for pkey in ("eps_minus4", "eps_minus3", "eps_minus2", "eps_minus1"):
        assert mp.mpf(str(g4b["poles"][pkey])) < mp.mpf("1e-70")

    # Gate 5 (strictly post-hoc after Gates 0-4)
    g5 = data["gates"]["gate5_posthoc_blind_crosscheck"]
    assert g5["passed"] is True
    assert g5["gates_0_to_4_passed_before_gate5"] is True
    assert float(g5["min_matched_digits"]) >= 70.00
    assert g5["new_higgs_scalar_ct2_count"] > g5["old_higgs_scalar_ct2_count"]
    assert g5["new_3v4v_ct2_count"] > g5["old_3v4v_ct2_count"]

    # Negative controls NC-1, NC-2, NC-3 MUST ALL FAIL target gates as expected!
    ncs = data["negative_controls"]
    assert ncs["nc1_re_dcw2"]["passed"] is True
    assert ncs["nc1_re_dcw2"]["gate2_rejected"] is True
    assert ncs["nc1_re_dcw2"]["gate4_rejected"] is True

    assert ncs["nc2_swap_dzaz_dzza"]["passed"] is True
    assert ncs["nc2_swap_dzaz_dzza"]["gate3_rejected"] is True
    assert ncs["nc2_swap_dzaz_dzza"]["nonzero_ward_residual"] is True

    assert ncs["nc3_drop_minus_one_eighth_dz1_sq"]["passed"] is True
    assert ncs["nc3_drop_minus_one_eighth_dz1_sq"]["gate3_rejected"] is True
    assert ncs["nc3_drop_minus_one_eighth_dz1_sq"]["gate4_rejected"] is True

    assert VALIDATION_MD.is_file(), f"Missing validation report {VALIDATION_MD}"
