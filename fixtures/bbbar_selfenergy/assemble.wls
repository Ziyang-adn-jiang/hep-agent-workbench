(* Pure one-loop tensor integration; no fitting to any target pole or CT. *)
$HistoryLength=0;
seStart=AbsoluteTime[];
seRoot=Environment["HEP_AGENT_ROOT"];
seSource=Environment["HEP_BB_SE_SOURCE"];
seOutput=Environment["HEP_BB_SE_OUTPUT"];
SetDirectory[seOutput];
Get[FileNameJoin[{If[StringQ[Environment["HEP_CODE_ROOT"]],Environment["HEP_CODE_ROOT"],seRoot],"fixtures/bbbar_selfenergy/integrate_reference.wl"}]];
seReport=<|"passed"->False,"checks"->{},"scope"->"Fresh internal self-energy ordered Born interference; includes vanishing scalar-vector mixings"|>;
seCheck[name_,x_]:=AppendTo[seReport["checks"],<|"name"->name,"passed"->TrueQ[x]|>];
seWrite[]:=(seReport["elapsed_seconds"]=N[AbsoluteTime[]-seStart];Export["assembly.json",seReport,"RawJSON"]);
seFail[x_]:=(seReport["error"]=x;seWrite[];Print[x];Exit[2]);
seProgress[x_]:=(Print["SE_ASSEMBLE ",x];Export["progress.json",<|"stage"->x,"elapsed_seconds"->N[AbsoluteTime[]-seStart]|>,"RawJSON"]);
seString[x_]:=ToString[N[x,45],InputForm];
seMasses={me->510998/1000000000,mm->10566/100000,ml->177686/100000,mt->17269/100,mb->418/100,
 mw->455053379865/5662350161-10973472751 I/10532049050,
 mwC->455053379865/5662350161+10973472751 I/10532049050,
 mz->411412685516/4512982949-12685777834 I/10172765829,
 mzC->411412685516/4512982949+12685777834 I/10172765829,mh->501/4};
seCW=cw->N[mw/mz/.seMasses,80];
seSW=sw->N[Sqrt[1-cw^2]/.seCW,80];
seAngles={seCW,seSW,cwC->Conjugate[cw/.seCW],swC->Conjugate[sw/.seSW]};
seCouplings=Get["/home/ziyanghuang/ABISS/Abiss-main/src/models/couplings_BGF.m"];
seKin={s->6561,t->-956,\[Mu]->1};
seNumeric[x_]:=N[x/.seCouplings/.seAngles/.seMasses/.seKin/.
 {IndexDelta[_,_]->1,CKM[_,_]->1,CKMC[_,_]->1,EL->1,GS->1},75];
seScalar[i_,j_]:=Which[i==1&&j==1,0,i==2&&j==2,0,i==3&&j==3,mb^2,
 Sort[{i,j}]=={1,2},s/2,Sort[{i,j}]=={1,3},(mb^2-t)/2,
 Sort[{i,j}]=={2,3},(s+t-mb^2)/2,True,seFail["Unknown external scalar product"]];
