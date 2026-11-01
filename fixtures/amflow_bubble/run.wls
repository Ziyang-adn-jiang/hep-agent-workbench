(* Absolute AMFlow boundary values and Laurent reconstruction for a massive bubble. *)
$HistoryLength = 0;
work = Environment["HEP_BOUNDARY_WORK"];
reportPath = FileNameJoin[{work, "mathematical_report.json"}];
progress[phase_] := Export[FileNameJoin[{work, "progress.json"}],
  <|"phase" -> phase, "unix_time" -> N[AbsoluteTime[] - AbsoluteTime[{1970, 1, 1}]]|>, "RawJSON"];
fail[msg_] := (Export[reportPath, <|"passed" -> False,
  "scope" -> "one-loop equal-mass bubble absolute boundary and epsilon reconstruction",
  "error" -> msg|>, "RawJSON"]; Exit[1]);
str[x_] := ToString[x, InputForm];
normError[value_, ref_] := Abs[value - ref]/Max[1, Abs[ref]];

CheckAbort[
If[ExpandFileName[$UserBaseDirectory] =!= ExpandFileName[Environment["WOLFRAM_USERBASE"]],
  fail["Wolfram did not adopt the job-local WOLFRAM_USERBASE."]];
Export[FileNameJoin[{work, "wolfram_runtime.json"}],
  <|"user_base_directory" -> $UserBaseDirectory, "temporary_directory" -> $TemporaryDirectory,
    "userbase_environment" -> Environment["WOLFRAM_USERBASE"], "process_id" -> $ProcessID|>, "RawJSON"];
progress["load_amflow"];
Get[Environment["HEP_AMFLOW_PACKAGE"]];
AMFlow`SetReductionOptions["IBPReducer" -> "Kira", "BlackBoxDot" -> 1];
AMFlow`SetReducerOptions["ReductionMode" -> "Kira"];
AMFlow`Private`$DESolverPath = FileNameJoin[{work, "strict_desolver.wl"}];
AMFlow`Private`$WolframPath = Environment["HEP_WOLFRAM_KERNEL"];
AMFlow`SetAMFOptions["D0" -> 4, "DESolver" -> "CPP", "UseCache" -> False,
  "SplitTarget" -> False, "RecursionMode" -> "AMF", "ChopPre" -> 70];

AMFlow`AMFlowInfo["Family"] = probeBubble;
AMFlow`AMFlowInfo["Loop"] = {q};
AMFlow`AMFlowInfo["Leg"] = {p};
AMFlow`AMFlowInfo["Conservation"] = {};
AMFlow`AMFlowInfo["Replacement"] = {p^2 -> s};
AMFlow`AMFlowInfo["Propagator"] = {q^2 - msq, (q + p)^2 - msq};
AMFlow`AMFlowInfo["Numeric"] = {s -> -1, msq -> 1};
AMFlow`AMFlowInfo["Prescription"] = {1};
AMFlow`AMFlowInfo["NThread"] = 1;
targets = {j[probeBubble, 1, 0], j[probeBubble, 1, 1]};
{epslist, workingpre, xorder, exorder, leading} = AMFlow`GenerateNumericalConfig[25, 4];
If[Length[epslist] =!= 12 || leading =!= -2, fail["Unexpected generated epsilon configuration."]];
AMFlow`SetAMFOptions["WorkingPre" -> workingpre, "XOrder" -> xorder, "ExtraXOrder" -> exorder];
Put[{targets, epslist, workingpre, xorder, exorder, leading}, FileNameJoin[{work, "numeric_config.wl"}]];
Export[FileNameJoin[{work, "numeric_config.json"}], <|"epsilon_samples" -> (str /@ epslist),
  "working_precision" -> workingpre, "series_order" -> xorder,
  "extra_series_order" -> exorder, "leading_fit_power" -> leading,
  "amflow_precision_goal" -> 25, "amflow_order_argument" -> 4|>, "RawJSON"];

progress["actual_auxiliary_mass_flow"];
absolute = AMFlow`BlackBoxAMFlow[targets, epslist, FileNameJoin[{work, "cache"}]];
Put[absolute, FileNameJoin[{work, "absolute_samples.wl"}]];
values = targets /. absolute;
If[Dimensions[values] =!= {2, 12} || !(And @@ Flatten[Map[NumberQ, values, {2}]]),
  fail["AMFlow did not return two finite numerical vectors of length twelve."]];
If[!FreeQ[values, Indeterminate | _DirectedInfinity], fail["Nonfinite AMFlow values."]];

progress["independent_absolute_value_oracles"];
oracleT[e_] := N[-Gamma[e - 1], 110];
oracleB[e_] := N[Gamma[e], 110] NIntegrate[(1 + z (1 - z))^(-e), {z, 0, 1},
  WorkingPrecision -> 110, AccuracyGoal -> 85, PrecisionGoal -> 85];
reference = {oracleT /@ epslist, oracleB /@ epslist};
sampleErrors = MapThread[normError, {values, reference}, 2];
samplePassed = TrueQ[Max[Flatten[sampleErrors]] < 10^-40];

progress["laurent_reconstruction"];
fitOfficial = AMFlow`FitEps[epslist, #, leading] & /@ values;
(* Independent scaled interpolation avoids AMFlow FitEps's final Chop. *)
scale = First[epslist];
vandermonde = N[Table[(epslist[[i]]/scale)^n,
  {i, Length[epslist]}, {n, 0, Length[epslist] - 1}], workingpre];
fitRawCoefficients = Table[
  LinearSolve[vandermonde, N[epslist^2 values[[i]], workingpre]], {i, 2}];
fitRaw = Table[Sum[fitRawCoefficients[[i, n + 1]]/scale^n eps^(n - 2),
  {n, 0, Length[epslist] - 1}], {i, 2}];
Put[<|"official_fit" -> fitOfficial, "unchopped_scaled_fit" -> fitRaw|>,
  FileNameJoin[{work, "laurent_fits.wl"}]];

(* Feynman-parameter log moments are an independent coefficient oracle. *)
moments = Table[If[n == 0, 1,
  NIntegrate[Log[1 + z (1 - z)]^n, {z, 0, 1}, WorkingPrecision -> 110,
    AccuracyGoal -> 85, PrecisionGoal -> 85]], {n, 0, 3}];
referenceT = Normal[Series[-Gamma[eps - 1], {eps, 0, 2}]];
referenceB = Normal[Series[Normal[Series[Gamma[eps], {eps, 0, 2}]]
  Sum[(-eps)^n moments[[n + 1]]/n!, {n, 0, 3}], {eps, 0, 2}]];
coefficientRows = Flatten[Table[With[
  {ref = N[Coefficient[{referenceT, referenceB}[[i]], eps, k], 100],
   got = Coefficient[fitRaw[[i]], eps, k],
   official = Coefficient[fitOfficial[[i]], eps, k]},
  <|"integral" -> str[targets[[i]]], "epsilon_power" -> k,
    "value" -> str[got], "reference" -> str[ref],
    "normalized_error" -> str[N[normError[got, ref], 12]],
    "official_fit_agreement_error" -> str[N[normError[official, got], 12]],
    "passed" -> TrueQ[normError[got, ref] < 10^-20 && normError[official, ref] < 10^-20]|>],
  {i, 2}, {k, -1, 2}], 1];
spuriousDoublePole = Abs[Coefficient[#, eps, -2]] & /@ fitRaw;
polePassed = TrueQ[Max[spuriousDoublePole] < 10^-25];
coefficientPassed = And @@ Lookup[coefficientRows, "passed"];

progress["mathematics_complete"];
Export[reportPath, <|"passed" -> TrueQ[samplePassed && coefficientPassed && polePassed],
  "scope" -> "two absolute one-loop master values, twelve finite epsilon samples, coefficients epsilon^-1 through epsilon^2",
  "conventions" -> <|"dimension" -> "D=4-2 epsilon", "measure_per_loop" -> "d^D q/(i pi^(D/2))",
    "propagators" -> {"q^2-m^2+i0", "(q+p)^2-m^2+i0"},
    "kinematics" -> "m^2=1, p^2=-1", "extra_exponential_gamma_factor" -> False|>,
  "targets" -> (str /@ targets), "epsilon_samples" -> (str /@ epslist),
  "sample_normalized_errors" -> Map[str[N[#, 12]] &, sampleErrors, {2}],
  "max_sample_normalized_error" -> str[N[Max[Flatten[sampleErrors]], 12]],
  "sample_tolerance" -> "1e-40", "coefficient_tolerance" -> "1e-20",
  "spurious_epsilon_minus2" -> (str /@ spuriousDoublePole),
  "spurious_pole_tolerance" -> "1e-25", "coefficient_rows" -> coefficientRows,
  "checks" -> {
    <|"name" -> "absolute_finite_epsilon_values", "passed" -> samplePassed|>,
    <|"name" -> "independent_laurent_coefficients", "passed" -> coefficientPassed|>,
    <|"name" -> "unchopped_absence_of_double_pole", "passed" -> polePassed|>},
  "oracle_formulae" -> {"T(epsilon)=-Gamma(epsilon-1)",
    "B(epsilon)=Gamma(epsilon) integral_0^1 (1+z(1-z))^(-epsilon) dz"}
|>, "RawJSON"];
Exit[If[TrueQ[samplePassed && coefficientPassed && polePassed], 0, 1]],
fail["AMFlow or validation aborted."]];
