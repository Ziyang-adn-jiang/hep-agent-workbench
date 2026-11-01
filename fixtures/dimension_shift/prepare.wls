(* Actual AMFlow absolute boundaries in D6 and D8, using its official epsilon shift. *)
$HistoryLength = 0;
work = Environment["HEP_DIMENSION_WORK"];
fail[msg_] := (Export[FileNameJoin[{work, "prepare_report.json"}], <|"passed" -> False,
  "scope" -> "nonzero D6/D8 actual absolute master boundaries", "error" -> msg|>, "RawJSON"]; Exit[1]);
str[x_] := ToString[x, InputForm];
If[ExpandFileName[$UserBaseDirectory] =!= ExpandFileName[Environment["WOLFRAM_USERBASE"]],
  fail["Wolfram did not adopt its job-local user base."]];

CheckAbort[
Get[Environment["HEP_AMFLOW_PACKAGE"]];
AMFlow`SetReductionOptions["IBPReducer" -> "Kira", "BlackBoxDot" -> 1];
AMFlow`SetReducerOptions["ReductionMode" -> "Kira"];
AMFlow`Private`$DESolverPath = FileNameJoin[{work, "strict_desolver.wl"}];
AMFlow`Private`$WolframPath = Environment["HEP_WOLFRAM_KERNEL"];
(* BlackBoxAMFlow receives epsilon_AM directly. Its D0 option does not shift it.
   The higher SolveIntegrals API applies exactly the shift reproduced below. *)
AMFlow`SetAMFOptions["D0" -> 4, "DESolver" -> "CPP", "UseCache" -> False,
  "SplitTarget" -> False, "RecursionMode" -> "AMF", "ChopPre" -> 70,
  "WorkingPre" -> 154, "XOrder" -> 308, "ExtraXOrder" -> 50];
AMFlow`AMFlowInfo["Family"] = probeDimBubble;
AMFlow`AMFlowInfo["Loop"] = {q};
AMFlow`AMFlowInfo["Leg"] = {p};
AMFlow`AMFlowInfo["Conservation"] = {};
AMFlow`AMFlowInfo["Replacement"] = {p^2 -> s};
AMFlow`AMFlowInfo["Propagator"] = {q^2 - mu, (q + p)^2 - mu};
AMFlow`AMFlowInfo["Numeric"] = {mu -> 1, s -> -1};
AMFlow`AMFlowInfo["Prescription"] = {1};
AMFlow`AMFlowInfo["NThread"] = 1;
targets = {j[probeDimBubble, 1, 0], j[probeDimBubble, 1, 1]};
dimensions = {6, 8};
deltaList = (100 + Range[12])/31622700;
amLists = Table[deltaList + (4 - d0)/2, {d0, dimensions}];
amNodes = Flatten[amLists];
absolute = AMFlow`BlackBoxAMFlow[targets, amNodes, FileNameJoin[{work, "cache"}]];
Put[absolute, FileNameJoin[{work, "absolute_samples.wl"}]];
values = targets /. absolute;
If[Dimensions[values] =!= {2, 24} || !(And @@ Flatten[Map[NumberQ, values, {2}]]) ||
   !FreeQ[values, Indeterminate | _DirectedInfinity], fail["Invalid 24-node absolute boundary output."]];

as = {{0, 0}, {2 (1 - eps)/(s (4 mu - s)), (eps s - 2 mu)/(s (4 mu - s))}};
Put[as, FileNameJoin[{work, "as.wl"}]];
Do[Put[values[[All, 12 (k - 1) + i]],
  FileNameJoin[{work, "seed_d" <> ToString[dimensions[[k]]] <> "_" <> IntegerString[i, 10, 3] <> ".wl"}]],
  {k, 2}, {i, 12}];
config = <|"dimensions" -> dimensions, "physical_delta_samples" -> (str /@ deltaList),
  "amflow_epsilon_samples_by_dimension" -> ((str /@ #) & /@ amLists),
  "working_precision" -> 154, "series_order" -> 308, "extra_series_order" -> 50,
  "leading_fit_power" -> -2, "master_order" -> (str /@ targets),
  "internal_dimension" -> "4-2 epsilon_AM", "target_dimension" -> "D0-2 delta",
  "shift" -> "epsilon_AM=delta+(4-D0)/2", "fit_origin" -> "delta=0"|>;
Export[FileNameJoin[{work, "config.json"}], config, "RawJSON"];
Put[{dimensions, deltaList, amLists, values, 154}, FileNameJoin[{work, "config.wl"}]];
Export[FileNameJoin[{work, "prepare_report.json"}], <|"passed" -> True,
  "scope" -> "twenty-four actual AMFlow nodes at epsilon_AM=delta-1 and delta-2",
  "sample_count" -> 24, "dimensions" -> dimensions,
  "actual_absolute_values_generated" -> True, "input_boundary_values_supplied" -> False,
  "checks" -> {<|"name" -> "twenty_four_finite_actual_absolute_samples", "passed" -> True|>}
|>, "RawJSON"];
Exit[0], fail["D6/D8 boundary generation aborted."]];