seAll=<||>;seBubbles=<||>;seIntegrals={};seZeros={};
seBubble[m0_,m1_,dim_,finite_]:=seBubble[m0,m1,dim,finite]=Module[{r,tests,err},
 seProgress["bubble_"<>ToString[{m0,m1,dim,finite},InputForm]];
 r=SEReferenceBubble[6561,m0^2/.seMasses,m1^2/.seMasses,dim,eps,
   "WorkingPrecision"->100,"Goal"->60,"FinitePart"->finite];
 If[!AssociationQ[r],seFail["Independent bubble evaluator rejected input: "<>ToString[r,InputForm]]];
 If[finite,
  tests=SEReferenceBubbleChecks[r,eps];
  err=Max[Flatten[Table[Abs[N[Coefficient[x,eps,k],70]],{x,Values[tests]},{k,{-1,0}}]]];
  seCheck["tensor denominator identities "<>ToString[{m0,m1,dim},InputForm],NumericQ[err]&&err<10^-45];
  If[!NumericQ[err]||!TrueQ[err<10^-45],seFail["Tensor identity failure: "<>ToString[tests,InputForm]]]
 ];
 AppendTo[seIntegrals,<|"masses"->ToString[{m0,m1},InputForm],"dimension"->dim,"finite_evaluated"->finite,
  "B0_pole"->seString[r["Pole"]["B0"]],
  "B0_finite"->If[finite,seString[r["Finite"]["B0"]],"not needed"]|>];
 r
];
seIntegrate[expr_,dim_]:=Module[{props,p,ds,n,numerator,vars={zQQ,zQ1,zQ2,zQ3},poly,coeffs,
 powers,coef,rank,indices,m0,m1,br,b,finiteNeeded,moment,value=0,tad,d0=dim-2eps},
 If[TrueQ[expr===0],Return[0]];
 props=DeleteDuplicates[Cases[expr,_PropList,{0,Infinity}]];
 If[Length[props]!=1,seFail["Expected exactly one propagator product"]];
 p=First[props];ds=List@@p;n=Length[ds];
 If[!MemberQ[{1,2},n],seFail["Unexpected propagator multiplicity "<>ToString[ds,InputForm]]];
 ds=SortBy[ds,If[#[[1]]===q1,0,1]&];
 If[ds[[1,1]]=!=q1||(n==2&&!TrueQ[Expand[ds[[2,1]]-(q1-p1-p2)]===0]),
  seFail["Unsupported actual bubble routing "<>ToString[ds,InputForm]]];
 m0=ds[[1,2]];m1=If[n==2,ds[[2,2]],m0];
 numerator=expr/.p->1;
 poly=Expand[numerator/.SPList->Times/.{SP[q1,q1]->zQQ,SP[p1,q1]->zQ1,
   SP[p2,q1]->zQ2,SP[p3,q1]->zQ3,SP[q1,p1]->zQ1,SP[q1,p2]->zQ2,
   SP[q1,p3]->zQ3}/.{d->4-2eps}];
 If[!FreeQ[poly,_SP|_SP4|_SPList|_PropList],seFail["Unresolved scalar product in numerator"]];
 If[!PolynomialQ[poly,vars],seFail["Nonpolynomial tensor numerator"]];
 coeffs=CoefficientRules[poly,vars];
 finiteNeeded=AnyTrue[coeffs,!TrueQ[Simplify[Last[#]/.eps->0]===0]&];
 If[n==2,
  br=seBubble[m0,m1,dim,finiteNeeded];
  b=If[finiteNeeded,br["Series"],Map[#/eps&,br["Pole"]]],
  tad=SEReferenceTadpole[m0^2/.seMasses,dim,eps]["Series"]
 ];
 Do[
  powers=First[term];coef=seNumeric[Last[term]];
  rank=powers.{2,1,1,1};
  If[rank>2,seFail["Tensor rank exceeds supported rank2"]];
  indices=Flatten[Table[ConstantArray[k,powers[[k+1]]],{k,3}]];
  moment=If[n==2,
    Which[rank==0,b["B0"],powers[[1]]==1,d0 b["B00"]+6561 b["B11"],
      rank==1,-6561 b["B1"]/2,
      rank==2,seNumeric[seScalar@@indices]b["B00"]+(6561^2/4)b["B11"]],
    Which[rank==0,tad,powers[[1]]==1,(m0^2/.seMasses)tad,
      rank==1,0,rank==2,seNumeric[seScalar@@indices](m0^2/.seMasses)tad/d0]
  ];
  value+=Normal[Series[coef moment,{eps,0,0}]],
 {term,coeffs}];
 value=Expand[N[value,65]];
 If[!And@@(NumericQ/@Table[Coefficient[value,eps,k],{k,{-1,0}}]),
  Put[value,"failed_expression.m"];seFail["Non-numeric integrated coefficient"]];
 value
];
Do[
 seFiles=FileNames["Contribution_*.m",FileNameJoin[{seSource,"interferences","dim"<>ToString[dim]}]];
 seCheck["all 270 dim"<>ToString[dim]<>" projection files present",Length[seFiles]==270];
 If[Length[seFiles]!=270,seFail["Incomplete projection input"]];
 seValues=<||>;
 Do[
  seName=FileBaseName[file];seProgress["D"<>ToString[dim]<>"_"<>seName];
  seExpr=Get[file];seValue=seIntegrate[seExpr,dim];
  seValues[seName]=seValue;
  If[TrueQ[seValue==0],AppendTo[seZeros,"D"<>ToString[dim]<>":"<>seName]],
 {file,seFiles}];
 seAll[ToString[dim]]=seValues;Put[seValues,"integrated_dim"<>ToString[dim]<>".m"],
{dim,{4,6,8}}];
seTotal=Total[Flatten[Values/@Values[seAll]]];
Put[seTotal,"selfenergy_series.m"];
seReport["result_summary"]=<|"process"->"e- e+ -> b bbar","point"-><|"s"->6561,"t"->-956,"mb"->"4.18"|>,
 "normalization"->"EL^6 stripped; initial spin average, fixed external colour, ordered A1 A0*, muR=1 GeV; no 2Re",
 "epsilon_minus1"->seString[Coefficient[seTotal,eps,-1]],"epsilon_zero"->seString[Coefficient[seTotal,eps,0]],
 "dimension_totals"->AssociationMap[seString[Total[Values[seAll[#]]]]&,Keys[seAll]],
 "integral_groups"->seIntegrals,"zero_channels"->seZeros|>;
seReport["passed"]=And@@Lookup[seReport["checks"],"passed"];
seWrite[];Exit[If[seReport["passed"],0,2]];
