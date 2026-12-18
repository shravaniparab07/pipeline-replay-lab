"""Tests for the public benchmark evaluation helpers."""

import pytest

from scripts.evaluate_benchmark import compute_metrics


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
