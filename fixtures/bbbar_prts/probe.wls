$HistoryLength=0;tpStart=AbsoluteTime[];tpRoot=Environment["HEP_AGENT_ROOT"];
tpWork=Environment["HEP_PROBE_DIR"];tpSource=Environment["HEP_SCALAR_REUSE"];
tpTHSource=Environment["HEP_TADPOLE_SOURCE"];SetDirectory[tpWork];
Symbol["FeynArts`Discard"];Get[tpRoot<>"/vendor/Abiss/Abiss.m"];
tpHead[x_,n_]:=!AtomQ[x]&&Head[Head[x]]===Symbol&&SymbolName[Head[x]]===n;
tpFA=Get[tpSource<>"/ew_feynarts.m"];tpArgs=List@@tpFA;
tpMom={FeynArts`FourMomentum[FeynArts`Incoming,1]->tpP1,
 FeynArts`FourMomentum[FeynArts`Incoming,2]->tpP2,
 FeynArts`FourMomentum[FeynArts`Outgoing,1]->tpP3,
 FeynArts`FourMomentum[FeynArts`Outgoing,2]->tpP1+tpP2-tpP3,
 FeynArts`FourMomentum[FeynArts`Internal,1]->tpK};
tpRows={};tpSelected={};
Do[Module[{raw,den,ps,zero,mass,top},raw=amp[[3]];den=Cases[raw,z_/;tpHead[z,"FeynAmpDenominator"],Infinity];
 ps=Cases[raw,z_/;tpHead[z,"PropagatorDenominator"],Infinity]/.tpMom;
 zero=Select[ps,Expand[#[[1]]]===0&];
 top=First[Select[List@@amp[[1]],SymbolName[#[[1]]]=="Topology"&]][[2]];
 If[top==6,AppendTo[tpSelected,amp]];
 If[Length[zero]>0,AppendTo[tpRows,<|"graph"->ToString[amp[[1]],InputForm],"topology"->top,
 "zero_connectors"->(ToString[#,InputForm]&/@zero),"loop_denominators"->ToString[den,InputForm],
 "closed_trace"->!FreeQ[raw,z_/;tpHead[z,"MatrixTrace"]]|>]]
],{amp,tpArgs}];
Put[tpRows,"classification.m"];Export["classification.json",tpRows,"RawJSON"];
tpSubset=Apply[Head[tpFA],tpSelected];Put[tpSubset,"actual_reducible_feynarts.m"];
Get[tpRoot<>"/vendor/FormCalc-9.10/FormCalc.m"];$KeepDir=tpWork;
Print["PRTS_SCALAR_SUBSET ",Length[tpSelected]];
tpScalar=CalcFeynAmp[tpSubset,FermionChains->Chiral,FermionOrder->None,Dimension->D,PaVeReduce->True];
Put[tpScalar,"actual_reducible_scalar.m"];Put[Join[Subexpr[],Abbr[]],"actual_reducible_abbreviations.m"];

tpChecks={};tpAdd[n_,v_]:=AppendTo[tpChecks,<|"name"->n,"passed"->TrueQ[v]|>];
tpExpr[amp_]:=Total[List@@amp];
tpExpand[v_]:=FixedPoint[Expand[#/.Join[Subexpr[],Abbr[]]]&,v,40];
tpScalarOf[amps_,name_]:=Module[{v,ex},Print["PRTS_CLASS ",name," ",Length[amps]];
 v=CalcFeynAmp[Apply[Head[tpFA],amps],FermionChains->Chiral,FermionOrder->None,Dimension->D,PaVeReduce->True];
 ex=tpExpand[tpExpr[v]];Put[v,name<>"_scalar_native.m"];Put[ex,name<>"_scalar_expanded.m"];ex];
tpZeroMass[amp_]:=Module[{z},z=Cases[amp[[3]],a_/;tpHead[a,"PropagatorDenominator"],Infinity]/.tpMom;
 First[Select[z,Expand[#[[1]]]===0&]][[2]]];
tpH=Select[tpSelected,tpZeroMass[#]===MH&];tpOther=Select[tpSelected,tpZeroMass[#]===MZ&];
tpHZZ=Select[tpH,FreeQ[#,gHXZ]&];tpHZchi=Select[tpH,!FreeQ[#,gHXZ]&];
tpAdd["actual_zero_connector_census_32_H_24_MZ",Length[tpH]==32&&Length[tpOther]==24];
tpAdd["actual_H_attachment_classes_each_16",Length[tpHZZ]==16&&Length[tpHZchi]==16];
tpTHFA=Get[tpTHSource<>"/TH_feynarts.m"];tpTH=List@@tpTHFA;
(* Only change the common CreateFeynAmp loop prefactor convention. The full EW
   source was generated with 1/(2pi)^4; the independent one-point source used
   mu^(4-d)/(2pi)^d. Tensor traces are still evaluated in D dimensions below. *)
tpTH=Table[ReplacePart[a,3->FullSimplify[a[[3]] (2Pi)^d/\[Mu]^(4-d)/(16Pi^4)]],{a,tpTH}]/.{MU->0,MC->0,MD->0,MS->0};
(* Independent closed-loop dummy indices must not collide with the tree cut. *)
tpTH=tpTH/.(idx_/;tpHead[idx,"Index"]&&Head[idx[[1]]]===Symbol&&SymbolName[idx[[1]]]=="Lorentz") :> Head[idx][idx[[1]],100+idx[[2]]];
tpClosedTraces[v_]:=v/.(tr_/;tpHead[tr,"MatrixTrace"]):>(ABISS`ComputeTrace[tpMarker tr]/tpMarker);
tpIsLoopMass[amp_,mass_]:=Length[Cases[amp[[3]],a_/;tpHead[a,"FeynAmpDenominator"]&&
 Length[a]==1&&a[[1,2]]===mass,Infinity]]==1;
tpTHMuon=First[Select[tpTH,tpIsLoopMass[#,MM]&]];
tpTHElectron=Select[tpTH,tpIsLoopMass[#,ME]&];
tpTHIncluded=Select[tpTH,!tpIsLoopMass[#,ME]&];
tpAdd["independent_H_onepoint_17_including_missing_closed_electron",Length[tpTH]==17&&Length[tpTHElectron]==1&&Length[tpTHIncluded]==16];
tpAttachments=<||>;tpLedger=<||>;tpResults={};
Do[Module[{actual,ref,att,included,full,electron,actualScalar,predScalar,fullScalar,electronScalar,res,completeRes,ctFormal},
 actual=If[name=="H_ZZ",tpHZZ,tpHZchi];ref=First[Select[actual,tpIsLoopMass[#,MM]&]];
 att=Together[tpClosedTraces[ref[[3]]]/tpClosedTraces[tpTHMuon[[3]]]];tpAttachments[name]=att;
 Put[att,name<>"_cut_attachment.m"];
 tpAdd[name<>" actual cut attachment independent of loop momentum and closed trace",
 FreeQ[att,FeynArts`FourMomentum[FeynArts`Internal,1]]&&FreeQ[att,z_/;tpHead[z,"MatrixTrace"]||tpHead[z,"FeynAmpDenominator"]]];
 If[!TrueQ[Last[tpChecks]["passed"]],Export["prts_report.json",<|"passed"->False,"checks"->tpChecks,"error"->"Actual onepoint cut failed to remove closed loop"|>,"RawJSON"];Exit[2]];
 included=ReplacePart[#,3->att #[[3]]]&/@tpTHIncluded;
 full=ReplacePart[#,3->att #[[3]]]&/@tpTH;
 electron=ReplacePart[#,3->att #[[3]]]&/@tpTHElectron;
 actualScalar=tpScalarOf[actual,name<>"_actual"];
 predScalar=tpScalarOf[included,name<>"_independent16"];
 fullScalar=tpScalarOf[full,name<>"_independent17"];
 electronScalar=tpScalarOf[electron,name<>"_missing_electron"];
 res=Together[actualScalar-predScalar];
 completeRes=Together[actualScalar+electronScalar-fullScalar];
 tpAdd[name<>" actual16 matches independent onepoint attachment",res===0];
 tpAdd[name<>" completed17 plus explicit PRTS counterterm exactly cancels",completeRes===0];
 tpLedger[name]=<|"actual_source_scalar"->actualScalar,"missing_electron_bare_completion"->electronScalar,
 "complete_bare_scalar"->fullScalar,"explicit_PRTS_counterterm_scalar"->-fullScalar,
 "formal_local_counterterm_before_integration"->att I tpDeltaTH,
 "factorization_residual"->res,"completed_PRTS_residual"->completeRes|>;
 AppendTo[tpResults,<|"attachment"->name,"source_graphs"->Length[actual],"completed_graphs"->Length[full],
 "factorization_exact_zero"->TrueQ[res===0],"PRTS_exact_zero"->TrueQ[completeRes===0],
 "nonzero_source_scalar"->TrueQ[actualScalar=!=0],"electron_completion_nonzero"->TrueQ[electronScalar=!=0]|>]
],{name,{"H_ZZ","H_Zchi"}}];
tpOtherScalar=tpScalarOf[tpOther,"actual_Z_chi_onepoints"];
tpAdd["all_actual_nonH_onepoint_insertions_zero",Together[tpOtherScalar]===0];
tpAdd["omitting_PRTS_CT_leaves_nonzero_H_ZZ",tpLedger["H_ZZ"]["complete_bare_scalar"]=!=0];
tpAdd["wrong_PRTS_CT_sign_leaves_nonzero_H_ZZ",Together[2tpLedger["H_ZZ"]["complete_bare_scalar"]]=!=0];
tpAdd["electron_loop_completion_is_not_silently_zero",tpLedger["H_ZZ"]["missing_electron_bare_completion"]=!=0];
Put[tpAttachments,"cut_tree_attachments.m"];Put[tpLedger,"PRTS_counterterm_ledger.m"];
Put[tpTH,"independent_complete_H_onepoint.m"];
Put[<|"definition"->HoldForm[I tpDeltaTH==-tpGammaH],"deltaTH"->I tpGammaH,
 "CMS"->"Holomorphic complex one-point function; no ReTilde or Re operation",
 "source_onepoint_amplitudes"->tpTH|>,"local_onepoint_counterterm_definition.m"];
tpReport=<|"passed"->And@@Lookup[tpChecks,"passed"],"checks"->tpChecks,
 "scope"->"Actual full EW zero-momentum onepoint insertions, independent H factorization, explicit missing-electron completion and local PRTS cancellation",
 "total_source_diagrams"->Length[tpArgs],"source_reducible_count"->Length[tpSelected],
 "H_source_count"->Length[tpH],"other_zero_MZ_connector_count"->Length[tpOther],"attachments"->tpResults,
 "cancelled_source_graphs"->(ToString[#[[1]],InputForm]&/@tpSelected),
 "local_counterterm"->"Gamma_H(loop)+i deltaT_H=0, deltaT_H=i Gamma_H; actual tree cut attaches the same local coefficient",
 "bare_completion"->"The source globally excluded electron-H Yukawa vertices. Add the missing independent closed-electron H loop to both attachment classes before applying the complete17-graph counterterm.",
 "CMS"->"Analytic complex masses and couplings are kept; no real-part projection and no conjugation of the one-point function",
 "limitations"->{"The model does not contain a one-point C[S[10]] CT vertex; this is an explicit documented local-counterterm ledger, not a claim that the vendor generated it.",
 "This counterterm ledger is separate from the archived nine-key OS constant library and must not be counted twice.",
 "Other scalar or mass parameter CT conventions are checked by the full amplitude validation, not inferred from this tadpole identity."},
 "elapsed_seconds"->N[AbsoluteTime[]-tpStart]|>;
Export["prts_report.json",tpReport,"RawJSON"];Exit[If[TrueQ[tpReport["passed"]],0,2]];
