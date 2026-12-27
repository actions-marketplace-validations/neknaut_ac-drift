"""Find test files and split them into test units (one per test function / scenario)."""
from __future__ import annotations

import fnmatch
import os
import re
from dataclasses import dataclass
from typing import Iterator, List, Optional, Sequence, Set, Tuple

from .text import CODE_STR_RE, Lexicon, Num, code_literals, fold, parse_numbers, quoted_strings, split_camel

SKIP_DIRS = {
    "node_modules", "venv", "env", "__pycache__", "dist", "build", "target", "vendor",
    "coverage", "out", "bin", "obj", "site-packages", "bower_components", "Pods",
}
CODE_EXTS = {
    ".py": "py", ".rb": "rb", ".feature": "feature",
    ".js": "js", ".jsx": "js", ".ts": "js", ".tsx": "js", ".mjs": "js", ".cjs": "js",
    ".go": "brace", ".java": "brace", ".kt": "brace", ".kts": "brace", ".cs": "brace",
    ".php": "brace", ".swift": "brace", ".rs": "brace", ".scala": "brace", ".dart": "brace",
}
TEST_DIRS = {"test", "tests", "__tests__", "spec", "specs", "testing", "e2e"}
# "IT" is the Maven/Gradle suffix for integration tests (CheckoutIT); it must follow a
# lower-case letter or digit so names like AUDIT or BENEFIT do not count.
_TEST_STEM = re.compile(r"^test_.*|.*_test|.*\.(?:test|spec)|.*(?:Test|Tests|Spec|_spec)$|.*[a-z0-9]IT$")
MAX_BYTES = 2_000_000

ASSERT_RE = re.compile(
    r"\b(?:assert\w*|expect\w*|should\w*|must\w*|verify\w*|require\w*|check\w*|"
    r"to(?:Be|Equal|Have|Match|Throw|Contain)\w*|(?:Assert|Expect|Verify|Should|Check)\w*|"
    r"Equal\w*|Errorf|Fatalf|is_expected|eq)\b|===?|!==?"
)
_FEATURE_STRONG = re.compile(r"^\s*(?:Then|And|But)\b|^\s*\|")


@dataclass
class Line:
    no: int  # 1-based
    text: str
    strong: bool  # an assertion or test data (decorator / annotation / table)
    nums: List[Tuple[str, float]]
    strings: List[Tuple[str, str]]  # (raw, folded)
    string_nums: List[Num]


@dataclass
class Unit:
    path: str
    name: str
    start: int  # 1-based, inclusive
    end: int
    lines: List[Line]
    tokens: Set[str]
    name_tokens: Set[str]
    name_nums: List[Num]


def is_test_file(rel: str) -> bool:
    base = rel.rsplit("/", 1)[-1]
    stem, ext = os.path.splitext(base)
    if ext not in CODE_EXTS:
        return False
    if ext == ".feature" or _TEST_STEM.match(stem):
        return True
    return any(part in TEST_DIRS for part in rel.split("/")[:-1])


def iter_test_files(root: str, include: Sequence[str] = (), exclude: Sequence[str] = ()) -> Iterator[Tuple[str, str]]:
    if os.path.isfile(root):
        yield root, os.path.basename(root)
        return
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS and not d.startswith("."))
        for fn in sorted(filenames):
            path = os.path.join(dirpath, fn)
            rel = os.path.relpath(path, root).replace(os.sep, "/")
            if any(fnmatch.fnmatch(rel, p) for p in exclude):
                continue
            wanted = any(fnmatch.fnmatch(rel, p) for p in include) if include else is_test_file(rel)
            if not wanted:
                continue
            try:
                if os.path.getsize(path) > MAX_BYTES:
                    continue
            except OSError:
                continue
            yield path, rel


# -- unit finders: each returns (name, start, body, end), 0-based, inclusive ----------

Span = Tuple[str, int, int, int]


