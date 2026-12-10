(* WS-3 Parallel 1-Loop AMFlow 2.0 C++ Single-Family Worker.
   - Solves ONE canonical 1-loop integral family (B0/C0/D0 at D0 in {4, 6, 8})
     under JobRunner confinement (RefineBasis -> False, DESolver -> "CPP", $AllowInternet = False).
   - Atomically merges results into the shared cache/ws3_1l_amflow_cache/ws3_amf_L1_D*.m file
     and immediately reclaims its temporary AMFlow working directory. *)

Get[FileNameJoin[{DirectoryName[$InputFileName], "..", "process_compiler", "ws1_common.wl"}]];

wStart = AbsoluteTime[];
reqPath = Environment["HEP_WS3_AMF1L_REQ"];
repPath = Environment["HEP_WS3_AMF1L_REP"];
If[(!StringQ[reqPath] || StringLength[reqPath] == 0) && Length[$ScriptCommandLine] >= 2, reqPath = $ScriptCommandLine[[2]]];
If[(!StringQ[repPath] || StringLength[repPath] == 0) && Length[$ScriptCommandLine] >= 3, repPath = $ScriptCommandLine[[3]]];

If[!StringQ[reqPath] || !FileExistsQ[reqPath], Print["WS3_AMF1L_ERROR: Missing request JSON"]; Exit[2]];
req = ws1ReadJSON[reqPath];

failWorker[msg_String] := (
  ws1WriteJSON[repPath, <|"passed" -> False, "error" -> msg, "elapsed_seconds" -> N[AbsoluteTime[] - wStart]|>];
  Print["WS3_AMF1L_ERROR: ", msg];
  Exit[2]
);

specMPath = req["spec_m_path"];
If[!StringQ[specMPath] || !FileExistsQ[specMPath], failWorker["Missing family spec .m file: " <> ToString[specMPath]]];
fSpec = Block[{$Context = "Global`", $ContextPath = {"System`", "Global`"}}, Get[specMPath]];
If[!AssociationQ[fSpec], failWorker["Invalid family spec .m format"]];
sheet = Lookup[fSpec, "i0_prescription", "+i0"];
If[!MemberQ[{"+i0", "-i0"}, sheet] || sheet =!= Lookup[req, "i0_prescription", sheet] ||
   Lookup[fSpec, "prescription_sign", 1] =!= If[sheet === "-i0", -1, 1],
  failWorker["Inconsistent AMFlow family prescription"]];

d0 = Round[fSpec["d0"]];
famKey = fSpec["fam_key"];
famCacheFile = fSpec["cache_file"];
loopSyms = fSpec["loop_syms"];
legSyms = fSpec["leg_syms"];
propsShort = fSpec["props_short"];
repShort = fSpec["rep_short"];
numShort = fSpec["num_short"];
epsOrdAMF = Round[fSpec["eps_ord_amf"]];
amfGoal = Round[fSpec["amf_goal"]];
wp = Round[fSpec["wp"]];
targetsList = DeleteDuplicates[Map[Round, Lookup[req, "targets_override", fSpec["targets"]], {2}]];
workDir = req["work_dir"];
CreateDirectory[workDir, CreateIntermediateDirectories -> True];
CreateDirectory[DirectoryName[famCacheFile], CreateIntermediateDirectories -> True];

