import os
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")

from gi.repository import Gtk, Gdk, Adw

_ASSETS_DIR = os.path.normpath(os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    "..", "..", "..", "assets", "ui_icons",
))
_ICONS_DIR = _ASSETS_DIR
_PNG_LIGHT_DIR = os.path.join(_ASSETS_DIR, "png", "light")
_PNG_DARK_DIR = os.path.join(_ASSETS_DIR, "png", "dark")


class IconsShared:

    _instance: "IconsShared | None" = None

    # Navigation
    ICON_HOME = "easyflatpak-home-symbolic"
    ICON_CATEGORIES = "easyflatpak-categories-symbolic"
    ICON_BUNDLES = "easyflatpak-bundles-symbolic"
    ICON_INSTALLED = "easyflatpak-installed-symbolic"
    ICON_UPDATES = "easyflatpak-updates-symbolic"
    ICON_PENDING = "easyflatpak-pending-symbolic"

    # Actions
    ICON_EDITRECIPE = "easyflatpak-edit-recipe-symbolic"
    ICON_INFO = "easyflatpak-info-symbolic"
    ICON_EDIT = "easyflatpak-edit-symbolic"
    ICON_CHECKMARK = "easyflatpak-checkmark-symbolic"
    ICON_MENU = "easyflatpak-menu-symbolic"
    ICON_SEARCH = "easyflatpak-search-symbolic"
    ICON_PIN = "easyflatpak-pin-symbolic"
    ICON_NETWORK = "easyflatpak-network-symbolic"
    ICON_CHEVRON_RIGHT = "easyflatpak-chevron-right-symbolic"
    ICON_CHEVRON_LEFT = "easyflatpak-chevron-left-symbolic"
    ICON_IMPORT = "easyflatpak-import-symbolic"
    ICON_EXPORT = "easyflatpak-export-symbolic"
    ICON_PACKAGE = "easyflatpak-package-symbolic"
    ICON_GITHUB = "easyflatpak-github-symbolic"
    ICON_ERROR = "easyflatpak-error-symbolic"
    ICON_TRASH = "easyflatpak-trash-symbolic"

    # Links
    ICON_HOMEPAGE = "easyflatpak-homepage-symbolic"
    ICON_BUGTRACKER = "easyflatpak-bugtracker-symbolic"
    ICON_DONATION = "easyflatpak-donation-symbolic"

    # Categories
    ICON_DEVELOPMENT = "easyflatpak-development-symbolic"
    ICON_GAME = "easyflatpak-game-symbolic"
    ICON_GRAPHICS = "easyflatpak-graphics-symbolic"

    icon_ref = {
        "AudioVideo": "easyflatpak-audiovideo-symbolic",
        "Development": "easyflatpak-development-symbolic",
        "Education": "easyflatpak-education-symbolic",
        "Game": "easyflatpak-game-symbolic",
        "Graphics": "easyflatpak-graphics-symbolic",
        "Network": "easyflatpak-network-symbolic",
        "Office": "easyflatpak-office-symbolic",
        "Science": "easyflatpak-science-symbolic",
        "System": "easyflatpak-system-symbolic",
        "Utility": "easyflatpak-utility-symbolic",
        # navigation / action keys kept for backwards compat
        "CheckMark": ICON_CHECKMARK,
        "Edit": ICON_EDIT,
        "Info": ICON_INFO,
        "Edit-recipe": ICON_EDITRECIPE,
        "Home": ICON_HOME,
        "Categories": ICON_CATEGORIES,
        "Bundles": ICON_BUNDLES,
        "Installed": ICON_INSTALLED,
        "Updates": ICON_UPDATES,
        "Pending": ICON_PENDING,
        "Homepage": ICON_HOMEPAGE,
        "Bugtracker": ICON_BUGTRACKER,
        "Donation": ICON_DONATION,
        "Pin": ICON_PIN,
    }

    _theme_registered: bool = False
    _style_connected: bool = False
    _tracked_images: list = []

    def __new__(cls, *_args, **_kwargs):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    @classmethod
    def _ensure_style_connected(cls) -> None:
        if cls._style_connected:
            return
        cls._style_connected = True
        Adw.StyleManager.get_default().connect(
            "notify::dark", lambda *_: cls._on_theme_changed()
        )

    @classmethod
    def _on_theme_changed(cls) -> None:
        png_dir = _PNG_DARK_DIR if cls._is_dark_theme() else _PNG_LIGHT_DIR
        for img, icon_name in cls._tracked_images:
            png_path = os.path.join(png_dir, icon_name + ".png")
            if os.path.isfile(png_path):
                img.set_from_file(png_path)

    @classmethod
    def _track_image(cls, img, icon_name: str) -> None:
        png_dir = _PNG_DARK_DIR if cls._is_dark_theme() else _PNG_LIGHT_DIR
        png_path = os.path.join(png_dir, icon_name + ".png")
        if os.path.isfile(png_path):
            img.set_from_file(png_path)
        cls._tracked_images.append((img, icon_name))

    @classmethod
    def _untrack_image(cls, img) -> None:
        cls._tracked_images = [
            (i, n) for i, n in cls._tracked_images if i is not img
        ]

    @classmethod
    def _ensure_theme_registered(cls) -> None:
        if cls._theme_registered:
            return
        display = Gdk.Display.get_default()
        if display:
            Gtk.IconTheme.get_for_display(display).add_search_path(_ICONS_DIR)
            cls._theme_registered = True

    @staticmethod
    def _is_dark_theme() -> bool:
        style_manager = Adw.StyleManager.get_default()
        return style_manager.get_dark()

    def get_icon_by_name(self, name: str) -> Gtk.Image:
        self._ensure_style_connected()
        icon_name = self.find_icon_name_available(name)
        png_dir = _PNG_DARK_DIR if self._is_dark_theme() else _PNG_LIGHT_DIR
        png_path = os.path.join(png_dir, icon_name + ".png")
        if os.path.isfile(png_path):
            img = Gtk.Image.new_from_file(png_path)
            # Track only while realized: an image built but never shown
            # (hidden tab, rebuilt list) never emits "unrealize", so tracking
            # it from creation pinned it — and its whole parent tree — forever.
            img.connect("realize", lambda w, n=icon_name: self._track_image(w, n))
            img.connect("unrealize", lambda w: self._untrack_image(w))
            return img
        self._ensure_theme_registered()
        return Gtk.Image.new_from_icon_name(icon_name)

    def find_icon_name_available(self, name: str) -> str:
        return self.icon_ref.get(name, name)

    def get_osd_icon_by_name(self, name: str) -> Gtk.Image:
        """Icon for an `.osd` button (e.g. the screenshot carousel's
        prev/next arrows) — those always sit on a dark, semi-transparent
        pill regardless of the app's light/dark theme, so the icon must
        always be the white (dark-theme) variant. Not theme-tracked: it
        must NOT flip to black when the app switches to light theme.
        """
        icon_name = self.find_icon_name_available(name)
        png_path = os.path.join(_PNG_DARK_DIR, icon_name + ".png")
        if os.path.isfile(png_path):
            return Gtk.Image.new_from_file(png_path)
        self._ensure_theme_registered()
        return Gtk.Image.new_from_icon_name(icon_name)

    @staticmethod
    def get_generic_app_icon(pixel_size: int = 48) -> Gtk.Image:
        """Fallback icon for apps without their own icon file (no system icon)."""
        png_path = os.path.join(_ASSETS_DIR, "generic-app.png")
        img = Gtk.Image.new_from_file(png_path)
        img.set_pixel_size(pixel_size)
        return img

    @staticmethod
    def get_warning_icon(pixel_size: int = 16) -> Gtk.Image:
        """Warning badge (no system icon)."""
        png_path = os.path.join(_ASSETS_DIR, "warning.png")
        img = Gtk.Image.new_from_file(png_path)
        img.set_pixel_size(pixel_size)
        return img
