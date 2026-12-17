import threading

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Gtk, Adw, GLib, Gio

from domain.entity.appstream_short_entity import AppstreamShortEntity
from domain.entity.local_app_entity import LocalAppEntity
from infrastructure.api.flatpak_api import FlatpakApi
from infrastructure.repository.appstream_repository import AppstreamRepository
from infrastructure.repository.local_apps_repository import LocalAppsRepository
from infrastructure.ui.appstream.forge_flatpak_dialog import (
    open_forge_flatpak_install_flow,
)
from infrastructure.ui.shared.icons_shared import IconsShared
from infrastructure.ui.shared.installed_list_shared import InstalledListShared


class InstalledPage(Gtk.Box):

    def __init__(
        self,
        appstream_repository: AppstreamRepository,
        push_fn,
        on_import=None,
        on_export=None,
        on_open_flatpak=None,
    ):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self._appstream_repository = appstream_repository
        self._push_fn = push_fn
        self._flatpak_api = FlatpakApi()
        self._on_open_flatpak = on_open_flatpak
        # Bumped on every refresh: a slower earlier load must not append
        # its cards on top of a newer one (two installs finishing together).
        self._generation = 0

        self.append(self._build_toolbar(on_import, on_export))

        self._stack = Gtk.Stack()
        self._stack.set_vexpand(True)
        self._stack.set_hexpand(True)

        spinner = Gtk.Spinner()
        spinner.set_spinning(True)
        spinner.set_halign(Gtk.Align.CENTER)
        spinner.set_valign(Gtk.Align.CENTER)
        self._stack.add_named(spinner, "loading")

        empty_label = Gtk.Label(label=_("No installed applications found"))
        empty_label.add_css_class("dim-label")
        self._stack.add_named(empty_label, "empty")

        self._grid = InstalledListShared()
        scroll = Gtk.ScrolledWindow()
        scroll.set_vexpand(True)
        scroll.set_hexpand(True)
        scroll.set_child(self._grid.get_widget())
        self._stack.add_named(scroll, "list")

        self.append(self._stack)
        self._stack.set_visible_child_name("loading")

        threading.Thread(target=self._load, args=(self._generation,), daemon=True).start()

    def _build_toolbar(self, on_import, on_export) -> Gtk.Box:
        toolbar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        toolbar.set_margin_top(12)
        toolbar.set_margin_bottom(4)
        toolbar.set_margin_start(24)
        toolbar.set_margin_end(24)
        toolbar.set_halign(Gtk.Align.END)

        import_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        import_box.append(IconsShared().get_icon_by_name(IconsShared.ICON_IMPORT))
        import_box.append(Gtk.Label(label=_("Import")))
        import_btn = Gtk.Button()
        import_btn.set_child(import_box)
        import_btn.set_tooltip_text(_("Import"))
        if on_import:
            import_btn.connect("clicked", lambda _: on_import(None, None))
        toolbar.append(import_btn)

        export_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        export_box.append(IconsShared().get_icon_by_name(IconsShared.ICON_EXPORT))
        export_box.append(Gtk.Label(label=_("Export")))
        export_btn = Gtk.Button()
        export_btn.set_child(export_box)
        export_btn.set_tooltip_text(_("Export"))
        if on_export:
            export_btn.connect("clicked", lambda _: on_export(None, None))
        toolbar.append(export_btn)

        flatpak_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        flatpak_box.append(IconsShared().get_icon_by_name(IconsShared.ICON_PACKAGE))
        flatpak_box.append(Gtk.Label(label=_("Install local Flatpak")))
        flatpak_btn = Gtk.Button()
        flatpak_btn.set_child(flatpak_box)
        flatpak_btn.set_tooltip_text(_("Install local Flatpak"))
        flatpak_btn.connect("clicked", self._on_open_flatpak_clicked)
        toolbar.append(flatpak_btn)

        forge_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        forge_box.append(IconsShared().get_icon_by_name(IconsShared.ICON_GITHUB))
        forge_box.append(Gtk.Label(label=_("Install from release")))
        forge_btn = Gtk.Button()
        forge_btn.set_child(forge_box)
        forge_btn.set_tooltip_text(
            _("Install a Flatpak from a GitHub, GitLab or Codeberg release")
        )
        forge_btn.connect("clicked", self._on_install_forge_flatpak_clicked)
        toolbar.append(forge_btn)

        return toolbar

    def _on_install_forge_flatpak_clicked(self, _btn):
        if self._on_open_flatpak:
            open_forge_flatpak_install_flow(self, self._on_open_flatpak)

    def _on_open_flatpak_clicked(self, _btn):
        file_dialog = Gtk.FileDialog.new()
        file_dialog.set_title(_("Install local Flatpak"))
        filter_flatpak = Gtk.FileFilter()
        filter_flatpak.set_name(_("Flatpak files"))
        filter_flatpak.add_pattern("*.flatpak")
        filters = Gio.ListStore.new(Gtk.FileFilter)
        filters.append(filter_flatpak)
        file_dialog.set_filters(filters)
        file_dialog.open(self.get_root(), None, self._on_flatpak_file_chosen)

    def _on_flatpak_file_chosen(self, file_dialog, result):
        try:
            file = file_dialog.open_finish(result)
        except GLib.Error:
            return
        if self._on_open_flatpak:
            self._on_open_flatpak(file.get_path())

    def refresh(self):
        self._grid.clear()
        self._stack.set_visible_child_name("loading")
        self._generation += 1
        threading.Thread(target=self._load, args=(self._generation,), daemon=True).start()

    def _load(self, generation: int):
        ids = self._flatpak_api.get_installed_app_id_list()
        # Runtimes are only listed when they're an installed app's extension
        # (plugins named "<app_id>.<…>", e.g. org.openrgb.OpenRGB.Plugin.Effects)
        # or when we installed them ourselves from a forge release or a
        # .flatpak file — never the platforms/SDKs/GL drivers.
        local_ids = {local_app.id.lower() for local_app in LocalAppsRepository().get_list()}
        app_prefixes = tuple(f"{app_id}." for app_id in ids)
        self._runtime_info_by_id = {
            runtime["id"]: runtime
            for runtime in self._flatpak_api.get_installed_runtime_list()
            if runtime["id"].lower() in local_ids
            or (
                runtime["id"].startswith(app_prefixes)
                and not runtime["id"].endswith((".Locale", ".Debug", ".Sources"))
            )
        }
        ids += list(self._runtime_info_by_id)
        GLib.idle_add(self._apply, ids, generation)

    def _apply(self, ids: list, generation: int):
        if generation != self._generation:
            return GLib.SOURCE_REMOVE
        if not ids:
            self._stack.set_visible_child_name("empty")
            return

        apps = self._appstream_repository.get_list_by_id_list_ordered(ids)

        # Apps installed from a local .flatpak file or a GitHub release have
        # no row in the Flathub appstream DB — show them anyway, using what
        # we tracked in LocalAppsRepository at install time.
        known_ids = {a.id.lower() for a in apps}
        missing_ids = [i for i in ids if i.lower() not in known_ids]
        if missing_ids:
            apps = apps + self._build_local_only_apps(missing_ids)

        if not apps:
            self._stack.set_visible_child_name("empty")
            return

        for app in apps:
            self._grid.append(app, self._on_app_clicked)

        self._stack.set_visible_child_name("list")
        return GLib.SOURCE_REMOVE

    def _build_local_only_apps(self, missing_ids: list) -> list[AppstreamShortEntity]:
        local_apps_by_id = {
            local_app.id.lower(): local_app
            for local_app in LocalAppsRepository().get_list()
        }
        result = []
        for missing_id in missing_ids:
            local_app = local_apps_by_id.get(missing_id.lower())
            if not local_app:
                runtime = self._runtime_info_by_id.get(missing_id)
                if runtime:
                    entity = AppstreamShortEntity(
                        missing_id,
                        runtime["name"] or missing_id,
                        "",
                        self._get_extension_summary(runtime),
                    )
                    entity.is_local_only = True
                    result.append(entity)
                continue
            summary = local_app.url or _("Installed from a local .flatpak file")
            if local_app.version:
                summary = f"{summary} · {local_app.version}"
            entity = AppstreamShortEntity(missing_id, local_app.name, "", summary)
            entity.is_local_only = True
            result.append(entity)
        return result

    @staticmethod
    def _get_extension_summary(runtime: dict) -> str:
        parts = [_("Extension"), runtime["origin"]]
        if runtime["version"]:
            parts.append(runtime["version"])
        return " · ".join(p for p in parts if p)

    def _on_app_clicked(self, _button, app_id: str):
        from infrastructure.ui.appstream_page import AppstreamPage
        from infrastructure.ui.appstream.local_app_detail_page import (
            LocalAppDetailPage,
        )

        app = self._appstream_repository.get_by_id(app_id)
        if app:
            self._push_fn(AppstreamPage(app))
            return

        runtime = getattr(self, "_runtime_info_by_id", {}).get(app_id)
        local_app = LocalAppsRepository().get_by_id(app_id)
        origin = None
        if not local_app and runtime:
            # Extension from a regular remote (e.g. Flathub) — not tracked
            # by us, so show what flatpak itself reports.
            local_app = LocalAppEntity({
                LocalAppEntity.FIELD_ID: app_id,
                LocalAppEntity.FIELD_NAME: runtime["name"] or app_id,
                LocalAppEntity.FIELD_URL: "",
                LocalAppEntity.FIELD_VERSION: runtime["version"],
            })
            origin = runtime["origin"]
        if local_app:
            self._push_fn(
                LocalAppDetailPage(
                    app_id,
                    local_app,
                    self.refresh,
                    self._on_open_flatpak,
                    is_runtime=runtime is not None,
                    origin=origin,
                )
            )
