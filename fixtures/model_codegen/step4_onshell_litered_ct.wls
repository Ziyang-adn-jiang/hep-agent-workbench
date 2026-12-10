(* Step 4A: Clean-Room 2-Loop CMS On-Shell LiteRed Counterterm Evaluator
   Operates strictly on SMbgfQCD_CMS_2Loop.mod (plus Lorentzbgf_2Loop.gen / Lorentzbgf.gen).
   Zero references to any legacy model. Zero Re[...]/Im[...]/non-CKM Conjugate[...] approximations.

   Pipeline:
   1. Dynamic introspection of SMbgfQCD_CMS_2Loop.mod (CT1/CT2 sign locking, GaugeXi symbols, PRTS tadpole structure).
   2. 1-loop (arbitrary xi_Q) & 2-loop (O(alpha*alpha_s) + optional O(alpha_s^2)) 2-point self-energy & tadpole generation:
      Sigma^{AA}, Sigma^{AZ}, Sigma^{ZZ}, Sigma^{WW}, Sigma^{HH}, Sigma^{f} (incl. 1L x 1LCT), T^H.
   3. Automatic LiteRed IBP reduction + exact Frobenius/Taylor expansion in (k^2 - s0)^n (n = 0, 1, 2, ...)
      around s0 in {0, m_f^2, mu_W^2, mu_Z^2, mu_H^2}, symbolically asserting 0 spurious 1/(k^2 - s0)^p poles.
   4. High-precision (>= 75 working digits, >= 70 verified digits) master evaluation via exact 1L/factorized analytic
      series + AMFlow2 (Theorem 1 measure: I_ABISS^(2,4) = -Pi^(4 - 2*eps) * I_AMF^(2,4)) with disk cache.
   5. Exact PRTS + CMS 1L & 2L counterterm solve (incl. 2x2 A-Z pole det[Gamma_hat(mu_Z^2)] = 0 and exact 2L chiral
      fermion on-shell pole/residue system) -> ABISS-compatible rule tables + JSON report. *)

$HistoryLength = 0;
$AllowInternet = False;
ctStart = AbsoluteTime[];

(* --- Section 0: JSON I/O, formatting, and config parsing --- *)
ctReadJSON[path_String] := Module[{res, txt},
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

ctWriteJSON[path_String, data_] := Module[{dir = DirectoryName[path]},
  If[StringQ[dir] && StringLength[dir] > 0 && !DirectoryQ[dir],
    CreateDirectory[dir, CreateIntermediateDirectories -> True]
  ];
  Export[path, data, "RawJSON"]
];

ctConfigWLPath = Environment["HEP_STEP4_CT_CONFIG_WL"];
ctConfigPath = Environment["HEP_STEP4_CT_CONFIG"];
If[(!StringQ[ctConfigPath] || StringLength[ctConfigPath] == 0) && Length[$ScriptCommandLine] >= 2,
  ctConfigPath = $ScriptCommandLine[[2]]
];
If[StringQ[ctConfigWLPath] && FileExistsQ[ctConfigWLPath],
  ctCfg = Get[ctConfigWLPath],
  If[!StringQ[ctConfigPath] || !FileExistsQ[ctConfigPath],
    Print["STEP4_CT_ERROR: Missing HEP_STEP4_CT_CONFIG_WL / HEP_STEP4_CT_CONFIG path."];
    Exit[2]
  ];
  ctCfg = If[StringEndsQ[ctConfigPath, ".m"], Get[ctConfigPath], ctReadJSON[ctConfigPath]]
];
If[!AssociationQ[ctCfg],
  Print["STEP4_CT_ERROR: Failed to parse config Association."];
  Exit[2]
];

ctOutDir = Lookup[ctCfg, "output_dir", DirectoryName[ExpandFileName[ctConfigPath]]];
ctCacheDir = Lookup[ctCfg, "cache_dir", FileNameJoin[{ctOutDir, "cache"}]];
CreateDirectory[ctOutDir, CreateIntermediateDirectories -> True];
CreateDirectory[ctCacheDir, CreateIntermediateDirectories -> True];

ctWP = Max[75, Round[Lookup[ctCfg, "working_precision", 95]]];
ctAMFGoal = Max[75, Round[Lookup[ctCfg, "amflow_precision_goal", 78]]];
ctVerifiedTarget = Max[70, Round[Lookup[ctCfg, "verified_digits_target", 70]]];
ctTools = Lookup[ctCfg, "tools", <||>];
ctOrders = Lookup[ctCfg, "orders", {"1L_EW", "1L_QCD", "2L_MIXED_EW_QCD"}];
ctXiValues = Lookup[ctCfg, "xi_q_values", {"1", "2"}];
ctFermionTokens = Lookup[ctCfg, "fermions", {"e", "mu", "b", "t"}];
ctAlphaScheme = Lookup[ctCfg, "alpha_scheme", "alpha_0_massive_6f"];
ctRetainLightQuarks = TrueQ[Lookup[ctCfg, "retain_closed_light_quark_masses", True]];

ctReportPath = FileNameJoin[{ctOutDir, "step4_counterterms_report.json"}];
ctReport = <|
  "schema_version" -> Lookup[ctCfg, "schema_version", "bgf_cms_2loop.step4.counterterms.v1"],
  "passed" -> False,
  "model_name" -> Lookup[ctTools, "model_name", "SMbgfQCD_CMS_2Loop"],
  "generic_model_name" -> Lookup[ctTools, "generic_model_name", "Lorentzbgf_2Loop"],
  "working_precision" -> ctWP,
  "amflow_precision_goal" -> ctAMFGoal,
  "verified_digits_target" -> ctVerifiedTarget,
  "orders" -> ctOrders,
  "alpha_scheme" -> ctAlphaScheme,
  "retain_closed_light_quark_masses" -> ctRetainLightQuarks,
  "mu_R" -> Lookup[ctCfg, "mu_R", "1"],
  "normalization" -> <|
    "dimension" -> "d = 4 - 2*eps",
    "loop_measure_feynarts" -> "mu^(4 - d) / (2*Pi)^d * int d^d q",
    "amflow_theorem1_bridge" -> "I_ABISS^(L, 4) = (I * Pi^((4 - 2*eps)/2))^L * I_AMF^(L, 4)",
    "scheme" -> "PRTS + Complex-Mass Scheme (analytic continuation, zero Re/Im/non-CKM Conjugate)"
  |>,
  "checks" -> {},
  "results_by_xi_q" -> <||>
|>;

ctCheck[name_String, ok_, detail_String:""] := (
  ctReport["checks"] = Append[ctReport["checks"],
    If[StringLength[detail] > 0,
      <|"name" -> name, "passed" -> TrueQ[ok], "detail" -> detail|>,
      <|"name" -> name, "passed" -> TrueQ[ok]|>
    ]]
);

ctWriteReport[] := (
  ctReport["elapsed_seconds"] = N[AbsoluteTime[] - ctStart];
  ctWriteJSON[ctReportPath, ctReport]
);

ctFail[msg_String] := (
  ctReport["error"] = msg;
  ctWriteReport[];
  Print["STEP4_CT_ERROR: ", msg];
  Exit[2]
);

ctParseExact[val_] := Which[
  IntegerQ[val] || Head[val] === Rational, val,
  NumericQ[val], Rationalize[val, 0],
  StringQ[val],
    Block[{$Context = "Global`", $ContextPath = {"System`", "Global`"}},
      ToExpression[StringTrim[val], InputForm]
    ],
  True, ctFail["Cannot parse exact expression: " <> ToString[val, InputForm]]
];

ctFmtReal[x_, digits_Integer:80] := Module[{nx},
  If[TrueQ[x == 0], Return["0"]];
  nx = N[x, Max[digits + 12, ctWP]];
  If[TrueQ[Abs[nx] == 0], Return["0"]];
  StringTrim[ToString[NumberForm[nx, digits, ExponentFunction -> (Null &)], OutputForm]]
];

ctFmtComplex[z_, digits_Integer:80] := <|
  "real" -> ctFmtReal[Re[z], digits],
  "imaginary" -> ctFmtReal[Im[z], digits]
|>;

ctSeriesToJSON[ser_, minPow_Integer:-2, maxPow_Integer:1, digits_Integer:80] := Module[{expanded, assoc = <||>},
  expanded = Expand[ser /. {Global`EL -> 1, Global`GS -> 1}];
  Do[
    assoc[ToString[p]] = ctFmtComplex[Coefficient[expanded, Global`eps, p], digits],
    {p, Range[minPow, maxPow]}
  ];
  assoc
];

(* Split a symbolic EL/GS expression into explicit perturbative order buckets for unambiguous JSON *)
ctSplitCouplingOrders[expr_] := Module[{ex = Expand[expr]},
  <|
    "ew_el1" -> Expand[Coefficient[Coefficient[ex, Global`GS, 0], Global`EL, 1] * Global`EL],
    "ew_el2" -> Expand[Coefficient[Coefficient[ex, Global`GS, 0], Global`EL, 2] * Global`EL^2],
    "qcd_gs2" -> Expand[Coefficient[Coefficient[ex, Global`EL, 0], Global`GS, 2] * Global`GS^2],
    "mixed_el1_gs2" -> Expand[Coefficient[Coefficient[ex, Global`EL, 1], Global`GS, 2] * Global`EL * Global`GS^2],
    "mixed_el2_gs2" -> Expand[Coefficient[Coefficient[ex, Global`EL, 2], Global`GS, 2] * Global`EL^2 * Global`GS^2]
  |>
];

(* Exact graph-theoretic 1PI & tadpole-free topology predicate (version-independent):
   returns True iff no single internal propagator is a bridge in the undirected vertex multigraph. *)
ctIs1PIQ[top_] := Module[{props, intProps, verts, isConnectedWithout},
  props = Cases[top, FeynArts`Propagator[t_][v1_, v2_, ___] :> {t, v1, v2}, Infinity];
  intProps = Select[props, !MatchQ[#[[1]], FeynArts`Incoming | FeynArts`Outgoing] &];
  If[Length[intProps] == 0, Return[True]];
  verts = DeleteDuplicates[Flatten[intProps[[All, {2, 3}]]]];
  If[Length[verts] <= 1, Return[True]];
  isConnectedWithout[dropIdx_Integer] := Module[{edges, adj, visited, queue, cur, nbrs},
    edges = Delete[intProps, dropIdx][[All, {2, 3}]];
    adj = AssociationMap[{} &, verts];
    Do[
      If[e[[1]] =!= e[[2]],
        adj[e[[1]]] = Append[adj[e[[1]]], e[[2]]];
        adj[e[[2]]] = Append[adj[e[[2]]], e[[1]]];
      ],
      {e, edges}
    ];
    visited = <|First[verts] -> True|>;
    queue = {First[verts]};
    While[Length[queue] > 0,
      cur = First[queue]; queue = Rest[queue];
      nbrs = adj[cur];
      Do[
        If[!KeyExistsQ[visited, nb], visited[nb] = True; queue = Append[queue, nb]],
        {nb, nbrs}
      ];
    ];
    Length[visited] === Length[verts]
  ];
  AllTrue[Range[Length[intProps]], isConnectedWithout]
];

ctHead[x_, name_String] := !AtomQ[x] && Head[Head[x]] === Symbol && SymbolName[Head[x]] === name;
ctLorentzIndex[x_] := ctHead[x, "Index"] && Length[x] == 2 && Head[x[[1]]] === Symbol && SymbolName[x[[1]]] === "Lorentz";

(* --- Section 1: Load ABISS + FeynArts + Clean-Room SMbgfQCD_CMS_2Loop.mod --- *)
Off[FrontEndObject::notavail];
Off[General::stop];

ctAbissPath = Lookup[ctTools, "abiss_m", Environment["HEP_ABISS_PATH"]];
ctModelPath = Lookup[ctTools, "model_mod", ""];
ctModelName = Lookup[ctTools, "model_name", "SMbgfQCD_CMS_2Loop"];
ctGenericPath = Lookup[ctTools, "generic_gen", ""];
ctGenericName = Lookup[ctTools, "generic_model_name", "Lorentzbgf_2Loop"];
ctLiteRedPath = Lookup[ctTools, "litered_path", ""];
ctAMFlowPath = Lookup[ctTools, "amflow_m", Environment["HEP_AMFLOW2_PATH"]];
ctKiraBin = Lookup[ctTools, "kira_bin", "/opt/hep/kira3/bin/kira"];
ctFermatBin = Lookup[ctTools, "fermat_bin", "/opt/hep/fermat/fer64"];

If[!FileExistsQ[ctAbissPath], ctFail["Missing ABISS package: " <> ToString[ctAbissPath]]];
If[!FileExistsQ[ctModelPath], ctFail["Missing SMbgfQCD_CMS_2Loop.mod: " <> ToString[ctModelPath]]];
If[!FileExistsQ[ctGenericPath], ctFail["Missing generic .gen file: " <> ToString[ctGenericPath]]];

Symbol["FeynArts`Discard"];
Symbol["Global`NoQuarkMixing"];
Get[ctAbissPath];

(* Register clean-room model & generic directories cleanly without modifying read-only FeynArts! *)
ctModelDir = DirectoryName[ExpandFileName[ctModelPath]];
ctGenericDir = DirectoryName[ExpandFileName[ctGenericPath]];
ctModelStem = If[StringEndsQ[ctModelPath, ".mod"], StringDrop[ExpandFileName[ctModelPath], -4], ExpandFileName[ctModelPath]];
ctGenericStem = If[StringEndsQ[ctGenericPath, ".gen"], StringDrop[ExpandFileName[ctGenericPath], -4], ExpandFileName[ctGenericPath]];
$Path = DeleteDuplicates[Join[{ctModelDir, ctGenericDir}, $Path]];
If[ValueQ[FeynArts`$ModelPath],
  FeynArts`$ModelPath = DeleteDuplicates[Join[{ctModelDir, ctGenericDir}, Flatten[{FeynArts`$ModelPath}]]],
  FeynArts`$ModelPath = {ctModelDir, ctGenericDir}
];

ctAbissWork = FileNameJoin[{ctOutDir, "abiss_ct_work"}];
CreateDirectory[FileNameJoin[{ctAbissWork, "input"}], CreateIntermediateDirectories -> True];
SetDirectory[ctAbissWork];
ABISS`SetPath[ctAbissWork <> "/"];
ABISS`SetProcess[{FeynArts`F[2, {1}], -FeynArts`F[2, {1}]} -> {FeynArts`F[4, {3, Global`o1}], -FeynArts`F[4, {3, Global`o2}]}];
Put[{
  ABISS`SP[Global`p1, Global`p1] -> 0,
  ABISS`SP[Global`p2, Global`p2] -> 0,
  ABISS`SP[Global`p3, Global`p3] -> Global`mb^2,
  ABISS`SP[Global`p4, Global`p4] -> Global`mb^2,
  ABISS`SP[Global`p1 + Global`p2, Global`p1 + Global`p2] -> Global`s,
  ABISS`SP[Global`p1 - Global`p3, Global`p1 - Global`p3] -> Global`t,
  ABISS`SP[Global`p1 - Global`p4, Global`p1 - Global`p4] -> 2*Global`mb^2 - Global`s - Global`t
}, FileNameJoin[{ctAbissWork, "input", "kinematics.m"}]];
Export[FileNameJoin[{ctAbissWork, "input", "integral_families.m"}],
  "userLoopMomenta = {q1};\nuserIntegralFamiliesNames = {};\n", "Text"];
ABISS`ImportInput[];
ABISS`SetZeroMassParticles[{}];

FeynArts`InitializeModel[ctModelStem, FeynArts`GenericModel -> ctGenericStem];
SetOptions[FeynArts`InsertFields,
  FeynArts`Model -> ctModelStem,
  FeynArts`GenericModel -> ctGenericStem,
  FeynArts`InsertionLevel -> {FeynArts`Particles},
  FeynArts`Restrictions -> {Global`NoQuarkMixing}];

(* Probe load at CTOrder 0 to verify SMbgfQCD_CMS_2Loop loads cleanly *)
ctProbeTop0 = FeynArts`CreateTopologies[0, 1 -> 1];
ctProbeLoad = FeynArts`InsertFields[ctProbeTop0, {FeynArts`V[10]} -> {FeynArts`V[10]}];
ctCheck["model_loaded_cleanly", !FailureQ[ctProbeLoad] && ValueQ[FeynArts`M$ClassesDescription]];

(* CRITICAL COEXISTENCE ORDER: Load AMFlow2 BEFORE LiteRed2 inside clean Global` context so
   AMFlow`Private`$JHead locks cleanly to Global`j and is never shadowed by LiteRed`j! *)
ctAMFlowLoaded = False;
If[MemberQ[ctOrders, "2L_MIXED_EW_QCD"] && StringQ[ctAMFlowPath] && FileExistsQ[ctAMFlowPath],
  Block[{$Context = "Global`", $ContextPath = {"System`", "Global`"}},
    Get[ctAMFlowPath];
  ];
  Module[{strictDE = Environment["HEP_STRICT_DESOLVER"], origDE = Environment["HEP_ORIGINAL_DESOLVER"],
          wkPath = Environment["HEP_WOLFRAM_KERNEL"]},
    Which[
      StringQ[strictDE] && FileExistsQ[strictDE],
        AMFlow`Private`$DESolverPath = strictDE,
      StringQ[origDE] && FileExistsQ[origDE],
        AMFlow`Private`$DESolverPath = origDE
    ];
    If[StringQ[wkPath] && StringLength[wkPath] > 0,
      AMFlow`Private`$WolframPath = wkPath
    ];
  ];
  If[NameQ["Kira`$KiraExecutable"] && StringQ[ctKiraBin] && FileExistsQ[ctKiraBin],
    Kira`$KiraExecutable = ctKiraBin
  ];
  If[NameQ["Kira`$FermatExecutable"] && StringQ[ctFermatBin] && FileExistsQ[ctFermatBin],
    Kira`$FermatExecutable = ctFermatBin
  ];
  If[NameQ["AMFlow`SetReductionOptions"],
    AMFlow`SetReductionOptions["IBPReducer" -> "Kira", "BlackBoxDot" -> 1]
  ];
  Module[{optNames = First /@ Options[AMFlow`SetAMFOptions]},
    AMFlow`SetAMFOptions["DESolver" -> "CPP", "D0" -> 4];
    If[MemberQ[optNames, "UseCache"], AMFlow`SetAMFOptions["UseCache" -> False]];
    If[MemberQ[optNames, "SplitTarget"], AMFlow`SetAMFOptions["SplitTarget" -> False]];
    If[MemberQ[optNames, "ChopPre"], AMFlow`SetAMFOptions["ChopPre" -> Max[75, ctAMFGoal]]];
  ];
  AMFlow`AMFlowInfo["NThread"] = 1;
  ctAMFlowLoaded = True;
];

(* Load LiteRed / LiteRed2 (read-only) AFTER AMFlow2 and auto-detect active context *)
ctLiteRedLoaded = False;
ctLiteRedCtx = "LiteRed`";
If[StringQ[ctLiteRedPath] && FileExistsQ[ctLiteRedPath],
  Module[{lrDir = DirectoryName[ExpandFileName[ctLiteRedPath]]},
    $Path = DeleteDuplicates[Join[{lrDir, ParentDirectory[lrDir]}, $Path]];
    Quiet[Check[Get[ctLiteRedPath], $Failed]];
    Which[
      NameQ["LiteRed`NewDsBasis"] || NameQ["LiteRed`NewBasis"],
        ctLiteRedCtx = "LiteRed`"; ctLiteRedLoaded = True,
      NameQ["LiteRed2`NewDsBasis"] || NameQ["LiteRed2`NewBasis"],
        ctLiteRedCtx = "LiteRed2`"; ctLiteRedLoaded = True,
      NameQ["Global`NewDsBasis"] || NameQ["Global`NewBasis"],
        ctLiteRedCtx = "Global`"; ctLiteRedLoaded = True,
      True,
        Quiet[Check[Needs["LiteRed`"], $Failed]];
        If[NameQ["LiteRed`NewDsBasis"] || NameQ["LiteRed`NewBasis"],
          ctLiteRedCtx = "LiteRed`"; ctLiteRedLoaded = True
        ]
    ];
  ]
];
ctCheck["litered_loaded", ctLiteRedLoaded, ToString[ctLiteRedPath] <> " (ctx=" <> ctLiteRedCtx <> ")"];

(* Dynamically introspect GaugeXi symbols from SMbgfQCD_CMS_2Loop M$ClassesDescription & M$CouplingMatrices *)
ctAllGaugeXiSyms = DeleteDuplicates[Cases[{FeynArts`M$ClassesDescription, FeynArts`M$CouplingMatrices},
  z_ /; ctHead[z, "GaugeXi"], Infinity]];
ctReport["introspected_gauge_xi_symbols"] = (ToString[#, InputForm] &) /@ ctAllGaugeXiSyms;

(* Build quantum GaugeXi replacement rules: match ONLY named gauge symbols AFTER SMbgfQCD_CMS_2Loop.mod's
   field-specific definitions (GaugeXi[S[1|10]]=1, GaugeXi[S[2|3]]=GaugeXi[Q], etc.) evaluate.
   NEVER use a catch-all GaugeXi[___] :> xiVal, which fires at the GENERIC level on GaugeXi[S] before
   S -> S[1] evaluates GaugeXi[S[1]] = 1 and would give internal Higgs propagators a fake Sqrt[xi_Q]*mh mass! *)
ctMakeGaugeRules[xiVal_] := {
  (g_Symbol[s_Symbol] /; SymbolName[g] === "GaugeXi" && SymbolName[s] === "Q") :> xiVal,
  (g_Symbol[s_Symbol] /; SymbolName[g] === "GaugeXi" && MemberQ[{"bg", "g", "G", "B"}, SymbolName[s]]) :> 1
};

(* Mass & EW symbol canonicalization *)
ctMassInputAssoc = Lookup[ctCfg, "masses", <||>];
ctExactMassMap = AssociationMap[ctParseExact[ctMassInputAssoc[#]] &, Keys[ctMassInputAssoc]];
ctMuExact = ctParseExact[Lookup[ctCfg, "mu_R", "1"]];

ctMWExact = ctExactMassMap["mw"];
ctMZExact = ctExactMassMap["mz"];
ctCW2Exact = Simplify[ctMWExact^2 / ctMZExact^2];
ctSW2Exact = Simplify[1 - ctCW2Exact];

ctMassNumAssoc = Association[
  Table[Symbol["Global`" <> k] -> N[ctExactMassMap[k], ctWP + 15], {k, Keys[ctExactMassMap]}]
];
ctMassNumAssoc[Global`cw] = Sqrt[N[ctCW2Exact, ctWP + 15]];
ctMassNumAssoc[Global`sw] = Sqrt[N[ctSW2Exact, ctWP + 15]];
ctMassNumAssoc[Global`cw2] = N[ctCW2Exact, ctWP + 15];
ctMassNumAssoc[Global`sw2] = N[ctSW2Exact, ctWP + 15];
ctMuNum = N[ctMuExact, ctWP + 15];
ctMuSub = If[TrueQ[ctMuExact == 1], 1, ctMuNum];

ctMassNumRulesAt[wp_Integer] := Join[
  Table[Symbol["Global`" <> k] -> N[ctExactMassMap[k], wp], {k, Keys[ctExactMassMap]}],
  {
    Global`cw -> Sqrt[N[ctCW2Exact, wp]],
    Global`sw -> Sqrt[N[ctSW2Exact, wp]],
    Global`cw2 -> N[ctCW2Exact, wp],
    Global`sw2 -> N[ctSW2Exact, wp],
    Global`\[Mu] -> If[TrueQ[ctMuExact == 1], 1, N[ctMuExact, wp]]
  }
];

(* Exact rational / Gaussian-rational squared-mass substitution rules for fast univariate-in-d Frobenius expansion *)
ctExactMassRules = Join[
  Table[Symbol["Global`" <> k] -> ctExactMassMap[k], {k, Keys[ctExactMassMap]}],
  {
    Global`cw2 -> ctCW2Exact,
    Global`sw2 -> ctSW2Exact,
    Global`cw -> Simplify[ctMWExact / ctMZExact],
    Power[Global`cw, n_Integer?EvenQ] :> ctCW2Exact^(n/2),
    Power[Global`sw, n_Integer?EvenQ] :> ctSW2Exact^(n/2)
  }
];
ctExactMassSqRules = Join[
  Flatten[Table[
    With[{sym = Symbol["Global`" <> k], mSq = Simplify[ctExactMassMap[k]^2]},
      {Power[sym, n_Integer?EvenQ] :> mSq^(n/2), sym -> ctExactMassMap[k]}
    ],
    {k, Keys[ctExactMassMap]}
  ]],
  {
    Global`cw2 -> ctCW2Exact,
    Global`sw2 -> ctSW2Exact,
    Global`cw -> Simplify[ctMWExact / ctMZExact],
    Power[Global`cw, n_Integer?EvenQ] :> ctCW2Exact^(n/2),
    Power[Global`sw, n_Integer?EvenQ] :> ctSW2Exact^(n/2)
  }
];

(* Exact symbolic EW relation rules (CMS: cw = mw/mz since Re[mw]>0, Re[mz]>0, sw^2 = 1 - mw^2/mz^2)
   so 1-loop BGF Ward identities and spurious-pole cancellations simplify algebraically to exact 0! *)
ctEWSymRules = {
  Global`cw2 -> Global`mw^2 / Global`mz^2,
  Global`sw2 -> 1 - Global`mw^2 / Global`mz^2,
  Global`cw -> Global`mw / Global`mz,
  Power[Global`sw, n_Integer?EvenQ] :> (1 - Global`mw^2 / Global`mz^2)^(n/2),
  Power[2*Pi, p_] :> 2^p * Pi^p
};

(* Canonicalize d-dependent powers of 2, 4, Pi, (2*Pi), and mu into atomic factors BEFORE Together[],
   so uncombined 2^(k-2d)*Pi^(-2d) vs (2*Pi)^(-2d) terms never block exact (d-4)^n cancellation! *)
ctCanonDimPowers[ex_] := Module[{p2, pPi, pMu, y},
  If[TrueQ[ex === 0], Return[0]];
  If[FreeQ[ex, Power[2 | 4 | Pi | Times[2, Pi] | Global`\[Mu], a_ /; !FreeQ[a, Global`d | Global`eps]]],
    Return[ex]
  ];
  y = ex /. {
    Power[Times[2, Pi], a_ /; !FreeQ[a, Global`d | Global`eps]] :>
      With[{ae = Expand[a]}, p2^ae * pPi^ae],
    Power[4, a_ /; !FreeQ[a, Global`d | Global`eps]] :>
      With[{ae = Expand[2*a]}, p2^ae],
    Power[2, a_ /; !FreeQ[a, Global`d | Global`eps]] :>
      With[{ae = Expand[a]}, p2^ae],
    Power[Pi, a_ /; !FreeQ[a, Global`d | Global`eps]] :>
      With[{ae = Expand[a]}, pPi^ae],
    Power[Global`\[Mu], a_ /; !FreeQ[a, Global`d | Global`eps]] :>
      With[{ae = Expand[a]}, pMu^ae]
  };
  y = y /. {
    Power[p2, Plus[c : (_Integer | _Rational), rest__]] :> 2^c * p2^Plus[rest],
    Power[pPi, Plus[c : (_Integer | _Rational), rest__]] :> Pi^c * pPi^Plus[rest],
    Power[pMu, Plus[c : (_Integer | _Rational), rest__]] :> Global`\[Mu]^c * pMu^Plus[rest]
  };
  y = Together[y];
  y /. {p2 -> 2, pPi -> Pi, pMu -> Global`\[Mu]}
];

(* Canonicalize non-zero masses sharing identical exact values (e.g. mu == md == 66/1000 in massive_6f)
   BEFORE IBP / partial-fractioning so symbolic 1/(m1^2 - m2^2) denominators never hit 0/0! *)
ctEqualMassCanonRules = Module[{nonZeroKeys, grouped, rules = {}},
  nonZeroKeys = Select[{"mw", "mz", "mh", "mt", "mb", "mc", "ms", "mu", "md", "ml", "mm", "me"},
    KeyExistsQ[ctExactMassMap, #] && !TrueQ[ctExactMassMap[#] == 0] &];
  grouped = GroupBy[nonZeroKeys, Simplify[ctExactMassMap[#]] &];
  Do[
    If[Length[grp] > 1,
      Do[AppendTo[rules, Symbol["Global`" <> grp[[k]]] -> Symbol["Global`" <> grp[[1]]]], {k, 2, Length[grp]}]
    ],
    {grp, Values[grouped]}
  ];
  rules
];

ctReport["masses_resolved"] = AssociationMap[ToString[ctExactMassMap[#], InputForm] &, Keys[ctExactMassMap]];

ctFAMassToLower = {
  Global`CW -> Global`cw, Global`SW -> Global`sw,
  Global`CW2 -> Global`cw^2, Global`SW2 -> Global`sw^2,
  Global`MW -> Global`mw, Global`MW2 -> Global`mw^2,
  Global`MZ -> Global`mz, Global`MZ2 -> Global`mz^2,
  Global`MH -> Global`mh, Global`MH2 -> Global`mh^2,
  Global`ME -> Global`me, Global`ME2 -> Global`me^2,
  Global`MM -> Global`mm, Global`MM2 -> Global`mm^2,
  Global`ML -> Global`ml, Global`ML2 -> Global`ml^2,
  Global`MU -> Global`mu, Global`MU2 -> Global`mu^2,
  Global`MC -> Global`mc, Global`MC2 -> Global`mc^2,
  Global`MD -> Global`md, Global`MD2 -> Global`md^2,
  Global`MS -> Global`ms, Global`MS2 -> Global`ms^2,
  Global`MT -> Global`mt, Global`MT2 -> Global`mt^2,
  Global`MB -> Global`mb, Global`MB2 -> Global`mb^2,
  Global`MLE[1] -> Global`me, Global`MLE[2] -> Global`mm, Global`MLE[3] -> Global`ml,
  Global`MQU[1] -> Global`mu, Global`MQU[2] -> Global`mc, Global`MQU[3] -> Global`mt,
  Global`MQD[1] -> Global`md, Global`MQD[2] -> Global`ms, Global`MQD[3] -> Global`mb,
  FeynArts`CW -> Global`cw, FeynArts`SW -> Global`sw,
  FeynArts`MW -> Global`mw, FeynArts`MZ -> Global`mz, FeynArts`MH -> Global`mh,
  FeynArts`ME -> Global`me, FeynArts`MM -> Global`mm, FeynArts`ML -> Global`ml,
  FeynArts`MU -> Global`mu, FeynArts`MD -> Global`md, FeynArts`MC -> Global`mc,
  FeynArts`MS -> Global`ms, FeynArts`MB -> Global`mb, FeynArts`MT -> Global`mt,
  FeynArts`EL -> Global`EL, FeynArts`GS -> Global`GS,
  Global`Alfa -> Global`EL^2 / (4*Pi), Global`Alfas -> Global`GS^2 / (4*Pi)
};

(* Standard BFM coupling symbols in case the model emits shorthand coupling symbols *)
ctBFMCouplingRules = {
  Global`gZlL -> ((-1/2) + Global`sw^2)/(Global`cw*Global`sw),
  Global`gZlR -> Global`sw^2/(Global`cw*Global`sw),
  Global`gZNL -> (1/2)/(Global`cw*Global`sw),
  Global`gZuL -> ((1/2) - (2/3)*Global`sw^2)/(Global`cw*Global`sw),
  Global`gZuR -> (-(2/3)*Global`sw^2)/(Global`cw*Global`sw),
  Global`gZdL -> ((-1/2) + (1/3)*Global`sw^2)/(Global`cw*Global`sw),
  Global`gZdR -> ((1/3)*Global`sw^2)/(Global`cw*Global`sw),
  Global`gAl -> 1, Global`gAu -> -2/3, Global`gAd -> 1/3,
  Global`gWNl -> 1/(Sqrt[2]*Global`sw), Global`gWlN -> 1/(Sqrt[2]*Global`sw),
  Global`gWud -> 1/(Sqrt[2]*Global`sw), Global`gWdu -> 1/(Sqrt[2]*Global`sw),
  Global`gWWZ -> Global`cw/Global`sw, Global`gWWA -> 1,
  Global`gWWWW -> 1/(Global`sw^2), Global`gWWZZ -> -(Global`cw^2)/(Global`sw^2),
  Global`gWWAZ -> Global`cw/Global`sw, Global`gWWAA -> -1,
  Global`Ql -> -1, Global`Qu -> 2/3, Global`Qd -> -1/3
};

ctSU3Gens = {
  {{0,1,0},{1,0,0},{0,0,0}}, {{0,-I,0},{I,0,0},{0,0,0}},
  {{1,0,0},{0,-1,0},{0,0,0}}, {{0,0,1},{0,0,0},{1,0,0}},
  {{0,0,-I},{0,0,0},{I,0,0}}, {{0,0,0},{0,0,1},{0,1,0}},
  {{0,0,0},{0,0,-I},{0,I,0}}, DiagonalMatrix[{1,1,-2}]/Sqrt[3]
}/2;

ctCleanIndicesAndCKM = {
  (z_ /; ctHead[z, "IndexDelta"] && Length[z] == 2 && IntegerQ[z[[1]]] && IntegerQ[z[[2]]]) :> KroneckerDelta[z[[1]], z[[2]]],
  (z_ /; ctHead[z, "IndexDelta"] && Length[z] == 2 && z[[1]] === z[[2]]) :> 1,
  (z_ /; ctHead[z, "SUNT"] && Length[z] == 2 && IntegerQ[z[[1]]] && IntegerQ[z[[2]]]) :> KroneckerDelta[z[[1]], z[[2]]],
  (z_ /; ctHead[z, "CKM"] && Length[z] == 2) :> KroneckerDelta[z[[1]], z[[2]]],
  (z_ /; ctHead[z, "CKMC"] && Length[z] == 2) :> KroneckerDelta[z[[1]], z[[2]]],
  HoldPattern[Conjugate[z_ /; ctHead[z, "CKM"] && Length[z] == 2]] :> KroneckerDelta[z[[1]], z[[2]]],
  (z_ /; ctHead[z, "Mass"] && Length[z] == 1 && MatchQ[z[[1]], FeynArts`F[2, {1}]]) :> Global`me,
  (z_ /; ctHead[z, "Mass"] && Length[z] == 1 && MatchQ[z[[1]], FeynArts`F[2, {2}]]) :> Global`mm,
  (z_ /; ctHead[z, "Mass"] && Length[z] == 1 && MatchQ[z[[1]], FeynArts`F[2, {3}]]) :> Global`ml,
  (z_ /; ctHead[z, "Mass"] && Length[z] == 1 && MatchQ[z[[1]], FeynArts`F[3, {1}]]) :> Global`mu,
  (z_ /; ctHead[z, "Mass"] && Length[z] == 1 && MatchQ[z[[1]], FeynArts`F[3, {2}]]) :> Global`mc,
  (z_ /; ctHead[z, "Mass"] && Length[z] == 1 && MatchQ[z[[1]], FeynArts`F[3, {3}]]) :> Global`mt,
  (z_ /; ctHead[z, "Mass"] && Length[z] == 1 && MatchQ[z[[1]], FeynArts`F[4, {1}]]) :> Global`md,
  (z_ /; ctHead[z, "Mass"] && Length[z] == 1 && MatchQ[z[[1]], FeynArts`F[4, {2}]]) :> Global`ms,
  (z_ /; ctHead[z, "Mass"] && Length[z] == 1 && MatchQ[z[[1]], FeynArts`F[4, {3}]]) :> Global`mb
};

(* Expand FeynArts IndexSum[body, {idx, nMax}] / IndexSum[body, {idx, nMin, nMax}] (e.g. CKM/WF CT1 vertices!)
   immediately so zero IndexSum heads survive into 1L x 1LCT reductions or numerical evaluation. *)
ctExpandIndexSums[expr_] := expr //. {
  (z_ /; ctHead[z, "IndexSum"] && Length[z] == 2 && MatchQ[z[[2]], {_Symbol, _Integer}]) :>
    Total[Table[(z[[1]] /. z[[2, 1]] -> ii) /. ctCleanIndicesAndCKM, {ii, 1, z[[2, 2]]}]],
  (z_ /; ctHead[z, "IndexSum"] && Length[z] == 2 && MatchQ[z[[2]], {_Symbol, _Integer, _Integer}]) :>
    Total[Table[(z[[1]] /. z[[2, 1]] -> ii) /. ctCleanIndicesAndCKM, {ii, z[[2, 2]], z[[2, 3]]}]]
};

ctEvalSumsAndColour[x_] := Module[{a = ctExpandIndexSums[x], sums, idxSym, idxMax},
  sums = DeleteDuplicates[Cases[a, z_ /; ctHead[z, "SumOver"] && Length[z] >= 2, {0, Infinity}]];
  a = a /. (z_ /; ctHead[z, "SumOver"]) :> 1;
  Do[
    idxSym = s[[1]]; idxMax = s[[2]];
    If[IntegerQ[idxMax],
      a = Total[Table[(a /. idxSym -> ii) /. ctCleanIndicesAndCKM, {ii, idxMax}]]
    ],
    {s, sums}
  ];
  a = ctExpandIndexSums[a];
  a = a /. (z_ /; ctHead[z, "SUNT"] && Length[z] == 3 && And @@ (IntegerQ /@ (List @@ z))) :>
    ctSU3Gens[[z[[1]], z[[2]], z[[3]]]];
  (* Simplify remaining SUNF products if gluon self-energy loops enter *)
  a = a /. (z_ /; ctHead[z, "SUNF"] && Length[z] == 3 && And @@ (IntegerQ /@ (List @@ z))) :>
    (-2*I*Tr[(ctSU3Gens[[z[[1]]]] . ctSU3Gens[[z[[2]]]] - ctSU3Gens[[z[[2]]]] . ctSU3Gens[[z[[1]]]]) . ctSU3Gens[[z[[3]]]]]);
  a /. ctCleanIndicesAndCKM
];

(* --- Section 2: Exact 105-digit 1-loop analytic master integral library (CMS complex masses) --- *)
ctRawA0[mSq_, epsSym_, wp_Integer:110, maxOrd_Integer:4] :=
  If[TrueQ[mSq == 0], 0,
    N[Normal[Series[-I * Pi^(2 - epsSym) * Gamma[epsSym - 1] * (N[mSq, wp])^(1 - epsSym), {epsSym, 0, maxOrd}]], wp]];

ctBubbleCrossLog2[r1_, r2_] := Module[{a = r1, b = r2, j1b, eta0, gVal},
  If[Re[a] < 0 && Re[b] > 1, Null,
    If[Re[b] < 0 && Re[a] > 1, {a, b} = {b, a},
      If[Abs[a - 1/2] > Abs[b - 1/2], {a, b} = {b, a}]]];
  If[a == b,
    Return[(1 - a)*Log[1 - 1/a]^2 - 2*(1 - a)*Log[1 - 1/a] + 2]];
  j1b = (1 - b)*Log[1 - 1/b] - 1;
  eta0 = -Log[1 - a/(a - b)];
  gVal = -eta0*Log[1 - 1/a] + PolyLog[2, (a - 1)/(a - b)] - PolyLog[2, a/(a - b)];
  j1b*Log[1 - 1/a] + 2 - (1 - b)*Log[1 - 1/b] + a*Log[1 - 1/a] + (a - b)*gVal
];

ctRawB0[sIn_, m0In_, m1In_, epsSym_, wp_Integer:110] := Module[
  {s, m0 = m0In, m1 = m1In, cEG, w, f21Series, beta, xm, xp, lxm, lxp, j1m, j1p, j2m, j2p,
   w1, li2w1, eta0, gCross, iCross, l0, m1Mom, m2Mom, delta, disc, r1, r2},
  If[TrueQ[m0 == 0] && !TrueQ[m1 == 0], {m0, m1} = {m1, m0}];
  s = If[TrueQ[sIn == 0], 0, N[sIn, wp]];

  If[TrueQ[sIn == 0],
    If[TrueQ[m0 == 0] && TrueQ[m1 == 0], Return[0]];
    If[TrueQ[m1 == 0],
      Return[N[Normal[Series[ctRawA0[m0, epsSym, wp, 4] / N[m0, wp], {epsSym, 0, 4}]], wp]]];
    If[TrueQ[Chop[N[m0 - m1, wp], 10^(-(wp - 18))] == 0],
      Return[N[Normal[Series[I*Pi^(2 - epsSym)*Gamma[epsSym]*(N[m0, wp])^(-epsSym), {epsSym, 0, 4}]], wp]]];
    Return[N[Normal[Series[(ctRawA0[m0, epsSym, wp, 4] - ctRawA0[m1, epsSym, wp, 4])/(N[m0 - m1, wp]), {epsSym, 0, 4}]], wp]];
  ];

  If[TrueQ[m0 == 0] && TrueQ[m1 == 0],
    Return[N[Normal[Series[
      I*Pi^(2 - epsSym)*(Gamma[epsSym]*Gamma[1 - epsSym]^2/Gamma[2 - 2*epsSym])*s^(-epsSym)*Exp[I*Pi*epsSym],
      {epsSym, 0, 4}]], wp]];
  ];

  If[TrueQ[m1 == 0],
    m0 = N[m0, wp];
    If[TrueQ[Chop[s - m0, 10^(-(wp - 18))] == 0],
      Return[N[Normal[Series[I*Pi^(2 - epsSym)*(Gamma[epsSym]/(1 - 2*epsSym))*m0^(-epsSym), {epsSym, 0, 4}]], wp]]];
    If[Abs[s] > Abs[m0],
      w = m0/s;
      f21Series = N[Normal[Series[
        (Gamma[2 - epsSym]*Gamma[epsSym - 1]/(Gamma[epsSym]*Gamma[1 - epsSym]))*(-w)*Hypergeometric2F1[1, epsSym, 2 - epsSym, w] +
        (Gamma[2 - epsSym]*Gamma[1 - epsSym]/Gamma[2 - 2*epsSym])*w^epsSym*Exp[I*Pi*epsSym]*(1 - w)^(1 - 2*epsSym),
        {epsSym, 0, 3}]], wp];
      Return[N[Normal[Series[I*Pi^(2 - epsSym)*(Gamma[epsSym]/(1 - epsSym))*m0^(-epsSym)*f21Series, {epsSym, 0, 2}]], wp]],
      Return[N[Normal[Series[
        I*Pi^(2 - epsSym)*(Gamma[epsSym]/(1 - epsSym))*m0^(-epsSym)*Hypergeometric2F1[1, epsSym, 2 - epsSym, s/m0],
        {epsSym, 0, 2}]], wp]]
    ];
  ];

  m0 = N[m0, wp]; m1 = N[m1, wp];
  cEG = N[EulerGamma + Log[Pi], wp];

  (* Equal masses above threshold on Sheet II (continued from s_Re + i0, valid for Re[s] > 0 & Im[s] <= 0) *)
  If[TrueQ[Chop[m0 - m1, 10^(-(wp - 18))] == 0] && Re[s] > 0 && Re[4*m0/s] < 1,
    beta = Sqrt[1 - 4*m0/s];
    xm = (1 - beta)/2; xp = (1 + beta)/2;
    lxm = Log[1/xm - 1] - I*Pi;
    lxp = Log[1/xp - 1] + I*Pi;
    j1m = (1 - xm)*lxm - 1; j1p = (1 - xp)*lxp - 1;
    j2m = (1 - xm)*lxm^2 - 2*(1 - xm)*lxm + 2;
    j2p = (1 - xp)*lxp^2 - 2*(1 - xp)*lxp + 2;
    w1 = xp/beta;
    li2w1 = -PolyLog[2, 1/w1] - Pi^2/6 - (1/2)*(Log[w1] + I*Pi)^2;
    eta0 = -Log[w1];
    gCross = -eta0*lxm + li2w1 - PolyLog[2, -xm/beta];
    iCross = j1p*lxm + 2 - (1 - xp)*lxp + xm*lxm + (-beta)*gCross;
    l0 = Log[m0];
    m1Mom = l0 + j1m + j1p;
    m2Mom = l0^2 + 2*l0*(j1m + j1p) + j2m + j2p + 2*iCross;
    Return[Expand[N[I*Pi^2, wp]/epsSym - N[I*Pi^2, wp]*(cEG + m1Mom) +
      (N[I*Pi^2, wp]/2)*epsSym*(N[Pi^2/6, wp] + cEG^2 + 2*cEG*m1Mom + m2Mom)]];
  ];

  (* Real unequal masses above normal threshold on Sheet II (CMS complex s with Im[s] <= 0 && Re[s] > 0) *)
  If[Im[s] <= 0 && Re[s] > 0 && Im[m0] == 0 && Im[m1] == 0 && Re[m0] > 0 && Re[m1] > 0 &&
     Re[s] > (Sqrt[Re[m0]] + Sqrt[Re[m1]])^2,
    delta = s + m0 - m1;
    disc = Sqrt[delta^2 - 4*s*m0];
    xm = (delta - disc)/(2*s); xp = (delta + disc)/(2*s);
    beta = xp - xm;
    lxm = Log[1/xm - 1] - I*Pi; lxp = Log[1/xp - 1] + I*Pi;
    j1m = (1 - xm)*lxm - 1; j1p = (1 - xp)*lxp - 1;
    j2m = (1 - xm)*lxm^2 - 2*(1 - xm)*lxm + 2;
    j2p = (1 - xp)*lxp^2 - 2*(1 - xp)*lxp + 2;
    w1 = (1 - xm)/beta;
    li2w1 = -PolyLog[2, 1/w1] - Pi^2/6 - (1/2)*(Log[w1] + I*Pi)^2;
    eta0 = -Log[xp/beta];
    gCross = -eta0*lxm + li2w1 - PolyLog[2, -xm/beta];
    iCross = j1p*lxm + 2 - (1 - xp)*lxp + xm*lxm + (-beta)*gCross;
    l0 = Log[m0];
    m1Mom = l0 + j1m + j1p;
    m2Mom = l0^2 + 2*l0*(j1m + j1p) + j2m + j2p + 2*iCross;
    Return[Expand[N[I*Pi^2, wp]/epsSym - N[I*Pi^2, wp]*(cEG + m1Mom) +
      (N[I*Pi^2, wp]/2)*epsSym*(N[Pi^2/6, wp] + cEG^2 + 2*cEG*m1Mom + m2Mom)]];
  ];

  (* General analytic branch (below threshold or CMS complex masses away from cut) *)
  delta = s + m0 - m1;
  disc = Sqrt[delta^2 - 4*s*m0];
  r1 = (delta - disc)/(2*s); r2 = (delta + disc)/(2*s);
  l0 = Log[m0];
  j1m = (1 - r1)*Log[1 - 1/r1] - 1; j1p = (1 - r2)*Log[1 - 1/r2] - 1;
  j2m = (1 - r1)*Log[1 - 1/r1]^2 - 2*(1 - r1)*Log[1 - 1/r1] + 2;
  j2p = (1 - r2)*Log[1 - 1/r2]^2 - 2*(1 - r2)*Log[1 - 1/r2] + 2;
  m1Mom = l0 + j1m + j1p;
  m2Mom = l0^2 + 2*l0*(j1m + j1p) + j2m + j2p + 2*ctBubbleCrossLog2[r1, r2];
  Expand[N[I*Pi^2, wp]/epsSym - N[I*Pi^2, wp]*(cEG + m1Mom) +
    (N[I*Pi^2, wp]/2)*epsSym*(N[Pi^2/6, wp] + cEG^2 + 2*cEG*m1Mom + m2Mom)]
];

(* Exact analytic 2-loop single-mass vacuum sunset I_vac(mSq, mSq, 0) = int d^Dq1 d^Dq2 / [(q1^2-mSq)(q2^2-mSq)(q1-q2)^2]
   By exact IBP: I_vac(mSq, mSq, 0) = ((d - 2) / (2*(d - 3)*mSq)) * A0(mSq)^2. *)
ctRawVacSunsetMM0[mSq_, epsSym_, wp_Integer:110] := Module[{a0},
  If[TrueQ[mSq == 0], Return[0]];
  a0 = ctRawA0[mSq, epsSym, wp, 4];
  Expand[N[Normal[Series[((1 - epsSym)/((1 - 2*epsSym)*N[mSq, wp])) * a0^2, {epsSym, 0, 3}]], wp]]
];

(* --- Section 3: Exact 1-Loop (arbitrary powers a1, a2 for xi_Q != 1 & 1L x 1LCT) + LiteRed Taylor Engine --- *)
(* Partial-fraction a list of {momentum, mass} propagators when multiple masses share the same momentum *)
ctPartialFractionProps[propList_List] := Module[{normMom, splitStep, res},
  (* Normalize momentum sign so leading coeff of q1/q2/k is +1 *)
  normMom[p_] := Module[{ex = Expand[p], c1, c2, ck},
    c1 = Coefficient[ex, ctQ1]; c2 = Coefficient[ex, ctQ2]; ck = Coefficient[ex, ctKExt];
    Which[
      c1 =!= 0, If[c1 < 0, -ex, ex],
      c2 =!= 0, If[c2 < 0, -ex, ex],
      ck =!= 0, If[ck < 0, -ex, ex],
      True, ex
    ]
  ];
  (* Recursively split any pair at TOP LEVEL {1} sharing the exact same momentum with unequal masses *)
  splitStep[coeff_, plist_] := Module[{moms, tally, dupMoms, i1 = None, i2 = None, m1, m2, rest1, rest2},
    moms = normMom /@ (First /@ plist);
    tally = Tally[moms];
    dupMoms = Cases[tally, {m_, n_ /; n >= 2} :> m];
    Do[
      Module[{idxs = First /@ Position[moms, dm, {1}, Heads -> False], cand2},
        If[Length[idxs] >= 2,
          cand2 = SelectFirst[Rest[idxs], (Simplify[plist[[#, 2]]^2 - plist[[First[idxs], 2]]^2] =!= 0) &, None];
          If[cand2 =!= None,
            i1 = First[idxs];
            i2 = cand2;
            Break[];
          ]
        ]
      ],
      {dm, dupMoms}
    ];
    If[i1 === None || i2 === None, Return[{{coeff, plist}}]];
    m1 = plist[[i1, 2]]; m2 = plist[[i2, 2]];
    rest1 = Delete[plist, i2];
    rest2 = Delete[plist, i1];
    Join[
      splitStep[coeff / (m1^2 - m2^2), rest1],
      splitStep[-coeff / (m1^2 - m2^2), rest2]
    ]
  ];
  res = splitStep[1, propList];
  res
];

(* Exact 1-loop 2-point IBP reduction for arbitrary integer powers (a1, a2) (including a1,a2 >= 2 from xi_Q != 1 or 1L x 1LCT) *)
ClearAll[ctJ1, ctA0Sym, ctB0Sym];
ctA0Sym[0] = 0;
ctB0Sym[s_, a_, b_] /; !OrderedQ[{a, b}] := ctB0Sym[s, b, a];

(* Exact 1-loop IBP recursion reducing J1[s, m1, m2, a1, a2] -> linear combination of {ctA0Sym[m1], ctA0Sym[m2], ctB0Sym[s, m1, m2]} *)
ctReduceJ1[s_, m1_, m2_, a1_Integer, a2_Integer] := Module[{d = Global`d, m1s = m1^2, m2s = m2^2, lam},
  (* Boundary & tadpole cases *)
  If[a1 <= 0 && a2 <= 0, Return[0]];
  If[a2 == 0,
    If[TrueQ[m1 == 0], Return[0]];
    If[a1 == 1, Return[ctA0Sym[m1]]];
    Return[Together[((d/2 - a1 + 1)/((a1 - 1)*m1s)) * ctReduceJ1[s, m1, m2, a1 - 1, 0]]]
  ];
  If[a1 == 0,
    If[TrueQ[m2 == 0], Return[0]];
    If[a2 == 1, Return[ctA0Sym[m2]]];
    Return[Together[((d/2 - a2 + 1)/((a2 - 1)*m2s)) * ctReduceJ1[s, m1, m2, 0, a2 - 1]]]
  ];
  (* Negative indices (arbitrary numerator powers n >= 1, e.g. at xi_Q != 1) handled by exact d-dim angular average:
     ((q - k)^2 - m2^2)^n = (D1 + delta - 2*q.k)^n -> Sum_{r=0}^{Floor[n/2]} C(n,2r) * (2r)! / (r! Pochhammer[d/2,r]) * s^r (D1+delta)^(n-2r) (D1+m1^2)^r *)
  If[a2 < 0,
    If[TrueQ[m1 == 0], Return[0]];
    Module[{n = -a2, delta = s + m1s - m2s, d1Sym, poly},
      poly = Expand[Sum[
        Binomial[n, 2*r] * ((2*r)! / (r! * Pochhammer[d/2, r])) * s^r *
        (d1Sym + delta)^(n - 2*r) * (d1Sym + m1s)^r,
        {r, 0, Floor[n/2]}
      ]];
      Return[Together[Total[
        (#[[2]] * ctReduceJ1[s, m1, m2, a1 - #[[1, 1]], 0] &) /@ CoefficientRules[poly, {d1Sym}]
      ]]]
    ]
  ];
  If[a1 < 0,
    Return[ctReduceJ1[s, m2, m1, a2, a1]]
  ];
  If[a1 == 1 && a2 == 1, Return[ctB0Sym[s, m1, m2]]];

  (* Standard 1-loop 2-point IBP lowering formulas for a1 >= 2 or a2 >= 2 (Tarasev/Chetyrkin-Tkachov):
     Kallen lambda = (s - m1^2 - m2^2)^2 - 4 m1^2 m2^2 = s^2 + m1^4 + m2^4 - 2 s m1^2 - 2 s m2^2 - 2 m1^2 m2^2. *)
  If[a2 > a1, Return[ctReduceJ1[s, m2, m1, a2, a1]]];
  (* Now a1 >= 2, a2 >= 1 *)
  lam = (s - m1s - m2s)^2 - 4*m1s*m2s;
  If[Simplify[lam] === 0,
    (* Degenerate kinematics (e.g. m1=m2=0 with s=0, or s=(m1+-m2)^2 handled below via s symbolic!):
       Since s is kept symbolic ctS during IBP reduction, lam is NEVER identically 0 unless m1=m2=0 & s=0! *)
    If[TrueQ[m1 == 0] && TrueQ[m2 == 0],
      (* Massless bubble B0(s; 0, 0) exact IBP:
         J(a1, a2) = ((d - a1 - a2 + 1) / ((a1 - 1)*s)) * ... use exact Gamma ratio! *)
      Return[Together[
        ((-1)^(a1 + a2 - 2)) * (s^(2 - a1 - a2)) *
        (Gamma[a1 + a2 - d/2] * Gamma[d/2 - a1] * Gamma[d/2 - a2] / Gamma[d - a1 - a2]) /
        (Gamma[2 - d/2] * Gamma[d/2 - 1]^2 / Gamma[d - 2]) / (Gamma[a1] * Gamma[a2]) *
        ctB0Sym[s, 0, 0]
      ]]
    ];
  ];
  (* General non-degenerate exact IBP lowering for a1 -> a1 - 1:
     Derived from d/dq . [(q (s + m1^2 - m2^2) - 2 k m1^2) / (D1^(a1-1) D2^a2)] = 0 & d/dq . [(q - k) / ...] = 0 *)
  Module[{nu1 = a1 - 1, nu2 = a2, cSame, cUp2, cDown2, cDown1},
    cSame = (d - 2*nu1 - nu2)*(s - m1s + m2s) + (d - nu1 - 2*nu2)*(s + m1s - m2s) -
            (s + m1s - m2s)*(d - nu1 - nu2);
    (* Clean closed-form IBP identity verified symbolically:
       2*nu1*lam * J(nu1+1, nu2) =
         [ (d - 2*nu1 - nu2)*(2*m2s - 2*s + 2*m1s) ... ] -> derive directly via exact 2x2 linear solve of the two IBP equations! *)
    Module[{eq1, eq2, j1p, j2p, sol},
      (* Exact IBP eq 1: d/dq . [ q / (D1^nu1 D2^nu2) ] = 0
         => (d - 2*nu1 - nu2) J(nu1,nu2) - 2*nu1*m1s J(nu1+1,nu2) - nu2*(s + m1s - m2s) J(nu1,nu2+1) - nu2 J(nu1-1,nu2+1) + nu2 J(nu1,nu2) = 0?
         Careful: q . (2*(q - k)) = 2 q^2 - 2 q.k = 2(D1 + m1s) - (D1 - D2 + s + m1s - m2s) = D1 + D2 - (s - m1s + m2s)!
         So d/dq . [ q / (D1^nu1 D2^nu2) ] = 0 gives:
           (d - 2*nu1 - nu2) J(nu1,nu2) - 2*nu1*m1s J(nu1+1,nu2) - nu2*J(nu1-1,nu2+1) + nu2*(s - m1s + m2s) J(nu1,nu2+1) = 0  (Wait: -nu2*(D1+D2-(s-m1s+m2s)) -> -nu2 J(nu1-1,nu2+1) - nu2 J(nu1,nu2) + nu2*(s-m1s+m2s) J(nu1,nu2+1)!)
         Check that carefully!
           d/dq . q = d.
           q . d/dq (D1^-nu1) = -nu1 * 2 q^2 * D1^(-nu1-1) = -2 nu1 (D1 + m1s) D1^(-nu1-1) = -2 nu1 D1^-nu1 - 2 nu1 m1s D1^(-nu1-1).
           q . d/dq (D2^-nu2) = -nu2 * 2 q.(q-k) * D2^(-nu2-1) = -nu2 (D1 + D2 + m1s + m2s - s) D2^(-nu2-1)
             [VERIFY: D1 + D2 + m1s + m2s - s = (q^2 - m1s) + (q^2 - 2 q.k + s - m2s) + m1s + m2s - s = 2 q^2 - 2 q.k = 2 q.(q-k)! EXACT!]
           So Eq 1: (d - 2*nu1 - nu2) J(nu1, nu2) - 2*nu1*m1s * j1p - nu2*(m1s + m2s - s) * j2p - nu2 * J(nu1-1, nu2+1) == 0.
         And Eq 2: d/dq . [ (q - k) / (D1^nu1 D2^nu2) ] = 0 (symmetric under 1 <-> 2!):
           (d - nu1 - 2*nu2) J(nu1, nu2) - 2*nu2*m2s * j2p - nu1*(m1s + m2s - s) * j1p - nu1 * J(nu1+1, nu2-1) == 0. *)
      eq1 = (d - 2*nu1 - nu2)*ctReduceJ1[s, m1, m2, nu1, nu2] - 2*nu1*m1s*j1p - nu2*(m1s + m2s - s)*j2p -
            nu2*ctReduceJ1[s, m1, m2, nu1 - 1, nu2 + 1] == 0;
      eq2 = (d - nu1 - 2*nu2)*ctReduceJ1[s, m1, m2, nu1, nu2] - 2*nu2*m2s*j2p - nu1*(m1s + m2s - s)*j1p -
            nu1*ctReduceJ1[s, m1, m2, nu1 + 1, nu2 - 1] == 0;
      sol = Quiet[Solve[{eq1, eq2}, {j1p, j2p}]];
      If[ListQ[sol] && Length[sol] == 1,
        Return[Together[j1p /. First[sol]]],
        ctFail["1-loop IBP linear solve failed for " <> ToString[{s, m1, m2, a1, a2}, InputForm]]
      ]
    ]
  ]
];

