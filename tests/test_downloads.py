import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch

import httpx
from anna.client import Client

from biblio_cli import downloads
from biblio_cli.downloads import DownloadResult


ISBN = "9781492180746"
OTHER_ISBN = "9781292208404"
ORIGINAL, WRONG_ISBN, WRONG_FORMAT, UNAVAILABLE, AVAILABLE = (digit * 32 for digit in "12345")


def page(*isbns):
    html = "\n".join(f'<a class="js-md5-codes-tabs-tab">ISBN-13 {isbn}</a>' for isbn in isbns)
    return SimpleNamespace(text=html, url="https://example.test/md5/fixture")


def book(md5, format="epub"):
    return SimpleNamespace(md5=md5, format=format, title="Test book")


class DownloadTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.client = Mock()
        self.client.base_url = "https://example.test"
        self.env = {}
        self.fetch = self.enterContext(patch.object(downloads, "fetch_copy"))
        self.record = self.enterContext(patch.object(downloads, "record_page"))

    def download(self, **kwargs):
        return downloads.download(self.client, ORIGINAL, self.directory, self.env, **kwargs).status

    def attempted(self):
        return [args[0] for args, _ in self.fetch.call_args_list]

    def test_direct_success_skips_catalogue_fallback(self):
        self.fetch.return_value = DownloadResult(0)
        self.assertEqual(self.download(), 0)
        self.client.search.assert_not_called()
        self.record.assert_not_called()

    def test_interrupted_transfer_stops_fallback(self):
        self.fetch.return_value = DownloadResult(130)
        self.assertEqual(self.download(), 130)
        self.client.search.assert_not_called()

    def test_tries_verified_copies_sequentially_in_the_selected_format(self):
        records = {ORIGINAL: page(ISBN), WRONG_ISBN: page(OTHER_ISBN), UNAVAILABLE: page(ISBN), AVAILABLE: page(ISBN)}
        self.record.side_effect = lambda client, md5: records[md5]
        self.client.search.return_value = [
            book(ORIGINAL), book(WRONG_ISBN), book(WRONG_FORMAT, "azw3"),
            book(UNAVAILABLE), book(UNAVAILABLE), book(AVAILABLE),
        ]
        self.fetch.side_effect = [DownloadResult(status) for status in (1, 1, 0)]

        self.assertEqual(self.download(selected_format="epub"), 0)
        self.assertEqual(self.attempted(), [ORIGINAL, UNAVAILABLE, AVAILABLE])
        self.client.search.assert_called_once_with(ISBN, ext="epub")
        self.assertEqual(self.record.call_args_list, [
            call(self.client, ORIGINAL), call(self.client, WRONG_ISBN),
            call(self.client, UNAVAILABLE), call(self.client, AVAILABLE),
        ])

    def test_get_respects_the_format_read_from_the_original_notice(self):
        self.record.return_value = page(ISBN)
        self.client.search.return_value = [book(WRONG_FORMAT, "azw3")]
        self.fetch.return_value = DownloadResult(1)
        with patch.object(downloads, "parse_info", return_value=book(ORIGINAL)):
            with self.assertRaisesRegex(RuntimeError, "format epub"):
                self.download()
        self.assertEqual(self.attempted(), [ORIGINAL])

    def test_lowercase_isbn10_check_digit_retries_the_equivalent_isbn13(self):
        original_page = SimpleNamespace(
            text='<a class="js-md5-codes-tabs-tab">ISBN-10 <span>0-8044-2957-x</span></a>',
            url=f"https://example.test/md5/{ORIGINAL}",
        )
        isbn13 = "9780804429573"
        self.record.side_effect = [original_page, page(isbn13)]
        self.client.search.return_value = [book(AVAILABLE)]
        self.fetch.side_effect = [DownloadResult(status) for status in (1, 0)]

        self.assertEqual(self.download(selected_format="epub"), 0)
        self.client.search.assert_called_once_with(isbn13, ext="epub")
        self.assertEqual(self.attempted(), [ORIGINAL, AVAILABLE])

    def test_candidate_with_multiple_distinct_isbns_skips_to_unambiguous_copy(self):
        self.record.side_effect = [page(ISBN), page(ISBN, OTHER_ISBN), page(ISBN)]
        self.client.search.return_value = [book(WRONG_ISBN), book(AVAILABLE)]
        self.fetch.side_effect = [DownloadResult(status) for status in (1, 0)]

        self.assertEqual(self.download(selected_format="epub"), 0)
        self.assertEqual(self.attempted(), [ORIGINAL, AVAILABLE])
        self.assertEqual(self.record.call_args_list, [
            call(self.client, ORIGINAL), call(self.client, WRONG_ISBN), call(self.client, AVAILABLE),
        ])

    def test_explicit_format_works_without_a_readable_original_notice(self):
        self.record.side_effect = [httpx.ConnectError("offline"), page(ISBN)]
        self.client.search.return_value = [book(WRONG_FORMAT, "azw3"), book(AVAILABLE)]
        self.fetch.side_effect = [DownloadResult(status) for status in (1, 0)]

        self.assertEqual(self.download(isbn=ISBN, ext="epub"), 0)
        self.assertEqual(self.attempted(), [ORIGINAL, AVAILABLE])

    def test_missing_isbn_suggests_manually_selecting_another_copy(self):
        self.fetch.return_value = DownloadResult(1)
        self.record.return_value = page()
        with self.assertRaisesRegex(RuntimeError, "aucun ISBN.*biblio search"):
            self.download()
        self.client.search.assert_not_called()

    def test_ambiguous_isbn_lists_the_identifiers_and_requests_an_explicit_isbn(self):
        self.fetch.return_value = DownloadResult(1)
        self.record.return_value = page(ISBN, OTHER_ISBN)
        with self.assertRaisesRegex(RuntimeError, f"{OTHER_ISBN}, {ISBN}.*--isbn"):
            self.download()
        self.client.search.assert_not_called()

    def test_conflicting_explicit_isbn_is_rejected(self):
        self.fetch.return_value = DownloadResult(1)
        self.record.return_value = page(OTHER_ISBN)
        with self.assertRaisesRegex(RuntimeError, "ne correspond pas"):
            self.download(isbn=ISBN)
        self.client.search.assert_not_called()

    def test_candidate_metadata_network_failure_skips_to_next_copy(self):
        self.record.side_effect = [page(ISBN), httpx.ReadTimeout("unavailable"), page(ISBN)]
        self.client.search.return_value = [book(UNAVAILABLE), book(AVAILABLE)]
        self.fetch.side_effect = [DownloadResult(status) for status in (1, 0)]

        self.assertEqual(self.download(selected_format="epub"), 0)
        self.assertEqual(self.attempted(), [ORIGINAL, AVAILABLE])

    def test_exact_md5_can_use_http_when_the_notice_has_no_isbn(self):
        original_page = page()
        self.record.return_value = original_page
        self.fetch.return_value = DownloadResult(1)
        fetch_http = self.enterContext(patch.object(downloads, "fetch_public_http", return_value=DownloadResult(0)))

        self.assertEqual(self.download(selected_format="epub"), 0)
        fetch_http.assert_called_once_with(self.client, self.directory, [(ORIGINAL, original_page, "epub")])
        self.client.search.assert_not_called()

    def test_original_remains_eligible_when_the_isbn_search_fails(self):
        original_page = page(ISBN)
        self.record.return_value = original_page
        self.fetch.return_value = DownloadResult(1)
        self.client.search.side_effect = httpx.ConnectError("catalogue unavailable")
        fetch_http = self.enterContext(patch.object(downloads, "fetch_public_http", return_value=DownloadResult(0)))

        self.assertEqual(self.download(selected_format="epub"), 0)
        fetch_http.assert_called_once_with(self.client, self.directory, [(ORIGINAL, original_page, "epub")])


