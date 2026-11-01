(* Archived NLO sector audit. Does not claim a full scattering amplitude. *)
ClearAll["Global`*"];
bbWork = Environment["HEP_BBBAR_WORK"];
SetDirectory[bbWork];
$HistoryLength = 0;
bbStart = AbsoluteTime[];
bbManifest = Import[FileNameJoin[{bbWork,"source_manifest.json"}],"RawJSON"];
bbReport = <|"passed"->False,"checks"->{},"scope"->"Ordered Born interference sector baseline at s=6561,t=-956; missing bare neutral self-energy"|>;
bbCheck[name_,condition_] := AppendTo[bbReport["checks"],<|"name"->name,"passed"->TrueQ[condition]|>];
bbFail[msg_] := (bbReport["error"]=msg; bbReport["elapsed_seconds"]=AbsoluteTime[]-bbStart; Export[FileNameJoin[{bbWork,"baseline.json"}],bbReport,"RawJSON"]; Print[msg]; Exit[1]);
bbRead[path_] := If[FileExistsQ[path],Get[path],bbFail["Missing input: "<>path]];
bbString[x_] := ToString[InputForm[N[x,40]]];
bbComplex[x_] := <|"real"->bbString[Re[x]],"imaginary"->bbString[Im[x]]|>;
bbMasses={me->510998/1000000000,mm->10566/100000,ml->177686/100000,mt->17269/100,mb->418/100,
 mw->455053379865/5662350161-10973472751 I/10532049050,
 mwC->455053379865/5662350161+10973472751 I/10532049050,
 mz->411412685516/4512982949-12685777834 I/10172765829,
 mzC->411412685516/4512982949+12685777834 I/10172765829,mh->501/4};
