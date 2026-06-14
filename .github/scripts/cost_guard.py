#!/usr/bin/env python3
"""
Workflow 2: Best-effort cost guard for AI API spending.

Reads today's spend from a JSON file on a private branch 'ai-fix-metadata'
in the repository. If daily or monthly spend meets or exceeds the budget,
exits non-zero to fail the workflow step.

This is intentionally best-effort: concurrent runs may race. Without a real
database, this is advisory, not authoritative. The check may pass for two
concurrent runs that together exceed the budget.

Env vars:
    AI_DAILY_BUDGET_USD    - Daily spending limit in USD, e.g. "5.0"
    AI_MONTHLY_BUDGET_USD  - Monthly spending limit in USD, e.g. "50.0"
    AIFIX_PAT              - PAT with repo scope (re-keyed to GH_TOKEN for gh CLI)
    REPO                   - GitHub repository in "org/repo" format

Assumes a previous run has committed a JSON file to the ai-fix-metadata branch:
    { "daily": { "2026-06-02": 1.23 }, "monthly": { "2026-06": 12.34 } }
"""

import json
import os
import subprocess
import sys
from datetime import datetime, timezone


def main():
    daily_budget = float(os.environ.get("AI_DAILY_BUDGET_USD", "5.0"))
    monthly_budget = float(os.environ.get("AI_MONTHLY_BUDGET_USD", "50.0"))
    repo = os.environ["REPO"]
    token = os.environ["AIFIX_PAT"]

    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    month = today[:7]

    # gh CLI requires the token in GH_TOKEN; AIFIX_PAT is re-keyed here
    result = subprocess.run(
        [
            "gh",
            "api",
            f"repos/{repo}/contents/costs.json",
            "-H",
            "Accept: application/vnd.github.raw+json",
            "--method",
            "GET",
            "-f",
            "ref=ai-fix-metadata",
        ],
        capture_output=True,
        text=True,
        env={**os.environ, "GH_TOKEN": token},
    )

    daily_spent = 0.0
    monthly_spent = 0.0

    if result.returncode == 0:
        try:
            data = json.loads(result.stdout)
            daily_spent = data.get("daily", {}).get(today, 0.0)
            monthly_spent = data.get("monthly", {}).get(month, 0.0)
        except (json.JSONDecodeError, AttributeError):
            pass

    if daily_spent >= daily_budget:
        print(
            f"::error::Daily AI budget ${daily_budget} exceeded. "
            f"Spent today: ${daily_spent:.4f}",
            file=sys.stderr,
        )
        sys.exit(1)

    if monthly_spent >= monthly_budget:
        print(
            f"::error::Monthly AI budget ${monthly_budget} exceeded. "
            f"Spent this month: ${monthly_spent:.4f}",
            file=sys.stderr,
        )
        sys.exit(1)

    print(
        f"::notice::Budget check OK: ${daily_spent:.4f} of ${daily_budget} today, "
        f"${monthly_spent:.4f} of ${monthly_budget} this month",
        file=sys.stderr,
    )


if __name__ == "__main__":
    main()
