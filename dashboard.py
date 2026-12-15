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

st.markdown(
    """
    <style>
    :root {
        color-scheme: light;
        --pr-bg: #F7F6F9;
        --pr-surface: #FFFFFF;
        --pr-text: #24212B;
        --pr-muted: #716B79;
        --pr-purple: #7046A8;
        --pr-purple-soft: #F0EAF7;
        --pr-border: #E7E3EA;
        --pr-green: #28764B;
        --pr-green-soft: #EAF4EE;
        --pr-red: #A34444;
        --pr-red-soft: #F8EEEE;
        --pr-amber: #94651C;
        --pr-amber-soft: #FAF3E7;
    }

    .stApp,
    [data-testid="stAppViewContainer"] {
        background: var(--pr-bg);
        color: var(--pr-text);
    }
    [data-testid="stHeader"] { background: var(--pr-bg); }
    [data-testid="stMain"] { background: var(--pr-bg); }
    .block-container {
        max-width: 1380px;
        padding: 1.8rem 2.1rem 3.5rem;
    }
    h1, h2, h3, h4 {
        color: var(--pr-text) !important;
        letter-spacing: -0.025em;
    }
    h1 { font-size: 1.8rem !important; font-weight: 720 !important; }
    h2 { font-size: 1.22rem !important; font-weight: 680 !important; }
    h3 { font-size: 1.02rem !important; font-weight: 650 !important; }
    p, label, [data-testid="stMarkdownContainer"] { color: var(--pr-text); }
    [data-testid="stCaptionContainer"], .stCaption {
        color: var(--pr-muted) !important;
        font-size: .82rem;
    }

    [data-testid="stSidebar"] {
        background: var(--pr-surface);
        border-right: 1px solid var(--pr-border);
    }
    [data-testid="stSidebar"] > div:first-child { background: var(--pr-surface); }
    [data-testid="stSidebar"] h2 {
        font-size: 1.05rem !important;
        font-weight: 720 !important;
        letter-spacing: -0.02em;
    }
    [data-testid="stSidebar"] [data-testid="stMarkdownContainer"] p {
        color: var(--pr-muted);
        font-size: .84rem;
    }

    .stButton > button {
        min-height: 2.55rem;
        border: 1px solid var(--pr-purple);
        border-radius: 6px;
        background: var(--pr-purple);
        color: #FFFFFF;
        font-weight: 650;
        box-shadow: none;
        transition: background-color .12s ease, border-color .12s ease;
    }
    .stButton > button:hover {
        border-color: #5E378F;
        background: #5E378F;
        color: #FFFFFF;
    }
    .stButton > button:focus {
        box-shadow: 0 0 0 .15rem rgba(112, 70, 168, .18);
    }

    [data-testid="stExpander"] {
        border: 1px solid var(--pr-border);
        border-radius: 7px;
        background: var(--pr-surface);
    }
    [data-testid="stExpander"] summary {
        color: var(--pr-text);
        font-weight: 620;
    }
    [data-testid="stExpander"] summary:hover { color: var(--pr-purple); }

    [data-testid="stMetric"] {
        padding: .55rem .7rem;
        border: 1px solid var(--pr-border);
        border-radius: 7px;
        background: var(--pr-surface);
    }
    [data-testid="stMetricLabel"] { color: var(--pr-muted) !important; }
    [data-testid="stMetricValue"] { color: var(--pr-text) !important; }

    [data-testid="stCodeBlock"] {
        border: 1px solid var(--pr-border);
        border-radius: 6px;
        background: #FAF9FB;
    }
    [data-testid="stVerticalBlockBorderWrapper"] {
        border-color: var(--pr-border) !important;
        border-radius: 7px;
        background: var(--pr-surface);
    }
    [data-testid="stFileUploader"] {
        border: 1px dashed #CFC6D8;
        border-radius: 7px;
        background: #FCFBFD;
    }
    [data-testid="stRadio"] label { color: var(--pr-text); }
    hr { border-color: var(--pr-border) !important; }

    .pr-wordmark {
        color: var(--pr-text);
        font-size: 1rem;
        font-weight: 750;
        letter-spacing: -.035em;
        margin: 0 0 .1rem;
    }
    .pr-wordmark span { color: var(--pr-purple); }
    .pr-sidebar-note {
        color: var(--pr-muted);
        font-size: .78rem;
        margin: 0 0 1.1rem;
    }
    .pr-header-row {
        display: flex;
        justify-content: space-between;
        align-items: flex-end;
        gap: 1rem;
        padding-bottom: 1rem;
        margin-bottom: 1rem;
        border-bottom: 1px solid var(--pr-border);
    }
    .pr-header-title {
        color: var(--pr-text);
        font-size: 1.65rem;
        line-height: 1.15;
        font-weight: 740;
        letter-spacing: -.045em;
    }
    .pr-header-description {
        color: var(--pr-muted);
        font-size: .88rem;
        margin-top: .35rem;
    }
    .pr-header-repo {
        color: var(--pr-muted);
        font-size: .8rem;
        text-align: right;
        overflow-wrap: anywhere;
        max-width: 340px;
    }
    .pr-local-state {
        display: inline-block;
        padding: .25rem .48rem;
        margin-bottom: .45rem;
        border: 1px solid #CDE4D5;
        border-radius: 4px;
        background: var(--pr-green-soft);
        color: var(--pr-green);
        font-size: .7rem;
        font-weight: 680;
        letter-spacing: .015em;
    }
    .pr-section-label {
        color: var(--pr-purple);
        font-size: .68rem;
        font-weight: 730;
        letter-spacing: .09em;
        text-transform: uppercase;
        margin: .2rem 0 .35rem;
    }
    .pr-run-panel {
        min-height: 124px;
        padding: .95rem 1rem;
        border: 1px solid var(--pr-border);
        border-radius: 7px;
        background: var(--pr-surface);
    }
    .pr-run-panel.baseline { border-left: 3px solid #4E956C; }
    .pr-run-panel.target { border-left: 3px solid #C36A6A; }
    .pr-run-label {
        color: var(--pr-muted);
        font-size: .7rem;
        font-weight: 700;
        letter-spacing: .055em;
        text-transform: uppercase;
        margin-bottom: .55rem;
    }
    .pr-run-title {
        color: var(--pr-text);
        font-size: 1.2rem;
        font-weight: 720;
        letter-spacing: -.03em;
    }
    .pr-run-conclusion {
        display: inline-block;
        margin-left: .4rem;
        font-size: .76rem;
        font-weight: 650;
    }
    .pr-run-conclusion.success { color: var(--pr-green); }
    .pr-run-conclusion.failure { color: var(--pr-red); }
    .pr-run-details {
        color: var(--pr-muted);
        font-size: .79rem;
        margin-top: .32rem;
    }
    .pr-run-id {
        color: var(--pr-muted);
        font-size: .71rem;
        margin-top: .65rem;
        overflow-wrap: anywhere;
    }
    .pr-diagnosis-panel {
        padding: 1rem 1.1rem;
        border: 1px solid #D8CBE7;
        border-left: 4px solid var(--pr-purple);
        border-radius: 7px;
        background: #FBF9FD;
    }
    .pr-diagnosis-kicker {
        color: var(--pr-purple);
        font-size: .68rem;
        font-weight: 730;
        letter-spacing: .075em;
        text-transform: uppercase;
    }
    .pr-diagnosis-category {
        color: var(--pr-text);
        font-size: 1.4rem;
        line-height: 1.25;
        font-weight: 730;
        letter-spacing: -.035em;
        margin: .28rem 0 .35rem;
    }
    .pr-diagnosis-summary {
        color: #514B58;
        font-size: .86rem;
        line-height: 1.5;
    }
    .pr-diagnosis-status {
        display: inline-block;
        color: var(--pr-amber);
        background: var(--pr-amber-soft);
        border: 1px solid #EBDAB8;
        border-radius: 4px;
        padding: .28rem .5rem;
        font-size: .71rem;
        font-weight: 680;
        margin-top: .8rem;
    }
    .pr-evidence-path {
        color: var(--pr-purple);
        font-size: .78rem;
        font-weight: 620;
        overflow-wrap: anywhere;
    }
    .pr-evidence-line {
        color: var(--pr-muted);
        font-size: .72rem;
        white-space: nowrap;
    }
    .pr-confirm-panel {
        padding: .8rem .95rem;
        border: 1px solid var(--pr-border);
        border-radius: 7px;
        background: var(--pr-surface);
    }
    .pr-confirm-label {
        color: var(--pr-muted);
        font-size: .68rem;
        font-weight: 700;
        letter-spacing: .075em;
        text-transform: uppercase;
    }
    .pr-confirm-status {
        color: var(--pr-amber);
        font-size: .9rem;
        font-weight: 700;
        margin: .25rem 0;
    }
    .pr-confirm-text {
        color: #514B58;
        font-size: .83rem;
        line-height: 1.45;
    }

    @media (max-width: 900px) {
        .block-container { padding-left: 1rem; padding-right: 1rem; }
        .pr-header-row { align-items: flex-start; flex-direction: column; }
        .pr-header-repo { text-align: left; max-width: 100%; }
    }
    @media (max-width: 600px) {
        .block-container { padding-top: 1rem; }
        .pr-header-title { font-size: 1.45rem; }
        .pr-run-panel { min-height: 0; }
    }
    </style>
    """,
    unsafe_allow_html=True,
)


