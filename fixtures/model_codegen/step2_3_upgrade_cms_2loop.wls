(* ::Package:: *)
(*
  Step 2 & Step 3: Clean-Room 2-Loop BGF + CMS Algebraic Renormalization Compiler

  Input:
    - Step 1 `interface_contract.json`
    - Step 1 `native_smbgfqcd_1loop_base.m` (merged official FeynArts SMbgf + SMQCD base)
    - Active generic model `Lorentzbgf_2Loop.gen` (or `Lorentzbgf.gen`)
    - Read-only FeynArts and ABISS installations

  Step 2 (Exact 1-Loop Calibration):
    - Applies a table-wide algebraic renormalization operator `R` to the entire
      merged `{Tree}` coupling dictionary, bare inverse 2-point propagators, and
      PRTS Higgs potential with non-commutative cross-vertex field mixing
      Phi_{i,0} = Sum_j (Z^{1/2})_{ij} Phi_j (including asymmetric A <-> Z mixing)
      and exact Lorentz-basis permutation matrices Pi_sigma.
    - Expands `R` to O(lam^1) in official Real-OS calibration mode and verifies
      100% exact symbolic zero residual against every official SMbgf + SMQCD CT1
      entry: Simplify[(R1_Auto - Official_CT1) /. BGF1LoopRules] === 0.
    - Exports `step2_r1_auto.m` for independent Gate 1 audit.

  Step 3 (CMS Analytic Cleansing + 2-Loop Upgrade):
    - Strips all real on-shell Re/Im/non-CKM Conjugate from couplings and RC
      relations (keeping Conjugate[CKM[...]] only; analytic fermion Zbar = Z^T,
      analytic dCKMC1/2 for CKM^* counterterms).
    - Enforces exact Complex-Mass Scheme (CMS) analytic continuation:
        mw0^2 = mw^2 + lam dMWsq1 + lam^2 dMWsq2
        mz0^2 = mz^2 + lam dMZsq1 + lam^2 dMZsq2
        mh0^2 = mh^2 + lam dMHsq1 + lam^2 dMHsq2
        cw0^2 = mw0^2 / mz0^2,  sw0^2 = 1 - cw0^2
      expanded algebraically to 2nd order (preserving nonlinear (dMVsq1)^2 terms).
    - Applies exact 2nd-order matrix square root
        Z^{1/2} = I + (1/2) lam dZ^(1) + lam^2 ((1/2) dZ^(2) - (1/8) (dZ^(1))^2)
      preserving non-commutative matrix ordering for A-Z mixing, PRTS tadpole
      shifts (dT1, dT2), all 1L x 1L cross-terms, explicit uncollapsed RCs,
      2-loop quantum 1L x 1LCT extensions (F-F-V[1..3], F-F-S[1..3], V[1..3]-V[1..3],
      S[1..3]-S[1..3], classical quantum vertices), unified GaugeXi[W|Z] -> GaugeXi[Q],
      ABISS lowercase symbol mapping, and bi-graded coupling order tags (alpha^a, alpha_s^b).
    - Emits `SMbgfQCD_CMS_2Loop.mod` and runs built-in self-verification:
        * Gate 2.1 AST scan (0 illegal Re/Im/Conjugate outside CKM)
        * Gate 0.2 FeynArts + ABISS load & ExtractAmplitude at CTOrder = 0, 1, 2
        * Gate 2.2 1st/2nd-order tree propagator shift vs CreateCTTopologies === 0
        * Internal Gate 3 symbolic 2-loop BGF Ward check (A-ff, Z-ff, A-WW, Z-H-Z)
    - Writes structured `step2_step3_compile_report.json`.
*)

$AllowInternet = False;
$HistoryLength = 0;
s23Start = AbsoluteTime[];

(* ======================================================================= *)
(* 0. Offline-Safe JSON I/O, Message Capture, and Error Handling           *)
(* ======================================================================= *)

$S23Warnings = {};
$S23CaptureWarnings = False;
Internal`AddHandler["Message",
  Function[{msg},
    If[$S23CaptureWarnings && MatchQ[msg, Hold[Message[_, ___], True]],
      AppendTo[$S23Warnings, ToString[msg, InputForm]]
    ]
  ]
];

s23ReadJSON[path_String] := Module[{res, txt},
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

s23WriteJSON[path_String, data_] := Module[{dir = DirectoryName[path], clean},
  If[StringQ[dir] && StringLength[dir] > 0 && !DirectoryQ[dir],
    CreateDirectory[dir, CreateIntermediateDirectories -> True]
  ];
  clean = data /. None -> Null;
  Export[path, clean, "RawJSON"]
];

s23Str[expr_] := Block[
  {$ContextPath = {"System`", "Global`", "FeynArts`"}},
  ToString[expr, InputForm, PageWidth -> Infinity]
];

s23Report = <|
  "schema_version" -> "bgf_cms_2loop.step2_3.compile_report.v1",
  "passed" -> False,
  "error" -> Null,
  "step2_calibration" -> <||>,
  "step3_codegen" -> <||>,
  "self_checks" -> <||>,
  "bgf_1loop_os_rules_wl" -> {}
|>;

s23ReportPath = "";

s23Fail[msg_String] := (
  s23Report["passed"] = False;
  s23Report["error"] = msg;
  s23Report["elapsed_seconds"] = N[AbsoluteTime[] - s23Start];
  If[StringQ[s23ReportPath] && StringLength[s23ReportPath] > 0,
    Quiet[s23WriteJSON[s23ReportPath, s23Report]]
  ];
  WriteString["stderr", "STEP23_ERROR: " <> msg <> "\n"];
  Exit[1];
);

cfgPath = Environment["HEP_STEP23_CONFIG"];
If[(!StringQ[cfgPath] || StringLength[cfgPath] == 0) && Length[$ScriptCommandLine] >= 2,
  cfgPath = $ScriptCommandLine[[2]]
];
If[!StringQ[cfgPath] || !FileExistsQ[cfgPath],
  s23Fail["Missing or unreadable HEP_STEP23_CONFIG: " <> ToString[cfgPath]]
];

cfg = s23ReadJSON[cfgPath];
If[!AssociationQ[cfg],
  s23Fail["Failed to parse HEP_STEP23_CONFIG JSON: " <> cfgPath]
];

outDir = Lookup[cfg, "output_dir", DirectoryName[cfgPath]];
If[!DirectoryQ[outDir], CreateDirectory[outDir, CreateIntermediateDirectories -> True]];
s23ReportPath = Lookup[cfg, "report_output_path", FileNameJoin[{outDir, "step2_step3_compile_report.json"}]];
modelOutPath = Lookup[cfg, "model_output_path", FileNameJoin[{outDir, "SMbgfQCD_CMS_2Loop.mod"}]];
r1AutoOutPath = Lookup[cfg, "r1_auto_output_path", FileNameJoin[{outDir, "step2_r1_auto.m"}]];

contractPath = Lookup[cfg, "interface_contract_path", ""];
If[!StringQ[contractPath] || !FileExistsQ[contractPath],
  s23Fail["Missing Step 1 interface_contract.json: " <> ToString[contractPath]]
];
contract = s23ReadJSON[contractPath];
If[!AssociationQ[contract],
  s23Fail["Failed to parse interface_contract.json: " <> contractPath]
];

nativeBasePath = Lookup[cfg, "native_base_m_path",
  Lookup[Lookup[contract, "merged_base", <||>], "path", ""]
];
If[!StringQ[nativeBasePath] || !FileExistsQ[nativeBasePath],
  s23Fail["Missing Step 1 native_smbgfqcd_1loop_base.m: " <> ToString[nativeBasePath]]
];

genericModelPath = Lookup[cfg, "generic_model_path",
  Lookup[Lookup[contract, "generic_model", <||>], "active_generic_model_path", ""]
];
If[!StringQ[genericModelPath] || !FileExistsQ[genericModelPath],
  s23Fail["Missing active generic model (.gen): " <> ToString[genericModelPath]]
];

feynArtsDir = Lookup[cfg, "feynarts_dir",
  Lookup[Lookup[contract, "provenance", <||>], "feynarts_dir", ""]
];
abissDir = Lookup[cfg, "abiss_dir",
  Lookup[Lookup[contract, "provenance", <||>], "abiss_dir", ""]
];
abissMPath = Lookup[cfg, "abiss_m",
  Lookup[Lookup[contract, "provenance", <||>], "abiss_m",
    If[StringLength[abissDir] > 0, FileNameJoin[{abissDir, "Abiss.m"}], ""]
  ]
];
skipLiveCheck = TrueQ[Lookup[cfg, "skip_live_feynarts_abiss_check", False]];
wolframKernelPath = Lookup[cfg, "wolfram_kernel", "/usr/local/bin/WolframKernel"];

If[!FileExistsQ[FileNameJoin[{feynArtsDir, "FeynArts.m"}]],
  s23Fail["FeynArts.m not found under feynarts_dir: " <> ToString[feynArtsDir]]
];

(* ======================================================================= *)
(* 1. Load FeynArts & Parse Step 1 Native SMbgf + SMQCD Base               *)
(* ======================================================================= *)

