(* Official persistent C++ WSTP cache, repeated identical H8 short segment. *)
$HistoryLength = 0;
work = Environment["HEP_CACHE_WORK"];
sourceWork = Environment["HEP_CACHE_SOURCE_WORK"];
reportPath = FileNameJoin[{work, "mathematical_report.json"}];
fail[msg_] := (Export[reportPath, <|"passed" -> False,
  "scope" -> "eight identical official cached-WSTP short transports", "error" -> msg|>, "RawJSON"]; Exit[1]);
str[x_] := ToString[x, InputForm];
err[a_, b_] := Abs[a - b]/Max[1, Abs[b]];
If[ExpandFileName[$UserBaseDirectory] =!= ExpandFileName[Environment["WOLFRAM_USERBASE"]],
  fail["Wolfram did not adopt its job-local user base."]];

CheckAbort[
config = Import[FileNameJoin[{sourceWork, "config.json"}], "RawJSON"];
If[{config["working_precision"], config["series_order"], config["extra_series_order"]} =!= {154, 308, 50},
  fail["Benchmark requires the original H8 numerical settings."]];
epsilon = ToExpression[First[config["epsilon_samples"]]];
sourceJob = FileNameJoin[{sourceWork, "eps_001", "m1_s1"}];
boundary = Get[FileNameJoin[{sourceJob, "boundary"}]];
standalone = Get[FileNameJoin[{sourceJob, "solution"}]];
rawMatrix = Get[FileNameJoin[{sourceWork, "amu.wl"}]];
importSeconds = First@AbsoluteTiming[Get[FileNameJoin[{work, "strict_desolver.wl"}]]];
linkSeconds = First@AbsoluteTiming[DESolver`SetDefaultOptions[]];
DESolver`SetGlobalOptions["WorkingPre" -> 154, "ChopPre" -> 70,
  "RationalizePre" -> 100, "Solver" -> "CPP", "SilentMode" -> False];
DESolver`SetExpansionOptions["XOrder" -> 308, "ExtraXOrder" -> 50];
If[DESolver`Private`Solver =!= "CPP" || Head[DESolver`Private`DESolverLink[$KernelID]] =!= LinkObject,
  fail["The official CPP link is not active."]];
matrix = rawMatrix /. {mu -> DESolver`eta, s -> -1, eps -> epsilon};
id = 9001;
setupSeconds = First@AbsoluteTiming[DESolver`LoadSystem[id, matrix, boundary, 1]];
rows = {};
results = {};
Do[
  (* Reset only the documented public boundary state; keep the same DE cache. *)
  DESolver`BC[id] = boundary;
  DESolver`P[id] = 1;
  elapsed = First@AbsoluteTiming[DESolver`RegularRun[id, {1, 6/5}]];
  value = DESolver`BC[id];
  If[Length[value] =!= 2 || !(And @@ (NumberQ /@ value)), fail["Non-numerical cached C++ result."]];
  Put[value, FileNameJoin[{work, "solution_" <> IntegerString[i, 10, 2] <> ".wl"}]];
  AppendTo[results, value];
  AppendTo[rows, <|"iteration" -> i, "regular_run_wall_seconds" -> N[elapsed, MachinePrecision],
    "start" -> "1", "end" -> "6/5", "boundary_reset_to_original" -> True|>],
  {i, 8}];

(* Independent parameter oracle is outside the timed transport section. *)
reference = Block[{$MinPrecision = 0, $MaxPrecision = Infinity, $MaxExtraPrecision = 50},
  Module[{angular},
    (* DESolver sets global $MaxExtraPrecision=Infinity. NIntegrate's singularity
       handler requires a finite value; isolate only the independent oracle. *)
    angular = NIntegrate[(6/5 + z (1 - z))^-epsilon,
      {z, 0, 1}, WorkingPrecision -> 110, AccuracyGoal -> 85, PrecisionGoal -> 85];
    If[!NumberQ[angular], fail["Independent angular integral did not evaluate numerically."]];
    {N[-Gamma[epsilon - 1] (6/5)^(1 - epsilon), 110], N[Gamma[epsilon], 110] angular}
  ]];
If[!(And @@ (NumberQ /@ reference)), fail["Independent reference vector is not numerical."]];
comparisonRows = Table[With[{
    sameErrors = MapThread[err, {results[[i]], standalone}],
    oracleErrors = MapThread[err, {results[[i]], reference}]},
  <|"iteration" -> i, "max_standalone_normalized_error" -> str[N[Max[sameErrors], 12]],
    "max_independent_oracle_normalized_error" -> str[N[Max[oracleErrors], 12]],
    "passed" -> TrueQ[Max[sameErrors] < 10^-40 && Max[oracleErrors] < 10^-40]|>], {i, 8}];
passed = And @@ Lookup[comparisonRows, "passed"];
Export[reportPath, <|"passed" -> passed,
  "scope" -> "one H8 epsilon and Euclidean mu segment repeated eight times using one official C++ WSTP matrix cache",
  "checks" -> {<|"name" -> "eight_cached_results_match_standalone_and_parameter_oracle", "passed" -> passed|>,
    <|"name" -> "actual_cpp_link_remains_active", "passed" -> TrueQ[DESolver`Private`Solver === "CPP" &&
      Head[DESolver`Private`DESolverLink[$KernelID]] === LinkObject]|>},
  "source_job" -> sourceJob, "epsilon" -> str[epsilon], "fixed_s" -> "-1", "variable" -> "mu",
  "working_precision" -> 154, "series_order" -> 308, "extra_series_order" -> 50,
  "interface" -> "DESolver LoadSystem once; RegularRun[id,{1,6/5}] eight times; public BC/P restored each time",
  "cache_load_count" -> 1, "regular_run_count" -> 8,
  "timing" -> <|"package_import_seconds" -> N[importSeconds, MachinePrecision],
    "strict_link_and_default_options_seconds" -> N[linkSeconds, MachinePrecision],
    "load_system_seconds" -> N[setupSeconds, MachinePrecision],
    "iterations" -> rows,
    "warm_last_seven_median_seconds" -> N[Median[Rest[Lookup[rows, "regular_run_wall_seconds"]]], MachinePrecision],
    "sum_eight_regular_run_seconds" -> N[Total[Lookup[rows, "regular_run_wall_seconds"]], MachinePrecision]|>,
  "comparison_rows" -> comparisonRows,
  "tolerance" -> "1e-40 normalized error for both the old standalone result and the independent parameter value",
  "wstp_runlength_note" -> "The unmodified official WSTPOptions passes RunLength=0; explicit point-list RegularRun does not call run_segment. The standalone YAML uses RunLength=1000 to construct its segment list. This safe short interval has the same two endpoints.",
  "limitations" -> {"Eight repetitions of one fixed system/sample/segment only, not a whole-grid persistent-worker speedup.",
    "WSTP timings include encoding, parsing and regular_run; separate cold link/system setup must be included when estimating end-to-end cost.",
    "No installed source, existing grid default or precision criterion is changed."}
|>, "RawJSON"];
DESolver`ClearSystem[id];
Exit[If[passed, 0, 1]], fail["Persistent WSTP benchmark aborted."]];
