"""Shared test setup: every test runs against a throwaway copy of the shipped DB.

Run from the repo root:
    python3 -m unittest discover -s tests -t . -v
or:
    make test
"""
import atexit
import builtins
import os
import shutil
import sys
import tempfile

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC_DIR = os.path.join(REPO_ROOT, "src")
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

# main.py normally installs gettext's _() into builtins; tests run without it.
builtins.__dict__.setdefault("_", lambda s: s)

from domain.conf.path_conf import PathConf  # noqa: E402

_data_dir = None


def setup_test_data() -> str:
    """Point PathConf at a temp copy of the shipped asset DB (once per process).

    DatabaseApi is a singleton holding one connection, so all test modules
    must share the same data dir — and it must never be the real user data.
    """
    global _data_dir
    if _data_dir is None:
        _data_dir = tempfile.mkdtemp(prefix="efp-unittest-")
        PathConf().set_data_path(_data_dir)
        os.makedirs(PathConf().get_data_path(), exist_ok=True)
        shutil.copy2(
            PathConf().get_asset_database_path(), PathConf().get_database_path()
        )
        atexit.register(shutil.rmtree, _data_dir, ignore_errors=True)
    return _data_dir


def pump_main_loop(ms: int = 200):
    """Run the GLib main loop briefly so pending idle_add callbacks dispatch."""
    from gi.repository import GLib

    loop = GLib.MainLoop()
    GLib.timeout_add(ms, loop.quit)
    loop.run()