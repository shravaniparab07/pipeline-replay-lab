# Pipeline Replay: CI Builds Repair diagnostic pilot

This pilot uses the public BenchName CI Builds Repair dataset hosted on Hugging Face.

Dataset: https://huggingface.co/datasets/icmlbenchname/ci-builds-repair

The dataset card describes 68 Python GitHub Actions examples with a failing commit, a later successful-fix commit, workflow content, failed-step logs, changed files, and a fail-to-fix source diff.

## Why this dataset

The preparation script verifies both commit SHAs against real GitHub Actions runs. It obtains actual run and job metadata, failed-job logs, workflow versions, and commit comparisons through Pipeline Replay's existing read-only GitHub collector. Cases that cannot be verified are counted as skipped.

The dataset is small (68 rows) and only contains Python examples. Treat it as a pilot, not a representative estimate of performance across all GitHub Actions.

## Important temporal caveat

The dataset pair is a failed commit followed by a successful fix commit. Pipeline Replay's normal collector chooses an earlier last-green run. This benchmark instead uses the paired successful fix run as the comparison baseline and reverses the fail-to-fix patch so the diagnosis engine sees the failing code relative to the successful code.

This tests whether the existing diagnosis rules can explain real failure/fix pairs. It does not evaluate whether Pipeline Replay selects the correct historical last-green run. The resulting bundles are used by the evaluator, not as historical run-selection claims in the dashboard.

Cases are retained only when the failed and successful commit SHAs map to real GitHub Actions runs with the same workflow ID, workflow name, branch, and event, and real target/baseline jobs and failed-job logs are available. Cases that do not meet these conditions are recorded as skipped.

## Collection

No additional Python package is required for the benchmark scripts. Dataset rows are fetched from the Hugging Face dataset-viewer API; workflow evidence is collected with Pipeline Replay's existing GitHub REST client.

Set a GitHub token with Actions: read and Contents: read access to the public repositories:

    $env:GITHUB_TOKEN = "YOUR_TOKEN"

Never put the token in source code or commit it.

From the repository root:

    python scripts/prepare_ci_build_repair_benchmark.py --limit 10 --seed 20261218

The script writes local files under .benchmark/ci-builds-repair/:
- manifest.json records sampling, verified pairs, and skipped cases.
- bundles/ stores the evidence JSON files.
- labels-template.csv is the independent annotation template.

All benchmark files are ignored by Git. Captured logs may contain sensitive data even after best-effort redaction; review them before sharing.

## Independent annotation

Fill gold_category, label_confidence, and label_basis in labels-template.csv using logs, changed source, workflow, and job/step evidence. Do this before viewing Pipeline Replay's predictions. Do not use the dataset difficulty field as a root-cause label; it measures repair difficulty, not diagnosis class.

Allowed labels:
- application_regression
- dependency_installation_failure
- dependency_runtime_import_failure
- workflow_regression
- inconclusive

Use inconclusive whenever the available evidence does not justify one supported category. Preserve uncertainty in annotator_notes. For a stronger evaluation, have two reviewers label independently and reconcile disagreements.

Save the completed file as labels.csv in the same folder.

## Evaluation

    python scripts/evaluate_benchmark.py --manifest .benchmark/ci-builds-repair/manifest.json --labels .benchmark/ci-builds-repair/labels.csv

The report includes coverage, abstention rate, overall accuracy, selective accuracy/error, per-category precision/recall/F1, a confusion matrix, and false-positive/false-negative counts.

No accuracy score should be published until the labels are independently reviewed. Always report sample seed, attempted/verified/skipped/labeled counts, the temporal caveat, and the annotation protocol.

## Limitations

This pilot covers only the 68-row Python subset and only cases with verifiable matching GitHub Actions runs. The exact-run filter will reduce the sample and may introduce selection bias. The successful baseline is the paired post-failure fix run, not a prior last-green run. This pilot evaluates diagnosis on verified fix pairs; it is not a test of chronological regression detection, general CI-provider coverage, or every failure category.

Do not compare its metrics directly to vendor-reported accuracy rates or to CiDiff's log-diffing results: those measure different tasks and use different evaluation protocols.
