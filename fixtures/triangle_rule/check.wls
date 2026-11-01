(* Independent parameter validation of H6's actual on-shell triangle IBP rule. *)
$HistoryLength = 0;
work = Environment["HEP_TRIANGLE_WORK"];
reportPath = FileNameJoin[{work, "mathematical_report.json"}];
fail[msg_] := (Export[reportPath, <|"passed" -> False,
  "scope" -> "actual H6 on-shell scalar triangle rule versus independent parameter integrals",
  "error" -> msg|>, "RawJSON"]; Exit[1]);
str[x_] := ToString[x, InputForm];
err[a_, b_] := Abs[a - b]/Max[1, Abs[b]];
If[ExpandFileName[$UserBaseDirectory] =!= ExpandFileName[Environment["WOLFRAM_USERBASE"]],
  fail["Wolfram did not adopt its job-local user base."]];

CheckAbort[
seedReport = Import[Environment["HEP_TRIANGLE_SEED_REPORT"], "RawJSON"];
reductionReport = Import[Environment["HEP_TRIANGLE_REDUCTION_REPORT"], "RawJSON"];
If[!TrueQ[seedReport["passed"]] || seedReport["actual_backend"] =!= "CPP" ||
   !TrueQ[reductionReport["passed"]], fail["Source AMFlow or Kira evidence did not pass."]];
ruleFiles = reductionReport["rule_files"];
If[Length[ruleFiles] =!= 1, fail["Expected one actual H6 Kira rule export."]];
rules = Get[First[ruleFiles]];
target = box$A1$6[0, 1, 1, 1];
actualNative = target /. rules;
If[actualNative === target, fail["The actual Kira export lacks the triangle target."]];
actual = actualNative /. {box$A1$6[0, 1, 0, 0] -> tt, box$A1$6[0, 1, 1, 0] -> bb};
If[!FreeQ[actual, _box$A1$6], fail["Triangle reduction did not close on the mapped tadpole and bubble."]];
derived = (2 (d - 3) bb - (d - 2) tt/mt^2)/((d - 4) (4 mt^2 - s));
ruleResidual = Together[actual - derived];
If[ruleResidual =!= 0, fail["Actual Kira rule disagrees with the independently derived parameter relation."]];

seedWork = FileNameJoin[{DirectoryName[Environment["HEP_TRIANGLE_SEED_REPORT"]], "work"}];
{targets, epslist, workingpre, xorder, exorder, leading} = Get[FileNameJoin[{seedWork, "numeric_config.wl"}]];
seedRules = Get[FileNameJoin[{seedWork, "absolute_samples.wl"}]];
seedValues = targets /. seedRules;
If[targets =!= {j[probeBubble, 1, 0], j[probeBubble, 1, 1]} ||
   Length[epslist] =!= 12 || Dimensions[seedValues] =!= {2, 12} ||
   !(And @@ Flatten[Map[NumberQ, seedValues, {2}]]), fail["Unexpected real boundary sample order or shape."]];
values = Table[N[actual /. {d -> 4 - 2 epslist[[i]], s -> -1, mt -> 1,
    tt -> seedValues[[1, i]], bb -> seedValues[[2, i]]}, 110], {i, 12}];
If[!(And @@ (NumberQ /@ values)) || !FreeQ[values, Indeterminate | _DirectedInfinity],
  fail["Nonfinite actual-rule triangle samples."]];

(* Only the radial Feynman-parameter integral is analytically continued.
   The remaining angular integral is smooth at s=-1, mu=1. No DE/IBP oracle. *)
oracle[e_] := N[Gamma[1 + e]/(2 e), 110] NIntegrate[
  (1 + z (1 - z))^(-1 - e), {z, 0, 1}, WorkingPrecision -> 110,
  AccuracyGoal -> 85, PrecisionGoal -> 85];
reference = oracle /@ epslist;
sampleErrors = MapThread[err, {values, reference}];
samplePassed = TrueQ[Max[sampleErrors] < 10^-40];

(* A realistic wrong dimension mapping uses 4+2epsilon on 4-2epsilon MIs. *)
wrongDimension = Table[N[actual /. {d -> 4 + 2 epslist[[i]], s -> -1, mt -> 1,
    tt -> seedValues[[1, i]], bb -> seedValues[[2, i]]}, 110], {i, 12}];
wrongErrors = MapThread[err, {wrongDimension, reference}];
negativePassed = TrueQ[Min[wrongErrors] > 10^-3];

(* Direct angular log moments give the simple-pole and finite coefficients. *)
moments = Table[NIntegrate[Log[1 + z (1 - z)]^n/(1 + z (1 - z)),
  {z, 0, 1}, WorkingPrecision -> 110, AccuracyGoal -> 85, PrecisionGoal -> 85], {n, 0, 1}];
coefficientReference = {moments[[1]]/2, -(EulerGamma moments[[1]] + moments[[2]])/2};
scale = First[epslist];
vander = N[Table[(epslist[[i]]/scale)^n, {i, 12}, {n, 0, 11}], workingpre];
fitCoefficients = LinearSolve[vander, epslist^2 values];
fit = Sum[fitCoefficients[[n + 1]]/scale^n eps^(n - 2), {n, 0, 11}];
coefficientRows = Table[With[{got = Coefficient[fit, eps, power], ref = coefficientReference[[power + 2]]},
  <|"epsilon_power" -> power, "value" -> str[got], "reference" -> str[N[ref, 100]],
    "normalized_error" -> str[N[err[got, ref], 12]], "passed" -> TrueQ[err[got, ref] < 10^-20]|>],
  {power, -1, 0}];
coefficientPassed = And @@ Lookup[coefficientRows, "passed"];
falseDoublePole = Abs[Coefficient[fit, eps, -2]];
falsePolePassed = TrueQ[falseDoublePole < 10^-25];

(* This consumer's finite term explicitly depends on the positive MI order. *)
formalFinite = Coefficient[Normal[Series[actual /. {d -> 4 - 2 eps, s -> -1, mt -> 1,
    tt -> tm1/eps + t0 + t1 eps, bb -> bm1/eps + b0 + b1 eps}, {eps, 0, 0}]], eps, 0];
depthSensitivity = {D[formalFinite, t1], D[formalFinite, b1]};
depthPassed = depthSensitivity === {1/5, -1/5};
checks = {
  <|"name" -> "actual_kira_rule_matches_parameter_identity", "passed" -> TrueQ[ruleResidual === 0]|>,
  <|"name" -> "twelve_actual_rule_samples_match_direct_triangle_integral", "passed" -> samplePassed|>,
  <|"name" -> "triangle_pole_and_finite_match_direct_parameter_moments", "passed" -> coefficientPassed|>,
  <|"name" -> "unchopped_false_double_pole_absent", "passed" -> falsePolePassed|>,
  <|"name" -> "wrong_dimension_sign_negative_control_detected", "passed" -> negativePassed|>,
  <|"name" -> "finite_triangle_needs_master_epsilon1", "passed" -> depthPassed|>
};
passed = And @@ Lookup[checks, "passed"];
Put[<|"actual_kira_rule" -> actualNative, "actual_triangle_samples" -> values,
    "direct_parameter_samples" -> reference, "unchopped_triangle_fit" -> fit,
    "parameter_moments" -> moments|>, FileNameJoin[{work, "triangle_evidence.wl"}]];
Export[reportPath, <|"passed" -> passed,
  "scope" -> "one actual H6 on-shell scalar triangle IBP relation, checked at a Euclidean point against direct Feynman-parameter integrals",
  "checks" -> checks, "target" -> str[target], "actual_rule_file" -> First[ruleFiles],
  "actual_rule" -> str[actualNative], "exact_rule_residual" -> str[ruleResidual],
  "conventions" -> <|"dimension" -> "D=4-2 epsilon", "measure_per_loop" -> "d^Dk/(i pi^(D/2))",
    "propagators" -> {"k^2+i0", "(k+p3)^2-m^2+i0", "(k-p4)^2-m^2+i0"},
    "external_onshell" -> "p3^2=p4^2=m^2", "s" -> "-1", "m_squared" -> "1",
    "extra_euler_gamma_factor" -> False|>,
  "radial_continuation" -> "Integral over r of r^(-1-2 epsilon) is initially defined for Re(epsilon)<0 and analytically continued to -1/(2 epsilon); the original radial integral is not convergent at the positive sample epsilons.",
  "epsilon_samples" -> (str /@ epslist),
  "max_sample_normalized_error" -> str[N[Max[sampleErrors], 12]],
  "coefficient_rows" -> coefficientRows, "false_double_pole" -> str[N[falseDoublePole, 12]],
  "wrong_dimension_control" -> <|"mapping" -> "Kira d=4+2 epsilon while the actual masters remain D=4-2 epsilon",
    "minimum_normalized_error" -> str[N[Min[wrongErrors], 12]],
    "maximum_normalized_error" -> str[N[Max[wrongErrors], 12]], "detected" -> negativePassed|>,
  "finite_term_sensitivity_to_master_epsilon1" -> (str /@ depthSensitivity),
  "tolerances" -> <|"finite_epsilon_values" -> "1e-40", "pole_and_finite_coefficients" -> "1e-20",
    "false_double_pole" -> "1e-25"|>,
  "limitations" -> {"One scalar IBP rule only, not an independent validation of the whole graph numerator or all 15 H6 targets.",
    "Euclidean s=-1 only; the physical threshold sheet and Coulomb region are not tested here.",
    "No new Kira or AMFlow job is launched; actual existing source data are read without modification."}
|>, "RawJSON"];
Exit[If[passed, 0, 1]], fail["Triangle check aborted."]];
