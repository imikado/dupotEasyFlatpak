"""Regression tests for bug B8: the pin was written when the downgrade command
was *built* (so a failed/cancelled downgrade left a phantom pin) and the
history cache was never invalidated.

No real flatpak, no network: subprocess/run_streamed are mocked and the pin
file lives in the temporary test data dir.
"""
import os
import subprocess
import unittest
from unittest import mock

from tests.base import setup_test_data

setup_test_data()

from domain.conf.path_conf import PathConf  # noqa: E402
from infrastructure.api.flatpak_api import FlatpakApi  # noqa: E402
from infrastructure.repository.pinned_apps_repository import PinnedAppsRepository  # noqa: E402

APP = "org.test.App"


def _history_cache():
    return {APP: [mock.Mock(commit="latest111"), mock.Mock(commit="older222")]}


class _PinFileMixin:
    def setUp(self):
        self.api = FlatpakApi()
        self.api._history_cache_by_id_list = _history_cache()
        self.pinned_path = PathConf().get_pinned_app_list_path()
        self._remove()
        self.addCleanup(self._remove)

    def _remove(self):
        if os.path.exists(self.pinned_path):
            os.remove(self.pinned_path)


class GetDowngradeCallPureTest(_PinFileMixin, unittest.TestCase):
    def test_does_not_touch_pinned_repository(self):
        with mock.patch(
            "infrastructure.api.flatpak_api.PinnedAppsRepository"
        ) as repo:
            self.api.get_downgrade_call(APP, "older222", "--user")
            self.api.get_downgrade_call(APP, "latest111", "--system")
        repo.assert_not_called()
        self.assertFalse(os.path.exists(self.pinned_path))

    def test_existing_pin_untouched(self):
        PinnedAppsRepository().insert_or_update(APP, "older222")
        self.api.get_downgrade_call(APP, "latest111", "--user")
        self.assertTrue(PinnedAppsRepository().has_id(APP))


class ApplyPinAfterDowngradeTest(_PinFileMixin, unittest.TestCase):
    def test_creates_pin_when_commit_is_not_latest(self):
        self.api.apply_pin_after_downgrade(APP, "older222")
        pin = PinnedAppsRepository().get_by_id(APP)
        self.assertIsNotNone(pin)
        self.assertEqual(pin.commit, "older222")

    def test_removes_pin_when_commit_is_latest(self):
        PinnedAppsRepository().insert_or_update(APP, "older222")
        self.api.apply_pin_after_downgrade(APP, "latest111")
        self.assertFalse(PinnedAppsRepository().has_id(APP))

    def test_updates_existing_pin(self):
        PinnedAppsRepository().insert_or_update(APP, "older222")
        self.api.apply_pin_after_downgrade(APP, "oldest333")
        self.assertEqual(PinnedAppsRepository().get_by_id(APP).commit, "oldest333")


class InvalidateHistoryCacheTest(_PinFileMixin, unittest.TestCase):
    def test_invalidate_one_app(self):
        self.api._history_cache_by_id_list["other.App"] = [mock.Mock(commit="x")]
        self.api.invalidate_history_cache(APP)
        self.assertNotIn(APP, self.api._history_cache_by_id_list)
        self.assertIn("other.App", self.api._history_cache_by_id_list)

    def test_invalidate_unknown_app_is_harmless(self):
        self.api.invalidate_history_cache("unknown.App")
        self.assertIn(APP, self.api._history_cache_by_id_list)

    def test_invalidate_all(self):
        self.api._history_cache_by_id_list["other.App"] = [mock.Mock(commit="x")]
        self.api.invalidate_history_cache()
        self.assertEqual(self.api._history_cache_by_id_list, {})

    def test_update_by_commit_invalidates_cache(self):
        done = subprocess.CompletedProcess([], 0, "", "")
        with mock.patch.object(subprocess, "run", return_value=done) as run:
            result = self.api.update_version_by_id_and_commit(APP, "older222")
        self.assertIs(result, done)
        self.assertIn("--commit=older222", run.call_args[0][0])
        self.assertNotIn(APP, self.api._history_cache_by_id_list)

    def test_update_by_commit_invalidates_cache_even_on_error(self):
        with mock.patch.object(subprocess, "run", side_effect=OSError("boom")):
            with self.assertRaises(OSError):
                self.api.update_version_by_id_and_commit(APP, "older222")
        self.assertNotIn(APP, self.api._history_cache_by_id_list)


class _SyncThread:
    def __init__(self, target=None, args=(), kwargs=None, daemon=None):
        self._target = target
        self._args = args
        self._kwargs = kwargs or {}

    def start(self):
        self._target(*self._args, **self._kwargs)


