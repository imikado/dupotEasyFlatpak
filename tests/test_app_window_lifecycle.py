"""Regression tests for the main window lifecycle (BUGS_A_CORRIGER B4, B5, B11).

B4: a .flatpak opened at launch was pushed on the loading page, then erased by
    _on_init_done rebuilding the navigation stack -> must be deferred until
    initialisation is done.
B5: every activation created a new MainWindow (and re-ran init_fn / sync).
    Several files opened during init are all kept, in order.
B11: exceptions in the export / import threads were silently lost -> an error
    toast is scheduled on the UI thread instead.

No widget is instantiated (no display needed): unbound methods are called on
MagicMock stand-ins for ``self``.
"""
import unittest
from unittest import mock

from tests.base import setup_test_data

setup_test_data()

from infrastructure.ui import app_window  # noqa: E402
from infrastructure.ui.app_window import AppWindow, MainWindow  # noqa: E402


class ShouldDeferFlatpakOpenTest(unittest.TestCase):
    def test_deferred_while_init_not_done(self):
        self.assertTrue(app_window.should_defer_flatpak_open(False, []))

    def test_deferred_when_other_files_are_pending(self):
        self.assertTrue(app_window.should_defer_flatpak_open(True, ["/a.flatpak"]))

    def test_deferred_when_init_not_done_and_pending(self):
        self.assertTrue(app_window.should_defer_flatpak_open(False, ["/a.flatpak"]))

    def test_not_deferred_when_ready_and_nothing_pending(self):
        self.assertFalse(app_window.should_defer_flatpak_open(True, []))

    def test_pending_default_is_empty(self):
        self.assertFalse(app_window.should_defer_flatpak_open(True))
        self.assertTrue(app_window.should_defer_flatpak_open(False))


class FindMainWindowTest(unittest.TestCase):
    def test_returns_active_main_window(self):
        win = mock.Mock(spec=MainWindow)
        app = mock.MagicMock()
        app.get_active_window.return_value = win
        self.assertIs(AppWindow._find_main_window(app), win)

    def test_falls_back_to_scanning_windows(self):
        win = mock.Mock(spec=MainWindow)
        app = mock.MagicMock()
        app.get_active_window.return_value = mock.Mock()  # e.g. a dialog
        app.get_windows.return_value = [mock.Mock(), win]
        self.assertIs(AppWindow._find_main_window(app), win)

    def test_returns_none_without_main_window(self):
        app = mock.MagicMock()
        app.get_active_window.return_value = None
        app.get_windows.return_value = [mock.Mock()]
        self.assertIsNone(AppWindow._find_main_window(app))


class DoActivateTest(unittest.TestCase):
    def test_reuses_existing_window_and_presents_it(self):
        win = mock.Mock(spec=MainWindow)
        app = mock.MagicMock()
        app._find_main_window.return_value = win
        with mock.patch.object(app_window, "MainWindow") as main_window_cls:
            AppWindow.do_activate(app)
        main_window_cls.assert_not_called()
        win.present.assert_called_once_with()
        app._register_bundled_icons.assert_not_called()

    def test_creates_window_when_none_exists(self):
        app = mock.MagicMock()
        app._find_main_window.return_value = None
        # Without the fix there is no _find_main_window: fall back to
        # get_active_window so this case is meaningful either way.
        app.get_active_window.return_value = None
        with mock.patch.object(app_window, "MainWindow") as main_window_cls:
            AppWindow.do_activate(app)
        main_window_cls.assert_called_once()
        main_window_cls.return_value.present.assert_called_once_with()

    def test_second_activation_does_not_create_second_window(self):
        app = mock.MagicMock()
        created = []

        def fake_main_window(**kwargs):
            created.append(mock.Mock(spec=MainWindow))
            return created[-1]

        app._find_main_window.side_effect = lambda: created[0] if created else None
        with mock.patch.object(app_window, "MainWindow", side_effect=fake_main_window):
            AppWindow.do_activate(app)
            AppWindow.do_activate(app)
        self.assertEqual(len(created), 1)
        self.assertEqual(created[0].present.call_count, 2)


def make_file(path):
    f = mock.Mock()
    f.get_path.return_value = path
    return f