cached = <||>;
If[FileExistsQ[famCacheFile],
  Module[{tmp = Quiet[Check[Block[{$Context = "Global`", $ContextPath = {"System`", "Global`"}}, Get[famCacheFile]], $Failed]]},
    If[AssociationQ[tmp], cached = tmp]
  ]
];
missingTargets = Select[targetsList, !KeyExistsQ[cached, #] &];
If[Length[missingTargets] == 0,
  ws1WriteJSON[repPath, <|
    "passed" -> True,
    "cache_hit" -> True,
    "fam_key" -> famKey,
    "d0" -> d0,
    "solved_count" -> 0,
    "cache_file" -> famCacheFile,
    "elapsed_seconds" -> N[AbsoluteTime[] - wStart]
  |>];
  Exit[0]
];

amfPath = Lookup[req, "amflow_m", ""];
kiraBin = Lookup[req, "kira_bin", ""];
fermBin = Lookup[req, "fermat_bin", ""];
strictDE = Environment["HEP_STRICT_DESOLVER"];
origDE = Environment["HEP_ORIGINAL_DESOLVER"];
wkPath = Environment["HEP_WOLFRAM_KERNEL"];

If[!StringQ[amfPath] || !FileExistsQ[amfPath], failWorker["AMFlow.m missing: " <> ToString[amfPath]]];
Block[{$Context = "Global`", $ContextPath = {"System`", "Global`"}}, Get[amfPath]];
If[StringQ[strictDE] && FileExistsQ[strictDE],
  AMFlow`Private`$DESolverPath = strictDE,
  If[StringQ[origDE] && FileExistsQ[origDE],
    AMFlow`Private`$DESolverPath = origDE
  ]
];
If[StringQ[wkPath] && StringLength[wkPath] > 0, AMFlow`Private`$WolframPath = wkPath];
If[NameQ["Kira`$KiraExecutable"] && StringQ[kiraBin] && FileExistsQ[kiraBin], Kira`$KiraExecutable = kiraBin];
If[NameQ["Kira`$FermatExecutable"] && StringQ[fermBin] && FileExistsQ[fermBin], Kira`$FermatExecutable = fermBin];

Module[{optNames = First /@ Options[AMFlow`SetAMFOptions]},
  If[MemberQ[optNames, "IBP"],
    AMFlow`SetAMFOptions["IBP" -> "Kira", "DESolver" -> "CPP"],
    If[NameQ["AMFlow`SetReductionOptions"], AMFlow`SetReductionOptions["IBPReducer" -> "Kira", "BlackBoxDot" -> 1]];
    If[NameQ["AMFlow`SetReducerOptions"], AMFlow`SetReducerOptions["ReductionMode" -> "Kira"]];
    If[NameQ["AMFlow`SetReducerOptions"] && MemberQ[First /@ Options[AMFlow`SetReducerOptions], "RefineBasis"],
      AMFlow`SetReducerOptions["RefineBasis" -> False]
    ];
    AMFlow`SetAMFOptions["DESolver" -> "CPP"]
  ];
  If[MemberQ[optNames, "UseCache"], AMFlow`SetAMFOptions["UseCache" -> False]];
  If[MemberQ[optNames, "SplitTarget"], AMFlow`SetAMFOptions["SplitTarget" -> False]];
  If[MemberQ[optNames, "ChopPre"], AMFlow`SetAMFOptions["ChopPre" -> Max[75, amfGoal]]];
];

AMFlow`SetAMFOptions["D0" -> d0, "AMFMode" -> {"All"}];
workF = FileNameJoin[{workDir, "amf_run_D" <> ToString[d0] <> "_" <> StringTake[famKey, 12] <> "_" <> ToString[$ProcessID]}];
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
AMFlow`AMFlowInfo["Prescription"] = {Round[Lookup[fSpec, "prescription_sign", 1]]};

SetDirectory[workF];
sol = Block[{AMFlow`CacheDirectory, $Context = "Global`", $ContextPath = DeleteCases[$ContextPath, "LiteRed`"]},
  AMFlow`CacheDirectory[k_] := FileNameJoin[{workF, ToString[famSym] <> "_" <> ToString[k]}];
  AMFlow`SolveIntegrals[(jHead[famSym, Sequence @@ #] &) /@ missingTargets, amfGoal, epsOrdAMF]
];
SetDirectory[workDir];

If[!ListQ[sol],
  Quiet[DeleteDirectory[workF, DeleteContents -> True]];
  failWorker["AMFlow SolveIntegrals failed for D" <> ToString[d0] <> "_" <> StringTake[famKey, 12]]
];

measure = N[Normal[Series[I * Pi^((d0 - 2*Global`eps)/2), {Global`eps, 0, epsOrdAMF + 2}]], wp + 25];
newRules = Association @ Table[
  Module[{idxT = missingTargets[[k]], rawV, convV},
    rawV = (jHead[famSym, Sequence @@ idxT] /. sol) /. {
      (s_Symbol /; Context[Unevaluated[s]] =!= "System`" && MemberQ[{"eps", "\[Epsilon]"}, SymbolName[Unevaluated[s]]]) :> Global`eps
    };
    convV = Expand[N[Normal[Series[measure * rawV, {Global`eps, 0, epsOrdAMF - 1}]], wp + 15]];
    idxT -> convV
  ],
  {k, Length[missingTargets]}
];

merged = Join[cached, newRules];
If[FileExistsQ[famCacheFile],
  Module[{latest = Quiet[Check[Block[{$Context = "Global`", $ContextPath = {"System`", "Global`"}}, Get[famCacheFile]], $Failed]]},
    If[AssociationQ[latest], merged = Join[latest, newRules]]
  ]
];
Module[{tmpF = famCacheFile <> ".tmp." <> ToString[$ProcessID]},
  Block[{$NumberMarks = True}, Put[merged, tmpF]];
  Quiet[RenameFile[tmpF, famCacheFile, OverwriteTarget -> True]];
];
Quiet[DeleteDirectory[workF, DeleteContents -> True]];

ws1WriteJSON[repPath, <|
  "passed" -> True,
  "cache_hit" -> False,
  "fam_key" -> famKey,
  "d0" -> d0,
  "solved_count" -> Length[missingTargets],
  "cache_file" -> famCacheFile,
  "elapsed_seconds" -> N[AbsoluteTime[] - wStart]
|>];
Exit[0];