class PublicHttpRegressionTests(unittest.TestCase):
    def test_sennett_pattern_keeps_the_edition_and_tries_another_public_server(self):
        # Le MD5 initial n’avait aucun ISBN. Les deux notices suivantes indiquaient
        # le bon ISBN, et le troisième serveur de la dernière copie a livré le fichier.
        isbn = "9782226473639"
        body = b"synthetic payload for the HTTP regression"
        available = hashlib.md5(body).hexdigest()
        records = {ORIGINAL: (), WRONG_ISBN: (OTHER_ISBN,), UNAVAILABLE: (isbn,), available: (isbn,)}
        requests = []

        def respond(request):
            path = request.url.path
            requests.append((request.url.host, path))
            if path.startswith("/md5/"):
                md5 = path.rsplit("/", 1)[-1]
                links = [
                    f"/fast_download/{md5}/0/0",
                    f"/slow_download/{WRONG_ISBN}/0/0",
                    f"https://elsewhere.test/slow_download/{md5}/0/0",
                ]
                links.extend(f"/slow_download/{md5}/0/{index}" for index in range(3))
                anchors = "".join(f'<a href="{link}" class="js-download-link">Partner server</a>' for link in links)
                return httpx.Response(200, text=f"<html>{page(*records[md5]).text}{anchors}</html>")
            if path == f"/slow_download/{available}/0/2":
                return httpx.Response(200, text='<html><a id="download" href="/file">Download now</a></html>')
            if path == f"/slow_download/{available}/0/0":
                return httpx.Response(200, content=b"unexpected bytes")
            if path == "/file":
                headers = {"Content-Disposition": 'attachment; filename="sennett.epub"'}
                return httpx.Response(200, content=body, headers=headers)
            return httpx.Response(403)

        directory = Path(self.enterContext(TemporaryDirectory()))
        existing = directory / "sennett.epub"
        existing.write_bytes(b"existing file")
        client = self.enterContext(Client(base_url="https://example.test", transport=httpx.MockTransport(respond)))
        candidates = [book(WRONG_ISBN), book(UNAVAILABLE), book(available)]
        search = self.enterContext(patch.object(client, "search", return_value=candidates))
        fetch = self.enterContext(patch.object(downloads, "fetch_copy", return_value=DownloadResult(1)))

        result = downloads.download(client, ORIGINAL, directory, {}, isbn=isbn, ext="epub")
        self.assertEqual(result.status, 0)
        self.assertEqual(result.md5, available)
        search.assert_called_once_with(isbn, ext="epub")
        self.assertEqual([args[0] for args, _ in fetch.call_args_list], [ORIGINAL, UNAVAILABLE, available])
        self.assertEqual(requests[4:], [
            ("example.test", f"/slow_download/{md5}/0/{index}")
            for index in range(3) for md5 in (UNAVAILABLE, available)
        ] + [("example.test", "/file")])
        saved = directory / f"sennett ({available[:8]}).epub"
        self.assertEqual(result.path, saved.resolve())
        self.assertEqual(saved.read_bytes(), body)
        self.assertEqual(existing.read_bytes(), b"existing file")
        self.assertEqual(set(directory.iterdir()), {existing, saved})
