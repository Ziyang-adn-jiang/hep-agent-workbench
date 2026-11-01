(* Read-only checks of archived grouping and a direct original-NLO self-energy comparison. *)
ClearAll["Global`*"];$HistoryLength=0;
cvWork=Environment["HEP_BBBAR_COVERAGE_WORK"];SetDirectory[cvWork];cvStart=AbsoluteTime[];
cvRoot="/mnt/WG1/j.fagnoni/EW_QCD_BFM_WORK";
cvFact=cvRoot<>"/NNLO/factorizable/se1L+vtx1L_vtx1LCT/VV+eeV_bb1LCT";
cvMIRoot="/mnt/WG1/j.fagnoni/AMFlow/NNLO/factorizable/se1L+vtx1L_vtx1LCT/VV+eeV_bb1LCT";
cvFreshDir=Environment["HEP_BBBAR_FRESH_SE"];
cvReport=<|"passed"->False,"scope"->"Archive grouping identities and direct original-NLO versus fresh self-energy; not graph-completeness proof","checks"->{},"comparisons"->{},"component_symbols"-><||>|>;
cvRead[rel_]:=Get[cvRoot<>"/"<>rel];cvText[x_]:=ToString[N[x,40],InputForm];
cvCheck[n_,p_,details_:<||>]:=(AppendTo[cvReport["checks"],Join[<|"name"->n,"passed"->TrueQ[p]|>,details]];Export["coverage_check.json",cvReport,"RawJSON"]);
cvIdentity[n_,expr_]:=Module[{r,keys,coeffs},Print[n];
 r=TimeConstrained[keys=DeleteDuplicates[Cases[expr,_userIntegral,Infinity]];
  coeffs=Join[Coefficient[expr,#]&/@keys,{expr/.Thread[keys->0]}];
  And@@(TrueQ[Together[#]===0]&/@coeffs),25,$Aborted];
 cvCheck[n,TrueQ[r],<|"timed_out"->TrueQ[r===$Aborted]|>];
 If[!TrueQ[r],Put[expr,"residual_"<>ToString[Length[cvReport["checks"]]]<>".m"]]];
(* Equal-mass tadpoles in the two slot positions differ only by a loop translation. *)
cvTadpoleAlias={userIntegral[box$A1$6,{mass_},0,0,1,0]:>userIntegral[box$A1$6,{mass},0,1,0,0]};
cvReport["exact_integral_alias"]="A1$6 masses {0,m,m,0}: tadpole slot3 -> slot2 by loop translation";
Do[
 cvSuffix="/result_dim"<>ToString[dim]<>".m";
 cvIdentity["AA_ZA equals AA plus ZA at actual mu=1 D"<>ToString[dim],
  (cvRead["NLO/box/box1L/AA_ZA"<>cvSuffix]-Total[cvRead["NLO/box/box1L/"<>#<>cvSuffix]&/@{"AA","ZA"}])/.\[Mu]->1];
 cvIdentity["bbV+S equals bbA bbZ bbW bbNS bbCS D"<>ToString[dim],
  cvRead["NLO/vtx/vtx1L/bbV+S"<>cvSuffix]-Total[cvRead["NLO/vtx/vtx1L/"<>#<>cvSuffix]&/@{"bbA","bbZ","bbW","bbNS","bbCS"}]],
{dim,{4,6}}];
cvBorn=cvRead["born/result_dim4.m"];
Do[{name,folder,type,gen}=row;cvIdentity["Unit "<>name<>" chiral field CT equals Born",
 (cvRead["NLO/vtx/vtx1LCT/"<>folder<>"/result_dim4.m"]/.{dZfL1[type,gen,gen]->1,dZfR1[type,gen,gen]->1})-cvBorn],
 {row,{{"bottom","bb1LCT",4,3},{"electron","ee1LCT",2,1}}}];
cvIdentity["Combined neutral plus electron CT equals separate sources",
 cvRead["NLO/combinations/se+vtx/se1LCT+vtx1LCT/VV1LCT+ee1LCT/result_dim4.m"]-
 cvRead["NLO/se/se1LCT/VV1LCT/result_dim4.m"]-cvRead["NLO/vtx/vtx1LCT/ee1LCT/result_dim4.m"]];
cvOtherCT={dMWsq1->0,dMZsq1->0,dMf1[4,3]->0,dSWsq1->0,dZH1->0,dZe1->0};
Do[
 cvSuffix="/result_dim"<>ToString[dim]<>".m";
 cvExpr=Get[cvFact<>"/"<>If[group=="VVeL","VVeL_bb1LCT","VVnoeL+eeV_bb1LCT"]<>cvSuffix]/.cvOtherCT;
 cvUnit=Total[Coefficient[cvExpr,#]&/@{dZfL1[4,3,3],dZfR1[4,3,3]}];
 cvOriginal=cvRead["NLO/se/se1L/VV/"<>group<>cvSuffix]+If[group=="VVnoeL",cvRead["NLO/vtx/vtx1L/eeV"<>cvSuffix],0];
 cvIdentity["Original NLO versus factored unit-field lineage "<>group<>" D"<>ToString[dim],(cvUnit-cvOriginal)/.cvTadpoleAlias],
{dim,{4,6}},{group,{"VVeL","VVnoeL"}}];
cvMasses={me->510998/1000000000,mm->10566/100000,ml->177686/100000,mt->17269/100,mb->418/100,
 mw->455053379865/5662350161-10973472751 I/10532049050,mwC->455053379865/5662350161+10973472751 I/10532049050,
 mz->411412685516/4512982949-12685777834 I/10172765829,mzC->411412685516/4512982949+12685777834 I/10172765829,mh->501/4};
cvCW=cw->N[mw/mz/.cvMasses,80];cvSW=sw->N[Sqrt[1-cw^2]/.cvCW,80];
cvAngles={cvCW,cvSW,cwC->Conjugate[cw/.cvCW],swC->Conjugate[sw/.cvSW]};
cvCouplings=Get["/home/ziyanghuang/ABISS/Abiss-main/src/models/couplings_BGF.m"];
cvNumeric[x_]:=N[x/.{IndexDelta[o1,o2]->1,SUNT[o1,o2]->1,CKM[3,3]->1,CKMC[3,3]->1}/.cvCouplings/.cvAngles/.cvMasses/.{s->6561,t->-956,\[Mu]->1},70];
cvParts=<||>;
Do[
 cvFile=cvRoot<>"/NLO/se/se1L/VV/"<>group<>"/result_dim"<>ToString[dim]<>".m";
 cvMIFile=cvMIRoot<>"/"<>If[group=="VVeL","VVeL_bb1LCT","VVnoeL+eeV_bb1LCT"]<>"/s_6561_t_minus_956/"<>If[dim==4,"masters","masters_dim6"]<>"/MIs_rep.m";
 cvMapped=(Get[cvFile]/.cvTadpoleAlias)/.(Get[cvMIFile]/.cvTadpoleAlias);
 cvCheck["Direct original NLO MI coverage "<>group<>" D"<>ToString[dim],FreeQ[cvMapped,_userIntegral]];
 If[!FreeQ[cvMapped,_userIntegral],cvReport["unresolved_masters"]=ToString[DeleteDuplicates[Cases[cvMapped,_userIntegral,Infinity]],InputForm];
  Export["coverage_check.json",cvReport,"RawJSON"];Print["Missing masters"];Exit[2]];
 cvValue=Normal[Series[Coefficient[cvNumeric[cvMapped],EL,6],{\[Epsilon],0,0}]];
 cvParts[group<>"_D"<>ToString[dim]]=cvValue,
{dim,{4,6}},{group,{"VVeL","VVnoeL"}}];
cvOriginalTotal=Total[Values[cvParts]];
cvFresh=Get[cvFreshDir<>"/selfenergy_series.m"]/.eps->\[Epsilon];
Do[
 cvLeft=Coefficient[cvOriginalTotal,\[Epsilon],power];cvRight=Coefficient[cvFresh,\[Epsilon],power];
 cvDelta=N[cvLeft-cvRight,70];cvError=Abs[cvDelta]/Max[1,Abs[cvLeft],Abs[cvRight]];
 cvOK=NumericQ[cvError]&&TrueQ[cvError<10^-30];
 cvCheck["Direct original NLO versus fresh SE eps"<>ToString[power],cvOK];
 AppendTo[cvReport["comparisons"],<|"epsilon_power"->power,"original"->cvText[cvLeft],"fresh"->cvText[cvRight],
 "difference"->cvText[cvDelta],"scaled_error"->cvText[cvError],"threshold"->"1e-30","passed"->cvOK|>],
{power,{-1,0}}];
cvReport["native_original_selfenergy_parts"]=AssociationMap[cvText[cvParts[#]]&,Keys[cvParts]];
cvCT=Get["/mnt/WG1/j.fagnoni/OS_CT_reps/1LCT_BFM/EW+QCD/1LCT_EW+QCD.m"];
cvReport["ct_library_keys"]=ToString[#,InputForm]&/@(First/@cvCT);
cvReport["ct_library_explicit_uv_ir_tags"]=False;
cvReport["passed"]=And@@Lookup[cvReport["checks"],"passed"];
cvReport["elapsed_seconds"]=AbsoluteTime[]-cvStart;
Put[<|"DirectOriginalSelfEnergy"->cvOriginalTotal,"Parts"->cvParts|>,"direct_original_selfenergy.m"];
Export["coverage_check.json",cvReport,"RawJSON"];
Exit[If[TrueQ[cvReport["passed"]],0,1]];
