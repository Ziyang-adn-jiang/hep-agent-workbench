Get[FileNameJoin[{DirectoryName[$InputFileName],"common.wls"}]];
vWork=wWork;vH6=Environment["HEP_WEB_VERTEX_GENERATED"];vTransport=Environment["HEP_WEB_TRANSPORT_WORK"];
vReport=<|"passed"->False,"checks"->{}|>;
vStr[x_]:=ToString[x,InputForm];vError[a_,b_]:=Abs[a-b]/Max[1,Abs[b]];
vFail[msg_]:=(vReport["error"]=msg;Export[FileNameJoin[{vWork,"mathematical_report.json"}],vReport,"RawJSON"];Exit[2]);
vCheck[name_,value_]:=(vReport["checks"]=Append[vReport["checks"],<|"name"->name,"passed"->TrueQ[value]|>]);
{vEpsList,vWorkingPre,vXOrder,vExtra,vLeading}=Get[FileNameJoin[{vTransport,"config.wl"}]];
vData=Get[FileNameJoin[{vTransport,"transport_values.wl"}]];
vSamples=vData["actual_MI_samples"];vRawReference=vData["raw_reference"];vMIFits=vData["MI_fits"];
vReferenceT=vData["reference_T"];vReferenceB=vData["reference_B"];
vS=wS;vT=wT;vScale=First[vEpsList];
vVander=N[Table[(vEpsList[[i]]/vScale)^n,{i,12},{n,0,11}],vWorkingPre];
vFit[values_,leading_]:=Module[{coeff},coeff=LinearSolve[vVander,N[vEpsList^(-leading)values,vWorkingPre]];
 Sum[coeff[[n+1]]/vScale^n eps^(n+leading),{n,0,11}]];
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
(* Verify mass restoration using the actual consumer, independently of any numerical MI fit.
   T_D(m^2)=m^(2-2eps)T_D(1), B_D(m^2 S)=m^(-2eps)B_D(S).
   The original consumer carries mu_R^(2eps); mu_R=m cancels both epsilon powers. *)
vMassScalingResidual=Together /@ (((vRational/.{mt->massScale,s->massScale^2 normalizedS,
 t->massScale^2 normalizedT}) {massScale^2,1})-
 (vRational/.{mt->1,s->normalizedS,t->normalizedT}));
vCheck["actual_consumer_mass_homogeneity_at_muR_equal_mt",And@@(TrueQ[#===0]& /@ vMassScalingResidual)];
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

vReport["scope"]="One bare photon-mediated top QCD vertex ordered interference at requested physical kinematics";
vReport["kinematics"]=wKinematics;vReport["consumer_epsilon_valuations"]=vValuations;
vReport["mass_scaling_residuals"]=vStr /@ vMassScalingResidual;
vReport["required_MI_orders_for_finite_term"]=-vValuations;
vReport["graph_max_sample_error"]=vStr[N[Max[vGraphRawErrors],12]];
vReport["graph_coefficient_errors"]=Map[vStr[N[#,12]]&,vGraphErrors,{2}];
vReport["graph_unchopped_minus3_minus2"]=Map[vStr[N[#,12]]&,vGraphSpurious,{2}];
vReport["vertex"]=<|"scope"->vReport["scope"],
 "coefficients"->Table[Join[<|"epsilon_power"->k|>,wComplex[Coefficient[vGraphFit,eps,k]]],{k,{-1,0}}],
 "normalization"->"EL=GS=1; fixed diagonal external colour, CF=4/3; bare ordered loop times photon Born conjugate; no extra Nc or 2 Re; mu_R=mt",
 "required_MI_orders"->-vValuations,"mi_checked_powers"->{-1,0,1,2}|>;
vReport["conventions"]=<|"dimension"->"4-2 eps","EL_GS"->"1","gAl"->"1","gAu"->"-2/3",
 "renormalization_scale"->"mu_R=mt; all loop invariants and masses normalized by mt",
 "measure_conversion"->"At mt=1: I_raw=i Pi^(2-eps) I_AMFlow; physical dimension is restored with mu_R=mt",
 "color"->"fixed diagonal, explicit CF=4/3; no extra Nc",
 "interference"->"bare ordered loop times Born conjugate; no extra 2 Re"|>;
vReport["independence"]="MI references are branch-resolved parameter integrals; graph routes share the freshly generated ABISS/Kira consumer coefficients";
vReport["tolerances"]=<|"samples"->"1e-40","checked_Laurent_coefficients"->"1e-20","false_higher_poles"->"1e-25"|>;
vReport["passed"]=And@@Lookup[vReport["checks"],"passed"];
Export[FileNameJoin[{vWork,"mathematical_report.json"}],vReport,"RawJSON"];
Exit[If[TrueQ[vReport["passed"]],0,2]];
