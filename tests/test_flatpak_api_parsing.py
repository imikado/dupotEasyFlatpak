"""FlatpakApi parsing/logic that doesn't need flatpak itself: keyfile
parser, history log, external process detection, bundle header reading,
scope detection, downgrade pinning."""
import os
import subprocess
import unittest
from unittest import mock

from tests.base import setup_test_data

setup_test_data()

from domain.conf.path_conf import PathConf  # noqa: E402
from infrastructure.api.flatpak_api import FlatpakApi  # noqa: E402
from infrastructure.repository.pinned_apps_repository import PinnedAppsRepository  # noqa: E402


def _completed(stdout="", returncode=0):
    return subprocess.CompletedProcess(args=[], returncode=returncode, stdout=stdout, stderr="")


class ParseKeyfileTest(unittest.TestCase):
    def setUp(self):
        self.api = FlatpakApi()

    def test_sections_and_both_spacing_styles(self):
        content = (
            "# comment\n"
            "[Context]\n"
            "sockets=wayland;pulseaudio;\n"
            "shared = network;\n"
            "\n"
            "[Environment]\n"
            "MANGOHUD=1\n"
        )
        parsed = self.api._parse_keyfile(content)
        self.assertEqual(parsed["Context"]["sockets"], "wayland;pulseaudio")
        self.assertEqual(parsed["Context"]["shared"], "network")
        self.assertEqual(parsed["Environment"]["MANGOHUD"], "1")

    def test_keys_are_case_sensitive(self):
        parsed = self.api._parse_keyfile("[Environment]\nFoo=1\nfoo=2\n")
        self.assertEqual(parsed["Environment"]["Foo"], "1")
        self.assertEqual(parsed["Environment"]["foo"], "2")

    def test_empty_and_garbage(self):
        self.assertEqual(self.api._parse_keyfile(""), {})
        self.assertEqual(self.api._parse_keyfile("no section\nkey=value\n"), {})


class HistoryParsingTest(unittest.TestCase):
    def setUp(self):
        self.api = FlatpakApi()
        self.api._history_cache_by_id_list = {}

    def test_log_blocks_parsed_newest_first(self):
        info = _completed("flathub\n")
        log = _completed(
            "Commit: aaa111\nSubject: Update to 2.0\nDate: 2026-01-02 10:00\n\n"
            "Commit: bbb222\nSubject: Update to 1.0\nDate: 2025-12-01 09:00\n\n"
        )
        with mock.patch.object(
            subprocess, "run", side_effect=[info, log]
        ) as run:
            history = self.api.get_history_list_by_id("org.test.App")
        self.assertEqual([h.commit for h in history], ["aaa111", "bbb222"])
        self.assertEqual(history[0].subject, "Update to 2.0")
        # info probed with --show-origin, log from that origin
        self.assertIn("--show-origin", run.call_args_list[0][0][0])
        self.assertIn("remote-info", run.call_args_list[1][0][0])

    def test_history_cached_after_first_call(self):
        info = _completed("flathub\n")
        log = _completed("Commit: aaa\nSubject: s\nDate: d\n\n")
        with mock.patch.object(subprocess, "run", side_effect=[info, log]) as run:
            first = self.api.get_history_list_by_id("org.test.App")
            second = self.api.get_history_list_by_id("org.test.App")
        self.assertIs(first, second)
        self.assertEqual(run.call_count, 2)

    def test_incomplete_block_ignored(self):
        info = _completed("flathub\n")
        log = _completed("Commit: aaa\nSubject: s\n\n")  # no Date
        with mock.patch.object(subprocess, "run", side_effect=[info, log]):
            self.assertEqual(self.api.get_history_list_by_id("org.test.App"), [])


