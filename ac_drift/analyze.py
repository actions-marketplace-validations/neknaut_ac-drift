"""Compare two versions of acceptance criteria and find tests that still assert the old one."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Callable, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from .criteria import Criterion, _norm_id, is_unchanged, pair_criteria, parse_criteria
from .scan import Unit, collect_units
from .text import (CODE_SUFFIX, Lexicon, Num, close, comparisons, contains_phrase, fold, format_like, is_int,
                   negations, UNIT_WORDS, counted_in, parse_numbers, quoted_strings, split_camel, stem,
                   without_numbers)

CONFIDENCE = {"low": 1, "medium": 2, "high": 3}

# Score weights. A literal on an assertion / test-data line is the strongest signal.
W_VALUE_STRONG, W_VALUE = 4, 2
W_BOUNDARY_STRONG, W_BOUNDARY = 3, 1
W_STRING_STRONG, W_STRING = 4, 2
W_NAME_VALUE = 3
W_MEANING = 2
# Words that polish a sentence without adding a condition to the rule.
FILLER = {stem(w) for w in """always also now currently automatically automatic immediately successfully correctly
properly simply easily directly please able""".split()}
LITERAL_CAP = 8
HIGH, MEDIUM, LOW = 6, 4, 2
# An assertion that a value passes (True) or fails (False) the rule: valid(10) is False.
_PASSES = re.compile(r"\b(?:true|True|TRUE|toBeTruthy|assertTrue|be_truthy|isTrue)\b")
_FAILS = re.compile(r"\b(?:false|False|FALSE|toBeFalsy|assertFalse|be_falsey|isFalse|refute)\b"
                    r"|\bassert\s+not\b|\bassert\s*!|\.not\.")
# A literal bound to a name (age=50, pageSize: 50, "timeout": 50) is about that name. These
# names measure something other than a business rule unless the criterion uses them too.
OTHER_QUANTITIES = {stem(w) for w in """age year port id page per width height offset index version retry retries
    attempt attempts seed worker workers thread threads status code priority concurrency level""".split()}
TIME_NAMES = {stem(w) for w in "timeout delay ttl interval sleep wait ms millis seconds secs backoff poll".split()}
UNIT_STEMS = {stem(w) for w in UNIT_WORDS}
_BOUND_NAME = r"([A-Za-z_]\w*)[\"']?\s*[=:]\s*"
_BOOL_ARGUMENT = re.compile(r"\w\s*[=:]\s*(?:true|false|True|False)\b")  # gift=False, {express: true}
_RULES: Dict[str, Callable[[float, float], bool]] = {
    "at least": lambda x, limit: x >= limit,
    "more than": lambda x, limit: x > limit,
    "at most": lambda x, limit: x <= limit,
    "less than": lambda x, limit: x < limit,
}


@dataclass
class Hit:
    line: int
    kind: str  # value | boundary | string | name | word | meaning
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
    tied: bool = True  # False: many tests use this value, and nothing else links this one to the rule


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
    string_words: Set[str] = field(default_factory=set)  # words inside quoted values: "http", "dark mode"
    label_words: Set[str] = field(default_factory=set)  # words that name a removed value: "status code"
    meaning: str = ""  # negation | comparison | condition: the rule changed without losing a value
    meaning_text: str = ""  # the same, for people
    rule: str = ""  # the one comparison both versions use ("at least"): a value passes or fails it
    kept_numbers: List[Num] = field(default_factory=list)  # suspicious when the comparison changed
    elsewhere: Set[int] = field(default_factory=set)
    findings: List[Finding] = field(default_factory=list)
    untested: List[str] = field(default_factory=list)
    earlier: bool = False  # drift left over from an edit before the latest one

    @property
    def label(self) -> str:
        """The criterion's ID in the current version, so that renumbering does not repeat a label."""
        crit = self.new or self.old
        return (self.new and self.new.id) or (self.old and self.old.id) or (crit.label if crit else "?")

    @property
    def was(self) -> Optional[str]:
        """The ID it had before, if it was renumbered."""
        if self.old and self.new and self.old.id and self.new.id and _norm_id(self.old.id) != _norm_id(self.new.id):
            return self.old.id
        return None


