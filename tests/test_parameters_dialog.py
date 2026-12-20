"""Regression tests for audit point 9: changing the language ran the full
network re-sync synchronously in the Save handler, freezing the GUI."""
import unittest
from unittest import mock

from tests.base import setup_test_data

setup_test_data()

from infrastructure.ui.menu import parameters_dialog  # noqa: E402
from infrastructure.ui.menu.parameters_dialog import ParametersDialog  # noqa: E402


def make_stub(selected_language_index, current_language="en"):
    stub = mock.Mock()
    stub._scope_row.get_selected_item.return_value = mock.Mock(
        get_string=mock.Mock(return_value="user")
    )
    stub._path_row.get_text.return_value = "/tmp/games"
    stub._settings.get_architecture_filter_choice_list.return_value = [
        "none", "x86_64", "aarch64"
    ]
    stub._arch_row.get_selected.return_value = 0
    stub._theme_row.get_selected_item.return_value = mock.Mock(
        get_string=mock.Mock(return_value="default")
    )
    stub._settings.get_default_page_choice_list.return_value = [
        "home", "categories", "bundles", "installed"
    ]
    stub._default_page_row.get_selected.return_value = 2
    stub._settings.get_language_choice_list.return_value = ["en", "fr"]
    stub._language_row.get_selected.return_value = selected_language_index
    stub._settings.language = current_language
    stub._initial_language = current_language
    return stub


class OnSaveTest(unittest.TestCase):
    def test_language_change_runs_sync_in_thread_and_keeps_dialog_open(self):
        stub = make_stub(selected_language_index=1)  # en -> fr
        with mock.patch.object(parameters_dialog.threading, "Thread") as thread_cls, \
             mock.patch.object(parameters_dialog.Adw.Toast, "new", return_value=mock.Mock()):
            ParametersDialog._on_save(stub, None)

        thread_cls.assert_called_once_with(target=stub._sync_language_change, daemon=True)
        thread_cls.return_value.start.assert_called_once()
        stub._save_btn.set_sensitive.assert_called_with(False)
        stub.add_toast.assert_called_once()
        stub.close.assert_not_called()  # restart happens after the sync, not now
        stub.detect_language_change.assert_not_called()  # not on the UI thread

    def test_no_language_change_just_closes(self):
        stub = make_stub(selected_language_index=0)  # en -> en
        with mock.patch.object(parameters_dialog.threading, "Thread") as thread_cls:
            ParametersDialog._on_save(stub, None)

        thread_cls.assert_not_called()
        stub.close.assert_called_once()

    def test_settings_saved_before_sync(self):
        stub = make_stub(selected_language_index=1)
        with mock.patch.object(parameters_dialog.threading, "Thread"), \
             mock.patch.object(parameters_dialog.Adw.Toast, "new", return_value=mock.Mock()):
            ParametersDialog._on_save(stub, None)
        stub._user_settings_api.save.assert_called_once()
        self.assertEqual(stub._settings.language, "fr")
        self.assertEqual(stub._settings.default_page, "bundles")


class SyncLanguageChangeTest(unittest.TestCase):
    def test_restart_scheduled_after_sync(self):
        stub = mock.Mock()
        with mock.patch.object(
            parameters_dialog.GLib, "idle_add", side_effect=lambda fn, *a: fn(*a)
        ):
            ParametersDialog._sync_language_change(stub)
        stub.detect_language_change.assert_called_once()
        stub._restart.assert_called_once()

    def test_restart_scheduled_even_if_sync_raises(self):
        stub = mock.Mock()
        stub.detect_language_change.side_effect = RuntimeError("sync failed")
        with mock.patch.object(
            parameters_dialog.GLib, "idle_add", side_effect=lambda fn, *a: fn(*a)
        ):
            with self.assertRaises(RuntimeError):
                ParametersDialog._sync_language_change(stub)
        stub._restart.assert_called_once()


class DetectLanguageChangeTest(unittest.TestCase):
    def test_resets_caches_and_runs_sync(self):
        stub = mock.Mock()
        stub._settings.get_language_code.return_value = "fr"
        with mock.patch.object(parameters_dialog, "AppstreamRepository") as repo_cls, \
             mock.patch.object(parameters_dialog, "ApiCacheRepository") as cache_cls, \
             mock.patch.object(parameters_dialog, "UpdateDatabaseFromApiUc") as uc_cls:
            ParametersDialog.detect_language_change(stub)

        repo_cls.return_value.reset_updated_for_all.assert_called_once()
        cache_cls.return_value.reset_api_lastupdate.assert_called_once()
        uc_cls.return_value.process.assert_called_once()


if __name__ == "__main__":
    unittest.main()