class RunningProcessesTest(unittest.TestCase):
    def setUp(self):
        self.api = FlatpakApi()

    def _detect(self, ps_output, running_flatpak=False):
        with mock.patch.object(
            self.api, "is_running_flatpak", return_value=running_flatpak
        ), mock.patch.object(
            subprocess, "run", return_value=_completed(ps_output)
        ) as run:
            found = self.api.get_running_flatpak_processes()
        return found, run

    def test_install_and_update_detected(self):
        ps = (
            "  PID  PPID COMMAND\n"
            " 1000     1 /usr/bin/flatpak install --user flathub org.gimp.GIMP -y\n"
            " 1001     1 flatpak update -y\n"
            " 1002     1 /usr/bin/python3 main.py\n"
            " 1003     1 flatpak run org.gimp.GIMP\n"
        )
        found, _run = self._detect(ps)
        by_pid = {p["pid"]: p for p in found}
        self.assertEqual(set(by_pid), {1000, 1001})
        self.assertEqual(by_pid[1000]["action"], "install")
        self.assertEqual(by_pid[1000]["app_id"], "org.gimp.GIMP")
        self.assertEqual(by_pid[1001]["action"], "update")

    def test_own_pid_excluded(self):
        ps = f"  PID PPID COMMAND\n{os.getpid()} 1 flatpak install flathub org.test.App -y\n"
        found, _run = self._detect(ps)
        self.assertEqual(found, [])

    def test_own_children_excluded(self):
        ps = f"  PID PPID COMMAND\n 77 {os.getpid()} flatpak update -y\n"
        found, _run = self._detect(ps)
        self.assertEqual(found, [])

    def test_appstream_refresh_excluded(self):
        ps = "  PID PPID COMMAND\n 78 1 flatpak update --appstream\n"
        found, _run = self._detect(ps)
        self.assertEqual(found, [])

    def test_flatpak_mode_uses_host_ps(self):
        ps = "  PID PPID COMMAND\n 42 1 flatpak install flathub org.test.App -y\n"
        _found, run = self._detect(ps, running_flatpak=True)
        cmd = run.call_args[0][0]
        self.assertEqual(cmd[:3], ["flatpak-spawn", "--host", "ps"])

    def test_native_mode_uses_plain_ps(self):
        _found, run = self._detect("  PID COMMAND\n")
        self.assertEqual(run.call_args[0][0][0], "ps")


class BundleInfoTest(unittest.TestCase):
    def setUp(self):
        self.api = FlatpakApi()
        self.tmp_dir = os.path.join(PathConf().get_data_path(), "bundle-test")
        os.makedirs(self.tmp_dir, exist_ok=True)
        self.addCleanup(self._cleanup)

    def _cleanup(self):
        import shutil

        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def _write_bundle(self, metadata: dict, name="app.flatpak") -> str:
        from gi.repository import GLib

        # Real flatpak bundle header: (a{sv} metadata, ay payload, a{sv} extra)
        meta = {key: GLib.Variant.new_string(value) for key, value in metadata.items()}
        variant = GLib.Variant.new_tuple(
            GLib.Variant("a{sv}", meta),
            GLib.Variant.new_bytestring(b"payload"),
            GLib.Variant("a{sv}", {}),
        )
        path = os.path.join(self.tmp_dir, name)
        with open(path, "wb") as f:
            f.write(variant.get_data_as_bytes().get_data())
        return path

    def test_ref_yields_real_app_id(self):
        path = self._write_bundle({"ref": "app/org.gimp.GIMP/x86_64/stable"})
        info = self.api.get_flatpak_bundle_info(path)
        self.assertEqual(info["name"], "org.gimp.GIMP")
        self.assertEqual(info["ref"], "app/org.gimp.GIMP/x86_64/stable")

    def test_runtime_ref(self):
        path = self._write_bundle({"ref": "runtime/org.test.Plugin/x86_64/1.0"})
        info = self.api.get_flatpak_bundle_info(path)
        self.assertEqual(info["name"], "org.test.Plugin")

    def test_invalid_file_falls_back_to_filename(self):
        path = os.path.join(self.tmp_dir, "MyApp.flatpak")
        with open(path, "wb") as f:
            f.write(b"not a bundle")
        info = self.api.get_flatpak_bundle_info(path)
        self.assertEqual(info["name"], "MyApp")
        self.assertNotIn("ref", info)


