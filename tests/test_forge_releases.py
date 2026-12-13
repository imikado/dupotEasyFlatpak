"""Release selection logic shared by all forges (forge_api) + GitLab
upload-link handling + download_asset validation."""
import io
import os
import shutil
import tempfile
import unittest
from unittest import mock

from tests.base import setup_test_data

setup_test_data()

from infrastructure.api.forge_api import ForgeApi  # noqa: E402
from infrastructure.api.github_api import GithubApi  # noqa: E402
from infrastructure.api.gitlab_api import GitlabApi  # noqa: E402


def _gh_release(tag, asset_names=(), prerelease=False, draft=False, body=""):
    return {
        "tag_name": tag,
        "prerelease": prerelease,
        "draft": draft,
        "body": body,
        "assets": [
            {"name": name, "browser_download_url": f"https://example.com/{name}"}
            for name in asset_names
        ],
    }


class FetchLatestReleaseTest(unittest.TestCase):
    def setUp(self):
        self.api = GithubApi()

    def _fetch(self, releases):
        with mock.patch.object(self.api, "_list_releases", return_value=releases):
            return self.api.fetch_latest_release_flatpak_asset("o", "r")

    def test_first_release_with_flatpak_asset_wins(self):
        reachable, info = self._fetch(
            [
                _gh_release("v3", ["notes.txt"]),
                _gh_release("v2", ["app.flatpak"]),
                _gh_release("v1", ["app.flatpak"]),
            ]
        )
        self.assertTrue(reachable)
        self.assertEqual(info["tag_name"], "v2")
        self.assertEqual(info["newer_tags"], ["v3"])

    def test_prerelease_and_draft_skipped_but_listed_as_newer(self):
        reachable, info = self._fetch(
            [
                _gh_release("v4-beta", ["app.flatpak"], prerelease=True),
                _gh_release("v3-draft", ["app.flatpak"], draft=True),
                _gh_release("v2", ["app.flatpak"]),
            ]
        )
        self.assertTrue(reachable)
        self.assertEqual(info["tag_name"], "v2")
        self.assertEqual(info["newer_tags"], ["v4-beta", "v3-draft"])

    def test_no_flatpak_release_is_reachable_but_none(self):
        reachable, info = self._fetch([_gh_release("v1", ["source.tar.gz"])])
        self.assertTrue(reachable)
        self.assertIsNone(info)

    def test_api_error_is_unreachable(self):
        reachable, info = self._fetch(None)
        self.assertFalse(reachable)
        self.assertIsNone(info)

    def test_empty_release_list(self):
        reachable, info = self._fetch([])
        self.assertTrue(reachable)
        self.assertIsNone(info)

    def test_gitlab_upcoming_release_is_prerelease(self):
        api = GitlabApi()
        releases = [
            {"tag_name": "v2", "upcoming_release": True, "description": "[a.flatpak](/uploads/x/a.flatpak)"},
            {"tag_name": "v1", "description": "[a.flatpak](/uploads/x/a.flatpak)"},
        ]
        with mock.patch.object(api, "_list_releases", return_value=releases):
            reachable, info = api.fetch_latest_release_flatpak_asset("o", "r")
        self.assertTrue(reachable)
        self.assertEqual(info["tag_name"], "v1")
        self.assertEqual(info["newer_tags"], ["v2"])


class PickFlatpakAssetTest(unittest.TestCase):
    def _pick(self, names, machine):
        candidates = [(n, f"https://example.com/{n}") for n in names]
        with mock.patch("infrastructure.api.forge_api.platform.machine", return_value=machine):
            return ForgeApi._pick_flatpak_asset(candidates)

    def test_own_arch_preferred(self):
        picked = self._pick(["app-aarch64.flatpak", "app-x86_64.flatpak"], "x86_64")
        self.assertEqual(picked[0], "app-x86_64.flatpak")

    def test_arch_aliases(self):
        picked = self._pick(["app-arm64.flatpak", "app-amd64.flatpak"], "x86_64")
        self.assertEqual(picked[0], "app-amd64.flatpak")
        picked = self._pick(["app-amd64.flatpak", "app-arm64.flatpak"], "aarch64")
        self.assertEqual(picked[0], "app-arm64.flatpak")

    def test_other_arch_skipped_neutral_fallback(self):
        picked = self._pick(["app-aarch64.flatpak", "app.flatpak"], "x86_64")
        self.assertEqual(picked[0], "app.flatpak")

    def test_all_other_arch_returns_none(self):
        self.assertIsNone(self._pick(["app-aarch64.flatpak", "app-arm64.flatpak"], "x86_64"))

    def test_empty_candidates(self):
        self.assertIsNone(ForgeApi._pick_flatpak_asset([]))

    def test_alias_not_matched_inside_word(self):
        # "x64" must not match inside "max64tools"
        picked = self._pick(["max64tools.flatpak", "app-x64.flatpak"], "x86_64")
        self.assertEqual(picked[0], "app-x64.flatpak")