bbCW=cw->N[mw/mz/.bbMasses,60];
bbSW=sw->N[Sqrt[1-cw^2]/.bbCW,60];
bbAngles={bbCW,bbSW,cwC->Conjugate[cw/.bbCW],swC->Conjugate[sw/.bbSW]};
bbCouplings=bbRead[bbManifest["couplings"]];
bbCT=bbRead[bbManifest["counterterms"]];
bbDerivedCT={dZe1->de1/EL,dSWsq1->-cw^2(dMWsq1/mw^2-dMZsq1/mz^2)};
bbKin={s->6561,t->-956,\[Mu]->1};
bbColour={IndexDelta[o1,o2]->1,SUNT[o1,o2]->1,CKM[3,3]->1,CKMC[3,3]->1};
bbMI4=Flatten[bbRead/@bbManifest["master_files"]["4"]];
bbMI6=Flatten[bbRead/@bbManifest["master_files"]["6"]];
(* These extra masters are explicitly s-only; t-dependent boxes always use the exact point files. *)
Do[
 bbData=bbRead[row["point"]]; bbProvenance=bbRead[row["provenance"]]; bbBoundary=bbRead[row["boundary"]];
 bbCheck["s-only table "<>row["topology"],TrueQ[bbData["S"]==6561]&&TrueQ[bbData["TSkipped"]]&&Length[bbBoundary]==Length[bbData["Values"]]];
 bbTuples=(List@@Head[First[#]]&)/@bbBoundary;
 bbKeys=(userIntegral[bbProvenance["Family"],bbProvenance["Mass"],Sequence@@#]&)/@bbTuples;
 bbMI4=Join[bbMI4,Thread[bbKeys->bbData["Values"]]],
 {row,bbManifest["s_only_tables"]}];
bbMI4=DeleteDuplicatesBy[bbMI4,First]; bbMI6=DeleteDuplicatesBy[bbMI6,First];
(* Additional D6 residues are independently supplied/checked in eev_dim6_pole_rules.wl. *)
bbResidueFile=FileNameJoin[{If[StringQ[Environment["HEP_CODE_ROOT"]],Environment["HEP_CODE_ROOT"],Environment["HEP_AGENT_ROOT"]],"fixtures","bbbar_one_loop","eev_dim6_pole_rules.wl"}];
If[FileExistsQ[bbResidueFile],Get[bbResidueFile],bbFail["D6 electron-vertex UV-residue contract is not yet supplied"]];
bbD6Reference=bbRead[bbManifest["eev_d6_reference"]];
bbResidueReference=BBbarEeVD6PoleRules[87362/5];
bbCheck["D6 analytic UV residues match independent original BC normalization",
 And@@Table[With[{delta=Coefficient[First[rule]/.bbD6Reference,\[Epsilon],-1]-Last[rule]},NumericQ[delta]&&Abs[N[delta,50]]<10^-50],{rule,bbResidueReference}]];
If[!And@@Lookup[bbReport["checks"],"passed"],bbFail["Master-table or D6-residue input checks failed"]];

bbSubstitute[expression_] := N[expression/.bbDerivedCT/.bbCT/.bbColour/.bbCouplings/.bbAngles/.bbMasses/.bbKin/.HoldForm[\[CapitalDelta]\[Alpha]had5/\[Alpha]]->bbHadronicDeltaAlphaOverAlpha,60];
bbRows={}; bbSeries=<||>; bbDimensionSeries=<||>;
Do[
 bbName=key; bbFiles=bbManifest["components"][key]; bbParts=<||>;
 Do[
  bbD=ToExpression[d]; bbExpression=bbRead[bbFiles[d]];
  bbMIs=DeleteDuplicates[Cases[bbExpression,_userIntegral,Infinity]];
  If[key=="electron_ew_raw"&&bbD==6,
   bbCheck["eeV D6 only needs UV residues",And@@(TrueQ[Limit[Coefficient[bbExpression,#],\[Epsilon]->0]==0]&/@bbMIs)]];
  bbMapped=If[key=="electron_ew_raw"&&bbD==6,
    Total[(SeriesCoefficient[Coefficient[bbExpression,#],{\[Epsilon],0,1}]*(#/.BBbarEeVD6PoleRules[6561]))&/@bbMIs],
    bbExpression/.If[bbD==4,bbMI4,bbMI6]];
  bbRemaining=DeleteDuplicates[Cases[bbMapped,_userIntegral,Infinity]];
  bbCheck[key<>" D"<>d<>" master coverage",bbRemaining=={}];
  If[bbRemaining=!={},bbReport["unresolved_masters"]=ToString[InputForm[bbRemaining]];bbFail["Unresolved MI in "<>key<>" D"<>d]];
  bbNumeric=bbSubstitute[bbMapped];
  bbCheck[key<>" D"<>d<>" external colour contracted",FreeQ[bbNumeric,_SUNT|_IndexDelta|_CKM|_CKMC]];
  bbParts[d]=Normal[Series[bbNumeric,{\[Epsilon],0,0}]],
 {d,Keys[bbFiles]}];
 bbDimensionSeries[key]=bbParts; bbSeries[key]=Total[Values[bbParts]];
 Do[
  {channel,elPower,gsPower,coupling}=bbChannelSpec;
  bbChannel=Coefficient[Coefficient[bbSeries[key],EL,elPower],GS,gsPower];
  If[!TrueQ[bbChannel==0],
   bbPowers=Table[
    bbValue=Coefficient[bbChannel,\[Epsilon],p];
    bbConstant=bbValue/.bbHadronicDeltaAlphaOverAlpha->0;
    bbHadronic=Coefficient[bbValue,bbHadronicDeltaAlphaOverAlpha];
    bbCheck[key<>" "<>channel<>" eps"<>ToString[p]<>" coefficients numeric",NumericQ[bbConstant]&&NumericQ[bbHadronic]];
    <|"epsilon_power"->p,"constant"->bbComplex[bbConstant],"hadronic_delta_alpha_over_alpha"->bbComplex[bbHadronic]|>,
   {p,-2,0}];
   AppendTo[bbRows,<|"sector"->key,"channel"->channel,"coupling"->coupling,"coefficients"->bbPowers|>]],
 {bbChannelSpec, {{"Born",4,0,"EL^4"},{"QCD",4,2,"EL^4 GS^2"},{"EW",6,0,"EL^6"}}}],
 {key,Keys[bbManifest["components"]]}];
Put[bbSeries,FileNameJoin[{bbWork,"sector_series.m"}]];
Put[bbDimensionSeries,FileNameJoin[{bbWork,"dimension_series.m"}]];
bbReport["result_summary"]=<|"process"->"e- e+ -> b bbar","observable"->"ordered Born interference","point"->bbManifest["point"],"sector_laurent_coefficients"->bbRows,
 "scope"->"Archived original NLO sectors excluding missing bare neutral self-energy; not full helicity amplitude",
 "normalization"->"Original ABISS loop measure and dimensional-shift coefficients; initial spins averaged, fixed external colour; no added Nc or 2Re",
 "hadronic_input"->"Coefficient of DeltaAlpha_had^(5)/alpha is retained symbolically",
 "missing_components"->bbManifest["missing_components"]|>;
bbReport["passed"]=And@@Lookup[bbReport["checks"],"passed"];
bbReport["elapsed_seconds"]=AbsoluteTime[]-bbStart;
Export[FileNameJoin[{bbWork,"baseline.json"}],bbReport,"RawJSON"];
Exit[If[TrueQ[bbReport["passed"]],0,1]];
