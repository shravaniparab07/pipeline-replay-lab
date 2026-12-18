"""Collect a reproducible BugSwarm pilot for Pipeline Replay.

Only exact BugSwarm fail/pass pairs are retained. Downloaded bundles stay local.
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

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from collector import EvidenceCollector, GitHubClient  # noqa: E402

DATASET_VERSION = "1.3.1"
DEFAULT_OUTPUT = ROOT / ".benchmark" / f"bugswarm-{DATASET_VERSION}"
API_FILTER = {
    "ci_service": "github",
    "status": "active",
    "lang": "Python",
    "is_error_pass": False,
    "reproduced": True,
    "reproducibility_status.status": "Reproducible",
    "reproduce_successes": {"$gt": 0},
}


def _safe_name(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "-", value).strip("-.")
    return cleaned or "artifact"


def _as_int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _job_by_id(rows: Any, job_id: int) -> dict[str, Any] | None:
    if not isinstance(rows, list):
        return None
    for row in rows:
        if isinstance(row, dict) and _as_int(row.get("id")) == job_id:
            return row
    return None


def _check_and_collect(
    artifact: dict[str, Any],
    collector: EvidenceCollector,
    output_dir: Path,
) -> tuple[dict[str, Any] | None, str | None]:
    image_tag = artifact.get("image_tag") or artifact.get("current_image_tag")
    repository = artifact.get("repo")
    failed = artifact.get("failed_job")
    passed = artifact.get("passed_job")
    if not isinstance(image_tag, str) or not image_tag:
        return None, "missing image_tag"
    if not isinstance(repository, str) or repository.count("/") != 1:
        return None, "missing or invalid repository slug"
    if not isinstance(failed, dict) or not isinstance(passed, dict):
        return None, "missing failed_job or passed_job metadata"

    failed_run_id = _as_int(failed.get("build_id"))
    passed_run_id = _as_int(passed.get("build_id"))
    failed_job_id = _as_int(failed.get("job_id"))
    passed_job_id = _as_int(passed.get("job_id"))
    if None in (failed_run_id, passed_run_id, failed_job_id, passed_job_id):
        return None, "missing numeric run or job ID"

    try:
        bundle = collector.collect(failed_run_id)
    except Exception as exc:  # One unavailable artifact must not abort the pilot.
        return None, f"collector error: {type(exc).__name__}: {exc}"

    target = bundle.get("target_run") or {}
    baseline = bundle.get("baseline_run") or {}
    if _as_int(target.get("id")) != failed_run_id:
        return None, "collector target run did not match BugSwarm failed build"
    if _as_int(baseline.get("id")) != passed_run_id:
        return None, "collector baseline did not exactly match BugSwarm passed build"

    failed_job = _job_by_id(bundle.get("target_jobs"), failed_job_id)
    passed_job = _job_by_id(bundle.get("baseline_jobs"), passed_job_id)
    if failed_job is None or failed_job.get("conclusion") not in {"failure", "timed_out"}:
        return None, "BugSwarm failed job was not present as a failed target job"
    if passed_job is None or passed_job.get("conclusion") != "success":
        return None, "BugSwarm passed job was not present as a successful baseline job"

    logs = bundle.get("failed_job_logs")
    if not isinstance(logs, list) or not any(
        isinstance(row, dict)
        and _as_int(row.get("job_id")) == failed_job_id
        and isinstance(row.get("content"), str)
        for row in logs
    ):
        return None, "BugSwarm failed job log was not captured"

    bundle_dir = output_dir / "bundles"
    bundle_dir.mkdir(parents=True, exist_ok=True)
    bundle_path = bundle_dir / f"{_safe_name(image_tag)}.json"
    bundle_path.write_text(
        json.dumps(bundle, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    classification = artifact.get("classification")
    classification = classification if isinstance(classification, dict) else {}
    reproducibility = artifact.get("reproducibility_status")
    reproducibility = reproducibility if isinstance(reproducibility, dict) else {}
    item = {
        "image_tag": image_tag,
        "repository": repository,
        "language": artifact.get("lang"),
        "ci_service": artifact.get("ci_service"),
        "dataset_status": artifact.get("status"),
        "reproducibility_status": reproducibility.get("status"),
        "reproduce_attempts": artifact.get("reproduce_attempts"),
        "reproduce_successes": artifact.get("reproduce_successes"),
        "failed_run_id": failed_run_id,
        "passed_run_id": passed_run_id,
        "failed_job_id": failed_job_id,
        "passed_job_id": passed_job_id,
        "patch_classification": {
            "build": classification.get("build"),
            "code": classification.get("code"),
            "test": classification.get("test"),
        },
        "exception_labels": classification.get("exceptions", []),
        "bundle_path": str(bundle_path.relative_to(output_dir)),
        "baseline_pair_verified": True,
    }
    return item, None


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Collect an exact-pair BugSwarm GitHub Actions pilot."
    )
    parser.add_argument("--limit", type=int, default=25, help="Maximum artifacts to attempt.")
    parser.add_argument("--seed", type=int, default=20261218, help="Deterministic sampling seed.")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()

    if args.limit < 1:
        parser.error("--limit must be at least 1.")

    github_token = os.getenv("GITHUB_TOKEN") or os.getenv("GH_TOKEN")
    if not github_token:
        parser.error("Set GITHUB_TOKEN or GH_TOKEN with Actions: read and Contents: read access.")

    bugswarm_token = os.getenv("BUGSWARM_API_TOKEN")
    try:
        from bugswarm.common.rest_api.database_api import DatabaseAPI
    except ImportError:
        print(
            "Missing optional benchmark dependency. Install it with:\n"
            "  python -m pip install -r requirements-benchmark.txt",
            file=sys.stderr,
        )
        return 2

    try:
        api = DatabaseAPI(token=bugswarm_token) if bugswarm_token else DatabaseAPI()
        artifacts = api.filter_artifacts(json.dumps(API_FILTER))
    except Exception as exc:
        print(f"Could not retrieve BugSwarm metadata: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1

    candidates = [
        row for row in artifacts
        if isinstance(row, dict)
        and (row.get("image_tag") or row.get("current_image_tag"))
        and row.get("ci_service") == "github"
        and row.get("status") == "active"
        and row.get("lang") == "Python"
        and row.get("is_error_pass") is False
    ]
    candidates.sort(key=lambda row: str(row.get("image_tag") or row.get("current_image_tag")))
    if not candidates:
        print("BugSwarm returned no artifacts matching the documented pilot filters.")
        return 1

    rng = random.Random(args.seed)
    sample = rng.sample(candidates, min(args.limit, len(candidates)))
    args.output.mkdir(parents=True, exist_ok=True)
    client = GitHubClient(github_token)
    collected: list[dict[str, Any]] = []
    skipped: list[dict[str, str]] = []

    for index, artifact in enumerate(sample, start=1):
        image_tag = str(artifact.get("image_tag") or artifact.get("current_image_tag"))
        repository = artifact.get("repo")
        if not isinstance(repository, str) or repository.count("/") != 1:
            skipped.append({"image_tag": image_tag, "reason": "missing or invalid repository slug"})
            continue
        collector = EvidenceCollector(client, repository)
        item, reason = _check_and_collect(artifact, collector, args.output)
        if item is None:
            skipped.append({"image_tag": image_tag, "reason": reason or "unknown collection failure"})
        else:
            collected.append(item)
        print(f"[{index}/{len(sample)}] {image_tag}: {'collected' if item else 'skipped'}")

    manifest = {
        "dataset": "BugSwarm",
        "dataset_version": DATASET_VERSION,
        "dataset_source": "https://www.bugswarm.org/releases/",
        "sampling": {
            "source_filter": API_FILTER,
            "seed": args.seed,
            "requested_limit": args.limit,
            "candidate_count": len(candidates),
            "attempted_count": len(sample),
        },
        "method": (
            "Only GitHub Actions, active, reproducible Python fail-pass artifacts were sampled. "
            "A case is retained only when Pipeline Replay's selected target and last-green baseline "
            "exactly match BugSwarm's failed and passed build IDs, and the paired job IDs and failed "
            "log are present. Cases with a different baseline are excluded."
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
            fieldnames=["image_tag", "gold_category", "label_confidence", "label_basis", "annotator_notes"],
        )
        writer.writeheader()
        for item in collected:
            writer.writerow({
                "image_tag": item["image_tag"],
                "gold_category": "",
                "label_confidence": "",
                "label_basis": "",
                "annotator_notes": "",
            })

    print()
    print(f"BugSwarm candidate artifacts: {len(candidates)}")
    print(f"Attempted: {len(sample)}")
    print(f"Collected with exact passing baseline: {len(collected)}")
    print(f"Skipped: {len(skipped)}")
    print(f"Manifest: {args.output / 'manifest.json'}")
    print(f"Annotation template: {labels_path}")
    print("No accuracy score has been calculated; labels must be independently reviewed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
