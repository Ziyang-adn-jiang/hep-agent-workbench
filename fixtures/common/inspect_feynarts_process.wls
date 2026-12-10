(* Dynamic FeynArts BFM process discovery, quantum-number introspection,
   1PI diagram partition closure verifier, and card synthesizer for
   massless incoming e- e+ -> massive equal-mass fermion pair f fbar (m_f > 0)
   in Denner BFM (xi_Q = 1, SMbgfQCD_Anglerfish_Modified) + Complex-Mass Scheme. *)

$HistoryLength = 0;
discStart = AbsoluteTime[];
discOutDir = Environment["HEP_DISCOVERY_OUT"];
discRawFermion = Environment["HEP_DISCOVERY_FINAL_STATE"];
discSector = If[StringQ[Environment["HEP_DISCOVERY_SECTOR"]] && StringLength[Environment["HEP_DISCOVERY_SECTOR"]] > 0,
  ToUpperCase[StringTrim[Environment["HEP_DISCOVERY_SECTOR"]]], "NLO_FULL"];

If[!StringQ[discOutDir] || StringLength[discOutDir] == 0,
  Print["HEP_DISCOVERY_OUT is required"]; Exit[2]];
If[!DirectoryQ[discOutDir], CreateDirectory[discOutDir, CreateIntermediateDirectories -> True]];

discReport = <|
  "schema_version" -> 1,
  "passed" -> False,
  "requested_final_state" -> discRawFermion,
  "requested_sector" -> discSector,
  "model" -> "SMbgfQCD_Anglerfish_Modified",
  "generic_model" -> "Lorentzbgf",
  "checks" -> {}
|>;
discCheck[name_String, val_] := (
  discReport["checks"] = Append[discReport["checks"], <|"name" -> name, "passed" -> TrueQ[val]|>]
);
discWrite[] := (
  discReport["elapsed_seconds"] = N[AbsoluteTime[] - discStart];
  Export[FileNameJoin[{discOutDir, "discovery_report.json"}], discReport, "RawJSON"]
);
discFail[msg_String] := (
  discReport["error"] = msg;
  discWrite[];
  Print[msg];
  Exit[2]
);

If[!MemberQ[{"NLO_FULL", "AA", "ZA", "ZZ", "WW"}, discSector],
  discFail["Unsupported requested_sector: " <> ToString[discSector]]];

(* Map canonical fermion token to FeynArts SM fermion class (F[type, {gen, ...}]);
   actual quantum numbers, mass symbols, colour indices, couplings, and diagram counts
   are introspected live from the FeynArts model and generated amplitudes below. *)
normTok = StringReplace[ToLowerCase[StringTrim[ToString[discRawFermion]]],
  {"+" -> "", "-" -> "", "bar" -> "", " " -> "", "_" -> ""}];

If[MemberQ[{"e", "electron", "positron"}, normTok],
  discFail["e- e+ -> e- e+ (Bhabha scattering) has massless external electrons (me=0) and t-channel exchange, outside the massive s-channel pair scope (p1^2=p2^2=0, p3^2=p4^2=m_f^2>0)."]];
If[MemberQ[{"nu", "nue", "numu", "nutau", "neutrino"}, normTok],
  discFail["Neutrino final states are massless (m_nu=0) in SMbgfQCD_Anglerfish_Modified and outside massive pair scope (m_f > 0)."]];

fermionLocator = Switch[normTok,
  "mu" | "muon", <|"canonical" -> "mu", "pair" -> {"mu-", "mu+"}, "process" -> "e- e+ -> mu- mu+", "fa_type" -> 2, "gen" -> 2|>,
  "tau" | "tauon", <|"canonical" -> "tau", "pair" -> {"tau-", "tau+"}, "process" -> "e- e+ -> tau- tau+", "fa_type" -> 2, "gen" -> 3|>,
  "u" | "up", <|"canonical" -> "u", "pair" -> {"u", "ubar"}, "process" -> "e- e+ -> u ubar", "fa_type" -> 3, "gen" -> 1|>,
  "c" | "charm", <|"canonical" -> "c", "pair" -> {"c", "cbar"}, "process" -> "e- e+ -> c cbar", "fa_type" -> 3, "gen" -> 2|>,
  "t" | "top", <|"canonical" -> "t", "pair" -> {"t", "tbar"}, "process" -> "e- e+ -> t tbar", "fa_type" -> 3, "gen" -> 3|>,
  "d" | "down", <|"canonical" -> "d", "pair" -> {"d", "dbar"}, "process" -> "e- e+ -> d dbar", "fa_type" -> 4, "gen" -> 1|>,
  "s" | "strange", <|"canonical" -> "s", "pair" -> {"s", "sbar"}, "process" -> "e- e+ -> s sbar", "fa_type" -> 4, "gen" -> 2|>,
  "b" | "bottom", <|"canonical" -> "b", "pair" -> {"b", "bbar"}, "process" -> "e- e+ -> b bbar", "fa_type" -> 4, "gen" -> 3|>,
  _, $Failed
];
If[fermionLocator === $Failed,
  discFail["Unsupported or non-fermion final state '" <> ToString[discRawFermion] <>
    "'; expected a massive Standard Model fermion species (mu, tau, c, s, b, t)."]];

