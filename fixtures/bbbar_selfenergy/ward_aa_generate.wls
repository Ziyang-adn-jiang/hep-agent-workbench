(* Fresh, amputated, off-shell background-photon two-point function.
   No external polarization sum and no p^2=0 condition are used. *)
$HistoryLength = 0;
aaWork = Environment["HEP_PROBE_DIR"]; SetDirectory[aaWork];
Symbol["FeynArts`Discard"];
Get[Environment["HEP_ABISS_PATH"]];
ABISS`SetPath[aaWork <> "/"];
SetOptions[FeynArts`InsertFields,
  FeynArts`Model -> "SMbgfQCD_Anglerfish_Modified",
  FeynArts`GenericModel -> "Lorentzbgf",
  FeynArts`InsertionLevel -> {FeynArts`Particles},
  FeynArts`Restrictions -> {FeynArts`NoQuarkMixing}];
aaProcess = {FeynArts`V[10]} -> {FeynArts`V[10]};
aaTopologies = FeynArts`CreateTopologies[1, 1 -> 1];
aaFields = FeynArts`InsertFields[aaTopologies, aaProcess];
aaFA = FeynArts`CreateFeynAmp[aaFields,
  FeynArts`Truncated -> True,
  FeynArts`GaugeRules -> {_FeynArts`GaugeXi -> 1}];
aaAmps = ABISS`ExtractAmplitude[aaFA];
aaHead[x_, name_] := !AtomQ[x] && Head[Head[x]] === Symbol && SymbolName[Head[x]] == name;
aaLorentzIndex[x_] := aaHead[x, "Index"] && Length[x] == 2 &&
  Head[x[[1]]] === Symbol && SymbolName[x[[1]]] == "Lorentz";
aaRows = Table[<|"index" -> i,
  "zero" -> TrueQ[aaAmps[[i]] === 0],
  "fermion_trace" -> !FreeQ[aaAmps[[i]], FeynArts`MatrixTrace],
  "propagator_count" -> Length[Cases[aaAmps[[i]], _FeynArts`PropagatorDenominator, Infinity]],
  "open_indices" -> (ToString[#, InputForm] & /@ DeleteDuplicates[Cases[aaAmps[[i]], x_ /; aaLorentzIndex[x], Infinity]]),
  "leaf_count" -> LeafCount[aaAmps[[i]]]|>, {i, Length[aaAmps]}];
aaChecks = {
  <|"name" -> "fresh_photon_two_point_graphs", "passed" -> TrueQ[Length[aaAmps] > 0]|>,
  <|"name" -> "fermion_and_bosonic_graphs_present", "passed" -> TrueQ[MemberQ[Lookup[aaRows, "fermion_trace"], True] && MemberQ[Lookup[aaRows, "fermion_trace"], False]]|>,
  <|"name" -> "one_denominator_seagulls_retained", "passed" -> TrueQ[MemberQ[Lookup[aaRows, "propagator_count"], 1]]|>,
  <|"name" -> "external_polarizations_amputated", "passed" -> FreeQ[aaAmps, z_ /; aaHead[z, "PolarizationVector"]]|>,
  <|"name" -> "two_external_lorentz_indices_retained", "passed" -> And @@ (TrueQ[# === 0] ||
      (MemberQ[Cases[#, x_ /; aaLorentzIndex[x] :> x[[2]], Infinity], 1] &&
       MemberQ[Cases[#, x_ /; aaLorentzIndex[x] :> x[[2]], Infinity], 2]) & /@ aaAmps)|>
};
Put[aaFields, "ward_aa_fields.m"]; Put[aaFA, "ward_aa_feynarts.m"];
Put[aaAmps, "ward_aa_amplitudes.m"];
aaReport = <|"passed" -> And @@ Lookup[aaChecks, "passed"], "checks" -> aaChecks,
  "scope" -> "Fresh complete model-generated one-loop amputated Ahat Ahat two-point graph set; generation only",
  "graphs" -> aaRows, "graph_count" -> Length[aaAmps],
  "external_momentum_on_shell_condition_used" -> False,
  "polarization_sum_used" -> False, "quantum_gauge_xi" -> 1,
  "source_truncation_rule" -> "Lorentzbgf.gen M$TruncationRules removes polarization vectors, preserving open vertex Lorentz indices",
  "limitations" -> {"This stage does not assert the integrated Ward identity.", "Counterterms are not required for this bare background-photon transversality test."}|>;
Export["generate_report.json", aaReport, "RawJSON"];
Exit[If[TrueQ[aaReport["passed"]], 0, 2]];
