"""Resume IPA compilation while preserving sync validation of the exact source SHA."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen


def source_sha(run, repository):
    if run.get("head_repository", {}).get("full_name") != repository:
        raise RuntimeError("Sync validation belongs to a different repository")
    if run.get("path") != ".github/workflows/telegram-native.yml":
        raise RuntimeError("Unexpected sync validation workflow")
    sha = run.get("head_sha", "")
    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise RuntimeError("Invalid source commit in sync validation")
    return sha


def sync_result(jobs):
    sync = [job for job in jobs if job.get("name") == "sync"]
    if len(sync) != 1:
        raise RuntimeError("Expected exactly one sync validation job")
    job = sync[0]
    if job["status"] != "completed":
        return False
    if job.get("conclusion") != "success":
        raise RuntimeError("Sync validation did not pass")
    required = "Validate legacy and Lean state synchronization"
    if not any(step.get("name") == required and step.get("conclusion") == "success"
               for step in job.get("steps", [])):
        raise RuntimeError("The upstream sync suite was not executed successfully")
    return True


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("phase", choices=["prepare", "verify"])
    parser.add_argument("--run", required=True)
    args = parser.parse_args()
    if not re.fullmatch(r"[1-9][0-9]*", args.run):
        raise RuntimeError("A numeric sync workflow run ID is required")
    repository = os.environ["GITHUB_REPOSITORY"]
    token = os.environ["GITHUB_TOKEN"]

    def request(path):
        req = Request(f"https://api.github.com/repos/{repository}{path}", headers={
            "Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
        })
        try:
            with urlopen(req, timeout=40) as response:
                return json.load(response)
        except HTTPError as error:
            raise RuntimeError(f"Sync validation API returned HTTP {error.code}") from None

    sha = source_sha(request(f"/actions/runs/{args.run}"), repository)
    if args.phase == "prepare":
        with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as output:
            output.write(f"source_sha={sha}\n")
        print(f"IPA will use the exact source commit validated by run {args.run}: {sha}")
        return
    actual_sha = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    if actual_sha != sha:
        raise RuntimeError("IPA source commit differs from the sync validation commit")
    deadline = time.monotonic() + 1800
    while True:
        jobs = request(f"/actions/runs/{args.run}/jobs?filter=latest&per_page=100")["jobs"]
        if sync_result(jobs):
            print(f"PASS: upstream sync suite succeeded for IPA source {sha} (run {args.run})")
            return
        if time.monotonic() >= deadline:
            raise RuntimeError("Sync validation is still pending; IPA publication is blocked")
        print("Waiting for the same-source sync validation before IPA publication", flush=True)
        time.sleep(60)


if __name__ == "__main__":
    main()
