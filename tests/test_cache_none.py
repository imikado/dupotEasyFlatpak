"""Regression tests for audit point 7: missing apicache rows must yield None
(never the `object` class) and callers must survive it."""
import json
import unittest
from unittest import mock

from tests.base import setup_test_data

setup_test_data()

from domain.UseCase.get_home_content_uc import GetHomeContentUC  # noqa: E402
from domain.UseCase.update_database_from_api_uc import UpdateDatabaseFromApiUc  # noqa: E402
from domain.contract.api_cache_repository_contract import ApiCacheRepositoryContract  # noqa: E402
from infrastructure.api.database_api import DatabaseApi  # noqa: E402
from infrastructure.repository.api_cache_repository import ApiCacheRepository  # noqa: E402
from infrastructure.repository.appstream_repository import AppstreamRepository  # noqa: E402

PARAMETERS = ApiCacheRepositoryContract.ID_PARAMETERS


class MissingParametersRowTest(unittest.TestCase):
    def setUp(self):
        self.db = DatabaseApi()
        rows = self.db.execute(
            "SELECT content FROM apicache WHERE id = ?", (PARAMETERS,)
        )
        self.original_content = rows[0]["content"] if rows else None
        self.db.execute("DELETE FROM apicache WHERE id = ?", (PARAMETERS,))
        self.addCleanup(self._restore)

    def _restore(self):
        if self.original_content is not None:
            self.db.execute(
                "INSERT OR REPLACE INTO apicache (id, content) VALUES (?, ?)",
                (PARAMETERS, self.original_content),
            )

    def _home_uc(self):
        return GetHomeContentUC(
            ApiCacheRepository(),
            AppstreamRepository(),
            mock.Mock(),
            mock.Mock(),
            auto_sync=False,
        )

    def _sync_uc(self, lang="en"):
        return UpdateDatabaseFromApiUc(
            mock.Mock(),
            AppstreamRepository(),
            mock.Mock(),
            ApiCacheRepository(),
            mock.Mock(),
            mock.Mock(),
            lang,
            mock.Mock(),
        )

    def test_get_entity_in_cache_returns_none(self):
        self.assertIsNone(self._home_uc().get_entity_in_cache())

    def test_should_sync_api_true_without_parameters(self):
        self.assertTrue(self._sync_uc().should_sync_api())

    def test_update_sync_api_survives_missing_row(self):
        system_api = mock.Mock()
        system_api.get_datetime_current_timestamp.return_value = 123
        uc = self._sync_uc()
        uc._system_api = system_api
        uc.update_sync_api("en")  # must not raise


class SyncDecisionTest(unittest.TestCase):
    def setUp(self):
        self.db = DatabaseApi()
        rows = self.db.execute(
            "SELECT content FROM apicache WHERE id = ?", (PARAMETERS,)
        )
        self.original_content = rows[0]["content"] if rows else None
        self.addCleanup(self._restore)

    def _restore(self):
        if self.original_content is not None:
            self.db.execute(
                "INSERT OR REPLACE INTO apicache (id, content) VALUES (?, ?)",
                (PARAMETERS, self.original_content),
            )

    def _set_parameters(self, obj):
        self.db.execute(
            "INSERT OR REPLACE INTO apicache (id, content) VALUES (?, ?)",
            (PARAMETERS, json.dumps(obj)),
        )

    def _sync_uc(self, lang="en"):
        import time

        system_api = mock.Mock()
        system_api.get_datetime_current_timestamp.return_value = int(time.time())
        return UpdateDatabaseFromApiUc(
            mock.Mock(),
            AppstreamRepository(),
            system_api,
            ApiCacheRepository(),
            mock.Mock(),
            mock.Mock(),
            lang,
            mock.Mock(),
        )

    def test_language_change_forces_sync(self):
        self._set_parameters({"lastApiLang": "fr", "lastApiSyncTimeStamp": 9999999999})
        self.assertTrue(self._sync_uc(lang="en").should_sync_api())

    def test_recent_sync_same_language_skips(self):
        import time

        self._set_parameters(
            {"lastApiLang": "en", "lastApiSyncTimeStamp": int(time.time())}
        )
        self.assertFalse(self._sync_uc(lang="en").should_sync_api())


if __name__ == "__main__":
    unittest.main()