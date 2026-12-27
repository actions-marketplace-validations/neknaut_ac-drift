"""Entry point for the GitHub Action defined in action.yml.

Three ways to get the old and new criteria, tried in this order:

1. ``old`` and ``new`` inputs: two files.
2. An ``issues: edited`` event: the issue body before and after the edit.
3. ``ac-files``: files tracked in git, compared with the pull request base.

Inputs arrive as AC_* environment variables (set in action.yml).
"""
from __future__ import annotations

import json
import os
import sys
from typing import List, Optional, Tuple

from .analyze import CONFIDENCE, Result, analyze
from .cli import InputError, _read, git_show
from .github import GitHubError, find_section, select_section, upsert_comment
from .report import render_markdown

Source = Tuple[str, str, str]  # (label, old text, new text)


def _input(name: str, default: str = "") -> str:
    return os.environ.get("AC_" + name.upper().replace("-", "_"), default).strip()


def _event() -> dict:
    path = os.environ.get("GITHUB_EVENT_PATH")
    if not path or not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _thread_number(event: dict) -> Optional[int]:
    """The issue or pull request a comment should go to."""
    if event.get("pull_request"):
        return event["pull_request"].get("number")
    if event.get("issue"):
        return event["issue"].get("number")
    return None


def collect_sources(event: dict, event_name: str) -> Tuple[List[Source], str]:
    old, new = _input("old"), _input("new")
    if old or new:
        if not (old and new):
            raise SystemExit("ac-drift: set both `old` and `new`")
        return [(new, _read(old), _read(new))], "files"
    if event_name == "issues":
        changes = event.get("changes") or {}
        if event.get("action") != "edited" or "body" not in changes:
            return [], "issue"  # opened, labelled, title edit...: nothing to compare
        issue = event.get("issue") or {}
        return [(f"#{issue.get('number')}", changes["body"].get("from") or "", issue.get("body") or "")], "issue"
    files = _input("ac-files").split()
    if not files:
        raise SystemExit("ac-drift: set `ac-files`, or `old` and `new`, or run on `issues: edited`")
    base = _input("base") or ((event.get("pull_request") or {}).get("base") or {}).get("sha") or "HEAD~1"
    return [(f, git_show(base, f), _read(f) if os.path.exists(f) else "") for f in files], "git"


def _append(var: str, text: str) -> None:
    path = os.environ.get(var)
    if path:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(text)


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
        except (AttributeError, ValueError):
            pass

    event = _event()
    try:
        sources, mode = collect_sources(event, os.environ.get("GITHUB_EVENT_NAME", ""))
    except InputError as exc:
        print(f"::error::ac-drift: {exc}")
        return 2
    section = _input("section") or None
    min_conf = _input("min-confidence", "medium") or "medium"

    require = _input("require-section", "auto").lower()
    needs_section = require == "true" or (require == "auto" and mode == "issue")

    results: List[Tuple[str, Result]] = []
    for label, old, new in sources:
        if needs_section:
            old_part, new_part = find_section(old, section), find_section(new, section)
            if old_part is None and new_part is None:
                # Most issues are not stories; editing a bug report must not trigger a comment.
                print(f"ac-drift: {label} has no {section or 'Acceptance criteria'} section, skipped")
                continue
            # A section that was just added (or removed) compares against nothing.
            old, new = old_part or "", new_part or ""
        else:
            try:
                old, new = select_section(old, section), select_section(new, section)
            except ValueError as exc:
                print(f"::error::ac-drift: {label}: {exc}")
                return 2
        res = analyze(old, new, _input("repo", ".") or ".", min_confidence=min_conf)
        results.append((label, res))

    changed = [(label, res) for label, res in results if res.changes]
    if len(changed) == 1:
        report = render_markdown(changed[0][1])
    else:
        report = "\n".join(render_markdown(res, title=f"ac-drift · {label}") for label, res in changed)
    if not changed:
        report = "## ac-drift\n\nNo acceptance criteria changed.\n"
    print(report)
    _append("GITHUB_STEP_SUMMARY", report + "\n")

    findings = [f for _, res in results for f in res.findings()]
    counts = {level: sum(1 for f in findings if f.confidence == level) for level in ("high", "medium", "low")}
    untested = sum(len(c.untested) for _, res in results for c in res.changes)
    _append("GITHUB_OUTPUT", "".join(f"{k}={v}\n" for k, v in
                                     {"findings": len(findings), **counts, "untested": untested}.items()))

    comment = _input("comment", "auto").lower()
    wants_comment = comment == "true" or (comment == "auto" and mode == "issue")
    number = _thread_number(event)
    if wants_comment and changed and number and os.environ.get("GITHUB_REPOSITORY"):
        owner, repo = os.environ["GITHUB_REPOSITORY"].split("/", 1)
        intro = ("The acceptance criteria changed. These tests may still check the old version.\n\n"
                 if findings else "The acceptance criteria changed. No test seems to check the old version.\n\n")
        try:
            what = upsert_comment(owner, repo, number, intro + report)
            print(f"ac-drift: {what} comment on #{number}")
        except GitHubError as exc:
            print(f"::warning::ac-drift could not comment on #{number}: {exc}")

    fail_on = _input("fail-on", "never") or "never"
    if fail_on != "never" and any(CONFIDENCE[f.confidence] >= CONFIDENCE[fail_on] for f in findings):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
