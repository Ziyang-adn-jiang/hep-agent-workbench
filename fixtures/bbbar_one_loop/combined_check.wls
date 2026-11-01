ClearAll["Global`*"];
cbWork=Environment["HEP_BBBAR_COMBINED_WORK"];cbBase=Environment["HEP_BBBAR_BASELINE_WORK"];
cbFact=Environment["HEP_BBBAR_FACTORED_WORK"];cbFreshDir=Environment["HEP_BBBAR_FRESH_SE"];
SetDirectory[cbWork];$HistoryLength=0;cbStart=AbsoluteTime[];cbTolerance=10^-20;
cbReport=<|"passed"->False,"checks"->{},"comparisons"->{},"source_diagnostics"->{},"target_digits"->15,"guard_digits"->5|>;
cbWrite[]:=Export[FileNameJoin[{cbWork,"combined_check.json"}],cbReport,"RawJSON"];
cbCheck[n_,v_]:=AppendTo[cbReport["checks"],<|"name"->n,"passed"->TrueQ[v]|>];
cbText[x_]:=ToString[InputForm[N[x,40]]];
cbComplex[x_]:=<|"real"->cbText[Re[x]],"imaginary"->cbText[Im[x]],"precision"->cbText[Precision[x]]|>;
cbCompare[n_,a_,b_,tolerance_:10^-20]:=Module[{delta,scale,error,ok,zero},
 delta=N[a-b,70];scale=Max[1,Abs[N[a,70]],Abs[N[b,70]]];error=Abs[delta]/scale;
 ok=NumericQ[delta]&&TrueQ[error<tolerance];zero=TrueQ[error==0];
 cbCheck[n,ok];AppendTo[cbReport["comparisons"],<|"name"->n,"passed"->ok,"absolute_error"->cbText[Abs[delta]],
  "scaled_error"->cbText[error],"agreement_digits"->If[zero,Null,cbText[-Log[10,error]]],"precision_limited_zero"->zero,
  "left_precision"->cbText[Precision[a]],"right_precision"->cbText[Precision[b]]|>];delta];
