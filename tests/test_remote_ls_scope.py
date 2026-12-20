"""B7: `flatpak remote-ls` must be given the repo's scope (user/system) and
list apps only, otherwise a remote defined in both scopes makes it prompt."""
import unittest
from unittest import mock

from tests.base import setup_test_data

setup_test_data()

from domain.UseCase.update_database_from_api_uc import UpdateDatabaseFromApiUc  # noqa: E402
from domain.entity.flatpakrepo_entity import FlatpakRepoEntity  # noqa: E402
from infrastructure.api.flatpak_api import FlatpakApi  # noqa: E402


class GetRemoteAppListScopeTest(unittest.TestCase):
    def _run(self, *args):
        completed = mock.Mock(returncode=0, stdout="org.a.App\tApp A\t1.0\tstable\n")
        with mock.patch("infrastructure.api.flatpak_api.subprocess.run", return_value=completed) as run:
            result = FlatpakApi().get_remote_app_list("fedora", *args)
        return run.call_args.args[0], result

    def test_passed_scope_is_in_command(self):
        cmd, result = self._run("--system")
        self.assertIn("--system", cmd)
        self.assertNotIn("--user", cmd)
        self.assertEqual([a.getId() for a in result], ["org.a.App"])

    def test_default_scope_is_user(self):
        cmd, _result = self._run()
        self.assertIn("--user", cmd)
        self.assertNotIn("--system", cmd)

    def test_lists_apps_only_and_targets_remote(self):
        cmd, _result = self._run("--user")
        self.assertIn("remote-ls", cmd)
        self.assertIn("--app", cmd)
        self.assertIn("fedora", cmd)


class RemoteScopeOfRepoTest(unittest.TestCase):
    def _repo(self, scope):
        return FlatpakRepoEntity({"id": "r", "url": "https://x", "api": "", "scope": scope})

    def test_scope_mapping(self):
        get = UpdateDatabaseFromApiUc._get_remote_scope
        self.assertEqual(get(self._repo("--system")), "--system")
        self.assertEqual(get(self._repo("--user")), "--user")
        self.assertEqual(get(self._repo("system")), "--system")
        self.assertEqual(get(self._repo("user")), "--user")

    def test_unknown_scope_falls_back_to_user(self):
        get = UpdateDatabaseFromApiUc._get_remote_scope
        for scope in ("all", "", None, "  "):
            self.assertEqual(get(self._repo(scope)), "--user", scope)

    def test_use_case_passes_repo_scope(self):
        flatpak_api = mock.Mock()
        flatpak_api.get_remote_app_list.return_value = []
        repo_repo = mock.Mock()
        repo_repo.get_all_entities.return_value = [
            self._repo("--system"),
            FlatpakRepoEntity({"id": "other", "url": "https://y", "api": "", "scope": "--user"}),
            FlatpakRepoEntity({"id": "flathub", "url": "https://z", "api": "", "scope": "--system"}),
        ]
        appstream_repo = mock.Mock()
        appstream_repo.get_existing_id_list.return_value = []
        uc = UpdateDatabaseFromApiUc(
            mock.Mock(), appstream_repo, mock.Mock(), mock.Mock(), repo_repo, flatpak_api, "en", mock.Mock()
        )
        uc.process_for_other_repos()
        self.assertEqual(
            flatpak_api.get_remote_app_list.call_args_list,
            [mock.call("r", "--system"), mock.call("other", "--user")],
        )


if __name__ == "__main__":
    unittest.main()
