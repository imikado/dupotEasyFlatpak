"""Regression tests for audit points 3 (queue callbacks must run on the GTK
UI thread) and 45 (duplicate external pid registration race)."""
import threading
import unittest

from tests.base import pump_main_loop, setup_test_data

setup_test_data()

from infrastructure.service.install_queue_service import InstallQueueService  # noqa: E402


class QueueMarshallingTest(unittest.TestCase):
    def setUp(self):
        self.service = InstallQueueService()
        self.main_ident = threading.get_ident()
        self.change_idents = []
        self.service.subscribe_changes(self._on_change)
        self.addCleanup(self.service.unsubscribe_changes, self._on_change)

    def _on_change(self):
        self.change_idents.append(threading.get_ident())

    def _run_in_thread(self, fn):
        result = []
        t = threading.Thread(target=lambda: result.append(fn()))
        t.start()
        t.join()
        return result[0]

    def test_enqueue_from_worker_notifies_on_ui_thread(self):
        self._run_in_thread(
            lambda: self.service.enqueue("org.test.QueueA", "Test A")
        )
        self.assertEqual(self.change_idents, [])  # not called synchronously
        pump_main_loop()
        self.assertEqual(self.change_idents, [self.main_ident])

    def test_set_status_from_worker_notifies_on_ui_thread(self):
        item = self.service.enqueue("org.test.QueueB", "Test B")
        idents = []
        cb = lambda status: idents.append(threading.get_ident())
        item.subscribe_status(cb)
        self.addCleanup(item.unsubscribe_status, cb)

        self._run_in_thread(lambda: item.set_status("done"))
        self.assertEqual(item.status, "done")
        self.assertEqual(idents, [])
        pump_main_loop()
        self.assertEqual(idents, [self.main_ident])

    def test_append_output_from_worker_notifies_on_ui_thread(self):
        item = self.service.enqueue("org.test.QueueC", "Test C")
        idents = []
        cb = lambda line: idents.append(threading.get_ident())
        item.subscribe_output(cb)
        self.addCleanup(item.unsubscribe_output, cb)

        self._run_in_thread(lambda: item.append_output("line\n"))
        self.assertIn("line\n", item.output_lines)
        self.assertEqual(idents, [])
        pump_main_loop()
        self.assertEqual(idents, [self.main_ident])


class EnqueueExternalRaceTest(unittest.TestCase):
    def setUp(self):
        self.service = InstallQueueService()

    def test_duplicate_pid_returns_none(self):
        pid = 999991
        first = self.service.enqueue_external(pid, "org.test.Ext", "Ext")
        self.assertIsNotNone(first)
        try:
            self.assertIsNone(
                self.service.enqueue_external(pid, "org.test.Ext", "Ext")
            )
        finally:
            self.service._items.remove(first)

    def test_concurrent_same_pid_registers_once(self):
        pid = 999992
        barrier = threading.Barrier(8)
        results = []

        def worker():
            barrier.wait()
            results.append(
                self.service.enqueue_external(pid, "org.test.ExtRace", "Ext")
            )

        threads = [threading.Thread(target=worker) for _ in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        registered = [r for r in results if r is not None]
        try:
            self.assertEqual(len(registered), 1)
        finally:
            for item in registered:
                self.service._items.remove(item)


class QueueCallbackRunsOnceTest(unittest.TestCase):
    """A subscriber returning a truthy value (e.g. a lambda wrapping
    GLib.idle_add, which returns a source id) must not be re-run forever
    by GLib — that loop rebuilt the Pending list endlessly and ate GBs."""

    def test_truthy_status_callback_runs_once(self):
        item = InstallQueueService().enqueue("org.test.QueueOnce", "Once")
        calls = []

        def cb(status):
            calls.append(status)
            return 42

        item.subscribe_status(cb)
        self.addCleanup(item.unsubscribe_status, cb)
        item.set_status("done")
        for _ in range(5):
            pump_main_loop()
        self.assertEqual(calls, ["done"])


class ServiceItemStatusTest(unittest.TestCase):
    """Long-lived UI listens to every item through one removable service
    callback instead of per-item lambdas that pin old widget trees."""

    def test_item_status_reaches_service_subscribers_and_unsubscribes(self):
        service = InstallQueueService()
        calls = []
        cb = lambda item, status: calls.append((item.app_id, status))
        service.subscribe_item_status(cb)
        item = service.enqueue("org.test.SvcStatus", "Svc")
        item.set_status("done")
        pump_main_loop()
        self.assertEqual(calls, [("org.test.SvcStatus", "done")])

        service.unsubscribe_item_status(cb)
        item.set_status("failed")
        pump_main_loop()
        self.assertEqual(len(calls), 1)

class ClearFinishedTest(unittest.TestCase):
    def test_clear_keeps_running_items_only(self):
        service = InstallQueueService()
        running = service.enqueue("org.test.Running", "Running")
        done = service.enqueue("org.test.Done", "Done")
        failed = service.enqueue("org.test.Failed", "Failed")
        done.status = "done"
        failed.status = "failed"
        try:
            self.assertGreaterEqual(service.clear_finished(), 2)
            items = service.get_all()
            self.assertIn(running, items)
            self.assertNotIn(done, items)
            self.assertNotIn(failed, items)
            self.assertEqual(service.clear_finished(), 0)
        finally:
            service._items.remove(running)


if __name__ == "__main__":
    unittest.main()
