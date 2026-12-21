"""Independent bibliographic providers and edition-specific access evidence."""

import csv
from contextlib import contextmanager
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from hashlib import sha256
import json
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
import time
import unicodedata
from urllib.parse import urlsplit

import httpx

try:
    import fcntl
except ImportError:
    fcntl = None

from .catalogue import canonical_isbn


OPEN_LIBRARY = "https://openlibrary.org"
GUTENBERG = "https://www.gutenberg.org"
DOAB = "https://memo.doabooks.org/file/oapen/DOAB_KBART_books_with_download_url.tsv"
PROVIDERS = ("openlibrary", "gutenberg", "doab")
CATALOG_TTL = 7 * 86400
NOTICE_TTL = 86400
MAX_CATALOG = 128 * 1024 * 1024


class SourceError(RuntimeError):
    def __init__(self, state, message):
        super().__init__(message)
        self.state = state


def cache_root():
    return Path(
        os.environ.get("BIBLIO_CACHE_DIR")
        or Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "biblio"
    ).expanduser()


def http_client():
    # The personalised User-Agent may include a contact address, as Open Library requests.
    return httpx.Client(
        timeout=httpx.Timeout(20, connect=8),
        follow_redirects=True,
        trust_env=False,
        limits=httpx.Limits(max_keepalive_connections=0),
        headers={
            "User-Agent": os.environ.get(
                "BIBLIO_USER_AGENT", "Biblio-CLI/0.8 (bibliographic research)"
            )
        },
    )


def words(value):
    normalized = unicodedata.normalize("NFKD", value.casefold())
    return re.findall(
        r"[^\W_]+", "".join(c for c in normalized if not unicodedata.combining(c))
    )


def identifiers(*values):
    return sorted(
        {
            isbn
            for value in values
            if value
            for part in re.split(r"[;,|]", str(value))
            if (isbn := canonical_isbn(part))
        }
    )


def status(provider, state, **details):
    return {"source": provider, "status": state, **details}


def iso_time(value=None):
    return datetime.fromtimestamp(
        value if value is not None else time.time(), timezone.utc
    ).isoformat(timespec="seconds")


def secure_url(value):
    try:
        url = urlsplit(value)
        return (
            url.scheme == "https"
            and bool(url.hostname)
            and url.username is None
            and url.password is None
            and url.port in (None, 443)
        )
    except (ValueError, TypeError):
        return False


def response_error(error):
    if isinstance(error, httpx.TimeoutException):
        return SourceError("timeout", "request timed out")
    if isinstance(error, httpx.HTTPStatusError):
        code = error.response.status_code
        return SourceError(
            "rate_limited" if code == 429 else "unavailable", f"HTTP {code}"
        )
    return SourceError("unavailable", "connection failed")


def retry_delay(response):
    value = response.headers.get("Retry-After", "")
    if value.isdigit():
        return max(60, int(value))
    try:
        return max(60, parsedate_to_datetime(value).timestamp() - time.time())
    except (ValueError, TypeError, OverflowError):
        return 300


@contextmanager
def provider_lock(root, provider):
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (root / f"{provider}.lock").open("a") as lock:
        if fcntl is not None:
            fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def cached_file(client, root, provider, name, url, ttl, max_bytes, validate):
    with provider_lock(root, provider):
        return refresh_cache(
            client, root, provider, name, url, ttl, max_bytes, validate
        )


def refresh_cache(client, root, provider, name, url, ttl, max_bytes, validate):
    path = root / name
    valid_cache = path.is_file()
    if valid_cache:
        try:
            validate(path)
        except (OSError, ValueError):
            valid_cache = False
    if valid_cache and time.time() - path.stat().st_mtime < ttl:
        return path, status(
            provider, "ok", cache="hit", checked_at=iso_time(path.stat().st_mtime)
        )
    cooldown = root / f"{provider}.retry-after"
    try:
        if cooldown.is_file() and float(cooldown.read_text()) > time.time():
            raise SourceError("rate_limited", "provider Retry-After is active")
        if provider == "openlibrary":
            last_request = root / "openlibrary.last-request"
            if last_request.is_file():
                delay = 1.05 - (time.time() - last_request.stat().st_mtime)
                if delay > 0:
                    time.sleep(min(delay, 1.05))
            last_request.touch()
        with NamedTemporaryFile(dir=root, delete=False) as temp:
            temporary = Path(temp.name)
            try:
                with client.stream("GET", url) as response:
                    if response.status_code == 429:
                        cooldown.write_text(str(time.time() + retry_delay(response)))
                    response.raise_for_status()
                    received = 0
                    deadline = time.monotonic() + 120
                    for chunk in response.iter_bytes():
                        received += len(chunk)
                        if received > max_bytes or time.monotonic() > deadline:
                            raise SourceError(
                                "unavailable", "catalogue exceeds transfer limits"
                            )
                        temp.write(chunk)
                temp.flush()
                validate(temporary)
                temporary.replace(path)
            finally:
                temporary.unlink(missing_ok=True)
        return path, status(
            provider, "ok", cache="refreshed", checked_at=iso_time(path.stat().st_mtime)
        )
    except (httpx.HTTPError, SourceError, OSError, ValueError) as error:
        failure = (
            error
            if isinstance(error, SourceError)
            else response_error(error)
            if isinstance(error, httpx.HTTPError)
            else SourceError("unavailable", "cache or catalogue invalid")
        )
        if valid_cache:
            return path, status(
                provider,
                "stale",
                error=failure.state,
                detail=str(failure),
                checked_at=iso_time(path.stat().st_mtime),
            )
        raise failure from error


