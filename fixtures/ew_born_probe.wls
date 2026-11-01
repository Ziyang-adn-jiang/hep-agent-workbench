(* Run only through the agent's confined, single-core worker. *)
$HistoryLength = 0;
probeStarted = AbsoluteTime[];
probeFixtureDirectory = DirectoryName[$InputFileName];
probeRoot = Environment["HEP_AGENT_ROOT"];
If[!StringQ[probeRoot] || probeRoot == "", probeRoot = "/mnt/WG1/ziyanghuang/agent_build"];
probeRoot = ExpandFileName[probeRoot];
probeDirectory = Environment["HEP_PROBE_DIR"];
probeAbiss = Environment["HEP_ABISS_PATH"];
If[!StringQ[probeDirectory] || !StringQ[probeAbiss],
  Print["HEP_PROBE_DIR and HEP_ABISS_PATH are required."]; Exit[2]];
probeDirectory = ExpandFileName[probeDirectory];
probeAbiss = ExpandFileName[probeAbiss];
If[!StringStartsQ[probeDirectory, probeRoot <> "/"] ||
   !StringStartsQ[probeAbiss, probeRoot <> "/"],
  Print["Probe output and vendor ABISS must be inside HEP_AGENT_ROOT."]; Exit[2]];
If[!DirectoryQ[probeDirectory], CreateDirectory[probeDirectory, CreateIntermediateDirectories -> True]];
SetDirectory[probeDirectory];
probeReport = <|"schema_version" -> 1, "passed" -> False,
  "process" -> "e- e+ -> t tbar", "loop_order" -> 0,
  "model" -> "SMbgfQCD_Anglerfish_Modified",
  "scope" -> "Full gamma/Z Born squared amplitude and ordered interference checked against independent chiral Dirac traces at three angles, with explicit external-colour summation.",
  "checks" -> <||>, "abiss_source" -> probeAbiss,
  "limitations" -> {"Tree level, four-dimensional gamma5, real weak couplings and real Z mass only.",
    "Stable top, massless electron, zero Z width; this does not test the complex-mass scheme.",
    "No loop-level Ward or Slavnov-Taylor, UV-renormalization or infrared-subtraction validation."}|>;
Clear[probeWrite, probeFail, probeCheck, probeOption, probeStage];
probeStage[name_] := Module[{progress},
  progress = <|"stage"->name,"elapsed_seconds"->N[AbsoluteTime[]-probeStarted]|>;
  Print["PROBE_STAGE ",name," ",progress["elapsed_seconds"]," s"];
  Export[FileNameJoin[{probeDirectory,"progress.json"}],progress,"RawJSON"];
];
probeCheck[key_, value_] := (probeReport["checks"] = Append[probeReport["checks"], key -> TrueQ[value]]);
probeOption[function_, name_] := First@Cases[Options[function],
  Rule[key_, _] /; SymbolName[key] == name :> key];
probeWrite[] := (
  probeReport["elapsed_seconds"] = N[AbsoluteTime[]-probeStarted];
  Export[FileNameJoin[{probeDirectory,"report.json"}],
    Append[probeReport, "checks" -> KeyValueMap[
      <|"name" -> #1, "passed" -> TrueQ[#2]|> &, probeReport["checks"]]], "RawJSON"];
);
probeFail[message_] := (probeReport["error"] = message; probeWrite[]; Print[message]; Exit[2]);
If[!FileExistsQ[probeAbiss], probeFail["Vendor ABISS entry point is missing."]];
(* FeynArts 3.12 defines the obsolete Discard alias without declaring its
   package context. Newer Wolfram versions have a protected System`Discard.
   Declare the package-local symbol; never unprotect the system symbol. *)
Symbol["FeynArts`Discard"];
probeStage["load_abiss_begin"];
Get[probeAbiss];
probeStage["load_abiss_end"];
If[Length[DownValues[ABISS`AmpSquare]] == 0, probeFail["ABISS AmpSquare did not load."]];
Get[FileNameJoin[{probeFixtureDirectory,"ew_born_reference.wls"}]];
ABISS`SetPath[probeDirectory <> "/"];
probeStage["kinematics_begin"];
probeProcess = {FeynArts`F[2,{1}],-FeynArts`F[2,{1}]} ->
               {FeynArts`F[3,{3,o}],-FeynArts`F[3,{3,o}]};
ABISS`SetProcess[probeProcess];
CreateDirectory[FileNameJoin[{probeDirectory,"input"}]];
Get[FileNameJoin[{DirectoryName[$InputFileName], "common", "eeff_inputs.wl"}]];
probeKinematics = HepEEffKinematics[Global`mt];
Put[probeKinematics, FileNameJoin[{probeDirectory,"input","kinematics.m"}]];
ABISS`ImportInput[probeOption[ABISS`ImportInput,"Kinematics"] -> True,
  probeOption[ABISS`ImportInput,"IntegralFamilies"] -> False,
  probeOption[ABISS`ImportInput,"EquivalenceClass"] -> False];
ABISS`SetZeroMassParticles[{Global`mu->0,Global`md->0,Global`mc->0,
                           Global`ms->0,Global`me->0}];
probeStage["kinematics_end"];
probeNoElectronScalar = FeynArts`ExcludeFieldPoints -> {
  FeynArts`FieldPoint[0|1][-FeynArts`F[2,{1}],FeynArts`F[2,{1}],FeynArts`S[1|10]],
  FeynArts`FieldPoint[0|1][-FeynArts`F[2,{1}],FeynArts`F[2,{1}],FeynArts`S[2|20]],
  FeynArts`FieldPoint[0|1][-FeynArts`F[2,{1}],FeynArts`F[1,{1}],FeynArts`S[3|30]]};
SetOptions[FeynArts`InsertFields,
  FeynArts`Model -> "SMbgfQCD_Anglerfish_Modified",
  FeynArts`GenericModel -> "Lorentzbgf",
  FeynArts`InsertionLevel -> {FeynArts`Particles},
  FeynArts`Restrictions -> {probeNoElectronScalar,FeynArts`NoQuarkMixing}];
probeTopologies = FeynArts`CreateTopologies[0,2->2];
ewKeys={"gamma_gamma","gamma_Z","Z_gamma","Z_Z"};
ewPairs={{1,1},{1,2},{2,1},{2,2}};
Clear[ewAmplitudes,ewInterference,ewColourChannel];
ewAmplitudes[process_,boson_] := Module[{fields,object},
  fields=FeynArts`InsertFields[probeTopologies,process,
    FeynArts`LastSelections->{FeynArts`V[boson]}];
  object=FeynArts`CreateFeynAmp[fields,FeynArts`GaugeRules->{_FeynArts`GaugeXi->1}];
  DeleteCases[ABISS`ExtractAmplitude[object],0]
];
ewInterference[first_,second_] := Total[Flatten[Table[
  ABISS`AmpSquare[first[[i]],second[[j]],
    probeOption[ABISS`AmpSquare,"MeanOverInitialState"]->True,
    probeOption[ABISS`AmpSquare,"ColourAlgebra"]->True],
  {i,Length[first]},{j,Length[second]}]]];
ewColourChannel[a_,b_] := Module[{process,amplitudes,values},
  probeStage["ew_colour_channel_"<>ToString[a]<>"_"<>ToString[b]];
  process={FeynArts`F[2,{1}],-FeynArts`F[2,{1}]} ->
    {FeynArts`F[3,{3,a}],-FeynArts`F[3,{3,b}]};
  ABISS`SetProcess[process];
  amplitudes={ewAmplitudes[process,10],ewAmplitudes[process,20]};
  values=Table[ewInterference[amplitudes[[pair[[1]]]],amplitudes[[pair[[2]]]]],
    {pair,ewPairs}];
  <|"top_colour"->a,"antitop_colour"->b,
    "gamma_amplitudes"->Length[amplitudes[[1]]],"Z_amplitudes"->Length[amplitudes[[2]]],
    "amplitudes"->amplitudes,"contributions"->AssociationThread[ewKeys,values]|>
];
ewChannels=Flatten[Table[ewColourChannel[a,b],{a,3},{b,3}]];
Put[ewChannels,FileNameJoin[{probeDirectory,"colour_channels.m"}]];
probeReport["colour_channels"]=Map[KeyDrop[#,{"amplitudes","contributions"}]&,ewChannels];
probeCheck["explicit_gamma_Z_colour_channel_counts",And@@Map[
  #1["gamma_amplitudes"]==If[#1["top_colour"]==#1["antitop_colour"],1,0] &&
  #1["Z_amplitudes"]==If[#1["top_colour"]==#1["antitop_colour"],1,0] &,ewChannels]];
ewSymbolic=AssociationMap[Function[key,Total[Map[#1["contributions"][key]&,ewChannels]]],ewKeys];
Put[ewSymbolic,FileNameJoin[{probeDirectory,"gamma_Z_colour_summed_interferences.m"}]];
ABISS`SetProcess[probeProcess];
probeReport["normalization"]="e=1; average initial spins, sum final spins and all nine top/antitop colour combinations";
probeReport["physical_parameters"]=<|"sqrt_s_GeV"->"500","mt_GeV"->"172.69",
  "MZ_GeV"->"91.1876","sin2_thetaW"->"0.23122","GammaZ_GeV"->"0",
  "electron_mass_GeV"->"0"|>;
Clear[ewEvaluate,ewNumberString];
ewNumberString[value_]:=ToString[N[value,60],InputForm];
ewEvaluate[expression_,reference_] := Module[{rules,momenta,propagator,scalar,result,gl,gt},
  gl=reference["electron_chiral_couplings"]; gt=reference["top_chiral_couplings"];
  rules={ABISS`d->4,Global`d->4,Global`dim->4,Global`EL->1,
    Global`mt->reference["mass"],Global`MT->reference["mass"],Global`MT2->reference["mass"]^2,
    Global`me->0,Global`ME->0,Global`ME2->0,
    Global`mz->reference["mz"],Global`mzC->reference["mz"],
    Global`MZ->reference["mz"],Global`MZ2->reference["mz"]^2,
    Global`s->reference["s"],Global`t->reference["t"],Global`u->reference["u"],
    Global`gAl->1,Global`gAu->-2/3,Global`Ql->-1,Global`Qu->2/3,
    Global`gZlL->gl[[1]],Global`gZlR->gl[[2]],Global`gZlLC->gl[[1]],Global`gZlRC->gl[[2]],
    Global`gZuL->gt[[1]],Global`gZuR->gt[[2]],Global`gZuLC->gt[[1]],Global`gZuRC->gt[[2]]};
  momenta={Global`p1->reference["momenta"][[1]],Global`p2->reference["momenta"][[2]],
    Global`p3->reference["momenta"][[3]],Global`p4->reference["momenta"][[4]],
    FeynArts`FourMomentum[FeynArts`Incoming,1]->reference["momenta"][[1]],
    FeynArts`FourMomentum[FeynArts`Incoming,2]->reference["momenta"][[2]],
    FeynArts`FourMomentum[FeynArts`Outgoing,1]->reference["momenta"][[3]],
    FeynArts`FourMomentum[FeynArts`Outgoing,2]->reference["momenta"][[4]]};
  propagator[mom_,mass_] := Module[{v=mom/.momenta},
    If[!VectorQ[v] || Length[v]!=4,Return[ewUnresolvedPropagator[mom,mass]]];
    1/(Total[{1,-1,-1,-1}v^2]-mass^2)];
  (* The Born-only ImportInput call intentionally omits integral families.
     ABISS initializes ExternalMomenta inside that omitted branch, so its
     automatic SP4[external,...] -> SP conversion has not been installed
     for this process. Evaluate only known external vectors here. This is
     not a replacement of loop SP4 products by d-dimensional SP products. *)
  scalar[first_,second_] := Module[{v=first/.momenta,w=second/.momenta},
    If[!VectorQ[v] || !VectorQ[w] || Length[v]!=4 || Length[w]!=4,
      Return[ewUnresolvedScalarProduct[first,second]]];
    Total[{1,-1,-1,-1}v w]];
  result=expression/.{ABISS`PropList->Times,ABISS`SPList->Times};
  result=result/.Global`KiraPropagator[mom_,mass_]:>propagator[mom,mass];
  result=result/.{ABISS`SP4[first_,second_]:>scalar[first,second],
                  ABISS`SP[first_,second_]:>scalar[first,second]};
  FullSimplify[result/.rules]
];
probeReport["kinematics_adapter"]="SP and SP4 products are evaluated only for explicitly supplied external four-vectors with metric (+---); no loop-dimensional products are identified.";
(* Three physical angles, plus two explicit coupling controls at +3/5.
   The controls isolate vector-vector and axial-axial Z currents. *)
ewCases={{"physical",-3/5},{"physical",0},{"physical",3/5},
         {"vector_control",3/5},{"axial_control",3/5}};
ewResults=Table[Module[{reference,actual,residuals,label,numeric,relativeErrors},
  label=case[[1]]<>"_cos_"<>ToString[case[[2]],InputForm];
  probeStage["independent_trace_"<>label];
  reference=HepEWBornReference[case[[2]],case[[1]]];
  If[reference===$Failed,probeFail["Independent reference rejected the selected case."]];
  probeCheck[label<>"_gamma5_algebra",reference["gamma5_algebra_passed"]];
  actual=AssociationMap[ewEvaluate[ewSymbolic[#],reference]&,ewKeys];
  numeric=And@@(NumericQ/@Values[actual]);
  probeCheck[label<>"_all_contributions_numeric",numeric];
  residuals=AssociationMap[FullSimplify[actual[#]-reference["contributions"][#]]&,ewKeys];
  Do[probeCheck[label<>"_"<>key<>"_exact",residuals[key]===0],{key,ewKeys}];
  probeCheck[label<>"_total_exact",FullSimplify[Total[Values[actual]]-reference["total"]]===0];
  relativeErrors=If[numeric,AssociationMap[
    Abs[N[residuals[#],80]]/Max[1,Abs[N[reference["contributions"][#],80]]]&,ewKeys],<||>];
  <|"label"->label,"mode"->case[[1]],"costheta"->case[[2]],
    "actual"->actual,"reference"->reference["contributions"],"residuals"->residuals,
    "total"->FullSimplify[Total[Values[actual]]],"reference_total"->reference["total"],
    "scaled_errors"->relativeErrors|>
],{case,ewCases}];
Put[ewResults,FileNameJoin[{probeDirectory,"exact_comparisons.m"}]];
ewForwardMinusBackward=FullSimplify[ewResults[[3]]["total"]-ewResults[[1]]["total"]];
ewReferenceForwardMinusBackward=FullSimplify[ewResults[[3]]["reference_total"]-ewResults[[1]]["reference_total"]];
probeCheck["physical_photon_even_under_angle_reversal",
  FullSimplify[ewResults[[3]]["actual"]["gamma_gamma"]-ewResults[[1]]["actual"]["gamma_gamma"]]===0];
probeCheck["physical_parity_odd_part_nonzero_and_correct",
  TrueQ[ewForwardMinusBackward!=0] && FullSimplify[ewForwardMinusBackward-ewReferenceForwardMinusBackward]===0];
probeCheck["physical_total_positive",And@@Table[TrueQ[ewResults[[i]]["total"]>0],{i,3}]];
probeReport["comparisons"]=Map[Function[result,<|
  "mode"->result["mode"],"costheta"->ToString[result["costheta"],InputForm],
  "abiss_contributions"->Map[ewNumberString,result["actual"]],
  "independent_contributions"->Map[ewNumberString,result["reference"]],
  "exact_residuals"->Map[ToString[#,InputForm]&,result["residuals"]],
  "abiss_total"->ewNumberString[result["total"]],
  "independent_total"->ewNumberString[result["reference_total"]],
  "scaled_errors"->Map[ewNumberString,result["scaled_errors"]]|>],ewResults];
probeReport["forward_minus_backward_at_abs_costheta_0p6"]=ewNumberString[ewForwardMinusBackward];
probeReport["parity_note"]="Pointwise angular difference, not an integrated forward-backward asymmetry.";
probeReport["passed"]=And@@Values[probeReport["checks"]];
probeWrite[];
If[TrueQ[probeReport["passed"]],Print["EW_BORN_PROBE_PASS"];Exit[0],
  Print["EW_BORN_PROBE_FAILED: inspect report.json and exact_comparisons.m"];Exit[2]];
