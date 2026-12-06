from concurrent.futures import ThreadPoolExecutor
import hashlib
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest
from unittest.mock import patch

from biblio_cli._vendor import folio


PAYLOAD = b"test fixture for download storage"
MD5 = hashlib.md5(PAYLOAD).hexdigest()
URL = "https://example.test/fixture.epub"


class Response(BytesIO):
    def __init__(self, data=PAYLOAD, *, size=None, before_read=None):
        super().__init__(data)
        self.headers = {"Content-Length": str(len(data) if size is None else size)}
        self.before_read = before_read

    def read(self, size=-1):
        if self.before_read:
            callback, self.before_read = self.before_read, None
            callback()
        return super().read(size)


class StorageTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(TemporaryDirectory())
        self.destination = Path(directory)

    def download(self, name="book.epub", checksum=MD5):
        return folio.download(URL, str(self.destination), checksum, name)

    def test_existing_base_and_suffix_are_preserved(self):
        original = self.destination / "book.epub"
        suffix = self.destination / f"book ({MD5[:8]}).epub"
        original.write_bytes(b"first existing file")
        suffix.write_bytes(b"second existing file")

        with patch.object(folio, "fetch", return_value=Response()):
            saved = Path(self.download())

        self.assertEqual(saved.name, f"book ({MD5[:8]}-2).epub")
        self.assertEqual(saved.read_bytes(), PAYLOAD)
        self.assertEqual(original.read_bytes(), b"first existing file")
        self.assertEqual(suffix.read_bytes(), b"second existing file")
        self.assertEqual(set(self.destination.iterdir()), {original, suffix, saved})

    def test_existing_symlink_is_preserved(self):
        target = self.destination / "target.epub"
        target.write_bytes(b"existing target")
        link = self.destination / "book.epub"
        link.symlink_to(target)

        with patch.object(folio, "fetch", return_value=Response()):
            saved = Path(self.download())

        self.assertTrue(link.is_symlink())
        self.assertEqual(target.read_bytes(), b"existing target")
        self.assertEqual(saved.read_bytes(), PAYLOAD)

    def test_concurrent_downloads_use_distinct_temporary_and_final_files(self):
        start = Barrier(2, timeout=5)
        snapshots = []

        def before_read():
            start.wait()
            snapshots.append(tuple(self.destination.glob(".biblio-*.part")))
            start.wait()

        with patch.object(folio, "fetch", side_effect=lambda *args: Response(before_read=before_read)):
            with ThreadPoolExecutor(max_workers=2) as pool:
                futures = [pool.submit(self.download) for _ in range(2)]
                saved = [Path(future.result(timeout=10)) for future in futures]

        self.assertEqual([len(snapshot) for snapshot in snapshots], [2, 2])
        self.assertEqual({path.name for path in saved}, {"book.epub", f"book ({MD5[:8]}).epub"})
        self.assertTrue(all(path.read_bytes() == PAYLOAD for path in saved))
        self.assertEqual(set(self.destination.iterdir()), set(saved))

    def test_checksum_error_removes_the_temporary_file(self):
        with patch.object(folio, "fetch", return_value=Response(b"unexpected bytes")):
            self.assertIsNone(self.download())
        self.assertEqual(list(self.destination.iterdir()), [])

    def test_truncated_response_is_rejected(self):
        with patch.object(folio, "fetch", return_value=Response(size=len(PAYLOAD) + 1)):
            self.assertIsNone(self.download())
        self.assertEqual(list(self.destination.iterdir()), [])

    def test_network_failure_during_transfer_removes_partial_file(self):
        class InterruptedResponse(Response):
            def read(self, size=-1):
                if self.tell():
                    raise TimeoutError("connection interrupted")
                return super().read(size)

        with patch.object(folio, "fetch", return_value=InterruptedResponse()):
            with self.assertRaises(TimeoutError):
                self.download()
        self.assertEqual(list(self.destination.iterdir()), [])
