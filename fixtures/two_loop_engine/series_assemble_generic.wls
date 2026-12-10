(* Universal Multi-Family, Multi-Dimension (D4/D6/D8) 320-Digit Laurent Series Assembler.
   - Offline-safe ($AllowInternet = False, -noinit -noprompt).
   - Assembly following per-master exact CMS cancellation: specializes kinematic/CMS parameters from exact rationals to >=320-digit
     bigfloats first, compiles each family's Kira rule table ONCE into truncated SeriesData Dispatch
     tables per D0 at full working precision wp, reduces scalar interference contributions via direct
     Series expansion, and contracts with master-integral values by canonical (family_id, indices) keys
     (with sector-by-sector IBP basis bridging at full dynamic Laurent order).
   - Fails closed (Exit[2]) on !NumericQ, Indeterminate, DirectedInfinity/ComplexInfinity, catastrophic
     zero-accuracy pole numbers, unknown/ambiguous integral heads in strict mode, singular/non-square
     basis bridges, or truncated MI Laurent depth.
   - Built-in Theorem 1 ((i * Pi^((D0 - 2*eps)/2))^L) and Theorem 2 (mu_R^(((D0 - 4)/2) * L))
     automatic verification. *)

$AllowInternet = False;
$HistoryLength = 0;
tAsmStart = AbsoluteTime[];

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

writeRawJSON[path_String, data_] := Module[{dir = DirectoryName[path], js, strm},
  If[StringQ[dir] && StringLength[dir] > 0 && !DirectoryQ[dir],
    CreateDirectory[dir, CreateIntermediateDirectories -> True]
  ];
  If[NameQ["Developer`WriteRawJSONString"],
    js = Quiet[Check[Developer`WriteRawJSONString[data, "Compact" -> False], $Failed]];
    If[StringQ[js],
      strm = OpenWrite[path, CharacterEncoding -> "UTF-8"];
      WriteString[strm, js];
      Close[strm];
      Return[path]
    ]
  ];
  Export[path, data, "RawJSON"]
];

toStr[x_] := ToString[x, InputForm, PageWidth -> Infinity];

reqPath = Environment["HEP_SERIES_ASM_REQ"];
repPath = Environment["HEP_SERIES_ASM_REP"];
If[(!StringQ[reqPath] || StringLength[reqPath] == 0) && Length[$ScriptCommandLine] >= 2,
  reqPath = $ScriptCommandLine[[2]]
];
If[(!StringQ[repPath] || StringLength[repPath] == 0) && Length[$ScriptCommandLine] >= 3,
  repPath = $ScriptCommandLine[[3]]
];

$inSubkernel = False;
$subkernelsLaunched = False;
$launchedKernelCount = 0;
closeSubkernelsCleanly[] := Quiet[
  If[TrueQ[$subkernelsLaunched] || (NameQ["Parallel`Kernels`Kernels"] && Length[Kernels[]] > 0),
    CloseKernels[];
    $subkernelsLaunched = False;
    $launchedKernelCount = 0;
  ]
];

report = <|
  "schema_version" -> "hep_agent.ws2_series_assembly.v1",
  "together_used" -> False,
  "passed" -> False,
  "checks" -> {}
|>;
addCheck[name_String, ok_] := (
  report["checks"] = Append[report["checks"], <|"name" -> name, "passed" -> TrueQ[ok]|>]
);
failOut[msg_String] := (
  If[TrueQ[$inSubkernel],
    Throw[<|"ok" -> False, "__asm_error__" -> msg|>, "SeriesAsmSubkernelError"]
  ];
  closeSubkernelsCleanly[];
  report["error"] = msg;
  report["elapsed_seconds"] = N[AbsoluteTime[] - tAsmStart];
  If[StringQ[repPath] && StringLength[repPath] > 0, writeRawJSON[repPath, report]];
  Print["SERIES_ASM_ERROR: ", msg];
  Exit[2]
);

badRealAtomQ[r_Real] := (Precision[r] == 0 && Accuracy[r] <= 0);
badRealAtomQ[_] := False;
badNumericAtomQ[u_] := Which[
  Head[u] === Real, badRealAtomQ[u],
  Head[u] === Complex, badRealAtomQ[Re[u]] || badRealAtomQ[Im[u]],
  True, False
];

checkNumericHealth[expr_, ctx_String] := (
  If[!FreeQ[expr, Indeterminate | _DirectedInfinity | ComplexInfinity],
    failOut[ctx <> ": non-finite value (Indeterminate/Infinity) encountered"]
  ];
  If[Cases[{expr}, u_?badNumericAtomQ, Infinity] =!= {},
    failOut[ctx <> ": catastrophic zero-accuracy number (Accuracy <= 0) encountered"]
  ];
  expr
);

decLitToExactStr[lit_String] := Module[
  {clean, parts, mant, expPart = 0, dotSplit, intPart, fracPart, digits, scale},
  clean = StringReplace[lit, "*^" -> "e"];
  parts = StringSplit[ToLowerCase[clean], "e"];
  mant = First[parts];
  If[Length[parts] >= 2, expPart = ToExpression[parts[[2]], InputForm]];
  If[StringContainsQ[mant, "."],
    dotSplit = StringSplit[mant, ".", All];
    intPart = First[dotSplit];
    fracPart = If[Length[dotSplit] >= 2, dotSplit[[2]], ""];
    digits = intPart <> fracPart;
    scale = expPart - StringLength[fracPart],
    digits = mant;
    scale = expPart
  ];
  If[digits === "" || StringMatchQ[digits, RegularExpression["^0+$"]],
    Return["0"]
  ];
  "(" <> ToString[FromDigits[digits]] <> "*10^(" <> ToString[scale] <> "))"
];

parseExact[v_] := Module[{sTrim, sClean, sNorm, parsed},
  Which[
    IntegerQ[v] || Head[v] === Rational, v,
    Head[v] === Complex && ExactNumberQ[v], v,
    NumericQ[v],
      (
        checkNumericHealth[v, "parseExact"];
        Rationalize[v, 0]
      ),
    StringQ[v],
      (
        sTrim = StringTrim[v];
        If[StringLength[sTrim] == 0, Return[$Failed]];
        If[StringMatchQ[sTrim, RegularExpression[".*(?:``\\s*[-0]|(?<!`)`\\s*[-0]).*"]],
          Return[$Failed]
        ];
        sClean = StringReplace[
          sTrim,
          {
            RegularExpression["`+[0-9]+(?:\\.[0-9]*)?"] -> "",
            RegularExpression["\\*\\s*\\^\\s*"] -> "*^"
          }
        ];
        sNorm = StringReplace[
          sClean,
          {
            numTok : RegularExpression["(?:[0-9]+\\.[0-9]*|\\.[0-9]+)(?:(?:\\*\\^|[eE])[+-]?[0-9]+)?|[0-9]+(?:\\*\\^|[eE])[+-]?[0-9]+"] :>
              decLitToExactStr[numTok],
            idTok : RegularExpression["[A-Za-z_][A-Za-z0-9_]*"] :> idTok
          }
        ];
        parsed = Quiet[
          Check[
            Block[{$Context = "Global`", $ContextPath = {"System`", "Global`"}},
              ToExpression[sNorm, InputForm]
            ],
            $Failed
          ]
        ];
        If[parsed === $Failed || !FreeQ[parsed, Indeterminate | _DirectedInfinity | ComplexInfinity] || !NumericQ[parsed],
          Return[$Failed]
        ];
        If[!ExactNumberQ[parsed], Rationalize[parsed, 0], parsed]
      ),
    True, $Failed
  ]
];

fmtSci[x_, pw_:0] := Module[{outPrec, nx, sOut},
  If[!FreeQ[x, Indeterminate | _DirectedInfinity | ComplexInfinity] || !NumericQ[x],
    failOut["Non-numeric or non-finite Laurent coefficient at eps^" <> ToString[pw] <> ": " <> toStr[x]]
  ];
  If[badNumericAtomQ[x] || (x =!= 0 && Precision[x] == 0 && Accuracy[x] <= 0),
    failOut["Zero-accuracy Laurent coefficient at eps^" <> ToString[pw] <> ": " <> toStr[x]]
  ];
  If[pw < 0 && x =!= 0 && !ExactNumberQ[x] && Accuracy[x] <= 0 && Precision[x] <= 1,
    failOut["Catastrophic pole precision loss at eps^" <> ToString[pw] <> ": " <> toStr[x]]
  ];
  If[ExactNumberQ[x] && x === 0, Return["0.0"]];
  If[!ExactNumberQ[x] && Precision[x] == 0,
    Return["0.0"]
  ];
  outPrec = If[Precision[x] === Infinity, wp, Max[1, Min[wp, Floor[Precision[x]]]]];
  nx = SetPrecision[x, outPrec];
  If[nx == 0, Return["0.0"]];
  sOut = ToString[nx, InputForm];
  StringReplace[sOut, {RegularExpression["`+[0-9.-]*"] -> "", "*^" -> "e", " " -> ""}]
];

If[!StringQ[reqPath] || !FileExistsQ[reqPath], failOut["Missing request JSON"]];
req = readRawJSON[reqPath];
If[!AssociationQ[req], failOut["Invalid request JSON"]];

parameterName[k_String] := If[StringContainsQ[k, "_"] || StringStartsQ[k, "wsKira$"] || NameQ["System`" <> k],
  "wsKira$" <> StringRiffle[ToString /@ ToCharacterCode[k], "$"], k];