@dataclass
class Result:
    changes: List[Change]
    unchanged: int
    files: int
    tests: int
    ignored: int = 0  # tests marked "ac-drift: ignore"

    def findings(self) -> List[Finding]:
        return [f for c in self.changes for f in c.findings]

    def count(self, level: str) -> int:
        return sum(1 for f in self.findings() if f.confidence == level)


def best_by_test(findings: Iterable[Finding]) -> Dict[Tuple[str, str, int], str]:
    """The highest confidence of each flagged test: one flagged for two criteria is one test to review."""
    best: Dict[Tuple[str, str, int], str] = {}
    for f in findings:
        key = (f.path, f.test, f.line)
        if key not in best or CONFIDENCE[f.confidence] > CONFIDENCE[best[key]]:
            best[key] = f.confidence
    return best


def _unique(nums: List[Num]) -> List[Num]:
    out: List[Num] = []
    for n in nums:
        if not any(n.same_as(m) and n.unit == m.unit for m in out):
            out.append(n)
    return out


def _diff_numbers(ch: Change, old_text: str, new_text: str) -> None:
    on, nn = parse_numbers(old_text), parse_numbers(new_text)
    if on and len(on) == len(nn) and without_numbers(old_text) == without_numbers(new_text):
        # Same sentence, other numbers: compare place by place, which also catches a swap.
        moved: List[Tuple[Num, Num]] = []
        for x, y in zip(on, nn):
            if not x.same_as(y) and not any(x.same_as(a) for a, _ in moved):
                moved.append((x, y))
        ch.removed_numbers = [x for x, _ in moved]
        ch.added_numbers = [y for _, y in moved]
        ch.number_map = dict(enumerate(ch.added_numbers))
        return
    on, nn = _unique(on), _unique(nn)
    ch.removed_numbers = [x for x in on if not any(x.same_as(y) for y in nn)]
    ch.added_numbers = [y for y in nn if not any(x.same_as(y) for x in on)]
    if len(ch.removed_numbers) == len(ch.added_numbers):
        ch.number_map = dict(enumerate(ch.added_numbers))


def _diff_meaning(ch: Change, old_text: str, new_text: str) -> None:
    """Notice rules that changed although nothing disappeared: 'can' -> 'cannot', 'from' -> 'over'."""
    before, after = comparisons(old_text), comparisons(new_text)
    if before == after and len(set(before)) == 1 and before[0] in _RULES:
        ch.rule = before[0]
    if negations(old_text) != negations(new_text):
        ch.meaning, ch.meaning_text = "negation", "negation or restriction changed"
    elif before != after and parse_numbers(old_text) and parse_numbers(new_text):
        ch.meaning = "comparison"
        ch.meaning_text = f"comparison: {', '.join(before) or 'none'} → {', '.join(after) or 'none'}"
        ch.kept_numbers = [n for n in _unique(parse_numbers(old_text))
                           if not any(n is r or n.same_as(r) for r in ch.removed_numbers)]
    elif not (ch.removed_numbers or ch.removed_strings or ch.removed_words):
        added = [w for w in ch.added_words if w not in FILLER]
        if added:
            ch.meaning, ch.meaning_text = "condition", "new wording: " + ", ".join(added[:8])


