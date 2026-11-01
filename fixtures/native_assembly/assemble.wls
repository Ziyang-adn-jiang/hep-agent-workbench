(* Direct original NLO ABISS assembly. No FormCalc/factorized amplitude reconstruction. *)
ClearAll["Global`*"];$HistoryLength=0;
naWork=Environment["HEP_NATIVE_ASSEMBLY_WORK"];SetDirectory[naWork];naStart=AbsoluteTime[];
naManifest=Import["source_manifest.json","RawJSON"];
naReport=<|"passed"->False,"checks"->{},"comparisons"->{},"master_sources"->{},"card_identities"->{},
 "sector_dimension_laurent"->{},"scope"->naManifest["scope"],"scientific_acceptance"->False|>;
naWrite[]:=Export["native_assembly.json",naReport,"RawJSON"];
naCheck[n_,v_,details_:<||>]:=(AppendTo[naReport["checks"],Join[<|"name"->n,"passed"->TrueQ[v]|>,details]];naWrite[]);
naFail[msg_]:=(naReport["error"]=msg;naWrite[];Print[msg];Exit[2]);
naRead[p_]:=If[FileExistsQ[p],Get[p],naFail["Missing scientific input: "<>p]];
naText[x_]:=ToString[N[x,40],InputForm];naExact[x_]:=ToString[x,InputForm];
naComplex[x_]:=<|"real"->naText[Re[x]],"imaginary"->naText[Im[x]],"precision"->naText[Precision[x]]|>;
naCompare[n_,a_,b_,tol_:10^-20]:=Module[{delta,error,ok},delta=N[a-b,60];error=Abs[delta]/Max[1,Abs[N[a,60]],Abs[N[b,60]]];
 ok=NumericQ[error]&&TrueQ[error<tol];naCheck[n,ok];AppendTo[naReport["comparisons"],<|"name"->n,"passed"->ok,
 "left"->naComplex[a],"right"->naComplex[b],"scaled_error"->naText[error],"threshold"->naText[tol]|>]];
naMasses={me->510998/1000000000,mm->10566/100000,ml->177686/100000,mt->17269/100,mb->418/100,
 mw->455053379865/5662350161-10973472751 I/10532049050,mwC->455053379865/5662350161+10973472751 I/10532049050,
 mz->411412685516/4512982949-12685777834 I/10172765829,mzC->411412685516/4512982949+12685777834 I/10172765829,mh->501/4};
naCW=cw->N[mw/mz/.naMasses,60];naSW=sw->N[Sqrt[1-cw^2]/.naCW,60];
naAngles={naCW,naSW,cwC->Conjugate[cw/.naCW],swC->Conjugate[sw/.naSW]};
naCouplings=naRead[naManifest["couplings"]];naCT=naRead[naManifest["counterterms"]];
naDerivedCT={dZe1->de1/EL,dSWsq1->-cw^2(dMWsq1/mw^2-dMZsq1/mz^2)};
naColour={IndexDelta[o1,o2]->1,SUNT[o1,o2]->1,CKM[3,3]->1,CKMC[3,3]->1};
naNumeric[x_]:=N[x/.naDerivedCT/.naCT/.naColour/.naCouplings/.naAngles/.naMasses/.
 {s->6561,t->-956,\[Mu]->1}/.HoldForm[\[CapitalDelta]\[Alpha]had5/\[Alpha]]->bbHadronicDeltaAlphaOverAlpha,60];
