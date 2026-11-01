#!/usr/bin/env python3
"""Recreate the isolated environment on the designated server, without sudo.

Run after source deployment. This installs dependencies and copies vendors; it
does not run calculations. Existing vendor trees are retained, not replaced.
"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path('/mnt/WG1/ziyanghuang/agent_build')


def main():
    if Path(__file__).resolve().parents[1] != ROOT or ROOT.resolve() != ROOT:
        raise SystemExit('Run this only from the designated server workspace')
    sys.path.insert(0, str(ROOT / 'src'))
    from hep_agent.paths import Workspace
    workspace = Workspace(ROOT)
    env = workspace.environment()
    evidence = workspace.directory('evidence')
    venv = ROOT / '.venv'
    with (evidence / 'bootstrap.log').open('a') as log:
        def execute(argv):
            log.write(json.dumps(argv) + '\n'); log.flush()
            subprocess.run(argv, cwd=ROOT, env=env, stdout=log,
                           stderr=subprocess.STDOUT, check=True)
        if not (venv / 'bin/python').exists():
            execute([sys.executable, '-m', 'venv', '--without-pip', str(venv)])
        # System pip can provision a venv even when ensurepip is unavailable.
        execute([sys.executable, '-m', 'pip', '--python', str(venv / 'bin/python'),
                 'install', 'pip', 'setuptools', 'wheel'])
        frozen = evidence / 'requirements.freeze.txt'
        if frozen.exists():
            execute([str(venv / 'bin/python'), '-m', 'pip', 'install', '-r', str(frozen)])
        execute([str(venv / 'bin/python'), '-m', 'pip', 'install',
                 '--no-build-isolation', '-e', '.[test]'])

    vendor = workspace.directory('vendor')
    sources = {
        'Abiss': '/home/ziyanghuang/ABISS/Abiss-main',
        'FeynArts-3.12': '/home/ziyanghuang/ABISS/ABISS_beta-main/FeynArts-3.12',
        'FormCalc-9.10': '/home/lixinchen/WG1/ABISS_run/Abiss-main/FormCalc-9.10',
    }
    for name, source in sources.items():
        dest = workspace.writable(vendor / name)
        if not dest.exists():
            shutil.copytree(source, dest, symlinks=True,
                            ignore=shutil.ignore_patterns('example', 'examples', 'manual', '.git', '__pycache__'))
    # Only repair the copied links. ABISS recreates them within its vendor tree.
    for name in ['SMbgf_VampireSquid.mod', 'Lorentzbgf_VampireSquid.gen']:
        link = vendor / 'FeynArts-3.12/Models' / name
        if link.is_symlink() and not link.exists():
            link.unlink()
    config = workspace.writable(vendor / 'Abiss/config.m')
    text = config.read_text()
    text = text.replace('/home/ziyanghuang/ABISS/ABISS_beta-main/FeynArts-3.12/',
                        str(vendor / 'FeynArts-3.12') + '/')
    text = text.replace('/home/lixinchen/WG1/ABISS_run/Abiss-main/FormCalc-9.10/',
                        str(vendor / 'FormCalc-9.10') + '/')
    config.write_text(text)
    formcalc = workspace.writable(vendor / 'FormCalc-9.10/FormCalc.m')
    text = formcalc.read_text()
    text = text.replace('$ReadFormHandle = Install[$ReadForm],',
                        '$ReadFormHandle = Install[LinkLaunch[$ReadForm, LinkProtocol -> "TCPIP"]],')
    formcalc.write_text(text)
    (evidence / 'vendor_sources.json').write_text(json.dumps(sources, indent=2) + '\n')
    print('Bootstrap complete. Use .venv/bin/python -m hep_agent.cli doctor next.')


if __name__ == '__main__':
    main()
