(* Hydrate complete per-family D0=4 master-integral value files from exact Pak-deduplicated
   AMFlow 2.0 C++ host evaluations. Strictly exact Symanzik (U,F) equivalence only:
   - Zero positional ordinal fallback: requires exact (source_family_id, source_indices) lookup.
   - Rejects empty masters, duplicate LHS/target tuples, shared output_wl_path, missing metadata,
     measure/loop_order/D0 mismatches, non-finite or MachinePrecision coefficients, and foreign symbols.
   - Normalizes eps -> Global`eps, verifies optional source values_wl_sha256 / source_numeric_identity,
     and truncates hydrated Laurent series cleanly to [-2*loop_order, minPow]. *)

$AllowInternet = False;
$HistoryLength = 0;
tStart = AbsoluteTime[];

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

writeRawJSON[path_String, data_] := Module[{dir = DirectoryName[path], js},
  If[StringQ[dir] && StringLength[dir] > 0 && !DirectoryQ[dir],
    CreateDirectory[dir, CreateIntermediateDirectories -> True]
  ];
  If[NameQ["Developer`WriteRawJSONString"],
    js = Quiet[Check[Developer`WriteRawJSONString[data, "Compact" -> False], $Failed]];
    If[StringQ[js],
      Export[path, js, "Text"];
      Return[path]
    ]
  ];
  Export[path, data, "RawJSON"]
];

canonEps[expr_] := expr /. {
  (s_Symbol /; Context[Unevaluated[s]] =!= "System`" &&
    MemberQ[{"ep", "eps", "\[Epsilon]"}, SymbolName[Unevaluated[s]]]) :> Global`eps
};

reqPath = Environment["HEP_HYDRATE_REQ"];
repPath = Environment["HEP_HYDRATE_REP"];
If[(!StringQ[reqPath] || StringLength[reqPath] == 0) && Length[$ScriptCommandLine] >= 2,
  reqPath = $ScriptCommandLine[[2]]
];
If[(!StringQ[repPath] || StringLength[repPath] == 0) && Length[$ScriptCommandLine] >= 3,
  repPath = $ScriptCommandLine[[3]]
];

report = <|
  "schema_version" -> "hep_agent.ws3_hydrate_d4.v1",
  "passed" -> False,
  "families" -> <||>
|>;

failOut[msg_String] := (
  report["error"] = msg;
  report["elapsed_seconds"] = N[AbsoluteTime[] - tStart];
  If[StringQ[repPath] && StringLength[repPath] > 0, writeRawJSON[repPath, report]];
  Print["HYDRATE_D4_ERROR: ", msg];
  Exit[2]
);

If[!StringQ[reqPath] || !FileExistsQ[reqPath], failOut["Missing request JSON"]];
req = readRawJSON[reqPath];
If[!AssociationQ[req], failOut["Invalid request JSON"]];

extractRuleKey[lhs_, fallbackFam_String] := Which[
  MatchQ[lhs, h_Symbol[_String, _List] /; SymbolName[Unevaluated[h]] === "CanonInt"] &&
    AllTrue[Last[lhs], IntegerQ[#] || (NumericQ[#] && FractionalPart[#] == 0) &],
    {First[lhs], Round /@ Last[lhs]},
  MatchQ[lhs, _Symbol[__Integer]] && StringLength[fallbackFam] > 0,
    {fallbackFam, Round /@ (List @@ lhs)},
  True,
    $Failed
];

validateRawLaurentExpr[expr_, ctxLabel_String] := Module[{extraSyms},
  If[!FreeQ[expr, Indeterminate | _DirectedInfinity | ComplexInfinity | $Failed],
    failOut["Non-finite coefficient in " <> ctxLabel]
  ];
  If[!FreeQ[expr, _?MachineNumberQ],
    failOut["MachinePrecision coefficient rejected in " <> ctxLabel]
  ];
  extraSyms = Complement[Cases[expr, _Symbol, Infinity], {Global`eps}];
  If[extraSyms =!= {},
    failOut["Unexpected symbolic leakage " <> ToString[extraSyms, InputForm] <> " in " <> ctxLabel]
  ];
];

