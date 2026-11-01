$HistoryLength=0;
olWork=Environment["HEP_PROBE_DIR"];
olAbiss=Environment["HEP_ABISS_PATH"];
olReport=<|"passed"->False,"scope"->"Native Kira reduction import of the ABISS-generated photon ttbar QCD vertex graph", "checks"->{}|>;
olFail[msg_]:=(olReport["error"]=msg;Export[FileNameJoin[{olWork,"reduction_report.json"}],olReport,"RawJSON"];Exit[2]);
olCheck[name_,value_]:=(olReport["checks"]=Append[olReport["checks"],<|"name"->name,"passed"->TrueQ[value]|>]);
olOption[function_,name_]:=First@Cases[Options[function],Rule[key_,_]/;SymbolName[key]==name:>key];
SetDirectory[olWork];
Symbol["FeynArts`Discard"];
Get[olAbiss];
ABISS`SetPath[olWork<>"/"];
ABISS`SetProcess[{FeynArts`F[2,{1}],-FeynArts`F[2,{1}]} ->
  {FeynArts`F[3,{3,1}],-FeynArts`F[3,{3,1}]}];
ABISS`ImportInput[];
ABISS`ImportScalarIntegrals["scalar_integrals"];
olFiles=FileNames[FileNameJoin[{olWork,"kira_run","*","results","*","kira_myintegrals.m"}]];
If[Length[olFiles]!=1,olFail["Expected one actual Kira Mathematica export."]];
olRawRules=Flatten[Get /@ olFiles];
If[!ListQ[olRawRules] || olRawRules==={},olFail["Kira export is empty or invalid."]];
ABISS`ImportExplicitRules[];
olRules=ABISS`Private`userRules;
olTargets=Get[FileNameJoin[{olWork,"generated_targets.m"}]];
If[!ListQ[olRules] || olRules==={},olFail["ABISS did not import the actual Kira rules."]];
olLeft=DeleteDuplicates[First /@ olRules];
olRight=DeleteDuplicates[Cases[Last /@ olRules,Global`userIntegral[__],Infinity]];
olIdentityMasters=Cases[olRules,Rule[l_,r_]/;l===r:>l];
olMasterOnly=Union[Complement[olRight,Complement[olLeft,olIdentityMasters]],olIdentityMasters];
olCheck["kira_nontrivial_reduction_rules",Length[olRules]>0 &&
  Count[olRules,Rule[l_,r_]/;l=!=r]>0];
olCheck["every_generated_target_has_rule_or_is_exported_master",
  Complement[olTargets,Join[olLeft,olMasterOnly]]==={}];
olReducedTargets=olTargets/.olRules;
olRemaining=DeleteDuplicates[Cases[olReducedTargets,Global`userIntegral[__],Infinity]];
olCheck["reduced_targets_close_on_exported_master_basis",Complement[olRemaining,olMasterOnly]==={}];
olCheck["master_basis_smaller_than_original_targets",Length[olRemaining]<Length[olTargets]];
(* ApplyRules is the generic-mass helper in this installed ABISS version.
   ImportExplicitRules produces actual {mt} rules, so use the native
   SaveResult ExplicitMasses branch, as the old coefficient-export script does. *)
ABISS`SaveResult[1,1,olOption[ABISS`SaveResult,"ExplicitMasses"]->True];
olChannelReports=Table[Module[{source,reduced,masters,coefficients,basis,coefficientFile,basisFile,residual},
  source=Get[FileNameJoin[{olWork,"kira_input","dim"<>ToString[dimension],"Contribution_1_1.m"}]];
  coefficientFile=FileNameJoin[{olWork,"coefficients","dim"<>ToString[dimension],"Coefficients_1_1.m"}];
  basisFile=FileNameJoin[{olWork,"coefficients","dim"<>ToString[dimension],"Masters.m"}];
  If[!FileExistsQ[coefficientFile] || !FileExistsQ[basisFile],olFail["Native explicit-mass coefficient export is missing."]];
  coefficients=Get[coefficientFile];basis=Get[basisFile];
  If[!ListQ[coefficients] || !ListQ[basis] || Length[coefficients]!=Length[basis],
    olFail["Native coefficient and master vectors have incompatible dimensions."]];
  reduced=coefficients.basis;
  residual=Together[reduced-(source/.olRules)];
  olCheck["dim"<>ToString[dimension]<>"_native_coefficients_match_actual_rules",residual===0];
  Put[reduced,FileNameJoin[{olWork,"reduced_dim"<>ToString[dimension]<>".m"}]];
  masters=DeleteDuplicates[Cases[reduced,Global`userIntegral[__],Infinity]];
  olCheck["dim"<>ToString[dimension]<>"_native_import_closure",Complement[masters,olMasterOnly]==={}];
  <|"dimension"->dimension,"master_count"->Length[masters],"zero"->TrueQ[reduced===0],
    "coefficient_export_exact_residual"->ToString[residual,InputForm]|>
],{dimension,{4,6,8}}];
olReport["rule_files"]=olFiles;
olReport["rule_count"]=Length[olRules];
olReport["target_count"]=Length[olTargets];
olReport["master_count"]=Length[olRemaining];
olReport["master_integrals"]=ToString[#,InputForm]& /@ olRemaining;
olReport["channels"]=olChannelReports;
olReport["native_coefficient_interface"]="ImportExplicitRules followed by SaveResult with ExplicitMasses=True";
olReport["dimension_convention"]="Kira relations retain generic d; evaluate d=4-2 eps, 6-2 eps or 8-2 eps only when evaluating the corresponding dimensional channel.";
olReport["limitations"]={"Reduction closure and ABISS exponent/propagator roundtrip are integration checks, not an independent proof of every Kira IBP identity.",
  "One unrenormalized vertex graph only; no full amplitude or physical observable validation."};
olReport["passed"]=And@@Lookup[olReport["checks"],"passed"];
Export[FileNameJoin[{olWork,"reduction_report.json"}],olReport,"RawJSON"];
If[TrueQ[olReport["passed"]],Print["ONE_LOOP_REDUCTION_PASS"];Exit[0],Exit[2]];
