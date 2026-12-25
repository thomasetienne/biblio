import re
from dataclasses import dataclass, field
from html import unescape

from ._vendor.folio import safe


def canonical_isbn(value: str) -> str | None:
    """Ramène un ISBN valide à son ISBN-13 équivalent."""
    value = re.sub(r"[\s-]", "", value).upper()
    if re.fullmatch(r"[0-9]{9}[0-9X]", value):
        digits = [10 if digit == "X" else int(digit) for digit in value]
        if sum((10 - index) * digit for index, digit in enumerate(digits)) % 11:
            return None
        prefix = "978" + value[:9]
        total = sum(
            (1, 3)[index % 2] * int(digit) for index, digit in enumerate(prefix)
        )
        return prefix + str(-total % 10)
    if re.fullmatch(r"97[89][0-9]{10}", value):
        total = sum((1, 3)[index % 2] * int(digit) for index, digit in enumerate(value))
        if total % 10 == 0:
            return value
    return None


MD5 = re.compile(r"[0-9a-fA-F]{32}")


def digest(value: str) -> str:
    if not MD5.fullmatch(value):
        raise ValueError("MD5 attendu sur 32 caractères hexadécimaux")
    return value.lower()


@dataclass
class Book:
    md5: str
    title: str = ""
    authors: list[str] = field(default_factory=list)
    year: str = ""
    language: str = ""
    format: str = ""
    size: str = ""
    source: str = ""
    download_urls: list[str] = field(default_factory=list)
    torrent_hash: str | None = None
    references: list[str] = field(default_factory=list)
    added: str = ""

    def __post_init__(self):
        self.md5 = digest(self.md5)
        for key in ("title", "language", "format", "year", "size", "added"):
            setattr(self, key, safe(unescape(str(getattr(self, key) or ""))).strip())
        self.format = self.format.lower()
        if isinstance(self.authors, str):
            self.authors = [self.authors]
        self.authors = [safe(unescape(str(a))) for a in self.authors if a]


def merge(books):
    unique = {}
    for book in books:
        if book.md5 not in unique:
            unique[book.md5] = book
            continue
        first = unique[book.md5]
        for key in (
            "title",
            "authors",
            "year",
            "language",
            "format",
            "size",
            "torrent_hash",
            "added",
        ):
            if not getattr(first, key):
                setattr(first, key, getattr(book, key))
        for key in ("download_urls", "references"):
            items = getattr(first, key)
            items.extend(item for item in getattr(book, key) if item not in items)
        sources = first.source.split(",") + book.source.split(",")
        first.source = ",".join(dict.fromkeys(filter(None, sources)))
    return list(unique.values())
