#!/usr/bin/env python3
"""Submit/reconnect native ABISS contribution stages; no shell or full-production launch."""
import argparse
import json
from pathlib import Path
from hep_agent.native_abiss import (NativeAbissSpec, prepare_native_attempt,
    status_native_stage, submit_native_stage, team_gz_spec)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root",type=Path,required=True)
    parser.add_argument("--run-id",default="native-gz-101-2")
    parser.add_argument("--attempt",required=True)
    parser.add_argument("--spec",type=Path)
    parser.add_argument("--mode",choices=["existing_raw_contribution","native_selected_contribution"],default="existing_raw_contribution")
    parser.add_argument("--stage",choices=["generate","interference","dimrem","route","coefficients"],default="dimrem")
    parser.add_argument("--stage-inputs",type=Path)
    parser.add_argument("--status",action="store_true")
    args=parser.parse_args()
    if args.status:
        out=status_native_stage(args.root,args.run_id,args.attempt,args.stage)
    else:
        spec=NativeAbissSpec(**json.loads(args.spec.read_text())) if args.spec else team_gz_spec(mode=args.mode)
        prepare_native_attempt(args.root,args.run_id,args.attempt,spec)
        inputs=json.loads(args.stage_inputs.read_text()) if args.stage_inputs else None
        out=submit_native_stage(args.root,args.run_id,args.attempt,args.stage,inputs)
    print(json.dumps(out,ensure_ascii=False,indent=2))


if __name__=="__main__":
    main()
