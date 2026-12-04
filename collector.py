"""Read-only GitHub Actions evidence collector for Pipeline Replay v0.1.

The collector gathers a failed run, its failed-job logs, a comparable last-green
run, and the commit comparison between those runs. It never writes to GitHub.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import io
import json
import os
import re
import sys
import zipfile
from datetime import datetime, timezone
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener, urlopen

API_ROOT = "https://api.github.com"
API_VERSION = "2026-03-10"
MAX_LOG_CHARS = 200_000
MAX_COMPARE_FILES = 100
MAX_BASELINE_PAGES = 5

_SECRET_PATTERNS = [
    (re.compile(r"(?i)(authorization\s*:\s*(?:bearer|token)\s+)[^\s]+"), r"\1[REDACTED]"),
    (re.compile(r"(?i)((?:password|passwd|secret|api[_-]?key|access[_-]?token)\s*[:=]\s*)['\"]?[^\s'\"]+"), r"\1[REDACTED]"),
    (re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9_]{20,}|github_pat_[A-Za-z0-9_]{20,})\b"), "[REDACTED_GITHUB_TOKEN]"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "[REDACTED_AWS_ACCESS_KEY]"),
]


class GitHubAPIError(RuntimeError):
    """Raised when GitHub's API returns an unsuccessful response."""


def redact_secrets(text: str) -> str:
    """Apply conservative best-effort redaction to common secret formats."""
    for pattern, replacement in _SECRET_PATTERNS:
        text = pattern.sub(replacement, text)
    return text


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _truncate_log(text: str, limit: int = MAX_LOG_CHARS) -> tuple[str, bool]:
    if len(text) <= limit:
        return text, False
    marker = "\n...[middle of log omitted by Pipeline Replay size limit]...\n"
    if limit <= len(marker):
        return text[:limit], True
    available = limit - len(marker)
    first = available // 2
    last = available - first
    return text[:first] + marker + (text[-last:] if last else ""), True


def _run_summary(run: dict[str, Any] | None) -> dict[str, Any] | None:
    if run is None:
        return None
    head_commit = run.get("head_commit") or {}
    return {
        "id": run.get("id"),
        "run_number": run.get("run_number"),
        "run_attempt": run.get("run_attempt"),
        "workflow_id": run.get("workflow_id"),
        "workflow_name": run.get("name"),
        "branch": run.get("head_branch"),
        "head_sha": run.get("head_sha"),
        "event": run.get("event"),
        "status": run.get("status"),
        "conclusion": run.get("conclusion"),
        "created_at": run.get("created_at"),
        "updated_at": run.get("updated_at"),
        "html_url": run.get("html_url"),
        "commit_message": head_commit.get("message"),
    }


def _job_summary(job: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": job.get("id"),
        "name": job.get("name"),
        "status": job.get("status"),
        "conclusion": job.get("conclusion"),
        "started_at": job.get("started_at"),
        "completed_at": job.get("completed_at"),
        "steps": [
            {
                "number": step.get("number"),
                "name": step.get("name"),
                "status": step.get("status"),
                "conclusion": step.get("conclusion"),
                "started_at": step.get("started_at"),
                "completed_at": step.get("completed_at"),
            }
            for step in job.get("steps", [])
        ],
    }