def _diff(old: Optional[Criterion], new: Optional[Criterion], all_new_numbers: List[Num],
          all_new_words: Set[str], lex: Lexicon) -> Change:
    status = "changed" if old and new else ("removed" if old else "added")
    ch = Change(status=status, old=old, new=new)
    _diff_numbers(ch, old.text if old else "", new.text if new else "")
    ch.elsewhere = {
        i for i, x in enumerate(ch.removed_numbers) if any(x.same_as(v) for v in all_new_numbers)
    }

    os_ = quoted_strings(old.text) if old else []
    ns_ = quoted_strings(new.text) if new else []
    ch.removed_strings = [s for s in os_ if s not in ns_]
    ch.added_strings = [s for s in ns_ if s not in os_]
    if len(ch.removed_strings) == len(ch.added_strings):
        ch.string_map = dict(zip(ch.removed_strings, ch.added_strings))

    okw = lex.keywords(old.text) if old else set()
    nkw = lex.keywords(new.text) if new else set()
    in_strings = set()
    for s in os_:
        in_strings |= lex.keywords(s)
    # "2 weeks" -> "30 days": the unit changed with the number, it is not a removed word.
    units = {stem(n.unit) for n in ch.removed_numbers + ch.added_numbers if n.unit not in ("", "%", "clock")}
    ch.removed_words = sorted((okw - nkw) - all_new_words - in_strings - units)
    ch.added_words = sorted(nkw - okw - units)
    ch.context = okw
    ch.string_words = in_strings
    if old:
        ch.label_words = _labels(old.text, [n.raw for n in ch.removed_numbers] + ch.removed_strings, lex)
    if old and new:
        _diff_meaning(ch, old.text, new.text)
    return ch


def _labels(text: str, values: Sequence[str], lex: Lexicon) -> Set[str]:
    """The words right next to a value say what kind of value it is ("status code 403",
    "870,000 iterations"), so most tests that have the value have them too."""
    out: Set[str] = set()
    for value in values:
        before, found, after = text.partition(value)
        if found:
            left = re.findall(r"[^\W\d_]+", before.lower())
            near = left[-2 if left[-1:] == ["code"] else -1:] + re.findall(r"[^\W\d_]+", after.lower())[:1]
            out |= lex.keywords(" ".join(near))
    return out


def _match(value: float, numbers: List[Num]) -> Optional[Tuple[int, float, float]]:
    """(index of the number, factor, boundary delta) for a literal, or None."""
    for i, n in enumerate(numbers):
        for alt, factor in n.alts:
            if close(value, alt):
                return i, factor, 0.0
    for i, n in enumerate(numbers):
        if n.weak:
            continue
        money = any(factor == 100 for _, factor in n.alts)
        for alt, factor in n.alts:
            if abs(alt) < 10 or not is_int(alt):
                continue
            # 999.99 and 1000.01 sit next to "$1,000" as 49 and 51 sit next to 50.
            for delta in (1.0, -1.0, 0.01, -0.01) if money and factor == 1 else (1.0, -1.0):
                if close(value, alt + delta):
                    return i, factor, delta
    return None


def _asserted(code: str) -> Optional[bool]:
    """Does the line assert that something passes (True) or fails (False)? None if it does not say."""
    code = _BOOL_ARGUMENT.sub(" ", code)
    passes, fails = bool(_PASSES.search(code)), bool(_FAILS.search(code))
    return passes if passes != fails else None


def _follows_new_rule(ch: Change, old: Num, new: Optional[Num], value: float, factor: float, code: str) -> bool:
    """'At least 10' -> 'at least 11', and the test says valid(10) is False: it was already updated."""
    check = _RULES.get(ch.rule)
    asserted = _asserted(code)
    if check is None or asserted is None or new is None or old.kind != new.kind or not factor or not old.value:
        return False
    x = value / factor * old.quantity / old.value  # in the common unit, so 1 hour matches 60 minutes
    return check(x, new.quantity) == asserted != check(x, old.quantity)


def _has_string(raw: str, folded: str, s: str, others: List[str]) -> bool:
    """Does a literal contain ``s``? If ``others`` differ only by case, case decides."""
    if any(fold(s) == fold(o) for o in others):
        return contains_phrase(raw, s)
    return contains_phrase(folded, fold(s))


