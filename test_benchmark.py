"""Tests for benchmark diff normalization and metric calculations."""

import pytest

from scripts.evaluate_benchmark import compute_metrics
from scripts.prepare_ci_build_repair_benchmark import (
    build_normalized_bundle,
    normalize_step_name,
    parse_changed_file_patches,
    reverse_unified_patch,
)


def test_reverse_patch_swaps_hunk_ranges_and_add_delete_lines():
    patch = (
        "diff --git a/app.py b/app.py\n"
        "index abc..def 100644\n"
        "--- a/app.py\n"
        "+++ b/app.py\n"
        "@@ -1,3 +1,3 @@\n"
        " def add(a, b):\n"
        "-    return a + b + 1\n"
        "+    return a + b\n"
    )

    reversed_patch = reverse_unified_patch(patch)

    assert "@@ -1,3 +1,3 @@" in reversed_patch
    assert "+    return a + b + 1" in reversed_patch
    assert "-    return a + b" in reversed_patch
    assert "--- a/app.py" in reversed_patch
    assert "+++ b/app.py" in reversed_patch


def test_reverse_patch_swaps_different_hunk_lengths():
    patch = "@@ -10,2 +10,3 @@\n old\n+new\n old2"
    assert reverse_unified_patch(patch).splitlines()[0] == "@@ -10,3 +10,2 @@"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("check_code_quality/5_Check quality.txt", ("check_code_quality", "Check quality")),
        ("Run tests/2_pytest.txt", ("Run tests", "pytest")),
        ("Run tests", ("Failed job", "Run tests")),
    ],
)
def test_normalize_step_name(raw, expected):
    assert normalize_step_name(raw) == expected


def test_metrics_report_coverage_abstention_and_selective_accuracy():
    records = [
        {"gold_category": "application_regression", "predicted_category": "application_regression"},
        {"gold_category": "dependency_installation_failure", "predicted_category": "inconclusive"},
        {"gold_category": "workflow_regression", "predicted_category": "application_regression"},
        {"gold_category": "inconclusive", "predicted_category": "inconclusive"},
    ]

    result = compute_metrics(records)

    assert result["total_labeled"] == 4
    assert result["covered"] == 2
    assert result["abstentions"] == 2
    assert result["coverage"] == 0.5
    assert result["abstention_rate"] == 0.5
    assert result["overall_accuracy"] == 0.5
    assert result["selective_accuracy"] == 0.5
    assert result["selective_error_rate"] == 0.5
    assert result["false_positive_count"] == 1
    assert result["false_negative_count"] == 2
    assert result["per_category"]["application_regression"]["precision"] == 0.5
    assert result["per_category"]["dependency_installation_failure"]["recall"] == 0.0


def test_metrics_reject_empty_or_unknown_records():
    with pytest.raises(ValueError, match="At least one"):
        compute_metrics([])

    with pytest.raises(ValueError, match="Unknown category"):
        compute_metrics([{
            "gold_category": "unknown",
            "predicted_category": "application_regression",
        }])


def test_all_abstentions_have_zero_coverage_and_no_selective_accuracy():
    records = [
        {"gold_category": "application_regression", "predicted_category": "inconclusive"},
        {"gold_category": "inconclusive", "predicted_category": "inconclusive"},
    ]

    result = compute_metrics(records)

    assert result["coverage"] == 0
    assert result["selective_accuracy"] is None
    assert result["selective_error_rate"] is None


def test_normalized_bundle_preserves_logs_but_marks_missing_context():
    row = {
        "id": 44,
        "repo_owner": "example",
        "repo_name": "project",
        "head_branch": "main",
        "workflow_name": "Python CI",
        "workflow_path": ".github/workflows/ci.yml",
        "sha_fail": "f" * 40,
        "sha_success": "s" * 40,
        "workflow": "name: Python CI\nsteps:\n  - run: python -m pytest\n",
        "logs": [
            {
                "step_name": "Run tests/2_pytest.txt",
                "log": "E assert 6 == 5\n",
            },
        ],
        "diff": (
            "diff --git a/app.py b/app.py\n"
            "index aaa..bbb 100644\n"
            "--- a/app.py\n"
            "+++ b/app.py\n"
            "@@ -1,2 +1,2 @@\n"
            "-    return a + b + 1\n"
            "+    return a + b\n"
        ),
        "changed_files": ["app.py"],
        "commit_date": "2024-01-01T00:00:00Z",
    }

    bundle = build_normalized_bundle(row)

    assert bundle["baseline_jobs"] == []
    assert bundle["baseline_run"]["conclusion"] == "success"
    assert bundle["target_run"]["conclusion"] == "failure"
    assert bundle["benchmark_context"]["run_ids_synthetic"] is True
    assert bundle["benchmark_context"]["job_ids_synthetic"] is True
    assert bundle["workflow_config"]["changed_between_runs"] is None
    assert bundle["workflow_config"]["baseline_content"] is None
    assert bundle["target_jobs"][0]["id"].startswith("benchmark-target-44-")
    assert bundle["failed_job_logs"][0]["job_id"] == bundle["target_jobs"][0]["id"]
    assert "--- pytest ---" in bundle["failed_job_logs"][0]["content"]
    assert "E assert 6 == 5" in bundle["failed_job_logs"][0]["content"]


def test_normalized_bundle_reverses_fail_to_fix_patch_direction():
    diff = (
        "diff --git a/app.py b/app.py\n"
        "index aaa..bbb 100644\n"
        "--- a/app.py\n"
        "+++ b/app.py\n"
        "@@ -1,2 +1,2 @@\n"
        "-    return a + b + 1\n"
        "+    return a + b\n"
    )
    files = parse_changed_file_patches(diff, ["app.py"])

    assert len(files) == 1
    assert files[0]["status"] is None
    assert "+    return a + b + 1" in files[0]["patch"]
    assert "-    return a + b" in files[0]["patch"]


def test_normalized_bundle_does_not_infer_missing_baseline_job_evidence():
    bundle = build_normalized_bundle({
        "id": 7,
        "repo_owner": "example",
        "repo_name": "repo",
        "workflow_name": "CI",
        "workflow_path": ".github/workflows/ci.yml",
        "sha_fail": "a" * 40,
        "sha_success": "b" * 40,
        "logs": [{"step_name": "Test/1_run.txt", "log": "AssertionError\n"}],
        "diff": (
            "diff --git a/app.py b/app.py\n"
            "--- a/app.py\n"
            "+++ b/app.py\n"
            "@@ -1 +1 @@\n"
            "-old\n"
            "+new\n"
        ),
        "changed_files": ["app.py"],
    })

    assert bundle["baseline_jobs"] == []
    assert bundle["benchmark_context"]["baseline_job_outcomes_available"] is False
    assert "baseline job outcomes" in " ".join(bundle["warnings"]).lower()