class _NoRedirectHandler(HTTPRedirectHandler):
    """Stop redirects so temporary log URLs can be fetched without API auth."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001
        return None


class GitHubClient:
    """Small standard-library GitHub REST client."""

    def __init__(self, token: str, timeout: int = 30) -> None:
        if not token or not token.strip():
            raise ValueError("A GitHub token is required.")
        self._token = token.strip()
        self.timeout = timeout

    def _api_headers(self) -> dict[str, str]:
        return {
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {self._token}",
            "X-GitHub-Api-Version": API_VERSION,
            "User-Agent": "pipeline-replay-evidence-collector/0.1",
        }

    def _api_get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        url = f"{API_ROOT}{path}"
        if params:
            url = f"{url}?{urlencode({k: v for k, v in params.items() if v is not None})}"
        request = Request(url, headers=self._api_headers(), method="GET")
        try:
            with urlopen(request, timeout=self.timeout) as response:
                body = response.read()
        except HTTPError as exc:
            detail = exc.read(500).decode("utf-8", errors="replace")
            raise GitHubAPIError(f"GitHub API returned HTTP {exc.code}: {detail}") from exc
        except URLError as exc:
            raise GitHubAPIError(f"Could not reach GitHub: {exc.reason}") from exc
        try:
            return json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise GitHubAPIError("GitHub returned an invalid JSON response.") from exc

    def get_run(self, repository: str, run_id: int) -> dict[str, Any]:
        return self._api_get(f"/repos/{repository}/actions/runs/{run_id}")

    def list_workflow_runs(
        self, repository: str, workflow_id: int, branch: str, event: str, page: int
    ) -> dict[str, Any]:
        params = {
            "branch": branch,
            "status": "success",
            "event": event,
            "per_page": 100,
            "page": page,
        }
        return self._api_get(
            f"/repos/{repository}/actions/workflows/{workflow_id}/runs", params
        )

    def get_file_content(self, repository: str, path: str, ref: str) -> str:
        encoded_path = quote(path, safe="/")
        result = self._api_get(
            f"/repos/{repository}/contents/{encoded_path}", {"ref": ref}
        )
        if result.get("encoding") != "base64" or not result.get("content"):
            raise GitHubAPIError(f"Workflow file {path} was not returned as base64 content.")
        try:
            return base64.b64decode(result["content"]).decode("utf-8")
        except (ValueError, UnicodeDecodeError) as exc:
            raise GitHubAPIError(f"Could not decode workflow file {path}.") from exc

    def get_jobs(self, repository: str, run_id: int) -> list[dict[str, Any]]:
        result = self._api_get(
            f"/repos/{repository}/actions/runs/{run_id}/jobs",
            {"per_page": 100, "page": 1},
        )
        return result.get("jobs", [])

    def compare_commits(
        self, repository: str, base_sha: str, head_sha: str
    ) -> dict[str, Any]:
        return self._api_get(
            f"/repos/{repository}/compare/{base_sha}...{head_sha}"
        )

    def download_job_logs(self, repository: str, job_id: int) -> str:
        url = f"{API_ROOT}/repos/{repository}/actions/jobs/{job_id}/logs"
        request = Request(url, headers=self._api_headers(), method="GET")
        opener = build_opener(_NoRedirectHandler())
        try:
            try:
                with opener.open(request, timeout=self.timeout) as response:
                    payload = response.read()
            except HTTPError as exc:
                if exc.code not in {301, 302, 303, 307, 308}:
                    detail = exc.read(500).decode("utf-8", errors="replace")
                    raise GitHubAPIError(
                        f"GitHub log download returned HTTP {exc.code}: {detail}"
                    ) from exc
                location = exc.headers.get("Location")
                if not location or urlparse(location).scheme != "https":
                    raise GitHubAPIError("GitHub returned an unsafe log redirect.")
                # Deliberately do not forward the GitHub token to the signed URL.
                with urlopen(Request(location, method="GET"), timeout=self.timeout) as response:
                    payload = response.read()
        except URLError as exc:
            raise GitHubAPIError(f"Could not download job logs: {exc.reason}") from exc

        stream = io.BytesIO(payload)
        if zipfile.is_zipfile(stream):
            parts: list[str] = []
            with zipfile.ZipFile(stream) as archive:
                for name in sorted(archive.namelist()):
                    if name.lower().endswith(".txt") and not name.endswith("/"):
                        parts.append(
                            f"--- {name} ---\n"
                            + archive.read(name).decode("utf-8", errors="replace")
                        )
            return "\n".join(parts)
        return payload.decode("utf-8", errors="replace")


class EvidenceCollector:
    """Build a JSON-serializable evidence bundle for one failed workflow run."""

    def __init__(self, client: Any, repository: str) -> None:
        if repository.count("/") != 1 or any(not part for part in repository.split("/")):
            raise ValueError("Repository must be in owner/name format.")
        self.client = client
        self.repository = repository

    def _find_last_green(self, failed_run: dict[str, Any]) -> dict[str, Any] | None:
        workflow_id = failed_run.get("workflow_id")
        branch = failed_run.get("head_branch")
        event = failed_run.get("event")
        failed_created = failed_run.get("created_at")
        if not workflow_id or not branch or not event or not failed_created:
            return None

        for page in range(1, MAX_BASELINE_PAGES + 1):
            result = self.client.list_workflow_runs(
                self.repository, workflow_id, branch, event, page
            )
            candidates = [
                run
                for run in result.get("workflow_runs", [])
                if run.get("id") != failed_run.get("id")
                and run.get("workflow_id") == workflow_id
                and run.get("head_branch") == branch
                and run.get("event") == event
                and run.get("status") == "completed"
                and run.get("conclusion") == "success"
                and run.get("created_at", "") < failed_created
            ]
            if candidates:
                return max(candidates, key=lambda item: item.get("created_at", ""))
            if len(result.get("workflow_runs", [])) < 100:
                break
        return None

    def collect(self, run_id: int) -> dict[str, Any]:
        target = self.client.get_run(self.repository, run_id)
        if target.get("status") != "completed" or target.get("conclusion") not in {
            "failure",
            "timed_out",
        }:
            raise ValueError(
                "The selected workflow run must be completed with failure or timed_out conclusion."
            )

        warnings: list[str] = []
        baseline = self._find_last_green(target)
        if baseline is None:
            warnings.append(
                "No earlier successful run was found for the same workflow, branch and event."
            )

        target_jobs = self.client.get_jobs(self.repository, run_id)
        baseline_jobs = (
            self.client.get_jobs(self.repository, baseline["id"])
            if baseline is not None
            else []
        )

        failed_job_logs: list[dict[str, Any]] = []
        for job in target_jobs:
            if job.get("conclusion") not in {"failure", "timed_out"}:
                continue
            try:
                raw_log = self.client.download_job_logs(
                    self.repository, int(job["id"])
                )
                redacted_log = redact_secrets(raw_log)
                bounded_log, truncated = _truncate_log(redacted_log)
                failed_job_logs.append(
                    {
                        "job_id": job.get("id"),
                        "job_name": job.get("name"),
                        "content": bounded_log,
                        "truncated": truncated,
                    }
                )
                if truncated:
                    warnings.append(
                        f"Logs for job {job.get('name')} were truncated to the configured size limit."
                    )
            except (GitHubAPIError, KeyError, ValueError) as exc:
                warnings.append(
                    f"Could not collect logs for job {job.get('name')}: {exc}"
                )

        workflow_path = (target.get("path") or "").split("@", 1)[0]
        workflow_config: dict[str, Any] = {
            "path": workflow_path or None,
            "baseline_sha": baseline.get("head_sha") if baseline else None,
            "target_sha": target.get("head_sha"),
            "baseline_content": None,
            "target_content": None,
            "baseline_sha256": None,
            "target_sha256": None,
            "changed_between_runs": None,
        }
        if workflow_path.startswith(".github/workflows/"):
            try:
                workflow_config["target_content"] = self.client.get_file_content(
                    self.repository, workflow_path, target["head_sha"]
                )
                if workflow_config["target_content"] is not None:
                    workflow_config["target_sha256"] = hashlib.sha256(
                        workflow_config["target_content"].encode("utf-8")
                    ).hexdigest()
                if baseline is not None:
                    workflow_config["baseline_content"] = self.client.get_file_content(
                        self.repository, workflow_path, baseline["head_sha"]
                    )
                    if workflow_config["baseline_content"] is not None:
                        workflow_config["baseline_sha256"] = hashlib.sha256(
                            workflow_config["baseline_content"].encode("utf-8")
                        ).hexdigest()
                if workflow_config["baseline_content"] is not None:
                    workflow_config["changed_between_runs"] = (
                        workflow_config["baseline_content"] != workflow_config["target_content"]
                    )
            except (GitHubAPIError, KeyError) as exc:
                warnings.append(f"Could not collect workflow configuration: {exc}")
        else:
            warnings.append("Workflow path was unavailable or outside .github/workflows/; workflow YAML was not fetched.")

        changed_files: list[dict[str, Any]] = []
        comparison: dict[str, Any] | None = None
        if baseline is not None:
            try:
                comparison = self.client.compare_commits(
                    self.repository, baseline["head_sha"], target["head_sha"]
                )
                files = comparison.get("files", [])
                for item in files[:MAX_COMPARE_FILES]:
                    changed_files.append(
                        {
                            "filename": item.get("filename"),
                            "status": item.get("status"),
                            "additions": item.get("additions"),
                            "deletions": item.get("deletions"),
                            "patch": item.get("patch"),
                        }
                    )
                if len(files) > MAX_COMPARE_FILES:
                    warnings.append(
                        f"Commit comparison contains {len(files)} files; only the first {MAX_COMPARE_FILES} were included."
                    )
            except GitHubAPIError as exc:
                warnings.append(f"Could not compare baseline and failed commits: {exc}")

        return {
            "schema_version": "0.1",
            "generated_at": _utc_now(),
            "repository": self.repository,
            "target_run": _run_summary(target),
            "baseline_run": _run_summary(baseline),
            "target_jobs": [_job_summary(job) for job in target_jobs],
            "baseline_jobs": [_job_summary(job) for job in baseline_jobs],
            "workflow_config": workflow_config,
            "comparison_summary": (
                {
                    "status": comparison.get("status"),
                    "ahead_by": comparison.get("ahead_by"),
                    "behind_by": comparison.get("behind_by"),
                    "total_commits": comparison.get("total_commits"),
                }
                if comparison is not None
                else None
            ),
            "changed_files": changed_files,
            "failed_job_logs": failed_job_logs,
            "warnings": warnings,
            "collection_limits": {
                "max_log_chars_per_failed_job": MAX_LOG_CHARS,
                "max_changed_files": MAX_COMPARE_FILES,
                "max_baseline_pages": MAX_BASELINE_PAGES,
                "secret_redaction": "best-effort patterns; not a guarantee",
            },
        }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Collect read-only GitHub Actions evidence for Pipeline Replay."
    )
    parser.add_argument("--repo", default=os.getenv("GITHUB_REPOSITORY"))
    parser.add_argument("--run-id", type=int, default=os.getenv("GITHUB_RUN_ID"))
    parser.add_argument("--output", default=None)
    args = parser.parse_args()

    if not args.repo or not args.run_id:
        parser.error("Provide --repo and --run-id, or set GITHUB_REPOSITORY/GITHUB_RUN_ID.")

    token = os.getenv("GITHUB_TOKEN") or os.getenv("GH_TOKEN")
    if not token:
        parser.error("Set GITHUB_TOKEN or GH_TOKEN. Never put a token in source code.")

    try:
        client = GitHubClient(token)
        bundle = EvidenceCollector(client, args.repo).collect(int(args.run_id))
        output_path = args.output or f"evidence/run-{args.run_id}.json"
        os.makedirs(os.path.dirname(output_path) or ".", exist_ok=True)
        with open(output_path, "w", encoding="utf-8") as output:
            json.dump(bundle, output, indent=2, ensure_ascii=False)
            output.write("\n")
        print(f"Evidence bundle saved to {output_path}")
        print(f"Baseline found: {'yes' if bundle['baseline_run'] else 'no'}")
        print(f"Failed jobs captured: {len(bundle['failed_job_logs'])}")
        print(f"Changed files captured: {len(bundle['changed_files'])}")
        if bundle["warnings"]:
            print(f"Warnings: {len(bundle['warnings'])}")
        return 0
    except (GitHubAPIError, ValueError, OSError) as exc:
        print(f"Evidence collection failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
