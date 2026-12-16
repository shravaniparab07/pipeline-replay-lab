"""Tests for conservative, provenance-preserving regression traces."""

from dashboard_core import diagnose_bundle, load_demo_bundle
from evidence_trace import build_regression_trace


def test_trace_connects_baseline_change_matching_assertions_and_failed_run():
    bundle = load_demo_bundle()
    diagnosis = diagnose_bundle(bundle)

    trace = build_regression_trace(bundle, diagnosis)

    assert trace is not None
    assert trace["function"] == "add"
    assert trace["filename"] == "app.py"
    assert trace["delta"] == 1
    assert trace["matching_call_count"] == 2
    assert [step["title"] for step in trace["steps"]] == [
        "Comparable baseline passed",
        "Source expression changed",
        "Distinct test results match the code change",
        "The implicated test step failed",
        "The selected workflow run failed",
    ]
    assert "add(2, 3): actual 6, expected 5" in trace["steps"][2]["detail"]
    assert "add(-2, -3): actual -4, expected -5" in trace["steps"][2]["detail"]
    assert any(
        item["path"] == "$.changed_files[0].patch" and item["line_start"] == 3
        for item in trace["steps"][1]["evidence"]
    )
    assert any(
        item["path"] == "$.failed_job_logs[0].content"
        for item in trace["steps"][2]["evidence"]
    )
    assert "not proof of root cause" in trace["limitation"]


def test_trace_rejects_repeated_input_instead_of_claiming_two_independent_cases():
    bundle = load_demo_bundle()
    bundle["failed_job_logs"][0]["content"] = (
        "E       assert 6 == 5\n"
        "E        +  where 6 = add(2, 3)\n"
        "E       assert 6 == 5\n"
        "E        +  where 6 = add(2, 3)\n"
    )
    diagnosis = diagnose_bundle(bundle)

    assert diagnosis["category"] == "inconclusive"
    assert build_regression_trace(bundle, diagnosis) is None


def test_trace_requires_one_unambiguous_failed_step():
    bundle = load_demo_bundle()
    diagnosis = diagnose_bundle(bundle)
    bundle["target_jobs"][0]["steps"].append(
        {
            "number": 3,
            "name": "Publish results",
            "status": "completed",
            "conclusion": "failure",
        }
    )

    assert diagnosis["category"] == "application_regression"
    assert build_regression_trace(bundle, diagnosis) is None


def test_trace_requires_log_to_match_target_job_id():
    bundle = load_demo_bundle()
    diagnosis = diagnose_bundle(bundle)
    bundle["failed_job_logs"][0]["job_id"] = 999999

    assert diagnosis["category"] == "application_regression"
    assert build_regression_trace(bundle, diagnosis) is None


def test_trace_rejects_log_excerpt_that_no_longer_matches_raw_log():
    bundle = load_demo_bundle()
    diagnosis = diagnose_bundle(bundle)
    bundle["failed_job_logs"][0]["content"] = bundle["failed_job_logs"][0]["content"].replace(
        "assert 6 == 5", "assert 7 == 5"
    )

    assert diagnosis["category"] == "application_regression"
    assert build_regression_trace(bundle, diagnosis) is None


def test_trace_is_not_emitted_for_other_diagnosis_categories():
    bundle = load_demo_bundle()
    diagnosis = diagnose_bundle(bundle)
    diagnosis["category"] = "workflow_regression"

    assert build_regression_trace(bundle, diagnosis) is None


def test_trace_requires_comparable_baseline_and_target_metadata():
    bundle = load_demo_bundle()
    diagnosis = diagnose_bundle(bundle)
    bundle["target_run"]["event"] = "workflow_dispatch"

    assert diagnosis["category"] == "application_regression"
    assert build_regression_trace(bundle, diagnosis) is None


def test_trace_requires_exact_function_parameters_to_match_changed_expression():
    bundle = load_demo_bundle()
    diagnosis = diagnose_bundle(bundle)
    bundle["changed_files"][0]["patch"] = (
        "@@ -1,3 +1,3 @@\n"
        " def add(a: int, b: int) -> int:\n"
        "-    return a + b\n"
        "+    return x + y + 1"
    )

    assert diagnosis["category"] == "application_regression"
    assert build_regression_trace(bundle, diagnosis) is None
