(* Independent explicit Dirac-matrix oracle. No FeynArts/ABISS expressions
   or project coupling rule files enter this calculation. *)
Clear[HepEWBornReference];
HepEWBornReference[cosine_, mode_:"physical"] := Module[
  {mass=17269/100, invariant=250000, mz=227969/2500, sw2=11561/50000,
   energy, beta, momentum, p, eta={1,-1,-1,-1}, gamma, gamma5,
   sigma, zero=ConstantArray[0,{2,2}], id=IdentityMatrix[4], left,right,
   slash, bar, swcw, electron, top, ve, vt, denominator, lt, ht,
   ordered, keys={"gamma_gamma","gamma_Z","Z_gamma","Z_Z"},
   pairs={{1,1},{1,2},{2,1},{2,2}}, result, algebra, tvalue},
  energy=Sqrt[invariant]/2; beta=Sqrt[1-4 mass^2/invariant];
  momentum=energy beta;
  p={{energy,0,0,energy},{energy,0,0,-energy},
     {energy,momentum Sqrt[1-cosine^2],0,momentum cosine},
     {energy,-momentum Sqrt[1-cosine^2],0,-momentum cosine}};
  sigma={{{0,1},{1,0}},{{0,-I},{I,0}},{{1,0},{0,-1}}};
  gamma=Prepend[ArrayFlatten[{{zero,#},{-#,zero}}]& /@ sigma,
                DiagonalMatrix[{1,1,-1,-1}]];
  gamma5=I gamma[[1]].gamma[[2]].gamma[[3]].gamma[[4]];
  left=(id-gamma5)/2; right=(id+gamma5)/2;
  algebra=TrueQ[gamma5.gamma5==id && left.left==left && right.right==right &&
    left.right==ConstantArray[0,{4,4}] &&
    And@@Table[gamma5.gamma[[a]]+gamma[[a]].gamma5==ConstantArray[0,{4,4}],{a,4}]];
  slash[v_]:=Sum[eta[[a]] v[[a]] gamma[[a]],{a,4}];
  bar[matrix_]:=gamma[[1]].ConjugateTranspose[matrix].gamma[[1]];
  swcw=Sqrt[sw2 (1-sw2)];
  (* gL=(T3-Q sin^2 thetaW)/(sin thetaW cos thetaW),
     gR=-Q sin^2 thetaW/(sin thetaW cos thetaW).
     Qe=-1,T3e=-1/2; Qt=2/3,T3t=1/2. *)
  {electron,top}=Switch[mode,
    "physical",{{(-1/2+sw2)/swcw,sw2/swcw},
                  {(1/2-(2/3)sw2)/swcw,-(2/3)sw2/swcw}},
    "vector_control",{{1,1},{1,1}},
    "axial_control",{{1,-1},{1,-1}},
    _,Return[$Failed]];
  ve=Table[gamma[[a]].(c[[1]] left+c[[2]] right),{c,{{1,1},electron}},{a,4}];
  vt=Table[gamma[[a]].(c[[1]] left+c[[2]] right),{c,{{-2/3,-2/3},top}},{a,4}];
  denominator={1/invariant,1/(invariant-mz^2)};
  ordered=Table[
    lt=Table[Tr[slash[p[[2]]].ve[[pair[[1]],a]].slash[p[[1]]].
      bar[ve[[pair[[2]],b]]]],{a,4},{b,4}];
    ht=Table[Tr[(slash[p[[3]]]+mass id).vt[[pair[[1]],a]].
      (slash[p[[4]]]-mass id).bar[vt[[pair[[2]],b]]]],{a,4},{b,4}];
    FullSimplify[3/4 denominator[[pair[[1]]]] denominator[[pair[[2]]]]
      Sum[eta[[a]] eta[[b]] lt[[a,b]] ht[[a,b]],{a,4},{b,4}]],
    {pair,pairs}];
  result=AssociationThread[keys,ordered];
  tvalue=FullSimplify[mass^2-invariant/2 (1-beta cosine)];
  <|"gamma5_algebra_passed"->algebra,"mode"->mode,
    "costheta"->cosine,"mass"->mass,"s"->invariant,"mz"->mz,"sw2"->sw2,
    "t"->tvalue,"u"->2mass^2-invariant-tvalue,"momenta"->p,
    "electron_chiral_couplings"->electron,"top_chiral_couplings"->top,
    "contributions"->result,"total"->FullSimplify[Total[ordered]]|>
];
