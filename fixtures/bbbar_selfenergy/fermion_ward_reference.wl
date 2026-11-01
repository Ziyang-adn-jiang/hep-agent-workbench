(* Independent Dirac-trace and Ward reference for a vector-current fermion
   bubble with equal masses. No generated amplitude is altered or replaced.
   For D0=k^2-m^2 and D1=(k+q)^2-m^2, q^2=s,
   N_munu = 4[k_mu(k+q)_nu+(k+q)_mu k_nu
                  -g_munu(k.(k+q)-m^2)].
   q^mu q^nu N_munu = 4[2(k.q)^2+s(k.q)-s k^2+s m^2].
   The integrated answer is transverse in any d.
   Overall closed-fermion-loop sign, couplings and (2Pi)^(-d) are NOT included.
   This helper tests the tensor reference. A generator Ward claim additionally
   requires comparison to the actual generated numerator/complete graph set.
*)
ClearAll[SEFermionVectorWardReference];
SEFermionVectorWardReference[data_Association, eps_] := Module[
  {b = data["Series"], d = data["Dimension"], s = data["s"], m2,
   longitudinal, wrongSign, trace, transverse, direct = Missing["D4Only"], logs},
  If[!AssociationQ[b] || !TrueQ[data["MassSquared"][[1]] == data["MassSquared"][[2]]],
    Return[Failure["EqualMassFiniteBubbleRequired", <||>]]];
  m2 = data["MassSquared"][[1]];
  longitudinal = 4 ((2 - d) s b["B00"] + s^2 b["B11"] + s^2 b["B1"] + s m2 b["B0"]);
  wrongSign = 4 ((2 - d) s b["B00"] + s^2 b["B11"] - s^2 b["B1"] + s m2 b["B0"]);
  trace = 4 ((2 - d) (d b["B00"] + s b["B11"]) + (2 - d) s b["B1"] + d m2 b["B0"]);
  transverse = (trace - longitudinal/s)/(d - 1);
  If[TrueQ[d == 4 - 2 eps],
    logs = data["LogMoments"];
    direct = 8 I Pi^2 s (1/(6 eps) - (EulerGamma + Log[Pi])/6 - (logs[1] - logs[2]))
  ];
  <|"scope" -> "Independent vector fermion-loop tensor reference; not yet a check of generated ABISS numerators",
    "longitudinal_qNq" -> Normal[Series[longitudinal, {eps, 0, 0}]],
    "negative_control_flip_q_dot_k" -> Normal[Series[wrongSign, {eps, 0, 0}]],
    "transverse_metric_coefficient" -> Normal[Series[transverse, {eps, 0, 0}]],
    "direct_parameter_transverse" -> direct,
    "transverse_parameter_residual" -> If[MissingQ[direct], direct,
      Normal[Series[transverse - direct, {eps, 0, 0}]]]
  |>
];
