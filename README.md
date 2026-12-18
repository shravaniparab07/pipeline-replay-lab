# Pipeline Replay

**Evidence-backed diagnosis hypotheses for GitHub Actions failures.**

## Problem

When a CI run fails, useful clues are spread across job and step results, logs, workflow configuration, and code changes. Bringing those clues together takes time, and a plausible explanation can be mistaken for a confirmed cause. Pipeline Replay collects a bounded evidence set and makes its deterministic analysis reviewable.

## What Pipeline Replay does

For a selected completed GitHub Actions run with a `failure` or `timed_out` conclusion, Pipeline Replay creates a local JSON evidence bundle. When available, it compares the selected run with the latest earlier successful run for the same workflow, branch, and event. Its deterministic rules produce a suspected category, confidence, evidence provenance, alternative hypotheses, and a suggested confirmation step. The optional Streamlit dashboard presents the bundle and diagnosis locally. Diagnoses are hypotheses and do not confirm root cause.

## Key features

- **GitHub Actions evidence collection:** Run metadata, job and step summaries, failed-job logs, workflow YAML, and changed-file metadata and patches.
- **Successful and selected failed-run comparison:** Selects an earlier successful run matching workflow, branch, and event when available.
- **Deterministic diagnosis engine:** Rules cover application regressions, dependency installation failures, dependency runtime import failures, and workflow regressions; otherwise the result is inconclusive.
- **Evidence provenance and confidence:** Reports JSON paths, log or configuration excerpts, hypothesis-scoped supporting, contradictory, and missing evidence, alternatives, and high, medium, or low confidence. Top-level evidence counts apply only to the selected hypothesis; competing and unselected rules retain separate reviews.
- **Regression evidence chain:** For a supported arithmetic application-regression pattern, links the exact changed source expression to two distinct matching assertion/call pairs, the unique failed test step, job, and selected failed run. Every stage retains its source path and line reference; ambiguous chains are withheld.
- **Local Streamlit dashboard:** Reviews the controlled demo fixture or one uploaded evidence JSON bundle.

## Architecture and workflow

```mermaid
flowchart LR
    A[GitHub Actions run] -->|GitHub REST API, read-only| B[collector.py]
    B --> C[Local JSON evidence bundle]
    D[Controlled demo fixture] --> E[dashboard.py]
    C --> E
    E --> F[dashboard_core.py<br/>local loading and presentation]
    F --> G[diagnosis.py<br/>deterministic rules]
    G --> I[evidence_trace.py<br/>strict regression correlation]
    G --> H[Suspected category, confidence,<br/>evidence and confirmation guidance]
    I --> H
```

## Technology stack

- Python 3.11 or newer
- Python standard library for collection and diagnosis
- GitHub REST API for Actions and repository evidence
- Streamlit for the optional local dashboard
- pytest for tests

## Installation and prerequisites

Clone the repository and run commands from its root. The collector and diagnosis engine have no third-party runtime dependencies. Install pytest to run the test suite:

```bash
python -m pip install pytest
```

The dashboard dependency is declared in `requirements-dashboard.txt` and installed in the dashboard section below. Evidence collection requires a GitHub token with **Actions: read** and **Contents: read** access to the target repository. The collector reads `GITHUB_TOKEN` or `GH_TOKEN`; keep credentials in the shell environment and out of source code.

## Evidence collector usage

Use a token for a repository you are authorized to inspect. Replace `OWNER/REPO` and `RUN_ID` with the target repository and a completed failed or timed-out run.

**Windows PowerShell**

```powershell
$env:GITHUB_TOKEN = "YOUR_TOKEN"
python collector.py --repo OWNER/REPO --run-id RUN_ID
```

**macOS / Linux**

```bash
export GITHUB_TOKEN="YOUR_TOKEN"
python collector.py --repo OWNER/REPO --run-id RUN_ID
```

`GH_TOKEN` may be used instead of `GITHUB_TOKEN`. `--output PATH` selects a different output destination; by default the bundle is written to `evidence/run-<id>.json`. The CLI also accepts `GITHUB_REPOSITORY` and `GITHUB_RUN_ID` as defaults for `--repo` and `--run-id`.

## Dashboard startup and demo

From the repository root, install the dashboard dependency and start Streamlit:

```bash
python -m pip install -r requirements-dashboard.txt
python -m streamlit run dashboard.py
```

Choose **Controlled demo** to load `tests/fixtures/controlled_failure.json`; it works without a GitHub token or network access. Choose **Upload JSON** to load one evidence bundle with `schema_version` `0.1` (maximum 25 MB), then select **Diagnose**. Uploaded JSON is processed in memory and is not saved by the dashboard.

## Dashboard screenshots

### Real evidence overview

![Run comparison, repository metadata, and uploaded evidence](docs/screenshots/real-evidence-overview.jpg)

*An overview of the run comparison, repository metadata, and uploaded evidence.*

### Diagnosis and evidence

![Suspected application regression, confidence, and supporting evidence](docs/screenshots/diagnosis-evidence.png)

*The suspected application regression alongside its confidence and supporting evidence.*

## Running tests

From the repository root, run:

```bash
python -m pytest -q
```

## Security and privacy

- The collector uses read-only GitHub API operations. It does not rerun workflows, execute repository code, modify repository or source files, post comments, or write changes to GitHub. It does write the collected JSON evidence bundle locally to the configured output path.
- Use a least-privilege token and never commit credentials or put them in source code.
- Log redaction is best-effort, not a guarantee. Treat evidence bundles as potentially sensitive and review them before sharing.
- The local dashboard does not contact GitHub or execute uploaded bundle contents. Uploaded evidence is processed in memory, not saved by the dashboard.
- Collect evidence only from repositories you are authorized to inspect.

## Benchmark pilot

A BugSwarm-based pilot is documented in [benchmarks/README.md](benchmarks/README.md). It restricts the sample to active, reproducible Python GitHub Actions fail/pass pairs and retains only cases whose BugSwarm passed run exactly matches the collector's selected baseline. BugSwarm patch classifications are not treated as root-cause labels; diagnosis accuracy requires independent annotations. Downloaded bundles and reports remain local under .benchmark/.

## Known v0.1 limitations

- Evidence collection supports GitHub Actions only; this is not a general CI/CD platform integration.
- The collector includes up to the first 100 jobs returned for a run and searches up to five pages (at most 500 runs) for an earlier successful baseline.
- It includes at most 100 changed files and 200,000 characters per failed-job log; longer logs are truncated.
- A matching baseline may not be found. API failures and unavailable metadata can leave bundle sections incomplete; collection warnings are recorded.
- Collected data includes GitHub-reported metadata, workflow YAML, job and step summaries, and failed-job logs. It does not capture the full runner environment or installed dependency inventory.
- Diagnosis rules cover limited evidence patterns. Results can be inconclusive; confidence reflects captured evidence, and confirmation remains unrun.
- The regression evidence chain is limited to parseable two-argument arithmetic source changes with two distinct matching assertion/call pairs, a unique failed test step, matched job IDs, and a comparable successful baseline. It is an evidence correlation, not causal proof; it is withheld when any link is missing or ambiguous.
- The dashboard supports evidence schema version `0.1` and one uploaded JSON bundle at a time, up to 25 MB.