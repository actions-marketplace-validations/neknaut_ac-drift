"""Parse acceptance criteria out of Markdown / plain text / Gherkin and pair old with new."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import List, Optional, Tuple

from .text import fold


@dataclass
class Criterion:
    text: str
    line: int  # 1-based line in the source document
    id: Optional[str] = None
    gherkin: bool = field(default=False, repr=False)

    @property
    def label(self) -> str:
        return self.id or f"line {self.line}"


_FENCE = re.compile(r"^\s*(```|~~~)")
_HEADING = re.compile(r"^\s{0,3}#{1,6}\s+(.*\S)\s*$")
_BULLET = re.compile(r"^(\s*)(?:[-*+•]|\d{1,3}[.)])\s+(?:\[[ xX]\]\s+)?(.*\S)\s*$")
_ID = re.compile(
    r"^\s*(?:\*\*|__)?\[?((?:AC|SC|REQ|R|US|TC)[-_ .]?\d+(?:\.\d+)*[a-z]?)\]?(?:\*\*|__)?"
    r"\s*(?:[:.)\-–—]|(?=\s))\s*(?:\*\*|__)?\s*(.*)$",
    re.I,
)
_SCENARIO = re.compile(r"^\s*(?:scenario outline|scenario template|scenario|example|kịch bản|tình huống)\s*:\s*(.*)$", re.I)
_GHERKIN_BREAK = re.compile(r"^\s*(?:feature|rule|background|tính năng)\s*:", re.I)
_STEP = re.compile(r"^\s*(?:given|when|then|and|but|\*|\|)\s*", re.I)
_LINK = re.compile(r"\[([^\]]+)\]\([^)]*\)")


def _clean(text: str) -> str:
    text = _LINK.sub(r"\1", text)
    text = text.replace("**", "").replace("__", "")
    return re.sub(r"\s+", " ", text).strip()


def _split_id(text: str) -> Tuple[Optional[str], str]:
    m = _ID.match(text)
    if m and m.group(2).strip():
        return m.group(1), m.group(2)
    return None, text


def parse_criteria(document: str) -> List[Criterion]:
    """One criterion per bullet, numbered item, 'AC1:' line, ID'd heading or Gherkin scenario.

    Nested bullets, Gherkin steps and wrapped lines are folded into their parent.
    If the document has none of those, every non-empty line is a criterion.
    """
    crits: List[Criterion] = []
    loose: List[Tuple[int, str]] = []
    cur: Optional[Criterion] = None
    cur_indent = 0
    lines = document.splitlines()
    in_front_matter = bool(lines) and lines[0].strip() == "---"

    def start(text: str, line: int, indent: int = 0, gherkin: bool = False) -> Criterion:
        nonlocal cur, cur_indent
        cid, body = _split_id(_clean(text))
        cur = Criterion(text=_clean(body), line=line, id=cid, gherkin=gherkin)
        cur_indent = indent
        crits.append(cur)
        return cur

    for no, line in enumerate(lines, 1):
        if in_front_matter:
            if no > 1 and line.strip() in ("---", "..."):
                in_front_matter = False
            continue
        if _FENCE.match(line):
            continue
        if not line.strip():
            if cur is not None and not cur.gherkin:
                cur = None
            continue
        heading = _HEADING.match(line)
        if heading:
            cid, _ = _split_id(heading.group(1))
            if cid:
                start(heading.group(1), no)
            else:
                cur = None
            continue
        scenario = _SCENARIO.match(line)
        if scenario:
            start(scenario.group(1), no, gherkin=True)
            continue
        if _GHERKIN_BREAK.match(line):
            cur = None
            continue
        bullet = _BULLET.match(line)
        if bullet:
            indent = len(bullet.group(1).expandtabs())
            if cur is not None and indent > cur_indent and not cur.gherkin:
                cur.text += "; " + _clean(bullet.group(2))
            else:
                start(bullet.group(2), no, indent)
            continue
        if cur is not None and (cur.gherkin or _STEP.match(line)):
            cur.text += " " + _clean(line)
            continue
        cid, _ = _split_id(line)
        if cid:
            start(line, no, len(line) - len(line.lstrip()))
            continue
        if cur is not None:
            cur.text += " " + _clean(line)
            continue
        loose.append((no, _clean(line)))

    if not crits:
        crits = [Criterion(text=t, line=n) for n, t in loose if t]
    return [c for c in crits if c.text]


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", fold(text)).strip(" .;:")


def _norm_id(cid: str) -> str:
    return re.sub(r"[-_ .]", "", cid.upper())


Pair = Tuple[Optional[Criterion], Optional[Criterion]]


def pair_criteria(old: List[Criterion], new: List[Criterion], threshold: float = 0.5) -> List[Pair]:
    """Match old and new criteria: by ID first, then identical text, then by similarity."""
    pairs: List[Pair] = []
    used_old: set = set()
    used_new: set = set()

    new_by_id = {}
    for j, c in enumerate(new):
        if c.id:
            new_by_id.setdefault(_norm_id(c.id), j)
    for i, c in enumerate(old):
        if c.id:
            j = new_by_id.get(_norm_id(c.id))
            if j is not None and j not in used_new:
                pairs.append((c, new[j]))
                used_old.add(i)
                used_new.add(j)

    new_by_text = {}
    for j, c in enumerate(new):
        if j not in used_new:
            new_by_text.setdefault(_norm(c.text), j)
    for i, c in enumerate(old):
        if i in used_old:
            continue
        j = new_by_text.get(_norm(c.text))
        if j is not None and j not in used_new:
            pairs.append((c, new[j]))
            used_old.add(i)
            used_new.add(j)

    candidates = []
    for i, o in enumerate(old):
        if i in used_old:
            continue
        for j, n in enumerate(new):
            if j in used_new or (o.id and n.id):
                continue  # different explicit IDs are different criteria
            ratio = SequenceMatcher(None, _norm(o.text), _norm(n.text)).ratio()
            if ratio >= threshold:
                candidates.append((ratio, i, j))
    for _, i, j in sorted(candidates, key=lambda t: (-t[0], t[1], t[2])):
        if i in used_old or j in used_new:
            continue
        pairs.append((old[i], new[j]))
        used_old.add(i)
        used_new.add(j)

    pairs += [(c, None) for i, c in enumerate(old) if i not in used_old]
    pairs += [(None, c) for j, c in enumerate(new) if j not in used_new]
    pairs.sort(key=lambda p: (p[0].line if p[0] else 10**9, p[1].line if p[1] else 10**9))
    return pairs


def is_unchanged(old: Criterion, new: Criterion) -> bool:
    return _norm(old.text) == _norm(new.text)
