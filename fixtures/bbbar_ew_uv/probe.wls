(* Independent UV-only check of actual BFM EW vertex diagrams and field CTs.
   No numerical total-pole CT library, Born contraction, IR subtraction or fit. *)
$HistoryLength=0;uvStart=AbsoluteTime[];
uvRoot=Environment["HEP_AGENT_ROOT"];uvWork=Environment["HEP_PROBE_DIR"];SetDirectory[uvWork];
uvProgress[x_]:=(Print["EW_UV ",x," ",N[AbsoluteTime[]-uvStart]];
 Export["progress.json",<|"stage"->x,"elapsed_seconds"->N[AbsoluteTime[]-uvStart]|>,"RawJSON"]);
uvProgress["load_feynarts"];Symbol["FeynArts`Discard"];
Get[uvRoot<>"/vendor/FeynArts-3.12/FeynArts.m"];
uvNoElectronScalar=ExcludeFieldPoints->{FieldPoint[0|1][-F[2,{1}],F[2,{1}],S[1|10]],
 FieldPoint[0|1][-F[2,{1}],F[2,{1}],S[2|20]],
 FieldPoint[0|1][-F[2,{1}],F[1,{1}],S[3|30]]};
SetOptions[InsertFields,Model->"SMbgfQCD_Anglerfish_Modified",GenericModel->"Lorentzbgf",
 InsertionLevel->{Particles},Restrictions->{NoQuarkMixing,uvNoElectronScalar}];
uvProcess={F[2,{1}],-F[2,{1}]}->{F[4,{3,o1}],-F[4,{3,o2}]};
uvLoopFields=InsertFields[CreateTopologies[1,2->2,TrianglesOnly],uvProcess,
 LastSelections->{V[10|20]},ExcludeParticles->{V[5],U[5]}];
uvCTFields=InsertFields[CreateCTTopologies[1,2->2,
 ExcludeTopologies->{WFCorrectionCTs,SelfEnergyCTs,TadpoleCTs}],uvProcess,
 LastSelections->{V[10|20]},ExcludeParticles->{V[5],U[5]}];
(* These triangle and CT objects have no vacuum-polarization loop. The massless
   electron limit is applied within this subset; no internal-vacuum mass is changed. *)
