"""Use-case level logic with mocked APIs: update list, local-app sync,
export, remote repo add/edit/delete rollbacks, search enrichment, recipe
permission application."""
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

from tests.base import setup_test_data

setup_test_data()

from domain.UseCase.add_new_remote_repo_uc import AddNewRemoteRepoUc  # noqa: E402
from domain.UseCase.delete_remote_repo_uc import DeleteRemoteRepoUc  # noqa: E402
from domain.UseCase.edit_remote_repo_uc import EditRemoteRepoUc  # noqa: E402
from domain.UseCase.export_uc import ExportUc  # noqa: E402
from domain.UseCase.get_search_content_uc import GetSearchContentUc  # noqa: E402
from domain.UseCase.get_update_list_uc import GetUpdateListUc  # noqa: E402
from domain.UseCase.sync_local_installed_apps_uc import SyncLocalInstalledAppsUc  # noqa: E402
from domain.conf.path_conf import PathConf  # noqa: E402
from domain.entity.appstream_short_entity import AppstreamShortEntity  # noqa: E402
from domain.entity.flatpakrepo_entity import FlatpakRepoEntity  # noqa: E402
from domain.entity.installed_version_entity import InstalledVersionEntity  # noqa: E402
from domain.entity.permission_override_entity import PermissionOverrideEntity  # noqa: E402
from domain.entity.update_available_entity import UpdateAvailableEntity  # noqa: E402
from infrastructure.api.system_api import SystemApi  # noqa: E402
from infrastructure.repository.appstream_repository import AppstreamRepository  # noqa: E402
from infrastructure.repository.local_apps_repository import LocalAppsRepository  # noqa: E402
from infrastructure.service import recipe_apply_service  # noqa: E402


class GetUpdateListUcTest(unittest.TestCase):
    def test_current_version_set_only_for_installed(self):
        api = mock.Mock()
        api.get_installed_list.return_value = [InstalledVersionEntity("org.test.App", "1.0")]
        api.get_available_update_list.return_value = [
            UpdateAvailableEntity("org.test.App", "App", "2.0"),
            UpdateAvailableEntity("org.test.Other", "Other", "3.0"),
        ]
        updates = GetUpdateListUc(api).get_list()
        by_id = {u.app_id: u for u in updates}
        self.assertEqual(by_id["org.test.App"].current_version, "1.0")
        self.assertTrue(by_id["org.test.App"].has_current_version())
        self.assertFalse(by_id["org.test.Other"].has_current_version())


class SyncLocalInstalledAppsUcTest(unittest.TestCase):
    def setUp(self):
        self.path = PathConf().get_local_app_list_path()
        if os.path.exists(self.path):
            os.remove(self.path)
        self.addCleanup(self._remove)

    def _remove(self):
        if os.path.exists(self.path):
            os.remove(self.path)

    def _run(self, installed, db_known_ids):
        api = mock.Mock()
        api.get_installed_app_list.return_value = installed
        appstream_repo = mock.Mock()
        appstream_repo.get_by_id.side_effect = (
            lambda app_id: object() if app_id in db_known_ids else None
        )
        local_repo = LocalAppsRepository()
        SyncLocalInstalledAppsUc(api, appstream_repo, local_repo).process()
        return local_repo

    def test_unknown_app_tracked_with_version(self):
        app = mock.Mock()
        app.getId.return_value = "org.test.Local"
        app.getName.return_value = "Local"
        app.getVersion.return_value = "1.2"
        repo = self._run([app], db_known_ids=set())
        tracked = repo.get_by_id("org.test.Local")
        self.assertEqual(tracked.version, "1.2")
        self.assertEqual(tracked.url, "")

    def test_db_known_and_already_tracked_skipped(self):
        app = mock.Mock()
        app.getId.return_value = "org.test.Known"
        app.getName.return_value = "Known"
        app.getVersion.return_value = "9.9"
        LocalAppsRepository().insert_or_update("org.test.Tracked", "T", "u", "1.0")
        repo = self._run([app], db_known_ids={"org.test.Known"})
        self.assertIsNone(repo.get_by_id("org.test.Known"))
        # Existing entry untouched (version not overwritten).
        self.assertEqual(repo.get_by_id("org.test.Tracked").version, "1.0")


