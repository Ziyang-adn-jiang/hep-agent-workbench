# H25: cancel one running job attempt

The CLI can now request cancellation without looking up or signalling a PID.
Run these commands in the server workspace, replacing `JOB_ID` with the exact
job ID shown by `status` or `inspect`:

```sh
cd /mnt/WG1/ziyanghuang/agent_build
.venv/bin/python -m hep_agent.cli cancel-job JOB_ID
.venv/bin/python -m hep_agent.cli job-status JOB_ID
```

`cancel_requested: true` means a durable request exists at
`jobs/JOB_ID/cancel.request.json`. It does **not** mean the command has stopped.
The owning worker checks the request before launching the command and during
its normal wait loop. It alone cleans its own process group, including children
that ignore SIGTERM. Only successful cleanup, or cancellation before launch,
produces the terminal state `CANCELLED`. A cleanup error remains `FAILED`.

The executor records cancellation as `exit_code: 130`; when a child was running,
`command_exit_code` separately records its actual exit status. A successful
`cancel-job` CLI call acknowledges the request; use the later job state to
confirm termination. Output files and logs remain available for inspection.

Repeated requests preserve the original request and completed result. Natural
completion takes precedence when the worker has already observed command exit:
a request racing with completion can legitimately leave the job `SUCCEEDED`.
An already completed job is not restarted, its result is not overwritten, and
an unknown or invalid job ID is rejected without creating a new job.

This operation cancels **one attempt**. It is not whole-run pause/resume and
does not stop other jobs or independent workflow branches. It does not promise
that a scientific command can resume from its partial files; any subsequent
attempt uses the existing explicit retry interface and that adapter's own
resume capabilities. Workers that were already running an older implementation
do not hot-reload this support, so a request alone cannot establish that an old
worker will stop.

## Actual server validation

The two new tests in `tests/test_cancel.py` passed on the server. They cover:

1. A real CLI request against a long-running command with a SIGTERM-ignoring
   child: both owned processes stop, cleanup records no live members, an unrelated
   process session remains alive, and repeated cancellation changes neither the
   request nor the completed result.
2. Cancellation after success leaves the result and execution count unchanged;
   cancellation of a persisted queued attempt prevents its command from being
   launched; unknown IDs and path traversal are rejected.

The combined H24/H25 targeted run and existing executor checks reported
`12 passed in 19.10s`. This is the test-suite duration, not a measured cancellation
latency. The preserved server evidence is
`experiments/20261030_3h/H24_H25_targeted.log`, with test artifacts under
`runtime/pytest_h24_h25_targeted` inside the authorized workspace.
