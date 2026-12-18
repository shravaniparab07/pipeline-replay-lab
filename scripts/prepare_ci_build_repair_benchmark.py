"""Prepare a real-run CI Builds Repair diagnostic pilot.

The public dataset provides failing and later successful-fix commit SHAs.
For each sample, this script verifies matching GitHub Actions runs and
collects their real metadata/logs. The public fix diff is reversed so the
diagnosis engine sees the successful-fix code as the comparison baseline and
the failing commit as the target. This is a fix-pair pilot, not a historical
last-green-before-failure benchmark.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import random
import re
import sys
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from collector import EvidenceCollector, GitHubAPIError, GitHubClient, _job_summary, _run_summary  # noqa: E402

DATASET_NAME = "icmlbenchname/ci-builds-repair"
DATASET_SPLIT = "test"
DATASET_ROWS_URL = "https://datasets-server.huggingface.co/rows"
DATASET_URL = "https://huggingface.co/datasets/icmlbenchname/ci-builds-repair"
DEFAULT_OUTPUT = ROOT / ".benchmark" / "ci-builds-repair"


def fetch_dataset_rows() -> list[dict[str, Any]]:
    """Fetch the public dataset split without an additional Python package."""
    params = {
        "dataset": DATASET_NAME,
        "config": "default",
        "split": DATASET_SPLIT,
        "offset": 0,
        "length": 100,
    }
    request = Request(
        f"{DATASET_ROWS_URL}?{urlencode(params)}",
        headers={"User-Agent": "pipeline-replay-benchmark/0.1"},
    )
    try:
        with urlopen(request, timeout=45) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except (HTTPError, URLError, TimeoutError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Could not download public dataset metadata: {exc}") from exc

    rows = payload.get("rows")
    if not isinstance(rows, list):
        raise RuntimeError("Dataset API response did not contain a rows list.")
    return [
        item["row"]
        for item in rows
        if isinstance(item, dict) and isinstance(item.get("row"), dict)
    ]


def reverse_unified_patch(patch: str) -> str:
    """Reverse a fail-to-fix unified diff into a pass-to-fail diff."""
    reversed_lines: list[str] = []
    hunk = re.compile(r"^(@@ )-(\d+(?:,\d+)?) \+(\d+(?:,\d+)?)( @@.*)$")
    for line in patch.splitlines():
        match = hunk.match(line)
        if match:
            reversed_lines.append(
                f"{match.group(1)}-{match.group(3)} +{match.group(2)}{match.group(4)}"
            )
        elif line.startswith("+++") or line.startswith("---") or line.startswith("\\"):
            reversed_lines.append(line)
        elif line.startswith("+"):
            reversed_lines.append("-" + line[1:])
        elif line.startswith("-"):
            reversed_lines.append("+" + line[1:])
        else:
            reversed_lines.append(line)
    return "\n".join(reversed_lines)


def normalize_step_name(raw_name: str) -> tuple[str, str]:
    """Return the job name and clean step label from a dataset step path."""
    normalized = raw_name.replace("\\", "/")
    if "/" in normalized:
        job_name, step_path = normalized.split("/", 1)
    else:
        job_name, step_path = "Failed job", normalized
    step_name = step_path.rsplit("/", 1)[-1]
    step_name = re.sub(r"^\d+[_ .-]*", "", step_name)
    if step_name.lower().endswith(".txt"):
        step_name = step_name[:-4]
    step_name = step_name.replace("_", " ").strip() or "Failed step"
    return job_name or "Failed job", step_name


def _list_runs_for_sha(client: GitHubClient, repository: str, sha: str) -> list[dict[str, Any]]:
    result = client._api_get(
        f"/repos/{repository}/actions/runs",
        {"head_sha": sha, "per_page": 100, "page": 1},
    )
    runs = result.get("workflow_runs", [])
    return [run for run in runs if isinstance(run, dict)]


def find_matching_run(
    client: GitHubClient,
    repository: str,
    *,
    sha: str,
    conclusion: str,
    workflow_name: str,
    branch: str,
) -> dict[str, Any] | None:
    """Find a real workflow run for one dataset commit."""
    matches = [
        run
        for run in _list_runs_for_sha(client, repository, sha)
        if run.get("head_sha") == sha
        and run.get("conclusion") == conclusion
        and run.get("name") == workflow_name
        and run.get("head_branch") == branch
    ]
    if not matches:
        return None
    matches.sort(key=lambda run: str(run.get("created_at") or ""), reverse=True)
    return matches[0]


def _summary_jobs(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [_job_summary(row) for row in rows if isinstance(row, dict)]


def _collect_pair(
    row: dict[str, Any],
    client: GitHubClient,
    output_dir: Path,
) -> tuple[dict[str, Any] | None, str | None]:
    benchmark_id = row.get("id")
    repository = f"{row.get('repo_owner')}/{row.get('repo_name')}"
    failed_sha = row.get("sha_fail")
    success_sha = row.get("sha_success")
    workflow_name = row.get("workflow_name")
    branch = row.get("head_branch")
    workflow_path = row.get("workflow_path")

    required = (repository, failed_sha, success_sha, workflow_name, branch, workflow_path)
    if not all(isinstance(value, str) and value for value in required):
        return None, "dataset row is missing repository, commit, branch, or workflow metadata"

    try:
        failed_run = find_matching_run(
            client, repository, sha=failed_sha, conclusion="failure",
            workflow_name=workflow_name, branch=branch,
        )
        success_run = find_matching_run(
            client, repository, sha=success_sha, conclusion="success",
            workflow_name=workflow_name, branch=branch,
        )
    except (GitHubAPIError, KeyError, ValueError, TypeError) as exc:
        return None, f"GitHub run lookup failed: {exc}"

    if failed_run is None:
        return None, "no failed GitHub Actions run found for sha_fail"
    if success_run is None:
        return None, "no successful GitHub Actions run found for sha_success"
    if (
        failed_run.get("workflow_id") != success_run.get("workflow_id")
        or failed_run.get("event") != success_run.get("event")
        or failed_run.get("head_branch") != success_run.get("head_branch")
    ):
        return None, "failed and successful workflow runs do not share workflow ID, event, and branch"

    try:
        bundle = EvidenceCollector(client, repository).collect(int(failed_run["id"]))
        if (bundle.get("target_run") or {}).get("head_sha") != failed_sha:
            return None, "collector target commit does not match dataset sha_fail"
        passed_jobs_raw = client.get_jobs(repository, int(success_run["id"]))
        compare = client.compare_commits(repository, failed_sha, success_sha)
    except (GitHubAPIError, KeyError, ValueError, TypeError) as exc:
        return None, f"evidence collection failed: {exc}"

    target_jobs = bundle.get("target_jobs")
    failed_logs = bundle.get("failed_job_logs")
    if not isinstance(target_jobs, list) or not any(
        isinstance(job, dict) and job.get("conclusion") in {"failure", "timed_out"}
        for job in target_jobs
    ):
        return None, "collector did not capture a failed target job"
    if not isinstance(failed_logs, list) or not failed_logs:
        return None, "collector did not capture failed-job logs"

    baseline_names = {
        job.get("name") for job in passed_jobs_raw
        if isinstance(job, dict) and job.get("conclusion") == "success"
    }
    failed_names = {
        job.get("name") for job in target_jobs
        if isinstance(job, dict) and job.get("conclusion") in {"failure", "timed_out"}
    }
    if not (baseline_names & failed_names):
        return None, "no successful paired job has the same name as a failed target job"

    changed_files = []
    for item in compare.get("files", [])[:100]:
        if not isinstance(item, dict):
            continue
        patch = item.get("patch")
        changed_files.append({
            "filename": item.get("filename"),
            "status": item.get("status"),
            "additions": item.get("deletions"),
            "deletions": item.get("additions"),
            "patch": reverse_unified_patch(patch) if isinstance(patch, str) else None,
        })
    if not changed_files:
        return None, "GitHub commit comparison returned no changed files"

    baseline_content = None
    target_content = None
    workflow_warning = None
    try:
        baseline_content = client.get_file_content(repository, workflow_path, success_sha)
        target_content = client.get_file_content(repository, workflow_path, failed_sha)
    except (GitHubAPIError, KeyError, ValueError) as exc:
        workflow_warning = f"Could not fetch both paired workflow versions: {exc}"

    bundle["baseline_run"] = _run_summary(success_run)
    bundle["baseline_jobs"] = _summary_jobs(passed_jobs_raw)
    bundle["changed_files"] = changed_files
    bundle["comparison_summary"] = {
        "status": compare.get("status"),
        "ahead_by": compare.get("ahead_by"),
        "behind_by": compare.get("behind_by"),
        "total_commits": compare.get("total_commits"),
    }
    bundle["workflow_config"] = {
        "path": workflow_path,
        "baseline_sha": success_sha,
        "target_sha": failed_sha,
        "baseline_content": baseline_content,
        "target_content": target_content,
        "baseline_sha256": None,
        "target_sha256": None,
        "changed_between_runs": (
            baseline_content != target_content
            if baseline_content is not None and target_content is not None
            else None
        ),
    }
    warnings = bundle.get("warnings")
    if not isinstance(warnings, list):
        warnings = []
    warnings.append(
        "Benchmark baseline is the paired successful fix run and may postdate the failed target; "
        "this is not the collector's historical last-green-before-failure selection."
    )
    if workflow_warning:
        warnings.append(workflow_warning)
    bundle["warnings"] = warnings
    bundle["benchmark_context"] = {
        "dataset": DATASET_NAME,
        "dataset_row_id": benchmark_id,
        "pair_type": "failed_commit_then_successful_fix_commit",
        "baseline_sha": success_sha,
        "target_sha": failed_sha,
        "diff_direction": "The public fail-to-fix diff was reversed to represent successful-fix baseline to failing target.",
        "real_run_metadata": True,
        "real_failed_and_successful_jobs": True,
    }

    safe_repo = re.sub(r"[^A-Za-z0-9._-]+", "-", repository)
    bundle_dir = output_dir / "bundles"
    bundle_dir.mkdir(parents=True, exist_ok=True)
    bundle_path = bundle_dir / f"{benchmark_id}-{safe_repo}.json"
    bundle_path.write_text(
        json.dumps(bundle, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    return {
        "benchmark_id": str(benchmark_id),
        "repository": repository,
        "workflow_name": workflow_name,
        "branch": branch,
        "failed_sha": failed_sha,
        "success_sha": success_sha,
        "failed_run_id": failed_run.get("id"),
        "success_run_id": success_run.get("id"),
        "dataset_commit_date": row.get("commit_date"),
        "difficulty_descriptor": row.get("difficulty"),
        "bundle_path": str(bundle_path.relative_to(output_dir)),
        "pair_verified": True,
    }, None


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Collect a real-run CI Builds Repair diagnostic pilot."
    )
    parser.add_argument("--limit", type=int, default=10, help="Maximum dataset rows to attempt.")
    parser.add_argument("--seed", type=int, default=20261218)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()

    if args.limit < 1:
        parser.error("--limit must be at least 1")
    token = os.getenv("GITHUB_TOKEN") or os.getenv("GH_TOKEN")
    if not token:
        parser.error("Set GITHUB_TOKEN or GH_TOKEN with Actions: read and Contents: read access.")

    try:
        rows = fetch_dataset_rows()
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    rows = [row for row in rows if row.get("language") == "Python"]
    rows.sort(key=lambda row: int(row.get("id", 0)))
    sample = random.Random(args.seed).sample(rows, min(args.limit, len(rows)))

    args.output.mkdir(parents=True, exist_ok=True)
    client = GitHubClient(token)
    collected = []
    skipped = []
    for index, row in enumerate(sample, start=1):
        item, reason = _collect_pair(row, client, args.output)
        benchmark_id = str(row.get("id", "unknown"))
        if item is None:
            skipped.append({"benchmark_id": benchmark_id, "reason": reason or "unknown failure"})
        else:
            collected.append(item)
        print(f"[{index}/{len(sample)}] row {benchmark_id}: {'collected' if item else 'skipped'}")

    manifest = {
        "dataset": DATASET_NAME,
        "dataset_split": DATASET_SPLIT,
        "dataset_url": DATASET_URL,
        "dataset_rows_available": len(rows),
        "sampling": {
            "seed": args.seed,
            "requested_limit": args.limit,
            "attempted_count": len(sample),
        },
        "method": (
            "Each case is retained only when the failed commit and its later successful fix commit "
            "both map to real GitHub Actions workflow runs for the same workflow, branch, and event; "
            "their real jobs are collected and matched, and failed-job logs are available. "
            "The fix diff is reversed so the diagnosis engine sees the failure-introducing side."
        ),
        "temporal_caveat": (
            "The successful baseline is the paired post-failure fix run, not an earlier last-green run. "
            "This measures failure diagnosis on verified fix pairs, not historical run-selection accuracy."
        ),
        "items": collected,
        "skipped": skipped,
    }
    (args.output / "manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    labels_path = args.output / "labels-template.csv"
    with labels_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=[
                "benchmark_id", "gold_category", "label_confidence",
                "label_basis", "annotator_notes",
            ],
        )
        writer.writeheader()
        for item in collected:
            writer.writerow({
                "benchmark_id": item["benchmark_id"],
                "gold_category": "",
                "label_confidence": "",
                "label_basis": "",
                "annotator_notes": "",
            })

    print()
    print(f"Dataset Python rows: {len(rows)}")
    print(f"Attempted: {len(sample)}")
    print(f"Collected with verified real run pairs: {len(collected)}")
    print(f"Skipped: {len(skipped)}")
    print(f"Manifest: {args.output / 'manifest.json'}")
    print(f"Annotation template: {labels_path}")
    print("No accuracy score has been calculated; labels require independent review.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
