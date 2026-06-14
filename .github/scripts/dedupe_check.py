#!/usr/bin/env python3
"""
Workflow 1: Deduplication check for New Relic alerts.

Searches GitHub issues for an existing issue matching the given New Relic
alert ID. Prevents duplicate issues from being created when the same alert
fires multiple times.

Outputs 'is_duplicate=true/false' to $GITHUB_OUTPUT.

Env vars:
    NR_ISSUE_ID  - New Relic alert issueId from client_payload
    REPO         - GitHub repository in "org/repo" format
    GH_TOKEN     - PAT with repo scope for GitHub API access
"""

import os
import subprocess
import sys
import urllib.parse


def main():
    nr_id = os.environ["NR_ISSUE_ID"].strip()
    repo = os.environ["REPO"].strip()
    token = os.environ["GH_TOKEN"].strip()

    if not nr_id:
        print("::error::NR_ISSUE_ID is empty")
        sys.exit(1)

    query = f'repo:{repo} is:issue in:title,body "{nr_id}"'
    encoded = urllib.parse.quote(query)

    result = subprocess.run(
        ["gh", "api", f"search/issues?q={encoded}", "--jq", ".total_count"],
        capture_output=True,
        text=True,
        env={**os.environ, "GH_TOKEN": token},
    )

    if result.returncode != 0:
        print(
            f"::warning::GitHub search failed: {result.stderr}. Treating as non-duplicate.",
            file=sys.stderr,
        )
        count = 0
    else:
        try:
            count = int(result.stdout.strip() or "0")
        except ValueError:
            count = 0

    duplicate = count > 0
    print(
        f"::notice::NR alert {nr_id}: {'duplicate (skip)' if duplicate else 'new (process)'}"
    )

    with open(os.environ["GITHUB_OUTPUT"], "a") as f:
        f.write(f"is_duplicate={'true' if duplicate else 'false'}\n")


if __name__ == "__main__":
    main()