Symbol["FeynArts`Discard"];
Symbol["FeynArts`NoQuarkMixing"];
Get[Environment["HEP_ABISS_PATH"]];
If[Length[DownValues[ABISS`AmpSquare]] == 0,
  discFail["Failed to load native ABISS / FeynArts runtime."]];

scratchDir = FileNameJoin[{discOutDir, "abiss_probe"}];
CreateDirectory[FileNameJoin[{scratchDir, "input"}], CreateIntermediateDirectories -> True];
SetDirectory[scratchDir];
ABISS`SetPath[scratchDir <> "/"];

faType = fermionLocator["fa_type"];
faGen = fermionLocator["gen"];

(* Initialize FeynArts SMbgfQCD_Anglerfish_Modified model via InsertFields so M$ClassesDescription is loaded cleanly *)
SetOptions[FeynArts`InsertFields,
  FeynArts`Model -> "SMbgfQCD_Anglerfish_Modified",
  FeynArts`GenericModel -> "Lorentzbgf",
  FeynArts`InsertionLevel -> {FeynArts`Particles}];
FeynArts`InsertFields[FeynArts`CreateTopologies[0, 1 -> 1], FeynArts`V[10] -> FeynArts`V[10]];

classRules = Cases[FeynArts`M$ClassesDescription,
  HoldPattern[(FeynArts`F[t_] == rhs_List)] /; t === faType :> rhs, {1}];
If[Length[classRules] != 1,
  discFail["Could not locate F[" <> ToString[faType] <> "] in FeynArts M$ClassesDescription."]];
classProps = First[classRules];

indicesList = Lookup[classProps, FeynArts`Indices, {}];
hasColour = !FreeQ[indicesList, s_Symbol /; SymbolName[s] === "Colour"];
colourDim = If[hasColour, 3, 1];

(* Introspect mass symbol for generation faGen directly from FeynArts TheMass *)
faParticleSample = If[hasColour,
  FeynArts`F[faType, {faGen, 1}],
  FeynArts`F[faType, {faGen}]];
faMassSym = FeynArts`TheMass[faParticleSample];
massSymStr = ToLowerCase[SymbolName[faMassSym]];
massSymGlobal = Symbol["Global`" <> massSymStr];

prcExpr = If[hasColour,
  {FeynArts`F[2, {1}], -FeynArts`F[2, {1}]} -> {FeynArts`F[faType, {faGen, Global`o1}], -FeynArts`F[faType, {faGen, Global`o2}]},
  {FeynArts`F[2, {1}], -FeynArts`F[2, {1}]} -> {FeynArts`F[faType, {faGen}], -FeynArts`F[faType, {faGen}]}
];
prcWL = If[hasColour,
  "{FeynArts`F[2,{1}], -FeynArts`F[2,{1}]} -> {FeynArts`F[" <> ToString[faType] <> ",{" <> ToString[faGen] <> ",Global`o1}], -FeynArts`F[" <> ToString[faType] <> ",{" <> ToString[faGen] <> ",Global`o2}]}",
  "{FeynArts`F[2,{1}], -FeynArts`F[2,{1}]} -> {FeynArts`F[" <> ToString[faType] <> ",{" <> ToString[faGen] <> "}], -FeynArts`F[" <> ToString[faType] <> ",{" <> ToString[faGen] <> "}]}"
];

ABISS`SetProcess[prcExpr];
Get[FileNameJoin[{DirectoryName[$InputFileName], "eeff_inputs.wl"}]];
Put[HepEEffKinematics[massSymGlobal], FileNameJoin[{scratchDir, "input", "kinematics.m"}]];
Export[FileNameJoin[{scratchDir, "input", "integral_families.m"}],
  "userLoopMomenta = {q1};\nuserIntegralFamiliesNames = {};\n", "Text"];
ABISS`ImportInput[];

(* Build zero-mass particle rule list: light quarks (u,d,c,s) + external me -> 0 in open/3pt/4pt subsectors,
   EXCEPT never zero the requested external massive fermion's own mass symbol.
   (Closed 2-pt boson loops in se_vv / cms_counterterms / neutral_2pt separately honor retain_closed_light_quark_masses.) *)
discSchemeOverride = If[
  StringQ[Environment["HEP_DISCOVERY_EW_SCHEME_JSON"]] && StringLength[Environment["HEP_DISCOVERY_EW_SCHEME_JSON"]] > 0,
  ImportString[Environment["HEP_DISCOVERY_EW_SCHEME_JSON"], "RawJSON"],
  <||>
];
defaultZeroCandidates = {"mu", "md", "mc", "ms", "me"};
activeZeroNames = Select[defaultZeroCandidates, (# =!= massSymStr) &];
zeroMassWL = "{" <> StringRiffle[("Global`" <> # <> "->0") & /@ activeZeroNames, ", "] <> "}";
ABISS`SetZeroMassParticles[ToExpression[zeroMassWL, InputForm]];

restrictionsWL = "{FeynArts`ExcludeFieldPoints -> {FeynArts`FieldPoint[0|1][-FeynArts`F[2,{1}],FeynArts`F[2,{1}],FeynArts`S[1|10]], FeynArts`FieldPoint[0|1][-FeynArts`F[2,{1}],FeynArts`F[2,{1}],FeynArts`S[2|20]], FeynArts`FieldPoint[0|1][-FeynArts`F[2,{1}],FeynArts`F[1,{1}],FeynArts`S[3|30]]}, FeynArts`NoQuarkMixing}";
SetOptions[FeynArts`InsertFields,
  FeynArts`Model -> "SMbgfQCD_Anglerfish_Modified",
  FeynArts`GenericModel -> "Lorentzbgf",
  FeynArts`InsertionLevel -> {FeynArts`Particles},
  FeynArts`Restrictions -> ToExpression[restrictionsWL, InputForm]];
gaugeRules = {_FeynArts`GaugeXi -> 1};

(* 1. Generate Born and introspect actual photon & Z coupling symbols from tree amplitudes *)
bornFields = FeynArts`InsertFields[FeynArts`CreateTopologies[0, 2 -> 2], prcExpr,
  FeynArts`ExcludeParticles -> {FeynArts`S[10 | 20 | 30]},
  FeynArts`LastSelections -> {FeynArts`V[10 | 20]}];