cbManifest=Import[FileNameJoin[{cbBase,"source_manifest.json"}],"RawJSON"];
cbSectors=Get[FileNameJoin[{cbBase,"sector_series.m"}]];
cbOldDims=Get[FileNameJoin[{cbBase,"dimension_series.m"}]];
cbFactData=Get[FileNameJoin[{cbFact,"extracted_selfenergy.m"}]];
cbFresh=Get[FileNameJoin[{cbFreshDir,"selfenergy_series.m"}]]/.eps->\[Epsilon];
cbFreshDims=AssociationMap[(Total[Values[Get[FileNameJoin[{cbFreshDir,"integrated_dim"<>#<>".m"}]]]]/.eps->\[Epsilon])&, {"4","6","8"}];
cbFactOld=cbFactData["ExtractedSelfEnergyCoefficientEL6"];
Do[cbCompare["Fresh versus original factored self-energy eps"<>ToString[p],Coefficient[cbFresh,\[Epsilon],p],Coefficient[cbFactOld,\[Epsilon],p]],{p,{-1,0}}];
Do[
 cbFactDimension=Total[cbFactData["chiral_components"]["VVnoeL+eeV_bb1LCT"][d]]+
  Total[cbFactData["chiral_components"]["VVeL_bb1LCT"][d]]-Coefficient[cbOldDims["electron_ew_raw"][d],EL,6];
 Do[cbCompare["D"<>d<>" fresh versus original factored eps"<>ToString[p],Coefficient[cbFreshDims[d],\[Epsilon],p],Coefficient[cbFactDimension,\[Epsilon],p]],{p,{-1,0}}],
{d,{"4","6"}}];
cbCheck["Fresh D8 contribution vanishes",TrueQ[cbFreshDims["8"]==0]];

(* The source preference is fixed by exact-point native provenance plus independent scalar QA,
   not by minimization of a target amplitude residual. Original sources remain preserved. *)
cbMasses={me->510998/1000000000,mm->10566/100000,ml->177686/100000,mt->17269/100,mb->418/100,
 mw->455053379865/5662350161-10973472751 I/10532049050,mwC->455053379865/5662350161+10973472751 I/10532049050,
 mz->411412685516/4512982949-12685777834 I/10172765829,mzC->411412685516/4512982949+12685777834 I/10172765829,mh->501/4};
cbCW=cw->N[mw/mz/.cbMasses,60];cbSW=sw->N[Sqrt[1-cw^2]/.cbCW,60];
cbAngles={cbCW,cbSW,cwC->Conjugate[cw/.cbCW],swC->Conjugate[sw/.cbSW]};
cbCouplings=Get[cbManifest["couplings"]];cbColour={IndexDelta[o1,o2]->1,SUNT[o1,o2]->1,CKM[3,3]->1,CKMC[3,3]->1};
cbNumeric[x_]:=N[x/.cbColour/.cbCouplings/.cbAngles/.cbMasses/.{s->6561,t->-956,\[Mu]->1},60];
cbNativeRoot="/mnt/WG1/j.fagnoni/AMFlow/NNLO/factorizable/se1L+vtx1L_vtx1LCT/VV+eeV_bb1LCT/VVnoeL+eeV_bb1LCT/s_6561_t_minus_956";
cbPreferredEE=<||>;cbNativeRules=<||>;
Do[
 cbRules=Get[FileNameJoin[{cbNativeRoot,If[d=="4","masters","masters_dim6"],"MIs_rep.m"}]];cbNativeRules[d]=cbRules;
 cbExpr=Get[cbManifest["components"]["electron_ew_raw"][d]]/.cbRules;
 cbCheck["Native same-point electron vertex D"<>d<>" master coverage",FreeQ[cbExpr,_userIntegral]];
 cbPreferredEE[d]=Normal[Series[Coefficient[cbNumeric[cbExpr],EL,6],{\[Epsilon],0,0}]],{d,{"4","6"}}];
cbOldEE=Coefficient[cbSectors["electron_ew_raw"],EL,6];cbNewEE=Total[Values[cbPreferredEE]];
cbEEDelta=cbNewEE-cbOldEE;
cbFactPreferred=cbFactOld-cbEEDelta;
Do[cbCompare["Fresh versus factored with consistent native eeV eps"<>ToString[p],Coefficient[cbFresh,\[Epsilon],p],Coefficient[cbFactPreferred,\[Epsilon],p]],{p,{-1,0}}];
cbSourceExplanationResidual=Coefficient[cbFresh-cbFactPreferred,\[Epsilon],0];
cbCheck["Observed finite self-energy discrepancy explained by electron-vertex source difference",
 NumericQ[cbSourceExplanationResidual]&&Abs[cbSourceExplanationResidual]/Max[1,Abs[Coefficient[cbFresh,\[Epsilon],0]]]<10^-40];
cbCompare["Native versus original eeV finite retains 15 target plus 5 guard digits",Coefficient[cbNewEE,\[Epsilon],0],Coefficient[cbOldEE,\[Epsilon],0]];
(* Reconstruct the effective baseline rule order, including table-only entries.
   This records the actual winning source instead of inferring it from a family name. *)
cbOriginalEntries=Join@@Table[({First[#],Last[#],path}&/@Get[path]),{path,cbManifest["master_files"]["4"]}];
Do[
 cbTable=Get[row["point"]];cbProvenance=Get[row["provenance"]];cbBoundary=Get[row["boundary"]];
 cbTuples=(List@@Head[First[#]]&)/@cbBoundary;
 cbKeys=(userIntegral[cbProvenance["Family"],cbProvenance["Mass"],Sequence@@#]&)/@cbTuples;
 cbOriginalEntries=Join[cbOriginalEntries,MapThread[{#1,#2,row["point"]}&,{cbKeys,cbTable["Values"]}]],
{row,cbManifest["s_only_tables"]}];
cbEEKeys=DeleteDuplicates[Cases[Get[cbManifest["components"]["electron_ew_raw"]["4"]],_userIntegral,Infinity]];
Do[
 cbEntry=SelectFirst[cbOriginalEntries,First[#]===key&];
 cbNativeValue=key/.cbNativeRules["4"];
 Do[
  cbOldCoefficient=Coefficient[cbEntry[[2]],\[Epsilon],p];cbNativeCoefficient=Coefficient[cbNativeValue,\[Epsilon],p];
  cbDelta=N[cbOldCoefficient-cbNativeCoefficient,70];
  If[NumericQ[cbDelta]&&TrueQ[Abs[cbDelta]>10^-40],
   AppendTo[cbReport["source_diagnostics"],<|"master"->ToString[InputForm[key]],"epsilon_power"->p,
    "effective_original_source"->cbEntry[[3]],"native_source"->FileNameJoin[{cbNativeRoot,"masters","MIs_rep.m"}],
    "original_value"->cbComplex[cbOldCoefficient],"native_value"->cbComplex[cbNativeCoefficient],
    "original_minus_native"->cbComplex[cbDelta],"original_stored_precision"->cbText[Precision[cbOldCoefficient]],
    "scaled_error"->cbText[Abs[cbDelta]/Max[1,Abs[cbNativeCoefficient]]],
    "diagnosis"->"The actual first matching baseline master source differs from the direct exact-point AMFlow value. Stored precision is not an error estimate; the complete eeV source difference quantitatively explains the self-energy comparison limit."|>]],
 {p,{-2,-1,0,1,2}}],
{key,cbEEKeys}];
cbCheck["Precision diagnosis identifies actual differing effective master sources",Length[cbReport["source_diagnostics"]]>0];

Get[FileNameJoin[{If[StringQ[Environment["HEP_CODE_ROOT"]],Environment["HEP_CODE_ROOT"],Environment["HEP_AGENT_ROOT"]],"fixtures","bbbar_one_loop","ir_operator.wl"}]];
cbBorn=Coefficient[cbNumeric[Get[cbManifest["components"]["born"]["4"]]],EL,4];
cbIR=BBbarIRData[6561,-956,209/50,1,\[Epsilon],1];
cbQCDRen=Coefficient[Coefficient[cbSectors["bottom_qcd_raw"]+cbSectors["bottom_field_ct"],EL,4],GS,2];
cbEWOld=Coefficient[Total[Values[KeyDrop[cbSectors,{"born","bottom_qcd_raw"}]]],EL,6]+cbFresh;
cbEWRen=cbEWOld+cbEEDelta;
cbQCDSub=Normal[Series[cbBorn cbIR["QCD"]["minimal_poles"]/(16Pi^2),{\[Epsilon],0,0}]];
cbEWSub=Normal[Series[cbBorn cbIR["EW"]["minimal_poles"]/(16Pi^2),{\[Epsilon],0,0}]];
cbQCDRem=cbQCDRen-cbQCDSub;cbEWRem=cbEWRen-cbEWSub;
cbNeutralCT=Coefficient[cbSectors["neutral_parameter_ct"],EL,6];
cbNeutralUV=cbFresh+cbNeutralCT;
Do[
 cbCompare["Neutral off-shell self-energy plus parameter CT UV pole eps"<>ToString[p],Coefficient[cbNeutralUV,\[Epsilon],p],0];
 cbCompare["QCD renormalized versus independent IR pole eps"<>ToString[p],Coefficient[cbQCDRem,\[Epsilon],p],0];
 cbCompare["Full EW renormalized versus independent IR pole eps"<>ToString[p],Coefficient[cbEWRem,\[Epsilon],p],0],
{p,{-2,-1}}];
cbEWCT=Coefficient[cbSectors["bottom_field_ct"]+cbSectors["electron_field_ct"]+cbSectors["neutral_parameter_ct"],EL,6];
cbWithoutSE=Coefficient[cbEWRem-cbFresh,\[Epsilon],-1];
cbWithoutCT=Coefficient[cbEWRem-cbEWCT,\[Epsilon],-1];
cbCheck["Negative control: remove neutral self-energy fails EW pole closure",NumericQ[cbWithoutSE]&&Abs[cbWithoutSE]>10^-6];
cbCheck["Negative control: remove counterterms fails EW pole closure",NumericQ[cbWithoutCT]&&Abs[cbWithoutCT]>10^-6];
cbFiniteRow[expr_]:=Module[{f=Coefficient[expr,\[Epsilon],0],constant,had},
 constant=f/.bbHadronicDeltaAlphaOverAlpha->0;had=Coefficient[f,bbHadronicDeltaAlphaOverAlpha];
 <|"constant"->cbComplex[constant],"hadronic_delta_alpha_over_alpha"->cbComplex[had]|>];
cbFiniteQCD=cbFiniteRow[cbQCDRem];cbFiniteEW=cbFiniteRow[cbEWRem];
cbPassed=And@@Lookup[cbReport["checks"],"passed"];
cbReport["result_summary"]=<|"process"->"e- e+ -> b bbar","point"->cbManifest["point"],
 "observable"->"ordered Born interference; initial spins averaged, fixed external colour; no extra 2Re or Nc",
 "target_digits"->15,"guard_digits"->5,"target_supported_by_numerical_checks"->cbPassed,
 "finite_scheme"->"minimal Laurent poles, stated S_epsilon convention, full d-dimensional Born",
 "QCD"-><|"coupling"->"EL^4 GS^2","finite"->cbFiniteQCD,"pole_check"->"joint renormalized-QCD/IR consistency"|>,
 "EW"-><|"coupling"->"EL^6","finite"->cbFiniteEW,"neutral_selfenergy_uv_check"->"separate off-shell two-point-plus-parameter-CT pole cancellation",
 "other_sector_pole_check"->"joint renormalized EW/IR consistency"|>,
 "negative_controls"-><|"remove_selfenergy_single_pole"->cbComplex[cbWithoutSE],"remove_counterterms_single_pole"->cbComplex[cbWithoutCT]|>,
 "source_precision_diagnosis"-><|"electron_vertex_new_minus_original_finite"->cbComplex[Coefficient[cbEEDelta,\[Epsilon],0]],
 "selfenergy_crosscheck_residual_after_consistent_sources"->cbComplex[cbSourceExplanationResidual],
 "priority"->"Native exact-point full factorizable AMFlow masters preferred over earlier table/mixed-source eeV; scalar normalization checked independently by Feynman-parameter reference",
 "stored_precision_is_not_validation"->True,"differing_master_coefficient_count"->Length[cbReport["source_diagnostics"]]|>,
 "full_helicity_amplitude_available"->False,"scientific_acceptance"->False|>;
Put[<|"FreshSelfEnergy"->cbFresh,"FactoredSelfEnergyOriginalSources"->cbFactOld,"FactoredSelfEnergyConsistentSources"->cbFactPreferred,
 "ElectronVertexNative"->cbNewEE,"ElectronVertexOriginal"->cbOldEE,"QCDRenormalized"->cbQCDRen,"EWRenormalized"->cbEWRen,
 "QCDMinimalPoleRemainder"->cbQCDRem,"EWMinimalPoleRemainder"->cbEWRem,"NeutralSelfEnergyPlusCT"->cbNeutralUV|>,FileNameJoin[{cbWork,"combined_series.m"}]];
cbReport["passed"]=cbPassed;cbReport["elapsed_seconds"]=AbsoluteTime[]-cbStart;cbWrite[];
Exit[If[cbPassed,0,1]];
