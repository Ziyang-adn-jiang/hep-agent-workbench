(* Exact independent parameter variation of the archived Born, holding the
   conjugate-side CMS parameters independent; target CT is used only for comparison. *)
$HistoryLength=0;crStart=AbsoluteTime[];crRoot=Environment["HEP_AGENT_ROOT"];
crWork=Environment["HEP_PROBE_DIR"];SetDirectory[crWork];
crBase="/mnt/WG1/j.fagnoni/EW_QCD_BFM_WORK/";
crBorn=Get[crBase<>"born/result_dim4.m"]/EL^4;
crTarget=Get[crBase<>"NLO/se/se1LCT/VV1LCT/result_dim4.m"]/EL^4;
crCouplings=Get["/home/ziyanghuang/ABISS/Abiss-main/src/models/couplings_BGF.m"];
crBornPhysical=crBorn/.crCouplings;
crPrediction=2dZe1 crBornPhysical+dSWsq1(D[crBornPhysical,sw]/(2sw)-D[crBornPhysical,cw]/(2cw))+
 dMZsq1 D[crBornPhysical,mz]/(2mz);
crDifference=Together[(crTarget/.crCouplings)-crPrediction];
crReduced=PolynomialReduce[Numerator[crDifference],{cw^2+sw^2-1,cwC^2+swC^2-1},{cw,cwC}][[2]];
Put[<|"born"->crBornPhysical,"predicted_parameter_CT_interference"->crPrediction,
 "archived_parameter_CT_interference"->(crTarget/.crCouplings),"numerator_residual"->crReduced|>,"exact_CT_variation.m"];
crChecks={<|"name"->"Born variation matches archived neutral parameter CT for symbolic kinematics and epsilon","passed"->TrueQ[Expand[crReduced]===0]|>,
 <|"name"->"prediction is nonzero and contains the three independent parameter counterterms","passed"->And@@(!FreeQ[crPrediction,#]&/@{dZe1,dSWsq1,dMZsq1})|>};
Export["numeric_report.json",<|"passed"->And@@Lookup[crChecks,"passed"],"checks"->crChecks,
 "scope"->"Independent analytic Born parameter variation versus original neutral CT interference; no numerical fitting",
 "variation"->"2 delta_e/e + delta_sW2[(2sW)^-1 d_sW-(2cW)^-1 d_cW] + delta_MZ2(2MZ)^-1 d_MZ; conjugate parameters held fixed",
 "epsilon_retained"->True,"residual"->ToString[crReduced,InputForm],
 "elapsed_seconds"->N[AbsoluteTime[]-crStart]|>,"RawJSON"];
Exit[If[And@@Lookup[crChecks,"passed"],0,2]];
