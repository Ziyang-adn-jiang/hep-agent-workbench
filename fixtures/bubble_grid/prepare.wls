(* Validate the physical two-variable DE and export only real AMFlow seed data. *)
$HistoryLength = 0;
work = Environment["HEP_GRID_WORK"];
fail[msg_] := (Export[FileNameJoin[{work, "prepare_report.json"}],
  <|"passed" -> False, "scope" -> "physical bubble DE and actual AMFlow seed", "error" -> msg|>, "RawJSON"]; Exit[1]);
str[x_] := ToString[x, InputForm];
If[ExpandFileName[$UserBaseDirectory] =!= ExpandFileName[Environment["WOLFRAM_USERBASE"]],
  fail["Wolfram did not adopt the job-local user base."]];
seedReport = Import[Environment["HEP_GRID_SEED_REPORT"], "RawJSON"];
If[!TrueQ[seedReport["passed"]] || seedReport["actual_backend"] =!= "CPP",
  fail["Seed report is not a passing real AMFlow CPP boundary calculation."]];
seedWork = FileNameJoin[{DirectoryName[Environment["HEP_GRID_SEED_REPORT"]], "work"}];
{targets, epslist, workingpre, xorder, exorder, leading} = Get[FileNameJoin[{seedWork, "numeric_config.wl"}]];
seedRules = Get[FileNameJoin[{seedWork, "absolute_samples.wl"}]];
seedValues = targets /. seedRules;
If[targets =!= {j[probeBubble, 1, 0], j[probeBubble, 1, 1]} ||
   Dimensions[seedValues] =!= {2, 12} || !(And @@ Flatten[Map[NumberQ, seedValues, {2}]]),
  fail["Unexpected master order or shape in the actual AMFlow seed."]];
If[Min[Precision /@ Flatten[seedValues]] < 100, fail["Seed precision is below 100 digits."]];
(* Optional trial budget; independent acceptance tolerances do not change. *)
setting[name_, fallback_] := With[{value = Environment[name]},
  If[StringQ[value], ToExpression[value], fallback]];
sampleCount = setting["HEP_GRID_SAMPLE_COUNT", Length[epslist]];
indices = Round[Subdivide[1, Length[epslist], sampleCount - 1]];
epslist = epslist[[indices]]; seedValues = seedValues[[All, indices]];
workingpre = setting["HEP_GRID_WORKING_PRECISION", workingpre];
xorder = setting["HEP_GRID_SERIES_ORDER", xorder];

as = {{0, 0}, {2 (1 - eps)/(s (4 mu - s)), (eps s - 2 mu)/(s (4 mu - s))}};
amu = {{(1 - eps)/mu, 0}, {-2 (1 - eps)/(mu (4 mu - s)), 2 (1 - 2 eps)/(4 mu - s)}};
curvature = Map[Together, D[as, mu] - D[amu, s] + as . amu - amu . as, {2}];
If[curvature =!= {{0, 0}, {0, 0}}, fail["DE fails exact compatibility."]];

(* Derivatives are differentiated under the Feynman-parameter integral. *)
tad[e_, m_] := N[-Gamma[e - 1] m^(1 - e), 110];
bub[e_, ss_, m_] := N[Gamma[e], 110] NIntegrate[(m - ss z (1 - z))^(-e),
  {z, 0, 1}, WorkingPrecision -> 110, AccuracyGoal -> 85, PrecisionGoal -> 85];
derivativeRows = Table[Module[{ss = -2, m = 6/5, f, ds, dm, predictedS, predictedM, errors},
  f = {tad[e, m], bub[e, ss, m]};
  ds = {0, N[e Gamma[e], 110] NIntegrate[z (1 - z) (m - ss z (1 - z))^(-e - 1),
    {z, 0, 1}, WorkingPrecision -> 110, AccuracyGoal -> 85, PrecisionGoal -> 85]};
  dm = {N[Gamma[e] m^(-e), 110], -N[e Gamma[e], 110] NIntegrate[(m - ss z (1 - z))^(-e - 1),
    {z, 0, 1}, WorkingPrecision -> 110, AccuracyGoal -> 85, PrecisionGoal -> 85]};
  predictedS = (as /. {s -> ss, mu -> m, eps -> e}) . f;
  predictedM = (amu /. {s -> ss, mu -> m, eps -> e}) . f;
  errors = MapThread[Abs[#1 - #2]/Max[1, Abs[#2]] &, {Join[predictedS, predictedM], Join[ds, dm]}];
  <|"epsilon" -> str[e], "s" -> str[ss], "mu" -> str[m],
    "normalized_errors" -> (str[N[#, 12]] & /@ errors), "passed" -> TrueQ[Max[errors] < 10^-70]|>
], {e, {1/100, 1/200}}];
If[!(And @@ Lookup[derivativeRows, "passed"]), fail["Independent parameter-integral derivative check failed."]];

Put[as, FileNameJoin[{work, "as.wl"}]];
Put[amu, FileNameJoin[{work, "amu.wl"}]];
Do[Put[seedValues[[All, i]], FileNameJoin[{work, "seed_" <> IntegerString[i, 10, 3] <> ".wl"}]],
  {i, Length[epslist]}];
Export[FileNameJoin[{work, "config.json"}], <|"epsilon_samples" -> (str /@ epslist),
  "working_precision" -> workingpre, "series_order" -> xorder,
  "extra_series_order" -> exorder, "leading_fit_power" -> leading|>, "RawJSON"];
Put[{epslist, workingpre, xorder, exorder, leading}, FileNameJoin[{work, "config.wl"}]];
Export[FileNameJoin[{work, "prepare_report.json"}], <|"passed" -> True,
  "scope" -> "exact two-variable bubble DE compatibility and independent integral derivatives",
  "curvature" -> str[curvature], "derivative_checks" -> derivativeRows,
  "as" -> str[as], "amu" -> str[amu],
  "master_order" -> (str /@ targets), "seed_report" -> Environment["HEP_GRID_SEED_REPORT"],
  "seed_input" -> FileNameJoin[{seedWork, "absolute_samples.wl"}],
  "seed_source" -> "actual AMFlow absolute finite-epsilon values; no analytic boundary substitution",
  "source_sample_indices" -> indices,
  "user_base_directory" -> $UserBaseDirectory|>, "RawJSON"];
Exit[0];
