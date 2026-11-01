(* QCD form factors at the reference point, before spin/Born contraction.
   The massive on-shell triangle follows from the exact IBP identity
   (D-4) C0 = d B0(s,m2,m2)/d m2, with the derivative on both masses.
   The scalar PV measure is (2 Pi mu)^(2 eps)/(I Pi^2) times the raw d^Dq integral. *)
$HistoryLength=0;ffStart=AbsoluteTime[];ffRoot=Environment["HEP_AGENT_ROOT"];
ffWork=Environment["HEP_PROBE_DIR"];SetDirectory[ffWork];
Symbol["FeynArts`Discard"];
Get[ffRoot<>"/vendor/FeynArts-3.12/FeynArts.m"];
Get[ffRoot<>"/vendor/FormCalc-9.10/FormCalc.m"];
ffSource=ffRoot<>"/experiments/goal_5h_20261031/formfactor-scalar-a1/work/";
If[StringQ[Environment["HEP_FF_SOURCE"]],ffSource=Environment["HEP_FF_SOURCE"]<>"/"];
ffBorn=Get[ffSource<>"born_formfactors.m"];
ffLoop=Get[ffSource<>"qcd_scalar_formfactors.m"];
ffAbbr=Get[ffSource<>"all_abbreviations.m"];
ffMatKeys=DeleteDuplicates[Cases[{ffBorn,ffLoop},_Mat,Infinity]];
ffNames=Table[ffBasis[i],{i,Length[ffMatKeys]}];
ffBasisRules=Thread[ffMatKeys->ffNames];
ffBornExpr=(Plus@@ffBorn/.ffBasisRules);
ffLoopExpr=(Plus@@ffLoop/.ffBasisRules)//.ffAbbr;
ffDefinitions=Thread[ffNames->((ffMatKeys/.Mat->Identity)//.ffAbbr)];
(* Mat[F] and Mat[F SUN] denote the same spin basis for fixed external colour. *)
ffFixedColour[x_]:=x//.{(h_Symbol[a_,b_]/;MemberQ[{"IndexDelta","SUNT"},SymbolName[Unevaluated[h]]]):>1};
ffDefinitions=ffFixedColour[ffDefinitions];
ffUnique=DeleteDuplicates[Last/@ffDefinitions];
ffCanonical=Thread[First/@ffDefinitions->(ToExpression["ffB"<>ToString[First@First@Position[ffUnique,#]]]&/@(Last/@ffDefinitions))];
ffBornExpr=ffFixedColour[ffBornExpr/.ffCanonical];ffLoopExpr=ffFixedColour[ffLoopExpr/.ffCanonical];
ffBasis=Table[ToExpression["ffB"<>ToString[i]],{i,Length[ffUnique]}];
Put[Thread[ffBasis->ffUnique],"spinor_basis.m"];
ffMIsource="/mnt/WG1/j.fagnoni/AMFlow/NNLO/vtx/vtx1L1LCT/bbg+V+S1LCT/s_6561_t_minus_956/masters/MIs_rep.m";
ffMIs=Get[ffMIsource]/.\[Epsilon]->ffEta;
ffA=userIntegral[box$A1$6,{mb},0,1,0,0]/.ffMIs;
ffBub=userIntegral[box$A1$6,{mb},0,1,1,0]/.ffMIs;
ffM=209/50;ffS=6561;
ffTri=((1-2ffEta)ffBub-(1-ffEta)ffA/ffM^2)/(ffEta(ffS-4ffM^2));
ffOnshell=(1-ffEta)ffA/(ffM^2(1-2ffEta));
ffMeasure=(2Pi)^(2ffEta)/(I Pi^2);
ffPVRules={A0[MB2]->ffA ffMeasure,
 B0i[bb0,MB2,0,MB2]->ffOnshell ffMeasure,
 B0i[bb0,S,MB2,MB2]->ffBub ffMeasure,
 C0i[cc0,MB2,S,MB2,0,MB2,MB2]->ffTri ffMeasure};
ffCouplings=Get["/home/ziyanghuang/ABISS/Abiss-main/src/models/couplings_BGF.m"];
ffMasses={mb->ffM,mt->17269/100,
 mw->455053379865/5662350161-10973472751 I/10532049050,
 mz->411412685516/4512982949-12685777834 I/10172765829,mh->501/4};
ffAngles={cw->(mw/mz/.ffMasses),sw->Sqrt[1-(mw/mz)^2/.ffMasses]};
ffPoint={S->ffS,MB2->ffM^2,MB->ffM,MZ2->(mz^2/.ffMasses),Alfa->1/(4Pi),Alfas->1/(4Pi),Finite->1};
ffPhysical[x_]:=(x/.ffCouplings/.ffAngles/.ffMasses/.ffPoint)/.
 {Den[p_,m_]:>1/(p-m),Den[p_,m_,n_]:>(p-m)^(-n),
  (h_Symbol[y_]/;SymbolName[Unevaluated[h]]=="IGram"):>1/y};
ffBare=Normal[Series[N[ffPhysical[ffLoopExpr/.ffPVRules],70],{ffEta,0,0}]];
ffBornNumeric=N[ffPhysical[ffBornExpr],70];
(* Keep the numerical CT library's coupling symbols outside FormCalc's
   GS^2 -> 4 Pi Alfas definitions until the QCD channel is extracted. *)
ffCTRules=Block[{$ContextPath={"System`"},$Context="BBbarRawCT`"},
 Get["/mnt/WG1/j.fagnoni/OS_CT_reps/1LCT_BFM/EW+QCD/1LCT_EW+QCD.m"]];
ffCTRaw=Last@SelectFirst[ffCTRules,
 (SymbolName[Head[First[#]]]=="dZfL1"&&List@@First[#]==={4,3,3})&];
ffGSSymbol=SelectFirst[DeleteDuplicates[Cases[ffCTRaw,_Symbol,Infinity]],SymbolName[#]=="GS"&];
ffCT=ffFixedColour[Coefficient[ffCTRaw,ffGSSymbol,2]]/.
 (z_Symbol/;SymbolName[z]=="\[Epsilon]"):>ffEta;
ffCT=ffCT/.(z_Symbol/;SymbolName[z]=="\[Mu]"):>1;
ffCT=Normal[Series[N[ffCT,70],{ffEta,0,0}]];
ffRenormalized=ffBare+ffCT ffBornNumeric;
ffCodeRoot=If[StringQ[Environment["HEP_CODE_ROOT"]],Environment["HEP_CODE_ROOT"],ffRoot];
Get[ffCodeRoot<>"/fixtures/bbbar_one_loop/ir_operator.wl"];
ffIRData=BBbarIRData[ffS,-956,ffM,1,ffEta];
Put[ffIRData,"ir_data.m"];
ffIR=ffIRData["QCD"]["minimal_poles"]/(16Pi^2);
ffRemainder=Normal[Series[ffRenormalized-ffIR ffBornNumeric,{ffEta,0,0}]];
ffCheckRows={
 <|"name"->"independent_QCD_field_counterterm_is_numeric_and_nonzero","passed"->
   NumericQ[Coefficient[ffCT,ffEta,-1]]&&!TrueQ[Coefficient[ffCT,ffEta,-1]==0]|>,
 <|"name"->"omitting_actual_field_CT_leaves_nonzero_IR_mismatch","passed"->
  AnyTrue[Coefficient[Coefficient[ffBare-ffIR ffBornNumeric,ffEta,-1],#]&/@ffBasis,
    (NumericQ[#]&&Abs[#]>10^-10)&]|>,
 <|"name"->"Born basis reconstructs the full nonzero amplitude","passed"->TrueQ[
  Expand[ffBornExpr-Total[Coefficient[ffBornExpr,#]#&/@ffBasis]]===0]&&
  AnyTrue[Coefficient[ffBornNumeric,#]&/@ffBasis,(NumericQ[#]&&!TrueQ[#==0])&]|>,
 <|"name"->"loop basis reconstructs the full amplitude","passed"->TrueQ[
  Expand[ffLoopExpr-Total[Coefficient[ffLoopExpr,#]#&/@ffBasis]]===0]|>,
 <|"name"->"finite form factors are numeric and nonzero","passed"->
  AllTrue[Coefficient[Coefficient[ffRemainder,ffEta,0],#]&/@ffBasis,NumericQ]&&
  AnyTrue[Coefficient[Coefficient[ffRemainder,ffEta,0],#]&/@ffBasis,(!TrueQ[#==0])&]|>};
ffCoefficients={};
ffNumber[x_]:=ToString[N[x,40],InputForm];
ffComplex[x_]:=<|"real"->ffNumber[Re[x]],"imaginary"->ffNumber[Im[x]]|>;
Do[Module[{b,r,scale},b=Coefficient[ffBornNumeric,basis];r=Coefficient[ffRemainder,basis];
 scale=Max[1,Abs[b]];
 Do[AppendTo[ffCheckRows,<|"name"->ToString[basis,InputForm]<>" subtracted epsilon^"<>ToString[k],
  "passed"->TrueQ[NumericQ[Coefficient[r,ffEta,k]]&&Abs[Coefficient[r,ffEta,k]]/scale<10^-20]|>],{k,{-2,-1}}];
 AppendTo[ffCoefficients,<|"basis"->ToString[basis,InputForm],"born"->ffComplex[b],
   "renormalized_pole"->ffComplex[Coefficient[Coefficient[ffRenormalized,basis],ffEta,-1]],
   "expected_IR_pole"->ffComplex[Coefficient[ffIR,ffEta,-1] b],
   "pole_residual"->ffComplex[Coefficient[r,ffEta,-1]],
   "finite"->ffComplex[Coefficient[r,ffEta,0]]|>]],{basis,ffBasis}];
Put[<|"born"->ffBornNumeric,"bare"->ffBare,"field_counterterm"->ffCT,
 "renormalized"->ffRenormalized,"subtracted"->ffRemainder,
 "basis"->Thread[ffBasis->ffUnique],"raw_triangle_IBP"->ffTri|>,"finite_formfactors.m"];
Export["probe_report.json",<|"passed"->And@@Lookup[ffCheckRows,"passed"],"checks"->ffCheckRows,
 "form_factors"->ffCoefficients,"master_source"->ffMIsource,"elapsed_seconds"->N[AbsoluteTime[]-ffStart],
 "scope"->"QCD uncontracted form factors with independent IR subtraction; spinor and Born-interference crosscheck pending",
 "stripped_couplings"->"Born EL^2, loop/remainder EL^2 GS^2; mu=1 GeV; fixed external colour"|>,"RawJSON"];
Exit[If[And@@Lookup[ffCheckRows,"passed"],0,2]];
