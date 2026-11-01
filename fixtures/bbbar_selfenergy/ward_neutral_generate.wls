(* Independent neutral BFM two-point identities, hep-ph/9410338 Eq24--30. *)
$HistoryLength=0;nwStart=AbsoluteTime[];
nwWork=Environment["HEP_PROBE_DIR"];SetDirectory[nwWork];
Symbol["FeynArts`Discard"];Get[Environment["HEP_ABISS_PATH"]];
ABISS`SetPath[nwWork<>"/"];
SetOptions[FeynArts`InsertFields,FeynArts`Model->"SMbgfQCD_Anglerfish_Modified",
 FeynArts`GenericModel->"Lorentzbgf",FeynArts`InsertionLevel->{FeynArts`Particles},
 FeynArts`Restrictions->{FeynArts`NoQuarkMixing}];
nwProcesses=<|"AZ"->({FeynArts`V[10]}->{FeynArts`V[20]}),
 "Achi"->({FeynArts`V[10]}->{FeynArts`S[20]}),
 "AH"->({FeynArts`V[10]}->{FeynArts`S[10]}),
 "ZZ"->({FeynArts`V[20]}->{FeynArts`V[20]}),
 "Zchi"->({FeynArts`V[20]}->{FeynArts`S[20]}),
 "chichi"->({FeynArts`S[20]}->{FeynArts`S[20]}),
 "TH"->({FeynArts`S[10]}->{})|>;
nwTop2=FeynArts`CreateTopologies[1,1->1,FeynArts`ExcludeTopologies->{FeynArts`Tadpoles}];
nwTop1=FeynArts`CreateTopologies[1,1->0];
nwHead[x_,name_]:=!AtomQ[x]&&Head[Head[x]]===Symbol&&SymbolName[Head[x]]==name;
nwIndex[x_]:=nwHead[x,"Index"]&&Length[x]==2&&Head[x[[1]]]===Symbol&&SymbolName[x[[1]]]=="Lorentz";
nwRows={};nwChecks={};nwAll=<||>;
Do[Module[{fields,fa,amps,expected,indices},
 Print["NEUTRAL_GENERATE ",name];
 fields=FeynArts`InsertFields[If[name=="TH",nwTop1,nwTop2],nwProcesses[name]];
 fa=FeynArts`CreateFeynAmp[fields,FeynArts`Truncated->True,FeynArts`GaugeRules->{_FeynArts`GaugeXi->1}];
 amps=ABISS`ExtractAmplitude[fa];nwAll[name]=amps;
 Put[fields,name<>"_fields.m"];Put[fa,name<>"_feynarts.m"];Put[amps,name<>"_amplitudes.m"];
 expected=Switch[name,"AZ"|"ZZ",{1,2},"Achi"|"AH"|"Zchi",{1},_,{}];
 indices=(DeleteDuplicates@Cases[#,x_/;nwIndex[x]:>x[[2]],Infinity]&)/@amps;
 AppendTo[nwChecks,<|"name"->name<>"_actual_graphs_and_open_indices",
  "passed"->Length[amps]>0&&And@@MapThread[TrueQ[#1===0]||SubsetQ[#2,expected]&,{amps,indices}]|>];
 AppendTo[nwRows,<|"object"->name,"count"->Length[amps],"process"->ToString[nwProcesses[name],InputForm],
  "fermion_count"->Count[amps,x_/;!FreeQ[x,FeynArts`MatrixTrace]],
  "one_denominator_count"->Count[amps,x_/;Length[Cases[x,z_/;nwHead[z,"PropagatorDenominator"],Infinity]]==1],
  "leaf_counts"->(LeafCount/@amps)|>]
],{name,Keys[nwProcesses]}];
AppendTo[nwChecks,<|"name"->"all_external_wavefunctions_amputated",
 "passed"->FreeQ[nwAll,x_/;nwHead[x,"PolarizationVector"]]|>];
nwReport=<|"passed"->And@@Lookup[nwChecks,"passed"],"checks"->nwChecks,"objects"->nwRows,
 "scope"->"Fresh one-loop background neutral two-point functions and separate Higgs tadpole; generation only",
 "source"->"hep-ph/9410338 Eq24--30", "quantum_xi"->1,
 "two_point_reducible_tadpole_insertions"->False,"two_point_seagulls_retained"->True,
 "explicit_H_tadpole_retained"->True,"external_on_shell_conditions"->False,
 "elapsed_seconds"->N[AbsoluteTime[]-nwStart]|>;
Export["generate_report.json",nwReport,"RawJSON"];Exit[If[nwReport["passed"],0,2]];
