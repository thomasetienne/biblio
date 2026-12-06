from types import SimpleNamespace
import unittest
from unittest.mock import Mock

import httpx

from biblio_cli.catalogue import canonical_isbn, record_isbns, record_page


class CatalogueTests(unittest.TestCase):
    def test_isbn10_and_isbn13_normalize_to_the_same_value(self):
        self.assertEqual(canonical_isbn("1-4921-8074-2"), "9781492180746")
        self.assertEqual(canonical_isbn("978-1-4921-8074-6"), "9781492180746")
        self.assertEqual(canonical_isbn("0-8044-2957-x"), "9780804429573")

    def test_invalid_isbns_are_rejected(self):
        for value in ("", "1492180743", "9781492180745", "978149218074X", "978149218074６"):
            with self.subTest(value=value):
                self.assertIsNone(canonical_isbn(value))

    def test_only_structured_record_identifiers_count(self):
        html = """
        <p>See also ISBN-13 9781292208404</p>
        <a class="js-md5-codes-tabs-tab">ISBN-10 <span>1-4921-8074-2</span></a>
        <a class="js-md5-codes-tabs-tab">ISBN-13 <span>978-1-4921-8074-6</span></a>
        <a class="js-md5-codes-tabs-tab">ISBN-13 9781492180745</a>
        """
        self.assertEqual(record_isbns(html), {"9781492180746"})

    def test_redirect_to_another_record_is_rejected(self):
        md5 = "1" * 32
        other_md5 = "2" * 32
        client = Mock()
        client.page.return_value = SimpleNamespace(url=httpx.URL(f"https://example.test/md5/{other_md5}"))
        with self.assertRaisesRegex(RuntimeError, "introuvable"):
            record_page(client, md5)