bornAmps = ABISS`ExtractAmplitude[FeynArts`CreateFeynAmp[bornFields, FeynArts`GaugeRules -> gaugeRules]];
discCheck["born_has_exact_two_s_channel_diagrams_photon_and_Z",
  Length[bornAmps] === 2 && FreeQ[bornAmps[[1]], Global`mz | Global`MZ] && !FreeQ[bornAmps[[2]], Global`mz | Global`MZ]];
If[Length[bornAmps] =!= 2,
  discFail["Expected 2 s-channel Born diagrams (gamma, Z), got " <> ToString[Length[bornAmps]]]];

(* Introspect photon coupling symbol (gAl, gAu, gAd) and Z chiral symbols (gZlL/R, gZuL/R, gZdL/R) from Born amplitudes *)
Get[FileNameJoin[{DirectoryName[$InputFileName], "..", "native_nlo_full", "common_nlo.wl"}]];
gACandidates = Cases[bornAmps[[1]], s_Symbol /; StringMatchQ[SymbolName[s], "gA" ~~ __], Infinity];
gANonElectron = Select[DeleteDuplicates[SymbolName /@ gACandidates], (# =!= "gAl") &];
vecPhotonSym = If[Length[gANonElectron] >= 1, First[gANonElectron], "gAl"];

gZCandidates = Cases[bornAmps[[2]], s_Symbol /; StringMatchQ[SymbolName[s], "gZ" ~~ __ ~~ ("L" | "R")], Infinity];
gZPrefixes = DeleteDuplicates[StringDrop[SymbolName[#], -1] & /@ gZCandidates];
gZNonElectron = Select[gZPrefixes, (# =!= "gZl") &];
axialPrefix = If[Length[gZNonElectron] >= 1, First[gZNonElectron], "gZl"];

(* Evaluate electric charge Q_f = -gA_f and weak isospin I_3 from the model's BFM coupling table *)
vAVal = Symbol["Global`" <> vecPhotonSym] /. nloBGFCouplings;
chargeExact = Simplify[-vAVal];
gZLVal = Symbol["Global`" <> axialPrefix <> "L"] /. nloBGFCouplings;
gZRVal = Symbol["Global`" <> axialPrefix <> "R"] /. nloBGFCouplings;
i3Exact = Simplify[(gZLVal - gZRVal) * Global`cw * Global`sw];

(* Determine SU(2)_L weak-doublet partner in WW charged-current box *)
partnerType = Switch[faType, 2, 1, 3, 4, 4, 3];
partnerSample = If[hasColour, FeynArts`F[partnerType, {faGen, 1}], FeynArts`F[partnerType, {faGen}]];
partnerMassSymFA = FeynArts`TheMass[partnerSample];
partnerMassStr = If[partnerMassSymFA === 0, "0", ToLowerCase[SymbolName[partnerMassSymFA]]];

(* 2. Full 1-loop 1PI topology & subsector partition discovery directly from FeynArts *)
countAmps[fields_] := Length[ABISS`ExtractAmplitude[FeynArts`CreateFeynAmp[fields, FeynArts`GaugeRules -> gaugeRules]]];

