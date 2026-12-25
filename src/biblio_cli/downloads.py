import asyncio
import hashlib
import re
from pathlib import Path
from tempfile import NamedTemporaryFile

import httpx

from ._vendor.folio import publish_download, safe_name
from .catalogue import digest
from .client import ERRORS
from .sources import Unavailable

DOWNLOADS = Path.home() / "Downloads"


async def transfer(client, url, book, directory):
    checksum = hashlib.md5()
    with NamedTemporaryFile(dir=directory, suffix=".part", delete=False) as tmp:
        path = Path(tmp.name)
        try:
            async with client.stream("GET", url) as response:
                response.raise_for_status()
                async for chunk in response.aiter_bytes(128 * 1024):
                    checksum.update(chunk)
                    tmp.write(chunk)
            tmp.close()
            if checksum.hexdigest() != book.md5:
                raise Unavailable("MD5 différent")
            extension = (
                book.format if re.fullmatch(r"[a-z0-9]{1,12}", book.format) else ""
            )
            name = safe_name(book.title or book.md5, book.md5)
            if extension and not name.lower().endswith("." + extension):
                name += "." + extension
            return Path(publish_download(path, directory, name, book.md5))
        finally:
            path.unlink(missing_ok=True)


async def download(biblio, md5, directory):
    directory = Path(directory or DOWNLOADS).expanduser().resolve()
    directory.mkdir(parents=True, exist_ok=True)
    book = biblio.storage.lookup(md5)
    errors = []
    async for url in biblio.candidates(book):
        try:
            return await transfer(biblio.client, url, book, directory)
        except (httpx.HTTPError, Unavailable) as exc:
            errors.append(f"{httpx.URL(url).host} {type(exc).__name__}")
    raise Unavailable(f"{md5} : aucun téléchargement vérifié. " + " | ".join(errors))


async def batch(biblio, ids, directory, resume):
    directory = str(Path(directory or DOWNLOADS).expanduser().resolve())
    store = biblio.storage
    ids = list(dict.fromkeys(digest(md5) for md5 in ids))
    store.enqueue(ids, directory)
    if resume:
        ids = store.pending(directory)
    queue = iter(ids)
    results = {}

    async def worker():
        for md5 in queue:
            row = store.db.execute(
                "SELECT status,detail FROM jobs WHERE md5=? AND directory=?",
                (md5, directory),
            ).fetchone()
            if row[0] == "done" and Path(row[1]).is_file():
                results[md5] = row[1]
                continue
            store.update(md5, directory, "pending", "")
            try:
                path = await download(biblio, md5, directory)
            except ERRORS as exc:
                store.update(md5, directory, "failed", str(exc))
                results[md5] = None
                continue
            store.update(md5, directory, "done", str(path))
            results[md5] = str(path)

    await asyncio.gather(*(worker() for _ in range(biblio.config["workers"])))
    return results


async def dump(client, base, directory):
    """Récupère les volumes du dernier dump sans charger les archives en mémoire."""
    from urllib.parse import urljoin

    from bs4 import BeautifulSoup

    response = await client.get(base)
    response.raise_for_status()
    parts = {}
    for link in BeautifulSoup(response.text, "html.parser").select("a[href]"):
        name = link["href"]
        match = re.fullmatch(
            r"libgen_new_libgen-(\d{4}-\d\d-\d\d)\.part(\d+)\.rar", name
        )
        if match:
            parts.setdefault(match[1], {})[int(match[2])] = name
    if not parts:
        raise Unavailable("aucun dump LibGen trouvé")
    latest = parts[max(parts)]
    if set(latest) != set(range(1, len(latest) + 1)):
        raise Unavailable("volumes manquants dans le dump LibGen")
    directory = Path(directory).expanduser()
    directory.mkdir(parents=True, exist_ok=True)
    for number in sorted(latest):
        name = latest[number]
        path = directory / name
        partial = directory / (name + ".part")
        if path.exists():
            continue
        offset = partial.stat().st_size if partial.exists() else 0
        headers = {"Range": f"bytes={offset}-"} if offset else {}
        async with client.stream(
            "GET", urljoin(base, name), headers=headers
        ) as response:
            response.raise_for_status()
            if response.status_code == 206:
                content_range = response.headers["Content-Range"]
                if not content_range.startswith(f"bytes {offset}-"):
                    raise Unavailable("plage de reprise incorrecte")
                size = int(content_range.split("/")[-1])
            else:
                offset = 0
                size = int(response.headers["Content-Length"])
            with partial.open("ab" if offset else "wb") as stream:
                async for chunk in response.aiter_bytes(1024 * 1024):
                    stream.write(chunk)
            if partial.stat().st_size != size:
                raise Unavailable(f"volume incomplet {name}")
            partial.rename(path)
    return directory / latest[1]
