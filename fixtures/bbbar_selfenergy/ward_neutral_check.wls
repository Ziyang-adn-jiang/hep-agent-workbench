(* Exact neutral BFM identities, phases fixed by hep-ph/9410338 Eq24.
   q on the incoming vector leg, -q on the other all-incoming leg.
   No changes to the frozen AA check or numerical reference integrator. *)
$HistoryLength=0;nwStart=AbsoluteTime[];
nwWork=Environment["HEP_PROBE_DIR"];SetDirectory[nwWork];
nwReport=<|"passed"->False,"checks"->{}|>;
nwAdd[name_,v_]:=AppendTo[nwReport["checks"],<|"name"->name,"passed"->TrueQ[v]|>];
nwWrite[]:=(nwReport["elapsed_seconds"]=N[AbsoluteTime[]-nwStart];Export["check_report.json",nwReport,"RawJSON"]);
nwFail[x_]:=(nwReport["error"]=x;nwWrite[];Print[x];Exit[2]);
nwHead[x_,name_]:=!AtomQ[x]&&Head[Head[x]]===Symbol&&SymbolName[Head[x]]==name;
nwIndex[x_]:=nwHead[x,"Index"]&&Length[x]==2&&Head[x[[1]]]===Symbol&&SymbolName[x[[1]]]=="Lorentz";
nwExternal[x_]:=nwIndex[x]&&MemberQ[nwExternalIds,x[[2]]];
Symbol["FeynArts`Discard"];Get[Environment["HEP_ABISS_PATH"]];ABISS`SetPath[nwWork<>"/"];
nwGeneration=Import["generate_report.json","RawJSON"];
If[!TrueQ[nwGeneration["passed"]],nwFail["Fresh generation did not pass"]];
nwNames=Lookup[nwGeneration["objects"],"object"];
nwAll=AssociationMap[Get[#<>"_amplitudes.m"]&,nwNames];
nwDS=Head[First@Cases[Values[nwAll],z_/;nwHead[z,"DiracSlash"],Infinity]];
nwFV=Head[First@Cases[Values[nwAll],z_/;nwHead[z,"FourVector"],Infinity]];
nwCouplings=Get["/home/ziyanghuang/ABISS/Abiss-main/src/models/couplings_BGF.m"];
nwFromFA={CW->cw,SW->sw,CW2->cw^2,SW2->sw^2,MW->mw,MW2->mw^2,MZ->mz,MZ2->mz^2,
 MH->mh,MH2->mh^2,ME->me,ME2->me^2,MM->mm,MM2->mm^2,ML->ml,ML2->ml^2,
 MU->mu,MU2->mu^2,MC->mc,MC2->mc^2,MD->md,MD2->md^2,MS->ms,MS2->ms^2,
 MT->mt,MT2->mt^2,MB->mb,MB2->mb^2};
nwPrefactor=I \[Mu]^(4-d)/(2Pi)^d;
ABISS`SP[nwQ,nwQ]=nwS;ABISS`SP[nwK,nwK]=nwK2;ABISS`SP[nwK,nwQ]=nwKQ;
nwMomentumRules={
 (x_/;nwHead[x,"FourMomentum"]&&Length[x]==2&&MemberQ[{"Incoming","Outgoing"},SymbolName[x[[1]]]]):>nwQ,
 (x_/;nwHead[x,"FourMomentum"]&&Length[x]==2&&SymbolName[x[[1]]]=="Internal"&&x[[2]]==1):>nwK};
