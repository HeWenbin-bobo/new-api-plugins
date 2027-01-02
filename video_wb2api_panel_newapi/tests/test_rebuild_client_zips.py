import tempfile
import unittest
import zipfile
from pathlib import Path

from docker import rebuild_client_zips


class DeterministicZipTests(unittest.TestCase):
    def test_two_builds_of_identical_content_are_byte_identical(self):
        entries = [("README.md", b"hello\n"), ("scripts/generate.py", bytes(range(64)))]
        with tempfile.TemporaryDirectory() as workspace:
            first = Path(workspace) / "first.zip"
            second = Path(workspace) / "second.zip"
            rebuild_client_zips.write_deterministic_zip(first, entries)
            rebuild_client_zips.write_deterministic_zip(second, entries)
            self.assertEqual(first.read_bytes(), second.read_bytes())

    def test_entries_use_fixed_timestamp_and_deflate(self):
        with tempfile.TemporaryDirectory() as workspace:
            target = Path(workspace) / "fixed.zip"
            rebuild_client_zips.write_deterministic_zip(target, [("a.txt", b"x" * 4096)])
            with zipfile.ZipFile(target) as archive:
                self.assertEqual(archive.testzip(), None)
                info = archive.getinfo("a.txt")
                self.assertEqual((1980, 1, 1, 0, 0, 0), info.date_time)
                self.assertEqual(zipfile.ZIP_DEFLATED, info.compress_type)
                self.assertEqual(b"x" * 4096, archive.read("a.txt"))

    def test_entry_order_and_names_are_preserved(self):
        with tempfile.TemporaryDirectory() as workspace:
            target = Path(workspace) / "ordered.zip"
            entries = [("z.txt", b"z"), ("a/b.txt", b"b"), ("m.txt", b"m")]
            rebuild_client_zips.write_deterministic_zip(target, entries)
            with zipfile.ZipFile(target) as archive:
                self.assertEqual([name for name, _ in entries], archive.namelist())


if __name__ == "__main__":
    unittest.main()
