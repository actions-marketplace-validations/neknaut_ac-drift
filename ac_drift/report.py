"""Render an analysis result as plain text, Markdown (PR comments) or JSON."""
from __future__ import annotations

import json
import re
from typing import Callable, Dict, List, Tuple

from .analyze import Change, Finding, Hit, Result, best_by_test


def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def _diff_summary(ch: Change) -> List[str]:
    parts: List[str] = []
    for i, old in enumerate(ch.removed_numbers):
        new = ch.number_map.get(i)
        parts.append(f"{old.label} → {new.label}" if new else f"−{old.label}")
    mapped = set(ch.number_map.values()) if ch.number_map else set()
    parts += [f"+{n.label}" for n in ch.added_numbers if n not in mapped]
    for s in ch.removed_strings:
        new = ch.string_map.get(s)
        parts.append(f'"{s}" → "{new}"' if new is not None else f'−"{s}"')
    if not ch.string_map:
        parts += [f'+"{s}"' for s in ch.added_strings]
    parts += [f"−{w}" for w in ch.removed_words[:8]]
    if ch.meaning_text:
        parts.append(ch.meaning_text)
    return parts


def value_line(f: Finding) -> int:
    """The line to look at: where the old value is written, or else where the test starts."""
    return next((h.line for h in f.hits if h.kind in ("value", "boundary", "string", "name")), f.line)


def _loose(ch: Change) -> Tuple[str, List[Tuple[str, List[int]]]]:
    """What to say above the tests that are only listed, and their lines, file by file."""
    lines: Dict[str, List[int]] = {}
    for f in ch.findings:
        if not f.tied:
            lines.setdefault(f.path, []).append(value_line(f))
    n = sum(map(len, lines.values()))
    tests = "test uses" if n == 1 else "tests use"
    head = f"{n} more {tests} these values, with nothing else tying them to this rule"
    return (head if n else ""), [(path, sorted(lines[path])) for path in sorted(lines)]


def headline(res: Result) -> str:
    if not res.changes:
        return "ac-drift: no acceptance criteria changed."
    statuses = {}
    for c in res.changes:
        status = "changed earlier" if c.earlier else c.status
        statuses[status] = statuses.get(status, 0) + 1
    what = ", ".join(f"{n} {s}" for s, n in statuses.items())
    found = best_by_test(res.findings())
    per_level = list(found.values())
    levels = ", ".join(f"{per_level.count(l)} {l}" for l in ("high", "medium", "low") if l in per_level)
    tests = f"{_plural(len(found), 'test')} to review" + (f" ({levels})" if levels else "")
    ignored = f" ({res.ignored} ignored)" if res.ignored else ""
    return f"ac-drift: {what} · {tests} · scanned {_plural(res.files, 'file')}, {_plural(res.tests, 'test')}{ignored}"


NOTHING_SCANNED = ("no test files were found, so nothing was checked: point --repo at the project, "
                   "or name your test files with --include")


def _name(ch: Change) -> str:
    return f"{ch.label} (was {ch.was})" if ch.was else ch.label


def _status(ch: Change) -> str:
    return f"{ch.status} in an earlier edit" if ch.earlier else ch.status


# -- text ---------------------------------------------------------------------------

# ANSI colours for a terminal, by role. docs/make_demo.py draws docs/demo.svg from them.
STYLES = {"accent": "36", "muted": "90", "del": "31", "add": "32", "high": "1;31", "medium": "33", "low": "34"}
_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")

Paint = Callable[[str, str], str]


def strip_ansi(text: str) -> str:
    return _ANSI_RE.sub("", text)


def _plain(text: str, role: str) -> str:
    return text


def _ansi(text: str, role: str) -> str:
    """Colour each line on its own, so a line never leaves the terminal coloured."""
    return "\n".join(f"\x1b[{STYLES[role]}m{line}\x1b[0m" if line else line for line in text.split("\n"))


