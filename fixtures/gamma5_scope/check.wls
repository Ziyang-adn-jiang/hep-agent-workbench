(* Limited odd-gamma5 closed-loop check, not a general scheme conversion. *)
$HistoryLength=0;gcStart=AbsoluteTime[];gcRoot=Environment["HEP_AGENT_ROOT"];gcWork=Environment["HEP_PROBE_DIR"];SetDirectory[gcWork];
Symbol["FeynArts`Discard"];Get[gcRoot<>"/vendor/FeynArts-3.12/FeynArts.m"];
gcFA=Get[Environment["HEP_GAMMA5_SOURCE"]<>"/ew_feynarts.m"];
gcTraces=Cases[gcFA,_MatrixTrace,Infinity];gcLengths=Length[List@@#]&/@gcTraces;
gcSlashMom=Flatten[Cases[#,DiracSlash[x_]:>Expand[x],Infinity]&/@gcTraces];
gcChecks={};gcCheck[n_,x_]:=AppendTo[gcChecks,<|"name"->n,"passed"->TrueQ[x]|>];
gcCheck["actual complete source has 219 diagrams and 107 closed traces",Length[gcFA]==219&&Length[gcTraces]==107];
gcCheck["closed traces have 36 one-point and 71 two-point forms",Count[gcLengths,2]==36&&Count[gcLengths,4]==71];
gcCheck["each trace alternates one or two fermion numerators and vertices",And@@Table[
 With[{a=List@@tr},And@@Flatten[Table[{Count[a[[j]],_DiracSlash,Infinity]==1,FreeQ[a[[j+1]],_DiracSlash]}, {j,1,Length[a],2}]]],{tr,gcTraces}]];
gcCheck["each closed-loop vertex has at most one gamma matrix",And@@Flatten[Table[
 With[{a=List@@tr},Table[And@@Cases[a[[j]],n_NonCommutative:>(Count[n,_DiracMatrix,Infinity]<=1),Infinity],{j,2,Length[a],2}]],{tr,gcTraces}]]];
gcCheck["two-point traces depend on a single external total momentum",And@@Table[
 Together[Coefficient[x,FourMomentum[Outgoing,1]]-Coefficient[x,FourMomentum[Outgoing,2]]]==0&&
 FreeQ[x/.{FourMomentum[Internal,1]->gcQ,FourMomentum[Outgoing,1]->gcP/2,FourMomentum[Outgoing,2]->gcP/2},_FourMomentum],{x,gcSlashMom}]];
gcSigma={{{0,1},{1,0}},{{0,-I},{I,0}},{{1,0},{0,-1}}};gcG={DiagonalMatrix[{1,1,-1,-1}]};
Do[AppendTo[gcG,ArrayFlatten[{{ConstantArray[0,{2,2}],sigma},{-sigma,ConstantArray[0,{2,2}]}}]],{sigma,gcSigma}];
gcG5=I (Dot@@gcG);gcUnit=IdentityMatrix[4];gcMetric={1,-1,-1,-1};gcQs=Array[gcQv,4];gcPs=Array[gcPv,4];gcNs=Array[gcNv,4];
gcSlash[v_]:=Sum[gcMetric[[i]]v[[i]]gcG[[i]],{i,4}];
gcN1=gcSlash[gcQs]+gcM1 gcUnit;gcN2=gcSlash[gcQs+gcPs]+gcM2 gcUnit;
(* Abstract D-dimensional tensor integration, with four-dimensional components
   contracted into the gamma5 epsilon tensor. No scalar integral is evaluated. *)
gcInt[f_,firstMoment_:gcPs]:=Total[Map[Function[r,Module[{powers=First[r],c=Last[r],slots},
 slots=Flatten[MapIndexed[ConstantArray[First[#2],#1]&,powers]];
 c Switch[Length[slots],0,gcB0,1,gcB1 firstMoment[[First[slots]]],
 2,gcB00 If[slots[[1]]==slots[[2]],gcMetric[[slots[[1]]]],0]+gcB11 gcPs[[slots[[1]]]]gcPs[[slots[[2]]]],_,gcUnsupported]]],CoefficientRules[Expand[f],gcQs]]];
gcOddVV={};gcEven={};
Do[
 a=gcG[[mu]];b=gcG[[nu]];
 AppendTo[gcOddVV,Expand[Tr[gcN1.a.gcG5.gcN2.b]]];
 AppendTo[gcOddVV,Expand[Tr[gcN1.a.gcN2.b.gcG5]]];
 AppendTo[gcEven,Expand[Tr[gcN1.a.gcG5.gcN2.b.gcG5]-Tr[gcN1.a.(gcSlash[gcQs+gcPs]-gcM2 gcUnit).b]]],
 {mu,4},{nu,4}];
gcOther=Flatten[Table[{Tr[gcN1.gcG5.gcN2.gcG[[mu]]],Tr[gcN1.gcN2.gcG[[mu]].gcG5],
 Tr[gcN1.gcG[[mu]].gcG5.gcN2],Tr[gcN1.gcG[[mu]].gcN2.gcG5]},{mu,4}]];
gcOther=Join[gcOther,{Tr[gcN1.gcG5.gcN2],Tr[gcN1.gcN2.gcG5],Tr[gcN1.gcG5]},Table[Tr[gcN1.gcG[[mu]].gcG5],{mu,4}]];
gcIntegrated=Expand[gcInt[#]]&/@gcOddVV;
gcCheck["all 32 odd-gamma5 vector-vector components integrate to exact zero",gcIntegrated===ConstantArray[0,32]];
gcCheck["all scalar-vector scalar-scalar and one-point odd traces vanish",(Expand/@gcOther)===ConstantArray[0,23]];
gcCheck["even-gamma5 anticommutation identity sanity check",gcEven===ConstantArray[0,16]];
gcCheck["negative control odd vector-vector numerator is not identically zero",AnyTrue[gcOddVV,#=!=0&]];
gcWrong=Expand[gcInt[#,gcNs]]&/@gcOddVV;
gcCheck["negative control violating tensor covariance gives nonzero residual",AnyTrue[gcWrong,#=!=0&]];
Put[<|"odd_VV_integrands"->gcOddVV,"integrated_odd_VV"->gcIntegrated,"other_odd_traces"->(Expand/@gcOther),
 "even_identity"->gcEven,"wrong_covariance_residuals"->gcWrong,"trace_lengths"->gcLengths|>,"exact_evidence.m"];
Export["gamma5_report.json",<|"passed"->And@@Lookup[gcChecks,"passed"],"checks"->gcChecks,
 "scope"->"Actual one/two-point closed-trace census and exact odd-gamma5 tensor-covariance proof; no VVA subgraph and no general scheme conversion",
 "one_point_count"->36,"two_point_count"->71,"scalar_tensor_coefficients"->{"B0","B1","B00","B11"},
 "convention"->"gamma5 trace uses four-dimensional epsilon; loop integration tensor coefficients remain arbitrary D-dimensional functions, including poles and complex masses",
 "source"->Environment["HEP_GAMMA5_SOURCE"],"elapsed_seconds"->N[AbsoluteTime[]-gcStart]|>,"RawJSON"];
Exit[If[And@@Lookup[gcChecks,"passed"],0,2]];
