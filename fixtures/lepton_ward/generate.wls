(* Fresh complete open-electron-chain neutral Ward objects. Closed vacuum
   polarization is not part of this generator and its lepton masses are untouched. *)
$HistoryLength=0;lwStart=AbsoluteTime[];lwWork=Environment["HEP_PROBE_DIR"];SetDirectory[lwWork];
Symbol["FeynArts`Discard"];Get[Environment["HEP_ABISS_PATH"]];ABISS`SetPath[lwWork<>"/"];
SetOptions[FeynArts`InsertFields,FeynArts`Model->"SMbgfQCD_Anglerfish_Modified",
 FeynArts`GenericModel->"Lorentzbgf",FeynArts`InsertionLevel->{FeynArts`Particles},
 FeynArts`Restrictions->{FeynArts`NoQuarkMixing}];
lwOnePI[top_]:=Select[top,FreeQ[#,FeynArts`Propagator[FeynArts`Internal][___]]&];
lwProcesses=<|"A"->({FeynArts`V[10]}->{FeynArts`F[2,{1}],-FeynArts`F[2,{1}]}),
 "Z"->({FeynArts`V[20]}->{FeynArts`F[2,{1}],-FeynArts`F[2,{1}]}),
 "chi"->({FeynArts`S[20]}->{FeynArts`F[2,{1}],-FeynArts`F[2,{1}]}),
 "SE"->({FeynArts`F[2,{1}]}->{FeynArts`F[2,{1}]})|>;
lwRows={};
Do[Module[{name,top,fields,fa,amps,massless,nout},name=particle<>"_"<>kind;Print["LEPTON_GENERATE ",name];
 nout=If[particle=="SE",1,2];top=If[kind=="bare",FeynArts`CreateTopologies[1,1->nout],FeynArts`CreateCTTopologies[1,1->nout]];
 fields=FeynArts`InsertFields[lwOnePI[top],lwProcesses[particle]];
 fa=FeynArts`CreateFeynAmp[fields,FeynArts`GaugeRules->{_FeynArts`GaugeXi->1}];
 amps=ABISS`ExtractAmplitude[fa];massless=amps/.{ME->0,ME2->0};
 Put[fields,name<>"_fields.m"];Put[fa,name<>"_feynarts.m"];
 Put[amps,name<>"_original_amplitudes.m"];Put[massless,name<>"_amplitudes.m"];
 AppendTo[lwRows,<|"name"->name,"count"->Length[amps],"nonzero_massless_count"->Count[massless,x_/;x=!=0],
 "all_open_electron_mass_symbols_removed"->FreeQ[massless,ME|ME2],"leaf_counts"->(LeafCount/@massless)|>]
],{particle,{"A","Z","chi","SE"}},{kind,{"bare","ct"}}];
lwReport=<|"passed"->And@@(TrueQ[#]&/@Lookup[lwRows,"all_open_electron_mass_symbols_removed"]),
 "objects"->lwRows,"scope"->"Complete freshly generated neutral open-electron-chain Ward objects with one consistent me=0 limit; generation only",
 "massless_limit"->"ME=ME2=0 in all external spinors, open-line propagators and Yukawa factors of these generated amplitudes",
 "closed_vacuum_polarization_included"->False,"quantum_xi"->1,"elapsed_seconds"->N[AbsoluteTime[]-lwStart]|>;
Export["generate_report.json",lwReport,"RawJSON"];Exit[If[lwReport["passed"],0,2]];