all1PITops = FeynArts`CreateTopologies[1, 2 -> 2,
  FeynArts`ExcludeTopologies -> {FeynArts`Tadpoles, FeynArts`WFCorrections}];
total1PICount = countAmps[FeynArts`InsertFields[all1PITops, prcExpr]];

seCount = countAmps[FeynArts`InsertFields[FeynArts`CreateTopologies[1, 2 -> 2, FeynArts`SelfEnergiesOnly], prcExpr]];

triTops = FeynArts`CreateTopologies[1, 2 -> 2, FeynArts`TrianglesOnly];
vtxFFGCount = countAmps[FeynArts`InsertFields[triTops[[{1}]], prcExpr, FeynArts`LastSelections -> {FeynArts`V[5]}]];
vtxFFVCount = countAmps[FeynArts`InsertFields[triTops[[{1}]], prcExpr, FeynArts`ExcludeParticles -> {FeynArts`V[5]}]];
vtxEEVCount = countAmps[FeynArts`InsertFields[triTops[[{6}]], prcExpr, FeynArts`ExcludeParticles -> {FeynArts`S[10 | 20 | 30]}]];
vtxEEVScalCount = countAmps[FeynArts`InsertFields[triTops[[{6}]], prcExpr, FeynArts`LastSelections -> {FeynArts`S[10 | 20 | 30]}]];

boxTops = FeynArts`CreateTopologies[1, 2 -> 2, FeynArts`BoxesOnly];
boxTotalCount = countAmps[FeynArts`InsertFields[boxTops, prcExpr]];

boxAAExcludeWL = "{FeynArts`V[2|3|5|10|20|30], FeynArts`S, FeynArts`U}";
boxZAExcludeWL = "{FeynArts`V[3|5|10|20|30], FeynArts`S, FeynArts`U}";
boxZZExcludeWL = "{FeynArts`V[1|3|5|10|20|30], FeynArts`S, FeynArts`U}";
boxWWExcludeWL = "{FeynArts`V[1|2|5|10|20|30], FeynArts`S, FeynArts`U}";

boxAACount = countAmps[FeynArts`InsertFields[boxTops, prcExpr,
  FeynArts`ExcludeParticles -> ToExpression[boxAAExcludeWL, InputForm],
  FeynArts`LastSelections -> {FeynArts`V[1]}]];
zaFieldsRaw = FeynArts`InsertFields[boxTops, prcExpr,
  FeynArts`ExcludeParticles -> ToExpression[boxZAExcludeWL, InputForm],
  FeynArts`LastSelections -> {FeynArts`V[1 | 2]}];
