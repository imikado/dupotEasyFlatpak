"""ForgeReleaseCacheRepository: TTL, key normalization, negative caching,
corrupt-file tolerance, reset."""
import json
import os
import time
import unittest
from unittest import mock

from tests.base import setup_test_data

setup_test_data()

from domain.conf.path_conf import PathConf  # noqa: E402
from infrastructure.repository.forge_release_cache_repository import (  # noqa: E402
    ForgeReleaseCacheRepository,
)


class ForgeReleaseCacheTest(unittest.TestCase):
    def setUp(self):
        self.path = PathConf().get_forge_release_cache_path()
        self._remove()
        self.addCleanup(self._remove)
        self.cache = ForgeReleaseCacheRepository()

    def _remove(self):
        if os.path.exists(self.path):
            os.remove(self.path)

    def test_miss_then_hit(self):
        url = "https://github.com/o/r"
        hit, info = self.cache.get_fresh(url)
        self.assertFalse(hit)
        self.cache.set(url, {"tag_name": "v1"})
        hit, info = self.cache.get_fresh(url)
        self.assertTrue(hit)
        self.assertEqual(info["tag_name"], "v1")

    def test_negative_result_is_cached_too(self):
        # Reachable project without .flatpak release: None must be a hit,
        # otherwise every sync re-queries the rate-limited forge API.
        self.cache.set("https://github.com/o/r", None)
        hit, info = self.cache.get_fresh("https://github.com/o/r")
        self.assertTrue(hit)
        self.assertIsNone(info)

    def test_key_normalized_case_whitespace_trailing_slash(self):
        self.cache.set("https://github.com/O/R/", {"tag_name": "v1"})
        hit, info = self.cache.get_fresh("  https://github.com/o/r  ")
        self.assertTrue(hit)
        self.assertEqual(info["tag_name"], "v1")

    def test_stale_entry_is_miss(self):
        self.cache.set("https://github.com/o/r", {"tag_name": "v1"})
        future = time.time() + ForgeReleaseCacheRepository.TTL + 10
        with mock.patch(
            "infrastructure.repository.forge_release_cache_repository.time.time",
            return_value=future,
        ):
            hit, _info = self.cache.get_fresh("https://github.com/o/r")
        self.assertFalse(hit)

    def test_future_timestamp_is_miss(self):
        # Clock went backwards (or hand-edited file): don't serve forever.
        with open(self.path, "w") as f:
            json.dump(
                {"https://github.com/o/r": {"checked_at": time.time() + 99999, "release": {}}},
                f,
            )
        hit, _info = self.cache.get_fresh("https://github.com/o/r")
        self.assertFalse(hit)

    def test_corrupt_file_is_miss_not_crash(self):
        with open(self.path, "w") as f:
            f.write('{"https://github.com/o/r": {"checked')
        hit, _info = self.cache.get_fresh("https://github.com/o/r")
        self.assertFalse(hit)
        # Still writable afterwards.
        self.cache.set("https://github.com/o/r", {"tag_name": "v2"})
        self.assertTrue(self.cache.get_fresh("https://github.com/o/r")[0])

    def test_non_dict_entries_are_miss(self):
        with open(self.path, "w") as f:
            json.dump({"https://github.com/o/r": "garbage", "list": [1, 2]}, f)
        self.assertFalse(self.cache.get_fresh("https://github.com/o/r")[0])

    def test_reset_clears_entries(self):
        self.cache.set("https://github.com/o/r", {"tag_name": "v1"})
        self.cache.reset()
        self.assertFalse(self.cache.get_fresh("https://github.com/o/r")[0])
        self.assertFalse(os.path.exists(self.path))

    def test_write_is_atomic_no_tmp_leftover(self):
        self.cache.set("https://github.com/o/r", {"tag_name": "v1"})
        self.assertTrue(os.path.exists(self.path))
        leftovers = [
            n for n in os.listdir(os.path.dirname(self.path)) if n.endswith(".tmp")
        ]
        self.assertEqual(leftovers, [])


if __name__ == "__main__":
    unittest.main()
