# Pipeline Replay: CI Builds Repair diagnostic pilot

This pilot uses the public BenchName CI Builds Repair dataset hosted on Hugging Face.

Dataset: https://huggingface.co/datasets/icmlbenchname/ci-builds-repair

The dataset card describes 68 Python GitHub Actions examples with a failing commit, a later successful-fix commit, workflow content, failed-step logs, changed files, and a fail-to-fix source diff.

## What is preserved and what is missing

The dataset preserves the failed-step logs, workflow text, commit SHAs, and source diff. It does not preserve the original GitHub Actions run IDs, complete job metadata, successful baseline job outcomes, or both workflow-file versions.

The preparation script therefore:
- Preserves the real log text, failed step labels, workflow text, commit SHAs, and source diffs.
- Reverses the fail-to-fix diff so the diagnosis engine sees the failing code relative to the successful fix.
- Uses synthetic identifiers only as internal join keys for normalized run/job objects.
- Leaves baseline_jobs empty and baseline workflow content unavailable. The diagnosis engine must not invent job-level success or workflow history that the dataset does not contain.

This is a normalized research-dataset bundle, not an original collector output. It is suitable for testing diagnosis behavior against preserved failure evidence, but it does not test real run selection or complete source-to-job provenance.

## Important temporal caveat

Each pair is a failed commit followed by a successful fix commit. Pipeline Replay's normal collector chooses an earlier last-green run. This pilot uses the paired successful fix commit as the comparison baseline and reverses the source diff.

This tests whether existing diagnosis rules can explain real failure/fix pairs. It does not evaluate whether Pipeline Replay selects the correct historical last-green run. Do not use these bundles to make claims about temporal regression detection or exact run/job collection.

## Collection

No additional Python package or GitHub token is required. Dataset rows are fetched from the Hugging Face dataset-viewer API.

From the repository root:

    python scripts/prepare_ci_build_repair_benchmark.py --limit 10 --seed 20261218

The script writes local files under .benchmark/ci-builds-repair/:
- manifest.json records sampling, normalization, and skipped cases.
- bundles/ stores normalized evidence JSON files.
- labels-template.csv is the independent annotation template.

All benchmark files are ignored by Git. Captured logs may contain sensitive data; review them before sharing.

## Independent annotation

Fill gold_category, label_confidence, and label_basis in labels-template.csv using the real logs, changed source, and workflow evidence. Do this before viewing Pipeline Replay's predictions. Do not use the dataset difficulty field as a root-cause label; it measures repair difficulty, not diagnosis class.

Allowed labels:
- application_regression
- dependency_installation_failure
- dependency_runtime_import_failure
- workflow_regression
- inconclusive

Use inconclusive whenever the available evidence does not justify one supported category. Because baseline job outcomes and baseline workflow content are unavailable, application-regression and workflow-regression rules may correctly abstain. Record this limitation in annotator_notes where relevant.

For a stronger evaluation, have two reviewers label independently and reconcile disagreements. Save the completed file as labels.csv in the same folder.

## Evaluation

    python scripts/evaluate_benchmark.py --manifest .benchmark/ci-builds-repair/manifest.json --labels .benchmark/ci-builds-repair/labels.csv

The report includes coverage, abstention rate, overall accuracy, selective accuracy/error, per-category precision/recall/F1, a confusion matrix, and false-positive/false-negative counts.

No accuracy score should be published until the labels are independently reviewed. Always report sample seed, attempted/prepared/skipped/labeled counts, the temporal caveat, the synthetic-structure caveat, and the annotation protocol.

## Limitations

This pilot covers only the 68-row Python subset. It uses normalized structure because original workflow run IDs and full job-level evidence are not preserved. It has synthetic run/job identifiers, no baseline job conclusions, and no baseline workflow content. The successful baseline is the paired post-failure fix commit, not a prior last-green run. The exact coverage will therefore be limited, and an inconclusive result is preferable to inventing missing context.

Do not compare its metrics directly to vendor-reported accuracy rates or to CiDiff's log-diffing results: those measure different tasks and use different evaluation protocols.
