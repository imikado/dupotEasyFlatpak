import os
import threading

from domain.UseCase.build_update_plan import (
    build_update_plan,
    should_unpin_after_update,
)
from domain.UseCase.get_update_list_uc import GetUpdateListUc
from domain.entity.pinned_app_entity import PinnedAppEntity
import gi
from infrastructure.repository.pinned_apps_repository import PinnedAppsRepository

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Gtk, Adw, GLib

from domain.conf.path_conf import PathConf
from domain.entity.update_available_entity import UpdateAvailableEntity
from infrastructure.api.flatpak_api import FlatpakApi
from infrastructure.service.install_queue_service import InstallQueueService
from infrastructure.service.streamed_command_service import run_streamed
from infrastructure.service.forge_install_service import install_latest_forge_flatpak
from infrastructure.service.forge_update_service import (
    ForgeUpdateAvailableEntity,
    get_forge_update_list,
)
from infrastructure.repository.local_apps_repository import LocalAppsRepository
from infrastructure.ui.shared.icons_shared import IconsShared


def _version_subtitle(item) -> str:
    """Subtitle of an update row: "old → new", or "x (rebuild)" when the
    version is unchanged (remote-ls --updates compares commits, not versions)."""
    if item.has_current_version():
        if item.current_version == item.version:
            return _("{version} (rebuild)").format(version=item.version)
        return item.current_version + " → " + item.version
    return item.version


