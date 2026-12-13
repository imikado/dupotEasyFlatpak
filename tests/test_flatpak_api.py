"""Regression tests for audit point 4: system remotes were listed with the
user flag (copy-paste), hiding real system remotes."""
import subprocess
import unittest
from types import SimpleNamespace
from unittest import mock

from tests.base import setup_test_data

setup_test_data()

from infrastructure.api.flatpak_api import FlatpakApi  # noqa: E402


class RemoteRepoListTest(unittest.TestCase):
    def test_user_and_system_scopes_queried_separately(self):
        calls = []

        def fake_run(cmd, **kwargs):
            calls.append(cmd)
            if "--system" in cmd:
                return SimpleNamespace(
                    stdout="sysrepo\thttps://example.com/repo\n"
                )
            return SimpleNamespace(
                stdout="flathub\thttps://dl.flathub.org/repo\n"
            )

        with mock.patch.object(subprocess, "run", side_effect=fake_run):
            repos = FlatpakApi().get_remote_repo_list()

        self.assertEqual(len(calls), 2)
        self.assertIn("-u", calls[0])
        self.assertNotIn("--system", calls[0])
        self.assertIn("--system", calls[1])
        self.assertNotIn("-u", calls[1])

        by_id = {repo.getId(): repo for repo in repos}
        self.assertEqual(set(by_id), {"flathub", "sysrepo"})
        self.assertEqual(by_id["flathub"].getScope(), "--user")
        self.assertEqual(by_id["sysrepo"].getScope(), "--system")


if __name__ == "__main__":
    unittest.main()