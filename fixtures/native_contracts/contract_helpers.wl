(* Small native expression inspections; no physics replacements are made. *)
ClearAll[NativeInputString, NativeFiniteQ, NativeResolvedQ,
  NativeCoefficientVector, NativeInspectVector, NativeInspectRules];
NativeInputString[x_] := ToString[x, InputForm, PageWidth -> Infinity];
NativeFiniteQ[x_] := FreeQ[x, Indeterminate | _DirectedInfinity | $Failed | $Aborted];
NativeResolvedQ[x_] := FreeQ[x, _Part | _Get | _Import | _ToExpression |
  _Coefficient | _CoefficientRules | _userIntegral | $Failed | $Aborted];
(* Do not extract Last[CoefficientRules[0,...]]: zero has an empty rule list. *)
NativeCoefficientVector[expr_, masters_List] := Coefficient[expr, #] & /@ masters;
NativeInspectVector[vec_, keys_List] := <|
  "is_vector" -> (ListQ[vec] && FreeQ[vec, _List, {1}]),
  "length" -> If[ListQ[vec], Length[vec], -1],
  "finite" -> NativeFiniteQ[vec], "resolved" -> NativeResolvedQ[vec],
  "expected_length" -> Length[keys]|>;
NativeInspectRules[rules_] := Module[{valid, lhs, rhs},
  valid = ListQ[rules] && And @@ (MatchQ[#, _Rule | _Equal] & /@ rules);
  lhs = If[valid, First /@ rules, {}]; rhs = If[valid, Last /@ rules, {}];
  <|"is_rules" -> valid, "keys" -> (NativeInputString /@ lhs),
    "zero_keys" -> (NativeInputString /@ Pick[lhs, (# === 0 & /@ rhs)]),
    "finite" -> (valid && NativeFiniteQ[rhs]),
    "resolved" -> (valid && NativeResolvedQ[rhs])|>
];
