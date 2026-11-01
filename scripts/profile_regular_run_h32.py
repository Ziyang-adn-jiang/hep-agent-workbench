#!/usr/bin/env python3
"""Profile eight identical official RegularRun calls without altering inputs."""

import json
import os
from pathlib import Path
import re
import resource
import shutil
import statistics
import subprocess
import time


ROOT = Path('/mnt/WG1/ziyanghuang/agent_build')
SOURCE = ROOT / 'runs/bubble_grid_20261030_a/grid/work/eps_001/m1_s1'
DESOLVER = Path('/home/ziyanghuang/ABISS/ABISS_beta-main/amflow-master-326bbb42/diffeq_solver/desolver')


def main():
    output = ROOT / 'experiments/20261030_3h/H32_profile'
    output.mkdir()
    original_yaml = (SOURCE / 'job.yaml').read_text()
    original_solution = (SOURCE / 'solution').read_bytes()
    matrix_value = next(line.split(':', 1)[1].strip() for line in original_yaml.splitlines() if line.startswith('DiffEq:'))
    matrix_source = Path(json.loads(matrix_value))
    matrix = output / 'input_de.wl'
    shutil.copyfile(matrix_source, matrix)
    settings = [line for line in original_yaml.splitlines()
                if not line.startswith(('DiffEq:', 'BoundaryValue:', 'Solution:'))]
    assert 'WorkingPre: 154' in settings and 'XOrder: 308' in settings and 'NThread: 1' in settings
    assert sorted(os.sched_getaffinity(0)) == [100]
    records = []
    for index in range(1, 9):
        trial = output / f'trial_{index:02d}'
        trial.mkdir()
        shutil.copyfile(SOURCE / 'boundary', trial / 'boundary')
        config = '\n'.join('DiffEq: ' + json.dumps(str(matrix)) if line.startswith('DiffEq:') else line
                           for line in original_yaml.splitlines()) + '\n'
        (trial / 'job.yaml').write_text(config)
        with (trial / 'stdout.log').open('w') as stdout, (trial / 'stderr.log').open('w') as stderr:
            before = resource.getrusage(resource.RUSAGE_CHILDREN)
            started = time.perf_counter()
            result = subprocess.run([str(DESOLVER), str(trial / 'job.yaml')], cwd=trial,
                                    stdout=stdout, stderr=stderr, check=False)
            wall = time.perf_counter() - started
            after = resource.getrusage(resource.RUSAGE_CHILDREN)
        log = (trial / 'stdout.log').read_text()
        regular = [float(value) / 1000 for value in re.findall(r'Takes ([\d.eE+-]+) ms on regular_run\(\)', log)]
        total = [float(value) / 1000 for value in re.findall(r'Takes ([\d.eE+-]+) ms on total\(\)', log)]
        usage = {field: getattr(after, field) - getattr(before, field)
                 for field in ['ru_utime', 'ru_stime', 'ru_nvcsw', 'ru_nivcsw',
                               'ru_inblock', 'ru_oublock', 'ru_minflt', 'ru_majflt']}
        cpu = usage['ru_utime'] + usage['ru_stime']
        record = {'trial': index, 'exit_code': result.returncode, 'wall_seconds': wall,
                  'child_cpu_seconds': cpu, 'cpu_to_wall': cpu / wall, 'rusage_delta': usage,
                  'internal_total_seconds': sum(total), 'regular_run_seconds': sum(regular),
                  'timer_records': {'total': len(total), 'regular_run': len(regular)},
                  'solution_byte_match': (trial / 'solution').is_file() and (trial / 'solution').read_bytes() == original_solution}
        records.append(record)
        (trial / 'measurement.json').write_text(json.dumps(record, indent=2) + '\n')
    metrics = ['wall_seconds', 'child_cpu_seconds', 'cpu_to_wall', 'internal_total_seconds', 'regular_run_seconds']
    steady = {metric: {'median': statistics.median(record[metric] for record in records[1:]),
                       'min': min(record[metric] for record in records[1:]),
                       'max': max(record[metric] for record in records[1:])} for metric in metrics}
    report = {'passed': all(record['exit_code'] == 0 and record['solution_byte_match']
                            and record['timer_records'] == {'total': 1, 'regular_run': 1} for record in records),
              'scope': 'Eight identical one-loop bubble mu-edge calls; timing diagnosis, not a full-grid or physics validation',
              'source_job': str(SOURCE), 'desolver': str(DESOLVER), 'cpu_affinity': sorted(os.sched_getaffinity(0)),
              'settings_unchanged': settings, 'matrix_source': str(matrix_source),
              'measurement': 'perf_counter around subprocess.run; RUSAGE_CHILDREN deltas after reaping each sole child',
              'internal_timers': 'Official high_resolution_clock wall timers, not CPU counters',
              'cache_note': 'No OS cache manipulation. First call is separated but is not claimed cold.',
              'records': records, 'first': records[0], 'trials_2_to_8': steady,
              'all_eight_solutions_byte_match': all(record['solution_byte_match'] for record in records)}
    (output / 'report.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps({'passed': report['passed'], 'report': str(output / 'report.json'), 'steady': steady}), flush=True)
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
