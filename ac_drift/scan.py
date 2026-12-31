"""Find test files and split them into test units (one per test function / scenario)."""
from __future__ import annotations

import fnmatch
import os
import re
from dataclasses import dataclass, field
from functools import cached_property
from typing import Dict, Iterator, List, Optional, Sequence, Set, Tuple

from .text import CODE_STR_RE, Lexicon, Num, code_literals, fold, parse_numbers, quoted_strings, split_camel

SKIP_DIRS = {
    "node_modules", "venv", "env", "__pycache__", "dist", "build", "target", "vendor",
    "coverage", "out", "bin", "obj", "site-packages", "bower_components", "Pods",
}
CODE_EXTS = {
    ".py": "py", ".rb": "rb", ".feature": "feature",
    ".js": "js", ".jsx": "js", ".ts": "js", ".tsx": "js", ".mjs": "js", ".cjs": "js", ".mts": "js", ".cts": "js",
    ".go": "brace", ".java": "brace", ".kt": "brace", ".kts": "brace", ".cs": "brace", ".groovy": "brace",
    ".php": "brace", ".swift": "brace", ".rs": "brace", ".scala": "brace", ".dart": "brace",
    ".c": "brace", ".cc": "brace", ".cpp": "brace", ".cxx": "brace",
    ".exs": "rb",  # Elixir: test "name" do ... end, # comments
}
# Test data next to the tests: fixtures, table files, Jest snapshots.
DATA_EXTS = {".json", ".yaml", ".yml", ".csv", ".tsv", ".toml", ".snap"}
DATA_DIRS = {"fixtures", "__fixtures__", "testdata", "test-data", "test_data", "__snapshots__", "cases"}
DATA_MAX_BYTES = 200_000  # bigger files are recordings and dumps, not hand-written cases
TEST_DIRS = {"test", "tests", "__tests__", "spec", "specs", "testing", "e2e"}
# The whole name has to say "test": ab_testing.py and user_testimonials.ts are not tests.
# "IT" is the Maven/Gradle suffix for integration tests (CheckoutIT); it must follow a
# lower-case letter or digit so names like AUDIT or BENEFIT do not count.
_TEST_STEM = re.compile(r"(?:test_.*|tests?|.*_tests?|.*_unittests?|.*_spec|.*\.(?:tests?|specs?)(?:[._-].*)?"
                        r"|.*(?:Test|Tests|Spec)|.*[a-z0-9]IT)$")
MAX_BYTES = 2_000_000

ASSERT_RE = re.compile(
    r"\b(?:assert\w*|expect\w*|should\w*|must\w*|verify\w*|require(?:[A-Z]\w*|(?=\.))|"
    r"[cC]heck(?!out|box|ed\b|ing\b|sum|point)\w*|"
    r"to(?:Be|Equal|Have|Match|Throw|Contain)\w*|(?:Assert|Expect|Verify|Should)\w*|"
    r"Equal\w*|Errorf|Fatalf|is_expected|eq)\b|===?|!==?"
)
_FEATURE_STRONG = re.compile(r"^\s*(?:Then|And|But)\b|^\s*\|")
# One row of a table of test data inside a test: {50, 0},  (50, 0),  [50, 0],  {total: 50, want: 0},
_ROW_RE = re.compile(r"^\s*[\[{(](?P<inner>.*)[\]})]\s*,?\s*$")
_ROW_KEY = re.compile(r"(?<![\w.])[A-Za-z_]\w*\s*[:=](?![:=])")
_ROW_WORDS = re.compile(r"(?<![\w.])(?:true|false|True|False|null|nil|None|undefined)(?![\w.])")
_ROW_NUM = re.compile(r"(?<![\w.])-?\d[\d_]*(?:\.\d+)?(?:[eE][+-]?\d+)?"
                      r"(?:_?[iuf](?:8|16|32|64|128|size)|[a-zA-Z]{0,2})(?![\w.])")


def _is_data_row(text: str, comment: str) -> bool:
    """A line that holds nothing but literals in brackets, as table-driven tests list their cases."""
    if not text.lstrip().startswith(("[", "{", "(")):
        return False
    code = CODE_STR_RE.sub('""', text)
    if comment and comment in code:
        code = code[:code.index(comment)]
    m = _ROW_RE.match(code)
    if not m or "," not in m.group("inner"):
        return False
    if not re.search(r"\d|\"\"", m.group("inner")):
        return False
    rest = _ROW_NUM.sub(" ", _ROW_WORDS.sub(" ", _ROW_KEY.sub(" ", m.group("inner").replace('""', " "))))
    return not re.search(r"[^\s\[\]{}(),]", rest)


@dataclass
class Line:
    no: int  # 1-based
    text: str
    strong: bool  # an assertion or test data (decorator / annotation / table)
    nums: List[Tuple[str, float]]
    strings: List[Tuple[str, str]]  # (raw, folded)
    string_nums: List[Num]
    note: str = ""  # where values that are not on this line come from
    linked: str = ""  # the code of those lines

    @property
    def shown(self) -> str:
        return self.text.strip() + self.note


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
    ignored: bool = False  # an "ac-drift: ignore" comment on the test


