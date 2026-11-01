(* Independent one-loop tensor reference through epsilon^0.
   Raw measure: Integral d^D k, i.e. i Pi^(D/2) times the AMFlow-normalized
   Integral d^D k/(i Pi^(D/2)). No (2 Pi)^(-D), mu^(2 eps), couplings,
   symmetry factors, or external propagators are included here.

   Bubble routing: D0=k^2-m0sq+i0; D1=(k+q)^2-m1sq+i0; q^2=s.
   Integral 1/(D0 D1)=B0, Integral k_mu/(D0 D1)=q_mu B1,
   Integral k_mu k_nu/(D0 D1)=g_mu_nu B00+q_mu q_nu B11.
   Parent adapter must retain D=dim0-2 eps in metric contractions.

   Formula: Gamma(-n+eps) F^(n-eps) gives
   (-1)^n/n! [F^n/eps+(H_n-EulerGamma)F^n-F^n Log(F)].
   The additional -Log(Pi) is from Pi^(D/2).
   F=(1-x)m0sq+x m1sq-s x(1-x). The Feynman logarithm has -i0.
   Domain of numerical finite parts: real positive s; real nonnegative or
   lower-half-plane complex squared masses. This is a reference integral,
   not a general complex-kinematics continuation engine.
*)
ClearAll[SEReferenceTadpole, SEReferenceBubble, SEReferenceBubbleChecks];

SEReferenceTadpole[massSquared_, dim0_Integer, eps_] := Module[
  {h = dim0/2, n, factor, pole, finite},
  If[!MemberQ[{4, 6, 8}, dim0], Return[Failure["Dimension", <||>]]];
  If[TrueQ[massSquared == 0], Return[<|"Pole" -> 0, "Finite" -> 0,
    "Series" -> 0, "Scaleless" -> True,
    "Note" -> "Scaleless integral vanishes; this does not separately identify its UV and IR parts."|>]];
  n = h - 1;
  factor = I Pi^h (-1)^(n + 1)/Factorial[n];
  pole = factor massSquared^n;
  finite = pole (HarmonicNumber[n] - EulerGamma - Log[Pi] - Log[massSquared]);
  <|"Pole" -> pole, "Finite" -> finite, "Series" -> pole/eps + finite,
    "Scaleless" -> False|>
];

Options[SEReferenceBubble] = {"WorkingPrecision" -> 100,
  "Goal" -> 60, "FinitePart" -> True};
