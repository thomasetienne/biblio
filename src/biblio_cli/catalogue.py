"""Identifiants bibliographiques et données publiques d’Anna’s Archive."""

import os
import re

import httpx
from anna.client import Client, DEFAULT_BASE_URL, DEFAULT_USER_AGENT
from anna.parsing import Book
from bs4 import BeautifulSoup

MD5 = re.compile(r"[0-9a-f]{32}", re.IGNORECASE | re.ASCII)
ISBN_TAB = re.compile(r"ISBN-(?:10|13)\s+([0-9Xx -]+)")


def catalogue_client() -> Client:
    return Client(
        base_url=os.environ.get("ANNA_BASE_URL") or DEFAULT_BASE_URL,
        user_agent=os.environ.get("ANNA_USER_AGENT") or DEFAULT_USER_AGENT,
        timeout=20,
    )


def find_books(
    client: Client, query: str, *, lang: str | None = None, ext: str | None = None,
    sort: str = "", limit: int = 10,
) -> list[Book]:
    books = client.search(query, lang=lang, ext=ext, sort=sort, page=1)
    formats = {part.strip().lower() for part in ext.split(",")} if ext else set()
    return [book for book in books if MD5.fullmatch(book.md5) and (not formats or book.format in formats)][:limit]


def book_details(book: Book) -> dict[str, str]:
    return {
        "title": book.title,
        "author": book.author,
        "language": book.language,
        "format": book.format,
        "size": book.size,
        "md5": book.md5,
    }


def canonical_isbn(value: str) -> str | None:
    """Ramène un ISBN valide à son ISBN-13 équivalent."""
    value = re.sub(r"[\s-]", "", value).upper()
    if re.fullmatch(r"[0-9]{9}[0-9X]", value):
        digits = [10 if digit == "X" else int(digit) for digit in value]
        if sum((10 - index) * digit for index, digit in enumerate(digits)) % 11:
            return None
        prefix = "978" + value[:9]
        total = sum((1, 3)[index % 2] * int(digit) for index, digit in enumerate(prefix))
        return prefix + str(-total % 10)
    if re.fullmatch(r"97[89][0-9]{10}", value):
        total = sum((1, 3)[index % 2] * int(digit) for index, digit in enumerate(value))
        if total % 10 == 0:
            return value
    return None


def record_page(client: Client, md5: str) -> httpx.Response:
    path = f"/md5/{md5}"
    response = client.page(path)
    if response.url.path.rstrip("/") != path:
        raise RuntimeError(f"La fiche Anna’s Archive demandée est introuvable ({md5}).")
    return response


def record_isbns(html: str) -> set[str]:
    """Lit les identifiants de la fiche en excluant les références de la description."""
    soup = BeautifulSoup(html, "html.parser")
    identifiers = set()
    for tab in soup.select(".js-md5-codes-tabs-tab"):
        match = ISBN_TAB.fullmatch(tab.get_text(" ", strip=True))
        if match and (isbn := canonical_isbn(match[1])):
            identifiers.add(isbn)
    return identifiers
