(* Exact external-state Gram projection only; no loop algebra is changed. *)
$HistoryLength=0;egStart=AbsoluteTime[];egRoot=Environment["HEP_AGENT_ROOT"];egWork=Environment["HEP_PROBE_DIR"];SetDirectory[egWork];
Symbol["FeynArts`Discard"];Get[egRoot<>"/vendor/FeynArts-3.12/FeynArts.m"];Get[egRoot<>"/vendor/FormCalc-9.10/FormCalc.m"];
egFA=Get[Environment["HEP_EW_SCALAR_SOURCE"]<>"/ew_feynarts.m"];DeclareProcess[egFA];
egEW=Get[Environment["HEP_EW_BASIS_SOURCE"]<>"/spinor_basis.m"];
egQ=Get[Environment["HEP_QCD_BASIS_SOURCE"]<>"/spinor_basis.m"];
egOriginal=Join[MapIndexed[(ToExpression["EGQ"<>ToString[First[#2]]]->Last[#1])&,egQ],
 MapIndexed[(ToExpression["EGE"<>ToString[First[#2]]]->Last[#1])&,egEW]];
egUnique=DeleteDuplicatesBy[egOriginal,Last];
egAliases=Map[Function[r,First[r]->First[SelectFirst[egUnique,Last[#]===Last[r]&]]],egOriginal];
RegisterAbbr[egUnique];Hel[_]=0;
egAll=Total[Mat/@(First/@egUnique)];
Print["EXACT_GRAM unique=",Length[egUnique]];
egTrace=HelicityME[egAll,egAll,TreeSquare->True,LoopSquare->True,Dimension->4];
Put[egTrace,"full_gram_traces.m"];
egPoint={S->6561,T->-956,U->2(209/50)^2-6561+956,MB->209/50,MB2->(209/50)^2};
egValues=(First[#]->Together[4(Last[#]//.Join[Abbr[],Subexpr[]])/.egPoint])&/@egTrace;
egInner[a_,b_]:=Together[(Mat[a/.egAliases,b/.egAliases]/.egValues)];
egQs=Take[First/@egOriginal,8];egEs=Drop[First/@egOriginal,8];
egG=Table[egInner[a,b],{a,egQs},{b,egQs}];
egRank=MatrixRank[egG];egRREF=RowReduce[egG];
egPivot=DeleteCases[Map[Function[row,With[{p=FirstPosition[row,x_/;!TrueQ[x==0],Missing["NotFound"],{1},Heads->False]},If[MissingQ[p],Nothing,First[p]]]],egRREF],Nothing];
Print["EXACT_GRAM rank=",egRank," selected=",egPivot];
egBase=egQs[[egPivot]];egSmall=egG[[egPivot,egPivot]];
egCross=Table[egInner[a,b],{a,egEs},{b,egBase}];
egMap=Together[egCross.Inverse[egSmall]];
egNorm=Table[egInner[e,e],{e,egEs}];
egResidual=MapThread[Together[#1-#2.Conjugate[#3]]&,{egNorm,egMap,egCross}];
egBornG=Take[egG,4,4];
(* This reduced check deliberately omits the scalar/Pauli directions. *)
egBornCross=Table[egInner[a,b],{a,egEs},{b,Take[egQs,4]}];
egBornResidual=MapThread[Together[#1-#2.Inverse[egBornG].Conjugate[#2]]&,{egNorm,egBornCross}];
egChecks={<|"name"->"actual input dimensions 48 EW and 8 QCD candidates","passed"->Length[egEW]==48&&Length[egQ]==8|>,
 <|"name"->"Gram entries exact numeric without machine reals","passed"->AllTrue[Flatten[egG],NumberQ]&&FreeQ[egG,_Real]|>,
 <|"name"->"Gram Hermitian","passed"->Together[egG-ConjugateTranspose[egG]]===ConstantArray[0,{8,8}]|>,
 <|"name"->"nonredundant Gram block has recorded rank","passed"->Length[egPivot]==egRank&&Det[egSmall]=!=0|>,
 <|"name"->"all 48 physical self-norm projection residuals exactly zero","passed"->egResidual===ConstantArray[0,48]|>,
 <|"name"->"negative control omitting scalar directions has nonzero residual","passed"->AnyTrue[egBornResidual,!TrueQ[#==0]&]|>};
egComplex[x_]:=<|"real"->ToString[N[Re[x],70],InputForm],"imaginary"->ToString[N[Im[x],70],InputForm]|>;
Put[<|"gram"->egG,"rank"->egRank,"selected_indices"->egPivot,"map"->egMap,"self_norm_residuals"->egResidual,"drop_scalar_residuals"->egBornResidual|>,"exact_projection.m"];
Export["projection.json",<|"passed"->And@@Lookup[egChecks,"passed"],"checks"->egChecks,"rank"->egRank,"selected_indices"->egPivot,
 "mapping"->Map[egComplex,egMap,{2}],"drop_scalar_nonzero_count"->Count[egBornResidual,x_/;!TrueQ[x==0]],
 "scope"->"Exact 4D external-state Dirac-trace Gram projection at s6561,t-956,mb4.18; no change to D-dimensional loop computation",
 "trace_count"->Length[egTrace],"elapsed_seconds"->N[AbsoluteTime[]-egStart]|>,"RawJSON"];
Exit[If[And@@Lookup[egChecks,"passed"],0,2]];
