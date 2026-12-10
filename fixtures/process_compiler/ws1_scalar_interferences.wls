(* WS-1 Universal Scalar Interference Generator & Abiss -> Canonical IR Exit Converter (G1-3).
   - Supports OceaNN/Abiss (v1.0.0.beta) natively (including {prefactor, diagram} 2-tuples and
     abiss_output/dim{4,6,8}) with dynamic fallback compatibility for legacy/mock ABISS` stubs.
   - Supports single-process mode ("full") AND deterministic multi-core sharded execution
     ("shard_step_a" -> "complete_families" -> "shard_step_b" -> "finalize_ir").
   - Converts EVERY userIntegral[topo, concreteMasses, idx...] -> CanonInt["family_id", {idx...}]
     and strips ALL Abiss`*, ABISS`*, FeynArts`*, FormCalc`* symbols at the exit boundary.
   - Verifies exact symbolic inverse-propagator roundtrip residual === 0 for EVERY CanonInt! *)

Get[FileNameJoin[{DirectoryName[$InputFileName], "ws1_common.wl"}]];

intStart = AbsoluteTime[];
runMode = "unknown";
reqPath = Environment["HEP_WS1_INTERF_REQ"];
repPath = Environment["HEP_WS1_INTERF_REP"];
If[(!StringQ[reqPath] || StringLength[reqPath] == 0) && Length[$ScriptCommandLine] >= 2, reqPath = $ScriptCommandLine[[2]]];
If[(!StringQ[repPath] || StringLength[repPath] == 0) && Length[$ScriptCommandLine] >= 3, repPath = $ScriptCommandLine[[3]]];

failInterf[msg_String] := (
  If[StringQ[repPath] && StringLength[repPath] > 0,
    ws1WriteJSON[repPath, <|"passed" -> False, "mode" -> runMode, "error" -> msg, "elapsed_seconds" -> N[AbsoluteTime[] - intStart]|>]
  ];
  Print["WS1_INTERF_ERROR: ", msg];
  Exit[2]
);

If[!StringQ[reqPath] || !FileExistsQ[reqPath], failInterf["Missing request JSON: " <> ToString[reqPath]]];
requestSHA = ws1FileSHA[reqPath];
req = ws1ReadJSON[reqPath];
If[!AssociationQ[req], failInterf["Invalid or corrupted request JSON: " <> reqPath]];

runMode = Lookup[req, "mode", "full"];
spec = Lookup[req, "spec", $Failed];
If[!AssociationQ[spec], failInterf["Request JSON missing valid 'spec' object"]];
manifest = ws1ReadJSON[Lookup[req, "manifest_path", ""]];
If[!AssociationQ[manifest], failInterf["Invalid or missing canonical_diagrams_manifest.json"]];

scopeErr = ws1ValidateScopeBoundaries[spec, Lookup[manifest, "particle_introspection", {}]];
If[StringQ[scopeErr], failInterf[scopeErr]];

irRootDir = req["ir_root_dir"];
scratchDir = req["scratch_dir"];
shardIndex = Round[Lookup[req, "shard_index", 0]];
numShards = Max[1, Round[Lookup[req, "num_shards", 1]]];
shardWorkDir = Lookup[req, "shard_work_dir", scratchDir];

CreateDirectory[scratchDir, CreateIntermediateDirectories -> True];
CreateDirectory[shardWorkDir, CreateIntermediateDirectories -> True];
interfBaseDir = FileNameJoin[{irRootDir, "canonical_scalar_interferences"}];
roundtripRefDir = FileNameJoin[{scratchDir, "roundtrip_reference"}];
CreateDirectory[roundtripRefDir, CreateIntermediateDirectories -> True];

rtWorkDir = If[MemberQ[{"shard_step_a", "shard_step_b"}, runMode], shardWorkDir, scratchDir];
rt = ws1LoadRuntimeAndModel[
  req["abiss_m"],
  req["model_path"],
  req["generic_model_path"],
  rtWorkDir,
  Lookup[spec["physics_scheme"], "mass_scheme", "complex_mass_scheme"]
];
If[rt === $Failed, failInterf["Failed to load clean-room model / Abiss runtime"]];
$NumberMarks = True;

abissOutSubdir = If[$ws1IsOceaNNAbiss, "abiss_output", "kira_input"];

loopOrder = Round[spec["perturbative_order"]["loop_order"]];
dimChannels = Sort[Round /@ Lookup[spec["backend"], "dimension_channels", {4, 6, 8}]];
spinAvg = TrueQ[Lookup[spec["physics_scheme"], "spin_average_initial", True]];
colAlg = TrueQ[Lookup[spec["backend"], "colour_algebra", False]];
xiStr = Lookup[spec["physics_scheme"], "quantum_gauge_xi", "1"];
xiVal = ws1ParseExpr[xiStr];
spinOrd = Lookup[spec["physics_scheme"], "spinor_ordering", "ordering_ii"];
nInLegs = Length[spec["reaction"]["initial"]];
inFixedIdx = If[spinOrd === "ordering_i", 1, nInLegs];
retainClosed = TrueQ[Lookup[spec["model"], "retain_closed_fermion_masses", True]];

precompBundle = None;
If[runMode === "shard_step_a" && StringQ[Lookup[req, "precompiled_bundle_path", ""]] &&
   StringLength[Lookup[req, "precompiled_bundle_path", ""]] > 0,
  Module[{bPath = req["precompiled_bundle_path"], expBSha = Lookup[req, "precompiled_bundle_sha256", ""], loadedVal},
    If[!FileExistsQ[bPath],
      failInterf["Missing Phase-0 precompiled bundle: " <> bPath]
    ];
    If[!StringQ[expBSha] || StringLength[expBSha] == 0 || ws1FileSHA[bPath] =!= expBSha,
      failInterf["SHA-256 mismatch on Phase-0 precompiled bundle: " <> bPath]
    ];
    Clear[$ws1StepAPrecompiledBundle];
    loadedVal = Quiet[Check[Get[bPath], $Failed]];
    precompBundle = If[AssociationQ[$ws1StepAPrecompiledBundle], $ws1StepAPrecompiledBundle, loadedVal];
    If[!AssociationQ[precompBundle],
      failInterf["Corrupted Phase-0 precompiled bundle: " <> bPath]
    ];
    If[Lookup[precompBundle, "precompile_key_sha256", ""] =!= Lookup[req, "precompile_key_sha256", ""] ||
       Lookup[precompBundle, "spec_sha256", ""] =!= Lookup[req, "spec_sha256", ""] ||
       Lookup[precompBundle, "manifest_sha256", ""] =!= Lookup[req, "manifest_sha256", ""] ||
       Lookup[precompBundle, "discovery_stage_sha256", ""] =!= Lookup[req, "discovery_stage_sha256", ""] ||
       ToLowerCase[ToString[Lookup[precompBundle, "model_sha256", ""]]] =!= ToLowerCase[ToString[rt["model_sha256_before"]]] ||
       ToLowerCase[ToString[Lookup[precompBundle, "generic_model_sha256", ""]]] =!= ToLowerCase[ToString[rt["generic_sha256"]]] ||
       Lookup[precompBundle, "abiss_sha256", ""] =!= Lookup[req, "abiss_sha256", ""] ||
       Lookup[precompBundle, "ws1_common_sha256", ""] =!= Lookup[req, "ws1_common_sha256", ""] ||
       ToString[Lookup[precompBundle, "xi_Q", ""]] =!= ToString[xiStr] ||
       Lookup[precompBundle, "spinor_ordering", ""] =!= spinOrd,
      failInterf["Provenance mismatch inside Phase-0 precompiled bundle: " <> bPath]
    ];
    prcExpr = precompBundle["prc_expr"];
    $ws1ProcessExpr = prcExpr;
    bornAmps = {};
    zeroMassRules = precompBundle["zero_mass_rules"];
  ],
  discStage = Quiet[Check[Get[req["discovery_stage_file"]], $Failed]];
  If[!AssociationQ[discStage], failInterf["Invalid or missing discovery_stage.m"]];
  prcExpr = discStage["prc_expr"];
  $ws1ProcessExpr = prcExpr;
  bornAmps = discStage["born_amps"];
  zeroMassRules = discStage["zero_mass_rules"];
];

(* Configure external kinematics dynamically from manifest["zero_mass_policy"] *)
legMasses = manifest["zero_mass_policy"]["active_external_leg_masses"];
If[!ListQ[legMasses] || Length[legMasses] != 4,
  failInterf["active_external_leg_masses must have exactly 4 entries for 2 -> 2 reaction"]
];
mSymForLeg[idx_Integer] := Module[{ms = legMasses[[idx]]["effective_mass_symbol"]},
  If[ms === "0", 0, Symbol["Global`" <> ms]]
];
m1 = mSymForLeg[1]; m2 = mSymForLeg[2]; m3 = mSymForLeg[3]; m4 = mSymForLeg[4];

(* Per-leg external spinor zeroing rules: ONLY zero spinors whose effective_mass_symbol == "0",
   NEVER clobbering massive incoming or massive outgoing fermion spinors ([A-P0-7])! *)
legSpinorZeroRules = Flatten[{
  If[m1 === 0, {(z_ /; ws1IsHead[z, "DiracSpinor"] && !FreeQ[z[[1]], (f_ /; ws1IsHead[f, "FourMomentum"] && Length[f] == 2 && SymbolName[f[[1]]] === "Incoming" && f[[2]] == 1)]) :> ReplacePart[z, 2 -> 0]}, {}],
  If[m2 === 0, {(z_ /; ws1IsHead[z, "DiracSpinor"] && !FreeQ[z[[1]], (f_ /; ws1IsHead[f, "FourMomentum"] && Length[f] == 2 && SymbolName[f[[1]]] === "Incoming" && f[[2]] == 2)]) :> ReplacePart[z, 2 -> 0]}, {}],
  If[m3 === 0, {(z_ /; ws1IsHead[z, "DiracSpinor"] && !FreeQ[z[[1]], (f_ /; ws1IsHead[f, "FourMomentum"] && Length[f] == 2 && SymbolName[f[[1]]] === "Outgoing" && f[[2]] == 1)]) :> ReplacePart[z, 2 -> 0]}, {}],
  If[m4 === 0, {(z_ /; ws1IsHead[z, "DiracSpinor"] && !FreeQ[z[[1]], (f_ /; ws1IsHead[f, "FourMomentum"] && Length[f] == 2 && SymbolName[f[[1]]] === "Outgoing" && f[[2]] == 2)]) :> ReplacePart[z, 2 -> 0]}, {}]
}];

