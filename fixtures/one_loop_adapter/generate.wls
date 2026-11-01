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
  "process" -> "e- e+ -> t tbar", "loop_order" -> 1,
  "model" -> "SMbgfQCD_Anglerfish_Modified",
  "scope" -> "One generated photon-mediated ttbar QCD vertex graph interfered with the photon Born graph; native ABISS dimensional decomposition, family detection and Kira export.",
  "checks" -> <||>, "abiss_source" -> probeAbiss,
  "limitations" -> {"One bare QCD vertex graph at fixed diagonal external colour, not the complete one-loop amplitude.",
    "No counterterms, UV/IR cancellation, numerical master-integral evaluation or physical cross-section claim."}|>;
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
  Export[FileNameJoin[{probeDirectory,"generation_report.json"}],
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
ABISS`SetPath[probeDirectory <> "/"];
probeStage["kinematics_begin"];
probeProcess = {FeynArts`F[2,{1}],-FeynArts`F[2,{1}]} ->
               {FeynArts`F[3,{3,1}],-FeynArts`F[3,{3,1}]};
ABISS`SetProcess[probeProcess];
CreateDirectory[FileNameJoin[{probeDirectory,"input"}]];
Get[FileNameJoin[{DirectoryName[$InputFileName], "..", "common", "eeff_inputs.wl"}]];
probeKinematics = HepEEffKinematics[Global`mt];
Put[probeKinematics, FileNameJoin[{probeDirectory,"input","kinematics.m"}]];
Export[FileNameJoin[{probeDirectory,"input","integral_families.m"}],
  "userLoopMomenta = {q1};\nuserIntegralFamiliesNames = {};\n","Text"];
ABISS`ImportInput[];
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
probeStage["generate_single_qcd_vertex"];
olBornFields=FeynArts`InsertFields[FeynArts`CreateTopologies[0,2->2],probeProcess,
  FeynArts`LastSelections->{FeynArts`V[10]}];
