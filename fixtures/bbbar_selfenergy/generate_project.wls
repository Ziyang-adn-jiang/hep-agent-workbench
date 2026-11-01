(* Fresh internal AA/AZ/ZA/ZZ self energies, retaining internal lepton masses.
   The PRTS tadpole convention is reviewed separately; this file does not
   silently add external-leg graphs to on-shell field counterterms. *)
$HistoryLength=0;
bbStart=AbsoluteTime[];
bbWork=Environment["HEP_PROBE_DIR"];
bbStage=Environment["HEP_BB_STAGE"];
SetDirectory[bbWork];
bbProgress[x_]:=(Print["BB_SE_STAGE ",x," ",N[AbsoluteTime[]-bbStart]];
  Export["progress.json",<|"stage"->x,"elapsed_seconds"->N[AbsoluteTime[]-bbStart]|>,"RawJSON"]);
bbOption[f_,s_]:=First@Cases[Options[f],Rule[k_,_] /; SymbolName[k]==s :> k];
Symbol["FeynArts`Discard"];
bbProgress["load_abiss"];
Get[Environment["HEP_ABISS_PATH"]];
Get[FileNameJoin[{DirectoryName[$InputFileName], "..", "common", "eeff_inputs.wl"}]];
ABISS`SetPath[bbWork<>"/"];
bbProcess={FeynArts`F[2,{1}],-FeynArts`F[2,{1}]}->
  {FeynArts`F[4,{3,o1}],-FeynArts`F[4,{3,o2}]};
ABISS`SetProcess[bbProcess];
If[!DirectoryQ["input"],CreateDirectory["input"]];
If[!FileExistsQ["input/kinematics.m"],Put[HepEEffKinematics[mb],"input/kinematics.m"]];
If[!FileExistsQ["input/integral_families.m"],
 Export["input/integral_families.m",
 "userLoopMomenta={q1};\nuserIntegralFamiliesNames={};\n","Text"]];
ABISS`ImportInput[];
(* me is intentionally absent: only external electron spinors become massless. *)
ABISS`SetZeroMassParticles[{mu->0,md->0,mc->0,ms->0}];
bbExternalMassless[expr_]:=HepMasslessIncomingElectrons[expr];
bbNoElectronScalar=FeynArts`ExcludeFieldPoints->{
 FeynArts`FieldPoint[0|1][-FeynArts`F[2,{1}],FeynArts`F[2,{1}],FeynArts`S[1|10]],
 FeynArts`FieldPoint[0|1][-FeynArts`F[2,{1}],FeynArts`F[2,{1}],FeynArts`S[2|20]],
 FeynArts`FieldPoint[0|1][-FeynArts`F[2,{1}],FeynArts`F[1,{1}],FeynArts`S[3|30]]};
SetOptions[FeynArts`InsertFields,FeynArts`Model->"SMbgfQCD_Anglerfish_Modified",
 FeynArts`GenericModel->"Lorentzbgf",FeynArts`InsertionLevel->{FeynArts`Particles},
 FeynArts`Restrictions->{bbNoElectronScalar,FeynArts`NoQuarkMixing}];
