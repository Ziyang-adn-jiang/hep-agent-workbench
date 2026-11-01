(* New physical-point consumer acceptance; accepted H11/H13 evidence stays unchanged. *)
$HistoryLength=0;
vWork=Environment["HEP_PHYSICAL_WORK"];vH6=Environment["HEP_PHYSICAL_H6"];
vThreshold=Environment["HEP_PHYSICAL_THRESHOLD"];
vReport=<|"passed"->False,"checks"->{}|>;
vStr[x_]:=ToString[x,InputForm];
vError[a_,b_]:=Abs[a-b]/Max[1,Abs[b]];
vFail[msg_]:=(vReport["error"]=msg;Export[FileNameJoin[{vWork,"mathematical_report.json"}],vReport,"RawJSON"];Exit[2]);
vCheck[name_,value_]:=(vReport["checks"]=Append[vReport["checks"],<|"name"->name,"passed"->TrueQ[value]|>]);
vManifest=Import[FileNameJoin[{vThreshold,"manifest.json"}],"RawJSON"];
{vEpsList,vWorkingPre,vXOrder,vExtra,vLeading}=Get[FileNameJoin[{vThreshold,"config.wl"}]];
vParse[path_]:=Module[{value=Get[path]},If[!MatchQ[value,{_?NumberQ,_?NumberQ}] ||
 !FreeQ[value,Indeterminate|_DirectedInfinity],vFail["Invalid physical numerical data: "<>path]];value];
vSamples=Transpose[vParse /@ vManifest["upper_solutions"]];
If[Dimensions[vSamples]=!={2,12} || Length[vEpsList]=!=12,vFail["Require the original twelve actual H11 samples."]];

