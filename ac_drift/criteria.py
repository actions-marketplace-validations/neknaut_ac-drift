"""Parse acceptance criteria out of Markdown / plain text / Gherkin and pair old with new."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Dict, List, Optional, Tuple

from .text import fold, quoted_strings


@dataclass
class Criterion:
    text: str
    line: int  # 1-based line in the source document
    id: Optional[str] = None
    gherkin: bool = field(default=False, repr=False)
    kind: str = field(default="item", repr=False, compare=False)  # item | row | scenario | heading | paragraph

    @property
    def label(self) -> str:
        return self.id or f"line {self.line}"


_FENCE = re.compile(r"^\s*(```|~~~)")
_HEADING = re.compile(r"^\s{0,3}#{1,6}\s+(.*\S)\s*$")
_BULLET = re.compile(r"^(\s*)(?:[-*+•]|\d{1,3}[.)])\s+(?:\[[ xX]\]\s+)?(.*\S)\s*$")
_ID = re.compile(
    r"^\s*(?:\*\*|__)?\[?((?:AC|SC|REQ|R|US|TC|NFR|FR)[-_ .]?\d+(?:\.\d+)*[a-z]?)\]?(?:\*\*|__)?"
    r"\s*(?:[:.)\-–—]|(?=\s))\s*(?:\*\*|__)?\s*(.*)$",
    re.I,
)
_SCENARIO = re.compile(r"^\s*(?:scenario outline|scenario template|scenario|example|kịch bản|tình huống)\s*:\s*(.*)$", re.I)
_GHERKIN_BREAK = re.compile(r"^\s*(?:feature|rule|background|tính năng)\s*:", re.I)
# "**AC2:**" is bold text, not a "* " step.
_STEP = re.compile(r"^\s*(?:(?:given|when|then|and|but)\b|\*(?!\*)|\|)\s*", re.I)
_COMMENT = re.compile(r"<!--.*?(?:-->|\Z)", re.S)
# Stands where a section starts, when a document is cut down to its criteria sections. It is
# blank to strip() and no line break to splitlines().
SECTION_BREAK = "\x1f"
_RULE = re.compile(r"^\s*(?:=+|-{2,}|(?:[-*_]\s*){3,})\s*$")
_TABLE_RULE = re.compile(r"^\s*\|?\s*:?-+:?\s*(?:\|\s*:?-+:?\s*)*\|?\s*$")
_CELL_SPLIT = re.compile(r"(?<!\\)\|")
_NUMBERING = re.compile(r"^\s*(?:\d+[.)]\s*)+")
_LINK = re.compile(r"\[([^\]]+)\]\([^)]*\)")
# "title:", "tags:" or "date created: 2026". A line that only introduces a list, "Shipping rules:", is prose.
_YAML_KEY = re.compile(r"^[^\W\d][\w.-]*(?::(?:\s|$)|(?: [\w.-]+){1,3}:\s+\S)")


def _clean(text: str) -> str:
    text = _LINK.sub(r"\1", text)
    text = text.replace("**", "").replace("__", "")
    return re.sub(r"\s+", " ", text).strip()


def _split_id(text: str) -> Tuple[Optional[str], str]:
    m = _ID.match(text)
    if not (m and m.group(2).strip()):
        return None, text
    cid = m.group(1)
    if " " in cid and text[m.end(1):m.end(1) + 1].isspace() and not re.match(r"AC|REQ", cid, re.I):
        return None, text  # "US 100 customers...", not user story 100
    return cid, m.group(2)


def _cells(row: str) -> List[str]:
    row = row.strip()
    row = row[1:] if row.startswith("|") else row
    row = row[:-1] if row.endswith("|") and not row.endswith("\\|") else row
    return [_clean(c.replace("\\|", "|")) for c in _CELL_SPLIT.split(row)]


def _row_text(header: List[str], cells: List[str]) -> str:
    """A table row as prose: '| 500,000 | 0 |' under 'Order total | Fee' -> 'Order total 500,000; Fee 0'."""
    named = [(header[i] if i < len(header) else "", c) for i, c in enumerate(cells)]
    prefix = ""
    if named and _split_id(named[0][1] + ": x")[0]:
        prefix = named.pop(0)[1] + ": "
    elif len(named) > 1 and re.fullmatch(r"\d+\.?", named[0][1]) and _norm(named[0][0]) in ("", "#", "no", "id", "stt"):
        named.pop(0)  # a row counter
    return prefix + "; ".join(f"{h} {c}".strip() for h, c in named if c)


def _front_matter_end(lines: List[str]) -> int:
    """Index of the line that closes YAML front matter, or -1 if the document has none.

    A document may just as well start with a horizontal rule, so only a block that reads as
    YAML counts: a key first, then keys, list items and indented lines.
    """
    if not lines or lines[0].strip() != "---":
        return -1
    keyed = False
    for i, line in enumerate(lines[1:], 1):
        if line.strip() in ("---", "..."):
            return i if keyed else -1
        if not line.strip() or line[0] in " \t#":
            continue
        if _split_id(line.lstrip("- "))[0]:  # "AC1: ..." or "- AC1: ..." is a criterion
            return -1
        if _YAML_KEY.match(line):
            keyed = True
        elif not (keyed and line.startswith("-")):
            return -1
    return -1


def parse_criteria(document: str) -> List[Criterion]:
    """One criterion per bullet, numbered item, 'AC1:' line, ID'd heading, table row,
    Gherkin scenario or paragraph.

    Nested bullets, Gherkin steps and wrapped lines are folded into their parent.
    If the document is only plain lines, every non-empty line is a criterion.
    """
    crits: List[Criterion] = []
    paragraphs: List[List[Tuple[int, str]]] = []
    cur: Optional[Criterion] = None
    cur_indent = 0
    item: Optional[Criterion] = None  # the last list item, for text indented under it
    in_paragraph = False
    header: Optional[List[str]] = None
    # Issue templates are full of hidden instructions; blank them but keep the line numbers.
    lines = _COMMENT.sub(lambda m: "\n" * m.group(0).count("\n"), document).splitlines()
    front_matter = _front_matter_end(lines)

    def start(text: str, line: int, indent: int = 0, gherkin: bool = False, kind: str = "item") -> Criterion:
        nonlocal cur, cur_indent
        cid, body = _split_id(_clean(text))
        cur = Criterion(text=_clean(body), line=line, id=cid, gherkin=gherkin, kind="scenario" if gherkin else kind)
        cur_indent = indent
        crits.append(cur)
        return cur

    for no, line in enumerate(lines, 1):
        if no - 1 <= front_matter:
            continue
        if line == SECTION_BREAK:  # nothing carries over from the section before it
            cur, item, header, in_paragraph = None, None, None, False
            continue
        if _FENCE.match(line):
            continue
        if not line.strip():
            in_paragraph = False
            header = None
            if cur is not None and not cur.gherkin:
                cur = None
            continue
        if header is not None and "|" in line:
            if not _TABLE_RULE.match(line):
                row = _row_text(header, _cells(line))
                if row:
                    start(row, no, kind="row")
                    cur = None
            continue
        header = None
        if "|" in line and cur is None and no < len(lines) and "|" in lines[no] and _TABLE_RULE.match(lines[no]):
            header = _cells(line)
            in_paragraph = False
            continue
        heading = _HEADING.match(line)
        if heading:
            in_paragraph = False
            item = None
            title = heading.group(1)
            if _split_id(title)[0]:
                start(title, no, kind="heading")
            else:
                cur = None
                rule = _NUMBERING.sub("", title)
                if re.search(r"\d", rule) and len(rule.split()) > 2:
                    start(rule, no, kind="heading")  # "### Free shipping over 500,000" states a rule by itself
                    cur = None
            continue
        scenario = _SCENARIO.match(line)
        if scenario:
            in_paragraph = False
            start(scenario.group(1), no, gherkin=True)
            continue
        if _GHERKIN_BREAK.match(line):
            cur = None
            continue
        if _RULE.match(line):
            if in_paragraph and len(paragraphs[-1]) == 1:
                paragraphs.pop()  # "Title" underlined with === or ---
            in_paragraph = False
            continue
        bullet = _BULLET.match(line)
        if bullet:
            in_paragraph = False
            indent = len(bullet.group(1).expandtabs())
            if cur is not None and indent > cur_indent and not cur.gherkin:
                cur.text += "; " + _clean(bullet.group(2))
            else:
                item = start(bullet.group(2), no, indent)
            continue
        if cur is not None and (cur.gherkin or _STEP.match(line)):
            cur.text += " " + _clean(line)
            continue
        cid, _ = _split_id(line)
        if cid:
            in_paragraph = False
            item = None
            start(line, no, _indent(line))
            continue
        if cur is not None:
            cur.text += " " + _clean(line)
            continue
        if item is not None and not in_paragraph and _indent(line) > cur_indent:
            item.text += " " + _clean(line)
            continue
        item = None
        if not in_paragraph:
            paragraphs.append([])
            in_paragraph = True
        paragraphs[-1].append((no, _clean(line.lstrip(" >"))))

    if crits:
        for par in paragraphs:
            text = " ".join(t for _, t in par).strip()
            if not text.endswith(":"):  # "Shipping rules:" only introduces what follows
                crits.append(Criterion(text=text, line=par[0][0], kind="paragraph"))
        crits.sort(key=lambda c: c.line)
    else:
        crits = [Criterion(text=t, line=n, kind="paragraph") for par in paragraphs for n, t in par]
    return [c for c in crits if c.text]


def _indent(line: str) -> int:
    expanded = line.expandtabs()
    return len(expanded) - len(expanded.lstrip())


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", fold(text)).strip(" .;:")


def _norm_id(cid: str) -> str:
    """'AC-1.2' and 'ac 1.2' are the same ID; 'AC12' is another one."""
    return re.sub(r"^([A-Z]+)[-_ .]?", r"\1", cid.upper())


Pair = Tuple[Optional[Criterion], Optional[Criterion]]

ID_BONUS = 0.3  # how much an equal ID counts next to the similarity of the text
RENUMBERED = 0.75  # similarity needed to pair criteria that carry different IDs


def pair_criteria(old: List[Criterion], new: List[Criterion], threshold: float = 0.5) -> List[Pair]:
    """Match old and new criteria: identical text first, then by ID and similarity together.

    An ID normally decides, but inserting a criterion can shift every number after it. So a
    nearly identical text under another ID beats an unrelated text under the same one.
    """
    pairs: List[Pair] = []
    used_old: set = set()
    used_new: set = set()

    def take(i: int, j: int) -> None:
        pairs.append((old[i], new[j]))
        used_old.add(i)
        used_new.add(j)

    old_ids = [_norm_id(c.id) if c.id else None for c in old]
    new_ids = [_norm_id(c.id) if c.id else None for c in new]
    old_text = [_norm(c.text) for c in old]
    new_text = [_norm(c.text) for c in new]
    by_text: Dict[str, List[int]] = {}
    for j, t in enumerate(new_text):
        by_text.setdefault(t, []).append(j)
    for same_id in (True, False):
        for i, t in enumerate(old_text):
            if i in used_old:
                continue
            for j in by_text.get(t, []):
                if j not in used_new and (not same_id or old_ids[i] == new_ids[j]):
                    take(i, j)
                    break

    candidates = []
    for i in range(len(old)):
        if i in used_old:
            continue
        for j in range(len(new)):
            if j in used_new:
                continue
            same = old_ids[i] is not None and old_ids[i] == new_ids[j]
            floor = 0.0 if same else RENUMBERED if old_ids[i] and new_ids[j] else threshold
            matcher = SequenceMatcher(None, old_text[i], new_text[j], autojunk=False)
            if not same and (matcher.real_quick_ratio() < floor or matcher.quick_ratio() < floor):
                continue
            ratio = matcher.ratio()
            if ratio >= floor:
                candidates.append((ratio + (ID_BONUS if same else 0.0), i, j))
    for _, i, j in sorted(candidates, key=lambda t: (-t[0], t[1], t[2])):
        if i not in used_old and j not in used_new:
            take(i, j)

    pairs += [(c, None) for i, c in enumerate(old) if i not in used_old]
    pairs += [(None, c) for j, c in enumerate(new) if j not in used_new]
    pairs.sort(key=lambda p: (p[0].line if p[0] else 10**9, p[1].line if p[1] else 10**9))
    return pairs


def is_unchanged(old: Criterion, new: Criterion) -> bool:
    # Quoted text is what users see, so there even upper and lower case matter.
    return _norm(old.text) == _norm(new.text) and quoted_strings(old.text) == quoted_strings(new.text)
