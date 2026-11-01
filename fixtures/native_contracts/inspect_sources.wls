Get[FileNameJoin[{DirectoryName[$InputFileName], "contract_helpers.wl"}]];
cfg = Import[Environment["HEP_HANDOFF_CONFIG"], "RawJSON"];
out = Environment["HEP_HANDOFF_REPORT"];
ruleStrings[rules_] := Association[(NativeInputString[First[#]] -> NativeInputString[Last[#]]) & /@ rules];
readTable[spec_] := Module[{rules, cards, entries = {}, card, masses, expected,
    selected, low, high, vals, coeffs, ident, bc, point, bcpoints, numeric, laurent},
  rules = Get[spec["table"]];
  cards = spec["cards"];
  Do[
    card = Get[cardfile];
    masses = DeleteDuplicates[DeleteCases[card["Masses"], 0]];
    If[masses === {}, masses = {0}];
    expected = (userIntegral @@ Join[{card["TopoName"], masses}, List @@ #]) & /@ card["Masters"];
    selected = Select[rules, MemberQ[expected, First[#]] &];
    low = -2 Length[card["LoopMomenta"]]; high = card["EpsilonOrder"];
    bc = Get[card["PathBoundaryConditions"]];
    point = ruleStrings[card["PointBC"]];
    bcpoints = DeleteDuplicates[NativeInputString /@ (List @@@ (First /@ bc))];
    ident = <|"family" -> NativeInputString[card["TopoName"]],
      "point" -> point, "D0" -> spec["D0"],
      "mass_order" -> (NativeInputString /@ card["Masses"]),
      "propagators" -> (NativeInputString /@ card["Propagators"]),
      "mass_values" -> ruleStrings[card["MassValues"]],
      "normalization" -> <|"prefactor_per_loop" -> NativeInputString[card["PrefactorPerLoop"]],
        "loops" -> Length[card["LoopMomenta"]], "convention" -> "native-integrals-divided-by-prefactor-and-scaling"|>,
      "scaling" -> AssociationThread[NativeInputString /@ expected, NativeInputString /@ card["Scaling"]],
      "epsilon_range" -> {low, high},
      "branch" -> <|"variables" -> (NativeInputString /@ card["Variables"]),
        "kinematics" -> (NativeInputString /@ card["Kinematics"]),
        "momentum_conservation" -> (NativeInputString /@ card["MomentumConservation"]),
        "legs" -> (NativeInputString /@ card["Leg"])|>|>;
    Do[
      vals = Table[Coefficient[Normal[Last[rule]], \[Epsilon], power], {power, low, high}];
      numeric = And @@ (NumberQ[N[#]] & /@ vals);
      (* Structural Laurent coverage; approximate arithmetic zero is not SameQ[0]. *)
      laurent = PolynomialQ[Expand[Normal[Last[rule]] \[Epsilon]^(-low)], \[Epsilon]] &&
        TrueQ[Exponent[Expand[Normal[Last[rule]] \[Epsilon]^(-low)], \[Epsilon]] <= high-low];
      coeffs = AssociationThread[ToString /@ Range[low,high], NativeInputString /@ vals];
      AppendTo[entries, <|"key" -> NativeInputString[First[rule]], "identity" -> ident,
        "coefficients" -> coeffs, "source" -> spec["table"], "card" -> cardfile,
        "numeric_coefficients" -> numeric, "finite" -> NativeFiniteQ[vals],
        "resolved" -> (NativeResolvedQ[Last[rule]] && laurent),
        "boundary_points" -> bcpoints,
        "boundary_point_matches_card" -> (bcpoints === {NativeInputString[Last /@ card["PointBC"]]})|>],
      {rule, selected}], {cardfile, cards}];
  <|"name" -> spec["name"], "source" -> spec["table"], "entries" -> entries,
    "inspection" -> NativeInspectRules[rules]|>
];
masterLists = Get /@ cfg["masters"];
bad = Quiet[Get[cfg["bad_part"]]];
table = Get[cfg["nonfinite_table"]];
report = <|"master_orders" -> (NativeInputString /@ # & /@ masterLists),
  "zero_vector" -> NativeCoefficientVector[0, First[masterLists]],
  "zero_inspection" -> NativeInspectVector[NativeCoefficientVector[0, First[masterLists]], First[masterLists]],
  "bad_part" -> <|"source" -> cfg["bad_part"], "value" -> NativeInputString[bad],
    "inspection" -> NativeInspectVector[bad, {a,b}]|>,
  "nonfinite_table" -> <|"source" -> cfg["nonfinite_table"], "length" -> Length[table],
    "nonfinite_positions" -> Select[Range[Length[table]], !NativeFiniteQ[table[[#]]] &],
    "inspection" -> NativeInspectVector[table, Range[Length[table]]]|>,
  "tables" -> (readTable /@ cfg["tables"])|>;
Export[out, report, "RawJSON"];
Exit[0];
