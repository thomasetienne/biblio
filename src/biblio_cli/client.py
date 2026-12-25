import asyncio
import json
import os
import tomllib
from pathlib import Path

import httpx
import requests

from . import torrents
from .catalogue import digest, merge
from .sources import Unavailable, libgen_links, resolve_z, search_mirror, web_url
from .storage import Storage

SOURCES = ("libgen", "zlibrary", "welib")
ERRORS = (
    Unavailable,
    httpx.HTTPError,
    requests.RequestException,
    OSError,
    ValueError,
    KeyError,
    TypeError,
    ImportError,
)


class Biblio:
    def __init__(self, directory=None, config=None, transport=None):
        root = Path(
            directory or os.getenv("BIBLIO_HOME", "~/.cache/biblio")
        ).expanduser()
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.config = tomllib.loads(
            Path(__file__).with_name("mirrors.toml").read_text()
        )
        user = Path(
            config or os.getenv("BIBLIO_CONFIG", "~/.config/biblio/mirrors.toml")
        ).expanduser()
        if user.exists() or config or os.getenv("BIBLIO_CONFIG"):
            self.config.update(tomllib.loads(user.read_text()))
        for source in SOURCES:
            mirrors = self.config[source]
            if not isinstance(mirrors, list) or not all(
                web_url(url) for url in mirrors
            ):
                raise ValueError(f"miroirs invalides pour {source}")
            self.config[source] = [url.rstrip("/") for url in mirrors]
        if not 1 <= self.config["workers"] <= 64 or self.config["timeout"] <= 0:
            raise ValueError("workers entre 1 et 64 et timeout positif requis")
        self.storage = Storage(root / "biblio.sqlite3")
        self.client = httpx.AsyncClient(
            timeout=self.config["timeout"], follow_redirects=True, transport=transport
        )
        self.errors = {}
        self.health = {}

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        await self.client.aclose()
        self.storage.db.close()

    async def _search(self, source, query, limit, refresh):
        mirrors = self.config[source]
        key = json.dumps([source, mirrors, query, limit])
        if not refresh:
            cached = self.storage.cached(key)
            if cached is not None:
                return cached
        failures = []
        for base in sorted(mirrors, key=lambda url: self.health.get(url) is False):
            try:
                books = await search_mirror(
                    self.client, source, base, query, limit, self.config
                )
            except ERRORS as exc:
                self.health[base] = False
                failures.append(f"{base} {exc}")
                continue
            self.health[base] = True
            self.storage.remember(key, books, self.config["cache_seconds"])
            return books
        if failures:
            self.errors[source] = " | ".join(failures)
        return []

    async def search(self, query, limit=25, *, offline=False, refresh=False):
        query = query.strip()
        if not query or limit < 1:
            raise ValueError("requête non vide et limite positive requises")
        self.errors.clear()
        if offline:
            return self.storage.offline(query, limit)
        groups = await asyncio.gather(
            *(self._search(s, query, limit, refresh) for s in SOURCES)
        )
        books = merge(book for group in groups for book in group)
        for book in books:
            matches = torrents.lookup(self.storage.db, book.md5)
            if matches:
                book.torrent_hash = matches[0]["torrent_hash"]
        for book in books:
            previous = self.storage.lookup(book.md5)
            if previous.source:
                merge([book, previous])
        self.storage.save(books)
        return books

    async def sources(self):
        async def probe(source, base):
            try:
                books = await search_mirror(
                    self.client, source, base, "python", 1, self.config
                )
                status = f"ok ({len(books)})"
                self.health[base] = True
            except ERRORS as exc:
                status = str(exc)
                self.health[base] = False
            return {"source": source, "mirror": base, "status": status}

        return await asyncio.gather(
            *(probe(s, url) for s in SOURCES for url in self.config[s])
        )

    async def candidates(self, book):
        seen = set()
        for base in self.config["libgen"]:
            try:
                urls = await libgen_links(self.client, base, book.md5)
            except ERRORS:
                continue
            for url in urls:
                if url not in seen:
                    seen.add(url)
                    yield url
        for ref in book.references:
            if (
                ref.startswith(("https://", "http://"))
                and "/get.php?" in ref
                and ref not in seen
            ):
                seen.add(ref)
                yield ref
        zrefs = [ref for ref in book.references if ref.partition("/")[0].isdigit()]
        if not zrefs and os.getenv("BIBLIO_Z_EMAIL") and os.getenv("BIBLIO_Z_PASSWORD"):
            matches = await self._search("zlibrary", book.md5, 5, False)
            zrefs = [
                ref
                for match in matches
                if match.md5 == book.md5
                for ref in match.references
            ]
        for ref in zrefs:
            try:
                yield await resolve_z(ref, self.config["timeout"])
            except ERRORS:
                continue
        for url in book.download_urls:
            if url not in seen:
                yield url
        for base in self.config["welib"]:
            url = f"{base}/auto_download/{book.md5}/0/0"
            if url not in book.download_urls:
                yield url

    async def links(self, md5):
        book = self.storage.lookup(digest(md5))
        urls = []
        async for url in self.candidates(book):
            if "/auto_download/" in url and url not in book.download_urls:
                try:
                    async with self.client.stream("GET", url) as response:
                        if (
                            not response.is_success
                            or "text/html" in response.headers.get("content-type", "")
                        ):
                            continue
                except httpx.HTTPError:
                    continue
            urls.append(url)
        if not urls:
            raise Unavailable("Aucun lien disponible")
        return list(dict.fromkeys(urls))

    def import_books(self, path):
        return self.storage.import_books(path)

    def torrent(self, md5):
        return torrents.lookup(self.storage.db, md5)

    async def index_torrents(self, name, limit=None):
        base = self.config["torrents"].get(name)
        if not base:
            raise ValueError(f"collection inconnue {name}")
        return await torrents.collection(
            self.client, self.storage.db, base, name, self.config["workers"], limit
        )

    async def download(self, md5, directory=None):
        from .downloads import download

        return await download(self, digest(md5), directory)

    async def batch(self, ids, directory=None, *, resume=False):
        from .downloads import batch

        return await batch(self, ids, directory, resume)
