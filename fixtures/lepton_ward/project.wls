(* Keep the open Dirac operator off shell to avoid a vacuous massless on-shell
   zero. Four slash-momentum/chirality traces form a complete basis. *)
$HistoryLength=0;lwStart=AbsoluteTime[];lwWork=Environment["HEP_PROBE_DIR"];
lwSource=Environment["HEP_WARD_SOURCE"];SetDirectory[lwWork];
lwReport=<|"passed"->False|>;
lwFail[x_]:=(lwReport["error"]=x;Export["project_report.json",lwReport,"RawJSON"];Exit[2]);
lwHead[x_,name_]:=!AtomQ[x]&&Head[Head[x]]===Symbol&&SymbolName[Head[x]]===name;
Symbol["FeynArts`Discard"];Get[Environment["HEP_ABISS_PATH"]];ABISS`SetPath[lwWork<>"/"];
ABISS`SetProcess[{FeynArts`V[10]}->{FeynArts`F[2,{1}],-FeynArts`F[2,{1}]}];
If[!DirectoryQ["input"],CreateDirectory["input"]];
Put[{ABISS`SP[p1,p1]->s,ABISS`SP[p2,p2]->x,ABISS`SP[p3,p3]->y},"input/kinematics.m"];
Export["input/integral_families.m","userLoopMomenta={q1};\nuserIntegralFamiliesNames={};\n","Text"];
ABISS`ImportInput[];
(* FeynArts stores chain products without automatic multilinearity. In the
   strict chiral limit an exact zero Yukawa factor annihilates the chain. *)
lwRead[n_]:=FixedPoint[#/.(c_/;(lwHead[c,"FermionChain"]||lwHead[c,"NonCommutative"])&&MemberQ[List@@c,0]):>0&,
 Get[FileNameJoin[{lwSource,n<>"_amplitudes.m"}]]/.dMf1[2,1]->0];
lwA=lwRead["A_bare"];
lwExample=First@Cases[lwA,c_/;lwHead[c,"FermionChain"],Infinity];
lwParts=List@@lwExample;lwChain=Head[lwExample];lwNC=Head[First[lwParts]];
lwSlash=Head[First@Cases[lwA,c_/;lwHead[c,"DiracSlash"],Infinity]];
lwCP=Head[First@Cases[lwA,c_/;lwHead[c,"ChiralityProjector"],Infinity]];
lwFV=Head[First@Cases[lwA,c_/;lwHead[c,"FourVector"],Infinity]];
lwProjectors={lwNC[lwSlash[p2],lwCP[-1]],lwNC[lwSlash[p2],lwCP[1]],
 lwNC[lwSlash[p3],lwCP[-1]],lwNC[lwSlash[p3],lwCP[1]]};
lwMomentumRules={FeynArts`FourMomentum[FeynArts`Incoming,1]->p1,
 FeynArts`FourMomentum[FeynArts`Outgoing,1]->p2,FeynArts`FourMomentum[FeynArts`Outgoing,2]->p3,
 FeynArts`FourMomentum[FeynArts`Internal,1]->q1,ME->0,ME2->0,MZ->mz,MW->mw,MH->mh};
lwTrace[a_]:=Module[{v=a},
 v=v/.lwMomentumRules;
 v=v/.(z_/;lwHead[z,"FourVector"]):>ABISS`SP[z[[1]],{ABISS`Private`FAIn[Last[z[[2]]]]}];
 v=v/.(z_/;lwHead[z,"MetricTensor"]):>ABISS`SP[{ABISS`Private`FAIn[Last[z[[1]]]]},{ABISS`Private`FAIn[Last[z[[2]]]]}];
 v=ABISS`ComputeTrace[lwMarker v]/lwMarker;
 v=Expand[v]/.ABISS`Private`momentumLaw/.ABISS`Private`userMandelstam/.ABISS`Private`userKinematics;
 v=v/.(z_/;lwHead[z,"FeynAmpDenominator"]):>Apply[ABISS`PropList,
  (List@@z)/.(z2_/;lwHead[z2,"PropagatorDenominator"]):>Global`KiraPropagator[z2[[1]],z2[[2]]]];
 v=Expand[v]/.ABISS`Private`toSPList;
 Collect[v,ABISS`PropList[__],Collect[#,ABISS`SPList[__],Together]&]];
lwProject[expr_,j_]:=lwTrace[expr/.(c_/;lwHead[c,"FermionChain"]):>
 FeynArts`MatrixTrace[Sequence@@(List@@c)[[2;;-2]],lwProjectors[[j]]]];
lwGram=Table[lwTrace[FeynArts`MatrixTrace[lwProjectors[[i]],lwProjectors[[j]]]],{i,4},{j,4}];
lwR=(s-x-y)/2;
lwExpected={{0,2x,0,2lwR},{2x,0,2lwR,0},{0,2lwR,0,2y},{2lwR,0,2y,0}};
If[Simplify[lwGram-lwExpected]=!=ConstantArray[0,{4,4}],Put[lwGram,"failed_gram.m"];lwFail["Open chiral projector Gram mismatch"]];
Put[lwGram,"open_chiral_gram.m"];
lwContract[expr_]:=expr/.(z_/;lwHead[z,"PolarizationVector"]):>
 lwFV[FeynArts`FourMomentum[FeynArts`Incoming,1],z[[3]]];
