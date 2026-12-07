"""Local Streamlit dashboard for Pipeline Replay evidence bundles."""

from __future__ import annotations

import json
import os
from hashlib import sha256
from html import escape
from typing import Any

# Keep this milestone strictly local, including Streamlit usage telemetry.
os.environ["STREAMLIT_BROWSER_GATHER_USAGE_STATS"] = "false"

import streamlit as st

from dashboard_core import (
    MAX_UPLOAD_BYTES,
    EvidenceLoadError,
    bundle_warnings,
    diagnose_bundle,
    evidence_display,
    load_demo_bundle,
    load_json_bytes,
    match_log_sections,
    prepare_jobs,
)

st.set_page_config(page_title="Pipeline Replay", page_icon="↻", layout="wide")

st.markdown("""
<style>
.block-container {padding-top: 1.8rem; max-width: 1440px;}
.pr-eyebrow {color:#6682a4; text-transform:uppercase; letter-spacing:.13em; font-size:.75rem; font-weight:700}
.pr-title {font-size:2.35rem; font-weight:750; letter-spacing:-.04em; margin:.1rem 0}
.pr-subtitle {color:#93a4ba; margin-bottom:1.1rem}
.pr-status {background:#382b16; border:1px solid #8d6421; color:#ffd580; border-radius:10px; padding:.7rem 1rem; font-weight:650}
.pr-card {background:#111b2a; border:1px solid #26354a; border-radius:12px; padding:1rem 1.1rem; min-height:124px}
.pr-card-label {color:#8ea2bc; font-size:.78rem; text-transform:uppercase; letter-spacing:.09em}
.pr-card-value {font-size:1.25rem; font-weight:700; margin:.4rem 0}
.pr-muted {color:#94a3b8; font-size:.9rem}
.pr-diagnosis {background:linear-gradient(120deg,#132b29,#172638); border:1px solid #276358; border-radius:14px; padding:1.15rem 1.3rem}
.pr-category {font-size:1.45rem; font-weight:750; margin:.15rem 0 .4rem}
div[data-testid="stMetric"] {background:#111b2a; border:1px solid #26354a; border-radius:10px; padding:.7rem}
div[data-testid="stText"] pre {white-space:pre-wrap; overflow-wrap:anywhere; word-break:break-word}
@media (max-width: 800px) {.pr-title{font-size:1.8rem}.block-container{padding-left:1rem;padding-right:1rem}}
</style>
""", unsafe_allow_html=True)


def _pretty(value: Any) -> str:
    if value is None:
        return "Not available"
    if value == "":
        return "Not available"
    return str(value)


def _run_card(label: str, run: Any, color: str) -> None:
    html = f"<div class='pr-card'><div class='pr-card-label'>{escape(label)}</div>"
    if not isinstance(run, dict):
        html += "<div class='pr-card-value'>Not available</div><div class='pr-muted'>Run metadata was not captured.</div></div>"
        st.markdown(html, unsafe_allow_html=True)
        return
    title = f"Run #{_pretty(run.get('run_number'))}" if run.get("run_number") is not None else f"Run {_pretty(run.get('id'))}"
    title = escape(title)
    conclusion = escape(_pretty(run.get("conclusion")))
    details = " · ".join(_pretty(run.get(key)) for key in ("workflow_name", "branch", "event"))
    html += f"<div class='pr-card-value' style='color:{color}'>{title} · {conclusion}</div><div class='pr-muted'>{escape(details)}</div></div>"
    st.markdown(html, unsafe_allow_html=True)
    st.caption(f"ID: {_pretty(run.get('id'))}  |  Commit: {_pretty(run.get('head_sha'))}  |  Created: {_pretty(run.get('created_at'))}")


def _evidence_list(title: str, rows: Any, *, expanded: bool = False) -> None:
    with st.expander(f"{title} ({len(rows) if isinstance(rows, list) else 0})", expanded=expanded):
        if not isinstance(rows, list):
            st.info("Evidence section is unavailable in the diagnosis result.")
        elif not rows:
            st.caption("No evidence reported.")
        else:
            for evidence in rows:
                if not isinstance(evidence, dict):
                    continue
                display = evidence_display(evidence)
                st.markdown(f"**`{display['path']}`** · {display['line_label']}")
                st.code(str(display["excerpt"]), language=None)


