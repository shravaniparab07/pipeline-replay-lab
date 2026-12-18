"""Pure, deterministic diagnosis rules for collector evidence bundles."""

from __future__ import annotations

import re
import shlex
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Any, Literal, Mapping, Sequence

Category = Literal[
    "application_regression",
    "dependency_installation_failure",
    "dependency_runtime_import_failure",
    "workflow_regression",
    "inconclusive",
]
Confidence = Literal["high", "medium", "low"]


@dataclass(frozen=True)
class Evidence:
    path: str
    line_start: int | None
    line_end: int | None
    excerpt: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "line_start": self.line_start,
            "line_end": self.line_end,
            "excerpt": self.excerpt,
        }


@dataclass
class Hypothesis:
    category: Category
    support: list[Evidence] = field(default_factory=list)
    contradictions: list[Evidence] = field(default_factory=list)
    missing: list[dict[str, str]] = field(default_factory=list)
    gate_met: bool = False
    strong: bool = False
    confirmation_test: str = ""


@dataclass(frozen=True)
class AssertionCall:
    actual: int
    expected: int
    function: str
    arguments: tuple[int, ...]
    assertion: Evidence
    call_line: Evidence


def _value(path: str, value: Any) -> Evidence:
    return Evidence(path, None, None, str(value))


def _field_evidence(row: Mapping[str, Any], path: str, key: str) -> Evidence | None:
    return _value(path, row[key]) if key in row else None


def _text_lines(path: str, text: str) -> list[Evidence]:
    return [Evidence(path, number, number, line) for number, line in enumerate(text.splitlines(), 1)]


def _missing(path: str, detail: str) -> dict[str, str]:
    return {"path": path, "detail": detail}


def _indexed_rows(bundle: Mapping[str, Any], key: str) -> list[tuple[int, Mapping[str, Any]]]:
    value = bundle.get(key)
    return [(index, row) for index, row in enumerate(value) if isinstance(row, dict)] if isinstance(value, list) else []


def _rows(bundle: Mapping[str, Any], key: str) -> list[Mapping[str, Any]]:
    return [row for _, row in _indexed_rows(bundle, key)]


def _jobs_by_id(bundle: Mapping[str, Any], key: str) -> dict[Any, Mapping[str, Any]]:
    return {job["id"]: job for job in _rows(bundle, key) if job.get("id") is not None}


def _failed_logs(
    bundle: Mapping[str, Any],
) -> list[tuple[Mapping[str, Any], Mapping[str, Any], list[Evidence], int]]:
    jobs = _jobs_by_id(bundle, "target_jobs")
    result = []
    for index, log in _indexed_rows(bundle, "failed_job_logs"):
        job = jobs.get(log.get("job_id"))
        content = log.get("content")
        if job is not None and isinstance(content, str):
            result.append((job, log, _text_lines(f"$.failed_job_logs[{index}].content", content), index))
    return result


def _find(lines: Sequence[Evidence], pattern: str) -> list[Evidence]:
    regex = re.compile(pattern, re.IGNORECASE)
    return [line for line in lines if regex.search(line.excerpt)]


def _step_section(lines: Sequence[Evidence], step_name: str) -> tuple[Evidence, list[Evidence]] | None:
    """Return a collector archive section only when its marker names the step exactly."""
    normalize = lambda value: re.sub(r"[^a-z0-9]+", "", re.sub(r"^\d+[_ .-]*", "", value.lower()))
    expected = normalize(step_name)
    for index, line in enumerate(lines):
        match = re.fullmatch(r"---\s*(.*?)\s*---", line.excerpt.strip())
        if not match:
            continue
        marker_name = PurePosixPath(match.group(1).replace("\\", "/")).name
        if marker_name.lower().endswith(".txt"):
            marker_name = marker_name[:-4]
        if normalize(marker_name) != expected:
            continue
        end = next(
            (position for position in range(index + 1, len(lines)) if re.fullmatch(r"---\s*.*?\s*---", lines[position].excerpt.strip())),
            len(lines),
        )
        return line, list(lines[index + 1 : end])
    return None