class BuildReleaseInfoTest(unittest.TestCase):
    def test_summary_first_non_empty_line_strips_hashes(self):
        info = ForgeApi._build_release_info("v1", "a.flatpak", "u", "\n\n## Highlights\nmore")
        self.assertEqual(info["summary"], "Highlights")

    def test_summary_truncated_to_100_chars(self):
        info = ForgeApi._build_release_info("v1", "a.flatpak", "u", "x" * 300)
        self.assertEqual(len(info["summary"]), 100)
        self.assertTrue(info["summary"].endswith("…"))

    def test_empty_body(self):
        info = ForgeApi._build_release_info("v1", "a.flatpak", "u", None)
        self.assertEqual(info["summary"], "")
        self.assertEqual(info["body"], "")


class GitlabUploadLinksTest(unittest.TestCase):
    def setUp(self):
        self.api = GitlabApi()

    def test_relative_upload_resolved_against_project(self):
        release = {
            "tag_name": "v1",
            "description": "[bundle](/uploads/abc/app.flatpak)",
            "assets": {"links": []},
        }
        info = self.api._extract_flatpak_asset(release, "group/sub", "proj")
        self.assertEqual(
            info["download_url"], "https://gitlab.com/group/sub/proj/uploads/abc/app.flatpak"
        )
        self.assertEqual(info["asset_name"], "app.flatpak")

    def test_asset_links_preferred_over_uploads(self):
        release = {
            "tag_name": "v1",
            "description": "[other](/uploads/abc/other.flatpak)",
            "assets": {
                "links": [
                    {"name": "linked.flatpak", "direct_asset_url": "https://gitlab.com/x/linked.flatpak"}
                ]
            },
        }
        info = self.api._extract_flatpak_asset(release, "o", "r")
        self.assertEqual(info["asset_name"], "linked.flatpak")

    def test_link_name_without_extension_falls_back_to_url(self):
        release = {
            "tag_name": "v1",
            "description": "",
            "assets": {"links": [{"name": "Linux bundle", "url": "https://gitlab.com/x/app.flatpak"}]},
        }
        info = self.api._extract_flatpak_asset(release, "o", "r")
        self.assertEqual(info["asset_name"], "app.flatpak")


class DownloadAssetTest(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.mkdtemp(prefix="efp-dl-test-")
        self.addCleanup(shutil.rmtree, self.tmp_dir, ignore_errors=True)
        self.dest = os.path.join(self.tmp_dir, "app.flatpak")
        self.api = GithubApi()

    def _download(self, url, response=None, side_effect=None):
        with mock.patch(
            "infrastructure.api.forge_api.urllib.request.urlopen",
            return_value=response,
            side_effect=side_effect,
        ):
            return self.api.download_asset(url, self.dest)

    def test_empty_url_is_failure(self):
        self.assertFalse(self._download(""))
        self.assertFalse(os.path.exists(self.dest))

    def test_success_writes_content(self):
        response = mock.MagicMock()
        response.__enter__.return_value = io.BytesIO(b"bundle-bytes")
        self.assertTrue(self._download("https://example.com/a.flatpak", response=response))
        with open(self.dest, "rb") as f:
            self.assertEqual(f.read(), b"bundle-bytes")

    def test_empty_response_is_failure(self):
        response = mock.MagicMock()
        response.__enter__.return_value = io.BytesIO(b"")
        self.assertFalse(self._download("https://example.com/a.flatpak", response=response))

    def test_network_error_is_failure(self):
        self.assertFalse(
            self._download("https://example.com/a.flatpak", side_effect=OSError("offline"))
        )
        self.assertFalse(os.path.exists(self.dest))


class GetReleasesPageTest(unittest.TestCase):
    def test_filters_releases_without_flatpak_asset(self):
        api = GithubApi()
        releases = [
            _gh_release("v3", ["app.flatpak"]),
            _gh_release("v2", ["source.zip"]),
            _gh_release("v1", ["app.flatpak"]),
        ]
        with mock.patch.object(api, "_list_releases", return_value=releases) as lr:
            page = api.get_releases_with_flatpak_asset("o", "r", limit=10, page=2)
        lr.assert_called_once_with("o", "r", 10, 2)
        self.assertEqual([r["tag_name"] for r in page], ["v3", "v1"])

    def test_api_error_returns_empty_page(self):
        api = GithubApi()
        with mock.patch.object(api, "_list_releases", return_value=None):
            self.assertEqual(api.get_releases_with_flatpak_asset("o", "r"), [])


if __name__ == "__main__":
    unittest.main()
