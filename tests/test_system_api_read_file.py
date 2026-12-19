"""SystemApi.read_file closes its file handle."""
import os
import tempfile
import unittest

from tests.base import setup_test_data

setup_test_data()

from infrastructure.api.system_api import SystemApi  # noqa: E402


class ReadFileTest(unittest.TestCase):
    def test_read_file(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "f.txt")
            with open(path, "w") as f:
                f.write("héllo")
            self.assertEqual(SystemApi().read_file(path), "héllo")


if __name__ == "__main__":
    unittest.main()