zaFields = FeynArts`DiagramSelect[zaFieldsRaw, (!FreeQ[#, FeynArts`V[1]] && !FreeQ[#, FeynArts`V[2]]) &];
boxZACount = countAmps[zaFields];
boxZZCount = countAmps[FeynArts`InsertFields[boxTops, prcExpr,
  FeynArts`ExcludeParticles -> ToExpression[boxZZExcludeWL, InputForm],
  FeynArts`LastSelections -> {FeynArts`V[2]}]];
boxWWCount = countAmps[FeynArts`InsertFields[boxTops, prcExpr,
  FeynArts`ExcludeParticles -> ToExpression[boxWWExcludeWL, InputForm],
  FeynArts`LastSelections -> {FeynArts`V[3]}]];

boxPartitionClosed = (boxAACount + boxZACount + boxZZCount + boxWWCount === boxTotalCount);
fullPartitionClosed = (seCount + vtxFFGCount + vtxFFVCount + vtxEEVCount + vtxEEVScalCount + boxTotalCount === total1PICount);
colourQCDConsistent = If[hasColour, vtxFFGCount > 0, vtxFFGCount === 0];

discCheck["box_4_sector_partition_closed", boxPartitionClosed];
discCheck["full_1pi_topology_partition_closed", fullPartitionClosed];
discCheck["colour_representation_matches_qcd_gluon_sector", colourQCDConsistent];

If[!boxPartitionClosed || !fullPartitionClosed || !colourQCDConsistent,
  discFail["FeynArts 1PI partition failed closure check: " <>
    ToString[<|"total_1pi" -> total1PICount, "se_vv" -> seCount, "vtx_ffg" -> vtxFFGCount,
               "vtx_ffv" -> vtxFFVCount, "vtx_eev" -> vtxEEVCount, "vtx_eev_scal" -> vtxEEVScalCount,
               "box_total" -> boxTotalCount, "boxes" -> {boxAACount, boxZACount, boxZZCount, boxWWCount}|>, InputForm]]];

(* 3. Synthesize process & subsector JSON cards *)
flavorLabel = Switch[fermionLocator["canonical"],
  "t", "top", "b", "bottom", "c", "charm", "s", "strange", "u", "up", "d", "down",
  "tau", "tau", "mu", "muon", _, fermionLocator["canonical"]];

fermionMeta = <|
  "flavor" -> flavorLabel,
  "canonical_fermion" -> fermionLocator["canonical"],
  "fa_type" -> faType,
  "generation" -> faGen,
  "colour_dim" -> colourDim,
  "mass_symbol" -> massSymStr,
  "charge" -> ToString[chargeExact, InputForm],
  "weak_isospin_i3" -> ToString[i3Exact, InputForm],
  "axial_symbol_prefix" -> axialPrefix,
  "vector_photon_symbol" -> vecPhotonSym,
  "weak_partner_mass_symbol" -> partnerMassStr,
  "feynarts_process_wl" -> prcWL
|>;

ewSchemeBlock = If[Length[discSchemeOverride] > 0,
  discSchemeOverride,
  <|
    "mode" -> "wg1_cms_rationals",
    "mw_GeV" -> "455053379865/5662350161 - 10973472751*I/10532049050",
    "mz_GeV" -> "411412685516/4512982949 - 12685777834*I/10172765829",
    "el_value" -> "1"
  |>
];

makePairs[n_Integer] := Flatten[Table[{i, j}, {i, n}, {j, 2}], 1];

makeSubCard[cardId_String, profId_String, secCode_String, secLabel_String, selExtra_Association, bndS_String, bndT_String, pChecks_Association] := <|
  "card_id" -> cardId,
  "profile_id" -> profId,
  "sector_code" -> secCode,
  "sector_label" -> secLabel,
  "process" -> fermionLocator["process"],
  "final_state" -> fermionLocator["pair"],
  "loop_order" -> 1,
  "model" -> "SMbgfQCD_Anglerfish_Modified",
  "generic_model" -> "Lorentzbgf",
  "heavy_quark" -> fermionMeta,
  "ew_scheme" -> ewSchemeBlock,
  "zero_mass_wl" -> zeroMassWL,
  "diagram_selection" -> Join[<|
    "restrictions_wl" -> restrictionsWL,
    "born_exclude_wl" -> "{FeynArts`S[10|20|30]}",
    "born_last_wl" -> "{FeynArts`V[10|20]}",
    "gauge_rules_wl" -> "{_FeynArts`GaugeXi -> 1}",
    "expected_born_count" -> 2
  |>, selExtra],
  "kira_options" -> <|"select_mandatory_list" -> True|>,
  "boundary_reference" -> <|
    "normalized_s" -> bndS,
    "normalized_t" -> bndT,
    "mass_squared" -> "1",
    "amflow_precision_goal" -> 25,
    "amflow_eps_order" -> 4
  |>,
  "physics_checks" -> pChecks,
  "archive_reference" -> <|"enabled" -> False|>
