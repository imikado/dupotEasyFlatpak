"""Regression tests for audit point 11: shared SQLite connection must
serialize writes, and singletons must be unique across threads."""
import sqlite3
import threading
import unittest

from tests.base import setup_test_data

setup_test_data()

from domain.conf.path_conf import PathConf  # noqa: E402
from infrastructure.api.database_api import DatabaseApi  # noqa: E402
from infrastructure.api.flatpak_api import FlatpakApi  # noqa: E402
from infrastructure.service.install_queue_service import InstallQueueService  # noqa: E402


class ConcurrentWritesTest(unittest.TestCase):
    def test_parallel_writes_are_all_persisted(self):
        errors = []
        prefix = "zzconc"

        def worker(n):
            try:
                db = DatabaseApi()
                for i in range(20):
                    db.execute(
                        "INSERT OR REPLACE INTO apicache (id, content) VALUES (?, ?)",
                        (f"{prefix}{n}-{i}", "{}"),
                    )
            except Exception as e:
                errors.append(e)

        threads = [threading.Thread(target=worker, args=(n,)) for n in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        self.assertEqual(errors, [])
        db = DatabaseApi()
        try:
            rows = db.execute(
                "SELECT COUNT(*) AS c FROM apicache WHERE id LIKE ?", (prefix + "%",)
            )
            self.assertEqual(rows[0]["c"], 160)
            # commit must be visible to a separate connection too
            with sqlite3.connect(PathConf().get_database_path()) as other:
                count = other.execute(
                    "SELECT COUNT(*) FROM apicache WHERE id LIKE ?", (prefix + "%",)
                ).fetchone()[0]
            self.assertEqual(count, 160)
        finally:
            db.execute("DELETE FROM apicache WHERE id LIKE ?", (prefix + "%",))


class SingletonTest(unittest.TestCase):
    def test_singletons_unique_across_threads(self):
        for cls in (DatabaseApi, FlatpakApi, InstallQueueService):
            instances = []
            threads = [
                threading.Thread(target=lambda: instances.append(id(cls())))
                for _ in range(10)
            ]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            self.assertEqual(len(set(instances)), 1, cls.__name__)


if __name__ == "__main__":
    unittest.main()