zeroedMassSymbols = Lookup[manifest["zero_mass_policy"], "zeroed_mass_symbols", {}];
specMassesGeV = Lookup[spec["physics_scheme"], "masses_GeV", <||>];
explicitZeroSpecMasses = Select[
  DeleteDuplicates[Join[zeroedMassSymbols, Keys[specMassesGeV]]],
  (StringTrim[ToString[Lookup[specMassesGeV, #, "0"]]] === "0") &
];
openZeroRules = zeroMassRules;
closedZeroRules = If[retainClosed,
  (Symbol["Global`" <> #] -> 0) & /@ explicitZeroSpecMasses,
  zeroMassRules
];

loopVars = Table[Symbol["Global`q" <> ToString[k]], {k, 1, Max[1, loopOrder]}];

writeKinematicsAndEmptyFam[dir_String] := (
  ws1WriteAbissInputFiles[dir, prcExpr, {m1, m2, m3, m4}, loopVars];
);

zeroOutVanishingChains[expr_] := expr //. {
  (z_ /; (ws1IsHead[z, "FermionChain"] || ws1IsHead[z, "MatrixTrace"] || ws1IsHead[z, "NonCommutative"]) && MemberQ[List @@ z, 0]) :> 0
};

(* Select target subsectors *)
reqSubIds = Lookup[req, "subsector_ids", {}];
allSubsectors = manifest["subsectors"];
virtOrderPairs = Table[
  {ws1Str[ws1ParseExpr[p["alpha"]]], ws1Str[ws1ParseExpr[p["alpha_s"]]]},
  {p, Lookup[spec["perturbative_order"]["amplitude_coupling_order"], "virtual", {}]}
];
matchesVirtOrderQ[sub_Association] := Module[{co = Lookup[sub, "coupling_order", <||>], pair},
  If[Length[virtOrderPairs] == 0, Return[True]];
  pair = {ToString[Lookup[co, "alpha", ""]], ToString[Lookup[co, "alpha_s", ""]]};
  MemberQ[virtOrderPairs, pair]
];
selectedSubsectors = If[ListQ[reqSubIds] && Length[reqSubIds] > 0,
  Select[allSubsectors, MemberQ[reqSubIds, #["subsector_id"]] &],
  Select[allSubsectors, MemberQ[{"1pi", "1pr"}, #["category"]] && matchesVirtOrderQ[#] &]
];
If[Length[selectedSubsectors] == 0,
  failInterf["No matching loop subsectors selected for scalar interference computation"]
];

genOpt[fn_, name_] := First@Cases[Options[fn], Rule[k_, _] /; SymbolName[k] == name :> k];
ampSquareOpts = If[$ws1IsOceaNNAbiss,
  {Abiss`MeanOverInitialState -> spinAvg, Global`ColourAlgebra -> colAlg},
  Module[{fInDef, fInCut, optFIn, optFInt},
    fInDef = First[Cases[Options[ws1AbissSym["AmpSquare"]], Rule[k_, v_] /; SymbolName[k] == "FixedPointChoiceIn" :> v]];
    fInCut = ReplacePart[fInDef, 2 -> inFixedIdx];
    optFIn = genOpt[ws1AbissSym["AmpSquare"], "FixedPointChoiceIn"];
    optFInt = genOpt[ws1AbissSym["AmpSquare"], "FixedPointChoiceInternal"];
    {ws1AbissSym["MeanOverInitialState"] -> spinAvg, ws1AbissSym["ColourAlgebra"] -> colAlg, optFIn -> fInCut, optFInt -> fInCut}
  ]
];

buildPreparedEntries[] := Module[
  {gaugeRules = ws1MakeGaugeRules[xiVal], selectedCats, ctFieldsMap, ampsByCat,
   flat = {}, bornZ},
  selectedCats = DeleteDuplicates[Lookup[selectedSubsectors, "category", {}]];
  ctFieldsMap = Lookup[discStage, "ct_fields_by_order", <||>];
  ampsByCat = <|
    "1pi" -> If[MemberQ[selectedCats, "1pi"] && Length[discStage["loop_1pi_fields"]] > 0,
      ws1ExtractAmplitudes[FeynArts`CreateFeynAmp[discStage["loop_1pi_fields"], FeynArts`GaugeRules -> gaugeRules]],
      {}
    ],
    "1pr" -> If[MemberQ[selectedCats, "1pr"] && Length[discStage["loop_1pr_fields"]] > 0,
      ws1ExtractAmplitudes[FeynArts`CreateFeynAmp[discStage["loop_1pr_fields"], FeynArts`GaugeRules -> gaugeRules]],
      {}
    ]
  |>;
  Do[
    If[StringStartsQ[cat, "ct"],
      Module[{ordK = StringDrop[cat, 2], ctF},
        ctF = Lookup[ctFieldsMap, ordK, FeynArts`TopologyList[]];
        ampsByCat[cat] = If[Length[ctF] > 0,
          ws1ExtractAmplitudes[FeynArts`CreateFeynAmp[ctF, FeynArts`GaugeRules -> gaugeRules]],
          {}
        ];
      ]
    ],
    {cat, selectedCats}
  ];
  Do[
    Module[{sid = sub["subsector_id"], cat = sub["category"], idxs = sub["diagram_indices"], catAmps},
      catAmps = Lookup[ampsByCat, cat, {}];
      Do[
        If[origIdx >= 1 && origIdx <= Length[catAmps],
          AppendTo[flat, <|
            "slot" -> Length[flat] + 1,
            "subsector_id" -> sid,
            "category" -> cat,
            "orig_index" -> origIdx,
            "amp" -> catAmps[[origIdx]]
          |>]
        ],
        {origIdx, idxs}
      ]
    ],
    {sub, selectedSubsectors}
  ];
  If[Length[flat] == 0, failInterf["Selected subsectors contain 0 loop diagrams"]];
  bornZ = (zeroOutVanishingChains[(ws1ExpandGenerationSums[ws1EvalColorAlgebra[#, colAlg, False]] /. legSpinorZeroRules) /. openZeroRules] &) /@ bornAmps;
  <|"flat" -> flat, "bornZ" -> bornZ|>
];

(* Prepare a loop amplitude while strictly enforcing [A-P0-7]:
   - Never clobber massive incoming/outgoing DiracSpinors (legSpinorZeroRules only zeroes legs with effective_mass == "0")
   - Always apply openZeroRules on open FermionChains, tree/bridge PropagatorDenominators, and open-line couplings
   - Inside closed loops (MatrixTrace + loop PropagatorDenominators), apply closedZeroRules (preserving massive
     closed-loop fermions when retainClosed == True and masses_GeV != "0", while zeroing any mass with masses_GeV == "0") *)
prepareOneLoopAmp[rawAmp_] := Module[
  {ampL, hasClosed, isLoopMomQ, mtList, mtSyms, mtToSym, symToFd,
   fdList, fdSyms, fdToSym, symToMt, ampMasked, ampOpenZeroed, ampRestored, openHasScalar},
  If[TrueQ[rawAmp === 0], Return[{0, openZeroRules}]];
  (* Fast multiplicative pre-filter: reject open Yukawa/scalar-chain zero diagrams before colour & generation algebra *)
  If[Head[rawAmp] === Times,
    Do[
      If[FreeQ[fac, z_ /; ws1IsHead[z, "MatrixTrace"] || ws1IsHead[z, "FeynAmpDenominator"] ||
                          ws1IsHead[z, "PropagatorDenominator"] || ws1IsHead[z, "SumOver"] ||
                          ws1IsHead[z, "IndexSum"] || ws1IsHead[z, "FermionChain"]],
        If[TrueQ[(((fac /. ws1GenMassRules) /. ws1FromFARules) /. openZeroRules) === 0],
          Return[{0, openZeroRules}, Module]
        ],
        If[ws1IsHead[fac, "FermionChain"] && FreeQ[fac, z_ /; ws1IsHead[z, "SumOver"] || ws1IsHead[z, "IndexSum"]],
          Module[{fcTest = zeroOutVanishingChains[(((fac /. ws1GenMassRules) /. ws1FromFARules) /. legSpinorZeroRules) /. openZeroRules], fcArgs, s1, s2},
            If[TrueQ[fcTest === 0], Return[{0, openZeroRules}, Module]];
            If[ws1IsHead[fcTest, "FermionChain"],
              fcArgs = List @@ fcTest; s1 = First[fcArgs]; s2 = Last[fcArgs];
              If[ws1IsHead[s1, "DiracSpinor"] && ws1IsHead[s2, "DiracSpinor"] &&
                 s1[[2]] === 0 && s2[[2]] === 0 &&
                 FreeQ[fcTest, z_ /; ws1IsHead[z, "DiracMatrix"] || ws1IsHead[z, "DiracSlash"]],
                Return[{0, openZeroRules}, Module]
              ]
            ]
          ]
        ]
      ],
      {fac, List @@ rawAmp}
    ]
  ];
  ampL = ws1ExpandGenerationSums[ws1EvalColorAlgebra[rawAmp, colAlg, False]] /. legSpinorZeroRules;
  If[TrueQ[ampL === 0], Return[{0, closedZeroRules}]];
  hasClosed = !FreeQ[ampL, z_ /; ws1IsHead[z, "MatrixTrace"]];
  If[!hasClosed,
    Return[{zeroOutVanishingChains[ampL /. openZeroRules], openZeroRules}]
  ];

  isLoopMomQ[p_] := !FreeQ[p, s_Symbol /; SymbolName[Unevaluated[s]] === "Internal" ||
    StringMatchQ[SymbolName[Unevaluated[s]], "q" ~~ DigitCharacter..]];

  (* Apply openZeroRules to every open FermionChain *)
  ampL = ampL /. (fc_ /; ws1IsHead[fc, "FermionChain"]) :> (fc /. openZeroRules);

  (* Mask MatrixTraces (applying closedZeroRules inside them) and FeynAmpDenominators (applying openZeroRules
     to tree/bridge propagators and closedZeroRules to loop propagators), then apply openZeroRules to all remaining
     open-line vertices/prefactors! *)
  mtList = DeleteDuplicates[Cases[ampL, z_ /; ws1IsHead[z, "MatrixTrace"], {0, Infinity}]];
  mtSyms = Table[Unique["ws1MT"], {Length[mtList]}];
  mtToSym = Thread[mtList -> mtSyms];
  symToMt = Thread[mtSyms -> ((# /. closedZeroRules) & /@ mtList)];

  fdList = DeleteDuplicates[Cases[ampL, z_ /; ws1IsHead[z, "FeynAmpDenominator"], {0, Infinity}]];
  fdSyms = Table[Unique["ws1FD"], {Length[fdList]}];
  fdToSym = Thread[fdList -> fdSyms];
  symToFd = Thread[fdSyms -> Table[
    fdItem /. (pd_ /; ws1IsHead[pd, "PropagatorDenominator"] && Length[pd] >= 2) :>
      If[isLoopMomQ[pd[[1]]], pd /. closedZeroRules, pd /. openZeroRules],
    {fdItem, fdList}
  ]];

  ampMasked = (ampL /. mtToSym) /. fdToSym;
  ampOpenZeroed = ampMasked /. openZeroRules;
  ampRestored = zeroOutVanishingChains[(ampOpenZeroed /. symToMt) /. symToFd];
  If[TrueQ[ampRestored === 0], Return[{0, closedZeroRules}]];

  openHasScalar = AnyTrue[
    Cases[ampRestored, c_ /; ws1IsHead[c, "FermionChain"], Infinity],
    Function[fc,
      Module[{args = List @@ fc, sp1, sp2},
        sp1 = First[args]; sp2 = Last[args];
        ws1IsHead[sp1, "DiracSpinor"] && ws1IsHead[sp2, "DiracSpinor"] &&
        sp1[[2]] === 0 && sp2[[2]] === 0 &&
        FreeQ[fc, z_ /; ws1IsHead[z, "DiracMatrix"] || ws1IsHead[z, "DiracSlash"]]
      ]
    ]
  ];
  If[openHasScalar,
    {0, closedZeroRules},
    {ampRestored, closedZeroRules}
  ]
];

ws1PairPriorityKey[cat_String, slot_Integer, j_Integer, sid_String, aP_, bAmp_] := Module[
  {nLoopProps, is1PI, hasPolP, tensorRank, leafScore},
  nLoopProps = Count[aP, pd_ /; ws1IsHead[pd, "PropagatorDenominator"] && Length[pd] >= 1 &&
    !FreeQ[pd[[1]], s_Symbol /; SymbolName[Unevaluated[s]] === "Internal" ||
      StringMatchQ[SymbolName[Unevaluated[s]], "q" ~~ DigitCharacter..]], Infinity];
  is1PI = If[cat === "1pi", 1, 0];
  hasPolP = If[!FreeQ[{aP, bAmp}, z_ /; ws1IsHead[z, "PolarizationVector"]], 1, 0];
  tensorRank = Count[aP, z_ /; ws1IsHead[z, "MetricTensor"] || ws1IsHead[z, "DiracMatrix"] ||
    ws1IsHead[z, "DiracSlash"] || ws1IsHead[z, "FourVector"], Infinity];
  leafScore = LeafCount[aP] * LeafCount[bAmp];
  {-nLoopProps, -is1PI, -hasPolP, -tensorRank, -leafScore, -j, slot, sid}
];

ws1BuildActivePairsList[flat_List, bornZ_List] := Module[
  {activeBornIdxs, activePairs = {}},
  activeBornIdxs = Select[Range[Length[bornZ]], !TrueQ[bornZ[[#]] === 0] &];
  Do[
    Module[{ent = flat[[k]], pRes, aP, zA},
      pRes = prepareOneLoopAmp[ent["amp"]];
      aP = pRes[[1]]; zA = pRes[[2]];
      If[!TrueQ[aP === 0],
        Do[
          AppendTo[activePairs, <|
            "priority_key" -> ws1PairPriorityKey[ent["category"], ent["slot"], j, ent["subsector_id"], aP, bornZ[[j]]],
            "cat_rank" -> If[ent["category"] === "1pi", 0, 1],
            "slot" -> ent["slot"],
            "born_j" -> j,
            "subsector_id" -> ent["subsector_id"],
            "amp" -> aP,
            "zero_rules" -> zA
          |>],
          {j, activeBornIdxs}
        ]
      ]
    ],
    {k, Length[flat]}
  ];
  SortBy[activePairs, #["priority_key"] &]
];

(* Crash-safe POSIX-atomic mkdir work-stealing queue with static modulo fallback *)
ws1RunQueueOrModulo[totalCount_Integer, queueDir_String, shardIdx_Integer, nShards_Integer, workerFn_] := Module[
  {claimed = {}, writeStr},
  writeStr[p_String, s_String] := Module[{st = OpenWrite[p, CharacterEncoding -> "UTF-8"]},
    WriteString[st, s]; Close[st];
  ];
  If[totalCount <= 0, Return[{}]];
  If[StringLength[queueDir] == 0,
    Do[
      If[Mod[idxP - 1, nShards] == shardIdx,
        AppendTo[claimed, idxP];
        workerFn[idxP];
      ],
      {idxP, totalCount}
    ];
    Return[claimed]
  ];
  CreateDirectory[queueDir, CreateIntermediateDirectories -> True];
  (* 1. Reclaim any unfinished items previously claimed by this shardIdx before a kernel retry *)
  Do[
    Module[{cDir = FileNameJoin[{queueDir, "claim_" <> IntegerString[idxP, 10, 6]}], ownF, doneF},
      If[DirectoryQ[cDir],
        ownF = FileNameJoin[{cDir, "owner.txt"}];
        doneF = FileNameJoin[{cDir, "done"}];
        If[FileExistsQ[ownF] && !FileExistsQ[doneF] &&
           StringTrim[Quiet[Check[ReadString[ownF], ""]]] === ToString[shardIdx],
          workerFn[idxP];
          writeStr[doneF, "1\n"];
          AppendTo[claimed, idxP];
        ]
      ]
    ],
    {idxP, totalCount}
  ];
  (* 2. Dynamically claim remaining tasks in LPT order via atomic mkdir *)
  Do[
    Module[{cDir = FileNameJoin[{queueDir, "claim_" <> IntegerString[idxP, 10, 6]}], ownF, doneF},
      If[!DirectoryQ[cDir],
        If[Quiet[Check[CreateDirectory[cDir, CreateIntermediateDirectories -> False], $Failed]] =!= $Failed,
          ownF = FileNameJoin[{cDir, "owner.txt"}];
          doneF = FileNameJoin[{cDir, "done"}];
          writeStr[ownF, ToString[shardIdx] <> "\n"];
          workerFn[idxP];
          writeStr[doneF, "1\n"];
          AppendTo[claimed, idxP];
        ]
      ]
    ],
    {idxP, totalCount}
  ];
  Sort[claimed]
];

validateResumeInterfDir[rDir_String] := Module[{metaP, meta, expSh, doneSh, reqSpecSha, reqCommonSha},
  metaP = FileNameJoin[{rDir, "interferences_meta.json"}];
  If[!FileExistsQ[metaP],
    failInterf["resume_interferences_dir missing interferences_meta.json: " <> rDir]
  ];
  meta = ws1ReadJSON[metaP];
  If[!AssociationQ[meta],
    failInterf["Invalid interferences_meta.json in " <> rDir]
  ];
  expSh = Round[Lookup[meta, "expected_shards", -1]];
  doneSh = Round[Lookup[meta, "completed_shards", -2]];
  If[expSh < 1 || doneSh != expSh,
    failInterf["Incomplete shard provenance in " <> metaP]
  ];
  reqSpecSha = Lookup[req, "spec_sha256", ""];
  reqCommonSha = Lookup[req, "ws1_common_sha256", ""];
  If[(StringLength[reqSpecSha] > 0 && Lookup[meta, "spec_sha256", ""] =!= reqSpecSha) ||
     (StringLength[reqCommonSha] > 0 && Lookup[meta, "ws1_common_sha256", ""] =!= reqCommonSha) ||
     ToString[Lookup[meta, "xi_Q", ""]] =!= ToString[xiStr] ||
     Lookup[meta, "spinor_ordering", ""] =!= spinOrd,
    failInterf["Provenance mismatch in " <> metaP]
  ];
];

ensureAllFamiliesComplete[baseDir_String, propIndexAssoc_:<||>] := Module[
  {d4Dir, d4Files, eqFile, seenProps = <||>, parsePropStr},
  d4Dir = FileNameJoin[{baseDir, "interferences", "dim4"}];
  d4Files = If[DirectoryQ[d4Dir], Sort[FileNames["*.m", d4Dir]], {}];
  If[Length[d4Files] == 0,
    Global`userIntegralFamiliesNames = {};
    Return[0]
  ];
  eqFile = FileNameJoin[{baseDir, "input", "equivalence_classes.m"}];
  If[FileExistsQ[eqFile], Quiet[DeleteFile[eqFile]]];
  If[$ws1IsOceaNNAbiss,
    parsePropStr[s_String] := Block[{$Context = "Global`", $ContextPath = {"System`", "Global`", $ws1AbissCtx}},
      ToExpression[s, InputForm]
    ];
    Do[
      Module[{fName = FileNameTake[df], lv0Props},
        lv0Props = If[AssociationQ[propIndexAssoc] && KeyExistsQ[propIndexAssoc, fName] && ListQ[propIndexAssoc[fName]],
          parsePropStr /@ propIndexAssoc[fName],
          DeleteDuplicates[Cases[ws1UnpackAbissPair[Get[df]], p_ /; Head[p] === ws1PropList, {0, Infinity}]]
        ];
        Do[
          If[!KeyExistsQ[seenProps, pr],
            seenProps[pr] = True;
            If[Abiss`ShiftToIntegralFamily[pr] === {},
              Abiss`Private`DefineAndUpdateIntegralFamily[pr];
            ];
          ],
          {pr, lv0Props}
        ];
      ],
      {df, d4Files}
    ];
    If[Length[Global`userIntegralFamiliesNames] == 0,
      Do[
        Do[
          Do[
            If[!KeyExistsQ[seenProps, pr],
              seenProps[pr] = True;
              If[Abiss`ShiftToIntegralFamily[pr] === {},
                Abiss`Private`DefineAndUpdateIntegralFamily[pr];
              ];
            ],
            {pr, DeleteDuplicates[Cases[ws1UnpackAbissPair[Get[dfExtra]], p_ /; Head[p] === ws1PropList, {0, Infinity}]]}
          ],
          {dfExtra, Sort[FileNames["*.m", FileNameJoin[{baseDir, "interferences", "dim" <> ToString[ddExtra]}]]]}
        ],
        {ddExtra, {6, 8}}
      ]
    ];
    If[FileExistsQ[eqFile], Quiet[DeleteFile[eqFile]]];
    Global`userIntegralFamiliesNames = DeleteDuplicates[Sort[Global`userIntegralFamiliesNames]];
    Abiss`Private`SaveNewIntegralFamilies[True];
    ,
    ws1AbissSym["CompleteIntegralFamilies"][];
  ];
  If[!ListQ[Global`userIntegralFamiliesNames] || Length[Global`userIntegralFamiliesNames] == 0,
    failInterf["CompleteIntegralFamilies did not detect any integral families from non-empty dim4 files"]
  ];
  Length[Global`userIntegralFamiliesNames]
];

(* ===========================================================================
   MODE 0: "precompile_step_a" — Single-pass diagram + 1L prep + LPT schedule
   =========================================================================== *)
If[runMode === "precompile_step_a",
  Module[{prep, flat, bornZ, activePairs, bundleOut = req["precompiled_bundle_path"], bundleSha},
    CreateDirectory[DirectoryName[bundleOut], CreateIntermediateDirectories -> True];
    prep = buildPreparedEntries[];
    flat = prep["flat"];
    bornZ = prep["bornZ"];
    activePairs = ws1BuildActivePairsList[flat, bornZ];
    $ws1StepAPrecompiledBundle = <|
      "schema" -> "hep_agent.ws1_step_a_precompile.v1",
      "precompile_key_sha256" -> Lookup[req, "precompile_key_sha256", ""],
      "spec_sha256" -> Lookup[req, "spec_sha256", ""],
      "manifest_sha256" -> Lookup[req, "manifest_sha256", ""],
      "discovery_stage_sha256" -> Lookup[req, "discovery_stage_sha256", ""],
      "model_sha256" -> rt["model_sha256_before"],
      "generic_model_sha256" -> rt["generic_sha256"],
      "abiss_sha256" -> Lookup[req, "abiss_sha256", ""],
      "ws1_common_sha256" -> Lookup[req, "ws1_common_sha256", ""],
      "xi_Q" -> ToString[xiStr],
      "spinor_ordering" -> spinOrd,
      "prc_expr" -> prcExpr,
      "zero_mass_rules" -> zeroMassRules,
      "bornZ" -> bornZ,
      "active_pairs" -> activePairs
    |>;
    If[FileExistsQ[bundleOut], Quiet[DeleteFile[bundleOut]]];
    If[StringEndsQ[bundleOut, ".mx"],
      Quiet[Check[DumpSave[bundleOut, $ws1StepAPrecompiledBundle], Null]]
    ];
    If[!FileExistsQ[bundleOut] || FileByteCount[bundleOut] == 0,
      Block[{$NumberMarks = True}, Put[$ws1StepAPrecompiledBundle, bundleOut]]
    ];
    If[!FileExistsQ[bundleOut] || FileByteCount[bundleOut] == 0,
      failInterf["Failed to write Phase-0 precompiled bundle: " <> bundleOut]
    ];
    bundleSha = ws1FileSHA[bundleOut];
    ws1WriteJSON[repPath, <|
      "request_sha256" -> requestSHA,
      "outputs_sha256" -> <|bundleOut -> bundleSha|>,
      "passed" -> True,
      "mode" -> "precompile_step_a",
      "bundle_path" -> bundleOut,
      "bundle_sha256" -> bundleSha,
      "total_loop_slots" -> Length[flat],
      "active_pair_count" -> Length[activePairs],
      "elapsed_seconds" -> N[AbsoluteTime[] - intStart]
    |>];
    Print["[WS1-S3P0] Phase-0 precompile done: slots=", Length[flat], " activePairs=", Length[activePairs], " elapsed=", Round[AbsoluteTime[] - intStart, 0.1], "s"];
    Exit[0];
  ]
];

(* ===========================================================================
   MODE 1: "shard_step_a" — Parallel interference + ComputeDimRem per (slot, j)
   =========================================================================== *)
If[runMode === "shard_step_a",
  Module[{prep, flat, bornZ, activePairs = {}, nzPairs = {}, propListsByFile = <||>,
          nOwned = 0, nReused = 0, claimedIdxs = {}, outJson = req["shard_step_a_json"],
          queueDir = Lookup[req, "queue_dir", ""],
          resumeDir = Lookup[req, "resume_interferences_dir", ""],
          resumeDirsRaw = Lookup[req, "resume_interferences_dirs", {}],
          resumeDirs},
    resumeDirs = DeleteDuplicates[Select[
      Join[
        If[ListQ[resumeDirsRaw], resumeDirsRaw, {}],
        If[StringQ[resumeDir] && StringLength[resumeDir] > 0, {resumeDir}, {}]
      ],
      StringQ[#] && StringLength[#] > 0 &
    ]];
    Do[validateResumeInterfDir[rDir], {rDir, resumeDirs}];

    writeKinematicsAndEmptyFam[shardWorkDir];
    ws1AbissSym["ImportInput"][];
    ws1ApplySpinorOrdering[spinOrd];
    Do[
      CreateDirectory[FileNameJoin[{shardWorkDir, "interferences", "dim" <> ToString[dd]}], CreateIntermediateDirectories -> True];
      CreateDirectory[FileNameJoin[{scratchDir, "interferences", "dim" <> ToString[dd]}], CreateIntermediateDirectories -> True];
      , {dd, {4, 6, 8}}
    ];
    If[AssociationQ[precompBundle],
      bornZ = precompBundle["bornZ"];
      activePairs = precompBundle["active_pairs"];
      ,
      prep = buildPreparedEntries[];
      flat = prep["flat"];
      bornZ = prep["bornZ"];
      activePairs = ws1BuildActivePairsList[flat, bornZ];
    ];

    claimedIdxs = ws1RunQueueOrModulo[
      Length[activePairs],
      If[StringQ[queueDir], queueDir, ""],
      shardIndex,
      numShards,
      Function[idxP,
        nOwned++;
        Module[{item = activePairs[[idxP]], slot, j, sid, cName, sqVal, reusedOk = False, d4Post},
          slot = item["slot"]; j = item["born_j"]; sid = item["subsector_id"];
          cName = "Contribution_" <> ToString[slot] <> "_" <> ToString[j] <> ".m";
          Do[
            Module[{rFiles = (FileNameJoin[{rDir, "dim" <> ToString[#], cName}] &) /@ {4, 6, 8}},
              If[AllTrue[rFiles, Function[rf,
                  FileExistsQ[rf] && FileByteCount[rf] > 0 &&
                  Module[{txt = ReadString[rf]}, StringQ[txt] && StringFreeQ[txt, "Ep["] && SyntaxQ[txt]]
                ]],
                Do[
                  Module[{srcF = FileNameJoin[{rDir, "dim" <> ToString[dd], cName}],
                          dstF = FileNameJoin[{scratchDir, "interferences", "dim" <> ToString[dd], cName}],
                          tmpF},
                    tmpF = dstF <> ".tmp_" <> ToString[shardIndex];
                    CopyFile[srcF, tmpF, OverwriteTarget -> True];
                    RenameFile[tmpF, dstF, OverwriteTarget -> True];
                  ],
                  {dd, {4, 6, 8}}
                ];
                d4Post = ws1UnpackAbissPair[Get[FileNameJoin[{scratchDir, "interferences", "dim4", cName}]]];
                propListsByFile[cName] = ws1Str /@ DeleteDuplicates[Cases[d4Post, p_ /; Head[p] === ws1PropList, {0, Infinity}]];
                AppendTo[nzPairs, {slot, j, sid}];
                nReused++;
                reusedOk = True;
                Break[];
              ]
            ],
            {rDir, resumeDirs}
          ];
          If[!reusedOk,
            ws1AbissSym["SetZeroMassParticles"][item["zero_rules"]];
            sqVal = ws1AmpSquare[item["amp"], bornZ[[j]], Sequence @@ ampSquareOpts];
            If[!FreeQ[sqVal, Global`ws1UnsupportedVectorPolarization | Global`ws1UnsupportedVectorMass],
              failInterf["Unsupported external vector polarization encountered in AmpSquare ([A-ACCEPT-3])"]
            ];
            If[!TrueQ[sqVal === 0] && !TrueQ[xiVal === 1],
              sqVal = ws1PartialFractionPropList[sqVal]
            ];
            If[!(TrueQ[sqVal === 0] || FreeQ[sqVal, ws1PropList]),
              ws1PutM[FileNameJoin[{shardWorkDir, "interferences", "dim4", cName}], ws1PackAbissPair[sqVal]];
              Block[{System`Simplify = Together[#1] &},
                ws1AbissSym["ComputeDimRemAndSave"][slot, j,
                  genOpt[ws1AbissSym["ComputeDimRemAndSave"], "Overwrite"] -> True];
              ];
              Do[
                Module[{srcF = FileNameJoin[{shardWorkDir, "interferences", "dim" <> ToString[dd], cName}],
                        dstF = FileNameJoin[{scratchDir, "interferences", "dim" <> ToString[dd], cName}],
                        tmpF},
                  If[!FileExistsQ[srcF],
                    failInterf["ComputeDimRemAndSave failed to produce required output file: " <> srcF]
                  ];
                  If[dd == 4,
                    d4Post = ws1UnpackAbissPair[Get[srcF]];
                    propListsByFile[cName] = ws1Str /@ DeleteDuplicates[Cases[d4Post, p_ /; Head[p] === ws1PropList, {0, Infinity}]];
                  ];
                  tmpF = dstF <> ".tmp_" <> ToString[shardIndex];
                  CopyFile[srcF, tmpF, OverwriteTarget -> True];
                  RenameFile[tmpF, dstF, OverwriteTarget -> True];
                ],
                {dd, {4, 6, 8}}
              ];
              AppendTo[nzPairs, {slot, j, sid}];
            ];
          ];
        ]
      ]
    ];

    ws1WriteJSON[outJson, <|
      "passed" -> True,
      "shard_index" -> shardIndex,
      "num_shards" -> numShards,
      "total_active_pairs" -> Length[activePairs],
      "owned_pairs_processed" -> nOwned,
      "claimed_indices" -> claimedIdxs,
      "reused_pairs_count" -> nReused,
      "nonzero_pairs" -> nzPairs,
      "prop_lists_by_file" -> propListsByFile,
      "elapsed_seconds" -> N[AbsoluteTime[] - intStart]
    |>];
    ws1WriteJSON[repPath, <|
      "request_sha256" -> requestSHA,
      "outputs_sha256" -> AssociationMap[ws1FileSHA, Prepend[Flatten[Table[
        FileNameJoin[{scratchDir, "interferences", "dim" <> ToString[dd], "Contribution_" <> ToString[p[[1]]] <> "_" <> ToString[p[[2]]] <> ".m"}],
        {p, nzPairs}, {dd, {4, 6, 8}}]], outJson]],
      "passed" -> True,
      "mode" -> "shard_step_a",
      "shard_index" -> shardIndex,
      "owned_pairs_processed" -> nOwned,
      "claimed_indices" -> claimedIdxs,
      "reused_pairs_count" -> nReused,
      "nonzero_pair_count" -> Length[nzPairs],
      "elapsed_seconds" -> N[AbsoluteTime[] - intStart]
    |>];
    Quiet[DeleteDirectory[shardWorkDir, DeleteContents -> True]];
    Print["[WS1-S3A] Shard ", shardIndex, "/", numShards, " done: owned=", nOwned, " reused=", nReused, " nz=", Length[nzPairs], " elapsed=", Round[AbsoluteTime[] - intStart, 0.1], "s"];
    Exit[0];
  ]
];

(* ===========================================================================
   MODE 2: "complete_families" — Single global CompleteIntegralFamilies pass
   =========================================================================== *)
If[runMode === "complete_families",
  Module[{nDetected, pIdxPath = Lookup[req, "prop_lists_index_path", ""], pIdxAssoc = <||>},
    If[StringQ[pIdxPath] && StringLength[pIdxPath] > 0 && FileExistsQ[pIdxPath],
      pIdxAssoc = ws1ReadJSON[pIdxPath];
      If[!AssociationQ[pIdxAssoc], pIdxAssoc = <||>]
    ];
    writeKinematicsAndEmptyFam[scratchDir];
    ws1AbissSym["ImportInput"][];
    nDetected = ensureAllFamiliesComplete[scratchDir, pIdxAssoc];
    ws1WriteJSON[repPath, <|
      "request_sha256" -> requestSHA,
      "outputs_sha256" -> AssociationMap[ws1FileSHA, FileNames["*.m", FileNameJoin[{scratchDir, "input"}], Infinity]],
      "passed" -> True,
      "mode" -> "complete_families",
      "abiss_family_count" -> nDetected,
      "abiss_family_names" -> (SymbolName /@ Global`userIntegralFamiliesNames),
      "elapsed_seconds" -> N[AbsoluteTime[] - intStart]
    |>];
    Print["[WS1-S3B] CompleteIntegralFamilies done: nFams=", nDetected, " elapsed=", Round[AbsoluteTime[] - intStart, 0.1], "s"];
    Exit[0];
  ]
];

(* Shared Canonical Family Registry helpers for "shard_step_b", "finalize_ir", and "full" *)
canonFamilyMap = <||>;
canonFamilyById = <||>;

makeCanonicalFamilyId[topoSym_, mList_List] := Module[
  {topoStr = SymbolName[topoSym], props, mTmpl, mRules, concreteMasses, mStrs, cleanMasses, fid, key},
  props = Global`userPropagatorMomenta[topoSym] /. {
    (s_Symbol /; Context[Unevaluated[s]] =!= "System`" && Context[Unevaluated[s]] =!= "Global`") :>
      Symbol["Global`" <> SymbolName[Unevaluated[s]]]
  };
  mTmpl = Global`userIntegralMasses[topoSym];
  mRules = Table[
    With[{mName = "M" <> ToString[k], mVal = mList[[k]]},
      (s_Symbol /; Context[Unevaluated[s]] =!= "System`" && SymbolName[Unevaluated[s]] === mName) :> mVal
    ],
    {k, Length[mList]}
  ];
  concreteMasses = (mTmpl /. mRules) /. {
    (s_Symbol /; Context[Unevaluated[s]] =!= "System`" && Context[Unevaluated[s]] =!= "Global`") :>
      Symbol["Global`" <> SymbolName[Unevaluated[s]]]
  };
  mStrs = (If[# === 0, "0", ws1FormatCanonicalExpr[#]] &) /@ concreteMasses;
  Do[
    If[!ws1ValidSymbolicMassQ[concreteMasses[[mIdx]], mStrs[[mIdx]]],
      failInterf["Invalid non-symbolic or numeric propagator mass detected in " <> topoStr <> ": " <> mStrs[[mIdx]]]
    ],
    {mIdx, Length[concreteMasses]}
  ];
  cleanMasses = DeleteDuplicates[Select[mStrs, (# =!= "0") &]];
  key = {topoStr, mStrs};
  If[KeyExistsQ[canonFamilyMap, key], Return[canonFamilyMap[key]["family_id"]]];
  fid = StringReplace[
    "fam_" <> StringReplace[topoStr, {"$" -> "_", "-" -> "m"}] <>
      If[Length[cleanMasses] > 0, "_" <> StringRiffle[cleanMasses, "_"], "_massless"] <>
      "_" <> StringTake[Hash[{topoStr, mStrs}, "SHA256", "HexString"], 8],
    RegularExpression["[^A-Za-z0-9_]"] -> "_"
  ];
  canonFamilyMap[key] = <|
    "family_id" -> fid,
    "source_topology" -> topoStr,
    "loop_momenta" -> (ws1FormatCanonicalExpr /@ loopVars),
    "propagator_momenta" -> (ws1FormatCanonicalExpr /@ props),
    "propagator_masses" -> mStrs,
    "propagators" -> MapThread[<|"momentum" -> ws1FormatCanonicalExpr[#1], "mass" -> #2, "sign" -> 1|> &, {props, mStrs}]
  |>;
  canonFamilyById[fid] = canonFamilyMap[key];
  fid
];

reconstructCanonIntTagged[fid_String, idxList_List] := Module[{fRec, props, ms, exps = idxList},
  If[!KeyExistsQ[canonFamilyById, fid], Return[Global`InvalidCanonInt[fid, idxList]]];
  fRec = canonFamilyById[fid];
  props = (ws1ParseExpr /@ fRec["propagator_momenta"]);
  ms = (ws1ParseExpr /@ fRec["propagator_masses"]);
  If[Length[props] =!= Length[exps], Return[Global`InvalidCanonInt[fid, idxList]]];
  ws1EnsureKinematicsReady[];
  Times @@ MapThread[
    With[{poly = Expand[(ws1SP[#1, #1] - #2^2) /. ws1GetMomentumLaw[] /. ws1GetUserMandelstam[] /. ws1GetUserKinematics[]]},
      If[#3 > 0, Global`ws1Den[poly]^(-#3), poly^(-#3)]
    ] &,
    {props, ms, exps}
  ]
];

(* Exact coefficient-opaque Shift + Abiss/Kira output adapter with Catch/Throw fail-fast ([A-NEW-P0-2]):
   If ANY PropList block cannot be shifted or matched to a registered family, immediately Throws $Failed
   so the caller falls back cleanly instead of silently dropping that block! *)
ws1FastShiftAndKira[rawExpr_] := Module[
  {expr = ws1UnpackAbissPair[rawExpr], props, shiftedExpr = 0, kiraExpr = 0, spLin},
  Catch[
    If[TrueQ[expr === 0], Return[{ws1PackAbissPair[0], ws1PackAbissPair[0]}, Module]];
    ws1EnsureKinematicsReady[];
    spLin[e_] := e //. {
      ws1SP[a_Plus, b_] :> (ws1SP[#, b] & /@ a),
      ws1SP[a_, b_Plus] :> (ws1SP[a, #] & /@ b),
      ws1SP[c_?NumberQ * a_, b_] :> c * ws1SP[a, b],
      ws1SP[a_, c_?NumberQ * b_] :> c * ws1SP[a, b],
      ws1SP[a_, b_] /; !OrderedQ[{a, b}] :> ws1SP[b, a]
    };
    props = DeleteDuplicates[Cases[expr, p_ /; Head[p] === ws1PropList, {0, Infinity}]];
    If[Length[props] == 0, Throw[$Failed, "ws1FastShiftFail"]];
    If[!TrueQ[(expr /. Thread[props -> 0]) === 0], Throw[$Failed, "ws1FastShiftFail"]];
    Do[
      Module[{cProp = Coefficient[expr, prop], shRes, shRule, propSh, spBucket = <||>,
              ext, fam, masses, subK, shSpAcc = <||>, uIntAcc = <||>, nProps,
              myIntSym = ws1AbissPrivSym["myIntegral"], kiraSym = ws1AbissPrivSym["Kira"],
              uIntSym = If[$ws1IsOceaNNAbiss, Global`userIntegral, ws1AbissPrivSym["userIntegral"]]},
        shRes = ws1AbissSym["ShiftToIntegralFamily"][prop];
        If[shRes === $Failed || MemberQ[shRes, {False}] || !ListQ[shRes] || Length[shRes] == 0,
          Throw[$Failed, "ws1FastShiftFail"]
        ];
        shRule = Which[
          MatchQ[shRes[[1]], {___Rule}], shRes[[1]],
          ListQ[shRes[[1]]] && Length[shRes[[1]]] == 2 && MatchQ[shRes[[1, 2]], {___Rule}], shRes[[1, 2]],
          MatchQ[shRes, {___Rule}], shRes,
          True, Throw[$Failed, "ws1FastShiftFail"]
        ];
        propSh = prop /. shRule;
        ext = ws1AbissSym["ExtractFamily"][propSh];
        If[!ListQ[ext] || Length[ext] < 2 || MemberQ[ext, {False}] || ext[[1]] === False || ext[[1]] === {False},
          Throw[$Failed, "ws1FastShiftFail"]
        ];
        fam = ext[[1]]; masses = ext[[2]];
        subK = ws1AbissPrivSym["subToKira"][fam, masses];
        nProps = Length[Global`userPropagatorMomenta[fam]];

        Module[{cNorm = If[Head[cProp] === Times,
                  Module[{fs = List @@ cProp, sF, pF},
                    sF = Select[fs, Head[#] === Plus && !FreeQ[#, ws1SPList] &];
                    If[Length[sF] == 1,
                      pF = ws1DivideOutOneCopy[cProp, First[sF]];
                      (pF * # &) /@ (List @@ First[sF]),
                      {cProp}
                    ]
                  ],
                  If[Head[cProp] === Plus, List @@ cProp, {cProp}]
                ]},
          Do[
            Module[{spHit = Cases[tm, s_ /; Head[s] === ws1SPList, {0, 1}], spK, scV},
              If[Length[spHit] == 1,
                spK = First[spHit]; scV = ws1DivideOutOneCopy[tm, spK],
                If[FreeQ[tm, ws1SPList],
                  spK = 1; scV = tm,
                  Module[{us = DeleteDuplicates[Cases[tm, s_ /; Head[s] === ws1SPList, Infinity]], rC},
                    Do[spBucket[spU] = Lookup[spBucket, Key[spU], 0] + Coefficient[tm, spU], {spU, us}];
                    rC = tm /. Thread[us -> 0];
                    If[!TrueQ[rC === 0], spBucket[1] = Lookup[spBucket, Key[1], 0] + rC];
                    Continue[];
                  ]
                ]
              ];
              spBucket[spK] = Lookup[spBucket, Key[spK], 0] + scV;
            ],
            {tm, cNorm}
          ]
        ];

        KeyValueMap[
          Function[{spKey, coeffVal},
            Module[{spSh, spNewList, cRem},
              spSh = If[spKey === 1, 1,
                Expand[spLin[(Times @@ (List @@ spKey)) /. shRule] /. ws1GetMomentumLaw[] /. ws1GetUserMandelstam[] /. ws1GetUserKinematics[]] /. ws1AbissPrivSym["toSPList"]
              ];
              spNewList = DeleteDuplicates[Cases[spSh, s_ /; Head[s] === ws1SPList, {0, Infinity}]];
              Do[
                Module[{fac = Coefficient[spSh, sNew]},
                  If[!TrueQ[fac === 0],
                    shSpAcc[sNew] = Append[Lookup[shSpAcc, Key[sNew], {}], fac * coeffVal];
                  ]
                ],
                {sNew, spNewList}
              ];
              cRem = spSh /. Thread[spNewList -> 0];
              If[!TrueQ[cRem === 0],
                shSpAcc[1] = Append[Lookup[shSpAcc, Key[1], {}], cRem * coeffVal];
              ];
            ]
          ],
          spBucket
        ];

        Module[{propKira = (Times @@ (List @@ propSh)) /. Global`KiraPropagator[p__, m_] :> Global`KiraPropagator[(p /. ws1GetMomentumLaw[]), m] /. subK,
                baseInt = myIntSym @@ ConstantArray[0, nProps]},
          KeyValueMap[
            Function[{sNew, coeffList},
              Module[{cTot = Together[Total[coeffList]], kMon, kExp, uInts},
                If[TrueQ[cTot === 0], Return[Null]];
                shiftedExpr += propSh * sNew * cTot;
                kMon = propKira * (If[sNew === 1, 1, Times @@ (List @@ sNew)] /. subK /. ws1GetUserMandelstam[] /. ws1GetUserKinematics[]);
                kExp = Expand[kMon * baseInt, kiraSym[__]] /. {myIntSym[a__] :> uIntSym[fam, masses, a]};
                uInts = DeleteDuplicates[Cases[kExp, u_ /; SymbolName[Head[u]] === "userIntegral", {0, Infinity}]];
                Do[
                  Module[{uf = Coefficient[kExp, ui]},
                    If[!TrueQ[uf === 0],
                      uIntAcc[ui] = Append[Lookup[uIntAcc, Key[ui], {}], uf * cTot];
                    ]
                  ],
                  {ui, uInts}
                ];
              ]
            ],
            shSpAcc
          ];
        ];
        kiraExpr += Total[KeyValueMap[Function[{ui, cL}, Together[Total[cL]] * ui], uIntAcc]];
      ],
      {prop, props}
    ];
    {ws1PackAbissPair[shiftedExpr], ws1PackAbissPair[kiraExpr]},
    "ws1FastShiftFail"
  ]
];

runAbissShiftAndOutputFallback[slot_Integer, j_Integer, d0_Integer] := Module[{genOutFn},
  Block[{System`Simplify = Together[#1] &},
    ws1AbissSym["ShiftAndSave"][slot, j,
      genOpt[ws1AbissSym["ShiftAndSave"], "InputDirectory"] -> ("interferences/dim" <> ToString[d0]),
      genOpt[ws1AbissSym["ShiftAndSave"], "Overwrite"] -> True];
    If[$ws1IsOceaNNAbiss,
      genOutFn = Abiss`GenerateAndSaveAbissOutput;
      genOutFn[slot, j, genOpt[genOutFn, "InputDirectory"] -> ("interferences/dim" <> ToString[d0])],
      genOutFn = ws1AbissSym["GenerateAndSaveKiraInput"];
      genOutFn[slot, j, genOpt[genOutFn, "InputDirectory"] -> ("interferences/dim" <> ToString[d0])]
    ];
  ]
];

(* ===========================================================================
   MODE 3: "shard_step_b" — Parallel ShiftAndSave + Abiss output + exact roundtrip
   =========================================================================== *)
If[runMode === "shard_step_b",
  Module[{nzPairs = Lookup[req, "nonzero_pairs", {}], outM = req["shard_step_b_m"],
          queueDir = Lookup[req, "queue_dir", ""], claimedIdxs = {},
          pairRecords = {}, rtOkAll = True, nOwned = 0},
    CreateDirectory[FileNameJoin[{shardWorkDir, "input"}], CreateIntermediateDirectories -> True];
    Do[
      Module[{srcIn = FileNameJoin[{scratchDir, "input", fn}], dstIn = FileNameJoin[{shardWorkDir, "input", fn}]},
        If[FileExistsQ[srcIn],
          CopyFile[srcIn, dstIn, OverwriteTarget -> True]
        ]
      ],
      {fn, {"kinematics.m", "model_file_options.m", "integral_families.m"}}
    ];
    If[FileExistsQ[FileNameJoin[{scratchDir, "input", "equivalence_classes.m"}]],
      Pause[1.1];
      CopyFile[FileNameJoin[{scratchDir, "input", "equivalence_classes.m"}], FileNameJoin[{shardWorkDir, "input", "equivalence_classes.m"}], OverwriteTarget -> True]
    ];
    If[FileExistsQ[FileNameJoin[{scratchDir, "equivalence_classes.m"}]],
      CopyFile[FileNameJoin[{scratchDir, "equivalence_classes.m"}], FileNameJoin[{shardWorkDir, "equivalence_classes.m"}], OverwriteTarget -> True]
    ];
    Do[
      CreateDirectory[FileNameJoin[{shardWorkDir, "interferences", "dim" <> ToString[dd]}], CreateIntermediateDirectories -> True];
      CreateDirectory[FileNameJoin[{shardWorkDir, abissOutSubdir, "dim" <> ToString[dd]}], CreateIntermediateDirectories -> True];
      CreateDirectory[FileNameJoin[{scratchDir, abissOutSubdir, "dim" <> ToString[dd]}], CreateIntermediateDirectories -> True];
      , {dd, {4, 6, 8}}
    ];
    ws1AbissSym["ImportInput"][];
    ws1ApplySpinorOrdering[spinOrd];

    claimedIdxs = ws1RunQueueOrModulo[
      Length[nzPairs],
      If[StringQ[queueDir], queueDir, ""],
      shardIndex,
      numShards,
      Function[idxP,
        nOwned++;
        Module[{slot = Round[nzPairs[[idxP, 1]]], j = Round[nzPairs[[idxP, 2]]], sid = nzPairs[[idxP, 3]], cName},
          cName = "Contribution_" <> ToString[slot] <> "_" <> ToString[j] <> ".m";
          Do[
            Module[{srcF = FileNameJoin[{scratchDir, "interferences", "dim" <> ToString[d0], cName}],
                    shF = FileNameJoin[{shardWorkDir, "interferences", "dim" <> ToString[d0], cName}],
                    kiF = FileNameJoin[{shardWorkDir, abissOutSubdir, "dim" <> ToString[d0], cName}],
                    shDstF, kiDstF, tmpSh, tmpKi,
                    rawE, fRes, sE, kE, sEScalar, cPair, invPair, diffPair, rtPairOk = True},
              If[!FileExistsQ[srcF],
                failInterf["Missing required Contribution file in shard_step_b: " <> srcF]
              ];
              rawE = Get[srcF];
              fRes = ws1FastShiftAndKira[rawE];
              If[ListQ[fRes] && Length[fRes] == 2,
                sE = fRes[[1]]; kE = fRes[[2]];
                ws1PutM[shF, sE];
                ws1PutM[kiF, kE];
                ,
                CopyFile[srcF, shF, OverwriteTarget -> True];
                runAbissShiftAndOutputFallback[slot, j, d0];
                If[!FileExistsQ[shF] || !FileExistsQ[kiF],
                  failInterf["Abiss ShiftAndSave/GenerateOutput fallback failed for " <> cName <> " in dim" <> ToString[d0]]
                ];
                sE = Get[shF];
                kE = Get[kiF];
              ];
              shDstF = FileNameJoin[{scratchDir, "interferences", "dim" <> ToString[d0], cName}];
              kiDstF = FileNameJoin[{scratchDir, abissOutSubdir, "dim" <> ToString[d0], cName}];
              tmpSh = shDstF <> ".sb_tmp_" <> ToString[shardIndex];
              tmpKi = kiDstF <> ".sb_tmp_" <> ToString[shardIndex];
              CopyFile[shF, tmpSh, OverwriteTarget -> True];
              RenameFile[tmpSh, shDstF, OverwriteTarget -> True];
              CopyFile[kiF, tmpKi, OverwriteTarget -> True];
              RenameFile[tmpKi, kiDstF, OverwriteTarget -> True];
              sEScalar = ws1UnpackAbissPair[sE];
              cPair = ws1SanitizeToCanonicalIR[kE, d0, makeCanonicalFamilyId];
              If[!(TrueQ[sEScalar === 0] && TrueQ[cPair === 0]),
                invPair = cPair /. Global`CanonInt[fid_String, idxList_List] :> reconstructCanonIntTagged[fid, idxList];
                diffPair = ws1ExactLoopIntegrandDiff[sEScalar, invPair];
                If[!TrueQ[diffPair === 0], rtPairOk = False; rtOkAll = False];
                AppendTo[pairRecords, <|
                  "d0" -> d0,
                  "subsector_id" -> sid,
                  "slot" -> slot,
                  "born_index" -> j,
                  "shifted_source_path" -> shDstF,
                  "shifted_source_sha256" -> ws1FileSHA[shDstF],
                  "canonical_pair_expr" -> cPair,
                  "roundtrip_ok" -> rtPairOk
                |>];
              ];
            ],
            {d0, dimChannels}
          ];
        ]
      ]
    ];

    Block[{$NumberMarks = True},
      Put[<|
        "shard_index" -> shardIndex,
        "all_roundtrips_ok" -> rtOkAll,
        "canon_family_by_id" -> canonFamilyById,
        "pair_records" -> pairRecords
      |>, outM]
    ];
    ws1WriteJSON[repPath, <|
      "request_sha256" -> requestSHA,
      "outputs_sha256" -> AssociationMap[ws1FileSHA, {outM}],
      "passed" -> rtOkAll,
      "mode" -> "shard_step_b",
      "shard_index" -> shardIndex,
      "owned_pairs_processed" -> nOwned,
      "claimed_indices" -> claimedIdxs,
      "nonzero_dim_records" -> Length[pairRecords],
      "all_roundtrips_ok" -> rtOkAll,
      "elapsed_seconds" -> N[AbsoluteTime[] - intStart]
    |>];
    Quiet[DeleteDirectory[shardWorkDir, DeleteContents -> True]];
    Print["[WS1-S3C] Shard ", shardIndex, "/", numShards, " done: owned=", nOwned, " recs=", Length[pairRecords], " rtOk=", rtOkAll, " elapsed=", Round[AbsoluteTime[] - intStart, 0.1], "s"];
    Exit[If[TrueQ[rtOkAll], 0, 2]];
  ]
];

(* ===========================================================================
   MODE 4: "finalize_ir" — Aggregate verified sharded Canonical IR & export report
   =========================================================================== *)
If[runMode === "finalize_ir",
  Module[{shardMFiles = Lookup[req, "shard_step_b_files", {}], allRecs = {},
          targetsByFamD0 = <||>, subsectorsByFamD0 = <||>, emittedFiles = <||>,
          roundtripChecks = {}, allRoundtripsPassed = True, totalCanonIntsChecked = 0,
          spRulesExport, familiesExport = {}, shaAfter, passed},
    Do[
      If[!FileExistsQ[mf], failInterf["Missing shard_step_b file in finalize_ir: " <> mf]];
      Module[{sh = Get[mf]},
        If[!AssociationQ[sh], failInterf["Invalid shard_step_b file in finalize_ir: " <> mf]];
        If[!TrueQ[sh["all_roundtrips_ok"]], allRoundtripsPassed = False];
        canonFamilyById = Join[canonFamilyById, sh["canon_family_by_id"]];
        allRecs = Join[allRecs, sh["pair_records"]];
      ],
      {mf, shardMFiles}
    ];
    Do[
      CreateDirectory[FileNameJoin[{interfBaseDir, "dim" <> ToString[d0]}], CreateIntermediateDirectories -> True];
      emittedFiles[ToString[d0]] = <||>;
      Do[
        Module[{sid = sub["subsector_id"], subRecs, canonExpr = 0, canonInts,
                rtOk = True, outPath, refPath, exportRecs, ciPairs = {}, ciGrouped},
          subRecs = SortBy[
            Select[allRecs, (#["d0"] == d0 && #["subsector_id"] === sid) &],
            {#["slot"], #["born_index"]} &
          ];
          Do[
            If[!TrueQ[r["roundtrip_ok"]], rtOk = False];
            Module[{ex = r["canonical_pair_expr"], terms},
              If[!TrueQ[ex === 0],
                terms = If[Head[ex] === Plus, List @@ ex, {ex}];
                Do[
                  Module[{facs = If[Head[trm] === Times, List @@ trm, {trm}], cis, cfs},
                    cis = Select[facs, MatchQ[#, Global`CanonInt[__]] &];
                    cfs = Select[facs, !MatchQ[#, Global`CanonInt[__]] &];
                    AppendTo[ciPairs, {If[Length[cis] == 1, First[cis], Times @@ cis], Times @@ cfs}];
                  ],
                  {trm, terms}
                ];
              ]
            ],
            {r, subRecs}
          ];
          If[Length[ciPairs] > 0,
            ciGrouped = GroupBy[ciPairs, First -> Last];
            canonExpr = Total[KeyValueMap[
              Function[{ciKey, cList},
                Module[{cTot = Total[cList]},
                  If[TrueQ[cTot === 0], 0, cTot * ciKey]
                ]
              ],
              ciGrouped
            ]];
            Module[{distDiff = (canonExpr /. (Times[pre___, a_Plus, post___, c_Global`CanonInt] :> (Times[pre, post, c] * # & /@ a))) - Total[Lookup[subRecs, "canonical_pair_expr"]]},
              If[!TrueQ[distDiff === 0] && !TrueQ[Collect[distDiff, Global`CanonInt[__], Together] === 0],
                rtOk = False
              ]
            ];
          ];
          If[!rtOk, allRoundtripsPassed = False];

          (* Use {0, Infinity} so level-0 bare CanonInt["fam", {idx}] is NEVER dropped ([A-NEW-P0-4])! *)
          canonInts = DeleteDuplicates[Cases[canonExpr, Global`CanonInt[_String, _List], {0, Infinity}]];
          totalCanonIntsChecked += Length[canonInts];
          Do[
            Module[{fid = ci[[1]], idxs = ci[[2]], kStr = ToString[d0]},
              If[!KeyExistsQ[targetsByFamD0, fid], targetsByFamD0[fid] = <||>];
              If[!KeyExistsQ[targetsByFamD0[fid], kStr], targetsByFamD0[fid][kStr] = {}];
              targetsByFamD0[fid][kStr] = Sort[DeleteDuplicates[Append[targetsByFamD0[fid][kStr], idxs]]];
              If[!KeyExistsQ[subsectorsByFamD0, fid], subsectorsByFamD0[fid] = <||>];
              If[!KeyExistsQ[subsectorsByFamD0[fid], kStr], subsectorsByFamD0[fid][kStr] = {}];
              subsectorsByFamD0[fid][kStr] = Sort[DeleteDuplicates[Append[subsectorsByFamD0[fid][kStr], sid]]];
            ],
            {ci, canonInts}
          ];

          outPath = FileNameJoin[{interfBaseDir, "dim" <> ToString[d0], sid <> ".m"}];
          ws1WriteText[outPath, ws1FormatCanonicalExpr[canonExpr] <> "\n"];
          emittedFiles[ToString[d0]][sid] = outPath;

          exportRecs = (If[KeyExistsQ[#, "shifted_source_expr"],
            <|"slot" -> #["slot"], "born_index" -> #["born_index"], "shifted_source_expr" -> #["shifted_source_expr"], "canonical_pair_expr" -> #["canonical_pair_expr"]|>,
            <|"slot" -> #["slot"], "born_index" -> #["born_index"], "shifted_source_path" -> #["shifted_source_path"], "shifted_source_sha256" -> Lookup[#, "shifted_source_sha256", ""], "canonical_pair_expr" -> #["canonical_pair_expr"]|>
          ] &) /@ subRecs;
          refPath = FileNameJoin[{roundtripRefDir, "dim" <> ToString[d0] <> "_" <> sid <> ".m"}];
          Block[{$NumberMarks = True},
            Put[<|"subsector_id" -> sid, "d0" -> d0, "canonical_m_path" -> outPath, "pair_records" -> exportRecs|>, refPath]
          ];

          AppendTo[roundtripChecks, <|
            "subsector_id" -> sid,
            "d0" -> d0,
            "canon_int_count" -> Length[canonInts],
            "nonzero_pair_count" -> Length[subRecs],
            "is_zero" -> TrueQ[canonExpr === 0],
            "roundtrip_residual_zero" -> rtOk,
            "canonical_m_path" -> outPath,
            "reference_m_path" -> refPath
          |>];
        ],
        {sub, selectedSubsectors}
      ],
      {d0, dimChannels}
    ];

    spRulesExport = <|
      "p1^2" -> If[m1 === 0, "0", ws1FormatCanonicalExpr[m1] <> "^2"],
      "p2^2" -> If[m2 === 0, "0", ws1FormatCanonicalExpr[m2] <> "^2"],
      "p3^2" -> If[m3 === 0, "0", ws1FormatCanonicalExpr[m3] <> "^2"],
      "(p1+p2)^2" -> "s",
      "(p1-p3)^2" -> "t",
      "(p2-p3)^2" -> ws1FormatCanonicalExpr[Expand[m1^2 + m2^2 + m3^2 + m4^2 - Global`s - Global`t]]
    |>;
    Do[
      Module[{fRec = canonFamilyById[fid], tMap = Lookup[targetsByFamD0, fid, <||>],
              sMap = Lookup[subsectorsByFamD0, fid, <||>], activeDims},
        activeDims = Sort[ToExpression /@ Keys[tMap]];
        (* Skip pairwise-cancelled families with 0 surviving targets across all channels ([A-P1-6]) *)
        If[Length[activeDims] == 0, Continue[]];
        AppendTo[familiesExport, <|
          "family_id" -> fid,
          "loop_momenta" -> fRec["loop_momenta"],
          "external_momenta" -> spec["kinematics"]["external_momenta"],
          "momentum_conservation" -> spec["kinematics"]["momentum_conservation"],
          "scalar_product_rules" -> spRulesExport,
          "propagators" -> fRec["propagators"],
          "dimension_channels_active" -> activeDims,
          "kinematic_point" -> spec["kinematics"]["mandelstam_point"],
          "kinematic_point_group" -> spec["kinematics"]["kinematic_point_group"],
          "family_group" -> spec["spec_id"],
          "targets_by_d0" -> tMap,
          "subsectors_by_d0" -> sMap
        |>];
      ],
      {fid, Sort[Keys[canonFamilyById]]}
    ];

    shaAfter = FileHash[req["model_path"], "SHA256", "HexString"];
    passed = allRoundtripsPassed && (totalCanonIntsChecked == 0 || Length[familiesExport] >= 1) && (shaAfter === rt["model_sha256_before"]);
    familyFile = FileNameJoin[{scratchDir, "extracted_families.json"}];
    ws1WriteJSON[familyFile, familiesExport];
    ws1WriteJSON[repPath, <|
      "request_sha256" -> requestSHA,
      "outputs_sha256" -> AssociationMap[ws1FileSHA, Join[{familyFile}, Flatten[Values /@ Values[emittedFiles]], (#["reference_m_path"] & /@ roundtripChecks)]],
      "schema_version" -> "hep_agent.canonical_scalar_interferences.v1",
      "passed" -> passed,
      "spec_id" -> spec["spec_id"],
      "spinor_ordering" -> spinOrd,
      "subsector_count" -> Length[selectedSubsectors],
      "family_count" -> Length[familiesExport],
      "total_canon_ints_checked" -> totalCanonIntsChecked,
      "all_roundtrips_residual_zero" -> allRoundtripsPassed,
      "roundtrip_checks" -> roundtripChecks,
      "emitted_files_by_d0" -> emittedFiles,
      "families" -> familiesExport,
      "zero_mod_edit_verified" -> (shaAfter === rt["model_sha256_before"]),
      "elapsed_seconds" -> N[AbsoluteTime[] - intStart]
    |>];
    Print["[WS1-S3D] Finalize IR done: fams=", Length[familiesExport], " canonInts=", totalCanonIntsChecked, " rtOk=", allRoundtripsPassed, " elapsed=", Round[AbsoluteTime[] - intStart, 0.1], "s"];
    Exit[If[TrueQ[passed], 0, 2]];
  ]
];

(* ===========================================================================
   DEFAULT MODE ("full"): Single-process execution (with fast shift + fallback)
   =========================================================================== *)
writeKinematicsAndEmptyFam[scratchDir];
ws1AbissSym["ImportInput"][];
ws1ApplySpinorOrdering[spinOrd];
Do[
  CreateDirectory[FileNameJoin[{scratchDir, "interferences", "dim" <> ToString[dd]}], CreateIntermediateDirectories -> True];
  CreateDirectory[FileNameJoin[{scratchDir, abissOutSubdir, "dim" <> ToString[dd]}], CreateIntermediateDirectories -> True];
  , {dd, {4, 6, 8}}
];

prepFull = buildPreparedEntries[];
flatEntries = prepFull["flat"];
bornZeroed = prepFull["bornZ"];
nB = Length[bornZeroed];

pairList = {};
nonZeroPairs = {};
fullPropListsByFile = <||>;
Do[
  Module[{slot = ent["slot"], pRes, ampPrepared, activeZero},
    pRes = prepareOneLoopAmp[ent["amp"]];
    ampPrepared = pRes[[1]]; activeZero = pRes[[2]];
    ws1AbissSym["SetZeroMassParticles"][activeZero];
    Do[
      Module[{sqVal, bAmp = bornZeroed[[j]], cName = "Contribution_" <> ToString[slot] <> "_" <> ToString[j] <> ".m", d4FullF, d4Post},
        sqVal = If[TrueQ[ampPrepared === 0] || TrueQ[bAmp === 0],
          0,
          ws1AmpSquare[ampPrepared, bAmp, Sequence @@ ampSquareOpts]
        ];
        If[!FreeQ[sqVal, Global`ws1UnsupportedVectorPolarization | Global`ws1UnsupportedVectorMass],
          failInterf["Unsupported external vector polarization encountered in AmpSquare ([A-ACCEPT-3])"]
        ];
        If[!TrueQ[sqVal === 0] && !TrueQ[xiVal === 1],
          sqVal = ws1PartialFractionPropList[sqVal]
        ];
        If[!(TrueQ[sqVal === 0] || FreeQ[sqVal, ws1PropList]),
          d4FullF = FileNameJoin[{scratchDir, "interferences", "dim4", cName}];
          ws1PutM[d4FullF, ws1PackAbissPair[sqVal]];
          Block[{System`Simplify = Together[#1] &},
            ws1AbissSym["ComputeDimRemAndSave"][slot, j,
              genOpt[ws1AbissSym["ComputeDimRemAndSave"], "Overwrite"] -> True];
          ];
          Do[
            If[!FileExistsQ[FileNameJoin[{scratchDir, "interferences", "dim" <> ToString[dd], cName}]],
              failInterf["ComputeDimRemAndSave failed to produce dim" <> ToString[dd] <> "/" <> cName]
            ],
            {dd, {4, 6, 8}}
          ];
          d4Post = ws1UnpackAbissPair[Get[d4FullF]];
          fullPropListsByFile[cName] = ws1Str /@ DeleteDuplicates[Cases[d4Post, p_ /; Head[p] === ws1PropList, {0, Infinity}]];
          AppendTo[nonZeroPairs, {slot, j, ent["subsector_id"]}];
        ];
        AppendTo[pairList, {slot, j, ent["subsector_id"]}];
      ],
      {j, 1, nB}
    ];
  ],
  {ent, flatEntries}
];

If[Length[nonZeroPairs] > 0,
  ensureAllFamiliesComplete[scratchDir, fullPropListsByFile],
  Global`userIntegralFamiliesNames = {}
];

nonZeroKeySet = Association @ Table[{p[[1]], p[[2]]} -> True, {p, nonZeroPairs}];

Do[
  Module[{slot = p[[1]], j = p[[2]], cName = "Contribution_" <> ToString[p[[1]]] <> "_" <> ToString[p[[2]]] <> ".m"},
    Do[
      Module[{shF = FileNameJoin[{scratchDir, "interferences", "dim" <> ToString[d0], cName}],
              kiF = FileNameJoin[{scratchDir, abissOutSubdir, "dim" <> ToString[d0], cName}],
              rawE, fRes},
        If[!FileExistsQ[shF],
          failInterf["Missing required Contribution file in full mode: " <> shF]
        ];
        rawE = Get[shF];
        fRes = ws1FastShiftAndKira[rawE];
        If[ListQ[fRes] && Length[fRes] == 2,
          ws1PutM[shF, fRes[[1]]];
          ws1PutM[kiF, fRes[[2]]],
          runAbissShiftAndOutputFallback[slot, j, d0];
          If[!FileExistsQ[shF] || !FileExistsQ[kiF],
            failInterf["Abiss ShiftAndSave/GenerateOutput fallback failed for " <> cName]
          ];
        ];
      ],
      {d0, dimChannels}
    ]
  ],
  {p, nonZeroPairs}
];

targetsByFamD0 = <||>;
subsectorsByFamD0 = <||>;
emittedFiles = <||>;
roundtripChecks = {};
allRoundtripsPassed = True;
totalCanonIntsChecked = 0;

Do[
  CreateDirectory[FileNameJoin[{interfBaseDir, "dim" <> ToString[d0]}], CreateIntermediateDirectories -> True];
  emittedFiles[ToString[d0]] = <||>;
  Do[
    Module[{sid = sub["subsector_id"], subPairs, canonPairSum = 0, pairRecords = {},
            canonExpr, canonInts, rtOk = True, aggDiff, outPath, refPath},
      subPairs = Select[pairList, (#[[3]] === sid && Lookup[nonZeroKeySet, Key[{#[[1]], #[[2]]}], False]) &];
      Do[
        Module[{cName = "Contribution_" <> ToString[p[[1]]] <> "_" <> ToString[p[[2]]] <> ".m",
                shF, kiF, sEScalar, kE, cPair, invPair, diffPair},
          shF = FileNameJoin[{scratchDir, "interferences", "dim" <> ToString[d0], cName}];
          kiF = FileNameJoin[{scratchDir, abissOutSubdir, "dim" <> ToString[d0], cName}];
          If[!FileExistsQ[shF] || !FileExistsQ[kiF],
            failInterf["Missing shifted/output file in full mode aggregation: " <> cName]
          ];
          sEScalar = ws1UnpackAbissPair[Get[shF]];
          kE = Get[kiF];
          cPair = ws1SanitizeToCanonicalIR[kE, d0, makeCanonicalFamilyId];
          canonPairSum += cPair;
          If[!(TrueQ[sEScalar === 0] && TrueQ[cPair === 0]),
            invPair = cPair /. Global`CanonInt[fid_String, idxList_List] :> reconstructCanonIntTagged[fid, idxList];
            diffPair = ws1ExactLoopIntegrandDiff[sEScalar, invPair];
            If[!TrueQ[diffPair === 0], rtOk = False];
            AppendTo[pairRecords, <|
              "slot" -> p[[1]],
              "born_index" -> p[[2]],
              "shifted_source_expr" -> sEScalar,
              "canonical_pair_expr" -> cPair
            |>];
          ];
        ],
        {p, subPairs}
      ];

      canonExpr = If[TrueQ[canonPairSum === 0], 0, Collect[canonPairSum, Global`CanonInt[__], Together]];
      aggDiff = If[Length[pairRecords] == 0,
        canonExpr,
        Collect[Expand[canonExpr - Total[Lookup[pairRecords, "canonical_pair_expr"]]], Global`CanonInt[__], Together]
      ];
      If[!TrueQ[aggDiff === 0], rtOk = False];
      If[!rtOk, allRoundtripsPassed = False];

      canonInts = DeleteDuplicates[Cases[canonExpr, Global`CanonInt[_String, _List], {0, Infinity}]];
      totalCanonIntsChecked += Length[canonInts];

      Do[
        Module[{fid = ci[[1]], idxs = ci[[2]], kStr = ToString[d0]},
          If[!KeyExistsQ[targetsByFamD0, fid], targetsByFamD0[fid] = <||>];
          If[!KeyExistsQ[targetsByFamD0[fid], kStr], targetsByFamD0[fid][kStr] = {}];
          targetsByFamD0[fid][kStr] = Sort[DeleteDuplicates[Append[targetsByFamD0[fid][kStr], idxs]]];
          If[!KeyExistsQ[subsectorsByFamD0, fid], subsectorsByFamD0[fid] = <||>];
          If[!KeyExistsQ[subsectorsByFamD0[fid], kStr], subsectorsByFamD0[fid][kStr] = {}];
          subsectorsByFamD0[fid][kStr] = Sort[DeleteDuplicates[Append[subsectorsByFamD0[fid][kStr], sid]]];
        ],
        {ci, canonInts}
      ];

      outPath = FileNameJoin[{interfBaseDir, "dim" <> ToString[d0], sid <> ".m"}];
      ws1WriteText[outPath, ws1FormatCanonicalExpr[canonExpr] <> "\n"];
      emittedFiles[ToString[d0]][sid] = outPath;

      refPath = FileNameJoin[{roundtripRefDir, "dim" <> ToString[d0] <> "_" <> sid <> ".m"}];
      Block[{$NumberMarks = True},
        Put[<|"subsector_id" -> sid, "d0" -> d0, "canonical_m_path" -> outPath, "pair_records" -> pairRecords|>, refPath]
      ];

      AppendTo[roundtripChecks, <|
        "subsector_id" -> sid,
        "d0" -> d0,
        "canon_int_count" -> Length[canonInts],
        "nonzero_pair_count" -> Length[pairRecords],
        "is_zero" -> TrueQ[canonExpr === 0],
        "roundtrip_residual_zero" -> rtOk,
        "canonical_m_path" -> outPath,
        "reference_m_path" -> refPath
      |>];
    ],
    {sub, selectedSubsectors}
  ],
  {d0, dimChannels}
];

spRulesExport = <|
  "p1^2" -> If[m1 === 0, "0", ws1FormatCanonicalExpr[m1] <> "^2"],
  "p2^2" -> If[m2 === 0, "0", ws1FormatCanonicalExpr[m2] <> "^2"],
  "p3^2" -> If[m3 === 0, "0", ws1FormatCanonicalExpr[m3] <> "^2"],
  "(p1+p2)^2" -> "s",
  "(p1-p3)^2" -> "t",
  "(p2-p3)^2" -> ws1FormatCanonicalExpr[Expand[m1^2 + m2^2 + m3^2 + m4^2 - Global`s - Global`t]]
|>;

familiesExport = {};
Do[
  Module[{fRec = canonFamilyById[fid], tMap = Lookup[targetsByFamD0, fid, <||>],
          sMap = Lookup[subsectorsByFamD0, fid, <||>], activeDims},
    activeDims = Sort[ToExpression /@ Keys[tMap]];
    If[Length[activeDims] == 0, Continue[]];
    AppendTo[familiesExport, <|
      "family_id" -> fid,
      "loop_momenta" -> fRec["loop_momenta"],
      "external_momenta" -> spec["kinematics"]["external_momenta"],
      "momentum_conservation" -> spec["kinematics"]["momentum_conservation"],
      "scalar_product_rules" -> spRulesExport,
      "propagators" -> fRec["propagators"],
      "dimension_channels_active" -> activeDims,
      "kinematic_point" -> spec["kinematics"]["mandelstam_point"],
      "kinematic_point_group" -> spec["kinematics"]["kinematic_point_group"],
      "family_group" -> spec["spec_id"],
      "targets_by_d0" -> tMap,
      "subsectors_by_d0" -> sMap
    |>];
  ],
  {fid, Sort[Keys[canonFamilyById]]}
];

shaAfter = FileHash[req["model_path"], "SHA256", "HexString"];
passed = allRoundtripsPassed && (totalCanonIntsChecked == 0 || Length[familiesExport] >= 1) && (shaAfter === rt["model_sha256_before"]);

familyFile = FileNameJoin[{scratchDir, "extracted_families.json"}];
ws1WriteJSON[familyFile, familiesExport];
ws1WriteJSON[repPath, <|
  "request_sha256" -> requestSHA,
  "outputs_sha256" -> AssociationMap[ws1FileSHA, Join[{familyFile}, Flatten[Values /@ Values[emittedFiles]], (#["reference_m_path"] & /@ roundtripChecks)]],
  "schema_version" -> "hep_agent.canonical_scalar_interferences.v1",
  "passed" -> passed,
  "spec_id" -> spec["spec_id"],
  "spinor_ordering" -> spinOrd,
  "subsector_count" -> Length[selectedSubsectors],
  "family_count" -> Length[familiesExport],
  "total_canon_ints_checked" -> totalCanonIntsChecked,
  "all_roundtrips_residual_zero" -> allRoundtripsPassed,
  "roundtrip_checks" -> roundtripChecks,
  "emitted_files_by_d0" -> emittedFiles,
  "families" -> familiesExport,
  "zero_mod_edit_verified" -> (shaAfter === rt["model_sha256_before"]),
  "elapsed_seconds" -> N[AbsoluteTime[] - intStart]
|>];

Exit[If[TrueQ[passed], 0, 2]];
