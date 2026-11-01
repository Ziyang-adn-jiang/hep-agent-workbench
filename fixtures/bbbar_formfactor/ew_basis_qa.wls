(* Independent FORM spin traces for each of the 48 EW structures against Born.
   Hel[i]=0 averages every fermion spin in FormCalc. Multiply by four to sum
   final spins while retaining the initial-state average. *)
$HistoryLength=0; qaStart=AbsoluteTime[];qaRoot=Environment["HEP_AGENT_ROOT"];
qaWork=Environment["HEP_SPINOR_QA_DIR"];SetDirectory[qaWork];
Symbol["FeynArts`Discard"];
Get[qaRoot<>"/vendor/FeynArts-3.12/FeynArts.m"];
Get[qaRoot<>"/vendor/FormCalc-9.10/FormCalc.m"];
qaFASource=If[StringQ[Environment["HEP_EW_FA_SOURCE"]],Environment["HEP_EW_FA_SOURCE"],qaRoot<>"/experiments/bbbar_v1_20261031/ew_scalar_b/work"];
qaEWSource=If[StringQ[Environment["HEP_EW_BASIS_SOURCE"]],Environment["HEP_EW_BASIS_SOURCE"],qaRoot<>"/experiments/bbbar_v1_20261031/ew_numeric_c/work"];
qaQCDSource=If[StringQ[Environment["HEP_QCD_NUMERIC_SOURCE"]],Environment["HEP_QCD_NUMERIC_SOURCE"],qaRoot<>"/experiments/goal_5h_20261031/formfactor-numeric-a7/work"];
qaFA=Get[qaFASource<>"/ew_feynarts.m"];
DeclareProcess[qaFA];
qaEW=Get[qaEWSource<>"/spinor_basis.m"];
qaQCD=Take[Get[qaQCDSource<>"/spinor_basis.m"],4];
qaEW=MapIndexed[(ToExpression["QAew"<>ToString[First[#2]]]->Last[#1])&,qaEW];
qaQCD=MapIndexed[(ToExpression["QAqcd"<>ToString[First[#2]]]->Last[#1])&,qaQCD];
RegisterAbbr[Join[qaEW,qaQCD]];
qaTree=Total[Mat/@(First/@qaQCD)];qaLoop=Total[Mat/@(First/@qaEW)];
Hel[_]=0;
qaTrace=HelicityME[qaTree,qaLoop,TreeSquare->True,LoopSquare->False];
Put[qaTrace,"helicity_traces.m"];
qaNumbers=(First[#]->(Last[#]//.Join[Abbr[],Subexpr[]])/.{S->6561,T->-956,U->2(209/50)^2-6561+956,MB->209/50,MB2->(209/50)^2})&/@qaTrace;
qaNumber[x_]:=ToString[N[x,40],InputForm];
qaComplex[x_]:=<|"real"->qaNumber[Re[x]],"imaginary"->qaNumber[Im[x]]|>;
qaRows=Map[Function[r,<|"loop_basis"->ToString[First[r][[1]],InputForm],
 "tree_basis"->ToString[First[r][[2]],InputForm],"value"->qaComplex[4Last[r]],
 "numeric"->NumericQ[4Last[r]]|>],qaNumbers];
qaChain[DiracChain[left_Spinor,om_Integer,ops___,right_Spinor]]:=<|
 "left"->left[[1,1]],"right"->right[[1,1]],"projector"->Abs[om],
 "antisymmetrized"->(om<0),"operators"->({ops}/.{Lor[n_]:><|"kind"->"lorentz","index"->n|>,k[n_]:><|"kind"->"momentum","index"->n|>})|>;
qaBasis=Map[Function[r,<|"basis"->ToString[First[r],InputForm],
 "chains"->(qaChain/@Cases[Last[r],_DiracChain,Infinity])|>],Join[qaEW,qaQCD]];
Export["basis.json",qaBasis,"RawJSON"];
qaAliases=Association@Flatten@Table[If[Last[e]===Last[q],ToString[First[e],InputForm]->ToString[First[q],InputForm],Nothing],{e,qaEW},{q,qaQCD}];
qaPassed=Length[qaRows]===192&&AllTrue[qaRows,TrueQ[#["numeric"]]&]&&AllTrue[qaBasis,Length[#["chains"]]===2&];
Export["report.json",<|"passed"->qaPassed,"trace_count"->Length[qaRows],"traces"->qaRows,"aliases"->qaAliases,
 "normalization"->"4 times FormCalc Hel[i]=0: final spins summed, initial spins averaged",
 "antisymmetrization_source"->"https://feynarts.de/formcalc/FC9Guide.pdf; installed FormCalc/HelicityME.frm lines 11-24",
 "elapsed_seconds"->N[AbsoluteTime[]-qaStart]|>,"RawJSON"];
Exit[If[qaPassed,0,2]];
