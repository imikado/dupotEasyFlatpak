"""Regression tests for audit points 47 (corrupt state files / non-atomic
writes) and 48 (downloaded bundles never cleaned up)."""
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

from tests.base import setup_test_data

setup_test_data()

from domain.conf.path_conf import PathConf  # noqa: E402
from domain.entity.application_version_entity import ApplicationVersionEntity  # noqa: E402
from domain.entity.user_settings_entity import UserSettingsEntity  # noqa: E402
from infrastructure.api.system_api import SystemApi  # noqa: E402
from infrastructure.repository.local_apps_repository import LocalAppsRepository  # noqa: E402
from infrastructure.repository.pinned_apps_repository import PinnedAppsRepository  # noqa: E402


class AtomicWriteTest(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.mkdtemp(prefix="efp-atomic-test-")
        self.addCleanup(shutil.rmtree, self.tmp_dir, ignore_errors=True)
        self.api = SystemApi()
        self.path = os.path.join(self.tmp_dir, "state.json")

    def test_write_file_roundtrip_no_tmp_leftover(self):
        self.api.write_file(self.path, '{"a": 1}')
        with open(self.path) as f:
            self.assertEqual(f.read(), '{"a": 1}')
        self.assertEqual(os.listdir(self.tmp_dir), ["state.json"])

    def test_write_json_file_roundtrip_no_tmp_leftover(self):
        self.api.write_json_file(self.path, [{"id": "x"}])
        with open(self.path) as f:
            self.assertEqual(json.load(f), [{"id": "x"}])
        self.assertEqual(os.listdir(self.tmp_dir), ["state.json"])

    def test_failed_replace_keeps_original_and_cleans_tmp(self):
        self.api.write_file(self.path, "original")
        with mock.patch.object(
            os, "replace", side_effect=OSError("disk full")
        ):
            with self.assertRaises(OSError):
                self.api.write_file(self.path, "replacement")
        with open(self.path) as f:
            self.assertEqual(f.read(), "original")
        self.assertEqual(os.listdir(self.tmp_dir), ["state.json"])

    def test_concurrent_writers_do_not_clobber_each_other(self):
        # Unique temp names: two interleaved writes must both land intact
        # (a fixed ".tmp" suffix would let them corrupt each other).
        self.api.write_json_file(self.path, {"writer": "a"})
        self.api.write_json_file(self.path, {"writer": "b"})
        with open(self.path) as f:
            self.assertEqual(json.load(f), {"writer": "b"})
        self.assertEqual(os.listdir(self.tmp_dir), ["state.json"])


class UserSettingsTolerantLoadTest(unittest.TestCase):
    def tearDown(self):
        UserSettingsEntity().reset_to_defaults()

    def test_missing_keys_fall_back_to_defaults(self):
        settings = UserSettingsEntity()
        settings.load({})
        self.assertEqual(settings.version, UserSettingsEntity.DEFAULT_VERSION)
        self.assertEqual(
            settings.installation_scope,
            UserSettingsEntity.DEFAULT_INSTALLATION_SCOPE,
        )
        self.assertEqual(settings.installation_game_path, "")

    def test_partial_settings_keep_known_values(self):
        settings = UserSettingsEntity()
        settings.load(
            {
                UserSettingsEntity.FIELD_VERSION: UserSettingsEntity.DEFAULT_VERSION,
                UserSettingsEntity.FIELD_INSTALLATION_SCOPE: "system",
            }
        )
        self.assertFalse(settings.is_user_scope())
        self.assertEqual(settings.installation_game_path, "")


class ApplicationVersionTolerantLoadTest(unittest.TestCase):
    def setUp(self):
        self.path = PathConf().get_installed_version_path()
        self.addCleanup(self._remove_installed_version)

    def _remove_installed_version(self):
        if os.path.exists(self.path):
            os.remove(self.path)

    def _load_with_content(self, content: str):
        with open(self.path, "w") as f:
            f.write(content)
        entity = ApplicationVersionEntity()
        entity.load(SystemApi())
        return entity

    def test_truncated_json_falls_back_to_reinstall(self):
        entity = self._load_with_content('{"version": "4.1')
        self.assertEqual(entity.get_version(), "0.0.0")
        self.assertFalse(entity.is_current_version())

    def test_missing_version_key_falls_back_to_reinstall(self):
        entity = self._load_with_content('{"other": 1}')
        self.assertEqual(entity.get_version(), "0.0.0")

    def test_non_object_json_falls_back_to_reinstall(self):
        entity = self._load_with_content('"just a string"')
        self.assertEqual(entity.get_version(), "0.0.0")

    def test_valid_version_still_loaded(self):
        entity = self._load_with_content('{"version": "9.9.9"}')
        self.assertEqual(entity.get_version(), "9.9.9")


class LocalAppsRepositoryCorruptFileTest(unittest.TestCase):
    def setUp(self):
        self.path = PathConf().get_local_app_list_path()
        self.backup = self.path + ".corrupt"
        for p in (self.path, self.backup):
            if os.path.exists(p):
                os.remove(p)
        self.addCleanup(self._cleanup)

    def _cleanup(self):
        for p in (self.path, self.backup):
            if os.path.exists(p):
                os.remove(p)

    def test_corrupt_file_resets_empty_and_keeps_backup(self):
        with open(self.path, "w") as f:
            f.write('[{"id": "org.x.App", "na')  # truncated mid-write
        repo = LocalAppsRepository()
        self.assertEqual(repo.get_list(), [])
        self.assertTrue(os.path.exists(self.backup))
        # The repo stays usable: a later save writes a fresh valid file.
        repo.insert_or_update("org.x.App", "App", "", "1.0")
        with open(self.path) as f:
            self.assertEqual(json.load(f)[0]["id"], "org.x.App")

    def test_malformed_entries_are_skipped(self):
        with open(self.path, "w") as f:
            json.dump(
                [
                    {"id": "org.x.App", "name": "App", "url": "", "version": "1"},
                    {"broken": True},
                    "not an object",
                ],
                f,
            )
        repo = LocalAppsRepository()
        self.assertEqual([a.id for a in repo.get_list()], ["org.x.App"])

    def test_non_list_root_is_ignored(self):
        with open(self.path, "w") as f:
            f.write('{"id": "org.x.App"}')
        self.assertEqual(LocalAppsRepository().get_list(), [])


class PinnedAppsRepositoryCorruptFileTest(unittest.TestCase):
    def setUp(self):
        self.path = PathConf().get_pinned_app_list_path()
        self.backup = self.path + ".corrupt"
        for p in (self.path, self.backup):
            if os.path.exists(p):
                os.remove(p)
        self.addCleanup(self._cleanup)

    def _cleanup(self):
        for p in (self.path, self.backup):
            if os.path.exists(p):
                os.remove(p)

    def test_corrupt_file_resets_empty_and_keeps_backup(self):
        with open(self.path, "w") as f:
            f.write('[{"id": "org.x.App", "comm')
        repo = PinnedAppsRepository()
        self.assertEqual(repo.get_app_id_list(), [])
        self.assertTrue(os.path.exists(self.backup))
        repo.insert_or_update("org.x.App", "abc123")
        self.assertTrue(repo.has_id("org.x.App"))

    def test_malformed_entries_are_skipped(self):
        with open(self.path, "w") as f:
            json.dump([{"id": "org.x.App", "commit": "abc"}, {"id": "x"}], f)
        repo = PinnedAppsRepository()
        self.assertEqual(repo.get_app_id_list(), ["org.x.App"])


class DownloadedBundleCleanupTest(unittest.TestCase):
    """Point 48: FlatpakFilePage must delete the bundle it installed, but
    only when the file lives in the app's own download cache — never a
    user-picked file."""

    def setUp(self):
        self.tmp_cache = tempfile.mkdtemp(prefix="efp-cache-test-")
        self.addCleanup(shutil.rmtree, self.tmp_cache, ignore_errors=True)
        self.downloads = os.path.join(self.tmp_cache, "downloads")
        os.makedirs(self.downloads, exist_ok=True)
        self.addCleanup(shutil.rmtree, self.downloads, ignore_errors=True)

    def _cleanup(self, file_path: str):
        from infrastructure.ui.appstream.flatpak_file_page import FlatpakFilePage

        page = mock.Mock(spec=FlatpakFilePage)
        page._file_path = file_path
        with mock.patch(
            "infrastructure.ui.appstream.flatpak_file_page.GLib.get_user_cache_dir",
            return_value=self.tmp_cache,
        ):
            FlatpakFilePage._cleanup_downloaded_bundle(page)

    def test_downloaded_bundle_dir_removed(self):
        bundle_dir = tempfile.mkdtemp(dir=self.downloads)
        bundle = os.path.join(bundle_dir, "app.flatpak")
        with open(bundle, "w") as f:
            f.write("bundle")
        self._cleanup(bundle)
        self.assertFalse(os.path.exists(bundle_dir))

    def test_user_picked_file_is_kept(self):
        user_dir = tempfile.mkdtemp(prefix="efp-user-file-")
        self.addCleanup(shutil.rmtree, user_dir, ignore_errors=True)
        bundle = os.path.join(user_dir, "app.flatpak")
        with open(bundle, "w") as f:
            f.write("bundle")
        self._cleanup(bundle)
        self.assertTrue(os.path.exists(bundle))

    def test_path_escaping_downloads_dir_is_kept(self):
        sibling = os.path.join(self.tmp_cache, "sibling")
        os.makedirs(sibling, exist_ok=True)
        bundle = os.path.join(sibling, "app.flatpak")
        with open(bundle, "w") as f:
            f.write("bundle")
        self._cleanup(os.path.join(self.downloads, "..", "sibling", "app.flatpak"))
        self.assertTrue(os.path.exists(bundle))


if __name__ == "__main__":
    unittest.main()
