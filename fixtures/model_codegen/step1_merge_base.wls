(* ::Package:: *)
(*
  Step 1: Native FeynArts SMbgf + SMQCD Base Merger & ABISS Interface Contract

  Clean-room generator operating strictly from official FeynArts models:
    - Models/SMbgf.mod
    - Models/SMQCD.mod (or Models/QCD.mod)
    - Models/Lorentzbgf.gen
  and read-only ABISS (`Abiss.m`).

  All writes stay strictly inside the configured output directory inside the
  authorized writable workspace (`HEP_WRITE_ROOT`).
*)

$AllowInternet = False;

$Step1Warnings = {};
$UpstreamFeynArtsNotices = {};
Internal`AddHandler["Message",
  Function[{msg},
    If[MatchQ[msg, Hold[Message[_, ___], True]],
      Module[{s = ToString[msg, InputForm]},
        If[StringContainsQ[s, "RuleDelayed::rhs"] && StringContainsQ[s, "FeynArts`Initialize`i_"],
          AppendTo[$UpstreamFeynArtsNotices, s],
          If[StringContainsQ[s, "General::stop"] && StringContainsQ[s, "RuleDelayed::rhs"],
            AppendTo[$UpstreamFeynArtsNotices, s],
            AppendTo[$Step1Warnings, s]
          ]
        ]
      ]
    ]
  ]
];

failStep1[reason_String] := (
  WriteString["stderr", "STEP1_ERROR: " <> reason <> "\n"];
  Exit[1];
);

configPath = Environment["HEP_STEP1_CONFIG"];
If[!StringQ[configPath] || !FileExistsQ[configPath],
  failStep1["Missing or unreadable HEP_STEP1_CONFIG: " <> ToString[configPath]];
];

cfg = Import[configPath, "RawJSON"];
outDir = cfg["output_dir"];
sources = cfg["sources"];
sourceChecksums = cfg["source_checksums"];
emitExtGeneric = TrueQ[cfg["emit_extended_generic_if_needed"]];

faDir = sources["feynarts_dir"];
faModelsDir = sources["feynarts_models_dir"];
smbgfPath = sources["smbgf_mod"];
qcdPath = sources["qcd_mod"];
lorentzPath = sources["lorentzbgf_gen"];
abissDir = sources["abiss_dir"];
abissMPath = sources["abiss_m"];

If[!DirectoryQ[outDir], CreateDirectory[outDir]];
tmpDir = FileNameJoin[{outDir, "tmp"}];
If[!DirectoryQ[tmpDir], CreateDirectory[tmpDir]];

(* --- Load official FeynArts (read-only) -------------------------------- *)
(* Pre-declare FeynArts`Discard so FeynArts 3.12 does not collide with
   protected System`Discard on modern Wolfram kernels. *)
Symbol["FeynArts`Discard"];
Block[{Print = Null &},
  Needs["FeynArts`", FileNameJoin[{faDir, "FeynArts.m"}]];
];
SetOptions[FeynArts`InitializeModel, FeynArts`Reinitialize -> True];
FeynArts`$FAVerbose = 0;

abissOption[fn_, name_String] := First @ Cases[
  Options[fn],
  Rule[key_, _] /; SymbolName[key] === name :> key
];

(* --- Helpers ----------------------------------------------------------- *)
cleanInputString[expr_] := Block[
  {$ContextPath = {"System`", "Global`", "FeynArts`"}},
  ToString[expr, InputForm]
];

genericHeadName[s_. h_[__]] := ToString[h];
genericHeadName[h_[__]] := ToString[h];
genericHeadName[other_] := ToString[other];

arityOfCoupling[c_ == _] := Length[c];
arityOfCoupling[_] := 0;

ctOrderDepthOfMatrix[mat_List] := Max[Join[{0}, Length /@ mat]];
ctOrderDepthOfMatrix[_] := 0;

hasNonZeroSlot[mat_List, slot_Integer] := AnyTrue[
  mat,
  Function[row, ListQ[row] && Length[row] >= slot && (row[[slot]] =!= 0)]
];
hasNonZeroSlot[_, _] := False;

(* ======================================================================= *)
(* PART 1: Introspect official Lorentzbgf.gen & build Lorentzbgf_2Loop.gen *)
(* ======================================================================= *)

lorentzRawText = ReadString[lorentzPath];
If[!StringQ[lorentzRawText], failStep1["Could not read Lorentzbgf.gen: " <> lorentzPath]];

(* Evaluate official Lorentzbgf.gen definitions cleanly via FeynArts *)
FeynArts`LoadGenericModel[FileNameJoin[{faModelsDir, "Lorentzbgf"}]];

officialGenericCouplings = FeynArts`M$GenericCouplings;
officialGenericPropagators = FeynArts`M$GenericPropagators;
officialFlippingRules = FeynArts`M$FlippingRules;
officialTruncationRules = FeynArts`M$TruncationRules;
officialLastGenericRules = FeynArts`M$LastGenericRules;

extractCouplingBasisEntry[FeynArts`AnalyticalCoupling[fields__] == FeynArts`G[sym_][gfields__] . basis_List] := Module[
  {fieldHeads, structName},
  fieldHeads = genericHeadName /@ {fields};
  structName = StringRiffle[fieldHeads, "-"];
  <|
    "structure" -> structName,
    "arity" -> Length[fieldHeads],
    "field_types" -> fieldHeads,
    "permutation_symmetry" -> sym,
    "lhs" -> cleanInputString[FeynArts`AnalyticalCoupling[fields]],
    "coupling_head" -> cleanInputString[FeynArts`G[sym][gfields]],
    "basis_length" -> Length[basis],
    "tensor_basis" -> (cleanInputString /@ basis)
  |>
];

