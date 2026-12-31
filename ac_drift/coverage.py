"""Which criteria have a test and which do not: a check on the tests of one version of a spec.

A criterion counts as tested when a test names its ID, or asserts one of its values and shares
its words, or, for a rule without values, is named after it. Words or values alone are not
enough: a 3 in an unrelated test is not a daily cap of 3.
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence

from .analyze import CONFIDENCE, FILLER, _diff, _has_string, _score, _unique
from .criteria import Criterion, parse_criteria
from .github import _headings
from .report import NOTHING_SCANNED, _ansi, _code, _place, _plain, _plural, _prose
from .scan import Unit, _indent, collect_units
from .text import Lexicon, parse_numbers, quoted_strings

VALUE_KINDS = {"value", "boundary", "string", "name"}
STATUS = {"tested": "tested", "values-not-tested": "VALUES NOT TESTED", "no-test": "NO TEST"}
_RANK = {"id": 0, "value": 1, "boundary": 2, "words": 3}
_SHOWN = 5  # tests listed per criterion in the text and Markdown reports
# Sections of a spec that describe things and do not state rules (Spec Kit and similar templates).
_BACKGROUND = re.compile(r"\b(?:key entities|assumptions|out of scope|non.goals|clarifications)\b")
_COMMENT_LINE = re.compile(r"^\s*(?://|#|/\*|\*|--)")
# What holds tests and names them: a describe block, a test class, a Rust test module.
_BLOCK = re.compile(r"^\s*(?:(?:export\s+|public\s+|final\s+|abstract\s+)*class\b|(?:RSpec\.)?describe\b|"
                    r"[fx]?describe\b|context\b|test\.describe\b|feature\b|mod\s+\w)", re.I)


@dataclass
class Evidence:
    path: str
    test: str
    line: int
    by: str  # id | value | boundary | words
    found: str  # the ID, the values or the words that tie the test to the criterion


@dataclass
class Item:
    criterion: Criterion
    status: str  # tested | values-not-tested | no-test
    tests: List[Evidence] = field(default_factory=list)  # for values-not-tested: tests about the rule
    missing: List[str] = field(default_factory=list)  # its values that none of these tests uses


@dataclass
class Coverage:
    items: List[Item]
    files: int
    tests: int

    def count(self, status: str) -> int:
        return sum(1 for i in self.items if i.status == status)


class _Headings:
    """The comment above a test and the titles of the blocks that hold it: they say what it is for."""

    def __init__(self, root: str) -> None:
        self._folder = os.path.dirname(root) if os.path.isfile(root) else root  # unit paths are relative to it
        self._files: Dict[str, List[str]] = {}

    def __call__(self, unit: Unit) -> str:
        if unit.path not in self._files:
            try:
                with open(os.path.join(self._folder, unit.path), encoding="utf-8", errors="replace") as fh:
                    self._files[unit.path] = fh.read().splitlines()
            except OSError:
                self._files[unit.path] = []
        lines = self._files[unit.path]
        if not 0 < unit.start <= len(lines):
            return ""
        out: List[str] = []
        i = unit.start - 2
        while i >= 0 and _COMMENT_LINE.match(lines[i]):
            out.append(lines[i])
            i -= 1
        indent = _indent(lines[unit.start - 1])
        for line in reversed(lines[: unit.start - 1]):
            if indent == 0:
                break
            if line.strip() and _indent(line) < indent:
                indent = _indent(line)
                if _BLOCK.match(line):
                    out.append(line)
        return "\n".join(out)


def _id_pattern(cid: str) -> Optional["re.Pattern[str]"]:
    """'AC-1.2' is also written ac1_2 or "AC 1.2" in a test; "AC12" is another one."""
    m = re.fullmatch(r"([A-Za-z]+)[-_ .]?(\d+(?:\.\d+)*[a-z]?)", cid)
    if not m:
        return None
    prefix, number = m.groups()
    # "R1" is a requirement, "r1" is usually a variable.
    return re.compile(r"(?<![A-Za-z0-9])" + prefix + r"[-_ ]?" + number.replace(".", "[._]") + r"(?![A-Za-z0-9]|\.\d)",
                      0 if len(prefix) == 1 else re.I)


def _item(crit: Criterion, units: List[Unit], lex: Lexicon, headings: _Headings) -> Item:
    # Scored as if the rule had been removed: a test that would then be stale is a test of it.
    change = _diff(crit, None, [], set(), lex)
    words = change.context - FILLER
    numbers, strings = _unique(parse_numbers(crit.text)), quoted_strings(crit.text)
    ids = _id_pattern(crit.id) if crit.id else None
    tested: List[Evidence] = []
    related: List[Evidence] = []
    about_it: List[Unit] = []
    for unit in units:
        heading = headings(unit)
        named = words & (unit.name_tokens | lex.keywords(heading))
        shared = words & (unit.tokens | named)
        by_id = bool(ids) and bool(ids.search("\n".join([unit.name, heading] + [ln.text for ln in unit.lines])))
        if not (by_id or shared):
            continue
        finding = _score(change, unit) if (numbers or strings) and not by_id else None
        values = [h for h in finding.hits if h.kind in VALUE_KINDS] if finding else []
        about = len(named) >= 3 or (0 < min(2, len(words)) <= len(named) and 2 * len(shared) >= len(words))
        group = tested
        if by_id:
            by, found = "id", crit.id or ""
        elif values and finding.context and CONFIDENCE[finding.confidence] >= CONFIDENCE["medium"]:
            by = "boundary" if all(h.kind == "boundary" for h in values) else "value"
            found = ", ".join(dict.fromkeys(v for h in values for v in h.found.split(", ")))
        elif about:
            by, found = "words", ", ".join(sorted(named))
            group = related if numbers or strings else tested
        else:
            continue
        group.append(Evidence(unit.path, unit.name, unit.start, by, found))
        about_it.append(unit)

    used = {round(v, 6) for u in about_it for ln in u.lines for _, v in ln.nums}
    used |= {round(n.value, 6) for u in about_it for ln in u.lines for n in ln.string_nums}
    used |= {round(n.value, 6) for u in about_it for n in u.name_nums}
    missing = [n.label for n in numbers if not any(round(alt, 6) in used for alt, _ in n.alts)]
    missing += [f'"{s}"' for s in strings
                if not any(_has_string(raw, folded, s, []) for u in about_it for ln in u.lines
                           for raw, folded in ln.strings)]
    status = "tested" if tested else "values-not-tested" if related else "no-test"
    tests = sorted(tested or related, key=lambda e: (_RANK[e.by], e.path, e.line))
    return Item(crit, status, tests, missing if status != "no-test" else [])


def _rules(text: str) -> List[Criterion]:
    """The criteria a test could check. A document that lists its rules has other text around
    them (a header, story titles, rationale) that no test is for."""
    crits = parse_criteria(text)
    listed = [c for c in crits if c.id or c.kind in ("item", "row", "scenario")]
    headings = _headings(text.splitlines())

    def background(line: int) -> bool:
        level = 99
        for at, depth, title, _ in reversed(headings):
            if at < line - 1 and depth < level:
                if _BACKGROUND.search(title):
                    return True
                level = depth
        return False

    return [c for c in listed or crits if not background(c.line)]


def cover(text: str, root: str = ".", *, include: Sequence[str] = (), exclude: Sequence[str] = (),
          glossary: Optional[Dict[str, str]] = None) -> Coverage:
    lex = Lexicon(glossary)
    units, files = collect_units(root, lex, include, exclude)
    units = [u for u in units if not u.name.startswith("(")]  # test functions, not module-level code
    headings = _Headings(root)
    return Coverage([_item(c, units, lex, headings) for c in _rules(text)], files, len(units))


# -- reports --------------------------------------------------------------------------


def _headline(cov: Coverage, name: str) -> str:
    counts = ", ".join(f"{n} {what}" for n, what in (
        (cov.count("tested"), "tested"), (cov.count("values-not-tested"), "with untested values"),
        (cov.count("no-test"), "without a test")) if n)
    total = "no criteria found" if not cov.items else f"{len(cov.items)} {'criterion' if len(cov.items) == 1 else 'criteria'}"
    where = f" in {name}" if name else ""
    return (f"ac-drift: {total}{where}" + (f" · {counts}" if counts else "")
            + f" · scanned {_plural(cov.files, 'file')}, {_plural(cov.tests, 'test')}")


def _status(item: Item) -> str:
    missing = f": {', '.join(item.missing)}" if item.status == "values-not-tested" and item.missing else ""
    return STATUS[item.status] + missing


def _evidence(e: Evidence) -> str:
    return {"id": f"names {e.found}", "value": f"checks {e.found}", "boundary": f"checks next to {e.found}",
            "words": f"about it: {e.found}"}[e.by]


def _text(cov: Coverage, name: str, color: bool) -> str:
    paint = _ansi if color else _plain
    head = _headline(cov, name)
    out = [paint("ac-drift:", "accent") + head[len("ac-drift:"):]]
    if cov.items and not cov.files:
        out.append(paint("warning: " + NOTHING_SCANNED, "medium"))
    role = {"tested": "add", "values-not-tested": "medium", "no-test": "high"}
    for item in cov.items:
        out.append("")
        out.append(f"{paint(item.criterion.label, 'accent')}  {paint(_status(item), role[item.status])}")
        out.append(f"  {item.criterion.text}")
        for e in item.tests[:_SHOWN]:
            out.append(f"  {e.path}:{e.line}  {e.test}  {paint(f'({_evidence(e)})', 'muted')}")
        if len(item.tests) > _SHOWN:
            out.append(paint(f"  and {len(item.tests) - _SHOWN} more", "muted"))
        if item.status == "tested" and item.missing:
            out.append(f"  {paint('no test uses: ' + ', '.join(item.missing), 'medium')}")
    return "\n".join(out) + "\n"


def _markdown(cov: Coverage, name: str) -> str:
    out = ["## ac-drift coverage", "", _headline(cov, name).replace("ac-drift: ", "")]
    if cov.items and not cov.files:
        out += ["", "> [!WARNING]", "> No test files were found, so nothing was checked. " + NOTHING_SCANNED]
    if cov.items:
        out += ["", "| Criterion | | Status | Tests |", "|---|---|---|---|"]
    for item in cov.items:
        tests = [f"{_code(e.test)} {_place(e.path, e.line)}" for e in item.tests[:_SHOWN]]
        if len(item.tests) > _SHOWN:
            tests.append(f"and {len(item.tests) - _SHOWN} more")
        note = f"<br>no test uses {', '.join(map(_code, item.missing))}" if item.status == "tested" and item.missing else ""
        out.append(f"| {_prose(item.criterion.label)} | {_prose(item.criterion.text).replace('|', chr(92) + '|')} "
                   f"| {_prose(_status(item))}{note} | {'<br>'.join(tests)} |")
    return "\n".join(out) + "\n"


def _json(cov: Coverage) -> str:
    return json.dumps({
        "summary": {"criteria": len(cov.items), "tested": cov.count("tested"),
                    "values_not_tested": cov.count("values-not-tested"), "no_test": cov.count("no-test"),
                    "files": cov.files, "tests": cov.tests},
        "criteria": [{"id": i.criterion.label, "line": i.criterion.line, "text": i.criterion.text,
                      "status": i.status, "missing": i.missing,
                      "tests": [{"path": e.path, "line": e.line, "test": e.test, "by": e.by, "found": e.found}
                                for e in i.tests]}
                     for i in cov.items],
    }, ensure_ascii=False, indent=2) + "\n"


def render(cov: Coverage, fmt: str, name: str = "", color: bool = False) -> str:
    if fmt == "json":
        return _json(cov)
    return _markdown(cov, name) if fmt == "md" else _text(cov, name, color)
