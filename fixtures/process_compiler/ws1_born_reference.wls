(* WS-1 Universal Born Reference Calculator (AbissBackend thin adapter).
   Computes exact tree-level Born squared amplitude |M_Born|^2 via ABISS`AmpSquare
   (with multi-vector polarization mom1===mom2 + CMS complex-pole guard), evaluates
   at the declared kinematic point to >= working_digits precision, and exports a
   backend-agnostic canonical Born reference JSON + canonical .m expression. *)

Get[FileNameJoin[{DirectoryName[$InputFileName], "ws1_common.wl"}]];

bornStart = AbsoluteTime[];
reqPath = Environment["HEP_WS1_BORN_REQ"];
repPath = Environment["HEP_WS1_BORN_REP"];
If[(!StringQ[reqPath] || StringLength[reqPath] == 0) && Length[$ScriptCommandLine] >= 2, reqPath = $ScriptCommandLine[[2]]];
If[(!StringQ[repPath] || StringLength[repPath] == 0) && Length[$ScriptCommandLine] >= 3, repPath = $ScriptCommandLine[[3]]];

failBorn[msg_String] := (
  If[StringQ[repPath] && StringLength[repPath] > 0,
    ws1WriteJSON[repPath, <|"passed" -> False, "error" -> msg, "elapsed_seconds" -> N[AbsoluteTime[] - bornStart]|>]
  ];
  Print["WS1_BORN_ERROR: ", msg];
  Exit[2]
);

If[!StringQ[reqPath] || !FileExistsQ[reqPath], failBorn["Missing request JSON: " <> ToString[reqPath]]];
requestSHA = ws1FileSHA[reqPath];
req = ws1ReadJSON[reqPath];
If[!AssociationQ[req], failBorn["Invalid request JSON: " <> reqPath]];
spec = Lookup[req, "spec", $Failed];
If[!AssociationQ[spec], failBorn["Request JSON missing valid 'spec'"]];
manifest = ws1ReadJSON[Lookup[req, "manifest_path", ""]];
If[!AssociationQ[manifest], failBorn["Invalid or missing manifest JSON"]];
scopeErr = ws1ValidateScopeBoundaries[spec, Lookup[manifest, "particle_introspection", {}]];
If[StringQ[scopeErr], failBorn[scopeErr]];

workDir = req["work_dir"];
stageDir = FileNameJoin[{workDir, "abiss_born_stage"}];
CreateDirectory[stageDir, CreateIntermediateDirectories -> True];

rt = ws1LoadRuntimeAndModel[
  req["abiss_m"],
  req["model_path"],
  req["generic_model_path"],
  stageDir,
  Lookup[spec["physics_scheme"], "mass_scheme", "complex_mass_scheme"]
];
If[rt === $Failed, failBorn["Failed to load model/Abiss runtime"]];

discStage = Quiet[Check[Get[req["discovery_stage_file"]], $Failed]];
If[!AssociationQ[discStage], failBorn["Missing or invalid discovery_stage.m"]];
prcExpr = discStage["prc_expr"];
$ws1ProcessExpr = prcExpr;
bornAmps = discStage["born_amps"];
zeroMassRules = discStage["zero_mass_rules"];

(* Configure exact external leg kinematics dynamically from manifest["zero_mass_policy"] *)
legMasses = manifest["zero_mass_policy"]["active_external_leg_masses"];
If[!ListQ[legMasses] || Length[legMasses] != 4, failBorn["active_external_leg_masses must have 4 entries"]];
mSymForLeg[idx_Integer] := Module[{ms = legMasses[[idx]]["effective_mass_symbol"]},
  If[ms === "0", 0, Symbol["Global`" <> ms]]
];
m1 = mSymForLeg[1]; m2 = mSymForLeg[2]; m3 = mSymForLeg[3]; m4 = mSymForLeg[4];

