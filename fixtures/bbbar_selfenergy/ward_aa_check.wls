(* Complete fresh off-shell background-photon self-energy: q_mu q_nu Pi^{mu nu}.
   Exact d-dimensional tensor integration, with A0/B0 left symbolic.
   Only one external momentum exists, so the longitudinal scalar determines
   q_mu Pi^{mu nu}; no polarization sum or external current is introduced. *)
$HistoryLength=0;aaStart=AbsoluteTime[];
aaWork=Environment["HEP_PROBE_DIR"];SetDirectory[aaWork];
aaReport=<|"passed"->False,"checks"->{}|>;
aaAdd[name_,value_]:=AppendTo[aaReport["checks"],<|"name"->name,"passed"->TrueQ[value]|>];
aaWrite[]:=(aaReport["elapsed_seconds"]=N[AbsoluteTime[]-aaStart];Export["check_report.json",aaReport,"RawJSON"]);
aaFail[s_]:=(aaReport["error"]=s;aaWrite[];Print[s];Exit[2]);
aaHead[x_,name_]:=!AtomQ[x]&&Head[Head[x]]===Symbol&&SymbolName[Head[x]]==name;
aaLorentz[x_]:=aaHead[x,"Index"]&&Length[x]==2&&Head[x[[1]]]===Symbol&&SymbolName[x[[1]]]=="Lorentz";
aaExternal[x_]:=aaLorentz[x]&&MemberQ[{1,2},x[[2]]];
Symbol["FeynArts`Discard"];Get[Environment["HEP_ABISS_PATH"]];
ABISS`SetPath[aaWork<>"/"];
aaGeneration=Import["generate_report.json","RawJSON"];
If[!TrueQ[aaGeneration["passed"]],aaFail["Fresh generation acceptance did not pass"]];
aaAmps=Get["ward_aa_amplitudes.m"];
aaDiracSlashHead=Head[First@Cases[aaAmps,z_/;aaHead[z,"DiracSlash"],Infinity]];
aaFourVectorHead=Head[First@Cases[aaAmps,z_/;aaHead[z,"FourVector"],Infinity]];
aaCouplings=Get["/home/ziyanghuang/ABISS/Abiss-main/src/models/couplings_BGF.m"];
aaPrefactor=I EL^2 \[Mu]^(4-d)/(2Pi)^d;
ABISS`SP[aaQ,aaQ]=aaS;
ABISS`SP[aaK,aaK]=aaK2;
ABISS`SP[aaK,aaQ]=aaKQ;
aaMomentumRules={
 (x_/;aaHead[x,"FourMomentum"]&&Length[x]==2&&MemberQ[{"Incoming","Outgoing"},SymbolName[x[[1]]]]):>aaQ,
 (x_/;aaHead[x,"FourMomentum"]&&Length[x]==2&&SymbolName[x[[1]]]=="Internal"&&x[[2]]==1):>aaK};
