import re

from domain.entity.export_entity import ExportEntity

# Import files are user-supplied: app_id and scope end up in flatpak argv,
# so only accept strict reverse-DNS ids (no leading '-', no separators or
# option-like strings) and the two known scopes.
_APP_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*(\.[A-Za-z0-9][A-Za-z0-9_-]*)+$")
_VALID_INSTALLATION_SCOPES = {"user", "system"}


class ImportEntity:

    app_id: str
    name: str
    summary: str
    icon: str

    installation_scope: str
    overrides_filesystem_list: list[str]
    source_url: str
    found_in_catalog: bool

    def __init__(self, raw_obj: object):
        app_id = raw_obj[ExportEntity.FIELD_APP_ID]
        if not isinstance(app_id, str) or len(app_id) > 255 or not _APP_ID_RE.match(app_id):
            raise ValueError(f"invalid app_id: {app_id!r}")

        installation_scope = raw_obj[ExportEntity.FIELD_INSTALL_SCOPE]
        if (
            not isinstance(installation_scope, str)
            or installation_scope not in _VALID_INSTALLATION_SCOPES
        ):
            raise ValueError(f"invalid installation_scope: {installation_scope!r}")

        overrides_filesystem_list = raw_obj.get(
            ExportEntity.FIELD_OVERRIDE_FILESYSTEM, []
        )
        if not isinstance(overrides_filesystem_list, list) or any(
            not isinstance(override, str) or override.startswith("-")
            for override in overrides_filesystem_list
        ):
            raise ValueError("invalid override_filesystem_list")

        self.app_id = app_id
        self.installation_scope = installation_scope
        self.overrides_filesystem_list = overrides_filesystem_list
        # Set only for apps with no repo of ours (installed from a GitHub/GitLab/Codeberg
        # release) — reinstalled from there instead of a plain repo install.
        self.source_url = raw_obj.get(ExportEntity.FIELD_SOURCE_URL, "")
        # Set by ImportUc.get_appstream_list() when a matching row exists
        # in our appstream DB — i.e. it has a repo it can actually be
        # installed from.
        self.found_in_catalog = False

    def is_from_forge(self) -> bool:
        return bool(self.source_url)

    def is_importable(self) -> bool:
        # No repo of ours and no forge source either — a plain
        # "flatpak install flathub <app_id>" would just fail for this one
        # (e.g. an older export, or a hand-edited import file).
        return self.found_in_catalog or self.is_from_forge()

    def has_recipe_override_filesystem(self) -> bool:
        if len(self.overrides_filesystem_list) > 0:
            return True
        return False

    def get_recipe_overide_filesystem_list(self) -> list[str]:
        return self.overrides_filesystem_list
