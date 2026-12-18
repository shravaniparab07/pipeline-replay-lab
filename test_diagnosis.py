"""Tests for deterministic, provenance-preserving diagnosis rules."""

import copy
import json
import re
from pathlib import Path

import pytest

from diagnosis import diagnose


FIXTURE = Path(__file__).parent / "tests" / "fixtures" / "controlled_failure.json"
CAPTURED_LOG = (
    "E       assert 6 == 5\n"
    "E        +  where 6 = add(2, 3)\n"
    "test_app.py:5: AssertionError\n"
    "E       assert -4 == -5\n"
    "E        +  where -4 = add(-2, -3)\n"
    "test_app.py:9: AssertionError\n"
    "FAILED test_app.py::test_add_positive_numbers - assert 6 == 5\n"
    "FAILED test_app.py::test_add_negative_numbers - assert -4 == -5\n"
    "2 failed in 0.02s\n"
)


@pytest.fixture
def controlled_bundle():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def _workflow_case(bundle, command, log):
    bundle["workflow_config"]["changed_between_runs"] = True
    bundle["workflow_config"]["baseline_content"] = "name: Python CI\nsteps:\n  - run: python -m pytest -q\n"
    bundle["workflow_config"]["target_content"] = f"name: Python CI\nsteps:\n  - run: {command}\n"
    bundle["changed_files"] = []
    bundle["failed_job_logs"][0]["content"] = f"--- Run tests ---\n{log}"
    bundle["failed_job_logs"][0]["truncated"] = False
    bundle["target_jobs"][0]["steps"][1].update(name="Run tests", conclusion="failure")
    return bundle


def _resolve_path(bundle, path):
    current = bundle
    for key, index in re.findall(r"\.([A-Za-z_][A-Za-z0-9_]*)|\[(\d+)\]", path[1:]):
        current = current[int(index)] if index else current[key]
    return current


def _hypothesis_review(result, category):
    return next(item for item in result["hypothesis_reviews"] if item["category"] == category)


def test_actual_controlled_failure_correlates_patch_calls_values_and_baseline(controlled_bundle):
    result = diagnose(controlled_bundle)

    assert controlled_bundle["target_run"]["id"] == 47331029417
    assert controlled_bundle["baseline_run"]["id"] == 47330474818
    assert result["category"] == "application_regression"
    assert result["status"] == "suspected"
    assert result["confidence"] == "high"
    assert result["confirmation"]["status"] == "not_run"
    excerpts = {item["excerpt"] for item in result["supporting_evidence"]}
    assert " def add(a: int, b: int) -> int:" in excerpts
    assert "+    return a + b + 1" in excerpts
    assert "E       assert 6 == 5" in excerpts
    assert "E        +  where 6 = add(2, 3)" in excerpts
    assert "E       assert -4 == -5" in excerpts
    assert "E        +  where -4 = add(-2, -3)" in excerpts
    assert any(item["path"] == "$.baseline_jobs[0].conclusion" and item["excerpt"] == "success" for item in result["supporting_evidence"])
    assert all("test" not in item["excerpt"].lower() for item in result["supporting_evidence"] if item["path"].startswith("$.baseline_jobs"))
    assert result["contradictory_evidence"] == []
    install_review = _hypothesis_review(result, "dependency_installation_failure")
    assert any(
        item["path"] == "$.target_jobs[0].steps[0].conclusion"
        and item["excerpt"] == "success"
        for item in install_review["contradictory_evidence"]
    )
    assert not _hypothesis_review(result, "application_regression")["contradictory_evidence"]


def test_test_app_filename_does_not_masquerade_as_app_py(controlled_bundle):
    bundle = copy.deepcopy(controlled_bundle)
    bundle["changed_files"][0]["filename"] = "test_app.py"
    bundle["changed_files"][0]["patch"] = (
        "@@ -1,3 +1,3 @@\n def add(a: int, b: int) -> int:\n"
        "-    return a + b\n+    return a + b + 1"
    )

    assert diagnose(bundle)["category"] == "inconclusive"


def test_unrelated_source_modification_does_not_correlate(controlled_bundle):
    bundle = copy.deepcopy(controlled_bundle)
    bundle["changed_files"][0]["patch"] = (
        "@@ -1,2 +1,2 @@\n def helper(value):\n-    return value\n+    return value + 1"
    )

    assert diagnose(bundle)["category"] == "inconclusive"