(* Exact 1-loop differential equation system {Msyms, Amat(s, d)} with deduplicated masters *)
ct1LoopDESystem[s_, m1_, m2_, bSym_] := Module[{d = Global`d, m1s = m1^2, m2s = m2^2, lam, cA1, cA2, cB},
  If[TrueQ[m1 == 0] && TrueQ[m2 == 0],
    Return[{{bSym}, {{(d - 4)/(2*s)}}}]
  ];
  If[TrueQ[m2 == 0],
    Return[{
      {ctA0Sym[m1], bSym},
      {
        {0, 0},
        {-((d - 2)/2)/(s*(s - m1s)), (((d - 2)/2)*m1s + ((d - 4)/2)*s)/(s*(s - m1s))}
      }
    }]
  ];
  If[TrueQ[m1 == 0],
    Return[{
      {ctA0Sym[m2], bSym},
      {
        {0, 0},
        {-((d - 2)/2)/(s*(s - m2s)), (((d - 2)/2)*m2s + ((d - 4)/2)*s)/(s*(s - m2s))}
      }
    }]
  ];
  If[TrueQ[m1 === m2],
    Return[{
      {ctA0Sym[m1], bSym},
      {
        {0, 0},
        {-(d - 2)/(s*(s - 4*m1s)), (2*m1s + ((d - 4)/2)*s)/(s*(s - 4*m1s))}
      }
    }]
  ];
  lam = (s - m1s - m2s)^2 - 4*m1s*m2s;
  Module[{u1 = ((d - 2)/(2*m1s)), u2 = ((d - 2)/(2*m2s)), fac = (m1s + m2s)/2 - (m1s - m2s)^2/(2*s)},
    cA1 = Together[(-fac*(s + m1s - m2s)/lam - (m1s - m2s)/(2*s))*u1 / s];
    cA2 = Together[(-fac*(s - m1s + m2s)/lam + (m1s - m2s)/(2*s))*u2 / s];
    cB  = Together[(fac*2*s*(d - 3)/lam + (d - 4)/2) / s];
    {{ctA0Sym[m1], ctA0Sym[m2], bSym}, {{0, 0, 0}, {0, 0, 0}, {cA1, cA2, cB}}}
  ]
];

(* Safe SeriesCoefficient helper: handles both SeriesData and constant expressions like 0! *)
ctSerCoeff[sd_, n_Integer] := If[Head[sd] === SeriesData, SeriesCoefficient[sd, n], If[n == 0, sd, 0]];

(* Core Frobenius/Taylor Series Expander for ANY DE system dM/ds = A(s, d) . M(s) around s = s0!
   Automatically handles regular points (s0 = mu_W^2, mu_Z^2, mu_H^2), Fuchsian singular points
   (s0 = 0, s0 = m_f^2 with pMax = 1), AND apparent higher-order poles (pMax >= 2, e.g. 2L non-planar
   heavy-quark kite at s0 = m_q^2) via exact linear elimination over Q(d)! *)
ctFrobeniusTaylorExpand[Amat_List, Msyms_List, sSym_, s0_, maxOrder_Integer:3] := Module[
  {r = Length[Msyms], x, AShift, ASer, minOrd, pMax, Amin1, Acoeff,
   depRules, M0Vec, MVecs, n, lhsMat, rhsVec, solN},
  AShift = Together[Amat /. sSym -> s0 + x];
  ASer = Map[Series[#, {x, 0, maxOrder + 3}] &, AShift, {2}];
  minOrd = Min[0, Min[Map[If[Head[#] === SeriesData, #[[4]]/#[[6]], 0] &, ASer, {2}]]];
  pMax = Max[0, -minOrd];

  If[pMax >= 2,
    (* Generalized exact Frobenius/Taylor solver for apparent pole order pMax >= 2 *)
    Module[{Ntot = maxOrder + pMax, aC, nCols, colOf, varsOrdered, eqRows = {}, row,
            rref, rules = {}, indM},
      aC = Association[Table[kk -> Map[Together[ctSerCoeff[#, kk]] &, ASer, {2}], {kk, -pMax, Ntot}]];
      nCols = (Ntot + 1) * r;
      colOf[nn_Integer, ii_Integer] := (Ntot - nn) * r + (r + 1 - ii);
      varsOrdered = Flatten[Table[Global`ctFV[nn, ii], {nn, Ntot, 0, -1}, {ii, r, 1, -1}]];
      Do[
        Do[
          row = ConstantArray[0, nCols];
          If[mm >= 0 && mm + 1 <= Ntot, row[[colOf[mm + 1, ii]]] += (mm + 1)];
          Do[
            Module[{nn = mm - kk},
              If[0 <= nn <= Ntot,
                Do[
                  If[!TrueQ[aC[kk][[ii, jj]] === 0],
                    row[[colOf[nn, jj]]] -= aC[kk][[ii, jj]]
                  ],
                  {jj, r}
                ]
              ]
            ],
            {kk, -pMax, mm}
          ];
          If[!AllTrue[row, (# === 0) &], AppendTo[eqRows, row]];
        , {ii, r}];
      , {mm, -pMax, Ntot - pMax}];
      rref = Map[Together, RowReduce[eqRows], {2}];
      Do[
        Module[{pp = FirstCase[Range[nCols], cc_ /; !TrueQ[rr[[cc]] === 0], None]},
          If[IntegerQ[pp],
            AppendTo[rules, varsOrdered[[pp]] -> Together[-Sum[rr[[cc]] * varsOrdered[[cc]], {cc, pp + 1, nCols}]]]
          ]
        ],
        {rr, rref}
      ];
      MVecs = Table[
        Table[Together[(Global`ctFV[nn, ii] /. rules) /. Table[Global`ctFV[0, jj] -> Msyms[[jj]], {jj, r}]], {ii, r}],
        {nn, 0, maxOrder}
      ];
      If[!FreeQ[MVecs, Global`ctFV],
        ctFail["Generalized Frobenius (pMax=" <> ToString[pMax] <> ") left unsolved derivatives around s0 = " <> ToString[s0, InputForm]]
      ];
      indM = DeleteDuplicates[Cases[MVecs[[1]], Alternatives @@ Msyms, Infinity]];
      <|
        "expansion_var" -> x,
        "regularity_rules" -> Thread[Msyms -> MVecs[[1]]],
        "taylor_rules" -> Thread[Msyms -> Table[Sum[MVecs[[nn + 1, ii]] * x^nn, {nn, 0, maxOrder}], {ii, r}]],
        "independent_masters" -> indM
      |>
    ],
    (* Standard pMax <= 1 branch: exact matrix-form Frobenius/Taylor recurrence *)
    Amin1 = Map[Together[ctSerCoeff[#, -1]] &, ASer, {2}];
    Acoeff = Table[Map[Together[ctSerCoeff[#, kk]] &, ASer, {2}], {kk, 0, maxOrder}];
    depRules = {};
    Module[{cMat0 = IdentityMatrix[r], cMats, rhsMat, solMat, aminZero = AllTrue[Flatten[Amin1], (# === 0) &]},
      If[!aminZero,
        Module[{matRev = Amin1[[All, Reverse[Range[r]]]], varsRev = Reverse[Msyms], rref, pp, origRow},
          rref = Map[Together, RowReduce[matRev], {2}];
          Do[
            pp = FirstCase[Range[r], cc_ /; !TrueQ[row[[cc]] === 0], None];
            If[IntegerQ[pp],
              AppendTo[depRules, varsRev[[pp]] -> Together[-Sum[row[[cc]] * varsRev[[cc]], {cc, pp + 1, r}]]];
              origRow = r + 1 - pp;
              cMat0[[origRow]] = ConstantArray[0, r];
              Do[cMat0[[origRow, r + 1 - cc]] = Together[-row[[cc]]], {cc, pp + 1, r}];
            ],
            {row, rref}
          ];
        ]
      ];
      cMats = {cMat0};
      Do[
        rhsMat = Map[Together, Sum[Acoeff[[kk + 1]] . cMats[[n - kk]], {kk, 0, n - 1}], {2}];
        If[aminZero,
          solMat = Map[Together[# / n] &, rhsMat, {2}],
          lhsMat = Map[Together, n * IdentityMatrix[r] - Amin1, {2}];
          solMat = Quiet[LinearSolve[lhsMat, rhsMat]];
          If[!MatrixQ[solMat] || !FreeQ[solMat, LinearSolve],
            ctFail["Singular Frobenius matrix (n*I - A_{-1}) at n=" <> ToString[n] <> ", s0=" <> ToString[s0, InputForm]]
          ];
          solMat = Map[Together, solMat, {2}];
        ];
        AppendTo[cMats, solMat];
      , {n, 1, maxOrder}];
      MVecs = Table[Table[Sum[cMats[[nn + 1, ii, jj]] * Msyms[[jj]], {jj, r}], {ii, r}], {nn, 0, maxOrder}];
      M0Vec = MVecs[[1]];
    ];
    <|
      "expansion_var" -> x,
      "regularity_rules" -> depRules,
      "taylor_rules" -> Thread[Msyms -> Table[Sum[MVecs[[nn + 1, ii]] * x^nn, {nn, 0, maxOrder}], {ii, r}]],
      "independent_masters" -> DeleteDuplicates[Cases[M0Vec, Alternatives @@ Msyms, {0, Infinity}]]
    |>
  ]
];

(* High-precision Laurent-in-eps Frobenius/Taylor solver for large (r > 10) apparent-pole (pMax >= 2)
   complex-mass kite systems (e.g. heavy-quark b/t W/Z/H kites at s0 = m_q^2). Eliminates over
   Q_wpF((eps)) in ~3s instead of ~30m while retaining >200 verified significant digits and matching
   exact Q[i](d) RowReduce identically! *)
ctFrobeniusTaylorExpandSeries[Amat_List, Msyms_List, sSym_, s0_, maxOrder_Integer:3, wpF_Integer:300, epsOrd_Integer:16] := Module[
  {r = Length[Msyms], x, AShift, ASer, minOrd, pMax, Ntot, aCNum, nCols, colOf, varsOrdered,
   eqRows = {}, isZeroSer, serLeadOrd, mat, nR, pRow = 1, rules = {}, MVecs, indM,
   eps = Global`eps, tol = 10^(-wpF + 50)},
  AShift = Together[Amat /. sSym -> s0 + x];
  ASer = Map[Series[#, {x, 0, maxOrder + 3}] &, AShift, {2}];
  minOrd = Min[0, Min[Map[If[Head[#] === SeriesData, #[[4]]/#[[6]], 0] &, ASer, {2}]]];
  pMax = Max[0, -minOrd];
  Ntot = maxOrder + pMax;
  aCNum = Association[Table[
    kk -> Map[
      If[TrueQ[# === 0], 0,
        Series[N[# /. Global`d -> 4 - 2*eps, wpF], {eps, 0, epsOrd}]
      ] &,
      Map[ctSerCoeff[#, kk] &, ASer, {2}],
      {2}
    ],
    {kk, -pMax, Ntot}
  ]];
  nCols = (Ntot + 1) * r;
  colOf[nn_Integer, ii_Integer] := (Ntot - nn) * r + (r + 1 - ii);
  varsOrdered = Flatten[Table[Global`ctFV[nn, ii], {nn, Ntot, 0, -1}, {ii, r, 1, -1}]];
  Do[
    Do[
      Module[{row = ConstantArray[0, nCols]},
        If[mm >= 0 && mm + 1 <= Ntot, row[[colOf[mm + 1, ii]]] += (mm + 1)];
        Do[
          Module[{nn = mm - kk},
            If[0 <= nn <= Ntot,
              Do[
                If[!TrueQ[aCNum[kk][[ii, jj]] === 0],
                  row[[colOf[nn, jj]]] -= aCNum[kk][[ii, jj]]
                ],
                {jj, r}
              ]
            ]
          ],
          {kk, -pMax, mm}
        ];
        If[!AllTrue[row, (# === 0) &], AppendTo[eqRows, row]];
      ],
      {ii, r}
    ],
    {mm, -pMax, Ntot - pMax}
  ];
  isZeroSer[z_] := TrueQ[z === 0] ||
    (Head[z] === SeriesData && AllTrue[z[[3]], Abs[#] < tol &]) ||
    (NumberQ[z] && Abs[z] < tol);
  serLeadOrd[z_] := Which[
    isZeroSer[z], Infinity,
    Head[z] === SeriesData,
      Module[{idx = FirstCase[Range[Length[z[[3]]]], i_ /; Abs[z[[3, i]]] >= tol, None]},
        If[idx === None, Infinity, (z[[4]] + idx - 1)/z[[6]]]
      ],
    True, 0
  ];
  mat = eqRows; nR = Length[mat];
  Do[
    If[pRow > nR, Break[]];
    Module[{bestR = None, bestOrd = Infinity, bestMag = 0, ord, mag},
      Do[
        ord = serLeadOrd[mat[[rr, cc]]];
        If[ord < Infinity,
          mag = If[Head[mat[[rr, cc]]] === SeriesData, Abs[SeriesCoefficient[mat[[rr, cc]], ord]], Abs[mat[[rr, cc]]]];
          If[ord < bestOrd || (ord == bestOrd && mag > bestMag),
            bestOrd = ord; bestMag = mag; bestR = rr;
          ]
        ],
        {rr, pRow, nR}
      ];
      If[bestR === None, Continue[]];
      If[bestR != pRow, {mat[[pRow]], mat[[bestR]]} = {mat[[bestR]], mat[[pRow]]}];
      Module[{invP = 1 / mat[[pRow, cc]]},
        mat[[pRow]] = Table[If[jj < cc || isZeroSer[mat[[pRow, jj]]], 0, mat[[pRow, jj]] * invP], {jj, nCols}];
        mat[[pRow, cc]] = 1;
        Do[
          If[rr != pRow && !isZeroSer[mat[[rr, cc]]],
            Module[{fac = mat[[rr, cc]]},
              mat[[rr]] = Table[
                If[jj == cc, 0,
                  If[isZeroSer[mat[[pRow, jj]]], mat[[rr, jj]], mat[[rr, jj]] - fac * mat[[pRow, jj]]]
                ],
                {jj, nCols}
              ];
            ]
          ],
          {rr, 1, nR}
        ];
      ];
      pRow += 1;
    ],
    {cc, 1, nCols}
  ];
  Do[
    Module[{pp = FirstCase[Range[nCols], cc_ /; !isZeroSer[rr[[cc]]], None]},
      If[IntegerQ[pp],
        AppendTo[rules, varsOrdered[[pp]] -> -Sum[
          If[isZeroSer[rr[[cc]]], 0, Normal[rr[[cc]]] * varsOrdered[[cc]]],
          {cc, pp + 1, nCols}
        ]]
      ]
    ],
    {rr, mat}
  ];
  MVecs = Table[
    Table[(Global`ctFV[nn, ii] /. rules) /. Table[Global`ctFV[0, jj] -> Msyms[[jj]], {jj, r}], {ii, r}],
    {nn, 0, maxOrder}
  ];
  If[!FreeQ[MVecs, Global`ctFV],
    ctFail["SeriesData Frobenius (pMax=" <> ToString[pMax] <> ") left unsolved derivatives around s0 = " <> ToString[s0, InputForm]]
  ];
  indM = DeleteDuplicates[Cases[MVecs[[1]], Alternatives @@ Msyms, {0, Infinity}]];
  <|
    "expansion_var" -> x,
    "taylor_rules" -> Thread[Msyms -> Table[Sum[MVecs[[nn + 1, ii]] * x^nn, {nn, 0, maxOrder}], {ii, r}]],
    "independent_masters" -> indM
  |>
];

(* Collect a 1-loop expression linearly over {ctA0Sym, ctB0Sym} so unrelated symbolic masses
   never combine into a single giant LCD inside Together[]! *)
ctCollect1LMasters[expr_] := If[TrueQ[expr === 0], 0,
  Collect[expr, {_ctA0Sym, _ctB0Sym}, Together]
];

(* Expand any reduced 1-loop self-energy expression around ctS = s0 using the Frobenius/Taylor engine,
   expanding master-by-master (zero expression swell across 10 symbolic masses!) and symbolically
   ASSERTING zero spurious 1/(ctS - s0)^p poles! *)
ctExpand1LoopOnShell[expr_, s0_, needDerivQ_:True, maxOrder_Integer:3] := Module[
  {collected, bTerms, allRules = <||>, xSym = Unique["ctDx"], acc = <||>,
   inMasters, remExpr, addToAcc, negAll = {}, spuriousZero = True, val0 = 0, val1 = 0},
  If[TrueQ[expr === 0], Return[<|"val" -> 0, "deriv" -> 0, "spurious_poles_zero" -> True|>]];
  collected = ctCollect1LMasters[expr];
  bTerms = DeleteDuplicates[Cases[collected, ctB0Sym[ctS, _, _], {0, Infinity}]];
  Do[
    Module[{m1 = b[[2]], m2 = b[[3]], sys, Msyms, deMat, expRes, xLoc},
      sys = ct1LoopDESystem[ctS, m1, m2, b];
      Msyms = sys[[1]]; deMat = sys[[2]];
      expRes = ctFrobeniusTaylorExpand[deMat, Msyms, ctS, s0, maxOrder];
      xLoc = expRes["expansion_var"];
      allRules[b] = Collect[
        ((b /. expRes["taylor_rules"]) /. {xLoc -> xSym, ctB0Sym[ctS, a_, c_] :> ctB0Sym[s0, a, c]}),
        {_ctA0Sym, _ctB0Sym},
        Together
      ];
    ],
    {b, bTerms}
  ];

  addToAcc[mKey_, coeffExpr_] := If[!TrueQ[coeffExpr === 0],
    acc[mKey] = Lookup[acc, mKey, 0] + coeffExpr
  ];

  (* Decompose collected linearly over all 1-loop masters appearing in expr *)
  inMasters = DeleteDuplicates[Cases[collected, _ctA0Sym | _ctB0Sym, {0, Infinity}]];
  remExpr = collected /. Thread[inMasters -> 0];
  If[!TrueQ[remExpr === 0],
    addToAcc[1, (remExpr /. ctS -> s0 + xSym) /. ctEWSymRules]
  ];
  Do[
    Module[{cM = Coefficient[collected, m], cShift, polyM, outMs, remM},
      If[TrueQ[cM === 0], Continue[]];
      cShift = (cM /. ctS -> s0 + xSym) /. ctEWSymRules;
      If[KeyExistsQ[allRules, m],
        polyM = allRules[m];
        outMs = DeleteDuplicates[Cases[polyM, _ctA0Sym | _ctB0Sym, {0, Infinity}]];
        remM = polyM /. Thread[outMs -> 0];
        If[!TrueQ[remM === 0], addToAcc[1, cShift * remM]];
        Do[addToAcc[om, cShift * Coefficient[polyM, om]], {om, outMs}],
        addToAcc[m, cShift]
      ]
    ],
    {m, inMasters}
  ];

  (* Series-expand and verify zero spurious poles independently for each linearly-independent on-shell master! *)
  KeyValueMap[
    Function[{mKey, sumC},
      Module[{ser, negC, c0, c1},
        ser = Series[sumC, {xSym, 0, If[TrueQ[needDerivQ], 1, 0]}];
        negC = Table[Together[ctSerCoeff[ser, p] /. ctEWSymRules], {p, -4, -1}];
        If[!AllTrue[negC, (# === 0) &],
          spuriousZero = False;
          AppendTo[negAll, mKey -> negC];
        ];
        c0 = Together[ctSerCoeff[ser, 0] /. ctEWSymRules];
        If[!TrueQ[c0 === 0], val0 += c0 * mKey];
        If[TrueQ[needDerivQ],
          c1 = Together[ctSerCoeff[ser, 1] /. ctEWSymRules];
          If[!TrueQ[c1 === 0], val1 += c1 * mKey];
        ];
      ]
    ],
    acc
  ];
  val0 = val0 /. ctB0Sym[ctS, a_, c_] :> ctB0Sym[s0, a, c];
  val1 = val1 /. ctB0Sym[ctS, a_, c_] :> ctB0Sym[s0, a, c];
  If[!FreeQ[{val0, val1}, ctS],
    ctFail["Residual symbolic ctS after 1-loop on-shell expansion at s0 = " <> ToString[s0, InputForm]]
  ];
  <|
    "val" -> val0,
    "deriv" -> val1,
    "spurious_poles_zero" -> spuriousZero,
    "neg_coeffs" -> negAll
  |>
];

(* --- Section 4: Hybrid LiteRed2 + Kira 2-Loop 2-Point IBP & Differential Equation Engine --- *)
ct2LoopBasisCache = <||>;
ct2LoopPatternCache = <||>;
ctKiraDECache = <||>;

(* Find unimodular GL(2,Z) shift mapping arbitrary 2-loop 2-point propagators onto canonical
   {q1, q2, q1 - k, q2 - k, q1 - q2} *)
ctCanon5Vecs = {{1, 0, 0}, {0, 1, 0}, {1, 0, -1}, {0, 1, -1}, {1, -1, 0}};
ctCanon5Set = Join[ctCanon5Vecs, -ctCanon5Vecs];

ctGL2Shifts = Flatten[
  Table[
    If[Abs[a*d - b*c] == 1, {{a, b, e}, {c, d, f}}, Nothing],
    {a, {-1, 0, 1}}, {b, {-1, 0, 1}}, {c, {-1, 0, 1}}, {d, {-1, 0, 1}},
    {e, {-1, 0, 1}}, {f, {-1, 0, 1}}
  ], 5];

ctGL2ShiftsVac = Flatten[
  Table[
    If[Abs[a*d - b*c] == 1, {{a, b, 0}, {c, d, 0}}, Nothing],
    {a, {-1, 0, 1}}, {b, {-1, 0, 1}}, {c, {-1, 0, 1}}, {d, {-1, 0, 1}}
  ], 3];

ctFind2LoopShift[momList_List, vacOnlyQ_:False] := Module[{vecs, shifts, found},
  vecs = DeleteDuplicates[
    ({Coefficient[Expand[#], ctQ1], Coefficient[Expand[#], ctQ2], Coefficient[Expand[#], ctKExt]} &) /@ momList
  ];
  shifts = If[TrueQ[vacOnlyQ], ctGL2ShiftsVac, ctGL2Shifts];
  found = SelectFirst[shifts,
    Function[sh,
      Module[{m1 = sh[[1]], m2 = sh[[2]], mapped},
        mapped = ({#[[1]]*m1[[1]] + #[[2]]*m2[[1]], #[[1]]*m1[[2]] + #[[2]]*m2[[2]],
                   #[[1]]*m1[[3]] + #[[2]]*m2[[3]] + #[[3]]} &) /@ vecs;
        AllTrue[mapped, MemberQ[ctCanon5Set, #] &]
      ]
    ],
    None
  ];
  If[found === None,
    ctFail["Could not canonicalize 2-loop 2-point routing: " <> ToString[momList, InputForm]]
  ];
  {
    ctQ1 -> found[[1, 1]]*ctQ1 + found[[1, 2]]*ctQ2 + found[[1, 3]]*ctKExt,
    ctQ2 -> found[[2, 1]]*ctQ1 + found[[2, 2]]*ctQ2 + found[[2, 3]]*ctKExt
  }
];

(* Exact LiteRed2 / LiteRed context resolvers *)
ctLR[name_String] := Symbol[ctLiteRedCtx <> name];
ctLRSetDimFn[] := If[NameQ["Vectors`SetDim"], Vectors`SetDim, ctLR["SetDim"]];
ctLRDeclareFn[] := If[NameQ["Types`Declare"], Types`Declare, ctLR["Declare"]];
ctLRVectorSym[] := If[NameQ["Vectors`Vector"], Vectors`Vector, ctLR["Vector"]];
ctLRNumberSym[] := If[NameQ["System`Number"], System`Number, ctLR["Number"]];
ctLRspFn[] := If[NameQ["Vectors`sp"], Vectors`sp, ctLR["sp"]];

(* Canonicalize a physical mass tuple {m1..m5} into pattern symbols {0, lrM1, lrM2, ...}
   so LiteRed2 / Kira symbolic bases are solved ONCE per topology pattern and reused across flavours! *)
ctCanonMassPattern[massTuple_List] := Module[{physUnique, patSyms, physToPat, patToPhys, patTuple, patKey},
  physUnique = DeleteDuplicates[Select[massTuple, !TrueQ[# == 0] &]];
  patSyms = Table[Symbol["Global`lrM" <> ToString[i]], {i, Length[physUnique]}];
  physToPat = Thread[physUnique -> patSyms];
  patToPhys = Thread[patSyms -> physUnique];
  patTuple = massTuple /. physToPat;
  patKey = StringRiffle[ToString[#, InputForm] & /@ patTuple, "_"];
  <|
    "pat_key" -> patKey,
    "pat_tuple" -> patTuple,
    "pat_syms" -> patSyms,
    "phys_unique" -> physUnique,
    "pat_to_phys" -> patToPhys
  |>
];

(* Build or retrieve canonical 2-loop 2-point pattern basis (pure LiteRed2 for <=1 mass or 2-mass boson doublet
   with massless gluon at slot 5; LiteRed2 Dinv + Kira 3 symbolic engine for multi-mass quark kite topologies) *)
ctEnsureLiteRed2LoopPattern[patInfo_Association] := Module[
  {patKey = patInfo["pat_key"], patTuple = patInfo["pat_tuple"], patSyms = patInfo["pat_syms"],
   patFam, lrWork, lrDim = Symbol["Global`lrDim"], lrQ1 = Symbol["Global`lrQ1"],
   lrQ2 = Symbol["Global`lrQ2"], lrK = Symbol["Global`lrK"], lrS = Symbol["Global`lrS"],
   spFn, declFn, setDimFn, vecSym, numSym, hasNewDs, newBasisFn, genIBPFn, analFn, findSymFn,
   solveFn, uniqFn, ibpRedFn, dinvFn, jHead, props, usePureLR, solvedOK = False, mis, dMis, deMat},
  If[KeyExistsQ[ct2LoopPatternCache, patKey], Return[ct2LoopPatternCache[patKey]]];
  If[!ctLiteRedLoaded, ctFail["LiteRed is required for 2-loop 2-point basis (" <> patKey <> ")"]];

  setDimFn = ctLRSetDimFn[];
  declFn = ctLRDeclareFn[];
  vecSym = ctLRVectorSym[];
  numSym = ctLRNumberSym[];
  spFn = ctLRspFn[];
  hasNewDs = NameQ[ctLiteRedCtx <> "NewDsBasis"];
  newBasisFn = If[hasNewDs, ctLR["NewDsBasis"], ctLR["NewBasis"]];
  genIBPFn = ctLR["GenerateIBP"];
  analFn = ctLR["AnalyzeSectors"];
  findSymFn = ctLR["FindSymmetries"];
  solveFn = ctLR["SolvejSector"];
  uniqFn = ctLR["UniqueSectors"];
  ibpRedFn = ctLR["IBPReduce"];
  dinvFn = ctLR["Dinv"];
  jHead = ctLR["j"];

  Module[{patHash = StringTake[Hash[patKey, "SHA256", "HexString"], 10], basisFile, deCacheFile, cachedDE},
    patFam = Symbol["Global`lrPat" <> patHash];
    lrWork = FileNameJoin[{ctOutDir, "litered_bases", "pat_" <> patHash}];
    basisFile = FileNameJoin[{lrWork, SymbolName[patFam]}];
    deCacheFile = FileNameJoin[{lrWork, "de_cache.m"}];

    setDimFn[Evaluate[lrDim]];
    declFn[Evaluate[{lrQ1, lrQ2, lrK}], Evaluate[vecSym]];
    declFn[Evaluate[Join[{lrS}, patSyms]], Evaluate[numSym]];
    spFn[lrK, lrK] = lrS;

    (* Fast pure-LiteRed2 patterns: <=1 mass (famSingle 6s, famQGam 23s) or 2-mass boson doublet with massless slot 5 (famDouble 9.5s).
       Multi-mass quark kite topologies (famQZH, famQW) use LiteRed2 Dinv + Kira 3 symbolic engine (4-5s)! *)
    usePureLR = (Length[patSyms] <= 1) || (Length[patSyms] == 2 && TrueQ[patTuple[[5]] == 0]);

    If[usePureLR && FileExistsQ[basisFile] && FileExistsQ[deCacheFile],
      Get[basisFile];
      cachedDE = Quiet[Check[Get[deCacheFile], $Failed]];
      If[AssociationQ[cachedDE] && KeyExistsQ[cachedDE, "mis"] && KeyExistsQ[cachedDE, "de_matrix"],
        mis = cachedDE["mis"];
        deMat = cachedDE["de_matrix"];
        If[ListQ[mis] && Length[mis] > 0 && MatrixQ[deMat] && Dimensions[deMat] === {Length[mis], Length[mis]},
          solvedOK = True;
          Print["[STEP4] Reloaded cached LiteRed2 basis ", SymbolName[patFam], " (", patKey, ", MIs=", Length[mis], ")"];
        ]
      ]
    ];

    If[!solvedOK,
      If[DirectoryQ[lrWork], DeleteDirectory[lrWork, DeleteContents -> True]];
      CreateDirectory[lrWork, CreateIntermediateDirectories -> True];
      props = {
        spFn[lrQ1, lrQ1] - patTuple[[1]]^2,
        spFn[lrQ2, lrQ2] - patTuple[[2]]^2,
        spFn[lrQ1 - lrK, lrQ1 - lrK] - patTuple[[3]]^2,
        spFn[lrQ2 - lrK, lrQ2 - lrK] - patTuple[[4]]^2,
        spFn[lrQ1 - lrQ2, lrQ1 - lrQ2] - patTuple[[5]]^2
      };
      If[hasNewDs,
        newBasisFn[patFam, props, {lrQ1, lrQ2}, Directory -> lrWork],
        newBasisFn[patFam, props, {lrQ1, lrQ2}, Directory -> lrWork, ctLR["GenerateIBP"] -> True]
      ];
      If[usePureLR,
        If[hasNewDs, genIBPFn[patFam]];
        analFn[patFam];
        findSymFn[patFam];
        Module[{secs = uniqFn[patFam], hasTimeOpt = MemberQ[First /@ Options[solveFn], ctLR["TimeConstrained"]]},
          Do[
            If[hasTimeOpt,
              solveFn[sec, ctLR["TimeConstrained"] -> True, ctLR["TimeConstraint"] -> {35}],
              solveFn[sec]
            ],
            {sec, secs}
          ];
          mis = ctLR["MIs"][patFam];
          If[ListQ[mis] && Length[mis] > 0,
            dMis = ibpRedFn[dinvFn[Evaluate[mis], Evaluate[lrS]]];
            If[FreeQ[dMis, D] && Complement[DeleteDuplicates[Cases[dMis, jHead[patFam, __], Infinity]], mis] === {},
              deMat = Table[Together[Coefficient[dMis[[ii]], mis[[jj]]]] /. lrDim -> Global`d /. lrS -> ctS,
                            {ii, Length[mis]}, {jj, Length[mis]}];
              solvedOK = True;
              Put[<|"pat_key" -> patKey, "mis" -> mis, "de_matrix" -> deMat|>, deCacheFile];
            ]
          ];
        ]
      ];
    ];
  ];

  If[solvedOK,
    ct2LoopPatternCache[patKey] = <|
      "mode" -> "litered",
      "pat_key" -> patKey,
      "pat_fam" -> patFam,
      "pat_tuple" -> patTuple,
      "pat_syms" -> patSyms,
      "mis_pat" -> mis,
      "de_matrix_pat" -> deMat,
      "ibp_reduce" -> ibpRedFn,
      "dinv" -> dinvFn,
      "j_head" -> jHead,
      "lr_dim" -> lrDim,
      "lr_s" -> lrS
    |>,
    ct2LoopPatternCache[patKey] = <|
      "mode" -> "kira",
      "pat_key" -> patKey,
      "pat_fam" -> patFam,
      "pat_tuple" -> patTuple,
      "pat_syms" -> patSyms,
      "dinv" -> dinvFn,
      "j_head" -> jHead,
      "lr_dim" -> lrDim,
      "lr_s" -> lrS
    |>
  ];
  ct2LoopPatternCache[patKey]
];

ctEnsureLiteRed2LoopBasis[massTuple_List] := Module[
  {physKey, patInfo, patBasis, physFam, patToPhys, patFam, misPhys, deMatPhys},
  physKey = StringRiffle[ToString[#, InputForm] & /@ massTuple, "_"];
  If[KeyExistsQ[ct2LoopBasisCache, physKey], Return[ct2LoopBasisCache[physKey]]];
  patInfo = ctCanonMassPattern[massTuple];
  patBasis = ctEnsureLiteRed2LoopPattern[patInfo];
  physFam = Symbol["Global`lrFam" <> StringTake[Hash[physKey, "SHA256", "HexString"], 10]];
  patFam = patBasis["pat_fam"];
  patToPhys = patInfo["pat_to_phys"];

  If[patBasis["mode"] === "litered",
    misPhys = patBasis["mis_pat"] /. patFam -> physFam;
    deMatPhys = patBasis["de_matrix_pat"] /. patToPhys;
    ct2LoopBasisCache[physKey] = <|
      "mode" -> "litered",
      "key" -> physKey,
      "pat_key" -> patInfo["pat_key"],
      "fam" -> physFam,
      "pat_fam" -> patFam,
      "pat_to_phys" -> patToPhys,
      "pat_tuple" -> patInfo["pat_tuple"],
      "pat_syms" -> patInfo["pat_syms"],
      "phys_unique" -> patInfo["phys_unique"],
      "masses" -> massTuple,
      "mis" -> misPhys,
      "de_matrix" -> deMatPhys,
      "ibp_reduce" -> patBasis["ibp_reduce"],
      "dinv" -> patBasis["dinv"],
      "j_head" -> patBasis["j_head"],
      "lr_dim" -> patBasis["lr_dim"],
      "lr_s" -> patBasis["lr_s"]
    |>,
    ct2LoopBasisCache[physKey] = <|
      "mode" -> "kira",
      "key" -> physKey,
      "pat_key" -> patInfo["pat_key"],
      "fam" -> physFam,
      "pat_fam" -> patFam,
      "pat_to_phys" -> patToPhys,
      "pat_tuple" -> patInfo["pat_tuple"],
      "pat_syms" -> patInfo["pat_syms"],
      "phys_unique" -> patInfo["phys_unique"],
      "masses" -> massTuple,
      "dinv" -> patBasis["dinv"],
      "j_head" -> patBasis["j_head"],
      "lr_dim" -> patBasis["lr_dim"],
      "lr_s" -> patBasis["lr_s"]
    |>
  ];
  ct2LoopBasisCache[physKey]
];

(* Exact symbolic Kira 3 reducer + LiteRed2 Dinv DE matrix builder for multi-mass topologies (e.g. famQZH, famQW).
   Uses symbol_to_replace_by_one: m1 and restores exact mass-squared dimension m1^(Total[b]-Total[a]). *)
ctRunKiraJob[workDir_String, famName_String, patTuple_List, patSyms_List, targetIdxList_List, prefIdxList_List:{}] := Module[
  {cfgDir = FileNameJoin[{workDir, "config"}], invNames, massSlotName, propLines, kinYaml, famYaml,
   toKiraStr, maxR, maxS, jobsYaml, cmd, rc, mastersPath, resPath, rawTxt, mastersRaw, mastersIdx, rawRules},
  mastersPath = FileNameJoin[{workDir, "results", famName, "masters"}];
  resPath = FileNameJoin[{workDir, "results", famName, "kira_targets.m"}];
  If[!(FileExistsQ[resPath] && FileExistsQ[mastersPath]),
    If[DirectoryQ[workDir], DeleteDirectory[workDir, DeleteContents -> True]];
    CreateDirectory[cfgDir, CreateIntermediateDirectories -> True];
    invNames = Join[{"s"}, Table["r" <> ToString[i], {i, 2, Length[patSyms]}], {"m1"}];
    massSlotName[m_] := Which[
      TrueQ[m == 0], "0",
      m === patSyms[[1]], "m1",
      True, "r" <> ToString[First[FirstPosition[patSyms, m, None, {1}, Heads -> False]]]
    ];
    kinYaml = "kinematics:\n" <>
      "  incoming_momenta: [k]\n" <>
      "  outgoing_momenta: []\n" <>
      "  momentum_conservation: []\n" <>
      "  kinematic_invariants:\n" <>
      StringRiffle[("    - [" <> # <> ", 2]") & /@ invNames, "\n"] <> "\n" <>
      "  scalarproduct_rules:\n" <>
      "    - [[k, k], s]\n" <>
      "  symbol_to_replace_by_one: m1\n";
    propLines = {
      "      - [ \"q1\", " <> massSlotName[patTuple[[1]]] <> " ]",
      "      - [ \"q2\", " <> massSlotName[patTuple[[2]]] <> " ]",
      "      - [ \"q1 - k\", " <> massSlotName[patTuple[[3]]] <> " ]",
      "      - [ \"q2 - k\", " <> massSlotName[patTuple[[4]]] <> " ]",
      "      - [ \"q1 - q2\", " <> massSlotName[patTuple[[5]]] <> " ]"
    };
    famYaml = "integralfamilies:\n" <>
      "  - name: \"" <> famName <> "\"\n" <>
      "    loop_momenta: [q1, q2]\n" <>
      "    top_level_sectors: [31]\n" <>
      "    propagators:\n" <> StringRiffle[propLines, "\n"] <> "\n";
    Export[FileNameJoin[{cfgDir, "kinematics.yaml"}], kinYaml, "Text"];
    Export[FileNameJoin[{cfgDir, "integralfamilies.yaml"}], famYaml, "Text"];

    toKiraStr[idx_List] := famName <> "[" <> StringRiffle[ToString /@ idx, ","] <> "]";
    Export[FileNameJoin[{workDir, "targets"}], StringRiffle[toKiraStr /@ targetIdxList, "\n"], "Text"];
    If[Length[prefIdxList] > 0,
      Export[FileNameJoin[{workDir, "preferred"}], StringRiffle[toKiraStr /@ prefIdxList, "\n"], "Text"]
    ];
    maxR = Max[Join[{6}, (Total[Select[#, # > 0 &]] &) /@ targetIdxList]];
    maxS = Max[Join[{2}, (-Total[Select[#, # < 0 &]] &) /@ targetIdxList]];
    jobsYaml = "jobs:\n" <>
      "  - reduce_sectors:\n" <>
      "      reduce:\n" <>
      "        - {topologies: [" <> famName <> "], sectors: [31], r: " <> ToString[maxR] <> ", s: " <> ToString[maxS] <> "}\n" <>
      "      select_integrals:\n" <>
      "        select_mandatory_list:\n" <>
      "          - [" <> famName <> ", targets]\n" <>
      If[Length[prefIdxList] > 0, "      preferred_masters: preferred\n", ""] <>
      "      run_initiate: true\n" <>
      "      run_triangular: true\n" <>
      "      run_firefly: back\n" <>
      "  - kira2math:\n" <>
      "      target:\n" <>
      "        - [" <> famName <> ", targets]\n";
    Export[FileNameJoin[{workDir, "jobs.yaml"}], jobsYaml, "Text"];

    cmd = "cd '" <> workDir <> "' && FERMATPATH='" <> ctFermatBin <> "' '" <> ctKiraBin <> "' -p1 jobs.yaml > kira.log 2>&1";
    rc = Run[cmd];
    If[rc =!= 0,
      ctFail["Kira 3 symbolic reduction failed (rc=" <> ToString[rc] <> ") in " <> workDir <> ": " <>
        StringTake[Quiet[Check[ReadString[FileNameJoin[{workDir, "kira.log"}]], ""]], UpTo[1200]]]
    ];
  ];

  rawTxt = If[FileExistsQ[mastersPath], Quiet[ReadString[mastersPath]], ""];
  mastersRaw = If[StringQ[rawTxt] && StringLength[rawTxt] > 0,
    Select[StringTrim /@ StringSplit[rawTxt, "\n"],
      StringLength[#] > 0 && !StringStartsQ[#, "#"] &],
    {}
  ];
  mastersIdx = Module[{s, inside},
    Table[
      s = StringTrim[First[StringSplit[line, "#"]]];
      inside = StringReplace[s, (famName <> "[") -> "{"];
      inside = StringReplace[inside, "]" -> "}"];
      ToExpression[inside, InputForm],
      {line, mastersRaw}
    ]
  ];
  rawRules = Block[{$Context = "Global`", $ContextPath = {"System`", "Global`"}},
    If[FileExistsQ[resPath], Get[resPath], {}]
  ];
  <|"masters_idx" -> mastersIdx, "raw_rules" -> rawRules|>
];

ctReduceAndBuildDEKira[basis_Association, rawJExpr_] := Module[
  {jHead = basis["j_head"], physFam = basis["fam"], patFam = basis["pat_fam"],
   patKey = basis["pat_key"], patTuple = basis["pat_tuple"], patSyms = basis["pat_syms"],
   patToPhys = basis["pat_to_phys"], physUnique = basis["phys_unique"],
   dinvFn = basis["dinv"], lrS = basis["lr_s"], lrDim = basis["lr_dim"],
   diagInts, diagIdxList, famName = "kfam", kSym = Symbol["Global`kfam"],
   prefCached, jobHash, work1, res1, misIdx, m1PatSq,
   invToPatRules, restorePatRules, redRulesPat, redRulesPhys, redExpr,
   misPat, misPhys, deKey, deMatPat, deMatPhys},
  m1PatSq = If[Length[patSyms] >= 1, patSyms[[1]]^2, 1];
  diagInts = DeleteDuplicates[Cases[rawJExpr, jHead[physFam, __], {0, Infinity}]];
  If[Length[diagInts] == 0,
    Return[<|"reduced" -> rawJExpr, "mis" -> {}, "de_matrix" -> {}|>]
  ];
  diagIdxList = (Rest[List @@ #] &) /@ diagInts;
  prefCached = If[KeyExistsQ[ctKiraDECache, patKey], ctKiraDECache[patKey]["masters_idx"], {}];

  jobHash = StringTake[Hash[{patKey, Sort[diagIdxList], prefCached}, "SHA256", "HexString"], 14];
  work1 = FileNameJoin[{ctOutDir, "kira_2l", "red_" <> jobHash}];
  res1 = ctRunKiraJob[work1, famName, patTuple, patSyms, diagIdxList, prefCached];
  misIdx = res1["masters_idx"];

  invToPatRules = Join[
    {Symbol["Global`s"] -> ctS / m1PatSq, Symbol["Global`d"] -> Global`d},
    Table[Symbol["Global`r" <> ToString[i]] -> patSyms[[i]]^2 / m1PatSq, {i, 2, Length[patSyms]}]
  ];
  restorePatRules[rawR_List, targetFam_] := Table[
    Module[{lhs = rule[[1]], rhs = rule[[2]], aIdx, sumA},
      aIdx = List @@ lhs;
      sumA = Total[aIdx];
      jHead[targetFam, Sequence @@ aIdx] ->
        ((rhs /. kSym[b__] :> (m1PatSq^(Total[{b}] - sumA) * jHead[targetFam, b])) /. invToPatRules)
    ],
    {rule, rawR}
  ];

  redRulesPhys = restorePatRules[res1["raw_rules"], physFam] /. patToPhys;
  redExpr = rawJExpr /. redRulesPhys;
  misPhys = (jHead[physFam, Sequence @@ #] &) /@ misIdx;

  (* Build or reuse exact symbolic DE matrix d/ds(mis) = deMat . mis via LiteRed2 Dinv + Kira 3!
     Closes the master basis automatically if d/ds introduces any subsector master absent from res1. *)
  deKey = patKey <> "::" <> ToString[misIdx, InputForm];
  If[KeyExistsQ[ctKiraDECache, deKey],
    misIdx = ctKiraDECache[deKey]["masters_idx"];
    misPhys = (jHead[physFam, Sequence @@ #] &) /@ misIdx;
    deMatPat = ctKiraDECache[deKey]["de_matrix_pat"],
    Module[{dMisPat, deIntsPat, deIdxList, work2, res2, deRulesPat, dMisRed, leftover, iter = 0},
      While[True,
        iter += 1;
        If[iter > 4, ctFail["Kira DE basis closure exceeded 4 iterations for " <> patKey]];
        misPat = (jHead[patFam, Sequence @@ #] &) /@ misIdx;
        dMisPat = Table[Expand[dinvFn[Evaluate[mi], Evaluate[lrS]]], {mi, misPat}];
        If[!FreeQ[dMisPat, D],
          ctFail["LiteRed2 Dinv returned unevaluated D[...] in Kira DE builder for " <> patKey]
        ];
        deIntsPat = DeleteDuplicates[Cases[dMisPat, jHead[patFam, __], {0, Infinity}]];
        deIdxList = (Rest[List @@ #] &) /@ deIntsPat;
        work2 = FileNameJoin[{ctOutDir, "kira_2l", "de_" <> StringTake[Hash[{deKey, misIdx}, "SHA256", "HexString"], 14]}];
        res2 = ctRunKiraJob[work2, famName, patTuple, patSyms, deIdxList, misIdx];
        deRulesPat = restorePatRules[res2["raw_rules"], patFam];
        dMisRed = (dMisPat /. {lrDim -> Global`d, lrS -> ctS}) /. deRulesPat;
        leftover = Complement[DeleteDuplicates[Cases[dMisRed, jHead[patFam, __], {0, Infinity}]], misPat];
        If[Length[leftover] == 0, Break[]];
        misIdx = DeleteDuplicates[Join[misIdx, (Rest[List @@ #] &) /@ leftover]];
      ];
      misPhys = (jHead[physFam, Sequence @@ #] &) /@ misIdx;
      deMatPat = Table[Together[Coefficient[dMisRed[[ii]], misPat[[jj]]]], {ii, Length[misPat]}, {jj, Length[misPat]}];
      ctKiraDECache[deKey] = <|"masters_idx" -> misIdx, "de_matrix_pat" -> deMatPat|>;
      If[!KeyExistsQ[ctKiraDECache, patKey],
        ctKiraDECache[patKey] = <|"masters_idx" -> misIdx, "de_matrix_pat" -> deMatPat|>
      ];
    ]
  ];
  deMatPhys = deMatPat /. patToPhys;
  <|"reduced" -> redExpr, "mis" -> misPhys, "de_matrix" -> deMatPhys|>
];

(* Exact 3-propagator 2-loop single-mass vacuum reduction (m, m, 0) for Higgs tadpole dT2:
   Solved ONCE in canonical single-mass pattern {lrM1, lrM1, 0} (~0.24s) and reused for all 6 quarks! *)
ct2LoopVacPattern = None;
ct2LoopVacCache = <||>;
ctEnsureLiteRed2LoopVacBasis[mSym_] := Module[
  {key = ToString[mSym, InputForm], lrDim = Symbol["Global`lrDim"],
   lrQ1 = Symbol["Global`lrQ1"], lrQ2 = Symbol["Global`lrQ2"], lrM1 = Symbol["Global`lrM1"],
   spFn, declFn, setDimFn, vecSym, numSym, hasNewDs, newBasisFn, genIBPFn, analFn, findSymFn, solveFn, uniqFn, ibpRedFn,
   patFam, lrWork, props},
  If[KeyExistsQ[ct2LoopVacCache, key], Return[ct2LoopVacCache[key]]];
  If[ct2LoopVacPattern === None,
    setDimFn = ctLRSetDimFn[];
    declFn = ctLRDeclareFn[];
    vecSym = ctLRVectorSym[];
    numSym = ctLRNumberSym[];
    spFn = ctLRspFn[];
    hasNewDs = NameQ[ctLiteRedCtx <> "NewDsBasis"];
    newBasisFn = If[hasNewDs, ctLR["NewDsBasis"], ctLR["NewBasis"]];
    genIBPFn = ctLR["GenerateIBP"];
    analFn = ctLR["AnalyzeSectors"];
    findSymFn = ctLR["FindSymmetries"];
    solveFn = ctLR["SolvejSector"];
    uniqFn = ctLR["UniqueSectors"];
    ibpRedFn = ctLR["IBPReduce"];
    patFam = Symbol["Global`lrVacPat"];
    lrWork = FileNameJoin[{ctOutDir, "litered_bases", "vac_pat"}];
    If[DirectoryQ[lrWork], DeleteDirectory[lrWork, DeleteContents -> True]];
    CreateDirectory[lrWork, CreateIntermediateDirectories -> True];
    setDimFn[Evaluate[lrDim]];
    declFn[Evaluate[{lrQ1, lrQ2}], Evaluate[vecSym]];
    declFn[Evaluate[{lrM1}], Evaluate[numSym]];
    props = {spFn[lrQ1, lrQ1] - lrM1^2, spFn[lrQ2, lrQ2] - lrM1^2, spFn[lrQ1 - lrQ2, lrQ1 - lrQ2]};
    If[hasNewDs,
      newBasisFn[patFam, props, {lrQ1, lrQ2}, Directory -> lrWork];
      genIBPFn[patFam],
      newBasisFn[patFam, props, {lrQ1, lrQ2}, Directory -> lrWork, ctLR["GenerateIBP"] -> True]
    ];
    analFn[patFam];
    findSymFn[patFam];
    solveFn /@ uniqFn[patFam];
    ct2LoopVacPattern = <|
      "fam" -> patFam,
      "mis" -> ctLR["MIs"][patFam],
      "ibp_reduce" -> ibpRedFn,
      "j_head" -> ctLR["j"],
      "lr_dim" -> lrDim,
      "lr_m1" -> lrM1
    |>;
  ];
  ct2LoopVacCache[key] = Append[ct2LoopVacPattern, "mass" -> mSym];
  ct2LoopVacCache[key]
];

(* --- Section 5: Batched High-Precision AMFlow2 Evaluator (exact numerical mass-value cache) --- *)
(* Exact 3-propagator vacuum evaluator at s0 == 0: collapses duplicate k=0 propagators (1,3) & (2,4)
   via exact partial-fractioning/binomial expansion, reduces all 3 permutations of {m, m, 0} analytically
   via LiteRed2 single-mass vacuum basis (0.001s, 110 digits!), and uses 3-prop AMFlow2 only if non-degenerate. *)
ctEval2LoopVac3[mSym3_List, mSq3_List, b3_List, wp_Integer] := Module[
  {reduceMM0, tad1L, mSqUnique, mSqSymMap, numRules, amfProps, q1 = Global`amfQ1, q2 = Global`amfQ2,
   ck, cf, cached, famSym, workDir, jHead, tgt, sol, measure, rawVal, abissVal},
  (* Exact scaleless vacuum checks *)
  If[Count[b3, _?(# > 0 &)] <= 1, Return[0]];
  If[AllTrue[Range[3], b3[[#]] <= 0 || TrueQ[mSq3[[#]] == 0] &], Return[0]];
  If[b3[[3]] <= 0 && (TrueQ[mSq3[[1]] == 0] || TrueQ[mSq3[[2]] == 0]), Return[0]];
  If[b3[[2]] <= 0 && (TrueQ[mSq3[[1]] == 0] || TrueQ[mSq3[[3]] == 0]), Return[0]];
  If[b3[[1]] <= 0 && (TrueQ[mSq3[[2]] == 0] || TrueQ[mSq3[[3]] == 0]), Return[0]];

  (* Exact analytic factorized 1-loop tadpole product whenever any denominator power is 0! *)
  tad1L[mSq_, n_Integer] := If[n <= 0 || TrueQ[mSq == 0], 0,
    N[Normal[Series[I * (-1)^n * Pi^(2 - Global`eps) * (Gamma[n - 2 + Global`eps] / Gamma[n]) *
      (N[mSq, wp])^(2 - n - Global`eps), {Global`eps, 0, 4}]], wp]
  ];
  If[b3[[3]] == 0, Return[Expand[N[Normal[Series[tad1L[mSq3[[1]], b3[[1]]] * tad1L[mSq3[[2]], b3[[2]]], {Global`eps, 0, 3}]], wp]]]];
  If[b3[[2]] == 0, Return[Expand[N[Normal[Series[tad1L[mSq3[[1]], b3[[1]]] * tad1L[mSq3[[3]], b3[[3]]], {Global`eps, 0, 3}]], wp]]]];
  If[b3[[1]] == 0, Return[Expand[N[Normal[Series[tad1L[mSq3[[2]], b3[[2]]] * tad1L[mSq3[[3]], b3[[3]]], {Global`eps, 0, 3}]], wp]]]];

  reduceMM0[mS_, mSqEx_, cIdx_List] := Module[{vb, jh, ir, ld, lm, cKey, pr, mSN, a02, re},
    vb = ctEnsureLiteRed2LoopVacBasis[mS];
    jh = vb["j_head"]; ir = vb["ibp_reduce"]; ld = vb["lr_dim"]; lm = vb["lr_m1"];
    cKey = {"vac_mm0", cIdx};
    If[KeyExistsQ[ctLRRedCache, cKey],
      pr = ctLRRedCache[cKey],
      pr = ir[jh[vb["fam"], Sequence @@ cIdx]] /. ld -> Global`d;
      ctLRRedCache[cKey] = pr;
    ];
    mSN = N[mSqEx, wp];
    a02 = Expand[N[Normal[Series[ctRawA0[mSN, Global`eps, wp, 4]^2, {Global`eps, 0, 3}]], wp]];
    re = ((pr /. {Power[lm, n_Integer?EvenQ] :> mSN^(n/2), lm -> Sqrt[mSN], Global`d -> 4 - 2*Global`eps}) /. {
      jh[vb["fam"], 1, 1, 0] -> a02,
      jh[vb["fam"], 1, 1, 1] -> ctRawVacSunsetMM0[mSN, Global`eps, wp]
    });
    Expand[N[Normal[Series[re, {Global`eps, 0, 3}]], wp]]
  ];

  Which[
    TrueQ[mSq3[[3]] == 0] && TrueQ[mSq3[[1]] === mSq3[[2]]] && !TrueQ[mSq3[[1]] == 0],
      Return[reduceMM0[mSym3[[1]], mSq3[[1]], {b3[[1]], b3[[2]], b3[[3]]}]],
    TrueQ[mSq3[[2]] == 0] && TrueQ[mSq3[[1]] === mSq3[[3]]] && !TrueQ[mSq3[[1]] == 0],
      Return[reduceMM0[mSym3[[1]], mSq3[[1]], {b3[[1]], b3[[3]], b3[[2]]}]],
    TrueQ[mSq3[[1]] == 0] && TrueQ[mSq3[[2]] === mSq3[[3]]] && !TrueQ[mSq3[[2]] == 0],
      Return[reduceMM0[mSym3[[2]], mSq3[[2]], {b3[[2]], b3[[3]], b3[[1]]}]]
  ];

  (* General 3-propagator vacuum integral via disk cache + 3-prop AMFlow2 (linearly independent!) *)
  ck = Hash[{"vac3", mSq3, b3, ctAMFGoal, "v2_ord6"}, "SHA256", "HexString"];
  cf = FileNameJoin[{ctCacheDir, "amf2v_" <> StringTake[ck, 20] <> ".m"}];
  If[FileExistsQ[cf],
    cached = Quiet[Check[Get[cf], $Failed]];
    If[cached =!= $Failed, Return[cached]]
  ];
  If[!ctAMFlowLoaded, ctFail["AMFlow2 required for non-degenerate 3-prop vacuum integral " <> ToString[{mSq3, b3}, InputForm]]];
  famSym = Symbol["Global`amf2V" <> StringTake[ck, 10]];
  workDir = FileNameJoin[{ctOutDir, "amflow_work", "v_" <> StringTake[ck, 14]}];
  If[DirectoryQ[workDir], DeleteDirectory[workDir, DeleteContents -> True]];
  CreateDirectory[workDir, CreateIntermediateDirectories -> True];
  SetDirectory[workDir];
  mSqUnique = DeleteDuplicates[Select[mSq3, !TrueQ[# == 0] &]];
  mSqSymMap = Association[Table[mSqUnique[[i]] -> Symbol["Global`amfVMsq" <> ToString[i]], {i, Length[mSqUnique]}]];
  numRules = Table[Symbol["Global`amfVMsq" <> ToString[i]] -> mSqUnique[[i]], {i, Length[mSqUnique]}];
  amfProps = {
    q1^2 - If[TrueQ[mSq3[[1]] == 0], 0, mSqSymMap[mSq3[[1]]]],
    q2^2 - If[TrueQ[mSq3[[2]] == 0], 0, mSqSymMap[mSq3[[2]]]],
    (q1 - q2)^2 - If[TrueQ[mSq3[[3]] == 0], 0, mSqSymMap[mSq3[[3]]]]
  };
  (* Isolate AMFlow's CacheDirectory strictly inside runtime workDir via Block (never pollutes fixtures/model_codegen/) *)
  sol = Block[{AMFlow`CacheDirectory, $Context = "Global`", $ContextPath = DeleteCases[$ContextPath, "LiteRed`"]},
    AMFlow`CacheDirectory[cacheKey_] := FileNameJoin[{workDir, ToString[famSym] <> "_" <> ToString[cacheKey]}];
    jHead = If[NameQ["AMFlow`Private`$JHead"], AMFlow`Private`$JHead, Symbol["Global`j"]];
    AMFlow`AMFlowInfo["Family"] = famSym;
    AMFlow`AMFlowInfo["Loop"] = {q1, q2};
    AMFlow`AMFlowInfo["Leg"] = {};
    AMFlow`AMFlowInfo["Conservation"] = {};
    AMFlow`AMFlowInfo["Replacement"] = {};
    AMFlow`AMFlowInfo["Propagator"] = amfProps;
    AMFlow`AMFlowInfo["Prescription"] = {1, 1};
    AMFlow`AMFlowInfo["Numeric"] = numRules;
    AMFlow`AMFlowInfo["NThread"] = 1;
    tgt = jHead[famSym, Sequence @@ b3];
    AMFlow`SolveIntegrals[{tgt}, ctAMFGoal, 6]
  ];
  SetDirectory[ctAbissWork];
  If[!ListQ[sol], ctFail["AMFlow2 3-prop vacuum solve failed for " <> ToString[{mSq3, b3}, InputForm]]];
  measure = N[Normal[Series[-Pi^(4 - 2*Global`eps), {Global`eps, 0, 8}]], wp];
  rawVal = (tgt /. sol) /. {
    (s_Symbol /; Context[Unevaluated[s]] =!= "System`" && MemberQ[{"eps", "\[Epsilon]"}, SymbolName[Unevaluated[s]]]) :> Global`eps
  };
  abissVal = Expand[N[Normal[Series[measure * rawVal, {Global`eps, 0, 3}]], wp]];
  Put[abissVal, cf];
  abissVal
];

ctEval2LoopVacAtS0[massTuple_List, mSqTuple_List, idxT_List, wp_Integer] := Module[
  {a1 = idxT[[1]], a2 = idxT[[2]], a3 = idxT[[3]], a4 = idxT[[4]], a5 = idxT[[5]],
   m1 = mSqTuple[[1]], m2 = mSqTuple[[2]], m3 = mSqTuple[[3]], m4 = mSqTuple[[4]], m5 = mSqTuple[[5]],
   mSymQ1, mSqQ1, b1, mSymQ2, mSqQ2, b2},
  (* Collapse slots (1, 3) sharing momentum q1 at k = 0 *)
  If[a1 != 0 && a3 != 0 && !TrueQ[m1 === m3],
    If[a3 < 0,
      Return[Expand[Sum[
        Binomial[-a3, r] * N[m1 - m3, wp]^(-a3 - r) *
          ctEval2LoopVacAtS0[massTuple, mSqTuple, {a1 - r, a2, 0, a4, a5}, wp],
        {r, 0, -a3}
      ]]]
    ];
    If[a1 < 0,
      Return[Expand[Sum[
        Binomial[-a1, r] * N[m3 - m1, wp]^(-a1 - r) *
          ctEval2LoopVacAtS0[massTuple, mSqTuple, {0, a2, a3 - r, a4, a5}, wp],
        {r, 0, -a1}
      ]]]
    ];
    Return[Expand[N[1 / (m1 - m3), wp] * (
      ctEval2LoopVacAtS0[massTuple, mSqTuple, {a1, a2, a3 - 1, a4, a5}, wp] -
      ctEval2LoopVacAtS0[massTuple, mSqTuple, {a1 - 1, a2, a3, a4, a5}, wp]
    )]]
  ];
  (* Collapse slots (2, 4) sharing momentum q2 at k = 0 *)
  If[a2 != 0 && a4 != 0 && !TrueQ[m2 === m4],
    If[a4 < 0,
      Return[Expand[Sum[
        Binomial[-a4, r] * N[m2 - m4, wp]^(-a4 - r) *
          ctEval2LoopVacAtS0[massTuple, mSqTuple, {a1, a2 - r, a3, 0, a5}, wp],
        {r, 0, -a4}
      ]]]
    ];
    If[a2 < 0,
      Return[Expand[Sum[
        Binomial[-a2, r] * N[m4 - m2, wp]^(-a2 - r) *
          ctEval2LoopVacAtS0[massTuple, mSqTuple, {a1, 0, a3, a4 - r, a5}, wp],
        {r, 0, -a2}
      ]]]
    ];
    Return[Expand[N[1 / (m2 - m4), wp] * (
      ctEval2LoopVacAtS0[massTuple, mSqTuple, {a1, a2, a3, a4 - 1, a5}, wp] -
      ctEval2LoopVacAtS0[massTuple, mSqTuple, {a1, a2 - 1, a3, a4, a5}, wp]
    )]]
  ];
  mSymQ1 = If[a1 != 0, massTuple[[1]], massTuple[[3]]];
  mSqQ1 = If[a1 != 0, m1, m3];
  b1 = a1 + a3;
  mSymQ2 = If[a2 != 0, massTuple[[2]], massTuple[[4]]];
  mSqQ2 = If[a2 != 0, m2, m4];
  b2 = a2 + a4;
  ctEval2LoopVac3[{mSymQ1, mSymQ2, massTuple[[5]]}, {mSqQ1, mSqQ2, m5}, {b1, b2, a5}, wp]
];

ctEval2LoopMastersBatch[massTuple_List, idxList_List, s0Exact_, s0Tag_String] := Module[
  {wp = Max[ctWP + 15, ctAMFGoal + 25], results = <||>, uncached = {},
   mSqExactTuple, cacheFileFor, q1 = Global`amfQ1, q2 = Global`amfQ2, k = Global`amfK},
  mSqExactTuple = (If[TrueQ[# == 0], 0, Simplify[(# /. ctExactMassSqRules)^2]] &) /@ massTuple;
  cacheFileFor[idxT_List] := Module[{ck},
    ck = Hash[{mSqExactTuple, idxT, s0Exact, ctAMFGoal, "v2_ord6"}, "SHA256", "HexString"];
    FileNameJoin[{ctCacheDir, "amf2l_" <> StringTake[ck, 20] <> ".m"}]
  ];

  Do[
    Module[{cf, cached},
      (* 0) Exact 3-propagator vacuum reduction at s0 == 0 (avoids linearly-dependent k=0 propagators in AMFlow2!) *)
      If[TrueQ[s0Exact == 0],
        results[idxT] = ctEval2LoopVacAtS0[massTuple, mSqExactTuple, idxT, wp];
        Continue[];
      ];
      (* 1) Exact analytic factorized 1L * 1L shortcut ONLY when a5 == 0 AND both 1L factors reduce purely to
            exact Gamma integrals (A0 or s0==0 or massless/threshold B0 exact to eps^4 -> product exact to eps^3!).
            General massive B0(s!=0, m1, m2) factorized masters go to the SAME AMFlow2 batch for full eps^3 depth! *)
      If[idxT[[5]] == 0,
        Module[{r1, r2, prep1, isExactGammaB0Q, isPureGamma1LQ, eval1},
          r1 = ctReduceJ1[ctS, massTuple[[1]], massTuple[[3]], idxT[[1]], idxT[[3]]];
          r2 = ctReduceJ1[ctS, massTuple[[2]], massTuple[[4]], idxT[[2]], idxT[[4]]];
          prep1[ex_] := Module[{exSafe = ex /. ctExactMassRules},
            If[TrueQ[exSafe === 0], Return[0]];
            If[TrueQ[s0Exact == 0] || !FreeQ[Denominator[Together[exSafe]], ctS],
              exSafe = ctExpand1LoopOnShell[exSafe, s0Exact, False, 2]["val"]
            ];
            exSafe /. ctS -> s0Exact
          ];
          r1 = prep1[r1];
          r2 = prep1[r2];
          isExactGammaB0Q[ctB0Sym[sV_, mA_, mB_]] :=
            TrueQ[sV == 0] ||
            (TrueQ[mA == 0] && TrueQ[mB == 0]) ||
            (TrueQ[mA == 0] && TrueQ[Simplify[sV - mB^2] == 0]) ||
            (TrueQ[mB == 0] && TrueQ[Simplify[sV - mA^2] == 0]);
          isExactGammaB0Q[_] := False;
          isPureGamma1LQ[ex_] := AllTrue[DeleteDuplicates[Cases[ex, ctB0Sym[_, _, _], {0, Infinity}]], isExactGammaB0Q];
          If[isPureGamma1LQ[r1] && isPureGamma1LQ[r2],
            eval1[ex_] := Module[{sub, aT, bT, rep = {}},
              If[TrueQ[ex === 0], Return[0]];
              sub = (ex /. {Global`d -> 4 - 2*Global`eps}) /. Normal[ctMassNumAssoc];
              aT = DeleteDuplicates[Cases[sub, ctA0Sym[_], {0, Infinity}]];
              bT = DeleteDuplicates[Cases[sub, ctB0Sym[_, _, _], {0, Infinity}]];
              Do[AppendTo[rep, a -> ctRawA0[(a[[1]])^2, Global`eps, wp, 4]], {a, aT}];
              Do[AppendTo[rep, b -> ctRawB0[b[[1]], (b[[2]])^2, (b[[3]])^2, Global`eps, wp]], {b, bT}];
              Expand[N[Normal[Series[sub /. rep, {Global`eps, 0, 4}]], wp]]
            ];
            results[idxT] = Expand[N[Normal[Series[eval1[r1] * eval1[r2], {Global`eps, 0, 3}]], wp]];
            If[!FreeQ[results[idxT], _ctA0Sym | _ctB0Sym | ctS | Global`d],
              ctFail["Factorized 1L*1L shortcut left unreduced master for " <> ToString[{massTuple, idxT, s0Tag}, InputForm]]
            ];
            Continue[];
          ]
        ]
      ];
      (* 2) Exact analytic single-mass vacuum sunset at s0 == 0 (all 4 shifted momentum placements) *)
      If[TrueQ[s0Exact == 0] && idxT[[5]] == 1 && TrueQ[mSqExactTuple[[5]] == 0] &&
         Count[idxT[[{1, 3}]], 1] == 1 && Count[idxT[[{2, 4}]], 1] == 1 && Total[Abs[idxT[[1 ;; 4]]]] == 2,
        Module[{p1 = If[idxT[[1]] == 1, 1, 3], p2 = If[idxT[[2]] == 1, 2, 4]},
          If[TrueQ[mSqExactTuple[[p1]] === mSqExactTuple[[p2]]] && !TrueQ[mSqExactTuple[[p1]] == 0],
            results[idxT] = ctRawVacSunsetMM0[N[mSqExactTuple[[p1]], wp], Global`eps, wp];
            Continue[];
          ]
        ]
      ];
      (* 3) Persistent disk cache keyed by exact numerical squared masses *)
      cf = cacheFileFor[idxT];
      If[FileExistsQ[cf],
        cached = Quiet[Check[Get[cf], $Failed]];
        If[cached =!= $Failed,
          results[idxT] = cached;
          Continue[];
        ]
      ];
      AppendTo[uncached, idxT];
    ],
    {idxT, DeleteDuplicates[idxList]}
  ];

  If[Length[uncached] == 0, Return[results]];

  (* Evaluate ALL remaining uncached masters of (massTuple, s0Exact) in ONE SINGLE AMFlow2 batch! *)
  If[!ctAMFlowLoaded,
    ctFail["AMFlow2 was not loaded before 2-loop master evaluation (check ctOrders and amflow_m)."]
  ];
  Module[{batchHash, famSym, workDir, mSqUnique, mSqSymMap, numRules, amfProps, jHead,
          targets, sol, measure},
    batchHash = StringTake[Hash[{mSqExactTuple, Sort[uncached], s0Exact, ctAMFGoal}, "SHA256", "HexString"], 14];
    famSym = Symbol["Global`amf2B" <> StringTake[batchHash, 10]];
    workDir = FileNameJoin[{ctOutDir, "amflow_work", "b_" <> batchHash}];
    If[DirectoryQ[workDir], DeleteDirectory[workDir, DeleteContents -> True]];
    CreateDirectory[workDir, CreateIntermediateDirectories -> True];
    SetDirectory[workDir];

    mSqUnique = DeleteDuplicates[Select[mSqExactTuple, !TrueQ[# == 0] &]];
    mSqSymMap = Association[Table[mSqUnique[[i]] -> Symbol["Global`amfMsq" <> ToString[i]], {i, Length[mSqUnique]}]];
    numRules = Join[
      If[TrueQ[s0Exact == 0], {}, {Global`amfS -> s0Exact}],
      Table[Symbol["Global`amfMsq" <> ToString[i]] -> mSqUnique[[i]], {i, Length[mSqUnique]}]
    ];
    amfProps = {
      q1^2 - If[TrueQ[mSqExactTuple[[1]] == 0], 0, mSqSymMap[mSqExactTuple[[1]]]],
      q2^2 - If[TrueQ[mSqExactTuple[[2]] == 0], 0, mSqSymMap[mSqExactTuple[[2]]]],
      (q1 - k)^2 - If[TrueQ[mSqExactTuple[[3]] == 0], 0, mSqSymMap[mSqExactTuple[[3]]]],
      (q2 - k)^2 - If[TrueQ[mSqExactTuple[[4]] == 0], 0, mSqSymMap[mSqExactTuple[[4]]]],
      (q1 - q2)^2 - If[TrueQ[mSqExactTuple[[5]] == 0], 0, mSqSymMap[mSqExactTuple[[5]]]]
    };

    (* CRITICAL: Hide LiteRed` from $ContextPath and isolate AMFlow's CacheDirectory strictly inside runtime workDir
       so Global`j serializes cleanly to Kira and AMFlow never pollutes fixtures/model_codegen/cache/! *)
    sol = Block[{AMFlow`CacheDirectory, $Context = "Global`", $ContextPath = DeleteCases[$ContextPath, "LiteRed`"]},
      AMFlow`CacheDirectory[cacheKey_] := FileNameJoin[{workDir, ToString[famSym] <> "_" <> ToString[cacheKey]}];
      jHead = If[NameQ["AMFlow`Private`$JHead"], AMFlow`Private`$JHead, Symbol["Global`j"]];
      AMFlow`AMFlowInfo["Family"] = famSym;
      AMFlow`AMFlowInfo["Loop"] = {q1, q2};
      AMFlow`AMFlowInfo["Leg"] = If[TrueQ[s0Exact == 0], {}, {k}];
      AMFlow`AMFlowInfo["Conservation"] = {};
      AMFlow`AMFlowInfo["Replacement"] = If[TrueQ[s0Exact == 0], {}, {k^2 -> Global`amfS}];
      AMFlow`AMFlowInfo["Propagator"] = If[TrueQ[s0Exact == 0], amfProps /. k -> 0, amfProps];
      AMFlow`AMFlowInfo["Prescription"] = {1, 1};
      AMFlow`AMFlowInfo["Numeric"] = numRules;
      AMFlow`AMFlowInfo["NThread"] = 1;
      targets = (jHead[famSym, Sequence @@ #] &) /@ uncached;
      AMFlow`SolveIntegrals[targets, ctAMFGoal, 6]
    ];
    SetDirectory[ctAbissWork];
    If[!ListQ[sol],
      ctFail["AMFlow2 SolveIntegrals batch failed for " <> ToString[{massTuple, uncached, s0Tag}, InputForm]]
    ];

    (* Theorem 1 exact L=2 raw ABISS measure conversion: (I * Pi^((4 - 2*eps)/2))^2 = -Pi^(4 - 2*eps).
       Retain up to eps^3 so 1/eps or 1/eps^2 Frobenius expansion coefficients never truncate eps^0/eps^1! *)
    measure = N[Normal[Series[-Pi^(4 - 2*Global`eps), {Global`eps, 0, 8}]], wp];
    Do[
      Module[{idxT = uncached[[i]], tgt = targets[[i]], rawVal, abissVal, cf},
        rawVal = (tgt /. sol) /. {
          (s_Symbol /; Context[Unevaluated[s]] =!= "System`" && MemberQ[{"eps", "\[Epsilon]"}, SymbolName[Unevaluated[s]]]) :> Global`eps
        };
        abissVal = Expand[N[Normal[Series[measure * rawVal, {Global`eps, 0, 3}]], wp]];
        cf = cacheFileFor[idxT];
        Put[abissVal, cf];
        results[idxT] = abissVal;
      ],
      {i, Length[uncached]}
    ];
  ];
  results
];

ctEval2LoopMasterAMFlow[massTuple_List, idxTuple_List, s0Exact_, s0Tag_String] :=
  ctEval2LoopMastersBatch[massTuple, {idxTuple}, s0Exact, s0Tag][idxTuple];

(* --- Section 6: Boson, Scalar, Tadpole, and Fermion 2-Point Projectors --- *)
ABISS`SP[ctKExt, ctKExt] = ctS;
ABISS`SP[ctQ1, ctQ1] = ctQ1sq;
ABISS`SP[ctQ1, ctKExt] = ctQ1K;
ABISS`SP[ctQ2, ctQ2] = ctQ2sq;
ABISS`SP[ctQ2, ctKExt] = ctQ2K;
ABISS`SP[ctQ1, ctQ2] = ctQ1Q2;

ctMomRules1L = {
  (x_ /; ctHead[x, "FourMomentum"] && Length[x] == 2 && MemberQ[{"Incoming", "Outgoing"}, SymbolName[x[[1]]]]) :> ctKExt,
  (x_ /; ctHead[x, "FourMomentum"] && Length[x] == 2 && SymbolName[x[[1]]] === "Internal" && x[[2]] == 1) :> ctQ1
};
ctMomRules2L = {
  (x_ /; ctHead[x, "FourMomentum"] && Length[x] == 2 && MemberQ[{"Incoming", "Outgoing"}, SymbolName[x[[1]]]]) :> ctKExt,
  (x_ /; ctHead[x, "FourMomentum"] && Length[x] == 2 && SymbolName[x[[1]]] === "Internal" && x[[2]] == 1) :> ctQ1,
  (x_ /; ctHead[x, "FourMomentum"] && Length[x] == 2 && SymbolName[x[[1]]] === "Internal" && x[[2]] == 2) :> ctQ2
};

ctContractDummySP[expr_] := Expand[expr] //. {
  ABISS`SP[u_List, u_List] :> Global`d,
  ABISS`SP[u_List, a_] * ABISS`SP[u_List, b_] :> ABISS`SP[a, b],
  ABISS`SP[u_List, a_]^2 :> ABISS`SP[a, a]
};

ctFinishLorentz[raw_] := Module[{y = ctEvalSumsAndColour[raw]},
  If[TrueQ[y === 0], Return[0]];
  y = y /. (z_ /; ctHead[z, "ScalarProduct"] && Length[z] == 2) :> ABISS`SP[z[[1]], z[[2]]];
  y = y /. (z_ /; ctHead[z, "FourVector"] && Length[z] == 2 && ctLorentzIndex[z[[2]]]) :>
    ABISS`SP[z[[1]], {ABISS`Private`FAIn[Last[z[[2]]]]}];
  y = y /. (z_ /; ctHead[z, "MetricTensor"] && Length[z] == 2 && ctLorentzIndex[z[[1]]] && ctLorentzIndex[z[[2]]]) :>
    ABISS`SP[{ABISS`Private`FAIn[Last[z[[1]]]]}, {ABISS`Private`FAIn[Last[z[[2]]]]}];
  y = ABISS`ComputeTrace[ctMarker * y] / ctMarker;
  y = ctContractDummySP[ctEvalSumsAndColour[y]];
  y = y /. {
    (s_Symbol /; Context[Unevaluated[s]] =!= "System`" && SymbolName[Unevaluated[s]] === "d") :> Global`d,
    (s_Symbol /; Context[Unevaluated[s]] =!= "System`" && SymbolName[Unevaluated[s]] === "\[Mu]") :> Global`\[Mu]
  };
  y = Expand[y /. Power[2*Pi, p_] :> 2^p * Pi^p];
  y
];

ctProjectBosonT[expr_, momRules_List, dsHead_, fvHead_] := Module[{ext12, xMetric, xLong},
  If[TrueQ[expr === 0], Return[0]];
  ext12[z_] := ctLorentzIndex[z] && MemberQ[{1, 2}, z[[2]]];
  xMetric = (expr /. momRules) /. (z_ /; ctLorentzIndex[z] && z[[2]] == 2) :> ReplacePart[z, 2 -> 1];
  xMetric = ctFinishLorentz[xMetric];
  xLong = expr /. momRules;
  xLong = xLong /. (z_ /; ctHead[z, "DiracMatrix"] && Length[z] == 1 && ext12[z[[1]]]) :> dsHead[ctKExt];
  xLong = xLong /. (z_ /; ctHead[z, "FourVector"] && Length[z] == 2 && ext12[z[[2]]]) :> ABISS`SP[z[[1]], ctKExt];
  xLong = xLong /. (z_ /; ctHead[z, "MetricTensor"] && Length[z] == 2 && ext12[z[[1]]] && ext12[z[[2]]]) :> ctS;
  xLong = xLong /. (z_ /; ctHead[z, "MetricTensor"] && Length[z] == 2 && ext12[z[[1]]] && !ext12[z[[2]]]) :> fvHead[ctKExt, z[[2]]];
  xLong = xLong /. (z_ /; ctHead[z, "MetricTensor"] && Length[z] == 2 && !ext12[z[[1]]] && ext12[z[[2]]]) :> fvHead[ctKExt, z[[1]]];
  xLong = ctFinishLorentz[xLong];
  Expand[(xMetric - xLong / ctS) / (Global`d - 1)]
];

ctProjectScalar[expr_, momRules_List] := If[TrueQ[expr === 0], 0, ctFinishLorentz[expr /. momRules]];

(* Reduce a single 1-loop 2-point numerator * FeynAmpDenominator (supporting arbitrary xi_Q & 1L x 1LCT double poles!) *)
ctReduce1Loop2PtExpr[numPoly_, propListRaw_List] := Module[{pfTerms, total = 0},
  If[TrueQ[numPoly === 0], Return[0]];
  pfTerms = ctPartialFractionProps[propListRaw];
  Do[
    Module[{pfCoeff = term[[1]], plist = term[[2]], m1 = 0, m2 = 0, a1 = 0, a2 = 0,
            moms, rules, val = 0, powers, c, d1, d2, subPoly, dRules, dPow, dC},
      (* Identify q1 and (q1 - k) propagators & multiplicities *)
      Do[
        Module[{p = Expand[pr[[1]]], m = pr[[2]], cQ, cK},
          cQ = Coefficient[p, ctQ1]; cK = Coefficient[p, ctKExt];
          If[cQ =!= 0 && cK === 0,
            m1 = m; a1 += 1,
            If[cQ =!= 0 && cK =!= 0,
              (* Canonicalize (q1 + k) -> (q1 - k) by shifting q1 -> -q1 (flips ctQ1K -> -ctQ1K) *)
              m2 = m; a2 += 1
            ]
          ]
        ],
        {pr, plist}
      ];
      (* Check sign of k in the second propagator *)
      Module[{kSign = 1, p2List = Select[plist, Coefficient[Expand[#[[1]]], ctKExt] =!= 0 &]},
        If[Length[p2List] > 0,
          Module[{p2 = Expand[p2List[[1, 1]]]},
            If[Coefficient[p2, ctQ1] * Coefficient[p2, ctKExt] > 0, kSign = -1]
          ]
        ];
        (* Express ctQ1sq = d1 + m1^2, ctQ1K = kSign * (d1 - d2 + ctS + m1^2 - m2^2)/2 *)
        subPoly = Expand[numPoly /. {
          ctQ1sq -> d1 + m1^2,
          ctQ1K -> kSign * (d1 - d2 + ctS + m1^2 - m2^2) / 2
        }];
        If[!PolynomialQ[subPoly, {d1, d2}],
          ctFail["Non-polynomial 1-loop 2-pt numerator after D1/D2 substitution: " <> ToString[subPoly, InputForm]]
        ];
        dRules = CoefficientRules[subPoly, {d1, d2}];
        Do[
          dPow = First[dr]; dC = Last[dr];
          val += dC * ctReduceJ1[ctS, m1, m2, a1 - dPow[[1]], a2 - dPow[[2]]],
          {dr, dRules}
        ];
        total += pfCoeff * val;
      ]
    ],
    {term, pfTerms}
  ];
  ctCollect1LMasters[total]
];

(* Reduce a 1-loop 1-point tadpole diagram (external momentum = 0, arbitrary propagator multiplicity a1 >= 1) *)
ctReduce1Loop1PtExpr[numPoly_, propListRaw_List] := Module[{pfTerms, total = 0},
  If[TrueQ[numPoly === 0], Return[0]];
  pfTerms = ctPartialFractionProps[propListRaw];
  Do[
    Module[{pfCoeff = term[[1]], plist = term[[2]], m1, a1, d1, subPoly, dRules, val = 0},
      m1 = plist[[1, 2]]; a1 = Length[plist];
      subPoly = Expand[numPoly /. {ctQ1sq -> d1 + m1^2, ctQ1K -> 0}];
      dRules = CoefficientRules[subPoly, {d1}];
      Do[
        val += Last[dr] * ctReduceJ1[0, m1, 0, a1 - First[First[dr]], 0],
        {dr, dRules}
      ];
      total += pfCoeff * val;
    ],
    {term, pfTerms}
  ];
  ctCollect1LMasters[total]
];

(* Evaluate a symbolic on-shell 1-loop expression (containing ctA0Sym & ctB0Sym) to wp digits,
   expanding master-by-master (instant!) and applying extraRules ONLY AFTER symbolic on-shell expansion! *)
ctEval1LoopNumeric[symExpr_, wp_Integer:110, extraRules_List:{}] := Module[
  {col, ms, rem, acc = 0, subC, subM, mVal, termSer},
  If[TrueQ[symExpr === 0], Return[0]];
  col = Collect[symExpr, {_ctA0Sym, _ctB0Sym}];
  ms = DeleteDuplicates[Cases[col, _ctA0Sym | _ctB0Sym, {0, Infinity}]];
  rem = col /. Thread[ms -> 0];
  If[!TrueQ[rem === 0],
    subC = ((rem /. {Global`d -> 4 - 2*Global`eps, Global`\[Mu] -> ctMuSub}) /. Normal[ctMassNumAssoc]) /. extraRules;
    If[!TrueQ[subC === 0],
      acc += Expand[N[Normal[Series[subC, {Global`eps, 0, 1}]], wp]]
    ]
  ];
  Do[
    Module[{cM = Coefficient[col, m]},
      If[TrueQ[cM === 0], Continue[]];
      subC = ((cM /. {Global`d -> 4 - 2*Global`eps, Global`\[Mu] -> ctMuSub}) /. Normal[ctMassNumAssoc]) /. extraRules;
      If[TrueQ[subC === 0], Continue[]];
      subM = m /. Normal[ctMassNumAssoc];
      mVal = If[Head[subM] === ctA0Sym,
        ctRawA0[(subM[[1]])^2, Global`eps, wp, 4],
        ctRawB0[subM[[1]], (subM[[2]])^2, (subM[[3]])^2, Global`eps, wp]
      ];
      If[TrueQ[mVal === 0], Continue[]];
      termSer = Series[subC, {Global`eps, 0, 3}] * Series[mVal, {Global`eps, 0, 3}];
      acc += Expand[N[Normal[Series[termSer, {Global`eps, 0, 1}]], wp]];
    ],
    {m, ms}
  ];
  acc = Expand[acc];
  If[!FreeQ[acc, _ctA0Sym | _ctB0Sym | ctS | (z_ /; ctHead[z, "IndexSum"])],
    ctFail["Unreduced 1L master or IndexSum survived ctEval1LoopNumeric: " <>
      ToString[DeleteDuplicates[Cases[acc, _ctA0Sym | _ctB0Sym | ctS | (z_ /; ctHead[z, "IndexSum"]), {0, Infinity}]], InputForm]]
  ];
  acc
];

(* Safely lock model CT normalization constants (preserves exact I/-I/2*I, evaluates any cw/sw/mass factors to wp digits) *)
ctLockNorm[x_, wp_Integer:110] := Module[{s = Simplify[(x /. ctEWSymRules) /. Normal[ctMassNumAssoc]]},
  If[FreeQ[s, _Real | _Complex?(Function[z, InexactNumberQ[z]])], s, N[s, wp]]
];

(* Normalize non-structural ABISS` model symbols to Global` and expand IndexSum right after ExtractAmplitude *)
ctToGlobalSym[expr_] := expr /.
  s_Symbol /; (Context[s] =!= "System`" && Context[s] =!= "FeynArts`" && Context[s] =!= "Global`" &&
               !(Context[s] === "ABISS`" && MemberQ[{"SP", "d", "\[Mu]"}, SymbolName[s]]) &&
               !StringStartsQ[Context[s], "LiteRed"] && !StringStartsQ[Context[s], "AMFlow"] &&
               !StringStartsQ[Context[s], "ABISS`Private`"]) :>
    Symbol["Global`" <> SymbolName[s]];

ctExtractAmps[fa_] := (ctExpandIndexSums[ctToGlobalSym[#]] &) /@ ABISS`ExtractAmplitude[fa];

(* Extract list of {<|"props" -> props, "num" -> num|>, ...} handling single OR multi-term
   FeynAmpDenominator / PropagatorDenominator expressions (e.g. arbitrary R_xi gauge xi_Q != 1)! *)
ctExtractPropsAndNum[expr_, momRules_List] := Module[
  {y, pdList, uList, uMap, yExp, cRules, terms = {}},
  y = expr /. (z_ /; ctHead[z, "FeynAmpDenominator"]) :> (Times @@ (List @@ z));
  pdList = DeleteDuplicates[Cases[y, z_ /; ctHead[z, "PropagatorDenominator"], {0, Infinity}]];
  If[Length[pdList] == 0,
    Return[<|"ok" -> False, "terms" -> {}|>]
  ];
  uList = Table[Unique["ctPD"], {Length[pdList]}];
  uMap = Association[Table[
    With[{pd = pdList[[i]]},
      uList[[i]] -> If[Length[pd] >= 3 && IntegerQ[pd[[3]]] && pd[[3]] > 0,
        Table[{pd[[1]] /. momRules, pd[[2]]}, {pd[[3]]}],
        {{pd[[1]] /. momRules, pd[[2]]}}
      ]
    ],
    {i, Length[pdList]}
  ]];
  yExp = Expand[y /. Thread[pdList -> uList], Alternatives @@ uList];
  cRules = CoefficientRules[yExp, uList];
  Do[
    Module[{pows = First[cr], coeff = Last[cr], props},
      If[TrueQ[coeff === 0] || Total[pows] <= 0, Continue[]];
      props = Flatten[Table[
        If[pows[[i]] > 0, Flatten[Table[uMap[uList[[i]]], {pows[[i]]}], 1], {}],
        {i, Length[uList]}
      ], 1];
      If[Length[props] > 0,
        AppendTo[terms, <|"props" -> props, "num" -> coeff|>]
      ];
    ],
    {cr, cRules}
  ];
  <|"ok" -> (Length[terms] > 0), "terms" -> terms|>
];

(* --- Section 7: Full 1-Loop Self-Energy & Tadpole Evaluation per xi_Q --- *)
ctTop1L2Pt = FeynArts`CreateTopologies[1, 1 -> 1, FeynArts`ExcludeTopologies -> {FeynArts`Tadpoles}];
ctTop1LCT2Pt = Select[
  FeynArts`CreateCTTopologies[1, 1 -> 1, FeynArts`ExcludeTopologies -> {FeynArts`Tadpoles}],
  FreeQ[#, FeynArts`Propagator[FeynArts`Loop[_]] | FeynArts`Propagator[FeynArts`Internal] | FeynArts`Vertex[1, _]] &
];
ctTop1L1Pt = FeynArts`CreateTopologies[1, 1 -> 0];
ctTop1LCT1Pt = Select[
  FeynArts`CreateCTTopologies[1, 1 -> 0],
  FreeQ[#, FeynArts`Propagator[FeynArts`Loop[_]] | FeynArts`Propagator[FeynArts`Internal]] &
];

ctZeroLightQuarksRules = If[ctRetainLightQuarks, {}, {Global`mu -> 0, Global`md -> 0, Global`mc -> 0, Global`ms -> 0}];

ctBuild1LoopBoson[fIn_, fOut_, xiVal_] := Module[
  {gRules = ctMakeGaugeRules[xiVal], bareF, ctF, bareFA, ctFA, bareAmps, ctAmps, dsHead, fvHead,
   ctProj, bareSum = 0, expr, exPN, props, poly, red},
  bareF = FeynArts`InsertFields[ctTop1L2Pt, {fIn} -> {fOut}];
  ctF = FeynArts`InsertFields[ctTop1LCT2Pt, {fIn} -> {fOut}];
  bareFA = FeynArts`CreateFeynAmp[bareF, FeynArts`Truncated -> True, FeynArts`GaugeRules -> gRules];
  ctFA = FeynArts`CreateFeynAmp[ctF, FeynArts`Truncated -> True, FeynArts`GaugeRules -> gRules];
  bareAmps = ctExtractAmps[bareFA];
  ctAmps = ctExtractAmps[ctFA];
  dsHead = FirstCase[Join[bareAmps, ctAmps], z_ /; ctHead[z, "DiracSlash"] :> Head[z], FeynArts`DiracSlash, Infinity];
  fvHead = FirstCase[Join[bareAmps, ctAmps], z_ /; ctHead[z, "FourVector"] :> Head[z], FeynArts`FourVector, Infinity];

  ctProj = Total[(ctProjectBosonT[(# /. ctFAMassToLower /. ctZeroLightQuarksRules) /. ctEqualMassCanonRules, ctMomRules1L, dsHead, fvHead] &) /@ ctAmps];
  ctProj = Together[ctProj /. ctBFMCouplingRules /. ctCleanIndicesAndCKM];

  Do[
    expr = ((bareAmps[[idx]] /. ctFAMassToLower) /. ctZeroLightQuarksRules) /. ctEqualMassCanonRules;
    If[TrueQ[expr === 0], Continue[]];
    exPN = ctExtractPropsAndNum[expr, ctMomRules1L];
    If[!TrueQ[exPN["ok"]], ctFail["Expected propagators in 1L boson graph " <> ToString[idx]]];
    Do[
      props = tPN["props"];
      poly = ctProjectBosonT[tPN["num"], ctMomRules1L, dsHead, fvHead];
      poly = Expand[poly /. ctBFMCouplingRules /. ctCleanIndicesAndCKM];
      red = ctReduce1Loop2PtExpr[poly, props];
      bareSum += red;
    , {tPN, exPN["terms"]}];
  , {idx, Length[bareAmps]}];
  <|"bare_reduced" -> ctCollect1LMasters[bareSum], "ct1_transverse" -> ctProj, "bare_count" -> Length[bareAmps]|>
];

ctBuild1LoopScalar[fIn_, fOut_, xiVal_] := Module[
  {gRules = ctMakeGaugeRules[xiVal], bareF, ctF, bareFA, ctFA, bareAmps, ctAmps, ctProj, bareSum = 0, expr, exPN, props, poly},
  bareF = FeynArts`InsertFields[ctTop1L2Pt, {fIn} -> {fOut}];
  ctF = FeynArts`InsertFields[ctTop1LCT2Pt, {fIn} -> {fOut}];
  bareFA = FeynArts`CreateFeynAmp[bareF, FeynArts`Truncated -> True, FeynArts`GaugeRules -> gRules];
  ctFA = FeynArts`CreateFeynAmp[ctF, FeynArts`Truncated -> True, FeynArts`GaugeRules -> gRules];
  bareAmps = ctExtractAmps[bareFA];
  ctAmps = ctExtractAmps[ctFA];

  ctProj = Total[(ctProjectScalar[(# /. ctFAMassToLower /. ctZeroLightQuarksRules) /. ctEqualMassCanonRules, ctMomRules1L] &) /@ ctAmps];
  ctProj = Together[ctProj /. ctBFMCouplingRules /. ctCleanIndicesAndCKM];

  Do[
    expr = ((bareAmps[[idx]] /. ctFAMassToLower) /. ctZeroLightQuarksRules) /. ctEqualMassCanonRules;
    If[TrueQ[expr === 0], Continue[]];
    exPN = ctExtractPropsAndNum[expr, ctMomRules1L];
    If[!TrueQ[exPN["ok"]], ctFail["Expected propagators in 1L scalar graph " <> ToString[idx]]];
    Do[
      props = tPN["props"];
      poly = Expand[ctProjectScalar[tPN["num"], ctMomRules1L] /. ctBFMCouplingRules /. ctCleanIndicesAndCKM];
      bareSum += ctReduce1Loop2PtExpr[poly, props];
    , {tPN, exPN["terms"]}];
  , {idx, Length[bareAmps]}];
  <|"bare_reduced" -> ctCollect1LMasters[bareSum], "ct1_scalar" -> ctProj, "bare_count" -> Length[bareAmps]|>
];

ctBuild1LoopTadpole[xiVal_] := Module[
  {gRules = ctMakeGaugeRules[xiVal], bareF, ctF, bareFA, ctFA, bareAmps, ctAmps, ctVal, bareSum = 0, expr, exPN, props, poly},
  bareF = FeynArts`InsertFields[ctTop1L1Pt, {FeynArts`S[10]} -> {}];
  ctF = FeynArts`InsertFields[ctTop1LCT1Pt, {FeynArts`S[10]} -> {}];
  bareFA = FeynArts`CreateFeynAmp[bareF, FeynArts`Truncated -> True, FeynArts`GaugeRules -> gRules];
  ctFA = FeynArts`CreateFeynAmp[ctF, FeynArts`Truncated -> True, FeynArts`GaugeRules -> gRules];
  bareAmps = ctExtractAmps[bareFA];
  ctAmps = ctExtractAmps[ctFA];

  ctVal = Together[Total[(ctProjectScalar[(# /. ctFAMassToLower /. ctZeroLightQuarksRules) /. ctEqualMassCanonRules, ctMomRules1L] &) /@ ctAmps] /.
    ctBFMCouplingRules /. ctCleanIndicesAndCKM];

  Do[
    expr = ((bareAmps[[idx]] /. ctFAMassToLower) /. ctZeroLightQuarksRules) /. ctEqualMassCanonRules;
    If[TrueQ[expr === 0], Continue[]];
    exPN = ctExtractPropsAndNum[expr, ctMomRules1L];
    If[!TrueQ[exPN["ok"]], ctFail["Expected propagators in 1L tadpole graph " <> ToString[idx]]];
    Do[
      props = tPN["props"];
      poly = Expand[ctProjectScalar[tPN["num"], ctMomRules1L] /. ctBFMCouplingRules /. ctCleanIndicesAndCKM];
      bareSum += ctReduce1Loop1PtExpr[poly, props];
    , {tPN, exPN["terms"]}];
  , {idx, Length[bareAmps]}];
  <|"bare_reduced" -> ctCollect1LMasters[bareSum], "ct1_tadpole" -> ctVal, "bare_count" -> Length[bareAmps]|>
];

ctBuild1LoopFermion[field_, fMassSym_, zeroExternalMassQ_, xiVal_] := Module[
  {gRules = ctMakeGaugeRules[xiVal], bareF, ctF, bareFA, ctFA, bareAmps, ctAmps,
   chainHead, ncHead, cpHead, dsHead, zeroRules, project4, ctComps, bareSums = {0, 0, 0, 0},
   expr, exPN, props, comps},
  bareF = FeynArts`InsertFields[ctTop1L2Pt, {field} -> {field}];
  ctF = FeynArts`InsertFields[ctTop1LCT2Pt, {field} -> {field}];
  bareFA = FeynArts`CreateFeynAmp[bareF, FeynArts`GaugeRules -> gRules];
  ctFA = FeynArts`CreateFeynAmp[ctF, FeynArts`GaugeRules -> gRules];
  bareAmps = ctExtractAmps[bareFA];
  ctAmps = ctExtractAmps[ctFA];

  zeroRules = Join[
    Select[ctZeroLightQuarksRules, First[#] =!= fMassSym &],
    If[TrueQ[zeroExternalMassQ], {fMassSym -> 0}, {}]
  ];
  chainHead = Head[First@Cases[Join[ctAmps, bareAmps], z_ /; ctHead[z, "FermionChain"], Infinity]];
  ncHead = Head[First[List @@ First@Cases[Join[ctAmps, bareAmps], z_ /; ctHead[z, "FermionChain"], Infinity]]];
  cpHead = Head[First@Cases[Join[ctAmps, bareAmps], z_ /; ctHead[z, "ChiralityProjector"], Infinity]];
  dsHead = Head[First@Cases[Join[bareAmps, ctAmps], z_ /; ctHead[z, "DiracSlash"], Infinity]];

  project4[amp_] := Module[{base, kernels},
    If[TrueQ[amp === 0], Return[{0, 0, 0, 0}]];
    base = ctEvalSumsAndColour[((amp /. ctFAMassToLower) /. zeroRules) /. ctEqualMassCanonRules] /. ctMomRules1L;
    kernels = {
      {ncHead[dsHead[ctKExt], cpHead[1]], 2*ctS},
      {ncHead[dsHead[ctKExt], cpHead[-1]], 2*ctS},
      {ncHead[cpHead[-1]], 2},
      {ncHead[cpHead[1]], 2}
    };
    Table[
      Module[{y},
        y = base /. (c_ /; ctHead[c, "FermionChain"]) :>
          FeynArts`MatrixTrace[k[[1]], Sequence @@ (List @@ c)[[2 ;; -2]]];
        y = ctFinishLorentz[y];
        Expand[(y /. ctBFMCouplingRules /. ctCleanIndicesAndCKM) / k[[2]]]
      ],
      {k, kernels}]
  ];

  ctComps = Together[Total[project4 /@ ctAmps]];
  Do[
    expr = ((bareAmps[[idx]] /. ctFAMassToLower) /. zeroRules) /. ctEqualMassCanonRules;
    If[TrueQ[expr === 0], Continue[]];
    exPN = ctExtractPropsAndNum[expr, ctMomRules1L];
    If[!TrueQ[exPN["ok"]], ctFail["Expected propagators in 1L fermion graph " <> ToString[idx]]];
    Do[
      props = tPN["props"];
      comps = project4[tPN["num"]];
      bareSums += (ctReduce1Loop2PtExpr[#, props] &) /@ comps;
    , {tPN, exPN["terms"]}];
  , {idx, Length[bareAmps]}];
  <|"bare_components" -> ctCollect1LMasters /@ bareSums, "ct1_components" -> ctComps, "bare_count" -> Length[bareAmps]|>
];

(* Helper to find symbol inside an expression by name pattern (locks against exact SMbgfQCD_CMS_2Loop naming) *)
ctFindSym[expr_, candidates_List] := SelectFirst[
  DeleteDuplicates[Cases[expr, s_Symbol, {0, Infinity}]],
  MemberQ[candidates, SymbolName[#]] &,
  None
];

(* --- Section 8: Execute for each requested xi_Q and solve 1L & 2L PRTS+CMS Counterterms --- *)
ctFermionSpecs = <|
  "e"   -> <|"field" -> FeynArts`F[2, {1}], "type" -> 2, "gen" -> 1, "mass" -> Global`me, "zero_ext" -> True|>,
  "mu"  -> <|"field" -> FeynArts`F[2, {2}], "type" -> 2, "gen" -> 2, "mass" -> Global`mm, "zero_ext" -> False|>,
  "tau" -> <|"field" -> FeynArts`F[2, {3}], "type" -> 2, "gen" -> 3, "mass" -> Global`ml, "zero_ext" -> False|>,
  "u"   -> <|"field" -> FeynArts`F[3, {1, 1}], "type" -> 3, "gen" -> 1, "mass" -> Global`mu, "zero_ext" -> (!ctRetainLightQuarks)|>,
  "c"   -> <|"field" -> FeynArts`F[3, {2, 1}], "type" -> 3, "gen" -> 2, "mass" -> Global`mc, "zero_ext" -> (!ctRetainLightQuarks)|>,
  "t"   -> <|"field" -> FeynArts`F[3, {3, 1}], "type" -> 3, "gen" -> 3, "mass" -> Global`mt, "zero_ext" -> False|>,
  "d"   -> <|"field" -> FeynArts`F[4, {1, 1}], "type" -> 4, "gen" -> 1, "mass" -> Global`md, "zero_ext" -> (!ctRetainLightQuarks)|>,
  "s"   -> <|"field" -> FeynArts`F[4, {2, 1}], "type" -> 4, "gen" -> 2, "mass" -> Global`ms, "zero_ext" -> (!ctRetainLightQuarks)|>,
  "b"   -> <|"field" -> FeynArts`F[4, {3, 1}], "type" -> 4, "gen" -> 3, "mass" -> Global`mb, "zero_ext" -> False|>
|>;
(* Always compute all 6 quarks + requested leptons so 1L x 1LCT has every internal quark CT *)
ctEvalFermionTokens = DeleteDuplicates[Join[ctFermionTokens, {"e", "u", "d", "c", "s", "b", "t"}]];

ctAllResultsByXi = <||>;
ctRawByXi = <||>;

Do[
  Module[
    {xiVal = ctParseExact[xiStr], wpEval = ctWP + 15,
     spuriousChecks = <||>, ct1Map = <||>, ct2Map = <||>,
     tad1, ww1, zz1, aa1, az1, hh1,
     dT1Sym, cDT1, dT1Val,
     cMW1, cMZ1, cAA1, cMH1, cZH1, cWWKin1, cZZKin1, cAZKin1,
     wwOS, zzOS, aaOS, azOS0, azOSZ, hhOS,
     dMWsq1Val, dMZsq1Val, dZe1Val, de1Val, dMHsq1Val, dZHOS1Val, dZH1Val,
     cw2N, sw2N, cwN, swN, mw2N, mz2N,
     dCWsq1Val, dSWsq1Val, dSW1Val, dCW1Val, dZAA1Val, dZZA1Val, dZAZ1Val, dZZZ1Val, dZW1Val,
     dWFZ1Val, dWFW1Val, dWFH1Val, dWFAZ1Val,
     abissRuleList = {}, illegalCMS = False, rulesOutPath},

    (* 8A. 1-Loop Higgs Tadpole dT1 *)
    tad1 = ctBuild1LoopTadpole[xiVal];
    dT1Sym = ctFindSym[tad1["ct1_tadpole"], {"dT1", "dt1", "dTH1", "dTh1"}];
    cDT1 = If[dT1Sym =!= None, ctLockNorm[Coefficient[tad1["ct1_tadpole"], dT1Sym], wpEval], 1];
    dT1Val = Expand[-ctEval1LoopNumeric[tad1["bare_reduced"], wpEval] / cDT1];
    ct1Map["dT1"] = dT1Val;
    ct1Map["dTH1"] = dT1Val;

    (* 8B. 1-Loop Boson Self-Energies (WW, ZZ, AA, AZ, HH) with LiteRed Frobenius/Taylor On-Shell Expansion *)
    ww1 = ctBuild1LoopBoson[FeynArts`V[30], FeynArts`V[30], xiVal];
    zz1 = ctBuild1LoopBoson[FeynArts`V[20], FeynArts`V[20], xiVal];
    aa1 = ctBuild1LoopBoson[FeynArts`V[10], FeynArts`V[10], xiVal];
    az1 = ctBuild1LoopBoson[FeynArts`V[10], FeynArts`V[20], xiVal];
    hh1 = ctBuild1LoopScalar[FeynArts`S[10], FeynArts`S[10], xiVal];

    (* Verify zero illegal Re/Im/Conjugate in model CT1 entries & zero leftover GaugeXi or fake Sqrt[xi_Q]*mh *)
    illegalCMS = !FreeQ[{tad1["ct1_tadpole"], ww1["ct1_transverse"], zz1["ct1_transverse"],
                         aa1["ct1_transverse"], az1["ct1_transverse"], hh1["ct1_scalar"]},
                        Re | Im | Conjugate];
    ctCheck["xi_" <> xiStr <> "_clean_gauge_xi_substitution",
      FreeQ[{tad1["bare_reduced"], ww1["bare_reduced"], zz1["bare_reduced"], aa1["bare_reduced"], az1["bare_reduced"], hh1["bare_reduced"]},
        z_ /; ctHead[z, "GaugeXi"]] &&
      (TrueQ[xiVal === 1] || FreeQ[{tad1["bare_reduced"], ww1["bare_reduced"], zz1["bare_reduced"], hh1["bare_reduced"]},
        Sqrt[xiVal] * Global`mh | Power[xiVal, 1/2] * Global`mh])
    ];

    (* Lock CT1 normalization directly against SMbgfQCD_CMS_2Loop.mod *)
    Module[{sMW = ctFindSym[ww1["ct1_transverse"], {"dMWsq1", "dMW21", "dmuWsq1"}],
            sMZ = ctFindSym[zz1["ct1_transverse"], {"dMZsq1", "dMZ21", "dmuZsq1"}],
            sMH = ctFindSym[hh1["ct1_scalar"], {"dMHsq1", "dMH21", "dmuHsq1"}],
            sZH = ctFindSym[hh1["ct1_scalar"], {"dZH1", "dZHH1"}],
            sZW = ctFindSym[ww1["ct1_transverse"], {"dZW1", "dZWW1"}],
            sZZZ = ctFindSym[zz1["ct1_transverse"], {"dZZZ1"}],
            sZAZ = ctFindSym[az1["ct1_transverse"], {"dZAZ1"}],
            sZE = ctFindSym[aa1["ct1_transverse"], {"dZe1", "de1", "dZAA1"}],
            wwCTAtM, zzCTAtM, hhCTAtM, dTInWW, dTInZZ, dTInHH},
      If[sMW === None || sMZ === None || sZE === None,
        ctFail["Failed to lock 1L boson CT symbols in SMbgfQCD_CMS_2Loop.mod: " <>
          ToString[{ww1["ct1_transverse"], zz1["ct1_transverse"], aa1["ct1_transverse"]}, InputForm]]
      ];
      wwCTAtM = Simplify[ww1["ct1_transverse"] /. ctS -> Global`mw^2];
      zzCTAtM = Simplify[zz1["ct1_transverse"] /. ctS -> Global`mz^2];
      hhCTAtM = Simplify[hh1["ct1_scalar"] /. ctS -> Global`mh^2];

      cMW1 = ctLockNorm[Coefficient[wwCTAtM, sMW], wpEval];
      cMZ1 = ctLockNorm[Coefficient[zzCTAtM, sMZ], wpEval];
      cMH1 = If[sMH =!= None, ctLockNorm[Coefficient[hhCTAtM, sMH], wpEval], -I];
      cZH1 = If[sZH =!= None, ctLockNorm[Coefficient[D[hh1["ct1_scalar"], ctS], sZH], wpEval], I];
      cWWKin1 = If[sZW =!= None, ctLockNorm[Coefficient[D[ww1["ct1_transverse"], ctS], sZW], wpEval], -I];
      cZZKin1 = If[sZZZ =!= None, ctLockNorm[Coefficient[D[zz1["ct1_transverse"], ctS], sZZZ], wpEval], -I];
      cAZKin1 = If[sZAZ =!= None, ctLockNorm[Coefficient[D[az1["ct1_transverse"], ctS], sZAZ], wpEval], -I/2];
      cAA1 = ctLockNorm[Which[
        SymbolName[sZE] === "dZe1", Coefficient[D[aa1["ct1_transverse"], ctS], sZE],
        SymbolName[sZE] === "de1", Coefficient[D[aa1["ct1_transverse"], ctS], sZE] * Global`EL,
        SymbolName[sZE] === "dZAA1", -2 * Coefficient[D[aa1["ct1_transverse"], ctS], sZE],
        True, -2*I
      ], wpEval];

      (* Check if SMbgfQCD_CMS_2Loop embeds explicit dT1 shifts inside V-V / H-H CT1 *)
      dTInWW = If[dT1Sym =!= None, Simplify[Coefficient[wwCTAtM, dT1Sym]], 0];
      dTInZZ = If[dT1Sym =!= None, Simplify[Coefficient[zzCTAtM, dT1Sym]], 0];
      dTInHH = If[dT1Sym =!= None, Simplify[Coefficient[hhCTAtM, dT1Sym]], 0];

      (* On-shell LiteRed Frobenius/Taylor expansion for WW(mw^2), ZZ(mz^2), AA'(0), AZ(0), AZ(mz^2), HH(mh^2) *)
      wwOS = ctExpand1LoopOnShell[ww1["bare_reduced"], Global`mw^2, True, 3];
      zzOS = ctExpand1LoopOnShell[zz1["bare_reduced"], Global`mz^2, True, 3];
      aaOS = ctExpand1LoopOnShell[aa1["bare_reduced"], 0, True, 3];
      azOS0 = ctExpand1LoopOnShell[az1["bare_reduced"], 0, False, 2];
      azOSZ = ctExpand1LoopOnShell[az1["bare_reduced"], Global`mz^2, False, 2];
      hhOS = ctExpand1LoopOnShell[hh1["bare_reduced"], Global`mh^2, True, 3];

      spuriousChecks["1L_WW_at_muW2"] = wwOS["spurious_poles_zero"];
      spuriousChecks["1L_ZZ_at_muZ2"] = zzOS["spurious_poles_zero"];
      spuriousChecks["1L_AA_at_0"] = aaOS["spurious_poles_zero"] && (ctCollect1LMasters[aaOS["val"] /. ctEWSymRules] === 0);
      spuriousChecks["1L_AZ_at_0"] = azOS0["spurious_poles_zero"] && (ctCollect1LMasters[azOS0["val"] /. ctEWSymRules] === 0);
      spuriousChecks["1L_AZ_at_muZ2"] = azOSZ["spurious_poles_zero"];
      spuriousChecks["1L_HH_at_muH2"] = hhOS["spurious_poles_zero"];

      dMWsq1Val = Expand[-(ctEval1LoopNumeric[wwOS["val"], wpEval] +
        If[dTInWW =!= 0, Expand[N[(dTInWW /. Normal[ctMassNumAssoc]), wpEval] * dT1Val], 0]) / cMW1];
      dMZsq1Val = Expand[-(ctEval1LoopNumeric[zzOS["val"], wpEval] +
        If[dTInZZ =!= 0, Expand[N[(dTInZZ /. Normal[ctMassNumAssoc]), wpEval] * dT1Val], 0]) / cMZ1];
      dZe1Val = Expand[-ctEval1LoopNumeric[aaOS["deriv"], wpEval] / cAA1];
      de1Val = Expand[Global`EL * dZe1Val];
      dMHsq1Val = Expand[-(ctEval1LoopNumeric[hhOS["val"], wpEval] +
        If[dTInHH =!= 0, Expand[N[(dTInHH /. Normal[ctMassNumAssoc]), wpEval] * dT1Val], 0]) / cMH1];
      dZHOS1Val = Expand[-ctEval1LoopNumeric[hhOS["deriv"], wpEval] / cZH1];
    ];

    (* Exact CMS derived 1L weak angle & BFM background boson/scalar doublet CTs
       Official FeynArts SMbgf convention (W^3 = c_W Z - s_W A):
         dZAZ1 = +2 dCWsq1 / (cw sw) = -2 dSWsq1 / (cw sw)
         dZH1  = dZW1 + dMWsq1 / mw^2  (exact BGF doublet Z_Phi = Z_W * mw0^2 / mw^2!) *)
    mw2N = ctMassNumAssoc[Global`mw]^2;
    mz2N = ctMassNumAssoc[Global`mz]^2;
    cw2N = ctMassNumAssoc[Global`cw2];
    sw2N = ctMassNumAssoc[Global`sw2];
    cwN = ctMassNumAssoc[Global`cw];
    swN = ctMassNumAssoc[Global`sw];

    dCWsq1Val = Expand[cw2N * (dMWsq1Val / mw2N - dMZsq1Val / mz2N)];
    dSWsq1Val = Expand[-dCWsq1Val];
    dSW1Val = Expand[dSWsq1Val / (2*swN)];
    dCW1Val = Expand[dCWsq1Val / (2*cwN)];
    dZAA1Val = Expand[-2 * dZe1Val];
    dZZA1Val = 0;
    dZAZ1Val = Expand[2 * dCWsq1Val / (cwN * swN)];
    dZZZ1Val = Expand[-2 * dZe1Val + ((cw2N - sw2N)/(cw2N * sw2N)) * dSWsq1Val];
    dZW1Val = Expand[-2 * dZe1Val + dSWsq1Val / sw2N];
    dZH1Val = Expand[dZW1Val + dMWsq1Val / mw2N];

    (* Finite on-shell LSZ external-boson wave-function factors (needed for external Z, H, W legs in BFM!) *)
    dWFW1Val = Expand[-ctEval1LoopNumeric[wwOS["deriv"], wpEval] / cWWKin1 - dZW1Val];
    dWFZ1Val = Expand[-ctEval1LoopNumeric[zzOS["deriv"], wpEval] / cZZKin1 - dZZZ1Val];
    dWFH1Val = Expand[dZHOS1Val - dZH1Val];
    dWFAZ1Val = Expand[-ctEval1LoopNumeric[azOSZ["val"], wpEval] / (cAZKin1 * mz2N) - dZAZ1Val];

    ct1Map["dZe1"] = dZe1Val; ct1Map["de1"] = de1Val;
    ct1Map["dSW1"] = dSW1Val; ct1Map["dSWsq1"] = dSWsq1Val;
    ct1Map["dCW1"] = dCW1Val; ct1Map["dCWsq1"] = dCWsq1Val;
    ct1Map["dMWsq1"] = dMWsq1Val; ct1Map["dMZsq1"] = dMZsq1Val;
    ct1Map["dMHsq1"] = dMHsq1Val; ct1Map["dZH1"] = dZH1Val;
    ct1Map["dZH_OS1"] = dZHOS1Val;
    ct1Map["dZAA1"] = dZAA1Val; ct1Map["dZZA1"] = dZZA1Val;
    ct1Map["dZAZ1"] = dZAZ1Val; ct1Map["dZZZ1"] = dZZZ1Val;
    ct1Map["dZW1"] = dZW1Val; ct1Map["dZWW1"] = dZW1Val;
    ct1Map["dWFZ1"] = dWFZ1Val; ct1Map["dWFW1"] = dWFW1Val;
    ct1Map["dWFH1"] = dWFH1Val; ct1Map["dWFAZ1"] = dWFAZ1Val;

    abissRuleList = Join[abissRuleList, {
      Global`dT1 -> dT1Val, Global`dTH1 -> dT1Val,
      Global`dZe1 -> dZe1Val, Global`de1 -> de1Val,
      Global`dSW1 -> dSW1Val, Global`dSWsq1 -> dSWsq1Val,
      Global`dCW1 -> dCW1Val, Global`dCWsq1 -> dCWsq1Val,
      Global`dMWsq1 -> dMWsq1Val, Global`dMZsq1 -> dMZsq1Val,
      Global`dMHsq1 -> dMHsq1Val,
      Global`dZH1 -> dZH1Val, Global`dZchi1 -> dZH1Val, Global`dZphi1 -> dZH1Val,
      Global`dZHOS1 -> dZHOS1Val,
      Global`dZAA1 -> dZAA1Val, Global`dZZA1 -> dZZA1Val,
      Global`dZAZ1 -> dZAZ1Val, Global`dZZZ1 -> dZZZ1Val,
      Global`dZW1 -> dZW1Val, Global`dZWW1 -> dZW1Val,
      Global`dWFZ1 -> dWFZ1Val, Global`dWFW1 -> dWFW1Val,
      Global`dWFH1 -> dWFH1Val, Global`dWFAZ1 -> dWFAZ1Val,
      Global`dCKM1[_, _] -> 0, Global`dCKMC1[_, _] -> 0
    }];

    (* 8C. 1-Loop Fermion On-Shell Mass & Chiral Field CTs (all 6 quarks + requested leptons) *)
    Do[
      If[KeyExistsQ[ctFermionSpecs, fTok],
        Module[{spec = ctFermionSpecs[fTok], f1, fTyp, fGen, mSym, mSymEff, zeroExt,
                cVL, cVR, cSL, expComps, vL, vR, sL, sR, dvL, dvR, dsL, dsR,
                mVal, dMf1Val, dZfL1Val, dZfR1Val},
          fTyp = spec["type"]; fGen = spec["gen"]; mSym = spec["mass"]; zeroExt = spec["zero_ext"];
          mSymEff = mSym /. ctEqualMassCanonRules;
          f1 = ctBuild1LoopFermion[spec["field"], mSym, zeroExt, xiVal];
          cVL = ctLockNorm[Coefficient[f1["ct1_components"][[1]], Global`dZfL1[fTyp, fGen, fGen]], wpEval];
          cVR = ctLockNorm[Coefficient[f1["ct1_components"][[2]], Global`dZfR1[fTyp, fGen, fGen]], wpEval];
          If[cVL === 0, cVL = I];
          If[cVR === 0, cVR = I];

          If[zeroExt,
            expComps = {
              ctExpand1LoopOnShell[f1["bare_components"][[1]], 0, False, 2],
              ctExpand1LoopOnShell[f1["bare_components"][[2]], 0, False, 2]
            };
            spuriousChecks["1L_fermion_" <> fTok <> "_at_0"] =
              expComps[[1]]["spurious_poles_zero"] && expComps[[2]]["spurious_poles_zero"];
            dZfL1Val = Expand[-ctEval1LoopNumeric[expComps[[1]]["val"], wpEval] / cVL];
            dZfR1Val = Expand[-ctEval1LoopNumeric[expComps[[2]]["val"], wpEval] / cVR];
            ct1Map["dZfL1_" <> fTok] = dZfL1Val;
            ct1Map["dZfR1_" <> fTok] = dZfR1Val;
            abissRuleList = Join[abissRuleList, {
              Global`dMf1[fTyp, fGen] -> 0,
              Global`dZfL1[fTyp, fGen, fGen] -> dZfL1Val,
              Global`dZfR1[fTyp, fGen, fGen] -> dZfR1Val
            }];
            ,
            cSL = ctLockNorm[Coefficient[f1["ct1_components"][[3]], Global`dMf1[fTyp, fGen]], wpEval];
            If[cSL === 0, cSL = -I];
            expComps = Table[ctExpand1LoopOnShell[f1["bare_components"][[k]], mSymEff^2, True, 3], {k, 4}];
            spuriousChecks["1L_fermion_" <> fTok <> "_at_mf2"] =
              AllTrue[expComps, TrueQ[#["spurious_poles_zero"]] &];
            vL = Expand[ctEval1LoopNumeric[expComps[[1]]["val"], wpEval] / cVL];
            vR = Expand[ctEval1LoopNumeric[expComps[[2]]["val"], wpEval] / cVR];
            sL = Expand[ctEval1LoopNumeric[expComps[[3]]["val"], wpEval] / cSL];
            sR = Expand[ctEval1LoopNumeric[expComps[[4]]["val"], wpEval] / cSL];
            dvL = Expand[ctEval1LoopNumeric[expComps[[1]]["deriv"], wpEval] / cVL];
            dvR = Expand[ctEval1LoopNumeric[expComps[[2]]["deriv"], wpEval] / cVR];
            dsL = Expand[ctEval1LoopNumeric[expComps[[3]]["deriv"], wpEval] / cSL];
            dsR = Expand[ctEval1LoopNumeric[expComps[[4]]["deriv"], wpEval] / cSL];
            mVal = ctMassNumAssoc[mSym];
            dMf1Val = Expand[(mVal/2)*(vL + vR) - (1/2)*(sL + sR)];
            Module[{zSumHalf, zDiffHalf},
              zSumHalf = Expand[-(vL + vR)/2 - mVal^2*(dvL + dvR) + mVal*(dsL + dsR)];
              zDiffHalf = Expand[-(vL - vR)/2 + (sR - sL)/(2*mVal)];
              dZfL1Val = Expand[zSumHalf + zDiffHalf];
              dZfR1Val = Expand[zSumHalf - zDiffHalf];
            ];
            ct1Map["dMf1_" <> fTok] = dMf1Val;
            ct1Map["dZfL1_" <> fTok] = dZfL1Val;
            ct1Map["dZfR1_" <> fTok] = dZfR1Val;
            abissRuleList = Join[abissRuleList, {
              Global`dMf1[fTyp, fGen] -> dMf1Val,
              Global`dZfL1[fTyp, fGen, fGen] -> dZfL1Val,
              Global`dZfR1[fTyp, fGen, fGen] -> dZfR1Val
            }, If[fTyp == 3 || fTyp == 4, {
              Global`dMf1EW[fTyp, fGen] -> Expand[Coefficient[dMf1Val, Global`GS, 0]],
              Global`dMf1QCD[fTyp, fGen] -> Expand[Coefficient[dMf1Val, Global`GS, 2] * Global`GS^2],
              Global`dZfL1EW[fTyp, fGen, fGen] -> Expand[Coefficient[dZfL1Val, Global`GS, 0]],
              Global`dZfL1QCD[fTyp, fGen, fGen] -> Expand[Coefficient[dZfL1Val, Global`GS, 2] * Global`GS^2],
              Global`dZfR1EW[fTyp, fGen, fGen] -> Expand[Coefficient[dZfR1Val, Global`GS, 0]],
              Global`dZfR1QCD[fTyp, fGen, fGen] -> Expand[Coefficient[dZfR1Val, Global`GS, 2] * Global`GS^2]
            }, {}]];
          ]
        ]
      ],
      {fTok, ctEvalFermionTokens}
    ];

    (* 8D. 2-Loop Mixed O(alpha * alpha_s) Boson & Heavy-Quark Counterterms (via Hybrid LiteRed2 + Kira 3 + AMFlow2) *)
    If[MemberQ[ctOrders, "2L_MIXED_EW_QCD"],
      If[!AssociationQ[ctLRRedCache], ctLRRedCache = <||>];
      Module[
        {top2LBareRaw, top2LCTRaw, top2LBare, top1Lx1LCT, topTreeCT2,
         top2LTadBareRaw, top2LTadCTRaw, top2LTadBare, top2LTadMix, top2LTadTreeCT2,
         gRules = ctMakeGaugeRules[xiVal],
         reduce2LDiagram, eval2LFamilyBatch, eval2LChannel,
         ww2Res, zz2Res, aa2Res, az2Res0, az2ResZ, hh2Res,
         dT2Sym, cDT2, dT2Val,
         cMW2, cMZ2, cAA2, cMH2, cZH2, cWWKin2, cZZKin2, cAZKin2,
         dMWsq2Val, dMZsq2Val, dZe2Val, de2Val, dMHsq2Val, dZHOS2Val, dZH2Val,
         dCWsq2Val, dSWsq2Val, dSW2Val, dCW2Val, dZAA2Val, dZZA2Val, dZAZ2Val, dZZZ2Val, dZW2Val,
         dWFZ2Val, dWFW2Val, dWFH2Val, dWFAZ2Val,
         qcd1Rules, ew1Rules, ctZeroNonQCDCT1Rules, ctZeroNonEWCT1Rules, zeroPureQCDGluonCTs},

        (* Version-independent exact 1PI filtering via graph bridge test ctIs1PIQ *)
        top2LBareRaw = FeynArts`CreateTopologies[2, 1 -> 1, FeynArts`ExcludeTopologies -> {FeynArts`Tadpoles}];
        top2LBare = Select[top2LBareRaw, ctIs1PIQ];
        top2LCTRaw = FeynArts`CreateCTTopologies[2, 1 -> 1, FeynArts`ExcludeTopologies -> {FeynArts`Tadpoles}];
        top1Lx1LCT = Select[top2LCTRaw, !FreeQ[#, FeynArts`Propagator[FeynArts`Loop[1]]] && FreeQ[#, FeynArts`Vertex[1, _]] && ctIs1PIQ[#] &];
        topTreeCT2 = Select[top2LCTRaw, FreeQ[#, FeynArts`Propagator[FeynArts`Loop[_]] | FeynArts`Propagator[FeynArts`Internal] | FeynArts`Vertex[1, _]] &];
        top2LTadBareRaw = FeynArts`CreateTopologies[2, 1 -> 0];
        top2LTadBare = Select[top2LTadBareRaw, ctIs1PIQ];
        top2LTadCTRaw = FeynArts`CreateCTTopologies[2, 1 -> 0];
        top2LTadMix = Select[top2LTadCTRaw, !FreeQ[#, FeynArts`Propagator[FeynArts`Loop[1]]] && ctIs1PIQ[#] &];
        top2LTadTreeCT2 = Select[top2LTadCTRaw, FreeQ[#, FeynArts`Propagator[FeynArts`Loop[_]] | FeynArts`Propagator[FeynArts`Internal]] &];

        (* Separate pure 1L QCD (O(GS^2)) and pure 1L EW (O(EL^2)) numeric CT1 rules AND purely symbolic zeroing
           filters so 1L x 1LCT diagrams remain 100% exact/symbolic until AFTER on-shell Frobenius expansion! *)
        zeroPureQCDGluonCTs = {
          Global`dZgs1 -> 0, Global`dZGG1 -> 0, Global`dZG1 -> 0, Global`dZghG1 -> 0
        };
        qcd1Rules = Join[
          abissRuleList /. (lhs_ -> rhs_) :> (lhs -> Expand[Coefficient[rhs, Global`GS, 2]*Global`GS^2]),
          zeroPureQCDGluonCTs
        ];
        ew1Rules = Join[
          abissRuleList /. (lhs_ -> rhs_) :> (lhs -> Expand[Coefficient[rhs, Global`GS, 0]]),
          zeroPureQCDGluonCTs
        ];
        ctZeroNonQCDCT1Rules = Select[qcd1Rules, TrueQ[Last[#] === 0] &];
        ctZeroNonEWCT1Rules = Select[ew1Rules, TrueQ[Last[#] === 0] &];

        (* Exact bilinear-first 2-loop momentum shift: maps each scalar product {q1^2, q2^2, q1.k, q2.k, q1.q2}
           independently BEFORE expanding arbitrary products/powers (fixes higher-power ctQ1sq^2 / ctQ1K^2)! *)
        ctApply2LoopMomShift[numPoly_, shiftRule_List, zeroKExtQ_:False] := Module[{q1s, q2s, kSym, mkSP, rules, res},
          If[TrueQ[numPoly === 0], Return[0]];
          q1s = Expand[ctQ1 /. shiftRule];
          q2s = Expand[ctQ2 /. shiftRule];
          kSym = If[TrueQ[zeroKExtQ], 0, ctKExt];
          mkSP[a_, b_] := Expand[a * b] /. {
            ctQ1^2 -> ctQ1sq, ctQ2^2 -> ctQ2sq, ctKExt^2 -> ctS,
            ctQ1*ctKExt -> ctQ1K, ctQ2*ctKExt -> ctQ2K, ctQ1*ctQ2 -> ctQ1Q2
          };
          rules = {
            ctQ1sq -> mkSP[q1s, q1s],
            ctQ2sq -> mkSP[q2s, q2s],
            ctQ1K  -> mkSP[q1s, kSym],
            ctQ2K  -> mkSP[q2s, kSym],
            ctQ1Q2 -> mkSP[q1s, q2s],
            ctKExt -> kSym
          };
          If[TrueQ[zeroKExtQ], AppendTo[rules, ctS -> 0]];
          res = Expand[numPoly /. rules];
          If[!FreeQ[res, ctQ1 | ctQ2 | ctKExt],
            ctFail["Residual unshifted momentum symbol in ctApply2LoopMomShift: " <>
              ToString[DeleteDuplicates[Cases[res, ctQ1 | ctQ2 | ctKExt, {0, Infinity}]], InputForm]]
          ];
          res
        ];

        (* Reduce a single 2-loop 2-point diagram to LiteRed2 canonical pattern basis (or accumulate raw j[...] for Kira 3) *)
        reduce2LDiagram[numPoly_, rawProps_List] := Module[
          {momList, shiftRule, shiftedProps, shiftedNum, pfTerms, totalByFam = <||>},
          If[TrueQ[numPoly === 0], Return[<||>]];
          momList = First /@ rawProps;
          shiftRule = ctFind2LoopShift[momList, False];
          shiftedProps = ({Expand[#[[1]] /. shiftRule], #[[2]]} &) /@ rawProps;
          shiftedNum = ctApply2LoopMomShift[numPoly, shiftRule, False];

          pfTerms = ctPartialFractionProps[shiftedProps];
          Do[
            Module[{pfC = term[[1]], plist = term[[2]], mVec = {0, 0, 0, 0, 0}, aVec = {0, 0, 0, 0, 0},
                    basis, famSym, jHead, d1, d2, d3, d4, d5, subP, dRules, exprJ = 0, redExpr},
              Do[
                Module[{v = {Coefficient[Expand[pr[[1]]], ctQ1], Coefficient[Expand[pr[[1]]], ctQ2], Coefficient[Expand[pr[[1]]], ctKExt]}, pos},
                  pos = FirstPosition[ctCanon5Vecs, v | (-v), None, {1}, Heads -> False];
                  If[pos === None, ctFail["Unmapped canonical 2L vector: " <> ToString[v, InputForm]]];
                  mVec[[pos[[1]]]] = pr[[2]];
                  aVec[[pos[[1]]]] += 1;
                ],
                {pr, plist}
              ];
              basis = ctEnsureLiteRed2LoopBasis[mVec];
              famSym = basis["fam"]; jHead = basis["j_head"];
              subP = Expand[shiftedNum /. {
                ctQ1sq -> d1 + mVec[[1]]^2,
                ctQ2sq -> d2 + mVec[[2]]^2,
                ctQ1K  -> (d1 - d3 + ctS + mVec[[1]]^2 - mVec[[3]]^2)/2,
                ctQ2K  -> (d2 - d4 + ctS + mVec[[2]]^2 - mVec[[4]]^2)/2,
                ctQ1Q2 -> (d1 + d2 - d5 + mVec[[1]]^2 + mVec[[2]]^2 - mVec[[5]]^2)/2
              }];
              If[!PolynomialQ[subP, {d1, d2, d3, d4, d5}] || !FreeQ[subP, ctQ1 | ctQ2 | ctKExt | ctQ1sq | ctQ2sq | ctQ1K | ctQ2K | ctQ1Q2],
                ctFail["Non-polynomial 2L numerator after D1..D5 substitution"]
              ];
              dRules = CoefficientRules[subP, {d1, d2, d3, d4, d5}];

              If[basis["mode"] === "litered",
                Module[{patFam = basis["pat_fam"], patKey = basis["pat_key"], patToPhys = basis["pat_to_phys"],
                        ibpRed = basis["ibp_reduce"], lrDim = basis["lr_dim"], lrS = basis["lr_s"],
                        jInts, redRules},
                  Do[
                    Module[{pw = First[dr], cc = Last[dr]},
                      exprJ += cc * jHead[patFam, Sequence @@ (aVec - pw)]
                    ],
                    {dr, dRules}
                  ];
                  jInts = DeleteDuplicates[Cases[exprJ, jHead[patFam, __], {0, Infinity}]];
                  redRules = Table[
                    Module[{idxT = Rest[List @@ ji], cKey, patRed},
                      cKey = {patKey, idxT};
                      If[KeyExistsQ[ctLRRedCache, cKey],
                        patRed = ctLRRedCache[cKey],
                        patRed = ibpRed[ji] /. {lrDim -> Global`d, lrS -> ctS};
                        ctLRRedCache[cKey] = patRed;
                      ];
                      ji -> ((patRed /. patFam -> famSym) /. patToPhys)
                    ],
                    {ji, jInts}
                  ];
                  redExpr = exprJ /. redRules;
                  totalByFam[basis["key"]] = Lookup[totalByFam, basis["key"], 0] + pfC * redExpr;
                ],
                (* Kira 3 mode: accumulate unreduced physical j[famSym, ...] across diagrams for ONE batched Kira solve! *)
                Do[
                  Module[{pw = First[dr], cc = Last[dr]},
                    exprJ += cc * jHead[famSym, Sequence @@ (aVec - pw)]
                  ],
                  {dr, dRules}
                ];
                totalByFam[basis["key"]] = Lookup[totalByFam, basis["key"], 0] + pfC * exprJ;
              ]
            ],
            {term, pfTerms}
          ];
          totalByFam
        ];

        (* Evaluate a list of 2L family expressions (1 component for bosons/scalars; 4 Dirac components for heavy quarks):
           runs Kira 3 DE once if mode==="kira", substitutes exact rational masses before Frobenius expansion, proves
           spurious poles == 0 algebraically over Q[i], and evaluates all unique masters in ONE batched AMFlow2 call! *)
        eval2LFamilyBatch[fKey_String, fExprList_List, s0Exact_, s0Tag_String, needDerivQ_] := Module[
          {nComp = Length[fExprList], basis = ct2LoopBasisCache[fKey], jHead, redList, mis, deMat,
           spOK = True, regRes = None, v0List, v1List, indM, mBatch, mRules, vals, derivs},
          If[AllTrue[fExprList, TrueQ[# === 0] &],
            Return[<|
              "vals" -> ConstantArray[0, nComp],
              "derivs" -> ConstantArray[0, nComp],
              "spurious_poles_zero" -> True
            |>]
          ];
          jHead = basis["j_head"];
          If[basis["mode"] === "kira",
            Module[{kRes = ctReduceAndBuildDEKira[basis, fExprList]},
              redList = kRes["reduced"];
              mis = kRes["mis"];
              deMat = kRes["de_matrix"];
            ],
            redList = fExprList;
            mis = basis["mis"];
            deMat = basis["de_matrix"];
          ];
          v0List = ConstantArray[0, nComp];
          v1List = ConstantArray[0, nComp];
          If[Length[mis] > 0,
            (* Fast exact regular-point evaluation (e.g. CMS complex muW2, muZ2, muH2 where A(s0) and
               all MI coefficients are holomorphic): f(s0) = c0(s0) + c(s0).M(s0) and
               f'(s0) = c0'(s0) + (c'(s0) + c(s0).A(s0)).M(s0) at full 110-digit eps-series precision!
               Falls back automatically to full symbolic ctFrobeniusTaylorExpand at ANY singular point! *)
            Module[{rM = Length[mis], regOK = False, deAtS0, c0List, cVecList, cp0List, cpVecList,
                    toNumEps, deNumMat, v0C0Num, v0VecNum, v1C0Num, v1VecNum, activeIdx, indMReg,
                    mBatchReg, mVecNum, valsReg, derivsReg},
              deAtS0 = Quiet[Check[(deMat /. ctExactMassSqRules) /. ctS -> s0Exact, $Failed]];
              If[deAtS0 =!= $Failed && FreeQ[deAtS0, ComplexInfinity | Indeterminate | DirectedInfinity | Overflow],
                c0List = ConstantArray[0, nComp];
                cVecList = ConstantArray[ConstantArray[0, rM], nComp];
                cp0List = ConstantArray[0, nComp];
                cpVecList = ConstantArray[ConstantArray[0, rM], nComp];
                regOK = True;
                Do[
                  If[!TrueQ[redList[[k]] === 0],
                    Module[{col = Collect[redList[[k]], mis], c0S, cVS, c0V, cVV, cp0V, cpVV},
                      c0S = col /. Thread[mis -> 0];
                      cVS = Table[Coefficient[col, mis[[ii]]], {ii, rM}];
                      c0V = Quiet[Check[(c0S /. ctExactMassSqRules) /. ctS -> s0Exact, $Failed]];
                      cVV = Quiet[Check[(cVS /. ctExactMassSqRules) /. ctS -> s0Exact, $Failed]];
                      If[c0V === $Failed || cVV === $Failed ||
                         !FreeQ[{c0V, cVV}, ComplexInfinity | Indeterminate | DirectedInfinity | Overflow],
                        regOK = False; Break[];
                      ];
                      c0List[[k]] = c0V;
                      cVecList[[k]] = cVV;
                      If[TrueQ[needDerivQ],
                        cp0V = Quiet[Check[(D[c0S, ctS] /. ctExactMassSqRules) /. ctS -> s0Exact, $Failed]];
                        cpVV = Quiet[Check[(D[cVS, ctS] /. ctExactMassSqRules) /. ctS -> s0Exact, $Failed]];
                        If[cp0V === $Failed || cpVV === $Failed ||
                           !FreeQ[{cp0V, cpVV}, ComplexInfinity | Indeterminate | DirectedInfinity | Overflow],
                          regOK = False; Break[];
                        ];
                        cp0List[[k]] = cp0V;
                        cpVecList[[k]] = cpVV;
                      ];
                    ]
                  ],
                  {k, nComp}
                ];
              ];
              If[regOK,
                toNumEps[ex_] := If[TrueQ[ex === 0], 0,
                  Chop[Expand[N[Normal[Series[
                    N[(ctCanonDimPowers[ex] /. {Global`d -> 4 - 2*Global`eps, Global`\[Mu] -> ctMuSub}) /. Normal[ctMassNumAssoc], wpEval + 20],
                    {Global`eps, 0, 4}]], wpEval]], 10^(-wpEval)]
                ];
                deNumMat = If[TrueQ[needDerivQ], Map[toNumEps, deAtS0, {2}], ConstantArray[0, {rM, rM}]];
                v0C0Num = toNumEps /@ c0List;
                v0VecNum = Map[toNumEps, cVecList, {2}];
                v1C0Num = If[TrueQ[needDerivQ], toNumEps /@ cp0List, ConstantArray[0, nComp]];
                v1VecNum = If[TrueQ[needDerivQ],
                  Table[
                    Chop[Expand[N[Normal[Series[
                      (toNumEps /@ cpVecList[[k]]) + v0VecNum[[k]] . deNumMat,
                      {Global`eps, 0, 4}]], wpEval]], 10^(-wpEval)],
                    {k, nComp}
                  ],
                  ConstantArray[ConstantArray[0, rM], nComp]
                ];
                If[FreeQ[{deNumMat, v0C0Num, v0VecNum, v1C0Num, v1VecNum}, ComplexInfinity | Indeterminate | DirectedInfinity],
                  activeIdx = Select[Range[rM],
                    Function[ii,
                      AnyTrue[Range[nComp], !TrueQ[v0VecNum[[#, ii]] === 0] || (TrueQ[needDerivQ] && !TrueQ[v1VecNum[[#, ii]] === 0]) &]
                    ]
                  ];
                  indMReg = mis[[activeIdx]];
                  mBatchReg = If[Length[indMReg] > 0,
                    ctEval2LoopMastersBatch[basis["masses"], (Rest[List @@ #] &) /@ indMReg, s0Exact, s0Tag],
                    <||>
                  ];
                  mVecNum = Table[
                    If[MemberQ[activeIdx, ii], mBatchReg[Rest[List @@ mis[[ii]]]], 0],
                    {ii, rM}
                  ];
                  valsReg = Table[
                    Expand[N[Normal[Series[v0C0Num[[k]] + Sum[v0VecNum[[k, ii]] * mVecNum[[ii]], {ii, activeIdx}], {Global`eps, 0, 1}]], wpEval]],
                    {k, nComp}
                  ];
                  derivsReg = Table[
                    If[!TrueQ[needDerivQ], 0,
                      Expand[N[Normal[Series[v1C0Num[[k]] + Sum[v1VecNum[[k, ii]] * mVecNum[[ii]], {ii, activeIdx}], {Global`eps, 0, 1}]], wpEval]]
                    ],
                    {k, nComp}
                  ];
                  regRes = <|"vals" -> valsReg, "derivs" -> derivsReg, "spurious_poles_zero" -> True|>;
                ];
              ];
            ];
          ];
          If[regRes =!= None, Return[regRes]];
          If[Length[mis] == 0,
            Module[{xLoc = Unique["ctDx2L"], sub, ser, negC},
              Do[
                If[!TrueQ[redList[[k]] === 0],
                  sub = (redList[[k]] /. ctExactMassSqRules) /. ctS -> s0Exact + xLoc;
                  ser = Series[sub, {xLoc, 0, If[TrueQ[needDerivQ], 1, 0]}];
                  negC = Table[Together[ctCanonDimPowers[ctSerCoeff[ser, p]]], {p, -4, -1}];
                  If[!AllTrue[negC, (# === 0) &], spOK = False];
                  v0List[[k]] = Together[ctCanonDimPowers[ctSerCoeff[ser, 0]]];
                  v1List[[k]] = If[TrueQ[needDerivQ], Together[ctCanonDimPowers[ctSerCoeff[ser, 1]]], 0];
                ],
                {k, nComp}
              ];
            ],
            Module[{deMatEx, xTest, pMaxLoc, expRes, xLoc, tRules, indMis},
              deMatEx = Map[Together[# /. ctExactMassSqRules] &, deMat, {2}];
              pMaxLoc = Max[0, -Min[0, Min[Map[
                Module[{sT = Series[Together[# /. ctS -> s0Exact + xTest], {xTest, 0, 0}]},
                  If[Head[sT] === SeriesData, sT[[4]]/sT[[6]], 0]
                ] &, deMatEx, {2}]]]];
              If[pMaxLoc >= 2 && Length[mis] > 10,
                (* Fast 300-digit Laurent-in-eps Frobenius RREF for large (r > 10) apparent-pole (pMax >= 2) kites *)
                Module[{wpF = 300, numR = ctMassNumRulesAt[300]},
                  expRes = ctFrobeniusTaylorExpandSeries[deMatEx, mis, ctS, s0Exact, 3, wpF, 16];
                  xLoc = expRes["expansion_var"];
                  tRules = expRes["taylor_rules"];
                  indMis = expRes["independent_masters"];
                  Do[
                    If[!TrueQ[redList[[k]] === 0],
                      Module[{col = Collect[redList[[k]], mis], rem, acc = <||>, addA, v0Acc = 0, v1Acc = 0},
                        addA[mK_, sX_] := If[!TrueQ[sX === 0], acc[mK] = Lookup[acc, mK, 0] + sX];
                        rem = col /. Thread[mis -> 0];
                        If[!TrueQ[rem === 0],
                          addA[1, Series[N[(rem /. ctExactMassSqRules /. ctS -> s0Exact + xLoc) /. {Global`d -> 4 - 2*Global`eps} /. numR, wpF], {xLoc, 0, If[TrueQ[needDerivQ], 1, 0]}]]
                        ];
                        Do[
                          Module[{cM = Coefficient[col, mi], cShift, polyM},
                            If[TrueQ[cM === 0], Continue[]];
                            cShift = Series[N[(cM /. ctExactMassSqRules /. ctS -> s0Exact + xLoc) /. {Global`d -> 4 - 2*Global`eps} /. numR, wpF], {xLoc, 0, 3}];
                            polyM = mi /. tRules;
                            Do[
                              Module[{mCoeff = Coefficient[polyM, im]},
                                If[!TrueQ[mCoeff === 0],
                                  addA[im, Series[cShift * Series[mCoeff, {xLoc, 0, 3}], {xLoc, 0, If[TrueQ[needDerivQ], 1, 0]}]]
                                ]
                              ],
                              {im, indMis}
                            ]
                          ],
                          {mi, mis}
                        ];
                        KeyValueMap[
                          Function[{mK, sX},
                            Module[{c0S, c1S},
                              Do[
                                Module[{cP = Series[ctSerCoeff[sX, pX] /. {Global`EL -> 1, Global`GS -> 1}, {Global`eps, 0, 4}], mag},
                                  Do[
                                    mag = Abs[ctSerCoeff[cP, pE]];
                                    If[NumericQ[mag] && mag >= 10^(-100), spOK = False],
                                    {pE, -4, 4}
                                  ]
                                ],
                                {pX, -3, -1}
                              ];
                              c0S = Normal[Series[ctSerCoeff[sX, 0], {Global`eps, 0, 4}]];
                              If[!TrueQ[c0S === 0], v0Acc += c0S * mK];
                              If[TrueQ[needDerivQ],
                                c1S = Normal[Series[ctSerCoeff[sX, 1], {Global`eps, 0, 4}]];
                                If[!TrueQ[c1S === 0], v1Acc += c1S * mK];
                              ];
                            ]
                          ],
                          acc
                        ];
                        v0List[[k]] = v0Acc;
                        v1List[[k]] = v1Acc;
                      ]
                    ],
                    {k, nComp}
                  ];
                ],
                (* Exact Q[i](d) symbolic Frobenius/Taylor solver for pMax <= 1 or small r <= 10 *)
                expRes = ctFrobeniusTaylorExpand[deMatEx, mis, ctS, s0Exact, 3];
                xLoc = expRes["expansion_var"];
                tRules = expRes["taylor_rules"];
                indMis = DeleteDuplicates[Cases[Values[tRules], jHead[basis["fam"], __], {0, Infinity}]];
                Do[
                  If[!TrueQ[redList[[k]] === 0],
                    Module[{sub, col, rem, v0Acc = 0, v1Acc = 0, expandPiece},
                      expandPiece[mFactor_, coeff_] := Module[{ser, negC, c0, c1},
                        If[TrueQ[coeff === 0], Return[]];
                        ser = Series[coeff, {xLoc, 0, If[TrueQ[needDerivQ], 1, 0]}];
                        negC = Table[Together[ctCanonDimPowers[ctSerCoeff[ser, p]]], {p, -4, -1}];
                        If[!AllTrue[negC, (# === 0) &], spOK = False];
                        c0 = Together[ctCanonDimPowers[ctSerCoeff[ser, 0]]];
                        If[!TrueQ[c0 === 0], v0Acc += c0 * mFactor];
                        If[TrueQ[needDerivQ],
                          c1 = Together[ctCanonDimPowers[ctSerCoeff[ser, 1]]];
                          If[!TrueQ[c1 === 0], v1Acc += c1 * mFactor];
                        ];
                      ];
                      sub = ((redList[[k]] /. ctExactMassSqRules) /. tRules) /. ctS -> s0Exact + xLoc;
                      col = Collect[sub, indMis];
                      rem = col /. Thread[indMis -> 0];
                      expandPiece[1, rem];
                      Do[expandPiece[mi, Coefficient[col, mi]], {mi, indMis}];
                      v0List[[k]] = v0Acc;
                      v1List[[k]] = v1Acc;
                    ]
                  ],
                  {k, nComp}
                ];
              ];
            ]
          ];
          indM = DeleteDuplicates[Cases[{v0List, v1List}, jHead[basis["fam"], __], Infinity]];
          mBatch = If[Length[indM] > 0,
            ctEval2LoopMastersBatch[basis["masses"], (Rest[List @@ #] &) /@ indM, s0Exact, s0Tag],
            <||>
          ];
          mRules = (# -> mBatch[Rest[List @@ #]]) & /@ indM;
          vals = Table[
            If[TrueQ[v0List[[k]] === 0], 0,
              Expand[N[Normal[Series[
                ((v0List[[k]] /. {Global`d -> 4 - 2*Global`eps, Global`\[Mu] -> ctMuSub}) /. Normal[ctMassNumAssoc]) /. mRules,
                {Global`eps, 0, 1}]], wpEval]]
            ],
            {k, nComp}
          ];
          derivs = Table[
            If[!TrueQ[needDerivQ] || TrueQ[v1List[[k]] === 0], 0,
              Expand[N[Normal[Series[
                ((v1List[[k]] /. {Global`d -> 4 - 2*Global`eps, Global`\[Mu] -> ctMuSub}) /. Normal[ctMassNumAssoc]) /. mRules,
                {Global`eps, 0, 1}]], wpEval]]
            ],
            {k, nComp}
          ];
          <|"vals" -> vals, "derivs" -> derivs, "spurious_poles_zero" -> spOK|>
        ];

        (* Evaluate full 2L O(EL^2 GS^2) boson/scalar self-energy (Bare2L + 1Lx1LCT) at s = s0 via Hybrid LiteRed2/Kira + AMFlow2 *)
        eval2LChannel[fIn_, fOut_, isScalarQ_, s0Sym_, s0Exact_, s0Tag_String, needDerivQ_] := Module[
          {bareF, mixF, ct2F, bareFA, mixFA, ct2FA, bareAmps, mixAmps, ct2Amps, dsHead, fvHead,
           famSums = <||>, mix1LSum = 0, mixOS, valBare = 0, derivBare = 0, valMix = 0, derivMix = 0,
           allSpuriousOK = True, ct2Proj},
          bareF = FeynArts`InsertFields[top2LBare, {fIn} -> {fOut}, FeynArts`LastSelections -> {FeynArts`V[5]}];
          mixF = FeynArts`InsertFields[top1Lx1LCT, {fIn} -> {fOut}];
          ct2F = FeynArts`InsertFields[topTreeCT2, {fIn} -> {fOut}];
          bareFA = FeynArts`CreateFeynAmp[bareF, FeynArts`Truncated -> True, FeynArts`GaugeRules -> gRules];
          mixFA = FeynArts`CreateFeynAmp[mixF, FeynArts`Truncated -> True, FeynArts`GaugeRules -> gRules];
          ct2FA = FeynArts`CreateFeynAmp[ct2F, FeynArts`Truncated -> True, FeynArts`GaugeRules -> gRules];
          bareAmps = ctExtractAmps[bareFA];
          mixAmps = ctExtractAmps[mixFA];
          ct2Amps = ctExtractAmps[ct2FA];
          dsHead = FirstCase[Join[bareAmps, mixAmps, ct2Amps], z_ /; ctHead[z, "DiracSlash"] :> Head[z], FeynArts`DiracSlash, Infinity];
          fvHead = FirstCase[Join[bareAmps, mixAmps, ct2Amps], z_ /; ctHead[z, "FourVector"] :> Head[z], FeynArts`FourVector, Infinity];

          ct2Proj = Total[(If[isScalarQ, ctProjectScalar[#, ctMomRules1L], ctProjectBosonT[#, ctMomRules1L, dsHead, fvHead]] &) /@
            (((# /. ctFAMassToLower /. ctZeroLightQuarksRules) /. ctEqualMassCanonRules) & /@ ct2Amps)];
          ct2Proj = Together[ct2Proj /. ctBFMCouplingRules /. ctCleanIndicesAndCKM];

          (* 1) 2-loop bare O(EL^2 GS^2) diagrams (with content-addressed disk cache keyed by exact bareAmps hash!) *)
          Module[{t0 = AbsoluteTime[], t1, t2, t3, famHash, famCacheFile, cachedFam, famCacheHit = False},
            famHash = StringTake[Hash[{"v2_famSums", isScalarQ, bareAmps, ctZeroLightQuarksRules, ctEqualMassCanonRules}, "SHA256", "HexString"], 16];
            famCacheFile = FileNameJoin[{ctCacheDir, "famsums_" <> famHash <> ".m"}];
            If[FileExistsQ[famCacheFile],
              cachedFam = Quiet[Check[Get[famCacheFile], $Failed]];
              If[AssociationQ[cachedFam] && KeyExistsQ[cachedFam, "fam_masses"] && KeyExistsQ[cachedFam, "fam_sums"],
                Do[ctEnsureLiteRed2LoopBasis[mV], {mV, Values[cachedFam["fam_masses"]]}];
                If[AllTrue[Keys[cachedFam["fam_sums"]], KeyExistsQ[ct2LoopBasisCache, #] &],
                  famSums = cachedFam["fam_sums"];
                  famCacheHit = True;
                ];
              ];
            ];
            If[!famCacheHit,
              Do[
                Module[{expr = ((bareAmps[[idx]] /. ctFAMassToLower) /. ctZeroLightQuarksRules) /. ctEqualMassCanonRules, exPN, props, poly, fMap},
                  If[TrueQ[expr === 0] || FreeQ[expr, Global`GS], Continue[]];
                  exPN = ctExtractPropsAndNum[expr, ctMomRules2L];
                  If[!TrueQ[exPN["ok"]], Continue[]];
                  Do[
                    props = tPN["props"];
                    poly = If[isScalarQ, ctProjectScalar[tPN["num"], ctMomRules2L],
                                         ctProjectBosonT[tPN["num"], ctMomRules2L, dsHead, fvHead]];
                    poly = Expand[Coefficient[poly /. ctBFMCouplingRules /. ctCleanIndicesAndCKM, Global`GS, 2] * Global`GS^2];
                    If[TrueQ[poly === 0], Continue[]];
                    fMap = reduce2LDiagram[poly, props];
                    KeyValueMap[(famSums[#1] = Lookup[famSums, #1, 0] + #2) &, fMap];
                  , {tPN, exPN["terms"]}];
                ],
                {idx, Length[bareAmps]}
              ];
              Put[<|
                "fam_masses" -> AssociationMap[ct2LoopBasisCache[#]["masses"] &, Keys[famSums]],
                "fam_sums" -> famSums
              |>, famCacheFile];
            ];
            t1 = AbsoluteTime[];

            (* Apply Hybrid LiteRed2/Kira Frobenius/Taylor expansion + batched AMFlow2 per 2L family *)
            KeyValueMap[
              Function[{fKey, fExpr},
                Module[{fRes = eval2LFamilyBatch[fKey, {fExpr}, s0Exact, s0Tag, needDerivQ]},
                  If[!TrueQ[fRes["spurious_poles_zero"]], allSpuriousOK = False];
                  valBare += fRes["vals"][[1]];
                  If[needDerivQ, derivBare += fRes["derivs"][[1]]];
                ]
              ],
              famSums
            ];
            t2 = AbsoluteTime[];

            (* 2) 1L x 1LCT mixed O(EL^2 GS^2) diagrams: keep 1L QCD quark CTs 100% SYMBOLIC through on-shell expansion!
               Bucket by STRINGIFIED active quark mass tuple (never a List key in Lookup!) so independent quark flavors
               never merge into one giant LCD while preserving all intra-quark and intra-doublet cancellations! *)
            Module[{mixBuckets = <||>, qKey},
              Do[
                Module[{expr = (((mixAmps[[idx]] /. ctFAMassToLower) /. ctZeroLightQuarksRules) /. ctEqualMassCanonRules) /. ctZeroNonQCDCT1Rules,
                        exPN, props, poly},
                  If[TrueQ[expr === 0], Continue[]];
                  exPN = ctExtractPropsAndNum[expr, ctMomRules1L];
                  If[!TrueQ[exPN["ok"]], Continue[]];
                  Do[
                    props = tPN["props"];
                    poly = If[isScalarQ, ctProjectScalar[tPN["num"], ctMomRules1L],
                                         ctProjectBosonT[tPN["num"], ctMomRules1L, dsHead, fvHead]];
                    poly = Expand[poly /. ctBFMCouplingRules /. ctCleanIndicesAndCKM];
                    If[TrueQ[poly === 0], Continue[]];
                    qKey = ToString[Sort[DeleteDuplicates[Select[Last /@ props, !TrueQ[# == 0] &]]], InputForm];
                    mixBuckets[qKey] = Lookup[mixBuckets, qKey, 0] + ctReduce1Loop2PtExpr[poly, props];
                  , {tPN, exPN["terms"]}];
                ],
                {idx, Length[mixAmps]}
              ];
              t3 = AbsoluteTime[];
              KeyValueMap[
                Function[{bkKey, bkExpr},
                  Module[{bkOS = ctExpand1LoopOnShell[bkExpr, s0Sym, needDerivQ, 3]},
                    If[!TrueQ[bkOS["spurious_poles_zero"]], allSpuriousOK = False];
                    valMix += Expand[Coefficient[ctEval1LoopNumeric[bkOS["val"], wpEval, qcd1Rules], Global`GS, 2] * Global`GS^2];
                    If[needDerivQ,
                      derivMix += Expand[Coefficient[ctEval1LoopNumeric[bkOS["deriv"], wpEval, qcd1Rules], Global`GS, 2] * Global`GS^2]
                    ];
                  ]
                ],
                mixBuckets
              ];
              valMix = Expand[valMix];
              derivMix = Expand[derivMix];
            ];
            If[!AllTrue[{valBare, derivBare, valMix, derivMix}, FreeQ[#, ctQ1 | ctQ2 | ctKExt | ctS | _ctA0Sym | _ctB0Sym | _List | (z_ /; ctHead[z, "IndexSum"])] &],
              ctFail["Unreduced symbol/list survived in 2L channel " <> ToString[{fIn, fOut, s0Tag}, InputForm] <>
                ": " <> ToString[DeleteDuplicates[Flatten[Cases[#, ctQ1 | ctQ2 | ctKExt | ctS | _ctA0Sym | _ctB0Sym | _List | (z_ /; ctHead[z, "IndexSum"]), {0, Infinity}] & /@ {valBare, derivBare, valMix, derivMix}]], InputForm]]
            ];
            Print["[STEP4] xi_Q=", xiStr, " 2L channel ", ToString[{fIn, fOut}, InputForm], " @ ", s0Tag,
              " done (spuriousOK=", allSpuriousOK, ", bare=", Length[bareAmps], ", mix=", Length[mixAmps],
              ", dt_s={bareRed:", Round[t1 - t0, 0.1], ", bareEval:", Round[t2 - t1, 0.1],
              ", mixRed:", Round[t3 - t2, 0.1], ", mixEval:", Round[AbsoluteTime[] - t3, 0.1], "})"];
          ];
          <|
            "val_total" -> Expand[valBare + valMix],
            "deriv_total" -> Expand[derivBare + derivMix],
            "ct2_proj" -> ct2Proj,
            "spurious_poles_zero" -> allSpuriousOK,
            "bare_2l_count" -> Length[bareAmps],
            "mix_1lx1ct_count" -> Length[mixAmps]
          |>
        ];

        ww2Res = eval2LChannel[FeynArts`V[30], FeynArts`V[30], False, Global`mw^2, Simplify[ctMWExact^2], "muW2", True];
        zz2Res = eval2LChannel[FeynArts`V[20], FeynArts`V[20], False, Global`mz^2, Simplify[ctMZExact^2], "muZ2", True];
        aa2Res = eval2LChannel[FeynArts`V[10], FeynArts`V[10], False, 0, 0, "0", True];
        az2Res0 = eval2LChannel[FeynArts`V[10], FeynArts`V[20], False, 0, 0, "0", False];
        az2ResZ = eval2LChannel[FeynArts`V[10], FeynArts`V[20], False, Global`mz^2, Simplify[ctMZExact^2], "muZ2", False];
        hh2Res = eval2LChannel[FeynArts`S[10], FeynArts`S[10], True, Global`mh^2, Simplify[ctExactMassMap["mh"]^2], "muH2", True];

        spuriousChecks["2L_WW_at_muW2"] = ww2Res["spurious_poles_zero"];
        spuriousChecks["2L_ZZ_at_muZ2"] = zz2Res["spurious_poles_zero"];
        spuriousChecks["2L_AA_at_0"] = aa2Res["spurious_poles_zero"] &&
          Max[Table[Abs[Coefficient[aa2Res["val_total"] /. {Global`EL -> 1, Global`GS -> 1}, Global`eps, p]], {p, -2, 0}]] < 10^(-70);
        spuriousChecks["2L_AZ_at_0"] = az2Res0["spurious_poles_zero"] &&
          Max[Table[Abs[Coefficient[az2Res0["val_total"] /. {Global`EL -> 1, Global`GS -> 1}, Global`eps, p]], {p, -2, 0}]] < 10^(-70);
        spuriousChecks["2L_AZ_at_muZ2"] = az2ResZ["spurious_poles_zero"];
        spuriousChecks["2L_HH_at_muH2"] = hh2Res["spurious_poles_zero"];

        (* 2L quark-gluon Higgs tadpole dT2 using exact 3-propagator vacuum reduction (zero AMFlow needed!) *)
        Module[{tad2BareF, tad2BareFA, tad2BareAmps, tad2MixF, tad2MixFA, tad2MixAmps,
                tad2CT2F, tad2CT2FA, tad2CT2Amps, tad2CT2Val, tad2Sum = 0, tad2MixSum = 0},
          tad2CT2F = FeynArts`InsertFields[top2LTadTreeCT2, {FeynArts`S[10]} -> {}];
          tad2CT2FA = FeynArts`CreateFeynAmp[tad2CT2F, FeynArts`Truncated -> True, FeynArts`GaugeRules -> gRules];
          tad2CT2Amps = ctExtractAmps[tad2CT2FA];
          tad2CT2Val = Together[Total[(ctProjectScalar[((# /. ctFAMassToLower /. ctZeroLightQuarksRules) /. ctEqualMassCanonRules), ctMomRules1L] &) /@ tad2CT2Amps] /.
            ctBFMCouplingRules /. ctCleanIndicesAndCKM];
          dT2Sym = ctFindSym[tad2CT2Val, {"dT2", "dt2", "dTH2", "dTh2"}];
          cDT2 = If[dT2Sym =!= None, ctLockNorm[Coefficient[tad2CT2Val, dT2Sym], wpEval], cDT1];

          tad2BareF = FeynArts`InsertFields[top2LTadBare, {FeynArts`S[10]} -> {}, FeynArts`LastSelections -> {FeynArts`V[5]}];
          tad2BareFA = FeynArts`CreateFeynAmp[tad2BareF, FeynArts`Truncated -> True, FeynArts`GaugeRules -> gRules];
          tad2BareAmps = ctExtractAmps[tad2BareFA];
          Do[
            Module[{expr = ((tad2BareAmps[[idx]] /. ctFAMassToLower) /. ctZeroLightQuarksRules) /. ctEqualMassCanonRules,
                    exPN},
              If[TrueQ[expr === 0] || FreeQ[expr, Global`GS], Continue[]];
              exPN = ctExtractPropsAndNum[expr, ctMomRules2L];
              If[!TrueQ[exPN["ok"]], Continue[]];
              Do[
                Module[{props = tPN["props"], poly, gluonPos, shiftRule, sProps, sNum, pfTerms},
                  poly = Expand[Coefficient[ctProjectScalar[tPN["num"], ctMomRules2L] /. ctBFMCouplingRules /. ctCleanIndicesAndCKM, Global`GS, 2] * Global`GS^2];
                  If[TrueQ[poly === 0], Continue[]];
                  (* Pick unimodular GL(2,Z) vacuum shift putting massless gluon directly into slot 3 ({1, -1})! *)
                  gluonPos = Select[Range[Length[props]], TrueQ[props[[#, 2]] == 0] &];
                  shiftRule = Module[{moms = First /@ props, vac3Set = {{1, 0}, {0, 1}, {1, -1}, {-1, 0}, {0, -1}, {-1, 1}}, cand},
                    cand = SelectFirst[ctGL2ShiftsVac,
                      Function[sh,
                        Module[{r = {ctQ1 -> sh[[1, 1]]*ctQ1 + sh[[1, 2]]*ctQ2, ctQ2 -> sh[[2, 1]]*ctQ1 + sh[[2, 2]]*ctQ2}, vecs, gOk},
                          vecs = ({Coefficient[Expand[# /. r], ctQ1], Coefficient[Expand[# /. r], ctQ2]} &) /@ moms;
                          gOk = If[Length[gluonPos] > 0, AllTrue[gluonPos, MatchQ[vecs[[#]], {1, -1} | {-1, 1}] &], True];
                          gOk && AllTrue[vecs, MemberQ[vac3Set, #] &]
                        ]
                      ],
                      None
                    ];
                    If[cand === None, ctFind2LoopShift[moms, True],
                      {ctQ1 -> cand[[1, 1]]*ctQ1 + cand[[1, 2]]*ctQ2, ctQ2 -> cand[[2, 1]]*ctQ1 + cand[[2, 2]]*ctQ2}
                    ]
                  ];
                  sProps = ({Expand[#[[1]] /. shiftRule], #[[2]]} &) /@ props;
                  sNum = ctApply2LoopMomShift[poly, shiftRule, True];
                  pfTerms = ctPartialFractionProps[sProps];
                  Do[
                    Module[{pfC = term[[1]], plist = term[[2]], mVec = {0, 0, 0}, aVec = {0, 0, 0},
                            vacVecs = {{1, 0}, {0, 1}, {1, -1}}, pos, mActive, vacBasis, jH, ibpR, lrD, lrM1,
                            d1, d2, d5, subP, dRules, exprJ = 0, jInts, redRules, redE, indM, mRules = {}},
                      Do[
                        Module[{v = {Coefficient[Expand[pr[[1]]], ctQ1], Coefficient[Expand[pr[[1]]], ctQ2]}},
                          pos = FirstPosition[vacVecs, v | (-v), None, {1}, Heads -> False];
                          If[pos === None, ctFail["Unmapped 2L tadpole vector: " <> ToString[v, InputForm]]];
                          mVec[[pos[[1]]]] = pr[[2]];
                          aVec[[pos[[1]]]] += 1;
                        ],
                        {pr, plist}
                      ];
                      mActive = SelectFirst[mVec, !TrueQ[# == 0] &, 0];
                      If[TrueQ[mActive == 0], Continue[]];
                      If[TrueQ[mVec[[3]] =!= 0],
                        (* Fallback through eval2LFamilyBatch at s0 = 0 *)
                        Module[{fMap = reduce2LDiagram[pfC * sNum, plist]},
                          KeyValueMap[
                            Function[{fKey, fExpr},
                              tad2Sum += eval2LFamilyBatch[fKey, {fExpr}, 0, "0", False]["vals"][[1]]
                            ],
                            fMap
                          ];
                        ],
                        vacBasis = ctEnsureLiteRed2LoopVacBasis[mActive];
                        jH = vacBasis["j_head"]; ibpR = vacBasis["ibp_reduce"]; lrD = vacBasis["lr_dim"]; lrM1 = vacBasis["lr_m1"];
                        subP = Expand[sNum /. {
                          ctQ1sq -> d1 + mActive^2,
                          ctQ2sq -> d2 + mActive^2,
                          ctQ1Q2 -> (d1 + d2 - d5 + 2*mActive^2)/2
                        }];
                        If[!PolynomialQ[subP, {d1, d2, d5}] || !FreeQ[subP, ctQ1 | ctQ2 | ctKExt | ctQ1sq | ctQ2sq | ctQ1Q2],
                          ctFail["Non-polynomial 2L tadpole numerator after D1,D2,D5 substitution"]
                        ];
                        dRules = CoefficientRules[subP, {d1, d2, d5}];
                        Do[exprJ += Last[dr] * jH[vacBasis["fam"], Sequence @@ (aVec - First[dr])], {dr, dRules}];
                        jInts = DeleteDuplicates[Cases[exprJ, jH[vacBasis["fam"], __], {0, Infinity}]];
                        redRules = Table[
                          Module[{idx3 = Rest[List @@ ji], cKey, patRed},
                            cKey = {"vac_mm0", idx3};
                            If[KeyExistsQ[ctLRRedCache, cKey],
                              patRed = ctLRRedCache[cKey],
                              patRed = ibpR[ji] /. lrD -> Global`d;
                              ctLRRedCache[cKey] = patRed;
                            ];
                            ji -> (patRed /. lrM1 -> mActive)
                          ],
                          {ji, jInts}
                        ];
                        redE = exprJ /. redRules;
                        indM = DeleteDuplicates[Cases[redE, jH[vacBasis["fam"], __], {0, Infinity}]];
                        Do[
                          Module[{idx3 = Rest[List @@ mItem], mSqN = (mActive /. Normal[ctMassNumAssoc])^2},
                            AppendTo[mRules, mItem -> Which[
                              idx3 === {1, 1, 0}, Expand[N[Normal[Series[ctRawA0[mSqN, Global`eps, wpEval, 4]^2, {Global`eps, 0, 3}]], wpEval]],
                              idx3 === {1, 1, 1}, ctRawVacSunsetMM0[mSqN, Global`eps, wpEval],
                              True, ctEval2LoopMasterAMFlow[{mActive, mActive, 0, 0, 0}, {idx3[[1]], idx3[[2]], 0, 0, idx3[[3]]}, 0, "0"]
                            ]]
                          ],
                          {mItem, indM}
                        ];
                        tad2Sum += Expand[N[Normal[Series[((pfC * redE /. {Global`d -> 4 - 2*Global`eps, Global`\[Mu] -> ctMuSub}) /. Normal[ctMassNumAssoc]) /. mRules, {Global`eps, 0, 1}]], wpEval]];
                      ]
                    ],
                    {term, pfTerms}
                  ];
                ],
                {tPN, exPN["terms"]}
              ];
            ],
            {idx, Length[tad2BareAmps]}
          ];
          tad2MixF = FeynArts`InsertFields[top2LTadMix, {FeynArts`S[10]} -> {}];
          tad2MixFA = FeynArts`CreateFeynAmp[tad2MixF, FeynArts`Truncated -> True, FeynArts`GaugeRules -> gRules];
          tad2MixAmps = ctExtractAmps[tad2MixFA];
          Do[
            Module[{expr = (((tad2MixAmps[[idx]] /. ctFAMassToLower) /. ctZeroLightQuarksRules) /. ctEqualMassCanonRules) /. ctZeroNonQCDCT1Rules,
                    exPN, props, poly},
              If[TrueQ[expr === 0], Continue[]];
              exPN = ctExtractPropsAndNum[expr, ctMomRules1L];
              If[!TrueQ[exPN["ok"]], Continue[]];
              Do[
                props = tPN["props"];
                poly = Expand[ctProjectScalar[tPN["num"], ctMomRules1L] /. ctBFMCouplingRules /. ctCleanIndicesAndCKM];
                If[TrueQ[poly === 0], Continue[]];
                tad2MixSum += ctReduce1Loop1PtExpr[poly, props];
              , {tPN, exPN["terms"]}];
            ],
            {idx, Length[tad2MixAmps]}
          ];
          dT2Val = Expand[-(tad2Sum + Expand[Coefficient[ctEval1LoopNumeric[tad2MixSum, wpEval, qcd1Rules], Global`GS, 2] * Global`GS^2]) / cDT2];
        ];

        (* Lock 2-loop boson CT2 signs & embedded dT2 shifts directly against SMbgfQCD_CMS_2Loop.mod *)
        Module[{sMW2 = ctFindSym[ww2Res["ct2_proj"], {"dMWsq2", "dMW22", "dmuWsq2"}],
                sMZ2 = ctFindSym[zz2Res["ct2_proj"], {"dMZsq2", "dMZ22", "dmuZsq2"}],
                sMH2 = ctFindSym[hh2Res["ct2_proj"], {"dMHsq2", "dMH22", "dmuHsq2"}],
                sZH2 = ctFindSym[hh2Res["ct2_proj"], {"dZH2", "dZHH2"}],
                sZW2 = ctFindSym[ww2Res["ct2_proj"], {"dZW2", "dZWW2"}],
                sZZZ2 = ctFindSym[zz2Res["ct2_proj"], {"dZZZ2"}],
                sZAZ2 = ctFindSym[az2ResZ["ct2_proj"], {"dZAZ2"}],
                sZE2 = ctFindSym[aa2Res["ct2_proj"], {"dZe2", "de2", "dZAA2"}],
                ww2CTAtM, zz2CTAtM, hh2CTAtM, dT2InWW, dT2InZZ, dT2InHH},
          ww2CTAtM = Simplify[ww2Res["ct2_proj"] /. ctS -> Global`mw^2];
          zz2CTAtM = Simplify[zz2Res["ct2_proj"] /. ctS -> Global`mz^2];
          hh2CTAtM = Simplify[hh2Res["ct2_proj"] /. ctS -> Global`mh^2];
          cMW2 = If[sMW2 =!= None, ctLockNorm[Coefficient[ww2CTAtM, sMW2], wpEval], cMW1];
          cMZ2 = If[sMZ2 =!= None, ctLockNorm[Coefficient[zz2CTAtM, sMZ2], wpEval], cMZ1];
          cMH2 = If[sMH2 =!= None, ctLockNorm[Coefficient[hh2CTAtM, sMH2], wpEval], cMH1];
          cZH2 = If[sZH2 =!= None, ctLockNorm[Coefficient[D[hh2Res["ct2_proj"], ctS], sZH2], wpEval], cZH1];
          cWWKin2 = If[sZW2 =!= None, ctLockNorm[Coefficient[D[ww2Res["ct2_proj"], ctS], sZW2], wpEval], cWWKin1];
          cZZKin2 = If[sZZZ2 =!= None, ctLockNorm[Coefficient[D[zz2Res["ct2_proj"], ctS], sZZZ2], wpEval], cZZKin1];
          cAZKin2 = If[sZAZ2 =!= None, ctLockNorm[Coefficient[D[az2ResZ["ct2_proj"], ctS], sZAZ2], wpEval], cAZKin1];
          cAA2 = ctLockNorm[Which[
            sZE2 =!= None && SymbolName[sZE2] === "dZe2", Coefficient[D[aa2Res["ct2_proj"], ctS], sZE2],
            sZE2 =!= None && SymbolName[sZE2] === "de2", Coefficient[D[aa2Res["ct2_proj"], ctS], sZE2] * Global`EL,
            sZE2 =!= None && SymbolName[sZE2] === "dZAA2", -2 * Coefficient[D[aa2Res["ct2_proj"], ctS], sZE2],
            True, cAA1
          ], wpEval];
          dT2InWW = If[dT2Sym =!= None, Simplify[Coefficient[ww2CTAtM, dT2Sym]], 0];
          dT2InZZ = If[dT2Sym =!= None, Simplify[Coefficient[zz2CTAtM, dT2Sym]], 0];
          dT2InHH = If[dT2Sym =!= None, Simplify[Coefficient[hh2CTAtM, dT2Sym]], 0];

          dMWsq2Val = Expand[-(ww2Res["val_total"] +
            If[dT2InWW =!= 0, Expand[N[(dT2InWW /. Normal[ctMassNumAssoc]), wpEval] * dT2Val], 0]) / cMW2];
          dMZsq2Val = Expand[-(zz2Res["val_total"] +
            If[dT2InZZ =!= 0, Expand[N[(dT2InZZ /. Normal[ctMassNumAssoc]), wpEval] * dT2Val], 0]) / cMZ2];
          dZe2Val = Expand[-aa2Res["deriv_total"] / cAA2];
          de2Val = Expand[Global`EL * dZe2Val];
          dMHsq2Val = Expand[-(hh2Res["val_total"] +
            If[dT2InHH =!= 0, Expand[N[(dT2InHH /. Normal[ctMassNumAssoc]), wpEval] * dT2Val], 0]) / cMH2];
          dZHOS2Val = Expand[-hh2Res["deriv_total"] / cZH2];
        ];

        (* At pure mixed O(EL^2 GS^2), all 1L_EW * 1L_EW products are O(EL^4) = 0 at O(EL^2 GS^2).
           Official SMbgf convention: dZAZ2 = +2 dCWsq2 / (cw sw) = -2 dSWsq2 / (cw sw), dZH2 = dZW2 + dMWsq2/mw^2! *)
        dCWsq2Val = Expand[cw2N * (dMWsq2Val / mw2N - dMZsq2Val / mz2N)];
        dSWsq2Val = Expand[-dCWsq2Val];
        dSW2Val = Expand[dSWsq2Val / (2*swN)];
        dCW2Val = Expand[dCWsq2Val / (2*cwN)];
        dZAA2Val = Expand[-2 * dZe2Val];
        dZZA2Val = 0;
        dZAZ2Val = Expand[2 * dCWsq2Val / (cwN * swN)];
        dZZZ2Val = Expand[-2 * dZe2Val + ((cw2N - sw2N)/(cw2N * sw2N)) * dSWsq2Val];
        dZW2Val = Expand[-2 * dZe2Val + dSWsq2Val / sw2N];
        dZH2Val = Expand[dZW2Val + dMWsq2Val / mw2N];

        dWFW2Val = Expand[-ww2Res["deriv_total"] / cWWKin2 - dZW2Val];
        dWFZ2Val = Expand[-zz2Res["deriv_total"] / cZZKin2 - dZZZ2Val];
        dWFH2Val = Expand[dZHOS2Val - dZH2Val];
        dWFAZ2Val = Expand[-az2ResZ["val_total"] / (cAZKin2 * mz2N) - dZAZ2Val];

        ct2Map["dT2"] = dT2Val; ct2Map["dTH2"] = dT2Val;
        ct2Map["dZe2"] = dZe2Val; ct2Map["de2"] = de2Val;
        ct2Map["dSW2"] = dSW2Val; ct2Map["dSWsq2"] = dSWsq2Val;
        ct2Map["dCW2"] = dCW2Val; ct2Map["dCWsq2"] = dCWsq2Val;
        ct2Map["dMWsq2"] = dMWsq2Val; ct2Map["dMZsq2"] = dMZsq2Val;
        ct2Map["dMHsq2"] = dMHsq2Val; ct2Map["dZH2"] = dZH2Val;
        ct2Map["dZH_OS2"] = dZHOS2Val;
        ct2Map["dZAA2"] = dZAA2Val; ct2Map["dZZA2"] = dZZA2Val;
        ct2Map["dZAZ2"] = dZAZ2Val; ct2Map["dZZZ2"] = dZZZ2Val;
        ct2Map["dZW2"] = dZW2Val; ct2Map["dZWW2"] = dZW2Val;
        ct2Map["dWFZ2"] = dWFZ2Val; ct2Map["dWFW2"] = dWFW2Val;
        ct2Map["dWFH2"] = dWFH2Val; ct2Map["dWFAZ2"] = dWFAZ2Val;

        abissRuleList = Join[abissRuleList, {
          Global`dT2 -> dT2Val, Global`dTH2 -> dT2Val,
          Global`dZe2 -> dZe2Val, Global`de2 -> de2Val,
          Global`dSW2 -> dSW2Val, Global`dSWsq2 -> dSWsq2Val,
          Global`dCW2 -> dCW2Val, Global`dCWsq2 -> dCWsq2Val,
          Global`dMWsq2 -> dMWsq2Val, Global`dMZsq2 -> dMZsq2Val,
          Global`dMHsq2 -> dMHsq2Val,
          Global`dZH2 -> dZH2Val, Global`dZchi2 -> dZH2Val, Global`dZphi2 -> dZH2Val,
          Global`dZHOS2 -> dZHOS2Val,
          Global`dZAA2 -> dZAA2Val, Global`dZZA2 -> dZZA2Val,
          Global`dZAZ2 -> dZAZ2Val, Global`dZZZ2 -> dZZZ2Val,
          Global`dZW2 -> dZW2Val, Global`dZWW2 -> dZW2Val,
          Global`dWFZ2 -> dWFZ2Val, Global`dWFW2 -> dWFW2Val,
          Global`dWFH2 -> dWFH2Val, Global`dWFAZ2 -> dWFAZ2Val,
          Global`dCKM2[_, _] -> 0, Global`dCKMC2[_, _] -> 0,
          (* Bi-graded O(alpha * alpha_s) Mix aliases matching M$BiGradedCouplingOrderRules *)
          Global`dT2Mix -> dT2Val, Global`dZe2Mix -> dZe2Val,
          Global`dSW2Mix -> dSW2Val, Global`dCW2Mix -> dCW2Val,
          Global`dMWsq2Mix -> dMWsq2Val, Global`dMZsq2Mix -> dMZsq2Val,
          Global`dMHsq2Mix -> dMHsq2Val,
          Global`dZAA2Mix -> dZAA2Val, Global`dZZA2Mix -> dZZA2Val,
          Global`dZAZ2Mix -> dZAZ2Val, Global`dZZZ2Mix -> dZZZ2Val,
          Global`dZW2Mix -> dZW2Val, Global`dZH2Mix -> dZH2Val,
          Global`dCKM2Mix[_, _] -> 0, Global`dCKMC2Mix[_, _] -> 0
        }];

        (* Independent analytic 2L O(alpha*alpha_s) UV-pole theorems (Jost-Luttinger + BPHZ mass anomalous dimension):
           - dZe2   | eps^-2 == 0, dZe2 | eps^-1 == Nc * CF * Sum(Q_q^2) / (16 Pi^2)^2 = (20/3) / (16 Pi^2)^2
           - dT2    | eps^-2 == -(12 * Nc * CF / (16 Pi^2)^2) * Sum(m_q^4) / (mw * sw)  (from m_q^4 -> (m_q + dMf1_QCD)^4)
           - dMZsq2 | eps^-2 == +(Nc * CF / (16 Pi^2)^2) * (3 / (2 sw^2 cw^2)) * Sum(m_q^2)
           - dMWsq2 | eps^-2 == +(Nc * CF / (16 Pi^2)^2) * (3 / (2 sw^2))      * Sum(m_q^2)
           - dSW2   | eps^-2 == 0  (exact custodial cancellation between dMWsq2/mw^2 and dMZsq2/mz^2!) *)
        Module[{sumMqSqN, sumMq4N, loop2N, expZe2E1, expT2E2, expMW2E2, expMZ2E2,
                errZe2E2, errZe2E1, errT2E2, errMW2E2, errMZ2E2, errSW2E2,
                cNorm = {Global`EL -> 1, Global`GS -> 1}},
          sumMqSqN = ctMassNumAssoc[Global`mt]^2 + ctMassNumAssoc[Global`mb]^2 +
            If[ctRetainLightQuarks,
              ctMassNumAssoc[Global`mc]^2 + ctMassNumAssoc[Global`ms]^2 +
              ctMassNumAssoc[Global`mu]^2 + ctMassNumAssoc[Global`md]^2, 0];
          sumMq4N = ctMassNumAssoc[Global`mt]^4 + ctMassNumAssoc[Global`mb]^4 +
            If[ctRetainLightQuarks,
              ctMassNumAssoc[Global`mc]^4 + ctMassNumAssoc[Global`ms]^4 +
              ctMassNumAssoc[Global`mu]^4 + ctMassNumAssoc[Global`md]^4, 0];
          loop2N = N[1 / (16 * Pi^2)^2, wpEval];
          expZe2E1 = N[3 * (4/3) * (3 * (4/9 + 1/9)) * loop2N, wpEval];
          expT2E2  = N[-12 * 3 * (4/3) * loop2N * sumMq4N / (ctMassNumAssoc[Global`mw] * swN), wpEval];
          expMW2E2 = N[3 * (4/3) * loop2N * (3 / (2 * sw2N)) * sumMqSqN, wpEval];
          expMZ2E2 = N[3 * (4/3) * loop2N * (3 / (2 * sw2N * cw2N)) * sumMqSqN, wpEval];
          errZe2E2 = Abs[Coefficient[dZe2Val /. cNorm, Global`eps, -2]];
          errZe2E1 = Abs[Coefficient[dZe2Val /. cNorm, Global`eps, -1] - expZe2E1] / Abs[expZe2E1];
          errT2E2  = Abs[Coefficient[dT2Val  /. cNorm, Global`eps, -2] - expT2E2] / Abs[expT2E2];
          errMW2E2 = Abs[Coefficient[dMWsq2Val /. cNorm, Global`eps, -2] - expMW2E2] / Abs[expMW2E2];
          errMZ2E2 = Abs[Coefficient[dMZsq2Val /. cNorm, Global`eps, -2] - expMZ2E2] / Abs[expMZ2E2];
          errSW2E2 = Abs[Coefficient[dSW2Val /. cNorm, Global`eps, -2]];
          ctCheck["xi_" <> xiStr <> "_2L_dZe2_eps2_zero", errZe2E2 < 10^(-70), "abs=" <> ToString[N[errZe2E2, 8], InputForm]];
          ctCheck["xi_" <> xiStr <> "_2L_dZe2_eps1_jost_luttinger", errZe2E1 < 10^(-70), "rel=" <> ToString[N[errZe2E1, 8], InputForm]];
          ctCheck["xi_" <> xiStr <> "_2L_dT2_eps2_bphz", errT2E2 < 10^(-70), "rel=" <> ToString[N[errT2E2, 8], InputForm]];
          ctCheck["xi_" <> xiStr <> "_2L_dMWsq2_eps2_bphz", errMW2E2 < 10^(-70), "rel=" <> ToString[N[errMW2E2, 8], InputForm]];
          ctCheck["xi_" <> xiStr <> "_2L_dMZsq2_eps2_bphz", errMZ2E2 < 10^(-70), "rel=" <> ToString[N[errMZ2E2, 8], InputForm]];
          ctCheck["xi_" <> xiStr <> "_2L_dSW2_eps2_zero", errSW2E2 < 10^(-70), "abs=" <> ToString[N[errSW2E2, 8], InputForm]];
          Print["[STEP4] xi_Q=", xiStr, " 2L analytic UV-pole checks: dZe2_e2=", N[errZe2E2, 6],
            " dZe2_e1_rel=", N[errZe2E1, 6], " dT2_e2_rel=", N[errT2E2, 6],
            " dMW2_e2_rel=", N[errMW2E2, 6], " dMZ2_e2_rel=", N[errMZ2E2, 6], " dSW2_e2=", N[errSW2E2, 6]];
        ];

        (* 2L Mixed O(alpha * alpha_s) heavy-quark self-energies (b, t) with model-locked CT2 cross-terms *)
        Do[
          If[MemberQ[ctFermionTokens, qTok] && KeyExistsQ[ctFermionSpecs, qTok],
            Module[{spec = ctFermionSpecs[qTok], fTyp, fGen, mSym, mSymEff, mExact, mVal,
                    bareF, mixF, ct2F, bareFA, mixFA, ct2FA, bareAmps, mixAmps, ct2Amps,
                    chainHead, ncHead, cpHead, dsHead,
                    project4, ct2Comps, ct2Cross, famCompSums = {<||>, <||>, <||>, <||>},
                    mixGluonBuckets = {<||>, <||>, <||>, <||>}, mixEWBuckets = {<||>, <||>, <||>, <||>},
                    vL2, vR2, sL2, sR2, dvL2, dvR2, dsL2, dsR2, spuriousQ = True,
                    cVL2, cVR2, cSL2, dMf2Val, dZfL2Val, dZfR2Val},
              fTyp = spec["type"]; fGen = spec["gen"]; mSym = spec["mass"];
              mSymEff = mSym /. ctEqualMassCanonRules;
              mExact = ctExactMassMap[SymbolName[mSym]]; mVal = ctMassNumAssoc[mSym];

              bareF = FeynArts`InsertFields[top2LBare, {spec["field"]} -> {spec["field"]}, FeynArts`LastSelections -> {FeynArts`V[5]}];
              mixF = FeynArts`InsertFields[top1Lx1LCT, {spec["field"]} -> {spec["field"]}];
              ct2F = FeynArts`InsertFields[topTreeCT2, {spec["field"]} -> {spec["field"]}];
              bareFA = FeynArts`CreateFeynAmp[bareF, FeynArts`GaugeRules -> gRules];
              mixFA = FeynArts`CreateFeynAmp[mixF, FeynArts`GaugeRules -> gRules];
              ct2FA = FeynArts`CreateFeynAmp[ct2F, FeynArts`GaugeRules -> gRules];
              bareAmps = ctExtractAmps[bareFA];
              mixAmps = ctExtractAmps[mixFA];
              ct2Amps = ctExtractAmps[ct2FA];

              chainHead = Head[First@Cases[Join[ct2Amps, bareAmps, mixAmps], z_ /; ctHead[z, "FermionChain"], Infinity]];
              ncHead = Head[First[List @@ First@Cases[Join[ct2Amps, bareAmps, mixAmps], z_ /; ctHead[z, "FermionChain"], Infinity]]];
              cpHead = Head[First@Cases[Join[ct2Amps, bareAmps, mixAmps], z_ /; ctHead[z, "ChiralityProjector"], Infinity]];
              dsHead = Head[First@Cases[Join[ct2Amps, bareAmps, mixAmps], z_ /; ctHead[z, "DiracSlash"], Infinity]];

              project4[amp_, momR_] := Module[{base, kernels},
                If[TrueQ[amp === 0], Return[{0, 0, 0, 0}]];
                base = ctEvalSumsAndColour[((amp /. ctFAMassToLower) /. ctZeroLightQuarksRules) /. ctEqualMassCanonRules] /. momR;
                kernels = {
                  {ncHead[dsHead[ctKExt], cpHead[1]], 2*ctS},
                  {ncHead[dsHead[ctKExt], cpHead[-1]], 2*ctS},
                  {ncHead[cpHead[-1]], 2},
                  {ncHead[cpHead[1]], 2}
                };
                Table[
                  Module[{y},
                    y = base /. (c_ /; ctHead[c, "FermionChain"]) :>
                      FeynArts`MatrixTrace[k[[1]], Sequence @@ (List @@ c)[[2 ;; -2]]];
                    y = ctFinishLorentz[y];
                    Expand[(y /. ctBFMCouplingRules /. ctCleanIndicesAndCKM) / k[[2]]]
                  ],
                  {k, kernels}]
              ];

              (* Extract exact CT2 structure & 1L_EW x 1L_QCD cross-terms directly from SMbgfQCD_CMS_2Loop.mod! *)
              ct2Comps = Together[Total[(project4[#, ctMomRules1L] &) /@ ct2Amps]];
              cVL2 = ctLockNorm[Coefficient[ct2Comps[[1]], Global`dZfL2[fTyp, fGen, fGen]], wpEval];
              cVR2 = ctLockNorm[Coefficient[ct2Comps[[2]], Global`dZfR2[fTyp, fGen, fGen]], wpEval];
              cSL2 = ctLockNorm[Coefficient[ct2Comps[[3]], Global`dMf2[fTyp, fGen]], wpEval];
              If[cVL2 === 0, cVL2 = I];
              If[cVR2 === 0, cVR2 = I];
              If[cSL2 === 0, cSL2 = -I];

              (* Substitute all 1L CTs & zero out unknown 2L quark CTs to extract exact model-defined 1L x 1L cross-terms *)
              ct2Cross = Table[
                Module[{rawC = (ct2Comps[[k]] /. {
                          Global`dMf2[fTyp, fGen] -> 0,
                          Global`dZfL2[fTyp, fGen, fGen] -> 0,
                          Global`dZfR2[fTyp, fGen, fGen] -> 0
                        }) /. abissRuleList /. Normal[ctMassNumAssoc]},
                  Expand[N[Normal[Series[
                    Coefficient[Coefficient[Expand[rawC], Global`EL, 2], Global`GS, 2] * Global`EL^2 * Global`GS^2,
                    {Global`eps, 0, 1}]], wpEval]]
                ],
                {k, 4}
              ];

              (* Bare 2-loop O(EL^2 GS^2) quark self-energy diagrams (with content-addressed disk cache!) *)
              Module[{qFamHash, qFamCacheFile, cachedQFam, qFamHit = False, allKeys},
                qFamHash = StringTake[Hash[{"v2_qFamCompSums", qTok, bareAmps, ctZeroLightQuarksRules, ctEqualMassCanonRules}, "SHA256", "HexString"], 16];
                qFamCacheFile = FileNameJoin[{ctCacheDir, "qfamcomp_" <> qTok <> "_" <> qFamHash <> ".m"}];
                If[FileExistsQ[qFamCacheFile],
                  cachedQFam = Quiet[Check[Get[qFamCacheFile], $Failed]];
                  If[AssociationQ[cachedQFam] && KeyExistsQ[cachedQFam, "fam_masses"] && KeyExistsQ[cachedQFam, "fam_comp_sums"],
                    Do[ctEnsureLiteRed2LoopBasis[mV], {mV, Values[cachedQFam["fam_masses"]]}];
                    allKeys = DeleteDuplicates[Flatten[Keys /@ cachedQFam["fam_comp_sums"]]];
                    If[AllTrue[allKeys, KeyExistsQ[ct2LoopBasisCache, #] &],
                      famCompSums = cachedQFam["fam_comp_sums"];
                      qFamHit = True;
                    ];
                  ];
                ];
                If[!qFamHit,
                  Do[
                    Module[{expr = ((bareAmps[[idx]] /. ctFAMassToLower) /. ctZeroLightQuarksRules) /. ctEqualMassCanonRules, exPN, props, comps},
                      If[TrueQ[expr === 0] || FreeQ[expr, Global`EL] || FreeQ[expr, Global`GS], Continue[]];
                      exPN = ctExtractPropsAndNum[expr, ctMomRules2L];
                      If[!TrueQ[exPN["ok"]], Continue[]];
                      Do[
                        props = tPN["props"];
                        comps = project4[tPN["num"], ctMomRules2L];
                        Do[
                          Module[{cMix = Expand[Coefficient[Coefficient[comps[[k]], Global`EL, 2], Global`GS, 2] * Global`EL^2 * Global`GS^2], fMap},
                            If[cMix =!= 0,
                              fMap = reduce2LDiagram[cMix, props];
                              KeyValueMap[(famCompSums[[k]] = Append[famCompSums[[k]], #1 -> Lookup[famCompSums[[k]], #1, 0] + #2]) &, fMap];
                            ]
                          ],
                          {k, 4}
                        ];
                      , {tPN, exPN["terms"]}];
                    ],
                    {idx, Length[bareAmps]}
                  ];
                  allKeys = DeleteDuplicates[Flatten[Keys /@ famCompSums]];
                  Put[<|
                    "fam_masses" -> AssociationMap[ct2LoopBasisCache[#]["masses"] &, allKeys],
                    "fam_comp_sums" -> famCompSums
                  |>, qFamCacheFile];
                ];
              ];

              (* 1L x 1LCT mixed O(EL^2 GS^2) diagrams: split SYMBOLICALLY into Class I (gluon loop x EW CT1)
                 and Class II (EW loop x QCD CT1) AND bucket by base mass sector (keeping M_V and Sqrt[xi_Q]*M_V
                 in the same gauge-sector bucket!) so Together[] never merges unrelated bosons into one giant LCD! *)
              Do[
                Module[{exprRaw = ((mixAmps[[idx]] /. ctFAMassToLower) /. ctZeroLightQuarksRules) /. ctEqualMassCanonRules,
                        isGluonLoopQ, expr, exPN, props, comps, bKey},
                  If[TrueQ[exprRaw === 0], Continue[]];
                  isGluonLoopQ = !FreeQ[exprRaw, Global`GS];
                  expr = exprRaw /. If[isGluonLoopQ, ctZeroNonEWCT1Rules, ctZeroNonQCDCT1Rules];
                  If[TrueQ[expr === 0], Continue[]];
                  exPN = ctExtractPropsAndNum[expr, ctMomRules1L];
                  If[!TrueQ[exPN["ok"]], Continue[]];
                  Do[
                    props = tPN["props"];
                    comps = project4[tPN["num"], ctMomRules1L];
                    bKey = ToString[Sort[DeleteDuplicates[Select[
                      (Last /@ props) /. Times[_?NumericQ | Power[_, _?NumericQ], s_Symbol] :> s,
                      !TrueQ[# == 0] &
                    ]]], InputForm];
                    Do[
                      Module[{cTerm = If[isGluonLoopQ,
                                Expand[Coefficient[comps[[k]], Global`GS, 2] * Global`GS^2],
                                Expand[Coefficient[comps[[k]], Global`EL, 2] * Global`EL^2]
                              ], redTerm},
                        If[cTerm =!= 0,
                          redTerm = ctReduce1Loop2PtExpr[cTerm, props];
                          If[isGluonLoopQ,
                            mixGluonBuckets[[k]] = Append[mixGluonBuckets[[k]], bKey -> Lookup[mixGluonBuckets[[k]], bKey, 0] + redTerm],
                            mixEWBuckets[[k]] = Append[mixEWBuckets[[k]], bKey -> Lookup[mixEWBuckets[[k]], bKey, 0] + redTerm]
                          ]
                        ]
                      ],
                      {k, 4}
                    ];
                  , {tPN, exPN["terms"]}];
                ],
                {idx, Length[mixAmps]}
              ];

              (* Batch-evaluate all 4 Dirac components per 2L family (1 Kira DE + 1 AMFlow2 batch per family!) *)
              Module[{vals = {0, 0, 0, 0}, derivs = {0, 0, 0, 0}, allFKeys, fRes, projMix},
                projMix[ex_] := Expand[Coefficient[Coefficient[Expand[ex], Global`EL, 2], Global`GS, 2] * Global`EL^2 * Global`GS^2];
                allFKeys = DeleteDuplicates[Flatten[Keys /@ famCompSums]];
                Do[
                  fRes = eval2LFamilyBatch[
                    fKey,
                    Table[Lookup[famCompSums[[k]], fKey, 0], {k, 4}],
                    Simplify[mExact^2],
                    "m" <> qTok <> "2",
                    True
                  ];
                  If[!TrueQ[fRes["spurious_poles_zero"]], spuriousQ = False];
                  vals += fRes["vals"];
                  derivs += fRes["derivs"];
                , {fKey, allFKeys}];

                Do[
                  KeyValueMap[
                    Function[{bkKey, bkExpr},
                      Module[{bkOS = ctExpand1LoopOnShell[bkExpr, mSymEff^2, True, 3]},
                        If[!TrueQ[bkOS["spurious_poles_zero"]], spuriousQ = False];
                        vals[[k]] += projMix[ctEval1LoopNumeric[bkOS["val"], wpEval, ew1Rules]];
                        derivs[[k]] += projMix[ctEval1LoopNumeric[bkOS["deriv"], wpEval, ew1Rules]];
                      ]
                    ],
                    mixGluonBuckets[[k]]
                  ];
                  KeyValueMap[
                    Function[{bkKey, bkExpr},
                      Module[{bkOS = ctExpand1LoopOnShell[bkExpr, mSymEff^2, True, 3]},
                        If[!TrueQ[bkOS["spurious_poles_zero"]], spuriousQ = False];
                        vals[[k]] += projMix[ctEval1LoopNumeric[bkOS["val"], wpEval, qcd1Rules]];
                        derivs[[k]] += projMix[ctEval1LoopNumeric[bkOS["deriv"], wpEval, qcd1Rules]];
                      ]
                    ],
                    mixEWBuckets[[k]]
                  ];
                , {k, 4}];

                If[!FreeQ[{vals, derivs}, ctQ1 | ctQ2 | ctKExt | ctS | _ctA0Sym | _ctB0Sym],
                  ctFail["Unreduced symbol survived in 2L heavy quark " <> qTok]
                ];
                spuriousChecks["2L_fermion_" <> qTok <> "_at_mf2"] = spuriousQ;
                (* Include model-locked CT2 1L x 1L cross-terms directly in effective self-energy components! *)
                vL2 = Expand[(vals[[1]] + ct2Cross[[1]]) / cVL2];
                vR2 = Expand[(vals[[2]] + ct2Cross[[2]]) / cVR2];
                sL2 = Expand[(vals[[3]] + ct2Cross[[3]]) / cSL2];
                sR2 = Expand[(vals[[4]] + ct2Cross[[4]]) / cSL2];
                dvL2 = Expand[derivs[[1]] / cVL2];
                dvR2 = Expand[derivs[[2]] / cVR2];
                dsL2 = Expand[derivs[[3]] / cSL2];
                dsR2 = Expand[derivs[[4]] / cSL2];

                (* Exact 2-loop chiral Dirac on-shell solve (all 1L x 1L cross-terms from SMbgfQCD_CMS_2Loop.mod included in ct2Cross!) *)
                Module[{zSumHalf, zDiffHalf},
                  dMf2Val = Expand[(mVal/2)*(vL2 + vR2) - (1/2)*(sL2 + sR2)];
                  zSumHalf = Expand[-(vL2 + vR2)/2 - mVal^2*(dvL2 + dvR2) + mVal*(dsL2 + dsR2)];
                  zDiffHalf = Expand[-(vL2 - vR2)/2 + (sR2 - sL2)/(2*mVal)];
                  dZfL2Val = Expand[zSumHalf + zDiffHalf];
                  dZfR2Val = Expand[zSumHalf - zDiffHalf];
                ];

                ct2Map["dMf2_" <> qTok] = dMf2Val;
                ct2Map["dZfL2_" <> qTok] = dZfL2Val;
                ct2Map["dZfR2_" <> qTok] = dZfR2Val;
                abissRuleList = Join[abissRuleList, {
                  Global`dMf2[fTyp, fGen] -> dMf2Val,
                  Global`dZfL2[fTyp, fGen, fGen] -> dZfL2Val,
                  Global`dZfR2[fTyp, fGen, fGen] -> dZfR2Val,
                  Global`dMf2Mix[fTyp, fGen] -> dMf2Val,
                  Global`dZfL2Mix[fTyp, fGen, fGen] -> dZfL2Val,
                  Global`dZfR2Mix[fTyp, fGen, fGen] -> dZfR2Val
                }];
                Print["[STEP4] xi_Q=", xiStr, " 2L heavy quark ", qTok, " done (spuriousOK=", spuriousQ, ", families=", Length[allFKeys], ")"];
              ];
            ]
          ],
          {qTok, {"b", "t"}}
        ];
      ]
    ];

    (* Export ABISS-compatible Wolfram counterterm rule dictionary for this xi_Q *)
    rulesOutPath = FileNameJoin[{ctOutDir, "cms_2loop_ct_rules_xi" <> StringReplace[xiStr, "/" -> "_"] <> ".m"}];
    Put[
      <|
        "xi_Q" -> xiStr,
        "working_precision" -> ctWP,
        "alpha_scheme" -> ctAlphaScheme,
        "dZH_convention" -> "BGF_doublet_ZPhi_eq_ZW_mw0sq_over_mwsq",
        "dZAZ_convention" -> "FeynArts_SMbgf_plus_2_dCWsq_over_cw_sw",
        "rules_eps" -> abissRuleList,
        "rules_epsilon" -> (abissRuleList /. Global`eps -> Global`\[Epsilon])
      |>,
      rulesOutPath
    ];

    ctCheck["xi_" <> xiStr <> "_all_spurious_poles_cancelled",
      AllTrue[Values[spuriousChecks], TrueQ]];
    ctCheck["xi_" <> xiStr <> "_zero_illegal_re_im_conjugate", !illegalCMS];

    ctRawByXi[xiStr] = <|"ct1" -> ct1Map, "ct2" -> ct2Map|>;
    ctAllResultsByXi[xiStr] = <|
      "xi_Q" -> xiStr,
      "has_illegal_real_part_or_conjugate" -> illegalCMS,
      "spurious_pole_checks" -> spuriousChecks,
      "abiss_ct_rules_path" -> rulesOutPath,
      "counterterms_1l" -> AssociationMap[ctSeriesToJSON[ct1Map[#], -1, 1, 78] &, Keys[ct1Map]],
      "counterterms_2l_mixed" -> AssociationMap[ctSeriesToJSON[ct2Map[#], -2, 1, 78] &, Keys[ct2Map]]
    |>;
  ],
  {xiStr, ctXiValues}
];

(* Cross-xi_Q physical gauge invariance checks (when >= 2 xi_Q values evaluated, e.g. xi_Q = 1 vs 2):
   In PRTS + BGF, dZe1, dSW1, dCW1, dMWsq1/mw^2 - dMZsq1/mz^2, dZAA1, dZAZ1, dZZZ1, dZW1 are strictly xi_Q-independent,
   and all 2L mixed O(alpha*alpha_s) boson CTs are strictly xi_Q-independent! *)
If[Length[ctXiValues] >= 2,
  Module[{x1 = ctXiValues[[1]], x2 = ctXiValues[[2]],
          mw2Ref = ctMassNumAssoc[Global`mw]^2, mz2Ref = ctMassNumAssoc[Global`mz]^2,
          maxDiffZe1, maxDiffSW1, maxDiffMWZRatio1, maxDiff2LBoson = 0, invKeys2L},
    maxDiffZe1 = Max[Table[
      Abs[Coefficient[(ctRawByXi[x1]["ct1"]["dZe1"] - ctRawByXi[x2]["ct1"]["dZe1"]) /. {Global`EL -> 1, Global`GS -> 1}, Global`eps, p]],
      {p, -1, 1}]];
    maxDiffSW1 = Max[Table[
      Abs[Coefficient[(ctRawByXi[x1]["ct1"]["dSW1"] - ctRawByXi[x2]["ct1"]["dSW1"]) /. {Global`EL -> 1, Global`GS -> 1}, Global`eps, p]],
      {p, -1, 1}]];
    maxDiffMWZRatio1 = Max[Table[
      Abs[Coefficient[
        ((ctRawByXi[x1]["ct1"]["dMWsq1"]/mw2Ref - ctRawByXi[x1]["ct1"]["dMZsq1"]/mz2Ref) -
         (ctRawByXi[x2]["ct1"]["dMWsq1"]/mw2Ref - ctRawByXi[x2]["ct1"]["dMZsq1"]/mz2Ref)) /. {Global`EL -> 1, Global`GS -> 1},
        Global`eps, p]],
      {p, -1, 1}]];
    ctCheck["xi_invariance_1L_dZe1", maxDiffZe1 < 10^(-72), "max_diff=" <> ToString[N[maxDiffZe1, 10], InputForm]];
    ctCheck["xi_invariance_1L_dSW1", maxDiffSW1 < 10^(-70), "max_diff=" <> ToString[N[maxDiffSW1, 10], InputForm]];
    ctCheck["xi_invariance_1L_dMWsq_over_mw2_minus_dMZsq_over_mz2", maxDiffMWZRatio1 < 10^(-70), "max_diff=" <> ToString[N[maxDiffMWZRatio1, 10], InputForm]];
    If[MemberQ[ctOrders, "2L_MIXED_EW_QCD"],
      invKeys2L = {"dT2", "dZe2", "dMWsq2", "dMZsq2", "dMHsq2", "dSW2", "dCW2", "dZAA2", "dZAZ2", "dZZZ2", "dZW2", "dZH2"};
      maxDiff2LBoson = Max[Flatten[Table[
        Table[
          Module[{c1 = Coefficient[ctRawByXi[x1]["ct2"][k] /. {Global`EL -> 1, Global`GS -> 1}, Global`eps, p],
                  c2 = Coefficient[ctRawByXi[x2]["ct2"][k] /. {Global`EL -> 1, Global`GS -> 1}, Global`eps, p]},
            Abs[c1 - c2] / Max[1, Abs[c1], Abs[c2]]
          ],
          {p, -2, 1}],
        {k, invKeys2L}]]];
      ctCheck["xi_invariance_2L_mixed_bosons", maxDiff2LBoson < 10^(-70), "max_rel_diff=" <> ToString[N[maxDiff2LBoson, 10], InputForm]];
    ];
    ctReport["xi_q_invariance_checks"] = <|
      "xi_pair" -> {x1, x2},
      "max_diff_1L_dZe1" -> ToString[N[maxDiffZe1, 12], InputForm],
      "max_diff_1L_dSW1" -> ToString[N[maxDiffSW1, 12], InputForm],
      "max_diff_1L_dMWsq_over_mw2_minus_dMZsq_over_mz2" -> ToString[N[maxDiffMWZRatio1, 12], InputForm],
      "max_rel_diff_2L_mixed_bosons" -> ToString[N[maxDiff2LBoson, 12], InputForm]
    |>;
  ]
];

ctReport["results_by_xi_q"] = ctAllResultsByXi;
ctWriteJSON[FileNameJoin[{ctOutDir, "cms_2loop_ct_dict.json"}], ctAllResultsByXi];

ctReport["passed"] = AllTrue[ctReport["checks"], TrueQ[#["passed"]] &];
ctWriteReport[];
Exit[If[TrueQ[ctReport["passed"]], 0, 2]];
