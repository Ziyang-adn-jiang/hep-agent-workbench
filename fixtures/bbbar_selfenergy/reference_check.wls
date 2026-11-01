ClearAll["Global`*"];
qaWork=Environment["HEP_BBBAR_SE_QA_WORK"];
SetDirectory[qaWork]; $HistoryLength=0;
qaStarted=AbsoluteTime[]; qaTolerance=10^-30;
Get[FileNameJoin[{If[StringQ[Environment["HEP_CODE_ROOT"]],Environment["HEP_CODE_ROOT"],Environment["HEP_AGENT_ROOT"]],"fixtures","bbbar_selfenergy","integrate_reference.wl"}]];
qaReport=<|"passed"->False,"checks"->{},"scalar_comparisons"->{},"tensor_checks"->{},"target_relative_digits"->30|>;
qaText[x_]:=ToString[InputForm[N[x,45]]];
qaWrite[]:=Export[FileNameJoin[{qaWork,"reference_check.json"}],qaReport,"RawJSON"];
qaCheck[name_,pass_]:=AppendTo[qaReport["checks"],<|"name"->name,"passed"->TrueQ[pass]|>];
qaFail[msg_]:=(qaReport["error"]=msg;qaWrite[];Print[msg];Exit[1]);
qaCompare[name_,actual_,reference_]:=Module[{delta,scaled,ok,digits},
 delta=N[actual-reference,70]; scaled=Abs[delta]/Max[1,Abs[N[reference,70]]];
 ok=NumericQ[delta]&&TrueQ[scaled<qaTolerance];
 digits=If[TrueQ[scaled==0],"precision-limited zero",qaText[-Log[10,scaled]]];
 qaCheck[name,ok];
 AppendTo[qaReport["scalar_comparisons"],<|"name"->name,"passed"->ok,"reference_precision"->qaText[Precision[reference]],
  "absolute_error"->qaText[Abs[delta]],"scaled_error"->qaText[scaled],"agreement_digits"->digits,
  "reference"->qaText[reference],"actual"->qaText[actual]|>]];
