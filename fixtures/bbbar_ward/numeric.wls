(* Independent numerical OS-counterterm check of the actual reduced on-shell
   longitudinal vertex. Bubbles use Feynman-parameter moments, never CT-fitted MI. *)
$HistoryLength=0;bwStart=AbsoluteTime[];bwWork=Environment["HEP_PROBE_DIR"];
bwSource=Environment["HEP_WARD_SOURCE"];bwRoot=Environment["HEP_AGENT_ROOT"];
SetDirectory[bwWork];Symbol["FeynArts`Discard"];Get[Environment["HEP_ABISS_PATH"]];
Get[FileNameJoin[{If[StringQ[Environment["HEP_CODE_ROOT"]],Environment["HEP_CODE_ROOT"],bwRoot],"fixtures","bbbar_selfenergy","integrate_reference.wl"}]];
bwData=Get[FileNameJoin[{bwSource,"ward_reduced.m"}]];
bwCouplingSource="/home/ziyanghuang/ABISS/Abiss-main/src/models/couplings_BGF.m";
bwCTSource="/mnt/WG1/j.fagnoni/OS_CT_reps/1LCT_BFM/EW+QCD/1LCT_EW+QCD.m";
bwCouplings=Get[bwCouplingSource];bwCT=Get[bwCTSource];
bwMasses={me->510998/1000000000,mm->10566/100000,ml->177686/100000,mt->17269/100,mb->209/50,
 mw->455053379865/5662350161-10973472751 I/10532049050,
 mz->411412685516/4512982949-12685777834 I/10172765829,mh->501/4};
bwAngles={cw->(mw/mz/.bwMasses),sw->Sqrt[1-(mw/mz)^2/.bwMasses]};
bwPoint={s->6561,t->-956,\[Mu]->1};
bwPhysical[x_]:=x/.bwCouplings/.{CKM[3,3]->1,CKMC[3,3]->1,IndexDelta[o1,o2]->1,SUNT[o1,o2]->1}/.bwAngles/.bwMasses/.bwPoint;
bwRegulate[x_]:=Module[{vars},vars=DeleteDuplicates[Cases[x,v_Symbol/;MemberQ[{"eps","\[Epsilon]"},SymbolName[v]],Infinity]];
 x/.Thread[vars->bwEta]];
bwVertex=bwRegulate[bwPhysical[bwData["vertex"]]];
bwCounterterm=bwRegulate[bwPhysical[bwData["vertex_ct"]/.bwCT]];
bwMasters=DeleteDuplicates[Cases[bwVertex,_bwBubble|_bwTadpole,Infinity]];
bwRules={};bwMasterEvidence={};
Do[Module[{value,data},
 Print["WARD_REFERENCE ",ToString[master,InputForm]];
 If[Head[master]===bwBubble,
  data=SEReferenceBubble[master[[1]],master[[2]],master[[3]],4,bwEta,
    "WorkingPrecision"->100,"Goal"->65];value=data["Series"]["B0"],
  data=SEReferenceTadpole[master[[1]],4,bwEta];value=data["Series"]];
 AppendTo[bwRules,master->value];
 AppendTo[bwMasterEvidence,<|"master"->ToString[master,InputForm],"series"->ToString[N[value,45],InputForm]|>]
 ],{master,bwMasters}];
Put[bwRules,"independent_master_rules.m"];
bwBareSeries=Normal[Series[N[bwVertex/.bwRules,70],{bwEta,0,0}]];
bwCTSeries=Normal[Series[N[bwCounterterm,70],{bwEta,0,0}]];
bwSum=Normal[Series[bwBareSeries+bwCTSeries,{bwEta,0,0}]];
bwNumber[x_]:=ToString[N[x,40],InputForm];
bwComplex[x_]:=<|"real"->bwNumber[Re[x]],"imaginary"->bwNumber[Im[x]]|>;
bwChecks={};bwRows={};
Do[Module[{b,c,r,scale,error},
 {channel,el,gs}=bwChannelSpec;
 b=Coefficient[Coefficient[Coefficient[bwBareSeries[[j]],EL,el],GS,gs],bwEta,p];
 c=Coefficient[Coefficient[Coefficient[bwCTSeries[[j]],EL,el],GS,gs],bwEta,p];
 r=b+c;scale=Max[1,Abs[b],Abs[c]];error=Abs[r]/scale;
 AppendTo[bwChecks,<|"name"->channel<>" "<>If[j==1,"scalar","pseudoscalar"]<>" epsilon^"<>ToString[p]<>" bare+independent_OS_CT",
  "passed"->TrueQ[NumericQ[error]&&error<10^-15]|>];
 AppendTo[bwRows,<|"channel"->channel,"projection"->If[j==1,"scalar","pseudoscalar"],"epsilon_power"->p,
  "bare"->bwComplex[b],"counterterm"->bwComplex[c],"residual"->bwComplex[r],"scaled_error"->bwNumber[error],
  "agreement_digits"->Which[error===0,"exact algebraic zero",TrueQ[error==0],"numerical zero at stored precision",True,bwNumber[-Log[10,error]]],
  "reported_zero_accuracy_digits"->If[TrueQ[error==0]&&error=!=0,bwNumber[Accuracy[error]],Null]|>]
 ],{bwChannelSpec,{{"EW",3,0},{"QCD",1,2}}},{j,2},{p,{-1,0}}];