def _pretty(value: Any) -> str:
    if value is None or value == "":
        return "Not available"
    return str(value)


def _render_header(repository: Any = None) -> None:
    repository_text = escape(str(repository)) if repository else "GitHub Actions · Evidence review"
    st.markdown(
        f"""
        <div class="pr-header-row">
          <div>
            <div class="pr-header-title">Pipeline Replay</div>
            <div class="pr-header-description">Investigate workflow failures using captured evidence.</div>
          </div>
          <div class="pr-header-repo">{repository_text}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def _render_run_panel(label: str, run: Any, *, baseline: bool) -> None:
    panel_class = "baseline" if baseline else "target"
    if not isinstance(run, dict):
        st.markdown(
            f"""<div class="pr-run-panel {panel_class}">
            <div class="pr-run-label">{escape(label)}</div>
            <div class="pr-run-title">Not available</div>
            <div class="pr-run-details">Run metadata was not captured.</div></div>""",
            unsafe_allow_html=True,
        )
        return

    if run.get("run_number") is not None:
        run_title = f"Run #{_pretty(run.get('run_number'))}"
    else:
        run_title = f"Run {_pretty(run.get('id'))}"
    conclusion = _pretty(run.get("conclusion"))
    conclusion_class = "success" if baseline else "failure"
    details = " · ".join(
        _pretty(run.get(key)) for key in ("workflow_name", "branch", "event")
    )
    run_id = escape(_pretty(run.get("id")))
    commit = escape(_pretty(run.get("head_sha")))
    created = escape(_pretty(run.get("created_at")))
    st.markdown(
        f"""<div class="pr-run-panel {panel_class}">
        <div class="pr-run-label">{escape(label)}</div>
        <div class="pr-run-title">{escape(run_title)}
          <span class="pr-run-conclusion {conclusion_class}">{escape(conclusion)}</span>
        </div>
        <div class="pr-run-details">{escape(details)}</div>
        <div class="pr-run-id">ID {run_id} · Commit {commit}<br>{created}</div>
        </div>""",
        unsafe_allow_html=True,
    )


def _render_evidence_rows(rows: Any) -> None:
    if not isinstance(rows, list):
        st.info("This evidence section is unavailable in the diagnosis result.")
    elif not rows:
        st.caption("No evidence reported.")
    else:
        for evidence in rows:
            if not isinstance(evidence, dict):
                continue
            display = evidence_display(evidence)
            path = escape(str(display.get("path") or "Unknown path"))
            line_label = escape(str(display.get("line_label") or "Structured value"))
            st.markdown(
                f"<div class='pr-evidence-path'>{path}</div>",
                unsafe_allow_html=True,
            )
            st.caption(line_label)
            excerpt = display.get("excerpt")
            st.code(str(excerpt) if excerpt is not None else "No excerpt available.", language=None)


def _render_evidence_list(title: str, rows: Any, *, expanded: bool = False) -> None:
    count = len(rows) if isinstance(rows, list) else 0
    with st.expander(f"{title} ({count})", expanded=expanded):
        _render_evidence_rows(rows)


def _render_job_details(bundle: dict[str, Any]) -> None:
    prepared_jobs = prepare_jobs(bundle)
    if prepared_jobs is None:
        st.info("Target job data is unavailable.")
        return

    failed_jobs = [
        entry for entry in prepared_jobs
        if entry["job"].get("conclusion") in {"failure", "timed_out"}
    ]
    if not failed_jobs:
        st.caption("No failed or timed-out target jobs were recorded.")
        return

    for entry in failed_jobs:
        job = entry["job"]
        job_name = _pretty(job.get("name"))
        conclusion = _pretty(job.get("conclusion"))
        with st.expander(f"{job_name} · {conclusion}", expanded=True):
            st.caption(
                f"Job ID: {_pretty(job.get('id'))} · Status: {_pretty(job.get('status'))}"
            )
            steps = job.get("steps")
            if not isinstance(steps, list):
                st.info("Step data is unavailable for this job.")
            else:
                failed_steps = entry["failed_steps"] or []
                if not failed_steps:
                    st.caption("No failed or timed-out steps recorded.")
                for failed in failed_steps:
                    step = failed["step"]
                    step_label = _pretty(step.get("name"))
                    step_conclusion = _pretty(step.get("conclusion"))
                    st.markdown(f"**{step_label}** · :red[{step_conclusion}]")

            logs = entry["logs"]
            if not logs:
                st.info("No captured log is matched to this job ID.")
            for log_entry in logs:
                log = log_entry["log"]
                content = log.get("content")
                with st.expander(
                    f"Log · {_pretty(log.get('job_name'))} · job_id {log.get('job_id')}"
                ):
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
                        for section_number, section in enumerate(sections, 1):
                            with st.expander(
                                f"Exact log section · {step_name} · {section_number}"
                            ):
                                st.caption(section["marker"])
                                st.code(
                                    "\n".join(section["lines"]) or "Section is empty.",
                                    language="text",
                                )


def _render_changed_files(bundle: dict[str, Any]) -> None:
    changed_files = bundle.get("changed_files")
    if not isinstance(changed_files, list):
        st.info("Changed-file data is unavailable.")
        return
    if not changed_files:
        st.caption("No changed files were recorded.")
        return

    for changed in changed_files:
        if not isinstance(changed, dict):
            continue
        name = _pretty(changed.get("filename"))
        status = _pretty(changed.get("status"))
        additions = _pretty(changed.get("additions"))
        deletions = _pretty(changed.get("deletions"))
        with st.expander(f"{name} · {status} · +{additions} / −{deletions}"):
            patch = changed.get("patch")
            if isinstance(patch, str):
                st.code(patch or "Patch is empty.", language="diff")
            else:
                st.info("Patch is unavailable for this file.")


def _render_diagnosis(diagnosis: dict[str, Any]) -> None:
    category = str(diagnosis.get("category", "inconclusive")).replace("_", " ").title()
    confidence = str(diagnosis.get("confidence", "low")).upper()
    status = str(diagnosis.get("status", "inconclusive")).replace("_", " ").title()
    summary = str(diagnosis.get("summary", "No summary available."))

    support = diagnosis.get("supporting_evidence")
    contradictions = diagnosis.get("contradictory_evidence")
    missing = diagnosis.get("missing_evidence")
    support_count = len(support) if isinstance(support, list) else 0
    contradiction_count = len(contradictions) if isinstance(contradictions, list) else 0
    missing_count = len(missing) if isinstance(missing, list) else 0

    st.markdown('<div class="pr-section-label">Analysis result</div>', unsafe_allow_html=True)
    with st.container(border=True):
        result_col, confidence_col = st.columns([4.2, 1.15], gap="large")
        with result_col:
            st.markdown(
                f"""<div class="pr-diagnosis-panel">
                <div class="pr-diagnosis-kicker">Deterministic diagnosis</div>
                <div class="pr-diagnosis-category">{escape(category)}</div>
                <div class="pr-diagnosis-summary">{escape(summary)}</div>
                <div class="pr-diagnosis-status">{escape(status)} · root cause not confirmed</div>
                </div>""",
                unsafe_allow_html=True,
            )
        with confidence_col:
            st.metric("Confidence", confidence)
            st.caption("Evidence-weighted estimate; not confirmation.")

        count_cols = st.columns(3, gap="medium")
        with count_cols[0]:
            st.metric("Supporting evidence", support_count)
        with count_cols[1]:
            st.metric("Contradictory evidence", contradiction_count)
        with count_cols[2]:
            st.metric("Missing evidence", missing_count)

    _render_evidence_list("Supporting evidence", support, expanded=True)
    _render_evidence_list("Contradictory evidence", contradictions)

    with st.expander(f"Missing evidence ({missing_count})"):
        if not isinstance(missing, list):
            st.info("Missing-evidence section is unavailable.")
        elif not missing:
            st.caption("No missing evidence reported.")
        else:
            for item in missing:
                if not isinstance(item, dict):
                    continue
                path = escape(str(item.get("path", "Unknown path")))
                detail = escape(str(item.get("detail", "No detail available.")))
                st.markdown(f"**{path}**")
                st.write(detail)

    alternatives = diagnosis.get("alternative_hypotheses")
    alternative_count = len(alternatives) if isinstance(alternatives, list) else 0
    with st.expander(f"Alternative hypotheses ({alternative_count})"):
        if not isinstance(alternatives, list):
            st.info("Alternative hypotheses are unavailable.")
        elif not alternatives:
            st.caption("No alternative hypotheses reported.")
        else:
            for alternative in alternatives:
                if not isinstance(alternative, dict):
                    continue
                alt_category = str(alternative.get("category", "Unknown")).replace("_", " ").title()
                st.markdown(f"**{alt_category}**")
                st.caption("Supporting evidence")
                _render_evidence_rows(alternative.get("supporting_evidence"))

    st.markdown('<div class="pr-section-label">Human verification</div>', unsafe_allow_html=True)
    confirmation = diagnosis.get("confirmation")
    if isinstance(confirmation, dict):
        confirmation_status = _pretty(confirmation.get("status")).replace("_", " ").upper()
        confirmation_test = _pretty(confirmation.get("test"))
        st.markdown(
            f"""<div class="pr-confirm-panel">
            <div class="pr-confirm-label">Confirmation status</div>
            <div class="pr-confirm-status">{escape(confirmation_status)}</div>
            <div class="pr-confirm-text">{escape(confirmation_test)}</div>
            </div>""",
            unsafe_allow_html=True,
        )
    else:
        st.info("Confirmation guidance is unavailable.")

    with st.expander("Raw diagnosis JSON"):
        st.json(diagnosis, expanded=False)


def _render_bundle(bundle: dict[str, Any], diagnosis: dict[str, Any]) -> None:
    target = bundle.get("target_run")
    baseline = bundle.get("baseline_run")

    st.markdown(
        '<div class="pr-local-state">Evidence loaded locally · root cause not confirmed</div>',
        unsafe_allow_html=True,
    )

    st.markdown('<div class="pr-section-label">01 / Run comparison</div>', unsafe_allow_html=True)
    st.subheader("Last green vs. selected failure")
    st.caption(
        "The bundle identifies a selected failed target run; it does not include full run history "
        "to verify that this was the earliest red run."
    )
    baseline_col, target_col = st.columns(2, gap="medium")
    with baseline_col:
        _render_run_panel("Last green · baseline", baseline, baseline=True)
    with target_col:
        _render_run_panel("Selected red · target failure", target, baseline=False)

    st.markdown('<div class="pr-section-label">02 / Execution context</div>', unsafe_allow_html=True)
    st.subheader("Run metadata")
    fields = [
        ("Repository", bundle.get("repository")),
        ("Workflow", target.get("workflow_name") if isinstance(target, dict) else None),
        ("Branch", target.get("branch") if isinstance(target, dict) else None),
        ("Event", target.get("event") if isinstance(target, dict) else None),
    ]
    metadata_cols = st.columns(4, gap="small")
    for column, (label, value) in zip(metadata_cols, fields):
        with column:
            st.caption(label)
            st.markdown(f"**{_pretty(value)}**")

    for warning in bundle_warnings(bundle):
        st.info(warning)
    warnings = bundle.get("warnings")
    if isinstance(warnings, list) and warnings:
        with st.expander(f"Collector warnings ({len(warnings)})"):
            for warning in warnings:
                st.write(f"- {warning}")

    st.markdown('<div class="pr-section-label">03 / Failure detail</div>', unsafe_allow_html=True)
    st.subheader("Failed jobs and steps")
    _render_job_details(bundle)

    st.markdown('<div class="pr-section-label">04 / Code changes</div>', unsafe_allow_html=True)
    st.subheader("Changed files")
    _render_changed_files(bundle)

    st.markdown('<div class="pr-section-label">05 / Deterministic analysis</div>', unsafe_allow_html=True)
    _render_diagnosis(diagnosis)


# Sidebar: keep evidence selection visible without competing with the analysis.
st.sidebar.markdown('<div class="pr-wordmark">Pipeline <span>Replay</span></div>', unsafe_allow_html=True)
st.sidebar.markdown('<div class="pr-sidebar-note">GitHub Actions failure review</div>', unsafe_allow_html=True)
st.sidebar.markdown("#### Evidence source")
mode = st.sidebar.radio("Load evidence", ("Controlled demo", "Upload JSON"), index=0)
bundle = None

if mode == "Controlled demo":
    try:
        bundle = load_demo_bundle()
    except EvidenceLoadError as exc:
        st.error(str(exc))
else:
    uploaded = st.sidebar.file_uploader(
        "Evidence bundle (.json)",
        type=["json"],
        max_upload_size=25,
        help="Processed locally in memory; upload limit is 25 MB.",
    )
    if uploaded is not None:
        try:
            bundle = load_json_bytes(uploaded.getvalue(), max_bytes=MAX_UPLOAD_BYTES)
        except EvidenceLoadError as exc:
            st.error(str(exc))

if bundle is not None:
    st.sidebar.success("Loaded locally · not sent to an external service")
else:
    st.sidebar.caption("Choose a demo or upload one evidence JSON bundle.")

_render_header(bundle.get("repository") if isinstance(bundle, dict) else None)

if bundle is None:
    st.info("Choose the controlled demo or upload one evidence JSON bundle to begin.")
else:
    bundle_digest = sha256(
        json.dumps(bundle, sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()
    if st.session_state.get("diagnosis_bundle_digest") not in (None, bundle_digest):
        st.session_state.pop("diagnosis_result", None)

    action_col, details_col = st.columns([1.25, 4.75], gap="medium")
    with action_col:
        run_diagnosis = st.button(
            "Diagnose evidence",
            type="primary",
            use_container_width=True,
        )
    with details_col:
        character_count = len(json.dumps(bundle, ensure_ascii=False))
        st.caption(
            f"Schema {_pretty(bundle.get('schema_version'))} · "
            f"{character_count:,} characters · processed in memory"
        )

    if run_diagnosis:
        try:
            with st.spinner("Analyzing captured evidence..."):
                st.session_state["diagnosis_result"] = diagnose_bundle(bundle)
            st.session_state["diagnosis_source"] = mode
            st.session_state["diagnosis_bundle_digest"] = bundle_digest
        except (ValueError, TypeError, KeyError, AttributeError, RecursionError) as exc:
            st.error(f"The evidence bundle could not be diagnosed: {exc}")

    if st.session_state.get("diagnosis_source") != mode:
        st.session_state.pop("diagnosis_result", None)
    result = st.session_state.get("diagnosis_result")

    if result is None:
        target = bundle.get("target_run")
        target_id = target.get("id") if isinstance(target, dict) else None
        changed_files = bundle.get("changed_files")
        target_jobs = bundle.get("target_jobs")
        summary_cols = st.columns(3, gap="small")
        with summary_cols[0]:
            st.metric("Selected run", _pretty(target_id))
        with summary_cols[1]:
            st.metric("Changed files", len(changed_files) if isinstance(changed_files, list) else "—")
        with summary_cols[2]:
            st.metric("Target jobs", len(target_jobs) if isinstance(target_jobs, list) else "—")
        st.caption(
            "Evidence is ready. Run the deterministic analysis to inspect the comparison, "
            "code changes and failure logs."
        )
    else:
        _render_bundle(bundle, result)