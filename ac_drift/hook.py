"""Run ac-drift where the criteria change: after an AI agent edits a spec, or before a commit.

    ac-drift --hook claude-code        reads a Claude Code PostToolUse event from standard input
    ac-drift --hook pre-commit FILE... checks the spec files that are about to be committed

Both compare a spec file with its last committed version and say which tests are stale.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from typing import List, Optional, Tuple

from .analyze import CONFIDENCE, Result, analyze_history, best_by_test
from .cli import InputError, _git, _read, git_show
from .github import find_section, select_sections
from .report import _name, _plural, _status, render_text

# Where spec tools keep their specs (Spec Kit, Kiro, OpenSpec) and where teams keep stories. A
# Markdown file anywhere else is read only if it has an "Acceptance criteria" heading.
_SPEC_PATH = re.compile(
    r"(?:^|/)(?:specs?|stories|requirements|acceptance|ac|openspec|\.kiro)/|(?:^|/)(?:spec|requirements|story)\.md$", re.I)
_SHOWN = 15  # tests listed in a note to an agent; its context is not the place for hundreds


def _check(path: str, min_confidence: str) -> Optional[Tuple[str, Result]]:
    """The spec file's name in the repository and what changed since the last commit, or None
    for a file that is not a spec, has no committed version, or did not change."""
    if not path.lower().endswith((".md", ".markdown")) or not os.path.isfile(path):
        return None
    folder = os.path.dirname(os.path.abspath(path))
    top = _git(["rev-parse", "--show-toplevel"], folder)
    if top.returncode != 0:
        return None
    root = top.stdout.decode("utf-8", "replace").strip()
    old = git_show("HEAD", path)
    if old is None:
        return None
    new = _read(path)
    name = os.path.relpath(os.path.realpath(path), os.path.realpath(root)).replace(os.sep, "/")
    if old == new or not (_SPEC_PATH.search(name) or find_section(old) is not None or find_section(new) is not None):
        return None
    olds, new = select_sections([old], new, None)
    return name, analyze_history(olds, new, root, min_confidence=min_confidence)


def _note(name: str, res: Result) -> str:
    """What the agent is told, next to the result of its edit."""
    stale = len(best_by_test(res.findings()))
    out = [f"ac-drift: {name} now differs from the last commit, and {_plural(stale, 'test')} may still assert "
           "the old criteria."]
    left = _SHOWN
    for ch in res.changes:
        if not ch.findings or left <= 0:
            continue
        out += ["", f"{_name(ch)} ({_status(ch)})"]
        if ch.old:
            out.append(f"  was: {ch.old.text}")
        if ch.new:
            out.append(f"  now: {ch.new.text}")
        for f in ch.findings[:left]:
            hit = f.hits[0]
            why = f"uses the removed word {hit.found}" if hit.kind == "word" else hit.code.strip()
            out.append(f"  - {f.path}:{hit.line} {f.test} ({f.confidence}): {why}")
        left -= len(ch.findings)
        if ch.untested:
            out.append(f"  no test checks this yet: {', '.join(ch.untested)}")
    if len(res.findings()) > _SHOWN:
        out += ["", f"Only the first {_SHOWN} are listed: run the ac-drift skill to see all of them."]
    out += ["", "Before you finish, check each of these tests against the new criteria: update it, or tell the "
                "user why it should stay (a comment with `ac-drift: ignore` keeps it quiet). Do not weaken a test "
                "or change the spec only to make them agree."]
    return "\n".join(out)


def _claude_code(min_confidence: str) -> int:
    """A hook must never get in the agent's way: anything unexpected means silence."""
    if os.environ.get("AC_DRIFT_HOOK", "").strip().lower() in ("off", "0", "false", "no"):
        return 0
    try:
        stream = getattr(sys.stdin, "buffer", None)
        data = stream.read().decode("utf-8", "replace") if stream is not None else sys.stdin.read()
        event = json.loads(data)
        path = os.path.join(event.get("cwd") or ".", event["tool_input"]["file_path"])
        checked = _check(path, min_confidence)
        if checked and checked[1].findings():
            print(json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse",
                                                     "additionalContext": _note(*checked)}}))
    except Exception:  # noqa: BLE001 - see the docstring
        pass
    return 0


def _pre_commit(files: List[str], fail_on: str, min_confidence: str) -> int:
    status = 0
    for path in files:
        try:
            checked = _check(path, min_confidence)
        except InputError as exc:
            print(f"ac-drift: {exc}", file=sys.stderr)
            status = 2
            continue
        if not checked or not checked[1].findings():
            continue
        name, res = checked
        print(f"{name}\n{render_text(res)}")
        if fail_on != "never" and any(CONFIDENCE[f.confidence] >= CONFIDENCE[fail_on] for f in res.findings()):
            status = max(status, 1)
    return status


def main(argv: List[str]) -> int:
    p = argparse.ArgumentParser(prog="ac-drift", description="Check spec files where they change. See docs/agents.md.")
    p.add_argument("--hook", required=True, choices=["claude-code", "pre-commit"],
                   help="claude-code: after an agent's edit; pre-commit: before a commit")
    p.add_argument("files", nargs="*", help="pre-commit: the files about to be committed")
    p.add_argument("--fail-on", choices=["never", "low", "medium", "high"], default="high",
                   help="pre-commit: exit 1 when a finding at this level or above exists (default: high)")
    p.add_argument("--min-confidence", choices=["low", "medium", "high"], default="medium",
                   help="hide weaker findings (default: medium)")
    args = p.parse_args(argv)
    if args.hook == "claude-code":
        return _claude_code(args.min_confidence)
    return _pre_commit(args.files, args.fail_on, args.min_confidence)