olLoopTopologies=FeynArts`CreateTopologies[1,2->2,
  FeynArts`ExcludeTopologies->FeynArts`Loops[Except[3]]];
olLoopFields=FeynArts`InsertFields[olLoopTopologies,probeProcess,
  FeynArts`LastSelections->{FeynArts`V[5],FeynArts`V[10]}];
olBornObject=FeynArts`CreateFeynAmp[olBornFields,FeynArts`GaugeRules->{_FeynArts`GaugeXi->1}];
olLoopObject=FeynArts`CreateFeynAmp[olLoopFields,FeynArts`GaugeRules->{_FeynArts`GaugeXi->1}];
olBorn=ABISS`ExtractAmplitude[olBornObject];
olLoop=ABISS`ExtractAmplitude[olLoopObject];
Put[olBornObject,FileNameJoin[{probeDirectory,"born_feynarts.m"}]];
Put[olLoopObject,FileNameJoin[{probeDirectory,"loop_feynarts.m"}]];
probeReport["born_amplitudes"]=Length[olBorn];
probeReport["loop_amplitudes"]=Length[olLoop];
probeCheck["exactly_one_photon_born_and_one_qcd_vertex",Length[olBorn]==1 && Length[olLoop]==1];
If[Length[olBorn]!=1 || Length[olLoop]!=1,probeFail["Selection did not produce exactly one Born and one QCD vertex graph."]];
probeStage["native_square_and_save"];
ABISS`SquareAndSave[olLoop,olBorn];
olRaw=FileNameJoin[{probeDirectory,"interferences","dim4","Contribution_1_1.m"}];
If[!FileExistsQ[olRaw],probeFail["ABISS did not save the graph interference."]];
If[Get[olRaw]===0,probeFail["Selected graph interference unexpectedly vanishes."]];
olSnapshots={};
Clear[olSnapshot];
olSnapshot[source_,destination_] := Module[{input,output,bytes,copy},
  If[!DirectoryQ[DirectoryName[destination]],
    CreateDirectory[DirectoryName[destination],CreateIntermediateDirectories->True]];
  input=OpenRead[source,BinaryFormat->True];bytes=BinaryReadList[input,"Byte"];Close[input];
  output=OpenWrite[destination,BinaryFormat->True];BinaryWrite[output,bytes,"Byte"];Close[output];
  input=OpenRead[destination,BinaryFormat->True];copy=BinaryReadList[input,"Byte"];Close[input];
  If[bytes=!=copy,probeFail["Byte-preserving snapshot failed."]];
  AppendTo[olSnapshots,<|"path"->destination,"bytes"->Length[bytes],"exact_content_match"->True|>];
];
olSnapshot[olRaw,FileNameJoin[{probeDirectory,"interferences","dim4","no_dimrem","Contribution_1_1.m"}]];
probeStage["native_dimensional_remnants"];
ABISS`ComputeDimRemAndSave[1,1,probeOption[ABISS`ComputeDimRemAndSave,"Overwrite"]->True];
probeStage["native_family_detection"];
ABISS`CompleteIntegralFamilies[];
If[!ListQ[Global`userIntegralFamiliesNames] || Length[Global`userIntegralFamiliesNames]!=1,
  probeFail["Expected one automatically detected integral family for this vertex."]];
probeStage["native_momentum_shift"];
Do[olSnapshot[
  FileNameJoin[{probeDirectory,"interferences","dim"<>ToString[dimension],"Contribution_1_1.m"}],
  FileNameJoin[{probeDirectory,"interferences","dim"<>ToString[dimension],"no_shift","Contribution_1_1.m"}]
],{dimension,{4,6,8}}];
ABISS`ShiftAndSave[1,1,probeOption[ABISS`ShiftAndSave,"Overwrite"]->True];
probeReport["preserved_native_inputs"]=olSnapshots;
probeCheck["native_inputs_preserved_without_metadata_copy",Length[olSnapshots]==4 &&
  And@@Lookup[olSnapshots,"exact_content_match"]];
probeStage["native_kira_integral_export"];
ABISS`GenerateAndSaveKiraInput[1,1];
olDimensions={4,6,8};
olTargets={};
olRoundTrips={};
Clear[olInverseIntegral,olRationalIntegrand];
olInverseIntegral[top_,masses_List,indices___Integer] := Module[{props,ms,exponents={indices},rules},
  props=Global`userPropagatorMomenta[top]; ms=Global`userIntegralMasses[top];
  rules=Table[Symbol["Global`M"<>ToString[i]]->masses[[i]],{i,Length[masses]}];
  ms=ms/.rules;
  If[!ListQ[props] || Length[props]!=Length[exponents],Return[olInvalidIntegral[top,masses,indices]]];
  Times@@MapThread[(ABISS`SP[#1,#1]-#2^2)^(-#3)&,{props,ms,exponents}]
];
olRationalIntegrand[expression_] := Module[{result},
  result=expression/.{ABISS`PropList->Times,ABISS`SPList->Times};
  result=result/.Global`KiraPropagator[mom_,mass_]:>1/(ABISS`SP[mom,mom]-mass^2);
  result=Expand[result]/.ABISS`Private`momentumLaw/.ABISS`Private`userMandelstam/.
    ABISS`Private`userKinematics;
  Together[result]
];
Do[Module[{input,exported,source,target,inverse,residual,ints},
  input=FileNameJoin[{probeDirectory,"interferences","dim"<>ToString[dimension],"Contribution_1_1.m"}];
  exported=FileNameJoin[{probeDirectory,"kira_input","dim"<>ToString[dimension],"Contribution_1_1.m"}];
  If[!FileExistsQ[input] || !FileExistsQ[exported],probeFail["Missing native dimensional channel output."]];
  source=Get[input]; target=Get[exported];
  ints=DeleteDuplicates[Cases[target,Global`userIntegral[__],Infinity]];
  olTargets=Union[olTargets,ints];
  inverse=target/.Global`userIntegral[top_,masses_List,indices___Integer]:>
    olInverseIntegral[top,masses,indices];
  residual=Together[olRationalIntegrand[source]-olRationalIntegrand[inverse]];
  probeCheck["dim"<>ToString[dimension]<>"_exact_export_roundtrip",residual===0];
  AppendTo[olRoundTrips,<|"dimension"->dimension,"scalar_integral_count"->Length[ints],
    "channel_is_zero"->TrueQ[source===0],"exact_roundtrip_residual"->ToString[residual,InputForm]|>];
],{dimension,olDimensions}];
probeReport["dimensional_channels"]=olRoundTrips;
probeCheck["generated_nonempty_scalar_integrals",Length[olTargets]>0];
Put[olTargets,FileNameJoin[{probeDirectory,"generated_targets.m"}]];
probeReport["generated_scalar_integral_count"]=Length[olTargets];
probeReport["detected_families"]=ToString[#,InputForm]& /@ Global`userIntegralFamiliesNames;
If[!And@@Values[probeReport["checks"]],probeFail["Native ABISS graph or integral-export validation failed."]];
ABISS`SaveScalarIntegrals["scalar_integrals"];
probeStage["native_kira_run_export"];
Block[{$Context="Global`",$ContextPath={"Global`","ABISS`","System`"}},
  ABISS`GenerateKiraRun[probeOption[ABISS`GenerateKiraRun,"ExplicitMasses"]->True]];
olFolders=Select[FileNames["*",FileNameJoin[{probeDirectory,"kira_run"}]],
  DirectoryQ[#] && FileNameTake[#]!="master_integrals"&];
probeCheck["one_concrete_kira_family_exported",Length[olFolders]==1 &&
  And@@(FileExistsQ[FileNameJoin[{First[olFolders],#}]]& /@
    {"jobs.yaml","export.yaml","myintegrals","config/kinematics.yaml","config/integralfamilies.yaml"})];
probeReport["kira_work_directories"]=olFolders;
probeReport["passed"]=And@@Values[probeReport["checks"]];
probeWrite[];
If[TrueQ[probeReport["passed"]],Print["ONE_LOOP_GENERATION_PASS"];Exit[0],Exit[2]];
