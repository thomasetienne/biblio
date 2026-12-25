import asyncio
import hashlib
import os
from pathlib import Path

import bencode
import httpx
import pytest

from biblio_cli import Biblio, Book
from biblio_cli.catalogue import merge
from biblio_cli.cli import main
from biblio_cli.downloads import dump

MD5 = hashlib.md5(b"example").hexdigest()
HTML = f"""
<table id="tablelibgen"><tr>
<td><a href="/edition.php?id=1">Python basics</a></td><td>Author</td><td>Press</td>
<td>2026</td><td>English</td><td>120</td><td>2 MB</td><td>pdf</td>
<td><a href="/ads.php?md5={MD5.upper()}">LibGen</a></td>
</tr></table>"""


def test_md5_merge():
    books = merge(
        [
            Book(MD5.upper(), "First", source="libgen"),
            Book(
                MD5, "Second", source="welib", download_urls=["https://example.test/1"]
            ),
            Book("b" * 32, "First", source="libgen"),
        ]
    )
    assert len(books) == 2
    assert books[0].source == "libgen,welib"
    assert books[0].title == "First"
    assert books[0].download_urls == ["https://example.test/1"]


def test_libgen_search_fallback_and_cache(tmp_path):
    calls = []

    def respond(request):
        calls.append(request.url.host)
        if request.url.host == "libgen.li":
            return httpx.Response(200, text="Welcome to nginx!")
        if request.url.host == "libgen.bz":
            assert request.url.params["req"] == "Python & code"
            return httpx.Response(200, text=HTML)
        if request.url.host == "z-lib.help":
            return httpx.Response(
                200,
                json={
                    "success": 1,
                    "books": [{"id": 8, "hash": "fd", "title": "Python", "md5": MD5}],
                },
            )
        return httpx.Response(
            200,
            text=f"""
            <div class="book-card"><img data-title="Python"/>
            <span data-md5="{MD5}" data-ext="PDF"></span>
            <a href="/auto_download/{MD5}/0/0">Download</a></div>""",
        )

    async def check():
        async with Biblio(tmp_path, transport=httpx.MockTransport(respond)) as client:
            books = await client.search("Python & code")
            assert len(books) == 1
            assert books[0].title == "Python basics"
            assert books[0].source == "libgen,zlibrary,welib"
            assert books[0].md5 == MD5
            assert books[0].references[-1] == "8/fd"
            assert not client.errors
            assert calls.index("libgen.li") < calls.index("libgen.bz")
            assert len(calls) == 4
            assert await client.search("Python & code") == books
            assert len(calls) == 4

    asyncio.run(check())


def test_error_not_cached(tmp_path):
    def respond(request):
        if request.url.host == "z-lib.help":
            return httpx.Response(400, json={"success": 0, "error": "Access denied"})
        return httpx.Response(403)

    async def check():
        async with Biblio(tmp_path, transport=httpx.MockTransport(respond)) as client:
            assert await client.search("python") == []
            assert "Access denied" in client.errors["zlibrary"]
            assert set(client.errors) == {"libgen", "welib", "zlibrary"}
            assert not client.storage.db.execute("SELECT * FROM cache").fetchall()

    asyncio.run(check())


def test_download_fallback_resume(tmp_path):
    ready = False

    def respond(request):
        if request.url.path == "/ads.php":
            return httpx.Response(200, text=f'<a href="/get.php?md5={MD5}">GET</a>')
        if ready and request.url.host == "libgen.bz":
            return httpx.Response(200, content=b"example")
        return httpx.Response(200, content=b"wrong content")

    async def check():
        nonlocal ready
        target = tmp_path / "out"
        transport = httpx.MockTransport(respond)
        async with Biblio(tmp_path, transport=transport) as client:
            assert await client.batch([MD5, MD5], target) == {MD5: None}
            assert not list(target.iterdir())
        ready = True
        async with Biblio(tmp_path, transport=transport) as client:
            results = await client.batch([], target, resume=True)
            assert Path(results[MD5]).read_bytes() == b"example"
            assert await client.batch([MD5], target) == results
            assert len(list(target.iterdir())) == 1

    asyncio.run(check())