def _render_bundle(bundle: dict[str, Any], diagnosis: dict[str, Any]) -> None:
    target = bundle.get("target_run")
    baseline = bundle.get("baseline_run")
    st.markdown(f"<div class='pr-eyebrow'>{escape(_pretty(bundle.get('repository')))}</div>", unsafe_allow_html=True)
    st.markdown("<div class='pr-title'>Pipeline Replay</div><div class='pr-subtitle'>Local workflow failure evidence review</div>", unsafe_allow_html=True)
    st.markdown("<div class='pr-status'>⚠ Suspected diagnosis · root cause not confirmed</div>", unsafe_allow_html=True)
    st.write("")

    st.subheader("Last-green and selected failed-run comparison")
    st.caption("The bundle identifies a selected failed target run; it does not include full run history to verify that this was the earliest red run.")
    col_green, col_red = st.columns(2)
    with col_green:
        _run_card("Last green · baseline", baseline, "#79d5a6")
    with col_red:
        _run_card("Selected red · target failure", target, "#ff987f")

    st.subheader("Run metadata")
    metadata = st.columns(4)
    fields = [
        ("Repository", bundle.get("repository")),
        ("Workflow", target.get("workflow_name") if isinstance(target, dict) else None),
        ("Branch", target.get("branch") if isinstance(target, dict) else None),
        ("Event", target.get("event") if isinstance(target, dict) else None),
    ]
    for column, (label, value) in zip(metadata, fields):
        if label == "Repository":
            with column.container(border=True):
                st.caption(label)
                st.text(_pretty(value))
        else:
            column.metric(label, _pretty(value))

    for warning in bundle_warnings(bundle):
        st.info(warning)
    warnings = bundle.get("warnings")
    if isinstance(warnings, list) and warnings:
        with st.expander(f"Collector warnings ({len(warnings)})"):
            for warning in warnings:
                st.write(f"- {warning}")

    st.subheader("Failed jobs and steps")
    prepared_jobs = prepare_jobs(bundle)
    if prepared_jobs is None:
        st.info("Target job data is unavailable.")
    else:
        failed_jobs = [
            entry for entry in prepared_jobs
            if entry["job"].get("conclusion") in {"failure", "timed_out"}
        ]
        if not failed_jobs:
            st.caption("No failed or timed-out target jobs were recorded.")
        for entry in failed_jobs:
            job = entry["job"]
            with st.expander(f"{_pretty(job.get('name'))} · {_pretty(job.get('conclusion'))}", expanded=True):
                st.caption(f"Job ID: {_pretty(job.get('id'))} · Status: {_pretty(job.get('status'))}")
                steps = job.get("steps")
                if not isinstance(steps, list):
                    st.info("Step data is unavailable for this job.")
                else:
                    failed_steps = entry["failed_steps"] or []
                    if not failed_steps:
                        st.caption("No failed or timed-out steps recorded.")
                    for failed in failed_steps:
                        step = failed["step"]
                        st.markdown(f"**{_pretty(step.get('name'))}** · {_pretty(step.get('conclusion'))}")

                logs = entry["logs"]
                if not logs:
                    st.info("No captured log is matched to this job ID.")
                for log_entry in logs:
                    log = log_entry["log"]
                    content = log.get("content")
                    with st.expander(f"Log · {_pretty(log.get('job_name'))} · job_id {log.get('job_id')}"):
                        if isinstance(content, str):
                            st.code(content or "Log is empty.", language="text")
                            if log.get("truncated") is True:
                                st.warning("This captured log was truncated.")
                        else:
                            st.info("Log content is unavailable.")
                    if isinstance(content, str) and isinstance(entry["failed_steps"], list):
                        for failed in entry["failed_steps"]:
                            step_name = failed["step"].get("name")
                            if not isinstance(step_name, str):
                                continue
                            sections = match_log_sections(content, step_name)
                            for section_index, section in enumerate(sections, 1):
                                with st.expander(f"Exact log section · {step_name} · {section_index}"):
                                    st.caption(section["marker"])
                                    st.code("\n".join(section["lines"]) or "Section is empty.", language="text")

    st.subheader("Changed files")
    changed_files = bundle.get("changed_files")
    if not isinstance(changed_files, list):
        st.info("Changed-file data is unavailable.")
    elif not changed_files:
        st.caption("No changed files recorded.")
    else:
        for changed in changed_files:
            if not isinstance(changed, dict):
                continue
            name = _pretty(changed.get("filename"))
            with st.expander(f"{name} · {_pretty(changed.get('status'))} · +{_pretty(changed.get('additions'))} / −{_pretty(changed.get('deletions'))}"):
                patch = changed.get("patch")
                if isinstance(patch, str):
                    st.code(patch or "Patch is empty.", language="diff")
                else:
                    st.info("Patch is unavailable for this file.")

    with st.container(border=True):
        st.subheader("Deterministic diagnosis")
        category = str(diagnosis.get("category", "inconclusive")).replace("_", " ").title()
        confidence = str(diagnosis.get("confidence", "low")).upper()
        status = escape(str(diagnosis.get("status", "inconclusive")))
        summary = escape(str(diagnosis.get("summary", "No summary available.")))
        st.markdown(f"<div class='pr-diagnosis'><div class='pr-eyebrow'>{status} · {escape(confidence)} confidence</div><div class='pr-category'>{escape(category)}</div><div>{summary}</div></div>", unsafe_allow_html=True)
        st.caption("This is a suspected cause based on captured evidence. It has not been confirmed by a rerun.")

    _evidence_list("Supporting evidence", diagnosis.get("supporting_evidence"), expanded=True)
    _evidence_list("Contradictory evidence", diagnosis.get("contradictory_evidence"))

    missing = diagnosis.get("missing_evidence")
    with st.expander(f"Missing evidence ({len(missing) if isinstance(missing, list) else 0})"):
        if not isinstance(missing, list):
            st.info("Missing-evidence section is unavailable.")
        elif not missing:
            st.caption("No missing evidence reported.")
        else:
            for item in missing:
                if isinstance(item, dict):
                    st.markdown(f"**`{item.get('path', 'Unknown path')}`** — {item.get('detail', 'No detail available.')}")

    alternatives = diagnosis.get("alternative_hypotheses")
    with st.expander(f"Alternative hypotheses ({len(alternatives) if isinstance(alternatives, list) else 0})"):
        if not isinstance(alternatives, list):
            st.info("Alternative hypotheses are unavailable.")
        elif not alternatives:
            st.caption("No alternative hypotheses reported.")
        else:
            for alternative in alternatives:
                if not isinstance(alternative, dict):
                    continue
                st.markdown(f"**{str(alternative.get('category', 'Unknown')).replace('_', ' ').title()}**")
                _evidence_list("Alternative supporting evidence", alternative.get("supporting_evidence"))

    confirmation = diagnosis.get("confirmation")
    st.subheader("Minimal confirmation step")
    if isinstance(confirmation, dict):
        st.markdown(f"**Status: {_pretty(confirmation.get('status'))}**")
        st.write(_pretty(confirmation.get("test")))
    else:
        st.info("Confirmation guidance is unavailable.")
    st.caption("Diagnosis output preview (JSON-serializable)")
    st.json(diagnosis, expanded=False)


