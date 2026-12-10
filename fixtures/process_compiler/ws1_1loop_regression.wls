(* WS-1 Universal 1-Loop UV & Quantum-Gauge (xi_Q = 1 <-> 2) Physics Regression (G1-4).
   - Driven purely by ProcessCalculationSpec v2 JSON + canonical_diagrams_manifest.json
     + clean-room SMbgfQCD_CMS_2Loop.mod + cms_2loop_ct_rules_xi{1,2}.m.
   - Zero process-name branches: external spin projection, external LSZ residue factors,
     and universal QED+QCD soft/collinear IR pole operators are derived purely from the
     dynamically introspected particle_introspection spin_class, mass_symbol, charge,
     and colour_dim fields in canonical_diagrams_manifest.json!
   - Verifies both UV pole residual (< 10^-60) and xi_Q = 1 <-> 2 gauge residual (< 10^-60),
     plus nontrivial bare gauge dependence (> 10^-8). *)

Get[FileNameJoin[{DirectoryName[$InputFileName], "ws1_common.wl"}]];

regStart = AbsoluteTime[];
reqPath = Environment["HEP_WS1_REG1L_REQ"];
repPath = Environment["HEP_WS1_REG1L_REP"];
If[(!StringQ[reqPath] || StringLength[reqPath] == 0) && Length[$ScriptCommandLine] >= 2, reqPath = $ScriptCommandLine[[2]]];
If[(!StringQ[repPath] || StringLength[repPath] == 0) && Length[$ScriptCommandLine] >= 3, repPath = $ScriptCommandLine[[3]]];

failReg[msg_String] := (
  If[StringQ[repPath] && StringLength[repPath] > 0,
    ws1WriteJSON[repPath, <|"request_sha256" -> If[AssociationQ[req], Lookup[req, "request_sha256", ""], ""],
      "i0_prescription" -> If[StringQ[i0PrescStr], i0PrescStr, ""],
      "spec_id" -> If[AssociationQ[spec], Lookup[spec, "spec_id", ""], ""],
      "spec_sha256" -> If[AssociationQ[req], Lookup[req, "spec_sha256", ""], ""], "passed" -> False, "error" -> msg, "elapsed_seconds" -> N[AbsoluteTime[] - regStart]|>]
  ];
  Print["WS1_REG1L_ERROR: ", msg];
  Exit[2]
);

If[!StringQ[reqPath] || !FileExistsQ[reqPath], failReg["Missing request JSON: " <> ToString[reqPath]]];
req = ws1ReadJSON[reqPath];
If[!AssociationQ[req], failReg["Invalid request JSON: " <> reqPath]];
spec = Lookup[req, "spec", $Failed];
If[!AssociationQ[spec], failReg["Request JSON missing valid 'spec'"]];
i0PrescStr = Lookup[Lookup[spec, "physics_scheme", <||>], "i0_prescription",
  Lookup[Lookup[spec, "kinematics", <||>], "i0_prescription", "+i0"]];
If[!MemberQ[{"+i0", "-i0"}, i0PrescStr], failReg["Invalid i0_prescription"]];
prescSign = If[i0PrescStr === "-i0", -1, 1];
manifest = ws1ReadJSON[Lookup[req, "manifest_path", ""]];
If[!AssociationQ[manifest], failReg["Invalid or missing manifest JSON"]];
scopeErr = ws1ValidateScopeBoundaries[spec, Lookup[manifest, "particle_introspection", {}]];
If[StringQ[scopeErr], failReg[scopeErr]];

workDir = ExpandFileName[Lookup[req, "work_dir", DirectoryName[ExpandFileName[reqPath]]]];
cacheDir = req["cache_dir"];
CreateDirectory[workDir, CreateIntermediateDirectories -> True];
CreateDirectory[cacheDir, CreateIntermediateDirectories -> True];

rt = ws1LoadRuntimeAndModel[
  req["abiss_m"],
  req["model_path"],
  req["generic_model_path"],
  FileNameJoin[{workDir, "abiss_reg_stage"}],
  Lookup[spec["physics_scheme"], "mass_scheme", "complex_mass_scheme"]
];
If[rt === $Failed, failReg["Failed to load clean-room model / Abiss runtime"]];

wp = Max[90, Round[Lookup[spec["precision_policy"], "working_digits", 95]]];
amfGoal = Max[70, Round[Lookup[spec["precision_policy"], "amflow_precision_goal", 75]]];
uvTol = N[ws1ParseExpr[StringReplace[Lookup[spec["precision_policy"], "uv_residual_tolerance", "1e-60"], {"e" -> "*^", "E" -> "*^"}]], 40];
gaugeTol = N[ws1ParseExpr[StringReplace[Lookup[spec["precision_policy"], "gauge_residual_tolerance", "1e-60"], {"e" -> "*^", "E" -> "*^"}]], 40];

