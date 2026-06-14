#!/usr/bin/env python3
"""
Workflow 2: Collect relevant source and spec files from a GitHub issue.

Parses the issue title and body to identify relevant files based on:
  - Stack trace file paths (e.g., app/controllers/foo.rb:42)
  - Class names in the issue body mapped to Rails conventions
  - Companion models for controllers
  - Mirror spec files, request specs, and factories

Outputs:
  files_json  - JSON array of {path, content} objects for AI context
  spec_paths  - newline-separated spec file paths for PR body

Env vars:
    ISSUE_TITLE  - Title of the GitHub issue
    ISSUE_BODY   - Body text of the GitHub issue
"""

import json
import os
import re
import sys
from pathlib import Path

MAX_SOURCE_FILES = 12
MAX_SPEC_FILES = 8
MAX_FILE_BYTES = 80_000
REPO_ROOT = Path(os.environ.get("GITHUB_WORKSPACE", ".")).resolve()

EXCLUDED_PREFIXES = (
    "log/",
    "tmp/",
    "public/",
    "vendor/",
    "node_modules/",
    ".git/",
    "db/schema.rb",
    "db/migrate/",
    "coverage/",
    ".bundle/",
)


def read_file(relative_path: str) -> dict | None:
    abs_path = REPO_ROOT / relative_path
    if not abs_path.is_file():
        return None
    try:
        content = abs_path.read_text(encoding="utf-8", errors="replace")
        if len(content.encode("utf-8")) > MAX_FILE_BYTES:
            content = content.encode("utf-8")[:MAX_FILE_BYTES].decode(
                "utf-8", errors="ignore"
            )
        return {"path": relative_path, "content": content}
    except OSError as e:
        print(f"::warning::Cannot read {relative_path}: {e}", file=sys.stderr)
        return None


def excluded(path: str) -> bool:
    return any(path.startswith(p) for p in EXCLUDED_PREFIXES)


def file_exists(path: str) -> bool:
    return (REPO_ROOT / path).is_file()


def to_snake(name: str) -> str:
    """Convert CamelCase to snake_case, handling consecutive capitals correctly.

    e.g. HTMLParser -> html_parser, OrdersController -> orders_controller
    """
    s = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1_\2", name)
    return re.sub(r"([a-z\d])([A-Z])", r"\1_\2", s).lower()


def paths_from_stacktrace(title: str, body: str) -> list[str]:
    text = f"{title}\n{body}"
    matches = re.findall(r"(app/[^\s:]+\.rb)", text)
    paths = []
    for p in set(matches):
        paths.append(p)
        if "controllers/" in p:
            model_path = p.replace("controllers/", "models/").replace(
                "_controller.rb", ".rb"
            )
            if file_exists(model_path):
                paths.append(model_path)
            service_dir = p.replace("app/controllers/", "app/services/").replace(
                "_controller.rb", ""
            )
            for f in REPO_ROOT.glob(f"{service_dir}/*.rb"):
                rel = str(f.relative_to(REPO_ROOT))
                paths.append(rel)
    return paths


def paths_from_keywords(body: str) -> list[str]:
    class_names = re.findall(
        r"\b([A-Z][a-zA-Z]+(?:Controller|Model|Service|Job|Mailer))\b", body
    )
    paths = []
    for klass in set(class_names):
        if klass.endswith("Controller"):
            # Strip the Controller suffix before deriving model/service paths
            base = to_snake(klass[: -len("Controller")])
            candidates = [
                f"app/controllers/{base}_controller.rb",
                f"app/models/{base}.rb",
            ]
            # Also glob the matching services subdirectory for parity with stacktrace path
            service_dir = f"app/services/{base}"
            for f in REPO_ROOT.glob(f"{service_dir}/*.rb"):
                rel = str(f.relative_to(REPO_ROOT))
                candidates.append(rel)
        else:
            snake = to_snake(klass)
            candidates = [
                f"app/models/{snake}.rb",
                f"app/services/{snake}.rb",
                f"app/jobs/{snake}_job.rb",
                f"app/mailers/{snake}_mailer.rb",
            ]
        for template in candidates:
            if file_exists(template):
                paths.append(template)
    return paths


def collect_specs(source_paths: list[str], body: str) -> list[str]:
    paths = []
    for src in source_paths:
        spec_mirror = src.replace("app/", "spec/", 1).replace(".rb", "_spec.rb")
        if file_exists(spec_mirror):
            paths.append(spec_mirror)
        if "controllers/" in src:
            req = src.replace("app/controllers/", "spec/requests/", 1).replace(
                "_controller.rb", "_spec.rb"
            )
            if file_exists(req):
                paths.append(req)
        if src.startswith("app/models/"):
            model_name = Path(src).stem
            for factory in [
                f"spec/factories/{model_name}s.rb",
                f"spec/factories/{model_name}.rb",
            ]:
                if file_exists(factory):
                    paths.append(factory)

    support_dir = REPO_ROOT / "spec" / "support"
    if support_dir.is_dir():
        keywords = {m.lower() for m in re.findall(r"\b([A-Z][a-zA-Z]+)\b", body)}
        for f in support_dir.rglob("*.rb"):
            try:
                content = f.read_text(encoding="utf-8").lower()
                if any(kw in content for kw in keywords):
                    paths.append(str(f.relative_to(REPO_ROOT)))
            except OSError:
                pass

    for helper in ["spec/spec_helper.rb", "spec/rails_helper.rb"]:
        if file_exists(helper):
            paths.append(helper)

    return paths


def main():
    title = os.environ.get("ISSUE_TITLE", "")
    body = os.environ.get("ISSUE_BODY", "")

    source_paths = list(
        dict.fromkeys(
            p
            for p in paths_from_stacktrace(title, body) + paths_from_keywords(body)
            if not excluded(p)
        )
    )[:MAX_SOURCE_FILES]

    spec_paths = list(
        dict.fromkeys(p for p in collect_specs(source_paths, body) if not excluded(p))
    )[:MAX_SPEC_FILES]

    all_files = []
    for p in source_paths + spec_paths:
        f = read_file(p)
        if f:
            all_files.append(f)

    print(
        f"::notice::Collected {len(source_paths)} source + {len(spec_paths)} spec files",
        file=sys.stderr,
    )

    with open(os.environ["GITHUB_OUTPUT"], "a") as out:
        out.write(f"files_json={json.dumps(all_files)}\n")
        out.write("spec_paths<<EOF\n")
        out.write("\n".join(f"- `{p}`" for p in spec_paths))
        out.write("\nEOF\n")


if __name__ == "__main__":
    main()
