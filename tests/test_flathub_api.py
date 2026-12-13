"""FlathubApi: error tolerance of the guarded methods, locale injection,
response parsing."""
import io
import json
import unittest
import urllib.error
from unittest import mock

from tests.base import setup_test_data

setup_test_data()

from domain.entity.user_settings_entity import UserSettingsEntity  # noqa: E402
from infrastructure.api.flathub_api import FlathubApi  # noqa: E402


class _FakeResponse:
    def __init__(self, payload: bytes):
        self._stream = io.BytesIO(payload)

    def read(self, size=-1):
        return self._stream.read(size)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class GuardedMethodsTest(unittest.TestCase):
    def setUp(self):
        self.api = FlathubApi()

    def _call(self, method, payload=None, side_effect=None):
        response = _FakeResponse(json.dumps(payload).encode()) if payload is not None else None
        with mock.patch(
            "infrastructure.api.flathub_api.urllib.request.urlopen",
            return_value=response,
            side_effect=side_effect,
        ):
            return method()

    def test_search_apps_success(self):
        hits = [{"app_id": "org.test.App"}]
        self.assertEqual(self._call(lambda: self.api.search_apps("q"), {"hits": hits}), hits)

    def test_search_apps_network_error_returns_empty(self):
        self.assertEqual(
            self._call(lambda: self.api.search_apps("q"), side_effect=urllib.error.URLError("x")),
            [],
        )

    def test_search_apps_malformed_json_returns_empty(self):
        with mock.patch(
            "infrastructure.api.flathub_api.urllib.request.urlopen",
            return_value=_FakeResponse(b"<html>not json</html>"),
        ):
            self.assertEqual(self.api.search_apps("q"), [])

    def test_get_appstream_by_id_success_and_error(self):
        obj = {"app_id": "org.test.App", "name": "App"}
        self.assertEqual(self._call(lambda: self.api.get_appstream_by_id("org.test.App"), obj), obj)
        self.assertIsNone(
            self._call(
                lambda: self.api.get_appstream_by_id("org.test.App"),
                side_effect=OSError("offline"),
            )
        )

    def test_get_summary_by_id_error_returns_none(self):
        self.assertIsNone(
            self._call(
                lambda: self.api.get_summary_by_id("org.test.App"),
                side_effect=OSError("offline"),
            )
        )

    def test_apps_of_the_week_parsed(self):
        payload = {"apps": [{"app_id": "a"}, {"app_id": "b"}]}
        self.assertEqual(
            self._call(lambda: self.api.get_app_id_list_of_the_week("2026-12-13"), payload),
            ["a", "b"],
        )


class LocaleInjectionTest(unittest.TestCase):
    def tearDown(self):
        UserSettingsEntity().reset_to_defaults()

    def test_locale_follows_user_language(self):
        UserSettingsEntity().language = UserSettingsEntity.LANGUAGE_FR
        api = FlathubApi()
        with mock.patch(
            "infrastructure.api.flathub_api.urllib.request.urlopen",
            return_value=_FakeResponse(b'{"hits": []}'),
        ) as urlopen:
            api.get_trending_apps()
        # Collection endpoints are called with a plain URL string.
        url = urlopen.call_args[0][0]
        self.assertIn("locale=fr", url)

    def test_search_posts_query_as_json(self):
        api = FlathubApi()
        with mock.patch(
            "infrastructure.api.flathub_api.urllib.request.urlopen",
            return_value=_FakeResponse(b'{"hits": []}'),
        ) as urlopen:
            api.search_apps("gimp")
        request = urlopen.call_args[0][0]
        self.assertEqual(json.loads(request.data), {"query": "gimp"})
        self.assertEqual(request.get_header("Content-type"), "application/json")


if __name__ == "__main__":
    unittest.main()
