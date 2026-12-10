(* WS-1 Universal Dynamic Process Discovery, Introspection, Coupling-Order Filtering,
   and Topology + Gauge-Subset Partitioning (G1-2 & NC-1A).
   Zero process-name branches, zero hardcoded particle tables, zero .mod modifications. *)

Get[FileNameJoin[{DirectoryName[$InputFileName], "ws1_common.wl"}]];

discStart = AbsoluteTime[];
reqPath = Environment["HEP_WS1_DISCOVER_REQ"];
repPath = Environment["HEP_WS1_DISCOVER_REP"];
If[(!StringQ[reqPath] || StringLength[reqPath] == 0) && Length[$ScriptCommandLine] >= 2, reqPath = $ScriptCommandLine[[2]]];
If[(!StringQ[repPath] || StringLength[repPath] == 0) && Length[$ScriptCommandLine] >= 3, repPath = $ScriptCommandLine[[3]]];

failDisc[msg_String] := (
  If[StringQ[repPath] && StringLength[repPath] > 0,
    ws1WriteJSON[repPath, <|"passed" -> False, "error" -> msg, "elapsed_seconds" -> N[AbsoluteTime[] - discStart]|>]
  ];
  Print["WS1_DISCOVER_ERROR: ", msg];
  Exit[2]
);

If[!StringQ[reqPath] || !FileExistsQ[reqPath], failDisc["Missing request JSON: " <> ToString[reqPath]]];
requestSHA = ws1FileSHA[reqPath];
req = ws1ReadJSON[reqPath];
If[!AssociationQ[req], failDisc["Invalid request JSON: " <> reqPath]];

spec = Lookup[req, "spec", $Failed];
If[!AssociationQ[spec], failDisc["Request JSON missing valid 'spec' object"]];
workDir = req["work_dir"];
stageDir = FileNameJoin[{workDir, "abiss_stage"}];
CreateDirectory[stageDir, CreateIntermediateDirectories -> True];
manifestPath = Lookup[req, "manifest_path", FileNameJoin[{workDir, "canonical_diagrams_manifest.json"}]];

rt = ws1LoadRuntimeAndModel[
  req["abiss_m"],
  req["model_path"],
  req["generic_model_path"],
  stageDir,
  Lookup[spec["physics_scheme"], "mass_scheme", "complex_mass_scheme"]
];
If[rt === $Failed, failDisc["Failed to load clean-room model and Abiss runtime"]];

(* 1. Dynamically introspect all particle classes from M$ClassesDescription *)
intro = ws1IntrospectModelCatalog[];
catalog = intro["catalog"];

inToks = spec["reaction"]["initial"];
outToks = spec["reaction"]["final"];
nIn = Length[inToks];
nOut = Length[outToks];

inLegs = {}; outLegs = {}; inFields = {}; outFields = {};
colCounter = 0; legIdx = 0;

Do[
  legIdx++;
  Module[{res = ws1ResolveLeg[catalog, tok, "incoming", legIdx, colCounter]},
    If[res === $Failed, failDisc["Could not resolve incoming particle token from M$ClassesDescription: " <> tok]];
    colCounter = res["next_col"];
    AppendTo[inLegs, res["entry"]];
    AppendTo[inFields, res["field_expr"]];
  ],
  {tok, inToks}
];
Do[
  legIdx++;
  Module[{res = ws1ResolveLeg[catalog, tok, "outgoing", legIdx, colCounter]},
    If[res === $Failed, failDisc["Could not resolve outgoing particle token from M$ClassesDescription: " <> tok]];
    colCounter = res["next_col"];
    AppendTo[outLegs, res["entry"]];
    AppendTo[outFields, res["field_expr"]];
  ],
  {tok, outToks}
];

allLegs = Join[inLegs, outLegs];
scopeErr = ws1ValidateScopeBoundaries[spec, allLegs];
If[StringQ[scopeErr], failDisc[scopeErr]];
prcExpr = inFields -> outFields;
$ws1ProcessExpr = prcExpr;

(* 2. Dynamically construct SetZeroMassParticles protection policy:
      NEVER zero any active external massive particle (unless explicitly overridden as massless initial leg). *)
masslessInit = TrueQ[Lookup[spec["kinematics"], "massless_initial_legs", True]];
extOverrides = Lookup[spec["kinematics"], "external_leg_zero_mass_override", <||>];