legSpinorZeroRules = Flatten[{
  If[m1 === 0, {(z_ /; ws1IsHead[z, "DiracSpinor"] && !FreeQ[z[[1]], (f_ /; ws1IsHead[f, "FourMomentum"] && Length[f] == 2 && SymbolName[f[[1]]] === "Incoming" && f[[2]] == 1)]) :> ReplacePart[z, 2 -> 0]}, {}],
  If[m2 === 0, {(z_ /; ws1IsHead[z, "DiracSpinor"] && !FreeQ[z[[1]], (f_ /; ws1IsHead[f, "FourMomentum"] && Length[f] == 2 && SymbolName[f[[1]]] === "Incoming" && f[[2]] == 2)]) :> ReplacePart[z, 2 -> 0]}, {}],
  If[m3 === 0, {(z_ /; ws1IsHead[z, "DiracSpinor"] && !FreeQ[z[[1]], (f_ /; ws1IsHead[f, "FourMomentum"] && Length[f] == 2 && SymbolName[f[[1]]] === "Outgoing" && f[[2]] == 1)]) :> ReplacePart[z, 2 -> 0]}, {}],
  If[m4 === 0, {(z_ /; ws1IsHead[z, "DiracSpinor"] && !FreeQ[z[[1]], (f_ /; ws1IsHead[f, "FourMomentum"] && Length[f] == 2 && SymbolName[f[[1]]] === "Outgoing" && f[[2]] == 2)]) :> ReplacePart[z, 2 -> 0]}, {}]
}];