def check_json(path):
    with path.open(encoding="utf-8") as f:
        if not isinstance(json.load(f), dict):
            raise ValueError("Expected JSON object")


def ol_json(client, root, endpoint):
    name = "ol-" + sha256(endpoint.encode()).hexdigest() + ".json"
    try:
        path, state = cached_file(
            client,
            root,
            "openlibrary",
            name,
            OPEN_LIBRARY + endpoint,
            NOTICE_TTL,
            8 * 1024 * 1024,
            check_json,
        )
    except SourceError as error:
        # A missing edition is a normal negative result from the specific Read API.
        if endpoint.startswith("/api/volumes/brief/") and str(error) == "HTTP 404":
            return {}, status("openlibrary", "ok", checked_at=iso_time())
        raise
    return json.loads(path.read_text(encoding="utf-8")), state


def book(
    provider, source_id, title, author="", language="", format="", size="", **details
):
    return {
        "title": title,
        "author": author,
        "language": language,
        "format": format,
        "size": size,
        "md5": "",
        "source": provider,
        "source_id": source_id,
        "provenance": [source_id],
        **details,
    }


def ol_editions(client, root, kind, value):
    data, state = ol_json(client, root, f"/api/volumes/brief/{kind}/{value}.json")
    if data and not isinstance(data.get("records"), dict):
        raise ValueError("Unexpected edition response")
    records = []
    for key, entry in data.get("records", {}).items():
        if not re.fullmatch(r"/books/OL\d+M", key):
            continue
        isbns = identifiers(*entry.get("isbns", []))
        if (kind == "isbn" and value not in isbns) or (
            kind == "olid" and value != key.split("/")[-1]
        ):
            continue
        notice = entry.get("data", {})
        items = [
            item
            for item in data.get("items", [])
            if item.get("match") == "exact"
            and item.get("fromRecord") == key
            and item.get("ol-edition-id") == key.split("/")[-1]
        ]
        availability = [
            {"status": item.get("status", "unknown"), "url": item.get("itemURL", "")}
            for item in items
        ]
        access = "metadata"
        states = {item["status"] for item in availability}
        if "full access" in states:
            access = "read_online"
        elif "lendable" in states:
            access = "borrow"
        elif states:
            access = "restricted"
        records.append(
            book(
                "openlibrary",
                "openlibrary:" + key.split("/")[-1],
                notice.get("title", ""),
                ", ".join(a.get("name", "") for a in notice.get("authors", [])),
                edition="edition",
                isbn=isbns,
                year=notice.get("publish_date", ""),
                publisher=", ".join(
                    a.get("name", "") for a in notice.get("publishers", [])
                ),
                url=OPEN_LIBRARY + key,
                access=access,
                rights="Access per exact Open Library item",
                availability=availability,
                formats=[],
                download_url="",
                similar_items=sum(
                    item.get("match") == "similar" for item in data.get("items", [])
                ),
            )
        )
    return records, state


