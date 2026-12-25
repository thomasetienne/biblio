import asyncio
import hashlib
import re
from pathlib import Path
from urllib.parse import urljoin

import bencode
import httpx
from bs4 import BeautifulSoup

from .catalogue import digest


def index_torrent(db, data, collection, location):
    info = bencode.bdecode(data)["info"]
    raw = bencode.bencode(info)
    if b"4:info" + raw not in data:
        raise ValueError("bloc info non canonique")
    torrent_hash = hashlib.sha1(raw).hexdigest()
    files = info.get("files", [{"path": [info["name"]]}])
    members = []
    for item in files:
        path = "/".join(item["path"])
        match = re.search(
            r"(?<![a-f0-9])([a-f0-9]{32})(?![a-f0-9])", path, re.IGNORECASE
        )
        if match:
            members.append((match[1].lower(), torrent_hash, path))
    with db:
        db.execute(
            "INSERT OR REPLACE INTO torrents VALUES (?,?,?)",
            (torrent_hash, collection, location),
        )
        db.executemany("INSERT OR IGNORE INTO members VALUES (?,?,?)", members)
    return torrent_hash


def lookup(db, md5):
    rows = db.execute(
        """
        SELECT hash, collection, location, path FROM members JOIN torrents USING(hash)
        WHERE md5=? ORDER BY collection,hash
    """,
        (digest(md5),),
    )
    return [
        {
            "torrent_hash": h,
            "collection": c,
            "torrent": url,
            "path": p,
            "magnet": f"magnet:?xt=urn:btih:{h}",
        }
        for h, c, url, p in rows
    ]


async def collection(client, db, base, name, workers, limit=None):
    if Path(base).is_dir():
        paths = sorted(Path(base).glob("*.torrent"))
        urls = [str(path.resolve()) for path in paths]
        local = True
    else:
        response = await client.get(base)
        response.raise_for_status()
        page = BeautifulSoup(response.text, "html.parser")
        urls = [
            urljoin(base, a["href"])
            for a in page.select("a[href]")
            if re.fullmatch(r"[\w.-]+\.torrent", a["href"])
        ]
        local = False
    if not urls:
        raise ValueError("aucun fichier .torrent dans la collection")
    known = {row[0] for row in db.execute("SELECT location FROM torrents")}
    queue = iter([url for url in urls if url not in known][:limit])
    errors = []

    async def worker():
        for url in queue:
            try:
                if local:
                    data = Path(url).read_bytes()
                else:
                    response = await client.get(url)
                    response.raise_for_status()
                    data = response.content
                index_torrent(db, data, name, url)
            except (
                httpx.HTTPError,
                OSError,
                ValueError,
                KeyError,
                TypeError,
                bencode.BencodeDecodeError,
            ) as exc:
                errors.append(f"{url} {exc}")

    await asyncio.gather(*(worker() for _ in range(workers)))
    return {
        "total": len(urls),
        "indexed": db.execute(
            "SELECT count(*) FROM torrents WHERE collection=?", (name,)
        ).fetchone()[0],
        "errors": errors,
    }
