from io import StringIO
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from biblio_cli import cli


RECORD = {
    "title": "Test book",
    "author": "Author",
    "language": "en",
    "format": "epub",
    "size": "",
    "md5": "",
    "source_id": "gutenberg:41510",
    "source": "gutenberg",
    "url": "https://www.gutenberg.org/ebooks/41510",
    "access": "candidate",
}


class CliTests(unittest.TestCase):
    def test_bare_search_prompts_and_downloads_selected_source(self):
        lookup = self.enterContext(
            patch.object(
                cli, "search_books", return_value={"books": [RECORD], "sources": []}
            )
        )
        save = self.enterContext(
            patch.object(cli, "download_open", return_value=cli.DownloadResult(0))
        )
        self.enterContext(patch("builtins.input", side_effect=["Test book", "1"]))
        self.enterContext(patch("sys.stdout", new_callable=StringIO))
        self.assertEqual(cli.main(["search"]), 0)
        lookup.assert_called_once_with(
            "Test book", lang=None, ext=None, sort="relevance", limit=10, provider="all"
        )
        save.assert_called_once_with(
            "gutenberg:41510", Path.home() / "Downloads", isbn=None, ext="epub"
        )

    def test_json_preserves_array_and_details_exposes_status(self):
        result = {
            "books": [RECORD],
            "sources": [{"source": "openlibrary", "status": "ok"}],
        }
        self.enterContext(patch.object(cli, "search_books", return_value=result))
        stdout = self.enterContext(patch("sys.stdout", new_callable=StringIO))
        self.assertEqual(cli.main(["search", "Title", "--json"]), 0)
        self.assertEqual(json.loads(stdout.getvalue()), [RECORD])
        stdout.seek(0)
        stdout.truncate()
        self.assertEqual(cli.main(["search", "Title", "--details"]), 0)
        self.assertEqual(json.loads(stdout.getvalue()), result)

    def test_empty_and_unavailable_have_different_exit_status(self):
        lookup = self.enterContext(patch.object(cli, "search_books"))
        stdout = self.enterContext(patch("sys.stdout", new_callable=StringIO))
        stderr = self.enterContext(patch("sys.stderr", new_callable=StringIO))
        lookup.return_value = {
            "books": [],
            "sources": [{"source": "openlibrary", "status": "ok"}],
        }
        self.assertEqual(cli.main(["search", "Title", "--json"]), 0)
        self.assertEqual(json.loads(stdout.getvalue()), [])
        lookup.return_value = {
            "books": [],
            "sources": [{"source": "openlibrary", "status": "timeout"}],
        }
        self.assertEqual(cli.main(["search", "Title", "--json"]), 1)
        self.assertIn("timeout", stderr.getvalue())

    def test_json_rejects_missing_query_and_download(self):
        search = self.enterContext(patch.object(cli, "search_books"))
        self.enterContext(patch("sys.stderr", new_callable=StringIO))
        for args in (["--json"], [" ", "--json"], ["Title", "--json", "--download"]):
            with self.subTest(args=args), self.assertRaises(SystemExit):
                cli.main(["search", *args])
        search.assert_not_called()
