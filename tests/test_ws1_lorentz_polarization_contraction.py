"""Regression tests for generic massive-vector polarization + LorentzStructure contraction in ws1_common.wl.

Verifies:
1. Full distribution of PolarizationVector sums against LorentzStructure (including post-Together
   numerator terms) followed by iterative SimplifyLorentzStructure contraction until zero {Lor*}/{newLor*}
   dummy list indices remain, accurately preserving longitudinal loop-momentum terms (p1.p3)(q1.p3)/mu_V^2
   in canonical Abiss`SPList[...] form for ComputeDimRem and Stage 2/3 reducers.
2. Complete unfreezing of InactiveEp alongside InactiveSP and InactiveSP4 so linear Ep terms vanish in
   2 -> 2 kinematics via ws1DropLinearEpIf2To2 and quadratic Ep * Ep terms reduce to 4D/(-2eps) Gram
   determinants (-Det[SP4]) with non-zero d = 6 - 2*eps dimensional remnants.
3. Strict fail-closed exit assertion in ws1AmpSquare whenever any LorentzStructure, PolarizationVector,
   InactiveSP, InactiveSP4, InactiveEp, or uncontracted {Lor*}/{newLor*} list index survives.
4. 100% unchanged execution path and bit-for-bit identical output when hasPol == False (all-fermion legs).
"""
from __future__ import annotations

import shlex
import shutil
from pathlib import Path

import pytest

from hep_agent.dim_shift import DEFAULT_LICENSE, DEFAULT_WOLFRAM
from hep_agent.paths import Workspace
from hep_agent.process_compiler import run_ws1_static_audit
from hep_agent.runner import JobRunner

REPO_ROOT = Path(__file__).resolve().parents[1]
WS1_COMMON_WL = REPO_ROOT / "fixtures/process_compiler/ws1_common.wl"
OCEANN_ABISS_M = REPO_ROOT / "vendor/OceaNN_Abiss/Abiss/Abiss.m"
CLEAN_MODEL_MOD = REPO_ROOT / "fixtures/model_codegen/output/SMbgfQCD_CMS_2Loop.mod"
CLEAN_GENERIC_GEN = REPO_ROOT / "fixtures/model_codegen/artifacts/Lorentzbgf_2Loop.gen"


@pytest.fixture
def confined_wolfram(tmp_path: Path):
    """Execute Wolfram scripts inside the confined JobRunner on kernel-equipped hosts."""
    kernel = shutil.which("WolframKernel") or str(DEFAULT_WOLFRAM)
    if not Path(kernel).is_file():
        pytest.skip("WolframKernel unavailable for native Wolfram evaluation")
    if not OCEANN_ABISS_M.is_file():
        pytest.skip("Read-only vendor/OceaNN_Abiss/Abiss/Abiss.m unavailable")
    ws = Workspace(tmp_path)
    runner = JobRunner(tmp_path)

    def _run(script: Path, *, job: str, timeout_seconds: int = 120) -> dict:
        env: dict[str, str] = {
            "WOLFRAM_USERBASE": str(ws.wolfram_userbase(noinit=True)),
            "WOLFRAM_PACLET_ALLOW_INTERNET": "0",
        }
        if DEFAULT_LICENSE.is_file():
            env["WOLFRAMINIT"] = "-pwfile " + shlex.quote(str(DEFAULT_LICENSE))
        runner.submit(
            job,
            argv=[kernel, "-nopaclet", "-noinit", "-noprompt", "-script", str(script)],
            cwd=tmp_path,
            env=env,
            timeout_seconds=timeout_seconds,
        )
        return runner.wait(job, timeout_seconds=timeout_seconds + 15)

    return _run