class DoOpenTest(unittest.TestCase):
    def make_app(self, win):
        app = mock.MagicMock()
        app._find_main_window.return_value = win
        return app

    def make_win(self, init_done, pending=None):
        win = mock.Mock(spec=MainWindow)
        win._init_done = init_done
        win._pending_flatpak_list = list(pending or [])
        return win

    def test_deferred_while_init_not_done(self):
        win = self.make_win(init_done=False)
        AppWindow.do_open(self.make_app(win), [make_file("/x/a.flatpak")], 1, "")
        self.assertEqual(win._pending_flatpak_list, ["/x/a.flatpak"])
        win.open_flatpak_file.assert_not_called()

    def test_several_files_during_init_are_all_kept_in_order(self):
        win = self.make_win(init_done=False)
        app = self.make_app(win)
        AppWindow.do_open(app, [make_file("/x/a.flatpak"), make_file("/x/b.flatpak")], 2, "")
        AppWindow.do_open(app, [make_file("/x/c.flatpak")], 1, "")
        self.assertEqual(
            win._pending_flatpak_list, ["/x/a.flatpak", "/x/b.flatpak", "/x/c.flatpak"]
        )
        win.open_flatpak_file.assert_not_called()

    def test_opened_immediately_when_ready(self):
        win = self.make_win(init_done=True)
        AppWindow.do_open(self.make_app(win), [make_file("/x/a.flatpak")], 1, "")
        win.open_flatpak_file.assert_called_once_with("/x/a.flatpak")
        self.assertEqual(win._pending_flatpak_list, [])

    def test_deferred_when_ready_but_other_files_pending(self):
        win = self.make_win(init_done=True, pending=["/x/old.flatpak"])
        AppWindow.do_open(self.make_app(win), [make_file("/x/new.flatpak")], 1, "")
        self.assertEqual(win._pending_flatpak_list, ["/x/old.flatpak", "/x/new.flatpak"])
        win.open_flatpak_file.assert_not_called()

    def test_non_flatpak_files_ignored(self):
        win = self.make_win(init_done=False)
        AppWindow.do_open(
            self.make_app(win), [make_file("/x/a.txt"), make_file(None)], 2, ""
        )
        self.assertEqual(win._pending_flatpak_list, [])
        win.open_flatpak_file.assert_not_called()

    def test_activates_application_first(self):
        win = self.make_win(init_done=True)
        app = self.make_app(win)
        AppWindow.do_open(app, [make_file("/x/a.flatpak")], 1, "")
        app.activate.assert_called_once_with()


class OnInitDoneTest(unittest.TestCase):
    def run_init_done(self, pending):
        win = mock.MagicMock()
        win._pending_flatpak_list = list(pending or [])
        win._background_sync_fn = None
        win._init_done = False
        seen = {"paths": []}

        def _open(p):
            seen["paths"].append(p)
            seen["init_done"] = win._init_done
            seen["list_at_open"] = list(win._pending_flatpak_list)

        win.open_flatpak_file.side_effect = _open
        win.navigation_view.get_navigation_stack.return_value.get_n_items.return_value = 1
        settings = mock.MagicMock()
        settings.use_theme_dark.return_value = False
        settings.use_theme_light.return_value = False
        settings.show_features_at_startup = False
        with mock.patch(
            "domain.entity.user_settings_entity.UserSettingsEntity",
            return_value=settings,
        ), mock.patch.object(app_window.Adw.StyleManager, "get_default"), \
                mock.patch.object(app_window, "is_screenshot_mode", return_value=False), \
                mock.patch.object(app_window, "FeaturesDialog"):
            MainWindow._on_init_done(win)
        return win, seen

    def test_sets_init_done_flag(self):
        win, _ = self.run_init_done(pending=None)
        self.assertTrue(win._init_done)

    def test_pending_file_opened_after_flag_set_and_cleared(self):
        win, seen = self.run_init_done(pending=["/x/a.flatpak"])
        self.assertEqual(seen["paths"], ["/x/a.flatpak"])
        self.assertTrue(seen["init_done"])
        self.assertEqual(win._pending_flatpak_list, [])

    def test_all_pending_files_opened_in_order(self):
        win, seen = self.run_init_done(pending=["/x/a.flatpak", "/x/b.flatpak"])
        self.assertEqual(seen["paths"], ["/x/a.flatpak", "/x/b.flatpak"])
        # Cleared before opening: a file arriving meanwhile is not lost/duplicated.
        self.assertEqual(seen["list_at_open"], [])
        self.assertEqual(win._pending_flatpak_list, [])


