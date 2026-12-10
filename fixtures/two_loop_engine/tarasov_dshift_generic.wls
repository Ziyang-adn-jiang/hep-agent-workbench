(* Process-agnostic, arbitrary-loop Tarasov/Lee Exact Dimensional Recurrence Engine.
   Supports:
     - mode == "k_shift_only": builds exact lowering matrices L(d0Target - 2*eps) at >=360-digit
       working precision from Kira rules + U(j^+) raising terms, performs block-lower-triangular
       SeriesData inversion, verifies A . X == I (< 10^-200) across all pole/finite orders,
       extracts exact pole depths k_shift (including card-master projection poles at baseD0 and
       targetD0s), auto-escalates matrix_series_depth when multi-step pole cancellation reduces
       SeriesData cutoffs, and writes content-addressed matrices_cache_wl_path strictly AFTER
       all checks pass.
     - mode == "apply": validates base_values_wl_path provenance, precision, and SeriesData order,
       loads fingerprint-verified (or freshly inverted) shift & projection matrices, enforces strict
       pre-Normal SeriesData cutoff gates on every shifted and projected master, and optionally runs
       unchopped post-hoc blind verification on projCardTuples against reference files. *)

$AllowInternet = False;
$HistoryLength = 0;
tsStart = AbsoluteTime[];

