(* Shared ABISS inputs for massless incoming e-/e+ and equal-mass outgoing
   fermions. These two operations deliberately have separate names: external
   scalar products do not set internal propagator masses or Yukawa couplings. *)
Clear[HepEEffKinematics, HepMasslessIncomingElectrons];
HepEEffKinematics[finalMass_] := {
  ABISS`SP[Global`p1, Global`p1] -> 0,
  ABISS`SP[Global`p2, Global`p2] -> 0,
  ABISS`SP[Global`p3, Global`p3] -> finalMass^2,
  ABISS`SP[Global`p4, Global`p4] -> finalMass^2,
  ABISS`SP[Global`p1 + Global`p2, Global`p1 + Global`p2] -> Global`s,
  ABISS`SP[Global`p1 - Global`p3, Global`p1 - Global`p3] -> Global`t,
  ABISS`SP[Global`p1 - Global`p4, Global`p1 - Global`p4] ->
    2 finalMass^2 - Global`s - Global`t
};
(* Only the incoming electron spinor argument is replaced. The generator's
   internal-mass and vertex-selection policies remain explicit at the caller. *)
HepMasslessIncomingElectrons[expr_] := expr /.
  (HoldPattern[Global`DiracSpinor[mom_, Global`ME, rest___]] /;
    !FreeQ[mom, FeynArts`Incoming]) :> Global`DiracSpinor[mom, 0, rest];
