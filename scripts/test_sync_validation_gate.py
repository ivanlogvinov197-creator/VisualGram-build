"""Ensure independent IPA retries cannot publish without matching sync validation."""
from io import BytesIO
import json
import unittest
from unittest.mock import patch

import verify_sync_validation as gate


REPOSITORY = "owner/project"
SHA = "a" * 40


def run():
    return {"head_repository": {"full_name": REPOSITORY}, "head_sha": SHA,
            "path": ".github/workflows/telegram-native.yml"}


def job(conclusion="success", status="completed", suite="success"):
    return {"name": "sync", "status": status, "conclusion": conclusion, "steps": [
        {"name": "Validate legacy and Lean state synchronization", "conclusion": suite}]}


class SyncGateTests(unittest.TestCase):
    def test_valid_source(self):
        self.assertEqual(gate.source_sha(run(), REPOSITORY), SHA)

    def test_foreign_repo_and_unrelated_workflow(self):
        for field, value in [("head_repository", {"full_name": "other/fork"}),
                             ("path", ".github/workflows/unrelated.yml"),
                             ("head_sha", "main")]:
            data = run()
            data[field] = value
            with self.subTest(field=field), self.assertRaises(RuntimeError):
                gate.source_sha(data, REPOSITORY)

    def test_pending_does_not_pass(self):
        self.assertFalse(gate.sync_result([job(None, "in_progress")]))

    def test_success_requires_actual_suite(self):
        self.assertTrue(gate.sync_result([job()]))
        for suite in ["skipped", "failure", None]:
            with self.subTest(suite=suite), self.assertRaises(RuntimeError):
                gate.sync_result([job(suite=suite)])

    def test_failed_cancelled_skipped_jobs_block_publication(self):
        for conclusion in ["failure", "cancelled", "skipped", "timed_out"]:
            with self.subTest(conclusion=conclusion), self.assertRaises(RuntimeError):
                gate.sync_result([job(conclusion)])

    def test_missing_or_duplicate_job_blocks_publication(self):
        for jobs in [[], [job(), job()]]:
            with self.assertRaises(RuntimeError):
                gate.sync_result(jobs)

    def test_mismatched_checkout_cannot_publish(self):
        response = BytesIO(json.dumps(run()).encode())
        with patch.dict("os.environ", {"GITHUB_REPOSITORY": REPOSITORY, "GITHUB_TOKEN": "test"}), \
             patch("sys.argv", ["gate", "verify", "--run", "123"]), \
             patch.object(gate, "urlopen", return_value=response), \
             patch.object(gate.subprocess, "check_output", return_value="b" * 40):
            with self.assertRaisesRegex(RuntimeError, "source commit differs"):
                gate.main()


if __name__ == "__main__":
    unittest.main()
