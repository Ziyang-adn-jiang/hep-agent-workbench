#!/usr/bin/env python3
"""Read the existing fixed-point run into local notebook build inputs.

No server writes, scientific jobs, approvals or model calls are performed.
"""
import json
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
SSH = ['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=8', '-S',
       '/tmp/box-newbc-20260910-%r@%h:%p', 'ziyanghuang@211.80.81.80', 'python3 -B -']
CODE = r'''
from pathlib import Path
import json,urllib.request
root=Path('/mnt/WG1/ziyanghuang/agent_build')
r=root/'runs/bbbar-recipe-v4-20261031-a'
base=r/'attempts/fresh_helicity/0002'
materials={}
paths=[r/name for name in ['input.json','spec.json','plan.json','scientific_scope_clarification.json']]
paths += [base/'report.json',base/'phases/ew_sectors/report.json',
          base/'phases/ew_generated/work/ew_fields.m',base/'phases/ew_generated/work/ew_feynarts.m']
paths += [p for p in (r/'code/fixtures').rglob('*') if p.suffix in ['.wls','.wl']]
paths += list((r/'code/scripts').glob('bbbar*.py'))
for p in paths:
    assert p.resolve().is_relative_to(root)
    materials[str(p.relative_to(root))]=p.read_text()
extra={'run_state':json.load(urllib.request.urlopen('http://127.0.0.1:8766/api/runs/'+r.name))}
print(json.dumps({'materials':materials,'extra':extra}))
'''


if __name__ == '__main__':
    result = subprocess.run(SSH, input=CODE, text=True, capture_output=True, check=True)
    data = json.loads(result.stdout)
    target = ROOT / 'tmp/notebook'
    target.mkdir(parents=True, exist_ok=True)
    for key, filename in [('materials', 'run_materials.json'), ('extra', 'extra_materials.json')]:
        (target / filename).write_text(json.dumps(data[key], ensure_ascii=False))
    print(f'Captured {len(data["materials"])} saved files and run state into {target}')