def test_patch_function_context_resets_at_each_hunk(controlled_bundle):
    bundle = copy.deepcopy(controlled_bundle)
    bundle["changed_files"][0]["patch"] = (
        "@@ -1,3 +1,3 @@\n"
        " def add(a: int, b: int) -> int:\n"
        "-    return a + b\n"
        "+    return a + b + 1\n"
        "@@ -20,2 +20,3 @@\n"
        "+    return a + b + 1"
    )
    result = diagnose(bundle)

    assert result["category"] == "application_regression"
    expressions = [
        item for item in result["supporting_evidence"]
        if item["path"].endswith(".patch") and item["excerpt"] == "+    return a + b + 1"
    ]
    assert len(expressions) == 1
    assert expressions[0]["line_start"] == 4


def test_missing_baseline_prevents_application_diagnosis(controlled_bundle):
    bundle = copy.deepcopy(controlled_bundle)
    bundle["baseline_run"] = None
    bundle["baseline_jobs"] = []
    result = diagnose(bundle)

    assert result["category"] == "inconclusive"
    assert any(item["path"] == "$.baseline_run" for item in _hypothesis_review(result, "application_regression")["missing_evidence"])


@pytest.mark.parametrize(
    ("key", "baseline_value"),
    [("workflow_id", 99), ("branch", "other"), ("event", "pull_request")],
)
def test_baseline_metadata_mismatch_prevents_application_diagnosis(controlled_bundle, key, baseline_value):
    bundle = copy.deepcopy(controlled_bundle)
    bundle["baseline_run"][key] = baseline_value
    result = diagnose(bundle)

    assert result["category"] == "inconclusive"
    app_review = _hypothesis_review(result, "application_regression")
    assert any(item["path"] == f"$.baseline_run.{key}" for item in app_review["contradictory_evidence"])
    assert result["contradictory_evidence"] == []


def test_missing_baseline_comparability_metadata_prevents_application_diagnosis(controlled_bundle):
    bundle = copy.deepcopy(controlled_bundle)
    bundle["target_run"].pop("event")
    result = diagnose(bundle)

    assert result["category"] == "inconclusive"
    assert any(item["path"] == "$.target_run.event" for item in _hypothesis_review(result, "application_regression")["missing_evidence"])


def test_missing_patch_prevents_application_diagnosis(controlled_bundle):
    bundle = copy.deepcopy(controlled_bundle)
    bundle["changed_files"][0].pop("patch")
    result = diagnose(bundle)

    assert result["category"] == "inconclusive"
    assert any(".patch" in item["path"] for item in _hypothesis_review(result, "application_regression")["missing_evidence"])


def test_source_path_with_tests_segment_is_excluded(controlled_bundle):
    bundle = copy.deepcopy(controlled_bundle)
    bundle["changed_files"][0]["filename"] = "tests/app.py"

    assert diagnose(bundle)["category"] == "inconclusive"


@pytest.mark.parametrize("filename", ["docs/example.py", "documentation/example.py"])
def test_documentation_python_files_are_not_application_sources(controlled_bundle, filename):
    bundle = copy.deepcopy(controlled_bundle)
    bundle["changed_files"][0]["filename"] = filename

    assert diagnose(bundle)["category"] == "inconclusive"


def test_dependency_installation_failure_requires_failed_install_step(controlled_bundle):
    bundle = copy.deepcopy(controlled_bundle)
    bundle["failed_job_logs"][0]["content"] = "--- Install dependencies ---\nERROR: Could not find a version that satisfies the requirement sample-pkg\n"
    bundle["target_jobs"][0]["steps"][0]["conclusion"] = "failure"
    result = diagnose(bundle)

    assert result["category"] == "dependency_installation_failure"
    assert any(
        item["excerpt"].startswith("ERROR: Could not find")
        for item in result["supporting_evidence"]
    )


def test_runtime_import_failure_is_separate_and_notes_inventory_limit(controlled_bundle):
    bundle = copy.deepcopy(controlled_bundle)
    bundle["failed_job_logs"][0]["content"] = "--- Run tests ---\nModuleNotFoundError: No module named 'sample_pkg'\n"
    result = diagnose(bundle)

    assert result["category"] == "dependency_runtime_import_failure"
    assert any("inventory" in item["detail"] for item in _hypothesis_review(result, "dependency_runtime_import_failure")["missing_evidence"])


