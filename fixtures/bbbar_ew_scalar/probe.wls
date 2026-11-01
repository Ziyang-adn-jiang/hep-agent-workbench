(* Full EW scalar-integral inventory; preserves closed-loop lepton masses.
   Matches Symanzik quadratic forms exactly, with no inferred IBP relations. *)
$HistoryLength=0;esStart=AbsoluteTime[];esRoot=Environment["HEP_AGENT_ROOT"];
esWork=Environment["HEP_PROBE_DIR"];SetDirectory[esWork];
esProgress[x_]:=(Print["EW_SCALAR ",x," ",N[AbsoluteTime[]-esStart]];
 Export["progress.json",<|"stage"->x,"elapsed_seconds"->N[AbsoluteTime[]-esStart]|>,"RawJSON"]);
Symbol["FeynArts`Discard"];Get[esRoot<>"/vendor/FeynArts-3.12/FeynArts.m"];
esReuse=Environment["HEP_SCALAR_REUSE"];
If[StringQ[esReuse]&&DirectoryQ[esReuse],
 Get[esRoot<>"/vendor/FormCalc-9.10/FormCalc.m"];$KeepDir=esWork;
 esFA=Get[esReuse<>"/ew_feynarts.m"];esAmp=Get[esReuse<>"/ew_scalar_formfactors.m"];
 esAbbr=Get[esReuse<>"/all_abbreviations.m"];esArgs=List@@esFA;
 esClosedCount=Count[esArgs,x_/;!FreeQ[x,MatrixTrace]];
 esInternalElectronRetained=!FreeQ[esFA,PropagatorDenominator[_,ME]];
 esOpenElectronMassless=And@@(FreeQ[#,PropagatorDenominator[_,ME]]&/@Select[esArgs,FreeQ[#,MatrixTrace]&]);
 Put[esFA,"ew_feynarts.m"];Put[esAmp,"ew_scalar_formfactors.m"];Put[esAbbr,"all_abbreviations.m"],
esNoElectronScalar=ExcludeFieldPoints->{FieldPoint[0|1][-F[2,{1}],F[2,{1}],S[1|10]],
 FieldPoint[0|1][-F[2,{1}],F[2,{1}],S[2|20]],FieldPoint[0|1][-F[2,{1}],F[1,{1}],S[3|30]]};
SetOptions[InsertFields,Model->"SMbgfQCD_Anglerfish_Modified",GenericModel->"Lorentzbgf",
 InsertionLevel->{Particles},Restrictions->{NoQuarkMixing,esNoElectronScalar}];
esProcess={F[2,{1}],-F[2,{1}]}->{F[4,{3,o1}],-F[4,{3,o2}]};
esProgress["generate_complete_EW"];
esFields=InsertFields[CreateTopologies[1,2->2,ExcludeTopologies->WFCorrections],esProcess,
 ExcludeParticles->{V[5],U[5]}];
esFA=CreateFeynAmp[esFields,GaugeRules->{_GaugeXi->1}]/.{MU->0,MD->0,MS->0,MC->0};
esHead=Head[esFA]/.ME->0;
esClosedCount=Count[List@@esFA,x_/;!FreeQ[x,MatrixTrace]];
esArgs=Table[If[FreeQ[amp,MatrixTrace],amp/.ME->0,
 amp/.(HoldPattern[DiracSpinor[mom_,ME,rest___]]/;!FreeQ[mom,Incoming]):>DiracSpinor[mom,0,rest]],
 {amp,List@@esFA}];
esFA=Apply[esHead,esArgs];
Put[esFields,"ew_fields.m"];Put[esFA,"ew_feynarts.m"];
esInternalElectronRetained=!FreeQ[esFA,PropagatorDenominator[_,ME]];
esOpenElectronMassless=And@@(FreeQ[#,PropagatorDenominator[_,ME]]&/@Select[esArgs,FreeQ[#,MatrixTrace]&]);
Get[esRoot<>"/vendor/FormCalc-9.10/FormCalc.m"];$KeepDir=esWork;
esProgress["native_scalar_formfactors"];
esAmp=CalcFeynAmp[esFA,FermionChains->Chiral,FermionOrder->None,Dimension->D,PaVeReduce->True];
esAbbr=Join[Subexpr[],Abbr[]];Put[esAmp,"ew_scalar_formfactors.m"];Put[esAbbr,"all_abbreviations.m"];
];
(* Keep the native expression plus abbreviation DAG. In the actual output all
   loop integrals occur directly in the amplitude, a condition checked below. *)
esExpr=esAmp;
esAbbrInts=Cases[esAbbr,_A0|_B0i|_C0i|_D0i,Infinity];
esInts=DeleteDuplicates[Join[Cases[esAmp,_A0|_B0i|_C0i|_D0i,Infinity],esAbbrInts]];
esTensorResidual=DeleteCases[esInts,_A0|B0i[bb0,___]|C0i[cc0,___]|D0i[dd0,___]];
Put[esInts,"scalar_integrals.m"];
esProgress["native_master_catalogue"];
esAM="/mnt/WG1/j.fagnoni/AMFlow/NNLO/";
esGroups={"box/box1L1LCT/AA1LCT_ZA1LCT","box/box1L1LCT/ZZ1LCT","box/box1L1LCT/WW1LCT",
 "vtx/vtx1L1LCT/bbg+V+S1LCT","se/se1L1LCT/VV1L1LCT",
 "factorizable/se1L+vtx1L_vtx1LCT/VV+eeV_bb1LCT/VVnoeL+eeV_bb1LCT",
 "factorizable/se1L+vtx1L_vtx1LCT/VV+eeV_bb1LCT/VVeL_bb1LCT"};
esKnownNames=<|"S"->s,"T"->t,"U"->2mb^2-s-t,"ME2"->me^2,"MM2"->mm^2,"ML2"->ml^2,
 "MT2"->mt^2,"MB2"->mb^2,"MW2"->mw^2,"MZ2"->mz^2,"MH2"->mh^2,
 "ME"->me,"MM"->mm,"ML"->ml,"MT"->mt,"MB"->mb,"MW"->mw,"MZ"->mz,"MH"->mh,
 "MU2"->0,"MD2"->0,"MS2"->0,"MC2"->0|>;
esNorm[x_]:=Together[x/.(a_Symbol/;KeyExistsQ[esKnownNames,SymbolName[Unevaluated[a]]]):>esKnownNames[SymbolName[Unevaluated[a]]]];
esCanonical[masses_,matrix_]:=Module[{n=Length[masses],variants},variants=Table[
 ToString[InputForm[{n,esNorm/@masses[[perm]],Flatten[Table[esNorm[matrix[[perm[[i]],perm[[j]]]]],{i,n},{j,i+1,n}]]}]],
 {perm,Permutations[Range[n]]}];First[Sort[variants]]];
esGram={{0,s/2,(mb^2-t)/2},{s/2,0,(s+t-mb^2)/2},{(mb^2-t)/2,(s+t-mb^2)/2,mb^2}};
esSquare[x_]:=Module[{v},v=Coefficient[Expand[x/.p4->p1+p2-p3],#]&/@{p1,p2,p3};Together[v.esGram.v]];
esCatalogue=<||>;esCandidateCount=0;esUnreducedCount=0;esCards={};
Do[
 esDir=esAM<>group<>"/s_6561_t_minus_956/masters";esRuleFile=esDir<>"/MIs_rep.m";
 esRules=Get[esRuleFile];esKeys=First/@esRules;
 Do[
  esCard=Get[file];AppendTo[esCards,file];esFamily=esCard["TopoName"];
  esMassLabel=DeleteDuplicates[DeleteCases[esCard["Masses"],0]];If[esMassLabel==={},esMassLabel={0}];
  esShifts=Table[esP=Expand[prop];esQ=Coefficient[esP,q1];If[!MemberQ[{1,-1},esQ],$Failed,Expand[esP/esQ-q1]],{prop,esCard["Propagators"]}];
  If[MemberQ[esShifts,$Failed],Continue[]];
  Do[
   esPowers=Drop[List@@key,2];
   If[Length[esPowers]!=Length[esShifts]||!And@@(MemberQ[{0,1},#]&/@esPowers)||Total[esPowers]<1,Continue[]];
   esIndices=Flatten[Position[esPowers,1]];esN=Length[esIndices];
   esMassSquared=esCard["Masses"][[esIndices]]^2;
   esMatrix=Table[esSquare[esShifts[[i]]-esShifts[[j]]],{i,esIndices},{j,esIndices}];
   esSignature=esCanonical[esMassSquared,esMatrix];
   esStored=MemberQ[esKeys,key];
   esRow=<|"master"->ToString[key,InputForm],"stored_master"->esStored,"mi_file"->esRuleFile,"param_card"->file,
    "mass_squared"->(ToString[#,InputForm]&/@esMassSquared),"pair_distances"->ToString[esMatrix,InputForm]|>;
   If[!KeyExistsQ[esCatalogue,esSignature],esCatalogue[esSignature]={}];
   esCatalogue[esSignature]=Append[esCatalogue[esSignature],esRow];If[esStored,esCandidateCount++,esUnreducedCount++],
  {key,(userIntegral[esFamily,esMassLabel,Sequence@@#]&/@DeleteCases[Tuples[{0,1},Length[esShifts]],ConstantArray[0,Length[esShifts]]])}],
 {file,FileNames["param_card.m",esDir,2]}],
{group,esGroups}];
esProgress["strict_PV_matching"];
esRows={};esMatched=0;
Do[
 esHead=SymbolName[Head[integral]];esArgs=List@@integral;esValid=True;
 Switch[esHead,
  "A0",esPVmass=esArgs;esPVmat={{0}},
  "B0i",If[First[esArgs]=!=bb0,esValid=False,esPVmass=Take[esArgs,-2];esPVmat={{0,esArgs[[2]]},{esArgs[[2]],0}}],
  "C0i",If[First[esArgs]=!=cc0,esValid=False,esPVmass=Take[esArgs,-3];
   esPVmat={{0,esArgs[[2]],esArgs[[4]]},{esArgs[[2]],0,esArgs[[3]]},{esArgs[[4]],esArgs[[3]],0}}],
  "D0i",If[First[esArgs]=!=dd0,esValid=False,esPVmass=Take[esArgs,-4];
   esPVmat={{0,esArgs[[2]],esArgs[[6]],esArgs[[5]]},{esArgs[[2]],0,esArgs[[3]],esArgs[[7]]},
    {esArgs[[6]],esArgs[[3]],0,esArgs[[4]]},{esArgs[[5]],esArgs[[7]],esArgs[[4]],0}}],
  _,esValid=False];
 esMatches=If[esValid,Lookup[esCatalogue,esCanonical[esPVmass,esPVmat],{}],{}];
 esStoredMatches=Select[esMatches,TrueQ[#["stored_master"]]&];
 If[Length[esStoredMatches]>0,esMatched++];
 AppendTo[esRows,<|"pv_integral"->ToString[integral,InputForm],"matched"->(Length[esStoredMatches]>0),
  "matches"->esStoredMatches,"family_subintegrals"->If[Length[esStoredMatches]>0,{},esMatches],
  "status"->If[Length[esStoredMatches]>0,"exact_unit_power_match",If[esValid,"no_available_unit_power_master","tensor_or_unknown_PV"]]|>],
{integral,esInts}];
esChecks={<|"name"->"native_amplitude_evaluated","passed"->FreeQ[esAmp,_CalcFeynAmp]|>,
 <|"name"->"only_scalar_PV_integrals","passed"->(esTensorResidual==={})|>,
 <|"name"->"nonempty_uncontracted_amplitude","passed"->(!FreeQ[esAbbr,_DiracChain]&&!FreeQ[esAmp,_Mat]&&Length[esInts]>0)|>,
 <|"name"->"all_PV_integrals_explicit_without_abbreviation_inlining","passed"->(esAbbrInts==={})|>,
 <|"name"->"internal_electron_mass_retained","passed"->esInternalElectronRetained|>,
 <|"name"->"open_electron_line_massless","passed"->esOpenElectronMassless|>,
 <|"name"->"nonempty_native_unit_power_catalogue","passed"->(esCandidateCount>0)|>};
esReport=<|"passed"->And@@Lookup[esChecks,"passed"],"checks"->esChecks,
 "scope"->"Fresh full EW scalar inventory and exact unit-power Symanzik matching; no finite-amplitude claim",
 "loop_count"->Length[esFA],"pv_count"->Length[esInts],"matched_pv_count"->esMatched,
 "closed_fermion_trace_graph_count"->esClosedCount,
 "mass_approximation"->"massless open electron line; massive closed lepton vacuum loops; external Process metadata and spinors massless",
 "light_quark_masses"->"MU=MD=MS=MC=0 before FORM and PV reduction",
 "representation"->"native amplitude plus original abbreviation DAG; no full-expression inlining",
 "unmatched_pv_count"->Length[esInts]-esMatched,"all_pv_mapped"->(Length[esInts]==esMatched),
 "native_candidate_count"->esCandidateCount,"distinct_native_signatures"->Length[esCatalogue],
 "unreduced_subintegral_candidate_count"->esUnreducedCount,
 "cards_read"->esCards,"mapping"->esRows,
 "proposed_measure_conversion"->"PV = raw_master * (2 Pi mu)^(2 epsilon)/(I Pi^2), D=4-2epsilon; not applied numerically in this inventory",
 "leaf_count"->LeafCount[esExpr],"elapsed_seconds"->N[AbsoluteTime[]-esStart],
 "limitations"->{"Missing unit-power masters are reported, not guessed or assigned zero.",
 "Diagram-by-diagram MatrixTrace classification retains closed-loop lepton masses and sets the open electron line mass to zero.",
 "Gamma5/CDR finite convention, CT/PRTS, and full generation census require separate matching.",
 "Only scalar integral inventory/mapping is established; no helicity or numerical finite result."}|>;
Export["scalar_report.json",esReport,"RawJSON"];Exit[If[TrueQ[esReport["passed"]],0,2]];