class _CallerFlowMixin:
    """Drives the downgrade confirm flow of a caller with a mocked FlatpakApi."""

    def _assert_flow(self, returncode):
        api = self.api_mock
        run_streamed = self.run_streamed_mock
        run_streamed.return_value = returncode
        self.start_flow("older222")
        api.get_downgrade_call.assert_called_once()
        self.assertEqual(api.get_downgrade_call.call_args[0][:2], (APP, "older222"))
        run_streamed.assert_called_once()
        # the cache is always invalidated, pin only on success
        api.invalidate_history_cache.assert_called_with(APP)
        if returncode == 0:
            api.apply_pin_after_downgrade.assert_called_once_with(APP, "older222")
        else:
            api.apply_pin_after_downgrade.assert_not_called()

    def test_success_applies_pin(self):
        self._assert_flow(0)

    def test_failure_does_not_pin(self):
        self._assert_flow(1)

    def test_run_streamed_error_code_does_not_pin(self):
        self._assert_flow(-1)


class AppstreamPageDowngradeFlowTest(_CallerFlowMixin, unittest.TestCase):
    def setUp(self):
        from infrastructure.ui import appstream_page

        self.module = appstream_page
        self.api_mock = mock.Mock()
        self.api_mock.get_history_list_by_id.return_value = ["h"]
        self.api_mock.get_installed_commit_by_id.return_value = "cur"
        self.api_mock.get_installation_scope.return_value = "user"
        self.run_streamed_mock = mock.Mock()

    def start_flow(self, commit):
        m = self.module
        captured = {}

        def fake_dialog(history, on_confirm, current_commit):
            captured["on_confirm"] = on_confirm
            return mock.Mock()

        stub = mock.Mock()
        with mock.patch.object(m, "FlatpakApi", return_value=self.api_mock), \
             mock.patch.object(m, "Gtk", mock.MagicMock()), \
             mock.patch.object(m.threading, "Thread", _SyncThread), \
             mock.patch.object(m.GLib, "idle_add", side_effect=lambda f, *a: f(*a)), \
             mock.patch.object(m, "InstallQueueService"), \
             mock.patch.object(m, "DowngradeDialog", side_effect=fake_dialog), \
             mock.patch.object(m, "run_streamed", self.run_streamed_mock):
            m.AppstreamPage._on_downgrade_clicked(stub, mock.Mock(), APP, "Test")
            captured["on_confirm"](commit)


class InstalledListDowngradeFlowTest(_CallerFlowMixin, unittest.TestCase):
    def setUp(self):
        from infrastructure.ui.shared import installed_list_shared

        self.module = installed_list_shared
        self.api_mock = mock.Mock()
        self.api_mock.get_history_list_by_id.return_value = ["h"]
        self.api_mock.get_installed_commit_by_id.return_value = "cur"
        self.api_mock.get_installation_scope.return_value = "user"
        self.run_streamed_mock = mock.Mock()

    def start_flow(self, commit):
        m = self.module
        captured = {}

        def fake_dialog(history, on_confirm, current_commit):
            captured["on_confirm"] = on_confirm
            return mock.Mock()

        gtk = mock.MagicMock()
        app = mock.Mock(is_local_only=False)
        app.id = APP
        app.getIcon.return_value = "/nonexistent/icon.png"
        with mock.patch.object(m, "FlatpakApi", return_value=self.api_mock), \
             mock.patch.object(m, "Gtk", gtk), \
             mock.patch.object(m, "Adw", mock.MagicMock()), \
             mock.patch.object(m, "Pango", mock.MagicMock()), \
             mock.patch.object(m, "IconsShared", mock.MagicMock()), \
             mock.patch.object(m.threading, "Thread", _SyncThread), \
             mock.patch.object(m.GLib, "idle_add", side_effect=lambda f, *a: f(*a)), \
             mock.patch.object(m, "InstallQueueService"), \
             mock.patch.object(m, "DowngradeDialog", side_effect=fake_dialog), \
             mock.patch.object(m, "run_streamed", self.run_streamed_mock):
            m._make_installed_row(
                app, lambda *_a: None, True, False, False, mock.Mock()
            )
            handlers = [
                c.args[1]
                for c in gtk.Button.return_value.connect.call_args_list
                if getattr(c.args[1], "__name__", "") == "on_downgrade"
            ]
            self.assertEqual(len(handlers), 1)
            handlers[0](None)
            captured["on_confirm"](commit)


if __name__ == "__main__":
    unittest.main()
