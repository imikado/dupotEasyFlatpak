"""forge_update_service: which installed release apps get an update offer,
and the once-a-day caching of forge release lookups."""
import json
import os
import unittest
from unittest import mock

from tests.base import setup_test_data

setup_test_data()

from domain.conf.path_conf import PathConf  # noqa: E402
from infrastructure.repository.local_apps_repository import LocalAppsRepository  # noqa: E402
from infrastructure.service import forge_update_service  # noqa: E402


def _write_local_apps(entries):
    with open(PathConf().get_local_app_list_path(), "w") as f:
        json.dump(entries, f)


def _local(app_id, version, url="https://github.com/o/r", skipped=""):
    entry = {"id": app_id, "name": app_id, "url": url, "version": version}
    if skipped:
        entry["skipped_version"] = skipped
    return entry


class GetForgeUpdateListTest(unittest.TestCase):
    def setUp(self):
        self.path = PathConf().get_local_app_list_path()
        self._remove()
        self.addCleanup(self._remove)
        self.flatpak_api = mock.Mock()

    def _remove(self):
        if os.path.exists(self.path):
            os.remove(self.path)

    def _list(self, entries, installed, releases_by_url):
        _write_local_apps(entries)
        self.flatpak_api.get_installed_app_id_list.return_value = installed
        with mock.patch.object(
            forge_update_service,
            "get_latest_release_cached",
            side_effect=lambda url: releases_by_url.get(url),
        ):
            return forge_update_service.get_forge_update_list(self.flatpak_api)

    def test_newer_tag_offers_update(self):
        updates = self._list(
            [_local("org.test.App", "v1")],
            ["org.test.App"],
            {"https://github.com/o/r": {"tag_name": "v2", "newer_tags": []}},
        )
        self.assertEqual(len(updates), 1)
        self.assertEqual(updates[0].app_id, "org.test.App")
        self.assertEqual(updates[0].version, "v2")
        self.assertEqual(updates[0].current_version, "v1")

    def test_same_version_skipped(self):
        updates = self._list(
            [_local("org.test.App", "v2")],
            ["org.test.App"],
            {"https://github.com/o/r": {"tag_name": "v2"}},
        )
        self.assertEqual(updates, [])

    def test_skipped_version_skipped(self):
        updates = self._list(
            [_local("org.test.App", "v1", skipped="v2")],
            ["org.test.App"],
            {"https://github.com/o/r": {"tag_name": "v2"}},
        )
        self.assertEqual(updates, [])

    def test_installed_newer_than_latest_skipped(self):
        # Installed a prerelease that the forge no longer lists first.
        updates = self._list(
            [_local("org.test.App", "v3-beta")],
            ["org.test.App"],
            {"https://github.com/o/r": {"tag_name": "v2", "newer_tags": ["v3-beta"]}},
        )
        self.assertEqual(updates, [])

    def test_not_installed_skipped(self):
        updates = self._list(
            [_local("org.test.App", "v1")],
            [],
            {"https://github.com/o/r": {"tag_name": "v2"}},
        )
        self.assertEqual(updates, [])

    def test_no_url_or_invalid_url_skipped(self):
        updates = self._list(
            [
                _local("org.test.NoUrl", "v1", url=""),
                _local("org.test.BadUrl", "v1", url="https://example.com/o/r"),
            ],
            ["org.test.NoUrl", "org.test.BadUrl"],
            {},
        )
        self.assertEqual(updates, [])

    def test_no_release_info_skipped(self):
        updates = self._list(
            [_local("org.test.App", "v1")],
            ["org.test.App"],
            {"https://github.com/o/r": None},
        )
        self.assertEqual(updates, [])


class GetLatestReleaseCachedTest(unittest.TestCase):
    def setUp(self):
        self.cache_path = PathConf().get_forge_release_cache_path()
        self._remove()
        self.addCleanup(self._remove)
        self.url = "https://github.com/o/r"

    def _remove(self):
        if os.path.exists(self.cache_path):
            os.remove(self.cache_path)

    def _call(self, reachable, info):
        fake_api = mock.Mock()
        fake_api.fetch_latest_release_flatpak_asset.return_value = (reachable, info)
        with mock.patch.object(
            forge_update_service, "parse_forge_url", return_value=(fake_api, "o", "r")
        ):
            result = forge_update_service.get_latest_release_cached(self.url)
        return result, fake_api

    def test_miss_queries_and_caches(self):
        info = {"tag_name": "v1"}
        result, api = self._call(True, info)
        self.assertEqual(result, info)
        api.fetch_latest_release_flatpak_asset.assert_called_once_with("o", "r")
        # Second call served from cache — no new API query.
        result2, api2 = self._call(True, {"tag_name": "v2"})
        self.assertEqual(result2, info)
        api2.fetch_latest_release_flatpak_asset.assert_not_called()

    def test_unreachable_not_cached(self):
        result, _api = self._call(False, None)
        self.assertIsNone(result)
        self.assertFalse(os.path.exists(self.cache_path))

    def test_reachable_without_release_cached_as_none(self):
        result, _api = self._call(True, None)
        self.assertIsNone(result)
        self.assertTrue(os.path.exists(self.cache_path))
        result2, api2 = self._call(True, {"tag_name": "v9"})
        self.assertIsNone(result2)  # negative hit, not re-queried
        api2.fetch_latest_release_flatpak_asset.assert_not_called()

    def test_invalid_url_returns_none(self):
        with mock.patch.object(forge_update_service, "parse_forge_url", return_value=None):
            self.assertIsNone(forge_update_service.get_latest_release_cached("garbage"))


if __name__ == "__main__":
    unittest.main()
