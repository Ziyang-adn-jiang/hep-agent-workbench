(* Export the actual H4 boundary and the physical bubble s-equation. *)
$HistoryLength = 0;
work = Environment["HEP_WEB_WORK"];
fail[msg_] := (Export[FileNameJoin[{work, "prepare_report.json"}],
  <|"passed" -> False, "scope" -> "real bubble threshold seed", "error" -> msg|>, "RawJSON"]; Exit[1]);
str[x_] := ToString[x, InputForm];
If[ExpandFileName[$UserBaseDirectory] =!= ExpandFileName[Environment["WOLFRAM_USERBASE"]],
  fail["Wolfram did not adopt the job-local user base."]];
seedReport = Import[Environment["HEP_WEB_SEED_REPORT"], "RawJSON"];
If[!TrueQ[seedReport["passed"]] || seedReport["actual_backend"] =!= "CPP",
  fail["Seed report is not a passing actual AMFlow boundary calculation."]];
seedWork = FileNameJoin[{DirectoryName[Environment["HEP_WEB_SEED_REPORT"]], "work"}];
{targets, epslist, workingpre, xorder, exorder, leading} = Get[FileNameJoin[{seedWork, "numeric_config.wl"}]];
values = targets /. Get[FileNameJoin[{seedWork, "absolute_samples.wl"}]];
If[targets =!= {j[probeBubble, 1, 0], j[probeBubble, 1, 1]} ||
   Dimensions[values] =!= {2, 12} || !(And @@ Flatten[Map[NumberQ, values, {2}]]),
  fail["Unexpected master order or seed dimensions."]];
If[Min[Precision /@ Flatten[values]] < 100, fail["Seed precision below 100 digits."]];
as = {{0, 0}, {2 (1 - eps)/(s (4 mu - s)), (eps s - 2 mu)/(s (4 mu - s))}};
Put[as, FileNameJoin[{work, "as.wl"}]];
Do[Put[values[[All, i]], FileNameJoin[{work, "seed_" <> IntegerString[i, 10, 3] <> ".wl"}]],
  {i, Length[epslist]}];
Put[{epslist, workingpre, xorder, exorder, leading}, FileNameJoin[{work, "config.wl"}]];
Export[FileNameJoin[{work, "config.json"}], <|"epsilon_samples" -> (str /@ epslist),
  "working_precision" -> workingpre, "series_order" -> xorder,
  "extra_series_order" -> exorder, "leading_fit_power" -> leading|>, "RawJSON"];
Export[FileNameJoin[{work, "prepare_report.json"}], <|"passed" -> True,
  "scope" -> "actual AMFlow Euclidean boundary and physical bubble s-DE",
  "seed_report" -> Environment["HEP_WEB_SEED_REPORT"],
  "seed_input" -> FileNameJoin[{seedWork, "absolute_samples.wl"}],
  "seed_source" -> "actual AMFlow values; analytic expressions are reserved for validation",
  "master_order" -> (str /@ targets), "matrix" -> str[as],
  "fixed_mu" -> "1", "euclidean_start" -> "-1", "physical_endpoint" -> Import[FileNameJoin[{work,"point.json"}],"RawJSON"]["exact"]["normalized_s"],
  "real_poles_of_de" -> {"0 (apparent)", "4 (physical threshold)"}|>, "RawJSON"];
Exit[0];
