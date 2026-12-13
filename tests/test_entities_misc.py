"""Entity-level logic: settings mapping, permission override flags,
recipe/bundle parsing, appstream short entity tolerance, cache entity."""
import json
import unittest

from tests.base import setup_test_data

setup_test_data()

from domain.entity.api_cache_entity import ApiCacheEntity  # noqa: E402
from domain.entity.appstream_short_entity import AppstreamShortEntity  # noqa: E402
from domain.entity.bundle_entity import BundleEntity  # noqa: E402
from domain.entity.export_entity import ExportEntity  # noqa: E402
from domain.entity.flatpakrepo_entity import FlatpakRepoEntity  # noqa: E402
from domain.entity.local_app_entity import LocalAppEntity  # noqa: E402
from domain.entity.permission_override_entity import PermissionOverrideEntity  # noqa: E402
from domain.entity.process_call_entity import ProcessCallEntity  # noqa: E402
from domain.entity.recipe_entity import RecipeEntity  # noqa: E402
from domain.entity.user_settings_entity import UserSettingsEntity  # noqa: E402


class UserSettingsMappingTest(unittest.TestCase):
    def tearDown(self):
        UserSettingsEntity().reset_to_defaults()

    def test_language_code_mapping(self):
        settings = UserSettingsEntity()
        expected = {
            UserSettingsEntity.LANGUAGE_AR: "ar",
            UserSettingsEntity.LANGUAGE_EN: "en",
            UserSettingsEntity.LANGUAGE_ES: "es",
            UserSettingsEntity.LANGUAGE_FR: "fr",
            UserSettingsEntity.LANGUAGE_IT: "it",
            UserSettingsEntity.LANGUAGE_PT: "pt_BR",
            UserSettingsEntity.LANGUAGE_RO: "ro",
            UserSettingsEntity.LANGUAGE_DE: "de",
        }
        for language, code in expected.items():
            settings.language = language
            self.assertEqual(settings.get_language_code(), code, language)
            self.assertTrue(settings.should_force_language())

    def test_system_language_resolved_from_startup_code(self):
        settings = UserSettingsEntity()
        settings.language = UserSettingsEntity.LANGUAGE_SYSTEM
        settings.set_system_language_code("fr")
        self.assertEqual(settings.get_language_code(), "fr")
        self.assertFalse(settings.should_force_language())

    def test_unknown_language_falls_back_to_english(self):
        settings = UserSettingsEntity()
        settings.language = "klingon"
        self.assertEqual(settings.get_language_code(), "en")

    def test_architecture_filter(self):
        settings = UserSettingsEntity()
        settings.set_architecture_filter(UserSettingsEntity.ARCHITECTURE_FILTER_ARM)
        self.assertEqual(settings.get_architecture_filter_arch(), "aarch64")
        settings.set_architecture_filter(UserSettingsEntity.ARCHITECTURE_FILTER_NONE)
        self.assertIsNone(settings.get_architecture_filter_arch())

    def test_json_roundtrip(self):
        settings = UserSettingsEntity()
        settings.language = UserSettingsEntity.LANGUAGE_FR
        settings.installation_scope = "system"
        settings.installation_game_path = "/games"
        restored = UserSettingsEntity()
        restored.load(json.loads(settings.get_json_string()))
        self.assertEqual(restored.language, UserSettingsEntity.LANGUAGE_FR)
        self.assertFalse(restored.is_user_scope())
        self.assertTrue(restored.has_game_path())


class PermissionOverrideTest(unittest.TestCase):
    def _perm(self, raw):
        return PermissionOverrideEntity(raw)

    def test_toggle_flags_per_type(self):
        cases = [
            ("sound", "pulseaudio", "--socket=pulseaudio", "--nosocket=pulseaudio"),
            ("socket", "wayland", "--socket=wayland", "--nosocket=wayland"),
            ("device", "all", "--device=all", "--nodevice=all"),
            ("share", "network", "--share=network", "--unshare=network"),
        ]
        for ptype, value, grant, revoke in cases:
            perm = self._perm({"type": ptype, "value": value})
            self.assertTrue(perm.is_toggle())
            self.assertEqual(perm.get_toggle_flag(True), grant)
            self.assertEqual(perm.get_toggle_flag(False), revoke)

    def test_sound_defaults_to_pulseaudio(self):
        perm = self._perm({"type": "sound"})
        self.assertEqual(perm.get_value(), "pulseaudio")
        self.assertEqual(perm.get_toggle_metadata_key(), "sockets")

    def test_env_yes_no_subvalues(self):
        perm = self._perm(
            {"type": "env_yesno", "value": "MANGOHUD", "subValueYes": "1", "subValueNo": "0"}
        )
        self.assertTrue(perm.is_env_yes_no())
        self.assertEqual(perm.get_env_flag(True), "--env=MANGOHUD=1")
        self.assertEqual(perm.get_env_flag(False), "--env=MANGOHUD=0")

    def test_filesystem_and_game_path(self):
        perm = self._perm(
            {"type": "filesystem", "label": PermissionOverrideEntity.GAME_PATH_LABEL, "value": "~/games"}
        )
        self.assertTrue(perm.is_filesystem())
        self.assertTrue(perm.is_game_path())
        other = self._perm({"type": "filesystem", "label": "other", "value": "home"})
        self.assertFalse(other.is_game_path())
        noprompt = self._perm({"type": "filesystem_noprompt", "value": "home"})
        self.assertTrue(noprompt.is_filesystem_no_prompt())
        self.assertFalse(noprompt.is_filesystem())

    def test_install_predicates_and_default(self):
        flathub = self._perm({"type": "install_flatpak_yesno", "value": "org.x.Ext"})
        forge = self._perm({"type": "install_forge_flatpak_yesno", "value": "https://codeberg.org/o/r"})
        self.assertTrue(flathub.is_install_yes_no())
        self.assertTrue(flathub.is_install_flatpak_yes_no())
        self.assertTrue(forge.is_install_forge_flatpak_yes_no())
        self.assertTrue(flathub.is_active_by_default())
        off = self._perm({"type": "install_flatpak_yesno", "value": "x", "default": False})
        self.assertFalse(off.is_active_by_default())


