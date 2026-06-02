#!/usr/bin/env python3
"""
Workflow 2: AI fix generation via Claude or DeepSeek.

Sends the issue details and relevant file contents to the configured AI
provider. The AI generates a unified diff that fixes the root cause of the
production exception.

Outputs 'diff' to $GITHUB_OUTPUT — a unified diff string.

Env vars:
    AI_PROVIDER        - "claude" or "deepseek"
    ANTHROPIC_API_KEY  - API key for Anthropic (if provider is claude)
    DEEPSEEK_API_KEY   - API key for DeepSeek (if provider is deepseek)
    ISSUE_NUMBER       - GitHub issue number
    ISSUE_TITLE        - GitHub issue title
    ISSUE_BODY         - GitHub issue body text
    FILES_JSON         - JSON array of {path, content} objects
"""

import json
import os
import sys
import urllib.error
import urllib.request

SYSTEM_PROMPT = """You are a senior Ruby on Rails engineer reviewing a production exception.
Produce a minimal, correct fix.

Rules:
- Output ONLY a unified diff in standard format (--- a/path, +++ b/path)
- Do not add explanations, markdown fences, or commentary
- Fix the root cause, not symptoms
- Add or update RSpec tests for the fix
- Do not modify files unrelated to the exception
- Keep the diff as small as possible
- Diff against branch: main
"""


def build_user_prompt(issue_number: str, title: str, body: str, files: list) -> str:
    file_section = "\n\n".join(
        f"### {f['path']}\n\n```ruby\n{f['content']}\n```" for f in files
    )
    return f"""## GitHub Issue #{issue_number}: {title}

{body}

---

## Relevant Files

{file_section}

---

Produce a unified diff that fixes the exception described above.
The diff must apply cleanly with `git apply` against the main branch.
Output only the diff. Nothing else.
"""


def call_claude(user_prompt: str) -> dict:
    api_key = os.environ["ANTHROPIC_API_KEY"]
    payload = json.dumps(
        {
            "model": "claude-opus-4-20250514",
            "max_tokens": 4096,
            "system": SYSTEM_PROMPT,
            "messages": [{"role": "user", "content": user_prompt}],
        }
    ).encode()

    req = urllib.request.Request(
        "https://api.anthropic.com/v1/messages",
        data=payload,
        headers={
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=120) as resp:
        data = json.loads(resp.read())

    content = data["content"][0]["text"]
    return {
        "diff": content,
        "model": data["model"],
        "prompt_tokens": data["usage"]["input_tokens"],
        "completion_tokens": data["usage"]["output_tokens"],
    }


def call_deepseek(user_prompt: str) -> dict:
    api_key = os.environ["DEEPSEEK_API_KEY"]
    payload = json.dumps(
        {
            "model": "deepseek-coder",
            "max_tokens": 4096,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
        }
    ).encode()

    req = urllib.request.Request(
        "https://api.deepseek.com/v1/chat/completions",
        data=payload,
        headers={
            "Authorization": f"Bearer {api_key}",
            "content-type": "application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=120) as resp:
        data = json.loads(resp.read())

    content = data["choices"][0]["message"]["content"]
    return {
        "diff": content,
        "model": data["model"],
        "prompt_tokens": data["usage"]["prompt_tokens"],
        "completion_tokens": data["usage"]["completion_tokens"],
    }


def main():
    provider = os.environ.get("AI_PROVIDER", "claude").lower()
    issue_number = os.environ["ISSUE_NUMBER"]
    title = os.environ["ISSUE_TITLE"]
    body = os.environ.get("ISSUE_BODY", "")
    files = json.loads(os.environ["FILES_JSON"])

    if not files:
        print(
            "::error::No relevant files collected — cannot generate fix",
            file=sys.stderr,
        )
        sys.exit(1)

    user_prompt = build_user_prompt(issue_number, title, body, files)

    if provider == "claude":
        result = call_claude(user_prompt)
    elif provider == "deepseek":
        result = call_deepseek(user_prompt)
    else:
        print(f"::error::Unknown AI_PROVIDER: {provider}", file=sys.stderr)
        sys.exit(1)

    diff = result["diff"]

    print(
        f"::notice::AI call: {result['model']}, "
        f"{result['prompt_tokens']} in / {result['completion_tokens']} out tokens",
        file=sys.stderr,
    )

    with open(os.environ["GITHUB_OUTPUT"], "a") as out:
        out.write("diff<<EOF_AI_DIFF\n")
        out.write(diff)
        if not diff.endswith("\n"):
            out.write("\n")
        out.write("EOF_AI_DIFF\n")


if __name__ == "__main__":
    try:
        main()
    except urllib.error.HTTPError as e:
        print(
            f"::error::AI API HTTP {e.code}: {e.read().decode()[:500]}", file=sys.stderr
        )
        sys.exit(1)
    except Exception as e:
        print(f"::error::{type(e).__name__}: {e}", file=sys.stderr)
        sys.exit(1)