|>;

cardsDir = FileNameJoin[{discOutDir, "synthesized_cards"}];
subCardsDir = FileNameJoin[{cardsDir, "subsectors"}];
CreateDirectory[subCardsDir, CreateIntermediateDirectories -> True];

tag = fermionLocator["canonical"];
profBase = "native_ee_ffbar_dynamic_v1";

subDefs = {};
If[vtxFFGCount > 0,
  cardFFG = makeSubCard["vtx_qqg_" <> tag, profBase <> "::vtx_qqg", "QQg",
    "1-loop QCD QQg final-state vertex sector",
    <|"loop_topology_options_wl" -> "FeynArts`TrianglesOnly", "loop_topology_indices" -> {1},
      "loop_exclude_wl" -> "{}", "loop_last_wl" -> "{FeynArts`V[5]}",
      "expected_loop_count" -> vtxFFGCount, "contribution_pairs" -> makePairs[vtxFFGCount]|>,
    "8", "-3",
    <|"uv_finite_without_ct" -> False, "double_pole_cancels_across_sector" -> False,
      "soft_qed_interference_dipole" -> False, "ir_finite_sector" -> False,
      "ward_quantum_photon_gauge_invariance" -> False|>];
  Export[FileNameJoin[{subCardsDir, "vtx_qqg.json"}], cardFFG, "RawJSON"];
  AppendTo[subDefs, <|"key" -> "vtx_qqg", "channel" -> "QCD",
    "label" -> ("1-loop QCD final-state gluon vertex (" <> ToString[vtxFFGCount] <> " diagrams)"),
    "card_relpath" -> "synthesized_cards/subsectors/vtx_qqg.json"|>];
];

cardEEV = makeSubCard["vtx_eev_" <> tag, profBase <> "::vtx_eev", "eeV",
  "1-loop EW eeV initial-state vertex sector",
  <|"loop_topology_options_wl" -> "FeynArts`TrianglesOnly", "loop_topology_indices" -> {6},
    "loop_exclude_wl" -> "{FeynArts`S[10|20|30]}", "loop_last_wl" -> "{}",
    "expected_loop_count" -> vtxEEVCount, "contribution_pairs" -> makePairs[vtxEEVCount]|>,
  "8", "-3",
  <|"uv_finite_without_ct" -> False, "double_pole_cancels_across_sector" -> False,
    "soft_qed_interference_dipole" -> False, "ir_finite_sector" -> False,
    "ward_quantum_photon_gauge_invariance" -> False|>];
Export[FileNameJoin[{subCardsDir, "vtx_eev.json"}], cardEEV, "RawJSON"];
AppendTo[subDefs, <|"key" -> "vtx_eev", "channel" -> "EW",
  "label" -> ("1-loop EW eeV initial-state vertex (" <> ToString[vtxEEVCount] <> " diagrams)"),
  "card_relpath" -> "synthesized_cards/subsectors/vtx_eev.json"|>];

cardFFV = makeSubCard["vtx_qqv_" <> tag, profBase <> "::vtx_qqv", "QQV",
  "1-loop EW final-state vertex sector",
  <|"loop_topology_options_wl" -> "FeynArts`TrianglesOnly", "loop_topology_indices" -> {1},
    "loop_exclude_wl" -> "{FeynArts`V[5]}", "loop_last_wl" -> "{}",
    "expected_loop_count" -> vtxFFVCount, "contribution_pairs" -> makePairs[vtxFFVCount]|>,
  "8", "-3",
  <|"uv_finite_without_ct" -> False, "double_pole_cancels_across_sector" -> False,
    "soft_qed_interference_dipole" -> False, "ir_finite_sector" -> False,
    "ward_quantum_photon_gauge_invariance" -> False|>];
