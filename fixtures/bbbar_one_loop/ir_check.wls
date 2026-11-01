(* IR audit, with explicit negative controls. No fit to observed numerical poles. *)
ClearAll["Global`*"];
bbWork=Environment["HEP_BBBAR_IR_WORK"];
bbBaseline=Environment["HEP_BBBAR_BASELINE_WORK"];
SetDirectory[bbWork]; $HistoryLength=0;
bbStarted=AbsoluteTime[]; bbTolerance=10^-25;
bbReport=<|"passed"->False,"checks"->{},"tolerance"->ToString[InputForm[bbTolerance]]|>;
bbCheck[name_,value_]:=AppendTo[bbReport["checks"],<|"name"->name,"passed"->TrueQ[value]|>];
bbString[x_]:=ToString[InputForm[N[x,40]]];
bbComplex[x_]:=<|"real"->bbString[Re[x]],"imaginary"->bbString[Im[x]],"absolute_value"->bbString[Abs[x]]|>;
bbSource=Import[FileNameJoin[{bbBaseline,"source_manifest.json"}],"RawJSON"];
bbSectors=Get[FileNameJoin[{bbBaseline,"sector_series.m"}]];
Get[FileNameJoin[{Environment["HEP_AGENT_ROOT"],"fixtures","bbbar_one_loop","ir_operator.wl"}]];
(* Re-read the original Born because finite subtraction needs its epsilon dependence. *)
bbMasses={me->510998/1000000000,mm->10566/100000,ml->177686/100000,mt->17269/100,mb->418/100,
 mw->455053379865/5662350161-10973472751 I/10532049050,mwC->455053379865/5662350161+10973472751 I/10532049050,
 mz->411412685516/4512982949-12685777834 I/10172765829,mzC->411412685516/4512982949+12685777834 I/10172765829,mh->501/4};
bbCW=cw->N[mw/mz/.bbMasses,60]; bbSW=sw->N[Sqrt[1-cw^2]/.bbCW,60];
bbAngles={bbCW,bbSW,cwC->Conjugate[cw/.bbCW],swC->Conjugate[sw/.bbSW]};
bbBorn=Coefficient[N[Get[bbSource["components"]["born"]["4"]]/.IndexDelta[o1,o2]->1/.Get[bbSource["couplings"]]/.bbAngles/.bbMasses/.{s->6561,t->-956},60],EL,4];
bbCheck["Born full epsilon polynomial agrees with baseline at epsilon0",Abs[Coefficient[bbBorn,\[Epsilon],0]-Coefficient[bbSectors["born"],EL,4]]<bbTolerance];
bbCheck["Born has no omitted epsilon2 tail",PolynomialQ[bbBorn,\[Epsilon]]&&Exponent[bbBorn,\[Epsilon]]<=2];
bbIR=BBbarIRData[6561,-956,209/50,1,\[Epsilon],1];
bbQCDRaw=Coefficient[Coefficient[bbSectors["bottom_qcd_raw"],EL,4],GS,2];
bbQCDCT=Coefficient[Coefficient[bbSectors["bottom_field_ct"],EL,4],GS,2];
bbQCDExpected=Normal[Series[bbBorn bbIR["QCD"]["minimal_poles"]/(16 Pi^2),{\[Epsilon],0,0}]];
bbQCDRen=bbQCDRaw+bbQCDCT;
bbQCDRemainder=bbQCDRen-bbQCDExpected;
bbQCDPoles=Table[Coefficient[bbQCDRemainder,\[Epsilon],p],{p,-2,-1}];
bbCheck["QCD loop plus CT matches independent IR poles (joint UV/IR consistency)",And@@(NumericQ[#]&&Abs[#]<bbTolerance&/@bbQCDPoles)];
bbNoCT=Coefficient[bbQCDRaw-bbQCDExpected,\[Epsilon],-1];
bbWrongIRSign=Coefficient[bbQCDRen+bbQCDExpected,\[Epsilon],-1];
bbCheck["Negative control: omitting CT fails pole cancellation",NumericQ[bbNoCT]&&Abs[bbNoCT]>10^-6];
bbCheck["Negative control: reversing IR subtraction sign fails",NumericQ[bbWrongIRSign]&&Abs[bbWrongIRSign]>10^-6];

bbEWKeys={"bottom_ew_raw","electron_ew_raw","box_aaza_raw","box_zz_raw","box_ww_raw","bottom_field_ct","electron_field_ct","neutral_parameter_ct"};
bbEWKnown=Total[(Coefficient[Coefficient[bbSectors[#],EL,6],GS,0]&)/@bbEWKeys];
bbEWExpected=Normal[Series[bbBorn bbIR["EW"]["minimal_poles"]/(16 Pi^2),{\[Epsilon],0,0}]];
bbEWPartialRemainder=bbEWKnown-bbEWExpected;
bbEWDouble=Coefficient[bbEWPartialRemainder,\[Epsilon],-2];
bbEWSingle=Coefficient[bbEWPartialRemainder,\[Epsilon],-1];
bbCheck["EW universal double pole agrees (self-energy absent; no full EW claim)",NumericQ[bbEWDouble]&&Abs[bbEWDouble]<bbTolerance];
bbReport["result_summary"]=<|
 "point"->bbSource["point"],"observable"->"ordered loop-times-Born-conjugate interference; initial spins averaged, fixed external colour",
 "finite_scheme"->"minimal Laurent poles after stated S_epsilon convention, multiplying full d-dimensional Born",
 "qcd"-><|"coupling"->"EL^4 GS^2","joint_uv_ir_pole_consistency"->TrueQ[And@@(Abs[#]<bbTolerance&/@bbQCDPoles)],
   "residual_poles"->MapThread[<|"epsilon_power"->#1,"value"->bbComplex[#2]|>&,{{-2,-1},bbQCDPoles}],
   "finite_ordered_interference"->bbComplex[Coefficient[bbQCDRemainder,\[Epsilon],0]],
   "uv_independently_proven"->False,"helicity_amplitude_available"->False|>,
 "negative_controls"-><|"omit_ct_single_pole"->bbComplex[bbNoCT],"wrong_ir_sign_single_pole"->bbComplex[bbWrongIRSign]|>,
 "ew"-><|"coupling"->"EL^6","status"->"INCOMPLETE_MISSING_BARE_NEUTRAL_SELF_ENERGY",
   "double_pole_residual"->bbComplex[bbEWDouble],"single_pole_residual"->bbComplex[bbEWSingle],
   "finite_remainder_available"->False|>,
 "scope"->"QCD known subset closes against an independent IR operator if checks pass; EW diagnostic remains incomplete. No inclusive cross section or full helicity amplitude."|>;
Put[<|"QCDMinimalPoleRemainder"->bbQCDRemainder,"EWIncompleteDiagnostic"->bbEWPartialRemainder,"BornFullEpsilon"->bbBorn|>,FileNameJoin[{bbWork,"finite_remainders.m"}]];
bbReport["passed"]=And@@Lookup[bbReport["checks"],"passed"];
bbReport["elapsed_seconds"]=AbsoluteTime[]-bbStarted;
Export[FileNameJoin[{bbWork,"ir_check.json"}],bbReport,"RawJSON"];
Exit[If[TrueQ[bbReport["passed"]],0,1]];
