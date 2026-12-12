import http.client
import urllib.request
import urllib.error
import json

from domain.contract.flathub_api_contract import FlathubApiContract
from domain.entity.user_settings_entity import UserSettingsEntity


class FlathubApi(FlathubApiContract):

    _BASE_URL = "https://flathub.org/api/v2"
    _TIMEOUT = 30
    # URLError/TimeoutError/ConnectionResetError are OSError; IncompleteRead is
    # HTTPException; a malformed JSON body is ValueError.
    _NETWORK_ERRORS = (OSError, http.client.HTTPException, ValueError)

    def get_locale(self)->str:
        return UserSettingsEntity().get_language_code()

    def get_trending_apps(
        self, page: int = 0, per_page: int = 20, locale: str = "en"
    ) -> list:
        url = f"{self._BASE_URL}/collection/trending?page={page}&per_page={per_page}&locale={self.get_locale()}"
        with urllib.request.urlopen(url, timeout=self._TIMEOUT) as response:
            data = json.loads(response.read().decode())
        return [hit["app_id"] for hit in data.get("hits", [])]

    def get_popular_apps(
        self, page: int = 0, per_page: int = 20, locale: str = "en"
    ) -> list:
        url = f"{self._BASE_URL}/collection/popular?page={page}&per_page={per_page}&locale={self.get_locale()}"
        with urllib.request.urlopen(url, timeout=self._TIMEOUT) as response:
            data = json.loads(response.read().decode())
        return [hit["app_id"] for hit in data.get("hits", [])]

    def get_updated_apps(
        self, page: int = 0, per_page: int = 20, locale: str = "en"
    ) -> list:
        url = f"{self._BASE_URL}/collection/recently-updated?page={page}&per_page={per_page}&locale={self.get_locale()}"
        with urllib.request.urlopen(url, timeout=self._TIMEOUT) as response:
            data = json.loads(response.read().decode())
        return [hit["app_id"] for hit in data.get("hits", [])]

    def get_added_apps(
        self, page: int = 0, per_page: int = 50, locale: str = "en"
    ) -> list:
        url = f"{self._BASE_URL}/collection/recently-added?page={page}&per_page={per_page}&locale={self.get_locale()}"
        with urllib.request.urlopen(url, timeout=self._TIMEOUT) as response:
            data = json.loads(response.read().decode())
        return [hit["app_id"] for hit in data.get("hits", [])]

    def get_added_appstreams(
        self, page: int = 0, per_page: int = 50, locale: str = "en"
    ) -> list[object]:
        url = f"{self._BASE_URL}/collection/recently-added?page={page}&per_page={per_page}&locale={self.get_locale()}"
        with urllib.request.urlopen(url, timeout=self._TIMEOUT) as response:
            data = json.loads(response.read().decode())
        return data.get("hits", [])

    def get_all_app_id_list(self)->list[str]:
        url = f"{self._BASE_URL}/appstream"
        with urllib.request.urlopen(url, timeout=self._TIMEOUT) as response:
            data = json.loads(response.read().decode())
        return data

    def search_apps(self, query: str) -> list[object]:
        url = f"{self._BASE_URL}/search"
        payload = json.dumps({"query": query}).encode()
        req = urllib.request.Request(
            url, data=payload, headers={"Content-Type": "application/json"}
        )
        try:
            with urllib.request.urlopen(req, timeout=self._TIMEOUT) as response:
                data = json.loads(response.read().decode())
            return data.get("hits", [])
        except self._NETWORK_ERRORS:
            return []

    def get_appstream_by_id(self, id: str) -> object | None:
        url = f"{self._BASE_URL}/appstream/{id}?locale={self.get_locale()}"
        try:
            with urllib.request.urlopen(url, timeout=self._TIMEOUT) as response:
                return json.loads(response.read().decode())
        except self._NETWORK_ERRORS:
            return None

    def get_summary_by_id(self, id: str) -> object | None:
        url = f"{self._BASE_URL}/summary/{id}?locale={self.get_locale()}"
        try:
            with urllib.request.urlopen(url, timeout=self._TIMEOUT) as response:
                return json.loads(response.read().decode())
        except self._NETWORK_ERRORS:
            return None


    def get_app_id_list_of_the_week(self, date: str) -> list[str]:
        url = f"{self._BASE_URL}/app-picks/apps-of-the-week/{date}"
        app_id_list = []
        with urllib.request.urlopen(url, timeout=self._TIMEOUT) as response:
            data = json.loads(response.read().decode())
            for app_loop in data["apps"]:
                app_id_list.append(app_loop["app_id"])

        return app_id_list