Export[FileNameJoin[{subCardsDir, "vtx_qqv.json"}], cardFFV, "RawJSON"];
AppendTo[subDefs, <|"key" -> "vtx_qqv", "channel" -> "EW",
  "label" -> ("1-loop EW final-state vertex (" <> ToString[vtxFFVCount] <> " diagrams)"),
  "card_relpath" -> "synthesized_cards/subsectors/vtx_qqv.json"|>];

cardAA = makeSubCard["box_aa_" <> tag, If[discSector === "AA", profBase, profBase <> "::box_aa"], "AA",
  "1-loop QED AA box sector",
  <|"loop_topology_options_wl" -> "FeynArts`BoxesOnly",
    "loop_exclude_wl" -> boxAAExcludeWL, "loop_last_wl" -> "{FeynArts`V[1]}",
    "ward_quantum_gauge_field_wl" -> "Global`Q",
    "expected_loop_count" -> boxAACount, "contribution_pairs" -> makePairs[boxAACount]|>,
  "8", "-3",
  <|"uv_finite_without_ct" -> True, "double_pole_cancels_across_sector" -> True,
    "soft_qed_interference_dipole" -> True,
    "ward_quantum_photon_gauge_invariance" -> (discSector === "AA"),
    "denner_bfm_fixed_xi1_uv_check" -> (discSector =!= "AA")|>];
Export[FileNameJoin[{subCardsDir, "box_aa.json"}], cardAA, "RawJSON"];
AppendTo[subDefs, <|"key" -> "box_aa", "channel" -> "EW",
  "label" -> ("1-loop QED AA box (" <> ToString[boxAACount] <> " diagrams)"),
  "card_relpath" -> "synthesized_cards/subsectors/box_aa.json"|>];

cardZA = makeSubCard["box_za_" <> tag, If[discSector === "ZA", profBase, profBase <> "::box_za"], "ZA",
  "1-loop EW ZA mixed box sector",
  <|"loop_topology_options_wl" -> "FeynArts`BoxesOnly",
    "loop_exclude_wl" -> boxZAExcludeWL, "loop_last_wl" -> "{FeynArts`V[1|2]}",
    "loop_require_all_wl" -> "{FeynArts`V[1], FeynArts`V[2]}",
    "expected_loop_count" -> boxZACount, "contribution_pairs" -> makePairs[boxZACount]|>,
  "300", "-149",
  <|"uv_finite_without_ct" -> True, "double_pole_cancels_across_sector" -> True,
    "soft_qed_interference_dipole" -> True, "dipole_born_channel" -> "Z",
    "ward_quantum_photon_gauge_invariance" -> False, "denner_bfm_fixed_xi1_uv_check" -> True|>];
Export[FileNameJoin[{subCardsDir, "box_za.json"}], cardZA, "RawJSON"];
AppendTo[subDefs, <|"key" -> "box_za", "channel" -> "EW",
  "label" -> ("1-loop EW ZA mixed box (" <> ToString[boxZACount] <> " diagrams)"),
  "card_relpath" -> "synthesized_cards/subsectors/box_za.json"|>];

cardZZ = makeSubCard["box_zz_" <> tag, If[discSector === "ZZ", profBase, profBase <> "::box_zz"], "ZZ",
  "1-loop EW ZZ massive box sector",
  <|"loop_topology_options_wl" -> "FeynArts`BoxesOnly",
    "loop_exclude_wl" -> boxZZExcludeWL, "loop_last_wl" -> "{FeynArts`V[2]}",
    "expected_loop_count" -> boxZZCount, "contribution_pairs" -> makePairs[boxZZCount]|>,
  "300", "-149",
  <|"uv_finite_without_ct" -> True, "double_pole_cancels_across_sector" -> False,
    "soft_qed_interference_dipole" -> False, "ir_finite_sector" -> True,
    "ward_quantum_photon_gauge_invariance" -> False, "denner_bfm_fixed_xi1_uv_check" -> True|>];
Export[FileNameJoin[{subCardsDir, "box_zz.json"}], cardZZ, "RawJSON"];
AppendTo[subDefs, <|"key" -> "box_zz", "channel" -> "EW",
  "label" -> ("1-loop EW ZZ massive box (" <> ToString[boxZZCount] <> " diagrams)"),
  "card_relpath" -> "synthesized_cards/subsectors/box_zz.json"|>];

