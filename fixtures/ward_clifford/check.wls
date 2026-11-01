(* No ABISS/FeynArts loading: independent algebra applied to immutable H15 data. *)
$HistoryLength=0;
cWork=Environment["HEP_CLIFFORD_WORK"];cSource=Environment["HEP_CLIFFORD_SOURCE"];
cReport=<|"passed"->False,"checks"->{}|>;
cStr[x_]:=ToString[x,InputForm];
cFail[msg_]:=(cReport["error"]=msg;Export[FileNameJoin[{cWork,"mathematical_report.json"}],cReport,"RawJSON"];Exit[2]);
cCheck[name_,x_]:=(cReport["checks"]=Append[cReport["checks"],<|"name"->name,"passed"->TrueQ[x]|>]);
cName[x_]:=If[Head[Head[x]]===Symbol,SymbolName[Head[x]],""];
cNames={"correct_scalar","correct_slash_p1","wrong_scalar","wrong_slash_p1"};
cData=Association@Table[name->Get[FileNameJoin[{cSource,name<>"_trace_diagnostic.wl"}]],{name,cNames}];
cProject[name_]:=cData[name]["projected_before_validation"];

(* Generic-d Clifford derivation uses A=k+p3,B=k-p4; no substitution into H15. *)
cQ=x1+x2;cR=2 x3-x1-x2;
cDelta=(s-2 mt^2+2 t)/2;
cTk=4(x3 (s-mt^2+t)/2+(mt^2-t)(x1+x2-x3)/2-s x1/2);
cExpected={(-4 I/3) 8 mt cQ ((d-2)cR+s-4 mt^2),
 (-4 I/3) 2 cQ ((2-d)cTk+8 mt^2 cDelta)};