If[bbStage=="generate",
 bbProgress["generate_born"];
 bbBornFields=FeynArts`InsertFields[FeynArts`CreateTopologies[0,2->2],bbProcess,
  FeynArts`LastSelections->{FeynArts`V[10|20]}];
 bbBornFA=FeynArts`CreateFeynAmp[bbBornFields,FeynArts`GaugeRules->{_FeynArts`GaugeXi->1}];
 bbBorn=bbExternalMassless[ABISS`ExtractAmplitude[bbBornFA]];
 Put[bbBornFA,"born_feynarts.m"];Put[bbBorn,"born_amplitudes.m"];
 bbProgress["generate_internal_selfenergies"];
 bbTop=FeynArts`CreateTopologies[1,2->2,FeynArts`SelfEnergiesOnly];
 bbFields=FeynArts`InsertFields[bbTop,bbProcess];
 Put[bbFields,"selfenergy_fields.m"];
 bbFA=FeynArts`CreateFeynAmp[bbFields,FeynArts`GaugeRules->{_FeynArts`GaugeXi->1}];
 bbLoop=bbExternalMassless[ABISS`ExtractAmplitude[bbFA]];
 Put[bbFA,"selfenergy_feynarts.m"];Put[bbLoop,"selfenergy_amplitudes.m"];
 bbMeta=Table[<|"index"->i,"is_zero"->TrueQ[bbLoop[[i]]===0],
  "leaf_count"->LeafCount[bbLoop[[i]]],
  "denominators"->(ToString[#,InputForm]& /@ DeleteDuplicates[Cases[bbLoop[[i]],_FeynArts`PropagatorDenominator,Infinity]]),
  "closed_fermion_trace"->!FreeQ[bbLoop[[i]],FeynArts`MatrixTrace]|>,{i,Length[bbLoop]}];
 bbBadSpinors=Cases[{bbBorn,bbLoop},
   (HoldPattern[DiracSpinor[mom_,mass_,rest___]] /;
     !FreeQ[mom,FeynArts`Incoming]&&mass=!=0),Infinity];
 bbReport=<|"passed"->(Length[bbBorn]==2&&Length[bbLoop]>0&&Length[bbBadSpinors]==0),
  "born_count"->Length[bbBorn],"selfenergy_count"->Length[bbLoop],
  "zero_amplitudes"->Count[bbLoop,0],"amplitudes"->bbMeta,
  "massless_external_electron"->(Length[bbBadSpinors]==0),
  "remaining_massive_initial_spinors"->Length[bbBadSpinors],
  "internal_lepton_masses_retained"->(!FreeQ[bbLoop,FeynArts`PropagatorDenominator[_,ME]]),
  "quantum_gauge_xi"->1,
  "limitations"->{"Bare internal two-point insertions only; external wave-function factors are in CTs.",
   "One-point tadpole insertions and tadpole-scheme accounting require a separate coverage check.",
   "Generation is not a Ward, UV or IR verification."}|>;
 Export["generate_report.json",bbReport,"RawJSON"];
 Exit[If[TrueQ[bbReport["passed"]],0,2]]
];
If[bbStage=="project",
 bbBorn=Get["born_amplitudes.m"];bbLoop=Get["selfenergy_amplitudes.m"];
 Do[If[!DirectoryQ[dir],CreateDirectory[dir,CreateIntermediateDirectories->True]],
  {dir,{"interferences/raw","interferences/dim4","interferences/dim6","interferences/dim8"}}];
 bbPairs={};
 Do[
  bbName="Contribution_"<>ToString[i]<>"_"<>ToString[j]<>".m";
  bbProgress["project_"<>ToString[i]<>"_"<>ToString[j]];
  bbRawPath="interferences/raw/"<>bbName;
  If[FileExistsQ[bbRawPath],bbRaw=Get[bbRawPath],
   bbRaw=ABISS`AmpSquare[bbLoop[[i]],bbBorn[[j]],
     bbOption[ABISS`AmpSquare,"MeanOverInitialState"]->True,
     bbOption[ABISS`AmpSquare,"ColourAlgebra"]->True];Put[bbRaw,bbRawPath]];
  bbChannels=ABISS`ComputeDimRem[bbRaw];
  If[!ListQ[bbChannels]||Length[bbChannels]!=3,Print["INVALID_DIMENSIONAL_CHANNELS"];Exit[2]];
  Do[Put[bbChannels[[k]],"interferences/dim"<>ToString[{4,6,8}[[k]]]<>"/"<>bbName],{k,3}];
  AppendTo[bbPairs,<|"i"->i,"j"->j,"raw_leaf_count"->LeafCount[bbRaw],
    "channel_leaf_counts"->(LeafCount/@bbChannels)|>],{i,Length[bbLoop]},{j,Length[bbBorn]}];
 bbReport=<|"passed"->(Length[bbPairs]==Length[bbLoop]Length[bbBorn]),
  "scope"->"Ordered spin-averaged A1 A0* interferences, external colour unsummed",
  "pairs"->bbPairs,"ward_uv_ir_verified"->False|>;
 Export["project_report.json",bbReport,"RawJSON"];Exit[If[TrueQ[bbReport["passed"]],0,2]]
];
If[bbStage=="born_check",
 bbBorn=Get["born_amplitudes.m"];
 bbNewBorn=Total[Flatten[Table[ABISS`AmpSquare[bbBorn[[i]],bbBorn[[j]],
   bbOption[ABISS`AmpSquare,"MeanOverInitialState"]->True,
   bbOption[ABISS`AmpSquare,"ColourAlgebra"]->True],{i,2},{j,2}]]];
 bbOldBorn=Get["/mnt/WG1/j.fagnoni/EW_QCD_BFM_WORK/born/result_dim4.m"];
 bbNorm[x_]:=x/.{IndexDelta[_,_]->1,d->4-2\[Epsilon],eps->\[Epsilon],
   ABISS`d->4-2\[Epsilon]};
 Put[bbNewBorn,"fresh_born_interference.m"];
 bbDifference=Together[bbNorm[bbNewBorn]-bbNorm[bbOldBorn]];
 Put[bbDifference,"born_archive_difference.m"];
 bbReport=<|"passed"->TrueQ[bbDifference===0],
  "scope"->"Fresh full gamma/Z D-dimensional Born versus original archived interference, fixed external colour",
  "difference"->ToString[bbDifference,InputForm],
  "elapsed_seconds"->N[AbsoluteTime[]-bbStart]|>;
 Export["born_check_report.json",bbReport,"RawJSON"];Exit[If[TrueQ[bbReport["passed"]],0,2]]
];
Print["UNKNOWN_STAGE ",bbStage];Exit[2];