class BackgroundSyncDoneTest(unittest.TestCase):
    """B13: the end of the background sync refreshes only the Home tab
    content; the whole home page (and its UpdatesPage) is kept."""

    def test_sync_done_refreshes_home_tab_only(self):
        win = mock.MagicMock()
        win._sync_toast = None
        MainWindow._on_background_sync_done(win)
        win._refresh_home_tab.assert_called_once_with()
        win.navigation_view.replace.assert_not_called()
        win._create_home_page.assert_not_called()

    def test_refresh_home_tab_swaps_container_child(self):
        win = mock.MagicMock()
        old_child = object()
        new_child = object()
        container = win._home_tab_container
        container.get_first_child.return_value = old_child
        win._build_home_page.return_value = new_child
        with mock.patch.object(app_window, "AppstreamRepository"):
            MainWindow._refresh_home_tab(win)
        container.remove.assert_called_once_with(old_child)
        container.append.assert_called_once_with(new_child)

    def test_refresh_home_tab_without_container_is_noop(self):
        win = mock.MagicMock()
        win._home_tab_container = None
        MainWindow._refresh_home_tab(win)
        win._build_home_page.assert_not_called()


class ExportImportThreadErrorTest(unittest.TestCase):
    def test_do_export_error_schedules_error_toast(self):
        win = mock.MagicMock()
        with mock.patch.object(app_window, "FlatpakApi"), \
                mock.patch.object(app_window, "RecipeRepository"), \
                mock.patch.object(app_window, "SystemApi"), \
                mock.patch.object(app_window, "AppstreamRepository"), \
                mock.patch.object(app_window, "ExportUc") as export_uc, \
                mock.patch.object(app_window.GLib, "idle_add") as idle_add, \
                mock.patch("traceback.print_exc"):
            export_uc.return_value.export.side_effect = OSError("disk full")
            MainWindow._do_export(win, "/tmp/out.json")  # must not raise
        calls = [c.args for c in idle_add.call_args_list]
        self.assertEqual(len(calls), 1)
        self.assertIs(calls[0][0], win._on_thread_error)
        self.assertIn("disk full", calls[0])
        self.assertNotIn(win._on_export_done, calls[0])

    def test_do_export_error_in_constructor_is_caught_too(self):
        win = mock.MagicMock()
        with mock.patch.object(app_window, "FlatpakApi", side_effect=RuntimeError("x")), \
                mock.patch.object(app_window.GLib, "idle_add") as idle_add, \
                mock.patch("traceback.print_exc"):
            MainWindow._do_export(win, "/tmp/out.json")
        self.assertIs(idle_add.call_args.args[0], win._on_thread_error)

    def test_do_export_success_schedules_done(self):
        win = mock.MagicMock()
        with mock.patch.object(app_window, "FlatpakApi"), \
                mock.patch.object(app_window, "RecipeRepository"), \
                mock.patch.object(app_window, "SystemApi"), \
                mock.patch.object(app_window, "AppstreamRepository"), \
                mock.patch.object(app_window, "ExportUc"), \
                mock.patch.object(app_window.GLib, "idle_add") as idle_add:
            MainWindow._do_export(win, "/tmp/out.json")
        idle_add.assert_called_once_with(win._on_export_done)

    def test_do_import_error_schedules_error_toast(self):
        win = mock.MagicMock()
        win._do_import_unsafe.side_effect = ValueError("bad import")
        # The unbound method calls self._do_import_unsafe: with the fix it is
        # a separate method; without it the work happens inline, so make the
        # inline path fail too.
        import_uc = mock.MagicMock()
        import_uc.get_filtered_list.side_effect = ValueError("bad import")
        with mock.patch.object(app_window.GLib, "idle_add") as idle_add, \
                mock.patch("traceback.print_exc"):
            MainWindow._do_import(win, import_uc, [], set())  # must not raise
        calls = [c.args for c in idle_add.call_args_list]
        self.assertEqual(len(calls), 1)
        self.assertIs(calls[0][0], win._on_thread_error)
        self.assertIn("bad import", calls[0])

    def test_do_import_success_schedules_nothing(self):
        win = mock.MagicMock()
        import_uc = mock.MagicMock()
        with mock.patch.object(app_window.GLib, "idle_add") as idle_add:
            MainWindow._do_import(win, import_uc, [], set())
        idle_add.assert_not_called()

    def test_on_thread_error_adds_toast_and_returns_source_remove(self):
        win = mock.MagicMock()
        with mock.patch.object(app_window.Adw.Toast, "new") as toast_new:
            result = MainWindow._on_thread_error(win, "Failed: {error}", "boom")
        toast_new.assert_called_once_with("Failed: boom")
        win._toast_overlay.add_toast.assert_called_once_with(toast_new.return_value)
        self.assertEqual(result, app_window.GLib.SOURCE_REMOVE)


if __name__ == "__main__":
    unittest.main()