def _indent(line: str) -> int:
    expanded = line.expandtabs(4)
    return len(expanded) - len(expanded.lstrip())


_PY_DEF = re.compile(r"^(\s*)(?:async\s+)?def\s+(test\w*)\s*\(")


def _py_units(lines: List[str]) -> List[Span]:
    spans: List[Span] = []
    for i, line in enumerate(lines):
        m = _PY_DEF.match(line)
        if not m:
            continue
        ind = _indent(line)
        start = i
        j = i - 1
        while j >= 0:
            s = lines[j]
            st = s.strip()
            if not st:
                break
            if _indent(s) == ind and st.startswith("@"):
                start = j
            elif not (_indent(s) > ind or st[0] in ")]}"):
                break
            j -= 1
        # skip a multi-line signature
        k = i
        depth = lines[i].count("(") - lines[i].count(")")
        while depth > 0 and k + 1 < len(lines):
            k += 1
            depth += lines[k].count("(") - lines[k].count(")")
        end = k
        k += 1
        while k < len(lines):
            s = lines[k]
            if s.strip() and _indent(s) <= ind:
                break
            if s.strip():
                end = k
            k += 1
        spans.append((m.group(2), start, i, end))
    return spans


_JS_START = re.compile(r"^\s*(?:Deno\.)?(?:it|test|specify|scenario)(?:\.\w+)*\s*(?:\(|`)")
_ANNOT = re.compile(
    r"^\s*(?:@(?:Test|ParameterizedTest|RepeatedTest|TestFactory|TestTemplate|Property)\b"
    r"|\[(?:Fact|Theory|Test|TestMethod|TestCase|DataTestMethod)\b|#\[(?:\w+::)*test\b)"
)
_METHOD = re.compile(r"\b(?:fun|void|func|fn|function|Task)\s+(?:\([^)]*\)\s*)?(`[^`]+`|\w+)\s*[(<]")


def _first_string(line: str) -> Optional[str]:
    m = CODE_STR_RE.search(line)
    return m.group(0)[1:-1] if m else None


def _brace_end(lines: List[str], i: int, js: bool) -> int:
    braces = parens = 0
    opened = saw_paren = False
    limit = min(len(lines), i + 800)
    for j in range(i, limit):
        s = CODE_STR_RE.sub('""', lines[j]).split("//", 1)[0]
        for ch in s:
            if ch == "{":
                braces += 1
                opened = True
            elif ch == "}":
                braces -= 1
                if opened and braces <= 0:
                    return j
            elif ch == "(":
                parens += 1
                saw_paren = True
            elif ch == ")":
                parens -= 1
        if js and not opened and saw_paren and parens <= 0:
            return j
    return limit - 1 if opened else i


def _brace_units(lines: List[str], js: bool) -> List[Span]:
    starts: List[Tuple[str, int, int]] = []
    pending: Optional[int] = None
    for i, line in enumerate(lines):
        if _ANNOT.match(line):
            if pending is None:
                pending = i
            continue
        if js and _JS_START.match(line):
            name = _first_string(line) or line.strip().split("(")[0]
            starts.append((name, pending if pending is not None else i, i))
            pending = None
            continue
        m = _METHOD.search(line)
        if m:
            name = m.group(1).strip("`")
            if pending is not None or name.lower().startswith("test"):
                starts.append((name, pending if pending is not None else i, i))
            pending = None
            continue
        if pending is not None and i - pending > 20:
            pending = None
    spans: List[Span] = []
    last_end = -1
    for name, start, body in starts:
        if start <= last_end:
            continue  # nested inside the previous test
        end = _brace_end(lines, body, js)
        spans.append((name, start, body, end))
        last_end = end
    return spans


_RB_START = re.compile(r"^(\s*)(?:(?:it|specify|scenario|test|example)\s*\(?\s*(['\"])(.*?)\2.*\bdo\b|def\s+(test_\w+))")


