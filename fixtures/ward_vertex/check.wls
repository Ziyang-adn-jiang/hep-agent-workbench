$HistoryLength=0;
wWork=Environment["HEP_PROBE_DIR"];
wReport=<|"passed"->False,"checks"->{}|>;
wFail[msg_]:=(wReport["error"]=msg;Export[FileNameJoin[{wWork,"ward_report.json"}],wReport,"RawJSON"];Exit[2]);
wCheck[name_,value_]:=(wReport["checks"]=Append[wReport["checks"],<|"name"->name,"passed"->TrueQ[value]|>]);
SetDirectory[wWork];Symbol["FeynArts`Discard"];Get[Environment["HEP_ABISS_PATH"]];
ABISS`SetPath[wWork<>"/"];
ABISS`SetProcess[{FeynArts`F[2,{1}],-FeynArts`F[2,{1}]}->{FeynArts`F[3,{3,1}],-FeynArts`F[3,{3,1}]}];
ABISS`ImportInput[];ABISS`ImportScalarIntegrals["scalar_integrals"];ABISS`ImportExplicitRules[];
wRules=ABISS`Private`userRules;wCases=Get[FileNameJoin[{wWork,"cases.wl"}]];
wTargets=Get[FileNameJoin[{wWork,"generated_targets.m"}]];
If[!ListQ[wRules]||wRules==={},wFail["Actual Ward Kira reduction was not imported."]];
wCheck["actual_nontrivial_Kira_rules",Count[wRules,Rule[l_,r_]/;l=!=r]>0];
wLeft=DeleteDuplicates[First /@ wRules];
wRight=DeleteDuplicates[Cases[Last /@ wRules,Global`userIntegral[__],Infinity]];
wIdentities=Cases[wRules,Rule[l_,r_]/;l===r:>l];
wMasterBasis=Union[Complement[wRight,Complement[wLeft,wIdentities]],wIdentities];
wCheck["every_Ward_and_negative_control_target_covered",Complement[wTargets,Join[wLeft,wMasterBasis]]==={}];
wCheck["actual_reductions_close_on_master_basis",Complement[
 DeleteDuplicates[Cases[wTargets/.wRules,Global`userIntegral[__],Infinity]],wMasterBasis]==={}];
wReports=Table[Module[{id,channels},
 id=c["id"];
 channels=Table[Module[{source,reduced,remaining,dimensionSymbols},
   source=Get[FileNameJoin[{wWork,"kira_input","dim"<>ToString[dd],"Contribution_"<>ToString[id]<>"_1.m"}]];
   reduced=Together[(source/.wRules)/.ABISS`d->dd-2 ABISS`eps];
   remaining=DeleteDuplicates[Cases[reduced,Global`userIntegral[__],Infinity]];
   dimensionSymbols=DeleteDuplicates[Cases[reduced,z_Symbol/;SymbolName[z]==="d",Infinity]];
   Put[reduced,FileNameJoin[{wWork,c["name"]<>"_reduced_dim"<>ToString[dd]<>".m"}]];
   <|"dimension"->dd,"dimension_substitution"->"ABISS`d -> "<>ToString[dd]<>" - 2 ABISS`eps",
    "remaining_dimension_symbols"->(ToString[#,InputForm]& /@ dimensionSymbols),
    "reduced_zero"->TrueQ[reduced===0],"remaining_master_count"->Length[remaining],
    "reduced_expression"->ToString[reduced,InputForm]|>
 ],{dd,{4,6,8}}];
 <|"id"->id,"name"->c["name"],"expected_zero"->c["expected_zero"],"channels"->channels,
   "all_channels_zero"->And@@Lookup[channels,"reduced_zero"]|>
],{c,wCases}];
wCheck["both_on_shell_Ward_projections_reduce_to_exact_zero",And@@Lookup[Take[wReports,2],"all_channels_zero"]];
wCheck["wrong_momentum_rejected_after_actual_reduction",!And@@Lookup[Drop[wReports,2],"all_channels_zero"]];
wCheck["dimension_relation_applied_without_remaining_d",
 And@@Flatten[Table[Lookup[channel,"remaining_dimension_symbols"]==={},
  {case,wReports},{channel,case["channels"]}]]];
wReport["scope"]="Two nontrivial on-shell Ward projections of the actual H6 electromagnetic top QCD vertex; projector completeness not claimed";
wReport["conditions"]={"p3^2=p4^2=mt^2","q=p3+p4","one QCD loop, electromagnetic vector coupling",
 "dimensional regularization; Feynman gluon gauge","electron current excluded","no Ward relation added to substitution rules"};
wReport["reference"]="https://arxiv.org/abs/2304.03719 ; Eq. (1) and Eq. (9), crossed to pair production with p=-p4,p'=p3";
wReport["counterterm_scope"]="For this equal-mass on-shell vector-current test the bare one-loop self-energy difference vanishes between external spinors. Off shell, compare with the self-energy difference rather than demand zero. No counterterm was added to repair a residual.";
wReport["cases"]=wReports;wReport["rule_count"]=Length[wRules];
wReport["passed"]=And@@Lookup[wReport["checks"],"passed"];
Export[FileNameJoin[{wWork,"ward_report.json"}],wReport,"RawJSON"];
Exit[If[TrueQ[wReport["passed"]],0,2]];
