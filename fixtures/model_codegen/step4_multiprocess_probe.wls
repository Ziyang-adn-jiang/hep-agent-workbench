(* Step 4B: Zero-Mod-Edit Multi-Process Discovery, CTOrder = 0/1/2 Insertion & Arbitrary GaugeXi Probe
   Strictly uses SMbgfQCD_CMS_2Loop.mod without modifying a single byte of the .mod file!
   Covers all 5 SM processes:
     1. e- e+ -> b bbar   (ee_bbbar)
     2. e- e+ -> t tbar   (ee_ttbar)
     3. e- e+ -> mu- mu+  (ee_mumu)
     4. e- e+ -> Z H      (ee_zh)
     5. e- e+ -> W+ W-    (ee_ww)
   Supports arbitrary symbolic and numerical quantum GaugeXi (xi_Q = 1, 2, ...). *)

$HistoryLength = 0;
$AllowInternet = False;
mpStart = AbsoluteTime[];

mpReadJSON[path_String] := Module[{res, txt},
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

mpWriteJSON[path_String, data_] := Module[{dir = DirectoryName[path]},
  If[StringQ[dir] && StringLength[dir] > 0 && !DirectoryQ[dir],
    CreateDirectory[dir, CreateIntermediateDirectories -> True]
  ];
  Export[path, data, "RawJSON"]
];

mpConfigWLPath = Environment["HEP_STEP4_MP_CONFIG_WL"];
mpConfigPath = Environment["HEP_STEP4_MP_CONFIG"];
If[(!StringQ[mpConfigPath] || StringLength[mpConfigPath] == 0) && Length[$ScriptCommandLine] >= 2,
  mpConfigPath = $ScriptCommandLine[[2]]
];
If[StringQ[mpConfigWLPath] && FileExistsQ[mpConfigWLPath],
  mpCfg = Get[mpConfigWLPath],
  If[!StringQ[mpConfigPath] || !FileExistsQ[mpConfigPath],
    Print["STEP4_MP_ERROR: Missing HEP_STEP4_MP_CONFIG_WL / HEP_STEP4_MP_CONFIG path."];
    Exit[2]
  ];
  mpCfg = If[StringEndsQ[mpConfigPath, ".m"], Get[mpConfigPath], mpReadJSON[mpConfigPath]]
];
If[!AssociationQ[mpCfg], Print["STEP4_MP_ERROR: Invalid config Association"]; Exit[2]];

mpOutDir = Lookup[mpCfg, "output_dir", DirectoryName[ExpandFileName[mpConfigPath]]];
CreateDirectory[mpOutDir, CreateIntermediateDirectories -> True];
mpTools = Lookup[mpCfg, "tools", <||>];
mpReportPath = FileNameJoin[{mpOutDir, "step4_multiprocess_report.json"}];

mpReport = <|
  "schema_version" -> Lookup[mpCfg, "schema_version", "bgf_cms_2loop.step4.multiprocess.v1"],
  "passed" -> False,
  "model_name" -> Lookup[mpTools, "model_name", "SMbgfQCD_CMS_2Loop"],
  "generic_model_name" -> Lookup[mpTools, "generic_model_name", "Lorentzbgf_2Loop"],
  "model_sha256_before" -> Lookup[mpCfg, "model_sha256_before", ""],
  "model_sha256_after" -> "",
  "requested_processes" -> Lookup[mpCfg, "requested_processes", {}],
  "checks" -> {},
  "classes_introspection" -> <||>,
  "processes" -> <||>
|>;

mpCheck[name_String, ok_, detail_String:""] := (
  mpReport["checks"] = Append[mpReport["checks"],
    If[StringLength[detail] > 0,
      <|"name" -> name, "passed" -> TrueQ[ok], "detail" -> detail|>,
      <|"name" -> name, "passed" -> TrueQ[ok]|>
    ]]
);

mpWriteReport[] := (
  mpReport["elapsed_seconds"] = N[AbsoluteTime[] - mpStart];
  mpWriteJSON[mpReportPath, mpReport]
);

mpFail[msg_String] := (
  mpReport["error"] = msg;
  mpWriteReport[];
  Print["STEP4_MP_ERROR: ", msg];
  Exit[2]
);

mpHead[x_, name_String] := !AtomQ[x] && Head[Head[x]] === Symbol && SymbolName[Head[x]] === name;

(* --- Section 1: Load ABISS + FeynArts + Clean-Room SMbgfQCD_CMS_2Loop.mod (Zero Edits) --- *)
mpAbissPath = Lookup[mpTools, "abiss_m", Environment["HEP_ABISS_PATH"]];
mpModelPath = Lookup[mpTools, "model_mod", ""];
mpModelName = Lookup[mpTools, "model_name", "SMbgfQCD_CMS_2Loop"];
mpGenericPath = Lookup[mpTools, "generic_gen", ""];
mpGenericName = Lookup[mpTools, "generic_model_name", "Lorentzbgf_2Loop"];

If[!FileExistsQ[mpAbissPath], mpFail["Missing ABISS: " <> ToString[mpAbissPath]]];
If[!FileExistsQ[mpModelPath], mpFail["Missing model: " <> ToString[mpModelPath]]];
If[!FileExistsQ[mpGenericPath], mpFail["Missing generic model: " <> ToString[mpGenericPath]]];

Symbol["FeynArts`Discard"];
Symbol["Global`NoQuarkMixing"];
Get[mpAbissPath];

mpModelDir = DirectoryName[ExpandFileName[mpModelPath]];
mpGenericDir = DirectoryName[ExpandFileName[mpGenericPath]];
$Path = DeleteDuplicates[Join[{mpModelDir, mpGenericDir}, $Path]];
If[ValueQ[FeynArts`$ModelPath],
  FeynArts`$ModelPath = DeleteDuplicates[Join[{mpModelDir, mpGenericDir}, Flatten[{FeynArts`$ModelPath}]]],
  FeynArts`$ModelPath = {mpModelDir, mpGenericDir}
];

mpAbissBase = FileNameJoin[{mpOutDir, "abiss_mp_work"}];
CreateDirectory[FileNameJoin[{mpAbissBase, "input"}], CreateIntermediateDirectories -> True];
SetDirectory[mpAbissBase];
ABISS`SetPath[mpAbissBase <> "/"];

(* Initialize SMbgfQCD_CMS_2Loop.mod cleanly using full stem paths to prevent shadowing *)
mpModelStem = If[StringEndsQ[mpModelPath, ".mod"], StringDrop[ExpandFileName[mpModelPath], -4], ExpandFileName[mpModelPath]];
mpGenericStem = If[StringEndsQ[mpGenericPath, ".gen"], StringDrop[ExpandFileName[mpGenericPath], -4], ExpandFileName[mpGenericPath]];
FeynArts`InitializeModel[mpModelStem, FeynArts`GenericModel -> mpGenericStem];
SetOptions[FeynArts`InsertFields,
  FeynArts`Model -> mpModelStem,
  FeynArts`GenericModel -> mpGenericStem,
  FeynArts`InsertionLevel -> {FeynArts`Particles}];
FeynArts`InsertFields[FeynArts`CreateTopologies[0, 1 -> 1], {FeynArts`V[10]} -> {FeynArts`V[10]}];
mpCheck["model_classes_loaded", ValueQ[FeynArts`M$ClassesDescription] && Length[FeynArts`M$ClassesDescription] > 0];

(* --- Section 2: Dynamic Introspection of M$ClassesDescription (Zero Hardcoded Particle Tables) --- *)
mpClassMap = <||>;
Do[
  If[MatchQ[entry, HoldPattern[_ == _List]],
    Module[{lhs = entry[[1]], rhs = entry[[2]], key, idxs, massVal, qNums, selfConj, propLbl},
      key = ToString[lhs, InputForm];
      idxs = Lookup[rhs, FeynArts`Indices, {}];
      massVal = Lookup[rhs, FeynArts`Mass, 0];
      qNums = Lookup[rhs, FeynArts`QuantumNumbers, {}];
      selfConj = TrueQ[Lookup[rhs, FeynArts`SelfConjugate, False]];
      propLbl = Lookup[rhs, FeynArts`PropagatorLabel, ""];
      mpClassMap[key] = <|
        "class_wl" -> key,
        "has_colour" -> !FreeQ[idxs, s_Symbol /; SymbolName[s] === "Colour"],
        "has_generation" -> !FreeQ[idxs, s_Symbol /; SymbolName[s] === "Generation"],
        "self_conjugate" -> selfConj,
        "mass_wl" -> ToString[massVal, InputForm],
        "quantum_numbers_wl" -> ToString[qNums, InputForm],
        "propagator_label" -> ToString[propLbl, InputForm]
      |>;
    ]
  ],
  {entry, FeynArts`M$ClassesDescription}
];

(* Dynamically resolve background vector/scalar IDs and charge orientation of W_hat from M$ClassesDescription *)
mpFindClassByMass[massName_String, headSym_, preferBG_:True] := Module[{matches, bgMatches},
  matches = Cases[FeynArts`M$ClassesDescription,
    HoldPattern[(headSym[id_] == rhs_List)] /;
      !FreeQ[Lookup[rhs, FeynArts`Mass, None], s_Symbol /; ToUpperCase[SymbolName[s]] === ToUpperCase[massName]] :>
      <|"id" -> id, "field" -> headSym[id], "rhs" -> rhs|>,
    {1}
  ];
  If[Length[matches] == 0, Return[$Failed]];
  bgMatches = Select[matches, (#["id"] >= 10) &];
  If[preferBG && Length[bgMatches] >= 1, First[bgMatches], First[matches]]
];

mpZBG = mpFindClassByMass["MZ", FeynArts`V, True];
mpWBG = mpFindClassByMass["MW", FeynArts`V, True];
mpHBG = mpFindClassByMass["MH", FeynArts`S, True];
(* Background photon: massless self-conjugate neutral V[id >= 10] *)
mpABG = FirstCase[FeynArts`M$ClassesDescription,
  HoldPattern[(FeynArts`V[id_] == rhs_List)] /;
    id >= 10 && TrueQ[Lookup[rhs, FeynArts`Mass, None] === 0] && TrueQ[Lookup[rhs, FeynArts`SelfConjugate, False]] :>
    <|"id" -> id, "field" -> FeynArts`V[id], "rhs" -> rhs|>,
  <|"id" -> 10, "field" -> FeynArts`V[10], "rhs" -> {}|>,
  {1}
];
(* Determine electric charge sign of W_hat (V[30]): Q = +1 => W+ = V[30], W- = -V[30]; Q = -1 => W- = V[30], W+ = -V[30] *)
mpWQSign = Module[{qn = Lookup[mpWBG["rhs"], FeynArts`QuantumNumbers, {}], qList, qVal, cSym},
  qList = Flatten[{qn}];
  cSym = FirstCase[qList, s_Symbol /; MemberQ[{"Charge", "Q"}, SymbolName[s]], None, Infinity];
  qVal = Which[
    !FreeQ[qList, Rule[s_Symbol /; MemberQ[{"Charge", "Q"}, SymbolName[s]], _]],
      FirstCase[qList, Rule[s_Symbol /; MemberQ[{"Charge", "Q"}, SymbolName[s]], v_] :> v, 1, Infinity],
    cSym =!= None,
      Coefficient[Total[qList], cSym],
    True, 1
  ];
  If[NumericQ[qVal] && qVal < 0, -1, 1]
];
mpWPlusField = If[mpWQSign > 0, mpWBG["field"], -mpWBG["field"]];
mpWMinusField = If[mpWQSign > 0, -mpWBG["field"], mpWBG["field"]];

(* Dynamically resolve fermion token -> FeynArts field expression via M$ClassesDescription *)
mpFindFermion[massName_String, isAntiQ_, colSym_:None] := Module[{target = ToUpperCase[massName], found = $Failed},
  Do[
    If[MatchQ[entry, HoldPattern[FeynArts`F[_] == _List]],
      Module[{t = entry[[1, 1]], rhs = entry[[2]], mOpt, idxs, hasGen, hasCol, mList, genPos, field},
        mOpt = Lookup[rhs, FeynArts`Mass, {}];
        idxs = Lookup[rhs, FeynArts`Indices, {}];
        hasGen = !FreeQ[idxs, s_Symbol /; SymbolName[s] === "Generation"];
        hasCol = !FreeQ[idxs, s_Symbol /; SymbolName[s] === "Colour"];
        mList = Which[
          ListQ[mOpt], mOpt,
          Head[mOpt] === Symbol && hasGen, Table[mOpt[g], {g, 3}],
          True, {mOpt}
        ];
        If[!FreeQ[mList, s_Symbol /; ToUpperCase[SymbolName[s]] === target],
          genPos = FirstPosition[mList, s_Symbol /; ToUpperCase[SymbolName[s]] === target, {1}][[1]];
          field = If[hasCol,
            FeynArts`F[t, {genPos, If[colSym === None, 1, colSym]}],
            FeynArts`F[t, {genPos}]
          ];
          found = <|"field" -> If[isAntiQ, -field, field], "fa_type" -> t, "gen" -> genPos, "has_colour" -> hasCol,
            "mass_symbol" -> ToLowerCase[massName]|>;
          Break[];
        ];
      ]
    ],
    {entry, FeynArts`M$ClassesDescription}
  ];
  found
];

mpResolveParticleToken[tok_String, colSym_:None] := Switch[tok,
  "e-",   mpFindFermion["ME", False, colSym]["field"],
  "e+",   mpFindFermion["ME", True, colSym]["field"],
  "mu-",  mpFindFermion["MM", False, colSym]["field"],
  "mu+",  mpFindFermion["MM", True, colSym]["field"],
  "tau-", mpFindFermion["ML", False, colSym]["field"],
  "tau+", mpFindFermion["ML", True, colSym]["field"],
  "b",    mpFindFermion["MB", False, colSym]["field"],
  "bbar", mpFindFermion["MB", True, colSym]["field"],
  "t",    mpFindFermion["MT", False, colSym]["field"],
  "tbar", mpFindFermion["MT", True, colSym]["field"],
  "Z",    mpZBG["field"],
  "H",    mpHBG["field"],
  "W+",   mpWPlusField,
  "W-",   mpWMinusField,
  _,      mpFail["Unknown particle token: " <> tok]
];

mpAllGaugeXi = DeleteDuplicates[Cases[{FeynArts`M$ClassesDescription, FeynArts`M$CouplingMatrices},
  z_ /; mpHead[z, "GaugeXi"], Infinity]];
(* Match ONLY named gauge symbols after model-level GaugeXi[S[1|10]]=1 evaluates;
   never use a catch-all GaugeXi[___] :> xiVal that corrupts generic GaugeXi[S] -> fake Sqrt[xi_Q]*MH! *)
mpMakeGaugeRules[xiVal_] := {
  (g_Symbol[s_Symbol] /; SymbolName[g] === "GaugeXi" && SymbolName[s] === "Q") :> xiVal,
  (g_Symbol[s_Symbol] /; SymbolName[g] === "GaugeXi" && MemberQ[{"bg", "g", "G", "B"}, SymbolName[s]]) :> 1
};

mpReport["classes_introspection"] = <|
  "class_count" -> Length[mpClassMap],
  "background_photon" -> ToString[mpABG["field"], InputForm],
  "background_Z" -> ToString[mpZBG["field"], InputForm],
  "background_W" -> ToString[mpWBG["field"], InputForm],
  "background_W_charge_sign" -> mpWQSign,
  "background_H" -> ToString[mpHBG["field"], InputForm],
  "gauge_xi_symbols" -> (ToString[#, InputForm] &) /@ mpAllGaugeXi,
  "classes" -> mpClassMap
|>;

(* Electron Yukawa / Goldstone exclusion restriction at me = 0 (never edits .mod!) *)
mpElectronZeroRestrictions = {
  FeynArts`ExcludeFieldPoints -> {
    FeynArts`FieldPoint[0 | 1 | 2][-FeynArts`F[2, {1}], FeynArts`F[2, {1}], FeynArts`S[1 | 10]],
    FeynArts`FieldPoint[0 | 1 | 2][-FeynArts`F[2, {1}], FeynArts`F[2, {1}], FeynArts`S[2 | 20]],
    FeynArts`FieldPoint[0 | 1 | 2][-FeynArts`F[2, {1}], FeynArts`F[1, {1}], FeynArts`S[3 | 30]]
  },
  Global`NoQuarkMixing
};

(* --- Section 3: Probe ALL Requested Processes (Zero-Mod-Edit, CTOrder 0/1/2, Arbitrary GaugeXi) --- *)
mpSymXiSpec = Lookup[mpCfg, "symbolic_xi_probe", <|"token" -> "xiQ", "wl_expr" -> "Global`xiQ"|>];
mpSymXi = ToExpression[mpSymXiSpec["wl_expr"], InputForm];
mpXiSpecs = Lookup[mpCfg, "xi_q_specs", {<|"token" -> "1", "wl_expr" -> "1"|>, <|"token" -> "2", "wl_expr" -> "2"|>}];
mpProcessSpecs = Lookup[mpCfg, "process_specs", {}];

mpTop0 = FeynArts`CreateTopologies[0, 2 -> 2];
mpTop1Bare = FeynArts`CreateTopologies[1, 2 -> 2, FeynArts`ExcludeTopologies -> {FeynArts`Tadpoles, FeynArts`WFCorrections}];
mpTop1CT = Select[FeynArts`CreateCTTopologies[1, 2 -> 2, FeynArts`ExcludeTopologies -> {FeynArts`Tadpoles}],
  FreeQ[#, FeynArts`Vertex[1, _]] &];
mpTop2CT = Select[FeynArts`CreateCTTopologies[2, 2 -> 2, FeynArts`ExcludeTopologies -> {FeynArts`Tadpoles, FeynArts`WFCorrections}],
  FreeQ[#, FeynArts`Vertex[1, _]] &];
mpTop2Tree = Select[mpTop2CT, FreeQ[#, FeynArts`Propagator[FeynArts`Loop[1]]] &];
mpTop2Mix = Select[mpTop2CT, !FreeQ[#, FeynArts`Propagator[FeynArts`Loop[1]]] &];

mpProcResults = <||>;

Do[
  Module[
    {pid = pSpec["process_id"], inToks = pSpec["initial_tokens"], outToks = pSpec["final_tokens"],
     outMassStrs = pSpec["final_mass_symbols"], zPol = pSpec["zero_mass_policy"],
     inFields, outFields, prcExpr, m3Sym, m4Sym, procWorkDir, zeroRules,
     bornF, bornFA, bornAmps, loop1F, loop1FASym, loop1AmpsSym,
     ct1F, ct1FA, ct1Amps, ct2F, ct2FA, ct2Amps, ct2TreeAmps, ct2MixAmps,
     symXiPresent, zeroAppliedOK, qcdCount, xiCounts = <||>,
     cardOut, cardPath, pChecks = <||>},

    inFields = {mpResolveParticleToken[inToks[[1]]], mpResolveParticleToken[inToks[[2]]]};
    outFields = {
      mpResolveParticleToken[outToks[[1]], Global`o1],
      mpResolveParticleToken[outToks[[2]], Global`o2]
    };
    prcExpr = inFields -> outFields;
    m3Sym = Symbol["Global`" <> outMassStrs[[1]]];
    m4Sym = Symbol["Global`" <> outMassStrs[[2]]];

    (* Isolated ABISS directory per process — zero edits to .mod! *)
    procWorkDir = FileNameJoin[{mpOutDir, "proc_" <> pid}];
    CreateDirectory[FileNameJoin[{procWorkDir, "input"}], CreateIntermediateDirectories -> True];
    SetDirectory[procWorkDir];
    ABISS`SetPath[procWorkDir <> "/"];
    ABISS`SetProcess[prcExpr];
    Put[{
      ABISS`SP[Global`p1, Global`p1] -> 0,
      ABISS`SP[Global`p2, Global`p2] -> 0,
      ABISS`SP[Global`p3, Global`p3] -> m3Sym^2,
      ABISS`SP[Global`p4, Global`p4] -> m4Sym^2,
      ABISS`SP[Global`p1 + Global`p2, Global`p1 + Global`p2] -> Global`s,
      ABISS`SP[Global`p1 - Global`p3, Global`p1 - Global`p3] -> Global`t,
      ABISS`SP[Global`p1 - Global`p4, Global`p1 - Global`p4] -> m3Sym^2 + m4Sym^2 - Global`s - Global`t
    }, FileNameJoin[{procWorkDir, "input", "kinematics.m"}]];
    Export[FileNameJoin[{procWorkDir, "input", "integral_families.m"}],
      "userLoopMomenta = {q1};\nuserIntegralFamiliesNames = {};\n", "Text"];
    ABISS`ImportInput[];

    (* Dynamic SetZeroMassParticles without touching SMbgfQCD_CMS_2Loop.mod *)
    zeroRules = ToExpression[zPol["abiss_zero_mass_wl"], InputForm];
    ABISS`SetZeroMassParticles[zeroRules];

    SetOptions[FeynArts`InsertFields,
      FeynArts`Model -> mpModelStem,
      FeynArts`GenericModel -> mpGenericStem,
      FeynArts`InsertionLevel -> {FeynArts`Particles},
      FeynArts`Restrictions -> mpElectronZeroRestrictions];

    (* CTOrder = 0: Born + 1-loop bare (symbolic GaugeXi) *)
    bornF = FeynArts`InsertFields[mpTop0, prcExpr];
    bornFA = FeynArts`CreateFeynAmp[bornF, FeynArts`GaugeRules -> mpMakeGaugeRules[1]];
    bornAmps = ABISS`ExtractAmplitude[bornFA];

    loop1F = FeynArts`InsertFields[mpTop1Bare, prcExpr];
    loop1FASym = FeynArts`CreateFeynAmp[loop1F, FeynArts`GaugeRules -> mpMakeGaugeRules[mpSymXi]];
    loop1AmpsSym = ABISS`ExtractAmplitude[loop1FASym];

    (* Verify symbolic GaugeXi genuinely appears in bare 1-loop amplitudes and NEVER corrupts physical Higgs MH *)
    symXiPresent = !FreeQ[loop1AmpsSym, mpSymXi] &&
      FreeQ[loop1AmpsSym, z_ /; mpHead[z, "GaugeXi"]] &&
      FreeQ[loop1AmpsSym, Power[mpSymXi, 1/2] * (s_Symbol /; ToUpperCase[SymbolName[s]] === "MH")];

    (* Check numerical xi_Q instantiations (xi_Q = 1, xi_Q = 2) *)
    Do[
      Module[{xiTok = xs["token"], xiV = ToExpression[xs["wl_expr"], InputForm], ampsXi},
        ampsXi = ABISS`ExtractAmplitude[FeynArts`CreateFeynAmp[loop1F, FeynArts`GaugeRules -> mpMakeGaugeRules[xiV]]];
        xiCounts[xiTok] = <|
          "loop1_count" -> Length[ampsXi],
          "free_of_unresolved_gauge_xi" -> FreeQ[ampsXi, z_ /; mpHead[z, "GaugeXi"]]
        |>;
      ],
      {xs, mpXiSpecs}
    ];

    (* Check QCD 1-loop gluon presence (must be > 0 for bbbar/ttbar, == 0 for mumu/zh/ww!) *)
    qcdCount = Length[ABISS`ExtractAmplitude[FeynArts`CreateFeynAmp[
      FeynArts`InsertFields[mpTop1Bare, prcExpr, FeynArts`LastSelections -> {FeynArts`V[5]}],
      FeynArts`GaugeRules -> mpMakeGaugeRules[1]]]];

    (* CTOrder = 1: 1-loop counterterm diagrams *)
    ct1F = FeynArts`InsertFields[mpTop1CT, prcExpr];
    ct1FA = FeynArts`CreateFeynAmp[ct1F, FeynArts`GaugeRules -> mpMakeGaugeRules[1]];
    ct1Amps = ABISS`ExtractAmplitude[ct1FA];

    (* CTOrder = 2: 2-loop counterterm diagrams (both 1L x 1LCT and Tree x CT2, single-pass!) *)
    ct2TreeAmps = ABISS`ExtractAmplitude[FeynArts`CreateFeynAmp[
      FeynArts`InsertFields[mpTop2Tree, prcExpr], FeynArts`GaugeRules -> mpMakeGaugeRules[1]]];
    ct2MixAmps = ABISS`ExtractAmplitude[FeynArts`CreateFeynAmp[
      FeynArts`InsertFields[mpTop2Mix, prcExpr], FeynArts`GaugeRules -> mpMakeGaugeRules[1]]];
    ct2Amps = Join[ct2TreeAmps, ct2MixAmps];

    (* Verify SetZeroMassParticles took effect in ABISS and dynamically zeros only non-protected masses *)
    Module[{bornZeroed = bornAmps /. zeroRules,
            abissZeroSet = TrueQ[ABISS`Private`zeroMassSub === zeroRules],
            protectedIntact = AllTrue[
              zPol["protected_external_masses"],
              Function[pName, FreeQ[First /@ zeroRules, Symbol["Global`" <> pName]]]
            ]},
      zeroAppliedOK = abissZeroSet && protectedIntact && AllTrue[
        zPol["zeroed_mass_symbols"],
        Function[zName,
          FreeQ[bornZeroed, Symbol["Global`" <> zName] | Symbol["Global`" <> ToUpperCase[zName]]]
        ]
      ];
    ];

    pChecks["born_count_matches"] = (Length[bornAmps] === pSpec["expected_born_count"]);
    pChecks["loop1_nonempty"] = (Length[loop1AmpsSym] > 0);
    pChecks["ct1_nonempty"] = (Length[ct1Amps] > 0);
    pChecks["ct2_nonempty"] = (Length[ct2Amps] > 0);
    pChecks["ct2_tree_and_mix_present"] = (Length[ct2TreeAmps] > 0 && Length[ct2MixAmps] > 0);
    pChecks["symbolic_xi_present"] = symXiPresent;
    pChecks["all_xi_q_resolved"] = AllTrue[Values[xiCounts], TrueQ[#["free_of_unresolved_gauge_xi"]] &];
    pChecks["qcd_gluon_presence_consistent"] = If[TrueQ[pSpec["has_qcd_1loop"]], qcdCount > 0, qcdCount === 0];
    pChecks["zero_mass_policy_applied"] = zeroAppliedOK;

    cardOut = <|
      "process_id" -> pid,
      "reaction" -> pSpec["reaction"],
      "model" -> mpModelName,
      "generic_model" -> mpGenericName,
      "feynarts_process_wl" -> ToString[prcExpr, InputForm],
      "final_mass_symbols" -> outMassStrs,
      "zero_mass_policy" -> zPol,
      "benchmark_point" -> <|
        "s_GeV2" -> pSpec["benchmark_s_gev2"],
        "t_GeV2" -> pSpec["benchmark_t_gev2"],
        "mu_GeV" -> pSpec["benchmark_mu_gev"]
      |>,
      "diagram_counts" -> <|
        "born" -> Length[bornAmps],
        "loop1_bare_1pi" -> Length[loop1AmpsSym],
        "loop1_qcd_gluon" -> qcdCount,
        "ct1_total" -> Length[ct1Amps],
        "ct2_total" -> Length[ct2Amps],
        "ct2_tree_order2" -> Length[ct2TreeAmps],
        "ct2_1loop_x_ct1" -> Length[ct2MixAmps]
      |>
    |>;
    cardPath = FileNameJoin[{mpOutDir, "process_card_" <> pid <> ".json"}];
    mpWriteJSON[cardPath, cardOut];

    mpProcResults[pid] = <|
      "process_id" -> pid,
      "reaction" -> pSpec["reaction"],
      "feynarts_process_wl" -> ToString[prcExpr, InputForm],
      "born_count" -> Length[bornAmps],
      "loop1_1pi_count" -> Length[loop1AmpsSym],
      "loop1_qcd_gluon_count" -> qcdCount,
      "ct_order_counts" -> <|
        "0" -> Length[bornAmps],
        "1" -> Length[ct1Amps],
        "2" -> Length[ct2Amps]
      |>,
      "ct2_breakdown" -> <|
        "tree_ct2" -> Length[ct2TreeAmps],
        "loop1_x_ct1" -> Length[ct2MixAmps]
      |>,
      "symbolic_xi_present_in_bare_1loop" -> symXiPresent,
      "xi_q_evaluations" -> xiCounts,
      "zero_mass_policy_applied" -> zeroAppliedOK,
      "process_card_path" -> cardPath,
      "checks" -> pChecks,
      "passed" -> AllTrue[Values[pChecks], TrueQ]
    |>;
    mpCheck["process_" <> pid <> "_passed", mpProcResults[pid]["passed"]];
  ],
  {pSpec, mpProcessSpecs}
];

mpReport["processes"] = mpProcResults;
mpReport["passed"] = AllTrue[mpReport["checks"], TrueQ[#["passed"]] &];
mpWriteReport[];
Exit[If[TrueQ[mpReport["passed"]], 0, 2]];
