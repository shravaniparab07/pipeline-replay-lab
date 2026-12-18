"""Strict evidence correlation for application-regression investigations."""

from __future__ import annotations

import re
from typing import Any, Mapping


_PATCH_PATH = re.compile(r"^\$\.changed_files\[(\d+)\]\.patch$")

def _structured_ref(path: str, value: Any) -> dict[str, Any]:
    return {
        "path": path,
        "line_start": None,
        "line_end": None,
        "excerpt": str(value),
    }


def _line_ref(item: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "path": item.get("path"),
        "line_start": item.get("line_start"),
        "line_end": item.get("line_end"),
        "excerpt": item.get("excerpt"),
    }


def _parse_changed_expression(
    evidence: list[Mapping[str, Any]],
    changed_files: list[Any],
) -> tuple[int, str, str, int, Mapping[str, Any], Mapping[str, Any]] | None:
    candidates = []
    for expression in evidence:
        path = expression.get("path")
        match = _PATCH_PATH.fullmatch(path) if isinstance(path, str) else None
        if not match or not isinstance(expression.get("line_start"), int):
            continue
        file_index = int(match.group(1))
        if file_index >= len(changed_files):
            continue
        changed_file = changed_files[file_index]
        if not isinstance(changed_file, dict):
            continue
        filename = changed_file.get("filename")
        if not isinstance(filename, str):
            continue

        text = str(expression.get("excerpt", "")).strip()
        if not text.startswith("+"):
            continue
        return_match = re.fullmatch(
            r"\+\s*return\s+([A-Za-z_]\w*)\s*\+\s*([A-Za-z_]\w*)\s*([+-])\s*(\d+)\s*(?:#.*)?",
            text,
        )
        if not return_match:
            continue
        left, right, sign, magnitude = return_match.groups()
        delta = int(magnitude) * (1 if sign == "+" else -1)
        expression_line = expression["line_start"]
        parameter = r"([A-Za-z_]\w*)(?:\s*:\s*[^,)=]+)?"
        definition_pattern = re.compile(
            rf"\bdef\s+([A-Za-z_]\w*)\s*\(\s*{parameter}\s*,\s*{parameter}\s*\)"
        )
        definitions = []
        patch_lines = (
            changed_file.get("patch", "").splitlines()
            if isinstance(changed_file.get("patch"), str)
            else []
        )
        if (
            expression_line < 1
            or expression_line > len(patch_lines)
            or patch_lines[expression_line - 1] != expression.get("excerpt")
        ):
            continue
        for item in evidence:
            line_number = item.get("line_start")
            if (
                item.get("path") != path
                or not isinstance(line_number, int)
                or line_number >= expression_line
                or line_number < 1
                or line_number > len(patch_lines)
                or patch_lines[line_number - 1] != item.get("excerpt")
            ):
                continue
            definition_match = definition_pattern.search(str(item.get("excerpt", "")))
            if definition_match and definition_match.groups()[1:] == (left, right):
                definitions.append((definition_match.group(1), item))
        if not definitions:
            continue
        function, definition = max(
            definitions,
            key=lambda row: row[1]["line_start"],
        )
        candidates.append(
            (file_index, filename, function, delta, definition, expression)
        )

    # Ambiguous changes are deliberately not turned into a single trace.
    unique = {
        (row[0], row[2], row[3], row[5].get("line_start")): row
        for row in candidates
    }
    if len(unique) != 1:
        return None
    return next(iter(unique.values()))


