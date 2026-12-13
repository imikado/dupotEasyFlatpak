"""Regression tests for audit points 5 (ms vs seconds in should_update)
and 6 (dark branding overwritten by light)."""
import json
import time
import unittest

from tests.base import setup_test_data

setup_test_data()

from domain.entity.appstream_long_entity import AppstreamLongEntity  # noqa: E402

DAY = 86400


class ShouldUpdateTest(unittest.TestCase):
    def setUp(self):
        self.now = int(time.time())
        self.entity = AppstreamLongEntity()

    def test_legacy_milliseconds_old_needs_update(self):
        self.entity.last_update = (self.now - 2 * DAY) * 1000
        self.assertTrue(self.entity.should_update(self.now))

    def test_legacy_milliseconds_recent_does_not(self):
        self.entity.last_update = self.now * 1000
        self.assertFalse(self.entity.should_update(self.now))

    def test_seconds_old_needs_update(self):
        self.entity.last_update = self.now - 2 * DAY
        self.assertTrue(self.entity.should_update(self.now))

    def test_seconds_recent_does_not(self):
        self.entity.last_update = self.now
        self.assertFalse(self.entity.should_update(self.now))

    def test_never_updated_needs_update(self):
        self.entity.last_update = 0
        self.assertTrue(self.entity.should_update(self.now))


class BrandingTest(unittest.TestCase):
    def test_light_and_dark_are_distinct(self):
        entity = AppstreamLongEntity()
        entity.metadata_obj = json.dumps(
            {"branding": {"light": "ff0000", "dark": "00ff00"}}
        )
        entity.load_metadata_obj()
        self.assertEqual(entity.get_branding_light(), "ff0000")
        self.assertEqual(entity.get_branding_dark(), "00ff00")

    def test_light_only_keeps_default_dark(self):
        entity = AppstreamLongEntity()
        entity.metadata_obj = json.dumps({"branding": {"light": "ff0000"}})
        entity.load_metadata_obj()
        self.assertEqual(entity.get_branding_light(), "ff0000")
        self.assertEqual(entity.get_branding_dark(), "cccccc")

    def test_no_branding_keeps_defaults(self):
        entity = AppstreamLongEntity()
        entity.metadata_obj = "{}"
        entity.load_metadata_obj()
        self.assertEqual(entity.get_branding_light(), "eeeeee")
        self.assertEqual(entity.get_branding_dark(), "cccccc")


if __name__ == "__main__":
    unittest.main()