(* Parameterized one-loop QCD and QED/EW infrared operators for e- e+ -> Q Qbar.
   Physical region: s > 4 mQ^2, mQ > 0, muR > 0, physical real t (t < 0, u < 0, t*u > mQ^4).
   D = 4 - 2 eps. Relative couplings are alpha_s/(4 Pi), alpha/(4 Pi).
   direction = +1: A_loop A_Born^* and Feynman +i0.
   direction = -1: complex-conjugated interference orientation.
   S_eps = (4 Pi Exp[-EulerGamma])^eps is retained before extracting poles.
   Box-sector decomposition (Denner BFM xi_Q = 1, hep-ph/9410338):
   - AA: soft-photon interference dipole proportional to W_Born^{gamma * (gamma+Z)^*}
   - ZA: soft-photon interference dipole proportional to W_Born^{Z * (gamma+Z)^*}
   - ZZ: massive Z propagators only -> exact IR finiteness (eps^-2 = eps^-1 = 0)
   - WW: massive W propagators only -> exact IR finiteness (eps^-2 = eps^-1 = 0)
   Notice AA + ZA recovers 100% of the initial-final angle-dependent 4*Qe*QQ*ln((mQ^2-t)/(mQ^2-u))/eps pole.
*)
ClearAll[HeavyQuarkIRData, BoxSectorIRSpec];

BoxSectorIRSpec[sector_String, s_, t_, mQ_, qQ_, muR_, eps_, direction_: 1] := Module[
  {qe = -1, u, angleLog, muScaleFactor, dipoleFactor},
  If[!MemberQ[{1, -1}, direction], Return[$Failed]];
  u = 2 mQ^2 - s - t;
  angleLog = Log[(mQ^2 - t)/(mQ^2 - u)];
  muScaleFactor = (s * Exp[EulerGamma] / (4 * Pi * muR^2))^(-eps);
  dipoleFactor = muScaleFactor * (4 / eps) * qe * qQ * angleLog;
  Switch[sector,
    "AA", <|
      "sector" -> "AA",
      "ir_finite" -> False,
      "born_channel" -> "gamma",
      "born_projection" -> "gamma_times_full_born_conjugate",
      "epsilon_minus2" -> 0,
      "epsilon_minus1_prefactor" -> 4 * qe * qQ * angleLog,
      "log_argument" -> (mQ^2 - t)/(mQ^2 - u),
      "operator_factor" -> dipoleFactor
    |>,
    "ZA", <|
      "sector" -> "ZA",
      "ir_finite" -> False,
      "born_channel" -> "Z",
      "born_projection" -> "Z_times_full_born_conjugate",
      "epsilon_minus2" -> 0,
      "epsilon_minus1_prefactor" -> 4 * qe * qQ * angleLog,
      "log_argument" -> (mQ^2 - t)/(mQ^2 - u),
      "operator_factor" -> dipoleFactor
    |>,
    "ZZ" | "WW", <|
      "sector" -> sector,
      "ir_finite" -> True,
      "born_channel" -> "none",
      "born_projection" -> "none_massive_boson_ir_finite",
      "epsilon_minus2" -> 0,
      "epsilon_minus1_prefactor" -> 0,
      "log_argument" -> 1,
      "operator_factor" -> 0
    |>,
    _, $Failed
  ]
];

HeavyQuarkIRData[s_, t_, mQ_, qQ_, muR_, eps_, direction_: 1] := Module[
  {qe = -1, cf = 4/3, u, beta, cuspRatio, logX,
   angleLog, ell, qcd1, qed2, qed1, qedPole1},
  If[!MemberQ[{1, -1}, direction], Return[$Failed]];
  u = 2 mQ^2 - s - t;
  beta = Sqrt[1 - 4 mQ^2/s];
  cuspRatio = (1 + beta^2)/(2 beta);
  logX = Log[(1 - beta)/(1 + beta)] + direction I Pi;
  angleLog = Log[(mQ^2 - t)/(mQ^2 - u)];
  ell = Log[4 Pi] - EulerGamma + Log[muR^2/s];
  qcd1 = -2 cf (1 + cuspRatio logX);
  qed2 = -2 qe^2;
  qed1 = -qe^2 (3 + direction 2 I Pi)
    - 2 qQ^2 (1 + cuspRatio logX) + 4 qe qQ angleLog;
  qedPole1 = qed1 + qed2 ell;
  <|
    "scope" -> "Parameterized one-loop QCD and QED/EW infrared operators for massless e+e- and massive heavy-quark pair Q Qbar; weak effects enter Born and hard remainder",
    "dimension" -> 4 - 2 eps,
    "quark_charge" -> qQ,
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
    "BoxSectors" -> <|
      "AA" -> BoxSectorIRSpec["AA", s, t, mQ, qQ, muR, eps, direction],
      "ZA" -> BoxSectorIRSpec["ZA", s, t, mQ, qQ, muR, eps, direction],
      "ZZ" -> BoxSectorIRSpec["ZZ", s, t, mQ, qQ, muR, eps, direction],
      "WW" -> BoxSectorIRSpec["WW", s, t, mQ, qQ, muR, eps, direction]
    |>,
    "scheme_note" -> "minimal_poles contains only Laurent poles after the stated S_epsilon convention. factorized_zeta2_candidate is a separately defined finite subtraction scheme; historical full-script agreement has not been established.",
    "source" -> "arXiv:2511.20365 Eqs. (6), (8)-(13) & Denner BFM (arXiv:hep-ph/9410338) fixed xi_Q = 1 box sector IR decomposition",
    "limitations" -> {
      "Multiply the operator by the d-dimensional Born in the same normalization and keep Born through eps^2 for EW finite subtraction.",
      "An IR-subtracted virtual remainder is not an inclusive cross section and does not supply initial-state collinear factorization or real radiation.",
      "The explicit branch formula is restricted to the stated physical region and real external heavy-quark mass."
    }
  |>
];
