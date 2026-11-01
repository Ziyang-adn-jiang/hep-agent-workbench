$HistoryLength=0;ssStart=AbsoluteTime[];ssRoot=Environment["HEP_AGENT_ROOT"];
ssWork=Environment["HEP_PROBE_DIR"];SetDirectory[ssWork];
ssInput[name_,fallback_]:=With[{v=Environment[name]},If[StringQ[v]&&StringLength[v]>0,v,fallback]];
Symbol["FeynArts`Discard"];Get[ssRoot<>"/vendor/FeynArts-3.12/FeynArts.m"];
ssFA=Get[ssInput["HEP_EW_SOURCE",ssRoot<>"/experiments/bbbar_v1_20261031/ew_scalar_b/work"]<>"/ew_feynarts.m"];
ssTopo[amp_]:=First@Cases[amp[[1]],Equal[Topology,x_]:>x,Infinity];
ssGroups=<|"bottom_vertex"->{1},"electron_vertex"->{2},"boxes"->{3,4},"neutral_selfenergy"->{5,7}|>;
Get[ssRoot<>"/vendor/FormCalc-9.10/FormCalc.m"];$KeepDir=ssWork;
ssRows={};ssCounts={};
Do[
 ssSubset=Select[ssFA,MemberQ[ssGroups[part],ssTopo[#]]&];
 ssDir=ssWork<>"/"<>part;CreateDirectory[ssDir];
 Print["EW_SECTOR ",part," ",Length[ssSubset]," ",N[AbsoluteTime[]-ssStart]];
 ssAmp=CalcFeynAmp[ssSubset,FermionChains->Chiral,FermionOrder->None,Dimension->D,PaVeReduce->True];
 Put[ssSubset,ssDir<>"/ew_feynarts.m"];Put[ssAmp,ssDir<>"/ew_scalar_formfactors.m"];
 Put[Join[Subexpr[],Abbr[]],ssDir<>"/all_abbreviations.m"];
 AppendTo[ssCounts,Length[ssSubset]];
 AppendTo[ssRows,<|"sector"->part,"graph_count"->Length[ssSubset],"topologies"->ssGroups[part],
 "graph_ids"->(ToString[#[[1]],InputForm]&/@List@@ssSubset),"source_work"->ssDir|>],
{part,Keys[ssGroups]}];
ssChecks={<|"name"->"source retains all 219 original graphs","passed"->Length[ssFA]==219|>,
 <|"name"->"disjoint original topology groups cover all 163 non-tadpole graphs","passed"->ssCounts=={22,9,9,123}|>};
Export["numeric_report.json",<|"passed"->And@@Lookup[ssChecks,"passed"],"checks"->ssChecks,"sectors"->ssRows,
 "scope"->"Native per-sector full EW form factors, excluding only PRTS-ledger zero-momentum insertions",
 "PRTS_ledger"->ssInput["HEP_EW_PRTS",ssRoot<>"/experiments/goal_5h_20261031/prts-a4"]<>"/report.json",
 "elapsed_seconds"->N[AbsoluteTime[]-ssStart]|>,"RawJSON"];
Exit[If[And@@Lookup[ssChecks,"passed"],0,2]];
