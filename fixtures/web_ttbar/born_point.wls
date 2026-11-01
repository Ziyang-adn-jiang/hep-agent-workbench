Get[FileNameJoin[{DirectoryName[$InputFileName],"common.wls"}]];
Get[FileNameJoin[{DirectoryName[$InputFileName],"born_reference.wls"}]];
Clear[ewEvaluate,ewNumberString];
ewNumberString[value_]:=ToString[N[value,60],InputForm];
ewEvaluate[expression_,reference_] := Module[{rules,momenta,propagator,scalar,result,gl,gt},
  gl=reference["electron_chiral_couplings"]; gt=reference["top_chiral_couplings"];
  rules={ABISS`d->4,Global`d->4,Global`dim->4,Global`EL->1,
    Global`mt->reference["mass"],Global`MT->reference["mass"],Global`MT2->reference["mass"]^2,
    Global`me->0,Global`ME->0,Global`ME2->0,
    Global`mz->reference["mz"],Global`mzC->reference["mz"],
    Global`MZ->reference["mz"],Global`MZ2->reference["mz"]^2,
    Global`s->reference["s"],Global`t->reference["t"],Global`u->reference["u"],
    Global`gAl->1,Global`gAu->-2/3,Global`Ql->-1,Global`Qu->2/3,
    Global`gZlL->gl[[1]],Global`gZlR->gl[[2]],Global`gZlLC->gl[[1]],Global`gZlRC->gl[[2]],
    Global`gZuL->gt[[1]],Global`gZuR->gt[[2]],Global`gZuLC->gt[[1]],Global`gZuRC->gt[[2]]};
  momenta={Global`p1->reference["momenta"][[1]],Global`p2->reference["momenta"][[2]],
    Global`p3->reference["momenta"][[3]],Global`p4->reference["momenta"][[4]],
    FeynArts`FourMomentum[FeynArts`Incoming,1]->reference["momenta"][[1]],
    FeynArts`FourMomentum[FeynArts`Incoming,2]->reference["momenta"][[2]],
    FeynArts`FourMomentum[FeynArts`Outgoing,1]->reference["momenta"][[3]],
    FeynArts`FourMomentum[FeynArts`Outgoing,2]->reference["momenta"][[4]]};
  propagator[mom_,mass_] := Module[{v=mom/.momenta},
    If[!VectorQ[v] || Length[v]!=4,Return[ewUnresolvedPropagator[mom,mass]]];
    1/(Total[{1,-1,-1,-1}v^2]-mass^2)];
  (* The Born-only ImportInput call intentionally omits integral families.
     ABISS initializes ExternalMomenta inside that omitted branch, so its
     automatic SP4[external,...] -> SP conversion has not been installed
     for this process. Evaluate only known external vectors here. This is
     not a replacement of loop SP4 products by d-dimensional SP products. *)
  scalar[first_,second_] := Module[{v=first/.momenta,w=second/.momenta},
    If[!VectorQ[v] || !VectorQ[w] || Length[v]!=4 || Length[w]!=4,
      Return[ewUnresolvedScalarProduct[first,second]]];
    Total[{1,-1,-1,-1}v w]];
  result=expression/.{ABISS`PropList->Times,ABISS`SPList->Times,Global`PropList->Times,Global`SPList->Times};
  result=result/.Global`KiraPropagator[mom_,mass_]:>propagator[mom,mass];
  result=result/.{ABISS`SP4[first_,second_]:>scalar[first,second],
                  ABISS`SP[first_,second_]:>scalar[first,second],
                  Global`SP4[first_,second_]:>scalar[first,second],
                  Global`SP[first_,second_]:>scalar[first,second]};
  FullSimplify[result/.rules]
];

bReport=<|"passed"->False,"checks"->{}|>;
bCheck[name_,value_]:=(bReport["checks"]=Append[bReport["checks"],<|"name"->name,"passed"->TrueQ[value]|>]);
bReference=HepEWBornReference[wCos,wMass,wSPhysical];
bSymbolic=Get[FileNameJoin[{Environment["HEP_WEB_BORN"],"gamma_Z_colour_summed_interferences.m"}]];
bActual=AssociationMap[ewEvaluate[bSymbolic[#],bReference]&,Keys[bSymbolic]];
bNumeric=And@@(NumericQ /@ Values[bActual]);
bCheck["independent_requested_point_Dirac_algebra",bReference["gamma5_algebra_passed"]];
bCheck["fresh_ABISS_requested_point_is_numeric",bNumeric];
bErrors=If[bNumeric,AssociationMap[Abs[N[bActual[#]-bReference["contributions"][#],80]]/Max[1,Abs[N[bReference["contributions"][#],80]]]&,Keys[bActual]],<|"failure"->Infinity|>];
bCheck["requested_point_all_four_Born_contributions_match_independent_trace",Max[Values[bErrors]]<10^-40];
bCheck["requested_point_total_positive",TrueQ[Total[Values[bActual]]>0]];
bReport["kinematics"]=wKinematics;
bReport["born"]=<|"value"->wNumber[Total[Values[bActual]]],
 "normalization"->"e=1; gamma+Z; initial-spin average; final-spin and colour sum; squared amplitude, no phase space",
 "components"->KeyValueMap[Join[<|"name"->#1|>,wComplex[#2]]&,bActual],
 "photon_fixed_colour"->Join[wComplex[bActual["gamma_gamma"]/3],<|"normalization"->"e=1; photon only; fixed diagonal colour; initial-spin average"|>]|>;
bReport["normalized_errors"]=Map[ToString[N[#,12],InputForm]&,bErrors];
bReport["passed"]=And@@Lookup[bReport["checks"],"passed"];
Export[FileNameJoin[{wWork,"born_point_report.json"}],bReport,"RawJSON"];
Exit[If[TrueQ[bReport["passed"]],0,2]];
