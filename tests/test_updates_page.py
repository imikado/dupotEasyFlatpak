"""Regression tests for audit point 8: runtimes were dropped from the
Updates tab because the installed-reference set only covered --app."""
import threading
import unittest
from types import SimpleNamespace
from unittest import mock

from tests.base import setup_test_data

setup_test_data()

from infrastructure.ui.home import updates_page  # noqa: E402
from infrastructure.ui.home.updates_page import UpdatesPage  # noqa: E402


class _SyncThread:
    """Runs the thread target synchronously so the test stays deterministic."""

    def __init__(self, target=None, args=(), kwargs=None, daemon=None):
        self._target = target
        self._args = args
        self._kwargs = kwargs or {}

    def start(self):
        self._target(*self._args, **self._kwargs)


class RemoveUninstalledTest(unittest.TestCase):
    def test_installed_reference_includes_runtimes(self):
        flatpak_api = mock.Mock()
        flatpak_api.get_installed_app_id_list.return_value = ["org.example.App"]
        flatpak_api.get_installed_runtime_list.return_value = [
            {"id": "org.freedesktop.Platform", "name": "Freedesktop", "version": "23.08", "origin": "flathub"}
        ]
        scheduled = []
        stub = SimpleNamespace(
            _flatpak_api=flatpak_api,
            _apply_remove_uninstalled="apply_fn",
        )

        with mock.patch.object(updates_page.threading, "Thread", _SyncThread), \
             mock.patch.object(
                 updates_page.GLib,
                 "idle_add",
                 side_effect=lambda fn, *a: scheduled.append((fn, a)),
             ):
            UpdatesPage.remove_uninstalled(stub)

        self.assertEqual(len(scheduled), 1)
        fn, args = scheduled[0]
        self.assertEqual(fn, "apply_fn")
        self.assertEqual(
            args[0], {"org.example.App", "org.freedesktop.Platform"}
        )

    def test_apply_remove_keeps_installed_apps_and_runtimes(self):
        removed = []
        kept = []

        class Item:
            def __init__(self, app_id):
                self.app_id = app_id

        app = Item("org.example.App")
        runtime = Item("org.freedesktop.Platform")
        gone = Item("org.example.Gone")

        stub = SimpleNamespace(
            _checkboxes=[(app, "c1"), (runtime, "c2"), (gone, "c3")],
            _rows=[("r1", "g1"), ("r2", "g2"), ("r3", "g3")],
        )

        def remove_items(should_remove):
            for (item, _check), (row, group) in zip(stub._checkboxes, stub._rows):
                (removed if should_remove(item) else kept).append(item.app_id)

        stub._remove_items = remove_items

        result = UpdatesPage._apply_remove_uninstalled(
            stub, {"org.example.App", "org.freedesktop.Platform"}
        )
        self.assertEqual(kept, ["org.example.App", "org.freedesktop.Platform"])
        self.assertEqual(removed, ["org.example.Gone"])
        self.assertEqual(result, updates_page.GLib.SOURCE_REMOVE)


class VersionSubtitleTest(unittest.TestCase):
    def _item(self, cur, new):
        return SimpleNamespace(
            current_version=cur,
            version=new,
            has_current_version=lambda: bool(cur),
        )

    def test_same_version_is_rebuild(self):
        self.assertEqual(
            updates_page._version_subtitle(self._item("3.2.8", "3.2.8")),
            "3.2.8 (rebuild)",
        )

    def test_different_version(self):
        self.assertEqual(
            updates_page._version_subtitle(self._item("1.0", "2.0")), "1.0 → 2.0"
        )

    def test_no_current_version(self):
        self.assertEqual(updates_page._version_subtitle(self._item("", "2.0")), "2.0")


class SequentialUpdateTest(unittest.TestCase):
    def test_updates_run_one_after_another(self):
        items = [
            SimpleNamespace(app_id=f"org.x.A{i}", name=f"A{i}", scope="user", branch="stable")
            for i in range(3)
        ]
        running = {"n": 0, "max": 0}
        calls = []

        def fake_run(cmd, qi, *a, **k):
            running["n"] += 1
            running["max"] = max(running["max"], running["n"])
            calls.append(qi)
            running["n"] -= 1
            return 0

        flatpak_api = mock.Mock()
        flatpak_api.get_update_call.side_effect = lambda a, s, b: ["update", a]
        queue = mock.Mock()
        queue.enqueue.side_effect = lambda app_id, name: f"qi-{app_id}"
        stub = SimpleNamespace(
            _flatpak_api=flatpak_api, _task_finished=mock.Mock()
        )

        with mock.patch.object(updates_page.threading, "Thread", _SyncThread), \
             mock.patch.object(updates_page, "InstallQueueService", return_value=queue), \
             mock.patch.object(updates_page, "run_streamed", side_effect=fake_run):
            UpdatesPage._on_confirm_response(stub, None, "confirm", items)

        self.assertEqual(queue.enqueue.call_count, 3)
        self.assertEqual(calls, ["qi-org.x.A0", "qi-org.x.A1", "qi-org.x.A2"])
        self.assertEqual(running["max"], 1)
        self.assertEqual(stub._task_finished.call_count, 3)

    def test_single_worker_thread_for_all_updates(self):
        items = [
            SimpleNamespace(app_id=f"org.x.B{i}", name=f"B{i}", scope="user", branch="")
            for i in range(3)
        ]
        created = []

        class _CountingThread(_SyncThread):
            def __init__(self, *a, **k):
                created.append(1)
                super().__init__(*a, **k)

        stub = SimpleNamespace(_flatpak_api=mock.Mock(), _task_finished=mock.Mock())
        with mock.patch.object(updates_page.threading, "Thread", _CountingThread), \
             mock.patch.object(updates_page, "InstallQueueService"), \
             mock.patch.object(updates_page, "run_streamed", return_value=0):
            UpdatesPage._on_confirm_response(stub, None, "confirm", items)

        self.assertEqual(len(created), 1)

    def test_failing_command_build_fails_item_and_continues(self):
        items = [
            SimpleNamespace(app_id=f"org.x.C{i}", name=f"C{i}", scope="", branch="")
            for i in range(3)
        ]
        queue_items = {}

        def enqueue(app_id, name):
            queue_items[app_id] = mock.Mock()
            return queue_items[app_id]

        def get_update_call(app_id, scope, branch):
            if app_id == "org.x.C1":
                raise OSError("boom")
            return ["update", app_id]

        flatpak_api = mock.Mock()
        flatpak_api.get_update_call.side_effect = get_update_call
        queue = mock.Mock()
        queue.enqueue.side_effect = enqueue
        stub = SimpleNamespace(_flatpak_api=flatpak_api, _task_finished=mock.Mock())
        run = mock.Mock(return_value=0)

        with mock.patch.object(updates_page.threading, "Thread", _SyncThread), \
             mock.patch.object(updates_page, "InstallQueueService", return_value=queue), \
             mock.patch.object(updates_page, "run_streamed", run), \
             mock.patch.object(updates_page.GLib, "idle_add", lambda fn, *a: fn(*a)):
            UpdatesPage._on_confirm_response(stub, None, "confirm", items)

        self.assertEqual(run.call_count, 2)
        queue_items["org.x.C1"].set_status.assert_called_once_with("failed")
        self.assertEqual(stub._task_finished.call_count, 3)


if __name__ == "__main__":
    unittest.main()