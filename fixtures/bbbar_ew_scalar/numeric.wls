(* Original native master data + exact Kira/analytic reductions. No zero fill. *)
$HistoryLength=0;$MaxExtraPrecision=300;enStart=AbsoluteTime[];enRoot=Environment["HEP_AGENT_ROOT"];
enWork=Environment["HEP_PROBE_DIR"];SetDirectory[enWork];
enInput[name_,fallback_]:=With[{v=Environment[name]},If[StringQ[v]&&StringLength[v]>0,v,fallback]];
enProgress[x_]:=(Print["EW_NUMERIC ",x," ",N[AbsoluteTime[]-enStart]];
 Export["progress.json",<|"stage"->x,"elapsed_seconds"->N[AbsoluteTime[]-enStart]|>,"RawJSON"]);
Symbol["FeynArts`Discard"];Get[enRoot<>"/vendor/FeynArts-3.12/FeynArts.m"];
Get[enRoot<>"/vendor/FormCalc-9.10/FormCalc.m"];
enSource=enRoot<>"/experiments/bbbar_v1_20261031/ew_scalar_b/work/";
If[StringQ[Environment["HEP_EW_SOURCE"]]&&DirectoryQ[Environment["HEP_EW_SOURCE"]],enSource=Environment["HEP_EW_SOURCE"]<>"/"];
enInventory=Import[enInput["HEP_EW_INVENTORY",enRoot<>"/experiments/bbbar_v1_20261031/ew_scalar_c/work/scalar_report.json"],"RawJSON"];
enAmp=Get[enSource<>"ew_scalar_formfactors.m"];enAbbr=Get[enSource<>"all_abbreviations.m"];
enFixedColour[x_]:=x//.{(h_Symbol[a_,b_]/;MemberQ[{"IndexDelta","SUNT"},SymbolName[Unevaluated[h]]]):>1};
enMat=DeleteDuplicates[Cases[enAmp,_Mat,Infinity]];
enDefs=enFixedColour[(enMat/.Mat->Identity)//.enAbbr];
enFullBasis=If[Environment["HEP_EW_DERIVE_BASIS"]==="1",
 MapIndexed[ToExpression["ewB"<>ToString[First[#2]]]->#1&,DeleteDuplicates[enDefs]],
 Get[enInput["HEP_EW_BASIS",enRoot<>"/experiments/bbbar_v1_20261031/ew_numeric_c/work/spinor_basis.m"]]];
enNewDefs=Complement[DeleteDuplicates[enDefs],Last/@enFullBasis];
enUnique=Join[Last/@enFullBasis,enNewDefs];
enBasis=Table[ToExpression["ewB"<>ToString[i]],{i,Length[enUnique]}];
enMatRules=Thread[enMat->(enBasis[[First@First@Position[enUnique,#]]]&/@enDefs)];
enExpr=Plus@@enAmp/.enMatRules;
Put[Thread[enBasis->enUnique],"spinor_basis.m"];
enChainJSON[c_]:=Module[{a=List@@c},<|"left_leg"->a[[1,1,1]],"right_leg"->a[[-1,1,1]],
 "projector_code"->a[[2]],"insertions"->Table[<|"kind"->SymbolName[Head[g]],"index"->First[g]|>,{g,Drop[Drop[a,2],-1]}],
 "native"->ToString[c,InputForm]|>];
Export["spinor_basis.json",Table[<|"basis"->ToString[enBasis[[i]],InputForm],
 "chains"->(enChainJSON/@Cases[enUnique[[i]],_DiracChain,Infinity]),
 "native"->ToString[enUnique[[i]],InputForm]|>,{i,Length[enBasis]}],"RawJSON"];
enChecks={<|"name"->"basis reconstructs native nonzero loop amplitude","passed"->
 Length[enBasis]>0&&TrueQ[Expand[enExpr-Total[Coefficient[enExpr,#]#&/@enBasis]]===0]|>,
 <|"name"->"sector uses established full 48 structure basis","passed"->enNewDefs=={}&&Length[enFullBasis]==48|>};
enMasses={me->510998/1000000000,mm->10566/100000,ml->177686/100000,mt->17269/100,mb->209/50,
 mw->455053379865/5662350161-10973472751 I/10532049050,
 mz->411412685516/4512982949-12685777834 I/10172765829,mh->501/4};
enKin={s->6561,t->-956};enM=mb/.enMasses;
enLoadMI[file_]:=enLoadMI[file]=Get[file]/.\[Epsilon]->enEta;
enMeasure=(2Pi)^(2enEta)/(I Pi^2);
enPV={};enProvenance={};enProgress["direct_native_masters"];
Do[If[TrueQ[row["matched"]],enMatch=First[row["matches"]];
 enPVKey=ToExpression[row["pv_integral"]];enRaw=ToExpression[enMatch["master"]]/.enLoadMI[enMatch["mi_file"]];
 AppendTo[enPV,enPVKey->enRaw enMeasure];AppendTo[enProvenance,<|"pv"->row["pv_integral"],"method"->"exact_native_unit_power","source"->enMatch|>]],
{row,enInventory["mapping"]}];
enAA="/mnt/WG1/j.fagnoni/AMFlow/NNLO/box/box1L1LCT/AA1LCT_ZA1LCT/s_6561_t_minus_956/masters/MIs_rep.m";
enIBPBase=enInput["HEP_EW_IBP",enRoot<>"/experiments/bbbar_v1_20261031/ew_scalar_ibp_a"]<>"/";
enIBPValue[sub_,family_,masslabel_,indices_]:=Module[{rr,target,result},
 rr=Get[enIBPBase<>sub<>"/results/"<>ToString[family,InputForm]<>"/kira_myintegrals.m"];
 target=family@@indices;result=target/.rr;
 result=result/.(h_[a__]/;h===family):>userIntegral[family,masslabel,a];
 result=result/.d->4-2enEta/.enLoadMI[enAA]/.enMasses/.enKin;
 result enMeasure];
enA=A0[MB2]/.enPV;enB=B0i[bb0,S,MB2,MB2]/.enPV;
enDerived={
 B0i[bb0,MB2,0,MB2]->(1-enEta)enA/(enM^2(1-2enEta)),
 B0i[bb0,0,0,MW2]->(A0[MW2]/.enPV)/(mw^2/.enMasses),
 B0i[bb0,0,0,MZ2]->(A0[MZ2]/.enPV)/(mz^2/.enMasses),
 B0i[bb0,0,0,0]->0,
 C0i[cc0,0,S,0,0,0,0]->(1-2enEta)(B0i[bb0,S,0,0]/.enPV)/(enEta 6561),
 C0i[cc0,MB2,S,MB2,0,MB2,MB2]->((1-2enEta)enB-(1-enEta)enA/enM^2)/(enEta(6561-4enM^2)),
 C0i[cc0,0,MB2,T,0,0,MB2]->enIBPValue["A18",box$A1$8,{mb},{1,0,1,1}],
 C0i[cc0,0,MB2,U,0,0,MB2]->enIBPValue["B18",box$B1$8,{mb},{1,0,1,1}],
 C0i[cc0,0,S,0,0,0,MZ2]->enIBPValue["A263",box$A2$63,{mz,mb},{1,1,1,0}]};
enPV=Join[enPV,enDerived];
AppendTo[enChecks,<|"name"->"all 55 PV functions have explicit native or exact reduction rules","passed"->
 Length[enPV]==55&&And@@(FreeQ[Last[#],_userIntegral|_A0|_B0i|_C0i|_D0i]&/@enPV)|>];
(* Native data extend through epsilon^4; retain through +2 in the PV replacement.
   Extra epsilon powers are only dropped after the exact basis coefficients are inspected. *)
enProgress["PV_Laurent_series"];
enPVSeries=First[#]->Normal[Series[Last[#],{enEta,0,2}]]&/@enPV;
Put[enPVSeries,"scalar_numeric_rules.m"];Put[enDerived,"exact_derived_scalars.m"];
Export["scalar_numeric_rules.wxf",enPVSeries,"WXF"];
AppendTo[enChecks,<|"name"->"scalar intermediate WXF exact round trip","passed"->SameQ[Import["scalar_numeric_rules.wxf","WXF"],enPVSeries]|>];
enCouplings=Get["/home/ziyanghuang/ABISS/Abiss-main/src/models/couplings_BGF.m"];
enAngles={cw->(mw/mz/.enMasses),sw->Sqrt[1-(mw/mz)^2/.enMasses]};
enPoint={S->6561,T->-956,U->2enM^2-6561+956,MB->enM,MB2->enM^2,
 CW->(mw/mz/.enMasses),CW2->((mw/mz)^2/.enMasses),
 SW->Sqrt[1-(mw/mz)^2/.enMasses],SW2->(1-(mw/mz)^2/.enMasses),
 ME->(me/.enMasses),ME2->(me^2/.enMasses),MM->(mm/.enMasses),MM2->(mm^2/.enMasses),
 ML->(ml/.enMasses),ML2->(ml^2/.enMasses),MT->(mt/.enMasses),MT2->(mt^2/.enMasses),
 MW->(mw/.enMasses),MW2->(mw^2/.enMasses),MZ->(mz/.enMasses),MZ2->(mz^2/.enMasses),
 MH->(mh/.enMasses),MH2->(mh^2/.enMasses),Alfa->1/(4Pi),Alfa2->1/(16Pi^2),Alfas->0,
 Finite->1,D->4-2enEta,Dminus4->-2enEta,CKM[3,3]->1,CKMC[3,3]->1};
enPhysical[x_]:=enFixedColour[(x/.enCouplings/.enAngles/.enMasses/.enPoint)/.
 {Den[p_,m_]:>1/(p-m),Den[p_,m_,n_]:>(p-m)^(-n),
 (h_Symbol[y_]/;SymbolName[Unevaluated[h]]=="IGram"):>1/y}];
(* Numerically evaluate the scalar DAG before inlining. Spinor basis labels and
   master indices never pass through N[]. *)
enProgress["evaluate_scalar_DAG"];
enScalarAbbr=Select[enAbbr,FreeQ[Last[#],_DiracChain]&];
enScalarAbbr=(First[#]->N[enPhysical[Last[#]],70])&/@enScalarAbbr;
Do[enDispatch=Dispatch[enScalarAbbr];enScalarAbbr=(First[#]->N[enPhysical[Last[#]/.enDispatch],70])&/@enScalarAbbr;
 enProgress["scalar_DAG_pass_"<>ToString[enPass]],{enPass,12}];
enScalarDispatch=Dispatch[enScalarAbbr];
enRows={};enBare=0;
enNumber[x_]:=ToString[N[x,40],InputForm];enComplex[x_]:=<|"real"->enNumber[Re[x]],"imaginary"->enNumber[Im[x]]|>;
Do[
 enProgress["basis_"<>ToString[i]];
 enCoeff=Coefficient[enExpr,enBasis[[i]]];
 enCoeff=N[enPhysical[enCoeff/.enScalarDispatch/.enPVSeries],70];
 enCoeff=Normal[Series[enCoeff,{enEta,0,0}]];
 enNumeric=And@@Table[NumericQ[Coefficient[enCoeff,enEta,p]],{p,-2,0}];
 AppendTo[enChecks,<|"name"->ToString[enBasis[[i]]]<>" Laurent coefficients numerical","passed"->enNumeric|>];
 enBare+=enCoeff enBasis[[i]];
 AppendTo[enRows,<|"basis"->ToString[enBasis[[i]],InputForm],"numeric"->enNumeric,
 "coefficients"->Table[<|"epsilon_power"->p,"value"->enComplex[Coefficient[enCoeff,enEta,p]]|>,{p,-2,0}]|>],
 {i,Length[enBasis]}];
AppendTo[enChecks,<|"name"->"nonzero finite bare form factors","passed"->AnyTrue[Coefficient[Coefficient[enBare,enEta,0],#]&/@enBasis,NumericQ[#]&&!TrueQ[#==0]&]|>];
Put[<|"bare"->enBare,"basis"->Thread[enBasis->enUnique],"epsilon"->enEta|>,"bare_formfactors.m"];
Export["numeric_report.json",<|"passed"->And@@Lookup[enChecks,"passed"],"checks"->enChecks,"form_factors"->enRows,
 "scope"->"Full bare EW native FormCalc uncontracted coefficients; explicit PRTS/CT and finite-convention matching still pending",
 "basis_count"->Length[enBasis],"pv_count"->Length[enPV],"native_sources"->enProvenance,
 "stripped_couplings"->"EL^4 bare loop, fixed external colour, mu=1 GeV",
 "elapsed_seconds"->N[AbsoluteTime[]-enStart]|>,"RawJSON"];
Exit[If[And@@Lookup[enChecks,"passed"],0,2]];
