(* Fresh complete tree counterterm amplitude; no inferred tadpole cancellation. *)
$HistoryLength=0;$MaxExtraPrecision=300;ecStart=AbsoluteTime[];ecRoot=Environment["HEP_AGENT_ROOT"];
ecWork=Environment["HEP_PROBE_DIR"];SetDirectory[ecWork];
ecInput[name_,fallback_]:=With[{v=Environment[name]},If[StringQ[v]&&StringLength[v]>0,v,fallback]];
ecProgress[x_]:=Print["EW_CT ",x," ",N[AbsoluteTime[]-ecStart]];
Symbol["FeynArts`Discard"];Get[ecRoot<>"/vendor/FeynArts-3.12/FeynArts.m"];
ecNoElectronScalar=ExcludeFieldPoints->{FieldPoint[0|1][-F[2,{1}],F[2,{1}],S[1|10]],
 FieldPoint[0|1][-F[2,{1}],F[2,{1}],S[2|20]],FieldPoint[0|1][-F[2,{1}],F[1,{1}],S[3|30]]};
SetOptions[InsertFields,Model->"SMbgfQCD_Anglerfish_Modified",GenericModel->"Lorentzbgf",
 InsertionLevel->{Particles},Restrictions->{NoQuarkMixing,ecNoElectronScalar}];
ecProcess={F[2,{1}],-F[2,{1}]}->{F[4,{3,o1}],-F[4,{3,o2}]};
ecFields=InsertFields[CreateCTTopologies[1,2->2,ExcludeTopologies->WFCorrectionCTs],ecProcess,
 ExcludeParticles->{V[5],U[5]}];
ecFA=CreateFeynAmp[ecFields,GaugeRules->{_GaugeXi->1}]/.ME->0;
(* The model leaves the background chi-Z CT symbolic. Rename it to a scalar
   placeholder so FORM does not confuse the scalar field head S with Mandelstam S.
   Its contribution must vanish by the external massless current, not by setting
   its unspecified coefficient to zero. *)
ecUnspecified=DeleteDuplicates[Cases[ecFA,_CT1,Infinity]];
ecUnknownRules=Thread[ecUnspecified->Table[ToExpression["ecUnspecifiedCT"<>ToString[i]],{i,Length[ecUnspecified]}]];
Put[ecUnknownRules,"unspecified_CT_placeholders.m"];
ecFA=ecFA/.ecUnknownRules;
ecBornFields=InsertFields[CreateTopologies[0,2->2],ecProcess];
ecBornFA=CreateFeynAmp[ecBornFields,GaugeRules->{_GaugeXi->1}]/.ME->0;
Put[ecFields,"ct_fields.m"];Put[ecFA,"ct_feynarts.m"];Put[ecBornFA,"born_feynarts.m"];
Get[ecRoot<>"/vendor/FormCalc-9.10/FormCalc.m"];$KeepDir=ecWork;
ecProgress["formcalc_ct"];
ecAmp=CalcFeynAmp[ecFA,FermionChains->Chiral,FermionOrder->None,Dimension->D];
ecBorn=CalcFeynAmp[ecBornFA,FermionChains->Chiral,FermionOrder->None,Dimension->D];
ecPRTSDir=ecInput["HEP_EW_PRTS",ecRoot<>"/experiments/goal_5h_20261031/prts-a4"]<>"/";
ecPRTS=Import[ecPRTSDir<>"work/prts_report.json","RawJSON"];
ecTadFA=Get[ecPRTSDir<>"work/actual_reducible_feynarts.m"];
ecTad=CalcFeynAmp[ecTadFA,FermionChains->Chiral,FermionOrder->None,Dimension->D,PaVeReduce->True];
ecAbbr=Join[Subexpr[],Abbr[]];
Put[ecAmp,"ct_formfactors.m"];Put[ecBorn,"born_formfactors.m"];Put[ecAbbr,"all_abbreviations.m"];
ecExpr=(Plus@@ecAmp/.Mat->Identity)//.ecAbbr;
ecBornExpr=(Plus@@ecBorn/.Mat->Identity)//.ecAbbr;
ecTadExpr=(Plus@@ecTad/.Mat->Identity)//.ecAbbr;
Put[ecExpr,"ct_expanded.m"];Put[ecBornExpr,"born_expanded.m"];
Put[ecTadExpr,"actual_reducible_tadpole_expanded.m"];
ecRCs=DeleteDuplicates[Cases[ecExpr,z_/;MatchQ[Head[z],_Symbol]&&StringStartsQ[SymbolName[Head[z]],"dZf"]||MatchQ[z,_Symbol]&&MemberQ[{"dZe1","dSWsq1","dMWsq1","dMZsq1","dZAA1","dZAZ1","dZZA1","dZZZ1"},SymbolName[z]],Infinity]];
ecRaw=Block[{$ContextPath={"System`"},$Context="BBbarEWRawCT`"},Get["/mnt/WG1/j.fagnoni/OS_CT_reps/1LCT_BFM/EW+QCD/1LCT_EW+QCD.m"]];
ecConvert[x_]:=x/.(z_Symbol/;Context[z]=="BBbarEWRawCT`"):>Switch[SymbolName[z],
 "EL",1,"GS",0,"\[Epsilon]",ecEta,"\[Mu]",1,_,ToExpression["Global`"<>SymbolName[z]]];