def _rb_units(lines: List[str]) -> List[Span]:
    spans: List[Span] = []
    for i, line in enumerate(lines):
        m = _RB_START.match(line)
        if not m:
            continue
        ind = _indent(line)
        end = i
        for k in range(i + 1, len(lines)):
            if _indent(lines[k]) == ind and lines[k].strip().startswith("end"):
                end = k
                break
        spans.append((m.group(3) or m.group(4), i, i, end))
    return spans


_FEAT_START = re.compile(r"^\s*(?:Scenario Outline|Scenario Template|Scenario|Example)\s*:\s*(.*)$", re.I)
_FEAT_BREAK = re.compile(r"^\s*(?:Feature|Rule|Background)\s*:", re.I)


def _feature_units(lines: List[str]) -> List[Span]:
    spans: List[Span] = []
    cur: Optional[Tuple[str, int]] = None

    def close(end: int) -> None:
        if cur is None:
            return
        while end > cur[1] and not lines[end].strip():
            end -= 1
        spans.append((cur[0], cur[1], cur[1], end))

    for i, line in enumerate(lines):
        m = _FEAT_START.match(line)
        if m or _FEAT_BREAK.match(line):
            close(i - 1)
            cur = (m.group(1).strip(), i) if m else None
    close(len(lines) - 1)
    return spans


# -- building units ---------------------------------------------------------------


def _line(no: int, text: str, strong: bool, lang: str) -> Line:
    if lang == "feature":
        nums = [(n.raw, n.value) for n in parse_numbers(text)]
        strings = quoted_strings(text)
        string_nums: List[Num] = []
        strong = strong or bool(_FEATURE_STRONG.match(text))
    else:
        nums, strings = code_literals(text, "#" if lang in ("py", "rb") else "//")
        string_nums = [n for s in strings for n in parse_numbers(s)]
        strong = strong or bool(ASSERT_RE.search(text))
    return Line(no=no, text=text, strong=strong, nums=nums, strings=[(s, fold(s)) for s in strings], string_nums=string_nums)


def _unit(path: str, name: str, idxs: List[int], body: int, lines: List[str], lang: str, lex: Lexicon) -> Unit:
    built = [_line(i + 1, lines[i], i < body, lang) for i in idxs]
    readable = split_camel(name).replace("_", " ")
    return Unit(
        path=path,
        name=name,
        start=idxs[0] + 1,
        end=idxs[-1] + 1,
        lines=built,
        tokens=lex.keywords("\n".join(lines[i] for i in idxs) + "\n" + name),
        name_tokens=lex.keywords(readable),
        name_nums=parse_numbers(readable),
    )


def units_for_file(path: str, text: str, lex: Lexicon) -> List[Unit]:
    lang = CODE_EXTS.get(os.path.splitext(path)[1], "brace")
    lines = text.splitlines()
    if not lines:
        return []
    if lang == "py":
        spans = _py_units(lines)
    elif lang == "rb":
        spans = _rb_units(lines)
    elif lang == "feature":
        spans = _feature_units(lines)
    else:
        spans = _brace_units(lines, js=lang == "js")

    units: List[Unit] = []
    covered: Set[int] = set()
    for name, start, body, end in spans:
        idxs = list(range(start, end + 1))
        covered.update(idxs)
        units.append(_unit(path, name, idxs, body, lines, lang, lex))
    rest = [i for i in range(len(lines)) if i not in covered and lines[i].strip()]
    if rest:
        name = "(module level)" if spans else "(whole file)"
        units.append(_unit(path, name, rest, -1, lines, lang, lex))
    return units


def collect_units(root: str, lex: Lexicon, include: Sequence[str] = (), exclude: Sequence[str] = ()) -> Tuple[List[Unit], int]:
    units: List[Unit] = []
    files = 0
    for path, rel in iter_test_files(root, include, exclude):
        try:
            with open(path, encoding="utf-8", errors="replace") as fh:
                text = fh.read()
        except OSError:
            continue
        files += 1
        units.extend(units_for_file(rel, text, lex))
    return units, files
