"""Regression tests: external process detection runs once, skips our own
in-flight installs, polling uses a patchable interval, and the close warning
ignores external processes."""
import unittest
from types import SimpleNamespace
from unittest import mock

from tests.base import pump_main_loop, setup_test_data

setup_test_data()

from infrastructure.service.install_queue_service import InstallQueueService  # noqa: E402
from infrastructure.ui.home import pending_list_page  # noqa: E402
from infrastructure.ui.home.pending_list_page import PendingPage  # noqa: E402


class _Base(unittest.TestCase):
    def setUp(self):
        self.service = InstallQueueService()
        self._before = list(self.service._items)
        self.service._external_detection_claimed = False

    def tearDown(self):
        self.service._items[:] = self._before
        self.service._external_detection_claimed = False


class DetectExternalTest(_Base):
    def _run(self, procs):
        stub = SimpleNamespace(_queue_service=self.service, _monitor_pid=mock.Mock())
        api = mock.Mock()
        api.get_running_flatpak_processes.return_value = procs
        fake_thread = mock.Mock()
        with mock.patch.object(pending_list_page, "FlatpakApi", return_value=api), \
                mock.patch.object(pending_list_page.threading, "Thread", return_value=fake_thread):
            PendingPage._detect_external(stub)
        return api, fake_thread

    def test_runs_only_once(self):
        procs = [{"pid": 424242, "app_id": "org.ext.One", "action": "install"}]
        api, _ = self._run(procs)
        self.assertEqual(api.get_running_flatpak_processes.call_count, 1)
        api2, _ = self._run(procs)
        self.assertEqual(api2.get_running_flatpak_processes.call_count, 0)
        ext = [i for i in self.service.get_all() if i.external_pid == 424242]
        self.assertEqual(len(ext), 1)

    def test_skips_process_matching_own_inflight_item(self):
        self.service.enqueue("org.own.App", "Own")
        self._run([{"pid": 515151, "app_id": "org.own.App", "action": "install"}])
        self.assertEqual(
            [i for i in self.service.get_all() if i.external_pid == 515151], []
        )

    def test_registers_unrelated_process(self):
        self.service.enqueue("org.own.App", "Own")
        self._run([{"pid": 616161, "app_id": "org.other.App", "action": "install"}])
        self.assertEqual(
            len([i for i in self.service.get_all() if i.external_pid == 616161]), 1
        )


class MonitorPidTest(_Base):
    def test_uses_poll_constant_and_sets_done(self):
        item = mock.Mock()
        api = mock.Mock()
        api.wait_pid_exit.return_value = False
        api.is_pid_running.side_effect = [True, False]
        with mock.patch.object(pending_list_page, "_EXTERNAL_POLL_SECONDS", 7), \
                mock.patch.object(pending_list_page.time, "sleep") as sleep, \
                mock.patch.object(pending_list_page.GLib, "idle_add") as idle:
            PendingPage._monitor_pid(SimpleNamespace(), 1234, item, api)
        sleep.assert_called_once_with(7)
        idle.assert_called_once_with(item.set_status, "done")

    def test_single_host_wait_skips_polling(self):
        item = mock.Mock()
        api = mock.Mock()
        api.wait_pid_exit.return_value = True
        with mock.patch.object(pending_list_page.time, "sleep") as sleep, \
                mock.patch.object(pending_list_page.GLib, "idle_add") as idle:
            PendingPage._monitor_pid(SimpleNamespace(), 1234, item, api)
        api.is_pid_running.assert_not_called()
        sleep.assert_not_called()
        idle.assert_called_once_with(item.set_status, "done")

    def test_default_interval_is_five(self):
        self.assertEqual(pending_list_page._EXTERNAL_POLL_SECONDS, 5)


class CloseRequestTest(_Base):
    def test_external_only_does_not_block_close(self):
        from infrastructure.ui import app_window
        item = self.service.enqueue_external(727272, "org.ext.X", "X", "install")
        self.assertIsNotNone(item)
        with mock.patch.object(app_window.Adw, "AlertDialog") as dlg:
            result = app_window.MainWindow._on_close_request(SimpleNamespace(), None)
        self.assertFalse(result)
        dlg.assert_not_called()

    def test_own_installing_item_still_prompts(self):
        from infrastructure.ui import app_window
        self.service.enqueue("org.own.Y", "Y")
        with mock.patch.object(app_window.Adw, "AlertDialog") as dlg:
            stub = SimpleNamespace(_on_close_confirmed=mock.Mock())
            result = app_window.MainWindow._on_close_request(stub, None)
        self.assertTrue(result)
        dlg.assert_called_once()


if __name__ == "__main__":
    unittest.main()