spinOrd = Lookup[spec["physics_scheme"], "spinor_ordering", "ordering_ii"];
ws1WriteAbissInputFiles[stageDir, prcExpr, {m1, m2, m3, m4}, {Global`q1}];
ws1AbissSym["ImportInput"][];
ws1ApplySpinorOrdering[spinOrd];
ws1AbissSym["SetZeroMassParticles"][zeroMassRules];

spinAvg = TrueQ[Lookup[spec["physics_scheme"], "spin_average_initial", True]];
colAlg = TrueQ[Lookup[spec["backend"], "colour_algebra", False]];
nInLegs = Length[spec["reaction"]["initial"]];
inFixedIdx = If[spinOrd === "ordering_i", 1, nInLegs];
genOpt[fn_, name_] := First@Cases[Options[fn], Rule[k_, _] /; SymbolName[k] == name :> k];
bornAmpSquareOpts = If[$ws1IsOceaNNAbiss,
  {Abiss`MeanOverInitialState -> spinAvg, Global`ColourAlgebra -> colAlg},
  Module[{fInDef, fInCut, optFIn, optFInt},
    fInDef = First[Cases[Options[ws1AbissSym["AmpSquare"]], Rule[k_, v_] /; SymbolName[k] == "FixedPointChoiceIn" :> v]];
    fInCut = ReplacePart[fInDef, 2 -> inFixedIdx];
    optFIn = genOpt[ws1AbissSym["AmpSquare"], "FixedPointChoiceIn"];
    optFInt = genOpt[ws1AbissSym["AmpSquare"], "FixedPointChoiceInternal"];
    {ws1AbissSym["MeanOverInitialState"] -> spinAvg, ws1AbissSym["ColourAlgebra"] -> colAlg, optFIn -> fInCut, optFInt -> fInCut}
  ]
];
nB = Length[bornAmps];

zeroOutVanishingBornChains[expr_] := expr //. {
  (z_ /; (ws1IsHead[z, "FermionChain"] || ws1IsHead[z, "MatrixTrace"] || ws1IsHead[z, "NonCommutative"]) && MemberQ[List @@ z, 0]) :> 0
};
bornZeroed = (zeroOutVanishingBornChains[(ws1ExpandGenerationSums[ws1EvalColorAlgebra[#, colAlg, False]] /. legSpinorZeroRules) /. zeroMassRules] &) /@ bornAmps;
bornSqRaw = 0;
pairTable = {};
Do[
  Module[{val},
    val = If[TrueQ[bornZeroed[[i]] === 0] || TrueQ[bornZeroed[[j]] === 0],
      0,
      ws1AmpSquare[bornZeroed[[i]], bornZeroed[[j]], Sequence @@ bornAmpSquareOpts]
    ];
    If[!FreeQ[val, Global`ws1UnsupportedVectorPolarization | Global`ws1UnsupportedVectorMass],
      failBorn["Unsupported external vector polarization encountered in Born AmpSquare ([A-ACCEPT-3])"]
    ];
    bornSqRaw += val;
    AppendTo[pairTable, <|"i" -> i, "j" -> j, "nonzero" -> (!TrueQ[val === 0])|>];
  ],
  {i, 1, nB}, {j, 1, nB}
];

(* Sanitize to backend-agnostic canonical expression *)
bornCanon = ws1SanitizeToCanonicalIR[bornSqRaw, 4, (ToString[#1] &) &];
bornExprPath = FileNameJoin[{workDir, "canonical_born_squared.m"}];
Export[bornExprPath, ws1FormatCanonicalExpr[bornCanon] <> "\n", "Text"];

(* Evaluate at declared kinematic point & masses to working_digits precision *)
wp = Max[80, Round[Lookup[spec["precision_policy"], "working_digits", 95]]];
kinRules = KeyValueMap[Symbol["Global`" <> #1] -> SetPrecision[ws1ParseExpr[#2], wp + 20] &,
  Lookup[spec["kinematics"], "mandelstam_point", <||>]];
massMap = Lookup[spec["physics_scheme"], "masses_GeV", <||>];
massRules = Flatten[KeyValueMap[
  Function[{k, v},
    Module[{nv = SetPrecision[ws1ParseExpr[v], wp + 20]},
      {
        Symbol["Global`" <> k] -> nv,
        Symbol["Global`" <> k <> "C"] -> Conjugate[nv]
      }
    ]
  ],
  massMap
]];
coupRules = KeyValueMap[Symbol["Global`" <> #1] -> SetPrecision[ws1ParseExpr[#2], wp + 20] &,
  Lookup[spec["physics_scheme"], "couplings", <|"EL" -> "1", "GS" -> "1"|>]];

mwV = SetPrecision[ws1ParseExpr[Lookup[massMap, "mw", "80"]], wp + 20];
mzV = SetPrecision[ws1ParseExpr[Lookup[massMap, "mz", "91"]], wp + 20];
cwV = mwV / mzV;
swV = Sqrt[1 - cwV^2];
ewRules = {
  Global`cw -> cwV, Global`cwC -> Conjugate[cwV],
  Global`sw -> swV, Global`swC -> Conjugate[swV],
  Global`IndexDelta[__] -> 1,
  Global`CKM[__] -> 1, Global`CKMC[__] -> 1
};

numSub = Join[kinRules, massRules, coupRules, ewRules];
bornSeries = Normal[Series[bornCanon //. numSub, {Global`eps, 0, 2}]];
bornEps0 = Coefficient[bornSeries, Global`eps, 0];
bornMag = Abs[bornEps0];
bornNonZero = NumericQ[bornMag] && TrueQ[bornMag > 10^-20];

fmtHigh[x_] := Module[{nx = SetPrecision[x, 45], s},
  s = ToString[nx, InputForm];
  StringReplace[s, {RegularExpression["`[0-9.]+"] -> "", "*^" -> "e", " " -> ""}]
];

shaAfter = FileHash[req["model_path"], "SHA256", "HexString"];
passed = bornNonZero && (shaAfter === rt["model_sha256_before"]);

ws1WriteJSON[repPath, <|
  "request_sha256" -> requestSHA,
  "outputs_sha256" -> AssociationMap[ws1FileSHA, {bornExprPath}],
  "schema_version" -> "hep_agent.canonical_born_reference.v1",
  "passed" -> passed,
  "spec_id" -> spec["spec_id"],
  "born_diagram_count" -> nB,
  "pair_table" -> pairTable,
  "born_expression_path" -> bornExprPath,
  "born_eps0_re" -> fmtHigh[Re[bornEps0]],
  "born_eps0_im" -> fmtHigh[Im[bornEps0]],
  "born_eps0_abs" -> fmtHigh[bornMag],
  "working_digits" -> wp,
  "zero_mod_edit_verified" -> (shaAfter === rt["model_sha256_before"]),
  "elapsed_seconds" -> N[AbsoluteTime[] - bornStart]
|>];

Exit[If[TrueQ[passed], 0, 2]];
