(* Runtime-only backend guard. The upstream numerical algorithms are unchanged. *)
If[ExpandFileName[$UserBaseDirectory] =!= ExpandFileName[Environment["WOLFRAM_USERBASE"]],
  Print["HEP_USERBASE_FAILED: child kernel did not inherit its job-local user base."]; Exit[96]];
Get[Environment["HEP_ORIGINAL_DESOLVER"]];
DESolver`Private`LoadLink[] := Module[{link, evidencePath, evidence},
  link = Quiet[Check[
    TimeConstrained[Install[LinkLaunch[Environment["HEP_ORIGINAL_CPP_LINK"],
      LinkProtocol -> "TCPIP"]], 20, $Failed],
    $Failed]];
  If[Head[link] =!= LinkObject,
    Print["HEP_CPP_LINK_FAILED: refusing a Mathematica-backend fallback."]; Exit[97]];
  DESolver`Private`DESolverLink[$KernelID] = link;
  evidencePath = FileNameJoin[{Environment["HEP_CPP_EVIDENCE_DIR"],
    "cpp_" <> ToString[$ProcessID] <> ".json"}];
  evidence = <|"backend" -> "CPP", "link_is_object" -> True, "link_protocol" -> "TCPIP",
    "process_id" -> $ProcessID, "link_executable" -> Environment["HEP_ORIGINAL_CPP_LINK"],
    "user_base_directory" -> $UserBaseDirectory,
    "upstream_interface" -> Environment["HEP_ORIGINAL_DESOLVER"]|>;
  Export[evidencePath, evidence, "RawJSON"];
  Print["HEP_CPP_LINK_CONFIRMED pid=", $ProcessID];
];
