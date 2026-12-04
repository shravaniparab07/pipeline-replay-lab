import pytest

from collector import EvidenceCollector, redact_secrets, _truncate_log


class FakeGitHubClient:
    def __init__(self):
        self.downloaded_job_ids = []
        self.comparison = None

    def get_run(self, repository, run_id):
        return {
            "id": 404,
            "run_number": 4,
            "workflow_id": 12,
            "name": "Python CI",
            "path": ".github/workflows/ci.yml",
            "head_branch": "main",
            "head_sha": "failed-sha",
            "event": "push",
            "status": "completed",
            "conclusion": "failure",
            "created_at": "2026-12-04T12:05:00Z",
            "updated_at": "2026-12-04T12:06:00Z",
            "html_url": "https://github.com/example/repo/actions/runs/404",
            "head_commit": {"message": "Introduce regression"},
        }

    def list_workflow_runs(self, repository, workflow_id, branch, event, page):
        if page > 1:
            return {"workflow_runs": []}
        return {
            "workflow_runs": [
                {
                    "id": 405,
                    "workflow_id": 12,
                    "head_branch": "main",
                    "event": "push",
                    "status": "completed",
                    "conclusion": "success",
                    "created_at": "2026-12-04T12:07:00Z",
                },
                {
                    "id": 403,
                    "run_number": 3,
                    "workflow_id": 12,
                    "head_branch": "main",
                    "path": ".github/workflows/ci.yml",
                    "head_sha": "green-sha",
                    "event": "push",
                    "status": "completed",
                    "conclusion": "success",
                    "created_at": "2026-12-04T12:00:00Z",
                    "updated_at": "2026-12-04T12:01:00Z",
                    "html_url": "https://github.com/example/repo/actions/runs/403",
                    "head_commit": {"message": "Last green"},
                },
                {
                    "id": 402,
                    "workflow_id": 12,
                    "head_branch": "develop",
                    "event": "push",
                    "status": "completed",
                    "conclusion": "success",
                    "created_at": "2026-12-04T11:00:00Z",
                },
            ]
        }

    def get_file_content(self, repository, path, ref):
        assert path == ".github/workflows/ci.yml"
        assert ref in {"green-sha", "failed-sha"}
        return "name: Python CI\\n"

    def get_jobs(self, repository, run_id):
        if run_id == 404:
            return [
                {
                    "id": 5001,
                    "name": "Run pytest",
                    "status": "completed",
                    "conclusion": "failure",
                    "steps": [
                        {"number": 1, "name": "Checkout", "status": "completed", "conclusion": "success"},
                        {"number": 2, "name": "Run tests", "status": "completed", "conclusion": "failure"},
                    ],
                },
                {
                    "id": 5002,
                    "name": "Lint",
                    "status": "completed",
                    "conclusion": "success",
                    "steps": [],
                },
            ]
        return [
            {
                "id": 4999,
                "name": "Run pytest",
                "status": "completed",
                "conclusion": "success",
                "steps": [],
            }
        ]

    def download_job_logs(self, repository, job_id):
        self.downloaded_job_ids.append(job_id)
        return "AssertionError: expected 5, got 6\n"

    def compare_commits(self, repository, base_sha, head_sha):
        self.comparison = (base_sha, head_sha)
        return {
            "files": [
                {
                    "filename": "app.py",
                    "status": "modified",
                    "additions": 1,
                    "deletions": 1,
                    "patch": "- return a + b\n+ return a + b + 1",
                }
            ]
        }


def test_collects_failed_run_against_previous_successful_run():
    client = FakeGitHubClient()
    bundle = EvidenceCollector(client, "example/repo").collect(404)

    assert bundle["target_run"]["id"] == 404
    assert bundle["baseline_run"]["id"] == 403
    assert bundle["changed_files"][0]["filename"] == "app.py"
    assert bundle["workflow_config"]["path"] == ".github/workflows/ci.yml"
    assert bundle["workflow_config"]["changed_between_runs"] is False
    assert bundle["workflow_config"]["target_sha256"]
    assert bundle["comparison_summary"]["total_commits"] is None
    assert client.comparison == ("green-sha", "failed-sha")
    assert client.downloaded_job_ids == [5001]
    assert "expected 5, got 6" in bundle["failed_job_logs"][0]["content"]
    assert bundle["warnings"] == []


def test_does_not_choose_a_success_that_happened_after_the_failure():
    client = FakeGitHubClient()
    bundle = EvidenceCollector(client, "example/repo").collect(404)

    assert bundle["baseline_run"]["id"] == 403
    assert bundle["baseline_run"]["created_at"] < bundle["target_run"]["created_at"]



def test_reports_missing_baseline_without_failing_collection():
    class NoBaselineClient(FakeGitHubClient):
        def list_workflow_runs(self, repository, workflow_id, branch, event, page):
            return {"workflow_runs": []}

    bundle = EvidenceCollector(NoBaselineClient(), "example/repo").collect(404)

    assert bundle["baseline_run"] is None
    assert bundle["comparison_summary"] is None
    assert any("No earlier successful run" in warning for warning in bundle["warnings"])

def test_rejects_non_failed_runs():
    class SuccessfulRunClient(FakeGitHubClient):
        def get_run(self, repository, run_id):
            run = super().get_run(repository, run_id)
            run["conclusion"] = "success"
            return run

    with pytest.raises(ValueError, match="completed"):
        EvidenceCollector(SuccessfulRunClient(), "example/repo").collect(404)


def test_redacts_common_token_patterns():
    text = "Authorization: Bearer abc123 password=hunter2 ghp_abcdefghijklmnopqrstuvwxyz123456"
    result = redact_secrets(text)

    assert "abc123" not in result
    assert "hunter2" not in result
    assert "ghp_abcdefghijklmnopqrstuvwxyz123456" not in result
    assert "[REDACTED]" in result


def test_truncates_oversized_logs_and_marks_them():
    text, truncated = _truncate_log("x" * 200, limit=80)

    assert truncated is True
    assert len(text) <= 80
    assert "middle of log omitted" in text


def test_repository_name_must_be_owner_slash_name():
    with pytest.raises(ValueError, match="owner/name"):
        EvidenceCollector(FakeGitHubClient(), "not-a-repository")
