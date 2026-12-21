"""Retrieve files offered by the selected open source, or import user files."""

from contextlib import contextmanager
from hashlib import file_digest
import ipaddress
import posixpath
from pathlib import Path, PurePosixPath
import re
import shutil
import socket
from tempfile import TemporaryDirectory
import time
from urllib.parse import unquote, urljoin, urlsplit
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile

import httpx
from pypdf import PdfReader
from pypdf.errors import PdfReadError

from ._vendor.folio import publish_download, safe_name
from .downloads import DownloadResult
from .sources import (
    GUTENBERG,
    cache_root,
    http_client,
    resolve_local,
    response_error,
    search_books,
    secure_url,
    unique_open_edition,
)


FILE_LIMIT = 90 * 1024 * 1024
EXPANDED_LIMIT = 512 * 1024 * 1024
DC = "{http://purl.org/dc/terms/}"
RDF = "{http://www.w3.org/1999/02/22-rdf-syntax-ns#}"
PG = "{http://www.gutenberg.org/2009/pgterms/}"


def verify_file(path, expected=None):
    if path.stat().st_size == 0 or path.stat().st_size > FILE_LIMIT:
        raise RuntimeError("Empty file or file exceeds download limit.")
    with path.open("rb") as stream:
        header = stream.read(8)
    if header.startswith(b"%PDF-"):
        try:
            with path.open("rb") as stream:
                stream.seek(max(0, path.stat().st_size - 4096))
                if b"%%EOF" not in stream.read():
                    raise RuntimeError("Incomplete PDF.")
            reader = PdfReader(path)
            if reader.is_encrypted or not len(reader.pages):
                raise RuntimeError("PDF is encrypted or has no pages.")
        except (PdfReadError, ValueError, TypeError) as error:
            raise RuntimeError("Invalid PDF structure.") from error
        format_ = "pdf"
    elif header.startswith(b"PK"):
        try:
            with ZipFile(path) as archive:
                members = archive.infolist()
                if (
                    len({member.filename for member in members}) != len(members)
                    or sum(member.file_size for member in members) > EXPANDED_LIMIT
                ):
                    raise RuntimeError("EPUB archive is too large or ambiguous.")
                if (
                    archive.read("mimetype") != b"application/epub+zip"
                    or archive.testzip() is not None
                ):
                    raise RuntimeError("Invalid EPUB file integrity.")
                container = ElementTree.fromstring(
                    archive.read("META-INF/container.xml")
                )
                rootfiles = container.findall(".//{*}rootfile")
                if not rootfiles:
                    raise RuntimeError("EPUB has no package document.")
                for root in rootfiles:
                    name = root.get("full-path", "")
                    if (
                        not name
                        or PurePosixPath(name).is_absolute()
                        or ".." in PurePosixPath(name).parts
                    ):
                        raise RuntimeError("Invalid EPUB package path.")
                    package = ElementTree.fromstring(archive.read(name))
                    if package.tag.split("}")[-1] != "package" or not package.findall(
                        ".//{*}spine/{*}itemref"
                    ):
                        raise RuntimeError("Invalid EPUB package document.")
                    manifest = {
                        item.get("id"): item
                        for item in package.findall(".//{*}manifest/{*}item")
                    }
                    for entry in package.findall(".//{*}spine/{*}itemref"):
                        item = manifest.get(entry.get("idref"))
                        if item is None:
                            raise RuntimeError("EPUB spine item is missing from the manifest.")
                        href = urlsplit(item.get("href", ""))
                        member_name = posixpath.normpath(
                            posixpath.join(posixpath.dirname(name), unquote(href.path))
                        )
                        if (
                            not href.path
                            or href.scheme
                            or href.netloc
                            or member_name.startswith("../")
                            or member_name.startswith("/")
                            or archive.getinfo(member_name).file_size == 0
                        ):
                            raise RuntimeError(
                                "EPUB spine refers to a missing or invalid document."
                            )
                        media_type = item.get("media-type")
                        expected_root = {
                            "application/xhtml+xml": "{http://www.w3.org/1999/xhtml}html",
                            "image/svg+xml": "{http://www.w3.org/2000/svg}svg",
                            "application/x-dtbook+xml": "{http://www.daisy.org/z3986/2005/dtbook/}dtbook",
                        }.get(media_type)
                        if not expected_root:
                            raise RuntimeError("EPUB spine media type cannot be verified.")
                        document = ElementTree.fromstring(archive.read(member_name))
                        if document.tag != expected_root:
                            raise RuntimeError("Invalid EPUB spine document type.")
        except (BadZipFile, KeyError, ElementTree.ParseError, OSError) as error:
            raise RuntimeError("Invalid EPUB structure.") from error
        format_ = "epub"
    else:
        raise RuntimeError(
            "Expected an actual PDF or EPUB, received another file type."
        )
    if expected and format_ not in expected.lower().split(","):
        raise RuntimeError(
            f"File format {format_} differs from requested format {expected}."
        )
    return format_