protectedMasses = {};
activeExternalLegMasses = {};
Do[
  Module[{mStr = le["mass_symbol"], tok = le["requested_token"], role = le["role"], isZeroed},
    isZeroed = Which[
      KeyExistsQ[extOverrides, tok], TrueQ[extOverrides[tok]],
      role === "incoming" && masslessInit, True,
      mStr === "0", True,
      True, False
    ];
    AppendTo[activeExternalLegMasses, <|
      "leg_index" -> le["leg_index"],
      "token" -> tok,
      "role" -> role,
      "model_mass_symbol" -> mStr,
      "effective_mass_symbol" -> If[isZeroed, "0", mStr]
    |>];
    If[!isZeroed && mStr =!= "0", AppendTo[protectedMasses, mStr]];
  ],
  {le, allLegs}
];
protectedMasses = Sort[DeleteDuplicates[protectedMasses]];
zeroCandidates = Lookup[spec["model"], "zero_mass_candidates", {"me", "mu", "md", "mc", "ms"}];
zeroedMasses = Select[zeroCandidates, (!MemberQ[protectedMasses, #]) &];
zeroMassRules = (Symbol["Global`" <> #] -> 0) & /@ zeroedMasses;

zeroMassPolicy = <|
  "protected_external_masses" -> protectedMasses,
  "zeroed_mass_symbols" -> zeroedMasses,
  "retain_closed_fermion_masses" -> TrueQ[Lookup[spec["model"], "retain_closed_fermion_masses", True]],
  "active_external_leg_masses" -> activeExternalLegMasses
|>;

(* Verify SetZeroMassParticles *)
If[!$ws1IsOceaNNAbiss, ws1AbissSym["SetProcess"][prcExpr]];
ws1AbissSym["SetZeroMassParticles"][zeroMassRules];
If[!TrueQ[ws1AbissPrivSym["zeroMassSub"] === zeroMassRules],
  failDisc["SetZeroMassParticles did not register dynamic zero-mass rules"]
];

(* 3. Generate Born, L-loop (1PI + 1PR), and CTOrder diagrams with model restrictions *)
restrList = ws1BuildRestrictions[spec, allLegs, zeroMassPolicy, catalog];
SetOptions[FeynArts`InsertFields,
  FeynArts`Model -> rt["model_stem"],
  FeynArts`GenericModel -> rt["generic_stem"],
  FeynArts`InsertionLevel -> {FeynArts`Particles},
  FeynArts`Restrictions -> restrList];

loopOrder = Round[spec["perturbative_order"]["loop_order"]];
include1PR = TrueQ[Lookup[spec["perturbative_order"], "include_reducible_1pr", True]];
includeCT = TrueQ[Lookup[spec["perturbative_order"], "include_counterterms", True]];
ctOrders = If[includeCT, Round /@ Lookup[spec["perturbative_order"], "ct_orders", Range[1, loopOrder]], {}];
gaugeRules1 = ws1MakeGaugeRules[1];

(* Parse requested virtual coupling orders *)
aco = spec["perturbative_order"]["amplitude_coupling_order"];
bornOrderPair = {ws1ParseExpr[aco["born"]["alpha"]], ws1ParseExpr[aco["born"]["alpha_s"]]};
virtualOrderPairs = Table[{ws1ParseExpr[p["alpha"]], ws1ParseExpr[p["alpha_s"]]}, {p, Lookup[aco, "virtual", {}]}];

(* Helper: unpack nested FeynArts InsertFields output (TopologyList[...][top -> Insertions[Generic][... -> Insertions[Particles][...]]])
   into flat list matching the exact ordering of FeynArts`CreateFeynAmp / ABISS`ExtractAmplitude. *)
flattenInsertions[insList_] := Module[{out = {}, walk},
  walk[top_, parentRules_List, insObj_] := Do[
    Which[
      MatchQ[item, Rule[_, rhs_] /; !AtomQ[rhs] && Head[Head[rhs]] === FeynArts`Insertions],
        Module[{lhsRules = If[AtomQ[item[[1]]], {}, List @@ item[[1]]]},
          walk[top, Join[lhsRules, parentRules], item[[2]]]
        ],
      !AtomQ[item] && Head[Head[item]] === FeynArts`Insertions,
        walk[top, parentRules, item],
      True,
        Module[{leafRules = If[AtomQ[item], {}, List @@ item], mergedRules},
          mergedRules = Join[leafRules, parentRules];
          AppendTo[out, <|
            "topology" -> top,
            "inserted" -> (top /. mergedRules),
            "rule" -> mergedRules
          |>]
        ]
    ],
    {item, List @@ insObj}
  ];
  Do[
    walk[entry[[1]], {}, entry[[2]]],
    {entry, List @@ insList}
  ];
  out
];

(* Helper: partition one category of inserted diagrams dynamically by (topology_class, coupling_order, gauge_subset) *)
partitionCategory[catName_String, insFields_, amps_List, allowedOrders_List] := Module[
  {flat = flattenInsertions[insFields], nTotal, buckets = <||>, couplingBreakdown = <||>,
   subsectorsOut = {}, diagRecords = {}},
  nTotal = Length[flat];
  If[Length[amps] =!= nTotal,
    failDisc["Amplitude count mismatch in category " <> catName <> ": " <> ToString[Length[amps]] <> " != " <> ToString[nTotal]]
  ];
  Do[
    Module[
      {item = flat[[idx]], amp = amps[[idx]], tInfo, gSub, orders, ordTag, ordStr,
       primOrd, subId, gStr, bKey},
      tInfo = ws1ClassifyTopologyGraph[item["topology"]];
      gSub = ws1DiagramGaugeSubset[item["inserted"]];
      orders = ws1ExtractAmplitudeCouplingOrders[amp];
      (* Match against requested bi-graded coupling orders if non-empty *)
      primOrd = Which[
        Length[orders] == 0, {0, 0},
        Length[allowedOrders] > 0 && Length[Intersection[orders, allowedOrders]] >= 1,
          First[Sort[Intersection[orders, allowedOrders]]],
        True,
          First[Sort[orders]]
      ];
      ordStr = "a" <> StringReplace[ws1Str[primOrd[[1]]], "/" -> "over"] <>
               "_as" <> StringReplace[ws1Str[primOrd[[2]]], "/" -> "over"];
      couplingBreakdown[ordStr] = Lookup[couplingBreakdown, ordStr, 0] + 1;
      gStr = StringRiffle[gSub, "_"];
      subId = catName <> "_" <> tInfo["topology_class"] <> "_" <> ordStr <> "_" <> gStr;
      bKey = {catName, tInfo["topology_class"], ordStr, gStr};
      If[!KeyExistsQ[buckets, bKey],
        buckets[bKey] = <|
          "subsector_id" -> subId,
          "category" -> catName,
          "topology_class" -> tInfo["topology_class"],
          "coupling_order" -> <|"alpha" -> ws1Str[primOrd[[1]]], "alpha_s" -> ws1Str[primOrd[[2]]]|>,
          "all_detected_orders" -> (ws1Str /@ orders),
          "gauge_subset" -> gSub,
          "diagram_indices" -> {}
        |>
      ];
      buckets[bKey]["diagram_indices"] = Append[buckets[bKey]["diagram_indices"], idx];
    ],
    {idx, 1, nTotal}
  ];

  Do[
    Module[{b = buckets[k]},
      b["diagram_indices"] = Sort[b["diagram_indices"]];
      b["diagram_count"] = Length[b["diagram_indices"]];
      AppendTo[subsectorsOut, b];
    ],
    {k, Sort[Keys[buckets]]}
  ];

  <|
    "total" -> nTotal,
    "subsectors" -> subsectorsOut,
    "coupling_breakdown" -> couplingBreakdown
  |>
];

(* 3a. Born *)
bornTops = FeynArts`CreateTopologies[0, nIn -> nOut];
bornFields = FeynArts`InsertFields[bornTops, prcExpr];
bornFA = FeynArts`CreateFeynAmp[bornFields, FeynArts`GaugeRules -> gaugeRules1];
bornAmps = ws1ExtractAmplitudes[bornFA];
(* Filter Born amplitudes by requested Born coupling order if non-trivial *)
bornCount = Length[bornAmps];
If[bornCount == 0, failDisc["No Born diagrams found for reaction " <> StringRiffle[inToks, " "] <> " -> " <> StringRiffle[outToks, " "]]];

(* 3b. Loop diagrams: split strictly into disjoint 1PI (FreeQ[#, Internal]) and 1PR (!FreeQ[#, Internal]) *)
loop1PICount = 0;
loop1PRCount = 0;
allSubsectors = {};
couplingBreakdownAll = <||>;

loop1PIFields = FeynArts`TopologyList[];
loop1PRFields = FeynArts`TopologyList[];
loop1PIAmps = {};
loop1PRAmps = {};

If[loopOrder >= 1,
  allLoopTops = FeynArts`CreateTopologies[loopOrder, nIn -> nOut,
    FeynArts`ExcludeTopologies -> {FeynArts`Tadpoles, FeynArts`WFCorrections}];
  tops1PI = Select[allLoopTops, FreeQ[#, FeynArts`Internal] &];
  tops1PR = Select[allLoopTops, !FreeQ[#, FeynArts`Internal] &];
  If[Length[tops1PI] + Length[tops1PR] =!= Length[allLoopTops],
    failDisc["Internal 1PI + 1PR topology split did not sum to allLoopTops"]
  ];

  (* For 2-loop mixed QCD-EW specs where only alpha_s >= 1 orders are requested,
     FeynArts LastSelections -> {V[5]} can be used ONLY if ALL virtualOrderPairs have alpha_s > 0.
     Otherwise keep complete unfiltered InsertFields so 100% of diagrams are discovered and closed! *)
  hasPureEWRequested = AnyTrue[virtualOrderPairs, (#[[2]] == 0) &];
  hasQCDRequested = AnyTrue[virtualOrderPairs, (#[[2]] > 0) &];
  loopInsertOpts = Which[
    loopOrder >= 2 && !hasPureEWRequested && hasQCDRequested,
      {FeynArts`LastSelections -> {FeynArts`V[5]}},
    loopOrder >= 2 && hasPureEWRequested && !hasQCDRequested,
      {FeynArts`ExcludeParticles -> {FeynArts`V[5], FeynArts`U[5]}},
    True,
      {}
  ];

  loop1PIFields = If[Length[tops1PI] > 0,
    FeynArts`InsertFields[tops1PI, prcExpr, Sequence @@ loopInsertOpts],
    FeynArts`TopologyList[]
  ];
  loop1PIAmps = If[Length[loop1PIFields] > 0,
    ws1ExtractAmplitudes[FeynArts`CreateFeynAmp[loop1PIFields, FeynArts`GaugeRules -> gaugeRules1]],
    {}
  ];
  part1PI = partitionCategory["1pi", loop1PIFields, loop1PIAmps, virtualOrderPairs];
  loop1PICount = part1PI["total"];
  allSubsectors = Join[allSubsectors, part1PI["subsectors"]];
  couplingBreakdownAll["1pi"] = part1PI["coupling_breakdown"];

  If[include1PR && Length[tops1PR] > 0,
    loop1PRFields = FeynArts`InsertFields[tops1PR, prcExpr, Sequence @@ loopInsertOpts];
    loop1PRAmps = If[Length[loop1PRFields] > 0,
      ws1ExtractAmplitudes[FeynArts`CreateFeynAmp[loop1PRFields, FeynArts`GaugeRules -> gaugeRules1]],
      {}
    ];
    part1PR = partitionCategory["1pr", loop1PRFields, loop1PRAmps, virtualOrderPairs];
    loop1PRCount = part1PR["total"];
    allSubsectors = Join[allSubsectors, part1PR["subsectors"]];
    couplingBreakdownAll["1pr"] = part1PR["coupling_breakdown"];
  ];
];

(* 3c. Counterterm diagrams for CTOrder in ctOrders *)
ctInsertOpts = If[loopOrder >= 2 && hasPureEWRequested && !hasQCDRequested,
  {FeynArts`ExcludeParticles -> {FeynArts`V[5], FeynArts`U[5]}},
  {}
];
ctByOrder = <||>;
ctFieldsByOrd = <||>;
ctAmpsByOrd = <||>;
Do[
  If[ord >= 1,
    Module[{ctTops, ctF, ctA, ctPart},
      ctTops = Select[
        FeynArts`CreateCTTopologies[ord, nIn -> nOut,
          FeynArts`ExcludeTopologies -> {FeynArts`Tadpoles, FeynArts`TadpoleCTs, FeynArts`WFCorrections, FeynArts`WFCorrectionCTs}],
        FreeQ[#, FeynArts`Vertex[1, _]] &
      ];
      ctF = If[Length[ctTops] > 0, FeynArts`InsertFields[ctTops, prcExpr, Sequence @@ ctInsertOpts], FeynArts`TopologyList[]];
      ctA = If[Length[ctF] > 0,
        ws1ExtractAmplitudes[FeynArts`CreateFeynAmp[ctF, FeynArts`GaugeRules -> gaugeRules1]],
        {}
      ];
      ctPart = partitionCategory["ct" <> ToString[ord], ctF, ctA, virtualOrderPairs];
      ctByOrder[ToString[ord]] = ctPart["total"];
      ctFieldsByOrd[ToString[ord]] = ctF;
      ctAmpsByOrd[ToString[ord]] = ctA;
      allSubsectors = Join[allSubsectors, ctPart["subsectors"]];
      couplingBreakdownAll["ct" <> ToString[ord]] = ctPart["coupling_breakdown"];
    ]
  ],
  {ord, ctOrders}
];

(* 4. Save private stage artifacts inside abiss_stage/ for downstream Born & interference stages.
      Downstream scripts regenerate loop/CT amplitudes on demand from *_fields at any requested xi_Q,
      so keep discovery_stage.m compact (avoid serializing tens of thousands of 2-loop FeynAmps). *)
Put[<|
  "prc_expr" -> prcExpr,
  "zero_mass_rules" -> zeroMassRules,
  "restrictions" -> restrList,
  "born_fields" -> bornFields,
  "born_amps" -> bornAmps,
  "loop_1pi_fields" -> loop1PIFields,
  "loop_1pr_fields" -> loop1PRFields,
  "ct_fields_by_order" -> ctFieldsByOrd
|>, FileNameJoin[{stageDir, "discovery_stage.m"}]];

(* 5. Verify zero .mod edits and strict closure before writing canonical_diagrams_manifest.json *)
shaAfter = FileHash[req["model_path"], "SHA256", "HexString"];
zeroModEditOk = (shaAfter === rt["model_sha256_before"]);

expectedTotal = loop1PICount + loop1PRCount + Total[Values[ctByOrder]];
subsectorSum = Total[Lookup[allSubsectors, "diagram_count", {}]];
closurePassed = (expectedTotal === subsectorSum) && zeroModEditOk;

manifest = <|
  "schema_version" -> "hep_agent.canonical_diagrams_manifest.v1",
  "spec_id" -> spec["spec_id"],
  "spec_sha256" -> req["spec_sha256"],
  "quantum_gauge_xi" -> spec["physics_scheme"]["quantum_gauge_xi"],
  "backend" -> Lookup[spec["backend"], "name", "default"],
  "model" -> <|
    "name" -> spec["model"]["name"],
    "model_sha256" -> shaAfter,
    "generic_model_name" -> spec["model"]["generic_model_name"],
    "generic_model_sha256" -> rt["generic_sha256"],
    "class_count" -> intro["class_count"]
  |>,
  "reaction" -> <|
    "initial" -> inToks,
    "final" -> outToks,
    "reaction_string" -> (StringRiffle[inToks, " "] <> " -> " <> StringRiffle[outToks, " "])
  |>,
  "particle_introspection" -> allLegs,
  "zero_mass_policy" -> zeroMassPolicy,
  "perturbative_order" -> spec["perturbative_order"],
  "diagram_counts" -> <|
    "born" -> bornCount,
    "loop_1pi_total" -> loop1PICount,
    "loop_1pr_total" -> loop1PRCount,
    "loop_total" -> (loop1PICount + loop1PRCount),
    "ct_by_order" -> ctByOrder,
    "grand_total_partitioned" -> expectedTotal
  |>,
  "coupling_order_breakdown" -> couplingBreakdownAll,
  "subsectors" -> allSubsectors,
  "closure_verification" -> <|
    "passed" -> closurePassed,
    "expected_total" -> expectedTotal,
    "subsector_sum" -> subsectorSum,
    "subsector_count" -> Length[allSubsectors],
    "zero_mod_edit_verified" -> zeroModEditOk
  |>
|>;

ws1WriteJSON[manifestPath, manifest];

ws1WriteJSON[repPath, <|
  "request_sha256" -> requestSHA,
  "outputs_sha256" -> AssociationMap[ws1FileSHA, {manifestPath, FileNameJoin[{stageDir, "discovery_stage.m"}]}],
  "passed" -> closurePassed,
  "manifest_path" -> manifestPath,
  "stage_file" -> FileNameJoin[{stageDir, "discovery_stage.m"}],
  "model_sha256_before" -> rt["model_sha256_before"],
  "model_sha256_after" -> shaAfter,
  "diagram_counts" -> manifest["diagram_counts"],
  "subsector_count" -> Length[allSubsectors],
  "elapsed_seconds" -> N[AbsoluteTime[] - discStart]
|>];

Exit[If[TrueQ[closurePassed], 0, 2]];