st.sidebar.markdown("## Evidence source")
mode = st.sidebar.radio("Load evidence", ("Controlled demo", "Upload JSON"), index=0)
bundle = None
if mode == "Controlled demo":
    try:
        bundle = load_demo_bundle()
    except EvidenceLoadError as exc:
        st.error(str(exc))
else:
    uploaded = st.sidebar.file_uploader(
        "Evidence bundle (.json)", type=["json"], max_upload_size=25,
        help="Processed locally in memory; upload limit is 25 MB.",
    )
    if uploaded is not None:
        try:
            bundle = load_json_bytes(uploaded.getvalue(), max_bytes=MAX_UPLOAD_BYTES)
        except EvidenceLoadError as exc:
            st.error(str(exc))

if bundle is None:
    st.markdown("<div class='pr-title'>Pipeline Replay</div>", unsafe_allow_html=True)
    st.info("Choose the controlled demo or upload one evidence JSON bundle to begin.")
else:
    st.sidebar.success("Evidence loaded locally")
    bundle_digest = sha256(json.dumps(bundle, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()
    if st.session_state.get("diagnosis_bundle_digest") not in (None, bundle_digest):
        st.session_state.pop("diagnosis_result", None)
    if st.button("Diagnose", type="primary", use_container_width=True):
        try:
            with st.spinner("Analyzing evidence..."):
                st.session_state["diagnosis_result"] = diagnose_bundle(bundle)
            st.session_state["diagnosis_source"] = mode
            st.session_state["diagnosis_bundle_digest"] = bundle_digest
        except (ValueError, TypeError, KeyError, AttributeError, RecursionError) as exc:
            st.error(f"The evidence bundle could not be diagnosed: {exc}")
    if st.session_state.get("diagnosis_source") != mode:
        st.session_state.pop("diagnosis_result", None)
    result = st.session_state.get("diagnosis_result")
    if result is None:
        st.markdown("<div class='pr-title'>Pipeline Replay</div><div class='pr-subtitle'>Evidence loaded. Select Diagnose to run the local deterministic analysis.</div>", unsafe_allow_html=True)
        st.caption(f"Loaded schema {bundle.get('schema_version')} · {len(json.dumps(bundle, ensure_ascii=False)):,} characters")
    else:
        _render_bundle(bundle, result)