nwContract[expr_]:=Module[{x},x=expr/.nwMomentumRules;
 x=x/.(z_/;nwHead[z,"DiracMatrix"]&&Length[z]==1&&nwExternal[z[[1]]]):>nwDS[nwQ];
 x=x/.(z_/;nwHead[z,"FourVector"]&&Length[z]==2&&nwExternal[z[[2]]]):>ABISS`SP[z[[1]],nwQ];
 x=x/.(z_/;nwHead[z,"MetricTensor"]&&Length[z]==2&&nwExternal[z[[1]]]&&nwExternal[z[[2]]]):>nwS;
 x=x/.(z_/;nwHead[z,"MetricTensor"]&&Length[z]==2&&nwExternal[z[[1]]]&&!nwExternal[z[[2]]]):>nwFV[nwQ,z[[2]]];
 x=x/.(z_/;nwHead[z,"MetricTensor"]&&Length[z]==2&&!nwExternal[z[[1]]]&&nwExternal[z[[2]]]):>nwFV[nwQ,z[[1]]];
 x=ABISS`ComputeTrace[nwMarker x]/nwMarker;
 x=x/.(z_/;nwHead[z,"FourVector"]&&Length[z]==2):>ABISS`SP[z[[1]],z[[2]]];
 x=x/.(z_/;nwHead[z,"MetricTensor"]&&Length[z]==2):>ABISS`SP[z[[1]],z[[2]]];
 x=x/.(z_/;nwHead[z,"SumOver"]&&Length[z]==2):>z[[2]];
 x=Expand[x];
 If[!FreeQ[x,z_/;MemberQ[{"DiracMatrix","DiracSlash","MatrixTrace","NonCommutative","ChiralityProjector","FourVector","MetricTensor","Index","GTr","InactiveGTr","SP4","Ep","InactiveEp"},If[AtomQ[z],"",SymbolName[Head[z]]]]],
  Put[x,"failed_contraction.m"];nwFail["Unresolved actual trace or Lorentz algebra"]];x];
nwA[0]=0;nwB[a_,b_]/;!OrderedQ[{a,b}]:=nwB[b,a];
(* Unequal-mass generalization, with D1=(k-q)^2-m1^2 and delta=s+m0^2-m1^2.
   The l^2 moment follows by expanding (D0-D1+delta)^2/4. *)
nwIntegrate[poly_,m0_,m1_,count_]:=Module[{rules,value=0,powers,c,moment,delta=nwS+m0^2-m1^2},
 If[!PolynomialQ[poly,{nwK2,nwKQ}],nwFail["Nonpolynomial numerator"]];
 rules=CoefficientRules[poly,{nwK2,nwKQ}];
 Do[powers=First[term];c=Last[term];
 moment=If[count==2,Switch[powers,
  {0,0},nwB[m0,m1],{1,0},nwA[m1]+m0^2 nwB[m0,m1],
  {0,1},(nwA[m1]-nwA[m0]+delta nwB[m0,m1])/2,
  {0,2},((2nwS+delta)nwA[m1]-delta nwA[m0]+delta^2 nwB[m0,m1])/4,
  _,nwFail["Unsupported bubble tensor rank"]],
 Switch[powers,{0,0},nwA[m0],{1,0},m0^2 nwA[m0],{0,1},0,
  {0,2},nwS m0^2 nwA[m0]/d,_,nwFail["Unsupported tadpole tensor rank"]]];
 value+=c moment,{term,rules}];Together[value]];
(* Holomorphic bare SM parameter relations; valid after CMS continuation.
   No conjugation of masses occurs in a 1PI function. *)
nwReduce[x_]:=Module[{rat=Together[x/.mw->cw mz],num,den},
 num=Numerator[rat];den=Denominator[rat];
 Factor[PolynomialRemainder[num,sw^2+cw^2-1,sw]/den]];
