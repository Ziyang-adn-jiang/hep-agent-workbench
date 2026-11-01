(* Real Kira export -> exact IBP check -> finite-epsilon DE input. *)
$HistoryLength = 0;
root = Environment["HEP_PROBE_WORK"];
reportPath = FileNameJoin[{root, "kira_check.json"}];
fail[msg_] := (Export[reportPath, <|"passed" -> False,
  "scope" -> "one-loop massive tadpole IBP", "error" -> msg|>, "RawJSON"]; Exit[1]);
If[!DirectoryQ[root], Exit[2]];
files = FileNames["*.m", FileNameJoin[{root, "results"}], Infinity];
If[files === {}, fail["Kira did not export any Mathematica rules."]];
rules = Flatten[Check[Get /@ files, fail["Could not parse Kira exports."]]];
rhsList = DeleteDuplicates[Cases[rules,
  HoldPattern[Rule[tadpole[2], rhs_]] :> rhs, Infinity]];
If[Length[rhsList] =!= 1, fail["Expected one unambiguous tadpole[2] reduction rule."]];
coefficient = Together[First[rhsList]/tadpole[1]];
If[!FreeQ[coefficient, _tadpole], fail["Reduction contains unexpected master integrals."]];
residual = Together[coefficient - (d - 2)/(2 m2)];
If[residual =!= 0, fail["Generated relation differs from (d-2)/(2*m2)."]];
de = {{Together[coefficient /. {d -> 4 - 2 eps, m2 -> x}]}};
If[Together[de[[1, 1]] - (1 - eps)/x] =!= 0,
  fail["Generated mass derivative equation is inconsistent."]];
Put[de, FileNameJoin[{root, "diffeq"}]];
Export[reportPath, <|"passed" -> True,
  "scope" -> "one-loop massive tadpole IBP and its mass derivative DE",
  "rule_files" -> files,
  "coefficient" -> ToString[coefficient, InputForm],
  "exact_ibp_residual" -> "0",
  "generated_de" -> ToString[de, InputForm],
  "convention" -> "I_a = integral d^d k / (k^2-m2+i0)^a; d I1/d m2 = I2",
  "normalization" -> "F(x) = I1(x)/I1(1), F(1)=1; no absolute AMFlow boundary calculation"
|>, "RawJSON"];
Exit[0];