def public_target(url):
    if not secure_url(url):
        raise RuntimeError("Source file URL must use HTTPS on port 443.")
    hostname = httpx.URL(url).raw_host.decode("ascii")
    try:
        addresses = socket.getaddrinfo(hostname, 443, type=socket.SOCK_STREAM)
    except OSError as error:
        raise RuntimeError("Source host unavailable.") from error
    ips = {ipaddress.ip_address(row[4][0]) for row in addresses}
    if not ips or any(not ip.is_global or ip.is_multicast for ip in ips):
        raise RuntimeError(
            "Source URL does not resolve exclusively to public addresses."
        )
    # Connect to the checked numeric address, retaining TLS verification of the original host.
    address = min(ips, key=lambda ip: (ip.version, int(ip)))
    return httpx.URL(url).copy_with(host=str(address)), hostname


@contextmanager
def public_response(client, url):
    for _ in range(6):
        target, hostname = public_target(url)
        try:
            with client.stream(
                "GET",
                target,
                follow_redirects=False,
                headers={"Host": hostname, "Connection": "close"},
                extensions={"sni_hostname": hostname},
            ) as response:
                if response.is_redirect:
                    location = response.headers.get("Location", "")
                    if not location:
                        raise RuntimeError("Source has an invalid redirect.")
                    url = urljoin(url, location)
                    continue
                response.raise_for_status()
                yield response
                return
        except httpx.HTTPError as error:
            failure = response_error(error)
            raise RuntimeError(f"{failure.state}: {failure}") from error
    raise RuntimeError("Too many redirects for the selected source.")


def fetch_public(client, url, target):
    deadline = time.monotonic() + 120
    with public_response(client, url) as response, target.open("wb") as stream:
        size = 0
        for block in response.iter_bytes():
            size += len(block)
            if size > FILE_LIMIT or time.monotonic() > deadline:
                raise RuntimeError("File exceeds the authorised transfer limits.")
            stream.write(block)


def gutenberg_file(client, record):
    identifier = record["source_id"].split(":")[1]
    path = f"{GUTENBERG}/cache/epub/{identifier}/pg{identifier}.rdf"
    try:
        with public_response(client, path) as response:
            data = bytearray()
            for block in response.iter_bytes():
                data.extend(block)
                if len(data) > 2 * 1024 * 1024:
                    raise RuntimeError(
                        "Gutenberg rights metadata exceeds the size limit."
                    )
        root = ElementTree.fromstring(data)
    except ElementTree.ParseError as error:
        raise RuntimeError("Gutenberg rights metadata invalid.") from error
    expected_item = "ebooks/" + identifier
    item_uris = {expected_item, f"{GUTENBERG}/{expected_item}",
                 f"http://www.gutenberg.org/{expected_item}"}
    items = [
        node for node in root.findall(PG + "ebook")
        if node.get(RDF + "about", "").rstrip("/") in item_uris
    ]
    if len(items) != 1:
        raise RuntimeError("Gutenberg metadata does not identify the selected ebook.")
    item = items[0]
    rights = item.findall(DC + "rights")
    if (
        len(rights) != 1
        or (rights[0].text or "").strip().rstrip(".").casefold() != "public domain in the usa"
    ):
        raise RuntimeError(
            "Public-domain permission is not established by the Gutenberg item metadata."
        )
    candidates = []
    for node in item.findall(DC + "hasFormat/" + PG + "file"):
        url = node.get(RDF + "about", "")
        if (
            secure_url(url)
            and urlsplit(url).hostname in ("gutenberg.org", "www.gutenberg.org")
            and re.fullmatch(rf"/ebooks/{identifier}\.epub(?:3)?\.(?:images|noimages)", urlsplit(url).path)
        ):
            candidates.append(url)
    if not candidates:
        raise RuntimeError("Gutenberg has no EPUB file listed for this item.")
    return next(
        (url for url in candidates if url.endswith(".epub3.images")), candidates[0]
    )