naAlias={userIntegral[box$A1$6,{mass_},0,0,1,0]:>userIntegral[box$A1$6,{mass},0,1,0,0]};
naRulesCache=<||>;
naLoadRules[path_,d_]:=Module[{rules,cards,card,cardKeys,uniqueMasses,usedRules,sourceText,sourceDim,lo,hi,expectedKeys,dups,bcFile,bc,bcRules},
 If[KeyExistsQ[naRulesCache,path],Return[naRulesCache[path]]];
 rules=naRead[path]/.naAlias;
 dups=GatherBy[rules,First];naCheck["Duplicate rules agree "<>path,And@@(SameQ@@(Last/@#)&/@dups)];
 rules=DeleteDuplicatesBy[rules,First];
 sourceText=Import[FileNameJoin[{DirectoryName[path],"AMFlow_run_chunked.m"}],"Text"];
 sourceDim=StringCases[sourceText,RegularExpression["dim\\s*->\\s*([468])\\s*-\\s*2"]->"$1"];
 naCheck["Producer dimension D"<>ToString[d]<>" "<>path,DeleteDuplicates[sourceDim]==={ToString[d]}];
 cards=FileNames["param_card.m",DirectoryName[path],2];
 If[cards==={},naFail["No family cards adjacent to "<>path]];
 Do[card=naRead[cp];uniqueMasses=DeleteDuplicates[DeleteCases[card["Masses"],0]];If[uniqueMasses==={},uniqueMasses={0}];
  cardKeys=(userIntegral[card["TopoName"],uniqueMasses,Sequence@@(List@@#)]&/@card["Masters"])/.naAlias;
  naCheck["Card point and masses "<>cp,TrueQ[(s/.card["PointBC"])==6561]&&TrueQ[(t/.card["PointBC"])==-956]&&
    And@@(TrueQ[Together[(First[#]/.naMasses)-Last[#]]===0]&/@card["MassValues"])];
  naCheck["Card normalization and scaling "<>cp,TrueQ[card["PrefactorPerLoop"]===(-I)/Pi^(dim/2)]&&And@@(TrueQ[#==1]&/@card["Scaling"])];
  naCheck["Card master order has corresponding rules "<>cp,And@@(MemberQ[First/@rules,#]&/@cardKeys)];
  usedRules=Select[rules,MemberQ[cardKeys,First[#]]&];
  bcFile=If[KeyExistsQ[naManifest,"frozen_inputs"],Lookup[naManifest["boundary_files"],card["PathBoundaryConditions"],Missing["UnfrozenBoundary"]],card["PathBoundaryConditions"]];
  If[!StringQ[bcFile],naFail["Boundary was not included in frozen inputs: "<>cp]];
  bc=naRead[bcFile];
  naCheck["Actual boundary points "<>cp,And@@(TrueQ[(List@@First[#])==={6561,-956}]&/@bc)];
  bcRules=((userIntegral[card["TopoName"],uniqueMasses,Sequence@@(List@@Head[First[#]])]->Last[#])&/@bc)/.naAlias;
  naCheck["Collected master values equal actual boundary values "<>cp,
   And@@(TrueQ[(First[#]/.bcRules)===Last[#]]&/@usedRules)];
  lo=-2;hi=card["EpsilonOrder"];
  AppendTo[naReport["card_identities"],<|"source"->path,"card"->cp,"producer"->FileNameJoin[{DirectoryName[path],"AMFlow_run_chunked.m"}],
   "boundary"->bcFile,"producer_D0"->d,"D0"->d,"family"->naExact[card["TopoName"]],"point"->Association[(naExact[First[#]]->naExact[Last[#]])&/@card["PointBC"]],
   "mass_order"->(naExact/@card["Masses"]),"propagators"->(naExact/@card["Propagators"]),
   "mass_values"->Association[(naExact[First[#]]->naExact[Last[#]])&/@card["MassValues"]],
   "expected_mass_values"->Association[(naExact[First[#]]->naExact[First[#]/.naMasses])&/@card["MassValues"]],
   "normalization"-><|"prefactor_per_loop"->naExact[card["PrefactorPerLoop"]],"loop_count"->Length[card["LoopMomenta"]]|>,
   "scaling"->AssociationThread[naExact/@card["Masters"],naExact/@card["Scaling"]],
   "expected_prefactor"->naExact[(-I)/Pi^(dim/2)],"epsilon_range"->{lo,hi},"branch"-><|"variables"->naExact[card["Variables"]],"orientation"->"A_one_loop A_Born_conjugate"|>,
   "ordered_master_lhs"->(naExact/@cardKeys),"actual_master_lhs"->(naExact/@(First/@usedRules)),
   "actual_zero_master_lhs"->(naExact/@(First/@Select[usedRules,TrueQ[Last[#]===0]&]))|>],{cp,cards}];
 naRulesCache[path]=rules;rules];
(* Strict termwise epsilon valuation bound: expand only small polynomial
   denominators; cancellations in a numerator can only improve this bound. *)
naVal[x_]:=Which[FreeQ[x,\[Epsilon]],0,SameQ[x,\[Epsilon]],1,
 Head[x]===Plus,Min[naVal/@(List@@x)],Head[x]===Times,Total[naVal/@(List@@x)],
 Head[x]===Power&&IntegerQ[x[[2]]]&&x[[2]]<0&&PolynomialQ[x[[1]],\[Epsilon]],
  x[[2]] Exponent[Expand[x[[1]]],\[Epsilon],Min],
 Head[x]===Power&&IntegerQ[x[[2]]]&&x[[2]]>=0,x[[2]] naVal[x[[1]]],
 Head[x]===Power&&FreeQ[x[[1]],\[Epsilon]],0,True,-Infinity];
naChannel[x_,el_,gs_]:=Coefficient[Coefficient[x,EL,el],GS,gs];
naLaurentRow[sector_,dimension_,channel_,expr_,powers_:{-2,-1,0}]:=Module[{rows},
 rows=Table[With[{x=Coefficient[expr,\[Epsilon],p]},
   naCheck[sector<>" D"<>dimension<>" "<>channel<>" eps"<>ToString[p]<>" numeric",
    NumericQ[x/.bbHadronicDeltaAlphaOverAlpha->0]&&NumericQ[Coefficient[x,bbHadronicDeltaAlphaOverAlpha]]];
   <|"epsilon_power"->p,"constant"->naComplex[x/.bbHadronicDeltaAlphaOverAlpha->0],
     "hadronic_delta_alpha_over_alpha"->naComplex[Coefficient[x,bbHadronicDeltaAlphaOverAlpha]]|>],{p,powers}];
 <|"sector"->sector,"dimension"->dimension,"channel"->channel,"coefficients"->rows|>];
naSectors=<||>;naDimensions=<||>;
Do[Print["Direct native sector: ",sector];naParts=<||>;
 Do[entry=naManifest["components"][sector][d];expr=naRead[entry["coefficient"]]/.naAlias;
  keys=DeleteDuplicates[Cases[expr,_userIntegral,Infinity]];
  rules=If[StringQ[entry["masters"]],naLoadRules[entry["masters"],ToExpression[d]],{}];
  mapped=expr/.rules;remaining=DeleteDuplicates[Cases[mapped,_userIntegral,Infinity]];
  naCheck[sector<>" D"<>d<>" master coverage",remaining=={}];
  If[remaining=!={},naReport["unresolved_masters"]=naExact[remaining];naFail["Missing native master in "<>sector<>" D"<>d]];
  AppendTo[naReport["master_sources"],<|"sector"->sector,"D0"->ToExpression[d],"coefficient"->entry["coefficient"],
   "source"->entry["masters"],"required_lhs"->(naExact/@keys),"actual_lhs"->(naExact/@(First/@rules))|>];
  naCheck[sector<>" D"<>d<>" coefficient epsilon valuation at least -2",
   And@@(TrueQ[naVal[Coefficient[expr,#]]>=-2]&/@keys)];
  numeric=naNumeric[mapped];
  naCheck[sector<>" D"<>d<>" external color contracted",FreeQ[numeric,_SUNT|_IndexDelta|_CKM|_CKMC]];
  naParts[d]=Normal[Series[numeric,{\[Epsilon],0,If[sector=="born",2,0]}]];
  Do[channel=naChannel[naParts[d],row[[2]],row[[3]]];
   If[!TrueQ[channel==0],
    If[sector!="born",Do[naCompare[sector<>" D"<>d<>" "<>row[[1]]<>" no spurious eps"<>ToString[p],Coefficient[channel,\[Epsilon],p],0],{p,{-4,-3}}]];
    AppendTo[naReport["sector_dimension_laurent"],
    naLaurentRow[sector,d,row[[1]],channel,If[sector=="born",{0,1,2},{-2,-1,0}]]]],
   {row,{{"Born",4,0},{"QCD",4,2},{"EW",6,0}}}],
 {d,Keys[naManifest["components"][sector]]}];
 naDimensions[sector]=naParts;naSectors[sector]=Total[Values[naParts]],
{sector,Keys[naManifest["components"]]}];
naSE=naChannel[naSectors["neutral_selfenergy_closed_electron"]+naSectors["neutral_selfenergy_other"],6,0];
naBorn=naChannel[naSectors["born"],4,0];
naQCDRen=naChannel[naSectors["bottom_qcd_raw"]+naSectors["bottom_field_ct"],4,2];
naEWRen=naChannel[Total[Values[KeyDrop[naSectors,{"born","bottom_qcd_raw"}]]],6,0];
Get[Environment["HEP_NATIVE_IR_OPERATOR"]];naIR=BBbarIRData[6561,-956,209/50,1,\[Epsilon],1];
naQCDSub=Normal[Series[naBorn naIR["QCD"]["minimal_poles"]/(16Pi^2),{\[Epsilon],0,0}]];
naEWSub=Normal[Series[naBorn naIR["EW"]["minimal_poles"]/(16Pi^2),{\[Epsilon],0,0}]];
naQCDRem=naQCDRen-naQCDSub;naEWRem=naEWRen-naEWSub;
naNeutralUV=naSE+naChannel[naSectors["neutral_parameter_ct"],6,0];
Do[naCompare["Neutral off-shell self-energy plus parameter CT UV eps"<>ToString[p],Coefficient[naNeutralUV,\[Epsilon],p],0];
 naCompare["Renormalized QCD versus IR prediction eps"<>ToString[p],Coefficient[naQCDRem,\[Epsilon],p],0];
 naCompare["Renormalized EW versus IR prediction eps"<>ToString[p],Coefficient[naEWRem,\[Epsilon],p],0],{p,{-2,-1}}];
naAllCT=naChannel[naSectors["bottom_field_ct"]+naSectors["electron_field_ct"]+naSectors["neutral_parameter_ct"],6,0];
naNoSE=Coefficient[naEWRem-naSE,\[Epsilon],-1];naNoCT=Coefficient[naEWRem-naAllCT,\[Epsilon],-1];
naCheck["Negative control removing neutral self-energy breaks EW pole closure",NumericQ[naNoSE]&&Abs[naNoSE]>10^-6];
naCheck["Negative control removing CT breaks EW pole closure",NumericQ[naNoCT]&&Abs[naNoCT]>10^-6];
naAssembled=<|"DirectOriginalSelfEnergy"->naSE,"BornDdimensional"->naBorn,
 "QCDRenormalized"->naQCDRen,"EWRenormalized"->naEWRen,"QCDIRSubtraction"->naQCDSub,"EWIRSubtraction"->naEWSub,
 "QCDMinimalPoleRemainder"->naQCDRem,"EWMinimalPoleRemainder"->naEWRem,"NeutralSelfEnergyPlusCT"->naNeutralUV|>;
naRegression=Environment["HEP_NATIVE_REGRESSION_SERIES"];
If[StringQ[naRegression]&&StringLength[naRegression]>0,
 old=naRead[naRegression];
 Do[Do[Do[naCompare["Legacy regression "<>name<>" eps"<>ToString[p]<>" hadPower"<>ToString[h],
 Coefficient[Coefficient[naAssembled[name],\[Epsilon],p],bbHadronicDeltaAlphaOverAlpha,h],
 Coefficient[Coefficient[old[name],\[Epsilon],p],bbHadronicDeltaAlphaOverAlpha,h]],{h,{0,1}}],{p,{-2,-1,0}}],
 {name,{"QCDRenormalized","EWRenormalized","QCDMinimalPoleRemainder","EWMinimalPoleRemainder","NeutralSelfEnergyPlusCT"}}];
 naReport["regression"]=<|"source"->naRegression,"independence"->"shared original MI and CT; algebra/source regression, not independent numerical validation"|>];
naReport["assembled_laurent"]=Table[naLaurentRow[name,"sum",If[StringStartsQ[name,"QCD"],"QCD","EW"],naAssembled[name]],
 {name,{"QCDRenormalized","EWRenormalized","QCDIRSubtraction","EWIRSubtraction","QCDMinimalPoleRemainder","EWMinimalPoleRemainder","NeutralSelfEnergyPlusCT"}}];
naReport["evidence_scope"]=<|"UV"->"separate neutral off-shell self-energy plus parameter CT pole cancellation",
 "IR"->"full renormalized QCD/EW poles match separately specified IR operator",
 "other_UV"->"joint UV-renormalized/IR consistency only; CT library has no independent UV/IR tags",
 "Ward"->"not tested by this adapter; separate task required","finite_scheme"->"minimal_poles with full d-dimensional Born",
 "normalization"->naManifest["normalization"],"negative_controls"-><|"without_selfenergy"->naComplex[naNoSE],"without_counterterms"->naComplex[naNoCT]|>|>;
Put[naSectors,"sector_series.m"];Put[naDimensions,"dimension_series.m"];Put[naAssembled,"assembled_series.m"];
naReport["passed"]=And@@Lookup[naReport["checks"],"passed"];naReport["elapsed_seconds"]=AbsoluteTime[]-naStart;naWrite[];
Exit[If[TrueQ[naReport["passed"]],0,1]];
