"""Entry point for the GitHub Action defined in action.yml.

Three ways to get the old and new criteria, tried in this order:

1. ``old`` and ``new`` inputs: two files.
2. An ``issues: edited`` event: the issue body now, against every earlier version of it.
3. ``ac-files``: files tracked in git, compared with the pull request base.

Inputs arrive as AC_* environment variables (set in action.yml).
"""
from __future__ import annotations

import json
import os
import re
import sys
import urllib.parse
from typing import List, Optional, Sequence, Tuple

from .analyze import CONFIDENCE, Change, Finding, Result, analyze_history, best_by_test
from .cli import InputError, _git, _read, git_show
from .criteria import parse_criteria
from .github import GitHubError, earlier_texts, find_section, issue_revisions, select_sections, upsert_comment
from .report import Locate, _place, fit, render_markdown

COMMENT_LIMIT = 65_000  # GitHub rejects comments over 65,536 characters
SUMMARY_LIMIT = 300_000  # and job summaries over 1 MiB (characters can take several bytes)
ANNOTATION_LIMIT = 10  # GitHub shows 10 warnings per step and drops the rest
QUOTE_LIMIT = 160  # characters of a criterion quoted in an annotation

Source = Tuple[str, str, str]  # (label, old text, new text)


def _input(name: str, default: str = "") -> str:
    return os.environ.get("AC_" + name.upper().replace("-", "_"), default).strip()


def _choice(name: str, default: str, allowed: Sequence[str]) -> str:
    value = _input(name).lower() or default
    if value not in allowed:
        raise InputError(f"input `{name}` must be one of {', '.join(allowed)}, not {value!r}")
    return value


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
    sources: List[Source] = []
    missing = []
    for f in files:
        old = git_show(base, f)
        if old is None and not os.path.exists(f):
            missing.append(f)
        else:
            sources.append((f, old or "", _read(f) if os.path.exists(f) else ""))
    if missing:  # a typo in the workflow would otherwise pass forever
        what = f"input `ac-files`: not found in {base} or in the checkout: {', '.join(missing)}"
        if not sources:
            raise InputError(what)
        print(f"::warning::ac-drift: {_escape(what)}, skipped")
    return sources, "git"


def _issue_history(number: int, before: str, after: str) -> List[str]:
    """Earlier bodies of the issue, newest first, starting with the one before this edit."""
    olds = [before]
    if os.environ.get("GITHUB_REPOSITORY"):
        owner, repo = os.environ["GITHUB_REPOSITORY"].split("/", 1)
        try:
            olds += [t for t in earlier_texts(issue_revisions(owner, repo, number), after) if t != before]
        except GitHubError as exc:
            print(f"::warning::ac-drift could not read the edit history of #{number}, "
                  f"comparing with the previous version only: {exc}")
    return olds


def _criteria(document: str) -> List[Tuple[Optional[str], str]]:
    """What a document says, leaving aside on which lines it says it."""
    return [(c.id, c.text) for c in parse_criteria(document)]


def _distinct(texts: Sequence[str]) -> List[str]:
    return list(dict.fromkeys(texts))


def _linker(repo: str) -> Locate:
    """Show places as links to the scanned commit, with paths from the top of the repository.

    Falls back to plain paths when the scanned folder is not a checkout of this repository.
    """
    name = os.environ.get("GITHUB_REPOSITORY")
    folder = repo if os.path.isdir(repo) else os.path.dirname(os.path.abspath(repo))
    if not name or not os.path.isdir(folder):
        return _place
    facts = []
    for args in (["rev-parse", "HEAD"], ["rev-parse", "--show-prefix"], ["remote", "get-url", "origin"]):
        out = _git(args, folder)
        if out.returncode != 0:
            return _place
        facts.append(out.stdout.decode(errors="replace").strip())
    commit, prefix, origin = facts
    if not re.search(r"[/:]" + re.escape(name) + r"(?:\.git)?/?$", origin, re.I):
        return _place
    base = f"{os.environ.get('GITHUB_SERVER_URL', 'https://github.com').rstrip('/')}/{name}/blob/{commit}/"

    def locate(path: str, line: int) -> str:
        full = prefix + path
        label = re.sub(r"([\\\[\]|*_`<])", r"\\\1", f"{full}:{line}")
        return f"[{label}]({base}{urllib.parse.quote(full)}#L{line})"

    return locate