def _hit_text(hit: Hit, paint: Paint = _plain) -> List[str]:
    if hit.kind == "word":
        return [f"{hit.code} removed word: {hit.found}"]
    gutter = f"{hit.line:>5} |"
    lines = [f"{paint(gutter, 'muted')} {hit.code}"]
    note = {"boundary": f"boundary of {hit.found}", "name": f"test name uses {hit.found}",
            "meaning": f"same subject ({hit.found}), but the rule changed"}.get(hit.kind)
    detail = "; ".join(x for x in (note, hit.suggest) if x)
    if detail:
        lines.append(f"{paint(' ' * 5 + ' |', 'muted')} {paint(detail, 'add')}")
    return lines


def render_text(res: Result, color: bool = False) -> str:
    """The report for a terminal; ``color`` adds ANSI colours and changes nothing else."""
    paint = _ansi if color else _plain
    head = headline(res)
    out = [paint("ac-drift:", "accent") + head[len("ac-drift:"):]]
    if res.changes and not res.files:
        out.append(paint("warning: " + NOTHING_SCANNED, "medium"))
    for ch in res.changes:
        out.append("")
        out.append(f"{paint(_name(ch), 'accent')}  {paint(_status(ch), 'muted')}")
        if ch.old:
            out.append(f"  {paint(f'- {ch.old.text}', 'del')}")
        if ch.new:
            out.append(f"  {paint(f'+ {ch.new.text}', 'add')}")
        diff = _diff_summary(ch)
        if diff:
            out.append(f"  {paint('diff:', 'muted')} {paint('  '.join(diff), 'accent')}")
        for f in ch.findings:
            if not f.tied:
                continue
            level = f.confidence.upper()
            out.append(f"  {paint(level, f.confidence)}{' ' * (7 - len(level))} {f.path}:{f.line}  {f.test}")
            for hit in f.hits:
                out += [f"          {x}" for x in _hit_text(hit, paint)]
        head, files = _loose(ch)
        if head:
            out.append(f"  {paint(head + ':', 'muted')}")
            out += [f"    {path}:{', '.join(map(str, lines))}" for path, lines in files]
        if ch.old and not ch.findings and res.files and (
                ch.removed_numbers or ch.removed_strings or ch.removed_words or ch.meaning):
            out.append(f"  {paint('no test seems to assert the old wording', 'muted')}")
        if ch.untested:
            untested = f"untested: {', '.join(ch.untested)} (no test uses this yet)"
            out.append(f"  {paint(untested, 'medium')}")
    if res.changes and res.unchanged:
        out.append("")
        out.append(f"{_plural(res.unchanged, 'criterion')} unchanged.".replace("criterions", "criteria"))
    return "\n".join(out) + "\n"


# -- markdown -----------------------------------------------------------------------


def _code(text: str) -> str:
    text = text.replace("|", "\\|")
    return f"`` {text} ``" if "`" in text else f"`{text}`"


def _prose(text: str) -> str:
    """Quoted criteria are someone else's text: no HTML, and no @mention that pings people."""
    text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return re.sub(r"@(?=\w)", "@\u200b", text)


def fit(text: str, limit: int) -> str:
    """Cut a report at a line break so that it stays within ``limit`` characters."""
    if len(text) <= limit:
        return text
    note = "\n\n*Report shortened. The rest is in the job summary or the command-line output.*\n"
    room = limit - len(note) - len("\n</details>")
    cut = text.rfind("\n", 0, room)
    kept = text[:cut if cut > 0 else room]
    if kept.count("<details>") > kept.count("</details>"):
        kept += "\n</details>"  # or the note would be folded away with the list
    return kept + note


Locate = Callable[[str, int], str]  # (path, line) -> how a place in a test file is shown


def _place(path: str, line: int) -> str:
    # Escape what Markdown would read as formatting: "__tests__" would be bold, "test_a.py" is fine.
    return re.sub(r"[\\\[\]|*`<]|(?<![^\W_])_|_(?![^\W_])", r"\\\g<0>", f"{path}:{line}")