def test_dependency_signature_for_wrong_failed_step_fails_closed(controlled_bundle):
    bundle = copy.deepcopy(controlled_bundle)
    bundle["failed_job_logs"][0]["content"] = "--- Install dependencies ---\nERROR: Could not find a version that satisfies the requirement sample-pkg\n"
    bundle["target_jobs"][0]["steps"][0]["conclusion"] = "success"
    result = diagnose(bundle)

    assert result["category"] == "inconclusive"
    assert not any(item["category"] == "dependency_installation_failure" for item in result["alternative_hypotheses"])
    assert any(
        "section marker" in item["detail"]
        for item in _hypothesis_review(result, "dependency_installation_failure")["missing_evidence"]
    )


def test_dependency_signature_in_unmarked_job_log_is_not_attributed(controlled_bundle):
    bundle = copy.deepcopy(controlled_bundle)
    bundle["failed_job_logs"][0]["content"] = "ERROR: Could not find a version that satisfies the requirement sample-pkg\n"
    bundle["target_jobs"][0]["steps"][0]["conclusion"] = "failure"
    result = diagnose(bundle)

    assert result["category"] == "inconclusive"
    assert any(
        "section marker" in item["detail"]
        for item in _hypothesis_review(result, "dependency_installation_failure")["missing_evidence"]
    )


def test_invalid_workflow_correlation_does_not_classify_generic_assertion(controlled_bundle):
    bundle = _workflow_case(
        copy.deepcopy(controlled_bundle),
        "python -m pytest missing_test.py",
        "ERROR: file or directory not found: unrelated.py\n",
    )
    result = diagnose(bundle)

    assert result["category"] == "inconclusive"
    assert not any(item["category"] == "workflow_regression" for item in result["alternative_hypotheses"])


def test_unknown_workflow_change_status_is_missing_not_contradictory(controlled_bundle):
    bundle = copy.deepcopy(controlled_bundle)
    bundle["workflow_config"]["changed_between_runs"] = None
    result = diagnose(bundle)

    review = _hypothesis_review(result, "workflow_regression")
    assert any(
        item["path"] == "$.workflow_config.changed_between_runs"
        for item in review["missing_evidence"]
    )
    assert not any(
        item["path"] == "$.workflow_config.changed_between_runs"
        for item in review["contradictory_evidence"]
    )


def test_unchanged_workflow_configuration_is_contradictory_evidence(controlled_bundle):
    bundle = copy.deepcopy(controlled_bundle)
    bundle["workflow_config"]["changed_between_runs"] = False
    result = diagnose(bundle)

    review = _hypothesis_review(result, "workflow_regression")
    assert any(
        item["path"] == "$.workflow_config.changed_between_runs"
        and item["excerpt"] == "False"
        for item in review["contradictory_evidence"]
    )
    assert not any(
        item["path"] == "$.workflow_config.changed_between_runs"
        for item in review["missing_evidence"]
    )


def test_valid_workflow_command_correlation_cites_command_and_log(controlled_bundle):
    bundle = _workflow_case(
        copy.deepcopy(controlled_bundle),
        "python -m pytest missing_test.py",
        "ERROR: file or directory not found: missing_test.py\n",
    )
    result = diagnose(bundle)

    assert result["category"] == "workflow_regression"
    assert any(item["excerpt"] == "  - run: python -m pytest missing_test.py" for item in result["supporting_evidence"])
    assert any(item["excerpt"] == "ERROR: file or directory not found: missing_test.py" for item in result["supporting_evidence"])


def test_workflow_error_in_different_step_section_is_not_attributed(controlled_bundle):
    bundle = _workflow_case(
        copy.deepcopy(controlled_bundle),
        "python -m pytest missing_test.py",
        "--- Prepare workspace ---\nERROR: file or directory not found: missing_test.py\n"
        "--- Run tests ---\nAssertionError: unrelated test failure\n",
    )
    result = diagnose(bundle)

    assert result["category"] == "inconclusive"
    assert not any(item["category"] == "workflow_regression" for item in result["alternative_hypotheses"])


def test_truncated_logs_are_missing_evidence_and_never_high_confidence(controlled_bundle):
    bundle = copy.deepcopy(controlled_bundle)
    bundle["failed_job_logs"][0]["truncated"] = True
    result = diagnose(bundle)

    assert result["category"] == "inconclusive"
    assert result["confidence"] == "low"
    app_review = _hypothesis_review(result, "application_regression")
    assert any(item["path"] == "$.failed_job_logs[0].truncated" for item in app_review["missing_evidence"])
    assert not app_review["contradictory_evidence"]
    assert result["contradictory_evidence"] == []


