(* Process-agnostic AMFlow 2.0 C++ Top-Sector Batch Evaluator & Kinematic ODE Transporter.
   Enforces:
     1. $AllowInternet = False and strict_desolver.wl (zero silent MMA fallback).
     2. Hard lock: RefineBasis === False (refuses execution if RefineBasis is True).
     3. Supports mode == "batch_solve" (top-sector cached SolveIntegrals) and
        mode == "small_int_transport" (small-integer base point boundary or injected Point-1
        base_values_wl_path + parallel C++ DESolver multi-leg transport with SHA-256 keyed 1D DE
        cache, maximal-subsector block decomposition, per-threshold physical +i0 routing, and
        complex-pole clearance clamping).
     4. Exports canonical bare-measure rules I_Canon^(L, D0) = (i * Pi^((D0 - 2*eps)/2))^L * I_AMF
        alongside exact NumericIdentity provenance, checks finiteness AFTER scaling division, and
        performs fail-closed unchopped blind verification when reference_bc_path is supplied. *)

$AllowInternet = False;
$HistoryLength = 0;
wsStart = AbsoluteTime[];

writeRawJSON[path_String, data_] := Module[{dir = DirectoryName[path]},
  If[StringQ[dir] && StringLength[dir] > 0 && !DirectoryQ[dir],
    CreateDirectory[dir, CreateIntermediateDirectories -> True]
  ];
  Export[path, data, "RawJSON"]
];

toStr[x_] := ToString[x, InputForm, PageWidth -> Infinity];

sha256HexStr[str_String] := ToLowerCase[IntegerString[Hash[StringToByteArray[str, "UTF8"], "SHA256"], 16, 64]];

putAtomicWL[expr_, dstPath_String] := Module[{dir = DirectoryName[dstPath], tmpPath},
  If[StringQ[dir] && StringLength[dir] > 0 && !DirectoryQ[dir],
    Quiet[CreateDirectory[dir, CreateIntermediateDirectories -> True]]
  ];
  tmpPath = dstPath <> "." <> ToString[$ProcessID] <> "." <> ToString[RandomInteger[10^9]] <> ".tmp";
  Put[expr, tmpPath];
  Quiet[CopyFile[tmpPath, dstPath, OverwriteTarget -> True]];
  Quiet[DeleteFile[tmpPath]];
];

closeOpenSubkernels[] := Quiet[Check[If[Length[Kernels[]] > 0, CloseKernels[]], Null]];

decTokenToRationalStr[tok_String] := Module[
  {low = ToLowerCase[tok], parts, mant, exp10, dotPos, intPart, fracPart, digits, scaleExp, intVal},
  parts = StringSplit[low, "e"];
  mant = First[parts];
  exp10 = If[Length[parts] >= 2, ToExpression[parts[[2]]], 0];
  If[StringContainsQ[mant, "."],
    dotPos = First[First[StringPosition[mant, "."]]];
    intPart = StringTake[mant, dotPos - 1];
    fracPart = StringDrop[mant, dotPos];
    digits = intPart <> fracPart;
    scaleExp = exp10 - StringLength[fracPart],
    digits = mant;
    scaleExp = exp10
  ];
  intVal = If[digits === "" || digits === "+" || digits === "-", 0, ToExpression[digits]];
  If[scaleExp >= 0,
    "(" <> ToString[intVal * (10 ^ scaleExp), InputForm] <> ")",
    "(" <> ToString[intVal, InputForm] <> "/" <> ToString[10 ^ (-scaleExp), InputForm] <> ")"
  ]
];

rationalizeInlineDecimalsStr[s_String] := If[StringContainsQ[s, "`"],
  s,
  StringReplace[
    StringReplace[s, RegularExpression["(\\d)\\*\\^([+-]?\\d+)"] :> "$1e$2"],
    tok : RegularExpression[
      "(?<![A-Za-z0-9_.`])(?:\\d+\\.\\d*(?:[eE][+-]?\\d+)?|\\.\\d+(?:[eE][+-]?\\d+)?|\\d+[eE][+-]?\\d+)(?![A-Za-z0-9_.`])"
    ] :> decTokenToRationalStr[tok]
  ]
];

(* Map user identifiers without ever binding E/D/N/C/O to System` symbols while keeping standard
   identifiers (q1, p1, s, t, mb, mw, mz, mt) in Global` without InputForm backticks! *)
mapUserSym[name_String] := Which[
  StringContainsQ[name, "_"], Symbol["Global`amfUsrX" <> StringRiffle[ToString /@ ToCharacterCode[name], "$"]],
  StringStartsQ[name, "amfUsr"], Symbol["Global`amfUsrU" <> name],
  NameQ["System`" <> name], Symbol["Global`amfUsrS" <> name],
  True, Symbol["Global`" <> name]
];

declaredUserNames = <||>;