def render_markdown(res: Result, title: str = "ac-drift", locate: Locate = _place) -> str:
    out = [f"## {title}", "", headline(res).replace("ac-drift: ", "")]
    if res.changes and not res.files:
        out += ["", "> [!WARNING]", "> No test files were found, so nothing was checked. Point `repo` (`--repo`) at the "
                "folder with the tests, or name the test files with `include` (`--include`)."]
    for ch in res.changes:
        out += ["", f"### {_prose(_name(ch))} · {_status(ch)}"]
        if ch.old:
            out.append(f"> ~~{_prose(ch.old.text)}~~" + ("" if ch.new else " (removed)"))
        if ch.new:
            out.append(f"> {_prose(ch.new.text)}")
        diff = _diff_summary(ch)
        if diff:
            out += ["", "Changed: " + ", ".join(_code(d) for d in diff)]
        if any(f.tied for f in ch.findings):
            out += ["", "| Confidence | Test | Evidence | Suggested |", "|---|---|---|---|"]
            for f in (f for f in ch.findings if f.tied):
                for i, hit in enumerate(f.hits):
                    first = i == 0
                    conf = f"**{f.confidence}**" if first else ""
                    place = locate(f.path, hit.line)
                    test = f"{_code(f.test)}<br>{place}" if first else place
                    if hit.kind == "word":
                        evidence = f"{hit.code} removed word {_code(hit.found)}"
                    else:
                        evidence = _code(hit.code) + {"boundary": " (boundary)", "meaning": " (same subject, the rule changed)"}.get(hit.kind, "")
                    out.append(f"| {conf} | {test} | {evidence} | {_code(hit.suggest) if hit.suggest else ''} |")
        head, files = _loose(ch)
        if head:
            out += ["", "<details>", f"<summary>{head}</summary>", ""]
            out += [f"- {locate(path, lines[0])}" + "".join(f", {line}" for line in lines[1:])
                    for path, lines in files]
            out += ["", "</details>"]
        if ch.untested:
            out += ["", "Untested: " + ", ".join(_code(u) for u in ch.untested)]
    return "\n".join(out) + "\n"


# -- json ---------------------------------------------------------------------------


def _finding(f: Finding) -> dict:
    return {
        "path": f.path, "test": f.test, "line": f.line, "end": f.end, "score": f.score,
        "confidence": f.confidence, "tied": f.tied, "context": f.context,
        "hits": [
            {"line": h.line, "kind": h.kind, "code": h.code, "matches": h.found, "suggest": h.suggest}
            for h in f.hits
        ],
    }


def to_dict(res: Result) -> dict:
    return {
        "summary": {
            "changed_criteria": len(res.changes), "unchanged_criteria": res.unchanged,
            "files": res.files, "tests": res.tests, "ignored_tests": res.ignored, "findings": len(res.findings()),
            "high": res.count("high"), "medium": res.count("medium"), "low": res.count("low"),
        },
        "criteria": [
            {
                "id": ch.label, "was": ch.was, "status": ch.status, "earlier": ch.earlier,
                "old": ch.old.text if ch.old else None, "new": ch.new.text if ch.new else None,
                "old_line": ch.old.line if ch.old else None, "new_line": ch.new.line if ch.new else None,
                "removed": {"numbers": [n.label for n in ch.removed_numbers], "strings": ch.removed_strings, "words": ch.removed_words},
                "added": {"numbers": [n.label for n in ch.added_numbers], "strings": ch.added_strings, "words": ch.added_words},
                "meaning": ch.meaning_text or None,
                "findings": [_finding(f) for f in ch.findings],
                "untested": ch.untested,
            }
            for ch in res.changes
        ],
    }


def render_json(res: Result) -> str:
    return json.dumps(to_dict(res), ensure_ascii=False, indent=2) + "\n"