(* Physical +i0 branch: log(negative-i0)=log(abs)-i Pi. *)
vS=5;vMass2=1;vT=-3/2;vBeta=1/Sqrt[5];vZm=(1-vBeta)/2;vRho=(1-vBeta)/(1+vBeta);
vPositive[e_]:=2 vZm/(1-e) Hypergeometric2F1[e,1,2-e,vRho];
vNegative[e_]:=vBeta (vS-4)^(-e) Beta[1-e,1-e];
vRawBubble[e_]:=N[Gamma[e](vPositive[e]+Exp[I Pi e]vNegative[e]),110];
vRawReference={N[-Gamma[#-1],110]& /@ vEpsList,vRawBubble /@ vEpsList};
vSampleErrors=MapThread[vError,{vSamples,vRawReference},2];
vCheck["actual_physical_MI_samples_match_independent_upper_oracle",Max[Flatten[vSampleErrors]]<10^-40];

(* Direct parameter log moments, with smooth exact endpoint substitutions.
   Positive z=zm*(1-exp(-u)): A=exp(-u)*(1-rho+rho*exp(-u)).
   Negative half interval y=exp(-u)/2; symmetry covers its other half.
   These integrals use no fitted AMFlow values. *)
Print["PHYSICAL_LOG_MOMENTS_BEGIN"];
vMomentTimings={};vTailCutoff=200;
(* For u>=200 each log modulus is <=u+5, and the two prefactor weights
   sum to one. For n<=3 this bounds the omitted total complex tail. *)
vTailBound=Exp[-vTailCutoff]((vTailCutoff+5)^3+3(vTailCutoff+5)^2+6(vTailCutoff+5)+6);
vCheck["parameter_moment_tail_bound_below_oracle_goal",N[vTailBound,80]<10^-50];
vMomentParts=Prepend[Table[Module[{began=AbsoluteTime[],positive,negative},
 positive=2 vZm NIntegrate[Exp[-u](-u+Log[1-vRho+vRho Exp[-u]])^n,
   {u,0,1,5,20,50,vTailCutoff},WorkingPrecision->80,AccuracyGoal->50,PrecisionGoal->50,
   MaxRecursion->30,Method->{"GlobalAdaptive","SymbolicProcessing"->0}];
 negative=vBeta NIntegrate[Exp[-u](Log[(vS-4)/2]-u+Log[1-Exp[-u]/2]-I Pi)^n,
   {u,0,1,5,20,50,vTailCutoff},WorkingPrecision->80,AccuracyGoal->50,PrecisionGoal->50,
   MaxRecursion->30,Method->{"GlobalAdaptive","SymbolicProcessing"->0}];
 AppendTo[vMomentTimings,<|"moment"->n,"elapsed_seconds"->N[AbsoluteTime[]-began],
   "absolute_tail_bound"->vStr[N[vTailBound,20]]|>];
 Export[FileNameJoin[{vWork,"moment_progress.json"}],vMomentTimings,"RawJSON"];
 Print["PHYSICAL_LOG_MOMENT ",n," seconds=",N[AbsoluteTime[]-began]];
 {positive,negative}],{n,1,3}],{2vZm,vBeta}];
vMoments=Total /@ vMomentParts;
If[!And@@(NumberQ /@ vMoments),vFail["Parameter log moments did not evaluate."]];
vCheck["parameter_interval_measure_exact",First[vMoments]===1];
vReferenceT=Normal[Series[-Gamma[eps-1],{eps,0,2}]];
vReferenceB=Normal[Series[Normal[Series[Gamma[eps],{eps,0,2}]]
 Sum[(-eps)^n vMoments[[n+1]]/n!,{n,0,3}],{eps,0,2}]];
vFiniteB=2-EulerGamma-vBeta Log[(1+vBeta)/(1-vBeta)]+I Pi vBeta;
vCheck["log_moment_finite_term_has_physical_positive_imaginary_part",
 vError[Coefficient[vReferenceB,eps,0],N[vFiniteB,100]]<10^-40 &&
 Im[Coefficient[vReferenceB,eps,0]]>0];
Put[<|"positive_and_negative_moments"->vMomentParts,"moments"->vMoments,
 "tadpole"->vReferenceT,"bubble"->vReferenceB|>,FileNameJoin[{vWork,"independent_parameter_series.wl"}]];

vScale=First[vEpsList];
vVander=N[Table[(vEpsList[[i]]/vScale)^n,{i,12},{n,0,11}],vWorkingPre];
vFit[values_,leading_]:=Module[{coeff},coeff=LinearSolve[vVander,N[vEpsList^(-leading)values,vWorkingPre]];
 Sum[coeff[[n+1]]/vScale^n eps^(n+leading),{n,0,11}]];
vMIFits=vFit[#,-2]& /@ vSamples;
vMIRows=Flatten[Table[With[{got=Coefficient[vMIFits[[j]],eps,k],
 ref=N[Coefficient[{vReferenceT,vReferenceB}[[j]],eps,k],100]},
 <|"master"->j,"epsilon_power"->k,"actual_fitted_value"->vStr[N[got,45]],
 "log_moment_reference"->vStr[N[ref,45]],"normalized_error"->vStr[N[vError[got,ref],12]],
 "passed"->TrueQ[vError[got,ref]<10^-20]|>],{j,2},{k,-1,2}],1];
vCheck["physical_MI_pole_finite_plus1_plus2_independently_validated",And@@Lookup[vMIRows,"passed"]];
vMISpurious=Abs[Coefficient[#,eps,-2]]& /@ vMIFits;
vCheck["physical_MI_unchopped_false_double_poles",Max[vMISpurious]<10^-25];
Print["PHYSICAL_MI_DEPTH_CHECKED"];

(* Retain the H6 raw consumer and derive its measure conversion afresh. *)
vGenerators={{{0,1,0},{1,0,0},{0,0,0}},{{0,-I,0},{I,0,0},{0,0,0}},
 {{1,0,0},{0,-1,0},{0,0,0}},{{0,0,1},{0,0,0},{1,0,0}},
 {{0,0,-I},{0,0,0},{I,0,0}},{{0,0,0},{0,0,1},{0,1,0}},
 {{0,0,0},{0,0,-I},{0,I,0}},DiagonalMatrix[{1,1,-2}]/Sqrt[3]}/2;
vCF=Sum[vGenerators[[a,1,c]]vGenerators[[a,c,1]],{a,8},{c,3}];
vMasterOrder=Get[FileNameJoin[{vH6,"coefficients","dim4","Masters.m"}]];
vCheck["actual_H6_master_order_and_fixed_color",vCF===4/3 && vMasterOrder==={
 userIntegral[box$A1$6,{mt},0,1,0,0],userIntegral[box$A1$6,{mt},0,1,1,0]}];
vRawCoefficients=Get[FileNameJoin[{vH6,"coefficients","dim4","Coefficients_1_1.m"}]];
vFixed=vRawCoefficients/.{SUNT[a_Integer,b_Integer,c_Integer]:>vGenerators[[a,b,c]],
 d->4-2eps,EL->1,GS->1,gAl->1,gAu->-2/3,\[Mu]->1};
vRational=Together[PowerExpand[#/(I 2^(2eps)Pi^(-4+2eps))]]& /@ vFixed;
vValuations=(Exponent[Numerator[#],eps,Min]-Exponent[Denominator[#],eps,Min])& /@ vRational;
vCheck["actual_consumer_needs_MI_plus1",vValuations==={-1,-1}];
vEffective=-2^(2eps)Pi^(-2+eps)vRational;
vCheck["raw_to_AMFlow_measure_conversion_exact",And@@(TrueQ[#===0]& /@
 (Together[PowerExpand[#]]& /@ (vEffective-I Pi^(2-eps)vFixed)))];
vConsumer=Together /@ (vEffective/.{mt->1,s->vS,t->vT});
vCoeffSeries=Normal[Series[#,{eps,0,2}]]& /@ vConsumer;
vGraphSamples=Table[N[(vConsumer/.eps->vEpsList[[i]]).vSamples[[All,i]],vWorkingPre],{i,12}];
vGraphRawOracle=Table[N[(vConsumer/.eps->vEpsList[[i]]).vRawReference[[All,i]],100],{i,12}];
vGraphFit=vFit[vGraphSamples,-3];
vConvolution=Expand[vCoeffSeries.vMIFits];
vGraphReference=Expand[vCoeffSeries.{vReferenceT,vReferenceB}];
vGraphRawErrors=MapThread[vError,{vGraphSamples,vGraphRawOracle}];
vGraphErrors=Table[{
 vError[Coefficient[vGraphFit,eps,k],Coefficient[vConvolution,eps,k]],
 vError[Coefficient[vGraphFit,eps,k],N[Coefficient[vGraphReference,eps,k],100]],
 vError[Coefficient[vConvolution,eps,k],N[Coefficient[vGraphReference,eps,k],100]]},{k,{-1,0}}];
vGraphSpurious=Abs[Table[Coefficient[value,eps,k],{value,{vGraphFit,vConvolution,vGraphReference}},{k,{-3,-2}}]];
vCheck["physical_graph_finite_epsilon_values",Max[vGraphRawErrors]<10^-40];
vCheck["physical_graph_simple_pole_and_finite_three_routes",Max[Flatten[vGraphErrors]]<10^-20];
vCheck["physical_graph_unchopped_higher_poles",Max[Flatten[N[vGraphSpurious,100]]]<10^-25];
Put[<|"actual_MI_samples"->vSamples,"MI_fits"->vMIFits,"consumer"->vConsumer,
 "actual_graph_samples"->vGraphSamples,"sample_then_fit"->vGraphFit,
 "fit_MI_then_assemble"->vConvolution,"parameter_moment_assembly"->vGraphReference|>,
 FileNameJoin[{vWork,"physical_graph_result.wl"}]];
vReport["point"]=<|"s"->"5","mass_squared"->"1","t"->"-3/2","cos_theta"->"0","sheet"->"upper +i0"|>;
vReport["epsilon_sample_count"]=12;vReport["MI_checked_powers"]={-1,0,1,2};
vReport["moment_integration"]=<|"intervals"->{0,1,5,20,50,200},"working_precision"->80,
 "accuracy_goal"->50,"precision_goal"->50,"per_moment"->vMomentTimings,
 "absolute_tail_bound"->vStr[N[vTailBound,20]],
 "tail_argument"->"For u>=200 both logarithm moduli are <=u+5, n<=3, and prefactor weights sum to one"|>;
vReport["MI_coefficient_rows"]=vMIRows;
vReport["MI_max_sample_error"]=vStr[N[Max[Flatten[vSampleErrors]],12]];
vReport["MI_unchopped_minus2"]=vStr /@ N[vMISpurious,12];
vReport["consumer_epsilon_valuations"]=vValuations;
vReport["required_MI_orders_for_finite_term"]=-vValuations;
vReport["graph_max_sample_error"]=vStr[N[Max[vGraphRawErrors],12]];
vReport["graph_error_order"]={"sample_fit_vs_MI_fit","sample_fit_vs_parameter_moments","MI_fit_vs_parameter_moments"};
vReport["graph_powers"]={-1,0};vReport["graph_coefficient_errors"]=Map[vStr[N[#,12]]&,vGraphErrors,{2}];
vReport["graph_unchopped_minus3_minus2"]=Map[vStr[N[#,12]]&,vGraphSpurious,{2}];
vReport["graph_coefficients"]=Table[<|"epsilon_power"->k,
 "sample_then_fit"->vStr[N[Coefficient[vGraphFit,eps,k],45]],
 "MI_fit_then_assemble"->vStr[N[Coefficient[vConvolution,eps,k],45]],
 "parameter_moment_oracle"->vStr[N[Coefficient[vGraphReference,eps,k],45]]|>,{k,{-1,0}}];
vReport["conventions"]=<|"dimension"->"4-2 eps","EL_GS"->"1","gAl"->"1","gAu"->"-2/3",
 "renormalization_scale"->"1","measure_conversion"->"I_raw=i Pi^(2-eps) I_AMFlow",
 "color"->"fixed diagonal, explicit CF=4/3; no extra Nc",
 "interference"->"bare ordered loop times Born conjugate; no extra 2 Re"|>;
vReport["independence"]="MI positive-epsilon references come from direct branch-resolved parameter log moments, not interpolation; all graph routes share actual H6 consumer coefficients";
vReport["tolerances"]=<|"samples"->"1e-40","checked_Laurent_coefficients"->"1e-20","false_higher_poles"->"1e-25"|>;
vReport["passed"]=And@@Lookup[vReport["checks"],"passed"];
Export[FileNameJoin[{vWork,"mathematical_report.json"}],vReport,"RawJSON"];
Exit[If[TrueQ[vReport["passed"]],0,2]];