class InstallationScopeTest(unittest.TestCase):
    def test_user_scope_when_listed(self):
        api = FlatpakApi()
        with mock.patch.object(
            subprocess, "run", return_value=_completed("org.test.App\n")
        ):
            self.assertEqual(api.get_installation_scope("org.test.App"), "user")

    def test_system_scope_otherwise(self):
        api = FlatpakApi()
        with mock.patch.object(subprocess, "run", return_value=_completed("")):
            self.assertEqual(api.get_installation_scope("org.test.App"), "system")


class DowngradePinningTest(unittest.TestCase):
    def setUp(self):
        self.api = FlatpakApi()
        self.api._history_cache_by_id_list = {
            "org.test.App": [
                mock.Mock(commit="latest111"),
                mock.Mock(commit="older222"),
            ]
        }
        self.pinned_path = PathConf().get_pinned_app_list_path()
        self._remove()
        self.addCleanup(self._remove)

    def _remove(self):
        if os.path.exists(self.pinned_path):
            os.remove(self.pinned_path)

    def test_downgrade_to_older_commit_pins(self):
        call = self.api.get_downgrade_call("org.test.App", "older222", "--user")
        self.assertIn("--commit=older222", call)
        self.assertFalse(PinnedAppsRepository().has_id("org.test.App"))
        self.api.apply_pin_after_downgrade("org.test.App", "older222")
        self.assertTrue(PinnedAppsRepository().has_id("org.test.App"))

    def test_downgrade_to_latest_unpins(self):
        PinnedAppsRepository().insert_or_update("org.test.App", "older222")
        self.api.get_downgrade_call("org.test.App", "latest111", "--user")
        self.assertTrue(PinnedAppsRepository().has_id("org.test.App"))
        self.api.apply_pin_after_downgrade("org.test.App", "latest111")
        self.assertFalse(PinnedAppsRepository().has_id("org.test.App"))

    def test_system_scope_uses_pkexec(self):
        call = self.api.get_downgrade_call("org.test.App", "older222", "--system")
        self.assertIn("pkexec", call)
        self.assertIn("-u", call)  # env -u SHELL

    def test_user_scope_does_not_use_pkexec(self):
        call = self.api.get_downgrade_call("org.test.App", "older222", "--user")
        self.assertNotIn("pkexec", call)


class BundleConflictTest(unittest.TestCase):
    def setUp(self):
        self.api = FlatpakApi()

    def test_no_ref_no_conflict(self):
        with mock.patch.object(
            self.api, "get_flatpak_bundle_info", return_value={"name": "x"}
        ):
            self.assertIsNone(self.api.get_bundle_conflict("/x.flatpak", "--user"))

    def test_bundle_origin_remote_no_conflict(self):
        with mock.patch.object(
            self.api,
            "get_flatpak_bundle_info",
            return_value={"ref": "app/org.test.App/x86_64/stable"},
        ), mock.patch.object(
            self.api, "get_installed_origin", return_value="org.test.App-origin"
        ):
            self.assertIsNone(self.api.get_bundle_conflict("/x.flatpak", "--user"))

    def test_regular_origin_conflicts(self):
        with mock.patch.object(
            self.api,
            "get_flatpak_bundle_info",
            return_value={"ref": "app/org.test.App/x86_64/stable"},
        ), mock.patch.object(self.api, "get_installed_origin", return_value="flathub"):
            conflict = self.api.get_bundle_conflict("/x.flatpak", "--user")
        self.assertEqual(conflict, ("app/org.test.App/x86_64/stable", "flathub"))


if __name__ == "__main__":
    unittest.main()
