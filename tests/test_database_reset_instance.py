"""B6: replacing the SQLite file while the singleton connection is open.
DatabaseApi.reset_instance() closes the connection and forgets the singleton so
the next DatabaseApi() reads the replaced file (what main.py does before copying)."""
import os
import re
import shutil
import sqlite3
import tempfile
import unittest

from tests.base import REPO_ROOT, setup_test_data

setup_test_data()

from domain.conf.path_conf import PathConf  # noqa: E402
from infrastructure.api.database_api import DatabaseApi  # noqa: E402
from infrastructure.repository.appstream_repository import AppstreamRepository  # noqa: E402

MARKER = "org.test.ReplacedDbMarker"


class ResetInstanceTest(unittest.TestCase):
    def setUp(self):
        self.db_path = PathConf().get_database_path()
        self.tmp = tempfile.mkdtemp(prefix="efp-reset-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        # Make sure the singleton is open on the shared temp DB, then keep a
        # pristine copy to put back so other test modules are unaffected.
        DatabaseApi()
        self.backup = os.path.join(self.tmp, "backup.db")
        shutil.copyfile(self.db_path, self.backup)
        self.addCleanup(self._restore)

    def _restore(self):
        DatabaseApi.reset_instance()
        shutil.copyfile(self.backup, self.db_path)
        DatabaseApi()  # reopen on the restored file for the following tests

    def _make_other_db(self) -> str:
        other = os.path.join(self.tmp, "other.db")
        shutil.copyfile(self.backup, other)
        conn = sqlite3.connect(other)
        conn.execute(
            "INSERT INTO appstream (id, name, lastUpdate, flatpakRepoIdList) VALUES (?, ?, 0, '[]')",
            (MARKER, "Marker"),
        )
        conn.commit()
        conn.close()
        return other

    def test_new_content_visible_after_reset_and_copy(self):
        other = self._make_other_db()
        self.assertIsNone(AppstreamRepository().get_by_id(MARKER))

        old = DatabaseApi()
        DatabaseApi.reset_instance()
        shutil.copyfile(other, self.db_path)

        new = DatabaseApi()
        self.assertIsNot(new, old)
        found = AppstreamRepository().get_by_id(MARKER)
        self.assertIsNotNone(found)
        self.assertEqual(found.name, "Marker")

    def test_old_connection_is_closed(self):
        old = DatabaseApi()
        DatabaseApi.reset_instance()
        with self.assertRaises(sqlite3.ProgrammingError):
            old.execute("SELECT 1")

    def test_reset_without_instance_is_harmless(self):
        DatabaseApi.reset_instance()
        DatabaseApi.reset_instance()
        self.assertEqual(DatabaseApi().execute("SELECT 1 AS one")[0]["one"], 1)

    def test_singleton_still_shared_after_reopen(self):
        DatabaseApi.reset_instance()
        self.assertIs(DatabaseApi(), DatabaseApi())


class MainResetsBeforeCopyTest(unittest.TestCase):
    def test_main_resets_singleton_before_copying_db_files(self):
        with open(os.path.join(REPO_ROOT, "src", "main.py"), encoding="utf-8") as handle:
            source = handle.read()
        reset = re.search(r"DatabaseApi\.reset_instance\(\)", source)
        copy = re.search(r"for path_to_copy_loop in file_path_to_copy_list:", source)
        self.assertIsNotNone(reset, "main.py must reset the DatabaseApi singleton")
        self.assertIsNotNone(copy)
        self.assertLess(reset.start(), copy.start())


if __name__ == "__main__":
    unittest.main()