def test_ws1_common_lorentz_contraction_static_and_audit_invariants() -> None:
    """Verify anti-hardcoding audit passes and ws1_common.wl encodes all generic contraction & guard rules."""
    audit = run_ws1_static_audit(REPO_ROOT)
    assert audit["passed"] is True, f"WS-1 static audit failed: {audit}"

    src = WS1_COMMON_WL.read_text(encoding="utf-8")

    # 1. Iterative contraction helper distributes over LorentzStructure, unfreezes InactiveEp, and loops across Together
    assert "ws1ContractPolAndLorentz[exprIn_] := Module[" in src
    contr_block = src.split("ws1ContractPolAndLorentz[exprIn_] := Module[", 1)[1].split(
        "ws1FinalizePolAmpSquare[resIn_] := Module[", 1
    )[0]
    assert 'inEpSym = ws1AbissPrivSym["InactiveEp"]' in contr_block
    assert "unfreezeRules = {inSPSym -> ws1SP, inSP4Sym -> ws1SP4, inEpSym -> ws1EpSym}" in contr_block
    assert "While[nIter < 12 && ws1NeedsLorentzContractionQ[ePol]," in contr_block
    assert "Expand[ePol /. toLSRules, Blank[lsSym]]" in contr_block
    assert "Length[DownValues[Evaluate[simpLSSym]]] > 0" in contr_block
    assert "simpLSSym[lsSym[x]]" in contr_block
    assert "With[{epS = ws1EpSym}," in contr_block
    assert "HoldPattern[epS[eArgs__]]" in contr_block
    assert "ePol = Together[ePol];" in contr_block

    # 2. Compound-head Conjugate[PolarizationVector][V[20], ...] sets hasPol = True while keeping hasPol == False untouched
    amp_sq_block = src.split("ws1AmpSquare[amp1_, amp2_, opts___] := Module[", 1)[1].split(
        "ws1ExactLoopIntegrandDiff[", 1
    )[0]
    assert (
        'hasPol = !FreeQ[{amp1, amp2}, s_Symbol /; Context[Unevaluated[s]] =!= "System`" '
        '&& SymbolName[Unevaluated[s]] === "PolarizationVector"];'
    ) in amp_sq_block
    assert "If[hasPol && !TrueQ[rawRes === 0],\n      rawRes = ws1FinalizePolAmpSquare[rawRes]\n    ];" in amp_sq_block

    # 3. Fail-closed exit guard checks all 5 forbidden heads + {Lor*}/{newLor*}/{myLor*} list indices
    guard_block = src.split("ws1ResidualLorentzArtifactSummary[expr_] := Module[", 1)[1].split(
        "ws1AmpSquare[amp1_, amp2_, opts___] := Module[", 1
    )[0]
    for sym_name in ("LorentzStructure", "PolarizationVector", "InactiveSP", "InactiveSP4", "InactiveEp"):
        assert f'"{sym_name}"' in guard_block
    for prefix in ('"Lor"', '"newLor"', '"myLor"'):
        assert prefix in guard_block
    assert "WS1_AMP_SQUARE_UNCONTRACTED_LORENTZ_ERROR" in guard_block
    assert "Exit[2]" in guard_block
    assert amp_sq_block.count("ws1AssertAmpSquareClean[") == 3