aaContract[expr_]:=Module[{x},
 x=expr/.aaMomentumRules;
 (* Contract the actual open indices before the Dirac trace. *)
 x=x/.(z_/;aaHead[z,"DiracMatrix"]&&Length[z]==1&&aaExternal[z[[1]]]):>aaDiracSlashHead[aaQ];
 x=x/.(z_/;aaHead[z,"FourVector"]&&Length[z]==2&&aaExternal[z[[2]]]):>ABISS`SP[z[[1]],aaQ];
 x=x/.(z_/;aaHead[z,"MetricTensor"]&&Length[z]==2&&aaExternal[z[[1]]]&&aaExternal[z[[2]]]):>aaS;
 x=x/.(z_/;aaHead[z,"MetricTensor"]&&Length[z]==2&&aaExternal[z[[1]]]&&!aaExternal[z[[2]]]):>aaFourVectorHead[aaQ,z[[2]]];
 x=x/.(z_/;aaHead[z,"MetricTensor"]&&Length[z]==2&&!aaExternal[z[[1]]]&&aaExternal[z[[2]]]):>aaFourVectorHead[aaQ,z[[1]]];
 x=ABISS`ComputeTrace[aaMarker x]/aaMarker;
 x=x/.(z_/;aaHead[z,"FourVector"]&&Length[z]==2):>ABISS`SP[z[[1]],z[[2]]];
 x=x/.(z_/;aaHead[z,"MetricTensor"]&&Length[z]==2):>ABISS`SP[z[[1]],z[[2]]];
 x=x/.(z_/;aaHead[z,"SumOver"]&&Length[z]==2):>z[[2]];
 x=Expand[x];
 If[!FreeQ[x,z_/;MemberQ[{"DiracMatrix","DiracSlash","MatrixTrace","NonCommutative","ChiralityProjector","FourVector","MetricTensor","Index","GTr","InactiveGTr","SP4"},If[AtomQ[z],"",SymbolName[Head[z]]]]],
   Put[x,"failed_contraction.m"];aaFail["Unresolved Dirac or Lorentz algebra"]];
 x
];
(* Denominator identities for D0=k^2-m^2, D1=(k-q)^2-m^2:
   int 1 = B; int k.q = s B/2;
   int k^2 = A+m^2 B; int (k.q)^2 = s A/2+s^2 B/4.
   They follow from shift invariance in dimensional regularization, including
   vanishing polynomial integrals. They retain arbitrary d and all eps orders. *)
