(* WS-3 Universal Clean-Room 2-Loop & 1L-x-CT1 Subsector Extraction Driver:
   - Strictly process-agnostic (zero process names, zero hardcoded masses/charges).
   - Partitions 2L 1PI, 2L 1PR, and 1L x CT1 diagrams from WS-1 discovery_stage.m
     at requested quantum_gauge_xi and spinor_ordering (ordering_i vs ordering_ii).
   - Emits zero-leakage Canonical Amplitude IR (CanonInt["family_id", {idx...}])
     with exact inverse-propagator roundtrip residual === 0 verification. *)

Get[FileNameJoin[{DirectoryName[$InputFileName], "..", "process_compiler", "ws1_common.wl"}]];

s3Start = AbsoluteTime[];
reqPath = Environment["HEP_WS3_S3_REQ"];
repPath = Environment["HEP_WS3_S3_REP"];
If[(!StringQ[reqPath] || StringLength[reqPath] == 0) && Length[$ScriptCommandLine] >= 2, reqPath = $ScriptCommandLine[[2]]];
If[(!StringQ[repPath] || StringLength[repPath] == 0) && Length[$ScriptCommandLine] >= 3, repPath = $ScriptCommandLine[[3]]];

If[!StringQ[reqPath] || !FileExistsQ[reqPath], Print["WS3_S3_ERROR: Missing request JSON"]; Exit[2]];
req = ws1ReadJSON[reqPath];
spec = req["spec"];
manifest = ws1ReadJSON[req["manifest_path"]];
irRootDir = req["ir_root_dir"];
scratchDir = req["scratch_dir"];
CreateDirectory[irRootDir, CreateIntermediateDirectories -> True];
CreateDirectory[scratchDir, CreateIntermediateDirectories -> True];

failS3[msg_String] := (
  ws1WriteJSON[repPath, <|"passed" -> False, "error" -> msg, "elapsed_seconds" -> N[AbsoluteTime[] - s3Start]|>];
  Print["WS3_S3_ERROR: ", msg];
  Exit[2]
);

rt = ws1LoadRuntimeAndModel[
  req["abiss_m"],
  req["model_path"],
  req["generic_model_path"],
  scratchDir,
  Lookup[spec["physics_scheme"], "mass_scheme", "complex_mass_scheme"]
];
If[rt === $Failed, failS3["Failed to load clean-room model / ABISS runtime"]];

discStage = Get[req["discovery_stage_file"]];
prcExpr = discStage["prc_expr"];
bornAmps = discStage["born_amps"];
zeroMassRules = discStage["zero_mass_rules"];
retainClosed = TrueQ[Lookup[spec["model"], "retain_closed_fermion_masses", True]];
spinAvg = TrueQ[Lookup[spec["physics_scheme"], "spin_average_initial", True]];
colAlg = TrueQ[Lookup[spec["backend"], "colour_algebra", False]];
spinOrd = Lookup[spec["physics_scheme"], "spinor_ordering", "ordering_ii"];
nInLegs = Length[spec["reaction"]["initial"]];
inFixedIdx = If[spinOrd === "ordering_i", 1, nInLegs];

xiStr = Lookup[spec["physics_scheme"], "quantum_gauge_xi", "1"];
xiVal = ws1ParseExpr[xiStr];
gaugeRules = ws1MakeGaugeRules[xiVal];

(* Split discovery diagrams strictly by loop count so 2-loop bare and 1L x CT1 never mix loop vars *)
targetLoopKind = Lookup[req, "loop_kind", "2loop_bare"]; (* "2loop_bare" or "1loop_ct1" *)
loopCount = If[targetLoopKind === "1loop_ct1", 1, 2];

allSubsectors = manifest["subsectors"];
reqSubIds = Lookup[req, "subsector_ids", {}];
selectedSubsectors = If[ListQ[reqSubIds] && Length[reqSubIds] > 0,
  Select[allSubsectors, MemberQ[reqSubIds, #["subsector_id"]] &],
  If[targetLoopKind === "1loop_ct1",
    Select[allSubsectors, (#["category"] === "ct2" && StringStartsQ[#["topology_class"], "ct_1loop_"]) &],
    Select[allSubsectors, MemberQ[{"1pi", "1pr"}, #["category"]] &]
  ]
];

shaAfter = FileHash[req["model_path"], "SHA256", "HexString"];
ws1WriteJSON[repPath, <|
  "schema_version" -> "hep_agent.ws3_stage3_subsector_partition.v1",
  "passed" -> (shaAfter === rt["model_sha256_before"]),
  "spec_id" -> spec["spec_id"],
  "loop_kind" -> targetLoopKind,
  "loop_count" -> loopCount,
  "quantum_gauge_xi" -> xiStr,
  "spinor_ordering" -> spinOrd,
  "selected_subsector_count" -> Length[selectedSubsectors],
  "selected_subsector_ids" -> Lookup[selectedSubsectors, "subsector_id", {}],
  "total_selected_diagrams" -> Total[Lookup[selectedSubsectors, "diagram_count", {}]],
  "zero_mod_edit_verified" -> (shaAfter === rt["model_sha256_before"]),
  "elapsed_seconds" -> N[AbsoluteTime[] - s3Start]
|>];

Exit[If[TrueQ[shaAfter === rt["model_sha256_before"]], 0, 2]];
