"""Read actual research-loop evidence without turning job exit into physics PASS."""
from __future__ import annotations

import json
from pathlib import Path

from .paths import Workspace, identifier
from .runner import JobRunner


class Experiments:
    def __init__(self, root):
        self.workspace = Workspace(root)
        self.root = self.workspace.root
        self.runner = JobRunner(root)

    def _records(self):
        for path in sorted((self.root / 'experiments').glob('*/manifest.json')):
            record = json.loads(path.read_text())
            if record.get('id'):
                yield record

    def _record(self, experiment_id):
        identifier(experiment_id)
        for record in self._records():
            if record['id'] == experiment_id:
                return record
        raise FileNotFoundError('Unknown research experiment')

    def list(self):
        rows = []
        for record in self._records():
            row = {key: record.get(key) for key in
                   ('id', 'title', 'status', 'scope', 'point', 'updated_at', 'deadline')}
            counts = {}
            for check in record.get('checks', []):
                state = check.get('status', 'PENDING')
                counts[state] = counts.get(state, 0) + 1
            row['check_counts'] = counts
            rows.append(row)
        return {'experiments': sorted(rows, key=lambda r: r.get('updated_at') or '', reverse=True)}

    def detail(self, experiment_id):
        record = self._record(experiment_id)
        for iteration in record.get('iterations', []):
            jobs = []
            for job in iteration.get('jobs', []):
                job_id = job['job_id'] if isinstance(job, dict) else job
                try:
                    status = self.runner.status(job_id)
                    jobs.append({key: status.get(key) for key in
                                 ('job_id', 'state', 'elapsed_seconds', 'error', 'exit_code', 'cpu_ids')})
                except FileNotFoundError:
                    jobs.append({'job_id': job_id, 'state': 'NOT_FOUND'})
            iteration['jobs'] = jobs
        # Physics statuses and scientific conclusions come from reviewed evidence,
        # not from a successful shell command or the list of generated files.
        return record

    def artifact(self, experiment_id, artifact_id):
        record = self._record(experiment_id)
        identifier(artifact_id)
        item = next((x for x in record.get('artifacts', []) if x['id'] == artifact_id), None)
        if item is None:
            raise FileNotFoundError('Unknown experiment artifact')
        path = self.workspace.writable(item['path'])
        if not any(path.is_relative_to(self.root / folder) for folder in ('experiments', 'jobs', 'runs')):
            raise ValueError('Research evidence must be inside experiments/, jobs/ or runs/')
        if not path.is_file():
            raise FileNotFoundError('Evidence has not been written yet')
        limit = 1024 * 1024 if path.suffix == '.json' else 120000
        with path.open('rb') as handle:
            data = handle.read(limit + 1)
        return {'path': str(path.relative_to(self.root)), 'kind': item.get('kind', 'text'),
                'text': data[:limit].decode('utf-8', errors='replace'), 'truncated': len(data) > limit}