cSPRules={SP[p1,q1]->x1,SP[p2,q1]->x2,SP[p3,q1]->x3};
cResiduals=Table[Together[(cProject[cNames[[i]]]/.cSPRules)-cExpected[[i]]],{i,2}];
cCheck["both_generic_d_Clifford_numerators_match_actual_trace",And@@(TrueQ[#===0]& /@ cResiduals)];
cReport["generic_d_residuals"]=cStr /@ cResiduals;
Put[<|"derived_expected_numerators"->cExpected,"actual_trace_residuals"->cResiduals|>,
 FileNameJoin[{cWork,"generic_clifford_comparison.wl"}]];

(* Independent Dirac representation, (+---), with explicit chiral projectors. *)
cId=IdentityMatrix[4];cZ=ConstantArray[0,{2,2}];
cSigma={{{0,1},{1,0}},{{0,-I},{I,0}},{{1,0},{0,-1}}};
cGamma=Prepend[(ArrayFlatten[{{cZ,#},{-#,cZ}}]& /@ cSigma),DiagonalMatrix[{1,1,-1,-1}]];
cEta={1,-1,-1,-1};cG5=I (Dot@@cGamma);
cCheck["explicit_gamma_Clifford_algebra",And@@Flatten[Table[
 cGamma[[a]].cGamma[[b]]+cGamma[[b]].cGamma[[a]]===2 KroneckerDelta[a,b] cEta[[a]] cId,
 {a,4},{b,4}]]];
cCheck["explicit_chiral_projectors",cG5.cG5===cId && And@@(TrueQ[#===ConstantArray[0,{4,4}]]& /@
 (cG5.# + #.cG5& /@ cGamma))];
cGenerators={{{0,1,0},{1,0,0},{0,0,0}},{{0,-I,0},{I,0,0},{0,0,0}},
 {{1,0,0},{0,-1,0},{0,0,0}},{{0,0,1},{0,0,0},{1,0,0}},
 {{0,0,-I},{0,0,0},{I,0,0}},{{0,0,0},{0,0,1},{0,1,0}},
 {{0,0,0},{0,0,-I},{0,I,0}},DiagonalMatrix[{1,1,-2}]/Sqrt[3]}/2;
cDot[a_List,b_List]:=a.(cEta b);
cSlash[v_List]:=Sum[cEta[[j]]v[[j]]cGamma[[j]],{j,4}];
cAsMatrix[x_]:=If[MatrixQ[x],x,x cId];
cPoints={
 <|"id"->"backward","energy"->5/4,"cosine"->-3/5,"loop"->{1/7,2/9,-1/5,1/11}|>,
 <|"id"->"central","energy"->5/4,"cosine"->0,"loop"->{2/7,-1/9,1/5,3/11}|>,
 <|"id"->"forward","energy"->13/12,"cosine"->3/5,"loop"->{-1/7,1/9,2/5,2/11}|>};
cNumericReports=Table[Module[{ee,cc,pp,vectors,ss,tt,loops,denominators,vector,eval,index,traceValue,
 values,actual,residuals,trace,kinematics},
 ee=point["energy"];cc=point["cosine"];pp=Sqrt[ee^2-1];loops=point["loop"];
 vectors={{ee,0,0,ee},{ee,0,0,-ee},{ee,pp Sqrt[1-cc^2],0,pp cc},
   {ee,-pp Sqrt[1-cc^2],0,-pp cc},loops};
 ss=4ee^2;tt=cDot[vectors[[1]]-vectors[[3]],vectors[[1]]-vectors[[3]]];
 kinematics=cDot[vectors[[1]],vectors[[1]]]===0 && cDot[vectors[[2]],vectors[[2]]]===0 &&
  cDot[vectors[[3]],vectors[[3]]]===1 && cDot[vectors[[4]],vectors[[4]]]===1 &&
  vectors[[1]]+vectors[[2]]===vectors[[3]]+vectors[[4]];
 denominators={cDot[loops,loops],cDot[loops+vectors[[3]],loops+vectors[[3]]]-1,
  cDot[loops-vectors[[4]],loops-vectors[[4]]]-1};
 vector[expr_]:=Total[MapThread[Times,{Coefficient[Expand[expr],#]& /@ {p1,p2,p3,p4,q1},vectors}]];
 index[x_,gluon_,colour_]:=If[IntegerQ[x],x,
  If[cName[x]==="Index",Switch[SymbolName[First[x]],"Gluon",gluon,"Colour",colour,
   _,cFail["Unexpected color index."]],cFail["Unrecognized color index."]]];
 eval[x_,lor_,gluon_,colour_]:=Module[{name=cName[x],args,matrices,scalars},Which[
  NumberQ[x],x,
  x===mt,1,
  MemberQ[{EL,GS,gAu},x],1,
  Head[x]===Plus,args=eval[#,lor,gluon,colour]& /@ List@@x;
    If[AnyTrue[args,MatrixQ],Total[cAsMatrix /@ args],Total[args]],
  Head[x]===Times,args=eval[#,lor,gluon,colour]& /@ List@@x;
    matrices=Select[args,MatrixQ];scalars=Select[args,!MatrixQ[#]&];
    If[Length[matrices]>1,cFail["Commuting Times contained several Dirac matrices."]];
    (Times@@scalars) If[matrices==={},1,First[matrices]],
  name==="DiracSlash",cSlash[vector[First[x]]],
  name==="DiracMatrix",If[Last[First[x]]=!=3,cFail["Unexpected uncontracted Lorentz index."]];cGamma[[lor]],
  name==="ChiralityProjector",(cId+First[x]cG5)/2,
  name==="SUNT",cGenerators[[index[x[[1]],gluon,colour],index[x[[2]],gluon,colour],index[x[[3]],gluon,colour]]],
  name==="NonCommutative",Dot@@(cAsMatrix[eval[#,lor,gluon,colour]]& /@ List@@x),
  name==="MatrixTrace",Tr[Dot@@(cAsMatrix[eval[#,lor,gluon,colour]]& /@ List@@x)],
  True,cFail["Unsupported actual trace object: "<>cStr[x]]]];
 values=Table[trace=cData[name]["trace_before_evaluation"];
  Total[Flatten[Table[cEta[[lor]]eval[trace,lor,gluon,colour],{lor,4},{gluon,8},{colour,3}]]],{name,cNames}];
 actual=Table[cProject[name]/.{SP[a_,b_]:>cDot[vector[a],vector[b]],mt->1,s->ss,t->tt,d->4},{name,cNames}];
 residuals=Together /@ (values-actual);
 Print["CLIFFORD_POINT ",point["id"]," residuals=",residuals];
 <|"point_id"->point["id"],"s"->cStr[ss],"t"->cStr[tt],"mass"->"1",
 "cosine"->cStr[cc],"loop_momentum"->(cStr /@ loops),"external_kinematics_exact"->TrueQ[kinematics],
 "loop_denominators_nonzero"->And@@(TrueQ[#=!=0]& /@ denominators),
 "projection_order"->cNames,"explicit_gamma_values"->(cStr /@ values),
 "actual_ABISS_trace_values"->(cStr /@ actual),"exact_residuals"->(cStr /@ residuals),
 "all_sampled_projections_nonzero"->And@@(TrueQ[#=!=0]& /@ values),
 "passed"->TrueQ[kinematics && And@@(TrueQ[#=!=0]& /@ denominators) &&
  And@@(TrueQ[#===0]& /@ residuals) && And@@(TrueQ[#=!=0]& /@ values)]|>
],{point,cPoints}];
cCheck["twelve_actual_trace_checks_against_independent_4x4_gammas",And@@Lookup[cNumericReports,"passed"]];
cReport["numeric_reports"]=cNumericReports;

(* Read saved Kira expressions without package contexts and impose d=4-2eps.
   This independently checks the b-attempt namespace issue, not just its flag. *)
cNegativeReports=Table[Module[{expr,physical,masters,coefficients,dimensionSymbols},
 expr=Get[FileNameJoin[{cSource,name<>"_reduced_dim4.m"}]];
 physical=Together[expr/.d->4-2 eps];
 dimensionSymbols=DeleteDuplicates[Cases[physical,z_Symbol/;SymbolName[z]==="d",Infinity]];
 masters=DeleteDuplicates[Cases[physical,userIntegral[__],Infinity]];
 coefficients=Together[Coefficient[physical,#]]& /@ masters;
 Put[<|"dimension_relation"->HoldForm[d->4-2eps],"physical_expression"->physical,
  "master_basis"->masters,"coefficients"->coefficients|>,FileNameJoin[{cWork,name<>"_physical_d.wl"}]];
 <|"name"->name,"dimension_relation"->"d=4-2 eps", "original_had_d"->!FreeQ[expr,d],
 "remaining_dimension_symbols"->(cStr /@ dimensionSymbols),"master_count"->Length[masters],
 "nonzero_master_coefficients"->Count[coefficients,x_/;x=!=0],
 "passed"->TrueQ[dimensionSymbols==={} && Length[masters]>0 && Or@@(TrueQ[#=!=0]& /@ coefficients)]|>
],{name,Drop[cNames,2]}];
cCheck["both_negative_controls_nonzero_after_physical_dimension_relation",And@@Lookup[cNegativeReports,"passed"]];
cReport["negative_control_reports"]=cNegativeReports;
cReport["scope"]="Independent generic-d projected Clifford formulas, twelve d=4 actual-trace comparisons, and physical-dimension negative controls; no new reduction";
cReport["source_directory"]=cSource;
cReport["passed"]=And@@Lookup[cReport["checks"],"passed"];
Export[FileNameJoin[{cWork,"mathematical_report.json"}],cReport,"RawJSON"];
Exit[If[TrueQ[cReport["passed"]],0,2]];