lwUnresolved[v_]:=Cases[v,z_/;MemberQ[{"FermionChain","MatrixTrace","DiracSlash","DiracMatrix","ChiralityProjector",
 "NonCommutative","GTr","InactiveGTr","PolarizationVector","MetricTensor","FourVector"},If[AtomQ[z],"",SymbolName[Head[z]]]],Infinity];
Do[If[!DirectoryQ[dir],CreateDirectory[dir]],{dir,{"projected","contracted_raw"}}];
lwRecords={};
Do[Module[{amps,raw,proj,channels,name},name=particle<>"_"<>kind;amps=lwRead[name];
 Do[Print["LEPTON_PROJECT ",name," ",i];raw=lwContract[amps[[i]]];
  proj=Table[lwProject[raw,j],{j,4}];If[!And@@(lwUnresolved[#]==={}&/@proj),lwFail["Unresolved open-electron trace"]];
  channels=If[kind=="bare",ABISS`ComputeDimRem/@proj,({#,0,0}&/@proj)];
  Put[raw,"contracted_raw/"<>name<>"_"<>ToString[i]<>".m"];
  Put[proj,"projected/"<>name<>"_"<>ToString[i]<>".m"];
  Put[channels,"projected/"<>name<>"_"<>ToString[i]<>"_channels.m"];
  AppendTo[lwRecords,<|"name"->name<>"_"<>ToString[i],"object"->name,"index"->i,
   "raw_zero"->TrueQ[amps[[i]]===0],"contains_W_neutrino_sector"->!FreeQ[amps[[i]],MW|MW2|gWNl|gWlN],
   "channel_leaf_counts"->Map[LeafCount,channels,{2}]|>]
 ,{i,Length[amps]}]],{particle,{"A","Z","chi"}},{kind,{"bare","ct"}}];
lwEmbed[expr_,mom_,particle_,side_]:=Module[{a,charge},
 a=expr/.{FeynArts`FourMomentum[FeynArts`Incoming,1]->mom,FeynArts`FourMomentum[FeynArts`Outgoing,1]->mom};
 charge=If[particle=="A",lwNC[1],If[side==1,gZlL lwNC[lwCP[-1]]+gZlR lwNC[lwCP[1]],
    gZlR lwNC[lwCP[-1]]+gZlL lwNC[lwCP[1]]]];
 a/.(c_/;lwHead[c,"FermionChain"]):>If[side==1,
  lwChain[First[lwParts],Sequence@@(List@@c)[[2;;-2]],charge,Last[lwParts]],
  lwChain[First[lwParts],charge,Sequence@@(List@@c)[[2;;-2]],Last[lwParts]]]];
lwSERows={};
Do[Module[{amps,raw,proj,channels,name},amps=lwRead["SE_"<>kind];
 Do[Do[name="SE_"<>particle<>"_"<>kind<>"_"<>ToString[i]<>"_"<>If[side==1,"plus","minus"];
  Print["LEPTON_PROJECT ",name];raw=lwEmbed[amps[[i]],If[side==1,
   FeynArts`FourMomentum[FeynArts`Outgoing,1],-FeynArts`FourMomentum[FeynArts`Outgoing,2]],particle,side];
  proj=Table[lwProject[raw,j],{j,4}];If[!And@@(lwUnresolved[#]==={}&/@proj),lwFail["Unresolved open selfenergy trace"]];
  channels=If[kind=="bare",ABISS`ComputeDimRem/@proj,({#,0,0}&/@proj)];
  Put[raw,"contracted_raw/"<>name<>".m"];Put[proj,"projected/"<>name<>".m"];
  Put[channels,"projected/"<>name<>"_channels.m"];
  AppendTo[lwSERows,<|"name"->name,"particle"->particle,"kind"->kind,"index"->i,"side"->side,
   "channel_leaf_counts"->Map[LeafCount,channels,{2}]|>]
 ,{side,2}],{i,Length[amps]}]],{particle,{"A","Z"}},{kind,{"bare","ct"}}];
lwChiZero=And@@(TrueQ[#===0]&/@Join[lwRead["chi_bare"],lwRead["chi_ct"]]);
lwReport=<|"passed"->TrueQ[lwChiZero],"ward_verified"->False,"records"->lwRecords,"selfenergy_records"->lwSERows,
 "scope"->"Complete open massless-electron neutral Ward operators projected off shell on four independent slash/chirality structures; projection only",
 "open_chiral_gram"->Map[ToString[#,InputForm]&,lwGram,{2}],"gram_determinant"->ToString[Factor[Det[lwGram]],InputForm],
 "all_actual_chi_bare_and_ct_amplitudes_exact_zero"->lwChiZero,
 "massless_counterterm"->"dMf1[2,1]=0 from the same chiral me=0 limit",
 "reason_for_offshell_check"->"An on-shell massless longitudinal zero can hold per diagram; off-shell SE matching and omitted-W controls are nontrivial",
 "elapsed_seconds"->N[AbsoluteTime[]-lwStart]|>;
Export["project_report.json",lwReport,"RawJSON"];Exit[If[lwReport["passed"],0,2]];
