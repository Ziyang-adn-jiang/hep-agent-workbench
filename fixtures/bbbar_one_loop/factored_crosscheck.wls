ClearAll["Global`*"];
fcWork=Environment["HEP_BBBAR_FACTORED_WORK"];
fcBaseline=Environment["HEP_BBBAR_BASELINE_WORK"];
SetDirectory[fcWork];$HistoryLength=0;
fcStarted=AbsoluteTime[];
fcReport=<|"passed"->False,"checks"->{},"sources"->{}|>;
fcWrite[]:=Export[FileNameJoin[{fcWork,"factored_crosscheck.json"}],fcReport,"RawJSON"];
fcCheck[name_,pass_]:=AppendTo[fcReport["checks"],<|"name"->name,"passed"->TrueQ[pass]|>];
fcFail[msg_]:=(fcReport["error"]=msg;fcWrite[];Print[msg];Exit[1]);
fcRead[p_]:=(AppendTo[fcReport["sources"],p];If[FileExistsQ[p],Get[p],fcFail["Missing source: "<>p]]);
fcText[x_]:=ToString[InputForm[N[x,40]]];
fcComplex[x_]:=<|"real"->fcText[Re[x]],"imaginary"->fcText[Im[x]]|>;
fcManifest=Import[FileNameJoin[{fcBaseline,"source_manifest.json"}],"RawJSON"];
fcBorn=fcRead[fcManifest["components"]["born"]["4"]];
fcBottomCT=fcRead[fcManifest["components"]["bottom_field_ct"]["4"]];
fcCTKeys={dZfL1[4,3,3],dZfR1[4,3,3]};
fcBornIdentity=Together[(fcBottomCT/.Thread[fcCTKeys->{1,1}])-fcBorn];
fcCheck["Unit left and right bottom field CT gives original Born exactly",TrueQ[fcBornIdentity===0]];
If[!TrueQ[fcBornIdentity===0],Put[fcBornIdentity,FileNameJoin[{fcWork,"ct_born_identity_residual.m"}]];fcFail["Unit-CT/Born identity failed; no extracted self-energy is accepted"]];
fcMasses={me->510998/1000000000,mm->10566/100000,ml->177686/100000,mt->17269/100,mb->418/100,
 mw->455053379865/5662350161-10973472751 I/10532049050,mwC->455053379865/5662350161+10973472751 I/10532049050,
 mz->411412685516/4512982949-12685777834 I/10172765829,mzC->411412685516/4512982949+12685777834 I/10172765829,mh->501/4};
fcCW=cw->N[mw/mz/.fcMasses,60];fcSW=sw->N[Sqrt[1-cw^2]/.fcCW,60];
fcAngles={fcCW,fcSW,cwC->Conjugate[cw/.fcCW],swC->Conjugate[sw/.fcSW]};
fcCouplings=fcRead[fcManifest["couplings"]];
fcColour={IndexDelta[o1,o2]->1,SUNT[o1,o2]->1,CKM[3,3]->1,CKMC[3,3]->1};
fcZeroOtherCT={dMWsq1->0,dMZsq1->0,dMf1[4,3]->0,dSWsq1->0,dZH1->0,dZe1->0};
fcSourceRoot="/mnt/WG1/j.fagnoni/EW_QCD_BFM_WORK/NNLO/factorizable/se1L+vtx1L_vtx1LCT/VV+eeV_bb1LCT";
fcMIRoot="/mnt/WG1/j.fagnoni/AMFlow/NNLO/factorizable/se1L+vtx1L_vtx1LCT/VV+eeV_bb1LCT";
fcChiral=<||>;
Do[
 fcParts=<||>;
 Do[
  Print["Extract ",group," D",dim];
  fcExpr=fcRead[FileNameJoin[{fcSourceRoot,group,"result_dim"<>ToString[dim]<>".m"}]]/.fcZeroOtherCT;
  fcRules=fcRead[FileNameJoin[{fcMIRoot,group,"s_6561_t_minus_956",If[dim==4,"masters","masters_dim6"],"MIs_rep.m"}]];
  fcCoefficients=Coefficient[fcExpr,#]&/@fcCTKeys;
  fcRemainder=Expand[fcExpr-Total[fcCTKeys fcCoefficients]];
  fcCheck[group<>" D"<>ToString[dim]<>" linear independent field-CT decomposition",TrueQ[fcRemainder===0]];
  If[!TrueQ[fcRemainder===0],Put[fcRemainder,FileNameJoin[{fcWork,"decomposition_residual.m"}]];fcFail["Factored source is not the assumed linear field-CT combination"]];
  fcNumerical=Table[
   fcMapped=coefficient/.fcRules;
   fcCheck[group<>" D"<>ToString[dim]<>" actual master coverage",FreeQ[fcMapped,_userIntegral]];
   If[!FreeQ[fcMapped,_userIntegral],fcFail["Unresolved factored master"]];
   fcValue=N[fcMapped/.fcColour/.fcCouplings/.fcAngles/.fcMasses/.{s->6561,t->-956,\[Mu]->1},60];
   Normal[Series[Coefficient[fcValue,EL,6],{\[Epsilon],0,0}]],
  {coefficient,fcCoefficients}];
  fcParts[ToString[dim]]=fcNumerical,
 {dim,{4,6}}];
 fcChiral[group]=fcParts,
 {group,{"VVnoeL+eeV_bb1LCT","VVeL_bb1LCT"}}];
fcNoE=Total[Flatten[Values[fcChiral["VVnoeL+eeV_bb1LCT"]]]];
fcElectronVacuum=Total[Flatten[Values[fcChiral["VVeL_bb1LCT"]]]];
fcBaselineSectors=Get[FileNameJoin[{fcBaseline,"sector_series.m"}]];
fcElectronVertex=Coefficient[fcBaselineSectors["electron_ew_raw"],EL,6];
fcExtractedSE=fcNoE+fcElectronVacuum-fcElectronVertex;
fcRows=Table[
 fcValue=Coefficient[fcExtractedSE,\[Epsilon],power];
 fcCheck["Extracted self-energy eps"<>ToString[power]<>" numeric",NumericQ[fcValue]];
 <|"epsilon_power"->power,"value"->fcComplex[fcValue]|>,{power,{-2,-1,0}}];
Put[<|"chiral_components"->fcChiral,"VVnoeLPlusElectronVertex"->fcNoE,"ElectronVacuumPolarization"->fcElectronVacuum,
 "ElectronVertexSubtracted"->fcElectronVertex,"ExtractedSelfEnergyCoefficientEL6"->fcExtractedSE|>,FileNameJoin[{fcWork,"extracted_selfenergy.m"}]];
fcReport["result_summary"]=<|"point"->fcManifest["point"],"coupling"->"EL^6","coefficients"->fcRows,
 "ct_to_born_identity"->"Exact symbolic zero for bottom field CT with dZL=dZR=1 minus original Born",
 "extraction"->"Separate coefficients of dZL and dZR, other CTs zero; sum VVnoeL+eeV and electron-vacuum sectors; subtract independent archived eeV",
 "no_fitted_multiplier"->True,"scope"->"Independent archived ordered-interference reference; not reconstructed helicity amplitudes or full Ward validation"|>;
fcReport["passed"]=And@@Lookup[fcReport["checks"],"passed"];
fcReport["elapsed_seconds"]=AbsoluteTime[]-fcStarted;
fcWrite[];
Exit[If[TrueQ[fcReport["passed"]],0,1]];
