# Repository Guidelines

## Project Structure

This repository is a small Python 3.11+ experiment for diagnosing GitHub Actions failures. `app.py` contains the sample application function; `collector.py` implements the read-only evidence collector and command-line entry point. Tests live at the repository root in `test_app.py` and `test_collector.py`. Manual workflow configuration is under `.github/workflows/`. Collected JSON evidence defaults to `evidence/` and may contain sensitive log data; review it before sharing.

## Build, Test, and Development

There is no separate build step or runtime dependency for the collector. Install pytest and run the suite with:

```bash
python -m pip install pytest
python -m pytest -q
```

To collect evidence, set `GITHUB_TOKEN` (or `GH_TOKEN`) in the shell and run `python collector.py --repo OWNER/REPO --run-id RUN_ID`. Use a least-privilege token with Actions read and Contents read access. You can provide `--output PATH` to select the JSON destination.

## Coding Style

Use standard Python conventions: four spaces for indentation, descriptive `snake_case` functions and variables, and `PascalCase` classes. Add type hints to public functions and keep docstrings focused on behavior. The project has no configured formatter or linter; keep changes consistent with the existing files and avoid adding dependencies without a clear need.

## Testing Guidelines

Use pytest. Name test modules `test_*.py` and test functions `test_*`. Add focused tests for collector behavior, including missing baselines, API failures, log redaction, and size limits when changing those paths. Run `python -m pytest -q` before submitting changes.

## Commits and Pull Requests

Recent commits use short, imperative subjects (for example, `Add manual workflow...` and `Test missing baseline...`). Follow that pattern. A pull request should explain the behavior change, note relevant safety or evidence-format impacts, link related work when applicable, and include test results. Include screenshots only when a change affects a visual interface.

## Security and Configuration

Never commit tokens or place credentials in source code. The collector is intended to read GitHub data only; do not add workflow execution, reruns, comments, or repository writes without an explicit design change. Redaction is best-effort, so treat collected logs and bundles as potentially sensitive.
