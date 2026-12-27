"""Text helpers shared by the AC parser and the test scanner.

Everything here is language-agnostic on purpose: numbers and quoted strings
mean the same thing whether the acceptance criteria are written in English or
Vietnamese, and a small glossary bridges the most common domain words.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Dict, List, Optional, Set, Tuple


def fold(text: str) -> str:
    """Lower-case and strip diacritics: 'Đơn hàng' -> 'don hang'."""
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
"""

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
        extra = [v for k, rx, v in self._entries if k in folded and rx.search(folded)]
        return folded + (" " + " ".join(extra) if extra else "")

    def keywords(self, text: str) -> Set[str]:
        folded = self.expand(fold(split_camel(text)))
        out: Set[str] = set()
        for word in _WORD_RE.findall(folded):
            if len(word) < 2 or word in STOPWORDS:
                continue
            word = stem(word)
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
}
_TIME = {
    "ms": 0.001, "millisecond": 0.001,
    "s": 1, "sec": 1, "second": 1, "giay": 1,
    "min": 60, "minute": 60, "phut": 60,
    "h": 3600, "hr": 3600, "hour": 3600, "gio": 3600,
    "day": 86400, "ngay": 86400,
    "week": 604800, "tuan": 604800,
}
_CURRENCY = {"d", "vnd", "dong", "usd", "eur", "dollar"}

_NUM_RE = re.compile(
    r"(?<![\w.,])"
    r"(?P<n>\d{1,3}(?P<sep>[.,])\d{3}(?:(?P=sep)\d{3})*(?!\d)(?![.,]\d)"
    r"|\d+(?:[.,]\d+)?)"
    r"(?:\s?(?P<u>%|[a-z]+))?"
)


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
        return format_like(self.raw, value / self.scale) + self.suffix

    @property
    def weak(self) -> bool:
        """Small numbers (0, 1, 3...) show up everywhere; trust them less."""
        return abs(self.value) < 10

    @property
    def label(self) -> str:
        text = format_num(self.value)
        if self.unit == "%":
            return text + "%"
        if self.unit in _TIME:
            return f"{text} {self.unit}"
        return text


def _unit_key(unit: str) -> str:
    if not unit:
        return ""
    if unit == "%":
        return unit
    candidates = [unit]
    if unit.endswith("s") and len(unit) > 2:
        candidates.append(unit[:-1])
    for cand in candidates:
        if cand in _SCALE or cand in _TIME or cand in _CURRENCY:
            return cand
    return ""


def _make_num(raw: str, base: float, unit: str, suffix: str = "") -> Num:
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
    elif unit in _TIME:
        secs = _TIME[unit]
        value = base
        add(base, 1.0)
        add(base * secs, secs)
        add(base * secs * 1000, secs * 1000)
    else:
        value = base
        add(base, 1.0)
        unit = ""
    return Num(raw=raw, value=value, unit=unit, alts=tuple(alts.values()), scale=scale,
               suffix=suffix if (unit == "%" or unit in _SCALE) else "")


def parse_numbers(text: str) -> List[Num]:
    """Numbers in prose: '500.000đ', '500,000', '500k', '2 triệu', '30%', '30 phút'."""
    out: List[Num] = []
    for m in _NUM_RE.finditer(fold(text)):
        n, sep = m.group("n"), m.group("sep")
        if sep and not n.startswith("0" + sep):
            base = float(n.replace(sep, ""))  # thousands grouping
        else:
            base = float(n.replace(",", "."))
        unit = _unit_key(m.group("u") or "")
        out.append(_make_num(n, base, unit, m.group("u") or ""))
    return out


def close(a: float, b: float) -> bool:
    return abs(a - b) <= 1e-9 * max(1.0, abs(a), abs(b))


def is_int(value: float) -> bool:
    return abs(value - round(value)) < 1e-9


def format_num(value: float) -> str:
    if is_int(value):
        return f"{int(round(value)):,}"
    return f"{value:.10g}"


def format_like(raw: str, value: float) -> str:
    """Write ``value`` the way ``raw`` was written: 500_000 -> 300_000, 500.000 -> 300.000."""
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


# --------------------------------------------------------------------------
# Literals in code
# --------------------------------------------------------------------------

CODE_STR_RE = re.compile(r'"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\'|`(?:\\.|[^`\\\n])*`')
_CODE_NUM_RE = re.compile(
    r"(?<![\w.$])(\d[\d_]*(?:\.\d+)?(?:[eE][+-]?\d+)?)(?:[lLfFdDmMn]|[uU][lL]{0,2})?(?!\w)"
)


def code_literals(line: str, comment: str) -> Tuple[List[Tuple[str, float]], List[str]]:
    """Numeric and string literals on one line of code, ignoring the trailing comment."""
    strings: List[str] = []

    def keep(m: "re.Match[str]") -> str:
        strings.append(m.group(0)[1:-1])
        return '""'

    rest = CODE_STR_RE.sub(keep, line)
    if comment:
        idx = rest.find(comment)
        if idx >= 0:
            rest = rest[:idx]
    nums: List[Tuple[str, float]] = []
    for m in _CODE_NUM_RE.finditer(rest):
        raw = m.group(1)
        try:
            nums.append((raw, float(raw.replace("_", ""))))
        except ValueError:
            continue
    return nums, strings