aaIntegrate[poly_,mass_,count_]:=Module[{rules,value=0,powers,c,moment},
 If[!PolynomialQ[poly,{aaK2,aaKQ}],aaFail["Nonpolynomial contracted numerator"]];
 rules=CoefficientRules[poly,{aaK2,aaKQ}];
 Do[powers=First[term];c=Last[term];
  moment=If[count==2,Switch[powers,
    {0,0},aaB[mass],{1,0},aaA[mass]+mass^2 aaB[mass],
    {0,1},aaS aaB[mass]/2,{0,2},aaS aaA[mass]/2+aaS^2 aaB[mass]/4,
    _,aaFail["Unsupported actual bubble tensor rank"]],
   Switch[powers,{0,0},aaA[mass],{1,0},mass^2 aaA[mass],
    {0,1},0,{0,2},aaS mass^2 aaA[mass]/d,
    _,aaFail["Unsupported actual tadpole tensor rank"]]];
  value+=c moment,
 {term,rules}];Together[value]
];
aaRows={};aaPolys={};aaIntegrated={};aaGroups=<||>;
Do[Module[{expr,den,props,count,mass,poly,value,group},
 Print["AA_WARD ",i];expr=aaAmps[[i]];
 den=Cases[expr,x_/;aaHead[x,"FeynAmpDenominator"],{0,Infinity}];
 If[Length[den]!=1,aaFail["Expected one denominator product per actual diagram"]];
 props=List@@First[den];count=Length[props];
 If[!MemberQ[{1,2},count],aaFail["Unexpected denominator count"]];
 props=props/.aaMomentumRules;mass=props[[1,2]];
 If[props[[1,1]]=!=aaK||!And@@(#[[2]]===mass&/@props)||
    (count==2&&Expand[props[[2,1]]-aaK+aaQ]=!=0),aaFail["Unexpected equal-mass two-point routing"]];
 poly=aaContract[expr/.First[den]->1];
 poly=FullSimplify[poly/aaPrefactor,Assumptions->Element[d,Reals]];
 poly=Expand[poly/.aaCouplings];
 If[!FreeQ[poly,_ABISS`SP],Put[poly,"failed_scalar_product.m"];aaFail["Unresolved scalar product"]];
 value=aaIntegrate[poly,mass,count];
 group=Which[!FreeQ[expr,FeynArts`MatrixTrace],"charged_fermion",
  !FreeQ[expr,gFFA|gFFAA],"charged_Goldstone",
  !FreeQ[expr,ggmgmA|ggmgmAA],"charged_ghost_minus",
  !FreeQ[expr,ggpgpA|ggpgpAA],"charged_ghost_plus",
  !FreeQ[expr,gWWA|gWWAA],"charged_W",True,"unknown"];
 If[group=="unknown",aaFail["Unclassified actual AA diagram"]];
 AppendTo[aaPolys,poly];AppendTo[aaIntegrated,value];
 aaGroups[group]=Append[Lookup[aaGroups,group,{}],i];
 AppendTo[aaRows,<|"index"->i,"group"->group,"propagator_count"->count,
  "mass"->ToString[mass,InputForm],"contracted_numerator"->ToString[poly,InputForm],
  "integrated_longitudinal"->ToString[value,InputForm]|>]
],{i,Length[aaAmps]}];
aaGroupSums=AssociationMap[Together[Total[aaIntegrated[[aaGroups[#]]]]]&,Keys[aaGroups]];
aaTotal=Together[Total[aaIntegrated]];
aaSeagulls=Flatten@Position[Lookup[aaRows,"propagator_count"],1];
aaNegative=Together[Total[aaIntegrated[[Complement[Range[Length[aaAmps]],aaSeagulls]]]]];
aaAdd["all_generated_diagrams_integrated",Length[aaRows]==aaGeneration["graph_count"]];
aaAdd["all_nine_charged_fermion_loops_separately_transverse",
 Length[aaGroups["charged_fermion"]]==9&&And@@(TrueQ[#===0]&/@aaIntegrated[[aaGroups["charged_fermion"]]])];
aaAdd["complete_W_Goldstone_and_both_ghost_groups_transverse",And@@(TrueQ[aaGroupSums[#]===0]&/@{"charged_W","charged_Goldstone","charged_ghost_minus","charged_ghost_plus"})];
aaAdd["full_offshell_longitudinal_selfenergy_exact_zero",aaTotal===0];
aaAdd["nonvacuous_contracted_diagrams",Count[aaIntegrated,x_/;x=!=0]>0&&Count[aaPolys,x_/;x=!=0]>0];
aaAdd["omitting_actual_seagulls_breaks_Ward_identity",aaNegative=!=0&&Length[aaSeagulls]==4];
Put[<|"numerators"->aaPolys,"integrated"->aaIntegrated,"groups"->aaGroups,
 "group_sums"->aaGroupSums,"total"->aaTotal,"without_seagulls"->aaNegative|>,"ward_aa_exact_evidence.m"];
aaReport["scope"]="Complete model-generated bare one-loop BFM background-photon AA Ward transversality, arbitrary off-shell s and d, quantum xi=1";
aaReport["graphs"]=aaRows;
aaReport["group_totals"]=Map[ToString[#,InputForm]&,aaGroupSums];
aaReport["longitudinal_total"]=ToString[aaTotal,InputForm];
aaReport["negative_control_without_seagulls"]=ToString[aaNegative,InputForm];
aaReport["factored_common_prefactor"]=ToString[aaPrefactor,InputForm];
aaReport["exact_dimension_preserved"]=True;
aaReport["external_polarization_or_electron_current_used"]=False;
aaReport["interpretation"]="For a Lorentz covariant two-point tensor with only q, q_mu q_nu Pi=0 at symbolic nonzero q^2 implies q_mu Pi^{mu nu}=0.";
aaReport["limitations"]={"Bare AA subset only; does not prove the mixed AZ/Goldstone identities or the full eebb amplitude.","Quantum gauge xi=1, not a gauge-parameter scan.","A0/B0 are symbolic raw integral placeholders; no finite-part numerical fit is used."};
aaReport["passed"]=And@@Lookup[aaReport["checks"],"passed"];
aaWrite[];Exit[If[TrueQ[aaReport["passed"]],0,2]];
