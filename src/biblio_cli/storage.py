import csv
import json
import sqlite3
import time
from dataclasses import asdict
from pathlib import Path

from .catalogue import Book


def encode(book):
    return json.dumps(asdict(book), ensure_ascii=False)


class Storage:
    def __init__(self, path):
        self.db = sqlite3.connect(path, timeout=30)
        self.db.executescript("""
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS cache (
                key TEXT PRIMARY KEY, expires REAL, data TEXT
            );
            CREATE TABLE IF NOT EXISTS records (
                md5 TEXT PRIMARY KEY, data TEXT
            );
            CREATE TABLE IF NOT EXISTS catalogue (
                md5 TEXT PRIMARY KEY, terms TEXT, data TEXT
            );
            CREATE TABLE IF NOT EXISTS jobs (
                md5 TEXT, directory TEXT, status TEXT, detail TEXT,
                PRIMARY KEY(md5, directory)
            );
            CREATE TABLE IF NOT EXISTS torrents (
                hash TEXT PRIMARY KEY, collection TEXT, location TEXT UNIQUE
            );
            CREATE TABLE IF NOT EXISTS members (
                md5 TEXT, hash TEXT, path TEXT, PRIMARY KEY(md5, hash)
            );
        """)

    def cached(self, key):
        row = self.db.execute(
            "SELECT data FROM cache WHERE key=? AND expires>?", (key, time.time())
        ).fetchone()
        if row:
            return [Book(**item) for item in json.loads(row[0])]
        return None

    def remember(self, key, books, ttl):
        with self.db:
            self.db.execute(
                "INSERT OR REPLACE INTO cache VALUES (?,?,?)",
                (key, time.time() + ttl, json.dumps([asdict(b) for b in books])),
            )

    def save(self, books):
        with self.db:
            self.db.executemany(
                "INSERT OR REPLACE INTO records VALUES (?,?)",
                ((b.md5, encode(b)) for b in books),
            )

    def lookup(self, md5):
        for table in ("records", "catalogue"):
            row = self.db.execute(
                f"SELECT data FROM {table} WHERE md5=?", (md5,)
            ).fetchone()
            if row:
                return Book(**json.loads(row[0]))
        return Book(md5)

    def import_books(self, path):
        count = 0
        with Path(path).open(encoding="utf-8-sig", newline="") as stream, self.db:
            if str(path).endswith(".jsonl"):
                rows = (json.loads(line) for line in stream if line.strip())
            else:
                rows = csv.DictReader(stream)
            for row in rows:
                book = Book(
                    row["md5"],
                    row.get("title"),
                    row.get("authors", row.get("author", "")),
                    row.get("year"),
                    row.get("language"),
                    row.get("format", row.get("extension")),
                    row.get("size", row.get("filesize")),
                    "libgen",
                )
                terms = " ".join(
                    [book.title, *book.authors, row.get("isbn", ""), book.md5]
                )
                self.db.execute(
                    "INSERT OR REPLACE INTO catalogue VALUES (?,?,?)",
                    (book.md5, terms.casefold(), encode(book)),
                )
                count += 1
        return count

    def offline(self, query, limit):
        rows = self.db.execute(
            "SELECT data FROM catalogue WHERE instr(terms,?) LIMIT ?",
            (query.casefold(), limit),
        )
        return [Book(**json.loads(row[0])) for row in rows]

    def enqueue(self, ids, directory):
        with self.db:
            self.db.executemany(
                "INSERT OR IGNORE INTO jobs VALUES (?,?,'pending','')",
                ((md5, directory) for md5 in ids),
            )

    def pending(self, directory):
        return [
            row[0]
            for row in self.db.execute(
                "SELECT md5 FROM jobs WHERE directory=? AND status!='done'",
                (directory,),
            )
        ]

    def update(self, md5, directory, status, detail):
        with self.db:
            self.db.execute(
                "UPDATE jobs SET status=?,detail=? WHERE md5=? AND directory=?",
                (status, detail, md5, directory),
            )
