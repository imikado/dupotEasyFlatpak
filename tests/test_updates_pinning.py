"""Regression tests for bug B3 on UpdatesPage: "Update all" must not undo the
downgrade of pinned apps, a voluntary update releases the pin, and the
`Update ({n})` counter only counts ticked rows.

No GTK widget is instantiated (stubs/mocks, like test_updates_page.py); no
real flatpak is run. The pin file lives in the temporary test data dir.
"""
import contextlib
import io
import os
import unittest
from types import SimpleNamespace
from unittest import mock

from tests.base import setup_test_data

setup_test_data()

from domain.conf.path_conf import PathConf  # noqa: E402
from infrastructure.repository.pinned_apps_repository import PinnedAppsRepository  # noqa: E402
from infrastructure.ui.home import updates_page  # noqa: E402
from infrastructure.ui.home.updates_page import UpdatesPage  # noqa: E402


class _SyncThread:
    def __init__(self, target=None, args=(), kwargs=None, daemon=None):
        self._target = target
        self._args = args
        self._kwargs = kwargs or {}

    def start(self):
        self._target(*self._args, **self._kwargs)


def _item(app_id):
    return SimpleNamespace(
        app_id=app_id, name=app_id, scope="user", branch="stable"
    )


class _Check:
    def __init__(self, active=True):
        self._active = active

    def get_active(self):
        return self._active

    def set_active(self, value):
        self._active = value

    def set_valign(self, *_a):
        pass

    def connect(self, *_a):
        pass


class _PinFileMixin:
    def setUp(self):
        self.pinned_path = PathConf().get_pinned_app_list_path()
        self._remove()
        self.addCleanup(self._remove)

    def _remove(self):
        if os.path.exists(self.pinned_path):
            os.remove(self.pinned_path)


class UpdateAllWithPinnedTest(_PinFileMixin, unittest.TestCase):
    def _run_update_all(self, items, pinned_ids):
        flatpak_api = mock.Mock()
        flatpak_api.get_update_call.side_effect = lambda a, s, b: ["update", a]
        queue = mock.Mock()
        queue.enqueue.side_effect = lambda app_id, name, **k: f"qi-{app_id}"
        stub = SimpleNamespace(
            _flatpak_api=flatpak_api,
            _checkboxes=[(it, _Check()) for it in items],
            _pinned_app_id_list=pinned_ids,
            _task_finished=mock.Mock(),
        )
        stub._on_confirm_response = (
            lambda *a: UpdatesPage._on_confirm_response(stub, *a)
        )
        with mock.patch.object(updates_page.threading, "Thread", _SyncThread), \
             mock.patch.object(updates_page, "InstallQueueService", return_value=queue), \
             mock.patch.object(updates_page, "run_streamed", return_value=0) as run:
            UpdatesPage._on_confirm_update_all_response(stub, None, "confirm")
        return flatpak_api, queue, run

    def test_pinned_app_prevents_global_update(self):
        items = [_item("a.A"), _item("b.B"), _item("c.C")]
        api, queue, run = self._run_update_all(items, ["b.B"])
        api.get_update_all_user_scope_call.assert_not_called()
        api.get_update_all_system_scope_call.assert_not_called()
        # non-pinned apps are updated one by one, the pinned one is untouched
        self.assertEqual(
            [c.args[0] for c in api.get_update_call.call_args_list],
            ["a.A", "c.C"],
        )
        self.assertEqual(run.call_count, 2)
        self.assertEqual(
            [c.args[0] for c in queue.enqueue.call_args_list], ["a.A", "c.C"]
        )

    def test_only_pinned_apps_updates_nothing(self):
        api, queue, run = self._run_update_all([_item("b.B")], ["b.B"])
        api.get_update_all_user_scope_call.assert_not_called()
        api.get_update_all_system_scope_call.assert_not_called()
        api.get_update_call.assert_not_called()
        run.assert_not_called()

    def test_no_pinned_app_keeps_global_update(self):
        api, queue, run = self._run_update_all([_item("a.A")], [])
        api.get_update_all_user_scope_call.assert_called_once()
        api.get_update_all_system_scope_call.assert_called_once()
        api.get_update_call.assert_not_called()
        self.assertEqual(run.call_count, 2)

    def test_cancel_does_nothing(self):
        stub = SimpleNamespace(
            _flatpak_api=mock.Mock(), _checkboxes=[], _pinned_app_id_list=[]
        )
        UpdatesPage._on_confirm_update_all_response(stub, None, "cancel")
        stub._flatpak_api.get_update_all_user_scope_call.assert_not_called()


