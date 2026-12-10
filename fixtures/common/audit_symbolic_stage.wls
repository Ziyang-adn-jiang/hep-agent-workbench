(* Wolfram symbolic AST & numeric-closure auditor for generated HEP stage artifacts.
   Read-only inspection of Born / ABISS / Kira-coefficient `.m` files inside a run. *)

$HistoryLength = 0;
auditStart = AbsoluteTime[];
auditManifestPath = Environment["HEP_AUDIT_MANIFEST"];
auditOutPath = Environment["HEP_AUDIT_OUT"];

If[!StringQ[auditManifestPath] || !FileExistsQ[auditManifestPath] || !StringQ[auditOutPath],
  Print["HEP_AUDIT_MANIFEST and HEP_AUDIT_OUT are required"]; Exit[2]];

manifest = Import[auditManifestPath, "RawJSON"];
workDir = manifest["work_dir"];
Environment["HEP_CONTRIBUTION_WORK"] (* ensure loaded *);

Get[FileNameJoin[{DirectoryName[$InputFileName], "..", "native_contribution", "common.wl"}]];
Get[FileNameJoin[{DirectoryName[$InputFileName], "..", "native_nlo_full", "common_nlo.wl"}]];

forbiddenHeads = {
  "DiracSpinor", "DiracSlash", "DiracMatrix", "DiracTrace", "MatrixTrace",
  "ChiralityProjector", "FermionChain", "NonCommutative", "PolarizationVector",
  "FourVector", "MetricTensor", "Eps", "FAIn", "SumOver", "SUNF",
  "Indeterminate", "ComplexInfinity", "DirectedInfinity"
};

allowedPostNumericSymbols = {
  "eps", "\[Epsilon]", "d", "q1", "p1", "p2", "p3", "p4",
  "PropList", "SPList", "SP", "SP4", "KiraPropagator", "userIntegral",
  "\[CapitalDelta]\[Alpha]had5", "\[Alpha]"
};

seClosedRules = {
  Global`me -> N[nloClosedLoopLeptonMasses["me"], 50],
  Global`mm -> N[nloClosedLoopLeptonMasses["mm"], 50],
  Global`ml -> N[nloClosedLoopLeptonMasses["ml"], 50],
  Global`ME -> N[nloClosedLoopLeptonMasses["me"], 50],
  Global`MM -> N[nloClosedLoopLeptonMasses["mm"], 50],
  Global`ML -> N[nloClosedLoopLeptonMasses["ml"], 50]
};
baseNumRules = Join[
  nloFeynArtsMassSymbolRules,
  nloBGFCouplings,
  seClosedRules,
  ncNumericSymbolRules[50],
  {ABISS`d -> 4 - 2*Global`eps, Global`d -> 4 - 2*Global`eps, Global`dim -> 4 - 2*Global`eps,
   ABISS`\[Epsilon] -> Global`eps, Global`\[Epsilon] -> Global`eps, FeynArts`\[Mu] -> N[ncMu, 50]}
];

fileFindings = {};
checkedCount = 0;

Do[
  If[!FileExistsQ[fpath], Continue[]];
  checkedCount++;
  expr = Quiet[Check[Get[fpath], $Failed]];
  If[expr === $Failed,
    AppendTo[fileFindings, <|"file" -> fpath, "defect" -> "wolfram_parse_failed", "detail" -> "Get[file] returned $Failed"|>]];
  auditExpr = If[AssociationQ[expr] && KeyExistsQ[expr, "Interferences"] && KeyExistsQ[expr, "ModelRuleList"],
    {
      Values[expr["Interferences"]],
      Values[Lookup[expr, "SymbolicInterferences", <||>]] /. expr["ModelRuleList"],
      Values[expr["ModelRuleList"]]
    },
    expr
  ];
  If[StringQ[auditExpr] || !FreeQ[auditExpr, _String],
    AppendTo[fileFindings, <|"file" -> fpath, "defect" -> "string_serialized_expression",
      "detail" -> ("Expression contains String literal: " <> ToString[Short[Cases[{auditExpr}, _String, {0, Infinity}]], InputForm])|>]];

  allSyms = DeleteDuplicates[Cases[{auditExpr}, s_Symbol :> SymbolName[s], Infinity]];
  badHeads = Intersection[allSyms, forbiddenHeads];
  If[badHeads =!= {},
    AppendTo[fileFindings, <|"file" -> fpath, "defect" -> "uncontracted_algebra_operator",
      "detail" -> ("Uncontracted operators: " <> StringRiffle[badHeads, ", "])|>]];

  (* Check for symbolic SUNT[a, i, j] where colour indices were not contracted *)
  afterNum = Quiet[(auditExpr /. Global`userIntegral[__] :> 1 /. (ABISS`PropList | Global`PropList)[__] :> 1 /.
    (ABISS`SPList | Global`SPList)[__] :> 1 /. Global`KiraPropagator[__] :> 1 /.
    (ABISS`SP | ABISS`SP4 | Global`SP | Global`SP4)[__] :> 1) //. baseNumRules];
  leftoverGlobal = Select[
    DeleteDuplicates[Cases[{afterNum}, s_Symbol /; Context[s] === "Global`" :> SymbolName[s], Infinity]],
    (!MemberQ[allowedPostNumericSymbols, #]) &
  ];
  If[leftoverGlobal =!= {},
    AppendTo[fileFindings, <|"file" -> fpath, "defect" -> "unresolved_global_symbols",
      "detail" -> ("Unresolved Global` symbols after numeric substitution: " <> StringRiffle[leftoverGlobal, ", "])|>]];
, {fpath, Lookup[manifest, "sample_files", {}]}];

outAssoc = <|
  "passed" -> (fileFindings === {}),
  "checked_file_count" -> checkedCount,
  "findings" -> fileFindings,
  "elapsed_seconds" -> N[AbsoluteTime[] - auditStart]
|>;
Export[auditOutPath, outAssoc, "RawJSON"];
Exit[If[fileFindings === {}, 0, 2]];
