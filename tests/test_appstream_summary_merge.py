"""B2: /appstream/{id} carries no sizes/architectures (they live in /summary).
Updating a row from it must neither wipe them nor skip the /summary merge."""
import json
import unittest
from unittest import mock

from tests.base import setup_test_data

setup_test_data()

from domain.UseCase.update_database_from_api_uc import UpdateDatabaseFromApiUc  # noqa: E402
from domain.contract.api_cache_repository_contract import ApiCacheRepositoryContract  # noqa: E402
from domain.entity.api_cache_entity import ApiCacheEntity  # noqa: E402
from infrastructure.api.database_api import DatabaseApi  # noqa: E402
from infrastructure.repository.appstream_repository import AppstreamRepository  # noqa: E402

APP = "org.test.Alpha"


def _raw(app_id=APP):
    return {
        "app_id": app_id, "name": "Alpha", "summary": "sum", "project_license": "GPL",
        "icon": "", "main_categories": "Game", "developer_name": "dev",
        "verification_verified": False,
    }


class _Case(unittest.TestCase):
    def setUp(self):
        self.db = DatabaseApi()
        self.repo = AppstreamRepository()
        self._cleanup()
        self.addCleanup(self._cleanup)
        self.repo.insert_from_raw_object(_raw())
        self.db.execute(
            "UPDATE appstream SET archeList = ?, summaryObj = ?, lastUpdate = 0 WHERE id = ?",
            ('["x86_64"]', '{"download_size": 1000, "installed_size": 2000}', APP),
        )

    def _cleanup(self):
        self.db.execute("DELETE FROM appstream WHERE id = ?", (APP,))

    def _stored(self):
        row = self.db.execute(
            "SELECT summaryObj, archeList, name FROM appstream WHERE id = ?", (APP,)
        )[0]
        return json.loads(row["summaryObj"]), json.loads(row["archeList"]), row["name"]


class UpdateFromRawKeepsStoredValuesTest(_Case):
    def test_missing_keys_keep_sizes_and_arches(self):
        self.repo.update_from_raw_object_with_id(APP, {"name": "Alpha 2", "summary": "s2"})
        sizes, arches, name = self._stored()
        self.assertEqual(name, "Alpha 2")  # the update did happen
        self.assertEqual(sizes, {"download_size": 1000, "installed_size": 2000})
        self.assertEqual(arches, ["x86_64"])

    def test_present_keys_overwrite(self):
        self.repo.update_from_raw_object_with_id(
            APP,
            {"name": "Alpha 2", "download_size": 11, "installed_size": 22, "arches": ["aarch64"]},
        )
        sizes, arches, _name = self._stored()
        self.assertEqual(sizes, {"download_size": 11, "installed_size": 22})
        self.assertEqual(arches, ["aarch64"])

    def test_only_arches_present_keeps_sizes(self):
        self.repo.update_from_raw_object_with_id(APP, {"name": "A", "arches": ["aarch64"]})
        sizes, arches, _name = self._stored()
        self.assertEqual(sizes, {"download_size": 1000, "installed_size": 2000})
        self.assertEqual(arches, ["aarch64"])

    def test_long_entity_exposes_kept_values(self):
        self.repo.update_from_raw_object_with_id(APP, {"name": "Alpha 2"})
        entity = self.repo.get_by_id(APP)
        self.assertEqual(entity.get_arche_list(), ["x86_64"])


class MergeSummaryFunctionTest(unittest.TestCase):
    def _merge(self, appstream, summary):
        from domain.service.appstream_merge import merge_summary_into_appstream

        return merge_summary_into_appstream(appstream, summary)

    def test_copies_sizes_and_arches(self):
        result = self._merge(
            {"name": "A"},
            {"download_size": 1, "installed_size": 2, "arches": ["x86_64"], "other": "ignored"},
        )
        self.assertEqual(
            result, {"name": "A", "download_size": 1, "installed_size": 2, "arches": ["x86_64"]}
        )

    def test_none_or_empty_summary_leaves_appstream_untouched(self):
        self.assertEqual(self._merge({"name": "A"}, None), {"name": "A"})
        self.assertEqual(self._merge({"name": "A"}, {}), {"name": "A"})

    def test_none_and_empty_values_not_copied(self):
        result = self._merge(
            {"download_size": 5}, {"download_size": None, "installed_size": "", "arches": []}
        )
        # [] is a real value (not None/""), only None and "" are skipped.
        self.assertEqual(result, {"download_size": 5, "arches": []})

    def test_zero_is_a_real_value(self):
        self.assertEqual(self._merge({}, {"download_size": 0})["download_size"], 0)


class AppsOfTheWeekMergeTest(_Case):
    def _uc(self, summary):
        cache = mock.Mock()
        week = ApiCacheEntity(ApiCacheRepositoryContract.ID_APPS_OF_WEEK, json.dumps([APP]))
        cache.get_by_id.side_effect = lambda id_: week if id_ == ApiCacheRepositoryContract.ID_APPS_OF_WEEK else None
        flathub = mock.Mock()
        flathub.get_added_appstreams.return_value = []
        flathub.get_appstream_by_id.return_value = {"name": "Alpha 3", "summary": "s3"}
        flathub.get_summary_by_id.return_value = summary
        repo_repo = mock.Mock()
        repo_repo.get_all_entities.return_value = []
        system = mock.Mock()
        system.get_datetime_current_timestamp.return_value = 1_800_000_000
        return UpdateDatabaseFromApiUc(
            flathub, self.repo, system, cache, repo_repo, mock.Mock(), "en", mock.Mock()
        ), flathub

    def test_summary_is_merged_into_stored_row(self):
        uc, flathub = self._uc(
            {"download_size": 111, "installed_size": 222, "arches": ["aarch64", "x86_64"]}
        )
        uc.process()
        flathub.get_summary_by_id.assert_called_once_with(APP)
        sizes, arches, name = self._stored()
        self.assertEqual(name, "Alpha 3")
        self.assertEqual(sizes, {"download_size": 111, "installed_size": 222})
        self.assertEqual(arches, ["aarch64", "x86_64"])

    def test_summary_unavailable_keeps_stored_values(self):
        uc, _flathub = self._uc(None)
        uc.process()
        sizes, arches, name = self._stored()
        self.assertEqual(name, "Alpha 3")
        self.assertEqual(sizes, {"download_size": 1000, "installed_size": 2000})
        self.assertEqual(arches, ["x86_64"])


if __name__ == "__main__":
    unittest.main()
