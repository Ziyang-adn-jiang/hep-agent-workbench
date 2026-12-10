(* WS-1 Independent Canonical IR Roundtrip Verifier (G1-3 & NC-1B).
   Loads canonical_families.json + canonical_scalar_interferences/dim{4,6,8}/*.m +
   the pre-mapping shifted source integrands, reconstructs EVERY CanonInt["family_id", {idx...}]
   strictly from canonical_families.json propagators (momentum & mass), and asserts exact
   Together[orig - reconstructed] === 0.
   Under NC-1B (mutated propagator mass in canonical_families.json), fails deterministically
   with exact non-zero residual diagnostics! *)

Get[FileNameJoin[{DirectoryName[$InputFileName], "ws1_common.wl"}]];

rtStart = AbsoluteTime[];
reqPath = Environment["HEP_WS1_RT_REQ"];
repPath = Environment["HEP_WS1_RT_REP"];
If[(!StringQ[reqPath] || StringLength[reqPath] == 0) && Length[$ScriptCommandLine] >= 2, reqPath = $ScriptCommandLine[[2]]];
If[(!StringQ[repPath] || StringLength[repPath] == 0) && Length[$ScriptCommandLine] >= 3, repPath = $ScriptCommandLine[[3]]];

failRT[msg_String] := (
  If[StringQ[repPath] && StringLength[repPath] > 0,
    ws1WriteJSON[repPath, <|"passed" -> False, "error" -> msg, "elapsed_seconds" -> N[AbsoluteTime[] - rtStart]|>]
  ];
  Print["WS1_RT_ERROR: ", msg];
  Exit[2]
);

If[!StringQ[reqPath] || !FileExistsQ[reqPath], failRT["Missing request JSON: " <> ToString[reqPath]]];
requestSHA = ws1FileSHA[reqPath];
req = ws1ReadJSON[reqPath];
If[!AssociationQ[req], failRT["Invalid request JSON: " <> reqPath]];
famDoc = ws1ReadJSON[Lookup[req, "canonical_families_path", ""]];
If[!AssociationQ[famDoc], failRT["Invalid or missing canonical_families.json"]];
scratchDir = req["scratch_dir"];
CreateDirectory[scratchDir, CreateIntermediateDirectories -> True];

rt = ws1LoadRuntimeAndModel[
  req["abiss_m"],
  req["model_path"],
  req["generic_model_path"],
  scratchDir,
  "complex_mass_scheme"
];
If[rt === $Failed, failRT["Failed to load runtime"]];

discStage = Quiet[Check[Get[req["discovery_stage_file"]], $Failed]];
If[!AssociationQ[discStage], failRT["Missing or invalid discovery_stage.m"]];
manifest = ws1ReadJSON[Lookup[req, "manifest_path", ""]];
If[!AssociationQ[manifest], failRT["Missing or invalid manifest JSON"]];
legMasses = manifest["zero_mass_policy"]["active_external_leg_masses"];
mSymForLeg[idx_Integer] := Module[{ms = legMasses[[idx]]["effective_mass_symbol"]},
  If[ms === "0", 0, Symbol["Global`" <> ms]]
];
m1 = mSymForLeg[1]; m2 = mSymForLeg[2]; m3 = mSymForLeg[3]; m4 = mSymForLeg[4];

ws1WriteAbissInputFiles[scratchDir, discStage["prc_expr"], {m1, m2, m3, m4}, {Global`q1, Global`q2}];
ws1AbissSym["ImportInput"][];
ws1EnsureKinematicsReady[];

famById = <||>;
Do[famById[f["family_id"]] = f, {f, famDoc["families"]}];

reconstructFromFamDocTagged[fid_String, idxList_List] := Module[{f, props, ms, signs},
  If[!KeyExistsQ[famById, fid], Return[Global`MissingFamily[fid]]];
  f = famById[fid];
  props = (ws1ParseExpr[#["momentum"]] &) /@ f["propagators"];
  ms = (ws1ParseExpr[#["mass"]] &) /@ f["propagators"];
  signs = (Round[Lookup[#, "sign", 1]] &) /@ f["propagators"];
  If[Length[props] =!= Length[idxList], Return[Global`ArityMismatch[fid, idxList]]];
  Times @@ MapThread[
    With[{poly = Expand[(#4 * (ws1SP[#1, #1] - #2^2)) /. ws1GetMomentumLaw[] /. ws1GetUserMandelstam[] /. ws1GetUserKinematics[]]},
      If[#3 > 0, Global`ws1Den[poly]^(-#3), poly^(-#3)]
    ] &,
    {props, ms, idxList, signs}
  ]
];

rows = {};
allOk = True;
totalIntegrals = 0;

Do[
  Module[{ref = Get[refFile], sid, d0, mPath, canonExpr, canonInts, pairRecs,
          aggDiff, ok = True, firstResidual = "0"},
    sid = ref["subsector_id"];
    d0 = Round[ref["d0"]];
    mPath = ref["canonical_m_path"];
    canonExpr = Block[{$Context = "Global`", $ContextPath = {"System`", "Global`"}}, Get[mPath]];
    canonInts = DeleteDuplicates[Cases[canonExpr, Global`CanonInt[_String, _List], {0, Infinity}]];
    totalIntegrals += Length[canonInts];

    pairRecs = Lookup[ref, "pair_records", {}];
    If[ListQ[pairRecs] && Length[pairRecs] > 0,
      (* 1. Verify on-disk aggregated canonical .m file equals exact sum of pair canonical expressions *)
      aggDiff = Collect[Expand[canonExpr - Total[Lookup[pairRecs, "canonical_pair_expr"]]], Global`CanonInt[__], Together];
      If[!TrueQ[aggDiff === 0],
        ok = False;
        firstResidual = "AGG_MISMATCH: " <> StringTake[ws1FormatCanonicalExpr[aggDiff], UpTo[180]];
      ];
      (* 2. Verify EVERY CanonInt reconstructs strictly from canonical_families.json to exact shifted integrand *)
      Do[
        Module[{sE, cE = pr["canonical_pair_expr"], invE, diffE},
          sE = Which[
            KeyExistsQ[pr, "shifted_source_expr"],
              pr["shifted_source_expr"],
            KeyExistsQ[pr, "shifted_source_path"] && StringQ[pr["shifted_source_path"]],
              Module[{sp = pr["shifted_source_path"], expSha = Lookup[pr, "shifted_source_sha256", ""]},
                If[!FileExistsQ[sp],
                  failRT["Missing shifted_source_path in roundtrip check: " <> sp]
                ];
                If[StringQ[expSha] && StringLength[expSha] > 0 && ws1FileSHA[sp] =!= expSha,
                  failRT["SHA256 mismatch for shifted_source_path in roundtrip check: " <> sp]
                ];
                ws1UnpackAbissPair[Get[sp]]
              ],
            True,
              failRT["pair_record missing shifted_source_expr and shifted_source_path"]
          ];
          invE = cE /. Global`CanonInt[fid_String, idxList_List] :> reconstructFromFamDocTagged[fid, idxList];
          diffE = ws1ExactLoopIntegrandDiff[sE, invE];
          If[!TrueQ[diffE === 0],
            ok = False;
            If[firstResidual === "0",
              firstResidual = StringTake[ws1FormatCanonicalExpr[diffE], UpTo[220]]
            ];
          ];
        ],
        {pr, pairRecs}
      ],
      (* Fallback for zero or single-expr reference files *)
      Module[{srcExpr = Lookup[ref, "shifted_source_expr", 0], invExpr, diff},
        invExpr = canonExpr /. Global`CanonInt[fid_String, idxList_List] :> reconstructFromFamDocTagged[fid, idxList];
        diff = ws1ExactLoopIntegrandDiff[srcExpr, invExpr];
        ok = TrueQ[diff === 0];
        If[!ok, firstResidual = StringTake[ws1FormatCanonicalExpr[diff], UpTo[220]]];
      ]
    ];

    If[!ok, allOk = False];
    AppendTo[rows, <|
      "subsector_id" -> sid,
      "d0" -> d0,
      "canon_int_count" -> Length[canonInts],
      "residual_zero" -> ok,
      "residual_preview" -> firstResidual
    |>];
  ],
  {refFile, req["reference_files"]}
];

ws1WriteJSON[repPath, <|
  "request_sha256" -> requestSHA,
  "outputs_sha256" -> AssociationMap[ws1FileSHA, Prepend[req["reference_files"], req["canonical_families_path"]]],
  "passed" -> allOk,
  "checked_files" -> Length[rows],
  "total_canon_ints_verified" -> totalIntegrals,
  "results" -> rows,
  "elapsed_seconds" -> N[AbsoluteTime[] - rtStart]
|>];

Exit[If[TrueQ[allOk], 0, 2]];