def _step_evidence(
    bundle: Mapping[str, Any], job: Mapping[str, Any], *, failed_only: bool = True
) -> list[Evidence]:
    job_index = next(
        (i for i, row in _indexed_rows(bundle, "target_jobs") if row.get("id") == job.get("id")),
        None,
    )
    if job_index is None or not isinstance(job.get("steps"), list):
        return []
    found: list[Evidence] = []
    for step_index, step in enumerate(job["steps"]):
        if not isinstance(step, dict):
            continue
        if failed_only and step.get("conclusion") not in {"failure", "timed_out"}:
            continue
        prefix = f"$.target_jobs[{job_index}].steps[{step_index}]"
        found.extend(
            evidence
            for key in ("name", "conclusion")
            if (evidence := _field_evidence(step, f"{prefix}.{key}", key)) is not None
        )
    return found


def _parse_added_functions(patch: str, path: str) -> list[tuple[str, tuple[str, str], int, Evidence, Evidence]]:
    """Find changed two-argument return expressions and cite their own function lines."""
    current_function: str | None = None
    parameters: tuple[str, str] | None = None
    definition_evidence: Evidence | None = None
    results: list[tuple[str, tuple[str, str], int, Evidence, Evidence]] = []
    for line_number, line in enumerate(patch.splitlines(), 1):
        if line.startswith("@@"):
            current_function = None
            parameters = None
            definition_evidence = None
            continue
        marker = line[:1]
        code = line[1:] if marker in {"+", " ", "-"} else line
        if marker == "-":
            continue
        parameter = r"([A-Za-z_]\w*)(?:\s*:\s*[^,)=]+)?"
        definition = re.search(rf"\bdef\s+([A-Za-z_]\w*)\s*\(\s*{parameter}\s*,\s*{parameter}\s*\)", code)
        if definition:
            current_function = definition.group(1)
            parameters = (definition.group(2), definition.group(3))
            definition_evidence = Evidence(path, line_number, line_number, line)
            continue
        if marker != "+" or not current_function or not parameters or definition_evidence is None:
            continue
        first, second = map(re.escape, parameters)
        expression = re.search(
            rf"\breturn\s+{first}\s*\+\s*{second}\s*([+-])\s*(\d+)\b", code
        )
        if expression:
            delta = int(expression.group(2)) * (1 if expression.group(1) == "+" else -1)
            results.append(
                (
                    current_function,
                    parameters,
                    delta,
                    definition_evidence,
                    Evidence(path, line_number, line_number, line),
                )
            )
    return results


def _parse_assertion_calls(lines: Sequence[Evidence]) -> list[AssertionCall]:
    calls: list[AssertionCall] = []
    for index, line in enumerate(lines):
        assertion = re.search(r"\bassert\s+(-?\d+)\s*==\s*(-?\d+)\b", line.excerpt)
        if not assertion:
            continue
        for call_line in lines[index + 1 : index + 4]:
            call = re.search(
                r"\bwhere\s+-?\d+\s*=\s*([A-Za-z_]\w*)\((\s*-?\d+\s*,\s*-?\d+\s*)\)",
                call_line.excerpt,
            )
            if not call:
                continue
            args = tuple(int(part.strip()) for part in call.group(2).split(","))
            calls.append(
                AssertionCall(
                    actual=int(assertion.group(1)),
                    expected=int(assertion.group(2)),
                    function=call.group(1),
                    arguments=args,
                    assertion=line,
                    call_line=call_line,
                )
            )
            break
    return calls


