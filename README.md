# Pipeline Replay Lab

Experimental repository for developing and validating Pipeline Replay, a GitHub Actions failure-diagnosis tool.

## Current experiment

- Run #3 is the successful baseline.
- Run #4 deliberately introduced an off-by-one regression in `app.py`.
- The regression was diagnosed manually by comparing the two runs, their job steps, logs and commit diff.
- The `feature/evidence-collector` branch contains the first read-only collector implementation.

## Evidence Collector v0.1

The collector retrieves:

1. A selected failed or timed-out GitHub Actions run.
2. The most recent earlier successful run for the same workflow, branch and event.
3. Job and step summaries for both runs.
4. Logs for failed/timed-out jobs, with best-effort secret redaction and a size limit.
5. Workflow YAML at both commit SHAs, including SHA-256 fingerprints.
6. Changed-file metadata and patches between the baseline and failed commit.

It produces a local JSON evidence bundle. It does not write to GitHub, execute workflow code, modify source files, or upload collected logs.

## Requirements

- Python 3.11+
- A GitHub token with repository **Actions: read** and **Contents: read** permissions for the target repository.
- No third-party Python dependencies for the collector itself.

For public repositories, some API endpoints may be accessible without authentication, but use a least-privilege token for consistent access and rate limits.

## Run the tests

```bash
python -m pip install pytest
python -m pytest -q
```

## Collect evidence

Set a token in your shell; do not commit it or put it in source code.

Windows PowerShell:

```powershell
$env:GITHUB_TOKEN = "YOUR_TOKEN"
python collector.py --repo shravaniparab07/pipeline-replay-lab --run-id 47331029417
```

macOS / Linux:

```bash
export GITHUB_TOKEN="YOUR_TOKEN"
python collector.py --repo shravaniparab07/pipeline-replay-lab --run-id 47331029417
```

By default, the JSON bundle is saved under `evidence/run-<id>.json`. Treat that file as potentially sensitive: logs can contain application data even after common token patterns are redacted. Review before sharing it.

## Known v0.1 limitations

- Collects only the first 100 jobs returned for a run.
- Searches up to 500 recent successful runs for a baseline.
- Includes at most 100 changed files and 200,000 characters per failed-job log.
- Redaction is best-effort and is not a substitute for preventing secrets from entering logs.
- Captures GitHub-reported metadata, workflow YAML and job logs; full runner environment capture is a later workflow-instrumentation task.
- Does not yet infer root causes. The next layer will normalize this bundle into evidence items and run deterministic diagnosis rules.

## Safety

This is a read-only collector. It does not rerun workflows, execute repository scripts, post comments, or change repository contents. Do not run it on repositories you are not authorized to inspect.