def is_test_file(rel: str) -> bool:
    base = rel.rsplit("/", 1)[-1]
    stem, ext = os.path.splitext(base)
    if ext in DATA_EXTS:
        folders = set(rel.split("/")[:-1])
        return bool(folders & DATA_DIRS)  # tests/data.json may be anything; tests/fixtures/ holds cases
    if ext not in CODE_EXTS:
        return False
    if ext == ".feature" or _TEST_STEM.match(stem) or base == "conftest.py":
        return True
    if CODE_EXTS[ext] == "js" and stem.endswith(".cy"):  # Cypress component tests sit next to the component
        return True
    return any(part in TEST_DIRS for part in rel.split("/")[:-1])


def iter_test_files(root: str, include: Sequence[str] = (), exclude: Sequence[str] = (),
                    also: Sequence[str] = ()) -> Iterator[Tuple[str, str]]:
    """(path, path relative to ``root``) of each file to read as tests. ``include`` replaces the
    built-in detection; ``also`` adds files to it."""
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
            if not (wanted or any(fnmatch.fnmatch(rel, p) for p in also)):
                continue
            try:
                if os.path.getsize(path) > (DATA_MAX_BYTES if os.path.splitext(fn)[1] in DATA_EXTS else MAX_BYTES):
                    continue
            except OSError:
                continue
            yield path, rel
        for fn in sorted(filenames):  # Rust keeps unit tests next to the code, in #[cfg(test)] modules
            rel = os.path.relpath(os.path.join(dirpath, fn), root).replace(os.sep, "/")
            if fn.endswith(".rs") and not include and not is_test_file(rel) and \
                    not any(fnmatch.fnmatch(rel, p) for p in [*exclude, *also]) and \
                    _has_rust_tests(os.path.join(dirpath, fn)):
                yield os.path.join(dirpath, fn), rel


def _has_rust_tests(path: str) -> bool:
    try:
        if os.path.getsize(path) > MAX_BYTES:
            return False
        with open(path, encoding="utf-8", errors="replace") as fh:
            return "#[cfg(test)]" in fh.read()
    except OSError:
        return False


# -- unit finders: each returns (name, start, body, end), 0-based, inclusive ----------

Span = Tuple[str, int, int, int]


_PLAIN = re.compile(r"[^\"'`/#]+")  # code that cannot start a string or comment
_INSIDE = re.compile(r"[^\"'`*\\]*")  # text that cannot end one

Masked = Tuple[List[str], Set[int]]


