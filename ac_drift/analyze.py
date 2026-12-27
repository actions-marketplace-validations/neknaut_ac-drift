"""Compare two versions of acceptance criteria and find tests that still assert the old one."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Sequence, Set, Tuple

from .criteria import Criterion, is_unchanged, pair_criteria, parse_criteria
from .scan import Unit, collect_units
from .text import Lexicon, Num, close, fold, format_like, is_int, parse_numbers, quoted_strings

CONFIDENCE = {"low": 1, "medium": 2, "high": 3}

# Score weights. A literal on an assertion / test-data line is the strongest signal.
W_VALUE_STRONG, W_VALUE = 4, 2
W_BOUNDARY_STRONG, W_BOUNDARY = 3, 1
W_STRING_STRONG, W_STRING = 4, 2
W_NAME_VALUE = 3
LITERAL_CAP = 8
HIGH, MEDIUM, LOW = 6, 4, 2


@dataclass
class Hit:
    line: int
    kind: str  # value | boundary | string | name | word
    code: str
    found: str  # what in the old AC it matches
    suggest: Optional[str] = None


@dataclass
class Finding:
    path: str
    test: str
    line: int
    end: int
    score: int
    confidence: str
    hits: List[Hit]
    context: List[str]


@dataclass
class Change:
    status: str  # changed | removed | added
    old: Optional[Criterion]
    new: Optional[Criterion]
    removed_numbers: List[Num] = field(default_factory=list)
    added_numbers: List[Num] = field(default_factory=list)
    number_map: Dict[int, Num] = field(default_factory=dict)
    removed_strings: List[str] = field(default_factory=list)
    added_strings: List[str] = field(default_factory=list)
    string_map: Dict[str, str] = field(default_factory=dict)
    removed_words: List[str] = field(default_factory=list)
    added_words: List[str] = field(default_factory=list)
    context: Set[str] = field(default_factory=set)
    elsewhere: Set[int] = field(default_factory=set)
    findings: List[Finding] = field(default_factory=list)
    untested: List[str] = field(default_factory=list)
    earlier: bool = False  # drift left over from an edit before the latest one

    @property
    def label(self) -> str:
        crit = self.new or self.old
        return (self.old and self.old.id) or (self.new and self.new.id) or (crit.label if crit else "?")


@dataclass
class Result:
    changes: List[Change]
    unchanged: int
    files: int
    tests: int

    def findings(self) -> List[Finding]:
        return [f for c in self.changes for f in c.findings]

    def count(self, level: str) -> int:
        return sum(1 for f in self.findings() if f.confidence == level)


def _unique(nums: List[Num]) -> List[Num]:
    out: List[Num] = []
    for n in nums:
        if not any(close(n.value, m.value) and n.unit == m.unit for m in out):
            out.append(n)
    return out


def _diff(old: Optional[Criterion], new: Optional[Criterion], all_new_values: List[float],
          all_new_words: Set[str], lex: Lexicon) -> Change:
    status = "changed" if old and new else ("removed" if old else "added")
    on = _unique(parse_numbers(old.text)) if old else []
    nn = _unique(parse_numbers(new.text)) if new else []
    ch = Change(status=status, old=old, new=new)
    ch.removed_numbers = [x for x in on if not any(close(x.value, y.value) for y in nn)]
    ch.added_numbers = [y for y in nn if not any(close(x.value, y.value) for x in on)]
    if len(ch.removed_numbers) == len(ch.added_numbers):
        ch.number_map = dict(enumerate(ch.added_numbers))
    ch.elsewhere = {
        i for i, x in enumerate(ch.removed_numbers) if any(close(x.value, v) for v in all_new_values)
    }

    os_ = quoted_strings(old.text) if old else []
    ns_ = quoted_strings(new.text) if new else []
    ch.removed_strings = [s for s in os_ if fold(s) not in {fold(t) for t in ns_}]
    ch.added_strings = [s for s in ns_ if fold(s) not in {fold(t) for t in os_}]
    if len(ch.removed_strings) == len(ch.added_strings):
        ch.string_map = dict(zip(ch.removed_strings, ch.added_strings))

    okw = lex.keywords(old.text) if old else set()
    nkw = lex.keywords(new.text) if new else set()
    in_strings = set()
    for s in os_:
        in_strings |= lex.keywords(s)
    ch.removed_words = sorted((okw - nkw) - all_new_words - in_strings)
    ch.added_words = sorted(nkw - okw)
    ch.context = okw
    return ch


def _match(value: float, ch: Change) -> Optional[Tuple[int, float, float]]:
    """(index of removed number, factor, boundary delta) for a literal, or None."""
    for i, n in enumerate(ch.removed_numbers):
        for alt, factor in n.alts:
            if close(value, alt):
                return i, factor, 0.0
    for i, n in enumerate(ch.removed_numbers):
        if n.weak:
            continue
        for alt, factor in n.alts:
            if abs(alt) < 10 or not is_int(alt):
                continue
            for delta in (1.0, -1.0):
                if close(value, alt + delta):
                    return i, factor, delta
    return None


def _number_hit(line_no: int, code: str, shown: str, write: Callable[[float], str],
                m: Tuple[int, float, float], strong: bool, ch: Change, name: bool = False) -> Tuple[Hit, int]:
    idx, factor, delta = m
    old = ch.removed_numbers[idx]
    if name:
        kind, weight = "name", W_NAME_VALUE
    elif delta:
        kind, weight = "boundary", W_BOUNDARY_STRONG if strong else W_BOUNDARY
    else:
        kind, weight = "value", W_VALUE_STRONG if strong else W_VALUE
    if old.weak or idx in ch.elsewhere:
        weight = max(1, weight // 2)
    suggest = None
    new = ch.number_map.get(idx)
    if new is not None:
        suggest = f"{shown} → {write(new.value * factor + delta)}"
    return Hit(line=line_no, kind=kind, code=code.strip()[:200], found=old.label, suggest=suggest), weight


def _score(ch: Change, unit: Unit) -> Optional[Finding]:
    hits: List[Hit] = []
    seen: Set[Tuple[int, str, str]] = set()
    literal = 0

    def add(hit: Hit, weight: int) -> None:
        nonlocal literal
        key = (hit.line, hit.kind, hit.code if hit.kind != "string" else hit.found)
        if key in seen:
            return
        seen.add(key)
        hits.append(hit)
        literal += weight

    if ch.removed_numbers or ch.removed_strings:
        for ln in unit.lines:
            for raw, value in ln.nums:
                m = _match(value, ch)
                if m:
                    add(*_number_hit(ln.no, ln.text, raw, lambda v, r=raw: format_like(r, v), m, ln.strong, ch))
            for n in ln.string_nums:
                m = _match(n.value, ch)
                if m:
                    add(*_number_hit(ln.no, ln.text, n.text, n.written, m, ln.strong, ch))
            for raw, folded in ln.strings:
                for s in ch.removed_strings:
                    if fold(s) and fold(s) in folded:
                        new = ch.string_map.get(s)
                        suggest = f'"{s}" → "{new}"' if new is not None else None
                        add(Hit(ln.no, "string", ln.text.strip()[:200], f'"{s}"', suggest),
                            W_STRING_STRONG if ln.strong else W_STRING)
        for n in unit.name_nums:
            m = _match(n.value, ch)
            if m:
                add(*_number_hit(unit.start, unit.name, n.text, n.written, m, True, ch, name=True))
    literal = min(literal, LITERAL_CAP)

    removed = set(ch.removed_words)
    in_name = sorted(removed & unit.name_tokens)
    in_body = sorted((removed & unit.tokens) - set(in_name))
    words = min(2 * len(in_name), 4) + min(len(in_body), 2)
    ctx = sorted(ch.context & unit.tokens)

    if literal == 0 and (words == 0 or len(ctx) < 2):
        return None
    if in_name or in_body:
        where = "test name" if in_name else "test body"
        hits.append(Hit(unit.start, "word", f"{where} mentions", ", ".join(in_name + in_body)))
    score = literal + words + min(len(ctx), 3)
    # A test that shares no vocabulary with the criterion is probably about something else,
    # however many numbers happen to match.
    if len(ctx) == 0:
        score = min(score, MEDIUM - 1)
    elif len(ctx) == 1 and not in_name:
        score = min(score, HIGH - 1)
    if unit.name.startswith("("):
        score = min(score, HIGH - 1)  # not inside a recognised test function
    if score >= HIGH:
        conf = "high"
    elif score >= MEDIUM:
        conf = "medium"
    elif score >= LOW:
        conf = "low"
    else:
        return None
    return Finding(unit.path, unit.name, unit.start, unit.end, score, conf, hits, ctx)


def _untested(ch: Change, values: Set[float], strings: List[str]) -> List[str]:
    out: List[str] = []
    for n in ch.added_numbers:
        if not any(round(alt, 6) in values for alt, _ in n.alts):
            out.append(n.label)
    for s in ch.added_strings:
        if not any(fold(s) in p for p in strings):
            out.append(f'"{s}"')
    return out


def analyze(old_text: str, new_text: str, root: str = ".", *, include: Sequence[str] = (),
            exclude: Sequence[str] = (), glossary: Optional[Dict[str, str]] = None,
            min_confidence: str = "medium") -> Result:
    return analyze_history([old_text], new_text, root, include=include, exclude=exclude,
                           glossary=glossary, min_confidence=min_confidence)


def analyze_history(old_texts: Sequence[str], new_text: str, root: str = ".", *, include: Sequence[str] = (),
                    exclude: Sequence[str] = (), glossary: Optional[Dict[str, str]] = None,
                    min_confidence: str = "medium") -> Result:
    """Compare the current criteria with several earlier versions, newest first.

    The first version gives the main report. Older ones only add what it does not already
    show, marked ``earlier``: a test that still asserts a value from three edits ago is
    just as stale, and fixing a typo in the criteria must not hide it.
    """
    lex = Lexicon(glossary)
    new_c = parse_criteria(new_text)
    all_new_values = [n.value for c in new_c for n in parse_numbers(c.text)]
    all_new_words: Set[str] = set()
    for c in new_c:
        all_new_words |= lex.keywords(c.text)

    versions: List[List[Change]] = []
    unchanged = 0
    for index, old_text in enumerate(old_texts):
        changes: List[Change] = []
        for o, n in pair_criteria(parse_criteria(old_text), new_c):
            if o and n and is_unchanged(o, n):
                unchanged += index == 0
                continue
            changes.append(_diff(o, n, all_new_values, all_new_words, lex))
        versions.append(changes)

    if not any(versions):
        return Result(changes=[], unchanged=unchanged, files=0, tests=0)

    units, files = collect_units(root, lex, include, exclude)
    pool_values: Set[float] = set()
    pool_strings: List[str] = []
    for u in units:
        for ln in u.lines:
            pool_values.update(round(v, 6) for _, v in ln.nums)
            pool_values.update(round(n.value, 6) for n in ln.string_nums)
            pool_strings.extend(f for _, f in ln.strings)
            pool_strings.append(fold(ln.text))

    floor = CONFIDENCE[min_confidence]
    seen_hits: Set[Tuple[str, str, int, str, str]] = set()
    seen_untested: Set[str] = set()
    report: List[Change] = []
    for index, changes in enumerate(versions):
        for ch in changes:
            if ch.old is not None:
                found = [f for f in (_score(ch, u) for u in units) if f and CONFIDENCE[f.confidence] >= floor]
                found.sort(key=lambda f: (-f.score, f.path, f.line))
                ch.findings = found
            if ch.new is not None:
                ch.untested = _untested(ch, pool_values, pool_strings)
            if index:
                ch.earlier = True
                ch.findings = [f for f in ch.findings if not _hit_keys(f) <= seen_hits]
                ch.untested = [u for u in ch.untested if u not in seen_untested]
                if not (ch.findings or ch.untested):
                    continue
            report.append(ch)
        for ch in changes:
            seen_untested.update(ch.untested)
            for f in ch.findings:
                seen_hits |= _hit_keys(f)

    tests = sum(1 for u in units if not u.name.startswith("("))
    return Result(changes=report, unchanged=unchanged, files=files, tests=tests)


def _hit_keys(f: Finding) -> Set[Tuple[str, str, int, str, str]]:
    return {(f.path, f.test, h.line, h.kind, h.found) for h in f.hits}