def _matching_assertion_pairs(
    evidence: list[Mapping[str, Any]],
    log_index: int,
    function: str,
    delta: int,
) -> list[dict[str, Any]]:
    same_log = []
    expected_path = f"$.failed_job_logs[{log_index}].content"
    for item in evidence:
        if item.get("path") == expected_path and isinstance(item.get("line_start"), int):
            same_log.append(item)
    same_log.sort(key=lambda item: item["line_start"])

    pairs: dict[tuple[int, int], dict[str, Any]] = {}
    assertion_pattern = re.compile(r"\bassert\s+(-?\d+)\s*==\s*(-?\d+)\b")
    call_pattern = re.compile(
        rf"\bwhere\s+(-?\d+)\s*=\s*{re.escape(function)}"
        r"\(\s*(-?\d+)\s*,\s*(-?\d+)\s*\)"
    )

    for assertion in same_log:
        assertion_match = assertion_pattern.search(str(assertion.get("excerpt", "")))
        if not assertion_match:
            continue
        actual, expected = (int(value) for value in assertion_match.groups())
        assertion_line = assertion["line_start"]

        for call in same_log:
            call_line = call.get("line_start")
            if not isinstance(call_line, int) or not assertion_line < call_line <= assertion_line + 3:
                continue
            call_match = call_pattern.search(str(call.get("excerpt", "")))
            if not call_match:
                continue
            reported_actual, first, second = (int(value) for value in call_match.groups())
            arguments = (first, second)
            if (
                reported_actual == actual
                and expected == sum(arguments)
                and actual == expected + delta
            ):
                pairs.setdefault(arguments, {
                    "arguments": arguments,
                    "actual": actual,
                    "expected": expected,
                    "assertion": _line_ref(assertion),
                    "call": _line_ref(call),
                })
                break

    return list(pairs.values())


