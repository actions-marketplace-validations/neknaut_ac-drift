"""Text helpers shared by the AC parser and the test scanner.

Everything here is language-agnostic on purpose: numbers and quoted strings
mean the same thing whether the acceptance criteria are written in English or
Vietnamese, and a small glossary bridges the most common domain words.
"""
from __future__ import annotations

import math
import re
import unicodedata
from dataclasses import dataclass
from typing import Dict, Iterator, List, Optional, Set, Tuple


def fold(text: str) -> str:
    """Lower-case and strip diacritics: 'Đơn hàng' -> 'don hang'."""
    if text.isascii():
        return text.lower()
    text = text.replace("đ", "d").replace("Đ", "D")
    text = unicodedata.normalize("NFD", text)
    text = "".join(ch for ch in text if unicodedata.category(ch) != "Mn")
    return text.lower()


_CAMEL_RE = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")


def split_camel(text: str) -> str:
    """'freeShippingThreshold' -> 'free Shipping Threshold'."""
    return _CAMEL_RE.sub(" ", text)


# --------------------------------------------------------------------------
# Keywords
# --------------------------------------------------------------------------

_EN_STOP = """
a an the and or but nor of to in on at for from by with without within is are was
were be been being am it its this that these those as if then than when while where
which who whom whose what must should shall will would can could may might not no
yes any all each every only also into onto over under up down out off has have had
do does did done so such their there they them he she we you your our us me my per
via get gets got given test tests testing assert asserts expect expects true false
none null nil self def return returns const let var function func fn import await
async void public private static class end least most more less same other another
just very too case cases after before scenario feature example examples step steps like still
zero one two three four five six seven eight nine eleven twelve thirteen fourteen fifteen
sixteen seventeen eighteen nineteen twenty thirty forty fifty sixty seventy eighty ninety hundred
"""
# Number words are read as numbers. "ten" stays a word: folded Vietnamese "tên" is "name".

# Vietnamese function words, already folded (no diacritics).
_VI_STOP = """
va hoac cua cho khi thi la co duoc nhung cac mot nay do voi tu den trong neu phai se
da dang khong bi ra vao len xuong nhu theo tren duoi sau truoc moi tat ca nao gi ai
it nhat hon bang tai ve de o con cung van chi rang hay chua roi ma nen nhe muc
"""

STOPWORDS = frozenset((_EN_STOP + _VI_STOP).split())

# Folded Vietnamese phrase -> English words commonly used for it in code.
# Users can extend this with --glossary.
GLOSSARY: Dict[str, str] = {
    "mien phi": "free",
    "phi van chuyen": "shipping fee",
    "phi ship": "shipping fee",
    "van chuyen": "shipping",
    "giao hang": "delivery shipping",
    "don hang": "order",
    "gio hang": "cart",
    "thanh toan": "payment checkout pay",
    "giam gia": "discount",
    "ma giam gia": "coupon discount code",
    "khuyen mai": "promotion promo discount",
    "uu dai": "promotion discount",
    "mat khau": "password",
    "dang nhap": "login signin sign",
    "dang xuat": "logout signout",
    "dang ky": "register signup",
    "tai khoan": "account",
    "nguoi dung": "user",
    "khach hang": "customer",
    "khach": "guest",
    "thanh vien": "member membership",
    "san pham": "product item",
    "so luong": "quantity qty",
    "gia": "price",
    "tong tien": "total amount",
    "so tien": "amount",
    "hoan tien": "refund",
    "huy": "cancel",
    "ton kho": "stock inventory",
    "het hang": "out of stock",
    "het han": "expire expired expiry",
    "thoi gian": "time duration timeout",
    "phut": "minute",
    "giay": "second",
    "gio": "hour",
    "ngay": "day date",
    "tuan": "week",
    "thang": "month",
    "toi da": "max maximum limit",
    "toi thieu": "min minimum",
    "gioi han": "limit",
    "so dien thoai": "phone",
    "thong bao": "notification notify message",
    "loi": "error",
    "hien thi": "display show",
    "tim kiem": "search",
    "danh sach": "list",
    "phan trang": "pagination page",
    "xoa": "delete remove",
    "chinh sua": "edit update",
    "tao": "create",
    "luu": "save",
    "tai len": "upload",
    "tai xuong": "download",
    "diem": "point score",
    "lan": "attempt time",
    "khoa": "lock locked",
    "xac thuc": "verify auth authentication",
    "thue": "tax vat",
    "phi": "fee",
    "so du": "balance",
    "dia chi": "address",
    "ton tai": "exist exists",
    "hop le": "valid",
    "khong hop le": "invalid",
    "bat buoc": "required",
}

