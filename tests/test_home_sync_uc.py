"""Home content sync decisions and resilience, plus the OCI enrichment
miss-backoff of UpdateDatabaseFromApiUc."""
import json
import time
import unittest
from unittest import mock

from tests.base import setup_test_data

setup_test_data()

from domain.UseCase.get_home_content_uc import GetHomeContentUC  # noqa: E402
from domain.UseCase.update_database_from_api_uc import UpdateDatabaseFromApiUc  # noqa: E402
from domain.contract.api_cache_repository_contract import ApiCacheRepositoryContract  # noqa: E402
from domain.entity.api_cache_entity import ApiCacheEntity  # noqa: E402
from infrastructure.api.system_api import SystemApi  # noqa: E402


def _parameters_entity(home_ts=0, api_ts=0, lang="en"):
    return ApiCacheEntity(
        ApiCacheRepositoryContract.ID_PARAMETERS,
        json.dumps(
            {
                "lastHomeApiSyncTimeStamp": home_ts,
                "lastApiSyncTimeStamp": api_ts,
                "lastApiLang": lang,
            }
        ),
    )


class HomeSyncDecisionTest(unittest.TestCase):
    def _uc(self, parameters):
        cache = mock.Mock()
        cache.get_by_id.return_value = parameters
        flathub = mock.Mock()
        return GetHomeContentUC(cache, mock.Mock(), flathub, SystemApi(), auto_sync=False), cache

    def test_no_cache_needs_sync(self):
        uc, _cache = self._uc(None)
        self.assertTrue(uc.should_sync_from_api())

    def test_recent_sync_skips(self):
        uc, _cache = self._uc(_parameters_entity(home_ts=int(time.time()) - 60))
        self.assertFalse(uc.should_sync_from_api())

    def test_old_sync_needs_refresh(self):
        uc, _cache = self._uc(_parameters_entity(home_ts=int(time.time()) - 4 * 86400))
        self.assertTrue(uc.should_sync_from_api())

    def test_legacy_milliseconds_normalized(self):
        # A recent timestamp stored in ms must not look "far future" and
        # skip sync forever, nor look ancient and force it every launch.
        recent_ms = (int(time.time()) - 60) * 1000
        uc, _cache = self._uc(_parameters_entity(home_ts=recent_ms))
        self.assertFalse(uc.should_sync_from_api())

    def test_auto_sync_false_does_not_fetch(self):
        cache = mock.Mock()
        flathub = mock.Mock()
        GetHomeContentUC(cache, mock.Mock(), flathub, SystemApi(), auto_sync=False)
        flathub.get_trending_apps.assert_not_called()
        cache.get_by_id.assert_not_called()


class HomeLoadResilienceTest(unittest.TestCase):
    def _uc(self, flathub):
        cache = mock.Mock()
        cache.get_by_id.return_value = _parameters_entity(home_ts=0)
        return GetHomeContentUC(cache, mock.Mock(), flathub, SystemApi(), auto_sync=False), cache

    def test_one_list_failing_keeps_others(self):
        flathub = mock.Mock()
        flathub.get_trending_apps.side_effect = OSError("offline")
        flathub.get_popular_apps.return_value = ["org.test.Popular"]
        flathub.get_updated_apps.return_value = []
        flathub.get_added_apps.return_value = []
        flathub.get_app_id_list_of_the_week.return_value = []
        uc, cache = self._uc(flathub)
        uc.load()
        cache.update_by_id.assert_any_call(
            ApiCacheRepositoryContract.ID_POPULAR, ["org.test.Popular"]
        )
        # At least one success → home timestamp advanced.
        self.assertTrue(
            any(
                call[0][0] == ApiCacheRepositoryContract.ID_PARAMETERS
                for call in cache.update_by_id.call_args_list
            )
        )

    def test_all_lists_failing_keeps_timestamp(self):
        flathub = mock.Mock()
        for name in [
            "get_trending_apps",
            "get_popular_apps",
            "get_updated_apps",
            "get_added_apps",
            "get_app_id_list_of_the_week",
        ]:
            getattr(flathub, name).side_effect = OSError("offline")
        uc, cache = self._uc(flathub)
        uc.load()
        cache.update_by_id.assert_not_called()

    def test_empty_lists_do_not_erase_cache(self):
        flathub = mock.Mock()
        for name in [
            "get_trending_apps",
            "get_popular_apps",
            "get_updated_apps",
            "get_added_apps",
            "get_app_id_list_of_the_week",
        ]:
            getattr(flathub, name).return_value = []
        uc, cache = self._uc(flathub)
        uc.load()
        # No id-list overwrite with empty…
        self.assertFalse(
            any(
                call[0][0] != ApiCacheRepositoryContract.ID_PARAMETERS
                for call in cache.update_by_id.call_args_list
            )
        )


