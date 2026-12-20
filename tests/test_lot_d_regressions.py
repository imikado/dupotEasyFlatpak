"""Regression tests for the Lot D fixes (BUGS_A_CORRIGER.md):

* B10 - ``classify_line`` and ``PendingOutputPage._dispatch_line``: items
  flagged ``show_output_default`` have no visible progress bar, so every line
  (even one containing "42%") must go to the log, not to the progress update.
* B12 - the "Uninstall" dialog must read ``delete_toggle.get_active()`` on the
  main thread (in the response callback) *before* the worker thread starts,
  never from the worker thread (GTK is not thread-safe).

No real ``flatpak`` is run, no widget is instantiated: GTK modules are mocked
for B12 and ``_dispatch_line`` is called unbound on a ``MagicMock`` self.
"""
import unittest
from types import SimpleNamespace
from unittest import mock

from tests.base import setup_test_data

setup_test_data()

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk  # noqa: E402

HAS_DISPLAY = Gtk.init_check()
if HAS_DISPLAY:
    Adw.init()
    from infrastructure.ui.home import pending_list_page  # noqa: E402
    from infrastructure.ui.home.pending_list_page import PendingOutputPage  # noqa: E402

from infrastructure.ui.shared import installed_list_shared  # noqa: E402


@unittest.skipUnless(HAS_DISPLAY, "needs a display to define Adw.NavigationPage subclasses")
class ClassifyLineTest(unittest.TestCase):
    """B10 - pure classification of a cleaned output line."""

    def test_progress_line(self):
        self.assertEqual(
            pending_list_page.classify_line("Installing 1/2... 44% 243.4 kB/s 00:54"),
            "progress",
        )

    def test_bare_percentage_is_progress(self):
        self.assertEqual(pending_list_page.classify_line("42%"), "progress")

    def test_action_line(self):
        self.assertEqual(pending_list_page.classify_line("Updating 1/8..."), "action")

    def test_plain_log_line(self):
        self.assertEqual(
            pending_list_page.classify_line("Warning: something happened"), "log"
        )


@unittest.skipUnless(HAS_DISPLAY, "needs a display to define Adw.NavigationPage subclasses")
class DispatchLineTest(unittest.TestCase):
    """B10 - ``_dispatch_line`` routing, depending on ``show_output_default``."""

    def _page(self, show_output_default: bool):
        page = mock.MagicMock()
        page._item.show_output_default = show_output_default
        page._parse_action = PendingOutputPage._parse_action
        return page

    def test_output_only_item_percentage_goes_to_log(self):
        page = self._page(True)
        line = "Downloading 42% done\n"
        PendingOutputPage._dispatch_line(page, line)
        page._append_log.assert_called_once_with(line)
        page._update_progress.assert_not_called()

    def test_output_only_item_action_line_goes_to_log(self):
        page = self._page(True)
        line = "Updating 1/8...\n"
        PendingOutputPage._dispatch_line(page, line)
        page._append_log.assert_called_once_with(line)
        page._update_progress.assert_not_called()

    def test_empty_line_ignored_in_both_modes(self):
        for flag in (True, False):
            page = self._page(flag)
            PendingOutputPage._dispatch_line(page, "  [abc]  \r\n")
            page._append_log.assert_not_called()
            page._update_progress.assert_not_called()

    # Unchanged behaviour (already true before the fix) -------------------
    def test_normal_item_percentage_updates_progress_unchanged(self):
        page = self._page(False)
        PendingOutputPage._dispatch_line(page, "Installing... 42% 10 kB/s 00:05\n")
        page._update_progress.assert_called_once_with(0.42, "10 kB/s", "00:05", page._last_action)
        page._append_log.assert_not_called()

    def test_normal_item_action_stored_not_logged_unchanged(self):
        page = self._page(False)
        PendingOutputPage._dispatch_line(page, "Updating 1/8...\n")
        self.assertEqual(page._last_action, "Updating 1/8")
        page._append_log.assert_not_called()
        page._update_progress.assert_not_called()

    def test_normal_item_plain_line_logged_unchanged(self):
        page = self._page(False)
        line = "Some plain message\n"
        PendingOutputPage._dispatch_line(page, line)
        page._append_log.assert_called_once_with(line)


class UninstallToggleThreadTest(unittest.TestCase):
    """B12 - ``delete_toggle.get_active()`` is read before the thread starts."""

    def _build(self):
        """Run _make_installed_row with mocked GTK and return the pieces."""
        buttons = {}

        def make_button(*args, **kwargs):
            btn = mock.MagicMock()
            buttons[kwargs.get("label")] = btn
            return btn

        gtk = mock.MagicMock()
        gtk.Button.side_effect = make_button
        adw = mock.MagicMock()
        app = SimpleNamespace(
            id="org.example.App",
            getIcon=lambda: "/nonexistent/icon.png",
            getName=lambda: "App",
            getSummary=lambda: "Summary",
            is_local_only=True,  # skip the downgrade button
        )
        with mock.patch.multiple(
            installed_list_shared,
            Gtk=gtk,
            Adw=adw,
            Pango=mock.MagicMock(),
            IconsShared=mock.MagicMock(),
        ):
            installed_list_shared._make_installed_row(
                app, lambda *a: None, True, False, False, mock.MagicMock()
            )
        return app, gtk, adw, buttons

    def test_get_active_read_on_main_thread_before_thread_start(self):
        app, gtk, adw, buttons = self._build()
        switch = gtk.Switch.return_value
        switch.get_active.return_value = True

        uninstall_btn = buttons["Uninstall"]
        on_uninstall = uninstall_btn.connect.call_args[0][1]

        with mock.patch.multiple(
            installed_list_shared, Gtk=gtk, Adw=adw, Pango=mock.MagicMock()
        ):
            on_uninstall(uninstall_btn)
        dialog = adw.AlertDialog.return_value
        on_response = dialog.connect.call_args[0][1]

        read_before_start = []
        created = []

        def fake_thread(*args, **kwargs):
            read_before_start.append(switch.get_active.called)
            created.append(kwargs["target"])
            return mock.MagicMock()

        with mock.patch.object(
            installed_list_shared.threading, "Thread", side_effect=fake_thread
        ):
            on_response(dialog, "confirm")

        self.assertEqual(read_before_start, [True],
                         "get_active() must be called before the worker thread is created")
        self.assertEqual(switch.get_active.call_count, 1)

        # Now run the worker body: it must use the captured value and must not
        # touch the widget again.
        api = mock.MagicMock()
        api.get_info_by_id.return_value = SimpleNamespace(returncode=1)
        with mock.patch.object(installed_list_shared, "FlatpakApi", return_value=api), \
                mock.patch.object(installed_list_shared, "GLib", mock.MagicMock()):
            created[0]()
        api.uninstall_by_id.assert_called_once_with("org.example.App", delete_data=True)
        self.assertEqual(switch.get_active.call_count, 1,
                         "the worker thread must not call get_active()")


if __name__ == "__main__":
    unittest.main()
