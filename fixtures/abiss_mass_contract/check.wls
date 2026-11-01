(* Native ABISS interface experiment, not a new one-loop result. *)
$HistoryLength = 0;
started = AbsoluteTime[];
SetDirectory[Environment["HEP_PROBE_DIR"]];
Symbol["FeynArts`Discard"];
Get[Environment["HEP_ABISS_PATH"]];
option[f_, name_] := First@Cases[Options[f], Rule[k_, _] /; SymbolName[k] == name :> k];
Get[FileNameJoin[{DirectoryName[$InputFileName], "..", "common", "eeff_inputs.wl"}]];
ABISS`SetPath[Directory[] <> "/"];
process = {FeynArts`F[2, {1}], -FeynArts`F[2, {1}]} ->
  {FeynArts`F[4, {3, o}], -FeynArts`F[4, {3, o}]};
ABISS`SetProcess[process];
CreateDirectory["input"];
kinematics = HepEEffKinematics[mb];
Put[kinematics, "input/kinematics.m"];
ABISS`ImportInput[option[ABISS`ImportInput,"Kinematics"] -> True,
  option[ABISS`ImportInput,"IntegralFamilies"] -> False,
  option[ABISS`ImportInput,"EquivalenceClass"] -> False];
SetOptions[FeynArts`InsertFields,
  FeynArts`Model -> "SMbgfQCD_Anglerfish_Modified",
  FeynArts`GenericModel -> "Lorentzbgf",
  FeynArts`InsertionLevel -> {FeynArts`Particles},
  FeynArts`Restrictions -> {FeynArts`NoQuarkMixing}];
fields = FeynArts`InsertFields[FeynArts`CreateTopologies[0, 2 -> 2], process,
  FeynArts`LastSelections -> {FeynArts`V[10]}];
fa = FeynArts`CreateFeynAmp[fields, FeynArts`GaugeRules -> {_FeynArts`GaugeXi -> 1}];
amps = ABISS`ExtractAmplitude[fa];
Put[fa, "photon_born_feynarts.m"];
If[Length[amps] =!= 1, Print["Unexpected photon Born multiplicity"]; Exit[2]];
amp = First[amps];
(* This is an explicit alternative for testing the interface. It is not
   silently substituted into any existing production run. *)
externalOnly = HepMasslessIncomingElectrons[amp];
square[x_] := ABISS`AmpSquare[x, x,
  option[ABISS`AmpSquare,"MeanOverInitialState"] -> True,
  option[ABISS`AmpSquare,"ColourAlgebra"] -> True];
ABISS`SetZeroMassParticles[{}];
Print["MASS_AUDIT kinematics_only"];
kinematicsOnly = square[amp];
Print["MASS_AUDIT external_spinors_only"];
externalSquare = square[externalOnly];
ABISS`SetZeroMassParticles[{me -> 0}];
Print["MASS_AUDIT global_massless"];
globalSquare = square[amp];
Put[kinematicsOnly, "square_kinematics_only.m"];
Put[externalSquare, "square_external_only.m"];
Put[globalSquare, "square_global_massless.m"];
difference = Expand[kinematicsOnly - externalSquare];
Put[difference, "kinematics_only_difference.m"];
same = Expand[externalSquare-globalSquare] === 0;
(* A scalar electron-mass factor is a negative control for the scope of
   SetZeroMassParticles: it is outside the external spinor chain. *)
ABISS`SetZeroMassParticles[{}];
spectatorKeep = square[ME externalOnly];
ABISS`SetZeroMassParticles[{me -> 0}];
spectatorZero = square[ME externalOnly];
Put[spectatorKeep, "scalar_mass_factor_retained.m"];
checks = <|
  "one_photon_born" -> (Length[amps] == 1),
  "input_kinematics_imported_exactly" -> SameQ[ABISS`Private`userKinematics, kinematics],
  "external_lightlike_does_not_remove_spinor_mass" -> (!FreeQ[kinematicsOnly, me] && difference =!= 0),
  "explicit_massless_spinors_equal_global_massless_for_photon_born" -> same,
  "native_projection_has_no_uncontracted_spinors_or_chains" -> FreeQ[
    {kinematicsOnly, externalSquare, globalSquare},
    _Global`DiracSpinor | _ABISS`Private`myFermionChain],
  "kinematics_only_mass_residual_matches_exact_formula" -> TrueQ[Expand[
    difference - EL^4 gAd^2 gAl^2 me^2 (8 mb^2/s^2 + (2 ABISS`d-4)/s)] === 0],
  "global_mass_rule_also_removes_nonspinor_mass_factor" -> (spectatorKeep =!= 0 && spectatorZero === 0)
|>;
report = <|"passed" -> And@@Values[checks], "scientific_acceptance" -> False,
  "scope" -> "ABISS native mass/kinematics interface at photon Born; not a one-loop equivalence or gamma5 test",
  "checks" -> KeyValueMap[<|"name" -> #1, "passed" -> TrueQ[#2]|>&,checks],
  "abiss_source" -> Environment["HEP_ABISS_PATH"],
  "difference" -> ToString[difference,InputForm],
  "elapsed_seconds" -> N[AbsoluteTime[]-started]|>;
Export["report.json",report,"RawJSON"];
Exit[If[TrueQ[report["passed"]],0,2]];