SEReferenceBubble[s_, m0sq_, m1sq_, dim0_Integer, eps_, OptionsPattern[]] := Module[
  {wp = OptionValue["WorkingPrecision"], goal = OptionValue["Goal"],
   finiteQ = TrueQ[OptionValue["FinitePart"]], h = dim0/2, n, x,
   f, c, polyMean, logMean, rawFactor, polynomials, gammas,
   poles, finite, series, logs = <||>, maxLogDegree, realMasses, disc,
   roots = {}, breaks = {0, 1}, integrand, val, nn, j, a, b, midSign,
   logIntegral, num, allNumeric, a0, a1},
  If[!MemberQ[{4, 6, 8}, dim0], Return[Failure["Dimension", <||>]]];
  If[!And @@ (NumericQ /@ {s, m0sq, m1sq}) ||
     !TrueQ[Im[N[s, wp]] == 0 && Re[N[s, wp]] > 0] ||
     !And @@ (TrueQ[Im[N[#, wp]] <= 0] & /@ {m0sq, m1sq}),
    Return[Failure["ReferenceDomain", <|"s" -> s, "mass_squared" -> {m0sq, m1sq}|>]]];
  n = h - 2;
  f = Expand[(1 - x) m0sq + x m1sq - s x (1 - x)];
  c = HarmonicNumber[n] - EulerGamma - Log[Pi];
  rawFactor = I Pi^h (-1)^n/Factorial[n];
  polyMean[poly_] := With[{coeffs = CoefficientList[Expand[poly], x]},
    Sum[coeffs[[j + 1]]/(j + 1), {j, 0, Length[coeffs] - 1}]];
  polynomials = <|"B0" -> f^n, "B1" -> -x f^n,
    "B11" -> x^2 f^n, "B00" -> f^(n + 1)/(2 (n + 1))|>;
  (* B00 has the same overall sign as B0, but H_(n+1), not H_n. *)
  gammas = <|"B0" -> c, "B1" -> c, "B11" -> c,
    "B00" -> HarmonicNumber[n + 1] - EulerGamma - Log[Pi]|>;
  poles = Map[rawFactor polyMean[#] &, polynomials];
  a0 = SEReferenceTadpole[m0sq, dim0, eps];
  a1 = SEReferenceTadpole[m1sq, dim0, eps];
  If[!finiteQ, Return[<|"Dimension" -> dim0 - 2 eps,
    "Pole" -> poles, "Finite" -> Missing["NotRequested"],
    "Series" -> Missing["NotRequested"], "A0m0" -> a0, "A0m1" -> a1,
    "MassSquared" -> {m0sq, m1sq}, "s" -> s,
    "Measure" -> "raw d^Dk; no mu or (2Pi)^(-D) factor"|>]];
  maxLogDegree = Max[Exponent[Expand[#], x] & /@ Values[polynomials]];
  realMasses = And @@ (TrueQ[Im[N[#, wp]] == 0 && Re[N[#, wp]] >= 0] & /@ {m0sq, m1sq});
  If[realMasses,
    disc = (m1sq - m0sq - s)^2 - 4 s m0sq;
    If[TrueQ[N[disc, wp] >= 0],
      roots = N[(s + m0sq - m1sq + # Sqrt[disc])/(2 s), wp + 20] & /@ {-1, 1};
      breaks = DeleteDuplicates[Sort[Join[{0, 1}, Select[roots, TrueQ[0 < # < 1] &]]]]
    ]
  ];
  Do[
    If[TrueQ[m0sq == 0 && m1sq == 0],
      (* Exactly massless: endpoint logarithms integrated analytically. *)
      val = (Log[s] - I Pi)/(nn + 1) - 1/(nn + 1)^2 - HarmonicNumber[nn + 1]/(nn + 1),
      If[realMasses,
        val = 0;
        Do[
          {a, b} = breaks[[{j, j + 1}]];
          midSign = Sign[N[f /. x -> (a + b)/2, wp]];
          If[Length[roots] == 2,
            integrand[z_?NumericQ] := z^nn (Log[s] + Log[Abs[z - roots[[1]]]] + Log[Abs[z - roots[[2]]]]),
            integrand[z_?NumericQ] := z^nn Log[midSign (f /. x -> z)]
          ];
          logIntegral = NIntegrate[integrand[x], {x, a, b},
            WorkingPrecision -> wp, AccuracyGoal -> goal, PrecisionGoal -> goal,
            MaxRecursion -> 40, Method -> {"GlobalAdaptive", "SymbolicProcessing" -> 0}];
          If[!NumberQ[logIntegral], Return[Failure["LogIntegral", <|"moment" -> nn, "interval" -> {a, b}|>]]];
          val += logIntegral - If[midSign < 0, I Pi (b^(nn + 1) - a^(nn + 1))/(nn + 1), 0],
          {j, Length[breaks] - 1}],
        (* CMS masses put F below the real cut; principal Log implements -i0. *)
        integrand[z_?NumericQ] := z^nn Log[f /. x -> z];
        val = NIntegrate[integrand[x], {x, 0, 1}, WorkingPrecision -> wp,
          AccuracyGoal -> goal, PrecisionGoal -> goal, MaxRecursion -> 40,
          Method -> {"GlobalAdaptive", "SymbolicProcessing" -> 0}]
      ]
    ];
    If[!NumberQ[N[val, wp]], Return[Failure["LogMoment", <|"moment" -> nn|>]]];
    AssociateTo[logs, nn -> N[val, wp]],
    {nn, 0, maxLogDegree}];
  logMean[poly_] := With[{coeffs = CoefficientList[Expand[poly], x]},
    Sum[coeffs[[j + 1]] logs[j], {j, 0, Length[coeffs] - 1}]];
  finite = AssociationMap[rawFactor (gammas[#] polyMean[polynomials[#]] - logMean[polynomials[#]]) &, Keys[polynomials]];
  series = AssociationMap[poles[#]/eps + finite[#] &, Keys[polynomials]];
  <|"Dimension" -> dim0 - 2 eps, "Pole" -> poles, "Finite" -> finite,
    "Series" -> series, "A0m0" -> a0, "A0m1" -> a1,
    "MassSquared" -> {m0sq, m1sq}, "s" -> s,
    "LogMoments" -> logs, "RealParameterBreaks" -> breaks,
    "WorkingPrecision" -> wp, "Goal" -> goal,
    "Measure" -> "raw d^Dk; no mu or (2Pi)^(-D) factor",
    "Branch" -> "F-i0; negative real F has Log(Abs(F))-iPi"|>
];

(* Exact denominator identities, independent of how the parameter log moments
   were evaluated. Return actual residuals; the caller sets acceptance criteria.
   These are not a full BFM Ward check or a proof of projector completeness. *)
SEReferenceBubbleChecks[data_Association, eps_] := Module[
  {b = data["Series"], d = data["Dimension"], s = data["s"],
   m0 = data["MassSquared"][[1]], m1 = data["MassSquared"][[2]], a0, a1},
  If[!AssociationQ[b], Return[Failure["FinitePartRequired", <||>]]];
  a0 = data["A0m0"]["Series"]; a1 = data["A0m1"]["Series"];
  <|"trace" -> Normal[Series[d b["B00"] + s b["B11"] - a1 - m0 b["B0"], {eps, 0, 0}]],
    "vector" -> Normal[Series[s b["B1"] - (a0 - a1 + (m1 - m0 - s) b["B0"])/2, {eps, 0, 0}]]|>
];
