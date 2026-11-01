(* Isolated CMS continuation of the diagonal bottom field CT only.
   Denner et al., hep-ph/0505042, PDF page 28, Eq. (4.11)-(4.12):
   the same complex field-renormalization constant is used for fermion and
   antifermion fields; it is not complex-conjugated and no real part is taken.
   Eq. (4.12) retains mf and its derivative terms. In the L-R difference the
   common derivative terms cancel, also for a stable massive bottom.

   This adapter is for the two-point local CT source. It must not be applied
   to a conjugated scattering amplitude, CMS masses, couplings or arbitrary
   Conjugate expressions. Original model files and original source are kept. *)
ClearAll[BBWardCMSFieldCT];
BBWardCMSFieldCT[expr_]:=expr/.{
 HoldPattern[Conjugate[Global`dZfL1[4,3,3]]]->Global`dZfL1[4,3,3],
 HoldPattern[Conjugate[Global`dZfR1[4,3,3]]]->Global`dZfR1[4,3,3]};
