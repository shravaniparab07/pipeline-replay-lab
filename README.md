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

## Local Dashboard v0.1

The optional Streamlit dashboard reviews an existing evidence bundle locally. It includes a controlled failure demo that works without a GitHub token or network access, and accepts one uploaded JSON bundle up to 25 MB. Uploaded evidence is processed in memory and is not saved by the dashboard. The dashboard does not contact GitHub or execute bundle contents.

Install the dashboard dependency and start the app from the repository root:

```powershell
python -m pip install -r requirements-dashboard.txt
python -m streamlit run dashboard.py
```

Choose **Controlled demo** in the sidebar to load `tests/fixtures/controlled_failure.json`, or choose **Upload JSON** to select a Pipeline Replay evidence bundle with supported `schema_version` `0.1`. Click **Diagnose** to run the existing deterministic diagnosis engine. Results are suspected causes based on captured evidence; the dashboard does not confirm a root cause.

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


## Validate the collector through GitHub Actions

The `Collect Pipeline Replay evidence` workflow is a manual, read-only test harness. After this pull request is merged into the repository's default branch:

1. Open the repository's **Actions** tab.
2. Select **Collect Pipeline Replay evidence**.
3. Click **Run workflow** and provide the failed run ID `47331029417`.
4. Download the `pipeline-replay-evidence-47331029417` artifact and inspect the JSON bundle.

This run ID is the controlled off-by-one failure from the lab experiment. Its expected baseline is the earlier successful run #3. The manual workflow uses a short-lived GitHub Actions token with only Actions read and Contents read permissions. GitHub requires a `workflow_dispatch` workflow file to exist on the default branch before it can be manually triggered.

## Known v0.1 limitations

- Collects only the first 100 jobs returned for a run.
- Searches up to 500 recent successful runs for a baseline.
- Includes at most 100 changed files and 200,000 characters per failed-job log.
- Redaction is best-effort and is not a substitute for preventing secrets from entering logs.
- Captures GitHub-reported metadata, workflow YAML and job logs; full runner environment capture is a later workflow-instrumentation task.
- Diagnosis remains evidence-based and deterministic; a suspected result is not a confirmed root cause.

## Safety

This is a read-only collector. It does not rerun workflows, execute repository scripts, post comments, or change repository contents. Do not run it on repositories you are not authorized to inspect.
