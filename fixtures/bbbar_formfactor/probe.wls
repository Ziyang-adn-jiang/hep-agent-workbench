(* Independent native FormCalc representation, not ABISS Born projection.
   This first experiment contains QCD only: ME->0 cannot remove internal
   electron vacuum-polarization masses because no such graph is selected. *)
$HistoryLength=0;
ffStart=AbsoluteTime[];
ffRoot=Environment["HEP_AGENT_ROOT"];
ffWork=Environment["HEP_PROBE_DIR"];
SetDirectory[ffWork];
ffProgress[x_]:=(Print["FORMFACTOR ",x," ",N[AbsoluteTime[]-ffStart]];
 Export["progress.json",<|"stage"->x,"elapsed_seconds"->N[AbsoluteTime[]-ffStart]|>,"RawJSON"]);
ffProgress["load_feynarts"];
Symbol["FeynArts`Discard"];
Get[ffRoot<>"/vendor/FeynArts-3.12/FeynArts.m"];
SetOptions[InsertFields,Model->"SMbgfQCD_Anglerfish_Modified",GenericModel->"Lorentzbgf",
 InsertionLevel->{Particles},Restrictions->{NoQuarkMixing}];
ffProcess={F[2,{1}],-F[2,{1}]}->{F[4,{3,o1}],-F[4,{3,o2}]};
ffBornFields=InsertFields[CreateTopologies[0,2->2],ffProcess,LastSelections->{V[10|20]}];
ffLoopFields=InsertFields[CreateTopologies[1,2->2,TrianglesOnly],ffProcess,LastSelections->{V[5],V[10|20]}];
ffBornFA=CreateFeynAmp[ffBornFields,GaugeRules->{_GaugeXi->1}]/.ME->0;
ffLoopFA=CreateFeynAmp[ffLoopFields,GaugeRules->{_GaugeXi->1}]/.ME->0;
Put[ffBornFA,"born_feynarts.m"];Put[ffLoopFA,"loop_feynarts.m"];
ffProgress["load_formcalc"];
Get[ffRoot<>"/vendor/FormCalc-9.10/FormCalc.m"];
$KeepDir=ffWork;
ffProgress["calculate_born"];
ffBorn=CalcFeynAmp[ffBornFA,FermionChains->Chiral,FermionOrder->None,Dimension->D,PaVeReduce->False];
Put[ffBorn,"born_formfactors.m"];
ffProgress["calculate_qcd"];
ffLoop=CalcFeynAmp[ffLoopFA,FermionChains->Chiral,FermionOrder->None,Dimension->D,PaVeReduce->False];
Put[ffLoop,"qcd_formfactors.m"];
Put[Abbr[],"abbreviations.m"];Put[Subexpr[],"subexpressions.m"];
ffProgress["uv_residue"];
ffUV=UVDivergentPart[ffLoop];Put[ffUV,"qcd_uv.m"];
ffUVText=ToString[ffUV,InputForm];
ffSpinorsPresent=!FreeQ[{ffLoop,Abbr[]},_DiracChain];
ffAbbreviations=Join[Subexpr[],Abbr[]];
ffBornExpr=(Plus@@ffBorn/.Mat->Identity)//.ffAbbreviations;
ffUVExpr=(Plus@@ffUV/.Mat->Identity)//.ffAbbreviations;
ffProgress["independent_field_counterterm"];
ffFieldCT=FieldRC[F[4,{3,o1}],LastSelections->{V[5]},GaugeRules->{_GaugeXi->1}];
ffFieldUV=UVDivergentPart[ffFieldCT];
Put[ffFieldCT,"qcd_field_ct.m"];Put[ffFieldUV,"qcd_field_uv.m"];
ffColour[x_]:=x//.{(h_Symbol[a_,b_] /;
 MemberQ[{"IndexDelta","SUNT"},SymbolName[Unevaluated[h]]]):>1};
ffUVResidual=Simplify[ffColour[ffUVExpr+ffBornExpr First[ffFieldUV]]];
Put[ffUVResidual,"qcd_uv_residual.m"];
ffChecks={
 <|"name"->"two_gamma_Z_born_diagrams","passed"->(Length[ffBornFA]==2)|>,
 <|"name"->"two_QCD_vertex_diagrams","passed"->(Length[ffLoopFA]==2)|>,
 <|"name"->"native_amplitudes_evaluated","passed"->FreeQ[{ffBorn,ffLoop},_CalcFeynAmp]|>,
 <|"name"->"uncontracted_spinor_structures_retained","passed"->ffSpinorsPresent|>,
 <|"name"->"nonzero_UV_residue","passed"->(!FreeQ[ffUV,Divergence])|>,
 <|"name"->"left_right_QCD_field_UV_equal","passed"->TrueQ[Simplify[Subtract@@ffFieldUV]===0]|>,
 <|"name"->"QCD_UV_cancels_before_Born_contraction","passed"->TrueQ[ffUVResidual===0]|>,
 <|"name"->"omitting_field_CT_leaves_UV","passed"->(!TrueQ[Simplify[ffColour[ffUVExpr]]===0])|>};
Export["probe_report.json",<|"passed"->And@@Lookup[ffChecks,"passed"],"checks"->ffChecks,
 "born_leaf_count"->LeafCount[ffBorn],"loop_leaf_count"->LeafCount[ffLoop],
 "uv"->ffUVText,"field_uv"->ToString[ffFieldUV,InputForm],
 "uv_residual"->ToString[ffUVResidual,InputForm],"elapsed_seconds"->N[AbsoluteTime[]-ffStart],
 "limitations"->{"QCD subset only; tensor integrals and uncontracted chains remain symbolic.",
 "FormCalc CDR/gamma5 convention must be matched before comparing full EW finite terms.",
 "No finite helicity result is inferred from successful form-factor construction."}|>,"RawJSON"];
Exit[If[And@@Lookup[ffChecks,"passed"],0,2]];
