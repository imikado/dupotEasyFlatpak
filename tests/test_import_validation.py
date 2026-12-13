"""Regression tests for audit point 12 (unvalidated import file entries
injected into flatpak argv)."""
import unittest
from unittest import mock

from tests.base import setup_test_data

setup_test_data()

from domain.UseCase.import_uc import ImportUc  # noqa: E402
from domain.entity.import_entity import ImportEntity  # noqa: E402


def entry(**overrides):
    base = {"app_id": "org.example.App", "installation_scope": "user"}
    base.update(overrides)
    return base


class ImportEntityValidationTest(unittest.TestCase):
    def test_valid_entries_accepted(self):
        ImportEntity(entry())
        ImportEntity(entry(installation_scope="system"))
        ImportEntity(entry(override_filesystem_list=["home", "xdg-download"]))

    def test_option_injection_app_id_rejected(self):
        for app_id in ["--sideload-repo=/tmp", "-x", "org.example.App --user"]:
            with self.assertRaises(ValueError, msg=app_id):
                ImportEntity(entry(app_id=app_id))

    def test_malformed_app_id_rejected(self):
        for app_id in [
            "nodots",
            "a b",
            "org..App",
            "org.example.App;",
            "",
            None,
            123,
            "x" * 256,
        ]:
            with self.assertRaises(ValueError, msg=repr(app_id)):
                ImportEntity(entry(app_id=app_id))

    def test_invalid_scope_rejected(self):
        for scope in ["--user", "system; reboot", "", None, "USER", 1]:
            with self.assertRaises(ValueError, msg=repr(scope)):
                ImportEntity(entry(installation_scope=scope))

    def test_invalid_overrides_rejected(self):
        for overrides in [["--filesystem=host"], "notalist", [123], ["-x"]]:
            with self.assertRaises(ValueError, msg=repr(overrides)):
                ImportEntity(entry(override_filesystem_list=overrides))

    def test_missing_overrides_defaults_to_empty(self):
        entity = ImportEntity(entry())
        self.assertEqual(entity.overrides_filesystem_list, [])


class ImportProcessTest(unittest.TestCase):
    def test_scope_flag_is_plain_user_or_system(self):
        flatpak_api = mock.Mock()
        flatpak_api.get_install_call.side_effect = (
            lambda app_id, repo_id, *flags: [app_id, repo_id, *flags]
        )
        appstream_repository = mock.Mock()
        appstream_repository.get_by_id.return_value = None
        uc = ImportUc(mock.Mock(), flatpak_api, mock.Mock(), appstream_repository)

        calls = uc.process(
            [ImportEntity(entry()), ImportEntity(entry(installation_scope="system"))]
        )

        self.assertEqual(
            calls[0].get_arg_list(), ["org.example.App", "flathub", "--user"]
        )
        self.assertEqual(
            calls[1].get_arg_list(), ["org.example.App", "flathub", "--system"]
        )


if __name__ == "__main__":
    unittest.main()