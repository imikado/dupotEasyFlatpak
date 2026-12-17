"""Behavioural regression tests for the Pending tab / queue memory leaks:
subscriptions must not pile up on queue items, finished items can be
cleared, icons are not pinned before being shown, and a stale Installed
refresh does not duplicate cards."""
import unittest
from types import SimpleNamespace
from unittest import mock

from tests.base import pump_main_loop, setup_test_data

setup_test_data()

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk  # noqa: E402

from infrastructure.service.install_queue_service import InstallQueueService  # noqa: E402

HAS_DISPLAY = Gtk.init_check()
if HAS_DISPLAY:
    Adw.init()
    from infrastructure.ui.home import pending_list_page  # noqa: E402
    from infrastructure.ui.home.pending_list_page import (  # noqa: E402
        PendingOutputPage,
        PendingPage,
    )
    from infrastructure.ui.shared.icons_shared import IconsShared  # noqa: E402

from infrastructure.ui.home import installed_page  # noqa: E402
from infrastructure.ui.home.installed_page import InstalledPage  # noqa: E402


class _QueueTestCase(unittest.TestCase):
    """Snapshot/restore the singleton queue so tests stay independent."""

    def setUp(self):
        self.service = InstallQueueService()
        saved_items = list(self.service._items)
        saved_changes = list(self.service._change_callbacks)
        saved_status = list(self.service._item_status_callbacks)

        def restore():
            pump_main_loop(50)
            self.service._items = saved_items
            self.service._change_callbacks = saved_changes
            self.service._item_status_callbacks = saved_status

        self.addCleanup(restore)


class ClearFinishedNotifiesTest(_QueueTestCase):
    def test_clear_notifies_change_subscribers(self):
        calls = []
        cb = lambda: calls.append(1)
        item = self.service.enqueue("org.test.ClearNotify", "N")
        item.status = "done"
        pump_main_loop(50)
        self.service.subscribe_changes(cb)
        self.service.clear_finished()
        pump_main_loop(50)
        self.assertEqual(calls, [1])

    def test_clear_with_nothing_finished_is_silent(self):
        calls = []
        self.service._items = [self.service.enqueue("org.test.Run", "R")]
        pump_main_loop(50)
        self.service.subscribe_changes(lambda: calls.append(1))
        self.assertEqual(self.service.clear_finished(), 0)
        pump_main_loop(50)
        self.assertEqual(calls, [])

    def test_new_items_are_not_announced(self):
        self.assertFalse(self.service.enqueue("org.test.Ann", "A").announced)


@unittest.skipUnless(HAS_DISPLAY, "needs a display for GTK widgets")
class PendingOutputPageSubscriptionTest(_QueueTestCase):
    def test_hidden_page_releases_item_subscriptions(self):
        item = self.service.enqueue("org.test.Out", "Out")
        for _ in range(10):
            page = PendingOutputPage(item)
            self.assertEqual(len(item._status_callbacks), 1)
            self.assertEqual(len(item._output_callbacks), 1)
            page.emit("hidden")
        self.assertEqual(item._status_callbacks, [])
        self.assertEqual(item._output_callbacks, [])

    def test_finished_item_shows_final_state_without_subscribing(self):
        item = self.service.enqueue("org.test.Done", "Done")
        item.status = "done"
        page = PendingOutputPage(item)
        self.assertEqual(item._status_callbacks, [])
        self.assertEqual(page._action_label.get_text(), "Done")
        self.assertEqual(page._progress_bar.get_fraction(), 1.0)

    def test_finished_external_item_does_not_pulse(self):
        item = self.service.enqueue_external(987654, "org.test.Ext", "Ext", "update")
        item.status = "done"
        page = PendingOutputPage(item)
        self.assertIsNone(page._pulse_source)
        page.emit("hidden")

    def test_running_external_item_pulse_stops_when_hidden(self):
        item = self.service.enqueue_external(987655, "org.test.Ext2", "Ext", "install")
        page = PendingOutputPage(item)
        self.assertIsNotNone(page._pulse_source)
        page.emit("hidden")
        self.assertIsNone(page._pulse_source)

    def test_status_change_updates_open_page(self):
        item = self.service.enqueue("org.test.Live", "Live")
        page = PendingOutputPage(item)
        item.set_status("failed")
        pump_main_loop(50)
        self.assertEqual(page._action_label.get_text(), "Failed")
        page.emit("hidden")


