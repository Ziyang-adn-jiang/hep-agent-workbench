(* Independent four-dimensional Born vector-current reference.
   Loading this file defines a function; it neither exits nor writes files. *)
Clear[HepBornWardReference];
HepBornWardReference[] := Module[
  {mass = 17269/100, invariant = 250000, costheta = 1/3, beta,
   energy, momentum, p, metric = {1, -1, -1, -1}, gamma, sigma,
   zero = ConstantArray[0, {2, 2}], identity = IdentityMatrix[4],
   slash, leptonic, hadronic, qcov, contractions, traceSquare,
   analyticSquare, tvalue, uvalue, clifford, onShell},
  energy = Sqrt[invariant]/2;
  beta = Sqrt[1 - 4 mass^2/invariant];
  momentum = energy beta;
  p = {{energy, 0, 0, energy}, {energy, 0, 0, -energy},
       {energy, momentum Sqrt[1-costheta^2], 0, momentum costheta},
       {energy, -momentum Sqrt[1-costheta^2], 0, -momentum costheta}};
  sigma = {{{0, 1}, {1, 0}}, {{0, -I}, {I, 0}}, {{1, 0}, {0, -1}}};
  gamma = Prepend[ArrayFlatten[{{zero, #}, {-#, zero}}] & /@ sigma,
                  DiagonalMatrix[{1, 1, -1, -1}]];
  slash[v_] := Sum[metric[[a]] v[[a]] gamma[[a]], {a, 4}];
  clifford = And @@ Flatten@Table[
    gamma[[a]].gamma[[b]] + gamma[[b]].gamma[[a]] ==
      2 metric[[a]] KroneckerDelta[a,b] identity, {a,4}, {b,4}];
  onShell = FullSimplify[Table[Total[metric p[[a]]^2], {a,4}] ==
                           {0, 0, mass^2, mass^2} && p[[1]]+p[[2]] == p[[3]]+p[[4]]];
  leptonic = FullSimplify@Table[
    Tr[slash[p[[2]]].gamma[[a]].slash[p[[1]]].gamma[[b]]], {a,4}, {b,4}];
  hadronic = FullSimplify@Table[
    Tr[(slash[p[[3]]]+mass identity).gamma[[a]].
       (slash[p[[4]]]-mass identity).gamma[[b]]], {a,4}, {b,4}];
  qcov = metric (p[[1]]+p[[2]]);
  contractions = FullSimplify[{qcov.leptonic, leptonic.qcov,
                               qcov.hadronic, hadronic.qcov}];
  (* e=1, Qe=-1, Qt=2/3, Nc=3, initial spin average 1/4. *)
  traceSquare = FullSimplify[3 (2/3)^2/(4 invariant^2) Sum[
    metric[[a]] metric[[b]] leptonic[[a,b]] hadronic[[a,b]], {a,4}, {b,4}]];
  tvalue = FullSimplify[mass^2-invariant/2 (1-beta costheta)];
  uvalue = 2 mass^2-invariant-tvalue;
  analyticSquare = FullSimplify[2*3*(2/3)^2 *
    ((mass^2-tvalue)^2+(mass^2-uvalue)^2+2 mass^2 invariant)/invariant^2];
  <|"passed" -> TrueQ[clifford && onShell &&
       contractions == ConstantArray[0, {4,4}] && traceSquare == analyticSquare],
    "checks" -> <|"dirac_clifford_algebra" -> TrueQ[clifford],
      "on_shell_and_momentum_conservation" -> TrueQ[onShell],
      "born_vector_current_ward" -> TrueQ[contractions == ConstantArray[0, {4,4}]],
      "trace_equals_analytic_photon_square" -> TrueQ[traceSquare == analyticSquare]|>,
    "scope" -> "Four-dimensional Born electromagnetic vector currents only; no loop or electroweak Slavnov-Taylor validation.",
    "mass" -> mass, "s" -> invariant, "t" -> tvalue, "u" -> uvalue,
    "costheta" -> costheta, "momenta" -> p, "reference_square" -> analyticSquare,
    "ward_contractions" -> contractions|>
];
