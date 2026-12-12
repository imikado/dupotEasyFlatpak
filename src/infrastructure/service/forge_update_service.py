from concurrent.futures import ThreadPoolExecutor

from domain.entity.update_available_entity import UpdateAvailableEntity
from infrastructure.api.flatpak_api import FlatpakApi
from infrastructure.api.forge_api import parse_forge_url
from infrastructure.repository.forge_release_cache_repository import (
    ForgeReleaseCacheRepository,
)
from infrastructure.repository.local_apps_repository import LocalAppsRepository


class ForgeUpdateAvailableEntity(UpdateAvailableEntity):
    """Update for an app installed from a GitHub/GitLab/Codeberg release."""

    def __init__(self, app_id: str, name: str, url: str, current_tag: str, release_info: dict):
        super().__init__(app_id, name, release_info["tag_name"])
        self.set_current_version(current_tag or "")
        self.url = url
        self.release_info = release_info


def get_latest_release_cached(url: str) -> dict | None:
    """Latest .flatpak release of a forge project, querying the forge at
    most once per ForgeReleaseCacheRepository.TTL. Blocking."""
    cache = ForgeReleaseCacheRepository()
    hit, release_info = cache.get_fresh(url)
    if hit:
        return release_info

    parsed = parse_forge_url(url)
    if not parsed:
        return None
    forge_api, owner, repo = parsed
    reachable, release_info = forge_api.fetch_latest_release_flatpak_asset(owner, repo)
    if reachable:
        cache.set(url, release_info)
    return release_info


def get_forge_update_list(flatpak_api: FlatpakApi | None = None) -> list[ForgeUpdateAvailableEntity]:
    """Installed release apps whose latest forge tag differs from the
    installed one (and isn't the version the user chose to skip). Blocking."""
    flatpak_api = flatpak_api or FlatpakApi()
    installed_ids = set(flatpak_api.get_installed_app_id_list())

    candidates = [
        local_app
        for local_app in LocalAppsRepository().get_list()
        if local_app.id in installed_ids and local_app.url and parse_forge_url(local_app.url)
    ]
    if not candidates:
        return []

    with ThreadPoolExecutor(max_workers=4) as pool:
        releases = list(pool.map(lambda la: get_latest_release_cached(la.url), candidates))

    updates = []
    for local_app, release_info in zip(candidates, releases):
        if not release_info or not release_info.get("tag_name"):
            continue
        tag = release_info["tag_name"]
        if tag == local_app.version or tag == local_app.skipped_version:
            continue
        if local_app.version in release_info.get("newer_tags", []):
            continue
        updates.append(
            ForgeUpdateAvailableEntity(
                local_app.id, local_app.name or local_app.id, local_app.url,
                local_app.version, release_info,
            )
        )
    return updates
