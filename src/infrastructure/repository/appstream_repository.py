import json

from domain.contract.appstream_repository_contract import AppstreamRepositoryContract
from domain.entity.appstream_long_entity import AppstreamLongEntity
from domain.entity.appstream_short_entity import AppstreamShortEntity
from domain.entity.user_settings_entity import UserSettingsEntity
from infrastructure.api.database_api import DatabaseApi


class AppstreamRepository(AppstreamRepositoryContract):

    def __init__(self):
        super().__init__()
        self._db = DatabaseApi()

    def _get_arch_filter_sql(self) -> str:
        arch = UserSettingsEntity().get_architecture_filter_arch()
        if not arch:
            return ""
        return f" AND (archeList = '[]' OR archeList LIKE '%\"{arch}\"%')"

    def get_all_app_id_list(self)->list[str]:
        rows = self._db.execute(
            f"SELECT id FROM appstream",
        )
        return [ row['id'] for row in rows]

    def delete_by_flatpak_repo_id(self, flatpak_repo_id: str):
        # An app can be listed under several repos, so a repo going away
        # should only drop it from the list — the row itself is only
        # deleted once no repo is left to serve it from.
        rows = self._db.execute(
            "SELECT id, flatpakRepoIdList FROM appstream WHERE flatpakRepoIdList LIKE ?",
            (f'%"{flatpak_repo_id}"%',),
        )
        for row in rows:
            try:
                repo_id_list = json.loads(row["flatpakRepoIdList"] or "[]")
            except (json.JSONDecodeError, TypeError):
                continue
            if not isinstance(repo_id_list, list) or flatpak_repo_id not in repo_id_list:
                continue

            repo_id_list = [r for r in repo_id_list if r != flatpak_repo_id]
            if repo_id_list:
                self._db.execute(
                    "UPDATE appstream SET flatpakRepoIdList = ? WHERE id = ?",
                    (json.dumps(repo_id_list), row["id"]),
                )
            else:
                self._db.execute("DELETE FROM appstream WHERE id = ?", (row["id"],))

    def add_flatpak_repo_id(self, app_id: str, flatpak_repo_id: str):
        # Case-insensitive: the caller matches "already known" ids via
        # .lower() (different repos can report the same app with different
        # casing), so an exact-case lookup here would silently no-op and
        # never record the second repo against the already-stored row.
        rows = self._db.execute(
            "SELECT id, flatpakRepoIdList FROM appstream WHERE id = ? COLLATE NOCASE", (app_id,)
        )
        if not rows:
            return
        stored_id = rows[0]["id"]
        try:
            repo_id_list = json.loads(rows[0]["flatpakRepoIdList"] or "[]")
        except (json.JSONDecodeError, TypeError):
            repo_id_list = []
        if not isinstance(repo_id_list, list):
            repo_id_list = [repo_id_list] if repo_id_list else []
        if flatpak_repo_id in repo_id_list:
            return

        repo_id_list.append(flatpak_repo_id)
        self._db.execute(
            "UPDATE appstream SET flatpakRepoIdList = ? WHERE id = ?",
            (json.dumps(repo_id_list), stored_id),
        )

    def get_by_id(self, id: str) -> AppstreamLongEntity | None:
        rows = self._db.execute(
            f"SELECT {AppstreamLongEntity().get_select_columns()} FROM appstream WHERE id = ?",
            (id,),
        )
        if not rows:
            return None
        row = rows[0]
        return AppstreamLongEntity(row)

    def get_all_app_id_should_update_list(self) -> list[object]:
        rows = self._db.execute(
            f"SELECT id,lastUpdate FROM appstream where  lastUpdate < 100 ",
        )
        return rows

    def get_id_and_lastupdate_list_by_id_list(self, ids: list[str]) -> list[object]:
        placeholders = ",".join("?" * len(ids))

        rows = self._db.execute(
            f"SELECT id,lastUpdate FROM appstream  WHERE id IN ({placeholders})",
            tuple(ids),
        )
        return rows

    def get_bare_app_id_list_by_flatpak_repo_id(self, flatpak_repo_id: str) -> list[str]:
        # "Bare" = inserted via insert_missing_remote_app_id and never
        # enriched since (lastUpdate stays 0) — candidates for a retry.
        rows = self._db.execute(
            "SELECT id FROM appstream WHERE lastUpdate = 0 AND flatpakRepoIdList LIKE ?",
            (f'%"{flatpak_repo_id}"%',),
        )
        return [row["id"] for row in rows]

    def get_list_by_id_list(self, ids: list[str]) -> list[AppstreamShortEntity]:
        placeholders = ",".join("?" * len(ids))
        rows = self._db.execute(
            f"SELECT id, name, icon, summary,metadataObj,flatpakRepoIdList FROM appstream WHERE id IN ({placeholders}){self._get_arch_filter_sql()}",
            tuple(ids),
        )
        return [
            AppstreamShortEntity(
                row["id"],
                row["name"],
                row["icon"],
                row["summary"],
                row["metadataObj"],
                row["flatpakRepoIdList"],
            )
            for row in rows
        ]

    def get_existing_id_list(self, ids: list[str]) -> list[str]:
        # "Already in DB" detection for the sync: deliberately no
        # architecture filter (a row hidden by the filter still exists and
        # would violate the PK on insert) and case-insensitive (callers
        # compare ids with .lower()).
        ids = list(ids)
        if not ids:
            return []
        existing = []
        # Stay under SQLite's bound-variable limit on large id lists.
        chunk_size = 500
        for start in range(0, len(ids), chunk_size):
            chunk = ids[start:start + chunk_size]
            placeholders = ",".join("?" * len(chunk))
            rows = self._db.execute(
                f"SELECT id FROM appstream WHERE id COLLATE NOCASE IN ({placeholders})",
                tuple(chunk),
            )
            existing.extend(row["id"] for row in rows)
        return existing

    def get_list_by_id_list_ordered(self, ids: list[str]) -> list[AppstreamShortEntity]:
        placeholders = ",".join("?" * len(ids))
        rows = self._db.execute(
            f"SELECT id, name, icon, summary,metadataObj,flatpakRepoIdList FROM appstream WHERE id IN ({placeholders}){self._get_arch_filter_sql()} ORDER BY name ASC",
            tuple(ids),
        )
        return [
            AppstreamShortEntity(
                row["id"],
                row["name"],
                row["icon"],
                row["summary"],
                row["metadataObj"],
                row["flatpakRepoIdList"],
            )
            for row in rows
        ]

    def get_list_by_category_id(self, category_id: str) -> list[AppstreamShortEntity]:
        rows = self._db.execute(
            f"SELECT id, name, icon, summary, flatpakRepoIdList FROM appstream WHERE categoryIdList like ?{self._get_arch_filter_sql()}",
            (f"%{category_id}%",),
        )
        return [
            AppstreamShortEntity(row["id"], row["name"], row["icon"], row["summary"], flatpak_repo_id_list=row["flatpakRepoIdList"])
            for row in rows
        ]

    def get_list_by_category_id_and_search(
        self, category_id: str, search: str
    ) -> list[AppstreamShortEntity]:
        rows = self._db.execute(
            f"""SELECT id, name, icon, summary, flatpakRepoIdList,
                CASE WHEN name LIKE ? THEN 1 ELSE 2 END AS priority
                FROM appstream
                WHERE categoryIdList LIKE ?
                AND (name LIKE ? OR summary LIKE ?)
                {self._get_arch_filter_sql()}
                ORDER BY priority""",
            (f"%{search}%", f"%{category_id}%", f"%{search}%", f"%{search}%"),
        )
        return [
            AppstreamShortEntity(row["id"], row["name"], row["icon"], row["summary"], flatpak_repo_id_list=row["flatpakRepoIdList"])
            for row in rows
        ]

    def get_list_by_seach(self, search: str) -> list[AppstreamShortEntity]:
        rows = self._db.execute(
            f"""SELECT id, name, icon, summary, flatpakRepoIdList,
                CASE WHEN name LIKE ? THEN 1 ELSE 2 END AS priority
                FROM appstream
                WHERE (name LIKE ? OR summary LIKE ?)
                {self._get_arch_filter_sql()}
                ORDER BY priority""",
            (f"%{search}%", f"%{search}%", f"%{search}%"),
        )
        return [
            AppstreamShortEntity(row["id"], row["name"], row["icon"], row["summary"], flatpak_repo_id_list=row["flatpakRepoIdList"])
            for row in rows
        ]

    def get_summary_list_by_category_id(
        self, category_id: str
    ) -> list[AppstreamShortEntity]:
        rows = self._db.execute(
            f"SELECT id, name, icon, summary, flatpakRepoIdList FROM appstream WHERE categoryIdList like ?{self._get_arch_filter_sql()} LIMIT 10",
            (f"%{category_id}%",),
        )
        return [
            AppstreamShortEntity(row["id"], row["name"], row["icon"], row["summary"], flatpak_repo_id_list=row["flatpakRepoIdList"])
            for row in rows
        ]

    def insert_missing_app_id(self, app_id: str, flatpak_repo_id: str = "flathub"):
        self._db.execute(
            """
                INSERT INTO appstream
                (
                id,
                lastUpdate,
                flatpakRepoIdList
                 ) values (?,?,?) """,
            (
                app_id,
                0,
                json.dumps([flatpak_repo_id]),
            ),
        )

    def insert_missing_remote_app_id(self, app_id: str, name:str, flatpak_repo_id: str = "flathub"):
            self._db.execute(
                """
                    INSERT INTO appstream
                    (
                    id,
                    name,
                    lastUpdate,
                    flatpakRepoIdList,
                    categoryIdList,
                    metadataObj,
                    urlObj,
                    icon,
                    releaseObjList,
                    summary,
                    description
                     ) values (?,?,?,?,?,?,?,?,?,?,?) """,
                (
                    app_id,
                    name,
                    0,
                    json.dumps([flatpak_repo_id]),
                    '[]',
                    '{}',
                    json.dumps({"homepage":flatpak_repo_id}),
                    '',
                    '[]',
                    'From '+flatpak_repo_id,
                    '<p>From '+flatpak_repo_id+'</p>',
                ),
            )

    def insert_from_raw_object(self, raw_obj: object,flatpak_repo_id: str = "flathub"):

        id = raw_obj["app_id"]
        name = raw_obj["name"]
        summary = raw_obj["summary"]
        project_license = raw_obj["project_license"]
        icon = raw_obj["icon"]
        category_id_list = [raw_obj["main_categories"]]
        developer_name = raw_obj["developer_name"]

        metadata_obj = {"verification_verified": raw_obj["verification_verified"]}

        self._db.execute(
            """
                INSERT INTO appstream 
                (
                id,
                name,
                summary,
                icon,
                projectLicense,
                categoryIdList,
                description,
                metadataObj,
                releaseObjList,
                lastUpdate,
                developer_name,
                screenshotList,
                lastReleaseTimestamp,
                flatpakRepoIdList) values (?,?,?,?,?,?,?,?,?,?,?,?,?,?) """,
            (
                id,
                name,
                summary,
                icon,
                project_license,
                json.dumps(category_id_list),
                "",
                json.dumps(metadata_obj),
                "[]",
                0,
                developer_name,
                "[]",
                0,
                json.dumps([flatpak_repo_id])
            ),
        )

    def update_from_raw_object_with_id(self, id: str, raw_obj: object):
        import time

        name = raw_obj.get("name", "")
        summary = raw_obj.get("summary", "")
        description = raw_obj.get("description", "")
        project_license = raw_obj.get("project_license", "")
        developer_name = raw_obj.get("developer_name", "")
        icon = raw_obj.get("icon", "")

        categories = raw_obj.get("main_categories", raw_obj.get("categories", []))
        if isinstance(categories, str):
            categories = [categories]

        # /appstream/{id} carries neither sizes nor arches (they come from
        # /summary): when absent, keep what is already stored instead of
        # overwriting with zeros / an empty list.
        has_sizes = "download_size" in raw_obj or "installed_size" in raw_obj
        has_arches = "arches" in raw_obj

        summary_obj={}
        summary_obj['download_size']=raw_obj.get('download_size',0)
        summary_obj['installed_size']=raw_obj.get('installed_size',0)

        arche_list=raw_obj.get('arches',[])

        metadata_obj = {}
        raw_metadata = raw_obj.get("metadata", {}) or {}
        if raw_metadata.get("flathub::verification::verified"):
            metadata_obj["flathub_verified"] = True
            label = (
                raw_metadata.get("flathub::verification::website")
                or raw_metadata.get("flathub::verification::login_name")
                or ""
            )
            metadata_obj["flathub_verified_label"] = label
        for key in ["download_size", "installed_size"]:
            if key in raw_obj:
                metadata_obj[key] = raw_obj[key]

        branding = {}

        if "branding" in raw_obj:
            raw_branding_list = raw_obj.get("branding")

            if isinstance(raw_branding_list, list):

                for raw_branding_loop in raw_branding_list:
                    if not "scheme_preference" in raw_branding_loop:
                        continue
                    elif raw_branding_loop["scheme_preference"] == "light":
                        branding["light"] = raw_branding_loop["value"]
                    else:
                        branding["dark"] = raw_branding_loop["value"]

        metadata_obj["branding"] = branding

        screenshots = []
        raw_screenshot_list = raw_obj.get("screenshots")
        if isinstance(raw_screenshot_list, list):
            for raw_screenshot in raw_screenshot_list:
                if "sizes" in raw_screenshot:
                    screenshot = {}
                    for raw_size in raw_screenshot["sizes"]:
                        if int(raw_size["width"]) < 600:
                            screenshot["preview"] = raw_size["src"]
                        if int(raw_size["width"]) > 700:
                            screenshot["large"] = raw_size["src"]
                    if "preview" in screenshot and "large" in screenshot:
                        screenshots.append(screenshot)

        releases = raw_obj.get("releases", [])
        last_update = int(time.time())

        url_obj = raw_obj.get("urls", {}) or {}

        self._db.execute(
            """UPDATE appstream SET
                name = ?,
                summary = ?,
                description = ?,
                projectLicense = ?,
                developer_name = ?,
                icon = ?,
                categoryIdList = ?,
                metadataObj = ?,
                urlObj = ?,
                screenshotList = ?,
                releaseObjList = ?,
                lastUpdate = ?,
                summaryObj=COALESCE(?, summaryObj),
                archeList=COALESCE(?, archeList)
            WHERE id = ?""",
            (
                name,
                summary,
                description,
                project_license,
                developer_name,
                icon,
                json.dumps(categories),
                json.dumps(metadata_obj),
                json.dumps(url_obj),
                json.dumps(screenshots),
                json.dumps(releases),
                last_update,
                json.dumps(summary_obj) if has_sizes else None,
                json.dumps(arche_list) if has_arches else None,
                id,
            ),
        )

    def update_name_summary_by_id(self, id: str, name: str, summary: str):
        self._db.execute(
            "UPDATE appstream SET name = ?, summary = ? WHERE id = ?",
            (name, summary, id),
        )

    def reset_updated_for_all(self):
        self._db.execute(
            """UPDATE appstream SET
                lastUpdate = 0
            """)

    def get_all_icon_list(self) -> list[object]:
        return self._db.execute("SELECT id, icon FROM appstream")

    def get_id_and_repo_list(self) -> list[dict]:
        rows = self._db.execute("SELECT id, flatpakRepoIdList FROM appstream")
        result = []
        for row in rows:
            try:
                repos = json.loads(row["flatpakRepoIdList"] or "[]")
            except ValueError:
                repos = []
            result.append({"id": row["id"], "repos": repos})
        return result

    def delete_by_id(self, app_id: str):
        self._db.execute("DELETE FROM appstream WHERE id = ?", (app_id,))
        self._db.execute("DELETE FROM category_appstream WHERE appstream_id = ?", (app_id,))