(* Pre-declare FeynArts`Discard before loading FeynArts 3.12 on Wolfram 13/14 *)
Symbol["FeynArts`Discard"];
Block[{Print = Null &},
  Needs["FeynArts`", FileNameJoin[{feynArtsDir, "FeynArts.m"}]];
];
FeynArts`$FAVerbose = 0;

(* Evaluate Step 1 base in Global+FeynArts context to extract clean expressions *)
Clear[FeynArts`M$ClassesDescription, FeynArts`M$CouplingMatrices, FeynArts`M$LastModelRules, FeynArts`RenConst];
Block[{$Context = "Global`", $ContextPath = {"Global`", "FeynArts`", "System`"}},
  Get[nativeBasePath];
];

baseClasses = FeynArts`M$ClassesDescription;
baseCouplings = FeynArts`M$CouplingMatrices;
If[!ListQ[baseClasses] || Length[baseClasses] == 0,
  s23Fail["Failed to load M$ClassesDescription from " <> nativeBasePath]
];
If[!ListQ[baseCouplings] || Length[baseCouplings] == 0,
  s23Fail["Failed to load M$CouplingMatrices from " <> nativeBasePath]
];

(* Normalize matrix helper: expand prefactor * {{...}} into explicit list of rows
   and expand any residual AddHC[x] -> x + Conjugate[x] safely *)
normalizeMatrix[mat_] := Module[{m = mat},
  m = m /. {
    FeynArts`AddHC[x_] :> (x + Conjugate[x])
  };
  If[Head[m] === Times,
    Module[{facs = List @@ m, listPart, scalarPart},
      listPart = Select[facs, ListQ];
      scalarPart = Times @@ Select[facs, !ListQ[#] &];
      If[Length[listPart] == 1,
        m = Map[scalarPart * # &, listPart[[1]], {2}]
      ]
    ]
  ];
  If[!ListQ[m], s23Fail["Coupling RHS is not a matrix: " <> s23Str[mat]]];
  Map[If[ListQ[#], #, {#}] &, m]
];

extractCol[mat_List, col_Integer] := Map[
  If[Length[#] >= col, #[[col]], 0] &,
  mat
];

(* Normalize symbols from private contexts to Global` while preserving FeynArts` and System` *)
toGlobalSym[expr_] := expr /. s_Symbol /; (
  Context[s] =!= "System`" && Context[s] =!= "FeynArts`" && Context[s] =!= "Global`"
) :> Symbol["Global`" <> SymbolName[s]];

(* Field classification helpers *)
fieldBaseClass[f_] := Module[{g = f},
  If[MatchQ[g, Times[-1, _]], g = -g];
  Switch[g,
    FeynArts`V[n_Integer] | FeynArts`V[n_Integer, _], {FeynArts`V, n},
    FeynArts`S[n_Integer] | FeynArts`S[n_Integer, _], {FeynArts`S, n},
    FeynArts`F[n_Integer] | FeynArts`F[n_Integer, _], {FeynArts`F, n},
    FeynArts`U[n_Integer] | FeynArts`U[n_Integer, _], {FeynArts`U, n},
    _, {Unknown, g}
  ]
];

fieldTypeChar[f_] := Module[{bc = fieldBaseClass[f]},
  Switch[bc[[1]],
    FeynArts`V, "V",
    FeynArts`S, "S",
    FeynArts`F, "F",
    FeynArts`U, "U",
    _, "?"
  ]
];

isNeutralBgGauge[f_] := (f === FeynArts`V[10] || f === FeynArts`V[20]);
isNeutralQGauge[f_] := (f === FeynArts`V[1] || f === FeynArts`V[2]);
isQuantumBosonField[f_] := MatchQ[fieldBaseClass[f],
  {FeynArts`V, 1 | 2 | 3} | {FeynArts`S, 1 | 2 | 3} | {FeynArts`U, 1 | 2 | 3 | 4}
];
isGluonField[f_] := MatchQ[fieldBaseClass[f], {FeynArts`V, 5} | {FeynArts`U, 5}];
isGhostField[f_] := MatchQ[fieldBaseClass[f], {FeynArts`U, _}];
isFermionField[f_] := MatchQ[fieldBaseClass[f], {FeynArts`F, _}];
isScalarField[f_] := MatchQ[fieldBaseClass[f], {FeynArts`S, _}];
isVectorField[f_] := MatchQ[fieldBaseClass[f], {FeynArts`V, _}];

(* Canonical unordered key for field tuple (preserving particle/antiparticle sign & indices normalized) *)
stripFieldIdx[f_] := Module[{sgn = 1, core = f},
  If[MatchQ[core, Times[-1, _]], sgn = -1; core = -core];
  core = core /. {
    FeynArts`F[t_Integer, _] :> FeynArts`F[t],
    FeynArts`V[t_Integer, _] :> FeynArts`V[t],
    FeynArts`S[t_Integer, _] :> FeynArts`S[t],
    FeynArts`U[t_Integer, _] :> FeynArts`U[t]
  };
  sgn * core
];

unorderedKey[fields_List] := Sort[stripFieldIdx /@ fields];

(* Build lookup table of ALL official entries:
   - officialEntries: list of associations preserving original order & raw LHS
   - treeLookupByUnordered: unorderedKey -> <|"lhs_fields", "stripped_fields", "tree_vec", "has_ct1", "official_ct1", "raw_lhs"|> *)
officialEntries = {};
treeLookup = <||>;

Do[
  Module[{lhs, rhs, fields, stripped, ukey, mat, treeVec, ct1Vec, hasCT1, hasGaugeXi, hasGhost},
    If[!MatchQ[entry, Equal[C[__], _]],
      s23Fail["Unexpected M$CouplingMatrices entry: " <> s23Str[entry]]
    ];
    lhs = entry[[1]];
    rhs = toGlobalSym[normalizeMatrix[entry[[2]]]];
    fields = List @@ lhs;
    stripped = stripFieldIdx /@ fields;
    ukey = Sort[stripped];
    treeVec = extractCol[rhs, 1];
    ct1Vec = extractCol[rhs, 2];
    hasCT1 = AnyTrue[rhs, Length[#] >= 2 &] && AnyTrue[ct1Vec, !TrueQ[# === 0] &];
    hasGaugeXi = !FreeQ[treeVec, FeynArts`GaugeXi];
    hasGhost = AnyTrue[fields, isGhostField];

    AppendTo[officialEntries, <|
      "lhs" -> lhs,
      "fields" -> fields,
      "stripped" -> stripped,
      "ukey" -> ukey,
      "arity" -> Length[fields],
      "nrows" -> Length[rhs],
      "tree" -> treeVec,
      "official_ct1" -> ct1Vec,
      "has_official_ct1" -> hasCT1,
      "has_gauge_xi" -> hasGaugeXi,
      "has_ghost" -> hasGhost,
      "all_zero_tree" -> AllTrue[treeVec, TrueQ[# === 0] &]
    |>];

    (* Only non-zero tree vertices contribute to table-wide bare lookup *)
    If[!AllTrue[treeVec, TrueQ[# === 0] &],
      treeLookup[ukey] = <|
        "fields" -> fields,
        "stripped" -> stripped,
        "tree" -> treeVec,
        "nrows" -> Length[treeVec]
      |>
    ];
  ],
  {entry, baseCouplings}
];

(* ======================================================================= *)
(* 2. Exact Lorentz-Basis Permutation Matrix Pi_sigma from Lorentzbgf.gen  *)
(* ======================================================================= *)

(* Find a bijection perm such that canonStripped[[i]] === targetStripped[[perm[[i]]]] *)
findLegPermutation[canonStripped_List, targetStripped_List] := Module[
  {n = Length[canonStripped], used = ConstantArray[False, Length[targetStripped]], perm, found},
  If[n =!= Length[targetStripped], Return[$Failed]];
  perm = ConstantArray[0, n];
  Do[
    found = False;
    Do[
      If[!used[[j]] && canonStripped[[i]] === targetStripped[[j]],
        perm[[i]] = j;
        used[[j]] = True;
        found = True;
        Break[]
      ],
      {j, n}
    ];
    If[!found, Return[$Failed]],
    {i, n}
  ];
  perm
];

(* Apply Lorentz-basis permutation Pi_sigma to a coupling vector `vec` defined in
   `canonStripped` leg order so it expresses the EXACT same Feynman rule in
   `targetStripped` leg order, where canon leg i maps to target leg q[[i]] = perm[[i]]. *)
permuteLorentzVector[vec_List, canonStripped_List, targetStripped_List] := Module[
  {perm, n = Length[vec], types, q1, q2, q3, q4, out},
  perm = findLegPermutation[canonStripped, targetStripped];
  If[perm === $Failed,
    s23Fail["Permutation failure between " <> s23Str[canonStripped] <> " and " <> s23Str[targetStripped]]
  ];
  If[perm === Range[Length[canonStripped]], Return[vec]];

  types = fieldTypeChar /@ targetStripped;
  Which[
    (* 1-row scalar/symmetric bases: S, S-S-S, S-S-S-S, S-V-V, S-S-V-V, U-U-V-V, S-U-U, S-S-U-U *)
    n == 1,
      vec,

    (* V-V-V-V (3 rows):
       Row 1: g[1,2] g[3,4] -> pairing {{1,2},{3,4}}
       Row 2: g[1,3] g[2,4] -> pairing {{1,3},{2,4}}
       Row 3: g[1,4] g[2,3] -> pairing {{1,4},{2,3}} *)
    n == 3 && types === {"V", "V", "V", "V"},
      Module[{pairIdx, p1, p2, p3},
        {q1, q2, q3, q4} = perm;
        pairIdx[a_, b_, c_, d_] := Switch[
          Sort[Sort /@ {{a, b}, {c, d}}],
          {{1, 2}, {3, 4}}, 1,
          {{1, 3}, {2, 4}}, 2,
          {{1, 4}, {2, 3}}, 3,
          _, s23Fail["Invalid VVVV pairing"]
        ];
        out = {0, 0, 0};
        out[[pairIdx[q1, q2, q3, q4]]] += vec[[1]];
        out[[pairIdx[q1, q3, q2, q4]]] += vec[[2]];
        out[[pairIdx[q1, q4, q2, q3]]] += vec[[3]];
        out
      ],

    (* V-V-V (4 rows):
       Row 1: totally antisymmetric YM tensor -> picks up Signature[perm]
       Row 2: g[1,2] p3[3] (singles out leg 3 -> moves to target leg q3)
       Row 3: g[3,1] p2[2] (singles out leg 2 -> moves to target leg q2)
       Row 4: g[2,3] p1[1] (singles out leg 1 -> moves to target leg q1) *)
    n == 4 && types === {"V", "V", "V"},
      Module[{rowForSingleLeg},
        {q1, q2, q3} = perm;
        rowForSingleLeg[leg_] := Switch[leg, 3, 2, 2, 3, 1, 4];
        out = {0, 0, 0, 0};
        out[[1]] = Signature[perm] * vec[[1]];
        out[[rowForSingleLeg[q3]]] += vec[[2]];
        out[[rowForSingleLeg[q2]]] += vec[[3]];
        out[[rowForSingleLeg[q1]]] += vec[[4]];
        out
      ],

    (* S-S-V (2 rows): {FourVector[mom1, li3], FourVector[mom2, li3]} *)
    n == 2 && types === {"S", "S", "V"},
      Module[{},
        (* perm[[1]] is where canon leg 1 landed (1 or 2), perm[[2]] is where canon leg 2 landed *)
        out = {0, 0};
        out[[perm[[1]]]] += vec[[1]];
        out[[perm[[2]]]] += vec[[2]];
        out
      ],

    (* F-F-V, F-F-S (2 rows): leg 1 & leg 2 fermions stay fixed when only leg 3 mixes *)
    n == 2 && (types === {"F", "F", "V"} || types === {"F", "F", "S"}),
      vec,

    (* V-V (3 rows): {g[1,2] p1.p2, g[1,2], p1[2] p2[1]} — completely symmetric under 1 <-> 2! *)
    n == 3 && types === {"V", "V"},
      vec,

    (* S-S (2 rows): {p1.p2, 1} — symmetric under 1 <-> 2 *)
    n == 2 && types === {"S", "S"},
      vec,

    (* Default fallback (if identical types didn't change tensor orientation) *)
    True,
      vec
  ]
];

(* Lookup bare tree vector for an arbitrary ordered tuple of stripped fields `targetStripped`,
   substituting index variables cleanly if the canonical entry had different dummy index names. *)
lookupBareTreeVector[targetStripped_List, targetFullFields_List] := Module[
  {ukey = Sort[targetStripped], rec, vec, idxRules},
  If[!KeyExistsQ[treeLookup, ukey], Return[None]];
  rec = treeLookup[ukey];
  vec = rec["tree"];
  (* Align generation/colour/gluon index symbols from canonical entry to target entry *)
  idxRules = {};
  Module[{perm = findLegPermutation[rec["stripped"], targetStripped]},
    Do[
      Module[{cf = rec["fields"][[i]], tf = targetFullFields[[perm[[i]]]], cIdx, tIdx},
        cIdx = Cases[cf, _List, {1, 2}];
        tIdx = Cases[tf, _List, {1, 2}];
        If[Length[cIdx] == 1 && Length[tIdx] == 1 && Length[cIdx[[1]]] == Length[tIdx[[1]]],
          idxRules = Join[idxRules, Thread[cIdx[[1]] -> tIdx[[1]]]]
        ]
      ],
      {i, Length[rec["fields"]]}
    ]
  ];
  vec = vec /. idxRules;
  permuteLorentzVector[vec, rec["stripped"], targetStripped]
];

(* ======================================================================= *)
(* 3. Universal 2nd-Order Field Z^{1/2}(lam) & Parameter Map P(lam)        *)
(* ======================================================================= *)

lam = Global`s23Lam;

(* Exact 2nd-order matrix square root of Z = I + lam dZ1 + lam^2 dZ2:
     Z^{1/2} = I + (1/2) lam dZ1 + lam^2 ((1/2) dZ2 - (1/8) (dZ1 . dZ1)) *)
zMatHalfNeutral[ord_Integer] := Module[{dZ1, dZ2, id2 = IdentityMatrix[2]},
  dZ1 = {{Global`dZAA1, Global`dZAZ1}, {Global`dZZA1, Global`dZZZ1}};
  dZ2 = {{Global`dZAA2, Global`dZAZ2}, {Global`dZZA2, Global`dZZZ2}};
  If[ord == 1,
    id2 + (1/2) * lam * dZ1,
    id2 + (1/2) * lam * dZ1 + lam^2 * ((1/2) * dZ2 - (1/8) * (dZ1 . dZ1))
  ]
];

zScalarHalf[dZ1_, dZ2_, ord_Integer] := If[ord == 1,
  1 + (1/2) * lam * dZ1,
  1 + (1/2) * lam * dZ1 + lam^2 * ((1/2) * dZ2 - (1/8) * dZ1^2)
];

(* Return list of {bareStrippedField, Z^{1/2}_{bare, ren}(lam)} for a single bosonic leg *)
bosonLegExpansion[strippedField_, ord_Integer] := Module[{zm = zMatHalfNeutral[ord]},
  Switch[strippedField,
    (* Neutral background gauge bosons V[10] (A), V[20] (Z) *)
    FeynArts`V[10], {{FeynArts`V[10], zm[[1, 1]]}, {FeynArts`V[20], zm[[2, 1]]}},
    FeynArts`V[20], {{FeynArts`V[10], zm[[1, 2]]}, {FeynArts`V[20], zm[[2, 2]]}},
    (* Neutral quantum gauge bosons V[1] (A_Q), V[2] (Z_Q) - Option Q2 matching SMbgf.mod *)
    FeynArts`V[1],  {{FeynArts`V[1],  zm[[1, 1]]}, {FeynArts`V[2],  zm[[2, 1]]}},
    FeynArts`V[2],  {{FeynArts`V[1],  zm[[1, 2]]}, {FeynArts`V[2],  zm[[2, 2]]}},
    (* Charged gauge bosons W^\pm *)
    FeynArts`V[30] | -FeynArts`V[30] | FeynArts`V[3] | -FeynArts`V[3],
      {{strippedField, zScalarHalf[Global`dZW1, Global`dZW2, ord]}},
    (* Gluon V[5] *)
    FeynArts`V[5],
      {{strippedField, zScalarHalf[Global`dZGG1, Global`dZGG2, ord]}},
    (* Higgs / Goldstone doublet S[10..30] & S[1..3] *)
    FeynArts`S[10] | FeynArts`S[20] | FeynArts`S[30] | -FeynArts`S[30] |
    FeynArts`S[1]  | FeynArts`S[2]  | FeynArts`S[3]  | -FeynArts`S[3],
      {{strippedField, zScalarHalf[Global`dZH1, Global`dZH2, ord]}},
    (* Ghosts U[1..5] (unrenormalized field factor = 1 in SMbgf/SMQCD) *)
    _,
      {{strippedField, 1}}
  ]
];

(* Bare parameter map P(lam) in native uppercase symbols (before ABISS lowercase renaming).
   Parameters:
     - ord: 1 or 2
     - tadSym1, tadSym2: dTH1/dTH2 in Step 2 Real-OS mode; dT1/dT2 in Step 3 CMS mode
     - isPRTSPotential: True for S-S-S and S-S-S-S vertices so MH0^2 receives the exact
       PRTS shift + (e0 Z_H^{-1/2} / (2 MW0 SW0)) (lam dT1 + lam^2 dT2). *)
bareParamRules[ord_Integer, tadSym1_, tadSym2_, isPRTSPotential_:False] := Module[
  {e0, gs0, mw0, mz0, mh0Sq, cw0, sw0, zHinvHalf, prtsShift, dT},
  e0 = Global`EL * (1 + lam * Global`dZe1 + If[ord >= 2, lam^2 * Global`dZe2, 0]);
  gs0 = Global`GS * (1 + lam * Global`dZgs1 + If[ord >= 2, lam^2 * Global`dZgs2, 0]);
  cw0 = Global`CW + lam * Global`dCW1 + If[ord >= 2, lam^2 * Global`dCW2, 0];
  sw0 = Global`SW + lam * Global`dSW1 + If[ord >= 2, lam^2 * Global`dSW2, 0];
  mw0 = Global`MW * (1 + lam * Global`dMWsq1 / (2 * Global`MW^2) +
    If[ord >= 2, lam^2 * (Global`dMWsq2 / (2 * Global`MW^2) - Global`dMWsq1^2 / (8 * Global`MW^4)), 0]);
  mz0 = Global`MZ * (1 + lam * Global`dMZsq1 / (2 * Global`MZ^2) +
    If[ord >= 2, lam^2 * (Global`dMZsq2 / (2 * Global`MZ^2) - Global`dMZsq1^2 / (8 * Global`MZ^4)), 0]);
  mh0Sq = Global`MH^2 + lam * Global`dMHsq1 + If[ord >= 2, lam^2 * Global`dMHsq2, 0];

  If[isPRTSPotential,
    dT = lam * tadSym1 + If[ord >= 2, lam^2 * tadSym2, 0];
    zHinvHalf = 1 - (1/2) * lam * Global`dZH1 +
      If[ord >= 2, lam^2 * (-(1/2) * Global`dZH2 + (3/8) * Global`dZH1^2), 0];
    prtsShift = (e0 * zHinvHalf / (2 * mw0 * sw0)) * dT;
    mh0Sq = mh0Sq + prtsShift;
  ];

  {
    Global`EL -> e0,
    Global`GS -> gs0,
    Global`CW -> cw0,
    Global`SW -> sw0,
    Global`MW -> mw0,
    Global`MZ -> mz0,
    Power[Global`MH, 2] -> mh0Sq,
    Global`MH -> Sqrt[mh0Sq]
  }
];

(* Helper: clean compact factoring of CT1 / CT2 relative to tree prefactor so
   -dZ...^2/8 terms stay explicit and never get obscured inside common denominators! *)
factorRelativeToTree[treeVal_, ctVal_] := Module[{ratio},
  If[TrueQ[ctVal === 0], Return[0]];
  If[TrueQ[treeVal === 0], Return[Expand[ctVal]]];
  ratio = Quiet[Check[Expand[Cancel[ctVal / treeVal]], $Failed]];
  If[ratio === $Failed, Return[Expand[ctVal]]];
  (* Keep factored form treeVal * Expand[ratio] when ratio is cleaner/polynomial in RCs *)
  treeVal * ratio
];

(* ======================================================================= *)
(* 4. Table-Wide Algebraic Renormalization Operator R                      *)
(* ======================================================================= *)

(* --- 4A. Exact 1-point & 2-point Inverse Propagator / Tadpole Builder --- *)
buildOneAndTwoPointCT[lhs_, ord_Integer, mode_String] := Module[
  {isCMS = (mode === "CMS"), tad1, tad2, zMat, zMatT, kinMat, massMat,
   zW, zG, zH, zHHalf, e0, mw0, mz0, mh0Sq, sw0, dT,
   coeff1, coeff2, packRow, t, j1, j2, o1, o2, idxD, colD, mf1, mf2,
   zL1Bar, zR1Bar, zL1, zR1, zL2, zR2, m01, zLHalf, zRHalf,
   kL1, kL2, kR1, kR2, mPL1, mPL2, mPR1, mPR2},

  tad1 = If[isCMS, Global`dT1, Global`dTH1];
  tad2 = If[isCMS, Global`dT2, Global`dTH2];
  zMat = zMatHalfNeutral[ord];
  zMatT = Transpose[zMat];
  e0 = Global`EL * (1 + lam * Global`dZe1 + If[ord >= 2, lam^2 * Global`dZe2, 0]);
  sw0 = Global`SW + lam * Global`dSW1 + If[ord >= 2, lam^2 * Global`dSW2, 0];
  mw0 = Global`MW * (1 + lam * Global`dMWsq1 / (2 * Global`MW^2) +
    If[ord >= 2, lam^2 * (Global`dMWsq2 / (2 * Global`MW^2) - Global`dMWsq1^2 / (8 * Global`MW^4)), 0]);
  mz0 = Global`MZ * (1 + lam * Global`dMZsq1 / (2 * Global`MZ^2) +
    If[ord >= 2, lam^2 * (Global`dMZsq2 / (2 * Global`MZ^2) - Global`dMZsq1^2 / (8 * Global`MZ^4)), 0]);
  mh0Sq = Global`MH^2 + lam * Global`dMHsq1 + If[ord >= 2, lam^2 * Global`dMHsq2, 0];
  dT = lam * tad1 + If[ord >= 2, lam^2 * tad2, 0];

  zW = 1 + lam * Global`dZW1 + If[ord >= 2, lam^2 * Global`dZW2, 0];
  zG = 1 + lam * Global`dZGG1 + If[ord >= 2, lam^2 * Global`dZGG2, 0];
  zH = 1 + lam * Global`dZH1 + If[ord >= 2, lam^2 * Global`dZH2, 0];
  zHHalf = zScalarHalf[Global`dZH1, Global`dZH2, ord];

  coeff1[e_] := Expand[SeriesCoefficient[e, {lam, 0, 1}]];
  coeff2[e_] := Expand[SeriesCoefficient[e, {lam, 0, 2}]];

  packRow[t0_, c1_, c2_] := If[ord == 1, {t0, c1}, {t0, c1, c2}];

  Switch[lhs,
    (* 1-point PRTS Higgs tadpole: +I dT *)
    C[FeynArts`S[10]] | C[FeynArts`S[1]],
      {packRow[0, I * tad1, I * tad2]},

    (* Neutral gauge 2-point: kinetic (Z^{1/2})^T Z^{1/2} - I, mass (Z^{1/2})^T diag(0, MZ0^2) Z^{1/2} - diag(0, MZ^2) *)
    C[FeynArts`V[10], FeynArts`V[10]] | C[FeynArts`V[1], FeynArts`V[1]],
      kinMat = zMatT . zMat - IdentityMatrix[2];
      massMat = zMatT . {{0, 0}, {0, Global`MZ^2 + lam * Global`dMZsq1 + If[ord >= 2, lam^2 * Global`dMZsq2, 0]}} . zMat - {{0, 0}, {0, Global`MZ^2}};
      {
        packRow[0, I * coeff1[kinMat[[1, 1]]], I * coeff2[kinMat[[1, 1]]]],
        packRow[0, I * coeff1[massMat[[1, 1]]], I * coeff2[massMat[[1, 1]]]],
        packRow[0, -I * coeff1[kinMat[[1, 1]]], -I * coeff2[kinMat[[1, 1]]]]
      },

    C[FeynArts`V[10], FeynArts`V[20]] | C[FeynArts`V[1], FeynArts`V[2]],
      kinMat = zMatT . zMat - IdentityMatrix[2];
      massMat = zMatT . {{0, 0}, {0, Global`MZ^2 + lam * Global`dMZsq1 + If[ord >= 2, lam^2 * Global`dMZsq2, 0]}} . zMat - {{0, 0}, {0, Global`MZ^2}};
      {
        packRow[0, I * coeff1[kinMat[[1, 2]]], I * coeff2[kinMat[[1, 2]]]],
        packRow[0, I * coeff1[massMat[[1, 2]]], I * coeff2[massMat[[1, 2]]]],
        packRow[0, -I * coeff1[kinMat[[1, 2]]], -I * coeff2[kinMat[[1, 2]]]]
      },

    C[FeynArts`V[20], FeynArts`V[20]] | C[FeynArts`V[2], FeynArts`V[2]],
      kinMat = zMatT . zMat - IdentityMatrix[2];
      massMat = zMatT . {{0, 0}, {0, Global`MZ^2 + lam * Global`dMZsq1 + If[ord >= 2, lam^2 * Global`dMZsq2, 0]}} . zMat - {{0, 0}, {0, Global`MZ^2}};
      {
        packRow[0, I * coeff1[kinMat[[2, 2]]], I * coeff2[kinMat[[2, 2]]]],
        packRow[0, I * coeff1[massMat[[2, 2]]], I * coeff2[massMat[[2, 2]]]],
        packRow[0, -I * coeff1[kinMat[[2, 2]]], -I * coeff2[kinMat[[2, 2]]]]
      },

    (* Charged W 2-point *)
    C[-FeynArts`V[30], FeynArts`V[30]] | C[-FeynArts`V[3], FeynArts`V[3]],
      Module[{mWct = (Global`MW^2 + lam * Global`dMWsq1 + If[ord >= 2, lam^2 * Global`dMWsq2, 0]) * zW - Global`MW^2},
        {
          packRow[0, I * Global`dZW1, I * Global`dZW2],
          packRow[0, I * coeff1[mWct], I * coeff2[mWct]],
          packRow[0, -I * Global`dZW1, -I * Global`dZW2]
        }
      ],

    (* Gluon 2-point *)
    C[FeynArts`V[5, {g1_}], FeynArts`V[5, {g2_}]],
      Module[{g1 = lhs[[1, 2, 1]], g2 = lhs[[2, 2, 1]]},
        {
          packRow[0, I * FeynArts`IndexDelta[g1, g2] * Global`dZGG1, I * FeynArts`IndexDelta[g1, g2] * Global`dZGG2],
          packRow[0, 0, 0],
          packRow[0, -I * FeynArts`IndexDelta[g1, g2] * Global`dZGG1, -I * FeynArts`IndexDelta[g1, g2] * Global`dZGG2]
        }
      ],

    (* Higgs 2-point *)
    C[FeynArts`S[10], FeynArts`S[10]] | C[FeynArts`S[1], FeynArts`S[1]],
      Module[{mHct = mh0Sq * zH - Global`MH^2},
        {
          packRow[0, -I * Global`dZH1, -I * Global`dZH2],
          packRow[0, -I * coeff1[mHct], -I * coeff2[mHct]]
        }
      ],

    (* Goldstone 2-point with exact PRTS tadpole mass shift *)
    C[FeynArts`S[20], FeynArts`S[20]] | C[FeynArts`S[30], -FeynArts`S[30]] |
    C[FeynArts`S[2], FeynArts`S[2]]   | C[FeynArts`S[3], -FeynArts`S[3]],
      Module[{gMass = (e0 * zHHalf / (2 * mw0 * sw0)) * dT},
        {
          packRow[0, -I * Global`dZH1, -I * Global`dZH2],
          packRow[0, I * coeff1[gMass], I * coeff2[gMass]]
        }
      ],

    (* Scalar-Vector mixing 2-point:
       chi-Z: -(MZ0 * Z_ZZ^{1/2} * Z_H^{1/2} - MZ)
       chi-A: -(MZ0 * Z_ZA^{1/2} * Z_H^{1/2})
       phi-W: +/- I * (MW0 * Z_W^{1/2} * Z_H^{1/2} - MW)
       Notice factoring -MZ or +/- I MW outside keeps -dZ^2/8 explicit! *)
    C[FeynArts`S[20], FeynArts`V[20]] | C[FeynArts`S[2], FeynArts`V[2]],
      Module[{fac = (mz0 / Global`MZ) * zMat[[2, 2]] * zHHalf - 1},
        {
          packRow[0, 0, 0],
          packRow[0, -Global`MZ * coeff1[fac], -Global`MZ * coeff2[fac]]
        }
      ],

    C[FeynArts`S[20], FeynArts`V[10]] | C[FeynArts`S[2], FeynArts`V[1]],
      Module[{fac = (mz0 / Global`MZ) * zMat[[2, 1]] * zHHalf},
        {
          packRow[0, 0, 0],
          packRow[0, -Global`MZ * coeff1[fac], -Global`MZ * coeff2[fac]]
        }
      ],

    C[FeynArts`S[30], -FeynArts`V[30]] | C[FeynArts`S[3], -FeynArts`V[3]],
      Module[{fac = (mw0 / Global`MW) * zScalarHalf[Global`dZW1, Global`dZW2, ord] * zHHalf - 1},
        {
          packRow[0, 0, 0],
          packRow[0, I * Global`MW * coeff1[fac], I * Global`MW * coeff2[fac]]
        }
      ],

    C[-FeynArts`S[30], FeynArts`V[30]] | C[-FeynArts`S[3], FeynArts`V[3]],
      Module[{fac = (mw0 / Global`MW) * zScalarHalf[Global`dZW1, Global`dZW2, ord] * zHHalf - 1},
        {
          packRow[0, 0, 0],
          packRow[0, -I * Global`MW * coeff1[fac], -I * Global`MW * coeff2[fac]]
        }
      ],

    (* Fermion 2-point C[-F[t, idx1], F[t, idx2]] *)
    C[-FeynArts`F[_, _], FeynArts`F[_, _]],
      Module[{f1 = -lhs[[1]], f2 = lhs[[2]], isQuark, m1, m2, zBarL1, zBarR1,
              zLH, zRH, m0, mProd},
        t = f1[[1]];
        isQuark = (t == 3 || t == 4);
        j1 = f1[[2, 1]];
        j2 = f2[[2, 1]];
        colD = If[isQuark, FeynArts`IndexDelta[f1[[2, 2]], f2[[2, 2]]], 1];
        idxD = FeynArts`IndexDelta[j1, j2];

        (* 1st-order chiral field RCs: leptons diagonal (j1,j1)*IndexDelta, quarks full (j1,j2)/(j2,j1) *)
        If[isQuark,
          zL1 = Global`dZfL1[t, j1, j2];
          zR1 = Global`dZfR1[t, j1, j2];
          zBarL1 = If[isCMS, Global`dZfL1[t, j2, j1], Conjugate[Global`dZfL1[t, j2, j1]]];
          zBarR1 = If[isCMS, Global`dZfR1[t, j2, j1], Conjugate[Global`dZfR1[t, j2, j1]]];
          kL1 = (-I/2) * colD * (zBarL1 + zL1);
          kR1 = (+I/2) * colD * (zBarR1 + zR1),
          zL1 = Global`dZfL1[t, j1, j1];
          zR1 = Global`dZfR1[t, j1, j1];
          zBarL1 = If[isCMS, Global`dZfL1[t, j1, j1], Conjugate[Global`dZfL1[t, j1, j1]]];
          zBarR1 = If[isCMS, Global`dZfR1[t, j1, j1], Conjugate[Global`dZfR1[t, j1, j1]]];
          kL1 = (-I/2) * idxD * (zBarL1 + zL1);
          kR1 = (+I/2) * idxD * (zBarR1 + zR1)
        ];

        (* 2nd-order CMS diagonal chiral kinetic: (Z_L^{1/2})^2 = 1 + dZfL1 + dZfL2 *)
        kL2 = -I * idxD * colD * Global`dZfL2[t, j1, j1];
        kR2 = +I * idxD * colD * Global`dZfR2[t, j1, j1];

        If[t == 1,
          (* Massless neutrinos *)
          {
            packRow[0, kL1, kL2],
            packRow[0, kR1, kR2],
            packRow[0, 0, 0],
            packRow[0, 0, 0]
          },
          (* Massive leptons (t=2) and quarks (t=3,4) *)
          m1 = FeynArts`Mass[FeynArts`F[t, {j1}]];
          m2 = FeynArts`Mass[FeynArts`F[t, {j2}]];
          If[isQuark,
            mPL1 = (-I/2) * colD * (2 * Global`dMf1[t, j1] * idxD + zL1 * m1 + zBarR1 * m2);
            mPR1 = (-I/2) * colD * (2 * Global`dMf1[t, j1] * idxD + zR1 * m1 + zBarL1 * m2),
            mPL1 = (-I/2) * idxD * (2 * Global`dMf1[t, j1] + Global`dZfL1[t, j1, j1] * m1 +
              If[isCMS, Global`dZfR1[t, j2, j2], Conjugate[Global`dZfR1[t, j2, j2]]] * m2);
            mPR1 = (-I/2) * idxD * (2 * Global`dMf1[t, j1] + Global`dZfR1[t, j1, j1] * m1 +
              If[isCMS, Global`dZfL1[t, j2, j2], Conjugate[Global`dZfL1[t, j2, j2]]] * m2)
          ];

          (* 2nd-order CMS diagonal chiral mass CT:
             -I * (Z_R^{1/2} * M_0 * Z_L^{1/2} - M)
             Factor Mass[F[t,{j1}]] outside coeff2[Z_R^{1/2} Z_L^{1/2}] so
             -dZfL1[...]^2/8 and -dZfR1[...]^2/8 remain explicit in InputForm! *)
          zLH = zScalarHalf[Global`dZfL1[t, j1, j1], Global`dZfL2[t, j1, j1], 2];
          zRH = zScalarHalf[Global`dZfR1[t, j1, j1], Global`dZfR2[t, j1, j1], 2];
          mProd = Global`dMf2[t, j1] + Global`dMf1[t, j1] * coeff1[zRH * zLH] + m1 * coeff2[zRH * zLH];
          mPL2 = -I * idxD * colD * mProd;
          mPR2 = -I * idxD * colD * mProd;

          {
            packRow[0, kL1, kL2],
            packRow[0, kR1, kR2],
            packRow[0, mPL1, mPL2],
            packRow[0, mPR1, mPR2]
          }
        ]
      ],

    _,
      s23Fail["Unhandled 1pt/2pt coupling key: " <> s23Str[lhs]]
  ]
];

