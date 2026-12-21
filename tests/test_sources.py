import os
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import unittest
from zipfile import ZipFile

import httpx
from pypdf import PdfWriter

from biblio_cli import open_files, sources


GUTENBERG = 'Text#,Type,Issued,Title,Language,Authors,Subjects,LoCC,Bookshelves\n41510,Text,2012-01-01,The Psychology of Salesmanship,en,"Atkinson, William",,,\n'
DOAB = "publication_title\tonline_identifier\tprint_identifier\ttitle_url\taccess_type\tcoverage_depth\tfirst_author\ttitle_id\nOpen Marketing\t9781789238556\t9781789238563\thttps://example.org/book.pdf\tF\tfulltext\tReyes\tid\n"


class SourcesTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        (self.root / "gutenberg.csv").write_text(GUTENBERG)
        (self.root / "doab.tsv").write_text(DOAB)

    def client(self, handler):
        return self.enterContext(httpx.Client(transport=httpx.MockTransport(handler)))

    def test_independent_provider_survives_open_library_error(self):
        client = self.client(lambda request: httpx.Response(503))
        result = sources.search_books(
            "Psychology Salesmanship Atkinson", client=client, cache=self.root
        )
        self.assertEqual(result["books"][0]["source_id"], "gutenberg:41510")
        self.assertEqual(result["sources"][0]["status"], "unavailable")
        self.assertEqual(result["books"][0]["md5"], "")

    def test_exact_edition_does_not_inherit_similar_loan(self):
        data = {
            "records": {
                "/books/OL1M": {
                    "isbns": ["9781941631799"],
                    "data": {"title": "Heinecke"},
                }
            },
            "items": [
                {
                    "match": "similar",
                    "fromRecord": "/books/OL1M",
                    "ol-edition-id": "OL2M",
                    "status": "lendable",
                }
            ],
        }
        client = self.client(lambda request: httpx.Response(200, json=data))
        result = sources.search_books("9781941631799", client=client, cache=self.root)
        record = result["books"][0]
        self.assertEqual(record["access"], "metadata")
        self.assertEqual(record["similar_items"], 1)
        self.assertEqual(record["download_url"], "")

    def test_exact_loan_is_read_link_not_download(self):
        data = {
            "records": {
                "/books/OL1M": {
                    "isbns": ["9781941631799"],
                    "data": {"title": "Heinecke"},
                }
            },
            "items": [
                {
                    "match": "exact",
                    "fromRecord": "/books/OL1M",
                    "ol-edition-id": "OL1M",
                    "status": "lendable",
                    "itemURL": "https://archive.org/example",
                }
            ],
        }
        client = self.client(lambda request: httpx.Response(200, json=data))
        record = sources.search_books(
            "9781941631799", provider="openlibrary", client=client, cache=self.root
        )["books"][0]
        self.assertEqual(record["access"], "borrow")
        self.assertEqual(record["download_url"], "")

    def test_doab_print_isbn_does_not_authorise_electronic_download(self):
        client = self.client(lambda request: self.fail("Unexpected network request"))
        record = sources.search_books(
            "9781789238563", provider="doab", client=client, cache=self.root
        )["books"][0]
        self.assertEqual(record["access"], "metadata")
        self.assertEqual(record["download_url"], "")
        with self.assertRaisesRegex(RuntimeError, "exact electronic ISBN"):
            open_files.download_open(
                record["source_id"],
                self.root,
                isbn="9781789238563",
                client=client,
                cache=self.root,
            )

    def test_stale_catalogue_survives_rate_limit_and_cooldown(self):
        old = time.time() - sources.CATALOG_TTL - 10
        os.utime(self.root / "gutenberg.csv", (old, old))
        count = []

        def handler(request):
            count.append(request.url)
            return httpx.Response(429, headers={"Retry-After": "60"})

        client = self.client(handler)
        for _ in range(2):
            report = sources.search_books(
                "Psychology Salesmanship",
                provider="gutenberg",
                client=client,
                cache=self.root,
            )
            self.assertEqual(report["sources"][0]["status"], "stale")
            self.assertEqual(report["sources"][0]["error"], "rate_limited")
            self.assertEqual(len(report["books"]), 1)
        self.assertEqual(len(count), 1)

    def test_complete_zero_is_distinct_from_error(self):
        client = self.client(lambda request: httpx.Response(200, json={"docs": []}))
        report = sources.search_books(
            "unknown title", provider="openlibrary", client=client, cache=self.root
        )
        self.assertEqual(report["books"], [])
        self.assertEqual(report["sources"][0]["status"], "ok")


class FileTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))

    def test_pdf_import_preserves_bytes_and_checksums(self):
        source = self.root / "source.pdf"
        writer = PdfWriter()
        writer.add_blank_page(width=100, height=100)
        writer.write(source)
        dest = self.root / "dest"
        dest.mkdir()
        result = open_files.import_file(source, dest, "pdf")
        self.assertEqual(result.path.read_bytes(), source.read_bytes())
        self.assertEqual(len(result.sha256), 64)
        self.assertEqual(result.format, "pdf")

    def test_html_or_truncated_pdf_is_rejected(self):
        source = self.root / "bad.pdf"
        for payload in (b"<html>login required</html>", b"%PDF-1.7\ntruncated"):
            source.write_bytes(payload)
            with self.assertRaises(RuntimeError):
                open_files.verify_file(source)

    def test_epub_requires_container_and_package(self):
        path = self.root / "bad.epub"
        with ZipFile(path, "w") as archive:
            archive.writestr("mimetype", "application/epub+zip")
        with self.assertRaises(RuntimeError):
            open_files.verify_file(path)

    def test_legacy_md5_without_isbn_cannot_download(self):
        with self.assertRaisesRegex(RuntimeError, "Legacy MD5"):
            open_files.download_open(
                "1" * 32, self.root, client=httpx.Client(), cache=self.root
            )
