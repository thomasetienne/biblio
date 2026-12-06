from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch

import httpx

from biblio_cli import downloads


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
        self.directory = Path(self.enterContext(TemporaryDirectory()))
        self.client = Mock()
        self.env = {}
        self.fetch = self.enterContext(patch.object(downloads, "fetch_copy"))
        self.record = self.enterContext(patch.object(downloads, "record_page"))

    def download(self, **kwargs):
        return downloads.download(self.client, ORIGINAL, self.directory, self.env, **kwargs)

    def attempted(self):
        return [args[0] for args, _ in self.fetch.call_args_list]

    def test_direct_success_skips_catalogue_fallback(self):
        self.fetch.return_value = 0
        self.assertEqual(self.download(), 0)
        self.client.search.assert_not_called()
        self.record.assert_not_called()

    def test_interrupted_transfer_stops_fallback(self):
        self.fetch.return_value = 130
        self.assertEqual(self.download(), 130)
        self.client.search.assert_not_called()

    def test_tries_verified_copies_sequentially_in_the_selected_format(self):
        records = {ORIGINAL: page(ISBN), WRONG_ISBN: page(OTHER_ISBN), UNAVAILABLE: page(ISBN), AVAILABLE: page(ISBN)}
        self.record.side_effect = lambda client, md5: records[md5]
        self.client.search.return_value = [
            book(ORIGINAL), book(WRONG_ISBN), book(WRONG_FORMAT, "azw3"),
            book(UNAVAILABLE), book(UNAVAILABLE), book(AVAILABLE),
        ]
        self.fetch.side_effect = [1, 1, 0]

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
        self.fetch.return_value = 1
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
        self.fetch.side_effect = [1, 0]

        self.assertEqual(self.download(selected_format="epub"), 0)
        self.client.search.assert_called_once_with(isbn13, ext="epub")
        self.assertEqual(self.attempted(), [ORIGINAL, AVAILABLE])

    def test_candidate_with_multiple_distinct_isbns_skips_to_unambiguous_copy(self):
        self.record.side_effect = [page(ISBN), page(ISBN, OTHER_ISBN), page(ISBN)]
        self.client.search.return_value = [book(WRONG_ISBN), book(AVAILABLE)]
        self.fetch.side_effect = [1, 0]

        self.assertEqual(self.download(selected_format="epub"), 0)
        self.assertEqual(self.attempted(), [ORIGINAL, AVAILABLE])
        self.assertEqual(self.record.call_args_list, [
            call(self.client, ORIGINAL), call(self.client, WRONG_ISBN), call(self.client, AVAILABLE),
        ])

    def test_explicit_format_works_without_a_readable_original_notice(self):
        self.record.side_effect = [httpx.ConnectError("offline"), page(ISBN)]
        self.client.search.return_value = [book(WRONG_FORMAT, "azw3"), book(AVAILABLE)]
        self.fetch.side_effect = [1, 0]

        self.assertEqual(self.download(isbn=ISBN, ext="epub"), 0)
        self.assertEqual(self.attempted(), [ORIGINAL, AVAILABLE])

    def test_missing_isbn_suggests_manually_selecting_another_copy(self):
        self.fetch.return_value = 1
        self.record.return_value = page()
        with self.assertRaisesRegex(RuntimeError, "aucun ISBN.*biblio search"):
            self.download()
        self.client.search.assert_not_called()

    def test_ambiguous_isbn_lists_the_identifiers_and_requests_an_explicit_isbn(self):
        self.fetch.return_value = 1
        self.record.return_value = page(ISBN, OTHER_ISBN)
        with self.assertRaisesRegex(RuntimeError, f"{OTHER_ISBN}, {ISBN}.*--isbn"):
            self.download()
        self.client.search.assert_not_called()

    def test_conflicting_explicit_isbn_is_rejected(self):
        self.fetch.return_value = 1
        self.record.return_value = page(OTHER_ISBN)
        with self.assertRaisesRegex(RuntimeError, "ne correspond pas"):
            self.download(isbn=ISBN)
        self.client.search.assert_not_called()

    def test_candidate_metadata_network_failure_skips_to_next_copy(self):
        self.record.side_effect = [page(ISBN), httpx.ReadTimeout("unavailable"), page(ISBN)]
        self.client.search.return_value = [book(UNAVAILABLE), book(AVAILABLE)]
        self.fetch.side_effect = [1, 0]

        self.assertEqual(self.download(selected_format="epub"), 0)
        self.assertEqual(self.attempted(), [ORIGINAL, AVAILABLE])