def _glossary() -> Optional[dict]:
    path = _input("glossary")
    if not path:
        return None
    try:
        glossary = json.loads(_read(path))
    except ValueError as exc:
        raise InputError(f"input `glossary`: {path} is not JSON: {exc}") from exc
    if not isinstance(glossary, dict) or not all(isinstance(v, str) for v in glossary.values()):
        raise InputError('input `glossary` must be a JSON object of words, such as {"basket": "cart"}')
    return glossary


def _escape(text: str, prop: bool = False) -> str:
    """Workflow commands end at a newline, and properties at a comma or colon."""
    text = text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
    return text.replace(":", "%3A").replace(",", "%2C") if prop else text


def _short(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= QUOTE_LIMIT else text[:QUOTE_LIMIT - 1] + "…"


def annotations(results: Sequence[Tuple[str, Result]], repo: str) -> List[str]:
    """``::warning`` commands that put each flagged test on its line in the pull request's diff."""
    root = os.environ.get("GITHUB_WORKSPACE") or os.getcwd()
    folder = os.path.abspath(repo if os.path.isdir(repo) else os.path.dirname(repo) or ".")
    places: dict = {}  # (path, line) -> [(score, finding, change)], one annotation per place
    for _, res in results:
        for ch in res.changes:
            for f in ch.findings:
                hit = next((h for h in f.hits if h.kind in ("value", "boundary", "string", "name")), None)
                line = hit.line if hit else f.line
                places.setdefault((f.path, line), []).append((f.score, f, ch))
    ranked = sorted(places.items(), key=lambda item: (-max(s for s, _, _ in item[1]), item[0]))
    out: List[str] = []
    for (path, line), found in ranked[:ANNOTATION_LIMIT]:
        try:
            full = os.path.relpath(os.path.join(folder, path), root).replace(os.sep, "/")
        except ValueError:  # on another drive than the checkout (Windows)
            continue
        if full.startswith("../"):
            continue  # outside the checkout: GitHub could not place it
        found.sort(key=lambda item: -item[0])
        level = "warning" if any(f.confidence != "low" for _, f, _ in found) else "notice"
        test = found[0][1].test
        labels = ", ".join(dict.fromkeys(ch.label for _, _, ch in found))
        out.append(f"::{level} file={_escape(full, True)},line={line},"
                   f"title={_escape(f'ac-drift: {test} may check old criteria ({labels})', True)}::"
                   + _escape("\n".join(_annotation_text(f, ch) for _, f, ch in found)))
    return out


def _annotation_text(f: Finding, ch: Change) -> str:
    lines = [f"{ch.label} ({f.confidence}): " + (f'was "{_short(ch.old.text)}"' if ch.old else "")]
    lines[0] += f', now "{_short(ch.new.text)}"' if ch.new else ", now removed"
    suggest = [h.suggest for h in f.hits if h.suggest]
    if suggest:
        lines.append("Suggested: " + "; ".join(dict.fromkeys(suggest)))
    return "\n".join(lines)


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
        min_conf = _choice("min-confidence", "medium", ("low", "medium", "high"))
        fail_on = _choice("fail-on", "never", ("never", "low", "medium", "high"))
        require = _choice("require-section", "auto", ("auto", "true", "false"))
        comment = _choice("comment", "auto", ("auto", "true", "false"))
        annotate = _choice("annotations", "true", ("true", "false")) == "true"
        glossary = _glossary()
        repo = _input("repo", ".") or "."
        if not os.path.exists(repo):  # "no test files" would let fail-on pass
            raise InputError(f"input `repo`: {repo} does not exist")
        sources, mode = collect_sources(event, os.environ.get("GITHUB_EVENT_NAME", ""))
    except InputError as exc:
        print(f"::error::ac-drift: {exc}")
        return 2
    section = _input("section") or None
    if fail_on != "never" and CONFIDENCE[fail_on] < CONFIDENCE[min_conf]:
        min_conf = fail_on  # do not fail on something the report hides
    needs_section = require == "true" or (require == "auto" and mode == "issue")

    results: List[Tuple[str, Result]] = []
    for label, old, new in sources:
        if mode == "issue":
            olds = _issue_history(event["issue"]["number"], old, new)
        else:
            olds = [old]
        if needs_section:
            old_part, new_part = find_section(old, section), find_section(new, section)
            if old_part is None and new_part is None:
                # Most issues are not stories; editing a bug report must not trigger a comment.
                print(f"ac-drift: {label} has no {section or 'Acceptance criteria'} section, skipped")
                continue
            # A section that was just added (or removed) compares against nothing.
            old, new = old_part or "", new_part or ""
            olds = [old] + [p for p in (find_section(t, section) for t in olds[1:]) if p is not None]
        else:
            try:
                olds, new = select_sections(olds, new, section)
            except ValueError as exc:
                print(f"::error::ac-drift: {label}: {exc}")
                return 2
        if mode == "issue" and _criteria(olds[0]) == _criteria(new):
            print(f"ac-drift: the criteria in {label} did not change in this edit")
            continue
        olds = _distinct(olds)
        res = analyze_history(olds, new, repo, min_confidence=min_conf, also=_input("include").split(),
                              exclude=_input("exclude").split(), glossary=glossary)
        results.append((label, res))

    changed = [(label, res) for label, res in results if res.changes]
    locate = _linker(repo) if changed else _place
    if len(changed) == 1:
        report = render_markdown(changed[0][1], locate=locate)
    else:
        report = "\n".join(render_markdown(res, title=f"ac-drift · {label}", locate=locate) for label, res in changed)
    if not changed:
        report = "## ac-drift\n\nNo acceptance criteria changed.\n"
    print(report)
    if annotate:
        for command in annotations(changed, repo):
            print(command)
    _append("GITHUB_STEP_SUMMARY", fit(report, SUMMARY_LIMIT) + "\n")

    findings = [f for _, res in results for f in res.findings()]
    levels = list(best_by_test(findings).values())  # outputs count tests, as the report's summary does
    counts = {level: levels.count(level) for level in ("high", "medium", "low")}
    untested = sum(len(c.untested) for _, res in results for c in res.changes)
    _append("GITHUB_OUTPUT", "".join(f"{k}={v}\n" for k, v in
                                     {"findings": len(levels), **counts, "untested": untested}.items()))

    wants_comment = comment == "true" or (comment == "auto" and mode == "issue")
    number = _thread_number(event)
    if wants_comment and changed and number and os.environ.get("GITHUB_REPOSITORY"):
        owner, repo = os.environ["GITHUB_REPOSITORY"].split("/", 1)
        intro = ("The acceptance criteria changed. These tests may still check the old version.\n\n"
                 if findings else "The acceptance criteria changed. No test seems to check the old version.\n\n")
        try:
            what = upsert_comment(owner, repo, number, fit(intro + report, COMMENT_LIMIT))
            print(f"ac-drift: {what} comment on #{number}")
        except GitHubError as exc:
            print(f"::warning::ac-drift could not comment on #{number}: {exc}")
    elif comment == "true" and mode != "issue" and number and os.environ.get("GITHUB_REPOSITORY"):
        # The pull request no longer changes the criteria: do not leave an old report standing.
        owner, repo = os.environ["GITHUB_REPOSITORY"].split("/", 1)
        try:
            upsert_comment(owner, repo, number, report, create=False)
        except GitHubError as exc:
            print(f"::warning::ac-drift could not update its comment on #{number}: {exc}")

    if fail_on != "never" and any(CONFIDENCE[f.confidence] >= CONFIDENCE[fail_on] for f in findings):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