class RecipeAndBundleTest(unittest.TestCase):
    def test_recipe_parses_permissions_and_hidden(self):
        recipe = RecipeEntity(
            {
                "title": "T",
                "description": "D",
                "flatpak": "org.test.App",
                "hidden": True,
                "flatpakPermissionToOverrideList": [
                    {"type": "sound", "value": "pulseaudio"},
                    {"type": "filesystem_noprompt", "value": "home"},
                ],
            }
        )
        self.assertTrue(recipe.is_hidden())
        perms = recipe.get_permission_to_override_list()
        self.assertEqual(len(perms), 2)
        self.assertTrue(perms[0].is_sound())

    def test_recipe_without_permissions(self):
        recipe = RecipeEntity({"title": "T", "description": "D", "flatpak": "x"})
        self.assertFalse(recipe.is_hidden())
        self.assertEqual(recipe.get_permission_to_override_list(), [])

    def test_bundle_entity(self):
        bundle = BundleEntity(
            {"id": "gaming", "label": "Gaming", "icon": "i.png", "applicationList": ["a", "b"]}
        )
        self.assertEqual(bundle.get_application_list(), ["a", "b"])
        self.assertEqual(bundle.get_icon(), "i.png")


class AppstreamShortEntityTest(unittest.TestCase):
    def test_repo_id_list_json_and_legacy(self):
        entity = AppstreamShortEntity("org.x.App", "n", "", "s", "{}", '["flathub","fedora"]')
        self.assertEqual(entity.get_flatpak_repo_id_list(), ["flathub", "fedora"])
        self.assertEqual(entity.get_flatpak_repo_id(), "flathub")
        # Legacy rows store a JSON-encoded string, not a JSON array.
        legacy = AppstreamShortEntity("org.x.App", "n", "", "s", "{}", '"fedora"')
        self.assertEqual(legacy.get_flatpak_repo_id_list(), ["fedora"])
        broken = AppstreamShortEntity("org.x.App", "n", "", "s", "{}", "{not json")
        self.assertEqual(broken.get_flatpak_repo_id_list(), [])
        self.assertEqual(broken.get_flatpak_repo_id(), "flathub")

    def test_branding_lazy_loaded_from_metadata(self):
        # metadataObj stores the *parsed* branding dict, not the raw list
        metadata = json.dumps({"branding": {"light": "#abc", "dark": "#123"}})
        entity = AppstreamShortEntity("org.x.App", "n", "", "s", metadata)
        self.assertEqual(entity.get_branding_light(), "#abc")
        self.assertEqual(entity.get_branding_dark(), "#123")

    def test_branding_defaults_without_metadata(self):
        entity = AppstreamShortEntity("org.x.App", "n", "", "s", None)
        self.assertEqual(entity.get_branding_light(), "#888888")
        self.assertEqual(entity.get_branding_dark(), "#333333")


class SmallEntitiesTest(unittest.TestCase):
    def test_process_call_builds_argv(self):
        call = ProcessCallEntity(["flatpak", "install"])
        call.add_arg("--user")
        self.assertEqual(call.get_arg_list(), ["flatpak", "install", "--user"])

    def test_flatpak_repo_entity_empty_api(self):
        entity = FlatpakRepoEntity({"id": "r", "url": "u", "api": None, "scope": "--user"})
        self.assertEqual(entity.getApi(), "")
        self.assertEqual(entity.getScope(), "--user")

    def test_export_entity_source_url_conditional(self):
        plain = ExportEntity("org.x.App", "user")
        self.assertNotIn("source_url", plain.get_object())
        forge = ExportEntity("org.x.App", "user", "https://github.com/o/r")
        forge.add_override_filesystem("home")
        obj = forge.get_object()
        self.assertEqual(obj["source_url"], "https://github.com/o/r")
        self.assertEqual(obj["override_filesystem_list"], ["home"])

    def test_local_app_entity_skipped_version_roundtrip(self):
        entity = LocalAppEntity(
            {"id": "org.x.App", "name": "n", "url": "u", "version": "v", "skipped_version": "v2"}
        )
        self.assertEqual(entity.to_dict()["skipped_version"], "v2")
        entity.skipped_version = ""
        self.assertNotIn("skipped_version", entity.to_dict())

    def test_api_cache_entity_timestamps_and_lang(self):
        entity = ApiCacheEntity("parameters", "{}")
        self.assertEqual(entity.get_home_api_updated_timestamp(), 0)
        self.assertEqual(entity.get_api_last_sync_timestamp(), 0)
        self.assertEqual(entity.get_api_last_lang(), "no")
        entity.update_api_last_sync_timestamp(1234, "fr")
        self.assertEqual(entity.get_api_last_sync_timestamp(), 1234)
        self.assertEqual(entity.get_api_last_lang(), "fr")
        entity.update_home_api_updated_timestamp(5678)
        self.assertEqual(entity.get_home_api_updated_timestamp(), 5678)
        # Both updates preserved in the same content.
        self.assertEqual(entity.get_api_last_sync_timestamp(), 1234)

    def test_api_cache_entity_app_id_list(self):
        entity = ApiCacheEntity("trendingApi", '["a", "b"]')
        self.assertEqual(entity.get_app_id_list(), ["a", "b"])


if __name__ == "__main__":
    unittest.main()
