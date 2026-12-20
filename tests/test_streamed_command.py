"""run_streamed must always set the queue item status, exactly once."""
import unittest
from unittest import mock

from tests.base import setup_test_data, pump_main_loop

setup_test_data()

from infrastructure.service import streamed_command_service as svc  # noqa: E402


class _Item:
    def __init__(self):
        self.output = []
        self.statuses = []

    def append_output(self, line):
        self.output.append(line)

    def set_status(self, status):
        self.statuses.append(status)


def _proc(lines, rc):
    p = mock.Mock()
    p.stdout = iter(lines)
    p.wait.return_value = rc
    return p


class RunStreamedTest(unittest.TestCase):
    def test_success(self):
        item = _Item()
        seen = []
        with mock.patch.object(svc.subprocess, "Popen", return_value=_proc(["a\n", "b\n"], 0)):
            rc = svc.run_streamed(["x"], item, on_line=seen.append)
        pump_main_loop(20)
        self.assertEqual(rc, 0)
        self.assertEqual(item.output, ["a\n", "b\n"])
        self.assertEqual(seen, ["a\n", "b\n"])
        self.assertEqual(item.statuses, ["done"])

    def test_failure_code(self):
        item = _Item()
        with mock.patch.object(svc.subprocess, "Popen", return_value=_proc(["e\n"], 1)):
            rc = svc.run_streamed(["x"], item)
        pump_main_loop(20)
        self.assertEqual(rc, 1)
        self.assertEqual(item.statuses, ["failed"])

    def test_popen_oserror(self):
        item = _Item()
        with mock.patch.object(svc.subprocess, "Popen", side_effect=OSError("no such binary")):
            rc = svc.run_streamed(["x"], item)
        pump_main_loop(20)
        self.assertEqual(rc, -1)
        self.assertEqual(item.statuses, ["failed"])
        self.assertTrue(any("no such binary" in l for l in item.output))

    def test_read_error_sets_failed_once(self):
        item = _Item()

        def boom():
            yield "a\n"
            raise ValueError("read broke")

        p = mock.Mock()
        p.stdout = boom()
        with mock.patch.object(svc.subprocess, "Popen", return_value=p):
            rc = svc.run_streamed(["x"], item)
        pump_main_loop(20)
        self.assertEqual(rc, -1)
        self.assertEqual(item.statuses, ["failed"])

    def test_exit_without_eof_still_finalizes(self):
        # A host descendant keeps the pipe open: no EOF after the process exits.
        import threading
        never = threading.Event()

        def stuck():
            yield "a\n"
            never.wait()

        p = mock.Mock()
        p.stdout = stuck()
        p.wait.return_value = 0
        with mock.patch.object(svc, "_DRAIN_TIMEOUT_SECONDS", 0.1), \
                mock.patch.object(svc.subprocess, "Popen", return_value=p):
            rc = svc.run_streamed(["x"], item := _Item())
        never.set()
        pump_main_loop(20)
        self.assertEqual(rc, 0)
        self.assertEqual(item.statuses, ["done"])

    def test_finalize_false_leaves_status(self):
        item = _Item()
        with mock.patch.object(svc.subprocess, "Popen", return_value=_proc([], 0)):
            svc.run_streamed(["x"], item, finalize=False)
        pump_main_loop(20)
        self.assertEqual(item.statuses, [])


if __name__ == "__main__":
    unittest.main()
