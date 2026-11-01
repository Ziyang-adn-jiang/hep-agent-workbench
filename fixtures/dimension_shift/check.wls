(* Independent Gamma/Feynman-parameter checks at the physical delta origin. *)
$HistoryLength = 0;
work = Environment["HEP_DIMENSION_WORK"];
reportPath = FileNameJoin[{work, "mathematical_report.json"}];
fail[msg_] := (Export[reportPath, <|"passed" -> False,
  "scope" -> "nonzero D6/D8 absolute and short-transport master values", "error" -> msg|>, "RawJSON"]; Exit[1]);
str[x_] := ToString[x, InputForm];
err[a_, b_] := Abs[a - b]/Max[1, Abs[b]];
{dimensions, deltaList, amLists, seedValues, workingpre} = Get[FileNameJoin[{work, "config.wl"}]];
manifest = Import[FileNameJoin[{work, "manifest.json"}], "RawJSON"];
scale = First[deltaList];
vander = N[Table[(deltaList[[i]]/scale)^n, {i, 12}, {n, 0, 11}], workingpre];
rows = {};

Do[Module[{h = (d0 - 4)/2, k, values, references, sampleErrors, moments, refT, refB,
    coefficients, coefficientRows, falsePoles, poleExpected, poleErrors, pointPassed, paths},
  k = First@First@Position[dimensions, d0];
  values = If[ss == -1, seedValues[[All, 12 (k - 1) + Range[12]]],
    paths = Lookup[Select[manifest["segments"], #["dimension"] == d0 &], "solution"];
    If[Length[paths] =!= 12, fail["Missing higher-dimensional short-segment outputs."]];
    Transpose[Get /@ paths]];
  If[Dimensions[values] =!= {2, 12} || !(And @@ Flatten[Map[NumberQ, values, {2}]]),
    fail["Unexpected transported master vector shape."]];
  references = {
    N[-Gamma[# - h - 1], 110] & /@ deltaList,
    (N[Gamma[# - h], 110] NIntegrate[(1 - ss z (1 - z))^(h - #),
      {z, 0, 1}, WorkingPrecision -> 110, AccuracyGoal -> 85, PrecisionGoal -> 85]) & /@ deltaList
  };
  sampleErrors = Flatten[MapThread[err, {values, references}, 2]];
  (* Delta=0 Laurent references from independent parameter log moments. *)
  moments = Table[NIntegrate[(1 - ss z (1 - z))^h Log[1 - ss z (1 - z)]^n,
    {z, 0, 1}, WorkingPrecision -> 110, AccuracyGoal -> 85, PrecisionGoal -> 85], {n, 0, 3}];
  refT = Normal[Series[-Gamma[delta - h - 1], {delta, 0, 2}]];
  refB = Normal[Series[Normal[Series[Gamma[delta - h], {delta, 0, 2}]]
    Sum[(-delta)^n moments[[n + 1]]/n!, {n, 0, 3}], {delta, 0, 2}]];
  coefficients = Table[With[{c = LinearSolve[vander, deltaList^2 values[[mi]]]},
    Sum[c[[n + 1]]/scale^n delta^(n - 2), {n, 0, 11}]], {mi, 2}];
  coefficientRows = Flatten[Table[With[{got = Coefficient[coefficients[[mi]], delta, power],
      ref = N[Coefficient[{refT, refB}[[mi]], delta, power], 100]},
    <|"master" -> {"T", "B"}[[mi]], "epsilon_power" -> power, "value" -> str[got],
      "reference" -> str[ref], "normalized_error" -> str[N[err[got, ref], 12]],
      "passed" -> TrueQ[err[got, ref] < 10^-20]|>], {mi, 2}, {power, -1, 2}], 1];
  falsePoles = Abs[Coefficient[#, delta, -2]] & /@ coefficients;
  poleExpected = If[d0 == 6, {-1/2, -(1 - ss/6)},
    {1/6, (1 - ss/3 + ss^2/30)/2}];
  poleErrors = MapThread[err, {Coefficient[#, delta, -1] & /@ coefficients, poleExpected}];
  pointPassed = TrueQ[Max[sampleErrors] < 10^-40 && And @@ Lookup[coefficientRows, "passed"] &&
    Max[falsePoles] < 10^-25 && Max[poleErrors] < 10^-20 && Times @@ poleExpected != 0];
  AppendTo[rows, <|"dimension_base" -> d0, "s" -> ss, "mu" -> 1, "passed" -> pointPassed,
    "max_sample_normalized_error" -> str[N[Max[sampleErrors], 12]],
    "coefficient_rows" -> coefficientRows, "false_double_poles" -> (str[N[#, 12]] & /@ falsePoles),
    "nonzero_expected_simple_poles" -> (str /@ poleExpected),
    "simple_pole_errors" -> (str[N[#, 12]] & /@ poleErrors)|>]
], {d0, dimensions}, {ss, {-1, -2}}];

passed = And @@ Lookup[rows, "passed"];
Export[reportPath, <|"passed" -> passed,
  "scope" -> "nonzero D6/D8 normalized tadpole and bubble, actual absolute boundaries and one Euclidean transport segment per sample, Laurent delta^-1 through delta^2",
  "checks" -> Table[<|"name" -> "D" <> ToString[row["dimension_base"]] <> "_s" <> ToString[row["s"]] <>
    "_independent_samples_and_laurent", "passed" -> row["passed"]|>, {row, rows}],
  "point_reports" -> rows, "physical_delta_samples" -> (str /@ deltaList),
  "amflow_epsilon_samples_by_dimension" -> ((str /@ #) & /@ amLists),
  "dimension_map" -> "4-2 epsilon_AM = D0-2 delta; epsilon_AM=delta+(4-D0)/2",
  "fit_origin" -> "delta=0, not epsilon_AM=0",
  "normalization" -> "d^Dk/(i pi^(D/2)) for each target dimension; no Euler-gamma factor",
  "abiss_raw_conversion_if_consumed" -> "I_ABISS_raw=i*pi^(D0/2-delta)*I_AMFlow for one loop; not the D4-only factor",
  "tolerances" -> <|"finite_epsilon_values" -> "1e-40", "coefficients_delta_minus1_through2" -> "1e-20",
    "false_double_poles" -> "1e-25"|>,
  "limitations" -> {"Nonzero higher-dimensional master-integral numerical interfaces only; no nonzero ABISS D6/D8 graph coefficients or Ward channel are tested.",
    "One-loop T/B family at mu=1, s=-1 and -2; no physical threshold or general two-loop higher-dimensional family.",
    "The D4 boundary samples are not relabeled or reused as higher-dimensional values; shifted nodes were newly computed."}
|>, "RawJSON"];
Exit[If[passed, 0, 1]];
