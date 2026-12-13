"""Regression tests for audit point 2 (path traversal via forge asset names)."""
import os
import shutil
import tempfile
import unittest
from unittest import mock

from tests.base import setup_test_data

setup_test_data()

from infrastructure.api.forge_api import ForgeApi, sanitize_asset_name  # noqa: E402
from infrastructure.api.gitlab_api import GitlabApi  # noqa: E402
from infrastructure.service import forge_install_service  # noqa: E402


class SanitizeAssetNameTest(unittest.TestCase):
    def test_rejects_path_traversal_and_separators(self):
        for name in [
            "../../evil.flatpak",
            "a/b.flatpak",
            "foo/../bar.flatpak",
            "..",
            ".",
            "x\\y.flatpak",
        ]:
            self.assertIsNone(sanitize_asset_name(name), name)

    def test_rejects_absolute_paths(self):
        self.assertIsNone(sanitize_asset_name("/etc/passwd"))

    def test_rejects_empty_and_non_string(self):
        for name in ["", None, 42]:
            self.assertIsNone(sanitize_asset_name(name))

    def test_accepts_normal_names(self):
        for name in ["app.flatpak", "MyApp-1.2_x86_64.flatpak"]:
            self.assertEqual(sanitize_asset_name(name), name)


class GitlabAssetExtractionTest(unittest.TestCase):
    def setUp(self):
        self.api = GitlabApi()

    def test_traversal_link_name_rejected(self):
        release = {
            "tag_name": "v1",
            "description": "",
            "assets": {
                "links": [
                    {
                        "name": "../../evil.flatpak",
                        "url": "https://gitlab.com/o/r/evil.flatpak",
                    }
                ]
            },
        }
        self.assertIsNone(self.api._extract_flatpak_asset(release, "o", "r"))

    def test_encoded_upload_traversal_rejected(self):
        # %2F becomes / again after unquote — must be sanitized after decoding.
        release = {
            "tag_name": "v1",
            "assets": {"links": []},
            "description": "[bundle](/uploads/abc%2F..%2F..%2Fevil.flatpak)",
        }
        self.assertIsNone(self.api._extract_flatpak_asset(release, "o", "r"))

    def test_normal_asset_still_accepted(self):
        release = {
            "tag_name": "v1",
            "description": "",
            "assets": {
                "links": [
                    {"name": "app.flatpak", "url": "https://gitlab.com/o/r/app.flatpak"}
                ]
            },
        }
        info = self.api._extract_flatpak_asset(release, "o", "r")
        self.assertIsNotNone(info)
        self.assertEqual(info["asset_name"], "app.flatpak")


class GithubShapedAssetExtractionTest(unittest.TestCase):
    def test_traversal_asset_name_rejected(self):
        # Base extractor shared by GitHub and Gitea/Forgejo.
        release = {
            "tag_name": "v1",
            "assets": [
                {
                    "name": "../../evil.flatpak",
                    "browser_download_url": "https://github.com/o/r/evil.flatpak",
                }
            ],
        }
        self.assertIsNone(ForgeApi()._extract_flatpak_asset(release, "o", "r"))


class ForgeInstallServiceTest(unittest.TestCase):
    def setUp(self):
        self.tmp_cache = tempfile.mkdtemp(prefix="efp-cache-test-")
        self.addCleanup(shutil.rmtree, self.tmp_cache, ignore_errors=True)
        self.fake_api = mock.Mock()
        self.fake_api.NAME = "GitHub"

    def _install(self, release_info):
        lines = []
        with mock.patch.object(
            forge_install_service,
            "parse_forge_url",
            return_value=(self.fake_api, "o", "r"),
        ), mock.patch.object(
            forge_install_service.GLib,
            "get_user_cache_dir",
            return_value=self.tmp_cache,
        ):
            ok = forge_install_service.install_latest_forge_flatpak(
                "https://github.com/o/r", "--user", lines.append, release_info
            )
        return ok, lines

    def test_unsafe_cached_asset_name_aborts_before_download(self):
        # release_info can come from the SQLite release cache: even a
        # previously stored malicious name must never reach the filesystem.
        ok, _lines = self._install(
            {
                "asset_name": "../../evil.flatpak",
                "download_url": "https://example.com/evil.flatpak",
                "tag_name": "v1",
            }
        )
        self.assertFalse(ok)
        self.fake_api.download_asset.assert_not_called()

    def test_safe_asset_name_downloads_inside_cache_dir(self):
        self.fake_api.download_asset.return_value = False
        ok, _lines = self._install(
            {
                "asset_name": "app.flatpak",
                "download_url": "https://example.com/app.flatpak",
                "tag_name": "v1",
            }
        )
        self.assertFalse(ok)  # download mocked as failed
        self.fake_api.download_asset.assert_called_once()
        dest = self.fake_api.download_asset.call_args[0][1]
        self.assertEqual(os.path.basename(dest), "app.flatpak")
        self.assertTrue(dest.startswith(self.tmp_cache))


if __name__ == "__main__":
    unittest.main()