def test_competing_hypotheses_are_inconclusive_and_keep_missing_and_contradictory_evidence(controlled_bundle):
    bundle = copy.deepcopy(controlled_bundle)
    log_content = CAPTURED_LOG + "--- Run tests ---\nModuleNotFoundError: No module named 'sample_pkg'\n"
    bundle["failed_job_logs"][0]["content"] = log_content
    bundle["workflow_config"]["changed_between_runs"] = True
    bundle["workflow_config"]["baseline_content"] = "steps:\n  - run: python -m pytest -q\n"
    bundle["workflow_config"]["target_content"] = "steps:\n  - run: python -m pytest missing_test.py\n"
    bundle["failed_job_logs"][0]["content"] += "ERROR: file or directory not found: missing_test.py\n"
    result = diagnose(bundle)

    assert result["category"] == "inconclusive"
    assert {item["category"] for item in result["alternative_hypotheses"]} == {
        "application_regression",
        "dependency_runtime_import_failure",
        "workflow_regression",
    }
    assert result["missing_evidence"][0]["path"] == "$"
    assert result["contradictory_evidence"] == []
    assert any(review["missing_evidence"] for review in result["hypothesis_reviews"])
    assert any(review["contradictory_evidence"] for review in result["hypothesis_reviews"])
    for alternative in result["alternative_hypotheses"]:
        assert "supporting_evidence" in alternative
        assert "contradictory_evidence" in alternative
        assert "missing_evidence" in alternative
    runtime_alternative = next(
        item for item in result["alternative_hypotheses"]
        if item["category"] == "dependency_runtime_import_failure"
    )
    assert any("inventory" in item["detail"] for item in runtime_alternative["missing_evidence"])


def test_logs_are_joined_to_jobs_by_job_id_not_array_position(controlled_bundle):
    bundle = copy.deepcopy(controlled_bundle)
    bundle["target_jobs"].insert(0, {"id": 9000, "name": "Other", "conclusion": "failure", "steps": []})
    bundle["failed_job_logs"][0]["job_id"] = 9000

    assert diagnose(bundle)["category"] == "inconclusive"


def test_malformed_rows_preserve_original_json_indexes_in_evidence(controlled_bundle):
    bundle = copy.deepcopy(controlled_bundle)
    bundle["changed_files"].insert(0, "malformed")
    bundle["target_jobs"].insert(0, None)
    bundle["baseline_jobs"].insert(0, [])
    bundle["failed_job_logs"].insert(0, {"job_id": "wrong", "content": 1})
    result = diagnose(bundle)

    assert result["category"] == "application_regression"
    paths = {item["path"] for item in result["supporting_evidence"]}
    assert "$.changed_files[1].patch" in paths
    assert "$.failed_job_logs[1].content" in paths
    assert "$.baseline_jobs[1].conclusion" in paths
    assert "$.target_jobs[1].steps[1].name" in paths
    for item in result["supporting_evidence"] + result["contradictory_evidence"]:
        assert _resolve_path(bundle, item["path"]) is not None


def test_multiple_changed_functions_cite_matching_definition_and_expression(controlled_bundle):
    bundle = copy.deepcopy(controlled_bundle)
    bundle["changed_files"][0]["patch"] = (
        "@@ -1,6 +1,6 @@\n"
        " def helper(a: int, b: int) -> int:\n"
        "-    return a + b\n"
        "+    return a + b + 8\n"
        " def add(a: int, b: int) -> int:\n"
        "-    return a + b\n"
        "+    return a + b + 1"
    )
    result = diagnose(bundle)

    assert result["category"] == "application_regression"
    excerpts = {item["excerpt"] for item in result["supporting_evidence"]}
    assert " def add(a: int, b: int) -> int:" in excerpts
    assert "+    return a + b + 1" in excerpts
    assert " def helper(a: int, b: int) -> int:" not in excerpts
    assert "+    return a + b + 8" not in excerpts


def test_supporting_and_contradictory_evidence_have_exact_paths_values_and_lines(controlled_bundle):
    result = diagnose(controlled_bundle)
    for evidence in result["supporting_evidence"] + result["contradictory_evidence"]:
        assert evidence["path"].startswith("$")
        value = _resolve_path(controlled_bundle, evidence["path"])
        if evidence["line_start"] is None:
            assert evidence["excerpt"] == str(value)
        else:
            assert evidence["line_start"] >= 1
            assert evidence["line_end"] == evidence["line_start"]
            assert _resolve_path(controlled_bundle, evidence["path"]).splitlines()[evidence["line_start"] - 1] == evidence["excerpt"]


def test_confirmation_always_remains_not_run(controlled_bundle):
    result = diagnose(controlled_bundle)
    assert result["confirmation"]["status"] == "not_run"
    assert result["confirmation"]["result"] is None