def _mask(lines: List[str], ext: str) -> Masked:
    """Blank out strings and comments so that only code structure is left.

    Returns the masked lines (same length as the originals) and the indexes of lines that
    start inside a multi-line string or comment.
    """
    hash_comment = ext in (".py", ".rb", ".exs")
    slash_comment = not hash_comment
    triples = {".py": ('"""', "'''"), ".dart": ('"""', "'''")}.get(
        ext, ('"""',) if ext in (".kt", ".kts", ".java", ".scala", ".swift", ".cs") else ())
    backtick = ext in (".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".mts", ".cts", ".go")
    out: List[str] = []
    inside: Set[int] = set()
    closing = ""  # what ends the multi-line string or comment we are in
    for no, line in enumerate(lines):
        if closing:
            inside.add(no)
        buf = []
        i = 0
        while i < len(line):
            if closing:
                if line[i] == "\\" and closing != "*/":
                    buf.append("  "[:len(line) - i])
                    i += 2
                    continue
                if line.startswith(closing, i):
                    buf.append(" " * len(closing))
                    i += len(closing)
                    closing = ""
                    continue
                size = len(_INSIDE.match(line, i + 1).group(0)) + 1  # type: ignore[union-attr]
                buf.append(" " * size)
                i += size
                continue
            plain = _PLAIN.match(line, i)
            if plain:
                buf.append(plain.group(0))
                i = plain.end()
                continue
            ch = line[i]
            triple = next((t for t in triples if line.startswith(t, i)), "")
            if triple:
                closing = triple
            elif ch == "`" and backtick:
                closing = "`"
            elif slash_comment and line.startswith("/*", i):
                closing = "*/"
            if closing:
                size = 2 if closing == "*/" else len(closing)
                buf.append(" " * size)
                i += size
                continue
            if (hash_comment and ch == "#") or (slash_comment and line.startswith("//", i)):
                buf.append(" " * (len(line) - i))
                break
            if ch in "\"'":
                m = CODE_STR_RE.match(line, i)
                # In Rust 'a is a lifetime; only 'x' and '\\n' are literals.
                if m and not (ext == ".rs" and ch == "'" and len(m.group(0)) > 3 and "\\" not in m.group(0)):
                    buf.append('"' + " " * (len(m.group(0)) - 2) + '"')
                    i = m.end()
                    continue
            buf.append(ch)
            i += 1
        out.append("".join(buf))
    return out, inside


def _indent(line: str) -> int:
    expanded = line.expandtabs(4)
    return len(expanded) - len(expanded.lstrip())


_PY_DEF = re.compile(r"^(\s*)(?:async\s+)?def\s+(test\w*)\s*\(")


def _py_units(lines: List[str], masked: Masked) -> List[Span]:
    spans: List[Span] = []
    code, inside = masked
    for i, line in enumerate(code):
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
            elif not (_indent(s) > ind or st[0] in ")]}#"):  # a comment may sit between decorators
                break
            j -= 1
        # skip a multi-line signature
        k = i
        depth = code[i].count("(") - code[i].count(")")
        while depth > 0 and k + 1 < len(lines):
            k += 1
            depth += code[k].count("(") - code[k].count(")")
        end = k
        k += 1
        while k < len(lines):
            # Text inside a multi-line string and comments may sit at any indentation.
            if code[k].strip() and k not in inside and _indent(code[k]) <= ind:
                break
            if code[k].strip() or k in inside or _indent(lines[k]) > ind:
                end = k if lines[k].strip() else end
            k += 1
        spans.append((m.group(2), start, i, end))
    return spans


# Calls that contain a test, by language family. test.describe() and test.beforeEach() do not.
_JS_START = re.compile(
    r"^\s*(?:Deno\.)?(?:it|test|specify|scenario|fit|xit)"
    r"(?!(?:\.\w+)*\.(?:describe|before\w*|after\w*|step|use|extend|configure|info|slow|setTimeout)\b)"
    r"(?:\.\w+)*\s*(?:\(|`|<)"
)
_CALL_START = re.compile(r"^\s*(?:it|test|testWidgets|specify|scenario|should|blocTest(?:<[^>]*>)?)\s*\(\s*(?:[\"']|$)")
_CALL_EXTS = {".dart", ".php", ".scala", ".kt", ".kts"}
_SCALA_SPEC = re.compile(r"\bin\s*\{")  # "A cart" should "ship free" in {
_KOTEST_STRING = re.compile(r'^\s*"\s*"\s*(?:\.config\s*\(.*\)\s*)?\{')  # "ships free" { (after masking)
_ANNOT = re.compile(
    r"^\s*(?:@(?:Test|ParameterizedTest|RepeatedTest|TestFactory|TestTemplate|Property)\b"
    r"|\[(?:Fact|Theory|Test|TestMethod|TestCase|DataTestMethod)\b|#\[(?:\w+::)*[tT]est\b"
    r"|(?:/\*)?\*+\s*@test\b)"
)
_CPP_TEST = re.compile(r"^\s*(?:TEST|TEST_F|TEST_P|TYPED_TEST|TYPED_TEST_P|TEST_CASE|SCENARIO)\s*\(")  # GoogleTest, Catch2
_SPOCK = re.compile(r"^\s*def\s+([\"'])(.+)\1\s*\(")  # def "ships free"() {
_METHOD = re.compile(r"\b(?:fun|void|func|fn|function|Task)\s+(?:\([^)]*\)\s*)?(`[^`]+`|\w+)\s*[(<]")
_NAME_ARG = re.compile(r"\(\s*(" + CODE_STR_RE.pattern + ")")
_EACH_NAME = re.compile(r"[)`]\s*\(\s*(" + CODE_STR_RE.pattern + ")")
_EACH_TABLE = re.compile(r"^\s*(?:it|test)(?:\.(?:only|skip|concurrent))*\.each\s*`\s*$")  # Jest, Vitest
_EACH_BLOCK = re.compile(r"^\s*describe(?:\.(?:only|skip|concurrent))*\.each\s*(?P<open>[(`])")


def _call_name(lines: List[str], start: int, end: int) -> Optional[str]:
    """The title of it('title', ...), also when it is on its own line or after .each(table)."""
    text = "\n".join(lines[start:end + 1])
    m = (_EACH_NAME.search(text) if ".each" in lines[start] else None) or _NAME_ARG.search(text)
    return m.group(1)[1:-1] if m else None


def _block_end(code: List[str], i: int, method: bool) -> int:
    """Last line of the call or method that starts on line ``i`` of the masked code."""
    depth = 0
    opened = expression = False
    limit = min(len(code), i + 800)
    for j in range(i, limit):
        line = code[j]
        quoted = False
        for pos, ch in enumerate(line):
            if ch == "`":  # a name in backticks may hold any bracket: fun `not free :(`()
                quoted = not quoted
            elif quoted:
                continue
            elif ch in "({[":
                depth += 1
                opened = True
            elif ch in ")}]":
                depth -= 1
                if depth <= 0 and opened:
                    if method and ch == "}":
                        return j
                    # test.each(table)('name', ...) and test("name") { ... } go on.
                    if not method and not line[pos + 1:].lstrip().startswith(("(", "{", "`")):
                        return j
            elif method and depth == 0 and opened:
                if ch == "=":
                    expression = True  # fun x() = ..., void X() => ...
                elif ch == ";":
                    return j
        if expression and depth <= 0 and not line.rstrip().endswith(("=", "=>")):
            return j
    return limit - 1 if opened else i


def _brace_units(lines: List[str], ext: str, masked: Masked) -> List[Span]:
    js = CODE_EXTS.get(ext) == "js"
    code, inside = masked
    starts: List[Tuple[str, int, int, bool]] = []  # name ("" for calls), first line, body line, is a method
    pending: Optional[int] = None

    def begin(name: str, i: int, method: bool) -> None:
        nonlocal pending
        starts.append((name, pending if pending is not None else i, i, method))
        pending = None

    for i, line in enumerate(code):
        if _ANNOT.match(lines[i]) and (code[i].strip() or "@test" in lines[i]):
            if pending is None:
                pending = i
            m = _METHOD.search(line)
            if m:  # @Test fun name() {
                begin(m.group(1).strip("`"), i, True)
            continue
        if i in inside and not line.strip():
            continue
        if js and _EACH_TABLE.match(lines[i]):
            # it.each`<table>`('name', fn): the rows are test data, the call starts after the table.
            close = next((k for k in range(i + 1, min(len(lines), i + 200)) if lines[k].lstrip().startswith("`")), None)
            if close is not None:
                starts.append(("", pending if pending is not None else i, close, False))
                pending = None
                continue
        if (js and _JS_START.match(line)) or (ext in _CALL_EXTS and _CALL_START.match(line)):
            begin("", i, False)
            continue
        if ext in (".c", ".cc", ".cpp", ".cxx") and _CPP_TEST.match(line):
            args = lines[i].split("(", 1)[1].rsplit(")", 1)[0]
            quoted = CODE_STR_RE.search(args)
            begin(quoted.group(0)[1:-1] if quoted else ".".join(a.strip() for a in args.split(",")[:2]), i, True)
            continue
        spock = _SPOCK.match(lines[i]) if ext == ".groovy" else None
        if spock:
            begin(spock.group(2), i, True)
            continue
        if ext == ".scala" and '"' in line and _SCALA_SPEC.search(line):
            begin(" ".join(m.group(0)[1:-1] for m in CODE_STR_RE.finditer(lines[i])), i, False)
            continue
        if ext in (".kt", ".kts") and _KOTEST_STRING.match(line):
            begin(CODE_STR_RE.search(lines[i]).group(0)[1:-1], i, False)  # type: ignore[union-attr]
            continue
        m = _METHOD.search(line)
        if m:
            name = m.group(1).strip("`")
            if pending is not None or name.lower().startswith("test"):
                begin(name, i, True)
            pending = None
            continue
        if pending is not None and i - pending > 20:
            pending = None
    spans: List[Span] = []
    last_end = -1
    for name, start, body, method in starts:
        if start <= last_end:
            continue  # nested inside the previous test
        end = _block_end(code, body, method)
        if not method and not name:
            name = _call_name(lines, body, end) or lines[body].strip().split("(")[0]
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
_CSV_FIELD = re.compile(r"'[^']*'|[^,]+")  # one value of a JUnit @CsvSource row


def _feature_units(lines: List[str]) -> List[Span]:
    spans: List[Span] = []
    cur: Optional[Tuple[str, int, int]] = None  # name, first line, the "Scenario:" line

    def close(end: int) -> None:
        if cur is None:
            return
        while end > cur[2] and not lines[end].strip():
            end -= 1
        spans.append((cur[0], cur[1], cur[2], end))

    for i, line in enumerate(lines):
        m = _FEAT_START.match(line)
        if m or _FEAT_BREAK.match(line):
            first = i
            while first > 0 and lines[first - 1].lstrip().startswith("@"):
                first -= 1  # the scenario's tags; a comment above them is about the scenario
            close(first - 1)
            cur = (m.group(1).strip(), first, i) if m else None
    close(len(lines) - 1)
    return spans


# -- building units ---------------------------------------------------------------


_IGNORE = re.compile(r"\bac-drift:\s*ignore(-file)?\b", re.I)


def _ignore_marks(lines: List[str]) -> Tuple[Set[int], Set[int], bool]:
    """Lines with an ``ac-drift: ignore`` comment, lines right below a comment line with one, and
    whether the file has ``ac-drift: ignore-file``. The marker counts in comments only."""
    own: Set[int] = set()
    below: Set[int] = set()
    whole = False
    for i, text in enumerate(lines):
        if "ac-drift" not in text.lower():
            continue
        bare = CODE_STR_RE.sub('""', text)
        starts = [p for p in (bare.find("#"), bare.find("//"), bare.find("/*"), bare.find("<!--")) if p >= 0]
        if bare.lstrip().startswith("*"):  # inside a block comment
            starts.append(bare.find("*"))
        m = _IGNORE.search(bare, min(starts)) if starts else None
        if not m:
            continue
        if m.group(1):
            whole = True
        elif bare[:min(starts)].strip():
            own.add(i)
        else:
            below.add(i + 1)  # a comment line is about the line under it
    return own, below, whole


def _line(no: int, text: str, strong: bool, lang: str) -> Line:
    if lang == "feature" and text.lstrip().startswith(("#", "@")):
        return Line(no=no, text=text, strong=False, nums=[], strings=[], string_nums=[])  # a comment or tags
    if lang == "feature":
        nums = [(n.raw, n.value) for n in parse_numbers(text)]
        strings = quoted_strings(text)
        string_nums: List[Num] = []
        strong = strong or bool(_FEATURE_STRONG.match(text))
    else:
        comment = "#" if lang in ("py", "rb") else "" if lang == "data" else "//"
        nums, strings = code_literals(text, comment)
        string_nums = [n for s in strings for n in parse_numbers(s)]
        strong = strong or bool(ASSERT_RE.search(text)) or _is_data_row(text, comment)
    return Line(no=no, text=text, strong=strong, nums=nums, strings=[(s, fold(s)) for s in strings], string_nums=string_nums)


def _unit(path: str, name: str, idxs: List[int], body: int, lines: List[str], lang: str, lex: Lexicon) -> Unit:
    built = [_line(i + 1, lines[i], i < body, lang) for i in idxs]
    header = " ".join(lines[i] for i in idxs if i < body)
    if lang == "brace" and "CsvSource" in header and "delimiter" not in header:
        for ln in built[:body - idxs[0]]:  # in these annotations "49,5" is the row 49, 5, not 49.5
            ln.string_nums = [n for raw, _ in ln.strings for field in _CSV_FIELD.findall(raw)
                              for n in parse_numbers(field)]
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


# -- constants ----------------------------------------------------------------------


@dataclass
class Constant:
    """A named value outside the tests: ``FREE_FROM = 500_000``, or a table of test data."""

    name: str
    lines: List[Line]
    kind: str = ""  # "setup" or "helper": shown in the note


_CONST_DEF = re.compile(
    r"^\s*(?:(?:export|public|private|protected|internal|static|final|const|let|var|val|readonly)\s+)*"
    r"(?:(?:self|this)\.|@|\$)?(?:[\w.]+(?:<[^=]*>)?(?:\[\])?\s+)?(?P<name>[A-Za-z_]\w+)\s*(?::\s*[^=]+?)?\s*:?=(?![=>~])(?P<value>.*)$"
)
_RB_LET = re.compile(r"^\s*let!?\(:(?P<name>\w+)\)\s*(?P<value>\{.*)$")


def _definition(code: str) -> Optional["re.Match[str]"]:
    if "=" not in code and "let" not in code:
        return None  # neither pattern can match, and most lines end here
    if code.rstrip().endswith(","):
        return None  # a keyword argument in a longer call
    return _CONST_DEF.match(code) or _RB_LET.match(code)


def _constants(lines: List[str], code: List[str], rest: List[int], lang: str,
               setup: Set[int] = frozenset()) -> List[Constant]:  # type: ignore[assignment]
    """Named values outside the tests. In setup code (``setup``), ``self.cart = Cart(total=50)``
    is test data, and later lines such as ``self.cart.add(Item(5))`` add to it."""
    out: List[Constant] = []
    done = -1
    outside = set(rest)
    for i in rest:
        m = _definition(code[i]) if i > done else None
        if not m:
            follow = _SETUP_USE.match(code[i]) if i in setup and i > done else None
            const = follow and next((c for c in reversed(out) if c.kind == "setup" and c.name == follow.group("name")), None)
            if const:
                data = _line(i + 1, lines[i], True, lang)
                if data.nums or data.strings:
                    const.lines.append(data)
            continue
        depth = 0
        end = i
        for j in range(i, min(len(lines), i + 50)):
            text = m.group("value") if j == i else code[j]
            depth += sum(text.count(c) for c in "([{") - sum(text.count(c) for c in ")]}")
            end = j
            if depth <= 0:
                break
        value = "\n".join([m.group("value")] + code[i + 1:end + 1])
        name = m.group("name")
        if depth > 0 or re.search(r"=>|->|\bfunction\b|\blambda\b", value):
            continue
        if re.search(r"\w\s*\(", value) and not name.isupper() and i not in setup:
            continue  # client = Client(timeout=30) is an object, not the value 30
        done = end
        data = [_line(j + 1, lines[j], True, lang) for j in range(i, end + 1) if j in outside]
        data = [ln for ln in data if ln.nums or ln.strings]
        if data or i in setup:
            out.append(Constant(name, data, "setup" if i in setup else ""))
    return [c for c in out if c.lines]


_PY_FIXTURE = re.compile(r"^\s*@(?:[\w.]+\.)?fixture\b")  # @pytest.fixture, @pytest_asyncio.fixture
_PY_ANY_DEF = re.compile(r"^(\s*)(?:async\s+)?def\s+(\w+)\s*\(")
_FIXTURE_NAME = re.compile(r"\bname\s*=\s*[\"'](\w+)[\"']")


def _fixtures(lines: List[str], code: List[str], rest: List[int]) -> Tuple[List[Constant], Set[int]]:
    """pytest fixtures and the values they hold, as constants named after the fixture.

    Returns the fixtures and every line they span, so their local variables are not also
    taken for module constants.
    """
    out: List[Constant] = []
    spanned: Set[int] = set()
    outside = set(rest)
    for i in rest:
        if i in spanned or not _PY_FIXTURE.match(code[i]):
            continue
        j = next((k for k in range(i, min(len(lines), i + 30)) if _PY_ANY_DEF.match(code[k])), None)
        if j is None:
            continue
        found = _PY_ANY_DEF.match(code[j])
        named = _FIXTURE_NAME.search(" ".join(lines[i:j]))  # @pytest.fixture(name="order")
        indent = len(found.group(1))
        end = j
        for k in range(j + 1, len(lines)):
            if code[k].strip() and _indent(code[k]) <= indent:
                break
            if lines[k].strip():
                end = k
        spanned.update(range(i, end + 1))
        data = [_line(k + 1, lines[k], True, "py") for k in range(i, end + 1) if k in outside and k != j]
        data = [ln for ln in data if ln.nums or ln.strings]
        if data:
            out.append(Constant(named.group(1) if named else found.group(2), data))
    return out, spanned


def _py_end(lines: List[str], code: List[str], j: int) -> int:
    """Last line of the Python block whose header is on line ``j``."""
    indent = _indent(code[j])
    end = j
    for k in range(j + 1, len(lines)):
        if code[k].strip() and _indent(code[k]) <= indent:
            break
        if lines[k].strip():
            end = k
    return end


def _rb_end(lines: List[str], j: int) -> int:
    indent = _indent(lines[j])
    return next((k for k in range(j + 1, len(lines))
                 if _indent(lines[k]) == indent and lines[k].strip().startswith("end")), j)


# -- setup code and helper functions ---------------------------------------------------

_PY_SETUP = {"setUp", "setUpClass", "asyncSetUp", "setup_method", "setup_class", "setUpTestData"}
_CALL_SETUP = re.compile(r"^\s*(?:beforeEach|beforeAll|before|setUp|setUpAll)\s*\(")  # Jest, Vitest, Mocha, Dart
_ANNOT_SETUP = re.compile(
    r"^\s*(?:@(?:BeforeEach|Before|BeforeAll|BeforeClass|BeforeMethod|BeforeTest)\b"
    r"|\[(?:SetUp|OneTimeSetUp|TestInitialize|ClassInitialize)\b)"
)
_RB_BEFORE = re.compile(r"^\s*(?:before|prepend_before|append_before)\b.*\bdo\b")
_RB_DEF = re.compile(r"^\s*def\s+(?:self\.)?(\w+[?!]?)")
_JS_HELPER = re.compile(
    r"^\s*(?:export\s+)?(?:async\s+)?function\s*\*?\s*(?P<name>\w+)\s*[(<]"
    r"|^\s*(?:export\s+)?(?:const|let|var)\s+(?P<arrow>\w+)\s*(?::[^=]+)?=\s*(?:async\s+)?"
    r"(?:\([^)]*\)|\w+)\s*(?::[^=]+)?=>"
)
# A method with a declared return type: Cart cartOf(int total) {  (Java, C#, Dart)
_TYPED_METHOD = re.compile(
    r"^\s*(?:(?:public|private|protected|internal|static|final|override|async|virtual)\s+)*"
    r"(?!(?:return|new|throw|else|await|yield|case|var|val|let|const)\b)[A-Za-z_][\w<>\[\],.?]*\s+(\w+)\s*\([^=;]*$"
)
_TYPED_EXTS = {".java", ".cs", ".dart"}
_SETUP_USE = re.compile(r"^\s*(?:(?:self|this)\.|@)?(?!(?:self|this)\.)(?P<name>[A-Za-z_]\w*)(?:\.|\[)")  # cart.add(...)

Region = Tuple[str, int, int]  # name, first line, last line (0-based)


def _setup_and_helpers(lines: List[str], code: List[str], rest: List[int], ext: str, lang: str,
                       skip: Set[int]) -> Tuple[Set[int], List[Region]]:
    """Lines of setup code outside the tests (setUp, beforeEach, @BeforeEach, RSpec before
    and let), and the helper functions there, such as ``def make_cart(total=50)``."""
    setup: Set[int] = set()
    helpers: List[Region] = []
    outside = set(rest)
    taken: Set[int] = set(skip)
    for i in rest:
        if i in taken:
            continue
        text = code[i]
        name, end, is_setup = "", -1, False
        if lang == "py":
            m = _PY_ANY_DEF.match(text)
            if m:
                name, end, is_setup = m.group(2), _py_end(lines, code, i), m.group(2) in _PY_SETUP
        elif lang == "rb":
            if _RB_LET.match(text) or _RB_BEFORE.match(text):
                end, is_setup = (_rb_end(lines, i) if text.rstrip().endswith("do") or _RB_BEFORE.match(text) else i), True
            else:
                m = _RB_DEF.match(text)
                if m:
                    name, end = m.group(1), _rb_end(lines, i)
        elif lang != "feature":
            if _ANNOT_SETUP.match(lines[i]):
                j = next((k for k in range(i, min(len(code), i + 10)) if "(" in code[k] and not _ANNOT_SETUP.match(lines[k])), None)
                if j is not None:
                    end, is_setup = _block_end(code, j, True), True
            elif (lang == "js" or ext == ".dart") and _CALL_SETUP.match(text):
                end, is_setup = _block_end(code, i, False), True
            else:
                m = _JS_HELPER.match(text) if lang == "js" else None
                m2 = None if lang == "js" else (_METHOD.search(text) or (_TYPED_METHOD.match(text) if ext in _TYPED_EXTS else None))
                if m:
                    name, end = m.group("name") or m.group("arrow"), _block_end(code, i, True)
                elif m2:
                    name, end = m2.group(1).strip("`"), _block_end(code, i, True)
        if end < 0:
            continue
        span = range(i, end + 1)
        taken.update(span)
        if is_setup:
            setup.update(k for k in span if k in outside)
        elif name:
            helpers.append((name, i, end))
    return setup, helpers


def _helper_constants(lines: List[str], helpers: List[Region], outside: Set[int], lang: str) -> List[Constant]:
    out: List[Constant] = []
    for name, first, last in helpers:
        data = [_line(k + 1, lines[k], True, lang) for k in range(first, last + 1) if k in outside]
        data = [ln for ln in data if ln.nums or ln.strings]
        if data:
            out.append(Constant(name, data, "helper"))
    return out


@dataclass
class _File:
    path: str
    units: List[Unit]
    code: List[str]  # masked lines
    lang: str
    bodies: List[int]  # for each test unit, the index of its first body line
    constants: List[Constant]
    outside: Optional[Unit]  # lines that belong to no test
    fixtures: List[Constant] = field(default_factory=list)  # pytest fixtures with test data
    helpers: List[Constant] = field(default_factory=list)  # helper functions with test data

    @cached_property
    def text(self) -> str:
        return "\n".join(self.code)

    @cached_property
    def tests(self) -> List[Tuple[Unit, int, str, Set[str]]]:
        """Each test with its first body line, its code and the names it defines itself. Worked
        out once: every constant of every file it may use is checked against it."""
        out = []
        for unit, body in zip(self.units, self.bodies):
            code = self.code[unit.lines[0].no - 1:unit.end]
            defined = {d.group("name") for d in map(_definition, code) if d}
            out.append((unit, body, "\n".join(code), defined))
        return out

    def params(self, body: int) -> str:
        """The parameters of the Python test whose ``def`` is on line index ``body``."""
        text = self.code[body].split("(", 1)[-1]
        depth = self.code[body].count("(") - self.code[body].count(")")
        k = body
        while depth > 0 and k + 1 < len(self.code):
            k += 1
            text += " " + self.code[k]
            depth += self.code[k].count("(") - self.code[k].count(")")
        return text

    def link(self, constants: List[Constant], source: str = "", fixture: bool = False) -> Set[int]:
        """Give each test the values of the constants (or fixtures) it uses. Returns the source lines used."""
        used: Set[int] = set()
        for const in constants:
            use = re.compile(r"(?:(?<![\w.])|(?<=self\.)|(?<=this\.)|(?<=\b" + re.escape(source or const.name) + r"\.))"
                             + re.escape(const.name) + r"(?!\w)(?!\s*(?:=(?!=)|:(?!:)))")
            for unit, body, text, defined in self.tests:
                if const.name not in text or const.name in defined:  # not used, or hidden by a local
                    continue
                requested = self.lang == "py" and bool(use.search(self.params(body)))
                if requested != fixture:
                    continue  # a parameter hides a constant; a fixture is only given to tests that ask for it
                code = self.code[unit.lines[0].no - 1:unit.end]
                at = [ln for ln, c in zip(unit.lines, code) if use.search(c)]
                if not at:
                    continue
                line = next((ln for ln in at if ln.strong), at[0])
                where = " ".join(part for part in (source, "fixture" if fixture else const.kind, "line") if part)
                used |= _give(line, const.lines, f"{const.name}: {where} {const.lines[0].no}")
        return used

    def link_tables(self, tables: List[Tuple[int, int, int]]) -> Set[int]:
        """describe.each(table)('name', fn): the rows are test data for every test in the block."""
        used: Set[int] = set()
        if not self.outside:
            return used
        for first, last, end in tables:
            rows = [ln for ln in self.outside.lines if first <= ln.no - 1 <= last]
            for unit in self.units:
                if rows and last < unit.lines[0].no - 1 <= end:
                    line = next((ln for ln in unit.lines if ln.strong), unit.lines[0])
                    used |= _give(line, rows, f"table line {rows[0].no}")
        return used

    def drop(self, used: Set[int]) -> None:
        """Values reported through a test need not be reported again where they are defined."""
        for ln in self.outside.lines if self.outside else []:
            if ln.no in used:
                ln.nums, ln.strings, ln.string_nums = [], [], []


def _give(line: Line, source: List[Line], note: str) -> Set[int]:
    """Count the values of ``source`` lines at ``line`` of a test. Returns their line numbers."""
    line.note += f"  [{note}]"
    for ln in source:
        line.linked += "\n" + ln.text
        line.nums = line.nums + ln.nums
        line.strings = line.strings + ln.strings
        line.string_nums = line.string_nums + ln.string_nums
    return {ln.no for ln in source}


def _each_tables(lines: List[str], code: List[str]) -> List[Tuple[int, int, int]]:
    """(first table line, last table line, last line of the block) of each describe.each block."""
    out: List[Tuple[int, int, int]] = []
    for i, line in enumerate(lines):
        m = _EACH_BLOCK.match(line)  # the raw line: masking hides the backtick of a template table
        if not m:
            continue
        if m.group("open") == "`":
            last = next((k for k in range(i + 1, min(len(lines), i + 200)) if lines[k].lstrip().startswith("`")), None)
        else:
            last = _call_close(code, i)
        if last is not None:
            out.append((i, last, _block_end(code, i, False)))
    return out


def _call_close(code: List[str], i: int) -> Optional[int]:
    """The line where the first bracket opened on line ``i`` closes."""
    depth = 0
    for k in range(i, min(len(code), i + 400)):
        for ch in code[k]:
            if ch in "([{":
                depth += 1
            elif ch in ")]}":
                depth -= 1
                if depth == 0:
                    return k
    return None


def _link_files(files: List[_File]) -> None:
    """Follow constants that a test file imports from another test file, such as tests/constants.py,
    and pytest fixtures from a conftest.py to the tests below it."""
    conftests = [f for f in files if os.path.basename(f.path) == "conftest.py" and f.fixtures]
    given = {id(f): {c.name for c in f.fixtures} for f in files}  # pytest uses the nearest definition
    for helper in sorted(conftests, key=lambda f: -f.path.count("/")):
        folder = os.path.dirname(helper.path)
        used: Set[int] = set()
        for user in files:
            if user is helper or user.lang != "py" or (folder and not user.path.startswith(folder + "/")):
                continue
            fixtures = [c for c in helper.fixtures if c.name not in given[id(user)]]
            given[id(user)] |= {c.name for c in fixtures}
            used |= user.link(fixtures, "conftest", fixture=True)
        helper.drop(used)
    # The top-level text of each file, and which files name each word there, built once: a repository
    # with thousands of test files would otherwise join every file's text again for each helper file.
    tops = {id(f): "\n".join(ln.text for ln in f.outside.lines) for f in files if f.outside}
    naming: Dict[str, List[_File]] = {}
    for user in files:
        for word in set(re.findall(r"\w+", tops.get(id(user), ""))):
            naming.setdefault(word, []).append(user)
    for helper in files:
        stem = os.path.splitext(os.path.basename(helper.path))[0]
        if not (helper.constants or helper.helpers) or stem in ("index", "__init__"):
            continue
        parts = re.findall(r"\w+", stem)  # test-helpers.js and cart.fixtures.ts are named by every part
        users = naming.get(min(parts, key=lambda w: len(naming.get(w, []))), []) if parts else files
        if parts != [stem]:
            users = [f for f in users if stem in tops.get(id(f), "")
                     and re.search(r"\b" + re.escape(stem) + r"\b", tops[id(f)])]
        used: Set[int] = set()
        for user in users:
            if user is helper:
                continue
            top = tops[id(user)]
            own = {c.name for c in user.constants + user.helpers}
            wanted = [c for c in helper.constants if c.name not in own and c.name.isupper()]
            wanted += [c for c in helper.helpers if c.name not in own]
            imported = [c for c in wanted  # the plain substring test is cheap and rules most out
                        if c.name in top and re.search(r"(?<!\w)" + re.escape(c.name) + r"(?!\w)", top)
                        or f"{stem}.{c.name}" in user.text]
            used |= user.link(imported, stem)
        helper.drop(used)


def units_for_file(path: str, text: str, lex: Lexicon) -> List[Unit]:
    return _parse(path, text, lex).units


def _parse(path: str, text: str, lex: Lexicon) -> _File:
    ext = os.path.splitext(path)[1]
    lang = CODE_EXTS.get(ext, "brace")
    lines = text.splitlines()
    if not lines:
        return _File(path, [], [], lang, [], [], None)
    own, below, whole = _ignore_marks(lines)
    if whole:
        return _File(path, [], [], lang, [], [], None)
    if ext in DATA_EXTS:
        return _data_file(path, lines, lex, own | below)
    masked: Masked = (lines, set()) if lang == "feature" else _mask(lines, ext)
    if lang == "py":
        spans = _py_units(lines, masked)
    elif lang == "rb":
        spans = _rb_units(lines)
    elif lang == "feature":
        spans = _feature_units(lines)
    else:
        spans = _brace_units(lines, ext, masked)

    keep = range(len(lines))
    if ext == ".rs" and not is_test_file(path) and "#[cfg(test)]" in text:
        # Only the test module of a source file. Without one, the file was asked for by --include.
        cfg = next((i for i, ln in enumerate(lines) if ln.strip().startswith("#[cfg(test)]")), None)
        mod = None if cfg is None else next((k for k in range(cfg, min(len(lines), cfg + 5)) if "mod " in masked[0][k]), None)
        keep = range(cfg, _block_end(masked[0], mod, True) + 1) if cfg is not None and mod is not None else range(0)
        spans = [sp for sp in spans if sp[1] in keep]
    units: List[Unit] = []
    covered: Set[int] = set(range(len(lines))) - set(keep)
    for name, start, body, end in spans:
        idxs = list(range(start, end + 1))
        covered.update(idxs)
        units.append(_unit(path, name, idxs, body, lines, lang, lex))
    rest = [i for i in range(len(lines)) if i not in covered and lines[i].strip()]
    bodies = [body for _, _, body, _ in spans]
    outside = None
    if rest:
        outside = _unit(path, "(module level)" if spans else "(whole file)", rest, -1, lines, lang, lex)
    code = masked[0]
    fixtures, spanned = _fixtures(lines, code, rest) if lang == "py" else ([], set())
    setup, regions = _setup_and_helpers(lines, code, rest, ext, lang, spanned)
    in_helpers = {k for _, first, last in regions for k in range(first, last + 1)}
    helpers = _helper_constants(lines, regions, set(rest), lang)
    plain = [i for i in rest if i not in spanned and i not in in_helpers]
    constants = [] if lang == "feature" else _constants(lines, code, plain, lang, setup)
    parsed = _File(path, units, code, lang, bodies, constants, outside, fixtures, helpers)
    for unit, (_, start, body, _) in zip(units, spans):
        unit.ignored = bool({start, body} & (own | below))  # on the test, its annotation or the comment above
    _forget([ln for u in units + ([outside] if outside else []) for ln in u.lines]
            + [ln for c in constants + fixtures + helpers for ln in c.lines], own | below)
    parsed.drop(parsed.link(constants) | parsed.link(fixtures, fixture=True) | parsed.link(helpers)
                | parsed.link_tables(_each_tables(lines, code) if lang == "js" else []))
    if outside:
        units.append(outside)
    return parsed


def _forget(lines: List[Line], ignored: Set[int]) -> None:
    """Lines marked ``ac-drift: ignore`` hold no values."""
    for ln in lines:
        if ln.no - 1 in ignored:
            ln.nums, ln.strings, ln.string_nums = [], [], []


def _data_file(path: str, lines: List[str], lex: Lexicon, ignored: Set[int]) -> _File:
    """A fixture, table or snapshot: one unit whose every line is test data."""
    idxs = [i for i, ln in enumerate(lines) if ln.strip()]
    if not idxs:
        return _File(path, [], [], "data", [], [], None)
    unit = _unit(path, "(data) " + os.path.basename(path), idxs, len(lines), lines, "data", lex)
    _forget(unit.lines, ignored)
    unit.name_tokens = lex.keywords(split_camel(os.path.splitext(os.path.basename(path))[0]).replace("_", " "))
    return _File(path, [unit], lines, "data", [], [], None)


def collect_units(root: str, lex: Lexicon, include: Sequence[str] = (), exclude: Sequence[str] = (),
                  also: Sequence[str] = ()) -> Tuple[List[Unit], int]:
    files: List[_File] = []
    for path, rel in iter_test_files(root, include, exclude, also):
        try:
            with open(path, encoding="utf-8", errors="replace") as fh:
                text = fh.read()
        except OSError:
            continue
        files.append(_parse(rel, text, lex))
    _link_files(files)
    return [u for f in files for u in f.units], len(files)
