"""Screenshot download timeout and stale-request guard."""
import unittest
from unittest import mock

from tests.base import setup_test_data

setup_test_data()

from infrastructure.ui import appstream_page  # noqa: E402


class FetchScreenshotTest(unittest.TestCase):
    def test_urlopen_called_with_timeout_and_converted(self):
        response = mock.MagicMock()
        response.__enter__.return_value = response
        response.read.return_value = b"webp"
        with mock.patch.object(
            appstream_page.urllib.request, "urlopen", return_value=response
        ) as urlopen, mock.patch.object(
            appstream_page, "_webp_to_png", return_value=b"png"
        ) as conv:
            result = appstream_page._fetch_screenshot_png("http://x/y.webp")
        urlopen.assert_called_once_with("http://x/y.webp", timeout=15)
        conv.assert_called_once_with(b"webp")
        self.assertEqual(result, b"png")

    def test_timeout_constant(self):
        self.assertEqual(appstream_page._SCREENSHOT_TIMEOUT, 15)


class LatestRequestTest(unittest.TestCase):
    def test_older_token_not_current(self):
        latest = appstream_page._LatestRequest()
        first = latest.next()
        self.assertTrue(latest.is_current(first))
        second = latest.next()
        self.assertFalse(latest.is_current(first))
        self.assertTrue(latest.is_current(second))


if __name__ == "__main__":
    unittest.main()