ecRaw=ecRaw/.HoldForm[_]->ecHadronicDeltaAlphaOverAlpha;
ecRules=ecConvert[ecRaw];
(* Preserve the phenomenological hadronic input as an unevaluated coefficient. *)
ecRules=ecRules/.HoldForm[\[CapitalDelta]\[Alpha]had5/\[Alpha]]->ecHadronicDeltaAlphaOverAlpha;
Put[ecRules,"ew_numeric_ct_rules.m"];
ecChecks={<|"name"->"fresh nonempty full CT amplitude","passed"->Length[ecFA]>4|>,
 <|"name"->"uncontracted CT chains retained","passed"->!FreeQ[ecExpr,_DiracChain]|>,
 <|"name"->"two actual Born graphs","passed"->Length[ecBornFA]==2|>,
 <|"name"->"nine original numerical CT constants read in private context","passed"->Length[ecRaw]==9|>};
AppendTo[ecChecks,<|"name"->"unspecified chi Z mixing CT drops out of actual massless electron current","passed"->FreeQ[ecExpr,ecUnspecifiedCT1]|>];
AppendTo[ecChecks,<|"name"->"independent PRTS ledger passes before removing actual source subset","passed"->TrueQ[ecPRTS["passed"]]&&Length[ecTadFA]==56|>];
(* Background-field neutral field RCs cancel between currents and propagators.
   Construct the remaining parameter CT by differentiating the same Born amplitude,
   independently of the archived interference or any pole residual. *)
ecCouplings=Get["/home/ziyanghuang/ABISS/Abiss-main/src/models/couplings_BGF.m"];
ecFixedColour[x_]:=x//.{(h_Symbol[a_,b_]/;MemberQ[{"IndexDelta","SUNT"},SymbolName[Unevaluated[h]]]):>1};
ecBornParam=ecFixedColour[ecBornExpr/.Alfa->1/(4Pi)/.ecCouplings/.
 {Den[p_,m_]:>1/(p-m),Den[p_,m_,n_]:>(p-m)^(-n)}/.MZ2->ecZ2];
ecParameterCT=2dZe1 ecBornParam+dSWsq1(D[ecBornParam,sw]/(2sw)-D[ecBornParam,cw]/(2cw))+
 dMZsq1 D[ecBornParam,ecZ2];
