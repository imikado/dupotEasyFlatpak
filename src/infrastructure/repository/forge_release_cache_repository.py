import json
import os
import threading
import time

from domain.conf.path_conf import PathConf


class ForgeReleaseCacheRepository:
    """Latest .flatpak release per forge project (GitHub/GitLab/Codeberg…),
    kept TTL seconds so each project is queried at most once a day —
    forge APIs are rate-limited (GitHub: 60 req/h unauthenticated)."""

    TTL = 24 * 60 * 60

    _lock = threading.Lock()

    def __init__(self):
        self._path = PathConf().get_forge_release_cache_path()

    @staticmethod
    def _key(url: str) -> str:
        return (url or "").strip().lower().rstrip("/")

    def _read(self) -> dict:
        try:
            with open(self._path, "r") as f:
                data = json.load(f)
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _write(self, data: dict):
        tmp_path = self._path + ".tmp"
        with open(tmp_path, "w") as f:
            json.dump(data, f, indent=2)
        os.replace(tmp_path, self._path)

    def get_fresh(self, url: str) -> tuple[bool, dict | None]:
        """(hit, release_info). release_info may be None on a hit: the
        project was reached but publishes no .flatpak release."""
        with self._lock:
            entry = self._read().get(self._key(url))
        if not isinstance(entry, dict):
            return False, None
        if not 0 <= time.time() - entry.get("checked_at", 0) < self.TTL:
            return False, None
        return True, entry.get("release")

    def set(self, url: str, release_info: dict | None):
        with self._lock:
            data = self._read()
            data[self._key(url)] = {"checked_at": time.time(), "release": release_info}
            self._write(data)

    def reset(self):
        with self._lock:
            if os.path.exists(self._path):
                os.remove(self._path)
