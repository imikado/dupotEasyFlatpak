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


if __name__ == "__main__":
    unittest.main()