parseExactNum[val_] := Module[{normStr, raw, cleaned, remSyms},
  Which[
    IntegerQ[val] || Head[val] === Rational || (Head[val] === Complex && ExactNumberQ[val]),
      val,
    NumericQ[val] && ExactNumberQ[val],
      val,
    NumericQ[val],
      Rationalize[val, 0],
    StringQ[val],
      normStr = rationalizeInlineDecimalsStr[StringTrim[val]];
      raw = Quiet[Check[
        Block[{$Context = "AMFVal`", $ContextPath = {}},
          ToExpression[normStr, InputForm]
        ],
        $Failed
      ]];
      If[raw === $Failed || raw === Null, Return[$Failed]];
      cleaned = raw /. {
        Symbol["AMFVal`I"] :> Complex[0, 1],
        Symbol["AMFVal`imunit"] :> Complex[0, 1],
        Symbol["AMFVal`Pi"] :> System`Pi,
        Symbol["AMFVal`Sqrt"] :> System`Sqrt,
        Symbol["AMFVal`Complex"] :> System`Complex,
        Symbol["AMFVal`Rational"] :> System`Rational,
        Symbol["AMFVal`Plus"] :> System`Plus,
        Symbol["AMFVal`Times"] :> System`Times,
        Symbol["AMFVal`Power"] :> System`Power
      };
      remSyms = Cases[cleaned, s_Symbol /; Context[Unevaluated[s]] =!= "System`", {0, Infinity}, Heads -> True];
      If[remSyms =!= {} || !NumericQ[cleaned], Return[$Failed]];
      cleaned /. x_Real :> Rationalize[x, 0],
    True,
      $Failed
  ]
];

parseExpr[val_] := Module[{normStr, raw, headRules, cleaned},
  Which[
    IntegerQ[val] || Head[val] === Rational || (Head[val] === Complex && ExactNumberQ[val]),
      val,
    NumericQ[val] && ExactNumberQ[val],
      val,
    NumericQ[val],
      Rationalize[val, 0],
    StringQ[val],
      normStr = rationalizeInlineDecimalsStr[StringTrim[val]];
      normStr = StringReplace[normStr,
        name : RegularExpression["[A-Za-z_][A-Za-z0-9_$]*"] /; StringContainsQ[name, "_"] :>
          Context[mapUserSym[name]] <> SymbolName[mapUserSym[name]]
      ];
      raw = Quiet[Check[
        Block[{$Context = "AMFRaw`", $ContextPath = {}},
          ToExpression[normStr, InputForm]
        ],
        $Failed
      ]];
      If[raw === $Failed || raw === Null, Return[$Failed]];
      headRules = {
        Symbol["AMFRaw`Plus"] :> System`Plus,
        Symbol["AMFRaw`Times"] :> System`Times,
        Symbol["AMFRaw`Power"] :> System`Power,
        Symbol["AMFRaw`Rational"] :> System`Rational,
        Symbol["AMFRaw`Complex"] :> System`Complex,
        Symbol["AMFRaw`Sqrt"] :> System`Sqrt,
        Symbol["AMFRaw`List"] :> System`List
      };
      If[!KeyExistsQ[declaredUserNames, "Pi"],
        AppendTo[headRules, Symbol["AMFRaw`Pi"] :> System`Pi]
      ];
      If[!KeyExistsQ[declaredUserNames, "I"],
        AppendTo[headRules, Symbol["AMFRaw`I"] :> Complex[0, 1]]
      ];
      If[!KeyExistsQ[declaredUserNames, "imunit"],
        AppendTo[headRules, Symbol["AMFRaw`imunit"] :> Complex[0, 1]]
      ];
      cleaned = (raw /. headRules) /. {
        (s_Symbol /; Context[Unevaluated[s]] === "AMFRaw`") :>
          mapUserSym[SymbolName[Unevaluated[s]]]
      };
      cleaned /. x_Real :> Rationalize[x, 0],
    True,
      $Failed
  ]
];

canonEps[expr_] := expr /. {
  (s_Symbol /; Context[Unevaluated[s]] =!= "System`" &&
    MemberQ[{"ep", "eps", "\[Epsilon]"}, SymbolName[Unevaluated[s]]]) :> Global`eps
};

sanitizeTopoIdentifier[raw_String] := Module[{clean},
  clean = StringReplace[
    StringTrim[raw],
    {"$" -> "S", "_" -> "U", "-" -> "M", RegularExpression["[^A-Za-z0-9]"] -> "X"}
  ];
  If[StringLength[clean] == 0 || !LetterQ[StringTake[clean, 1]],
    clean = "topo" <> clean
  ];
  If[UpperCaseQ[StringTake[clean, 1]],
    clean = ToLowerCase[StringTake[clean, 1]] <> StringDrop[clean, 1]
  ];
  clean
];

validatePostScalingSeries[canonExpr_, loopOrd_Integer, maxPow_Integer] := Module[{coeffs},
  If[!FreeQ[canonExpr, Indeterminate | _DirectedInfinity | ComplexInfinity | $Failed],
    Return[False]
  ];
  If[Complement[Cases[canonExpr, _Symbol, Infinity], {Global`eps}] =!= {},
    Return[False]
  ];
  coeffs = Table[Coefficient[canonExpr, Global`eps, pw], {pw, -2 * loopOrd, maxPow}];
  AllTrue[coeffs, (NumericQ[#] && FreeQ[#, Indeterminate | _DirectedInfinity | ComplexInfinity | $Failed] && !MachineNumberQ[#]) &]
];

reqPath = Environment["HEP_AMF2_REQUEST"];
outDir = Environment["HEP_AMF2_OUT"];
deCacheDir = Environment["HEP_AMF2_DE_CACHE_DIR"];
If[!StringQ[deCacheDir], deCacheDir = ""];
If[StringLength[deCacheDir] > 0 && !DirectoryQ[deCacheDir],
  Quiet[CreateDirectory[deCacheDir, CreateIntermediateDirectories -> True]]
];
If[(!StringQ[reqPath] || StringLength[reqPath] == 0) && Length[$ScriptCommandLine] >= 2,
  reqPath = $ScriptCommandLine[[2]]
];
If[(!StringQ[outDir] || StringLength[outDir] == 0) && StringQ[reqPath],
  outDir = DirectoryName[ExpandFileName[reqPath]]
];
If[!DirectoryQ[outDir], CreateDirectory[outDir, CreateIntermediateDirectories -> True]];

reportPath = FileNameJoin[{outDir, "amflow2_report.json"}];
valuesPath = FileNameJoin[{outDir, "amflow2_values.wl"}];

report = <|
  "schema_version" -> "hep_agent.ws2_amflow2_report.v1",
  "passed" -> False,
  "checks" -> {}
|>;
addCheck[name_String, ok_] := (
  report["checks"] = Append[report["checks"], <|"name" -> name, "passed" -> TrueQ[ok]|>]
);
failOut[msg_String] := (
  report["error"] = msg;
  report["elapsed_seconds"] = N[AbsoluteTime[] - wsStart];
  writeRawJSON[reportPath, report];
  Print["AMF2_ENGINE_ERROR: ", msg];
  closeOpenSubkernels[];
  Exit[2]
);

If[!StringQ[reqPath] || !FileExistsQ[reqPath], failOut["Missing request JSON: " <> ToString[reqPath]]];
reqBytes = Quiet[Check[ReadByteArray[reqPath], $Failed]];
If[!MatchQ[reqBytes, _ByteArray], failOut["Could not read request JSON bytes"]];
reqFileSha = ToLowerCase[IntegerString[Hash[reqBytes, "SHA256"], 16, 64]];
report["request_file_sha256"] = reqFileSha;
req = Quiet[Check[ImportByteArray[reqBytes, "RawJSON"], $Failed]];
If[!AssociationQ[req], failOut["Invalid JSON request"]];

baseValPath = SelectFirst[Lookup[req, {"base_values_wl_path", "boundary_values_wl_path"}, ""],
  StringQ[#] && StringLength[StringTrim[#]] > 0 &, ""];
verifyBoundaryHash[] := Module[{expSha},
  If[!FileExistsQ[baseValPath] || FileByteCount[baseValPath] == 0,
    failOut["Missing or empty base_values_wl_path: " <> baseValPath]
  ];
  expSha = SelectFirst[Lookup[req, {"base_values_wl_sha256", "boundary_values_wl_sha256"}, ""],
    StringQ[#] && StringLength[#] > 0 &, ""];
  If[!StringMatchQ[expSha, RegularExpression["[0-9a-fA-F]{64}"]],
    failOut["Missing or invalid Point-1 boundary SHA256"]];
  expSha = ToLowerCase[expSha];
  If[ToLowerCase[FileHash[baseValPath, "SHA256", "HexString"]] =!= expSha,
    failOut["Point-1 boundary SHA256 mismatch: " <> baseValPath]
  ]
];
If[baseValPath =!= "", verifyBoundaryHash[]];

pkgPath = Environment["HEP_AMFLOW_PACKAGE"];
strictDePath = Environment["HEP_STRICT_DESOLVER"];
If[!FileExistsQ[pkgPath], failOut["Missing AMFlow package: " <> ToString[pkgPath]]];
If[!FileExistsQ[strictDePath], failOut["Missing strict_desolver.wl: " <> ToString[strictDePath]]];

mode = Lookup[req, "mode", "batch_solve"];
If[!MemberQ[{"batch_solve", "small_int_transport"}, mode],
  failOut["Unsupported mode: " <> ToString[mode]]
];
famId = Lookup[req, "family_id", "family"];
famBaseId = First[StringSplit[famId, "_"]];
kiraTopoRaw = Lookup[req, "kira_topology", "topo"];
kiraTopo = sanitizeTopoIdentifier[ToString[kiraTopoRaw]];
numIdentity = Lookup[req, "numeric_identity", ""];
cfg = Lookup[req, "config", <||>];

refineBasis = TrueQ[Lookup[cfg, "refine_basis", False]];
If[refineBasis,
  failOut["RefineBasis -> True is strictly forbidden in production (CMS complex-mass System-1 abort trap)."]
];
addCheck["refine_basis_locked_false", !refineBasis];

d0 = Round[Lookup[cfg, "d0", 4]];
deSolver = Lookup[cfg, "desolver", "CPP"];
If[deSolver =!= "CPP", failOut["Only DESolver -> CPP is permitted in production"]];
redMode = Lookup[cfg, "reduction_mode", "FireFly"];
skipRed = TrueQ[Lookup[cfg, "skip_reduction", False]];
basisCertified = TrueQ[Lookup[cfg, "basis_certified_independent", False]];
If[skipRed && !basisCertified,
  failOut["SkipReduction -> True refused without basis_certified_independent"]
];
bbRank = Round[Lookup[cfg, "blackbox_rank", 3]];
bbDot = Round[Lookup[cfg, "blackbox_dot", 0]];
useCache = TrueQ[Lookup[cfg, "use_cache", True]];
splitTarget = TrueQ[Lookup[cfg, "split_target", True]];
amfMode = Lookup[cfg, "amf_mode", {"Prescription", "Mass", "Propagator"}];
nThread = Max[1, Round[Lookup[cfg, "n_thread", Lookup[cfg, "n_threads", 8]]]];
precGoal = Round[Lookup[cfg, "precision_goal", 70]];
epsOrder = Round[Lookup[cfg, "eps_order", 6]];

consAssoc = Lookup[req, "momentum_conservation", <||>];
spAssoc = Lookup[req, "scalar_product_rules", <||>];
massAssoc = Lookup[req, "mass_values", <||>];
ptAssoc = Lookup[req, "kinematic_point", <||>];
declaredUserNames = AssociationThread[
  DeleteDuplicates[Join[
    ToString /@ Lookup[req, "loop_momenta", {"q1", "q2"}],
    ToString /@ Lookup[req, "external_momenta", {}],
    If[AssociationQ[consAssoc], ToString /@ Keys[consAssoc], {}],
    If[AssociationQ[massAssoc], ToString /@ Keys[massAssoc], {}],
    If[AssociationQ[ptAssoc], ToString /@ Keys[ptAssoc], {}]
  ]] -> True
];

loopSyms = (mapUserSym[ToString[#]] &) /@ Lookup[req, "loop_momenta", {"q1", "q2"}];
loopOrder = Length[loopSyms];
If[Ceiling[5/2 * epsOrder + 2 * Max[1, loopOrder]] > 100,
  failOut["Requested eps_order=" <> ToString[epsOrder] <> " exceeds AMFlow 100-sample ceiling"]
];
maxLaurentPow = epsOrder - 2 * loopOrder;
compareMaxPow = Round[Lookup[req, "compare_max_pow", Min[2, maxLaurentPow]]];
refBcPath = Lookup[req, "reference_bc_path", ""];

consRules = If[AssociationQ[consAssoc],
  KeyValueMap[(mapUserSym[ToString[#1]] -> parseExpr[#2]) &, consAssoc],
  {}
];
extIndepSyms = (mapUserSym[ToString[#]] &) /@ Lookup[req, "external_momenta", {}];
legSyms = DeleteDuplicates[Join[extIndepSyms, First /@ consRules]];

kinRules = If[AssociationQ[spAssoc],
  KeyValueMap[(parseExpr[#1] -> parseExpr[#2]) &, spAssoc],
  {}
];

spAndScaleBlob = StringJoin[Riffle[
  Join[
    If[AssociationQ[spAssoc], ToString /@ Values[spAssoc], {}],
    If[ListQ[Lookup[req, "scaling", {}]], ToString /@ Lookup[req, "scaling", {}], {}]
  ],
  " "
]];

propsRaw = Lookup[req, "propagators", {}];
massTokens[str_] := StringCases[ToString[str], RegularExpression["[A-Za-z_][A-Za-z0-9_$]*"]];
propMassTokens = Flatten[massTokens[Lookup[#, "mass", "0"]] & /@ propsRaw];
alreadySquaredMassTokenQ[t_String] := Module[{sym, linearAtomQ},
  If[StringEndsQ[t, {"_sq", "_squared", "^2"}], Return[True]];
  If[!StringContainsQ[t, RegularExpression["[A-Za-z]2$"]], Return[False]];
  If[KeyExistsQ[req, "pre_squared_masses"], Return[MemberQ[req["pre_squared_masses"], t]]];
  If[KeyExistsQ[massAssoc, StringDrop[t, -1]] || KeyExistsQ[ptAssoc, StringDrop[t, -1]], Return[False]];
  If[t === "m2" && (KeyExistsQ[massAssoc, "m1"] || MemberQ[propMassTokens, "m1"]), Return[False]];
  sym = mapUserSym[t];
  If[StringContainsQ[spAndScaleBlob, RegularExpression["(?<![A-Za-z0-9_$])" <>
       StringReplace[t, "$" -> "\\$"] <> "\\s*\\^\\s*2\\b"]], Return[False]];
  linearAtomQ[poly_] := !TrueQ[(Coefficient[Expand[poly], sym, 1] /.
    (# -> 0 & /@ DeleteCases[Variables[poly], sym])) === 0];
  Length[massAssoc] > 0 || Length[ptAssoc] > 0 || AnyTrue[Values[kinRules], linearAtomQ]
];

amfProps = Table[
  Module[{pItem = propsRaw[[i]], mExpr, mSymStr, mStrClean, mParsed, mSqPart, squaredAtoms, sgn, sqPart},
    mExpr = parseExpr[pItem["momentum"]];
    mSymStr = Lookup[pItem, "mass", "0"];
    mStrClean = StringTrim[ToString[mSymStr]];
    sgn = Round[Lookup[pItem, "sign", 1]];
    mParsed = If[mSymStr === "0" || mSymStr === 0 || mStrClean === "",
      0,
      parseExpr[mStrClean]
    ];
    If[mExpr === $Failed || mParsed === $Failed,
      failOut["Invalid propagator momentum or mass expression at slot #" <> ToString[i]]
    ];
    squaredAtoms = Select[massTokens[mStrClean], alreadySquaredMassTokenQ];
    mSqPart = Which[
      mParsed === 0 || StringEndsQ[mStrClean, "^2"], mParsed,
      squaredAtoms === {}, mParsed^2,
      True, Cancel[mParsed^2 / parseExpr[First[squaredAtoms]]]
    ];
    sqPart = Expand[mExpr^2 - mSqPart];
    sgn * sqPart
  ],
  {i, Length[propsRaw]}
];

orderedMasterTuples = (Round /@ #) & /@ Lookup[req, "ordered_masters", {}];
If[Length[orderedMasterTuples] == 0, failOut["Empty ordered_masters"]];

rawScalingInput = Lookup[req, "scaling", ConstantArray["1", Length[orderedMasterTuples]]];
If[!ListQ[rawScalingInput] || Length[rawScalingInput] != Length[orderedMasterTuples],
  failOut["Scaling list length mismatch against ordered_masters"]
];
rawScalingExprs = parseExpr /@ rawScalingInput;
If[!FreeQ[rawScalingExprs, $Failed], failOut["Invalid scaling expression in request"]];

fullActiveTuples = (Round /@ #) & /@ Lookup[req, "full_active_masters", {}];
fullScalingInput = Lookup[req, "full_scaling", {}];
fullScalingExprs = If[ListQ[fullScalingInput] && Length[fullScalingInput] == Length[fullActiveTuples],
  parseExpr /@ fullScalingInput,
  {}
];
If[!FreeQ[fullScalingExprs, $Failed], failOut["Invalid full_scaling expression in request"]];

usedSyms = DeleteDuplicates[Join[
  Cases[amfProps, _Symbol, Infinity],
  Cases[Values[kinRules], _Symbol, Infinity],
  Cases[rawScalingExprs, _Symbol, Infinity],
  Cases[fullScalingExprs, _Symbol, Infinity]
]];
massRulesOnly = Select[
  If[AssociationQ[massAssoc], KeyValueMap[(mapUserSym[ToString[#1]] -> parseExactNum[#2]) &, massAssoc], {}],
  MemberQ[usedSyms, First[#]] &
];
pointRules = If[AssociationQ[ptAssoc],
  KeyValueMap[(mapUserSym[ToString[#1]] -> parseExactNum[#2]) &, ptAssoc],
  {}
];
If[!FreeQ[Values[massRulesOnly], $Failed] || !FreeQ[Values[pointRules], $Failed],
  failOut["Non-exact or unparseable mass_values / kinematic_point entry"]
];

scalingList = rawScalingExprs /. Join[massRulesOnly, pointRules];
If[!AllTrue[
    scalingList,
    (NumericQ[#] && FreeQ[#, Indeterminate | _DirectedInfinity | ComplexInfinity | $Failed] &&
     !TrueQ[PossibleZeroQ[#]] && # =!= 0) &
  ],
  failOut["Zero, non-numeric, or unresolved target scaling factor"]
];

(* Pre-flight continuity check for small_int_transport BEFORE launching Kira / AMFlow *)
If[mode === "small_int_transport",
  Module[{bAssoc = Lookup[req, "base_point", <||>], lReq = Lookup[req, "transport_legs", {}],
          curPt, tgtPt, vName, xS, xE, fxAssoc, fxParsed},
    If[!AssociationQ[bAssoc] || Length[bAssoc] == 0,
      failOut["Missing base_point for small_int_transport mode"]
    ];
    If[!ListQ[lReq] || Length[lReq] == 0,
      failOut["Missing transport_legs for small_int_transport mode"]
    ];
    curPt = Association[KeyValueMap[(ToString[#1] -> parseExactNum[#2]) &, bAssoc]];
    tgtPt = Association[KeyValueMap[(ToString[#1] -> parseExactNum[#2]) &, ptAssoc]];
    If[!AllTrue[Values[curPt], NumericQ] || !AllTrue[Values[tgtPt], NumericQ],
      failOut["Non-numeric base_point or target kinematic_point in small_int_transport"]
    ];
    Do[
      Module[{leg = lReq[[li]]},
        vName = ToString[leg["var"]];
        xS = parseExactNum[leg["start"]];
        xE = parseExactNum[leg["end"]];
        fxAssoc = Lookup[leg, "fixed", <||>];
        If[!KeyExistsQ[curPt, vName] || !NumericQ[xS] || !NumericQ[xE],
          failOut["Invalid transport variable or non-numeric endpoints on leg " <> ToString[li]]
        ];
        If[!TrueQ[PossibleZeroQ[curPt[vName] - xS]],
          failOut[
            "Disconnected transport leg " <> ToString[li] <> ": start " <> toStr[xS] <>
            " != current " <> vName <> "=" <> toStr[curPt[vName]]
          ]
        ];
        If[!AssociationQ[fxAssoc], failOut["Invalid fixed map on leg " <> ToString[li]]];
        fxParsed = Association[KeyValueMap[(ToString[#1] -> parseExactNum[#2]) &, fxAssoc]];
        If[KeyExistsQ[fxParsed, vName],
          failOut["Transport leg " <> ToString[li] <> " cannot freeze active variable " <> vName]
        ];
        If[Complement[Keys[fxParsed], Keys[curPt]] =!= {},
          failOut["Transport leg " <> ToString[li] <> " fixed map has unknown coordinates"]
        ];
        Do[
          If[coordK =!= vName,
            If[!KeyExistsQ[fxParsed, coordK] || !TrueQ[PossibleZeroQ[curPt[coordK] - fxParsed[coordK]]],
              failOut[
                "Fixed-coordinate discontinuity on leg " <> ToString[li] <> " for " <> coordK <>
                ": expected " <> toStr[curPt[coordK]] <> ", got " <> toStr[Lookup[fxParsed, coordK, Missing[]]]
              ]
            ]
          ],
          {coordK, Keys[curPt]}
        ];
        curPt[vName] = xE;
      ],
      {li, Length[lReq]}
    ];
    If[Sort[Keys[curPt]] =!= Sort[Keys[tgtPt]] ||
       !AllTrue[Keys[curPt], TrueQ[PossibleZeroQ[curPt[#] - tgtPt[#]]] &],
      failOut[
        "Final transport endpoint " <> toStr[curPt] <> " != declared target kinematic_point " <> toStr[tgtPt]
      ]
    ];
    addCheck["transport_path_continuous_to_target", True];
  ]
];

amfFamSym = Symbol["Global`amf2" <> kiraTopo];

(* Fail-closed unchopped blind comparison helper *)
runBlindVerification[canonVec_List] := Module[
  {refDoc, refRaw, refAssoc = <||>,
   acceptedNames = DeleteDuplicates[{famId, famBaseId, kiraTopo, ToString[kiraTopoRaw]}],
   pows = Range[-2 * loopOrder, compareMaxPow], maxCap = N[Min[70, precGoal]],
   allDigits = {}, perOrderDigits = <||>, worstList = {}, missingRef = {},
   validRef = True, invalidReason = ""},
  If[!StringQ[refBcPath] || StringLength[StringTrim[refBcPath]] == 0,
    Return[<|"compared" -> False|>]
  ];
  If[!FileExistsQ[refBcPath] || FileByteCount[refBcPath] == 0,
    Return[<|
      "compared" -> True,
      "valid" -> False,
      "error" -> "Explicit reference_bc_path missing or empty: " <> refBcPath,
      "reference_bc_path" -> refBcPath,
      "missing_in_reference" -> (toStr /@ orderedMasterTuples),
      "min_digits_overall" -> 0.0,
      "median_digits_overall" -> 0.0
    |>]
  ];
  refBcSha = ToLowerCase[FileHash[refBcPath, "SHA256", "HexString"]];
  If[refBcSha =!= ToLowerCase[Lookup[req, "reference_bc_sha256", ""]], failOut["Reference BC digest mismatch"]];
  refDoc = Block[{$Context = "Global`", $ContextPath = {"System`", "Global`"}}, Quiet[Check[Get[refBcPath], $Failed]]];
  If[refDoc === $Failed,
    Return[<|
      "compared" -> True,
      "valid" -> False,
      "error" -> "Failed to parse reference_bc_path",
      "reference_bc_path" -> refBcPath,
      "missing_in_reference" -> (toStr /@ orderedMasterTuples),
      "min_digits_overall" -> 0.0,
      "median_digits_overall" -> 0.0
    |>]
  ];
  If[AssociationQ[refDoc],
    If[KeyExistsQ[refDoc, "d0"] && Round[refDoc["d0"]] =!= d0,
      validRef = False; invalidReason = "Reference d0 mismatch"
    ];
    If[KeyExistsQ[refDoc, "measure"] && refDoc["measure"] =!= "canonical_bare",
      validRef = False; invalidReason = "Reference measure mismatch"
    ];
    If[KeyExistsQ[refDoc, "numeric_identity"] && StringQ[refDoc["numeric_identity"]] &&
       StringLength[StringTrim[refDoc["numeric_identity"]]] > 0 &&
       StringLength[StringTrim[numIdentity]] > 0 &&
       refDoc["numeric_identity"] =!= numIdentity,
      validRef = False; invalidReason = "Reference numeric_identity mismatch"
    ];
    refRaw = Lookup[refDoc, "canonical_rules", {}],
    refRaw = refDoc
  ];
  If[!ListQ[refRaw], refRaw = {refRaw}];

  Do[
    If[MatchQ[item, _Equal | _Rule | _RuleDelayed],
      Module[{lhs = First[item], rhs = canonEps[Last[item]], idxs = Null, lhsNameOk = True},
        Which[
          MatchQ[lhs, h_Symbol[_String, _List] /; SymbolName[Unevaluated[h]] === "CanonInt"],
            lhsNameOk = MemberQ[acceptedNames, First[lhs]];
            idxs = Round /@ Last[lhs],
          MatchQ[lhs, _Symbol[_Symbol, _List, __Integer]],
            lhsNameOk = MemberQ[Append[acceptedNames, SymbolName[amfFamSym]], SymbolName[First[lhs]]];
            idxs = Round /@ Drop[List @@ lhs, 2],
          MatchQ[lhs, _Symbol[__Integer][___]],
            lhsNameOk = MemberQ[Append[acceptedNames, "j"], SymbolName[Head[Head[lhs]]]];
            idxs = Round /@ (List @@ Head[lhs]),
          MatchQ[lhs, _Symbol[__Integer]],
            lhsNameOk = MemberQ[Append[acceptedNames, "j"], SymbolName[Head[lhs]]];
            idxs = Round /@ (List @@ lhs),
          True,
            lhsNameOk = False; idxs = Null
        ];
        If[!lhsNameOk,
          validRef = False; invalidReason = "Foreign family identifier in reference rules"
        ];
        If[!FreeQ[rhs, Indeterminate | _DirectedInfinity | ComplexInfinity | $Failed] || !FreeQ[rhs, _?MachineNumberQ],
          validRef = False; invalidReason = "Non-finite or MachinePrecision expression in reference rules"
        ];
        If[lhsNameOk && ListQ[idxs], refAssoc[idxs] = rhs];
      ]
    ],
    {item, Flatten[refRaw]}
  ];

  If[!validRef,
    Return[<|
      "compared" -> True,
      "valid" -> False,
      "error" -> invalidReason,
      "reference_bc_path" -> refBcPath,
      "missing_in_reference" -> (toStr /@ orderedMasterTuples),
      "min_digits_overall" -> 0.0,
      "median_digits_overall" -> 0.0
    |>]
  ];

  Do[perOrderDigits[ToString[pw]] = {}, {pw, pows}];

  Do[
    Module[{idxT = orderedMasterTuples[[mi]], gotExpr = canonVec[[mi]], refExpr, scaleMag,
            rawGotC, rawRefC, effCap, gotC, refC, diff, mag, dig},
      If[!KeyExistsQ[refAssoc, idxT],
        AppendTo[missingRef, toStr[idxT]];
        Continue[];
      ];
      refExpr = refAssoc[idxT];
      If[!FreeQ[gotExpr, _?MachineNumberQ] || !FreeQ[refExpr, _?MachineNumberQ],
        validRef = False; invalidReason = "MachinePrecision coefficient in blind comparison";
        Break[];
      ];
      scaleMag = Max[10^-300, Max[Table[Abs[SetPrecision[Coefficient[refExpr, Global`eps, p], 110]], {p, pows}]]];
      Do[
        rawGotC = Coefficient[gotExpr, Global`eps, pw];
        rawRefC = Coefficient[refExpr, Global`eps, pw];
        If[!NumericQ[rawGotC] || !NumericQ[rawRefC] || MachineNumberQ[rawGotC] || MachineNumberQ[rawRefC],
          validRef = False; invalidReason = "Invalid or MachinePrecision Laurent coefficient";
          Break[];
        ];
        effCap = N[Min[maxCap, Precision[rawGotC], Precision[rawRefC]]];
        gotC = SetPrecision[rawGotC, 110];
        refC = SetPrecision[rawRefC, 110];
        diff = Abs[gotC - refC];
        mag = Max[Abs[refC], Abs[gotC]];
        dig = Which[
          mag < scaleMag * 10^-60,
            If[diff == 0, effCap, N[Min[effCap, Max[0.0, -Log10[diff / scaleMag]]]]],
          diff == 0, effCap,
          True, N[Min[effCap, Max[0.0, -Log10[diff / mag]]]]
        ];
        AppendTo[allDigits, dig];
        perOrderDigits[ToString[pw]] = Append[perOrderDigits[ToString[pw]], dig];
        AppendTo[worstList, <|"indices" -> idxT, "eps_pow" -> pw, "digits" -> dig|>];
      , {pw, pows}];
      If[!validRef, Break[]];
    ],
    {mi, Length[orderedMasterTuples]}
  ];

  If[!validRef,
    Return[<|
      "compared" -> True,
      "valid" -> False,
      "error" -> invalidReason,
      "reference_bc_path" -> refBcPath,
      "missing_in_reference" -> missingRef,
      "min_digits_overall" -> 0.0,
      "median_digits_overall" -> 0.0
    |>]
  ];

  <|
    "compared" -> True,
    "valid" -> True,
    "reference_bc_path" -> refBcPath,
    "compared_orders" -> pows,
    "compared_master_count" -> Length[orderedMasterTuples] - Length[missingRef],
    "missing_in_reference" -> missingRef,
    "min_digits_overall" -> If[allDigits === {}, 0.0, N[Min[allDigits]]],
    "median_digits_overall" -> If[allDigits === {}, 0.0, N[Median[allDigits]]],
    "per_order_min_digits" -> Association[Table[
      k -> If[perOrderDigits[k] === {}, 0.0, N[Min[perOrderDigits[k]]]],
      {k, Keys[perOrderDigits]}
    ]],
    "worst_entries" -> Take[SortBy[worstList, #["digits"] &], UpTo[10]]
  |>
];

(* Physical +i0 channel & contour helpers for 1D kinematic transport *)
buildChannelSpecsAndThresholds[varSym_Symbol, fixedRules_List] := Module[
  {subRules = Join[massRulesOnly, fixedRules], loopZeroRules = (# -> 0 & /@ loopSyms),
   propShifts, rawChans, depChans, realMasses, coeffTuples, maxSum, thrSq},
  propShifts = Table[
    Module[{mExpr = parseExpr[propsRaw[[i]]["momentum"]]},
      Expand[(mExpr /. loopZeroRules)^2] /. consRules /. kinRules
    ],
    {i, Length[propsRaw]}
  ];
  rawChans = DeleteDuplicates[Expand[Join[Values[kinRules], propShifts] /. subRules]];
  depChans = Select[
    rawChans,
    (!FreeQ[#, varSym] &&
     Complement[Cases[#, _Symbol, Infinity], {varSym}] === {} &&
     FreeQ[N[# /. varSym -> 137/11, 30], _Complex]) &
  ];
  realMasses = DeleteDuplicates[Select[
    Values[massRulesOnly],
    NumericQ[#] && Im[#] == 0 && Re[#] > 0 &
  ]];
  maxSum = Max[3, loopOrder + 2];
  thrSq = If[Length[realMasses] == 0,
    {0},
    coeffTuples = Select[Tuples[Range[0, maxSum], Length[realMasses]], Total[#] <= maxSum &];
    DeleteDuplicates[Expand[(# . realMasses)^2] & /@ coeffTuples]
  ];
  {depChans, thrSq}
];

inferPolePlusI0Sign[
  xPole_,
  defaultSign_Integer,
  varSym_Symbol,
  chanExprs_List,
  thrSq_List,
  explicitSigns_Association,
  prescSign_Integer : 1
] := Block[
  {$MinPrecision = 0, $MaxPrecision = Infinity},
  Module[
    {explicitHits, evals, thrMatches, thrSlopes, timelikeMatches, tlSlopes, pSgn = If[prescSign < 0, -1, 1], eqOpp},
    evals = Reap[
      Do[
        Module[{qv = Quiet[N[qExpr /. varSym -> xPole, 40]], qs = Quiet[N[(D[qExpr, varSym]) /. varSym -> xPole, 40]]},
          If[NumericQ[qv] && NumericQ[qs] && Abs[Im[qv]] < 10^-9 && Abs[Im[qs]] < 10^-9 && Abs[Re[qs]] > 10^-12,
            Sow[{Re[qv], Re[qs]}]
          ]
        ],
        {qExpr, chanExprs}
      ]
    ][[2]];
    evals = If[evals === {}, {}, First[evals]];

    thrMatches = Select[
      evals,
      Function[channel, If[thrSq === {}, Abs[channel[[1]]] < 10^-5,
        channel[[1]] >= -10^-6 && AnyTrue[thrSq,
        Function[msq, Abs[channel[[1]] - N[msq, 40]] < 10^-5 * Max[1, Abs[N[msq, 40]]]]]]]
    ];
    thrSlopes = DeleteDuplicates[Sign[#[[2]]] & /@ thrMatches];
    timelikeMatches = Select[evals, #[[1]] >= -10^-6 &];
    tlSlopes = DeleteDuplicates[Sign[#[[2]]] & /@ timelikeMatches];
    eqOpp = AnyTrue[
      Subsets[evals, {2}],
      (Abs[#[[1, 1]] - #[[2, 1]]] < 10^-5 * Max[1, Abs[#[[1, 1]]]] && Sign[#[[1, 2]]] =!= Sign[#[[2, 2]]]) &
    ];
    If[Length[thrSlopes] > 1 || (thrMatches === {} && thrSq === {} && Length[tlSlopes] > 1) || eqOpp, Return[$Failed, Module]];
    explicitHits = Select[Keys[explicitSigns], NumericQ[#] && Abs[# - xPole] < 10^-5 * Max[1, Abs[xPole]] &];
    If[Length[explicitHits] >= 1,
      Return[If[Round[explicitSigns[First[explicitHits]]] < 0, -1, 1], Module]
    ];
    Which[
      thrSlopes =!= {}, pSgn * First[thrSlopes],
      thrMatches === {} && thrSq === {} && tlSlopes =!= {}, pSgn * First[tlSlopes],
      True, If[defaultSign < 0, -1, 1]
    ]
  ]
];

segPointDist[z_, segMin_, segMax_] := Block[{$MinPrecision = 0, $MaxPrecision = Infinity},
  Module[{rx = Re[N[z, 40]], ry = Im[N[z, 40]], dx},
    dx = Max[0, segMin - rx, rx - segMax];
    Sqrt[dx^2 + ry^2]
  ]
];

buildContourSegments[
  poles_List,
  xStart_,
  xEnd_,
  contourSign_Integer,
  varSym_Symbol : Global`eta,
  chanExprs_List : {},
  thrSq_List : {0},
  explicitSigns_Association : <||>,
  prescSign_Integer : 1
] := Block[{$MinPrecision = 0, $MaxPrecision = Infinity},
  Module[
    {realTol = 10^-8, x0 = Rationalize[xStart, 0], x1 = Rationalize[xEnd, 0],
     xmin, xmax, dir, endHits, rawInteriorReal, sortedReal, orderedReal,
     complexPoles, anchors, segs = {}},
    If[x0 == x1, Return[{}, Module]];
    xmin = Min[x0, x1];
    xmax = Max[x0, x1];
    dir = Sign[x1 - x0];

    endHits = Select[poles, Abs[Im[N[#, 40]]] <= realTol && (Abs[Re[N[#, 40]] - x0] <= realTol || Abs[Re[N[#, 40]] - x1] <= realTol) &];
    If[Length[endHits] > 0,
      Print["AMF2_CONTOUR_ENDPOINT_POLE: ", endHits];
      Throw[<|"contour_error" -> "Contour endpoint coincides with singular pole: " <> ToString[endHits, InputForm]|>, "AMF2ContourAbort"];
    ];

    rawInteriorReal = Sort[Re[N[#, 50]] & /@ Select[
      poles,
      Abs[Im[N[#, 40]]] <= realTol && Re[N[#, 40]] > xmin + realTol && Re[N[#, 40]] < xmax - realTol &
    ]];
    sortedReal = If[rawInteriorReal === {},
      {},
      Mean /@ Split[rawInteriorReal, Abs[#1 - #2] < 10^-6 * Max[1, Abs[#1]] &]
    ];
    If[Length[sortedReal] == 0,
      Return[{DESolver`RunSegment[poles, x0, x1]}, Module]
    ];

    orderedReal = If[dir > 0, sortedReal, Reverse[sortedReal]];
    complexPoles = Select[poles, Abs[Im[N[#, 40]]] > realTol &];
    anchors = Join[
      {x0},
      Table[Rationalize[(orderedReal[[m]] + orderedReal[[m + 1]]) / 2, 10^-12], {m, 1, Length[orderedReal] - 1}],
      {x1}
    ];

    Do[
      Module[{aM = anchors[[m]], bM = anchors[[m + 1]], pM = orderedReal[[m]],
              rM, hx, alphaM, betaM, segLo, segHi, segLen, otherPoles, dMin,
              dyCap, dyRat, sLoc, pRat, apex},
        rM = Min[Abs[pM - aM], Abs[bM - pM]];
        hx = Rationalize[N[rM / 2, 30], N[rM, 30] / 10000];
        pRat = Rationalize[pM, N[rM, 30] / 10^10];
        alphaM = pRat - dir * hx;
        betaM = pRat + dir * hx;
        segLo = Min[alphaM, betaM];
        segHi = Max[alphaM, betaM];
        segLen = Abs[betaM - alphaM];

        otherPoles = Join[
          complexPoles,
          Select[poles, Abs[Im[N[#, 40]]] <= realTol && Abs[Re[N[#, 40]] - pM] > 10^-5 * Max[1, Abs[pM]] &]
        ];
        dMin = If[Length[otherPoles] == 0,
          Infinity,
          Min[Table[segPointDist[zp, segLo, segHi], {zp, otherPoles}]]
        ];
        (* Strict clamp: |delta_y| <= min(0.15 * |seg|, 0.35 * d_min) *)
        dyCap = N[Min[15/100 * segLen, If[dMin === Infinity, Infinity, 35/100 * dMin]], 30];
        dyRat = Rationalize[98/100 * dyCap, dyCap / 10000];
        If[dyRat <= 0 || dyRat > 15/100 * segLen || (dMin =!= Infinity && dyRat > 35/100 * dMin),
          dyRat = Rationalize[95/100 * dyCap, dyCap / 100000]
        ];

        sLoc = inferPolePlusI0Sign[pM, contourSign, varSym, chanExprs, thrSq, explicitSigns, prescSign];
        If[sLoc === $Failed,
          Print["AMF2_OPPOSED_SLOPE_POLE: ", pM];
          Throw[
            <|"contour_error" -> "Coincident opposed-slope real threshold pole at " <> ToString[pM, InputForm] <> " requires coordinate split or explicit pole_contour_signs"|>,
            "AMF2ContourAbort"
          ];
        ];
        apex = pRat + I * sLoc * dyRat;

        If[Abs[alphaM - aM] > 0, AppendTo[segs, DESolver`RunSegment[poles, aM, alphaM]]];
        AppendTo[segs, DESolver`RunSegment[poles, alphaM, apex]];
        AppendTo[segs, DESolver`RunSegment[poles, apex, betaM]];
        If[Abs[bM - betaM] > 0, AppendTo[segs, DESolver`RunSegment[poles, betaM, bM]]];
      ],
      {m, Length[orderedReal]}
    ];
    segs
  ]
];

(* Transitive non-zero coupling closure to prune decoupled supersector masters from DE matrices *)
pruneDecoupledDeBlock[masters_List, deMat_List, reqTargets_List] := Module[
  {activePos, changed = True, nM = Length[masters]},
  activePos = Flatten[Position[masters, #] & /@ reqTargets];
  If[Length[activePos] == 0, Return[{masters, deMat}]];
  activePos = Sort[DeleteDuplicates[activePos]];
  While[changed,
    changed = False;
    Do[
      If[!MemberQ[activePos, col] && AnyTrue[activePos, (deMat[[#, col]] =!= 0) &],
        AppendTo[activePos, col];
        changed = True;
      ],
      {col, 1, nM}
    ];
    activePos = Sort[activePos];
  ];
  {masters[[activePos]], deMat[[activePos, activePos]]}
];

partitionMaximalSectorGroups[tuples_List, jHead_, famSym_] := Module[
  {masks, distinctMasks, maxMasks, groups = <||>},
  masks = Table[Total[MapIndexed[If[#1 > 0, 2^(First[#2] - 1), 0] &, tuples[[i]]]], {i, Length[tuples]}];
  distinctMasks = DeleteDuplicates[masks];
  maxMasks = Select[distinctMasks, Function[m, !AnyTrue[distinctMasks, (# =!= m && BitAnd[m, #] === m) &]]];
  Do[groups[mm] = {}, {mm, maxMasks}];
  Do[
    Module[{mk = masks[[i]], hostMask},
      hostMask = SelectFirst[maxMasks, BitAnd[mk, #] === mk &];
      groups[hostMask] = Append[groups[hostMask], tuples[[i]]];
    ],
    {i, Length[tuples]}
  ];
  Table[
    <|
      "sector_mask" -> mm,
      "tuples" -> groups[mm],
      "j_targets" -> ((jHead[famSym, Sequence @@ #] &) /@ groups[mm])
    |>,
    {mm, maxMasks}
  ]
];

combineBlockDiagonalDe[blocks_List] := Module[
  {nBlocks = Length[blocks], dims, totalDim, fullMasters = {}, fullMat, offset = 0},
  If[nBlocks == 1,
    Return[{blocks[[1]]["masterde"], blocks[[1]]["deMatCanon"]}]
  ];
  dims = (Length[#["masterde"]] &) /@ blocks;
  totalDim = Total[dims];
  fullMat = ConstantArray[0, {totalDim, totalDim}];
  Do[
    Module[{bm = blocks[[bi]]["masterde"], bd = blocks[[bi]]["deMatCanon"], d = dims[[bi]]},
      fullMasters = Join[fullMasters, bm];
      fullMat[[offset + 1 ;; offset + d, offset + 1 ;; offset + d]] = bd;
      offset += d;
    ],
    {bi, nBlocks}
  ];
  {fullMasters, fullMat}
];

estimateEpsPoleLoss[deMat_, varSym_Symbol, xSample_] := Module[{numX, serList, losses},
  numX = Rationalize[N[xSample + Pi / 17, 20], 10^-8];
  serList = Quiet[Check[
    Table[Series[entry /. varSym -> numX, {Global`eps, 0, 0}], {entry, Select[Flatten[deMat], # =!= 0 &]}],
    {}
  ]];
  If[!ListQ[serList] || serList === {}, Return[0]];
  losses = Cases[serList, s_SeriesData :> Max[0, Ceiling[-(s[[4]] / s[[6]])]], {0, Infinity}];
  If[losses === {}, 0, Max[0, Max[losses]]]
];

CheckAbort[
  Get[pkgPath];
  AMFlow`Private`$DESolverPath = strictDePath;
  If[StringQ[Environment["HEP_WOLFRAM_KERNEL"]] && StringLength[Environment["HEP_WOLFRAM_KERNEL"]] > 0,
    AMFlow`Private`$WolframPath = Environment["HEP_WOLFRAM_KERNEL"]
  ];

  AMFlow`SetReductionOptions[
    "IBPReducer" -> "Kira",
    "BlackBoxRank" -> bbRank,
    "BlackBoxDot" -> bbDot,
    "ComplexMode" -> True,
    "DeleteBlackBoxDirectory" -> False
  ];
  AMFlow`SetReducerOptions["ReductionMode" -> redMode];

  optNames = First /@ Options[AMFlow`SetAMFOptions];
  amfOpts = Select[{
    "D0" -> d0,
    "DESolver" -> "CPP",
    "UseCache" -> useCache,
    "SplitTarget" -> splitTarget,
    "SkipReduction" -> skipRed,
    "RefineBasis" -> False,
    "AMFMode" -> amfMode,
    "ChopPre" -> Max[50, precGoal]
  }, MemberQ[optNames, First[#]] &];
  AMFlow`SetAMFOptions @@ amfOpts;

  prescRaw = Lookup[req, "prescription", Null];
  i0PrescSign = If[Round[Lookup[req, "i0_prescription_sign", 1]] < 0, -1, 1];
  prescVec = If[ListQ[prescRaw] && Length[prescRaw] == loopOrder && AllTrue[prescRaw, (Round[#] == 1 || Round[#] == -1) &],
    Round /@ prescRaw,
    ConstantArray[i0PrescSign, loopOrder]
  ];
  i0PrescSign = If[Length[prescVec] > 0 && First[prescVec] < 0, -1, 1];

  setupNThread = Max[1, Min[nThread, 16]];
  reusedSubsystemSolutions = 0;

  origAMFSystemsSetup = DownValues[AMFlow`AMFSystemsSetup];
  AMFlow`AMFSystemsSetup[prefArg_] := Module[{resSys},
    resSys = Block[{origSetup},
      DownValues[origSetup] = origAMFSystemsSetup /. HoldPattern[AMFlow`AMFSystemsSetup] :> origSetup;
      AMFlow`AMFlowInfo["NThread"] = setupNThread;
      AMFlow`Private`NThread = setupNThread;
      origSetup[prefArg]
    ];
    closeOpenSubkernels[];
    resSys
  ];

  origAMFSystemSolution = DownValues[AMFlow`AMFSystemSolution];
  AMFlow`AMFSystemSolution[sysidArg_, epslistArg_] := Module[
    {subSys, solFile, solSigFile, solLogOut, diffeqFile, bChange, bcKeys, bmiNow, dirVal, solSig = Null, cachedSol, canReuse = False},
    subSys = Quiet[Check[AMFlow`AMFSystemRead[sysidArg, "SubSystem"], $Failed]];
    solFile = Quiet[Check[AMFlow`AMFSystemPathTo[sysidArg, "Solution"], ""]];
    If[useCache && ListQ[subSys] && subSys =!= {} && StringQ[solFile] && StringLength[solFile] > 0,
      solSigFile = solFile <> ".sig.wl";
      diffeqFile = AMFlow`AMFSystemPathTo[sysidArg, "Diffeq"];
      bChange = Quiet[Check[AMFlow`AMFSystemRead[sysidArg, "BasisChange"], $Failed]];
      dirVal = Quiet[Check[AMFlow`AMFSystemRead[sysidArg, "Direction"], $Failed]];
      bmiNow = Quiet[Check[AMFlow`AMFSystemCombineSolution /@ subSys, $Failed]];
      If[ListQ[bChange] && Length[bChange] >= 2 && dirVal =!= $Failed && ListQ[bmiNow] && FileExistsQ[diffeqFile],
        bcKeys = Keys[bChange[[2]]];
        solSig = sha256HexStr[toStr[{
          "eps" -> epslistArg,
          "bmi" -> bmiNow,
          "de_sha" -> FileHash[diffeqFile, "SHA256", "HexString"],
          "wp" -> AMFlow`Private`$WorkingPre,
          "cp" -> AMFlow`Private`$ChopPre,
          "rp" -> AMFlow`Private`$RationalizePre,
          "xo" -> AMFlow`Private`$XOrder,
          "exo" -> AMFlow`Private`$ExtraXOrder,
          "lo" -> AMFlow`Private`$LearnXOrder,
          "to" -> AMFlow`Private`$TestXOrder,
          "rl" -> AMFlow`Private`$RunLength,
          "dir" -> dirVal,
          "solver" -> AMFlow`Private`$DESolver,
          "keys" -> bcKeys
        }]];
        If[FileExistsQ[solFile] && FileExistsQ[solSigFile] && Quiet[Check[Get[solSigFile], ""]] === solSig,
          cachedSol = Quiet[Check[Get[solFile], $Failed]];
          If[ListQ[cachedSol] && Length[cachedSol] == Length[bcKeys] &&
             Keys[cachedSol] === bcKeys &&
             FreeQ[cachedSol, Indeterminate | _DirectedInfinity | ComplexInfinity | $Failed] &&
             Variables[Values[cachedSol]] === {} &&
             AllTrue[Values[cachedSol], (ListQ[#] && Length[#] == Length[epslistArg]) &],
            canReuse = True;
          ];
        ];
        If[canReuse,
          AMFlow`AMFSystemWrite[sysidArg, "EpsList", epslistArg];
          AMFlow`AMFSystemWrite[sysidArg, "BoundaryMI", bmiNow];
          reusedSubsystemSolutions++;
          Print["AMFSystemSolution: reused verified checkpoint for system ", sysidArg, "."];
          Return[Null, Module];
        ];
      ];
    ];
    If[StringQ[solFile] && StringLength[solFile] > 0,
      solLogOut = solFile <> ".log.out";
      If[FileExistsQ[solLogOut] && FileByteCount[solLogOut] > 0,
        Quiet[CopyFile[
          solLogOut,
          solFile <> "_prev_" <> IntegerString[Round[AbsoluteTime[] * 1000]] <> "_" <> IntegerString[RandomInteger[{1000, 9999}]] <> ".log.out",
          OverwriteTarget -> True
        ]]
      ];
    ];
    Block[{origSol},
      DownValues[origSol] = origAMFSystemSolution /. HoldPattern[AMFlow`AMFSystemSolution] :> origSol;
      AMFlow`AMFlowInfo["NThread"] = nThread;
      AMFlow`Private`NThread = nThread;
      origSol[sysidArg, epslistArg];
    ];
    AMFlow`AMFlowInfo["NThread"] = setupNThread;
    AMFlow`Private`NThread = setupNThread;
    If[useCache && ListQ[subSys] && subSys =!= {} && StringQ[solSig] && FileExistsQ[solFile],
      putAtomicWL[solSig, solSigFile]
    ];
  ];

  AMFlow`AMFlowInfo["Family"] = amfFamSym;
  AMFlow`AMFlowInfo["Loop"] = loopSyms;
  AMFlow`AMFlowInfo["Leg"] = legSyms;
  AMFlow`AMFlowInfo["Conservation"] = consRules;
  AMFlow`AMFlowInfo["Replacement"] = kinRules;
  AMFlow`AMFlowInfo["Propagator"] = amfProps;
  AMFlow`AMFlowInfo["Prescription"] = prescVec;
  AMFlow`AMFlowInfo["NThread"] = If[mode === "batch_solve", setupNThread, nThread];

  jHead = If[NameQ["AMFlow`Private`$JHead"], AMFlow`Private`$JHead, Symbol["Global`j"]];
  jTargets = (jHead[amfFamSym, Sequence @@ #] &) /@ orderedMasterTuples;
  SetDirectory[outDir];

  wpConv = Max[160, precGoal + 60];
  (* Theorem 1 exact measure bridge: I_Canon^(L, D0) = (i * Pi^((D0 - 2*eps)/2))^L * I_AMF *)
  prefFactorExpr = ((-I) / Pi^((d0 - 2 * Global`eps)/2))^loopOrder;
  invPrefSeries = N[Normal[Series[1 / prefFactorExpr, {Global`eps, 0, epsOrder + 4}]], wpConv];

  canonVecOut = {};
  amfRawRulesOut = {};

  If[mode === "batch_solve",
    AMFlow`AMFlowInfo["Numeric"] = Join[massRulesOnly, pointRules];
    tSolve0 = AbsoluteTime[];
    solRaw = AMFlow`SolveIntegrals[jTargets, precGoal, epsOrder];
    tSolveElapsed = N[AbsoluteTime[] - tSolve0];
    closeOpenSubkernels[];
    If[!ListQ[solRaw], failOut["SolveIntegrals returned non-list result"]];
    report["solve_elapsed_seconds"] = tSolveElapsed;
    report["reused_subsystem_solutions"] = reusedSubsystemSolutions;
    If[reusedSubsystemSolutions > 0 && StringQ[Environment["HEP_CPP_EVIDENCE_DIR"]] &&
       FileNames["cpp_*.json", Environment["HEP_CPP_EVIDENCE_DIR"]] === {},
      Get[strictDePath];
      DESolver`Private`LoadLink[];
      Quiet[Check[LinkClose[DESolver`Private`DESolverLink[$KernelID]], Null]];
    ];

    allFinite = True;
    Do[
      Module[{jk = jTargets[[mi]], rawV, canonV},
        rawV = canonEps[jk /. solRaw];
        If[!FreeQ[rawV, jHead | Indeterminate | _DirectedInfinity | ComplexInfinity | $Failed],
          allFinite = False;
          failOut["Non-finite or unresolved AMFlow integral at master #" <> ToString[mi]]
        ];
        canonV = Expand[Normal[Series[SetPrecision[rawV, wpConv] * invPrefSeries / scalingList[[mi]], {Global`eps, 0, maxLaurentPow}]]];
        If[!validatePostScalingSeries[canonV, loopOrder, maxLaurentPow],
          allFinite = False;
          failOut["Non-finite or unresolved post-scaling canonical series at master #" <> ToString[mi]]
        ];
        AppendTo[canonVecOut, canonV];
        AppendTo[amfRawRulesOut, CanonInt[famId, orderedMasterTuples[[mi]]] -> rawV];
      ],
      {mi, Length[orderedMasterTuples]}
    ];
    addCheck["all_targets_solved_finite", allFinite && Length[canonVecOut] == Length[orderedMasterTuples]];
    ,
    (* mode === "small_int_transport" *)
    basePtAssoc = Lookup[req, "base_point", <||>];
    basePointRules = KeyValueMap[(mapUserSym[ToString[#1]] -> parseExactNum[#2]) &, basePtAssoc];
    If[!FreeQ[Values[basePointRules], $Failed], failOut["Non-exact or unparseable base_point entry"]];
    legsReq = Lookup[req, "transport_legs", {}];

    (* Generate numerical eps grid using base_point numeric context *)
    AMFlow`AMFlowInfo["Numeric"] = Join[massRulesOnly, basePointRules];
    {epslist0, workPre, xOrder, extraXOrder, leading} = AMFlow`GenerateNumericalConfig[precGoal, epsOrder];
    epslist = epslist0 + (4 - d0) * 1/2;
    transWorkPre = Max[workPre + 40, 2 * precGoal + 80];
    transXOrder = Max[xOrder, 200];
    transExtraXOrder = Max[extraXOrder, 50];

    (* 0. Reduce requested jTargets onto independent endpoint IBP masters first (handles reducible subsector targets cleanly!) *)
    totalEpsPoleLoss = 0;
    If[skipRed,
      indepMasters = jTargets;
      targetRedAssoc = AssociationThread[jTargets, IdentityMatrix[Length[jTargets]]];
      report["reused_cached_target_reduction"] = False;
      ,
      Module[{redKeyPayload, redKeySha256, redKeyShort, redSavePath, sharedRedPath, candPaths, cachedRed = False, savedRed, redRulesRaw, redDir, redDoc},
        redKeyPayload = toStr[{
          "topo" -> kiraTopo,
          "props" -> amfProps,
          "cons" -> consRules,
          "kin" -> kinRules,
          "d0" -> d0,
          "masses" -> SortBy[massRulesOnly, toStr[First[#]] &],
          "target_pt" -> SortBy[pointRules, toStr[First[#]] &],
          "targets" -> orderedMasterTuples
        }];
        redKeySha256 = sha256HexStr[redKeyPayload];
        redKeyShort = StringTake[redKeySha256, 16];
        redSavePath = FileNameJoin[{outDir, "target_reduction_" <> redKeySha256 <> ".wl"}];
        sharedRedPath = If[StringLength[deCacheDir] > 0,
          FileNameJoin[{deCacheDir, "target_reduction_" <> redKeySha256 <> ".wl"}],
          ""
        ];
        candPaths = Select[
          {sharedRedPath, redSavePath, FileNameJoin[{outDir, "target_reduction_" <> redKeyShort <> ".wl"}]},
          StringQ[#] && StringLength[#] > 0 && FileExistsQ[#] &
        ];
        If[useCache,
          Do[
            savedRed = Quiet[Check[Get[cp], $Failed]];
            If[AssociationQ[savedRed] &&
               Lookup[savedRed, "red_key_payload", ""] === redKeyPayload &&
               Lookup[savedRed, "red_key_sha256", redKeySha256] === redKeySha256,
              indepMasters = savedRed["indepMasters"];
              targetRedAssoc = savedRed["targetRedAssoc"];
              cachedRed = True;
              Break[];
            ],
            {cp, candPaths}
          ];
        ];
        If[!cachedRed,
          AMFlow`AMFlowInfo["Numeric"] = Join[massRulesOnly, pointRules];
          AMFlow`AMFlowInfo["NThread"] = setupNThread;
          redDir = FileNameJoin[{outDir, "cache_target_red_" <> redKeyShort}];
          {indepMasters, redRulesRaw} = AMFlow`BlackBoxReduce[jTargets, jTargets, redDir];
          closeOpenSubkernels[];
          AMFlow`AMFlowInfo["NThread"] = nThread;
          targetRedAssoc = If[Length[indepMasters] == 0,
            Association[(# -> {}) & /@ jTargets],
            Association[(First[#] -> canonEps[Last[#]]) & /@ redRulesRaw]
          ];
          redDoc = <|
            "red_key_sha256" -> redKeySha256,
            "red_key_payload" -> redKeyPayload,
            "indepMasters" -> indepMasters,
            "targetRedAssoc" -> targetRedAssoc
          |>;
          putAtomicWL[redDoc, redSavePath];
          If[StringLength[sharedRedPath] > 0, putAtomicWL[redDoc, sharedRedPath]];
        ];
        report["reused_cached_target_reduction"] = cachedRed;
      ]
    ];
    If[Length[indepMasters] > 0,
      totalEpsPoleLoss += estimateEpsPoleLoss[Values[targetRedAssoc], Global`eta, 0]
    ];
    indepMasterTuples = (Round /@ (List @@ Drop[#, 1])) & /@ indepMasters;

    (* 1. Build or load SHA-256 keyed 1D DE matrices across maximal-sector groups for all legs FIRST *)
    sectorGroups = If[Length[indepMasterTuples] == 0,
      {},
      partitionMaximalSectorGroups[indepMasterTuples, jHead, amfFamSym]
    ];
    preparedLegs = {};

    Do[
      Module[{leg = legsReq[[li]], varName, varSym, fixedAssoc, fixedRules, xStart, xEnd, cSign,
              rawPoleSigns, explicitSigns = <||>, chanExprs, thrSq, deKeyPayload, deKeySha256, deKeyShort,
              deSavePath, sharedDePath, candDePaths, tDe0, tDeElapsed, cachedDe = False,
              masterde, deMatCanon, blocks = {}, saved, deDoc},
        varName = ToString[leg["var"]];
        varSym = mapUserSym[varName];
        fixedAssoc = Lookup[leg, "fixed", <||>];
        fixedRules = KeyValueMap[(mapUserSym[ToString[#1]] -> parseExactNum[#2]) &, fixedAssoc];
        xStart = parseExactNum[leg["start"]];
        xEnd = parseExactNum[leg["end"]];
        If[!FreeQ[Values[fixedRules], $Failed] || xStart === $Failed || xEnd === $Failed,
          failOut["Invalid non-exact fixed or endpoint value on leg " <> ToString[li]]
        ];
        cSign = Round[Lookup[leg, "contour_sign", 1]];

        rawPoleSigns = Lookup[leg, "pole_contour_signs", <||>];
        If[AssociationQ[rawPoleSigns],
          explicitSigns = Association[KeyValueMap[(parseExactNum[#1] -> Round[#2]) &, rawPoleSigns]]
        ];

        {chanExprs, thrSq} = buildChannelSpecsAndThresholds[varSym, fixedRules];

        deKeyPayload = toStr[{
          "topo" -> kiraTopo,
          "props" -> amfProps,
          "cons" -> consRules,
          "kin" -> kinRules,
          "d0" -> d0,
          "var" -> varName,
          "fixed" -> SortBy[fixedRules, toStr[First[#]] &],
          "masses" -> SortBy[massRulesOnly, toStr[First[#]] &],
          "masters" -> indepMasterTuples
        }];
        deKeySha256 = sha256HexStr[deKeyPayload];
        deKeyShort = StringTake[deKeySha256, 16];
        deSavePath = FileNameJoin[{outDir, "diffeq_leg_" <> ToString[li] <> "_" <> varName <> "_" <> deKeySha256 <> ".wl"}];
        sharedDePath = If[StringLength[deCacheDir] > 0,
          FileNameJoin[{deCacheDir, "diffeq_leg_" <> varName <> "_" <> deKeySha256 <> ".wl"}],
          ""
        ];

        AMFlow`AMFlowInfo["Numeric"] = Join[massRulesOnly, fixedRules];
        tDe0 = AbsoluteTime[];
        If[Length[sectorGroups] == 0,
          masterde = {};
          deMatCanon = {};
          cachedDe = True;
        ];
        candDePaths = Select[
          {sharedDePath, deSavePath, FileNameJoin[{outDir, "diffeq_leg_" <> ToString[li] <> "_" <> varName <> "_" <> deKeyShort <> ".wl"}]},
          StringQ[#] && StringLength[#] > 0 && FileExistsQ[#] &
        ];
        If[useCache && !cachedDe,
          Do[
            saved = Quiet[Check[Get[dp], $Failed]];
            If[AssociationQ[saved] &&
               Lookup[saved, "de_key_payload", ""] === deKeyPayload &&
               Lookup[saved, "de_key_sha256", deKeySha256] === deKeySha256 &&
               ListQ[Lookup[saved, "masterde", Null]] &&
               ListQ[Lookup[saved, "deMatCanon", Null]],
              masterde = saved["masterde"];
              deMatCanon = saved["deMatCanon"];
              cachedDe = True;
              If[!FileExistsQ[deSavePath], putAtomicWL[saved, deSavePath]];
              Break[];
            ],
            {dp, candDePaths}
          ];
        ];
        If[!cachedDe,
          AMFlow`AMFlowInfo["NThread"] = setupNThread;
          Do[
            Module[{grp = sectorGroups[[gi]], grpDir, gMasters, gVars, gDiffeq, gMat, prunedMasters, prunedMat},
              grpDir = FileNameJoin[{
                outDir,
                "cache_de_leg_" <> ToString[li] <> "_" <> varName <> "_" <> deKeyShort <>
                If[Length[sectorGroups] > 1, "_g" <> ToString[gi], ""]
              }];
              {gMasters, gVars, gDiffeq} = AMFlow`BlackBoxDiffeq[grp["j_targets"], {varSym}, grpDir];
              If[!ContainsAll[gMasters, grp["j_targets"]],
                failOut["Leg " <> ToString[li] <> " BlackBoxDiffeq missing requested sector targets"]
              ];
              gMat = canonEps[gDiffeq[[1]]];
              {prunedMasters, prunedMat} = pruneDecoupledDeBlock[gMasters, gMat, grp["j_targets"]];
              AppendTo[blocks, <|"masterde" -> prunedMasters, "deMatCanon" -> prunedMat|>];
            ],
            {gi, Length[sectorGroups]}
          ];
          closeOpenSubkernels[];
          AMFlow`AMFlowInfo["NThread"] = nThread;
          {masterde, deMatCanon} = combineBlockDiagonalDe[blocks];
          deDoc = <|
            "de_key_sha256" -> deKeySha256,
            "de_key_payload" -> deKeyPayload,
            "masterde" -> masterde,
            "var" -> varName,
            "deMatCanon" -> deMatCanon
          |>;
          putAtomicWL[deDoc, deSavePath];
          If[StringLength[sharedDePath] > 0, putAtomicWL[deDoc, sharedDePath]];
        ];
        tDeElapsed = N[AbsoluteTime[] - tDe0];
        If[Length[masterde] > 0,
          totalEpsPoleLoss += estimateEpsPoleLoss[deMatCanon, varSym, xStart]
        ];

        AppendTo[preparedLegs, <|
          "leg_index" -> li,
          "varName" -> varName,
          "varSym" -> varSym,
          "xStart" -> xStart,
          "xEnd" -> xEnd,
          "cSign" -> cSign,
          "chanExprs" -> chanExprs,
          "thrSq" -> thrSq,
          "explicitSigns" -> explicitSigns,
          "masterde" -> masterde,
          "deMatCanon" -> deMatCanon,
          "deKeySha256" -> deKeySha256,
          "cachedDe" -> cachedDe,
          "tDeElapsed" -> tDeElapsed
        |>];
      ],
      {li, Length[legsReq]}
    ];

    allNeededJ = DeleteDuplicates[Join[indepMasters, Flatten[(#["masterde"] &) /@ preparedLegs]]];

    (* 2. Inject base_values_wl_path OR solve/reuse cached base_point BlackBoxAMFlow *)
    tBc0 = AbsoluteTime[];
    autoPoolBc = TrueQ[Lookup[req, "auto_pool_base_values", False]];
    injectedBcOk = False;
    Module[{poolBarePath = Environment["HEP_AMF2_POOL_BARE_WL"],
            poolBareExpSha = ToLowerCase[If[StringQ[Environment["HEP_AMF2_POOL_BARE_SHA256"]], Environment["HEP_AMF2_POOL_BARE_SHA256"], ""]],
            poolBareByIdx = <||>, poolDoc, poolRawRules,
            neededTuples = ((Round /@ (List @@ Drop[#, 1])) &) /@ allNeededJ,
            baseCanonByIdx = <||>, baseScaleByTuple = <||>,
            basePow = -999, basePrec = 0, hasBaseValFile = (StringQ[baseValPath] && StringLength[StringTrim[baseValPath]] > 0)},
      If[StringQ[poolBarePath] && StringLength[StringTrim[poolBarePath]] > 0 && FileExistsQ[poolBarePath],
        If[StringLength[poolBareExpSha] != 64 || ToLowerCase[FileHash[poolBarePath, "SHA256", "HexString"]] =!= poolBareExpSha,
          failOut["Pool bare boundary SHA256 mismatch"]
        ];
        poolDoc = Block[{$Context = "Global`", $ContextPath = {"System`", "Global`"}}, Quiet[Check[Get[poolBarePath], $Failed]]];
        If[!AssociationQ[poolDoc] || Round[Lookup[poolDoc, "d0", -1]] =!= d0 || Round[Lookup[poolDoc, "loop_order", -1]] =!= loopOrder,
          failOut["Invalid pool bare boundary metadata"]
        ];
        poolRawRules = Lookup[poolDoc, "bare_rules", <||>];
        If[AssociationQ[poolRawRules],
          KeyValueMap[
            Function[{kTup, vRec},
              If[VectorQ[kTup, IntegerQ] && AssociationQ[vRec],
                Module[{eRhs = canonEps[Lookup[vRec, "expr", $Failed]]},
                  If[FreeQ[eRhs, Indeterminate | _DirectedInfinity | ComplexInfinity | $Failed] && FreeQ[eRhs, _?MachineNumberQ],
                    poolBareByIdx[Round /@ kTup] = <|
                      "prec" -> Round[Lookup[vRec, "prec", 0]],
                      "max_pow" -> Round[Lookup[vRec, "max_pow", -999]],
                      "expr" -> eRhs
                    |>
                  ]
                ]
              ]
            ],
            poolRawRules
          ]
        ];
      ];
      If[hasBaseValFile,
        Module[{basePack, baseRulesRaw},
          verifyBoundaryHash[];
          basePack = Block[{$Context = "Global`", $ContextPath = {"System`", "Global`"}}, Quiet[Check[Get[baseValPath], $Failed]]];
          If[!AssociationQ[basePack], failOut["Invalid Association in base_values_wl_path: " <> baseValPath]];
          If[Round[Lookup[basePack, "d0", -1]] =!= d0,
            failOut["base_values_wl_path d0 mismatch"]
          ];
          If[Round[Lookup[basePack, "loop_order", -1]] =!= loopOrder,
            failOut["base_values_wl_path loop_order mismatch"]
          ];
          If[Lookup[basePack, "measure", "canonical_bare"] =!= "canonical_bare",
            failOut["base_values_wl_path measure must be canonical_bare"]
          ];
          basePow = Round[Lookup[basePack, "max_laurent_pow", -999]];
          basePrec = Round[Lookup[basePack, "precision_goal", 0]];
          If[!autoPoolBc && basePow < maxLaurentPow + totalEpsPoleLoss,
            failOut[
              "base_values_wl_path max_laurent_pow=" <> ToString[basePow] <>
              " < required " <> ToString[maxLaurentPow + totalEpsPoleLoss]
            ]
          ];
          If[!autoPoolBc && basePrec < precGoal,
            failOut[
              "base_values_wl_path precision_goal=" <> ToString[basePrec] <>
              " < required " <> ToString[precGoal]
            ]
          ];
          baseRulesRaw = Lookup[basePack, "canonical_rules", {}];
          Do[
            If[MatchQ[item, _Rule | _RuleDelayed],
              Module[{lhs = First[item], rhs = canonEps[Last[item]], idx = Null},
                If[MatchQ[lhs, h_Symbol[_String, _List] /; SymbolName[Unevaluated[h]] === "CanonInt"],
                  If[First[lhs] =!= famId || !VectorQ[Last[lhs], IntegerQ], failOut["Invalid Point-1 CanonInt family or indices"]];
                  idx = Last[lhs]
                ];
                If[!FreeQ[rhs, Indeterminate | _DirectedInfinity | ComplexInfinity | $Failed] || !FreeQ[rhs, _?MachineNumberQ],
                  failOut["Non-finite or MachinePrecision coefficient in base_values_wl_path"]
                ];
                If[ListQ[idx], baseCanonByIdx[idx] = rhs];
              ]
            ],
            {item, baseRulesRaw}
          ];
          If[!autoPoolBc && !AllTrue[orderedMasterTuples, KeyExistsQ[baseCanonByIdx, #] &],
            failOut["Point-1 boundary lacks requested masters"]
          ];
        ]
      ];
      If[hasBaseValFile || Length[poolBareByIdx] > 0,
        Module[{reqPow = maxLaurentPow + totalEpsPoleLoss, baseOk, canCoverTuple, poolUsedCnt = 0},
          baseOk = (!hasBaseValFile) || (basePow >= reqPow && basePrec >= precGoal);
          canCoverTuple[t_List] := (
            (hasBaseValFile && basePow >= reqPow && basePrec >= precGoal && KeyExistsQ[baseCanonByIdx, t]) ||
            (KeyExistsQ[poolBareByIdx, t] && poolBareByIdx[t]["max_pow"] >= reqPow && poolBareByIdx[t]["prec"] >= precGoal)
          );
          If[baseOk && AllTrue[neededTuples, canCoverTuple],
            Do[
              baseScaleByTuple[fullActiveTuples[[mi]]] = fullScalingExprs[[mi]] /. Join[massRulesOnly, basePointRules],
              {mi, Length[fullScalingExprs]}
            ];
            Do[
              baseScaleByTuple[orderedMasterTuples[[mi]]] = rawScalingExprs[[mi]] /. Join[massRulesOnly, basePointRules],
              {mi, Length[orderedMasterTuples]}
            ];
            If[!AllTrue[Values[baseScaleByTuple], (NumericQ[#] && !TrueQ[PossibleZeroQ[#]] && # =!= 0) &],
              failOut["Zero or non-numeric scaling factor at base_point"]
            ];
            currentMap = <||>;
            Do[
              Module[{mTuple = Round /@ (List @@ Drop[jm, 1]), useBase, rawCanon, cExpr, bScale},
                useBase = (hasBaseValFile && basePow >= reqPow && basePrec >= precGoal && KeyExistsQ[baseCanonByIdx, mTuple]);
                If[useBase,
                  rawCanon = Normal[baseCanonByIdx[mTuple]];
                  bScale = SetPrecision[Lookup[baseScaleByTuple, Key[mTuple], 1], transWorkPre],
                  rawCanon = Normal[poolBareByIdx[mTuple]["expr"]];
                  bScale = 1;
                  poolUsedCnt++
                ];
                cExpr = If[TrueQ[rawCanon === 0], 0, SetPrecision[rawCanon, transWorkPre]];
                currentMap[jm] = Table[
                  Module[{ep0 = epslist0[[k]], prefVal, valAtEp},
                    prefVal = N[((-I) / Pi^((d0 - 2 * ep0)/2))^loopOrder, transWorkPre];
                    valAtEp = (cExpr /. Global`eps -> ep0) * prefVal * bScale;
                    If[TrueQ[valAtEp === 0], 0, N[valAtEp, transWorkPre]]
                  ],
                  {k, Length[epslist]}
                ];
              ],
              {jm, allNeededJ}
            ];
            injectedBcOk = True;
            report["used_injected_base_values"] = True;
            report["pool_bare_de_masters_injected"] = poolUsedCnt;
            report["boundary_inject_milliseconds"] = N[(AbsoluteTime[] - tBc0) * 1000];
            ,
            If[hasBaseValFile && !autoPoolBc,
              failOut["base_values_wl_path missing required DE master(s): " <> toStr[Select[neededTuples, !canCoverTuple[#] &]]]
            ];
            If[hasBaseValFile && autoPoolBc,
              report["auto_pool_base_values_fallback_reason"] = "insufficient_pole_depth_or_extra_de_masters"
            ];
          ]
        ]
      ]
    ];
    If[!injectedBcOk,
      Module[{bcKeyPayload, bcKeySha256, bcKeyHash, bcSavePath, sharedBcPath, candBcPaths, savedBc = $Failed, bcSolRules, loadedBc = False, bcDoc},
        AMFlow`AMFlowInfo["Numeric"] = Join[massRulesOnly, basePointRules];
        bcKeyPayload = toStr[{
          "topo" -> kiraTopo,
          "props" -> amfProps,
          "cons" -> consRules,
          "kin" -> kinRules,
          "d0" -> d0,
          "masses" -> SortBy[massRulesOnly, toStr[First[#]] &],
          "base" -> SortBy[basePointRules, toStr[First[#]] &],
          "needed" -> allNeededJ,
          "epslist" -> epslist,
          "wp" -> transWorkPre,
          "xo" -> transXOrder,
          "exo" -> transExtraXOrder
        }];
        bcKeySha256 = sha256HexStr[bcKeyPayload];
        bcKeyHash = StringTake[bcKeySha256, 16];
        bcSavePath = FileNameJoin[{outDir, "cache_bc", "base_point_bc_" <> bcKeySha256 <> ".wl"}];
        sharedBcPath = If[StringLength[deCacheDir] > 0,
          FileNameJoin[{deCacheDir, "base_point_bc_" <> bcKeySha256 <> ".wl"}],
          ""
        ];
        candBcPaths = Select[
          {sharedBcPath, bcSavePath, FileNameJoin[{outDir, "cache_bc", "base_point_bc_" <> bcKeyHash <> ".wl"}]},
          StringQ[#] && StringLength[#] > 0 && FileExistsQ[#] &
        ];
        If[useCache,
          Do[
            savedBc = Quiet[Check[Get[bp], $Failed]];
            If[AssociationQ[savedBc] &&
               Lookup[savedBc, "bc_key_payload", ""] === bcKeyPayload &&
               Lookup[savedBc, "bc_key_sha256", bcKeySha256] === bcKeySha256,
              currentMap = savedBc["currentMap"];
              loadedBc = True;
              Break[];
            ],
            {bp, candBcPaths}
          ];
        ];
        If[!loadedBc,
          AMFlow`AMFlowInfo["NThread"] = setupNThread;
          bcSolRules = Block[
            {AMFlow`Private`$WorkingPre = transWorkPre,
             AMFlow`Private`$XOrder = transXOrder,
             AMFlow`Private`$ExtraXOrder = transExtraXOrder},
            AMFlow`BlackBoxAMFlow[allNeededJ, epslist, FileNameJoin[{outDir, "cache_bc"}]]
          ];
          closeOpenSubkernels[];
          AMFlow`AMFlowInfo["NThread"] = nThread;
          currentMap = If[AssociationQ[bcSolRules],
            bcSolRules,
            Association[Cases[Flatten[{bcSolRules}], (Rule | RuleDelayed)[k_, v_] :> (k -> v)]]
          ];
          bcDoc = <|"bc_key_sha256" -> bcKeySha256, "bc_key_payload" -> bcKeyPayload, "currentMap" -> currentMap|>;
          putAtomicWL[bcDoc, bcSavePath];
          If[StringLength[sharedBcPath] > 0, putAtomicWL[bcDoc, sharedBcPath]];
        ];
        report["reused_cached_base_bc"] = loadedBc;
      ]
    ];
    tBcElapsed = N[AbsoluteTime[] - tBc0];

    bcValid = (
      AssociationQ[currentMap] &&
      ContainsAll[Keys[currentMap], allNeededJ] &&
      AllTrue[allNeededJ, (ListQ[currentMap[#]] && Length[currentMap[#]] == Length[epslist] &&
        FreeQ[currentMap[#], Indeterminate | _DirectedInfinity | ComplexInfinity | $Failed]) &]
    );
    addCheck["base_point_boundary_solved", bcValid];
    If[!bcValid, failOut["Base-point boundary map failed target coverage/finiteness check"]];

    runParallelTransport[
      deMatCanon_,
      varSym_,
      bcPerEps_List,
      xStart_,
      xEnd_,
      contourSign_,
      chanExprs_List,
      thrSq_List,
      explicitSigns_Association,
      tagPrefix_String
    ] := Module[
      {nE = Length[epslist], resList, tTr0, tTr1, deEta = (deMatCanon /. varSym -> DESolver`eta)},
      Quiet[CloseKernels[]];
      LaunchKernels[Min[nThread, nE]];
      DistributeDefinitions[
        strictDePath, deEta, epslist, bcPerEps, xStart, xEnd, contourSign,
        varSym, chanExprs, thrSq, explicitSigns, i0PrescSign,
        transWorkPre, transXOrder, transExtraXOrder, precGoal, tagPrefix,
        inferPolePlusI0Sign, segPointDist, buildContourSegments
      ];
      ParallelEvaluate[
        $AllowInternet = False;
        Get[strictDePath];
        DESolver`SetDefaultOptions[];
        DESolver`SetGlobalOptions[
          "WorkingPre" -> transWorkPre,
          "ChopPre" -> Max[50, precGoal],
          "Solver" -> "CPP",
          "SilentMode" -> True
        ];
        DESolver`SetExpansionOptions["XOrder" -> transXOrder, "ExtraXOrder" -> transExtraXOrder];
      ];
      tTr0 = AbsoluteTime[];
      resList = ParallelTable[
        Catch[
          Module[{deNum, poles, segs, sysTag = tagPrefix <> "_" <> ToString[k], outVec, segCount},
            deNum = deEta /. Global`eps -> epslist[[k]];
            poles = DESolver`GetPolesExact[deNum];
            segs = buildContourSegments[poles, xStart, xEnd, contourSign, varSym, chanExprs, thrSq, explicitSigns, i0PrescSign];
            segCount = Total[Max[0, Length[#] - 1] & /@ segs];
            DESolver`LoadSystem[sysTag, deNum, bcPerEps[[k]], xStart];
            Do[DESolver`RegularRun[sysTag, seg], {seg, segs}];
            outVec = DESolver`BC[sysTag];
            DESolver`ClearSystem[sysTag];
            <|"k" -> k, "vec" -> outVec, "n_poles" -> Length[poles], "n_steps" -> segCount, "n_segments" -> Length[segs]|>
          ],
          "AMF2ContourAbort"
        ],
        {k, nE},
        Method -> "FinestGrained"
      ];
      tTr1 = N[AbsoluteTime[] - tTr0];
      Quiet[CloseKernels[]];
      Do[
        If[AssociationQ[rItem] && KeyExistsQ[rItem, "contour_error"],
          failOut[ToString[rItem["contour_error"]]]
        ],
        {rItem, resList}
      ];
      <|"elapsed_seconds" -> tTr1, "results" -> resList|>
    ];

    report["legs"] = {};
    lastDeMat = Null;
    lastVarSym = Null;
    lastVarName = "";
    lastMasterOrder = Null;
    lastEndVal = Null;
    lastChanExprs = {};
    lastThrSq = {0};

    Do[
      Module[{pleg = preparedLegs[[li]], liIdx, varName, varSym, xStart, xEnd, cSign,
              chanExprs, thrSq, explicitSigns, masterde, deMatCanon, cachedDe, tDeElapsed,
              bcPerEps, trOut, nextVecs},
        liIdx = pleg["leg_index"];
        varName = pleg["varName"];
        varSym = pleg["varSym"];
        xStart = pleg["xStart"];
        xEnd = pleg["xEnd"];
        cSign = pleg["cSign"];
        chanExprs = pleg["chanExprs"];
        thrSq = pleg["thrSq"];
        explicitSigns = pleg["explicitSigns"];
        masterde = pleg["masterde"];
        deMatCanon = pleg["deMatCanon"];
        cachedDe = pleg["cachedDe"];
        tDeElapsed = pleg["tDeElapsed"];

        If[Length[masterde] == 0,
          report["legs"] = Append[report["legs"], <|
            "leg_index" -> liIdx,
            "var" -> varName,
            "start" -> toStr[xStart],
            "end" -> toStr[xEnd],
            "de_key_sha256" -> pleg["deKeySha256"],
            "reused_cached_de" -> cachedDe,
            "de_master_count" -> 0,
            "de_build_seconds" -> tDeElapsed,
            "cpp_transport_seconds" -> 0.0,
            "max_taylor_steps_per_eps" -> 0
          |>];
          Continue[];
        ];
        If[!ContainsAll[masterde, indepMasters] || !ContainsAll[Keys[currentMap], masterde],
          failOut["Leg " <> ToString[liIdx] <> " DE basis mismatch against boundary map"]
        ];
        bcPerEps = Table[Table[currentMap[m][[k]], {m, masterde}], {k, Length[epslist]}];
        trOut = runParallelTransport[
          deMatCanon, varSym, bcPerEps, xStart, xEnd, cSign,
          chanExprs, thrSq, explicitSigns, "leg" <> ToString[liIdx]
        ];
        nextVecs = (#["vec"] &) /@ trOut["results"];
        If[!AllTrue[nextVecs, (ListQ[#] && Length[#] == Length[masterde] && FreeQ[#, Indeterminate | _DirectedInfinity | ComplexInfinity | $Failed]) &],
          failOut["Non-finite C++ DESolver output on leg " <> ToString[liIdx]]
        ];
        Do[
          currentMap[masterde[[mPos]]] = Table[nextVecs[[k]][[mPos]], {k, Length[epslist]}],
          {mPos, Length[masterde]}
        ];

        report["legs"] = Append[report["legs"], <|
          "leg_index" -> liIdx,
          "var" -> varName,
          "start" -> toStr[xStart],
          "end" -> toStr[xEnd],
          "de_key_sha256" -> pleg["deKeySha256"],
          "reused_cached_de" -> cachedDe,
          "de_master_count" -> Length[masterde],
          "de_build_seconds" -> tDeElapsed,
          "cpp_transport_seconds" -> trOut["elapsed_seconds"],
          "max_taylor_steps_per_eps" -> Max[(#["n_steps"] &) /@ trOut["results"]]
        |>];
        lastDeMat = deMatCanon;
        lastVarSym = varSym;
        lastVarName = varName;
        lastMasterOrder = masterde;
        lastEndVal = xEnd;
        lastChanExprs = chanExprs;
        lastThrSq = thrSq;
      ],
      {li, Length[preparedLegs]}
    ];

    extraProbe = Lookup[req, "marginal_probe", Null];
    If[AssociationQ[extraProbe] && lastDeMat =!= Null,
      Module[{xNext = parseExactNum[extraProbe["end"]], cSign2 = Round[Lookup[extraProbe, "contour_sign", 1]], bcAtPhys, trExtra},
        If[xNext === $Failed, failOut["Invalid marginal_probe end coordinate"]];
        bcAtPhys = Table[Table[currentMap[m][[k]], {m, lastMasterOrder}], {k, Length[epslist]}];
        trExtra = runParallelTransport[
          lastDeMat, lastVarSym, bcAtPhys, lastEndVal, xNext, cSign2,
          lastChanExprs, lastThrSq, <||>, "marginal"
        ];
        report["marginal_point_transport"] = <|
          "var" -> lastVarName,
          "start" -> toStr[lastEndVal],
          "end" -> toStr[xNext],
          "cpp_transport_seconds" -> trExtra["elapsed_seconds"],
          "max_taylor_steps_per_eps" -> Max[(#["n_steps"] &) /@ trExtra["results"]]
        |>;
      ]
    ];

    tFit0 = AbsoluteTime[];
    allFinite = True;
    Do[
      Module[{jk = jTargets[[mi]], coeffVec, vals, fitted, rawV, canonV},
        If[!KeyExistsQ[targetRedAssoc, jk],
          failOut["Missing endpoint target reduction rule for " <> toStr[jk]]
        ];
        coeffVec = targetRedAssoc[jk];
        vals = If[Length[indepMasters] == 0 || coeffVec === {} || AllTrue[coeffVec, TrueQ[PossibleZeroQ[#]] &],
          ConstantArray[0, Length[epslist]],
          Table[
            Module[{cAtEp = N[coeffVec /. Global`eps -> epslist[[k]], transWorkPre],
                    mAtEp = Table[currentMap[im][[k]], {im, indepMasters}],
                    dotVal},
              dotVal = cAtEp . mAtEp;
              If[TrueQ[dotVal === 0], 0, N[dotVal, transWorkPre]]
            ],
            {k, Length[epslist]}
          ]
        ];
        fitted = Block[{AMFlow`Private`$WorkingPre = transWorkPre, AMFlow`Private`$ChopPre = Max[50, precGoal]},
          AMFlow`FitEps[epslist0, vals, leading]
        ];
        rawV = canonEps[N[Normal[Series[fitted, {AMFlow`Private`$Eps, 0, maxLaurentPow}]], precGoal]];
        If[!FreeQ[rawV, jHead | Indeterminate | _DirectedInfinity | ComplexInfinity | $Failed],
          allFinite = False;
          failOut["Non-finite FitEps series in small_int_transport at master #" <> ToString[mi]]
        ];
        canonV = Expand[Normal[Series[SetPrecision[rawV, wpConv] * invPrefSeries / scalingList[[mi]], {Global`eps, 0, maxLaurentPow}]]];
        If[!validatePostScalingSeries[canonV, loopOrder, maxLaurentPow],
          allFinite = False;
          failOut["Non-finite or unresolved post-scaling series in small_int_transport at master #" <> ToString[mi]]
        ];
        AppendTo[canonVecOut, canonV];
        AppendTo[amfRawRulesOut, CanonInt[famId, orderedMasterTuples[[mi]]] -> rawV];
      ],
      {mi, Length[orderedMasterTuples]}
    ];
    report["base_point_solve_seconds"] = tBcElapsed;
    report["fit_eps_seconds"] = N[AbsoluteTime[] - tFit0];
    addCheck["all_targets_solved_finite", allFinite && Length[canonVecOut] == Length[orderedMasterTuples]];
  ];

  canonicalRulesOut = Table[
    CanonInt[famId, orderedMasterTuples[[mi]]] -> canonVecOut[[mi]],
    {mi, Length[orderedMasterTuples]}
  ];

  Put[<|
    "schema_version" -> "hep_agent.ws2_mi_values.v1",
    "family_id" -> famId,
    "kira_topology" -> kiraTopo,
    "numeric_identity" -> numIdentity,
    "measure" -> "canonical_bare",
    "d0" -> d0,
    "loop_order" -> loopOrder,
    "precision_goal" -> precGoal,
    "eps_order" -> epsOrder,
    "max_laurent_pow" -> maxLaurentPow,
    "ordered_masters" -> orderedMasterTuples,
    "canonical_rules" -> canonicalRulesOut,
    "amflow_raw_rules" -> amfRawRulesOut
  |>, valuesPath];
  addCheck["values_wl_exported", FileExistsQ[valuesPath] && FileByteCount[valuesPath] > 0];

  verifySummary = runBlindVerification[canonVecOut];
  If[TrueQ[verifySummary["compared"]],
    addCheck["blind_ref_valid", TrueQ[Lookup[verifySummary, "valid", False]]];
    addCheck["blind_ref_all_found", verifySummary["missing_in_reference"] === {}];
    addCheck["blind_ref_min_digits_ge_45", TrueQ[verifySummary["min_digits_overall"] >= 45.0]];
  ];

  report["request_digest"] = Lookup[req, "request_digest", ""];
  report["request_sha256"] = report["request_digest"];
  report["values_wl_sha256"] = ToLowerCase[FileHash[valuesPath, "SHA256", "HexString"]];
  report["outputs_sha256"] = <|valuesPath -> report["values_wl_sha256"]|>;
  If[StringQ[refBcPath] && refBcPath =!= "", verifySummary["reference_bc_sha256"] = refBcSha];
  report["mode"] = mode;
  report["family_id"] = famId;
  report["d0"] = d0;
  report["master_count"] = Length[orderedMasterTuples];
  report["precision_goal"] = precGoal;
  report["eps_order"] = epsOrder;
  report["max_laurent_pow"] = maxLaurentPow;
  report["numeric_identity"] = numIdentity;
  report["values_wl_path"] = valuesPath;
  report["blind_verification"] = verifySummary;
  report["elapsed_seconds"] = N[AbsoluteTime[] - wsStart];
  report["passed"] = AllTrue[report["checks"], TrueQ[#["passed"]] &];
  writeRawJSON[reportPath, report];
  closeOpenSubkernels[];
  Exit[If[TrueQ[report["passed"]], 0, 2]];
  ,
  failOut["AMFlow 2.0 execution aborted unexpectedly."]
];