nwRows={};nwIntegrated=<||>;nwPolys=<||>;nwCounts=<||>;
Do[Module[{amps,values={},polys={},counts={},expr,den,props,count,m0,m1,poly,value},
 amps=nwAll[name];nwExternalIds=Switch[name,"AZ"|"ZZ",{1,2},"Achi"|"AH"|"Zchi",{1},_,{}];
 Do[Print["NEUTRAL_CHECK ",name," ",i];expr=amps[[i]]/.nwFromFA;
 den=Cases[expr,x_/;nwHead[x,"FeynAmpDenominator"],{0,Infinity}];
 If[Length[den]!=1,nwFail["Expected one denominator product"]];
 props=(List@@First[den])/.nwMomentumRules;count=Length[props];
 If[!MemberQ[{1,2},count],nwFail["Unexpected actual propagator count"]];
 If[props[[1,1]]=!=nwK||(count==2&&Expand[props[[2,1]]-nwK+nwQ]=!=0),nwFail["Unexpected bubble routing"]];
 m0=props[[1,2]];m1=If[count==2,props[[2,2]],m0];
 poly=nwContract[expr/.First[den]->1];
 poly=Expand[FullSimplify[poly/nwPrefactor,Assumptions->Element[d,Reals]]/.nwCouplings];
 If[!FreeQ[poly,_ABISS`SP],Put[poly,"failed_scalar_product.m"];nwFail["Unresolved scalar product"]];
 value=nwIntegrate[poly,m0,m1,count];
 AppendTo[values,value];AppendTo[polys,poly];AppendTo[counts,count];
 AppendTo[nwRows,<|"object"->name,"index"->i,"denominator_count"->count,
 "masses"->ToString[{m0,m1},InputForm],"numerator"->ToString[poly,InputForm],
 "integrated"->ToString[value,InputForm]|>],{i,Length[amps]}];
 nwIntegrated[name]=values;nwPolys[name]=polys;nwCounts[name]=counts;
 Put[<|"values"->values,"numerators"->polys,"denominator_counts"->counts|>,name<>"_integrated.m"]
],{name,nwNames}];
nwTotals=Map[nwReduce[Total[#]]&,nwIntegrated];
(* With the common prefactor removed from every loop object, Eq24 gives
   SigmaL=i Gamma_qq/s; SigmaZchi=-i Gamma_q/s;
   Sigma_chichi=-i Gamma_chichi; T=-i Gamma_H.
   Therefore Eq29 is Gamma_ZZ+ i mz Gamma_Zchi=0, and Eq30 is
   Gamma_Zchi-i mz Gamma_chichi+i EL/(2cw sw)Gamma_H=0. *)
nwResiduals=<|"AZ"->nwTotals["AZ"],"Achi"->nwTotals["Achi"],"AH"->nwTotals["AH"],
 "ZZ_Zchi"->nwReduce[nwTotals["ZZ"]+I mz nwTotals["Zchi"]],
 "Zchi_chichi_H_tadpole"->nwReduce[nwTotals["Zchi"]-I mz nwTotals["chichi"]+I EL/(2cw sw)nwTotals["TH"]]|>;
Do[nwAdd[name<>"_exact_Ward_identity",nwResiduals[name]===0],{name,Keys[nwResiduals]}];
nwAZNoSeagull=nwReduce[Total[Pick[nwIntegrated["AZ"],nwCounts["AZ"],2]]];
nwNoTadpole=nwReduce[nwTotals["Zchi"]-I mz nwTotals["chichi"]];
nwWrongPhase=nwReduce[nwTotals["ZZ"]-I mz nwTotals["Zchi"]];
nwAdd["AZ_actual_seagull_omission_negative_control",nwAZNoSeagull=!=0];
nwAdd["explicit_H_tadpole_omission_negative_control",nwNoTadpole=!=0&&nwTotals["TH"]=!=0];
nwAdd["wrong_Zchi_phase_negative_control",nwWrongPhase=!=0];
nwAdd["all_actual_objects_integrated",Length[nwRows]==Total[Lookup[nwGeneration["objects"],"count"]]];
nwEvidence=<|"totals"->nwTotals,"residuals"->nwResiduals,"per_diagram"->nwIntegrated,
 "AZ_without_seagulls"->nwAZNoSeagull,"without_H_tadpole"->nwNoTadpole,"wrong_Zchi_phase"->nwWrongPhase|>;
Put[nwEvidence,"neutral_ward_exact_evidence.m"];
nwReport["scope"]="Fresh complete bare neutral BFM 1PI two-point Ward identities with separate explicit Higgs tadpole, xiQ=1";
nwReport["source"]="https://arxiv.org/pdf/hep-ph/9410338 Eq24--30 and Appendix A22,A26,A28";
nwReport["objects"]=nwGeneration["objects"];nwReport["diagrams"]=nwRows;
nwReport["exact_residuals"]=Map[ToString[#,InputForm]&,nwResiduals];
nwReport["negative_controls"]=Map[ToString[#,InputForm]&,KeyTake[nwEvidence,{"AZ_without_seagulls","without_H_tadpole","wrong_Zchi_phase"}]];
nwReport["phase_convention"]="Incoming vector momentum q; paper Eq24, model ZchiH and chifermion tree couplings agree; no fitted sign";
nwReport["CMS"]="Holomorphic bare identities with mw=cw mz and cw^2+sw^2=1; no mass conjugation";
nwReport["tadpole"]="Bare 1PI two-point functions exclude reducible tadpole insertions; explicit one-point TH retained. No PRTS renormalized-T=0 substitution.";
nwReport["limitations"]={"One-loop bare neutral identities, quantum xi=1, not a parameter scan.","This does not by itself validate all amplitude vertices, boxes, counterterms, or charged W identities.","All A0/B0 values remain symbolic; no fit to numerical poles or counterterms."};
nwReport["passed"]=And@@Lookup[nwReport["checks"],"passed"];nwWrite[];
Exit[If[TrueQ[nwReport["passed"]],0,2]];
