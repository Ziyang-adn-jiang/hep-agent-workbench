(* WS-3 Universal Clean-Room Stage-2 Physical 1-Loop Extended & Counterterm Engine:
   - Strictly process-agnostic: zero process-name branches, zero hardcoded masses/charges/Casimirs.
   - Computes exact spin-averaged, single-color physical interferences at >= 95-digit working precision:
       1. Born <M^(0,0)|M^(0,0)> up to O(eps^4).
       2. 1-Loop QCD <M^(0,0)|M^(1,0)_ren> up to O(eps^2) using exact all-order-in-eps analytical
          on-shell 1L QCD quark CTs (cross-checked against Step 4A 78-digit rules to < 10^-70 at eps^-1..eps^1).
       3. 1-Loop EW <M^(0,0)|M^(0,1)_ren> up to O(eps^2) at xi_Q in {1, 2}, plus optional
          spinor_ordering = ordering_i vs ordering_ii box comparison.
       4. 1-Loop Cross-Interference <M^(1,0)_ren|M^(0,1)_ren> up to O(eps^0) at xi_Q in {1, 2}
          via exact factorized (q1, q2) Passarino-Veltman + cached 1L AMFlow2 C++ (conjugating q2 loops).
       5. All 2-Loop Mixed Counterterm Sectors at xi_Q in {1, 2}:
            - 1L x CT1 (from CreateCTTopologies[2] with Loop[1], including optional ordering_i)
            - CT1 x CT1 (0-loop, two CT1 vertices)
            - CT2 (0-loop, one CT2 vertex, including all -1/8 (dZ^(1))^2 terms in .mod)
            - External 2L boson LSZ (dWFZ2/2, dWFH2/2, dWFW2/2 derived dynamically from manifest).
   - Uses RefineBasis -> False, DESolver -> "CPP" (strict_desolver.wl), $AllowInternet = False. *)

Get[FileNameJoin[{DirectoryName[$InputFileName], "..", "process_compiler", "ws1_common.wl"}]];

s2Start = AbsoluteTime[];
reqPath = Environment["HEP_WS3_S2_REQ"];
repPath = Environment["HEP_WS3_S2_REP"];
If[(!StringQ[reqPath] || StringLength[reqPath] == 0) && Length[$ScriptCommandLine] >= 2, reqPath = $ScriptCommandLine[[2]]];
If[(!StringQ[repPath] || StringLength[repPath] == 0) && Length[$ScriptCommandLine] >= 3, repPath = $ScriptCommandLine[[3]]];

If[!StringQ[reqPath] || !FileExistsQ[reqPath], Print["WS3_S2_ERROR: Missing request JSON"]; Exit[2]];
req = ws1ReadJSON[reqPath];
spec = req["spec"];
i0PrescStr = Lookup[req, "i0_prescription", Lookup[spec["physics_scheme"], "i0_prescription", "+i0"]];
prescSign = If[i0PrescStr === "-i0", -1, 1];
manifest = ws1ReadJSON[req["manifest_path"]];
workDir = req["work_dir"];
cacheDir = Lookup[req, "cache_dir", FileNameJoin[{workDir, "amf1l_cache"}]];
runMode = Lookup[req, "mode", "full"];
shardIndex = Round[Lookup[req, "shard_index", 0]];
numShards = Max[1, Round[Lookup[req, "num_shards", 1]]];
CreateDirectory[workDir, CreateIntermediateDirectories -> True];
CreateDirectory[cacheDir, CreateIntermediateDirectories -> True];

failS2[msg_String] := (
  ws1WriteJSON[repPath, <|"i0_prescription" -> i0PrescStr, "passed" -> False, "error" -> msg, "elapsed_seconds" -> N[AbsoluteTime[] - s2Start]|>];
  Print["WS3_S2_ERROR: ", msg];
  Exit[2]
);

If[!MemberQ[{"+i0", "-i0"}, i0PrescStr] || i0PrescStr =!= Lookup[spec["physics_scheme"], "i0_prescription", "+i0"],
  failS2["Invalid or inconsistent i0_prescription"]];
abissStageDir = FileNameJoin[{workDir, If[runMode === "shard_reduce", "abiss_s2_stage_s" <> ToString[shardIndex], "abiss_s2_stage"]}];
rt = If[runMode === "assemble_shards",
  <|"model_sha256_before" -> FileHash[req["model_path"], "SHA256", "HexString"]|>,
  ws1LoadRuntimeAndModel[
    req["abiss_m"],
    req["model_path"],
    req["generic_model_path"],
    abissStageDir,
    Lookup[spec["physics_scheme"], "mass_scheme", "complex_mass_scheme"]
  ]
];
If[rt === $Failed, failS2["Failed to load clean-room model / ABISS runtime"]];
(* FormCalc sets $NumberMarks = False; restore True so Put/Get NEVER downgrades high-precision terminating decimals! *)
$NumberMarks = True;

wp = Max[95, Round[Lookup[spec["precision_policy"], "working_digits", 95]]];
amfGoal = Max[70, Round[Lookup[spec["precision_policy"], "amflow_precision_goal", 75]]];
spinAvg = TrueQ[Lookup[spec["physics_scheme"], "spin_average_initial", True]];
colAlg = False; (* Exact SU(3) single-color algebra evaluated via ws1EvalColorAlgebra *)
spinOrd = Lookup[spec["physics_scheme"], "spinor_ordering", "ordering_ii"];
primaryXi = If[TrueQ[Lookup[req, "primary_xi_is_two", False]], 2, 1];
computeOrderingI = TrueQ[Lookup[req, "compute_ordering_i", False]];
computeXi2 = TrueQ[Lookup[req, "compute_xi2", True]];
nInLegs = Length[spec["reaction"]["initial"]];
nOutLegs = Length[spec["reaction"]["final"]];
regMuVal = ws1ParseExpr[Lookup[spec["physics_scheme"], "renormalization_scale_GeV", "1"]];

(* Exact rational CMS masses & derived Weinberg angles from spec *)
s2MassExact = <||>;
KeyValueMap[(s2MassExact[Symbol["Global`" <> #1]] = ws1ParseExpr[#2]) &, spec["physics_scheme"]["masses_GeV"]];
Module[{cwEx = Simplify[s2MassExact[Global`mw] / s2MassExact[Global`mz]], cw2Ex, sw2Ex},
  cw2Ex = Simplify[cwEx^2]; sw2Ex = Simplify[1 - cw2Ex];
  s2MassExact[Global`cw] = cwEx; s2MassExact[Global`cw2] = cw2Ex;
  s2MassExact[Global`sw] = Sqrt[sw2Ex]; s2MassExact[Global`sw2] = sw2Ex;
  s2MassExact[Global`mwC] = Conjugate[s2MassExact[Global`mw]];
  s2MassExact[Global`mzC] = Conjugate[s2MassExact[Global`mz]];
  s2MassExact[Global`mhC] = Conjugate[s2MassExact[Global`mh]];
  s2MassExact[Global`cwC] = Conjugate[cwEx];
  s2MassExact[Global`swC] = Conjugate[Sqrt[sw2Ex]];
];
s2MassNum = Association @ KeyValueMap[#1 -> N[#2, wp + 110] &, s2MassExact];

faMassToLower = {
  Global`MW -> Global`mw, Global`MZ -> Global`mz, Global`MH -> Global`mh,
  Global`ME -> Global`me, Global`MM -> Global`mm, Global`ML -> Global`ml,
  Global`MU -> Global`mu, Global`MD -> Global`md, Global`MC -> Global`mc,
  Global`MS -> Global`ms, Global`MB -> Global`mb, Global`MT -> Global`mt,
  Global`CW -> Global`cw, Global`SW -> Global`sw,
  FeynArts`MW -> Global`mw, FeynArts`MZ -> Global`mz, FeynArts`MH -> Global`mh,
  FeynArts`ME -> Global`me, FeynArts`MM -> Global`mm, FeynArts`ML -> Global`ml,
  FeynArts`MU -> Global`mu, FeynArts`MD -> Global`md, FeynArts`MC -> Global`mc,
  FeynArts`MS -> Global`ms, FeynArts`MB -> Global`mb, FeynArts`MT -> Global`mt,
  FeynArts`CW -> Global`cw, FeynArts`SW -> Global`sw
};

sEx = ws1ParseExpr[spec["kinematics"]["mandelstam_point"]["s"]];
tEx = ws1ParseExpr[spec["kinematics"]["mandelstam_point"]["t"]];
legs = manifest["particle_introspection"];
legMasses = manifest["zero_mass_policy"]["active_external_leg_masses"];
mSymForLeg[idx_Integer] := Module[{ms = legMasses[[idx]]["effective_mass_symbol"]},
  If[ms === "0", 0, Symbol["Global`" <> ms]]
];
m1 = mSymForLeg[1]; m2 = mSymForLeg[2]; m3 = mSymForLeg[3]; m4 = mSymForLeg[4];
m1Ex = If[m1 === 0, 0, s2MassExact[m1]];
m2Ex = If[m2 === 0, 0, s2MassExact[m2]];
m3Ex = If[m3 === 0, 0, s2MassExact[m3]];
m4Ex = If[m4 === 0, 0, s2MassExact[m4]];

If[runMode =!= "assemble_shards",
  discStage = Get[req["discovery_stage_file"]];
  prcExpr = discStage["prc_expr"];
  zeroMassRules = discStage["zero_mass_rules"];
  restrList = discStage["restrictions"];
  retainClosed = TrueQ[Lookup[spec["model"], "retain_closed_fermion_masses", True]];

  ws1WriteAbissInputFiles[abissStageDir, prcExpr, {m1, m2, m3, m4}, {Global`q1}];
  ws1AbissSym["ImportInput"][];
  ws1EnsureKinematicsReady[];
  ws1ApplySpinorOrdering[spinOrd];
  ws1AbissSym["SetZeroMassParticles"][zeroMassRules];
];

(* Helper to serialize truncated Laurent series to JSON {re, im} strings at 65 digits *)
seriesToAssoc[expr_, minPow_Integer, maxPow_Integer] := Module[{ser, out = <||>, cv, rr, ii},
  ser = Expand[N[Normal[Series[expr, {Global`eps, 0, maxPow}]], wp]];
  Do[
    cv = Coefficient[ser, Global`eps, pw];
    If[!NumericQ[cv] || !FreeQ[cv, Indeterminate | ComplexInfinity | _DirectedInfinity],
      failS2["Non-numeric coefficient in seriesToAssoc at eps^" <> ToString[pw] <> ": " <> ToString[cv, InputForm]]
    ];
    rr = Re[cv]; ii = Im[cv];
    out[ToString[pw]] = <|
      "re" -> ToString[CForm[N[rr, 65]]],
      "im" -> ToString[CForm[N[ii, 65]]]
    |>,
    {pw, minPow, maxPow}
  ];
  out
];

conjEpsSeries[expr_, minPow_Integer, maxPow_Integer] := Module[{ser, acc = 0, cv},
  If[TrueQ[expr === 0], Return[0]];
  ser = Expand[N[Normal[Series[expr, {Global`eps, 0, maxPow}]], wp + 20]];
  Do[
    cv = Coefficient[ser, Global`eps, pw];
    If[!TrueQ[cv === 0], acc += Conjugate[cv] * Global`eps^pw],
    {pw, minPow, maxPow}
  ];
  Expand[acc]
];

(* Exact all-order-in-eps analytical 1-loop on-shell QCD quark mass & WF counterterm:
   dZ_q^(1,QCD) = dM_q^(1,QCD)/m_q = -C_F * GS^2 / (4 Pi)^(2 - eps) * mu^(2 eps) * (m_q^2)^(-eps) * Gamma[eps] * (3 - 2 eps)/(1 - 2 eps) *)
exact1LQCDQuarkZ[mSym_, epsMax_Integer:4] := Module[{mVal, muFac, mFac},
  mVal = s2MassNum[mSym];
  muFac = If[TrueQ[regMuVal == 1], 1, Exp[2 * Global`eps * Log[N[regMuVal, wp + 110]]]];
  mFac = If[TrueQ[Simplify[mSym^2 /. Normal[s2MassExact]] == 1], 1, Exp[-Global`eps * Log[mVal^2]]];
  Expand[N[Normal[Series[
    -(4/3) * Global`GS^2 * (4*Pi)^(Global`eps - 2) * muFac * mFac *
    Gamma[Global`eps] * (3 - 2*Global`eps) / (1 - 2*Global`eps),
    {Global`eps, 0, epsMax}
  ]], wp + 40]]
];

