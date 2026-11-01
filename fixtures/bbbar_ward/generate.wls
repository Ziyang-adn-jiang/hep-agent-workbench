(* Full one-loop 1PI background-photon -> b bbar Ward objects.
   Generation is NOT Ward acceptance. Preserve all raw diagrams for projection. *)
$HistoryLength=0;
bwStart=AbsoluteTime[];
bwWork=Environment["HEP_PROBE_DIR"];
SetDirectory[bwWork];
bwProgress[x_]:=(Print["BB_WARD_STAGE ",x," ",N[AbsoluteTime[]-bwStart]];
 Export["progress.json",<|"stage"->x,"elapsed_seconds"->N[AbsoluteTime[]-bwStart]|>,"RawJSON"]);
bwHead[x_,name_]:=!AtomQ[x]&&Head[Head[x]]===Symbol&&SymbolName[Head[x]]===name;
Symbol["FeynArts`Discard"];
bwProgress["load_abiss"];
Get[Environment["HEP_ABISS_PATH"]];
ABISS`SetPath[bwWork<>"/"];
SetOptions[FeynArts`InsertFields,FeynArts`Model->"SMbgfQCD_Anglerfish_Modified",
 FeynArts`GenericModel->"Lorentzbgf",FeynArts`InsertionLevel->{FeynArts`Particles},
 FeynArts`Restrictions->{FeynArts`NoQuarkMixing}];
(* Explicitly inspect connectivity rather than relying on the confusing
   Reducible/Irreducible option names: an Internal bridge makes a one-loop
   1->2 topology one-particle reducible. No loop-line removal is performed. *)
bwOnePI[top_]:=Select[top,FreeQ[#,FeynArts`Propagator[FeynArts`Internal][___]]&];
bwVertexProcess={FeynArts`V[10]}->{FeynArts`F[4,{3,1}],-FeynArts`F[4,{3,1}]};
bwSEProcess={FeynArts`F[4,{3,1}]}->{FeynArts`F[4,{3,1}]};
bwObjects={
 <|"name"->"vertex_bare","topologies"->FeynArts`CreateTopologies[1,1->2],"process"->bwVertexProcess|>,
 <|"name"->"vertex_ct","topologies"->FeynArts`CreateCTTopologies[1,1->2],"process"->bwVertexProcess|>,
 <|"name"->"fermion_selfenergy_bare","topologies"->FeynArts`CreateTopologies[1,1->1],"process"->bwSEProcess|>,
 <|"name"->"fermion_selfenergy_ct","topologies"->FeynArts`CreateCTTopologies[1,1->1],"process"->bwSEProcess|>,
 <|"name"->"vertex_tree","topologies"->FeynArts`CreateTopologies[0,1->2],"process"->bwVertexProcess|>};
bwRecords={};
Do[Module[{name,all,selected,fields,fa,amplitudes,metadata},
 name=obj["name"];bwProgress[name];all=obj["topologies"];selected=bwOnePI[all];
 fields=FeynArts`InsertFields[selected,obj["process"]];
 fa=FeynArts`CreateFeynAmp[fields,FeynArts`GaugeRules->{_FeynArts`GaugeXi->1}];
 amplitudes=ABISS`ExtractAmplitude[fa];
 Put[<|"all"->all,"one_particle_irreducible"->selected|>,name<>"_topologies.m"];
 Put[fields,name<>"_fields.m"];Put[fa,name<>"_feynarts.m"];Put[amplitudes,name<>"_amplitudes.m"];
 metadata=Table[<|"index"->i,"leaf_count"->LeafCount[amplitudes[[i]]],
   "is_zero"->TrueQ[amplitudes[[i]]===0],
   "fermion_chain_count"->Length[Cases[amplitudes[[i]],x_/;bwHead[x,"FermionChain"],Infinity]],
   "denominators"->(ToString[#,InputForm]&/@DeleteDuplicates[Cases[amplitudes[[i]],x_/;bwHead[x,"PropagatorDenominator"],Infinity]])|>,
   {i,Length[amplitudes]}];
 AppendTo[bwRecords,<|"name"->name,"all_topology_count"->Length[all],
   "selected_1pi_topology_count"->Length[selected],"amplitude_count"->Length[amplitudes],
   "nonzero_amplitude_count"->Count[amplitudes,x_/;x=!=0],"amplitudes"->metadata|>]
 ],{obj,bwObjects}];
bwReport=<|"passed"->And@@(#>0&/@Lookup[bwRecords,"amplitude_count"]),
 "scope"->"Fresh complete model-generated one-loop 1PI background-photon bbbar vertex, matching bottom self energy and local CT objects; generation only",
 "model"->"SMbgfQCD_Anglerfish_Modified","generic_model"->"Lorentzbgf","quantum_gauge_xi"->1,
 "background_photon"->"V[10]","external_bottom"->"F[4,{3,1}]",
 "couplings_evaluated"->False,"internal_masses_zeroed"->False,
 "one_particle_reducible_graphs_excluded"->True,"ward_verified"->False,
 "objects"->bwRecords,"elapsed_seconds"->N[AbsoluteTime[]-bwStart]|>;
Export["generate_report.json",bwReport,"RawJSON"];
Exit[If[TrueQ[bwReport["passed"]],0,2]];