def openlibrary(client, root, query, lang, limit):
    query = query.removeprefix("openlibrary:")
    isbn = canonical_isbn(query)
    if isbn:
        return ol_editions(client, root, "isbn", isbn)
    if re.fullmatch(r"OL\d+M", query):
        return ol_editions(client, root, "olid", query)
    params = {
        "q": query,
        "limit": min(limit, 50),
        "fields": "key,title,author_name,language,first_publish_year,edition_key",
    }
    if lang:
        params["lang"] = lang
        language_code = {
            "en": "eng",
            "fr": "fre",
            "de": "ger",
            "es": "spa",
            "it": "ita",
            "pt": "por",
        }.get(lang, lang)
        if re.fullmatch(r"[a-z]{3}", language_code):
            params["q"] = query + " language:" + language_code
    endpoint = str(httpx.URL("/search.json", params=params))
    data, state = ol_json(client, root, endpoint)
    if not isinstance(data.get("docs"), list):
        raise ValueError("Unexpected search response")
    records = []
    for item in data["docs"]:
        key = item.get("key", "")
        if not re.fullmatch(r"(?:/works/)?OL\d+W", key):
            continue
        work = key.split("/")[-1]
        records.append(
            book(
                "openlibrary",
                "openlibrary:" + work,
                item.get("title", ""),
                ", ".join(item.get("author_name", [])),
                ",".join(item.get("language", [])),
                edition="work",
                isbn=[],
                year=str(item.get("first_publish_year", "")),
                url=OPEN_LIBRARY + "/works/" + work,
                access="metadata",
                rights="Check an exact edition",
                availability=[],
                formats=[],
                download_url="",
                edition_ids=item.get("edition_key", [])[:15],
            )
        )
    return records, state


def check_table(path, delimiter, fields):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        columns = next(
            csv.reader(
                stream,
                delimiter=delimiter,
                quoting=csv.QUOTE_NONE if delimiter == "\t" else csv.QUOTE_MINIMAL,
            ),
            [],
        )
        if not set(fields) <= set(columns):
            raise ValueError("Unexpected catalogue header")


def catalogue(client, root, provider):
    if provider == "gutenberg":
        return cached_file(
            client,
            root,
            provider,
            "gutenberg.csv",
            GUTENBERG + "/cache/epub/feeds/pg_catalog.csv",
            CATALOG_TTL,
            MAX_CATALOG,
            lambda p: check_table(
                p, ",", ("Text#", "Title", "Type", "Authors", "Language")
            ),
        )
    return cached_file(
        client,
        root,
        provider,
        "doab.tsv",
        DOAB,
        CATALOG_TTL,
        MAX_CATALOG,
        lambda p: check_table(
            p,
            "\t",
            (
                "publication_title",
                "title_url",
                "online_identifier",
                "access_type",
                "coverage_depth",
            ),
        ),
    )


def gutenberg_record(row):
    identifier = row["Text#"]
    if row["Type"] != "Text" or not identifier.isascii() or not identifier.isdecimal():
        return None
    url = GUTENBERG + "/ebooks/" + identifier
    return book(
        "gutenberg",
        "gutenberg:" + identifier,
        row["Title"],
        row["Authors"],
        row["Language"],
        "epub",
        edition="digital",
        isbn=[],
        year=row.get("Issued", "")[:4],
        url=url,
        access="candidate",
        rights="Check the item rights before downloading",
        availability=[],
        formats=["epub"],
        download_url="",
    )


def doab_record(row):
    title = row["publication_title"]
    url = row["title_url"]
    identifier = sha256(
        "\n".join(
            (row.get("title_id", ""), title, url, row.get("online_identifier", ""))
        ).encode()
    ).hexdigest()[:24]
    path = urlsplit(url).path.lower() if secure_url(url) else ""
    format_ = (
        "pdf" if path.endswith(".pdf") else "epub" if path.endswith(".epub") else ""
    )
    access = (
        "open_download"
        if secure_url(url)
        and row["access_type"] == "F"
        and row["coverage_depth"] == "fulltext"
        else "metadata"
    )
    return book(
        "doab",
        "doab:" + identifier,
        title,
        row.get("first_author") or row.get("first_editor", ""),
        "",
        format_,
        edition="edition",
        isbn=identifiers(row["online_identifier"]),
        print_isbn=identifiers(row.get("print_identifier")),
        doi=row.get("doi_identifier", ""),
        year=row.get("date_monograph_published_print", "")
        or row.get("date_monograph_published_online", ""),
        publisher=row.get("publisher_name", ""),
        url=url,
        access=access,
        rights=row.get("notes") or "Open access per DOAB",
        availability=[],
        formats=[format_] if format_ else [],
        download_url=url if access == "open_download" else "",
    )


def read_rows(path, provider):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        if provider == "gutenberg":
            yield from csv.DictReader(stream)
        else:
            yield from csv.DictReader(stream, delimiter="\t", quoting=csv.QUOTE_NONE)