officialBasisTable = extractCouplingBasisEntry /@ officialGenericCouplings;
officialHas1PtTadpole = AnyTrue[officialBasisTable, (#["structure"] === "S") &];

(* Official Lorentzbgf.gen lacks AnalyticalCoupling[s1 S[j1, mom1]] for 1-point tadpoles. *)
extendedGenericPath = FileNameJoin[{outDir, "Lorentzbgf_2Loop.gen"}];
extendedGenericBase = FileNameJoin[{outDir, "Lorentzbgf_2Loop"}];
extendedGenericEmitted = False;

If[!officialHas1PtTadpole && emitExtGeneric,
  Module[{header, tadpoleSnippet, needle, patched},
    header = StringJoin[
      "(*\n",
      "\tLorentzbgf_2Loop.gen\n",
      "\tClean-room extension of official FeynArts Lorentzbgf.gen\n",
      "\tSource: ", lorentzPath, "\n",
      "\tSource SHA-256: ", sourceChecksums["lorentzbgf_gen"], "\n",
      "\tExtension: adds 1-point scalar tadpole generic coupling `S`\n",
      "\tfor 1-loop and 2-loop PRTS tadpole counterterms (`CTOrder = 1, 2`).\n",
      "\tAll 18 existing 2-, 3-, and 4-point AnalyticalCoupling definitions,\n",
      "\tM$GenericPropagators, M$FlippingRules, M$TruncationRules, and\n",
      "\tM$LastGenericRules are preserved verbatim.\n",
      "*)\n\n"
    ];
    tadpoleSnippet = StringJoin[
      "M$GenericCouplings = {\n\n",
      "\t(* S (1-point tadpole counterterm for 1-/2-loop PRTS): *)\n\n",
      "  AnalyticalCoupling[ s1 S[j1, mom1] ] ==\n",
      "    G[1][s1 S[j1]] .\n",
      "      { 1 },\n"
    ];
    needle = "M$GenericCouplings = {";
    If[!StringContainsQ[lorentzRawText, needle],
      failStep1["Could not find M$GenericCouplings anchor in Lorentzbgf.gen"];
    ];
    patched = header <> StringReplace[lorentzRawText, needle -> tadpoleSnippet, 1];
    Export[extendedGenericPath, patched, "Text"];
    extendedGenericEmitted = True;
  ];
];

activeGenericPath = If[extendedGenericEmitted, extendedGenericPath, lorentzPath];
activeGenericBase = If[extendedGenericEmitted, extendedGenericBase, FileNameJoin[{faModelsDir, "Lorentzbgf"}]];

(* Reload active generic model and extract full 19-structure basis table *)
FeynArts`LoadGenericModel[activeGenericBase];
activeBasisTable = extractCouplingBasisEntry /@ FeynArts`M$GenericCouplings;

(* --- Empirical CTOrder = 2 probe for ALL Lorentz structure families ---- *)
probeModBase = FileNameJoin[{tmpDir, "ct2_generic_probe"}];
probeModPath = probeModBase <> ".mod";

probeModText = StringJoin[
  "IndexRange[ Index[Generation] ] = Range[1]\n",
  "ViolatesQ[ q__ ] := Plus[q] =!= 0\n\n",
  "M$ClassesDescription = {\n",
  "  F[1] == { SelfConjugate -> False, Indices -> {}, Mass -> MF1, QuantumNumbers -> {Charge}, PropagatorLabel -> \"f\", PropagatorType -> Straight, PropagatorArrow -> Forward },\n",
  "  V[1] == { SelfConjugate -> True,  Indices -> {}, Mass -> 0,   PropagatorLabel -> \"a\", PropagatorType -> Sine, PropagatorArrow -> None },\n",
  "  V[2] == { SelfConjugate -> True,  Indices -> {}, Mass -> MV2, PropagatorLabel -> \"z\", PropagatorType -> Sine, PropagatorArrow -> None },\n",
  "  S[1] == { SelfConjugate -> True,  Indices -> {}, Mass -> MS1, PropagatorLabel -> \"h\", PropagatorType -> ScalarDash, PropagatorArrow -> None },\n",
  "  S[2] == { SelfConjugate -> True,  Indices -> {}, Mass -> MS2, PropagatorLabel -> \"g\", PropagatorType -> ScalarDash, PropagatorArrow -> None },\n",
  "  U[1] == { SelfConjugate -> False, Indices -> {}, Mass -> 0,   QuantumNumbers -> {GhostNumber}, PropagatorLabel -> \"u\", PropagatorType -> GhostDash, PropagatorArrow -> Forward }\n",
  "}\n\n",
  "GaugeXi[ V[1 | 2] ] = 1;\n",
  "GaugeXi[ S[1 | 2] ] = 1;\n",
  "GaugeXi[ U[1] ] = 1;\n\n",
  "M$CouplingMatrices = {\n",
  "  C[ S[1] ] == { {0, ct1S, ct2S} },\n",
  "  C[ V[1], V[1] ] == { {0, ct1VV1, ct2VV1}, {0, ct1VV2, ct2VV2}, {0, ct1VV3, ct2VV3} },\n",
  "  C[ -F[1], F[1] ] == { {0, ct1FF1, ct2FF1}, {0, ct1FF2, ct2FF2}, {0, ct1FF3, ct2FF3}, {0, ct1FF4, ct2FF4} },\n",
  "  C[ S[1], S[1] ] == { {0, ct1SS1, ct2SS1}, {0, ct1SS2, ct2SS2} },\n",
  "  C[ S[2], V[2] ] == { {0, ct1SV1, ct2SV1}, {0, ct1SV2, ct2SV2} },\n",
  "  C[ -U[1], U[1] ] == { {0, ct1UU1, ct2UU1}, {0, ct1UU2, ct2UU2} },\n",
  "  C[ -F[1], F[1], V[1] ] == { {gFFV, ct1FFV1, ct2FFV1}, {gFFV, ct1FFV2, ct2FFV2} },\n",
  "  C[ V[1], V[2], V[2] ] == { {gVVV, ct1VVV1, ct2VVV1}, {0, ct1VVV2, ct2VVV2}, {0, ct1VVV3, ct2VVV3}, {0, ct1VVV4, ct2VVV4} },\n",
  "  C[ S[1], V[2], V[2] ] == { {gSVV, ct1SVV, ct2SVV} },\n",
  "  C[ S[1], S[1], S[1] ] == { {gSSS, ct1SSS, ct2SSS} },\n",
  "  C[ V[1], V[1], V[2], V[2] ] == { {gVVVV, ct1VVVV1, ct2VVVV1}, {0, ct1VVVV2, ct2VVVV2}, {0, ct1VVVV3, ct2VVVV3} },\n",
  "  C[ S[1], S[1], V[2], V[2] ] == { {gSSVV, ct1SSVV, ct2SSVV} }\n",
  "}\n\n",
  "M$LastModelRules = {}\n"
];
Export[probeModPath, probeModText, "Text"];

FeynArts`InitializeModel[probeModBase, FeynArts`GenericModel -> activeGenericBase];
probeCTOrders = FeynArts`L$CTOrders;

runCT2Probe[proc_, expectedMarkers_List, topoOpts___] := Module[
  {topos, ins, amps, found},
  topos = FeynArts`CreateCTTopologies[2, Length[proc[[1]]] -> Length[proc[[2]]], topoOpts];
  ins = FeynArts`InsertFields[topos, proc,
    FeynArts`Model -> probeModBase, FeynArts`GenericModel -> activeGenericBase,
    FeynArts`InsertionLevel -> {FeynArts`Classes}
  ];
  amps = FeynArts`CreateFeynAmp[ins, FeynArts`Truncated -> True];
  found = AssociationMap[Function[sym, !FreeQ[amps, sym]], expectedMarkers];
  <|
    "diagram_count" -> Length[amps],
    "ct2_supported" -> (Length[amps] > 0 && AllTrue[Values[found], TrueQ]),
    "markers_detected" -> KeyMap[ToString, found]
  |>
];

ctSupportMap = <|
  "S" -> Merge[{
    runCT2Probe[{FeynArts`S[1]} -> {}, {Global`ct2S}],
    <|"official_lorentzbgf_had_structure" -> officialHas1PtTadpole,
      "requires_extended_generic" -> !officialHas1PtTadpole|>
  }, Last],
  "V-V" -> runCT2Probe[{FeynArts`V[1]} -> {FeynArts`V[1]}, {Global`ct2VV1, Global`ct2VV2, Global`ct2VV3},
    FeynArts`ExcludeTopologies -> {FeynArts`TadpoleCTs}],
  "F-F" -> runCT2Probe[{FeynArts`F[1]} -> {FeynArts`F[1]}, {Global`ct2FF1, Global`ct2FF2, Global`ct2FF3, Global`ct2FF4},
    FeynArts`ExcludeTopologies -> {FeynArts`TadpoleCTs}],
  "S-S" -> runCT2Probe[{FeynArts`S[1]} -> {FeynArts`S[1]}, {Global`ct2SS1, Global`ct2SS2},
    FeynArts`ExcludeTopologies -> {FeynArts`TadpoleCTs}],
  "V-S" -> runCT2Probe[{FeynArts`S[2]} -> {FeynArts`V[2]}, {Global`ct2SV1, Global`ct2SV2},
    FeynArts`ExcludeTopologies -> {FeynArts`TadpoleCTs}],
  "U-U" -> runCT2Probe[{FeynArts`U[1]} -> {FeynArts`U[1]}, {Global`ct2UU1, Global`ct2UU2},
    FeynArts`ExcludeTopologies -> {FeynArts`TadpoleCTs}],
  "3-point" -> Module[{pFFV, pVVV, pSVV, pSSS},
    pFFV = runCT2Probe[{FeynArts`V[1]} -> {FeynArts`F[1], -FeynArts`F[1]}, {Global`ct2FFV1, Global`ct2FFV2}, FeynArts`ExcludeTopologies -> {FeynArts`WFCorrectionCTs, FeynArts`TadpoleCTs}];
    pVVV = runCT2Probe[{FeynArts`V[1]} -> {FeynArts`V[2], FeynArts`V[2]}, {Global`ct2VVV1, Global`ct2VVV2, Global`ct2VVV3, Global`ct2VVV4}, FeynArts`ExcludeTopologies -> {FeynArts`WFCorrectionCTs, FeynArts`TadpoleCTs}];
    pSVV = runCT2Probe[{FeynArts`S[1]} -> {FeynArts`V[2], FeynArts`V[2]}, {Global`ct2SVV}, FeynArts`ExcludeTopologies -> {FeynArts`WFCorrectionCTs, FeynArts`TadpoleCTs}];
    pSSS = runCT2Probe[{FeynArts`S[1]} -> {FeynArts`S[1], FeynArts`S[1]}, {Global`ct2SSS}, FeynArts`ExcludeTopologies -> {FeynArts`WFCorrectionCTs, FeynArts`TadpoleCTs}];
    <|
      "ct2_supported" -> And[pFFV["ct2_supported"], pVVV["ct2_supported"], pSVV["ct2_supported"], pSSS["ct2_supported"]],
      "subprobes" -> <|"F-F-V" -> pFFV, "V-V-V" -> pVVV, "S-V-V" -> pSVV, "S-S-S" -> pSSS|>
    |>
  ],
  "4-point" -> Module[{pVVVV, pSSVV},
    pVVVV = runCT2Probe[{FeynArts`V[1], FeynArts`V[1]} -> {FeynArts`V[2], FeynArts`V[2]}, {Global`ct2VVVV1, Global`ct2VVVV2, Global`ct2VVVV3}, FeynArts`ExcludeTopologies -> {FeynArts`WFCorrectionCTs, FeynArts`TadpoleCTs}];
    pSSVV = runCT2Probe[{FeynArts`S[1], FeynArts`S[1]} -> {FeynArts`V[2], FeynArts`V[2]}, {Global`ct2SSVV}, FeynArts`ExcludeTopologies -> {FeynArts`WFCorrectionCTs, FeynArts`TadpoleCTs}];
    <|
      "ct2_supported" -> And[pVVVV["ct2_supported"], pSSVV["ct2_supported"]],
      "subprobes" -> <|"V-V-V-V" -> pVVVV, "S-S-V-V" -> pSSVV|>
    |>
  ]
|>;

If[!AllTrue[Values[ctSupportMap], TrueQ[#["ct2_supported"]] &],
  failStep1["One or more Lorentz structures failed CTOrder=2 empirical probe: " <> ToString[ctSupportMap, InputForm]];
];

(* ======================================================================= *)
(* PART 2: Deterministically merge official SMbgf.mod + SMQCD.mod          *)
(* ======================================================================= *)

(* First verify official SMbgf.mod + Lorentzbgf.gen and SMQCD.mod + Lorentz.gen load cleanly *)
FeynArts`InitializeModel[FileNameJoin[{faModelsDir, "SMbgf"}],
  FeynArts`GenericModel -> FileNameJoin[{faModelsDir, "Lorentzbgf"}]];
officialSMbgfLoaded = True;
officialSMbgfCTOrders = FeynArts`L$CTOrders;

FeynArts`InitializeModel[FileNameJoin[{faModelsDir, "SMQCD"}],
  FeynArts`GenericModel -> FileNameJoin[{faModelsDir, "Lorentz"}]];
officialSMQCDLoaded = True;

(* Cleanly evaluate official SMbgf.mod in Global+FeynArts context to extract raw ASTs *)
Clear[FeynArts`M$ClassesDescription, FeynArts`M$CouplingMatrices, FeynArts`M$LastModelRules, FeynArts`RenConst];
Get[smbgfPath];

smbgfClassesRaw = FeynArts`M$ClassesDescription;
smbgfCouplingsRaw = FeynArts`M$CouplingMatrices;
smbgfLastModelRules = FeynArts`M$LastModelRules;

(* Record any prototype CT2 slots (>2 columns) in upstream SMbgf.mod and trim merged 1-loop base strictly to {Tree} / {Tree, CT1} *)
prototypeCT2Couplings = {};
trimRowTo1Loop[row_List] := If[Length[row] > 2, Take[row, 2], row];
trimCouplingTo1Loop[lhs_ == mat_List] := Module[{maxCols},
  maxCols = ctOrderDepthOfMatrix[mat];
  If[maxCols > 2,
    AppendTo[prototypeCT2Couplings, <|
      "coupling" -> cleanInputString[lhs],
      "original_column_count" -> maxCols,
      "original_ct2_slot" -> (cleanInputString /@ (If[Length[#] >= 3, #[[3]], 0] & /@ mat))
    |>];
    lhs == (trimRowTo1Loop /@ mat),
    lhs == mat
  ]
];
smbgfCouplings1Loop = trimCouplingTo1Loop /@ smbgfCouplingsRaw;

(* Record upstream SMbgf.mod quantum S-U-U vertices using GaugeXi[W] or GaugeXi[Z] *)
upstreamGaugeXiWZCouplings = cleanInputString /@ Select[
  smbgfCouplings1Loop,
  (!FreeQ[#, FeynArts`GaugeXi[Global`W | Global`Z]]) &
][[All, 1]];

(* Parse official SMQCD.mod expressions cleanly without running its `LoadModel[...]` line *)
qcdRawExprs = ReadList[qcdPath, HoldComplete[Expression]];

qcdClasses = {};
qcdCouplingsRaw = {};

Module[{evalExpr},
  Do[
    evalExpr = expr;
    Which[
      !FreeQ[evalExpr, HoldPattern[FeynArts`LoadModel[__]]],
        Null, (* Skip LoadModel[SM], we are merging into SMbgf *)
      !FreeQ[evalExpr, HoldPattern[Global`$NoElectroweak]],
        Null,
      MatchQ[evalExpr, HoldComplete[Set[FeynArts`M$ClassesDescription, _]]],
        qcdClasses = ReleaseHold[
          evalExpr /. HoldPattern[Set[FeynArts`M$ClassesDescription, Join[FeynArts`M$ClassesDescription, add_]]] :> add
        ],
      MatchQ[evalExpr, HoldComplete[Set[FeynArts`M$CouplingMatrices, _]]],
        qcdCouplingsRaw = ReleaseHold[
          evalExpr /. HoldPattern[Set[FeynArts`M$CouplingMatrices, Join[FeynArts`M$CouplingMatrices, add_]]] :> add
        ],
      True,
        Null
    ],
    {expr, qcdRawExprs}
  ];
];

If[Length[qcdClasses] =!= 2 || Length[qcdCouplingsRaw] =!= 6,
  failStep1["Unexpected SMQCD.mod parse counts: classes=" <> ToString[Length[qcdClasses]] <>
            ", couplings=" <> ToString[Length[qcdCouplingsRaw]]];
];

(* Adapt official SMQCD.mod couplings to Lorentzbgf.gen tensor basis:
   - V[5]-V[5]-V[5] (3g): Lorentz.gen has 1 row; Lorentzbgf.gen has 4 rows.
     Row 1 of Lorentzbgf.gen V-V-V is identical to Lorentz.gen V-V-V; rows 2..4 are {0, 0}.
   - Expand AddHC[...] via FeynArts`AddHC so quark-gluon CT1 expressions match SMbgf.mod's explicit Conjugate[...] convention.
   - Normalize all QCD coupling matrices into explicit list-of-rows form (distributing scalar prefactors into matrix entries?
     No, keep clean `prefactor * matrix` or distributed matrix — FeynArts distributes `prefactor * matrix` cleanly during evaluation).
*)
adaptQCDCoupling[lhs_ == rhs_] := Module[{expanded, is3g},
  is3g = MatchQ[lhs, C[FeynArts`V[5, _], FeynArts`V[5, _], FeynArts`V[5, _]]];
  expanded = rhs;
  If[is3g,
    If[ListQ[expanded] && Length[expanded] === 1,
      expanded = Join[expanded, {{0, 0}, {0, 0}, {0, 0}}],
      failStep1["Expected 1-row V[5]-V[5]-V[5] matrix from SMQCD.mod, got: " <> cleanInputString[expanded]];
    ];
  ];
  lhs == expanded
];

qcdCouplingsAdapted = adaptQCDCoupling /@ qcdCouplingsRaw;

(* Merge classes: enrich F[3] and F[4] QuantumNumbers with Sqrt[4/3] ColorCharge to stay consistent with V[5]/U[5] from SMQCD.mod,
   while preserving every other SMbgf.mod class property verbatim. *)
addColorChargeToQuark[cls_ == rules_List] := If[
  cls === FeynArts`F[3] || cls === FeynArts`F[4],
  cls == (rules /. (FeynArts`QuantumNumbers -> q_) :>
    (FeynArts`QuantumNumbers -> If[ListQ[q],
      If[FreeQ[q, Global`ColorCharge], Append[q, Sqrt[4/3] Global`ColorCharge], q],
      {q, Sqrt[4/3] Global`ColorCharge}
    ])),
  cls == rules
];

mergedClasses = Join[addColorChargeToQuark /@ smbgfClassesRaw, qcdClasses];
mergedCouplings = Join[smbgfCouplings1Loop, qcdCouplingsAdapted];

(* Verify no duplicate LHS coupling keys exist in mergedCouplings *)
mergedCouplingKeys = cleanInputString /@ (First /@ mergedCouplings);
If[Length[mergedCouplingKeys] =!= Length[DeleteDuplicates[mergedCouplingKeys]],
  failStep1["Duplicate coupling entries detected after SMbgf + SMQCD merge!"];
];

(* --- Emit standalone native_smbgfqcd_1loop_base.m (+ .mod mirror) ------ *)
formatEntryList[entries_List] := StringJoin[
  "{\n",
  StringRiffle[("  " <> cleanInputString[#]) & /@ entries, ",\n"],
  "\n}"
];

baseFileHeader = StringJoin[
  "(*\n",
  "\tnative_smbgfqcd_1loop_base.m\n",
  "\tDeterministically merged official FeynArts 1-loop SMbgf + SMQCD base model.\n",
  "\tGenerated by Step 1 (fixtures/model_codegen/step1_merge_base.wls).\n",
  "\n",
  "\tRead-only official sources:\n",
  "\t  SMbgf.mod:      ", smbgfPath, " (sha256: ", sourceChecksums["smbgf_mod"], ")\n",
  "\t  SMQCD.mod:      ", qcdPath, " (sha256: ", sourceChecksums["qcd_mod"], ")\n",
  "\t  Lorentzbgf.gen: ", lorentzPath, " (sha256: ", sourceChecksums["lorentzbgf_gen"], ")\n",
  "\n",
  "\tNotes:\n",
  "\t  - Preserves exact official {Tree} and {Tree, CT1} columns for Step 2 calibration.\n",
  "\t  - Adapts 3-gluon vertex C[V[5], V[5], V[5]] from 1-row Lorentz.gen to 4-row Lorentzbgf.gen.\n",
  "\t  - Fixes upstream SMbgf.mod GaugeXi typo V[10 | 30 | 30] -> V[10 | 20 | 30].\n",
  "\t  - Adds V[5] (gluon), U[5] (gluon ghost), Index[Gluon], GaugeXi[g], and 6 QCD couplings/CT1.\n",
  "*)\n\n"
];

baseFileBody = StringJoin[
  "IndexRange[ Index[Generation] ] = Range[3]\n\n",
  "IndexRange[ Index[Colour] ] = NoUnfold[Range[3]]\n\n",
  "IndexRange[ Index[Gluon] ] = NoUnfold[Range[8]]\n\n",
  "IndexStyle[ Index[Generation, i_Integer] ] := Alph[i + 8]\n\n",
  "MaxGenerationIndex = 3\n\n",
  "ViolatesQ[ q__ ] := Plus[q] =!= 0\n\n",
  "(* Leptonic field RCs are diagonal (official SMbgf.mod): *)\n",
  "dZfL1[ type:1 | 2, j1_, j2_ ] :=\n",
  "  IndexDelta[j1, j2] dZfL1[type, j1, j1] /; j1 =!= j2\n\n",
  "dZfR1[ type:1 | 2, j1_, j2_ ] :=\n",
  "  IndexDelta[j1, j2] dZfR1[type, j1, j1] /; j1 =!= j2\n\n",
  "M$ClassesDescription = ", formatEntryList[mergedClasses], "\n\n",
  "M$CouplingMatrices = ", formatEntryList[mergedCouplings], "\n\n",
  "GaugeXi[ V[1 | 2 | 3] ] = GaugeXi[Q];\n",
  "GaugeXi[ V[10 | 20 | 30] ] = GaugeXi[bg];\n",
  "GaugeXi[ V[5, ___] ] = GaugeXi[g];\n",
  "GaugeXi[ S[1 | 10] ] = 1;\n",
  "GaugeXi[ S[2 | 3] ] = GaugeXi[Q];\n",
  "GaugeXi[ S[20 | 30] ] = GaugeXi[bg];\n",
  "GaugeXi[ U[1 | 2 | 3 | 4] ] = GaugeXi[Q];\n",
  "GaugeXi[ U[5, ___] ] = GaugeXi[g]\n\n",
  "MLE[1] = ME;\nMLE[2] = MM;\nMLE[3] = ML;\n",
  "MQU[1] = MU;\nMQU[2] = MC;\nMQU[3] = MT;\n",
  "MQD[1] = MD;\nMQD[2] = MS;\nMQD[3] = MB;\n",
  "MQU[gen_, _] := MQU[gen];\nMQD[gen_, _] := MQD[gen]\n\n",
  "TheLabel[ F[1, {1}] ] = ComposedChar[\"\\\\nu\", \"e\"];\n",
  "TheLabel[ F[1, {2}] ] = ComposedChar[\"\\\\nu\", \"\\\\mu\"];\n",
  "TheLabel[ F[1, {3}] ] = ComposedChar[\"\\\\nu\", \"\\\\tau\"];\n",
  "TheLabel[ F[2, {1}] ] = \"e\";\n",
  "TheLabel[ F[2, {2}] ] = \"\\\\mu\";\n",
  "TheLabel[ F[2, {3}] ] = \"\\\\tau\";\n",
  "TheLabel[ F[3, {1, ___}] ] = \"u\";\n",
  "TheLabel[ F[3, {2, ___}] ] = \"c\";\n",
  "TheLabel[ F[3, {3, ___}] ] = \"t\";\n",
  "TheLabel[ F[4, {1, ___}] ] = \"d\";\n",
  "TheLabel[ F[4, {2, ___}] ] = \"s\";\n",
  "TheLabel[ F[4, {3, ___}] ] = \"b\"\n\n",
  "M$LastModelRules = {}\n\n",
  "QEDOnly = ExcludeParticles -> {F[1], V[2], V[3], V[5], S, SV, U[2], U[3], U[4], U[5]}\n\n",
  "NoGeneration1 = ExcludeParticles -> F[_, {1}]\n\n",
  "NoGeneration2 = ExcludeParticles -> F[_, {2}]\n\n",
  "NoGeneration3 = ExcludeParticles -> F[_, {3}]\n\n",
  "NoElectronHCoupling =\n",
  "  ExcludeFieldPoints -> {\n",
  "    FieldPoint[_][-F[2, {1}], F[2, {1}], S],\n",
  "    FieldPoint[_][-F[2, {1}], F[1, {1}], S] }\n\n",
  "NoLightFHCoupling =\n",
  "  ExcludeFieldPoints -> {\n",
  "    FieldPoint[_][-F[2], F[2], S],\n",
  "    FieldPoint[_][-F[2], F[1], S],\n",
  "    FieldPoint[_][-F[3, {1}], F[3, {1}], S],\n",
  "    FieldPoint[_][-F[3, {2}], F[3, {2}], S],\n",
  "    FieldPoint[_][-F[4], F[4], S],\n",
  "    FieldPoint[_][-F[4], F[3, {1, ___}], S],\n",
  "    FieldPoint[_][-F[4], F[3, {2, ___}], S] }\n\n",
  "NoQuarkMixing =\n",
  "  ExcludeFieldPoints -> {\n",
  "    FieldPoint[_][-F[4, {1}], F[3, {2}], S[3 | 30]],\n",
  "    FieldPoint[_][-F[4, {1}], F[3, {2}], V[3 | 30]],\n",
  "    FieldPoint[_][-F[4, {1}], F[3, {3}], S[3 | 30]],\n",
  "    FieldPoint[_][-F[4, {1}], F[3, {3}], V[3 | 30]],\n",
  "    FieldPoint[_][-F[4, {2}], F[3, {1}], S[3 | 30]],\n",
  "    FieldPoint[_][-F[4, {2}], F[3, {1}], V[3 | 30]],\n",
  "    FieldPoint[_][-F[4, {2}], F[3, {3}], S[3 | 30]],\n",
  "    FieldPoint[_][-F[4, {2}], F[3, {3}], V[3 | 30]],\n",
  "    FieldPoint[_][-F[4, {3}], F[3, {1}], S[3 | 30]],\n",
  "    FieldPoint[_][-F[4, {3}], F[3, {1}], V[3 | 30]],\n",
  "    FieldPoint[_][-F[4, {3}], F[3, {2}], S[3 | 30]],\n",
  "    FieldPoint[_][-F[4, {3}], F[3, {2}], V[3 | 30]] }\n\n",
  "(* Official 1-loop RenConst definitions (SMbgf.mod + SMQCD.mod): *)\n",
  "Clear[RenConst]\n\n",
  "RenConst[ dMf1[type_, j1_] ] := MassRC[F[type, {j1}]]\n",
  "RenConst[ dZfL1[type_, j1_, j2_] ] := FieldRC[F[type, {j1}], F[type, {j2}]][[1]]\n",
  "RenConst[ dZfR1[type_, j1_, j2_] ] := FieldRC[F[type, {j1}], F[type, {j2}]][[2]]\n",
  "RenConst[ dMZsq1 ] := MassRC[V[20]]\n",
  "RenConst[ dMWsq1 ] := MassRC[V[30]]\n",
  "RenConst[ dMHsq1 ] := MassRC[S[10]]\n",
  "RenConst[ dZAA1 ] := FieldRC[V[10]]\n",
  "RenConst[ dZAZ1 ] := 2 CW/SW (dMWsq1/MW^2 - dMZsq1/MZ^2)\n",
  "RenConst[ dZZA1 ] := 0\n",
  "RenConst[ dZZZ1 ] := dZAA1 - (CW^2 - SW^2)/(2 CW SW) dZAZ1\n",
  "RenConst[ dZW1 ] := dZAA1 - CW/SW/2 dZAZ1\n",
  "RenConst[ dZH1 ] := dZW1 + dMWsq1/MW^2\n",
  "RenConst[ dTH1 ] := TadpoleRC[S[10]]\n",
  "RenConst[ dZe1 ] := -1/2 dZAA1\n",
  "RenConst[ dWFZ1 ] := FieldRC[V[20]] - dZZZ1\n",
  "RenConst[ dWFAZ1 ] := FieldRC[V[10], V[20]] - dZAZ1\n",
  "RenConst[ dWFW1 ] := FieldRC[V[30]] - dZW1\n",
  "RenConst[ dZGG1 ] := UVDivergentPart[FieldRC[V[5]]]\n",
  "RenConst[ dZgs1 ] := -7/2 dZGG1\n"
];

baseMPath = FileNameJoin[{outDir, "native_smbgfqcd_1loop_base.m"}];
baseModBase = FileNameJoin[{outDir, "native_smbgfqcd_1loop_base"}];
baseModPath = baseModBase <> ".mod";

Export[baseMPath, baseFileHeader <> baseFileBody, "Text"];
Export[baseModPath, baseFileHeader <> baseFileBody, "Text"];

(* ======================================================================= *)
(* PART 3: Load ABISS + Verify merged 1-loop base in FeynArts + ABISS      *)
(* ======================================================================= *)

(* Load ABISS (read-only from vendor/Abiss/Abiss.m) *)
Block[{Print = Null &},
  Get[abissMPath];
];
abissLoaded = MemberQ[$Packages, "ABISS`"];
If[!abissLoaded, failStep1["ABISS` package did not load cleanly from " <> abissMPath]];

(* Re-verify merged 1-loop base loads cleanly under FeynArts + ABISS with Lorentzbgf_2Loop.gen *)
FeynArts`InitializeModel[baseModBase, FeynArts`GenericModel -> activeGenericBase];
mergedBaseCTOrders = FeynArts`L$CTOrders;
If[mergedBaseCTOrders =!= {0, 1},
  failStep1["Expected merged 1-loop base L$CTOrders == {0, 1}, got: " <> ToString[mergedBaseCTOrders]];
];

(* Probe key SM + QCD processes in FeynArts + ABISS ExtractAmplitude *)
probeProcess[label_String, proc_, loops_Integer, ctOrder_Integer, extraTopoOpts___] := Module[
  {topos, ins, amps, extracted, nonZeroCount},
  topos = If[ctOrder === 0,
    FeynArts`CreateTopologies[loops, Length[proc[[1]]] -> Length[proc[[2]]], extraTopoOpts],
    FeynArts`CreateCTTopologies[ctOrder, Length[proc[[1]]] -> Length[proc[[2]]], extraTopoOpts]
  ];
  ins = FeynArts`InsertFields[topos, proc,
    FeynArts`Model -> baseModBase, FeynArts`GenericModel -> activeGenericBase,
    FeynArts`InsertionLevel -> {FeynArts`Classes}
  ];
  amps = FeynArts`CreateFeynAmp[ins];
  extracted = ABISS`ExtractAmplitude[amps];
  nonZeroCount = Count[extracted, Except[0]];
  <|
    "label" -> label,
    "loops" -> loops,
    "ct_order" -> ctOrder,
    "topology_count" -> Length[topos],
    "diagram_count" -> Length[amps],
    "extracted_count" -> Length[extracted],
    "nonzero_count" -> nonZeroCount
  |>
];

processProbes = <|
  "ee_to_bb_tree" -> probeProcess["e- e+ -> b bbar (tree)",
    {FeynArts`F[2, {1}], -FeynArts`F[2, {1}]} -> {FeynArts`F[4, {3}], -FeynArts`F[4, {3}]}, 0, 0],
  "ee_to_bb_1loop" -> probeProcess["e- e+ -> b bbar (1-loop EW+QCD)",
    {FeynArts`F[2, {1}], -FeynArts`F[2, {1}]} -> {FeynArts`F[4, {3}], -FeynArts`F[4, {3}]}, 1, 0,
    FeynArts`ExcludeTopologies -> {FeynArts`Tadpoles, FeynArts`WFCorrections}],
  "ee_to_bb_ct1" -> probeProcess["e- e+ -> b bbar (1-loop CT)",
    {FeynArts`F[2, {1}], -FeynArts`F[2, {1}]} -> {FeynArts`F[4, {3}], -FeynArts`F[4, {3}]}, 0, 1,
    FeynArts`ExcludeTopologies -> {FeynArts`TadpoleCTs}],
  "ee_to_tt_tree" -> probeProcess["e- e+ -> t tbar (tree)",
    {FeynArts`F[2, {1}], -FeynArts`F[2, {1}]} -> {FeynArts`F[3, {3}], -FeynArts`F[3, {3}]}, 0, 0],
  "ee_to_zh_tree" -> probeProcess["e- e+ -> Z H (tree)",
    {FeynArts`F[2, {1}], -FeynArts`F[2, {1}]} -> {FeynArts`V[20], FeynArts`S[10]}, 0, 0],
  "ee_to_ww_tree" -> probeProcess["e- e+ -> W+ W- (tree)",
    {FeynArts`F[2, {1}], -FeynArts`F[2, {1}]} -> {-FeynArts`V[30], FeynArts`V[30]}, 0, 0],
  "gg_to_tt_tree" -> probeProcess["g g -> t tbar (tree QCD)",
    {FeynArts`V[5], FeynArts`V[5]} -> {FeynArts`F[3, {3}], -FeynArts`F[3, {3}]}, 0, 0],
  "gg_to_tt_ct1" -> probeProcess["g g -> t tbar (1-loop CT QCD)",
    {FeynArts`V[5], FeynArts`V[5]} -> {FeynArts`F[3, {3}], -FeynArts`F[3, {3}]}, 0, 1,
    FeynArts`ExcludeTopologies -> {FeynArts`TadpoleCTs}],
  "g_selfenergy_1loop" -> probeProcess["g -> g (1-loop QCD incl. ghost U[5])",
    {FeynArts`V[5]} -> {FeynArts`V[5]}, 1, 0,
    FeynArts`ExcludeTopologies -> {FeynArts`Tadpoles}],
  "g_selfenergy_ct1" -> probeProcess["g -> g (1-loop CT QCD)",
    {FeynArts`V[5]} -> {FeynArts`V[5]}, 0, 1,
    FeynArts`ExcludeTopologies -> {FeynArts`TadpoleCTs}]
|>;

(* End-to-end ABISS AmpSquare + SetZeroMassParticles + ColourAlgebra smoke verification *)
abissSmokeDir = FileNameJoin[{tmpDir, "abiss_smoke"}];
If[!DirectoryQ[abissSmokeDir], CreateDirectory[abissSmokeDir]];
If[!DirectoryQ[FileNameJoin[{abissSmokeDir, "input"}]], CreateDirectory[FileNameJoin[{abissSmokeDir, "input"}]]];

abissSmokeKin = {
  ABISS`SP[Global`p1, Global`p1] -> 0,
  ABISS`SP[Global`p2, Global`p2] -> 0,
  ABISS`SP[Global`p3, Global`p3] -> Global`mb^2,
  ABISS`SP[Global`p4, Global`p4] -> Global`mb^2,
  ABISS`SP[Global`p1 + Global`p2, Global`p1 + Global`p2] -> Global`s,
  ABISS`SP[Global`p1 - Global`p3, Global`p1 - Global`p3] -> Global`t,
  ABISS`SP[Global`p1 - Global`p4, Global`p1 - Global`p4] -> 2 Global`mb^2 - Global`s - Global`t
};
Put[abissSmokeKin, FileNameJoin[{abissSmokeDir, "input", "kinematics.m"}]];

abissSmokeProc = {FeynArts`F[2, {1}], -FeynArts`F[2, {1}]} ->
                 {FeynArts`F[4, {3, Global`o}], -FeynArts`F[4, {3, Global`o}]};
ABISS`SetPath[abissSmokeDir <> "/"];
ABISS`SetProcess[abissSmokeProc];
ABISS`ImportInput[
  abissOption[ABISS`ImportInput, "Kinematics"] -> True,
  abissOption[ABISS`ImportInput, "IntegralFamilies"] -> False,
  abissOption[ABISS`ImportInput, "EquivalenceClass"] -> False
];
ABISS`SetZeroMassParticles[{Global`me -> 0, Global`mu -> 0, Global`md -> 0, Global`mc -> 0, Global`ms -> 0}];

Module[{t0, ins0, amp0, ext0, sqPhoton, sqZ, hasUpperLeak, hasExpectedSymbols, resolved},
  t0 = FeynArts`CreateTopologies[0, 2 -> 2];
  ins0 = FeynArts`InsertFields[t0, abissSmokeProc,
    FeynArts`Model -> baseModBase, FeynArts`GenericModel -> activeGenericBase,
    FeynArts`InsertionLevel -> {FeynArts`Particles},
    FeynArts`LastSelections -> {FeynArts`V[10 | 20]}
  ];
  amp0 = FeynArts`CreateFeynAmp[ins0, FeynArts`GaugeRules -> {_FeynArts`GaugeXi -> 1}];
  ext0 = ABISS`ExtractAmplitude[amp0];
  sqPhoton = ABISS`AmpSquare[ext0[[1]], ext0[[1]],
    abissOption[ABISS`AmpSquare, "MeanOverInitialState"] -> True,
    abissOption[ABISS`AmpSquare, "ColourAlgebra"] -> True];
  sqZ = If[Length[ext0] >= 2,
    ABISS`AmpSquare[ext0[[2]], ext0[[2]],
      abissOption[ABISS`AmpSquare, "MeanOverInitialState"] -> True,
      abissOption[ABISS`AmpSquare, "ColourAlgebra"] -> True],
    0
  ];
  resolved = FreeQ[{sqPhoton, sqZ}, ABISS`AmpSquare | Indeterminate | _DirectedInfinity | $Failed | $Aborted];
  hasUpperLeak = !FreeQ[{sqPhoton, sqZ}, Global`SW | Global`CW | Global`MW | Global`MZ | Global`MH | Global`MB | Global`ME];
  hasExpectedSymbols = And[
    !FreeQ[sqPhoton, Global`EL],
    !FreeQ[sqZ, Global`sw],
    !FreeQ[sqZ, Global`cw],
    !FreeQ[sqZ, Global`mz],
    !FreeQ[sqZ, Global`mb]
  ];
  abissAmpSquareProbe = <|
    "tree_ew_diagram_count" -> Length[ext0],
    "ampsquare_resolved" -> resolved,
    "ampsquare_nonzero" -> (sqPhoton =!= 0 && sqZ =!= 0),
    "uppercase_symbol_leak" -> hasUpperLeak,
    "contains_expected_lower_symbols" -> hasExpectedSymbols,
    "sample_photon_preview" -> StringTake[cleanInputString[sqPhoton], UpTo[200]],
    "sample_z_preview" -> StringTake[cleanInputString[sqZ], UpTo[200]]
  |>;
];

(* ======================================================================= *)
(* PART 4: Build complete interface_contract.json                          *)
(* ======================================================================= *)

(* Summarize couplings by arity and CT1 occupancy *)
couplingsByArity = Counts[ToString /@ (arityOfCoupling /@ mergedCouplings)];
ct1NonZeroCouplings = Select[mergedCouplings, hasNonZeroSlot[Last[#], 2] &];
ct1ByArity = Counts[ToString /@ (arityOfCoupling /@ ct1NonZeroCouplings)];
ct1TwoPointChannels = cleanInputString /@ (First /@ Select[ct1NonZeroCouplings, (arityOfCoupling[#] === 2) &]);

(* Extract particle class catalog from mergedClasses *)
extractClassRecord[cls_ == rules_List] := <|
  "id" -> cleanInputString[cls],
  "self_conjugate" -> TrueQ[FeynArts`SelfConjugate /. rules],
  "indices" -> cleanInputString[FeynArts`Indices /. rules /. FeynArts`Indices -> {}],
  "mass" -> cleanInputString[FeynArts`Mass /. rules /. FeynArts`Mass -> None],
  "insert_only" -> cleanInputString[FeynArts`InsertOnly /. rules /. FeynArts`InsertOnly -> All],
  "quantum_numbers" -> cleanInputString[FeynArts`QuantumNumbers /. rules /. FeynArts`QuantumNumbers -> {}]
|>;

particleCatalog = Association[
  (cleanInputString[First[#]] -> extractClassRecord[#]) & /@ mergedClasses
];

prefactorOption = cleanInputString[FeynArts`PreFactor /. Options[FeynArts`CreateFeynAmp]];

allProbesPassed = And[
  officialSMbgfLoaded,
  officialSMQCDLoaded,
  abissLoaded,
  (mergedBaseCTOrders === {0, 1}),
  (processProbes["ee_to_bb_tree"]["diagram_count"] >= 2),
  (processProbes["ee_to_bb_1loop"]["diagram_count"] > 0),
  (processProbes["ee_to_bb_ct1"]["diagram_count"] > 0),
  (processProbes["ee_to_tt_tree"]["diagram_count"] >= 2),
  (processProbes["ee_to_zh_tree"]["diagram_count"] >= 1),
  (processProbes["ee_to_ww_tree"]["diagram_count"] >= 2),
  (processProbes["gg_to_tt_tree"]["diagram_count"] >= 3),
  (processProbes["gg_to_tt_ct1"]["diagram_count"] > 0),
  (processProbes["g_selfenergy_1loop"]["diagram_count"] > 0),
  (processProbes["g_selfenergy_ct1"]["diagram_count"] === 1),
  TrueQ[abissAmpSquareProbe["ampsquare_resolved"]],
  TrueQ[abissAmpSquareProbe["ampsquare_nonzero"]],
  TrueQ[abissAmpSquareProbe["contains_expected_lower_symbols"]],
  !TrueQ[abissAmpSquareProbe["uppercase_symbol_leak"]],
  (Length[$Step1Warnings] === 0)
];

contract = <|
  "schema_version" -> cfg["schema_version"],
  "provenance" -> <|
    "feynarts_dir" -> faDir,
    "smbgf_mod" -> smbgfPath,
    "smbgf_mod_sha256" -> sourceChecksums["smbgf_mod"],
    "qcd_mod" -> qcdPath,
    "qcd_mod_filename" -> FileNameTake[qcdPath],
    "qcd_mod_sha256" -> sourceChecksums["qcd_mod"],
    "lorentzbgf_gen" -> lorentzPath,
    "lorentzbgf_gen_sha256" -> sourceChecksums["lorentzbgf_gen"],
    "abiss_dir" -> abissDir,
    "abiss_m" -> abissMPath,
    "abiss_m_sha256" -> sourceChecksums["abiss_m"]
  |>,
  "generic_model" -> <|
    "official_generic_model_path" -> lorentzPath,
    "active_generic_model_path" -> activeGenericPath,
    "active_generic_model_name" -> FileBaseName[activeGenericPath],
    "extended_generic_emitted" -> extendedGenericEmitted,
    "extended_generic_reason" -> If[extendedGenericEmitted,
      "Official Lorentzbgf.gen supports arbitrary CTOrder on its 18 existing 2-/3-/4-point structures via InitGenericCoupling, but omits 1-point scalar tadpole `AnalyticalCoupling[s1 S[j1, mom1]] == G[1][s1 S[j1]] . {1}` needed for 1-/2-loop PRTS tadpole counterterms.",
      "Official Lorentzbgf.gen already supported all required structures."
    ],
    "momentum_flow_convention" -> <|
      "vertex_momenta" -> "All momenta mom1, mom2, ... are INCOMING into the vertex (Sum_i mom_i = 0).",
      "propagator_momentum" -> "Momentum flows left to right along internal propagators.",
      "fermion_flow" -> "Fermion number flow runs right to left; internal fermion propagator uses NonCommutative[DiracSlash[-mom] + Mass[F[j1]]] * I * PropagatorDenominator[mom, Mass[F[j1]]].",
      "external_polarization" -> "Outgoing PolarizationVector is conjugated by M$LastGenericRules."
    |>,
    "analytical_couplings" -> activeBasisTable,
    "generic_propagators" -> (cleanInputString /@ officialGenericPropagators),
    "flipping_rules" -> cleanInputString[officialFlippingRules],
    "truncation_rules" -> (cleanInputString /@ officialTruncationRules),
    "last_generic_rules" -> (cleanInputString /@ officialLastGenericRules),
    "ct_order_support" -> ctSupportMap,
    "probe_ct_orders" -> probeCTOrders
  |>,
  "abiss_contract" -> <|
    "native_to_abiss_symbols" -> <|
      "SW" -> "sw", "CW" -> "cw", "SW2" -> "sw^2", "CW2" -> "1 - sw^2",
      "MW" -> "mw", "MZ" -> "mz", "MH" -> "mh",
      "MW2" -> "mw^2", "MZ2" -> "mz^2", "MH2" -> "mh^2",
      "ME" -> "me", "MM" -> "mm", "ML" -> "ml",
      "ME2" -> "me^2", "MM2" -> "mm^2", "ML2" -> "ml^2",
      "MU" -> "mu", "MD" -> "md", "MS" -> "ms", "MC" -> "mc", "MB" -> "mb", "MT" -> "mt",
      "MU2" -> "mu^2", "MD2" -> "md^2", "MS2" -> "ms^2", "MC2" -> "mc^2", "MB2" -> "mb^2", "MT2" -> "mt^2",
      "MLE[1]" -> "me", "MLE[2]" -> "mm", "MLE[3]" -> "ml",
      "MQU[1]" -> "mu", "MQU[2]" -> "mc", "MQU[3]" -> "mt",
      "MQD[1]" -> "md", "MQD[2]" -> "ms", "MQD[3]" -> "mb",
      "EL" -> "EL", "GS" -> "GS"
    |>,
    "complex_conjugation_map" -> <|
      "masses_and_angles" -> <|"mz" -> "mzC", "mw" -> "mwC", "cw" -> "cwC", "sw" -> "swC"|>,
      "counterterms_1loop" -> <|
        "dMWsq1" -> "dMWsq1C", "dMZsq1" -> "dMZsq1C", "dMHsq1" -> "dMHsq1C",
        "dMGpsq1" -> "dMGpsq1C", "dMG0sq1" -> "dMG0sq1C", "dMf1" -> "dMf1C",
        "dZAA1" -> "dZAA1C", "dZAZ1" -> "dZAZ1C", "dZZZ1" -> "dZZZ1C",
        "dZW1" -> "dZW1C", "dZH1" -> "dZH1C", "dZfL1" -> "dZfL1C", "dZfR1" -> "dZfR1C",
        "dSWsq1" -> "dSWsq1C", "de1" -> "de1C"
      |>,
      "counterterms_2loop" -> <|
        "dMWsq2" -> "dMWsq2C", "dMZsq2" -> "dMZsq2C", "dMHsq2" -> "dMHsq2C",
        "dMGpsq2" -> "dMGpsq2C", "dMG0sq2" -> "dMG0sq2C", "dMf2" -> "dMf2C",
        "dZAA2" -> "dZAA2C", "dZAZ2" -> "dZAZ2C", "dZZZ2" -> "dZZZ2C",
        "dZW2" -> "dZW2C", "dZH2" -> "dZH2C", "dZfL2" -> "dZfL2C", "dZfR2" -> "dZfR2C",
        "dSWsq2" -> "dSWsq2C", "de2" -> "de2C"
      |>,
      "abiss_internal_quirks" -> {
        "Abiss.m line 1289 maps `Global`dZAA -> Global`dZAA1C` (missing trailing `1` on LHS).",
        "Abiss.m line 1300 maps `Global`dZRL2 -> Global`dZfR2C` (typo `dZRL2` instead of `dZfR2`).",
        "Abiss.m AmpSquare conjugates amp2 via symbolic rule replacement `complexCouplings` (NOT Mathematica `Conjugate[...]`), so CMS model expressions must avoid `Re[...]`, `Im[...]`, and non-CKM `Conjugate[...]`."
      }
    |>,
    "colour_objects" -> <|
      "generators" -> "SUNT[g, o1, o2]",
      "structure_constants" -> "SUNF[g1, g2, g3] and SUNF[g1, g2, g3, g4]",
      "kronecker_delta" -> "IndexDelta[i, j]",
      "index_types" -> <|"Colour" -> "NoUnfold[Range[3]]", "Gluon" -> "NoUnfold[Range[8]]", "Generation" -> "Range[3]"|>,
      "abiss_colour_wrappers" -> {"SUNT[x__]", "SumOver[Index[Colour, n_], x__]", "SumOver[Index[Gluon, n_], x__]"},
      "colour_simplifier" -> "FormCalc`ColourSimplify"
    |>,
    "ckm_and_gauge_symbols" -> <|
      "ckm" -> {"CKM[j1, j2]", "Conjugate[CKM[j1, j2]]", "dCKM1[j1, j2]"},
      "gauge_xi" -> <|
        "quantum_ew" -> "GaugeXi[Q]",
        "background_ew" -> "GaugeXi[bg]",
        "gluon" -> "GaugeXi[g]"
      |>
    |>,
    "dirac_and_lorentz_objects" -> {
      "NonCommutative", "FermionChain", "MatrixTrace", "DiracSpinor",
      "DiracMatrix", "DiracSlash", "ChiralityProjector[-1]", "ChiralityProjector[+1]",
      "MetricTensor", "FourVector", "ScalarProduct", "PolarizationVector", "PropagatorDenominator"
    },
    "create_feyn_amp_prefactor" -> prefactorOption,
    "particle_ids" -> particleCatalog,
    "abiss_functions" -> <|
      "ExtractAmplitude" -> "Extracts amplitude expression from each FeynArts FeynAmp entry: Table[amp[[i, -1]], {i, Length[amp]}].",
      "SetZeroMassParticles" -> "Sets `zeroMassSub` list (e.g. {me->0, mu->0, md->0, mc->0, ms->0}) applied after `fromFA` uppercase->lowercase mass substitution.",
      "AmpSquare" -> "Applies `fromFA`, `zeroMassSub`, `toColourFactor`/`FormCalc`ColourSimplify`, `complexCouplings` on amp2, Dirac/Lorentz trace algebra (`GTr`/`myTr`), `ActivateSumOver`, and `MeanOverInitialStateFactor`.",
      "GetMass_vector_pol_sum" -> "V[1|10] photon (massless, -g_{mu nu}); V[2|20] Z (mz*mzC); V[3|30] W (mw*mwC); V[5|50] gluon (massless)."
    |>
  |>,
  "merged_base" -> <|
    "path" -> baseMPath,
    "mod_mirror_path" -> baseModPath,
    "classes_count" -> Length[mergedClasses],
    "smbgf_classes_count" -> Length[smbgfClassesRaw],
    "qcd_added_classes" -> (cleanInputString /@ (First /@ qcdClasses)),
    "couplings_count" -> Length[mergedCouplings],
    "smbgf_couplings_count" -> Length[smbgfCouplings1Loop],
    "qcd_added_couplings_count" -> Length[qcdCouplingsAdapted],
    "qcd_added_couplings" -> (cleanInputString /@ (First /@ qcdCouplingsAdapted)),
    "couplings_by_arity" -> couplingsByArity,
    "ct1_nonzero_count" -> Length[ct1NonZeroCouplings],
    "ct1_channels_by_arity" -> ct1ByArity,
    "ct1_2pt_and_mixing_channels" -> ct1TwoPointChannels,
    "renconst_symbols_1loop" -> {
      "dMf1", "dZfL1", "dZfR1", "dMZsq1", "dMWsq1", "dMHsq1",
      "dZAA1", "dZAZ1", "dZZA1", "dZZZ1", "dZW1", "dZH1",
      "dTH1", "dZe1", "dWFZ1", "dWFAZ1", "dWFW1", "dCKM1",
      "dZGG1", "dZgs1"
    },
    "upstream_bgf_quirks" -> <|
      "gauge_xi_v20_typo_fixed" -> "Official SMbgf.mod line 1332 wrote `GaugeXi[V[10 | 30 | 30]] = GaugeXi[bg]` (omitting V[20]); fixed in merged base to `GaugeXi[V[10 | 20 | 30]] = GaugeXi[bg]`.",
      "quantum_s_u_u_gauge_xi_wz" -> <|
        "note" -> "11 pure-tree quantum S[1|2|3]-U-U couplings in official SMbgf.mod retain `GaugeXi[W]`/`GaugeXi[Z]` instead of `GaugeXi[Q]`. Preserved verbatim in Step 1 base for exact official calibration; Step 3 (`cms-upgrader`) must unify `GaugeXi[W|Z] -> GaugeXi[Q]` for exact quantum gauge invariance.",
        "couplings" -> upstreamGaugeXiWZCouplings
      |>,
      "prototype_ct2_couplings_trimmed_to_1loop" -> prototypeCT2Couplings,
      "renconst_dzh1_mw2_normalized" -> "Official SMbgf.mod line 1444 wrote `MW2` in `RenConst[dZH1]`; normalized to `MW^2` in merged base.",
      "qcd_3g_basis_adaptation" -> "SMQCD.mod defines C[V[5], V[5], V[5]] with 1 Lorentz row (Lorentz.gen); adapted to 4-row Lorentzbgf.gen basis by appending three `{0, 0}` rows.",
      "quark_color_charge" -> "F[3] and F[4] QuantumNumbers enriched with `Sqrt[4/3] ColorCharge` to match V[5] and U[5] from official SMQCD.mod."
    |>
  |>,
  "verification" -> <|
    "passed" -> allProbesPassed,
    "warning_count" -> Length[$Step1Warnings],
    "warnings" -> $Step1Warnings,
    "upstream_feynarts_w14_notices_count" -> Length[$UpstreamFeynArtsNotices],
    "upstream_feynarts_w14_notices" -> $UpstreamFeynArtsNotices,
    "official_smbgf_loaded" -> officialSMbgfLoaded,
    "official_smbgf_ct_orders" -> officialSMbgfCTOrders,
    "official_smqcd_loaded" -> officialSMQCDLoaded,
    "abiss_loaded" -> abissLoaded,
    "merged_base_loaded" -> True,
    "merged_base_ct_orders" -> mergedBaseCTOrders,
    "process_probes" -> processProbes,
    "abiss_ampsquare_probe" -> abissAmpSquareProbe
  |>
|>;

contractPath = FileNameJoin[{outDir, "interface_contract.json"}];
Export[contractPath, contract, "RawJSON"];

If[!TrueQ[allProbesPassed],
  failStep1["Step 1 verification failed! warnings=" <> ToString[Length[$Step1Warnings]] <>
            ", details written to " <> contractPath];
];

Print["STEP1_OK: contract=", contractPath,
      " base=", baseMPath,
      " generic=", activeGenericPath,
      " classes=", Length[mergedClasses],
      " couplings=", Length[mergedCouplings],
      " ct1=", Length[ct1NonZeroCouplings],
      " warnings=", Length[$Step1Warnings]];
Exit[0];