def build_regression_trace(
    bundle: Mapping[str, Any],
    diagnosis: Mapping[str, Any],
) -> dict[str, Any] | None:
    """Build a transparent evidence chain only when every link is unambiguous.

    The chain is a deterministic correlation of captured evidence, not a causal
    proof. It is intentionally limited to the arithmetic application-regression
    pattern already recognized by the diagnosis engine.
    """
    if diagnosis.get("category") != "application_regression" or diagnosis.get("status") != "suspected":
        return None

    baseline = bundle.get("baseline_run")
    target = bundle.get("target_run")
    changed_files = bundle.get("changed_files")
    target_jobs = bundle.get("target_jobs")
    baseline_jobs = bundle.get("baseline_jobs")
    failed_logs = bundle.get("failed_job_logs")
    if not all(isinstance(value, dict) for value in (baseline, target)):
        return None
    if not all(isinstance(value, list) for value in (changed_files, target_jobs, baseline_jobs, failed_logs)):
        return None
    if baseline.get("conclusion") != "success" or target.get("conclusion") != "failure":
        return None
    if any(
        baseline.get(key) is None
        or target.get(key) is None
        or baseline.get(key) != target.get(key)
        for key in ("workflow_id", "branch", "event")
    ):
        return None

    support = diagnosis.get("supporting_evidence")
    if not isinstance(support, list):
        return None
    evidence = [item for item in support if isinstance(item, dict)]

    changed = _parse_changed_expression(evidence, changed_files)
    if changed is None:
        return None
    file_index, filename, function, delta, definition, expression = changed

    valid_traces = []
    for log_index, log in enumerate(failed_logs):
        if not isinstance(log, dict) or log.get("truncated") is True:
            continue
        job_id = log.get("job_id")
        if job_id is None:
            continue
        job_matches = [
            (index, job)
            for index, job in enumerate(target_jobs)
            if isinstance(job, dict) and job.get("id") == job_id
        ]
        if len(job_matches) != 1:
            continue
        job_index, job = job_matches[0]
        if job.get("conclusion") not in {"failure", "timed_out"}:
            continue
        if not isinstance(job.get("name"), str):
            continue

        failed_steps = [
            (index, step)
            for index, step in enumerate(job.get("steps", []))
            if isinstance(step, dict)
            and step.get("conclusion") in {"failure", "timed_out"}
        ] if isinstance(job.get("steps"), list) else []
        # A unique failed step is required; otherwise the log-to-step link is ambiguous.
        if len(failed_steps) != 1:
            continue
        step_index, step = failed_steps[0]
        if not isinstance(step.get("name"), str):
            continue

        log_content = log.get("content")
        if not isinstance(log_content, str):
            continue
        log_lines = log_content.splitlines()
        verified_log_evidence = [
            item
            for item in evidence
            if item.get("path") == f"$.failed_job_logs[{log_index}].content"
            and isinstance(item.get("line_start"), int)
            and 1 <= item["line_start"] <= len(log_lines)
            and log_lines[item["line_start"] - 1] == item.get("excerpt")
        ]
        pairs = _matching_assertion_pairs(verified_log_evidence, log_index, function, delta)
        if len(pairs) < 2:
            continue

        baseline_job_matches = [
            (index, row)
            for index, row in enumerate(baseline_jobs)
            if isinstance(row, dict)
            and row.get("name") == job.get("name")
            and row.get("conclusion") == "success"
        ]
        if len(baseline_job_matches) != 1:
            continue
        baseline_job_index, baseline_job = baseline_job_matches[0]

        valid_traces.append(
            {
                "log_index": log_index,
                "job_index": job_index,
                "step_index": step_index,
                "baseline_job_index": baseline_job_index,
                "baseline_job": baseline_job,
                "job": job,
                "step": step,
                "pairs": pairs,
            }
        )

    # More than one possible job/log chain is not silently collapsed.
    if len(valid_traces) != 1:
        return None

    trace = valid_traces[0]
    baseline_job = trace["baseline_job"]
    job = trace["job"]
    step = trace["step"]
    pairs = trace["pairs"]

    baseline_id = baseline.get("run_number", baseline.get("id"))
    target_id = target.get("run_number", target.get("id"))
    baseline_prefix = f"$.baseline_jobs[{trace['baseline_job_index']}]"
    target_prefix = f"$.target_jobs[{trace['job_index']}]"
    step_prefix = f"{target_prefix}.steps[{trace['step_index']}]"

    assertion_details = "; ".join(
        f"{function}{pair['arguments']}: actual {pair['actual']}, expected {pair['expected']}"
        for pair in pairs[:3]
    )
    if len(pairs) > 3:
        assertion_details += f"; and {len(pairs) - 3} more matching calls"

    return {
        "function": function,
        "filename": filename,
        "delta": delta,
        "matching_call_count": len(pairs),
        "steps": [
            {
                "title": "Comparable baseline passed",
                "detail": (
                    f"Run {baseline_id} succeeded, and its matching job "
                    f"'{baseline_job.get('name')}' also succeeded."
                ),
                "evidence": [
                    _structured_ref("$.baseline_run.id", baseline.get("id")),
                    _structured_ref(f"{baseline_prefix}.name", baseline_job.get("name")),
                    _structured_ref(f"{baseline_prefix}.conclusion", baseline_job.get("conclusion")),
                ],
            },
            {
                "title": "Source expression changed",
                "detail": (
                    f"{filename} changes {function} to return the sum of its two arguments, "
                    f"then applies an additional offset of {delta:+d}."
                ),
                "evidence": [
                    _line_ref(definition),
                    _line_ref(expression),
                ],
            },
            {
                "title": "Distinct test results match the code change",
                "detail": assertion_details + (
                    f". Each observed result differs from the expected sum by {delta:+d}."
                ),
                "evidence": [
                    reference
                    for pair in pairs
                    for reference in (pair["assertion"], pair["call"])
                ],
            },
            {
                "title": "The implicated test step failed",
                "detail": (
                    f"Job '{job.get('name')}' recorded step '{step.get('name')}' "
                    f"with conclusion '{step.get('conclusion')}'."
                ),
                "evidence": [
                    _structured_ref(f"{target_prefix}.name", job.get("name")),
                    _structured_ref(f"{step_prefix}.name", step.get("name")),
                    _structured_ref(f"{step_prefix}.conclusion", step.get("conclusion")),
                    _structured_ref(f"{target_prefix}.conclusion", job.get("conclusion")),
                ],
            },
            {
                "title": "The selected workflow run failed",
                "detail": f"Target run {target_id} has conclusion '{target.get('conclusion')}'.",
                "evidence": [
                    _structured_ref("$.target_run.id", target.get("id")),
                    _structured_ref("$.target_run.conclusion", target.get("conclusion")),
                ],
            },
        ],
        "interpretation": (
            f"The captured source change and {len(pairs)} distinct logged calls show "
            f"the same {delta:+d} output difference, within the failed test job."
        ),
        "limitation": (
            "This is a deterministic correlation of captured evidence, not proof of root cause. "
            "It does not establish that this was the earliest failing run or rule out other causes. "
            "The confirmation rerun remains outstanding."
        ),
    }
