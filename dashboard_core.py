"""Pure local loading and presentation helpers for the Pipeline Replay dashboard."""

from __future__ import annotations

import json
import re
from pathlib import Path, PurePosixPath
from typing import Any, Mapping

SUPPORTED_SCHEMA_VERSION = "0.1"
MAX_UPLOAD_BYTES = 25 * 1024 * 1024
DEMO_PATH = Path(__file__).parent / "tests" / "fixtures" / "controlled_failure.json"


class EvidenceLoadError(ValueError):
    """Raised when evidence JSON cannot safely be loaded by the dashboard."""


def validate_bundle(value: Any) -> dict[str, Any]:
    """Validate the required JSON shape and return a dashboard-ready bundle."""
    if not isinstance(value, dict):
        raise EvidenceLoadError("Evidence JSON must have an object at its root.")
    version = value.get("schema_version")
    if not isinstance(version, str):
        raise EvidenceLoadError("Evidence bundle is missing a string schema_version.")
    if version != SUPPORTED_SCHEMA_VERSION:
        raise EvidenceLoadError(
            f"Unsupported evidence schema_version {version!r}; supported version is {SUPPORTED_SCHEMA_VERSION!r}."
        )
    return value


def load_json_bytes(payload: bytes, *, max_bytes: int = MAX_UPLOAD_BYTES) -> dict[str, Any]:
    """Parse and validate uploaded JSON without writing it to disk."""
    if len(payload) > max_bytes:
        raise EvidenceLoadError(
            f"Upload exceeds the {max_bytes // (1024 * 1024)} MB evidence limit."
        )
    try:
        text = payload.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise EvidenceLoadError("Upload must be valid UTF-8 encoded JSON.") from exc
    try:
        value = json.loads(text)
    except (json.JSONDecodeError, RecursionError) as exc:
        raise EvidenceLoadError("Upload does not contain valid JSON.") from exc
    return validate_bundle(value)


def load_demo_bundle(path: Path = DEMO_PATH) -> dict[str, Any]:
    """Load the checked-in controlled failure fixture from local disk."""
    try:
        return load_json_bytes(path.read_bytes())
    except OSError as exc:
        raise EvidenceLoadError(f"Could not read the controlled failure demo: {exc}") from exc


def diagnose_bundle(bundle: Mapping[str, Any]) -> dict[str, Any]:
    """Pass a validated bundle to the existing deterministic diagnosis engine."""
    from diagnosis import diagnose

    return diagnose(bundle)


def bundle_warnings(bundle: Mapping[str, Any]) -> list[str]:
    """Describe missing optional sections without treating them as empty results."""
    warnings = []
    for key, label in (
        ("target_run", "Target run metadata"),
        ("baseline_run", "Last-green run metadata"),
        ("target_jobs", "Target job data"),
        ("changed_files", "Changed-file data"),
        ("failed_job_logs", "Failed-job logs"),
    ):
        if key not in bundle:
            warnings.append(f"{label} is unavailable in this bundle.")
        elif key in {"target_run", "baseline_run"} and not isinstance(bundle[key], dict):
            warnings.append(f"{label} is unavailable in this bundle.")
        elif key not in {"target_run", "baseline_run"} and not isinstance(bundle[key], list):
            warnings.append(f"{label} is unavailable in this bundle.")
    return warnings


def prepare_jobs(bundle: Mapping[str, Any]) -> list[dict[str, Any]] | None:
    """Return target jobs with failed steps and logs matched strictly by job_id."""
    jobs = bundle.get("target_jobs")
    logs = bundle.get("failed_job_logs")
    if not isinstance(jobs, list):
        return None
    log_rows = logs if isinstance(logs, list) else []
    result = []
    for index, job in enumerate(jobs):
        if not isinstance(job, dict):
            continue
        steps = job.get("steps")
        failed_steps = [
            {"index": step_index, "step": step}
            for step_index, step in enumerate(steps)
            if isinstance(step, dict)
            and step.get("conclusion") in {"failure", "timed_out"}
        ] if isinstance(steps, list) else None
        matched_logs = [
            {"index": log_index, "log": log}
            for log_index, log in enumerate(log_rows)
            if (
                isinstance(log, dict)
                and "id" in job
                and job["id"] is not None
                and "job_id" in log
                and log["job_id"] is not None
                and log["job_id"] == job["id"]
            )
        ]
        result.append({
            "index": index,
            "job": job,
            "failed_steps": failed_steps,
            "logs": matched_logs,
        })
    return result


def match_log_sections(log_content: str, step_name: str) -> list[dict[str, Any]]:
    """Return only archive sections whose marker exactly identifies a step name."""
    lines = log_content.splitlines()

    def normalize(value: str) -> str:
        value = re.sub(r"^\d+[_ .-]*", "", value.lower())
        return re.sub(r"[^a-z0-9]+", "", value)

    expected = normalize(step_name)
    sections: list[dict[str, Any]] = []
    for start, line in enumerate(lines):
        match = re.fullmatch(r"---\s*(.*?)\s*---", line.strip())
        if not match:
            continue
        marker = PurePosixPath(match.group(1).replace("\\", "/")).name
        if marker.lower().endswith(".txt"):
            marker = marker[:-4]
        if normalize(marker) != expected:
            continue
        end = next(
            (position for position in range(start + 1, len(lines)
             ) if re.fullmatch(r"---\s*.*?\s*---", lines[position].strip())),
            len(lines),
        )
        sections.append({"marker": line, "lines": lines[start + 1:end]})
    return sections


def evidence_display(evidence: Mapping[str, Any]) -> dict[str, Any]:
    """Format engine evidence for display without changing its provenance."""
    line_start = evidence.get("line_start")
    line_end = evidence.get("line_end")
    line_label = (
        f"Line {line_start}" if line_start is not None and line_start == line_end
        else f"Lines {line_start}–{line_end}" if line_start is not None and line_end is not None
        else "Structured value"
    )
    return {
        "path": evidence.get("path"),
        "line_label": line_label,
        "excerpt": evidence.get("excerpt"),
    }