@unittest.skipUnless(HAS_DISPLAY, "needs a display for GTK widgets")
class PendingPageSubscriptionTest(_QueueTestCase):
    def _make_page(self):
        with mock.patch.object(pending_list_page.threading, "Thread"):
            page = PendingPage(self.service, lambda _p: None)
        self.addCleanup(self.service.unsubscribe_changes, page._rebuild)
        self.addCleanup(self.service.unsubscribe_item_status, page._on_item_status)
        return page

    def test_rebuild_does_not_subscribe_to_items(self):
        page = self._make_page()
        items = [self.service.enqueue(f"org.test.P{i}", f"P{i}") for i in range(3)]
        for _ in range(5):
            page._rebuild()
        items[0].set_status("done")
        pump_main_loop(50)
        for item in items:
            self.assertEqual(item._status_callbacks, [])

    def test_page_listens_once_on_the_service(self):
        before = len(self.service._item_status_callbacks)
        page = self._make_page()
        self.assertEqual(len(self.service._item_status_callbacks), before + 1)
        self.service.unsubscribe_item_status(page._on_item_status)
        self.assertEqual(len(self.service._item_status_callbacks), before)

    def test_clear_button_visibility_and_action(self):
        self.service._items = []
        page = self._make_page()
        running = self.service.enqueue("org.test.Running", "Running")
        pump_main_loop(50)
        self.assertFalse(page._clear_btn.get_visible())

        done = self.service.enqueue("org.test.Finished", "Finished")
        done.set_status("done")
        pump_main_loop(50)
        self.assertTrue(page._clear_btn.get_visible())

        page._clear_btn.emit("clicked")
        pump_main_loop(50)
        self.assertEqual(self.service.get_all(), [running])
        self.assertFalse(page._clear_btn.get_visible())


@unittest.skipUnless(HAS_DISPLAY, "needs a display for GTK widgets")
class IconTrackingTest(unittest.TestCase):
    def test_unshown_icons_are_not_tracked(self):
        before = len(IconsShared._tracked_images)
        images = [
            IconsShared().get_icon_by_name(IconsShared.ICON_PENDING)
            for _ in range(50)
        ]
        self.assertEqual(len(images), 50)
        self.assertEqual(len(IconsShared._tracked_images), before)

    def test_track_untrack_roundtrip(self):
        img = Gtk.Image()
        IconsShared._track_image(img, IconsShared.ICON_PENDING)
        self.assertIn(img, [i for i, _n in IconsShared._tracked_images])
        IconsShared._untrack_image(img)
        self.assertNotIn(img, [i for i, _n in IconsShared._tracked_images])


class InstalledRefreshRaceTest(unittest.TestCase):
    def test_stale_load_is_ignored(self):
        stub = SimpleNamespace(
            _generation=2,
            _grid=mock.Mock(),
            _stack=mock.Mock(),
            _appstream_repository=mock.Mock(),
        )
        InstalledPage._apply(stub, ["org.example.App"], 1)
        stub._grid.append.assert_not_called()
        stub._appstream_repository.get_list_by_id_list_ordered.assert_not_called()
        stub._stack.set_visible_child_name.assert_not_called()

    def test_refresh_bumps_generation_and_passes_it_to_loader(self):
        stub = SimpleNamespace(
            _generation=0, _grid=mock.Mock(), _stack=mock.Mock(), _load="load"
        )
        with mock.patch.object(installed_page.threading, "Thread") as thread:
            InstalledPage.refresh(stub)
            InstalledPage.refresh(stub)
        self.assertEqual(stub._generation, 2)
        self.assertEqual(thread.call_args.kwargs["args"], (2,))


if __name__ == "__main__":
    unittest.main()
