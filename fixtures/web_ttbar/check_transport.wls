(* Requested physical point; genuine AMFlow seed and C++ transport, independent parameter oracle. *)
Get[FileNameJoin[{DirectoryName[$InputFileName],"common.wls"}]];
vWork=wWork;
vThreshold=wWork;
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
If[Dimensions[vSamples]=!={2,12} || Length[vEpsList]=!=12,vFail["Require twelve transported samples from the actual H4 boundary."]];

(* Physical +i0 branch: log(negative-i0)=log(abs)-i Pi. *)
vS=wS;vMass2=1;vT=wT;vBeta=wBeta;vZm=(1-vBeta)/2;vRho=(1-vBeta)/(1+vBeta);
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
(* On 4.01<=s<=100, for u>=200 each log modulus is <=u+15. The two prefactor weights
   sum to one. For n<=3 this bounds the omitted total complex tail. *)
vTailBound=Exp[-vTailCutoff]((vTailCutoff+15)^3+3(vTailCutoff+15)^2+6(vTailCutoff+15)+6);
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


Put[<|"actual_MI_samples"->vSamples,"raw_reference"->vRawReference,"MI_fits"->vMIFits,
 "reference_T"->vReferenceT,"reference_B"->vReferenceB|>,FileNameJoin[{vWork,"transport_values.wl"}]];
vReport["scope"]="Parameter-driven physical T/B master-integral transport and independent parameter-integral oracle";
vReport["kinematics"]=wKinematics;vReport["epsilon_sample_count"]=12;
vReport["MI_checked_powers"]={-1,0,1,2};vReport["MI_coefficient_rows"]=vMIRows;
vReport["MI_max_sample_error"]=vStr[N[Max[Flatten[vSampleErrors]],12]];
vReport["MI_unchopped_minus2"]=vStr /@ N[vMISpurious,12];
vReport["moment_integration"]=<|"intervals"->{0,1,5,20,50,200},"working_precision"->80,
 "accuracy_goal"->50,"precision_goal"->50,"per_moment"->vMomentTimings,
 "absolute_tail_bound"->vStr[N[vTailBound,20]],
 "tail_argument"->"For 4.01<=s<=100, u>=200 and n<=3, both log moduli are bounded by u+15 and prefactor weights sum to one"|>;
vReport["tolerances"]=<|"samples"->"1e-40","checked_Laurent_coefficients"->"1e-20","false_higher_poles"->"1e-25"|>;
vReport["passed"]=And@@Lookup[vReport["checks"],"passed"];
Export[FileNameJoin[{vWork,"mathematical_report.json"}],vReport,"RawJSON"];
Exit[If[TrueQ[vReport["passed"]],0,2]];