class ExportUcTest(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.mkdtemp(prefix="efp-export-test-")
        self.addCleanup(shutil.rmtree, self.tmp_dir, ignore_errors=True)
        self.local_path = PathConf().get_local_app_list_path()
        if os.path.exists(self.local_path):
            os.remove(self.local_path)
        self.addCleanup(self._remove_local)
        self.dest = os.path.join(self.tmp_dir, "export.json")

    def _remove_local(self):
        if os.path.exists(self.local_path):
            os.remove(self.local_path)

    def _export(self, installed, known_ids):
        flatpak_api = mock.Mock()
        flatpak_api.get_installed_app_id_list.return_value = installed
        flatpak_api.get_installation_scope.return_value = "user"
        flatpak_api.get_override_filesystems.return_value = ["home"]
        appstream_repo = mock.Mock()
        appstream_repo.get_existing_id_list.return_value = list(known_ids)
        ExportUc(SystemApi(), flatpak_api, mock.Mock(), appstream_repo).export(self.dest)
        with open(self.dest) as f:
            return json.load(f)

    def test_known_app_exported_with_scope_and_overrides(self):
        data = self._export(["org.test.Known"], {"org.test.known"})
        self.assertEqual(len(data), 1)
        self.assertEqual(data[0]["app_id"], "org.test.Known")
        self.assertEqual(data[0]["installation_scope"], "user")
        self.assertEqual(data[0]["override_filesystem_list"], ["home"])
        self.assertNotIn("source_url", data[0])

    def test_forge_app_exported_with_source_url(self):
        LocalAppsRepository().insert_or_update(
            "org.test.Forge", "Forge", "https://github.com/o/r", "v1"
        )
        data = self._export(["org.test.Forge"], set())
        self.assertEqual(data[0]["source_url"], "https://github.com/o/r")

    def test_untracked_local_app_skipped(self):
        data = self._export(["org.test.Mystery"], set())
        self.assertEqual(data, [])


class AddRemoteRepoUcTest(unittest.TestCase):
    def _uc(self, db_repos=(), setup_repos=()):
        repo = mock.Mock()
        repo.get_all_entities.return_value = list(db_repos)
        api = mock.Mock()
        api.get_remote_repo_list.return_value = list(setup_repos)
        return AddNewRemoteRepoUc(api, repo), api, repo

    def test_add_success_inserts_with_scope(self):
        uc, api, repo = self._uc()
        api.add_remote.return_value = (True, "")
        api.verify_remote.return_value = (True, "")
        ok, err = uc.add("myrepo", "https://x/repo.flatpakrepo", "--user")
        self.assertTrue(ok)
        repo.insert_repo_id.assert_called_once_with("myrepo", "https://x/repo.flatpakrepo", "", "--user")

    def test_verify_failure_rolls_back_remote(self):
        uc, api, repo = self._uc()
        api.add_remote.return_value = (True, "")
        api.verify_remote.return_value = (False, "unreachable")
        ok, err = uc.add("myrepo", "https://x/r", "--user")
        self.assertFalse(ok)
        api.remove_remote.assert_called_once_with("myrepo", "--user")
        repo.insert_repo_id.assert_not_called()

    def test_add_failure_reported(self):
        uc, api, _repo = self._uc()
        api.add_remote.return_value = (False, "bad url")
        ok, err = uc.add("myrepo", "https://x/r")
        self.assertFalse(ok)
        self.assertEqual(err, "bad url")

    def test_already_setup_remote_just_tracked(self):
        existing = FlatpakRepoEntity({"id": "myrepo", "url": "https://x/r", "api": "", "scope": "--user"})
        uc, api, repo = self._uc(setup_repos=[existing])
        ok, _err = uc.add("myrepo", "https://x/r", "--system")
        self.assertTrue(ok)
        api.add_remote.assert_not_called()
        repo.insert_repo_id.assert_called_once()

    def test_duplicate_name_or_url_rejected(self):
        existing = FlatpakRepoEntity({"id": "myrepo", "url": "https://x/r", "api": "", "scope": "--user"})
        uc, _api, _repo = self._uc(db_repos=[existing])
        self.assertFalse(uc.add("myrepo", "https://other", "--user")[0])
        self.assertFalse(uc.add("other", "https://x/r", "--user")[0])

    def test_sync_inserts_missing_remotes(self):
        existing = FlatpakRepoEntity({"id": "newrepo", "url": "https://x/r", "api": "", "scope": "--system"})
        uc, _api, repo = self._uc(setup_repos=[existing])
        uc.sync()
        repo.insert_repo_id.assert_called_once_with("newrepo", "https://x/r", "", "--system")


class EditRemoteRepoUcTest(unittest.TestCase):
    def _uc(self):
        repo = mock.Mock()
        repo.get_by_id.return_value = FlatpakRepoEntity(
            {"id": "myrepo", "url": "https://old", "api": "", "scope": "--user"}
        )
        repo.get_scope_flag.return_value = "--user"
        api = mock.Mock()
        return EditRemoteRepoUc(api, repo), api, repo

    def test_verify_failure_rolls_back_to_old_url(self):
        uc, api, repo = self._uc()
        api.modify_remote.return_value = (True, "")
        api.verify_remote.return_value = (False, "broken")
        ok, _err = uc.edit("myrepo", "https://new")
        self.assertFalse(ok)
        self.assertEqual(api.modify_remote.call_args_list[1][0], ("myrepo", "https://old", "--user"))
        repo.insert_repo_id.assert_not_called()

    def test_success_persists_new_url(self):
        uc, api, repo = self._uc()
        api.modify_remote.return_value = (True, "")
        api.verify_remote.return_value = (True, "")
        ok, _err = uc.edit("myrepo", "https://new")
        self.assertTrue(ok)
        repo.insert_repo_id.assert_called_once_with("myrepo", "https://new", "", "--user")

    def test_unknown_repo_rejected(self):
        uc, _api, repo = self._uc()
        repo.get_by_id.return_value = None
        self.assertFalse(uc.edit("ghost", "https://new")[0])


class DeleteRemoteRepoUcTest(unittest.TestCase):
    def _uc(self):
        api = mock.Mock()
        repo = mock.Mock()
        repo.get_by_id.return_value = FlatpakRepoEntity(
            {"id": "myrepo", "url": "https://x", "api": "", "scope": "--user"}
        )
        repo.get_scope_flag.return_value = "--user"
        appstream_repo = mock.Mock()
        return DeleteRemoteRepoUc(api, repo, appstream_repo), api, repo, appstream_repo

    def test_flathub_protected(self):
        uc, api, _repo, _ar = self._uc()
        ok, _err = uc.delete("flathub")
        self.assertFalse(ok)
        api.remove_remote.assert_not_called()

    def test_removal_failure_with_remote_still_present_reported(self):
        uc, api, repo, _ar = self._uc()
        api.remove_remote.return_value = (False, "permission denied")
        api.remote_exists.return_value = True
        ok, err = uc.delete("myrepo")
        self.assertFalse(ok)
        repo.delete.assert_not_called()

    def test_remote_already_gone_cleans_tracking(self):
        uc, api, repo, appstream_repo = self._uc()
        api.remove_remote.return_value = (False, "not found")
        api.remote_exists.return_value = False
        ok, _err = uc.delete("myrepo")
        self.assertTrue(ok)
        repo.delete.assert_called_once_with("myrepo")
        appstream_repo.delete_by_flatpak_repo_id.assert_called_once_with("myrepo")


class SearchFromApiTest(unittest.TestCase):
    def setUp(self):
        self.repo = AppstreamRepository()
        self.repo.delete_by_id("org.test.SearchHit")
        self.addCleanup(lambda: self.repo.delete_by_id("org.test.SearchHit"))

    def test_new_hit_inserted_and_returned(self):
        flathub = mock.Mock()
        flathub.search_apps.return_value = [
            {
                "app_id": "org.test.SearchHit",
                "name": "Hit",
                "summary": "s",
                "icon": "https://x/i.png",
                "project_license": "GPL",
                "main_categories": "Game",
                "developer_name": "d",
                "verification_verified": False,
            }
        ]
        system_api = mock.Mock()
        system_api.file_exists.return_value = True  # skip icon download
        uc = GetSearchContentUc(self.repo, flathub, system_api)
        results = uc.get_app_list_from_api("hit")
        self.assertEqual([a.id for a in results], ["org.test.SearchHit"])
        self.assertIsNotNone(self.repo.get_by_id("org.test.SearchHit"))
        system_api.download_remote_file_to.assert_not_called()

    def _hit(self, arches=None):
        hit = {
            "app_id": "org.test.SearchHit", "name": "Hit", "summary": "s",
            "icon": "", "project_license": "GPL", "main_categories": "Game",
            "developer_name": "d", "verification_verified": False,
        }
        if arches is not None:
            hit["arches"] = arches
        return hit

    def _search_with_arch(self, arch, hits):
        flathub = mock.Mock()
        flathub.search_apps.return_value = hits
        with mock.patch(
            "domain.UseCase.get_search_content_uc.UserSettingsEntity"
        ) as settings_cls:
            settings_cls.return_value.get_architecture_filter_arch.return_value = arch
            return GetSearchContentUc(self.repo, flathub).get_app_list_from_api("hit")

    def test_arch_filter_hides_incompatible_hit(self):
        self.assertEqual(self._search_with_arch("aarch64", [self._hit(["x86_64"])]), [])
        self.assertIsNone(self.repo.get_by_id("org.test.SearchHit"))

    def test_arch_filter_keeps_compatible_or_unknown_hit(self):
        for arches in (["x86_64", "aarch64"], None):
            results = self._search_with_arch("aarch64", [self._hit(arches)])
            self.assertEqual([a.id for a in results], ["org.test.SearchHit"])

    def test_hit_hidden_in_db_by_arch_filter_is_not_reinserted(self):
        # Row exists but the arch filter hides it from get_list_by_id_list:
        # the insert must not be attempted (PK violation).
        self.repo.insert_from_raw_object(self._hit())
        self.repo.update_from_raw_object_with_id(
            "org.test.SearchHit", {**self._hit(), "arches": ["x86_64"]}
        )
        with mock.patch(
            "infrastructure.repository.appstream_repository.UserSettingsEntity"
        ) as repo_settings_cls:
            repo_settings_cls.return_value.get_architecture_filter_arch.return_value = "aarch64"
            self.assertEqual(self.repo.get_list_by_id_list(["org.test.SearchHit"]), [])
            results = self._search_with_arch("aarch64", [self._hit()])
        self.assertEqual([a.id for a in results], ["org.test.SearchHit"])

    def test_no_hits_returns_empty(self):
        flathub = mock.Mock()
        flathub.search_apps.return_value = []
        self.assertEqual(GetSearchContentUc(self.repo, flathub).get_app_list_from_api("x"), [])


class RecipeApplyTest(unittest.TestCase):
    def _perm(self, ptype, value="pulseaudio"):
        return PermissionOverrideEntity({"label": "l", "type": ptype, "value": value})

    def test_not_installed_skips_recipe(self):
        api = mock.Mock()
        api.is_app_id_installed.return_value = False
        lines = []
        ok = recipe_apply_service.apply_recipe_permission_list(
            "org.test.App", [(self._perm("sound"), True)], "--user", lines.append, api
        )
        self.assertFalse(ok)
        self.assertTrue(any("not installed" in line for line in lines))

    def test_toggle_override_streamed(self):
        api = mock.Mock()
        api.is_app_id_installed.return_value = True
        api.get_recipe_override_call.return_value = ["flatpak", "override", "--socket=pulseaudio"]
        with mock.patch.object(recipe_apply_service, "_stream", return_value=0) as stream:
            ok = recipe_apply_service.apply_recipe_permission_list(
                "org.test.App", [(self._perm("sound"), True)], "--user", lambda _l: None, api
            )
        self.assertTrue(ok)
        stream.assert_called_once()

    def test_already_installed_extension_skipped(self):
        api = mock.Mock()
        api.is_app_id_installed.return_value = True
        api.get_recipe_override_call.return_value = None
        api.get_extension_ref.return_value = "org.test.Ext//stable"
        api.is_ref_installed.return_value = True
        perm = self._perm("install_flatpak_yesno", "org.test.Ext")
        with mock.patch.object(recipe_apply_service, "_stream") as stream:
            ok = recipe_apply_service.apply_recipe_permission_list(
                "org.test.App", [(perm, None)], "--user", lambda _l: None, api
            )
        self.assertTrue(ok)
        stream.assert_not_called()

    def test_failed_override_marks_failure(self):
        api = mock.Mock()
        api.is_app_id_installed.return_value = True
        api.get_recipe_override_call.return_value = ["flatpak", "override"]
        with mock.patch.object(recipe_apply_service, "_stream", return_value=1):
            ok = recipe_apply_service.apply_recipe_permission_list(
                "org.test.App", [(self._perm("sound"), True)], "--user", lambda _l: None, api
            )
        self.assertFalse(ok)

    def test_forge_install_delegated(self):
        api = mock.Mock()
        api.is_app_id_installed.return_value = True
        api.get_recipe_override_call.return_value = None
        perm = self._perm("install_forge_flatpak_yesno", "https://codeberg.org/o/r")
        with mock.patch.object(
            recipe_apply_service, "install_latest_forge_flatpak", return_value=True
        ) as forge:
            ok = recipe_apply_service.apply_recipe_permission_list(
                "org.test.App", [(perm, None)], "--user", lambda _l: None, api
            )
        self.assertTrue(ok)
        forge.assert_called_once_with("https://codeberg.org/o/r", "--user", mock.ANY)


if __name__ == "__main__":
    unittest.main()