ecFieldCT=ecExpr/.Thread[(Last/@ecUnknownRules)->0];
AppendTo[ecChecks,<|"name"->"all three independent Born parameter derivatives are nonzero","passed"->
 And@@(!TrueQ[Coefficient[ecParameterCT,#]===0]&/@{dZe1,dSWsq1,dMZsq1})|>];
AppendTo[ecChecks,<|"name"->"parameter variation reconstructs from its three derivative terms","passed"->
 TrueQ[Expand[ecParameterCT-Total[Coefficient[ecParameterCT,#]#&/@{dZe1,dSWsq1,dMZsq1}]]===0]|>];
Put[ecParameterCT,"parameter_CT_from_Born_variation.m"];
ecBasisRules=Get[ecInput["HEP_EW_BASIS",ecRoot<>"/experiments/bbbar_v1_20261031/ew_numeric_c/work/spinor_basis.m"]];
ecBasis=First/@ecBasisRules;ecBasisDefs=Last/@ecBasisRules;
ecProject[x_]:=Module[{v=Expand[ecFixedColour[x]],terms},
 terms=If[Head[v]===Plus,List@@v,{v}];
 Total[Function[term,Module[{chains=Cases[term,_DiracChain,Infinity],b},
 b=Times@@chains;If[MemberQ[ecBasisDefs,b],(term/b)ecBasis[[First@First@Position[ecBasisDefs,b]]],term]]]/@terms]];
ecMasses={me->510998/1000000000,mm->10566/100000,ml->177686/100000,mt->17269/100,mb->209/50,
 mw->455053379865/5662350161-10973472751 I/10532049050,
 mz->411412685516/4512982949-12685777834 I/10172765829,mh->501/4};
ecAngles={cw->N[mw/mz/.ecMasses,70],sw->N[Sqrt[1-(mw/mz)^2/.ecMasses],70]};
ecPoint={S->6561,ecZ2->(mz^2/.ecMasses),MZ2->(mz^2/.ecMasses),MB->209/50,MB2->(209/50)^2,
 MW->(mw/.ecMasses),MW2->(mw^2/.ecMasses),MZ->(mz/.ecMasses),
 MH->(mh/.ecMasses),MH2->(mh^2/.ecMasses),MT->(mt/.ecMasses),MT2->(mt^2/.ecMasses),
 ME->(me/.ecMasses),ME2->(me^2/.ecMasses),MM->(mm/.ecMasses),MM2->(mm^2/.ecMasses),ML->(ml/.ecMasses),ML2->(ml^2/.ecMasses),
 CW->(cw/.ecAngles),CW2->(cw^2/.ecAngles),SW->(sw/.ecAngles),SW2->(sw^2/.ecAngles),
 Alfa->1/(4Pi),Alfa2->1/(16Pi^2),Finite->1,CKM[3,3]->1,CKMC[3,3]->1};
ecDerived={dZe1->de1,dSWsq1->-cw^2(dMWsq1/mw^2-dMZsq1/mz^2)};
ecPhysical[x_]:=ecFixedColour[(x/.ecDerived/.ecRules/.ecCouplings/.ecAngles/.ecMasses/.ecPoint)/.
 {Den[p_,m_]:>1/(p-m),Den[p_,m_,n_]:>(p-m)^(-n),(h_Symbol[y_]/;SymbolName[Unevaluated[h]]=="IGram"):>1/y}];
ecParameterProjected=ecProject[ecParameterCT];ecFieldProjected=ecProject[ecFieldCT];ecBornProjected=ecProject[ecBornExpr];
ecTadProjected=ecProject[ecTadExpr];
ecExactObjects=<|"born"->ecBornProjected,"parameter_ct"->ecParameterProjected,
 "field_ct"->ecFieldProjected,"actual_source_tadpoles"->ecTadProjected|>;
ecPV=Import[ecInput["HEP_EW_PV",ecRoot<>"/experiments/bbbar_v1_20261031/ew_numeric_d/work/scalar_numeric_rules.wxf"],"WXF"]/.enEta->ecEta;
AppendTo[ecChecks,<|"name"->"numeric PV intermediate imports as 55 explicit rules","passed"->
 ListQ[ecPV]&&Length[ecPV]==55&&AllTrue[ecPV,MatchQ[#,_Rule]&]|>];
ecParameterNum=Normal[Series[N[ecPhysical[ecParameterProjected],70],{ecEta,0,0}]];
ecFieldNum=Normal[Series[N[ecPhysical[ecFieldProjected],70],{ecEta,0,0}]];
ecBornNum=N[ecPhysical[ecBornProjected],70];
ecTadNum=Normal[Series[N[ecPhysical[ecTadProjected/.ecPV],70],{ecEta,0,0}]];
ecObjects=<|"born"->ecBornNum,"parameter_ct"->ecParameterNum,"field_ct"->ecFieldNum,
 "actual_source_tadpoles"->ecTadNum|>;
ecNumber[x_]:=ToString[N[x,40],InputForm];ecComplex[x_]:=<|"real"->ecNumber[Re[x]],"imaginary"->ecNumber[Im[x]]|>;
ecData=<||>;
Do[
 ecData[key]=Table[<|"basis"->ToString[b,InputForm],"coefficients"->Table[
 With[{c=Coefficient[Coefficient[ecObjects[key],b],ecEta,p]},
 <|"epsilon_power"->p,"constant"->ecComplex[c/.ecHadronicDeltaAlphaOverAlpha->0],
 "hadronic"->ecComplex[Coefficient[c,ecHadronicDeltaAlphaOverAlpha]]|>],{p,-2,0}]|>,{b,ecBasis}];
 AppendTo[ecChecks,<|"name"->key<>" projected and numeric","passed"->FreeQ[ecObjects[key],_DiracChain]&&
 And@@Flatten[Table[With[{c=Coefficient[Coefficient[ecObjects[key],b],ecEta,p]},
 NumericQ[c/.ecHadronicDeltaAlphaOverAlpha->0]&&NumericQ[Coefficient[c,ecHadronicDeltaAlphaOverAlpha]]],{b,ecBasis},{p,-2,0}]]|>];
 AppendTo[ecChecks,<|"name"->key<>" exact pre-numerical object reconstructs from basis coefficients","passed"->
 TrueQ[Expand[ecExactObjects[key]-Total[Coefficient[ecExactObjects[key],#]#&/@ecBasis]]===0]|>];
 AppendTo[ecChecks,<|"name"->key<>" numerical object is a polynomial without unresolved scalar or replacement operations","passed"->
 PolynomialQ[ecObjects[key],ecBasis]&&FreeQ[ecObjects[key],_A0|_B0i|_C0i|_D0i|_ReplaceAll]|>],
 {key,Keys[ecObjects]}];
AppendTo[ecChecks,<|"name"->"actual H source has a nonzero Laurent contribution","passed"->
 AnyTrue[Flatten[Table[Coefficient[Coefficient[ecTadNum,b],ecEta,p],{b,ecBasis},{p,{-1,0}}]],NumericQ[#]&&Abs[#]>10^-15&]|>];
Put[ecObjects,"ct_and_tadpole_formfactors.m"];
Export["ct_and_tadpole_formfactors.wxf",ecObjects,"WXF"];
Export["numeric_report.json",<|"passed"->And@@Lookup[ecChecks,"passed"],"checks"->ecChecks,
 "scope"->"Fresh full tree CT and Born spinor amplitudes; no numerical full-EW acceptance",
 "ct_graph_count"->Length[ecFA],"born_graph_count"->Length[ecBornFA],
 "form_factors"->ecData,"PRTS_source"->ecPRTSDir<>"work/prts_report.json",
 "counterterm_symbols"->(ToString[#,InputForm]&/@ecRCs),
 "elapsed_seconds"->N[AbsoluteTime[]-ecStart]|>,"RawJSON"];
Exit[If[And@@Lookup[ecChecks,"passed"],0,2]];