def test_native_massive_vector_longitudinal_q1_p3_and_inactive_ep_contraction(
    tmp_path: Path, confined_wolfram
) -> None:
    """Verify exact (p1.p3)(q1.p3)/mu_V^2 longitudinal contraction, SPList packing, and InactiveEp unfreezing."""
    work_dir = tmp_path / "abiss_pol_work"
    work_dir.mkdir(parents=True, exist_ok=True)
    script = tmp_path / "verify_pol_contraction.wls"
    script.write_text(
        f"""
Get["{WS1_COMMON_WL}"];
prc = {{FeynArts`F[2, {{1}}], -FeynArts`F[2, {{1}}]}} -> {{FeynArts`V[2], FeynArts`S[1]}};
loadRes = ws1LoadRuntimeAndModel[
  "{OCEANN_ABISS_M}",
  "{CLEAN_MODEL_MOD}",
  "{CLEAN_GENERIC_GEN}",
  "{work_dir}",
  "complex_mass_scheme"
];
If[loadRes === $Failed, Print["FAIL: loadRes"]; Exit[2]];
ws1WriteAbissInputFiles["{work_dir}", prc, {{0, 0, Global`mz, Global`mh}}, {{Global`q1}}];
ws1AbissSym["ImportInput"][];
ws1ApplySpinorOrdering["ordering_ii"];
ws1EnsureKinematicsReady[];
Global`userLoopMomenta = {{Global`q1}};

(* Reference electron chiral fermion chain without polarization vectors *)
eChain = FeynArts`FermionChain[
  FeynArts`DiracSpinor[-FeynArts`FourMomentum[FeynArts`Incoming, 2], 0],
  FeynArts`NonCommutative[
    FeynArts`DiracSlash[FeynArts`FourMomentum[FeynArts`Outgoing, 1]],
    FeynArts`ChiralityProjector[-1]
  ],
  FeynArts`DiracSpinor[FeynArts`FourMomentum[FeynArts`Incoming, 1], 0]
];
chainSq = ws1AmpSquare[eChain, eChain, Abiss`MeanOverInitialState -> False];
If[TrueQ[chainSq === 0], Print["FAIL: chainSq == 0"]; Exit[2]];

loopDen = FeynArts`FeynAmpDenominator[
  FeynArts`PropagatorDenominator[FeynArts`FourMomentum[FeynArts`Internal, 1], Global`mt],
  FeynArts`PropagatorDenominator[
    FeynArts`FourMomentum[FeynArts`Internal, 1] - FeynArts`FourMomentum[FeynArts`Incoming, 1],
    Global`mt
  ]
];
polOut = Conjugate[FeynArts`PolarizationVector][
  FeynArts`V[2],
  FeynArts`FourMomentum[FeynArts`Outgoing, 1],
  FeynArts`Index[FeynArts`Lorentz, 1]
];

(* 1. Longitudinal loop-momentum term (p1.p3)(q1.p3)/mz^2 + rational prefactor + canonical SPList *)
ampLoopQ1 = (1 / (Global`s - Global`mz^2)) * eChain * loopDen * polOut *
  FeynArts`FourVector[FeynArts`FourMomentum[FeynArts`Internal, 1], FeynArts`Index[FeynArts`Lorentz, 1]];
ampTreeP1 = eChain * polOut *
  FeynArts`FourVector[FeynArts`FourMomentum[FeynArts`Incoming, 1], FeynArts`Index[FeynArts`Lorentz, 1]];

resLong = ws1AmpSquare[ampLoopQ1, ampTreeP1, Abiss`MeanOverInitialState -> False];
expectedProp = Abiss`PropList[
  Global`KiraPropagator[Global`q1, Global`mt],
  Global`KiraPropagator[Global`q1 - Global`p1, Global`mt]
];
expectedLong = Collect[
  (chainSq / (Global`s - Global`mz^2)) * expectedProp * (
    -Abiss`SPList[Abiss`SP[Global`p1, Global`q1]] +
    ((Global`mz^2 - Global`t) / (2 * Global`mz^2)) * Abiss`SPList[Abiss`SP[Global`p3, Global`q1]]
  ),
  Abiss`PropList[__],
  Collect[#, Abiss`SPList[__], Together] &
];
diffLong = Together[(resLong - expectedLong) /. Abiss`PropList[__] -> 1 /. Abiss`SPList[x__] :> Times[x]];
If[!TrueQ[Simplify[diffLong] === 0],
  Print["FAIL: resLong mismatch: got=", resLong, " expected=", expectedLong];
  Exit[2]
];
(* Ensure SP[p3, q1] is wrapped inside Abiss`SPList so Abiss`ComputeDimRem succeeds cleanly *)
If[FreeQ[resLong, Abiss`SPList[Abiss`SP[Global`p3, Global`q1]]],
  Print["FAIL: longitudinal SP[p3, q1] not packed in Abiss`SPList: ", resLong];
  Exit[2]
];
dimRemLong = Abiss`ComputeDimRem[ws1PackAbissPair[resLong]];
If[!ListQ[dimRemLong] || Length[dimRemLong] != 3 || TrueQ[dimRemLong[[1, 2]] === 0],
  Print["FAIL: ComputeDimRem failed on resLong: ", dimRemLong];
  Exit[2]
];

(* 2. Linear axial trace (InactiveEp) contracted with massive vector polarization vanishes in 2 -> 2 *)
axTrace = FeynArts`MatrixTrace[
  FeynArts`NonCommutative[FeynArts`DiracSlash[FeynArts`FourMomentum[FeynArts`Incoming, 1]]],
  FeynArts`NonCommutative[FeynArts`DiracSlash[FeynArts`FourMomentum[FeynArts`Incoming, 2]]],
  FeynArts`NonCommutative[FeynArts`DiracSlash[FeynArts`FourMomentum[FeynArts`Internal, 1]]],
  FeynArts`NonCommutative[
    FeynArts`DiracMatrix[FeynArts`Index[FeynArts`Lorentz, 1]],
    FeynArts`ChiralityProjector[-1] - FeynArts`ChiralityProjector[1]
  ]
];
ampAxialLoop = (1 / (Global`s - Global`mz^2)) * eChain * loopDen * polOut * axTrace;
resLinEp = ws1AmpSquare[ampAxialLoop, ampTreeP1, Abiss`MeanOverInitialState -> False];
If[!TrueQ[resLinEp === 0],
  Print["FAIL: linear InactiveEp in 2->2 did not contract and drop to 0: ", resLinEp];
  Exit[2]
];

(* 3. Quadratic axial trace (InactiveEp * InactiveEp -> -Det[SP4]) across (-g + p3_mu p3_nu / mz^2) *)
ampAxialTreeQ1 = eChain * polOut * axTrace;
resQuadEp = ws1AmpSquare[ampAxialLoop, ampAxialTreeQ1, Abiss`MeanOverInitialState -> False];
If[TrueQ[resQuadEp === 0] || FreeQ[resQuadEp, Abiss`SPList[___, Abiss`SP4[Global`q1, Global`q1], ___]],
  Print["FAIL: quadratic InactiveEp * InactiveEp missing SPList[.., SP4[q1, q1], ..]: ", resQuadEp];
  Exit[2]
];
dimRemQuad = Abiss`ComputeDimRem[ws1PackAbissPair[resQuadEp]];
If[!ListQ[dimRemQuad] || Length[dimRemQuad] != 3 || TrueQ[dimRemQuad[[2, 2]] === 0],
  Print["FAIL: quadratic Ep * Ep did not yield non-zero d=6-2*eps remnant: ", dimRemQuad];
  Exit[2]
];

(* 4. Real FeynArts 1-loop + Born diagrams with massive external vector leg from SMbgfQCD_CMS_2Loop *)
gRules = ws1MakeGaugeRules[1];
bornTop = FeynArts`CreateTopologies[0, 2 -> 2];
bornIns = FeynArts`InsertFields[bornTop, prc, FeynArts`Restrictions -> {{Global`NoQuarkMixing}}];
bornAmps = (ws1ExpandGenerationSums[ws1EvalColorAlgebra[#]] &) /@
  ws1ExtractAmplitudes[FeynArts`CreateFeynAmp[bornIns, FeynArts`GaugeRules -> gRules]];
bornSqSum = Total[Flatten[Table[
  ws1AmpSquare[b1, b2, Abiss`MeanOverInitialState -> True],
  {{b1, bornAmps}}, {{b2, bornAmps}}
]]];
If[TrueQ[Together[bornSqSum] === 0],
  Print["FAIL: Born squared sum vanished"];
  Exit[2]
];

(* 5. Compound-head Conjugate[PolarizationVector][V[20], ...] + FermionChain + MetricTensor +
      Ep[p1, p2, p1 + p2 - p3, ...] multi-factor contractions (both CT1 tree & 1-loop BGF diagrams) *)
prcBGF = {{FeynArts`F[2, {{1}}], -FeynArts`F[2, {{1}}]}} -> {{FeynArts`V[20], FeynArts`S[1]}};
ws1WriteAbissInputFiles["{work_dir}", prcBGF, {{0, 0, Global`mz, Global`mh}}, {{Global`q1}}];
ws1AbissSym["ImportInput"][];
ws1ApplySpinorOrdering["ordering_ii"];
ws1EnsureKinematicsReady[];
Global`userLoopMomenta = {{Global`q1}};

faMassLow = {{
  Global`MW -> Global`mw, Global`MZ -> Global`mz, Global`MH -> Global`mh,
  Global`ME -> 0, FeynArts`ME -> 0, Global`me -> 0, Global`MM -> Global`mm, Global`ML -> Global`ml,
  Global`MU -> 0, FeynArts`MU -> 0, Global`MD -> 0, FeynArts`MD -> 0, Global`MC -> 0, FeynArts`MC -> 0,
  Global`MS -> 0, FeynArts`MS -> 0, Global`MB -> Global`mb, Global`MT -> Global`mt,
  Global`CW -> Global`cw, Global`SW -> Global`sw
}};
ws1AbissSym["SetZeroMassParticles"][{{Global`me -> 0}}];

bornBGFIns = FeynArts`InsertFields[bornTop, prcBGF, FeynArts`Restrictions -> {{Global`NoQuarkMixing}}];
bornBGFAmps = Select[
  ((ws1ExpandGenerationSums[ws1EvalColorAlgebra[#]] /. faMassLow) &) /@
    ws1ExtractAmplitudes[FeynArts`CreateFeynAmp[bornBGFIns, FeynArts`GaugeRules -> gRules]],
  !TrueQ[# === 0] && !TrueQ[ws1AmpSquare[#, #, Abiss`MeanOverInitialState -> True] === 0] &
];
If[Length[bornBGFAmps] == 0,
  Print["FAIL: empty BGF V[20] Born amplitude"];
  Exit[2]
];

ct1BGFTop = FeynArts`CreateTopologies[
  0, 2 -> 2,
  FeynArts`CTOrder -> 1,
  FeynArts`ExcludeTopologies -> {{FeynArts`Tadpoles, FeynArts`WFCorrections}}
];
ct1BGFIns = FeynArts`InsertFields[ct1BGFTop, prcBGF, FeynArts`Restrictions -> {{Global`NoQuarkMixing}}];
ct1BGFAmps = ((ws1ExpandGenerationSums[ws1EvalColorAlgebra[#]] /. faMassLow) &) /@
  ws1ExtractAmplitudes[FeynArts`CreateFeynAmp[ct1BGFIns, FeynArts`GaugeRules -> gRules]];

bosPreCalled = 0;
origBosContract = DownValues[ws1ContractBosonicLorentzPairs];
ct1BGFSum = Block[{{ws1ContractBosonicLorentzPairs = (bosPreCalled++; {{1, #}}) &}},
  Total[Table[
    If[TrueQ[aC === 0], 0, ws1AmpSquare[aC, bornBGFAmps[[1]], Abiss`MeanOverInitialState -> True]],
    {{aC, ct1BGFAmps}}
  ]]
];
DownValues[ws1ContractBosonicLorentzPairs] = origBosContract;
If[bosPreCalled != 0 || TrueQ[Together[ct1BGFSum] === 0],
  Print["FAIL: BGF V[20] CT1 multi-factor contraction failed! bosPreCalled=", bosPreCalled, " sum=", ct1BGFSum];
  Exit[2]
];

(* Multi-factor 1-loop BGF V[20] amplitude with FermionChain + MetricTensor + derivative FourVector + Ep *)
chiralChainV20 = FeynArts`FermionChain[
  FeynArts`DiracSpinor[-FeynArts`FourMomentum[FeynArts`Incoming, 2], 0],
  I * Global`EL * (1/2 - Global`cw^2) / (Global`cw * Global`sw) *
    FeynArts`NonCommutative[FeynArts`DiracMatrix[FeynArts`Index[FeynArts`Lorentz, 3]], FeynArts`ChiralityProjector[-1]] +
  I * Global`EL * Global`sw / Global`cw *
    FeynArts`NonCommutative[FeynArts`DiracMatrix[FeynArts`Index[FeynArts`Lorentz, 3]], FeynArts`ChiralityProjector[1]],
  FeynArts`DiracSpinor[FeynArts`FourMomentum[FeynArts`Incoming, 1], 0]
];
polOutV20 = Conjugate[FeynArts`PolarizationVector][
  FeynArts`V[20],
  FeynArts`FourMomentum[FeynArts`Outgoing, 1],
  FeynArts`Index[FeynArts`Lorentz, 1]
];
ampMulti1LV20 = chiralChainV20 * loopDen * polOutV20 *
  FeynArts`MetricTensor[FeynArts`Index[FeynArts`Lorentz, 2], FeynArts`Index[FeynArts`Lorentz, 3]] *
  (FeynArts`FourVector[FeynArts`FourMomentum[FeynArts`Internal, 1], FeynArts`Index[FeynArts`Lorentz, 2]] +
   FeynArts`FourVector[-FeynArts`FourMomentum[FeynArts`Outgoing, 1] - FeynArts`FourMomentum[FeynArts`Outgoing, 2],
                       FeynArts`Index[FeynArts`Lorentz, 2]]) *
  (FeynArts`FourVector[-FeynArts`FourMomentum[FeynArts`Outgoing, 2], FeynArts`Index[FeynArts`Lorentz, 1]] +
   FeynArts`FourVector[FeynArts`FourMomentum[FeynArts`Internal, 1], FeynArts`Index[FeynArts`Lorentz, 1]]);

resMulti1LV20 = ws1AmpSquare[ampMulti1LV20, bornBGFAmps[[1]], Abiss`MeanOverInitialState -> True];
If[TrueQ[resMulti1LV20 === 0] || FreeQ[resMulti1LV20, Abiss`SPList[___, Abiss`SP[Global`p3, Global`q1], ___]],
  Print["FAIL: multi-factor V[20] 1-loop contraction missing SPList[.., SP[p3, q1], ..]: ", resMulti1LV20];
  Exit[2]
];
dimRemV20 = Abiss`ComputeDimRem[ws1PackAbissPair[resMulti1LV20]];
If[!ListQ[dimRemV20] || Length[dimRemV20] != 3 || TrueQ[dimRemV20[[1, 2]] === 0],
  Print["FAIL: ComputeDimRem failed on multi-factor V[20] 1-loop output: ", dimRemV20];
  Exit[2]
];

Print["PASS_POL_CONTRACTION"];
Exit[0];
""",
        encoding="utf-8",
    )
    res = confined_wolfram(script, job="ws1-pol-lorentz-native")
    assert res["exit_code"] == 0, f"Native Wolfram test failed: {res}"


