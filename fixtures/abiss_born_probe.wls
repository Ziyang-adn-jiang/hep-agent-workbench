(* Run only through the agent's confined, single-core worker. *)
$HistoryLength = 0;
probeStarted = AbsoluteTime[];
probeFixtureDirectory = DirectoryName[$InputFileName];
probeRoot = Environment["HEP_AGENT_ROOT"];
If[!StringQ[probeRoot] || probeRoot == "", probeRoot = Environment["HEP_WRITE_ROOT"]];
If[!StringQ[probeRoot] || probeRoot == "", Print["HEP_AGENT_ROOT is required."]; Exit[2]];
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
  "scope" -> "Real FeynArts fixed-colour gamma/Z Born generation, explicit nine-colour-channel ABISS photon square, independent Born vector-current Ward and trace checks. This is not two-loop production validation.",
  "checks" -> <||>, "abiss_source" -> probeAbiss,
  "limitations" -> {"Born electromagnetic vector-current check only.",
    "The Z amplitudes are generated and counted, but their full interference is not checked.",
    "No loop-level, UV-renormalization, gamma5, infrared-subtraction or two-loop validation."}|>;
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
Get[FileNameJoin[{probeFixtureDirectory, "ward_probe.wls"}]];
probeStage["independent_reference_begin"];
probeReference = HepBornWardReference[];
probeStage["independent_reference_end"];
probeReport["checks"] = probeReference["checks"];
If[!TrueQ[probeReference["passed"]], probeFail["Independent Born reference or Ward check failed."]];
probeReport["kinematics"] = AssociationMap[
  ToString[probeReference[#], InputForm] &, {"mass","s","t","u","costheta"}];
probeReport["normalization"] = "e=1, Qe=-1, Qt=2/3, Nc=3; average initial spins, sum final spins and colours";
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
probeStage["gamma_z_generation_begin"];
probeFields = FeynArts`InsertFields[probeTopologies,probeProcess,
  FeynArts`LastSelections->{FeynArts`V[10|20]}];
probeAmplitudeObject = FeynArts`CreateFeynAmp[probeFields,
  FeynArts`GaugeRules->{_FeynArts`GaugeXi->1}];
probeAmplitudes = ABISS`ExtractAmplitude[probeAmplitudeObject];
probeStage["gamma_z_generation_end"];
Put[probeAmplitudeObject, FileNameJoin[{probeDirectory,"born_gamma_z_amplitudes.m"}]];
probeReport["fixed_colour_born_gamma_z_amplitudes"] = Length[probeAmplitudes];
probeCheck["gamma_z_born_count", Length[probeAmplitudes] == 2];
If[Length[probeAmplitudes] != 2, probeFail["Expected exactly two gamma/Z Born amplitudes."]];
probeStage["photon_generation_begin"];
probePhotonFields = FeynArts`InsertFields[probeTopologies,probeProcess,
  FeynArts`LastSelections->{FeynArts`V[10]}];
probePhotonObject = FeynArts`CreateFeynAmp[probePhotonFields,
  FeynArts`GaugeRules->{_FeynArts`GaugeXi->1}];
probePhoton = ABISS`ExtractAmplitude[probePhotonObject];
probeStage["photon_generation_end"];
probeReport["fixed_colour_photon_born_amplitudes"] = Length[probePhoton];
probeCheck["photon_born_count", Length[probePhoton] == 1];
If[Length[probePhoton] != 1, probeFail["Expected exactly one photon Born amplitude."]];
probeStage["abiss_square_begin"];
probeSquare = ABISS`AmpSquare[First[probePhoton],First[probePhoton],
  probeOption[ABISS`AmpSquare,"MeanOverInitialState"]->True,
  probeOption[ABISS`AmpSquare,"ColourAlgebra"]->True];
probeStage["abiss_square_end"];
Put[probeSquare, FileNameJoin[{probeDirectory,"photon_square_abiss_fixed_colour.m"}]];
(* An explicit colour in F[3,{generation,colour}] is a fixed external
   state. Equal labels o on the two legs remove the delta before squaring.
   Generate every physical pair of final colours; do not insert an Nc
   factor into the output of AmpSquare. *)
Clear[probeColourChannel];
probeColourChannel[a_,b_] := Module[{process,fields,amps,squared},
  probeStage["colour_channel_"<>ToString[a]<>"_"<>ToString[b]];
  process = {FeynArts`F[2,{1}],-FeynArts`F[2,{1}]} ->
    {FeynArts`F[3,{3,a}],-FeynArts`F[3,{3,b}]};
  ABISS`SetProcess[process];
  fields = FeynArts`InsertFields[probeTopologies,process,
    FeynArts`LastSelections->{FeynArts`V[10]}];
  amps = ABISS`ExtractAmplitude[FeynArts`CreateFeynAmp[fields,
    FeynArts`GaugeRules->{_FeynArts`GaugeXi->1}]];
  amps = DeleteCases[amps,0];
  squared = Total[Flatten[Table[ABISS`AmpSquare[amps[[i]],amps[[j]],
    probeOption[ABISS`AmpSquare,"MeanOverInitialState"]->True,
    probeOption[ABISS`AmpSquare,"ColourAlgebra"]->True],
    {i,Length[amps]},{j,Length[amps]}]]];
  <|"top_colour"->a,"antitop_colour"->b,
    "nonzero_amplitudes"->Length[amps],"square"->squared|>
];
probeColourChannels = Flatten[Table[probeColourChannel[a,b],{a,3},{b,3}]];
Put[probeColourChannels,FileNameJoin[{probeDirectory,"photon_colour_channels.m"}]];
probeCheck["explicit_colour_channel_counts", And @@ Map[
  #1["nonzero_amplitudes"] == If[#1["top_colour"] == #1["antitop_colour"],1,0] &,
  probeColourChannels]];
probeReport["colour_channels"] = Map[KeyDrop[#1,"square"] &,probeColourChannels];
probeColourSummedSquare = Total[Lookup[probeColourChannels,"square"]];
Put[probeColourSummedSquare,FileNameJoin[{probeDirectory,"photon_square_abiss_colour_summed.m"}]];
ABISS`SetProcess[probeProcess];
probeMomentumRules = {
  Global`p1 -> probeReference["momenta"][[1]],
  Global`p2 -> probeReference["momenta"][[2]],
  Global`p3 -> probeReference["momenta"][[3]],
  Global`p4 -> probeReference["momenta"][[4]],
  FeynArts`FourMomentum[FeynArts`Incoming,1] -> probeReference["momenta"][[1]],
  FeynArts`FourMomentum[FeynArts`Incoming,2] -> probeReference["momenta"][[2]],
  FeynArts`FourMomentum[FeynArts`Outgoing,1] -> probeReference["momenta"][[3]],
  FeynArts`FourMomentum[FeynArts`Outgoing,2] -> probeReference["momenta"][[4]]};
probeNumericRules = {ABISS`d->4, Global`d->4, Global`dim->4, Global`mt->probeReference["mass"],
  Global`MT->probeReference["mass"],Global`MT2->probeReference["mass"]^2,
  Global`me->0, Global`ME->0, Global`ME2->0,
  Global`s->probeReference["s"],Global`t->probeReference["t"],Global`u->probeReference["u"],
  Global`EL->1,Global`gAl->1,Global`gAu->-2/3,Global`Ql->-1,Global`Qu->2/3};
Clear[probePropagator];
probePropagator[mom_, mass_] := Module[{v = mom /. probeMomentumRules},
  If[!VectorQ[v] || Length[v] != 4, Return[probeUnresolvedPropagator[mom,mass]]];
  1/(Total[{1,-1,-1,-1} v^2]-mass^2)];
probeStage["evaluate_square_begin"];
Clear[probeEvaluateSquare];
probeEvaluateSquare[expression_] := Module[{result},
  result = expression /. {ABISS`PropList->Times,ABISS`SPList->Times};
  result = result /. Global`KiraPropagator[mom_,mass_] :> probePropagator[mom,mass];
  FullSimplify[result /. probeNumericRules]
];
probeEvaluatedFixedColourSquare = probeEvaluateSquare[probeSquare];
probeEvaluatedSquare = probeEvaluateSquare[probeColourSummedSquare];
probeStage["evaluate_square_end"];
Put[probeEvaluatedSquare, FileNameJoin[{probeDirectory,"photon_square_evaluated.m"}]];
probeCheck["abiss_square_numeric", NumericQ[probeEvaluatedSquare]];
probeReport["abiss_fixed_colour_photon_square"] = ToString[N[probeEvaluatedFixedColourSquare,60],InputForm];
probeReport["abiss_colour_summed_photon_square"] = ToString[N[probeEvaluatedSquare,60],InputForm];
probeReport["independent_colour_summed_photon_square"] = ToString[N[probeReference["reference_square"],60],InputForm];
probeCheck["abiss_photon_square_equals_reference",
  FullSimplify[probeEvaluatedSquare-probeReference["reference_square"]] == 0];
probeReport["passed"] = And @@ Values[probeReport["checks"]];
probeWrite[];
If[TrueQ[probeReport["passed"]],Print["BORN_PROBE_PASS"];Exit[0],
  Print["BORN_PROBE_FAILED: inspect report.json and photon_square_evaluated.m"];Exit[2]];