def local_search(client, root, provider, query, lang, formats, limit):
    isbn = canonical_isbn(query)
    if provider == "gutenberg" and isbn:
        return [], status(
            provider,
            "not_applicable",
            detail="Gutenberg catalogue has no edition ISBNs",
        )
    path, state = catalogue(client, root, provider)
    terms = words(query)
    matches = []
    for row in read_rows(path, provider):
        if isbn:
            if isbn not in identifiers(
                row.get("online_identifier"), row.get("print_identifier")
            ):
                continue
        else:
            title = (
                row["Title"] if provider == "gutenberg" else row["publication_title"]
            )
            author = (
                row.get("Authors", "")
                if provider == "gutenberg"
                else (row.get("first_author") or row.get("first_editor", ""))
            )
            combined = set(words(title + " " + author))
            if not all(token in combined for token in terms):
                continue
        record = gutenberg_record(row) if provider == "gutenberg" else doab_record(row)
        if record is None:
            continue
        if isbn and isbn not in record["isbn"]:
            record.update(access="metadata", download_url="")
        if lang and record["language"] and lang not in record["language"].split(","):
            continue
        if formats and record["format"] and record["format"] not in formats:
            continue
        matches.append((len(set(words(record["title"])) - set(terms)), record))
    matches.sort(key=lambda pair: pair[0])
    return [record for _, record in matches[:limit]], state


def search_books(
    query,
    *,
    lang=None,
    ext=None,
    sort="relevance",
    limit=10,
    provider="all",
    client=None,
    cache=None,
):
    if client is None:
        with http_client() as client:
            return search_books(
                query,
                lang=lang,
                ext=ext,
                sort=sort,
                limit=limit,
                provider=provider,
                client=client,
                cache=cache,
            )
    root = cache or cache_root()
    formats = {value.strip() for value in ext.lower().split(",")} if ext else set()
    lang = lang.lower() if lang else None
    results = []
    states = []
    for source in PROVIDERS if provider == "all" else (provider,):
        try:
            if source == "openlibrary":
                records, state = openlibrary(client, root, query, lang, limit)
            else:
                records, state = local_search(
                    client, root, source, query, lang, formats, limit
                )
        except (
            SourceError,
            OSError,
            ValueError,
            KeyError,
            TypeError,
            AttributeError,
            IndexError,
            csv.Error,
            httpx.HTTPError,
        ) as error:
            states.append(
                status(
                    source,
                    error.state if isinstance(error, SourceError) else "unavailable",
                    detail=str(error)
                    if isinstance(error, SourceError)
                    else "invalid catalogue response",
                )
            )
            continue
        states.append(state | {"results": len(records)})
        results.extend(records)
    # Combine only records sharing a verified electronic ISBN, preserving all provenance.
    merged = []
    for record in results:
        existing = next(
            (
                r
                for r in merged
                if len(r["isbn"]) == len(record["isbn"]) == 1
                and r["isbn"] == record["isbn"]
                and (
                    not r["format"]
                    or not record["format"]
                    or r["format"] == record["format"]
                )
            ),
            None,
        )
        if existing is None:
            merged.append(record)
        else:
            preferred = (
                record
                if record["download_url"] and not existing["download_url"]
                else existing
            )
            preferred["provenance"] = list(
                dict.fromkeys(existing["provenance"] + record["provenance"])
            )
            preferred["availability"] = (
                existing["availability"] + record["availability"]
            )
            if preferred is record:
                merged[merged.index(existing)] = record
    if sort in ("newest", "oldest", "newest_added", "oldest_added"):
        merged.sort(
            key=lambda record: str(record["year"] or ""),
            reverse=sort.startswith("newest"),
        )
    else:
        merged.sort(
            key=lambda record: record["access"] not in ("candidate", "open_download")
        )
    return {"books": merged[:limit], "sources": states}


def resolve_local(client, root, source_id):
    provider, _, identifier = source_id.partition(":")
    if provider not in ("gutenberg", "doab") or not identifier:
        raise RuntimeError(
            "Choose an open-download source_id from search; Open Library reading and loans use their own links."
        )
    path, state = catalogue(client, root, provider)
    if provider == "doab" and state["status"] != "ok":
        raise RuntimeError(
            "DOAB access evidence is stale. Refresh the catalogue before downloading."
        )
    for row in read_rows(path, provider):
        if provider == "gutenberg" and row["Text#"] != identifier:
            continue
        record = gutenberg_record(row) if provider == "gutenberg" else doab_record(row)
        if record and record["source_id"] == source_id:
            return record
    raise RuntimeError("Selected edition is absent from the source catalogue.")


def unique_open_edition(client, root, isbn, ext):
    formats = {value.strip() for value in ext.lower().split(",")} if ext else set()
    records, state = local_search(client, root, "doab", isbn, None, formats, None)
    if state["status"] != "ok":
        raise RuntimeError(
            "DOAB access evidence is stale. Refresh before retrieving an edition."
        )
    eligible = {
        record["source_id"]
        for record in records
        if record["download_url"] and isbn in record["isbn"]
    }
    if len(eligible) != 1:
        raise RuntimeError(
            "No unique authorised download for this ISBN. Inspect the edition and access via search."
        )
    return eligible.pop()
