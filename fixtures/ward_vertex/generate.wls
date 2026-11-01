(* Extract the actual generated top chain, not a separately invented vertex. *)
$HistoryLength=0;
wWork=Environment["HEP_PROBE_DIR"];
wSource=Environment["HEP_WARD_H6_GENERATED"];
wReport=<|"passed"->False,"checks"->{}|>;
wFail[msg_]:=(wReport["error"]=msg;Export[FileNameJoin[{wWork,"generation_report.json"}],wReport,"RawJSON"];Exit[2]);
wCheck[name_,x_]:=(wReport["checks"]=Append[wReport["checks"],<|"name"->name,"passed"->TrueQ[x]|>]);
wOption[function_,name_]:=First@Cases[Options[function],Rule[key_,_]/;SymbolName[key]==name:>key];
wHeadName[x_,name_]:=!AtomQ[x] && Head[Head[x]]===Symbol && SymbolName[Head[x]]===name;
SetDirectory[wWork];Symbol["FeynArts`Discard"];Get[Environment["HEP_ABISS_PATH"]];
ABISS`SetPath[wWork<>"/"];
ABISS`SetProcess[{FeynArts`F[2,{1}],-FeynArts`F[2,{1}]}->{FeynArts`F[3,{3,1}],-FeynArts`F[3,{3,1}]}];
ABISS`ImportInput[];
ABISS`SetZeroMassParticles[{Global`me->0}];
wObject=Get[FileNameJoin[{wSource,"loop_feynarts.m"}]];
wAmplitudes=ABISS`ExtractAmplitude[wObject];
If[Length[wAmplitudes]=!=1,wFail["Expected exactly the accepted H6 graph."]];
wAmplitude=First[wAmplitudes];
wChains=Cases[wAmplitude,x_/;wHeadName[x,"FermionChain"],Infinity];
wTopChains=Select[wChains,!FreeQ[#,FeynArts`FourMomentum[FeynArts`Outgoing,1]]&];
If[Length[wTopChains]=!=1,wFail["Could not identify a unique outgoing top current."]];
wTop=First[wTopChains];wParts=List@@wTop;
wCheck["actual_graph_has_two_chains_and_nonzero_top_current",Length[wChains]===2 && wTop=!=0 && Length[wParts]===7];
wPhotonMatrices=DeleteDuplicates[Cases[wTop,x_/;wHeadName[x,"DiracMatrix"] &&
  Length[x]===1 && Length[First[x]]===2 && Last[First[x]]===2,Infinity]];
wGluonMatrices=Table[DeleteDuplicates[Cases[wTop,x_/;wHeadName[x,"DiracMatrix"] &&
  Length[x]===1 && Length[First[x]]===2 && Last[First[x]]===n,Infinity]],{n,{3,4}}];
If[Length[wPhotonMatrices]=!=1 || (Length /@ wGluonMatrices)=!={1,1},
 wFail["The saved graph does not have the expected photon and two gluon gamma vertices."]];
wPhoton=First[wPhotonMatrices];
wIndex3=First[First[wGluonMatrices[[1]]]];wIndex4=First[First[wGluonMatrices[[2]]]];
wSlashes=Cases[wTop,x_/;wHeadName[x,"DiracSlash"],Infinity];
If[wSlashes==={},wFail["The actual internal numerator slashes were not found."]];
wSlashHead=Head[First[wSlashes]];wNC=Head[First[wParts]];
wMomentumRules={FeynArts`FourMomentum[FeynArts`Incoming,1]->p1,
 FeynArts`FourMomentum[FeynArts`Incoming,2]->p2,
 FeynArts`FourMomentum[FeynArts`Outgoing,1]->p3,
 FeynArts`FourMomentum[FeynArts`Outgoing,2]->p4,
 FeynArts`FourMomentum[FeynArts`Internal,1]->q1,Global`MT->mt};
wDenominators=Cases[wAmplitude,x_/;wHeadName[x,"FeynAmpDenominator"],Infinity];
If[Length[wDenominators]=!=1 || Length[First[wDenominators]]=!=3,
 wFail["Expected exactly the three actual loop propagators."]];
wPropagators=ABISS`PropList@@(List@@First[wDenominators]/.
 (x_/;wHeadName[x,"PropagatorDenominator"]):>Global`KiraPropagator[First[x],Last[x]])/.wMomentumRules;
Put[<|"source"->FileNameJoin[{wSource,"loop_feynarts.m"}],"top_chain"->wTop,
 "photon_matrix"->wPhoton,"actual_loop_denominators"->First[wDenominators]|>,
 FileNameJoin[{wWork,"extracted_current.wl"}]];
wReport["extraction"]=<|"source"->FileNameJoin[{wSource,"loop_feynarts.m"}],
 "chain_count"->Length[wChains],"top_chain_length"->Length[wParts],
 "electron_current_used"->False,"photon_index"->ToString[First[wPhoton],InputForm],
 "loop_propagator_count"->Length[First[wDenominators]]|>;

(* Retain actual color factors, evaluate their finite sums explicitly. *)
wGenerators={{{0,1,0},{1,0,0},{0,0,0}},{{0,-I,0},{I,0,0},{0,0,0}},
 {{1,0,0},{0,-1,0},{0,0,0}},{{0,0,1},{0,0,0},{1,0,0}},
 {{0,0,-I},{0,0,0},{I,0,0}},{{0,0,0},{0,0,1},{0,1,0}},
 {{0,0,0},{0,0,-I},{0,I,0}},DiagonalMatrix[{1,1,-2}]/Sqrt[3]}/2;
wIndices=DeleteDuplicates[Cases[wTop,x_/;wHeadName[x,"Index"] &&
 Length[x]===2 && Last[x]===5,Infinity]];
wColorIndex=Select[wIndices,SymbolName[First[#]]==="Colour"&];
wGluonIndex=Select[wIndices,SymbolName[First[#]]==="Gluon"&];
If[Length[wColorIndex]=!=1 || Length[wGluonIndex]=!=1,wFail["Ambiguous original internal color indices."]];
wColorSum[expr_]:=Total[Flatten[Table[expr/.{First[wColorIndex]->c,First[wGluonIndex]->a}/.
 (h_[i_Integer,j_Integer,k_Integer]/;SymbolName[h]==="SUNT"):>wGenerators[[i,j,k]],{a,8},{c,3}]]];
wCases={
 <|"id"->1,"name"->"correct_scalar","q"->p3+p4,"projector"->1,"expected_zero"->True|>,
 <|"id"->2,"name"->"correct_slash_p1","q"->p3+p4,"projector"->wSlashHead[p1],"expected_zero"->True|>,
 <|"id"->3,"name"->"wrong_scalar","q"->p3-p4,"projector"->1,"expected_zero"->False|>,
 <|"id"->4,"name"->"wrong_slash_p1","q"->p3-p4,"projector"->wSlashHead[p1],"expected_zero"->False|>};
CreateDirectory[FileNameJoin[{wWork,"interferences","dim4"}],CreateIntermediateDirectories->True];
wCaseReports={};
Do[Module[{interior,trace,projected,integrand,channels},
 Print["WARD_PROJECT ",c["name"]];
 interior=wParts[[2;;-2]]/.wPhoton->wSlashHead[c["q"]];
 (* The original Feynman-gauge gluon metric contracts indices 3 and 4. *)
 interior=interior/.wIndex4->wIndex3/.wMomentumRules;
 trace=FeynArts`MatrixTrace[wNC[wSlashHead[p3]+mt],Sequence@@interior,
   wNC[wSlashHead[p4]-mt],wNC[c["projector"]]];
 (* Installed ComputeTrace finds MatrixTrace with Cases[...,Infinity], which
    excludes level 0. A scalar wrapper makes the actual trace a subexpression;
    it is removed algebraically afterwards, without changing its numerator. *)
 projected=ABISS`ComputeTrace[wTraceMarker trace]/wTraceMarker;
 projected=wColorSum[projected]/.{Global`EL->1,Global`GS->1,Global`gAu->1};
 projected=Expand[projected]/.ABISS`Private`momentumLaw/.ABISS`Private`userMandelstam/.
   ABISS`Private`userKinematics;
 Put[<|"trace_before_evaluation"->trace,"projected_before_validation"->projected|>,
   FileNameJoin[{wWork,c["name"]<>"_trace_diagnostic.wl"}]];
 If[!FreeQ[projected,x_/;wHeadName[x,"FermionChain"] || wHeadName[x,"MatrixTrace"] ||
    wHeadName[x,"DiracSlash"] || wHeadName[x,"DiracMatrix"] || wHeadName[x,"SUNT"] ||
    wHeadName[x,"NonCommutative"] || wHeadName[x,"GTr"] || wHeadName[x,"InactiveGTr"]],
    wFail["Unresolved Dirac/color algebra in "<>c["name"]]];
 integrand=Collect[wPropagators Expand[projected]/.ABISS`Private`toSPList,ABISS`PropList[__],
   Collect[#,ABISS`SPList[__],Together]&];
 Put[<|"trace_before_evaluation"->trace,"projected_numerator"->projected,"integrand"->integrand|>,
   FileNameJoin[{wWork,c["name"]<>"_unintegrated.wl"}]];
 Put[integrand,FileNameJoin[{wWork,"interferences","dim4","Contribution_"<>ToString[c["id"]]<>"_1.m"}]];
 AppendTo[wCaseReports,<|"id"->c["id"],"name"->c["name"],"expected_zero"->c["expected_zero"],
  "unintegrated_nonzero"->TrueQ[integrand=!=0],"projector"->ToString[c["projector"],InputForm],
  "contraction_momentum"->ToString[c["q"],InputForm]|>];
 ABISS`ComputeDimRemAndSave[c["id"],1,wOption[ABISS`ComputeDimRemAndSave,"Overwrite"]->True];
 ABISS`ShiftAndSave[c["id"],1,wOption[ABISS`ShiftAndSave,"Overwrite"]->True];
 ABISS`GenerateAndSaveKiraInput[c["id"],1];
],{c,wCases}];
wCheck["both_correct_projections_nonzero_before_integration",And@@Lookup[Take[wCaseReports,2],"unintegrated_nonzero"]];
wCheck["wrong_momentum_controls_nonzero_before_integration",Or@@Lookup[Drop[wCaseReports,2],"unintegrated_nonzero"]];
wTargets=DeleteDuplicates[Flatten[Table[Cases[
 Get[FileNameJoin[{wWork,"kira_input","dim"<>ToString[dd],"Contribution_"<>ToString[i]<>"_1.m"}]],
 Global`userIntegral[__],Infinity],{i,4},{dd,{4,6,8}}]]];
wCheck["actual_Ward_integrals_exported",Length[wTargets]>0];
Put[wTargets,FileNameJoin[{wWork,"generated_targets.m"}]];
Put[wCaseReports,FileNameJoin[{wWork,"cases.wl"}]];
ABISS`SaveScalarIntegrals["scalar_integrals"];
Block[{$Context="Global`",$ContextPath={"Global`","ABISS`","System`"}},
 ABISS`GenerateKiraRun[wOption[ABISS`GenerateKiraRun,"ExplicitMasses"]->True]];
wFolders=Select[FileNames["*",FileNameJoin[{wWork,"kira_run"}]],DirectoryQ[#]&&FileNameTake[#]!="master_integrals"&];
wReport["cases"]=wCaseReports;wReport["target_count"]=Length[wTargets];wReport["kira_work_directories"]=wFolders;
wReport["passed"]=And@@Lookup[wReport["checks"],"passed"];
Export[FileNameJoin[{wWork,"generation_report.json"}],wReport,"RawJSON"];
Exit[If[TrueQ[wReport["passed"]],0,2]];
