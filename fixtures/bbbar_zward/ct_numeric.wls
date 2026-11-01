(* Actual Z/chi local CT Ward identity and independent OS numerical closure.
   BFM field relations are read from the installed model convention; the
   original model and archived CT files remain unchanged. *)
$HistoryLength=0;zcStart=AbsoluteTime[];
zcWork=Environment["HEP_PROBE_DIR"];zcRoot=Environment["HEP_AGENT_ROOT"];
zcSource=Environment["HEP_WARD_SOURCE"];zcProject=Environment["HEP_WARD_PROJECT_SOURCE"];
SetDirectory[zcWork];Symbol["FeynArts`Discard"];Get[Environment["HEP_ABISS_PATH"]];
Get[FileNameJoin[{If[StringQ[Environment["HEP_CODE_ROOT"]],Environment["HEP_CODE_ROOT"],zcRoot],"fixtures/bbbar_selfenergy/integrate_reference.wl"}]];
Get[FileNameJoin[{If[StringQ[Environment["HEP_CODE_ROOT"]],Environment["HEP_CODE_ROOT"],zcRoot],"fixtures/bbbar_ward/cms_field_ct.wl"}]];
zcReport=<|"passed"->False,"checks"->{}|>;
zcAdd[n_,x_]:=AppendTo[zcReport["checks"],<|"name"->n,"passed"->TrueQ[x]|>];
zcWrite[]:=(zcReport["elapsed_seconds"]=N[AbsoluteTime[]-zcStart];Export["ct_numeric_report.json",zcReport,"RawJSON"]);
zcFail[s_]:=(zcReport["error"]=s;zcWrite[];Print[s];Exit[2]);
zcRead[n_]:=Get[FileNameJoin[{zcProject,"projected",n<>".m"}]];
zcData=Get[FileNameJoin[{zcSource,"zward_reduced.m"}]];
zcCouplings=Get["/home/ziyanghuang/ABISS/Abiss-main/src/models/couplings_BGF.m"];
zcPhysical[x_]:=Module[{r},r=Together[x/.zcCouplings/.
 {CW->cw,SW->sw,CW2->cw^2,SW2->sw^2,CKM[3,3]->1,CKMC[3,3]->1}/.mw->cw mz];
 Factor[PolynomialRemainder[Numerator[r],sw^2+cw^2-1,sw]/Denominator[r]]];
(* Model source SMbgf_Anglerfish_Modified.mod lines1468--1480:
 dZAZ=2cw/sw(deltaMW2/MW2-deltaMZ2/MZ2), dZW=dZAA-cw/(2sw)dZAZ,
 dZH=dZW+deltaMW2/MW2, dZe=-dZAA/2.
 This gives the following exact field/parameter relation. *)
