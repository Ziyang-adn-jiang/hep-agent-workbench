(* Independent one-loop IR formula, not a numerical amplitude calculation.
   Physical region: s > 4 mb^2, mb > 0, muR > 0, physical real t.
   D = 4 - 2 eps. Relative couplings are alpha_s/(4 Pi), alpha/(4 Pi).
   direction = +1: A_loop A_Born^* and Feynman +i0.
   direction = -1: complex-conjugated interference orientation.
   S_eps = (4 Pi Exp[-EulerGamma])^eps is retained before extracting poles.
   No CT, Born, real emission, or fitted numerical pole enters this formula.
*)
ClearAll[BBbarIRData];
BBbarIRData[s_, t_, mb_, muR_, eps_, direction_: 1] := Module[
  {qe = -1, qb = -1/3, cf = 4/3, u, beta, cuspRatio, logX,
   angleLog, ell, qcd1, qed2, qed1, qedPole1},
  If[!MemberQ[{1, -1}, direction], Return[$Failed]];
  u = 2 mb^2 - s - t;
  beta = Sqrt[1 - 4 mb^2/s];
  cuspRatio = (1 + beta^2)/(2 beta);
  logX = Log[(1 - beta)/(1 + beta)] + direction I Pi;
  angleLog = Log[(mb^2 - t)/(mb^2 - u)];
  ell = Log[4 Pi] - EulerGamma + Log[muR^2/s];
  qcd1 = -2 cf (1 + cuspRatio logX);
  qed2 = -2 qe^2;
  qed1 = -qe^2 (3 + direction 2 I Pi)
    - 2 qb^2 (1 + cuspRatio logX) + 4 qe qb angleLog;
  qedPole1 = qed1 + qed2 ell;
  <|
    "scope" -> "One-loop QCD and QED infrared operators for massless e+e- and massive bbbar; weak effects enter the full Born and hard remainder",
    "dimension" -> 4 - 2 eps,
    "relative_coupling_QCD" -> "alpha_s/(4 Pi) = GS^2/(16 Pi^2)",
    "relative_coupling_EW" -> "alpha/(4 Pi) = EL^2/(16 Pi^2)",
    "orientation" -> If[direction == 1, "A_loop A_Born_conjugate", "A_Born A_loop_conjugate"],
    "S_epsilon" -> (4 Pi Exp[-EulerGamma])^eps,
    "scale_exponent_log" -> ell,
    "u" -> u, "beta" -> beta, "log_x_physical_sheet" -> logX,
    "QCD" -> <|
      "epsilon_minus2" -> 0,
      "epsilon_minus1" -> qcd1,
      "minimal_poles" -> qcd1/eps,
      "factorized_zeta2_candidate" -> Exp[eps ell] qcd1/eps,
      "candidate_minus_minimal_finite" -> qcd1 ell
    |>,
    "EW" -> <|
      "epsilon_minus2" -> qed2,
      "epsilon_minus1" -> qedPole1,
      "minimal_poles" -> qed2/eps^2 + qedPole1/eps,
      "factorized_zeta2_candidate" -> Exp[eps ell] (qed2/eps^2 + qed1/eps + qe^2 Zeta[2]),
      "candidate_minus_minimal_finite" -> qe^2 Zeta[2] + qed1 ell + qed2 ell^2/2
    |>,
    "scheme_note" -> "minimal_poles contains only Laurent poles after the stated S_epsilon convention. factorized_zeta2_candidate is a separately defined finite subtraction scheme; historical full-script agreement has not been established.",
    "source" -> "arXiv:2511.20365, Eqs. (6), (8)-(13), abelianized massive QCD cusp; specialization to e-e+ -> bbbar",
    "limitations" -> {"Multiply the operator by the d-dimensional Born in the same normalization and keep Born through eps^2 for EW finite subtraction.", "An IR-subtracted virtual remainder is not an inclusive cross section and does not supply initial-state collinear factorization or real radiation.", "The explicit branch formula is restricted to the stated physical region and real external bottom mass."}
  |>
];