def _application_rule(
    bundle: Mapping[str, Any], logs: list[tuple[Mapping[str, Any], Mapping[str, Any], list[Evidence], int]]
) -> Hypothesis:
    h = Hypothesis(
        "application_regression",
        confirmation_test="Rerun the implicated failing tests against the target commit.",
    )
    baseline = bundle.get("baseline_run")
    target = bundle.get("target_run")
    baseline_valid = isinstance(baseline, dict) and baseline.get("conclusion") == "success"
    if not baseline_valid:
        h.missing.append(_missing("$.baseline_run", "A successful comparable baseline run is required."))
    metadata_match = isinstance(target, dict) and isinstance(baseline, dict)
    for key in ("workflow_id", "branch", "event"):
        target_path = f"$.target_run.{key}"
        baseline_path = f"$.baseline_run.{key}"
        target_value = target.get(key) if isinstance(target, dict) else None
        baseline_value = baseline.get(key) if isinstance(baseline, dict) else None
        if target_value is None or baseline_value is None:
            metadata_match = False
            missing_path = target_path if target_value is None else baseline_path
            h.missing.append(_missing(missing_path, f"Both runs require {key} metadata for baseline comparability."))
        elif target_value != baseline_value:
            metadata_match = False
            h.contradictions.extend(
                [_value(target_path, target_value), _value(baseline_path, baseline_value)]
            )
    if isinstance(baseline, dict) and baseline_valid:
        evidence = _field_evidence(baseline, "$.baseline_run.id", "id")
        if evidence is not None:
            h.support.append(evidence)

    candidates: list[tuple[str, tuple[str, str], int, Evidence, Evidence]] = []
    for file_index, changed_file in _indexed_rows(bundle, "changed_files"):
        filename = changed_file.get("filename")
        patch = changed_file.get("patch")
        normalized_path = filename.replace("\\", "/") if isinstance(filename, str) else ""
        path_parts = [part for part in normalized_path.split("/") if part]
        basename = path_parts[-1] if path_parts else ""
        if (
            not isinstance(filename, str)
            or basename.lower().startswith("test_")
            or any(part.lower() == "tests" for part in path_parts)
            or any(part.lower() in {"docs", "documentation"} for part in path_parts)
            or not re.search(r"\.(py|js|ts|java|go|rs|cs|rb|php)$", filename, re.I)
        ):
            continue
        patch_path = f"$.changed_files[{file_index}].patch"
        if not isinstance(patch, str) or not patch:
            h.missing.append(_missing(patch_path, "Changed source file has no captured patch."))
            continue
        candidates.extend(_parse_added_functions(patch, patch_path))
    if not candidates:
        if not any(".patch" in item["path"] for item in h.missing):
            h.missing.append(_missing("$.changed_files", "No changed patch with a parseable function expression was found."))

    baseline_jobs = _jobs_by_id(bundle, "baseline_jobs")
    matched_case_count = 0
    baseline_job_found = False
    for job, log, lines, _log_index in logs:
        if log.get("truncated") is True:
            h.missing.append(_missing(f"$.failed_job_logs[{_log_index}].truncated", "Value is true; relevant captured log may be incomplete."))
            continue
        calls = _parse_assertion_calls(lines)
        for function, parameters, delta, definition, expression in candidates:
            relevant = [call for call in calls if call.function == function and len(call.arguments) == 2]
            matching = [
                call
                for call in relevant
                if call.expected == sum(call.arguments)
                and call.actual == call.expected + delta
            ]
            # Require two distinct inputs, both matching the changed expression's effect.
            if len({call.arguments for call in matching}) < 2:
                continue
            baseline_job = next(
                (
                    row for row in baseline_jobs.values()
                    if row.get("name") == job.get("name") and row.get("conclusion") == "success"
                ),
                None,
            )
            if baseline_job is None:
                h.missing.append(_missing("$.baseline_jobs", "No successful baseline job with the same job name was found."))
                continue
            baseline_job_index = next(
                (i for i, row in _indexed_rows(bundle, "baseline_jobs") if row.get("id") == baseline_job.get("id")),
                None,
            )
            target_job_index = next(
                (i for i, row in _indexed_rows(bundle, "target_jobs") if row.get("id") == job.get("id")),
                None,
            )
            if baseline_job_index is None or target_job_index is None:
                continue
            h.support.extend([definition, expression])
            for row, path, key in (
                (baseline_job, f"$.baseline_jobs[{baseline_job_index}].conclusion", "conclusion"),
                (job, f"$.target_jobs[{target_job_index}].name", "name"),
            ):
                evidence = _field_evidence(row, path, key)
                if evidence is not None:
                    h.support.append(evidence)
            for call in matching:
                h.support.extend([call.assertion, call.call_line])
            h.support.extend(_step_evidence(bundle, job))
            matched_case_count = max(matched_case_count, len({call.arguments for call in matching}))
            baseline_job_found = True
    if matched_case_count < 2:
        h.missing.append(_missing("$.failed_job_logs", "Could not correlate two distinct function calls, their expected/actual values, and the changed expression."))
    h.gate_met = matched_case_count >= 2 and baseline_job_found and baseline_valid and metadata_match
    h.strong = h.gate_met and not any("truncated" in item["path"] for item in h.missing)
    return h


