(* Exact Z/chi Ward denominator reduction with independent scalar triangles retained.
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
(* The scalar triangle has p_b^2=p_bbar^2=mb^2. The substitution k->q-k
   exchanges its first two masses and the equal external legs. *)
bwTriangle[a_,b_,c_]/;!OrderedQ[{a,b}]:=bwTriangle[b,a,c];
bwLin[a_]:=Coefficient[a,p1]bwY+Coefficient[a,p2]bwZ;
bwShiftNum[n_,a_]:=Expand[n/.{bwX->bwX-2bwLin[a]+bwDot[a,a],bwY->bwY-bwDot[p1,a],bwZ->bwZ-bwDot[p2,a]}];
bwTensor[n_,props_List]:=Module[{a,b,q,ss,m0,m1,b0,b1,t0,t1,shifted,rules,result=0,power,coef,moment},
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
 denRules={bwX->bwD0+ma,bwY->(bwD0-bwDq+s+ma-mq)/2,bwZ->(bwD0-bwDb+ma-mc+mb^2)/2};
 poly=Expand[num/.denRules];
 If[!FreeQ[poly,bwX|bwY|bwZ],bwFail["Scalar products not eliminated by triangle denominators"]];
 denPolys={bwX-ma,bwX-2bwY+s-mq,bwX-2bwZ+mb^2-mc};
 terms=CoefficientRules[poly,{bwD0,bwDq,bwDb}];
 Do[{power,coef}=List@@term;coef=bwNormalize[coef];
  If[TrueQ[coef===0],Continue[]];
  left=Pick[props,power,0];rest=Times@@MapThread[Power,{denPolys,Max[0,#-1]&/@power}];
  result+=coef bwTensor[rest,left],{term,terms}];
 Together[result]];
bwNormalize[x_]:=FullSimplify[Together[x/.(2Pi)^a_:>2^a Pi^a]];
bwProjectReport=Import[FileNameJoin[{bwSource,"project_report.json"}],"RawJSON"];
bwNames=(#["object"]<>"_"<>ToString[#["diagram"]]&)/@bwProjectReport["records"];
bwNames=Select[bwNames,StringContainsQ[#,"bare"]&];
bwSENames=(#["object"]<>"_"<>ToString[#["diagram"]]<>"_"<>If[#["side"]==1,"plus","minus"]&)/@bwProjectReport["selfenergy_records"];
bwSENames=Select[bwSENames,StringContainsQ[#,"bare"]&];
bwReduced=<||>;
Do[Print["ZWARD_REDUCE ",name];data=bwRead[name<>"_channels.m"];
 bwCheck[name<>" D6/D8 exactly absent",And@@(TrueQ[#===0]&/@Flatten[data[[All,2;;3]]])];
 If[!TrueQ[Last[bwReport["checks"]]["passed"]],Put[data,"higher_dimension_remainder.m"];bwFail["Nonzero higher-dimensional channel cannot be discarded"]];
 bwReduced[name]=bwNormalize/@(bwReduce/@data[[All,1]]),{name,Join[bwNames,bwSENames]}];
bwCouplings=Get["/home/ziyanghuang/ABISS/Abiss-main/src/models/couplings_BGF.m"];
bwPhysical[x_]:=Module[{r,num,den},
 (* Actual mixed Z/chi source vertices contain explicit FeynArts CW/SW,
    while the named coupling file uses cw/sw. These are the same parameters. *)
 r=Together[x/.bwCouplings/.{CW->cw,SW->sw,CW2->cw^2,SW2->sw^2,
   CKM[3,3]->1,CKMC[3,3]->1}/.mw->cw mz];
 num=Numerator[r];den=Denominator[r];
 Factor[PolynomialRemainder[num,sw^2+cw^2-1,sw]/den]];
bwSum[prefix_]:=Total[Values[KeySelect[bwReduced,StringStartsQ[#,prefix]&]]];
bwZ=bwSum["Z_bare_"];bwChi=bwSum["chi_bare_"];
bwPlus=Total[Values[KeySelect[bwReduced,StringStartsQ[#,"fermion_selfenergy_bare_"]&&StringEndsQ[#,"_plus"]&]]];
bwMinus=Total[Values[KeySelect[bwReduced,StringStartsQ[#,"fermion_selfenergy_bare_"]&&StringEndsQ[#,"_minus"]&]]];
bwVertexCombination=bwZ-I mz bwChi;
bwRHSCombination=EL(bwPlus-bwMinus);
bwResidual=bwPhysical/@(bwVertexCombination+bwRHSCombination);
bwTree=bwPhysical/@(bwRead["Z_tree_1.m"]-I mz bwRead["chi_tree_1.m"]);
bwWithoutChi=bwPhysical/@(bwZ+bwRHSCombination);
bwWrongAxialPhase=bwPhysical/@(bwZ+I mz bwChi+bwRHSCombination);
bwCheck["tree_level_Zchi_phase_and_longitudinal_identity_exact",bwTree==={0,0}];
bwCheck["complete_bare_Zchi_Ward_scalar_residual_exact_zero",bwResidual[[1]]===0];
bwCheck["complete_bare_Zchi_Ward_pseudoscalar_residual_exact_zero",bwResidual[[2]]===0];
bwCheck["omitting_actual_chi_vertex_breaks_identity",AnyTrue[bwWithoutChi,#=!=0&]];
bwCheck["reversing_fixed_chi_phase_breaks_identity",AnyTrue[bwWrongAxialPhase,#=!=0&]];
bwCheck["nonzero_axial_selfenergy_rhs_retained",AnyTrue[bwPhysical/@bwRHSCombination,#=!=0&]];
bwCheck["no_triangle_erased_by_hand",!FreeQ[Values[bwReduced],_bwTriangle]];
Put[bwReduced,"reduced_diagrams.m"];
Put[<|"Z_vertex"->bwZ,"chi_vertex"->bwChi,"self_plus_with_right_axial_charge"->bwPlus,
 "self_minus_with_left_axial_charge"->bwMinus,"vertex_combination"->bwVertexCombination,
 "selfenergy_combination"->bwRHSCombination,"residual"->bwResidual,
 "tree_residual"->bwTree,"without_chi"->bwWithoutChi,"wrong_chi_phase"->bwWrongAxialPhase|>,"zward_reduced.m"];
bwReport["scope"]="Complete actual bare one-loop background Z/chi bbbar on-shell Ward identity, full scalar/pseudoscalar basis and ordered axial-charge bottom self energies; symbolic kinematics and masses";
bwReport["source"]="https://arxiv.org/pdf/hep-ph/9410338 Eq37, with Eq24 phases and actual tree-level Z/chi check";
bwReport["diagram_counts"]=<|"Z_vertex"->Length@Select[bwNames,StringStartsQ[#,"Z_bare_"]&],
 "chi_vertex"->Length@Select[bwNames,StringStartsQ[#,"chi_bare_"]&],"selfenergy_each_side"->Length[bwSENames]/2|>;
bwReport["exact_residual"]=ToString[#,InputForm]&/@bwResidual;
bwReport["tree_exact_residual"]=ToString[#,InputForm]&/@bwTree;
bwReport["negative_without_chi"]=ToString[#,InputForm]&/@bwWithoutChi;
bwReport["negative_wrong_chi_phase"]=ToString[#,InputForm]&/@bwWrongAxialPhase;
bwReport["independent_scalar_triangles_retained"]=Length@DeleteDuplicates@Cases[Values[bwReduced],_bwTriangle,Infinity];
bwReport["identity"]="q.VZ-i MZ Vchi + EL [S(pb)(gL PL+gR PR)-(gR PL+gL PR)S(-pbbar)]";
bwReport["limitations"]={"Bare identity only in this stage; CT, tadpole convention and renormalized identity require separate acceptance.",
 "External bottom pair on shell, nondegenerate scalar/pseudoscalar basis; not a complete off-shell three-point tensor proof.",
 "Quantum gauge xi=1; original packages and Ahat Ward evidence are unchanged."};
bwReport["passed"]=And@@Lookup[bwReport["checks"],"passed"];
bwReport["elapsed_seconds"]=N[AbsoluteTime[]-bwStart];
Export["reduce_report.json",bwReport,"RawJSON"];Exit[If[TrueQ[bwReport["passed"]],0,2]];