def test_native_has_pol_false_unchanged_and_fail_closed_exit_guard(
    tmp_path: Path, confined_wolfram
) -> None:
    """Verify hasPol == False output is 100% unchanged and exit assertion hard-fails on every forbidden leak."""
    work_dir = tmp_path / "abiss_ferm_work"
    work_dir.mkdir(parents=True, exist_ok=True)
    script = tmp_path / "verify_haspol_false_and_guard.wls"
    script.write_text(
        f"""
Get["{WS1_COMMON_WL}"];
prcF = {{FeynArts`F[2, {{1}}], -FeynArts`F[2, {{1}}]}} -> {{FeynArts`F[4, {{3}}], -FeynArts`F[4, {{3}}]}};
loadRes = ws1LoadRuntimeAndModel[
  "{OCEANN_ABISS_M}",
  "{CLEAN_MODEL_MOD}",
  "{CLEAN_GENERIC_GEN}",
  "{work_dir}",
  "complex_mass_scheme"
];
If[loadRes === $Failed, Print["FAIL: loadRes"]; Exit[2]];
ws1WriteAbissInputFiles["{work_dir}", prcF, {{0, 0, Global`mb, Global`mb}}, {{Global`q1}}];
ws1AbissSym["ImportInput"][];
ws1ApplySpinorOrdering["ordering_ii"];
ws1EnsureKinematicsReady[];
Global`userLoopMomenta = {{Global`q1}};

(* 1. Verify hasPol == False never invokes ws1ContractPolAndLorentz or ws1FinalizePolAmpSquare
      and matches bit-for-bit across real all-fermion Born and 1-loop QCD/EW diagrams *)
polCalled = 0;
gRules = ws1MakeGaugeRules[1];
bornIns = FeynArts`InsertFields[
  FeynArts`CreateTopologies[0, 2 -> 2],
  prcF,
  FeynArts`Restrictions -> {{Global`NoQuarkMixing}}
];
bornAmps = Select[
  (ws1ExpandGenerationSums[ws1EvalColorAlgebra[#]] &) /@
    ws1ExtractAmplitudes[FeynArts`CreateFeynAmp[bornIns, FeynArts`GaugeRules -> gRules]],
  !TrueQ[# === 0] &
];
loop1Ins = FeynArts`InsertFields[
  FeynArts`CreateTopologies[1, 2 -> 2, FeynArts`ExcludeTopologies -> {{FeynArts`Tadpoles, FeynArts`WFCorrections}}],
  prcF,
  FeynArts`Restrictions -> {{Global`NoQuarkMixing}}
];
loop1Amps = Take[
  Select[
    (ws1ExpandGenerationSums[ws1EvalColorAlgebra[#]] &) /@
      ws1ExtractAmplitudes[FeynArts`CreateFeynAmp[loop1Ins, FeynArts`GaugeRules -> gRules]],
    !TrueQ[# === 0] && !FreeQ[#, s_Symbol /; SymbolName[Unevaluated[s]] === "GS"] &
  ],
  UpTo[4]
];
If[Length[bornAmps] == 0 || Length[loop1Amps] == 0,
  Print["FAIL: empty all-fermion test amplitudes"];
  Exit[2]
];

origContract = DownValues[ws1ContractPolAndLorentz];
origFinalize = DownValues[ws1FinalizePolAmpSquare];
refVals = Flatten[Table[
  Block[{{ws1ContractPolAndLorentz = (polCalled++; #) &, ws1FinalizePolAmpSquare = (polCalled++; #) &,
          ws1AssertAmpSquareClean = Identity}},
    ws1AmpSquare[a1, b1, Abiss`MeanOverInitialState -> True]
  ],
  {{a1, Join[Take[bornAmps, UpTo[2]], loop1Amps]}},
  {{b1, Take[bornAmps, UpTo[2]]}}
]];
DownValues[ws1ContractPolAndLorentz] = origContract;
DownValues[ws1FinalizePolAmpSquare] = origFinalize;

curVals = Flatten[Table[
  ws1AmpSquare[a1, b1, Abiss`MeanOverInitialState -> True],
  {{a1, Join[Take[bornAmps, UpTo[2]], loop1Amps]}},
  {{b1, Take[bornAmps, UpTo[2]]}}
]];

If[polCalled != 0 || !(curVals === refVals),
  Print["FAIL: hasPol==False path altered! polCalled=", polCalled];
  Exit[2]
];

(* 2. Verify fail-closed exit assertion rejects every forbidden residual artifact with Exit[2] *)
badSamples = {{
  1 + Abiss`Private`LorentzStructure[Abiss`SP[Global`p1, Global`p2]],
  Global`PolarizationVector[Global`V[2], Global`p3, {{Global`Lor1}}],
  Abiss`Private`InactiveSP[Global`p1, Global`p3],
  Abiss`Private`InactiveSP4[Global`q1, Global`q1],
  Abiss`Private`InactiveEp[Global`p1, Global`p2, Global`p3, Global`q1],
  Abiss`SP[Global`q1, {{Global`Lor1}}],
  Abiss`SP[Global`p3, {{Global`newLor2}}],
  Global`cScalar * {{Global`Lor3}}
}};
Do[
  caught = Block[{{Exit = (Throw[#, "ws1GuardExit"] &), Print = (Null &)}},
    Catch[ws1AssertAmpSquareClean[badExpr], "ws1GuardExit"]
  ];
  If[caught =!= 2,
    Print["FAIL: ws1AssertAmpSquareClean did not fail-closed with Exit[2] on: ", badExpr, " got: ", caught];
    Exit[2]
  ],
  {{badExpr, badSamples}}
];

Print["PASS_HASPOL_FALSE_AND_GUARD"];
Exit[0];
""",
        encoding="utf-8",
    )
    res = confined_wolfram(script, job="ws1-haspol-false-and-guard")
    assert res["exit_code"] == 0, f"Native Wolfram guard test failed: {res}"

    # Also verify genuine process-level non-zero exit code 2 when an uncontracted artifact reaches ws1AssertAmpSquareClean
    fail_script = tmp_path / "verify_process_exit2.wls"
    fail_script.write_text(
        f'Get["{WS1_COMMON_WL}"];\nws1AssertAmpSquareClean[Abiss`Private`InactiveEp[p1, p2, p3, q1]];\nExit[0];\n',
        encoding="utf-8",
    )
    fail_res = confined_wolfram(fail_script, job="ws1-fail-closed-proc-exit2")
    assert fail_res["exit_code"] == 2, f"Expected process exit_code == 2, got: {fail_res}"
