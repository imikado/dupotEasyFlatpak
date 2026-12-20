import json


class UserSettingsEntity:

    INSTALLATION_USER_SCOPE = "user"

    THEME_DARK = "dark"
    THEME_LIGHT = "light"
    THEME_SYSTEM = "system"

    LANGUAGE_SYSTEM = "system"
    LANGUAGE_FR = "french"
    LANGUAGE_EN = "english"
    LANGUAGE_AR = "arabic"
    LANGUAGE_ES = "spanish"
    LANGUAGE_IT = "italian"
    LANGUAGE_PT = "portugues"
    LANGUAGE_RO = "romanian"
    LANGUAGE_DE = "german"

    LANGUAGE_EN_CODE="en"

    ARCHITECTURE_FILTER_X86="x86_64"
    ARCHITECTURE_FILTER_ARM="aarch64"
    ARCHITECTURE_FILTER_NONE="none" 

    FIELD_VERSION = "version"
    FIELD_INSTALLATION_SCOPE = "installation_scope"
    FIELD_INSTALLATION_GAME_PATH = "installation_game_path"
    FIELD_THEME = "theme"
    FIELD_LANGUAGE = "language"
    FIELD_ARCHITECTURE_FILTER="architecture_filter"
    FIELD_SHOW_FEATURES_AT_STARTUP = "show_features_at_startup"
    FIELD_DEFAULT_PAGE = "default_page"

    DEFAULT_PAGE_HOME = "home"
    DEFAULT_PAGE_CATEGORIES = "categories"
    DEFAULT_PAGE_BUNDLES = "bundles"
    DEFAULT_PAGE_INSTALLED = "installed"

    _instance: "UserSettingsEntity | None" = None

    DEFAULT_VERSION = 18
    DEFAULT_INSTALLATION_SCOPE = INSTALLATION_USER_SCOPE
    DEFAULT_GAME_PATH = ""
    DEFAULT_THEME = THEME_SYSTEM
    DEFAULT_LANGUAGE = LANGUAGE_SYSTEM
    DEFAULT_ARCHITECTURE_FILTER= ARCHITECTURE_FILTER_NONE
    DEFAULT_SHOW_FEATURES_AT_STARTUP = True
    DEFAULT_DEFAULT_PAGE = DEFAULT_PAGE_HOME

    version: int = DEFAULT_VERSION
    installation_scope: str = DEFAULT_INSTALLATION_SCOPE
    installation_game_path: str = DEFAULT_GAME_PATH

    theme: str = DEFAULT_THEME
    language: str = DEFAULT_LANGUAGE
    architecture_filter:str=DEFAULT_ARCHITECTURE_FILTER
    show_features_at_startup: bool = DEFAULT_SHOW_FEATURES_AT_STARTUP
    default_page: str = DEFAULT_DEFAULT_PAGE

    # Resolved by the app at startup from the real system locale (see
    # main.py, which has access to GLib.get_language_names() — the only
    # reliable locale source inside a Flatpak sandbox). Used whenever
    # `language` is LANGUAGE_SYSTEM. Defaults to English until resolved.
    _system_language_code: str = LANGUAGE_EN_CODE

    def __new__(cls, *_args, **_kwargs):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def reset_to_defaults(self) -> None:
        self.version = self.DEFAULT_VERSION
        self.installation_scope = self.DEFAULT_INSTALLATION_SCOPE
        self.installation_game_path = self.DEFAULT_GAME_PATH
        self.theme = self.DEFAULT_THEME
        self.language = self.DEFAULT_LANGUAGE
        self.architecture_filter= self.DEFAULT_ARCHITECTURE_FILTER
        self.show_features_at_startup = self.DEFAULT_SHOW_FEATURES_AT_STARTUP
        self.default_page = self.DEFAULT_DEFAULT_PAGE

    def load(self, raw_obj: object):
        # Tolerate missing keys (settings written by an older version):
        # fall back to defaults instead of raising KeyError in init_fn,
        # which used to leave the loading screen up forever.
        self.version = raw_obj.get(self.FIELD_VERSION, self.DEFAULT_VERSION)
        self.installation_scope = raw_obj.get(
            self.FIELD_INSTALLATION_SCOPE, self.DEFAULT_INSTALLATION_SCOPE
        )
        self.installation_game_path = raw_obj.get(
            self.FIELD_INSTALLATION_GAME_PATH, self.DEFAULT_GAME_PATH
        )

        if self.FIELD_THEME in raw_obj:
            self.theme = raw_obj[self.FIELD_THEME]

        if self.FIELD_LANGUAGE in raw_obj:
            self.language = raw_obj[self.FIELD_LANGUAGE]

        if self.FIELD_ARCHITECTURE_FILTER in raw_obj:
            self.architecture_filter = raw_obj[self.FIELD_ARCHITECTURE_FILTER]

        if self.FIELD_SHOW_FEATURES_AT_STARTUP in raw_obj:
            self.show_features_at_startup = bool(raw_obj[self.FIELD_SHOW_FEATURES_AT_STARTUP])

        default_page = raw_obj.get(self.FIELD_DEFAULT_PAGE, self.DEFAULT_DEFAULT_PAGE)
        self.default_page = (
            default_page
            if default_page in self.get_default_page_choice_list()
            else self.DEFAULT_DEFAULT_PAGE
        )

    def is_user_scope(self) -> bool:
        if self.installation_scope == self.INSTALLATION_USER_SCOPE:
            return True
        return False

    def has_game_path(self) -> bool:
        return len(self.installation_game_path) > 0

    def get_json_string(self) -> str:
        return json.dumps(
            {
                self.FIELD_VERSION: self.version,
                self.FIELD_INSTALLATION_SCOPE: self.installation_scope,
                self.FIELD_INSTALLATION_GAME_PATH: self.installation_game_path,
                self.FIELD_THEME: self.theme,
                self.FIELD_LANGUAGE: self.language,
                self.FIELD_ARCHITECTURE_FILTER:self.architecture_filter,
                self.FIELD_SHOW_FEATURES_AT_STARTUP: self.show_features_at_startup,
                self.FIELD_DEFAULT_PAGE: self.default_page,
            }
        )

    def use_theme_system(self) -> bool:
        return self.theme == self.THEME_SYSTEM

    def use_theme_dark(self) -> bool:
        return self.theme == self.THEME_DARK

    def use_theme_light(self) -> bool:
        return self.theme == self.THEME_LIGHT

    def get_theme_choice_list(self) -> list[str]:
        return [self.THEME_DARK, self.THEME_LIGHT, self.THEME_SYSTEM]

    def get_default_page_choice_list(self) -> list[str]:
        return [
            self.DEFAULT_PAGE_HOME,
            self.DEFAULT_PAGE_CATEGORIES,
            self.DEFAULT_PAGE_BUNDLES,
            self.DEFAULT_PAGE_INSTALLED,
        ]

    def get_language_choice_list(self) -> list[str]:
        return [
            self.LANGUAGE_SYSTEM,
            self.LANGUAGE_AR,
            self.LANGUAGE_EN,
            self.LANGUAGE_ES,
            self.LANGUAGE_FR,
            self.LANGUAGE_IT,
            self.LANGUAGE_PT,
            self.LANGUAGE_RO,
            self.LANGUAGE_DE
        ]

    def should_force_language(self) -> bool:
        return self.language != self.LANGUAGE_SYSTEM

    def set_system_language_code(self, code: str) -> None:
        self._system_language_code = code

    def get_language_code(self) -> str:
        if self.language == self.LANGUAGE_SYSTEM:
            return self._system_language_code

        language_codes = {
            self.LANGUAGE_AR: "ar",
            self.LANGUAGE_EN: self.LANGUAGE_EN_CODE,
            self.LANGUAGE_ES: "es",
            self.LANGUAGE_FR: "fr",
            self.LANGUAGE_IT: "it",
            self.LANGUAGE_PT: "pt_BR",
            self.LANGUAGE_RO: "ro",
            self.LANGUAGE_DE: "de"
        }
        return language_codes.get(self.language, "en")

    def get_architecture_filter_choice_list(self) -> list[str]:
        return [
            self.ARCHITECTURE_FILTER_ARM,
            self.ARCHITECTURE_FILTER_X86,
            self.ARCHITECTURE_FILTER_NONE
        ]
    
    def set_architecture_filter(self,architecture_filter:str):
        self.architecture_filter=architecture_filter

    def get_architecture_filter_arch(self) -> str | None:
        if self.architecture_filter == self.ARCHITECTURE_FILTER_X86:
            return self.ARCHITECTURE_FILTER_X86
        if self.architecture_filter == self.ARCHITECTURE_FILTER_ARM:
            return self.ARCHITECTURE_FILTER_ARM
        return None

    