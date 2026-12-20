"""SystemApi file operations: guarded downloads (Content-Length check, tmp
cleanup), zip extraction safety, copy/chmod helpers."""
import io
import os
import shutil
import tempfile
import unittest
import zipfile
from unittest import mock

from tests.base import setup_test_data

setup_test_data()

from infrastructure.api.system_api import SystemApi  # noqa: E402


class _FakeResponse:
    """urlopen() response: readable stream + headers, context manager
    returning itself (like http.client.HTTPResponse)."""

    def __init__(self, payload: bytes, content_length=None):
        self._stream = io.BytesIO(payload)
        self.headers = {}
        if content_length is not None:
            self.headers["Content-Length"] = str(content_length)

    def read(self, size=-1):
        return self._stream.read(size)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class DownloadRemoteFileTest(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.mkdtemp(prefix="efp-sysapi-test-")
        self.addCleanup(shutil.rmtree, self.tmp_dir, ignore_errors=True)
        self.dest = os.path.join(self.tmp_dir, "icon.png")
        self.api = SystemApi()

    def _download(self, url, response=None, side_effect=None):
        with mock.patch(
            "urllib.request.urlopen", return_value=response, side_effect=side_effect
        ):
            return self.api.download_remote_file_to(url, self.dest)

    def test_success_writes_file_no_part_leftover(self):
        ok = self._download("https://x/i.png", response=_FakeResponse(b"png", 3))
        self.assertTrue(ok)
        with open(self.dest, "rb") as f:
            self.assertEqual(f.read(), b"png")
        self.assertEqual(os.listdir(self.tmp_dir), ["icon.png"])

    def test_truncated_download_rejected_and_cleaned(self):
        # Content-Length announces 100 bytes but only 3 arrive.
        ok = self._download("https://x/i.png", response=_FakeResponse(b"png", 100))
        self.assertFalse(ok)
        self.assertFalse(os.path.exists(self.dest))
        self.assertEqual(os.listdir(self.tmp_dir), [])

    def test_no_content_length_accepted(self):
        ok = self._download("https://x/i.png", response=_FakeResponse(b"png"))
        self.assertTrue(ok)

    def test_network_error_returns_false(self):
        ok = self._download("https://x/i.png", side_effect=OSError("offline"))
        self.assertFalse(ok)
        self.assertFalse(os.path.exists(self.dest))
        self.assertEqual(os.listdir(self.tmp_dir), [])

    def test_empty_url_returns_false(self):
        self.assertFalse(self._download(""))


class UnzipArchiveTest(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.mkdtemp(prefix="efp-unzip-test-")
        self.addCleanup(shutil.rmtree, self.tmp_dir, ignore_errors=True)
        self.api = SystemApi()

    def _make_zip(self, entries: dict) -> str:
        zip_path = os.path.join(self.tmp_dir, "a.zip")
        with zipfile.ZipFile(zip_path, "w") as z:
            for name, content in entries.items():
                z.writestr(name, content)
        return zip_path

    def test_normal_extraction(self):
        zip_path = self._make_zip({"icons/a.png": "A", "b.png": "B"})
        target = os.path.join(self.tmp_dir, "out")
        self.api.unzip_archive_to(zip_path, target)
        self.assertTrue(os.path.isfile(os.path.join(target, "icons", "a.png")))
        self.assertTrue(os.path.isfile(os.path.join(target, "b.png")))

    def test_parent_traversal_entry_cannot_escape(self):
        # zipfile.extractall strips ".." components (stdlib sanitization) —
        # lock that guarantee in so a future switch to a manual extractor
        # can't silently reintroduce zip-slip.
        zip_path = self._make_zip({"../evil.png": "X", "ok.png": "Y"})
        target = os.path.join(self.tmp_dir, "out")
        self.api.unzip_archive_to(zip_path, target)
        self.assertFalse(os.path.exists(os.path.join(self.tmp_dir, "evil.png")))
        self.assertTrue(os.path.isfile(os.path.join(target, "ok.png")))


class FileHelpersTest(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.mkdtemp(prefix="efp-helpers-test-")
        self.addCleanup(shutil.rmtree, self.tmp_dir, ignore_errors=True)
        self.api = SystemApi()

    def test_copy_file_sets_user_only_permissions(self):
        src = os.path.join(self.tmp_dir, "src.json")
        dst = os.path.join(self.tmp_dir, "dst.json")
        with open(src, "w") as f:
            f.write("{}")
        os.chmod(src, 0o644)
        self.api.copy_file(src, dst)
        self.assertEqual(os.stat(dst).st_mode & 0o777, 0o600)
        # Overwriting an existing read-only-ish destination works too.
        self.api.copy_file(src, dst)
        self.assertEqual(os.stat(dst).st_mode & 0o777, 0o600)

    def test_make_tree_writable(self):
        sub = os.path.join(self.tmp_dir, "tree", "sub")
        os.makedirs(sub)
        f = os.path.join(sub, "f.db")
        with open(f, "w") as fh:
            fh.write("x")
        os.chmod(f, 0o444)
        self.api.make_tree_writable(os.path.join(self.tmp_dir, "tree"))
        self.assertEqual(os.stat(f).st_mode & 0o777, 0o600)
        self.assertEqual(os.stat(sub).st_mode & 0o777, 0o700)

    def test_get_file_list_lowercases(self):
        for name in ["Org.Test.App.json", "readme.TXT"]:
            with open(os.path.join(self.tmp_dir, name), "w") as f:
                f.write("")
        self.assertEqual(
            sorted(self.api.get_file_list(self.tmp_dir)),
            ["org.test.app.json", "readme.txt"],
        )

    def test_read_json_roundtrip(self):
        path = os.path.join(self.tmp_dir, "obj.json")
        self.api.write_json_file(path, {"a": [1, 2]})
        self.assertEqual(self.api.read_json_file_obj(path), {"a": [1, 2]})
        self.assertEqual(self.api.read_json_file_obj_list(path), {"a": [1, 2]})


if __name__ == "__main__":
    unittest.main()


def _png(pixels: bytes, level: int) -> bytes:
    import struct
    import zlib

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    ihdr = struct.pack(">IIBBBBB", 1, 1, 8, 6, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", zlib.compress(b"\x00" + pixels, level)) + chunk(b"IEND", b""))


class ReplaceFileIfChangedTest(unittest.TestCase):
    """Refreshed icons re-encoded by Flathub must not rewrite the tracked PNG."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.path = os.path.join(self.dir, "icon.png")
        self.new = self.path + ".new"
        with open(self.path, "wb") as f:
            f.write(_png(b"\x01\x02\x03\x04", 9))

    def _write_new(self, data):
        with open(self.new, "wb") as f:
            f.write(data)

    def test_same_pixels_other_encoding_kept(self):
        before = open(self.path, "rb").read()
        self._write_new(_png(b"\x01\x02\x03\x04", 0))
        self.assertFalse(SystemApi().replace_file_if_changed(self.new, self.path))
        self.assertEqual(open(self.path, "rb").read(), before)
        self.assertFalse(os.path.exists(self.new))

    def test_changed_pixels_replaced(self):
        data = _png(b"\x09\x02\x03\x04", 9)
        self._write_new(data)
        self.assertTrue(SystemApi().replace_file_if_changed(self.new, self.path))
        self.assertEqual(open(self.path, "rb").read(), data)
