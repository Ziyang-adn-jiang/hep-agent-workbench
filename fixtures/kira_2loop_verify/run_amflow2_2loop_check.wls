(* Independent AMFlow2 two-loop (L = 2) master integral evaluator across D0 in {4, 6, 8}
   using unscaled exact rational kinematics in GeV and Theorem 1 raw ABISS measure conversion:
     I_ABISS^(2, D0)(n) = (I * Pi^((D0 - 2*eps)/2))^2 * I_AMF^(2, D0)(n)
                        = -Pi^(D0 - 2*eps) * I_AMF^(2, D0)(n).
   Exports `amflow2_2loop_values.wl` and `amflow2_2loop_report.json`. *)

$AllowInternet = False;
$HistoryLength = 0;
a2Start = AbsoluteTime[];

a2ReadRawJSON[path_String] := Module[{res, txt},
  If[!FileExistsQ[path], Return[$Failed]];
  res = Quiet[Check[Developer`ReadRawJSONFile[path], $Failed]];
  If[AssociationQ[res] || ListQ[res], Return[res]];
  txt = Quiet[Check[ReadString[path], $Failed]];
  If[StringQ[txt] && NameQ["Developer`ReadRawJSONString"],
    res = Quiet[Check[Developer`ReadRawJSONString[txt], $Failed]];
    If[AssociationQ[res] || ListQ[res], Return[res]]
  ];
  Quiet[Check[Import[path, "RawJSON"], $Failed]]
];

a2WriteRawJSON[path_String, data_] := Module[{dir = DirectoryName[path]},
  If[StringQ[dir] && StringLength[dir] > 0 && !DirectoryQ[dir],
    CreateDirectory[dir, CreateIntermediateDirectories -> True]
  ];
  Export[path, data, "RawJSON"]
];

a2Str[x_] := ToString[x, InputForm, PageWidth -> Infinity];

a2FormatReal[x_, digits_Integer:40] := Module[{nx},
  If[TrueQ[x == 0], Return["0"]];
  nx = N[x, Max[digits + 12, 55]];
  If[TrueQ[Abs[nx] == 0], Return["0"]];
  StringTrim[ToString[NumberForm[nx, digits, ExponentFunction -> (Null &)], OutputForm]]
];

a2FormatComplex[z_, digits_Integer:40] := <|
  "real" -> a2FormatReal[Re[z], digits],
  "imaginary" -> a2FormatReal[Im[z], digits]
|>;

a2ReqPath = Environment["HEP_AMFLOW2_2L_REQUEST"];
a2OutDir = Environment["HEP_AMFLOW2_2L_OUT"];
a2ExplicitRepPath = Environment["HEP_AMFLOW2_2L_REPORT"];
a2PkgPath = Environment["HEP_AMFLOW2_PATH"];
If[!StringQ[a2PkgPath] || StringLength[a2PkgPath] == 0,
  a2PkgPath = Environment["HEP_AMFLOW_PACKAGE"]
];
If[!StringQ[a2PkgPath] || StringLength[a2PkgPath] == 0,
  a2PkgPath = If[StringQ[Environment["HEP_AGENT_ROOT"]] && StringLength[Environment["HEP_AGENT_ROOT"]] > 0,
    FileNameJoin[{Environment["HEP_AGENT_ROOT"], "vendor/amflow2_boundary/AMFlow.m"}],
    "/opt/hep/amflow2/AMFlow.m"
  ]
];

If[(!StringQ[a2ReqPath] || StringLength[a2ReqPath] == 0) && Length[$ScriptCommandLine] >= 2,
  a2ReqPath = $ScriptCommandLine[[2]]
];
If[(!StringQ[a2OutDir] || StringLength[a2OutDir] == 0) && StringQ[a2ReqPath] && StringLength[a2ReqPath] > 0,
  a2OutDir = DirectoryName[ExpandFileName[a2ReqPath]]
];
If[!StringQ[a2OutDir] || StringLength[a2OutDir] == 0,
  Print["ERROR: HEP_AMFLOW2_2L_OUT or HEP_AMFLOW2_2L_REQUEST is required."];
  Exit[2]
];
If[!DirectoryQ[a2OutDir], CreateDirectory[a2OutDir, CreateIntermediateDirectories -> True]];

a2ValuesPath = FileNameJoin[{a2OutDir, "amflow2_2loop_values.wl"}];
a2ReportPath = FileNameJoin[{a2OutDir, "amflow2_2loop_report.json"}];

a2Report = <|
  "schema_version" -> "wg1_amflow2_2loop_eval_v1",
  "passed" -> False,
  "amflow_package" -> a2PkgPath,
  "checks" -> {}
|>;

a2AddCheck[name_String, ok_] := (
  a2Report["checks"] = Append[a2Report["checks"], <|"name" -> name, "passed" -> TrueQ[ok]|>]
);

a2WriteReport[] := (
  a2Report["elapsed_seconds"] = N[AbsoluteTime[] - a2Start];
  a2WriteRawJSON[a2ReportPath, a2Report];
  If[StringQ[a2ExplicitRepPath] && StringLength[a2ExplicitRepPath] > 0 &&
     ExpandFileName[a2ExplicitRepPath] =!= ExpandFileName[a2ReportPath],
    a2WriteRawJSON[a2ExplicitRepPath, a2Report]
  ];
);

a2Fail[msg_String] := (
  a2Report["error"] = msg;
  a2WriteReport[];
  Print["AMFLOW2_2L_ERROR: ", msg];
  Exit[2]
);

If[!StringQ[a2ReqPath] || !FileExistsQ[a2ReqPath],
  a2Fail["AMFlow2 2-loop request JSON missing: " <> ToString[a2ReqPath]]
];
a2Req = a2ReadRawJSON[a2ReqPath];
If[!AssociationQ[a2Req],
  a2Fail["Invalid JSON object in HEP_AMFLOW2_2L_REQUEST: " <> a2ReqPath]
];

If[!FileExistsQ[a2PkgPath],
  a2Fail["AMFlow2 package not found at: " <> a2PkgPath]
];

a2ParseExpr[val_] := Which[
  IntegerQ[val] || Head[val] === Rational, val,
  MachineNumberQ[val], Rationalize[val, 0],
  NumericQ[val], val,
  StringQ[val],
    Block[{$Context = "Global`", $ContextPath = {"System`", "Global`"}},
      ToExpression[StringTrim[val], InputForm]
    ],
  True, $Failed
];

CheckAbort[
  Get[a2PkgPath];
  If[StringQ[Environment["HEP_STRICT_DESOLVER"]] && FileExistsQ[Environment["HEP_STRICT_DESOLVER"]],
    AMFlow`Private`$DESolverPath = Environment["HEP_STRICT_DESOLVER"]
  ];
  If[StringQ[Environment["HEP_WOLFRAM_KERNEL"]] && StringLength[Environment["HEP_WOLFRAM_KERNEL"]] > 0,
    AMFlow`Private`$WolframPath = Environment["HEP_WOLFRAM_KERNEL"]
  ];

  a2OptNames = First /@ Options[AMFlow`SetAMFOptions];
  If[MemberQ[a2OptNames, "IBP"],
    AMFlow`SetAMFOptions["IBP" -> "Kira", "DESolver" -> "CPP"],
    If[NameQ["AMFlow`SetReductionOptions"],
      AMFlow`SetReductionOptions["IBPReducer" -> "Kira", "BlackBoxDot" -> 1]
    ];
    If[NameQ["AMFlow`SetReducerOptions"],
      AMFlow`SetReducerOptions["ReductionMode" -> "Kira"]
    ];
    AMFlow`SetAMFOptions["DESolver" -> "CPP"]
  ];
  If[MemberQ[a2OptNames, "UseCache"],
    AMFlow`SetAMFOptions["UseCache" -> TrueQ[Lookup[a2Req, "use_cache", False]]]
  ];
  If[MemberQ[a2OptNames, "SplitTarget"],
    AMFlow`SetAMFOptions["SplitTarget" -> False]
  ];
  If[MemberQ[a2OptNames, "ChopPre"],
    AMFlow`SetAMFOptions["ChopPre" -> 70]
  ];

  (* Under -noinit / WOLFRAMINIT, WSTP LaunchKernels subkernels cannot connect; force NThread=1 *)
  a2NThread = If[StringQ[Environment["WOLFRAMINIT"]] && StringLength[Environment["WOLFRAMINIT"]] > 0,
    1,
    Max[1, Min[4, Round[Lookup[a2Req, "n_thread", 1]]]]
  ];
  AMFlow`AMFlowInfo["NThread"] = a2NThread;

  a2PrecisionGoal = Max[15, Round[Lookup[a2Req, "precision_goal", 40]]];
  a2ActiveD0s = Lookup[a2Req, "active_d0s", {4, 6}];
  a2ScaledByMass = TrueQ[Lookup[a2Req, "momentum_scaled_by_mass", False]];

  (* Verify Theorem 1 L=2 measure identity algebraically *)
  a2Thm1OK = AllTrue[{4, 6, 8},
    (Simplify[(I * Pi^((# - 2*Global`eps)/2))^2 + Pi^(# - 2*Global`eps)] === 0) &
  ];
  a2AddCheck["theorem1_l2_measure_minus_pi_pow_d0_minus_2eps", a2Thm1OK];

  a2ParseMasterIndices[entry_] := Module[{parsed},
    If[ListQ[entry] && AllTrue[entry, IntegerQ], Return[entry]];
    parsed = If[StringQ[entry], a2ParseExpr[entry], entry];
    Which[
      MatchQ[parsed, u_Symbol[_, _List, idx__Integer] /; SymbolName[Unevaluated[u]] === "userIntegral"],
        Drop[List @@ parsed, 2],
      MatchQ[parsed, jSym_Symbol[_, idx__Integer] /; SymbolName[Unevaluated[jSym]] === "j"],
        Rest[List @@ parsed],
      MatchQ[parsed, _Symbol[idx__Integer]],
        List @@ parsed,
      True,
        a2Fail["Cannot parse master integral indices from: " <> a2Str[entry]]
    ]
  ];

  a2CanonEps[expr_] := expr /. {
    (s_Symbol /; Context[Unevaluated[s]] =!= "System`" &&
      MemberQ[{"eps", "\[Epsilon]"}, SymbolName[Unevaluated[s]]]) :> Global`eps
  };

  a2Families = If[KeyExistsQ[a2Req, "families"] && ListQ[a2Req["families"]],
    a2Req["families"],
    {a2Req}
  ];

  a2AbissRulesByD0 = AssociationMap[({} &) , a2ActiveD0s];
  a2AmfRawRulesByD0 = AssociationMap[({} &) , a2ActiveD0s];
  a2FamilyReports = {};
  a2JHead = If[NameQ["AMFlow`Private`$JHead"], AMFlow`Private`$JHead, Symbol["Global`j"]];

  Do[
    Module[
      {rawFamStr, famParts, nativeFamName, massStrs, nativeFamSym, nativeMassSyms, amfFamClean, amfFamSym,
       loopStrs, loopSyms, loopOrder, epsOrder, maxLaurentPow, legStrs, legSyms,
       kinAssoc, s0, t0, mb0, mQ0, cos0, beta0, numRulesList = {}, extraMassSqRules = {},
       propMomStrs, propMassStrs, amfProps, mItem, mSqSym, mVal, replRules,
       mastersByD0Assoc, famD0Summaries = {}, famStart = AbsoluteTime[]},

      rawFamStr = Lookup[famSpec, "family_name", "BOX$C1$37"];
      If[!KeyExistsQ[famSpec, "family_masses"] && StringContainsQ[rawFamStr, "_"],
        famParts = StringSplit[rawFamStr, "_"];
        nativeFamName = First[famParts];
        massStrs = Rest[famParts];
        ,
        nativeFamName = rawFamStr;
        massStrs = Lookup[famSpec, "family_masses", {"mb"}];
      ];
      nativeFamSym = Symbol["Global`" <> nativeFamName];
      nativeMassSyms = (
        If[IntegerQ[#] || StringMatchQ[ToString[#], DigitCharacter ..],
          ToExpression[ToString[#]],
          Symbol["Global`" <> ToString[#]]] &
      ) /@ massStrs;
      amfFamClean = "amf" <> StringReplace[nativeFamName, {"$" -> "S", "_" -> "U", "-" -> "M"}] <> "F" <> ToString[fIdx];
      amfFamSym = Symbol["Global`" <> amfFamClean];

      loopStrs = Lookup[famSpec, "loop_momenta", Lookup[a2Req, "loop_momenta", {"q1", "q2"}]];
      loopSyms = (Symbol["Global`" <> ToString[#]] &) /@ loopStrs;
      loopOrder = Length[loopSyms];
      epsOrder = Round[Lookup[famSpec, "eps_order", Lookup[a2Req, "eps_order", 2*loopOrder + 4]]];
      maxLaurentPow = epsOrder - 2*loopOrder;

      legStrs = Lookup[famSpec, "external_legs", Lookup[a2Req, "external_legs", {"p1", "p2", "p3"}]];
      legSyms = (Symbol["Global`" <> ToString[#]] &) /@ legStrs;

      kinAssoc = Lookup[famSpec, "numeric_point", Lookup[a2Req, "numeric_point", Lookup[a2Req, "kinematics", <||>]]];
      mb0 = If[KeyExistsQ[kinAssoc, "mb"], a2ParseExpr[kinAssoc["mb"]], 209/50];
      mQ0 = Which[
        KeyExistsQ[kinAssoc, "mQ"], a2ParseExpr[kinAssoc["mQ"]],
        KeyExistsQ[kinAssoc, "mt"] && MemberQ[massStrs, "mt"], a2ParseExpr[kinAssoc["mt"]],
        True, mb0
      ];
      s0 = If[KeyExistsQ[kinAssoc, "s"], a2ParseExpr[kinAssoc["s"]], 8*(mQ0^2)];
      If[KeyExistsQ[kinAssoc, "t"],
        t0 = a2ParseExpr[kinAssoc["t"]],
        cos0 = Which[
          KeyExistsQ[kinAssoc, "cos_theta"], a2ParseExpr[kinAssoc["cos_theta"]],
          KeyExistsQ[kinAssoc, "theta"], Cos[a2ParseExpr[kinAssoc["theta"]]],
          True, 1/3
        ];
        beta0 = Sqrt[1 - 4*(mQ0^2)/s0];
        t0 = Simplify[mQ0^2 - (s0/2)*(1 - beta0*cos0)];
        If[!NumericQ[t0], a2Fail["Invalid kinematic point for t0: " <> a2Str[t0]]];
        If[!(IntegerQ[t0] || Head[t0] === Rational),
          t0 = Rationalize[N[t0, 85], 10^-65]
        ];
      ];

      numRulesList = {
        Global`s -> If[a2ScaledByMass, Simplify[s0/(mQ0^2)], s0],
        Global`t -> If[a2ScaledByMass, Simplify[t0/(mQ0^2)], t0],
        Global`msq -> If[a2ScaledByMass, 1, Simplify[mQ0^2]],
        Global`mbsq -> If[a2ScaledByMass, Simplify[(mb0/mQ0)^2], Simplify[mb0^2]],
        Global`mb -> If[a2ScaledByMass, Simplify[mb0/mQ0], mb0]
      };
      KeyValueMap[
        Function[{k, v},
          If[!MemberQ[{"s", "t", "theta", "cos_theta", "mb", "mQ"}, k],
            mVal = a2ParseExpr[v];
            AppendTo[numRulesList, Symbol["Global`" <> k] -> mVal];
            AppendTo[numRulesList, Symbol["Global`" <> k <> "sq"] -> Simplify[mVal^2]];
          ]
        ],
        kinAssoc
      ];

      If[KeyExistsQ[famSpec, "amflow_propagators"],
        amfProps = (a2ParseExpr[#] /. Global`p4 -> Global`p1 + Global`p2 - Global`p3) & /@ famSpec["amflow_propagators"],
        propMomStrs = Lookup[famSpec, "propagators", Lookup[famSpec, "propagator_momenta", {}]];
        If[KeyExistsQ[famSpec, "propagator_masses_sq"],
          propMassSqStrs = famSpec["propagator_masses_sq"];
          If[propMomStrs === {} || Length[propMomStrs] =!= Length[propMassSqStrs],
            a2Fail["Propagator momenta/propagator_masses_sq missing or mismatched for family " <> nativeFamName]
          ];
          amfProps = Table[
            mSqRaw = a2ParseExpr[propMassSqStrs[[pIdx]]] /. {
              Global`mb^2 -> Global`mbsq,
              Global`mt^2 -> Global`mtsq,
              Global`mz^2 -> Global`mzsq,
              Global`mw^2 -> Global`mwsq,
              Global`mh^2 -> Global`mhsq
            };
            Expand[(a2ParseExpr[propMomStrs[[pIdx]]] /. Global`p4 -> Global`p1 + Global`p2 - Global`p3)^2] - mSqRaw,
            {pIdx, Length[propMomStrs]}
          ];
          ,
          propMassStrs = Lookup[famSpec, "masses", Lookup[famSpec, "propagator_masses", ConstantArray["0", Length[propMomStrs]]]];
          If[propMomStrs === {} || Length[propMomStrs] =!= Length[propMassStrs],
            a2Fail["Propagator momenta/masses missing or mismatched for family " <> nativeFamName]
          ];
          amfProps = Table[
            mItem = ToString[propMassStrs[[pIdx]]];
            Expand[(a2ParseExpr[propMomStrs[[pIdx]]] /. Global`p4 -> Global`p1 + Global`p2 - Global`p3)^2] -
              If[mItem === "0", 0, Symbol["Global`" <> mItem <> "sq"]],
            {pIdx, Length[propMomStrs]}
          ];
        ];
      ];

      replRules = If[KeyExistsQ[famSpec, "replacement_rules"],
        KeyValueMap[(a2ParseExpr[#1] -> a2ParseExpr[#2]) &, famSpec["replacement_rules"]],
        {
          Global`p1^2 -> 0,
          Global`p2^2 -> 0,
          Global`p3^2 -> Global`msq,
          (Global`p1 + Global`p2)^2 -> Global`s,
          (Global`p1 - Global`p3)^2 -> Global`t,
          (Global`p2 - Global`p3)^2 -> 2*Global`msq - Global`s - Global`t
        }
      ];

      mastersByD0Assoc = Lookup[famSpec, "masters_by_d0", <||>];

      Do[
        Module[
          {rawMList, idxTuples, jTargets, workSubDir, d0Start = AbsoluteTime[],
           sol, measureFactorExpr, measureSeries, d0AbissRules = {}, d0AmfRules = {},
           idxTuple, jKey, amfVal, scaleFactor, abissVal, uKey, finiteOK = True},

          rawMList = Which[
            AssociationQ[mastersByD0Assoc] && KeyExistsQ[mastersByD0Assoc, ToString[d0]],
              mastersByD0Assoc[ToString[d0]],
            AssociationQ[mastersByD0Assoc] && KeyExistsQ[mastersByD0Assoc, "dim" <> ToString[d0]],
              mastersByD0Assoc["dim" <> ToString[d0]],
            KeyExistsQ[famSpec, "active_master_integrals_d" <> ToString[d0]],
              famSpec["active_master_integrals_d" <> ToString[d0]],
            KeyExistsQ[famSpec, "masters"],
              famSpec["masters"],
            True,
              {}
          ];

          If[rawMList =!= {},
            idxTuples = a2ParseMasterIndices /@ rawMList;
            jTargets = (a2JHead[amfFamSym, Sequence @@ #] &) /@ idxTuples;

            workSubDir = FileNameJoin[{a2OutDir, "amflow_work", amfFamClean <> "_d" <> ToString[d0]}];
            If[!DirectoryQ[workSubDir], CreateDirectory[workSubDir, CreateIntermediateDirectories -> True]];
            SetDirectory[workSubDir];

            AMFlow`SetAMFOptions["D0" -> d0, "DESolver" -> "CPP"];
            AMFlow`AMFlowInfo["Family"] = amfFamSym;
            AMFlow`AMFlowInfo["Loop"] = loopSyms;
            AMFlow`AMFlowInfo["Leg"] = legSyms;
            AMFlow`AMFlowInfo["Conservation"] = {};
            AMFlow`AMFlowInfo["Replacement"] = replRules;
            AMFlow`AMFlowInfo["Propagator"] = amfProps;
            AMFlow`AMFlowInfo["Prescription"] = ConstantArray[1, loopOrder];
            AMFlow`AMFlowInfo["Numeric"] = numRulesList;
            AMFlow`AMFlowInfo["NThread"] = a2NThread;

            sol = AMFlow`SolveIntegrals[jTargets, a2PrecisionGoal, epsOrder];
            SetDirectory[a2OutDir];
            If[!ListQ[sol],
              a2Fail["AMFlow SolveIntegrals failed for " <> nativeFamName <> " at D0=" <> ToString[d0]]
            ];

            (* Theorem 1 Raw ABISS Minkowskian Measure Factor: (I * Pi^((D0 - 2*eps)/2))^L *)
            measureFactorExpr = (I * Pi^((d0 - 2*Global`eps)/2))^loopOrder;

            Do[
              idxTuple = idxTuples[[mIdx]];
              jKey = jTargets[[mIdx]];
              amfVal = a2CanonEps[jKey /. sol];
              If[!FreeQ[amfVal, a2JHead | Indeterminate | _DirectedInfinity | $Failed],
                finiteOK = False;
                a2Fail["Unresolved or non-finite AMFlow integral " <> a2Str[jKey] <> " at D0=" <> ToString[d0]]
              ];
              scaleFactor = If[a2ScaledByMass,
                (N[mQ0, Max[95, a2PrecisionGoal + 35]])^(loopOrder*(d0 - 2*Global`eps) - 2*Total[idxTuple]),
                1
              ];
              measureSeries = N[
                Normal[Series[measureFactorExpr * scaleFactor, {Global`eps, 0, epsOrder + 2}]],
                Max[95, a2PrecisionGoal + 35]
              ];
              abissVal = Expand[Normal[Series[measureSeries * amfVal, {Global`eps, 0, maxLaurentPow}]]];
              uKey = Global`userIntegral[nativeFamSym, nativeMassSyms, Sequence @@ idxTuple];
              AppendTo[d0AbissRules, uKey -> abissVal];
              AppendTo[d0AmfRules, Global`j[nativeFamSym, Sequence @@ idxTuple] -> amfVal];
            , {mIdx, Length[idxTuples]}];

            a2AbissRulesByD0[d0] = Join[a2AbissRulesByD0[d0], d0AbissRules];
            a2AmfRawRulesByD0[d0] = Join[a2AmfRawRulesByD0[d0], d0AmfRules];
            a2AddCheck[nativeFamName <> "_dim" <> ToString[d0] <> "_solved_finite", finiteOK];

            AppendTo[famD0Summaries, <|
              "d0" -> d0,
              "master_count" -> Length[idxTuples],
              "elapsed_seconds" -> N[AbsoluteTime[] - d0Start],
              "masters" -> Table[
                <|
                  "integral" -> a2Str[First[d0AbissRules[[mIdx]]]],
                  "orders" -> Table[
                    Join[<|"epsilon_power" -> pw|>,
                      a2FormatComplex[Coefficient[Last[d0AbissRules[[mIdx]]], Global`eps, pw], 35]
                    ],
                    {pw, Range[-2*loopOrder, maxLaurentPow]}
                  ]
                |>,
                {mIdx, Length[d0AbissRules]}
              ]
            |>];
          ];
        ];
      , {d0, a2ActiveD0s}];

      AppendTo[a2FamilyReports, <|
        "family_name" -> nativeFamName,
        "family_masses" -> (a2Str /@ nativeMassSyms),
        "loop_order" -> loopOrder,
        "precision_goal" -> a2PrecisionGoal,
        "eps_order" -> epsOrder,
        "momentum_scaled_by_mass" -> a2ScaledByMass,
        "measure_conversion" -> "I_ABISS(D0) = (I * Pi^((D0 - 2*eps)/2))^L * I_AMFlow(D0)",
        "elapsed_seconds" -> N[AbsoluteTime[] - famStart],
        "channels" -> famD0Summaries
      |>];
    ];
  , {fIdx, Length[a2Families]}, {famSpec, {a2Families[[fIdx]]}}];

  SetDirectory[a2OutDir];
  a2ExportAssoc = Join[
    a2AbissRulesByD0,
    <|"amflow_ipi_measure" -> a2AmfRawRulesByD0|>
  ];
  Put[a2ExportAssoc, a2ValuesPath];
  a2AddCheck["amflow2_values_exported", FileExistsQ[a2ValuesPath] && FileByteCount[a2ValuesPath] > 0];

  a2Report["values_wl_path"] = a2ValuesPath;
  a2Report["report_json_path"] = a2ReportPath;
  a2Report["active_d0s"] = a2ActiveD0s;
  a2Report["precision_goal"] = a2PrecisionGoal;
  a2Report["n_thread"] = a2NThread;
  a2Report["theorem1_measure_formula"] = "I_ABISS^(2, D0) = (I * Pi^((D0 - 2*eps)/2))^2 * I_AMF^(2, D0) = -Pi^(D0 - 2*eps) * I_AMF^(2, D0)";
  a2Report["families"] = a2FamilyReports;
  a2Report["passed"] = And @@ Lookup[a2Report["checks"], "passed"];
  a2WriteReport[];
  Exit[If[TrueQ[a2Report["passed"]], 0, 2]]
  ,
  a2Fail["AMFlow2 two-loop evaluation aborted unexpectedly."]
];
