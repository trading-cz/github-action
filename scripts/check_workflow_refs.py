#!/usr/bin/env python3
"""Check that cross-repo reusable workflow references resolve on GitHub.

Scans the checked-out repository's `.github/workflows/*.yml` files for
`uses:` values of the form `{owner}/{repo}/.github/workflows/{file}@{ref}`
(job-level reusable workflow calls) and verifies each file exists on GitHub
at the referenced ref, via the GitHub API through `gh`.

Extraction is line-based with comment handling, not a full YAML parser:
- lines whose first non-whitespace character is `#` are skipped
- trailing inline comments are stripped
- only values matching the strict pattern above are considered
This is exact for the workflow grammar (single-line scalar `uses:` values;
expressions are not allowed in `jobs.<job_id>.uses`).

Exit code: 0 when every reference resolves, 1 otherwise.

Authentication: uses the `gh` CLI. `GH_TOKEN`/`GITHUB_TOKEN` from the
environment are picked up automatically. Without a token that can read
private repositories, references to private repos are reported UNVERIFIED
and fail the check (a reference the gate cannot verify must not pass).
"""

from __future__ import annotations

import re
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

WORKFLOW_DIR = ".github/workflows"
# {owner}/{repo}/.github/workflows/{file}@{ref} — reusable workflow refs only.
REF_PATTERN = re.compile(
    r"^(?P<owner>[\w.-]+)/(?P<repo>[\w.-]+)/(?P<path>\.github/workflows/[\w./-]+\.(?:yml|yaml))@(?P<ref>\S+)$"
)
USES_LINE = re.compile(r"^(?P<indent>\s*)-?\s*uses:\s*(?P<value>.+)$")


def strip_inline_comment(value: str) -> str:
    """Remove a trailing YAML inline comment (values never contain ` #`)."""
    return re.sub(r"\s+#.*$", "", value).strip()


def iter_references(root: Path) -> Iterator[tuple[Path, int, str]]:
    """Yield (workflow_file, line_number, reference) for every cross-repo reusable workflow ref."""
    workflow_dir = root / WORKFLOW_DIR
    if not workflow_dir.is_dir():
        return
    for workflow in sorted([*workflow_dir.glob("*.yml"), *workflow_dir.glob("*.yaml")]):
        for lineno, raw in enumerate(workflow.read_text(encoding="utf-8").splitlines(), 1):
            if raw.lstrip().startswith("#"):
                continue
            match = USES_LINE.match(raw)
            if match is None:
                continue
            value = strip_inline_comment(match.group("value")).strip("'\"")
            if REF_PATTERN.match(value):
                yield workflow, lineno, value


def run_gh(arguments: list[str]) -> subprocess.CompletedProcess[str]:
    """Thin wrapper so tests can fake the GitHub CLI."""
    return subprocess.run(
        ["gh", "api", *arguments], capture_output=True, text=True, check=False
    )


def check_reference(reference: str) -> tuple[str, str]:
    """Return (status, detail) for one reference. status ∈ PASS|FAIL|UNVERIFIED|ERROR."""
    match = REF_PATTERN.match(reference)
    if match is None:  # defensive; callers only pass matching values
        return "ERROR", "does not match the reference pattern"
    owner = match.group("owner")
    repo = match.group("repo")
    path = match.group("path")
    ref = match.group("ref")
    result = run_gh([f"repos/{owner}/{repo}/contents/{path}?ref={ref}"])
    if result.returncode == 0:
        return "PASS", ""
    stderr = result.stderr or ""
    if "404" in stderr:
        return "FAIL", "not found on GitHub"
    if "401" in stderr or "403" in stderr:
        return "UNVERIFIED", "no access (private repo? run with a read token)"
    detail = stderr.strip().splitlines()[-1] if stderr.strip() else f"gh exit {result.returncode}"
    return "ERROR", detail


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    root = Path(args[0]).resolve() if args else Path.cwd()

    rows = [(str(wf.relative_to(root)), lineno, ref) for wf, lineno, ref in iter_references(root)]
    print(f"Checking {len(rows)} cross-repo workflow reference(s) in {root}")
    failures = 0
    for file_line, lineno, reference in rows:
        status, detail = check_reference(reference)
        detail_text = f" ({detail})" if detail else ""
        print(f"{status:10} {file_line}:{lineno}  {reference}{detail_text}")
        if status != "PASS":
            failures += 1
    print(f"Result: {failures} reference(s) not verified — {'PR blocked' if failures else 'all OK'}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
