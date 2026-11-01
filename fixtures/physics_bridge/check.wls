(* H13: the same generated graph, actual Kira coefficients, actual AMFlow data.
   No package loading and no new reduction/ODE jobs. Never Chop Laurent poles. *)
$HistoryLength = 0;
pbWork = Environment["HEP_BRIDGE_WORK"];
pbH6 = Environment["HEP_BRIDGE_H6_GENERATED"];
pbGrid = Environment["HEP_BRIDGE_GRID_WORK"];
pbRoot = Environment["HEP_AGENT_ROOT"];
pbReport = <|"passed" -> False, "checks" -> {}|>;
pbStr[x_] := ToString[x, InputForm];
pbError[a_, b_] := Abs[a-b]/Max[1, Abs[b]];
pbFail[msg_] := (pbReport["error"] = msg;
  Export[FileNameJoin[{pbWork,"mathematical_report.json"}], pbReport,"RawJSON"]; Exit[2]);
pbCheck[name_, value_] := (pbReport["checks"] = Append[pbReport["checks"],
  <|"name" -> name, "passed" -> TrueQ[value]|>]);
pbSource[path_, fragment_] := Module[{text, positions, start, line, matchingLine},
  text = Import[path,"Text"]; positions = StringPosition[text,fragment];
  If[positions === {}, pbFail["Missing normalization source evidence: "<>path]];
  start = positions[[1,1]];
  line = StringCount[StringTake[text,start-1],"\n"]+1;
  matchingLine = First[Select[StringSplit[text,"\n"],StringContainsQ[#,fragment]&]];
  <|"path" -> path, "line" -> line, "text" -> matchingLine|>];
pbReport["normalization_source"] = {
  pbSource[FileNameJoin[{pbRoot,"vendor","Abiss","Abiss.m"}], "\"PrefactorPerLoop\"-> 1/(I"],
  pbSource[FileNameJoin[{pbRoot,"vendor","Abiss","src","templates","template_AMFlow.m"}], "integrals[[i]]/prefactor"]};
pbReport["routing"] = <|
  "original_graph" -> FileNameJoin[{pbH6,"loop_feynarts.m"}],
  "before_shift" -> FileNameJoin[{pbH6,"interferences","dim4","no_shift","Contribution_1_1.m"}],
  "after_shift" -> FileNameJoin[{pbH6,"interferences","dim4","Contribution_1_1.m"}],
  "kinematics" -> FileNameJoin[{pbH6,"input","kinematics.m"}],
  "family" -> FileNameJoin[{pbH6,"input","integral_families.m"}],
  "shift" -> "k = q1+p1-p3; p4=p1+p2-p3",
  "physical_denominators" -> {"D4=k^2", "D2=(k+p3)^2-mt^2", "D3=(k-p4)^2-mt^2"},
  "auxiliary_denominator" -> "D1=q1^2 encodes a numerator ISP; not an additional physical line",
  "scope" -> "Denominator routing identity; the older export roundtrip starts after ABISS shifting, so this does not add an independent full-numerator shift audit"|>;
pbCheck["denominator_shift_momenta_exact", And @@ (TrueQ[Expand[#]===0]& /@ {
  q1+p1-p3-k /. k->q1+p1-p3,
  q1+p1-(k+p3) /. k->q1+p1-p3,
  q1-p2-(k-p4) /. {k->q1+p1-p3,p4->p1+p2-p3}})];

(* Explicit SU(3) generators T^a=lambda^a/2, including imaginary generators. *)
pbGenerators = {
 {{0,1,0},{1,0,0},{0,0,0}}, {{0,-I,0},{I,0,0},{0,0,0}},
 {{1,0,0},{0,-1,0},{0,0,0}}, {{0,0,1},{0,0,0},{1,0,0}},
 {{0,0,-I},{0,0,0},{I,0,0}}, {{0,0,0},{0,0,1},{0,1,0}},
 {{0,0,0},{0,0,-I},{0,I,0}}, DiagonalMatrix[{1,1,-2}]/Sqrt[3]}/2;
pbCF = Sum[pbGenerators[[a,1,c]] pbGenerators[[a,c,1]],{a,8},{c,3}];
pbCheck["explicit_fixed_color_CF", pbCF === 4/3];
pbReport["fixed_color_CF"] = pbStr[pbCF];
pbCoefficients = Get[FileNameJoin[{pbH6,"coefficients","dim4","Coefficients_1_1.m"}]];
pbMasters = Get[FileNameJoin[{pbH6,"coefficients","dim4","Masters.m"}]];
pbCheck["actual_master_order", pbMasters === {
  userIntegral[box$A1$6,{mt},0,1,0,0],userIntegral[box$A1$6,{mt},0,1,1,0]}];
If[Length[pbCoefficients]=!=2, pbFail["Expected two actual consumer coefficients."]];
pbFixed = pbCoefficients /. {SUNT[a_Integer,b_Integer,c_Integer] :> pbGenerators[[a,b,c]],
  d->4-2 eps, EL->1, GS->1, gAl->1, gAu->-2/3, \[Mu]->1};
(* All powers simplified here have positive real constant bases (2,4,Pi). *)
pbCommon = I 2^(2 eps) Pi^(-4+2 eps);
pbRational = Together[PowerExpand[#/pbCommon]]& /@ pbFixed;
If[!And@@(PolynomialQ[Numerator[#],eps] && PolynomialQ[Denominator[#],eps]& /@ pbRational),
  pbFail["Consumer rational prefactors could not be separated from the measure."]];
pbValuations = (Exponent[Numerator[#],eps,Min]-Exponent[Denominator[#],eps,Min])& /@ pbRational;
pbCheck["consumer_depth_covered_by_existing_MI_plus2", Min[pbValuations]>=-1];
If[Min[pbValuations]<-1, pbFail["This fixture expects at most a simple consumer-coefficient pole."]];
(* One loop: raw ABISS integral = i Pi^(d/2) times the normalized AMFlow MI.
   The existing graph coefficient already contains (2 Pi)^(-d). *)
pbEffective = -2^(2 eps) Pi^(-2+eps) pbRational;
pbCheck["normalization_conversion_exact",
  And@@(TrueQ[#===0]& /@ (Together[PowerExpand[#]]& /@
    (pbEffective-I Pi^(2-eps) pbFixed)))];
pbResidue = (Limit[eps #,eps->0]& /@ pbRational).{mt^2,1};
pbCheck["generic_apparent_double_pole_cancels", Together[pbResidue]===0];
pbReport["consumer_epsilon_valuations"] = pbValuations;
pbReport["required_MI_orders_for_finite_term"] = -pbValuations;
pbReport["conventions"] = <|"dimension"->"d=4-2 eps", "EL"->"1", "GS"->"1",
 "gAl"->"1", "gAu"->"-2/3", "renormalization_scale_mu_R"->"1",
 "normalization_conversion"->"I_ABISS_raw = i Pi^(2-eps) I_AMFlow_normalized",
 "external_color"->"fixed diagonal color 1; explicit CF=4/3; no extra Nc",
 "interference"->"ordered loop times Born conjugate, initial spins averaged; no extra 2 Re",
 "kinematics"->"Euclidean s<0, mt^2=grid mu, t=u=mt^2-s/2",
 "mu_distinction"->"Grid mu is mass squared, not ABISS renormalization scale"|>;
Put[<|"rational_consumer"->pbRational,"AMFlow_consumer"->pbEffective|>,
 FileNameJoin[{pbWork,"consumer_coefficients.wl"}]];
Print["BRIDGE_ADAPTER_READY valuations=",pbValuations];

pbManifest = Import[FileNameJoin[{pbGrid,"manifest.json"}],"RawJSON"];
{pbEpsList,pbWorkingPre,pbXOrder,pbExtra,pbLeading} = Get[FileNameJoin[{pbGrid,"config.wl"}]];
If[Length[pbEpsList]=!=12, pbFail["Use the accepted twelve-sample H8 baseline."]];
pbScale = First[pbEpsList];
pbVander = N[Table[(pbEpsList[[i]]/pbScale)^n,
 {i,Length[pbEpsList]},{n,0,Length[pbEpsList]-1}],pbWorkingPre];
pbFit[values_,leading_] := Module[{coeff},
 coeff=LinearSolve[pbVander,N[pbEpsList^(-leading) values,pbWorkingPre]];
 Sum[coeff[[n+1]]/pbScale^n eps^(n+leading),{n,0,Length[pbEpsList]-1}]];
pbParse[path_] := Module[{x=Get[path]},
 If[!MatchQ[x,{_?NumberQ,_?NumberQ}] || !FreeQ[x,Indeterminate|_DirectedInfinity],
   pbFail["Invalid actual AMFlow solution: "<>path]];x];
pbTad[e_,m_] := N[-Gamma[e-1] m^(1-e),110];
pbBub[e_,ss_,m_] := N[Gamma[e],110] NIntegrate[(m-ss z(1-z))^(-e),{z,0,1},
 WorkingPrecision->110,AccuracyGoal->85,PrecisionGoal->85];
pbPointReports = Table[Module[{id,ss,m,tt,consumer,coefficientSeries,samples,miFits,graphSamples,
 graphFit,convolution,refs,rawOracle,rawError,moments,refT,refB,oracleSeries,fitVsMI,fitVsOracle,
 miVsOracle,spurious,passed,outputPowers={-3,-2,-1,0}},
 id=point["point_id"];ss=ToExpression[point["s"]];m=ToExpression[point["mu"]];tt=m-ss/2;
 consumer=Together /@ (pbEffective/.{mt->Sqrt[m],s->ss,t->tt});
 If[!FreeQ[consumer, mt|s|t|d|EL|GS|gAl|gAu|_SUNT],pbFail["Unresolved consumer symbols."]];
 coefficientSeries=Normal[Series[#,{eps,0,2}]]& /@ consumer;
 samples=Transpose[pbParse /@ point["solutions"]];
 miFits=pbFit[#,-2]& /@ samples;
 graphSamples=Table[N[(consumer/.eps->pbEpsList[[i]]).samples[[All,i]],pbWorkingPre],
  {i,Length[pbEpsList]}];
 graphFit=pbFit[graphSamples,-3];
 convolution=Expand[coefficientSeries.miFits];
 refs={pbTad[#,m]& /@ pbEpsList,pbBub[#,ss,m]& /@ pbEpsList};
 rawOracle=Table[N[(consumer/.eps->pbEpsList[[i]]).refs[[All,i]],100],{i,Length[pbEpsList]}];
 rawError=Max[MapThread[pbError,{graphSamples,rawOracle}]];
 moments=Table[If[n==0,1,NIntegrate[Log[m-ss z(1-z)]^n,{z,0,1},
  WorkingPrecision->110,AccuracyGoal->85,PrecisionGoal->85]],{n,0,3}];
 refT=Normal[Series[-Gamma[eps-1]m^(1-eps),{eps,0,2}]];
 refB=Normal[Series[Normal[Series[Gamma[eps],{eps,0,2}]]
  Sum[(-eps)^n moments[[n+1]]/n!,{n,0,3}],{eps,0,2}]];
 oracleSeries=Expand[coefficientSeries.{refT,refB}];
 fitVsMI=Table[pbError[Coefficient[graphFit,eps,k],Coefficient[convolution,eps,k]],{k,{-1,0}}];
 fitVsOracle=Table[pbError[Coefficient[graphFit,eps,k],N[Coefficient[oracleSeries,eps,k],100]],{k,{-1,0}}];
 miVsOracle=Table[pbError[Coefficient[convolution,eps,k],N[Coefficient[oracleSeries,eps,k],100]],{k,{-1,0}}];
 spurious=Abs[Table[Coefficient[value,eps,k],{value,{graphFit,convolution,oracleSeries}},{k,{-3,-2}}]];
 passed=TrueQ[rawError<10^-40 && Max[Join[fitVsMI,fitVsOracle,miVsOracle]]<10^-20 &&
   Max[Flatten[N[spurious,100]]]<10^-25];
 Put[<|"actual_MI_samples"->samples,"unchopped_MI_fits"->miFits,
   "consumer"->consumer,"actual_graph_samples"->graphSamples,"sample_then_fit"->graphFit,
   "fit_MI_then_assemble"->convolution,"parameter_integral_assembly"->oracleSeries|>,
   FileNameJoin[{pbWork,"result_"<>id<>".wl"}]];
 Print["BRIDGE_POINT ",id," passed=",passed];
 <|"point_id"->id,"s"->pbStr[ss],"mt_squared"->pbStr[m],"t"->pbStr[tt],"passed"->passed,
  "max_finite_epsilon_normalized_error"->pbStr[N[rawError,12]],
  "compared_Laurent_powers"->{-1,0},
  "sample_fit_vs_MI_fit_errors"->(pbStr[N[#,12]]& /@ fitVsMI),
  "sample_fit_vs_parameter_oracle_errors"->(pbStr[N[#,12]]& /@ fitVsOracle),
  "MI_fit_vs_parameter_oracle_errors"->(pbStr[N[#,12]]& /@ miVsOracle),
  "unchopped_spurious_poles"->Map[pbStr[N[#,12]]&,spurious,{2}],
  "reported_powers"->outputPowers,
  "sample_fit_coefficients"->Table[pbStr[N[Coefficient[graphFit,eps,k],40]],{k,outputPowers}],
  "MI_fit_coefficients"->Table[pbStr[N[Coefficient[convolution,eps,k],40]],{k,outputPowers}],
  "parameter_oracle_coefficients"->Table[pbStr[N[Coefficient[oracleSeries,eps,k],40]],{k,outputPowers}]|>
],{point,pbManifest["points"]}];
pbReport["point_reports"]=pbPointReports;
pbReport["point_count"]=Length[pbPointReports];
pbReport["epsilon_sample_count"]=Length[pbEpsList];
pbReport["scope"]="Numerical assembly, epsilon depth and normalization adapter for the same generated graph; all routes share ABISS consumer coefficients";
pbReport["tolerances"]=<|"finite_epsilon"->"1e-40","finite_and_simple_pole_coefficients"->"1e-20","spurious_higher_poles"->"1e-25"|>;
pbCheck["three_assembly_routes_at_nine_points",Length[pbPointReports]===9 && And@@Lookup[pbPointReports,"passed"]];
pbReport["passed"]=And@@Lookup[pbReport["checks"],"passed"];
Export[FileNameJoin[{pbWork,"mathematical_report.json"}],pbReport,"RawJSON"];
If[TrueQ[pbReport["passed"]],Print["PHYSICS_BRIDGE_PASS"];Exit[0],Exit[2]];