_WORD_RE = re.compile(r"[a-z]+")

# Different names for the same thing in stories and in code. The first word stands for all, so
# a concept counts once however it is written. Kept to words that rarely mean anything else.
_SYNONYMS = """
guest anonymous visitor unauthenticated
checkout purchase purchased purchasing buy buying bought
login signin logon
logout signout logoff
register signup registration registered registering
pay payment paid paying
shipping ship shipment shipped delivery deliver delivered
cart basket
coupon voucher
discount rebate
refund refunded refunding reimburse reimbursement
cancel cancelled canceled cancelling cancellation
expire expired expiry expiration
delete deleted remove removed deletion removal
upload uploaded uploading
customer shopper buyer
password passwd pwd passcode
stock inventory
quantity qty
maximum max
minimum min
fee surcharge
"""
_CANONICAL = {w: group.split()[0] for group in _SYNONYMS.strip().splitlines() for w in group.split()}
_TWO_WORDS = [
    (re.compile(r"(?<![a-z])" + verb + r"[ _-]" + particle + r"(?![a-z])"), one)
    for verb, particle, one in (
        (r"check(?:s|ed|ing)?", "out", "checkout"),
        (r"(?:sign|log)(?:s|ed|ged|ing|ging)?", "(?:in|on)", "login"),
        (r"(?:sign|log)(?:s|ed|ged|ing|ging)?", "(?:out|off)", "logout"),
        (r"sign(?:s|ed|ing)?", "up", "register"),
    )
]


def stem(word: str) -> str:
    """Very light English stemming: plurals only."""
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us", "is")):
        return word[:-1]
    return word


class Lexicon:
    """Turns AC sentences and code into comparable keyword sets."""

    def __init__(self, glossary: Optional[Dict[str, str]] = None):
        merged = dict(GLOSSARY)
        for key, value in (glossary or {}).items():
            merged[fold(key).strip()] = fold(value)
        self._entries = [
            (key, re.compile(r"(?<![a-z])" + re.escape(key) + r"(?![a-z])"), value)
            for key, value in sorted(merged.items(), key=lambda kv: -len(kv[0]))
            if key
        ]

    def expand(self, folded: str) -> str:
        """Add the glossary's words for the phrases in the text. The longest phrase wins:
        "khong hop le" is "invalid" and not also "hop le" ("valid"), "khach hang" is no guest."""
        found = sorted((m.start(), -len(key), value)
                       for key, rx, value in self._entries if key in folded for m in rx.finditer(folded))
        extra: List[str] = []
        end = 0
        for start, length, value in found:
            if start >= end:
                extra.append(value)
                end = start - length
        return folded + (" " + " ".join(extra) if extra else "")

    def keywords(self, text: str) -> Set[str]:
        folded = self.expand(fold(split_camel(text)))
        for pattern, one in _TWO_WORDS:
            folded = pattern.sub(one, folded)
        out: Set[str] = set()
        for word in set(_WORD_RE.findall(folded)):  # a test repeats most of its words
            if len(word) < 2 or word in STOPWORDS:
                continue
            word = stem(word)
            word = _CANONICAL.get(word, word)
            if word not in STOPWORDS:
                out.add(word)
        return out


# --------------------------------------------------------------------------
# Numbers
# --------------------------------------------------------------------------

_SCALE = {
    "k": 1e3, "nghin": 1e3, "ngan": 1e3, "thousand": 1e3,
    "m": 1e6, "tr": 1e6, "trieu": 1e6, "million": 1e6, "mil": 1e6,
    "ty": 1e9, "bn": 1e9, "billion": 1e9,
    "hundred": 1e2,
}
_TIME = {
    "ms": 0.001, "millisecond": 0.001,
    "s": 1, "sec": 1, "second": 1, "giay": 1,
    "min": 60, "minute": 60, "phut": 60,
    "h": 3600, "hr": 3600, "hour": 3600, "gio": 3600,
    "day": 86400, "ngay": 86400,
    "week": 604800, "tuan": 604800,
    "month": 2592000,  # 30 days
    "year": 31536000,  # 365 days
}
_TIME_STEPS = (60, 3600, 86400)  # code may count a longer time in minutes, hours or days
# Sizes in bytes. Code writes 5 MB as 5 * 1024 * 1024, 5_242_880 or 5_000_000.
_SIZE = {"byte": 1, "kb": 1024, "kib": 1024, "mb": 1024 ** 2, "mib": 1024 ** 2,
         "gb": 1024 ** 3, "gib": 1024 ** 3, "tb": 1024 ** 4, "tib": 1024 ** 4}
