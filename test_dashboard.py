"""Unit tests for the Streamlit-independent dashboard helpers."""

import json
from pathlib import Path

import pytest

from dashboard_core import (
    EvidenceLoadError,
    MAX_UPLOAD_BYTES,
    diagnose_bundle,
    evidence_display,
    load_demo_bundle,
    load_json_bytes,
    match_log_sections,
    prepare_jobs,
)

FIXTURE = Path(__file__).parent / "tests" / "fixtures" / "controlled_failure.json"


def test_demo_loads_and_diagnoses_application_regression():
    result = diagnose_bundle(load_demo_bundle())
    assert result["category"] == "application_regression"
    assert result["status"] == "suspected"
    assert result["supporting_evidence"]
    assert result["contradictory_evidence"] == []
    assert len(result["hypothesis_reviews"]) == 4
    assert result["confirmation"]["status"] == "not_run"


def test_valid_uploaded_json_is_loaded():
    bundle = load_json_bytes(FIXTURE.read_bytes())
    assert bundle["schema_version"] == "0.1"
    assert bundle["repository"] == "example/pipeline-replay-lab"


def test_invalid_json_is_rejected():
    with pytest.raises(EvidenceLoadError, match="valid JSON"):
        load_json_bytes(b"{invalid")


@pytest.mark.parametrize("payload", [b"[]", b"null", b'"string"', b"12"])
def test_non_object_json_is_rejected(payload):
    with pytest.raises(EvidenceLoadError, match="object at its root"):
        load_json_bytes(payload)


def test_unsupported_schema_version_is_rejected():
    with pytest.raises(EvidenceLoadError, match="Unsupported"):
        load_json_bytes(b'{"schema_version":"9.0"}')


def test_oversized_upload_is_rejected_before_json_parsing():
    with pytest.raises(EvidenceLoadError, match="25 MB"):
        load_json_bytes(b" " * (MAX_UPLOAD_BYTES + 1))


def test_missing_baseline_and_optional_metadata_are_tolerated():
    bundle = load_demo_bundle()
    bundle["baseline_run"] = None
    bundle.pop("target_run")
    result = diagnose_bundle(bundle)
    assert result["category"] == "inconclusive"
    assert result["confirmation"]["status"] == "not_run"


def test_jobs_and_logs_are_matched_by_job_id():
    bundle = load_demo_bundle()
    bundle["failed_job_logs"].insert(0, {"job_id": 999, "content": "wrong job"})
    entries = prepare_jobs(bundle)
    assert entries is not None
    assert len(entries[0]["logs"]) == 1
    assert entries[0]["logs"][0]["log"]["job_id"] == bundle["target_jobs"][0]["id"]


@pytest.mark.parametrize(
    ("job", "log"),
    [
        ({}, {}),
        ({"id": None}, {"job_id": None}),
        ({}, {"job_id": None}),
        ({"id": None}, {}),
    ],
)
def test_missing_job_or_log_ids_never_match(job, log):
    bundle = {
        "target_jobs": [job],
        "failed_job_logs": [{**log, "content": "should not match"}],
    }

    entries = prepare_jobs(bundle)

    assert entries is not None
    assert entries[0]["logs"] == []


def test_log_section_match_requires_exact_step_marker():
    content = "--- Run tests ---\nAssertionError\n--- Other ---\nnoise"
    assert match_log_sections(content, "Run tests")[0]["lines"] == ["AssertionError"]
    assert match_log_sections(content, "Run test") == []


def test_evidence_display_preserves_path_excerpt_and_line_provenance():
    item = {"path": "$.failed_job_logs[0].content", "line_start": 3, "line_end": 3, "excerpt": "AssertionError"}
    assert evidence_display(item) == {
        "path": "$.failed_job_logs[0].content",
        "line_label": "Line 3",
        "excerpt": "AssertionError",
    }
    structured = evidence_display({"path": "$.baseline_run.id", "line_start": None, "line_end": None, "excerpt": "42"})
    assert structured["line_label"] == "Structured value"
    assert structured["excerpt"] == "42"


def test_confirmation_remains_not_run():
    result = diagnose_bundle(load_demo_bundle())
    assert result["confirmation"] == {
        "status": "not_run",
        "test": "Rerun the implicated failing tests against the target commit.",
        "result": None,
    }