class OciMissBackoffTest(unittest.TestCase):
    def _uc(self, oci, cache):
        return UpdateDatabaseFromApiUc(
            mock.Mock(), mock.Mock(), SystemApi(), cache, mock.Mock(), mock.Mock(), "en", oci
        )

    def test_non_oci_repo_skipped(self):
        oci = mock.Mock()
        uc = self._uc(oci, mock.Mock())
        self.assertFalse(uc._try_enrich_from_oci("org.test.App", "repo", "https://x/repo"))
        oci.get_enrichment_by_app_id.assert_not_called()

    def test_miss_recorded_and_backed_off(self):
        oci = mock.Mock()
        oci.get_enrichment_by_app_id.return_value = None
        cache = mock.Mock()
        cache.get_by_id.return_value = None
        uc = self._uc(oci, cache)
        self.assertFalse(uc._try_enrich_from_oci("org.test.App", "fedora", "oci+https://registry"))
        # Miss written to the cache.
        cache.update_by_id.assert_called_once()
        self.assertEqual(cache.update_by_id.call_args[0][0], ApiCacheRepositoryContract.ID_OCI_MISSES)
        misses = cache.update_by_id.call_args[0][1]
        self.assertIn("fedora/org.test.App", misses)

        # Second call within the backoff window: no new registry query.
        cache.get_by_id.return_value = ApiCacheEntity(
            ApiCacheRepositoryContract.ID_OCI_MISSES, json.dumps(misses)
        )
        oci.get_enrichment_by_app_id.reset_mock()
        self.assertFalse(uc._try_enrich_from_oci("org.test.App", "fedora", "oci+https://registry"))
        oci.get_enrichment_by_app_id.assert_not_called()

    def test_success_inserts_updates_and_clears_miss(self):
        oci = mock.Mock()
        oci.get_enrichment_by_app_id.return_value = {
            "raw_obj": {"app_id": "org.test.App", "name": "App"},
            "icon_bytes": b"png",
        }
        cache = mock.Mock()
        cache.get_by_id.return_value = ApiCacheEntity(
            ApiCacheRepositoryContract.ID_OCI_MISSES,
            json.dumps({"fedora/org.test.App": int(time.time()) - 40 * 86400}),
        )
        appstream_repo = mock.Mock()
        system_api = mock.Mock()
        system_api.get_datetime_current_timestamp.side_effect = lambda: int(time.time())
        uc = UpdateDatabaseFromApiUc(
            mock.Mock(), appstream_repo, system_api, cache, mock.Mock(), mock.Mock(), "en", oci
        )
        self.assertTrue(uc._try_enrich_from_oci("org.test.App", "fedora", "oci+https://registry"))
        appstream_repo.insert_from_raw_object.assert_called_once()
        appstream_repo.update_from_raw_object_with_id.assert_called_once()
        system_api.write_binary_file.assert_called_once()
        # Miss entry cleared.
        cache.update_by_id.assert_called_once_with(ApiCacheRepositoryContract.ID_OCI_MISSES, {})

    def test_enrichment_without_name_is_a_miss(self):
        oci = mock.Mock()
        oci.get_enrichment_by_app_id.return_value = {"raw_obj": {"name": ""}, "icon_bytes": None}
        cache = mock.Mock()
        cache.get_by_id.return_value = None
        uc = self._uc(oci, cache)
        self.assertFalse(uc._try_enrich_from_oci("org.test.App", "fedora", "oci+https://registry"))


if __name__ == "__main__":
    unittest.main()
