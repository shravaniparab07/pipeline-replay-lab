"""Normalize the public CI Builds Repair dataset for diagnosis evaluation.

The dataset preserves real failed-step logs and fail-to-fix diffs, but does
not preserve GitHub Actions run IDs or full job metadata. This adapter creates
explicitly synthetic structural identifiers, leaves unavailable baseline-job
evidence missing, and reverses each fix diff into a pass-to-fail source diff.
It does not claim to recreate an original GitHub Actions evidence bundle.
"""

from __future__ import annotations

import argparse
import csv
import json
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

DATASET_NAME = "icmlbenchname/ci-builds-repair"
DATASET_SPLIT = "test"
DATASET_ROWS_URL = "https://datasets-server.huggingface.co/rows"
DATASET_URL = "https://huggingface.co/datasets/icmlbenchname/ci-builds-repair"
DEFAULT_OUTPUT = ROOT / ".benchmark" / "ci-builds-repair"


def fetch_dataset_rows() -> list[dict[str, Any]]:
    """Fetch the public dataset split without an additional Python package."""
    payload = None
    last_error: Exception | None = None
    # The dataset card and viewer metadata have used both names across releases.
    for config in ("default", "python"):
        params = {
            "dataset": DATASET_NAME,
            "config": config,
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
                candidate = json.loads(response.read().decode("utf-8"))
            candidate_rows = candidate.get("rows")
            if isinstance(candidate_rows, list) and candidate_rows:
                payload = candidate
                break
            last_error = RuntimeError(f"Dataset config {config!r} returned no rows.")
        except (HTTPError, URLError, TimeoutError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            last_error = exc

    if payload is None:
        raise RuntimeError(f"Could not download public dataset metadata: {last_error}")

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


def parse_changed_file_patches(diff: str, changed_files: list[Any]) -> list[dict[str, Any]]:
    """Extract per-file diffs and reverse the patch direction."""
    blocks: list[list[str]] = []
    current: list[str] | None = None
    for line in diff.splitlines():
        if line.startswith("diff --git "):
            if current is not None:
                blocks.append(current)
            current = [line]
        elif current is not None:
            current.append(line)
    if current is not None:
        blocks.append(current)

    patches: dict[str, str | None] = {}
    for block in blocks:
        filename = None
        for line in block:
            if line.startswith("+++ b/"):
                filename = line[6:]
                break
        if filename is None:
            for line in block:
                if line.startswith("--- a/"):
                    filename = line[6:]
                    break
        if not filename:
            continue
        hunk_index = next(
            (index for index, line in enumerate(block) if line.startswith("@@ ")),
            None,
        )
        patch = (
            reverse_unified_patch("\n".join(block[hunk_index:]))
            if hunk_index is not None
            else None
        )
        patches[filename] = patch

    result = []
    for filename in changed_files:
        if not isinstance(filename, str):
            continue
        result.append({
            "filename": filename,
            "status": None,
            "additions": None,
            "deletions": None,
            "patch": patches.get(filename),
        })
    return result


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


def build_normalized_bundle(row: dict[str, Any]) -> dict[str, Any]:
    """Build a benchmark-only evidence bundle with synthetic structural keys."""
    dataset_id = str(row.get("id"))
    repository = f"{row.get('repo_owner')}/{row.get('repo_name')}"
    branch = row.get("head_branch") or "unknown"
    workflow_name = row.get("workflow_name") or "Unknown workflow"
    workflow_path = row.get("workflow_path")
    failed_sha = row.get("sha_fail")
    success_sha = row.get("sha_success")
    workflow_id = f"dataset-workflow:{workflow_path or workflow_name}"

    grouped: dict[str, dict[str, Any]] = {}
    logs = row.get("logs")
    if isinstance(logs, list):
        for item in logs:
            if not isinstance(item, dict):
                continue
            raw_step = item.get("step_name")
            content = item.get("log")
            if not isinstance(raw_step, str) or not isinstance(content, str):
                continue
            job_name, step_name = normalize_step_name(raw_step)
            group = grouped.setdefault(job_name, {"steps": [], "sections": []})
            if step_name not in group["steps"]:
                group["steps"].append(step_name)
            group["sections"].append(f"--- {step_name} ---\n{content}")

    target_jobs = []
    failed_job_logs = []
    for index, (job_name, group) in enumerate(sorted(grouped.items())):
        job_id = f"benchmark-target-{dataset_id}-{index}"
        target_jobs.append({
            "id": job_id,
            "name": job_name,
            "status": None,
            "conclusion": "failure",
            "steps": [
                {
                    "number": step_index + 1,
                    "name": step_name,
                    "status": None,
                    "conclusion": "failure",
                }
                for step_index, step_name in enumerate(group["steps"])
            ],
        })
        failed_job_logs.append({
            "job_id": job_id,
            "job_name": job_name,
            "content": "\n".join(group["sections"]),
            "truncated": False,
        })

    event = "dataset-pair"
    return {
        "schema_version": "0.1",
        "generated_at": None,
        "repository": repository,
        "target_run": {
            "id": f"dataset-failed-{dataset_id}",
            "workflow_id": workflow_id,
            "workflow_name": workflow_name,
            "branch": branch,
            "head_sha": failed_sha,
            "event": event,
            "status": None,
            "conclusion": "failure",
            "created_at": row.get("commit_date"),
        },
        "baseline_run": {
            "id": f"dataset-success-{dataset_id}",
            "workflow_id": workflow_id,
            "workflow_name": workflow_name,
            "branch": branch,
            "head_sha": success_sha,
            "event": event,
            "status": None,
            "conclusion": "success",
            "created_at": None,
        },
        "target_jobs": target_jobs,
        # Baseline job-level outcomes are not present in the public dataset.
        # Leave this empty so application-regression rules cannot invent them.
        "baseline_jobs": [],
        "workflow_config": {
            "path": workflow_path,
            "baseline_sha": success_sha,
            "target_sha": failed_sha,
            "baseline_content": None,
            "target_content": row.get("workflow"),
            "baseline_sha256": None,
            "target_sha256": None,
            "changed_between_runs": None,
        },
        "comparison_summary": None,
        "changed_files": parse_changed_file_patches(
            row.get("diff") if isinstance(row.get("diff"), str) else "",
            row.get("changed_files") if isinstance(row.get("changed_files"), list) else [],
        ),
        "failed_job_logs": failed_job_logs,
        "warnings": [
            "This is a normalized research-dataset bundle, not an original collector output.",
            "Run IDs and job IDs are synthetic identifiers derived from the dataset row.",
            "The public dataset does not preserve baseline job outcomes; baseline_jobs is intentionally empty.",
            "The successful fix commit is post-failure and must not be described as an earlier last-green run.",
            "Workflow baseline content is unavailable in the dataset; workflow-change diagnosis may abstain.",
        ],
        "benchmark_context": {
            "dataset": DATASET_NAME,
            "dataset_row_id": row.get("id"),
            "pair_type": "failed_commit_then_successful_fix_commit",
            "baseline_sha": success_sha,
            "target_sha": failed_sha,
            "diff_direction": "The public fail-to-fix diff was reversed to represent successful-fix baseline to failing target.",
            "run_ids_synthetic": True,
            "job_ids_synthetic": True,
            "baseline_job_outcomes_available": False,
            "workflow_baseline_available": False,
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Prepare a normalized CI Builds Repair diagnostic pilot."
    )
    parser.add_argument("--limit", type=int, default=10, help="Maximum dataset rows to sample.")
    parser.add_argument("--seed", type=int, default=20261218)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()

    if args.limit < 1:
        parser.error("--limit must be at least 1")
    try:
        rows = fetch_dataset_rows()
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        return 1

    rows = [row for row in rows if row.get("language") == "Python"]
    rows.sort(key=lambda row: int(row.get("id", 0)))
    sample = random.Random(args.seed).sample(rows, min(args.limit, len(rows)))

    args.output.mkdir(parents=True, exist_ok=True)
    items = []
    skipped = []
    for row in sample:
        bundle = build_normalized_bundle(row)
        benchmark_id = str(row.get("id"))
        if not bundle["failed_job_logs"]:
            skipped.append({"benchmark_id": benchmark_id, "reason": "no preserved failed-step logs"})
            continue
        if not bundle["changed_files"]:
            skipped.append({"benchmark_id": benchmark_id, "reason": "no changed-file diff metadata"})
            continue

        safe_repo = re.sub(r"[^A-Za-z0-9._-]+", "-", bundle["repository"])
        bundle_dir = args.output / "bundles"
        bundle_dir.mkdir(parents=True, exist_ok=True)
        bundle_path = bundle_dir / f"{benchmark_id}-{safe_repo}.json"
        bundle_path.write_text(
            json.dumps(bundle, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        items.append({
            "benchmark_id": benchmark_id,
            "repository": bundle["repository"],
            "workflow_name": bundle["target_run"]["workflow_name"],
            "branch": bundle["target_run"]["branch"],
            "failed_sha": bundle["target_run"]["head_sha"],
            "success_sha": bundle["baseline_run"]["head_sha"],
            "dataset_commit_date": row.get("commit_date"),
            "difficulty_descriptor": row.get("difficulty"),
            "bundle_path": str(bundle_path.relative_to(args.output)),
            "run_metadata_synthetic": True,
        })
        print(f"Prepared dataset row {benchmark_id}: {bundle['repository']}")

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
            "Real preserved failed-step logs, workflow text, commit SHAs, and source diffs are "
            "normalized into the Pipeline Replay evidence shape. Run/job identifiers are synthetic; "
            "baseline job outcomes and baseline workflow content are left unavailable rather than inferred."
        ),
        "temporal_caveat": (
            "The successful baseline is the paired post-failure fix commit, not an earlier last-green run. "
            "This pilot evaluates diagnosis on verified fix-pair evidence, not historical run-selection accuracy."
        ),
        "items": items,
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
        for item in items:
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
    print(f"Prepared: {len(items)}")
    print(f"Skipped: {len(skipped)}")
    print(f"Manifest: {args.output / 'manifest.json'}")
    print(f"Annotation template: {labels_path}")
    print("No accuracy score has been calculated; labels require independent review.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