readRawJSON[path_String] := Module[{res, txt},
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

writeRawJSON[path_String, data_] := Module[{dir = DirectoryName[path], tmp},
  If[StringQ[dir] && StringLength[dir] > 0 && !DirectoryQ[dir],
    CreateDirectory[dir, CreateIntermediateDirectories -> True]
  ];
  tmp = path <> ".tmp." <> ToString[$ProcessID];
  Export[tmp, data, "RawJSON"];
  RenameFile[tmp, path, OverwriteTarget -> True]
];

toStr[x_] := ToString[x, InputForm, PageWidth -> Infinity];

reqPath = Environment["HEP_DSHIFT_REQUEST"];
outDir = Environment["HEP_DSHIFT_OUT"];
envReportPath = Environment["HEP_DSHIFT_REPORT_PATH"];
If[(!StringQ[reqPath] || StringLength[reqPath] == 0) && Length[$ScriptCommandLine] >= 2,
  reqPath = $ScriptCommandLine[[2]]
];
If[(!StringQ[outDir] || StringLength[outDir] == 0) && StringQ[reqPath],
  outDir = DirectoryName[ExpandFileName[reqPath]]
];
If[!DirectoryQ[outDir], CreateDirectory[outDir, CreateIntermediateDirectories -> True]];

defaultReportPath = FileNameJoin[{outDir, "tarasov_dshift_report.json"}];
reportPath = If[StringQ[envReportPath] && StringLength[envReportPath] > 0, envReportPath, defaultReportPath];

writeAllReports[data_] := (
  writeRawJSON[reportPath, data];
  If[reportPath =!= defaultReportPath,
    writeRawJSON[defaultReportPath, data]
  ];
);

report = <|
  "schema_version" -> "hep_agent.ws2_tarasov_dshift.v1",
  "passed" -> False,
  "checks" -> {}
|>;
addCheck[name_String, ok_] := (
  report["checks"] = Append[report["checks"], <|"name" -> name, "passed" -> TrueQ[ok]|>]
);
failOut[msg_String] := (
  report["passed"] = False;
  report["error"] = msg;
  report["elapsed_seconds"] = N[AbsoluteTime[] - tsStart];
  writeAllReports[report];
  Print["DSHIFT_ERROR: ", msg];
  Exit[2]
);

If[!StringQ[reqPath] || !FileExistsQ[reqPath], failOut["Missing request JSON: " <> ToString[reqPath]]];
req = readRawJSON[reqPath];
If[!AssociationQ[req], failOut["Invalid JSON request"]];

report["request_sha256"] = Lookup[req, "request_sha256", ""];

mode = Lookup[req, "mode", "k_shift_only"];
If[!MemberQ[{"k_shift_only", "apply"}, mode],
  failOut["Unsupported mode: " <> ToString[mode]]
];
famId = ToString[Lookup[req, "family_id", "family"]];
famBaseId = First[StringSplit[famId, "_"]];
kiraTopo = ToString[Lookup[req, "kira_topology", famId]];
loopOrder = Round[Lookup[req, "loop_order", 2]];
If[!IntegerQ[loopOrder] || loopOrder < 1, failOut["Invalid loop_order in request"]];
baseD0 = Round[Lookup[req, "base_d0", 4]];
If[!IntegerQ[baseD0] || baseD0 < 2, failOut["Invalid base_d0 in request"]];

rawTargetD0s = Lookup[req, "target_d0s", Missing[]];
If[!ListQ[rawTargetD0s] || Length[rawTargetD0s] == 0,
  failOut["target_d0s must be a non-empty list"]
];
targetD0s = DeleteDuplicates[Sort[Round /@ rawTargetD0s]];
If[!AllTrue[targetD0s, IntegerQ[#] && # > baseD0 && EvenQ[# - baseD0] &],
  failOut["Invalid target_d0s relative to base_d0=" <> ToString[baseD0] <> ": " <> toStr[rawTargetD0s]]
];

orderedMasterTuples = (Round /@ #) & /@ Lookup[req, "ordered_masters", {}];
nMI = Length[orderedMasterTuples];
If[nMI == 0, failOut["Empty ordered_masters in request"]];
projCardTuples = (Round /@ #) & /@ Lookup[req, "projected_card_masters", {}];
effExportTuples = If[Length[projCardTuples] > 0, projCardTuples, orderedMasterTuples];
extraCardTuples = Complement[effExportTuples, orderedMasterTuples];

wp = Max[360, Round[Lookup[req, "working_precision", 360]]];
targetMaxPow = Round[Lookup[req, "target_max_laurent_pow", 2]];
nStepsMax = Max[1, Quotient[Max[targetD0s] - baseD0, 2]];
reqSeriesDepthRaw = Lookup[req, "matrix_series_depth", Missing[]];
reqSeriesDepthFloor = If[MissingQ[reqSeriesDepthRaw] || reqSeriesDepthRaw === Null,
  0,
  Round[reqSeriesDepthRaw]
];
If[reqSeriesDepthFloor < 0, failOut["Invalid negative matrix_series_depth"]];
seriesDepth = Max[24, reqSeriesDepthFloor, targetMaxPow + 2 * loopOrder + 8 * nStepsMax + 8];

kiraRulesPath = ToString[Lookup[req, "kira_rules_path", ""]];
uTermsPath = ToString[Lookup[req, "tarasov_u_terms_path", ""]];
matCachePath = ToString[Lookup[req, "matrices_cache_wl_path", FileNameJoin[{outDir, "tarasov_matrices.wl"}]]];

selfWlsPath = If[StringQ[$InputFileName] && StringLength[$InputFileName] > 0, ExpandFileName[$InputFileName], ""];
fileSha256[p_String] := If[StringLength[p] > 0 && FileExistsQ[p],
  Module[{h = Quiet[Check[ToLowerCase[FileHash[p, "SHA256", "HexString"]], ""]]},
    If[StringQ[h] && StringLength[h] == 64, h, ""]
  ],
  ""
];

verifyInputFileHash[path_String, expSha_, label_String] := Module[{actual},
  If[!StringQ[expSha] || StringTrim[expSha] === "", Return[Null]];
  If[StringStartsQ[expSha, "MISSING"],
    If[FileExistsQ[path], failOut["Unexpected " <> label <> " appeared after MISSING digest: " <> path]];
    Return[Null]
  ];
  actual = fileSha256[path];
  If[!StringMatchQ[StringTrim[expSha], RegularExpression["[0-9a-fA-F]{64}"]] ||
     !FileExistsQ[path] || actual =!= ToLowerCase[StringTrim[expSha]],
    failOut[label <> " SHA256 mismatch for " <> path <> ": expected " <> expSha <> ", got " <> actual]
  ]
];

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

(* Private-context exact rational/Gaussian-rational parser immune to System`E/D/N/C/O shadowing *)
parseExact[val_] := Module[{raw, cleaned, remSyms, normStr},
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
        Block[{$Context = "TarasovVal`", $ContextPath = {}},
          ToExpression[normStr, InputForm]
        ],
        $Failed
      ]];
      If[raw === $Failed || raw === Null, Return[$Failed]];
      cleaned = raw /. {
        Symbol["TarasovVal`I"] :> Complex[0, 1],
        Symbol["TarasovVal`imunit"] :> Complex[0, 1],
        Symbol["TarasovVal`Sqrt"] :> System`Sqrt,
        Symbol["TarasovVal`Complex"] :> System`Complex,
        Symbol["TarasovVal`Rational"] :> System`Rational,
        Symbol["TarasovVal`Plus"] :> System`Plus,
        Symbol["TarasovVal`Times"] :> System`Times,
        Symbol["TarasovVal`Power"] :> System`Power,
        Symbol["TarasovVal`Pi"] :> System`Pi
      };
      remSyms = Cases[cleaned, s_Symbol /; Context[Unevaluated[s]] =!= "System`", {0, Infinity}, Heads -> True];
      If[remSyms =!= {} || !NumericQ[cleaned], Return[$Failed]];
      cleaned /. x_Real :> Rationalize[x, 0],
    True,
      $Failed
  ]
];

alreadySquaredKeyQ[k_String] := Module[{spAndScale, propMasses},
  If[StringEndsQ[k, {"_sq", "_squared", "^2"}], Return[True]];
  If[!StringContainsQ[k, RegularExpression["[A-Za-z]2$"]], Return[False]];
  If[KeyExistsQ[req, "pre_squared_masses"], Return[MemberQ[req["pre_squared_masses"], k]]];
  If[KeyExistsQ[allParamAssoc, StringDrop[k, -1]], Return[False]];
  propMasses = Lookup[#, "mass", "0"] & /@ Lookup[req, "propagators", {}];
  If[k === "m2" && (KeyExistsQ[massAssocRaw, "m1"] ||
      AnyTrue[propMasses, StringContainsQ[ToString[#], RegularExpression["\\bm1\\b"]] &]), Return[False]];
  spAndScale = Join[Values[Lookup[req, "scalar_product_rules", <||>]], Lookup[req, "scaling", {}]];
  !AnyTrue[spAndScale, StringContainsQ[ToString[#], RegularExpression["(?<![A-Za-z0-9_$])" <>
      StringReplace[k, "$" -> "\\$"] <> "\\s*\\^\\s*2\\b"]] &]
];

kinAssocRaw = Lookup[req, "kinematic_point", <||>];
massAssocRaw = Lookup[req, "mass_values", <||>];
If[!AssociationQ[kinAssocRaw], kinAssocRaw = <||>];
If[!AssociationQ[massAssocRaw], massAssocRaw = <||>];

canonParamAssoc[assoc_Association] := Module[{keys = Sort[ToString /@ Keys[assoc]], out = <||>, pv},
  Do[
    pv = parseExact[assoc[k]];
    If[pv === $Failed, failOut["Invalid non-exact parameter value for '" <> k <> "': " <> toStr[assoc[k]]]];
    out[k] = toStr[pv],
    {k, keys}
  ];
  out
];

canonKinAssoc = canonParamAssoc[kinAssocRaw];
canonMassAssoc = canonParamAssoc[massAssocRaw];
allParamAssoc = Join[kinAssocRaw, massAssocRaw];

parameterName[k_String] := If[StringContainsQ[k, "_"] || StringStartsQ[k, "wsKira$"],
  "wsKira$" <> StringRiffle[ToString /@ ToCharacterCode[k], "$"], k];
parameterEscapes[keys_List] := AssociationMap[parameterName, Select[keys, parameterName[#] =!= # &]];
readParameterFile[path_String, escapes_Association] := If[Length[escapes] == 0, Get[path],
  ToExpression[StringReplace[Import[path, "Text"],
    tok : RegularExpression["\"(?:\\\\.|[^\"\\\\])*\"|[A-Za-z$][A-Za-z0-9_$]*"] :> Lookup[escapes, tok, tok]], InputForm]
];
massAliases = Lookup[req, "mass_squared_aliases", <||>];
tarasovEscapes = parameterEscapes[Join[Keys[allParamAssoc], Values[massAliases]]];
massSqExactRules = {};
Do[
  Module[{mKey = ToString[k], mVal = parseExact[allParamAssoc[k]], alias},
    If[mVal === $Failed, failOut["Invalid parameter value for " <> mKey]];
    AppendTo[massSqExactRules, Symbol["TarasovSym`" <> parameterName[mKey]] -> mVal];
    If[!alreadySquaredKeyQ[mKey],
      alias = Lookup[massAliases, mKey, If[KeyExistsQ[allParamAssoc, mKey <> "2"], mKey <> "_sq", mKey <> "2"]];
      If[!KeyExistsQ[allParamAssoc, alias],
        AppendTo[massSqExactRules, Symbol["TarasovSym`" <> parameterName[alias]] -> mVal^2]];
      If[!KeyExistsQ[allParamAssoc, mKey <> "sq"],
        AppendTo[massSqExactRules, Symbol["TarasovSym`" <> parameterName[mKey <> "sq"]] -> mVal^2]]
    ]
  ], {k, Sort[Keys[allParamAssoc]]}
];

(* Load external .m / .wl files with $ContextPath = {} so System`E, System`D, System`N never shadow invariants *)
loadIsolatedWL[path_String, kiraRules_:False] := Module[{raw, normRules},
  If[!FileExistsQ[path], Return[$Failed]];
  raw = Quiet[Check[
    Block[{$Context = "TarasovRaw`", $ContextPath = {}},
      If[kiraRules, readParameterFile[path, tarasovEscapes], Get[path]]
    ],
    $Failed
  ]];
  If[raw === $Failed, Return[$Failed]];
  normRules = {
    Symbol["TarasovRaw`Association"] :> System`Association,
    Symbol["TarasovRaw`List"] :> System`List,
    Symbol["TarasovRaw`Rule"] :> System`Rule,
    Symbol["TarasovRaw`RuleDelayed"] :> System`RuleDelayed,
    Symbol["TarasovRaw`Equal"] :> System`Equal,
    Symbol["TarasovRaw`Plus"] :> System`Plus,
    Symbol["TarasovRaw`Times"] :> System`Times,
    Symbol["TarasovRaw`Power"] :> System`Power,
    Symbol["TarasovRaw`Rational"] :> System`Rational,
    Symbol["TarasovRaw`Complex"] :> System`Complex,
    Symbol["TarasovRaw`SeriesData"] :> System`SeriesData,
    Symbol["TarasovRaw`DirectedInfinity"] :> System`DirectedInfinity,
    Symbol["TarasovRaw`Indeterminate"] :> System`Indeterminate,
    Symbol["TarasovRaw`Missing"] :> System`Missing
  };
  If[!KeyExistsQ[allParamAssoc, "Pi"],
    AppendTo[normRules, Symbol["TarasovRaw`Pi"] :> System`Pi]
  ];
  If[!KeyExistsQ[allParamAssoc, "I"],
    AppendTo[normRules, Symbol["TarasovRaw`I"] :> Complex[0, 1]]
  ];
  If[!KeyExistsQ[allParamAssoc, "imunit"],
    AppendTo[normRules, Symbol["TarasovRaw`imunit"] :> If[kiraRules, Symbol["TarasovSym`imunit"], I]]
  ];
  raw /. Dispatch[normRules]
];

SetAttributes[Global`dsInt, NHoldAll];
acceptedHeads = DeleteDuplicates[{famId, famBaseId, kiraTopo}];

canonIntegralExpr[expr_, strictCanonIntFam_:False] := Module[
  {e1, badFams, rawSyms, canFastDispatch, fastRules},
  If[TrueQ[strictCanonIntFam],
    badFams = DeleteDuplicates[Cases[
      expr,
      (h_Symbol[fStr_String, _List] /;
        Context[Unevaluated[h]] =!= "System`" && SymbolName[Unevaluated[h]] === "CanonInt" &&
        !MemberQ[acceptedHeads, fStr]) :> fStr,
      {0, Infinity}
    ]];
    If[badFams =!= {},
      failOut["Mismatched CanonInt family identifier(s): " <> toStr[badFams] <> " (expected " <> famId <> ")"]
    ];
  ];
  If[!TrueQ[strictCanonIntFam] && FreeQ[expr, _String],
    rawSyms = DeleteDuplicates[Cases[
      expr,
      s_Symbol /; Context[Unevaluated[s]] =!= "System`",
      {0, Infinity},
      Heads -> True
    ]];
    canFastDispatch = AllTrue[rawSyms, Function[s,
      SymbolName[s] =!= "CanonInt" &&
      (!MemberQ[acceptedHeads, SymbolName[s]] || (
        Cases[expr, s, {0, Infinity}, Heads -> False] === {} &&
        FreeQ[expr, _s[___]] &&
        AllTrue[Cases[expr, Blank[s], {0, Infinity}], AllTrue[List @@ #, IntegerQ] &]
      ))
    ]];
    If[TrueQ[canFastDispatch],
      fastRules = Dispatch[DeleteCases[Table[
        With[{sn = SymbolName[s]},
          Which[
            s === Global`dsInt || s === Global`eps || s === Symbol["TarasovSym`d"],
              Nothing,
            MemberQ[acceptedHeads, sn],
              s -> Global`dsInt,
            MemberQ[{"eps", "ep", "\[Epsilon]"}, sn],
              s -> Global`eps,
            !KeyExistsQ[allParamAssoc, sn] && MemberQ[{"d", "dim"}, sn],
              s -> Symbol["TarasovSym`d"],
            Context[s] === "TarasovSym`",
              Nothing,
            True,
              s -> Symbol["TarasovSym`" <> sn]
          ]
        ],
        {s, rawSyms}
      ], Nothing]];
      Return[expr /. fastRules]
    ]
  ];
  e1 = expr /. {
    (h_Symbol[fStr_String, idx_List] /;
      Context[Unevaluated[h]] =!= "System`" && SymbolName[Unevaluated[h]] === "CanonInt" &&
      MemberQ[acceptedHeads, fStr] && AllTrue[idx, IntegerQ]) :> (Global`dsInt @@ idx),
    (u_Symbol[fam_Symbol, _List, idx__Integer] /;
      Context[Unevaluated[u]] =!= "System`" && MemberQ[acceptedHeads, SymbolName[Unevaluated[fam]]]) :>
      Global`dsInt[idx],
    (h_Symbol[idx__Integer][___] /;
      Context[Unevaluated[h]] =!= "System`" && MemberQ[acceptedHeads, SymbolName[Unevaluated[h]]]) :>
      Global`dsInt[idx],
    (h_Symbol[idx__Integer] /;
      Context[Unevaluated[h]] =!= "System`" && MemberQ[acceptedHeads, SymbolName[Unevaluated[h]]]) :>
      Global`dsInt[idx]
  };
  e1 /. {
    (s_Symbol /; Context[Unevaluated[s]] =!= "System`" && s =!= Global`dsInt &&
      MemberQ[{"eps", "ep", "\[Epsilon]"}, SymbolName[Unevaluated[s]]]) :> Global`eps,
    (s_Symbol /; Context[Unevaluated[s]] =!= "System`" && s =!= Global`dsInt &&
      !KeyExistsQ[allParamAssoc, SymbolName[Unevaluated[s]]] &&
      MemberQ[{"d", "dim"}, SymbolName[Unevaluated[s]]]) :> Symbol["TarasovSym`d"],
    (s_Symbol /; Context[Unevaluated[s]] =!= "System`" && s =!= Global`dsInt &&
      s =!= Global`eps && s =!= Symbol["TarasovSym`d"]) :>
      Symbol["TarasovSym`" <> SymbolName[Unevaluated[s]]]
  }
];

allowedSystemSymNames = AssociationThread[
  {"Plus", "Times", "Power", "Rational", "Complex", "SeriesData", "List", "Pi"} -> True
];
findFreeSyms[ex_] := DeleteDuplicates[
  Cases[
    ex,
    s_Symbol /; !(
      Unevaluated[s] === Global`eps ||
      (Context[Unevaluated[s]] === "System`" && KeyExistsQ[allowedSystemSymNames, SymbolName[Unevaluated[s]]])
    ),
    {0, Infinity},
    Heads -> True
  ]
];

cardMIs = (Global`dsInt @@ #) & /@ orderedMasterTuples;
indepPosAssoc = AssociationThread[orderedMasterTuples -> Range[nMI]];
sectorId[Global`dsInt[idx__Integer]] := Total[MapIndexed[If[#1 > 0, 2^(First[#2] - 1), 0] &, {idx}]];
propCount[Global`dsInt[idx__Integer]] := Count[{idx}, _?(# > 0 &)];

(* An inexact coefficient, including a measured zero, carries uncertainty through every contraction. *)
exactZeroQ[c_] := TrueQ[c === 0] || (ExactNumberQ[c] && TrueQ[c == 0]);

capExactToWP[c_, prec_Integer] := Which[
  exactZeroQ[c], 0,
  !NumericQ[c], c,
  ExactNumberQ[c] || Precision[c] > prec, SetPrecision[c, prec],
  True, c
];

(* Exact structural zero is integer 0; finite-order cancelled series retain SeriesData[..., {}, pMax, pMax, den] *)
cleanSeriesToWP[sd_, ord_Integer, prec_Integer] := Module[{cs, pMin, pMax, den, cNum, firstNz},
  If[exactZeroQ[sd], Return[0]];
  If[Head[sd] =!= SeriesData,
    Return[SeriesData[Global`eps, 0, {capExactToWP[sd, prec]}, 0, ord + 1, 1]]
  ];
  cs = sd[[3]]; pMin = sd[[4]]; pMax = sd[[5]]; den = sd[[6]];
  If[Length[cs] == 0, Return[SeriesData[Global`eps, 0, {}, pMax, pMax, den]]];
  cNum = capExactToWP[#, prec] & /@ cs;
  firstNz = FirstPosition[cNum, z_ /; !TrueQ[z === 0], Missing[], {1}, Heads -> False];
  If[MissingQ[firstNz],
    SeriesData[Global`eps, 0, {}, pMax, pMax, den],
    With[{k0 = First[firstNz]},
      SeriesData[Global`eps, 0, Drop[cNum, k0 - 1], pMin + k0 - 1, pMax, den]
    ]
  ]
];

entryNonZeroQ[sd_] := If[Head[sd] === SeriesData,
  AnyTrue[sd[[3]], !exactZeroQ[#] &], !exactZeroQ[sd]
];

(* Minimum-valuation partial-pivoted Gauss-Jordan inversion over C((eps)) using Catch/Throw *)
invertSeriesBlockPivoted[matIn_, ord_Integer, prec_Integer] := Catch[
  Module[
    {k = Length[matIn], oneS = SeriesData[Global`eps, 0, {SetPrecision[1, prec]}, 0, ord + 1, 1],
     aug, col, pivRow, bestVal, bestMag, r, sd, leadC, vPow, lMag, tmp, invPiv, fac, j, nzPivCols},
    aug = Table[
      Join[
        Table[cleanSeriesToWP[matIn[[i, c]], ord, prec], {c, k}],
        Table[If[i == c, oneS, 0], {c, k}]
      ],
      {i, k}
    ];
    Do[
      pivRow = 0; bestVal = Infinity; bestMag = -1;
      Do[
        sd = aug[[r, col]];
        If[entryNonZeroQ[sd],
          vPow = If[Head[sd] === SeriesData, sd[[4]] / sd[[6]], 0];
          leadC = If[Head[sd] === SeriesData, First[sd[[3]]], sd];
          If[TrueQ[leadC == 0] || !TrueQ[Precision[leadC] >= 2], Continue[]];
          lMag = Abs[leadC];
          If[vPow < bestVal || (vPow == bestVal && lMag > bestMag),
            bestVal = vPow; bestMag = lMag; pivRow = r;
          ]
        ],
        {r, col, k}
      ];
      If[pivRow == 0, Throw[$Failed, "tarasovInvTag"]];
      If[pivRow =!= col,
        tmp = aug[[col]]; aug[[col]] = aug[[pivRow]]; aug[[pivRow]] = tmp;
      ];
      invPiv = cleanSeriesToWP[1 / aug[[col, col]], ord, prec];
      aug[[col, col]] = oneS;
      nzPivCols = {};
      Do[
        If[!TrueQ[aug[[col, j]] === 0],
          aug[[col, j]] = cleanSeriesToWP[aug[[col, j]] * invPiv, ord, prec];
          If[!TrueQ[aug[[col, j]] === 0], AppendTo[nzPivCols, j]]
        ],
        {j, col + 1, 2 * k}
      ];
      Do[
        If[r =!= col && !TrueQ[aug[[r, col]] === 0],
          fac = aug[[r, col]];
          aug[[r, col]] = 0;
          If[entryNonZeroQ[fac] && nzPivCols =!= {},
            Do[
              aug[[r, j]] = If[TrueQ[aug[[r, j]] === 0],
                cleanSeriesToWP[-fac * aug[[col, j]], ord, prec],
                cleanSeriesToWP[aug[[r, j]] - fac * aug[[col, j]], ord, prec]
              ],
              {j, nzPivCols}
            ];
          ];
        ],
        {r, 1, k}
      ];
    , {col, 1, k}];
    Table[aug[[i, k + j]], {i, k}, {j, k}]
  ],
  "tarasovInvTag"
];

addSeriesEntries[a_, b_, ord_Integer, prec_Integer] := Which[
  TrueQ[a === 0], b,
  TrueQ[b === 0], a,
  True, cleanSeriesToWP[a + b, ord, prec]
];

addSeriesMat[mA_, mB_, ord_Integer, prec_Integer] := MapThread[
  addSeriesEntries[#1, #2, ord, prec] &,
  {mA, mB},
  2
];

(* Row-wise Gustavson sparse Laurent matrix multiply: skips ONLY exact structural 0, never cancelled O[eps]^q tails! *)
matMulSeries[matA_, matB_, ord_Integer] := Module[
  {effWP = If[IntegerQ[wp], wp, 360], nR = Length[matA], nK, nC, normA, normB, nzA, nzB, rowAcc, aIK},
  If[nR == 0, Return[{}]];
  nK = Length[First[matA]];
  nC = If[Length[matB] == 0, 0, Length[First[matB]]];
  If[nC == 0, Return[Table[{}, {nR}]]];
  normA = Map[If[TrueQ[# === 0], 0, cleanSeriesToWP[#, ord, effWP]] &, matA, {2}];
  normB = Map[If[TrueQ[# === 0], 0, cleanSeriesToWP[#, ord, effWP]] &, matB, {2}];
  nzA = Table[Select[Range[nK], !TrueQ[normA[[i, #]] === 0] &], {i, nR}];
  nzB = Table[Select[Range[nC], !TrueQ[normB[[k, #]] === 0] &], {k, nK}];
  Table[
    If[nzA[[i]] === {},
      ConstantArray[0, nC],
      rowAcc = ConstantArray[0, nC];
      Do[
        aIK = normA[[i, k]];
        Do[
          rowAcc[[j]] = If[TrueQ[rowAcc[[j]] === 0], aIK * normB[[k, j]], rowAcc[[j]] + aIK * normB[[k, j]]],
          {j, nzB[[k]]}
        ],
        {k, nzA[[i]]}
      ];
      Table[If[TrueQ[rowAcc[[j]] === 0], 0, cleanSeriesToWP[rowAcc[[j]], ord, effWP]], {j, nC}]
    ],
    {i, nR}
  ]
];

seriesPoleOrder[sd_] := Module[{kMax = 0, coeffs, minPow, den, cVal, p},
  If[Head[sd] === SeriesData,
    coeffs = sd[[3]]; minPow = sd[[4]]; den = sd[[6]];
    Do[
      cVal = coeffs[[ci]];
      p = (minPow + ci - 1) / den;
      If[p < 0 && !exactZeroQ[cVal],
        kMax = Max[kMax, Ceiling[-p]];
      ],
      {ci, Length[coeffs]}
    ];
  ];
  kMax
];

matrixMaxPoleOrder[matS_] := Module[{kMax = 0},
  Do[
    Do[
      kMax = Max[kMax, seriesPoleOrder[entry]],
      {entry, row}
    ],
    {row, matS}
  ];
  kMax
];

seriesMinPow[sd_] := Which[
  TrueQ[sd === 0], 0,
  Head[sd] === SeriesData,
    If[sd[[3]] === {}, Floor[sd[[5]] / sd[[6]]], Floor[sd[[4]] / sd[[6]]]],
  True,
    Quiet[Check[Min[0, Exponent[sd, Global`eps, Min]], 0]]
];

seriesExclusivePMax[sd_] := Which[
  TrueQ[sd === 0], Infinity,
  Head[sd] === SeriesData, Floor[sd[[5]] / sd[[6]]],
  True, Infinity
];

matrixMinExclusivePMax[matS_] := Module[{mVal = Infinity},
  Do[
    Do[
      mVal = Min[mVal, seriesExclusivePMax[entry]],
      {entry, row}
    ],
    {row, matS}
  ];
  mVal
];

checkSeriesIdentity[matA_, matX_, maxCheckPow_Integer:2, precomputedProd_:Automatic] := Module[
  {effWP = If[IntegerQ[wp], wp, 360],
   effOrd = Max[If[IntegerQ[seriesDepth], seriesDepth, 24], maxCheckPow + 6],
   effL = If[IntegerQ[loopOrder], loopOrder, 2],
   nDim = Length[matA], prod, maxErr = 0.0, diffEntry, loPow, rawC, cVal},
  prod = If[precomputedProd === Automatic, matMulSeries[matA, matX, effOrd], precomputedProd];
  Do[
    diffEntry = prod[[i, j]] - If[i == j, 1, 0];
    If[!FreeQ[diffEntry, Indeterminate | ComplexInfinity | DirectedInfinity],
      failOut["Indeterminate/infinite entry in checkSeriesIdentity at (" <> ToString[i] <> "," <> ToString[j] <> ")"]
    ];
    If[Head[diffEntry] === SeriesData && diffEntry[[5]] < (maxCheckPow + 1) * diffEntry[[6]],
      failOut["Insufficient SeriesData cutoff in checkSeriesIdentity at (" <> ToString[i] <> "," <> ToString[j] <> "): pMax=" <> ToString[diffEntry[[5]] / diffEntry[[6]]] <> " < " <> ToString[maxCheckPow + 1]]
    ];
    loPow = Min[-2 * effL, seriesMinPow[diffEntry]];
    Do[
      rawC = SeriesCoefficient[diffEntry, {Global`eps, 0, pw}];
      If[!NumericQ[rawC] || !FreeQ[rawC, Indeterminate | ComplexInfinity | DirectedInfinity],
        failOut["Non-numeric coefficient in checkSeriesIdentity at (" <> ToString[i] <> "," <> ToString[j] <> ") eps^" <> ToString[pw] <> ": " <> toStr[rawC]]
      ];
      cVal = Which[
        TrueQ[rawC === 0], 0.0,
        ExactNumberQ[rawC], If[TrueQ[rawC == 0], 0.0, N[Abs[rawC]]],
        TrueQ[rawC == 0], 10^(-Floor[Accuracy[rawC]]),
        True, Max[Abs[rawC], 10^(-Floor[Accuracy[rawC]])]
      ];
      If[!NumericQ[cVal],
        failOut["Non-numeric residual magnitude in checkSeriesIdentity"]
      ];
      If[cVal > maxErr, maxErr = N[cVal]];
    , {pw, loPow, maxCheckPow}];
  , {i, nDim}, {j, nDim}];
  maxErr
];

invertBlockLowerTriangular[matA_, basisMIs_, ord_Integer] := Module[
  {adj, idxCounter = 0, disc, low, onStack, stStack = {}, sccs = {}, strongConnect,
   baseOrder, perm, invPerm, pA, blocks, offset = 0, X, blkIdx, nBlk, diagA, diagInv, prevRange, rhsBlk, solBlk},
  adj = Table[Select[Range[nMI], # =!= i && entryNonZeroQ[matA[[i, #]]] &], {i, nMI}];
  disc = ConstantArray[-1, nMI];
  low = ConstantArray[0, nMI];
  onStack = ConstantArray[False, nMI];
  baseOrder = OrderingBy[Range[nMI], {propCount[basisMIs[[#]]], sectorId[basisMIs[[#]]], #} &];
  strongConnect[v_Integer] := Module[{w, comp},
    idxCounter++;
    disc[[v]] = idxCounter;
    low[[v]] = idxCounter;
    AppendTo[stStack, v];
    onStack[[v]] = True;
    Do[
      If[disc[[w]] == -1,
        strongConnect[w];
        low[[v]] = Min[low[[v]], low[[w]]],
        If[onStack[[w]], low[[v]] = Min[low[[v]], disc[[w]]]]
      ],
      {w, adj[[v]]}
    ];
    If[low[[v]] == disc[[v]],
      comp = {};
      While[True,
        w = Last[stStack];
        stStack = Most[stStack];
        onStack[[w]] = False;
        AppendTo[comp, w];
        If[w == v, Break[]];
      ];
      AppendTo[sccs, SortBy[comp, {propCount[basisMIs[[#]]], sectorId[basisMIs[[#]]], #} &]];
    ];
  ];
  Block[{$RecursionLimit = Max[$RecursionLimit, 4096]},
    Do[If[disc[[v]] == -1, strongConnect[v]], {v, baseOrder}];
  ];
  perm = Flatten[sccs];
  invPerm = Ordering[perm];
  pA = matA[[perm, perm]];
  blocks = Table[With[{len = Length[c]}, offset += len; Range[offset - len + 1, offset]], {c, sccs}];

  Do[
    Do[
      Do[
        If[entryNonZeroQ[pA[[r, c]]],
          failOut["Lowering matrix is not block-lower-triangular after Tarjan SCC at block (" <> ToString[bi] <> "," <> ToString[bj] <> ")"]
        ],
        {r, blocks[[bi]]}, {c, blocks[[bj]]}
      ],
      {bj, bi + 1, Length[blocks]}
    ],
    {bi, Length[blocks]}
  ];

  X = ConstantArray[0, {nMI, nMI}];
  Do[
    blkIdx = blocks[[bi]];
    nBlk = Length[blkIdx];
    diagA = Map[cleanSeriesToWP[#, ord, wp] &, pA[[blkIdx, blkIdx]], {2}];
    diagInv = invertSeriesBlockPivoted[diagA, ord, wp];
    If[diagInv === $Failed || !FreeQ[diagInv, Indeterminate | ComplexInfinity | DirectedInfinity],
      failOut["Singular or indeterminate diagonal block inverse at SCC block " <> ToString[bi] <> " (size=" <> ToString[nBlk] <> ")"]
    ];
    X[[blkIdx, blkIdx]] = diagInv;
    If[First[blkIdx] > 1,
      prevRange = Range[1, First[blkIdx] - 1];
      rhsBlk = matMulSeries[pA[[blkIdx, prevRange]], X[[prevRange, prevRange]], ord];
      solBlk = Map[
        If[TrueQ[# === 0], 0, cleanSeriesToWP[-#, ord, wp]] &,
        matMulSeries[diagInv, rhsBlk, ord],
        {2}
      ];
      X[[blkIdx, prevRange]] = solBlk;
    ];
  , {bi, Length[blocks]}];

  X[[invPerm, invPerm]]
];

(* Strict pre-Normal SeriesData cutoff and numeric-coefficient gate *)
strictNormalSeries[sdRaw_, maxPow_Integer, label_String] := Module[{badSyms, sdTrunc, loPow, rawC},
  If[!FreeQ[sdRaw, Indeterminate | ComplexInfinity | DirectedInfinity],
    failOut["Non-finite series in " <> label]
  ];
  badSyms = findFreeSyms[sdRaw];
  If[badSyms =!= {},
    failOut["Unbound symbolic expression in " <> label <> ": " <> toStr[badSyms]]
  ];
  If[TrueQ[sdRaw === 0], Return[0]];
  If[Head[sdRaw] =!= SeriesData || sdRaw[[1]] =!= Global`eps || sdRaw[[2]] =!= 0,
    failOut["Expected SeriesData in Global`eps at 0 before Normal in " <> label <> ", got head " <> ToString[Head[sdRaw]]]
  ];
  If[sdRaw[[5]] < (maxPow + 1) * sdRaw[[6]],
    addCheck["series_cutoff_covers_" <> label, False];
    failOut[
      "Insufficient SeriesData cutoff before Normal in " <> label <>
      ": pMax=" <> ToString[sdRaw[[5]] / sdRaw[[6]]] <>
      " < required " <> ToString[maxPow + 1]
    ]
  ];
  sdTrunc = Series[sdRaw, {Global`eps, 0, maxPow}];
  If[!TrueQ[sdTrunc === 0] && (Head[sdTrunc] =!= SeriesData || sdTrunc[[5]] < (maxPow + 1) * sdTrunc[[6]]),
    failOut["Post-truncation SeriesData cutoff check failed in " <> label]
  ];
  loPow = Min[0, seriesMinPow[sdTrunc]];
  Do[
    rawC = SeriesCoefficient[sdTrunc, {Global`eps, 0, pw}];
    If[!NumericQ[rawC] || !FreeQ[rawC, Indeterminate | ComplexInfinity | DirectedInfinity],
      failOut["Non-numeric Laurent coefficient in " <> label <> " at eps^" <> ToString[pw] <> ": " <> toStr[rawC]]
    ];
    If[!ExactNumberQ[rawC] && !TrueQ[
      If[TrueQ[rawC == 0], Accuracy[rawC], Max[Precision[rawC], Accuracy[rawC]]] >= outPrecGoal - 10^-6
    ],
      failOut["Insufficient coefficient significance in " <> label <> " at eps^" <> ToString[pw] <>
        " for precision goal " <> ToString[outPrecGoal]]
    ],
    {pw, loPow, maxPow}
  ];
  Normal[sdTrunc]
];

(* Validate and load basePack upfront in apply mode so invalid inputs fail closed immediately *)
loadValidatedBaseValues[] := Module[
  {baseValPath, basePack, expectedBaseNid, altRuleKeys, rawRulesField, canonRulesField, baseAssoc,
   rawMaxPow, rawPrecGoal, bMaxPow, bPrecGoal, vBase = {}, minPowAll = -2 * loopOrder},
  baseValPath = ToString[Lookup[req, "base_values_wl_path", ""]];
  If[StringLength[baseValPath] == 0 || !FileExistsQ[baseValPath],
    failOut["Missing base_values_wl_path: " <> baseValPath]
  ];
  If[KeyExistsQ[req, "base_values_sha256"] && fileSha256[baseValPath] =!= req["base_values_sha256"],
    failOut["Tarasov base values SHA256 mismatch"]];
  basePack = loadIsolatedWL[baseValPath];
  If[!AssociationQ[basePack],
    failOut["base_values_wl_path did not evaluate to an Association: " <> baseValPath]
  ];
  expectedBaseNid = Lookup[req, "expected_base_numeric_identity", ""];
  If[KeyExistsQ[basePack, "numeric_identity"] || KeyExistsQ[basePack, "schema_version"],
    If[!StringQ[expectedBaseNid] || StringLength[expectedBaseNid] == 0 ||
       Lookup[basePack, "numeric_identity", Null] =!= expectedBaseNid,
      failOut["Tarasov base NumericIdentity mismatch"]]
  ];
  If[KeyExistsQ[basePack, "schema_version"],
    If[!KeyExistsQ[basePack, "family_id"] || !KeyExistsQ[basePack, "d0"],
      failOut["Schema-versioned base values file missing required family_id or d0 header"]
    ]
  ];
  If[KeyExistsQ[basePack, "family_id"] && ToString[basePack["family_id"]] =!= famId,
    failOut["Base values family_id mismatch: got '" <> ToString[basePack["family_id"]] <> "', expected '" <> famId <> "'"]
  ];
  If[KeyExistsQ[basePack, "d0"],
    If[!IntegerQ[Round[basePack["d0"]]] || Round[basePack["d0"]] =!= baseD0,
      failOut["Base values d0 mismatch: got " <> toStr[basePack["d0"]] <> ", expected base_d0=" <> ToString[baseD0]]
    ]
  ];
  If[!KeyExistsQ[basePack, "max_laurent_pow"],
    failOut["Missing explicit max_laurent_pow in base_values_wl_path"]
  ];
  rawMaxPow = basePack["max_laurent_pow"];
  If[!IntegerQ[rawMaxPow] && !(NumericQ[rawMaxPow] && Round[rawMaxPow] == rawMaxPow),
    failOut["Invalid non-integer max_laurent_pow in base_values_wl_path: " <> toStr[rawMaxPow]]
  ];
  bMaxPow = Round[rawMaxPow];

  If[!KeyExistsQ[basePack, "precision_goal"],
    failOut["Missing explicit precision_goal in base_values_wl_path"]
  ];
  rawPrecGoal = basePack["precision_goal"];
  If[!NumericQ[rawPrecGoal] || rawPrecGoal <= 0,
    failOut["Invalid precision_goal in base_values_wl_path: " <> toStr[rawPrecGoal]]
  ];
  bPrecGoal = Round[rawPrecGoal];

  altRuleKeys = Select[Keys[basePack], StringEndsQ[ToString[#], "_rules"] && ToString[#] =!= "amflow_raw_rules" &];
  rawRulesField = Which[
    KeyExistsQ[basePack, "canonical_rules"], basePack["canonical_rules"],
    Length[altRuleKeys] >= 1, basePack[First[altRuleKeys]],
    True, failOut["Missing canonical_rules in base values file"]
  ];
  canonRulesField = canonIntegralExpr[rawRulesField, True];
  baseAssoc = Association[Cases[canonRulesField, (Rule | RuleDelayed)[k_Global`dsInt, v_] :> (k -> v)]];

  Do[
    Module[{mInt = cardMIs[[i]], rawV, badSyms, sds, sdCheck, loP, rawC, cNum, sdFinal},
      If[!KeyExistsQ[baseAssoc, mInt],
        failOut["Missing base D0 value for master " <> toStr[orderedMasterTuples[[i]]]]
      ];
      rawV = baseAssoc[mInt];
      If[!FreeQ[rawV, Indeterminate | ComplexInfinity | DirectedInfinity],
        failOut["Non-finite value in base D0 master " <> toStr[orderedMasterTuples[[i]]]]
      ];
      badSyms = findFreeSyms[rawV];
      If[badSyms =!= {},
        failOut["Unbound symbols in base D0 master " <> toStr[orderedMasterTuples[[i]]] <> ": " <> toStr[badSyms]]
      ];
      If[bPrecGoal > Floor[$MachinePrecision] && !FreeQ[rawV, _?MachineNumberQ],
        addCheck["base_values_meet_precision_goal", False];
        failOut[
          "MachinePrecision number detected in base_values_wl_path for master " <>
          toStr[orderedMasterTuples[[i]]] <> " claiming precision_goal=" <> ToString[bPrecGoal]
        ]
      ];
      sds = Cases[rawV, _SeriesData, {0, Infinity}];
      Do[
        If[sd[[1]] =!= Global`eps || sd[[2]] =!= 0 || sd[[5]] < (bMaxPow + 1) * sd[[6]],
          addCheck["base_series_data_covers_declared_max_pow", False];
          failOut[
            "Base SeriesData truncated below declared max_laurent_pow=" <> ToString[bMaxPow] <>
            " for master " <> toStr[orderedMasterTuples[[i]]] <>
            " (pMax=" <> ToString[sd[[5]] / sd[[6]]] <> ")"
          ]
        ],
        {sd, sds}
      ];
      sdCheck = If[Head[rawV] === SeriesData, rawV, Series[rawV, {Global`eps, 0, bMaxPow}]];
      loP = Min[-2 * loopOrder, seriesMinPow[sdCheck]];
      minPowAll = Min[minPowAll, loP];
      Do[
        rawC = SeriesCoefficient[sdCheck, {Global`eps, 0, pw}];
        If[!NumericQ[rawC],
          failOut["Non-numeric coefficient in base D0 master " <> toStr[orderedMasterTuples[[i]]] <> " at eps^" <> ToString[pw]]
        ];
        If[!ExactNumberQ[rawC],
          If[TrueQ[rawC == 0],
            If[Accuracy[rawC] < bPrecGoal - 2,
              addCheck["base_values_meet_precision_goal", False];
              failOut["Insufficient Accuracy=" <> ToString[N[Accuracy[rawC]]] <> " < " <> ToString[bPrecGoal] <> " on zero coeff in base values"]
            ],
            If[Max[Precision[rawC], Accuracy[rawC]] < bPrecGoal - 2,
              addCheck["base_values_meet_precision_goal", False];
              failOut[
                "Insufficient input significance=" <> ToString[N[Max[Precision[rawC], Accuracy[rawC]]]] <>
                " < precision_goal=" <> ToString[bPrecGoal] <>
                " in base_values_wl_path for master " <> toStr[orderedMasterTuples[[i]]] <> " at eps^" <> ToString[pw]
              ]
            ]
          ]
        ],
        {pw, loP, bMaxPow}
      ];
      (* Always wrap vecBase[[i]] as explicit SeriesData with exclusive cutoff bMaxPow + 1 *)
      cNum = Table[capExactToWP[SeriesCoefficient[sdCheck, {Global`eps, 0, pw}], wp], {pw, loP, bMaxPow}];
      sdFinal = SeriesData[Global`eps, 0, cNum, loP, bMaxPow + 1, 1];
      AppendTo[vBase, cleanSeriesToWP[sdFinal, bMaxPow, wp]];
      (* If all coefficients up to bMaxPow vanished, preserve exact O[eps]^(bMaxPow+1) tail! *)
      If[TrueQ[Last[vBase] === 0],
        vBase[[-1]] = SeriesData[Global`eps, 0, {}, bMaxPow + 1, bMaxPow + 1, 1]
      ];
    ],
    {i, nMI}
  ];
  addCheck["base_values_meet_precision_goal", True];
  addCheck["base_series_data_covers_declared_max_pow", True];
  <|
    "vec_base" -> vBase,
    "base_max_pow" -> bMaxPow,
    "base_prec_goal" -> bPrecGoal,
    "min_base_pow" -> minPowAll
  |>
];

famSpecShaReq = ToString[Lookup[req, "family_spec_sha256", ""]];

makeCacheFingerprint[depthInt_Integer, wlsHash_String, kiraHash_String, uHash_String] := Join[
  If[StringLength[famSpecShaReq] > 0, <|"family_spec_sha256" -> famSpecShaReq|>, <||>],
  <|
    "family_id" -> famId,
    "kira_topology" -> kiraTopo,
    "tarasov_wls_sha256" -> wlsHash,
    "kira_target_sha256" -> kiraHash,
    "u_terms_sha256" -> uHash,
    "kinematic_point" -> canonKinAssoc,
    "mass_values" -> canonMassAssoc,
    "mass_squared_aliases" -> KeySort[massAliases],
    "ordered_masters" -> orderedMasterTuples,
    "projected_card_masters" -> projCardTuples,
    "base_d0" -> baseD0,
    "target_d0s" -> targetD0s,
    "loop_order" -> loopOrder,
    "working_precision" -> wp,
    "matrix_series_depth" -> depthInt
  |>
];

validResidualsAssocQ[resAssoc_] := (
  AssociationQ[resAssoc] &&
  AllTrue[Values[resAssoc], Function[vStr,
    Module[{parsed = If[StringQ[vStr], Quiet[Check[ToExpression[vStr, InputForm], $Failed]], vStr]},
      NumericQ[parsed] && TrueQ[parsed < 10^-200]
    ]
  ]]
);

buildOrLoadShiftMatrices[minBasePowBound_Integer, applyBaseMaxPow_Integer] := Module[
  {tMat0 = AbsoluteTime[], wlsHash, kiraHash, uHash, expectedBaseFp,
   uTerms, rawRules, canonRules, ruleAssoc, rhsInts, chainedInts, kiraMIs, sameBasis,
   kiraPos, extractSparseRow, ruleRowCache = <||>, getRuleRow, pMatRaw, extraProjRawRows,
   maxTargetD0 = Max[targetD0s], stepD0s, curOrd = seriesDepth,
   dispMassExact, wpGuard, dispMassGuard, boundParamSyms, assertAllSymsBound, specializeExprForD,
   missingRaised = {}, usedRaisedInts = {}, parsedUTerms, subUsedRows, lMatSub, pMatSub, extraProjSub,
   evalCellAtD0, evalProjMatrixAtD0, pStepInvMap,
   stepInvMap, invResiduals, cumShiftMap, kShiftMap, baseProjMat, targetProjMatMap,
   kProjBase = 0, depthSufficient = False, escRound = 0, curCum},

  wlsHash = fileSha256[selfWlsPath];
  If[StringLength[wlsHash] != 64, wlsHash = ToString[Lookup[req, "tarasov_wls_sha256", ""]]];
  verifyInputFileHash[kiraRulesPath, Lookup[req, "kira_target_sha256", ""], "Tarasov Kira rules"];
  verifyInputFileHash[uTermsPath, Lookup[req, "u_terms_sha256", ""], "Tarasov U terms"];
  kiraHash = fileSha256[kiraRulesPath];
  uHash = fileSha256[uTermsPath];
  expectedBaseFp = KeyDrop[makeCacheFingerprint[curOrd, wlsHash, kiraHash, uHash], {"matrix_series_depth"}];

  If[mode === "apply",
    verifyInputFileHash[matCachePath, Lookup[req, "matrices_cache_sha256", ""], "Tarasov matrices_cache_wl_path"]
  ];
  If[mode === "apply" && StringQ[matCachePath] && StringLength[matCachePath] > 0 && FileExistsQ[matCachePath],
    Module[{cached = Quiet[Check[Block[{$Context = "Global`", $ContextPath = {"System`", "Global`"}}, Get[matCachePath]], $Failed]],
            fp, fpCmp, expCmp, cCum, cTargProj, cBaseProj, cKProjBase, cutoffOk = True, reqCumPMax, reqBaseProjPMax},
      If[AssociationQ[cached] && TrueQ[Lookup[cached, "passed", False]] &&
         AssociationQ[Lookup[cached, "cache_fingerprint", Null]] &&
         StringLength[wlsHash] == 64 && StringLength[kiraHash] == 64 && StringLength[uHash] == 64 &&
         validResidualsAssocQ[Lookup[cached, "inverse_residuals_by_step_d0", <||>]],
        fp = cached["cache_fingerprint"];
        fpCmp = KeyDrop[fp, {"matrix_series_depth"}];
        expCmp = If[KeyExistsQ[fpCmp, "family_spec_sha256"], expectedBaseFp, KeyDrop[expectedBaseFp, {"family_spec_sha256"}]];
        If[fpCmp === expCmp &&
           IntegerQ[Lookup[fp, "matrix_series_depth", Null]] &&
           fp["matrix_series_depth"] >= reqSeriesDepthFloor &&
           ContainsAll[Keys[Lookup[cached, "cumulative_shift_matrices", <||>]], targetD0s],
          cCum = cached["cumulative_shift_matrices"];
          cTargProj = Lookup[cached, "target_projection_matrices", <||>];
          cBaseProj = Lookup[cached, "base_projection_matrix", {}];
          cKProjBase = Round[Lookup[cached, "k_shift_base_projection", 0]];
          Do[
            Module[{tM = cCum[td], pM = Lookup[cTargProj, td, {}], pPole = If[Length[extraCardTuples] > 0 && pM =!= {}, matrixMaxPoleOrder[pM], 0]},
              If[Length[extraCardTuples] > 0 && Length[pM] =!= Length[extraCardTuples], cutoffOk = False];
              reqCumPMax = targetMaxPow + 1 - minBasePowBound + pPole;
              If[matrixMinExclusivePMax[tM] < reqCumPMax, cutoffOk = False];
              If[Length[extraCardTuples] > 0 && pM =!= {},
                If[matrixMinExclusivePMax[pM] < targetMaxPow + 1 - minBasePowBound + matrixMaxPoleOrder[tM], cutoffOk = False]
              ];
            ],
            {td, targetD0s}
          ];
          If[Length[extraCardTuples] > 0,
            If[Length[cBaseProj] =!= Length[extraCardTuples],
              cutoffOk = False,
              reqBaseProjPMax = Max[targetMaxPow, applyBaseMaxPow - cKProjBase] + 1 - minBasePowBound;
              If[matrixMinExclusivePMax[cBaseProj] < reqBaseProjPMax, cutoffOk = False];
            ]
          ];
          If[TrueQ[cutoffOk],
            addCheck["reused_verified_360digit_shift_matrices", True];
            Return[<|
              "from_cache" -> True,
              "cumulative_shift_matrices" -> cCum,
              "target_projection_matrices" -> cTargProj,
              "base_projection_matrix" -> cBaseProj,
              "k_shift_base_projection" -> cKProjBase,
              "k_shift_by_target_d0" -> cached["k_shift_by_target_d0"],
              "inverse_residuals_by_step_d0" -> cached["inverse_residuals_by_step_d0"],
              "matrix_series_depth" -> fp["matrix_series_depth"],
              "cache_fingerprint" -> fp,
              "elapsed" -> N[AbsoluteTime[] - tMat0]
            |>]
          ]
        ]
      ]
    ]
  ];

  If[!FileExistsQ[kiraRulesPath], failOut["Missing Kira rules file: " <> kiraRulesPath]];
  If[!FileExistsQ[uTermsPath], failOut["Missing Tarasov U terms JSON: " <> uTermsPath]];
  verifyInputFileHash[uTermsPath, Lookup[req, "u_terms_sha256", ""], "Tarasov U terms"];
  uTerms = readRawJSON[uTermsPath];
  If[!ListQ[uTerms] || Length[uTerms] =!= nMI,
    failOut["Invalid Tarasov U terms JSON length (expected " <> ToString[nMI] <> ")"]
  ];

  verifyInputFileHash[kiraRulesPath, Lookup[req, "kira_target_sha256", ""], "Tarasov Kira rules"];
  rawRules = loadIsolatedWL[kiraRulesPath, True];
  If[!ListQ[rawRules], failOut["Kira rules did not evaluate to a List"]];
  canonRules = canonIntegralExpr[rawRules, False];
  If[Length[Cases[canonRules, _Rule | _RuleDelayed]] =!= Length[rawRules],
    failOut["Malformed non-Rule entry in Kira rules file"]
  ];
  ruleAssoc = Association[Cases[canonRules, (Rule | RuleDelayed)[lhs_Global`dsInt, rhs_] :> (lhs -> rhs)]];
  If[Length[ruleAssoc] =!= Length[rawRules],
    failOut["Duplicate or non-canonical LHS integral in Kira rules file"]
  ];

  rhsInts = DeleteDuplicates[Cases[Values[ruleAssoc], _Global`dsInt, {0, Infinity}]];
  chainedInts = Intersection[rhsInts, Keys[ruleAssoc]];
  If[chainedInts =!= {},
    failOut["Un-backsubstituted chained Kira rule(s) on RHS: " <> toStr[Take[chainedInts, UpTo[5]]]]
  ];

  kiraMIs = DeleteDuplicates[Join[
    Select[cardMIs, !KeyExistsQ[ruleAssoc, #] &],
    Complement[rhsInts, Keys[ruleAssoc]]
  ]];
  If[Length[kiraMIs] =!= nMI,
    failOut["Kira master count mismatch: expected " <> ToString[nMI] <> ", got " <> ToString[Length[kiraMIs]]]
  ];

  sameBasis = (Sort[kiraMIs] === Sort[cardMIs]);
  If[sameBasis, kiraMIs = cardMIs];
  kiraPos = AssociationThread[kiraMIs -> Range[nMI]];

  extractSparseRow[expr_] := Module[
    {terms, fastOk = True, pos, seenInts, outsideInts, row = ConstantArray[0, nMI], ck, rem},
    If[TrueQ[expr === 0], Return[row]];
    terms = If[Head[expr] === Plus, List @@ expr, {expr}];
    Do[
      Which[
        Head[tm] === Global`dsInt,
          pos = Lookup[kiraPos, tm, 0];
          If[pos == 0, fastOk = False; Break[], row[[pos]] += 1],
        Head[tm] === Times,
          Module[{ints = {}, sc = {}},
            Do[
              If[Head[f] === Global`dsInt,
                AppendTo[ints, f],
                If[FreeQ[f, _Global`dsInt], AppendTo[sc, f], ints = {Null, Null}; Break[]]
              ],
              {f, List @@ tm}
            ];
            If[Length[ints] == 1,
              pos = Lookup[kiraPos, First[ints], 0];
              If[pos == 0, fastOk = False; Break[], row[[pos]] += (Times @@ sc)],
              fastOk = False; Break[]
            ]
          ],
        True,
          fastOk = False; Break[]
      ],
      {tm, terms}
    ];
    If[!TrueQ[fastOk],
      row = ConstantArray[0, nMI];
      seenInts = DeleteDuplicates[Cases[expr, _Global`dsInt, {0, Infinity}]];
      outsideInts = Complement[seenInts, kiraMIs];
      If[outsideInts =!= {},
        failOut["Rule RHS contains integral(s) outside independent master basis: " <> toStr[Take[outsideInts, UpTo[5]]]]
      ];
      Do[
        ck = Coefficient[expr, ik, 1];
        If[!FreeQ[ck, _Global`dsInt],
          failOut["Non-linear master integral product in Kira rule RHS"]
        ];
        row[[kiraPos[ik]]] = ck,
        {ik, seenInts}
      ];
      rem = Expand[expr - Sum[row[[kiraPos[ik]]] * ik, {ik, seenInts}], _Global`dsInt];
      If[!TrueQ[rem === 0],
        failOut["Inhomogeneous or non-linear remainder in Kira rule RHS: " <> toStr[Short[rem, 2]]]
      ];
    ];
    If[!KeyExistsQ[allParamAssoc, "imunit"],
      row = Map[Function[c, If[FreeQ[c, TarasovSym`imunit], c,
        Module[{reduced = Cancel[Together[c]], den, value},
          den = Denominator[reduced];
          If[AnyTrue[{I, -I}, TrueQ[Simplify[(den /. TarasovSym`imunit -> #) == 0]] &],
            failOut["Genuine CMS imunit pole in Kira coefficient"]];
          value = reduced /. TarasovSym`imunit -> I;
          If[!FreeQ[value, Indeterminate | ComplexInfinity | _DirectedInfinity], failOut["Non-finite CMS coefficient"]];
          value
        ]]], row]
    ];
    row
  ];

  (* Validate every exported row, including targets unused in this contraction. *)
  ruleRowCache = Map[extractSparseRow, ruleAssoc];
  getRuleRow[rInt_] := Lookup[ruleRowCache, rInt,
    If[KeyExistsQ[kiraPos, rInt], UnitVector[nMI, kiraPos[rInt]], $Failed]
  ];

  pMatRaw = Table[If[sameBasis, UnitVector[nMI, i], getRuleRow[cardMIs[[i]]]], {i, nMI}];
  If[!FreeQ[pMatRaw, $Failed],
    failOut["Ordered master missing conversion rule onto Kira master basis"]
  ];
  extraProjRawRows = Table[
    Module[{dsC = Global`dsInt @@ ct, rw},
      If[!KeyExistsQ[ruleAssoc, dsC],
        failOut["Missing Kira projection rule for card master " <> toStr[ct]]
      ];
      rw = getRuleRow[dsC];
      rw
    ],
    {ct, extraCardTuples}
  ];

  stepD0s = Range[baseD0 + 2, maxTargetD0, 2];
  dispMassExact = Dispatch[massSqExactRules];
  wpGuard = wp + 100;
  dispMassGuard = Dispatch[Map[(#[[1]] -> SetPrecision[#[[2]], wpGuard]) &, massSqExactRules]];
  boundParamSyms = AssociationThread[Join[{Symbol["TarasovSym`d"]}, First /@ massSqExactRules] -> True];

  assertAllSymsBound[ex_, d0Label_String] := Module[{ub},
    If[TrueQ[ex === 0], Return[Null]];
    ub = Select[findFreeSyms[ex], !KeyExistsQ[boundParamSyms, #] &];
    If[ub =!= {},
      failOut["Unbound symbolic invariant(s) in Kira rule at " <> d0Label <> ": " <> toStr[ub]]
    ]
  ];

  specializeExprForD[exprRaw_, d0Label_String] := Module[{exSub},
    If[TrueQ[exprRaw === 0], Return[0]];
    assertAllSymsBound[exprRaw, d0Label];
    If[ByteCount[exprRaw] <= 8192,
      exSub = Quiet[Check[exprRaw /. dispMassExact, $Failed]];
      If[exSub === $Failed || !FreeQ[exSub, Indeterminate | ComplexInfinity | DirectedInfinity],
        failOut["Singular/non-Laurent rational coefficient at " <> d0Label]
      ];
      Return[exSub]
    ];
    exSub = Quiet[Check[exprRaw /. dispMassGuard, $Failed]];
    If[exSub === $Failed || !FreeQ[exSub, Indeterminate | ComplexInfinity | DirectedInfinity],
      exSub = Quiet[Check[exprRaw /. dispMassExact, $Failed]];
      If[exSub === $Failed || !FreeQ[exSub, Indeterminate | ComplexInfinity | DirectedInfinity],
        failOut["Singular/non-Laurent rational coefficient at " <> d0Label]
      ]
    ];
    exSub
  ];

  parsedUTerms = Table[
    Module[{terms = uTerms[[i]], outTerms = {}, rInt, cVal, rw},
      If[!ListQ[terms] || Length[terms] == 0,
        failOut["Empty raising terms for master #" <> ToString[i]]
      ];
      Do[
        rInt = Global`dsInt @@ (Round /@ term["raised_indices"]);
        cVal = parseExact[term["coeff"]];
        If[cVal === $Failed, failOut["Invalid raising term coeff: " <> toStr[term["coeff"]]]];
        rw = getRuleRow[rInt];
        If[rw === $Failed,
          AppendTo[missingRaised, toStr[rInt]],
          If[!TrueQ[cVal === 0],
            AppendTo[usedRaisedInts, rInt];
            AppendTo[outTerms, {cVal, rInt}]
          ]
        ],
        {term, terms}
      ];
      outTerms
    ],
    {i, nMI}
  ];
  If[missingRaised =!= {},
    failOut["Unreduced raised integrals at D0=" <> ToString[First[stepD0s]] <> ": " <> toStr[Take[DeleteDuplicates[missingRaised], UpTo[5]]]]
  ];
  usedRaisedInts = DeleteDuplicates[usedRaisedInts];

  subUsedRows = AssociationMap[
    Function[rInt,
      With[{rw = getRuleRow[rInt], lbl = "D0=" <> ToString[First[stepD0s]]},
        Table[specializeExprForD[rw[[j]], lbl], {j, nMI}]
      ]
    ],
    usedRaisedInts
  ];

  lMatSub = Table[
    Module[{acc = ConstantArray[0, nMI], cVal, rInt, sr},
      Do[
        cVal = pair[[1]]; rInt = pair[[2]];
        sr = subUsedRows[rInt];
        Do[
          If[!TrueQ[sr[[j]] === 0],
            acc[[j]] = If[TrueQ[acc[[j]] === 0], cVal * sr[[j]], acc[[j]] + cVal * sr[[j]]]
          ],
          {j, nMI}
        ],
        {pair, parsedUTerms[[i]]}
      ];
      acc
    ],
    {i, nMI}
  ];

  pMatSub = If[sameBasis,
    pMatRaw,
    Table[specializeExprForD[pMatRaw[[i, j]], "D0=" <> ToString[First[stepD0s]]], {i, nMI}, {j, nMI}]
  ];
  extraProjSub = Table[
    specializeExprForD[extraProjRawRows[[c, j]], "D0=" <> ToString[baseD0]],
    {c, Length[extraCardTuples]}, {j, nMI}
  ];

  evalCellAtD0[subExpr_, exactLazyFn_, d0Val_Integer, ord_Integer] := Module[
    {dSub = {Symbol["TarasovSym`d"] -> (d0Val - 2 * Global`eps)}, sdTry, coeffs, certOk = True, exExact, sdEx},
    If[TrueQ[subExpr === 0], Return[0]];
    sdTry = Quiet[Check[Series[subExpr /. dSub, {Global`eps, 0, ord}], $Failed]];
    If[sdTry === $Failed || !FreeQ[sdTry, Indeterminate | ComplexInfinity | DirectedInfinity],
      certOk = False,
      If[FreeQ[subExpr, _?InexactNumberQ],
        Return[cleanSeriesToWP[sdTry, ord, wp]],
        coeffs = If[Head[sdTry] === SeriesData, sdTry[[3]], {sdTry}];
        certOk = AllTrue[coeffs, Function[c,
          NumericQ[c] && (ExactNumberQ[c] || (!TrueQ[c == 0] && TrueQ[Precision[c] >= wp + 20]))
        ]]
      ]
    ];
    If[TrueQ[certOk],
      Return[cleanSeriesToWP[sdTry, ord, wp]]
    ];
    exExact = Quiet[Check[(exactLazyFn[]) /. dSub, $Failed]];
    If[exExact === $Failed || !FreeQ[exExact, Indeterminate | ComplexInfinity | DirectedInfinity],
      failOut["Singular/non-Laurent rational coefficient at D0=" <> ToString[d0Val]]
    ];
    sdEx = Quiet[Check[Series[exExact, {Global`eps, 0, ord}], $Failed]];
    If[sdEx === $Failed || !FreeQ[sdEx, Indeterminate | ComplexInfinity | DirectedInfinity],
      failOut["Singular/non-Laurent rational coefficient at D0=" <> ToString[d0Val]]
    ];
    cleanSeriesToWP[sdEx, ord, wp]
  ];

  evalProjMatrixAtD0[d0Val_Integer, ord_Integer, preInv_:None] := Module[{rawP, pConvS, pConvInv, pProd},
    If[Length[extraCardTuples] == 0, Return[{}]];
    rawP = Table[
      With[{cc = c, jj = j},
        evalCellAtD0[extraProjSub[[cc, jj]], Function[Null, extraProjRawRows[[cc, jj]] /. dispMassExact], d0Val, ord]
      ],
      {c, Length[extraCardTuples]}, {j, nMI}
    ];
    If[!sameBasis,
      If[preInv =!= None,
        pConvInv = preInv,
        pConvS = Table[
          With[{ii = i, jj = j},
            evalCellAtD0[pMatSub[[ii, jj]], Function[Null, pMatRaw[[ii, jj]] /. dispMassExact], d0Val, ord]
          ],
          {i, nMI}, {j, nMI}
        ];
        pConvInv = invertBlockLowerTriangular[pConvS, cardMIs, ord];
        pProd = matMulSeries[pConvS, pConvInv, ord];
        If[checkSeriesIdentity[pConvS, pConvInv, 2, If[ord >= 8, pProd, Automatic]] >= 10^-200,
          failOut["Basis conversion matrix P failed inverse residual check at D0=" <> ToString[d0Val]]
        ];
      ];
      rawP = matMulSeries[rawP, pConvInv, ord];
    ];
    rawP
  ];

  While[!depthSufficient && escRound < 6,
    escRound++;
    stepInvMap = <||>;
    pStepInvMap = <||>;
    invResiduals = <||>;
    cumShiftMap = <||>;
    kShiftMap = <||>;
    targetProjMatMap = <||>;
    Module[{deficitMax = 0, stepUnderCovered = False},
      Do[
        Module[{lMatS, pStepS, pStepInv, pProdCheck, stepInv, prodCheck, resStep},
          lMatS = Table[
            With[{ii = i, jj = j},
              evalCellAtD0[
                lMatSub[[ii, jj]],
                Function[Null, Sum[pair[[1]] * (getRuleRow[pair[[2]]][[jj]] /. dispMassExact), {pair, parsedUTerms[[ii]]}]],
                stepD0,
                curOrd
              ]
            ],
            {i, nMI}, {j, nMI}
          ];
          If[!sameBasis,
            pStepS = Table[
              With[{ii = i, jj = j},
                evalCellAtD0[pMatSub[[ii, jj]], Function[Null, pMatRaw[[ii, jj]] /. dispMassExact], stepD0, curOrd]
              ],
              {i, nMI}, {j, nMI}
            ];
            pStepInv = invertBlockLowerTriangular[pStepS, cardMIs, curOrd];
            pProdCheck = matMulSeries[pStepS, pStepInv, curOrd];
            If[matrixMinExclusivePMax[pProdCheck] < 3,
              stepUnderCovered = True; deficitMax = Max[deficitMax, 12]; Break[]
            ];
            If[checkSeriesIdentity[pStepS, pStepInv, 2, If[curOrd >= 8, pProdCheck, Automatic]] >= 10^-200,
              failOut["Basis conversion matrix P failed inverse residual check at D0=" <> ToString[stepD0]]
            ];
            pStepInvMap[stepD0] = pStepInv;
            lMatS = matMulSeries[lMatS, pStepInv, curOrd];
          ];
          stepInv = invertBlockLowerTriangular[lMatS, cardMIs, curOrd];
          prodCheck = matMulSeries[lMatS, stepInv, curOrd];
          If[matrixMinExclusivePMax[prodCheck] < 3,
            stepUnderCovered = True;
            deficitMax = Max[deficitMax, 3 - matrixMinExclusivePMax[prodCheck] + 8];
            Break[]
          ];
          resStep = checkSeriesIdentity[lMatS, stepInv, 2, If[curOrd >= 8, prodCheck, Automatic]];
          If[!NumericQ[resStep] || !(resStep < 10^-200),
            addCheck["inverse_identity_residual_lt_1e_200_d" <> ToString[stepD0], False];
            failOut["Lowering matrix inverse residual >= 10^-200 at D0=" <> ToString[stepD0] <> ": " <> toStr[resStep]]
          ];
          stepInvMap[stepD0] = stepInv;
          invResiduals[ToString[stepD0]] = toStr[resStep];
        ],
        {stepD0, stepD0s}
      ];

      If[stepUnderCovered,
        curOrd = curOrd + Max[16, 2 * deficitMax + 10];
        Continue[]
      ];

      baseProjMat = evalProjMatrixAtD0[baseD0, curOrd, None];
      kProjBase = If[Length[extraCardTuples] > 0, matrixMaxPoleOrder[baseProjMat], 0];

      curCum = Table[
        If[i == j, SeriesData[Global`eps, 0, {SetPrecision[1, wp]}, 0, curOrd + 1, 1], 0],
        {i, nMI}, {j, nMI}
      ];
      Do[
        curCum = If[stepD0 == baseD0 + 2, stepInvMap[stepD0], matMulSeries[stepInvMap[stepD0], curCum, curOrd]];
        If[MemberQ[targetD0s, stepD0],
          cumShiftMap[stepD0] = curCum;
          Module[{kIndep = matrixMaxPoleOrder[curCum], pTd = {}, kComp = 0, kRowPlusProj = 0,
                  pPole = 0, reqCumPMax, minCumPMax, projCum},
            If[Length[extraCardTuples] > 0,
              pTd = evalProjMatrixAtD0[stepD0, curOrd, Lookup[pStepInvMap, stepD0, None]];
              targetProjMatMap[stepD0] = pTd;
              pPole = matrixMaxPoleOrder[pTd];
              projCum = matMulSeries[pTd, curCum, curOrd];
              kComp = matrixMaxPoleOrder[projCum];
              kRowPlusProj = Max[0, Flatten[Table[
                If[TrueQ[pTd[[c, i]] === 0], 0, seriesPoleOrder[pTd[[c, i]]] + matrixMaxPoleOrder[{curCum[[i]]}]],
                {c, Length[extraCardTuples]}, {i, nMI}
              ]]];
              If[matrixMinExclusivePMax[projCum] < targetMaxPow + 1 - minBasePowBound + 2,
                deficitMax = Max[deficitMax, (targetMaxPow + 1 - minBasePowBound + 2) - matrixMinExclusivePMax[projCum]]
              ];
              If[matrixMinExclusivePMax[pTd] < targetMaxPow + 1 - minBasePowBound + kIndep + 2,
                deficitMax = Max[deficitMax, (targetMaxPow + 1 - minBasePowBound + kIndep + 2) - matrixMinExclusivePMax[pTd]]
              ];
            ];
            kShiftMap[ToString[stepD0]] = Max[kIndep, kComp, kRowPlusProj, kProjBase];
            reqCumPMax = targetMaxPow + 1 - minBasePowBound + pPole + 2;
            minCumPMax = matrixMinExclusivePMax[curCum];
            If[minCumPMax < reqCumPMax,
              deficitMax = Max[deficitMax, reqCumPMax - minCumPMax]
            ];
          ];
        ];
      , {stepD0, stepD0s}];

      If[Length[extraCardTuples] > 0,
        Module[{estBasePow = If[mode === "apply", applyBaseMaxPow, targetMaxPow + Max[Append[Values[kShiftMap], 0]]],
                reqBasePMax},
          reqBasePMax = Max[targetMaxPow, estBasePow - kProjBase] + 1 - minBasePowBound + 2;
          If[matrixMinExclusivePMax[baseProjMat] < reqBasePMax,
            deficitMax = Max[deficitMax, reqBasePMax - matrixMinExclusivePMax[baseProjMat]]
          ];
        ]
      ];

      If[deficitMax > 0,
        curOrd = curOrd + Max[16, 2 * deficitMax + 10],
        depthSufficient = True
      ];
    ];
  ];

  If[!depthSufficient,
    failOut["Auto-escalation of matrix_series_depth did not reach required SeriesData cutoff after " <> ToString[escRound] <> " rounds"]
  ];

  addCheck["kira_basis_convertible_to_ordered_masters", True];
  Do[
    addCheck["inverse_identity_residual_lt_1e_200_d" <> ToString[stepD0], True],
    {stepD0, stepD0s}
  ];
  addCheck["all_tarasov_raised_integrals_reduced", True];
  addCheck["cumulative_shift_series_cutoff_sufficient", True];

  wlsHash = If[StringLength[wlsHash] == 64, wlsHash, fileSha256[selfWlsPath]];
  kiraHash = If[StringLength[kiraHash] == 64, kiraHash, fileSha256[kiraRulesPath]];
  uHash = If[StringLength[uHash] == 64, uHash, fileSha256[uTermsPath]];

  <|
    "from_cache" -> False,
    "cumulative_shift_matrices" -> cumShiftMap,
    "target_projection_matrices" -> targetProjMatMap,
    "base_projection_matrix" -> baseProjMat,
    "k_shift_base_projection" -> kProjBase,
    "k_shift_by_target_d0" -> kShiftMap,
    "inverse_residuals_by_step_d0" -> invResiduals,
    "matrix_series_depth" -> curOrd,
    "cache_fingerprint" -> makeCacheFingerprint[curOrd, wlsHash, kiraHash, uHash],
    "elapsed" -> N[AbsoluteTime[] - tMat0]
  |>
];

persistMatrixCacheAtomically[matBundle_Association, targetPath_String: matCachePath] := Module[{cacheDir, tmpPath, payload},
  If[StringLength[targetPath] == 0, Return[Null]];
  cacheDir = DirectoryName[targetPath];
  If[StringQ[cacheDir] && StringLength[cacheDir] > 0 && !DirectoryQ[cacheDir],
    CreateDirectory[cacheDir, CreateIntermediateDirectories -> True]
  ];
  payload = <|
    "passed" -> True,
    "family_id" -> famId,
    "kira_topology" -> kiraTopo,
    "ordered_masters" -> orderedMasterTuples,
    "projected_card_masters" -> projCardTuples,
    "working_precision" -> wp,
    "matrix_series_depth" -> matBundle["matrix_series_depth"],
    "cache_fingerprint" -> matBundle["cache_fingerprint"],
    "cumulative_shift_matrices" -> matBundle["cumulative_shift_matrices"],
    "target_projection_matrices" -> matBundle["target_projection_matrices"],
    "base_projection_matrix" -> matBundle["base_projection_matrix"],
    "k_shift_base_projection" -> matBundle["k_shift_base_projection"],
    "k_shift_by_target_d0" -> matBundle["k_shift_by_target_d0"],
    "inverse_residuals_by_step_d0" -> matBundle["inverse_residuals_by_step_d0"]
  |>;
  tmpPath = targetPath <> ".tmp." <> ToString[$ProcessID];
  Check[Put[payload, tmpPath]; RenameFile[tmpPath, targetPath, OverwriteTarget -> True],
    failOut["Failed to publish Tarasov matrix cache: " <> targetPath]];
];

CheckAbort[
  baseValidated = If[mode === "apply", loadValidatedBaseValues[], <||>];
  minBasePowIn = If[mode === "apply", baseValidated["min_base_pow"], -2 * loopOrder];
  applyBasePowIn = If[mode === "apply", baseValidated["base_max_pow"], targetMaxPow + 4];

  matBundle = buildOrLoadShiftMatrices[minBasePowIn, applyBasePowIn];
  cumMatrices = matBundle["cumulative_shift_matrices"];
  targProjMatrices = matBundle["target_projection_matrices"];
  baseProjMatrix = matBundle["base_projection_matrix"];
  kProjBase = matBundle["k_shift_base_projection"];
  kShiftByD0 = matBundle["k_shift_by_target_d0"];
  invResiduals = matBundle["inverse_residuals_by_step_d0"];
  effSeriesDepth = matBundle["matrix_series_depth"];
  cacheFp = matBundle["cache_fingerprint"];
  maxKShift = Max[Append[Values[kShiftByD0], kProjBase]];

  report["family_id"] = famId;
  report["kira_topology"] = kiraTopo;
  report["loop_order"] = loopOrder;
  report["master_count"] = nMI;
  report["working_precision"] = wp;
  report["matrix_series_depth"] = effSeriesDepth;
  report["base_d0"] = baseD0;
  report["target_d0s"] = targetD0s;
  report["k_shift_by_target_d0"] = kShiftByD0;
  report["k_shift_base_projection"] = kProjBase;
  report["max_k_shift"] = maxKShift;
  report["recommended_base_eps_order"] = 2 * loopOrder + targetMaxPow + maxKShift;
  report["inverse_residuals_by_step_d0"] = invResiduals;
  report["matrix_inversion_seconds"] = matBundle["elapsed"];
  report["cache_fingerprint"] = cacheFp;

  If[mode === "k_shift_only",
    report["mode"] = "k_shift_only";
    report["passed"] = (Length[report["checks"]] > 0) && AllTrue[report["checks"], TrueQ[#["passed"]] &];
    If[TrueQ[report["passed"]],
      persistMatrixCacheAtomically[matBundle];
      report["matrices_cache_sha256"] = fileSha256[matCachePath];
      report["outputs_sha256"] = <|matCachePath -> report["matrices_cache_sha256"]|>;
    ];
    report["elapsed_seconds"] = N[AbsoluteTime[] - tsStart];
    writeAllReports[report];
    Exit[If[TrueQ[report["passed"]], 0, 2]];
  ];

  (* Apply mode *)
  tApply0 = AbsoluteTime[];
  vecBase = baseValidated["vec_base"];
  baseMaxPow = baseValidated["base_max_pow"];
  basePrecGoal = baseValidated["base_prec_goal"];
  outPrecGoal = Lookup[req, "output_precision_goal", basePrecGoal];
  If[!NumericQ[outPrecGoal] || !TrueQ[outPrecGoal > 0], outPrecGoal = basePrecGoal];
  outPrecGoal = Round[outPrecGoal];
  If[outPrecGoal > basePrecGoal, failOut["Requested output precision exceeds certified base precision"]];

  If[Length[extraCardTuples] > 0 && baseMaxPow < targetMaxPow + kProjBase,
    addCheck["base_eps_depth_covers_d" <> ToString[baseD0] <> "_projection", False];
    failOut[
      "Base max_laurent_pow=" <> ToString[baseMaxPow] <>
      " < required " <> ToString[targetMaxPow + kProjBase] <>
      " for D0=" <> ToString[baseD0] <> " card-master projection"
    ]
  ];
  Do[
    Module[{ks = kShiftByD0[ToString[td]]},
      addCheck["base_eps_depth_covers_d" <> ToString[td], baseMaxPow >= targetMaxPow + ks];
      If[baseMaxPow < targetMaxPow + ks,
        failOut["Base max_laurent_pow=" <> ToString[baseMaxPow] <> " < required " <> ToString[targetMaxPow + ks] <> " for D0=" <> ToString[td]]
      ];
    ],
    {td, targetD0s}
  ];

  (* Evaluate projected extra card masters from UN-TRUNCATED SeriesData vector, then strictNormalSeries! *)
  projectExtraAtD0[vecSeries_List, pMat_List, d0Int_Integer, maxPowOut_Integer] := Module[
    {extraAssoc = <||>, accSer, prodTerm, valOut},
    Do[
      accSer = 0;
      Do[
        If[!TrueQ[pMat[[cIdx, j]] === 0],
          prodTerm = pMat[[cIdx, j]] * vecSeries[[j]];
          accSer = If[TrueQ[accSer === 0], prodTerm, accSer + prodTerm];
        ],
        {j, nMI}
      ];
      valOut = strictNormalSeries[
        accSer,
        maxPowOut,
        "d" <> ToString[d0Int] <> "_extra_card_" <> ToString[cIdx]
      ];
      extraAssoc[extraCardTuples[[cIdx]]] = valOut,
      {cIdx, Length[extraCardTuples]}
    ];
    extraAssoc
  ];

  assembleExportRules[indepNormVec_List, extraNormAssoc_Association] := Module[
    {rulesList = {}, exprMap = <||>, val},
    Do[
      val = If[KeyExistsQ[indepPosAssoc, ct],
        indepNormVec[[indepPosAssoc[ct]]],
        extraNormAssoc[ct]
      ];
      exprMap[ct] = val;
      AppendTo[rulesList, CanonInt[famId, ct] -> val],
      {ct, effExportTuples}
    ];
    <|"rules" -> rulesList, "map" -> exprMap|>
  ];

  exportedExprMapByD0 = <||>;
  shiftedFilesByD0 = <||>;
  exportedPrecisionByD0 = <||>;
  actualMinPrecisionByD0 = <||>;
  exportPrecision[rules_, dim_] := Module[{parts, minSurvPrec},
    parts = Flatten[Cases[Last /@ rules, x_?InexactNumberQ :> {Re[x], Im[x]}, Infinity]];
    minSurvPrec = Min[Map[If[TrueQ[# == 0], Accuracy[#], Max[Precision[#], Accuracy[#]]] &, parts]];
    actualMinPrecisionByD0[ToString[dim]] = If[minSurvPrec === Infinity, "Infinity", minSurvPrec];
    If[!TrueQ[minSurvPrec >= outPrecGoal - 10^-6], failOut["Exported MI literal below output precision goal"]];
    If[minSurvPrec === Infinity, basePrecGoal, Min[basePrecGoal, Max[outPrecGoal, Floor[minSurvPrec]]]]
  ];

  identityField[dim_] := Module[{nid = Lookup[Lookup[req, "numeric_identity_by_d0", <||>],
      ToString[dim], Lookup[req, "numeric_identity", ""]]},
    If[StringQ[nid] && StringLength[nid] > 0, <|"numeric_identity" -> nid|>, <||>]
  ];

  (* Base dimension projection onto effExportTuples *)
  baseOutMaxPow = baseMaxPow - kProjBase;
  baseIndepNorm = Table[
    strictNormalSeries[vecBase[[i]], baseOutMaxPow, "d" <> ToString[baseD0] <> "_indep_" <> ToString[i]],
    {i, nMI}
  ];
  baseExtraNormAssoc = If[Length[extraCardTuples] > 0,
    projectExtraAtD0[vecBase, baseProjMatrix, baseD0, baseOutMaxPow],
    <||>
  ];
  baseExportBundle = assembleExportRules[baseIndepNorm, baseExtraNormAssoc];
  exportedExprMapByD0[baseD0] = baseExportBundle["map"];

  If[effExportTuples =!= orderedMasterTuples,
    Module[{outFBase = FileNameJoin[{outDir, "shifted_values_d" <> ToString[baseD0] <> ".wl"}], tmpBase},
      tmpBase = outFBase <> ".tmp." <> ToString[$ProcessID];
      exportedPrecisionByD0[ToString[baseD0]] = exportPrecision[baseExportBundle["rules"], baseD0];
      Put[Join[identityField[baseD0], <|
        "family_id" -> famId,
        "kira_topology" -> kiraTopo,
        "d0" -> baseD0,
        "derived_from_d0" -> baseD0,
        "projected_from_independent_masters" -> True,
        "loop_order" -> loopOrder,
        "precision_goal" -> exportedPrecisionByD0[ToString[baseD0]],
        "max_laurent_pow" -> baseOutMaxPow,
        "ordered_masters" -> effExportTuples,
        "canonical_rules" -> baseExportBundle["rules"]
      |>], tmpBase];
      RenameFile[tmpBase, outFBase, OverwriteTarget -> True];
      shiftedFilesByD0[ToString[baseD0]] = outFBase;
    ]
  ];

  (* Target dimension shifts & projections (multiply BEFORE truncating to targetMaxPow!) *)
  Do[
    Module[{steps = Quotient[td - baseD0, 2], pref, tMat = cumMatrices[td],
            fullPredVecSer, predVecNorm, extraNormAssoc = <||>, expBundle, outF, tmpF, accRow, termP},
      pref = SetPrecision[((-Pi)^loopOrder)^steps, wp];
      fullPredVecSer = Table[
        accRow = 0;
        Do[
          If[!TrueQ[tMat[[i, j]] === 0],
            termP = (pref * tMat[[i, j]]) * vecBase[[j]];
            accRow = If[TrueQ[accRow === 0], termP, accRow + termP];
          ],
          {j, nMI}
        ];
        accRow,
        {i, nMI}
      ];
      predVecNorm = Table[
        strictNormalSeries[fullPredVecSer[[i]], targetMaxPow, "d" <> ToString[td] <> "_indep_" <> ToString[i]],
        {i, nMI}
      ];
      If[Length[extraCardTuples] > 0,
        extraNormAssoc = projectExtraAtD0[fullPredVecSer, targProjMatrices[td], td, targetMaxPow];
      ];
      expBundle = assembleExportRules[predVecNorm, extraNormAssoc];
      exportedExprMapByD0[td] = expBundle["map"];
      outF = FileNameJoin[{outDir, "shifted_values_d" <> ToString[td] <> ".wl"}];
      tmpF = outF <> ".tmp." <> ToString[$ProcessID];
      exportedPrecisionByD0[ToString[td]] = exportPrecision[expBundle["rules"], td];
      Put[Join[identityField[td], <|
        "family_id" -> famId,
        "kira_topology" -> kiraTopo,
        "d0" -> td,
        "derived_from_d0" -> baseD0,
        "loop_order" -> loopOrder,
        "precision_goal" -> exportedPrecisionByD0[ToString[td]],
        "max_laurent_pow" -> targetMaxPow,
        "ordered_masters" -> effExportTuples,
        "canonical_rules" -> expBundle["rules"]
      |>], tmpF];
      RenameFile[tmpF, outF, OverwriteTarget -> True];
      shiftedFilesByD0[ToString[td]] = outF;
    ],
    {td, targetD0s}
  ];
  addCheck["all_shifted_and_projected_series_cutoffs_verified", True];
  tApplyElapsed = N[AbsoluteTime[] - tApply0];

  (* Unchopped post-hoc blind reference comparison on effExportTuples (projCardTuples) *)
  compareAgainstRef[exprMap_Association, maxCmpPow_Integer, refPath_String, dLabel_String, capDigits_] := Module[
    {refRaw, refAssoc = <||>, pows = Range[-2 * loopOrder, maxCmpPow], allDig = {}, perOrder = <||>,
     worstList = {}, missing = {}, nExp = Length[effExportTuples], mKey, gotE, refE, sdsRef,
     scaleMag, gotC, refC, diff, mag, dig, refHashes, refKeys, expRefSha},
    If[!StringQ[refPath] || StringLength[StringTrim[refPath]] == 0,
      Return[<|"compared" -> False|>]
    ];
    refHashes = Lookup[req, "reference_bc_sha256_by_d0", <||>];
    refKeys = Join[{dLabel, StringReplace[ToLowerCase[dLabel], "d" -> ""]},
      If[ToLowerCase[dLabel] === "d" <> ToString[baseD0], {"base"}, {}],
      Keys[Select[Lookup[req, "reference_bc_by_d0", <||>], # === refPath &]]];
    expRefSha = SelectFirst[Lookup[refHashes, refKeys, ""], StringQ[#] && StringTrim[#] =!= "" &, ""];
    verifyInputFileHash[refPath, expRefSha, dLabel <> " reference file"];
    If[!FileExistsQ[refPath],
      addCheck[ToLowerCase[dLabel] <> "_reference_file_exists", False];
      failOut["Missing requested reference file for " <> dLabel <> ": " <> refPath]
    ];
    refRaw = loadIsolatedWL[refPath];
    If[refRaw === $Failed,
      failOut["Failed to load reference file for " <> dLabel <> ": " <> refPath]
    ];
    If[AssociationQ[refRaw] && KeyExistsQ[refRaw, "canonical_rules"], refRaw = refRaw["canonical_rules"]];
    If[!ListQ[refRaw], refRaw = {refRaw}];
    Do[
      If[MatchQ[item, _Equal | _Rule | _RuleDelayed],
        Module[{lhs = canonIntegralExpr[First[item], False], rhs = canonIntegralExpr[Last[item], False]},
          If[Head[lhs] === Global`dsInt, refAssoc[lhs] = rhs];
        ]
      ],
      {item, Flatten[refRaw]}
    ];
    If[!FreeQ[Values[refAssoc], _?MachineNumberQ],
      addCheck[ToLowerCase[dLabel] <> "_reference_not_machine_precision", False];
      failOut["Reference file contains MachinePrecision numbers for " <> dLabel <> ": " <> refPath]
    ];
    Do[perOrder[ToString[pw]] = {}, {pw, pows}];

    Do[
      mKey = Global`dsInt @@ ct;
      If[!KeyExistsQ[refAssoc, mKey],
        AppendTo[missing, toStr[ct]]; Continue[]
      ];
      gotE = exprMap[ct];
      refE = refAssoc[mKey];
      If[!FreeQ[refE, Indeterminate | ComplexInfinity | DirectedInfinity] || findFreeSyms[refE] =!= {},
        failOut["Invalid symbolic/non-finite entry in reference file for " <> dLabel <> " master " <> toStr[ct]]
      ];
      sdsRef = Cases[refE, _SeriesData, {0, Infinity}];
      Do[
        If[sd[[5]] < (maxCmpPow + 1) * sd[[6]],
          failOut["Reference SeriesData under-covers comparison order for " <> dLabel <> " master " <> toStr[ct]]
        ],
        {sd, sdsRef}
      ];
      scaleMag = Max[10^-300, Max[Table[Abs[SetPrecision[SeriesCoefficient[refE, {Global`eps, 0, p}], 110]], {p, pows}]]];
      Do[
        gotC = SetPrecision[SeriesCoefficient[gotE, {Global`eps, 0, pw}], 110];
        refC = SetPrecision[SeriesCoefficient[refE, {Global`eps, 0, pw}], 110];
        diff = Abs[gotC - refC];
        mag = Max[Abs[refC], Abs[gotC]];
        dig = Which[
          mag < scaleMag * 10^-60,
            If[diff == 0, N[capDigits], N[Min[capDigits, Max[0.0, -Log10[diff / scaleMag]]]]],
          diff == 0, N[capDigits],
          True, N[Min[capDigits, Max[0.0, -Log10[diff / mag]]]]
        ];
        AppendTo[allDig, dig];
        perOrder[ToString[pw]] = Append[perOrder[ToString[pw]], dig];
        AppendTo[worstList, <|"master_indices" -> ct, "eps_pow" -> pw, "digits" -> dig|>];
      , {pw, pows}];
    , {ct, effExportTuples}];

    <|
      "compared" -> True,
      "d0" -> dLabel,
      "reference_path" -> refPath,
      "compared_orders" -> pows,
      "compared_master_count" -> nExp - Length[missing],
      "missing_in_reference" -> missing,
      "min_digits_overall" -> If[allDig === {}, 0.0, N[Min[allDig]]],
      "median_digits_overall" -> If[allDig === {}, 0.0, N[Median[allDig]]],
      "per_order_min_digits" -> Association[Table[
        k -> If[perOrder[k] === {}, 0.0, N[Min[perOrder[k]]]],
        {k, Keys[perOrder]}
      ]],
      "worst_entries" -> Take[SortBy[worstList, #["digits"] &], UpTo[10]]
    |>
  ];

  refMapReq = Lookup[req, "reference_bc_by_d0", <||>];
  comparisons = <||>;
  If[AssociationQ[refMapReq],
    If[KeyExistsQ[refMapReq, ToString[baseD0]] && StringQ[refMapReq[ToString[baseD0]]] && StringLength[StringTrim[refMapReq[ToString[baseD0]]]] > 0,
      Module[{cmpBase = compareAgainstRef[exportedExprMapByD0[baseD0], Min[targetMaxPow, baseOutMaxPow], refMapReq[ToString[baseD0]], "D" <> ToString[baseD0], 70]},
        comparisons["D" <> ToString[baseD0]] = cmpBase;
        If[TrueQ[cmpBase["compared"]],
          addCheck["d" <> ToString[baseD0] <> "_ref_all_masters_compared", cmpBase["missing_in_reference"] === {}];
          addCheck["d" <> ToString[baseD0] <> "_ref_min_digits_ge_45", TrueQ[cmpBase["min_digits_overall"] >= 45.0]];
        ];
      ]
    ];
    Do[
      If[KeyExistsQ[refMapReq, ToString[td]] && StringQ[refMapReq[ToString[td]]] && StringLength[StringTrim[refMapReq[ToString[td]]]] > 0,
        Module[{cmp = compareAgainstRef[exportedExprMapByD0[td], targetMaxPow, refMapReq[ToString[td]], "D" <> ToString[td], 70]},
          comparisons["D" <> ToString[td]] = cmp;
          If[TrueQ[cmp["compared"]],
            addCheck["d" <> ToString[td] <> "_shift_all_masters_compared", cmp["missing_in_reference"] === {}];
            addCheck["d" <> ToString[td] <> "_shift_min_digits_ge_45", TrueQ[cmp["min_digits_overall"] >= 45.0]];
          ];
        ]
      ],
      {td, targetD0s}
    ];
  ];

  report["mode"] = "apply";
  report["output_precision_goal"] = outPrecGoal;
  report["actual_min_precision_by_d0"] = actualMinPrecisionByD0;
  report["exported_precision_goal_by_d0"] = exportedPrecisionByD0;
  report["base_input_precision_goal"] = basePrecGoal;
  report["base_input_max_laurent_pow"] = baseMaxPow;
  report["apply_shift_seconds"] = tApplyElapsed;
  report["shifted_files_sha256_by_d0"] = Map[fileSha256, shiftedFilesByD0];
  report["outputs_sha256"] = AssociationMap[fileSha256, Values[shiftedFilesByD0]];
  report["shifted_files_by_d0"] = shiftedFilesByD0;
  report["shifted_values_by_d0"] = shiftedFilesByD0;
  report["blind_comparisons"] = comparisons;
  report["passed"] = (Length[report["checks"]] > 0) && AllTrue[report["checks"], TrueQ[#["passed"]] &];
  If[TrueQ[report["passed"]] && !TrueQ[matBundle["from_cache"]],
    rebuiltMatPath = Lookup[req, "apply_rebuilt_matrices_wl_path",
      FileNameJoin[{outDir, "rebuilt_tarasov_matrices_d" <> ToString[effSeriesDepth] <> ".wl"}]];
    If[!StringQ[rebuiltMatPath] || FileNameSplit[DirectoryName[ExpandFileName[rebuiltMatPath]]] =!= FileNameSplit[ExpandFileName[outDir]] ||
       ExpandFileName[rebuiltMatPath] === ExpandFileName[matCachePath],
      failOut["Invalid apply-scoped rebuilt matrix path"]];
    persistMatrixCacheAtomically[matBundle, rebuiltMatPath];
    report["rebuilt_matrices_cache_wl_path"] = rebuiltMatPath;
    report["rebuilt_matrices_cache_sha256"] = fileSha256[rebuiltMatPath];
  ];
  report["matrices_cache_sha256"] = fileSha256[matCachePath];
  report["elapsed_seconds"] = N[AbsoluteTime[] - tsStart];
  writeAllReports[report];
  Exit[If[TrueQ[report["passed"]], 0, 2]];
  ,
  failOut["Tarasov generic dimension-shift script aborted unexpectedly."]
];