def test_torrent(tmp_path):
    info = {
        "name": "sample",
        "files": [{"path": [MD5], "length": 7}],
        "piece length": 16384,
        "pieces": b"a" * 20,
    }
    (tmp_path / "test.torrent").write_bytes(bencode.bencode({"info": info}))
    config = tmp_path / "test.toml"
    config.write_text(f'[torrents]\nlibgen = "{tmp_path}"\n')

    async def check():
        async with Biblio(tmp_path, config) as client:
            assert (await client.index_torrents("libgen"))["indexed"] == 1
            assert (
                client.torrent(MD5)[0]["torrent_hash"]
                == hashlib.sha1(bencode.bencode(info)).hexdigest()
            )

    asyncio.run(check())


def test_offline_cli(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("BIBLIO_HOME", str(tmp_path))
    path = tmp_path / "books.csv"
    path.write_text(f"md5,title,author\n{MD5},Python,Test\n")
    assert main(["import", str(path)]) == 0
    assert main(["search", "python", "--offline", "--json"]) == 0
    assert MD5 in capsys.readouterr().out


def test_dump_resume(tmp_path):
    name = "libgen_new_libgen-2026-12-20.part01.rar"
    (tmp_path / (name + ".part")).write_bytes(b"abc")

    def respond(request):
        if request.url.path == "/":
            return httpx.Response(200, text=f'<a href="{name}">file</a>')
        assert request.headers["Range"] == "bytes=3-"
        return httpx.Response(
            206, headers={"Content-Range": "bytes 3-5/6"}, content=b"def"
        )

    async def check():
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            first = await dump(client, "https://example.test/", tmp_path)
            assert first.read_bytes() == b"abcdef"

    asyncio.run(check())


@pytest.mark.skipif(not os.getenv("BIBLIO_LIVE"), reason="réseau facultatif")
def test_live_libgen(tmp_path):
    async def check():
        async with Biblio(tmp_path) as client:
            books = await client.search("python", refresh=True)
            assert any("libgen" in b.source for b in books), client.errors

    asyncio.run(check())


def test_batch_1000(tmp_path):
    payload = {
        hashlib.md5(str(i).encode()).hexdigest(): str(i).encode() for i in range(1000)
    }
    active = peak = 0

    async def respond(request):
        nonlocal active, peak
        md5 = request.url.params["md5"]
        if request.url.path == "/ads.php":
            return httpx.Response(200, text=f'<a href="/get.php?md5={md5}">GET</a>')
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0)
        active -= 1
        return httpx.Response(200, content=payload[md5])

    async def check():
        async with Biblio(tmp_path, transport=httpx.MockTransport(respond)) as client:
            results = await client.batch(payload, tmp_path / "out")
            assert peak == client.config["workers"]
            assert len(results) == 1000
            assert all(
                Path(path).read_bytes() == payload[md5] for md5, path in results.items()
            )

    asyncio.run(check())


def test_zlibrary_account_only_after_libgen_failure(tmp_path, monkeypatch):
    import requests

    monkeypatch.setenv("BIBLIO_Z_DOMAIN", "personal.example")
    monkeypatch.setenv("BIBLIO_Z_EMAIL", "test@example.test")
    monkeypatch.setenv("BIBLIO_Z_PASSWORD", "test")
    calls = []

    def request(session, method, url, **kwargs):
        calls.append(url)
        assert not kwargs["allow_redirects"]
        if url.endswith("/login"):
            return httpx.Response(
                200,
                json={"success": 1, "user": {"id": 1, "remix_userkey": "key"}},
                request=httpx.Request(method, url),
            )
        assert session.cookies["remix_userkey"] == "key"
        return httpx.Response(
            200,
            json={"success": 1, "file": {"downloadLink": "https://cdn.example/file"}},
            request=httpx.Request(method, url),
        )

    monkeypatch.setattr(requests.Session, "request", request)

    def respond(request):
        if request.url.host == "cdn.example":
            assert "cookie" not in request.headers
            return httpx.Response(200, content=b"example")
        return httpx.Response(503)

    async def check():
        async with Biblio(tmp_path, transport=httpx.MockTransport(respond)) as client:
            client.storage.save([Book(MD5, source="zlibrary", references=["123/abc"])])
            path = await client.download(MD5, tmp_path / "out")
            assert path.read_bytes() == b"example"
            assert calls == [
                "https://personal.example/eapi/user/login",
                "https://personal.example/eapi/book/123/abc/file",
            ]

    asyncio.run(check())
