import re
from dataclasses import dataclass
from datetime import date

QUALIFIERS = {
    "about": ("circa", "abt", "ca.", "c.", "about", "~"),
    "before": ("antes de", "before", "bef", "<"),
    "after": ("depois de", "after", "aft", ">"),
}
_PREFIXES = sorted(
    ((prefix, qual) for qual, prefixes in QUALIFIERS.items() for prefix in prefixes),
    key=lambda item: -len(item[0]),
)
_BETWEEN = re.compile(r"^(?:entre|between|bet)\s+(.+?)\s+(?:e|and)\s+(.+)$")
_DMY = re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{4})$")
_MY = re.compile(r"^(\d{1,2})/(\d{4})$")
_ISO = re.compile(r"^(\d{4})-(\d{1,2})(?:-(\d{1,2}))?$")
_Y = re.compile(r"^(\d{4})$")

_WORDS = {
    "pt": {"about": "c. ", "before": "antes de ", "after": "depois de ", "between": ("entre ", " e ")},
    "en": {"about": "c. ", "before": "before ", "after": "after ", "between": ("between ", " and ")},
}


@dataclass(frozen=True)
class FlexDate:
    qual: str | None
    d1: str
    d2: str | None = None

    @property
    def sort_key(self) -> int:
        return _key(self.d1)


def _validate(year: int, month: int | None = None, day: int | None = None) -> str:
    if not 1 <= year <= 9999:
        raise ValueError("year")
    if month is None:
        return f"{year:04d}"
    if not 1 <= month <= 12:
        raise ValueError("month")
    if day is None:
        return f"{year:04d}-{month:02d}"
    date(year, month, day)
    return f"{year:04d}-{month:02d}-{day:02d}"


def make_iso(year: int, month: int | None = None, day: int | None = None) -> str:
    """Data parcial em ISO ('1920', '1920-05', '1920-05-13'); levanta ValueError se for inválida."""
    return _validate(year, month, day)


def sort_key_of(iso: str) -> int:
    return _key(iso)


def _key(iso: str) -> int:
    parts = [int(p) for p in iso.split("-")]
    parts += [1] * (3 - len(parts))
    return parts[0] * 10000 + parts[1] * 100 + parts[2]


def _parse_single(text: str) -> str:
    text = text.strip()
    if m := _DMY.match(text):
        day, month, year = (int(g) for g in m.groups())
        return _validate(year, month, day)
    if m := _MY.match(text):
        return _validate(int(m[2]), int(m[1]))
    if m := _ISO.match(text):
        return _validate(int(m[1]), int(m[2]), int(m[3]) if m[3] else None)
    if m := _Y.match(text):
        return _validate(int(m[1]))
    raise ValueError("format")


def parse_date(text: str | None) -> FlexDate | None:
    """Interpreta uma data parcial/aproximada. Devolve None se vazia; levanta ValueError se inválida."""
    text = " ".join((text or "").lower().split())
    if not text:
        return None
    if m := _BETWEEN.match(text):
        first, second = _parse_single(m[1]), _parse_single(m[2])
        if _key(first) > _key(second):
            raise ValueError("order")
        return FlexDate("between", first, second)
    for prefix, qual in _PREFIXES:
        if text.startswith(prefix):
            return FlexDate(qual, _parse_single(text[len(prefix):]))
    return FlexDate(None, _parse_single(text))


def format_part(iso: str) -> str:
    return "/".join(reversed(iso.split("-")))


def format_date(qual: str | None, d1: str | None, d2: str | None = None, lang: str = "pt") -> str:
    if not d1:
        return ""
    words = _WORDS.get(lang, _WORDS["pt"])
    if qual == "between" and d2:
        start, middle = words["between"]
        return f"{start}{format_part(d1)}{middle}{format_part(d2)}"
    return words.get(qual, "") + format_part(d1) if qual in ("about", "before", "after") else format_part(d1)


def input_text(qual: str | None, d1: str | None, d2: str | None = None) -> str:
    """Texto que reproduz o valor no campo de edição (sintaxe em português, aceite pelo parser)."""
    return format_date(qual, d1, d2, "pt")
