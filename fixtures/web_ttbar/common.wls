$HistoryLength=0;
wWork=Environment["HEP_WEB_WORK"];
wPoint=Import[FileNameJoin[{wWork,"point.json"}],"RawJSON"];
wMass=ToExpression[wPoint["exact"]["mass"]];wSPhysical=ToExpression[wPoint["exact"]["s"]];
wCos=ToExpression[wPoint["exact"]["cosine"]];wS=ToExpression[wPoint["exact"]["normalized_s"]];
wBeta=Sqrt[1-4/wS];wT=1-wS/2(1-wBeta wCos);wU=2-wS-wT;
(* NumberForm emits plain decimal text; frontend never parses Wolfram complex syntax. *)
wNumber[x_]:=ToString[NumberForm[N[x,45],45,ExponentFunction->(Null&)],OutputForm];
wComplex[x_]:=<|"real"->wNumber[Re[x]],"imaginary"->wNumber[Im[x]]|>;
wKinematics=<|"sqrt_s_GeV"->wPoint["input"]["sqrt_s_GeV"],"mt_GeV"->wPoint["input"]["mt_GeV"],
 "cos_theta"->wPoint["input"]["cos_theta"],"s_GeV2"->wNumber[wSPhysical],
 "t_GeV2"->wNumber[wMass^2 wT],"u_GeV2"->wNumber[wMass^2 wU],
 "s_over_mt2"->wNumber[wS],"beta"->wNumber[wBeta],"renormalization_scale_GeV"->wPoint["input"]["mt_GeV"]|>;
