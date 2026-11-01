(* Exact off-shell massless-electron neutral Ward denominator reduction.
   No Ward equation is supplied as a replacement rule. The original projected
   numerators determine every coefficient. Scalar bubbles/tadpoles remain free. *)
$HistoryLength=0;bwStart=AbsoluteTime[];bwWork=Environment["HEP_PROBE_DIR"];
bwSource=Environment["HEP_WARD_SOURCE"];SetDirectory[bwWork];
Symbol["FeynArts`Discard"];Get[Environment["HEP_ABISS_PATH"]];
bwReport=<|"passed"->False,"checks"->{}|>;
bwFail[msg_]:=(bwReport["error"]=msg;Export["reduce_report.json",bwReport,"RawJSON"];Exit[2]);
bwCheck[name_,x_]:=AppendTo[bwReport["checks"],<|"name"->name,"passed"->TrueQ[x]|>];
bwHead[x_,name_]:=!AtomQ[x]&&Head[Head[x]]===Symbol&&SymbolName[Head[x]]===name;
bwRead[name_]:=Get[FileNameJoin[{bwSource,"projected",name}]];
bwDot[a_,b_]:=Expand[Coefficient[a,p1]Coefficient[b,p1]s+
 Coefficient[a,p2]Coefficient[b,p2]x+
 (Coefficient[a,p1]Coefficient[b,p2]+Coefficient[a,p2]Coefficient[b,p1])(s+x-y)/2];