def _dependency_rule(
    bundle: Mapping[str, Any],
    logs: list[tuple[Mapping[str, Any], Mapping[str, Any], list[Evidence], int]],
    *,
    install: bool,
) -> Hypothesis:
    category: Category = "dependency_installation_failure" if install else "dependency_runtime_import_failure"
    confirmation = (
        "Repeat the failed dependency installation command in the same workflow environment."
        if install
        else "Rerun the failed command in the workflow environment and inspect its import error."
    )
    h = Hypothesis(category, confirmation_test=confirmation)
    pattern = (
        r"no matching distribution|could not find a version|resolution impossible|dependency resolution|conflicting dependencies|failed to install"
        if install
        else r"ModuleNotFoundError|ImportError:|cannot import name"
    )
    step_terms = ("install", "resolve", "depend") if install else ("test", "run", "application")
    if install:
        for job_index, job in _indexed_rows(bundle, "target_jobs"):
            steps = job.get("steps") if isinstance(job.get("steps"), list) else []
            for step_index, step in enumerate(steps):
                if (
                    isinstance(step, dict)
                    and step.get("conclusion") == "success"
                    and "install" in str(step.get("name", "")).lower()
                ):
                    prefix = f"$.target_jobs[{job_index}].steps[{step_index}]"
                    h.contradictions.extend(
                        evidence
                        for key in ("name", "conclusion")
                        if (evidence := _field_evidence(step, f"{prefix}.{key}", key)) is not None
                    )
    for job, log, lines, log_index in logs:
        signature_lines = _find(lines, pattern)
        if not signature_lines:
            continue
        if log.get("truncated") is True:
            h.missing.append(_missing(f"$.failed_job_logs[{log_index}].truncated", "Value is true; dependency signature context is limited."))
            continue
        steps = job.get("steps") if isinstance(job.get("steps"), list) else []
        target_index = next((i for i, row in _indexed_rows(bundle, "target_jobs") if row.get("id") == job.get("id")), None)
        candidate_steps = [
            (i, step) for i, step in enumerate(steps)
            if isinstance(step, dict)
            and step.get("conclusion") in {"failure", "timed_out"}
            and any(term in str(step.get("name", "")).lower() for term in step_terms)
        ]
        identified_steps = [
            (i, step, section)
            for i, step in candidate_steps
            if isinstance(step.get("name"), str)
            and (section := _step_section(lines, step["name"])) is not None
            and _find(section[1], pattern)
        ]
        if target_index is None or not identified_steps:
            step_path = f"$.target_jobs[{target_index}].steps" if target_index is not None else "$.target_jobs"
            h.missing.append(_missing(step_path, "No exact collector log section marker associates the dependency signature with a failed step."))
            continue
        for step_index, step, (section_marker, section_lines) in identified_steps:
            prefix = f"$.target_jobs[{target_index}].steps[{step_index}]"
            h.support.append(section_marker)
            h.support.extend(_find(section_lines, pattern))
            h.support.extend(
                evidence
                for key in ("name", "conclusion")
                if (evidence := _field_evidence(step, f"{prefix}.{key}", key)) is not None
            )
        h.gate_met = True
        h.strong = True
    if not h.gate_met:
        h.missing.append(_missing("$.failed_job_logs", "No untruncated direct signature tied to a relevant failed step was found."))
    h.strong = h.gate_met and not any(
        "truncated" in item["path"] for item in h.missing
    )
    if not install:
        h.missing.append(_missing("$.collection_limits", "No installed-package inventory or resolved dependency tree is captured; package absence or transitive conflicts cannot be established."))
    return h