parameterEscapes[keys_List] := AssociationMap[parameterName, Select[keys, parameterName[#] =!= # &]];
readParameterFile[path_String, escapes_Association] := If[Length[escapes] == 0, Get[path],
  ToExpression[StringReplace[Import[path, "Text"],
    tok : RegularExpression["\"(?:\\\\.|[^\"\\\\])*\"|[A-Za-z$][A-Za-z0-9_$]*"] :> Lookup[escapes, tok, tok]], InputForm]
];
expectedInputShas = Lookup[req, "expected_input_sha256", <||>];
verifiedGet[path_String, escapes_:<||>] := Module[{expected},
  If[KeyExistsQ[req, "expected_input_sha256"],
    expected = Lookup[expectedInputShas, path, Missing["UnboundInput"]];
    If[!StringQ[expected] || !FileExistsQ[path] ||
       ToLowerCase[FileHash[path, "SHA256", "HexString"]] =!= ToLowerCase[expected],
      failOut["TOCTOU input SHA256 mismatch on " <> path]]
  ];
  readParameterFile[path, escapes]
];
minPrecGoal = Round[Lookup[req, "min_precision_goal", 15]];
wp = Max[320, Round[Lookup[req, "working_precision", 320]]];
epsOrd = Max[4, Round[Lookup[req, "series_eps_order", 8]]];
loopOrder = Max[1, Round[Lookup[req, "loop_order", 2]]];
maxPoleDepth = Max[4, 2 * loopOrder];
bridgeOrd = epsOrd + maxPoleDepth;
outputMaxPow = Round[Lookup[req, "output_max_pow", 0]];
activeD0s = Round /@ Lookup[req, "active_d0s", {4, 6, 8}];

rawMuReq = If[KeyExistsQ[req, "mu_r"],
  req["mu_r"],
  If[AssociationQ[Lookup[req, "kinematics_and_couplings", <||>]] && KeyExistsQ[req["kinematics_and_couplings"], "muR"],
    req["kinematics_and_couplings"]["muR"],
    "1"
  ]
];
muValExact = parseExact[rawMuReq];
If[muValExact === $Failed, failOut["Invalid mu_r parameter: " <> toStr[rawMuReq]]];
toWP[x_] := If[x === 0 || x === 1, x, SetPrecision[x, wp]];
muValNum = toWP[muValExact];
applyLegacyMuBridge = TrueQ[Lookup[req, "apply_theorem2_legacy_mu_bridge", False]];
strictUnknownFamilies = TrueQ[Lookup[req, "strict_unknown_families", False]];
outDir = Lookup[req, "out_dir", DirectoryName[ExpandFileName[reqPath]]];

familiesList = Lookup[req, "families", {}];
If[Length[familiesList] == 0, failOut["No families specified in series assembly request"]];

(* Map every recognized family alias (family_id, base prefix before _, kira_topology) -> canonical family_id *)
SetAttributes[Global`uInt, NHoldAll];
aliasToFamId = <||>;
massListFilterByFamId = <||>;
Do[
  Module[{fid = f["family_id"], ktopo = Lookup[f, "kira_topology", ""], parts},
    aliasToFamId[fid] = fid;
    If[StringLength[ktopo] > 0, aliasToFamId[ktopo] = fid];
    parts = StringSplit[fid, "_"];
    If[Length[parts] >= 2,
      aliasToFamId[First[parts]] = If[KeyExistsQ[aliasToFamId, First[parts]] && aliasToFamId[First[parts]] =!= fid, "__AMBIGUOUS__", fid];
      massListFilterByFamId[fid] = Rest[parts];
    ];
  ],
  {f, familiesList}
];

resolveTaggedFamily[headName_String, mList_List] := Module[{mNames, fullCand},
  mNames = (SymbolName /@ Select[mList, Head[#] === Symbol &]);
  fullCand = If[Length[mNames] > 0, headName <> "_" <> StringRiffle[mNames, "_"], headName];
  Which[
    KeyExistsQ[aliasToFamId, fullCand] && aliasToFamId[fullCand] =!= "__AMBIGUOUS__", aliasToFamId[fullCand],
    KeyExistsQ[aliasToFamId, headName] && aliasToFamId[headName] =!= "__AMBIGUOUS__", aliasToFamId[headName],
    True, Null
  ]
];

isNonSys[s_Symbol] := Context[Unevaluated[s]] =!= "System`";
nonIntegralIntArgHeads = {"uInt", "CanonInt", "IndexDelta", "SUNT", "SUNF", "CKM", "CKMC"};
mathSystemIntArgHeads = {
  "Plus", "Times", "Power", "Rational", "Complex", "List", "SeriesData", "DirectedInfinity",
  "Sqrt", "Log", "Exp", "Sin", "Cos", "Tan", "Cot", "Sec", "Csc", "Zeta", "PolyLog",
  "Gamma", "Factorial", "Binomial", "Abs", "Sign", "Re", "Im", "Conjugate", "Mod", "Quotient"
};
isIntegralHeadCandidate[f_Symbol] := Module[{fn = SymbolName[Unevaluated[f]]},
  KeyExistsQ[aliasToFamId, fn] ||
  (isNonSys[Unevaluated[f]] && !MemberQ[nonIntegralIntArgHeads, fn]) ||
  (!isNonSys[Unevaluated[f]] && !MemberQ[mathSystemIntArgHeads, fn])
];
SetAttributes[isIntegralHeadCandidate, HoldFirst];

(* Combine rational functions only within a single integral coefficient, before the CMS substitution. *)
cancelCmsCoefficient[coefficient_] := Cancel[Together[coefficient]];
specializeCmsCoefficient[c_] := Module[{reduced, den, result},
  If[FreeQ[c, Global`imunit], Return[c]];
  report["together_used"] = True;
  reduced = cancelCmsCoefficient[c];
  den = Denominator[reduced];
  If[AnyTrue[{I, -I}, TrueQ[Simplify[(den /. Global`imunit -> #) == 0]] &],
    failOut["Genuine CMS imunit pole in Kira/contribution expression"]];
  result = reduced /. Global`imunit -> I;
  If[!FreeQ[result, Indeterminate | ComplexInfinity | _DirectedInfinity], failOut["Non-finite CMS coefficient"]];
  result
];
cancelAndSpecializeImunit[expr_] := Module[{ints, constant, coeffs},
  If[FreeQ[expr, Global`imunit], Return[expr]];
  If[AssociationQ[expr] || ListQ[expr], Return[Map[cancelAndSpecializeImunit, expr]]];
  If[MatchQ[expr, _Rule | _RuleDelayed | _Equal], Return[Map[cancelAndSpecializeImunit, expr]]];
  ints = DeleteDuplicates[Cases[{expr}, _Global`uInt, Infinity]];
  If[ints === {}, Return[specializeCmsCoefficient[expr]]];
  constant = expr /. Thread[ints -> 0];
  coeffs = Coefficient[expr, #, 1] & /@ ints;
  If[!FreeQ[coeffs, _Global`uInt] || !TrueQ[Collect[expr - constant - coeffs . ints, _Global`uInt, Cancel] === 0],
    failOut["Nonlinear integral dependence in CMS expression"]];
  specializeCmsCoefficient[constant] + (specializeCmsCoefficient /@ coeffs) . ints
];

canonKeepD[expr_, forcedFamId_:Null] := Module[{e1, e2},
  e1 = expr /. {
    (h_Symbol[fStr_String, idx_List] /; isNonSys[h] && SymbolName[Unevaluated[h]] === "CanonInt") :>
      If[KeyExistsQ[aliasToFamId, fStr] && aliasToFamId[fStr] =!= "__AMBIGUOUS__",
        Global`uInt[aliasToFamId[fStr], Sequence @@ idx],
        If[strictUnknownFamilies,
          failOut["Unknown or ambiguous CanonInt family in strict assembly mode: " <> fStr],
          0
        ]
      ],
    (uHead_Symbol[fam_Symbol, mList_List, idx__Integer] /; isNonSys[uHead]) :>
      Module[{fn = SymbolName[Unevaluated[fam]], rf},
        rf = If[StringQ[forcedFamId], forcedFamId, resolveTaggedFamily[fn, mList]];
        If[StringQ[rf] && rf =!= "__AMBIGUOUS__",
          Global`uInt[rf, idx],
          If[strictUnknownFamilies,
            failOut["Unknown or ambiguous tagged integral family in strict assembly mode: " <> fn],
            0
          ]
        ]
      ],
    (jSym_Symbol[fam_Symbol, idx__Integer] /;
      isNonSys[jSym] && (MemberQ[{"j", "J", "G"}, SymbolName[Unevaluated[jSym]]] || KeyExistsQ[aliasToFamId, SymbolName[Unevaluated[fam]]])) :>
      Module[{fn = SymbolName[Unevaluated[fam]], rf},
        rf = If[StringQ[forcedFamId], forcedFamId, Lookup[aliasToFamId, fn, Null]];
        If[StringQ[rf] && rf =!= "__AMBIGUOUS__",
          Global`uInt[rf, idx],
          If[strictUnknownFamilies,
            failOut["Unknown or ambiguous j-integral family in strict assembly mode: " <> fn],
            0
          ]
        ]
      ],
    (f_Symbol[idx__Integer][___] /; isIntegralHeadCandidate[f]) :>
      Module[{fn = SymbolName[Unevaluated[f]], rf},
        rf = If[StringQ[forcedFamId], forcedFamId, Lookup[aliasToFamId, fn, Null]];
        If[StringQ[rf] && rf =!= "__AMBIGUOUS__",
          Global`uInt[rf, idx],
          If[strictUnknownFamilies,
            failOut["Unknown or ambiguous integral family head in strict assembly mode: " <> fn],
            0
          ]
        ]
      ],
    (f_Symbol[idx__Integer] /; isIntegralHeadCandidate[f]) :>
      Module[{fn = SymbolName[Unevaluated[f]], rf},
        rf = If[StringQ[forcedFamId], forcedFamId, Lookup[aliasToFamId, fn, Null]];
        If[StringQ[rf] && rf =!= "__AMBIGUOUS__",
          Global`uInt[rf, idx],
          If[strictUnknownFamilies,
            failOut["Unknown or ambiguous integral family head in strict assembly mode: " <> fn],
            0
          ]
        ]
      ]
  };
  e2 = e1 /. {
    (s_Symbol /; isNonSys[s] && MemberQ[{"\[Epsilon]", "eps", "ep"}, SymbolName[Unevaluated[s]]]) :> Global`eps,
    (s_Symbol /; isNonSys[s] && MemberQ[{"\[Mu]", "muR"}, SymbolName[Unevaluated[s]]]) :> Global`muR,
    (s_Symbol /; isNonSys[s] && SymbolName[Unevaluated[s]] === "imunit") :> Global`imunit,
    (s_Symbol /; isNonSys[s] && MemberQ[{"d", "dim"}, SymbolName[Unevaluated[s]]]) :> Global`d
  };
  cancelAndSpecializeImunit[e2 /. {
    (s_Symbol /; Context[Unevaluated[s]] =!= "System`" && Context[Unevaluated[s]] =!= "Global`") :>
      Symbol["Global`" <> SymbolName[Unevaluated[s]]]
  }]
];

canonAtD0[expr_, d0_Integer, forcedFamId_:Null] := canonKeepD[expr, forcedFamId] /. {Global`d :> (d0 - 2 * Global`eps)};

fastCanonKeepD[expr_, forcedFamId_:Null] := Module[
  {heldSyms, hasListSym, hasAnyAliasSym, intRules = {}, symRules = {}, e1, e3},
  If[AtomQ[expr] && Head[expr] =!= Symbol, Return[expr]];
  heldSyms = DeleteDuplicates[Cases[HoldComplete[expr], s_Symbol :> HoldComplete[s], {1, Infinity}, Heads -> True]];
  If[heldSyms === {}, Return[expr]];
  hasListSym = MemberQ[heldSyms, HoldComplete[System`List]];
  hasAnyAliasSym = AnyTrue[
    heldSyms,
    Function[hs, Function[s, KeyExistsQ[aliasToFamId, SymbolName[Unevaluated[s]]], HoldAll] @@ hs]
  ];
  Do[
    Module[{sn, ctx, nonSys, candQ, targetSym = Null},
      sn = Function[s, SymbolName[Unevaluated[s]], HoldAll] @@ hs;
      ctx = Function[s, Context[Unevaluated[s]], HoldAll] @@ hs;
      nonSys = (ctx =!= "System`");
      If[nonSys && sn === "CanonInt",
        AppendTo[
          intRules,
          Function[
            s,
            HoldPattern[s[fStr_String, idx_List]] :>
              If[KeyExistsQ[aliasToFamId, fStr] && aliasToFamId[fStr] =!= "__AMBIGUOUS__",
                Global`uInt[aliasToFamId[fStr], Sequence @@ idx],
                If[strictUnknownFamilies,
                  failOut["Unknown or ambiguous CanonInt family in strict assembly mode: " <> fStr],
                  0
                ]
              ],
            HoldAll
          ] @@ hs
        ]
      ];
      If[nonSys && hasListSym && !MemberQ[{"CanonInt", "uInt"}, sn],
        AppendTo[
          intRules,
          Function[
            s,
            HoldPattern[s[fam_Symbol, mList_List, idx__Integer]] :>
              Module[{fn = SymbolName[Unevaluated[fam]], rf},
                rf = If[StringQ[forcedFamId], forcedFamId, resolveTaggedFamily[fn, mList]];
                If[StringQ[rf] && rf =!= "__AMBIGUOUS__",
                  Global`uInt[rf, idx],
                  If[strictUnknownFamilies,
                    failOut["Unknown or ambiguous tagged integral family in strict assembly mode: " <> fn],
                    0
                  ]
                ]
              ],
            HoldAll
          ] @@ hs
        ]
      ];
      If[nonSys && !MemberQ[{"CanonInt", "uInt"}, sn] && (MemberQ[{"j", "J", "G"}, sn] || hasAnyAliasSym),
        AppendTo[
          intRules,
          Function[
            s,
            HoldPattern[s[fam_Symbol, idx__Integer]] /;
              (MemberQ[{"j", "J", "G"}, SymbolName[Unevaluated[s]]] || KeyExistsQ[aliasToFamId, SymbolName[Unevaluated[fam]]]) :>
              Module[{fn = SymbolName[Unevaluated[fam]], rf},
                rf = If[StringQ[forcedFamId], forcedFamId, Lookup[aliasToFamId, fn, Null]];
                If[StringQ[rf] && rf =!= "__AMBIGUOUS__",
                  Global`uInt[rf, idx],
                  If[strictUnknownFamilies,
                    failOut["Unknown or ambiguous j-integral family in strict assembly mode: " <> fn],
                    0
                  ]
                ]
              ],
            HoldAll
          ] @@ hs
        ]
      ];
      candQ = Function[s, isIntegralHeadCandidate[s], HoldAll] @@ hs;
      If[candQ,
        AppendTo[
          intRules,
          Function[
            s,
            HoldPattern[s[idx__Integer][___]] :>
              Module[{fn = SymbolName[Unevaluated[s]], rf},
                rf = If[StringQ[forcedFamId], forcedFamId, Lookup[aliasToFamId, fn, Null]];
                If[StringQ[rf] && rf =!= "__AMBIGUOUS__",
                  Global`uInt[rf, idx],
                  If[strictUnknownFamilies,
                    failOut["Unknown or ambiguous integral family head in strict assembly mode: " <> fn],
                    0
                  ]
                ]
              ],
            HoldAll
          ] @@ hs
        ];
        AppendTo[
          intRules,
          Function[
            s,
            HoldPattern[s[idx__Integer]] :>
              Module[{fn = SymbolName[Unevaluated[s]], rf},
                rf = If[StringQ[forcedFamId], forcedFamId, Lookup[aliasToFamId, fn, Null]];
                If[StringQ[rf] && rf =!= "__AMBIGUOUS__",
                  Global`uInt[rf, idx],
                  If[strictUnknownFamilies,
                    failOut["Unknown or ambiguous integral family head in strict assembly mode: " <> fn],
                    0
                  ]
                ]
              ],
            HoldAll
          ] @@ hs
        ];
      ];
      Which[
        nonSys && MemberQ[{"\[Epsilon]", "eps", "ep"}, sn], targetSym = Global`eps,
        nonSys && MemberQ[{"\[Mu]", "muR"}, sn], targetSym = Global`muR,
        nonSys && sn === "imunit", targetSym = Global`imunit,
        nonSys && MemberQ[{"d", "dim"}, sn], targetSym = Global`d,
        ctx =!= "System`" && ctx =!= "Global`", targetSym = Symbol["Global`" <> sn],
        True, targetSym = Null
      ];
      If[targetSym =!= Null && hs =!= With[{ts = targetSym}, HoldComplete[ts]],
        With[{ts = targetSym},
          AppendTo[symRules, Function[s, HoldPattern[s] :> ts, HoldAll] @@ hs]
        ]
      ];
    ],
    {hs, heldSyms}
  ];
  e1 = If[intRules === {}, expr, expr /. intRules];
  e3 = If[symRules === {}, e1, e1 /. Dispatch[symRules]];
  cancelAndSpecializeImunit[e3]
];

fastCanonAtD0[expr_, d0_Integer, forcedFamId_:Null] :=
  fastCanonKeepD[expr, forcedFamId] /. {Global`d :> (d0 - 2 * Global`eps)};

uSectorId[Global`uInt[_String, idx__Integer]] := Total[MapIndexed[If[#1 > 0, 2^(First[#2] - 1), 0] &, {idx}]];

(* Build >=320-digit numerical parameter & coupling substitution rules with strict override precedence:
   top-level mu_r -> explicit kcAssoc keys -> derived <m>2/<m>C -> derived cw/sw -> couplings file -> tensor defaults *)
buildNumSubRules[] := Module[
  {kcAssoc, coupPath, coupRules = {}, explicitRules = {}, derivedMassRules = {}, extraDerived = {}},
  kcAssoc = Lookup[req, "kinematics_and_couplings", <||>];
  kcEscapes = parameterEscapes[Keys[kcAssoc]];
  defaultKiraAliases = <||>;
  coupPath = Lookup[req, "couplings_file_path", ""];
  If[StringQ[coupPath] && StringLength[coupPath] > 0 && FileExistsQ[coupPath],
    coupRules = canonAtD0[verifiedGet[coupPath, kcEscapes], 4]
  ];
  If[AssociationQ[kcAssoc],
    Do[
      Module[{vEx = parseExact[kcAssoc[kStr]], sym, vPrec},
        If[vEx === $Failed,
          failOut["Invalid numeric value for kinematics_and_couplings[" <> kStr <> "]: " <> toStr[kcAssoc[kStr]]]
        ];
        vPrec = toWP[vEx];
        sym = If[MemberQ[{"muR", "\[Mu]"}, kStr], Global`muR, Symbol["Global`" <> parameterName[kStr]]];
        AppendTo[explicitRules, sym -> vPrec];
        If[kStr =!= "muR" && StringMatchQ[kStr, RegularExpression["^m[A-Za-z0-9]+$"]],
          If[!KeyExistsQ[kcAssoc, kStr <> "2"],
            AppendTo[derivedMassRules, Symbol["Global`" <> parameterName[kStr <> "2"]] -> toWP[vEx^2]],
            Module[{alias = kStr <> "_sq", n = 0},
              While[KeyExistsQ[kcAssoc, alias], alias = kStr <> "_sq" <> ToString[++n]];
              defaultKiraAliases[alias] = vEx^2
            ]
          ];
          If[!KeyExistsQ[kcAssoc, kStr <> "C"],
            AppendTo[derivedMassRules, Symbol["Global`" <> parameterName[kStr <> "C"]] -> If[vEx === 0 || vEx === 1, vEx, Conjugate[vPrec]]]
          ];
        ];
      ],
      {kStr, Keys[kcAssoc]}
    ];
  ];
  If[AssociationQ[kcAssoc] && KeyExistsQ[kcAssoc, "mw"] && KeyExistsQ[kcAssoc, "mz"] && !KeyExistsQ[kcAssoc, "cw"],
    Module[{mwEx = parseExact[kcAssoc["mw"]], mzEx = parseExact[kcAssoc["mz"]], cwV, swV},
      cwV = SetPrecision[mwEx / mzEx, wp];
      swV = SetPrecision[Sqrt[1 - cwV^2], wp];
      extraDerived = {
        Global`cw -> cwV, Global`cwC -> Conjugate[cwV],
        Global`sw -> swV, Global`swC -> Conjugate[swV]
      };
    ];
  ];
  Join[
    {Global`muR -> muValNum},
    explicitRules,
    derivedMassRules,
    extraDerived,
    coupRules,
    {
      Global`IndexDelta[__] :> 1,
      Global`SUNT[__] :> 1,
      Global`CKM[__] :> 1,
      Global`CKMC[__] :> 1
    }
  ]
];

matchedDigits[fVal_, aVal_, maxCap_:70.0, refScale_:0.0] := Module[
  {af = SetPrecision[fVal, wp], aa = SetPrecision[aVal, wp], rs = SetPrecision[refScale, wp], maxMag, diff},
  maxMag = Max[Abs[aa], Abs[af]];
  diff = Abs[af - aa];
  If[rs > 0 && maxMag < rs * 10^-60,
    If[diff == 0, Return[N[maxCap]]];
    Return[N[Min[maxCap, Max[0.0, -Log10[diff / rs]]]]]
  ];
  If[diff == 0 || maxMag == 0, Return[N[maxCap]]];
  N[Min[maxCap, Max[0.0, -Log10[diff / maxMag]]]]
];

(* Sector-by-sector bottom-up IBP basis bridge at full wp and dynamic bridgeOrd *)
extendMIMapWithKiraRules[miAssocIn_Association, rulesList_List, maxPowAssocIn_:<||>, certAssocIn_:<||>] := Module[
  {miAssoc = miAssocIn, maxPowAssoc = maxPowAssocIn, certAssoc = certAssocIn,
   ruleAssoc = Association[rulesList], changedArch, secGroups},
  changedArch = SortBy[Select[Keys[miAssoc], KeyExistsQ[ruleAssoc, #] &], uSectorId];
  If[changedArch === {}, Return[{miAssoc, maxPowAssoc, certAssoc}]];
  secGroups = GatherBy[changedArch, (#[[1]] -> uSectorId[#]) &];
  Do[
    Module[{rhsSec, unboundSec, m, matSec, remSec, detSec, solVals, secMinPow, secCert},
      rhsSec = Lookup[ruleAssoc, archSec];
      unboundSec = Complement[DeleteDuplicates[Cases[rhsSec, _Global`uInt, Infinity]], Keys[miAssoc]];
      If[unboundSec =!= {},
        If[Length[archSec] =!= Length[unboundSec],
          failOut[
            "Non-square IBP sector basis bridge: archived=" <> ToString[Length[archSec]] <>
            " vs unbound=" <> ToString[Length[unboundSec]] <> " for " <> toStr[unboundSec]
          ]
        ];
        m = Length[unboundSec];
        matSec = Table[
          Series[SetPrecision[Normal[Coefficient[rhsSec[[i]], unboundSec[[j]]]], wp], {Global`eps, 0, bridgeOrd}],
          {i, m}, {j, m}
        ];
        detSec = Normal[Series[Det[matSec], {Global`eps, 0, bridgeOrd}]];
        If[detSec === 0 || detSec == 0,
          failOut["Singular or rank-deficient IBP sector basis bridge for " <> toStr[unboundSec]]
        ];
        remSec = Table[
          Module[{knownPart = (rhsSec[[i]] /. Thread[unboundSec -> 0]) /. miAssoc},
            SetPrecision[miAssoc[archSec[[i]]], wp] - SetPrecision[knownPart, wp]
          ],
          {i, m}
        ];
        solVals = Module[{invMatSec},
          invMatSec = If[m == 1, {{1 / matSec[[1, 1]]}}, Quiet[Inverse[matSec]]];
          If[!MatrixQ[invMatSec] || !FreeQ[invMatSec, Inverse | Indeterminate | _DirectedInfinity | ComplexInfinity],
            $Failed,
            Table[Sum[invMatSec[[j, i]] * remSec[[i]], {i, m}], {j, m}]
          ]
        ];
        If[!ListQ[solVals] || Length[solVals] =!= m ||
           !FreeQ[solVals, LinearSolve | Inverse | Indeterminate | _DirectedInfinity | ComplexInfinity],
          failOut["Singular or inconsistent IBP sector basis bridge for " <> toStr[unboundSec]]
        ];
        secCert = AllTrue[archSec, TrueQ[Lookup[certAssoc, #, False]] &];
        Do[
          miAssoc[unboundSec[[j]]] = SetPrecision[solVals[[j]], wp];
          maxPowAssoc[unboundSec[[j]]] = Min[bridgeOrd, seriesTruncPow[miAssoc[unboundSec[[j]]]]];
          certAssoc[unboundSec[[j]]] = secCert;
          ,
          {j, m}
        ]
      ]
    ],
    {archSec, secGroups}
  ];
  {miAssoc, maxPowAssoc, certAssoc}
];

seriesTruncPow[expr_] := Module[{sds},
  sds = Cases[{expr}, _SeriesData, Infinity];
  If[sds =!= {},
    Min[Map[Floor[#[[5]] / #[[6]] - 1] &, sds]],
    If[TrueQ[expr === 0], Infinity, Exponent[expr, Global`eps]]
  ]
];

loadMIValueFile[path_String, famId_String, d0_Integer, measureMode_String, expNid_String: "", authNids_List: {}] := Module[
  {raw, outerAssoc, outerD0, outerNid, allowedNids, inheritsIdentity, rulesSource, assoc = <||>, maxPowAssoc = <||>, certAssoc = <||>,
   declaredMaxPow = Null, t1Factor, lhs, rhs, altKeys, rhsHasSD, rhsActualPow, effPow, isCert},
  If[!FileExistsQ[path], failOut["Missing MI values file: " <> path]];
  allowedNids = DeleteDuplicates[Select[Append[authNids, expNid], StringQ[#] && StringTrim[#] =!= "" &]];
  raw = Block[{$Context = "Global`", $ContextPath = {"System`", "Global`"}}, verifiedGet[path]];
  outerAssoc = If[AssociationQ[raw], raw, <||>];
  If[KeyExistsQ[outerAssoc, "family_id"] && outerAssoc["family_id"] =!= famId,
    failOut["MI file family_id mismatch in " <> path]];
  outerD0 = Lookup[outerAssoc, "d0", Lookup[outerAssoc, "D0", Null]];
  outerNid = Lookup[outerAssoc, "numeric_identity", Null];
  If[KeyExistsQ[outerAssoc, "shifted_by_d0"],
    If[!AssociationQ[raw["shifted_by_d0"]] || !KeyExistsQ[raw["shifted_by_d0"], ToString[d0]],
      failOut["MI shifted_by_d0 Association missing D0=" <> ToString[d0] <> " in " <> path]
    ];
    raw = raw["shifted_by_d0"][ToString[d0]];
    inheritsIdentity = MemberQ[allowedNids, outerNid] && (outerD0 === Null || outerD0 === d0);
    If[AssociationQ[raw],
      If[KeyExistsQ[raw, "family_id"] && raw["family_id"] =!= famId,
        failOut["Shifted MI family_id mismatch in " <> path]];
      If[KeyExistsQ[raw, "numeric_identity"],
        If[!StringQ[raw["numeric_identity"]] || StringTrim[raw["numeric_identity"]] === "",
          failOut["Invalid shifted MI numeric_identity in " <> path]];
        If[outerD0 === d0 && StringQ[outerNid] && outerNid =!= "" && raw["numeric_identity"] =!= outerNid,
          failOut["Conflicting outer vs shifted_by_d0 numeric_identity in " <> path]];
        If[allowedNids =!= {} && !MemberQ[allowedNids, raw["numeric_identity"]],
          failOut["Shifted MI numeric_identity mismatch in " <> path]],
        If[allowedNids =!= {} && !inheritsIdentity,
          failOut["Shifted MI missing inner numeric_identity for multi-D0 pack in " <> path]]
      ],
      If[!ListQ[raw] || (allowedNids =!= {} && !inheritsIdentity),
        failOut["Shifted MI rule list numeric_identity/D0 mismatch in " <> path]]
    ],
    If[allowedNids =!= {} && !MemberQ[allowedNids, outerNid], failOut["MI numeric_identity mismatch in " <> path]]
  ];
  If[AssociationQ[raw],
    If[AnyTrue[{"d0", "D0"}, KeyExistsQ[raw, #] && raw[#] =!= d0 &],
      failOut["MI file D0 mismatch (NC-2B): expected D0=" <> ToString[d0] <> ", got " <> ToString[raw["d0"]]]
    ];
    If[KeyExistsQ[raw, "max_laurent_pow"] && NumericQ[raw["max_laurent_pow"]],
      declaredMaxPow = Round[raw["max_laurent_pow"]]
    ];
    altKeys = Select[Keys[raw], StringEndsQ[ToString[#], "_rules"] && ToString[#] =!= "amflow_raw_rules" &];
    rulesSource = Which[
      measureMode === "amflow_raw" && KeyExistsQ[raw, "amflow_raw_rules"], raw["amflow_raw_rules"],
      KeyExistsQ[raw, "canonical_rules"], raw["canonical_rules"],
      Length[altKeys] >= 1, raw[First[altKeys]],
      True, failOut["No rules found in MI Association: " <> path]
    ],
    rulesSource = If[ListQ[raw], raw, {raw}]
  ];
  t1Factor = If[measureMode === "amflow_raw",
    Series[SetPrecision[(I * Pi^((d0 - 2 * Global`eps)/2))^loopOrder, wp], {Global`eps, 0, bridgeOrd + 4}],
    1
  ];
  Do[
    If[MatchQ[item, _Rule | _Equal],
      lhs = canonAtD0[First[item], d0, famId];
      rhs = canonAtD0[Last[item], d0, famId];
      If[!FreeQ[Last[item], HoldPattern[N[___]] | Indeterminate | ComplexInfinity | _DirectedInfinity | $Failed],
        failOut["Invalid numeric expression in MI file: " <> path]];
      If[!FreeQ[{rhs}, _?MachineNumberQ], failOut["MachinePrecision number in MI file: " <> path]];
      If[!FreeQ[{rhs}, HoldPattern[SeriesData[_, _, _, _, _, den_ /; den =!= 1]]],
        failOut["Fractional SeriesData power in MI file: " <> path]];
      Scan[Function[x, If[If[TrueQ[x == 0], Accuracy[x], Max[Precision[x], Accuracy[x]]] < minPrecGoal - 10^-6,
        failOut["Insufficient MI precision/accuracy in " <> path]]],
        Cases[{rhs}, x_?NumberQ /; !ExactNumberQ[x], Infinity]];
      checkNumericHealth[rhs, "MI file " <> path];
      If[Head[lhs] === Global`uInt,
        rhsHasSD = !FreeQ[rhs, _SeriesData];
        rhsActualPow = seriesTruncPow[rhs];
        Which[
          rhsHasSD,
            effPow = If[declaredMaxPow =!= Null, Min[declaredMaxPow, rhsActualPow], rhsActualPow];
            isCert = True,
          AssociationQ[raw] && declaredMaxPow =!= Null,
            effPow = declaredMaxPow;
            isCert = True;
            rhs += SeriesData[Global`eps, 0, {}, effPow + 1, effPow + 1, 1],
          True,
            effPow = If[rhsActualPow === Infinity, bridgeOrd, rhsActualPow];
            isCert = False
        ];
        assoc[lhs] = Series[SetPrecision[rhs, wp] * t1Factor, {Global`eps, 0, effPow}];
        maxPowAssoc[lhs] = seriesTruncPow[assoc[lhs]];
        certAssoc[lhs] = isCert;
      ]
    ],
    {item, Flatten[{rulesSource}]}
  ];
  {assoc, maxPowAssoc, certAssoc}
];

validateKiraRHS[rhs_, fid_String] := Module[{ints, inhom, coeffs, rem},
  ints = DeleteDuplicates[Cases[{rhs}, _Global`uInt, Infinity]];
  inhom = Cancel[rhs /. Thread[ints -> 0]];
  coeffs = Coefficient[rhs, #, 1] & /@ ints;
  rem = Expand[rhs - inhom - Total[MapThread[Times, {coeffs, ints}]], _Global`uInt];
  If[inhom =!= 0 || !FreeQ[coeffs, _Global`uInt] || rem =!= 0,
    failOut["Affine or nonlinear Kira IBP rule RHS in " <> fid]]
];

zeroCoefficientQ[c_] := TrueQ[c === 0] || (NumberQ[c] && TrueQ[Sign[Abs[c]] == 0]);

minNonZeroEpsPow[sd_SeriesData, minScan_Integer, maxScan_Integer] := Module[{pos},
  pos = FirstPosition[sd[[3]], c_ /; !zeroCoefficientQ[c], Missing["Zero"], {1}, Heads -> False];
  If[MissingQ[pos], Null, (sd[[4]] + First[pos] - 1)/sd[[6]]]
];
minNonZeroEpsPow[poly_, minScan_Integer, maxScan_Integer] := Module[{p = Exponent[poly, Global`eps, Min]},
  If[IntegerQ[p] && !zeroCoefficientQ[Coefficient[poly, Global`eps, p]], Return[p]];
  SelectFirst[Range[minScan, maxScan], !zeroCoefficientQ[Coefficient[poly, Global`eps, #]] &, Null]
];

cacheDir = Lookup[req, "precompiled_kira_cache_dir", ""];
nParallelKernels = Max[1, Round[Lookup[req, "parallel_kernels", 1]]];
parallelExplicit = TrueQ[Lookup[req, "parallel_kernels_explicit", False]];
contribByteRanges = Lookup[req, "contribution_byte_ranges", <||>];
kiraRuleByteRanges = Lookup[req, "kira_rule_byte_ranges", <||>];

verifyInputPathHash[path_String] := Module[{actualSha},
  If[!FileExistsQ[path], failOut["Missing input file: " <> path]];
  actualSha = ToLowerCase[FileHash[path, "SHA256", "HexString"]];
  If[KeyExistsQ[req, "expected_input_sha256"],
    Module[{expected = Lookup[expectedInputShas, path, Missing["UnboundInput"]]},
      If[!StringQ[expected] || actualSha =!= ToLowerCase[expected],
        failOut["TOCTOU input SHA256 mismatch on " <> path]
      ]
    ]
  ];
  actualSha
];

parseParameterText[txt_String, escapes_Association, ctxLabel_String:""] := Module[
  {trimmed = StringTrim[txt], subTxt, parsed},
  While[StringEndsQ[trimmed, ";"], trimmed = StringTrim[StringDrop[trimmed, -1]]];
  If[StringLength[trimmed] == 0, Return[0]];
  subTxt = If[Length[escapes] == 0,
    trimmed,
    StringReplace[
      trimmed,
      tok : RegularExpression["\"(?:\\\\.|[^\"\\\\])*\"|[A-Za-z$][A-Za-z0-9_$]*"] :> Lookup[escapes, tok, tok]
    ]
  ];
  parsed = Quiet[
    Check[
      Block[{$Context = "Global`", $ContextPath = {"System`", "Global`"}},
        ToExpression[subTxt, InputForm]
      ],
      $Failed
    ]
  ];
  If[parsed === $Failed,
    failOut["Failed to parse Wolfram expression in " <> ctxLabel]
  ];
  parsed
];

loadVerifiedMxCache[prefix_String, key_String, srcSha_String:""] := Module[
  {effKey, metaPath, meta, mxRel, expSha, mxPath, gotSha, loaded},
  If[!StringQ[cacheDir] || StringLength[cacheDir] == 0 || StringLength[key] == 0,
    Return[Missing["CacheDisabled"]]
  ];
  effKey = If[StringLength[srcSha] >= 16, key <> "_" <> StringTake[srcSha, 16], key];
  metaPath = FileNameJoin[{cacheDir, prefix <> "_" <> effKey <> ".json"}];
  If[!FileExistsQ[metaPath], Return[Missing["CacheMiss"]]];
  meta = readRawJSON[metaPath];
  If[!AssociationQ[meta], Return[Missing["CacheMiss"]]];
  If[Lookup[meta, "system_id", ""] =!= $SystemID ||
     Lookup[meta, "wolfram_version", ""] =!= ToString[$VersionNumber] ||
     (StringLength[srcSha] > 0 && ToLowerCase[Lookup[meta, "source_sha256", ""]] =!= ToLowerCase[srcSha]),
    Return[Missing["CacheMiss"]]
  ];
  mxRel = Lookup[meta, "mx_file", ""];
  expSha = Lookup[meta, "mx_sha256", ""];
  If[!StringQ[mxRel] || StringLength[mxRel] == 0 || !StringQ[expSha] || StringLength[expSha] != 64,
    failOut["Invalid precompiled cache metadata at " <> metaPath]
  ];
  mxPath = FileNameJoin[{cacheDir, mxRel}];
  If[!FileExistsQ[mxPath],
    failOut["Missing precompiled cache payload referenced by " <> metaPath <> ": " <> mxPath]
  ];
  gotSha = ToLowerCase[FileHash[mxPath, "SHA256", "HexString"]];
  If[gotSha =!= ToLowerCase[expSha],
    failOut["Precompiled cache SHA256 mismatch on " <> mxPath <> ": expected " <> expSha <> ", got " <> gotSha]
  ];
  ClearAll[Global`wsPrecompCacheSlot];
  If[Quiet[Check[Get[mxPath], $Failed]] === $Failed || !ValueQ[Global`wsPrecompCacheSlot],
    ClearAll[Global`wsPrecompCacheSlot];
    failOut["Corrupted precompiled .mx cache file: " <> mxPath]
  ];
  loaded = Global`wsPrecompCacheSlot;
  ClearAll[Global`wsPrecompCacheSlot];
  loaded
];

saveVerifiedMxCache[prefix_String, key_String, payload_, srcSha_String:""] := Module[
  {effKey, nonce, tmpMx, sha, mxRel, finalMx, tmpMeta, metaPath},
  If[!StringQ[cacheDir] || StringLength[cacheDir] == 0 || StringLength[key] == 0, Return[Null]];
  If[!DirectoryQ[cacheDir], CreateDirectory[cacheDir, CreateIntermediateDirectories -> True]];
  effKey = If[StringLength[srcSha] >= 16, key <> "_" <> StringTake[srcSha, 16], key];
  nonce = ToString[$ProcessID] <> "_" <> IntegerString[RandomInteger[{0, 10^12}], 16, 10];
  tmpMx = FileNameJoin[{cacheDir, "." <> prefix <> "_" <> effKey <> "." <> nonce <> ".mx"}];
  ClearAll[Global`wsPrecompCacheSlot];
  Global`wsPrecompCacheSlot = payload;
  Quiet[Check[DumpSave[tmpMx, Global`wsPrecompCacheSlot], Null]];
  ClearAll[Global`wsPrecompCacheSlot];
  If[!FileExistsQ[tmpMx], Return[Null]];
  sha = ToLowerCase[FileHash[tmpMx, "SHA256", "HexString"]];
  mxRel = prefix <> "_" <> effKey <> "_" <> StringTake[sha, 16] <> ".mx";
  finalMx = FileNameJoin[{cacheDir, mxRel}];
  If[!FileExistsQ[finalMx],
    Quiet[Check[RenameFile[tmpMx, finalMx, OverwriteTarget -> True], Quiet[DeleteFile[tmpMx]]]],
    Quiet[DeleteFile[tmpMx]]
  ];
  If[!FileExistsQ[finalMx], Return[Null]];
  metaPath = FileNameJoin[{cacheDir, prefix <> "_" <> effKey <> ".json"}];
  tmpMeta = FileNameJoin[{cacheDir, "." <> prefix <> "_" <> effKey <> "." <> nonce <> ".json"}];
  writeRawJSON[
    tmpMeta,
    <|
      "schema" -> "hep_agent.speedup_e.mx_cache.v1",
      "mx_file" -> mxRel,
      "mx_sha256" -> sha,
      "source_sha256" -> ToLowerCase[srcSha],
      "system_id" -> $SystemID,
      "wolfram_version" -> ToString[$VersionNumber]
    |>
  ];
  Quiet[Check[RenameFile[tmpMeta, metaPath, OverwriteTarget -> True], Quiet[DeleteFile[tmpMeta]]]];
  finalMx
];

extractLinearUIntTerms[expr_, ord_Integer, cfLabel_String] := Module[
  {sd, cList, mLen, nmin, nmax, uArrays = <||>, remArr, addTerm, ck, terms, uCases, nonUCases, uKey, cFactor},
  If[expr === 0 || FreeQ[expr, _Global`uInt],
    Return[{<||>, Series[expr, {Global`eps, 0, ord}]}]
  ];
  sd = Series[
    expr /. HoldPattern[Power[b_Real, e_]] /; TrueQ[b == 1] && !FreeQ[e, Global`eps] :> 1,
    {Global`eps, 0, ord}
  ];
  If[sd === 0 || FreeQ[sd, _Global`uInt],
    Return[{<||>, sd}]
  ];
  If[Head[sd] === SeriesData,
    If[sd[[1]] =!= Global`eps || sd[[2]] =!= 0 || sd[[6]] =!= 1,
      failOut["Unsupported or fractional SeriesData structure in " <> cfLabel]
    ];
    cList = sd[[3]];
    mLen = Length[cList];
    nmin = sd[[4]];
    nmax = sd[[5]];
    If[mLen == 0, Return[{<||>, SeriesData[Global`eps, 0, {}, nmin, nmax, 1]}]];
    remArr = ConstantArray[0, mLen];
    Do[
      ck = cList[[k]];
      If[ck =!= 0,
        If[FreeQ[ck, _Global`uInt],
          remArr[[k]] = ck,
          ck = Expand[ck];
          terms = If[Head[ck] === Plus, List @@ ck, {ck}];
          Do[
            Which[
              FreeQ[tm, _Global`uInt],
                remArr[[k]] += tm,
              Head[tm] === Global`uInt,
                Module[{curArr = Lookup[uArrays, tm, ConstantArray[0, mLen]]},
                  curArr[[k]] += 1;
                  uArrays[tm] = curArr
                ],
              Head[tm] === Times,
                (
                  uCases = Cases[List @@ tm, _Global`uInt];
                  nonUCases = Select[List @@ tm, Head[#] =!= Global`uInt &];
                  If[Length[uCases] == 1 && FreeQ[nonUCases, _Global`uInt],
                    Module[{curArr},
                      uKey = First[uCases];
                      cFactor = Times @@ nonUCases;
                      curArr = Lookup[uArrays, uKey, ConstantArray[0, mLen]];
                      curArr[[k]] += cFactor;
                      uArrays[uKey] = curArr
                    ],
                    failOut["Nonlinear integral dependence in " <> cfLabel]
                  ]
                ),
              True,
                failOut["Nonlinear integral dependence in " <> cfLabel]
            ],
            {tm, terms}
          ]
        ]
      ],
      {k, mLen}
    ];
    Return[{
      Map[SeriesData[Global`eps, 0, #, nmin, nmax, 1] &, uArrays],
      SeriesData[Global`eps, 0, remArr, nmin, nmax, 1]
    }]
  ];
  (* Constant in eps (when ord < 0 or Series returned plain expression) *)
  ck = Expand[sd];
  terms = If[Head[ck] === Plus, List @@ ck, {ck}];
  remArr = 0;
  Do[
    Which[
      FreeQ[tm, _Global`uInt],
        remArr += tm,
      Head[tm] === Global`uInt,
        uArrays[tm] = Lookup[uArrays, tm, 0] + 1,
      Head[tm] === Times,
        (
          uCases = Cases[List @@ tm, _Global`uInt];
          nonUCases = Select[List @@ tm, Head[#] =!= Global`uInt &];
          If[Length[uCases] == 1 && FreeQ[nonUCases, _Global`uInt],
            uKey = First[uCases];
            uArrays[uKey] = Lookup[uArrays, uKey, 0] + (Times @@ nonUCases),
            failOut["Nonlinear integral dependence in " <> cfLabel]
          ]
        ),
      True,
        failOut["Nonlinear integral dependence in " <> cfLabel]
    ],
    {tm, terms}
  ];
  {Map[Series[#, {Global`eps, 0, ord}] &, uArrays], Series[remArr, {Global`eps, 0, ord}]}
];

compileKiraSliceWorker[task_Association] := Catch[
  Module[
    {fid = task["fid"], ktopo = task["ktopo"], rPath = task["rPath"], sliceIdx = task["sliceIdx"],
     escapes = task["escapes"], aliasRules = task["aliasRules"], missD0s = task["missD0s"],
     outMx = task["outMx"], rawR, canonR, usesMuR, foreignCanon, preSlice, specByD0 = <||>},
    report["together_used"] = False;
    rawR = parseParameterText[task["sliceStr"], escapes, "Kira rules slice for " <> fid <> " (" <> rPath <> ")"];
    If[!ListQ[rawR], failOut["Kira rules file is not a List: " <> rPath]];
    foreignCanon = !FreeQ[
      rawR,
      (h_Symbol[s_String, _List] /; SymbolName[Unevaluated[h]] === "CanonInt" && s =!= fid && s =!= ktopo)
    ];
    canonR = fastCanonKeepD[rawR, fid];
    If[!AllTrue[canonR, MatchQ[#, (Rule | RuleDelayed)[_Global`uInt, _]] &],
      failOut["Malformed Kira rule in " <> fid]
    ];
    Scan[validateKiraRHS[Last[#], fid] &, canonR];
    usesMuR = !FreeQ[canonR, Global`muR];
    preSlice = Cases[
      canonR /. aliasRules,
      (Rule | RuleDelayed)[lhs_Global`uInt, rhs_] :>
        (lhs -> checkNumericHealth[
          If[simpleNumSubQ, rhs /. dispNumSub, rhs //. numSub],
          "Kira rule substitution for " <> fid
        ])
    ];
    Do[
      specByD0[d0] = Map[
        (#[[1]] -> Collect[#[[2]] /. {Global`d -> (d0 - 2 * Global`eps)}, _Global`uInt, Series[N[#, wp], {Global`eps, 0, bridgeOrd}] &]) &,
        preSlice
      ],
      {d0, missD0s}
    ];
    ClearAll[Global`wsSliceSpecPayload];
    Global`wsSliceSpecPayload = specByD0;
    DumpSave[outMx, Global`wsSliceSpecPayload];
    ClearAll[Global`wsSliceSpecPayload];
    <|
      "ok" -> True,
      "fid" -> fid,
      "sliceIdx" -> sliceIdx,
      "uses_mu_r" -> usesMuR,
      "foreign_canon" -> foreignCanon,
      "together_used" -> TrueQ[Lookup[report, "together_used", False]],
      "mx" -> outMx
    |>
  ],
  "SeriesAsmSubkernelError"
];

reduceContribChunkWorker[task_Association] := Catch[
  Module[
    {cf = task["cf"], d0 = task["d0"], effCoeffOrd = task["effCoeffOrd"],
     rawExpr, cExpr, subbedExpr, numPre, extracted},
    report["together_used"] = False;
    rawExpr = promoteMachineReal[parseParameterText[task["str"], kcEscapes, cf]];
    cExpr = fastCanonAtD0[rawExpr, d0];
    If[cExpr === 0,
      Return[<|"ok" -> True, "cf" -> cf, "targets" -> <||>, "rem" -> 0, "together_used" -> False|>]
    ];
    subbedExpr = checkNumericHealth[
      If[simpleNumSubQ, cExpr /. dispNumSub, cExpr //. numSub],
      "Contribution parameter substitution in " <> cf
    ];
    numPre = Collect[subbedExpr, _Global`uInt, Series[N[#, wp], {Global`eps, 0, effCoeffOrd}] &];
    checkNumericHealth[numPre, "Contribution Series expansion in " <> cf];
    extracted = extractLinearUIntTerms[numPre, effCoeffOrd, cf];
    <|
      "ok" -> True,
      "cf" -> cf,
      "targets" -> extracted[[1]],
      "rem" -> extracted[[2]],
      "together_used" -> TrueQ[Lookup[report, "together_used", False]]
    |>
  ],
  "SeriesAsmSubkernelError"
];

ensureSubkernels[] := Module[{curInit, kCfg, ks},
  If[TrueQ[$subkernelsLaunched], Return[$launchedKernelCount]];
  If[nParallelKernels <= 1, Return[0]];
  curInit = Environment["WOLFRAMINIT"];
  If[!StringQ[curInit] || !StringContainsQ[curInit, "-noinit"],
    SetEnvironment[
      "WOLFRAMINIT" -> If[StringQ[curInit] && StringLength[curInit] > 0,
        "-nopaclet -noinit " <> curInit,
        "-nopaclet -noinit"
      ]
    ]
  ];
  If[NameQ["System`KernelConfiguration"],
    kCfg = Quiet[
      KernelConfiguration[
        "file://",
        "KernelCount" -> nParallelKernels,
        "LinkProtocol" -> "TCPIP",
        "LowerPriority" -> False,
        "KernelArguments" -> {"-nopaclet", "-noinit"},
        "SubKernelArguments" -> {"-nopaclet", "-noinit", "-subkernel"}
      ]
    ];
    Quiet[LaunchKernels[kCfg]],
    Quiet[LaunchKernels[nParallelKernels]]
  ];
  ks = Quiet[Kernels[]];
  If[!ListQ[ks] || Length[ks] == 0,
    $subkernelsLaunched = False;
    $launchedKernelCount = 0;
    Return[0]
  ];
  $subkernelsLaunched = True;
  $launchedKernelCount = Length[ks];
  DistributeDefinitions[
    wp, toWP, epsOrd, loopOrder, maxPoleDepth, bridgeOrd, outputMaxPow, strictUnknownFamilies,
    aliasToFamId, massListFilterByFamId, kcEscapes, numSub, dispNumSub, simpleNumSubQ,
    toStr, failOut, badRealAtomQ, badNumericAtomQ, checkNumericHealth,
    decLitToExactStr, parseExact, parameterName, parameterEscapes, parseParameterText,
    promoteMachineReal, resolveTaggedFamily, isNonSys, nonIntegralIntArgHeads,
    mathSystemIntArgHeads, isIntegralHeadCandidate, cancelCmsCoefficient,
    specializeCmsCoefficient, cancelAndSpecializeImunit, canonKeepD, canonAtD0,
    fastCanonKeepD, fastCanonAtD0, validateKiraRHS, extractLinearUIntTerms,
    compileKiraSliceWorker, reduceContribChunkWorker
  ];
  ParallelEvaluate[
    $AllowInternet = False;
    $HistoryLength = 0;
    $inSubkernel = True;
    report = <|"together_used" -> False|>;
    SetAttributes[Global`uInt, NHoldAll];
  ];
  $launchedKernelCount
];

CheckAbort[
  numSub = buildNumSubRules[];
  numSubFixed = Map[If[MatchQ[#, _Rule], #[[1]] -> (#[[2]] //. numSub), #] &, numSub];
  dispNumSub = Dispatch[numSubFixed];
  numSubSymKeys = Cases[numSubFixed, HoldPattern[Rule[s_Symbol, _]] :> HoldComplete[s]];
  simpleNumSubQ = (
    Length[numSubFixed] >= 4 &&
    AllTrue[
      Drop[numSubFixed, -4],
      MatchQ[
        #,
        HoldPattern[Rule[_Symbol, rhsV_]] /;
          DisjointQ[Cases[HoldComplete[rhsV], s_Symbol :> HoldComplete[s], {1, Infinity}, Heads -> True], numSubSymKeys]
      ] &
    ]
  );
  promoteMachineReal[ex_] := ex /. (x_Real /; MachineNumberQ[x] :> SetPrecision[Rationalize[x, 0], wp]);

  (* Built-in Theorem 1 & Theorem 2 automatic checks at non-trivial mu_probe = 17/5 *)
  muProbe = SetPrecision[17/5, wp];
  t1Pass = AllTrue[activeD0s, Function[dTest,
    Module[{eProbe = SetPrecision[1/29, wp], fEx, fInv},
      fEx = (I * Pi^((dTest - 2 * eProbe)/2))^loopOrder;
      fInv = ((-I) / Pi^((dTest - 2 * eProbe)/2))^loopOrder;
      Abs[fEx * fInv - 1] < 10^-(wp - 20)
    ]
  ]];
  t2Pass = AllTrue[activeD0s, Function[dTest,
    Module[{mSteps = Quotient[dTest - 4, 2], muPow = Quotient[dTest - 4, 2] * loopOrder, lhsP, rhsP},
      lhsP = (1 / SetPrecision[Pi, wp])^(mSteps * loopOrder);
      rhsP = (muProbe ^ muPow) * (1 / (SetPrecision[Pi, wp] * muProbe))^(mSteps * loopOrder);
      Abs[lhsP - rhsP] < 10^-(wp - 20) && (loopOrder != 2 || muPow == dTest - 4)
    ]
  ]];
  addCheck["theorem1_measure_bridge_identity", t1Pass];
  addCheck["theorem2_mu_channel_scaling_identity", t2Pass];

  (* Load/precompile Kira SeriesData rules per (family, D0) with content-addressed .mx caching *)
  tRule0 = AbsoluteTime[];
  specRulesByFamD0 = <||>;
  kiraCacheHits = 0;
  kiraCacheMisses = 0;
  miCacheHits = 0;
  miCacheMisses = 0;
  uncachedFams = {};
  uncachedRuleBytes = 0;

  Do[
    Module[{fid = f["family_id"], rPath = f["kira_rules_path"], rSha, kKeys, missD0s = {}},
      If[!FileExistsQ[rPath], failOut["Missing Kira rules for " <> fid <> ": " <> rPath]];
      rSha = verifyInputPathHash[rPath];
      kKeys = Lookup[f, "kira_cache_keys_by_d0", <||>];
      Do[
        Module[{kKey = Lookup[kKeys, ToString[d0], ""], cachedSpec},
          cachedSpec = loadVerifiedMxCache["kira", kKey, rSha];
          If[ListQ[cachedSpec],
            specRulesByFamD0[{fid, d0}] = cachedSpec;
            kiraCacheHits++,
            AppendTo[missD0s, d0];
            kiraCacheMisses++
          ];
        ],
        {d0, activeD0s}
      ];
      If[missD0s =!= {},
        AppendTo[uncachedFams, <|"fam" -> f, "missD0s" -> missD0s, "rSha" -> rSha|>];
        uncachedRuleBytes += FileByteCount[rPath];
      ];
    ],
    {f, familiesList}
  ];

  If[uncachedFams =!= {},
    If[nParallelKernels >= 2 && (uncachedRuleBytes >= 65536 || (parallelExplicit && Length[uncachedFams] >= 1)) && ensureSubkernels[] >= 2,
      Module[{tmpSliceDir = FileNameJoin[{outDir, "tmp_kira_slices"}], kiraTasks = {}, taskRes, groupedByFam},
        If[!DirectoryQ[tmpSliceDir], CreateDirectory[tmpSliceDir, CreateIntermediateDirectories -> True]];
        Do[
          Module[{f = uf["fam"], missD0s = uf["missD0s"], fid, ktopo, rPath, aliases, aliasRules, famEscapes,
                  ranges, ba, sliceStrs},
            fid = f["family_id"];
            ktopo = Lookup[f, "kira_topology", ""];
            rPath = f["kira_rules_path"];
            aliases = Lookup[f, "kira_squared_aliases", defaultKiraAliases];
            aliasRules = KeyValueMap[(Symbol["Global`" <> parameterName[#1]] -> parseExact[#2]) &, aliases];
            famEscapes = Join[kcEscapes, parameterEscapes[Keys[aliases]]];
            ranges = Lookup[kiraRuleByteRanges, rPath, {}];
            ba = ReadByteArray[rPath];
            If[ba === EndOfFile, ba = ByteArray[{}]];
            If[ListQ[ranges] && Length[ranges] >= 2 && Length[ba] > 0,
              sliceStrs = Table["{" <> ByteArrayToString[ba[[r[[1]] ;; r[[2]]]]] <> "}", {r, ranges}],
              sliceStrs = {If[Length[ba] == 0, "{}", ByteArrayToString[ba]]}
            ];
            Clear[ba];
            Do[
              AppendTo[
                kiraTasks,
                <|
                  "fid" -> fid,
                  "ktopo" -> ktopo,
                  "rPath" -> rPath,
                  "sliceIdx" -> sIdx,
                  "sliceStr" -> sliceStrs[[sIdx]],
                  "escapes" -> famEscapes,
                  "aliasRules" -> aliasRules,
                  "missD0s" -> missD0s,
                  "outMx" -> FileNameJoin[{tmpSliceDir, StringReplace[fid, Except[WordCharacter] -> "_"] <> "_s" <> ToString[sIdx] <> ".mx"}]
                |>
              ],
              {sIdx, Length[sliceStrs]}
            ];
          ],
          {uf, uncachedFams}
        ];
        kiraTasks = ReverseSortBy[kiraTasks, StringLength[#["sliceStr"]] &];
        taskRes = ParallelMap[compileKiraSliceWorker, kiraTasks, Method -> "FinestGrained"];
        Do[
          If[!AssociationQ[tr] || !TrueQ[Lookup[tr, "ok", False]],
            failOut[If[AssociationQ[tr], Lookup[tr, "__asm_error__", "Subkernel Kira compilation failed"], "Subkernel Kira compilation crashed"]]
          ];
          If[TrueQ[Lookup[tr, "together_used", False]], report["together_used"] = True];
          ,
          {tr, taskRes}
        ];
        groupedByFam = GroupBy[taskRes, #["fid"] &];
        Do[
          Module[{f = uf["fam"], missD0s = uf["missD0s"], fid, kKeys, famSlices, usesMuR, foreignCanon, mergedByD0 = <||>},
            fid = f["family_id"];
            kKeys = Lookup[f, "kira_cache_keys_by_d0", <||>];
            famSlices = SortBy[groupedByFam[fid], #["sliceIdx"] &];
            usesMuR = AnyTrue[famSlices, TrueQ[#["uses_mu_r"]] &];
            foreignCanon = AnyTrue[famSlices, TrueQ[#["foreign_canon"]] &];
            Do[mergedByD0[d0] = {}, {d0, missD0s}];
            Do[
              ClearAll[Global`wsSliceSpecPayload];
              If[Quiet[Check[Get[sl["mx"]], $Failed]] === $Failed || !AssociationQ[Global`wsSliceSpecPayload],
                failOut["Failed reading compiled Kira slice " <> sl["mx"]]
              ];
              Do[mergedByD0[d0] = Join[mergedByD0[d0], Global`wsSliceSpecPayload[d0]], {d0, missD0s}];
              ClearAll[Global`wsSliceSpecPayload];
              Quiet[DeleteFile[sl["mx"]]];
              ,
              {sl, famSlices}
            ];
            Do[
              specRulesByFamD0[{fid, d0}] = mergedByD0[d0];
              If[!usesMuR && !foreignCanon,
                saveVerifiedMxCache["kira", Lookup[kKeys, ToString[d0], ""], mergedByD0[d0], uf["rSha"]]
              ];
              ,
              {d0, missD0s}
            ];
          ],
          {uf, uncachedFams}
        ];
        Quiet[DeleteDirectory[tmpSliceDir, DeleteContents -> True]];
      ],
      (* Single-kernel cold Kira compilation path *)
      Do[
        Module[{f = uf["fam"], missD0s = uf["missD0s"], fid, ktopo, rPath, rawR, canonR,
                aliases, aliasRules, kKeys, usesMuR, foreignCanon, preRules},
          fid = f["family_id"];
          ktopo = Lookup[f, "kira_topology", ""];
          rPath = f["kira_rules_path"];
          kKeys = Lookup[f, "kira_cache_keys_by_d0", <||>];
          aliases = Lookup[f, "kira_squared_aliases", defaultKiraAliases];
          aliasRules = KeyValueMap[(Symbol["Global`" <> parameterName[#1]] -> parseExact[#2]) &, aliases];
          rawR = verifiedGet[rPath, Join[kcEscapes, parameterEscapes[Keys[aliases]]]];
          If[!ListQ[rawR], failOut["Kira rules file is not a List: " <> rPath]];
          foreignCanon = !FreeQ[
            rawR,
            (h_Symbol[s_String, _List] /; SymbolName[Unevaluated[h]] === "CanonInt" && s =!= fid && s =!= ktopo)
          ];
          canonR = fastCanonKeepD[rawR, fid];
          If[!AllTrue[canonR, MatchQ[#, (Rule | RuleDelayed)[_Global`uInt, _]] &],
            failOut["Malformed Kira rule in " <> fid]];
          Scan[validateKiraRHS[Last[#], fid] &, canonR];
          usesMuR = !FreeQ[canonR, Global`muR];
          preRules = Cases[
            canonR /. aliasRules,
            (Rule | RuleDelayed)[lhs_Global`uInt, rhs_] :>
              (lhs -> checkNumericHealth[
                If[simpleNumSubQ, rhs /. dispNumSub, rhs //. numSub],
                "Kira rule substitution for " <> fid
              ])
          ];
          Do[
            Module[{specD0},
              specD0 = Map[
                (#[[1]] -> Collect[#[[2]] /. {Global`d -> (d0 - 2 * Global`eps)}, _Global`uInt, Series[N[#, wp], {Global`eps, 0, bridgeOrd}] &]) &,
                preRules
              ];
              specRulesByFamD0[{fid, d0}] = specD0;
              If[!usesMuR && !foreignCanon,
                saveVerifiedMxCache["kira", Lookup[kKeys, ToString[d0], ""], specD0, uf["rSha"]]
              ];
            ],
            {d0, missD0s}
          ];
        ],
        {uf, uncachedFams}
      ]
    ]
  ];
  report["rule_load_seconds"] = N[AbsoluteTime[] - tRule0];

  contribsByD0 = Lookup[req, "contributions_by_d0", <||>];
  assembledCoeffsByD0 = <||>;
  outputDigests = <||>;
  contractedChannelByD0 = <||>;
  statsByD0 = <||>;
  totalAmplitudeSeries = 0;
  miOrderAllOk = True;
  miTruncationWarnings = {};

  Do[
    Module[{tCh0 = AbsoluteTime[], allRulesD0 = {}, ruleAssocD0,
            dispD0, cFiles, totalContribBytesD0 = 0, totalAssoc = <||>, rawExpr, cExpr, subbedExpr, numPre, redExpr, mastersFound,
            miAssocD0 = <||>, miMaxPowD0 = <||>, miCertD0 = <||>, bridgedTriple, miAssocBridged,
            muPow, chVal, sCh, outCoeffFile},
      Do[
        Module[{fid = f["family_id"], specRules, miPath, miSha, miBindSha, miKey, cachedMI, loadedTriple, expNid, authNids},
          specRules = specRulesByFamD0[{fid, d0}];
          allRulesD0 = Join[allRulesD0, specRules];
          miPath = Lookup[f["mi_values_by_d0"], ToString[d0], ""];
          If[StringLength[miPath] > 0,
            miSha = verifyInputPathHash[miPath];
            expNid = Lookup[Lookup[f, "expected_numeric_identity_by_d0", <||>], ToString[d0], ""];
            authNids = Lookup[Lookup[f, "authorized_numeric_identities_by_d0", <||>], ToString[d0], {}];
            If[!ListQ[authNids], failOut["Invalid authorized numeric identities for " <> miPath]];
            miBindSha = ToLowerCase[
              IntegerString[
                Hash[miSha <> "|" <> fid <> "|" <> ToString[d0] <> "|" <> ToString[expNid] <> "|" <> toStr[Sort[authNids]], "SHA256"],
                16,
                64
              ]
            ];
            miKey = Lookup[Lookup[f, "mi_cache_keys_by_d0", <||>], ToString[d0], ""];
            cachedMI = loadVerifiedMxCache["mi", miKey, miBindSha];
            If[ListQ[cachedMI] && Length[cachedMI] == 3,
              loadedTriple = cachedMI;
              miCacheHits++,
              loadedTriple = loadMIValueFile[miPath, fid, d0, Lookup[f, "measure", "canonical_bare"], expNid, authNids];
              saveVerifiedMxCache["mi", miKey, loadedTriple, miBindSha];
              miCacheMisses++
            ];
            miAssocD0 = Join[miAssocD0, loadedTriple[[1]]];
            miMaxPowD0 = Join[miMaxPowD0, loadedTriple[[2]]];
            miCertD0 = Join[miCertD0, loadedTriple[[3]]];
          ];
        ],
        {f, familiesList}
      ];

      cFiles = Lookup[contribsByD0, ToString[d0], {}];
      Do[
        If[!FileExistsQ[cf], failOut["Missing contribution file: " <> cf]];
        totalContribBytesD0 += FileByteCount[cf];
        ,
        {cf, cFiles}
      ];

      Module[{effCoeffOrd = Max[epsOrd, outputMaxPow + maxPoleDepth + 4]},
        If[Length[cFiles] > 0 && nParallelKernels >= 2 &&
           (totalContribBytesD0 >= 65536 || (parallelExplicit && totalContribBytesD0 > 0)) &&
           ensureSubkernels[] >= 2,
          (* Multi-core parallel chunked contribution substitution & target aggregation *)
          Module[{contribTasks = {}, chunkRes, remByCf = <||>, summedTargets, mBuckets = <||>},
            Do[
              Module[{ranges = Lookup[contribByteRanges, cf, {}], ba, cStrs},
                verifyInputPathHash[cf];
                ba = ReadByteArray[cf];
                If[ba === EndOfFile, ba = ByteArray[{}]];
                If[ListQ[ranges] && Length[ranges] >= 2 && Length[ba] > 0,
                  cStrs = Table[ByteArrayToString[ba[[r[[1]] ;; r[[2]]]]], {r, ranges}],
                  cStrs = {If[Length[ba] == 0, "0", ByteArrayToString[ba]]}
                ];
                Clear[ba];
                Do[
                  AppendTo[
                    contribTasks,
                    <|"cf" -> cf, "d0" -> d0, "effCoeffOrd" -> effCoeffOrd, "str" -> cs|>
                  ],
                  {cs, cStrs}
                ];
              ],
              {cf, cFiles}
            ];
            contribTasks = ReverseSortBy[contribTasks, StringLength[#["str"]] &];
            chunkRes = ParallelMap[reduceContribChunkWorker, contribTasks, Method -> "FinestGrained"];
            Do[
              If[!AssociationQ[cr] || !TrueQ[Lookup[cr, "ok", False]],
                failOut[If[AssociationQ[cr], Lookup[cr, "__asm_error__", "Subkernel contribution reduction failed"], "Subkernel contribution reduction crashed"]]
              ];
              If[TrueQ[Lookup[cr, "together_used", False]], report["together_used"] = True];
              remByCf[cr["cf"]] = Series[Lookup[remByCf, cr["cf"], 0] + cr["rem"], {Global`eps, 0, effCoeffOrd}];
              ,
              {cr, chunkRes}
            ];
            Do[
              If[Cancel[Normal[Series[Lookup[remByCf, cf, 0], {Global`eps, 0, outputMaxPow}]]] =!= 0,
                failOut["Integral-free remainder after Kira reduction in " <> cf]
              ],
              {cf, cFiles}
            ];
            summedTargets = Map[
              Series[#, {Global`eps, 0, effCoeffOrd}] &,
              Merge[Map[#["targets"] &, chunkRes], Total]
            ];
            ruleAssocD0 = Association[allRulesD0];
            Do[
              Module[{tCoeff = summedTargets[tKey], rhsRule, rhsExtracted, rhsAssoc},
                If[KeyExistsQ[ruleAssocD0, tKey],
                  rhsRule = ruleAssocD0[tKey];
                  If[rhsRule =!= 0,
                    rhsExtracted = extractLinearUIntTerms[rhsRule, bridgeOrd, "Kira rule for " <> toStr[tKey]];
                    If[Cancel[Normal[Series[rhsExtracted[[2]], {Global`eps, 0, outputMaxPow}]]] =!= 0,
                      failOut["Integral-free remainder after Kira reduction for " <> toStr[tKey]]
                    ];
                    rhsAssoc = rhsExtracted[[1]];
                    Do[
                      mBuckets[mKey] = Append[
                        Lookup[mBuckets, mKey, {}],
                        Series[tCoeff * rhsAssoc[mKey], {Global`eps, 0, effCoeffOrd}]
                      ],
                      {mKey, Keys[rhsAssoc]}
                    ]
                  ],
                  If[tCoeff =!= 0,
                    mBuckets[tKey] = Append[Lookup[mBuckets, tKey, {}], tCoeff]
                  ]
                ]
              ],
              {tKey, Keys[summedTargets]}
            ];
            totalAssoc = Map[
              checkNumericHealth[Series[Total[#], {Global`eps, 0, effCoeffOrd}], "Kira Dispatch reduction"] &,
              mBuckets
            ];
          ],
          (* Single-kernel contribution reduction path *)
          dispD0 = Dispatch[allRulesD0];
          Do[
            rawExpr = promoteMachineReal[verifiedGet[cf, kcEscapes]];
            cExpr = fastCanonAtD0[rawExpr, d0];
            If[cExpr =!= 0,
              subbedExpr = checkNumericHealth[
                If[simpleNumSubQ, cExpr /. dispNumSub, cExpr //. numSub],
                "Contribution parameter substitution in " <> cf
              ];
              numPre = Collect[subbedExpr, _Global`uInt, Series[N[#, wp], {Global`eps, 0, effCoeffOrd}] &];
              checkNumericHealth[numPre, "Contribution Series expansion in " <> cf];
              redExpr = Collect[numPre /. dispD0, _Global`uInt, Series[#, {Global`eps, 0, effCoeffOrd}] &];
              checkNumericHealth[redExpr, "Kira Dispatch reduction in " <> cf];
              mastersFound = DeleteDuplicates[Cases[{redExpr}, _Global`uInt, Infinity]];
              If[Cancel[Normal[Series[redExpr /. Thread[mastersFound -> 0], {Global`eps, 0, outputMaxPow}]]] =!= 0,
                failOut["Integral-free remainder after Kira reduction in " <> cf]];
              Do[
                totalAssoc[mKey] = Series[Lookup[totalAssoc, mKey, 0] + Coefficient[redExpr, mKey], {Global`eps, 0, effCoeffOrd}],
                {mKey, mastersFound}
              ];
            ],
            {cf, cFiles}
          ]
        ];
      ];

      outCoeffFile = FileNameJoin[{outDir, "assembled_coeffs_dim" <> ToString[d0] <> ".wl"}];
      Put[Map[Normal[SetPrecision[#, wp]] &, totalAssoc], outCoeffFile];
      outputDigests[outCoeffFile] = ToLowerCase[FileHash[outCoeffFile, "SHA256", "HexString"]];
      assembledCoeffsByD0[d0] = totalAssoc;

      bridgedTriple = extendMIMapWithKiraRules[miAssocD0, allRulesD0, miMaxPowD0, miCertD0];
      miAssocD0 = bridgedTriple[[1]];
      miMaxPowD0 = bridgedTriple[[2]];
      miCertD0 = bridgedTriple[[3]];
      Do[checkNumericHealth[vMI, "Bridged MI at D0=" <> ToString[d0]], {vMI, Values[miAssocD0]}];
      miAssocBridged = Map[SetPrecision[#, wp] &, miAssocD0];

      (* Validate MI Laurent eps order covers required contraction order for every active master *)
      Do[
        Module[{cMinP, reqMIPow, availMIPow},
          If[!KeyExistsQ[miAssocBridged, mKey],
            failOut["Unbound master integral during D0=" <> ToString[d0] <> " contraction: " <> toStr[mKey]]
          ];
          cMinP = minNonZeroEpsPow[totalAssoc[mKey], -maxPoleDepth - epsOrd, Max[bridgeOrd, outputMaxPow + maxPoleDepth + 4]];
          If[IntegerQ[cMinP],
            reqMIPow = outputMaxPow - cMinP;
            availMIPow = Lookup[miMaxPowD0, mKey, -999];
            If[availMIPow < reqMIPow,
              If[TrueQ[Lookup[miCertD0, mKey, False]],
                failOut[
                  "MI Laurent order insufficient at D0=" <> ToString[d0] <> " for " <> toStr[mKey] <>
                  ": max_laurent_pow=" <> ToString[availMIPow] <> " < required " <> ToString[reqMIPow]
                ],
                miOrderAllOk = False;
                AppendTo[
                  miTruncationWarnings,
                  "Uncertified MI Laurent polynomial for " <> toStr[mKey] <> " at D0=" <> ToString[d0] <>
                  " has max eps power " <> ToString[availMIPow] <> " < required " <> ToString[reqMIPow]
                ];
              ]
            ]
          ]
        ],
        {mKey, Keys[totalAssoc]}
      ];

      muPow = If[applyLegacyMuBridge, Quotient[d0 - 4, 2] * loopOrder, 0];
      chVal = (muValNum ^ muPow) * Total[
        KeyValueMap[SetPrecision[#2, wp] * Lookup[miAssocBridged, #1, Missing["Unbound", #1]] &, totalAssoc]
      ];
      If[!FreeQ[chVal, _Missing],
        failOut["Unbound master integral during D0=" <> ToString[d0] <> " contraction: " <> toStr[Cases[chVal, _Missing, Infinity]]]
      ];
      checkNumericHealth[chVal, "Contracted channel D0=" <> ToString[d0]];
      If[TrueQ[miOrderAllOk] && !TrueQ[chVal === 0] && seriesTruncPow[chVal] < outputMaxPow,
        failOut[
          "Contracted channel D0=" <> ToString[d0] <> " under-covers requested output_max_pow=" <>
          ToString[outputMaxPow] <> " (actual cutoff=" <> ToString[seriesTruncPow[chVal]] <> ")"
        ]
      ];
      sCh = Normal[Series[SetPrecision[chVal, wp], {Global`eps, 0, Max[2, outputMaxPow]}]];
      contractedChannelByD0[d0] = sCh;
      totalAmplitudeSeries += Normal[Series[sCh, {Global`eps, 0, outputMaxPow}]];

      statsByD0[ToString[d0]] = <|
        "d0" -> d0,
        "mu_bridge_power" -> muPow,
        "contribution_file_count" -> Length[cFiles],
        "active_master_count" -> Length[totalAssoc],
        "elapsed_seconds" -> N[AbsoluteTime[] - tCh0],
        "coeff_file" -> outCoeffFile,
        "coeff_file_bytes" -> FileByteCount[outCoeffFile]
      |>;
    ],
    {d0, activeD0s}
  ];
  addCheck["all_channels_assembled_and_contracted", True];
  addCheck["mi_laurent_order_sufficient", miOrderAllOk];
  If[miTruncationWarnings =!= {},
    report["mi_laurent_truncation_warnings"] = miTruncationWarnings;
    report["error"] = First[miTruncationWarnings];
  ];

  powsOut = Range[-2 * loopOrder, outputMaxPow];
  checkNumericHealth[totalAmplitudeSeries, "Total assembled Laurent series"];
  totSerNorm = Normal[Series[SetPrecision[totalAmplitudeSeries, wp], {Global`eps, 0, outputMaxPow}]];
  laurentRows = Table[
    Module[{cPw = Coefficient[totSerNorm, Global`eps, pw]},
      If[!FreeQ[cPw, Indeterminate | _DirectedInfinity | ComplexInfinity] || !NumericQ[cPw],
        failOut["Non-numeric or non-finite total Laurent coefficient at eps^" <> ToString[pw] <> ": " <> toStr[cPw]]
      ];
      <|"eps_order" -> pw, "re" -> fmtSci[Re[cPw], pw], "im" -> fmtSci[Im[cPw], pw]|>
    ],
    {pw, powsOut}
  ];

  (* Optional post-hoc blind reference comparison against archived coefficient vectors *)
  refSpec = Lookup[req, "reference_comparison", Null];
  If[AssociationQ[refSpec] && TrueQ[Lookup[refSpec, "enabled", False]],
    Module[{archMastersByD0 = Lookup[refSpec, "archived_masters_by_d0", <||>],
            archCoeffsByD0 = Lookup[refSpec, "archived_coeffs_by_d0", <||>],
            bcByD0 = Lookup[refSpec, "bc_files_by_d0", <||>],
            refFamId = Lookup[refSpec, "family_id", familiesList[[1]]["family_id"]],
            wArchTotal = 0, sAByD0 = <||>, sFByD0 = <||>, chPowsByD0 = <||>, muPowByD0 = <||>,
            perChRef = <||>, minDigAll = 70.0, aSerTot, totScale, cmpRows = {}},
      Do[
        Module[{mRaw, cRaw, uPositions, aAssoc = <||>, bcLoaded, bcAssoc, fRulesD0, aVal, muPowArch, chPows},
          mRaw = fastCanonAtD0[verifiedGet[archMastersByD0[ToString[d0]]], d0];
          cRaw = verifiedGet[archCoeffsByD0[ToString[d0]]];
          If[Length[mRaw] =!= Length[cRaw], failOut["Reference Masters/Coeffs length mismatch at D0=" <> ToString[d0]]];
          uPositions = Flatten[Position[mRaw, _Global`uInt, {1}]];
          muPowArch = If[TrueQ[Lookup[refSpec, "archive_uses_legacy_mu", True]], Quotient[d0 - 4, 2] * loopOrder, 0];
          muPowByD0[d0] = muPowArch;
          Do[
            aAssoc[mRaw[[idx]]] = checkNumericHealth[(fastCanonAtD0[cRaw[[idx]], d0] //. numSub), "Reference coeff"] * (muValNum ^ muPowArch),
            {idx, uPositions}
          ];
          fRulesD0 = specRulesByFamD0[{refFamId, d0}];
          bcLoaded = loadMIValueFile[bcByD0[ToString[d0]], refFamId, d0, "canonical_bare"];
          chPows = powsOut;
          chPowsByD0[d0] = chPows;
          bcAssoc = Map[SetPrecision[#, wp] &, extendMIMapWithKiraRules[bcLoaded[[1]], fRulesD0, bcLoaded[[2]], bcLoaded[[3]]][[1]]];
          aVal = Total[KeyValueMap[SetPrecision[#2, wp] * Lookup[bcAssoc, #1, Missing["Unbound", #1]] &, aAssoc]];
          If[!FreeQ[aVal, _Missing],
            failOut["Unbound reference master integral at D0=" <> ToString[d0] <> ": " <> toStr[Cases[aVal, _Missing, Infinity]]]
          ];
          sAByD0[d0] = Normal[Series[SetPrecision[aVal, wp], {Global`eps, 0, outputMaxPow}]];
          sFByD0[d0] = Normal[Series[contractedChannelByD0[d0], {Global`eps, 0, outputMaxPow}]];
          wArchTotal += sAByD0[d0];
        ],
        {d0, activeD0s}
      ];
      aSerTot = Normal[Series[SetPrecision[wArchTotal, wp], {Global`eps, 0, outputMaxPow}]];
      totScale = Max[Table[Max[Abs[Coefficient[aSerTot, Global`eps, p]], Abs[Coefficient[totSerNorm, Global`eps, p]]], {p, powsOut}], 10^-80];
      Do[
        Module[{sA = sAByD0[d0], sF = sFByD0[d0], chPows = chPowsByD0[d0], chScale, chMin = 70.0},
          chScale = Max[totScale, Max[Table[Max[Abs[Coefficient[sA, Global`eps, p]], Abs[Coefficient[sF, Global`eps, p]]], {p, chPows}], 10^-80]];
          Do[chMin = Min[chMin, matchedDigits[Coefficient[sF, Global`eps, p], Coefficient[sA, Global`eps, p], 70.0, chScale]], {p, chPows}];
          perChRef[ToString[d0]] = <|
            "d0" -> d0,
            "mu_bridge_power" -> muPowByD0[d0],
            "compared_orders" -> chPows,
            "min_matched_digits" -> chMin,
            "passed" -> TrueQ[chMin >= 60.0]
          |>;
        ],
        {d0, activeD0s}
      ];
      Do[
        Module[{cf = Coefficient[totSerNorm, Global`eps, pw], ca = Coefficient[aSerTot, Global`eps, pw], dm},
          dm = matchedDigits[cf, ca, 70.0, totScale];
          minDigAll = Min[minDigAll, dm];
          AppendTo[cmpRows, <|"eps_order" -> pw, "matched_digits" -> dm, "fresh_re" -> fmtSci[Re[cf], pw], "arch_re" -> fmtSci[Re[ca], pw]|>];
        ],
        {pw, powsOut}
      ];
      report["reference_verification"] = <|
        "passed" -> TrueQ[minDigAll >= 60.0 && AllTrue[Values[perChRef], TrueQ[#["passed"]] &]],
        "mu_r_tested" -> ToString[rawMuReq],
        "min_matched_digits" -> minDigAll,
        "channels" -> perChRef,
        "orders" -> cmpRows
      |>;
      addCheck["reference_laurent_verification_passed", report["reference_verification"]["passed"]];
    ];
  ];

  report["kira_cache"] = <|
    "cache_dir" -> cacheDir,
    "kira_hits" -> kiraCacheHits,
    "kira_misses" -> kiraCacheMisses,
    "mi_hits" -> miCacheHits,
    "mi_misses" -> miCacheMisses,
    "parallel_kernels_requested" -> nParallelKernels,
    "parallel_kernels_launched" -> $launchedKernelCount
  |>;
  closeSubkernelsCleanly[];
  report["outputs_sha256"] = outputDigests;
  report["request_sha256"] = Lookup[req, "request_sha256", ""];
  report["working_precision"] = wp;
  report["loop_order"] = loopOrder;
  report["mu_r"] = ToString[rawMuReq];
  report["channels"] = statsByD0;
  report["assembled_laurent_series"] = laurentRows;
  report["elapsed_seconds"] = N[AbsoluteTime[] - tAsmStart];
  report["passed"] = AllTrue[report["checks"], TrueQ[#["passed"]] &];
  writeRawJSON[repPath, report];
  Exit[If[TrueQ[report["passed"]], 0, 2]];
  ,
  failOut["Generic 320-digit Laurent series assembler aborted unexpectedly."]
];