class VoluntaryUpdateReleasesPinTest(_PinFileMixin, unittest.TestCase):
    def _confirm(self, items, returncode, pinned_ids):
        flatpak_api = mock.Mock()
        flatpak_api.get_update_call.side_effect = lambda a, s, b: ["update", a]
        queue = mock.Mock()
        queue.enqueue.side_effect = lambda app_id, name, **k: f"qi-{app_id}"
        stub = SimpleNamespace(
            _flatpak_api=flatpak_api,
            _task_finished=mock.Mock(),
            _pinned_app_id_list=pinned_ids,
        )
        with mock.patch.object(updates_page.threading, "Thread", _SyncThread), \
             mock.patch.object(updates_page, "InstallQueueService", return_value=queue), \
             mock.patch.object(updates_page, "run_streamed", return_value=returncode):
            UpdatesPage._on_confirm_response(stub, None, "confirm", items)
        return stub

    def test_pin_deleted_after_successful_update(self):
        PinnedAppsRepository().insert_or_update("a.A", "old111")
        PinnedAppsRepository().insert_or_update("b.B", "old222")
        self._confirm([_item("a.A")], 0, ["a.A", "b.B"])
        repo = PinnedAppsRepository()  # re-read from disk
        self.assertFalse(repo.has_id("a.A"))
        self.assertTrue(repo.has_id("b.B"))

    def test_pin_kept_after_failed_update(self):
        PinnedAppsRepository().insert_or_update("a.A", "old111")
        self._confirm([_item("a.A")], 1, ["a.A"])
        self.assertTrue(PinnedAppsRepository().has_id("a.A"))

    def test_unpinned_app_does_not_touch_pins(self):
        PinnedAppsRepository().insert_or_update("b.B", "old222")
        self._confirm([_item("a.A")], 0, ["b.B"])
        self.assertTrue(PinnedAppsRepository().has_id("b.B"))

    def test_delete_failure_does_not_break_the_loop(self):
        items = [_item("a.A"), _item("c.C")]
        with mock.patch.object(updates_page, "PinnedAppsRepository") as repo, \
             contextlib.redirect_stdout(io.StringIO()):
            repo.return_value.delete.side_effect = OSError("disk full")
            stub = self._confirm(items, 0, ["a.A"])
        repo.return_value.delete.assert_called_once_with("a.A")
        # both items were processed despite the failing delete
        self.assertEqual(stub._task_finished.call_count, 2)


class ApplyCounterTest(unittest.TestCase):
    def test_counter_counts_only_ticked_rows(self):
        items = [
            SimpleNamespace(
                app_id=a,
                name=a,
                version="2.0",
                current_version="1.0",
                has_version=lambda: True,
                has_current_version=lambda: True,
            )
            for a in ("a.A", "b.B", "c.C")
        ]
        action_bar = mock.Mock()
        update_btn = mock.Mock()
        select_all_btn = mock.Mock()
        stub = SimpleNamespace(
            _load_generation=1,
            _checkboxes=[],
            _rows=[],
            _stack=mock.Mock(),
            _action_bar=action_bar,
            _update_btn=update_btn,
            _select_all_btn=select_all_btn,
            _on_loaded=None,
            _group_forge=mock.Mock(),
            _group_with_version=mock.Mock(),
            _group_without_version=mock.Mock(),
            _groups=[],
            _pinned_app_id_list=["b.B"],
            _bulk_updating=False,
            _on_check_toggled=lambda *_a: None,
        )
        stub.is_pinned = lambda app_id: UpdatesPage.is_pinned(stub, app_id)
        stub._refresh_groups_visibility = lambda: None
        stub._refresh_action_bar = lambda: UpdatesPage._refresh_action_bar(stub)

        gtk = mock.MagicMock()
        gtk.CheckButton.side_effect = lambda: _Check(active=False)
        with mock.patch.object(updates_page, "Gtk", gtk), \
             mock.patch.object(updates_page, "Adw", mock.MagicMock()):
            UpdatesPage._apply(stub, items, 1)

        ticked = [it.app_id for it, chk in stub._checkboxes if chk.get_active()]
        self.assertEqual(ticked, ["a.A", "c.C"])
        update_btn.set_label.assert_called_with("Update (2)")
        select_all_btn.set_label.assert_called_with("Select all")


if __name__ == "__main__":
    unittest.main()