truncateAndValidateSeries[expr_, loopOrd_Integer, minPow_Integer, reqPrec_Integer, ctxLabel_String] := Module[
  {ser, leadPow, cutPow, normExpr, coeffs, c},
  ser = Quiet[Check[Series[expr, {Global`eps, 0, minPow}], $Failed]];
  If[ser === $Failed || !FreeQ[ser, Indeterminate | _DirectedInfinity | ComplexInfinity | $Failed],
    failOut["Series expansion failed or non-finite in " <> ctxLabel]
  ];
  If[Head[ser] === SeriesData,
    leadPow = ser[[4]] / ser[[6]];
    cutPow = ser[[5]] / ser[[6]];
    If[leadPow < -2 * loopOrd,
      failOut["Spurious pole below eps^" <> ToString[-2 * loopOrd] <> " in " <> ctxLabel]
    ];
    If[Head[expr] === SeriesData && cutPow < minPow + 1,
      failOut["Source SeriesData cutoff O[eps]^" <> ToString[cutPow] <> " < required minPow+1 in " <> ctxLabel]
    ];
  ];
  normExpr = Expand[Normal[ser]];
  If[Exponent[normExpr, 1 / Global`eps] > 2 * loopOrd,
    failOut["Laurent pole deeper than -2*loop_order in " <> ctxLabel]
  ];
  coeffs = Table[Coefficient[normExpr, Global`eps, pw], {pw, -2 * loopOrd, minPow}];
  Do[
    c = coeffs[[k]];
    If[!NumericQ[c] || !FreeQ[c, Indeterminate | _DirectedInfinity | ComplexInfinity | $Failed],
      failOut["Non-numeric or non-finite Laurent coefficient in " <> ctxLabel]
    ];
    If[MachineNumberQ[c],
      failOut["MachinePrecision Laurent coefficient in " <> ctxLabel]
    ];
    If[!ExactNumberQ[c] && If[TrueQ[c == 0], Accuracy[c], Max[Precision[c], Accuracy[c]]] < reqPrec - 2,
      failOut[
        "Actual coefficient significance " <> ToString[N[If[TrueQ[c == 0], Accuracy[c], Max[Precision[c], Accuracy[c]]], 6]] <>
        " < required " <> ToString[reqPrec] <> " in " <> ctxLabel
      ]
    ];
  , {k, Length[coeffs]}];
  Expand[Sum[coeffs[[k]] * Global`eps^(-2 * loopOrd + k - 1), {k, Length[coeffs]}]]
];

srcCache = <||>;
loadSourcePack[rawPath_String] := Module[
  {path = ExpandFileName[rawPath], raw, reqMetaKeys, declFam, measureVal, d0Val, loopVal, precVal, powVal,
   rules, byFamIdx = <||>, seenIdx = <||>, ruleFams = {}, shaHex, pack},
  If[KeyExistsQ[srcCache, path], Return[srcCache[path]]];
  If[!FileExistsQ[path] || FileByteCount[path] == 0,
    failOut["Missing or empty source MI values file: " <> rawPath]
  ];
  shaHex = ToLowerCase[FileHash[path, "SHA256", "HexString"]];
  raw = Block[{$Context = "Global`", $ContextPath = {"System`", "Global`"}}, Quiet[Check[Get[path], $Failed]]];
  If[!AssociationQ[raw], failOut["Source MI values file is not an Association: " <> rawPath]];

  reqMetaKeys = {"d0", "loop_order", "precision_goal", "max_laurent_pow", "measure"};
  Do[
    If[!KeyExistsQ[raw, mk],
      failOut["Missing required metadata key '" <> mk <> "' in source MI file: " <> rawPath]
    ],
    {mk, reqMetaKeys}
  ];

  measureVal = raw["measure"];
  If[measureVal =!= "canonical_bare",
    failOut["Unsupported or mismatched measure '" <> ToString[measureVal] <> "' in " <> rawPath <> " (expected canonical_bare)"]
  ];
  If[!IntegerQ[raw["d0"]] || !IntegerQ[raw["loop_order"]] || !IntegerQ[raw["precision_goal"]] || !IntegerQ[raw["max_laurent_pow"]],
    failOut["Non-integer metadata in source MI file: " <> rawPath]
  ];
  d0Val = raw["d0"];
  loopVal = raw["loop_order"];
  precVal = raw["precision_goal"];
  powVal = raw["max_laurent_pow"];
  If[precVal < 15, failOut["Invalid source precision_goal < 15 in " <> rawPath]];

  declFam = If[KeyExistsQ[raw, "family_id"] && StringQ[raw["family_id"]], StringTrim[raw["family_id"]], ""];
  rules = Lookup[raw, "canonical_rules", $Failed];
  If[!ListQ[rules] || Length[rules] == 0, failOut["Empty or invalid canonical_rules in " <> rawPath]];

  Do[
    If[!MatchQ[item, _Rule | _RuleDelayed],
      failOut["Non-rule entry in canonical_rules of " <> rawPath]
    ];
    Module[{rk = extractRuleKey[First[item], declFam], lhsFam, idx, val},
      If[rk === $Failed || !ListQ[rk[[2]]] || Length[rk[[2]]] == 0,
        failOut["Unrecognized LHS integral rule in " <> rawPath <> ": " <> ToString[First[item], InputForm]]
      ];
      {lhsFam, idx} = rk;
      If[StringLength[declFam] > 0 && lhsFam =!= declFam,
        failOut["LHS family_id '" <> lhsFam <> "' != declared family_id '" <> declFam <> "' in " <> rawPath]
      ];
      If[KeyExistsQ[byFamIdx, {lhsFam, idx}] || KeyExistsQ[seenIdx, idx],
        failOut["Duplicate LHS master tuple " <> ToString[idx] <> " in " <> rawPath]
      ];
      val = canonEps[Last[item]];
      validateRawLaurentExpr[val, rawPath <> " master " <> ToString[idx]];
      byFamIdx[{lhsFam, idx}] = val;
      seenIdx[idx] = True;
      If[!MemberQ[ruleFams, lhsFam], AppendTo[ruleFams, lhsFam]];
    ],
    {item, rules}
  ];

  pack = <|
    "path" -> path,
    "sha256" -> shaHex,
    "family_id" -> declFam,
    "rule_families" -> ruleFams,
    "numeric_identity" -> If[KeyExistsQ[raw, "numeric_identity"] && StringQ[raw["numeric_identity"]], raw["numeric_identity"], ""],
    "ordered_masters" -> If[KeyExistsQ[raw, "ordered_masters"] && ListQ[raw["ordered_masters"]], (Round /@ #) & /@ raw["ordered_masters"], {}],
    "d0" -> d0Val,
    "loop_order" -> loopVal,
    "precision_goal" -> precVal,
    "max_laurent_pow" -> powVal,
    "by_fam_idx" -> byFamIdx
  |>;
  srcCache[path] = pack;
  pack
];

CheckAbort[
  famItems = Lookup[req, "families", {}];
  If[!ListQ[famItems] || Length[famItems] == 0, failOut["No families in hydration request"]];

  seenOutPaths = <||>;
  seenTargetFamIds = <||>;

  Do[
    If[!AssociationQ[f], failOut["Invalid family specification in hydration request"]];
    Module[{fid = Lookup[f, "family_id", ""], topo = Lookup[f, "kira_topology", ""],
            d0 = Round[Lookup[f, "d0", 4]], loopOrd = Round[Lookup[f, "loop_order", 2]],
            numId = Lookup[f, "numeric_identity", ""],
            reqPow = Round[Lookup[f, "required_max_laurent_pow", 2]],
            reqPrec = Round[Lookup[f, "required_precision_goal", 70]],
            outWlRaw = Lookup[f, "output_wl_path", ""], outWl, outDir,
            entries = Lookup[f, "masters", $Failed],
            seenTargetIdx = <||>, rawVals = {}, orderedOut = {}, rulesOut = {},
            minPow = Infinity, minPrec = Infinity, singlePack = Null, multiSource = False},

      If[!StringQ[fid] || StringLength[StringTrim[fid]] == 0, failOut["Empty family_id in hydration request"]];
      If[KeyExistsQ[seenTargetFamIds, fid], failOut["Duplicate family_id in hydration request: " <> fid]];
      seenTargetFamIds[fid] = True;

      If[!StringQ[outWlRaw] || StringLength[StringTrim[outWlRaw]] == 0,
        failOut["Missing output_wl_path for family " <> fid]
      ];
      outWl = ExpandFileName[outWlRaw];
      If[KeyExistsQ[seenOutPaths, outWl],
        failOut["Shared output_wl_path collision between '" <> seenOutPaths[outWl] <> "' and '" <> fid <> "': " <> outWlRaw]
      ];
      seenOutPaths[outWl] = fid;

      If[!ListQ[entries] || Length[entries] == 0,
        failOut["Empty masters list refused for family " <> fid]
      ];

      outDir = DirectoryName[outWl];
      If[StringQ[outDir] && StringLength[outDir] > 0 && !DirectoryQ[outDir],
        CreateDirectory[outDir, CreateIntermediateDirectories -> True]
      ];

      Do[
        If[!AssociationQ[e], failOut["Invalid master entry in family " <> fid]];
        Module[{tIdxRaw = Lookup[e, "target_indices", Null], sPathRaw = Lookup[e, "source_wl_path", ""],
                sIdxRaw = Lookup[e, "source_indices", Null], sFamReq = Lookup[e, "source_family_id", ""],
                expSha = Lookup[e, "values_wl_sha256", Lookup[e, "source_values_wl_sha256", ""]],
                expSrcNid = Lookup[e, "source_numeric_identity", ""],
                tIdx, sIdx, pack, effSrcFam, val},
          If[!ListQ[tIdxRaw] || Length[tIdxRaw] == 0,
            failOut["Missing or empty target_indices in family " <> fid]
          ];
          If[!ListQ[sIdxRaw] || Length[sIdxRaw] == 0,
            failOut["Missing explicit source_indices (positional fallback is forbidden) in family " <> fid]
          ];
          If[!StringQ[sPathRaw] || StringLength[StringTrim[sPathRaw]] == 0,
            failOut["Missing source_wl_path in family " <> fid]
          ];
          If[ExpandFileName[sPathRaw] === outWl,
            failOut["output_wl_path cannot overwrite source_wl_path for family " <> fid]
          ];
          tIdx = Round /@ tIdxRaw;
          sIdx = Round /@ sIdxRaw;
          If[KeyExistsQ[seenTargetIdx, tIdx],
            failOut["Duplicate target_indices " <> ToString[tIdx] <> " in family " <> fid]
          ];
          seenTargetIdx[tIdx] = True;

          pack = loadSourcePack[sPathRaw];
          If[singlePack === Null, singlePack = pack, If[pack["path"] =!= singlePack["path"], multiSource = True]];

          If[StringQ[expSha] && StringLength[StringTrim[expSha]] > 0,
            If[pack["sha256"] =!= ToLowerCase[StringTrim[expSha]],
              failOut["Source values_wl_sha256 mismatch for " <> sPathRaw <> " in family " <> fid]
            ]
          ];
          If[StringQ[expSrcNid] && StringLength[StringTrim[expSrcNid]] > 0,
            If[pack["numeric_identity"] =!= StringTrim[expSrcNid],
              failOut["Source numeric_identity mismatch for " <> sPathRaw <> " in family " <> fid]
            ]
          ];

          If[pack["d0"] =!= d0,
            failOut["D0 mismatch hydrating " <> fid <> ": expected " <> ToString[d0] <> ", got " <> ToString[pack["d0"]]]
          ];
          If[pack["loop_order"] =!= loopOrd,
            failOut["loop_order mismatch hydrating " <> fid <> ": expected " <> ToString[loopOrd] <> ", got " <> ToString[pack["loop_order"]]]
          ];

          effSrcFam = Which[
            StringQ[sFamReq] && StringLength[StringTrim[sFamReq]] > 0, StringTrim[sFamReq],
            StringLength[pack["family_id"]] > 0, pack["family_id"],
            Length[pack["rule_families"]] == 1, First[pack["rule_families"]],
            True, ""
          ];
          If[StringLength[effSrcFam] == 0,
            failOut["Unable to bind unambiguous source_family_id for " <> sPathRaw <> " in family " <> fid]
          ];
          If[StringLength[pack["family_id"]] > 0 && effSrcFam =!= pack["family_id"],
            failOut["Requested source_family_id '" <> effSrcFam <> "' != file family_id '" <> pack["family_id"] <> "'"]
          ];

          If[!KeyExistsQ[pack["by_fam_idx"], {effSrcFam, sIdx}],
            failOut[
              "Missing exact source MI (" <> effSrcFam <> ", " <> ToString[sIdx] <> ") in " <>
              sPathRaw <> " while hydrating " <> fid <> " master " <> ToString[tIdx]
            ]
          ];
          val = pack["by_fam_idx"][{effSrcFam, sIdx}];
          minPow = Min[minPow, pack["max_laurent_pow"]];
          minPrec = Min[minPrec, pack["precision_goal"]];
          AppendTo[orderedOut, tIdx];
          AppendTo[rawVals, val];
        ],
        {e, entries}
      ];

      (* Guard against stamping a mismatched target numeric_identity onto an identical same-family basis *)
      If[!multiSource && singlePack =!= Null && singlePack["family_id"] === fid &&
         singlePack["ordered_masters"] === orderedOut &&
         StringLength[numId] > 0 && StringLength[singlePack["numeric_identity"]] > 0 &&
         singlePack["numeric_identity"] =!= numId,
        failOut["Cross-identity stamp refused for same-family basis in " <> fid]
      ];

      If[minPow < reqPow,
        failOut["Hydrated max_laurent_pow=" <> ToString[minPow] <> " < required " <> ToString[reqPow] <> " for " <> fid]
      ];
      If[minPrec < reqPrec,
        failOut["Hydrated precision_goal=" <> ToString[minPrec] <> " < required " <> ToString[reqPrec] <> " for " <> fid]
      ];

      rulesOut = Table[
        Global`CanonInt[fid, orderedOut[[mi]]] ->
          truncateAndValidateSeries[
            rawVals[[mi]],
            loopOrd,
            minPow,
            reqPrec,
            fid <> " master " <> ToString[orderedOut[[mi]]]
          ],
        {mi, Length[orderedOut]}
      ];

      Put[<|
        "schema_version" -> "hep_agent.ws2_mi_values.v1",
        "family_id" -> fid,
        "kira_topology" -> topo,
        "numeric_identity" -> numId,
        "measure" -> "canonical_bare",
        "d0" -> d0,
        "loop_order" -> loopOrd,
        "precision_goal" -> minPrec,
        "eps_order" -> 2 * loopOrd + minPow,
        "max_laurent_pow" -> minPow,
        "ordered_masters" -> orderedOut,
        "canonical_rules" -> rulesOut,
        "hydrated_from_pak_pool" -> True
      |>, outWlRaw];
      report["families"][fid] = <|
        "family_id" -> fid,
        "kira_topology" -> topo,
        "output_wl_path" -> outWlRaw,
        "master_count" -> Length[orderedOut],
        "precision_goal" -> minPrec,
        "max_laurent_pow" -> minPow,
        "passed" -> (FileExistsQ[outWlRaw] && FileByteCount[outWlRaw] > 0)
      |>;
    ],
    {f, famItems}
  ];
  report["source_files_loaded"] = Length[srcCache];
  report["family_count"] = Length[famItems];
  report["elapsed_seconds"] = N[AbsoluteTime[] - tStart];
  report["passed"] = AllTrue[Values[report["families"]], TrueQ[#["passed"]] &];
  If[StringQ[repPath] && StringLength[repPath] > 0, writeRawJSON[repPath, report]];
  Exit[If[TrueQ[report["passed"]], 0, 2]];
  ,
  failOut["Hydration script aborted unexpectedly."]
];
