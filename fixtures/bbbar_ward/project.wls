(* Actual full Ahat bbbar amplitudes projected on the scalar and pseudoscalar
   on-shell longitudinal basis. No electron current appears in this test. *)
$HistoryLength=0;bwStart=AbsoluteTime[];bwWork=Environment["HEP_PROBE_DIR"];
bwSource=Environment["HEP_WARD_SOURCE"];
bwRead[name_]:=Get[FileNameJoin[{bwSource,name}]];
SetDirectory[bwWork];bwReport=<|"passed"->False,"ward_verified"->False|>;
bwProgress[x_]:=(Print["BB_WARD_PROJECT ",x," ",N[AbsoluteTime[]-bwStart]];
 Export["progress.json",<|"stage"->x,"elapsed_seconds"->N[AbsoluteTime[]-bwStart]|>,"RawJSON"]);
bwFail[x_]:=(bwReport["error"]=x;Export["project_report.json",bwReport,"RawJSON"];Exit[2]);
bwHead[x_,name_]:=!AtomQ[x]&&Head[Head[x]]===Symbol&&SymbolName[Head[x]]===name;
bwOption[f_,s_]:=First@Cases[Options[f],Rule[k_,_]/;SymbolName[k]==s:>k];
Symbol["FeynArts`Discard"];Get[Environment["HEP_ABISS_PATH"]];
ABISS`SetPath[bwWork<>"/"];
ABISS`SetProcess[{FeynArts`V[10]}->{FeynArts`F[4,{3,1}],-FeynArts`F[4,{3,1}]}];
If[!DirectoryQ["input"],CreateDirectory["input"]];
Put[{ABISS`SP[p1,p1]->s,ABISS`SP[p2,p2]->mb^2,ABISS`SP[p3,p3]->mb^2},"input/kinematics.m"];
Export["input/integral_families.m","userLoopMomenta={q1};\nuserIntegralFamiliesNames={};\n","Text"];
ABISS`ImportInput[];
bwTree=First@bwRead["vertex_tree_amplitudes.m"];
bwTreeChains=Cases[bwTree,x_/;bwHead[x,"FermionChain"],Infinity];
If[Length[bwTreeChains]=!=1,bwFail["Tree did not contain a unique actual fermion chain"]];
bwParts=List@@First[bwTreeChains];bwChain=Head[First[bwTreeChains]];bwNC=Head[First[bwParts]];
bwCP=Head[First@Cases[bwTree,x_/;bwHead[x,"ChiralityProjector"],Infinity]];
bwFV=Head[First@Cases[bwRead["vertex_bare_amplitudes.m"],x_/;bwHead[x,"FourVector"],Infinity]];
bwSlash=Head[First@Cases[bwRead["vertex_bare_amplitudes.m"],x_/;bwHead[x,"DiracSlash"],Infinity]];
bwTests={bwChain[First[bwParts],bwNC[1],Last[bwParts]],
 bwChain[First[bwParts],bwNC[bwCP[1]-bwCP[-1]],Last[bwParts]]};
Put[bwTests,"basis_test_currents.m"];
(* Direct trace retains the actual full current, including all scalar coupling
   factors. AmpSquare did not close these artificial one-current projectors in
   attempt a1; the independent Gram check caught this before any Ward claim. *)
bwGenerators={{{0,1,0},{1,0,0},{0,0,0}},{{0,-I,0},{I,0,0},{0,0,0}},
 {{1,0,0},{0,-1,0},{0,0,0}},{{0,0,1},{0,0,0},{1,0,0}},
 {{0,0,-I},{0,0,0},{I,0,0}},{{0,0,0},{0,0,1},{0,1,0}},
 {{0,0,0},{0,0,-I},{0,I,0}},DiagonalMatrix[{1,1,-2}]/Sqrt[3]}/2;
bwColour[expr_]:=Module[{a=expr,sums},
 sums=DeleteDuplicates[Cases[a,x_/;bwHead[x,"SumOver"],Infinity]];
 a=a/.(x_/;bwHead[x,"SumOver"]):>1;
 Do[a=Total[Table[a/.First[sum]->ii,{ii,Last[sum]}]],{sum,sums}];
 a/.(x_/;bwHead[x,"SUNT"]&&And@@(IntegerQ/@List@@x)):>bwGenerators[[x[[1]],x[[2]],x[[3]]]]];
bwMomentumRules={FeynArts`FourMomentum[FeynArts`Incoming,1]->p1,
 FeynArts`FourMomentum[FeynArts`Outgoing,1]->p2,FeynArts`FourMomentum[FeynArts`Outgoing,2]->p3,
 FeynArts`FourMomentum[FeynArts`Internal,1]->q1,MB->mb,MT->mt,MH->mh,MZ->mz,MW->mw};
bwProject[expr_,j_Integer]:=Module[{a,trace,adjoint},
 a=bwColour[expr];adjoint=If[j==1,1,-(bwCP[1]-bwCP[-1])];
 a=a/.(c_/;bwHead[c,"FermionChain"]):>FeynArts`MatrixTrace[
   bwNC[bwSlash[p2]+mb],Sequence@@(List@@c)[[2;;-2]],bwNC[bwSlash[p3]-mb],bwNC[adjoint]];
 a=a/.bwMomentumRules;
 a=a/.(x_/;bwHead[x,"FourVector"]):>ABISS`SP[x[[1]],{ABISS`Private`FAIn[Last[x[[2]]]]}];
 a=a/.(x_/;bwHead[x,"MetricTensor"]):>ABISS`SP[{ABISS`Private`FAIn[Last[x[[1]]]]},{ABISS`Private`FAIn[Last[x[[2]]]]}];
 a=ABISS`ComputeTrace[bwTraceMarker a]/bwTraceMarker;
 a=Expand[a]/.ABISS`Private`momentumLaw/.ABISS`Private`userMandelstam/.ABISS`Private`userKinematics;
 a=a/.(x_/;bwHead[x,"FeynAmpDenominator"]):>Apply[ABISS`PropList,
   (List@@x)/.(y_/;bwHead[y,"PropagatorDenominator"]):>Global`KiraPropagator[y[[1]],y[[2]]]];
 a=Expand[a]/.ABISS`Private`toSPList;
 Collect[a,ABISS`PropList[__],Collect[#,ABISS`SPList[__],Together]&]];
bwGram=Table[Together[bwProject[bwTests[[i]],j]],{i,2},{j,2}];
Put[bwGram,"basis_gram.m"];
bwGramExpected={{2(s-4mb^2),0},{0,2s}};
bwGramDifference=Simplify[bwGram-bwGramExpected];
If[bwGramDifference=!={{0,0},{0,0}},bwFail["Actual scalar/pseudoscalar spin-sum Gram differs from expected nondegenerate basis"]];
bwContract[expr_,wrong_:False]:=expr/.(x_/;bwHead[x,"PolarizationVector"]&&Length[x]===3):>
 bwFV[If[wrong,FeynArts`FourMomentum[FeynArts`Outgoing,1]-FeynArts`FourMomentum[FeynArts`Outgoing,2],
 FeynArts`FourMomentum[FeynArts`Incoming,1]],x[[3]]];
bwUnresolved[x_]:=Cases[x,z_/;MemberQ[{"FermionChain","MatrixTrace","DiracSlash","DiracMatrix","ChiralityProjector",
 "SUNT","NonCommutative","GTr","InactiveGTr","PolarizationVector","MetricTensor","FourVector"},If[AtomQ[z],"",SymbolName[Head[z]]]],Infinity];
Do[If[!DirectoryQ[dir],CreateDirectory[dir]],{dir,{"projected","longitudinal_raw"}}];
bwRecords={};
Do[Module[{name,amps,raw,projections,channels},
 name=object;amps=bwRead[name<>"_amplitudes.m"];
 Do[
  bwProgress[name<>"_"<>ToString[i]];raw=bwContract[amps[[i]]];
  Put[raw,"longitudinal_raw/"<>name<>"_"<>ToString[i]<>".m"];
  projections=Table[bwProject[raw,j],{j,2}];
  Put[projections,"projected/"<>name<>"_"<>ToString[i]<>".m"];
  If[!And@@(bwUnresolved[#]==={}&/@projections),bwFail["Unresolved Dirac/color algebra in "<>name<>"_"<>ToString[i]]];
  channels=If[name=="vertex_bare",ABISS`ComputeDimRem/@projections,({#,0,0}&/@projections)];
  Put[channels,"projected/"<>name<>"_"<>ToString[i]<>"_channels.m"];
  AppendTo[bwRecords,<|"object"->name,"diagram"->i,"projection_leaf_counts"->(LeafCount/@projections),
   "projection_nonzero"->(#=!=0&/@projections),"channel_leaf_counts"->(Map[LeafCount,channels,{2}])|>];
 ,{i,Length[amps]}]],{object,{"vertex_tree","vertex_ct","vertex_bare"}}];
bwEmbedSelfEnergy[expr_,mom_]:=Module[{a},
 a=expr/.{FeynArts`FourMomentum[FeynArts`Incoming,1]->mom,
   FeynArts`FourMomentum[FeynArts`Outgoing,1]->mom};
 a/.(c_/;bwHead[c,"FermionChain"]):>bwChain[
   First[bwParts],Sequence@@(List@@c)[[2;;-2]],Last[bwParts]]];
bwSERecords={};
Do[Module[{amps,embedded,projected,channels,name},
 amps=bwRead[object<>"_amplitudes.m"];
 Do[Do[
  name=object<>"_"<>ToString[i]<>"_"<>If[side==1,"plus","minus"];
  bwProgress[name];
  embedded=bwEmbedSelfEnergy[amps[[i]],If[side==1,
    FeynArts`FourMomentum[FeynArts`Outgoing,1],-FeynArts`FourMomentum[FeynArts`Outgoing,2]]];
  Put[embedded,"longitudinal_raw/"<>name<>".m"];
  projected=Table[bwProject[embedded,j],{j,2}];
  Put[projected,"projected/"<>name<>".m"];
  If[!And@@(bwUnresolved[#]==={}&/@projected),bwFail["Unresolved self-energy Dirac/color algebra: "<>name]];
  channels=If[object=="fermion_selfenergy_bare",ABISS`ComputeDimRem/@projected,({#,0,0}&/@projected)];
  Put[channels,"projected/"<>name<>"_channels.m"];
  AppendTo[bwSERecords,<|"object"->object,"diagram"->i,"momentum"->If[side==1,"p_b","-p_bbar"],
    "projection_leaf_counts"->(LeafCount/@projected),"channel_leaf_counts"->Map[LeafCount,channels,{2}]|>];
 ,{side,2}],{i,Length[amps]}]],{object,{"fermion_selfenergy_bare","fermion_selfenergy_ct"}}];
(* One deliberately wrong momentum, retained as a negative control candidate.
   It is checked after integration; raw nonzero alone is not acceptance. *)
bwWrong=bwProject[bwContract[bwRead["vertex_bare_amplitudes.m"][[6]],True],1];
Put[bwWrong,"projected/wrong_q_Z_scalar.m"];
bwReport=<|"passed"->True,"ward_verified"->False,
 "scope"->"Projection only: complete on-shell longitudinal scalar/pseudoscalar basis for all generated Ahat bbbar diagrams",
 "basis"->{"ubar v","ubar gamma5 v"},"gram"->Map[ToString[#,InputForm]&,bwGram,{2}],
 "gram_determinant"->ToString[Factor[Det[bwGram]],InputForm],
 "basis_nondegenerate_at_target"->TrueQ[(Det[bwGram]/.{s->6561,mb->209/50})=!=0],
 "external_electron_current_used"->False,"gamma5"->"ABISS Kreimer trace, outgoing bottom reading point",
 "records"->bwRecords,"selfenergy_records"->bwSERecords,
 "bare_identity_routing"->"q.vertex + EL gAd (selfenergy(p_b) - selfenergy(-p_bbar)); phases retained from actual source amplitudes",
 "wrong_q_unintegrated_nonzero"->TrueQ[bwWrong=!=0],
 "elapsed_seconds"->N[AbsoluteTime[]-bwStart]|>;
Export["project_report.json",bwReport,"RawJSON"];Exit[0];
