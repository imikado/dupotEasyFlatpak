"""AppstreamRepository flows against the throwaway DB: raw insert/update,
multi-repo tracking, repo deletion precision, ordering, arch filter."""
import json
import unittest

from tests.base import setup_test_data

setup_test_data()

from domain.entity.user_settings_entity import UserSettingsEntity  # noqa: E402
from infrastructure.repository.appstream_repository import AppstreamRepository  # noqa: E402

TEST_IDS = ["org.test.Alpha", "org.test.Beta", "org.test.Gamma"]


def _raw(app_id="org.test.Alpha", **overrides):
    raw = {
        "app_id": app_id,
        "name": "Alpha",
        "summary": "sum",
        "project_license": "GPL",
        "icon": "https://x/i.png",
        "main_categories": "Game",
        "developer_name": "dev",
        "verification_verified": False,
    }
    raw.update(overrides)
    return raw


class AppstreamRepositoryTest(unittest.TestCase):
    def setUp(self):
        self.repo = AppstreamRepository()
        self._cleanup()
        self.addCleanup(self._cleanup)
        UserSettingsEntity().reset_to_defaults()

    def _cleanup(self):
        for app_id in TEST_IDS:
            self.repo.delete_by_id(app_id)
        UserSettingsEntity().reset_to_defaults()

    def test_insert_from_raw_then_get_by_id(self):
        self.repo.insert_from_raw_object(_raw())
        app = self.repo.get_by_id("org.test.Alpha")
        self.assertIsNotNone(app)
        self.assertEqual(app.name, "Alpha")
        self.assertEqual(app.get_flatpak_repo_id(), "flathub")
        self.assertEqual(app.last_update, 0)

    def test_update_from_raw_sets_details_and_timestamp(self):
        self.repo.insert_from_raw_object(_raw())
        self.repo.update_from_raw_object_with_id(
            "org.test.Alpha",
            {
                "name": "Alpha 2",
                "summary": "new sum",
                "description": "<p>desc</p>",
                "urls": {"homepage": "https://alpha.example"},
                "screenshots": [
                    {"sizes": [
                        {"width": "500", "src": "https://x/small.png"},
                        {"width": "800", "src": "https://x/big.png"},
                    ]}
                ],
                "releases": [{"version": "2.0", "timestamp": 1700000000}],
                "arches": ["x86_64"],
                "branding": [
                    {"scheme_preference": "light", "value": "#ffffff"},
                    {"scheme_preference": "dark", "value": "#000000"},
                ],
                "metadata": {"flathub::verification::verified": "true"},
                "download_size": 1234,
                "installed_size": 5678,
            },
        )
        app = self.repo.get_by_id("org.test.Alpha")
        self.assertEqual(app.name, "Alpha 2")
        self.assertEqual(app.get_url_homepage(), "https://alpha.example")
        shots = app.get_screenshot_list()
        self.assertEqual(len(shots), 1)
        self.assertEqual(shots[0].preview, "https://x/small.png")
        self.assertEqual(shots[0].large, "https://x/big.png")
        self.assertEqual(app.get_release_list()[0].version, "2.0")
        self.assertEqual(app.get_arche_list(), ["x86_64"])
        self.assertEqual(app.get_branding_light(), "#ffffff")
        self.assertEqual(app.get_branding_dark(), "#000000")
        self.assertTrue(app.is_flathub_verified())
        self.assertGreater(app.last_update, 1_000_000_000)  # seconds, not ms
        self.assertFalse(app.should_update(app.last_update + 10))

    def test_screenshot_without_both_sizes_dropped(self):
        self.repo.insert_from_raw_object(_raw())
        self.repo.update_from_raw_object_with_id(
            "org.test.Alpha",
            {"screenshots": [{"sizes": [{"width": "500", "src": "only-small"}]}]},
        )
        self.assertEqual(self.repo.get_by_id("org.test.Alpha").get_screenshot_list(), [])

    def test_add_flatpak_repo_id_dedup_and_case_insensitive(self):
        self.repo.insert_from_raw_object(_raw())
        self.repo.add_flatpak_repo_id("org.test.alpha", "fedora")  # different casing
        self.repo.add_flatpak_repo_id("org.test.Alpha", "fedora")  # duplicate
        app = self.repo.get_by_id("org.test.Alpha")
        self.assertEqual(app.get_flatpak_repo_id_list(), ["flathub", "fedora"])

    def test_delete_repo_keeps_multi_repo_app_drops_single(self):
        self.repo.insert_from_raw_object(_raw("org.test.Alpha"))
        self.repo.insert_from_raw_object(_raw("org.test.Beta"))
        self.repo.add_flatpak_repo_id("org.test.Alpha", "fedora")
        self.repo.delete_by_flatpak_repo_id("flathub")
        self.assertIsNotNone(self.repo.get_by_id("org.test.Alpha"))
        self.assertEqual(
            self.repo.get_by_id("org.test.Alpha").get_flatpak_repo_id_list(), ["fedora"]
        )
        self.assertIsNone(self.repo.get_by_id("org.test.Beta"))

    def test_delete_repo_like_overmatch_is_filtered(self):
        # LIKE '%"foo"%' would also match "foobar" — the JSON check must
        # keep rows whose repo list doesn't actually contain "foo".
        self.repo.insert_from_raw_object(_raw("org.test.Alpha"), "foobar")
        self.repo.delete_by_flatpak_repo_id("foo")
        self.assertIsNotNone(self.repo.get_by_id("org.test.Alpha"))

    def test_bare_rows_listed_for_retry(self):
        self.repo.insert_missing_remote_app_id("org.test.Gamma", "Gamma", "fedora")
        bare = self.repo.get_bare_app_id_list_by_flatpak_repo_id("fedora")
        self.assertIn("org.test.Gamma", bare)
        self.repo.update_from_raw_object_with_id("org.test.Gamma", {"name": "Gamma"})
        self.assertNotIn(
            "org.test.Gamma",
            self.repo.get_bare_app_id_list_by_flatpak_repo_id("fedora"),
        )

    def test_ordered_list_sorted_by_name(self):
        self.repo.insert_from_raw_object(_raw("org.test.Alpha", name="Zeta"))
        self.repo.insert_from_raw_object(_raw("org.test.Beta", name="Alpha"))
        ordered = self.repo.get_list_by_id_list_ordered(["org.test.Alpha", "org.test.Beta"])
        self.assertEqual([a.name for a in ordered], ["Alpha", "Zeta"])

    def test_arch_filter(self):
        self.repo.insert_from_raw_object(_raw("org.test.Alpha"))
        self.repo.insert_from_raw_object(_raw("org.test.Beta"))
        self.repo.insert_from_raw_object(_raw("org.test.Gamma"))
        self.repo.update_from_raw_object_with_id("org.test.Alpha", {"arches": ["x86_64"]})
        self.repo.update_from_raw_object_with_id("org.test.Beta", {"arches": ["aarch64"]})
        # Gamma keeps archeList = [] (unknown) — must stay visible.
        settings = UserSettingsEntity()
        settings.set_architecture_filter(UserSettingsEntity.ARCHITECTURE_FILTER_X86)
        ids = {a.id for a in self.repo.get_list_by_id_list(TEST_IDS)}
        self.assertEqual(ids, {"org.test.Alpha", "org.test.Gamma"})
        settings.set_architecture_filter(UserSettingsEntity.ARCHITECTURE_FILTER_NONE)
        ids = {a.id for a in self.repo.get_list_by_id_list(TEST_IDS)}
        self.assertEqual(ids, set(TEST_IDS))

    def test_search_priority_name_before_summary(self):
        # Unique term: the throwaway DB still holds the real Flathub
        # catalog, a common word would match unrelated apps.
        self.repo.insert_from_raw_object(_raw("org.test.Alpha", name="Zeta", summary="zzneedle here"))
        self.repo.insert_from_raw_object(_raw("org.test.Beta", name="Zzneedle App", summary="other"))
        results = self.repo.get_list_by_seach("zzneedle")
        self.assertEqual([a.id for a in results], ["org.test.Beta", "org.test.Alpha"])

    def test_reset_updated_for_all_marks_everything_stale(self):
        self.repo.insert_from_raw_object(_raw())
        self.repo.update_from_raw_object_with_id("org.test.Alpha", {"name": "Alpha"})
        self.repo.reset_updated_for_all()
        stale = {row["id"] for row in self.repo.get_all_app_id_should_update_list()}
        self.assertIn("org.test.Alpha", stale)


if __name__ == "__main__":
    unittest.main()