def store_file(temporary, directory, name, expected, source_id):
    format_ = verify_file(temporary, expected)
    with temporary.open("rb") as stream:
        digest = file_digest(stream, "sha256").hexdigest()
    with temporary.open("rb") as stream:
        md5 = file_digest(stream, "md5").hexdigest()
    filename = safe_name(name + "." + format_, md5)
    path = Path(publish_download(temporary, directory, filename, md5))
    return DownloadResult(0, path, md5, digest, format_, source_id)


def require_directory(directory):
    directory = directory.expanduser().resolve()
    if not directory.is_dir():
        raise RuntimeError("Destination directory does not exist.")
    return directory


def import_file(source, directory, ext=None):
    source = source.expanduser().resolve(strict=True)
    directory = require_directory(directory)
    if not source.is_file() or source.stat().st_size > FILE_LIMIT:
        raise RuntimeError("Expected a local EPUB or PDF within the file size limit.")
    with TemporaryDirectory(prefix=".biblio-", dir=directory) as staging:
        temporary = Path(staging) / "import"
        shutil.copyfile(source, temporary)
        return store_file(temporary, directory, source.stem, ext, "local-import")


def download_open(
    identifier, directory, *, isbn=None, ext=None, client=None, cache=None
):
    if client is None:
        with http_client() as client:
            return download_open(
                identifier, directory, isbn=isbn, ext=ext, client=client, cache=cache
            )
    directory = require_directory(directory)
    root = cache or cache_root()
    if re.fullmatch(r"[0-9a-fA-F]{32}", identifier):
        if not isbn:
            raise RuntimeError(
                "Legacy MD5 is a checksum. Search for a source_id or provide the exact ISBN."
            )
        identifier = unique_open_edition(client, root, isbn, ext)
    if identifier.startswith("openlibrary:"):
        edition_id = identifier.split(":", 1)[1]
        if not edition_id.endswith("M"):
            raise RuntimeError("Choose a specific Open Library edition from search.")
        result = search_books(
            edition_id, provider="openlibrary", client=client, cache=root
        )
        for notice in result["books"]:
            if notice["source_id"] == identifier and (
                isbn is None or isbn in notice["isbn"]
            ):
                links = [item["url"] for item in notice["availability"] if item["url"]]
                raise RuntimeError(
                    f"Open Library access: {notice['access']}. Edition: {notice['url']}. "
                    + " ".join(links)
                )
        raise RuntimeError(
            "Exact Open Library edition not available for retrieval. Check the source status in search."
        )
    record = resolve_local(client, root, identifier)
    if isbn is not None and isbn not in record["isbn"]:
        raise RuntimeError(
            "The selected source does not establish this exact electronic ISBN."
        )
    if record["source"] == "gutenberg":
        if ext and "epub" not in ext.lower().split(","):
            raise RuntimeError("This source offers EPUB.")
        url = gutenberg_file(client, record)
        expected = "epub"
    else:
        url = record["download_url"]
        if not url:
            raise RuntimeError(
                "The catalogue does not establish an open download for this edition."
            )
        if ext and record["format"] and record["format"] not in ext.lower().split(","):
            raise RuntimeError("Requested format does not match the selected edition.")
        expected = ext or record["format"] or None
    with TemporaryDirectory(prefix=".biblio-", dir=directory) as staging:
        temporary = Path(staging) / "download"
        fetch_public(client, url, temporary)
        name = record["title"] + (" - " + record["author"] if record["author"] else "")
        return store_file(temporary, directory, name, expected, identifier)
