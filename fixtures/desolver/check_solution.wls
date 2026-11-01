(* Analytic comparison of a real C++ RegularRun result, no numeric Chop. *)
$HistoryLength = 0;
root = Environment["HEP_PROBE_WORK"];
reportPath = FileNameJoin[{root, "desolver_check.json"}];
fail[msg_] := (Export[reportPath, <|"passed" -> False,
  "scope" -> "finite-epsilon tadpole mass transport", "error" -> msg|>, "RawJSON"]; Exit[1]);
epsilon = ToExpression[Environment["HEP_PROBE_EPSILON"]];
If[!MemberQ[{1/100, 1/200}, epsilon], fail["Unrecognized probe epsilon."]];
solutionPath = FileNameJoin[{root, "solution"}];
If[!FileExistsQ[solutionPath], fail["Missing desolver output."]];
values = Check[ToExpression[Import[solutionPath, "Text"]], fail["Could not parse desolver output."]];
If[!MatchQ[values, {_?NumberQ}] || !FreeQ[values, Indeterminate | _DirectedInfinity],
  fail["Expected a finite one-component solution vector."]];
value = First[values];
reference = N[2^(1 - epsilon), 110];
relativeError = Abs[(value - reference)/reference];
tolerance = 10^-40;
passed = TrueQ[relativeError < tolerance];
Export[reportPath, <|"passed" -> passed,
  "scope" -> "finite-epsilon tadpole mass transport, x=1 to x=2",
  "epsilon" -> ToString[epsilon, InputForm],
  "value" -> ToString[value, InputForm],
  "analytic_value" -> ToString[reference, InputForm],
  "relative_error" -> ToString[N[relativeError, 12], InputForm],
  "tolerance" -> "1e-40",
  "formula" -> "F(2)=2^(1-epsilon)",
  "solver_job" -> "RegularRun",
  "working_precision" -> 100, "series_order" -> 120
|>, "RawJSON"];
Exit[If[passed, 0, 1]];
