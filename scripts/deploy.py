#!/usr/bin/env python3
"""Workstation-only deployment: write code only under the authorized server root."""
import argparse
import base64
import json
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
REMOTE = "/mnt/WG1/ziyanghuang/agent_build"
SSH = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", "-S",
       "/tmp/box-newbc-20260910-%r@%h:%p", "ziyanghuang@211.80.81.80", "python3 -B -"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--only', nargs='+', help='Deploy only these ready project-relative files')
    args = parser.parse_args()
    files = {}
    for folder in ["src", "tests", "docs", "config", "fixtures", "scripts"]:
        for path in (ROOT / folder).rglob("*"):
            if (path.is_file() and "__pycache__" not in path.parts and path.suffix != ".pyc"
                    and path.name != "model.env" and not path.name.startswith(".env")):
                files[str(path.relative_to(ROOT))] = base64.b64encode(path.read_bytes()).decode()
    for name in ["pyproject.toml", "README.md", "AGENTS.md", ".gitignore"]:
        if (ROOT / name).exists():
            files[name] = base64.b64encode((ROOT / name).read_bytes()).decode()
    # Ship the frontend sources and build, not the workstation's npm installation.
    web = ROOT / "web"
    if web.is_dir():
        web_files = [path for path in web.iterdir() if path.is_file()]
        for name in ["src", "public", "dist"]:
            web_files.extend(path for path in (web / name).rglob("*") if path.is_file())
        for path in web_files:
            if not path.name.startswith(".env") and path.name != ".DS_Store":
                files[str(path.relative_to(ROOT))] = base64.b64encode(path.read_bytes()).decode()
    if args.only:
        missing = set(args.only) - files.keys()
        if missing:
            raise SystemExit(f'Files are missing or excluded from deployment: {sorted(missing)}')
        files = {name: files[name] for name in args.only}
    payload = base64.b64encode(json.dumps(files).encode()).decode()
    code = '''from pathlib import Path
import base64,json
root=Path("/mnt/WG1/ziyanghuang/agent_build")
assert root.resolve()==root and root.is_dir()
files=json.loads(base64.b64decode(PAYLOAD))
for rel,data in files.items():
 p=(root/rel).resolve()
 assert p.is_relative_to(root) and not p.is_dir()
 p.parent.mkdir(parents=True,exist_ok=True)
 p.write_bytes(base64.b64decode(data))
print(json.dumps({"deployed_files":len(files),"root":str(root)}))
'''.replace("PAYLOAD", repr(payload))
    result = subprocess.run(SSH, input=code, text=True)
    raise SystemExit(result.returncode)


if __name__ == "__main__":
    main()