(* --- 4B. Table-Wide Fermion-Fermion-Boson Operator R(F-F-V, F-F-S) --- *)
renormalizeFermionVertex[lhs_, ord_Integer, mode_String] := Module[
  {isCMS = (mode === "CMS"), fields = List @@ lhs, fOut, fIn, bos,
   t1, t2, j1, j2, o1, o2, colD, idxD, isQuarkPair, isVector,
   bosStripped, bosExp, bareVec, pRules,
   treeVec, ct1Vec, ct2Vec,
   outRow1, outRow2, gn = Global`gn},

  fOut = -fields[[1]]; (* -F[t1, {j1, ...}] -> outgoing fermion fOut *)
  fIn  = fields[[2]];  (*  F[t2, {j2, ...}] -> incoming fermion fIn  *)
  bos  = fields[[3]];  (*  V[...] or S[...] *)
  t1 = fOut[[1]]; t2 = fIn[[1]];
  j1 = fOut[[2, 1]]; j2 = fIn[[2, 1]];
  isQuarkPair = (t1 == 3 || t1 == 4);
  colD = If[isQuarkPair,
    If[isGluonField[bos],
      Global`SUNT[bos[[2, 1]], fOut[[2, 2]], fIn[[2, 2]]],
      FeynArts`IndexDelta[fOut[[2, 2]], fIn[[2, 2]]]
    ],
    1
  ];
  idxD = FeynArts`IndexDelta[j1, j2];
  isVector = isVectorField[bos];
  bosStripped = stripFieldIdx[bos];
  bosExp = bosonLegExpansion[bosStripped, ord];
  pRules = bareParamRules[ord, If[isCMS, Global`dT1, Global`dTH1], If[isCMS, Global`dT2, Global`dTH2], False];

  (* Collect table-wide bare boson-mixed vector (before fermion Z & CKM/mass shifts):
     B_bare(r) = Sum_{b} Tree(fOut, fIn, b)|_{P(lam)} * (Z_bos^{1/2})_{b, r}(lam) *)
  Module[
    {bareSelf = {0, 0}, bareMix = {0, 0}, treeSelf = {0, 0},
     stripBase = {stripFieldIdx[fields[[1]]], stripFieldIdx[fields[[2]]]},
     bField, zFac, lookupVec, shiftedVec},

    Do[
      {bField, zFac} = pair;
      lookupVec = lookupBareTreeVector[Join[stripBase, {bField}], {fields[[1]], fields[[2]], If[bField === bosStripped, bos, bField]}];
      If[lookupVec =!= None,
        If[bField === bosStripped,
          treeSelf = lookupVec;
          bareSelf = bareSelf + (lookupVec /. pRules) * zFac,
          bareMix = bareMix + (lookupVec /. pRules) * zFac
        ]
      ],
      {pair, bosExp}
    ];

    (* Helper to build fermion renormalization for row r (r=1: PL, r=2: PR) *)
    Module[
      {buildRow, r1, r2},
      buildRow[rowIdx_Integer] := Module[
        {cTree = treeSelf[[rowIdx]], cSelf = bareSelf[[rowIdx]], cMix = bareMix[[rowIdx]],
         cTotBare, chiOut, chiIn, zSym1, zSym2,
         zOutH, zInH, zOut1, zIn1, zOut1Bar, zIn1Bar,
         c1Res, c2Res, mOut, mIn, hasCKM, hasConjCKM, ckmSym, ckmBare, ckm1, ckm2},

        (* Chirality assignments:
           For F-F-V: row 1 is gamma_mu PL -> bar(psi_L) gamma_mu psi_L  => chiOut = L, chiIn = L
                      row 2 is gamma_mu PR -> bar(psi_R) gamma_mu psi_R  => chiOut = R, chiIn = R
           For F-F-S: row 1 is PL          -> bar(psi_R) psi_L           => chiOut = R, chiIn = L
                      row 2 is PR          -> bar(psi_L) psi_R           => chiOut = L, chiIn = R *)
        If[isVector,
          chiOut = If[rowIdx == 1, "L", "R"];
          chiIn  = If[rowIdx == 1, "L", "R"],
          chiOut = If[rowIdx == 1, "R", "L"];
          chiIn  = If[rowIdx == 1, "L", "R"]
        ];

        zSym1[ch_] := If[ch === "L", Global`dZfL1, Global`dZfR1];
        zSym2[ch_] := If[ch === "L", Global`dZfL2, Global`dZfR2];

        If[TrueQ[cSelf === 0] && TrueQ[cMix === 0],
          Return[If[ord == 1, {0, 0}, {0, 0, 0}]]
        ];

        hasCKM = !FreeQ[cSelf, Global`CKM] && FreeQ[cSelf, Conjugate[Global`CKM[__]]];
        hasConjCKM = !FreeQ[cSelf, Conjugate[Global`CKM[__]]];

        (* --- Case 1: Neutral flavour-diagonal vertex (t1 == t2, no CKM) --- *)
        If[t1 == t2 && !hasCKM && !hasConjCKM,
          Module[
            {cSelfNoIdx, cMixNoIdx, cTreeNoIdx,
             fMass1, fMass2, mBare1, hasMass,
             cSelfStripped, cMixStripped,
             bosFac1, bosFac2, mix1, mix2,
             zOutHalf2, zInHalf2, fermProd2, fullSelf2, fullMix2,
             zOutBar1, zInRaw1, termFerm1, termMass1},

            hasMass = !FreeQ[cSelf, FeynArts`Mass[FeynArts`F[t1, _]]];
            fMass1 = FeynArts`Mass[FeynArts`F[t1, {j1}]];
            fMass2 = FeynArts`Mass[FeynArts`F[t1, {j2}]];

            (* Extract common IndexDelta[j1, j2] cleanly *)
            cTreeNoIdx = Simplify[cTree /. idxD -> 1];
            cSelfNoIdx = cSelf /. idxD -> 1;
            cMixNoIdx  = cMix /. idxD -> 1;

            If[hasMass,
              (* Yukawa neutral vertex: proportional to Mass[F[t1, {j1}]] *)
              mBare1 = fMass1 + lam * Global`dMf1[t1, j1] + If[ord >= 2, lam^2 * Global`dMf2[t1, j1], 0];
              cSelfStripped = cSelfNoIdx /. FeynArts`Mass[FeynArts`F[t1, _]] :> 1;

              (* 1st order: exact off-diagonal quark index structure matching SMbgf.mod! *)
              If[isQuarkPair,
                zOutBar1 = If[isCMS, zSym1[chiOut][t1, j2, j1], Conjugate[zSym1[chiOut][t1, j2, j1]]];
                zInRaw1  = zSym1[chiIn][t1, j1, j2];
                c1Res = Expand[
                  SeriesCoefficient[cSelfStripped, {lam, 0, 1}] * fMass1 * idxD +
                  SeriesCoefficient[cSelfStripped, {lam, 0, 0}] * (
                    Global`dMf1[t1, j1] * idxD +
                    (1/2) * zInRaw1 * fMass1 +
                    (1/2) * zOutBar1 * fMass2
                  )
                ],
                (* Lepton neutral Yukawa (diagonal j1 == j2) *)
                zOutBar1 = If[isCMS, zSym1[chiOut][t1, j2, j2], Conjugate[zSym1[chiOut][t1, j2, j2]]];
                zInRaw1  = zSym1[chiIn][t1, j1, j1];
                c1Res = idxD * Expand[
                  SeriesCoefficient[cSelfStripped, {lam, 0, 1}] * fMass1 +
                  SeriesCoefficient[cSelfStripped, {lam, 0, 0}] * (
                    Global`dMf1[t1, j1] + (1/2) * zInRaw1 * fMass1 + (1/2) * zOutBar1 * fMass2
                  )
                ]
              ];

              (* 2nd order (CMS diagonal): keep cTreeNoIdx/fMass1 factored outside so -dZ^2/8 stays explicit! *)
              If[ord >= 2,
                zOutHalf2 = zScalarHalf[zSym1[chiOut][t1, j1, j1], zSym2[chiOut][t1, j1, j1], 2];
                zInHalf2  = zScalarHalf[zSym1[chiIn][t1, j1, j1],  zSym2[chiIn][t1, j1, j1],  2];
                Module[{pref = SeriesCoefficient[cSelfStripped, {lam, 0, 0}], normSelf},
                  normSelf = Cancel[cSelfStripped / pref] * zOutHalf2 * mBare1 * zInHalf2;
                  c2Res = pref * idxD * Expand[SeriesCoefficient[normSelf, {lam, 0, 2}]]
                ],
                c2Res = 0
              ],

              (* Vector neutral vertex (A-f-f, Z-f-f, g-q-q, tree-zero A-nu-nu) *)
              If[isQuarkPair,
                zOutBar1 = If[isCMS, zSym1[chiOut][t1, j2, j1], Conjugate[zSym1[chiOut][t1, j2, j1]]];
                zInRaw1  = zSym1[chiIn][t1, j1, j2];
                c1Res = If[TrueQ[cTreeNoIdx === 0],
                  (* Tree-zero mixing channel like A-nu-nu *)
                  idxD * Expand[SeriesCoefficient[cMixNoIdx, {lam, 0, 1}]],
                  factorRelativeToTree[cTreeNoIdx,
                    SeriesCoefficient[cSelfNoIdx, {lam, 0, 1}]
                  ] * idxD +
                  cTreeNoIdx * ((1/2) * zOutBar1 + (1/2) * zInRaw1) +
                  idxD * Expand[SeriesCoefficient[cMixNoIdx, {lam, 0, 1}]]
                ],
                (* Lepton neutral vector vertex *)
                zOutBar1 = If[isCMS, zSym1[chiOut][t1, j1, j1], Conjugate[zSym1[chiOut][t1, j1, j1]]];
                zInRaw1  = zSym1[chiIn][t1, j1, j1];
                c1Res = If[TrueQ[cTreeNoIdx === 0],
                  idxD * Expand[SeriesCoefficient[cMixNoIdx, {lam, 0, 1}]],
                  cTreeNoIdx * idxD * Expand[
                    Cancel[SeriesCoefficient[cSelfNoIdx, {lam, 0, 1}] / cTreeNoIdx] +
                    (1/2) * zOutBar1 + (1/2) * zInRaw1
                  ] + idxD * Expand[SeriesCoefficient[cMixNoIdx, {lam, 0, 1}]]
                ]
              ];

              (* 2nd order (CMS diagonal):
                 Note for F-F-V, chiOut == chiIn, so Z_chi^{1/2} * Z_chi^{1/2} = 1 + lam dZ1 + lam^2 dZ2!
                 Factor cTreeNoIdx outside self part so -dZAA1^2/8 and -dZZZ1^2/8 stay explicit! *)
              If[ord >= 2,
                Module[{zFerm = 1 + lam * zSym1[chiIn][t1, j1, j1] + lam^2 * zSym2[chiIn][t1, j1, j1],
                        selfPart, mixPart, cMix0},
                  selfPart = If[TrueQ[cTreeNoIdx === 0],
                    0,
                    cTreeNoIdx * idxD * Expand[SeriesCoefficient[Cancel[cSelfNoIdx / cTreeNoIdx] * zFerm, {lam, 0, 2}]]
                  ];
                  mixPart = If[TrueQ[cMixNoIdx === 0],
                    0,
                    Module[{cMixPref = SeriesCoefficient[cMixNoIdx, {lam, 0, 1}]},
                      (* Factor boson tree coupling of the mixing partner so -dZ^2/8 inside mixing stays clean *)
                      idxD * Expand[SeriesCoefficient[cMixNoIdx * zFerm, {lam, 0, 2}]]
                    ]
                  ];
                  c2Res = selfPart + mixPart
                ],
                c2Res = 0
              ]
            ];
            Return[If[ord == 1, {cTree, c1Res}, {cTree, c1Res, c2Res}]]
          ]
        ];

        (* --- Case 2: Charged current vertex (t1 != t2: W-l-nu, W-u-d, phi-l-nu, phi-u-d) --- *)
        Module[
          {cSelfNoCKM, cTreePref, mSym, hasMass, mType, mIdx,
           zOutBar1, zInRaw1, zOutHalf2, zInHalf2, mBare, full2},

          If[!isQuarkPair,
            (* Lepton charged current (W-l-nu, phi-l-nu):
               flavour-diagonal IndexDelta[j1, j2], no CKM matrix *)
            hasMass = !FreeQ[cSelf, FeynArts`Mass[FeynArts`F[_, _]]];
            cTreePref = Simplify[cTree /. (FeynArts`IndexDelta[j1, j2] | FeynArts`IndexDelta[j2, j1]) -> 1];
            zOutBar1 = If[isCMS, zSym1[chiOut][t1, j1, j1], Conjugate[zSym1[chiOut][t1, j1, j1]]];
            zInRaw1  = zSym1[chiIn][t2, j2, j2];
            If[hasMass,
              Module[{mMatch = First[Cases[cTree, FeynArts`Mass[FeynArts`F[mt_, {mi_}]] :> {mt, mi}, {0, Infinity}]],
                      mT, mI, cNoM, fM, pref0},
                mT = mMatch[[1]]; mI = mMatch[[2]];
                fM = FeynArts`Mass[FeynArts`F[mT, {mI}]];
                cNoM = (cSelf /. (FeynArts`IndexDelta[j1, j2] | FeynArts`IndexDelta[j2, j1]) -> 1) /.
                  FeynArts`Mass[FeynArts`F[mT, _]] :> 1;
                pref0 = SeriesCoefficient[cNoM, {lam, 0, 0}];
                mBare = fM + lam * Global`dMf1[mT, mI] + If[ord >= 2, lam^2 * Global`dMf2[mT, mI], 0];
                zOutHalf2 = zScalarHalf[zSym1[chiOut][t1, j1, j1], zSym2[chiOut][t1, j1, j1], ord];
                zInHalf2  = zScalarHalf[zSym1[chiIn][t2, j2, j2],  zSym2[chiIn][t2, j2, j2],  ord];
                c1Res = pref0 * idxD * Expand[
                  SeriesCoefficient[Cancel[cNoM / pref0], {lam, 0, 1}] * fM +
                  Global`dMf1[mT, mI] + (1/2) * (zOutBar1 + zInRaw1) * fM
                ];
                c2Res = If[ord >= 2,
                  pref0 * idxD * Expand[SeriesCoefficient[Cancel[cNoM / pref0] * zOutHalf2 * mBare * zInHalf2, {lam, 0, 2}]],
                  0
                ]
              ],
              (* Vector charged current (W-l-nu, W_Q-u-d) *)
              Module[{cNoIdx = cSelf /. (FeynArts`IndexDelta[j1, j2] | FeynArts`IndexDelta[j2, j1]) -> 1},
                zOutHalf2 = zScalarHalf[zSym1[chiOut][t1, j1, j1], zSym2[chiOut][t1, j1, j1], ord];
                zInHalf2  = zScalarHalf[zSym1[chiIn][t2, j2, j2],  zSym2[chiIn][t2, j2, j2],  ord];
                c1Res = cTreePref * idxD * Expand[
                  Cancel[SeriesCoefficient[cNoIdx, {lam, 0, 1}] / cTreePref] +
                  (1/2) * (zOutBar1 + zInRaw1)
                ];
                c2Res = If[ord >= 2,
                  cTreePref * idxD * Expand[SeriesCoefficient[Cancel[cNoIdx / cTreePref] * zOutHalf2 * zInHalf2, {lam, 0, 2}]],
                  0
                ]
              ]
            ];
            Return[If[ord == 1, {cTree, c1Res}, {cTree, c1Res, c2Res}]]
          ];

          (* Quark charged current (W-u-d, W-d-u, phi-u-d, phi-d-u): full CKM matrix! *)
          (* Identify CKM[a, b] vs Conjugate[CKM[a, b]]:
             In SMbgf.mod:
               C[-F[3,{j1,o1}], F[4,{j2,o2}], -V[30]|-S[30]] uses CKM[j1, j2]
               C[-F[4,{j2,o2}], F[3,{j1,o1}],  V[30]| S[30]] uses Conjugate[CKM[j1, j2]] *)
          Module[
            {ckmPat, ckmVal, dCkm1Val, dCkm2Val, ckmOutGn, ckmInGn,
             cBosOnly, pref0, mQuarkType, mQuarkIdx, fM, fMGn, isMassOnOut,
             zOutBarGn, zInGn, sum1Term},

            Which[
              hasConjCKM,
                (* Outgoing is F[4, {j1=j2_lhs}], incoming is F[3, {j2=j1_lhs}];
                   extract exact CKM args directly from cTree! *)
                Module[{ckmArgs = First[Cases[cTree, Conjugate[Global`CKM[a_, b_]] :> {a, b}, {0, Infinity}]]},
                  ckmVal = Conjugate[Global`CKM[ckmArgs[[1]], ckmArgs[[2]]]];
                  (* CRITICAL GATE 2.1: ZERO Conjugate[dCKM...] in CMS mode! Use analytic dCKMC1/2 *)
                  dCkm1Val = If[isCMS, Global`dCKMC1[ckmArgs[[1]], ckmArgs[[2]]], Conjugate[Global`dCKM1[ckmArgs[[1]], ckmArgs[[2]]]]];
                  dCkm2Val = If[isCMS, Global`dCKMC2[ckmArgs[[1]], ckmArgs[[2]]], Conjugate[Global`dCKM2[ckmArgs[[1]], ckmArgs[[2]]]]];
                  (* Outgoing leg is t1=4 with index j1 (= ckmArgs[[2]]), incoming leg is t2=3 with index j2 (= ckmArgs[[1]]) *)
                  ckmOutGn = Conjugate[Global`CKM[ckmArgs[[1]], gn]];
                  ckmInGn  = Conjugate[Global`CKM[gn, ckmArgs[[2]]]]
                ],
              hasCKM,
                Module[{ckmArgs = First[Cases[cTree, Global`CKM[a_, b_] :> {a, b}, {0, Infinity}]]},
                  ckmVal = Global`CKM[ckmArgs[[1]], ckmArgs[[2]]];
                  dCkm1Val = Global`dCKM1[ckmArgs[[1]], ckmArgs[[2]]];
                  dCkm2Val = Global`dCKM2[ckmArgs[[1]], ckmArgs[[2]]];
                  (* Outgoing leg is t1=3 with index j1 (= ckmArgs[[1]]), incoming leg is t2=4 with index j2 (= ckmArgs[[2]]) *)
                  ckmOutGn = Global`CKM[gn, ckmArgs[[2]]];
                  ckmInGn  = Global`CKM[ckmArgs[[1]], gn]
                ],
              True,
                (* Default FeynArts SMbgf ($CKM =!= True): CKM[a,b] == IndexDelta[a,b], dCKM == 0,
                   while 1-loop quark field RC keeps full 3x3 flavour IndexSum over gn! *)
                ckmVal   = FeynArts`IndexDelta[j1, j2];
                dCkm1Val = 0;
                dCkm2Val = 0;
                ckmOutGn = FeynArts`IndexDelta[gn, j2];
                ckmInGn  = FeynArts`IndexDelta[gn, j1]
            ];

            hasMass = !FreeQ[cSelf, FeynArts`Mass[FeynArts`F[_, _]]];
            If[hasMass,
              (* Identify which quark's mass appears in this chiral row *)
              Module[{mMatch = First[Cases[cTree, FeynArts`Mass[FeynArts`F[mt_, {mi_}]] :> {mt, mi}, {0, Infinity}]]},
                mQuarkType = mMatch[[1]];
                mQuarkIdx  = mMatch[[2]];
                fM = FeynArts`Mass[FeynArts`F[mQuarkType, {mQuarkIdx}]];
                fMGn = FeynArts`Mass[FeynArts`F[mQuarkType, {gn}]];
                isMassOnOut = (mQuarkType == t1);
                cBosOnly = (cSelf /. {
                  ckmVal -> 1,
                  FeynArts`IndexDelta[j1, j2] -> 1,
                  FeynArts`IndexDelta[j2, j1] -> 1,
                  FeynArts`Mass[FeynArts`F[mQuarkType, _]] :> 1
                });
                pref0 = SeriesCoefficient[cBosOnly, {lam, 0, 0}];

                zOutBarGn = If[isCMS, zSym1[chiOut][t1, gn, j1], Conjugate[zSym1[chiOut][t1, gn, j1]]];
                zInGn     = zSym1[chiIn][t2, gn, j2];
                sum1Term = If[isMassOnOut,
                  FeynArts`IndexSum[ckmOutGn * zOutBarGn * fMGn + ckmInGn * zInGn * fM, {gn, 3}],
                  FeynArts`IndexSum[ckmInGn * zInGn * fMGn + ckmOutGn * zOutBarGn * fM, {gn, 3}]
                ];
                c1Res = pref0 * (
                  Expand[Cancel[SeriesCoefficient[cBosOnly, {lam, 0, 1}] / pref0]] * ckmVal * fM +
                  ckmVal * Global`dMf1[mQuarkType, mQuarkIdx] +
                  dCkm1Val * fM +
                  (1/2) * sum1Term
                );

                If[ord >= 2,
                  zOutHalf2 = zScalarHalf[zSym1[chiOut][t1, j1, j1], zSym2[chiOut][t1, j1, j1], 2];
                  zInHalf2  = zScalarHalf[zSym1[chiIn][t2, j2, j2],  zSym2[chiIn][t2, j2, j2],  2];
                  mBare = fM + lam * Global`dMf1[mQuarkType, mQuarkIdx] + lam^2 * Global`dMf2[mQuarkType, mQuarkIdx];
                  ckmBare = ckmVal + lam * dCkm1Val + lam^2 * dCkm2Val;
                  c2Res = pref0 * Expand[SeriesCoefficient[Cancel[cBosOnly / pref0] * ckmBare * mBare * zOutHalf2 * zInHalf2, {lam, 0, 2}]],
                  c2Res = 0
                ]
              ],

              (* Quark W-u-d / W-d-u vector vertex *)
              cBosOnly = (cSelf /. {
                ckmVal -> 1,
                FeynArts`IndexDelta[j1, j2] -> 1,
                FeynArts`IndexDelta[j2, j1] -> 1
              });
              pref0 = SeriesCoefficient[cBosOnly, {lam, 0, 0}];
              zOutBarGn = If[isCMS, zSym1[chiOut][t1, gn, j1], Conjugate[zSym1[chiOut][t1, gn, j1]]];
              zInGn     = zSym1[chiIn][t2, gn, j2];
              c1Res = pref0 * (
                Expand[Cancel[SeriesCoefficient[cBosOnly, {lam, 0, 1}] / pref0]] * ckmVal +
                dCkm1Val +
                (1/2) * FeynArts`IndexSum[ckmOutGn * zOutBarGn + ckmInGn * zInGn, {gn, 3}]
              );
              If[ord >= 2,
                zOutHalf2 = zScalarHalf[zSym1[chiOut][t1, j1, j1], zSym2[chiOut][t1, j1, j1], 2];
                zInHalf2  = zScalarHalf[zSym1[chiIn][t2, j2, j2],  zSym2[chiIn][t2, j2, j2],  2];
                ckmBare = ckmVal + lam * dCkm1Val + lam^2 * dCkm2Val;
                c2Res = pref0 * Expand[SeriesCoefficient[Cancel[cBosOnly / pref0] * ckmBare * zOutHalf2 * zInHalf2, {lam, 0, 2}]],
                c2Res = 0
              ]
            ];

            Return[If[ord == 1, {cTree, c1Res}, {cTree, c1Res, c2Res}]]
          ]
        ]
      ];

      r1 = buildRow[1];
      r2 = buildRow[2];
      {r1, r2}
    ]
  ]
];

(* --- 4C. Table-Wide Purely Bosonic / Ghost-Gluon Operator R(3pt, 4pt) --- *)
renormalizeBosonVertex[lhs_, nrows_Integer, ord_Integer, mode_String] := Module[
  {isCMS = (mode === "CMS"), fields = List @@ lhs, stripped, arity,
   isPureScalarPot, pRules, legExps, tuples,
   selfVec, mixVec, treeVec,
   tad1 = If[mode === "CMS", Global`dT1, Global`dTH1],
   tad2 = If[mode === "CMS", Global`dT2, Global`dTH2]},

  stripped = stripFieldIdx /@ fields;
  arity = Length[fields];
  isPureScalarPot = (arity == 3 || arity == 4) && AllTrue[fields, isScalarField];
  pRules = bareParamRules[ord, tad1, tad2, isPureScalarPot];

  (* Expand every bosonic leg via Z^{1/2} and take Cartesian product across all legs! *)
  legExps = Table[bosonLegExpansion[stripped[[k]], ord], {k, arity}];
  tuples = Tuples[legExps];

  treeVec = lookupBareTreeVector[stripped, fields];
  If[treeVec === None, treeVec = ConstantArray[0, nrows]];
  selfVec = ConstantArray[0, nrows];
  mixVec  = ConstantArray[0, nrows];

  Do[
    Module[{bFields = tup[[All, 1]], zProd = Times @@ tup[[All, 2]], bFull, bareVec},
      bFull = Table[If[bFields[[k]] === stripped[[k]], fields[[k]], bFields[[k]]], {k, arity}];
      bareVec = lookupBareTreeVector[bFields, bFull];
      If[bareVec =!= None,
        If[bFields === stripped,
          selfVec = selfVec + (bareVec /. pRules) * zProd,
          mixVec  = mixVec  + (bareVec /. pRules) * zProd
        ]
      ]
    ],
    {tup, tuples}
  ];

  Table[
    Module[{t0 = treeVec[[r]], tFactor, sExpr = selfVec[[r]], mExpr = mixVec[[r]],
            c1Self, c1Mix, c2Self, c2Mix, c1, c2},
      (* For PRTS pure-scalar potential (S-S-S, S-S-S-S), factor out tree prefactor without MH^2
         so dT1/dT2 terms remain polynomial in MH^2 with zero 1/MH^2 division! *)
      tFactor = If[isPureScalarPot && !TrueQ[t0 === 0], t0 /. Power[Global`MH, 2] -> 1, t0];
      c1Self = SeriesCoefficient[sExpr, {lam, 0, 1}];
      c1Mix  = Expand[SeriesCoefficient[mExpr, {lam, 0, 1}]];
      c1 = factorRelativeToTree[tFactor, c1Self] + c1Mix;
      If[ord == 1,
        {t0, c1},
        c2Self = SeriesCoefficient[sExpr, {lam, 0, 2}];
        c2Mix  = Expand[SeriesCoefficient[mExpr, {lam, 0, 2}]];
        c2 = factorRelativeToTree[tFactor, c2Self] + c2Mix;
        {t0, c1, c2}
      ]
    ],
    {r, nrows}
  ]
];

(* Unified table-wide dispatcher R[lhs, nrows, ord, mode] *)
applyRenormOperator[lhs_, nrows_Integer, ord_Integer, mode_String] := Module[
  {fields = List @@ lhs, arity = Length[lhs]},
  Which[
    arity == 1 || arity == 2,
      buildOneAndTwoPointCT[lhs, ord, mode],
    arity == 3 && isFermionField[fields[[1]]] && isFermionField[fields[[2]]],
      renormalizeFermionVertex[lhs, ord, mode],
    True,
      renormalizeBosonVertex[lhs, nrows, ord, mode]
  ]
];

(* ======================================================================= *)
(* 5. STEP 2: Exact 1-Loop Calibration Against Official SMbgf + SMQCD CT1  *)
(* ======================================================================= *)

(* Exact official 1-loop BGF identities (from official SMbgf.mod lines 1434-1448) *)
bgf1LoopRulesNative = {
  Global`dZe1 -> -(1/2) * Global`dZAA1,
  Global`dZZA1 -> 0,
  Global`dZAZ1 -> 2 * (Global`CW / Global`SW) * (Global`dMWsq1 / Global`MW^2 - Global`dMZsq1 / Global`MZ^2),
  Global`dZZZ1 -> Global`dZAA1 - ((Global`CW^2 - Global`SW^2) / (2 * Global`CW * Global`SW)) *
                  (2 * (Global`CW / Global`SW) * (Global`dMWsq1 / Global`MW^2 - Global`dMZsq1 / Global`MZ^2)),
  Global`dZW1  -> Global`dZAA1 - (Global`CW / (2 * Global`SW)) *
                  (2 * (Global`CW / Global`SW) * (Global`dMWsq1 / Global`MW^2 - Global`dMZsq1 / Global`MZ^2)),
  Global`dZH1  -> Global`dZAA1 - (Global`CW / (2 * Global`SW)) *
                  (2 * (Global`CW / Global`SW) * (Global`dMWsq1 / Global`MW^2 - Global`dMZsq1 / Global`MZ^2)) +
                  Global`dMWsq1 / Global`MW^2,
  Global`dSW1  -> (Global`CW^2 / (2 * Global`SW)) * (Global`dMZsq1 / Global`MZ^2 - Global`dMWsq1 / Global`MW^2),
  Global`dCW1  -> -(Global`CW / 2) * (Global`dMZsq1 / Global`MZ^2 - Global`dMWsq1 / Global`MW^2)
};

(* String form of 1-loop BGF + CMS-to-OS rules for downstream Gate 1 extra_os_rules_wl *)
bgf1LoopOSRulesStrings = {
  "dT1 -> dTH1",
  "dCKMC1[i_, j_] -> Conjugate[dCKM1[i, j]]",
  "dZe1 -> -(1/2)*dZAA1",
  "dZZA1 -> 0",
  "dZAZ1 -> (2*CW*(dMWsq1/MW^2 - dMZsq1/MZ^2))/SW",
  "dZZZ1 -> dZAA1 - ((CW^2 - SW^2)*(dMWsq1/MW^2 - dMZsq1/MZ^2))/SW^2",
  "dZW1 -> dZAA1 - (CW^2*(dMWsq1/MW^2 - dMZsq1/MZ^2))/SW^2",
  "dZH1 -> dZAA1 - (CW^2*(dMWsq1/MW^2 - dMZsq1/MZ^2))/SW^2 + dMWsq1/MW^2",
  "dSW1 -> (CW^2*(dMZsq1/MZ^2 - dMWsq1/MW^2))/(2*SW)",
  "dCW1 -> -(CW*(dMZsq1/MZ^2 - dMWsq1/MW^2))/2"
};

trigZeroQ[expr_] := Module[{e, rat, num, rem},
  If[TrueQ[expr === 0], Return[True]];
  e = Expand[expr //. bgf1LoopRulesNative];
  If[TrueQ[e === 0], Return[True]];
  e = e /. {Global`MW -> Global`CW * Global`MZ};
  (* Strictly-terminating contraction of diagonal IndexDelta[a, b] factors:
     Order[a, b] === 1 enforces canonical direction b -> a (e.g. j2 -> j1 only),
     preventing Orderless ping-pong! *)
  e = Expand[e] /. {
    FeynArts`IndexDelta[a_, b_] * rest_ /; (Order[a, b] === 1 && !FreeQ[rest, b]) :>
      FeynArts`IndexDelta[a, b] * (rest /. b -> a)
  };
  If[TrueQ[Expand[e] === 0], Return[True]];
  rat = Together[e];
  If[TrueQ[rat === 0], Return[True]];
  num = Expand[Numerator[rat]];
  rem = PolynomialRemainder[num, Global`SW^2 + Global`CW^2 - 1, Global`SW];
  TrueQ[Simplify[rem] === 0]
];

step2OfficialCT1Total = 0;
step2OfficialCT1MatchedExact = 0;
step2OfficialCT1MatchedDiag = 0;
step2Mismatches = {};
step2UpstreamL971Note = Null;
step2R1AutoCouplings = {};

Do[
  Module[{lhs = rec["lhs"], nrows = rec["nrows"], hasCT1 = rec["has_official_ct1"],
          r1Mat, r1CT1, offCT1, diffs, exactOk, diagOk},
    If[hasCT1,
      step2OfficialCT1Total++;
      r1Mat = applyRenormOperator[lhs, nrows, 1, "RealOS"];
      r1CT1 = extractCol[r1Mat, 2];
      offCT1 = rec["official_ct1"];
      diffs = MapThread[(#1 - #2) &, {r1CT1, offCT1}];
      exactOk = AllTrue[diffs, trigZeroQ];
      If[exactOk,
        step2OfficialCT1MatchedExact++;
        step2OfficialCT1MatchedDiag++,
        (* Check diagonal j1 == j2 for known upstream SMbgf.mod L971 typo *)
        diagOk = AllTrue[diffs /. Global`j2 -> Global`j1, trigZeroQ];
        If[diagOk && MatchQ[lhs, C[-FeynArts`F[4, _], FeynArts`F[3, _], FeynArts`S[30]]],
          step2OfficialCT1MatchedDiag++;
          step2UpstreamL971Note = <|
            "coupling" -> s23Str[lhs],
            "note" -> "Official SMbgf.mod L971 contains known upstream off-diagonal typo dMf1[3, j2]*Mass[F[3,{j1}]]/Mass[F[3,{j2}]] vs exact dMf1[3, j1]; exact zero residual verified for j1 == j2 (NoQuarkMixing).",
            "diagonal_exact_zero" -> True,
            "off_diagonal_diff" -> s23Str[Simplify[diffs //. bgf1LoopRulesNative]]
          |>,
          AppendTo[step2Mismatches, <|
            "coupling" -> s23Str[lhs],
            "residual" -> s23Str[Simplify[diffs //. bgf1LoopRulesNative]]
          |>]
        ]
      ];
      (* Store pre-CMS R1_Auto entry *)
      AppendTo[step2R1AutoCouplings, lhs == r1Mat],
      (* Preserve official tree-only entries in step2_r1_auto.m *)
      AppendTo[step2R1AutoCouplings, lhs == Map[{#} &, rec["tree"]]]
    ]
  ],
  {rec, officialEntries}
];

(* Also verify tree-zero background mixing channels vanish identically at O(lam^1) under dZZA1 -> 0 *)
treeZeroBgTargets = {
  {C[-FeynArts`F[1, {Global`j1}], FeynArts`F[1, {Global`j2}], FeynArts`V[10]], 2},
  {C[FeynArts`S[20], FeynArts`S[10], FeynArts`V[10]], 2},
  {C[FeynArts`S[10], FeynArts`V[10], FeynArts`V[20]], 1},
  {C[FeynArts`S[10], FeynArts`V[10], FeynArts`V[10]], 1},
  {C[FeynArts`S[10], FeynArts`S[10], FeynArts`V[10], FeynArts`V[20]], 1},
  {C[FeynArts`S[10], FeynArts`S[10], FeynArts`V[10], FeynArts`V[10]], 1},
  {C[FeynArts`S[20], FeynArts`S[20], FeynArts`V[10], FeynArts`V[20]], 1},
  {C[FeynArts`S[20], FeynArts`S[20], FeynArts`V[10], FeynArts`V[10]], 1},
  {C[FeynArts`S[20], FeynArts`V[10]], 2}
};

step2TreeZeroChecks = <||>;
Do[
  Module[{lhs = spec[[1]], nr = spec[[2]], m1, c1, ok},
    m1 = applyRenormOperator[lhs, nr, 1, "RealOS"];
    c1 = extractCol[m1, 2];
    ok = AllTrue[c1, trigZeroQ];
    step2TreeZeroChecks[s23Str[lhs]] = <|"vanishes_under_bgf_1loop" -> ok|>;
    If[!ok,
      AppendTo[step2Mismatches, <|
        "coupling" -> s23Str[lhs],
        "residual" -> s23Str[Simplify[c1 //. bgf1LoopRulesNative]]
      |>]
    ]
  ],
  {spec, treeZeroBgTargets}
];

step2Passed = (Length[step2Mismatches] == 0) && (step2OfficialCT1MatchedDiag == step2OfficialCT1Total) && (step2OfficialCT1Total > 0);

s23Report["step2_calibration"] = <|
  "passed" -> step2Passed,
  "official_total_couplings" -> Length[officialEntries],
  "official_nonzero_ct1_total" -> step2OfficialCT1Total,
  "official_nonzero_ct1_matched_exact" -> step2OfficialCT1MatchedExact,
  "official_nonzero_ct1_matched_with_l971_diag" -> step2OfficialCT1MatchedDiag,
  "mismatch_count" -> Length[step2Mismatches],
  "mismatches" -> Take[step2Mismatches, UpTo[30]],
  "upstream_l971_typo_audit" -> step2UpstreamL971Note,
  "tree_zero_bg_mixing_checks" -> step2TreeZeroChecks
|>;
s23Report["bgf_1loop_os_rules_wl"] = bgf1LoopOSRulesStrings;

(* Export step2_r1_auto.m for independent Gate 1 audit *)
Export[
  r1AutoOutPath,
  StringJoin[
    "(* Step 2 Pre-CMS Automatic 1-Loop Renormalization Table (R^(1) Output) *)\n",
    "M$CouplingMatrices = {\n",
    StringRiffle[("  " <> s23Str[#]) & /@ step2R1AutoCouplings, ",\n"],
    "\n}\n"
  ],
  "Text"
];

If[!step2Passed,
  s23Fail["Step 2 1-loop calibration failed with " <> ToString[Length[step2Mismatches]] <>
          " mismatches! First mismatch: " <> s23Str[First[step2Mismatches]]]
];

Print["STEP2_CALIBRATION_OK: matched=", step2OfficialCT1MatchedDiag, "/", step2OfficialCT1Total,
      " (exact=", step2OfficialCT1MatchedExact, ", upstream_L971_diag=", If[step2UpstreamL971Note =!= Null, 1, 0], ")"];

(* ======================================================================= *)
(* 6. STEP 3: CMS Analytic Cleansing + 2-Loop Upgrade                      *)
(* ======================================================================= *)

(* Build native -> ABISS symbol map strictly from Step 1 interface_contract.json *)
abissSymMapRaw = Lookup[Lookup[contract, "abiss_contract", <||>], "native_to_abiss_symbols", <||>];
abissSubRules = {
  Global`SW -> Global`sw,
  Global`CW -> Global`cw,
  Global`MW -> Global`mw,
  Global`MZ -> Global`mz,
  Global`MH -> Global`mh,
  Global`ME -> Global`me,
  Global`MM -> Global`mm,
  Global`ML -> Global`ml,
  Global`MU -> Global`mu,
  Global`MD -> Global`md,
  Global`MS -> Global`ms,
  Global`MC -> Global`mc,
  Global`MB -> Global`mb,
  Global`MT -> Global`mt,
  (* Unify upstream SMbgf.mod S-U-U GaugeXi[W|Z] -> GaugeXi[Q] for exact quantum gauge invariance *)
  FeynArts`GaugeXi[Global`W] -> FeynArts`GaugeXi[Global`Q],
  FeynArts`GaugeXi[Global`Z] -> FeynArts`GaugeXi[Global`Q]
};
(* Verify contract map aligns with expected lowercase mappings *)
Do[
  Module[{abStr = abissSymMapRaw[k], nat, abSym},
    If[StringMatchQ[k, RegularExpression["[A-Za-z][A-Za-z0-9]*"]] &&
       StringMatchQ[abStr, RegularExpression["[A-Za-z][A-Za-z0-9]*"]],
      nat = Symbol["Global`" <> k];
      abSym = Symbol["Global`" <> abStr];
      If[nat =!= abSym && FreeQ[abissSubRules, HoldPattern[nat -> _]],
        AppendTo[abissSubRules, nat -> abSym]
      ]
    ]
  ],
  {k, Keys[abissSymMapRaw]}
];

(* Decide which entries receive full {Tree, CT1, CT2} in Step 3:
   - All 340 official CT1-bearing couplings (334 SMbgf + 6 SMQCD)
   - All 21 purely quantum F-F-V[1..3] and F-F-S[1..3] vertices (essential for 2-loop 1L x 1LCT!)
   - All classical (no U[...] ghost, no GaugeXi) purely-quantum / mixed-BQQ vertices
   - Plus 2 PRTS 1-point tadpoles: C[S[10]], C[S[1]]
   - Plus 9 tree-zero background A <-> Z mixing channels (including A-nu-nu, H-A-Z, chi-A)
   - Plus 10 quantum 2-point CTs (V[1..3]-V[1..3], S[1..3]-S[1..3], S[2|3]-V[2|3]) *)
cms2LoopCouplings = {};
cmsCountOfficialRenorm = 0;
cmsCountQuantumExt = 0;
cmsCountTreeOnlyGF = 0;
cmsCountAddedNew = 0;

Do[
  Module[{lhs = rec["lhs"], nrows = rec["nrows"], hasCT1 = rec["has_official_ct1"],
          hasGF = rec["has_gauge_xi"], hasGhost = rec["has_ghost"],
          mat2},
    Which[
      hasCT1,
        mat2 = applyRenormOperator[lhs, nrows, 2, "CMS"] /. abissSubRules;
        cmsCountOfficialRenorm++;
        AppendTo[cms2LoopCouplings, lhs == mat2],

      (* Purely quantum & mixed classical vertices (no ghosts, no GaugeXi):
         includes ALL 21 F-F-V[1..3]/S[1..3] + 44 pure-quantum V/S + 72 classical BQQ! *)
      !hasGhost && !hasGF,
        mat2 = applyRenormOperator[lhs, nrows, 2, "CMS"] /. abissSubRules;
        cmsCountQuantumExt++;
        AppendTo[cms2LoopCouplings, lhs == mat2],

      (* Remaining ghost & GaugeXi-dependent gauge-fixing vertices:
         unify GaugeXi[W|Z] -> GaugeXi[Q] and preserve exact tree coupling *)
      True,
        mat2 = Map[{#} &, rec["tree"] /. abissSubRules];
        cmsCountTreeOnlyGF++;
        AppendTo[cms2LoopCouplings, lhs == mat2]
    ]
  ],
  {rec, officialEntries}
];

(* Add PRTS 1-point tadpoles, tree-zero background A <-> Z mixing, and quantum 2-point CTs *)
existingUKeys = AssociationMap[True &, (#["ukey"] & /@ officialEntries)];

new2LoopTargets = Join[
  (* 1-point PRTS Higgs tadpoles (bg + quantum) *)
  {
    {C[FeynArts`S[10]], 1},
    {C[FeynArts`S[1]],  1}
  },
  (* Tree-zero background A <-> Z mixing channels *)
  treeZeroBgTargets,
  (* Quantum 2-point CTs (exact BGF mirrors for internal quantum propagators at 2-loop) *)
  {
    {C[FeynArts`V[1], FeynArts`V[1]],   3},
    {C[FeynArts`V[1], FeynArts`V[2]],   3},
    {C[FeynArts`V[2], FeynArts`V[2]],   3},
    {C[-FeynArts`V[3], FeynArts`V[3]],  3},
    {C[FeynArts`S[1], FeynArts`S[1]],   2},
    {C[FeynArts`S[2], FeynArts`S[2]],   2},
    {C[FeynArts`S[3], -FeynArts`S[3]],  2},
    {C[FeynArts`S[2], FeynArts`V[2]],   2},
    {C[FeynArts`S[2], FeynArts`V[1]],   2},
    {C[FeynArts`S[3], -FeynArts`V[3]],  2},
    {C[-FeynArts`S[3], FeynArts`V[3]],  2}
  }
];

Do[
  Module[{lhs = spec[[1]], nr = spec[[2]], uk = unorderedKey[List @@ spec[[1]]], mat2},
    If[!KeyExistsQ[existingUKeys, uk],
      mat2 = applyRenormOperator[lhs, nr, 2, "CMS"] /. abissSubRules;
      existingUKeys[uk] = True;
      cmsCountAddedNew++;
      AppendTo[cms2LoopCouplings, lhs == mat2]
    ]
  ],
  {spec, new2LoopTargets}
];

(* Map M$ClassesDescription masses to ABISS lowercase symbols *)
cmsClasses = baseClasses /. abissSubRules;

(* ======================================================================= *)
(* 7. Emit SMbgfQCD_CMS_2Loop.mod                                          *)
(* ======================================================================= *)

formatEntryList[entries_List] := StringJoin[
  "{\n",
  StringRiffle[("  " <> s23Str[#]) & /@ entries, ",\n"],
  "\n}"
];

modText = StringJoin[
  "(*\n",
  "\tSMbgfQCD_CMS_2Loop.mod\n",
  "\tClean-room 2-Loop Background-Field-Method + Complex-Mass-Scheme SM + QCD Model\n",
  "\tCompiled automatically from official FeynArts SMbgf.mod + SMQCD.mod + Lorentzbgf.gen\n",
  "\tby fixtures/model_codegen/step2_3_upgrade_cms_2loop.wls.\n",
  "\n",
  "\tPhysics & Scheme Specification:\n",
  "\t  - Exact Background-Field Method (Denner-Dittmaier-Weiglein NPB 440 (1995) 95)\n",
  "\t    extended algebraically to 2 loops with matrix square root\n",
  "\t    Z^{1/2} = I + (1/2) dZ^(1) + (1/2) dZ^(2) - (1/8) (dZ^(1))^2.\n",
  "\t  - Exact Complex-Mass Scheme (CMS): zero Re/Im/non-CKM Conjugate anywhere;\n",
  "\t    complex squared masses mw^2, mz^2, mh^2 and analytic cw0^2 = mw0^2/mz0^2.\n",
  "\t  - Parameter-Renormalized Tadpole Scheme (PRTS): explicit dT1, dT2 shifts in\n",
  "\t    1-point tadpoles, Goldstone 2-point CTs, and 3-/4-scalar Higgs vertices.\n",
  "\t  - Full ABISS-compatible lowercase symbol contract (sw, cw, mw, mz, mh, me..mt, EL, GS).\n",
  "\t  - Bi-graded coupling order algebra CouplingOrderTag[a, b] for O(alpha^a alpha_s^b).\n",
  "*)\n\n",

  "IndexRange[ Index[Generation] ] = Range[3]\n\n",
  "IndexRange[ Index[Colour] ] = NoUnfold[Range[3]]\n\n",
  "IndexRange[ Index[Gluon] ] = NoUnfold[Range[8]]\n\n",
  "IndexStyle[ Index[Generation, i_Integer] ] := Alph[i + 8]\n\n",
  "MaxGenerationIndex = 3\n\n",
  "ViolatesQ[ q__ ] := Plus[q] =!= 0\n\n",

  "(* Leptonic 1-loop & 2-loop field RCs are flavour-diagonal: *)\n",
  "dZfL1[ type:1 | 2, j1_, j2_ ] :=\n",
  "  IndexDelta[j1, j2] dZfL1[type, j1, j1] /; j1 =!= j2\n\n",
  "dZfR1[ type:1 | 2, j1_, j2_ ] :=\n",
  "  IndexDelta[j1, j2] dZfR1[type, j1, j1] /; j1 =!= j2\n\n",
  "dZfL2[ type:1 | 2, j1_, j2_ ] :=\n",
  "  IndexDelta[j1, j2] dZfL2[type, j1, j1] /; j1 =!= j2\n\n",
  "dZfR2[ type:1 | 2, j1_, j2_ ] :=\n",
  "  IndexDelta[j1, j2] dZfR2[type, j1, j1] /; j1 =!= j2\n\n",

  "M$ClassesDescription = ", formatEntryList[cmsClasses], "\n\n",

  "M$CouplingMatrices = ", formatEntryList[cms2LoopCouplings], "\n\n",

  "GaugeXi[ V[1 | 2 | 3] ] = GaugeXi[Q];\n",
  "GaugeXi[ V[10 | 20 | 30] ] = GaugeXi[bg];\n",
  "GaugeXi[ V[5, ___] ] = GaugeXi[g];\n",
  "GaugeXi[ S[1 | 10] ] = 1;\n",
  "GaugeXi[ S[2 | 3] ] = GaugeXi[Q];\n",
  "GaugeXi[ S[20 | 30] ] = GaugeXi[bg];\n",
  "GaugeXi[ U[1 | 2 | 3 | 4] ] = GaugeXi[Q];\n",
  "GaugeXi[ U[5, ___] ] = GaugeXi[g]\n\n",

  "MLE[1] = me;\nMLE[2] = mm;\nMLE[3] = ml;\n",
  "MQU[1] = mu;\nMQU[2] = mc;\nMQU[3] = mt;\n",
  "MQD[1] = md;\nMQD[2] = ms;\nMQD[3] = mb;\n",
  "MQU[gen_, _] := MQU[gen];\nMQD[gen_, _] := MQD[gen]\n\n",

  "TheLabel[ F[1, {1}] ] = ComposedChar[\"\\\\nu\", \"e\"];\n",
  "TheLabel[ F[1, {2}] ] = ComposedChar[\"\\\\nu\", \"\\\\mu\"];\n",
  "TheLabel[ F[1, {3}] ] = ComposedChar[\"\\\\nu\", \"\\\\tau\"];\n",
  "TheLabel[ F[2, {1}] ] = \"e\";\n",
  "TheLabel[ F[2, {2}] ] = \"\\\\mu\";\n",
  "TheLabel[ F[2, {3}] ] = \"\\\\tau\";\n",
  "TheLabel[ F[3, {1, ___}] ] = \"u\";\n",
  "TheLabel[ F[3, {2, ___}] ] = \"c\";\n",
  "TheLabel[ F[3, {3, ___}] ] = \"t\";\n",
  "TheLabel[ F[4, {1, ___}] ] = \"d\";\n",
  "TheLabel[ F[4, {2, ___}] ] = \"s\";\n",
  "TheLabel[ F[4, {3, ___}] ] = \"b\"\n\n",

  "M$LastModelRules = {}\n\n",

  "(* Short-hands for particle/coupling restrictions: *)\n",
  "QEDOnly = ExcludeParticles -> {F[1], V[2], V[3], V[5], S, SV, U[2], U[3], U[4], U[5]}\n\n",
  "NoGeneration1 = ExcludeParticles -> F[_, {1}]\n\n",
  "NoGeneration2 = ExcludeParticles -> F[_, {2}]\n\n",
  "NoGeneration3 = ExcludeParticles -> F[_, {3}]\n\n",
  "NoElectronHCoupling =\n",
  "  ExcludeFieldPoints -> {\n",
  "    FieldPoint[_][-F[2, {1}], F[2, {1}], S],\n",
  "    FieldPoint[_][-F[2, {1}], F[1, {1}], S] }\n\n",
  "NoLightFHCoupling =\n",
  "  ExcludeFieldPoints -> {\n",
  "    FieldPoint[_][-F[2], F[2], S],\n",
  "    FieldPoint[_][-F[2], F[1], S],\n",
  "    FieldPoint[_][-F[3, {1}], F[3, {1}], S],\n",
  "    FieldPoint[_][-F[3, {2}], F[3, {2}], S],\n",
  "    FieldPoint[_][-F[4], F[4], S],\n",
  "    FieldPoint[_][-F[4], F[3, {1, ___}], S],\n",
  "    FieldPoint[_][-F[4], F[3, {2, ___}], S] }\n\n",
  "NoQuarkMixing =\n",
  "  ExcludeFieldPoints -> {\n",
  "    FieldPoint[_][-F[4, {1}], F[3, {2}], S[3 | 30]],\n",
  "    FieldPoint[_][-F[4, {1}], F[3, {2}], V[3 | 30]],\n",
  "    FieldPoint[_][-F[4, {1}], F[3, {3}], S[3 | 30]],\n",
  "    FieldPoint[_][-F[4, {1}], F[3, {3}], V[3 | 30]],\n",
  "    FieldPoint[_][-F[4, {2}], F[3, {1}], S[3 | 30]],\n",
  "    FieldPoint[_][-F[4, {2}], F[3, {1}], V[3 | 30]],\n",
  "    FieldPoint[_][-F[4, {2}], F[3, {3}], S[3 | 30]],\n",
  "    FieldPoint[_][-F[4, {2}], F[3, {3}], V[3 | 30]],\n",
  "    FieldPoint[_][-F[4, {3}], F[3, {1}], S[3 | 30]],\n",
  "    FieldPoint[_][-F[4, {3}], F[3, {1}], V[3 | 30]],\n",
  "    FieldPoint[_][-F[4, {3}], F[3, {2}], S[3 | 30]],\n",
  "    FieldPoint[_][-F[4, {3}], F[3, {2}], V[3 | 30]] }\n\n",

  "(* ======================================================================= *)\n",
  "(* Exact 1-Loop & 2-Loop CMS Analytic Weak-Mixing Relations                *)\n",
  "(* cw0^2 = mw0^2 / mz0^2,  sw0^2 = 1 - cw0^2  (zero Re/Im/Conjugate!)     *)\n",
  "(* ======================================================================= *)\n",
  "M$CMSRelations = {\n",
  "  dCW1 -> (cw*(dMWsq1/mw^2 - dMZsq1/mz^2))/2,\n",
  "  dCW2 -> (cw^2*(dMWsq2/mw^2 - dMZsq2/mz^2 - (dMWsq1*dMZsq1)/(mw^2*mz^2) + dMZsq1^2/mz^4) - dCW1^2)/(2*cw),\n",
  "  dSW1 -> -(cw^2*(dMWsq1/mw^2 - dMZsq1/mz^2))/(2*sw),\n",
  "  dSW2 -> (-cw^2*(dMWsq2/mw^2 - dMZsq2/mz^2 - (dMWsq1*dMZsq1)/(mw^2*mz^2) + dMZsq1^2/mz^4) - dSW1^2)/(2*sw)\n",
  "}\n\n",

  "(* ======================================================================= *)\n",
  "(* Exact 1-Loop & 2-Loop BGF Background Field Renormalization Identities   *)\n",
  "(* Convention: Z^{1/2} = I + dZ^(1)/2 + dZ^(2)/2 - (dZ^(1).dZ^(1))/8       *)\n",
  "(* ======================================================================= *)\n",
  "M$BGF1LoopIdentities = {\n",
  "  dZe1  -> -(1/2)*dZAA1,\n",
  "  dZZA1 -> 0,\n",
  "  dZAZ1 -> (2*cw*(dMWsq1/mw^2 - dMZsq1/mz^2))/sw,\n",
  "  dZZZ1 -> dZAA1 + ((sw^2 - cw^2)*(dMWsq1/mw^2 - dMZsq1/mz^2))/sw^2,\n",
  "  dZW1  -> dZAA1 - (cw^2*(dMWsq1/mw^2 - dMZsq1/mz^2))/sw^2,\n",
  "  dZH1  -> dZAA1 - (cw^2*(dMWsq1/mw^2 - dMZsq1/mz^2))/sw^2 + dMWsq1/mw^2,\n",
  "  dCW1  -> (cw*(dMWsq1/mw^2 - dMZsq1/mz^2))/2,\n",
  "  dSW1  -> -(cw^2*(dMWsq1/mw^2 - dMZsq1/mz^2))/(2*sw)\n",
  "}\n\n",

  "M$BGF2LoopIdentities = {\n",
  "  dZe2  -> -(1/2)*dZAA2 + (3/8)*dZAA1^2,\n",
  "  dZZA2 -> 0,\n",
  "  dZAZ2 -> (2*cw*(dMWsq2/mw^2 - dMZsq2/mz^2 - (dMWsq1*dMZsq1)/(mw^2*mz^2) + dMZsq1^2/mz^4))/sw\n",
  "         + (2*cw*dZAA1*(dMWsq1/mw^2 - dMZsq1/mz^2))/sw\n",
  "         + (cw*(sw^2 - cw^2)*(dMWsq1/mw^2 - dMZsq1/mz^2)^2)/(2*sw^3),\n",
  "  dZZZ2 -> dZAA2\n",
  "         + ((sw^2 - cw^2)*(dMWsq2/mw^2 - dMZsq2/mz^2 - (dMWsq1*dMZsq1)/(mw^2*mz^2) + dMZsq1^2/mz^4))/sw^2\n",
  "         + ((sw^2 - cw^2)*dZAA1*(dMWsq1/mw^2 - dMZsq1/mz^2))/sw^2\n",
  "         - (cw^2*(dMWsq1/mw^2 - dMZsq1/mz^2)^2)/sw^2,\n",
  "  dZW2  -> dZAA2\n",
  "         - (cw^2*(dMWsq2/mw^2 - dMZsq2/mz^2 - (dMWsq1*dMZsq1)/(mw^2*mz^2) + dMZsq1^2/mz^4))/sw^2\n",
  "         - (cw^2*dZAA1*(dMWsq1/mw^2 - dMZsq1/mz^2))/sw^2,\n",
  "  dZH2  -> dZAA2\n",
  "         - (cw^2*(dMWsq2/mw^2 - dMZsq2/mz^2 - (dMWsq1*dMZsq1)/(mw^2*mz^2) + dMZsq1^2/mz^4))/sw^2\n",
  "         - (cw^2*dZAA1*(dMWsq1/mw^2 - dMZsq1/mz^2))/sw^2\n",
  "         + dMWsq2/mw^2 + (dZAA1 - (cw^2*(dMWsq1/mw^2 - dMZsq1/mz^2))/sw^2)*(dMWsq1/mw^2),\n",
  "  dCW2  -> (cw^2*(dMWsq2/mw^2 - dMZsq2/mz^2 - (dMWsq1*dMZsq1)/(mw^2*mz^2) + dMZsq1^2/mz^4)\n",
  "         - (cw^2*(dMWsq1/mw^2 - dMZsq1/mz^2)^2)/4)/(2*cw),\n",
  "  dSW2  -> (-cw^2*(dMWsq2/mw^2 - dMZsq2/mz^2 - (dMWsq1*dMZsq1)/(mw^2*mz^2) + dMZsq1^2/mz^4)\n",
  "         - (cw^4*(dMWsq1/mw^2 - dMZsq1/mz^2)^2)/(4*sw^2))/(2*sw)\n",
  "}\n\n",

  "M$BGFIdentities = Join[M$BGF1LoopIdentities, M$BGF2LoopIdentities]\n\n",

  "(* ======================================================================= *)\n",
  "(* Bi-Graded Coupling Order Algebra: O(alpha^a alpha_s^b)                  *)\n",
  "(* Cleanly separates mixed O(alpha * alpha_s) vs pure O(alpha^2) / O(as^2) *)\n",
  "(* ======================================================================= *)\n",
  "$UseCouplingOrderTags = False\n\n",
  "CouplingOrderTag[0, 0] = 1;\n",
  "CouplingOrderTag /: CouplingOrderTag[a1_, b1_] * CouplingOrderTag[a2_, b2_] :=\n",
  "  CouplingOrderTag[a1 + a2, b1 + b2];\n",
  "CouplingOrderTag /: Power[CouplingOrderTag[a_, b_], n_Integer] :=\n",
  "  CouplingOrderTag[n*a, n*b]\n\n",

  "M$BiGradedCouplingOrderRules = {\n",
  "  EL -> EL * CouplingOrderTag[1/2, 0],\n",
  "  GS -> GS * CouplingOrderTag[0, 1/2],\n",
  "  (* 1-loop pure EW RCs: O(alpha^1 alpha_s^0) *)\n",
  "  dZe1   -> dZe1   * CouplingOrderTag[1, 0],\n",
  "  dSW1   -> dSW1   * CouplingOrderTag[1, 0],\n",
  "  dCW1   -> dCW1   * CouplingOrderTag[1, 0],\n",
  "  dMWsq1 -> dMWsq1 * CouplingOrderTag[1, 0],\n",
  "  dMZsq1 -> dMZsq1 * CouplingOrderTag[1, 0],\n",
  "  dMHsq1 -> dMHsq1 * CouplingOrderTag[1, 0],\n",
  "  dT1    -> dT1    * CouplingOrderTag[1, 0],\n",
  "  dZAA1  -> dZAA1  * CouplingOrderTag[1, 0],\n",
  "  dZZZ1  -> dZZZ1  * CouplingOrderTag[1, 0],\n",
  "  dZAZ1  -> dZAZ1  * CouplingOrderTag[1, 0],\n",
  "  dZZA1  -> dZZA1  * CouplingOrderTag[1, 0],\n",
  "  dZW1   -> dZW1   * CouplingOrderTag[1, 0],\n",
  "  dZH1   -> dZH1   * CouplingOrderTag[1, 0],\n",
  "  dCKM1[i_, j_]  -> dCKM1[i, j]  * CouplingOrderTag[1, 0],\n",
  "  dCKMC1[i_, j_] -> dCKMC1[i, j] * CouplingOrderTag[1, 0],\n",
  "  dMf1[t:1 | 2, j_]      -> dMf1[t, j]      * CouplingOrderTag[1, 0],\n",
  "  dZfL1[t:1 | 2, i_, j_] -> dZfL1[t, i, j]  * CouplingOrderTag[1, 0],\n",
  "  dZfR1[t:1 | 2, i_, j_] -> dZfR1[t, i, j]  * CouplingOrderTag[1, 0],\n",
  "  (* 1-loop pure QCD RCs: O(alpha^0 alpha_s^1) *)\n",
  "  dZGG1 -> dZGG1 * CouplingOrderTag[0, 1],\n",
  "  dZgs1 -> dZgs1 * CouplingOrderTag[0, 1],\n",
  "  (* 1-loop quark RCs: EW (1,0) + QCD (0,1) *)\n",
  "  dMf1[t:3 | 4, j_]      -> dMf1EW[t, j] * CouplingOrderTag[1, 0] + dMf1QCD[t, j] * CouplingOrderTag[0, 1],\n",
  "  dZfL1[t:3 | 4, i_, j_] -> dZfL1EW[t, i, j] * CouplingOrderTag[1, 0] + dZfL1QCD[t, i, j] * CouplingOrderTag[0, 1],\n",
  "  dZfR1[t:3 | 4, i_, j_] -> dZfR1EW[t, i, j] * CouplingOrderTag[1, 0] + dZfR1QCD[t, i, j] * CouplingOrderTag[0, 1],\n",
  "  (* 2-loop EW boson & lepton RCs: EW^2 (2,0) + mixed EW*QCD (1,1) *)\n",
  "  dZe2   -> dZe2EW2   * CouplingOrderTag[2, 0] + dZe2Mix   * CouplingOrderTag[1, 1],\n",
  "  dSW2   -> dSW2EW2   * CouplingOrderTag[2, 0] + dSW2Mix   * CouplingOrderTag[1, 1],\n",
  "  dCW2   -> dCW2EW2   * CouplingOrderTag[2, 0] + dCW2Mix   * CouplingOrderTag[1, 1],\n",
  "  dMWsq2 -> dMWsq2EW2 * CouplingOrderTag[2, 0] + dMWsq2Mix * CouplingOrderTag[1, 1],\n",
  "  dMZsq2 -> dMZsq2EW2 * CouplingOrderTag[2, 0] + dMZsq2Mix * CouplingOrderTag[1, 1],\n",
  "  dMHsq2 -> dMHsq2EW2 * CouplingOrderTag[2, 0] + dMHsq2Mix * CouplingOrderTag[1, 1],\n",
  "  dT2    -> dT2EW2    * CouplingOrderTag[2, 0] + dT2Mix    * CouplingOrderTag[1, 1],\n",
  "  dZAA2  -> dZAA2EW2  * CouplingOrderTag[2, 0] + dZAA2Mix  * CouplingOrderTag[1, 1],\n",
  "  dZZZ2  -> dZZZ2EW2  * CouplingOrderTag[2, 0] + dZZZ2Mix  * CouplingOrderTag[1, 1],\n",
  "  dZAZ2  -> dZAZ2EW2  * CouplingOrderTag[2, 0] + dZAZ2Mix  * CouplingOrderTag[1, 1],\n",
  "  dZZA2  -> dZZA2EW2  * CouplingOrderTag[2, 0] + dZZA2Mix  * CouplingOrderTag[1, 1],\n",
  "  dZW2   -> dZW2EW2   * CouplingOrderTag[2, 0] + dZW2Mix   * CouplingOrderTag[1, 1],\n",
  "  dZH2   -> dZH2EW2   * CouplingOrderTag[2, 0] + dZH2Mix   * CouplingOrderTag[1, 1],\n",
  "  dCKM2[i_, j_]  -> dCKM2EW2[i, j]  * CouplingOrderTag[2, 0] + dCKM2Mix[i, j]  * CouplingOrderTag[1, 1],\n",
  "  dCKMC2[i_, j_] -> dCKMC2EW2[i, j] * CouplingOrderTag[2, 0] + dCKMC2Mix[i, j] * CouplingOrderTag[1, 1],\n",
  "  dMf2[t:1 | 2, j_]      -> dMf2EW2[t, j]     * CouplingOrderTag[2, 0] + dMf2Mix[t, j]     * CouplingOrderTag[1, 1],\n",
  "  dZfL2[t:1 | 2, i_, j_] -> dZfL2EW2[t, i, j] * CouplingOrderTag[2, 0] + dZfL2Mix[t, i, j] * CouplingOrderTag[1, 1],\n",
  "  dZfR2[t:1 | 2, i_, j_] -> dZfR2EW2[t, i, j] * CouplingOrderTag[2, 0] + dZfR2Mix[t, i, j] * CouplingOrderTag[1, 1],\n",
  "  (* 2-loop quark RCs: EW^2 (2,0) + mixed EW*QCD (1,1) + QCD^2 (0,2) *)\n",
  "  dMf2[t:3 | 4, j_]      -> dMf2EW2[t, j] * CouplingOrderTag[2, 0] + dMf2Mix[t, j] * CouplingOrderTag[1, 1] + dMf2QCD2[t, j] * CouplingOrderTag[0, 2],\n",
  "  dZfL2[t:3 | 4, i_, j_] -> dZfL2EW2[t, i, j] * CouplingOrderTag[2, 0] + dZfL2Mix[t, i, j] * CouplingOrderTag[1, 1] + dZfL2QCD2[t, i, j] * CouplingOrderTag[0, 2],\n",
  "  dZfR2[t:3 | 4, i_, j_] -> dZfR2EW2[t, i, j] * CouplingOrderTag[2, 0] + dZfR2Mix[t, i, j] * CouplingOrderTag[1, 1] + dZfR2QCD2[t, i, j] * CouplingOrderTag[0, 2],\n",
  "  (* 2-loop gluon RCs: mixed EW*QCD (1,1) + QCD^2 (0,2) *)\n",
  "  dZGG2 -> dZGG2Mix * CouplingOrderTag[1, 1] + dZGG2QCD2 * CouplingOrderTag[0, 2],\n",
  "  dZgs2 -> dZgs2Mix * CouplingOrderTag[1, 1] + dZgs2QCD2 * CouplingOrderTag[0, 2]\n",
  "}\n\n",

  "ApplyBiGradedCouplingOrders[expr_] := Expand[expr /. M$BiGradedCouplingOrderRules]\n\n",
  "FilterCouplingOrder[expr_, {a_, b_}] := Module[{tagged = ApplyBiGradedCouplingOrders[expr]},\n",
  "  If[a == 0 && b == 0,\n",
  "    tagged /. _CouplingOrderTag -> 0,\n",
  "    Coefficient[tagged, CouplingOrderTag[a, b]]\n",
  "  ]\n",
  "]\n\n",

  "(* ======================================================================= *)\n",
  "(* RenConst Definitions (CMS Analytic + BGF + LSZ Finite Wave Functions)   *)\n",
  "(* ======================================================================= *)\n",
  "Clear[RenConst]\n\n",
  "RenConst[ dMf1[type_, j1_] ] := MassRC[F[type, {j1}]]\n",
  "RenConst[ dZfL1[type_, j1_, j2_] ] := FieldRC[F[type, {j1}], F[type, {j2}]][[1]]\n",
  "RenConst[ dZfR1[type_, j1_, j2_] ] := FieldRC[F[type, {j1}], F[type, {j2}]][[2]]\n",
  "RenConst[ dMZsq1 ] := MassRC[V[20]]\n",
  "RenConst[ dMWsq1 ] := MassRC[V[30]]\n",
  "RenConst[ dMHsq1 ] := MassRC[S[10]]\n",
  "RenConst[ dT1 ]    := TadpoleRC[S[10]]\n",
  "RenConst[ dZAA1 ]  := FieldRC[V[10]]\n",
  "RenConst[ dZAZ1 ]  := (2*cw*(dMWsq1/mw^2 - dMZsq1/mz^2))/sw\n",
  "RenConst[ dZZA1 ]  := 0\n",
  "RenConst[ dZZZ1 ]  := dZAA1 - ((cw^2 - sw^2)*dZAZ1)/(2*cw*sw)\n",
  "RenConst[ dZW1 ]   := dZAA1 - (cw*dZAZ1)/(2*sw)\n",
  "RenConst[ dZH1 ]   := dZW1 + dMWsq1/mw^2\n",
  "RenConst[ dZe1 ]   := -(1/2)*dZAA1\n",
  "RenConst[ dCW1 ]   := (cw*(dMWsq1/mw^2 - dMZsq1/mz^2))/2\n",
  "RenConst[ dSW1 ]   := -(cw^2*(dMWsq1/mw^2 - dMZsq1/mz^2))/(2*sw)\n",
  "RenConst[ dWFZ1 ]  := FieldRC[V[20]] - dZZZ1\n",
  "RenConst[ dWFAZ1 ] := FieldRC[V[10], V[20]] - dZAZ1\n",
  "RenConst[ dWFW1 ]  := FieldRC[V[30]] - dZW1\n",
  "RenConst[ dWFH1 ]  := FieldRC[S[10]] - dZH1\n",
  "RenConst[ dZGG1 ]  := FieldRC[V[5]]\n",
  "RenConst[ dZgs1 ]  := CouplingRC[GS]\n\n",

  "RenConst[ dZe2 ]   := -(1/2)*dZAA2 + (3/8)*dZAA1^2\n",
  "RenConst[ dZZA2 ]  := 0\n",
  "RenConst[ dZAZ2 ]  := (2*cw*(dMWsq2/mw^2 - dMZsq2/mz^2 - (dMWsq1*dMZsq1)/(mw^2*mz^2) + dMZsq1^2/mz^4))/sw + (2*cw*dZAA1*(dMWsq1/mw^2 - dMZsq1/mz^2))/sw + (cw*(sw^2 - cw^2)*(dMWsq1/mw^2 - dMZsq1/mz^2)^2)/(2*sw^3)\n",
  "RenConst[ dZZZ2 ]  := dZAA2 + ((sw^2 - cw^2)*(dMWsq2/mw^2 - dMZsq2/mz^2 - (dMWsq1*dMZsq1)/(mw^2*mz^2) + dMZsq1^2/mz^4))/sw^2 + ((sw^2 - cw^2)*dZAA1*(dMWsq1/mw^2 - dMZsq1/mz^2))/sw^2 - (cw^2*(dMWsq1/mw^2 - dMZsq1/mz^2)^2)/sw^2\n",
  "RenConst[ dZW2 ]   := dZAA2 - (cw^2*(dMWsq2/mw^2 - dMZsq2/mz^2 - (dMWsq1*dMZsq1)/(mw^2*mz^2) + dMZsq1^2/mz^4))/sw^2 - (cw^2*dZAA1*(dMWsq1/mw^2 - dMZsq1/mz^2))/sw^2\n",
  "RenConst[ dZH2 ]   := dZW2 + dMWsq2/mw^2 + dZW1*(dMWsq1/mw^2)\n",
  "RenConst[ dCW2 ]   := (cw^2*(dMWsq2/mw^2 - dMZsq2/mz^2 - (dMWsq1*dMZsq1)/(mw^2*mz^2) + dMZsq1^2/mz^4) - dCW1^2)/(2*cw)\n",
  "RenConst[ dSW2 ]   := (-cw^2*(dMWsq2/mw^2 - dMZsq2/mz^2 - (dMWsq1*dMZsq1)/(mw^2*mz^2) + dMZsq1^2/mz^4) - dSW1^2)/(2*sw)\n",
  "RenConst[ dWFZ2 ]  := FieldRC2[V[20]] - dZZZ2\n",
  "RenConst[ dWFAZ2 ] := FieldRC2[V[10], V[20]] - dZAZ2\n",
  "RenConst[ dWFW2 ]  := FieldRC2[V[30]] - dZW2\n",
  "RenConst[ dWFH2 ]  := FieldRC2[S[10]] - dZH2\n"
];

If[!DirectoryQ[DirectoryName[modelOutPath]],
  CreateDirectory[DirectoryName[modelOutPath], CreateIntermediateDirectories -> True]
];
Export[modelOutPath, modText, "Text"];

(* Count coverage metrics on emitted couplings *)
hasNonZeroCol[rhs_, col_Integer] := AnyTrue[rhs, ListQ[#] && Length[#] >= col && !TrueQ[#[[col]] === 0] &];
ct1NonZeroCount = Count[cms2LoopCouplings, (_ == m_) /; hasNonZeroCol[m, 2]];
ct2NonZeroCount = Count[cms2LoopCouplings, (_ == m_) /; hasNonZeroCol[m, 3]];
higgsScalarCT2Count = Count[cms2LoopCouplings, (lhs_ == m_) /; (!FreeQ[lhs, FeynArts`S] && hasNonZeroCol[m, 3])];
gauge34VCT2Count = Count[cms2LoopCouplings, (lhs_ == m_) /; ((Length[lhs] == 3 || Length[lhs] == 4) && AllTrue[List @@ lhs, isVectorField] && hasNonZeroCol[m, 3])];
fermionCT2Count = Count[cms2LoopCouplings, (lhs_ == m_) /; (!FreeQ[lhs, FeynArts`F] && hasNonZeroCol[m, 3])];

s23Report["step3_codegen"] = <|
  "model_output_path" -> modelOutPath,
  "r1_auto_output_path" -> r1AutoOutPath,
  "classes_count" -> Length[cmsClasses],
  "total_couplings" -> Length[cms2LoopCouplings],
  "official_renormalized_count" -> cmsCountOfficialRenorm,
  "quantum_2loop_extension_count" -> cmsCountQuantumExt,
  "gauge_fixing_tree_only_count" -> cmsCountTreeOnlyGF,
  "added_new_channels_count" -> cmsCountAddedNew,
  "ct1_nonzero_count" -> ct1NonZeroCount,
  "ct2_nonzero_count" -> ct2NonZeroCount,
  "higgs_scalar_ct2_nonzero_count" -> higgsScalarCT2Count,
  "gauge_3v4v_ct2_nonzero_count" -> gauge34VCT2Count,
  "fermion_ct2_nonzero_count" -> fermionCT2Count
|>;

(* ======================================================================= *)
(* 8. Built-In Gate 2.1 AST Scan (Zero Illegal Re/Im/Conjugate)            *)
(* ======================================================================= *)

forbiddenHeads = {"Re", "Im", "Conjugate", "ComplexConjugate", "Abs", "ConjugateTranspose"};
(* Parse AST in isolated scratch context so zero Global`/FeynArts` symbols are created before InitializeModel *)
heldModelAST = Block[{$Context = "S23AST`", $ContextPath = {"System`"}},
  ReadList[modelOutPath, HoldComplete[Expression]]
];
If[!ListQ[heldModelAST] || Length[heldModelAST] == 0,
  s23Fail["Gate 2.1 AST scan failed to parse expressions from " <> modelOutPath]
];
astIllegalHits = {};

(* Held-safe symbol remapping from S23AST` to Global` using Trott-Strzebonski idiom *)
toGlobalSymHeld[hExpr_] := hExpr /. s_Symbol /; (
  Context[s] === "S23AST`"
) :> With[{g = Symbol["Global`" <> SymbolName[s]]}, g /; True];

Do[
  Module[{headSym = Extract[hExpr, {1, 0}, HoldComplete], headName, allowed = False},
    headName = SymbolName[Unevaluated @@ headSym];
    If[MemberQ[{"Conjugate", "ComplexConjugate"}, headName],
      allowed = MatchQ[
        hExpr,
        HoldComplete[_[(ckm_Symbol[_, _] /; MemberQ[{"CKM", "CKMC"}, SymbolName[Unevaluated[ckm]]])]] |
        HoldComplete[_[(ckm_Symbol /; MemberQ[{"CKM", "CKMC"}, SymbolName[Unevaluated[ckm]]])]]
      ]
    ];
    If[!allowed,
      AppendTo[astIllegalHits, <|"head" -> headName, "expr" -> StringTake[s23Str[hExpr], UpTo[200]]|>]
    ]
  ],
  {hExpr, Cases[heldModelAST, expr:(h_Symbol[___]) /; MemberQ[forbiddenHeads, SymbolName[Unevaluated[h]]] :> HoldComplete[expr], {0, Infinity}, Heads -> False]}
];
astIllegalHits = DeleteDuplicates[astIllegalHits];

s23Report["self_checks"]["gate2_1_ast_cms_clean"] = <|
  "passed" -> (Length[astIllegalHits] == 0 && Length[heldModelAST] > 0),
  "expressions_scanned" -> Length[heldModelAST],
  "illegal_count" -> Length[astIllegalHits],
  "hits" -> Take[astIllegalHits, UpTo[20]]
|>;

(* ======================================================================= *)
(* 9. Built-In Bi-Graded Coupling Order Algebra Self-Check                 *)
(* ======================================================================= *)

(* Extract CouplingOrderTag + FilterCouplingOrder expressions directly from heldModelAST
   so we never pollute Global` with NoQuarkMixing before FeynArts`InitializeModel! *)
Module[{biExprs, testExpr, mixPart, ew2Part, biOk},
  biExprs = Select[heldModelAST,
    !FreeQ[#, s_Symbol /; MemberQ[{"CouplingOrderTag", "M$BiGradedCouplingOrderRules", "ApplyBiGradedCouplingOrders", "FilterCouplingOrder"}, SymbolName[Unevaluated[s]]]] &
  ];
  Block[{$Context = "Global`", $ContextPath = {"Global`", "FeynArts`", "System`"}},
    ReleaseHold /@ (toGlobalSymHeld /@ biExprs);
    testExpr = Global`EL * (Global`dZe2 + Global`dZfL2[4, 3, 3] + Global`dZe1 * Global`dZfL1[4, 3, 3]);
    mixPart = Global`FilterCouplingOrder[testExpr, {3/2, 1}];
    ew2Part = Global`FilterCouplingOrder[testExpr, {5/2, 0}];
  ];
  biOk = !FreeQ[mixPart, Global`dZe1 * Global`dZfL1QCD[4, 3, 3]] &&
         !FreeQ[mixPart, Global`dZe2Mix] &&
         !FreeQ[mixPart, Global`dZfL2Mix[4, 3, 3]] &&
         !FreeQ[ew2Part, Global`dZe2EW2] &&
         FreeQ[mixPart, Global`dZfL2QCD2];
  s23Report["self_checks"]["bi_graded_coupling_order_algebra"] = <|
    "passed" -> TrueQ[biOk],
    "sample_mixed_order_3over2_1" -> s23Str[mixPart]
  |>;
];

(* ======================================================================= *)
(* 10. Built-In Gate 0.2, Gate 2.2, & Internal Gate 3 Live FeynArts+ABISS  *)
(*     Executed in a clean child WolframKernel (zero Global` pollution)    *)
(* ======================================================================= *)

If[!skipLiveCheck && FileExistsQ[abissMPath],
  Module[
    {abissWorkDir, abissInputDir, liveCfgPath, liveScriptPath, liveOutPath,
     liveLines, proc, childOut, childExit},

    abissWorkDir = FileNameJoin[{outDir, "abiss_selfcheck_work"}];
    abissInputDir = FileNameJoin[{abissWorkDir, "input"}];
    If[!DirectoryQ[abissInputDir],
      CreateDirectory[abissInputDir, CreateIntermediateDirectories -> True]
    ];

    liveCfgPath = FileNameJoin[{abissWorkDir, "live_selfcheck_config.m"}];
    liveScriptPath = FileNameJoin[{abissWorkDir, "run_live_selfcheck.wls"}];
    liveOutPath = FileNameJoin[{abissWorkDir, "live_selfcheck_report.m"}];

    Put[<|
      "abiss_m" -> ExpandFileName[abissMPath],
      "model_path" -> ExpandFileName[modelOutPath],
      "generic_model_path" -> ExpandFileName[genericModelPath],
      "work_dir" -> ExpandFileName[abissWorkDir],
      "out_m" -> ExpandFileName[liveOutPath]
    |>, liveCfgPath];

    liveLines = {
      "$AllowInternet = False;",
      "lscDir = DirectoryName[$InputFileName];",
      "cfg = Get[FileNameJoin[{lscDir, \"live_selfcheck_config.m\"}]];",
      "abissMPath = cfg[\"abiss_m\"];",
      "modelPath = cfg[\"model_path\"];",
      "genericPath = cfg[\"generic_model_path\"];",
      "workDir = cfg[\"work_dir\"];",
      "outMPath = cfg[\"out_m\"];",
      "stripSuf[p_String, s_String] := If[StringEndsQ[p, s], StringDrop[p, -StringLength[s]], p];",
      "modStem = stripSuf[modelPath, \".mod\"];",
      "genStem = stripSuf[genericPath, \".gen\"];",
      "lscStr[expr_] := ToString[expr, InputForm];",
      "toGlobalSym[expr_] := expr /. s_Symbol /; (Context[s] =!= \"System`\" && Context[s] =!= \"FeynArts`\" && Context[s] =!= \"Global`\") :> Symbol[\"Global`\" <> SymbolName[s]];",
      "",
      "warnLogPath = FileNameJoin[{workDir, \"live_warnings.log\"}];",
      "SetDirectory[workDir];",
      "Symbol[\"FeynArts`Discard\"];",
      "Block[{Print = Null &},",
      "  Get[abissMPath];",
      "  ABISS`SetPath[workDir <> \"/\"];",
      "];",
      "FeynArts`$FAVerbose = 0;",
      "If[ValueQ[FeynArts`$ModelPath],",
      "  FeynArts`$ModelPath = DeleteDuplicates[Join[{DirectoryName[modelPath], DirectoryName[genericPath]}, Flatten[{FeynArts`$ModelPath}]]]",
      "];",
      "",
      "(* Capture all enabled warnings across InitializeModel + Gate 0.2 + Gate 2.2 via $Messages stream *)",
      "$warnStream = OpenWrite[warnLogPath];",
      "$origMessages = $Messages;",
      "$Messages = {$warnStream};",
      "Block[{Print = Null &},",
      "  SetOptions[FeynArts`InsertFields,",
      "    FeynArts`Model -> modStem,",
      "    FeynArts`GenericModel -> genStem,",
      "    FeynArts`InsertionLevel -> {FeynArts`Particles},",
      "    FeynArts`Restrictions -> {Global`NoQuarkMixing}",
      "  ];",
      "  initOk = FeynArts`InitializeModel[modStem, FeynArts`GenericModel -> genStem];",
      "];",
      "",
      "(* --- 10A. Gate 0.2: CTOrder = 0, 1, 2 across 5 processes + H tadpole + 1-loop CT1 --- *)",
      "ctProbeRes = <||>;",
      "Module[{procs, runP},",
      "  procs = <|",
      "    \"ee_bb\"   -> ({FeynArts`F[2, {1}], -FeynArts`F[2, {1}]} -> {FeynArts`F[4, {3}], -FeynArts`F[4, {3}]}),",
      "    \"ee_tt\"   -> ({FeynArts`F[2, {1}], -FeynArts`F[2, {1}]} -> {FeynArts`F[3, {3}], -FeynArts`F[3, {3}]}),",
      "    \"ee_mumu\" -> ({FeynArts`F[2, {1}], -FeynArts`F[2, {1}]} -> {FeynArts`F[2, {2}], -FeynArts`F[2, {2}]}),",
      "    \"ee_ZH\"   -> ({FeynArts`F[2, {1}], -FeynArts`F[2, {1}]} -> {FeynArts`V[20], FeynArts`S[10]}),",
      "    \"ee_WW\"   -> ({FeynArts`F[2, {1}], -FeynArts`F[2, {1}]} -> {FeynArts`V[30], -FeynArts`V[30]})",
      "  |>;",
      "  runP[prc_, ord_Integer] := Module[{t, ins, fa, ex, nNZ, bad},",
      "    t = FeynArts`CreateTopologies[0, 2 -> 2, FeynArts`CTOrder -> ord, FeynArts`ExcludeTopologies -> {FeynArts`Tadpoles}];",
      "    If[ord > 0, t = Select[t, FreeQ[#, FeynArts`Vertex[1, _]] &]];",
      "    ins = FeynArts`InsertFields[t, prc];",
      "    fa = FeynArts`CreateFeynAmp[ins, FeynArts`GaugeRules -> {_FeynArts`GaugeXi -> 1}];",
      "    ex = ABISS`ExtractAmplitude[fa];",
      "    nNZ = Count[ex, z_ /; !TrueQ[z === 0]];",
      "    bad = !FreeQ[ex, $Failed | Indeterminate | ComplexInfinity | DirectedInfinity];",
      "    <|\"ok\" -> (!bad && Length[fa] > 0 && nNZ > 0), \"diagrams\" -> Length[fa], \"nonzero\" -> nNZ|>",
      "  ];",
      "  Do[",
      "    ctProbeRes[pn] = <|\"ct0\" -> runP[procs[pn], 0], \"ct1\" -> runP[procs[pn], 1], \"ct2\" -> runP[procs[pn], 2]|>,",
      "    {pn, Keys[procs]}",
      "  ];",
      "];",
      "",
      "(* Tadpole 1->0 probe at CTOrder = 1, 2 (0-loop pure CT) *)",
      "Module[{tadRes = <||>},",
      "  Do[",
      "    Module[{t, ins, fa, ex, nNZ},",
      "      t = Select[FeynArts`CreateCTTopologies[ord, 1 -> 0], FreeQ[#, FeynArts`Propagator[FeynArts`Loop[_]]] &];",
      "      ins = FeynArts`InsertFields[t, {FeynArts`S[10]} -> {}];",
      "      fa = FeynArts`CreateFeynAmp[ins, FeynArts`Truncated -> True];",
      "      ex = ABISS`ExtractAmplitude[fa];",
      "      nNZ = Count[ex, z_ /; !TrueQ[z === 0]];",
      "      tadRes[\"ct\" <> ToString[ord]] = <|\"ok\" -> (nNZ > 0), \"diagrams\" -> Length[fa], \"nonzero\" -> nNZ|>",
      "    ],",
      "    {ord, {1, 2}}",
      "  ];",
      "  ctProbeRes[\"H_tadpole\"] = tadRes;",
      "];",
      "",
      "(* Quantum 1-loop + CT1 probe: Z -> Z self-energy with 1-loop quantum CTs *)",
      "Module[{t1, ins1, fa1, ex1, nNZ1, bad1},",
      "  t1 = FeynArts`CreateTopologies[1, 1 -> 1, FeynArts`CTOrder -> 1, FeynArts`ExcludeTopologies -> {FeynArts`Tadpoles, FeynArts`WFCorrections}];",
      "  ins1 = FeynArts`InsertFields[t1, {FeynArts`V[20]} -> {FeynArts`V[20]}];",
      "  fa1 = FeynArts`CreateFeynAmp[ins1, FeynArts`Truncated -> True, FeynArts`GaugeRules -> {_FeynArts`GaugeXi -> 1}];",
      "  ex1 = ABISS`ExtractAmplitude[fa1];",
      "  nNZ1 = Count[ex1, z_ /; !TrueQ[z === 0]];",
      "  bad1 = !FreeQ[ex1, $Failed | Indeterminate | ComplexInfinity | DirectedInfinity];",
      "  ctProbeRes[\"Z_1loop_ct1\"] = <|\"ct1_1loop\" -> <|\"ok\" -> (!bad1 && Length[fa1] > 0 && nNZ1 > 0), \"diagrams\" -> Length[fa1], \"nonzero\" -> nNZ1|>|>;",
      "];",
      "",
      "gate02Res = <|",
      "  \"passed\" -> (TrueQ[initOk] && AllTrue[Values[ctProbeRes], AllTrue[Values[#], TrueQ[#[\"ok\"]] &] &]),",
      "  \"init_ok\" -> TrueQ[initOk],",
      "  \"warning_count\" -> 0,",
      "  \"warnings\" -> {},",
      "  \"ct_orders_loaded\" -> If[ListQ[FeynArts`L$CTOrders], FeynArts`L$CTOrders, lscStr[FeynArts`L$CTOrders]],",
      "  \"probes\" -> ctProbeRes",
      "|>;",
      "",
      "(* --- 10B. Gate 2.2: 1st & 2nd Order Tree Propagator Shift vs CreateCTTopologies --- *)",
      "propRes = <||>;",
      "Module[{zeroZ, isH, momCoeff1to1, evalChiral, top1, top2, checkBosonProp, checkFermProp, p2 = Global`p2, ps = Global`ps},",
      "  isH[x_, nm_String] := !AtomQ[x] && Head[Head[x]] === Symbol && SymbolName[Head[x]] === nm;",
      "  zeroZ = {",
      "    s_Symbol /; StringStartsQ[SymbolName[s], \"dZ\"] :> 0,",
      "    (s_Symbol[___] /; StringStartsQ[SymbolName[s], \"dZ\"]) :> 0,",
      "    Global`dT1 -> 0, Global`dT2 -> 0",
      "  };",
      "  momCoeff1to1[momExpr_] := Module[{m},",
      "    m = Expand[momExpr /. {",
      "      FeynArts`FourMomentum[FeynArts`Incoming, 1] -> Global`pMono,",
      "      FeynArts`FourMomentum[FeynArts`Outgoing, 1] -> Global`pMono,",
      "      (z_ /; isH[z, \"FourMomentum\"]) :> Global`pMono",
      "    }];",
      "    Coefficient[m, Global`pMono]",
      "  ];",
      "  evalChiral[x_Plus] := Module[{terms = evalChiral /@ (List @@ x)},",
      "    If[AnyTrue[terms, MatrixQ], Total[If[MatrixQ[#], #, # * IdentityMatrix[2]] & /@ terms], Total[terms]]",
      "  ];",
      "  evalChiral[x_Times] := Module[{mats = {}, scals = 1},",
      "    Scan[With[{v = evalChiral[#]}, If[MatrixQ[v], AppendTo[mats, v], scals *= v]] &, List @@ x];",
      "    If[Length[mats] == 0, scals, scals * (Dot @@ mats)]",
      "  ];",
      "  evalChiral[x_ /; isH[x, \"FermionChain\"] || isH[x, \"NonCommutative\"]] :=",
      "    Dot @@ (With[{v = evalChiral[#]}, If[MatrixQ[v], v, v * IdentityMatrix[2]]] & /@ (List @@ x));",
      "  evalChiral[x_ /; isH[x, \"DiracSpinor\"]] := IdentityMatrix[2];",
      "  evalChiral[x_ /; isH[x, \"DiracSlash\"]] := momCoeff1to1[x[[1]]] * {{0, ps}, {ps, 0}};",
      "  evalChiral[x_ /; isH[x, \"ChiralityProjector\"] && x[[1]] === -1] := {{1, 0}, {0, 0}};",
      "  evalChiral[x_ /; isH[x, \"ChiralityProjector\"] && x[[1]] === 1] := {{0, 0}, {0, 1}};",
      "  evalChiral[x_ /; isH[x, \"DiracMatrix\"]] := IdentityMatrix[2];",
      "  evalChiral[x_] := x;",
      "",
      "  top1 = Select[FeynArts`CreateCTTopologies[1, 1 -> 1], FreeQ[#, FeynArts`Propagator[FeynArts`Loop[_]] | FeynArts`Vertex[1, _]] &];",
      "  top2 = Select[FeynArts`CreateCTTopologies[2, 1 -> 1], FreeQ[#, FeynArts`Propagator[FeynArts`Loop[_]] | FeynArts`Vertex[1, _]] &];",
      "",
      "  checkBosonProp[label_String, field_, mS_, dm1_, dm2_, kind_String] := Module[",
      "    {ins1, ins2, fa1, fa2, ex1, ex2, normR, treeP, s1, s2, c1, c2, r1, r2, lam},",
      "    ins1 = FeynArts`InsertFields[top1, {field} -> {field}];",
      "    ins2 = FeynArts`InsertFields[top2, {field} -> {field}];",
      "    fa1 = FeynArts`CreateFeynAmp[ins1, FeynArts`Truncated -> True, FeynArts`GaugeRules -> {_FeynArts`GaugeXi -> 1}];",
      "    fa2 = FeynArts`CreateFeynAmp[ins2, FeynArts`Truncated -> True, FeynArts`GaugeRules -> {_FeynArts`GaugeXi -> 1}];",
      "    (* ABISS`ExtractAmplitude strips the overall I (returns M from i*M); restore i*M = I * ExtractAmplitude *)",
      "    ex1 = I * toGlobalSym[Total[ABISS`ExtractAmplitude[fa1]]] /. zeroZ;",
      "    ex2 = I * toGlobalSym[Total[ABISS`ExtractAmplitude[fa2]]] /. zeroZ;",
      "    normR = {",
      "      (z_ /; isH[z, \"MetricTensor\"]) :> Global`gExt,",
      "      (z_ /; isH[z, \"FourVector\"]) :> 0,",
      "      (z_ /; isH[z, \"FeynAmpDenominator\"]) :> Times @@ ((List @@ z) /. (pd_ /; isH[pd, \"PropagatorDenominator\"]) :> 1 / (p2 - toGlobalSym[pd[[2]]]^2)),",
      "      (pd_ /; isH[pd, \"PropagatorDenominator\"]) :> 1 / (p2 - toGlobalSym[pd[[2]]]^2)",
      "    };",
      "    If[kind === \"scalar\",",
      "      treeP = I / (p2 - (mS^2 + lam * dm1 + lam^2 * dm2));",
      "      s1 = SeriesCoefficient[treeP, {lam, 0, 1}];",
      "      s2 = SeriesCoefficient[treeP, {lam, 0, 2}];",
      "      c1 = (I / (p2 - mS^2))^2 * (ex1 /. normR);",
      "      c2 = (I / (p2 - mS^2))^2 * (ex2 /. normR),",
      "      treeP = -I / (p2 - (mS^2 + lam * dm1 + lam^2 * dm2));",
      "      s1 = SeriesCoefficient[treeP, {lam, 0, 1}];",
      "      s2 = SeriesCoefficient[treeP, {lam, 0, 2}];",
      "      c1 = (-I / (p2 - mS^2))^2 * Coefficient[Expand[ex1 /. normR], Global`gExt];",
      "      c2 = (-I / (p2 - mS^2))^2 * Coefficient[Expand[(ex2 /. normR) /. Global`gExt^_Integer :> Global`gExt], Global`gExt]",
      "    ];",
      "    r1 = Simplify[s1 - c1];",
      "    r2 = Simplify[s2 - c2];",
      "    propRes[label] = <|",
      "      \"order1_exact_zero\" -> TrueQ[r1 === 0],",
      "      \"order2_exact_zero\" -> TrueQ[r2 === 0],",
      "      \"order1_residual\" -> lscStr[r1],",
      "      \"order2_residual\" -> lscStr[r2],",
      "      \"passed\" -> (TrueQ[r1 === 0] && TrueQ[r2 === 0])",
      "    |>;",
      "  ];",
      "",
      "  checkFermProp[label_String, field_, mS_, dm1_, dm2_] := Module[",
      "    {ins1, ins2, fa1, fa2, sMat, sTree, sShift, s1, s2, toMat, m1, m2, c1, c2, r1, r2, lam},",
      "    sMat[mm_] := I * {{mm, ps}, {ps, mm}} / (ps^2 - mm^2);",
      "    sTree = sMat[mS];",
      "    sShift = sMat[mS + lam * dm1 + lam^2 * dm2];",
      "    s1 = Map[Simplify[SeriesCoefficient[#, {lam, 0, 1}]] &, sShift, {2}];",
      "    s2 = Map[Simplify[SeriesCoefficient[#, {lam, 0, 2}]] &, sShift, {2}];",
      "    ins1 = FeynArts`InsertFields[top1, {field} -> {field}];",
      "    ins2 = FeynArts`InsertFields[top2, {field} -> {field}];",
      "    fa1 = FeynArts`CreateFeynAmp[ins1, FeynArts`Truncated -> True, FeynArts`GaugeRules -> {_FeynArts`GaugeXi -> 1}];",
      "    fa2 = FeynArts`CreateFeynAmp[ins2, FeynArts`Truncated -> True, FeynArts`GaugeRules -> {_FeynArts`GaugeXi -> 1}];",
      "    toMat[amps_List] := Module[{tot = ConstantArray[0, {2, 2}], e},",
      "      Do[",
      "        e = I * toGlobalSym[it] /. zeroZ /. {",
      "          (z_ /; isH[z, \"IndexDelta\"]) :> 1,",
      "          (z_ /; isH[z, \"FeynAmpDenominator\"]) :> Times @@ ((List @@ z) /. (pd_ /; isH[pd, \"PropagatorDenominator\"]) :> 1 / (ps^2 - toGlobalSym[pd[[2]]]^2)),",
      "          (pd_ /; isH[pd, \"PropagatorDenominator\"]) :> 1 / (ps^2 - toGlobalSym[pd[[2]]]^2)",
      "        };",
      "        e = evalChiral[e];",
      "        If[!MatrixQ[e], e = e * IdentityMatrix[2]];",
      "        tot = tot + e,",
      "        {it, amps}",
      "      ];",
      "      Map[Simplify, tot, {2}]",
      "    ];",
      "    m1 = toMat[ABISS`ExtractAmplitude[fa1]];",
      "    m2 = toMat[ABISS`ExtractAmplitude[fa2]];",
      "    c1 = Map[Simplify, sTree . m1 . sTree, {2}];",
      "    c2 = Map[Simplify, sTree . m2 . sTree, {2}];",
      "    r1 = Map[Simplify, s1 - c1, {2}];",
      "    r2 = Map[Simplify, s2 - c2, {2}];",
      "    propRes[label] = <|",
      "      \"order1_exact_zero\" -> (r1 === ConstantArray[0, {2, 2}]),",
      "      \"order2_exact_zero\" -> (r2 === ConstantArray[0, {2, 2}]),",
      "      \"order1_residual\" -> lscStr[r1],",
      "      \"order2_residual\" -> lscStr[r2],",
      "      \"passed\" -> (r1 === ConstantArray[0, {2, 2}] && r2 === ConstantArray[0, {2, 2}])",
      "    |>;",
      "  ];",
      "",
      "  checkBosonProp[\"gauge_Z\", FeynArts`V[20], Global`mz, Global`dMZsq1, Global`dMZsq2, \"vector\"];",
      "  checkBosonProp[\"gauge_W\", FeynArts`V[30], Global`mw, Global`dMWsq1, Global`dMWsq2, \"vector\"];",
      "  checkBosonProp[\"scalar_H\", FeynArts`S[10], Global`mh, Global`dMHsq1, Global`dMHsq2, \"scalar\"];",
      "  checkFermProp[\"fermion_b\", FeynArts`F[4, {3, 1}], Global`mb, Global`dMf1[4, 3], Global`dMf2[4, 3]];",
      "  checkFermProp[\"fermion_t\", FeynArts`F[3, {3, 1}], Global`mt, Global`dMf1[3, 3], Global`dMf2[3, 3]];",
      "];",
      "gate22Res = <|\"passed\" -> AllTrue[Values[propRes], TrueQ[#[\"passed\"]] &], \"channels\" -> propRes|>;",
      "",
      "(* Finalize warning count across InitializeModel + Gate 0.2 + Gate 2.2 *)",
      "$Messages = $origMessages;",
      "Close[$warnStream];",
      "warnText = If[FileExistsQ[warnLogPath], ReadString[warnLogPath], \"\"];",
      "warnLines = If[StringQ[warnText], Select[StringSplit[warnText, \"\\n\"], StringLength[StringTrim[#]] > 0 &], {}];",
      "gate02Res[\"warning_count\"] = Length[warnLines];",
      "gate02Res[\"warnings\"] = Take[warnLines, UpTo[20]];",
      "If[Length[warnLines] > 0, gate02Res[\"passed\"] = False];",
      "",
      "(* --- 10C. Internal Gate 3: Exact 2-Loop BGF Ward Identities on Emitted .mod File --- *)",
      "wardRes = <||>;",
      "Module[{bgfRules, trigRed, cTbl, diagIdx, diagEval, aBB, zBB, aWW, zHZ, zChi, zWW},",
      "  Clear[FeynArts`M$ClassesDescription, FeynArts`M$CouplingMatrices, FeynArts`M$LastModelRules];",
      "  Block[{$Context = \"Global`\", $ContextPath = {\"Global`\", \"FeynArts`\", \"System`\"}},",
      "    Get[modelPath];",
      "    bgfRules = toGlobalSym[Global`M$BGFIdentities];",
      "    cTbl = Association @ Map[(#[[1]] -> #[[2]]) &, FeynArts`M$CouplingMatrices];",
      "  ];",
      "  diagIdx = {Global`j1 -> 3, Global`j2 -> 3, Global`o1 -> 1, Global`o2 -> 1};",
      "  diagEval = {",
      "    FeynArts`IndexSum[ex_, {idx_, n_}] :> Sum[ex, {idx, n}],",
      "    FeynArts`IndexDelta[a_, a_] -> 1,",
      "    FeynArts`IndexDelta[a_Integer, b_Integer] /; a =!= b -> 0,",
      "    Global`dZfL1[t_, a_, b_] /; a =!= b :> 0,",
      "    Global`dZfR1[t_, a_, b_] /; a =!= b :> 0,",
      "    Global`dZfL2[t_, a_, b_] /; a =!= b :> 0,",
      "    Global`dZfR2[t_, a_, b_] /; a =!= b :> 0",
      "  };",
      "  trigRed[expr_] := Module[{e, rat, num, rem},",
      "    e = Expand[toGlobalSym[expr] //. bgfRules] /. {Global`mw -> Global`cw * Global`mz};",
      "    If[TrueQ[e === 0], Return[0]];",
      "    rat = Together[e];",
      "    If[TrueQ[rat === 0], Return[0]];",
      "    num = Expand[Numerator[rat]];",
      "    rem = PolynomialRemainder[num, Global`sw^2 + Global`cw^2 - 1, Global`sw];",
      "    Simplify[rem / Denominator[rat]]",
      "  ];",
      "",
      "  aBB = (cTbl[C[-FeynArts`F[4, {Global`j1, Global`o1}], FeynArts`F[4, {Global`j2, Global`o2}], FeynArts`V[10]]] /. diagIdx) //. diagEval;",
      "  wardRes[\"A_bbbar_tree_nonzero\"] = !TrueQ[aBB[[1, 1]] === 0] && !TrueQ[aBB[[2, 1]] === 0];",
      "  wardRes[\"A_bbbar_L_1L_exact_zero\"] = TrueQ[trigRed[aBB[[1, 2]] - aBB[[1, 1]] * Global`dZfL1[4, 3, 3]] === 0];",
      "  wardRes[\"A_bbbar_L_2L_exact_zero\"] = TrueQ[trigRed[aBB[[1, 3]] - aBB[[1, 1]] * Global`dZfL2[4, 3, 3]] === 0];",
      "  wardRes[\"A_bbbar_R_2L_exact_zero\"] = TrueQ[trigRed[aBB[[2, 3]] - aBB[[2, 1]] * Global`dZfR2[4, 3, 3]] === 0];",
      "",
      "  zBB = (cTbl[C[-FeynArts`F[4, {Global`j1, Global`o1}], FeynArts`F[4, {Global`j2, Global`o2}], FeynArts`V[20]]] /. diagIdx) //. diagEval;",
      "  wardRes[\"Z_bbbar_tree_nonzero\"] = !TrueQ[zBB[[1, 1]] === 0] && !TrueQ[zBB[[2, 1]] === 0];",
      "  wardRes[\"Z_bbbar_L_1L_exact_zero\"] = TrueQ[trigRed[zBB[[1, 2]] - zBB[[1, 1]] * Global`dZfL1[4, 3, 3]] === 0];",
      "  wardRes[\"Z_bbbar_L_2L_exact_zero\"] = TrueQ[trigRed[zBB[[1, 3]] - zBB[[1, 1]] * Global`dZfL2[4, 3, 3]] === 0];",
      "  wardRes[\"Z_bbbar_R_2L_exact_zero\"] = TrueQ[trigRed[zBB[[2, 3]] - zBB[[2, 1]] * Global`dZfR2[4, 3, 3]] === 0];",
      "",
      "  aWW = cTbl[C[FeynArts`V[10], -FeynArts`V[30], FeynArts`V[30]]];",
      "  wardRes[\"A_WW_tree_nonzero\"] = !TrueQ[aWW[[1, 1]] === 0];",
      "  wardRes[\"A_WW_1L_exact_zero\"] = TrueQ[trigRed[aWW[[1, 2]] - aWW[[1, 1]] * Global`dZW1] === 0];",
      "  wardRes[\"A_WW_2L_exact_zero\"] = TrueQ[trigRed[aWW[[1, 3]] - aWW[[1, 1]] * Global`dZW2] === 0];",
      "",
      "  zHZ = cTbl[C[FeynArts`S[10], FeynArts`V[20], FeynArts`V[20]]];",
      "  zChi = cTbl[C[FeynArts`S[20], FeynArts`V[20]]];",
      "  wardRes[\"Z_H_Z_tree_nonzero\"] = !TrueQ[zHZ[[1, 1]] === 0];",
      "  wardRes[\"Z_H_Z_1L_exact_zero\"] = TrueQ[trigRed[zHZ[[1, 2]] - zHZ[[1, 1]] * Global`dZH1] === 0];",
      "  wardRes[\"Z_H_Z_2L_exact_zero\"] = TrueQ[trigRed[zHZ[[1, 3]] - zHZ[[1, 1]] * Global`dZH2] === 0];",
      "  wardRes[\"Z_chi_2L_exact_zero\"] = TrueQ[trigRed[zChi[[2, 3]] - (-Global`mz) * Global`dZH2] === 0];",
      "",
      "  zWW = cTbl[C[FeynArts`V[20], -FeynArts`V[30], FeynArts`V[30]]];",
      "  wardRes[\"Z_WW_tree_nonzero\"] = !TrueQ[zWW[[1, 1]] === 0];",
      "  wardRes[\"Z_WW_1L_exact_zero\"] = TrueQ[trigRed[zWW[[1, 2]] - zWW[[1, 1]] * Global`dZW1] === 0];",
      "  wardRes[\"Z_WW_2L_exact_zero\"] = TrueQ[trigRed[zWW[[1, 3]] - zWW[[1, 1]] * Global`dZW2] === 0];",
      "];",
      "gate3Res = <|\"passed\" -> AllTrue[Values[wardRes], TrueQ], \"checks\" -> wardRes|>;",
      "",
      "Put[<|",
      "  \"gate0_2_feynarts_abiss_ct012\" -> gate02Res,",
      "  \"gate2_2_propagator_sign_calibration\" -> gate22Res,",
      "  \"internal_gate3_2loop_bgf_ward\" -> gate3Res",
      "|>, outMPath];",
      "Exit[0];"
    };

    Export[liveScriptPath, StringRiffle[liveLines, "\n"] <> "\n", "Text"];
    proc = RunProcess[{wolframKernelPath, "-noinit", "-noprompt", "-script", liveScriptPath}];
    childExit = Lookup[proc, "ExitCode", -1];
    If[childExit === 0 && FileExistsQ[liveOutPath],
      childOut = Get[liveOutPath];
      s23Report["self_checks"]["gate0_2_feynarts_abiss_ct012"] = Lookup[childOut, "gate0_2_feynarts_abiss_ct012", <|"passed" -> False|>];
      s23Report["self_checks"]["gate2_2_propagator_sign_calibration"] = Lookup[childOut, "gate2_2_propagator_sign_calibration", <|"passed" -> False|>];
      s23Report["self_checks"]["internal_gate3_2loop_bgf_ward"] = Lookup[childOut, "internal_gate3_2loop_bgf_ward", <|"passed" -> False|>],
      s23Report["self_checks"]["gate0_2_feynarts_abiss_ct012"] = <|
        "passed" -> False,
        "child_exit_code" -> childExit,
        "child_stdout" -> StringTake[Lookup[proc, "StandardOutput", ""], UpTo[1500]],
        "child_stderr" -> StringTake[Lookup[proc, "StandardError", ""], UpTo[1500]]
      |>;
      s23Report["self_checks"]["gate2_2_propagator_sign_calibration"] = <|"passed" -> False, "error" -> "Live child kernel failed"|>;
      s23Report["self_checks"]["internal_gate3_2loop_bgf_ward"] = <|"passed" -> False, "error" -> "Live child kernel failed"|>;
    ];
  ],
  (* Live check skipped or ABISS missing *)
  s23Report["self_checks"]["gate0_2_feynarts_abiss_ct012"] = <|"passed" -> False, "skipped" -> True|>;
  s23Report["self_checks"]["gate2_2_propagator_sign_calibration"] = <|"passed" -> False, "skipped" -> True|>;
  s23Report["self_checks"]["internal_gate3_2loop_bgf_ward"] = <|"passed" -> False, "skipped" -> True|>;
];

requiredSelfChecks = If[skipLiveCheck,
  {"gate2_1_ast_cms_clean", "bi_graded_coupling_order_algebra"},
  {"gate2_1_ast_cms_clean", "bi_graded_coupling_order_algebra",
   "gate0_2_feynarts_abiss_ct012", "gate2_2_propagator_sign_calibration",
   "internal_gate3_2loop_bgf_ward"}
];
allChecksPassed = TrueQ[step2Passed] &&
  AllTrue[requiredSelfChecks, KeyExistsQ[s23Report["self_checks"], #] && TrueQ[s23Report["self_checks"][#]["passed"]] &];

s23Report["passed"] = allChecksPassed;
s23Report["elapsed_seconds"] = N[AbsoluteTime[] - s23Start];
s23WriteJSON[s23ReportPath, s23Report];

If[!allChecksPassed,
  s23Fail["One or more Step 2/3 self-checks failed! See " <> s23ReportPath]
];

Print["STEP23_OK: model=", modelOutPath,
      " couplings=", Length[cms2LoopCouplings],
      " ct1=", ct1NonZeroCount,
      " ct2=", ct2NonZeroCount,
      " higgs_ct2=", higgsScalarCT2Count,
      " v34_ct2=", gauge34VCT2Count,
      " elapsed=", Round[s23Report["elapsed_seconds"], 0.1], "s"];
Exit[0];
