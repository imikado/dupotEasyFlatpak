"""LocalAppsRepository / PinnedAppsRepository CRUD behavior (beyond the
corrupt-file cases covered in test_startup_resilience)."""
import os
import unittest

from tests.base import setup_test_data

setup_test_data()

from domain.conf.path_conf import PathConf  # noqa: E402
from infrastructure.repository.local_apps_repository import LocalAppsRepository  # noqa: E402
from infrastructure.repository.pinned_apps_repository import PinnedAppsRepository  # noqa: E402


class LocalAppsRepositoryCrudTest(unittest.TestCase):
    def setUp(self):
        self.path = PathConf().get_local_app_list_path()
        self._remove()
        self.addCleanup(self._remove)

    def _remove(self):
        if os.path.exists(self.path):
            os.remove(self.path)

    def test_insert_get_update_delete(self):
        repo = LocalAppsRepository()
        repo.insert_or_update("org.test.App", "App", "https://github.com/o/r", "v1")
        found = repo.get_by_id("org.test.App")
        self.assertEqual(found.version, "v1")
        # Update in place — no duplicate row.
        repo.insert_or_update("org.test.App", "App", "https://github.com/o/r", "v2")
        self.assertEqual(len(repo.get_list()), 1)
        self.assertEqual(repo.get_by_id("org.test.App").version, "v2")
        # Persisted across instances.
        self.assertEqual(LocalAppsRepository().get_by_id("org.test.App").version, "v2")
        repo.delete("org.test.App")
        self.assertIsNone(repo.get_by_id("org.test.App"))
        self.assertEqual(LocalAppsRepository().get_list(), [])

    def test_skipped_version_roundtrip(self):
        repo = LocalAppsRepository()
        repo.insert_or_update("org.test.App", "App", "https://github.com/o/r", "v1")
        repo.set_skipped_version("org.test.App", "v2")
        self.assertEqual(LocalAppsRepository().get_by_id("org.test.App").skipped_version, "v2")
        repo.set_skipped_version("org.test.App", "")
        self.assertEqual(LocalAppsRepository().get_by_id("org.test.App").skipped_version, "")

    def test_find_by_name_or_url_case_insensitive(self):
        repo = LocalAppsRepository()
        repo.insert_or_update("org.test.App", "MyApp", "https://github.com/Owner/Repo", "v1")
        self.assertIsNotNone(repo.find_by_name_or_url("myapp", ""))
        self.assertIsNotNone(repo.find_by_name_or_url("", "https://github.com/owner/repo/"))
        self.assertIsNone(repo.find_by_name_or_url("other", "https://github.com/x/y"))

    def test_deduped_updates_existing_url_entry(self):
        repo = LocalAppsRepository()
        repo.insert_or_update("owner/repo", "repo", "https://github.com/owner/repo", "v1")
        # Same URL under the real app-id: updates the existing entry in
        # place instead of creating a second row.
        repo.insert_or_update_deduped(
            "org.test.App", "repo", "https://github.com/owner/repo", "v2"
        )
        self.assertEqual(len(repo.get_list()), 1)
        self.assertEqual(repo.get_by_id("owner/repo").version, "v2")


class PinnedAppsRepositoryCrudTest(unittest.TestCase):
    def setUp(self):
        self.path = PathConf().get_pinned_app_list_path()
        self._remove()
        self.addCleanup(self._remove)

    def _remove(self):
        if os.path.exists(self.path):
            os.remove(self.path)

    def test_insert_has_delete_and_persistence(self):
        repo = PinnedAppsRepository()
        self.assertFalse(repo.has_id("org.test.App"))
        repo.insert_or_update("org.test.App", "commit123")
        self.assertTrue(repo.has_id("org.test.App"))
        self.assertEqual(repo.get_by_id("org.test.App").commit, "commit123")
        repo.insert_or_update("org.test.App", "commit456")
        self.assertEqual(len(repo.get_list()), 1)
        self.assertEqual(PinnedAppsRepository().get_by_id("org.test.App").commit, "commit456")
        repo.delete("org.test.App")
        self.assertEqual(PinnedAppsRepository().get_app_id_list(), [])


if __name__ == "__main__":
    unittest.main()