class UpdatesPage(Gtk.Box):

    def __init__(self, on_loaded=None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self._flatpak_api = FlatpakApi()
        self._get_update_list_uc = GetUpdateListUc(self._flatpak_api)
        self._on_loaded = on_loaded
        self._checkboxes = []  # list of (UpdateAvailableEntity, Gtk.CheckButton)
        self._rows = []  # list of (Adw.ActionRow, Adw.PreferencesGroup)
        self._load_generation = 0

        self._stack = Gtk.Stack()
        self._stack.set_vexpand(True)
        self._stack.set_hexpand(True)

        spinner = Gtk.Spinner()
        spinner.set_spinning(True)
        spinner.set_halign(Gtk.Align.CENTER)
        spinner.set_valign(Gtk.Align.CENTER)
        self._stack.add_named(spinner, "loading")

        empty_label = Gtk.Label(label=_("No updates available"))
        empty_label.add_css_class("dim-label")
        self._stack.add_named(empty_label, "empty")

        self._group_with_version = Adw.PreferencesGroup()
        self._group_with_version.set_title(_("Applications"))

        self._group_without_version = Adw.PreferencesGroup()
        self._group_without_version.set_title(_("Runtimes"))

        self._group_forge = Adw.PreferencesGroup()
        self._group_forge.set_title(_("Releases (GitHub, GitLab, Codeberg)"))
        self._group_forge.set_description(
            _("Applications installed from a project release — checked once a day")
        )
        self._groups = (
            self._group_with_version,
            self._group_forge,
            self._group_without_version,
        )

        groups_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=24)
        groups_box.set_margin_top(12)
        groups_box.set_margin_bottom(12)
        groups_box.set_margin_start(12)
        groups_box.set_margin_end(12)
        for group in self._groups:
            groups_box.append(group)

        clamp = Adw.Clamp()
        clamp.set_maximum_size(700)
        clamp.set_child(groups_box)

        list_scroll = Gtk.ScrolledWindow()
        list_scroll.set_vexpand(True)
        list_scroll.set_hexpand(True)
        list_scroll.set_child(clamp)
        self._stack.add_named(list_scroll, "list")

        self.append(self._stack)

        # --- Action bar (shown when at least one item is selected) ---
        self._action_bar = Gtk.ActionBar()
        self._bulk_updating = False

        self._select_all_btn = Gtk.Button(label=_("Select all"))
        self._select_all_btn.connect("clicked", self._on_select_all_clicked)
        self._action_bar.pack_start(self._select_all_btn)

        self._update_all_btn = Gtk.Button(label=_("Update all"))
        self._update_all_btn.add_css_class("suggested-action")
        self._update_all_btn.connect("clicked", self._on_update_all_clicked)
        self._action_bar.pack_end(self._update_all_btn)

        self._update_btn = Gtk.Button()
        self._update_btn.add_css_class("suggested-action")
        self._update_btn.connect("clicked", self._on_update_clicked)
        self._action_bar.pack_end(self._update_btn)
        self._action_bar.set_revealed(False)
        self.append(self._action_bar)

        self._stack.set_visible_child_name("loading")
        self._load_generation += 1
        threading.Thread(target=self._load, args=(self._load_generation,), daemon=True).start()

    def _load(self, generation: int):
        items = self._get_update_list_uc.get_list()
        flatpak_ids = {item.app_id for item in items}
        try:
            forge_items = get_forge_update_list(self._flatpak_api)
        except Exception as e:
            print(f"Forge update check failed: {e}")
            forge_items = []
        # A bundle may embed its repo URL and be updated by flatpak itself.
        items += [item for item in forge_items if item.app_id not in flatpak_ids]
        self._pinned_app_id_list:list[str]=PinnedAppsRepository().get_app_id_list()
        GLib.idle_add(self._apply, items, generation)

    def is_pinned(self,app_id)->bool:
        return app_id in self._pinned_app_id_list

    def _apply(self, items: list[UpdateAvailableEntity], generation: int):
        if generation != self._load_generation:
            return GLib.SOURCE_REMOVE
        if not items:
            self._stack.set_visible_child_name("empty")
            if self._on_loaded:
                self._on_loaded(0)
            return GLib.SOURCE_REMOVE

        path_conf = PathConf()
        no_image = path_conf.get_asset_path() + "/images/no-image.png"

        for item in items:
            icon_path = path_conf.get_icons_path() + f"/{item.app_id.lower()}.png"
            icon = Gtk.Image.new_from_file(
                icon_path if os.path.exists(icon_path) else no_image
            )
            icon.set_pixel_size(48)
            icon.set_valign(Gtk.Align.CENTER)

            check = Gtk.CheckButton()
            check.set_valign(Gtk.Align.CENTER)
            if not self.is_pinned(item.app_id):
                check.set_active(True)
            check.connect("toggled", self._on_check_toggled)

            row = Adw.ActionRow()
            row.set_title(item.name)
            row.set_subtitle(_version_subtitle(item))
            row.add_prefix(icon)

            if isinstance(item, ForgeUpdateAvailableEntity):
                group = self._group_forge
                skip_btn = Gtk.Button(label=_("Skip this version"))
                skip_btn.add_css_class("flat")
                skip_btn.set_valign(Gtk.Align.CENTER)
                skip_btn.set_tooltip_text(
                    _("Hide {version} until a newer release is published").format(
                        version=item.version
                    )
                )
                skip_btn.connect("clicked", self._on_skip_version_clicked, item)
                row.add_suffix(skip_btn)
            elif item.has_version():
                group = self._group_with_version
            else:
                group = self._group_without_version

            row.add_suffix(check)
            row.set_activatable_widget(check)

            self._checkboxes.append((item, check))
            group.add(row)
            self._rows.append((row, group))

        self._refresh_groups_visibility()

        self._stack.set_visible_child_name("list")
        # Pinned rows start unchecked: count only the ticked ones.
        self._refresh_action_bar()
        if self._on_loaded:
            self._on_loaded(len(items))
        return GLib.SOURCE_REMOVE

    def _refresh_groups_visibility(self):
        used = {group for _row, group in self._rows}
        for group in self._groups:
            group.set_visible(group in used)

    def _on_skip_version_clicked(self, _btn, item: ForgeUpdateAvailableEntity):
        LocalAppsRepository().set_skipped_version(item.app_id, item.version)
        self._remove_items(lambda it: it is item)

    def _remove_items(self, should_remove):
        kept_checkboxes = []
        kept_rows = []
        for (item, check), (row, group) in zip(self._checkboxes, self._rows):
            if should_remove(item):
                group.remove(row)
            else:
                kept_checkboxes.append((item, check))
                kept_rows.append((row, group))

        self._checkboxes = kept_checkboxes
        self._rows = kept_rows

        if not self._checkboxes:
            self._action_bar.set_revealed(False)
            self._stack.set_visible_child_name("empty")
            if self._on_loaded:
                self._on_loaded(0)
        else:
            self._refresh_groups_visibility()
            self._refresh_action_bar()
            if self._on_loaded:
                self._on_loaded(len(self._checkboxes))

    def _on_select_all_clicked(self, _btn):
        all_selected = all(check.get_active() for _item, check in self._checkboxes)
        self._bulk_updating = True
        for _item, check in self._checkboxes:
            check.set_active(not all_selected)
        self._bulk_updating = False
        self._refresh_action_bar()

    def _refresh_action_bar(self):
        selected = [item for item, check in self._checkboxes if check.get_active()]
        count = len(selected)
        all_selected = count == len(self._checkboxes)
        self._action_bar.set_revealed(True)
        self._update_btn.set_label(_("Update ({n})").format(n=count))
        self._select_all_btn.set_label(
            _("Deselect all") if all_selected else _("Select all")
        )

    def _on_check_toggled(self, _check):
        if self._bulk_updating:
            return
        self._refresh_action_bar()

    def _on_update_all_clicked(self, _btn):
        dialog = Adw.AlertDialog.new(_("Update all applications?"))
        dialog.add_response("cancel", _("Cancel"))
        dialog.add_response("confirm", _("Update all"))
        dialog.set_response_appearance("confirm", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response("confirm")
        dialog.set_close_response("cancel")
        dialog.connect("response", self._on_confirm_update_all_response)
        dialog.present(self.get_root())

    def _on_confirm_update_all_response(self, _dialog, response):
        if response != "confirm":
            return

        plan = build_update_plan(
            [item for item, _check in self._checkboxes],
            getattr(self, "_pinned_app_id_list", []),
        )

        if not plan.global_update:
            # `flatpak update` ignores our pins and would undo the downgrade
            # of pinned apps: update the non-pinned items one by one instead.
            if plan.items:
                self._on_confirm_response(None, "confirm", plan.items)
            return

        queue_service = InstallQueueService()
        flatpak_api = self._flatpak_api
        forge_items = [
            item for item in plan.items if isinstance(item, ForgeUpdateAvailableEntity)
        ]
        pending = {"count": 2 + len(forge_items)}
        for item in forge_items:
            self._start_forge_update(item, pending)

        for label, cmd in [
            (_("Update all (user)"), flatpak_api.get_update_all_user_scope_call()),
            (_("Update all (system)"), flatpak_api.get_update_all_system_scope_call()),
        ]:
            queue_item = queue_service.enqueue(label, label)

            def _run(qi=queue_item, command=cmd):
                try:
                    run_streamed(command, qi)
                finally:
                    flatpak_api.invalidate_history_cache()
                    self._task_finished(pending)

            threading.Thread(target=_run, daemon=True).start()

    def _on_update_clicked(self, _btn):
        selected = [item for item, check in self._checkboxes if check.get_active()]
        if not selected:
            return

        dialog = Adw.AlertDialog.new(
            _("Update {n} application(s)?").format(n=len(selected)),
        )
        dialog.add_response("cancel", _("Cancel"))
        dialog.add_response("confirm", _("Update"))
        dialog.set_response_appearance("confirm", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response("confirm")
        dialog.set_close_response("cancel")
        dialog.connect("response", self._on_confirm_response, selected)
        dialog.present(self.get_root())

    def refresh(self):
        for row, group in self._rows:
            group.remove(row)
        self._rows.clear()
        self._checkboxes.clear()
        self._action_bar.set_revealed(False)
        self._stack.set_visible_child_name("loading")
        self._load_generation += 1
        threading.Thread(target=self._load, args=(self._load_generation,), daemon=True).start()

    def remove_uninstalled(self):
        def _fetch():
            installed_ids = set(self._flatpak_api.get_installed_app_id_list())
            # Runtimes are updatable items too — get_installed_app_id_list
            # only covers --app, so add installed runtimes or they'd be
            # dropped from the list on every refresh.
            installed_ids.update(
                runtime["id"] for runtime in self._flatpak_api.get_installed_runtime_list()
            )
            GLib.idle_add(self._apply_remove_uninstalled, installed_ids)

        threading.Thread(target=_fetch, daemon=True).start()

    def _apply_remove_uninstalled(self, installed_ids: set):
        self._remove_items(lambda item: item.app_id not in installed_ids)
        return GLib.SOURCE_REMOVE

    def _on_confirm_response(self, _dialog, response, selected):
        if response != "confirm":
            return

        queue_service = InstallQueueService()
        flatpak_api = self._flatpak_api
        pending = {"count": len(selected)}

        # Flatpak updates run one after another (same installation: repo lock
        # contention and duplicated runtime downloads when run in parallel),
        # but every item is enqueued up front so all show in Pending at once.
        sequential = []
        for item in selected:
            if isinstance(item, ForgeUpdateAvailableEntity):
                self._start_forge_update(item, pending)
                continue
            sequential.append((item, queue_service.enqueue(item.app_id, item.name)))

        if not sequential:
            return

        pinned_ids = list(getattr(self, "_pinned_app_id_list", []))

        def _run_all():
            for it, qi in sequential:
                try:
                    returncode = run_streamed(
                        flatpak_api.get_update_call(it.app_id, it.scope, it.branch),
                        qi,
                    )
                    flatpak_api.invalidate_history_cache(it.app_id)
                    # Voluntary update of a pinned app: release its pin, but
                    # only once the update really succeeded.
                    if should_unpin_after_update(it.app_id, returncode, pinned_ids):
                        try:
                            PinnedAppsRepository().delete(it.app_id)
                        except Exception as e:
                            print(f"Could not release pin of {it.app_id}: {e}")
                except Exception as e:
                    # get_update_call failed before run_streamed could set
                    # the status — fail this item and go on with the next.
                    GLib.idle_add(qi.append_output, f"Error: {e}\n")
                    GLib.idle_add(qi.set_status, "failed")
                finally:
                    self._task_finished(pending)

        threading.Thread(target=_run_all, daemon=True).start()

    _pending_lock = threading.Lock()

    def _task_finished(self, pending: dict):
        with self._pending_lock:
            pending["count"] -= 1
            last = pending["count"] == 0
        if last:
            GLib.idle_add(self.refresh)

    def _start_forge_update(self, item: ForgeUpdateAvailableEntity, pending: dict):
        queue_item = InstallQueueService().enqueue(
            item.app_id, item.name, show_output_default=True
        )
        flatpak_api = self._flatpak_api

        def _run():
            ok = False
            try:
                scope_flag = "--" + flatpak_api.get_installation_scope(item.app_id)
                ok = install_latest_forge_flatpak(
                    item.url,
                    scope_flag,
                    lambda line: GLib.idle_add(queue_item.append_output, line),
                    item.release_info,
                )
            except Exception as e:
                GLib.idle_add(queue_item.append_output, f"Error: {e}\n")
            finally:
                GLib.idle_add(queue_item.set_status, "done" if ok else "failed")
                self._task_finished(pending)

        threading.Thread(target=_run, daemon=True).start()
