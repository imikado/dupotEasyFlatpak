"""Regression tests for audit point 55 (is_arabic_font_shaping_broken was
called from main.py but never defined — Arabic-locale startup crash)."""
import subprocess
import unittest
from unittest import mock

from tests.base import setup_test_data

setup_test_data()

from infrastructure.api.flatpak_api import FlatpakApi  # noqa: E402


class ArabicFontShapingCheckTest(unittest.TestCase):
    def setUp(self):
        self.api = FlatpakApi()

    def _check(self, stdout="", returncode=0, side_effect=None):
        completed = subprocess.CompletedProcess(
            args=[], returncode=returncode, stdout=stdout, stderr=""
        )
        with mock.patch.object(
            subprocess, "run", return_value=completed, side_effect=side_effect
        ) as run:
            result = self.api.is_arabic_font_shaping_broken()
        return result, run

    def test_method_exists(self):
        self.assertTrue(callable(getattr(self.api, "is_arabic_font_shaping_broken", None)))

    def test_arabic_covered_font_is_not_broken(self):
        # Real fc-match output is pipe-separated.
        broken, run = self._check(stdout="en|fr|ar|ur\n")
        self.assertFalse(broken)
        cmd = run.call_args[0][0]
        self.assertEqual(cmd[0], "fc-match")
        self.assertIn("sans-serif:lang=ar", cmd)

    def test_font_without_arabic_coverage_is_broken(self):
        broken, _run = self._check(stdout="en|fr|de\n")
        self.assertTrue(broken)

    def test_fc_match_failure_is_not_broken(self):
        broken, _run = self._check(returncode=1)
        self.assertFalse(broken)

    def test_missing_fc_match_is_not_broken(self):
        broken, _run = self._check(side_effect=FileNotFoundError("fc-match"))
        self.assertFalse(broken)

    def test_timeout_is_not_broken(self):
        broken, _run = self._check(
            side_effect=subprocess.TimeoutExpired(cmd="fc-match", timeout=10)
        )
        self.assertFalse(broken)


if __name__ == "__main__":
    unittest.main()
