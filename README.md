# Pixie

<img src="logo.png" alt="Pixie" width="100" height="100" align="left" />

AI auto-fix pipeline for GitHub Actions. No Rails. No Sidekiq. No Redis. No Postgres.

Three workflows. Four Python scripts. Zero application code in your repo.

This pipeline runs entirely inside GitHub. There is no web server, no worker dyno, no database. Every component is either a workflow YAML file or a stateless Python script in .github/scripts/.

---

## Table of Contents

1.  [Architecture Overview](#1-architecture-overview)
2.  [Prerequisites](#2-prerequisites)
3.  [Adding Pixie to a Rails Project](#3-adding-pixie-to-a-rails-project)
4.  [GitHub Secrets Setup](#4-github-secrets-setup)
5.  [Workflow 1 - New Relic to GitHub Issue](#5-workflow-1---new-relic-to-github-issue)
6.  [Workflow 2 - AI Fix Orchestrator](#6-workflow-2---ai-fix-orchestrator)
7.  [Workflow 3 - Validation (Targeted Tests)](#7-workflow-3---validation-targeted-tests)
8.  [New Relic Workflow Configuration](#8-new-relic-workflow-configuration)
9.  [Python Scripts Reference](#9-python-scripts-reference)
10. [Costing Breakdown](#10-costing-breakdown)
11. [Security Checklist](#11-security-checklist)
12. [Failure and Retry Reference](#12-failure-and-retry-reference)
13. [Known Gotchas](#13-known-gotchas)
14. [Testing End-to-End](#14-testing-end-to-end)

---

## 1. Architecture Overview

### The Three Workflows

The pipeline connects three GitHub Actions workflows into an automated fix pipeline triggered by New Relic alerts.

**Workflow 1: new-relic-to-issue.yml**
Triggered by a repository_dispatch event from New Relic. It runs a deduplication check, then creates a GitHub issue with the ai-fix label.

**Workflow 2: ai-fix-orchestrator.yml**
Triggered when the ai-fix label is added to an issue. It collects relevant source files, calls an AI model (Claude or DeepSeek) to generate a fix, applies the patch, pushes a branch, and creates a pull request.

**Workflow 3: ai-fix-validation.yml**
Triggered when a pull request with the ai-fix label is opened. It runs only the RSpec tests related to the changed files and reports pass or fail on the PR.

The cycle ends with a human reviewing and merging the PR, which auto-closes the issue and triggers your CD pipeline.

### What This Buys You

Zero application server to maintain. No dynos, no Puma, no process managers.

Elastic compute. Each run gets a fresh Ubuntu VM with 7 GB RAM.

All the tools pre-installed. git, gcc, make, node, yarn, bundler, docker.

Cost scales to zero. When nothing is running, you pay nothing (beyond free minutes).

Full audit trail. Every run's logs live in GitHub Actions forever.

---

## 2. Prerequisites

### Repository Structure

Add these files to your repository:

- .github/workflows/new-relic-to-issue.yml (Workflow 1)
- .github/workflows/ai-fix-orchestrator.yml (Workflow 2)
- .github/workflows/ai-fix-validation.yml (Workflow 3)
- .github/scripts/dedupe_check.py (Workflow 1)
- .github/scripts/relevant_file_collector.py (Workflow 2)
- .github/scripts/ai_client.py (Workflow 2)
- .github/scripts/cost_guard.py (Workflow 2, optional)

### Runner Requirements

All workflows use ubuntu-latest which has pre-installed: Python 3.x, git, gh CLI, curl, jq. Ruby and bundler are provided via the ruby/setup-ruby action in Workflow 3.

Nothing to install. Nothing to configure beyond secrets.

---

## 3. Adding Pixie to a Rails Project

Adding Pixie to an existing Rails app takes a few minutes. No gems, no initializers, no database migrations.

### Step 1: Copy the files

Copy the entire `.github/` directory from this repo into your Rails app root:

- `.github/workflows/new-relic-to-issue.yml`
- `.github/workflows/ai-fix-orchestrator.yml`
- `.github/workflows/ai-fix-validation.yml`
- `.github/scripts/dedupe_check.py`
- `.github/scripts/relevant_file_collector.py`
- `.github/scripts/ai_client.py`
- `.github/scripts/cost_guard.py`

### Step 2: Match the Ruby version

In `ai-fix-validation.yml`, update the `ruby-version` to match your Rails app's Ruby version (e.g., 3.3.6, 3.4.7). The `bundler-cache: true` setting restores your gems automatically.

### Step 3: Configure the test database

Workflow 3 spins up a Postgres service container. Ensure your `config/database.yml` has a `test` section that reads `DATABASE_URL` environment variable. The workflow sets:

```
RAILS_ENV=test
DATABASE_URL=postgres://postgres:postgres@localhost:5432/picq_test
```

If your app uses MySQL, replace the `services.postgres` block with a MySQL service container and adjust `DATABASE_URL` accordingly.

### Step 4: Verify file collector assumptions

The `relevant_file_collector.py` script relies on Rails conventions:

- Stack traces reference paths like `app/controllers/orders_controller.rb:55`
- Spec files mirror app files under `spec/` (e.g., `spec/controllers/orders_controller_spec.rb`)
- Factories live in `spec/factories/`
- Shared examples in `spec/support/`

These assumptions match standard Rails practices. No changes needed unless your project deviates.

### Step 5: Whitelist additional paths

Workflow 2 enforces a diff path whitelist: `app/`, `spec/`, `lib/`, `config/routes.rb`. If your Rails app keeps code in other directories (e.g., `app/policies/`, `lib/services/` — these are already covered by `app/` and `lib/`), the defaults should work.

If you use `engines/` or `packages/`, add them to the `grep -vE` pattern in the Apply patch step.

### Step 6: Add tests for the AI to validate against

The pipeline works best when your specs cover the code the AI might touch. If a changed file has no corresponding spec, Workflow 3 skips testing for that file. Ensure critical models, controllers, and services have spec coverage.

---

## 4. GitHub Secrets Setup

### Secrets

Go to your repository Settings, then Secrets and variables, then Actions, then New repository secret.

Create these secrets:

ANTHROPIC_API_KEY — Your Anthropic API key (sk-ant-...). Used by Workflow 2 when AI_PROVIDER is set to claude.

DEEPSEEK_API_KEY — Your DeepSeek API key (sk-...). Used by Workflow 2 when AI_PROVIDER is set to deepseek.

AIFIX_PAT — A GitHub Personal Access Token with the repo scope. Used by Workflow 2 for checkout, push, and PR creation.

### Variables (non-secret)

Go to Settings, Secrets and variables, Actions, Variables tab.

Create these variables:

- AI_PROVIDER — Set to claude or deepseek.
- AI_DAILY_BUDGET_USD — Daily spending limit, e.g. 5.0.
- AI_MONTHLY_BUDGET_USD — Monthly spending limit, e.g. 50.0.
- AI_FIX_BOT_EMAIL — Email for the bot's git commits.
- AI_FIX_BOT_NAME — Name for the bot's git commits.

### Why You Need AIFIX_PAT (Critical)

The default GITHUB_TOKEN that GitHub injects into every workflow cannot trigger other workflows via repository_dispatch and cannot cause pull_request events to fire when it creates a PR. This is a security feature to prevent recursive workflow loops.

To make this pipeline work end-to-end, you need a Personal Access Token (classic) with the repo scope, stored as AIFIX_PAT.

Create it: GitHub Settings, Developer Settings, Personal Access Tokens, Tokens (classic), Generate new token, select repo scope, copy.

Warning: This PAT acts as you. If the pipeline creates a bad PR, it shows up as you creating it. For team use, create a dedicated bot GitHub account and generate the PAT from that account.

---

## 5. Workflow 1 — New Relic to GitHub Issue

File: .github/workflows/new-relic-to-issue.yml

### How It Works

New Relic's Workflow destination POSTs to the GitHub repository_dispatch API endpoint with an event type of new_relic_alert.

The workflow wakes up on this event.

The dedupe_check.py script searches GitHub for existing issues mentioning this New Relic issueId. If found, the workflow exits with no action.

If no duplicate exists, the workflow creates a new GitHub issue with the ai-fix label.

The ai-fix label automatically triggers Workflow 2.

### Steps

The workflow runs on ubuntu-latest with a 5-minute timeout. It checks out the repository, sets up Python 3.12, then runs the dedupe check script. If the check returns is_duplicate=false, it uses the gh CLI to create an issue with a structured body containing the New Relic alert details (issue ID, priority, state, error class, deep link) and applies the ai-fix label.

---

## 6. Workflow 2 — AI Fix Orchestrator

File: .github/workflows/ai-fix-orchestrator.yml

### How It Works

The workflow is triggered when an issue receives the ai-fix label. It ensures only one fix-attempt runs per issue at a time using a concurrency group.

The workflow checks out the main branch using AIFIX_PAT so subsequent git operations work. It configures git identity from the AI_FIX_BOT_NAME and AI_FIX_BOT_EMAIL variables.

An optional budget guard step runs cost_guard.py which checks daily spending against the AI_DAILY_BUDGET_USD limit. If over budget, the step fails and the workflow exits.

The relevant_file_collector.py script parses the issue title and body, extracts stack trace paths and class names, and collects up to 12 source files and 8 spec files. It outputs files_json (a JSON array of file path and content pairs) and spec_paths for the PR body.

The ai_client.py script sends the collected files along with the issue details to the configured AI provider (Claude or DeepSeek). The AI generates a unified diff fixing the root cause.

The diff is sanitized to strip markdown fences the AI may have added. The affected file paths are validated against a whitelist (app/, spec/, lib/, config/routes.rb). The diff is dry-run with git apply --check before being applied.

A new branch is created with a random suffix and the changes are committed and pushed.

A pull request is created using the AIFIX_PAT (required so that the PR creation fires a pull_request event that triggers Workflow 3). The PR body includes the issue reference, a description of what was changed, the targeted spec file list, and a review checklist.

### Key Details

Why AIFIX_PAT for checkout? Without it, the subsequent git push fails because the default GITHUB_TOKEN cannot push to protected branches.

Why AIFIX_PAT for PR creation? Without it, the PR creation does not fire a pull_request event that triggers Workflow 3. This is GitHub's recursive-workflow protection.

Why git apply directly in the workspace? Since this is a fresh ephemeral runner checking out the repo, the environment is already isolated. No /tmp sandbox needed.

Path validation stays in bash because it is a short regex check and avoids spinning up Python for a simple task.

---

## 7. Workflow 3 — Validation (Targeted Tests)

File: .github/workflows/ai-fix-validation.yml

### How It Works

The workflow triggers on pull_request events (opened, synchronize, reopened) but only runs when the PR has the ai-fix label.

It starts a Postgres service container for the test database and sets RAILS_ENV to test with the corresponding DATABASE_URL.

After checkout, it sets up Ruby 3.4.7 with bundler caching enabled.

It prepares config files by copying any .example.yml files to .yml if the target does not already exist, handling nested config directories and Docker-specific overrides.

It waits for Postgres to become healthy, then creates the test database and loads the schema.

The spec determination step compares changes between the PR branch and main. It finds changed Ruby files in app/, spec/, and lib/ directories and maps app source files to their corresponding spec files (e.g., app/foo.rb becomes spec/foo_spec.rb). It combines directly changed specs and mirrored specs, keeping only those that exist on disk.

If matching specs exist, it runs them with RSpec using progress format and Junit output. Test results are uploaded as an artifact.

If tests fail, the workflow comments on the PR with a failure notice.

---

## 8. New Relic Workflow Configuration

New Relic cannot natively POST in the shape that GitHub's repository_dispatch API requires. You must configure a custom webhook destination.

### 8.1 Create the Webhook Destination

In New Relic, navigate to Alerts and AI, then Destinations, then Add destination, and choose Webhook.

Set the name to GitHub AI Fix Dispatch and the Base URL to https://api.github.com/repos/YOUR_ORG/YOUR_REPO/dispatches.

Add custom headers: Authorization with value Bearer followed by your AIFIX_PAT, Accept with value application/vnd.github+json, and X-GitHub-Api-Version with value 2022-11-28.

### 8.2 Custom Payload Template

In the destination's Custom payload field, provide a JSON object with event_type set to new_relic_alert and a client_payload object containing issueId, issueTitle, issueDescription, priority, state, deepLinkUrl, and errorClass mapped from New Relic template variables.

### 8.3 Create the Workflow

In New Relic, navigate to Alerts and AI, then Workflows, then Add a Workflow.

Name it AI Auto Fix Trigger. Use an Advanced NRQL filter to match policies where the name contains Exception, priority is CRITICAL or HIGH, and state is ACTIVATED.

Select the webhook destination you just created. Send a test notification to verify it returns 200 OK.

### 8.4 Test Locally Without New Relic

You can manually trigger the dispatch using curl. Send a POST request to the GitHub dispatches API endpoint with the proper headers and a JSON body containing event_type new_relic_alert and a client_payload with test values. The expected result is that Workflow 1 runs and creates a GitHub issue with the ai-fix label.

---

## 9. Python Scripts Reference

All scripts live in .github/scripts/. They use only Python 3 stdlib with no pip install needed.

### 9.1 dedupe_check.py

This script checks if a New Relic alert has already produced a GitHub issue. It reads the NR_ISSUE_ID, REPO, and GH_TOKEN environment variables. It uses the gh CLI to search GitHub issues for the given issue ID in issue titles and bodies. If a matching issue exists, it writes is_duplicate=true to GITHUB_OUTPUT. If the GitHub search API fails, it fails open (treats as not duplicate) so the alert is processed.

### 9.2 relevant_file_collector.py

This script parses the GitHub issue title and body to collect relevant source and spec files. It extracts file paths from stack traces in the issue text using regex patterns for app Ruby files. It also extracts class names and maps them to likely file paths (models, controllers, services, jobs). It collects mirror spec files for each source file, request specs for controllers, and factories for models. It also checks spec/support for shared examples that match keywords in the issue body. Outputs files_json (JSON array of path and content objects) and spec_paths (newline-separated spec paths).

### 9.3 ai_client.py

This script calls Claude or DeepSeek to generate a unified diff fixing the issue. It reads AI_PROVIDER to determine which API to call. It builds a prompt with the issue details and relevant file contents. The system prompt instructs the AI to produce only a unified diff in standard format, fix the root cause, add or update RSpec tests, and keep the diff minimal. It handles HTTP errors and logs token usage for cost tracking. The diff output is written to GITHUB_OUTPUT using a delimiter to handle newlines and special characters.

### 9.4 cost_guard.py

This optional script provides best-effort cost tracking. It reads daily spending from a costs.json file stored on a private branch (ai-fix-metadata) in the repository. If the daily spent amount meets or exceeds the AI_DAILY_BUDGET_USD limit, the script exits non-zero to fail the workflow step. This is intentionally best-effort because concurrent runs may race. For strict budgets, this is advisory, not authoritative.

---

## 10. Costing Breakdown

### GitHub Actions Pricing (as of 2026)

Ubuntu-latest runners cost $0.008 per minute.

### Workflow 1 — New Relic to Issue

Approximately 25 seconds total at about $0.004 per issue. Steps include runner boot and checkout, dedupe check with Python and gh API, and issue creation with gh CLI.

### Workflow 2 — AI Fix Orchestrator

Approximately 2 to 3 minutes total at about $0.016 to $0.024 per issue (GHA compute only). Steps include runner boot and checkout, budget guard, file collection, AI API call (30 to 90 seconds for Claude or DeepSeek), git apply and push, and PR creation. The AI API call adds additional cost of $0.01 to $0.10 depending on the provider and model.

### Workflow 3 — Validation

Approximately 1.5 minutes total at about $0.012 per issue. Steps include runner boot and checkout, Ruby setup with bundler cache, database setup, and targeted RSpec run.

### Total Per Issue

Workflow 1 at $0.004, Workflow 2 GHA at $0.020, AI API at $0.01 to $0.10, Workflow 3 at $0.012. Total approximately $0.046 to $0.136.

### Free Tier

GitHub's Free plan includes 2,000 minutes per month (enough for about 1,200 issues). Pro includes 3,000 minutes. Team includes 3,000 per org. Enterprise includes 50,000 minutes. At 100 issues per month, you will almost certainly stay at $0 on GHA compute and only pay the AI API costs.

---

## 11. Security Checklist

The following security measures are in place:

- AIFIX_PAT is stored as a repository secret, never in source code.
- ANTHROPIC_API_KEY and DEEPSEEK_API_KEY are stored as secrets.
- No workflow logs the full AI API key.
- Deduplication runs before any AI API calls to prevent wasted spend.
- Diff path whitelist is enforced in bash for app/, spec/, lib/, and config/routes.rb.
- git apply --check dry-run is performed before real apply.
- LLM output is never executed, only applied as a text patch.
- Workflow timeouts prevent runaway runs with a 15-minute maximum.
- Concurrency groups prevent duplicate work per issue and per PR.
- PR creation uses a dedicated bot PAT to limit blast radius if the PAT leaks.
- No workflow writes to main directly, always through PR review.
- All workflow files are in .github/ for easy auditing.

Manual tasks you must handle:

- AIFIX_PAT should be rotated every 90 days.
- If using a bot account, ensure it has 2FA enabled and limited repo access.

---

## 12. Failure and Retry Reference

The pipeline handles failures at each stage gracefully:

New Relic dispatch to Workflow 1: If New Relic is down or the GitHub API returns a 5xx error, New Relic retries per its own workflow configuration.

Dedupe check: If the GitHub search API is down, the system fails open and treats the alert as a new issue, which may create a duplicate.

Issue creation: If the ai-fix label already exists, gh label create with --force handles this.

Workflow 2 triggered on a closed issue: The workflow still runs and the human can close the resulting PR.

Budget guard: If over budget, the step fails and the workflow exits before making any AI call.

File collection: If no files match, the workflow fails fast with an error and no AI spend occurs.

AI API call: If the API returns 429 or 5xx, the job fails. You can add a retry loop around the Python script for resilience. If the AI returns an empty diff, git apply --check rejects it. If the diff touches unsafe paths, the bash whitelist check fails.

git apply: If a merge conflict with main exists, the PR is not created.

git push: If the PAT has expired or been revoked, rotate the PAT.

PR creation: If the PAT lacks permissions, grant the repo scope.

Workflow 3 spec failure: The PR gets a red check and a human must fix it.

Workflow 3 concurrency cancellation: A newer push supersedes the previous run normally.

---

## 13. Known Gotchas

### The GITHUB_TOKEN Cannot Trigger Other Workflows

GitHub's security protection means you must use AIFIX_PAT for the dispatch API call from New Relic, for actions/checkout in Workflow 2, and for gh pr create in Workflow 2. If you forget this, Workflow 2 will appear to succeed but Workflow 3 will never run and the PR will have no test check.

### Deduplication is Eventual-Consistent

GitHub's search index has a lag of about 30 to 60 seconds. If New Relic fires the same alert twice in rapid succession, both may slip through and create duplicate issues. The concurrency group on Workflow 1 mitigates this for parallel runs but not for sequential close runs. Mitigation: New Relic's workflow filter with state set to ACTIVATED prevents most re-fires.

### Cost Tracking is Advisory

The cost_guard.py script reads from a JSON file on a private branch. Two concurrent runs may both read budget OK and both proceed, jointly exceeding the budget. Mitigation: set budgets conservatively at about 50 percent of what you would allow with a database.

### LLM Output Is Untrusted

Claude and DeepSeek occasionally wrap output in markdown fences, include commentary outside the diff, or generate diffs with wrong line numbers. Workflow 2's bash step strips fences and validates paths. If the diff is malformed, git apply --check fails and the workflow exits. No bad code ever reaches your repo.

### Workflow 3 May Run the Full Suite

If the AI's patch changes files that do not have matching spec files, the spec determination step finds nothing and the workflow passes with should_run set to false. For critical issues, you may want to fall back to the full test suite.

### ubuntu-latest Version Drift

GitHub periodically updates ubuntu-latest (currently 24.04, moving to 26.04). Pin to ubuntu-24.04 if you need deterministic behavior.

---

## 14. Testing End-to-End

### Dry Run: Trigger Workflow 1 Manually

Send a curl POST request to the GitHub dispatches API with your AIFIX_PAT as the Authorization bearer token, the proper content type and version headers, and a JSON body with event_type set to new_relic_alert and a client_payload containing test values. Check the Actions tab. Workflow 1 should run and create an issue with the ai-fix label.

### Verify Workflow 2 Triggered

The new issue should have the ai-fix label, which triggers Workflow 2. Watch the Actions tab for the AI Fix Orchestrator workflow to start. If it does not start, check that AIFIX_PAT has the repo scope and that the workflow file exists on the main branch.

### Verify Workflow 3 Triggered

When Workflow 2 creates the PR, check the PR page for a pending AI Fix Validation check. If no check appears, Workflow 2's gh pr create did not use AIFIX_PAT.

### Trigger a Budget Exceeded

Temporarily set the AI_DAILY_BUDGET_USD variable to 0. Trigger a test dispatch. Workflow 2 should fail at the budget guard step without making any AI API calls.

### Trigger a Patch Validation Failure

Craft an issue body that references a file outside the whitelist, such as a path under etc/nginx/nginx.conf. Workflow 2 should fail at the Apply patch in workspace step with an unsafe paths error and no PR should be created.

---

## Summary

This pure GitHub Actions architecture gives you a fully self-contained AI auto-fix pipeline with zero application server to maintain, zero database to provision, zero persistent state to manage, three declarative YAML files that describe the entire system, four small Python scripts using only stdlib, and cost that scales to zero when idle.
