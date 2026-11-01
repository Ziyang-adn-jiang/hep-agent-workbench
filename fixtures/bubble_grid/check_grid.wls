(* Independent oracles and epsilon reconstruction, after all C++ transport. *)
$HistoryLength = 0;
work = Environment["HEP_GRID_WORK"];
reportPath = FileNameJoin[{work, "mathematical_report.json"}];
fail[msg_] := (Export[reportPath, <|"passed" -> False,
  "scope" -> "real-seeded bubble spine/ribs grid", "error" -> msg|>, "RawJSON"]; Exit[1]);
str[x_] := ToString[x, InputForm];
error[a_, b_] := Abs[a - b]/Max[1, Abs[b]];
manifest = Import[FileNameJoin[{work, "manifest.json"}], "RawJSON"];
{epslist, workingpre, xorder, exorder, leading} = Get[FileNameJoin[{work, "config.wl"}]];
parseSolution[path_] := Module[{value = Quiet[Check[Get[path], $Failed]]},
  If[!MatchQ[value, {_?NumberQ, _?NumberQ}] || !FreeQ[value, Indeterminate | _DirectedInfinity],
    fail["Invalid two-component numerical solution: " <> path]];
  value];
tad[e_, m_] := N[-Gamma[e - 1] m^(1 - e), 110];
bub[e_, ss_, m_] := N[Gamma[e], 110] NIntegrate[(m - ss z (1 - z))^(-e),
  {z, 0, 1}, WorkingPrecision -> 110, AccuracyGoal -> 85, PrecisionGoal -> 85];
scale = First[epslist];
vander = N[Table[(epslist[[i]]/scale)^n, {i, Length[epslist]},
  {n, 0, Length[epslist] - 1}], workingpre];
pointReports = Table[Module[{id, ss, m, samples, refs, rawErrors, fits, coeffs, moments,
  referenceT, referenceB, coefficientErrors, falsePoles, pointPassed},
  id = point["point_id"]; ss = ToExpression[point["s"]]; m = ToExpression[point["mu"]];
  samples = Transpose[parseSolution /@ point["solutions"]];
  If[Dimensions[samples] =!= {2, Length[epslist]}, fail["Incomplete point: " <> id]];
  refs = {tad[#, m] & /@ epslist, bub[#, ss, m] & /@ epslist};
  rawErrors = MapThread[error, {samples, refs}, 2];
  coeffs = Table[LinearSolve[vander, N[epslist^2 samples[[i]], workingpre]], {i, 2}];
  fits = Table[Sum[coeffs[[i, n + 1]]/scale^n eps^(n - 2),
    {n, 0, Length[epslist] - 1}], {i, 2}];
  moments = Table[If[n == 0, 1, NIntegrate[Log[m - ss z (1 - z)]^n, {z, 0, 1},
    WorkingPrecision -> 110, AccuracyGoal -> 85, PrecisionGoal -> 85]], {n, 0, 3}];
  referenceT = Normal[Series[-Gamma[eps - 1] m^(1 - eps), {eps, 0, 2}]];
  referenceB = Normal[Series[Normal[Series[Gamma[eps], {eps, 0, 2}]]
    Sum[(-eps)^n moments[[n + 1]]/n!, {n, 0, 3}], {eps, 0, 2}]];
  coefficientErrors = Table[error[Coefficient[fits[[i]], eps, k],
    N[Coefficient[{referenceT, referenceB}[[i]], eps, k], 100]], {i, 2}, {k, -1, 2}];
  falsePoles = Abs[Coefficient[#, eps, -2]] & /@ fits;
  pointPassed = TrueQ[Max[Flatten[rawErrors]] < 10^-40 &&
    Max[Flatten[coefficientErrors]] < 10^-20 && Max[falsePoles] < 10^-25];
  Put[<|"samples" -> samples, "unchopped_fits" -> fits|>, FileNameJoin[{work, "result_" <> id <> ".wl"}]];
  <|"point_id" -> id, "s" -> str[ss], "mu" -> str[m], "passed" -> pointPassed,
    "max_sample_normalized_error" -> str[N[Max[Flatten[rawErrors]], 12]],
    "coefficient_powers" -> {-1, 0, 1, 2},
    "coefficient_normalized_errors" -> Map[str[N[#, 12]] &, coefficientErrors, {2}],
    "max_coefficient_normalized_error" -> str[N[Max[Flatten[coefficientErrors]], 12]],
    "unchopped_epsilon_minus2" -> (str[N[#, 12]] & /@ falsePoles)|>
], {point, manifest["points"]}];

normalEnd = parseSolution /@ manifest["normal_endpoint_solutions"];
alternativeEnd = parseSolution /@ manifest["alternative_endpoint_solutions"];
pathErrors = MapThread[error, {normalEnd, alternativeEnd}, 2];
pathPassed = TrueQ[Max[Flatten[pathErrors]] < 10^-40];
gridPassed = And @@ Lookup[pointReports, "passed"];
Export[reportPath, <|"passed" -> TrueQ[gridPassed && pathPassed],
  "scope" -> "nine Euclidean bubble grid points with actual AMFlow seed, two-variable CPP transport and finite-epsilon Laurent reconstruction",
  "point_reports" -> pointReports, "point_count" -> Length[pointReports],
  "epsilon_sample_count" -> Length[epslist], "retained_powers" -> {-1, 0, 1, 2},
  "swapped_path_endpoint" -> <|"s" -> "-3", "mu" -> "7/5"|>,
  "swapped_path_max_normalized_error" -> str[N[Max[Flatten[pathErrors]], 12]],
  "checks" -> {<|"name" -> "independent_parameter_integrals_and_laurent_coefficients", "passed" -> gridPassed|>,
    <|"name" -> "swapped_spine_rib_path", "passed" -> pathPassed|>},
  "tolerances" -> <|"finite_epsilon_values" -> "1e-40", "Laurent_coefficients" -> "1e-20",
    "spurious_double_pole" -> "1e-25", "swapped_path" -> "1e-40"|>
|>, "RawJSON"];
Exit[If[TrueQ[gridPassed && pathPassed], 0, 1]];
