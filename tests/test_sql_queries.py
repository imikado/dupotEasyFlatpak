"""Regression tests for audit points 1 (SQL injection), 22 (duplicate urlObj)
and 5 (lastUpdate stored in seconds)."""
import json
import time
import unittest

from tests.base import setup_test_data

setup_test_data()

from infrastructure.repository.appstream_repository import AppstreamRepository  # noqa: E402

INJECTION = "x' UNION SELECT id,name,icon,summary,flatpakRepoIdList FROM appstream--"


class SearchQueriesTest(unittest.TestCase):
    def setUp(self):
        self.repo = AppstreamRepository()

    def test_search_with_apostrophe_does_not_raise(self):
        self.repo.get_list_by_seach("Mario's")

    def test_injection_payload_is_treated_as_literal(self):
        self.assertEqual(self.repo.get_list_by_seach(INJECTION), [])
        self.assertEqual(
            self.repo.get_list_by_category_id_and_search("Game", INJECTION), []
        )

    def test_category_queries_accept_arbitrary_input(self):
        self.repo.get_list_by_category_id(INJECTION)
        self.repo.get_summary_list_by_category_id(INJECTION)

    def test_search_still_matches(self):
        self.repo.insert_missing_remote_app_id(
            "org.test.SqlSearch", "UniqueSearchableName", "flathub"
        )
        try:
            results = self.repo.get_list_by_seach("UniqueSearchableName")
            self.assertIn("org.test.SqlSearch", [r.id for r in results])
        finally:
            self.repo.delete_by_id("org.test.SqlSearch")

    def test_category_filter_still_matches(self):
        self.repo.insert_missing_remote_app_id("org.test.SqlCat", "Test", "flathub")
        try:
            self.repo._db.execute(
                "UPDATE appstream SET categoryIdList = ? WHERE id = ?",
                ('["Game"]', "org.test.SqlCat"),
            )
            results = self.repo.get_list_by_category_id("Game")
            self.assertIn("org.test.SqlCat", [r.id for r in results])
        finally:
            self.repo.delete_by_id("org.test.SqlCat")


class InsertRemoteAppTest(unittest.TestCase):
    def setUp(self):
        self.repo = AppstreamRepository()

    def test_url_obj_keeps_homepage(self):
        # Point 22: urlObj was listed twice; SQLite kept the first ('{}')
        # and silently dropped the homepage value.
        self.repo.insert_missing_remote_app_id("org.test.UrlObj", "Test", "testrepo")
        try:
            rows = self.repo._db.execute(
                "SELECT urlObj FROM appstream WHERE id = ?", ("org.test.UrlObj",)
            )
            self.assertEqual(
                json.loads(rows[0]["urlObj"]), {"homepage": "testrepo"}
            )
        finally:
            self.repo.delete_by_id("org.test.UrlObj")

    def test_last_update_stored_in_seconds(self):
        # Point 5: milliseconds made should_update() never fire again.
        self.repo.insert_missing_app_id("org.test.Seconds")
        try:
            before = int(time.time())
            self.repo.update_from_raw_object_with_id("org.test.Seconds", {"name": "Test"})
            rows = self.repo._db.execute(
                "SELECT lastUpdate FROM appstream WHERE id = ?", ("org.test.Seconds",)
            )
            stored = rows[0]["lastUpdate"]
            self.assertGreaterEqual(stored, before - 5)
            self.assertLess(stored, before * 100)  # ms would be ~1000x larger
        finally:
            self.repo.delete_by_id("org.test.Seconds")


if __name__ == "__main__":
    unittest.main()