bwOmit=Coefficient[Coefficient[bwBareSeries[[2]],EL,3],GS,0];
bwOmitValues=Table[Coefficient[bwOmit,bwEta,p],{p,{-1,0}}];
AppendTo[bwChecks,<|"name"->"omitting the actual fermion CT produces a nonzero EW longitudinal remainder",
 "passed"->And@@(TrueQ[NumericQ[#]&&Abs[#]>10^-10]&/@bwOmitValues)|>];
bwModelCTResidual=bwRegulate[bwPhysical[bwData["model_se_ct_residual"]/.bwCT]]/.{EL->1,GS->0};
bwModelCTResidual=Normal[Series[ComplexExpand[bwModelCTResidual],{bwEta,0,0}]];
(* Evaluate conjugates only after the real expansion regulator is made explicit.
   This records the original model discrepancy, not a rule to remove it. *)
bwModelCTResidual=Simplify[bwModelCTResidual,Element[bwEta,Reals]];
Get[FileNameJoin[{If[StringQ[Environment["HEP_CODE_ROOT"]],Environment["HEP_CODE_ROOT"],bwRoot],"fixtures","bbbar_ward","cms_field_ct.wl"}]];
bwCMSSymbolicResidual=Simplify/@BBWardCMSFieldCT[bwData["model_se_ct_residual"]];
AppendTo[bwChecks,<|"name"->"CMS analytic fermion and antifermion field CT identity exact zero",
 "passed"->TrueQ[bwCMSSymbolicResidual==={0,0}]|>];
AppendTo[bwChecks,<|"name"->"original Hermitian CT convention remains a nonzero CMS negative control",
 "passed"->And@@(TrueQ[NumericQ[#]&&Abs[#]>10^-10]&/@Table[Coefficient[bwModelCTResidual[[2]],bwEta,p],{p,{-1,0}}])|>];
bwReduceWrapper=Import[FileNameJoin[{ParentDirectory[bwSource],"reduce_report.json"}],"RawJSON"];
bwProjectWrapper=Import[FileNameJoin[{ParentDirectory[bwReduceWrapper["source"]],"project_report.json"}],"RawJSON"];
bwRawCTSource=FileNameJoin[{bwProjectWrapper["source"],"fermion_selfenergy_ct_amplitudes.m"}];
bwRawCT=Get[bwRawCTSource];bwDerivedCT=BBWardCMSFieldCT[bwRawCT];
Put[<|"source"->bwRawCTSource,"original"->bwRawCT,"cms_analytic_continuation"->bwDerivedCT,
 "projected_residual_after_continuation"->bwCMSSymbolicResidual|>,"cms_field_ct_objects.m"];
AppendTo[bwChecks,<|"name"->"CMS adapter changes the actual generated two-point CT source",
 "passed"->TrueQ[bwDerivedCT=!=bwRawCT]|>];
Put[<|"bare"->bwBareSeries,"counterterm"->bwCTSeries,"sum"->bwSum,
 "original_model_ct_identity_residual"->bwModelCTResidual,
 "cms_analytic_ct_identity_residual"->bwCMSSymbolicResidual|>,"numeric_ward_series.m"];
bwReport=<|"passed"->And@@Lookup[bwChecks,"passed"],"checks"->bwChecks,
 "scope"->"Actual complete model-generated one-loop Ahat bbbar on-shell longitudinal vertex plus independent OS fermion counterterms through epsilon^0 at the original CMS point",
 "point"-><|"s_GeV2"->"6561","mb_GeV"->"4.18","mu_GeV"->"1"|>,
 "acceptance_scaled_error"->"1e-15","counterterm_source"->bwCTSource,"coupling_source"->bwCouplingSource,
 "normalization"->"Raw FeynArts/ABISS amplitude, mu^(2epsilon)/(2Pi)^D retained; reference masters integrate d^Dk; fixed external colour; scalar/pseudoscalar traces, not a cross section",
 "coefficient_checks"->bwRows,"negative_control_omitted_ct"->(bwComplex/@bwOmitValues),
 "original_model_ct_identity_residual"->(ToString[#,InputForm]&/@bwModelCTResidual),
 "original_model_cms_ct_identity_passed"->TrueQ[bwModelCTResidual==={0,0}],
 "cms_analytic_ct_identity_residual"->(ToString[#,InputForm]&/@bwCMSSymbolicResidual),
 "cms_ct_adapter"-><|"source"->bwRawCTSource,"original_model_modified"->False,
   "theory_source"->"https://arxiv.org/pdf/hep-ph/0505042",
   "theory_equations"->"4.11-4.12, PDF page 28; massive stable-fermion L-R difference follows by cancellation of the common derivative terms",
   "replacement_scope"->"Only Conjugate[dZfL1[4,3,3]] and Conjugate[dZfR1[4,3,3]] in the local two-point CT; not a conjugated amplitude"|>,
 "independent_masters"->bwMasterEvidence,"elapsed_seconds"->N[AbsoluteTime[]-bwStart]|>;
Export["numeric_report.json",bwReport,"RawJSON"];
Exit[If[TrueQ[bwReport["passed"]],0,2]];