_DIGIT_RE = re.compile(r"\d")
_CLOCK_RE = re.compile(r"(?<![\w.,:])(?P<h>1[0-2]|0?[1-9])(?::(?P<m>[0-5]\d))?\s?(?P<ap>am|pm|a\.m\.|p\.m\.)(?![\w])")
# 23:50 or 18:00:00 is a time of day, not the numbers 23 and 50 ("T" before it in an ISO timestamp).
_CLOCK_24_RE = re.compile(r"(?<![\d.,:])(?P<h>[01]?\d|2[0-3]):(?P<m>[0-5]\d)(?::[0-5]\d(?:\.\d+)?)?(?![\d:]|\.\d)")
_PERCENT = {"%", "percent", "per cent", "pct", "phan tram"}
# "thang" and "nam" mean other things too, so they are months and years only with their accents.
_VI_PERIODS = {"thang": ("tháng", "month"), "nam": ("năm", "year")}
_CURRENCY = {"d", "vnd", "dong", "usd", "eur", "gbp", "dollar", "euro"}
_HAS_CENTS = {"$", "€", "£", "usd", "eur", "gbp", "dollar", "euro"}  # code often keeps these in cents

_UNITS_EN = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
             "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen",
             "nineteen"]
_TENS_EN = ["twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]
_WORD_VALUE = {w: i for i, w in enumerate(_UNITS_EN)}
_WORD_VALUE.update({w: 20 + 10 * i for i, w in enumerate(_TENS_EN)})
_WORD_NUM_RE = re.compile(
    r"(?<![\w-])(?P<w>(?:" + "|".join(_TENS_EN) + r")(?:[- ](?:" + "|".join(_UNITS_EN[1:10]) + r"))?"
    r"|" + "|".join(_UNITS_EN) + r")(?![\w-])"
    r"(?:\s(?P<u>[a-z]+))?"
)
# "no one", "one of", "the one": a pronoun, not a count.
_PRONOUN_BEFORE_RE = re.compile(r"\b(?:no|any|every|each|the|this|that|which|some)\s+$")
_PRONOUN_AFTER_RE = re.compile(r"\s+(?:of|another|by)\b")

_NUM_RE = re.compile(
    r"(?<![\w.,])"
    r"(?P<n>\d{1,3}(?P<sep>[.,])\d{3}(?:(?P=sep)\d{3})*(?P<dec>(?!(?P=sep))[.,]\d+)?(?!\d)(?![.,]\d)"
    r"|\d+(?:[.,]\d+)?)"
    r"(?:\s?(?P<u>%|(?:per ?cent|phan tram)(?![a-z])|[a-z]+))?"
)


MAX_NUMBER = 1e18  # longer digit strings are hashes and keys; 1e999 is infinity


@dataclass(frozen=True)
class Num:
    """A number as an acceptance criterion means it, plus the forms code may use.

    ``alts`` holds ``(value, factor)`` pairs where ``value == self.value * factor``:
    30% -> (30, 1), (0.3, 0.01); 30 minutes -> (30, 1), (1800, 60), (1800000, 60000).
    """

    raw: str  # the digits as written: "500.000", "1,5", "30"
    value: float
    unit: str
    alts: Tuple[Tuple[float, float], ...]
    scale: float = 1.0  # value / written number: 1000 for "500k"
    suffix: str = ""  # "k", "%", "tr"... kept when suggesting a replacement

    @property
    def text(self) -> str:
        return self.raw + self.suffix

    def written(self, value: float) -> str:
        """``value`` written the way this number was: 500k -> 300k, 500.000 -> 300.000."""
        if self.unit == "clock":
            return f"{int(value)}:{round(value % 1 * 60):02d}"
        text = format_like(self.raw, value / self.scale)
        if self.scale != 1 and re.fullmatch(r"\d+[.,]\d{1,2}", self.raw):
            text = re.sub(r"[.,]0+$", "", text)  # 1.5k -> 1k, not 1.0k
        return text + self.suffix

    @property
    def weak(self) -> bool:
        """Small numbers (0, 1, 3...) show up everywhere; trust them less."""
        return abs(self.value) < 10

    @property
    def kind(self) -> str:
        return "%" if self.unit == "%" else "time" if self.unit in _TIME else "size" if self.unit in _SIZE else ""

    @property
    def quantity(self) -> float:
        """The value in a common unit, so that 1 hour equals 60 minutes and 1 GB 1024 MB."""
        return self.value * _TIME.get(self.unit, _SIZE.get(self.unit, 1))

    def same_as(self, other: "Num") -> bool:
        if self.kind == other.kind:
            return close(self.quantity, other.quantity)
        # "30 minutes" reworded as "30" is probably the same; "30%" and "30" are not.
        return "%" not in (self.kind, other.kind) and close(self.value, other.value)

    def convert(self, factor: float, new: "Num") -> Optional[float]:
        """What a literal written as ``self.value * factor`` becomes when the rule says ``new``.

        1800 (30 minutes in seconds) becomes 3600 for "1 hour", not 60.
        """
        if self.kind != new.kind:
            return None
        if self.kind not in ("time", "size") or not self.quantity:
            return new.value * factor
        value = self.value * factor * new.quantity / self.quantity
        return value if is_int(value) or self.unit == new.unit else None

    @property
    def label(self) -> str:
        # Digits written without grouping stay that way: a year is 2026, not 2,026.
        text = self.raw if self.scale == 1 and self.raw.isdigit() else format_num(self.value)
        if self.unit == "%":
            return text + "%"
        if self.unit in _TIME:
            return f"{text} {self.unit}"
        if self.unit in _SIZE:
            return f"{text} {self.unit if self.unit == 'byte' else self.unit.upper()}"
        if self.unit == "clock":
            return f"{int(self.value)}:{round(self.value % 1 * 60):02d}"
        return text


def _unit_key(unit: str) -> str:
    if not unit:
        return ""
    if unit in _PERCENT:
        return "%"
    candidates = [unit]
    if unit.endswith("s") and len(unit) > 2:
        candidates.append(unit[:-1])
    for cand in candidates:
        if cand in _SCALE or cand in _TIME or cand in _CURRENCY or cand in _SIZE:
            return cand
    return ""


def _make_num(raw: str, base: float, unit: str, suffix: str = "", cents: bool = False) -> Num:
    alts: Dict[float, Tuple[float, float]] = {}

    def add(value: float, factor: float) -> None:
        alts.setdefault(round(value, 9), (value, factor))

    scale = 1.0
    if unit == "%":
        value = base
        add(base, 1.0)
        add(base / 100, 0.01)
    elif unit in _SCALE:
        scale = _SCALE[unit]
        value = base * scale
        add(value, 1.0)
        add(base, 1 / scale)
    elif unit in _SIZE:
        size = _SIZE[unit]
        value = base
        add(base, 1.0)
        add(base * size, size)  # bytes, counted in 1024s
        decimal = 1000 ** round(math.log(size, 1024)) if size > 1 else 1
        add(base * decimal, decimal)  # bytes, counted in 1000s
        if size >= 1024 ** 2:
            add(base * 1024, 1024.0)  # 5 MB as 5120 KB
    elif unit in _TIME:
        secs = _TIME[unit]
        value = base
        add(base, 1.0)
        add(base * secs, secs)
        add(base * secs * 1000, secs * 1000)
        for step in _TIME_STEPS:
            if secs > step:
                add(base * secs / step, secs / step)
    else:
        value = base
        add(base, 1.0)
        unit = ""
    if cents:  # $50 is often 5000 in code
        add(value * 100, 100.0)
    return Num(raw=raw, value=value, unit=unit, alts=tuple(alts.values()), scale=scale,
               suffix=suffix if (unit == "%" or unit in _SCALE) else "")


_TIME_WORDS = {0.001: ("ms", "millisecond"), 1: ("sec", "second"), 60: ("min", "minute"), 3600: ("hr", "hour"),
               86400: ("day",), 604800: ("week",)}
_SIZE_WORDS = {1: ("byte",), 1024: ("kb", "kib"), 1024 ** 2: ("mb", "mib"), 1024 ** 3: ("gb", "gib")}
UNIT_WORDS = {w for words in (*_TIME_WORDS.values(), *_SIZE_WORDS.values()) for w in words}


def counted_in(num: "Num", factor: float) -> Tuple[str, ...]:
    """The unit a literal equal to ``num.value * factor`` is counted in: 2 weeks as 14 is in days."""
    if num.unit in _TIME:
        secs = _TIME[num.unit] / factor
        return next((words for s, words in _TIME_WORDS.items() if close(s, secs)), ())
    if num.unit in _SIZE:
        size = _SIZE[num.unit] / factor
        return next((words for s, words in _SIZE_WORDS.items() if abs(size / s - 1) < 0.05), ())
    return ()


def _clock_numbers(folded: str) -> Iterator[Tuple[int, int, Num]]:
    """6 pm is 18:00: code writes it as time(18, 0), "18:00" or 18 * 60 minutes."""
    if not _DIGIT_RE.search(folded):
        return
    found = [(m, int(m.group("h")) % 12 + (12 if m.group("ap").startswith("p") else 0)) for m in _CLOCK_RE.finditer(folded)]
    found += [(m, int(m.group("h"))) for m in _CLOCK_24_RE.finditer(folded)]
    for m, hour in found:
        minute = int(m.group("m") or 0)
        value = hour + minute / 60
        alts = ((value, 1.0), (hour * 60 + minute, 60.0), ((hour * 60 + minute) * 60, 3600.0))
        yield m.start(), m.end(), Num(raw=f"{hour}:{minute:02d}", value=value, unit="clock", alts=alts)


def _find_numbers(folded: str, text: str = "") -> Iterator[Tuple[int, int, Num]]:
    """(start, end, number) including the unit when it is one we know, in order."""
    found = sorted([*_clock_numbers(folded), *_digit_numbers(folded, text), *_word_numbers(folded, text)],
                   key=lambda x: x[0])
    last = -1
    for start, end, num in found:
        if start >= last:
            yield start, end, num
            last = end


def _cents(folded: str, start: int, unit: str) -> bool:
    return unit in _HAS_CENTS or folded[max(0, start - 1):start] in _HAS_CENTS


def _word_numbers(folded: str, text: str) -> Iterator[Tuple[int, int, Num]]:
    """English number words: 'eight characters', 'two weeks', 'twenty-five dollars'."""
    if not text or len(text) != len(folded):
        return
    for m in _WORD_NUM_RE.finditer(folded):
        s, e = m.span("w")
        if text[s:e].lower() != folded[s:e]:
            continue  # the folded form of another word, such as Vietnamese "tên"
        if m.group("w") == "one" and (_PRONOUN_BEFORE_RE.search(folded[max(0, s - 12):s])
                                      or _PRONOUN_AFTER_RE.match(folded, e)):
            continue
        parts = re.split(r"[- ]", m.group("w"))
        base = float(sum(_WORD_VALUE[p] for p in parts))
        word = m.group("u") or ""
        unit = _unit_key(word)
        if unit in ("m", "s", "h", "d", "k", "tr", "ty", "bn", "mil"):
            unit = ""  # only spelled-out units after a spelled-out number
        end = m.end() if unit else e
        yield s, end, _make_num(format_num(base), base, unit, folded[e:end], _cents(folded, s, unit))


def _digit_numbers(folded: str, text: str = "") -> Iterator[Tuple[int, int, Num]]:
    if not _DIGIT_RE.search(folded):
        return
    for m in _NUM_RE.finditer(folded):
        n, sep, dec = m.group("n"), m.group("sep"), m.group("dec")
        if dec:
            base = float(n[:-len(dec)].replace(sep, "") + "." + dec[1:])  # 1,500.50 or 1.500,50
        elif sep and (n.count(sep) > 1 or not n.startswith("0" + sep)):
            base = float(n.replace(sep, ""))  # thousands grouping
        else:
            base = float(n.replace(",", "."))
        if base > MAX_NUMBER:
            continue
        word = m.group("u") or ""
        unit = _unit_key(word)
        if unit == "m" and m.start("u") > m.end("n"):
            unit = ""  # "5m" is five million, "100 m" is a distance
        if word in _VI_PERIODS and len(text) == len(folded):
            accented, period = _VI_PERIODS[word]
            # "5 tháng 12" is a date, not five months.
            if text[m.start("u"):m.end("u")].lower() == accented and not re.match(r"\s*\d", folded[m.end("u"):]):
                unit = period
        end = m.end() if unit else m.end("n")
        yield m.start(), end, _make_num(n, base, unit, folded[m.end("n"):end], _cents(folded, m.start(), unit))


def parse_numbers(text: str) -> List[Num]:
    """Numbers in prose: '$1,500.00', '500k', '2 million', '30%', 'two weeks', '500.000đ'."""
    return [n for _, _, n in _find_numbers(fold(text), text)]


def without_numbers(text: str) -> str:
    """The sentence with every number (and unit) replaced by '#'."""
    folded = fold(text)
    out, last = [], 0
    for start, end, _ in _find_numbers(folded, text):
        out.append(folded[last:start] + "#")
        last = end
    return " ".join(("".join(out) + folded[last:]).split())


def close(a: float, b: float) -> bool:
    return abs(a - b) <= 1e-9 * max(1.0, abs(a), abs(b))


def is_int(value: float) -> bool:
    return abs(value - round(value)) < 1e-9


def format_num(value: float) -> str:
    if is_int(value):
        return f"{int(round(value)):,}"
    return f"{value:.10g}"


def format_like(raw: str, value: float) -> str:
    """Write ``value`` the way ``raw`` was written: 500_000 -> 300_000, 500.000 -> 300.000,
    5 * 1024 * 1024 -> 10 * 1024 * 1024."""
    if "*" in raw:
        first, *others = [p.strip() for p in raw.split("*")]
        rest = math.prod(float(p.replace("_", "")) for p in others)
        if rest and is_int(value / rest):
            return " * ".join([format_like(first, value / rest), *others])
        raw = first
    both = re.search(r"\d([.,_])\d{3}(?!\1)[.,](\d+)$", raw)
    if both:  # 1,500.50, 1.500,50 or 1_500.50
        text = f"{value:,.{len(both.group(2))}f}"
        if both.group(1) == "_":
            return text.replace(",", "_")
        return text if both.group(1) == "," else text.translate(str.maketrans(",.", ".,"))
    fixed = re.fullmatch(r"-?\d+([.,])(\d{1,2})", raw)
    if fixed and is_int(value * 10 ** len(fixed.group(2))):  # 9.99 -> 7.50, 50.00 -> 35.00
        text = f"{value:.{len(fixed.group(2))}f}"
        return text.replace(".", ",") if fixed.group(1) == "," else text
    if is_int(value):
        iv = int(round(value))
        digits = str(abs(iv))
        for sep in ("_", ",", ".", " "):
            if re.search(r"\d" + re.escape(sep) + r"\d{3}(?!\d)", raw):
                digits = f"{abs(iv):,}".replace(",", sep)
                break
        else:
            if re.fullmatch(r"\d+\.0+", raw):
                digits += ".0"
        return ("-" if iv < 0 else "") + digits
    text = f"{value:.10g}"
    if "," in raw and "." not in raw:
        text = text.replace(".", ",")
    return text


# --------------------------------------------------------------------------
# Quoted strings
# --------------------------------------------------------------------------

_AC_STR_RE = re.compile(
    r'"([^"\n]{1,120})"'
    r"|“([^”\n]{1,120})”"
    r"|‘([^’\n]{1,120})’"
    r"|`([^`\n]{1,120})`"
    r"|(?<!\w)'([^'\n]{1,120})'(?!\w)"
)


def quoted_strings(text: str) -> List[str]:
    out: List[str] = []
    for m in _AC_STR_RE.finditer(text):
        value = next(g for g in m.groups() if g is not None).strip()
        if value and value not in out:
            out.append(value)
    return out


def contains_phrase(text: str, phrase: str) -> bool:
    """``phrase`` as whole words: 'OK' is in 'status: OK' but not in 'BOOKED'."""
    left = r"(?<!\w)" if phrase[:1].isalnum() else ""
    right = r"(?!\w)" if phrase[-1:].isalnum() else ""
    return bool(phrase) and re.search(left + re.escape(phrase) + right, text) is not None


# --------------------------------------------------------------------------
# Words that flip or shift the meaning of a rule
# --------------------------------------------------------------------------

_COMPARISONS = {
    "at least": ("at least", "or more", "and above", "and up", "minimum", "min", "from", "starting at",
                 "it nhat", "toi thieu", "tro len", "tu"),
    "more than": ("more than", "greater than", "over", "above", "exceeds", "exceed", "exceeding", "tren", "hon", "vuot"),
    "at most": ("at most", "no more than", "not more than", "up to", "or less", "or fewer", "maximum", "max", "within",
                "toi da", "khong qua", "nhieu nhat", "tro xuong", "trong vong"),
    "less than": ("less than", "fewer than", "below", "under", "duoi", "it hon"),
    "before": ("before", "truoc"),
    "after": ("after", "sau"),
}
_COMPARISON_OF = {phrase: name for name, phrases in _COMPARISONS.items() for phrase in phrases}
_COMPARISON_RE = re.compile(
    r"(?<!\w)(" + "|".join(sorted(map(re.escape, _COMPARISON_OF), key=len, reverse=True)) + r")(?!\w)")
_NEGATION_RE = re.compile(
    r"(?<!\w)(?:not|no|never|cannot|without|neither|nor|unless|except|only|\w+n['’]t|khong|chua|ngoai tru"
    r"|chi(?! (?:phi|tiet|nhanh|tieu)(?![a-z])))(?!\w)")  # "chi tiet" is "details", not "only"


def comparisons(text: str) -> List[str]:
    """Comparisons in order, by meaning: 'from 5' and 'at least 5' both give 'at least'."""
    return [_COMPARISON_OF[m] for m in _COMPARISON_RE.findall(without_numbers(text))]  # drops "10 min"


def negations(text: str) -> int:
    """How many words limit or negate the sentence ('no more than' is a comparison)."""
    return len(_NEGATION_RE.findall(_COMPARISON_RE.sub(" ", fold(text))))


# --------------------------------------------------------------------------
# Literals in code
# --------------------------------------------------------------------------

CODE_STR_RE = re.compile(r'"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\'|`(?:\\.|[^`\\\n])*`')
# Type suffixes: 50L, 1.5f, 50n, 10UL, and Rust's 50u32, 5_000_i64, 2.5f32.
CODE_SUFFIX = r"(?:_?(?:[iu](?:8|16|32|64|128|size)|f32|f64)|[lLfFdDmMn]|[uU][lL]{0,2})?"
_CODE_NUM_RE = re.compile(r"(?<![\w.$])(\d(?:[\d_]*\d)?(?:\.\d+)?(?:[eE][+-]?\d+)?)" + CODE_SUFFIX + r"(?!\w)")


_CODE_PRODUCT_RE = re.compile(r"(?<![\w.$*])\d[\d_]*(?:\.\d+)?(?:\s*\*\s*\d[\d_]*(?:\.\d+)?)+(?![\w.]|\s*[*/])")
# Strings and comments, whichever starts first: "http://x" is a string, // don't is a comment.
_CODE_OR_COMMENT = {
    "//": re.compile(CODE_STR_RE.pattern + r"|(?<!\\)(?://.*|/\*.*?(?:\*/|$))"),  # not in /a\/*/
    "#": re.compile(CODE_STR_RE.pattern + r"|#.*"),
}


def code_literals(line: str, comment: str) -> Tuple[List[Tuple[str, float]], List[str]]:
    """Numeric and string literals on one line of code, ignoring comments. ``comment`` is what
    starts one in this language ("//" or "#"), or empty for test data."""
    strings: List[str] = []

    def keep(m: "re.Match[str]") -> str:
        text = m.group(0)
        if text[0] not in "\"'`":
            return text if "@testWith" in text else " "  # a comment, or PHPUnit's test data in one
        strings.append(text[1:-1])
        return '""'

    rest = line
    if '"' in line or "'" in line or "`" in line or "#" in line or "/" in line:  # else nothing to take out
        rest = _CODE_OR_COMMENT.get(comment, CODE_STR_RE).sub(keep, line)
    nums: List[Tuple[str, float]] = []
    if not _DIGIT_RE.search(rest):
        return nums, strings
    for m in _CODE_PRODUCT_RE.finditer(rest):  # 30 * 60, 5 * 1024 * 1024
        try:
            value = math.prod(float(p.replace("_", "")) for p in m.group(0).split("*"))
        except ValueError:
            continue
        if value <= MAX_NUMBER:
            nums.append((re.sub(r"\s*\*\s*", " * ", m.group(0)), value))
    for m in _CODE_NUM_RE.finditer(rest):
        raw = m.group(1)
        try:
            value = float(raw.replace("_", ""))
        except ValueError:
            continue
        if value <= MAX_NUMBER:
            nums.append((raw, value))
    return nums, strings