class _Scorer:
    """Collects the evidence that one test still checks the old version of one criterion."""

    def __init__(self, ch: Change, unit: Unit):
        self.ch = ch
        self.unit = unit
        self.hits: Dict[Tuple[int, str], Hit] = {}
        self.literal = 0
        self.unit_words: Set[str] = set()  # RETURN_DAYS = 14 for "2 weeks": the name says the unit
        self.cap = LOW + 1  # raised by each hit to the highest score it can justify
        values = [v for ln in unit.lines for _, v in ln.nums] + [n.value for ln in unit.lines for n in ln.string_nums]
        values += [n.value for n in unit.name_nums]
        # Removed numbers whose replacement is already in the test: it was probably updated.
        self.updated = {i for i, new in ch.number_map.items()
                        if any(close(v, alt) for v in values for alt, _ in new.alts)}

    def add(self, hit: Hit, weight: int, cap: int) -> None:
        self.cap = max(self.cap, cap)
        first = self.hits.get((hit.line, hit.kind))
        if first is None:
            self.hits[(hit.line, hit.kind)] = hit
            self.literal += weight
            return
        for name in ("found", "suggest"):  # several values on one line: one hit that names them all
            have, more = getattr(first, name), getattr(hit, name)
            if more and more not in (have or "").split(", "):
                setattr(first, name, f"{have}, {more}" if have else more)

    def number(self, line_no: int, code: str, shown: str, value: float, write: Callable[[float], str],
               strong: bool, name: bool = False, linked: str = "") -> None:
        ch = self.ch
        m = _match(value, ch.removed_numbers)
        if not m:
            self.kept_number(line_no, code, value, strong)
            return
        idx, factor, delta = m
        old, new = ch.removed_numbers[idx], ch.number_map.get(idx)
        if not name and _follows_new_rule(ch, old, new, value, factor, code):
            return
        if not name and _bound_elsewhere(ch, old, shown, code + "\n" + linked):
            return
        said = self.unit.tokens & UNIT_STEMS if old.kind in ("time", "size") and not name else set()
        if said and not said & {stem(w) for w in counted_in(old, factor)}:
            return  # TTL_SECONDS == 30 is not "30 minutes"; MAX_UPLOAD_MB == 14 is not 2 weeks
        is_new = [d for n in ch.added_numbers for alt, _ in n.alts for d in (0.0, 1.0, -1.0, 0.01, -0.01)
                  if close(value, alt + d)]
        if delta and is_new:
            return  # 19 is next to the old 18, but it is also the new limit
        if name:
            kind, weight = "name", W_NAME_VALUE
        elif delta:
            kind, weight = "boundary", W_BOUNDARY_STRONG if strong else W_BOUNDARY
        else:
            kind, weight = "value", W_VALUE_STRONG if strong else W_VALUE
        cap = 99
        ambiguous = 0.0 in is_new  # "30 minutes" -> "30 seconds": a bare 30 fits both
        doubtful = ambiguous or idx in self.updated
        # 2 weeks as 14 days is not small, and neither is MIN_PASSWORD_LENGTH = 8 for "8 characters"
        small = old.weak and abs(value) < 10 and not _named_for(ch, old, shown, code + "\n" + linked)
        if small or idx in ch.elsewhere or doubtful:
            weight = max(1, weight // 2)
        if doubtful:
            cap = HIGH - 1
        if idx in self.updated and is_new and not ambiguous:
            cap = MEDIUM - 1  # 18 -> 19: a test with both checks 18 as the value just below
        self.unit_words |= {stem(w) for w in counted_in(old, factor)} & self.unit.tokens
        target = old.convert(factor, new) if new is not None else None
        suggest = f"{shown} → {write(target + delta)}" if target is not None and not ambiguous else None
        self.add(Hit(line_no, kind, code.strip()[:200], old.label, suggest), weight, cap)

    def kept_number(self, line_no: int, code: str, value: float, strong: bool) -> None:
        """After 'from 18' -> 'over 18' the 18 is the same, but what happens at 18 is not."""
        if self.ch.meaning != "comparison":
            return
        m = _match(value, self.ch.kept_numbers)
        if m:
            label = self.ch.kept_numbers[m[0]].label
            self.add(Hit(line_no, "meaning", code.strip()[:200], label), 2 if strong else 1, HIGH - 1)

    def string(self, line_no: int, code: str, raw: str, folded: str, strong: bool) -> None:
        ch = self.ch
        for s in ch.removed_strings:
            if not _has_string(raw, folded, s, ch.added_strings):
                continue
            new = ch.string_map.get(s)
            if any(fold(s) != fold(t) and contains_phrase(fold(t), fold(s)) and fold(t) in folded
                   for t in ch.added_strings):
                continue  # the literal already has the new, longer text
            updated = new is not None and any(
                _has_string(r, f, new, ch.removed_strings) for ln in self.unit.lines for r, f in ln.strings)
            weight = W_STRING_STRONG if strong else W_STRING
            suggest = f'"{s}" → "{new}"' if new is not None else None
            self.add(Hit(line_no, "string", code.strip()[:200], f'"{s}"', suggest),
                     weight // 2 if updated else weight, HIGH - 1 if updated else 99)

    def finding(self) -> Optional[Finding]:
        ch, unit = self.ch, self.unit
        if ch.removed_numbers or ch.removed_strings or ch.kept_numbers:
            for ln in unit.lines:
                for raw, value in ln.nums:
                    self.number(ln.no, ln.shown, raw, value, lambda v, r=raw: format_like(r, v), ln.strong,
                                linked=ln.linked)
                for n in ln.string_nums:
                    self.number(ln.no, ln.shown, n.text, n.value, n.written, ln.strong)
                for raw, folded in ln.strings:
                    self.string(ln.no, ln.shown, raw, folded, ln.strong)
            for n in unit.name_nums:
                self.number(unit.start, unit.name, n.text, n.value, n.written, True, name=True)
        literal = min(self.literal, LITERAL_CAP)
        hits = list(self.hits.values())

        removed = set(ch.removed_words)
        in_name = sorted(removed & unit.name_tokens)
        in_body = sorted((removed & unit.tokens) - set(in_name))
        words = min(2 * len(in_name), 4) + min(len(in_body), 2)
        ctx = sorted((ch.context & unit.tokens) | self.unit_words)

        meaning = 0
        if literal == 0 and (words == 0 or len(ctx) < 2):
            # Nothing old left to look for; fall back to tests that are clearly about this rule.
            # When a comparison changed, the number itself is the evidence, so there is no fallback.
            named = len(ch.context & unit.name_tokens)
            about_it = named >= 3 or (named == 2 and 2 * len(ctx) >= len(ch.context))
            if not (ch.meaning and about_it) or ch.kept_numbers:
                return None
            meaning = W_MEANING
            self.cap = HIGH - 1
            if ch.meaning == "condition":
                # The old rule may still hold in this test, so ask for a name that states nearly
                # the whole rule, and for a test that does not know about the condition yet.
                added = set(ch.added_words) - FILLER
                aware = 2 * len(added & unit.tokens) > len(added)
                if aware or 4 * named < 3 * len(ch.context):
                    self.cap = MEDIUM - 1
            hits.append(Hit(unit.start, "meaning", unit.name, ", ".join(ctx)))
        if in_name or in_body:
            where = "test name" if in_name else "test body"
            hits.append(Hit(unit.start, "word", f"{where} mentions", ", ".join(in_name + in_body)))
            self.cap = 99
        score = min(literal + words + meaning + min(len(ctx), 3), self.cap)
        # A test that shares no vocabulary with the criterion is probably about something else,
        # however many numbers happen to match.
        if len(ctx) == 0:
            score = min(score, MEDIUM - 1)
        elif len(ctx) == 1 and hits and all(h.kind == "meaning" for h in hits):
            score = min(score, MEDIUM - 1)  # the number did not even change; one word is too little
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


def _named_for(ch: Change, old: Num, raw: str, code: str) -> bool:
    """``MIN_PASSWORD_LENGTH == 8`` for "passwords of at least 8 characters": a small number is no
    longer just any 8 when it is set to, or compared with, a name that uses the criterion's words.
    ``order_id=3`` uses "order" too, but an id is not a number of days."""
    value = re.escape(raw) + CODE_SUFFIX + r"(?![\w.])"
    name = r"(?<![\w.])([A-Za-z_][\w.]*)"
    patterns = (name + r"[\"']?\s*(?:[=:]|[=!]==?|[<>]=?)\s*" + value,  # NAME = 8, name: 8, len(name) >= 8
                name + r"\)\s*(?:[=!]==?|[<>]=?)\s*" + value,
                r"(?<![\w.])" + value + r"\s*(?:[=!]==?|[<>]=?)\s*" + name[len(r"(?<![\w.])"):],  # 8 <= NAME
                name + r"\s*,\s*" + value + r"\s*\)",  # assertEqual(NAME, 8)
                r"\(\s*" + value + r"\s*,\s*([A-Za-z_][\w.]*)",  # assertEquals(8, NAME)
                r"expect\(\s*" + name[len(r"(?<![\w.])"):] + r"[^)]*\)\.[\w.]+\(\s*" + value)  # expect(NAME).toBe(8)
    criterion = ch.context - FILLER
    unlike = (OTHER_QUANTITIES | (TIME_NAMES if old.kind != "time" else set())) - criterion
    for pattern in patterns:
        for m in re.finditer(pattern, code):
            words = {stem(w) for w in split_camel(m.group(1)).replace("_", " ").replace(".", " ").lower().split()}
            if words & criterion and not words & unlike:
                return True
    return False


def _bound_elsewhere(ch: Change, old: Num, raw: str, code: str) -> bool:
    """``User(age=50)`` against "orders from $50": the 50 is an age, not an amount.

    Only when every occurrence of the value is bound to such a name, the name is not one of the
    criterion's words, and the criterion's number has a unit the name cannot have: a money amount,
    a percentage or a duration. "Riders less than 30" has no unit, so ``age=30`` still counts.
    The last word of a name says what it holds: ``order_id=3`` is an id, even for "orders ship
    within 3 days".
    """
    dim = (old.kind if old.kind in ("%", "time", "size")
           else "money" if any(factor == 100 for _, factor in old.alts) else "")
    value = re.escape(raw) + CODE_SUFFIX + r"(?![\w.])"
    names = [m.group(1) for m in re.finditer(_BOUND_NAME + value, code)]
    if not names or len(names) < len(re.findall(r"(?<![\w.])" + value, code)):
        return False
    criterion = ch.context | set(ch.removed_words) | set(ch.added_words)
    unlike = OTHER_QUANTITIES if dim == "time" else OTHER_QUANTITIES | TIME_NAMES if dim else TIME_NAMES
    for name in names:
        parts = [stem(w) for w in split_camel(name).replace("_", " ").lower().split()]
        words = set(parts)
        held = bool(parts) and parts[-1] in unlike and parts[-1] not in criterion
        if not held and (words & criterion or not words & unlike):
            return False
    return True


def _score(ch: Change, unit: Unit) -> Optional[Finding]:
    return _Scorer(ch, unit).finding()


FLOOD = 20  # more reports than anyone reads in full for one change
_IDENTIFIER = re.compile(r"\b(?:\w+_\w+|[A-Za-z]*[a-z][A-Z]\w*|[A-Z]{2,}[a-z]\w*)\b")


def _squash(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def _mark_loose(ch: Change, found: List[Tuple[Finding, Unit]], units: Sequence[Unit]) -> None:
    """A common value (exit code 0, "http") in a large suite matches hundreds of tests. The ones
    that something else ties to this rule are then reported in full: a word of it that few tests
    use (and that does not just name the value), an identifier it names (URLField,
    no_args_is_help) or two of its words in the test's name. The rest are marked, to be listed
    briefly. None is hidden: a stale test need not share more with the rule than the value."""
    if sum(f.score >= MEDIUM for f, _ in found) <= FLOOD:
        return
    common = max(FLOOD, len(units) // 20)
    subject = ch.context - ch.string_words - ch.label_words
    rare = {w for w in subject if sum(w in u.tokens for u in units) <= common}
    text = " ".join(c.text for c in (ch.old, ch.new) if c)
    names = {s for s in map(_squash, _IDENTIFIER.findall(text)) if len(s) > 4}
    ties = []
    for f, unit in found:
        tie = bool(rare & unit.tokens) or len(subject & unit.name_tokens) >= 2
        if not tie and names:
            source = _squash(unit.name + " ".join(ln.text for ln in unit.lines))
            tie = any(n in source for n in names)
        ties.append(tie)
    if any(tie and f.score >= MEDIUM for tie, (f, _) in zip(ties, found)):  # else nothing to put first
        for tie, (f, _) in zip(ties, found):
            f.tied = tie


def _untested(ch: Change, values: Set[float], strings: List[Tuple[str, str]]) -> List[str]:
    out: List[str] = []
    for n in ch.added_numbers:
        if not any(round(alt, 6) in values for alt, _ in n.alts):
            out.append(n.label)
    for s in ch.added_strings:
        if not any(_has_string(raw, folded, s, ch.removed_strings) for raw, folded in strings):
            out.append(f'"{s}"')
    return out


def analyze(old_text: str, new_text: str, root: str = ".", *, include: Sequence[str] = (),
            exclude: Sequence[str] = (), also: Sequence[str] = (), glossary: Optional[Dict[str, str]] = None,
            min_confidence: str = "medium") -> Result:
    return analyze_history([old_text], new_text, root, include=include, exclude=exclude, also=also,
                           glossary=glossary, min_confidence=min_confidence)


def analyze_history(old_texts: Sequence[str], new_text: str, root: str = ".", *, include: Sequence[str] = (),
                    exclude: Sequence[str] = (), also: Sequence[str] = (), glossary: Optional[Dict[str, str]] = None,
                    min_confidence: str = "medium") -> Result:
    """Compare the current criteria with several earlier versions, newest first.

    The first version gives the main report. Older ones only add what it does not already
    show, marked ``earlier``: a test that still asserts a value from three edits ago is
    just as stale, and fixing a typo in the criteria must not hide it.
    """
    lex = Lexicon(glossary)
    new_c = parse_criteria(new_text)
    all_new_numbers = [n for c in new_c for n in parse_numbers(c.text)]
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
            changes.append(_diff(o, n, all_new_numbers, all_new_words, lex))
        versions.append(changes)

    if not any(versions):
        return Result(changes=[], unchanged=unchanged, files=0, tests=0)

    units, files = collect_units(root, lex, include, exclude, also)
    pool_values: Set[float] = set()
    pool_strings: List[Tuple[str, str]] = []
    for u in units:
        for ln in u.lines:
            pool_values.update(round(v, 6) for _, v in ln.nums)
            pool_values.update(round(n.value, 6) for n in ln.string_nums)
            pool_strings.extend(ln.strings)
            pool_strings.append((ln.text, fold(ln.text)))

    floor = CONFIDENCE[min_confidence]
    seen_hits: Set[Tuple[str, str, int, str, str]] = set()
    report: List[Change] = []
    for index, changes in enumerate(versions):
        for ch in changes:
            if ch.old is not None:
                scored = [(f, u) for f, u in ((_score(ch, u), u) for u in units if not u.ignored) if f]
                _mark_loose(ch, scored, units)
                found = [f for f, _ in scored if CONFIDENCE[f.confidence] >= floor]
                found.sort(key=lambda f: (not f.tied, -f.score, f.path, f.line))
                ch.findings = found
            if ch.new is not None:
                ch.untested = _untested(ch, pool_values, pool_strings)
            if index:
                ch.earlier = True
                ch.findings = [f for f in ch.findings if not _hit_keys(f) <= seen_hits]
                ch.untested = []  # listed for the latest edit only; long histories get noisy
                if not ch.findings:
                    continue
            report.append(ch)
        for ch in changes:
            for f in ch.findings:
                seen_hits |= _hit_keys(f)

    tests = sum(1 for u in units if not u.name.startswith("("))
    ignored = sum(1 for u in units if u.ignored)
    return Result(changes=report, unchanged=unchanged, files=files, tests=tests, ignored=ignored)


def _hit_keys(f: Finding) -> Set[Tuple[str, str, int, str, str]]:
    return {(f.path, f.test, h.line, h.kind, h.found) for h in f.hits}