def _pytest_command(line: str) -> list[str] | None:
    match = re.search(r"\brun:\s*(.*python\s+-m\s+pytest.*)$", line)
    if not match:
        return None
    try:
        return shlex.split(match.group(1))
    except ValueError:
        return None


def _workflow_rule(
    bundle: Mapping[str, Any],
    logs: list[tuple[Mapping[str, Any], Mapping[str, Any], list[Evidence], int]],
) -> Hypothesis:
    h = Hypothesis(
        "workflow_regression",
        confirmation_test="Restore the prior workflow command in a temporary branch and rerun the workflow.",
    )
    config = bundle.get("workflow_config")
    if not isinstance(config, dict):
        h.missing.append(_missing("$.workflow_config", "Workflow configuration metadata is unavailable."))
        return h
    changed_status = config.get("changed_between_runs")
    if changed_status is False:
        h.contradictions.append(_value("$.workflow_config.changed_between_runs", False))
        return h
    if changed_status is not True:
        h.missing.append(
            _missing(
                "$.workflow_config.changed_between_runs",
                "Whether workflow configuration changed is unavailable or not a boolean value.",
            )
        )
        return h
    old_text, new_text = config.get("baseline_content"), config.get("target_content")
    if not isinstance(old_text, str) or not isinstance(new_text, str):
        h.missing.append(_missing("$.workflow_config", "Both captured workflow versions are required."))
        return h
    old_commands = [command for line in old_text.splitlines() if (command := _pytest_command(line))]
    new_lines = _text_lines("$.workflow_config.target_content", new_text)
    new_commands = [(line, _pytest_command(line.excerpt)) for line in new_lines]
    changed_commands = [
        (line, command)
        for line, command in new_commands
        if command and command not in old_commands
    ]
    if not changed_commands:
        h.missing.append(_missing("$.workflow_config.target_content", "No changed pytest command was identified."))
        return h
    for job, log, lines, _log_index in logs:
        if log.get("truncated") is True:
            h.missing.append(_missing("$.failed_job_logs", "A relevant log is truncated, so command correlation is incomplete."))
            continue
        target_index = next((i for i, row in _indexed_rows(bundle, "target_jobs") if row.get("id") == job.get("id")), None)
        if target_index is None:
            continue
        failed_test_steps = [
            (i, step) for i, step in enumerate(job.get("steps", []))
            if isinstance(step, dict)
            and step.get("conclusion") in {"failure", "timed_out"}
            and "test" in str(step.get("name", "")).lower()
        ]
        for workflow_line, command in changed_commands:
            assert command is not None
            changed_values = [token for token in command if token not in (old_commands[0] if old_commands else [])]
            relevant_values = [value for value in changed_values if value.endswith((".py", ".txt", ".ini"))]
            for step_index, step in failed_test_steps:
                step_name = step.get("name")
                section = _step_section(lines, step_name) if isinstance(step_name, str) else None
                if section is None:
                    continue
                section_marker, section_lines = section
                error_line = next(
                    (
                        line for line in section_lines
                        if "error:" in line.excerpt.lower()
                        and "file or directory not found" in line.excerpt.lower()
                        and any(value in line.excerpt for value in relevant_values)
                    ),
                    None,
                )
                if error_line is None:
                    continue
                h.support.extend([workflow_line, section_marker, error_line])
                prefix = f"$.target_jobs[{target_index}].steps[{step_index}]"
                h.support.extend(
                    evidence
                    for key in ("name", "conclusion")
                    if (evidence := _field_evidence(step, f"{prefix}.{key}", key)) is not None
                )
                h.gate_met = True
                h.strong = True
                break
            if h.gate_met:
                break
        if h.gate_met:
            break
    if not h.gate_met:
        h.missing.append(_missing("$.failed_job_logs", "No exact changed pytest argument was reflected in an error from a failed test step."))
    h.strong = h.gate_met and not any("truncated" in item["detail"] for item in h.missing)
    return h