qaBase="/mnt/WG1/j.fagnoni/AMFlow/NNLO/factorizable/se1L+vtx1L_vtx1LCT/VV+eeV_bb1LCT/VVnoeL+eeV_bb1LCT/s_6561_t_minus_956";
qaFiles=<|"4"->FileNameJoin[{qaBase,"masters","MIs_rep.m"}],"6"->FileNameJoin[{qaBase,"masters_dim6","MIs_rep.m"}]|>;
qaRules=AssociationMap[Get[qaFiles[#]]&,Keys[qaFiles]];
qaMass={mb->209/50,mh->501/4,mw->455053379865/5662350161-10973472751 I/10532049050,
 mz->411412685516/4512982949-12685777834 I/10172765829};
qaCases={
 <|"name"->"massless","m0"->0,"m1"->0,"bubble"->userIntegral[box$A0$0,{0},0,1,1,0],"tadpoles"->{}|>,
 <|"name"->"bottom_equal_mass","m0"->mb^2,"m1"->mb^2,"bubble"->userIntegral[box$A1$6,{mb},0,1,1,0],"tadpoles"->{userIntegral[box$A1$6,{mb},0,1,0,0]->mb^2}|>,
 <|"name"->"cms_W_equal_mass","m0"->mw^2,"m1"->mw^2,"bubble"->userIntegral[box$A1$6,{mw},0,1,1,0],"tadpoles"->{userIntegral[box$A1$6,{mw},0,1,0,0]->mw^2}|>,
 <|"name"->"mixed_Higgs_cms_Z","m0"->mh^2,"m1"->mz^2,"bubble"->userIntegral[box$A2$21,{mh,mz},0,1,1,0],
 "tadpoles"->{userIntegral[box$A2$21,{mh,mz},0,1,0,0]->mh^2,userIntegral[box$A2$21,{mh,mz},0,0,1,0]->mz^2}|>
};
qaSaved=<||>;
Do[
 qaName=c["name"]<>" D"<>ToString[dim]; Print["Checking ",qaName];
 qaData=SEReferenceBubble[6561,c["m0"]/.qaMass,c["m1"]/.qaMass,dim,\[Epsilon],"WorkingPrecision"->100,"Goal"->60];
 If[!AssociationQ[qaData],qaFail[qaName<>" integrator failure: "<>ToString[InputForm[qaData]]]];
 qaSaved[qaName]=qaData;
 qaReference=c["bubble"]/.qaRules[ToString[dim]];
 If[!FreeQ[qaReference,_userIntegral],qaFail["Missing independent bubble "<>qaName]];
 Do[qaCompare[qaName<>" B0 eps"<>ToString[p],Coefficient[qaData["Series"]["B0"],\[Epsilon],p],Coefficient[qaReference,\[Epsilon],p]],{p,{-1,0}}];
 Do[
  qaTad=SEReferenceTadpole[Last[tr]/.qaMass,dim,\[Epsilon]];
  qaTadRef=First[tr]/.qaRules[ToString[dim]];
  If[!FreeQ[qaTadRef,_userIntegral],qaFail["Missing independent tadpole "<>ToString[InputForm[First[tr]]]]];
  Do[qaCompare[qaName<>" "<>ToString[InputForm[First[tr]]]<>" eps"<>ToString[p],Coefficient[qaTad["Series"],\[Epsilon],p],Coefficient[qaTadRef,\[Epsilon],p]],{p,{-1,0}}],
 {tr,c["tadpoles"]}];
 qaIdentities=SEReferenceBubbleChecks[qaData,\[Epsilon]];
 qaScale=Max[1,Abs[N[qaData["A0m0"]["Pole"],70]],Abs[N[qaData["A0m1"]["Pole"],70]],
  Abs[N[6561 qaData["Pole"]["B0"],70]],Abs[N[6561 qaData["Finite"]["B0"],70]]];
 Do[
  qaResidual=N[Coefficient[qaIdentities[k],\[Epsilon],p],70];
  qaOK=NumericQ[qaResidual]&&TrueQ[Abs[qaResidual]/qaScale<qaTolerance];
  qaCheck[qaName<>" "<>k<>" eps"<>ToString[p],qaOK];
  AppendTo[qaReport["tensor_checks"],<|"name"->qaName<>" "<>k,"epsilon_power"->p,"passed"->qaOK,"absolute_residual"->qaText[Abs[qaResidual]],"scaled_residual"->qaText[Abs[qaResidual]/qaScale]|>],
 {k,Keys[qaIdentities]},{p,{-1,0}}];
 qaWrite[],
 {dim,{4,6}},{c,qaCases}];
(* A physical branch mistake changes the real part of this raw massless bubble. *)
qaMassless=qaSaved["massless D4"]["Finite"]["B0"];
qaMasslessRef=Coefficient[userIntegral[box$A0$0,{0},0,1,1,0]/.qaRules["4"],\[Epsilon],0];
qaCheck["Negative control: opposite massless log branch rejected",Abs[N[qaMassless+2 Pi^3-qaMasslessRef,70]]>1];
qaCheck["Negative control: opposite raw measure sign rejected",Abs[N[-qaMassless-qaMasslessRef,70]]>1];
qaReport["passed"]=And@@Lookup[qaReport["checks"],"passed"];
qaReport["elapsed_seconds"]=AbsoluteTime[]-qaStarted;
qaReport["result_summary"]=<|"s"->6561,"dimensions"->{4,6},"groups"->Lookup[qaCases,"name"],
 "independent_sources"->qaFiles,"scalar_comparison_count"->Length[qaReport["scalar_comparisons"]],
 "tensor_identity_check_count"->Length[qaReport["tensor_checks"]],"required_scaled_error"->"1e-30",
 "measure"->"raw d^Dk, no (2Pi)^(-D) and no mu factor", "scope"->"Independent AMFlow pole/finite scalar comparison plus tensor identities; not full Ward or amplitude validation"|>;
Put[qaSaved,FileNameJoin[{qaWork,"reference_values.m"}]];
qaWrite[];
Exit[If[TrueQ[qaReport["passed"]],0,1]];
