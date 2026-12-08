from io import StringIO
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import httpx

from biblio_cli import cli


class CliTests(unittest.TestCase):
    def test_bare_search_prompts_and_downloads_anonymously(self):
        md5 = "1" * 32
        client = self.enterContext(patch.object(cli, "catalogue_client")).return_value.__enter__.return_value
        client.search.return_value = [
            SimpleNamespace(md5=md5, title="Test book", author="Author", language="en", format="epub", size="1 MB")
        ]
        download = self.enterContext(patch.object(cli, "download", return_value=cli.DownloadResult(0)))
        self.enterContext(patch("builtins.input", side_effect=["Test book", "1"]))
        self.enterContext(patch("sys.stdout", new_callable=StringIO))
        self.enterContext(patch.dict("os.environ", {"AA_KEY": "unused", "ANNA_COOKIES": "unused"}))

        self.assertEqual(cli.main(["search"]), 0)
        client.search.assert_called_once_with("Test book", lang=None, ext=None, sort="", page=1)
        args, kwargs = download.call_args
        self.assertEqual(args[:3], (client, md5, Path.home() / "Downloads"))
        self.assertFalse({"AA_KEY", "ANNA_COOKIES"} & args[3].keys())
        self.assertEqual(kwargs["selected_format"], "epub")

    def test_json_search_emits_only_filtered_and_limited_records(self):
        expected = {
            "title": "Germinal", "author": "Émile Zola", "language": "fr",
            "format": "epub", "size": "1 MB", "md5": "1" * 32,
        }
        client = self.enterContext(patch.object(cli, "catalogue_client")).return_value.__enter__.return_value
        client.search.return_value = [
            SimpleNamespace(**(expected | {"md5": "invalid"})),
            SimpleNamespace(**(expected | {"format": "pdf"})),
            SimpleNamespace(**expected),
            SimpleNamespace(**(expected | {"md5": "2" * 32})),
        ]
        stdout = self.enterContext(patch("sys.stdout", new_callable=StringIO))
        stderr = self.enterContext(patch("sys.stderr", new_callable=StringIO))
        prompt = self.enterContext(patch("builtins.input"))

        self.assertEqual(cli.main(["search", "Germinal", "--json", "--ext", "epub", "--limit", "1"]), 0)
        self.assertEqual(json.loads(stdout.getvalue()), [expected])
        self.assertEqual(stderr.getvalue(), "")
        prompt.assert_not_called()

    def test_json_search_returns_an_empty_array_for_no_matches(self):
        client = self.enterContext(patch.object(cli, "catalogue_client")).return_value.__enter__.return_value
        client.search.return_value = []
        stdout = self.enterContext(patch("sys.stdout", new_callable=StringIO))
        stderr = self.enterContext(patch("sys.stderr", new_callable=StringIO))

        self.assertEqual(cli.main(["search", "Absent title", "--json"]), 0)
        self.assertEqual(json.loads(stdout.getvalue()), [])
        self.assertEqual(stderr.getvalue(), "")

    def test_json_search_rejects_missing_query_and_download(self):
        client = self.enterContext(patch.object(cli, "catalogue_client"))
        prompt = self.enterContext(patch("builtins.input"))
        self.enterContext(patch("sys.stderr", new_callable=StringIO))
        for args in (["--json"], [" ", "--json"], ["Title", "--json", "--download"]):
            with self.subTest(args=args):
                with self.assertRaises(SystemExit) as error:
                    cli.main(["search", *args])
                self.assertEqual(error.exception.code, 2)
        client.assert_not_called()
        prompt.assert_not_called()

    def test_json_search_reports_network_errors_only_on_stderr(self):
        client = self.enterContext(patch.object(cli, "catalogue_client")).return_value.__enter__.return_value
        client.search.side_effect = httpx.ConnectError("offline")
        self.enterContext(patch("sys.argv", ["biblio", "search", "Title", "--json"]))
        stdout = self.enterContext(patch("sys.stdout", new_callable=StringIO))
        stderr = self.enterContext(patch("sys.stderr", new_callable=StringIO))

        self.assertEqual(cli.entrypoint(), 1)
        self.assertEqual(stdout.getvalue(), "")
        self.assertIn("offline", stderr.getvalue())
