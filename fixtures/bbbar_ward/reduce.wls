(* Exact Ward-specific denominator cancellation and rank-one bubble reduction.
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
 Coefficient[a,p2]Coefficient[b,p2]mb^2+
 (Coefficient[a,p1]Coefficient[b,p2]+Coefficient[a,p2]Coefficient[b,p1])s/2];
bwB[ss_,aa_,bb_]:=With[{m=Sort[{aa,bb}]},bwBubble[ss,m[[1]],m[[2]]]];
bwLin[a_]:=Coefficient[a,p1]bwY+Coefficient[a,p2]bwZ;
bwShiftNum[n_,a_]:=Expand[n/.{bwX->bwX-2bwLin[a]+bwDot[a,a],bwY->bwY-bwDot[p1,a],bwZ->bwZ-bwDot[p2,a]}];
bwTensor[n_,props_List]:=Module[{a,b,q,ss,m0,m1,b0,b1,t0,t1,shifted,rules,result=0,power,coef,moment},
 If[props==={},Return[0]];
 If[Length[props]>2,bwFail["A scalar triangle survived actual longitudinal numerator cancellation"]];
 If[!And@@(Coefficient[#[[1]],q1]===1&/@props),bwFail["Unexpected loop routing coefficient"]];
 a=Expand[props[[1,1]]-q1];m0=props[[1,2]]^2;
 shifted=bwShiftNum[n,a];rules=CoefficientRules[shifted,{bwX,bwY,bwZ}];
 If[Length[props]==1,
  Do[{power,coef}=List@@rule;
   moment=Switch[power,{0,0,0},bwTadpole[m0],{1,0,0},m0 bwTadpole[m0],
    {0,1,0}|{0,0,1},0,_,bwFail["Unsupported tadpole numerator degree"]];result+=coef moment,{rule,rules}];Return[result]];
 b=Expand[props[[2,1]]-q1];m1=props[[2,2]]^2;q=Expand[b-a];ss=bwDot[q,q];
 If[TrueQ[ss===0],bwFail["Zero-invariant bubble requires a separate tensor limit"]];
 b0=bwB[ss,m0,m1];t0=bwTadpole[m0];t1=bwTadpole[m1];
 (* 2 k.q = D1-D0+m1^2-m0^2-q^2, an exact denominator identity. *)
 b1=(t0-t1+(m1-m0-ss)b0)/(2ss);
 Do[{power,coef}=List@@rule;
  moment=Switch[power,{0,0,0},b0,{1,0,0},t1+m0 b0,
   {0,1,0},bwDot[p1,q]b1,{0,0,1},bwDot[p2,q]b1,
   _,bwFail["Unexpected tensor numerator beyond k^2 and rank one"]];
  result+=coef moment,{rule,rules}];result];
bwReduce[expression_]:=Module[{a,pls,props,num,denRules,poly,terms,result=0,power,coef,left,rest,ma,mc,denPolys},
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
 ma=props[[1,2]]^2;mc=props[[3,2]]^2;
 If[props[[1,2]]=!=props[[2,2]],bwFail["Unequal outer masses need a different denominator adapter"]];
 denRules={bwX->bwD0+ma,bwY->(bwD0-bwDq+s)/2,bwZ->(bwD0-bwDb+ma-mc+mb^2)/2};
 poly=Expand[num/.denRules];
 If[!FreeQ[poly,bwX|bwY|bwZ],bwFail["Scalar products not eliminated by triangle denominators"]];
 denPolys={bwX-ma,bwX-2bwY+s-ma,bwX-2bwZ+mb^2-mc};
 terms=CoefficientRules[poly,{bwD0,bwDq,bwDb}];
 Do[{power,coef}=List@@term;coef=bwNormalize[coef];
  If[TrueQ[coef===0],Continue[]];
  left=Pick[props,power,0];rest=Times@@MapThread[Power,{denPolys,Max[0,#-1]&/@power}];
  If[Length[left]==3,Put[<|"source"->name,"coefficient"->coef,"polynomial"->poly|>,"triangle_remainder.m"]];
  result+=coef bwTensor[rest,left],{term,terms}];
 Together[result]];
bwNormalize[x_]:=FullSimplify[Together[x/.(2Pi)^a_:>2^a Pi^a]];
bwReduced=<||>;
Do[Print["WARD_REDUCE ",name];
 data=bwRead[name<>"_channels.m"];
 bwCheck[name<>" D6/D8 exactly absent",And@@(TrueQ[#===0]&/@Flatten[data[[All,2;;3]]])];
 If[!TrueQ[Last[bwReport["checks"]]["passed"]],bwFail["Higher dimensional remnants require integration, cannot discard"]];
 bwReduced[name]=bwNormalize/@(bwReduce/@data[[All,1]]),
 {name,Join[Table["vertex_bare_"<>ToString[i],{i,9}],
 Flatten[Table["fermion_selfenergy_bare_"<>ToString[i]<>"_"<>side,{i,7},{side,{"plus","minus"}}]]]}];
bwVertex=Total[bwReduced["vertex_bare_"<>ToString[#]]&/@Range[9]];
bwSelfPlus=Total[bwReduced["fermion_selfenergy_bare_"<>ToString[#]<>"_plus"]&/@Range[7]];
bwSelfMinus=Total[bwReduced["fermion_selfenergy_bare_"<>ToString[#]<>"_minus"]&/@Range[7]];
bwCouplingSource="/home/ziyanghuang/ABISS/Abiss-main/src/models/couplings_BGF.m";
bwCouplings=Get[bwCouplingSource];
bwPhysical[x_]:=Together[x/.bwCouplings/.{CKM[3,3]->1,CKMC[3,3]->1}];
bwResidual=bwPhysical/@(bwVertex+EL gAd(bwSelfPlus-bwSelfMinus));
bwCheck["complete on-shell scalar Ward residual exact zero",TrueQ[bwResidual[[1]]===0]];
bwCheck["complete on-shell pseudoscalar Ward residual exact zero",TrueQ[bwResidual[[2]]===0]];
bwCheck["bare electroweak longitudinal pseudoscalar is not zero",!TrueQ[bwPhysical[bwVertex[[2]]]===0]];
bwCTVertex=bwRead["vertex_ct_1.m"];
bwCTSelfPlus=bwRead["fermion_selfenergy_ct_1_plus.m"];
bwCTSelfMinus=bwRead["fermion_selfenergy_ct_1_minus.m"];
bwCTResidual=Simplify/@(bwCTVertex+EL gAd(bwCTSelfPlus-bwCTSelfMinus));
Put[bwReduced,"reduced_diagrams.m"];
Put[<|"vertex"->bwVertex,"self_plus"->bwSelfPlus,"self_minus"->bwSelfMinus,
 "bare_ward_residual"->bwResidual,"vertex_ct"->bwCTVertex,
 "model_se_ct_residual"->bwCTResidual|>,"ward_reduced.m"];
bwReport["scope"]="Complete model-generated one-loop Ahat bbbar on-shell longitudinal scalar/pseudoscalar Ward identity at symbolic s and masses; not an off-shell form-factor or full scattering-amplitude check";
bwReport["coupling_source"]=bwCouplingSource;
bwReport["bare_ward_residual"]=ToString[#,InputForm]&/@bwResidual;
bwReport["model_se_ct_residual"]=ToString[#,InputForm]&/@bwCTResidual;
bwReport["ct_cms_verified"]=False;
bwReport["reduction"]="Exact numerator/denominator cancellation, loop translation and independent rank-one bubble denominator identities; no Ward replacement rules";
bwReport["masters"]=ToString[#,InputForm]&/@DeleteDuplicates[Cases[Values[bwReduced],_bwTadpole|_bwBubble,Infinity]];
bwReport["passed"]=And@@Lookup[bwReport["checks"],"passed"];
bwReport["elapsed_seconds"]=N[AbsoluteTime[]-bwStart];
Export["reduce_report.json",bwReport,"RawJSON"];Exit[If[TrueQ[bwReport["passed"]],0,2]];
