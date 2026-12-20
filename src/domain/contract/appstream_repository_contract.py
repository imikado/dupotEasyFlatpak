from abc import ABC, abstractmethod

from domain.entity.appstream_short_entity import AppstreamShortEntity


class AppstreamRepositoryContract(ABC):

    @abstractmethod
    def get_by_id(self, id: str) -> AppstreamShortEntity | None:
        pass

    @abstractmethod
    def get_all_app_id_should_update_list(self) -> list[object]:
        pass

    @abstractmethod
    def get_id_and_lastupdate_list_by_id_list(self, ids: list[str]) -> list[object]:
        pass

    @abstractmethod
    def get_bare_app_id_list_by_flatpak_repo_id(self, flatpak_repo_id: str) -> list[str]:
        pass

    @abstractmethod
    def get_list_by_id_list(self, ids: list[str]) -> list[AppstreamShortEntity]:
        pass

    @abstractmethod
    def get_existing_id_list(self, ids: list[str]) -> list[str]:
        pass

    @abstractmethod
    def get_list_by_id_list_ordered(self, ids: list[str]) -> list[AppstreamShortEntity]:
        pass

    @abstractmethod
    def get_list_by_category_id(self, category_id: str) -> list[AppstreamShortEntity]:
        pass

    @abstractmethod
    def get_list_by_category_id_and_search(
        self, category_id: str, search: str
    ) -> list[AppstreamShortEntity]:
        pass

    @abstractmethod
    def get_list_by_seach(self, search: str) -> list[AppstreamShortEntity]:
        pass

    @abstractmethod
    def get_summary_list_by_category_id(
        self, category_id: str
    ) -> list[AppstreamShortEntity]:
        pass

    @abstractmethod
    def insert_missing_app_id(self, app_id: str, flatpak_repo_id: str = "flathub"):
        pass

    @abstractmethod
    def insert_missing_remote_app_id(self, app_id: str, name:str, flatpak_repo_id: str = "flathub"):
        pass


    @abstractmethod
    def insert_from_raw_object(self, raw_obj: object):
        pass

    @abstractmethod
    def update_from_raw_object_with_id(self, id: str, raw_obj: object):
        pass

    @abstractmethod
    def update_name_summary_by_id(self, id: str, name: str, summary: str):
        pass

    @abstractmethod
    def get_all_app_id_list(self)->list[str]:
        pass

    @abstractmethod
    def delete_by_flatpak_repo_id(self, flatpak_repo_id: str):
        pass

    @abstractmethod
    def add_flatpak_repo_id(self, app_id: str, flatpak_repo_id: str):
        pass