uvLoopFA=CreateFeynAmp[uvLoopFields,GaugeRules->{_GaugeXi->1}]/.ME->0;
uvCTFA=CreateFeynAmp[uvCTFields,GaugeRules->{_GaugeXi->1}]/.ME->0;
uvLoopParts=<|"bottom"->Select[uvLoopFA,!FreeQ[#,PropagatorDenominator[_,MB|MT]]&],
 "electron"->Select[uvLoopFA,FreeQ[#,PropagatorDenominator[_,MB|MT]]&]|>;
uvCTParts=<|"bottom"->Select[uvCTFA,!FreeQ[#,_dZfL1?(Function[x,First[x]==4])|_dZfR1?(Function[x,First[x]==4])]&],
 "electron"->Select[uvCTFA,!FreeQ[#,_dZfL1?(Function[x,First[x]==2])|_dZfR1?(Function[x,First[x]==2])]&]|>;
Put[uvLoopFields,"ew_vertex_fields.m"];Put[uvCTFields,"ew_vertex_ct_fields.m"];
Put[uvLoopFA,"ew_vertex_feynarts.m"];Put[uvCTFA,"ew_vertex_ct_feynarts.m"];
uvProgress["load_formcalc"];Get[uvRoot<>"/vendor/FormCalc-9.10/FormCalc.m"];$KeepDir=uvWork;
uvProgress["calculate_ew_vertex"];
uvLoop=CalcFeynAmp[uvLoopFA,FermionChains->Chiral,FermionOrder->None,Dimension->D,PaVeReduce->False];
uvProgress["calculate_vertex_ct"];
uvCT=CalcFeynAmp[uvCTFA,FermionChains->Chiral,FermionOrder->None,Dimension->D,PaVeReduce->False];
uvRules=Join[Subexpr[],Abbr[]];
uvLoopPole=(Plus@@UVDivergentPart[uvLoop]/.Mat->Identity)//.uvRules;
uvCTExpr=(Plus@@uvCT/.Mat->Identity)//.uvRules;
Put[uvLoop,"ew_vertex_formfactors.m"];Put[uvLoopPole,"ew_vertex_uv_expanded.m"];
Put[uvCTExpr,"ew_vertex_ct_expanded.m"];Put[uvRules,"vertex_abbreviations.m"];
uvPartPoles=<||>;uvPartCT=<||>;
Do[
 uvPartAmp=CalcFeynAmp[uvLoopParts[part],FermionChains->Chiral,FermionOrder->None,Dimension->D,PaVeReduce->False];
 uvPartPoles[part]=(Plus@@UVDivergentPart[uvPartAmp]/.Mat->Identity)//.Join[Subexpr[],Abbr[]];
 uvPartAmp=CalcFeynAmp[uvCTParts[part],FermionChains->Chiral,FermionOrder->None,Dimension->D,PaVeReduce->False];
 uvPartCT[part]=(Plus@@uvPartAmp/.Mat->Identity)//.Join[Subexpr[],Abbr[]],
{part,{"bottom","electron"}}];
Put[uvPartPoles,"individual_vertex_uv.m"];Put[uvPartCT,"individual_vertex_ct.m"];
uvProgress["bottom_field_uv"];
ClearProcess[];
uvBottomField=FieldRC[F[4,{3,o1}],ExcludeParticles->{V[5],U[5]},GaugeRules->{_GaugeXi->1}];
uvBottomFieldUV=UVDivergentPart[uvBottomField]//.Join[Subexpr[],Abbr[]];
Put[uvBottomFieldUV,"bottom_field_uv.m"];
uvProgress["electron_field_uv"];
ClearProcess[];
uvElectronField=FieldRC[F[2,{1}],ExcludeParticles->{V[5],U[5]},GaugeRules->{_GaugeXi->1}];
uvElectronFieldUV=(UVDivergentPart[uvElectronField]//.Join[Subexpr[],Abbr[]])/.ME->0;
Put[uvElectronFieldUV,"electron_field_uv.m"];
uvFieldRules={dZfL1[4,3,3]->uvBottomFieldUV[[1]],dZfR1[4,3,3]->uvBottomFieldUV[[2]],
 dZfL1[2,1,1]->uvElectronFieldUV[[1]],dZfR1[2,1,1]->uvElectronFieldUV[[2]]};
uvCouplings=Get["/home/ziyanghuang/ABISS/Abiss-main/src/models/couplings_BGF.m"];
uvPhysical[x_]:=x/.uvCouplings/.{cw->CW,sw->SW,mw->MW,mz->MZ,cwC->CW,swC->SW,mwC->MW,mzC->MZ,
 CKM[3,3]->1,CKMC[3,3]->1,ME->0}/.{MW->CW MZ};
uvColour[x_]:=x//.{(h_Symbol[a_,b_] /;
 MemberQ[{"IndexDelta","SUNT"},SymbolName[Unevaluated[h]]]):>1};
uvProgress["compare_uv_structures"];
uvCombined=uvColour[uvPhysical[uvLoopPole+uvCTExpr/.uvFieldRules]];
uvChains=DeleteDuplicates[Cases[uvCombined,_DiracChain,Infinity]];
uvResidual=FullSimplify[uvCombined,Assumptions->{CW^2+SW^2==1,CW>0,SW>0,MZ>0,MB>0,MT>0}];
uvPartResiduals=AssociationMap[FullSimplify[uvColour[uvPhysical[uvPartPoles[#]+uvPartCT[#]/.uvFieldRules]],
 Assumptions->{CW^2+SW^2==1,CW>0,SW>0,MZ>0,MB>0,MT>0}]&, {"bottom","electron"}];
Put[uvResidual,"ew_vertex_uv_residual.m"];
Put[uvPartResiduals,"individual_vertex_uv_residuals.m"];
uvLoopOnly=Simplify[uvColour[uvPhysical[uvLoopPole]]];
uvChecks={
 <|"name"->"nonempty_actual_EW_vertex_graphs","passed"->(Length[uvLoopFA]>0)|>,
 <|"name"->"four_background_vertex_CT_graphs","passed"->(Length[uvCTFA]==4)|>,
 <|"name"->"uncontracted_spinor_chains_retained","passed"->(!FreeQ[uvLoopPole,_DiracChain])|>,
 <|"name"->"independent_field_UV_nonzero","passed"->(!FreeQ[{uvBottomFieldUV,uvElectronFieldUV},Divergence])|>,
 <|"name"->"field_CT_symbols_fully_replaced","passed"->FreeQ[uvCombined,_dZfL1|_dZfR1]|>,
 <|"name"->"EW_vertex_UV_cancels_before_Born_contraction","passed"->TrueQ[uvResidual===0]|>,
 <|"name"->"actual_bottom_22_and_electron_7_loop_partition","passed"->(Length[uvLoopParts["bottom"]]==22&&Length[uvLoopParts["electron"]]==7)|>,
 <|"name"->"actual_two_CT_diagrams_per_external_current","passed"->(Length[uvCTParts["bottom"]]==2&&Length[uvCTParts["electron"]]==2)|>,
 <|"name"->"bottom_EW_vertex_UV_cancels_separately","passed"->TrueQ[uvPartResiduals["bottom"]===0]|>,
 <|"name"->"electron_EW_vertex_UV_cancels_separately","passed"->TrueQ[uvPartResiduals["electron"]===0]|>,
 <|"name"->"omitting_field_CT_leaves_UV","passed"->(!TrueQ[uvLoopOnly===0])|>};
Export["uv_report.json",<|"passed"->And@@Lookup[uvChecks,"passed"],"checks"->uvChecks,
 "scope"->"Uncontracted BFM EW triangle vertices plus independently derived field UV counterterms, before Born contraction",
 "loop_count"->Length[uvLoopFA],"ct_count"->Length[uvCTFA],
 "partition_counts"->AssociationMap[<|"loops"->Length[uvLoopParts[#]],"counterterms"->Length[uvCTParts[#]]|>&,{"bottom","electron"}],
 "separate_residuals"->AssociationMap[ToString[uvPartResiduals[#],InputForm]&,{"bottom","electron"}],
 "bottom_field_uv"->ToString[uvBottomFieldUV,InputForm],"electron_field_uv"->ToString[uvElectronFieldUV,InputForm],
 "residual"->ToString[uvResidual,InputForm],"residual_leaf_count"->LeafCount[uvResidual],
 "elapsed_seconds"->N[AbsoluteTime[]-uvStart],
 "limitations"->{"Native FormCalc D-dimensional chiral chains; finite gamma5/Kreimer matching is not established by a UV check.",
 "Real symbolic mass UV calculation; complex masses require analytic continuation, not a changed conjugation prescription.",
 "No box, neutral self-energy or parameter-CT contribution is added in this vertex-only test.",
 "The numerical on-shell CT library and independent IR operator are not read."}|>,"RawJSON"];
Exit[If[And@@Lookup[uvChecks,"passed"],0,2]];