def _unique_evidence(items: Sequence[Evidence]) -> list[dict[str, Any]]:
    seen: set[tuple[str, int | None, int | None, str]] = set()
    result = []
    for item in items:
        key = (item.path, item.line_start, item.line_end, item.excerpt)
        if key not in seen:
            seen.add(key)
            result.append(item.as_dict())
    return result


def diagnose(bundle: Mapping[str, Any]) -> dict[str, Any]:
    """Return a suspected diagnosis with evidence scoped to each hypothesis."""
    logs = _failed_logs(bundle)
    hypotheses = [
        _application_rule(bundle, logs),
        _dependency_rule(bundle, logs, install=True),
        _dependency_rule(bundle, logs, install=False),
        _workflow_rule(bundle, logs),
    ]
    qualified = [hypothesis for hypothesis in hypotheses if hypothesis.gate_met]
    strongest = [hypothesis for hypothesis in qualified if hypothesis.strong]
    competing = len(strongest) > 1
    chosen = strongest[0] if len(strongest) == 1 else qualified[0] if len(qualified) == 1 else None
    if competing:
        chosen = None

    category: Category = chosen.category if chosen else "inconclusive"
    confidence: Confidence = (
        "high" if chosen and chosen.strong
        else "medium" if chosen
        else "low"
    )

    def unique_missing(items: Sequence[dict[str, str]]) -> list[dict[str, str]]:
        return list({
            (item["path"], item["detail"]): item
            for item in items
        }.values())

    def evidence_review(hypothesis: Hypothesis, status: str) -> dict[str, Any]:
        return {
            "category": hypothesis.category,
            "status": status,
            "gate_met": hypothesis.gate_met,
            "strong": hypothesis.strong,
            "supporting_evidence": _unique_evidence(hypothesis.support),
            "contradictory_evidence": _unique_evidence(hypothesis.contradictions),
            "missing_evidence": unique_missing(hypothesis.missing),
        }

    hypothesis_reviews = []
    alternatives = []
    for hypothesis in hypotheses:
        is_selected = hypothesis is chosen
        review_status = (
            "selected" if is_selected
            else "competing_candidate" if chosen is None and hypothesis.gate_met
            else "alternative" if hypothesis.gate_met
            else "not_supported"
        )
        review = evidence_review(hypothesis, review_status)
        hypothesis_reviews.append(review)
        if hypothesis.gate_met and not is_selected:
            alternatives.append(review)

    summary = (
        f"Evidence supports a suspected {category.replace('_', ' ')}."
        if chosen
        else "Evidence is insufficient or supports competing explanations; no root cause is assigned."
    )
    confirmation_test = (
        chosen.confirmation_test
        if chosen
        else "Collect complete logs and comparable baseline evidence, then rerun the implicated step."
    )
    missing_evidence = (
        unique_missing(chosen.missing)
        if chosen
        else [
            _missing(
                "$",
                "No single hypothesis was selected. Review hypothesis_reviews for each rule's "
                "supporting, contradictory, and missing evidence.",
            )
        ]
    )

    return {
        "schema_version": "0.1",
        "category": category,
        "status": "suspected" if chosen else "inconclusive",
        "confidence": confidence,
        "summary": summary,
        # These three top-level lists apply only to the selected hypothesis.
        "supporting_evidence": _unique_evidence(chosen.support) if chosen else [],
        "contradictory_evidence": _unique_evidence(chosen.contradictions) if chosen else [],
        "missing_evidence": missing_evidence,
        "alternative_hypotheses": alternatives,
        # Full per-rule results preserve attribution even when no hypothesis wins.
        "hypothesis_reviews": hypothesis_reviews,
        "confirmation": {"status": "not_run", "test": confirmation_test, "result": None},
    }
