$HistoryLength=0;crStart=AbsoluteTime[];crRoot=Environment["HEP_AGENT_ROOT"];crWork=Environment["HEP_PROBE_DIR"];SetDirectory[crWork];
Symbol["FeynArts`Discard"];Get[crRoot<>"/vendor/FeynArts-3.12/FeynArts.m"];Get[crRoot<>"/vendor/FormCalc-9.10/FormCalc.m"];
crDir=Environment["HEP_CT_REVIEW_SOURCE"]<>"/";
crCT=Get[crDir<>"ct_expanded.m"];crBorn=Get[crDir<>"born_expanded.m"];
crParameter=Get[crDir<>"parameter_CT_from_Born_variation.m"];
crCouplings=Get["/home/ziyanghuang/ABISS/Abiss-main/src/models/couplings_BGF.m"];
crFixed[v_]:=v//.{(h_Symbol[a_,b_]/;MemberQ[{"IndexDelta","SUNT"},SymbolName[h]]):>1};
crNorm[v_]:=Module[{r},r=Together[crFixed[v]/.Alfa->1/(4Pi)/.crCouplings/.MZ2->ecZ2/.
 {Den[p_,m_]:>1/(p-m),Den[p_,m_,n_]:>(p-m)^(-n)}];
 Factor[PolynomialRemainder[Numerator[r],sw^2+cw^2-1,sw]/Denominator[r]]];
crField=crCT/.{ecUnspecifiedCT1->0,ecUnspecifiedCT2->0,ecUnspecifiedCT3->0,ecUnspecifiedCT4->0};
crZD={crZAA->-2dZe1,crZAZ->-2dSWsq1/(cw sw),crZZZ->-2dZe1+(cw^2-sw^2)dSWsq1/(cw^2 sw^2)};
crPropRules={ecUnspecifiedCT1->0,ecUnspecifiedCT2->-S crZAA,
 ecUnspecifiedCT3->-S crZAZ/2,ecUnspecifiedCT4->dMZsq1-(S-MZ2)crZZZ}/.crZD;
crResidual=crNorm[crCT/.crPropRules]-crNorm[crField]-crParameter;
crResidual=crNorm[crResidual];
crFieldResidual=0;crTerms=List@@Expand[crBorn];
crExpectedField=Total[Function[term,Module[{chains,weights},chains=Cases[term,_DiracChain,Infinity];
 weights=Table[With[{typ=If[c[[1,1,1]]==2,2,4],gen=If[c[[1,1,1]]==2,1,3]},
 If[c[[2]]==6,dZfL1[typ,gen,gen],dZfR1[typ,gen,gen]]],{c,chains}];term Total[weights]]]/@crTerms];
crFieldResidual=crNorm[crField-crExpectedField];
crVars=DeleteDuplicates[Cases[crBorn,_DiracChain,Infinity]];
crBornCoefficient=crBorn/.Thread[crVars->Array[crChain,Length[crVars]]];
crChecks={<|"name"->"actual_neutral_AA_AZ_ZZ_CT_equals_Born_parameter_variation","passed"->TrueQ[crResidual===0]|>,
 <|"name"->"actual_field_CT_equals_external_chiral_field_weights_once","passed"->TrueQ[crFieldResidual===0]|>,
 <|"name"->"Born_scalar_coefficients_have_no_bottom_mass_parameter","passed"->FreeQ[crBornCoefficient,MB|MB2|mb]|>,
 <|"name"->"omitting_propagator_CT_is_nonzero","passed"->crNorm[crParameter]=!=0|>};
Put[<|"propagator_rules"->crPropRules,"parameter_residual"->crResidual,"field_residual"->crFieldResidual|>,"exact_evidence.m"];
Export["review_report.json",<|"passed"->And@@Lookup[crChecks,"passed"],"checks"->crChecks,
 "scope"->"Independent symbolic review of actual neutral-propagator and external-field CT assembly at fixed physical external states",
 "source"->crDir,"elapsed_seconds"->N[AbsoluteTime[]-crStart]|>,"RawJSON"];Exit[If[And@@Lookup[crChecks,"passed"],0,2]];
