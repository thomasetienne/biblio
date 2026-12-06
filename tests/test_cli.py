from io import StringIO
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from biblio_cli import cli


class CliTests(unittest.TestCase):
    def test_bare_search_prompts_and_downloads_anonymously(self):
        md5 = "1" * 32
        client = self.enterContext(patch.object(cli, "Client")).return_value.__enter__.return_value
        client.search.return_value = [
            SimpleNamespace(md5=md5, title="Test book", author="Author", language="en", format="epub", size="1 MB")
        ]
        download = self.enterContext(patch.object(cli, "download", return_value=0))
        self.enterContext(patch("builtins.input", side_effect=["Test book", "1"]))
        self.enterContext(patch("sys.stdout", new_callable=StringIO))
        self.enterContext(patch.dict("os.environ", {"AA_KEY": "unused", "ANNA_COOKIES": "unused"}))

        self.assertEqual(cli.main(["search"]), 0)
        client.search.assert_called_once_with("Test book", lang=None, ext=None, sort="", page=1)
        args, kwargs = download.call_args
        self.assertEqual(args[:3], (client, md5, Path.home() / "Downloads"))
        self.assertFalse({"AA_KEY", "ANNA_COOKIES"} & args[3].keys())
        self.assertEqual(kwargs["selected_format"], "epub")