bwB[ss_,aa_,bb_]:=With[{m=Sort[{aa,bb}]},bwBubble[ss,m[[1]],m[[2]]]];
(* No outer-mass triangle symmetry: the two external legs have x != y. *)
bwLin[a_]:=Coefficient[a,p1]bwY+Coefficient[a,p2]bwZ;
bwShiftNum[n_,a_]:=Expand[n/.{bwX->bwX-2bwLin[a]+bwDot[a,a],bwY->bwY-bwDot[p1,a],bwZ->bwZ-bwDot[p2,a]}];
bwTensor[n_,props_List]:=Module[{a,b,q,ss,m0,m1,b0,b1,t0,t1,shifted,rules,result=0,power,coef,moment,delta,k2,l2,c00,c11},
 If[props==={},Return[0]];
 If[Length[props]==3,
  If[!FreeQ[n,bwX|bwY|bwZ],bwFail["Unreduced tensor triangle"]];
  Return[n bwTriangle[props[[1,2]]^2,props[[2,2]]^2,props[[3,2]]^2]]];
 If[Length[props]>3,bwFail["Unexpected integral multiplicity"]];
 If[!And@@(Coefficient[#[[1]],q1]===1&/@props),bwFail["Unexpected loop routing coefficient"]];
 a=Expand[props[[1,1]]-q1];m0=props[[1,2]]^2;
 shifted=bwShiftNum[n,a];rules=CoefficientRules[shifted,{bwX,bwY,bwZ}];
 If[Length[props]==1,
  Do[{power,coef}=List@@rule;
   moment=Switch[power,{0,0,0},bwTadpole[m0],{1,0,0},m0 bwTadpole[m0],
    {0,1,0}|{0,0,1},0,{2,0,0},m0^2 bwTadpole[m0],
    {0,2,0},bwDot[p1,p1]m0 bwTadpole[m0]/(4-2eps),
    {0,0,2},bwDot[p2,p2]m0 bwTadpole[m0]/(4-2eps),
    {0,1,1},bwDot[p1,p2]m0 bwTadpole[m0]/(4-2eps),
    {1,1,0}|{1,0,1},0,_,bwFail["Unsupported tadpole numerator degree"]];result+=coef moment,{rule,rules}];Return[result]];
 b=Expand[props[[2,1]]-q1];m1=props[[2,2]]^2;q=Expand[b-a];ss=bwDot[q,q];
 If[TrueQ[ss===0],bwFail["Zero-invariant bubble requires a separate tensor limit"]];
 b0=bwB[ss,m0,m1];t0=bwTadpole[m0];t1=bwTadpole[m1];
 (* 2 k.q = D1-D0+m1^2-m0^2-q^2, an exact denominator identity. *)
 b1=(t0-t1+(m1-m0-ss)b0)/(2ss);
 delta=m1-m0-ss;k2=t1+m0 b0;
 l2=(delta t0+(2ss-delta)t1+delta^2 b0)/4;
 c00=(k2-l2/ss)/(3-2eps);c11=(l2/ss-c00)/ss;
 Do[{power,coef}=List@@rule;
  moment=Switch[power,{0,0,0},b0,{1,0,0},t1+m0 b0,
   {0,1,0},bwDot[p1,q]b1,{0,0,1},bwDot[p2,q]b1,
   {0,2,0},bwDot[p1,p1]c00+bwDot[p1,q]^2 c11,
   {0,0,2},bwDot[p2,p2]c00+bwDot[p2,q]^2 c11,
   {0,1,1},bwDot[p1,p2]c00+bwDot[p1,q]bwDot[p2,q]c11,
   _,bwFail["Unexpected tensor numerator beyond k^2 and rank two"]];
  result+=coef moment,{rule,rules}];result];
bwReduce[expression_]:=Module[{a,pls,props,num,denRules,poly,terms,result=0,power,coef,left,rest,ma,mq,mc,denPolys},
 If[TrueQ[expression===0],Return[0]];
 a=expression/.(x_/;bwHead[x,"SPList"]):>Times@@x;
 (* Momentum conservation leaves only {p1,p2,q1}; multilinearity therefore
    makes every four-vector epsilon tensor here vanish exactly. *)
 a=Expand[a/.(x_/;bwHead[x,"Ep"]):>Distribute[x]];
 If[!FreeQ[a,x_/;bwHead[x,"Ep"]],bwFail["A Levi-Civita tensor survived the explicit momentum-conservation expansion"]];
 a=a/.(x_/;bwHead[x,"SP"]):>Switch[Sort[List@@x],{q1,q1},bwX,{p1,q1},bwY,{p2,q1},bwZ,
   _,bwFail["Unexpected scalar product "<>ToString[x,InputForm]]];
 pls=DeleteDuplicates[Cases[a,x_/;bwHead[x,"PropList"],Infinity]];
 If[pls==={},Return[a]];If[Length[pls]=!=1,bwFail["Multiple unseparated propagator lists"]];
 props=List@@First[pls];num=Expand[a/.First[pls]->1];
 If[Length[props]<=2,Return[Together[bwTensor[num,props]]]];
 If[Length[props]=!=3,bwFail["Unexpected propagator count"]];
 props=Table[With[{found=Select[props,Expand[#[[1]]-target]===0&]},
   If[Length[found]=!=1,bwFail["Unexpected triangle routing"]];First[found]],{target,{q1,q1-p1,q1-p2}}];
 ma=props[[1,2]]^2;mq=props[[2,2]]^2;mc=props[[3,2]]^2;
 denRules={bwX->bwD0+ma,bwY->(bwD0-bwDq+s+ma-mq)/2,bwZ->(bwD0-bwDb+ma-mc+x)/2};
 poly=Expand[num/.denRules];
 If[!FreeQ[poly,bwX|bwY|bwZ],bwFail["Scalar products not eliminated by triangle denominators"]];
 denPolys={bwX-ma,bwX-2bwY+s-mq,bwX-2bwZ+x-mc};
 terms=CoefficientRules[poly,{bwD0,bwDq,bwDb}];
 Do[{power,coef}=List@@term;coef=bwNormalize[coef];
  If[TrueQ[coef===0],Continue[]];
  left=Pick[props,power,0];rest=Times@@MapThread[Power,{denPolys,Max[0,#-1]&/@power}];
  result+=coef bwTensor[rest,left],{term,terms}];
 Together[result]];
bwNormalize[x_]:=FullSimplify[Together[x/.(2Pi)^a_:>2^a Pi^a]];
bwProjectReport=Import[FileNameJoin[{bwSource,"project_report.json"}],"RawJSON"];
bwCheck["actual_chi_bare_and_CT_zero_as_open_operators",TrueQ[bwProjectReport["all_actual_chi_bare_and_ct_amplitudes_exact_zero"]]];
bwRows=Select[bwProjectReport["records"],StringContainsQ[#["name"],"bare"]&];
bwSERows=Select[bwProjectReport["selfenergy_records"],#["kind"]=="bare"&];
bwNames=Join[Lookup[bwRows,"name"],Lookup[bwSERows,"name"]];bwReduced=<||>;
Do[Print["LEPTON_REDUCE ",name];data=bwRead[name<>"_channels.m"];
 bwCheck[name<>" D6/D8 exactly absent",And@@(TrueQ[#===0]&/@Flatten[data[[All,2;;3]]])];
 If[!TrueQ[Last[bwReport["checks"]]["passed"]],Put[data,"higher_dimension_remainder.m"];bwFail["Nonzero higher-dimensional channel cannot be discarded"]];
 bwReduced[name]=bwNormalize/@(bwReduce/@data[[All,1]]),{name,bwNames}];
bwCouplings=Get["/home/ziyanghuang/ABISS/Abiss-main/src/models/couplings_BGF.m"];
bwPhysical[v_]:=Module[{r,num,den},r=Together[v/.bwCouplings/.
 {CW->cw,SW->sw,CW2->cw^2,SW2->sw^2,ME->0,ME2->0,me->0}/.mw->cw mz];
 num=Numerator[r];den=Denominator[r];
 Factor[PolynomialRemainder[num,sw^2+cw^2-1,sw]/den]];
bwSum[prefix_]:=Total[Values[KeySelect[bwReduced,StringStartsQ[#,prefix]&]]];
bwEvidence=<||>;bwResults={};
Do[Module[{v,sp,sm,rhs,res,wrows,omitted,negative},
 v=bwSum[particle<>"_bare_"];
 sp=Total[Values[KeySelect[bwReduced,StringStartsQ[#,"SE_"<>particle<>"_bare_"]&&StringEndsQ[#,"_plus"]&]]];
 sm=Total[Values[KeySelect[bwReduced,StringStartsQ[#,"SE_"<>particle<>"_bare_"]&&StringEndsQ[#,"_minus"]&]]];
 rhs=EL If[particle=="A",gAl,1](sp-sm);res=bwPhysical/@(v+rhs);
 wrows=Select[bwRows,#["object"]==particle<>"_bare"&&TrueQ[#["contains_W_neutrino_sector"]]&];
 omitted=Total[Lookup[bwReduced,Lookup[wrows,"name"]]];
 negative=bwPhysical/@(v-omitted+rhs);
 Do[bwCheck[particle<>" full offshell chiral trace "<>ToString[j]<>" exact",res[[j]]===0],{j,4}];
 bwCheck[particle<>" actual offshell selfenergy RHS nonzero",AnyTrue[bwPhysical/@rhs,#=!=0&]];
 bwCheck[particle<>" deleting actual W-neutrino vertex sector breaks Ward",Length[wrows]>0&&AnyTrue[negative,#=!=0&]];
 bwEvidence[particle]=<|"vertex"->v,"self_plus"->sp,"self_minus"->sm,"selfenergy_rhs"->rhs,"residual"->res,
 "omitted_W_vertex_names"->Lookup[wrows,"name"],"omitted_W_residual"->negative|>;
 AppendTo[bwResults,<|"particle"->particle,"exact_residual"->(ToString[#,InputForm]&/@res),
 "omitted_W_vertex_names"->Lookup[wrows,"name"],"negative_control_nonzero_components"->Count[negative,z_/;z=!=0]|>]
],{particle,{"A","Z"}}];
(* Local analytic continuation is limited to the generated diagonal electron
   field CT. It never changes scattering-amplitude complex conjugates. *)
bwCMS[v_]:=v/.{Conjugate[dZfL1[2,1,1]]->dZfL1[2,1,1],Conjugate[dZfR1[2,1,1]]->dZfR1[2,1,1]};
bwCTResults={};
Do[Module[{v,sp,sm,rhs,raw,res},v=bwRead[particle<>"_ct_1.m"];
 sp=bwRead["SE_"<>particle<>"_ct_1_plus.m"];sm=bwRead["SE_"<>particle<>"_ct_1_minus.m"];
 rhs=EL If[particle=="A",gAl,1](sp-sm);raw=bwPhysical/@(v+rhs);res=bwPhysical/@bwCMS[raw];
 Do[bwCheck[particle<>" CMS local CT chiral trace "<>ToString[j]<>" exact",res[[j]]===0],{j,4}];
 bwCheck[particle<>" Hermitian uncontinued field CT negative control",AnyTrue[raw,#=!=0&]];
 bwEvidence[particle<>"_CT"]=<|"vertex"->v,"selfenergy_rhs"->rhs,"raw_residual"->raw,"CMS_residual"->res|>;
 AppendTo[bwCTResults,<|"particle"->particle,"exact_residual"->(ToString[#,InputForm]&/@res),
 "uncontinued_nonzero_components"->Count[raw,z_/;z=!=0]|>]
],{particle,{"A","Z"}}];
Put[bwReduced,"reduced_diagrams.m"];Put[bwEvidence,"lepton_ward_exact_evidence.m"];
bwReport["scope"]="Complete freshly generated massless open-electron Ahat/Zhat/chihat one-loop Ward operators off shell plus local CMS field-CT identities; symbolic invariants and masses";
bwReport["kinematics"]=<|"incoming_q_squared"->"s","electron_leg_squared"->"x","positron_leg_squared"->"y","electron_mass"->"0"|>;
bwReport["identity"]="q.VA+EL*gAl*(S(p2)-S(-p3))=0; q.VZ+EL*[S(p2)(gL PL+gR PR)-(gR PL+gL PR)S(-p3)]=0; actual Vchi=0";
bwReport["basis"]={"slash(p2) PL","slash(p2) PR","slash(p3) PL","slash(p3) PR"};
bwReport["bare_results"]=bwResults;bwReport["CT_results"]=bwCTResults;
bwReport["on_shell_consequence"]="At x=y=0 the remaining slash(p2)/slash(p3) chiral structures annihilate massless external spinors. Acceptance uses stronger off-shell SE matching and omitted-W controls, not merely the on-shell zero.";
bwReport["limitations"]={"Quantum gauge xi=1; no gauge-parameter scan.","Closed electron vacuum-polarization masses are outside this generator and remain untouched.","Local symbolic CT consistency, not a separate numerical reconstruction of electron OS constants.","Massless scaleless self energies must not be interpreted as separately vanishing UV and IR poles.","This is a vertex/selfenergy node check, not a proof of full scattering box gauge-parameter independence."};
bwReport["passed"]=And@@Lookup[bwReport["checks"],"passed"];bwReport["elapsed_seconds"]=N[AbsoluteTime[]-bwStart];
Export["reduce_report.json",bwReport,"RawJSON"];Exit[If[TrueQ[bwReport["passed"]],0,2]];
