"""Catalog sync with an architecture filter active (B1) and the repository
helpers it relies on (get_existing_id_list, B9 get_id_and_lastupdate_list_by_id_list).

Everything runs on the throwaway DB; Flathub/flatpak/OCI/system APIs are mocks.
"""
import json
import unittest
from unittest import mock

from tests.base import setup_test_data

setup_test_data()

from domain.UseCase.update_database_from_api_uc import UpdateDatabaseFromApiUc  # noqa: E402
from domain.contract.api_cache_repository_contract import ApiCacheRepositoryContract  # noqa: E402
from domain.entity.flatpakrepo_entity import FlatpakRepoEntity  # noqa: E402
from domain.entity.remote_flatpak_app_entity import RemoteFlatpakAppEntity  # noqa: E402
from domain.entity.user_settings_entity import UserSettingsEntity  # noqa: E402
from infrastructure.api.database_api import DatabaseApi  # noqa: E402
from infrastructure.repository.appstream_repository import AppstreamRepository  # noqa: E402

ALPHA = "org.test.Alpha"
BETA = "org.test.Beta"


def _raw(app_id, **overrides):
    raw = {
        "app_id": app_id,
        "name": "Name " + app_id,
        "summary": "sum",
        "project_license": "GPL",
        "icon": "",
        "main_categories": "Game",
        "developer_name": "dev",
        "verification_verified": False,
    }
    raw.update(overrides)
    return raw


class _DbCase(unittest.TestCase):
    def setUp(self):
        self.db = DatabaseApi()
        self.repo = AppstreamRepository()
        self._cleanup()
        self.addCleanup(self._cleanup)

    def _cleanup(self):
        self.db.execute("DELETE FROM appstream WHERE id LIKE 'org.test.%' COLLATE NOCASE")
        self.db.execute("DELETE FROM appstream WHERE id LIKE 'org.bulk.%'")
        UserSettingsEntity().reset_to_defaults()

    def _count_nocase(self, app_id):
        rows = self.db.execute(
            "SELECT id FROM appstream WHERE id = ? COLLATE NOCASE", (app_id,)
        )
        return len(rows)

    def _insert_x86_only(self, app_id):
        self.repo.insert_from_raw_object(_raw(app_id))
        self.repo.update_from_raw_object_with_id(app_id, {"name": "x", "arches": ["x86_64"]})


