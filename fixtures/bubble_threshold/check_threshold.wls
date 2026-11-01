(* Independent physical-sheet oracles, unchopped reconstruction and path controls. *)
$HistoryLength = 0;
work = Environment["HEP_THRESHOLD_WORK"];
reportPath = FileNameJoin[{work, "mathematical_report.json"}];
fail[msg_] := (Export[reportPath, <|"passed" -> False,
  "scope" -> "bubble physical threshold continuation", "error" -> msg|>, "RawJSON"]; Exit[1]);
str[x_] := ToString[x, InputForm];
error[a_, b_] := Abs[a - b]/Max[1, Abs[b]];
parse[path_] := Module[{value = Quiet[Check[Get[path], $Failed]]},
  If[!MatchQ[value, {_?NumberQ, _?NumberQ}] || !FreeQ[value, Indeterminate | _DirectedInfinity],
    fail["Invalid numerical two-master solution: " <> path]]; value];
manifest = Import[FileNameJoin[{work, "manifest.json"}], "RawJSON"];
{epslist, workingpre, xorder, exorder, leading} = Get[FileNameJoin[{work, "config.wl"}]];
upper = Transpose[parse /@ manifest["upper_solutions"]];
lower = Transpose[parse /@ manifest["lower_solutions"]];
returned = Transpose[parse /@ manifest["returned_solutions"]];
seeds = Transpose[parse /@ manifest["seed_solutions"]];
If[!(And @@ (Dimensions[#] === {2, 12} & /@ {upper, lower, returned, seeds})),
  fail["Incomplete threshold result arrays."]];

ss = 5; beta = Sqrt[1 - 4/ss]; zminus = (1 - beta)/2; rho = (1 - beta)/(1 + beta);
(* On the negative-denominator interval z=zminus+beta*u,
   |D|=(s-4)u(1-u), dz=beta du. *)
positiveRegion[e_] := 2 zminus/(1 - e) Hypergeometric2F1[e, 1, 2 - e, rho];
negativeRegion[e_] := beta (ss - 4)^(-e) Beta[1 - e, 1 - e];
oracle[e_, sign_] := N[Gamma[e] (positiveRegion[e] + Exp[sign I Pi e] negativeRegion[e]), 110];
referenceUpper = {-N[Gamma[# - 1], 110] & /@ epslist, oracle[#, 1] & /@ epslist};
referenceLower = {-N[Gamma[# - 1], 110] & /@ epslist, oracle[#, -1] & /@ epslist};
upperErrors = MapThread[error, {upper, referenceUpper}, 2];
lowerErrors = MapThread[error, {lower, referenceLower}, 2];
reverseErrors = MapThread[error, {returned, seeds}, 2];
conjugateErrors = MapThread[error, {lower, Conjugate[upper]}, 2];
upperPassed = TrueQ[Max[Flatten[upperErrors]] < 10^-40];
lowerPassed = TrueQ[Max[Flatten[lowerErrors]] < 10^-40];
reversePassed = TrueQ[Max[Flatten[reverseErrors]] < 10^-40];
conjugatePassed = TrueQ[Max[Flatten[conjugateErrors]] < 10^-40];
wrongSheetErrors = Abs[Im[lower[[2]]] - Im[referenceUpper[[2]]]];
wrongSheetRejected = TrueQ[Min[wrongSheetErrors] > 1 && Min[Im[upper[[2]]]] > 0 && Max[Im[lower[[2]]]] < 0];

scale = First[epslist];
vander = N[Table[(epslist[[i]]/scale)^n, {i, Length[epslist]},
  {n, 0, Length[epslist] - 1}], workingpre];
fitVectors[vals_] := Table[With[{a = LinearSolve[vander, N[epslist^2 vals[[i]], workingpre]]},
  Sum[a[[n + 1]]/scale^n eps^(n - 2), {n, 0, Length[epslist] - 1}]], {i, 2}];
fitUpper = fitVectors[upper]; fitLower = fitVectors[lower];
finiteT = 1 - EulerGamma;
finiteB = 2 - EulerGamma - beta Log[(1 + beta)/(1 - beta)] + I Pi beta;
coefficientRows = Flatten[Table[With[{fit = If[side == 1, fitUpper, fitLower],
    refs = {finiteT, If[side == 1, finiteB, Conjugate[finiteB]]}},
  Table[With[{ref = N[If[k == -1, 1, refs[[i]]], 100], got = Coefficient[fit[[i]], eps, k]},
    <|"sheet" -> If[side == 1, "upper +i0", "lower -i0"], "master" -> i,
      "epsilon_power" -> k, "value" -> str[got], "reference" -> str[ref],
      "normalized_error" -> str[N[error[got, ref], 12]],
      "passed" -> TrueQ[error[got, ref] < 10^-20]|>], {i, 2}, {k, -1, 0}]], {side, 2}], 2];
falsePoles = Abs[Coefficient[#, eps, -2]] & /@ Join[fitUpper, fitLower];
coefficientPassed = TrueQ[(And @@ Lookup[coefficientRows, "passed"]) && Max[falsePoles] < 10^-25];
finiteImag = Im[Coefficient[fitUpper[[2]], eps, 0]];
imagPassed = TrueQ[Abs[finiteImag - N[Pi/Sqrt[5], 100]] < 10^-20 && finiteImag > 0];
Put[<|"upper" -> fitUpper, "lower" -> fitLower|>, FileNameJoin[{work, "laurent_fits.wl"}]];
passed = TrueQ[upperPassed && lowerPassed && reversePassed && conjugatePassed && wrongSheetRejected && coefficientPassed && imagPassed];
Export[reportPath, <|"passed" -> passed,
  "scope" -> "bubble continuation across s=4 to s=5 at mu=1 with physical +i0, opposite-sheet and reversed-path controls",
  "epsilon_sample_count" -> Length[epslist],
  "upper_max_error" -> str[N[Max[Flatten[upperErrors]], 12]],
  "lower_max_error" -> str[N[Max[Flatten[lowerErrors]], 12]],
  "reverse_max_error" -> str[N[Max[Flatten[reverseErrors]], 12]],
  "conjugate_max_error" -> str[N[Max[Flatten[conjugateErrors]], 12]],
  "minimum_wrong_sheet_imaginary_error" -> str[N[Min[wrongSheetErrors], 12]],
  "finite_bubble_imaginary_part" -> str[finiteImag],
  "finite_bubble_imaginary_reference" -> str[N[Pi/Sqrt[5], 100]],
  "coefficient_rows" -> coefficientRows, "unchopped_epsilon_minus2" -> (str[N[#, 12]] & /@ falsePoles),
  "checks" -> {
    <|"name" -> "physical_upper_sheet_finite_epsilon_values", "passed" -> upperPassed|>,
    <|"name" -> "opposite_sheet_finite_epsilon_values", "passed" -> lowerPassed|>,
    <|"name" -> "reverse_path_returns_actual_seed", "passed" -> reversePassed|>,
    <|"name" -> "conjugate_paths", "passed" -> conjugatePassed|>,
    <|"name" -> "wrong_sheet_is_rejected_by_physical_plus_i0_oracle", "passed" -> wrongSheetRejected|>,
    <|"name" -> "unchopped_pole_and_finite_coefficients", "passed" -> coefficientPassed|>,
    <|"name" -> "positive_finite_imaginary_part_pi_over_sqrt5", "passed" -> imagPassed|>},
  "tolerances" -> <|"sample_values_and_path_closure" -> "1e-40", "pole_and_finite_coefficients" -> "1e-20",
    "spurious_double_pole" -> "1e-25"|>,
  "oracle" -> "Gamma(eps)*(P+exp(+/-i*pi*eps)*N), with real hypergeometric P and beta-function N; independent of transported DE"
|>, "RawJSON"];
Exit[If[passed, 0, 1]];