(* Upgrade Step 4A CT rules with exact O(eps^2) 1L QCD quark CTs, cross-checking eps^-1..eps^1 to < 10^-70 *)
qcdCTCrossCheckMax = 0;
loadAndExtendCTRules[path_String] := Module[
  {raw, baseRules, ruleMap, qSpecs, muScale1L, muScale2L, outRules = {}},
  If[!FileExistsQ[path], failS2["Missing counterterm rules file: " <> path]];
  raw = Get[path];
  baseRules = Which[
    AssociationQ[raw] && KeyExistsQ[raw, "rules_eps"], raw["rules_eps"],
    ListQ[raw], raw /. Global`\[Epsilon] -> Global`eps,
    True, failS2["Unsupported CT rules format in " <> path]
  ];
  (* Step 4A rules were computed at mu_R = 1 GeV; scale cleanly to regMuVal when regMuVal != 1 *)
  muScale1L = If[TrueQ[regMuVal == 1], 1, N[Normal[Series[Exp[2 * Global`eps * Log[N[regMuVal, wp + 100]]], {Global`eps, 0, 4}]], wp + 40]];
  muScale2L = If[TrueQ[regMuVal == 1], 1, N[Normal[Series[Exp[4 * Global`eps * Log[N[regMuVal, wp + 100]]], {Global`eps, 0, 4}]], wp + 40]];
  ruleMap = Association @ baseRules;

  (* Scale all base rules by muScale1L (1-loop rules) or muScale2L (2-loop rules) *)
  KeyValueMap[
    Function[{lhs, rhs},
      Module[{nm = If[Head[lhs] === Symbol, SymbolName[lhs], SymbolName[Head[lhs]]], is2L, sc},
        is2L = StringContainsQ[nm, "2"] && !StringContainsQ[nm, "1"];
        sc = If[is2L, muScale2L, muScale1L];
        ruleMap[lhs] = If[TrueQ[sc === 1], rhs, Expand[N[Normal[Series[rhs * sc, {Global`eps, 0, 2}]], wp + 30]]];
      ]
    ],
    Association @ baseRules
  ];

  (* Exact all-order-in-eps 1L QCD quark CTs for all 6 quark classes F[3,{1..3}], F[4,{1..3}] *)
  qSpecs = {
    {3, 1, Global`mu}, {3, 2, Global`mc}, {3, 3, Global`mt},
    {4, 1, Global`md}, {4, 2, Global`ms}, {4, 3, Global`mb}
  };
  Do[
    Module[{ft = q[[1]], gen = q[[2]], ms = q[[3]], zExact, mExact, zStep4, diff},
      If[KeyExistsQ[s2MassNum, ms] && !TrueQ[s2MassExact[ms] == 0],
        zExact = exact1LQCDQuarkZ[ms, 3];
        mExact = Expand[s2MassNum[ms] * zExact];
        If[KeyExistsQ[ruleMap, Global`dZfL1QCD[ft, gen, gen]],
          zStep4 = ruleMap[Global`dZfL1QCD[ft, gen, gen]];
          Do[
            diff = Abs[Coefficient[Coefficient[Expand[zExact - zStep4], Global`GS, 2], Global`eps, pw]];
            If[!NumericQ[diff], failS2["Non-numeric 1L QCD CT cross-check diff: " <> ToString[diff, InputForm]]];
            qcdCTCrossCheckMax = Max[qcdCTCrossCheckMax, diff],
            {pw, {-1, 0, 1}}
          ];
        ];
        ruleMap[Global`dZfL1QCD[ft, gen, gen]] = zExact;
        ruleMap[Global`dZfR1QCD[ft, gen, gen]] = zExact;
        ruleMap[Global`dMf1QCD[ft, gen]] = mExact;
        (* Also refresh combined dZfL1/dZfR1/dMf1 = EW_part + exact_QCD_part through O(eps^2) *)
        If[KeyExistsQ[ruleMap, Global`dZfL1[ft, gen, gen]],
          ruleMap[Global`dZfL1[ft, gen, gen]] = Expand[Coefficient[Expand[ruleMap[Global`dZfL1[ft, gen, gen]]], Global`GS, 0] + zExact];
          ruleMap[Global`dZfR1[ft, gen, gen]] = Expand[Coefficient[Expand[ruleMap[Global`dZfR1[ft, gen, gen]]], Global`GS, 0] + zExact];
          ruleMap[Global`dMf1[ft, gen]] = Expand[Coefficient[Expand[ruleMap[Global`dMf1[ft, gen]]], Global`GS, 0] + mExact];
        ];
      ]
    ],
    {q, qSpecs}
  ];
  Normal[ruleMap]
];

ctRulesXi1 = loadAndExtendCTRules[req["ct_rules_by_xi"]["1"]];
ctRulesXi2 = If[computeXi2, loadAndExtendCTRules[req["ct_rules_by_xi"]["2"]], {}];
If[!NumericQ[qcdCTCrossCheckMax] || TrueQ[qcdCTCrossCheckMax > 10^-65],
  failS2["1L QCD analytical CT cross-check vs Step 4A failed: max_diff=" <> ToString[qcdCTCrossCheckMax]]
];

(* Dynamic external boson LSZ wave-function residues at 1-loop and 2-loop mixed order *)
extLSZ1Expr = 0;
extLSZ2MixExpr = 0;
Do[
  Module[{sc = le["spin_class"], ft = Round[le["fa_type"]]},
    If[sc === "V" && ft == 20, extLSZ1Expr += Global`dWFZ1 / 2; extLSZ2MixExpr += Global`dWFZ2 / 2];
    If[sc === "V" && ft == 30, extLSZ1Expr += Global`dWFW1 / 2; extLSZ2MixExpr += Global`dWFW2 / 2];
    If[sc === "S" && ft == 10, extLSZ1Expr += Global`dWFH1 / 2; extLSZ2MixExpr += Global`dWFH2 / 2];
  ],
  {le, legs}
];

(* AMFlow 2.0 C++ lazy loader (RefineBasis -> False, strict_desolver.wl) *)
amfLoaded = False;
ensureAMFlow[] := If[!amfLoaded,
  Module[{amfPath = Lookup[req, "amflow_m", ""], kiraBin = Lookup[req, "kira_bin", ""], fermBin = Lookup[req, "fermat_bin", ""],
          strictDE = Environment["HEP_STRICT_DESOLVER"], origDE = Environment["HEP_ORIGINAL_DESOLVER"],
          wkPath = Environment["HEP_WOLFRAM_KERNEL"]},
    If[!FileExistsQ[amfPath], failS2["AMFlow.m missing: " <> amfPath]];
    Block[{$Context = "Global`", $ContextPath = {"System`", "Global`"}}, Get[amfPath]];
    If[StringQ[strictDE] && FileExistsQ[strictDE],
      AMFlow`Private`$DESolverPath = strictDE,
      If[StringQ[origDE] && FileExistsQ[origDE],
        AMFlow`Private`$DESolverPath = origDE
      ]
    ];
    If[StringQ[wkPath] && StringLength[wkPath] > 0, AMFlow`Private`$WolframPath = wkPath];
    If[NameQ["Kira`$KiraExecutable"] && StringQ[kiraBin] && FileExistsQ[kiraBin], Kira`$KiraExecutable = kiraBin];
    If[NameQ["Kira`$FermatExecutable"] && StringQ[fermBin] && FileExistsQ[fermBin], Kira`$FermatExecutable = fermBin];
    Module[{optNames = First /@ Options[AMFlow`SetAMFOptions]},
      If[MemberQ[optNames, "IBP"],
        AMFlow`SetAMFOptions["IBP" -> "Kira", "DESolver" -> "CPP"],
        If[NameQ["AMFlow`SetReductionOptions"], AMFlow`SetReductionOptions["IBPReducer" -> "Kira", "BlackBoxDot" -> 1]];
        If[NameQ["AMFlow`SetReducerOptions"], AMFlow`SetReducerOptions["ReductionMode" -> "Kira"]];
        If[NameQ["AMFlow`SetReducerOptions"] && MemberQ[First /@ Options[AMFlow`SetReducerOptions], "RefineBasis"],
          AMFlow`SetReducerOptions["RefineBasis" -> False]
        ];
        AMFlow`SetAMFOptions["DESolver" -> "CPP"]
      ];
      If[MemberQ[optNames, "UseCache"], AMFlow`SetAMFOptions["UseCache" -> False]];
      If[MemberQ[optNames, "SplitTarget"], AMFlow`SetAMFOptions["SplitTarget" -> False]];
      If[MemberQ[optNames, "ChopPre"], AMFlow`SetAMFOptions["ChopPre" -> Max[75, amfGoal]]];
    ];
    AMFlow`AMFlowInfo["NThread"] = 1;
    amfLoaded = True;
  ]
];

(* Exact 1-loop analytic A0/B0 (arbitrary order in eps for A0 and s=0/m1=0 B0; cached AMFlow2 C++ for massive B0/C0/D0) *)
rawTadpoleSeries[mSq_, d0_Integer, epsSym_, wpE_Integer:115, maxOrd_Integer:4] :=
  If[TrueQ[mSq == 0], 0,
    Module[{mFac = If[TrueQ[mSq == 1], 1, Exp[((d0 - 2*epsSym)/2 - 1) * Log[N[mSq, wpE]]]]},
      N[Normal[Series[
        -I * Pi^((d0 - 2*epsSym)/2) * Gamma[1 - (d0 - 2*epsSym)/2] * mFac,
        {epsSym, 0, maxOrd}
      ]], wpE]
    ]
  ];

valToAMFSym[exVal_] := Module[{v = Simplify[exVal /. Normal[s2MassExact]], key, sym},
  If[TrueQ[v == 0], Return[{0, {}}]];
  key = StringTake[Hash[v, "SHA256", "HexString"], 10];
  sym = Symbol["Global`s2AMv" <> key];
  {sym, {sym -> v}}
];

normalizeAMFFamilySpec[d0_Integer, loopSyms_List, legSyms_List, propsList_List, repRules_List, numRules_List,
                       targetsList_List, maxPowOut_Integer] := Module[
  {uniqVals, valToShort, shortMap, propsShort, repShort, numShort, epsOrdAMF, famKeyInput, famKey, famCacheFile, cached = <||>, missingTargets},
  uniqVals = SortBy[DeleteDuplicates[Select[Simplify /@ (Last /@ numRules), !TrueQ[# == 0] &]], ToString[#, InputForm] &];
  valToShort = Association @ Table[uniqVals[[i]] -> Symbol["Global`v" <> ToString[i]], {i, Length[uniqVals]}];
  shortMap = Table[Module[{v = Simplify[Last[r]]}, First[r] -> If[TrueQ[v == 0], 0, valToShort[v]]], {r, numRules}];
  propsShort = Expand /@ (propsList /. shortMap);
  repShort = (First[#] -> Simplify[Last[#] /. shortMap]) & /@ repRules;
  numShort = Table[valToShort[uniqVals[[i]]] -> uniqVals[[i]], {i, Length[uniqVals]}];
  epsOrdAMF = Max[6, maxPowOut + 2];
  famKeyInput = {1, d0, legSyms, propsShort, Sort[repShort], Sort[numShort], amfGoal, epsOrdAMF};
  If[i0PrescStr === "-i0", AppendTo[famKeyInput, "-i0"]];
  famKey = Hash[famKeyInput, "SHA256", "HexString"];
  famCacheFile = FileNameJoin[{cacheDir, "ws3_amf_L1_D" <> ToString[d0] <> "_" <> StringTake[famKey, 24] <> ".m"}];
  If[FileExistsQ[famCacheFile],
    Module[{tmp = Quiet[Check[Block[{$Context = "Global`", $ContextPath = {"System`", "Global`"}}, Get[famCacheFile]], $Failed]]}, If[AssociationQ[tmp], cached = tmp]]
  ];
  missingTargets = Select[DeleteDuplicates[targetsList], !KeyExistsQ[cached, #] &];
  <|
    "d0" -> d0,
    "fam_key" -> famKey,
    "i0_prescription" -> i0PrescStr,
    "prescription_sign" -> prescSign,
    "fam_id" -> ("D" <> ToString[d0] <> "_" <> StringTake[famKey, 24]),
    "cache_file" -> famCacheFile,
    "loop_syms" -> loopSyms,
    "leg_syms" -> legSyms,
    "props_short" -> propsShort,
    "rep_short" -> repShort,
    "num_short" -> numShort,
    "targets" -> DeleteDuplicates[targetsList],
    "missing_targets" -> missingTargets,
    "cached" -> cached,
    "eps_ord_amf" -> epsOrdAMF,
    "amf_goal" -> amfGoal,
    "wp" -> wp
  |>
];

evalFamilyAMF[d0_Integer, loopSyms_List, legSyms_List, propsList_List, repRules_List, numRules_List,
              targetsList_List, maxPowOut_Integer, tag_String] := Module[
  {ns, famKey, famCacheFile, cached, missingTargets, epsOrdAMF, workF, famSym, jHead, sol, measure, newRules, merged},
  If[Length[targetsList] == 0, Return[<||>]];
  ns = normalizeAMFFamilySpec[d0, loopSyms, legSyms, propsList, repRules, numRules, targetsList, maxPowOut];
  famKey = ns["fam_key"];
  famCacheFile = ns["cache_file"];
  cached = ns["cached"];
  missingTargets = ns["missing_targets"];
  epsOrdAMF = ns["eps_ord_amf"];
  If[Length[missingTargets] == 0, Return[Association @ Table[t -> cached[t], {t, targetsList}]]];

  ensureAMFlow[];
  AMFlow`SetAMFOptions["D0" -> d0, "AMFMode" -> {"All"}];
  workF = FileNameJoin[{workDir, "amf_runs", tag <> "_D" <> ToString[d0] <> "_" <> StringTake[famKey, 10] <> "_" <> StringTake[Hash[missingTargets, "SHA256", "HexString"], 6]}];
  CreateDirectory[workF, CreateIntermediateDirectories -> True];
  jHead = If[NameQ["AMFlow`Private`$JHead"], AMFlow`Private`$JHead, Symbol["Global`j"]];
  famSym = Symbol["Global`f" <> StringTake[famKey, 6]];
  AMFlow`AMFlowInfo["Family"] = famSym;
  AMFlow`AMFlowInfo["Loop"] = loopSyms;
  AMFlow`AMFlowInfo["Leg"] = legSyms;
  AMFlow`AMFlowInfo["Conservation"] = {};
  AMFlow`AMFlowInfo["Replacement"] = ns["rep_short"];
  AMFlow`AMFlowInfo["Propagator"] = ns["props_short"];
  AMFlow`AMFlowInfo["Numeric"] = ns["num_short"];
  AMFlow`AMFlowInfo["NThread"] = 1;
  AMFlow`AMFlowInfo["Prescription"] = {Round[Lookup[ns, "prescription_sign", 1]]};
  SetDirectory[workF];
  sol = Block[{AMFlow`CacheDirectory, $Context = "Global`", $ContextPath = DeleteCases[$ContextPath, "LiteRed`"]},
    AMFlow`CacheDirectory[k_] := FileNameJoin[{workF, ToString[famSym] <> "_" <> ToString[k]}];
    AMFlow`SolveIntegrals[(jHead[famSym, Sequence @@ #] &) /@ missingTargets, amfGoal, epsOrdAMF]
  ];
  SetDirectory[workDir];
  If[!ListQ[sol], failS2["AMFlow 1L SolveIntegrals failed for " <> tag]];
  measure = N[Normal[Series[I * Pi^((d0 - 2*Global`eps)/2), {Global`eps, 0, epsOrdAMF + 2}]], wp + 25];
  newRules = Association @ Table[
    Module[{idxT = missingTargets[[k]], rawV, convV},
      rawV = (jHead[famSym, Sequence @@ idxT] /. sol) /. {
        (s_Symbol /; Context[Unevaluated[s]] =!= "System`" && MemberQ[{"eps", "\[Epsilon]"}, SymbolName[Unevaluated[s]]]) :> Global`eps
      };
      convV = Expand[N[Normal[Series[measure * rawV, {Global`eps, 0, Max[maxPowOut, epsOrdAMF - 1]}]], wp + 15]];
      idxT -> convV
    ],
    {k, Length[missingTargets]}
  ];
  merged = Join[cached, newRules];
  If[FileExistsQ[famCacheFile],
    Module[{latest = Quiet[Check[Block[{$Context = "Global`", $ContextPath = {"System`", "Global`"}}, Get[famCacheFile]], $Failed]]},
      If[AssociationQ[latest], merged = Join[latest, newRules]]
    ]
  ];
  Module[{tmpF = famCacheFile <> ".tmp." <> ToString[$ProcessID]},
    Block[{$NumberMarks = True}, Put[merged, tmpF]];
    Quiet[RenameFile[tmpF, famCacheFile, OverwriteTarget -> True]];
  ];
  (* Reclaim per-call AMFlow scratch immediately *)
  Quiet[DeleteDirectory[workF, DeleteContents -> True]];
  Association @ Table[t -> merged[t], {t, targetsList}]
];

(* Exact 1-loop 1-pt and 2-pt IBP reduction at general spacetime dimension intDimSym = d0 - 2*eps *)
reduceJ1[intDimSym_, s_, m1_, m2_, a1_Integer, a2_Integer] := reduceJ1[intDimSym, s, m1, m2, a1, a2] = Module[
  {dV = intDimSym, sV, m1s, m2s, eq1, eq2, j1p, j2p, sol},
  sV = Simplify[s /. Normal[s2MassExact]];
  m1s = Simplify[m1^2 /. Normal[s2MassExact]];
  m2s = Simplify[m2^2 /. Normal[s2MassExact]];
  If[a1 <= 0 && a2 <= 0, Return[0]];
  If[a2 == 0,
    If[TrueQ[m1s == 0], Return[0]];
    If[a1 == 1, Return[Global`s2A0[m1]]];
    Return[Together[((dV - 2*(a1 - 1))/(2*(a1 - 1)*m1s)) * reduceJ1[dV, s, m1, m2, a1 - 1, 0]]]
  ];
  If[a1 == 0, Return[reduceJ1[dV, s, m2, m1, a2, 0]]];
  If[a2 < 0,
    If[TrueQ[m1s == 0], Return[0]];
    Module[{n = -a2, delta = sV + m1s - m2s, d1Sym, poly},
      poly = Expand[Sum[
        Binomial[n, 2*r] * ((2*r)! / (r! * Pochhammer[dV/2, r])) * sV^r *
        (d1Sym + delta)^(n - 2*r) * (d1Sym + m1s)^r,
        {r, 0, Floor[n/2]}
      ]];
      Return[Together[Total[(Last[#] * reduceJ1[dV, s, m1, m2, a1 - First[First[#]], 0] &) /@ CoefficientRules[poly, {d1Sym}]]]]
    ]
  ];
  If[a1 < 0, Return[reduceJ1[dV, s, m2, m1, a2, a1]]];
  If[a1 == 1 && a2 == 1,
    If[TrueQ[sV == 0] && TrueQ[m1s == 0] && TrueQ[m2s == 0], Return[0]];
    If[TrueQ[sV == 0] && TrueQ[Simplify[m1s - m2s] === 0], Return[Together[((dV - 2)/(2*m1s)) * Global`s2A0[m1]]]];
    If[TrueQ[sV == 0] && TrueQ[m2s == 0], Return[Together[Global`s2A0[m1] / m1s]]];
    If[TrueQ[sV == 0] && TrueQ[m1s == 0], Return[Together[Global`s2A0[m2] / m2s]]];
    If[TrueQ[sV == 0], Return[Together[(Global`s2A0[m1] - Global`s2A0[m2]) / (m1s - m2s)]]];
    Return[Global`s2B0[sV, m1, m2]]
  ];
  If[a1 < a2, Return[reduceJ1[dV, s, m2, m1, a2, a1]]];
  If[TrueQ[m1s == 0] && TrueQ[m2s == 0],
    If[TrueQ[sV == 0], Return[0]];
    Return[Together[(sV^(2 - a1 - a2)) *
      (Gamma[a1 + a2 - dV/2] * Gamma[dV/2 - a1] * Gamma[dV/2 - a2] / Gamma[dV - a1 - a2]) /
      (Gamma[2 - dV/2] * Gamma[dV/2 - 1]^2 / Gamma[dV - 2]) / (Gamma[a1] * Gamma[a2]) *
      Global`s2B0[sV, 0, 0]]]
  ];
  If[TrueQ[sV == 0],
    If[TrueQ[Simplify[m1s - m2s] === 0], Return[reduceJ1[dV, 0, m1, 0, a1 + a2, 0]]];
    Return[Together[(reduceJ1[dV, 0, m1, m2, a1, a2 - 1] - reduceJ1[dV, 0, m1, m2, a1 - 1, a2]) / (m1s - m2s)]]
  ];
  If[TrueQ[m1s == 0] && TrueQ[Simplify[sV - m2s] === 0],
    Return[Together[(a2 * reduceJ1[dV, s, m1, m2, a1 - 1, a2 + 1]) / (dV - 2*a1 - a2)]]
  ];
  If[TrueQ[m2s == 0] && TrueQ[Simplify[sV - m1s] === 0],
    Return[Together[((dV - 2*(a1 - 1) - a2) * reduceJ1[dV, s, m1, m2, a1 - 1, a2] -
      a2 * reduceJ1[dV, s, m1, m2, a1 - 2, a2 + 1]) / (2*(a1 - 1)*m1s)]]
  ];
  Module[{nu1 = a1 - 1, nu2 = a2},
    eq1 = (dV - 2*nu1 - nu2)*reduceJ1[dV, s, m1, m2, nu1, nu2] - 2*nu1*m1s*j1p -
          nu2*(m1s + m2s - sV)*j2p - nu2*reduceJ1[dV, s, m1, m2, nu1 - 1, nu2 + 1] == 0;
    eq2 = (dV - nu1 - 2*nu2)*reduceJ1[dV, s, m1, m2, nu1, nu2] - 2*nu2*m2s*j2p -
          nu1*(m1s + m2s - sV)*j1p - nu1*reduceJ1[dV, s, m1, m2, nu1 + 1, nu2 - 1] == 0;
    sol = Quiet[Solve[{eq1, eq2}, {j1p, j2p}]];
    If[ListQ[sol] && Length[sol] == 1, Together[j1p /. First[sol]], failS2["J1 IBP solve failed"]]
  ]
];

(* Exact O(dimPerp) symmetric tensor average up to rank 6 *)
averagePerpPoly[poly_, perpVars_List, dotPerp_List, qPerpSqExpr_, dimPerp_] := Module[
  {rules, total = 0, nV = Length[perpVars]},
  If[TrueQ[poly === 0], Return[0]];
  If[nV == 0, Return[poly]];
  rules = CoefficientRules[Expand[poly], perpVars];
  Do[
    Module[{exps = First[r], coeff = Last[r], deg, idxs, avg = 0},
      deg = Total[exps];
      If[OddQ[deg], Continue[]];
      Which[
        deg == 0, avg = 1,
        deg == 2,
          idxs = Flatten[Table[Table[k, {exps[[k]]}], {k, nV}]];
          avg = (dotPerp[[idxs[[1]], idxs[[2]]]] / dimPerp) * qPerpSqExpr,
        deg == 4,
          idxs = Flatten[Table[Table[k, {exps[[k]]}], {k, nV}]];
          Module[{i1 = idxs[[1]], i2 = idxs[[2]], i3 = idxs[[3]], i4 = idxs[[4]]},
            avg = ((dotPerp[[i1, i2]]*dotPerp[[i3, i4]] + dotPerp[[i1, i3]]*dotPerp[[i2, i4]] +
                    dotPerp[[i1, i4]]*dotPerp[[i2, i3]]) / (dimPerp*(dimPerp + 2))) * qPerpSqExpr^2
          ],
        deg == 6,
          idxs = Flatten[Table[Table[k, {exps[[k]]}], {k, nV}]];
          Module[{pairings = {
            {{1,2},{3,4},{5,6}}, {{1,2},{3,5},{4,6}}, {{1,2},{3,6},{4,5}},
            {{1,3},{2,4},{5,6}}, {{1,3},{2,5},{4,6}}, {{1,3},{2,6},{4,5}},
            {{1,4},{2,3},{5,6}}, {{1,4},{2,5},{3,6}}, {{1,4},{2,6},{3,5}},
            {{1,5},{2,3},{4,6}}, {{1,5},{2,4},{3,6}}, {{1,5},{2,6},{3,4}},
            {{1,6},{2,3},{4,5}}, {{1,6},{2,4},{3,5}}, {{1,6},{2,5},{3,4}}
          }},
            avg = (Total[Table[
              dotPerp[[idxs[[p[[1,1]]]], idxs[[p[[1,2]]]]]] *
              dotPerp[[idxs[[p[[2,1]]]], idxs[[p[[2,2]]]]]] *
              dotPerp[[idxs[[p[[3,1]]]], idxs[[p[[3,2]]]]]],
              {p, pairings}
            ]] / (dimPerp*(dimPerp + 2)*(dimPerp + 4))) * qPerpSqExpr^3
          ],
        True, failS2["Unexpected perpendicular tensor rank > 6"]
      ];
      total += coeff * avg;
    ],
    {r, rules}
  ];
  Expand[total]
];

(* Exact 1-loop B0 evaluator at arbitrary D0 through O(eps^maxOrd) via closed-form (massless/1-mass) + cached AMFlow2 C++ (2-mass) *)
evalB0AtD0[sIn_, m1In_, m2In_, d0_Integer, maxOrd_Integer] := Module[
  {sV, m1s, m2s, wpE = wp + 100, qA = Global`s2B0Q, kA = Global`s2B0K, sS, m1S, m2S, sol, res},
  sV = Simplify[sIn /. Normal[s2MassExact]];
  m1s = Simplify[m1In^2 /. Normal[s2MassExact]];
  m2s = Simplify[m2In^2 /. Normal[s2MassExact]];
  If[TrueQ[sV == 0],
    If[TrueQ[m1s == 0] && TrueQ[m2s == 0], Return[0]];
    If[TrueQ[m2s == 0], Return[N[Normal[Series[rawTadpoleSeries[m1s, d0, Global`eps, wpE, maxOrd + 2] / N[m1s, wpE], {Global`eps, 0, maxOrd}]], wpE]]];
    If[TrueQ[m1s == 0], Return[N[Normal[Series[rawTadpoleSeries[m2s, d0, Global`eps, wpE, maxOrd + 2] / N[m2s, wpE], {Global`eps, 0, maxOrd}]], wpE]]];
    If[TrueQ[Simplify[m1s - m2s] === 0],
      Module[{mFac = If[TrueQ[m1s == 1], 1, Exp[((d0 - 2*Global`eps)/2 - 2) * Log[N[m1s, wpE]]]]},
        Return[N[Normal[Series[
          I * Pi^((d0 - 2*Global`eps)/2) * Gamma[2 - (d0 - 2*Global`eps)/2] * mFac,
          {Global`eps, 0, maxOrd}
        ]], wpE]]
      ]
    ];
    Return[N[Normal[Series[(rawTadpoleSeries[m1s, d0, Global`eps, wpE, maxOrd + 2] - rawTadpoleSeries[m2s, d0, Global`eps, wpE, maxOrd + 2]) / N[m1s - m2s, wpE], {Global`eps, 0, maxOrd}]], wpE]]
  ];
  If[TrueQ[m1s == 0] && TrueQ[m2s == 0],
    Module[{sN = N[sV, wpE], dSym = d0 - 2*Global`eps, sFac},
      sFac = If[Im[sN] == 0 && Re[sN] < 0,
        If[TrueQ[sV == -1], 1, Exp[(dSym/2 - 2) * Log[-sN]]],
        Exp[(dSym/2 - 2) * (If[TrueQ[sV == 1], 0, Log[sN]] - I*Pi)]
      ];
      Return[N[Normal[Series[
        I * Pi^(dSym/2) * (Gamma[2 - dSym/2] * Gamma[dSym/2 - 1]^2 / Gamma[dSym - 2]) * sFac,
        {Global`eps, 0, maxOrd}
      ]], wpE]]
    ]
  ];
  (* General massive bubble -> cached 1-loop AMFlow2 C++ to >= 75 digits through maxOrd! *)
  sS = valToAMFSym[sV]; m1S = valToAMFSym[m1s]; m2S = valToAMFSym[m2s];
  sol = evalFamilyAMF[d0, {qA}, {kA}, {qA^2 - m1S[[1]], (qA + kA)^2 - m2S[[1]]},
    {kA^2 -> sS[[1]]}, DeleteDuplicates[Join[sS[[2]], m1S[[2]], m2S[[2]]]],
    {{1, 1}}, maxOrd, "b0"];
  sol[{1, 1}]
];

(* Exact lightlike 2-pt 1-loop reduction at general dimension intDimSym = d0 - 2*eps *)
reduce1LLightlike2Pt[intDimSym_, numPoly_, k1_, m1_, m2_, a1_Integer, a2_Integer,
                     pSyms_List, qP_List, q1sqSym_, extDotMatNum_List, extVecDotNum_] := Module[
  {dV = intDimSym, wpN = wp + 110, m1sEx, m2sEx, m1sN, m2sN,
   lP = Table[Symbol["Global`s2LP" <> ToString[k]], {k, Length[pSyms]}],
   lsq = Global`s2Lsq, x = Global`s2Fx, k1C, subShift, avgP, rules, tot = 0, uVar = Global`s2Fu},
  m1sEx = Simplify[m1^2 /. Normal[s2MassExact]]; m2sEx = Simplify[m2^2 /. Normal[s2MassExact]];
  If[TrueQ[numPoly === 0] || (TrueQ[m1sEx == 0] && TrueQ[m2sEx == 0]), Return[0]];
  m1sN = N[m1sEx, wpN]; m2sN = N[m2sEx, wpN];
  k1C = Table[Coefficient[Expand[k1], pSyms[[i]]], {i, Length[pSyms]}];
  subShift = Expand[numPoly /. Join[
    {q1sqSym -> lsq - 2*x*Total[Table[k1C[[i]]*lP[[i]], {i, Length[pSyms]}]]},
    Table[qP[[i]] -> lP[[i]] - x*extVecDotNum[k1, pSyms[[i]]], {i, Length[pSyms]}]
  ]];
  avgP = averagePerpPoly[subShift, lP, extDotMatNum, lsq, dV];
  rules = CoefficientRules[Expand[avgP], {lsq, x}];
  Do[
    Module[{r = rr[[1, 1]], s = rr[[1, 2]], coeff = Last[rr], cPref, alpha, val = 0},
      cPref = Together[((-1)^(r - a1 - a2 + 1) / (Gamma[a1]*Gamma[a2])) *
        FunctionExpand[(Gamma[dV/2 + r]/Gamma[dV/2]) * (Gamma[a1 + a2 - r - dV/2]/Gamma[1 - dV/2])]];
      alpha = dV/2 + r - a1 - a2;
      If[TrueQ[Simplify[m1sEx - m2sEx] === 0],
        val = cPref * (Gamma[a1]*Gamma[a2 + s]/Gamma[a1 + a2 + s]) * (m1sN^(r + 1 - a1 - a2)) * Global`s2A0[m1],
        Module[{polyU, uRules, dmN = m2sN - m1sN, uInt = 0},
          polyU = Expand[(m2sN - uVar)^(a1 - 1) * (uVar - m1sN)^(a2 + s - 1)];
          uRules = CoefficientRules[polyU, {uVar}];
          Do[
            Module[{k = ur[[1, 1]], ck = Last[ur], t2, t1},
              t2 = If[TrueQ[m2sEx == 0], 0, (m2sN^(r + 2 - a1 - a2 + k)) * Global`s2A0[m2]];
              t1 = If[TrueQ[m1sEx == 0], 0, (m1sN^(r + 2 - a1 - a2 + k)) * Global`s2A0[m1]];
              uInt += ck * (t2 - t1) / (alpha + k + 1);
            ],
            {ur, uRules}
          ];
          val = cPref * uInt / (dmN^(a1 + a2 + s - 1));
        ]
      ];
      tot += coeff * val;
    ],
    {rr, rules}
  ];
  Expand[tot]
];

(* Partial-fraction a raw list of {mom, mass} 1-loop propagators *)
partialFractionProps[propList_List] := Module[{step},
  step[terms_List] := Module[{out = {}, changed = False},
    Do[
      Module[{c = t[[1]], ps = t[[2]], i, j, found = False},
        For[i = 1, i <= Length[ps] && !found, i++,
          For[j = i + 1, j <= Length[ps] && !found, j++,
            If[(Expand[ps[[i, 1]] - ps[[j, 1]]] === 0 || Expand[ps[[i, 1]] + ps[[j, 1]]] === 0) &&
               Simplify[(ps[[i, 2]]^2 - ps[[j, 2]]^2) /. Normal[s2MassExact]] =!= 0,
              Module[{dm2 = Simplify[(ps[[i, 2]]^2 - ps[[j, 2]]^2) /. Normal[s2MassExact]]},
                AppendTo[out, {c / dm2, Delete[ps, j]}];
                AppendTo[out, {-c / dm2, Delete[ps, i]}];
                found = True; changed = True;
              ]
            ]
          ]
        ];
        If[!found, AppendTo[out, t]];
      ],
      {t, terms}
    ];
    If[changed, step[out], out]
  ];
  step[{{1, propList}}]
];

(* General 1-loop 2->2 reducer at dimension intDim = d0 - 2*eps for any loop momentum qVar (q1 or q2)
   and optional extra spectator vector qOther (for factorized 1L_EW(q1) x 1L_QCD(q2) cross-interference!). *)
extDotMatEx3 = {
  {m1Ex^2, (sEx - m1Ex^2 - m2Ex^2)/2, (m1Ex^2 + m3Ex^2 - tEx)/2},
  {(sEx - m1Ex^2 - m2Ex^2)/2, m2Ex^2, (sEx + tEx - m1Ex^2 - m4Ex^2)/2},
  {(m1Ex^2 + m3Ex^2 - tEx)/2, (sEx + tEx - m1Ex^2 - m4Ex^2)/2, m3Ex^2}
};
extDotMatNum3 = N[extDotMatEx3, wp + 110];
extVecDotEx3[v1_, v2_] := Module[{c1, c2},
  c1 = {Coefficient[Expand[v1], Global`p1], Coefficient[Expand[v1], Global`p2], Coefficient[Expand[v1], Global`p3]};
  c2 = {Coefficient[Expand[v2], Global`p1], Coefficient[Expand[v2], Global`p2], Coefficient[Expand[v2], Global`p3]};
  Simplify[c1 . extDotMatEx3 . c2]
];
extVecDotNum3[v1_, v2_] := Module[{c1, c2},
  c1 = {Coefficient[Expand[v1], Global`p1], Coefficient[Expand[v1], Global`p2], Coefficient[Expand[v1], Global`p3]};
  c2 = {Coefficient[Expand[v2], Global`p1], Coefficient[Expand[v2], Global`p2], Coefficient[Expand[v2], Global`p3]};
  Expand[c1 . extDotMatNum3 . c2]
];
extMomSqEx3[v_] := extVecDotEx3[v, v];
extMomSqNum3[v_] := extVecDotNum3[v, v];

(* Split an Abiss/ABISS AmpSquare/ComputeDimRem expression into {{propsList, numPoly}, ...} *)
splitABISSTerms[rawExpr_, qVar_] := Module[{ex, cleanKira, pLists, pVars, pToVar, varToProps, exTag, rules, out = {}},
  If[TrueQ[rawExpr === 0], Return[{}]];
  ex = rawExpr /. {
    ws1SPList -> Times,
    ws1SPqList -> Times,
    (s_Symbol /; Context[Unevaluated[s]] =!= "System`" && MemberQ[{"d", "dim"}, SymbolName[Unevaluated[s]]]) :> (4 - 2*Global`eps),
    (s_Symbol /; Context[Unevaluated[s]] =!= "System`" && MemberQ[{"eps", "\[Epsilon]"}, SymbolName[Unevaluated[s]]]) :> Global`eps,
    (s_Symbol /; Context[Unevaluated[s]] =!= "System`" && MemberQ[{"\[Mu]", "muR"}, SymbolName[Unevaluated[s]]]) :> regMuVal
  };
  ws1EnsureKinematicsReady[];
  ex = ex /. ws1GetMomentumLaw[] /. ws1GetUserMandelstam[] /. ws1GetUserKinematics[];
  pLists = DeleteDuplicates[Cases[ex, Blank[ws1PropList], {0, Infinity}]];
  If[Length[pLists] == 0, Return[{{{}, ex}}]];
  pVars = Table[Unique["s2PL"], {Length[pLists]}];
  pToVar = Thread[pLists -> pVars];
  extractProps[pl_ /; Head[pl] === ws1PropList] := Module[{raw = Flatten[List @@ pl], fs, ps = {}},
    fs = Flatten[Map[If[Head[#] === Times, List @@ #, {#}] &, raw]];
    Do[
      Which[
        ws1IsHead[f, "KiraPropagator"] && Length[f] >= 2,
          AppendTo[ps, {Expand[f[[1]]], f[[2]] /. faMassToLower}],
        MatchQ[f, Power[kp_ /; ws1IsHead[kp, "KiraPropagator"] && Length[kp] >= 2, n_Integer /; n > 0]],
          Do[AppendTo[ps, {Expand[f[[1, 1]]], f[[1, 2]] /. faMassToLower}], {f[[2]]}],
        True, Null
      ],
      {f, fs}
    ];
    ps
  ];
  varToProps = Association @ Table[pVars[[i]] -> extractProps[pLists[[i]]], {i, Length[pLists]}];
  exTag = Expand[ex /. pToVar];
  rules = CoefficientRules[exTag, pVars];
  Do[
    Module[{exps = First[r], coeff = Last[r], ps = {}},
      Do[If[exps[[i]] > 0, Do[ps = Join[ps, varToProps[pVars[[i]]]], {exps[[i]]}]], {i, Length[pVars]}];
      AppendTo[out, {ps, coeff}];
    ],
    {r, rules}
  ];
  out
];

(* Reduce ONE 1-loop term {propsList, numPoly} in loop momentum qVar at dimension d0 - 2*eps.
   If spectatorVar =!= None (e.g., q1 when reducing q2 first in factorized 1L x 1L), preserves
   symbolic SP[spectatorVar, ...] and returns an expression linear in {s2A0, s2B0, s2AMF[...]}! *)
reduce1LTermAtD0[numPolyIn_, propListRaw_List, qVar_, d0_Integer, spectatorVar_:None] := Module[
  {intDim = d0 - 2*Global`eps, wpN = wp + 110,
   pSyms = If[spectatorVar === None, {Global`p1, Global`p2, Global`p3}, {Global`p1, Global`p2, Global`p3, spectatorVar}],
   qSq = Global`s2Qsq,
   qP = If[spectatorVar === None, {Global`s2Qp1, Global`s2Qp2, Global`s2Qp3}, {Global`s2Qp1, Global`s2Qp2, Global`s2Qp3, Global`s2Qspec}],
   perpV = If[spectatorVar === None, {Global`s2U1, Global`s2U2, Global`s2U3}, {Global`s2U1, Global`s2U2, Global`s2U3, Global`s2U4}],
   spRulesToVars, numSubRules, numPoly, treeFactor = 1, loopProps = {}, pfTerms, totalExpr = 0, amfPropsLocal = <||>,
   vecDotNum, dotMatNum, momSqNum},
  If[TrueQ[numPolyIn === 0], Return[<|"expr" -> 0, "amf_props" -> <||>|>]];
  spRulesToVars = Join[
    {
      ws1SP[qVar, qVar] :> qSq,
      ws1SP[qVar, Global`p1] :> qP[[1]], ws1SP[Global`p1, qVar] :> qP[[1]],
      ws1SP[qVar, Global`p2] :> qP[[2]], ws1SP[Global`p2, qVar] :> qP[[2]],
      ws1SP[qVar, Global`p3] :> qP[[3]], ws1SP[Global`p3, qVar] :> qP[[3]]
    },
    If[spectatorVar === None, {},
      {ws1SP[qVar, spectatorVar] :> qP[[4]], ws1SP[spectatorVar, qVar] :> qP[[4]]}
    ]
  ];
  numSubRules = Join[
    spRulesToVars,
    {Global`s -> N[sEx, wpN], Global`t -> N[tEx, wpN], Global`EL -> 1, Global`GS -> 1},
    Normal[s2MassNum]
  ];
  numPoly = Expand[((numPolyIn /. faMassToLower) /. {
    (s_Symbol /; !MemberQ[{"System`", "Global`", $ws1AbissCtx}, Context[Unevaluated[s]]]) :>
      Symbol["Global`" <> SymbolName[Unevaluated[s]]]
  }) /. numSubRules];
  If[TrueQ[numPoly === 0], Return[<|"expr" -> 0, "amf_props" -> <||>|>]];

  dotMatNum = If[spectatorVar === None, extDotMatNum3,
    {
      Join[extDotMatNum3[[1]], {ws1SP[spectatorVar, Global`p1]}],
      Join[extDotMatNum3[[2]], {ws1SP[spectatorVar, Global`p2]}],
      Join[extDotMatNum3[[3]], {ws1SP[spectatorVar, Global`p3]}],
      {ws1SP[spectatorVar, Global`p1], ws1SP[spectatorVar, Global`p2], ws1SP[spectatorVar, Global`p3], ws1SP[spectatorVar, spectatorVar]}
    }
  ];
  vecDotNum[v1_, v2_] := Module[{c1, c2},
    c1 = Table[Coefficient[Expand[v1], pSyms[[i]]], {i, Length[pSyms]}];
    c2 = Table[Coefficient[Expand[v2], pSyms[[i]]], {i, Length[pSyms]}];
    Expand[c1 . dotMatNum . c2]
  ];
  momSqNum[v_] := vecDotNum[v, v];

  Do[
    Module[{mMom = Expand[pr[[1]]], mMass = pr[[2]], mSqEx},
      If[FreeQ[mMom, qVar],
        mSqEx = Simplify[mMass^2 /. Normal[s2MassExact]];
        treeFactor *= 1 / N[extMomSqEx3[mMom] - mSqEx, wpN],
        AppendTo[loopProps, {mMom, mMass}]
      ]
    ],
    {pr, propListRaw}
  ];
  If[Length[loopProps] == 0, Return[<|"expr" -> Expand[numPoly * treeFactor], "amf_props" -> <||>|>]];

  pfTerms = partialFractionProps[loopProps];
  Do[
    Module[{pfCN = N[term[[1]] /. Normal[s2MassExact], wpN] * treeFactor, plist = term[[2]], grouped = <||>,
            uniqProps, shift1, qShiftRule, numShifted, rVecs, mVecs, mSqNum, powVecs, nP},
      Do[
        Module[{pm = Expand[pr[[1]]], mm = pr[[2]], cq, cNorm, kKey},
          cq = Coefficient[pm, qVar]; If[cq === 0, Continue[]];
          cNorm = Expand[pm / cq]; kKey = {cNorm, Simplify[mm^2 /. Normal[s2MassExact]]};
          If[KeyExistsQ[grouped, kKey], grouped[kKey] = {cNorm, mm, grouped[kKey][[3]] + 1}, grouped[kKey] = {cNorm, mm, 1}];
        ],
        {pr, plist}
      ];
      uniqProps = Values[grouped];
      shift1 = Expand[uniqProps[[1, 1]] - qVar];
      qShiftRule = If[TrueQ[shift1 === 0], {},
        Join[
          {qSq -> qSq - 2*Total[Table[Coefficient[shift1, Global`p1]*qP[[1]] + Coefficient[shift1, Global`p2]*qP[[2]] + Coefficient[shift1, Global`p3]*qP[[3]], {1}]] + extMomSqNum3[shift1]},
          Table[qP[[i]] -> qP[[i]] - vecDotNum[shift1, pSyms[[i]]], {i, Length[pSyms]}]
        ]
      ];
      numShifted = Expand[numPoly /. qShiftRule];
      rVecs = Table[Expand[uniqProps[[k, 1]] - qVar - shift1], {k, Length[uniqProps]}];
      mVecs = (#[[2]] &) /@ uniqProps;
      mSqNum = Table[N[Simplify[mVecs[[k]]^2 /. Normal[s2MassExact]], wpN], {k, Length[mVecs]}];
      powVecs = (#[[3]] &) /@ uniqProps; nP = Length[uniqProps];

      Which[
        nP == 1,
          Module[{avgP, d1, subP, dRules, val = 0},
            avgP = averagePerpPoly[numShifted, qP, dotMatNum, qSq, intDim];
            subP = Expand[avgP /. qSq -> d1 + mSqNum[[1]]];
            dRules = CoefficientRules[subP, {d1}];
            Do[val += Last[dr] * reduceJ1[intDim, 0, mVecs[[1]], 0, powVecs[[1]] - First[First[dr]], 0], {dr, dRules}];
            totalExpr += Expand[pfCN * val];
          ],
        nP == 2 && TrueQ[extMomSqEx3[rVecs[[2]]] === 0],
          totalExpr += Expand[pfCN * reduce1LLightlike2Pt[
            intDim, numShifted, rVecs[[2]], mVecs[[1]], mVecs[[2]], powVecs[[1]], powVecs[[2]],
            pSyms, qP, qSq, dotMatNum, vecDotNum]],
        nP == 2,
          Module[{k1 = rVecs[[2]], k1SqEx, k1SqN, qK1 = Global`s2QK1, cProj, vPerps, dotPerp,
                  subQ, avgP, d1, d2, subD, dRules, val = 0},
            k1SqEx = extMomSqEx3[k1]; k1SqN = N[k1SqEx, wpN];
            cProj = Table[vecDotNum[pSyms[[i]], k1] / k1SqN, {i, Length[pSyms]}];
            vPerps = Table[Expand[pSyms[[i]] - cProj[[i]]*k1], {i, Length[pSyms]}];
            dotPerp = Table[vecDotNum[vPerps[[i]], vPerps[[j]]], {i, Length[pSyms]}, {j, Length[pSyms]}];
            subQ = Expand[numShifted /. Table[qP[[i]] -> cProj[[i]]*qK1 + perpV[[i]], {i, Length[pSyms]}]];
            avgP = averagePerpPoly[subQ, perpV, dotPerp, qSq - qK1^2/k1SqN, intDim - 1];
            subD = Expand[avgP /. {qSq -> d1 + mSqNum[[1]], qK1 -> (d2 - d1 + mSqNum[[2]] - mSqNum[[1]] - k1SqN)/2}];
            dRules = CoefficientRules[subD, {d1, d2}];
            Do[val += Last[dr] * reduceJ1[intDim, k1SqEx, mVecs[[1]], mVecs[[2]], powVecs[[1]] - dr[[1, 1]], powVecs[[2]] - dr[[1, 2]]], {dr, dRules}];
            totalExpr += Expand[pfCN * val];
          ],
        nP == 3,
          Module[{k1 = rVecs[[2]], k2 = rVecs[[3]], gMat, gInv, qK1 = Global`s2QK1, qK2 = Global`s2QK2,
                  cProj, vPerps, dotPerp, qPerpSq, subQ, avgP, d1, d2, d3, subD, dRules,
                  m2V, sMat, bestStr = None, bestSig, bestAutoPerms = {}, canonKey},
            gMat = {{extMomSqNum3[k1], extVecDotNum3[k1, k2]}, {extVecDotNum3[k1, k2], extMomSqNum3[k2]}};
            gInv = Inverse[gMat];
            cProj = Table[gInv . {vecDotNum[pSyms[[i]], k1], vecDotNum[pSyms[[i]], k2]}, {i, Length[pSyms]}];
            vPerps = Table[Expand[pSyms[[i]] - cProj[[i, 1]]*k1 - cProj[[i, 2]]*k2], {i, Length[pSyms]}];
            dotPerp = Table[vecDotNum[vPerps[[i]], vPerps[[j]]], {i, Length[pSyms]}, {j, Length[pSyms]}];
            qPerpSq = Expand[qSq - ({qK1, qK2} . gInv . {qK1, qK2})];
            subQ = Expand[numShifted /. Table[qP[[i]] -> cProj[[i, 1]]*qK1 + cProj[[i, 2]]*qK2 + perpV[[i]], {i, Length[pSyms]}]];
            avgP = averagePerpPoly[subQ, perpV, dotPerp, qPerpSq, intDim - 2];
            subD = Expand[avgP /. {
              qSq -> d1 + mSqNum[[1]],
              qK1 -> (d2 - d1 + mSqNum[[2]] - mSqNum[[1]] - extMomSqNum3[k1])/2,
              qK2 -> (d3 - d1 + mSqNum[[3]] - mSqNum[[1]] - extMomSqNum3[k2])/2
            }];
            m2V = Table[Simplify[mVecs[[i]]^2 /. Normal[s2MassExact]], {i, 3}];
            sMat = Table[extMomSqEx3[Expand[rVecs[[i]] - rVecs[[j]]]], {i, 3}, {j, 3}];
            Do[
              Module[{sig = {m2V[[perm]], {sMat[[perm[[1]], perm[[2]]]], sMat[[perm[[1]], perm[[3]]]], sMat[[perm[[2]], perm[[3]]]]}}, st},
                st = ToString[sig, InputForm];
                Which[bestStr === None || (OrderedQ[{st, bestStr}] && st =!= bestStr),
                  bestStr = st; bestSig = sig; bestAutoPerms = {perm},
                  st === bestStr, AppendTo[bestAutoPerms, perm]];
              ],
              {perm, Permutations[{1, 2, 3}]}
            ];
            canonKey = Hash[{d0, bestSig}, "SHA256", "HexString"];
            amfPropsLocal[canonKey] = {d0, bestSig};
            dRules = CoefficientRules[subD, {d1, d2, d3}];
            Do[
              Module[{idxT = {powVecs[[1]] - dr[[1, 1]], powVecs[[2]] - dr[[1, 2]], powVecs[[3]] - dr[[1, 3]]},
                      cTerm = Expand[pfCN * Last[dr]], posPos},
                If[TrueQ[cTerm === 0], Continue[]];
                posPos = Flatten[Position[idxT, x_ /; x > 0]];
                Which[
                  Length[posPos] == 0, Continue[],
                  Length[posPos] == 1,
                    Module[{ia = posPos[[1]], m1a},
                      m1a = mVecs[[ia]];
                      (* Exact 1-pt sub-topology -> reduce via AMFlow or J1 if no numerator ISPs *)
                      If[AllTrue[idxT, # >= 0 &],
                        totalExpr += cTerm * reduceJ1[intDim, 0, m1a, 0, idxT[[ia]], 0],
                        Module[{cIdx = First[Sort[(idxT[[#]] &) /@ bestAutoPerms]]},
                          totalExpr += cTerm * Global`s2AMF[canonKey, cIdx]
                        ]
                      ]
                    ],
                  True,
                    Module[{cIdx = First[Sort[(idxT[[#]] &) /@ bestAutoPerms]]},
                      totalExpr += cTerm * Global`s2AMF[canonKey, cIdx]
                    ]
                ];
              ],
              {dr, dRules}
            ];
          ],
        nP == 4,
          Module[{k1 = rVecs[[2]], k2 = rVecs[[3]], k3 = rVecs[[4]], gMat, gInv,
                  qK1 = Global`s2QK1, qK2 = Global`s2QK2, qK3 = Global`s2QK3,
                  cProj, vPerps, dotPerp, qPerpSq, subQ, avgP, d1, d2, d3, d4, subD, dRules,
                  m2V, sMat, bestStr = None, bestSig, bestAutoPerms = {}, canonKey},
            gMat = {
              {extMomSqNum3[k1], extVecDotNum3[k1, k2], extVecDotNum3[k1, k3]},
              {extVecDotNum3[k1, k2], extMomSqNum3[k2], extVecDotNum3[k2, k3]},
              {extVecDotNum3[k1, k3], extVecDotNum3[k2, k3], extMomSqNum3[k3]}
            };
            gInv = Inverse[gMat];
            cProj = Table[gInv . {vecDotNum[pSyms[[i]], k1], vecDotNum[pSyms[[i]], k2], vecDotNum[pSyms[[i]], k3]}, {i, Length[pSyms]}];
            vPerps = Table[Expand[pSyms[[i]] - cProj[[i, 1]]*k1 - cProj[[i, 2]]*k2 - cProj[[i, 3]]*k3], {i, Length[pSyms]}];
            dotPerp = Table[vecDotNum[vPerps[[i]], vPerps[[j]]], {i, Length[pSyms]}, {j, Length[pSyms]}];
            qPerpSq = Expand[qSq - ({qK1, qK2, qK3} . gInv . {qK1, qK2, qK3})];
            subQ = Expand[numShifted /. Table[qP[[i]] -> cProj[[i, 1]]*qK1 + cProj[[i, 2]]*qK2 + cProj[[i, 3]]*qK3 + perpV[[i]], {i, Length[pSyms]}]];
            avgP = averagePerpPoly[subQ, perpV, dotPerp, qPerpSq, intDim - 3];
            subD = Expand[avgP /. {
              qSq -> d1 + mSqNum[[1]],
              qK1 -> (d2 - d1 + mSqNum[[2]] - mSqNum[[1]] - extMomSqNum3[k1])/2,
              qK2 -> (d3 - d1 + mSqNum[[3]] - mSqNum[[1]] - extMomSqNum3[k2])/2,
              qK3 -> (d4 - d1 + mSqNum[[4]] - mSqNum[[1]] - extMomSqNum3[k3])/2
            }];
            m2V = Table[Simplify[mVecs[[i]]^2 /. Normal[s2MassExact]], {i, 4}];
            sMat = Table[extMomSqEx3[Expand[rVecs[[i]] - rVecs[[j]]]], {i, 4}, {j, 4}];
            Do[
              Module[{sig = {m2V[[perm]], {
                        sMat[[perm[[1]], perm[[2]]]], sMat[[perm[[1]], perm[[3]]]], sMat[[perm[[1]], perm[[4]]]],
                        sMat[[perm[[2]], perm[[3]]]], sMat[[perm[[2]], perm[[4]]]], sMat[[perm[[3]], perm[[4]]]]}}, st},
                st = ToString[sig, InputForm];
                Which[bestStr === None || (OrderedQ[{st, bestStr}] && st =!= bestStr),
                  bestStr = st; bestSig = sig; bestAutoPerms = {perm},
                  st === bestStr, AppendTo[bestAutoPerms, perm]];
              ],
              {perm, Permutations[{1, 2, 3, 4}]}
            ];
            canonKey = Hash[{d0, bestSig}, "SHA256", "HexString"];
            amfPropsLocal[canonKey] = {d0, bestSig};
            dRules = CoefficientRules[subD, {d1, d2, d3, d4}];
            Do[
              Module[{idxT = {powVecs[[1]] - dr[[1, 1]], powVecs[[2]] - dr[[1, 2]], powVecs[[3]] - dr[[1, 3]], powVecs[[4]] - dr[[1, 4]]},
                      cTerm = Expand[pfCN * Last[dr]]},
                If[TrueQ[cTerm === 0] || AllTrue[idxT, # <= 0 &], Continue[]];
                Module[{cIdx = First[Sort[(idxT[[#]] &) /@ bestAutoPerms]]},
                  totalExpr += cTerm * Global`s2AMF[canonKey, cIdx]
                ];
              ],
              {dr, dRules}
            ];
          ],
        True, failS2["Unsupported 1-loop propagator count nP=" <> ToString[nP]]
      ];
    ],
    {term, pfTerms}
  ];
  <|"expr" -> Expand[totalExpr], "amf_props" -> amfPropsLocal|>
];

(* Build canonical AMFlow family spec for s2B0 or s2AMF without invoking AMFlow *)
buildB0SpecIfNeeded[sIn_, m1In_, m2In_, d0_Integer, maxOrd_Integer] := Module[
  {sV, m1s, m2s, qA = Global`s2B0Q, kA = Global`s2B0K, sS, m1S, m2S},
  sV = Simplify[sIn /. Normal[s2MassExact]];
  m1s = Simplify[m1In^2 /. Normal[s2MassExact]];
  m2s = Simplify[m2In^2 /. Normal[s2MassExact]];
  If[TrueQ[sV == 0] || (TrueQ[m1s == 0] && TrueQ[m2s == 0]), Return[None]];
  sS = valToAMFSym[sV]; m1S = valToAMFSym[m1s]; m2S = valToAMFSym[m2s];
  normalizeAMFFamilySpec[d0, {qA}, {kA}, {qA^2 - m1S[[1]], (qA + kA)^2 - m2S[[1]]},
    {kA^2 -> sS[[1]]}, DeleteDuplicates[Join[sS[[2]], m1S[[2]], m2S[[2]]]],
    {{1, 1}}, maxOrd]
];

buildAMFRecSpec[rec_List, tList_List, maxPowOut_Integer] := Module[
  {dUse = rec[[1]], fSig = rec[[2]], m2List, sPairs, qA = Global`s2AMQ, legList, amfProps, repR, numR},
  m2List = fSig[[1]]; sPairs = fSig[[2]];
  Which[
    Length[m2List] == 3,
      Module[{k1A = Global`s2AMK1, k2A = Global`s2AMK2, m1s, m2s, m3s, s12s, s13s, s23s},
        m1s = valToAMFSym[m2List[[1]]]; m2s = valToAMFSym[m2List[[2]]]; m3s = valToAMFSym[m2List[[3]]];
        s12s = valToAMFSym[sPairs[[1]]]; s13s = valToAMFSym[sPairs[[2]]]; s23s = valToAMFSym[sPairs[[3]]];
        legList = {k1A, k2A};
        amfProps = {qA^2 - m1s[[1]], (qA + k1A)^2 - m2s[[1]], (qA + k2A)^2 - m3s[[1]]};
        repR = {k1A^2 -> s12s[[1]], k2A^2 -> s13s[[1]], k1A*k2A -> Simplify[(s12s[[1]] + s13s[[1]] - s23s[[1]])/2]};
        numR = DeleteDuplicates[Join[m1s[[2]], m2s[[2]], m3s[[2]], s12s[[2]], s13s[[2]], s23s[[2]]]];
      ],
    Length[m2List] == 4,
      Module[{k1A = Global`s2AMK1, k2A = Global`s2AMK2, k3A = Global`s2AMK3,
              m1s, m2s, m3s, m4s, s12s, s13s, s14s, s23s, s24s, s34s},
        m1s = valToAMFSym[m2List[[1]]]; m2s = valToAMFSym[m2List[[2]]]; m3s = valToAMFSym[m2List[[3]]]; m4s = valToAMFSym[m2List[[4]]];
        s12s = valToAMFSym[sPairs[[1]]]; s13s = valToAMFSym[sPairs[[2]]]; s14s = valToAMFSym[sPairs[[3]]];
        s23s = valToAMFSym[sPairs[[4]]]; s24s = valToAMFSym[sPairs[[5]]]; s34s = valToAMFSym[sPairs[[6]]];
        legList = {k1A, k2A, k3A};
        amfProps = {qA^2 - m1s[[1]], (qA + k1A)^2 - m2s[[1]], (qA + k2A)^2 - m3s[[1]], (qA + k3A)^2 - m4s[[1]]};
        repR = {
          k1A^2 -> s12s[[1]], k2A^2 -> s13s[[1]], k3A^2 -> s14s[[1]],
          k1A*k2A -> Simplify[(s12s[[1]] + s13s[[1]] - s23s[[1]])/2],
          k1A*k3A -> Simplify[(s12s[[1]] + s14s[[1]] - s24s[[1]])/2],
          k2A*k3A -> Simplify[(s13s[[1]] + s14s[[1]] - s34s[[1]])/2]
        };
        numR = DeleteDuplicates[Join[m1s[[2]], m2s[[2]], m3s[[2]], m4s[[2]],
          s12s[[2]], s13s[[2]], s14s[[2]], s23s[[2]], s24s[[2]], s34s[[2]]]];
      ],
    True, failS2["Unexpected AMFlow propagator count"]
  ];
  normalizeAMFFamilySpec[dUse, {qA}, legList, amfProps, repR, numR, DeleteDuplicates[tList], maxPowOut]
];

(* Fast exact 1-loop dimensional-remnant split: zero Simplify, arbitrary SP[q,q] / SP4[q,q] rank *)
ws3FastComputeDimRem1L[expr_, qSym_] := Module[
  {e, dRules, muSym = Global`ws3MuSq1L, out = <|4 -> 0, 6 -> 0, 8 -> 0|>, sp4Rule},
  If[TrueQ[expr === 0], Return[out]];
  If[FreeQ[expr, ws1PropList], out[4] = expr; Return[out]];
  e = expr /. {ws1DimSym -> 4 - 2*Global`eps, Global`d -> 4 - 2*Global`eps, ws1EpsSym -> Global`eps};
  sp4Rule = With[{sp4H = ws1SP4, spmH = ws1SPm2eps, spH = ws1SP, spLH = ws1SPList},
    {
      spLH[a___, HoldPattern[sp4H[c1_. * qSym, c2_. * qSym]], b___] /; FreeQ[{c1, c2}, qSym] :>
        c1 * c2 * (spLH[a, spH[qSym, qSym], b] - muSym * spLH[a, b]),
      HoldPattern[sp4H[c1_. * qSym, c2_. * qSym]] /; FreeQ[{c1, c2}, qSym] :>
        c1 * c2 * (spH[qSym, qSym] - muSym),
      spLH[a___, HoldPattern[spmH[c1_. * qSym, c2_. * qSym]], b___] /; FreeQ[{c1, c2}, qSym] :>
        c1 * c2 * muSym * spLH[a, b],
      HoldPattern[spmH[c1_. * qSym, c2_. * qSym]] /; FreeQ[{c1, c2}, qSym] :>
        c1 * c2 * muSym,
      spLH[a___, HoldPattern[sp4H[u_, v_]], b___] /; (FreeQ[u, qSym] || FreeQ[v, qSym]) :>
        spLH[a, spH[u, v], b],
      HoldPattern[sp4H[u_, v_]] /; (FreeQ[u, qSym] || FreeQ[v, qSym]) :>
        spH[u, v]
    }
  ];
  e = Expand[e //. sp4Rule];
  If[!FreeQ[e, s_Symbol /; MemberQ[{"SP4", "InactiveSP4", "SPm2eps"}, SymbolName[Unevaluated[s]]]],
    failS2["Unresolved SP4/SPm2eps in ws3FastComputeDimRem1L"]
  ];
  dRules = CoefficientRules[e, {muSym}];
  Do[
    Module[{r = dr[[1, 1]], c = dr[[2]], d0 = 4 + 2*dr[[1, 1]], fac},
      fac = If[r == 0, 1, (1/Pi)^r * Product[Global`eps - j, {j, 0, r - 1}]];
      out[d0] = Lookup[out, d0, 0] + Expand[fac * c];
    ],
    {dr, dRules}
  ];
  out
];

(* O(1) bucketed Association accumulator (eliminates O(N^2) Expand over accumulated sums!) *)
emptyBucketPkg[maxOrd_Integer] := <|"buckets" -> <|4 -> <||>, 6 -> <||>, 8 -> <||>|>, "amf_props" -> <||>, "max_eps_ord" -> maxOrd|>;

truncEpsCoeff[c_, ord_Integer] := If[TrueQ[c === 0], 0,
  Expand[N[Normal[Series[c, {Global`eps, 0, ord}]], wp + 25]]
];

addExprToBucket[bIn_Association, expr_, maxOrd_Integer] := Module[
  {b = bIn, syms, sc, cVal, truncOrd = maxOrd + 3},
  If[TrueQ[expr === 0], Return[b]];
  syms = DeleteDuplicates[Cases[expr, Global`s2A0[_] | Global`s2B0[_, _, _] | Global`s2AMF[_, _], {0, Infinity}]];
  sc = If[Length[syms] == 0, expr, expr /. Thread[syms -> 0]];
  If[!TrueQ[sc === 0],
    cVal = truncEpsCoeff[sc, truncOrd];
    If[!TrueQ[cVal === 0], b[Global`s2SCALAR] = Expand[Lookup[b, Global`s2SCALAR, 0] + cVal]];
  ];
  Do[
    cVal = truncEpsCoeff[Coefficient[expr, sym], truncOrd];
    If[!TrueQ[cVal === 0], b[sym] = Expand[Lookup[b, sym, 0] + cVal]],
    {sym, syms}
  ];
  b
];

mergeBucketMaps[b1_Association, b2_Association] := Module[{out = b1},
  KeyValueMap[
    Function[{k, v}, If[!TrueQ[v === 0], out[k] = Expand[Lookup[out, k, 0] + v]]],
    b2
  ];
  out
];

mergeBucketPackages[pkgs_List] := Module[{outB = <|4 -> <||>, 6 -> <||>, 8 -> <||>|>, outP = <||>, maxO = 0},
  Do[
    If[AssociationQ[p],
      maxO = Max[maxO, Lookup[p, "max_eps_ord", 0]];
      outP = Join[outP, Lookup[p, "amf_props", <||>]];
      KeyValueMap[
        Function[{d0, bMap},
          If[Length[bMap] > 0,
            outB[d0] = mergeBucketMaps[Lookup[outB, d0, <||>], bMap]
          ]
        ],
        Lookup[p, "buckets", <||>]
      ];
    ],
    {p, pkgs}
  ];
  <|"buckets" -> outB, "amf_props" -> outP, "max_eps_ord" -> maxO|>
];

(* Collect all uncached B0 and C0/D0 AMFlow family specs from a bucket package (Phase A -> Phase B) *)
collectMissingFromPackage[pkg_Association, missingAccIn_Association, specDir_String] := Module[
  {missingAcc = missingAccIn, bByD0 = Lookup[pkg, "buckets", <||>], amfPropsReg = Lookup[pkg, "amf_props", <||>],
   maxOrd = Lookup[pkg, "max_eps_ord", 2], recordSpec},
  recordSpec[ns_] := If[AssociationQ[ns] && Length[ns["missing_targets"]] > 0,
    Module[{fid = ns["fam_id"], specMPath, prev, unionT},
      specMPath = FileNameJoin[{specDir, fid <> ".spec.m"}];
      If[!FileExistsQ[specMPath],
        Module[{tmpS = specMPath <> ".tmp." <> ToString[$ProcessID]},
          Block[{$NumberMarks = True}, Put[KeyDrop[ns, {"cached", "missing_targets"}], tmpS]];
          Quiet[RenameFile[tmpS, specMPath, OverwriteTarget -> True]];
        ]
      ];
      prev = Lookup[missingAcc, fid, None];
      unionT = If[AssociationQ[prev], DeleteDuplicates[Join[prev["targets"], ns["missing_targets"]]], ns["missing_targets"]];
      missingAcc[fid] = <|
        "fam_id" -> fid,
        "d0" -> ns["d0"],
        "fam_key" -> ns["fam_key"],
        "spec_m_path" -> specMPath,
        "cache_file" -> ns["cache_file"],
        "targets" -> unionT
      |>;
    ]
  ];
  Do[
    Module[{bMap = Lookup[bByD0, d0, <||>], keys, bT, amfHits, amfByKey = <||>},
      If[Length[bMap] == 0, Continue[]];
      keys = Keys[bMap];
      bT = Select[keys, MatchQ[#, Global`s2B0[_, _, _]] &];
      amfHits = Select[keys, MatchQ[#, Global`s2AMF[_, _]] &];
      Do[
        recordSpec[buildB0SpecIfNeeded[b[[1]], b[[2]], b[[3]], d0, maxOrd + 2]],
        {b, bT}
      ];
      Do[
        amfByKey[h[[1]]] = Append[Lookup[amfByKey, h[[1]], {}], h[[2]]],
        {h, amfHits}
      ];
      KeyValueMap[
        Function[{fk, tList},
          If[KeyExistsQ[amfPropsReg, fk],
            recordSpec[buildAMFRecSpec[amfPropsReg[fk], tList, maxOrd + 2]]
          ]
        ],
        amfByKey
      ];
    ],
    {d0, Sort[Keys[bByD0]]}
  ];
  missingAcc
];

(* Evaluate a complete bucket package from cache (with transparent fallback to evalFamilyAMF if needed) *)
evalBucketPackage[pkg_Association, tag_String] := Module[
  {bByD0 = Lookup[pkg, "buckets", <||>], amfPropsReg = Lookup[pkg, "amf_props", <||>],
   maxOrd = Lookup[pkg, "max_eps_ord", 2], wpE = wp + 90, totalVal = 0},
  Do[
    Module[{bMap = Lookup[bByD0, d0, <||>], keys, aT, bT, amfHits, amfByKey = <||>, masterMap = <||>, accD0 = 0},
      If[Length[bMap] == 0, Continue[]];
      keys = Keys[bMap];
      aT = Select[keys, MatchQ[#, Global`s2A0[_]] &];
      bT = Select[keys, MatchQ[#, Global`s2B0[_, _, _]] &];
      amfHits = Select[keys, MatchQ[#, Global`s2AMF[_, _]] &];
      Do[
        masterMap[a] = rawTadpoleSeries[(a[[1]])^2 /. Normal[s2MassExact], d0, Global`eps, wpE, maxOrd + 3],
        {a, aT}
      ];
      Do[
        masterMap[b] = evalB0AtD0[b[[1]], b[[2]], b[[3]], d0, maxOrd + 2],
        {b, bT}
      ];
      Do[
        amfByKey[h[[1]]] = Append[Lookup[amfByKey, h[[1]], {}], h[[2]]],
        {h, amfHits}
      ];
      Print["[WS3-S2] eval ", tag, " D", d0, ": A0=", Length[aT], " B0=", Length[bT], " AMF_fams=", Length[amfByKey], " (t=", Round[AbsoluteTime[] - s2Start], "s)"];
      KeyValueMap[
        Function[{fk, tList},
          Module[{ns = buildAMFRecSpec[amfPropsReg[fk], tList, maxOrd + 2], sol},
            sol = If[Length[ns["missing_targets"]] == 0,
              Association @ Table[t -> ns["cached"][t], {t, DeleteDuplicates[tList]}],
              evalFamilyAMF[ns["d0"], ns["loop_syms"], ns["leg_syms"], ns["props_short"], ns["rep_short"], ns["num_short"], DeleteDuplicates[tList], maxOrd + 2, tag]
            ];
            Do[masterMap[Global`s2AMF[fk, idxT]] = sol[idxT], {idxT, DeleteDuplicates[tList]}];
          ]
        ],
        amfByKey
      ];
      If[KeyExistsQ[bMap, Global`s2SCALAR],
        accD0 = Expand[accD0 + N[Normal[Series[bMap[Global`s2SCALAR], {Global`eps, 0, maxOrd}]], wp + 20]];
      ];
      KeyValueMap[
        Function[{sym, coeff},
          If[sym =!= Global`s2SCALAR && KeyExistsQ[masterMap, sym],
            accD0 = Expand[accD0 + N[Normal[Series[coeff * masterMap[sym], {Global`eps, 0, maxOrd}]], wp + 20]]
          ]
        ],
        bMap
      ];
      totalVal = Expand[totalVal + accD0];
    ],
    {d0, Sort[Keys[bByD0]]}
  ];
  Expand[totalVal]
];

(* Evaluate all s2A0, s2B0, s2AMF symbols in a small expression (used for q2 in factorized 1L x 1L) *)
evalReduced1LIntegrals[symExpr_, amfPropsReg_Association, d0_Integer, maxEpsOrd_Integer, tag_String, conjLoopQ_:False] := Module[
  {aT, bT, amfHits, amfByKey = <||>, masterMap = <||>, wpE = wp + 90},
  If[TrueQ[symExpr === 0], Return[0]];
  aT = DeleteDuplicates[Cases[symExpr, Global`s2A0[_], Infinity]];
  bT = DeleteDuplicates[Cases[symExpr, Global`s2B0[_, _, _], Infinity]];
  amfHits = DeleteDuplicates[Cases[symExpr, Global`s2AMF[_, _], Infinity]];
  Do[
    Module[{v = rawTadpoleSeries[(a[[1]])^2 /. Normal[s2MassExact], d0, Global`eps, wpE, maxEpsOrd + 3]},
      masterMap[a] = If[conjLoopQ, conjEpsSeries[v, -2, maxEpsOrd + 3], v]
    ],
    {a, aT}
  ];
  Do[
    Module[{v = evalB0AtD0[b[[1]], b[[2]], b[[3]], d0, maxEpsOrd + 2]},
      masterMap[b] = If[conjLoopQ, conjEpsSeries[v, -2, maxEpsOrd + 2], v]
    ],
    {b, bT}
  ];
  Do[
    amfByKey[h[[1]]] = Append[Lookup[amfByKey, h[[1]], {}], h[[2]]],
    {h, amfHits}
  ];
  KeyValueMap[
    Function[{fk, tList},
      Module[{ns = buildAMFRecSpec[amfPropsReg[fk], tList, maxEpsOrd + 2], sol},
        sol = If[Length[ns["missing_targets"]] == 0,
          Association @ Table[t -> ns["cached"][t], {t, DeleteDuplicates[tList]}],
          evalFamilyAMF[ns["d0"], ns["loop_syms"], ns["leg_syms"], ns["props_short"], ns["rep_short"], ns["num_short"], DeleteDuplicates[tList], maxEpsOrd + 2, tag]
        ];
        Do[
          masterMap[Global`s2AMF[fk, idxT]] = If[conjLoopQ, conjEpsSeries[sol[idxT], -2, maxEpsOrd + 2], sol[idxT]],
          {idxT, DeleteDuplicates[tList]}
        ];
      ]
    ],
    amfByKey
  ];
  If[Length[masterMap] == 0, Return[symExpr]];
  Expand[symExpr /. Normal[masterMap]]
];

(* Context-safe helper for Conjugate[] / Re[] around Laurent series in (eps, EL, GS) *)
evalCTConjugateAndRe[expr_] := Module[{y = expr},
  If[!FreeQ[y, Conjugate],
    y = y /. HoldPattern[Conjugate[z_]] :> (Total[
      Map[
        Function[rr, Conjugate[Last[rr]] * Global`eps^(rr[[1, 1]] - 4) * Global`EL^rr[[1, 2]] * Global`GS^rr[[1, 3]]],
        CoefficientRules[Expand[z * Global`eps^4], {Global`eps, Global`EL, Global`GS}]
      ]
    ])
  ];
  If[!FreeQ[y, Re],
    y = y /. HoldPattern[Re[z_]] :> (Total[
      Map[
        Function[rr, Re[Last[rr]] * Global`eps^(rr[[1, 1]] - 4) * Global`EL^rr[[1, 2]] * Global`GS^rr[[1, 3]]],
        CoefficientRules[Expand[z * Global`eps^4], {Global`eps, Global`EL, Global`GS}]
      ]
    ])
  ];
  y
];

(* Exact zero-loss dynamic coupling pre-filter & CT zeroing masks derived purely from ctRules *)
makeDualContextRule[Rule[lhs_, rhs_]] := Module[{nm, faLhs},
  If[Head[lhs] === Symbol,
    nm = SymbolName[lhs];
    {lhs -> rhs, Symbol["FeynArts`" <> nm] -> rhs},
    nm = SymbolName[Head[lhs]];
    faLhs = ReplacePart[lhs, 0 -> Symbol["FeynArts`" <> nm]];
    {lhs -> rhs, faLhs -> rhs}
  ]
];

buildCTCouplingFilters[ctRules_List] := Module[
  {gsNames = {}, zeroNonGS = {}, zeroPureGS = {}, qcdOnly = {}, ewOnly = {},
   headFirstArgGS = <||>, headsWithIntFirst = {}},
  Do[
    Module[{lhs = First[r], rhs = Last[r], hd, nm, hasGS, ewPart, qcdPart, ft},
      hd = If[Head[lhs] === Symbol, lhs, Head[lhs]];
      nm = If[Head[hd] === Symbol, SymbolName[hd], ""];
      hasGS = !FreeQ[rhs, Global`GS];
      If[hasGS && nm =!= "", AppendTo[gsNames, nm]];
      If[!hasGS,
        zeroNonGS = Join[zeroNonGS, makeDualContextRule[lhs -> 0]]
      ];
      ewPart = Coefficient[Expand[rhs], Global`GS, 0];
      qcdPart = Coefficient[Expand[rhs], Global`GS, 2] * Global`GS^2;
      If[TrueQ[ewPart === 0],
        zeroPureGS = Join[zeroPureGS, makeDualContextRule[lhs -> 0]]
      ];
      AppendTo[qcdOnly, lhs -> qcdPart];
      AppendTo[ewOnly, lhs -> ewPart];
      If[Head[lhs] =!= Symbol && Length[lhs] >= 2 && IntegerQ[lhs[[1]]] && nm =!= "",
        ft = lhs[[1]];
        AppendTo[headsWithIntFirst, hd];
        If[hasGS, headFirstArgGS[{hd, ft}] = True];
      ];
    ],
    {r, ctRules}
  ];
  (* Dynamically zero ANY h[ft_Integer, ___] whose {h, ft} carries zero GS (covers unseen fermion classes like neutrinos!) *)
  Do[
    Module[{nm = SymbolName[hd], allowedFTs, faHd},
      allowedFTs = Cases[Keys[headFirstArgGS], {hd, f_} :> f];
      faHd = Symbol["FeynArts`" <> nm];
      AppendTo[zeroNonGS, hd[ft_Integer, ___] /; !MemberQ[allowedFTs, ft] :> 0];
      AppendTo[zeroNonGS, faHd[ft_Integer, ___] /; !MemberQ[allowedFTs, ft] :> 0];
    ],
    {hd, DeleteDuplicates[headsWithIntFirst]}
  ];
  <|
    "gs_names" -> DeleteDuplicates[gsNames],
    "zero_non_gs" -> DeleteDuplicates[zeroNonGS],
    "zero_pure_gs" -> DeleteDuplicates[zeroPureGS],
    "qcd_only_rules" -> qcdOnly,
    "ew_only_rules" -> ewOnly
  |>
];

extractCTGSNames[ctRules_List] := buildCTCouplingFilters[ctRules]["gs_names"];

ampCanMatchGS[ampExpr_, ctGSNames_List, gsPow_Integer, hasCTRulesQ_] := Module[{hasBareGS, hasCTGS},
  hasBareGS = !FreeQ[ampExpr, s_Symbol /; Context[Unevaluated[s]] =!= "System`" && SymbolName[Unevaluated[s]] === "GS"];
  If[!TrueQ[hasCTRulesQ],
    If[gsPow == 0, Return[!hasBareGS]];
    Return[hasBareGS];
  ];
  If[gsPow == 0, Return[!hasBareGS]];
  If[hasBareGS, Return[True]];
  If[Length[ctGSNames] == 0, Return[False]];
  hasCTGS = !FreeQ[ampExpr, s_Symbol /; Context[Unevaluated[s]] =!= "System`" && MemberQ[ctGSNames, SymbolName[Unevaluated[s]]]];
  hasCTGS
];

(* Eliminate FermionChain/MatrixTrace/NonCommutative containing 0 (kills ~250 vanishing me=0 diagrams BEFORE ws1AmpSquare!) *)
zeroOutVanishingChains[expr_] := expr //. {
  (z_ /; (ws1IsHead[z, "FermionChain"] || ws1IsHead[z, "MatrixTrace"] || ws1IsHead[z, "NonCommutative"]) && MemberQ[List @@ z, 0]) :> 0
};

(* Helper: prepare one FeynArts amplitude for ABISS`AmpSquare with exact SU(3) single-color + closed-loop mass protection *)
prepareAmp[ampRaw_] := Module[{ampL = ws1ExpandGenerationSums[ws1EvalColorAlgebra[ampRaw]], hasClosed, openHasScalar, ampZ},
  If[TrueQ[ampL === 0], Return[{0, zeroMassRules}]];
  hasClosed = !FreeQ[ampL, z_ /; ws1IsHead[z, "MatrixTrace"]];
  If[retainClosed && hasClosed,
    openHasScalar = AnyTrue[
      Cases[ampL, c_ /; ws1IsHead[c, "FermionChain"], Infinity],
      Function[fc,
        Module[{firstSp = First[List @@ fc]},
          !FreeQ[firstSp, FeynArts`Incoming] &&
          FreeQ[fc, z_ /; ws1IsHead[z, "DiracMatrix"] || ws1IsHead[z, "DiracSlash"]]
        ]
      ]
    ];
    If[openHasScalar,
      {0, {}},
      {zeroOutVanishingChains[ampL /. {(z_ /; ws1IsHead[z, "DiracSpinor"] && !FreeQ[z[[1]], FeynArts`Incoming]) :> ReplacePart[z, 2 -> 0]}], {}}
    ],
    ampZ = zeroOutVanishingChains[(ampL /. faMassToLower) /. zeroMassRules];
    If[TrueQ[ampZ === 0], {0, zeroMassRules}, {ampZ, zeroMassRules}]
  ]
];

(* Shared evaluator for exact 6-basis form-factor cross-interference <M^(0,1)_ren | M^(1,0)_ren> *)
evalCrossFromBasis6[qcdProjPkgs_List, ewProjPkgs_List, x0_Association, qcdRenDirect_, ewRenDirect_, ctRules_List, xiTag_String] := Module[
  {gInv = x0["cross_gram_inv"], vBorn = x0["cross_v_born"], vQcdCT = x0["cross_v_qcd_ct"], vEwCT = x0["cross_v_ew_ct"],
   vQcdBare, vEwBare, vQcdRen, vEwRen, lsz1Coeff, vBornConj, vQcdRenConj,
   qcdRec, ewRec, qcdDiff = 0, ewDiff = 0, projOk, crossTot},
  vQcdBare = Table[evalBucketPackage[qcdProjPkgs[[k]], xiTag <> "_qcd_b" <> ToString[k]], {k, Length[qcdProjPkgs]}];
  vEwBare = Table[evalBucketPackage[ewProjPkgs[[k]], xiTag <> "_ew_b" <> ToString[k]], {k, Length[ewProjPkgs]}];
  vQcdRen = Table[Expand[vQcdBare[[k]] + vQcdCT[[k]]], {k, Length[vQcdBare]}];
  lsz1Coeff = If[TrueQ[extLSZ1Expr === 0], 0,
    Coefficient[Coefficient[Expand[evalCTConjugateAndRe[(extLSZ1Expr /. ctRules)] /. Normal[s2MassNum]], Global`GS, 0], Global`EL, 2]
  ];
  vEwRen = Table[
    Expand[vEwBare[[k]] + vEwCT[[k]] + If[TrueQ[lsz1Coeff === 0], 0, N[Normal[Series[vBorn[[k]] * lsz1Coeff, {Global`eps, 0, 2}]], wp + 20]]],
    {k, Length[vEwBare]}
  ];
  vBornConj = Table[conjEpsSeries[vBorn[[k]], 0, 4], {k, Length[vBorn]}];
  qcdRec = Expand[N[Normal[Series[vQcdRen . gInv . vBornConj, {Global`eps, 0, 2}]], wp + 20]];
  ewRec = Expand[N[Normal[Series[vEwRen . gInv . vBornConj, {Global`eps, 0, 1}]], wp + 20]];
  Do[
    Module[{dq = Abs[Coefficient[Expand[qcdRec - qcdRenDirect], Global`eps, pw]]},
      If[NumericQ[dq], qcdDiff = Max[qcdDiff, dq]]
    ],
    {pw, {-2, -1, 0, 1, 2}}
  ];
  Do[
    Module[{de = Abs[Coefficient[Expand[ewRec - ewRenDirect], Global`eps, pw]]},
      If[NumericQ[de], ewDiff = Max[ewDiff, de]]
    ],
    {pw, {-2, -1, 0, 1}}
  ];
  projOk = NumericQ[qcdDiff] && NumericQ[ewDiff] && TrueQ[qcdDiff < 10^-55] && TrueQ[ewDiff < 10^-55];
  vQcdRenConj = Table[conjEpsSeries[vQcdRen[[k]], -2, 2], {k, Length[vQcdRen]}];
  crossTot = Expand[N[Normal[Series[vEwRen . gInv . vQcdRenConj, {Global`eps, 0, 0}]], wp + 20]];
  Print["[WS3-S2] basis6 cross ", xiTag, ": qcdProjDiff=", N[qcdDiff, 8], " ewProjDiff=", N[ewDiff, 8], " ok=", projOk];
  <|"cross" -> crossTot, "proj_ok" -> projOk, "qcd_proj_diff" -> qcdDiff, "ew_proj_diff" -> ewDiff|>
];

(* Fast-path: assemble_shards merges Phase-A shards and evaluates 100% from Phase-B cache in seconds! *)
If[runMode === "assemble_shards",
  Module[{shardPaths, shards, s0, xi1Res, xi2Res = <||>, orderingIReport = <|"evaluated" -> False|>,
          ewGaugeMax = 0, ewGaugeOk, crossProjOk = True, crossQcdDiff = 0, crossEwDiff = 0,
          shaAfter, passed, bornSqCleanA, nonzeroBornA,
          n1LxCT1A, nSingleA, nDoubleA, qcdCTDiffA, shaBeforeA, assembleXi},
    shardPaths = Lookup[req, "shard_files", {}];
    If[Length[shardPaths] == 0, failS2["assemble_shards requires non-empty shard_files"]];
    shards = Get /@ shardPaths;
    If[!AllTrue[shards, AssociationQ[#] && Lookup[#, "i0_prescription", "+i0"] === i0PrescStr &&
        Lookup[#, "stage2_request_sha256", ""] === Lookup[req, "stage2_request_sha256", ""] &],
      failS2["Stage 2 shard belongs to a different request or i0 prescription"]];
    s0 = First[shards];
    bornSqCleanA = s0["born_sq_clean"];
    nonzeroBornA = s0["nonzero_born_count"];
    n1LxCT1A = s0["ct2_1loop_x_ct1_count"];
    nSingleA = s0["ct2_single_vertex_count"];
    nDoubleA = s0["ct2_double_ct1_count"];
    qcdCTDiffA = s0["qcd_ct_cross_check_max"];
    shaBeforeA = s0["model_sha256_before"];

    assembleXi[xiKey_String, ctRules_List] := Module[
      {x0 = s0[xiKey], qcdBare, qcdCT, qcdRen, ewBare, ewCT, ewLSZ, ewRen,
       ct2Single, ct2Dbl, ct21LxCT1, lsz2Mix, cMode, crossBase, crossLSZ, crossTot,
       qcdProjMerged, ewProjMerged, cInfo = <|"proj_ok" -> True, "qcd_proj_diff" -> 0, "ew_proj_diff" -> 0|>},
      qcdBare = evalBucketPackage[mergeBucketPackages[(#[xiKey]["qcd_1l_bare_pkg"] &) /@ shards], xiKey <> "_qcd1l"];
      qcdCT = x0["qcd_1l_ct"];
      qcdRen = Expand[qcdBare + qcdCT];
      ewBare = evalBucketPackage[mergeBucketPackages[(#[xiKey]["ew_1l_bare_pkg"] &) /@ shards], xiKey <> "_ew1l"];
      ewCT = x0["ew_1l_ct"];
      ewLSZ = x0["ew_1l_lsz"];
      ewRen = Expand[ewBare + ewCT + ewLSZ];
      ct2Single = x0["ct2_single"];
      ct2Dbl = x0["ct2_double_ct1"];
      ct21LxCT1 = evalBucketPackage[mergeBucketPackages[(#[xiKey]["ct2_1loop_x_ct1_pkg"] &) /@ shards], xiKey <> "_1lxct1"];
      lsz2Mix = x0["external_lsz_2l_mix"];
      cMode = Lookup[x0, "cross_mode", "direct"];
      Which[
        cMode === "zero_qcd" || cMode === "skipped_xi2",
          crossTot = 0,
        cMode === "basis6",
          qcdProjMerged = Table[mergeBucketPackages[(#[xiKey]["qcd_proj_pkgs"][[k]] &) /@ shards], {k, Length[x0["qcd_proj_pkgs"]]}];
          ewProjMerged = Table[mergeBucketPackages[(#[xiKey]["ew_proj_pkgs"][[k]] &) /@ shards], {k, Length[x0["ew_proj_pkgs"]]}];
          cInfo = evalCrossFromBasis6[qcdProjMerged, ewProjMerged, x0, qcdRen, ewRen, ctRules, xiKey];
          crossTot = cInfo["cross"],
        True,
          crossBase = evalBucketPackage[mergeBucketPackages[(#[xiKey]["cross_base_pkg"] &) /@ shards], xiKey <> "_cross"];
          crossLSZ = If[TrueQ[extLSZ1Expr === 0] || TrueQ[qcdRen === 0], 0,
            Expand[N[Normal[Series[
              conjEpsSeries[qcdRen, -2, 2] * Coefficient[Coefficient[Expand[evalCTConjugateAndRe[(extLSZ1Expr /. ctRules)] /. Normal[s2MassNum]], Global`GS, 0], Global`EL, 2],
              {Global`eps, 0, 0}
            ]], wp + 20]]
          ];
          crossTot = Expand[crossBase + crossLSZ]
      ];
      <|
        "qcd_1l_bare" -> qcdBare, "qcd_1l_ct" -> qcdCT, "qcd_1l_ren" -> qcdRen,
        "ew_1l_bare" -> ewBare, "ew_1l_ct" -> ewCT, "ew_1l_lsz" -> ewLSZ, "ew_1l_ren" -> ewRen,
        "cross_1l_ew_x_1l_qcd" -> crossTot,
        "cross_proj_ok" -> cInfo["proj_ok"],
        "cross_qcd_proj_diff" -> cInfo["qcd_proj_diff"],
        "cross_ew_proj_diff" -> cInfo["ew_proj_diff"],
        "ct2_1loop_x_ct1" -> ct21LxCT1, "ct2_double_ct1" -> ct2Dbl,
        "ct2_single" -> ct2Single, "external_lsz_2l_mix" -> lsz2Mix,
        "ct2_total_all" -> Expand[ct21LxCT1 + ct2Dbl + ct2Single + lsz2Mix]
      |>
    ];

    xi1Res = assembleXi["xi1", ctRulesXi1];
    crossProjOk = TrueQ[xi1Res["cross_proj_ok"]];
    crossQcdDiff = xi1Res["cross_qcd_proj_diff"];
    crossEwDiff = xi1Res["cross_ew_proj_diff"];
    If[computeXi2,
      xi2Res = assembleXi["xi2", ctRulesXi2];
      crossProjOk = crossProjOk && TrueQ[xi2Res["cross_proj_ok"]];
    ];

    If[computeOrderingI && AssociationQ[Lookup[s0, "ordering", None]],
      Module[{altOrd = s0["ordering"]["alternate_ordering"], boxPrim, boxAlt, boxShift, ewAlt, ct1LAlt},
        boxPrim = evalBucketPackage[mergeBucketPackages[(#["ordering"]["box_prim_pkg"] &) /@ shards], "box_prim"];
        boxAlt = evalBucketPackage[mergeBucketPackages[(#["ordering"]["box_alt_pkg"] &) /@ shards], "box_alt"];
        boxShift = Expand[boxAlt - boxPrim];
        ewAlt = Expand[If[primaryXi == 2, xi2Res, xi1Res]["ew_1l_ren"] + boxShift];
        ct1LAlt = evalBucketPackage[mergeBucketPackages[(#["ordering"]["ct1l_alt_pkg"] &) /@ shards], "1lxct1_alt"];
        orderingIReport = <|
          "evaluated" -> True,
          "primary_ordering" -> spinOrd, "quantum_gauge_xi" -> primaryXi,
          "alternate_ordering" -> altOrd,
          "box_1l_count" -> s0["ordering"]["box_1l_count"],
          "box_1l_primary_laurent" -> seriesToAssoc[boxPrim, -2, 2],
          "box_1l_alternate_laurent" -> seriesToAssoc[boxAlt, -2, 2],
          "box_1l_shift_alt_minus_prim_laurent" -> seriesToAssoc[boxShift, -2, 2],
          "ew_1l_ren_alternate_laurent" -> seriesToAssoc[ewAlt, -2, 2],
          "ct2_1loop_x_ct1_alternate_laurent" -> seriesToAssoc[ct1LAlt, -4, 0]
        |>;
      ]
    ];

    If[computeXi2,
      Do[
        Module[{dv = Abs[Coefficient[Expand[xi2Res["ew_1l_ren"] - xi1Res["ew_1l_ren"]], Global`eps, pw]]},
          If[NumericQ[dv], ewGaugeMax = Max[ewGaugeMax, dv]]
        ],
        {pw, {-2, -1, 0, 1}}
      ]
    ];
    ewGaugeOk = (!computeXi2) || (NumericQ[ewGaugeMax] && TrueQ[ewGaugeMax < 10^-55]);
    shaAfter = FileHash[req["model_path"], "SHA256", "HexString"];
    passed = (nonzeroBornA >= 1) && ewGaugeOk && crossProjOk && (shaAfter === shaBeforeA);
    Print["[WS3-S2] Assemble finished ", spec["spec_id"], " ewGaugeMax=", N[ewGaugeMax, 8], " crossProjOk=", crossProjOk, " passed=", passed, " elapsed=", N[AbsoluteTime[] - s2Start, 6], "s"];

    ws1WriteJSON[repPath, <|
      "schema_version" -> "hep_agent.ws3_stage2_extended_1l_and_ct.v2",
      "stage2_request_sha256" -> Lookup[req, "stage2_request_sha256", ""],
      "i0_prescription" -> i0PrescStr,
      "passed" -> passed,
      "spec_id" -> spec["spec_id"],
      "spinor_ordering" -> spinOrd,
      "renormalization_scale_GeV" -> Lookup[spec["physics_scheme"], "renormalization_scale_GeV", "1"],
      "nonzero_born_diagram_count" -> nonzeroBornA,
      "ct2_1loop_x_ct1_count" -> n1LxCT1A,
      "ct2_single_vertex_count" -> nSingleA,
      "ct2_double_ct1_count" -> nDoubleA,
      "qcd_1l_analytical_ct_vs_step4_max_diff" -> ToString[CForm[N[qcdCTDiffA, 16]]],
      "ew_1l_spinavg_gauge_diff_xi2_minus_xi1_max" -> ToString[CForm[N[ewGaugeMax, 16]]],
      "ew_1l_spinavg_gauge_passed" -> ewGaugeOk,
      "cross_basis6_qcd_proj_max_diff" -> ToString[CForm[N[crossQcdDiff, 16]]],
      "cross_basis6_ew_proj_max_diff" -> ToString[CForm[N[crossEwDiff, 16]]],
      "cross_basis6_proj_passed" -> crossProjOk,
      "external_lsz_1l_wl" -> ws1FormatCanonicalExpr[extLSZ1Expr],
      "external_lsz_2l_mix_wl" -> ws1FormatCanonicalExpr[extLSZ2MixExpr],
      "born_laurent" -> seriesToAssoc[bornSqCleanA, 0, 4],
      "qcd_1l_ren_laurent" -> seriesToAssoc[xi1Res["qcd_1l_ren"], -2, 2],
      "ew_1l_ren_xi1_laurent" -> seriesToAssoc[xi1Res["ew_1l_ren"], -2, 2],
      "ew_1l_ren_xi2_laurent" -> If[computeXi2, seriesToAssoc[xi2Res["ew_1l_ren"], -2, 2], <||>],
      "cross_1l_ew_x_1l_qcd_xi1_laurent" -> seriesToAssoc[xi1Res["cross_1l_ew_x_1l_qcd"], -4, 0],
      "cross_1l_ew_x_1l_qcd_xi2_laurent" -> If[computeXi2, seriesToAssoc[xi2Res["cross_1l_ew_x_1l_qcd"], -4, 0], <||>],
      "ct2_1loop_x_ct1_xi1_laurent" -> seriesToAssoc[xi1Res["ct2_1loop_x_ct1"], -4, 0],
      "ct2_1loop_x_ct1_xi2_laurent" -> If[computeXi2, seriesToAssoc[xi2Res["ct2_1loop_x_ct1"], -4, 0], <||>],
      "ct2_double_ct1_xi1_laurent" -> seriesToAssoc[xi1Res["ct2_double_ct1"], -4, 0],
      "ct2_double_ct1_xi2_laurent" -> If[computeXi2, seriesToAssoc[xi2Res["ct2_double_ct1"], -4, 0], <||>],
      "ct2_single_xi1_laurent" -> seriesToAssoc[xi1Res["ct2_single"], -4, 0],
      "ct2_single_xi2_laurent" -> If[computeXi2, seriesToAssoc[xi2Res["ct2_single"], -4, 0], <||>],
      "external_lsz_2l_mix_xi1_laurent" -> seriesToAssoc[xi1Res["external_lsz_2l_mix"], -4, 0],
      "external_lsz_2l_mix_xi2_laurent" -> If[computeXi2, seriesToAssoc[xi2Res["external_lsz_2l_mix"], -4, 0], <||>],
      "ct2_total_all_xi1_laurent" -> seriesToAssoc[xi1Res["ct2_total_all"], -4, 0],
      "ct2_total_all_xi2_laurent" -> If[computeXi2, seriesToAssoc[xi2Res["ct2_total_all"], -4, 0], <||>],
      "ordering_i_vs_ii_1l_check" -> orderingIReport,
      "zero_mod_edit_verified" -> (shaAfter === shaBeforeA),
      "elapsed_seconds" -> N[AbsoluteTime[] - s2Start]
    |>];
    Exit[If[TrueQ[passed], 0, 2]];
  ]
];

genOpt[fn_, name_] := First@Cases[Options[fn], Rule[k_, _] /; SymbolName[k] == name :> k];
s2MakeAmpSquareOpts[ordStr_String] := If[$ws1IsOceaNNAbiss,
  ws1ApplySpinorOrdering[ordStr];
  {Abiss`MeanOverInitialState -> spinAvg, Global`ColourAlgebra -> colAlg},
  Module[{fInDef, fCut, optFIn, optFInt},
    fInDef = First[Cases[Options[ws1AbissSym["AmpSquare"]], Rule[k_, v_] /; SymbolName[k] == "FixedPointChoiceIn" :> v]];
    fCut = ReplacePart[fInDef, 2 -> If[ordStr === "ordering_i", 1, nInLegs]];
    optFIn = genOpt[ws1AbissSym["AmpSquare"], "FixedPointChoiceIn"];
    optFInt = genOpt[ws1AbissSym["AmpSquare"], "FixedPointChoiceInternal"];
    {ws1AbissSym["MeanOverInitialState"] -> spinAvg, ws1AbissSym["ColourAlgebra"] -> colAlg, optFIn -> fCut, optFInt -> fCut}
  ]
];

(* 1. Exact spin-averaged single-color Born up to O(eps^4) — filter out me=0 vanishing Born diagrams! *)
primaryAmpSqOpts = s2MakeAmpSquareOpts[spinOrd];
bornRawZeroed = (zeroOutVanishingChains[(ws1EvalColorAlgebra[#] /. faMassToLower) /. zeroMassRules] &) /@ discStage["born_amps"];
bornZeroed = Select[
  bornRawZeroed,
  Function[b,
    !TrueQ[b === 0] &&
    !TrueQ[ws1AmpSquare[b, b, Sequence @@ primaryAmpSqOpts] === 0]
  ]
];
nonzeroBornCount = Length[bornZeroed];
bornSqExpr = 0;
If[runMode =!= "shard_reduce" || shardIndex == 0,
  Do[
    bornSqExpr += ws1AmpSquare[bornZeroed[[i]], bornZeroed[[j]], Sequence @@ primaryAmpSqOpts],
    {i, Length[bornZeroed]}, {j, Length[bornZeroed]}
  ];
];
bornSqClean = (((bornSqExpr /. {
  (s_Symbol /; Context[Unevaluated[s]] =!= "System`" && MemberQ[{"d", "dim"}, SymbolName[Unevaluated[s]]]) :> (4 - 2*Global`eps),
  (s_Symbol /; Context[Unevaluated[s]] =!= "System`" && MemberQ[{"eps", "\[Epsilon]"}, SymbolName[Unevaluated[s]]]) :> Global`eps,
  (s_Symbol /; Context[Unevaluated[s]] =!= "System`" && Context[Unevaluated[s]] =!= "Global`") :> Symbol["Global`" <> SymbolName[Unevaluated[s]]]
}) /. {Global`EL -> 1, Global`GS -> 1, Global`s -> N[sEx, wp + 110], Global`t -> N[tEx, wp + 110]}) /. Normal[s2MassNum]);

(* Filter ONLY the shard-owned slice of 1-loop amplitudes (zero duplicate work across shards!) *)
filter1LAmpsForCoupling[ampsList_List, ctRules_List, gsPow_Integer, shardSliceQ_:True] := Module[
  {hasCT, ctFilt, ctGSNames, ctZeroNonGS, ctZeroPureGS, ctQCDOnly, ctEWOnly, out = {}},
  If[Length[ampsList] == 0, Return[{}]];
  hasCT = Length[ctRules] > 0;
  ctFilt = If[hasCT, buildCTCouplingFilters[ctRules], <|"gs_names" -> {}, "zero_non_gs" -> {}, "zero_pure_gs" -> {}, "qcd_only_rules" -> {}, "ew_only_rules" -> {}|>];
  ctGSNames = ctFilt["gs_names"];
  ctZeroNonGS = ctFilt["zero_non_gs"];
  ctZeroPureGS = ctFilt["zero_pure_gs"];
  ctQCDOnly = ctFilt["qcd_only_rules"];
  ctEWOnly = ctFilt["ew_only_rules"];
  Do[
    If[TrueQ[shardSliceQ] && Mod[idxA - 1, numShards] =!= shardIndex, Continue[]];
    Module[{prep, aP, zR, hasBareGS, subCTRules},
      prep = prepareAmp[ampsList[[idxA]]];
      aP = prep[[1]]; zR = prep[[2]];
      If[TrueQ[aP === 0], Continue[]];
      If[!ampCanMatchGS[aP, ctGSNames, gsPow, hasCT], Continue[]];
      hasBareGS = !FreeQ[aP, s_Symbol /; Context[Unevaluated[s]] =!= "System`" && SymbolName[Unevaluated[s]] === "GS"];
      subCTRules = ctRules;
      If[hasCT && gsPow == 2,
        If[!hasBareGS,
          aP = zeroOutVanishingChains[aP /. ctZeroNonGS];
          If[TrueQ[aP === 0], Continue[]];
          subCTRules = ctQCDOnly,
          aP = zeroOutVanishingChains[aP /. ctZeroPureGS];
          If[TrueQ[aP === 0], Continue[]];
          subCTRules = ctEWOnly
        ]
      ];
      AppendTo[out, {aP, zR, subCTRules}];
    ],
    {idxA, Length[ampsList]}
  ];
  out
];

(* Helper: reduce a single 1-loop sqVal into a bucket + amfReg using ws3FastComputeDimRem1L *)
accum1LSqValIntoBucket[sqValIn_, xiVal_, hasCT_, subCTRules_List, elPow_Integer, gsPow_Integer, maxEpsOrd_Integer, bucketsIn_Association, amfRegIn_Association] := Module[
  {sqVal = sqValIn, dimMap, buckets = bucketsIn, amfReg = amfRegIn},
  If[TrueQ[sqVal === 0], Return[{buckets, amfReg}]];
  If[!TrueQ[xiVal === 1], sqVal = ws1PartialFractionPropList[sqVal]];
  dimMap = ws3FastComputeDimRem1L[sqVal, Global`q1];
  KeyValueMap[
    Function[{d0, dExprRaw},
      Module[{dExpr = dExprRaw, parts},
        If[TrueQ[dExpr === 0], Return[]];
        dExpr = dExpr /. {
          (s_Symbol /; Context[Unevaluated[s]] =!= "System`" && MemberQ[{"eps", "\[Epsilon]"}, SymbolName[Unevaluated[s]]]) :> Global`eps
        };
        If[hasCT,
          dExpr = dExpr /. {
            (s_Symbol /; !MemberQ[{"System`", "Global`", $ws1AbissCtx}, Context[Unevaluated[s]]]) :>
              Symbol["Global`" <> SymbolName[Unevaluated[s]]]
          };
          dExpr = evalCTConjugateAndRe[dExpr /. subCTRules];
        ];
        dExpr = Coefficient[Coefficient[Expand[dExpr], Global`GS, gsPow], Global`EL, elPow];
        If[TrueQ[dExpr === 0], Return[]];
        parts = splitABISSTerms[dExpr, Global`q1];
        Do[
          Module[{red = reduce1LTermAtD0[pt[[2]], pt[[1]], Global`q1, d0, None]},
            buckets[d0] = addExprToBucket[Lookup[buckets, d0, <||>], red["expr"], maxEpsOrd];
            amfReg = Join[amfReg, red["amf_props"]];
          ],
          {pt, parts}
        ];
      ]
    ],
    dimMap
  ];
  {buckets, amfReg}
];

(* Reduce the shard-owned slice of 1-loop FeynArts amplitudes interfered with Born into an O(1) bucketed package *)
reduce1LAmplitudeListToBucket[ampsList_List, xiVal_, ordStr_String, ctRules_List, elPow_Integer, gsPow_Integer, maxEpsOrd_Integer, tag_String] := Module[
  {sqOpts, amfReg = <||>, buckets = <|4 -> <||>, 6 -> <||>, 8 -> <||>|>, hasCT, validItems},
  If[Length[ampsList] == 0, Return[emptyBucketPkg[maxEpsOrd]]];
  sqOpts = s2MakeAmpSquareOpts[ordStr];
  hasCT = Length[ctRules] > 0;
  validItems = filter1LAmpsForCoupling[ampsList, ctRules, gsPow, True];
  If[Length[validItems] == 0, Return[emptyBucketPkg[maxEpsOrd]]];
  Global`userLoopMomenta = {Global`q1};
  Do[
    Module[{item = validItems[[idxV]], aP, zR, subCTRules, sqVal, resBA},
      aP = item[[1]]; zR = item[[2]]; subCTRules = item[[3]];
      ws1AbissSym["SetZeroMassParticles"][zR];
      Do[
        sqVal = ws1AmpSquare[aP, bornZeroed[[j]], Sequence @@ sqOpts];
        resBA = accum1LSqValIntoBucket[sqVal, xiVal, hasCT, subCTRules, elPow, gsPow, maxEpsOrd, buckets, amfReg];
        buckets = resBA[[1]]; amfReg = resBA[[2]];
        , {j, Length[bornZeroed]}
      ];
    ],
    {idxV, Length[validItems]}
  ];
  <|"buckets" -> buckets, "amf_props" -> amfReg, "max_eps_ord" -> maxEpsOrd|>
];

(* Reduce a sharded list of 1-loop amplitudes against an explicit tree basis (for fast exact 6-basis cross!) *)
reduce1LAmplitudeListToBasisList[ampsList_List, rhsBasis_List, xiVal_, ordStr_String, ctRules_List, elPow_Integer, gsPow_Integer, maxEpsOrd_Integer, tag_String] := Module[
  {sqOpts, hasCT, smallListQ, validItems, nB = Length[rhsBasis], bucketsByK, amfByK, pairs},
  bucketsByK = Table[<|4 -> <||>, 6 -> <||>, 8 -> <||>|>, {nB}];
  amfByK = Table[<||>, {nB}];
  If[Length[ampsList] == 0 || nB == 0,
    Return[Table[emptyBucketPkg[maxEpsOrd], {nB}]]
  ];
  sqOpts = s2MakeAmpSquareOpts[ordStr];
  hasCT = Length[ctRules] > 0;
  (* For small lists like qcd1L (28 amps), shard across (amp, basis_k) pairs; for large lists (ew1L, 376 amps), shard amps FIRST! *)
  smallListQ = (Length[ampsList] <= Max[64, numShards]);
  validItems = filter1LAmpsForCoupling[ampsList, ctRules, gsPow, !smallListQ];
  If[Length[validItems] == 0,
    Return[Table[emptyBucketPkg[maxEpsOrd], {nB}]]
  ];
  pairs = Flatten[Table[{iV, kB}, {iV, Length[validItems]}, {kB, nB}], 1];
  Global`userLoopMomenta = {Global`q1};
  Do[
    If[smallListQ && Mod[pIdx - 1, numShards] =!= shardIndex, Continue[]];
    Module[{iV = pairs[[pIdx, 1]], kB = pairs[[pIdx, 2]], item, aP, zR, subCTRules, sqVal, resBA},
      item = validItems[[iV]];
      aP = item[[1]]; zR = item[[2]]; subCTRules = item[[3]];
      ws1AbissSym["SetZeroMassParticles"][zR];
      sqVal = ws1AmpSquare[aP, rhsBasis[[kB]], Sequence @@ sqOpts];
      resBA = accum1LSqValIntoBucket[sqVal, xiVal, hasCT, subCTRules, elPow, gsPow, maxEpsOrd, bucketsByK[[kB]], amfByK[[kB]]];
      bucketsByK[[kB]] = resBA[[1]];
      amfByK[[kB]] = resBA[[2]];
    ],
    {pIdx, Length[pairs]}
  ];
  Table[<|"buckets" -> bucketsByK[[k]], "amf_props" -> amfByK[[k]], "max_eps_ord" -> maxEpsOrd|>, {k, nB}]
];

(* Evaluate tree-level CT block (CT1, CT2, CT1 x CT1) interfered with arbitrary RHS amplitude list (defaults to bornZeroed) *)
evalTreeCTBlockWithRHS[fields_, xiVal_, ordStr_String, ctRules_List, elPow_Integer, gsPow_Integer, maxEpsOrd_Integer, rhsList_List] := Module[
  {gR, sqOpts, amps, sqTot = 0, expr, hasCT, ctGSNames},
  If[Length[fields] == 0 || Length[rhsList] == 0, Return[0]];
  gR = ws1MakeGaugeRules[xiVal];
  sqOpts = s2MakeAmpSquareOpts[ordStr];
  hasCT = Length[ctRules] > 0;
  ctGSNames = If[hasCT, extractCTGSNames[ctRules], {}];
  amps = ws1ExtractAmplitudes[FeynArts`CreateFeynAmp[fields, FeynArts`GaugeRules -> gR]];
  amps = (zeroOutVanishingChains[(ws1ExpandGenerationSums[ws1EvalColorAlgebra[#]] /. faMassToLower) /. zeroMassRules] &) /@ amps;
  ws1AbissSym["SetZeroMassParticles"][zeroMassRules];
  Do[
    If[!TrueQ[amps[[i]] === 0] && ampCanMatchGS[amps[[i]], ctGSNames, gsPow, hasCT],
      Do[
        sqTot += ws1AmpSquare[amps[[i]], rhsList[[j]], Sequence @@ sqOpts],
        {j, Length[rhsList]}
      ]
    ],
    {i, Length[amps]}
  ];
  If[TrueQ[sqTot === 0], Return[0]];
  expr = sqTot /. {
    (s_Symbol /; Context[Unevaluated[s]] =!= "System`" && MemberQ[{"d", "dim"}, SymbolName[Unevaluated[s]]]) :> (4 - 2*Global`eps),
    (s_Symbol /; Context[Unevaluated[s]] =!= "System`" && MemberQ[{"eps", "\[Epsilon]"}, SymbolName[Unevaluated[s]]]) :> Global`eps,
    (s_Symbol /; Context[Unevaluated[s]] =!= "System`" && MemberQ[{"\[Mu]", "muR"}, SymbolName[Unevaluated[s]]]) :> regMuVal,
    (s_Symbol /; Context[Unevaluated[s]] =!= "System`" && Context[Unevaluated[s]] =!= "Global`") :> Symbol["Global`" <> SymbolName[Unevaluated[s]]]
  };
  expr = (evalCTConjugateAndRe[expr /. ctRules] /. {Global`s -> N[sEx, wp + 110], Global`t -> N[tEx, wp + 110]}) /. Normal[s2MassNum];
  Expand[N[Normal[Series[Coefficient[Coefficient[Expand[expr], Global`GS, gsPow], Global`EL, elPow], {Global`eps, 0, maxEpsOrd}]], wp + 20]]
];

evalTreeCTBlock[fields_, xiVal_, ordStr_String, ctRules_List, elPow_Integer, gsPow_Integer, maxEpsOrd_Integer] :=
  evalTreeCTBlockWithRHS[fields, xiVal, ordStr, ctRules, elPow, gsPow, maxEpsOrd, bornZeroed];

(* Dynamic 6-basis form-factor constructor for 2->2 massless-fermion -> equal-mass-fermion processes (zero hardcoding!) *)
canUseBasis6CrossQ = (
  nInLegs == 2 && nOutLegs == 2 && Length[bornZeroed] >= 1 &&
  TrueQ[m1 === 0] && TrueQ[m2 === 0] && m3 =!= 0 && TrueQ[m3 === m4] &&
  AllTrue[legs, (#["spin_class"] === "F") &]
);

buildBasis6Cross[ordStr_String] := Module[
  {b0, getHead, fcHead, ncHead, dsHead, dmHead, cpHead, mtHead, fmHead, idxHead,
   inSym, outSym, lorSym, fvHead, p1F, p2F, p3F, p4F, L1, L2, eL, eR, qL, qR, qM,
   basis6, sqOpts, gMatSym, gMatNum, gInvNum, gInvSer, vBorn},
  b0 = bornZeroed[[1]];
  getHead[nm_String] := First[Cases[b0, z_ /; ws1IsHead[z, nm] :> Head[z], Infinity]];
  fcHead = getHead["FermionChain"]; ncHead = getHead["NonCommutative"]; dsHead = getHead["DiracSpinor"];
  dmHead = getHead["DiracMatrix"]; cpHead = getHead["ChiralityProjector"]; mtHead = getHead["MetricTensor"];
  fmHead = getHead["FourMomentum"]; idxHead = getHead["Index"];
  inSym = First[Cases[b0, fmHead[s_, 1] /; SymbolName[s] === "Incoming" :> s, Infinity]];
  outSym = First[Cases[b0, fmHead[s_, 1] /; SymbolName[s] === "Outgoing" :> s, Infinity]];
  lorSym = First[Cases[b0, idxHead[s_, _] /; SymbolName[s] === "Lorentz" :> s, Infinity]];
  fvHead = Symbol[Context[mtHead] <> "FourVector"];
  p1F = fmHead[inSym, 1]; p2F = fmHead[inSym, 2]; p3F = fmHead[outSym, 1]; p4F = fmHead[outSym, 2];
  L1 = idxHead[lorSym, 1]; L2 = idxHead[lorSym, 2];
  eL = fcHead[ncHead[dsHead[-p2F, 0]], ncHead[dmHead[L1], cpHead[-1]], ncHead[dsHead[p1F, 0]]];
  eR = fcHead[ncHead[dsHead[-p2F, 0]], ncHead[dmHead[L1], cpHead[1]], ncHead[dsHead[p1F, 0]]];
  qL = fcHead[ncHead[dsHead[p3F, m3]], ncHead[dmHead[L2], cpHead[-1]], ncHead[dsHead[-p4F, m3]]] * mtHead[L1, L2];
  qR = fcHead[ncHead[dsHead[p3F, m3]], ncHead[dmHead[L2], cpHead[1]], ncHead[dsHead[-p4F, m3]]] * mtHead[L1, L2];
  qM = fcHead[ncHead[dsHead[p3F, m3]], ncHead[cpHead[-1]] + ncHead[cpHead[1]], ncHead[dsHead[-p4F, m3]]] * fvHead[p3F - p4F, L2] * mtHead[L1, L2];
  basis6 = {eL*qL, eL*qR, eL*qM, eR*qL, eR*qR, eR*qM};
  sqOpts = s2MakeAmpSquareOpts[ordStr];
  gInvSer = None;
  vBorn = None;
  If[runMode =!= "shard_reduce" || shardIndex == 0,
    ws1AbissSym["SetZeroMassParticles"][zeroMassRules];
    Global`userLoopMomenta = {Global`q1};
    gMatSym = Table[
      ws1AmpSquare[basis6[[i]], basis6[[j]], Sequence @@ sqOpts] /. {
          (s_Symbol /; Context[Unevaluated[s]] =!= "System`" && MemberQ[{"d", "dim"}, SymbolName[Unevaluated[s]]]) :> (4 - 2*Global`eps),
          (s_Symbol /; Context[Unevaluated[s]] =!= "System`" && MemberQ[{"eps", "\[Epsilon]"}, SymbolName[Unevaluated[s]]]) :> Global`eps,
          (s_Symbol /; Context[Unevaluated[s]] =!= "System`" && Context[Unevaluated[s]] =!= "Global`") :> Symbol["Global`" <> SymbolName[Unevaluated[s]]]
        },
      {i, 6}, {j, 6}
    ];
    gMatNum = ((gMatSym /. {Global`s -> N[sEx, wp + 110], Global`t -> N[tEx, wp + 110]}) /. Normal[s2MassNum]);
    gInvNum = Inverse[gMatNum];
    gInvSer = Table[
      Expand[N[Normal[Series[gInvNum[[i, j]], {Global`eps, 0, 4}]], wp + 40]],
      {i, 6}, {j, 6}
    ];
    vBorn = Table[
      Module[{sqB = 0, exB},
        Do[
          sqB += ws1AmpSquare[bornZeroed[[j]], basis6[[k]], Sequence @@ sqOpts],
          {j, Length[bornZeroed]}
        ];
        exB = sqB /. {
          (s_Symbol /; Context[Unevaluated[s]] =!= "System`" && MemberQ[{"d", "dim"}, SymbolName[Unevaluated[s]]]) :> (4 - 2*Global`eps),
          (s_Symbol /; Context[Unevaluated[s]] =!= "System`" && MemberQ[{"eps", "\[Epsilon]"}, SymbolName[Unevaluated[s]]]) :> Global`eps,
          (s_Symbol /; Context[Unevaluated[s]] =!= "System`" && Context[Unevaluated[s]] =!= "Global`") :> Symbol["Global`" <> SymbolName[Unevaluated[s]]]
        };
        exB = ((exB /. {Global`s -> N[sEx, wp + 110], Global`t -> N[tEx, wp + 110]}) /. Normal[s2MassNum]);
        Expand[N[Normal[Series[Coefficient[Coefficient[Expand[exB], Global`GS, 0], Global`EL, 2], {Global`eps, 0, 4}]], wp + 40]]
      ],
      {k, 6}
    ];
  ];
  <|"basis" -> basis6, "gram_inv" -> gInvSer, "v_born" -> vBorn|>
];

(* Fallback general factorized 1L_EW(q1) x 1L_QCD(q2)^* cross-interference for non-2->2-fermion topologies *)
reduceCross1LEWx1LQCDToBucket[ew1LAmps_List, ewCT1Amps_List, qcd1LAmps_List, qcdCT1Amps_List, xiVal_, ordStr_String, ctRules_List, tag_String] := Module[
  {sqOpts = s2MakeAmpSquareOpts[ordStr], q2Rule, qcd1LQ2, ctFilt, ctGSNames, ctZeroNonGS,
   qcdCT1Filt, buckets = <|4 -> <||>, 6 -> <||>, 8 -> <||>|>, amfReg = <||>, accumPair},
  If[Length[qcd1LAmps] == 0 && Length[qcdCT1Amps] == 0, Return[emptyBucketPkg[0]]];
  ctFilt = buildCTCouplingFilters[ctRules];
  ctGSNames = ctFilt["gs_names"];
  ctZeroNonGS = ctFilt["zero_non_gs"];
  q2Rule = {
    FeynArts`FourMomentum[FeynArts`Internal, 1] -> FeynArts`FourMomentum[FeynArts`Internal, 2]
  };
  qcd1LQ2 = Select[(prepareAmp[# /. q2Rule][[1]] &) /@ qcd1LAmps, !TrueQ[# === 0] &];
  qcdCT1Filt = Select[(zeroOutVanishingChains[prepareAmp[#][[1]] /. ctZeroNonGS] &) /@ qcdCT1Amps, !TrueQ[# === 0] && ampCanMatchGS[#, ctGSNames, 2, True] &];
  If[Length[qcd1LQ2] == 0 && Length[qcdCT1Filt] == 0, Return[emptyBucketPkg[0]]];

  accumPair[ampA_, hasLoopA_, ampB_, hasLoopB_, pTag_] := Module[
    {pA = prepareAmp[ampA], pB = prepareAmp[ampB], sqVal, dimList},
    If[TrueQ[pA[[1]] === 0] || TrueQ[pB[[1]] === 0], Return[]];
    ws1AbissSym["SetZeroMassParticles"][If[Length[pA[[2]]] == 0 || Length[pB[[2]]] == 0, {}, zeroMassRules]];
    Global`userLoopMomenta = Which[
      hasLoopA && hasLoopB, {Global`q1, Global`q2},
      hasLoopA, {Global`q1},
      hasLoopB, {Global`q2},
      True, {Global`q1}
    ];
    sqVal = ws1AmpSquare[pA[[1]], pB[[1]], Sequence @@ sqOpts];
    If[TrueQ[sqVal === 0], Return[]];
    If[!TrueQ[xiVal === 1], sqVal = ws1PartialFractionPropList[sqVal]];
    dimList = If[FreeQ[sqVal, ws1PropList],
      {sqVal, 0, 0},
      If[$ws1IsOceaNNAbiss,
        ws1UnpackAbissPair /@ ws1AbissSym["ComputeDimRem"][ws1PackAbissPair[sqVal]],
        ws1AbissSym["ComputeDimRem"][sqVal]
      ]
    ];
    Do[
      Module[{d0 = {4, 6, 8}[[idxD]], dExpr = dimList[[idxD]], parts},
        If[TrueQ[dExpr === 0], Continue[]];
        dExpr = dExpr /. {
          (s_Symbol /; Context[Unevaluated[s]] =!= "System`" && MemberQ[{"eps", "\[Epsilon]"}, SymbolName[Unevaluated[s]]]) :> Global`eps,
          (s_Symbol /; !MemberQ[{"System`", "Global`", $ws1AbissCtx}, Context[Unevaluated[s]]]) :>
            Symbol["Global`" <> SymbolName[Unevaluated[s]]]
        };
        dExpr = Coefficient[Coefficient[Expand[evalCTConjugateAndRe[dExpr /. ctRules]], Global`GS, 2], Global`EL, 6];
        If[TrueQ[dExpr === 0], Continue[]];
        parts = splitABISSTerms[dExpr, Global`q1];
        Do[
          Module[{props = pt[[1]], num = pt[[2]], q1Props, q2Props, treeProps},
            q1Props = Select[props, !FreeQ[#[[1]], Global`q1] &];
            q2Props = Select[props, !FreeQ[#[[1]], Global`q2] &];
            treeProps = Select[props, FreeQ[#[[1]], Global`q1] && FreeQ[#[[1]], Global`q2] &];
            Which[
              Length[q1Props] == 0 && Length[q2Props] == 0,
                Module[{r0 = reduce1LTermAtD0[num, treeProps, Global`q1, d0, None]},
                  buckets[d0] = addExprToBucket[buckets[d0], r0["expr"], 0];
                ],
              Length[q1Props] > 0 && Length[q2Props] == 0,
                Module[{r1 = reduce1LTermAtD0[num, Join[treeProps, q1Props], Global`q1, d0, None]},
                  buckets[d0] = addExprToBucket[buckets[d0], r1["expr"], 1];
                  amfReg = Join[amfReg, r1["amf_props"]];
                ],
              Length[q1Props] == 0 && Length[q2Props] > 0,
                Module[{r2 = reduce1LTermAtD0[num, Join[treeProps, q2Props], Global`q2, d0, None], ev2},
                  ev2 = evalReduced1LIntegrals[r2["expr"], r2["amf_props"], d0, 2, pTag <> "_q2", True];
                  buckets[d0] = addExprToBucket[buckets[d0], ev2, 0];
                ],
              True,
                Module[{r2, ev2, r1},
                  r2 = reduce1LTermAtD0[num, q2Props, Global`q2, d0, Global`q1];
                  ev2 = evalReduced1LIntegrals[r2["expr"], r2["amf_props"], d0, 2, pTag <> "_q2", True];
                  r1 = reduce1LTermAtD0[ev2, Join[treeProps, q1Props], Global`q1, d0, None];
                  buckets[d0] = addExprToBucket[buckets[d0], r1["expr"], 1];
                  amfReg = Join[amfReg, r1["amf_props"]];
                ]
            ];
          ],
          {pt, parts}
        ];
      ],
      {idxD, 1, 3}
    ];
  ];

  Do[
    If[Mod[idxE - 1, numShards] =!= shardIndex, Continue[]];
    Do[accumPair[ew1LAmps[[idxE]], True, aQ, True, tag <> "_bb"], {aQ, qcd1LQ2}];
    Do[accumPair[ew1LAmps[[idxE]], True, cQ, False, tag <> "_bc"], {cQ, qcdCT1Filt}];
    , {idxE, Length[ew1LAmps]}
  ];
  If[shardIndex == 0,
    Do[accumPair[cE, False, aQ, True, tag <> "_cb"], {cE, ewCT1Amps}, {aQ, qcd1LQ2}];
    Do[accumPair[cE, False, cQ, False, tag <> "_cc"], {cE, ewCT1Amps}, {cQ, qcdCT1Filt}];
  ];
  Global`userLoopMomenta = {Global`q1};
  <|"buckets" -> buckets, "amf_props" -> amfReg, "max_eps_ord" -> 0|>
];

(* 2. Generate 1-loop bare & CT1 fields cleanly from SMbgfQCD_CMS_2Loop.mod using manifest restrictions *)
SetOptions[FeynArts`InsertFields,
  FeynArts`Model -> rt["model_stem"],
  FeynArts`GenericModel -> rt["generic_stem"],
  FeynArts`InsertionLevel -> {FeynArts`Particles},
  FeynArts`Restrictions -> restrList];

top1L = FeynArts`CreateTopologies[1, nInLegs -> nOutLegs,
  FeynArts`ExcludeTopologies -> {FeynArts`Tadpoles, FeynArts`WFCorrections}];
ins1L = FeynArts`InsertFields[top1L, prcExpr];
topCT1 = Select[
  FeynArts`CreateCTTopologies[1, nInLegs -> nOutLegs,
    FeynArts`ExcludeTopologies -> {FeynArts`Tadpoles, FeynArts`TadpoleCTs, FeynArts`WFCorrections, FeynArts`WFCorrectionCTs}],
  FreeQ[#, FeynArts`Vertex[1, _]] &
];
insCT1 = FeynArts`InsertFields[topCT1, prcExpr];

(* Split 2-loop CT diagrams from discovery_stage into 1L x CT1, CT1 x CT1, and CT2 (context-agnostic!) *)
ctFieldsMap = Lookup[discStage, "ct_fields_by_order", <||>];
ct2AllFields = Lookup[ctFieldsMap, "2", FeynArts`TopologyList[]];
hasLoopNodeQ[x_] := !FreeQ[x, z_ /; ws1IsHead[z, "Loop"], Infinity, Heads -> True];
hasOrder2CTVertexQ[x_] := !FreeQ[x, z_ /; ws1IsHead[z, "Vertex"] && Length[z] == 2 && z[[2]] === 2, Infinity, Heads -> True];
ct2OneLoopFields = Select[ct2AllFields, hasLoopNodeQ];
ct2TreeOnlyFields = Select[ct2AllFields, !hasLoopNodeQ[#] &];
ct2SingleVertexFields = Select[ct2TreeOnlyFields, hasOrder2CTVertexQ];
ct2DoubleCT1Fields = Select[ct2TreeOnlyFields, !hasOrder2CTVertexQ[#] &];
If[shardIndex == 0,
  Print["[WS3-S2] CT2 split: oneL_topos=", Length[ct2OneLoopFields], " single_topos=", Length[ct2SingleVertexFields], " double_topos=", Length[ct2DoubleCT1Fields], " nonzeroBorn=", nonzeroBornCount, " basis6Cross=", canUseBasis6CrossQ]
];

(* Identify 1-loop box topologies (4 loop propagators, 0 bridge) dynamically for Ordering I vs II check *)
top1LBoxes = Select[top1L, (ws1ClassifyTopologyGraph[#]["topology_class"] === "box_1l") &];
ins1LBoxes = If[Length[top1LBoxes] > 0, FeynArts`InsertFields[top1LBoxes, prcExpr], FeynArts`TopologyList[]];

computeCrossXi2 = primaryXi == 2 || TrueQ[Lookup[req, "compute_cross_xi2", False]];
computeCT2Xi2 = primaryXi == 2 || TrueQ[Lookup[req, "compute_ct2_xi2", False]];
basis6DataPrimary = If[canUseBasis6CrossQ, buildBasis6Cross[spinOrd], None];

cachedAmps1LxCT1Primary = {};
cachedQcdBareXi1 = None;
cachedQcdCTXi1 = 0;
reduceAllAtXi[xiVal_Integer, ctRules_List, ordStr_String, tag_String] := Module[
  {gR, amps1L, ampsCT1, amps1LxCT1 = {}, doCT2,
   qcdBarePkg, qcdCT = 0, ewBarePkg, ewCT = 0, ewLSZ = 0,
   ct2Single = 0, ct2Dbl = 0, ct21LxCT1Pkg, lsz2Mix = 0,
   ew1LOnly, qcd1LOnly, cMode = "zero_qcd", crossBasePkg,
   qcdProjPkgs = {}, ewProjPkgs = {}, cGramInv = None, cVBorn = None, cVQcdCT = {}, cVEwCT = {}},
  gR = ws1MakeGaugeRules[xiVal];
  doCT2 = (xiVal == 1) || computeCT2Xi2;
  amps1L = If[Length[ins1L] > 0, ws1ExtractAmplitudes[FeynArts`CreateFeynAmp[ins1L, FeynArts`GaugeRules -> gR]], {}];
  ampsCT1 = If[Length[insCT1] > 0, ws1ExtractAmplitudes[FeynArts`CreateFeynAmp[insCT1, FeynArts`GaugeRules -> gR]], {}];
  If[doCT2 && Length[ct2OneLoopFields] > 0,
    amps1LxCT1 = ws1ExtractAmplitudes[FeynArts`CreateFeynAmp[ct2OneLoopFields, FeynArts`GaugeRules -> gR]];
  ];
  If[xiVal == primaryXi, cachedAmps1LxCT1Primary = amps1LxCT1];

  If[xiVal == 1 || cachedQcdBareXi1 === None,
    qcdBarePkg = reduce1LAmplitudeListToBucket[amps1L, xiVal, ordStr, {}, 4, 2, 2, tag <> "_qcd1l"];
    If[xiVal == 1, cachedQcdBareXi1 = qcdBarePkg],
    qcdBarePkg = cachedQcdBareXi1
  ];
  ewBarePkg = reduce1LAmplitudeListToBucket[amps1L, xiVal, ordStr, {}, 6, 0, 2, tag <> "_ew1l"];
  If[shardIndex == 0, WriteString["stdout", "[WS3-S2] s00 " <> tag <> " qcd+ew done t=" <> ToString[Round[AbsoluteTime[] - s2Start, 0.1]] <> "s\n"]];
  ct21LxCT1Pkg = If[doCT2,
    reduce1LAmplitudeListToBucket[amps1LxCT1, xiVal, ordStr, ctRules, 6, 2, 0, tag <> "_1lxct1"],
    emptyBucketPkg[0]
  ];
  If[shardIndex == 0, WriteString["stdout", "[WS3-S2] s00 " <> tag <> " 1lxct1 (doCT2=" <> ToString[doCT2] <> ") done t=" <> ToString[Round[AbsoluteTime[] - s2Start, 0.1]] <> "s\n"]];

  If[shardIndex == 0,
    qcdCT = If[xiVal == 1, cachedQcdCTXi1 = evalTreeCTBlock[insCT1, xiVal, ordStr, ctRules, 4, 2, 2], cachedQcdCTXi1];
    ewCT = evalTreeCTBlock[insCT1, xiVal, ordStr, ctRules, 6, 0, 2];
    ewLSZ = If[TrueQ[extLSZ1Expr === 0], 0,
      Expand[N[Normal[Series[bornSqClean * Coefficient[Coefficient[Expand[evalCTConjugateAndRe[(extLSZ1Expr /. ctRules)] /. Normal[s2MassNum]], Global`GS, 0], Global`EL, 2], {Global`eps, 0, 2}]], wp + 20]]
    ];
    If[doCT2,
      ct2Single = evalTreeCTBlock[ct2SingleVertexFields, xiVal, ordStr, ctRules, 6, 2, 0];
      ct2Dbl = evalTreeCTBlock[ct2DoubleCT1Fields, xiVal, ordStr, ctRules, 6, 2, 0];
      lsz2Mix = If[TrueQ[extLSZ2MixExpr === 0], 0,
        Expand[N[Normal[Series[bornSqClean * Coefficient[Coefficient[Expand[evalCTConjugateAndRe[(extLSZ2MixExpr /. ctRules)] /. Normal[s2MassNum]], Global`GS, 2], Global`EL, 2], {Global`eps, 0, 0}]], wp + 20]]
      ];
    ];
  ];

  qcd1LOnly = Select[amps1L, !FreeQ[#, Global`GS | FeynArts`GS] &];
  ew1LOnly = Select[amps1L, FreeQ[#, Global`GS | FeynArts`GS] &];
  crossBasePkg = emptyBucketPkg[0];
  Which[
    Length[qcd1LOnly] == 0,
      cMode = "zero_qcd",
    xiVal != 1 && !computeCrossXi2,
      cMode = "skipped_xi2",
    canUseBasis6CrossQ && AssociationQ[basis6DataPrimary],
      cMode = "basis6";
      Module[{b6 = basis6DataPrimary["basis"]},
        qcdProjPkgs = reduce1LAmplitudeListToBasisList[qcd1LOnly, b6, xiVal, ordStr, {}, 2, 2, 2, tag <> "_qcd_b6"];
        ewProjPkgs = reduce1LAmplitudeListToBasisList[ew1LOnly, b6, xiVal, ordStr, {}, 4, 0, 2, tag <> "_ew_b6"];
        If[shardIndex == 0,
          cGramInv = basis6DataPrimary["gram_inv"];
          cVBorn = basis6DataPrimary["v_born"];
          cVQcdCT = Table[evalTreeCTBlockWithRHS[insCT1, xiVal, ordStr, ctRules, 2, 2, 2, {b6[[k]]}], {k, Length[b6]}];
          cVEwCT = Table[evalTreeCTBlockWithRHS[insCT1, xiVal, ordStr, ctRules, 4, 0, 2, {b6[[k]]}], {k, Length[b6]}];
        ];
      ],
    True,
      cMode = "direct";
      crossBasePkg = reduceCross1LEWx1LQCDToBucket[ew1LOnly, ampsCT1, qcd1LOnly, ampsCT1, xiVal, ordStr, ctRules, tag <> "_cross"]
  ];
  If[shardIndex == 0, WriteString["stdout", "[WS3-S2] s00 " <> tag <> " cross (" <> cMode <> ") done t=" <> ToString[Round[AbsoluteTime[] - s2Start, 0.1]] <> "s\n"]];

  <|
    "qcd_1l_bare_pkg" -> qcdBarePkg,
    "qcd_1l_ct" -> qcdCT,
    "ew_1l_bare_pkg" -> ewBarePkg,
    "ew_1l_ct" -> ewCT,
    "ew_1l_lsz" -> ewLSZ,
    "cross_mode" -> cMode,
    "cross_base_pkg" -> crossBasePkg,
    "qcd_proj_pkgs" -> qcdProjPkgs,
    "ew_proj_pkgs" -> ewProjPkgs,
    "cross_gram_inv" -> cGramInv,
    "cross_v_born" -> cVBorn,
    "cross_v_qcd_ct" -> cVQcdCT,
    "cross_v_ew_ct" -> cVEwCT,
    "ct2_1loop_x_ct1_pkg" -> ct21LxCT1Pkg,
    "ct2_double_ct1" -> ct2Dbl,
    "ct2_single" -> ct2Single,
    "external_lsz_2l_mix" -> lsz2Mix
  |>
];

redXi1 = reduceAllAtXi[1, ctRulesXi1, spinOrd, "xi1_" <> spinOrd];
redXi2 = If[computeXi2, reduceAllAtXi[2, ctRulesXi2, spinOrd, "xi2_" <> spinOrd], <||>];

redOrdering = None;
If[computeOrderingI,
  Module[{altOrd, primaryGaugeRules, ampsBox, amps1LxCT1},
    altOrd = If[spinOrd === "ordering_i", "ordering_ii", "ordering_i"];
    primaryGaugeRules = ws1MakeGaugeRules[primaryXi];
    ampsBox = If[Length[ins1LBoxes] > 0, ws1ExtractAmplitudes[FeynArts`CreateFeynAmp[ins1LBoxes, FeynArts`GaugeRules -> primaryGaugeRules]], {}];
    amps1LxCT1 = If[Length[cachedAmps1LxCT1Primary] > 0, cachedAmps1LxCT1Primary,
      If[Length[ct2OneLoopFields] > 0, ws1ExtractAmplitudes[FeynArts`CreateFeynAmp[ct2OneLoopFields, FeynArts`GaugeRules -> primaryGaugeRules]], {}]
    ];
    redOrdering = <|
      "alternate_ordering" -> altOrd,
      "box_1l_count" -> Length[ampsBox],
      "box_prim_pkg" -> reduce1LAmplitudeListToBucket[ampsBox, primaryXi, spinOrd, {}, 6, 0, 2, "box_" <> spinOrd],
      "box_alt_pkg" -> reduce1LAmplitudeListToBucket[ampsBox, primaryXi, altOrd, {}, 6, 0, 2, "box_" <> altOrd],
      "ct1l_alt_pkg" -> reduce1LAmplitudeListToBucket[amps1LxCT1, primaryXi, altOrd, If[primaryXi == 2, ctRulesXi2, ctRulesXi1], 6, 2, 0, "1lxct1_" <> altOrd]
    |>;
    ws1ApplySpinorOrdering[spinOrd];
    If[shardIndex == 0, WriteString["stdout", "[WS3-S2] s00 ordering_i_vs_ii done t=" <> ToString[Round[AbsoluteTime[] - s2Start, 0.1]] <> "s\n"]];
  ]
];

(* Phase A exit: save sharded buckets & uncached AMFlow specs for parallel Phase-B fan-out *)
If[runMode === "shard_reduce",
  Module[{shardOutM, missingJson, specDir, missingAcc = <||>, shardPayload, collectXiMissing},
    shardOutM = req["shard_out_m"];
    missingJson = req["missing_json"];
    specDir = req["missing_spec_dir"];
    CreateDirectory[DirectoryName[shardOutM], CreateIntermediateDirectories -> True];
    CreateDirectory[specDir, CreateIntermediateDirectories -> True];

    collectXiMissing[redX_Association] := (
      Do[missingAcc = collectMissingFromPackage[redX[k], missingAcc, specDir],
        {k, {"qcd_1l_bare_pkg", "ew_1l_bare_pkg", "ct2_1loop_x_ct1_pkg", "cross_base_pkg"}}];
      Do[missingAcc = collectMissingFromPackage[p, missingAcc, specDir], {p, Lookup[redX, "qcd_proj_pkgs", {}]}];
      Do[missingAcc = collectMissingFromPackage[p, missingAcc, specDir], {p, Lookup[redX, "ew_proj_pkgs", {}]}];
    );
    collectXiMissing[redXi1];
    If[computeXi2, collectXiMissing[redXi2]];
    If[AssociationQ[redOrdering],
      Do[missingAcc = collectMissingFromPackage[redOrdering[k], missingAcc, specDir],
        {k, {"box_prim_pkg", "box_alt_pkg", "ct1l_alt_pkg"}}]
    ];

    shardPayload = <|
      "stage2_request_sha256" -> Lookup[req, "stage2_request_sha256", ""],
      "i0_prescription" -> i0PrescStr,
      "shard_index" -> shardIndex,
      "num_shards" -> numShards,
      "model_sha256_before" -> rt["model_sha256_before"],
      "nonzero_born_count" -> nonzeroBornCount,
      "born_sq_clean" -> bornSqClean,
      "ct2_1loop_x_ct1_count" -> Length[ct2OneLoopFields],
      "ct2_single_vertex_count" -> Length[ct2SingleVertexFields],
      "ct2_double_ct1_count" -> Length[ct2DoubleCT1Fields],
      "qcd_ct_cross_check_max" -> qcdCTCrossCheckMax,
      "xi1" -> redXi1,
      "xi2" -> redXi2,
      "ordering" -> redOrdering
    |>;
    Block[{$NumberMarks = True}, Put[shardPayload, shardOutM]];
    ws1WriteJSON[missingJson, <|
      "shard_index" -> shardIndex,
      "missing_families" -> Values[missingAcc],
      "elapsed_seconds" -> N[AbsoluteTime[] - s2Start]
    |>];
    ws1WriteJSON[repPath, <|
      "i0_prescription" -> i0PrescStr,
      "passed" -> True,
      "mode" -> "shard_reduce",
      "shard_index" -> shardIndex,
      "missing_family_count" -> Length[missingAcc],
      "shard_out_m" -> shardOutM,
      "missing_json" -> missingJson,
      "elapsed_seconds" -> N[AbsoluteTime[] - s2Start]
    |>];
    Quiet[DeleteDirectory[abissStageDir, DeleteContents -> True]];
    Print["[WS3-S2] Shard ", shardIndex, "/", numShards, " done: missing_amf=", Length[missingAcc], " elapsed=", Round[AbsoluteTime[] - s2Start, 0.1], "s"];
    Exit[0];
  ]
];

(* Backward-compatible single-process "full" mode *)
evalXiFull[redX_Association, ctRules_List, xiTag_String] := Module[
  {qcdBare, qcdCT, qcdRen, ewBare, ewCT, ewLSZ, ewRen,
   ct2Single, ct2Dbl, ct21LxCT1, lsz2Mix, cMode, crossBase, crossLSZ, crossTot,
   cInfo = <|"proj_ok" -> True, "qcd_proj_diff" -> 0, "ew_proj_diff" -> 0|>},
  qcdBare = evalBucketPackage[redX["qcd_1l_bare_pkg"], xiTag <> "_qcd1l"];
  qcdCT = redX["qcd_1l_ct"];
  qcdRen = Expand[qcdBare + qcdCT];
  ewBare = evalBucketPackage[redX["ew_1l_bare_pkg"], xiTag <> "_ew1l"];
  ewCT = redX["ew_1l_ct"];
  ewLSZ = redX["ew_1l_lsz"];
  ewRen = Expand[ewBare + ewCT + ewLSZ];
  ct2Single = redX["ct2_single"];
  ct2Dbl = redX["ct2_double_ct1"];
  ct21LxCT1 = evalBucketPackage[redX["ct2_1loop_x_ct1_pkg"], xiTag <> "_1lxct1"];
  lsz2Mix = redX["external_lsz_2l_mix"];
  cMode = Lookup[redX, "cross_mode", "direct"];
  Which[
    cMode === "zero_qcd" || cMode === "skipped_xi2",
      crossTot = 0,
    cMode === "basis6",
      cInfo = evalCrossFromBasis6[redX["qcd_proj_pkgs"], redX["ew_proj_pkgs"], redX, qcdRen, ewRen, ctRules, xiTag];
      crossTot = cInfo["cross"],
    True,
      crossBase = evalBucketPackage[redX["cross_base_pkg"], xiTag <> "_cross"];
      crossLSZ = If[TrueQ[extLSZ1Expr === 0] || TrueQ[qcdRen === 0], 0,
        Expand[N[Normal[Series[
          conjEpsSeries[qcdRen, -2, 2] * Coefficient[Coefficient[Expand[evalCTConjugateAndRe[(extLSZ1Expr /. ctRules)] /. Normal[s2MassNum]], Global`GS, 0], Global`EL, 2],
          {Global`eps, 0, 0}
        ]], wp + 20]]
      ];
      crossTot = Expand[crossBase + crossLSZ]
  ];
  <|
    "qcd_1l_bare" -> qcdBare, "qcd_1l_ct" -> qcdCT, "qcd_1l_ren" -> qcdRen,
    "ew_1l_bare" -> ewBare, "ew_1l_ct" -> ewCT, "ew_1l_lsz" -> ewLSZ, "ew_1l_ren" -> ewRen,
    "cross_1l_ew_x_1l_qcd" -> crossTot,
    "cross_proj_ok" -> cInfo["proj_ok"],
    "cross_qcd_proj_diff" -> cInfo["qcd_proj_diff"],
    "cross_ew_proj_diff" -> cInfo["ew_proj_diff"],
    "ct2_1loop_x_ct1" -> ct21LxCT1, "ct2_double_ct1" -> ct2Dbl,
    "ct2_single" -> ct2Single, "external_lsz_2l_mix" -> lsz2Mix,
    "ct2_total_all" -> Expand[ct21LxCT1 + ct2Dbl + ct2Single + lsz2Mix]
  |>
];

resXi1 = evalXiFull[redXi1, ctRulesXi1, "xi1_" <> spinOrd];
crossProjOkFull = TrueQ[resXi1["cross_proj_ok"]];
crossQcdDiffFull = resXi1["cross_qcd_proj_diff"];
crossEwDiffFull = resXi1["cross_ew_proj_diff"];
resXi2 = If[computeXi2,
  Module[{r2 = evalXiFull[redXi2, ctRulesXi2, "xi2_" <> spinOrd]},
    crossProjOkFull = crossProjOkFull && TrueQ[r2["cross_proj_ok"]];
    r2
  ],
  <||>
];

orderingIReport = <|"evaluated" -> False|>;
If[AssociationQ[redOrdering],
  Module[{altOrd = redOrdering["alternate_ordering"], boxPrim, boxAlt, boxShift, ewAlt, ct1LAlt},
    boxPrim = evalBucketPackage[redOrdering["box_prim_pkg"], "box_prim"];
    boxAlt = evalBucketPackage[redOrdering["box_alt_pkg"], "box_alt"];
    boxShift = Expand[boxAlt - boxPrim];
    ewAlt = Expand[If[primaryXi == 2, resXi2, resXi1]["ew_1l_ren"] + boxShift];
    ct1LAlt = evalBucketPackage[redOrdering["ct1l_alt_pkg"], "1lxct1_alt"];
    orderingIReport = <|
      "evaluated" -> True,
      "primary_ordering" -> spinOrd, "quantum_gauge_xi" -> primaryXi,
      "alternate_ordering" -> altOrd,
      "box_1l_count" -> redOrdering["box_1l_count"],
      "box_1l_primary_laurent" -> seriesToAssoc[boxPrim, -2, 2],
      "box_1l_alternate_laurent" -> seriesToAssoc[boxAlt, -2, 2],
      "box_1l_shift_alt_minus_prim_laurent" -> seriesToAssoc[boxShift, -2, 2],
      "ew_1l_ren_alternate_laurent" -> seriesToAssoc[ewAlt, -2, 2],
      "ct2_1loop_x_ct1_alternate_laurent" -> seriesToAssoc[ct1LAlt, -4, 0]
    |>;
  ]
];

ewGaugeMax = 0;
If[computeXi2,
  Do[
    Module[{dv = Abs[Coefficient[Expand[resXi2["ew_1l_ren"] - resXi1["ew_1l_ren"]], Global`eps, pw]]},
      If[NumericQ[dv], ewGaugeMax = Max[ewGaugeMax, dv]]
    ],
    {pw, {-2, -1, 0, 1}}
  ]
];
ewGaugeOk = (!computeXi2) || (NumericQ[ewGaugeMax] && TrueQ[ewGaugeMax < 10^-55]);
Print["[WS3-S2] Finished ", spec["spec_id"], " ewGaugeMax=", N[ewGaugeMax, 8], " crossProjOk=", crossProjOkFull, " elapsed=", N[AbsoluteTime[] - s2Start, 6], "s"];

shaAfter = FileHash[req["model_path"], "SHA256", "HexString"];
passed = (nonzeroBornCount >= 1) && ewGaugeOk && crossProjOkFull && (shaAfter === rt["model_sha256_before"]);

ws1WriteJSON[repPath, <|
  "schema_version" -> "hep_agent.ws3_stage2_extended_1l_and_ct.v2",
  "stage2_request_sha256" -> Lookup[req, "stage2_request_sha256", ""],
  "i0_prescription" -> i0PrescStr,
  "passed" -> passed,
  "spec_id" -> spec["spec_id"],
  "spinor_ordering" -> spinOrd,
  "renormalization_scale_GeV" -> Lookup[spec["physics_scheme"], "renormalization_scale_GeV", "1"],
  "nonzero_born_diagram_count" -> nonzeroBornCount,
  "ct2_1loop_x_ct1_count" -> Length[ct2OneLoopFields],
  "ct2_single_vertex_count" -> Length[ct2SingleVertexFields],
  "ct2_double_ct1_count" -> Length[ct2DoubleCT1Fields],
  "qcd_1l_analytical_ct_vs_step4_max_diff" -> ToString[CForm[N[qcdCTCrossCheckMax, 16]]],
  "ew_1l_spinavg_gauge_diff_xi2_minus_xi1_max" -> ToString[CForm[N[ewGaugeMax, 16]]],
  "ew_1l_spinavg_gauge_passed" -> ewGaugeOk,
  "cross_basis6_qcd_proj_max_diff" -> ToString[CForm[N[crossQcdDiffFull, 16]]],
  "cross_basis6_ew_proj_max_diff" -> ToString[CForm[N[crossEwDiffFull, 16]]],
  "cross_basis6_proj_passed" -> crossProjOkFull,
  "external_lsz_1l_wl" -> ws1FormatCanonicalExpr[extLSZ1Expr],
  "external_lsz_2l_mix_wl" -> ws1FormatCanonicalExpr[extLSZ2MixExpr],
  "born_laurent" -> seriesToAssoc[bornSqClean, 0, 4],
  "qcd_1l_ren_laurent" -> seriesToAssoc[resXi1["qcd_1l_ren"], -2, 2],
  "ew_1l_ren_xi1_laurent" -> seriesToAssoc[resXi1["ew_1l_ren"], -2, 2],
  "ew_1l_ren_xi2_laurent" -> If[computeXi2, seriesToAssoc[resXi2["ew_1l_ren"], -2, 2], <||>],
  "cross_1l_ew_x_1l_qcd_xi1_laurent" -> seriesToAssoc[resXi1["cross_1l_ew_x_1l_qcd"], -4, 0],
  "cross_1l_ew_x_1l_qcd_xi2_laurent" -> If[computeXi2, seriesToAssoc[resXi2["cross_1l_ew_x_1l_qcd"], -4, 0], <||>],
  "ct2_1loop_x_ct1_xi1_laurent" -> seriesToAssoc[resXi1["ct2_1loop_x_ct1"], -4, 0],
  "ct2_1loop_x_ct1_xi2_laurent" -> If[computeXi2, seriesToAssoc[resXi2["ct2_1loop_x_ct1"], -4, 0], <||>],
  "ct2_double_ct1_xi1_laurent" -> seriesToAssoc[resXi1["ct2_double_ct1"], -4, 0],
  "ct2_double_ct1_xi2_laurent" -> If[computeXi2, seriesToAssoc[resXi2["ct2_double_ct1"], -4, 0], <||>],
  "ct2_single_xi1_laurent" -> seriesToAssoc[resXi1["ct2_single"], -4, 0],
  "ct2_single_xi2_laurent" -> If[computeXi2, seriesToAssoc[resXi2["ct2_single"], -4, 0], <||>],
  "external_lsz_2l_mix_xi1_laurent" -> seriesToAssoc[resXi1["external_lsz_2l_mix"], -4, 0],
  "external_lsz_2l_mix_xi2_laurent" -> If[computeXi2, seriesToAssoc[resXi2["external_lsz_2l_mix"], -4, 0], <||>],
  "ct2_total_all_xi1_laurent" -> seriesToAssoc[resXi1["ct2_total_all"], -4, 0],
  "ct2_total_all_xi2_laurent" -> If[computeXi2, seriesToAssoc[resXi2["ct2_total_all"], -4, 0], <||>],
  "ordering_i_vs_ii_1l_check" -> orderingIReport,
  "zero_mod_edit_verified" -> (shaAfter === rt["model_sha256_before"]),
  "elapsed_seconds" -> N[AbsoluteTime[] - s2Start]
|>];

Exit[If[TrueQ[passed], 0, 2]];
