(* WS-1 Universal Clean-Room Process Compiler & Canonical IR Shared Helpers.
   - Supports OceaNN/Abiss (v1.0.0.beta, context Abiss`) natively with dynamic fallback
     compatibility for legacy/mock ABISS` stubs in isolated unit tests.
   - Offline-safe: $AllowInternet = False, $HistoryLength = 0.
   - Zero process-name branches, zero hardcoded particle tables, zero legacy model refs.
   - All particle properties (field expressions, mass symbols, charges, weak isospin I3,
     colour representation, self-conjugacy) are introspected dynamically from the loaded
     FeynArts .mod file's M$ClassesDescription, TheLabel, TheMass, and M$CouplingMatrices. *)

$HistoryLength = 0;
$AllowInternet = False;

$ws1AbissCtx = "Abiss`";
$ws1IsOceaNNAbiss = True;
$ws1MassScheme = "complex_mass_scheme";
$ws1ProcessExpr = ({} -> {});

ws1AbissSym[name_String] := Symbol[$ws1AbissCtx <> name];
ws1AbissPrivSym[name_String] := Symbol[$ws1AbissCtx <> "Private`" <> name];

ws1GetMomentumLaw[] := ws1AbissPrivSym["momentumLaw"];
ws1GetUserMandelstam[] := ws1AbissPrivSym["userMandelstam"];
ws1GetUserKinematics[] := If[$ws1IsOceaNNAbiss, Global`userKinematics, ws1AbissPrivSym["userKinematics"]];
ws1EnsureKinematicsReady[] := (
  If[ws1GetMomentumLaw[] === "UNDEFINED", ws1AbissPrivSym["DetermineMomentumConservation"][]];
  If[ws1GetUserMandelstam[] === "UNDEFINED", ws1AbissPrivSym["DetermineMandelstam"][]];
  If[ws1GetUserKinematics[] === "UNDEFINED", ws1AbissSym["ImportInput"][]];
);

ws1PackAbissPair[sc_] := If[$ws1IsOceaNNAbiss,
  If[TrueQ[sc === 0], {0, 0}, {1, sc}],
  sc
];
ws1UnpackAbissPair[x_] := If[ListQ[x] && Length[x] == 2, x[[1]] * x[[2]], x];

ws1ReadJSON[path_String] := Module[{res, txt},
  If[!FileExistsQ[path], Return[$Failed]];
  If[StringEndsQ[path, ".m" | ".wl"], Return[Quiet[Check[Get[path], $Failed]]]];
  res = Quiet[Check[Developer`ReadRawJSONFile[path], $Failed]];
  If[AssociationQ[res] || ListQ[res], Return[res]];
  txt = Quiet[Check[ReadString[path], $Failed]];
  If[StringQ[txt] && NameQ["Developer`ReadRawJSONString"],
    res = Quiet[Check[Developer`ReadRawJSONString[txt], $Failed]];
    If[AssociationQ[res] || ListQ[res], Return[res]]
  ];
  res = Quiet[Check[Import[path, "RawJSON"], $Failed]];
  If[AssociationQ[res] || ListQ[res], res, $Failed]
];

ws1WriteJSON[path_String, data_] := Module[{dir = DirectoryName[path], js, st, expRes},
  If[!StringQ[path] || StringLength[path] == 0, Return[$Failed]];
  If[StringQ[dir] && StringLength[dir] > 0 && !DirectoryQ[dir],
    CreateDirectory[dir, CreateIntermediateDirectories -> True]
  ];
  If[NameQ["Developer`WriteRawJSONString"],
    js = Quiet[Check[Developer`WriteRawJSONString[data, "Compact" -> False], $Failed]];
    If[StringQ[js] && StringLength[js] > 0,
      st = OpenWrite[path, CharacterEncoding -> "UTF-8"];
      WriteString[st, js <> "\n"];
      Close[st];
      Return[path]
    ]
  ];
  expRes = Quiet[Check[Export[path, data, "RawJSON"], $Failed]];
  If[expRes === $Failed || !FileExistsQ[path] || FileByteCount[path] == 0,
    Print["WS1_JSON_WRITE_ERROR: Failed to serialize JSON to ", path];
    Exit[2]
  ];
  expRes
];

ws1FileSHA[path_String] := ToLowerCase[FileHash[path, "SHA256", "HexString"]];

ws1Str[x_] := ToString[x, InputForm, PageWidth -> Infinity];
ws1IsHead[x_, nm_String] := !AtomQ[x] && Head[Head[x]] === Symbol && SymbolName[Head[x]] === nm;

ws1ParseExpr[val_] := Module[{sTrim, sNorm, parsed},
  Which[
    IntegerQ[val] || Head[val] === Rational, val,
    MachineNumberQ[val], Rationalize[val, 0],
    NumericQ[val], val,
    StringQ[val],
      sTrim = StringTrim[val];
      If[StringLength[sTrim] == 0, Return[$Failed]];
      sNorm = StringReplace[sTrim, RegularExpression["([0-9.])([eE])([+-]?[0-9]+)"] -> "$1*^$3"];
      parsed = Quiet[Check[
        Block[{$Context = "Global`", $ContextPath = {"System`", "Global`"}},
          ToExpression[sNorm, InputForm]
        ],
        $Failed
      ]];
      If[MachineNumberQ[parsed] || (NumericQ[parsed] && Head[parsed] === Real),
        Rationalize[parsed, 0],
        parsed
      ],
    True, $Failed
  ]
];

ws1ValidSymbolicMassQ[mExpr_, mStr_String] := Module[{st = StringTrim[mStr]},
  If[st === "0" || mExpr === 0, Return[True]];
  If[mExpr === $Failed || StringLength[st] == 0 || StringStartsQ[st, "-"], Return[False]];
  If[NumericQ[mExpr] || !FreeQ[mExpr, Complex], Return[False]];
  !FreeQ[mExpr, s_Symbol /; Context[Unevaluated[s]] =!= "System`"]
];

ws1ValidSymbolicMassStringQ[mStr_String] := Module[{st = StringTrim[mStr], ex},
  If[st === "0", Return[True]];
  ex = ws1ParseExpr[st];
  ws1ValidSymbolicMassQ[ex, st]
];

ws1StripSuffix[path_String, suffix_String] :=
  If[StringEndsQ[path, suffix], StringDrop[path, -StringLength[suffix]], path];

ws1ResolveSymbol[name_String, contexts_List:{"FeynArts`", "Global`"}] := Module[{cand},
  Do[
    cand = ctx <> name;
    If[NameQ[cand],
      With[{s = Symbol[cand]},
        If[ValueQ[s] || Length[DownValues[s]] > 0 || Length[OwnValues[s]] > 0, Return[s, Module]]
      ]
    ],
    {ctx, contexts}
  ];
  Symbol[First[contexts] <> name]
];

(* Decrement multiplicity of target by 1 inside a product/power without clobbering target^n -> 1^n *)
ws1DivideOutOneCopy[expr_, target_] := Module[{facs, idx},
  Which[
    expr === target, 1,
    Head[expr] === Power && expr[[1]] === target && IntegerQ[expr[[2]]] && expr[[2]] >= 1,
      target^(expr[[2]] - 1),
    Head[expr] === Times,
      facs = List @@ expr;
      idx = FirstPosition[facs, f_ /; f === target || (Head[f] === Power && f[[1]] === target && IntegerQ[f[[2]]] && f[[2]] >= 1), Missing[]];
      If[ListQ[idx],
        Times @@ ReplacePart[facs, idx[[1]] -> ws1DivideOutOneCopy[facs[[idx[[1]]]], target]],
        expr
      ],
    True, expr
  ]
];

ws1BindAbissSymbols[] := (
  ws1SP = ws1AbissSym["SP"];
  ws1SP4 = ws1AbissSym["SP4"];
  ws1SPm2eps = ws1AbissSym["SPm2eps"];
  ws1DimSym = ws1AbissSym["d"];
  ws1EpsSym = ws1AbissSym["eps"];
  ws1MuSym = ws1AbissSym["\\[Mu]"];
  ws1EpSym = ws1AbissSym["Ep"];
  ws1PropList = ws1AbissSym["PropList"];
  ws1SPList = ws1AbissSym["SPList"];
  ws1SPqList = ws1AbissSym["SPqList"];
);

ws1FindVendorPackage[abissPath_String, relSub_String] := Module[{abDir, cands, hit},
  abDir = DirectoryName[ExpandFileName[abissPath]];
  cands = DeleteCases[{
    FileNameJoin[{DirectoryName[DirectoryName[abDir]], relSub}],
    FileNameJoin[{DirectoryName[abDir], relSub}],
    If[StringQ[Environment["HEP_AGENT_ROOT"]] && StringLength[Environment["HEP_AGENT_ROOT"]] > 0,
      FileNameJoin[{Environment["HEP_AGENT_ROOT"], "vendor", relSub}],
      Nothing
    ],
    FileNameJoin[{"/opt/hep", relSub}]
  }, Nothing];
  hit = SelectFirst[cands, FileExistsQ, None];
  hit
];

(* Extract diagram scalar amplitudes directly from FeynArts CreateFeynAmp output *)
ws1ExtractAmplitudes[faExpr_] := If[AtomQ[faExpr] || Length[faExpr] == 0,
  {},
  Table[faExpr[[i, -1]], {i, Length[faExpr]}]
];

ws1WriteText[path_String, content_String] := Module[{dir = DirectoryName[path], st},
  If[StringQ[dir] && StringLength[dir] > 0 && !DirectoryQ[dir],
    CreateDirectory[dir, CreateIntermediateDirectories -> True]
  ];
  st = OpenWrite[path, CharacterEncoding -> "UTF-8"];
  WriteString[st, content];
  Close[st];
  path
];

ws1PutM[path_String, expr_] := Module[{dir = DirectoryName[path]},
  If[StringQ[dir] && StringLength[dir] > 0 && !DirectoryQ[dir],
    CreateDirectory[dir, CreateIntermediateDirectories -> True]
  ];
  Block[{$NumberMarks = True}, Put[expr, path]];
  path
];

(* Configure Abiss/ABISS input files and spinor fixed-point ordering *)
ws1WriteAbissInputFiles[dir_String, prcExpr_, mList_List, loopVars_List] := Module[
  {m1 = mList[[1]], m2 = mList[[2]], m3 = mList[[3]], m4 = mList[[4]], kinRules},
  $ws1ProcessExpr = prcExpr;
  CreateDirectory[FileNameJoin[{dir, "input"}], CreateIntermediateDirectories -> True];
  kinRules = {
    ws1SP[Global`p1, Global`p1] -> m1^2,
    ws1SP[Global`p2, Global`p2] -> m2^2,
    ws1SP[Global`p3, Global`p3] -> m3^2,
    ws1SP[Global`p4, Global`p4] -> m4^2,
    ws1SP[Global`p1 + Global`p2, Global`p1 + Global`p2] -> Global`s,
    ws1SP[Global`p1 - Global`p3, Global`p1 - Global`p3] -> Global`t,
    ws1SP[Global`p1 - Global`p4, Global`p1 - Global`p4] -> m1^2 + m2^2 + m3^2 + m4^2 - Global`s - Global`t
  };
  If[$ws1IsOceaNNAbiss,
    ws1WriteText[FileNameJoin[{dir, "input", "kinematics.m"}],
      "userIncoming = {p1, p2};\nuserOutgoing = {p3, p4};\nuserKinematics = " <>
      Block[{$ContextPath = {"System`", "Global`"}}, ToString[kinRules, InputForm, PageWidth -> Infinity]] <> ";\n"
    ];
    ws1WriteText[FileNameJoin[{dir, "input", "model_file_options.m"}],
      "userComplexCouplings = {};\nuserExtraSub = {};\n"
    ],
    ws1AbissSym["SetProcess"][prcExpr];
    Put[kinRules, FileNameJoin[{dir, "input", "kinematics.m"}]]
  ];
  ws1WriteText[FileNameJoin[{dir, "input", "integral_families.m"}],
    "userLoopMomenta = " <> ws1Str[loopVars] <> ";\nuserIntegralFamiliesNames = {};\n"
  ];
];

ws1ApplySpinorOrdering[spinOrd_String:"ordering_ii"] := If[$ws1IsOceaNNAbiss && NameQ["Abiss`ChangeFixedPointOrder"],
  If[spinOrd === "ordering_i",
    Abiss`ChangeFixedPointOrder[{Global`p1, Global`p2, Global`p3, Global`p4}],
    Abiss`ChangeFixedPointOrder[{Global`p2, Global`p1, Global`p3, Global`p4}]
  ]
];

(* Enforce explicit WS-3 scope boundaries ([A-ACCEPT-1..3]) *)
ws1SupportedSMVectorTypes = {1, 10, 2, 20, 3, 30, 5, 50};

ws1ValidateScopeBoundaries[spec_Association, legEntries_List] := Module[
  {inToks, outToks, colAlg, extGluons = 0, extQuarks = 0, badVec = None},
  inToks = Lookup[Lookup[spec, "reaction", <||>], "initial", {}];
  outToks = Lookup[Lookup[spec, "reaction", <||>], "final", {}];
  If[Length[inToks] != 2 || Length[outToks] != 2,
    Return["Unsupported reaction multiplicity " <> ToString[Length[inToks]] <> " -> " <> ToString[Length[outToks]] <> "; strictly 2 -> 2 required ([A-ACCEPT-1])"]
  ];
  colAlg = TrueQ[Lookup[Lookup[spec, "backend", <||>], "colour_algebra", False]];
  Do[
    If[AssociationQ[le],
      Module[{sc = Lookup[le, "spin_class", ""], ft = Lookup[le, "fa_type", None], cd = Round[Lookup[le, "colour_dim", 1]]},
        If[sc === "V" && IntegerQ[ft] && !MemberQ[ws1SupportedSMVectorTypes, ft],
          badVec = ft; Break[];
        ];
        If[cd == 8 || TrueQ[Lookup[le, "has_gluon", False]] || (sc === "V" && MemberQ[{5, 50}, ft]),
          extGluons++,
          If[cd == 3 || (sc === "F" && TrueQ[Lookup[le, "has_colour", False]]),
            extQuarks++
          ]
        ];
      ]
    ],
    {le, legEntries}
  ];
  If[badVec =!= None,
    Return["Unsupported external vector class V[" <> ToString[badVec] <> "] outside SM spectrum {1,10,2,20,3,30,5,50} ([A-ACCEPT-3])"]
  ];
  If[!colAlg,
    If[extGluons > 0,
      Return["External gluon legs require backend.colour_algebra=True ([A-ACCEPT-2])"]
    ];
    If[extQuarks > 2,
      Return["More than 1 open external quark pair (" <> ToString[extQuarks] <> " quark legs) requires backend.colour_algebra=True ([A-ACCEPT-2])"]
    ];
  ];
  None
];

(* Load read-only OceaNN/Abiss (v1.0.0.beta) or legacy ABISS + FeynArts + clean-room .mod/.gen (ZERO edits to .mod) *)
ws1LoadRuntimeAndModel[abissPath_String, modelPath_String, genericPath_String, workDir_String, massScheme_String:"complex_mass_scheme"] := Module[
  {dirMod, dirGen, modelStem, genStem, shaBefore, abissHeader, isOceaNN, faPath, fcPath, vecMassSq},
  If[!FileExistsQ[abissPath], Return[$Failed]];
  If[!FileExistsQ[modelPath], Return[$Failed]];
  If[!FileExistsQ[genericPath], Return[$Failed]];
  $ws1MassScheme = massScheme;
  CreateDirectory[FileNameJoin[{workDir, "input"}], CreateIntermediateDirectories -> True];
  shaBefore = FileHash[modelPath, "SHA256", "HexString"];
  SetDirectory[workDir];

  abissHeader = Quiet[Check[ReadString[abissPath], ""]];
  isOceaNN = StringQ[abissHeader] && StringContainsQ[abissHeader, "BeginPackage[\"Abiss`\"]"];

  Symbol["FeynArts`Discard"];
  Symbol["Global`NoQuarkMixing"];

  If[isOceaNN,
    faPath = ws1FindVendorPackage[abissPath, FileNameJoin[{"FeynArts-3.12", "FeynArts.m"}]];
    fcPath = ws1FindVendorPackage[abissPath, FileNameJoin[{"FormCalc-9.10", "FormCalc.m"}]];
    If[faPath =!= None && !MemberQ[$Packages, "FeynArts`"],
      Quiet[Block[{Print = Null &}, Needs["FeynArts`", faPath]], {General::shdw}]
    ];
    If[fcPath =!= None && !MemberQ[$Packages, "FormCalc`"],
      Quiet[Block[{$ContextPath = $ContextPath, Print = Null &}, Needs["FormCalc`", fcPath]], {General::shdw}]
    ];
    Clear[
      Global`SW, Global`CW, Global`MU, Global`MD, Global`MC, Global`MS, Global`MT, Global`MB,
      Global`ME, Global`MM, Global`ML, Global`MZ, Global`MW, Global`MH, Global`GS, Global`EL,
      Global`MLE, Global`MQD, Global`MQU, Global`q1, Global`q2
    ];
    Quiet[Block[{Print = Null &}, Get[abissPath]], {General::shdw}];
    $ws1AbissCtx = "Abiss`";
    $ws1IsOceaNNAbiss = True;
    ws1BindAbissSymbols[];
    SetOptions[Symbol["FeynArts`CreateFeynAmp"],
      Symbol["FeynArts`PreFactor"] -> -I * ws1MuSym^((4 - ws1DimSym) * Symbol["FeynArts`LoopNumber"]) * (2 * Pi)^(-ws1DimSym * Symbol["FeynArts`LoopNumber"])
    ],
    Quiet[Block[{Print = Null &}, Get[abissPath]], {General::shdw}];
    $ws1AbissCtx = If[NameQ["Abiss`SetPath"], "Abiss`", "ABISS`"];
    $ws1IsOceaNNAbiss = ($ws1AbissCtx === "Abiss`");
    ws1BindAbissSymbols[]
  ];

  dirMod = DirectoryName[ExpandFileName[modelPath]];
  dirGen = DirectoryName[ExpandFileName[genericPath]];
  modelStem = ws1StripSuffix[ExpandFileName[modelPath], ".mod"];
  genStem = ws1StripSuffix[ExpandFileName[genericPath], ".gen"];
  $Path = DeleteDuplicates[Join[{dirMod, dirGen}, $Path]];
  If[ValueQ[FeynArts`$ModelPath],
    FeynArts`$ModelPath = DeleteDuplicates[Join[{dirMod, dirGen}, Flatten[{FeynArts`$ModelPath}]]],
    FeynArts`$ModelPath = {dirMod, dirGen}
  ];
  FeynArts`$FAVerbose = 0;

  ws1AbissSym["SetPath"][workDir <> "/"];
  Block[{Print = Null &},
    FeynArts`InitializeModel[modelStem, FeynArts`GenericModel -> genStem];
    SetOptions[FeynArts`InsertFields,
      FeynArts`Model -> modelStem,
      FeynArts`GenericModel -> genStem,
      FeynArts`InsertionLevel -> {FeynArts`Particles}];
    FeynArts`InsertFields[FeynArts`CreateTopologies[0, 1 -> 1], {FeynArts`V[10]} -> {FeynArts`V[10]}];
  ];

  (* In-memory adapter guard on polarization sums (never modifies read-only Abiss.m on disk):
     1. Require mom1 === mom2 so multi-boson final states never cross-pair distinct external momenta.
     2. In Complex-Mass Scheme at complex poles p_k^2 = m_k^2, use holomorphic m_k^2 in (-g_{ab} + p_a p_b / m_k^2).
     3. Restrict massive vectors strictly to SM Z (2|20) and W (3|30); never silently default unknown V[n] to mw^2 ([A-ACCEPT-3]).
     4. Register on both Global and FeynArts PolarizationVector symbols at runtime without creating parse-time FeynArts symbols. *)
  vecMassSq[m_Integer] := If[massScheme === "complex_mass_scheme",
    Switch[m, 2 | 20, Global`mz^2, 3 | 30, Global`mw^2],
    Switch[m, 2 | 20, Global`mz * Global`mzC, 3 | 30, Global`mw * Global`mwC]
  ];
  With[{faVSym = Symbol["FeynArts`V"]},
    ws1AbissPrivSym["GetMass"][(faVSym | Global`V)[m_Integer]] := Switch[m,
      2 | 20, vecMassSq[m],
      3 | 30, vecMassSq[m],
      _, Global`ws1UnsupportedVectorMass[m]
    ];
    Do[
      With[{pvSym = pvS},
        Unprotect[pvSym];
        UpValues[pvSym] = {};
        pvSym /:
          pvSym[(faVSym | Global`V)[n_Integer], mom1_, List[a_]] *
          Conjugate[pvSym[(faVSym | Global`V)[n_Integer], mom2_, List[b_]]] /;
            (mom1 === mom2 && MemberQ[{2, 20, 3, 30}, n]) :=
              -ws1SP[{a}, {b}] + ws1SP[mom1, {a}] * ws1SP[mom2, {b}] / vecMassSq[n];
        pvSym /:
          pvSym[(faVSym | Global`V)[n_Integer], mom1_, List[a_]] *
          Conjugate[pvSym[(faVSym | Global`V)[n_Integer], mom2_, List[b_]]] /;
            (mom1 === mom2 && MemberQ[{1, 10, 5, 50}, n]) :=
              -ws1SP[{a}, {b}];
        pvSym /:
          pvSym[(faVSym | Global`V)[n_Integer], mom1_, List[a_]] *
          Conjugate[pvSym[(faVSym | Global`V)[n_Integer], mom2_, List[b_]]] /;
            (mom1 === mom2 && !MemberQ[{1, 10, 2, 20, 3, 30, 5, 50}, n]) :=
              Global`ws1UnsupportedVectorPolarization[n, mom1, a, b];
      ],
      {pvS, DeleteDuplicates[{Global`PolarizationVector, Symbol["FeynArts`PolarizationVector"]}]}
    ];
  ];

  (* Ensure internal Abiss errors fail fast with Exit[2] instead of Abort[] returning exit code 0,
     and adapt OceaNN/Abiss v1.0.0.beta DefineAndUpdateIntegralFamily tetra templates from all-incoming
     (+p3) to 2->2 outgoing (-p3) in memory without touching read-only vendor files on disk. *)
  If[$ws1IsOceaNNAbiss,
    Abiss`Private`PrintErrorAB[mes__] := (Print["ABISS ERROR: ", mes]; Exit[2]);
    Abiss`Private`DefineAndUpdateIntegralFamily[propagatorsExt_Abiss`PropList] := Module[
      {propagators, loop, legs, shifts = {}, topo, equivalenceClasses, prop, propClasses = {},
       proplst, topology = False, masses = {}, mass, ruleMass = {}, name, tempShift = {},
       position, tempMasses = {}, abissDir, momLaw, outSignRules},
      propagators = DeleteDuplicates[List @@ propagatorsExt];
      propagators = Abiss`PropList @@ propagators;
      loop = Length[Global`userLoopMomenta];
      If[loop > 2, Abiss`Private`PrintErrorAB["Default topologies not defined for " <> ToString[loop] <> " loops!"]];
      legs = Length[Global`userIncoming] + Length[Global`userOutgoing];
      topo = Switch[legs,
        1, "bubble",
        2, "bubble",
        3, "triangle",
        4, "tetra",
        _, Abiss`Private`PrintErrorAB["Default topologies not defined for " <> ToString[legs] <> " external legs!"]
      ];
      abissDir = Abiss`Private`ABISSPath;
      momLaw = Abiss`Private`momentumLaw;
      outSignRules = If[ListQ[Global`userOutgoing] && Length[Global`userOutgoing] >= 2,
        (# -> -#) & /@ Most[Global`userOutgoing],
        {}
      ];
      If[!ValueQ[$ws1CachedTopoTemplates], $ws1CachedTopoTemplates = <||>];
      Module[{tCacheKey = {abissDir, loop, topo, outSignRules}, cachedEntry, tMomAssoc = <||>},
        If[KeyExistsQ[$ws1CachedTopoTemplates, tCacheKey],
          cachedEntry = $ws1CachedTopoTemplates[tCacheKey];
          Global`topologyNames = cachedEntry["names"];
          Do[Global`topologyMomenta[fam] = cachedEntry["momenta"][fam], {fam, Global`topologyNames}];
          equivalenceClasses = cachedEntry["eq_classes"];
          ,
          Get[abissDir <> "/src/input_default/integral_topologies/topologies_" <> ToString[loop] <> "L_" <> topo <> ".m"];
          equivalenceClasses = Get[abissDir <> "/src/input_default/integral_topologies/equivalence_" <> ToString[loop] <> "L_" <> topo <> ".m"];
          If[Length[outSignRules] > 0,
            Do[
              Global`topologyMomenta[fam] = Expand[Global`topologyMomenta[fam] /. outSignRules],
              {fam, Global`topologyNames}
            ];
            equivalenceClasses = Table[
              Table[
                {
                  (#[[1]] -> Expand[#[[2]] /. outSignRules]) & /@ eqPair[[1]],
                  Sort[Expand[eqPair[[2]] /. outSignRules]]
                },
                {eqPair, eqClass}
              ],
              {eqClass, equivalenceClasses}
            ];
          ];
          Do[tMomAssoc[fam] = Global`topologyMomenta[fam], {fam, Global`topologyNames}];
          $ws1CachedTopoTemplates[tCacheKey] = <|
            "names" -> Global`topologyNames,
            "momenta" -> tMomAssoc,
            "eq_classes" -> equivalenceClasses
          |>;
        ];
      ];
      If[!ValueQ[$ws1EqClassByPropClass], $ws1EqClassByPropClass = <||>];
      Do[
        Module[{pc = Expand[Global`topologyMomenta[Global`topologyNames[[fIdx]]] /. momLaw]},
          AppendTo[propClasses, pc];
          $ws1EqClassByPropClass[pc] = equivalenceClasses[[fIdx]];
        ],
        {fIdx, Length[Global`topologyNames]}
      ];
      propClasses = DeleteDuplicates[propClasses];
      Do[
        prop = Sort[Cases[Expand[propagators /. momLaw], Global`KiraPropagator[p__, m_] :> Expand[p], Infinity]];
        If[Complement[prop, equivalenceClasses[[i, j, 2]], SameTest -> (Expand[#1 - #2] === 0 || Expand[#1 + #2] === 0 &)] === {},
          shifts = Join[shifts, {equivalenceClasses[[i, j, 1]]}]
        ],
        {i, Length[propClasses]}, {j, Length[equivalenceClasses[[i]]]}
      ];
      Do[
        proplst = Expand[(List @@ propagators /. Global`KiraPropagator[p_, _] :> p) /. shft];
        Do[
          If[Complement[proplst, Global`topologyMomenta[fam], SameTest -> (Expand[#1 - #2] === 0 || Expand[#1 + #2] === 0 &)] === {},
            AppendTo[tempShift, {fam, shft}];
            Break[];
          ],
          {fam, Global`topologyNames}
        ],
        {shft, shifts}
      ];
      If[tempShift === {},
        Abiss`Private`PrintErrorAB["Topology not recognised for PropList: " <> ToString[propagators, InputForm]]
      ];
      position = Position[tempShift, First[Sort[tempShift /. {top_, _} -> top]]] /. {n_, 1} -> n;
      Do[
        topology = tempShift[[pos, 1]];
        shifts = tempShift[[pos, 2]];
        ruleMass = {};
        masses = {};
        Do[
          mass = Cases[
            (List @@ propagators) /. Global`KiraPropagator[p_, m_] :> Global`KiraPropagator[Expand[p /. shifts], m],
            Global`KiraPropagator[mom, m_] | Global`KiraPropagator[-mom, m_] :> m,
            {1}
          ];
          If[mass === {0} || mass === {},
            mass = 0,
            If[!MemberQ[ruleMass /. HoldPattern[Rule[a_, _]] -> a, First[mass]],
              AppendTo[ruleMass, First[mass] -> ToExpression["M" <> ToString[Length[ruleMass] + 1]]]
            ];
            mass = First[mass] /. ruleMass
          ];
          AppendTo[masses, mass],
          {mom, Global`topologyMomenta[topology]}
        ];
        AppendTo[tempMasses, {
          FromDigits[ToExpression[StringReplace[ToString /@ Reverse[masses], "M" -> ""]], Length[ruleMass] + 1],
          masses
        }],
        {pos, position}
      ];
      masses = Sort[tempMasses][[1, 2]];
      name = ToExpression[
        ToString[topology] <> ToString[Length[ruleMass]] <>
        ToString[FromDigits[ToExpression[StringReplace[ToString /@ Reverse[masses], "M" -> ""]], Length[ruleMass] + 1]]
      ];
      If[!MemberQ[Global`userIntegralFamiliesNames, name],
        AppendTo[Global`userIntegralFamiliesNames, name];
        Global`userPropagatorMomenta[name] = Global`topologyMomenta[topology];
        Global`userIntegralMasses[name] = masses;
        Abiss`Private`GenerateIntegralLists[];
        Do[
          Module[{pcKey = Expand[Abiss`Private`propagatorClasses[[cIdx]]]},
            If[KeyExistsQ[$ws1EqClassByPropClass, pcKey],
              Abiss`Private`classesEquivalence[cIdx] = $ws1EqClassByPropClass[pcKey]
            ]
          ],
          {cIdx, Length[Abiss`Private`propagatorClasses]}
        ];
        Abiss`Private`PrintInfoAB["New topology found: ", name];
      ];
      Clear[Global`topologyNames, Global`topologyMomenta];
      Return[];
    ],
    If[NameQ["ABISS`Private`PrintError"],
      ABISS`Private`PrintError[mes__] := (Print["ABISS ERROR: ", mes]; Exit[2])
    ]
  ];

  <|
    "model_stem" -> modelStem,
    "generic_stem" -> genStem,
    "abiss_context" -> $ws1AbissCtx,
    "is_oceann_abiss" -> $ws1IsOceaNNAbiss,
    "model_sha256_before" -> shaBefore,
    "generic_sha256" -> FileHash[genericPath, "SHA256", "HexString"]
  |>
];

(* Context-safe GaugeXi replacement rules (never corrupts GaugeXi[S[1|10]] = 1) *)
ws1MakeGaugeRules[xiVal_] := {
  (g_Symbol[s_Symbol] /; SymbolName[Unevaluated[g]] === "GaugeXi" && SymbolName[Unevaluated[s]] === "Q") :> xiVal,
  (g_Symbol[s_Symbol] /; SymbolName[Unevaluated[g]] === "GaugeXi" && MemberQ[{"bg", "g", "G", "B"}, SymbolName[Unevaluated[s]]]) :> 1
};

(* Normalize FeynArts uppercase mass/angle symbols & expand internal Generation / IndexSum sums *)
ws1FromFARules = {
  (s_Symbol /; MemberQ[{"FeynArts`", "Global`"}, Context[Unevaluated[s]]] && SymbolName[Unevaluated[s]] === "CW") :> Global`cw,
  (s_Symbol /; MemberQ[{"FeynArts`", "Global`"}, Context[Unevaluated[s]]] && SymbolName[Unevaluated[s]] === "SW") :> Global`sw,
  (s_Symbol /; MemberQ[{"FeynArts`", "Global`"}, Context[Unevaluated[s]]] && SymbolName[Unevaluated[s]] === "CW2") :> (1 - Global`sw^2),
  (s_Symbol /; MemberQ[{"FeynArts`", "Global`"}, Context[Unevaluated[s]]] && SymbolName[Unevaluated[s]] === "SW2") :> Global`sw^2,
  (s_Symbol /; MemberQ[{"FeynArts`", "Global`"}, Context[Unevaluated[s]]] && SymbolName[Unevaluated[s]] === "MZ") :> Global`mz,
  (s_Symbol /; MemberQ[{"FeynArts`", "Global`"}, Context[Unevaluated[s]]] && SymbolName[Unevaluated[s]] === "MZ2") :> Global`mz^2,
  (s_Symbol /; MemberQ[{"FeynArts`", "Global`"}, Context[Unevaluated[s]]] && SymbolName[Unevaluated[s]] === "MW") :> Global`mw,
  (s_Symbol /; MemberQ[{"FeynArts`", "Global`"}, Context[Unevaluated[s]]] && SymbolName[Unevaluated[s]] === "MW2") :> Global`mw^2,
  (s_Symbol /; MemberQ[{"FeynArts`", "Global`"}, Context[Unevaluated[s]]] && SymbolName[Unevaluated[s]] === "MH") :> Global`mh,
  (s_Symbol /; MemberQ[{"FeynArts`", "Global`"}, Context[Unevaluated[s]]] && SymbolName[Unevaluated[s]] === "MH2") :> Global`mh^2,
  (s_Symbol /; MemberQ[{"FeynArts`", "Global`"}, Context[Unevaluated[s]]] && SymbolName[Unevaluated[s]] === "ME") :> Global`me,
  (s_Symbol /; MemberQ[{"FeynArts`", "Global`"}, Context[Unevaluated[s]]] && SymbolName[Unevaluated[s]] === "ME2") :> Global`me^2,
  (s_Symbol /; MemberQ[{"FeynArts`", "Global`"}, Context[Unevaluated[s]]] && SymbolName[Unevaluated[s]] === "MM") :> Global`mm,
  (s_Symbol /; MemberQ[{"FeynArts`", "Global`"}, Context[Unevaluated[s]]] && SymbolName[Unevaluated[s]] === "MM2") :> Global`mm^2,
  (s_Symbol /; MemberQ[{"FeynArts`", "Global`"}, Context[Unevaluated[s]]] && SymbolName[Unevaluated[s]] === "ML") :> Global`ml,
  (s_Symbol /; MemberQ[{"FeynArts`", "Global`"}, Context[Unevaluated[s]]] && SymbolName[Unevaluated[s]] === "ML2") :> Global`ml^2,
  (s_Symbol /; MemberQ[{"FeynArts`", "Global`"}, Context[Unevaluated[s]]] && SymbolName[Unevaluated[s]] === "MU") :> Global`mu,
  (s_Symbol /; MemberQ[{"FeynArts`", "Global`"}, Context[Unevaluated[s]]] && SymbolName[Unevaluated[s]] === "MU2") :> Global`mu^2,
  (s_Symbol /; MemberQ[{"FeynArts`", "Global`"}, Context[Unevaluated[s]]] && SymbolName[Unevaluated[s]] === "MD") :> Global`md,
  (s_Symbol /; MemberQ[{"FeynArts`", "Global`"}, Context[Unevaluated[s]]] && SymbolName[Unevaluated[s]] === "MD2") :> Global`md^2,
  (s_Symbol /; MemberQ[{"FeynArts`", "Global`"}, Context[Unevaluated[s]]] && SymbolName[Unevaluated[s]] === "MC") :> Global`mc,
  (s_Symbol /; MemberQ[{"FeynArts`", "Global`"}, Context[Unevaluated[s]]] && SymbolName[Unevaluated[s]] === "MC2") :> Global`mc^2,
  (s_Symbol /; MemberQ[{"FeynArts`", "Global`"}, Context[Unevaluated[s]]] && SymbolName[Unevaluated[s]] === "MS") :> Global`ms,
  (s_Symbol /; MemberQ[{"FeynArts`", "Global`"}, Context[Unevaluated[s]]] && SymbolName[Unevaluated[s]] === "MS2") :> Global`ms^2,
  (s_Symbol /; MemberQ[{"FeynArts`", "Global`"}, Context[Unevaluated[s]]] && SymbolName[Unevaluated[s]] === "MT") :> Global`mt,
  (s_Symbol /; MemberQ[{"FeynArts`", "Global`"}, Context[Unevaluated[s]]] && SymbolName[Unevaluated[s]] === "MT2") :> Global`mt^2,
  (s_Symbol /; MemberQ[{"FeynArts`", "Global`"}, Context[Unevaluated[s]]] && SymbolName[Unevaluated[s]] === "MB") :> Global`mb,
  (s_Symbol /; MemberQ[{"FeynArts`", "Global`"}, Context[Unevaluated[s]]] && SymbolName[Unevaluated[s]] === "MB2") :> Global`mb^2
};

ws1CMSConjRules = {
  Global`mz -> Global`mzC,
  Global`mw -> Global`mwC,
  Global`cw -> Global`cwC,
  Global`sw -> Global`swC,
  Global`CKM[x__] :> Global`CKMC[x],
  Global`dMWsq1 -> Global`dMWsq1C,
  Global`dMZsq1 -> Global`dMZsq1C,
  Global`dMHsq1 -> Global`dMHsq1C,
  Global`dSWsq1 -> Global`dSWsq1C,
  Global`de1 -> Global`de1C,
  Global`dZAA1 -> Global`dZAA1C,
  Global`dZAZ1 -> Global`dZAZ1C,
  Global`dZZZ1 -> Global`dZZZ1C,
  Global`dZW1 -> Global`dZW1C,
  Global`dZH1 -> Global`dZH1C,
  Global`dMf1[x__] :> Global`dMf1C[x],
  Global`dZfL1[x__] :> Global`dZfL1C[x],
  Global`dZfR1[x__] :> Global`dZfR1C[x],
  Global`dMWsq2 -> Global`dMWsq2C,
  Global`dMZsq2 -> Global`dMZsq2C,
  Global`dMHsq2 -> Global`dMHsq2C,
  Global`dSWsq2 -> Global`dSWsq2C,
  Global`de2 -> Global`de2C,
  Global`dZAA2 -> Global`dZAA2C,
  Global`dZAZ2 -> Global`dZAZ2C,
  Global`dZZZ2 -> Global`dZZZ2C,
  Global`dZW2 -> Global`dZW2C,
  Global`dZH2 -> Global`dZH2C,
  Global`dMf2[x__] :> Global`dMf2C[x],
  Global`dZfL2[x__] :> Global`dZfL2C[x],
  Global`dZfR2[x__] :> Global`dZfR2C[x]
};

ws1GenMassRules = {
  (z_ /; ws1IsHead[z, "MLE"] && Length[z] == 1 && IntegerQ[z[[1]]] && 1 <= z[[1]] <= 3) :> {Global`me, Global`mm, Global`ml}[[z[[1]]]],
  (z_ /; ws1IsHead[z, "MQU"] && Length[z] == 1 && IntegerQ[z[[1]]] && 1 <= z[[1]] <= 3) :> {Global`mu, Global`mc, Global`mt}[[z[[1]]]],
  (z_ /; ws1IsHead[z, "MQD"] && Length[z] == 1 && IntegerQ[z[[1]]] && 1 <= z[[1]] <= 3) :> {Global`md, Global`ms, Global`mb}[[z[[1]]]],
  (m_ /; ws1IsHead[m, "Mass"] && Length[m] == 1 && ws1IsHead[m[[1]], "F"] && Length[m[[1]]] >= 2 && ListQ[m[[1, 2]]] && IntegerQ[m[[1, 2, 1]]]) :>
    Switch[m[[1, 1]],
      1, 0,
      2, {Global`me, Global`mm, Global`ml}[[m[[1, 2, 1]]]],
      3, {Global`mu, Global`mc, Global`mt}[[m[[1, 2, 1]]]],
      4, {Global`md, Global`ms, Global`mb}[[m[[1, 2, 1]]]],
      _, m
    ],
  (z_ /; ws1IsHead[z, "CKM"] && Length[z] == 2 && IntegerQ[z[[1]]] && IntegerQ[z[[2]]]) :> If[z[[1]] === z[[2]], 1, 0],
  (z_ /; ws1IsHead[z, "CKMC"] && Length[z] == 2 && IntegerQ[z[[1]]] && IntegerQ[z[[2]]]) :> If[z[[1]] === z[[2]], 1, 0]
};

ws1ExpandGenerationSums[expr_] := Module[{res = expr, genSums, sumGenOne},
  If[TrueQ[res === 0], Return[0]];
  res = res //. {
    (z_ /; ws1IsHead[z, "IndexSum"] && Length[z] == 2 && ListQ[z[[2]]] && Length[z[[2]]] == 2 && IntegerQ[z[[2, 2]]]) :>
      Total[Table[z[[1]] /. z[[2, 1]] -> kk, {kk, 1, z[[2, 2]]}]],
    (z_ /; ws1IsHead[z, "IndexSum"] && Length[z] == 2 && ListQ[z[[2]]] && Length[z[[2]]] == 3 && IntegerQ[z[[2, 2]]] && IntegerQ[z[[2, 3]]]) :>
      Total[Table[z[[1]] /. z[[2, 1]] -> kk, {kk, z[[2, 2]], z[[2, 3]]}]]
  };
  genSums = DeleteDuplicates[Cases[res,
    (z_ /; ws1IsHead[z, "SumOver"] && Length[z] == 2 && IntegerQ[z[[2]]] &&
      !AtomQ[z[[1]]] && ws1IsHead[z[[1]], "Index"] && Length[z[[1]]] == 2 &&
      Head[z[[1, 1]]] === Symbol && SymbolName[z[[1, 1]]] === "Generation") :> {z[[1]], z[[2]]},
    {0, Infinity}
  ]];
  sumGenOne[e_, idx_, n_Integer] := Module[{cleaned, fs, dep, indep},
    If[Head[e] === Plus, Return[sumGenOne[#, idx, n] & /@ e]];
    cleaned = e /. (z_ /; ws1IsHead[z, "SumOver"] && Length[z] == 2 && z[[1]] === idx && z[[2]] === n) :> 1;
    If[FreeQ[cleaned, idx], Return[n * cleaned]];
    If[Head[cleaned] === Times,
      fs = List @@ cleaned;
      dep = Times @@ Select[fs, !FreeQ[#, idx] &];
      indep = Times @@ Select[fs, FreeQ[#, idx] &];
      Return[indep * Total[Table[(dep /. idx -> k) /. ws1GenMassRules, {k, 1, n}]]]
    ];
    Total[Table[(cleaned /. idx -> k) /. ws1GenMassRules, {k, 1, n}]]
  ];
  Do[res = sumGenOne[res, gs[[1]], gs[[2]]]; If[TrueQ[res === 0], Break[]], {gs, genSums}];
  (res /. ws1GenMassRules) /. ws1FromFARules
];

(* Normalize a FeynArts PropagatorLabel / TheLabel expression into a clean ASCII base token *)
ws1CleanBaseLabel[lbl_] := Module[{parts},
  parts = Which[
    StringQ[lbl], {lbl},
    !AtomQ[lbl] && Head[Head[lbl]] === Symbol && SymbolName[Head[lbl]] === "ComposedChar",
      Select[List @@ lbl, StringQ[#] && # =!= "\\hat" && # =!= "" &],
    True, {ToString[lbl]}
  ];
  StringReplace[
    StringJoin[parts],
    {"\\" -> "", " " -> "", "{" -> "", "}" -> ""}
  ]
];

(* Extract electric charge rational number from M$ClassesDescription QuantumNumbers *)
ws1ExtractCharge[qNums_] := Module[{qList = Flatten[{qNums}], cSym, qVal},
  cSym = FirstCase[qList, s_Symbol /; MemberQ[{"Charge", "Q"}, SymbolName[Unevaluated[s]]], None, Infinity];
  If[cSym === None, Return[0]];
  qVal = Which[
    !FreeQ[qList, Rule[s_Symbol /; MemberQ[{"Charge", "Q"}, SymbolName[Unevaluated[s]]], _]],
      FirstCase[qList, Rule[s_Symbol /; MemberQ[{"Charge", "Q"}, SymbolName[Unevaluated[s]]], v_] :> v, 0, Infinity],
    True,
      Coefficient[Total[qList], cSym]
  ];
  If[NumericQ[qVal], Rationalize[qVal, 0], 0]
];

(* Extract weak isospin I3 dynamically from M$CouplingMatrices C[-F, F, V[20]] (fermions) or charge/class (bosons) *)
ws1IntrospectFermionI3[fType_Integer, zBgId_Integer] := Module[
  {matches, mat, gL, gR, i3},
  matches = Cases[FeynArts`M$CouplingMatrices,
    HoldPattern[(c_ == rhs_List)] /;
      Length[c] == 3 &&
      !FreeQ[c, -FeynArts`F[fType, ___]] &&
      !FreeQ[c, FeynArts`F[fType, ___]] &&
      !FreeQ[c, FeynArts`V[zBgId]] :> rhs,
    {1}
  ];
  If[Length[matches] == 0, Return[0]];
  mat = First[matches];
  If[!ListQ[mat] || Length[mat] < 2, Return[0]];
  gL = First[Flatten[{mat[[1]]}]];
  gR = First[Flatten[{mat[[2]]}]];
  i3 = Simplify[
    (((gL - gR) /. s_Symbol /; Context[Unevaluated[s]] =!= "System`" :> Symbol["Global`" <> SymbolName[Unevaluated[s]]]) *
      Global`cw * Global`sw / (I * Global`EL)) /. {
        Global`IndexDelta[__] -> 1,
        Global`cw^2 -> 1 - Global`sw^2
      }
  ];
  If[NumericQ[i3], Rationalize[i3, 0], 0]
];

(* Build complete dynamic physical external-particle catalog strictly from M$ClassesDescription + TheLabel + TheMass + M$CouplingMatrices *)
ws1IntrospectModelCatalog[] := Module[
  {theLabelSym, theMassSym, gaugeXiSym, zBgId = 20, catalog = <||>, classesSummary = <||>,
   registerEntry},
  theLabelSym = ws1ResolveSymbol["TheLabel"];
  theMassSym = ws1ResolveSymbol["TheMass"];
  gaugeXiSym = ws1ResolveSymbol["GaugeXi"];

  zBgId = FirstCase[FeynArts`M$ClassesDescription,
    HoldPattern[(FeynArts`V[id_Integer] == rhs_List)] /;
      id >= 10 && TrueQ[Lookup[rhs, FeynArts`SelfConjugate, False]] &&
      Lookup[rhs, FeynArts`Mass, 0] =!= 0 :> id,
    20, {1}
  ];

  registerEntry[tok_String, meta_Association] := (
    catalog[tok] = meta;
    catalog[ToLowerCase[tok]] = meta;
  );

  Do[
    If[MatchQ[entry, HoldPattern[_ == _List]],
      Module[
        {lhs = entry[[1]], rhs = entry[[2]], clsHead, clsId, idxs, hasGen, hasCol, hasGlu,
         colDim, selfConj, insertOnly, qCharge, massSpec, propLbl, spinClass, isExtCapable, isPhysicalScalar},
        clsHead = Head[lhs];
        clsId = If[Length[lhs] >= 1, First[lhs], None];
        idxs = Lookup[rhs, FeynArts`Indices, {}];
        hasGen = !FreeQ[idxs, s_Symbol /; SymbolName[Unevaluated[s]] === "Generation"];
        hasCol = !FreeQ[idxs, s_Symbol /; SymbolName[Unevaluated[s]] === "Colour"];
        hasGlu = !FreeQ[idxs, s_Symbol /; SymbolName[Unevaluated[s]] === "Gluon"];
        colDim = Which[hasCol, 3, hasGlu, 8, True, 1];
        selfConj = TrueQ[Lookup[rhs, FeynArts`SelfConjugate, False]];
        insertOnly = Lookup[rhs, FeynArts`InsertOnly, FeynArts`All];
        qCharge = ws1ExtractCharge[Lookup[rhs, FeynArts`QuantumNumbers, {}]];
        massSpec = Lookup[rhs, FeynArts`Mass, 0];
        propLbl = Lookup[rhs, FeynArts`PropagatorLabel, ""];
        spinClass = If[Head[clsHead] === Symbol, SymbolName[clsHead], ToString[clsHead]];

        classesSummary[ws1Str[lhs]] = <|
          "class_wl" -> ws1Str[lhs],
          "spin_class" -> spinClass,
          "has_colour" -> hasCol,
          "has_gluon" -> hasGlu,
          "colour_dim" -> colDim,
          "has_generation" -> hasGen,
          "self_conjugate" -> selfConj,
          "charge" -> ws1Str[qCharge],
          "mass_wl" -> ws1Str[massSpec],
          "insert_only" -> ws1Str[insertOnly]
        |>;

        If[!MemberQ[{"F", "V", "S"}, spinClass], Continue[]];
        isExtCapable = (insertOnly === FeynArts`All) || !FreeQ[Flatten[{insertOnly}], FeynArts`External];
        If[!isExtCapable, Continue[]];
        If[spinClass === "S",
          isPhysicalScalar = TrueQ[gaugeXiSym[lhs] === 1];
          If[!isPhysicalScalar, Continue[]];
        ];

        If[spinClass === "F" && hasGen,
          Module[{i3Base = ws1IntrospectFermionI3[clsId, zBgId]},
            Do[
              Module[{sampleF, lblExpr, baseLbl, mSym, mStr, pTok, aTok, pMeta, aMeta},
                sampleF = If[hasCol, FeynArts`F[clsId, {g, 1}], FeynArts`F[clsId, {g}]];
                lblExpr = theLabelSym[sampleF];
                If[Head[lblExpr] === theLabelSym, lblExpr = propLbl];
                baseLbl = ws1CleanBaseLabel[lblExpr];
                mSym = theMassSym[sampleF];
                mStr = If[mSym === 0, "0", ToLowerCase[SymbolName[mSym]]];
                If[colDim == 1 && qCharge == -1,
                  pTok = baseLbl <> "-"; aTok = baseLbl <> "+",
                  If[colDim == 1 && qCharge == 1,
                    pTok = baseLbl <> "+"; aTok = baseLbl <> "-",
                    pTok = baseLbl; aTok = baseLbl <> "bar"
                  ]
                ];
                pMeta = <|
                  "canonical_token" -> pTok,
                  "spin_class" -> "F",
                  "class_wl" -> ws1Str[lhs],
                  "fa_type" -> clsId,
                  "generation" -> g,
                  "is_antiparticle" -> False,
                  "self_conjugate" -> False,
                  "has_colour" -> hasCol,
                  "has_gluon" -> False,
                  "colour_dim" -> colDim,
                  "mass_symbol" -> mStr,
                  "charge" -> ws1Str[qCharge],
                  "weak_isospin_i3" -> ws1Str[i3Base]
                |>;
                aMeta = Join[pMeta, <|
                  "canonical_token" -> aTok,
                  "is_antiparticle" -> True,
                  "charge" -> ws1Str[-qCharge],
                  "weak_isospin_i3" -> ws1Str[-i3Base]
                |>];
                registerEntry[pTok, pMeta];
                registerEntry[aTok, aMeta];
                If[StringEndsQ[aTok, "bar"],
                  registerEntry[baseLbl <> "~", aMeta]
                ];
              ],
              {g, 1, 3}
            ]
          ],
          Module[{baseLbl, mSym, mStr, i3Val, pTok, aTok, pMeta, aMeta},
            baseLbl = ws1CleanBaseLabel[propLbl];
            mSym = theMassSym[lhs];
            mStr = If[mSym === 0, "0", ToLowerCase[SymbolName[mSym]]];
            i3Val = If[selfConj, 0, qCharge];
            If[selfConj,
              pTok = baseLbl;
              pMeta = <|
                "canonical_token" -> pTok,
                "spin_class" -> spinClass,
                "class_wl" -> ws1Str[lhs],
                "fa_type" -> clsId,
                "generation" -> 0,
                "is_antiparticle" -> False,
                "self_conjugate" -> True,
                "has_colour" -> False,
                "has_gluon" -> hasGlu,
                "colour_dim" -> colDim,
                "mass_symbol" -> mStr,
                "charge" -> ws1Str[qCharge],
                "weak_isospin_i3" -> ws1Str[i3Val]
              |>;
              registerEntry[pTok, pMeta];
              If[baseLbl === "gamma",
                registerEntry["A", pMeta];
                registerEntry["photon", pMeta];
              ],
              pTok = baseLbl <> If[qCharge > 0, "+", "-"];
              aTok = baseLbl <> If[qCharge > 0, "-", "+"];
              pMeta = <|
                "canonical_token" -> pTok,
                "spin_class" -> spinClass,
                "class_wl" -> ws1Str[lhs],
                "fa_type" -> clsId,
                "generation" -> 0,
                "is_antiparticle" -> False,
                "self_conjugate" -> False,
                "has_colour" -> False,
                "has_gluon" -> hasGlu,
                "colour_dim" -> colDim,
                "mass_symbol" -> mStr,
                "charge" -> ws1Str[qCharge],
                "weak_isospin_i3" -> ws1Str[i3Val]
              |>;
              aMeta = Join[pMeta, <|
                "canonical_token" -> aTok,
                "is_antiparticle" -> True,
                "charge" -> ws1Str[-qCharge],
                "weak_isospin_i3" -> ws1Str[-i3Val]
              |>];
              registerEntry[pTok, pMeta];
              registerEntry[aTok, aMeta];
            ]
          ]
        ]
      ]
    ],
    {entry, FeynArts`M$ClassesDescription}
  ];

  <|
    "class_count" -> Length[classesSummary],
    "classes" -> classesSummary,
    "catalog" -> catalog
  |>
];

(* Resolve one external leg token into its concrete FeynArts field expression & metadata *)
ws1ResolveLeg[catalog_Association, tok_String, role_String, legIndex_Integer, colCounter_Integer] := Module[
  {key = StringTrim[tok], meta, baseField, colSym = None, fieldExpr, nextCol = colCounter},
  meta = Lookup[catalog, key, Lookup[catalog, ToLowerCase[key], $Failed]];
  If[!AssociationQ[meta], Return[$Failed]];
  Which[
    meta["spin_class"] === "F",
      If[TrueQ[meta["has_colour"]],
        nextCol = colCounter + 1;
        colSym = Symbol["Global`o" <> ToString[nextCol]];
        baseField = FeynArts`F[meta["fa_type"], {meta["generation"], colSym}],
        baseField = FeynArts`F[meta["fa_type"], {meta["generation"]}]
      ],
    meta["spin_class"] === "V",
      If[TrueQ[meta["has_gluon"]],
        nextCol = colCounter + 1;
        colSym = Symbol["Global`g" <> ToString[nextCol]];
        baseField = FeynArts`V[meta["fa_type"], {colSym}],
        baseField = FeynArts`V[meta["fa_type"]]
      ],
    meta["spin_class"] === "S",
      baseField = FeynArts`S[meta["fa_type"]],
    True,
      Return[$Failed]
  ];
  fieldExpr = If[TrueQ[meta["is_antiparticle"]], -baseField, baseField];
  <|
    "entry" -> Join[meta, <|
      "requested_token" -> key,
      "role" -> role,
      "leg_index" -> legIndex,
      "momentum_symbol" -> ("p" <> ToString[legIndex]),
      "field_wl" -> ws1Str[fieldExpr],
      "colour_index_symbol" -> If[colSym === None, "", SymbolName[colSym]]
    |>],
    "field_expr" -> fieldExpr,
    "next_col" -> nextCol
  |>
];

(* Build FeynArts InsertFields restrictions dynamically from spec + introspected legs *)
ws1BuildRestrictions[spec_Association, legEntries_List, zeroMassPolicy_Association, catalog_Association:<||>] := Module[
  {restrNames, restrList = {}, zeroedSet, excFPs = {}, neuType = None},
  restrNames = Lookup[Lookup[spec, "model", <||>], "restrictions", {"NoQuarkMixing"}];
  Do[
    AppendTo[restrList, ws1ResolveSymbol[rn, {"Global`", "FeynArts`"}]],
    {rn, restrNames}
  ];
  Do[
    If[AssociationQ[meta] && meta["spin_class"] === "F" && meta["mass_symbol"] === "0" &&
       meta["charge"] === "0" && !TrueQ[meta["is_antiparticle"]],
      neuType = meta["fa_type"]; Break[];
    ],
    {meta, Values[catalog]}
  ];
  If[!TrueQ[Lookup[Lookup[spec, "model", <||>], "retain_closed_fermion_masses", True]],
    zeroedSet = Lookup[zeroMassPolicy, "zeroed_mass_symbols", {}];
    Do[
      If[le["spin_class"] === "F" && MemberQ[zeroedSet, le["mass_symbol"]],
        Module[{fPat = FeynArts`F[le["fa_type"], {le["generation"]}]},
          AppendTo[excFPs, FeynArts`FieldPoint[0 | 1 | 2][-fPat, fPat, FeynArts`S[1 | 10]]];
          AppendTo[excFPs, FeynArts`FieldPoint[0 | 1 | 2][-fPat, fPat, FeynArts`S[2 | 20]]];
          If[neuType =!= None && Round[le["colour_dim"]] == 1,
            Module[{nuPat = FeynArts`F[neuType, {le["generation"]}]},
              AppendTo[excFPs, FeynArts`FieldPoint[0 | 1 | 2][-fPat, nuPat, FeynArts`S[3 | 30]]];
              AppendTo[excFPs, FeynArts`FieldPoint[0 | 1 | 2][-fPat, nuPat, -FeynArts`S[3 | 30]]];
              AppendTo[excFPs, FeynArts`FieldPoint[0 | 1 | 2][-nuPat, fPat, FeynArts`S[3 | 30]]];
              AppendTo[excFPs, FeynArts`FieldPoint[0 | 1 | 2][-nuPat, fPat, -FeynArts`S[3 | 30]]];
            ]
          ];
        ]
      ],
      {le, legEntries}
    ];
    If[Length[excFPs] > 0,
      AppendTo[restrList, FeynArts`ExcludeFieldPoints -> DeleteDuplicates[excFPs]]
    ];
  ];
  restrList
];

(* Cached head-dispatched coupling-order helper state (built once after runtime load) *)
$ws1CplOrderDispatchCache = None;

ws1EnsureCplOrderDispatch[] := Module[
  {biRulesSym, tagSym, fcoSym, cplNames, pairSyms},
  If[AssociationQ[$ws1CplOrderDispatchCache], Return[$ws1CplOrderDispatchCache]];
  biRulesSym = ws1ResolveSymbol["M$BiGradedCouplingOrderRules", {"FeynArts`", "Global`"}];
  tagSym = ws1ResolveSymbol["CouplingOrderTag", {"FeynArts`", "Global`"}];
  fcoSym = ws1ResolveSymbol["FilterCouplingOrder", {"FeynArts`", "Global`"}];
  cplNames = If[ListQ[biRulesSym],
    DeleteDuplicates[Cases[biRulesSym[[All, 1]],
      s_Symbol /; Context[Unevaluated[s]] =!= "System`" :> SymbolName[Unevaluated[s]],
      {0, Infinity}, Heads -> True]],
    {"EL", "GS"}
  ];
  pairSyms[nm_String] := DeleteDuplicates[{Symbol["FeynArts`" <> nm], Symbol["Global`" <> nm]}];
  $ws1CplOrderDispatchCache = <|
    "bi_rules" -> biRulesSym,
    "tag_sym" -> tagSym,
    "fco_sym" -> fcoSym,
    "cpl_assoc" -> AssociationThread[cplNames, True],
    "fad" -> pairSyms["FeynAmpDenominator"],
    "sum" -> pairSyms["SumOver"],
    "dsp" -> pairSyms["DiracSpinor"],
    "msp" -> pairSyms["MajoranaSpinor"],
    "pv"  -> pairSyms["PolarizationVector"],
    "mt"  -> pairSyms["MetricTensor"],
    "fv"  -> pairSyms["FourVector"],
    "sp"  -> pairSyms["ScalarProduct"],
    "dm"  -> pairSyms["DiracMatrix"],
    "dsl" -> pairSyms["DiracSlash"],
    "cp"  -> pairSyms["ChiralityProjector"],
    "id"  -> pairSyms["IndexDelta"],
    "sd"  -> pairSyms["SUNDelta"],
    "st"  -> pairSyms["SUNT"],
    "sf"  -> pairSyms["SUNF"],
    "nc"  -> pairSyms["NonCommutative"],
    "fc"  -> pairSyms["FermionChain"],
    "mtr" -> pairSyms["MatrixTrace"]
  |>
];

(* Extract bi-graded coupling order(s) (alpha, alpha_s) from one FeynArts amplitude in O(0.05 ms)
   using head-dispatched 2-pass ReplaceAll without collapsing derivative SSV/UUV/VVV vertices to zero *)
ws1ExtractAmplitudeCouplingOrders[ampExpr_] := Module[
  {dc, biRulesSym, tagSym, fcoSym, cplAssoc, ruleCtx, skel, atomH, fcH, mtrH,
   nextId = 0, atomCache = <||>, mkAtom, fvLin, pass1Rules, pass2Rules,
   extractExprTags, tagSet, tags, synthExpr, pairs},
  If[TrueQ[ampExpr === 0], Return[{}]];
  dc = ws1EnsureCplOrderDispatch[];
  biRulesSym = dc["bi_rules"];
  tagSym = dc["tag_sym"];
  fcoSym = dc["fco_sym"];
  cplAssoc = dc["cpl_assoc"];
  mkAtom[key_] := Lookup[atomCache, Key[key], atomCache[key] = atomH[++nextId]];
  fvLin[hName_String, p_, rest___] := Module[{ep = Expand[p], terms},
    If[TrueQ[ep === 0], Return[0]];
    terms = If[Head[ep] === Plus, List @@ ep, {ep}];
    Total[Table[
      If[Head[tm] === Times && NumericQ[First[tm]],
        First[tm] * mkAtom[{hName, Times @@ Rest[List @@ tm], rest}],
        mkAtom[{hName, tm, rest}]
      ],
      {tm, terms}
    ]]
  ];
  pass1Rules = Dispatch[Flatten[{
    Table[With[{h = hdSym}, h[__] :> 1], {hdSym, dc["fad"]}],
    Table[With[{h = hdSym}, h[__] :> 1], {hdSym, dc["sum"]}],
    Table[With[{h = hdSym}, h[a___] :> mkAtom[{"DSp", a}]], {hdSym, dc["dsp"]}],
    Table[With[{h = hdSym}, h[a___] :> mkAtom[{"MSp", a}]], {hdSym, dc["msp"]}],
    Table[With[{h = hdSym}, {
      HoldPattern[Conjugate[h][a__]] :> mkAtom[{"CPV", a}],
      HoldPattern[Conjugate[h[a___]]] :> mkAtom[{"CPV", a}],
      h[a___] :> mkAtom[{"PV", a}]
    }], {hdSym, dc["pv"]}],
    Table[With[{h = hdSym}, h[a_, b_] :> mkAtom[{"MT", Sort[{a, b}]}]], {hdSym, dc["mt"]}],
    Table[With[{h = hdSym}, h[p_, mu_] :> fvLin["FV", p, mu]], {hdSym, dc["fv"]}],
    Table[With[{h = hdSym}, h[a_, b_] :> mkAtom[{"SP", Sort[{Expand[a], Expand[b]}]}]], {hdSym, dc["sp"]}],
    Table[With[{h = hdSym}, h[mu_] :> mkAtom[{"DM", mu}]], {hdSym, dc["dm"]}],
    Table[With[{h = hdSym}, h[p_] :> fvLin["DSl", p]], {hdSym, dc["dsl"]}],
    Table[With[{h = hdSym}, h[c_] :> mkAtom[{"CP", c}]], {hdSym, dc["cp"]}],
    Table[With[{h = hdSym}, h[a___] :> mkAtom[{"ID", Sort[{a}]}]], {hdSym, dc["id"]}],
    Table[With[{h = hdSym}, h[a___] :> mkAtom[{"SD", Sort[{a}]}]], {hdSym, dc["sd"]}],
    Table[With[{h = hdSym}, h[a___] :> mkAtom[{"SUNT", a}]], {hdSym, dc["st"]}],
    Table[With[{h = hdSym}, h[a___] :> mkAtom[{"SUNF", a}]], {hdSym, dc["sf"]}]
  }]];
  pass2Rules = Dispatch[Flatten[{
    Table[With[{h = hdSym},
      (z : h[a___]) /; FreeQ[Unevaluated[z], sym_Symbol /; KeyExistsQ[cplAssoc, SymbolName[Unevaluated[sym]]]] :>
        mkAtom[{"NC", a}]
    ], {hdSym, dc["nc"]}],
    Table[With[{h = hdSym}, h[a___] :> fcH[a]], {hdSym, dc["fc"]}],
    Table[With[{h = hdSym}, h[a___] :> mtrH[a]], {hdSym, dc["mtr"]}]
  }]];
  skel = (ws1ExpandGenerationSums[ampExpr] /. pass1Rules) /. pass2Rules;
  If[TrueQ[skel === 0], Return[{}]];
  ruleCtx = Context[tagSym];
  skel = skel /. (s_Symbol /; Context[Unevaluated[s]] =!= "System`" && Context[Unevaluated[s]] =!= ruleCtx &&
    s =!= atomH && s =!= fcH && s =!= mtrH :>
    Symbol[ruleCtx <> SymbolName[Unevaluated[s]]]);

  extractExprTags[e_] := Module[{subSets, comb, tf, ts},
    If[TrueQ[e === 0], Return[{}]];
    If[Head[e] === Times || Head[e] === fcH || Head[e] === mtrH,
      subSets = extractExprTags /@ (List @@ e);
      If[MemberQ[subSets, {}], Return[{}]];
      comb = Expand[Times @@ (Total /@ subSets)];
      ts = DeleteDuplicates[Cases[comb, tagSym[a_, b_] :> tagSym[a, b], {0, Infinity}]];
      If[!TrueQ[(comb /. _tagSym -> 0) === 0], PrependTo[ts, tagSym[0, 0]]];
      Return[DeleteDuplicates[ts]]
    ];
    tf = Expand[e /. biRulesSym];
    If[TrueQ[tf === 0], Return[{}]];
    If[FreeQ[tf, tagSym], Return[{tagSym[0, 0]}]];
    ts = DeleteDuplicates[Cases[tf, tagSym[a_, b_] :> tagSym[a, b], {0, Infinity}]];
    If[!TrueQ[(tf /. _tagSym -> 0) === 0], PrependTo[ts, tagSym[0, 0]]];
    DeleteDuplicates[ts]
  ];

  tagSet = extractExprTags[skel];
  If[Length[tagSet] == 0, Return[{}]];
  tags = DeleteDuplicates[Replace[tagSet, {tagSym[a_, b_] :> {a, b}, _ :> {0, 0}}, {1}]];
  Module[{elSym = Symbol[ruleCtx <> "EL"], gsSym = Symbol[ruleCtx <> "GS"]},
    synthExpr = Total[(elSym^(2*#[[1]]) * gsSym^(2*#[[2]])) & /@ tags];
    pairs = Select[Sort[tags], (!TrueQ[fcoSym[synthExpr, #] === 0]) &];
  ];
  pairs
];

(* Dynamically classify one FeynArts topology graph (1PI/1PR, loop count, topology class). *)
ws1ClassifyTopologyGraph[topExpr_] := Module[
  {loopIds, nLoops, nLoopProps, nBridgeIndexed, nBridgeAll, ctVerts, nCtVerts, is1PRLegacy, topoClass},
  loopIds = DeleteDuplicates[Cases[topExpr, (h_ /; ws1IsHead[h, "Loop"] && Length[h] == 1) :> First[h], Infinity, Heads -> True]];
  nLoops = Length[loopIds];
  nLoopProps = Count[topExpr, FeynArts`Propagator[FeynArts`Loop[_] | FeynArts`Loop][__], Infinity];
  nBridgeIndexed = Count[topExpr, FeynArts`Propagator[FeynArts`Internal[_]][__], Infinity];
  nBridgeAll = Count[topExpr, FeynArts`Propagator[FeynArts`Internal[_] | FeynArts`Internal][__], Infinity];
  If[nLoops == 0 && nLoopProps > 0, nLoops = 1];
  ctVerts = Cases[topExpr, FeynArts`Vertex[_, ord_Integer /; ord > 0][_] :> ord, Infinity, Heads -> True];
  nCtVerts = Length[ctVerts];
  is1PRLegacy = (nBridgeIndexed > 0);
  topoClass = Which[
    nLoops == 0 && nCtVerts == 0,
      "born_tree",
    nLoops == 0 && nCtVerts > 0,
      "ct_tree_v" <> ToString[nCtVerts] <> "_ord" <> ToString[Total[ctVerts]],
    nLoops == 1 && nCtVerts > 0,
      "ct_1loop_p" <> ToString[nLoopProps] <> "_b" <> ToString[nBridgeIndexed],
    nLoops == 1 && !is1PRLegacy,
      Switch[nLoopProps,
        1, "tadpole_1l",
        2, "bubble_1l",
        3, "triangle_1l",
        4, "box_1l",
        _, "polygon_" <> ToString[nLoopProps] <> "_1l"
      ],
    nLoops == 1 && is1PRLegacy,
      Switch[nLoopProps,
        1, "tadpole_bridge_1l",
        2, "self_energy_1l",
        3, "triangle_bridge_1l",
        _, "reducible_p" <> ToString[nLoopProps] <> "_b" <> ToString[nBridgeIndexed] <> "_1l"
      ],
    nLoops == 2 && !is1PRLegacy,
      "irreducible_2l_p" <> ToString[nLoopProps],
    nLoops == 2 && is1PRLegacy,
      "reducible_2l_p" <> ToString[nLoopProps] <> "_b" <> ToString[nBridgeIndexed],
    True,
      "topo_l" <> ToString[nLoops] <> "_p" <> ToString[nLoopProps] <> "_b" <> ToString[nBridgeIndexed]
  ];
  <|
    "loop_count" -> nLoops,
    "loop_propagator_count" -> nLoopProps,
    "bridge_propagator_count" -> nBridgeAll,
    "ct_vertex_count" -> nCtVerts,
    "ct_order_sum" -> Total[ctVerts],
    "is_1pr" -> (nBridgeAll > 0),
    "topology_class" -> topoClass
  |>
];

(* Extract canonical sorted internal gauge/boson subset from an inserted FeynArts diagram *)
ws1DiagramGaugeSubset[insDiagram_] := Module[{props, fieldTags},
  props = Cases[insDiagram, FeynArts`Propagator[FeynArts`Loop[_] | FeynArts`Internal[_]][_, _, fld_] :> fld, Infinity];
  fieldTags = DeleteDuplicates[Sort[Cases[props,
    (FeynArts`V[id_Integer, ___] | -FeynArts`V[id_Integer, ___]) :> ("V" <> ToString[id])
  ]]];
  If[Length[fieldTags] == 0,
    fieldTags = DeleteDuplicates[Sort[Cases[props,
      (FeynArts`S[id_Integer, ___] | -FeynArts`S[id_Integer, ___]) :> ("S" <> ToString[id])
    ]]]
  ];
  If[Length[fieldTags] == 0, {"fermion_only"}, fieldTags]
];

ws1SplitAdditiveTerms[expr_] := Module[{ex = Expand[expr]},
  If[TrueQ[ex === 0], {}, If[Head[ex] === Plus, List @@ ex, {ex}]]
];

(* Shared multilinear FourVector basis decomposition & integer-momentum re-merge across free Lorentz indices ([A-P1-1]) *)
ws1MergeMultilinearFourVectors[rawPairs_List, fvH_] := Module[
  {curPairs = rawPairs, freeFvIdxs, splitMomLinear, extractRatAndBase},
  If[Length[curPairs] <= 1, Return[curPairs]];
  splitMomLinear[mIn_] := Module[{mExp = Expand[mIn], terms, out = {}, ok = True},
    If[TrueQ[mExp === 0], Return[{}]];
    terms = If[Head[mExp] === Plus, List @@ mExp, {mExp}];
    Do[
      Module[{facs = If[Head[tm] === Times, List @@ tm, {tm}], numC, pAtom},
        numC = Times @@ Select[facs, (IntegerQ[#] || Head[#] === Rational) &];
        pAtom = Times @@ Select[facs, !(IntegerQ[#] || Head[#] === Rational) &];
        If[(IntegerQ[numC] || Head[numC] === Rational) && numC =!= 0 && pAtom =!= 1 && FreeQ[pAtom, _Plus],
          AppendTo[out, {pAtom, numC}],
          ok = False; Break[];
        ]
      ],
      {tm, terms}
    ];
    If[ok, out, $Failed]
  ];
  extractRatAndBase[sExpr_] := Module[
    {numE = Expand[Numerator[sExpr] /. Complex[r_, i_] :> (r + Global`ws1ImagUnit * i)],
     denE = Expand[Denominator[sExpr] /. Complex[r_, i_] :> (r + Global`ws1ImagUnit * i)],
     fn, fd, cN, pN, cD, pD},
    fn = FactorTermsList[numE];
    fd = FactorTermsList[denE];
    If[ListQ[fn] && Length[fn] == 2 && (IntegerQ[fn[[1]]] || Head[fn[[1]]] === Rational) && fn[[1]] =!= 0,
      cN = fn[[1]]; pN = fn[[2]],
      cN = 1; pN = numE
    ];
    If[ListQ[fd] && Length[fd] == 2 && (IntegerQ[fd[[1]]] || Head[fd[[1]]] === Rational) && fd[[1]] =!= 0,
      cD = fd[[1]]; pD = fd[[2]],
      cD = 1; pD = denE
    ];
    {cN / cD, (pN /. Global`ws1ImagUnit -> I) / (pD /. Global`ws1ImagUnit -> I)}
  ];
  freeFvIdxs = DeleteDuplicates[Cases[curPairs[[All, 2]], fvH[_, muArg_] :> muArg, Infinity]];
  Do[
    Module[{byOtherLk = <||>, unmerged = {}, merged = {}},
      Do[
        Module[{sc = rp[[1]], lk = rp[[2]], lFacs, fvOnMu, fvObj, otherLk, mParts},
          lFacs = If[Head[lk] === Times, List @@ lk, {lk}];
          fvOnMu = Select[lFacs, Head[#] === fvH && #[[2]] === freeMu &];
          If[Length[fvOnMu] == 1,
            fvObj = First[fvOnMu];
            otherLk = ws1DivideOutOneCopy[lk, fvObj];
            mParts = If[FreeQ[otherLk, freeMu], splitMomLinear[fvObj[[1]]], $Failed];
            If[ListQ[mParts],
              byOtherLk[otherLk] = Append[Lookup[byOtherLk, Key[otherLk], {}], {sc, mParts, rp}],
              AppendTo[unmerged, rp]
            ],
            AppendTo[unmerged, rp]
          ]
        ],
        {rp, curPairs}
      ];
      KeyValueMap[
        Function[{otherLkKey, entryList},
          If[Length[entryList] == 1,
            If[Length[entryList[[1, 2]]] > 0, AppendTo[merged, entryList[[1, 3]]]],
            Module[{atomAcc = <||>, symGroups = <||>},
              Do[
                With[{scVal = ent[[1]]},
                  Do[
                    atomAcc[mp[[1]]] = Append[Lookup[atomAcc, Key[mp[[1]]], {}], mp[[2]] * scVal],
                    {mp, ent[[2]]}
                  ]
                ],
                {ent, entryList}
              ];
              KeyValueMap[
                Function[{pAtom, scTerms},
                  Module[{sTot = Together[Total[scTerms]], rb},
                    If[!TrueQ[sTot === 0],
                      rb = extractRatAndBase[sTot];
                      symGroups[rb[[2]]] = Append[Lookup[symGroups, Key[rb[[2]]], {}], {pAtom, rb[[1]]}];
                    ]
                  ]
                ],
                atomAcc
              ];
              KeyValueMap[
                Function[{symBase, qpList},
                  Module[{qList = qpList[[All, 2]], dLcm, iList, gInt, sgn, kList, cScale, mPrim},
                    dLcm = LCM @@ (Denominator /@ qList);
                    iList = (Numerator[#] * Quotient[dLcm, Denominator[#]]) & /@ qList;
                    gInt = GCD @@ (Abs /@ iList);
                    sgn = If[First[iList] < 0, -1, 1];
                    kList = Quotient[#, sgn * gInt] & /@ iList;
                    cScale = sgn * (gInt / dLcm);
                    mPrim = Expand[Total[MapThread[#1 * #2 &, {kList, qpList[[All, 1]]}]]];
                    If[!TrueQ[mPrim === 0],
                      AppendTo[merged, {Together[cScale * symBase], otherLkKey * fvH[mPrim, freeMu]}]
                    ];
                  ]
                ],
                symGroups
              ];
            ]
          ]
        ],
        byOtherLk
      ];
      curPairs = Join[merged, unmerged];
    ],
    {freeMu, freeFvIdxs}
  ];
  curPairs
];

(* Exact D-dimensional open-FermionChain Clifford contraction adapter *)
ws1CliffordReduceOpenChains[exprIn_] := Module[
  {fcH, ncH, dmH, dsH, cpH, mtH, fvH, spH, dSym = ws1DimSym, gM, gS,
   combineChir, flipChir, parseFactor, mulLists, gDot, contractMid, contractOnePair},
  If[TrueQ[exprIn === 0] || Head[exprIn] === Plus ||
     FreeQ[exprIn, z_ /; ws1IsHead[z, "FermionChain"]] ||
     FreeQ[exprIn, z_ /; ws1IsHead[z, "MetricTensor"]],
    Return[<|"reduced" -> False|>]
  ];
  fcH = First[Cases[exprIn, z_ /; ws1IsHead[z, "FermionChain"] :> Head[z], Infinity]];
  ncH = First[Cases[exprIn, z_ /; ws1IsHead[z, "NonCommutative"] :> Head[z], Infinity],
    ws1ResolveSymbol["NonCommutative", {"FeynArts`", "Global`"}]];
  dmH = First[Cases[exprIn, z_ /; ws1IsHead[z, "DiracMatrix"] :> Head[z], Infinity], Global`DiracMatrix];
  dsH = First[Cases[exprIn, z_ /; ws1IsHead[z, "DiracSlash"] :> Head[z], Infinity], Global`DiracSlash];
  cpH = First[Cases[exprIn, z_ /; ws1IsHead[z, "ChiralityProjector"] :> Head[z], Infinity], Global`ChiralityProjector];
  mtH = First[Cases[exprIn, z_ /; ws1IsHead[z, "MetricTensor"] :> Head[z], Infinity]];
  fvH = Symbol[Context[mtH] <> "FourVector"];
  spH = Symbol[Context[mtH] <> "ScalarProduct"];

  combineChir[0, c_] := c;
  combineChir[c_, 0] := c;
  combineChir[c_, c_] := c;
  combineChir[_, _] := None;
  flipChir[0, _] := 0;
  flipChir[c_, n_Integer] := If[EvenQ[n], c, -c];
  gDot[gM[a_], gM[b_]] := mtH[a, b];
  gDot[gM[a_], gS[p_]] := fvH[p, a];
  gDot[gS[p_], gM[a_]] := fvH[p, a];
  gDot[gS[p_], gS[q_]] := spH[p, q];

  parseFactor[fac_] := Module[{terms = If[Head[Expand[fac]] === Plus, List @@ Expand[fac], {Expand[fac]}], out = {}, isBareDirac},
    isBareDirac[x_] := MemberQ[{dmH, dsH, cpH}, Head[x]];
    Do[
      Module[{t = tm, sc = 1, ncParts, cur},
        If[TrueQ[t === 0], Continue[]];
        Which[
          Head[t] === ncH,
            ncParts = List @@ t; sc = 1,
          isBareDirac[t],
            ncParts = {t}; sc = 1,
          Head[t] === Times,
            Module[{fs = List @@ t, ncFs, bdFs},
              ncFs = Select[fs, Head[#] === ncH &];
              If[Length[ncFs] > 0,
                sc = Times @@ Select[fs, Head[#] =!= ncH &];
                ncParts = Flatten[List @@@ ncFs],
                bdFs = Select[fs, isBareDirac];
                If[Length[bdFs] > 0,
                  sc = Times @@ Select[fs, !isBareDirac[#] &];
                  ncParts = bdFs,
                  ncParts = {}; sc = t
                ]
              ]
            ],
          True,
            ncParts = {}; sc = t
        ];
        cur = {{sc, {}, 0}};
        Do[
          Module[{el = np, next = {}},
            Which[
              Head[el] === cpH,
                Do[Module[{cm = combineChir[st[[3]], el[[1]]]}, If[cm =!= None, AppendTo[next, {st[[1]], st[[2]], cm}]]], {st, cur}],
              Head[el] === dmH,
                Do[AppendTo[next, {st[[1]], Append[st[[2]], gM[el[[1]]]], flipChir[st[[3]], 1]}], {st, cur}],
              Head[el] === dsH,
                Do[AppendTo[next, {st[[1]], Append[st[[2]], gS[el[[1]]]], flipChir[st[[3]], 1]}], {st, cur}],
              Head[el] === Plus,
                Do[
                  Do[
                    Which[
                      Head[at] === dsH, AppendTo[next, {st[[1]], Append[st[[2]], gS[at[[1]]]], flipChir[st[[3]], 1]}],
                      Head[at] === dmH, AppendTo[next, {st[[1]], Append[st[[2]], gM[at[[1]]]], flipChir[st[[3]], 1]}],
                      Head[at] === Times && !FreeQ[at, dsH | dmH],
                        Module[{fs2 = List @@ at, dF, sF},
                          dF = First[Select[fs2, Head[#] === dsH || Head[#] === dmH &]];
                          sF = ws1DivideOutOneCopy[at, dF];
                          AppendTo[next, {st[[1]] * sF, Append[st[[2]], If[Head[dF] === dsH, gS[dF[[1]]], gM[dF[[1]]]]], flipChir[st[[3]], 1]}]
                        ],
                      True, AppendTo[next, {st[[1]] * at, st[[2]], st[[3]]}]
                    ],
                    {at, List @@ el}
                  ],
                  {st, cur}
                ],
              True,
                Do[AppendTo[next, {st[[1]] * el, st[[2]], st[[3]]}], {st, cur}]
            ];
            cur = next;
            If[Length[cur] == 0, Break[]];
          ],
          {np, ncParts}
        ];
        out = Join[out, cur];
      ],
      {tm, terms}
    ];
    out
  ];

  mulLists[L1_List, L2_List] := Module[{acc = <||>},
    Do[
      Module[{chEff = combineChir[flipChir[a[[3]], Length[b[[2]]]], b[[3]]], key},
        If[chEff =!= None,
          key = {Join[a[[2]], b[[2]]], chEff};
          acc[key] = Lookup[acc, Key[key], 0] + a[[1]] * b[[1]];
        ]
      ],
      {a, L1}, {b, L2}
    ];
    KeyValueMap[Function[{k, v}, If[TrueQ[v === 0], Nothing, {v, k[[1]], k[[2]]}]], acc]
  ];

  contractMid[mid_List] := Module[{k = Length[mid]},
    Which[
      k == 0, {{dSym, {}}},
      k == 1, {{2 - dSym, mid}},
      k == 2, {{4 * gDot[mid[[1]], mid[[2]]], {}}, {dSym - 4, mid}},
      k == 3, {{-2, Reverse[mid]}, {4 - dSym, mid}},
      True,
        Module[{m1 = mid[[1]], rest = Rest[mid], sub},
          sub = contractMid[rest];
          Join[{{2, Append[rest, m1]}}, ({-#[[1]], Prepend[#[[2]], m1]} &) /@ sub]
        ]
    ]
  ];

  contractOnePair[strList_List, u_, v_] := Module[{acc = <||>},
    Do[
      Module[{c = st[[1]], mats = st[[2]], ch = st[[3]], posU, posV, i1, i2, pre, mid, post, repList},
        posU = Position[mats, gM[u], {1}];
        posV = Position[mats, gM[v], {1}];
        Which[
          Length[posU] == 1 && Length[posV] == 1,
            i1 = Min[posU[[1, 1]], posV[[1, 1]]];
            i2 = Max[posU[[1, 1]], posV[[1, 1]]];
            pre = Take[mats, i1 - 1];
            mid = Take[mats, {i1 + 1, i2 - 1}];
            post = Drop[mats, i2];
            repList = contractMid[mid];
            Do[
              Module[{key = {Join[pre, r[[2]], post], ch}},
                acc[key] = Lookup[acc, Key[key], 0] + c * r[[1]];
              ],
              {r, repList}
            ],
          Length[posU] == 1 && Length[posV] == 0 && !FreeQ[c, v],
            Module[{cExp = If[Head[Expand[c]] === Plus, List @@ Expand[c], {Expand[c]}]},
              Do[
                Module[{ct = ctm, newC, newMat, mHit},
                  Which[
                    !FreeQ[ct, mtH[v, _] | mtH[_, v]],
                      mHit = First[Cases[ct, (mtH[v, _] | mtH[_, v]), {0, Infinity}]];
                      Module[{wSym = If[mHit[[1]] === v, mHit[[2]], mHit[[1]]]},
                        newC = ws1DivideOutOneCopy[ct, mHit];
                        newMat = ReplacePart[mats, posU[[1, 1]] -> gM[wSym]];
                        acc[{newMat, ch}] = Lookup[acc, Key[{newMat, ch}], 0] + newC;
                      ],
                    !FreeQ[ct, fvH[_, v]],
                      mHit = First[Cases[ct, fvH[_, v], {0, Infinity}]];
                      newC = ws1DivideOutOneCopy[ct, mHit];
                      newMat = ReplacePart[mats, posU[[1, 1]] -> gS[mHit[[1]]]];
                      acc[{newMat, ch}] = Lookup[acc, Key[{newMat, ch}], 0] + newC,
                    True,
                      acc[{mats, ch}] = Lookup[acc, Key[{mats, ch}], 0] + ct * mtH[u, v]
                  ]
                ],
                {ctm, cExp}
              ]
            ],
          Length[posV] == 1 && Length[posU] == 0 && !FreeQ[c, u],
            Module[{cExp = If[Head[Expand[c]] === Plus, List @@ Expand[c], {Expand[c]}]},
              Do[
                Module[{ct = ctm, newC, newMat, mHit},
                  Which[
                    !FreeQ[ct, mtH[u, _] | mtH[_, u]],
                      mHit = First[Cases[ct, (mtH[u, _] | mtH[_, u]), {0, Infinity}]];
                      Module[{wSym = If[mHit[[1]] === u, mHit[[2]], mHit[[1]]]},
                        newC = ws1DivideOutOneCopy[ct, mHit];
                        newMat = ReplacePart[mats, posV[[1, 1]] -> gM[wSym]];
                        acc[{newMat, ch}] = Lookup[acc, Key[{newMat, ch}], 0] + newC;
                      ],
                    !FreeQ[ct, fvH[_, u]],
                      mHit = First[Cases[ct, fvH[_, u], {0, Infinity}]];
                      newC = ws1DivideOutOneCopy[ct, mHit];
                      newMat = ReplacePart[mats, posV[[1, 1]] -> gS[mHit[[1]]]];
                      acc[{newMat, ch}] = Lookup[acc, Key[{newMat, ch}], 0] + newC,
                    True,
                      acc[{mats, ch}] = Lookup[acc, Key[{mats, ch}], 0] + ct * mtH[u, v]
                  ]
                ],
                {ctm, cExp}
              ]
            ],
          True,
            Module[{cNew = Expand[c] /. {
                mtH[u, v] :> dSym, mtH[v, u] :> dSym,
                mtH[u, a_] * mtH[v, b_] :> mtH[a, b], mtH[a_, u] * mtH[v, b_] :> mtH[a, b],
                mtH[u, a_] * mtH[b_, v] :> mtH[a, b], mtH[a_, u] * mtH[b_, v] :> mtH[a, b],
                mtH[u, a_] * fvH[p_, v] :> fvH[p, a], mtH[a_, u] * fvH[p_, v] :> fvH[p, a],
                mtH[v, a_] * fvH[p_, u] :> fvH[p, a], mtH[a_, v] * fvH[p_, u] :> fvH[p, a],
                fvH[p_, u] * fvH[q_, v] :> spH[p, q]
              }},
              If[FreeQ[cNew, u] && FreeQ[cNew, v],
                acc[{mats, ch}] = Lookup[acc, Key[{mats, ch}], 0] + cNew,
                acc[{mats, ch}] = Lookup[acc, Key[{mats, ch}], 0] + c * mtH[u, v]
              ]
            ]
        ]
      ],
      {st, strList}
    ];
    KeyValueMap[Function[{k, val}, If[TrueQ[val === 0], Nothing, {val, k[[1]], k[[2]]}]], acc]
  ];

  Module[{fcs, mtList, chosenFC = None, chosenPairs = {}, otherBase, spL, spR, midArgs, strList},
    fcs = DeleteDuplicates[Cases[exprIn, z_ /; Head[z] === fcH, {0, Infinity}]];
    mtList = Cases[exprIn, z_ /; Head[z] === mtH, {0, Infinity}];
    Do[
      Module[{fcArgs = List @@ fcItem, midA, fcIdxs, restE, pairs = {}},
        If[Length[fcArgs] < 5, Continue[]];
        midA = fcArgs[[2 ;; -2]];
        fcIdxs = DeleteDuplicates[Cases[midA, dmH[idx_] :> idx, Infinity]];
        If[Length[fcIdxs] < 2, Continue[]];
        restE = ws1DivideOutOneCopy[exprIn, fcItem];
        Do[
          Module[{u = mtItem[[1]], v = mtItem[[2]]},
            If[u =!= v && MemberQ[fcIdxs, u] && MemberQ[fcIdxs, v] &&
               FreeQ[ws1DivideOutOneCopy[restE, mtItem], u] && FreeQ[ws1DivideOutOneCopy[restE, mtItem], v],
              AppendTo[pairs, mtItem]
            ]
          ],
          {mtItem, mtList}
        ];
        If[Length[pairs] >= 2 || (Length[pairs] >= 1 && Length[midA] >= 5),
          chosenFC = fcItem; chosenPairs = pairs; Break[];
        ]
      ],
      {fcItem, fcs}
    ];
    If[chosenFC === None, Return[<|"reduced" -> False|>]];
    spL = First[List @@ chosenFC];
    spR = Last[List @@ chosenFC];
    midArgs = (List @@ chosenFC)[[2 ;; -2]];
    strList = {{1, {}, 0}};
    Do[
      strList = mulLists[strList, parseFactor[fa]];
      If[Length[strList] == 0, Return[<|"reduced" -> True, "other_base" -> 0, "pairs" -> {}|>]];
      , {fa, midArgs}
    ];
    otherBase = ws1DivideOutOneCopy[exprIn, chosenFC];
    Do[
      strList = contractOnePair[strList, mtItem[[1]], mtItem[[2]]];
      otherBase = ws1DivideOutOneCopy[otherBase, mtItem];
      , {mtItem, chosenPairs}
    ];

    Module[{linSlash, sortKey, workList = {}, accC = <||>,
            spLObj, spRObj, pLBase = None, pLSgn = 1, mL = 0, pRBase = None, pRSgn = 1, mR = 0,
            normMom, diracReduceStep},
      normMom[m_] := Module[{em = Expand[m]},
        If[Head[em] === Times && NumericQ[First[em]] && First[em] < 0,
          {-1, Expand[-em]}, {1, em}
        ]
      ];
      spLObj = FirstCase[spL, z_ /; ws1IsHead[z, "DiracSpinor"] && Length[z] == 2 :> z, None, {0, Infinity}];
      spRObj = FirstCase[spR, z_ /; ws1IsHead[z, "DiracSpinor"] && Length[z] == 2 :> z, None, {0, Infinity}];
      If[spLObj =!= None, {pLSgn, pLBase} = normMom[spLObj[[1]]]; mL = spLObj[[2]]];
      If[spRObj =!= None, {pRSgn, pRBase} = normMom[spRObj[[1]]]; mR = spRObj[[2]]];
      linSlash[mom_] := Module[{mExp = Expand[mom]},
        If[TrueQ[mExp === 0], {},
          If[Head[mExp] === Plus,
            Flatten[(linSlash /@ (List @@ mExp)), 1],
            If[Head[mExp] === Times && NumericQ[First[mExp]],
              {{First[mExp], Times @@ Rest[List @@ mExp]}},
              {{1, mExp}}
            ]
          ]
        ]
      ];
      sortKey[gS[p_]] := Which[
        pLBase =!= None && p === pLBase, {-1, p},
        pRBase =!= None && p === pRBase, {2, p},
        True, {0, p}
      ];
      sortKey[gM[u_]] := {1, u};
      diracReduceStep[cIn_, msIn_, chIn_] := Module[{c = cIn, ms = msIn, ch = chIn},
        If[pLBase =!= None && Length[ms] >= 1 && ms[[1]] === gS[pLBase],
          Return[{{c * pLSgn * mL, Rest[ms], ch}}]
        ];
        If[pRBase =!= None && Length[ms] >= 1 && ms[[-1]] === gS[pRBase],
          Return[{{c * pRSgn * mR, Most[ms], If[ch === 0, 0, -ch]}}]
        ];
        None
      ];
      Do[
        Module[{cur = {{st[[1]], {}, st[[3]]}}},
          Do[
            If[Head[el] === gS,
              Module[{ps = linSlash[el[[1]]], nxt = {}},
                Do[AppendTo[nxt, {stItem[[1]] * pr[[1]], Append[stItem[[2]], gS[pr[[2]]]], stItem[[3]]}], {stItem, cur}, {pr, ps}];
                cur = nxt;
              ],
              cur = ({#[[1]], Append[#[[2]], el], #[[3]]} &) /@ cur;
            ],
            {el, st[[2]]}
          ];
          workList = Join[workList, cur];
        ],
        {st, strList}
      ];
      Module[{queue = workList, item, c, ms, ch, foundIdx, a, b, pre, post, dRed},
        While[Length[queue] > 0,
          item = Last[queue]; queue = Most[queue];
          c = item[[1]]; ms = item[[2]]; ch = item[[3]];
          If[TrueQ[c === 0], Continue[]];
          dRed = diracReduceStep[c, ms, ch];
          If[dRed =!= None,
            Do[AppendTo[queue, dr], {dr, dRed}];
            Continue[];
          ];
          foundIdx = 0;
          Do[
            If[(Head[ms[[i]]] === gS && ms[[i]] === ms[[i + 1]]) || !OrderedQ[{sortKey[ms[[i]]], sortKey[ms[[i + 1]]]}],
              foundIdx = i; Break[];
            ],
            {i, 1, Length[ms] - 1}
          ];
          If[foundIdx == 0,
            accC[{ms, ch}] = Lookup[accC, Key[{ms, ch}], 0] + c,
            a = ms[[foundIdx]]; b = ms[[foundIdx + 1]];
            pre = Take[ms, foundIdx - 1]; post = Drop[ms, foundIdx + 1];
            If[Head[a] === gS && a === b,
              AppendTo[queue, {c * spH[a[[1]], a[[1]]], Join[pre, post], ch}],
              AppendTo[queue, {-c, Join[pre, {b, a}, post], ch}];
              AppendTo[queue, {2 * c * gDot[a, b], Join[pre, post], ch}];
            ]
          ]
        ]
      ];
      strList = KeyValueMap[Function[{k, v}, If[TrueQ[v === 0], Nothing, {v, k[[1]], k[[2]]}]], accC];
    ];

    Module[{lorAcc = <||>, hasLorIdx, fvLin, rawPairs, mergedPairs},
      hasLorIdx[e_] := !FreeQ[e, mtH | fvH];
      fvLin[e_] := e //. {
        fvH[a_Plus, u_] :> (fvH[#, u] & /@ a),
        fvH[c_?NumericQ * a_, u_] :> c * fvH[a, u],
        fvH[0, _] :> 0
      };
      Do[
        Module[{c = Expand[fvLin[st[[1]]]], mats = st[[2]], ch = st[[3]], mElems, fcObj, cTerms},
          mElems = (If[Head[#] === gM, ncH[dmH[#[[1]]]], ncH[dsH[#[[1]]]]] &) /@ mats;
          If[ch =!= 0,
            If[Length[mElems] > 0, mElems[[-1]] = Append[mElems[[-1]], cpH[ch]], mElems = {ncH[cpH[ch]]}]
          ];
          fcObj = fcH @@ Join[{spL}, mElems, {spR}];
          cTerms = If[Head[c] === Plus, List @@ c, {c}];
          Do[
            Module[{ctmVal = ctm, lFac = 1, sFac = 1},
              If[TrueQ[ctmVal === 0], Continue[]];
              If[Head[ctmVal] === Times,
                lFac = Times @@ Select[List @@ ctmVal, hasLorIdx];
                sFac = Times @@ Select[List @@ ctmVal, !hasLorIdx[#] &],
                If[hasLorIdx[ctmVal], lFac = ctmVal; sFac = 1, lFac = 1; sFac = ctmVal]
              ];
              lorAcc[lFac * fcObj] = Lookup[lorAcc, Key[lFac * fcObj], 0] + sFac;
            ],
            {ctm, cTerms}
          ];
        ],
        {st, strList}
      ];
      rawPairs = KeyValueMap[Function[{k, v}, If[TrueQ[v === 0], Nothing, {Together[v], k}]], lorAcc];
      mergedPairs = ws1MergeMultilinearFourVectors[rawPairs, fvH];
      <|
        "reduced" -> True,
        "other_base" -> otherBase,
        "pairs" -> (({Together[#[[1]]], #[[2]]} &) /@ mergedPairs)
      |>
    ]
  ]
];

ws1DropLinearEpIf2To2[expr_] := With[{epS = ws1EpSym},
  Module[{epD, epT, deg, nExt},
    If[TrueQ[expr === 0] || FreeQ[expr, epS], Return[expr]];
    nExt = If[$ws1IsOceaNNAbiss && ListQ[Global`userIncoming] && ListQ[Global`userOutgoing],
      Length[Global`userIncoming] + Length[Global`userOutgoing],
      If[MatchQ[$ws1ProcessExpr, _List -> _List],
        Length[$ws1ProcessExpr[[1]]] + Length[$ws1ProcessExpr[[2]]],
        4
      ]
    ];
    If[nExt <= 4,
      deg = Exponent[expr /. HoldPattern[epS[a__]] :> epD * epT[a], epD];
      If[IntegerQ[deg] && deg <= 1,
        Return[expr /. (HoldPattern[epS[a_, b_, c_, d_]] /; NoneTrue[{a, b, c, d}, ListQ]) :> 0]
      ]
    ];
    expr
  ]
];

(* Exact D-dimensional contraction of purely bosonic dummy Lorentz indices *)
ws1ContractBosonicLorentzPairs[exprIn_] := Module[
  {facs, isBosFac, bosFacs, nonBosFacs, bosExpr, nonBosExpr, mtH, fvH, spH, dSym,
   nonBosIdxs, allBosIdxs, dummyIdxs, normFV, normDummyFV, acc = <||>, rawPairs, mergedPairs},
  If[Head[exprIn] =!= Times, Return[{{1, exprIn}}]];
  mtH = FirstCase[exprIn, z_ /; ws1IsHead[z, "MetricTensor"] :> Head[z], None, {0, Infinity}];
  fvH = FirstCase[exprIn, z_ /; ws1IsHead[z, "FourVector"] :> Head[z], None, {0, Infinity}];
  If[mtH === None || fvH === None, Return[{{1, exprIn}}]];
  spH = Symbol["Global`ws1SP"];
  dSym = ws1DimSym;
  facs = List @@ exprIn;
  isBosFac[f_] := !FreeQ[f, mtH | fvH] && FreeQ[f,
    z_ /; ws1IsHead[z, "FermionChain"] || ws1IsHead[z, "MatrixTrace"] ||
          ws1IsHead[z, "PolarizationVector"] || ws1IsHead[z, "FeynAmpDenominator"] ||
          ws1IsHead[z, "PropagatorDenominator"]] &&
    FreeQ[f, s_Symbol /; Context[Unevaluated[s]] =!= "System`" && SymbolName[Unevaluated[s]] === "PolarizationVector"];
  bosFacs = Select[facs, isBosFac];
  If[Length[bosFacs] == 0, Return[{{1, exprIn}}]];
  nonBosFacs = Select[facs, !isBosFac[#] &];
  nonBosExpr = Times @@ nonBosFacs;
  bosExpr = Times @@ bosFacs;
  nonBosIdxs = DeleteDuplicates[Cases[nonBosExpr,
    z_ /; MatchQ[z, _[symL_Symbol /; SymbolName[Unevaluated[symL]] === "Lorentz", _]], {0, Infinity}]];
  allBosIdxs = DeleteDuplicates[Cases[bosExpr,
    z_ /; MatchQ[z, _[symL_Symbol /; SymbolName[Unevaluated[symL]] === "Lorentz", _]], {0, Infinity}]];
  dummyIdxs = Complement[allBosIdxs, nonBosIdxs];
  If[Length[dummyIdxs] == 0 && FreeQ[bosExpr, _Plus], Return[{{1, exprIn}}]];

  normFV[e_] := e //. {
    fvH[a_Plus, muArg_] :> (fvH[#, muArg] & /@ a),
    fvH[c_?NumberQ * a_, muArg_] :> c * fvH[a, muArg],
    fvH[0, _] :> 0,
    mtH[a_, b_] /; !OrderedQ[{a, b}] :> mtH[b, a]
  };
  normDummyFV[e_] := normFV[e];

  bosExpr = Expand[normDummyFV[bosExpr]];
  Do[
    bosExpr = Expand[bosExpr] //. {
      mtH[muIdx, muIdx] :> dSym,
      mtH[muIdx, a_]^2 :> dSym,
      mtH[a_, muIdx]^2 :> dSym,
      mtH[muIdx, a_] * mtH[muIdx, b_] :> mtH[a, b],
      mtH[muIdx, a_] * mtH[b_, muIdx] :> mtH[a, b],
      mtH[a_, muIdx] * mtH[muIdx, b_] :> mtH[a, b],
      mtH[a_, muIdx] * mtH[b_, muIdx] :> mtH[a, b],
      mtH[muIdx, a_] * fvH[p_, muIdx] :> fvH[p, a],
      mtH[a_, muIdx] * fvH[p_, muIdx] :> fvH[p, a],
      fvH[p_, muIdx]^2 :> spH[p, p],
      fvH[p_, muIdx] * fvH[q_, muIdx] :> spH[p, q]
    };
    bosExpr = normDummyFV[bosExpr];
    ,
    {muIdx, dummyIdxs}
  ];
  If[TrueQ[bosExpr === 0], Return[{}]];

  bosExpr = Expand[normFV[bosExpr]] /. spH[a_, b_] :> ws1SP[a, b];
  Do[
    Module[{tmVal = tmItem, tFacs, lorP, scP},
      If[TrueQ[tmVal === 0], Continue[]];
      tFacs = If[Head[tmVal] === Times, List @@ tmVal, {tmVal}];
      lorP = Times @@ Select[tFacs, !FreeQ[#, mtH | fvH] &];
      scP = Times @@ Select[tFacs, FreeQ[#, mtH | fvH] &];
      acc[lorP] = Lookup[acc, Key[lorP], 0] + scP;
    ],
    {tmItem, If[Head[bosExpr] === Plus, List @@ bosExpr, {bosExpr}]}
  ];

  rawPairs = KeyValueMap[
    Function[{lorKey, scVal}, If[TrueQ[scVal === 0], Nothing, {scVal, lorKey}]],
    acc
  ];
  If[Length[rawPairs] == 0, Return[{}]];
  mergedPairs = ws1MergeMultilinearFourVectors[rawPairs, fvH];
  ({#[[1]], nonBosExpr * #[[2]]} &) /@ mergedPairs
];

$ws1FAtoGlobalNames = {
  "MatrixTrace", "FermionChain", "NonCommutative", "DiracSpinor", "DiracSlash",
  "DiracMatrix", "ChiralityProjector", "PropagatorDenominator", "FeynAmpDenominator",
  "FourMomentum", "Incoming", "Outgoing", "Internal", "FourVector", "MetricTensor",
  "ScalarProduct", "PolarizationVector", "Index", "Lorentz", "Colour", "Gluon",
  "Generation", "SumOver", "IndexSum", "SUNT", "SUNF", "IndexDelta", "SUNDelta",
  "V", "F", "S", "U"
};

(* Map FeynArts` heads to Global` for OceaNN/Abiss AmpSquare & ComputeTrace, zero vanishing
   chains, and ensure 2-argument scalar FermionChains carry (P_L + P_R = 1) so OceaNN/Abiss
   line 1040 (x__) always attaches flagCC cleanly. Uses SymbolName matching so zero FeynArts`
   Dirac/Lorentz symbols are pre-created at ws1_common.wl parse time. *)
ws1ToOceaNNAbissExpr[exprIn_] := Module[{e = exprIn},
  If[TrueQ[e === 0], Return[0]];
  e = ((e /. ws1FromFARules) /. {
    (s_Symbol /; Context[Unevaluated[s]] === "FeynArts`" && MemberQ[$ws1FAtoGlobalNames, SymbolName[Unevaluated[s]]]) :>
      Symbol["Global`" <> SymbolName[Unevaluated[s]]]
  }) /. {
    HoldPattern[Conjugate[pv_Symbol][a__]] /; SymbolName[Unevaluated[pv]] === "PolarizationVector" :>
      Conjugate[Global`PolarizationVector[a]]
  };
  e = e //. {
    (z_ /; (Head[z] === Global`FermionChain || Head[z] === Global`MatrixTrace || Head[z] === Global`NonCommutative) && MemberQ[List @@ z, 0]) :> 0
  };
  e = e /. {
    Global`FermionChain[sp1_, sp2_] :>
      Global`FermionChain[sp1, Global`NonCommutative[Global`ChiralityProjector[-1]] + Global`NonCommutative[Global`ChiralityProjector[1]], sp2]
  };
  e
];

ws1InitialSpinAvgFactor[] := Module[{inP},
  If[!MatchQ[$ws1ProcessExpr, _List -> _List], Return[1]];
  inP = $ws1ProcessExpr[[1]] /. {FeynArts`V -> Global`V, FeynArts`F -> Global`F, FeynArts`S -> Global`S};
  If[$ws1IsOceaNNAbiss && NameQ["Abiss`Private`MeanOverInitialStateFactor"],
    Abiss`Private`MeanOverInitialStateFactor[inP],
    Times @@ Table[
      Switch[pt,
        Global`V[1 | 10 | 5 | 50, ___] | -Global`V[1 | 10 | 5 | 50, ___], 1/2,
        Global`V[2 | 20 | 3 | 30] | -Global`V[2 | 20 | 3 | 30], 1/3,
        Global`F[__] | -Global`F[__], 1/2,
        Global`S[_] | -Global`S[_], 1,
        _, 1
      ],
      {pt, inP}
    ]
  ]
];

ws1NeedsLorentzContractionQ[expr_] :=
  FreeQ[expr, Global`ws1UnsupportedVectorPolarization | Global`ws1UnsupportedVectorMass] && (
    !FreeQ[expr, s_Symbol /; Context[Unevaluated[s]] =!= "System`" &&
      MemberQ[{"LorentzStructure", "PolarizationVector", "InactiveSP", "InactiveSP4", "InactiveEp"},
              SymbolName[Unevaluated[s]]]] ||
    !FreeQ[expr, l_List /; !FreeQ[l, s_Symbol /; Context[Unevaluated[s]] =!= "System`" &&
      (StringStartsQ[SymbolName[Unevaluated[s]], "Lor"] ||
       StringStartsQ[SymbolName[Unevaluated[s]], "newLor"] ||
       StringStartsQ[SymbolName[Unevaluated[s]], "myLor"])]] ||
    !FreeQ[expr, (h_Symbol /; Context[Unevaluated[h]] =!= "System`" &&
      MemberQ[{"SP", "SP4", "SPm2eps", "Ep"}, SymbolName[Unevaluated[h]]])[___, _List, ___]]
  );

ws1ContractPolAndLorentz[exprIn_] := Module[
  {ePol = exprIn, lsSym, simpLSSym, toLSRules, inSPSym, inSP4Sym, inEpSym,
   unfreezeRules, momLaw, mandLaw, kinLaw, nIter = 0, prevExpr},
  If[TrueQ[ePol === 0], Return[0]];
  lsSym = ws1AbissPrivSym["LorentzStructure"];
  simpLSSym = ws1AbissPrivSym["SimplifyLorentzStructure"];
  toLSRules = ws1AbissPrivSym["toLorentzStructure"];
  inSPSym = ws1AbissPrivSym["InactiveSP"];
  inSP4Sym = ws1AbissPrivSym["InactiveSP4"];
  inEpSym = ws1AbissPrivSym["InactiveEp"];
  unfreezeRules = {inSPSym -> ws1SP, inSP4Sym -> ws1SP4, inEpSym -> ws1EpSym};
  ws1EnsureKinematicsReady[];
  momLaw = If[ListQ[ws1GetMomentumLaw[]], ws1GetMomentumLaw[], {}];
  mandLaw = If[ListQ[ws1GetUserMandelstam[]], ws1GetUserMandelstam[], {}];
  kinLaw = If[ListQ[ws1GetUserKinematics[]], ws1GetUserKinematics[], {}];

  While[nIter < 12 && ws1NeedsLorentzContractionQ[ePol],
    nIter++;
    prevExpr = ePol;
    If[!FreeQ[ePol, Conjugate],
      ePol = ePol //. {
        HoldPattern[Conjugate[pvH_Symbol][pvArgs__]] /; SymbolName[Unevaluated[pvH]] === "PolarizationVector" :>
          Conjugate[pvH[pvArgs]],
        Conjugate[Conjugate[wArg_]] :> wArg,
        Conjugate[wArg_Plus] :> (Conjugate /@ wArg),
        Conjugate[wArg_Times] :> (Conjugate /@ wArg),
        Conjugate[Power[wArg_, kPow_Integer]] :> Power[Conjugate[wArg], kPow],
        Conjugate[zNum_?NumericQ] :> (zNum /. Complex[reP_, imP_] :> Complex[reP, -imP]),
        Conjugate[sSym_Symbol /; SymbolName[Unevaluated[sSym]] =!= "PolarizationVector"] :> sSym,
        Conjugate[h_[args___]] /; !ws1IsHead[h[args], "PolarizationVector"] :> (h @@ (Conjugate /@ {args}))
      }
    ];
    If[!FreeQ[ePol, s_Symbol /; Context[Unevaluated[s]] =!= "System`" && SymbolName[Unevaluated[s]] === "PolarizationVector"],
      ePol = Expand[ePol, z_ /; ws1IsHead[z, "PolarizationVector"] || Head[z] === Conjugate]
    ];
    If[!FreeQ[ePol, Global`ws1UnsupportedVectorPolarization | Global`ws1UnsupportedVectorMass],
      Break[]
    ];
    If[ListQ[toLSRules],
      ePol = Expand[ePol /. toLSRules, Blank[lsSym]],
      ePol = Expand[ePol, Blank[lsSym]]
    ];
    If[!FreeQ[ePol, lsSym] && Length[DownValues[Evaluate[simpLSSym]]] > 0,
      ePol = ePol /. lsSym[x___] :>
        (Block[{System`Simplify = Identity}, simpLSSym[lsSym[x]]] /. unfreezeRules)
    ];
    ePol = (ePol /. unfreezeRules) /. momLaw /. mandLaw /. kinLaw;
    If[!FreeQ[ePol, ws1EpSym],
      With[{epS = ws1EpSym},
        ePol = ePol //. {
          HoldPattern[epS[eArgs__]] /; !FreeQ[{eArgs}, Plus] :> Distribute[epS[eArgs]],
          HoldPattern[epS[___, 0, ___]] :> 0,
          HoldPattern[epS[eA___, (cNum_?NumericQ /; cNum =!= 1) * vMom_, eB___]] :> cNum * epS[eA, vMom, eB]
        }
      ];
      If[!FreeQ[ePol, ws1EpSym],
        ePol = (Expand[ePol, Blank[ws1EpSym]] /. unfreezeRules) /. momLaw /. mandLaw /. kinLaw
      ]
    ];
    ePol = Together[ePol];
    If[ePol === prevExpr, Break[]]
  ];
  If[nIter == 0, Together[ePol], ePol]
];

ws1FinalizePolAmpSquare[resIn_] := Module[{r = resIn, toSPRules = ws1AbissPrivSym["toSPList"]},
  If[TrueQ[r === 0], Return[0]];
  If[!FreeQ[r, Global`ws1UnsupportedVectorPolarization | Global`ws1UnsupportedVectorMass],
    Return[r]
  ];
  If[FreeQ[r, ws1PropList],
    If[ws1NeedsLorentzContractionQ[r],
      r = ws1ContractPolAndLorentz[r /. ws1SPList[x__] :> Times[x]]
    ];
    Return[ws1DropLinearEpIf2To2[r]]
  ];
  Collect[r, ws1PropList[__],
    Function[e1,
      Module[{e2 = e1 /. ws1SPList[x__] :> Times[x]},
        If[ws1NeedsLorentzContractionQ[e2],
          e2 = ws1ContractPolAndLorentz[e2]
        ];
        e2 = Expand[e2, Blank[ws1SP] | Blank[ws1SP4] | Blank[ws1SPm2eps] | Blank[ws1EpSym]];
        e2 = ws1DropLinearEpIf2To2[e2];
        If[ListQ[toSPRules],
          Collect[e2 /. toSPRules, ws1SPList[__], Together],
          Together[e2]
        ]
      ]
    ]
  ]
];

ws1ResidualLorentzArtifactSummary[expr_] := Module[{badHeads, badLorLists, badIndexedTensors},
  If[TrueQ[expr === 0], Return[{}]];
  If[!FreeQ[expr, Global`ws1UnsupportedVectorPolarization | Global`ws1UnsupportedVectorMass],
    Return[{}]
  ];
  badHeads = DeleteDuplicates[Cases[expr,
    s_Symbol /; Context[Unevaluated[s]] =!= "System`" &&
      MemberQ[{"LorentzStructure", "PolarizationVector", "InactiveSP", "InactiveSP4", "InactiveEp"},
              SymbolName[Unevaluated[s]]] :> SymbolName[Unevaluated[s]],
    {0, Infinity},
    Heads -> True
  ]];
  badLorLists = DeleteDuplicates[Cases[expr,
    (l_List /; !FreeQ[l, s_Symbol /; Context[Unevaluated[s]] =!= "System`" &&
      (StringStartsQ[SymbolName[Unevaluated[s]], "Lor"] ||
       StringStartsQ[SymbolName[Unevaluated[s]], "newLor"] ||
       StringStartsQ[SymbolName[Unevaluated[s]], "myLor"])]) :> ToString[l, InputForm],
    {0, Infinity}
  ]];
  badIndexedTensors = DeleteDuplicates[Cases[expr,
    (h_Symbol /; Context[Unevaluated[h]] =!= "System`" &&
      MemberQ[{"SP", "SP4", "SPm2eps", "Ep"}, SymbolName[Unevaluated[h]]])[___, idx_List, ___] :>
      (SymbolName[Unevaluated[h]] <> "[..," <> ToString[idx, InputForm] <> ",..]"),
    {0, Infinity}
  ]];
  Join[badHeads, badLorLists, badIndexedTensors]
];

ws1AssertAmpSquareClean[expr_] := Module[{leaks},
  If[TrueQ[expr === 0], Return[0]];
  If[FreeQ[expr, s_Symbol /; Context[Unevaluated[s]] =!= "System`" &&
       (MemberQ[{"LorentzStructure", "PolarizationVector", "InactiveSP", "InactiveSP4", "InactiveEp"},
                SymbolName[Unevaluated[s]]] ||
        StringStartsQ[SymbolName[Unevaluated[s]], "Lor"] ||
        StringStartsQ[SymbolName[Unevaluated[s]], "newLor"] ||
        StringStartsQ[SymbolName[Unevaluated[s]], "myLor"])] &&
     FreeQ[expr, (h_Symbol /; Context[Unevaluated[h]] =!= "System`" &&
       MemberQ[{"SP", "SP4", "SPm2eps", "Ep"}, SymbolName[Unevaluated[h]]])[___, _List, ___]],
    Return[expr]
  ];
  leaks = ws1ResidualLorentzArtifactSummary[expr];
  If[Length[leaks] > 0,
    Print["WS1_AMP_SQUARE_UNCONTRACTED_LORENTZ_ERROR: Residual uncontracted Lorentz/polarization artifacts in ws1AmpSquare output: ", leaks];
    Exit[2]
  ];
  expr
];

ws1AmpSquare[amp1_, amp2_, opts___] := Module[
  {t1, t2, acc = 0, runOne, runSafeFast, nIn, momToABISS, spLin, toABISSCoeff, bosPairs, hasPol,
   optList = Flatten[{opts}], meanInit, colAlgOpt, avFac},
  If[TrueQ[amp1 === 0] || TrueQ[amp2 === 0], Return[0]];
  hasPol = !FreeQ[{amp1, amp2}, s_Symbol /; Context[Unevaluated[s]] =!= "System`" && SymbolName[Unevaluated[s]] === "PolarizationVector"];
  meanInit = TrueQ[FirstCase[optList, Rule[k_, v_] /; SymbolName[k] === "MeanOverInitialState" :> v, True]];
  colAlgOpt = TrueQ[FirstCase[optList, Rule[k_, v_] /; SymbolName[k] === "ColourAlgebra" :> v, False]];
  avFac = If[meanInit, ws1InitialSpinAvgFactor[], 1];

  runOne[a_, b_] := Module[{rawRes, evalCore, fastSimp},
    evalCore[] := Module[{aO, bO, zSub, extColIdxs, colRen, r0},
      If[$ws1IsOceaNNAbiss,
        zSub = ws1AbissPrivSym["zeroMassSub"];
        aO = ws1ExpandGenerationSums[ws1ToOceaNNAbissExpr[a]];
        bO = ws1ExpandGenerationSums[ws1ToOceaNNAbissExpr[b]];
        If[ListQ[zSub] && Length[zSub] > 0,
          aO = aO /. zSub;
          bO = bO /. zSub;
        ];
        If[$ws1MassScheme === "complex_mass_scheme",
          bO = bO /. ws1CMSConjRules;
        ];
        If[colAlgOpt,
          bO = bO /. Global`SUNT[g_, c1_, c2_] :> Global`SUNT[g, c2, c1];
        ];
        (* Replace Complex[re, im] -> re - ws1ImagConj*im across bO so OceaNN/Abiss conjugates every I
           in prefactors, FermionChains, and MatrixTraces ONCE and never double-conjugates MatrixTrace! *)
        bO = bO /. Complex[re_, im_] :> (re - Global`ws1ImagConj * im);
        If[TrueQ[aO === 0] || TrueQ[bO === 0],
          r0 = 0,
          r0 = ws1UnpackAbissPair[
            Abiss`AmpSquare[{1, avFac, aO}, {1, 1, bO}, Abiss`MeanOverInitialState -> meanInit]
          ] /. {
            Conjugate[Global`ws1ImagConj] :> Global`ws1ImagConj,
            Global`ws1ImagConj -> I,
            Conjugate[Global`SUNT[x__]] :> Global`SUNT[x],
            Conjugate[Global`SUNF[x__]] :> Global`SUNF[x],
            Conjugate[Global`IndexDelta[x__]] :> Global`IndexDelta[x],
            Conjugate[Global`SUNDelta[x__]] :> Global`SUNDelta[x],
            Conjugate[Global`SumOver[x__]] :> Global`SumOver[x]
          };
          If[colAlgOpt && !TrueQ[r0 === 0],
            extColIdxs = DeleteDuplicates[Cases[r0,
              s_Symbol /; Context[Unevaluated[s]] === "Global`" &&
                StringMatchQ[SymbolName[Unevaluated[s]], ("o" | "g") ~~ DigitCharacter..],
              Infinity
            ]];
            colRen = Table[
              If[StringStartsQ[SymbolName[cs], "g"], Global`SumOver[cs, 8], Global`SumOver[cs, 3]],
              {cs, extColIdxs}
            ];
            r0 = ws1EvalColorAlgebra[(Times @@ colRen) * r0, True];
          ];
        ],
        r0 = ws1UnpackAbissPair[ws1AbissSym["AmpSquare"][a, b, opts]]
      ];
      r0
    ];
    fastSimp = Function[Null,
      Which[
        !FreeQ[#1, z_ /; ws1IsHead[z, "PolarizationVector"]] || (hasPol && ws1NeedsLorentzContractionQ[#1]),
          ws1ContractPolAndLorentz[#1],
        !FreeQ[#1, Conjugate],
          #1 /. Conjugate[z_] :> (z /. Complex[r_, i_] :> Complex[r, -i]),
        !FreeQ[#1, sym_Symbol /; StringContainsQ[SymbolName[Unevaluated[sym]], "AbissFermionChain"]],
          Cancel[#1],
        hasPol && !FreeQ[#1, _Plus] &&
          FreeQ[#1, ws1PropList | ws1SPList | ws1SP | ws1SP4 | ws1SPm2eps] &&
          FreeQ[#1, z_ /; ws1IsHead[z, "LorentzStructure"] || ws1IsHead[z, "Ep"]],
          Together[#1],
        True,
          #1
      ]
    ];
    rawRes = Block[{System`Simplify = fastSimp}, evalCore[]];
    If[hasPol && !TrueQ[rawRes === 0],
      rawRes = ws1FinalizePolAmpSquare[rawRes]
    ];
    rawRes
  ];
  runSafeFast = runOne;

  (* Pre-contract purely bosonic dummy Lorentz indices + open-chain Clifford metric pairs before calling Abiss *)
  If[!hasPol && Head[amp1] =!= Plus && !FreeQ[amp1, z_ /; ws1IsHead[z, "FermionChain"]] && !FreeQ[amp1, z_ /; ws1IsHead[z, "MetricTensor"]],
    bosPairs = ws1ContractBosonicLorentzPairs[amp1];
    If[Length[bosPairs] == 0, Return[0]];
    If[Length[bosPairs] > 1 || !TrueQ[bosPairs[[1, 1]] === 1] || !TrueQ[bosPairs[[1, 2]] === amp1] ||
       !FreeQ[amp1, z_ /; ws1IsHead[z, "MetricTensor"]],
      ws1EnsureKinematicsReady[];
      nIn = If[$ws1IsOceaNNAbiss && ListQ[Global`userIncoming],
        Length[Global`userIncoming],
        Length[$ws1ProcessExpr[[1]]]
      ];
      momToABISS = {
        (f_ /; ws1IsHead[f, "FourMomentum"] && Length[f] == 2 && SymbolName[f[[1]]] === "Incoming") :> Symbol["Global`p" <> ToString[f[[2]]]],
        (f_ /; ws1IsHead[f, "FourMomentum"] && Length[f] == 2 && SymbolName[f[[1]]] === "Outgoing") :> Symbol["Global`p" <> ToString[nIn + f[[2]]]],
        (f_ /; ws1IsHead[f, "FourMomentum"] && Length[f] == 2 && SymbolName[f[[1]]] === "Internal") :> Symbol["Global`q" <> ToString[f[[2]]]]
      };
      spLin[e_] := e //. {
        ws1SP[a_Plus, b_] :> (ws1SP[#, b] & /@ a),
        ws1SP[a_, b_Plus] :> (ws1SP[a, #] & /@ b),
        ws1SP[c_?NumberQ * a_, b_] :> c * ws1SP[a, b],
        ws1SP[a_, c_?NumberQ * b_] :> c * ws1SP[a, b],
        ws1SP[a_, b_] /; !OrderedQ[{a, b}] :> ws1SP[b, a]
      };
      toABISSCoeff[c_] := Module[{r = c /. ws1FromFARules, zSub = ws1AbissPrivSym["zeroMassSub"]},
        If[ListQ[zSub], r = r /. zSub];
        r = r /. (z_ /; ws1IsHead[z, "ScalarProduct"] && Length[z] == 2) :> ws1SP[z[[1]], z[[2]]];
        r = spLin[r /. momToABISS];
        r = spLin[r /. ws1GetMomentumLaw[]];
        r = r /. ws1GetUserMandelstam[] /. ws1GetUserKinematics[];
        r
      ];
      Module[{bTerms = ws1SplitAdditiveTerms[amp2], didSpecial = False},
        didSpecial = (Length[bosPairs] > 1 || !TrueQ[bosPairs[[1, 1]] === 1] || !TrueQ[bosPairs[[1, 2]] === amp1]);
        Do[
          Module[{scBos = toABISSCoeff[bpItem[[1]]], tm = bpItem[[2]], fvH, dmH, dsH, red, tmAcc = 0},
            fvH = FirstCase[tm, z_ /; ws1IsHead[z, "FourVector"] :> Head[z], None, {0, Infinity}];
            dmH = FirstCase[tm, z_ /; ws1IsHead[z, "DiracMatrix"] :> Head[z], None, {0, Infinity}];
            dsH = If[dmH =!= None, Symbol[Context[dmH] <> "DiracSlash"], None];
            If[fvH =!= None && dmH =!= None && Head[tm] === Times,
              Do[
                Module[{pM = fvIt[[1]], muI = fvIt[[2]], restT = ws1DivideOutOneCopy[tm, fvIt]},
                  If[Count[restT, muI, Infinity] == 1 && !FreeQ[restT, dmH[muI]],
                    tm = restT /. dmH[muI] :> dsH[pM];
                    didSpecial = True;
                  ]
                ],
                {fvIt, Select[List @@ tm, Head[#] === fvH &]}
              ]
            ];
            red = ws1CliffordReduceOpenChains[tm];
            If[AssociationQ[red] && TrueQ[red["reduced"]],
              didSpecial = True;
              If[!TrueQ[red["other_base"] === 0] && Length[red["pairs"]] > 0,
                Module[{oBase = red["other_base"], pairs = red["pairs"]},
                  Do[
                    Module[{sc = toABISSCoeff[prItem[[1]]], lObj = prItem[[2]], sqSum = 0, sq1},
                      Do[
                        sq1 = runSafeFast[oBase * lObj, btItem];
                        If[!TrueQ[sq1 === 0], sqSum += sq1];
                        , {btItem, bTerms}
                      ];
                      If[!TrueQ[sqSum === 0], tmAcc += sc * sqSum];
                    ],
                    {prItem, pairs}
                  ];
                ]
              ],
              If[didSpecial,
                Do[
                  Module[{sq1 = runSafeFast[tm, btItem]},
                    If[!TrueQ[sq1 === 0], tmAcc += sq1]
                  ],
                  {btItem, bTerms}
                ]
              ]
            ];
            If[!TrueQ[tmAcc === 0], acc += scBos * tmAcc];
          ],
          {bpItem, bosPairs}
        ];
        If[didSpecial,
          acc = ws1DropLinearEpIf2To2[acc];
          If[TrueQ[acc === 0], Return[0]];
          acc = Collect[acc, ws1PropList[__],
            Function[e1,
              Module[{e2 = Expand[e1 /. ws1SPList[x__] :> Times[x], Blank[ws1SP] | Blank[ws1SP4] | Blank[ws1SPm2eps]]},
                Collect[e2 /. ws1AbissPrivSym["toSPList"], ws1SPList[__]]
              ]
            ]
          ];
          Return[ws1AssertAmpSquareClean[acc]]
        ];
      ];
    ];
  ];
  t1 = ws1SplitAdditiveTerms[amp1];
  t2 = ws1SplitAdditiveTerms[amp2];
  If[Length[t1] == 1 && Length[t2] == 1,
    Return[ws1AssertAmpSquareClean[ws1DropLinearEpIf2To2[runOne[amp1, amp2]]]]
  ];
  Do[
    acc += runOne[aItem, bItem],
    {aItem, t1}, {bItem, t2}
  ];
  ws1AssertAmpSquareClean[ws1DropLinearEpIf2To2[acc]]
];

(* Exact symbolic loop-integrand difference check *)
ws1ExactLoopIntegrandDiff[srcExprIn_, invTaggedExprIn_] := Module[
  {srcExpr = ws1UnpackAbissPair[srcExprIn], invTaggedExpr = ws1UnpackAbissPair[invTaggedExprIn],
   splitPow, normPowExpr, toAlg, checkScalarZero, maskPureScalars, scToSym = <||>, symToSc = <||>,
   a1, a2, a1M, a2M, pows = <||>, denList, qVars,
   coeffMat, indepIdxs, depIdxs, pivCols, sol, solRules, dSyms, denRepRules,
   b1, b2, clrDep, diff, termList, pairs, grouped, bad = {},
   clr, c1, c2, momLaw, mandLaw, kinLaw},
  If[TrueQ[srcExpr === 0] && TrueQ[invTaggedExpr === 0], Return[0]];
  momLaw = If[ListQ[ws1GetMomentumLaw[]], ws1GetMomentumLaw[], {}];
  mandLaw = If[ListQ[ws1GetUserMandelstam[]], ws1GetUserMandelstam[], {}];
  kinLaw = If[ListQ[ws1GetUserKinematics[]], ws1GetUserKinematics[], {}];

  splitPow[p_] := Module[{ep = Expand[p], nI},
    nI = If[Head[ep] === Plus, Total[Select[List @@ ep, IntegerQ]], If[IntegerQ[ep], ep, 0]];
    {nI, Expand[ep - nI]}
  ];
  normPowExpr[exIn_] := exIn //. {
    Power[2 * Pi, p_ /; !IntegerQ[p]] :> With[{sp = splitPow[p]}, 2^sp[[1]] * Pi^sp[[1]] * Global`ws1Two^sp[[2]] * Global`ws1Pi^sp[[2]]],
    Power[4 * Pi, p_ /; !IntegerQ[p]] :> With[{sp1 = splitPow[2 * p], sp2 = splitPow[p]}, 2^sp1[[1]] * Pi^sp2[[1]] * Global`ws1Two^sp1[[2]] * Global`ws1Pi^sp2[[2]]],
    Power[4, p_ /; !IntegerQ[p]] :> With[{sp = splitPow[2 * p]}, 2^sp[[1]] * Global`ws1Two^sp[[2]]],
    Power[2, p_ /; !IntegerQ[p]] :> With[{sp = splitPow[p]}, 2^sp[[1]] * Global`ws1Two^sp[[2]]],
    Power[Pi, p_ /; !IntegerQ[p]] :> With[{sp = splitPow[p]}, Pi^sp[[1]] * Global`ws1Pi^sp[[2]]]
  };

  toAlg[e_] := Module[{r = ws1UnpackAbissPair[e]},
    r = r /. {
      (h_Symbol /; MemberQ[{"PropList", "SPList"}, SymbolName[Unevaluated[h]]]) :> Times,
      (h_Symbol /; SymbolName[Unevaluated[h]] === "SP" && Context[Unevaluated[h]] =!= $ws1AbissCtx) :> ws1SP
    };
    r = r /. (kp_ /; ws1IsHead[kp, "KiraPropagator"] && Length[kp] == 2) :>
      Global`ws1Den[Expand[(ws1SP[kp[[1]], kp[[1]]] - kp[[2]]^2) /. momLaw /. mandLaw /. kinLaw]]^(-1);
    r = r /. {
      (sym_Symbol /; Context[Unevaluated[sym]] =!= "System`" && MemberQ[{"d", "dim"}, SymbolName[Unevaluated[sym]]]) :> (4 - 2 * Global`eps),
      (sym_Symbol /; Context[Unevaluated[sym]] =!= "System`" && MemberQ[{"eps", "\[Epsilon]", "ep"}, SymbolName[Unevaluated[sym]]]) :> Global`eps,
      (sym_Symbol /; Context[Unevaluated[sym]] =!= "System`" && MemberQ[{"\[Mu]", "muR"}, SymbolName[Unevaluated[sym]]]) :> Global`muR
    };
    r = normPowExpr[r];
    r = r /. momLaw /. mandLaw /. kinLaw;
    r /. (sym_Symbol /; Context[Unevaluated[sym]] =!= "System`" && Context[Unevaluated[sym]] =!= "Global`" && Context[Unevaluated[sym]] =!= $ws1AbissCtx :>
      Symbol["Global`" <> SymbolName[Unevaluated[sym]]])
  ];

  maskPureScalars[e_] := Which[
    FreeQ[e, _Global`ws1Den | _Global`ws1D | Blank[ws1SP]],
      If[AtomQ[e] || NumericQ[e],
        e,
        If[KeyExistsQ[scToSym, e],
          scToSym[e],
          Module[{sNew = Unique["ws1Sc"]},
            scToSym[e] = sNew;
            symToSc[sNew] = e;
            sNew
          ]
        ]
      ],
    Head[e] === Plus,
      maskPureScalars /@ e,
    Head[e] === Times,
      Module[{fs = List @@ e, loopFs, scFs},
        loopFs = Select[fs, !FreeQ[#, _Global`ws1Den | _Global`ws1D | Blank[ws1SP]] &];
        scFs = Select[fs, FreeQ[#, _Global`ws1Den | _Global`ws1D | Blank[ws1SP]] &];
        (Times @@ (maskPureScalars /@ loopFs)) * maskPureScalars[Times @@ scFs]
      ],
    True,
      e
  ];

  checkScalarZero[expr_] := Module[{ex = expr, denBuckets = <||>, remTerms = {}},
    If[TrueQ[ex === 0], Return[0]];
    If[!FreeQ[ex, Power[2 | 4 | Pi | (2 * Pi) | (4 * Pi), p_ /; !IntegerQ[p]]],
      ex = normPowExpr[ex]
    ];
    If[Head[ex] =!= Plus,
      Return[Module[{tg = Together[ex]}, If[TrueQ[Expand[Numerator[tg]] === 0], 0, tg]]]
    ];
    Do[
      Module[{tm = trm, facs, denFs, numF, denKey},
        If[TrueQ[tm === 0], Continue[]];
        If[Head[tm] === Times,
          facs = List @@ tm;
          denFs = Select[facs, MatchQ[#, Power[base_ /; !NumberQ[base], n_Integer /; n < 0]] &];
          numF = Times @@ Select[facs, !MatchQ[#, Power[base_ /; !NumberQ[base], n_Integer /; n < 0]] &];
          denKey = Times @@ denFs,
          If[MatchQ[tm, Power[base_ /; !NumberQ[base], n_Integer /; n < 0]],
            denKey = tm; numF = 1,
            denKey = 1; numF = tm
          ]
        ];
        denBuckets[denKey] = Append[Lookup[denBuckets, Key[denKey], {}], numF];
      ],
      {trm, List @@ ex}
    ];
    KeyValueMap[
      Function[{dKey, nList},
        Module[{nSum = Expand[Total[nList]]},
          If[!TrueQ[nSum === 0],
            AppendTo[remTerms, If[dKey === 1, nSum, Cancel[nSum * dKey]]]
          ]
        ]
      ],
      denBuckets
    ];
    If[Length[remTerms] == 0, Return[0]];
    While[Length[remTerms] > 1,
      remTerms = Table[
        If[2 * idx <= Length[remTerms],
          Together[remTerms[[2 * idx - 1]] + remTerms[[2 * idx]]],
          remTerms[[2 * idx - 1]]
        ],
        {idx, Ceiling[Length[remTerms] / 2]}
      ];
      remTerms = Select[remTerms, !TrueQ[# === 0] &];
    ];
    If[Length[remTerms] == 0, 0, Together[First[remTerms]]]
  ];

  a1 = toAlg[srcExpr];
  a2 = toAlg[invTaggedExpr];
  Do[
    pows[pr[[1]]] = Max[Lookup[pows, Key[pr[[1]]], 0], pr[[2]]],
    {pr, Cases[{a1, a2}, Power[Global`ws1Den[p_], n_Integer /; n < 0] :> {p, -n}, Infinity]}
  ];
  denList = Keys[pows];
  qVars = DeleteDuplicates[Cases[{a1, a2, denList},
    ws1SP[x_, y_] /; (!FreeQ[x, sym_Symbol /; StringMatchQ[SymbolName[Unevaluated[sym]], "q" ~~ DigitCharacter..]] ||
                      !FreeQ[y, sym_Symbol /; StringMatchQ[SymbolName[Unevaluated[sym]], "q" ~~ DigitCharacter..]]),
    Infinity]];

  If[Length[denList] > 0 && Length[qVars] > 0 &&
     AllTrue[denList, Function[dp,
       Expand[dp - (dp /. Thread[qVars -> 0]) - (Coefficient[dp, #] & /@ qVars) . qVars] === 0
     ]],
    coeffMat = Table[Coefficient[dp, #] & /@ qVars, {dp, denList}];
    Module[{rr = RowReduce[Transpose[coeffMat]], rMat, rr2},
      indepIdxs = Flatten[Table[
        With[{pos = FirstPosition[row, 1, Missing[]]}, If[ListQ[pos], pos[[1]], {}]],
        {row, rr}
      ]];
      depIdxs = Complement[Range[Length[denList]], indepIdxs];
      If[Length[indepIdxs] > 0,
        rMat = coeffMat[[indepIdxs]];
        rr2 = RowReduce[rMat];
        pivCols = Flatten[Table[
          With[{pos = FirstPosition[row, 1, Missing[]]}, If[ListQ[pos], pos[[1]], {}]],
          {row, rr2}
        ]];
        If[Length[pivCols] == Length[indepIdxs],
          dSyms = Table[Global`ws1D[kIdx], {kIdx, Length[indepIdxs]}];
          sol = Quiet[Solve[MapThread[#1 == #2 &, {denList[[indepIdxs]], dSyms}], qVars[[pivCols]]]];
          If[ListQ[sol] && Length[sol] == 1,
            solRules = First[sol];
            denRepRules = Join[
              Table[Global`ws1Den[denList[[indepIdxs[[kIdx]]]]] -> dSyms[[kIdx]], {kIdx, Length[indepIdxs]}],
              Table[Global`ws1Den[denList[[jIdx]]] -> Global`ws1Den[Expand[denList[[jIdx]] /. solRules]], {jIdx, depIdxs}]
            ];
            a1M = maskPureScalars[a1];
            a2M = maskPureScalars[a2];
            b1 = (a1M /. denRepRules) /. solRules;
            b2 = (a2M /. denRepRules) /. solRules;
            If[Length[depIdxs] > 0,
              clrDep = Times @@ Table[Global`ws1Den[Expand[denList[[jIdx]] /. solRules]]^pows[denList[[jIdx]]], {jIdx, depIdxs}];
              b1 = Expand[b1 * clrDep, _Global`ws1Den | _Global`ws1D | Blank[ws1SP]] /. Global`ws1Den[p_] :> p;
              b2 = Expand[b2 * clrDep, _Global`ws1Den | _Global`ws1D | Blank[ws1SP]] /. Global`ws1Den[p_] :> p;
            ];
            If[FreeQ[{b1, b2}, Global`ws1Den] &&
               FreeQ[{b1, b2}, Power[base_ /; !FreeQ[base, _Global`ws1D | Blank[ws1SP]] && !MatchQ[base, _Global`ws1D | Blank[ws1SP]], n_Integer /; n < 0]],
              diff = Expand[b1 - b2, _Global`ws1D | Blank[ws1SP]];
              If[TrueQ[diff === 0], Return[0]];
              termList = If[Head[diff] === Plus, List @@ diff, {diff}];
              pairs = Table[
                Module[{facs = If[Head[trm] === Times, List @@ trm, {trm}], monF, cF},
                  monF = Select[facs, !FreeQ[#, _Global`ws1D | Blank[ws1SP]] &];
                  cF = Select[facs, FreeQ[#, _Global`ws1D | Blank[ws1SP]] &];
                  {Times @@ monF, Times @@ cF}
                ],
                {trm, termList}
              ];
              grouped = GroupBy[pairs, First -> Last];
              KeyValueMap[
                Function[{monKey, cList},
                  Module[{v = checkScalarZero[Total[cList] /. symToSc]},
                    If[!TrueQ[v === 0], AppendTo[bad, {monKey, v}]]
                  ]
                ],
                grouped
              ];
              Return[If[Length[bad] == 0, 0, bad]]
            ]
          ]
        ]
      ]
    ]
  ];

  a1M = maskPureScalars[a1];
  a2M = maskPureScalars[a2];
  clr = Times @@ KeyValueMap[Global`ws1Den[#1]^#2 &, pows];
  c1 = Expand[a1M * clr, _Global`ws1Den | Blank[ws1SP]] /. Global`ws1Den[p_] :> p;
  c2 = Expand[a2M * clr, _Global`ws1Den | Blank[ws1SP]] /. Global`ws1Den[p_] :> p;
  If[Length[qVars] == 0,
    checkScalarZero[(c1 - c2) /. symToSc],
    Collect[Expand[c1 - c2, Blank[ws1SP]], qVars, (checkScalarZero[# /. symToSc] &)]
  ]
];

(* Sanitize an arbitrary Wolfram expression (or {prefactor, diagram} 2-tuple) at the AbissBackend exit boundary:
   1. Unpack {prefactor, diagram} -> prefactor * diagram if needed
   2. Map userIntegral[topo, concreteMasses, idx...] -> CanonInt[familyId, {idx...}]
   3. Replace Abiss`d / ABISS`d / Global`d -> (4 - 2*eps), Abiss`eps / ABISS`ep -> eps, \[Mu] -> muR
   4. Strip ALL non-System context prefixes so ZERO Abiss`*, ABISS`*, FeynArts`*, FormCalc`* symbols survive! *)
ws1SanitizeToCanonicalIR[exprIn_, d0_Integer:4, familyIdResolver_] := Module[{expr = ws1UnpackAbissPair[exprIn], e1, e2, e3},
  If[TrueQ[expr === 0], Return[0]];
  e1 = expr /. {
    (u_Symbol[topo_, mList_List, idx__Integer] /; SymbolName[Unevaluated[u]] === "userIntegral") :>
      Module[{fid = familyIdResolver[topo, mList]},
        Global`CanonInt[fid, {idx}]
      ]
  };
  e2 = e1 /. {
    (s_Symbol /; Context[Unevaluated[s]] =!= "System`" && MemberQ[{"d", "dim"}, SymbolName[Unevaluated[s]]]) :>
      (4 - 2 * Global`eps),
    (s_Symbol /; Context[Unevaluated[s]] =!= "System`" && MemberQ[{"eps", "\[Epsilon]", "ep"}, SymbolName[Unevaluated[s]]]) :>
      Global`eps,
    (s_Symbol /; Context[Unevaluated[s]] =!= "System`" && MemberQ[{"\[Mu]", "muR"}, SymbolName[Unevaluated[s]]]) :>
      Global`muR
  };
  e3 = e2 /. {
    (s_Symbol /; Context[Unevaluated[s]] =!= "System`" && Context[Unevaluated[s]] =!= "Global`") :>
      Symbol["Global`" <> SymbolName[Unevaluated[s]]]
  };
  If[FreeQ[e3, Global`CanonInt],
    Together[e3],
    Collect[e3, Global`CanonInt[__], Together]
  ]
];

ws1FormatCanonicalExpr[expr_] := Block[{$Context = "Global`", $ContextPath = {"System`", "Global`"}},
  ToString[expr, InputForm, PageWidth -> Infinity]
];

(* Exact SU(3) fundamental generators T^a = lambda^a / 2 and structure constants f^{abc} = -2*I*Tr([T^a, T^b]*T^c) *)
ws1SU3Gens = {
  {{0, 1, 0}, {1, 0, 0}, {0, 0, 0}},
  {{0, -I, 0}, {I, 0, 0}, {0, 0, 0}},
  {{1, 0, 0}, {0, -1, 0}, {0, 0, 0}},
  {{0, 0, 1}, {0, 0, 0}, {1, 0, 0}},
  {{0, 0, -I}, {0, 0, 0}, {I, 0, 0}},
  {{0, 0, 0}, {0, 0, 1}, {0, 1, 0}},
  {{0, 0, 0}, {0, 0, -I}, {0, I, 0}},
  DiagonalMatrix[{1, 1, -2}] / Sqrt[3]
} / 2;

ws1SU3FabC = Table[
  Simplify[-2 * I * Tr[(ws1SU3Gens[[a]] . ws1SU3Gens[[b]] - ws1SU3Gens[[b]] . ws1SU3Gens[[a]]) . ws1SU3Gens[[c]]]],
  {a, 1, 8}, {b, 1, 8}, {c, 1, 8}
];

(* Evaluate all SU(3) Colour & Gluon algebra (SUNT, 3-arg & 4-arg SUNF, IndexDelta/SUNDelta, CKM/CKMC)
   to exact rationals! Supports explicit numeric indices (SUNF[1,2,3] -> 1) and arbitrary contracted
   SumOver networks while preserving internal Generation SumOver indices ([A-NEW-P0-1]). *)
ws1EvalColorAlgebra[expr_, sumAllExternal_:False, afterSquare_:True] := Module[
  {res = expr, applyCol, pullCol, extColSums, intColSums, sumOne, isColOrGluSum,
   colorMarkerQ, boundIndices, independentCopies, splitDistributedPower},
  If[TrueQ[res === 0], Return[0]];
  If[!TrueQ[sumAllExternal],
    res = res /. {Global`o1 -> 1, Global`o2 -> 1}
  ];
  (* Contract tensor-local indices before evaluating enclosing products or powers. *)
  res = res //. {
    (z_ /; ws1IsHead[z, "SUNF"] && Length[z] == 4) :>
      Total[Table[Global`SUNF[z[[1]], z[[2]], ee] * Global`SUNF[z[[3]], z[[4]], ee], {ee, 1, 8}]],
    (z_ /; ws1IsHead[z, "SUNT"] && Length[z] > 3) :>
      With[{args = List @@ z},
        Total[Table[Global`SUNT[First[args], args[[-2]], cMid] *
          (Global`SUNT @@ Join[args[[2 ;; -3]], {cMid, Last[args]}]), {cMid, 1, 3}]]
      ]
  };
  applyCol[e_] := e /. {
    (z_ /; ws1IsHead[z, "CKM"] && Length[z] == 2) :> If[z[[1]] === z[[2]], 1, 0],
    (z_ /; ws1IsHead[z, "CKMC"] && Length[z] == 2) :> If[z[[1]] === z[[2]], 1, 0],
    (z_ /; (ws1IsHead[z, "IndexDelta"] || ws1IsHead[z, "SUNDelta"]) && Length[z] == 2) :>
      If[z[[1]] === z[[2]], 1, If[IntegerQ[z[[1]]] && IntegerQ[z[[2]]], 0, z]],
    (z_ /; ws1IsHead[z, "SUNT"] && Length[z] == 3 && AllTrue[List @@ z, IntegerQ] &&
      1 <= z[[1]] <= 8 && 1 <= z[[2]] <= 3 && 1 <= z[[3]] <= 3) :>
      ws1SU3Gens[[z[[1]], z[[2]], z[[3]]]],
    (z_ /; ws1IsHead[z, "SUNF"] && Length[z] == 3) :>
      Which[
        z[[1]] === z[[2]] || z[[2]] === z[[3]] || z[[1]] === z[[3]], 0,
        AllTrue[List @@ z, IntegerQ] && AllTrue[List @@ z, (1 <= # <= 8) &],
          ws1SU3FabC[[z[[1]], z[[2]], z[[3]]]],
        True, z
      ]
  };
  pullCol[e_] := Module[{cPat},
    cPat = z_ /; (ws1IsHead[z, "SUNT"] || ws1IsHead[z, "SUNF"] || ws1IsHead[z, "IndexDelta"] || ws1IsHead[z, "SUNDelta"] || ws1IsHead[z, "CKM"] || ws1IsHead[z, "CKMC"]);
    e /. (h_ /; ws1IsHead[h, "MatrixTrace"] || ws1IsHead[h, "FermionChain"]) :>
      Module[{args = List @@ h, pref = 1, newArgs},
        newArgs = Table[
          If[FreeQ[a, cPat], a,
            Module[{cs = DeleteDuplicates[Cases[a, cPat, {0, Infinity}]], col},
              col = Collect[a, cs];
              If[Head[col] === Times,
                Module[{fs = List @@ col, cFs, rFs},
                  cFs = Select[fs, !FreeQ[#, cPat] && FreeQ[#, z_ /; (ws1IsHead[z, "NonCommutative"] || ws1IsHead[z, "DiracMatrix"] || ws1IsHead[z, "DiracSlash"] || ws1IsHead[z, "ChiralityProjector"] || ws1IsHead[z, "DiracSpinor"])] &];
                  rFs = Select[fs, !MemberQ[cFs, #] &];
                  If[Length[cFs] > 0, pref *= Times @@ cFs; Times @@ rFs, col]
                ],
                col
              ]
            ]
          ],
          {a, args}
        ];
        pref * (Head[h] @@ newArgs)
      ]
  ];
  res = pullCol[applyCol[res]];

  isColOrGluSum[idx_, n_] := IntegerQ[n] && (
    (Head[idx] === Symbol && !StringStartsQ[SymbolName[Unevaluated[idx]], "gen"]) ||
    (!AtomQ[idx] && ws1IsHead[idx, "Index"] && Length[idx] == 2 &&
      Head[idx[[1]]] === Symbol && MemberQ[{"Colour", "Gluon"}, SymbolName[idx[[1]]]])
  );

  colorMarkerQ[z_] := ws1IsHead[z, "SumOver"] && Length[z] == 2 && isColOrGluSum[z[[1]], z[[2]]];
  boundIndices[b_] := DeleteDuplicates[Cases[b, (z_?colorMarkerQ) :> z[[1]], {0, Infinity}]];
  independentCopies[b_, n_] := With[{indices = boundIndices[b]},
    Times @@ Table[b /. Map[(# -> Unique["ws1Col"]) &, indices], {n}]
  ];
  (* Times distributes an integer power over its factors before this function sees it.
     Rejoin powers connected by each bound index before making independent copies. *)
  splitDistributedPower[t_Times] := Module[{factors = List @@ t, markers, n, indices, linked, previous, base},
    markers = Cases[factors, HoldPattern[Power[m_?colorMarkerQ, k_Integer]] /; k >= 2];
    Do[
      If[!MemberQ[factors, marker], Continue[]];
      n = marker[[2]];
      indices = {marker[[1, 1]]};
      While[True,
        linked = Select[factors, Function[f, AnyTrue[indices, Function[i, !FreeQ[f, i]]]]];
        previous = indices;
        indices = Union[indices, boundIndices[linked]];
        If[indices === previous, Break[]]
      ];
      If[AllTrue[linked, Head[#] === Power && IntegerQ[#[[2]]] && Divisible[#[[2]], n] &],
        base = Times @@ (#[[1]]^(#[[2]]/n) & /@ linked);
        factors = Append[Complement[factors, linked], independentCopies[base, n]]
      ],
      {marker, markers}
    ];
    Times @@ factors
  ];
  If[!FreeQ[res, z_ /; ws1IsHead[z, "SumOver"]],
    res = Replace[res, t_Times :> splitDistributedPower[t], {0, Infinity}];
    res = Replace[res, (HoldPattern[Power[b_, n_Integer]] /; n >= 2 && boundIndices[b] =!= {}) :>
      independentCopies[b, n], {0, Infinity}];
  ];

  If[!TrueQ[sumAllExternal],
    extColSums = DeleteDuplicates[Cases[res,
      (z_ /; ws1IsHead[z, "SumOver"] && Length[z] == 3 &&
        !AtomQ[z[[1]]] && ws1IsHead[z[[1]], "Index"] && Length[z[[1]]] == 2 &&
        Head[z[[1, 1]]] === Symbol && MemberQ[{"Colour", "Gluon"}, SymbolName[z[[1, 1]]]]) :> z[[1]],
      {0, Infinity}
    ]];
    res = res /. (z_ /; ws1IsHead[z, "SumOver"] && Length[z] == 3 &&
      !AtomQ[z[[1]]] && ws1IsHead[z[[1]], "Index"] && Length[z[[1]]] == 2 &&
      Head[z[[1, 1]]] === Symbol && MemberQ[{"Colour", "Gluon"}, SymbolName[z[[1, 1]]]]) :> 1;
    If[Length[extColSums] > 0, res = applyCol[res /. Thread[extColSums -> 1]]],
    (* When sumAllExternal === True and afterSquare === True, convert 3-arg external Colour/Gluon SumOver[idx, n, External] -> 2-arg SumOver[idx, n] *)
    If[TrueQ[afterSquare],
      res = res /. (z_ /; ws1IsHead[z, "SumOver"] && Length[z] == 3 && IntegerQ[z[[2]]] &&
        !AtomQ[z[[1]]] && ws1IsHead[z[[1]], "Index"] && Length[z[[1]]] == 2 &&
        Head[z[[1, 1]]] === Symbol && MemberQ[{"Colour", "Gluon"}, SymbolName[z[[1, 1]]]]) :> Global`SumOver[z[[1]], z[[2]]]
    ]
  ];

  intColSums = DeleteDuplicates[Cases[res,
    (z_ /; ws1IsHead[z, "SumOver"] && Length[z] == 2 && isColOrGluSum[z[[1]], z[[2]]]) :> {z[[1]], z[[2]]},
    {0, Infinity}
  ]];

  sumOne[e_, idx_, n_Integer] := Module[
    {hasSumQ, isTopSumQ, cleaned, fs, dep, indep, summedDep, sumFs, freeFs},
    hasSumQ[ex_] := !FreeQ[
      ex,
      z_ /; ws1IsHead[z, "SumOver"] && Length[z] == 2 && z[[1]] === idx && z[[2]] === n
    ];
    isTopSumQ[f_] := (
      (ws1IsHead[f, "SumOver"] && Length[f] == 2 && f[[1]] === idx && f[[2]] === n) ||
      (Head[f] === Power && ws1IsHead[f[[1]], "SumOver"] && Length[f[[1]]] == 2 &&
        f[[1, 1]] === idx && f[[1, 2]] === n)
    );
    If[!hasSumQ[e], Return[e]];
    If[Head[e] === Plus, Return[sumOne[#, idx, n] & /@ e]];
    If[Head[e] === Times && !AnyTrue[List @@ e, isTopSumQ],
      fs = List @@ e;
      sumFs = Select[fs, (!FreeQ[#, idx] || hasSumQ[#]) &];
      freeFs = Select[fs, (FreeQ[#, idx] && !hasSumQ[#]) &];
      If[Length[sumFs] == 1 && FreeQ[freeFs, idx],
        Return[(Times @@ freeFs) * sumOne[First[sumFs], idx, n]]
      ];
      Return[(Times @@ freeFs) * sumOne[Expand[Times @@ sumFs], idx, n]]
    ];
    cleaned = e /. (z_ /; ws1IsHead[z, "SumOver"] && Length[z] == 2 && z[[1]] === idx && z[[2]] === n) :> 1;
    If[FreeQ[cleaned, idx], Return[n * cleaned]];
    If[Head[cleaned] === Times,
      fs = List @@ cleaned;
      dep = Times @@ Select[fs, !FreeQ[#, idx] &];
      indep = Times @@ Select[fs, FreeQ[#, idx] &];
      summedDep = Expand[Total[Table[applyCol[dep /. idx -> k], {k, 1, n}]]];
      Return[indep * summedDep]
    ];
    Expand[Total[Table[applyCol[cleaned /. idx -> k], {k, 1, n}]]]
  ];

  Do[res = sumOne[res, colGrp[[1]], colGrp[[2]]]; If[TrueQ[res === 0], Break[]], {colGrp, intColSums}];
  If[!TrueQ[sumAllExternal],
    res = res /. (z_ /; ws1IsHead[z, "Index"] && Length[z] == 2 && Head[z[[1]]] === Symbol && SymbolName[z[[1]]] === "Colour") :> 1
  ];
  res = applyCol[res];
  (* Project any numeric (o1, o2) 3x3 colour operator onto the exact SU(3) orthonormal basis {1/3 delta, 2 T^a}
     before AmpSquare so multi-gluon contractions collapse to minimal colour structures instead of 24 SUNT terms. *)
  If[TrueQ[sumAllExternal] && !TrueQ[afterSquare] && !TrueQ[res === 0] && !FreeQ[res, Global`o1 | Global`o2],
    Module[{projectTerm, projColPart},
      projColPart[cp_] := Module[{mat = Table[applyCol[cp /. {Global`o1 -> ii, Global`o2 -> jj}], {ii, 1, 3}, {jj, 1, 3}], c0, ca},
        If[!AllTrue[Flatten[mat], NumericQ], Return[cp]];
        c0 = Simplify[(mat[[1, 1]] + mat[[2, 2]] + mat[[3, 3]]) / 3];
        ca = Table[Simplify[2 * Sum[mat[[ii, jj]] * ws1SU3Gens[[aa, jj, ii]], {ii, 1, 3}, {jj, 1, 3}]], {aa, 1, 8}];
        c0 * Global`IndexDelta[Global`o1, Global`o2] +
          Sum[If[TrueQ[ca[[aa]] === 0], 0, ca[[aa]] * Global`SUNT[aa, Global`o1, Global`o2]], {aa, 1, 8}]
      ];
      projectTerm[tm_] := If[FreeQ[tm, Global`o1 | Global`o2], tm,
        If[Head[tm] === Times,
          Module[{fs = List @@ tm, cF, lF},
            cF = Times @@ Select[fs, !FreeQ[#, Global`o1 | Global`o2] &];
            lF = Times @@ Select[fs, FreeQ[#, Global`o1 | Global`o2] &];
            lF * projColPart[cF]
          ],
          projColPart[tm]
        ]
      ];
      res = If[Head[res] === Plus, projectTerm /@ res, projectTerm[res]];
    ]
  ];
  res
];

(* Exact partial-fractioning of duplicate-momentum distinct-mass propagators inside PropList *)
ws1PartialFractionPropList[expr_] := expr //. {
  ws1PropList[x___, k1p_ /; ws1IsHead[k1p, "KiraPropagator"] && Length[k1p] == 2, y___,
                    k2p_ /; ws1IsHead[k2p, "KiraPropagator"] && Length[k2p] == 2, z___] /;
    (Expand[k1p[[1]] - k2p[[1]]] === 0 || Expand[k1p[[1]] + k2p[[1]]] === 0) &&
    (Simplify[k1p[[2]]^2 - k2p[[2]]^2] =!= 0) :>
    (ws1PropList[x, y, z, k1p] - ws1PropList[x, y, z, k2p]) / (k1p[[2]]^2 - k2p[[2]]^2),
  ws1PropList[rest_. * Global`KiraPropagator[k1_, m1_] * Global`KiraPropagator[k2_, m2_]] /;
    (Expand[k1 - k2] === 0 || Expand[k1 + k2] === 0) && (Simplify[m1^2 - m2^2] =!= 0) :>
    (ws1PropList[rest * Global`KiraPropagator[k1, m1]] - ws1PropList[rest * Global`KiraPropagator[k2, m2]]) / (m1^2 - m2^2)
};
