(* Complete 1PI background Z/chi -> b bbar objects. Generation is not acceptance. *)
$HistoryLength=0;zwStart=AbsoluteTime[];zwWork=Environment["HEP_PROBE_DIR"];SetDirectory[zwWork];
Symbol["FeynArts`Discard"];Get[Environment["HEP_ABISS_PATH"]];ABISS`SetPath[zwWork<>"/"];
SetOptions[FeynArts`InsertFields,FeynArts`Model->"SMbgfQCD_Anglerfish_Modified",
 FeynArts`GenericModel->"Lorentzbgf",FeynArts`InsertionLevel->{FeynArts`Particles},
 FeynArts`Restrictions->{FeynArts`NoQuarkMixing}];
zwOnePI[top_]:=Select[top,FreeQ[#,FeynArts`Propagator[FeynArts`Internal][___]]&];
zwProcesses=<|"Z"->({FeynArts`V[20]}->{FeynArts`F[4,{3,1}],-FeynArts`F[4,{3,1}]}),
 "chi"->({FeynArts`S[20]}->{FeynArts`F[4,{3,1}],-FeynArts`F[4,{3,1}]})|>;
zwTopologies=<|"bare"->FeynArts`CreateTopologies[1,1->2],
 "tree"->FeynArts`CreateTopologies[0,1->2],"ct"->FeynArts`CreateCTTopologies[1,1->2]|>;
zwRows={};
Do[Module[{name,fields,fa,amps},name=particle<>"_"<>kind;Print["ZWARD_GENERATE ",name];
 fields=FeynArts`InsertFields[zwOnePI[zwTopologies[kind]],zwProcesses[particle]];
 fa=FeynArts`CreateFeynAmp[fields,FeynArts`GaugeRules->{_FeynArts`GaugeXi->1}];
 amps=ABISS`ExtractAmplitude[fa];Put[fields,name<>"_fields.m"];
 Put[fa,name<>"_feynarts.m"];Put[amps,name<>"_amplitudes.m"];
 AppendTo[zwRows,<|"name"->name,"count"->Length[amps],"leaf_counts"->(LeafCount/@amps)|>]
],{particle,{"Z","chi"}},{kind,{"bare","tree","ct"}}];
zwReport=<|"passed"->And@@(#>0&/@Lookup[zwRows,"count"]),"objects"->zwRows,
 "scope"->"Complete fresh 1PI one-loop Zhat and chihat bbbar vertices plus tree/local CT objects; generation only",
 "quantum_xi"->1,"one_particle_reducible_insertions_excluded"->True,
 "elapsed_seconds"->N[AbsoluteTime[]-zwStart]|>;
Export["generate_report.json",zwReport,"RawJSON"];Exit[If[zwReport["passed"],0,2]];
