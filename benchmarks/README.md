# Pipeline Replay benchmark pilot

This directory contains a reproducible evaluation workflow using the public BugSwarm dataset.

## Dataset and scope

BugSwarm publishes real fail/pass build pairs and metadata for Travis CI and GitHub Actions. This pilot intentionally uses only active, reproducible Python GitHub Actions fail/pass pairs. Each retained case must satisfy an additional check: the successful baseline selected by Pipeline Replay must be the exact passed build paired by BugSwarm, and the paired job IDs and failed-job log must also match.

Dataset source: https://www.bugswarm.org/releases/
Dataset release targeted by this pilot: 1.3.1.

## Ground-truth rule

BugSwarm's classification fields for code, build, and test describe what kinds of files the fixing patch changes. They are useful dataset descriptors, but they are not root-cause labels. Pipeline Replay must not be scored by treating those patch classifications as diagnosis truth.

For that reason:

- The preparation script preserves BugSwarm patch classifications and exception metadata.
- Every diagnosis label must be independently reviewed from the captured evidence before looking at Pipeline Replay's prediction.
- Use one of these labels: application_regression, dependency_installation_failure, dependency_runtime_import_failure, workflow_regression, or inconclusive.
- Use inconclusive when the available evidence does not justify one cause. Do not infer a cause solely from patch type or exception name.
- Record a short rationale in label_basis and uncertainty in annotator_notes.

For a stronger study, have two reviewers label cases independently, reconcile disagreements, and preserve the original labels.

## Setup

From the repository root, install the optional BugSwarm client:

    python -m pip install -r requirements-benchmark.txt

Set a GitHub token with Actions: read and Contents: read access to the selected public repositories:

    $env:GITHUB_TOKEN = "YOUR_TOKEN"

BugSwarm allows unauthenticated metadata API requests, but limits them to 20 requests per minute. Set BUGSWARM_API_TOKEN only if you have requested a token:

    $env:BUGSWARM_API_TOKEN = "YOUR_BUGSWARM_TOKEN"

Never put either token in a source file or commit it.

## Collect an exact-pair pilot

    python scripts/prepare_bugswarm_benchmark.py --limit 25 --seed 20261218

The script:
1. Queries BugSwarm for active, reproducible Python GitHub Actions fail/pass pairs.
2. Collects each failed workflow using the existing read-only Pipeline Replay collector.
3. Retains a case only if Pipeline Replay's selected target and last-green baseline exactly match BugSwarm's failed and passed build IDs, and the paired job IDs and failed log are present.
4. Stores bundles, manifest.json, and labels-template.csv under .benchmark/bugswarm-1.3.1/.

Cases whose baseline differs are skipped, not silently substituted. This matters because an arbitrary earlier successful run is not necessarily the benchmark's paired passing run.

All downloaded bundles stay local under .benchmark/ and are excluded from Git. Log redaction remains best-effort, so review bundle contents before sharing them.

## Annotation

Open labels-template.csv and fill in gold_category, label_confidence, and label_basis for cases that can be independently adjudicated. The labels should be based on the captured failed/passed run, source diff, job/step data, and logs—not on Pipeline Replay's prediction. Save it as labels.csv in the same directory.

Supported label_confidence values are high, medium, and low. A low-confidence or ambiguous case should generally be labeled inconclusive until adjudicated.

## Evaluate

    python scripts/evaluate_benchmark.py --manifest .benchmark/bugswarm-1.3.1/manifest.json --labels .benchmark/bugswarm-1.3.1/labels.csv

The evaluator reports:

- Coverage: fraction of labeled cases receiving a non-inconclusive diagnosis.
- Abstention rate: fraction where the engine returns inconclusive.
- Overall accuracy: exact category match over all labeled cases.
- Selective accuracy and error: exact category performance on cases where the engine made a non-inconclusive prediction.
- Per-category precision, recall, F1, and a confusion matrix.
- False-positive and false-negative counts.

No score should be published until the labels have been independently completed. Report dataset version, sample seed, candidate/collected/labeled counts, excluded cases, and annotation procedure with every result.

## Scope limitations

This is a pilot benchmark, not a claim of broad accuracy. It covers BugSwarm's Python GitHub Actions subset only. Requiring an exact matching pass/fail pair reduces sample size and may introduce selection bias; report skipped and retained counts. Results do not generalize to Travis CI, Java, other CI providers, or all failure types.

The current diagnosis engine contains narrow deterministic rules. Low coverage or a high inconclusive rate is a valid result and should be reported, not hidden. Do not compare this benchmark directly with vendor-reported percentages unless the datasets, label taxonomies, and evaluation protocols are equivalent.
