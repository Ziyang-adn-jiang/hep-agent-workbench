(* Basis-independent symbolic/rational equivalence verifier (with explicit IBP basis-transfer
   matrix T(d) and Theorem 2 dim6/dim8 mu-bridge) and 5-order (eps^-4 .. eps^0) 70-digit
   physical Laurent series verifier for WG1 two-loop reductions.
   Safe under `WolframKernel -noinit -noprompt -script` with zero Paclet internet access. *)

$AllowInternet = False;
$HistoryLength = 0;
vStart = AbsoluteTime[];

vReadRawJSON[path_String] := Module[{res, txt},
  If[!FileExistsQ[path], Return[$Failed]];
  res = Quiet[Check[Developer`ReadRawJSONFile[path], $Failed]];
  If[AssociationQ[res] || ListQ[res], Return[res]];
  txt = Quiet[Check[ReadString[path], $Failed]];
  If[StringQ[txt] && NameQ["Developer`ReadRawJSONString"],
    res = Quiet[Check[Developer`ReadRawJSONString[txt], $Failed]];
    If[AssociationQ[res] || ListQ[res], Return[res]]
  ];
  Quiet[Check[Import[path, "RawJSON"], $Failed]]
];

vReadText[path_String] := Module[{txt},
  If[!FileExistsQ[path], Return[""]];
  txt = Quiet[Check[ReadString[path], ""]];
  If[txt === EndOfFile || !StringQ[txt], "", txt]
];

vWriteRawJSON[path_String, data_] := Module[{dir = DirectoryName[path]},
  If[StringQ[dir] && StringLength[dir] > 0 && !DirectoryQ[dir],
    CreateDirectory[dir, CreateIntermediateDirectories -> True]
  ];
  Export[path, data, "RawJSON"]
];

vStr[x_] := ToString[x, InputForm, PageWidth -> Infinity];

vFormatReal[x_, digits_Integer:45] := Module[{nx},
  If[TrueQ[x == 0], Return["0"]];
  nx = N[x, Max[digits + 12, 60]];
  If[TrueQ[Abs[nx] == 0], Return["0"]];
  StringTrim[ToString[NumberForm[nx, digits, ExponentFunction -> (Null &)], OutputForm]]
];

vFormatComplex[z_, digits_Integer:45] := <|
  "real" -> vFormatReal[Re[z], digits],
  "imaginary" -> vFormatReal[Im[z], digits]
|>;

vReqPath = Environment["HEP_VERIFY_2L_REQUEST"];
vRepPath = Environment["HEP_VERIFY_2L_REPORT"];
If[(!StringQ[vReqPath] || StringLength[vReqPath] == 0) && Length[$ScriptCommandLine] >= 2,
  vReqPath = $ScriptCommandLine[[2]]
];
If[(!StringQ[vRepPath] || StringLength[vRepPath] == 0) && Length[$ScriptCommandLine] >= 3,
  vRepPath = $ScriptCommandLine[[3]]
];

If[!StringQ[vRepPath] || StringLength[vRepPath] == 0,
  Print["ERROR: HEP_VERIFY_2L_REPORT environment variable is required."];
  Exit[2]
];

vReport = <|
  "schema_version" -> "wg1_kira_2loop_verify_v1",
  "passed" -> False,
  "checks" -> {}
|>;

vAddCheck[name_String, ok_] := (
  vReport["checks"] = Append[vReport["checks"], <|"name" -> name, "passed" -> TrueQ[ok]|>]
);

vFail[msg_String] := (
  vReport["error"] = msg;
  vReport["elapsed_seconds"] = N[AbsoluteTime[] - vStart];
  vWriteRawJSON[vRepPath, vReport];
  Print["VERIFY_2L_ERROR: ", msg];
  Exit[2]
);

If[!StringQ[vReqPath] || !FileExistsQ[vReqPath],
  vFail["Request JSON file not found: " <> ToString[vReqPath]]
];

vReq = vReadRawJSON[vReqPath];
If[!AssociationQ[vReq],
  vFail["Invalid JSON object in HEP_VERIFY_2L_REQUEST: " <> vReqPath]
];

vParseExact[val_] := Which[
  IntegerQ[val] || Head[val] === Rational, val,
  MachineNumberQ[val], Rationalize[val, 0],
  NumericQ[val], val,
  StringQ[val],
    Block[{$Context = "Global`", $ContextPath = {"System`", "Global`"}},
      ToExpression[StringTrim[val], InputForm]
    ],
  True, $Failed
];

vLoopOrder = Lookup[vReq, "loop_order", 2];
If[!IntegerQ[vLoopOrder] || vLoopOrder < 1,
  vFail["loop_order must be a positive integer, got: " <> vStr[vLoopOrder]]
];

vComparisonMode = Lookup[vReq, "comparison_mode", "symbolic"];
If[!MemberQ[{"symbolic", "numeric_point"}, vComparisonMode],
  vFail["Unsupported comparison_mode: " <> ToString[vComparisonMode]]
];

vArchiveLegacyMu = TrueQ[Lookup[vReq, "archive_uses_legacy_mu", True]];
vMuSymName = Lookup[vReq, "mu_symbol", "\[Mu]"];
vMinReqDigits = N[Lookup[vReq, "min_required_digits", 35.0]];
vMode2RequestedPrecision = Max[80, Round[Lookup[vReq, "working_precision", 80]]];
vMode2InternalWP = Max[95, vMode2RequestedPrecision + 15];

vMuBridgePower[d0_Integer] := If[vArchiveLegacyMu, Quotient[d0 - 4, 2] * vLoopOrder, 0];

vReport["loop_order"] = vLoopOrder;
vReport["comparison_mode"] = vComparisonMode;
vReport["archive_uses_legacy_mu"] = vArchiveLegacyMu;
vReport["mu_bridge_power_by_d0"] = <|
  "4" -> vMuBridgePower[4],
  "6" -> vMuBridgePower[6],
  "8" -> vMuBridgePower[8]
|>;
vReport["min_required_digits"] = vMinReqDigits;

(* Canonicalize user symbols across ABISS`, FeynArts`, AMFlow`, and Global` contexts *)
vIsNonSystemSym[s_Symbol] := Context[Unevaluated[s]] =!= "System`";

vCanonMassItem[m_] := Which[
  IntegerQ[m] || Head[m] === Rational, m,
  Head[m] === Symbol && vIsNonSystemSym[m],
    Symbol["Global`" <> SymbolName[Unevaluated[m]]],
  True, m
];

vCanonExpr[expr_, d0_Integer] := Module[{step1, step2},
  step1 = expr /. {
    (u_Symbol[fam_Symbol, m_List, idx___Integer] /;
      vIsNonSystemSym[u] && SymbolName[Unevaluated[u]] === "userIntegral") :>
      Global`userIntegral[
        Symbol["Global`" <> SymbolName[Unevaluated[fam]]],
        vCanonMassItem /@ m,
        idx
      ]
  };
  step2 = step1 /. {
    (s_Symbol /; vIsNonSystemSym[s] && MemberQ[{"\[Epsilon]", "eps"}, SymbolName[Unevaluated[s]]]) :> Global`eps,
    (s_Symbol /; vIsNonSystemSym[s] && MemberQ[{"\[Mu]", vMuSymName}, SymbolName[Unevaluated[s]]]) :> Global`\[Mu],
    (s_Symbol /; vIsNonSystemSym[s] && SymbolName[Unevaluated[s]] === "imunit") :> I,
    (s_Symbol /; vIsNonSystemSym[s] && MemberQ[{"d", "dim"}, SymbolName[Unevaluated[s]]]) :> (d0 - 2*Global`eps)
  };
  step2 /. {
    (s_Symbol /; MemberQ[{"ABISS`", "ABISS`Private`", "FeynArts`", "FormCalc`", "AMFlow`"}, Context[Unevaluated[s]]]) :>
      Symbol["Global`" <> SymbolName[Unevaluated[s]]]
  }
];

vSplitShiftPower[b_, exp_] := Module[{eExp = Expand[exp], terms, intTerms, remTerms},
  terms = If[Head[eExp] === Plus, List @@ eExp, {eExp}];
  intTerms = Select[terms, IntegerQ];
  remTerms = Select[terms, (!IntegerQ[#]) &];
  (b^(Total[intTerms])) * If[remTerms === {}, 1, b^(Plus @@ remTerms)]
];

vNormShiftPow[expr_] := Module[{step1},
  (* 1. Factor positive integer bases (e.g. 16^(1+eps) -> 2^(4+4*eps)) and split product bases ((2*Pi)^(4*eps) -> 2^(4*eps)*Pi^(4*eps)) *)
  step1 = expr //. {
    Power[t_Times, e_] /; !IntegerQ[e] :> Times @@ ((#^e) & /@ (List @@ t)),
    Power[n_Integer, e_] /; (n > 1 && !IntegerQ[e] && !PrimeQ[n]) :>
      Times @@ ((#[[1]]^Expand[#[[2]]*e]) & /@ FactorInteger[n])
  };
  (* 2. Separate integer exponent shifts: 2^(4 + 4*eps) -> 16 * 2^(4*eps) *)
  step1 /. {
    Power[b_, e_] /; !IntegerQ[e] :> vSplitShiftPower[b, e]
  }
];

vTogether[expr_] := Module[{normExpr, res},
  If[expr === 0, Return[0]];
  normExpr = vNormShiftPow[expr];
  If[normExpr === 0, Return[0]];
  res = Together[normExpr];
  If[res === 0 || FreeQ[res, Complex], Return[res]];
  Together[res, Extension -> I]
];

vLightSimplify[expr_] := If[expr === 0, 0,
  If[ByteCount[expr] <= 250000, vTogether[expr], vNormShiftPow[expr]]
];

vExactRationalZeroQ[expr_] := Module[{normExpr, preSub, freeSyms, rIdx, rulesR, subR},
  If[expr === 0, Return[True]];
  normExpr = vNormShiftPow[expr];
  If[normExpr === 0, Return[True]];
  If[ByteCount[normExpr] <= 250000,
    Return[TrueQ[vTogether[normExpr] === 0]]
  ];
  (* For multi-megabyte 100+ diagram expressions, apply exact colour/coupling/Mandelstam identities first,
     keep {eps, \[Mu]} 100% symbolic, and verify exact univariate rational identity in `eps` over Q
     across 3 independent prime-rational spectator points (zero floating point!) *)
  AllTrue[{1, 2, 3}, Function[{rIdx},
    preSub = normExpr //. Join[
      vBuildColourRules[If[rIdx == 2, "summed_nc", "open_single"]],
      vBFMCouplingRules,
      {Global`u -> 2*Global`mb^2 - Global`s - Global`t}
    ];
    freeSyms = Complement[
      DeleteDuplicates[Cases[{preSub}, s_Symbol /; vIsNonSystemSym[s], Infinity]],
      {Global`eps, Global`\[Mu], Global`IndexDelta, Global`SUNT}
    ];
    rulesR = Table[
      freeSyms[[j]] -> Prime[40*rIdx + j]/Prime[160 + 40*rIdx + j],
      {j, Length[freeSyms]}
    ];
    subR = preSub //. rulesR;
    TrueQ[vTogether[subR] === 0]
  ]]
];

(* Infer family -> mass-list map from expressions or explicit metadata *)
vInferFamilyMassMap[exprs_List, explicitMap_Association] := Module[{assoc = <||>, found},
  KeyValueMap[
    (assoc[Symbol["Global`" <> ToString[#1]]] =
      (If[IntegerQ[#] || StringMatchQ[ToString[#], DigitCharacter ..],
         ToExpression[ToString[#]],
         Symbol["Global`" <> ToString[#]]] & /@ #2)) &,
    explicitMap
  ];
  found = DeleteDuplicates[Cases[exprs, Global`userIntegral[f_Symbol, m_List, ___Integer] :> (f -> m), Infinity]];
  Do[
    If[!KeyExistsQ[assoc, First[rule]], assoc[First[rule]] = Last[rule]],
    {rule, found}
  ];
  assoc
];

vParseFolderFamilyMasses[rf_String] := Module[{parent2, parts, topo, masses},
  parent2 = Quiet[Check[FileNameTake[ParentDirectory[DirectoryName[rf], 2]], ""]];
  If[!StringQ[parent2] || StringLength[parent2] == 0 || !StringContainsQ[parent2, "_"],
    Return[Missing["NoFolderPattern"]]
  ];
  parts = StringSplit[parent2, "_"];
  topo = Symbol["Global`" <> First[parts]];
  masses = If[StringMatchQ[#, DigitCharacter ..], ToExpression[#], Symbol["Global`" <> #]] & /@ Rest[parts];
  If[masses === {}, masses = {0}];
  topo -> masses
];

(* Load Kira reduction or bridge rule files into canonical Global`userIntegral[...] -> rhs rules *)
vLoadKiraRules[ruleSpecs_List, d0_Integer, famMassMap_Association] := Module[
  {allRules = {}, specPath, specFam, specMasses, raw, folderPair, localMap, mapped},
  Do[
    If[AssociationQ[spec],
      specPath = Lookup[spec, "path", ""];
      specFam = Lookup[spec, "family", Missing["None"]];
      specMasses = Lookup[spec, "masses", Missing["None"]];
      ,
      specPath = spec;
      specFam = Missing["None"];
      specMasses = Missing["None"];
    ];
    If[!StringQ[specPath] || !FileExistsQ[specPath],
      vFail["Kira rule file missing: " <> ToString[specPath]]
    ];
    raw = Get[specPath];
    If[!ListQ[raw], vFail["Kira rule file did not evaluate to a List: " <> specPath]];
    raw = vCanonExpr[raw, d0];
    localMap = famMassMap;
    If[StringQ[specFam] && ListQ[specMasses],
      localMap[Symbol["Global`" <> specFam]] =
        (If[IntegerQ[#] || StringMatchQ[ToString[#], DigitCharacter ..],
           ToExpression[ToString[#]],
           Symbol["Global`" <> ToString[#]]] & /@ specMasses)
    ];
    folderPair = vParseFolderFamilyMasses[specPath];
    If[!MissingQ[folderPair] && !KeyExistsQ[localMap, First[folderPair]],
      localMap[First[folderPair]] = Last[folderPair]
    ];
    mapped = raw /. {
      (f_Symbol[idx__Integer] /; KeyExistsQ[localMap, Symbol["Global`" <> SymbolName[Unevaluated[f]]]]) :>
        Global`userIntegral[
          Symbol["Global`" <> SymbolName[Unevaluated[f]]],
          localMap[Symbol["Global`" <> SymbolName[Unevaluated[f]]]],
          idx
        ]
    };
    allRules = Join[allRules, Cases[mapped, _Rule]];
  , {spec, ruleSpecs}];
  DeleteDuplicatesBy[allRules, First]
];

vApplyRulesFixedPoint[expr_, rules_List, maxPasses_Integer:5] := Module[{disp, cur = expr, nxt, pass = 0},
  If[rules === {}, Return[expr]];
  disp = Dispatch[rules];
  While[pass < maxPasses,
    nxt = cur /. disp;
    If[nxt === cur, Break[]];
    cur = nxt;
    pass += 1;
  ];
  cur
];

(* Apply replacement rules strictly outside Global`userIntegral[...] heads so mass tags {mb} stay intact *)
vSubOutsideIntegrals[expr_, rules_List] := Module[{uList, toDummy, fromDummy, idx},
  If[rules === {}, Return[expr]];
  uList = DeleteDuplicates[Cases[{expr}, Global`userIntegral[__], Infinity]];
  If[uList === {}, Return[expr //. rules]];
  toDummy = Table[uList[[idx]] -> vIntSlot[idx], {idx, Length[uList]}];
  fromDummy = Table[vIntSlot[idx] -> uList[[idx]], {idx, Length[uList]}];
  (((expr /. Dispatch[toDummy]) //. rules) /. Dispatch[fromDummy])
];

(* Extract canonical Association <| userIntegral[...] -> simplifiedCoeff |> and raw master order *)
vExtractMasterCoeffAssoc[expr_, d0_Integer, subRules_List] := Module[
  {canon, subbed, collected, cands, assoc = <||>, cVal, rem},
  canon = vCanonExpr[expr, d0];
  subbed = vSubOutsideIntegrals[canon, subRules];
  If[subbed === 0,
    Return[<|"assoc" -> <||>, "raw_masters" -> {}, "reconstructs_exact" -> True|>]
  ];
  cands = DeleteDuplicates[Cases[subbed, Global`userIntegral[__], Infinity]];
  If[cands === {},
    rem = vTogether[subbed];
    Return[<|"assoc" -> <||>, "raw_masters" -> {}, "reconstructs_exact" -> (rem === 0), "stray_remainder" -> rem|>]
  ];
  collected = Collect[subbed, _Global`userIntegral];
  Do[
    cVal = vLightSimplify[Coefficient[collected, m]];
    If[cVal =!= 0, assoc[m] = cVal];
  , {m, cands}];
  rem = vLightSimplify[(collected /. (_Global`userIntegral -> 0))];
  <|
    "assoc" -> assoc,
    "raw_masters" -> cands,
    "reconstructs_exact" -> vExactRationalZeroQ[rem],
    "stray_remainder" -> rem
  |>
];

vLoadRepresentation[spec_Association, prefix_String, d0_Integer, subRules_List, explicitFamMap_Association] := Module[
  {mPath, cPath, ePath, inPath, rPaths, mastersRaw, coeffsRaw, assoc = <||>, idx, mCanon, cCanon,
   srcExpr, famMap, kRules, redExpr},
  mPath = Lookup[spec, prefix <> "_masters_path", Null];
  cPath = Lookup[spec, prefix <> "_coeffs_path", Null];
  ePath = Lookup[spec, prefix <> "_expr_path", Null];
  inPath = If[prefix === "fresh", Lookup[spec, "kira_input_expr_path", Lookup[spec, "fresh_kira_input_expr_path", Null]], Null];
  rPaths = If[prefix === "fresh", Lookup[spec, "fresh_kira_rule_paths", {}], {}];

  If[StringQ[mPath] && StringQ[cPath],
    If[!FileExistsQ[mPath], vFail[prefix <> "_masters_path missing: " <> mPath]];
    If[!FileExistsQ[cPath], vFail[prefix <> "_coeffs_path missing: " <> cPath]];
    mastersRaw = vCanonExpr[Get[mPath], d0];
    coeffsRaw = vCanonExpr[Get[cPath], d0];
    If[!ListQ[mastersRaw] || !ListQ[coeffsRaw] || Length[mastersRaw] =!= Length[coeffsRaw],
      vFail[prefix <> " Masters/Coefficients length mismatch at D0=" <> ToString[d0]]
    ];
    Do[
      mCanon = mastersRaw[[idx]];
      If[!MatchQ[mCanon, Global`userIntegral[__]],
        vFail["Invalid master integral entry in " <> mPath <> ": " <> vStr[mCanon]]
      ];
      cCanon = If[subRules === {}, coeffsRaw[[idx]], coeffsRaw[[idx]] //. subRules];
      cCanon = vTogether[Lookup[assoc, mCanon, 0] + cCanon];
      If[cCanon === 0, KeyDropFrom[assoc, mCanon], assoc[mCanon] = cCanon];
    , {idx, Length[mastersRaw]}];
    Return[<|
      "source_kind" -> "masters_and_coeffs",
      "assoc" -> assoc,
      "raw_masters" -> mastersRaw,
      "reconstructs_exact" -> True
    |>]
  ];

  If[StringQ[ePath],
    If[!FileExistsQ[ePath], vFail[prefix <> "_expr_path missing: " <> ePath]];
    Return[Join[<|"source_kind" -> "combined_expr"|>, vExtractMasterCoeffAssoc[Get[ePath], d0, subRules]]]
  ];

  If[StringQ[inPath] && ListQ[rPaths] && Length[rPaths] >= 1,
    If[!FileExistsQ[inPath], vFail["kira_input_expr_path missing: " <> inPath]];
    srcExpr = vCanonExpr[Get[inPath], d0];
    famMap = vInferFamilyMassMap[{srcExpr}, explicitFamMap];
    kRules = vLoadKiraRules[rPaths, d0, famMap];
    redExpr = vApplyRulesFixedPoint[srcExpr, kRules];
    Return[Join[<|"source_kind" -> "kira_input_and_rules", "kira_rule_count" -> Length[kRules]|>,
      vExtractMasterCoeffAssoc[redExpr, d0, subRules]]]
  ];

  <|
    "source_kind" -> "empty_zero",
    "assoc" -> <||>,
    "raw_masters" -> {},
    "reconstructs_exact" -> True
  |>
];

(* Standard Denner BFM + CMS coupling dictionary matching ABISS couplings_BGF.m *)
vBFMCouplingRules = {
  Global`gZlL -> ((-1/2) + Global`sw^2)/(Global`cw*Global`sw),
  Global`gZlR -> Global`sw^2/(Global`cw*Global`sw),
  Global`gZNL -> (1/2)/(Global`cw*Global`sw),
  Global`gZuL -> ((1/2) - (2/3)*Global`sw^2)/(Global`cw*Global`sw),
  Global`gZuR -> (-(2/3)*Global`sw^2)/(Global`cw*Global`sw),
  Global`gZdL -> ((-1/2) + (1/3)*Global`sw^2)/(Global`cw*Global`sw),
  Global`gZdR -> ((1/3)*Global`sw^2)/(Global`cw*Global`sw),
  Global`gZlLC -> ((-1/2) + Global`swC^2)/(Global`cwC*Global`swC),
  Global`gZlRC -> Global`swC^2/(Global`cwC*Global`swC),
  Global`gZNLC -> (1/2)/(Global`cwC*Global`swC),
  Global`gZuLC -> ((1/2) - (2/3)*Global`swC^2)/(Global`cwC*Global`swC),
  Global`gZuRC -> (-(2/3)*Global`swC^2)/(Global`cwC*Global`swC),
  Global`gZdLC -> ((-1/2) + (1/3)*Global`swC^2)/(Global`cwC*Global`swC),
  Global`gZdRC -> ((1/3)*Global`swC^2)/(Global`cwC*Global`swC),
  Global`gAl -> 1, Global`gAu -> -2/3, Global`gAd -> 1/3,
  Global`Ql -> -1, Global`Qu -> 2/3, Global`Qd -> -1/3,
  Global`gWNl -> 1/(Sqrt[2]*Global`sw), Global`gWlN -> 1/(Sqrt[2]*Global`sw),
  Global`gWud -> 1/(Sqrt[2]*Global`sw), Global`gWdu -> 1/(Sqrt[2]*Global`sw),
  Global`gWNlC -> 1/(Sqrt[2]*Global`swC), Global`gWlNC -> 1/(Sqrt[2]*Global`swC),
  Global`gWudC -> 1/(Sqrt[2]*Global`swC), Global`gWduC -> 1/(Sqrt[2]*Global`swC),
  Global`gWWZ -> Global`cw/Global`sw, Global`gWWA -> 1,
  Global`gWWWW -> 1/Global`sw^2, Global`gWWZZ -> -Global`cw^2/Global`sw^2,
  Global`gWWAZ -> Global`cw/Global`sw, Global`gWWAA -> -1,
  Global`gHZZ -> Global`mw/(Global`cw^2*Global`sw), Global`gHWW -> Global`mw/Global`sw,
  Global`gXWW -> Global`mw/Global`sw, Global`gFAW -> -Global`mw, Global`gFZW -> Global`mw/Global`cw,
  Global`gHll -> -1/(2*Global`sw*Global`mw), Global`gHuu -> -1/(2*Global`sw*Global`mw),
  Global`gHdd -> -1/(2*Global`sw*Global`mw),
  Global`gXll -> 1/(2*Global`sw*Global`mw), Global`gXuu -> 1/(2*Global`sw*Global`mw),
  Global`gXdd -> 1/(2*Global`sw*Global`mw),
  Global`gFll -> 1/(Sqrt[2]*Global`mw*Global`sw),
  Global`gFud -> 1/(Sqrt[2]*Global`mw*Global`sw),
  Global`gFdu -> 1/(Sqrt[2]*Global`mw*Global`sw),
  Global`CW -> Global`cw, Global`SW -> Global`sw,
  Global`CW2 -> Global`cw^2, Global`SW2 -> Global`sw^2,
  Global`MW -> Global`mw, Global`MW2 -> Global`mw^2,
  Global`MZ -> Global`mz, Global`MZ2 -> Global`mz^2,
  Global`MH -> Global`mh, Global`MH2 -> Global`mh^2,
  Global`MB -> Global`mb, Global`MB2 -> Global`mb^2,
  Global`MT -> Global`mt, Global`MT2 -> Global`mt^2
};

vSU3Generators = {
  {{0, 1/2, 0}, {1/2, 0, 0}, {0, 0, 0}},
  {{0, -I/2, 0}, {I/2, 0, 0}, {0, 0, 0}},
  {{1/2, 0, 0}, {0, -1/2, 0}, {0, 0, 0}},
  {{0, 0, 1/2}, {0, 0, 0}, {1/2, 0, 0}},
  {{0, 0, -I/2}, {0, 0, 0}, {I/2, 0, 0}},
  {{0, 0, 0}, {0, 0, 1/2}, {0, 1/2, 0}},
  {{0, 0, 0}, {0, 0, -I/2}, {0, I/2, 0}},
  {{1/(2*Sqrt[3]), 0, 0}, {0, 1/(2*Sqrt[3]), 0}, {0, 0, -1/Sqrt[3]}}
};

vBuildColourRules[conv_String] := If[conv === "summed_nc",
  {
    Global`IndexDelta[a_, a_] :> 3,
    Global`IndexDelta[Global`o1, Global`o2] :> 3,
    Global`IndexDelta[Global`o2, Global`o1] :> 3,
    Global`IndexDelta[i_Integer, j_Integer] :> KroneckerDelta[i, j],
    Global`SUNT[a_, a_] :> 3,
    Global`SUNT[Global`o1, Global`o2] :> 1,
    Global`SUNT[Global`o2, Global`o1] :> 1,
    Global`SUNT[i_Integer, j_Integer] :> KroneckerDelta[i, j],
    Global`SUNT[a_Integer, i_Integer, j_Integer] /; 1 <= a <= 8 && 1 <= i <= 3 && 1 <= j <= 3 :> vSU3Generators[[a, i, j]]
  },
  {
    Global`IndexDelta[__] :> 1,
    Global`SUNT[a_Integer, i_Integer, j_Integer] /; 1 <= a <= 8 && 1 <= i <= 3 && 1 <= j <= 3 :> vSU3Generators[[a, i, j]],
    Global`SUNT[_, _] :> 1,
    Global`o -> 1, Global`o1 -> 1, Global`o2 -> 1,
    (h_Symbol[i_Integer, j_Integer] /; MemberQ[{"CKM", "CKMC"}, SymbolName[Unevaluated[h]]]) :> KroneckerDelta[i, j]
  }
];

vParseRuleAssoc[rawAssoc_Association, exactMode_:True, wp_Integer:95] := Module[{rules = {}, kSym, val},
  KeyValueMap[
    Function[{k, v},
      kSym = If[k === "\[Mu]" || k === vMuSymName, Global`\[Mu], Symbol["Global`" <> ToString[k]]];
      val = vParseExact[v];
      If[val === $Failed, vFail["Failed to parse rule value for " <> ToString[k] <> ": " <> vStr[v]]];
      AppendTo[rules, kSym -> If[exactMode, val, If[IntegerQ[val], val, N[val, wp]]]]
    ],
    rawAssoc
  ];
  rules
];

(* Build numeric evaluation rules for Check Mode 2 (and Laurent check in Mode 1) *)
vBuildNumericEvalRules[req_Association, wp_Integer] := Module[
  {kin = Lookup[req, "kinematics", <||>], extra = Lookup[req, "extra_rules", <||>],
   colourConv = Lookup[req, "colour_convention", "open_single"],
   useBFM = TrueQ[Lookup[req, "apply_bfm_couplings", True]],
   sVal, tVal, uVal, mbVal, mtVal, mzVal, mwVal, mhVal, muScaleVal,
   mzCVal, mwCVal, cwVal, swVal, cwCVal, swCVal, elVal, gsVal,
   mQVal, betaVal, cosVal, thetaVal, numRules},

  mbVal = If[KeyExistsQ[kin, "mb"], vParseExact[kin["mb"]], 209/50];
  mtVal = If[KeyExistsQ[kin, "mt"], vParseExact[kin["mt"]], 17269/100];
  mhVal = If[KeyExistsQ[kin, "mh"], vParseExact[kin["mh"]], 501/4];
  mzVal = If[KeyExistsQ[kin, "mz"], vParseExact[kin["mz"]],
    411412685516/4512982949 - I*(12685777834/10172765829)];
  mwVal = If[KeyExistsQ[kin, "mw"], vParseExact[kin["mw"]],
    455053379865/5662350161 - I*(10973472751/10532049050)];
  muScaleVal = Which[
    KeyExistsQ[kin, "mu_scale"], vParseExact[kin["mu_scale"]],
    KeyExistsQ[kin, "\[Mu]"], vParseExact[kin["\[Mu]"]],
    KeyExistsQ[kin, "mu"], vParseExact[kin["mu"]],
    True, 1
  ];
  elVal = If[KeyExistsQ[kin, "EL"], vParseExact[kin["EL"]], 1];
  gsVal = If[KeyExistsQ[kin, "GS"], vParseExact[kin["GS"]], 1];

  mQVal = Which[
    KeyExistsQ[kin, "mQ"], vParseExact[kin["mQ"]],
    Lookup[kin, "heavy_quark", "b"] === "t", mtVal,
    True, mbVal
  ];

  sVal = If[KeyExistsQ[kin, "s"], vParseExact[kin["s"]], 8*(mbVal^2)];
  If[KeyExistsQ[kin, "t"],
    tVal = vParseExact[kin["t"]],
    cosVal = Which[
      KeyExistsQ[kin, "cos_theta"], vParseExact[kin["cos_theta"]],
      KeyExistsQ[kin, "theta"], Cos[vParseExact[kin["theta"]]],
      True, Cos[Pi/4]
    ];
    betaVal = Sqrt[1 - 4*(mQVal^2)/sVal];
    tVal = mQVal^2 - (sVal/2)*(1 - betaVal*cosVal);
  ];
  uVal = If[KeyExistsQ[kin, "u"], vParseExact[kin["u"]], 2*(mQVal^2) - sVal - tVal];

  mzCVal = If[KeyExistsQ[kin, "mzC"], vParseExact[kin["mzC"]], Conjugate[N[mzVal, wp]]];
  mwCVal = If[KeyExistsQ[kin, "mwC"], vParseExact[kin["mwC"]], Conjugate[N[mwVal, wp]]];
  cwVal = N[mwVal, wp]/N[mzVal, wp];
  swVal = Sqrt[1 - cwVal^2];
  cwCVal = N[mwCVal, wp]/N[mzCVal, wp];
  swCVal = Sqrt[1 - cwCVal^2];

  numRules = Join[
    vParseRuleAssoc[extra, False, wp],
    vBuildColourRules[colourConv],
    If[useBFM, vBFMCouplingRules, {}],
    {
      Global`EL -> If[elVal === 1, 1, N[elVal, wp]],
      Global`GS -> If[gsVal === 1, 1, N[gsVal, wp]],
      Global`s -> N[sVal, wp],
      Global`t -> N[tVal, wp],
      Global`u -> N[uVal, wp],
      Global`mb -> N[mbVal, wp],
      Global`mt -> N[mtVal, wp],
      Global`mh -> N[mhVal, wp],
      Global`mz -> N[mzVal, wp],
      Global`mzC -> N[mzCVal, wp],
      Global`mw -> N[mwVal, wp],
      Global`mwC -> N[mwCVal, wp],
      Global`cw -> cwVal,
      Global`cwC -> cwCVal,
      Global`sw -> swVal,
      Global`swC -> swCVal,
      Global`me -> 0, Global`md -> 0, Global`mc -> 0, Global`ms -> 0,
      Global`mu -> If[vMuSymName === "mu", N[muScaleVal, wp], 0],
      Global`\[Mu] -> If[muScaleVal === 1, 1, N[muScaleVal, wp]]
    }
  ];
  <|"rules" -> numRules, "mu_numeric" -> If[muScaleVal === 1, 1, N[muScaleVal, wp]]|>
];

(* Parse archived or fresh MI replacement files (`bcs_*.part*.m`, `bcs_*.m`, `MIs_rep.m`, `amflow2_2loop_values.wl`) *)
vInferMassesFromMIPath[path_String, famName_String, famMassMap_Association, defaultMassSym_Symbol] := Module[
  {famSym = Symbol["Global`" <> famName], parentDir, folder, baseClean, parts},
  If[KeyExistsQ[famMassMap, famSym], Return[famMassMap[famSym]]];
  parentDir = DirectoryName[path];
  folder = If[FileNameTake[parentDir] === "BC",
    FileNameTake[ParentDirectory[parentDir]],
    FileNameTake[parentDir]
  ];
  If[StringStartsQ[folder, famName <> "_"],
    parts = StringSplit[StringDrop[folder, StringLength[famName] + 1], "_"];
    If[parts =!= {},
      Return[If[StringMatchQ[#, DigitCharacter ..], ToExpression[#], Symbol["Global`" <> #]] & /@ parts]
    ]
  ];
  baseClean = StringReplace[FileBaseName[path], {StartOfString ~~ "bcs_" -> "", RegularExpression["\\.part\\d+$"] -> ""}];
  If[StringStartsQ[baseClean, famName <> "_"],
    parts = StringSplit[StringDrop[baseClean, StringLength[famName] + 1], "_"];
    If[parts =!= {},
      Return[If[StringMatchQ[#, DigitCharacter ..], ToExpression[#], Symbol["Global`" <> #]] & /@ parts]
    ]
  ];
  {defaultMassSym}
];

vExpandMIPaths[specs_List] := Flatten[Table[
  Which[
    !StringQ[p], {},
    DirectoryQ[p],
      Sort[Join[
        FileNames["bcs_*.m", p],
        FileNames["MIs_rep*.m", p],
        FileNames["*values*.wl", p],
        FileNames["*values*.m", p]
      ]],
    True, {p}
  ],
  {p, specs}
]];

vLoadMIRulesForD0[fileSpecs_List, inlineAssoc_, d0_Integer, famMassMap_Association, defaultMassSym_Symbol] := Module[
  {paths = vExpandMIPaths[fileSpecs], rules = {}, raw, subData, items, lhs, rhs, normRhs, hName, mVec, parsedKey},
  Do[
    If[!FileExistsQ[p], vFail["Master integral file not found for D0=" <> ToString[d0] <> ": " <> p]];
    raw = Get[p];
    subData = Which[
      AssociationQ[raw] && KeyExistsQ[raw, d0], raw[d0],
      AssociationQ[raw] && KeyExistsQ[raw, ToString[d0]], raw[ToString[d0]],
      AssociationQ[raw] && KeyExistsQ[raw, "dim" <> ToString[d0]], raw["dim" <> ToString[d0]],
      AssociationQ[raw], Values[raw],
      True, raw
    ];
    items = If[ListQ[subData], Flatten[subData], {subData}];
    Do[
      If[MatchQ[item, _Rule | _Equal],
        lhs = First[item];
        rhs = Last[item];
        normRhs = vCanonExpr[rhs, d0];
        Which[
          MatchQ[lhs, u_Symbol[fam_Symbol, m_List, ___Integer] /; SymbolName[Unevaluated[u]] === "userIntegral"],
            AppendTo[rules, vCanonExpr[lhs, d0] -> normRhs],
          MatchQ[lhs, jSym_Symbol[fam_Symbol, idx__Integer] /; SymbolName[Unevaluated[jSym]] === "j"],
            hName = SymbolName[First[lhs]];
            mVec = vInferMassesFromMIPath[p, hName, famMassMap, defaultMassSym];
            AppendTo[rules, Global`userIntegral[Symbol["Global`" <> hName], mVec, Sequence @@ Rest[List @@ lhs]] -> normRhs],
          MatchQ[lhs, h_Symbol[idx__Integer][___]],
            hName = SymbolName[Head[Head[lhs]]];
            mVec = vInferMassesFromMIPath[p, hName, famMassMap, defaultMassSym];
            AppendTo[rules, Global`userIntegral[Symbol["Global`" <> hName], mVec, Sequence @@ (List @@ Head[lhs])] -> normRhs],
          MatchQ[lhs, h_Symbol[idx__Integer]],
            hName = SymbolName[Head[lhs]];
            mVec = vInferMassesFromMIPath[p, hName, famMassMap, defaultMassSym];
            AppendTo[rules, Global`userIntegral[Symbol["Global`" <> hName], mVec, Sequence @@ (List @@ lhs)] -> normRhs]
        ]
      ],
      {item, items}
    ];
  , {p, paths}];

  If[AssociationQ[inlineAssoc],
    KeyValueMap[
      Function[{kStr, vExpr},
        parsedKey = vCanonExpr[vParseExact[kStr], d0];
        normRhs = vCanonExpr[vParseExact[vExpr], d0];
        If[MatchQ[parsedKey, Global`userIntegral[__]],
          AppendTo[rules, parsedKey -> normRhs]
        ]
      ],
      inlineAssoc
    ]
  ];
  DeleteDuplicatesBy[rules, First]
];

(* Normalize channel configuration table across D0 in {4, 6, 8} *)
vRawChannels = Lookup[vReq, "channels", <||>];
vChannelSpecForD0[d0_Integer] := Module[{k1 = ToString[d0], k2 = "dim" <> ToString[d0], hit},
  Which[
    AssociationQ[vRawChannels] && KeyExistsQ[vRawChannels, k1], vRawChannels[k1],
    AssociationQ[vRawChannels] && KeyExistsQ[vRawChannels, k2], vRawChannels[k2],
    AssociationQ[vRawChannels] && KeyExistsQ[vRawChannels, d0], vRawChannels[d0],
    ListQ[vRawChannels],
      hit = SelectFirst[vRawChannels, (AssociationQ[#] && Lookup[#, "d0", Lookup[#, "D0", -1]] === d0) &, <||>];
      hit,
    True, <||>
  ]
];

vActiveD0s = Lookup[vReq, "active_d0s",
  Select[{4, 6, 8}, (Length[vChannelSpecForD0[#]] > 0) &]
];
If[vActiveD0s === {}, vActiveD0s = {4, 6}];

vExplicitFamMap = Lookup[vReq, "family_masses_map", <||>];
If[!AssociationQ[vExplicitFamMap], vExplicitFamMap = <||>];

vPointRulesExact = If[AssociationQ[Lookup[vReq, "point_rules", Null]],
  vParseRuleAssoc[vReq["point_rules"], True],
  {}
];
vSymMassRulesExact = If[AssociationQ[Lookup[vReq, "symbolic_mass_rules", Null]],
  vParseRuleAssoc[vReq["symbolic_mass_rules"], True],
  {}
];
vMode1SubRules = Join[
  vSymMassRulesExact,
  If[vComparisonMode === "numeric_point", vPointRulesExact, {}]
];

vEnableMode1 = TrueQ[Lookup[vReq, "check_symbolic_equivalence", True]];
vHasAnyMI = (
  AssociationQ[Lookup[vReq, "archived_mi_files_by_d0", Null]] ||
  AssociationQ[Lookup[vReq, "fresh_mi_files_by_d0", Null]] ||
  AssociationQ[Lookup[vReq, "fresh_mi_values_by_d0", Null]] ||
  AssociationQ[Lookup[vReq, "archived_mi_values_by_d0", Null]] ||
  AnyTrue[{4, 6, 8},
    (KeyExistsQ[vChannelSpecForD0[#], "archived_mi_files"] ||
     KeyExistsQ[vChannelSpecForD0[#], "fresh_mi_files"] ||
     KeyExistsQ[vChannelSpecForD0[#], "fresh_mi_values"]) &]
);
vEnableMode2 = TrueQ[Lookup[vReq, "check_laurent_series", vHasAnyMI]];

(* Load per-channel representations once for both Mode 1 and Mode 2 *)
vFreshLoaded = <||>;
vArchLoaded = <||>;
vAllObservedExprs = {};

Do[
  chSpec = vChannelSpecForD0[d0];
  vFreshLoaded[d0] = vLoadRepresentation[chSpec, "fresh", d0, vMode1SubRules, vExplicitFamMap];
  vArchLoaded[d0] = vLoadRepresentation[chSpec, "archived", d0, vMode1SubRules, vExplicitFamMap];
  AppendTo[vAllObservedExprs, Keys[vFreshLoaded[d0]["assoc"]]];
  AppendTo[vAllObservedExprs, Keys[vArchLoaded[d0]["assoc"]]];
, {d0, {4, 6, 8}}];

vGlobalFamMap = vInferFamilyMassMap[vAllObservedExprs, vExplicitFamMap];
vEvalNumPack = vBuildNumericEvalRules[vReq, vMode2InternalWP];

(* ========================================================================== *)
(* CHECK MODE 1: Symbolic / Rational Equivalence + Basis-Transfer Matrix T(d) *)
(* ========================================================================== *)
vMode1ChannelReports = <||>;
vAnyBasisChanged = False;
vAnyOrderPermuted = False;
vMode1AllPassed = True;

If[vEnableMode1,
  Do[
    chSpec = vChannelSpecForD0[d0];
    fLoad = vFreshLoaded[d0];
    aLoad = vArchLoaded[d0];
    muPow = vMuBridgePower[d0];

    reconstructOK = TrueQ[fLoad["reconstructs_exact"]] && TrueQ[aLoad["reconstructs_exact"]];
    vAddCheck["mode1_dim" <> ToString[d0] <> "_master_span_closure", reconstructOK];

    cFreshAssoc = fLoad["assoc"];
    cArchBridgedAssoc = If[muPow == 0,
      aLoad["assoc"],
      Map[vLightSimplify[(Global`\[Mu]^muPow) * #] &, aLoad["assoc"]]
    ];
    cArchBridgedAssoc = Select[cArchBridgedAssoc, (# =!= 0) &];

    mFresh = Sort[Keys[cFreshAssoc]];
    mArch = Sort[Keys[cArchBridgedAssoc]];
    orderPermuted = (DeleteDuplicates[fLoad["raw_masters"]] =!= DeleteDuplicates[aLoad["raw_masters"]]);
    If[orderPermuted, vAnyOrderPermuted = True];

    bridgePaths = Join[
      Lookup[vReq, "basis_bridge_rule_paths", {}],
      Lookup[chSpec, "basis_bridge_rule_paths", {}]
    ];
    bridgeRules = If[bridgePaths === {}, {},
      Map[
        (First[#] -> vSubOutsideIntegrals[Last[#], vMode1SubRules]) &,
        vLoadKiraRules[bridgePaths, d0, vGlobalFamMap]
      ]
    ];

    If[mFresh === mArch && bridgeRules === {},
      basisChangedD0 = False;
      mCommon = mFresh;
      tArchMat = If[mCommon === {}, {}, IdentityMatrix[Length[mCommon]]];
      tFreshMat = tArchMat;
      bridgeClosedOK = True;
      cFreshCommon = If[mCommon === {}, {}, Lookup[cFreshAssoc, mCommon, 0]];
      cArchCommon = If[mCommon === {}, {}, Lookup[cArchBridgedAssoc, mCommon, 0]];
      ,
      mArchRed = If[mArch === {}, {}, vSubOutsideIntegrals[vApplyRulesFixedPoint[mArch, bridgeRules], vMode1SubRules]];
      mFreshRed = If[mFresh === {}, {}, vSubOutsideIntegrals[vApplyRulesFixedPoint[mFresh, bridgeRules], vMode1SubRules]];
      mCommon = Sort@DeleteDuplicates[Cases[{mArchRed, mFreshRed}, Global`userIntegral[__], Infinity]];
      basisChangedD0 = (mFresh =!= mArch);
      tArchMat = If[mArch === {} || mCommon === {},
        Table[0, {Length[mArch]}, {Length[mCommon]}],
        Table[vTogether[Coefficient[mArchRed[[i]], mCommon[[k]]]], {i, Length[mArch]}, {k, Length[mCommon]}]
      ];
      tFreshMat = If[mFresh === {} || mCommon === {},
        Table[0, {Length[mFresh]}, {Length[mCommon]}],
        Table[vTogether[Coefficient[mFreshRed[[j]], mCommon[[k]]]], {j, Length[mFresh]}, {k, Length[mCommon]}]
      ];
      bridgeClosedOK = (
        AllTrue[Range[Length[mArch]],
          (vTogether[mArchRed[[#]] - If[mCommon === {}, 0, tArchMat[[#]] . mCommon]] === 0) &] &&
        AllTrue[Range[Length[mFresh]],
          (vTogether[mFreshRed[[#]] - If[mCommon === {}, 0, tFreshMat[[#]] . mCommon]] === 0) &]
      );
      cArchVec = Lookup[cArchBridgedAssoc, mArch, 0];
      cFreshVec = Lookup[cFreshAssoc, mFresh, 0];
      cArchCommon = If[mCommon === {},
        {},
        If[mArch === {}, ConstantArray[0, Length[mCommon]], vLightSimplify /@ (cArchVec . tArchMat)]
      ];
      cFreshCommon = If[mCommon === {},
        {},
        If[mFresh === {}, ConstantArray[0, Length[mCommon]], vLightSimplify /@ (cFreshVec . tFreshMat)]
      ];
    ];

    If[basisChangedD0, vAnyBasisChanged = True];

    diffCommonVec = If[mCommon === {}, {}, MapThread[(#1 - #2) &, {cFreshCommon, cArchCommon}]];
    exactVecZero = AllTrue[diffCommonVec, vExactRationalZeroQ];
    exactExprZero = exactVecZero;

    (* Independent WorkingPre >= 90 Laurent expansion check Series[..., {eps, 0, 2}] < 10^-70 *)
    remFreeSyms = Complement[
      DeleteDuplicates[Cases[{cFreshCommon, cArchCommon}, s_Symbol /; vIsNonSystemSym[s], Infinity]],
      {Global`eps}
    ];
    laurentSubRules = Join[
      vPointRulesExact,
      vEvalNumPack["rules"],
      Table[remFreeSyms[[idx]] -> Prime[120 + idx]/Prime[220 + idx], {idx, Length[remFreeSyms]}]
    ];
    maxSeriesRes = 0;
    seriesFiniteOK = True;
    Do[
      fSub = cFreshCommon[[k]] //. laurentSubRules;
      aSub = cArchCommon[[k]] //. laurentSubRules;
      remAfter = Complement[
        DeleteDuplicates[Cases[{fSub, aSub}, s_Symbol /; vIsNonSystemSym[s], Infinity]],
        {Global`eps}
      ];
      If[remAfter =!= {},
        extraPrimeRules = Table[remAfter[[idx]] -> Prime[320 + idx]/Prime[420 + idx], {idx, Length[remAfter]}];
        fSub = fSub /. extraPrimeRules;
        aSub = aSub /. extraPrimeRules;
      ];
      serF = Quiet[Check[Series[SetPrecision[fSub, 125], {Global`eps, 0, 2}], $Failed]];
      serA = Quiet[Check[Series[SetPrecision[aSub, 125], {Global`eps, 0, 2}], $Failed]];
      If[serF === $Failed || serA === $Failed ||
         !FreeQ[{serF, serA}, Indeterminate | _DirectedInfinity],
        seriesFiniteOK = False;
        maxSeriesRes = Infinity;
        ,
        normF = Normal[serF];
        normA = Normal[serA];
        For[pw = -6, pw <= 2, pw++,
          cFPw = Coefficient[normF, Global`eps, pw];
          cAPw = Coefficient[normA, Global`eps, pw];
          If[!NumericQ[cFPw] || !NumericQ[cAPw],
            seriesFiniteOK = False; maxSeriesRes = Infinity,
            errPw = Abs[N[cFPw - cAPw, 90]] / Max[1, Abs[N[cAPw, 90]]];
            maxSeriesRes = Max[maxSeriesRes, errPw]
          ]
        ]
      ];
    , {k, Length[mCommon]}];

    laurentResOK = TrueQ[seriesFiniteOK && maxSeriesRes < 10^-70];
    d0Passed = TrueQ[reconstructOK && bridgeClosedOK && exactVecZero && exactExprZero && laurentResOK];
    If[!d0Passed, vMode1AllPassed = False];

    vAddCheck["mode1_dim" <> ToString[d0] <> "_exact_rational_equivalence", exactVecZero && exactExprZero && bridgeClosedOK];
    vAddCheck["mode1_dim" <> ToString[d0] <> "_laurent_90digit_residual_below_1e70", laurentResOK];

    vMode1ChannelReports[ToString[d0]] = <|
      "d0" -> d0,
      "passed" -> d0Passed,
      "mu_bridge_power" -> muPow,
      "basis_changed" -> basisChangedD0,
      "master_order_permuted" -> orderPermuted,
      "fresh_source_kind" -> fLoad["source_kind"],
      "archived_source_kind" -> aLoad["source_kind"],
      "fresh_active_master_count" -> Length[mFresh],
      "arch_active_master_count" -> Length[mArch],
      "common_master_count" -> Length[mCommon],
      "fresh_active_masters" -> (vStr /@ mFresh),
      "arch_active_masters" -> (vStr /@ mArch),
      "common_masters" -> (vStr /@ mCommon),
      "transfer_matrix_dims" -> {Length[mArch], Length[mCommon]},
      "transfer_matrix_entries" -> Map[vStr, tArchMat, {2}],
      "bridge_closed" -> bridgeClosedOK,
      "exact_rational_zero" -> (exactVecZero && exactExprZero),
      "max_series_laurent_residual" -> If[maxSeriesRes === 0, "0", vStr[N[maxSeriesRes, 16]]],
      "laurent_residual_tolerance" -> "1e-70"
    |>;
  , {d0, vActiveD0s}];
];

vReport["basis_changed"] = vAnyBasisChanged;
vReport["master_order_permuted"] = vAnyOrderPermuted;
vReport["mode1_symbolic"] = <|
  "enabled" -> vEnableMode1,
  "passed" -> If[vEnableMode1, vMode1AllPassed, Null],
  "basis_changed" -> vAnyBasisChanged,
  "master_order_permuted" -> vAnyOrderPermuted,
  "channels" -> vMode1ChannelReports
|>;

(* ========================================================================== *)
(* CHECK MODE 2: 5-Order (eps^-4 .. eps^0) 70-Digit Physical Laurent Series   *)
(* ========================================================================== *)
vCheckedOrders = {-4, -3, -2, -1, 0};
vMode2AllPassed = True;

If[vEnableMode2,
  Module[
    {archFilesTop = Lookup[vReq, "archived_mi_files_by_d0", <||>],
     freshFilesTop = Lookup[vReq, "fresh_mi_files_by_d0", <||>],
     archValsTop = Lookup[vReq, "archived_mi_values_by_d0", <||>],
     freshValsTop = Lookup[vReq, "fresh_mi_values_by_d0", <||>],
     defaultMassSym, numRules = vEvalNumPack["rules"], muNum = vEvalNumPack["mu_numeric"],
     wFreshByD0 = <|4 -> 0, 6 -> 0, 8 -> 0|>,
     wArchRawByD0 = <|4 -> 0, 6 -> 0, 8 -> 0|>,
     channelBreakdowns = <||>,
     wTotFresh, wTotArch, orderRows = {}, minDigits = Infinity},

    defaultMassSym = Symbol["Global`" <> Lookup[Lookup[vReq, "kinematics", <||>], "mass_symbol", "mb"]];

    Do[
      Module[{chSpec = vChannelSpecForD0[d0], kStr = ToString[d0], kDim = "dim" <> ToString[d0],
              aFiles, fFiles, aInline, fInline, archMIRules, freshMIRules,
              fAssoc, aAssoc, fExprNum, aExprNum, fBound, aBound,
              unboundFresh, unboundArch, fSer, aSer},
        aFiles = Join[
          Lookup[archFilesTop, kStr, Lookup[archFilesTop, kDim, {}]],
          Lookup[chSpec, "archived_mi_files", {}]
        ];
        fFiles = Join[
          Lookup[freshFilesTop, kStr, Lookup[freshFilesTop, kDim, {}]],
          Lookup[chSpec, "fresh_mi_files", {}]
        ];
        aInline = Lookup[archValsTop, kStr, Lookup[archValsTop, kDim, Lookup[chSpec, "archived_mi_values", Null]]];
        fInline = Lookup[freshValsTop, kStr, Lookup[freshValsTop, kDim, Lookup[chSpec, "fresh_mi_values", Null]]];

        archMIRules = vLoadMIRulesForD0[aFiles, aInline, d0, vGlobalFamMap, defaultMassSym];
        freshMIRules = vLoadMIRulesForD0[fFiles, fInline, d0, vGlobalFamMap, defaultMassSym];
        If[freshMIRules === {} && archMIRules =!= {}, freshMIRules = archMIRules];
        If[archMIRules === {} && freshMIRules =!= {}, archMIRules = freshMIRules];

        fAssoc = vFreshLoaded[d0]["assoc"];
        aAssoc = vArchLoaded[d0]["assoc"];

        fExprNum = If[Length[fAssoc] == 0, 0,
          Total[KeyValueMap[((#2 //. numRules) * (#1 /. Dispatch[freshMIRules])) &, fAssoc]]
        ];
        aExprNum = If[Length[aAssoc] == 0, 0,
          Total[KeyValueMap[((#2 //. numRules) * (#1 /. Dispatch[archMIRules])) &, aAssoc]]
        ];

        unboundFresh = DeleteDuplicates[Cases[fExprNum, Global`userIntegral[__], Infinity]];
        unboundArch = DeleteDuplicates[Cases[aExprNum, Global`userIntegral[__], Infinity]];

        (* When basis_changed=True (e.g. preferred_masters) and only archived MIs were supplied,
           invert the exact rational IBP bridge system BEFORE substituting 70-digit floats! *)
        If[unboundFresh =!= {} && fFiles === {} && fInline === Null,
          Module[{bPaths, bRules, archKnownKeys, ratNumRules, holdKnownRules, bridgeEqs, varsInBridge, solBridge, evalHoldRules},
            bPaths = Join[
              Lookup[vReq, "basis_bridge_rule_paths", {}],
              Lookup[chSpec, "basis_bridge_rule_paths", {}]
            ];
            If[bPaths =!= {},
              bRules = vLoadKiraRules[bPaths, d0, vGlobalFamMap];
              archKnownKeys = AssociationMap[
                True &,
                Intersection[Keys[aAssoc], First /@ archMIRules]
              ];
              ratNumRules = Map[
                Rule[First[#], If[NumericQ[Last[#]], Rationalize[Last[#], 10^-75], Last[#]]] &,
                Cases[numRules, _Rule]
              ];
              holdKnownRules = Dispatch[Table[
                First[r] -> vArchHold[First[r]],
                {r, archMIRules}
              ]];
              bridgeEqs = Reap[
                Do[
                  If[KeyExistsQ[archKnownKeys, First[br]] && !FreeQ[Last[br], Alternatives @@ unboundFresh],
                    Sow[
                      vArchHold[First[br]] ==
                      Together[vSubOutsideIntegrals[(Last[br] /. holdKnownRules), ratNumRules]]
                    ]
                  ],
                  {br, bRules}
                ]
              ][[2]];
              bridgeEqs = If[bridgeEqs === {}, {}, First[bridgeEqs]];
              If[bridgeEqs =!= {},
                varsInBridge = Intersection[
                  unboundFresh,
                  DeleteDuplicates[Cases[bridgeEqs, Global`userIntegral[__], Infinity]]
                ];
                If[varsInBridge =!= {},
                  solBridge = Quiet[Check[Solve[bridgeEqs, varsInBridge], {}]];
                  If[ListQ[solBridge] && Length[solBridge] >= 1 && ListQ[First[solBridge]],
                    evalHoldRules = First[solBridge] /. vArchHold[m_] :> ((m /. Dispatch[archMIRules]) //. numRules);
                    fExprNum = fExprNum /. evalHoldRules;
                    unboundFresh = DeleteDuplicates[Cases[fExprNum, Global`userIntegral[__], Infinity]];
                  ]
                ]
              ]
            ]
          ]
        ];

        If[unboundFresh =!= {},
          vFail["Unbound fresh master integrals in Mode 2 at D0=" <> kStr <> ": " <> vStr[unboundFresh]]
        ];
        If[unboundArch =!= {},
          vFail["Unbound archived master integrals in Mode 2 at D0=" <> kStr <> ": " <> vStr[unboundArch]]
        ];

        fBound = fExprNum //. numRules;
        aBound = aExprNum //. numRules;

        fSer = If[fBound === 0, 0, Expand[Normal[Series[fBound, {Global`eps, 0, 0}]]]];
        aSer = If[aBound === 0, 0, Expand[Normal[Series[aBound, {Global`eps, 0, 0}]]]];

        wFreshByD0[d0] = fSer;
        wArchRawByD0[d0] = aSer;

        channelBreakdowns[kStr] = <|
          "d0" -> d0,
          "mu_bridge_power" -> vMuBridgePower[d0],
          "fresh_orders" -> Table[
            Join[<|"epsilon_power" -> pw|>, vFormatComplex[Coefficient[fSer, Global`eps, pw], 45]],
            {pw, vCheckedOrders}
          ],
          "archived_bridged_orders" -> Table[
            Join[<|"epsilon_power" -> pw|>, vFormatComplex[Coefficient[(muNum^vMuBridgePower[d0])*aSer, Global`eps, pw], 45]],
            {pw, vCheckedOrders}
          ]
        |>;
      ];
    , {d0, {4, 6, 8}}];

    (* Theorem 2 Physical Assembly:
       W_tot_fresh(eps) = W_D4_fresh(eps) + W_D6_fresh(eps) + W_D8_fresh(eps)
       W_tot_arch(eps)  = W_D4_arch(eps) + mu^2 * W_D6_arch(eps) + mu^4 * W_D8_arch(eps) for L = 2 *)
    wTotFresh = Expand[wFreshByD0[4] + wFreshByD0[6] + wFreshByD0[8]];
    wTotArch = Expand[
      (muNum^vMuBridgePower[4]) * wArchRawByD0[4] +
      (muNum^vMuBridgePower[6]) * wArchRawByD0[6] +
      (muNum^vMuBridgePower[8]) * wArchRawByD0[8]
    ];

    Do[
      Module[{fCoeff, aCoeff, relErr, mDigits, rowOK},
        fCoeff = Coefficient[wTotFresh, Global`eps, pw];
        aCoeff = Coefficient[wTotArch, Global`eps, pw];
        If[!NumericQ[fCoeff] || !NumericQ[aCoeff],
          vFail["Non-numeric Laurent coefficient at eps^" <> ToString[pw] <>
            ": fresh=" <> vStr[fCoeff] <> ", arch=" <> vStr[aCoeff]]
        ];
        fCoeff = N[fCoeff, vMode2RequestedPrecision];
        aCoeff = N[aCoeff, vMode2RequestedPrecision];
        relErr = Abs[fCoeff - aCoeff] / Max[Abs[aCoeff], 10^-75];
        mDigits = If[TrueQ[Abs[aCoeff] < 10^-65 && Abs[fCoeff] < 10^-65],
          70.0,
          Max[0.0, Min[70.0, N[-Log10[Max[relErr, 10^-70]], 16]]]
        ];
        minDigits = Min[minDigits, mDigits];
        rowOK = TrueQ[mDigits >= vMinReqDigits];
        If[!rowOK, vMode2AllPassed = False];
        AppendTo[orderRows, <|
          "epsilon_power" -> pw,
          "fresh_coeff" -> vFormatComplex[fCoeff, 45],
          "arch_coeff" -> vFormatComplex[aCoeff, 45],
          "rel_error" -> If[TrueQ[relErr == 0], "0", vStr[N[relErr, 16]]],
          "matched_digits" -> N[mDigits, 12],
          "passed" -> rowOK
        |>];
      ];
    , {pw, vCheckedOrders}];

    vAddCheck["mode2_5order_laurent_min_digits_met", minDigits >= vMinReqDigits && vMode2AllPassed];
    vReport["min_matched_digits"] = N[minDigits, 12];
    vReport["mode2_laurent"] = <|
      "enabled" -> True,
      "passed" -> vMode2AllPassed,
      "working_precision" -> vMode2RequestedPrecision,
      "min_required_digits" -> vMinReqDigits,
      "min_matched_digits" -> N[minDigits, 12],
      "orders_checked" -> vCheckedOrders,
      "orders" -> orderRows,
      "channel_breakdown" -> channelBreakdowns
    |>;
  ]
  ,
  vReport["min_matched_digits"] = Null;
  vReport["mode2_laurent"] = <|"enabled" -> False, "passed" -> Null|>;
];

If[!vEnableMode1 && !vEnableMode2,
  vFail["At least one verification mode (symbolic Mode 1 or Laurent Mode 2) must be enabled."]
];

vReport["passed"] = TrueQ[
  (!vEnableMode1 || vMode1AllPassed) &&
  (!vEnableMode2 || vMode2AllPassed) &&
  (And @@ Lookup[vReport["checks"], "passed"])
];
vReport["elapsed_seconds"] = N[AbsoluteTime[] - vStart];
vWriteRawJSON[vRepPath, vReport];
Exit[If[TrueQ[vReport["passed"]], 0, 2]];