(* Exact rational CMS masses & mu_R from ProcessCalculationSpec v2 *)
regMassExact = <||>;
KeyValueMap[(regMassExact[Symbol["Global`" <> #1]] = ws1ParseExpr[#2]) &, spec["physics_scheme"]["masses_GeV"]];
Module[{cwEx = Simplify[regMassExact[Global`mw] / regMassExact[Global`mz]], cw2Ex, sw2Ex},
  cw2Ex = Simplify[cwEx^2]; sw2Ex = Simplify[1 - cw2Ex];
  regMassExact[Global`cw] = cwEx; regMassExact[Global`cw2] = cw2Ex;
  regMassExact[Global`sw] = Sqrt[sw2Ex]; regMassExact[Global`sw2] = sw2Ex;
];
regMassNum = Association @ KeyValueMap[#1 -> N[#2, wp + 110] &, regMassExact];
regMuVal = ws1ParseExpr[Lookup[spec["physics_scheme"], "renormalization_scale_GeV", "1"]];

faMassToLower = {
  Global`MW -> Global`mw, Global`MZ -> Global`mz, Global`MH -> Global`mh,
  Global`ME -> Global`me, Global`MM -> Global`mm, Global`ML -> Global`ml,
  Global`MU -> Global`mu, Global`MD -> Global`md, Global`MC -> Global`mc,
  Global`MS -> Global`ms, Global`MB -> Global`mb, Global`MT -> Global`mt,
  Global`CW -> Global`cw, Global`SW -> Global`sw,
  FeynArts`MW -> Global`mw, FeynArts`MZ -> Global`mz, FeynArts`MH -> Global`mh,
  FeynArts`ME -> Global`me, FeynArts`MM -> Global`mm, FeynArts`ML -> Global`ml,
  FeynArts`MU -> Global`mu, FeynArts`MD -> Global`md, FeynArts`MC -> Global`mc,
  FeynArts`MS -> Global`ms, FeynArts`MB -> Global`mb, FeynArts`MT -> Global`mt,
  FeynArts`CW -> Global`cw, FeynArts`SW -> Global`sw
};

fmtMag[x_, digits_Integer:16] := Module[{nx},
  If[TrueQ[x === 0], Return["0"]];
  nx = Quiet[Check[N[Abs[x], Max[digits + 12, 85]], $Failed]];
  If[!NumericQ[nx], Return["NON_NUMERIC"]];
  If[TrueQ[nx === 0], Return["0"]];
  If[TrueQ[nx == 0],
    If[Accuracy[nx] >= 75, Return["0"], Return[ToString[CForm[N[10^(-Accuracy[nx]), 6]]]]]
  ];
  ToString[CForm[N[nx, digits]]]
];

loadCTRules[path_String] := Module[{raw},
  If[!FileExistsQ[path], failReg["Missing counterterm rules file: " <> path]];
  raw = Get[path];
  Which[
    AssociationQ[raw] && KeyExistsQ[raw, "rules_eps"], raw["rules_eps"],
    ListQ[raw], raw /. Global`\[Epsilon] -> Global`eps,
    True, failReg["Unsupported CT rules format in " <> path]
  ]
];

amfLoaded = False;
ensureAMFlow[] := If[!amfLoaded,
  Module[{amfPath = req["amflow_m"], kiraBin = req["kira_bin"], fermBin = req["fermat_bin"],
          strictDE = Environment["HEP_STRICT_DESOLVER"], origDE = Environment["HEP_ORIGINAL_DESOLVER"],
          wkPath = Environment["HEP_WOLFRAM_KERNEL"]},
    If[!FileExistsQ[amfPath], failReg["AMFlow.m missing: " <> amfPath]];
    Block[{$Context = "Global`", $ContextPath = {"System`", "Global`"}}, Get[amfPath]];
    If[StringQ[strictDE] && FileExistsQ[strictDE],
      AMFlow`Private`$DESolverPath = strictDE,
      If[StringQ[origDE] && FileExistsQ[origDE],
        AMFlow`Private`$DESolverPath = origDE
      ]
    ];
    If[StringQ[wkPath] && StringLength[wkPath] > 0,
      AMFlow`Private`$WolframPath = wkPath
    ];
    If[NameQ["Kira`$KiraExecutable"] && StringQ[kiraBin] && FileExistsQ[kiraBin], Kira`$KiraExecutable = kiraBin];
    If[NameQ["Kira`$FermatExecutable"] && StringQ[fermBin] && FileExistsQ[fermBin], Kira`$FermatExecutable = fermBin];
    Module[{optNames = First /@ Options[AMFlow`SetAMFOptions]},
      If[MemberQ[optNames, "IBP"],
        AMFlow`SetAMFOptions["IBP" -> "Kira", "DESolver" -> "CPP"],
        If[NameQ["AMFlow`SetReductionOptions"], AMFlow`SetReductionOptions["IBPReducer" -> "Kira", "BlackBoxDot" -> 1]];
        If[NameQ["AMFlow`SetReducerOptions"], AMFlow`SetReducerOptions["ReductionMode" -> "Kira"]];
        AMFlow`SetAMFOptions["DESolver" -> "CPP"]
      ];
      If[MemberQ[optNames, "UseCache"], AMFlow`SetAMFOptions["UseCache" -> False]];
      If[MemberQ[optNames, "SplitTarget"], AMFlow`SetAMFOptions["SplitTarget" -> False]];
      If[MemberQ[optNames, "ChopPre"], AMFlow`SetAMFOptions["ChopPre" -> Max[75, amfGoal]]];
    ];
    AMFlow`AMFlowInfo["NThread"] = 1;
    amfLoaded = True;
  ]
];

(* Exact denominator splitter, partial fractioning, color/generation sums, and Lorentz contraction *)
splitByDenominators[rawExpr_, momRules_List, zeroMeQ_:False] := Module[
  {ex, pdHead, normPD, pdList, pdVars, pdToVar, varToPair, exTag, rules, out = {}},
  If[TrueQ[rawExpr === 0], Return[{}]];
  normPD[m_, ms_] := Module[{m2 = Expand[m /. momRules], ms2 = ms /. faMassToLower},
    If[TrueQ[zeroMeQ], ms2 = ms2 /. {Global`me -> 0, Global`ME -> 0}];
    pdHead[m2, ms2]
  ];
  ex = rawExpr /. {(z_ /; ws1IsHead[z, "FeynAmpDenominator"]) :> (Times @@ (List @@ z))};
  ex = ex /. {
    (z_ /; ws1IsHead[z, "PropagatorDenominator"] && Length[z] == 2) :> normPD[z[[1]], z[[2]]],
    (z_ /; ws1IsHead[z, "PropagatorDenominator"] && Length[z] == 3) :> normPD[z[[1]], z[[2]]]^z[[3]]
  };
  pdList = DeleteDuplicates[Cases[ex, pdHead[_, _], {0, Infinity}]];
  If[Length[pdList] == 0, Return[{{{}, ex}}]];
  pdVars = Table[Unique["regPD"], {Length[pdList]}];
  pdToVar = Thread[pdList -> pdVars];
  varToPair = Association @ Table[pdVars[[i]] -> {pdList[[i, 1]], pdList[[i, 2]]}, {i, Length[pdList]}];
  exTag = Expand[ex /. pdToVar];
  rules = CoefficientRules[exTag, pdVars];
  Do[
    Module[{exps = First[r], coeff = Last[r], props = {}},
      Do[If[exps[[i]] > 0, Do[AppendTo[props, varToPair[pdVars[[i]]]], {exps[[i]]}]], {i, Length[pdVars]}];
      AppendTo[out, {props, coeff}];
    ],
    {r, rules}
  ];
  out
];

partialFractionProps[propList_List] := Module[{step},
  step[terms_List] := Module[{out = {}, changed = False},
    Do[
      Module[{c = t[[1]], ps = t[[2]], i, j, found = False},
        For[i = 1, i <= Length[ps] && !found, i++,
          For[j = i + 1, j <= Length[ps] && !found, j++,
            If[(Expand[ps[[i, 1]] - ps[[j, 1]]] === 0 || Expand[ps[[i, 1]] + ps[[j, 1]]] === 0) &&
               Simplify[ps[[i, 2]]^2 - ps[[j, 2]]^2] =!= 0,
              Module[{dm2 = Simplify[ps[[i, 2]]^2 - ps[[j, 2]]^2]},
                AppendTo[out, {c / dm2, Delete[ps, j]}];
                AppendTo[out, {-c / dm2, Delete[ps, i]}];
                found = True; changed = True;
              ]
            ]
          ]
        ];
        If[!found, AppendTo[out, t]];
      ],
      {t, terms}
    ];
    If[changed, step[out], out]
  ];
  step[{{1, propList}}]
];

su3Gens = {
  {{0, 1, 0}, {1, 0, 0}, {0, 0, 0}},
  {{0, -I, 0}, {I, 0, 0}, {0, 0, 0}},
  {{1, 0, 0}, {0, -1, 0}, {0, 0, 0}},
  {{0, 0, 1}, {0, 0, 0}, {1, 0, 0}},
  {{0, 0, -I}, {0, 0, 0}, {I, 0, 0}},
  {{0, 0, 0}, {0, 0, 1}, {0, 1, 0}},
  {{0, 0, 0}, {0, 0, -I}, {0, I, 0}},
  DiagonalMatrix[{1, 1, -2}] / Sqrt[3]
} / 2;

evalSumsAndColor[expr_] := Module[{res = expr, extSums, sums, applyCol, sumOne, pullCol},
  res = res /. {Global`o1 -> 1, Global`o2 -> 1};
  res = res //. {
    (z_ /; ws1IsHead[z, "IndexSum"] && Length[z] == 2 && ListQ[z[[2]]] && Length[z[[2]]] == 2 && IntegerQ[z[[2, 2]]]) :>
      Total[Table[z[[1]] /. z[[2, 1]] -> kk, {kk, 1, z[[2, 2]]}]]
  };
  res = res /. {
    (z_ /; ws1IsHead[z, "MQU"] && Length[z] == 1 && IntegerQ[z[[1]]]) :> {Global`mu, Global`mc, Global`mt}[[z[[1]]]],
    (z_ /; ws1IsHead[z, "MQD"] && Length[z] == 1 && IntegerQ[z[[1]]]) :> {Global`md, Global`ms, Global`mb}[[z[[1]]]],
    (z_ /; ws1IsHead[z, "MLE"] && Length[z] == 1 && IntegerQ[z[[1]]]) :> {Global`me, Global`mm, Global`ml}[[z[[1]]]]
  };
  applyCol[e_] := e /. {
    (z_ /; ws1IsHead[z, "CKM"] && Length[z] == 2) :> If[z[[1]] === z[[2]], 1, 0],
    (z_ /; ws1IsHead[z, "CKMC"] && Length[z] == 2) :> If[z[[1]] === z[[2]], 1, 0],
    (z_ /; ws1IsHead[z, "IndexDelta"] && Length[z] == 2) :>
      If[z[[1]] === z[[2]], 1, If[IntegerQ[z[[1]]] && IntegerQ[z[[2]]], 0, z]],
    (z_ /; ws1IsHead[z, "SUNT"] && Length[z] == 3 && IntegerQ[z[[1]]] && IntegerQ[z[[2]]] && IntegerQ[z[[3]]]) :>
      su3Gens[[z[[1]], z[[2]], z[[3]]]]
  };
  res = applyCol[res];
  res = res /. {
    a_. * FeynArts`NonCommutative[x__, Global`ChiralityProjector[-1]] +
    a_. * FeynArts`NonCommutative[x__, Global`ChiralityProjector[1]] :> a * FeynArts`NonCommutative[x]
  };
  pullCol[e_] := Module[{cPat},
    cPat = z_ /; (ws1IsHead[z, "SUNT"] || ws1IsHead[z, "SUNF"] || ws1IsHead[z, "IndexDelta"] || ws1IsHead[z, "CKM"] || ws1IsHead[z, "CKMC"]);
    e /. (h_ /; ws1IsHead[h, "MatrixTrace"] || ws1IsHead[h, "FermionChain"]) :>
      Module[{args = List @@ h, pref = 1, newArgs},
        newArgs = Table[
          If[FreeQ[a, cPat], a,
            Module[{cs = DeleteDuplicates[Cases[a, cPat, {0, Infinity}]], col},
              col = Collect[a, cs];
              If[Head[col] === Times,
                Module[{fs = List @@ col, cFs, rFs},
                  cFs = Select[fs, !FreeQ[#, cPat] && FreeQ[#, _FeynArts`NonCommutative | _Global`DiracMatrix | _Global`DiracSlash | _Global`ChiralityProjector | _FeynArts`DiracSpinor] &];
                  rFs = Select[fs, !MemberQ[cFs, #] &];
                  If[Length[cFs] > 0, pref *= Times @@ cFs; Times @@ rFs, col]
                ],
                col
              ]
            ]
          ],
          {a, args}
        ];
        pref * (Head[h] @@ newArgs)
      ]
  ];
  res = pullCol[res];
  extSums = DeleteDuplicates[Cases[res, (z_ /; ws1IsHead[z, "SumOver"] && Length[z] == 3) :> z[[1]], {0, Infinity}]];
  res = res /. (z_ /; ws1IsHead[z, "SumOver"] && Length[z] == 3) :> 1;
  If[Length[extSums] > 0, res = res /. Thread[extSums -> 1]];
  sums = DeleteDuplicates[Cases[res, (z_ /; ws1IsHead[z, "SumOver"] && Length[z] == 2 && IntegerQ[z[[2]]]) :> {z[[1]], z[[2]]}, {0, Infinity}]];
  sumOne[e_, idx_, n_Integer] := Module[{cleaned, fs, dep, indep},
    cleaned = e /. (z_ /; ws1IsHead[z, "SumOver"] && Length[z] == 2 && z[[1]] === idx && z[[2]] === n) :> 1;
    If[FreeQ[cleaned, idx], Return[n * cleaned]];
    If[Head[cleaned] === Times,
      fs = List @@ cleaned;
      dep = Times @@ Select[fs, !FreeQ[#, idx] &];
      indep = Times @@ Select[fs, FreeQ[#, idx] &];
      Return[indep * Total[Table[applyCol[dep /. idx -> k], {k, 1, n}]]]
    ];
    Total[Table[applyCol[cleaned /. idx -> k], {k, 1, n}]]
  ];
  Do[res = sumOne[res, g[[1]], g[[2]]]; If[TrueQ[res === 0], Break[]], {g, sums}];
  res = res /. (z_ /; ws1IsHead[z, "Index"] && Length[z] == 2 && Head[z[[1]]] === Symbol && SymbolName[z[[1]]] === "Colour") :> 1;
  res = applyCol[res];
  res = res /. {(z_ /; ws1IsHead[z, "SumOver"] && Length[z] == 2 && IntegerQ[z[[2]]]) :> z[[2]], (z_ /; ws1IsHead[z, "SumOver"]) :> 1};
  res = res /. {
    (FeynArts`Mass | Global`Mass)[FeynArts`F[1, {_}]] -> 0,
    (FeynArts`Mass | Global`Mass)[FeynArts`F[2, {1}]] -> Global`me,
    (FeynArts`Mass | Global`Mass)[FeynArts`F[2, {2}]] -> Global`mm,
    (FeynArts`Mass | Global`Mass)[FeynArts`F[2, {3}]] -> Global`ml,
    (FeynArts`Mass | Global`Mass)[FeynArts`F[3, {1}]] -> Global`mu,
    (FeynArts`Mass | Global`Mass)[FeynArts`F[3, {2}]] -> Global`mc,
    (FeynArts`Mass | Global`Mass)[FeynArts`F[3, {3}]] -> Global`mt,
    (FeynArts`Mass | Global`Mass)[FeynArts`F[4, {1}]] -> Global`md,
    (FeynArts`Mass | Global`Mass)[FeynArts`F[4, {2}]] -> Global`ms,
    (FeynArts`Mass | Global`Mass)[FeynArts`F[4, {3}]] -> Global`mb
  };
  res
];

lorentzIdxQ[z_] := ws1IsHead[z, "Index"] && Length[z] == 2 && Head[z[[1]]] === Symbol && SymbolName[z[[1]]] === "Lorentz";

finishLorentz[expr_, fastSubRules_List:{}] := With[{spS = ws1SP, epS = ws1EpSym, dS = ws1DimSym, muS = ws1MuSym, faInS = ws1AbissPrivSym["FAIn"]},
  Module[{y = expr, marker = Unique["regTr"], contractOneIdx, dummyIdxs, trIn},
    If[TrueQ[y === 0], Return[0]];
    contractOneIdx[eIn_, u_] := Module[{go},
      go[e_] := Which[
        FreeQ[e, u], e,
        Head[e] === Plus, go /@ e,
        Head[e] === Times, Module[{fs = List @@ e, dep, indep, expDep},
          dep = Select[fs, !FreeQ[#, u] &]; indep = Select[fs, FreeQ[#, u] &];
          expDep = Expand[Times @@ dep] /. {
            spS[u, u] :> Global`regDim,
            spS[u, a_] * spS[u, b_] :> spS[a, b],
            spS[u, a_]^2 :> spS[a, a]
          };
          If[Length[fastSubRules] > 0, expDep = expDep /. fastSubRules];
          (Times @@ indep) * expDep
        ],
        True, e /. {
          spS[u, u] :> Global`regDim,
          spS[u, a_] * spS[u, b_] :> spS[a, b],
          spS[u, a_]^2 :> spS[a, a]
        }
      ];
      go[eIn]
    ];
    y = y /. {
      Dot[a_, b_] :> spS[a, b],
      (z_ /; ws1IsHead[z, "ScalarProduct"] && Length[z] == 2) :> spS[z[[1]], z[[2]]],
      (z_ /; ws1IsHead[z, "FourVector"] && Length[z] == 2 && lorentzIdxQ[z[[2]]]) :>
        spS[z[[1]], {faInS[Last[z[[2]]]]}],
      (z_ /; ws1IsHead[z, "MetricTensor"] && Length[z] == 2 && lorentzIdxQ[z[[1]]] && lorentzIdxQ[z[[2]]]) :>
        spS[{faInS[Last[z[[1]]]]}, {faInS[Last[z[[2]]]]}]
    };
    trIn = If[$ws1IsOceaNNAbiss, ws1ToOceaNNAbissExpr[marker * y], marker * y];
    y = If[$ws1IsOceaNNAbiss, ws1AbissPrivSym["ComputeTrace"][trIn], ws1AbissSym["ComputeTrace"][trIn]] / marker;
    If[Length[fastSubRules] > 0, y = y /. fastSubRules];
    y = y /. {
      Dot[a_, b_] :> spS[a, b],
      (z_ /; ws1IsHead[z, "ScalarProduct"] && Length[z] == 2) :> spS[z[[1]], z[[2]]],
      (s_Symbol /; MemberQ[{"InactiveSP", "InactiveSP4", "SP4"}, SymbolName[Unevaluated[s]]]) :> spS,
      (s_Symbol /; MemberQ[{"InactiveEp", "Eps", "LeviCivita", "EpsTensor", "LC"}, SymbolName[Unevaluated[s]]]) :> epS
    };
    dummyIdxs = DeleteDuplicates[Cases[y, spS[u_List, _] | spS[_, u_List] :> u, Infinity]];
    Do[If[FreeQ[y, epS[___, u, ___]], y = contractOneIdx[y, u]], {u, dummyIdxs}];
    y = Expand[y];
    If[!FreeQ[y, epS],
      If[!FreeQ[y, Blank[epS] * Blank[epS]] || !FreeQ[y, Blank[epS]^2],
        y = y //. {
          epS[a1_, a2_, a3_, a4_] * epS[b1_, b2_, b3_, b4_] :>
            -Det[Table[spS[{a1, a2, a3, a4}[[ii]], {b1, b2, b3, b4}[[jj]]], {ii, 4}, {jj, 4}]],
          epS[a1_, a2_, a3_, a4_]^2 :>
            -Det[Table[spS[{a1, a2, a3, a4}[[ii]], {a1, a2, a3, a4}[[jj]]], {ii, 4}, {jj, 4}]]
        }
      ];
      y = y /. epS[___] :> 0;
    ];
    y = y /. {(s_Symbol /; MemberQ[{"InactiveSP", "InactiveSP4", "SP4"}, SymbolName[Unevaluated[s]]]) :> spS};
    If[Length[fastSubRules] > 0, y = y /. fastSubRules];
    y = Expand[y];
    If[!FreeQ[y, spS[_List, _]],
      y = y //. {
        spS[u_List, u_List] :> Global`regDim,
        spS[u_List, a_] * spS[u_List, b_] :> spS[a, b],
        spS[u_List, a_]^2 :> spS[a, a]
      }
    ];
    Expand[y /. {dS -> Global`regDim, muS -> Global`\[Mu], FeynArts`\[Mu] -> Global`\[Mu]}]
  ]
];