cardWW = makeSubCard["box_ww_" <> tag, If[discSector === "WW", profBase, profBase <> "::box_ww"], "WW",
  "1-loop EW WW charged-current box sector",
  <|"loop_topology_options_wl" -> "FeynArts`BoxesOnly",
    "loop_exclude_wl" -> boxWWExcludeWL, "loop_last_wl" -> "{FeynArts`V[3]}",
    "expected_loop_count" -> boxWWCount, "contribution_pairs" -> makePairs[boxWWCount]|>,
  "300", "-149",
  <|"uv_finite_without_ct" -> True, "double_pole_cancels_across_sector" -> False,
    "soft_qed_interference_dipole" -> False, "ir_finite_sector" -> True,
    "ward_quantum_photon_gauge_invariance" -> False, "denner_bfm_fixed_xi1_uv_check" -> True|>];
Export[FileNameJoin[{subCardsDir, "box_ww.json"}], cardWW, "RawJSON"];
AppendTo[subDefs, <|"key" -> "box_ww", "channel" -> "EW",
  "label" -> ("1-loop EW WW charged-current box (" <> ToString[boxWWCount] <> " diagrams)"),
  "card_relpath" -> "synthesized_cards/subsectors/box_ww.json"|>];

parentNLOCard = <|
  "card_id" -> ("nlo_full_" <> tag <> "_dynamic"),
  "profile_id" -> profBase,
  "sector_code" -> "NLO_FULL",
  "sector_label" -> If[hasColour,
    "Complete 1-loop (NLO QCD + EW) virtual amplitude",
    "Complete 1-loop (NLO EW, colour-singlet) virtual amplitude"],
  "process" -> fermionLocator["process"],
  "final_state" -> fermionLocator["pair"],
  "loop_order" -> 1,
  "model" -> "SMbgfQCD_Anglerfish_Modified",
  "generic_model" -> "Lorentzbgf",
  "heavy_quark" -> fermionMeta,
  "ew_scheme" -> ewSchemeBlock,
  "zero_mass_wl" -> zeroMassWL,
  "diagram_selection" -> <|
    "restrictions_wl" -> restrictionsWL,
    "born_exclude_wl" -> "{FeynArts`S[10|20|30]}",
    "born_last_wl" -> "{FeynArts`V[10|20]}",
    "gauge_rules_wl" -> "{_FeynArts`GaugeXi -> 1}",
    "expected_born_count" -> 2,
    "expected_se_count" -> seCount,
    "expected_1pi_total_count" -> total1PICount
  |>,
  "subsectors" -> subDefs
|>;
Export[FileNameJoin[{cardsDir, "nlo_full.json"}], parentNLOCard, "RawJSON"];

activeCardRel = Switch[discSector,
  "NLO_FULL", "synthesized_cards/nlo_full.json",
  "AA", "synthesized_cards/subsectors/box_aa.json",
  "ZA", "synthesized_cards/subsectors/box_za.json",
  "ZZ", "synthesized_cards/subsectors/box_zz.json",
  "WW", "synthesized_cards/subsectors/box_ww.json"
];

discReport["process"] = fermionLocator["process"];
discReport["final_state"] = fermionLocator["pair"];
discReport["fermion_metadata"] = fermionMeta;
discReport["partition_summary"] = <|
  "born_diagrams" -> Length[bornAmps],
  "total_1pi_diagrams" -> total1PICount,
  "se_vv" -> seCount,
  "vtx_qqg" -> vtxFFGCount,
  "vtx_qqv" -> vtxFFVCount,
  "vtx_eev_vector_bridge" -> vtxEEVCount,
  "vtx_eev_scalar_bridge_vanishing" -> vtxEEVScalCount,
  "boxes_total" -> boxTotalCount,
  "box_aa" -> boxAACount,
  "box_za" -> boxZACount,
  "box_zz" -> boxZZCount,
  "box_ww" -> boxWWCount,
  "qcd_sector_present" -> (vtxFFGCount > 0),
  "partition_closed" -> True
|>;
discReport["active_card_relpath"] = activeCardRel;
discReport["subsector_keys"] = Lookup[subDefs, "key"];
discReport["passed"] = And @@ Lookup[discReport["checks"], "passed"];
discWrite[];
Exit[If[TrueQ[discReport["passed"]], 0, 2]];
