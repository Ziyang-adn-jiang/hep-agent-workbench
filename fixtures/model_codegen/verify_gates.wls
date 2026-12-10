(* Independent Adversarial Physics & Clean-Room Verification Suite for SMbgfQCD_CMS_2Loop.mod.
   Strictly read-only against installed HEP packages and generated models.
   Offline-safe (-noinit -noprompt): $AllowInternet = False, $HistoryLength = 0.
   Supported modes (via HEP_VERIFY_REQUEST JSON "mode" or HEP_VERIFY_GATE env):
     - "gate0"        : Clean-room audit & FeynArts + ABISS CTOrder = 0, 1, 2 loading contract
     - "gate1"        : Independent 100% official native SMbgf + QCD CT1 calibration
     - "gate2"        : CMS AST scan (zero illegal Re/Im/Conjugate outside CKM) &
                        1st/2nd-order tree propagator shift vs CreateCTTopologies calibration
     - "gate3"        : Zero-integral symbolic 2-loop renormalized BGF Ward identities
                        (A-f-fbar, Z-f-fbar, A-W+-W-, Z-H-Z)
     - "gate4_1loop"  : 1-loop multi-process UV pole (< 10^-70) & quantum gauge xi_Q=1<->2 (< 10^-70)
     - "gate4_2loop_a": 2-loop mixed O(alpha^2 alpha_s) zero-IR pure-UV propagator & off-shell vertex (< 10^-70)
     - "gate4_2loop_b": 2-loop on-shell final-state vertex with exact abelianized FNPY IR operator (< 10^-70)
     - "gate5"        : Post-hoc blind cross-check (requires gates_0_to_4_passed == True; path from request)
*)

$AllowInternet = False;
$HistoryLength = 0;
vgStart = AbsoluteTime[];

(* ---------------------------------------------------------------------------
   Core JSON I/O, formatting, and safe evaluation helpers
   --------------------------------------------------------------------------- *)
vgReadRawJSON[path_String] := Module[{res, txt},
  If[!FileExistsQ[path], Return[$Failed]];
  If[StringEndsQ[path, ".m" | ".wl"],
    Return[Quiet[Check[Get[path], $Failed]]]
  ];
  res = Quiet[Check[Developer`ReadRawJSONFile[path], $Failed]];
  If[AssociationQ[res] || ListQ[res], Return[res]];
  txt = Quiet[Check[ReadString[path], $Failed]];
  If[StringQ[txt] && NameQ["Developer`ReadRawJSONString"],
    res = Quiet[Check[Developer`ReadRawJSONString[txt], $Failed]];
    If[AssociationQ[res] || ListQ[res], Return[res]]
  ];
  Quiet[Check[Import[path, "RawJSON"], $Failed]]
];

vgWriteRawJSON[path_String, data_] := Module[{dir = DirectoryName[path], res, st, txt},
  If[StringQ[dir] && StringLength[dir] > 0 && !DirectoryQ[dir],
    CreateDirectory[dir, CreateIntermediateDirectories -> True]
  ];
  If[StringEndsQ[path, ".m"],
    Put[data, path],
    res = Quiet[Check[Developer`WriteRawJSONFile[path, data], $Failed]];
    If[res === $Failed,
      txt = Quiet[Check[Developer`WriteRawJSONString[data], $Failed]];
      If[StringQ[txt],
        st = OpenWrite[path, CharacterEncoding -> "UTF-8"];
        WriteString[st, txt];
        Close[st],
        Export[path, data, "RawJSON"]
      ]
    ]
  ]
];

vgStr[x_] := ToString[x, InputForm, PageWidth -> Infinity];
vgHeadName[x_] := If[AtomQ[x], "", If[Head[Head[x]] === Symbol, SymbolName[Head[x]], ToString[Head[x]]]];
vgIsHead[x_, nm_String] := !AtomQ[x] && Head[Head[x]] === Symbol && SymbolName[Head[x]] === nm;

vgFormatMag[x_, digits_Integer:16] := Module[{nx},
  If[TrueQ[x === 0], Return["0"]];
  nx = Quiet[Check[N[Abs[x], Max[digits + 12, 85]], $Failed]];
  If[!NumericQ[nx], Return["NON_NUMERIC:" <> vgStr[x]]];
  If[TrueQ[nx === 0], Return["0"]];
  If[TrueQ[nx == 0],
    If[Accuracy[nx] >= 75, Return["0"], Return[ToString[CForm[N[10^(-Accuracy[nx]), 6]]]]]
  ];
  ToString[CForm[N[nx, digits]]]
];

vgMatchedDigits[newVal_, oldVal_, wp_Integer:90, cap_Real:85.0] := Module[{diff, scale, ratio},
  diff = N[Abs[newVal - oldVal], wp];
  scale = Max[N[Abs[oldVal], wp], N[Abs[newVal], wp], N[10^(-wp), wp]];
  If[TrueQ[diff == 0], Return[cap]];
  ratio = diff / scale;
  If[TrueQ[ratio <= 0], Return[cap]];
  N[Min[cap, -Log10[ratio]], 12]
];

vgParseExpr[val_] := Which[
  IntegerQ[val] || Head[val] === Rational, val,
  MachineNumberQ[val], Rationalize[val, 0],
  NumericQ[val], val,
  StringQ[val],
    Block[{$Context = "Global`", $ContextPath = {"System`", "Global`"}},
      ToExpression[StringTrim[val], InputForm]
    ],
  True, $Failed
];

vgReqPath = Environment["HEP_VERIFY_REQUEST"];
vgRepPath = Environment["HEP_VERIFY_REPORT"];
If[(!StringQ[vgReqPath] || StringLength[vgReqPath] == 0) && Length[$ScriptCommandLine] >= 2,
  vgReqPath = $ScriptCommandLine[[2]]
];
If[(!StringQ[vgRepPath] || StringLength[vgRepPath] == 0) && Length[$ScriptCommandLine] >= 3,
  vgRepPath = $ScriptCommandLine[[3]]
];

If[!StringQ[vgReqPath] || !FileExistsQ[vgReqPath],
  Print["VERIFY_GATES_ERROR: Missing HEP_VERIFY_REQUEST file: ", ToString[vgReqPath]];
  Exit[2]
];
If[!StringQ[vgRepPath] || StringLength[vgRepPath] == 0,
  Print["VERIFY_GATES_ERROR: Missing HEP_VERIFY_REPORT path."];
  Exit[2]
];

vgReq = vgReadRawJSON[vgReqPath];
If[!AssociationQ[vgReq],
  Print["VERIFY_GATES_ERROR: Failed to parse request JSON: ", vgReqPath];
  Exit[2]
];

vgMode = Lookup[vgReq, "mode", Environment["HEP_VERIFY_GATE"]];
vgReport = <|
  "schema_version" -> "bgf_cms_2loop.verify_gates.v1",
  "mode" -> vgMode,
  "passed" -> False,
  "checks" -> {},
  "details" -> <||>
|>;

vgAddCheck[name_String, ok_, extra_Association:<||>] := (
  vgReport["checks"] = Append[
    vgReport["checks"],
    Join[<|"name" -> name, "passed" -> TrueQ[ok]|>, extra]
  ];
);

vgFinish[exitOnFail_:True] := Module[{allOk},
  allOk = Length[vgReport["checks"]] > 0 && AllTrue[vgReport["checks"], TrueQ[#["passed"]] &];
  vgReport["passed"] = allOk;
  vgReport["elapsed_seconds"] = N[AbsoluteTime[] - vgStart];
  vgWriteRawJSON[vgRepPath, vgReport];
  Exit[If[allOk || !exitOnFail, 0, 2]]
];

vgFail[msg_String] := (
  vgReport["error"] = msg;
  vgReport["passed"] = False;
  vgReport["elapsed_seconds"] = N[AbsoluteTime[] - vgStart];
  vgWriteRawJSON[vgRepPath, vgReport];
  Print["VERIFY_GATES_ERROR: ", msg];
  Exit[2]
);

(* Model path normalizer: FeynArts expects path without .mod / .gen suffix *)
vgStripSuffix[path_String, suffix_String] :=
  If[StringEndsQ[path, suffix], StringDrop[path, -StringLength[suffix]], path];

(* Pure-kernel warning capture via $Messages stream (avoids Wolfram 14 EvaluationData paclet SIGSEGV with MathLink/FormCalc) *)
vgWarnSeq = 0;
SetAttributes[vgCaptureWarnings, HoldFirst];
vgCaptureWarnings[expr_, workDir_String] := Module[
  {logPath, st, origMsgs, val, txt, lines},
  vgWarnSeq++;
  logPath = FileNameJoin[{workDir, "vg_warn_" <> ToString[vgWarnSeq] <> ".log"}];
  st = OpenWrite[logPath];
  origMsgs = $Messages;
  $Messages = {st};
  val = expr;
  $Messages = origMsgs;
  Close[st];
  txt = If[FileExistsQ[logPath] && FileByteCount[logPath] > 0, ReadString[logPath], ""];
  txt = If[StringQ[txt], StringTrim[txt], ""];
  lines = If[StringLength[txt] > 0, Select[StringSplit[txt, "\n"], StringLength[StringTrim[#]] > 0 &], {}];
  <|"Result" -> val, "Success" -> True, "MessagesText" -> lines|>
];

vgLoadABISSAndModel[abissPath_String, workDir_String, modelPath_String, genericPath_String] := Module[
  {evalLoad, modelStem, genStem, dirMod, dirGen},
  If[!FileExistsQ[abissPath], vgFail["ABISS not found: " <> abissPath]];
  If[!FileExistsQ[modelPath], vgFail["Model file not found: " <> modelPath]];
  If[!FileExistsQ[genericPath], vgFail["Generic model file not found: " <> genericPath]];
  If[!DirectoryQ[FileNameJoin[{workDir, "input"}]],
    CreateDirectory[FileNameJoin[{workDir, "input"}], CreateIntermediateDirectories -> True]
  ];
  SetDirectory[workDir];

  dirMod = DirectoryName[ExpandFileName[modelPath]];
  dirGen = DirectoryName[ExpandFileName[genericPath]];
  modelStem = vgStripSuffix[ExpandFileName[modelPath], ".mod"];
  genStem = vgStripSuffix[ExpandFileName[genericPath], ".gen"];

  Symbol["FeynArts`Discard"];
  evalLoad = vgCaptureWarnings[
    Block[{Print = Null &},
      Get[abissPath];
      ABISS`SetPath[workDir <> "/"];
      FeynArts`$FAVerbose = 0;
      If[ValueQ[FeynArts`$ModelPath],
        FeynArts`$ModelPath = DeleteDuplicates[Join[{dirMod, dirGen}, Flatten[{FeynArts`$ModelPath}]]]
      ];
      SetOptions[FeynArts`InsertFields,
        FeynArts`Model -> modelStem,
        FeynArts`GenericModel -> genStem,
        FeynArts`InsertionLevel -> {FeynArts`Particles},
        FeynArts`Restrictions -> {Global`NoQuarkMixing}
      ];
      FeynArts`InitializeModel[modelStem, FeynArts`GenericModel -> genStem]
    ],
    workDir
  ];
  <|
    "model_stem" -> modelStem,
    "generic_stem" -> genStem,
    "eval_data" -> evalLoad,
    "messages" -> Lookup[evalLoad, "MessagesText", {}]
  |>
];

(* ---------------------------------------------------------------------------
   AST / Model File Parsing Helpers (Context-Isolated, Zero Side-Effects)
   --------------------------------------------------------------------------- *)
vgForbiddenHeads = {"Re", "Im", "Conjugate", "ComplexConjugate", "Abs", "ConjugateTranspose"};

vgIsCKMArg[arg_] := Module[{nm},
  Which[
    AtomQ[arg],
      Head[arg] === Symbol && MemberQ[{"CKM", "CKMC"}, SymbolName[arg]],
    True,
      nm = vgHeadName[arg];
      MemberQ[{"CKM", "CKMC", "IndexDelta"}, nm] ||
        (nm === "Times" && AllTrue[List @@ arg, vgIsCKMArg]) ||
        (nm === "Power" && Length[arg] == 2 && vgIsCKMArg[arg[[1]]])
  ]
];

vgScanHeldForIllegalReImConj[heldExpr_, sourceLabel_String] := Module[{hits = {}, rawHits},
  rawHits = Cases[
    heldExpr,
    expr : (h_Symbol[args___]) /; MemberQ[vgForbiddenHeads, SymbolName[h]] :>
      HoldComplete[expr],
    {0, Infinity},
    Heads -> False
  ];
  Do[
    Module[{headSym, headName, argList, allowed = False, exprStr},
      headSym = Extract[hExpr, {1, 0}, HoldComplete];
      headName = SymbolName[ReleaseHold[headSym]];
      argList = Extract[hExpr, {1}, Function[z, HoldComplete[z], HoldAllComplete]];
      If[MemberQ[{"Conjugate", "ComplexConjugate"}, headName],
        (* Extract argument inside HoldComplete without evaluating *)
        allowed = MatchQ[
          hExpr,
          HoldComplete[_[(ckm_Symbol[_, _] /; MemberQ[{"CKM", "CKMC"}, SymbolName[ckm]])]] |
          HoldComplete[_[(ckm_Symbol /; MemberQ[{"CKM", "CKMC"}, SymbolName[ckm]])]]
        ];
      ];
      If[!allowed,
        exprStr = StringTake[vgStr[hExpr], UpTo[240]];
        AppendTo[hits, <|
          "source" -> sourceLabel,
          "head" -> headName,
          "expression" -> exprStr
        |>]
      ];
    ],
    {hExpr, rawHits}
  ];
  DeleteDuplicates[hits]
];

(* Canonicalize a FeynArts coupling key C[f1, f2, ...] by field head & indices, context-agnostically *)
vgCanonicalCouplingKey[cExpr_] := Module[{args, normArg},
  normArg[a_] := (a /. s_Symbol /; Context[s] =!= "System`" :> Symbol["VGKey`" <> SymbolName[s]]) /. {
    z_ /; vgIsHead[z, "Index"] :> Global`vgCanonIdx[z[[1]], 0]
  };
  args = Sort[normArg /@ (List @@ cExpr)];
  Apply[Global`CanonicalC, args]
];

(* Load M$CouplingMatrices from a .mod or .m file inside an isolated context *)
vgExtractCouplingTable[filePath_String, tag_String] := Module[
  {ctx = "VGModel`" <> tag <> "`", tbl = <||>, raw, held, lhs, rhs, key},
  If[!FileExistsQ[filePath], vgFail["Coupling source missing: " <> filePath]];
  Block[
    {$Context = ctx,
     $ContextPath = {ctx, "FeynArts`", "Global`", "System`"},
     FeynArts`M$CouplingMatrices, FeynArts`M$ClassesDescription,
     FeynArts`M$Parameters, FeynArts`M$LastModelRules},
    FeynArts`M$CouplingMatrices = {};
    Get[filePath];
    raw = FeynArts`M$CouplingMatrices;
    If[!ListQ[raw] || Length[raw] == 0,
      (* Fallback: check symbol in local context *)
      If[ListQ[Symbol[ctx <> "M$CouplingMatrices"]],
        raw = Symbol[ctx <> "M$CouplingMatrices"]
      ]
    ];
    Do[
      If[(Head[entry] === Equal || Head[entry] === Rule) && Length[entry] == 2,
        lhs = entry[[1]];
        rhs = entry[[2]];
        key = vgCanonicalCouplingKey[lhs];
        tbl[key] = <|
          "raw_lhs" -> vgStr[lhs],
          "arity" -> Length[lhs],
          "matrix" -> rhs
        |>
      ],
      {entry, raw}
    ];
  ];
  tbl
];

(* Normalize symbols from arbitrary private/FeynArts contexts into Global` by SymbolName *)
vgToGlobalSymbols[expr_] := expr /. s_Symbol /; (
  Context[s] =!= "System`" && Context[s] =!= "FeynArts`" && Context[s] =!= "ABISS`"
) :> Symbol["Global`" <> SymbolName[s]];

(* Standard trigonometric & mass-ratio reduction for symbolic checks *)
vgTrigReduce[expr_, mwSym_:Global`mw, mzSym_:Global`mz, cwSym_:Global`cw, swSym_:Global`sw] := Module[
  {rat, num, den, rem},
  If[TrueQ[expr === 0], Return[0]];
  rat = Together[Expand[expr] /. {
    mwSym -> cwSym * mzSym,
    Global`MW -> cwSym * mzSym,
    Global`MZ -> mzSym,
    Global`CW -> cwSym,
    Global`SW -> swSym,
    Global`CW2 -> cwSym^2,
    Global`SW2 -> swSym^2,
    Global`MW2 -> cwSym^2 * mzSym^2,
    Global`MZ2 -> mzSym^2
  }];
  If[TrueQ[rat === 0], Return[0]];
  num = Numerator[rat];
  den = Denominator[rat];
  rem = PolynomialRemainder[Expand[num], swSym^2 + cwSym^2 - 1, swSym];
  den = PolynomialRemainder[Expand[den], swSym^2 + cwSym^2 - 1, swSym];
  Simplify[Factor[rem / den]]
];

(* ---------------------------------------------------------------------------
   GATE 0: Clean-Room Audit & FeynArts + ABISS CTOrder = 0, 1, 2 Loading
   --------------------------------------------------------------------------- *)
If[vgMode === "gate0",
  Module[
    {abissPath, workDir, modelPath, genPath, cleanFiles, crHits = {},
     loaded, loadMsgs, testProcs, ct0Res, ct1Res, ct2Res, allMsgs = {},
     badTokens, evalData, amps, ct2NonEmptyCount = 0},
    abissPath = Lookup[vgReq, "abiss_path", "/opt/hep/abiss/Abiss.m"];
    workDir = Lookup[vgReq, "work_dir", DirectoryName[vgRepPath]];
    modelPath = Lookup[vgReq, "model_path", ""];
    genPath = Lookup[vgReq, "generic_model_path", ""];
    cleanFiles = Lookup[vgReq, "clean_room_files", {}];

    (* 0.1 Clean-room text scan of requested files *)
    Module[{forbidTok = Lookup[vgReq, "forbidden_token", FromCharacterCode[{97, 110, 103, 108, 101, 114, 102, 105, 115, 104}]]},
      Do[
        If[FileExistsQ[fp],
          Module[{txt = ReadString[fp], cnt},
            cnt = StringCount[txt, forbidTok, IgnoreCase -> True];
            If[cnt > 0, AppendTo[crHits, <|"file" -> fp, "hits" -> cnt|>]]
          ]
        ],
        {fp, cleanFiles}
      ];
    ];
    vgAddCheck["gate0_clean_room_zero_forbidden_refs", Length[crHits] == 0,
      <|"files_scanned" -> Length[cleanFiles], "hits" -> crHits|>];

    (* 0.2 Load SMbgfQCD_CMS_2Loop.mod in FeynArts + ABISS with zero warnings *)
    loaded = vgLoadABISSAndModel[abissPath, workDir, modelPath, genPath];
    loadMsgs = loaded["messages"];
    allMsgs = Join[allMsgs, loadMsgs];
    vgAddCheck["gate0_model_loads_without_warnings", Length[loadMsgs] == 0,
      <|"warning_count" -> Length[loadMsgs], "warnings" -> loadMsgs|>];

    (* 0.3 Test CTOrder = 0, 1, 2 diagram generation and ABISS ExtractAmplitude *)
    testProcs = <|
      "ee_bb" -> ({FeynArts`F[2, {1}], -FeynArts`F[2, {1}]} -> {FeynArts`F[4, {3}], -FeynArts`F[4, {3}]}),
      "ee_tt" -> ({FeynArts`F[2, {1}], -FeynArts`F[2, {1}]} -> {FeynArts`F[3, {3}], -FeynArts`F[3, {3}]}),
      "ee_mumu" -> ({FeynArts`F[2, {1}], -FeynArts`F[2, {1}]} -> {FeynArts`F[2, {2}], -FeynArts`F[2, {2}]}),
      "ee_ZH" -> ({FeynArts`F[2, {1}], -FeynArts`F[2, {1}]} -> {FeynArts`V[20], FeynArts`S[10]}),
      "ee_WW" -> ({FeynArts`F[2, {1}], -FeynArts`F[2, {1}]} -> {FeynArts`V[30], -FeynArts`V[30]})
    |>;
    ct0Res = <||>; ct1Res = <||>; ct2Res = <||>;

    Do[
      Module[{prc = testProcs[pname], runOrd},
        runOrd[ord_Integer] := Module[{ev, t, ins, fa, ex, ok, bad, nNonZero},
          ev = vgCaptureWarnings[
            Block[{Print = Null &},
              t = If[ord == 0,
                FeynArts`CreateTopologies[0, 2 -> 2],
                Select[FeynArts`CreateTopologies[0, 2 -> 2, FeynArts`CTOrder -> ord, FeynArts`ExcludeTopologies -> {FeynArts`Tadpoles}],
                  FreeQ[#, FeynArts`Vertex[1, _]] &]
              ];
              ins = FeynArts`InsertFields[t, prc];
              fa = FeynArts`CreateFeynAmp[ins, FeynArts`GaugeRules -> {_FeynArts`GaugeXi -> 1}];
              ex = ABISS`ExtractAmplitude[fa];
              {Length[fa], ex}
            ],
            workDir
          ];
          allMsgs = Join[allMsgs, Lookup[ev, "MessagesText", {}]];
          If[!TrueQ[Lookup[ev, "Success", False]] || !ListQ[ev["Result"]],
            Return[<|"ok" -> False, "diagram_count" -> 0, "nonzero_count" -> 0, "messages" -> Lookup[ev, "MessagesText", {}]|>]
          ];
          amps = ev["Result"][[2]];
          bad = !FreeQ[amps, $Failed | Indeterminate | ComplexInfinity | DirectedInfinity];
          nNonZero = Count[amps, z_ /; !TrueQ[z === 0]];
          ok = !bad && Length[Lookup[ev, "MessagesText", {}]] == 0 && ev["Result"][[1]] > 0 && nNonZero > 0;
          If[ord == 2 && nNonZero > 0, ct2NonEmptyCount += nNonZero];
          <|"ok" -> ok, "diagram_count" -> ev["Result"][[1]], "nonzero_count" -> nNonZero, "bad_tokens" -> bad|>
        ];
        ct0Res[pname] = runOrd[0];
        ct1Res[pname] = runOrd[1];
        ct2Res[pname] = runOrd[2];
      ],
      {pname, Keys[testProcs]}
    ];

    (* Also verify 1 -> 0 tadpole and 1 -> 1 2-point CTs at CTOrder = 1 and CTOrder = 2 *)
    Module[{twoPtProcs, twoPtRes = <||>},
      twoPtProcs = <|
        "H_tadpole" -> {1 -> 0, {FeynArts`S[10]} -> {}},
        "AA_2pt" -> {1 -> 1, {FeynArts`V[10]} -> {FeynArts`V[10]}},
        "AZ_2pt" -> {1 -> 1, {FeynArts`V[10]} -> {FeynArts`V[20]}},
        "ZZ_2pt" -> {1 -> 1, {FeynArts`V[20]} -> {FeynArts`V[20]}},
        "WW_2pt" -> {1 -> 1, {FeynArts`V[30]} -> {FeynArts`V[30]}},
        "HH_2pt" -> {1 -> 1, {FeynArts`S[10]} -> {FeynArts`S[10]}},
        "bb_2pt" -> {1 -> 1, {FeynArts`F[4, {3}]} -> {FeynArts`F[4, {3}]}}
      |>;
      Do[
        Module[{spec = twoPtProcs[k], ordRes = <||>},
          Do[
            Module[{ev, t, ins, fa, ex, bad, nNonZero},
              ev = vgCaptureWarnings[
                Block[{Print = Null &},
                  t = If[spec[[1]] === (1 -> 0),
                    Select[FeynArts`CreateCTTopologies[ord, 1 -> 0], FreeQ[#, FeynArts`Propagator[FeynArts`Loop[_]]] &],
                    Select[FeynArts`CreateCTTopologies[ord, spec[[1]], FeynArts`ExcludeTopologies -> {FeynArts`Tadpoles}],
                      FreeQ[#, FeynArts`Propagator[FeynArts`Loop[_]] | FeynArts`Vertex[1, _]] &]
                  ];
                  ins = FeynArts`InsertFields[t, spec[[2]]];
                  fa = FeynArts`CreateFeynAmp[ins, FeynArts`Truncated -> True, FeynArts`GaugeRules -> {_FeynArts`GaugeXi -> 1}];
                  ex = ABISS`ExtractAmplitude[fa];
                  {Length[fa], ex}
                ],
                workDir
              ];
              allMsgs = Join[allMsgs, Lookup[ev, "MessagesText", {}]];
              amps = If[ListQ[ev["Result"]], ev["Result"][[2]], {$Failed}];
              bad = !FreeQ[amps, $Failed | Indeterminate | ComplexInfinity | DirectedInfinity];
              nNonZero = Count[amps, z_ /; !TrueQ[z === 0]];
              ordRes["ct" <> ToString[ord]] = <|
                "ok" -> (!bad && Length[Lookup[ev, "MessagesText", {}]] == 0 && nNonZero > 0),
                "diagram_count" -> If[ListQ[ev["Result"]], ev["Result"][[1]], 0],
                "nonzero_count" -> nNonZero
              |>;
            ],
            {ord, {1, 2}}
          ];
          twoPtRes[k] = ordRes;
        ],
        {k, Keys[twoPtProcs]}
      ];
      vgReport["details"]["one_and_two_point_ct"] = twoPtRes;
      vgAddCheck["gate0_tadpole_and_2pt_ct1_ct2_clean",
        AllTrue[Values[twoPtRes], TrueQ[#["ct1"]["ok"]] && TrueQ[#["ct2"]["ok"]] &],
        <|"channels_checked" -> Length[twoPtProcs]|>];
    ];

    vgReport["details"]["ct0"] = ct0Res;
    vgReport["details"]["ct1"] = ct1Res;
    vgReport["details"]["ct2"] = ct2Res;
    vgReport["details"]["total_warnings"] = Length[allMsgs];
    vgReport["details"]["warnings"] = allMsgs;

    vgAddCheck["gate0_ct0_extract_amplitude_clean", AllTrue[Values[ct0Res], TrueQ[#["ok"]] &]];
    vgAddCheck["gate0_ct1_extract_amplitude_clean", AllTrue[Values[ct1Res], TrueQ[#["ok"]] &]];
    vgAddCheck["gate0_ct2_extract_amplitude_clean", AllTrue[Values[ct2Res], TrueQ[#["ok"]] &] && ct2NonEmptyCount > 0,
      <|"ct2_nonzero_amplitudes" -> ct2NonEmptyCount|>];
    vgAddCheck["gate0_zero_syntax_warnings", Length[allMsgs] == 0, <|"warning_count" -> Length[allMsgs]|>];

    vgFinish[];
  ]
];

(* ---------------------------------------------------------------------------
   GATE 1: Independent 100% Official Native CT1 Calibration
   Verifies Simplify[R1_Auto - Official_SMbgfQCD_CT1] === 0 across 100% of
   vertices, 2-point CTs, tadpoles, and cross-particle A <-> Z mixing channels.
   --------------------------------------------------------------------------- *)
If[vgMode === "gate1",
  Module[
    {basePath, modelPath, r1AutoPath, osMapRules,
     baseTbl, modelTbl, r1Tbl, allKeys,
     matched = 0, mismatched = 0, missingInModel = {}, extraInModel = {},
     mismatchDetails = {}, categoryStats, getCat,
     extractSlot, normalizeToOfficialOS, diffExpr},

    basePath = Lookup[vgReq, "step1_base_m", ""];
    modelPath = Lookup[vgReq, "model_path", ""];
    r1AutoPath = Lookup[vgReq, "step2_r1_auto_m", ""];

    If[!FileExistsQ[basePath], vgFail["Step 1 native base missing: " <> basePath]];
    If[!FileExistsQ[modelPath], vgFail["Generated model missing: " <> modelPath]];

    baseTbl = vgExtractCouplingTable[basePath, "Base1L"];
    modelTbl = vgExtractCouplingTable[modelPath, "CMS2L"];

    (* Optional OS-limit map rules from request (e.g. ABISS lowercase -> FeynArts uppercase + CMS OS limit) *)
    osMapRules = {
      Global`sw -> Global`SW, Global`cw -> Global`CW,
      Global`mw -> Global`MW, Global`mz -> Global`MZ, Global`mh -> Global`MH,
      Global`me -> Global`ME, Global`mm -> Global`MM, Global`ml -> Global`ML,
      Global`mu -> Global`MU, Global`md -> Global`MD, Global`ms -> Global`MS,
      Global`mc -> Global`MC, Global`mb -> Global`MB, Global`mt -> Global`MT,
      Global`sw2 -> Global`SW^2, Global`cw2 -> Global`CW^2,
      Global`SW2 -> Global`SW^2, Global`CW2 -> Global`CW^2,
      Global`MW2 -> Global`MW^2, Global`MZ2 -> Global`MZ^2, Global`MH2 -> Global`MH^2,
      Global`mw2 -> Global`MW^2, Global`mz2 -> Global`MZ^2, Global`mh2 -> Global`MH^2,
      Global`ME2 -> Global`ME^2, Global`MM2 -> Global`MM^2, Global`ML2 -> Global`ML^2,
      Global`MU2 -> Global`MU^2, Global`MD2 -> Global`MD^2, Global`MS2 -> Global`MS^2,
      Global`MC2 -> Global`MC^2, Global`MB2 -> Global`MB^2, Global`MT2 -> Global`MT^2,
      Global`dT1 -> Global`dTH1,
      (* Official SMbgf.mod OS limit: real field/parameter CTs *)
      HoldPattern[Conjugate[z_Symbol[a___]]] /; StringStartsQ[SymbolName[z], "dZ"] :> z[a],
      HoldPattern[Re[z_]] :> z,
      HoldPattern[Global`CKMC[i_, j_]] :> Conjugate[Global`CKM[i, j]]
    };

    (* Append any explicit BGF/symbol rules provided in request *)
    Module[{exOs = Lookup[vgReq, "extra_os_rules_wl", {}]},
      If[ListQ[exOs] && Length[exOs] > 0,
        osMapRules = Join[vgParseExpr /@ exOs, osMapRules]
      ]
    ];

    extractSlot[mat_, slot_Integer] := Map[
      If[ListQ[#] && Length[#] >= slot, #[[slot]], 0] &,
      mat
    ];

    (* Exact Kronecker delta contraction: IndexDelta[a, b] * f[a, b] === IndexDelta[a, b] * f[a, a] *)
    normalizeToOfficialOS[expr_] := Module[{e},
      e = vgToGlobalSymbols[expr] //. osMapRules;
      e = Expand[e] /. {
        Global`IndexDelta[a_Symbol, b_Symbol] * rest_ :>
          Global`IndexDelta[a, b] * (rest /. b -> a),
        FeynArts`IndexDelta[a_Symbol, b_Symbol] * rest_ :>
          FeynArts`IndexDelta[a, b] * (rest /. b -> a)
      };
      vgTrigReduce[e, Global`MW, Global`MZ, Global`CW, Global`SW]
    ];

    vgHasQuantumOrGluonField[rawLhs_String] :=
      StringContainsQ[rawLhs, "V[1]" | "V[2]" | "V[3]" | "V[5]" | "S[1]" | "S[2]" | "S[3]" | "U["];

    getCat[arity_Integer, rawLhs_String] := Which[
      arity == 1, "tadpoles",
      arity == 2 && StringContainsQ[rawLhs, "V[10]"] && StringContainsQ[rawLhs, "V[20]"], "az_mixing_2pt",
      arity == 2, "two_point",
      arity == 3, "three_point",
      arity == 4, "four_point",
      True, "other"
    ];

    categoryStats = <|
      "tadpoles" -> <|"total" -> 0, "matched" -> 0, "mismatched" -> 0|>,
      "az_mixing_2pt" -> <|"total" -> 0, "matched" -> 0, "mismatched" -> 0|>,
      "two_point" -> <|"total" -> 0, "matched" -> 0, "mismatched" -> 0|>,
      "three_point" -> <|"total" -> 0, "matched" -> 0, "mismatched" -> 0|>,
      "four_point" -> <|"total" -> 0, "matched" -> 0, "mismatched" -> 0|>,
      "other" -> <|"total" -> 0, "matched" -> 0, "mismatched" -> 0|>
    |>;

    (* Calibrate SMbgfQCD_CMS_2Loop.mod CT1 across 100% of official keys:
       - All official non-zero CT1 keys MUST match with Simplify[model_CT1 - official_CT1] === 0.
       - All official zero-CT1 background-only keys MUST remain === 0 (under official 1L BGF rules).
       - Purely quantum / gluon keys where official 1L had CT1 = 0 but 2L 1Lx1LCT requires non-zero CT1
         are tracked explicitly as quantum_2loop_ct1_extensions (NEVER silently ignored on background keys).
       - Arity-1 tadpoles C[S[10]] added via Lorentzbgf_2Loop.gen are calibrated explicitly against {{0, I dT1, I dT2}}. *)
    Module[{quantum2LExt = {}, bgSpuriousCT1 = {}, tadpoleChecks = <||>, officialNonZeroCount = 0, officialNonZeroMatched = 0},
      allKeys = Union[Keys[baseTbl], Keys[modelTbl]];
      Do[
        Module[{inBase = KeyExistsQ[baseTbl, k], inMod = KeyExistsQ[modelTbl, k],
                bMat, mMat, bCT1, mCT1, cat, rawLhs, arity, diffs, okRow, baseIsZero, modIsZero},
          If[!inMod && inBase,
            AppendTo[missingInModel, baseTbl[k]["raw_lhs"]];
            mismatched++;
            Continue[]
          ];
          If[inMod && !inBase,
            rawLhs = modelTbl[k]["raw_lhs"];
            arity = modelTbl[k]["arity"];
            mMat = modelTbl[k]["matrix"];
            mCT1 = extractSlot[mMat, 2];
            AppendTo[extraInModel, rawLhs];
            If[arity == 1 && StringContainsQ[rawLhs, "S[10]" | "S[1]"],
              Module[{expectedTad = {I * Global`dTH1}, tDiff, tOk},
                tDiff = MapThread[normalizeToOfficialOS[#1 - #2] &, {mCT1, expectedTad}];
                tOk = AllTrue[tDiff, (# === 0) &];
                categoryStats["tadpoles"]["total"] += 1;
                If[tOk,
                  categoryStats["tadpoles"]["matched"] += 1,
                  categoryStats["tadpoles"]["mismatched"] += 1;
                  mismatched++;
                ];
                tadpoleChecks[rawLhs] = <|"ok" -> tOk, "residual" -> vgStr[tDiff]|>;
              ],
              If[!AllTrue[mCT1, normalizeToOfficialOS[#] === 0 &],
                If[vgHasQuantumOrGluonField[rawLhs],
                  AppendTo[quantum2LExt, rawLhs],
                  AppendTo[bgSpuriousCT1, <|"key" -> rawLhs, "reason" -> "extra_background_key_with_nonzero_ct1", "ct1" -> vgStr[mCT1]|>];
                  AppendTo[mismatchDetails, <|"key" -> rawLhs, "reason" -> "extra_background_key_with_nonzero_ct1", "ct1" -> vgStr[mCT1]|>];
                  mismatched++;
                ]
              ]
            ];
            Continue[]
          ];
          rawLhs = baseTbl[k]["raw_lhs"];
          arity = baseTbl[k]["arity"];
          cat = getCat[arity, rawLhs];
          categoryStats[cat]["total"] += 1;

          bMat = baseTbl[k]["matrix"];
          mMat = modelTbl[k]["matrix"];
          bCT1 = extractSlot[bMat, 2];
          mCT1 = extractSlot[mMat, 2];
          baseIsZero = AllTrue[bCT1, normalizeToOfficialOS[#] === 0 &];
          modIsZero = AllTrue[mCT1, normalizeToOfficialOS[#] === 0 &];
          If[!baseIsZero, officialNonZeroCount++];

          If[Length[bCT1] =!= Length[mCT1],
            mismatched++;
            categoryStats[cat]["mismatched"] += 1;
            AppendTo[mismatchDetails, <|
              "key" -> rawLhs, "category" -> cat,
              "reason" -> "lorentz_vector_length_mismatch",
              "base_len" -> Length[bCT1], "model_len" -> Length[mCT1]
            |>];
            Continue[]
          ];

          (* Legitimate 2-loop quantum/gluon 1Lx1LCT extension where official 1L SMbgf/SMQCD had CT1 = 0 *)
          If[baseIsZero && !modIsZero && vgHasQuantumOrGluonField[rawLhs],
            AppendTo[quantum2LExt, rawLhs];
            matched++;
            categoryStats[cat]["matched"] += 1;
            Continue[]
          ];

          diffs = MapThread[normalizeToOfficialOS[#1 - #2] &, {mCT1, bCT1}];
          okRow = AllTrue[diffs, (# === 0) &];
          If[okRow,
            matched++;
            If[!baseIsZero, officialNonZeroMatched++];
            categoryStats[cat]["matched"] += 1,
            mismatched++;
            categoryStats[cat]["mismatched"] += 1;
            If[Length[mismatchDetails] < 50,
              AppendTo[mismatchDetails, <|
                "key" -> rawLhs, "category" -> cat,
                "residual" -> vgStr[diffs]
              |>]
            ]
          ];
        ],
        {k, allKeys}
      ];

      vgReport["details"]["official_nonzero_ct1_total"] = officialNonZeroCount;
      vgReport["details"]["official_nonzero_ct1_matched"] = officialNonZeroMatched;
      vgReport["details"]["quantum_2loop_ct1_extensions_count"] = Length[quantum2LExt];
      vgReport["details"]["quantum_2loop_ct1_extensions_sample"] = Take[quantum2LExt, UpTo[30]];
      vgReport["details"]["spurious_background_ct1"] = bgSpuriousCT1;
      vgReport["details"]["tadpole_checks"] = tadpoleChecks;
    ];

    vgReport["details"]["total_official_keys"] = Length[baseTbl];
    vgReport["details"]["total_model_keys"] = Length[modelTbl];
    vgReport["details"]["matched_entries"] = matched;
    vgReport["details"]["mismatched_entries"] = mismatched;
    vgReport["details"]["missing_in_model"] = missingInModel;
    vgReport["details"]["extra_in_model"] = extraInModel;
    vgReport["details"]["category_stats"] = categoryStats;
    vgReport["details"]["mismatch_samples"] = mismatchDetails;

    vgAddCheck["gate1_zero_missing_official_couplings", Length[missingInModel] == 0,
      <|"missing_count" -> Length[missingInModel]|>];
    vgAddCheck["gate1_100pct_official_ct1_symbolic_match",
      mismatched == 0 && matched == Length[baseTbl] && matched > 0,
      <|"matched" -> matched, "total" -> Length[baseTbl], "mismatched" -> mismatched,
        "official_nonzero_total" -> vgReport["details"]["official_nonzero_ct1_total"],
        "official_nonzero_matched" -> vgReport["details"]["official_nonzero_ct1_matched"]|>];
    vgAddCheck["gate1_az_mixing_2pt_verified",
      categoryStats["az_mixing_2pt"]["total"] > 0 && categoryStats["az_mixing_2pt"]["mismatched"] == 0,
      categoryStats["az_mixing_2pt"]];
    vgAddCheck["gate1_tadpoles_verified",
      categoryStats["tadpoles"]["total"] > 0 && categoryStats["tadpoles"]["mismatched"] == 0,
      categoryStats["tadpoles"]];

    (* Optional direct Step 2 pre-CMS R1_Auto check if file provided *)
    If[StringQ[r1AutoPath] && StringLength[r1AutoPath] > 0 && FileExistsQ[r1AutoPath],
      Module[{r1Matched = 0, r1Mismatched = 0, r1Diffs = {}},
        r1Tbl = vgExtractCouplingTable[r1AutoPath, "R1Auto"];
        Do[
          If[!KeyExistsQ[r1Tbl, k],
            r1Mismatched++,
            Module[{bCT1 = extractSlot[baseTbl[k]["matrix"], 2],
                    rCT1 = extractSlot[r1Tbl[k]["matrix"], 2], vgDiff},
              vgDiff = MapThread[normalizeToOfficialOS[#1 - #2] &, {rCT1, bCT1}];
              If[AllTrue[vgDiff, (# === 0) &], r1Matched++,
                r1Mismatched++;
                If[Length[r1Diffs] < 30, AppendTo[r1Diffs, <|"key" -> baseTbl[k]["raw_lhs"], "residual" -> vgStr[vgDiff]|>]]
              ]
            ]
          ],
          {k, Keys[baseTbl]}
        ];
        vgAddCheck["gate1_step2_r1_auto_exact_zero", r1Mismatched == 0 && r1Matched == Length[baseTbl],
          <|"matched" -> r1Matched, "mismatched" -> r1Mismatched, "samples" -> r1Diffs|>];
      ]
    ];

    vgFinish[];
  ]
];

(* ---------------------------------------------------------------------------
   GATE 2: CMS Zero Fake-Conjugation AST Scan & 1st/2nd Order Propagator Shift
   --------------------------------------------------------------------------- *)
If[vgMode === "gate2",
  Module[
    {abissPath, workDir, modelPath, genPath, ctDefsPaths,
     heldModel, astHits = {}, loaded,
     propChecks = <||>, symMap, pSym, mSym, lam},

    abissPath = Lookup[vgReq, "abiss_path", "/opt/hep/abiss/Abiss.m"];
    workDir = Lookup[vgReq, "work_dir", DirectoryName[vgRepPath]];
    modelPath = Lookup[vgReq, "model_path", ""];
    genPath = Lookup[vgReq, "generic_model_path", ""];
    ctDefsPaths = Lookup[vgReq, "ct_definition_files", {}];

    If[!FileExistsQ[modelPath], vgFail["Model file missing for Gate 2: " <> modelPath]];

    (* 2A. Raw HeldExpressions AST scan of model .mod AND any CMS CT definition files
       Use pure kernel ReadList[..., HoldComplete[Expression]] inside isolated VGAst` context! *)
    Block[{$Context = "VGAst`", $ContextPath = {"VGAst`", "System`"}},
      heldModel = ReadList[modelPath, HoldComplete[Expression]];
      astHits = Join[astHits, vgScanHeldForIllegalReImConj[heldModel, modelPath]];
      Do[
        If[FileExistsQ[cfp],
          astHits = Join[astHits, vgScanHeldForIllegalReImConj[ReadList[cfp, HoldComplete[Expression]], cfp]]
        ],
        {cfp, ctDefsPaths}
      ];
    ];

    (* Also scan evaluated M$CouplingMatrices *)
    Module[{evalTbl = vgExtractCouplingTable[modelPath, "Gate2AST"]},
      Do[
        astHits = Join[astHits, vgScanHeldForIllegalReImConj[HoldComplete @@ {evalTbl[k]["matrix"]}, modelPath <> "::" <> evalTbl[k]["raw_lhs"]]],
        {k, Keys[evalTbl]}
      ]
    ];
    astHits = DeleteDuplicates[astHits];

    vgReport["details"]["ast_illegal_hits"] = astHits;
    vgAddCheck["gate2_ast_zero_illegal_re_im_conjugate", Length[astHits] == 0,
      <|"illegal_count" -> Length[astHits], "hits_preview" -> Take[astHits, UpTo[20]]|>];

    (* 2B. Tree propagator shift (1st & 2nd order) minus CreateCTTopologies 2-pt insertion graphs === 0
       Tested across gauge bosons (Z, W), fermions (b, t), and scalars (H, chi, phi). *)
    loaded = vgLoadABISSAndModel[abissPath, workDir, modelPath, genPath];

    Module[
      {checkBosonOrScalarProp, checkFermionProp, zeroFieldZRules, allPropOk = True,
       massShiftSpec, ct1Amp, ct2Amp, treeProp, shiftedSeries, diff1, diff2,
       extractTwoPtCT, pVec, vgQ2Var},

      (* Helper: zero out all field-renormalization / tadpole symbols when isolating pure mass shift,
         AND also run a second full-dZ+mixing check! *)
      zeroFieldZRules = {
        s_Symbol /; StringStartsQ[SymbolName[s], "dZ"] :> 0,
        (s_Symbol[___] /; StringStartsQ[SymbolName[s], "dZ"]) :> 0,
        s_Symbol /; MemberQ[{"dT1", "dT2", "dTH1", "dTH2", "dt1", "dt2"}, SymbolName[s]] :> 0
      };

      (* Sign-preserving momentum extraction for 1 -> 1 topologies where Incoming 1 == Outgoing 1 == +p *)
      vgMomCoeff1to1[momExpr_] := Module[{m},
        m = Expand[momExpr /. {
          FeynArts`FourMomentum[FeynArts`Incoming, 1] -> Global`pMono,
          FeynArts`FourMomentum[FeynArts`Outgoing, 1] -> Global`pMono,
          (z_ /; vgIsHead[z, "FourMomentum"]) :> Global`pMono
        }];
        Coefficient[m, Global`pMono]
      ];

      (* Extract exact truncated 2-point CT at CTOrder = 1 and 2 via FeynArts CreateCTTopologies *)
      extractTwoPtCT[fieldIn_, fieldOut_, ord_Integer] := Module[{top, ins, fa, ex},
        top = FeynArts`CreateCTTopologies[ord, 1 -> 1, FeynArts`ExcludeTopologies -> {FeynArts`Tadpoles}];
        ins = FeynArts`InsertFields[top, {fieldIn} -> {fieldOut}];
        fa = FeynArts`CreateFeynAmp[ins, FeynArts`Truncated -> True, FeynArts`GaugeRules -> {_FeynArts`GaugeXi -> 1}];
        ex = ABISS`ExtractAmplitude[fa];
        Total[ex]
      ];

      (* Boson/Scalar propagator check:
         FeynArts CreateCTTopologies[1 & 2, 1->1] with external tree propagators attached
         vs Series[D_tree(m^2 -> m^2 + lam dm1 + lam^2 dm2)] === 0! *)
      checkBosonOrScalarProp[label_String, field_, massSymName_String, dMsq1Name_String, dMsq2Name_String, kind_String] := Module[
        {top1, top2, ins1, ins2, fa1, fa2, ex1, ex2,
         mS, dm1, dm2, treeP, s1, s2, c1, c2, r1, r2,
         normRule, p2Sym = Global`p2},
        mS = Symbol["Global`" <> massSymName];
        dm1 = Symbol["Global`" <> dMsq1Name];
        dm2 = Symbol["Global`" <> dMsq2Name];

        top1 = Select[FeynArts`CreateCTTopologies[1, 1 -> 1, FeynArts`ExcludeTopologies -> {FeynArts`Tadpoles}],
          FreeQ[#, FeynArts`Propagator[FeynArts`Loop[_]] | FeynArts`Vertex[1, _]] &];
        top2 = Select[FeynArts`CreateCTTopologies[2, 1 -> 1, FeynArts`ExcludeTopologies -> {FeynArts`Tadpoles}],
          FreeQ[#, FeynArts`Propagator[FeynArts`Loop[_]] | FeynArts`Vertex[1, _]] &];
        ins1 = FeynArts`InsertFields[top1, {field} -> {field}];
        ins2 = FeynArts`InsertFields[top2, {field} -> {field}];
        fa1 = FeynArts`CreateFeynAmp[ins1, FeynArts`Truncated -> True, FeynArts`GaugeRules -> {_FeynArts`GaugeXi -> 1}];
        fa2 = FeynArts`CreateFeynAmp[ins2, FeynArts`Truncated -> True, FeynArts`GaugeRules -> {_FeynArts`GaugeXi -> 1}];
        (* ABISS`ExtractAmplitude strips the overall I (returns M from i*M), so restore I for Dyson series D0 (i Sigma) D0! *)
        ex1 = I * vgToGlobalSymbols[Total[ABISS`ExtractAmplitude[fa1]]] /. zeroFieldZRules;
        ex2 = I * vgToGlobalSymbols[Total[ABISS`ExtractAmplitude[fa2]]] /. zeroFieldZRules;

        (* Contract momentum, ScalarProduct, metric tensors, and both FeynAmpDenominator & bare PropagatorDenominator *)
        normRule = {
          (z_ /; vgIsHead[z, "ScalarProduct"] && Length[z] == 2) :> vgMomCoeff1to1[z[[1]]] * vgMomCoeff1to1[z[[2]]] * p2Sym,
          (z_ /; vgIsHead[z, "MetricTensor"]) :> Global`gExt,
          (z_ /; vgIsHead[z, "FourVector"]) :> vgMomCoeff1to1[z[[1]]] * Global`pExtVec,
          (z_ /; vgIsHead[z, "FeynAmpDenominator"]) :>
            Times @@ ((List @@ z) /. (pd_ /; vgIsHead[pd, "PropagatorDenominator"]) :> 1/(p2Sym - vgToGlobalSymbols[pd[[2]]]^2)),
          (pd_ /; vgIsHead[pd, "PropagatorDenominator"]) :> 1/(p2Sym - vgToGlobalSymbols[pd[[2]]]^2),
          Global`CW -> Global`cw, Global`SW -> Global`sw,
          Global`MW -> Global`mw, Global`MZ -> Global`mz, Global`MH -> Global`mh,
          Global`MW2 -> Global`mw^2, Global`MZ2 -> Global`mz^2, Global`MH2 -> Global`mh^2
        };

        If[kind === "scalar",
          treeP = I / (p2Sym - (mS^2 + lam * dm1 + lam^2 * dm2));
          s1 = SeriesCoefficient[treeP, {lam, 0, 1}];
          s2 = SeriesCoefficient[treeP, {lam, 0, 2}];
          (* Attach external tree propagators D_tree = I/(p^2 - m^2) on both ends of truncated CT1 & CT2!
             In CreateCTTopologies[2, 1->1], FeynArts includes BOTH the single-vertex CT2 topology
             AND the double-CT1 topology (already containing its internal propagator)! *)
          c1 = (I / (p2Sym - mS^2)) * (ex1 /. normRule) * (I / (p2Sym - mS^2));
          c2 = (I / (p2Sym - mS^2)) * (ex2 /. normRule) * (I / (p2Sym - mS^2)),
          (* Vector gauge boson (xi_Q = 1): tree propagator D_{mu nu} = -I g_{mu nu} / (p^2 - m^2) *)
          treeP = -I / (p2Sym - (mS^2 + lam * dm1 + lam^2 * dm2));
          s1 = SeriesCoefficient[treeP, {lam, 0, 1}];
          s2 = SeriesCoefficient[treeP, {lam, 0, 2}];
          c1 = (-I / (p2Sym - mS^2)) * Coefficient[Expand[ex1 /. normRule /. Global`pExtVec -> 0], Global`gExt] * (-I / (p2Sym - mS^2));
          Module[{ex2T},
            ex2T = Expand[ex2 /. normRule /. Global`pExtVec -> 0];
            (* In CreateCTTopologies[2, 1->1], g_{mu a} g^{a b} g_{b nu} -> g_{mu nu} *)
            ex2T = ex2T /. Global`gExt^k_Integer :> Global`gExt;
            c2 = (-I / (p2Sym - mS^2)) * Coefficient[ex2T, Global`gExt] * (-I / (p2Sym - mS^2));
          ];
        ];
        r1 = Simplify[s1 - c1];
        r2 = Simplify[s2 - c2];
        propChecks[label] = <|
          "order1_residual" -> vgStr[r1],
          "order2_residual" -> vgStr[r2],
          "order1_exact_zero" -> TrueQ[r1 === 0],
          "order2_exact_zero" -> TrueQ[r2 === 0],
          "passed" -> (TrueQ[r1 === 0] && TrueQ[r2 === 0])
        |>;
        If[!(TrueQ[r1 === 0] && TrueQ[r2 === 0]), allPropOk = False];
      ];

      (* Fermion propagator check: tree S_F(p) = I (slash(p) + m) / (p^2 - m^2) = I / (slash(p) - m)
         Represent in 2x2 chiral block basis:
           slash(p) -> {{0, ps}, {ps, 0}},  PL -> {{1, 0}, {0, 0}},  PR -> {{0, 0}, {0, 1}}.
         Crucially, DiracSlash[c * p] maps to c * {{0, ps}, {ps, 0}} preserving momentum sign! *)
      checkFermionProp[label_String, field_, massSymName_String, dMf1Expr_, dMf2Expr_] := Module[
        {top1, top2, ins1, ins2, fa1, fa2, mS, dm1, dm2,
         ps = Global`ps, sMat, sTree, sShift, s1, s2,
         toChiralMat, mCT1, mCT2, c1, c2, r1, r2},
        mS = Symbol["Global`" <> massSymName];
        dm1 = dMf1Expr; dm2 = dMf2Expr;
        sMat[mm_] := I * {{mm, ps}, {ps, mm}} / (ps^2 - mm^2);
        sTree = sMat[mS];
        sShift = sMat[mS + lam * dm1 + lam^2 * dm2];
        s1 = Map[Simplify[SeriesCoefficient[#, {lam, 0, 1}]] &, sShift, {2}];
        s2 = Map[Simplify[SeriesCoefficient[#, {lam, 0, 2}]] &, sShift, {2}];

        top1 = Select[FeynArts`CreateCTTopologies[1, 1 -> 1, FeynArts`ExcludeTopologies -> {FeynArts`Tadpoles}],
          FreeQ[#, FeynArts`Propagator[FeynArts`Loop[_]] | FeynArts`Vertex[1, _]] &];
        top2 = Select[FeynArts`CreateCTTopologies[2, 1 -> 1, FeynArts`ExcludeTopologies -> {FeynArts`Tadpoles}],
          FreeQ[#, FeynArts`Propagator[FeynArts`Loop[_]] | FeynArts`Vertex[1, _]] &];
        ins1 = FeynArts`InsertFields[top1, {field} -> {field}];
        ins2 = FeynArts`InsertFields[top2, {field} -> {field}];
        fa1 = FeynArts`CreateFeynAmp[ins1, FeynArts`Truncated -> True, FeynArts`GaugeRules -> {_FeynArts`GaugeXi -> 1}];
        fa2 = FeynArts`CreateFeynAmp[ins2, FeynArts`Truncated -> True, FeynArts`GaugeRules -> {_FeynArts`GaugeXi -> 1}];

        (* Convert FeynArts FermionChain / NonCommutative[DiracSlash[+/-p] + m, ChiralityProjector[+/-1]]
           to a 2x2 chiral matrix using a Listable-safe recursive evaluator (never lets Plus broadcast scalar + matrix!). *)
        toChiralMat[ampList_List] := Module[{tot = ConstantArray[0, {2, 2}], evalChiral, e},
          evalChiral[x_Plus] := Module[{terms = evalChiral /@ (List @@ x)},
            If[AnyTrue[terms, MatrixQ],
              Total[If[MatrixQ[#], #, # * IdentityMatrix[2]] & /@ terms],
              Total[terms]
            ]
          ];
          evalChiral[x_Times] := Module[{mats = {}, scals = 1},
            Scan[With[{v = evalChiral[#]}, If[MatrixQ[v], AppendTo[mats, v], scals *= v]] &, List @@ x];
            Which[
              Length[mats] == 0, scals,
              Length[mats] == 1, scals * First[mats],
              True, scals * (Dot @@ mats)
            ]
          ];
          evalChiral[z_ /; (vgIsHead[z, "FermionChain"] || vgIsHead[z, "NonCommutative"])] :=
            Dot @@ (With[{v = evalChiral[#]}, If[MatrixQ[v], v, v * IdentityMatrix[2]]] & /@ (List @@ z));
          evalChiral[z_ /; vgIsHead[z, "DiracSpinor"]] := IdentityMatrix[2];
          evalChiral[z_ /; vgIsHead[z, "DiracSlash"]] := vgMomCoeff1to1[z[[1]]] * {{0, ps}, {ps, 0}};
          evalChiral[z_ /; vgIsHead[z, "ChiralityProjector"] && z[[1]] === -1] := {{1, 0}, {0, 0}};
          evalChiral[z_ /; vgIsHead[z, "ChiralityProjector"] && z[[1]] === 1] := {{0, 0}, {0, 1}};
          evalChiral[z_ /; vgIsHead[z, "DiracMatrix"]] := IdentityMatrix[2];
          evalChiral[x_] := x;

          Do[
            e = I * (vgToGlobalSymbols[item] /. zeroFieldZRules /. {
              Global`MB -> Global`mb, Global`MT -> Global`mt, Global`MM -> Global`mm,
              Global`ME -> Global`me, Global`ML -> Global`ml,
              (z_ /; vgIsHead[z, "IndexDelta"]) :> 1,
              (z_ /; vgIsHead[z, "FeynAmpDenominator"]) :>
                Times @@ ((List @@ z) /. (pd_ /; vgIsHead[pd, "PropagatorDenominator"]) :> 1/(ps^2 - vgToGlobalSymbols[pd[[2]]]^2)),
              (pd_ /; vgIsHead[pd, "PropagatorDenominator"]) :> 1/(ps^2 - vgToGlobalSymbols[pd[[2]]]^2)
            });
            e = evalChiral[e];
            If[!MatrixQ[e], e = e * IdentityMatrix[2]];
            tot = tot + e,
            {item, ampList}
          ];
          Map[Simplify, tot, {2}]
        ];

        mCT1 = toChiralMat[ABISS`ExtractAmplitude[fa1]];
        mCT2 = toChiralMat[ABISS`ExtractAmplitude[fa2]];
        c1 = Map[Simplify, sTree . mCT1 . sTree, {2}];
        c2 = Map[Simplify, sTree . mCT2 . sTree, {2}];
        r1 = Map[Simplify, s1 - c1, {2}];
        r2 = Map[Simplify, s2 - c2, {2}];
        propChecks[label] = <|
          "order1_residual" -> vgStr[r1],
          "order2_residual" -> vgStr[r2],
          "order1_exact_zero" -> (r1 === ConstantArray[0, {2, 2}]),
          "order2_exact_zero" -> (r2 === ConstantArray[0, {2, 2}]),
          "passed" -> (r1 === ConstantArray[0, {2, 2}] && r2 === ConstantArray[0, {2, 2}])
        |>;
        If[!(r1 === ConstantArray[0, {2, 2}] && r2 === ConstantArray[0, {2, 2}]), allPropOk = False];
      ];

      (* Run propagator attachment calibration across gauge bosons, scalars, and fermions!
         Symbol names can be overridden via request "symbol_names" association. *)
      Module[{sn = Lookup[vgReq, "symbol_names", <||>]},
        checkBosonOrScalarProp["gauge_Z", FeynArts`V[20],
          Lookup[sn, "mz", "mz"], Lookup[sn, "dMZsq1", "dMZsq1"], Lookup[sn, "dMZsq2", "dMZsq2"], "vector"];
        checkBosonOrScalarProp["gauge_W", FeynArts`V[30],
          Lookup[sn, "mw", "mw"], Lookup[sn, "dMWsq1", "dMWsq1"], Lookup[sn, "dMWsq2", "dMWsq2"], "vector"];
        checkBosonOrScalarProp["scalar_H", FeynArts`S[10],
          Lookup[sn, "mh", "mh"], Lookup[sn, "dMHsq1", "dMHsq1"], Lookup[sn, "dMHsq2", "dMHsq2"], "scalar"];
        checkFermionProp["fermion_b", FeynArts`F[4, {3, 1}],
          Lookup[sn, "mb", "mb"],
          vgParseExpr[Lookup[sn, "dMb1", "dMf1[4, 3]"]],
          vgParseExpr[Lookup[sn, "dMb2", "dMf2[4, 3]"]]];
        checkFermionProp["fermion_t", FeynArts`F[3, {3, 1}],
          Lookup[sn, "mt", "mt"],
          vgParseExpr[Lookup[sn, "dMt1", "dMf1[3, 3]"]],
          vgParseExpr[Lookup[sn, "dMt2", "dMf2[3, 3]"]]];
      ];

      vgReport["details"]["propagator_calibration"] = propChecks;
      vgAddCheck["gate2_propagator_attachment_1st_and_2nd_order_exact_zero", allPropOk,
        <|"channels_checked" -> Keys[propChecks]|>];
    ];

    vgFinish[];
  ]
];

(* ---------------------------------------------------------------------------
   GATE 3: Zero-Integral Symbolic 2-Loop Renormalized BGF Ward Identities
   Channels: A-f-fbar, Z-f-fbar, A-W+-W-, Z-H-Z
   Substitutes abstract un-evaluated self-energy symbols via CMS on-shell defs
   and verifies pure symbolic Simplify residual === 0 at BOTH 1-loop & 2-loop
   (explicitly sensitive to dZAZ <-> dZZA swap and -1/8 (dZ^(1))^2 cross-terms).
   --------------------------------------------------------------------------- *)
If[vgMode === "gate3",
  Module[
    {abissPath, workDir, modelPath, genPath, loaded,
     lam, cmsOnShellSub, wardResults = <||>,
     extractCT012, contractFermionVertex, checkAFF, checkZFF, checkAWW, checkZHZ},

    abissPath = Lookup[vgReq, "abiss_path", "/opt/hep/abiss/Abiss.m"];
    workDir = Lookup[vgReq, "work_dir", DirectoryName[vgRepPath]];
    modelPath = Lookup[vgReq, "model_path", ""];
    genPath = Lookup[vgReq, "generic_model_path", ""];

    loaded = vgLoadABISSAndModel[abissPath, workDir, modelPath, genPath];

    (* Exact 1-loop and 2-loop CMS on-shell & BGF renormalization constant definitions
       in terms of abstract un-evaluated self-energy symbols:
         SigmaT[ch, ord, k2], SigmaTp[ch, ord, k2],
         SigmaF[f, L|R|S, ord, p2], SigmaFp[f, L|R|S, ord, p2],
         TadH[ord], plus 1L x 1LCT subrenormalization symbols!
       Let bare parameters be exact functions of lam:
         e0 = e (1 + lam dZe1 + lam^2 dZe2)
         mw0^2 = mw^2 + lam dMWsq1 + lam^2 dMWsq2
         mz0^2 = mz^2 + lam dMZsq1 + lam^2 dMZsq2
         cw0^2 = mw0^2 / mz0^2,  sw0^2 = 1 - cw0^2
       In BGF, background gauge field Z-factors are fixed TO ALL ORDERS by:
         Z_AA = (e / e0)^2
         Z_ZZ = (e / e0)^2 * (cw0^2 sw0^2) / (cw^2 sw^2)
         Z_W  = (e / e0)^2 * (sw0^2 / sw^2)
         (Z^{1/2})_AZ = (e / e0) * (cw0^2 - cw^2) / (cw sw),  (Z^{1/2})_ZA = 0!
       And CMS on-shell conditions express dZe1/2, dMWsq1/2, dMZsq1/2, dMHsq1/2,
       dMf1/2, dZfL1/2, dZfR1/2, dT1/2 purely in terms of abstract Sigma & TadH symbols! *)
    Module[
      {mw = Global`mw, mz = Global`mz, mh = Global`mh, cw = Global`cw, sw = Global`sw, e = Global`EL,
       dZe1A, dZe2A, dMW1A, dMW2A, dMZ1A, dMZ2A, dMH1A, dMH2A, dT1A, dT2A,
       e0, mw0Sq, mz0Sq, cw0Sq, sw0Sq, cw0, sw0,
       zAAHalf, zZZHalf, zAZHalf, zZAHalf, zWHalf,
       dSW1A, dSW2A, dCW1A, dCW2A, dZAA1A, dZAA2A, dZZZ1A, dZZZ2A,
       dZAZ1A, dZAZ2A, dZZA1A, dZZA2A, dZW1A, dZW2A,
       dZH1A, dZH2A, dMb1A, dMb2A, dZbL1A, dZbL2A, dZbR1A, dZbR2A,
       sigAA1p, sigAA2p, sigAZ10, sigAZ20, sigAZ1z, sigZZ1z, sigZZ2z, sigZZ1pz,
       sigWW1w, sigWW2w, sigWW1pw, sigHH1h, sigHH2h, tad1, tad2,
       sfL1, sfR1, sfS1, sfL2, sfR2, sfS2, sfLp1, sfRp1, sfSp1, sfLp2, sfRp2, sfSp2},

      (* Abstract un-evaluated self-energy & tadpole symbols *)
      sigAA1p = Global`SigmaTpAA1[0];
      sigAA2p = Global`SigmaTpAA2[0];
      sigAZ10 = Global`SigmaTAZ1[0];
      sigAZ20 = Global`SigmaTAZ2[0];
      sigAZ1z = Global`SigmaTAZ1[mz^2];
      sigZZ1z = Global`SigmaTZZ1[mz^2];
      sigZZ2z = Global`SigmaTZZ2[mz^2];
      sigZZ1pz = Global`SigmaTpZZ1[mz^2];
      sigWW1w = Global`SigmaTWW1[mw^2];
      sigWW2w = Global`SigmaTWW2[mw^2];
      sigWW1pw = Global`SigmaTpWW1[mw^2];
      sigHH1h = Global`SigmaHH1[mh^2];
      sigHH2h = Global`SigmaHH2[mh^2];
      tad1 = Global`TadH1;
      tad2 = Global`TadH2;

      (* CMS on-shell 1-loop & 2-loop parameter CTs (purely analytic, NO Re/Im!) *)
      dT1A = -tad1;
      dT2A = -tad2;
      dMW1A = sigWW1w;
      dMZ1A = sigZZ1z;
      dMH1A = sigHH1h;
      (* 2-loop CMS pole mass shifts incl. 1L derivative & A-Z mixing shift *)
      dMW2A = sigWW2w + dMW1A * sigWW1pw;
      dMZ2A = sigZZ2z + dMZ1A * sigZZ1pz - (sigAZ1z^2) / mz^2;
      dMH2A = sigHH2h;

      (* Charge renormalization from BGF photon self-energy (dZe = 1/2 Sigma'_AA(0) + ...):
         Z_e^(-2) = 1 + Sigma'_AA(0)  =>  Z_e = (1 + lam sigAA1p + lam^2 sigAA2p)^(-1/2)
         Notice exact 2nd-order expansion: dZe1 = -1/2 sigAA1p, dZe2 = -1/2 sigAA2p + 3/8 sigAA1p^2! *)
      dZe1A = SeriesCoefficient[(1 + lam * sigAA1p + lam^2 * sigAA2p)^(-1/2), {lam, 0, 1}];
      dZe2A = SeriesCoefficient[(1 + lam * sigAA1p + lam^2 * sigAA2p)^(-1/2), {lam, 0, 2}];

      e0 = e * (1 + lam * dZe1A + lam^2 * dZe2A);
      mw0Sq = cw^2 * mz^2 + lam * dMW1A + lam^2 * dMW2A;
      mz0Sq = mz^2 + lam * dMZ1A + lam^2 * dMZ2A;
      cw0Sq = mw0Sq / mz0Sq;
      sw0Sq = sw^2 - (cw0Sq - cw^2);
      cw0 = cw * Sqrt[cw0Sq / cw^2];
      sw0 = sw * Sqrt[sw0Sq / sw^2];

      dCW1A = SeriesCoefficient[cw0, {lam, 0, 1}];
      dCW2A = SeriesCoefficient[cw0, {lam, 0, 2}];
      dSW1A = SeriesCoefficient[sw0, {lam, 0, 1}];
      dSW2A = SeriesCoefficient[sw0, {lam, 0, 2}];

      (* Exact BGF background gauge-field Z^(1/2) factors to all orders -> extract dZ^(1), dZ^(2)
         Note: Z^(1/2) = 1 + 1/2 dZ1 + 1/2 dZ2 - 1/8 dZ1^2  <=>  Z = 1 + dZ1 + dZ2 ! *)
      zAAHalf = e / e0;
      zZZHalf = (e / e0) * (cw0 * sw0) / (cw * sw);
      zAZHalf = (e / e0) * (cw0Sq - cw^2) / (cw * sw);
      zZAHalf = 0;
      zWHalf = (e / e0) * (sw0 / sw);

      dZAA1A = SeriesCoefficient[zAAHalf^2, {lam, 0, 1}];
      dZAA2A = SeriesCoefficient[zAAHalf^2, {lam, 0, 2}];
      dZZZ1A = SeriesCoefficient[zZZHalf^2, {lam, 0, 1}];
      dZZZ2A = SeriesCoefficient[zZZHalf^2, {lam, 0, 2}];
      dZW1A  = SeriesCoefficient[zWHalf^2, {lam, 0, 1}];
      dZW2A  = SeriesCoefficient[zWHalf^2, {lam, 0, 2}];
      (* Off-diagonal A-Z mixing: Z_V^(1/2) = {{zAAHalf, zAZHalf}, {0, zZZHalf}}
         Default convention ("matrix_sqrt"): Z_V^(1/2) = I + 1/2 dZ^(1) + 1/2 dZ^(2) - 1/8 (dZ^(1))^2
           <=> (Z_V^(1/2))^2 = I + dZ^(1) + dZ^(2).
         Optional convention ("elementwise_offdiag"): (Z_V^(1/2))_AZ = 1/2 dZAZ1 + 1/2 dZAZ2. *)
      Module[{zMat, dZMat1, dZMat2, zConv = Lookup[vgReq, "z_matrix_convention", "matrix_sqrt"]},
        zMat = {{zAAHalf, zAZHalf}, {0, zZZHalf}};
        dZMat1 = 2 * Map[SeriesCoefficient[#, {lam, 0, 1}] &, zMat, {2}];
        If[zConv === "elementwise_offdiag",
          dZAZ2A = Simplify[2 * SeriesCoefficient[zAZHalf, {lam, 0, 2}]];
          dZZA2A = Simplify[2 * SeriesCoefficient[zZAHalf, {lam, 0, 2}]],
          dZMat2 = Map[SeriesCoefficient[#, {lam, 0, 2}] &, zMat . zMat, {2}];
          dZAZ2A = Simplify[dZMat2[[1, 2]]];
          dZZA2A = Simplify[dZMat2[[2, 1]]]
        ];
        dZAZ1A = Simplify[dZMat1[[1, 2]]];
        dZZA1A = Simplify[dZMat1[[2, 1]]];
      ];

      (* Background scalar doublet Z_Phi = (v0/v)^2 = Z_W * (mw0^2 / mw^2) = Z_ZZ * (mz0^2 / mz^2)
         (Denner BGF Eq. 52, exact preservation of Ward identities!) *)
      dZH1A = SeriesCoefficient[(zWHalf^2) * (mw0Sq / (cw^2 * mz^2)), {lam, 0, 1}];
      dZH2A = SeriesCoefficient[(zWHalf^2) * (mw0Sq / (cw^2 * mz^2)), {lam, 0, 2}];

      (* Abstract fermion CMS on-shell definitions for b-quark (type 4, gen 3) *)
      sfL1 = Global`SigmaFbL1; sfR1 = Global`SigmaFbR1; sfS1 = Global`SigmaFbS1;
      sfL2 = Global`SigmaFbL2; sfR2 = Global`SigmaFbR2; sfS2 = Global`SigmaFbS2;
      sfLp1 = Global`SigmaFbpL1; sfRp1 = Global`SigmaFbpR1; sfSp1 = Global`SigmaFbpS1;
      sfLp2 = Global`SigmaFbpL2; sfRp2 = Global`SigmaFbpR2; sfSp2 = Global`SigmaFbpS2;

      dMb1A = (Global`mb / 2) * (sfL1 + sfR1) + Global`mb * sfS1;
      dZbL1A = -sfL1 - Global`mb^2 * (sfLp1 + sfRp1 + 2 * sfSp1);
      dZbR1A = -sfR1 - Global`mb^2 * (sfLp1 + sfRp1 + 2 * sfSp1);
      dMb2A = (Global`mb / 2) * (sfL2 + sfR2) + Global`mb * sfS2 + dMb1A * (sfL1 + sfR1)/2;
      dZbL2A = -sfL2 - Global`mb^2 * (sfLp2 + sfRp2 + 2 * sfSp2) + dZbL1A^2 / 4;
      dZbR2A = -sfR2 - Global`mb^2 * (sfLp2 + sfRp2 + 2 * sfSp2) + dZbR1A^2 / 4;

      cmsOnShellSub = {
        Global`dZe1 -> dZe1A, Global`dZe2 -> dZe2A,
        Global`de1 -> e * dZe1A, Global`de2 -> e * dZe2A,
        Global`dMWsq1 -> dMW1A, Global`dMWsq2 -> dMW2A,
        Global`dMZsq1 -> dMZ1A, Global`dMZsq2 -> dMZ2A,
        Global`dMHsq1 -> dMH1A, Global`dMHsq2 -> dMH2A,
        Global`dCW1 -> dCW1A, Global`dCW2 -> dCW2A,
        Global`dSW1 -> dSW1A, Global`dSW2 -> dSW2A,
        Global`dCWsq1 -> 2 * cw * dCW1A,
        Global`dCWsq2 -> 2 * cw * dCW2A + dCW1A^2,
        Global`dSWsq1 -> 2 * sw * dSW1A,
        Global`dSWsq2 -> 2 * sw * dSW2A + dSW1A^2,
        Global`dZAA1 -> dZAA1A, Global`dZAA2 -> dZAA2A,
        Global`dZZZ1 -> dZZZ1A, Global`dZZZ2 -> dZZZ2A,
        Global`dZAZ1 -> dZAZ1A, Global`dZAZ2 -> dZAZ2A,
        Global`dZZA1 -> dZZA1A, Global`dZZA2 -> dZZA2A,
        Global`dZW1 -> dZW1A, Global`dZW2 -> dZW2A,
        Global`dZWW1 -> dZW1A, Global`dZWW2 -> dZW2A,
        Global`dZH1 -> dZH1A, Global`dZH2 -> dZH2A,
        Global`dZchi1 -> dZH1A, Global`dZchi2 -> dZH2A,
        Global`dZphi1 -> dZH1A, Global`dZphi2 -> dZH2A,
        Global`dT1 -> dT1A, Global`dT2 -> dT2A,
        Global`dTH1 -> dT1A, Global`dTH2 -> dT2A,
        Global`dMf1[4, 3] -> dMb1A, Global`dMf2[4, 3] -> dMb2A,
        Global`dZfL1[4, 3, 3] -> dZbL1A, Global`dZfL2[4, 3, 3] -> dZbL2A,
        Global`dZfR1[4, 3, 3] -> dZbR1A, Global`dZfR2[4, 3, 3] -> dZbR2A
      };
      Module[{exAli = Lookup[vgReq, "extra_ct_symbol_aliases_wl", {}]},
        If[ListQ[exAli] && Length[exAli] > 0,
          cmsOnShellSub = Join[vgParseExpr /@ exAli, cmsOnShellSub]
        ]
      ];
    ];

    (* Helper: extract truncated 1PI CTOrder = 0, 1, 2 Green's function (i*Gamma) from SMbgfQCD_CMS_2Loop.mod *)
    extractCT012[proc_, nIn_Integer, nOut_Integer] := Table[
      Module[{top, ins, fa, ex},
        top = If[ord == 0,
          FeynArts`CreateTopologies[0, nIn -> nOut],
          FeynArts`CreateCTTopologies[ord, nIn -> nOut, FeynArts`ExcludeTopologies -> {FeynArts`Tadpoles}]
        ];
        (* Keep strictly 1PI single-vertex CT graphs (no internal/loop propagators and no tadpole vertices) *)
        top = Select[top, FreeQ[#, FeynArts`Propagator[FeynArts`Internal][___] | FeynArts`Propagator[FeynArts`Loop[_]][___] | FeynArts`Vertex[1, _]] &];
        ins = FeynArts`InsertFields[top, proc];
        fa = FeynArts`CreateFeynAmp[ins, FeynArts`Truncated -> True, FeynArts`GaugeRules -> {_FeynArts`GaugeXi -> 1}];
        ex = ABISS`ExtractAmplitude[fa];
        I * vgToGlobalSymbols[Total[ex]]
      ],
      {ord, {0, 1, 2}}
    ];

    (* Convert Dirac expression in {p1, p2} into canonical 4-component chiral basis
       {PL, PR, slash(p1).PL, slash(p1).PR, slash(p2).PL, slash(p2).PR} using exact Clifford algebra
       where k = p1 + p2 -> slash(k) = slash(p1) + slash(p2)! *)
    contractFermionVertex[expr_, kMomRule_, contractPolQ_:True] := Module[{e = expr, comps},
      e = e /. {
        (z_ /; vgIsHead[z, "IndexDelta"]) :> 1,
        (z_ /; vgIsHead[z, "CKM"]) :> 1,
        (z_ /; vgIsHead[z, "CKMC"]) :> 1
      };
      If[contractPolQ,
        e = e /. (z_ /; vgIsHead[z, "DiracMatrix"] && Length[z] == 1) :> Global`DiracSlash[Global`kExt]
      ];
      e = e /. kMomRule /. Global`DiracSlash[Global`p1 + Global`p2] :> (Global`DiracSlash[Global`p1] + Global`DiracSlash[Global`p2]);
      e = e //. {
        (z_ /; vgIsHead[z, "FermionChain"]) :> Global`FChain @@ (List @@ z),
        (z_ /; vgIsHead[z, "NonCommutative"]) :> Global`NC @@ (List @@ z),
        (z_ /; vgIsHead[z, "DiracSpinor"]) :> 1,
        (z_ /; vgIsHead[z, "DiracSlash"]) :> Global`DS[z[[1]]],
        (z_ /; vgIsHead[z, "ChiralityProjector"]) :> Global`CP[z[[1]]]
      };
      (* Expand linear products of DS and CP into 6 basis symbols:
         bPL = CP[-1], bPR = CP[1], bP1L = DS[p1]*CP[-1], bP1R = DS[p1]*CP[1], bP2L = DS[p2]*CP[-1], bP2R = DS[p2]*CP[1] *)
      e = e //. {
        Global`DS[a_ + b_] :> Global`DS[a] + Global`DS[b],
        Global`DS[-x_] :> -Global`DS[x],
        Global`DS[c_ * x_] /; NumericQ[c] :> c * Global`DS[x]
      };
      e = e //. {
        Global`FChain[a___, 1, b___] :> Global`FChain[a, b],
        Global`NC[a___, 1, b___] :> Global`NC[a, b],
        Global`FChain[a___, x_ + y_, b___] :> Global`FChain[a, x, b] + Global`FChain[a, y, b],
        Global`FChain[a___, c_ * x_, b___] /; FreeQ[c, Global`DS | Global`CP | Global`NC | Global`FChain] :> c * Global`FChain[a, x, b],
        Global`FChain[Global`NC[x___]] :> Global`NC[x],
        Global`FChain[x_] :> x,
        Global`NC[x_] :> x,
        Global`NC[a___, x_ + y_, b___] :> Global`NC[a, x, b] + Global`NC[a, y, b],
        Global`NC[a___, c_ * x_, b___] /; FreeQ[c, Global`DS | Global`CP | Global`NC] :> c * Global`NC[a, x, b],
        Global`NC[Global`DS[p_], Global`CP[s_]] /; (p === Global`p1 || p === Global`p2) :>
          If[p === Global`p1, If[s == -1, Global`bP1L, Global`bP1R], If[s == -1, Global`bP2L, Global`bP2R]],
        Global`NC[Global`CP[s_], Global`DS[p_]] /; (p === Global`p1 || p === Global`p2) :>
          If[p === Global`p1, If[s == -1, Global`bP1R, Global`bP1L], If[s == -1, Global`bP2R, Global`bP2L]]
      };
      e = Expand[e /. {
        Global`DS[Global`p1] -> Global`bP1L + Global`bP1R,
        Global`DS[Global`p2] -> Global`bP2L + Global`bP2R,
        Global`CP[-1] -> Global`bPL,
        Global`CP[1] -> Global`bPR
      }];
      {Coefficient[e, Global`bPL], Coefficient[e, Global`bPR],
       Coefficient[e, Global`bP1L], Coefficient[e, Global`bP1R],
       Coefficient[e, Global`bP2L], Coefficient[e, Global`bP2R]}
    ];

    (* --- Channel 1: A-f-fbar (b-quark, massive, 1-loop & 2-loop renormalized BGF Ward) --- *)
    Module[
      {vA, seB, kMomV, kMomSE1, kMomSE2, lhs012, rhs012, signA,
       res0, res1, res2, qB = -1/3, eSym = Global`EL},
      vA = extractCT012[{FeynArts`V[10]} -> {FeynArts`F[4, {3, 1}], -FeynArts`F[4, {3, 1}]}, 1, 2];
      seB = extractCT012[{FeynArts`F[4, {3, 1}]} -> {FeynArts`F[4, {3, 1}]}, 1, 1];
      (* Tree-level inverse fermion propagator Gamma0(p) = I*(slash(p) - mb) *)
      kMomV = {
        FeynArts`FourMomentum[FeynArts`Incoming, 1] -> Global`p1 + Global`p2,
        FeynArts`FourMomentum[FeynArts`Outgoing, 1] -> Global`p1,
        FeynArts`FourMomentum[FeynArts`Outgoing, 2] -> Global`p2,
        Global`kExt -> Global`p1 + Global`p2
      };
      kMomSE1 = {FeynArts`FourMomentum[_, _] -> Global`p1};
      kMomSE2 = {FeynArts`FourMomentum[_, _] -> -Global`p2};

      lhs012 = Table[contractFermionVertex[vA[[j]], kMomV, True], {j, 3}];
      (* Tree-level 2-pt inverse propagator in basis {bPL, bPR, bP1L, bP1R, bP2L, bP2R}:
         Gamma_tree(p1) - Gamma_tree(-p2) = I*(slash(p1) - mb) - I*(-slash(p2) - mb) = I*(slash(p1) + slash(p2)) *)
      Module[{seTreeDiff, seCT1Diff, seCT2Diff, ratio},
        seTreeDiff = {0, 0, I, I, I, I};
        seCT1Diff = contractFermionVertex[seB[[2]], kMomSE1, False] - contractFermionVertex[seB[[2]], kMomSE2, False];
        seCT2Diff = contractFermionVertex[seB[[3]], kMomSE1, False] - contractFermionVertex[seB[[3]], kMomSE2, False];
        (* Lock tree-level Ward sign directly from Tree vertex vs Tree 2pt inverse propagator! *)
        ratio = vgTrigReduce[lhs012[[1, 3]] / (eSym * qB * seTreeDiff[[3]])];
        signA = If[MemberQ[{1, -1}, ratio], ratio, 1];

        res0 = Map[vgTrigReduce, lhs012[[1]] - signA * eSym * qB * seTreeDiff];
        res1 = Map[vgTrigReduce[# /. cmsOnShellSub] &, lhs012[[2]] - signA * eSym * qB * seCT1Diff];
        res2 = Map[vgTrigReduce[# /. cmsOnShellSub] &, lhs012[[3]] - signA * eSym * qB * seCT2Diff];

        wardResults["A_ffbar"] = <|
          "tree_sign_locked" -> vgStr[signA],
          "order0_exact_zero" -> (res0 === ConstantArray[0, 6]),
          "order1_exact_zero" -> (res1 === ConstantArray[0, 6]),
          "order2_exact_zero" -> (res2 === ConstantArray[0, 6]),
          "order1_residual" -> vgStr[res1],
          "order2_residual" -> vgStr[res2],
          "passed" -> (res0 === ConstantArray[0, 6] && res1 === ConstantArray[0, 6] && res2 === ConstantArray[0, 6])
        |>;
      ];
    ];

    (* --- Channel 2: Z-f-fbar (includes Goldstone chi-f-fbar + A-Z mixing + fermion chiral Z_L/Z_R!) --- *)
    Module[
      {vZ, vChi, seB, kMomV, kMomSE1, kMomSE2,
       lhsZ, lhsChi, se1, se2, gZL, gZR, signZ, signChi,
       res0, res1, res2, eSym = Global`EL, mz = Global`mz,
       cw = Global`cw, sw = Global`sw, mulRight, mulLeft},
      vZ = extractCT012[{FeynArts`V[20]} -> {FeynArts`F[4, {3, 1}], -FeynArts`F[4, {3, 1}]}, 1, 2];
      vChi = extractCT012[{FeynArts`S[20]} -> {FeynArts`F[4, {3, 1}], -FeynArts`F[4, {3, 1}]}, 1, 2];
      seB = extractCT012[{FeynArts`F[4, {3, 1}]} -> {FeynArts`F[4, {3, 1}]}, 1, 1];
      gZL = (-1/2 + (1/3)*sw^2)/(cw * sw);
      gZR = ((1/3)*sw^2)/(cw * sw);
      kMomV = {
        FeynArts`FourMomentum[FeynArts`Incoming, 1] -> Global`p1 + Global`p2,
        FeynArts`FourMomentum[FeynArts`Outgoing, 1] -> Global`p1,
        FeynArts`FourMomentum[FeynArts`Outgoing, 2] -> Global`p2,
        Global`kExt -> Global`p1 + Global`p2
      };
      kMomSE1 = {FeynArts`FourMomentum[_, _] -> Global`p1};
      kMomSE2 = {FeynArts`FourMomentum[_, _] -> -Global`p2};

      lhsZ = Table[contractFermionVertex[vZ[[j]], kMomV, True], {j, 3}];
      lhsChi = Table[contractFermionVertex[vChi[[j]], kMomV, False], {j, 3}];

      (* In basis {bPL, bPR, bP1L, bP1R, bP2L, bP2R}:
         Multiply Gamma(p1) on right by (gZL PL + gZR PR) and subtract (gZR PL + gZL PR) Gamma(-p2):
         - Scalar PL: cPL * gZL - gZR * cPL_2
         - Scalar PR: cPR * gZR - gZL * cPR_2
         - slash(p) PL: cSpL * gZL - gZL * cSpL_2  (since PR slash(p) = slash(p) PL!)
         - slash(p) PR: cSpR * gZR - gZR * cSpR_2 *)
      Module[{buildZRHS, seT1, seT2, se1p1, se1p2, se2p1, se2p2, rVec, sChiCand, rhs0, rhs1, rhs2},
        buildZRHS[c1_, c2_] := {
          c1[[1]] * gZL - gZR * c2[[1]],
          c1[[2]] * gZR - gZL * c2[[2]],
          c1[[3]] * gZL - gZL * c2[[3]],
          c1[[4]] * gZR - gZR * c2[[4]],
          c1[[5]] * gZL - gZL * c2[[5]],
          c1[[6]] * gZR - gZR * c2[[6]]
        };
        seT1 = {-I*Global`mb, -I*Global`mb, I, I, 0, 0};
        seT2 = {-I*Global`mb, -I*Global`mb, 0, 0, -I, -I};
        rhs0 = eSym * buildZRHS[seT1, seT2];
        signZ = vgTrigReduce[lhsZ[[1, 3]] / rhs0[[3]]];
        If[!MemberQ[{1, -1}, signZ], signZ = 1];
        signChi = vgTrigReduce[(signZ * rhs0[[1]] - lhsZ[[1, 1]]) / (I * mz * lhsChi[[1, 1]])];
        If[!MemberQ[{1, -1}, signChi], signChi = 1];

        se1p1 = contractFermionVertex[seB[[2]], kMomSE1, False];
        se1p2 = contractFermionVertex[seB[[2]], kMomSE2, False];
        se2p1 = contractFermionVertex[seB[[3]], kMomSE1, False];
        se2p2 = contractFermionVertex[seB[[3]], kMomSE2, False];
        rhs1 = eSym * buildZRHS[se1p1, se1p2];
        rhs2 = eSym * buildZRHS[se2p1, se2p2];

        res0 = Map[vgTrigReduce, lhsZ[[1]] + signChi * I * mz * lhsChi[[1]] - signZ * rhs0];
        res1 = Map[vgTrigReduce[# /. cmsOnShellSub] &, lhsZ[[2]] + signChi * I * mz * lhsChi[[2]] - signZ * rhs1];
        res2 = Map[vgTrigReduce[# /. cmsOnShellSub] &, lhsZ[[3]] + signChi * I * mz * lhsChi[[3]] - signZ * rhs2];

        wardResults["Z_ffbar"] = <|
          "tree_sign_Z" -> vgStr[signZ],
          "tree_sign_chi" -> vgStr[signChi],
          "order0_exact_zero" -> (res0 === ConstantArray[0, 6]),
          "order1_exact_zero" -> (res1 === ConstantArray[0, 6]),
          "order2_exact_zero" -> (res2 === ConstantArray[0, 6]),
          "order1_residual" -> vgStr[res1],
          "order2_residual" -> vgStr[res2],
          "passed" -> (res0 === ConstantArray[0, 6] && res1 === ConstantArray[0, 6] && res2 === ConstantArray[0, 6])
        |>;
      ];
    ];

    (* --- Channel 3: A-W+-W- (Abelian BGF triple-gauge Ward identity at 1-loop & 2-loop!) --- *)
    Module[
      {vAWW, seWW, extractAWW, extractWW, res0, res1, res2, signW, eSym = Global`EL},
      vAWW = extractCT012[{FeynArts`V[10]} -> {FeynArts`V[30], -FeynArts`V[30]}, 1, 2];
      seWW = extractCT012[{FeynArts`V[30]} -> {FeynArts`V[30]}, 1, 1];

      (* Project contracted k1^mu Gamma_{mu alpha beta}(k1, p1, p2) onto Lorentz basis
         {g_{alpha beta}, p1_alpha p1_beta, p1_alpha p2_beta, p2_alpha p1_beta, p2_alpha p2_beta}
         with k1 = p1 + p2 (incoming k1, outgoing p1, p2). *)
      extractAWW[expr_] := Module[{x = expr, dot},
        x = x /. {
          FeynArts`FourMomentum[FeynArts`Incoming, 1] -> Global`p1 + Global`p2,
          FeynArts`FourMomentum[FeynArts`Outgoing, 1] -> Global`p1,
          FeynArts`FourMomentum[FeynArts`Outgoing, 2] -> Global`p2
        };
        (* Contract index 1 (photon Lorentz index) with k1 = p1 + p2 *)
        x = x /. {
          (z_ /; vgIsHead[z, "MetricTensor"] && Length[z] == 2 && z[[1, 2]] == 1) :> Global`FV[Global`p1 + Global`p2, z[[2, 2]]],
          (z_ /; vgIsHead[z, "MetricTensor"] && Length[z] == 2 && z[[2, 2]] == 1) :> Global`FV[Global`p1 + Global`p2, z[[1, 2]]],
          (z_ /; vgIsHead[z, "MetricTensor"] && Length[z] == 2) :> Global`g23,
          (z_ /; vgIsHead[z, "FourVector"] && Length[z] == 2 && z[[2, 2]] == 1) :> dot[z[[1]], Global`p1 + Global`p2],
          (z_ /; vgIsHead[z, "FourVector"] && Length[z] == 2) :> Global`FV[z[[1]], z[[2, 2]]]
        };
        dot[a_, b_] := Expand[
          Coefficient[Expand[a], Global`p1]*Coefficient[Expand[b], Global`p1]*Global`p1Sq +
          Coefficient[Expand[a], Global`p2]*Coefficient[Expand[b], Global`p2]*Global`p2Sq +
          (Coefficient[Expand[a], Global`p1]*Coefficient[Expand[b], Global`p2] +
           Coefficient[Expand[a], Global`p2]*Coefficient[Expand[b], Global`p1])*Global`p12
        ];
        x = Expand[x //. {
          Global`FV[a_ + b_, idx_] :> Global`FV[a, idx] + Global`FV[b, idx],
          Global`FV[c_ * a_, idx_] /; FreeQ[c, Global`p1 | Global`p2] :> c * Global`FV[a, idx]
        }];
        {
          Coefficient[x, Global`g23],
          Coefficient[Coefficient[x, Global`FV[Global`p1, 2]], Global`FV[Global`p1, 3]],
          Coefficient[Coefficient[x, Global`FV[Global`p1, 2]], Global`FV[Global`p2, 3]],
          Coefficient[Coefficient[x, Global`FV[Global`p2, 2]], Global`FV[Global`p1, 3]],
          Coefficient[Coefficient[x, Global`FV[Global`p2, 2]], Global`FV[Global`p2, 3]]
        }
      ];

      extractWW[expr_, momSym_, momSq_] := Module[{x = expr, mCoeff},
        mCoeff[m_] := Coefficient[Expand[m /. {
          FeynArts`FourMomentum[FeynArts`Incoming, 1] -> momSym,
          FeynArts`FourMomentum[FeynArts`Outgoing, 1] -> momSym,
          (z_ /; vgIsHead[z, "FourMomentum"]) :> momSym
        }], momSym];
        x = x /. {
          (z_ /; vgIsHead[z, "ScalarProduct"] && Length[z] == 2) :> mCoeff[z[[1]]] * mCoeff[z[[2]]] * momSq,
          (z_ /; vgIsHead[z, "MetricTensor"]) :> Global`g23,
          (z_ /; vgIsHead[z, "FourVector"] && Length[z] == 2 && z[[2, 2]] == 1) :> mCoeff[z[[1]]] * Global`FV[momSym, 2],
          (z_ /; vgIsHead[z, "FourVector"] && Length[z] == 2 && z[[2, 2]] == 2) :> mCoeff[z[[1]]] * Global`FV[momSym, 3]
        };
        x = Expand[x];
        {
          Coefficient[x, Global`g23],
          Coefficient[Coefficient[x, Global`FV[Global`p1, 2]], Global`FV[Global`p1, 3]],
          0, 0,
          Coefficient[Coefficient[x, Global`FV[Global`p2, 2]], Global`FV[Global`p2, 3]]
        } /. {
          Global`p1^2 -> Global`p1Sq, Global`p2^2 -> Global`p2Sq
        }
      ];

      Module[{lhs0, lhs1, lhs2, wwTreeDiff, ww1Diff, ww2Diff},
        lhs0 = extractAWW[vAWW[[1]]];
        lhs1 = extractAWW[vAWW[[2]]];
        lhs2 = extractAWW[vAWW[[3]]];
        (* Tree-level W+-W- inverse propagator (xi_B = 1): -I * ((p^2 - mw^2) g_{ab} - p_a p_b) (or transverse + gauge) *)
        wwTreeDiff = {-I*(Global`p1Sq - Global`p2Sq), I, 0, 0, -I};
        signW = vgTrigReduce[lhs0[[1]] / (eSym * wwTreeDiff[[1]])];
        If[!MemberQ[{1, -1}, signW], signW = 1];
        ww1Diff = extractWW[seWW[[2]], Global`p1, Global`p1Sq] - extractWW[seWW[[2]], Global`p2, Global`p2Sq];
        ww2Diff = extractWW[seWW[[3]], Global`p1, Global`p1Sq] - extractWW[seWW[[3]], Global`p2, Global`p2Sq];

        res0 = Map[vgTrigReduce, lhs0 - signW * eSym * wwTreeDiff];
        res1 = Map[vgTrigReduce[# /. cmsOnShellSub] &, lhs1 - signW * eSym * ww1Diff];
        res2 = Map[vgTrigReduce[# /. cmsOnShellSub] &, lhs2 - signW * eSym * ww2Diff];

        wardResults["A_WW"] = <|
          "tree_sign_locked" -> vgStr[signW],
          "order0_exact_zero" -> (res0 === ConstantArray[0, 5]),
          "order1_exact_zero" -> (res1 === ConstantArray[0, 5]),
          "order2_exact_zero" -> (res2 === ConstantArray[0, 5]),
          "order1_residual" -> vgStr[res1],
          "order2_residual" -> vgStr[res2],
          "passed" -> (res0 === ConstantArray[0, 5] && res1 === ConstantArray[0, 5] && res2 === ConstantArray[0, 5])
        |>;
      ];
    ];

    (* --- Channel 4: Z-H-Z (Electroweak spontaneous symmetry breaking Ward identity at 1-loop & 2-loop!) --- *)
    Module[
      {vZHZ, vChiHZ, seZChi, extractVec, lZHZ, lChiHZ, lZChi,
       eSym = Global`EL, mz = Global`mz, cw = Global`cw, sw = Global`sw, gZ,
       sChi, sZChi, res0, res1, res2},
      vZHZ = extractCT012[{FeynArts`V[20]} -> {FeynArts`S[10], FeynArts`V[20]}, 1, 2];
      vChiHZ = extractCT012[{FeynArts`S[20]} -> {FeynArts`S[10], FeynArts`V[20]}, 1, 2];
      seZChi = extractCT012[{FeynArts`V[20]} -> {FeynArts`S[20]}, 1, 1];
      gZ = eSym / (2 * cw * sw);

      (* Incoming k1 = pH + pZ (index 1 on V[20]), outgoing pH (S[10]), outgoing pZ (V[20], index 3 or 2).
         Contract k1^mu with index 1; project remaining free vector onto {pH_nu, pZ_nu}. *)
      extractVec[expr_, isZHZ_, is2Pt_] := Module[{x = expr},
        If[is2Pt,
          x = x /. FeynArts`FourMomentum[_, _] -> Global`pZ;
          x = x /. (z_ /; vgIsHead[z, "FourVector"]) :> Global`FV[z[[1]]],
          x = x /. {
            FeynArts`FourMomentum[FeynArts`Incoming, 1] -> Global`pH + Global`pZ,
            FeynArts`FourMomentum[FeynArts`Outgoing, 1] -> Global`pH,
            FeynArts`FourMomentum[FeynArts`Outgoing, 2] -> Global`pZ
          };
          If[isZHZ,
            x = x /. {
              (z_ /; vgIsHead[z, "MetricTensor"]) :> Global`FV[Global`pH + Global`pZ]
            },
            x = x /. {
              (z_ /; vgIsHead[z, "FourVector"]) :> Global`FV[z[[1]]]
            }
          ];
        ];
        x = Expand[x //. {
          Global`FV[a_ + b_] :> Global`FV[a] + Global`FV[b],
          Global`FV[c_ * a_] /; FreeQ[c, Global`pH | Global`pZ] :> c * Global`FV[a]
        }];
        {Coefficient[x, Global`FV[Global`pH]], Coefficient[x, Global`FV[Global`pZ]]}
      ];

      lZHZ = Table[extractVec[vZHZ[[j]], True, False], {j, 3}];
      lChiHZ = Table[extractVec[vChiHZ[[j]], False, False], {j, 3}];
      lZChi = Table[extractVec[seZChi[[j]], False, True], {j, 3}];
      (* Tree-level un-gauge-fixed Z-chi mixing matches SMbgf.mod C[S[20], V[20]] == {{0,0}, {0, -(dZH1*MZ)}},
         i.e. -(1 + dZH1 + dZH2) * MZ * pZ_nu (tree piece -MZ cancelled by background gauge fixing)! *)
      Module[{zChiTree = {0, -mz}, r0, r1, r2},
        sChi = vgTrigReduce[-lZHZ[[1, 1]] / (I * mz * lChiHZ[[1, 1]])];
        If[!MemberQ[{1, -1}, sChi], sChi = 1];
        sZChi = vgTrigReduce[-(lZHZ[[1, 2]] + sChi * I * mz * lChiHZ[[1, 2]]) / (gZ * zChiTree[[2]])];
        If[!MemberQ[{1, -1, I, -I}, sZChi], sZChi = 1];

        r0 = Map[vgTrigReduce, lZHZ[[1]] + sChi * I * mz * lChiHZ[[1]] + sZChi * gZ * zChiTree];
        r1 = Map[vgTrigReduce[# /. cmsOnShellSub] &, lZHZ[[2]] + sChi * I * mz * lChiHZ[[2]] + sZChi * gZ * lZChi[[2]]];
        r2 = Map[vgTrigReduce[# /. cmsOnShellSub] &, lZHZ[[3]] + sChi * I * mz * lChiHZ[[3]] + sZChi * gZ * lZChi[[3]]];

        wardResults["Z_H_Z"] = <|
          "tree_sign_chi" -> vgStr[sChi],
          "tree_sign_Zchi" -> vgStr[sZChi],
          "order0_exact_zero" -> (r0 === {0, 0}),
          "order1_exact_zero" -> (r1 === {0, 0}),
          "order2_exact_zero" -> (r2 === {0, 0}),
          "order1_residual" -> vgStr[r1],
          "order2_residual" -> vgStr[r2],
          "passed" -> (r0 === {0, 0} && r1 === {0, 0} && r2 === {0, 0})
        |>;
      ];
    ];

    vgReport["details"]["ward_channels"] = wardResults;
    Do[
      vgAddCheck["gate3_ward_" <> ch, TrueQ[wardResults[ch]["passed"]], wardResults[ch]],
      {ch, Keys[wardResults]}
    ];

    vgFinish[];
  ]
];

(* ---------------------------------------------------------------------------
   GATE 4 (1-Loop Multi-Process, 2-Loop 4a Zero-IR Pure-UV, 2-Loop 4b FNPY IR)
   All live computations use strictly SMbgfQCD_CMS_2Loop.mod (SHA-256 locked,
   zero edits) + Step 4 counterterm rule dictionaries + exact 105-digit 1L
   analytic masters (common_nlo.wl) + AMFlow2 (Theorem 1 measure) at >= 78
   working digits, enforcing explicit < 10^-70 pole & gauge-shift residuals.
   --------------------------------------------------------------------------- *)
If[MemberQ[{"gate4_1loop", "gate4_2loop_a", "gate4_2loop_b"}, vgMode],
  Module[
    {tol = 10^(-70), wp = Max[95, Round[Lookup[vgReq, "working_precision", 95]]],
     amfGoal = Max[78, Round[Lookup[vgReq, "amflow_precision_goal", 78]]],
     abissPath, workDir, modelPath, genPath, commonNloPath, heavyIRPath, amflowPath,
     liteRedPath, cacheDir, shaBefore, shaAfter, loaded,
     vgMakeGaugeRules, vgFinishLorentz, vgPartialFractionProps,
     vgSU3Gens, vgLorentzIndexQ, vgIs1PIQ, vgReduceJ1, vgRawTadpoleSeries, vgRawBubbleSeries,
     vgEval1LAnalytic, vgEvalFamilyAMF, vgMassToAMFSpec, vgAveragePerpPoly,
     vgReduce1LLightlike2Pt, vgBuild1L2to2Reducer, vgAMFLoaded = False,
     vgEnsureAMFlow, vgLoadCTRules, vgMassRulesExact, vgMassRulesNum, vgMuVal, vgFAMassToLower,
     vgHeavyQuarkGammaSoft, vgApplyFNPYOperator, vgEvalSumsAndColor},

    (* Exact closed-form abelianized FNPY heavy-quark 1-loop & 2-loop IR helper *)
    vgHeavyQuarkGammaSoft[s_, mQ_, direction_:1] := Module[{beta, cuspRatio, logX},
      beta = Sqrt[1 - 4 * mQ^2 / s];
      cuspRatio = (1 + beta^2) / (2 * beta);
      logX = Log[(1 - beta) / (1 + beta)] + direction * I * Pi;
      -2 * (1 + cuspRatio * logX)
    ];

    (* FNPY 2-loop abelianized mixed O(alpha * alpha_s) residual for on-shell final-state vertex:
       M_R^(1,1) - I^(1,0) * M_R^(0,1) - I^(0,1) * M_R^(1,0) + I^(1,0) * I^(0,1) * M^(0,0)
       where all amplitudes are normalized per loop by S_eps^(-L), S_eps = (4 Pi Exp[-EulerGamma])^eps,
       and couplings a_e = EL^2/(16 Pi^2), a_s = GS^2/(16 Pi^2). *)
    vgApplyFNPYOperator[m00_, m10_, m01_, m11_, s_, mQ_, qQ_, epsSym_, direction_:1, prec_:95] := Module[
      {cf = 4/3, gammaSoft, i10, i01, residual, poles, maxMag},
      gammaSoft = N[vgHeavyQuarkGammaSoft[s, mQ, direction], prec];
      i10 = (qQ^2 * gammaSoft) / epsSym;
      i01 = (cf * gammaSoft) / epsSym;
      residual = Expand[N[Normal[Series[
        m11 - i10 * m01 - i01 * m10 + i10 * i01 * m00,
        {epsSym, 0, 0}
      ]], prec]];
      poles = Association @ Table[
        "eps_" <> ToString[p] -> vgFormatMag[Coefficient[residual, epsSym, p]],
        {p, {-4, -3, -2, -1}}
      ];
      maxMag = Max[Table[Abs[Coefficient[residual, epsSym, p]], {p, {-4, -3, -2, -1}}]];
      <|
        "poles" -> poles,
        "max_pole_magnitude" -> vgFormatMag[maxMag],
        "finite_part" -> vgFormatMag[Coefficient[residual, epsSym, 0]],
        "passed" -> (NumericQ[maxMag] && TrueQ[maxMag < 10^(-70)])
      |>
    ];

    (* Direct analytic payload shortcut for unit/offline testing of FNPY operator *)
    Module[{payload = Lookup[vgReq, "evaluation_payload", <||>]},
      If[vgMode === "gate4_2loop_b" && KeyExistsQ[payload, "m00_wl"],
        Module[{m00, m10, m01, m11, sVal, mQVal, qQVal, dir, fnpyRes},
          m00 = vgParseExpr[payload["m00_wl"]];
          m10 = vgParseExpr[payload["m10_wl"]];
          m01 = vgParseExpr[payload["m01_wl"]];
          m11 = vgParseExpr[payload["m11_wl"]];
          sVal = vgParseExpr[payload["s_wl"]];
          mQVal = vgParseExpr[payload["mQ_wl"]];
          qQVal = vgParseExpr[payload["qQ_wl"]];
          dir = Lookup[payload, "direction", 1];
          fnpyRes = vgApplyFNPYOperator[m00, m10, m01, m11, sVal, mQVal, qQVal, Global`eps, dir, wp];
          vgReport["details"]["fnpy_on_shell_vertex"] = fnpyRes;
          vgAddCheck["gate4b_fnpy_poles_lt_1e70", TrueQ[fnpyRes["passed"]], fnpyRes];
          vgFinish[];
        ]
      ]
    ];

    (* --- Live WG1 Execution Setup (SHA-256 locked, zero .mod edits) --- *)
    abissPath = Lookup[vgReq, "abiss_path", "/opt/hep/abiss/Abiss.m"];
    workDir = Lookup[vgReq, "work_dir", DirectoryName[vgRepPath]];
    modelPath = Lookup[vgReq, "model_path", ""];
    genPath = Lookup[vgReq, "generic_model_path", ""];
    commonNloPath = Lookup[vgReq, "common_nlo_path", ""];
    heavyIRPath = Lookup[vgReq, "heavy_quark_ir_path", ""];
    amflowPath = Lookup[vgReq, "amflow_path", "/opt/hep/amflow2/AMFlow.m"];
    liteRedPath = Lookup[vgReq, "litered_path", "/opt/hep/LiteRed2/LiteRed.m"];
    cacheDir = Lookup[vgReq, "cache_dir", FileNameJoin[{workDir, "amf_cache"}]];
    CreateDirectory[cacheDir, CreateIntermediateDirectories -> True];

    If[!FileExistsQ[modelPath], vgFail["Gate 4 model_path missing: " <> ToString[modelPath]]];
    If[!FileExistsQ[genPath], vgFail["Gate 4 generic_model_path missing: " <> ToString[genPath]]];
    If[StringQ[commonNloPath] && FileExistsQ[commonNloPath], Get[commonNloPath]];
    If[StringQ[heavyIRPath] && FileExistsQ[heavyIRPath], Get[heavyIRPath]];

    shaBefore = FileHash[modelPath, "SHA256", "HexString"];
    vgReport["details"]["model_sha256_before"] = shaBefore;

    loaded = vgLoadABISSAndModel[abissPath, workDir, modelPath, genPath];

    vgMakeGaugeRules[xiVal_] := {
      (g_Symbol[s_Symbol] /; SymbolName[g] === "GaugeXi" && SymbolName[s] === "Q") :> xiVal,
      (g_Symbol[s_Symbol] /; SymbolName[g] === "GaugeXi" && MemberQ[{"bg", "g", "G", "B"}, SymbolName[s]]) :> 1
    };

    vgFAMassToLower = {
      Global`CW -> Global`cw, Global`SW -> Global`sw, Global`CW2 -> Global`cw^2, Global`SW2 -> Global`sw^2,
      Global`MW -> Global`mw, Global`MW2 -> Global`mw^2, Global`MZ -> Global`mz, Global`MZ2 -> Global`mz^2,
      Global`MH -> Global`mh, Global`MH2 -> Global`mh^2,
      Global`ME -> Global`me, Global`ME2 -> Global`me^2, Global`MM -> Global`mm, Global`MM2 -> Global`mm^2,
      Global`ML -> Global`ml, Global`ML2 -> Global`ml^2,
      Global`MU -> Global`mu, Global`MU2 -> Global`mu^2, Global`MD -> Global`md, Global`MD2 -> Global`md^2,
      Global`MC -> Global`mc, Global`MC2 -> Global`mc^2, Global`MS -> Global`ms, Global`MS2 -> Global`ms^2,
      Global`MT -> Global`mt, Global`MT2 -> Global`mt^2, Global`MB -> Global`mb, Global`MB2 -> Global`mb^2
    };

    (* Parse exact rational CMS masses and mu_R from request *)
    Module[{mAssoc = Lookup[vgReq, "masses_wl", <||>], cwEx, cw2Ex, sw2Ex},
      vgMassRulesExact = <||>;
      KeyValueMap[(vgMassRulesExact[Symbol["Global`" <> #1]] = vgParseExpr[#2]) &, mAssoc];
      If[KeyExistsQ[vgMassRulesExact, Global`mw] && KeyExistsQ[vgMassRulesExact, Global`mz],
        cwEx = Simplify[vgMassRulesExact[Global`mw] / vgMassRulesExact[Global`mz]];
        cw2Ex = Simplify[cwEx^2];
        sw2Ex = Simplify[1 - cw2Ex];
        vgMassRulesExact[Global`cw2] = cw2Ex;
        vgMassRulesExact[Global`sw2] = sw2Ex;
        vgMassRulesExact[Global`cw] = cwEx;
        vgMassRulesExact[Global`sw] = Sqrt[sw2Ex];
      ];
      vgMassRulesNum = Association @ KeyValueMap[#1 -> N[#2, wp + 110] &, vgMassRulesExact];
      vgMuVal = vgParseExpr[Lookup[vgReq, "mu_R_wl", "1"]];
    ];

    vgLoadCTRules[path_String] := Module[{raw},
      If[!FileExistsQ[path], vgFail["Counterterm rules file missing: " <> path]];
      raw = Get[path];
      Which[
        AssociationQ[raw] && KeyExistsQ[raw, "rules_eps"], raw["rules_eps"],
        ListQ[raw], raw /. Global`\[Epsilon] -> Global`eps,
        True, vgFail["Unrecognized counterterm rules format in: " <> path]
      ]
    ];

    vgEnsureAMFlow[] := If[!vgAMFLoaded,
      If[!FileExistsQ[amflowPath], vgFail["AMFlow.m missing: " <> amflowPath]];
      Block[{$Context = "Global`", $ContextPath = {"System`", "Global`"}},
        Get[amflowPath];
      ];
      If[StringQ[Environment["HEP_STRICT_DESOLVER"]] && FileExistsQ[Environment["HEP_STRICT_DESOLVER"]],
        AMFlow`Private`$DESolverPath = Environment["HEP_STRICT_DESOLVER"]
      ];
      If[StringQ[Environment["HEP_WOLFRAM_KERNEL"]] && StringLength[Environment["HEP_WOLFRAM_KERNEL"]] > 0,
        AMFlow`Private`$WolframPath = Environment["HEP_WOLFRAM_KERNEL"]
      ];
      Module[{kiraBin = Lookup[vgReq, "kira_bin", "/opt/hep/kira3/bin/kira"],
              fermBin = Lookup[vgReq, "fermat_bin", "/opt/hep/fermat/fer64"]},
        If[NameQ["Kira`$KiraExecutable"] && StringQ[kiraBin] && FileExistsQ[kiraBin],
          Kira`$KiraExecutable = kiraBin
        ];
        If[NameQ["Kira`$FermatExecutable"] && StringQ[fermBin] && FileExistsQ[fermBin],
          Kira`$FermatExecutable = fermBin
        ];
      ];
      Module[{optNames = First /@ Options[AMFlow`SetAMFOptions]},
        If[MemberQ[optNames, "IBP"],
          AMFlow`SetAMFOptions["IBP" -> "Kira", "DESolver" -> "CPP"],
          If[NameQ["AMFlow`SetReductionOptions"], AMFlow`SetReductionOptions["IBPReducer" -> "Kira", "BlackBoxDot" -> 1]];
          If[NameQ["AMFlow`SetReducerOptions"], AMFlow`SetReducerOptions["ReductionMode" -> "Kira"]];
          AMFlow`SetAMFOptions["DESolver" -> "CPP"]
        ];
        If[MemberQ[optNames, "UseCache"], AMFlow`SetAMFOptions["UseCache" -> False]];
        If[MemberQ[optNames, "SplitTarget"], AMFlow`SetAMFOptions["SplitTarget" -> False]];
        If[MemberQ[optNames, "ChopPre"], AMFlow`SetAMFOptions["ChopPre" -> Max[75, amfGoal]]];
      ];
      AMFlow`AMFlowInfo["NThread"] = 1;
      vgAMFLoaded = True;
    ];

    (* Exact splitter for arbitrary R_xi expressions containing 0, 1, or sums/products of
       FeynAmpDenominator[...] AND/OR bare PropagatorDenominator[mom, mass] (any context!) *)
    vgSplitByDenominators[rawExpr_, momRules_List, zeroMeQ_:False] := Module[
      {ex, pdHead, normPD, pdList, pdVars, pdToVar, varToPair, exTag, rules, out = {}},
      If[TrueQ[rawExpr === 0], Return[{}]];
      normPD[m_, ms_] := Module[{m2 = Expand[m /. momRules], ms2 = ms /. vgFAMassToLower},
        If[TrueQ[zeroMeQ], ms2 = ms2 /. {Global`me -> 0, Global`ME -> 0}];
        pdHead[m2, ms2]
      ];
      ex = rawExpr /. {
        (z_ /; vgIsHead[z, "FeynAmpDenominator"]) :> (Times @@ (List @@ z))
      };
      ex = ex /. {
        (z_ /; vgIsHead[z, "PropagatorDenominator"] && Length[z] == 2) :> normPD[z[[1]], z[[2]]],
        (z_ /; vgIsHead[z, "PropagatorDenominator"] && Length[z] == 3) :> normPD[z[[1]], z[[2]]]^z[[3]]
      };
      pdList = DeleteDuplicates[Cases[ex, pdHead[_, _], {0, Infinity}]];
      If[Length[pdList] == 0, Return[{{{}, ex}}]];
      pdVars = Table[Unique["vgPDV"], {Length[pdList]}];
      pdToVar = Thread[pdList -> pdVars];
      varToPair = Association @ Table[pdVars[[i]] -> {pdList[[i, 1]], pdList[[i, 2]]}, {i, Length[pdList]}];
      exTag = Expand[ex /. pdToVar];
      rules = CoefficientRules[exTag, pdVars];
      Do[
        Module[{exps = First[r], coeff = Last[r], props = {}},
          Do[
            If[exps[[i]] > 0,
              Do[AppendTo[props, varToPair[pdVars[[i]]]], {exps[[i]]}]
            ],
            {i, Length[pdVars]}
          ];
          AppendTo[out, {props, coeff}];
        ],
        {r, rules}
      ];
      out
    ];

    (* Exact partial-fractioning of repeated-momentum propagators with distinct masses (e.g. xi_Q = 2 gauge!) *)
    vgPartialFractionProps[propList_List] := Module[{step},
      step[terms_List] := Module[{out = {}, changed = False},
        Do[
          Module[{c = t[[1]], ps = t[[2]], i, j, found = False},
            For[i = 1, i <= Length[ps] && !found, i++,
              For[j = i + 1, j <= Length[ps] && !found, j++,
                If[(Expand[ps[[i, 1]] - ps[[j, 1]]] === 0 || Expand[ps[[i, 1]] + ps[[j, 1]]] === 0) &&
                   Simplify[ps[[i, 2]]^2 - ps[[j, 2]]^2] =!= 0,
                  Module[{dm2 = Simplify[ps[[i, 2]]^2 - ps[[j, 2]]^2], psA, psB},
                    psA = Delete[ps, j];
                    psB = Delete[ps, i];
                    AppendTo[out, {c / dm2, psA}];
                    AppendTo[out, {-c / dm2, psB}];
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

    (* Exact color / CKM / generation sum evaluation using exact SU(3) Gell-Mann generators *)
    vgSU3Gens = {
      {{0, 1, 0}, {1, 0, 0}, {0, 0, 0}},
      {{0, -I, 0}, {I, 0, 0}, {0, 0, 0}},
      {{1, 0, 0}, {0, -1, 0}, {0, 0, 0}},
      {{0, 0, 1}, {0, 0, 0}, {1, 0, 0}},
      {{0, 0, -I}, {0, 0, 0}, {I, 0, 0}},
      {{0, 0, 0}, {0, 0, 1}, {0, 1, 0}},
      {{0, 0, 0}, {0, 0, -I}, {0, I, 0}},
      DiagonalMatrix[{1, 1, -2}] / Sqrt[3]
    } / 2;

    vgEvalSumsAndColor[expr_] := Module[{res = expr, extSums, sums, applyColorRules, sumOneIdx, pullColor, leftover},
      res = res /. {Global`o1 -> 1, Global`o2 -> 1};
      (* Expand FeynArts IndexSum[body, {idx, n}] and generation mass arrays MQU/MQD/MLE *)
      res = res //. {
        (z_ /; vgIsHead[z, "IndexSum"] && Length[z] == 2 && ListQ[z[[2]]] && Length[z[[2]]] == 2 && IntegerQ[z[[2, 2]]]) :>
          Total[Table[z[[1]] /. z[[2, 1]] -> kk, {kk, 1, z[[2, 2]]}]]
      };
      res = res /. {
        (z_ /; vgIsHead[z, "MQU"] && Length[z] == 1 && IntegerQ[z[[1]]]) :> {Global`mu, Global`mc, Global`mt}[[z[[1]]]],
        (z_ /; vgIsHead[z, "MQD"] && Length[z] == 1 && IntegerQ[z[[1]]]) :> {Global`md, Global`ms, Global`mb}[[z[[1]]]],
        (z_ /; vgIsHead[z, "MLE"] && Length[z] == 1 && IntegerQ[z[[1]]]) :> {Global`me, Global`mm, Global`ml}[[z[[1]]]]
      };
      applyColorRules[e_] := e /. {
        (z_ /; vgIsHead[z, "CKM"] && Length[z] == 2) :> If[z[[1]] === z[[2]], 1, 0],
        (z_ /; vgIsHead[z, "CKMC"] && Length[z] == 2) :> If[z[[1]] === z[[2]], 1, 0],
        (z_ /; vgIsHead[z, "IndexDelta"] && Length[z] == 2) :>
          If[z[[1]] === z[[2]], 1, If[IntegerQ[z[[1]]] && IntegerQ[z[[2]]], 0, z]],
        (z_ /; vgIsHead[z, "SUNT"] && Length[z] == 3 && IntegerQ[z[[1]]] && IntegerQ[z[[2]]] && IntegerQ[z[[3]]]) :>
          vgSU3Gens[[z[[1]], z[[2]], z[[3]]]]
      };
      res = applyColorRules[res];
      (* Exact d-dim chiral collapse P_L + P_R = 1 for pure-vector vertices (photon, gluon) *)
      res = res /. {
        a_. * FeynArts`NonCommutative[x__, Global`ChiralityProjector[-1]] +
        a_. * FeynArts`NonCommutative[x__, Global`ChiralityProjector[1]] :> a * FeynArts`NonCommutative[x]
      };
      (* Pull c-number color/CKM factors (SUNT, SUNF, IndexDelta, CKM, CKMC) OUT of MatrixTrace/FermionChain
         BEFORE SumOver expansion so color sums (e.g. 8*3*3 = 72 terms in 2L QCD) never duplicate Dirac traces! *)
      pullColor[e_] := Module[{cPat, out = e},
        cPat = z_ /; (vgIsHead[z, "SUNT"] || vgIsHead[z, "SUNF"] || vgIsHead[z, "IndexDelta"] || vgIsHead[z, "CKM"] || vgIsHead[z, "CKMC"]);
        out = out /. (h_ /; vgIsHead[h, "MatrixTrace"] || vgIsHead[h, "FermionChain"]) :>
          Module[{args = List @@ h, pref = 1, newArgs},
            newArgs = Table[
              Module[{arg = a, cs, collected},
                If[FreeQ[arg, cPat],
                  arg,
                  cs = DeleteDuplicates[Cases[arg, cPat, {0, Infinity}]];
                  collected = Collect[arg, cs];
                  If[Head[collected] === Times,
                    Module[{fs = List @@ collected, cFs, restFs},
                      cFs = Select[fs, !FreeQ[#, cPat] && FreeQ[#, _FeynArts`NonCommutative | _Global`DiracMatrix | _Global`DiracSlash | _Global`ChiralityProjector | _FeynArts`DiracSpinor] &];
                      restFs = Select[fs, !MemberQ[cFs, #] &];
                      If[Length[cFs] > 0,
                        pref *= Times @@ cFs;
                        Times @@ restFs,
                        collected
                      ]
                    ],
                    collected
                  ]
                ]
              ],
              {a, args}
            ];
            pref * (Head[h] @@ newArgs)
          ];
        out
      ];
      res = pullColor[res];
      (* Fix external SumOver[idx, n, External] to concrete index 1 (e.g. diagonal colour singlet q_1 qbar_1) *)
      extSums = DeleteDuplicates[Cases[res,
        (z_ /; vgIsHead[z, "SumOver"] && Length[z] == 3) :> z[[1]],
        {0, Infinity}]];
      res = res /. (z_ /; vgIsHead[z, "SumOver"] && Length[z] == 3) :> 1;
      If[Length[extSums] > 0, res = res /. Thread[extSums -> 1]];
      sums = DeleteDuplicates[Cases[res,
        (z_ /; vgIsHead[z, "SumOver"] && Length[z] == 2 && IntegerQ[z[[2]]]) :> {z[[1]], z[[2]]},
        {0, Infinity}]];
      sumOneIdx[e_, idx_, n_Integer] := Module[{cleaned, factors, dep, indep, depSum},
        cleaned = e /. (z_ /; vgIsHead[z, "SumOver"] && Length[z] == 2 && z[[1]] === idx && z[[2]] === n) :> 1;
        If[FreeQ[cleaned, idx], Return[n * cleaned]];
        If[Head[cleaned] === Times,
          factors = List @@ cleaned;
          dep = Times @@ Select[factors, !FreeQ[#, idx] &];
          indep = Times @@ Select[factors, FreeQ[#, idx] &];
          depSum = Total[Table[applyColorRules[dep /. idx -> k], {k, 1, n}]];
          Return[indep * depSum]
        ];
        Total[Table[applyColorRules[cleaned /. idx -> k], {k, 1, n}]]
      ];
      Do[
        res = sumOneIdx[res, g[[1]], g[[2]]];
        If[TrueQ[res === 0], Break[]],
        {g, sums}
      ];
      (* Any remaining unsummed Index[Colour, _] is an external quark colour index -> fix to diagonal (1,1) singlet *)
      res = res /. (z_ /; vgIsHead[z, "Index"] && Length[z] == 2 && Head[z[[1]]] === Symbol && SymbolName[z[[1]]] === "Colour") :> 1;
      res = applyColorRules[res];
      res = res /. {
        (z_ /; vgIsHead[z, "SumOver"] && Length[z] == 2 && IntegerQ[z[[2]]]) :> z[[2]],
        (z_ /; vgIsHead[z, "SumOver"]) :> 1
      };
      res = res /. {
        Global`Mass[FeynArts`F[1, {_}]] -> 0,
        Global`Mass[FeynArts`F[2, {1}]] -> Global`me, Global`Mass[FeynArts`F[2, {2}]] -> Global`mm, Global`Mass[FeynArts`F[2, {3}]] -> Global`ml,
        Global`Mass[FeynArts`F[3, {1}]] -> Global`mu, Global`Mass[FeynArts`F[3, {2}]] -> Global`mc, Global`Mass[FeynArts`F[3, {3}]] -> Global`mt,
        Global`Mass[FeynArts`F[4, {1}]] -> Global`md, Global`Mass[FeynArts`F[4, {2}]] -> Global`ms, Global`Mass[FeynArts`F[4, {3}]] -> Global`mb,
        FeynArts`Mass[FeynArts`F[1, {_}]] -> 0,
        FeynArts`Mass[FeynArts`F[2, {1}]] -> Global`me, FeynArts`Mass[FeynArts`F[2, {2}]] -> Global`mm, FeynArts`Mass[FeynArts`F[2, {3}]] -> Global`ml,
        FeynArts`Mass[FeynArts`F[3, {1}]] -> Global`mu, FeynArts`Mass[FeynArts`F[3, {2}]] -> Global`mc, FeynArts`Mass[FeynArts`F[3, {3}]] -> Global`mt,
        FeynArts`Mass[FeynArts`F[4, {1}]] -> Global`md, FeynArts`Mass[FeynArts`F[4, {2}]] -> Global`ms, FeynArts`Mass[FeynArts`F[4, {3}]] -> Global`mb
      };
      leftover = DeleteDuplicates[Cases[res,
        s_Symbol /; Context[Unevaluated[s]] =!= "System`" &&
          MemberQ[{"SumOver", "IndexSum", "SUNT", "SUNF", "IndexDelta", "CKM", "CKMC", "MQU", "MQD", "MLE"}, SymbolName[Unevaluated[s]]] :>
            Context[Unevaluated[s]] <> SymbolName[Unevaluated[s]],
        {0, Infinity}, Heads -> True]];
      If[Length[leftover] > 0,
        vgFail["vgEvalSumsAndColor left unevaluated color/index symbols: " <> ToString[leftover, InputForm] <>
          " in " <> ToString[Short[res, 3]]]
      ];
      res
    ];

    vgLorentzIndexQ[z_] := vgIsHead[z, "Index"] && Length[z] == 2 && Head[z[[1]]] === Symbol && SymbolName[z[[1]]] === "Lorentz";

    vgFinishLorentz[expr_, dropOddEpsQ_:True, fastSubRules_List:{}] := Module[{y = expr, marker = Unique["vgTr"], badSyms, contractOneIdx, dummyIdxs},
      If[TrueQ[y === 0], Return[0]];
      (* Contract explicit MetricTensor[mu, nu] BEFORE ABISS`ComputeTrace for 2-loop traces so gamma^mu ... gamma_mu
         collapses inside GTr instead of expanding 12-gamma uncontracted traces (skip in 1-loop 2->2 where ReplaceRepeated is slow)! *)
      If[vgMode =!= "gate4_1loop",
        y = y //. {
          (z_ /; vgIsHead[z, "MetricTensor"] && Length[z] == 2 && vgLorentzIndexQ[z[[1]]] && vgLorentzIndexQ[z[[2]]] && z[[1]] === z[[2]]) :> Global`vgDim,
          (z_ /; vgIsHead[z, "MetricTensor"] && Length[z] == 2 && vgLorentzIndexQ[z[[1]]] && vgLorentzIndexQ[z[[2]]] && z[[1]] =!= z[[2]])^2 :> Global`vgDim,
          (z_ /; vgIsHead[z, "MetricTensor"] && Length[z] == 2 && vgLorentzIndexQ[z[[1]]] && vgLorentzIndexQ[z[[2]]] && z[[1]] =!= z[[2]]) * rest_ :>
            (rest /. z[[2]] -> z[[1]])
        }
      ];
      contractOneIdx[eIn_, u_] := Module[{go},
        go[e_] := Which[
          FreeQ[e, u], e,
          Head[e] === Plus, go /@ e,
          Head[e] === Times, Module[{fs = List @@ e, dep, indep, expDep},
            dep = Select[fs, !FreeQ[#, u] &];
            indep = Select[fs, FreeQ[#, u] &];
            expDep = Expand[Times @@ dep] /. {
              ABISS`SP[u, u] :> Global`vgDim,
              ABISS`SP[u, a_] * ABISS`SP[u, b_] :> ABISS`SP[a, b],
              ABISS`SP[u, a_]^2 :> ABISS`SP[a, a]
            };
            If[Length[fastSubRules] > 0, expDep = expDep /. fastSubRules];
            (Times @@ indep) * expDep
          ],
          True, e /. {
            ABISS`SP[u, u] :> Global`vgDim,
            ABISS`SP[u, a_] * ABISS`SP[u, b_] :> ABISS`SP[a, b],
            ABISS`SP[u, a_]^2 :> ABISS`SP[a, a]
          }
        ];
        go[eIn]
      ];
      y = y /. {
        Dot[a_, b_] :> ABISS`SP[a, b],
        (z_ /; vgIsHead[z, "ScalarProduct"] && Length[z] == 2) :> ABISS`SP[z[[1]], z[[2]]],
        (z_ /; vgIsHead[z, "FourVector"] && Length[z] == 2 && vgLorentzIndexQ[z[[2]]]) :>
          ABISS`SP[z[[1]], {ABISS`Private`FAIn[Last[z[[2]]]]}],
        (z_ /; vgIsHead[z, "MetricTensor"] && Length[z] == 2 && vgLorentzIndexQ[z[[1]]] && vgLorentzIndexQ[z[[2]]]) :>
          ABISS`SP[{ABISS`Private`FAIn[Last[z[[1]]]]}, {ABISS`Private`FAIn[Last[z[[2]]]]}]
      };
      y = ABISS`ComputeTrace[marker * y] / marker;
      (* Apply optional numeric/kinematic substitution rules BEFORE Expand to prevent symbolic cw/sw rational blowup *)
      If[Length[fastSubRules] > 0, y = y /. fastSubRules];
      (* Normalize InactiveEp -> ABISS`Ep and InactiveSP/InactiveSP4/SP4 -> ABISS`SP *)
      y = y /. {
        Dot[a_, b_] :> ABISS`SP[a, b],
        (z_ /; vgIsHead[z, "ScalarProduct"] && Length[z] == 2) :> ABISS`SP[z[[1]], z[[2]]],
        (s_Symbol /; MemberQ[{"InactiveSP", "InactiveSP4", "SP4"}, SymbolName[Unevaluated[s]]]) :> ABISS`SP,
        (s_Symbol /; MemberQ[{"InactiveEp", "Eps", "LeviCivita", "EpsTensor", "LC"}, SymbolName[Unevaluated[s]]]) :> ABISS`Ep
      };
      (* Contract all dummy Lorentz indices NOT inside ABISS`Ep one index at a time BEFORE Expand[y]!
         Prevents exponential 3^V * 2^P blowup on multi-gauge-boson diagrams (e.g. ee_ww at xi_Q = 2)! *)
      dummyIdxs = DeleteDuplicates[Cases[y, ABISS`SP[u_List, _] | ABISS`SP[_, u_List] :> u, Infinity]];
      Do[
        If[FreeQ[y, ABISS`Ep[___, u, ___]],
          y = contractOneIdx[y, u]
        ],
        {u, dummyIdxs}
      ];
      y = Expand[y];
      (* Only contract Ep pairs if any actually survived Expand (normally 0 because ABISS`Ep UpValue fires during Expand) *)
      If[!FreeQ[y, ABISS`Ep],
        If[!FreeQ[y, _ABISS`Ep * _ABISS`Ep] || !FreeQ[y, _ABISS`Ep^2],
          y = y //. {
            ABISS`Ep[a1_, a2_, a3_, a4_] * ABISS`Ep[b1_, b2_, b3_, b4_] :>
              -Det[Table[ABISS`SP[{a1, a2, a3, a4}[[ii]], {b1, b2, b3, b4}[[jj]]], {ii, 4}, {jj, 4}]],
            ABISS`Ep[a1_, a2_, a3_, a4_]^2 :>
              -Det[Table[ABISS`SP[{a1, a2, a3, a4}[[ii]], {a1, a2, a3, a4}[[jj]]], {ii, 4}, {jj, 4}]]
          };
        ];
        If[TrueQ[dropOddEpsQ],
          y = y /. ABISS`Ep[___] :> 0
        ];
      ];
      (* Resolve InactiveSP4 produced by ABISS`Ep*Ep in NDR d-dim, then contract dummy Lorentz indices *)
      y = y /. {
        (s_Symbol /; MemberQ[{"InactiveSP", "InactiveSP4", "SP4"}, SymbolName[Unevaluated[s]]]) :> ABISS`SP
      };
      If[Length[fastSubRules] > 0, y = y /. fastSubRules];
      y = Expand[y];
      If[!FreeQ[y, ABISS`SP[_List, _]],
        y = y //. {
          ABISS`SP[u_List, u_List] :> Global`vgDim,
          ABISS`SP[u_List, a_] * ABISS`SP[u_List, b_] :> ABISS`SP[a, b],
          ABISS`SP[u_List, a_]^2 :> ABISS`SP[a, a]
        };
      ];
      y = Expand[y /. {ABISS`d -> Global`vgDim, ABISS`\[Mu] -> Global`\[Mu], FeynArts`\[Mu] -> Global`\[Mu]}];
      badSyms = DeleteDuplicates[Cases[y,
        s_Symbol /; Context[Unevaluated[s]] =!= "System`" &&
          MemberQ[{"MatrixTrace", "FermionChain", "NonCommutative", "DiracSlash", "DiracMatrix",
                   "ChiralityProjector", "PolarizationVector", "MetricTensor", "FourVector",
                   "PropagatorDenominator", "FeynAmpDenominator", "ScalarProduct", "Ep", "SP4", "InactiveSP", "InactiveSP4"},
                  SymbolName[Unevaluated[s]]] :> Context[Unevaluated[s]] <> SymbolName[Unevaluated[s]],
        {0, Infinity}, Heads -> True]];
      If[!FreeQ[y, _Dot], AppendTo[badSyms, "System`Dot"]];
      If[Length[badSyms] > 0,
        vgFail["vgFinishLorentz left unevaluated Lorentz/Dirac symbols: " <> ToString[badSyms, InputForm]]
      ];
      y
    ];

    (* Exact graph-theoretic 1PI predicate for 2-loop 1->1 and 1->2 topologies *)
    vgIs1PIQ[top_] := Module[{props, intProps, verts, isConnWithout},
      props = Cases[top, FeynArts`Propagator[t_][v1_, v2_, ___] :> {t, v1, v2}, Infinity];
      intProps = Select[props, !MatchQ[#[[1]], FeynArts`Incoming | FeynArts`Outgoing] &];
      If[Length[intProps] == 0, Return[True]];
      verts = DeleteDuplicates[Flatten[intProps[[All, {2, 3}]]]];
      If[Length[verts] <= 1, Return[True]];
      isConnWithout[dropIdx_Integer] := Module[{edges, adj, vis, q, cur, nbs},
        edges = Delete[intProps, dropIdx][[All, {2, 3}]];
        adj = AssociationMap[{} &, verts];
        Do[
          If[e[[1]] =!= e[[2]],
            adj[e[[1]]] = Append[adj[e[[1]]], e[[2]]];
            adj[e[[2]]] = Append[adj[e[[2]]], e[[1]]];
          ],
          {e, edges}
        ];
        vis = <|First[verts] -> True|>; q = {First[verts]};
        While[Length[q] > 0,
          cur = First[q]; q = Rest[q]; nbs = adj[cur];
          Do[If[!KeyExistsQ[vis, nb], vis[nb] = True; q = Append[q, nb]], {nb, nbs}];
        ];
        Length[vis] === Length[verts]
      ];
      AllTrue[Range[Length[intProps]], isConnWithout]
    ];

    (* Exact 1-loop 2-point scalar IBP reducer to vgA0Sym[m] and vgB0Sym[s, m1, m2] (handles arbitrary powers a1, a2 >= 1
       including massless double photon propagators from xi_Q = 2!) *)
    vgReduceJ1[s_, m1_, m2_, a1_Integer, a2_Integer] := vgReduceJ1[s, m1, m2, a1, a2] = Module[
      {vgD = Global`vgDim, sV, m1s, m2s, eq1, eq2, j1p, j2p, sol},
      sV = Simplify[s /. Normal[vgMassRulesExact]];
      m1s = Simplify[m1^2 /. Normal[vgMassRulesExact]];
      m2s = Simplify[m2^2 /. Normal[vgMassRulesExact]];
      If[a1 <= 0 && a2 <= 0, Return[0]];
      If[a2 == 0,
        If[TrueQ[m1s == 0], Return[0]];
        If[a1 == 1, Return[Global`vgA0Sym[m1]]];
        Return[Together[((vgD - 2*(a1 - 1))/(2*(a1 - 1)*m1s)) * vgReduceJ1[s, m1, m2, a1 - 1, 0]]]
      ];
      If[a1 == 0, Return[vgReduceJ1[s, m2, m1, a2, 0]]];
      If[a2 < 0,
        If[TrueQ[m1s == 0], Return[0]];
        Module[{n = -a2, delta = sV + m1s - m2s, d1Sym, poly},
          poly = Expand[Sum[
            Binomial[n, 2*r] * ((2*r)! / (r! * Pochhammer[vgD/2, r])) * sV^r *
            (d1Sym + delta)^(n - 2*r) * (d1Sym + m1s)^r,
            {r, 0, Floor[n/2]}
          ]];
          Return[Together[Total[
            (Last[#] * vgReduceJ1[s, m1, m2, a1 - First[First[#]], 0] &) /@ CoefficientRules[poly, {d1Sym}]
          ]]]
        ]
      ];
      If[a1 < 0, Return[vgReduceJ1[s, m2, m1, a2, a1]]];
      If[a1 == 1 && a2 == 1,
        If[TrueQ[sV == 0] && TrueQ[m1s == 0] && TrueQ[m2s == 0], Return[0]];
        If[TrueQ[sV == 0] && TrueQ[Simplify[m1s - m2s] === 0], Return[Together[((vgD - 2)/(2*m1s)) * Global`vgA0Sym[m1]]]];
        If[TrueQ[sV == 0] && TrueQ[m2s == 0], Return[Together[Global`vgA0Sym[m1] / m1s]]];
        If[TrueQ[sV == 0] && TrueQ[m1s == 0], Return[Together[Global`vgA0Sym[m2] / m2s]]];
        If[TrueQ[sV == 0], Return[Together[(Global`vgA0Sym[m1] - Global`vgA0Sym[m2]) / (m1s - m2s)]]];
        Return[Global`vgB0Sym[sV, m1, m2]]
      ];
      If[a1 < a2, Return[vgReduceJ1[s, m2, m1, a2, a1]]];
      (* Now a1 >= 2, a2 >= 1 *)
      If[TrueQ[m1s == 0] && TrueQ[m2s == 0],
        If[TrueQ[sV == 0], Return[0]];
        Return[Together[
          (sV^(2 - a1 - a2)) *
          (Gamma[a1 + a2 - vgD/2] * Gamma[vgD/2 - a1] * Gamma[vgD/2 - a2] / Gamma[vgD - a1 - a2]) /
          (Gamma[2 - vgD/2] * Gamma[vgD/2 - 1]^2 / Gamma[vgD - 2]) / (Gamma[a1] * Gamma[a2]) *
          Global`vgB0Sym[sV, 0, 0]
        ]]
      ];
      If[TrueQ[sV == 0],
        If[TrueQ[Simplify[m1s - m2s] === 0], Return[vgReduceJ1[0, m1, 0, a1 + a2, 0]]];
        Return[Together[(vgReduceJ1[0, m1, m2, a1, a2 - 1] - vgReduceJ1[0, m1, m2, a1 - 1, a2]) / (m1s - m2s)]]
      ];
      (* Special degenerate on-shell/threshold cases: (m1 == 0, s == m2^2) and (m2 == 0, s == m1^2) *)
      If[TrueQ[m1s == 0] && TrueQ[Simplify[sV - m2s] === 0],
        Return[Together[(a2 * vgReduceJ1[s, m1, m2, a1 - 1, a2 + 1]) / (vgD - 2*a1 - a2)]]
      ];
      If[TrueQ[m2s == 0] && TrueQ[Simplify[sV - m1s] === 0],
        Return[Together[((vgD - 2*(a1 - 1) - a2) * vgReduceJ1[s, m1, m2, a1 - 1, a2] -
          a2 * vgReduceJ1[s, m1, m2, a1 - 2, a2 + 1]) / (2*(a1 - 1)*m1s)]]
      ];
      Module[{nu1 = a1 - 1, nu2 = a2},
        eq1 = (vgD - 2*nu1 - nu2)*vgReduceJ1[s, m1, m2, nu1, nu2] - 2*nu1*m1s*j1p -
              nu2*(m1s + m2s - sV)*j2p - nu2*vgReduceJ1[s, m1, m2, nu1 - 1, nu2 + 1] == 0;
        eq2 = (vgD - nu1 - 2*nu2)*vgReduceJ1[s, m1, m2, nu1, nu2] - 2*nu2*m2s*j2p -
              nu1*(m1s + m2s - sV)*j1p - nu1*vgReduceJ1[s, m1, m2, nu1 + 1, nu2 - 1] == 0;
        sol = Quiet[Solve[{eq1, eq2}, {j1p, j2p}]];
        If[ListQ[sol] && Length[sol] == 1,
          Together[j1p /. First[sol]],
          vgFail["1-loop IBP J1 solve failed for " <> ToString[{sV, m1, m2, a1, a2}, InputForm]]
        ]
      ]
    ];

    (* Self-contained 105-digit 1-loop tadpole A0(m^2) and spacelike- & CMS-Sheet-II-safe bubble B0(s; m0^2, m1^2) *)
    vgRawTadpoleSeries[mSq_, epsSym_, wpE_Integer:105, maxOrd_Integer:2] :=
      If[TrueQ[mSq == 0], 0,
        N[Normal[Series[-I * Pi^(2 - epsSym) * Gamma[epsSym - 1] * (N[mSq, wpE])^(1 - epsSym), {epsSym, 0, maxOrd}]], wpE]];

    vgRawBubbleSeries[sIn_, m0In_, m1In_, epsSym_, wpE_Integer:105] := Module[
      {s, m0 = m0In, m1 = m1In, cEG, w, f21Series, beta, xm, xp, lxm, lxp, j1m, j1p, j2m, j2p,
       w1, li2w1, eta0, gCross, iCross, l0, m1Mom, m2Mom, delta, disc, r1, r2, crossLog2},
      crossLog2[aIn_, bIn_] := Module[{a = aIn, b = bIn, j1b, e0, gV},
        If[Re[a] < 0 && Re[b] > 1, Null,
          If[Re[b] < 0 && Re[a] > 1, {a, b} = {b, a},
            If[Abs[a - 1/2] > Abs[b - 1/2], {a, b} = {b, a}]]];
        If[a == b, Return[(1 - a)*Log[1 - 1/a]^2 - 2*(1 - a)*Log[1 - 1/a] + 2]];
        j1b = (1 - b)*Log[1 - 1/b] - 1;
        e0 = -Log[1 - a/(a - b)];
        gV = -e0*Log[1 - 1/a] + PolyLog[2, (a - 1)/(a - b)] - PolyLog[2, a/(a - b)];
        j1b*Log[1 - 1/a] + 2 - (1 - b)*Log[1 - 1/b] + a*Log[1 - 1/a] + (a - b)*gV
      ];
      If[TrueQ[m0 == 0] && !TrueQ[m1 == 0], {m0, m1} = {m1, m0}];
      s = If[TrueQ[sIn == 0], 0, N[sIn, wpE]];
      If[TrueQ[sIn == 0],
        If[TrueQ[m0 == 0] && TrueQ[m1 == 0], Return[0]];
        If[TrueQ[m1 == 0], Return[N[Normal[Series[vgRawTadpoleSeries[m0, epsSym, wpE, 2] / N[m0, wpE], {epsSym, 0, 1}]], wpE]]];
        If[TrueQ[m0 == m1], Return[N[Normal[Series[I*Pi^(2 - epsSym)*Gamma[epsSym]*(N[m0, wpE])^(-epsSym), {epsSym, 0, 1}]], wpE]]];
        Return[N[Normal[Series[(vgRawTadpoleSeries[m0, epsSym, wpE, 2] - vgRawTadpoleSeries[m1, epsSym, wpE, 2]) / N[m0 - m1, wpE], {epsSym, 0, 1}]], wpE]];
      ];
      If[TrueQ[m0 == 0] && TrueQ[m1 == 0],
        Return[N[Normal[Series[
          I*Pi^(2 - epsSym)*(Gamma[epsSym]*Gamma[1 - epsSym]^2/Gamma[2 - 2*epsSym]) *
          If[Im[s] == 0 && Re[s] < 0, (-s)^(-epsSym), s^(-epsSym)*Exp[I*Pi*epsSym]],
          {epsSym, 0, 1}]], wpE]];
      ];
      If[TrueQ[m1 == 0],
        m0 = N[m0, wpE];
        If[TrueQ[Chop[s - m0, 10^(-(wpE - 15))] == 0],
          Return[N[Normal[Series[I*Pi^(2 - epsSym)*(Gamma[epsSym]/(1 - 2*epsSym))*m0^(-epsSym), {epsSym, 0, 1}]], wpE]]];
        If[Abs[s] > Abs[m0],
          w = m0 / s;
          f21Series = N[Normal[Series[
            (Gamma[2 - epsSym]*Gamma[epsSym - 1]/(Gamma[epsSym]*Gamma[1 - epsSym]))*(-w)*Hypergeometric2F1[1, epsSym, 2 - epsSym, w] +
            (Gamma[2 - epsSym]*Gamma[1 - epsSym]/Gamma[2 - 2*epsSym])*
              If[Im[s] == 0 && Re[s] < 0, (-w)^epsSym, w^epsSym*Exp[I*Pi*epsSym]]*(1 - w)^(1 - 2*epsSym),
            {epsSym, 0, 2}]], wpE];
          Return[N[Normal[Series[I*Pi^(2 - epsSym)*(Gamma[epsSym]/(1 - epsSym))*m0^(-epsSym)*f21Series, {epsSym, 0, 1}]], wpE]],
          Return[N[Normal[Series[
            I*Pi^(2 - epsSym)*(Gamma[epsSym]/(1 - epsSym))*m0^(-epsSym)*Hypergeometric2F1[1, epsSym, 2 - epsSym, s/m0],
            {epsSym, 0, 1}]], wpE]]
        ];
      ];
      m0 = N[m0, wpE]; m1 = N[m1, wpE];
      cEG = N[EulerGamma + Log[Pi], wpE];
      (* Equal nonzero masses STRICTLY above timelike threshold Re[s] > 0 && Re[4*m0/s] < 1 (spacelike s < 0 falls to Case 5!) *)
      If[TrueQ[Chop[m0 - m1, 10^(-(wpE - 15))] == 0] && Re[s] > 0 && Re[4*m0/s] < 1,
        beta = Sqrt[1 - 4*m0/s];
        xm = (1 - beta)/2; xp = (1 + beta)/2;
        lxm = Log[1/xm - 1] - I*Pi; lxp = Log[1/xp - 1] + I*Pi;
        j1m = (1 - xm)*lxm - 1; j1p = (1 - xp)*lxp - 1;
        j2m = (1 - xm)*lxm^2 - 2*(1 - xm)*lxm + 2; j2p = (1 - xp)*lxp^2 - 2*(1 - xp)*lxp + 2;
        w1 = xp/beta;
        li2w1 = -PolyLog[2, 1/w1] - Pi^2/6 - (1/2)*(Log[w1] + I*Pi)^2;
        eta0 = -Log[w1];
        gCross = -eta0*lxm + li2w1 - PolyLog[2, -xm/beta];
        iCross = j1p*lxm + 2 - (1 - xp)*lxp + xm*lxm + (-beta)*gCross;
        l0 = Log[m0]; m1Mom = l0 + j1m + j1p;
        m2Mom = l0^2 + 2*l0*(j1m + j1p) + j2m + j2p + 2*iCross;
        Return[Expand[N[I*Pi^2, wpE]/epsSym - N[I*Pi^2, wpE]*(cEG + m1Mom) +
          (N[I*Pi^2, wpE]/2)*epsSym*(N[Pi^2/6, wpE] + cEG^2 + 2*cEG*m1Mom + m2Mom)]];
      ];
      (* Real unequal/equal nonzero masses above timelike normal threshold s > (Sqrt[m0] + Sqrt[m1])^2 *)
      If[Im[s] == 0 && Im[m0] == 0 && Im[m1] == 0 && Re[m0] > 0 && Re[m1] > 0 &&
         Re[s] > (Sqrt[Re[m0]] + Sqrt[Re[m1]])^2,
        delta = s + m0 - m1; disc = Sqrt[delta^2 - 4*s*m0];
        xm = (delta - disc)/(2*s); xp = (delta + disc)/(2*s); beta = xp - xm;
        lxm = Log[1/xm - 1] - I*Pi; lxp = Log[1/xp - 1] + I*Pi;
        j1m = (1 - xm)*lxm - 1; j1p = (1 - xp)*lxp - 1;
        j2m = (1 - xm)*lxm^2 - 2*(1 - xm)*lxm + 2; j2p = (1 - xp)*lxp^2 - 2*(1 - xp)*lxp + 2;
        w1 = (1 - xm)/beta;
        li2w1 = -PolyLog[2, 1/w1] - Pi^2/6 - (1/2)*(Log[w1] + I*Pi)^2;
        eta0 = -Log[xp/beta];
        gCross = -eta0*lxm + li2w1 - PolyLog[2, -xm/beta];
        iCross = j1p*lxm + 2 - (1 - xp)*lxp + xm*lxm + (-beta)*gCross;
        l0 = Log[m0]; m1Mom = l0 + j1m + j1p;
        m2Mom = l0^2 + 2*l0*(j1m + j1p) + j2m + j2p + 2*iCross;
        Return[Expand[N[I*Pi^2, wpE]/epsSym - N[I*Pi^2, wpE]*(cEG + m1Mom) +
          (N[I*Pi^2, wpE]/2)*epsSym*(N[Pi^2/6, wpE] + cEG^2 + 2*cEG*m1Mom + m2Mom)]];
      ];
      (* Case 5: general non-crossing roots (spacelike s < 0, below-threshold pairs, and real-s CMS-mass pairs) *)
      delta = s + m0 - m1; disc = Sqrt[delta^2 - 4*s*m0];
      r1 = (delta - disc)/(2*s); r2 = (delta + disc)/(2*s);
      l0 = Log[m0];
      j1m = (1 - r1)*Log[1 - 1/r1] - 1; j1p = (1 - r2)*Log[1 - 1/r2] - 1;
      j2m = (1 - r1)*Log[1 - 1/r1]^2 - 2*(1 - r1)*Log[1 - 1/r1] + 2;
      j2p = (1 - r2)*Log[1 - 1/r2]^2 - 2*(1 - r2)*Log[1 - 1/r2] + 2;
      m1Mom = l0 + j1m + j1p;
      m2Mom = l0^2 + 2*l0*(j1m + j1p) + j2m + j2p + 2*crossLog2[r1, r2];
      Expand[N[I*Pi^2, wpE]/epsSym - N[I*Pi^2, wpE]*(cEG + m1Mom) +
        (N[I*Pi^2, wpE]/2)*epsSym*(N[Pi^2/6, wpE] + cEG^2 + 2*cEG*m1Mom + m2Mom)]
    ];

    vgEval1LAnalytic[symExpr_, extraKinNumRules_List:{}, epsOrd_Integer:1] := Module[
      {sub, aT, bT, allSyms, wpE = wp + 100, acc = 0, masterMap, rules, cSer, vSer, degTot},
      If[TrueQ[symExpr === 0], Return[0]];
      sub = ((symExpr /. {Global`vgDim -> 4 - 2*Global`eps, Global`\[Mu] -> vgMuVal}) /. extraKinNumRules) /. Normal[vgMassRulesNum];
      aT = DeleteDuplicates[Cases[sub, Global`vgA0Sym[_], Infinity]];
      bT = DeleteDuplicates[Cases[sub, Global`vgB0Sym[_, _, _], Infinity]];
      allSyms = Join[aT, bT];
      If[Length[allSyms] == 0,
        Return[Expand[N[Normal[Series[sub, {Global`eps, 0, epsOrd}]], wp]]]
      ];
      (* Precompute each unique A0/B0 master ONCE, then sum linear (1L fast path!) or arbitrary-degree (2L factorized A0^2, A0*B0, B0^2) monomials! *)
      masterMap = Join[
        Association @ Table[a -> vgRawTadpoleSeries[(a[[1]])^2, Global`eps, wpE, epsOrd + 2], {a, aT}],
        Association @ Table[b -> vgRawBubbleSeries[b[[1]], (b[[2]])^2, (b[[3]])^2, Global`eps, wpE], {b, bT}]
      ];
      If[vgMode === "gate4_1loop",
        acc = Expand[N[Normal[Series[sub /. Thread[allSyms -> 0], {Global`eps, 0, epsOrd}]], wpE]];
        Do[
          Module[{cSym = Coefficient[sub, sVar]},
            If[!TrueQ[cSym === 0],
              cSer = Expand[N[Normal[Series[cSym, {Global`eps, 0, epsOrd + 1}]], wpE]];
              acc = Expand[acc + N[Normal[Series[cSer * masterMap[sVar], {Global`eps, 0, epsOrd}]], wpE]];
            ]
          ],
          {sVar, allSyms}
        ];
        Return[Expand[acc]]
      ];
      rules = CoefficientRules[Expand[sub], allSyms];
      Do[
        Module[{exps = First[r], coeff = Last[r], prod = 1},
          If[TrueQ[coeff === 0], Continue[]];
          degTot = Total[exps];
          cSer = Expand[N[Normal[Series[coeff, {Global`eps, 0, epsOrd + Max[1, degTot]}]], wpE]];
          If[TrueQ[cSer === 0], Continue[]];
          Do[
            If[exps[[ii]] > 0,
              vSer = masterMap[allSyms[[ii]]];
              prod = Expand[N[Normal[Series[prod * vSer^exps[[ii]], {Global`eps, 0, epsOrd + 2}]], wpE]];
            ],
            {ii, Length[allSyms]}
          ];
          acc = Expand[acc + N[Normal[Series[cSer * prod, {Global`eps, 0, epsOrd}]], wp]];
        ],
        {r, rules}
      ];
      Expand[acc]
    ];

    (* Cached AMFlow2 scalar family evaluator (L = 1 or L = 2, Theorem 1 exact measure conversion,
       proper Prescription per loop momentum, separated symbolic Replacement & exact Numeric map, D0 -> 4) *)
    vgEvalFamilyAMF[loopOrder_Integer, loopSyms_List, legSyms_List, propsList_List,
                    repRules_List, numRules_List, targetsList_List, tag_String,
                    epsOrdOverride_Integer:0, epsKeepOverride_Integer:-1] := Module[
      {uniqVals, valToShort, shortMap, propsShort, repShort, numShort,
       famKey, defaultCacheFile, famCacheFile, cached, missingTargets,
       workF, famSym, jHead, sol, measure, epsOrdAMF, epsKeep, newRules, merged},
      If[Length[targetsList] == 0, Return[<||>]];
      (* Canonicalize ALL non-zero Numeric invariants to short 2-char Kira/Fermat-safe symbols (v1, v2, ...),
         merging equal exact values under one shared symbol so Fermat never overflows on long names! *)
      uniqVals = DeleteDuplicates[Select[Simplify /@ (Last /@ numRules), !TrueQ[# == 0] &]];
      uniqVals = SortBy[uniqVals, ToString[#, InputForm] &];
      valToShort = Association @ Table[uniqVals[[i]] -> Symbol["Global`v" <> ToString[i]], {i, Length[uniqVals]}];
      shortMap = Table[
        Module[{v = Simplify[Last[r]]},
          First[r] -> If[TrueQ[v == 0], 0, valToShort[v]]
        ],
        {r, numRules}
      ];
      propsShort = Expand /@ (propsList /. shortMap);
      repShort = (First[#] -> Simplify[Last[#] /. shortMap]) & /@ repRules;
      numShort = Table[valToShort[uniqVals[[i]]] -> uniqVals[[i]], {i, Length[uniqVals]}];

      epsOrdAMF = If[epsOrdOverride > 0, epsOrdOverride, If[loopOrder == 1, 3, 5]];
      epsKeep = If[epsKeepOverride >= 0, epsKeepOverride, 1];
      famKey = Hash[{loopOrder, legSyms, propsShort, Sort[repShort], Sort[numShort], amfGoal}, "SHA256", "HexString"];
      defaultCacheFile = FileNameJoin[{cacheDir, "vg_amf_L" <> ToString[loopOrder] <> "_" <> StringTake[famKey, 24] <> ".m"}];
      famCacheFile = If[epsOrdOverride == 0 && epsKeepOverride < 0,
        defaultCacheFile,
        FileNameJoin[{cacheDir, "vg_amf_L" <> ToString[loopOrder] <> "_o" <> ToString[epsOrdAMF] <> "_k" <> ToString[epsKeep] <> "_" <> StringTake[famKey, 24] <> ".m"}]
      ];
      cached = <||>;
      If[FileExistsQ[defaultCacheFile],
        Module[{tmp = Quiet[Check[Get[defaultCacheFile], $Failed]]},
          If[AssociationQ[tmp], cached = tmp]
        ]
      ];
      If[famCacheFile =!= defaultCacheFile && FileExistsQ[famCacheFile],
        Module[{tmp = Quiet[Check[Get[famCacheFile], $Failed]]},
          If[AssociationQ[tmp], cached = Join[tmp, cached]]
        ]
      ];
      missingTargets = Select[DeleteDuplicates[targetsList], !KeyExistsQ[cached, #] &];
      If[Length[missingTargets] == 0,
        Return[Association @ Table[t -> cached[t], {t, targetsList}]]
      ];
      vgEnsureAMFlow[];
      AMFlow`SetAMFOptions[
        "D0" -> 4,
        "AMFMode" -> If[loopOrder == 1, {"All"}, {"Prescription", "Mass", "Propagator"}]
      ];
      workF = FileNameJoin[{workDir, "amf_runs", tag <> "_" <> StringTake[famKey, 12] <> "_" <> StringTake[Hash[missingTargets, "SHA256", "HexString"], 6]}];
      CreateDirectory[workF, CreateIntermediateDirectories -> True];
      jHead = If[NameQ["AMFlow`Private`$JHead"], AMFlow`Private`$JHead, Symbol["Global`j"]];
      famSym = Symbol["Global`f" <> StringTake[famKey, 6]];
      AMFlow`AMFlowInfo["Family"] = famSym;
      AMFlow`AMFlowInfo["Loop"] = loopSyms;
      AMFlow`AMFlowInfo["Leg"] = legSyms;
      AMFlow`AMFlowInfo["Conservation"] = {};
      AMFlow`AMFlowInfo["Replacement"] = repShort;
      AMFlow`AMFlowInfo["Propagator"] = propsShort;
      AMFlow`AMFlowInfo["Numeric"] = numShort;
      AMFlow`AMFlowInfo["NThread"] = 1;
      AMFlow`AMFlowInfo["Prescription"] = Table[1, {Length[loopSyms]}];
      SetDirectory[workF];
      (* Isolate AMFlow's CacheDirectory strictly inside job-local workF via Block (never pollutes fixtures/model_codegen!) *)
      sol = Block[{AMFlow`CacheDirectory, $Context = "Global`", $ContextPath = DeleteCases[$ContextPath, "LiteRed`"]},
        AMFlow`CacheDirectory[k_] := FileNameJoin[{workF, ToString[famSym] <> "_" <> ToString[k]}];
        AMFlow`SolveIntegrals[
          (jHead[famSym, Sequence @@ #] &) /@ missingTargets,
          amfGoal,
          epsOrdAMF
        ]
      ];
      SetDirectory[workDir];
      If[!ListQ[sol], vgFail["AMFlow SolveIntegrals failed for " <> tag <> " targets=" <> ToString[missingTargets, InputForm]]];
      measure = N[Normal[Series[(I * Pi^((4 - 2*Global`eps)/2))^loopOrder, {Global`eps, 0, epsOrdAMF + 2}]], wp + 15];
      newRules = Association @ Table[
        Module[{idxT = missingTargets[[k]], rawV, convV},
          rawV = (jHead[famSym, Sequence @@ idxT] /. sol) /. {
            (s_Symbol /; Context[Unevaluated[s]] =!= "System`" && MemberQ[{"eps", "\[Epsilon]"}, SymbolName[Unevaluated[s]]]) :> Global`eps
          };
          convV = Expand[N[Normal[Series[measure * rawV, {Global`eps, 0, epsKeep}]], wp]];
          idxT -> convV
        ],
        {k, Length[missingTargets]}
      ];
      merged = Join[cached, newRules];
      If[FileExistsQ[famCacheFile],
        Module[{latest = Quiet[Check[Get[famCacheFile], $Failed]]},
          If[AssociationQ[latest], merged = Join[latest, newRules]]
        ]
      ];
      Put[merged, famCacheFile];
      Association @ Table[t -> merged[t], {t, targetsList}]
    ];

    (* Helper: map ANY exact scalar invariant (mass^2 or kinematic s, t, k^2) to a shared canonical AMFlow symbol + exact value *)
    vgValToAMFSym[exVal_] := Module[{v = Simplify[exVal /. Normal[vgMassRulesExact]], key, sym},
      If[TrueQ[v == 0], Return[{0, {}}]];
      key = StringTake[Hash[v, "SHA256", "HexString"], 10];
      sym = Symbol["Global`vgAMv" <> key];
      {sym, {sym -> v}}
    ];

    (* Helper: map a mass expression (symbol or Sqrt[xi]*symbol or 0) to a symbolic AMFlow mass-squared var + exact value *)
    vgMassToAMFSpec[mExpr_] := vgValToAMFSym[mExpr^2];

    (* Exact O(dimPerp) symmetric tensor average for a polynomial in perpendicular loop dot products {qPerp.u_i}
       given Gram matrix dotPerp[[i, j]] = u_i . u_j and scalar variable qPerpSq = q_perp^2! *)
    vgAveragePerpPoly[poly_, perpVars_List, dotPerp_List, qPerpSqExpr_, dimPerp_] := Module[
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
                avg = ((dotPerp[[i1, i2]] * dotPerp[[i3, i4]] +
                        dotPerp[[i1, i3]] * dotPerp[[i2, i4]] +
                        dotPerp[[i1, i4]] * dotPerp[[i2, i3]]) / (dimPerp * (dimPerp + 2))) * qPerpSqExpr^2
              ],
            deg == 6,
              idxs = Flatten[Table[Table[k, {exps[[k]]}], {k, nV}]];
              Module[{pairings},
                pairings = {
                  {{1,2},{3,4},{5,6}}, {{1,2},{3,5},{4,6}}, {{1,2},{3,6},{4,5}},
                  {{1,3},{2,4},{5,6}}, {{1,3},{2,5},{4,6}}, {{1,3},{2,6},{4,5}},
                  {{1,4},{2,3},{5,6}}, {{1,4},{2,5},{3,6}}, {{1,4},{2,6},{3,5}},
                  {{1,5},{2,3},{4,6}}, {{1,5},{2,4},{3,6}}, {{1,5},{2,6},{3,4}},
                  {{1,6},{2,3},{4,5}}, {{1,6},{2,4},{3,5}}, {{1,6},{2,5},{3,4}}
                };
                avg = (Total[Table[
                  dotPerp[[idxs[[p[[1,1]]]], idxs[[p[[1,2]]]]]] *
                  dotPerp[[idxs[[p[[2,1]]]], idxs[[p[[2,2]]]]]] *
                  dotPerp[[idxs[[p[[3,1]]]], idxs[[p[[3,2]]]]]],
                  {p, pairings}
                ]] / (dimPerp * (dimPerp + 2) * (dimPerp + 4))) * qPerpSqExpr^3
              ],
            True, vgFail["Unexpected perpendicular tensor rank > 6 in 1-loop reduction: deg=" <> ToString[deg]]
          ];
          total += coeff * avg;
        ],
        {r, rules}
      ];
      Expand[total]
    ];

    (* Exact 1-loop lightlike 2-point tensor reducer for k1^2 == 0:
       int d^d vgQ1Var P(vgQ1Var^2, vgQ1Var.p_i) / ((vgQ1Var^2 - m1^2)^a1 ((vgQ1Var + k1)^2 - m2^2)^a2)
       via exact Feynman shift vgQ1Var = l - x k1 and exact d-dim Beta/u-integral -> vgA0Sym! *)
    vgReduce1LLightlike2Pt[numPoly_, k1_, m1_, m2_, a1_Integer, a2_Integer,
                           pSyms_List, qP_List, q1sqSym_, extDotMatNum_List, extVecDotNum_] := Module[
      {vgD = Global`vgDim, wpN = wp + 110, m1sEx, m2sEx, m1sN, m2sN,
       lP = {Global`vgLP1, Global`vgLP2, Global`vgLP3},
       lsq = Global`vgLsq, x = Global`vgFx, k1C, subShift, avgP, rules, tot = 0, uVar = Global`vgFu},
      m1sEx = Simplify[m1^2 /. Normal[vgMassRulesExact]];
      m2sEx = Simplify[m2^2 /. Normal[vgMassRulesExact]];
      If[TrueQ[numPoly === 0] || (TrueQ[m1sEx == 0] && TrueQ[m2sEx == 0]), Return[0]];
      m1sN = N[m1sEx, wpN]; m2sN = N[m2sEx, wpN];
      k1C = Table[Coefficient[Expand[k1], pSyms[[i]]], {i, 3}];
      subShift = Expand[numPoly /. Join[
        {q1sqSym -> lsq - 2 * x * Total[Table[k1C[[i]] * lP[[i]], {i, 3}]]},
        Table[qP[[i]] -> lP[[i]] - x * extVecDotNum[k1, pSyms[[i]]], {i, 3}]
      ]];
      avgP = vgAveragePerpPoly[subShift, lP, extDotMatNum, lsq, vgD];
      rules = CoefficientRules[Expand[avgP], {lsq, x}];
      Do[
        Module[{r = rr[[1, 1]], s = rr[[1, 2]], coeff = Last[rr], cPref, alpha, val = 0},
          cPref = Together[
            ((-1)^(r - a1 - a2 + 1) / (Gamma[a1] * Gamma[a2])) *
            FunctionExpand[(Gamma[vgD/2 + r] / Gamma[vgD/2]) * (Gamma[a1 + a2 - r - vgD/2] / Gamma[1 - vgD/2])]
          ];
          alpha = vgD/2 + r - a1 - a2;
          If[TrueQ[Simplify[m1sEx - m2sEx] === 0],
            val = cPref * (Gamma[a1] * Gamma[a2 + s] / Gamma[a1 + a2 + s]) * (m1sN^(r + 1 - a1 - a2)) * Global`vgA0Sym[m1],
            Module[{polyU, uRules, dmN = m2sN - m1sN, uInt = 0},
              polyU = Expand[(m2sN - uVar)^(a1 - 1) * (uVar - m1sN)^(a2 + s - 1)];
              uRules = CoefficientRules[polyU, {uVar}];
              Do[
                Module[{k = ur[[1, 1]], ck = Last[ur], t2, t1},
                  t2 = If[TrueQ[m2sEx == 0], 0, (m2sN^(r + 2 - a1 - a2 + k)) * Global`vgA0Sym[m2]];
                  t1 = If[TrueQ[m1sEx == 0], 0, (m1sN^(r + 2 - a1 - a2 + k)) * Global`vgA0Sym[m1]];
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

    (* General exact 1-loop N-point (N = 1, 2, 3, 4) scalar reducer for 2->2 kinematics {p1, p2, p3}
       with p1^2 = 0, p2^2 = 0, p3^2 = m3^2, (p1+p2)^2 = s, (p1-p3)^2 = t, (p1+p2-p3)^2 = m4^2.
       Keeps propagator topology, partial-fractioning, IBP vgReduceJ1 & AMFlow targets 100% EXACT,
       while evaluating numerator scalar coefficients at wp + 30 (125+) digits for fast zero-blowup algebra! *)
    vgBuild1L2to2Reducer[sSym_, tSym_, m3Sym_, m4Sym_, sEx_, tEx_, m3Ex_, m4Ex_] := Module[
      {p1 = Global`vgP1, p2 = Global`vgP2, p3 = Global`vgP3, vgQ1Var = Global`vgQ1,
       q1sq = Global`vgQ1sq, q1p1 = Global`vgQ1p1, q1p2 = Global`vgQ1p2, q1p3 = Global`vgQ1p3,
       wpN = wp + 110, extDotMatEx, extDotMatNum, extVecDotEx, extMomSqEx, extVecDotNum, extMomSqNum,
       numSubRules, reduceOne},
      extDotMatEx = {
        {0, sEx/2, (m3Ex^2 - tEx)/2},
        {sEx/2, 0, (sEx + tEx - m4Ex^2)/2},
        {(m3Ex^2 - tEx)/2, (sEx + tEx - m4Ex^2)/2, m3Ex^2}
      };
      extDotMatNum = N[extDotMatEx, wpN];
      extVecDotEx[v1_, v2_] := Module[{c1, c2},
        c1 = {Coefficient[Expand[v1], p1], Coefficient[Expand[v1], p2], Coefficient[Expand[v1], p3]};
        c2 = {Coefficient[Expand[v2], p1], Coefficient[Expand[v2], p2], Coefficient[Expand[v2], p3]};
        Simplify[c1 . extDotMatEx . c2]
      ];
      extMomSqEx[v_] := extVecDotEx[v, v];
      extVecDotNum[v1_, v2_] := Module[{c1, c2},
        c1 = {Coefficient[Expand[v1], p1], Coefficient[Expand[v1], p2], Coefficient[Expand[v1], p3]};
        c2 = {Coefficient[Expand[v2], p1], Coefficient[Expand[v2], p2], Coefficient[Expand[v2], p3]};
        Expand[c1 . extDotMatNum . c2]
      ];
      extMomSqNum[v_] := extVecDotNum[v, v];
      numSubRules = Join[{sSym -> N[sEx, wpN], tSym -> N[tEx, wpN]}, Normal[vgMassRulesNum]];

      (* Returns <|"analytic" -> expr_in_A0_B0, "amf_terms" -> list_of_{coeff, canonKey, canonProps, targetIdx}|> *)
      reduceOne[numPolyIn_, propListRaw_List] := Module[
        {treeFactor = 1, loopProps = {}, pfTerms, analyticSum = 0, amfTerms = {}, numPolyN},
        If[TrueQ[numPolyIn === 0], Return[<|"analytic" -> 0, "amf_terms" -> {}|>]];
        numPolyN = Expand[numPolyIn /. numSubRules];
        If[TrueQ[numPolyN === 0], Return[<|"analytic" -> 0, "amf_terms" -> {}|>]];
        Do[
          Module[{mMom = Expand[pr[[1]]], mMass = pr[[2]], mSqEx},
            If[FreeQ[mMom, vgQ1Var],
              mSqEx = Simplify[mMass^2 /. Normal[vgMassRulesExact]];
              treeFactor *= 1 / N[extMomSqEx[mMom] - mSqEx, wpN],
              AppendTo[loopProps, {mMom, mMass}]
            ]
          ],
          {pr, propListRaw}
        ];
        If[Length[loopProps] == 0,
          Return[<|"analytic" -> Expand[numPolyN * treeFactor], "amf_terms" -> {}|>]
        ];
        pfTerms = vgPartialFractionProps[loopProps];
        Do[
          Module[{pfCN = N[term[[1]] /. Normal[vgMassRulesExact], wpN] * treeFactor, plist = term[[2]], grouped = <||>, uniqProps,
                  shift1, qShiftRule, numShifted, rVecs, mVecs, mSqNum, powVecs, nP,
                  perpV = {Global`vgU1, Global`vgU2, Global`vgU3}, pSyms = {p1, p2, p3}, qP = {q1p1, q1p2, q1p3}},
            (* Canonicalize sign of vgQ1Var in each propagator and group identical (mom, mass) *)
            Do[
              Module[{pm = Expand[pr[[1]]], mm = pr[[2]], cq, cNorm, kKey},
                cq = Coefficient[pm, vgQ1Var];
                If[cq === 0, Continue[]];
                cNorm = Expand[pm / cq];
                kKey = {cNorm, Simplify[mm^2 /. Normal[vgMassRulesExact]]};
                If[KeyExistsQ[grouped, kKey],
                  grouped[kKey] = {cNorm, mm, grouped[kKey][[3]] + 1},
                  grouped[kKey] = {cNorm, mm, 1}
                ];
              ],
              {pr, plist}
            ];
            uniqProps = Values[grouped];
            (* Shift vgQ1Var so first propagator has momentum exactly vgQ1Var *)
            shift1 = Expand[uniqProps[[1, 1]] - vgQ1Var];
            qShiftRule = If[TrueQ[shift1 === 0], {},
              {
                q1sq -> q1sq - 2 * Total[Table[Coefficient[shift1, pSyms[[i]]] * qP[[i]], {i, 3}]] + extMomSqNum[shift1],
                q1p1 -> q1p1 - extVecDotNum[shift1, p1],
                q1p2 -> q1p2 - extVecDotNum[shift1, p2],
                q1p3 -> q1p3 - extVecDotNum[shift1, p3]
              }
            ];
            numShifted = Expand[numPolyN /. qShiftRule];
            rVecs = Table[Expand[uniqProps[[k, 1]] - vgQ1Var - shift1], {k, Length[uniqProps]}];
            mVecs = uniqProps[[All, 2]];
            mSqNum = Table[N[Simplify[mVecs[[k]]^2 /. Normal[vgMassRulesExact]], wpN], {k, Length[mVecs]}];
            powVecs = uniqProps[[All, 3]];
            nP = Length[uniqProps];

            Which[
              nP == 1,
                Module[{avgP, d1, subP, dRules, val = 0},
                  avgP = vgAveragePerpPoly[numShifted, qP, extDotMatNum, q1sq, Global`vgDim];
                  subP = Expand[avgP /. q1sq -> d1 + mSqNum[[1]]];
                  dRules = CoefficientRules[subP, {d1}];
                  Do[val += Last[dr] * vgReduceJ1[0, mVecs[[1]], 0, powVecs[[1]] - First[First[dr]], 0], {dr, dRules}];
                  analyticSum += Expand[pfCN * val];
                ],
              nP == 2 && TrueQ[extMomSqEx[rVecs[[2]]] === 0],
                analyticSum += Expand[pfCN * vgReduce1LLightlike2Pt[
                  numShifted, rVecs[[2]], mVecs[[1]], mVecs[[2]], powVecs[[1]], powVecs[[2]],
                  pSyms, qP, q1sq, extDotMatNum, extVecDotNum
                ]],
              nP == 2,
                Module[{k1 = rVecs[[2]], k1SqEx, k1SqN, qK1 = Global`vgQK1, cProj, vPerps, dotPerp,
                        subQ, avgP, d1, d2, subD, dRules, val = 0},
                  k1SqEx = extMomSqEx[k1];
                  k1SqN = N[k1SqEx, wpN];
                  cProj = Table[extVecDotNum[pSyms[[i]], k1] / k1SqN, {i, 3}];
                  vPerps = Table[Expand[pSyms[[i]] - cProj[[i]] * k1], {i, 3}];
                  dotPerp = Table[extVecDotNum[vPerps[[i]], vPerps[[j]]], {i, 3}, {j, 3}];
                  subQ = Expand[numShifted /. Table[qP[[i]] -> cProj[[i]] * qK1 + perpV[[i]], {i, 3}]];
                  avgP = vgAveragePerpPoly[subQ, perpV, dotPerp, q1sq - qK1^2 / k1SqN, Global`vgDim - 1];
                  subD = Expand[avgP /. {
                    q1sq -> d1 + mSqNum[[1]],
                    qK1 -> (d2 - d1 + mSqNum[[2]] - mSqNum[[1]] - k1SqN) / 2
                  }];
                  dRules = CoefficientRules[subD, {d1, d2}];
                  Do[
                    val += Last[dr] * vgReduceJ1[k1SqEx, mVecs[[1]], mVecs[[2]],
                      powVecs[[1]] - dr[[1, 1]], powVecs[[2]] - dr[[1, 2]]],
                    {dr, dRules}
                  ];
                  analyticSum += Expand[pfCN * val];
                ],
              nP == 3,
                Module[{k1 = rVecs[[2]], k2 = rVecs[[3]], gMat, gInv, qK1 = Global`vgQK1, qK2 = Global`vgQK2,
                        cProj, vPerps, dotPerp, qPerpSq, subQ, avgP, d1, d2, d3, subD, dRules,
                        m2V, sMat, bestStr = None, bestSig, bestAutoPerms = {}, canonKey},
                  gMat = {{extMomSqNum[k1], extVecDotNum[k1, k2]}, {extVecDotNum[k1, k2], extMomSqNum[k2]}};
                  gInv = Inverse[gMat];
                  cProj = Table[gInv . {extVecDotNum[pSyms[[i]], k1], extVecDotNum[pSyms[[i]], k2]}, {i, 3}];
                  vPerps = Table[Expand[pSyms[[i]] - cProj[[i, 1]] * k1 - cProj[[i, 2]] * k2], {i, 3}];
                  dotPerp = Table[extVecDotNum[vPerps[[i]], vPerps[[j]]], {i, 3}, {j, 3}];
                  qPerpSq = Expand[q1sq - ({qK1, qK2} . gInv . {qK1, qK2})];
                  subQ = Expand[numShifted /. Table[qP[[i]] -> cProj[[i, 1]] * qK1 + cProj[[i, 2]] * qK2 + perpV[[i]], {i, 3}]];
                  avgP = vgAveragePerpPoly[subQ, perpV, dotPerp, qPerpSq, Global`vgDim - 2];
                  subD = Expand[avgP /. {
                    q1sq -> d1 + mSqNum[[1]],
                    qK1 -> (d2 - d1 + mSqNum[[2]] - mSqNum[[1]] - extMomSqNum[k1]) / 2,
                    qK2 -> (d3 - d1 + mSqNum[[3]] - mSqNum[[1]] - extMomSqNum[k2]) / 2
                  }];
                  (* S3 kinematic permutation canonicalization: collapses symmetric triangles into minimal canonical families! *)
                  m2V = Table[Simplify[mVecs[[i]]^2 /. Normal[vgMassRulesExact]], {i, 3}];
                  sMat = Table[extMomSqEx[Expand[rVecs[[i]] - rVecs[[j]]]], {i, 3}, {j, 3}];
                  Do[
                    Module[{sig = {m2V[[perm]], {sMat[[perm[[1]], perm[[2]]]], sMat[[perm[[1]], perm[[3]]]], sMat[[perm[[2]], perm[[3]]]]}}, st},
                      st = ToString[sig, InputForm];
                      Which[
                        bestStr === None || (OrderedQ[{st, bestStr}] && st =!= bestStr),
                          bestStr = st; bestSig = sig; bestAutoPerms = {perm},
                        st === bestStr,
                          AppendTo[bestAutoPerms, perm]
                      ];
                    ],
                    {perm, Permutations[{1, 2, 3}]}
                  ];
                  canonKey = Hash[bestSig, "SHA256", "HexString"];
                  dRules = CoefficientRules[subD, {d1, d2, d3}];
                  Do[
                    Module[{idxT = {powVecs[[1]] - dr[[1, 1]], powVecs[[2]] - dr[[1, 2]], powVecs[[3]] - dr[[1, 3]]},
                            cTerm = Expand[pfCN * Last[dr]], canonIdx},
                      If[AllTrue[idxT, # > 0 &],
                        canonIdx = First[SortBy[(idxT[[#]] &) /@ bestAutoPerms, ToString[#, InputForm] &]];
                        AppendTo[amfTerms, {cTerm, canonKey, bestSig, canonIdx}],
                        If[AnyTrue[idxT, # > 0 &],
                          Module[{numFac = 1, subProps = {}, dExprK, subRes},
                            Do[
                              If[idxT[[m]] <= 0,
                                If[idxT[[m]] < 0,
                                  dExprK = q1sq + 2 * Total[Table[Coefficient[Expand[rVecs[[m]]], pSyms[[i]]] * qP[[i]], {i, 3}]] +
                                           extMomSqNum[rVecs[[m]]] - mSqNum[[m]];
                                  numFac = Expand[numFac * dExprK^(-idxT[[m]])];
                                ],
                                subProps = Join[subProps, Table[{Expand[vgQ1Var + rVecs[[m]]], mVecs[[m]]}, {idxT[[m]]}]];
                              ],
                              {m, 3}
                            ];
                            subRes = reduceOne[Expand[cTerm * numFac], subProps];
                            analyticSum += subRes["analytic"];
                            If[Length[subRes["amf_terms"]] > 0, amfTerms = Join[amfTerms, subRes["amf_terms"]]];
                          ]
                        ]
                      ]
                    ],
                    {dr, dRules}
                  ];
                ],
              nP == 4,
                Module[{rMat, rInv, dSyms = {Global`vgD1, Global`vgD2, Global`vgD3, Global`vgD4},
                        qRVec, qPExprs, subD, dRules, m2V, sMat, bestStr = None, bestSig, bestAutoPerms = {}, canonKey},
                  rMat = Table[Coefficient[Expand[rVecs[[i + 1]]], pSyms[[j]]], {i, 3}, {j, 3}];
                  rInv = Inverse[rMat];
                  qRVec = Table[(dSyms[[i + 1]] - dSyms[[1]] + mSqNum[[i + 1]] - mSqNum[[1]] - extMomSqNum[rVecs[[i + 1]]]) / 2, {i, 3}];
                  qPExprs = Expand[rInv . qRVec];
                  subD = Expand[numShifted /. Join[{q1sq -> dSyms[[1]] + mSqNum[[1]]}, Thread[qP -> qPExprs]]];
                  (* S4 kinematic permutation canonicalization: collapses symmetric boxes into minimal canonical families! *)
                  m2V = Table[Simplify[mVecs[[i]]^2 /. Normal[vgMassRulesExact]], {i, 4}];
                  sMat = Table[extMomSqEx[Expand[rVecs[[i]] - rVecs[[j]]]], {i, 4}, {j, 4}];
                  Do[
                    Module[{sig = {m2V[[perm]], {
                              sMat[[perm[[1]], perm[[2]]]], sMat[[perm[[1]], perm[[3]]]], sMat[[perm[[1]], perm[[4]]]],
                              sMat[[perm[[2]], perm[[3]]]], sMat[[perm[[2]], perm[[4]]]], sMat[[perm[[3]], perm[[4]]]]}}, st},
                      st = ToString[sig, InputForm];
                      Which[
                        bestStr === None || (OrderedQ[{st, bestStr}] && st =!= bestStr),
                          bestStr = st; bestSig = sig; bestAutoPerms = {perm},
                        st === bestStr,
                          AppendTo[bestAutoPerms, perm]
                      ];
                    ],
                    {perm, Permutations[{1, 2, 3, 4}]}
                  ];
                  canonKey = Hash[bestSig, "SHA256", "HexString"];
                  dRules = CoefficientRules[subD, dSyms];
                  Do[
                    Module[{idxT = Table[powVecs[[k]] - dr[[1, k]], {k, 4}],
                            cTerm = Expand[pfCN * Last[dr]], canonIdx},
                      If[AllTrue[idxT, # > 0 &],
                        canonIdx = First[SortBy[(idxT[[#]] &) /@ bestAutoPerms, ToString[#, InputForm] &]];
                        AppendTo[amfTerms, {cTerm, canonKey, bestSig, canonIdx}],
                        If[AnyTrue[idxT, # > 0 &],
                          Module[{numFac = 1, subProps = {}, dExprK, subRes},
                            Do[
                              If[idxT[[m]] <= 0,
                                If[idxT[[m]] < 0,
                                  dExprK = q1sq + 2 * Total[Table[Coefficient[Expand[rVecs[[m]]], pSyms[[i]]] * qP[[i]], {i, 3}]] +
                                           extMomSqNum[rVecs[[m]]] - mSqNum[[m]];
                                  numFac = Expand[numFac * dExprK^(-idxT[[m]])];
                                ],
                                subProps = Join[subProps, Table[{Expand[vgQ1Var + rVecs[[m]]], mVecs[[m]]}, {idxT[[m]]}]];
                              ],
                              {m, 4}
                            ];
                            subRes = reduceOne[Expand[cTerm * numFac], subProps];
                            analyticSum += subRes["analytic"];
                            If[Length[subRes["amf_terms"]] > 0, amfTerms = Join[amfTerms, subRes["amf_terms"]]];
                          ]
                        ]
                      ]
                    ],
                    {dr, dRules}
                  ];
                ],
              True,
                vgFail["Unexpected propagator count in 1-loop 2->2 diagram: nP=" <> ToString[nP]]
            ];
          ],
          {term, pfTerms}
        ];
        <|"analytic" -> analyticSum, "amf_terms" -> amfTerms|>
      ];
      reduceOne
    ];

    vgLog[msg_String] := Module[{st = OpenAppend[FileNameJoin[{workDir, "progress.log"}]]},
      WriteString[st, "[", ToString[Round[AbsoluteTime[] - vgStart, 0.1]], "s] ", msg, "\n"];
      Close[st];
    ];

    (* --- Sub-mode 4.1: 1-Loop Multi-Process UV & Quantum Gauge (xi_Q = 1 <-> 2) Verification --- *)
    If[vgMode === "gate4_1loop",
      Module[
        {ctPathXi1, ctPathXi2, ctRulesXi1, ctRulesXi2, procList, procOut = <||>,
         tadpoleChecks = <||>, allUVOk = True, allGaugeOk = True, allBareNonTrivial = True, allTadOk = True,
         evalTadpole1L},
        ctPathXi1 = Lookup[vgReq, "ct_rules_xi1_path", ""];
        ctPathXi2 = Lookup[vgReq, "ct_rules_xi2_path", ""];
        ctRulesXi1 = vgLoadCTRules[ctPathXi1];
        ctRulesXi2 = vgLoadCTRules[ctPathXi2];
        procList = Lookup[vgReq, "processes", {}];
        If[Length[procList] == 0, vgFail["gate4_1loop requires non-empty processes list in request JSON."]];

        (* 4.1a: Explicit live 1-point Higgs tadpole check (T_bare + T_CT1 < 10^-70) at xi_Q = 1 and xi_Q = 2
           verifying C[S[10]] = {{0, I dT1, I dT2}} and Lorentzbgf_2Loop.gen! *)
        evalTadpole1L[xiVal_, ctRules_List] := Module[
          {gR = vgMakeGaugeRules[xiVal], t1B, t1C, fB, fC, aB, aC, bareSum = 0, ctSum,
           momR = {(x_ /; vgIsHead[x, "FourMomentum"] && Length[x] == 2 && SymbolName[x[[1]]] === "Internal") :> Global`vgQ1},
           totSeries, maxMag},
          SetOptions[FeynArts`InsertFields,
            FeynArts`Model -> loaded["model_stem"],
            FeynArts`GenericModel -> loaded["generic_stem"],
            FeynArts`InsertionLevel -> {FeynArts`Particles},
            FeynArts`Restrictions -> {Global`NoQuarkMixing}];
          t1B = FeynArts`CreateTopologies[1, 1 -> 0];
          t1C = FeynArts`CreateCTTopologies[1, 1 -> 0];
          fB = FeynArts`InsertFields[t1B, {FeynArts`S[10]} -> {}];
          fC = FeynArts`InsertFields[t1C, {FeynArts`S[10]} -> {}];
          aB = ABISS`ExtractAmplitude[FeynArts`CreateFeynAmp[fB, FeynArts`Truncated -> True, FeynArts`GaugeRules -> gR]];
          aC = ABISS`ExtractAmplitude[FeynArts`CreateFeynAmp[fC, FeynArts`Truncated -> True, FeynArts`GaugeRules -> gR]];
          ABISS`SP[Global`vgQ1, Global`vgQ1] = Global`vgQ1sq;
          ctSum = Total[vgFinishLorentz[vgEvalSumsAndColor[# /. vgFAMassToLower]] & /@ aC] /. ctRules;
          ctSum = Expand[N[Normal[Series[(ctSum /. {Global`EL -> 1, Global`GS -> 1}) /. Normal[vgMassRulesNum], {Global`eps, 0, 0}]], wp]];
          Do[
            Module[{parts = vgSplitByDenominators[item, momR, False], val = 0},
              Do[
                Module[{props = pt[[1]], num, pfT},
                  If[Length[props] == 0, Continue[]];
                  num = vgFinishLorentz[vgEvalSumsAndColor[(pt[[2]] /. vgFAMassToLower) /. momR]];
                  pfT = vgPartialFractionProps[props];
                  Do[
                    Module[{m1 = t[[2, 1, 2]], a1 = Length[t[[2]]], d1, subP, drs},
                      subP = Expand[num /. Global`vgQ1sq -> d1 + m1^2];
                      drs = CoefficientRules[subP, {d1}];
                      Do[val += t[[1]] * Last[dr] * vgReduceJ1[0, m1, 0, a1 - First[First[dr]], 0], {dr, drs}];
                    ],
                    {t, pfT}
                  ];
                ],
                {pt, parts}
              ];
              bareSum += val;
            ],
            {item, aB}
          ];
          bareSum = vgEval1LAnalytic[bareSum /. {Global`EL -> 1, Global`GS -> 1}, {}, 0];
          totSeries = Expand[bareSum + ctSum];
          maxMag = Max[Table[Abs[Coefficient[totSeries, Global`eps, p]], {p, {-1, 0}}]];
          <|
            "bare_eps_m1" -> vgFormatMag[Coefficient[bareSum, Global`eps, -1]],
            "residual_eps_m1" -> vgFormatMag[Coefficient[totSeries, Global`eps, -1]],
            "residual_eps_0" -> vgFormatMag[Coefficient[totSeries, Global`eps, 0]],
            "max_residual" -> vgFormatMag[maxMag],
            "passed" -> (NumericQ[maxMag] && TrueQ[maxMag < tol])
          |>
        ];
        tadpoleChecks["xi_1"] = evalTadpole1L[1, ctRulesXi1];
        vgLog["tadpole xi_1 passed=" <> ToString[tadpoleChecks["xi_1"]["passed"]] <> " max_res=" <> ToString[tadpoleChecks["xi_1"]["max_residual"]]];
        tadpoleChecks["xi_2"] = evalTadpole1L[2, ctRulesXi2];
        vgLog["tadpole xi_2 passed=" <> ToString[tadpoleChecks["xi_2"]["passed"]] <> " max_res=" <> ToString[tadpoleChecks["xi_2"]["max_residual"]]];
        allTadOk = TrueQ[tadpoleChecks["xi_1"]["passed"]] && TrueQ[tadpoleChecks["xi_2"]["passed"]];
        vgReport["details"]["tadpole_1loop_cancellation"] = tadpoleChecks;
        vgAddCheck["gate4_1loop_tadpole_cancellation_xi1_xi2", allTadOk, tadpoleChecks];

        (* 4.1b: Evaluate ALL 5 processes dynamically with zero .mod edits at xi_Q = 1 and xi_Q = 2! *)
        Do[
          Module[
            {pid = pSpec["process_id"], prcExpr = vgParseExpr[pSpec["feynarts_process_wl"]],
             procKind = Lookup[pSpec, "process_kind", "ee_ff"],
             sEx = vgParseExpr[pSpec["s_wl"]], tEx = vgParseExpr[pSpec["t_wl"]],
             m3Sym = Symbol["Global`" <> pSpec["m3_sym"]], m4Sym = Symbol["Global`" <> pSpec["m4_sym"]],
             q3Ex = vgParseExpr[Lookup[pSpec, "final_charge_wl", "-1/3"]],
             hasQCD = TrueQ[Lookup[pSpec, "has_qcd", False]],
             extLSZExpr = vgParseExpr[Lookup[pSpec, "external_lsz_wl", "0"]],
             m3Ex, m4Ex, uEx, top0, top1, top1CT, bornF, loop1F, ct1F, eZeroRestr,
             reducer, evalAtXi, resXi1, resXi2,
             computeIRSub, irEW, irQCD, rem1EW, rem2EW, rem1QCD, rem2QCD,
             uvMax1EW, uvMax2EW, uvMax1QCD, uvMax2QCD,
             gaugeDiffEW, gaugeDiffMax, bareShiftMax, pOk},

            m3Ex = Lookup[vgMassRulesExact, m3Sym, 0];
            m4Ex = Lookup[vgMassRulesExact, m4Sym, 0];
            uEx = Simplify[m3Ex^2 + m4Ex^2 - sEx - tEx];

            (* Auto-verify outgoing particle 1 electric charge sign directly from M$ClassesDescription for ee_ww *)
            If[procKind === "ee_ww" || Lookup[pSpec, "final_charge_wl", ""] === "auto",
              Module[{out1 = prcExpr[[2, 1]], isNeg, baseF, clsRhs, qnVal, qFound},
                isNeg = MatchQ[out1, Times[-1, _]];
                baseF = If[isNeg, -out1, out1];
                clsRhs = FirstCase[FeynArts`M$ClassesDescription,
                  HoldPattern[(f_ == rhs_List)] /; MatchQ[baseF, f] || (Head[baseF] === Head[f] && First[baseF] === First[f]) :> rhs,
                  {}, {1}];
                qnVal = Lookup[clsRhs, FeynArts`QuantumNumbers, {}];
                qFound = FirstCase[qnVal,
                  Rule[s_Symbol /; SymbolName[s] === "Q", v_] :> v, None, Infinity];
                If[qFound === None && !FreeQ[qnVal, s_Symbol /; SymbolName[s] === "Charge"],
                  qFound = FirstCase[Flatten[{qnVal}],
                    z_ /; !FreeQ[z, s_Symbol /; SymbolName[s] === "Charge"] :>
                      Coefficient[z /. (s_Symbol /; SymbolName[s] === "Charge") :> Global`vgChargeUnit, Global`vgChargeUnit],
                    None, {1}]
                ];
                If[NumericQ[qFound], q3Ex = If[isNeg, -qFound, qFound]];
              ]
            ];

            (* Only restrict quark mixing at InsertFields level so closed electron loops in Z-H triangles retain exact me > 0
               (matching Step 4A boson/Higgs CTs); open incoming electron-line Yukawa couplings (~ me) are zeroed diagram-by-diagram below! *)
            eZeroRestr = {Global`NoQuarkMixing};

            SetOptions[FeynArts`InsertFields,
              FeynArts`Model -> loaded["model_stem"],
              FeynArts`GenericModel -> loaded["generic_stem"],
              FeynArts`InsertionLevel -> {FeynArts`Particles},
              FeynArts`Restrictions -> eZeroRestr];

            top0 = FeynArts`CreateTopologies[0, 2 -> 2];
            top1 = FeynArts`CreateTopologies[1, 2 -> 2, FeynArts`ExcludeTopologies -> {FeynArts`Tadpoles, FeynArts`WFCorrections}];
            top1CT = FeynArts`CreateCTTopologies[1, 2 -> 2, FeynArts`ExcludeTopologies -> {FeynArts`Tadpoles, FeynArts`TadpoleCTs, FeynArts`WFCorrections, FeynArts`WFCorrectionCTs}];

            bornF = FeynArts`InsertFields[top0, prcExpr];
            loop1F = FeynArts`InsertFields[top1, prcExpr];
            ct1F = FeynArts`InsertFields[top1CT, prcExpr];

            reducer = vgBuild1L2to2Reducer[Global`vgS, Global`vgT, m3Sym, m4Sym, sEx, tEx, m3Ex, m4Ex];

            (* Configure ABISS`SP dot products for 2->2 kinematics *)
            ABISS`SP[Global`vgP1, Global`vgP1] = 0;
            ABISS`SP[Global`vgP2, Global`vgP2] = 0;
            ABISS`SP[Global`vgP3, Global`vgP3] = m3Sym^2;
            ABISS`SP[Global`vgP1, Global`vgP2] = Global`vgS / 2;
            ABISS`SP[Global`vgP1, Global`vgP3] = (m3Sym^2 - Global`vgT) / 2;
            ABISS`SP[Global`vgP2, Global`vgP3] = (Global`vgS + Global`vgT - m4Sym^2) / 2;
            ABISS`SP[Global`vgQ1, Global`vgQ1] = Global`vgQ1sq;
            ABISS`SP[Global`vgQ1, Global`vgP1] = Global`vgQ1p1;
            ABISS`SP[Global`vgQ1, Global`vgP2] = Global`vgQ1p2;
            ABISS`SP[Global`vgQ1, Global`vgP3] = Global`vgQ1p3;

            (* Holomorphic linear Born/transverse projector on ANY amplitude for ee_ff, ee_zh, ee_ww *)
            evalAtXi[xiVal_, ctRules_List, xiTag_String] := Module[
              {gR = vgMakeGaugeRules[xiVal], bAmps, lAmps, cAmps,
               momR2to2, projectAmp, kinNumRules,
               bornSym, bornSeries, ctSym, ctEW, ctQCD, lszVal,
               bareEWAnalytic = 0, bareQCDAnalytic = 0,
               amfBatchesEW = <||>, amfBatchesQCD = <||>, amfPropsMap = <||>,
               evalBatch, bareEWNum, bareQCDNum, renEW, renQCD,
               p1 = Global`vgP1, p2 = Global`vgP2, p3 = Global`vgP3, vgQ1Var = Global`vgQ1, p4Expr},
              p4Expr = p1 + p2 - p3;
              momR2to2 = {
                (x_ /; vgIsHead[x, "FourMomentum"] && Length[x] == 2 && SymbolName[x[[1]]] === "Incoming" && x[[2]] == 1) :> p1,
                (x_ /; vgIsHead[x, "FourMomentum"] && Length[x] == 2 && SymbolName[x[[1]]] === "Incoming" && x[[2]] == 2) :> p2,
                (x_ /; vgIsHead[x, "FourMomentum"] && Length[x] == 2 && SymbolName[x[[1]]] === "Outgoing" && x[[2]] == 1) :> p3,
                (x_ /; vgIsHead[x, "FourMomentum"] && Length[x] == 2 && SymbolName[x[[1]]] === "Outgoing" && x[[2]] == 2) :> p4Expr,
                (x_ /; vgIsHead[x, "FourMomentum"] && Length[x] == 2 && SymbolName[x[[1]]] === "Internal" && x[[2]] == 1) :> vgQ1Var
              };

              kinNumRules = {Global`vgS -> N[sEx, wp + 110], Global`vgT -> N[tEx, wp + 110]};
              bAmps = ABISS`ExtractAmplitude[FeynArts`CreateFeynAmp[bornF, FeynArts`GaugeRules -> gR]];
              lAmps = ABISS`ExtractAmplitude[FeynArts`CreateFeynAmp[loop1F, FeynArts`GaugeRules -> gR]];
              cAmps = ABISS`ExtractAmplitude[FeynArts`CreateFeynAmp[ct1F, FeynArts`GaugeRules -> gR]];

              (* Project a single diagram numerator (free of FeynAmpDenominator) onto our exact holomorphic Born/transverse scalar!
                 Retains massive me > 0 inside closed fermion loops (MatrixTrace), zeros me ONLY on open electron line! *)
              projectAmp[rawExpr_] := Module[{ex, hasClosedLoop, openHasScalar, chains, ncH, dsH, dmH, cpH, fvH, mtH, alphaIdx, betaIdx, pols},
                If[TrueQ[rawExpr === 0], Return[0]];
                hasClosedLoop = !FreeQ[rawExpr, z_ /; vgIsHead[z, "MatrixTrace"]];
                ex = rawExpr /. {
                  (z_ /; vgIsHead[z, "DiracSpinor"] && !FreeQ[z[[1]], FeynArts`Incoming]) :> ReplacePart[z, 2 -> 0]
                };
                ex = (ex /. vgFAMassToLower) /. momR2to2;
                If[hasClosedLoop,
                  (* Closed 1-loop fermion bubble/triangle: open incoming e-e+ line is tree-level.
                     If open e-e+ FermionChain couples to tree H/G0 (no DiracMatrix -> O(me)), drop it;
                     otherwise keep all me inside the closed fermion loop intact! *)
                  openHasScalar = AnyTrue[
                    Cases[ex, c_ /; vgIsHead[c, "FermionChain"], Infinity],
                    Function[fc,
                      Module[{firstSp = First[List @@ fc]},
                        (!FreeQ[firstSp, p1] || !FreeQ[firstSp, p2]) && FreeQ[fc, z_ /; vgIsHead[z, "DiracMatrix"] || vgIsHead[z, "DiracSlash"]]
                      ]
                    ]
                  ];
                  If[openHasScalar, Return[0]],
                  ex = ex /. {Global`me -> 0, Global`ME -> 0}
                ];
                ex = vgEvalSumsAndColor[ex];

                (* Use exact ABISS/FeynArts contexts: NonCommutative & Index are FeynArts`,
                   while DiracSlash, DiracMatrix, ChiralityProjector, FourVector, MetricTensor & Lorentz are Global`! *)
                ncH = FeynArts`NonCommutative;
                dsH = Global`DiracSlash;
                dmH = Global`DiracMatrix;
                cpH = Global`ChiralityProjector;
                fvH = Global`FourVector;
                mtH = Global`MetricTensor;

                alphaIdx = FeynArts`Index[Global`Lorentz, 901];
                betaIdx  = FeynArts`Index[Global`Lorentz, 902];

                Which[
                  procKind === "ee_ff",
                    (* Replace incoming e-e+ chain and outgoing f-fbar chain with holomorphic chiral+vector projector
                       Tr[slash(p2) Gamma_E slash(p1) gamma^alpha PL] * Tr[(slash(p3)+m3) Gamma_F (slash(p4)-m3) gamma_alpha] *)
                    ex = ex /. (c_ /; vgIsHead[c, "FermionChain"]) :> Module[{args = List @@ c, firstSp, mid},
                      firstSp = args[[1]];
                      mid = args[[2 ;; -2]];
                      If[!FreeQ[firstSp, p2] || !FreeQ[firstSp, p1],
                        FeynArts`MatrixTrace[ncH[dsH[p2]], Sequence @@ mid, ncH[dsH[p1]], ncH[dmH[alphaIdx], cpH[-1]]],
                        FeynArts`MatrixTrace[ncH[dsH[p3] + m3Sym], Sequence @@ mid, ncH[dsH[p4Expr] - m3Sym], ncH[dmH[alphaIdx]]]
                      ]
                    ],

                  procKind === "ee_zh",
                    (* External Z(p3, li3) & H(p4) at complex poles p3^2 = mz^2, p4^2 = mh^2:
                       Transverse holomorphic projector: (-g_{alpha, li3} + p3_alpha p3_{li3} / mz^2) * Tr[slash(p2) mid slash(p1) gamma^alpha PL] *)
                    ex = ex /. {
                      HoldPattern[Conjugate[p_Symbol /; SymbolName[Unevaluated[p]] === "PolarizationVector"][args__]] :> Global`PolarizationVector[args],
                      HoldPattern[Conjugate[z_ /; vgIsHead[z, "PolarizationVector"]]] :> z
                    };
                    ex = ex /. (z_ /; vgIsHead[z, "PolarizationVector"] && Length[z] == 3) :>
                      (-mtH[alphaIdx, z[[3]]] + fvH[p3, alphaIdx] * fvH[p3, z[[3]]] / Global`mz^2);
                    ex = ex /. (c_ /; vgIsHead[c, "FermionChain"]) :> Module[{args = List @@ c, mid},
                      mid = args[[2 ;; -2]];
                      FeynArts`MatrixTrace[ncH[dsH[p2]], Sequence @@ mid, ncH[dsH[p1]], ncH[dmH[alphaIdx], cpH[-1]]]
                    ],

                  procKind === "ee_ww",
                    (* External W+(p3, li3) & W-(p4, li4) at complex poles p3^2 = p4^2 = mw^2:
                       Double-transverse holomorphic projector:
                         P_perp3(li3, alpha) * P_perp4(li4, alpha) * Tr[slash(p2) mid slash(p1) slash(p3) PL] *)
                    ex = ex /. {
                      HoldPattern[Conjugate[p_Symbol /; SymbolName[Unevaluated[p]] === "PolarizationVector"][args__]] :> Global`PolarizationVector[args],
                      HoldPattern[Conjugate[z_ /; vgIsHead[z, "PolarizationVector"]]] :> z
                    };
                    ex = ex /. (z_ /; vgIsHead[z, "PolarizationVector"] && Length[z] == 3) :>
                      If[!FreeQ[z[[2]], p3] && FreeQ[z[[2]], p1],
                        (-mtH[alphaIdx, z[[3]]] + fvH[p3, alphaIdx] * fvH[p3, z[[3]]] / Global`mw^2),
                        (-mtH[alphaIdx, z[[3]]] + fvH[p4Expr, alphaIdx] * fvH[p4Expr, z[[3]]] / Global`mw^2)
                      ];
                    ex = ex /. (c_ /; vgIsHead[c, "FermionChain"]) :> Module[{args = List @@ c, mid},
                      mid = args[[2 ;; -2]];
                      FeynArts`MatrixTrace[ncH[dsH[p2]], Sequence @@ mid, ncH[dsH[p1]], ncH[dsH[p3], cpH[-1]]]
                    ],

                  True, vgFail["Unsupported process_kind: " <> procKind]
                ];
                vgFinishLorentz[ex, True, Join[kinNumRules, Normal[vgMassRulesNum]]]
              ];

              (* Born amplitude in exact d = 4 - 2*eps *)
              bornSym = Total[Table[
                Module[{parts = vgSplitByDenominators[bAmps[[k]], momR2to2, True], acc = 0},
                  Do[
                    Module[{ps = pt[[1]], num = projectAmp[pt[[2]]], r},
                      If[num =!= 0,
                        r = reducer[num, ps];
                        acc += r["analytic"];
                      ]
                    ],
                    {pt, parts}
                  ];
                  acc
                ],
                {k, Length[bAmps]}
              ]];
              bornSeries = Expand[N[Normal[Series[
                ((bornSym /. {Global`EL -> 1, Global`GS -> 1, Global`vgDim -> 4 - 2*Global`eps}) /. kinNumRules) /. Normal[vgMassRulesNum],
                {Global`eps, 0, 2}]], wp]];

              (* 1-Loop Counterterm diagrams (split EW O(GS^0) and QCD O(GS^2)) *)
              ctSym = Total[Table[
                Module[{ex = cAmps[[k]], parts, acc = 0},
                  If[TrueQ[ex === 0], 0,
                    parts = vgSplitByDenominators[ex, momR2to2, True];
                    Do[
                      Module[{ps = pt[[1]], num = projectAmp[pt[[2]]], r},
                        If[num =!= 0,
                          r = reducer[num, ps];
                          acc += r["analytic"];
                        ]
                      ],
                      {pt, parts}
                    ];
                    acc
                  ]
                ],
                {k, Length[cAmps]}
              ]];
              ctSym = (((ctSym /. {Global`vgDim -> 4 - 2*Global`eps, Global`\[Mu] -> vgMuVal}) /. kinNumRules) /. Normal[vgMassRulesNum]) /. ctRules;
              If[!FreeQ[ctSym, Re],
                ctSym = ctSym /. HoldPattern[Re[z_]] :> (Total[
                  Map[
                    Function[rr, Re[Last[rr]] * Global`eps^(rr[[1, 1]] - 4) * Global`EL^rr[[1, 2]] * Global`GS^rr[[1, 3]]],
                    CoefficientRules[Expand[z * Global`eps^4], {Global`eps, Global`EL, Global`GS}]
                  ]
                ])
              ];
              ctEW = Chop[Expand[N[Normal[Series[
                Coefficient[Expand[ctSym], Global`GS, 0] /. Global`EL -> 1,
                {Global`eps, 0, 0}]], wp]], 10^(-(wp - 10))];
              ctQCD = Chop[Expand[N[Normal[Series[
                Coefficient[Expand[ctSym], Global`GS, 2] /. Global`EL -> 1,
                {Global`eps, 0, 0}]], wp]], 10^(-(wp - 10))];

              (* External boson LSZ residue factor (e.g. (dWFZ1 + dWFH1)/2 for ZH, dWFW1 for WW) *)
              lszVal = Expand[N[Normal[Series[
                (((extLSZExpr /. ctRules) /. {Global`EL -> 1, Global`GS -> 1}) /. Normal[vgMassRulesNum]) * bornSeries,
                {Global`eps, 0, 0}]], wp]];

              (* 1-Loop Bare diagrams -> split EW vs QCD, reduce N=1,2 analytically & batch N=3,4 for AMFlow2 *)
              vgLog[pid <> " xi=" <> xiTag <> " born=" <> ToString[Length[bAmps]] <> " ct1=" <> ToString[Length[cAmps]] <>
                " loop1=" <> ToString[Length[lAmps]] <> " |born0|=" <> ToString[vgFormatMag[Abs[Coefficient[bornSeries, Global`eps, 0]]]]];
              Do[
                Module[{ex = lAmps[[k]], hasClosedLoop, exClean, pdHead, normPD, pdList, pdVars, pdToVar, varToPair,
                        projScalar, parts, tk0 = AbsoluteTime[], dtK},
                  If[Mod[k, 10] == 1 || k == Length[lAmps], vgLog[pid <> " xi=" <> xiTag <> " loop diag " <> ToString[k] <> "/" <> ToString[Length[lAmps]]]];
                  If[TrueQ[ex === 0], Continue[]];
                  (* Resolve sums/color FIRST, mask PropagatorDenominators as opaque scalar symbols,
                     and run projectAmp (Dirac traces + sequential Lorentz contraction) ONCE per diagram
                     instead of repeating 2^P times across R_xi propagator splits! *)
                  hasClosedLoop = !FreeQ[ex, z_ /; vgIsHead[z, "MatrixTrace"]];
                  exClean = ex /. {
                    (z_ /; vgIsHead[z, "DiracSpinor"] && !FreeQ[z[[1]], FeynArts`Incoming]) :> ReplacePart[z, 2 -> 0]
                  };
                  exClean = vgEvalSumsAndColor[(exClean /. vgFAMassToLower) /. momR2to2];
                  If[hasClosedLoop,
                    If[AnyTrue[
                      Cases[exClean, c_ /; vgIsHead[c, "FermionChain"], Infinity],
                      Function[fc,
                        Module[{firstSp = First[List @@ fc]},
                          (!FreeQ[firstSp, p1] || !FreeQ[firstSp, p2]) && FreeQ[fc, z_ /; vgIsHead[z, "DiracMatrix"] || vgIsHead[z, "DiracSlash"]]
                        ]
                      ]
                    ], Continue[]],
                    exClean = exClean /. {Global`me -> 0, Global`ME -> 0}
                  ];
                  normPD[m_, ms_] := pdHead[Expand[m], ms /. vgFAMassToLower];
                  exClean = exClean /. (z_ /; vgIsHead[z, "FeynAmpDenominator"]) :> (Times @@ (List @@ z));
                  exClean = exClean /. {
                    (z_ /; vgIsHead[z, "PropagatorDenominator"] && Length[z] == 2) :> normPD[z[[1]], z[[2]]],
                    (z_ /; vgIsHead[z, "PropagatorDenominator"] && Length[z] == 3) :> normPD[z[[1]], z[[2]]]^z[[3]]
                  };
                  pdList = DeleteDuplicates[Cases[exClean, pdHead[_, _], {0, Infinity}]];
                  If[Length[pdList] == 0, Continue[]];
                  pdVars = Table[Unique["vgPDV"], {Length[pdList]}];
                  pdToVar = Thread[pdList -> pdVars];
                  varToPair = Association @ Table[pdVars[[i]] -> {pdList[[i, 1]], pdList[[i, 2]]}, {i, Length[pdVars]}];
                  projScalar = projectAmp[exClean /. pdToVar];
                  If[TrueQ[projScalar === 0], Continue[]];
                  parts = Map[
                    Function[r,
                      Module[{exps = First[r], coeff = Last[r], ps = {}},
                        Do[If[exps[[ii]] > 0, Do[AppendTo[ps, varToPair[pdVars[[ii]]]], {exps[[ii]]}]], {ii, Length[pdVars]}];
                        {ps, coeff}
                      ]
                    ],
                    CoefficientRules[Expand[projScalar], pdVars]
                  ];
                  Do[
                    Module[{props = pt[[1]], num = Expand[pt[[2]]], numEW, numQCD, rEW, rQCD},
                      If[Length[props] == 0 || TrueQ[num === 0], Continue[]];
                      numEW = Coefficient[num, Global`GS, 0] /. Global`EL -> 1;
                      numQCD = Coefficient[num, Global`GS, 2] /. Global`EL -> 1;
                      If[numEW =!= 0,
                        rEW = reducer[numEW, props];
                        bareEWAnalytic += rEW["analytic"];
                        Do[
                          Module[{cT = item[[1]], fKey = item[[2]], fProps = item[[3]], idxT = item[[4]]},
                            amfPropsMap[fKey] = fProps;
                            If[!KeyExistsQ[amfBatchesEW, fKey], amfBatchesEW[fKey] = <||>];
                            amfBatchesEW[fKey][idxT] = Lookup[amfBatchesEW[fKey], Key[idxT], 0] + cT;
                          ],
                          {item, rEW["amf_terms"]}
                        ];
                      ];
                      If[numQCD =!= 0,
                        rQCD = reducer[numQCD, props];
                        bareQCDAnalytic += rQCD["analytic"];
                        Do[
                          Module[{cT = item[[1]], fKey = item[[2]], fProps = item[[3]], idxT = item[[4]]},
                            amfPropsMap[fKey] = fProps;
                            If[!KeyExistsQ[amfBatchesQCD, fKey], amfBatchesQCD[fKey] = <||>];
                            amfBatchesQCD[fKey][idxT] = Lookup[amfBatchesQCD[fKey], Key[idxT], 0] + cT;
                          ],
                          {item, rQCD["amf_terms"]}
                        ];
                      ];
                    ],
                    {pt, parts}
                  ];
                  dtK = AbsoluteTime[] - tk0;
                  If[dtK > 2.0, vgLog[pid <> " xi=" <> xiTag <> " SLOW diag " <> ToString[k] <> " dt=" <> ToString[Round[dtK, 0.1]] <> "s parts=" <> ToString[Length[parts]]]];
                ],
                {k, Length[lAmps]}
              ];
              vgLog[pid <> " xi=" <> xiTag <> " reduction done -> amf_ew_fams=" <> ToString[Length[amfBatchesEW]] <> " amf_qcd_fams=" <> ToString[Length[amfBatchesQCD]]];

              (* Evaluate batched 1-loop 3pt/4pt scalar families via cached AMFlow2 *)
              evalBatch[batchAssoc_Association, sectorTag_String] := Module[{sumV = 0, famIdx = 0, nFam = Length[batchAssoc]},
                KeyValueMap[
                  Function[{fKey, idxMap},
                    famIdx++;
                    vgLog[pid <> " xi=" <> xiTag <> " AMFlow " <> sectorTag <> " fam " <> ToString[famIdx] <> "/" <> ToString[nFam] <> " targets=" <> ToString[Length[idxMap]]];
                    Module[{fSig = amfPropsMap[fKey], m2List, sPairs, qA = Global`amfQ1,
                            legList, amfProps = {}, numR = {}, repR, targets, amfSol},
                      m2List = fSig[[1]]; sPairs = fSig[[2]];
                      Which[
                        Length[m2List] == 3,
                          Module[{k1A = Global`amfK1, k2A = Global`amfK2, m1s, m2s, m3s, s12s, s13s, s23s},
                            m1s = vgValToAMFSym[m2List[[1]]];
                            m2s = vgValToAMFSym[m2List[[2]]];
                            m3s = vgValToAMFSym[m2List[[3]]];
                            s12s = vgValToAMFSym[sPairs[[1]]];
                            s13s = vgValToAMFSym[sPairs[[2]]];
                            s23s = vgValToAMFSym[sPairs[[3]]];
                            legList = {k1A, k2A};
                            amfProps = {qA^2 - m1s[[1]], (qA + k1A)^2 - m2s[[1]], (qA + k2A)^2 - m3s[[1]]};
                            repR = {
                              k1A^2 -> s12s[[1]],
                              k2A^2 -> s13s[[1]],
                              k1A * k2A -> Simplify[(s12s[[1]] + s13s[[1]] - s23s[[1]]) / 2]
                            };
                            numR = DeleteDuplicates[Join[m1s[[2]], m2s[[2]], m3s[[2]], s12s[[2]], s13s[[2]], s23s[[2]]]];
                          ],
                        Length[m2List] == 4,
                          Module[{k1A = Global`amfK1, k2A = Global`amfK2, k3A = Global`amfK3,
                                  m1s, m2s, m3s, m4s, s12s, s13s, s14s, s23s, s24s, s34s},
                            m1s = vgValToAMFSym[m2List[[1]]];
                            m2s = vgValToAMFSym[m2List[[2]]];
                            m3s = vgValToAMFSym[m2List[[3]]];
                            m4s = vgValToAMFSym[m2List[[4]]];
                            s12s = vgValToAMFSym[sPairs[[1]]];
                            s13s = vgValToAMFSym[sPairs[[2]]];
                            s14s = vgValToAMFSym[sPairs[[3]]];
                            s23s = vgValToAMFSym[sPairs[[4]]];
                            s24s = vgValToAMFSym[sPairs[[5]]];
                            s34s = vgValToAMFSym[sPairs[[6]]];
                            legList = {k1A, k2A, k3A};
                            amfProps = {qA^2 - m1s[[1]], (qA + k1A)^2 - m2s[[1]], (qA + k2A)^2 - m3s[[1]], (qA + k3A)^2 - m4s[[1]]};
                            repR = {
                              k1A^2 -> s12s[[1]],
                              k2A^2 -> s13s[[1]],
                              k3A^2 -> s14s[[1]],
                              k1A * k2A -> Simplify[(s12s[[1]] + s13s[[1]] - s23s[[1]]) / 2],
                              k1A * k3A -> Simplify[(s12s[[1]] + s14s[[1]] - s24s[[1]]) / 2],
                              k2A * k3A -> Simplify[(s13s[[1]] + s14s[[1]] - s34s[[1]]) / 2]
                            };
                            numR = DeleteDuplicates[Join[m1s[[2]], m2s[[2]], m3s[[2]], m4s[[2]],
                              s12s[[2]], s13s[[2]], s14s[[2]], s23s[[2]], s24s[[2]], s34s[[2]]]];
                          ],
                        True,
                          vgFail["Unexpected 1-loop AMFlow propagator count: " <> ToString[Length[m2List]]]
                      ];
                      targets = Keys[idxMap];
                      amfSol = vgEvalFamilyAMF[1, {qA}, legList, amfProps, repR, numR, targets,
                        pid <> "_" <> sectorTag <> "_xi" <> xiTag, 2, 0];
                      Do[
                        Module[{cNum = Expand[N[Normal[Series[
                                  ((idxMap[tIdx] /. {Global`vgDim -> 4 - 2*Global`eps, Global`\[Mu] -> vgMuVal}) /. kinNumRules) /. Normal[vgMassRulesNum],
                                  {Global`eps, 0, 2}]], wp]]},
                          sumV = Expand[sumV + N[Normal[Series[cNum * amfSol[tIdx], {Global`eps, 0, 0}]], wp]];
                        ],
                        {tIdx, targets}
                      ];
                    ]
                  ],
                  batchAssoc
                ];
                sumV
              ];

              bareEWNum = Expand[vgEval1LAnalytic[bareEWAnalytic, kinNumRules, 0] + evalBatch[amfBatchesEW, "ew"]];
              bareQCDNum = Expand[vgEval1LAnalytic[bareQCDAnalytic, kinNumRules, 0] + evalBatch[amfBatchesQCD, "qcd"]];
              renEW = Expand[bareEWNum + ctEW + lszVal];
              renQCD = Expand[bareQCDNum + ctQCD];

              <|
                "born_count" -> Length[bAmps],
                "loop1_count" -> Length[lAmps],
                "ct1_count" -> Length[cAmps],
                "born_series" -> bornSeries,
                "bare_ew" -> bareEWNum,
                "ct_ew" -> ctEW,
                "lsz_ew" -> lszVal,
                "ren_ew" -> renEW,
                "bare_qcd" -> bareQCDNum,
                "ct_qcd" -> ctQCD,
                "ren_qcd" -> renQCD,
                "amf_families_ew" -> Length[amfBatchesEW],
                "amf_families_qcd" -> Length[amfBatchesQCD]
              |>
            ];

            resXi1 = evalAtXi[1, ctRulesXi1, "1"];
            resXi2 = evalAtXi[2, ctRulesXi2, "2"];

            (* Universal 1-loop QED & QCD IR pole operators (exact for ee_ff, ee_zh, ee_ww including complex mu_W^2!) *)
            computeIRSub[bornSer_] := Module[
              {qe = -1, cf = 4/3, sN = N[sEx, wp + 15], tN = N[tEx, wp + 15], m3N = N[m3Ex, wp + 15],
               uN = N[uEx, wp + 15], muN = N[vgMuVal, wp + 15], ell, qed2, qed1, qcd1 = 0,
               beta, cuspR, logX, angLog, ewOp, qcdOp},
              ell = Log[4*Pi] - EulerGamma + Log[muN^2 / sN];
              qed2 = -2 * qe^2;
              qed1 = -qe^2 * (3 + 2*I*Pi) + qed2 * ell;
              If[TrueQ[q3Ex =!= 0],
                beta = Sqrt[1 - 4 * m3N^2 / sN];
                cuspR = (1 + beta^2) / (2 * beta);
                (* Log[(beta - 1)/(beta + 1)] == Log[(1 - beta)/(1 + beta)] + I Pi smoothly for both real m_Q and complex mu_W! *)
                logX = If[Im[m3N^2] == 0, Log[(1 - beta)/(1 + beta)] + I*Pi, Log[(beta - 1)/(beta + 1)]];
                angLog = Log[(m3N^2 - tN) / (m3N^2 - uN)];
                qed1 = qed1 - 2 * q3Ex^2 * (1 + cuspR * logX) + 4 * qe * q3Ex * angLog;
                If[hasQCD, qcd1 = -2 * cf * (1 + cuspR * logX)];
              ];
              ewOp = (qed2 / Global`eps^2 + qed1 / Global`eps) / (16 * Pi^2);
              qcdOp = (qcd1 / Global`eps) / (16 * Pi^2);
              <|
                "ew" -> Expand[N[Normal[Series[bornSer * ewOp, {Global`eps, 0, 0}]], wp]],
                "qcd" -> Expand[N[Normal[Series[bornSer * qcdOp, {Global`eps, 0, 0}]], wp]]
              |>
            ];

            irEW = computeIRSub[resXi1["born_series"]]["ew"];
            irQCD = computeIRSub[resXi1["born_series"]]["qcd"];

            rem1EW = Expand[resXi1["ren_ew"] - irEW];
            rem2EW = Expand[resXi2["ren_ew"] - irEW];
            rem1QCD = Expand[resXi1["ren_qcd"] - irQCD];
            rem2QCD = Expand[resXi2["ren_qcd"] - irQCD];

            uvMax1EW = Max[Abs[Coefficient[rem1EW, Global`eps, -2]], Abs[Coefficient[rem1EW, Global`eps, -1]]];
            uvMax2EW = Max[Abs[Coefficient[rem2EW, Global`eps, -2]], Abs[Coefficient[rem2EW, Global`eps, -1]]];
            uvMax1QCD = If[hasQCD, Max[Abs[Coefficient[rem1QCD, Global`eps, -2]], Abs[Coefficient[rem1QCD, Global`eps, -1]]], 0];
            uvMax2QCD = If[hasQCD, Max[Abs[Coefficient[rem2QCD, Global`eps, -2]], Abs[Coefficient[rem2QCD, Global`eps, -1]]], 0];

            gaugeDiffEW = Expand[resXi2["ren_ew"] - resXi1["ren_ew"]];
            gaugeDiffMax = Max[Table[Abs[Coefficient[gaugeDiffEW, Global`eps, p]], {p, {-2, -1, 0}}]];
            bareShiftMax = Max[Table[Abs[Coefficient[resXi2["bare_ew"] - resXi1["bare_ew"], Global`eps, p]], {p, {-1, 0}}]];

            Module[{bornMag = Abs[Coefficient[resXi1["born_series"], Global`eps, 0]]},
              pOk = NumericQ[bornMag] && TrueQ[bornMag > 10^(-12)] &&
                    NumericQ[uvMax1EW] && TrueQ[uvMax1EW < tol] &&
                    NumericQ[uvMax2EW] && TrueQ[uvMax2EW < tol] &&
                    NumericQ[uvMax1QCD] && TrueQ[uvMax1QCD < tol] &&
                    NumericQ[uvMax2QCD] && TrueQ[uvMax2QCD < tol] &&
                    NumericQ[gaugeDiffMax] && TrueQ[gaugeDiffMax < tol] &&
                    NumericQ[bareShiftMax] && TrueQ[bareShiftMax > 10^(-8)];
              If[!TrueQ[uvMax1EW < tol && uvMax2EW < tol && uvMax1QCD < tol && uvMax2QCD < tol], allUVOk = False];
              If[!TrueQ[gaugeDiffMax < tol], allGaugeOk = False];
              If[!TrueQ[bareShiftMax > 10^(-8)], allBareNonTrivial = False];

              procOut[pid] = <|
                "process_id" -> pid,
                "process_kind" -> procKind,
                "born_count" -> resXi1["born_count"],
                "loop1_count" -> resXi1["loop1_count"],
                "ct1_count" -> resXi1["ct1_count"],
                "born_proj_eps0_mag" -> vgFormatMag[bornMag],
                "uv_residual_ew_xi1_eps_m2" -> vgFormatMag[Coefficient[rem1EW, Global`eps, -2]],
                "uv_residual_ew_xi1_eps_m1" -> vgFormatMag[Coefficient[rem1EW, Global`eps, -1]],
                "uv_residual_ew_xi2_eps_m1" -> vgFormatMag[Coefficient[rem2EW, Global`eps, -1]],
                "uv_residual_qcd_xi1_eps_m1" -> vgFormatMag[Coefficient[rem1QCD, Global`eps, -1]],
                "gauge_diff_ren_xi2_minus_xi1_max" -> vgFormatMag[gaugeDiffMax],
                "gauge_diff_ren_eps_m1" -> vgFormatMag[Coefficient[gaugeDiffEW, Global`eps, -1]],
                "gauge_diff_ren_eps_0" -> vgFormatMag[Coefficient[gaugeDiffEW, Global`eps, 0]],
                "bare_gauge_shift_xi2_minus_xi1_max" -> vgFormatMag[bareShiftMax],
                "amf_families_ew" -> resXi1["amf_families_ew"],
                "passed" -> pOk
              |>;
              vgAddCheck["gate4_1loop_" <> pid, pOk, procOut[pid]];
            ];
          ],
          {pSpec, procList}
        ];

        shaAfter = FileHash[modelPath, "SHA256", "HexString"];
        vgReport["details"]["model_sha256_after"] = shaAfter;
        vgReport["details"]["processes"] = procOut;
        vgAddCheck["gate4_1loop_zero_mod_edits_sha256_locked", shaBefore === shaAfter,
          <|"sha256_before" -> shaBefore, "sha256_after" -> shaAfter|>];
        vgAddCheck["gate4_1loop_all_processes_uv_lt_1e70", allUVOk];
        vgAddCheck["gate4_1loop_all_processes_gauge_shift_lt_1e70", allGaugeOk && allBareNonTrivial];
        vgFinish[];
      ]
    ];

    (* Shared 2-loop 2-point & 3-point mixed O(alpha * alpha_s) engines for gate4_2loop_a & gate4_2loop_b *)
    Module[
      {ctRules2L, ctPath2L, vgQ1Var = Global`vgQ1, vgQ2Var = Global`vgQ2, kExt = Global`vgKExt,
       p3V = Global`vgP3, p4V = Global`vgP4,
       vgFind2L2PtShift, vgEval2L2PtChannel, vgEval3PtVertex, vgProjectBoson2PtT,
       vgProjectFermion2Pt, vgReduce1L2PtSimple, vgEval1L2PtOnShellValDeriv,
       vgEvalOffShellFermionMOM, vgEvalQEDQCDBQuarkCTs, vgQEDQCDExcl},

      vgQEDQCDExcl = {FeynArts`V[2], FeynArts`V[3], FeynArts`S[1], FeynArts`S[2], FeynArts`S[3], FeynArts`U[2], FeynArts`U[3], FeynArts`U[4]};

      ctPath2L = Lookup[vgReq, "ct_rules_xi1_path", ""];
      ctRules2L = vgLoadCTRules[ctPath2L];

      (* Exact tropical-semiring coupling-order filter {degEL, degGS} — immune to cancellation, skips O(EL^1 GS^4) QCD diagrams in 0.0001s *)
      vgHasCouplingOrderQ[expr_, pEL_Integer, pGS_Integer] := Module[{go},
        go[e_] := Which[
          e === Global`EL, {{1, 0}},
          e === Global`GS, {{0, 1}},
          AtomQ[e], {{0, 0}},
          Head[e] === Power && IntegerQ[e[[2]]],
            ({#[[1]] * e[[2]], #[[2]] * e[[2]]} &) /@ go[e[[1]]],
          Head[e] === Plus,
            DeleteDuplicates[Flatten[go /@ (List @@ e), 1]],
          vgIsHead[e, "IndexSum"] && Length[e] >= 1,
            go[e[[1]]],
          MemberQ[{Times, FeynArts`MatrixTrace, FeynArts`FermionChain}, Head[e]],
            Fold[
              Function[{acc, nxt}, DeleteDuplicates[Flatten[Outer[Plus, acc, nxt, 1], 1]]],
              {{0, 0}},
              go /@ (List @@ e)
            ],
          True, {{0, 0}}
        ];
        MemberQ[go[expr], {pEL, pGS}]
      ];

      (* GL(2, Z) canonicalizer for 2-loop 2-point {vgQ1Var, vgQ2Var, vgQ1Var-k, vgQ2Var-k, vgQ1Var-vgQ2Var} *)
      Module[{canon5 = {{1,0,0},{0,1,0},{1,0,-1},{0,1,-1},{1,-1,0}}, canon5Set, gl2},
        canon5Set = Join[canon5, -canon5];
        gl2 = Flatten[Table[
          If[Abs[a*vgDm - b*c] == 1, {{a, b, e}, {c, vgDm, f}}, Nothing],
          {a, {-1,0,1}}, {b, {-1,0,1}}, {c, {-1,0,1}}, {vgDm, {-1,0,1}}, {e, {-1,0,1}}, {f, {-1,0,1}}
        ], 5];
        vgFind2L2PtShift[momList_List] := Module[{vecs, found},
          vecs = DeleteDuplicates[({Coefficient[Expand[#], vgQ1Var], Coefficient[Expand[#], vgQ2Var], Coefficient[Expand[#], kExt]} &) /@ momList];
          found = SelectFirst[gl2,
            Function[sh,
              AllTrue[
                ({#[[1]]*sh[[1,1]] + #[[2]]*sh[[2,1]], #[[1]]*sh[[1,2]] + #[[2]]*sh[[2,2]],
                  #[[1]]*sh[[1,3]] + #[[2]]*sh[[2,3]] + #[[3]]} &) /@ vecs,
                MemberQ[canon5Set, #] &
              ]
            ],
            None
          ];
          If[found === None, vgFail["Failed to canonicalize 2L 2-point routing: " <> ToString[momList, InputForm]]];
          {
            vgQ1Var -> found[[1,1]]*vgQ1Var + found[[1,2]]*vgQ2Var + found[[1,3]]*kExt,
            vgQ2Var -> found[[2,1]]*vgQ1Var + found[[2,2]]*vgQ2Var + found[[2,3]]*kExt
          }
        ];
      ];

      vgProjectBoson2PtT[expr_, momR_List, sSym_, fastSub_List:{}] := Module[{ext12, dsH, fvH, base, xM, xL},
        If[TrueQ[expr === 0], Return[0]];
        ext12[z_] := vgLorentzIndexQ[z] && MemberQ[{1, 2}, z[[2]]];
        dsH = Global`DiracSlash;
        fvH = Global`FourVector;
        base = vgEvalSumsAndColor[expr /. momR];
        If[TrueQ[base === 0], Return[0]];
        xM = vgFinishLorentz[base /. (z_ /; vgLorentzIndexQ[z] && z[[2]] == 2) :> ReplacePart[z, 2 -> 1], True, fastSub];
        xL = base /. {
          (z_ /; vgIsHead[z, "DiracMatrix"] && Length[z] == 1 && ext12[z[[1]]]) :> dsH[kExt],
          (z_ /; vgIsHead[z, "FourVector"] && Length[z] == 2 && ext12[z[[2]]]) :> ABISS`SP[z[[1]], kExt],
          (z_ /; vgIsHead[z, "MetricTensor"] && Length[z] == 2 && ext12[z[[1]]] && ext12[z[[2]]]) :> sSym,
          (z_ /; vgIsHead[z, "MetricTensor"] && Length[z] == 2 && ext12[z[[1]]] && !ext12[z[[2]]]) :> fvH[kExt, z[[2]]],
          (z_ /; vgIsHead[z, "MetricTensor"] && Length[z] == 2 && !ext12[z[[1]]] && ext12[z[[2]]]) :> fvH[kExt, z[[1]]]
        };
        xL = vgFinishLorentz[xL, True, fastSub];
        Expand[(xM - xL / (sSym /. fastSub)) / (Global`vgDim - 1)]
      ];

      vgProjectFermion2Pt[expr_, momR_List, sSym_, fastSub_List:{}] := Module[{base, ncH, cpH, dsH, kernels},
        If[TrueQ[expr === 0], Return[{0, 0, 0, 0}]];
        base = vgEvalSumsAndColor[(expr /. vgFAMassToLower) /. momR];
        ncH = FeynArts`NonCommutative;
        cpH = Global`ChiralityProjector;
        dsH = Global`DiracSlash;
        kernels = {
          {ncH[dsH[kExt], cpH[1]], 2*(sSym /. fastSub)},
          {ncH[dsH[kExt], cpH[-1]], 2*(sSym /. fastSub)},
          {ncH[cpH[-1]], 2},
          {ncH[cpH[1]], 2}
        };
        Table[
          Expand[vgFinishLorentz[
            base /. (c_ /; vgIsHead[c, "FermionChain"]) :>
              FeynArts`MatrixTrace[k[[1]], Sequence @@ (List @@ c)[[2 ;; -2]]],
            True, fastSub
          ] / k[[2]]],
          {k, kernels}
        ]
      ];

      vgReduce1L2PtSimple[numPoly_, propsRaw_List, sSym_] := Module[{pfT, tot = 0},
        If[TrueQ[numPoly === 0], Return[0]];
        pfT = vgPartialFractionProps[propsRaw];
        Do[
          Module[{pfC = term[[1]], plist = term[[2]], m1 = 0, m2 = 0, a1 = 0, a2 = 0, kSign = 1,
                  d1, d2, subP, drs, val = 0},
            Do[
              Module[{pm = Expand[pr[[1]]], mm = pr[[2]], cq, ck},
                cq = Coefficient[pm, vgQ1Var]; ck = Coefficient[pm, kExt];
                If[cq =!= 0 && ck === 0, m1 = mm; a1++,
                  If[cq =!= 0 && ck =!= 0, m2 = mm; a2++; If[cq * ck > 0, kSign = -1]]
                ]
              ],
              {pr, plist}
            ];
            subP = Expand[numPoly /. {
              Global`vgQ1sq -> d1 + m1^2,
              Global`vgQ1K -> kSign * (d1 - d2 + sSym + m1^2 - m2^2) / 2
            }];
            drs = CoefficientRules[subP, {d1, d2}];
            Do[val += Last[dr] * vgReduceJ1[sSym, m1, m2, a1 - dr[[1, 1]], a2 - dr[[1, 2]]], {dr, drs}];
            tot += pfC * val;
          ],
          {term, pfT}
        ];
        Expand[tot]
      ];

      (* Exact closed-form on-shell 1-loop (m, 0) bubble value & s-derivative at s = m^2 in d = 4 - 2*eps (zero 0/0!) *)
      vgEval1L2PtOnShellValDeriv[numPoly_, propsRaw_List, sSym_, mSym_, mEx_, epsOrdOut_Integer:1] := Module[
        {pfT, wpE = wp + 25, m2N = N[mEx^2, wp + 25], j1Beta, valTot = 0, derTot = 0, tadValSym = 0, tadDerSym = 0},
        If[TrueQ[numPoly === 0], Return[{0, 0}]];
        j1Beta[aM_Integer, a0_Integer, nDer_Integer] :=
          If[aM <= 0, 0,
            N[Normal[Series[
              I * (-1)^(aM + a0) * Pi^(2 - Global`eps) * m2N^(2 - Global`eps - aM - a0 - nDer) *
              (Gamma[aM + a0 + nDer - 2 + Global`eps] * Gamma[4 - 2*Global`eps - aM - 2*a0 - nDer] /
               (Gamma[aM] * Gamma[4 - 2*Global`eps - aM - a0])) *
              (Gamma[a0 + nDer] / Gamma[a0]),
              {Global`eps, 0, epsOrdOut + 2}
            ]], wpE]
          ];
        pfT = vgPartialFractionProps[propsRaw];
        Do[
          Module[{pfC = term[[1]], plist = term[[2]], m1 = 0, m2 = 0, a1 = 0, a2 = 0, kSign = 1,
                  d1, d2, subP, drs},
            Do[
              Module[{pm = Expand[pr[[1]]], mm = pr[[2]], cq, ck},
                cq = Coefficient[pm, vgQ1Var]; ck = Coefficient[pm, kExt];
                If[cq =!= 0 && ck === 0, m1 = mm; a1++,
                  If[cq =!= 0 && ck =!= 0, m2 = mm; a2++; If[cq * ck > 0, kSign = -1]]
                ]
              ],
              {pr, plist}
            ];
            subP = Expand[pfC * (numPoly /. {
              Global`vgQ1sq -> d1 + m1^2,
              Global`vgQ1K -> kSign * (d1 - d2 + sSym + m1^2 - m2^2) / 2
            })];
            drs = CoefficientRules[subP, {d1, d2}];
            Do[
              Module[{p1 = a1 - dr[[1, 1]], p2 = a2 - dr[[1, 2]], cS = Last[dr], aM, a0, cAtM, dcAtM, j0, j1},
                If[TrueQ[cS === 0], Continue[]];
                If[TrueQ[m1 === 0] && TrueQ[m2 === 0], Continue[]];
                If[TrueQ[m1 =!= 0] && TrueQ[m2 === 0], aM = p1; a0 = p2,
                  If[TrueQ[m1 === 0] && TrueQ[m2 =!= 0], aM = p2; a0 = p1,
                    vgFail["Unexpected non-massless pair in vgEval1L2PtOnShellValDeriv: " <> ToString[{m1, m2}]]
                  ]
                ];
                If[aM <= 0, Continue[]];
                If[a0 <= 0,
                  Module[{red = vgReduceJ1[sSym, mSym, 0, aM, a0]},
                    tadValSym += cS * red;
                    tadDerSym += D[cS * red, sSym];
                  ],
                  cAtM = Expand[N[Normal[Series[
                    (((cS /. {Global`vgDim -> 4 - 2*Global`eps, Global`\[Mu] -> vgMuVal}) /. sSym -> m2N) /. Normal[vgMassRulesNum]),
                    {Global`eps, 0, epsOrdOut + 2}]], wpE]];
                  dcAtM = Expand[N[Normal[Series[
                    (((D[cS, sSym] /. {Global`vgDim -> 4 - 2*Global`eps, Global`\[Mu] -> vgMuVal}) /. sSym -> m2N) /. Normal[vgMassRulesNum]),
                    {Global`eps, 0, epsOrdOut + 2}]], wpE]];
                  j0 = j1Beta[aM, a0, 0];
                  j1 = j1Beta[aM, a0, 1];
                  valTot = Expand[valTot + N[Normal[Series[cAtM * j0, {Global`eps, 0, epsOrdOut}]], wp]];
                  derTot = Expand[derTot + N[Normal[Series[dcAtM * j0 + cAtM * j1, {Global`eps, 0, epsOrdOut}]], wp]];
                ]
              ],
              {dr, drs}
            ];
          ],
          {term, pfT}
        ];
        If[tadValSym =!= 0, valTot = Expand[valTot + vgEval1LAnalytic[tadValSym, {sSym -> m2N}, epsOrdOut]]];
        If[tadDerSym =!= 0, derTot = Expand[derTot + vgEval1LAnalytic[tadDerSym, {sSym -> m2N}, epsOrdOut]]];
        {valTot, derTot}
      ];

      (* Complete 2-loop 2-point batch evaluator for a channel {fIn -> fOut} at k^2 = sEx *)
      vgEval2L2PtChannel[fIn_, fOut_, kind_String, sEx_, tag_String, ctSubRules_List,
                         extraExclude_List:{}, needDerivQ_:False] := Module[
        {sSym = Global`vgS2P, momR1, momR2, top2B, top1x1, topCT2,
         f2B, f1x1, fCT2, a2B, a1x1, aCT2, nComp = If[kind === "fermion", 4, 1],
         bareBatches, bareDerivBatches, bareAnalytic, mixAnalytic,
         ct2Vals, ct2DerivVals, bareVals, bareDerivVals, mixVals, mixDerivVals, totVals, totDerivVals,
         projFn, gR = vgMakeGaugeRules[1], kinNumR = {Global`vgS2P -> N[sEx, wp + 15]}},
        ABISS`SP[kExt, kExt] = sSym;
        ABISS`SP[vgQ1Var, vgQ1Var] = Global`vgQ1sq;
        ABISS`SP[vgQ1Var, kExt] = Global`vgQ1K;
        ABISS`SP[vgQ2Var, vgQ2Var] = Global`vgQ2sq;
        ABISS`SP[vgQ2Var, kExt] = Global`vgQ2K;
        ABISS`SP[vgQ1Var, vgQ2Var] = Global`vgQ1Q2;

        momR1 = {
          (x_ /; vgIsHead[x, "FourMomentum"] && Length[x] == 2 && MemberQ[{"Incoming", "Outgoing"}, SymbolName[x[[1]]]]) :> kExt,
          (x_ /; vgIsHead[x, "FourMomentum"] && Length[x] == 2 && SymbolName[x[[1]]] === "Internal" && x[[2]] == 1) :> vgQ1Var
        };
        momR2 = Append[momR1,
          (x_ /; vgIsHead[x, "FourMomentum"] && Length[x] == 2 && SymbolName[x[[1]]] === "Internal" && x[[2]] == 2) :> vgQ2Var
        ];

        SetOptions[FeynArts`InsertFields,
          FeynArts`Model -> loaded["model_stem"],
          FeynArts`GenericModel -> loaded["generic_stem"],
          FeynArts`InsertionLevel -> {FeynArts`Particles},
          FeynArts`Restrictions -> {Global`NoQuarkMixing}];

        top2B = Select[FeynArts`CreateTopologies[2, 1 -> 1, FeynArts`ExcludeTopologies -> {FeynArts`Tadpoles}], vgIs1PIQ];
        Module[{allCT2 = FeynArts`CreateCTTopologies[2, 1 -> 1, FeynArts`ExcludeTopologies -> {FeynArts`Tadpoles, FeynArts`TadpoleCTs}]},
          top1x1 = Select[allCT2, !FreeQ[#, FeynArts`Propagator[FeynArts`Loop[1]]] && FreeQ[#, FeynArts`Vertex[1, _]] && vgIs1PIQ[#] &];
          topCT2 = Select[allCT2, FreeQ[#, FeynArts`Propagator[FeynArts`Loop[_]] | FeynArts`Vertex[1, _]] && vgIs1PIQ[#] &];
        ];

        f2B = If[Length[extraExclude] > 0,
          FeynArts`InsertFields[top2B, {fIn} -> {fOut}, FeynArts`LastSelections -> {FeynArts`V[5]}, FeynArts`ExcludeParticles -> extraExclude],
          FeynArts`InsertFields[top2B, {fIn} -> {fOut}, FeynArts`LastSelections -> {FeynArts`V[5]}]
        ];
        f1x1 = If[Length[extraExclude] > 0,
          FeynArts`InsertFields[top1x1, {fIn} -> {fOut}, FeynArts`ExcludeParticles -> extraExclude],
          FeynArts`InsertFields[top1x1, {fIn} -> {fOut}]
        ];
        fCT2 = FeynArts`InsertFields[topCT2, {fIn} -> {fOut}];

        a2B = ABISS`ExtractAmplitude[FeynArts`CreateFeynAmp[f2B, FeynArts`Truncated -> (kind =!= "fermion"), FeynArts`GaugeRules -> gR]];
        a1x1 = ABISS`ExtractAmplitude[FeynArts`CreateFeynAmp[f1x1, FeynArts`Truncated -> (kind =!= "fermion"), FeynArts`GaugeRules -> gR]];
        aCT2 = ABISS`ExtractAmplitude[FeynArts`CreateFeynAmp[fCT2, FeynArts`Truncated -> (kind =!= "fermion"), FeynArts`GaugeRules -> gR]];

        projFn[amp_, mR_] := Module[{fSub = If[TrueQ[needDerivQ], Normal[vgMassRulesNum], Join[kinNumR, Normal[vgMassRulesNum]]]},
          If[kind === "fermion", vgProjectFermion2Pt[amp, mR, sSym, fSub], {vgProjectBoson2PtT[amp, mR, sSym, fSub]}]
        ];

        (* Tree x CT2 at O(EL^2 GS^2) *)
        vgLog["2L2Pt " <> tag <> " a2B=" <> ToString[Length[a2B]] <> " a1x1=" <> ToString[Length[a1x1]] <> " aCT2=" <> ToString[Length[aCT2]]];
        ct2Vals = Table[0, {nComp}];
        ct2DerivVals = Table[0, {nComp}];
        Do[
          Module[{cs = projFn[item /. vgFAMassToLower, momR1]},
            Do[
              Module[{cSubS, cSub, cMix, dcMix},
                cSubS = Expand[(((cs[[j]] /. {Global`vgDim -> 4 - 2*Global`eps, Global`\[Mu] -> vgMuVal}) /. Normal[vgMassRulesNum]) /. ctSubRules) /. Normal[vgMassRulesNum]];
                cMix = Coefficient[Coefficient[cSubS, Global`EL, 2], Global`GS, 2];
                ct2Vals[[j]] += Expand[N[Normal[Series[cMix /. kinNumR, {Global`eps, 0, 1}]], wp]];
                If[TrueQ[needDerivQ],
                  dcMix = D[cMix, sSym] /. kinNumR;
                  ct2DerivVals[[j]] += Expand[N[Normal[Series[dcMix, {Global`eps, 0, 1}]], wp]];
                ];
              ],
              {j, nComp}
            ];
          ],
          {item, aCT2}
        ];

        (* 1L x 1LCT at O(EL^2 GS^2): project & reduce symbolically FIRST, then substitute 100-digit ctSubRules! *)
        Module[{ctAllHeads, ctGSHeads, ctNoGSRules},
          ctAllHeads = DeleteDuplicates[(If[Head[#] === Symbol, #, Head[#]] &) /@ (First /@ ctSubRules)];
          ctGSHeads = DeleteDuplicates[(If[Head[#] === Symbol, #, Head[#]] &) /@ (First /@ Select[ctSubRules, !FreeQ[Last[#], Global`GS] &])];
          ctNoGSRules = Flatten[Table[{h -> 0, h[___] -> 0}, {h, Complement[ctAllHeads, ctGSHeads]}]];
        mixAnalytic = Table[0, {nComp}];
        mixVals = Table[0, {nComp}];
        mixDerivVals = Table[0, {nComp}];
        Do[
          Module[{ex = (item /. vgFAMassToLower), parts},
            If[TrueQ[ex === 0], Continue[]];
            If[FreeQ[ex, Global`GS],
              If[Length[ctGSHeads] == 0 || FreeQ[ex, Alternatives @@ ctGSHeads], Continue[]];
              ex = ex /. ctNoGSRules;
              If[TrueQ[ex === 0], Continue[]]
            ];
            parts = vgSplitByDenominators[ex, momR1, False];
            Do[
              Module[{props = pt[[1]], cs},
                If[Length[props] == 0, Continue[]];
                cs = projFn[pt[[2]], momR1];
                Do[
                  Module[{cSub, cMix, vd},
                    If[TrueQ[cs[[j]] === 0], Continue[]];
                    cSub = Expand[(cs[[j]] /. ctSubRules) /. Normal[vgMassRulesNum]];
                    cMix = Coefficient[Coefficient[cSub, Global`EL, 2], Global`GS, 2];
                    If[cMix =!= 0,
                      If[TrueQ[needDerivQ],
                        vd = vgEval1L2PtOnShellValDeriv[cMix, props, sSym, Global`mb, Sqrt[sEx], 0];
                        mixVals[[j]] = Expand[mixVals[[j]] + vd[[1]]];
                        mixDerivVals[[j]] = Expand[mixDerivVals[[j]] + vd[[2]]];
                        ,
                        mixAnalytic[[j]] += vgReduce1L2PtSimple[cMix, props, sSym]
                      ]
                    ]
                  ],
                  {j, nComp}
                ];
              ],
              {pt, parts}
            ];
          ],
          {item, a1x1}
        ];
        ];
        If[!TrueQ[needDerivQ],
          mixVals = Table[vgEval1LAnalytic[mixAnalytic[[j]], kinNumR, 1], {j, nComp}];
        ];

        (* 2L Bare O(EL^2 GS^2): partial-fraction distinct-mass duplicate momenta -> canonicalize to 5-prop basis
           -> factorized 1L*1L analytic or batched AMFlow2 (plus exact Euler 2*s*d/ds derivative when needDerivQ === True) *)
        bareBatches = Association @ Table[j -> <||>, {j, nComp}];
        bareDerivBatches = Association @ Table[j -> <||>, {j, nComp}];
        bareAnalytic = Table[0, {nComp}];
        Module[{addToBatch},
          addToBatch[batchAssoc_, j_Integer, mTup_List, tIdx_List, coeff_] := Module[{bb, inner},
            If[TrueQ[coeff === 0], Return[batchAssoc]];
            If[(tIdx[[1]] <= 0 && tIdx[[3]] <= 0 && tIdx[[5]] <= 0) || (tIdx[[2]] <= 0 && tIdx[[4]] <= 0 && tIdx[[5]] <= 0),
              Return[batchAssoc]
            ];
            bb = batchAssoc[j];
            inner = Lookup[bb, Key[mTup], <||>];
            inner[tIdx] = Lookup[inner, Key[tIdx], 0] + coeff;
            bb[mTup] = inner;
            ReplacePart[batchAssoc, j -> bb]
          ];
          Do[
            Module[{ex = (item /. vgFAMassToLower), parts},
              If[TrueQ[ex === 0] || !vgHasCouplingOrderQ[ex, 2, 2], Continue[]];
              parts = vgSplitByDenominators[ex, momR2, False];
              Do[
                Module[{propsRaw = pt[[1]], cs, pfTerms},
                  If[Length[propsRaw] == 0, Continue[]];
                  cs = projFn[pt[[2]], momR2];
                  pfTerms = vgPartialFractionProps[propsRaw];
                  Do[
                    Module[{pfC = pfT[[1]], props = pfT[[2]], shiftR, sProps, mTup, powTup, dS, subSP},
                      shiftR = vgFind2L2PtShift[props[[All, 1]]];
                      sProps = ({Expand[#[[1]] /. shiftR], #[[2]]} &) /@ props;
                      mTup = {0, 0, 0, 0, 0}; powTup = {0, 0, 0, 0, 0};
                      Do[
                        Module[{pm = pr[[1]], mm = pr[[2]], v, idx},
                          v = {Coefficient[pm, vgQ1Var], Coefficient[pm, vgQ2Var], Coefficient[pm, kExt]};
                          idx = Which[
                            v === {1,0,0} || v === {-1,0,0}, 1,
                            v === {0,1,0} || v === {0,-1,0}, 2,
                            v === {1,0,-1} || v === {-1,0,1}, 3,
                            v === {0,1,-1} || v === {0,-1,1}, 4,
                            v === {1,-1,0} || v === {-1,1,0}, 5,
                            True, vgFail["Unexpected canonical 2L 2-pt vector: " <> ToString[v, InputForm]]
                          ];
                          mTup[[idx]] = mm; powTup[[idx]] += 1;
                        ],
                        {pr, sProps}
                      ];
                      (* Express shifted loop dot products in terms of {d1..d5} *)
                      dS = {Global`vgD1, Global`vgD2, Global`vgD3, Global`vgD4, Global`vgD5};
                      Module[{nq1 = vgQ1Var /. shiftR, nq2 = vgQ2Var /. shiftR, spOf},
                        spOf[u_, v_] := Module[{res = Expand[Expand[u * v] /. {
                          vgQ1Var^2 -> dS[[1]] + mTup[[1]]^2,
                          vgQ2Var^2 -> dS[[2]] + mTup[[2]]^2,
                          kExt^2 -> sSym,
                          vgQ1Var * kExt -> (dS[[1]] - dS[[3]] + sSym + mTup[[1]]^2 - mTup[[3]]^2) / 2,
                          vgQ2Var * kExt -> (dS[[2]] - dS[[4]] + sSym + mTup[[2]]^2 - mTup[[4]]^2) / 2,
                          vgQ1Var * vgQ2Var -> (dS[[1]] + dS[[2]] - dS[[5]] + mTup[[1]]^2 + mTup[[2]]^2 - mTup[[5]]^2) / 2
                        }]},
                          If[!FreeQ[res, vgQ1Var | vgQ2Var | kExt],
                            vgFail["spOf leftover momentum: " <> ToString[res, InputForm]]
                          ];
                          res
                        ];
                        subSP = {
                          Global`vgQ1sq -> spOf[nq1, nq1], Global`vgQ2sq -> spOf[nq2, nq2],
                          Global`vgQ1K -> spOf[nq1, kExt], Global`vgQ2K -> spOf[nq2, kExt],
                          Global`vgQ1Q2 -> spOf[nq1, nq2]
                        };
                      ];
                      Do[
                        Module[{cMix = Coefficient[Coefficient[Expand[cs[[j]]], Global`EL, 2], Global`GS, 2], subD, drs},
                          If[cMix === 0, Continue[]];
                          subD = Expand[pfC * (cMix /. subSP)];
                          drs = CoefficientRules[subD, dS];
                          Do[
                            Module[{idxT = Table[powTup[[m]] - dr[[1, m]], {m, 5}], cT = Last[dr]},
                              If[(idxT[[1]] <= 0 && idxT[[3]] <= 0 && idxT[[5]] <= 0) || (idxT[[2]] <= 0 && idxT[[4]] <= 0 && idxT[[5]] <= 0),
                                Continue[]
                              ];
                              If[idxT[[5]] == 0 && !TrueQ[needDerivQ],
                                (* Exact factorized 1L * 1L product (ONLY when D5 power is strictly 0; idxT[[5]] < 0 has (q1-q2)^2 numerator!) *)
                                bareAnalytic[[j]] += cT * vgReduceJ1[sSym, mTup[[1]], mTup[[3]], idxT[[1]], idxT[[3]]] *
                                                     vgReduceJ1[sSym, mTup[[2]], mTup[[4]], idxT[[2]], idxT[[4]]],
                                bareBatches = addToBatch[bareBatches, j, mTup, idxT, cT];
                                If[TrueQ[needDerivQ],
                                  (* Exact Euler homogeneity derivative: 2*s*d/ds I(a) *)
                                  bareDerivBatches = addToBatch[bareDerivBatches, j, mTup, idxT,
                                    Expand[D[cT, sSym] - (idxT[[3]] + idxT[[4]]) / (2 * sSym) * cT]];
                                  If[idxT[[3]] != 0,
                                    bareDerivBatches = addToBatch[bareDerivBatches, j, mTup, idxT + {0, 0, 1, 0, 0},
                                      Expand[-idxT[[3]] * (sSym + mTup[[3]]^2 - mTup[[1]]^2) / (2 * sSym) * cT]];
                                    bareDerivBatches = addToBatch[bareDerivBatches, j, mTup, idxT + {-1, 0, 1, 0, 0},
                                      Expand[idxT[[3]] / (2 * sSym) * cT]];
                                  ];
                                  If[idxT[[4]] != 0,
                                    bareDerivBatches = addToBatch[bareDerivBatches, j, mTup, idxT + {0, 0, 0, 1, 0},
                                      Expand[-idxT[[4]] * (sSym + mTup[[4]]^2 - mTup[[2]]^2) / (2 * sSym) * cT]];
                                    bareDerivBatches = addToBatch[bareDerivBatches, j, mTup, idxT + {0, -1, 0, 1, 0},
                                      Expand[idxT[[4]] / (2 * sSym) * cT]];
                                  ];
                                ];
                              ]
                            ],
                            {dr, drs}
                          ];
                        ],
                        {j, nComp}
                      ];
                    ],
                    {pfT, pfTerms}
                  ];
                ],
                {pt, parts}
              ];
            ],
            {item, a2B}
          ];
        ];

        (* Evaluate all unique 2-loop 2-point families ONCE across all components (value + optional derivative!) *)
        Module[{allMassTargets = <||>, famSols = <||>, sumBatch},
          Do[
            KeyValueMap[
              Function[{mTup, idxMap},
                allMassTargets[mTup] = DeleteDuplicates[Join[Lookup[allMassTargets, Key[mTup], {}], Keys[idxMap]]]
              ],
              bareBatches[j]
            ];
            If[TrueQ[needDerivQ],
              KeyValueMap[
                Function[{mTup, idxMap},
                  allMassTargets[mTup] = DeleteDuplicates[Join[Lookup[allMassTargets, Key[mTup], {}], Keys[idxMap]]]
                ],
                bareDerivBatches[j]
              ];
            ];
            , {j, nComp}
          ];
          KeyValueMap[
            Function[{mTup, targets},
              vgLog["2L2Pt " <> tag <> " AMFlow fam mTup=" <> ToString[mTup] <> " targets=" <> ToString[Length[targets]]];
              Module[{q1A = Global`amfQ1, q2A = Global`amfQ2, kA = Global`amfK, amfProps = {}, sS, numR,
                      mom5, mSpec},
                mom5 = {q1A, q2A, q1A - kA, q2A - kA, q1A - q2A};
                sS = vgValToAMFSym[sEx];
                numR = sS[[2]];
                Do[
                  mSpec = vgMassToAMFSpec[mTup[[m]]];
                  numR = Join[numR, mSpec[[2]]];
                  AppendTo[amfProps, mom5[[m]]^2 - mSpec[[1]]];
                  , {m, 5}
                ];
                numR = DeleteDuplicates[numR];
                famSols[mTup] = vgEvalFamilyAMF[2, {q1A, q2A}, {kA}, amfProps, {kA^2 -> sS[[1]]}, numR, targets,
                  tag <> "_" <> StringTake[Hash[mTup, "SHA256", "HexString"], 8], 4, 0];
              ]
            ],
            allMassTargets
          ];

          sumBatch[bAssoc_, baseVal_] := Module[{sVal = baseVal},
            KeyValueMap[
              Function[{mTup, idxMap},
                Do[
                  Module[{cNum = Expand[N[Normal[Series[
                            ((Lookup[idxMap, Key[tIdx]] /. {Global`vgDim -> 4 - 2*Global`eps, Global`\[Mu] -> vgMuVal}) /. kinNumR) /. Normal[vgMassRulesNum],
                            {Global`eps, 0, 3}]], wp]]},
                    sVal = Expand[sVal + N[Normal[Series[cNum * Lookup[famSols[mTup], Key[tIdx]], {Global`eps, 0, 0}]], wp]];
                  ],
                  {tIdx, Keys[idxMap]}
                ]
              ],
              bAssoc
            ];
            sVal
          ];

          bareVals = Table[sumBatch[bareBatches[j], vgEval1LAnalytic[bareAnalytic[[j]], kinNumR, 0]], {j, nComp}];
          bareDerivVals = If[TrueQ[needDerivQ], Table[sumBatch[bareDerivBatches[j], 0], {j, nComp}], Table[0, {nComp}]];
        ];

        totVals = Table[Expand[bareVals[[j]] + mixVals[[j]] + ct2Vals[[j]]], {j, nComp}];
        totDerivVals = If[TrueQ[needDerivQ], Table[Expand[bareDerivVals[[j]] + mixDerivVals[[j]] + ct2DerivVals[[j]]], {j, nComp}], Table[0, {nComp}]];
        <|
          "bare" -> bareVals, "mix" -> mixVals, "ct2" -> ct2Vals, "total" -> totVals,
          "deriv_bare" -> bareDerivVals, "deriv_mix" -> mixDerivVals, "deriv_ct2" -> ct2DerivVals, "deriv_total" -> totDerivVals
        |>
      ];

      (* Complete 1-loop & 2-loop 3-point vertex V_hat(p3+p4) -> b(p3) bbar(p4) evaluator
         for BOTH off-shell (p3^2 = p4^2 = pExtSq != mb^2 -> Gate 4a) AND on-shell (p3^2 = p4^2 = mb^2 -> Gate 4b)!
         Projects Lorentz+Dirac onto the vector form factor Tr[(slash(p3)+mProj) Gamma^mu (slash(p4)-mProj) gamma_mu]
         (plus chiral P_L check!) in exact d = 4 - 2*eps. *)
      vgEval3PtVertex[vField_, sEx_, pExtSqEx_, ctSubRules_List, need2LQ_:True, tag_String:"vtx", extraExclude_List:{}] := Module[
        {sSym = Global`vgSV, pSqSym = Global`vgPSqV, p34Dot, momR1, momR2, gR = vgMakeGaugeRules[1],
         top0, top1, top1CT, top2B, top1x1, topCT2, f0, f1, f1CT, f2B, f1x1, fCT2,
         a0, a1, a1CT, a2B, a1x1, aCT2, projVtx, kinNumR,
         m00Series, eval1LSet, m10Bare, m01Bare, m10CT, m01CT, m10Ren, m01Ren,
         m11Bare = 0, m11Mix = 0, m11CT2 = 0, m11Ren = 0,
         eval2L3PtBare},
        p34Dot = (sSym - 2 * pSqSym) / 2;
        kinNumR = {sSym -> N[sEx, wp + 30], pSqSym -> N[pExtSqEx, wp + 30]};

        ABISS`SP[p3V, p3V] = pSqSym;
        ABISS`SP[p4V, p4V] = pSqSym;
        ABISS`SP[p3V, p4V] = p34Dot;
        ABISS`SP[vgQ1Var, vgQ1Var] = Global`vgQ1sq;
        ABISS`SP[vgQ2Var, vgQ2Var] = Global`vgQ2sq;
        ABISS`SP[vgQ1Var, vgQ2Var] = Global`vgQ1Q2;
        ABISS`SP[vgQ1Var, p3V] = Global`vgQ1p3;
        ABISS`SP[vgQ1Var, p4V] = Global`vgQ1p4;
        ABISS`SP[vgQ2Var, p3V] = Global`vgQ2p3;
        ABISS`SP[vgQ2Var, p4V] = Global`vgQ2p4;

        momR1 = {
          (x_ /; vgIsHead[x, "FourMomentum"] && Length[x] == 2 && SymbolName[x[[1]]] === "Incoming" && x[[2]] == 1) :> p3V + p4V,
          (x_ /; vgIsHead[x, "FourMomentum"] && Length[x] == 2 && SymbolName[x[[1]]] === "Outgoing" && x[[2]] == 1) :> p3V,
          (x_ /; vgIsHead[x, "FourMomentum"] && Length[x] == 2 && SymbolName[x[[1]]] === "Outgoing" && x[[2]] == 2) :> p4V,
          (x_ /; vgIsHead[x, "FourMomentum"] && Length[x] == 2 && SymbolName[x[[1]]] === "Internal" && x[[2]] == 1) :> vgQ1Var
        };
        momR2 = Append[momR1,
          (x_ /; vgIsHead[x, "FourMomentum"] && Length[x] == 2 && SymbolName[x[[1]]] === "Internal" && x[[2]] == 2) :> vgQ2Var
        ];

        (* Project 3-point vertex V(mu) -> b(p3) bbar(p4) onto Tr[(slash(p3) + mb) Gamma^mu (slash(p4) - mb) gamma_mu PL]
           (chiral P_L projection is non-zero for BOTH A-b-bbar and Z-b-bbar and directly probes dZfL, dSW, dCW, dZAZ!) *)
        projVtx[rawAmp_, mR_] := Module[{ex, ncH, dsH, dmH, cpH, extMu},
          If[TrueQ[rawAmp === 0], Return[0]];
          ex = vgEvalSumsAndColor[(rawAmp /. vgFAMassToLower) /. mR];
          ex = ex /. {
            HoldPattern[Conjugate[p_Symbol /; SymbolName[Unevaluated[p]] === "PolarizationVector"][args__]] :> Global`PolarizationVector[args],
            HoldPattern[Conjugate[z_ /; vgIsHead[z, "PolarizationVector"]]] :> z
          };
          extMu = FirstCase[ex, (z_ /; vgIsHead[z, "PolarizationVector"] && Length[z] == 3) :> z[[3]],
            FeynArts`Index[Global`Lorentz, 1], Infinity];
          ex = ex /. (z_ /; vgIsHead[z, "PolarizationVector"]) :> 1;
          ncH = FeynArts`NonCommutative;
          dsH = Global`DiracSlash;
          dmH = Global`DiracMatrix;
          cpH = Global`ChiralityProjector;
          ex = ex /. (c_ /; vgIsHead[c, "FermionChain"]) :> Module[{args = List @@ c},
            If[Length[args] >= 2 && !FreeQ[First[args], z_ /; vgIsHead[z, "DiracSpinor"]] && !FreeQ[Last[args], z_ /; vgIsHead[z, "DiracSpinor"]],
              args = args[[2 ;; -2]]
            ];
            FeynArts`MatrixTrace[ncH[dsH[p3V] + Global`mb], Sequence @@ args,
              ncH[dsH[p4V] - Global`mb], ncH[dmH[extMu], cpH[-1]]]
          ];
          If[FreeQ[rawAmp, z_ /; vgIsHead[z, "FermionChain"]],
            ex = FeynArts`MatrixTrace[ncH[dsH[p3V] + Global`mb], ex, ncH[dsH[p4V] - Global`mb], ncH[dmH[extMu], cpH[-1]]]
          ];
          Module[{res = vgFinishLorentz[ex, True, Join[kinNumR, Normal[vgMassRulesNum]]]},
            If[!FreeQ[res, z_ /; vgIsHead[z, "DiracSpinor"]],
              vgFail["projVtx leftover DiracSpinor: " <> ToString[Short[res], InputForm]]
            ];
            (* Normalize by 2*s (exact dimensionless vertex projector matching vgProjectFermion2Pt!) *)
            Expand[res / (2 * (sSym /. kinNumR))]
          ]
        ];

        SetOptions[FeynArts`InsertFields,
          FeynArts`Model -> loaded["model_stem"],
          FeynArts`GenericModel -> loaded["generic_stem"],
          FeynArts`InsertionLevel -> {FeynArts`Particles},
          FeynArts`Restrictions -> {Global`NoQuarkMixing}];

        top0 = Select[FeynArts`CreateTopologies[0, 1 -> 2], vgIs1PIQ];
        top1 = Select[FeynArts`CreateTopologies[1, 1 -> 2, FeynArts`ExcludeTopologies -> {FeynArts`Tadpoles, FeynArts`WFCorrections}], vgIs1PIQ];
        top1CT = Select[FeynArts`CreateCTTopologies[1, 1 -> 2, FeynArts`ExcludeTopologies -> {FeynArts`Tadpoles, FeynArts`TadpoleCTs, FeynArts`WFCorrections, FeynArts`WFCorrectionCTs}], vgIs1PIQ];

        f0 = FeynArts`InsertFields[top0, {vField} -> {FeynArts`F[4, {3, 1}], -FeynArts`F[4, {3, 1}]}];
        f1 = If[Length[extraExclude] > 0,
          FeynArts`InsertFields[top1, {vField} -> {FeynArts`F[4, {3, 1}], -FeynArts`F[4, {3, 1}]}, FeynArts`ExcludeParticles -> extraExclude],
          FeynArts`InsertFields[top1, {vField} -> {FeynArts`F[4, {3, 1}], -FeynArts`F[4, {3, 1}]}]
        ];
        f1CT = FeynArts`InsertFields[top1CT, {vField} -> {FeynArts`F[4, {3, 1}], -FeynArts`F[4, {3, 1}]}];

        a0 = ABISS`ExtractAmplitude[FeynArts`CreateFeynAmp[f0, FeynArts`Truncated -> False, FeynArts`GaugeRules -> gR]];
        a1 = ABISS`ExtractAmplitude[FeynArts`CreateFeynAmp[f1, FeynArts`Truncated -> False, FeynArts`GaugeRules -> gR]];
        a1CT = ABISS`ExtractAmplitude[FeynArts`CreateFeynAmp[f1CT, FeynArts`Truncated -> False, FeynArts`GaugeRules -> gR]];

        (* Tree m00 (coefficient of EL^1 GS^0) in exact d = 4 - 2*eps *)
        Module[{t0 = Coefficient[Coefficient[Expand[Total[projVtx[#, momR1] & /@ a0]], Global`EL, 1], Global`GS, 0]},
          m00Series = Expand[N[Normal[Series[((t0 /. Global`vgDim -> 4 - 2*Global`eps) /. kinNumR) /. Normal[vgMassRulesNum], {Global`eps, 0, 2}]], wp]];
        ];

        (* Helper: evaluate a list of 1-loop 3-point diagrams selecting coefficient of EL^pEL * GS^pGS *)
        eval1LSet[ampList_List, pEL_Integer, pGS_Integer, subCTQ_:False, subTag_String:"1l"] := Module[
          {analyticSum = 0, amfBatches = <||>, amfPropsMap = <||>, resNum,
           ctAllHeads, ctGSHeads, ctNoGSRules},
          ctAllHeads = If[subCTQ, DeleteDuplicates[(If[Head[#] === Symbol, #, Head[#]] &) /@ (First /@ ctSubRules)], {}];
          ctGSHeads = If[subCTQ, DeleteDuplicates[(If[Head[#] === Symbol, #, Head[#]] &) /@ (First /@ Select[ctSubRules, !FreeQ[Last[#], Global`GS] &])], {}];
          ctNoGSRules = If[subCTQ, Flatten[Table[{h -> 0, h[___] -> 0}, {h, Complement[ctAllHeads, ctGSHeads]}]], {}];
          Do[
            Module[{ex = (item /. vgFAMassToLower), parts},
              If[TrueQ[ex === 0], Continue[]];
              If[!subCTQ && !vgHasCouplingOrderQ[ex, pEL, pGS], Continue[]];
              If[subCTQ && pGS > 0 && FreeQ[ex, Global`GS],
                If[Length[ctGSHeads] == 0 || FreeQ[ex, Alternatives @@ ctGSHeads], Continue[]];
                ex = ex /. ctNoGSRules;
                If[TrueQ[ex === 0], Continue[]]
              ];
              parts = vgSplitByDenominators[ex, momR1, False];
              Do[
                Module[{props = pt[[1]], num, coeffNum, pfT},
                  If[Length[props] == 0, Continue[]];
                  num = projVtx[pt[[2]], momR1];
                  If[subCTQ, num = Expand[(num /. ctSubRules) /. Normal[vgMassRulesNum]]];
                  coeffNum = Coefficient[Coefficient[Expand[num], Global`EL, pEL], Global`GS, pGS];
                  If[coeffNum === 0, Continue[]];
                  pfT = vgPartialFractionProps[props];
                  Do[
                    Module[{pfC = term[[1]], plist = term[[2]], grouped = <||>, uProps, shift1, qShR, nSh,
                            rV, mV, powV, nP, dSyms, kMomSq},
                      kMomSq[v_] := Module[{c3 = Coefficient[Expand[v], p3V], c4 = Coefficient[Expand[v], p4V]},
                        Expand[c3^2 * pSqSym + c4^2 * pSqSym + 2*c3*c4*p34Dot]
                      ];
                      Do[
                        Module[{pm = Expand[pr[[1]]], mm = pr[[2]], cq, cN, kK},
                          cq = Coefficient[pm, vgQ1Var]; If[cq === 0, Continue[]];
                          cN = Expand[pm / cq]; kK = {cN, Simplify[mm^2]};
                          If[KeyExistsQ[grouped, kK], grouped[kK] = {cN, mm, grouped[kK][[3]] + 1}, grouped[kK] = {cN, mm, 1}];
                        ],
                        {pr, plist}
                      ];
                      uProps = Values[grouped];
                      shift1 = Expand[uProps[[1, 1]] - vgQ1Var];
                      Module[{c3s = Coefficient[shift1, p3V], c4s = Coefficient[shift1, p4V]},
                        qShR = {
                          Global`vgQ1sq -> Global`vgQ1sq - 2*(c3s*Global`vgQ1p3 + c4s*Global`vgQ1p4) + kMomSq[shift1],
                          Global`vgQ1p3 -> Global`vgQ1p3 - (c3s*pSqSym + c4s*p34Dot),
                          Global`vgQ1p4 -> Global`vgQ1p4 - (c3s*p34Dot + c4s*pSqSym)
                        };
                      ];
                      nSh = Expand[coeffNum /. qShR];
                      rV = Table[Expand[uProps[[k, 1]] - vgQ1Var - shift1], {k, Length[uProps]}];
                      mV = uProps[[All, 2]]; powV = uProps[[All, 3]]; nP = Length[uProps];
                      Which[
                        nP == 1,
                          Module[{d1, subP, drs, dot2 = {{pSqSym, p34Dot}, {p34Dot, pSqSym}}, avgP, v = 0},
                            avgP = vgAveragePerpPoly[nSh, {Global`vgQ1p3, Global`vgQ1p4}, dot2, Global`vgQ1sq, Global`vgDim];
                            subP = Expand[avgP /. Global`vgQ1sq -> d1 + mV[[1]]^2];
                            drs = CoefficientRules[subP, {d1}];
                            Do[v += Last[dr] * vgReduceJ1[0, mV[[1]], 0, powV[[1]] - dr[[1, 1]], 0], {dr, drs}];
                            analyticSum += pfC * v;
                          ],
                        nP == 2,
                          Module[{k1 = rV[[2]], k1Sq, cP, vPerps, dotP, qK1 = Global`vgQK1, subQ, avgP, d1, d2, subD, drs, v = 0,
                                  dotExt, pL = {p3V, p4V}, qL = {Global`vgQ1p3, Global`vgQ1p4}, uL = {Global`vgU1, Global`vgU2}},
                            dotExt[a_, b_] := Module[{a3 = Coefficient[Expand[a], p3V], a4 = Coefficient[Expand[a], p4V],
                                                      b3 = Coefficient[Expand[b], p3V], b4 = Coefficient[Expand[b], p4V]},
                              Expand[(a3*b3 + a4*b4)*pSqSym + (a3*b4 + a4*b3)*p34Dot]
                            ];
                            k1Sq = dotExt[k1, k1];
                            cP = Table[Together[dotExt[pL[[i]], k1] / k1Sq], {i, 2}];
                            vPerps = Table[Expand[pL[[i]] - cP[[i]]*k1], {i, 2}];
                            dotP = Table[Together[dotExt[vPerps[[i]], vPerps[[j]]]], {i, 2}, {j, 2}];
                            subQ = Expand[nSh /. Table[qL[[i]] -> cP[[i]]*qK1 + uL[[i]], {i, 2}]];
                            avgP = vgAveragePerpPoly[subQ, uL, dotP, Global`vgQ1sq - qK1^2 / k1Sq, Global`vgDim - 1];
                            subD = Expand[avgP /. {
                              Global`vgQ1sq -> d1 + mV[[1]]^2,
                              qK1 -> (d2 - d1 + mV[[2]]^2 - mV[[1]]^2 - k1Sq) / 2
                            }];
                            drs = CoefficientRules[subD, {d1, d2}];
                            Do[v += Last[dr] * vgReduceJ1[k1Sq, mV[[1]], mV[[2]], powV[[1]] - dr[[1, 1]], powV[[2]] - dr[[1, 2]]], {dr, drs}];
                            analyticSum += pfC * v;
                          ],
                        nP == 3,
                          (* 2 external momenta {p3, p4} -> 3 propagators {D1, D2, D3} span {vgQ1Var^2, vgQ1Var.p3, vgQ1Var.p4} completely! *)
                          Module[{rMat, rInv, d1 = Global`vgD1, d2 = Global`vgD2, d3 = Global`vgD3, qR, qP34, subD, drs, cProps, cKey},
                            rMat = Table[{Coefficient[rV[[i]], p3V], Coefficient[rV[[i]], p4V]}, {i, {2, 3}}];
                            rInv = Together[Inverse[rMat]];
                            qR = {
                              (d2 - d1 + mV[[2]]^2 - mV[[1]]^2 - kMomSq[rV[[2]]]) / 2,
                              (d3 - d1 + mV[[3]]^2 - mV[[1]]^2 - kMomSq[rV[[3]]]) / 2
                            };
                            qP34 = Together[rInv . qR];
                            subD = Expand[nSh /. {Global`vgQ1sq -> d1 + mV[[1]]^2, Global`vgQ1p3 -> qP34[[1]], Global`vgQ1p4 -> qP34[[2]]}];
                            cProps = Table[{Expand[vgQ1Var + rV[[k]]], mV[[k]]}, {k, 3}];
                            cKey = Hash[cProps, "SHA256", "HexString"];
                            drs = CoefficientRules[subD, {d1, d2, d3}];
                            Do[
                              Module[{idxT = {powV[[1]] - dr[[1, 1]], powV[[2]] - dr[[1, 2]], powV[[3]] - dr[[1, 3]]}},
                                If[AnyTrue[idxT, # > 0 &],
                                  amfPropsMap[cKey] = cProps;
                                  If[!KeyExistsQ[amfBatches, cKey], amfBatches[cKey] = <||>];
                                  amfBatches[cKey][idxT] = Lookup[amfBatches[cKey], Key[idxT], 0] + Expand[pfC * Last[dr]];
                                ]
                              ],
                              {dr, drs}
                            ];
                          ],
                        True, vgFail["Unexpected nP in 1L 3-pt vertex: " <> ToString[nP]]
                      ];
                    ],
                    {term, pfT}
                  ];
                ],
                {pt, parts}
              ];
            ],
            {item, ampList}
          ];
          resNum = vgEval1LAnalytic[analyticSum, kinNumR, 1];
          KeyValueMap[
            Function[{cKey, idxMap},
              Module[{cProps = amfPropsMap[cKey], qA = Global`amfQ1, p3A = Global`amfP3, p4A = Global`amfP4,
                      sS, pSqS, amfProps = {}, numR, repR, mSpec, sol},
                sS = vgValToAMFSym[sEx];
                pSqS = vgValToAMFSym[pExtSqEx];
                numR = Join[sS[[2]], pSqS[[2]]];
                Do[
                  mSpec = vgMassToAMFSpec[pr[[2]]];
                  numR = Join[numR, mSpec[[2]]];
                  AppendTo[amfProps, (pr[[1]] /. {vgQ1Var -> qA, p3V -> p3A, p4V -> p4A})^2 - mSpec[[1]]];
                  , {pr, cProps}
                ];
                numR = DeleteDuplicates[numR];
                repR = {p3A^2 -> pSqS[[1]], p4A^2 -> pSqS[[1]], p3A * p4A -> Simplify[(sS[[1]] - 2*pSqS[[1]]) / 2]};
                sol = vgEvalFamilyAMF[1, {qA}, {p3A, p4A}, amfProps, repR, numR, Keys[idxMap], tag <> "_" <> subTag];
                Do[
                  Module[{cNum = Expand[N[Normal[Series[
                            ((idxMap[tIdx] /. {Global`vgDim -> 4 - 2*Global`eps, Global`\[Mu] -> vgMuVal}) /. kinNumR) /. Normal[vgMassRulesNum],
                            {Global`eps, 0, 3}]], wp]]},
                    resNum = Expand[resNum + N[Normal[Series[cNum * sol[tIdx], {Global`eps, 0, 1}]], wp]];
                  ],
                  {tIdx, Keys[idxMap]}
                ];
              ]
            ],
            amfBatches
          ];
          resNum
        ];

        m10Bare = eval1LSet[a1, 3, 0, False, "1l_ew"];
        m01Bare = eval1LSet[a1, 1, 2, False, "1l_qcd"];
        Module[{ct1Sym = ((((Total[(projVtx[# /. vgFAMassToLower, momR1] &) /@ a1CT] /. {Global`vgDim -> 4 - 2*Global`eps, Global`\[Mu] -> vgMuVal}) /. kinNumR) /. Normal[vgMassRulesNum]) /. ctSubRules) /. Normal[vgMassRulesNum]},
          m10CT = Expand[N[Normal[Series[
            Coefficient[Coefficient[Expand[ct1Sym], Global`EL, 3], Global`GS, 0],
            {Global`eps, 0, 1}]], wp]];
          m01CT = Expand[N[Normal[Series[
            Coefficient[Coefficient[Expand[ct1Sym], Global`EL, 1], Global`GS, 2],
            {Global`eps, 0, 1}]], wp]];
        ];
        m10Ren = Expand[m10Bare + m10CT];
        m01Ren = Expand[m01Bare + m01CT];

        If[TrueQ[need2LQ],
          top2B = Select[FeynArts`CreateTopologies[2, 1 -> 2, FeynArts`ExcludeTopologies -> {FeynArts`Tadpoles, FeynArts`WFCorrections}], vgIs1PIQ];
          Module[{allCT2 = FeynArts`CreateCTTopologies[2, 1 -> 2, FeynArts`ExcludeTopologies -> {FeynArts`Tadpoles, FeynArts`TadpoleCTs, FeynArts`WFCorrections, FeynArts`WFCorrectionCTs}]},
            top1x1 = Select[allCT2, !FreeQ[#, FeynArts`Propagator[FeynArts`Loop[1]]] && FreeQ[#, FeynArts`Vertex[1, _]] && vgIs1PIQ[#] &];
            topCT2 = Select[allCT2, FreeQ[#, FeynArts`Propagator[FeynArts`Loop[_]] | FeynArts`Vertex[1, _]] && vgIs1PIQ[#] &];
          ];
          f2B = If[Length[extraExclude] > 0,
            FeynArts`InsertFields[top2B, {vField} -> {FeynArts`F[4, {3, 1}], -FeynArts`F[4, {3, 1}]}, FeynArts`LastSelections -> {FeynArts`V[5]}, FeynArts`ExcludeParticles -> extraExclude],
            FeynArts`InsertFields[top2B, {vField} -> {FeynArts`F[4, {3, 1}], -FeynArts`F[4, {3, 1}]}, FeynArts`LastSelections -> {FeynArts`V[5]}]
          ];
          f1x1 = If[Length[extraExclude] > 0,
            FeynArts`InsertFields[top1x1, {vField} -> {FeynArts`F[4, {3, 1}], -FeynArts`F[4, {3, 1}]}, FeynArts`ExcludeParticles -> extraExclude],
            FeynArts`InsertFields[top1x1, {vField} -> {FeynArts`F[4, {3, 1}], -FeynArts`F[4, {3, 1}]}]
          ];
          fCT2 = FeynArts`InsertFields[topCT2, {vField} -> {FeynArts`F[4, {3, 1}], -FeynArts`F[4, {3, 1}]}];

          a2B = ABISS`ExtractAmplitude[FeynArts`CreateFeynAmp[f2B, FeynArts`Truncated -> False, FeynArts`GaugeRules -> gR]];
          a1x1 = ABISS`ExtractAmplitude[FeynArts`CreateFeynAmp[f1x1, FeynArts`Truncated -> False, FeynArts`GaugeRules -> gR]];
          aCT2 = ABISS`ExtractAmplitude[FeynArts`CreateFeynAmp[fCT2, FeynArts`Truncated -> False, FeynArts`GaugeRules -> gR]];

          (* Tree x CT2 at O(EL^3 GS^2) *)
          vgLog["3PtVtx " <> tag <> " a2B=" <> ToString[Length[a2B]] <> " a1x1=" <> ToString[Length[a1x1]] <> " aCT2=" <> ToString[Length[aCT2]]];
          Module[{ct2Sym = ((((Total[(projVtx[# /. vgFAMassToLower, momR1] &) /@ aCT2] /. {Global`vgDim -> 4 - 2*Global`eps, Global`\[Mu] -> vgMuVal}) /. kinNumR) /. Normal[vgMassRulesNum]) /. ctSubRules) /. Normal[vgMassRulesNum]},
            m11CT2 = Expand[N[Normal[Series[
              Coefficient[Coefficient[Expand[ct2Sym], Global`EL, 3], Global`GS, 2],
              {Global`eps, 0, 0}]], wp]];
          ];

          (* 1L x 1LCT at O(EL^3 GS^2) *)
          m11Mix = eval1LSet[a1x1, 3, 2, True, "1lx1lct"];

          (* 2L Bare at O(EL^3 GS^2): partial-fraction distinct-mass duplicate momenta, canonicalize & merge sub-families
             under exact loop shifts/flips/swap + p3<->p4 symmetry (p3^2 == p4^2), complete minimal super-families to 7 props,
             and batch to AMFlow2! *)
          Module[{vars7 = {Global`vgQ1sq, Global`vgQ2sq, Global`vgQ1Q2, Global`vgQ1p3, Global`vgQ1p4, Global`vgQ2p3, Global`vgQ2p4},
                  d7 = {Global`vgD1, Global`vgD2, Global`vgD3, Global`vgD4, Global`vgD5, Global`vgD6, Global`vgD7},
                  auxCands = {vgQ1Var, vgQ2Var, vgQ1Var - vgQ2Var, vgQ1Var - p3V, vgQ1Var + p4V, vgQ2Var - p3V, vgQ2Var + p4V, vgQ1Var - p3V - p4V, vgQ2Var - p3V - p4V, vgQ1Var + p3V, vgQ2Var + p3V},
                  famBatches = <||>, famPropsMap = <||>, propVec7, expandProp7,
                  normMomPair, normPropList, rawTerms = {}, rawGroups = <||>,
                  spNew, buildSpSub, genCandMaps, superFams = {}, superTerms = <||>},
            expandProp7[mom_, mass_] := Module[{c1, c2, c3, c4},
              c1 = Coefficient[Expand[mom], vgQ1Var]; c2 = Coefficient[Expand[mom], vgQ2Var];
              c3 = Coefficient[Expand[mom], p3V]; c4 = Coefficient[Expand[mom], p4V];
              Expand[
                c1^2*Global`vgQ1sq + c2^2*Global`vgQ2sq + 2*c1*c2*Global`vgQ1Q2 +
                2*c1*c3*Global`vgQ1p3 + 2*c1*c4*Global`vgQ1p4 +
                2*c2*c3*Global`vgQ2p3 + 2*c2*c4*Global`vgQ2p4 +
                (c3^2 + c4^2)*pSqSym + 2*c3*c4*p34Dot - mass^2
              ]
            ];
            propVec7[mom_] := Module[{ex = expandProp7[mom, 0]}, Table[Coefficient[ex, v], {v, vars7}]];
            normMomPair[pm_, mm_] := Module[{ep = Expand[pm], cv, nz, sgn = 1},
              cv = {Coefficient[ep, vgQ1Var], Coefficient[ep, vgQ2Var], Coefficient[ep, p3V], Coefficient[ep, p4V]};
              nz = SelectFirst[cv, (# =!= 0) &, 1];
              If[nz < 0, sgn = -1];
              {Expand[sgn * ep], mm}
            ];
            normPropList[pList_] := Module[{g = <||>},
              Do[
                Module[{np = normMomPair[pr[[1]], pr[[2]]], kK},
                  kK = {np[[1]], Simplify[np[[2]]^2]};
                  If[KeyExistsQ[g, kK], g[kK] = {np[[1]], np[[2]], g[kK][[3]] + 1}, g[kK] = {np[[1]], np[[2]], 1}];
                ],
                {pr, pList}
              ];
              SortBy[Values[g], ToString[{#[[1]], #[[2]]}, InputForm] &]
            ];
            spNew[u_, v_] := Module[{res = Expand[Expand[u * v] /. {
              vgQ1Var^2 -> Global`vgQ1sq, vgQ2Var^2 -> Global`vgQ2sq,
              vgQ1Var * vgQ2Var -> Global`vgQ1Q2,
              vgQ1Var * p3V -> Global`vgQ1p3, vgQ1Var * p4V -> Global`vgQ1p4,
              vgQ2Var * p3V -> Global`vgQ2p3, vgQ2Var * p4V -> Global`vgQ2p4,
              p3V^2 -> pSqSym, p4V^2 -> pSqSym, p3V * p4V -> p34Dot
            }]},
              If[!FreeQ[res, vgQ1Var | vgQ2Var | p3V | p4V],
                vgFail["spNew leftover momentum: " <> ToString[res, InputForm]]
              ];
              res
            ];
            buildSpSub[nq1_, nq2_, np3_, np4_] := {
              Global`vgQ1sq -> spNew[nq1, nq1], Global`vgQ2sq -> spNew[nq2, nq2],
              Global`vgQ1Q2 -> spNew[nq1, nq2],
              Global`vgQ1p3 -> spNew[nq1, np3], Global`vgQ1p4 -> spNew[nq1, np4],
              Global`vgQ2p3 -> spNew[nq2, np3], Global`vgQ2p4 -> spNew[nq2, np4]
            };
            (* Generate exact unimodular loop shifts/flips/swap + p3<->p4 symmetry candidates *)
            genCandMaps[propSet_List] := Module[{s1List, s2List, out = {}, extOpts, qOpts},
              s1List = DeleteDuplicates[Prepend[
                Cases[propSet, {pm_, _} /; Coefficient[pm, vgQ1Var] =!= 0 && Coefficient[pm, vgQ2Var] === 0 :>
                  Expand[pm / Coefficient[pm, vgQ1Var] - vgQ1Var]],
                0]];
              s2List = DeleteDuplicates[Prepend[
                Cases[propSet, {pm_, _} /; Coefficient[pm, vgQ2Var] =!= 0 && Coefficient[pm, vgQ1Var] === 0 :>
                  Expand[pm / Coefficient[pm, vgQ2Var] - vgQ2Var]],
                0]];
              extOpts = {{p3V, p4V}, {p4V, p3V}};
              qOpts = {{vgQ1Var, vgQ2Var}, {vgQ2Var, vgQ1Var}};
              Do[
                Module[{np3 = ext[[1]], np4 = ext[[2]], extSub, qA = qP[[1]], qB = qP[[2]], nq1, nq2},
                  extSub = {p3V -> np3, p4V -> np4};
                  nq1 = Expand[sg1 * qA - (s1 /. extSub)];
                  nq2 = Expand[sg2 * qB - (s2 /. extSub)];
                  AppendTo[out, {nq1, nq2, np3, np4}];
                ],
                {ext, extOpts}, {qP, qOpts}, {s1, s1List}, {s2, s2List}, {sg1, {1, -1}}, {sg2, {1, -1}}
              ];
              out
            ];

            Do[
              Module[{ex = (item /. vgFAMassToLower), parts},
                If[TrueQ[ex === 0] || !vgHasCouplingOrderQ[ex, 3, 2], Continue[]];
                parts = vgSplitByDenominators[ex, momR2, False];
                Do[
                  Module[{propsRaw = pt[[1]], num, cMix, pfTerms},
                    If[Length[propsRaw] == 0, Continue[]];
                    num = projVtx[pt[[2]], momR2];
                    cMix = Coefficient[Coefficient[Expand[num], Global`EL, 3], Global`GS, 2];
                    If[cMix === 0, Continue[]];
                    pfTerms = vgPartialFractionProps[propsRaw];
                    Do[
                      Module[{pfC = pfT[[1]], props = pfT[[2]], uProps, pSet},
                        uProps = normPropList[props];
                        pSet = ({#[[1]], #[[2]]} &) /@ uProps;
                        rawGroups[pSet] = Append[Lookup[rawGroups, Key[pSet], {}], {uProps, Expand[pfC * cMix]}];
                      ],
                      {pfT, pfTerms}
                    ];
                  ],
                  {pt, parts}
                ];
              ],
              {item, a2B}
            ];

            (* Merge smaller/symmetric propagator sets into minimal canonical super-families *)
            Module[{sortedSets = SortBy[Keys[rawGroups], -Length[#] &], mapSet, canonKeyOf},
              mapSet[pSet_List, {nq1_, nq2_, np3_, np4_}] := Module[{mSub = {vgQ1Var -> nq1, vgQ2Var -> nq2, p3V -> np3, p4V -> np4}},
                SortBy[
                  (normMomPair[#[[1]] /. mSub, #[[2]]] &) /@ pSet,
                  ToString[#, InputForm] &
                ]
              ];
              canonKeyOf[pSet_List] := ToString[pSet, InputForm];
              Do[
                Module[{cands = genCandMaps[rawSet], matchedSup = None, matchedMap = None,
                        bestSet = None, bestMap = None, bestStr = ""},
                  (* First check if rawSet embeds into ANY already-accepted super-family *)
                  Do[
                    Module[{sup = superFams[[si]], supSig = ({#[[1]], Simplify[#[[2]]^2]} &) /@ superFams[[si]]},
                      If[Length[rawSet] <= Length[sup],
                        Do[
                          Module[{mapped = mapSet[rawSet, cm], mSig},
                            mSig = ({#[[1]], Simplify[#[[2]]^2]} &) /@ mapped;
                            If[SubsetQ[supSig, mSig],
                              matchedSup = sup; matchedMap = cm; Break[]
                            ]
                          ],
                          {cm, cands}
                        ];
                      ];
                      If[matchedSup =!= None, Break[]]
                    ],
                    {si, Length[superFams]}
                  ];
                  If[matchedSup === None,
                    (* New maximal super-family: pick lexicographically canonical representative *)
                    Do[
                      Module[{mapped = mapSet[rawSet, cm], mStr},
                        mStr = canonKeyOf[mapped];
                        If[bestSet === None || (OrderedQ[{mStr, bestStr}] && mStr =!= bestStr),
                          bestSet = mapped; bestMap = cm; bestStr = mStr;
                        ]
                      ],
                      {cm, cands}
                    ];
                    matchedSup = bestSet;
                    matchedMap = bestMap;
                    AppendTo[superFams, matchedSup];
                    superTerms[matchedSup] = {};
                  ];
                  (* Transform all terms of rawSet into matchedSup coordinates *)
                  Module[{mSub = {vgQ1Var -> matchedMap[[1]], vgQ2Var -> matchedMap[[2]], p3V -> matchedMap[[3]], p4V -> matchedMap[[4]]},
                          sSub = buildSpSub @@ matchedMap},
                    Do[
                      Module[{uP = term[[1]], cE = term[[2]], mappedPows = <||>, newC},
                        Do[
                          Module[{np = normMomPair[pr[[1]] /. mSub, pr[[2]]], kK},
                            kK = {np[[1]], Simplify[np[[2]]^2]};
                            mappedPows[kK] = Lookup[mappedPows, Key[kK], 0] + pr[[3]];
                          ],
                          {pr, uP}
                        ];
                        newC = Expand[cE /. sSub];
                        superTerms[matchedSup] = Append[Lookup[superTerms, Key[matchedSup], {}], {mappedPows, newC}];
                      ],
                      {term, Lookup[rawGroups, Key[rawSet], {}]}
                    ];
                  ];
                ],
                {rawSet, sortedSets}
              ];
            ];

            vgLog["3PtVtx " <> tag <> " rawPropSets=" <> ToString[Length[rawGroups]] <> " -> merged superFams=" <> ToString[Length[superFams]]];

            (* Complete each minimal super-family to 7 linearly independent propagators and decompose *)
            Do[
              Module[{basisProps = sup, curMat, candIdx = 1, linEqs, sol7, fKey, supSigs},
                curMat = propVec7 /@ basisProps[[All, 1]];
                While[Length[basisProps] < 7 && candIdx <= Length[auxCands],
                  Module[{cand = auxCands[[candIdx]], row},
                    candIdx++;
                    row = propVec7[cand];
                    If[MatrixRank[Append[curMat, row]] > Length[curMat],
                      AppendTo[curMat, row];
                      AppendTo[basisProps, {cand, 0}];
                    ]
                  ]
                ];
                If[Length[basisProps] != 7, vgFail["Failed to complete 7-prop 2L 3-pt basis: " <> ToString[sup, InputForm]]];
                linEqs = Table[expandProp7[basisProps[[k, 1]], basisProps[[k, 2]]] == d7[[k]], {k, 7}];
                sol7 = First[Solve[linEqs, vars7]];
                fKey = Hash[basisProps, "SHA256", "HexString"];
                famPropsMap[fKey] = basisProps;
                Module[{fb = Lookup[famBatches, fKey, <||>]},
                  supSigs = ({#[[1]], Simplify[#[[2]]^2]} &) /@ basisProps;
                  Do[
                    Module[{pMap = term[[1]], cE = term[[2]], bPows, subD, drs},
                      bPows = Table[Lookup[pMap, Key[supSigs[[m]]], 0], {m, 7}];
                      subD = Expand[cE /. sol7];
                      drs = CoefficientRules[subD, d7];
                      Do[
                        Module[{idxT = Table[bPows[[m]] - dr[[1, m]], {m, 7}]},
                          If[AnyTrue[idxT, # > 0 &],
                            fb[idxT] = Lookup[fb, Key[idxT], 0] + Last[dr];
                          ]
                        ],
                        {dr, drs}
                      ];
                    ],
                    {term, Lookup[superTerms, Key[sup], {}]}
                  ];
                  famBatches[fKey] = fb;
                ];
              ],
              {sup, superFams}
            ];

            vgLog["3PtVtx " <> tag <> " 2L bare unique families=" <> ToString[Length[famBatches]]];
            Module[{fIdx = 0, nF = Length[famBatches]},
            KeyValueMap[
              Function[{fKey, idxMap},
                fIdx++;
                vgLog["3PtVtx " <> tag <> " AMFlow 2L fam " <> ToString[fIdx] <> "/" <> ToString[nF] <> " targets=" <> ToString[Length[idxMap]]];
                Module[{bProps = famPropsMap[fKey], q1A = Global`amfQ1, q2A = Global`amfQ2, p3A = Global`amfP3, p4A = Global`amfP4,
                        sS, pSqS, amfProps = {}, numR, repR, mSpec, sol},
                  sS = vgValToAMFSym[sEx];
                  pSqS = vgValToAMFSym[pExtSqEx];
                  numR = Join[sS[[2]], pSqS[[2]]];
                  Do[
                    mSpec = vgMassToAMFSpec[pr[[2]]];
                    numR = Join[numR, mSpec[[2]]];
                    AppendTo[amfProps, (pr[[1]] /. {vgQ1Var -> q1A, vgQ2Var -> q2A, p3V -> p3A, p4V -> p4A})^2 - mSpec[[1]]];
                    , {pr, bProps}
                  ];
                  numR = DeleteDuplicates[numR];
                  repR = {p3A^2 -> pSqS[[1]], p4A^2 -> pSqS[[1]], p3A * p4A -> Simplify[(sS[[1]] - 2*pSqS[[1]]) / 2]};
                  sol = vgEvalFamilyAMF[2, {q1A, q2A}, {p3A, p4A}, amfProps, repR, numR, Keys[idxMap],
                    tag <> "_2l_" <> StringTake[fKey, 8], 4, 0];
                  Do[
                    Module[{cNum = Expand[N[Normal[Series[
                              ((Lookup[idxMap, Key[tIdx]] /. {Global`vgDim -> 4 - 2*Global`eps, Global`\[Mu] -> vgMuVal}) /. kinNumR) /. Normal[vgMassRulesNum],
                              {Global`eps, 0, 4}]], wp]]},
                      m11Bare = Expand[m11Bare + N[Normal[Series[cNum * Lookup[sol, Key[tIdx]], {Global`eps, 0, 0}]], wp]];
                    ],
                    {tIdx, Keys[idxMap]}
                  ];
                ]
              ],
              famBatches
            ];
            ];
          ];
          m11Ren = Expand[m11Bare + m11Mix + m11CT2];
        ];

        <|
          "m00" -> m00Series,
          "m10_bare" -> m10Bare, "m10_ct" -> m10CT, "m10_ren" -> m10Ren,
          "m01_bare" -> m01Bare, "m01_ct" -> m01CT, "m01_ren" -> m01Ren,
          "m11_bare" -> m11Bare, "m11_mix" -> m11Mix, "m11_ct2" -> m11CT2, "m11_ren" -> m11Ren
        |>
      ];

      (* Compute off-shell MOM field renormalization dZfL/R^{off}(pOffSq) at 1L (EW+QCD) and 2L mixed O(alpha*alpha_s)
         so that off-shell vertex Green's functions (Gate 4a) have ZERO IR poles anywhere! *)
      vgEvalOffShellFermionMOM[pOffSqEx_] := Module[
        {sSym = Global`vgS2P, momR1, gR = vgMakeGaugeRules[1], kinNumR = {Global`vgS2P -> N[pOffSqEx, wp + 15]},
         top1, top1CT, f1, f1CT, a1, a1CT, bComps = {0, 0, 0, 0}, ct1Comps, cVL, cVR,
         dZbL1Off, dZbR1Off, ctRulesOff1, b2Res, ct2Comps, cVL2, cVR2,
         topCT2Tree, fCT2Tree, aCT2Tree, crossL, crossR, dZbL2Off, dZbR2Off, ctRulesOffFull},
        ABISS`SP[kExt, kExt] = sSym; ABISS`SP[vgQ1Var, vgQ1Var] = Global`vgQ1sq; ABISS`SP[vgQ1Var, kExt] = Global`vgQ1K;
        momR1 = {
          (x_ /; vgIsHead[x, "FourMomentum"] && Length[x] == 2 && MemberQ[{"Incoming", "Outgoing"}, SymbolName[x[[1]]]]) :> kExt,
          (x_ /; vgIsHead[x, "FourMomentum"] && Length[x] == 2 && SymbolName[x[[1]]] === "Internal" && x[[2]] == 1) :> vgQ1Var
        };
        SetOptions[FeynArts`InsertFields,
          FeynArts`Model -> loaded["model_stem"],
          FeynArts`GenericModel -> loaded["generic_stem"],
          FeynArts`InsertionLevel -> {FeynArts`Particles},
          FeynArts`Restrictions -> {Global`NoQuarkMixing}];

        (* 1-loop bare b-quark self-energy at p^2 = pOffSqEx *)
        top1 = FeynArts`CreateTopologies[1, 1 -> 1, FeynArts`ExcludeTopologies -> {FeynArts`Tadpoles}];
        top1CT = FeynArts`CreateCTTopologies[1, 1 -> 1, FeynArts`ExcludeTopologies -> {FeynArts`Tadpoles, FeynArts`TadpoleCTs}];
        f1 = FeynArts`InsertFields[top1, {FeynArts`F[4, {3, 1}]} -> {FeynArts`F[4, {3, 1}]}];
        f1CT = FeynArts`InsertFields[top1CT, {FeynArts`F[4, {3, 1}]} -> {FeynArts`F[4, {3, 1}]}];
        a1 = ABISS`ExtractAmplitude[FeynArts`CreateFeynAmp[f1, FeynArts`GaugeRules -> gR]];
        a1CT = ABISS`ExtractAmplitude[FeynArts`CreateFeynAmp[f1CT, FeynArts`GaugeRules -> gR]];
        ct1Comps = Total[(vgProjectFermion2Pt[#, momR1, sSym] &) /@ a1CT];
        cVL = Simplify[Coefficient[ct1Comps[[1]], Global`dZfL1[4, 3, 3]]]; If[cVL === 0, cVL = I];
        cVR = Simplify[Coefficient[ct1Comps[[2]], Global`dZfR1[4, 3, 3]]]; If[cVR === 0, cVR = I];
        Do[
          Module[{ex = item /. vgFAMassToLower, parts},
            If[TrueQ[ex === 0], Continue[]];
            parts = vgSplitByDenominators[ex, momR1, False];
            Do[
              Module[{props = pt[[1]], cs},
                If[Length[props] == 0, Continue[]];
                cs = vgProjectFermion2Pt[pt[[2]], momR1, sSym];
                Do[bComps[[j]] += vgReduce1L2PtSimple[cs[[j]], props, sSym], {j, 2}];
              ],
              {pt, parts}
            ];
          ],
          {item, a1}
        ];
        dZbL1Off = Expand[-vgEval1LAnalytic[bComps[[1]], kinNumR, 1] / cVL];
        dZbR1Off = Expand[-vgEval1LAnalytic[bComps[[2]], kinNumR, 1] / cVR];

        (* Override ONLY dZfL1/R1[4, 3, 3] with IR-free off-shell MOM values; keep all IR-finite mass & EW CTs from Step 4! *)
        ctRulesOff1 = Join[
          {
            Global`dZfL1[4, 3, 3] -> dZbL1Off,
            Global`dZfR1[4, 3, 3] -> dZbR1Off,
            Global`dZfL1EW[4, 3, 3] -> Expand[Coefficient[dZbL1Off, Global`GS, 0]],
            Global`dZfL1QCD[4, 3, 3] -> Expand[Coefficient[dZbL1Off, Global`GS, 2] * Global`GS^2],
            Global`dZfR1EW[4, 3, 3] -> Expand[Coefficient[dZbR1Off, Global`GS, 0]],
            Global`dZfR1QCD[4, 3, 3] -> Expand[Coefficient[dZbR1Off, Global`GS, 2] * Global`GS^2],
            Global`dZfL2[4, 3, 3] -> 0,
            Global`dZfR2[4, 3, 3] -> 0,
            Global`dZfL2Mix[4, 3, 3] -> 0,
            Global`dZfR2Mix[4, 3, 3] -> 0
          },
          ctRules2L
        ];

        (* 2-loop mixed O(alpha*alpha_s) b-quark self-energy at p^2 = pOffSqEx (with dZfL2/R2 = 0 to solve exact MOM dZfL2/R2!) *)
        topCT2Tree = Select[FeynArts`CreateCTTopologies[2, 1 -> 1, FeynArts`ExcludeTopologies -> {FeynArts`Tadpoles, FeynArts`TadpoleCTs}],
          FreeQ[#, FeynArts`Propagator[FeynArts`Loop[_]] | FeynArts`Vertex[1, _]] && vgIs1PIQ[#] &];
        fCT2Tree = FeynArts`InsertFields[topCT2Tree, {FeynArts`F[4, {3, 1}]} -> {FeynArts`F[4, {3, 1}]}];
        aCT2Tree = ABISS`ExtractAmplitude[FeynArts`CreateFeynAmp[fCT2Tree, FeynArts`GaugeRules -> gR]];
        ct2Comps = Total[(vgProjectFermion2Pt[#, momR1, sSym] &) /@ aCT2Tree];
        cVL2 = Simplify[Coefficient[ct2Comps[[1]], Global`dZfL2[4, 3, 3]]]; If[cVL2 === 0, cVL2 = I];
        cVR2 = Simplify[Coefficient[ct2Comps[[2]], Global`dZfR2[4, 3, 3]]]; If[cVR2 === 0, cVR2 = I];

        b2Res = vgEval2L2PtChannel[FeynArts`F[4, {3, 1}], FeynArts`F[4, {3, 1}], "fermion", pOffSqEx, "offshell_b_se", ctRulesOff1];
        dZbL2Off = Expand[-b2Res["total"][[1]] / cVL2] * Global`EL^2 * Global`GS^2;
        dZbR2Off = Expand[-b2Res["total"][[2]] / cVR2] * Global`EL^2 * Global`GS^2;

        (* Reconstruct full renormalized 2-loop scalar self-energies Sigma_{S,L/R}(p_off^2):
           directly probes m_b * (-1/8 (dZfL1)^2 - 1/8 (dZfR1)^2) at mixed O(alpha * alpha_s) -> catches NC-3! *)
        Module[{cSL2L, cSL2R, cSR2L, cSR2R, dL2C, dR2C, sigSLRen, sigSRRen},
          cSL2L = Simplify[Coefficient[ct2Comps[[3]], Global`dZfL2[4, 3, 3]]] /. Normal[vgMassRulesNum];
          cSL2R = Simplify[Coefficient[ct2Comps[[3]], Global`dZfR2[4, 3, 3]]] /. Normal[vgMassRulesNum];
          cSR2L = Simplify[Coefficient[ct2Comps[[4]], Global`dZfL2[4, 3, 3]]] /. Normal[vgMassRulesNum];
          cSR2R = Simplify[Coefficient[ct2Comps[[4]], Global`dZfR2[4, 3, 3]]] /. Normal[vgMassRulesNum];
          dL2C = Coefficient[Coefficient[Expand[dZbL2Off], Global`EL, 2], Global`GS, 2];
          dR2C = Coefficient[Coefficient[Expand[dZbR2Off], Global`EL, 2], Global`GS, 2];
          sigSLRen = Expand[b2Res["total"][[3]] + cSL2L * dL2C + cSL2R * dR2C];
          sigSRRen = Expand[b2Res["total"][[4]] + cSR2L * dL2C + cSR2R * dR2C];

          ctRulesOffFull = Join[
            {
              Global`dZfL1[4, 3, 3] -> dZbL1Off,
              Global`dZfR1[4, 3, 3] -> dZbR1Off,
              Global`dZfL1EW[4, 3, 3] -> Expand[Coefficient[dZbL1Off, Global`GS, 0]],
              Global`dZfL1QCD[4, 3, 3] -> Expand[Coefficient[dZbL1Off, Global`GS, 2] * Global`GS^2],
              Global`dZfR1EW[4, 3, 3] -> Expand[Coefficient[dZbR1Off, Global`GS, 0]],
              Global`dZfR1QCD[4, 3, 3] -> Expand[Coefficient[dZbR1Off, Global`GS, 2] * Global`GS^2],
              Global`dZfL2[4, 3, 3] -> dZbL2Off,
              Global`dZfR2[4, 3, 3] -> dZbR2Off,
              Global`dZfL2Mix[4, 3, 3] -> dZbL2Off,
              Global`dZfR2Mix[4, 3, 3] -> dZbR2Off
            },
            ctRules2L
          ];
          <|
            "ct_rules" -> ctRulesOffFull,
            "sigma_s_l_ren" -> sigSLRen,
            "sigma_s_r_ren" -> sigSRRen,
            "sigma_s_l_bare" -> b2Res["bare"][[3]],
            "sigma_s_r_bare" -> b2Res["bare"][[4]]
          |>
        ]
      ];

      (* Exact gauge-invariant QED x QCD (V[1], V[5] abelianized C_F Q_b^2) 1L & 2L b-quark renormalization constants
         computed live from SMbgfQCD_CMS_2Loop.mod (either on-shell at p^2 = mb^2 for Gate 4b OR off-shell MOM at pSqEx for Gate 4a).
         Preserves ALL full-SM boson CTs from Step 4A ctRules2L so BGF Ward cancellation on V_hat b bbar is tested live! *)
      vgEvalQEDQCDBQuarkCTs[pSqEx_, onShellQ_] := Module[
        {sSym = Global`vgS2P, momR1, gR = vgMakeGaugeRules[1], mbEx = vgMassRulesExact[Global`mb],
         mbN = vgMassRulesNum[Global`mb], top1, top1CT, topCT2Tree, f1, f1CT, fCT2Tree, a1, a1CT, aCT2Tree,
         ct1Comps, ct2Comps, cVL1, cVR1, cSL1, cVL2, cVR2, cSL2,
         v1OS = {0, 0, 0, 0}, dv1OS = {0, 0, 0, 0}, dMb1OS, dZbL1OS, dZbR1OS,
         ctRulesOS1, b2OS, dMb2OS, dZbL2OS, dZbR2OS,
         b1Off = {0, 0, 0, 0}, dZbL1Off, dZbR1Off, ctRulesOff1, b2Off, dZbL2Off, dZbR2Off,
         kinOffR = {Global`vgS2P -> N[pSqEx, wp + 15]}, solveDiracOS},
        ABISS`SP[kExt, kExt] = sSym; ABISS`SP[vgQ1Var, vgQ1Var] = Global`vgQ1sq; ABISS`SP[vgQ1Var, kExt] = Global`vgQ1K;
        momR1 = {
          (x_ /; vgIsHead[x, "FourMomentum"] && Length[x] == 2 && MemberQ[{"Incoming", "Outgoing"}, SymbolName[x[[1]]]]) :> kExt,
          (x_ /; vgIsHead[x, "FourMomentum"] && Length[x] == 2 && SymbolName[x[[1]]] === "Internal" && x[[2]] == 1) :> vgQ1Var
        };
        solveDiracOS[vals_List, derivs_List, cVL_, cVR_, cSL_] := Module[{vL, vR, sL, sR, dvL, dvR, dsL, dsR, dm, zSum, zDiff},
          vL = Expand[vals[[1]] / cVL]; vR = Expand[vals[[2]] / cVR];
          sL = Expand[vals[[3]] / cSL]; sR = Expand[vals[[4]] / cSL];
          dvL = Expand[derivs[[1]] / cVL]; dvR = Expand[derivs[[2]] / cVR];
          dsL = Expand[derivs[[3]] / cSL]; dsR = Expand[derivs[[4]] / cSL];
          dm = Expand[(mbN/2)*(vL + vR) - (1/2)*(sL + sR)];
          zSum = Expand[-(vL + vR)/2 - mbN^2*(dvL + dvR) + mbN*(dsL + dsR)];
          zDiff = Expand[-(vL - vR)/2 + (sR - sL)/(2*mbN)];
          {dm, Expand[zSum + zDiff], Expand[zSum - zDiff]}
        ];
        SetOptions[FeynArts`InsertFields,
          FeynArts`Model -> loaded["model_stem"],
          FeynArts`GenericModel -> loaded["generic_stem"],
          FeynArts`InsertionLevel -> {FeynArts`Particles},
          FeynArts`Restrictions -> {Global`NoQuarkMixing}];

        top1 = FeynArts`CreateTopologies[1, 1 -> 1, FeynArts`ExcludeTopologies -> {FeynArts`Tadpoles}];
        top1CT = FeynArts`CreateCTTopologies[1, 1 -> 1, FeynArts`ExcludeTopologies -> {FeynArts`Tadpoles, FeynArts`TadpoleCTs}];
        topCT2Tree = Select[FeynArts`CreateCTTopologies[2, 1 -> 1, FeynArts`ExcludeTopologies -> {FeynArts`Tadpoles, FeynArts`TadpoleCTs}],
          FreeQ[#, FeynArts`Propagator[FeynArts`Loop[_]] | FeynArts`Vertex[1, _]] && vgIs1PIQ[#] &];

        f1 = FeynArts`InsertFields[top1, {FeynArts`F[4, {3, 1}]} -> {FeynArts`F[4, {3, 1}]}, FeynArts`ExcludeParticles -> vgQEDQCDExcl];
        f1CT = FeynArts`InsertFields[top1CT, {FeynArts`F[4, {3, 1}]} -> {FeynArts`F[4, {3, 1}]}];
        fCT2Tree = FeynArts`InsertFields[topCT2Tree, {FeynArts`F[4, {3, 1}]} -> {FeynArts`F[4, {3, 1}]}];

        a1 = ABISS`ExtractAmplitude[FeynArts`CreateFeynAmp[f1, FeynArts`GaugeRules -> gR]];
        a1CT = ABISS`ExtractAmplitude[FeynArts`CreateFeynAmp[f1CT, FeynArts`GaugeRules -> gR]];
        aCT2Tree = ABISS`ExtractAmplitude[FeynArts`CreateFeynAmp[fCT2Tree, FeynArts`GaugeRules -> gR]];

        ct1Comps = Total[(vgProjectFermion2Pt[#, momR1, sSym] &) /@ a1CT];
        ct2Comps = Total[(vgProjectFermion2Pt[#, momR1, sSym] &) /@ aCT2Tree];
        cVL1 = Simplify[Coefficient[ct1Comps[[1]], Global`dZfL1[4, 3, 3]]]; If[cVL1 === 0, cVL1 = I];
        cVR1 = Simplify[Coefficient[ct1Comps[[2]], Global`dZfR1[4, 3, 3]]]; If[cVR1 === 0, cVR1 = I];
        cSL1 = Simplify[Coefficient[ct1Comps[[3]], Global`dMf1[4, 3]]]; If[cSL1 === 0, cSL1 = -I];
        cVL2 = Simplify[Coefficient[ct2Comps[[1]], Global`dZfL2[4, 3, 3]]]; If[cVL2 === 0, cVL2 = I];
        cVR2 = Simplify[Coefficient[ct2Comps[[2]], Global`dZfR2[4, 3, 3]]]; If[cVR2 === 0, cVR2 = I];
        cSL2 = Simplify[Coefficient[ct2Comps[[3]], Global`dMf2[4, 3]]]; If[cSL2 === 0, cSL2 = -I];

        (* 1-loop QED+QCD on-shell b-quark mass & WF RCs (exact closed-form Beta, keep through O(eps^1)) *)
        Do[
          Module[{ex = item /. vgFAMassToLower, parts},
            If[TrueQ[ex === 0], Continue[]];
            parts = vgSplitByDenominators[ex, momR1, False];
            Do[
              Module[{props = pt[[1]], cs, vd},
                If[Length[props] == 0, Continue[]];
                cs = vgProjectFermion2Pt[pt[[2]], momR1, sSym, Normal[vgMassRulesNum]];
                Do[
                  vd = vgEval1L2PtOnShellValDeriv[cs[[j]], props, sSym, Global`mb, mbEx, 1];
                  v1OS[[j]] = Expand[v1OS[[j]] + vd[[1]]];
                  dv1OS[[j]] = Expand[dv1OS[[j]] + vd[[2]]];
                  , {j, 4}
                ];
              ],
              {pt, parts}
            ];
          ],
          {item, a1}
        ];
        {dMb1OS, dZbL1OS, dZbR1OS} = solveDiracOS[v1OS, dv1OS, cVL1, cVR1, cSL1];

        ctRulesOS1 = Join[
          {
            Global`dMf1[4, 3] -> dMb1OS,
            Global`dMf1EW[4, 3] -> Expand[Coefficient[dMb1OS, Global`GS, 0]],
            Global`dMf1QCD[4, 3] -> Expand[Coefficient[dMb1OS, Global`GS, 2] * Global`GS^2],
            Global`dZfL1[4, 3, 3] -> dZbL1OS,
            Global`dZfR1[4, 3, 3] -> dZbR1OS,
            Global`dZfL1EW[4, 3, 3] -> Expand[Coefficient[dZbL1OS, Global`GS, 0]],
            Global`dZfL1QCD[4, 3, 3] -> Expand[Coefficient[dZbL1OS, Global`GS, 2] * Global`GS^2],
            Global`dZfR1EW[4, 3, 3] -> Expand[Coefficient[dZbR1OS, Global`GS, 0]],
            Global`dZfR1QCD[4, 3, 3] -> Expand[Coefficient[dZbR1OS, Global`GS, 2] * Global`GS^2],
            Global`dMf2[4, 3] -> 0, Global`dMf2Mix[4, 3] -> 0,
            Global`dZfL2[4, 3, 3] -> 0, Global`dZfR2[4, 3, 3] -> 0,
            Global`dZfL2Mix[4, 3, 3] -> 0, Global`dZfR2Mix[4, 3, 3] -> 0
          },
          ctRules2L
        ];

        (* 2-loop mixed O(alpha * alpha_s) QED x QCD on-shell b-quark mass & WF RCs at s = mb^2 *)
        b2OS = vgEval2L2PtChannel[FeynArts`F[4, {3, 1}], FeynArts`F[4, {3, 1}], "fermion",
          Simplify[mbEx^2], "qedqcd_b_os", ctRulesOS1, vgQEDQCDExcl, True];
        {dMb2OS, dZbL2OS, dZbR2OS} = Map[Expand[# * Global`EL^2 * Global`GS^2] &,
          solveDiracOS[b2OS["total"], b2OS["deriv_total"], cVL2, cVR2, cSL2]];

        If[TrueQ[onShellQ],
          Return[<|
            "ct_rules" -> Join[
              {
                Global`dMf1[4, 3] -> dMb1OS,
                Global`dMf1EW[4, 3] -> Expand[Coefficient[dMb1OS, Global`GS, 0]],
                Global`dMf1QCD[4, 3] -> Expand[Coefficient[dMb1OS, Global`GS, 2] * Global`GS^2],
                Global`dZfL1[4, 3, 3] -> dZbL1OS,
                Global`dZfR1[4, 3, 3] -> dZbR1OS,
                Global`dZfL1EW[4, 3, 3] -> Expand[Coefficient[dZbL1OS, Global`GS, 0]],
                Global`dZfL1QCD[4, 3, 3] -> Expand[Coefficient[dZbL1OS, Global`GS, 2] * Global`GS^2],
                Global`dZfR1EW[4, 3, 3] -> Expand[Coefficient[dZbR1OS, Global`GS, 0]],
                Global`dZfR1QCD[4, 3, 3] -> Expand[Coefficient[dZbR1OS, Global`GS, 2] * Global`GS^2],
                Global`dMf2[4, 3] -> dMb2OS, Global`dMf2Mix[4, 3] -> dMb2OS,
                Global`dZfL2[4, 3, 3] -> dZbL2OS, Global`dZfR2[4, 3, 3] -> dZbR2OS,
                Global`dZfL2Mix[4, 3, 3] -> dZbL2OS, Global`dZfR2Mix[4, 3, 3] -> dZbR2OS
              },
              ctRules2L
            ],
            "dMb2OS" -> dMb2OS, "dZbL2OS" -> dZbL2OS, "dZbR2OS" -> dZbR2OS
          |>]
        ];

        (* Off-shell MOM QED x QCD b-quark WF RCs at s = pSqEx != mb^2 (IR-free!) using IR-free on-shell dMb1OS & dMb2OS *)
        Do[
          Module[{ex = item /. vgFAMassToLower, parts},
            If[TrueQ[ex === 0], Continue[]];
            parts = vgSplitByDenominators[ex, momR1, False];
            Do[
              Module[{props = pt[[1]], cs},
                If[Length[props] == 0, Continue[]];
                cs = vgProjectFermion2Pt[pt[[2]], momR1, sSym];
                Do[b1Off[[j]] += vgReduce1L2PtSimple[cs[[j]], props, sSym], {j, 2}];
              ],
              {pt, parts}
            ];
          ],
          {item, a1}
        ];
        dZbL1Off = Expand[-vgEval1LAnalytic[b1Off[[1]], kinOffR, 1] / cVL1];
        dZbR1Off = Expand[-vgEval1LAnalytic[b1Off[[2]], kinOffR, 1] / cVR1];

        ctRulesOff1 = Join[
          {
            Global`dMf1[4, 3] -> dMb1OS,
            Global`dMf1EW[4, 3] -> Expand[Coefficient[dMb1OS, Global`GS, 0]],
            Global`dMf1QCD[4, 3] -> Expand[Coefficient[dMb1OS, Global`GS, 2] * Global`GS^2],
            Global`dZfL1[4, 3, 3] -> dZbL1Off,
            Global`dZfR1[4, 3, 3] -> dZbR1Off,
            Global`dZfL1EW[4, 3, 3] -> Expand[Coefficient[dZbL1Off, Global`GS, 0]],
            Global`dZfL1QCD[4, 3, 3] -> Expand[Coefficient[dZbL1Off, Global`GS, 2] * Global`GS^2],
            Global`dZfR1EW[4, 3, 3] -> Expand[Coefficient[dZbR1Off, Global`GS, 0]],
            Global`dZfR1QCD[4, 3, 3] -> Expand[Coefficient[dZbR1Off, Global`GS, 2] * Global`GS^2],
            Global`dMf2[4, 3] -> dMb2OS, Global`dMf2Mix[4, 3] -> dMb2OS,
            Global`dZfL2[4, 3, 3] -> 0, Global`dZfR2[4, 3, 3] -> 0,
            Global`dZfL2Mix[4, 3, 3] -> 0, Global`dZfR2Mix[4, 3, 3] -> 0
          },
          ctRules2L
        ];
        b2Off = vgEval2L2PtChannel[FeynArts`F[4, {3, 1}], FeynArts`F[4, {3, 1}], "fermion",
          pSqEx, "qedqcd_b_off", ctRulesOff1, vgQEDQCDExcl, False];
        dZbL2Off = Expand[-b2Off["total"][[1]] / cVL2] * Global`EL^2 * Global`GS^2;
        dZbR2Off = Expand[-b2Off["total"][[2]] / cVR2] * Global`EL^2 * Global`GS^2;
        <|
          "ct_rules" -> Join[
            {
              Global`dMf1[4, 3] -> dMb1OS,
              Global`dMf1EW[4, 3] -> Expand[Coefficient[dMb1OS, Global`GS, 0]],
              Global`dMf1QCD[4, 3] -> Expand[Coefficient[dMb1OS, Global`GS, 2] * Global`GS^2],
              Global`dZfL1[4, 3, 3] -> dZbL1Off,
              Global`dZfR1[4, 3, 3] -> dZbR1Off,
              Global`dZfL1EW[4, 3, 3] -> Expand[Coefficient[dZbL1Off, Global`GS, 0]],
              Global`dZfL1QCD[4, 3, 3] -> Expand[Coefficient[dZbL1Off, Global`GS, 2] * Global`GS^2],
              Global`dZfR1EW[4, 3, 3] -> Expand[Coefficient[dZbR1Off, Global`GS, 0]],
              Global`dZfR1QCD[4, 3, 3] -> Expand[Coefficient[dZbR1Off, Global`GS, 2] * Global`GS^2],
              Global`dMf2[4, 3] -> dMb2OS, Global`dMf2Mix[4, 3] -> dMb2OS,
              Global`dZfL2[4, 3, 3] -> dZbL2Off, Global`dZfR2[4, 3, 3] -> dZbR2Off,
              Global`dZfL2Mix[4, 3, 3] -> dZbL2Off, Global`dZfR2Mix[4, 3, 3] -> dZbR2Off
            },
            ctRules2L
          ],
          "dMb2OS" -> dMb2OS, "dZbL2Off" -> dZbL2Off, "dZbR2Off" -> dZbR2Off
        |>
      ];

      (* --- Sub-mode 4.2a: 2-Loop Mixed O(alpha^2 alpha_s) Zero-IR Pure-UV Verification --- *)
      If[vgMode === "gate4_2loop_a",
        Module[
          {sPropEx = vgParseExpr[Lookup[vgReq, "s_prop_wl", "6561"]],
           pOffSqEx = vgParseExpr[Lookup[vgReq, "p_off_sq_wl", "-100"]],
           vtxSector = Lookup[vgReq, "vertex_sector", "full"],
           vtxExcl, ctRulesVtxOff,
           bosonChannels, propOut = <||>, vtxOut = <||>, allPropOk = True, allVtxOk = True,
           offMomData, ctRulesOff, bScalOut},
          vtxExcl = If[vtxSector === "qed_qcd", vgQEDQCDExcl, {}];
          bosonChannels = {
            {"AA", FeynArts`V[10], FeynArts`V[10]},
            {"AZ", FeynArts`V[10], FeynArts`V[20]},
            {"ZZ", FeynArts`V[20], FeynArts`V[20]},
            {"WW", FeynArts`V[30], FeynArts`V[30]}
          };
          Do[
            Module[{chName = ch[[1]], res, tot, bare, eM2, eM1, bM2, bM1, ok},
              res = vgEval2L2PtChannel[ch[[2]], ch[[3]], "boson", sPropEx, "g4a_prop_" <> chName, ctRules2L];
              tot = res["total"][[1]];
              bare = res["bare"][[1]];
              eM2 = Abs[Coefficient[tot, Global`eps, -2]];
              eM1 = Abs[Coefficient[tot, Global`eps, -1]];
              bM2 = Abs[Coefficient[bare, Global`eps, -2]];
              bM1 = Abs[Coefficient[bare, Global`eps, -1]];
              ok = NumericQ[eM2] && NumericQ[eM1] && TrueQ[eM2 < tol] && TrueQ[eM1 < tol] &&
                   NumericQ[bM1] && TrueQ[Max[bM2, bM1] > 10^(-8)];
              If[!ok, allPropOk = False];
              propOut[chName] = <|
                "s_gev2" -> vgStr[sPropEx],
                "zero_ir_subtraction" -> True,
                "bare_eps_m2" -> vgFormatMag[bM2],
                "bare_eps_m1" -> vgFormatMag[bM1],
                "ren_eps_m2" -> vgFormatMag[eM2],
                "ren_eps_m1" -> vgFormatMag[eM1],
                "ren_eps_0" -> vgFormatMag[Coefficient[tot, Global`eps, 0]],
                "passed" -> ok
              |>;
              vgAddCheck["gate4a_2loop_prop_" <> chName <> "_uv_lt_1e70", ok, propOut[chName]];
            ],
            {ch, bosonChannels}
          ];

          (* Full-SM Off-shell MOM fermion block (directly validates full-SM -1/8 (dZfL1)^2 - 1/8 (dZfR1)^2 -> catches NC-3!) *)
          offMomData = vgEvalOffShellFermionMOM[pOffSqEx];
          ctRulesOff = offMomData["ct_rules"];
          ctRulesVtxOff = If[vtxSector === "qed_qcd",
            vgEvalQEDQCDBQuarkCTs[pOffSqEx, False]["ct_rules"],
            ctRulesOff
          ];

          (* Gate 4a fermion scalar self-energy UV cancellation (directly validates -1/8 (dZfL1)^2 - 1/8 (dZfR1)^2 -> catches NC-3!) *)
          Module[{sL = offMomData["sigma_s_l_ren"], sR = offMomData["sigma_s_r_ren"],
                  bL = offMomData["sigma_s_l_bare"], eM2, eM1, bMax, ok},
            eM2 = Max[Abs[Coefficient[sL, Global`eps, -2]], Abs[Coefficient[sR, Global`eps, -2]]];
            eM1 = Max[Abs[Coefficient[sL, Global`eps, -1]], Abs[Coefficient[sR, Global`eps, -1]]];
            bMax = Max[Abs[Coefficient[bL, Global`eps, -2]], Abs[Coefficient[bL, Global`eps, -1]]];
            ok = NumericQ[eM2] && NumericQ[eM1] && TrueQ[eM2 < tol] && TrueQ[eM1 < tol] &&
                 NumericQ[bMax] && TrueQ[bMax > 10^(-8)];
            bScalOut = <|
              "p_off_sq_gev2" -> vgStr[pOffSqEx],
              "zero_ir_subtraction" -> True,
              "bare_max_pole" -> vgFormatMag[bMax],
              "ren_eps_m2" -> vgFormatMag[eM2],
              "ren_eps_m1" -> vgFormatMag[eM1],
              "passed" -> ok
            |>;
            vgReport["details"]["offshell_b_selfenergy_scalar_2loop"] = bScalOut;
            vgAddCheck["gate4a_2loop_offshell_b_selfenergy_scalar_uv_lt_1e70", ok, bScalOut];
          ];

          Do[
            Module[{vName = vSpec[[1]], vF = vSpec[[2]], vRes, tot, bare, eM2, eM1, bM1, ok},
              vRes = vgEval3PtVertex[vF, sPropEx, pOffSqEx, ctRulesVtxOff, True, "g4a_offvtx_" <> vName, vtxExcl];
              tot = vRes["m11_ren"];
              bare = vRes["m11_bare"];
              eM2 = Abs[Coefficient[tot, Global`eps, -2]];
              eM1 = Abs[Coefficient[tot, Global`eps, -1]];
              bM1 = Max[Abs[Coefficient[bare, Global`eps, -2]], Abs[Coefficient[bare, Global`eps, -1]]];
              ok = NumericQ[eM2] && NumericQ[eM1] && TrueQ[eM2 < tol] && TrueQ[eM1 < tol] &&
                   NumericQ[bM1] && TrueQ[bM1 > 10^(-8)];
              If[!ok, allVtxOk = False];
              vtxOut[vName] = <|
                "s_gev2" -> vgStr[sPropEx],
                "p_off_sq_gev2" -> vgStr[pOffSqEx],
                "vertex_sector" -> vtxSector,
                "zero_ir_subtraction" -> True,
                "bare_max_pole" -> vgFormatMag[bM1],
                "ren_eps_m2" -> vgFormatMag[eM2],
                "ren_eps_m1" -> vgFormatMag[eM1],
                "ren_eps_0" -> vgFormatMag[Coefficient[tot, Global`eps, 0]],
                "passed" -> ok
              |>;
              vgAddCheck["gate4a_2loop_offshell_vertex_" <> vName <> "_uv_lt_1e70", ok, vtxOut[vName]];
            ],
            {vSpec, {{"A_bbbar", FeynArts`V[10]}, {"Z_bbbar", FeynArts`V[20]}}}
          ];

          shaAfter = FileHash[modelPath, "SHA256", "HexString"];
          vgReport["details"]["model_sha256_after"] = shaAfter;
          vgReport["details"]["propagator_block_2loop"] = propOut;
          vgReport["details"]["offshell_vertex_2loop"] = vtxOut;
          vgAddCheck["gate4a_zero_mod_edits_sha256_locked", shaBefore === shaAfter];
          vgFinish[];
        ]
      ];

      (* --- Sub-mode 4.2b: 2-Loop On-Shell Final-State Vertex Block (FNPY Universal IR Operator) --- *)
      If[vgMode === "gate4_2loop_b",
        Module[
          {sOnEx = vgParseExpr[Lookup[vgReq, "s_wl", "6561"]],
           mbEx = vgMassRulesExact[Global`mb], qB = -1/3, sEpsSer, sEpsInv1, sEpsInv2,
           vtxSector = Lookup[vgReq, "vertex_sector", "full"], vtxExcl, ctRulesVtxOn,
           vtxChannels, fnpyOut = <||>},
          vtxExcl = If[vtxSector === "qed_qcd", vgQEDQCDExcl, {}];
          ctRulesVtxOn = If[vtxSector === "qed_qcd",
            vgEvalQEDQCDBQuarkCTs[Simplify[mbEx^2], True]["ct_rules"],
            ctRules2L
          ];
          sEpsSer = N[Normal[Series[(4*Pi*Exp[-EulerGamma])^Global`eps, {Global`eps, 0, 4}]], wp + 15];
          sEpsInv1 = N[Normal[Series[(4*Pi*Exp[-EulerGamma])^(-Global`eps), {Global`eps, 0, 4}]], wp + 15];
          sEpsInv2 = N[Normal[Series[(4*Pi*Exp[-EulerGamma])^(-2*Global`eps), {Global`eps, 0, 4}]], wp + 15];
          vtxChannels = Lookup[vgReq, "vertex_channels", {"A_bbbar", "Z_bbbar"}];

          Do[
            Module[{vF = If[ch === "Z_bbbar", FeynArts`V[20], FeynArts`V[10]],
                    vRes, m00, m10, m01, m11, fnpyRes, l1EWCheck, l1QCDCheck,
                    gammaS, i10, i01, l1EWMax, l1QCDMax, ok},
              vRes = vgEval3PtVertex[vF, sOnEx, Simplify[mbEx^2], ctRulesVtxOn, True, "g4b_onvtx_" <> ch, vtxExcl];
              (* Normalize per loop by (16 Pi^2)^L / S_eps^L to match abelianized FNPY operator convention exactly *)
              m00 = vRes["m00"];
              m10 = Expand[N[Normal[Series[(16*Pi^2) * sEpsInv1 * vRes["m10_ren"], {Global`eps, 0, 1}]], wp]];
              m01 = Expand[N[Normal[Series[(16*Pi^2) * sEpsInv1 * vRes["m01_ren"], {Global`eps, 0, 1}]], wp]];
              m11 = Expand[N[Normal[Series[(16*Pi^2)^2 * sEpsInv2 * vRes["m11_ren"], {Global`eps, 0, 0}]], wp]];

              gammaS = N[vgHeavyQuarkGammaSoft[sOnEx, mbEx, 1], wp];
              i10 = (qB^2 * gammaS) / Global`eps;
              i01 = ((4/3) * gammaS) / Global`eps;
              l1EWCheck = Expand[N[Normal[Series[m10 - i10 * m00, {Global`eps, 0, 0}]], wp]];
              l1QCDCheck = Expand[N[Normal[Series[m01 - i01 * m00, {Global`eps, 0, 0}]], wp]];
              l1EWMax = Max[Abs[Coefficient[l1EWCheck, Global`eps, -2]], Abs[Coefficient[l1EWCheck, Global`eps, -1]]];
              l1QCDMax = Max[Abs[Coefficient[l1QCDCheck, Global`eps, -2]], Abs[Coefficient[l1QCDCheck, Global`eps, -1]]];

              fnpyRes = vgApplyFNPYOperator[m00, m10, m01, m11, sOnEx, mbEx, qB, Global`eps, 1, wp];
              ok = TrueQ[fnpyRes["passed"]] && TrueQ[l1EWMax < tol] && TrueQ[l1QCDMax < tol];

              fnpyOut[ch] = Join[fnpyRes, <|
                "s_gev2" -> vgStr[sOnEx],
                "mQ_gev" -> vgStr[mbEx],
                "qQ" -> vgStr[qB],
                "vertex_sector" -> vtxSector,
                "normalization" -> "S_eps = (4 Pi Exp[-EulerGamma])^eps divided per loop; a_e = EL^2/(16 Pi^2), a_s = GS^2/(16 Pi^2)",
                "one_loop_ew_ir_residual_max" -> vgFormatMag[l1EWMax],
                "one_loop_qcd_ir_residual_max" -> vgFormatMag[l1QCDMax],
                "passed" -> ok
              |>];
              vgAddCheck["gate4b_2loop_onshell_fnpy_" <> ch <> "_poles_lt_1e70", ok, fnpyOut[ch]];
            ],
            {ch, vtxChannels}
          ];

          shaAfter = FileHash[modelPath, "SHA256", "HexString"];
          vgReport["details"]["model_sha256_after"] = shaAfter;
          vgReport["details"]["fnpy_on_shell_vertices"] = fnpyOut;
          vgAddCheck["gate4b_zero_mod_edits_sha256_locked", shaBefore === shaAfter];
          vgFinish[];
        ]
      ];
    ];
  ]
];

(* ---------------------------------------------------------------------------
   GATE 5: Post-Hoc Blind Cross-Check (ONLY runnable after Gates 0-4 pass 100%)
   --------------------------------------------------------------------------- *)
If[vgMode === "gate5",
  Module[
    {precond, newModelPath, oldModelPath, oldParentPath, ctPath,
     loadUniqueMap, newMap, oldMap, hasNonZeroCT2, isHiggsOrScalar, is3V4V,
     newCT2Tot, oldCT2Tot, newHiggsCT2, oldHiggsCT2, new34VCT2, old34VCT2,
     ctRules, shortRules, mwN, mzN, cwN, swN, mbN, mtN, meN,
     overlapKeys, checkedCount = 0, minDigits = 85.0, failedKeys = {}, channelDetails = <||>},
    precond = TrueQ[Lookup[vgReq, "gates_0_to_4_passed", False]];
    If[!precond,
      vgFail["CLEAN-ROOM VIOLATION: Gate 5 cannot run until gates_0_to_4_passed === True!"]
    ];
    newModelPath = Lookup[vgReq, "model_path", ""];
    oldModelPath = Lookup[vgReq, "historical_model_path", Environment["HEP_GATE5_HISTORICAL_MODEL_PATH"]];
    If[!FileExistsQ[newModelPath], vgFail["New model missing: " <> ToString[newModelPath]]];
    If[!StringQ[oldModelPath] || !FileExistsQ[oldModelPath],
      vgFail["Historical model path missing for Gate 5: " <> ToString[oldModelPath]]
    ];
    oldParentPath = Lookup[vgReq, "historical_parent_model_path",
      If[StringContainsQ[oldModelPath, "QCD"], StringReplace[oldModelPath, "QCD" -> ""], ""]];

    loadUniqueMap[paths_List, ctxName_String] := Module[{rawList, gList, canonKey},
      Block[{$Context = ctxName <> "`", $ContextPath = {"System`", ctxName <> "`"}},
        Symbol[ctxName <> "`M$CouplingMatrices"] = {};
        Evaluate[Symbol[ctxName <> "`LoadModel"]][___] := Null;
        Do[If[StringLength[p] > 0 && FileExistsQ[p], Quiet[Get[p]]], {p, paths}];
        rawList = Symbol[ctxName <> "`M$CouplingMatrices"];
      ];
      gList = vgToGlobalSymbols /@ rawList;
      canonKey[eq_] := Module[{lhs = First[eq], args},
        args = List @@ lhs;
        SortBy[
          args /. {
            Global`F[t_, {_}] :> Global`F[t, {Global`vgG}],
            -Global`F[t_, {_}] :> -Global`F[t, {Global`vgG}],
            Global`F[t_, {_, _}] :> Global`F[t, {Global`vgG, Global`vgC}],
            -Global`F[t_, {_, _}] :> -Global`F[t, {Global`vgG, Global`vgC}],
            Global`V[5, {_}] :> Global`V[5, {Global`vgA}]
          },
          ToString[#, InputForm] &
        ]
      ];
      Association @ Table[canonKey[e] -> e, {e, gList}]
    ];

    newMap = loadUniqueMap[{newModelPath}, "Gate5New"];
    oldMap = loadUniqueMap[
      If[StringLength[oldParentPath] > 0 && oldParentPath =!= oldModelPath && FileExistsQ[oldParentPath],
        {oldParentPath, oldModelPath},
        {oldModelPath}
      ],
      "Gate5Old"
    ];

    hasNonZeroCT2[eq_] := Module[{mat = Last[eq]},
      ListQ[mat] && AnyTrue[mat, ListQ[#] && Length[#] >= 3 && !TrueQ[#[[3]] === 0] &]
    ];
    isHiggsOrScalar[eq_] := StringContainsQ[ToString[First[eq], InputForm], "S["];
    is3V4V[eq_] := Module[{lhs = First[eq], s = ToString[First[eq], InputForm]},
      (Length[lhs] == 3 || Length[lhs] == 4) && StringCount[s, "V["] == Length[lhs]
    ];

    newCT2Tot = Count[Values[newMap], _?hasNonZeroCT2];
    oldCT2Tot = Count[Values[oldMap], _?hasNonZeroCT2];
    newHiggsCT2 = Count[Values[newMap], e_ /; isHiggsOrScalar[e] && hasNonZeroCT2[e]];
    oldHiggsCT2 = Count[Values[oldMap], e_ /; isHiggsOrScalar[e] && hasNonZeroCT2[e]];
    new34VCT2 = Count[Values[newMap], e_ /; is3V4V[e] && hasNonZeroCT2[e]];
    old34VCT2 = Count[Values[oldMap], e_ /; is3V4V[e] && hasNonZeroCT2[e]];

    vgReport["details"]["new_model_sha256"] = FileHash[newModelPath, "SHA256", "HexString"];
    vgReport["details"]["old_model_sha256"] = FileHash[oldModelPath, "SHA256", "HexString"];
    If[StringLength[oldParentPath] > 0 && FileExistsQ[oldParentPath],
      vgReport["details"]["old_parent_model_sha256"] = FileHash[oldParentPath, "SHA256", "HexString"]
    ];
    vgReport["details"]["coverage_comparison"] = <|
      "new_total_couplings" -> Length[newMap],
      "old_total_couplings" -> Length[oldMap],
      "new_total_ct2_nonzero" -> newCT2Tot,
      "old_total_ct2_nonzero" -> oldCT2Tot,
      "new_higgs_scalar_ct2_nonzero" -> newHiggsCT2,
      "old_higgs_scalar_ct2_nonzero" -> oldHiggsCT2,
      "new_3v4v_ct2_nonzero" -> new34VCT2,
      "old_3v4v_ct2_nonzero" -> old34VCT2
    |>;

    vgAddCheck["gate5_new_model_covers_higgs_scalar_2loop_ct",
      newHiggsCT2 > oldHiggsCT2 && newHiggsCT2 > 0,
      <|"new_count" -> newHiggsCT2, "old_count" -> oldHiggsCT2|>];
    vgAddCheck["gate5_new_model_covers_3v4v_2loop_ct",
      new34VCT2 > old34VCT2 && new34VCT2 > 0,
      <|"new_count" -> new34VCT2, "old_count" -> old34VCT2|>];

    (* High-precision (>= 70.00 digits) cross-check on overlapping background-field e- e+ -> b bbar (+ t tbar)
       CT1 & CT2 vertices using live 95-digit Step 4A counterterms *)
    ctPath = Lookup[vgReq, "ct_rules_xi1_path", ""];
    If[!FileExistsQ[ctPath], vgFail["Gate 5 requires ct_rules_xi1_path: " <> ToString[ctPath]]];
    ctRules = Module[{raw = Get[ctPath]},
      If[AssociationQ[raw] && KeyExistsQ[raw, "rules_eps"], raw["rules_eps"], raw]
    ];
    mwN = N[455053379865/5662350161 - 10973472751*I/10532049050, 95];
    mzN = N[411412685516/4512982949 - 12685777834*I/10172765829, 95];
    cwN = mwN/mzN; swN = Sqrt[1 - cwN^2];
    mbN = N[209/50, 95]; mtN = N[17269/100, 95]; meN = N[510998/1000000000, 95];

    shortRules = {
      Global`CW -> cwN, Global`SW -> swN, Global`cw -> cwN, Global`sw -> swN,
      Global`MW -> mwN, Global`MZ -> mzN, Global`mw -> mwN, Global`mz -> mzN,
      Global`MW2 -> mwN^2, Global`MZ2 -> mzN^2, Global`MB -> mbN, Global`mb -> mbN,
      Global`MT -> mtN, Global`mt -> mtN, Global`ME -> meN, Global`me -> meN,
      Global`gZlL -> (-1/2 + swN^2)/(cwN*swN), Global`gZlR -> (swN^2)/(cwN*swN),
      Global`gZdL -> (-1/2 + (1/3)*swN^2)/(cwN*swN), Global`gZdR -> ((1/3)*swN^2)/(cwN*swN),
      Global`gZuL -> (1/2 - (2/3)*swN^2)/(cwN*swN), Global`gZuR -> ((-2/3)*swN^2)/(cwN*swN),
      Global`gAl -> 1, Global`gAd -> 1/3, Global`gAu -> -2/3,
      Global`IndexDelta[a_, b_] :> If[a === b, 1, 0],
      Global`CKM[a_, b_] :> If[a === b, 1, 0], Global`CKMC[a_, b_] :> If[a === b, 1, 0],
      Global`AddHC[x_] :> x, Conjugate[x_] :> x,
      Global`SUNT[__] -> 1,
      Global`dZGG1 -> 0, Global`dZgs1 -> 0, Global`dZGG2 -> 0, Global`dZgs2 -> 0
    };

    overlapKeys = {
      {"ee_Ahat", {-Global`F[2, {Global`vgG}], Global`F[2, {Global`vgG}], Global`V[10]}, 1},
      {"ee_Zhat", {-Global`F[2, {Global`vgG}], Global`F[2, {Global`vgG}], Global`V[20]}, 1},
      {"bb_Ahat", {-Global`F[4, {Global`vgG, Global`vgC}], Global`F[4, {Global`vgG, Global`vgC}], Global`V[10]}, 3},
      {"bb_Zhat", {-Global`F[4, {Global`vgG, Global`vgC}], Global`F[4, {Global`vgG, Global`vgC}], Global`V[20]}, 3},
      {"tt_Ahat", {-Global`F[3, {Global`vgG, Global`vgC}], Global`F[3, {Global`vgG, Global`vgC}], Global`V[10]}, 3},
      {"tt_Zhat", {-Global`F[3, {Global`vgG, Global`vgC}], Global`F[3, {Global`vgG, Global`vgC}], Global`V[20]}, 3},
      {"bb_gluon", {-Global`F[4, {Global`vgG, Global`vgC}], Global`F[4, {Global`vgG, Global`vgC}], Global`V[5, {Global`vgA}]}, 3}
    };

    Do[
      Module[{lbl = spec[[1]], ck = SortBy[spec[[2]], ToString[#, InputForm] &], gIdx = spec[[3]],
              nE, oE, nM, oM, chMin = 85.0, chCnt = 0},
        nE = Lookup[newMap, Key[ck], Missing[]];
        oE = Lookup[oldMap, Key[ck], Missing[]];
        If[MissingQ[nE] || MissingQ[oE],
          AppendTo[failedKeys, <|"channel" -> lbl, "error" -> "missing_vertex"|>];
          Continue[]
        ];
        nM = Last[nE]; oM = Last[oE];
        Do[
          If[ListQ[nM[[r]]] && ListQ[oM[[r]]] && Length[nM[[r]]] >= s && Length[oM[[r]]] >= s && !TrueQ[oM[[r, s]] === 0],
            Module[{nv, ov, nSer, oSer, pList, orderTag},
              nv = ((nM[[r, s]] /. {Global`j1 -> gIdx, Global`j2 -> gIdx, Global`o1 -> 1, Global`o2 -> 1, Global`g1 -> 1}) /. ctRules) /. shortRules;
              ov = ((oM[[r, s]] /. {Global`j1 -> gIdx, Global`j2 -> gIdx, Global`o1 -> 1, Global`o2 -> 1, Global`g1 -> 1}) /. ctRules) /. shortRules;
              nv = Expand[nv /. shortRules]; ov = Expand[ov /. shortRules];
              Which[
                s == 2 && lbl === "bb_gluon",
                  nSer = Coefficient[nv, Global`GS, 3]; oSer = Coefficient[ov, Global`GS, 3]; pList = {-1, 0}; orderTag = "CT1_QCD",
                s == 2,
                  nSer = Coefficient[nv, Global`EL, 3]; oSer = Coefficient[ov, Global`EL, 3]; pList = {-1, 0}; orderTag = "CT1_EW",
                True,
                  nSer = Coefficient[Coefficient[nv, Global`EL, 3], Global`GS, 2];
                  oSer = Coefficient[Coefficient[ov, Global`EL, 3], Global`GS, 2];
                  pList = {-2, -1, 0}; orderTag = "CT2_MIX"
              ];
              Do[
                Module[{nc = Coefficient[nSer, Global`eps, p], oc = Coefficient[oSer, Global`eps, p], vgDig},
                  If[NumericQ[nc] && NumericQ[oc] && (Abs[nc] > 10^(-20) || Abs[oc] > 10^(-20)),
                    vgDig = vgMatchedDigits[nc, oc, 95, 85.0];
                    checkedCount++; chCnt++;
                    minDigits = Min[minDigits, vgDig];
                    chMin = Min[chMin, vgDig];
                    If[vgDig < 70.0,
                      AppendTo[failedKeys, <|"channel" -> lbl, "order" -> orderTag, "row" -> r, "eps_pow" -> p, "matched_digits" -> vgDig|>]
                    ]
                  ]
                ],
                {p, pList}
              ];
            ]
          ],
          {r, Min[Length[nM], Length[oM]]}, {s, {2, 3}}
        ];
        channelDetails[lbl] = <|"checked_pole_slots" -> chCnt, "min_matched_digits" -> chMin|>;
      ],
      {spec, overlapKeys}
    ];

    vgReport["details"]["overlapping_channels"] = channelDetails;
    vgReport["details"]["min_matched_digits"] = minDigits;
    vgReport["details"]["checked_pole_slots"] = checkedCount;
    vgAddCheck["gate5_overlapping_ct_ge_70_digits",
      checkedCount > 0 && minDigits >= 70.0 && Length[failedKeys] == 0,
      <|"checked_slots" -> checkedCount, "min_matched_digits" -> minDigits, "failed_samples" -> Take[failedKeys, UpTo[20]]|>];

    vgFinish[];
  ]
];

vgFail["Unsupported verify_gates mode: " <> ToString[vgMode]];