(* Exact 1-loop 1-point & 2-point IBP reducer + 105-digit analytic A0/B0 evaluator *)
reduceJ1[s_, m1_, m2_, a1_Integer, a2_Integer] := reduceJ1[s, m1, m2, a1, a2] = Module[
  {dV = Global`regDim, sV, m1s, m2s, eq1, eq2, j1p, j2p, sol},
  sV = Simplify[s /. Normal[regMassExact]];
  m1s = Simplify[m1^2 /. Normal[regMassExact]];
  m2s = Simplify[m2^2 /. Normal[regMassExact]];
  If[a1 <= 0 && a2 <= 0, Return[0]];
  If[a2 == 0,
    If[TrueQ[m1s == 0], Return[0]];
    If[a1 == 1, Return[Global`regA0[m1]]];
    Return[Together[((dV - 2*(a1 - 1))/(2*(a1 - 1)*m1s)) * reduceJ1[s, m1, m2, a1 - 1, 0]]]
  ];
  If[a1 == 0, Return[reduceJ1[s, m2, m1, a2, 0]]];
  If[a2 < 0,
    If[TrueQ[m1s == 0], Return[0]];
    Module[{n = -a2, delta = sV + m1s - m2s, d1Sym, poly},
      poly = Expand[Sum[
        Binomial[n, 2*r] * ((2*r)! / (r! * Pochhammer[dV/2, r])) * sV^r *
        (d1Sym + delta)^(n - 2*r) * (d1Sym + m1s)^r,
        {r, 0, Floor[n/2]}
      ]];
      Return[Together[Total[(Last[#] * reduceJ1[s, m1, m2, a1 - First[First[#]], 0] &) /@ CoefficientRules[poly, {d1Sym}]]]]
    ]
  ];
  If[a1 < 0, Return[reduceJ1[s, m2, m1, a2, a1]]];
  If[a1 == 1 && a2 == 1,
    If[TrueQ[sV == 0] && TrueQ[m1s == 0] && TrueQ[m2s == 0], Return[0]];
    If[TrueQ[sV == 0] && TrueQ[Simplify[m1s - m2s] === 0], Return[Together[((dV - 2)/(2*m1s)) * Global`regA0[m1]]]];
    If[TrueQ[sV == 0] && TrueQ[m2s == 0], Return[Together[Global`regA0[m1] / m1s]]];
    If[TrueQ[sV == 0] && TrueQ[m1s == 0], Return[Together[Global`regA0[m2] / m2s]]];
    If[TrueQ[sV == 0], Return[Together[(Global`regA0[m1] - Global`regA0[m2]) / (m1s - m2s)]]];
    Return[Global`regB0[sV, m1, m2]]
  ];
  If[a1 < a2, Return[reduceJ1[s, m2, m1, a2, a1]]];
  If[TrueQ[m1s == 0] && TrueQ[m2s == 0],
    If[TrueQ[sV == 0], Return[0]];
    Return[Together[(sV^(2 - a1 - a2)) *
      (Gamma[a1 + a2 - dV/2] * Gamma[dV/2 - a1] * Gamma[dV/2 - a2] / Gamma[dV - a1 - a2]) /
      (Gamma[2 - dV/2] * Gamma[dV/2 - 1]^2 / Gamma[dV - 2]) / (Gamma[a1] * Gamma[a2]) *
      Global`regB0[sV, 0, 0]]]
  ];
  If[TrueQ[sV == 0],
    If[TrueQ[Simplify[m1s - m2s] === 0], Return[reduceJ1[0, m1, 0, a1 + a2, 0]]];
    Return[Together[(reduceJ1[0, m1, m2, a1, a2 - 1] - reduceJ1[0, m1, m2, a1 - 1, a2]) / (m1s - m2s)]]
  ];
  If[TrueQ[m1s == 0] && TrueQ[Simplify[sV - m2s] === 0],
    Return[Together[(a2 * reduceJ1[s, m1, m2, a1 - 1, a2 + 1]) / (dV - 2*a1 - a2)]]
  ];
  If[TrueQ[m2s == 0] && TrueQ[Simplify[sV - m1s] === 0],
    Return[Together[((dV - 2*(a1 - 1) - a2) * reduceJ1[s, m1, m2, a1 - 1, a2] -
      a2 * reduceJ1[s, m1, m2, a1 - 2, a2 + 1]) / (2*(a1 - 1)*m1s)]]
  ];
  Module[{nu1 = a1 - 1, nu2 = a2},
    eq1 = (dV - 2*nu1 - nu2)*reduceJ1[s, m1, m2, nu1, nu2] - 2*nu1*m1s*j1p -
          nu2*(m1s + m2s - sV)*j2p - nu2*reduceJ1[s, m1, m2, nu1 - 1, nu2 + 1] == 0;
    eq2 = (dV - nu1 - 2*nu2)*reduceJ1[s, m1, m2, nu1, nu2] - 2*nu2*m2s*j2p -
          nu1*(m1s + m2s - sV)*j1p - nu1*reduceJ1[s, m1, m2, nu1 + 1, nu2 - 1] == 0;
    sol = Quiet[Solve[{eq1, eq2}, {j1p, j2p}]];
    If[ListQ[sol] && Length[sol] == 1, Together[j1p /. First[sol]], failReg["J1 IBP solve failed"]]
  ]
];

rawTadpoleSeries[mSq_, epsSym_, wpE_Integer:105, maxOrd_Integer:2] :=
  If[TrueQ[mSq == 0], 0,
    N[Normal[Series[-I * Pi^(2 - epsSym) * Gamma[epsSym - 1] * (N[mSq, wpE])^(1 - epsSym), {epsSym, 0, maxOrd}]], wpE]];

rawBubbleSeries[sIn_, m0In_, m1In_, epsSym_, wpE_Integer:105] := Module[
  {s, m0 = m0In, m1 = m1In, cEG, w, f21Series, beta, xm, xp, lxm, lxp, j1m, j1p, j2m, j2p,
   w1, li2w1, eta0, gCross, iCross, l0, m1Mom, m2Mom, delta, disc, r1, r2, crossLog2},
  crossLog2[aIn_, bIn_] := Module[{a = aIn, b = bIn, j1b, e0, gV},
    If[Re[a] < 0 && Re[b] > 1, Null,
      If[Re[b] < 0 && Re[a] > 1, {a, b} = {b, a},
        If[Abs[a - 1/2] > Abs[b - 1/2], {a, b} = {b, a}]]];
    If[a == b, Return[(1 - a)*Log[1 - 1/a]^2 - 2*(1 - a)*Log[1 - 1/a] + 2]];
    j1b = (1 - b)*Log[1 - 1/b] - 1;
    e0 = -Log[1 - a/(a - b)];
    gV = -e0*Log[1 - 1/a] + PolyLog[2, (a - 1)/(a - b)] - PolyLog[2, a/(a - b)];
    j1b*Log[1 - 1/a] + 2 - (1 - b)*Log[1 - 1/b] + a*Log[1 - 1/a] + (a - b)*gV
  ];
  If[TrueQ[m0 == 0] && !TrueQ[m1 == 0], {m0, m1} = {m1, m0}];
  s = If[TrueQ[sIn == 0], 0, N[sIn, wpE]];
  If[TrueQ[sIn == 0],
    If[TrueQ[m0 == 0] && TrueQ[m1 == 0], Return[0]];
    If[TrueQ[m1 == 0], Return[N[Normal[Series[rawTadpoleSeries[m0, epsSym, wpE, 2] / N[m0, wpE], {epsSym, 0, 1}]], wpE]]];
    If[TrueQ[m0 == m1], Return[N[Normal[Series[I*Pi^(2 - epsSym)*Gamma[epsSym]*(N[m0, wpE])^(-epsSym), {epsSym, 0, 1}]], wpE]]];
    Return[N[Normal[Series[(rawTadpoleSeries[m0, epsSym, wpE, 2] - rawTadpoleSeries[m1, epsSym, wpE, 2]) / N[m0 - m1, wpE], {epsSym, 0, 1}]], wpE]];
  ];
  If[TrueQ[m0 == 0] && TrueQ[m1 == 0],
    Return[N[Normal[Series[
      I*Pi^(2 - epsSym)*(Gamma[epsSym]*Gamma[1 - epsSym]^2/Gamma[2 - 2*epsSym]) *
      If[Im[s] == 0 && Re[s] < 0, (-s)^(-epsSym), s^(-epsSym)*Exp[I*Pi*epsSym]],
      {epsSym, 0, 1}]], wpE]]
  ];
  If[TrueQ[m1 == 0],
    m0 = N[m0, wpE];
    If[TrueQ[Chop[s - m0, 10^(-(wpE - 15))] == 0],
      Return[N[Normal[Series[I*Pi^(2 - epsSym)*(Gamma[epsSym]/(1 - 2*epsSym))*m0^(-epsSym), {epsSym, 0, 1}]], wpE]]];
    If[Abs[s] > Abs[m0],
      w = m0 / s;
      f21Series = N[Normal[Series[
        (Gamma[2 - epsSym]*Gamma[epsSym - 1]/(Gamma[epsSym]*Gamma[1 - epsSym]))*(-w)*Hypergeometric2F1[1, epsSym, 2 - epsSym, w] +
        (Gamma[2 - epsSym]*Gamma[1 - epsSym]/Gamma[2 - 2*epsSym])*
          If[Im[s] == 0 && Re[s] < 0, (-w)^epsSym, w^epsSym*Exp[I*Pi*epsSym]]*(1 - w)^(1 - 2*epsSym),
        {epsSym, 0, 2}]], wpE];
      Return[N[Normal[Series[I*Pi^(2 - epsSym)*(Gamma[epsSym]/(1 - epsSym))*m0^(-epsSym)*f21Series, {epsSym, 0, 1}]], wpE]],
      Return[N[Normal[Series[I*Pi^(2 - epsSym)*(Gamma[epsSym]/(1 - epsSym))*m0^(-epsSym)*Hypergeometric2F1[1, epsSym, 2 - epsSym, s/m0], {epsSym, 0, 1}]], wpE]]
    ]
  ];
  m0 = N[m0, wpE]; m1 = N[m1, wpE]; cEG = N[EulerGamma + Log[Pi], wpE];
  If[TrueQ[Chop[m0 - m1, 10^(-(wpE - 15))] == 0] && Re[s] > 0 && Re[4*m0/s] < 1,
    beta = Sqrt[1 - 4*m0/s]; xm = (1 - beta)/2; xp = (1 + beta)/2;
    lxm = Log[1/xm - 1] - I*Pi; lxp = Log[1/xp - 1] + I*Pi;
    j1m = (1 - xm)*lxm - 1; j1p = (1 - xp)*lxp - 1;
    j2m = (1 - xm)*lxm^2 - 2*(1 - xm)*lxm + 2; j2p = (1 - xp)*lxp^2 - 2*(1 - xp)*lxp + 2;
    w1 = xp/beta; li2w1 = -PolyLog[2, 1/w1] - Pi^2/6 - (1/2)*(Log[w1] + I*Pi)^2;
    eta0 = -Log[w1]; gCross = -eta0*lxm + li2w1 - PolyLog[2, -xm/beta];
    iCross = j1p*lxm + 2 - (1 - xp)*lxp + xm*lxm + (-beta)*gCross;
    l0 = Log[m0]; m1Mom = l0 + j1m + j1p; m2Mom = l0^2 + 2*l0*(j1m + j1p) + j2m + j2p + 2*iCross;
    Return[Expand[N[I*Pi^2, wpE]/epsSym - N[I*Pi^2, wpE]*(cEG + m1Mom) +
      (N[I*Pi^2, wpE]/2)*epsSym*(N[Pi^2/6, wpE] + cEG^2 + 2*cEG*m1Mom + m2Mom)]]
  ];
  If[Im[s] == 0 && Im[m0] == 0 && Im[m1] == 0 && Re[m0] > 0 && Re[m1] > 0 && Re[s] > (Sqrt[Re[m0]] + Sqrt[Re[m1]])^2,
    delta = s + m0 - m1; disc = Sqrt[delta^2 - 4*s*m0];
    xm = (delta - disc)/(2*s); xp = (delta + disc)/(2*s); beta = xp - xm;
    lxm = Log[1/xm - 1] - I*Pi; lxp = Log[1/xp - 1] + I*Pi;
    j1m = (1 - xm)*lxm - 1; j1p = (1 - xp)*lxp - 1;
    j2m = (1 - xm)*lxm^2 - 2*(1 - xm)*lxm + 2; j2p = (1 - xp)*lxp^2 - 2*(1 - xp)*lxp + 2;
    w1 = (1 - xm)/beta; li2w1 = -PolyLog[2, 1/w1] - Pi^2/6 - (1/2)*(Log[w1] + I*Pi)^2;
    eta0 = -Log[xp/beta]; gCross = -eta0*lxm + li2w1 - PolyLog[2, -xm/beta];
    iCross = j1p*lxm + 2 - (1 - xp)*lxp + xm*lxm + (-beta)*gCross;
    l0 = Log[m0]; m1Mom = l0 + j1m + j1p; m2Mom = l0^2 + 2*l0*(j1m + j1p) + j2m + j2p + 2*iCross;
    Return[Expand[N[I*Pi^2, wpE]/epsSym - N[I*Pi^2, wpE]*(cEG + m1Mom) +
      (N[I*Pi^2, wpE]/2)*epsSym*(N[Pi^2/6, wpE] + cEG^2 + 2*cEG*m1Mom + m2Mom)]]
  ];
  delta = s + m0 - m1; disc = Sqrt[delta^2 - 4*s*m0];
  r1 = (delta - disc)/(2*s); r2 = (delta + disc)/(2*s); l0 = Log[m0];
  j1m = (1 - r1)*Log[1 - 1/r1] - 1; j1p = (1 - r2)*Log[1 - 1/r2] - 1;
  j2m = (1 - r1)*Log[1 - 1/r1]^2 - 2*(1 - r1)*Log[1 - 1/r1] + 2;
  j2p = (1 - r2)*Log[1 - 1/r2]^2 - 2*(1 - r2)*Log[1 - 1/r2] + 2;
  m1Mom = l0 + j1m + j1p; m2Mom = l0^2 + 2*l0*(j1m + j1p) + j2m + j2p + 2*crossLog2[r1, r2];
  Expand[N[I*Pi^2, wpE]/epsSym - N[I*Pi^2, wpE]*(cEG + m1Mom) +
    (N[I*Pi^2, wpE]/2)*epsSym*(N[Pi^2/6, wpE] + cEG^2 + 2*cEG*m1Mom + m2Mom)]
];

eval1LAnalytic[symExpr_, extraKinNumRules_List:{}, epsOrd_Integer:0] := Module[
  {sub, aT, bT, allSyms, wpE = wp + 100, acc = 0, masterMap, cSer},
  If[TrueQ[symExpr === 0], Return[0]];
  sub = ((symExpr /. {Global`regDim -> 4 - 2*Global`eps, Global`\[Mu] -> regMuVal}) /. extraKinNumRules) /. Normal[regMassNum];
  aT = DeleteDuplicates[Cases[sub, Global`regA0[_], Infinity]];
  bT = DeleteDuplicates[Cases[sub, Global`regB0[_, _, _], Infinity]];
  allSyms = Join[aT, bT];
  If[Length[allSyms] == 0, Return[Expand[N[Normal[Series[sub, {Global`eps, 0, epsOrd}]], wp]]]];
  masterMap = Join[
    Association @ Table[a -> rawTadpoleSeries[(a[[1]])^2, Global`eps, wpE, epsOrd + 2], {a, aT}],
    Association @ Table[b -> rawBubbleSeries[b[[1]], (b[[2]])^2, (b[[3]])^2, Global`eps, wpE], {b, bT}]
  ];
  acc = Expand[N[Normal[Series[sub /. Thread[allSyms -> 0], {Global`eps, 0, epsOrd}]], wpE]];
  Do[
    Module[{cSym = Coefficient[sub, sVar]},
      If[!TrueQ[cSym === 0],
        cSer = Expand[N[Normal[Series[cSym, {Global`eps, 0, epsOrd + 1}]], wpE]];
        acc = Expand[acc + N[Normal[Series[cSer * masterMap[sVar], {Global`eps, 0, epsOrd}]], wpE]];
      ]
    ],
    {sVar, allSyms}
  ];
  Expand[acc]
];

valToAMFSym[exVal_] := Module[{v = Simplify[exVal /. Normal[regMassExact]], key, sym},
  If[TrueQ[v == 0], Return[{0, {}}]];
  key = StringTake[Hash[v, "SHA256", "HexString"], 10];
  sym = Symbol["Global`rAMv" <> key];
  {sym, {sym -> v}}
];

evalFamilyAMF[loopSyms_List, legSyms_List, propsList_List, repRules_List, numRules_List, targetsList_List, tag_String] := Module[
  {uniqVals, valToShort, shortMap, propsShort, repShort, numShort,
   famKeyInput, famKey, famCacheFile, cached = <||>, missingTargets, workF, famSym, jHead, sol, measure, newRules, merged},
  If[Length[targetsList] == 0, Return[<||>]];
  uniqVals = SortBy[DeleteDuplicates[Select[Simplify /@ (Last /@ numRules), !TrueQ[# == 0] &]], ToString[#, InputForm] &];
  valToShort = Association @ Table[uniqVals[[i]] -> Symbol["Global`v" <> ToString[i]], {i, Length[uniqVals]}];
  shortMap = Table[Module[{v = Simplify[Last[r]]}, First[r] -> If[TrueQ[v == 0], 0, valToShort[v]]], {r, numRules}];
  propsShort = Expand /@ (propsList /. shortMap);
  repShort = (First[#] -> Simplify[Last[#] /. shortMap]) & /@ repRules;
  numShort = Table[valToShort[uniqVals[[i]]] -> uniqVals[[i]], {i, Length[uniqVals]}];

  famKeyInput = {1, legSyms, propsShort, Sort[repShort], Sort[numShort], amfGoal};
  If[i0PrescStr === "-i0", AppendTo[famKeyInput, "-i0"]];
  famKey = Hash[famKeyInput, "SHA256", "HexString"];
  famCacheFile = FileNameJoin[{cacheDir, "ws1_amf_L1_" <> StringTake[famKey, 24] <> ".m"}];
  If[FileExistsQ[famCacheFile],
    Module[{tmp = Quiet[Check[Get[famCacheFile], $Failed]]}, If[AssociationQ[tmp], cached = tmp]]
  ];
  missingTargets = Select[DeleteDuplicates[targetsList], !KeyExistsQ[cached, #] &];
  If[Length[missingTargets] == 0, Return[Association @ Table[t -> cached[t], {t, targetsList}]]];

  ensureAMFlow[];
  AMFlow`SetAMFOptions["D0" -> 4, "AMFMode" -> {"All"}];
  workF = FileNameJoin[{workDir, "amf_runs", tag <> "_" <> StringTake[famKey, 12] <> "_" <> StringTake[Hash[missingTargets, "SHA256", "HexString"], 6]}];
  CreateDirectory[workF, CreateIntermediateDirectories -> True];
  jHead = If[NameQ["AMFlow`Private`$JHead"], AMFlow`Private`$JHead, Symbol["Global`j"]];
  famSym = Symbol["Global`f" <> StringTake[famKey, 6]];
  AMFlow`AMFlowInfo["Family"] = famSym;
  AMFlow`AMFlowInfo["Loop"] = loopSyms;
  AMFlow`AMFlowInfo["Leg"] = legSyms;
  AMFlow`AMFlowInfo["Conservation"] = {};
  AMFlow`AMFlowInfo["Replacement"] = repShort;
  AMFlow`AMFlowInfo["Propagator"] = propsShort;
  AMFlow`AMFlowInfo["Numeric"] = numShort;
  AMFlow`AMFlowInfo["NThread"] = 1;
  AMFlow`AMFlowInfo["Prescription"] = {prescSign};
  SetDirectory[workF];
  sol = Block[{AMFlow`CacheDirectory, $Context = "Global`", $ContextPath = DeleteCases[$ContextPath, "LiteRed`"]},
    AMFlow`CacheDirectory[k_] := FileNameJoin[{workF, ToString[famSym] <> "_" <> ToString[k]}];
    AMFlow`SolveIntegrals[(jHead[famSym, Sequence @@ #] &) /@ missingTargets, amfGoal, 2]
  ];
  SetDirectory[workDir];
  If[!ListQ[sol], failReg["AMFlow SolveIntegrals failed for " <> tag]];
  measure = N[Normal[Series[I * Pi^((4 - 2*Global`eps)/2), {Global`eps, 0, 4}]], wp + 15];
  newRules = Association @ Table[
    Module[{idxT = missingTargets[[k]], rawV, convV},
      rawV = (jHead[famSym, Sequence @@ idxT] /. sol) /. {
        (s_Symbol /; Context[Unevaluated[s]] =!= "System`" && MemberQ[{"eps", "\[Epsilon]"}, SymbolName[Unevaluated[s]]]) :> Global`eps
      };
      convV = Expand[N[Normal[Series[measure * rawV, {Global`eps, 0, 0}]], wp]];
      idxT -> convV
    ],
    {k, Length[missingTargets]}
  ];
  merged = Join[cached, newRules];
  If[FileExistsQ[famCacheFile],
    Module[{latest = Quiet[Check[Get[famCacheFile], $Failed]]},
      If[AssociationQ[latest], merged = Join[latest, newRules]]
    ]
  ];
  Module[{tmpF = famCacheFile <> ".tmp." <> ToString[$ProcessID]},
    Put[merged, tmpF];
    Quiet[RenameFile[tmpF, famCacheFile, OverwriteTarget -> True]];
  ];
  Association @ Table[t -> merged[t], {t, targetsList}]
];

(* Exact O(dimPerp) symmetric tensor average & 1-loop 2->2 reducer *)
averagePerpPoly[poly_, perpVars_List, dotPerp_List, qPerpSqExpr_, dimPerp_] := Module[
  {rules, total = 0, nV = Length[perpVars]},
  If[TrueQ[poly === 0], Return[0]];
  If[nV == 0, Return[poly]];
  rules = CoefficientRules[Expand[poly], perpVars];
  Do[
    Module[{exps = First[r], coeff = Last[r], deg, idxs, avg = 0},
      deg = Total[exps];
      If[OddQ[deg], Continue[]];
      Which[
        deg == 0, avg = 1,
        deg == 2,
          idxs = Flatten[Table[Table[k, {exps[[k]]}], {k, nV}]];
          avg = (dotPerp[[idxs[[1]], idxs[[2]]]] / dimPerp) * qPerpSqExpr,
        deg == 4,
          idxs = Flatten[Table[Table[k, {exps[[k]]}], {k, nV}]];
          Module[{i1 = idxs[[1]], i2 = idxs[[2]], i3 = idxs[[3]], i4 = idxs[[4]]},
            avg = ((dotPerp[[i1, i2]]*dotPerp[[i3, i4]] + dotPerp[[i1, i3]]*dotPerp[[i2, i4]] +
                    dotPerp[[i1, i4]]*dotPerp[[i2, i3]]) / (dimPerp*(dimPerp + 2))) * qPerpSqExpr^2
          ],
        deg == 6,
          idxs = Flatten[Table[Table[k, {exps[[k]]}], {k, nV}]];
          Module[{pairings = {
            {{1,2},{3,4},{5,6}}, {{1,2},{3,5},{4,6}}, {{1,2},{3,6},{4,5}},
            {{1,3},{2,4},{5,6}}, {{1,3},{2,5},{4,6}}, {{1,3},{2,6},{4,5}},
            {{1,4},{2,3},{5,6}}, {{1,4},{2,5},{3,6}}, {{1,4},{2,6},{3,5}},
            {{1,5},{2,3},{4,6}}, {{1,5},{2,4},{3,6}}, {{1,5},{2,6},{3,4}},
            {{1,6},{2,3},{4,5}}, {{1,6},{2,4},{3,5}}, {{1,6},{2,5},{3,4}}
          }},
            avg = (Total[Table[
              dotPerp[[idxs[[p[[1,1]]]], idxs[[p[[1,2]]]]]] *
              dotPerp[[idxs[[p[[2,1]]]], idxs[[p[[2,2]]]]]] *
              dotPerp[[idxs[[p[[3,1]]]], idxs[[p[[3,2]]]]]],
              {p, pairings}
            ]] / (dimPerp*(dimPerp + 2)*(dimPerp + 4))) * qPerpSqExpr^3
          ],
        True, failReg["Unexpected perpendicular tensor rank > 6"]
      ];
      total += coeff * avg;
    ],
    {r, rules}
  ];
  Expand[total]
];

reduce1LLightlike2Pt[numPoly_, k1_, m1_, m2_, a1_Integer, a2_Integer,
                     pSyms_List, qP_List, q1sqSym_, extDotMatNum_List, extVecDotNum_] := Module[
  {dV = Global`regDim, wpN = wp + 110, m1sEx, m2sEx, m1sN, m2sN,
   lP = {Global`regLP1, Global`regLP2, Global`regLP3}, lsq = Global`regLsq, x = Global`regFx,
   k1C, subShift, avgP, rules, tot = 0, uVar = Global`regFu},
  m1sEx = Simplify[m1^2 /. Normal[regMassExact]]; m2sEx = Simplify[m2^2 /. Normal[regMassExact]];
  If[TrueQ[numPoly === 0] || (TrueQ[m1sEx == 0] && TrueQ[m2sEx == 0]), Return[0]];
  m1sN = N[m1sEx, wpN]; m2sN = N[m2sEx, wpN];
  k1C = Table[Coefficient[Expand[k1], pSyms[[i]]], {i, 3}];
  subShift = Expand[numPoly /. Join[
    {q1sqSym -> lsq - 2*x*Total[Table[k1C[[i]]*lP[[i]], {i, 3}]]},
    Table[qP[[i]] -> lP[[i]] - x*extVecDotNum[k1, pSyms[[i]]], {i, 3}]
  ]];
  avgP = averagePerpPoly[subShift, lP, extDotMatNum, lsq, dV];
  rules = CoefficientRules[Expand[avgP], {lsq, x}];
  Do[
    Module[{r = rr[[1, 1]], s = rr[[1, 2]], coeff = Last[rr], cPref, alpha, val = 0},
      cPref = Together[((-1)^(r - a1 - a2 + 1) / (Gamma[a1]*Gamma[a2])) *
        FunctionExpand[(Gamma[dV/2 + r]/Gamma[dV/2]) * (Gamma[a1 + a2 - r - dV/2]/Gamma[1 - dV/2])]];
      alpha = dV/2 + r - a1 - a2;
      If[TrueQ[Simplify[m1sEx - m2sEx] === 0],
        val = cPref * (Gamma[a1]*Gamma[a2 + s]/Gamma[a1 + a2 + s]) * (m1sN^(r + 1 - a1 - a2)) * Global`regA0[m1],
        Module[{polyU, uRules, dmN = m2sN - m1sN, uInt = 0},
          polyU = Expand[(m2sN - uVar)^(a1 - 1) * (uVar - m1sN)^(a2 + s - 1)];
          uRules = CoefficientRules[polyU, {uVar}];
          Do[
            Module[{k = ur[[1, 1]], ck = Last[ur], t2, t1},
              t2 = If[TrueQ[m2sEx == 0], 0, (m2sN^(r + 2 - a1 - a2 + k)) * Global`regA0[m2]];
              t1 = If[TrueQ[m1sEx == 0], 0, (m1sN^(r + 2 - a1 - a2 + k)) * Global`regA0[m1]];
              uInt += ck * (t2 - t1) / (alpha + k + 1);
            ],
            {ur, uRules}
          ];
          val = cPref * uInt / (dmN^(a1 + a2 + s - 1));
        ]
      ];
      tot += coeff * val;
    ],
    {rr, rules}
  ];
  Expand[tot]
];

build1L2to2Reducer[sSym_, tSym_, m3Sym_, m4Sym_, sEx_, tEx_, m3Ex_, m4Ex_] := Module[
  {p1 = Global`regP1, p2 = Global`regP2, p3 = Global`regP3, q1V = Global`regQ1,
   q1sq = Global`regQ1sq, q1p1 = Global`regQ1p1, q1p2 = Global`regQ1p2, q1p3 = Global`regQ1p3,
   wpN = wp + 110, extDotMatEx, extDotMatNum, extVecDotEx, extMomSqEx, extVecDotNum, extMomSqNum,
   numSubRules, reduceOne},
  extDotMatEx = {
    {0, sEx/2, (m3Ex^2 - tEx)/2},
    {sEx/2, 0, (sEx + tEx - m4Ex^2)/2},
    {(m3Ex^2 - tEx)/2, (sEx + tEx - m4Ex^2)/2, m3Ex^2}
  };
  extDotMatNum = N[extDotMatEx, wpN];
  extVecDotEx[v1_, v2_] := Module[{c1, c2},
    c1 = {Coefficient[Expand[v1], p1], Coefficient[Expand[v1], p2], Coefficient[Expand[v1], p3]};
    c2 = {Coefficient[Expand[v2], p1], Coefficient[Expand[v2], p2], Coefficient[Expand[v2], p3]};
    Simplify[c1 . extDotMatEx . c2]
  ];
  extMomSqEx[v_] := extVecDotEx[v, v];
  extVecDotNum[v1_, v2_] := Module[{c1, c2},
    c1 = {Coefficient[Expand[v1], p1], Coefficient[Expand[v1], p2], Coefficient[Expand[v1], p3]};
    c2 = {Coefficient[Expand[v2], p1], Coefficient[Expand[v2], p2], Coefficient[Expand[v2], p3]};
    Expand[c1 . extDotMatNum . c2]
  ];
  extMomSqNum[v_] := extVecDotNum[v, v];
  numSubRules = Join[{sSym -> N[sEx, wpN], tSym -> N[tEx, wpN]}, Normal[regMassNum]];

  reduceOne[numPolyIn_, propListRaw_List] := Module[
    {treeFactor = 1, loopProps = {}, pfTerms, analyticSum = 0, amfTerms = {}, numPolyN},
    If[TrueQ[numPolyIn === 0], Return[<|"analytic" -> 0, "amf_terms" -> {}|>]];
    numPolyN = Expand[numPolyIn /. numSubRules];
    If[TrueQ[numPolyN === 0], Return[<|"analytic" -> 0, "amf_terms" -> {}|>]];
    Do[
      Module[{mMom = Expand[pr[[1]]], mMass = pr[[2]], mSqEx},
        If[FreeQ[mMom, q1V],
          mSqEx = Simplify[mMass^2 /. Normal[regMassExact]];
          treeFactor *= 1 / N[extMomSqEx[mMom] - mSqEx, wpN],
          AppendTo[loopProps, {mMom, mMass}]
        ]
      ],
      {pr, propListRaw}
    ];
    If[Length[loopProps] == 0, Return[<|"analytic" -> Expand[numPolyN * treeFactor], "amf_terms" -> {}|>]];
    pfTerms = partialFractionProps[loopProps];
    Do[
      Module[{pfCN = N[term[[1]] /. Normal[regMassExact], wpN] * treeFactor, plist = term[[2]], grouped = <||>,
              uniqProps, shift1, qShiftRule, numShifted, rVecs, mVecs, mSqNum, powVecs, nP,
              perpV = {Global`regU1, Global`regU2, Global`regU3}, pSyms = {p1, p2, p3}, qP = {q1p1, q1p2, q1p3}},
        Do[
          Module[{pm = Expand[pr[[1]]], mm = pr[[2]], cq, cNorm, kKey},
            cq = Coefficient[pm, q1V]; If[cq === 0, Continue[]];
            cNorm = Expand[pm / cq]; kKey = {cNorm, Simplify[mm^2 /. Normal[regMassExact]]};
            If[KeyExistsQ[grouped, kKey], grouped[kKey] = {cNorm, mm, grouped[kKey][[3]] + 1}, grouped[kKey] = {cNorm, mm, 1}];
          ],
          {pr, plist}
        ];
        uniqProps = Values[grouped];
        shift1 = Expand[uniqProps[[1, 1]] - q1V];
        qShiftRule = If[TrueQ[shift1 === 0], {}, {
          q1sq -> q1sq - 2*Total[Table[Coefficient[shift1, pSyms[[i]]]*qP[[i]], {i, 3}]] + extMomSqNum[shift1],
          q1p1 -> q1p1 - extVecDotNum[shift1, p1],
          q1p2 -> q1p2 - extVecDotNum[shift1, p2],
          q1p3 -> q1p3 - extVecDotNum[shift1, p3]
        }];
        numShifted = Expand[numPolyN /. qShiftRule];
        rVecs = Table[Expand[uniqProps[[k, 1]] - q1V - shift1], {k, Length[uniqProps]}];
        mVecs = (#[[2]] &) /@ uniqProps;
        mSqNum = Table[N[Simplify[mVecs[[k]]^2 /. Normal[regMassExact]], wpN], {k, Length[mVecs]}];
        powVecs = (#[[3]] &) /@ uniqProps; nP = Length[uniqProps];

        Which[
          nP == 1,
            Module[{avgP, d1, subP, dRules, val = 0},
              avgP = averagePerpPoly[numShifted, qP, extDotMatNum, q1sq, Global`regDim];
              subP = Expand[avgP /. q1sq -> d1 + mSqNum[[1]]];
              dRules = CoefficientRules[subP, {d1}];
              Do[val += Last[dr] * reduceJ1[0, mVecs[[1]], 0, powVecs[[1]] - First[First[dr]], 0], {dr, dRules}];
              analyticSum += Expand[pfCN * val];
            ],
          nP == 2 && TrueQ[extMomSqEx[rVecs[[2]]] === 0],
            analyticSum += Expand[pfCN * reduce1LLightlike2Pt[
              numShifted, rVecs[[2]], mVecs[[1]], mVecs[[2]], powVecs[[1]], powVecs[[2]],
              pSyms, qP, q1sq, extDotMatNum, extVecDotNum]],
          nP == 2,
            Module[{k1 = rVecs[[2]], k1SqEx, k1SqN, qK1 = Global`regQK1, cProj, vPerps, dotPerp,
                    subQ, avgP, d1, d2, subD, dRules, val = 0},
              k1SqEx = extMomSqEx[k1]; k1SqN = N[k1SqEx, wpN];
              cProj = Table[extVecDotNum[pSyms[[i]], k1] / k1SqN, {i, 3}];
              vPerps = Table[Expand[pSyms[[i]] - cProj[[i]]*k1], {i, 3}];
              dotPerp = Table[extVecDotNum[vPerps[[i]], vPerps[[j]]], {i, 3}, {j, 3}];
              subQ = Expand[numShifted /. Table[qP[[i]] -> cProj[[i]]*qK1 + perpV[[i]], {i, 3}]];
              avgP = averagePerpPoly[subQ, perpV, dotPerp, q1sq - qK1^2/k1SqN, Global`regDim - 1];
              subD = Expand[avgP /. {q1sq -> d1 + mSqNum[[1]], qK1 -> (d2 - d1 + mSqNum[[2]] - mSqNum[[1]] - k1SqN)/2}];
              dRules = CoefficientRules[subD, {d1, d2}];
              Do[val += Last[dr] * reduceJ1[k1SqEx, mVecs[[1]], mVecs[[2]], powVecs[[1]] - dr[[1, 1]], powVecs[[2]] - dr[[1, 2]]], {dr, dRules}];
              analyticSum += Expand[pfCN * val];
            ],
          nP == 3,
            Module[{k1 = rVecs[[2]], k2 = rVecs[[3]], gMat, gInv, qK1 = Global`regQK1, qK2 = Global`regQK2,
                    cProj, vPerps, dotPerp, qPerpSq, subQ, avgP, d1, d2, d3, subD, dRules,
                    m2V, sMat, bestStr = None, bestSig, bestAutoPerms = {}, canonKey},
              gMat = {{extMomSqNum[k1], extVecDotNum[k1, k2]}, {extVecDotNum[k1, k2], extMomSqNum[k2]}};
              gInv = Inverse[gMat];
              cProj = Table[gInv . {extVecDotNum[pSyms[[i]], k1], extVecDotNum[pSyms[[i]], k2]}, {i, 3}];
              vPerps = Table[Expand[pSyms[[i]] - cProj[[i, 1]]*k1 - cProj[[i, 2]]*k2], {i, 3}];
              dotPerp = Table[extVecDotNum[vPerps[[i]], vPerps[[j]]], {i, 3}, {j, 3}];
              qPerpSq = Expand[q1sq - ({qK1, qK2} . gInv . {qK1, qK2})];
              subQ = Expand[numShifted /. Table[qP[[i]] -> cProj[[i, 1]]*qK1 + cProj[[i, 2]]*qK2 + perpV[[i]], {i, 3}]];
              avgP = averagePerpPoly[subQ, perpV, dotPerp, qPerpSq, Global`regDim - 2];
              subD = Expand[avgP /. {
                q1sq -> d1 + mSqNum[[1]],
                qK1 -> (d2 - d1 + mSqNum[[2]] - mSqNum[[1]] - extMomSqNum[k1])/2,
                qK2 -> (d3 - d1 + mSqNum[[3]] - mSqNum[[1]] - extMomSqNum[k2])/2
              }];
              m2V = Table[Simplify[mVecs[[i]]^2 /. Normal[regMassExact]], {i, 3}];
              sMat = Table[extMomSqEx[Expand[rVecs[[i]] - rVecs[[j]]]], {i, 3}, {j, 3}];
              Do[
                Module[{sig = {m2V[[perm]], {sMat[[perm[[1]], perm[[2]]]], sMat[[perm[[1]], perm[[3]]]], sMat[[perm[[2]], perm[[3]]]]}}, st},
                  st = ToString[sig, InputForm];
                  Which[bestStr === None || (OrderedQ[{st, bestStr}] && st =!= bestStr),
                    bestStr = st; bestSig = sig; bestAutoPerms = {perm},
                    st === bestStr, AppendTo[bestAutoPerms, perm]];
                ],
                {perm, Permutations[{1, 2, 3}]}
              ];
              canonKey = Hash[bestSig, "SHA256", "HexString"];
              dRules = CoefficientRules[subD, {d1, d2, d3}];
              Do[
                Module[{idxT = {powVecs[[1]] - dr[[1, 1]], powVecs[[2]] - dr[[1, 2]], powVecs[[3]] - dr[[1, 3]]},
                        cTerm = Expand[pfCN * Last[dr]], canonIdx},
                  If[AllTrue[idxT, # > 0 &],
                    canonIdx = First[SortBy[(idxT[[#]] &) /@ bestAutoPerms, ToString[#, InputForm] &]];
                    AppendTo[amfTerms, {cTerm, canonKey, bestSig, canonIdx}],
                    If[AnyTrue[idxT, # > 0 &],
                      Module[{numFac = 1, subProps = {}, dExprK, subRes},
                        Do[
                          If[idxT[[m]] <= 0,
                            If[idxT[[m]] < 0,
                              dExprK = q1sq + 2*Total[Table[Coefficient[Expand[rVecs[[m]]], pSyms[[i]]]*qP[[i]], {i, 3}]] + extMomSqNum[rVecs[[m]]] - mSqNum[[m]];
                              numFac = Expand[numFac * dExprK^(-idxT[[m]])];
                            ],
                            subProps = Join[subProps, Table[{Expand[q1V + rVecs[[m]]], mVecs[[m]]}, {idxT[[m]]}]];
                          ],
                          {m, 3}
                        ];
                        subRes = reduceOne[Expand[cTerm * numFac], subProps];
                        analyticSum += subRes["analytic"];
                        If[Length[subRes["amf_terms"]] > 0, amfTerms = Join[amfTerms, subRes["amf_terms"]]];
                      ]
                    ]
                  ]
                ],
                {dr, dRules}
              ];
            ],
          nP == 4,
            Module[{rMat, rInv, dSyms = {Global`regD1, Global`regD2, Global`regD3, Global`regD4},
                    qRVec, qPExprs, subD, dRules, m2V, sMat, bestStr = None, bestSig, bestAutoPerms = {}, canonKey},
              rMat = Table[Coefficient[Expand[rVecs[[i + 1]]], pSyms[[j]]], {i, 3}, {j, 3}];
              rInv = Inverse[rMat];
              qRVec = Table[(dSyms[[i + 1]] - dSyms[[1]] + mSqNum[[i + 1]] - mSqNum[[1]] - extMomSqNum[rVecs[[i + 1]]])/2, {i, 3}];
              qPExprs = Expand[rInv . qRVec];
              subD = Expand[numShifted /. Join[{q1sq -> dSyms[[1]] + mSqNum[[1]]}, Thread[qP -> qPExprs]]];
              m2V = Table[Simplify[mVecs[[i]]^2 /. Normal[regMassExact]], {i, 4}];
              sMat = Table[extMomSqEx[Expand[rVecs[[i]] - rVecs[[j]]]], {i, 4}, {j, 4}];
              Do[
                Module[{sig = {m2V[[perm]], {
                  sMat[[perm[[1]], perm[[2]]]], sMat[[perm[[1]], perm[[3]]]], sMat[[perm[[1]], perm[[4]]]],
                  sMat[[perm[[2]], perm[[3]]]], sMat[[perm[[2]], perm[[4]]]], sMat[[perm[[3]], perm[[4]]]]}}, st},
                  st = ToString[sig, InputForm];
                  Which[bestStr === None || (OrderedQ[{st, bestStr}] && st =!= bestStr),
                    bestStr = st; bestSig = sig; bestAutoPerms = {perm},
                    st === bestStr, AppendTo[bestAutoPerms, perm]];
                ],
                {perm, Permutations[{1, 2, 3, 4}]}
              ];
              canonKey = Hash[bestSig, "SHA256", "HexString"];
              dRules = CoefficientRules[subD, dSyms];
              Do[
                Module[{idxT = Table[powVecs[[k]] - dr[[1, k]], {k, 4}], cTerm = Expand[pfCN * Last[dr]], canonIdx},
                  If[AllTrue[idxT, # > 0 &],
                    canonIdx = First[SortBy[(idxT[[#]] &) /@ bestAutoPerms, ToString[#, InputForm] &]];
                    AppendTo[amfTerms, {cTerm, canonKey, bestSig, canonIdx}],
                    If[AnyTrue[idxT, # > 0 &],
                      Module[{numFac = 1, subProps = {}, dExprK, subRes},
                        Do[
                          If[idxT[[m]] <= 0,
                            If[idxT[[m]] < 0,
                              dExprK = q1sq + 2*Total[Table[Coefficient[Expand[rVecs[[m]]], pSyms[[i]]]*qP[[i]], {i, 3}]] + extMomSqNum[rVecs[[m]]] - mSqNum[[m]];
                              numFac = Expand[numFac * dExprK^(-idxT[[m]])];
                            ],
                            subProps = Join[subProps, Table[{Expand[q1V + rVecs[[m]]], mVecs[[m]]}, {idxT[[m]]}]];
                          ],
                          {m, 4}
                        ];
                        subRes = reduceOne[Expand[cTerm * numFac], subProps];
                        analyticSum += subRes["analytic"];
                        If[Length[subRes["amf_terms"]] > 0, amfTerms = Join[amfTerms, subRes["amf_terms"]]];
                      ]
                    ]
                  ]
                ],
                {dr, dRules}
              ];
            ],
          True, failReg["Unexpected propagator count in 1-loop 2->2: nP=" <> ToString[nP]]
        ];
      ],
      {term, pfTerms}
    ];
    <|"analytic" -> analyticSum, "amf_terms" -> amfTerms|>
  ];
  reduceOne
];

(* --- Drive 1-loop UV & xi_Q=1<->2 purely from manifest["particle_introspection"] & spec --- *)
discStage = Get[req["discovery_stage_file"]];
legs = manifest["particle_introspection"];
legMasses = manifest["zero_mass_policy"]["active_external_leg_masses"];
m3SymStr = legMasses[[3]]["effective_mass_symbol"];
m4SymStr = legMasses[[4]]["effective_mass_symbol"];
m3Sym = If[m3SymStr === "0", 0, Symbol["Global`" <> m3SymStr]];
m4Sym = If[m4SymStr === "0", 0, Symbol["Global`" <> m4SymStr]];
m3Ex = If[m3Sym === 0, 0, Lookup[regMassExact, m3Sym, 0]];
m4Ex = If[m4Sym === 0, 0, Lookup[regMassExact, m4Sym, 0]];

sEx = ws1ParseExpr[spec["kinematics"]["mandelstam_point"]["s"]];
tEx = ws1ParseExpr[spec["kinematics"]["mandelstam_point"]["t"]];
uEx = Simplify[m3Ex^2 + m4Ex^2 - sEx - tEx];

q1Ex = ws1ParseExpr[legs[[1]]["charge"]];
q3Ex = ws1ParseExpr[legs[[3]]["charge"]];
hasQCD = AnyTrue[legs, (Round[#["colour_dim"]] == 3) &];
outSpins = {legs[[3]]["spin_class"], legs[[4]]["spin_class"]};

(* Compute external boson LSZ wave-function residue purely from introspected external legs! *)
extLSZExpr = 0;
Do[
  Module[{sc = le["spin_class"], ft = Round[le["fa_type"]]},
    If[sc === "V" && ft == 20, extLSZExpr += Global`dWFZ1 / 2];
    If[sc === "V" && ft == 30, extLSZExpr += Global`dWFW1 / 2];
    If[sc === "S" && ft == 10, extLSZExpr += Global`dWFH1 / 2];
  ],
  {le, legs}
];

bornF = discStage["born_fields"];
(* Combine 1PI + 1PR fields from discovery stage *)
loop1FList = Select[{discStage["loop_1pi_fields"], discStage["loop_1pr_fields"]}, Length[#] > 0 &];
ct1F = Lookup[discStage["ct_fields_by_order"], "1", FeynArts`TopologyList[]];

reducer = build1L2to2Reducer[Global`regS, Global`regT, m3Sym, m4Sym, sEx, tEx, m3Ex, m4Ex];

ws1SP[Global`regP1, Global`regP1] = 0;
ws1SP[Global`regP2, Global`regP2] = 0;
ws1SP[Global`regP3, Global`regP3] = m3Sym^2;
ws1SP[Global`regP1, Global`regP2] = Global`regS / 2;
ws1SP[Global`regP1, Global`regP3] = (m3Sym^2 - Global`regT) / 2;
ws1SP[Global`regP2, Global`regP3] = (Global`regS + Global`regT - m4Sym^2) / 2;
ws1SP[Global`regQ1, Global`regQ1] = Global`regQ1sq;
ws1SP[Global`regQ1, Global`regP1] = Global`regQ1p1;
ws1SP[Global`regQ1, Global`regP2] = Global`regQ1p2;
ws1SP[Global`regQ1, Global`regP3] = Global`regQ1p3;

(* Spin-class-driven universal holomorphic transverse projector (ZERO process-name branching!) *)
evalAtXi[xiVal_, ctRules_List, xiTag_String] := Module[
  {gR = ws1MakeGaugeRules[xiVal], bAmps, lAmps, cAmps, momR2to2, projectAmp, kinNumRules,
   bornSym, bornSeries, ctSym, ctEW, ctQCD, lszVal,
   bareEWAnalytic = 0, bareQCDAnalytic = 0, amfBatchesEW = <||>, amfBatchesQCD = <||>, amfPropsMap = <||>,
   evalBatch, bareEWNum, bareQCDNum, renEW, renQCD,
   p1 = Global`regP1, p2 = Global`regP2, p3 = Global`regP3, q1V = Global`regQ1, p4Expr},
  p4Expr = p1 + p2 - p3;
  momR2to2 = {
    (x_ /; ws1IsHead[x, "FourMomentum"] && Length[x] == 2 && SymbolName[x[[1]]] === "Incoming" && x[[2]] == 1) :> p1,
    (x_ /; ws1IsHead[x, "FourMomentum"] && Length[x] == 2 && SymbolName[x[[1]]] === "Incoming" && x[[2]] == 2) :> p2,
    (x_ /; ws1IsHead[x, "FourMomentum"] && Length[x] == 2 && SymbolName[x[[1]]] === "Outgoing" && x[[2]] == 1) :> p3,
    (x_ /; ws1IsHead[x, "FourMomentum"] && Length[x] == 2 && SymbolName[x[[1]]] === "Outgoing" && x[[2]] == 2) :> p4Expr,
    (x_ /; ws1IsHead[x, "FourMomentum"] && Length[x] == 2 && SymbolName[x[[1]]] === "Internal" && x[[2]] == 1) :> q1V
  };
  kinNumRules = {Global`regS -> N[sEx, wp + 110], Global`regT -> N[tEx, wp + 110]};

  bAmps = ws1ExtractAmplitudes[FeynArts`CreateFeynAmp[bornF, FeynArts`GaugeRules -> gR]];
  lAmps = Flatten[Table[
    ws1ExtractAmplitudes[FeynArts`CreateFeynAmp[lf, FeynArts`GaugeRules -> gR]],
    {lf, loop1FList}
  ]];
  cAmps = If[Length[ct1F] > 0,
    ws1ExtractAmplitudes[FeynArts`CreateFeynAmp[ct1F, FeynArts`GaugeRules -> gR]],
    {}
  ];

  projectAmp[rawExpr_] := Module[{ex, hasClosedLoop, openHasScalar, ncH, dsH, dmH, cpH, fvH, mtH, alphaIdx},
    If[TrueQ[rawExpr === 0], Return[0]];
    hasClosedLoop = !FreeQ[rawExpr, z_ /; ws1IsHead[z, "MatrixTrace"]];
    ex = rawExpr /. {
      (z_ /; ws1IsHead[z, "DiracSpinor"] && !FreeQ[z[[1]], FeynArts`Incoming]) :> ReplacePart[z, 2 -> 0]
    };
    ex = (ex /. faMassToLower) /. momR2to2;
    If[hasClosedLoop,
      openHasScalar = AnyTrue[
        Cases[ex, c_ /; ws1IsHead[c, "FermionChain"], Infinity],
        Function[fc,
          Module[{firstSp = First[List @@ fc]},
            (!FreeQ[firstSp, p1] || !FreeQ[firstSp, p2]) && FreeQ[fc, z_ /; ws1IsHead[z, "DiracMatrix"] || ws1IsHead[z, "DiracSlash"]]
          ]
        ]
      ];
      If[openHasScalar, Return[0]],
      ex = ex /. {Global`me -> 0, Global`ME -> 0}
    ];
    ex = evalSumsAndColor[ex];

    ncH = FeynArts`NonCommutative;
    dsH = Global`DiracSlash; dmH = Global`DiracMatrix;
    cpH = Global`ChiralityProjector; fvH = Global`FourVector; mtH = Global`MetricTensor;
    alphaIdx = FeynArts`Index[Global`Lorentz, 901];

    (* Normalize outgoing Conjugate[PolarizationVector] *)
    ex = ex /. {
      HoldPattern[Conjugate[p_Symbol /; SymbolName[Unevaluated[p]] === "PolarizationVector"][args__]] :> Global`PolarizationVector[args],
      HoldPattern[Conjugate[z_ /; ws1IsHead[z, "PolarizationVector"]]] :> z
    };

    (* Project strictly by dynamically introspected outgoing spin-class pair outSpins! *)
    Which[
      outSpins === {"F", "F"},
        ex = ex /. (c_ /; ws1IsHead[c, "FermionChain"]) :> Module[{args = List @@ c, firstSp, mid},
          firstSp = args[[1]]; mid = args[[2 ;; -2]];
          If[!FreeQ[firstSp, p2] || !FreeQ[firstSp, p1],
            FeynArts`MatrixTrace[ncH[dsH[p2]], Sequence @@ mid, ncH[dsH[p1]], ncH[dmH[alphaIdx], cpH[-1]]],
            FeynArts`MatrixTrace[ncH[dsH[p3] + m3Sym], Sequence @@ mid, ncH[dsH[p4Expr] - m4Sym], ncH[dmH[alphaIdx]]]
          ]
        ],
      Sort[outSpins] === {"S", "V"},
        Module[{vMom = If[outSpins[[1]] === "V", p3, p4Expr], vMass = If[outSpins[[1]] === "V", m3Sym, m4Sym]},
          ex = ex /. (z_ /; ws1IsHead[z, "PolarizationVector"] && Length[z] == 3) :>
            (-mtH[alphaIdx, z[[3]]] + fvH[vMom, alphaIdx] * fvH[vMom, z[[3]]] / vMass^2);
          ex = ex /. (c_ /; ws1IsHead[c, "FermionChain"]) :> Module[{args = List @@ c, mid},
            mid = args[[2 ;; -2]];
            FeynArts`MatrixTrace[ncH[dsH[p2]], Sequence @@ mid, ncH[dsH[p1]], ncH[dmH[alphaIdx], cpH[-1]]]
          ]
        ],
      outSpins === {"V", "V"},
        ex = ex /. (z_ /; ws1IsHead[z, "PolarizationVector"] && Length[z] == 3) :>
          If[!FreeQ[z[[2]], p3] && FreeQ[z[[2]], p1],
            (-mtH[alphaIdx, z[[3]]] + fvH[p3, alphaIdx] * fvH[p3, z[[3]]] / m3Sym^2),
            (-mtH[alphaIdx, z[[3]]] + fvH[p4Expr, alphaIdx] * fvH[p4Expr, z[[3]]] / m4Sym^2)
          ];
        ex = ex /. (c_ /; ws1IsHead[c, "FermionChain"]) :> Module[{args = List @@ c, mid},
          mid = args[[2 ;; -2]];
          FeynArts`MatrixTrace[ncH[dsH[p2]], Sequence @@ mid, ncH[dsH[p1]], ncH[dsH[p3], cpH[-1]]]
        ],
      True,
        failReg["Unsupported outgoing spin-class pair: " <> ToString[outSpins]]
    ];
    finishLorentz[ex, Join[kinNumRules, Normal[regMassNum]]]
  ];

  (* Born *)
  bornSym = Total[Table[
    Module[{parts = splitByDenominators[bAmps[[k]], momR2to2, True], acc = 0},
      Do[Module[{num = projectAmp[pt[[2]]]}, If[num =!= 0, acc += reducer[num, pt[[1]]]["analytic"]]], {pt, parts}];
      acc
    ],
    {k, Length[bAmps]}
  ]];
  bornSeries = Expand[N[Normal[Series[
    ((bornSym /. {Global`EL -> 1, Global`GS -> 1, Global`regDim -> 4 - 2*Global`eps}) /. kinNumRules) /. Normal[regMassNum],
    {Global`eps, 0, 2}]], wp]];

  (* Counterterms *)
  ctSym = Total[Table[
    If[TrueQ[cAmps[[k]] === 0], 0,
      Module[{parts = splitByDenominators[cAmps[[k]], momR2to2, True], acc = 0},
        Do[Module[{num = projectAmp[pt[[2]]]}, If[num =!= 0, acc += reducer[num, pt[[1]]]["analytic"]]], {pt, parts}];
        acc
      ]
    ],
    {k, Length[cAmps]}
  ]];
  ctSym = (((ctSym /. {Global`regDim -> 4 - 2*Global`eps, Global`\[Mu] -> regMuVal}) /. kinNumRules) /. Normal[regMassNum]) /. ctRules;
  If[!FreeQ[ctSym, Re],
    ctSym = ctSym /. HoldPattern[Re[z_]] :> (Total[
      Map[
        Function[rr, Re[Last[rr]] * Global`eps^(rr[[1, 1]] - 4) * Global`EL^rr[[1, 2]] * Global`GS^rr[[1, 3]]],
        CoefficientRules[Expand[z * Global`eps^4], {Global`eps, Global`EL, Global`GS}]
      ]
    ])
  ];
  ctEW = Chop[Expand[N[Normal[Series[Coefficient[Expand[ctSym], Global`GS, 0] /. Global`EL -> 1, {Global`eps, 0, 0}]], wp]], 10^(-(wp - 10))];
  ctQCD = Chop[Expand[N[Normal[Series[Coefficient[Expand[ctSym], Global`GS, 2] /. Global`EL -> 1, {Global`eps, 0, 0}]], wp]], 10^(-(wp - 10))];

  lszVal = If[TrueQ[extLSZExpr === 0], 0,
    Chop[Expand[N[Normal[Series[bornSeries * ((((extLSZExpr /. ctRules) /. {Global`EL -> 1, Global`GS -> 0}) /. Normal[regMassNum])), {Global`eps, 0, 0}]], wp]], 10^(-(wp - 10))]
  ];

  (* 1-loop bare diagrams: mask PropagatorDenominators so projectAmp runs ONCE per diagram! *)
  Do[
    Module[{ex = lAmps[[k]], hasCl, exClean, pdHead, normPD, pdList, pdVars, pdToVar, varToPair, projScalar, parts},
      If[TrueQ[ex === 0], Continue[]];
      hasCl = !FreeQ[ex, z_ /; ws1IsHead[z, "MatrixTrace"]];
      exClean = ex /. {
        (z_ /; ws1IsHead[z, "DiracSpinor"] && !FreeQ[z[[1]], FeynArts`Incoming]) :> ReplacePart[z, 2 -> 0]
      };
      exClean = evalSumsAndColor[(exClean /. faMassToLower) /. momR2to2];
      If[hasCl,
        If[AnyTrue[
          Cases[exClean, c_ /; ws1IsHead[c, "FermionChain"], Infinity],
          Function[fc,
            Module[{firstSp = First[List @@ fc]},
              (!FreeQ[firstSp, p1] || !FreeQ[firstSp, p2]) && FreeQ[fc, z_ /; ws1IsHead[z, "DiracMatrix"] || ws1IsHead[z, "DiracSlash"]]
            ]
          ]
        ], Continue[]],
        exClean = exClean /. {Global`me -> 0, Global`ME -> 0}
      ];
      normPD[m_, ms_] := pdHead[Expand[m], ms /. faMassToLower];
      exClean = exClean /. (z_ /; ws1IsHead[z, "FeynAmpDenominator"]) :> (Times @@ (List @@ z));
      exClean = exClean /. {
        (z_ /; ws1IsHead[z, "PropagatorDenominator"] && Length[z] == 2) :> normPD[z[[1]], z[[2]]],
        (z_ /; ws1IsHead[z, "PropagatorDenominator"] && Length[z] == 3) :> normPD[z[[1]], z[[2]]]^z[[3]]
      };
      pdList = DeleteDuplicates[Cases[exClean, pdHead[_, _], {0, Infinity}]];
      If[Length[pdList] == 0, Continue[]];
      pdVars = Table[Unique["regPD"], {Length[pdList]}];
      pdToVar = Thread[pdList -> pdVars];
      varToPair = Association @ Table[pdVars[[i]] -> {pdList[[i, 1]], pdList[[i, 2]]}, {i, Length[pdList]}];
      projScalar = projectAmp[exClean /. pdToVar];
      If[TrueQ[projScalar === 0], Continue[]];
      parts = Map[
        Function[rr,
          Module[{exps = First[rr], coeff = Last[rr], ps = {}},
            Do[If[exps[[ii]] > 0, Do[AppendTo[ps, varToPair[pdVars[[ii]]]], {exps[[ii]]}]], {ii, Length[pdVars]}];
            {ps, coeff}
          ]
        ],
        CoefficientRules[Expand[projScalar], pdVars]
      ];
      Do[
        Module[{props = pt[[1]], num = Expand[pt[[2]]], numEW, numQCD, rEW, rQCD},
          If[Length[props] == 0 || TrueQ[num === 0], Continue[]];
          numEW = Coefficient[num, Global`GS, 0] /. Global`EL -> 1;
          numQCD = Coefficient[num, Global`GS, 2] /. Global`EL -> 1;
          If[numEW =!= 0,
            rEW = reducer[numEW, props];
            bareEWAnalytic += rEW["analytic"];
            Do[
              Module[{cT = item[[1]], fk = item[[2]], fSig = item[[3]], idxT = item[[4]]},
                amfPropsMap[fk] = fSig;
                If[!KeyExistsQ[amfBatchesEW, fk], amfBatchesEW[fk] = <||>];
                amfBatchesEW[fk][idxT] = Lookup[amfBatchesEW[fk], Key[idxT], 0] + cT;
              ],
              {item, rEW["amf_terms"]}
            ];
          ];
          If[numQCD =!= 0,
            rQCD = reducer[numQCD, props];
            bareQCDAnalytic += rQCD["analytic"];
            Do[
              Module[{cT = item[[1]], fk = item[[2]], fSig = item[[3]], idxT = item[[4]]},
                amfPropsMap[fk] = fSig;
                If[!KeyExistsQ[amfBatchesQCD, fk], amfBatchesQCD[fk] = <||>];
                amfBatchesQCD[fk][idxT] = Lookup[amfBatchesQCD[fk], Key[idxT], 0] + cT;
              ],
              {item, rQCD["amf_terms"]}
            ];
          ];
        ],
        {pt, parts}
      ];
    ],
    {k, Length[lAmps]}
  ];
  Print["[WS1-G1-4] ", spec["spec_id"], " xi=", xiTag, " reduction done: amf_ew_fams=", Length[amfBatchesEW], " amf_qcd_fams=", Length[amfBatchesQCD]];

  evalBatch[batchAssoc_Association, secTag_String] := Module[{sumV = 0},
    KeyValueMap[
      Function[{fKey, idxMap},
        Module[{fSig = amfPropsMap[fKey], m2List, sPairs, qA = Global`amfQ1, legList, amfProps, repR, numR, targets, amfSol},
          m2List = fSig[[1]]; sPairs = fSig[[2]];
          Which[
            Length[m2List] == 3,
              Module[{k1A = Global`amfK1, k2A = Global`amfK2, m1s, m2s, m3s, s12s, s13s, s23s},
                m1s = valToAMFSym[m2List[[1]]]; m2s = valToAMFSym[m2List[[2]]]; m3s = valToAMFSym[m2List[[3]]];
                s12s = valToAMFSym[sPairs[[1]]]; s13s = valToAMFSym[sPairs[[2]]]; s23s = valToAMFSym[sPairs[[3]]];
                legList = {k1A, k2A};
                amfProps = {qA^2 - m1s[[1]], (qA + k1A)^2 - m2s[[1]], (qA + k2A)^2 - m3s[[1]]};
                repR = {k1A^2 -> s12s[[1]], k2A^2 -> s13s[[1]], k1A*k2A -> Simplify[(s12s[[1]] + s13s[[1]] - s23s[[1]])/2]};
                numR = DeleteDuplicates[Join[m1s[[2]], m2s[[2]], m3s[[2]], s12s[[2]], s13s[[2]], s23s[[2]]]];
              ],
            Length[m2List] == 4,
              Module[{k1A = Global`amfK1, k2A = Global`amfK2, k3A = Global`amfK3,
                      m1s, m2s, m3s, m4s, s12s, s13s, s14s, s23s, s24s, s34s},
                m1s = valToAMFSym[m2List[[1]]]; m2s = valToAMFSym[m2List[[2]]]; m3s = valToAMFSym[m2List[[3]]]; m4s = valToAMFSym[m2List[[4]]];
                s12s = valToAMFSym[sPairs[[1]]]; s13s = valToAMFSym[sPairs[[2]]]; s14s = valToAMFSym[sPairs[[3]]];
                s23s = valToAMFSym[sPairs[[4]]]; s24s = valToAMFSym[sPairs[[5]]]; s34s = valToAMFSym[sPairs[[6]]];
                legList = {k1A, k2A, k3A};
                amfProps = {qA^2 - m1s[[1]], (qA + k1A)^2 - m2s[[1]], (qA + k2A)^2 - m3s[[1]], (qA + k3A)^2 - m4s[[1]]};
                repR = {
                  k1A^2 -> s12s[[1]], k2A^2 -> s13s[[1]], k3A^2 -> s14s[[1]],
                  k1A*k2A -> Simplify[(s12s[[1]] + s13s[[1]] - s23s[[1]])/2],
                  k1A*k3A -> Simplify[(s12s[[1]] + s14s[[1]] - s24s[[1]])/2],
                  k2A*k3A -> Simplify[(s13s[[1]] + s14s[[1]] - s34s[[1]])/2]
                };
                numR = DeleteDuplicates[Join[m1s[[2]], m2s[[2]], m3s[[2]], m4s[[2]],
                  s12s[[2]], s13s[[2]], s14s[[2]], s23s[[2]], s24s[[2]], s34s[[2]]]];
              ],
            True, failReg["Unexpected 1-loop AMFlow propagator count"]
          ];
          targets = Keys[idxMap];
          amfSol = evalFamilyAMF[{qA}, legList, amfProps, repR, numR, targets, spec["spec_id"] <> "_" <> secTag <> "_xi" <> xiTag];
          Do[
            Module[{cNum = Expand[N[Normal[Series[((idxMap[tIdx] /. {Global`regDim -> 4 - 2*Global`eps, Global`\[Mu] -> regMuVal}) /. kinNumRules) /. Normal[regMassNum], {Global`eps, 0, 2}]], wp]]},
              sumV = Expand[sumV + N[Normal[Series[cNum * amfSol[tIdx], {Global`eps, 0, 0}]], wp]];
            ],
            {tIdx, targets}
          ];
        ]
      ],
      batchAssoc
    ];
    sumV
  ];

  bareEWNum = Expand[eval1LAnalytic[bareEWAnalytic, kinNumRules, 0] + evalBatch[amfBatchesEW, "ew"]];
  bareQCDNum = Expand[eval1LAnalytic[bareQCDAnalytic, kinNumRules, 0] + evalBatch[amfBatchesQCD, "qcd"]];
  renEW = Expand[bareEWNum + ctEW + lszVal];
  renQCD = Expand[bareQCDNum + ctQCD];

  <|
    "born_count" -> Length[bAmps],
    "loop1_count" -> Length[lAmps],
    "ct1_count" -> Length[cAmps],
    "born_series" -> bornSeries,
    "bare_ew" -> bareEWNum,
    "ren_ew" -> renEW,
    "ren_qcd" -> renQCD,
    "amf_families_ew" -> Length[amfBatchesEW],
    "amf_families_qcd" -> Length[amfBatchesQCD]
  |>
];

ctRulesXi1 = loadCTRules[req["ct_rules_by_xi"]["1"]];
ctRulesXi2 = loadCTRules[req["ct_rules_by_xi"]["2"]];

resXi1 = evalAtXi[1, ctRulesXi1, "1"];
resXi2 = evalAtXi[2, ctRulesXi2, "2"];

(* Universal 1-loop QED & QCD IR pole operator purely from introspected (q1Ex, q3Ex, m3Ex, hasQCD) *)
computeIRSub[bornSer_] := Module[
  {cf = 4/3, sN = N[sEx, wp + 15], tN = N[tEx, wp + 15], m3N = N[m3Ex, wp + 15],
   uN = N[uEx, wp + 15], muN = N[regMuVal, wp + 15], ell, qed2, qed1, qcd1 = 0,
   beta, cuspR, logX, angLog, ewOp, qcdOp},
  ell = Log[4*Pi] - EulerGamma + Log[muN^2 / sN];
  qed2 = -2 * q1Ex^2;
  qed1 = -q1Ex^2 * (3 + 2*I*Pi) + qed2 * ell;
  If[TrueQ[q3Ex =!= 0],
    beta = Sqrt[1 - 4 * m3N^2 / sN];
    cuspR = (1 + beta^2) / (2 * beta);
    logX = If[Im[m3N^2] == 0, Log[(1 - beta)/(1 + beta)] + I*Pi, Log[(beta - 1)/(beta + 1)]];
    angLog = Log[(m3N^2 - tN) / (m3N^2 - uN)];
    qed1 = qed1 - 2 * q3Ex^2 * (1 + cuspR * logX) + 4 * q1Ex * q3Ex * angLog;
    If[hasQCD, qcd1 = -2 * cf * (1 + cuspR * logX)];
  ];
  ewOp = (qed2 / Global`eps^2 + qed1 / Global`eps) / (16 * Pi^2);
  qcdOp = (qcd1 / Global`eps) / (16 * Pi^2);
  <|
    "ew" -> Expand[N[Normal[Series[bornSer * ewOp, {Global`eps, 0, 0}]], wp]],
    "qcd" -> Expand[N[Normal[Series[bornSer * qcdOp, {Global`eps, 0, 0}]], wp]]
  |>
];

irMap = computeIRSub[resXi1["born_series"]];
rem1EW = Expand[resXi1["ren_ew"] - irMap["ew"]];
rem2EW = Expand[resXi2["ren_ew"] - irMap["ew"]];
rem1QCD = Expand[resXi1["ren_qcd"] - irMap["qcd"]];
rem2QCD = Expand[resXi2["ren_qcd"] - irMap["qcd"]];

uvMax1EW = Max[Abs[Coefficient[rem1EW, Global`eps, -2]], Abs[Coefficient[rem1EW, Global`eps, -1]]];
uvMax2EW = Max[Abs[Coefficient[rem2EW, Global`eps, -2]], Abs[Coefficient[rem2EW, Global`eps, -1]]];
uvMax1QCD = If[hasQCD, Max[Abs[Coefficient[rem1QCD, Global`eps, -2]], Abs[Coefficient[rem1QCD, Global`eps, -1]]], 0];
uvMax2QCD = If[hasQCD, Max[Abs[Coefficient[rem2QCD, Global`eps, -2]], Abs[Coefficient[rem2QCD, Global`eps, -1]]], 0];
uvMaxAll = Max[uvMax1EW, uvMax2EW, uvMax1QCD, uvMax2QCD];

gaugeDiffEW = Expand[resXi2["ren_ew"] - resXi1["ren_ew"]];
gaugeDiffMax = Max[Table[Abs[Coefficient[gaugeDiffEW, Global`eps, p]], {p, {-2, -1, 0}}]];
bareShiftMax = Max[Table[Abs[Coefficient[resXi2["bare_ew"] - resXi1["bare_ew"], Global`eps, p]], {p, {-1, 0}}]];
bornMag = Abs[Coefficient[resXi1["born_series"], Global`eps, 0]];

shaAfter = FileHash[req["model_path"], "SHA256", "HexString"];
passed = NumericQ[bornMag] && TrueQ[bornMag > 10^-12] &&
         NumericQ[uvMaxAll] && TrueQ[uvMaxAll < uvTol] &&
         NumericQ[gaugeDiffMax] && TrueQ[gaugeDiffMax < gaugeTol] &&
         NumericQ[bareShiftMax] && TrueQ[bareShiftMax > 10^-8] &&
         (shaAfter === rt["model_sha256_before"]);

ws1WriteJSON[repPath, <|
  "schema_version" -> "hep_agent.ws1_1loop_regression_entry.v1",
  "passed" -> passed,
  "i0_prescription" -> i0PrescStr,
  "spec_id" -> Lookup[spec, "spec_id", ""],
  "spec_sha256" -> Lookup[req, "spec_sha256", ""],
  "request_sha256" -> Lookup[req, "request_sha256", ""],
  "reaction" -> manifest["reaction"]["reaction_string"],
  "outgoing_spin_classes" -> outSpins,
  "has_qcd" -> hasQCD,
  "external_lsz_wl" -> ws1FormatCanonicalExpr[extLSZExpr],
  "born_count" -> resXi1["born_count"],
  "loop1_count" -> resXi1["loop1_count"],
  "ct1_count" -> resXi1["ct1_count"],
  "born_proj_eps0_mag" -> fmtMag[bornMag],
  "uv_residual_ew_xi1_max" -> fmtMag[uvMax1EW],
  "uv_residual_ew_xi2_max" -> fmtMag[uvMax2EW],
  "uv_residual_qcd_xi1_max" -> fmtMag[uvMax1QCD],
  "uv_residual_qcd_xi2_max" -> fmtMag[uvMax2QCD],
  "uv_residual_overall_max" -> fmtMag[uvMaxAll],
  "gauge_diff_ren_xi2_minus_xi1_max" -> fmtMag[gaugeDiffMax],
  "gauge_diff_ren_eps_m1" -> fmtMag[Coefficient[gaugeDiffEW, Global`eps, -1]],
  "gauge_diff_ren_eps_0" -> fmtMag[Coefficient[gaugeDiffEW, Global`eps, 0]],
  "bare_gauge_shift_xi2_minus_xi1_max" -> fmtMag[bareShiftMax],
  "amf_families_ew" -> resXi1["amf_families_ew"],
  "amf_families_qcd" -> resXi1["amf_families_qcd"],
  "zero_mod_edit_verified" -> (shaAfter === rt["model_sha256_before"]),
  "elapsed_seconds" -> N[AbsoluteTime[] - regStart]
|>];

Exit[If[TrueQ[passed], 0, 2]];
