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

from evidence_trace import build_regression_trace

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
:root { color-scheme: dark; }
.stApp,
[data-testid="stAppViewContainer"] {
    background:
        radial-gradient(ellipse at 80% -15%, rgba(139, 92, 246, .22), transparent 42%),
        linear-gradient(180deg, #100d1c 0%, #0b0914 100%);
    color: #e7edf6;
}
[data-testid="stHeader"] { background: transparent; }
[data-testid="stSidebar"] {
    background: #120e20;
    border-right: 1px solid #302442;
}
[data-testid="stSidebar"] > div:first-child { background: transparent; }
.block-container {
    max-width: 1420px;
    padding: 2rem 2.25rem 4rem;
}
h1, h2, h3 { color: #f5efff !important; letter-spacing: -.025em; }
h2 { font-size: 1.35rem !important; margin-top: 1.6rem !important; }
h3 { font-size: 1.05rem !important; }
p, label, [data-testid="stMarkdownContainer"] { color: #e4ddef; }
small, .stCaption, [data-testid="stCaptionContainer"] { color: #ac9bc2 !important; }
[data-testid="stSidebar"] h2 { font-size: 1.05rem !important; letter-spacing: -.01em; }
[data-testid="stSidebar"] [data-testid="stMarkdownContainer"] p { color: #b7c6d8; }
.stRadio [role="radiogroup"] { gap: .4rem; }
.stRadio [role="radio"] { padding: .25rem .1rem; }
.stButton > button {
    border: 1px solid #8b5cf6;
    border-radius: 10px;
    background: linear-gradient(135deg, #8b5cf6, #6d28d9);
    color: #f7fbff;
    font-weight: 700;
    min-height: 2.8rem;
    transition: transform .15s ease, border-color .15s ease, filter .15s ease;
}
.stButton > button:hover {
    border-color: #d8c4ff;
    color: white;
    filter: brightness(1.08);
    transform: translateY(-1px);
}
.stButton > button:focus { box-shadow: 0 0 0 .18rem rgba(167, 139, 250, .28); }
[data-testid="stExpander"] {
    border: 1px solid #392b51;
    border-radius: 12px;
    background: rgba(28, 20, 44, .82);
    overflow: hidden;
}
[data-testid="stExpander"] summary { color: #f1e8ff; font-weight: 650; }
[data-testid="stExpander"] summary:hover { color: #c4a7ff; }
div[data-testid="stMetric"] {
    border: 1px solid #403052;
    border-radius: 12px;
    background: linear-gradient(145deg, rgba(35, 25, 53, .96), rgba(21, 15, 33, .96));
    padding: .9rem 1rem;
}
[data-testid="stMetricLabel"] { color: #9eb1c8 !important; }
[data-testid="stMetricValue"] { color: #edf6ff !important; }
[data-testid="stCodeBlock"] {
    border: 1px solid #403052;
    border-radius: 9px;
}
[data-testid="stVerticalBlockBorderWrapper"] {
    border-color: #403052 !important;
    border-radius: 14px;
    background: rgba(25, 17, 39, .68);
}
[data-testid="stFileUploader"] {
    border: 1px dashed #7556a6;
    border-radius: 12px;
    background: rgba(54, 35, 80, .30);
}
hr { border-color: #403052 !important; }
.pr-hero {
    position: relative;
    overflow: hidden;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 1.5rem;
    padding: 1.55rem 1.7rem;
    margin: .2rem 0 1.25rem;
    border: 1px solid #594174;
    border-radius: 18px;
    background:
        radial-gradient(circle at 90% 10%, rgba(168, 85, 247, .28), transparent 32%),
        linear-gradient(120deg, #27183d 0%, #1b1230 58%, #2b1745 100%);
    box-shadow: 0 16px 42px rgba(0, 0, 0, .16);
}
.pr-hero:after {
    content: "";
    position: absolute;
    width: 220px;
    height: 220px;
    right: -92px;
    bottom: -150px;
    border: 1px solid rgba(196, 181, 253, .20);
    border-radius: 50%;
    box-shadow: 0 0 0 22px rgba(196, 181, 253, .045), 0 0 0 46px rgba(196, 181, 253, .03);
    pointer-events: none;
}
.pr-brand {
    display: flex;
    align-items: center;
    gap: 1rem;
    min-width: 0;
}
.pr-brand-mark {
    display: grid;
    place-items: center;
    flex: 0 0 52px;
    width: 52px;
    height: 52px;
    border: 1px solid rgba(196, 181, 253, .58);
    border-radius: 15px;
    background: linear-gradient(145deg, #8b5cf6, #5b21b6);
    color: #fbf7ff;
    font-size: 1.05rem;
    font-weight: 850;
    letter-spacing: -.08em;
    box-shadow: 0 7px 22px rgba(0, 0, 0, .2);
}
.pr-kicker {
    color: #c4a7ff;
    font-size: .68rem;
    font-weight: 800;
    letter-spacing: .17em;
    text-transform: uppercase;
    margin-bottom: .35rem;
}
.pr-hero-title {
    color: #f1f6fc;
    font-size: 2rem;
    line-height: 1.08;
    font-weight: 800;
    letter-spacing: -.055em;
}
.pr-hero-subtitle {
    color: #aabbd0;
    margin-top: .45rem;
    font-size: .94rem;
}
.pr-hero-meta {
    position: relative;
    z-index: 1;
    display: flex;
    flex-direction: column;
    align-items: flex-end;
    gap: .55rem;
    color: #afc1d4;
    font-size: .78rem;
    text-align: right;
}
.pr-chip {
    display: inline-flex;
    align-items: center;
    gap: .35rem;
    border: 1px solid #674b8c;
    border-radius: 999px;
    padding: .34rem .7rem;
    color: #e0cfff;
    background: rgba(109, 40, 217, .24);
    font-size: .68rem;
    font-weight: 800;
    letter-spacing: .08em;
    text-transform: uppercase;
    white-space: nowrap;
}
.pr-repo {
    color: #c8bddb;
    overflow-wrap: anywhere;
    max-width: 250px;
}
.pr-load-strip {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 1rem;
    padding: .85rem 1rem;
    margin-bottom: 1rem;
    border: 1px solid #5c427d;
    border-radius: 11px;
    background: rgba(87, 50, 128, .24);
    color: #e4d6ff;
    font-size: .87rem;
}
.pr-load-strip strong { color: #f5edff; }
.pr-load-meta { color: #bda9df; font-size: .78rem; }
.pr-empty {
    padding: 1.5rem;
    border: 1px solid #403052;
    border-radius: 15px;
    background: linear-gradient(145deg, rgba(35, 23, 53, .94), rgba(18, 12, 29, .94));
}
.pr-empty-title { color: #edf4fc; font-size: 1.08rem; font-weight: 750; margin-bottom: .35rem; }
.pr-empty-copy { color: #b6a7cc; font-size: .9rem; }
.pr-alert {
    display: flex;
    align-items: flex-start;
    gap: .75rem;
    padding: .9rem 1.05rem;
    margin: .2rem 0 1.25rem;
    border: 1px solid #806132;
    border-radius: 12px;
    background: linear-gradient(100deg, rgba(91, 63, 25, .32), rgba(54, 43, 28, .22));
    color: #f2d9a8;
}
.pr-alert-dot {
    flex: 0 0 9px;
    height: 9px;
    margin-top: .35rem;
    border-radius: 50%;
    background: #f0b65e;
    box-shadow: 0 0 0 4px rgba(240, 182, 94, .12);
}
.pr-alert strong { color: #ffe4b5; }
.pr-section-kicker {
    color: #c4a7ff;
    font-size: .68rem;
    font-weight: 800;
    letter-spacing: .15em;
    text-transform: uppercase;
    margin-bottom: .35rem;
}
.pr-run-card {
    min-height: 142px;
    padding: 1rem 1.1rem;
    border: 1px solid #49365f;
    border-left: 3px solid #60c6a0;
    border-radius: 13px;
    background: linear-gradient(145deg, rgba(37, 26, 56, .96), rgba(22, 15, 35, .96));
}
.pr-run-card-top {
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: .7rem;
    margin-bottom: .8rem;
}
.pr-run-label {
    color: #9db0c6;
    font-size: .72rem;
    font-weight: 750;
    letter-spacing: .08em;
    text-transform: uppercase;
}
.pr-run-state {
    border: 1px solid #3a685a;
    border-radius: 999px;
    padding: .2rem .55rem;
    color: #9fe0bd;
    background: rgba(30, 105, 76, .18);
    font-size: .67rem;
    font-weight: 800;
    text-transform: uppercase;
}
.pr-run-state.red {
    border-color: #75494b;
    color: #ffb0a3;
    background: rgba(131, 54, 54, .18);
}
.pr-run-title { color: #eef5fc; font-size: 1.25rem; font-weight: 800; letter-spacing: -.035em; }
.pr-run-details { color: #c4b7d9; font-size: .84rem; margin-top: .3rem; }
.pr-run-foot {
    color: #9787af;
    font-size: .7rem;
    margin-top: .7rem;
    overflow-wrap: anywhere;
}
.pr-info-card {
    min-height: 85px;
    padding: .75rem .85rem;
    border: 1px solid #403052;
    border-radius: 11px;
    background: rgba(31, 21, 47, .86);
}
.pr-info-label {
    color: #b5a3d2;
    font-size: .69rem;
    font-weight: 800;
    letter-spacing: .09em;
    text-transform: uppercase;
}
.pr-info-value {
    color: #f3edff;
    font-size: .95rem;
    font-weight: 700;
    margin-top: .45rem;
    overflow-wrap: anywhere;
}
.pr-diagnosis {
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 1rem;
    padding: 1.2rem 1.3rem;
    border: 1px solid #65458d;
    border-radius: 13px;
    background:
        radial-gradient(circle at 90% 5%, rgba(168, 85, 247, .18), transparent 30%),
        linear-gradient(120deg, #2b1b43, #1b1230);
}
.pr-diagnosis-status {
    color: #d8c2ff;
    font-size: .68rem;
    font-weight: 850;
    letter-spacing: .12em;
    text-transform: uppercase;
}
.pr-category {
    color: #fcf9ff;
    font-size: 1.55rem;
    font-weight: 850;
    letter-spacing: -.045em;
    margin: .24rem 0 .35rem;
}
.pr-diagnosis-summary { color: #d0c2e3; font-size: .88rem; }
.pr-confidence {
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    min-width: 112px;
    min-height: 78px;
    border: 1px solid rgba(196, 181, 253, .38);
    border-radius: 11px;
    background: rgba(23, 13, 36, .48);
}
.pr-confidence-value { color: #e3d2ff; font-size: 1.25rem; font-weight: 850; }
.pr-confidence-label { color: #b6a2d4; font-size: .62rem; font-weight: 800; letter-spacing: .12em; }
.pr-evidence-head {
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: .8rem;
    margin: .2rem 0 .45rem;
}
.pr-evidence-head code {
    color: #d7c4ff;
    background: rgba(92, 54, 135, .26);
    border: 1px solid #5b437b;
    border-radius: 6px;
    padding: .2rem .45rem;
    overflow-wrap: anywhere;
}
.pr-evidence-line {
    color: #b0a0c8;
    font-size: .72rem;
    white-space: nowrap;
}
.pr-confirm {
    padding: 1rem 1.1rem;
    border: 1px solid #514065;
    border-radius: 12px;
    background: rgba(30, 20, 45, .82);
}
.pr-confirm-label {
    color: #8ea6be;
    font-size: .68rem;
    text-transform: uppercase;
    letter-spacing: .1em;
    font-weight: 800;
}
.pr-confirm-status {
    color: #f4d18e;
    font-size: .92rem;
    font-weight: 800;
    margin: .35rem 0;
}
.pr-confirm-text { color: #bccbd9; font-size: .85rem; }
@media (max-width: 900px) {
    .block-container { padding-left: 1rem; padding-right: 1rem; }
    .pr-hero { align-items: flex-start; flex-direction: column; }
    .pr-hero-meta { align-items: flex-start; text-align: left; }
    .pr-hero-title { font-size: 1.7rem; }
    .pr-diagnosis { align-items: flex-start; flex-direction: column; }
}
@media (max-width: 600px) {
    .pr-hero { padding: 1.1rem; }
    .pr-brand { align-items: flex-start; }
    .pr-brand-mark { width: 44px; height: 44px; flex-basis: 44px; }
    .pr-hero-title { font-size: 1.5rem; }
    .pr-load-strip { align-items: flex-start; flex-direction: column; }
}
</style>
""", unsafe_allow_html=True)


def _pretty(value: Any) -> str:
    if value is None or value == "":
        return "Not available"
    return str(value)


def _page_header(repository: Any = None) -> None:
    repo_html = (
        f"<div class='pr-repo'>{escape(str(repository))}</div>"
        if repository else "<div class='pr-repo'>GitHub Actions · Evidence review</div>"
    )
    st.markdown(
        f"""
        <div class="pr-hero">
          <div class="pr-brand">
            <div class="pr-brand-mark">PR</div>
            <div>
              <div class="pr-kicker">CI failure intelligence</div>
              <div class="pr-hero-title">Pipeline Replay</div>
              <div class="pr-hero-subtitle">Trace a failed workflow through evidence, not guesswork.</div>
            </div>
          </div>
          <div class="pr-hero-meta">
            <span class="pr-chip">Local · read-only analysis</span>
            {repo_html}
          </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def _run_card(label: str, run: Any, color: str, *, failed: bool = False) -> None:
    if not isinstance(run, dict):
        html = (
            "<div class='pr-run-card'>"
            f"<div class='pr-run-label'>{escape(label)}</div>"
            "<div class='pr-run-title'>Not available</div>"
            "<div class='pr-run-details'>Run metadata was not captured.</div></div>"
        )
        st.markdown(html, unsafe_allow_html=True)
        return

    title = (
        f"Run #{_pretty(run.get('run_number'))}"
        if run.get("run_number") is not None
        else f"Run {_pretty(run.get('id'))}"
    )
    conclusion = _pretty(run.get("conclusion"))
    state_class = "red" if failed else ""
    details = " · ".join(_pretty(run.get(key)) for key in ("workflow_name", "branch", "event"))
    run_id = escape(_pretty(run.get("id")))
    head_sha = escape(_pretty(run.get("head_sha")))
    created_at = escape(_pretty(run.get("created_at")))
    html = f"""
    <div class="pr-run-card" style="border-left-color:{color}">
      <div class="pr-run-card-top">
        <span class="pr-run-label">{escape(label)}</span>
        <span class="pr-run-state {state_class}">{escape(conclusion)}</span>
      </div>
      <div class="pr-run-title">{escape(title)}</div>
      <div class="pr-run-details">{escape(details)}</div>
      <div class="pr-run-foot">ID {run_id} &nbsp;·&nbsp; Commit {head_sha}<br>{created_at}</div>
    </div>
    """
    st.markdown(html, unsafe_allow_html=True)


def _evidence_list(title: str, rows: Any, *, expanded: bool = False) -> None:
    count = len(rows) if isinstance(rows, list) else 0
    with st.expander(f"{title} ({count})", expanded=expanded):
        if not isinstance(rows, list):
            st.info("Evidence section is unavailable in the diagnosis result.")
        elif not rows:
            st.caption("No evidence reported.")
        else:
            for evidence in rows:
                if not isinstance(evidence, dict):
                    continue
                display = evidence_display(evidence)
                path = escape(str(display["path"] or "Unknown path"))
                line_label = escape(str(display["line_label"]))
                st.markdown(
                    f"<div class='pr-evidence-head'><code>{path}</code>"
                    f"<span class='pr-evidence-line'>{line_label}</span></div>",
                    unsafe_allow_html=True,
                )
                st.code(str(display["excerpt"]), language=None)


def _info_card(label: str, value: Any) -> str:
    return (
        "<div class='pr-info-card'>"
        f"<div class='pr-info-label'>{escape(label)}</div>"
        f"<div class='pr-info-value'>{escape(_pretty(value))}</div>"
        "</div>"
    )


def _render_bundle(bundle: dict[str, Any], diagnosis: dict[str, Any]) -> None:
    target = bundle.get("target_run")
    baseline = bundle.get("baseline_run")

    st.markdown(
        "<div class='pr-alert'><span class='pr-alert-dot'></span>"
        "<div><strong>Suspected diagnosis · root cause not confirmed</strong><br>"
        "The analysis is evidence-backed, but confirmation requires a rerun.</div></div>",
        unsafe_allow_html=True,
    )

    st.markdown("<div class='pr-section-kicker'>01 / Run comparison</div>", unsafe_allow_html=True)
    st.subheader("Last green vs. selected failure")
    st.caption(
        "The bundle identifies a selected failed target run; it does not include full run history "
        "to verify that this was the earliest red run."
    )
    col_green, col_red = st.columns(2, gap="large")
    with col_green:
        _run_card("Last green · baseline", baseline, "#59c99a")
    with col_red:
        _run_card("Selected red · target failure", target, "#f18a7b", failed=True)

    st.markdown("<div class='pr-section-kicker'>02 / Execution context</div>", unsafe_allow_html=True)
    st.subheader("Run metadata")
    fields = [
        ("Repository", bundle.get("repository")),
        ("Workflow", target.get("workflow_name") if isinstance(target, dict) else None),
        ("Branch", target.get("branch") if isinstance(target, dict) else None),
        ("Event", target.get("event") if isinstance(target, dict) else None),
    ]
    metadata_cols = st.columns(4, gap="medium")
    for column, (label, value) in zip(metadata_cols, fields):
        with column:
            st.markdown(_info_card(label, value), unsafe_allow_html=True)

    for warning in bundle_warnings(bundle):
        st.info(warning)
    warnings = bundle.get("warnings")
    if isinstance(warnings, list) and warnings:
        with st.expander(f"Collector warnings ({len(warnings)})"):
            for warning in warnings:
                st.write(f"- {warning}")

    st.markdown("<div class='pr-section-kicker'>03 / Failure detail</div>", unsafe_allow_html=True)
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
            job_name = _pretty(job.get("name"))
            conclusion = _pretty(job.get("conclusion"))
            with st.expander(f"{job_name} · {conclusion}", expanded=True):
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
                        st.markdown(
                            f"**{escape(_pretty(step.get('name')))}** · "
                            f"<span style='color:#ff9d90'>{escape(_pretty(step.get('conclusion')))}</span>",
                            unsafe_allow_html=True,
                        )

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
                        for section_index, failed in enumerate(entry["failed_steps"], 1):
                            step_name = failed["step"].get("name")
                            if not isinstance(step_name, str):
                                continue
                            sections = match_log_sections(content, step_name)
                            for section_number, section in enumerate(sections, 1):
                                with st.expander(f"Exact log section · {step_name} · {section_number}"):
                                    st.caption(section["marker"])
                                    st.code("\n".join(section["lines"]) or "Section is empty.", language="text")

    st.markdown("<div class='pr-section-kicker'>04 / Code changes</div>", unsafe_allow_html=True)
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
            status = _pretty(changed.get("status"))
            additions = _pretty(changed.get("additions"))
            deletions = _pretty(changed.get("deletions"))
            with st.expander(f"{name} · {status} · +{additions} / −{deletions}"):
                patch = changed.get("patch")
                if isinstance(patch, str):
                    st.code(patch or "Patch is empty.", language="diff")
                else:
                    st.info("Patch is unavailable for this file.")

    st.markdown("<div class='pr-section-kicker'>05 / Deterministic analysis</div>", unsafe_allow_html=True)
    category = str(diagnosis.get("category", "inconclusive")).replace("_", " ").title()
    confidence = str(diagnosis.get("confidence", "low")).upper()
    status = str(diagnosis.get("status", "inconclusive")).replace("_", " ").title()
    summary = str(diagnosis.get("summary", "No summary available."))
    has_selected_hypothesis = diagnosis.get("status") == "suspected"
    support = diagnosis.get("supporting_evidence")
    contradictions = diagnosis.get("contradictory_evidence")
    missing = diagnosis.get("missing_evidence")
    support_count = len(support) if has_selected_hypothesis and isinstance(support, list) else "—"
    contradiction_count = len(contradictions) if has_selected_hypothesis and isinstance(contradictions, list) else "—"
    missing_count = len(missing) if has_selected_hypothesis and isinstance(missing, list) else "—"

    with st.container(border=True):
        st.markdown(
            f"""
            <div class="pr-diagnosis">
              <div>
                <div class="pr-diagnosis-status">{escape(status)} · suspected, not confirmed</div>
                <div class="pr-category">{escape(category)}</div>
                <div class="pr-diagnosis-summary">{escape(summary)}</div>
              </div>
              <div class="pr-confidence">
                <div class="pr-confidence-value">{escape(confidence)}</div>
                <div class="pr-confidence-label">CONFIDENCE</div>
              </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
        st.caption("The engine reports a suspected cause from captured evidence. It does not confirm root cause.")
        evidence_cols = st.columns(3, gap="medium")
        with evidence_cols[0]:
            st.metric("Selected support", support_count)
        with evidence_cols[1]:
            st.metric("Selected contradictions", contradiction_count)
        with evidence_cols[2]:
            st.metric("Selected missing", missing_count)
        st.caption(
            "These counts apply only to a selected hypothesis. If the result is inconclusive, "
            "review each rule separately below; evidence from different rules is never combined."
        )

    trace = build_regression_trace(bundle, diagnosis)
    if diagnosis.get("category") == "application_regression":
        st.markdown("<div class='pr-section-kicker'>06 / Evidence correlation</div>", unsafe_allow_html=True)
        st.subheader("Regression evidence chain")
        if trace is None:
            st.info(
                "A complete regression chain could not be assembled from the captured evidence. "
                "No ambiguous code-to-log or log-to-step relationship is inferred."
            )
        else:
            st.caption(
                "A deterministic sequence of captured evidence. Each stage retains its source path "
                "and original line reference."
            )
            with st.container(border=True):
                for index, step in enumerate(trace["steps"], 1):
                    number_col, detail_col = st.columns([0.35, 5], gap="small")
                    with number_col:
                        st.markdown(f"**{index:02d}**")
                    with detail_col:
                        st.markdown(f"**{step['title']}**")
                        st.write(step["detail"])
                        refs = step.get("evidence", [])
                        with st.expander(f"Inspect source evidence ({len(refs)})"):
                            for reference in refs:
                                display = evidence_display(reference)
                                st.caption(f"{display['path']} · {display['line_label']}")
                                st.code(str(display["excerpt"]), language=None)
            st.info(trace["interpretation"])
            st.caption(trace["limitation"])

    if has_selected_hypothesis:
        _evidence_list("Supporting evidence for selected hypothesis", support, expanded=True)
        _evidence_list("Contradictory evidence for selected hypothesis", contradictions)

        with st.expander(f"Missing evidence for selected hypothesis ({missing_count})"):
            if not isinstance(missing, list):
                st.info("Missing-evidence section is unavailable.")
            elif not missing:
                st.caption("No missing evidence reported.")
            else:
                for item in missing:
                    if isinstance(item, dict):
                        path = escape(str(item.get("path", "Unknown path")))
                        detail = escape(str(item.get("detail", "No detail available.")))
                        st.markdown(
                            f"<div class='pr-evidence-head'><code>{path}</code></div><p>{detail}</p>",
                            unsafe_allow_html=True,
                        )
    else:
        st.info(
            "No single hypothesis was selected. Evidence is kept separate in the "
            "alternative hypotheses and other rule evaluations below."
        )

    alternatives = diagnosis.get("alternative_hypotheses")
    alternative_count = len(alternatives) if isinstance(alternatives, list) else 0
    with st.expander(f"Alternative hypotheses ({alternative_count})"):
        if not isinstance(alternatives, list):
            st.info("Alternative hypotheses are unavailable.")
        elif not alternatives:
            st.caption("No other hypothesis met its evidence gate.")
        else:
            st.caption(
                "Each candidate has its own evidence. These findings are not counted as "
                "contradictions or missing evidence for the selected diagnosis."
            )
            for alternative in alternatives:
                if not isinstance(alternative, dict):
                    continue
                alt_category = escape(
                    str(alternative.get("category", "Unknown")).replace("_", " ").title()
                )
                alt_status = escape(
                    str(alternative.get("status", "alternative")).replace("_", " ").title()
                )
                st.markdown(f"**{alt_category}** · {alt_status}")
                _evidence_list(
                    "Supporting evidence for this hypothesis",
                    alternative.get("supporting_evidence"),
                )
                _evidence_list(
                    "Contradictory evidence for this hypothesis",
                    alternative.get("contradictory_evidence"),
                )
                alt_missing = alternative.get("missing_evidence")
                alt_missing_count = len(alt_missing) if isinstance(alt_missing, list) else 0
                with st.expander(f"Missing evidence for this hypothesis ({alt_missing_count})"):
                    if not isinstance(alt_missing, list):
                        st.info("Missing-evidence details are unavailable.")
                    elif not alt_missing:
                        st.caption("No missing evidence reported for this hypothesis.")
                    else:
                        for item in alt_missing:
                            if isinstance(item, dict):
                                path = escape(str(item.get("path", "Unknown path")))
                                detail = escape(str(item.get("detail", "No detail available.")))
                                st.markdown(
                                    f"<div class='pr-evidence-head'><code>{path}</code></div><p>{detail}</p>",
                                    unsafe_allow_html=True,
                                )

    hypothesis_reviews = diagnosis.get("hypothesis_reviews")
    unqualified_reviews = [
        item for item in hypothesis_reviews
        if isinstance(item, dict) and item.get("gate_met") is not True
    ] if isinstance(hypothesis_reviews, list) else []
    with st.expander(f"Other rule evaluations ({len(unqualified_reviews)})"):
        if not isinstance(hypothesis_reviews, list):
            st.info("Per-hypothesis evidence review is unavailable in this diagnosis result.")
        elif not unqualified_reviews:
            st.caption("Every evaluated rule met its evidence gate or was represented above.")
        else:
            st.caption(
                "These rules did not meet their evidence gate. Their evidence is shown separately "
                "to explain why they were not selected."
            )
            for review in unqualified_reviews:
                rule_category = escape(
                    str(review.get("category", "Unknown")).replace("_", " ").title()
                )
                st.markdown(f"**{rule_category}** · Did not meet evidence gate")
                _evidence_list(
                    "Rule-specific supporting evidence",
                    review.get("supporting_evidence"),
                )
                _evidence_list(
                    "Rule-specific contradictory evidence",
                    review.get("contradictory_evidence"),
                )
                rule_missing = review.get("missing_evidence")
                rule_missing_count = len(rule_missing) if isinstance(rule_missing, list) else 0
                with st.expander(f"Rule-specific missing evidence ({rule_missing_count})"):
                    if not isinstance(rule_missing, list):
                        st.info("Missing-evidence details are unavailable.")
                    elif not rule_missing:
                        st.caption("No missing evidence reported for this rule.")
                    else:
                        for item in rule_missing:
                            if isinstance(item, dict):
                                path = escape(str(item.get("path", "Unknown path")))
                                detail = escape(str(item.get("detail", "No detail available.")))
                                st.markdown(
                                    f"<div class='pr-evidence-head'><code>{path}</code></div><p>{detail}</p>",
                                    unsafe_allow_html=True,
                                )

    st.markdown("<div class='pr-section-kicker'>07 / Human confirmation</div>", unsafe_allow_html=True)
    st.subheader("Minimal confirmation step")
    confirmation = diagnosis.get("confirmation")
    if isinstance(confirmation, dict):
        confirmation_status = escape(_pretty(confirmation.get("status")).replace("_", " ").upper())
        confirmation_test = escape(_pretty(confirmation.get("test")))
        st.markdown(
            f"""
            <div class="pr-confirm">
              <div class="pr-confirm-label">Confirmation status</div>
              <div class="pr-confirm-status">{confirmation_status}</div>
              <div class="pr-confirm-text">{confirmation_test}</div>
            </div>
            """,
            unsafe_allow_html=True,
        )
    else:
        st.info("Confirmation guidance is unavailable.")

    with st.expander("Raw diagnosis JSON"):
        st.json(diagnosis, expanded=False)


st.sidebar.markdown("## Evidence source")
st.sidebar.caption("Choose a local demo or inspect a collected workflow bundle.")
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

if bundle is None:
    _page_header()
    st.markdown(
        """
        <div class="pr-empty">
          <div class="pr-empty-title">Start with a workflow evidence bundle</div>
          <div class="pr-empty-copy">
            Load the controlled example or upload a schema 0.1 JSON bundle.
            Pipeline Replay processes evidence locally and does not execute uploaded repository code.
          </div>
        </div>
        """,
        unsafe_allow_html=True,
    )
else:
    st.sidebar.success("Evidence loaded locally")
    bundle_digest = sha256(
        json.dumps(bundle, sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()
    if st.session_state.get("diagnosis_bundle_digest") not in (None, bundle_digest):
        st.session_state.pop("diagnosis_result", None)

    _page_header(bundle.get("repository"))
    bundle_char_count = len(json.dumps(bundle, ensure_ascii=False))
    st.markdown(
        f"""
        <div class="pr-load-strip">
          <div><strong>Evidence bundle ready</strong> · Loaded locally in memory</div>
          <div class="pr-load-meta">Schema {_pretty(bundle.get("schema_version"))} · {bundle_char_count:,} characters</div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    action_col, helper_col = st.columns([1.45, 4.5], gap="large")
    with action_col:
        run_diagnosis = st.button(
            "Diagnose evidence",
            type="primary",
            use_container_width=True,
        )
    with helper_col:
        st.markdown(
            "<div class='pr-empty-copy' style='padding:.55rem 0'>"
            "Run the local deterministic engine to compare the captured failure against its baseline, "
            "code changes and logs.</div>",
            unsafe_allow_html=True,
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
        target_status = target.get("conclusion") if isinstance(target, dict) else None
        changed_files = bundle.get("changed_files")
        target_jobs = bundle.get("target_jobs")
        summary_cols = st.columns(3, gap="medium")
        with summary_cols[0]:
            st.metric("Selected run", _pretty(target_id))
        with summary_cols[1]:
            st.metric("Changed files", len(changed_files) if isinstance(changed_files, list) else "—")
        with summary_cols[2]:
            st.metric("Target jobs", len(target_jobs) if isinstance(target_jobs, list) else "—")
        st.markdown(
            "<div class='pr-empty'>"
            "<div class='pr-empty-title'>Ready for evidence review</div>"
            "<div class='pr-empty-copy'>Select <strong>Diagnose evidence</strong> to generate a traceable, "
            "deterministic hypothesis. A suspected diagnosis is never presented as a confirmed root cause.</div>"
            "</div>",
            unsafe_allow_html=True,
        )
    else:
        _render_bundle(bundle, result)
