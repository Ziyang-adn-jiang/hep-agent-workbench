(* Genuine two-loop one-mass vacuum sunset: absolute boundary and double pole. *)
$HistoryLength = 0;
work = Environment["HEP_SUNSET_WORK"];
reportPath = FileNameJoin[{work, "mathematical_report.json"}];
fail[msg_] := (Export[reportPath, <|"passed" -> False,
  "scope" -> "two-loop one-mass vacuum sunset absolute boundary", "error" -> msg|>, "RawJSON"]; Exit[1]);
str[x_] := ToString[x, InputForm];
error[a_, b_] := Abs[a - b]/Max[1, Abs[b]];
progress[name_] := Export[FileNameJoin[{work, "progress.json"}], <|"phase" -> name|>, "RawJSON"];
If[ExpandFileName[$UserBaseDirectory] =!= ExpandFileName[Environment["WOLFRAM_USERBASE"]],
  fail["Wolfram did not adopt its job-local user base."]];

CheckAbort[
progress["load_amflow"];
Get[Environment["HEP_AMFLOW_PACKAGE"]];
AMFlow`SetReductionOptions["IBPReducer" -> "Kira", "BlackBoxDot" -> 1];
AMFlow`SetReducerOptions["ReductionMode" -> "Kira"];
AMFlow`Private`$DESolverPath = FileNameJoin[{work, "strict_desolver.wl"}];
AMFlow`Private`$WolframPath = Environment["HEP_WOLFRAM_KERNEL"];
AMFlow`SetAMFOptions["D0" -> 4, "DESolver" -> "CPP", "UseCache" -> False,
  "SplitTarget" -> False, "RecursionMode" -> "AMF", "ChopPre" -> 70,
  "WorkingPre" -> 154, "XOrder" -> 308, "ExtraXOrder" -> 50];
(* Leave AMFlow's correct SingleMass recursion/ending optimizations enabled. *)
AMFlow`AMFlowInfo["Family"] = probeSunset2L;
AMFlow`AMFlowInfo["Loop"] = {q1, q2};
AMFlow`AMFlowInfo["Leg"] = {};
AMFlow`AMFlowInfo["Conservation"] = {};
AMFlow`AMFlowInfo["Replacement"] = {};
AMFlow`AMFlowInfo["Propagator"] = {q1^2 - mu, q2^2, (q1 - q2)^2};
AMFlow`AMFlowInfo["Numeric"] = {mu -> 1};
AMFlow`AMFlowInfo["Prescription"] = {1, 1};
AMFlow`AMFlowInfo["NThread"] = 1;
target = j[probeSunset2L, 1, 1, 1];
(* Explicit twelve-node budget, with the analytically known leading power -2.
   The generic two-loop GenerateNumericalConfig leading power would be -4. *)
epslist = (100 + Range[12])/31622700;
workingpre = 154; xorder = 308; exorder = 50; leading = -2;
Put[{target, epslist, workingpre, xorder, exorder, leading}, FileNameJoin[{work, "numeric_config.wl"}]];
Export[FileNameJoin[{work, "numeric_config.json"}], <|"epsilon_samples" -> (str /@ epslist),
  "working_precision" -> workingpre, "series_order" -> xorder,
  "extra_series_order" -> exorder, "leading_fit_power" -> leading,
  "sample_count" -> 12, "configuration_origin" -> "explicit budget; no boundary values supplied"|>, "RawJSON"];

progress["actual_two_loop_absolute_boundary"];
absolute = AMFlow`BlackBoxAMFlow[{target}, epslist, FileNameJoin[{work, "cache"}]];
Put[absolute, FileNameJoin[{work, "absolute_samples.wl"}]];
values = target /. absolute;
If[Length[values] =!= 12 || !(And @@ (NumberQ /@ values)) ||
   !FreeQ[values, Indeterminate | _DirectedInfinity], fail["Invalid AMFlow two-loop sample vector."]];

progress["independent_gamma_oracle"];
byLoops = -Gamma[eps] Gamma[1 - eps]^2 Gamma[2 eps - 1]/Gamma[2 - eps];
regularNumerator = Gamma[1 + eps] Gamma[1 - eps] Gamma[1 + 2 eps]/(2 (1 - eps) (1 - 2 eps));
closed = regularNumerator/eps^2;
identity = FullSimplify[byLoops/closed, Assumptions -> 0 < eps < 1/2];
If[identity =!= 1, fail["Two independent algebraic forms of the Gamma oracle did not simplify to equality."]];
reference = N[closed /. eps -> #, 110] & /@ epslist;
sampleErrors = MapThread[error, {values, reference}];
samplesPassed = TrueQ[Max[sampleErrors] < 10^-40];
series = Normal[Series[closed, {eps, 0, 2}]];
If[Coefficient[series, eps, -2] =!= 1/2, fail["Unexpected analytic leading double pole."]];
scale = First[epslist];
vander = N[Table[(epslist[[i]]/scale)^n, {i, Length[epslist]},
  {n, 0, Length[epslist] - 1}], workingpre];
fitCoefficients = LinearSolve[vander, N[epslist^2 values, workingpre]];
fit = Sum[fitCoefficients[[n + 1]]/scale^n eps^(n - 2), {n, 0, Length[epslist] - 1}];
official = AMFlow`FitEps[epslist, values, -2];
coefficientRows = Table[With[{got = Coefficient[fit, eps, k], ref = N[Coefficient[series, eps, k], 110],
    officialValue = Coefficient[official, eps, k]},
  <|"epsilon_power" -> k, "value" -> str[got], "reference" -> str[ref],
    "normalized_error" -> str[N[error[got, ref], 12]],
    "official_fit_error" -> str[N[error[officialValue, ref], 12]],
    "passed" -> TrueQ[error[got, ref] < 10^-20 && error[officialValue, ref] < 10^-20]|>], {k, -2, 2}];
coefficientsPassed = And @@ Lookup[coefficientRows, "passed"];
Put[<|"unchopped_fit" -> fit, "official_fit" -> official, "analytic_series" -> series|>,
  FileNameJoin[{work, "laurent_fits.wl"}]];

configFiles = Select[FileNames["config", FileNameJoin[{work, "cache"}], Infinity], FileType[#] === File &];
systemRows = Table[Module[{cfg = Quiet[Check[Get[path], {}]], loops},
  loops = "Loop" /. cfg;
  If[ListQ[loops], <|"path" -> path, "loop_count" -> Length[loops], "loop_momenta" -> str[loops]|>, Nothing]
], {path, configFiles}];
passed = TrueQ[samplesPassed && coefficientsPassed];
Export[reportPath, <|"passed" -> passed,
  "scope" -> "nonfactorized two-loop one-mass vacuum input, absolute finite-epsilon values and epsilon^-2 through epsilon^2 coefficients",
  "input_loop_count" -> 2, "target" -> str[target],
  "conventions" -> <|"dimension" -> "D=4-2 epsilon", "measure_per_loop" -> "d^Dq/(i pi^(D/2))",
    "propagators" -> {"q1^2-mu+i0", "q2^2+i0", "(q1-q2)^2+i0"},
    "mass_squared_mu" -> "1", "external_momenta" -> {}, "extra_euler_gamma_factor" -> False|>,
  "nonfactorized_input_reason" -> "The (q1-q2)^2 denominator couples both loop momenta.",
  "recursive_systems" -> systemRows,
  "recursion_caveat" -> "AMFlow may analytically integrate the single massive line and solve a lower-loop recursive system; this is not a full two-loop coupled-DE test.",
  "gamma_identity_ratio" -> str[identity], "absolute_oracle" -> str[closed],
  "leading_double_pole" -> "1/(2 epsilon^2)",
  "epsilon_samples" -> (str /@ epslist),
  "max_sample_normalized_error" -> str[N[Max[sampleErrors], 12]],
  "coefficient_rows" -> coefficientRows,
  "checks" -> {<|"name" -> "two_loop_absolute_finite_epsilon_values", "passed" -> samplesPassed|>,
    <|"name" -> "double_pole_through_epsilon2_coefficients", "passed" -> coefficientsPassed|>},
  "tolerances" -> <|"finite_epsilon_values" -> "1e-40", "Laurent_coefficients" -> "1e-20"|>
|>, "RawJSON"];
progress[If[passed, "mathematics_complete", "mathematics_failed"]];
Exit[If[passed, 0, 1]], fail["AMFlow or validation aborted."]];