zcBFMRelation={dZH1->-2de1/EL+dSWsq1/sw^2+dMWsq1/mw^2};
zcZCT=zcRead["Z_ct_1"];zcChiCT=zcRead["chi_ct_1"];
zcSECT=EL(zcRead["fermion_selfenergy_ct_1_plus"]-zcRead["fermion_selfenergy_ct_1_minus"]);
zcCombo=zcPhysical/@((zcZCT-I mz zcChiCT)/.zcBFMRelation);
zcRawResidual=zcPhysical/@(((zcZCT-I mz zcChiCT)+zcSECT)/.zcBFMRelation);
zcCMSResidual=Simplify/@BBWardCMSFieldCT[zcRawResidual];
zcWrongField=zcPhysical/@BBWardCMSFieldCT[((zcZCT-I mz zcChiCT)+zcSECT)/.dZH1->0];
zcAdd["actual_local_CMS_Zchi_CT_Ward_identity_exact",zcCMSResidual==={0,0}];
zcAdd["uncontinued_Hermitian_field_CT_is_nonzero_negative_control",AnyTrue[zcRawResidual,#=!=0&]];
zcAdd["dropping_BFM_Higgs_field_relation_is_nonzero_negative_control",AnyTrue[zcWrongField,#=!=0&]];
zcBare=zcPhysical/@zcData["vertex_combination"];
zcAdd["actual_Zchi_combination_has_no_scalar_triangle",FreeQ[zcBare,_bwTriangle]];
If[!FreeQ[zcBare,_bwTriangle],zcFail["A scalar triangle survived complete Zchi combination"]];
zcCTSource="/mnt/WG1/j.fagnoni/OS_CT_reps/1LCT_BFM/EW+QCD/1LCT_EW+QCD.m";
zcCT=Get[zcCTSource];
zcMasses={me->510998/1000000000,mm->10566/100000,ml->177686/100000,mt->17269/100,mb->209/50,
 mw->455053379865/5662350161-10973472751 I/10532049050,
 mz->411412685516/4512982949-12685777834 I/10172765829,mh->501/4};
zcAngles={cw->(mw/mz/.zcMasses),sw->Sqrt[1-(mw/mz)^2/.zcMasses]};
zcPoint={s->6561,\[Mu]->1};
(* The original CT library retains external colour identities in dMf1.
   The generated vertex uses the fixed colour 1,1, so these two-index
   identities equal one, not Nc. Three-index SUNT generators are untouched. *)
zcNumericInput[x_]:=x/.zcAngles/.zcMasses/.zcPoint/.
 {IndexDelta[o1,o2]->1,SUNT[o1,o2]->1};
zcRegulate[x_]:=Module[{v},v=DeleteDuplicates[Cases[x,z_Symbol/;MemberQ[{"eps","\[Epsilon]"},SymbolName[z]],Infinity]];x/.Thread[v->zcEta]];
zcBare=zcRegulate[zcNumericInput[zcBare]];
zcCounterterm=zcRegulate[zcNumericInput[zcCombo/.zcCT]];
zcMasters=DeleteDuplicates[Cases[zcBare,_bwBubble|_bwTadpole,Infinity]];
zcRules={};zcMasterRows={};
Do[Module[{v,ref},Print["ZWARD_REFERENCE ",ToString[master,InputForm]];
 If[Head[master]===bwBubble,
  ref=SEReferenceBubble[master[[1]],master[[2]],master[[3]],4,zcEta,"WorkingPrecision"->100,"Goal"->65];
  If[!AssociationQ[ref],zcFail["Independent bubble evaluator rejected master"]];v=ref["Series"]["B0"],
  ref=SEReferenceTadpole[master[[1]],4,zcEta];v=ref["Series"]];
 AppendTo[zcRules,master->v];AppendTo[zcMasterRows,<|"master"->ToString[master,InputForm],"series"->ToString[N[v,45],InputForm]|>]
],{master,zcMasters}];
Put[zcRules,"independent_master_rules.m"];
zcBareSeries=Normal[Series[N[zcBare/.zcRules,70],{zcEta,0,0}]];
zcCTSeries=Normal[Series[N[zcCounterterm,70],{zcEta,0,0}]];
zcSum=Expand[zcBareSeries+zcCTSeries];
zcNumber[x_]:=ToString[N[x,40],InputForm];
zcComplex[x_]:=<|"real"->zcNumber[Re[x]],"imaginary"->zcNumber[Im[x]]|>;
zcRows={};
Do[Module[{b,c,r,err},
 b=Coefficient[Coefficient[Coefficient[zcBareSeries[[j]],EL,spec[[2]]],GS,spec[[3]]],zcEta,p];
 c=Coefficient[Coefficient[Coefficient[zcCTSeries[[j]],EL,spec[[2]]],GS,spec[[3]]],zcEta,p];
 r=b+c;err=Abs[r]/Max[1,Abs[b],Abs[c]];
 zcAdd[spec[[1]]<>" "<>If[j==1,"scalar","pseudoscalar"]<>" eps^"<>ToString[p]<>" renormalized Zchi identity",
 NumericQ[err]&&TrueQ[err<10^-15]];
 AppendTo[zcRows,<|"channel"->spec[[1]],"projection"->If[j==1,"scalar","pseudoscalar"],"epsilon_power"->p,
 "bare_Zchi_combination"->zcComplex[b],"local_CT_combination"->zcComplex[c],"residual"->zcComplex[r],"scaled_error"->zcNumber[err]|>]
],{spec,{{"EW",3,0},{"QCD",1,2}}},{j,2},{p,{-1,0}}];
zcOmit=Table[Coefficient[Coefficient[Coefficient[zcBareSeries[[2]],EL,3],GS,0],zcEta,p],{p,{-1,0}}];
zcAdd["omitting_actual_local_CT_is_nonzero_at_CMS_point",And@@(NumericQ[#]&&TrueQ[Abs[#]>10^-10]&/@zcOmit)];
Put[<|"bare"->zcBareSeries,"counterterm"->zcCTSeries,"sum"->zcSum,
 "exact_CMS_CT_residual"->zcCMSResidual,"uncontinued_CT_residual"->zcRawResidual,
 "missing_BFM_field_relation"->zcWrongField|>,"zward_ct_numeric_evidence.m"];
zcReport["scope"]="Actual full one-loop on-shell Zhat/chihat bbbar Ward combination plus independently archived OS local counterterms through epsilon^0 at the original CMS point";
zcReport["point"]=<|"s_GeV2"->"6561","mb_GeV"->"4.18","mu_GeV"->"1"|>;
zcReport["acceptance_scaled_error"]="1e-15";zcReport["coefficient_checks"]=zcRows;
zcReport["CT_source"]=zcCTSource;zcReport["independent_masters"]=zcMasterRows;
zcReport["CMS_CT_adapter"]="Only diagonal bottom two-point field CT conjugates continued by frozen BBWardCMSFieldCT; not applied to scattering conjugates";
zcReport["BFM_field_relation"]="dZH1=-2 de1/EL+dSWsq1/sw^2+dMWsq1/mw^2, derived from installed model RenConst definitions";
zcReport["colour"]="Generated external bottom colour is fixed to 1,1; only archived two-index IndexDelta[o1,o2] and SUNT[o1,o2] identities are set to one, no final-colour sum";
zcReport["exact_CT_residual"]=ToString[#,InputForm]&/@zcCMSResidual;
zcReport["negative_omitted_CT"]=zcComplex/@zcOmit;
zcReport["limitations"]={"On-shell longitudinal scalar/pseudoscalar identity; not complete off-shell vertex form factors.",
 "Archived CT values are checked as supplied; this does not recreate their original generation card or prove all scheme metadata.",
 "1PI vertices/self energies omit reducible Higgs tadpole insertions consistently; Eq37 contains no separate TH term.",
 "Original model, CT files, Ahat Ward and neutral two-point evidence are unchanged."};
zcReport["passed"]=And@@Lookup[zcReport["checks"],"passed"];zcWrite[];
Exit[If[TrueQ[zcReport["passed"]],0,2]];
