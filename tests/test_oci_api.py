"""OciApi: appstream XML parsing, data-URI icon decoding, multi-arch
manifest selection, enrichment assembly and network-error tolerance."""
import base64
import unittest
import urllib.error
from unittest import mock

from tests.base import setup_test_data

setup_test_data()

from infrastructure.api.oci_api import OciApi  # noqa: E402

SAMPLE_XML = """<?xml version="1.0" encoding="UTF-8"?>
<component type="desktop-application">
  <id>org.test.App</id>
  <name>Test App</name>
  <summary>A summary</summary>
  <developer_name>Dev</developer_name>
  <project_license>GPL-3.0</project_license>
  <description><p>First</p><p>Second</p></description>
  <categories><category>Game</category><category>Utility</category></categories>
  <url type="homepage">https://test.example</url>
  <url type="bugtracker">https://bugs.test.example</url>
  <screenshots>
    <screenshot><image>https://x/shot.png</image></screenshot>
  </screenshots>
  <releases>
    <release version="2.0" timestamp="1700000000"/>
    <release version="bad" timestamp="notanint"/>
  </releases>
</component>
"""


class ParseAppstreamXmlTest(unittest.TestCase):
    def setUp(self):
        self.api = OciApi()

    def test_full_sample(self):
        raw = self.api._parse_appstream_xml(SAMPLE_XML, "org.test.App")
        self.assertEqual(raw["name"], "Test App")
        self.assertEqual(raw["summary"], "A summary")
        self.assertEqual(raw["developer_name"], "Dev")
        self.assertEqual(raw["main_categories"], "Game")
        self.assertEqual(raw["categories"], ["Game", "Utility"])
        self.assertEqual(raw["urls"]["homepage"], "https://test.example")
        self.assertIn("<p>First</p>", raw["description"])
        self.assertEqual(len(raw["screenshots"]), 1)
        sizes = raw["screenshots"][0]["sizes"]
        self.assertEqual({s["width"] for s in sizes}, {"500", "800"})
        self.assertEqual(raw["releases"], [{"version": "2.0", "timestamp": 1700000000}])

    def test_malformed_xml_returns_empty_raw_with_all_keys(self):
        raw = self.api._parse_appstream_xml("<not closed", "org.test.App")
        for key in ["app_id", "name", "summary", "description", "project_license",
                    "developer_name", "icon", "main_categories", "verification_verified"]:
            self.assertIn(key, raw)
        self.assertEqual(raw["name"], "")

    def test_empty_raw_obj_has_insert_required_keys(self):
        raw = self.api._empty_raw_obj("org.test.App")
        # insert_from_raw_object indexes these directly — none may be missing.
        for key in ["app_id", "name", "summary", "project_license", "icon",
                    "main_categories", "developer_name", "verification_verified"]:
            self.assertIn(key, raw)


class DataUriTest(unittest.TestCase):
    def test_valid_base64_with_and_without_padding(self):
        payload = b"icon-bytes"
        encoded = base64.b64encode(payload).decode()
        uri = f"data:image/png;base64,{encoded}"
        self.assertEqual(OciApi._decode_data_uri(uri), payload)
        self.assertEqual(OciApi._decode_data_uri(uri.rstrip("=")), payload)

    def test_invalid_inputs(self):
        # "a" alone can never be valid base64 (1 data char + padding).
        for uri in [None, "", "https://x/icon.png", "data:image/png;base64,a"]:
            self.assertIsNone(OciApi._decode_data_uri(uri), repr(uri))


class PlatformManifestTest(unittest.TestCase):
    def test_amd64_preferred(self):
        entries = [
            {"platform": {"architecture": "arm64"}, "digest": "sha256:arm"},
            {"platform": {"architecture": "amd64"}, "digest": "sha256:amd"},
        ]
        self.assertEqual(OciApi._pick_platform_manifest(entries)["digest"], "sha256:amd")

    def test_fallback_first_when_no_amd64(self):
        entries = [{"platform": {"architecture": "arm64"}, "digest": "sha256:arm"}]
        self.assertEqual(OciApi._pick_platform_manifest(entries)["digest"], "sha256:arm")

    def test_empty_list(self):
        self.assertIsNone(OciApi._pick_platform_manifest([]))


class EnrichmentTest(unittest.TestCase):
    def setUp(self):
        self.api = OciApi()

    def test_labels_assembled_into_raw_obj(self):
        labels = {
            "org.freedesktop.appstream.appdata": SAMPLE_XML,
            "org.flatpak.download-size": "1234",
            "org.flatpak.installed-size": "5678",
            "org.flatpak.ref": "app/org.test.App/x86_64/stable",
            "org.freedesktop.appstream.icon-64": "data:image/png;base64,"
            + base64.b64encode(b"icon").decode(),
        }
        with mock.patch.object(self.api, "_get_config_labels", return_value=labels):
            enrichment = self.api.get_enrichment_by_app_id("oci+https://registry", "org.test.App")
        raw = enrichment["raw_obj"]
        self.assertEqual(raw["name"], "Test App")
        self.assertEqual(raw["download_size"], 1234)
        self.assertEqual(raw["installed_size"], 5678)
        self.assertEqual(raw["arches"], ["x86_64"])
        self.assertEqual(enrichment["icon_bytes"], b"icon")

    def test_no_labels_returns_none(self):
        with mock.patch.object(self.api, "_get_config_labels", return_value=None):
            self.assertIsNone(self.api.get_enrichment_by_app_id("oci+https://r", "org.test.App"))

    def test_name_fallback_from_labels(self):
        with mock.patch.object(self.api, "_get_config_labels", return_value={"name": "Fallback"}):
            enrichment = self.api.get_enrichment_by_app_id("oci+https://r", "org.test.App")
        self.assertEqual(enrichment["raw_obj"]["name"], "Fallback")

    def test_bad_sizes_ignored(self):
        labels = {"name": "App", "org.flatpak.download-size": "huge"}
        with mock.patch.object(self.api, "_get_config_labels", return_value=labels):
            enrichment = self.api.get_enrichment_by_app_id("oci+https://r", "org.test.App")
        # Unparsable size: key left absent (callers default it to 0).
        self.assertEqual(enrichment["raw_obj"].get("download_size", 0), 0)

    def test_fetch_json_network_error_returns_none(self):
        with mock.patch(
            "infrastructure.api.oci_api.urllib.request.urlopen",
            side_effect=urllib.error.URLError("offline"),
        ):
            self.assertIsNone(self.api._fetch_json("https://r/v2/x/manifests/latest", "*/*"))


if __name__ == "__main__":
    unittest.main()
