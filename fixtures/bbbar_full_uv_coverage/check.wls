(* Independent UV-only extraction from the actual accepted full EW source.
   Does not read an IR operator or a finite-amplitude acceptance report. *)
$HistoryLength=0;$MaxExtraPrecision=300;fuStart=AbsoluteTime[];
fuRoot=Environment["HEP_AGENT_ROOT"];fuWork=Environment["HEP_PROBE_DIR"];SetDirectory[fuWork];
fuSource=Environment["HEP_FULL_UV_SOURCE"];fuSectors=Environment["HEP_FULL_UV_SECTORS"];
fuCTWork=Environment["HEP_FULL_UV_CT"];
fuProgress[x_]:=(Print["FULL_UV ",x," ",N[AbsoluteTime[]-fuStart]];
 Export["progress.json",<|"stage"->x,"elapsed_seconds"->N[AbsoluteTime[]-fuStart]|>,"RawJSON"]);
Symbol["FeynArts`Discard"];Get[fuRoot<>"/vendor/FeynArts-3.12/FeynArts.m"];
fuFA=Get[fuSource<>"/ew_feynarts.m"];
fuBoxFA=Get[fuSectors<>"/boxes/ew_feynarts.m"];
fuElectronFA=Get[fuSectors<>"/electron_vertex/ew_feynarts.m"];
fuNeutralFA=Get[fuSectors<>"/neutral_selfenergy/ew_feynarts.m"];
fuExtra=Select[fuElectronFA,!FreeQ[#,PropagatorDenominator[_,MH]]&];
fuVectorElectron=Select[fuElectronFA,FreeQ[#,PropagatorDenominator[_,MH]]&];
Get[fuRoot<>"/vendor/FormCalc-9.10/FormCalc.m"];$KeepDir=fuWork;
fuChecks={};fuCheck[n_,v_]:=AppendTo[fuChecks,<|"name"->n,"passed"->TrueQ[v]|>];
fuCheck["actual full EW source has 219 diagrams",Length[fuFA]==219];
fuCheck["actual box source has 9 diagrams",Length[fuBoxFA]==9];
fuCheck["actual electron source partitions into 7 vector and 2 Higgs-exchange diagrams",Length[fuElectronFA]==9&&Length[fuExtra]==2&&Length[fuVectorElectron]==7];
fuCheck["actual neutral source has 123 diagrams",Length[fuNeutralFA]==123];
fuExpand[x_,rules_]:=FixedPoint[(#/.Dispatch[rules])&,x];
fuNativeUV[dir_]:=Module[{a=Get[dir<>"/ew_scalar_formfactors.m"],rules=Get[dir<>"/all_abbreviations.m"]},
 fuExpand[Plus@@UVDivergentPart[a]/.Mat->Identity,rules]];
fuProgress["existing_native_sector_UV"];
fuElectronUV=fuNativeUV[fuSectors<>"/electron_vertex"];
fuBottomUV=fuNativeUV[fuSectors<>"/bottom_vertex"];
fuNeutralUV=fuNativeUV[fuSectors<>"/neutral_selfenergy"];
Put[<|"bottom"->fuBottomUV,"electron"->fuElectronUV,"neutral"->fuNeutralUV|>,"actual_sector_uv.m"];
fuDiagramRows={};fuUVValues=<||>;
Do[
 fuProgress["individual_"<>group];
 fuSubset=If[group=="box",fuBoxFA,fuExtra];
 Do[
  fuOne=Apply[Head[fuSubset],{amp}];
  fuResult=CalcFeynAmp[fuOne,FermionChains->Chiral,FermionOrder->None,Dimension->D,PaVeReduce->True];
  fuRules=Join[Subexpr[],Abbr[]];
  fuUV=fuExpand[Plus@@UVDivergentPart[fuResult]/.Mat->Identity,fuRules];
  fuReduced=Together[fuUV/.U->2MB2-S-T];
  fuID=ToString[amp[[1]],InputForm];fuUVValues[fuID]=fuUV;
  fuCheck[group<>" "<>fuID<>" exact UV part vanishes",TrueQ[fuReduced===0]];
  AppendTo[fuDiagramRows,<|"group"->group,"graph_id"->fuID,
   "UV_zero"->TrueQ[fuReduced===0],"UV_expression"->ToString[fuReduced,InputForm],
   "native_amplitude_is_literal_zero"->TrueQ[Plus@@fuResult===0]|>],
 {amp,List@@fuSubset}],{group,{"box","extra_electron"}}];
Put[fuUVValues,"individual_diagram_uv.m"];
(* Native scalar UV extraction is performed before numerical evaluation or any
   IR operation. All neutral diagrams are off-shell tadpoles/two-point bubbles;
   their isolated UV part is compared to the independently generated parameter CT. *)
fuProgress["neutral_123_plus_parameter_CT"];
fuFixedColour[x_]:=x//.{(h_Symbol[a_,b_]/;MemberQ[{"IndexDelta","SUNT"},SymbolName[Unevaluated[h]]]):>1};
fuBasisRules=Get[Environment["HEP_FULL_UV_BASIS"]];fuBasis=First/@fuBasisRules;fuBasisDefs=Last/@fuBasisRules;
fuProject[x_]:=Module[{v=Expand[fuFixedColour[x]],terms},
 terms=If[Head[v]===Plus,List@@v,{v}];
 Total[Function[term,Module[{chains=Cases[term,_DiracChain,Infinity],b},
 b=Times@@chains;If[MemberQ[fuBasisDefs,b],(term/b)fuBasis[[First@First@Position[fuBasisDefs,b]]],term]]]/@terms]];
fuNeutralProjected=fuProject[fuNeutralUV];
fuCheck["actual neutral UV amplitude projects completely onto the uncontracted basis",FreeQ[fuNeutralProjected,_DiracChain]];
fuMasses={me->510998/1000000000,mm->10566/100000,ml->177686/100000,mt->17269/100,mb->209/50,
 mw->455053379865/5662350161-10973472751 I/10532049050,
 mz->411412685516/4512982949-12685777834 I/10172765829,mh->501/4};
fuAngles={cw->N[mw/mz/.fuMasses,70],sw->N[Sqrt[1-(mw/mz)^2/.fuMasses],70]};
fuPoint={S->6561,T->-956,U->2(209/50)^2-6561+956,
 MB->209/50,MB2->(209/50)^2,
 MW->(mw/.fuMasses),MW2->(mw^2/.fuMasses),MZ->(mz/.fuMasses),MZ2->(mz^2/.fuMasses),
 MH->(mh/.fuMasses),MH2->(mh^2/.fuMasses),MT->(mt/.fuMasses),MT2->(mt^2/.fuMasses),
 ME->(me/.fuMasses),ME2->(me^2/.fuMasses),MM->(mm/.fuMasses),MM2->(mm^2/.fuMasses),ML->(ml/.fuMasses),ML2->(ml^2/.fuMasses),
 CW->(cw/.fuAngles),CW2->(cw^2/.fuAngles),SW->(sw/.fuAngles),SW2->(sw^2/.fuAngles),
 Alfa->1/(4Pi),Alfa2->1/(16Pi^2),Finite->1,Divergence->1,CKM[3,3]->1,CKMC[3,3]->1};
fuCouplings=Get["/home/ziyanghuang/ABISS/Abiss-main/src/models/couplings_BGF.m"];
fuPhysical[x_]:=fuFixedColour[(x/.fuCouplings/.fuAngles/.fuMasses/.fuPoint)/.
 {Den[p_,m_]:>1/(p-m),Den[p_,m_,n_]:>(p-m)^(-n),(h_Symbol[y_]/;SymbolName[Unevaluated[h]]=="IGram"):>1/y}];
fuUVNumeric=N[fuPhysical[fuNeutralProjected],70];
fuCTData=Import[fuCTWork<>"/ct_and_tadpole_formfactors.wxf","WXF"];
fuCTUV=Coefficient[fuCTData["parameter_ct"],ecEta,-1];
fuNeutralRows={};
Do[fuA=Coefficient[fuUVNumeric,b];fuB=Coefficient[fuCTUV,b];fuDelta=N[fuA+fuB,60];
 fuScale=Max[1,Abs[fuA],Abs[fuB]];fuOk=NumericQ[fuDelta]&&TrueQ[Abs[fuDelta]/fuScale<10^-30];
 fuCheck["neutral UV plus parameter CT "<>ToString[b,InputForm],fuOk];
 If[!TrueQ[fuA==0]||!TrueQ[fuB==0],AppendTo[fuNeutralRows,<|"basis"->ToString[b,InputForm],
 "native_UV"->ToString[fuA,InputForm],"parameter_CT_UV"->ToString[fuB,InputForm],
 "residual"->ToString[fuDelta,InputForm],"scaled_error"->ToString[Abs[fuDelta]/fuScale,InputForm],"passed"->fuOk|>]],
{b,fuBasis}];
fuCheck["omitting neutral parameter CT leaves nonzero native UV",AnyTrue[Coefficient[fuUVNumeric,#]&/@fuBasis,NumericQ[#]&&Abs[#]>10^-10&]];
fuProgress["actual_vector_electron_UV"];
fuVectorResult=CalcFeynAmp[fuVectorElectron,FermionChains->Chiral,FermionOrder->None,Dimension->D,PaVeReduce->True];
fuVectorUV=fuExpand[Plus@@UVDivergentPart[fuVectorResult]/.Mat->Identity,Join[Subexpr[],Abbr[]]];
fuElectronResidual=Together[fuElectronUV-fuVectorUV];
fuCheck["actual nine-electron-diagram UV equals actual seven-vector-diagram UV",TrueQ[fuElectronResidual===0]];
fuOldVertex=Get[Environment["HEP_FULL_UV_VERTEX"]<>"/individual_vertex_uv.m"];
fuBottomDifference=Together[fuFixedColour[fuBottomUV-fuOldVertex["bottom"]]];
fuElectronDifference=Together[fuFixedColour[fuVectorUV-fuOldVertex["electron"]]];
fuCheck["actual 22 bottom diagrams have exactly the independently checked field-CT UV",TrueQ[fuBottomDifference===0]];
fuCheck["actual 7 vector electron diagrams have exactly the independently checked field-CT UV",TrueQ[fuElectronDifference===0]];
Put[<|"neutral_native_UV"->fuNeutralUV,"neutral_projected_UV"->fuNeutralProjected,
 "neutral_UV_numeric"->fuUVNumeric,"parameter_CT_UV"->fuCTUV,
 "electron_9_minus_7_UV"->fuElectronResidual,"bottom_source_UV_difference"->fuBottomDifference,
 "electron_source_UV_difference"->fuElectronDifference|>,"uv_coverage_evidence.m"];
Export["uv_coverage_evidence.wxf",<|"neutral_UV_numeric"->fuUVNumeric,"parameter_CT_UV"->fuCTUV|>,"WXF"];
Export["uv_coverage_report.json",<|"passed"->And@@Lookup[fuChecks,"passed"],"checks"->fuChecks,
 "scope"->"Actual 163 non-tadpole EW diagrams: nine box UV zeros, two extra electron UV zeros, vector-current UV source identity, and 123 neutral diagrams plus parameter CT",
 "source_graph_count"->Length[fuFA],"non_tadpole_graph_count"->22+Length[fuElectronFA]+Length[fuBoxFA]+Length[fuNeutralFA],
 "individual_diagrams"->fuDiagramRows,"neutral_uncontracted_comparison"->fuNeutralRows,
 "symbolic_kinematic_constraint"->"S+T+U=2 MB^2 for massless incoming e-/e+ and on-shell outgoing b/bbar",
 "electron_9_minus_7_UV"->ToString[fuElectronResidual,InputForm],
 "bottom_source_UV_difference"->ToString[fuBottomDifference,InputForm],
 "electron_source_UV_difference"->ToString[fuElectronDifference,InputForm],
 "IR_operator_used"->False,"elapsed_seconds"->N[AbsoluteTime[]-fuStart],
 "limitations"->{"Box and extra-electron zero statements are exact native UV extraction, not power counting.",
 "Neutral bare UV is extracted symbolically before its reference-point uncontracted comparison; the numerical mass/charge parameter CT UV coefficients come from the separately checked parameter-variation adapter.",
 "The original 56 zero-momentum insertions belong to the independent completed PRTS cancellation ledger and are not counted twice.",
 "This is quantum xi=1 and the accepted massless-open-electron approximation; it is not a gauge-parameter or arbitrary-kinematics scan."}|>,"RawJSON"];
Exit[If[And@@Lookup[fuChecks,"passed"],0,2]];
