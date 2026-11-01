(* Only UV RESIDUES, not full numerical master integrals.
   J_N = (-1)^N Gamma[N-D/2] Integral_simplex F^(D/2-N),
   where J uses d^Dk/(i Pi^(D/2)), D=6-2 eps.
   Triangle: Residue[J_3,eps=0] = -Integral_simplex 1 = -1/2.
   Bubble: Residue[J_2,eps=0] = -Integral_0^1 F(x) dx
           = s/6-(m1^2+m2^2)/2.
   Existing ABISS raw master convention is i Pi^(D/2) J.

   These four rules are sufficient only for the FINITE contribution of the
   inspected NLO/vtx/vtx1L/eeV/result_dim6.m, whose each master coefficient
   has epsilon valuation >=1. Caller must recheck that property and exact
   master coverage, then sum Coefficient[c_i,eps,1] * residue_i.
   No claim is made about these masters' finite or positive-epsilon terms.

   Cross-reference: raw existing BC at s=87362/5 has triangle residue
   -15.50313834014991008773815753355069760111264428294255 I
   and massless-bubble residue +90292.34477814509633899872789640373625522685532309516 I.
   Source is the VVnoeL+eeV_bb1LCT/masters_dim6/MIs_rep_s_1000mbsq_theta_pi_over_4.m
   rule list, not reused as a full MI at the requested s.
*)
ClearAll[BBbarEeVD6PoleRules];
BBbarEeVD6PoleRules[s_] := {
  userIntegral[box$A0$0, {0}, 0, 1, 1, 0] -> I Pi^3 s/6,
  userIntegral[box$A1$1, {mw}, 1, 1, 1, 0] -> -I Pi^3/2,
  userIntegral[box$A1$1, {mz}, 1, 1, 1, 0] -> -I Pi^3/2,
  userIntegral[box$A1$6, {mw}, 1, 1, 1, 0] -> -I Pi^3/2
};