class SyncWithArchFilterTest(_DbCase):
    def _uc(self, recent=(), repos=(), remote_apps=()):
        self.cache = mock.Mock()
        self.cache.get_by_id.return_value = None  # no params -> sync needed, no apps of the week
        self.flathub = mock.Mock()
        self.flathub.get_added_appstreams.return_value = list(recent)
        self.flatpak_api = mock.Mock()
        self.flatpak_api.get_remote_app_list.return_value = list(remote_apps)
        self.repo_repo = mock.Mock()
        self.repo_repo.get_all_entities.return_value = list(repos)
        self.system = mock.Mock()
        self.system.get_datetime_current_timestamp.return_value = 1_800_000_000
        self.system.file_exists.return_value = True
        return UpdateDatabaseFromApiUc(
            self.flathub, self.repo, self.system, self.cache,
            self.repo_repo, self.flatpak_api, "en", mock.Mock(),
        )

    def _parameters_saved(self):
        return any(
            call.args and call.args[0] == ApiCacheRepositoryContract.ID_PARAMETERS
            for call in self.cache.update_by_id.call_args_list
        )

    def test_x86_only_app_in_feed_under_arm_filter_is_not_reinserted(self):
        self._insert_x86_only(ALPHA)
        UserSettingsEntity().set_architecture_filter(UserSettingsEntity.ARCHITECTURE_FILTER_ARM)
        # Sanity: the UI-level query really hides it under the ARM filter.
        self.assertEqual(self.repo.get_list_by_id_list([ALPHA]), [])

        uc = self._uc(recent=[_raw(ALPHA, name="Renamed", summary="new summary")])
        uc.process()

        # The sync completed (the IntegrityError used to abort it before this).
        self.assertTrue(self._parameters_saved())
        self.assertEqual(self._count_nocase(ALPHA), 1)
        # Existing row went through the "update" branch, not the insert one.
        rows = self.db.execute("SELECT name, summary FROM appstream WHERE id = ?", (ALPHA,))
        self.assertEqual((rows[0]["name"], rows[0]["summary"]), ("Renamed", "new summary"))

    def test_id_with_different_case_is_not_duplicated(self):
        self.repo.insert_from_raw_object(_raw(ALPHA))
        uc = self._uc(recent=[_raw("ORG.TEST.ALPHA")])
        uc.process()

        self.assertTrue(self._parameters_saved())
        self.assertEqual(self._count_nocase(ALPHA), 1)

    def test_unknown_app_is_still_inserted(self):
        uc = self._uc(recent=[_raw(BETA)])
        uc.process()
        self.assertTrue(self._parameters_saved())
        self.assertEqual(self._count_nocase(BETA), 1)

    def test_feed_listing_same_id_twice_does_not_break_sync(self):
        uc = self._uc(recent=[_raw(BETA), _raw(BETA)])
        uc.process()
        self.assertTrue(self._parameters_saved())
        self.assertEqual(self._count_nocase(BETA), 1)

    def test_other_repos_x86_only_app_under_arm_filter_is_tracked_not_reinserted(self):
        self._insert_x86_only(BETA)
        UserSettingsEntity().set_architecture_filter(UserSettingsEntity.ARCHITECTURE_FILTER_ARM)
        fedora = FlatpakRepoEntity(
            {"id": "fedora", "url": "https://fedora.example/repo", "api": "", "scope": "--system"}
        )
        uc = self._uc(repos=[fedora], remote_apps=[RemoteFlatpakAppEntity(BETA, "Beta", "")])

        uc.process_for_other_repos()  # used to raise sqlite3.IntegrityError

        self.assertEqual(self._count_nocase(BETA), 1)
        stored = self.repo.get_by_id(BETA)
        self.assertEqual(stored.get_flatpak_repo_id_list(), ["flathub", "fedora"])
        # The repo's own scope is forwarded to remote-ls (B7).
        self.flatpak_api.get_remote_app_list.assert_called_once_with("fedora", "--system")


class GetExistingIdListTest(_DbCase):
    def test_arch_filter_is_ignored(self):
        self._insert_x86_only(ALPHA)
        UserSettingsEntity().set_architecture_filter(UserSettingsEntity.ARCHITECTURE_FILTER_ARM)
        self.assertEqual(self.repo.get_list_by_id_list([ALPHA]), [])
        self.assertEqual(self.repo.get_existing_id_list([ALPHA]), [ALPHA])

    def test_case_insensitive_returns_stored_spelling(self):
        self.repo.insert_from_raw_object(_raw(ALPHA))
        self.assertEqual(self.repo.get_existing_id_list(["ORG.TEST.alpha"]), [ALPHA])

    def test_unknown_ids_not_returned(self):
        self.repo.insert_from_raw_object(_raw(ALPHA))
        self.assertEqual(self.repo.get_existing_id_list([BETA, "org.test.Nope"]), [])

    def test_empty_list(self):
        self.assertEqual(self.repo.get_existing_id_list([]), [])

    def test_more_than_500_ids(self):
        present = ["org.bulk.app0003", "org.bulk.app0600", "org.bulk.app1199"]
        for app_id in present:
            self.repo.insert_from_raw_object(_raw(app_id))
        ids = [f"org.bulk.app{i:04d}" for i in range(1200)]
        found = self.repo.get_existing_id_list(ids)
        self.assertEqual(sorted(found), present)


class IdAndLastUpdateListTest(_DbCase):
    def test_two_existing_ids_give_two_rows(self):
        self.repo.insert_from_raw_object(_raw(ALPHA))
        self.repo.insert_from_raw_object(_raw(BETA))
        rows = self.repo.get_id_and_lastupdate_list_by_id_list([ALPHA, BETA, "org.test.Nope"])
        self.assertEqual(sorted(row["id"] for row in rows), [ALPHA, BETA])
        self.assertTrue(all(row["lastUpdate"] == 0 for row in rows))


if __name__ == "__main__":
    unittest.main()
