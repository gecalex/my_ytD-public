import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gtk

from ...infrastructure import platform as platform_module

QUALITY_OPTIONS = ["best", "2160p", "1440p", "1080p", "720p", "480p", "360p"]
PLAYLIST_LIMIT_OPTIONS = ["10", "25", "50", "100", "Без лимита"]

# Подсказка и пример «Команды открытия папки» — по ОС: пустое поле открывает
# папку штатным способом (explorer на Windows, yazi+kitty на Linux).
_OPEN_FOLDER_HINTS = {
    platform_module.WINDOWS: (
        "Пусто — авто (explorer); {path} — папка",
        "explorer {path}",
    ),
    platform_module.MACOS: ("Пусто — авто (open); {path} — папка", "open {path}"),
    platform_module.LINUX: (
        "Пусто — авто (kitty + yazi); {path} — папка",
        "kitty --directory {path} yazi",
    ),
}


def open_folder_command_hints(platform: str | None = None) -> tuple[str, str]:
    """Строки подсказки и плейсхолдера для «Команды открытия папки» по ОС."""
    kind = platform_module.current_os(platform)
    return _OPEN_FOLDER_HINTS.get(kind, _OPEN_FOLDER_HINTS[platform_module.LINUX])


# Текст вкладки «Горячие клавиши»: niri/systemd-инструкция верна только для
# Linux; на Windows автозапуск — ярлык в реестре, глобального хоткея нет.
_HOTKEYS_TEXT_LINUX = (
    "Для открытия настроек <b>my_ytD</b> нажмите <tt>Mod+Shift+O</tt>.\n"
    "\n"
    "Биндинг (добавлен в <tt>~/.config/niri/config.kdl</tt>):\n"
    "\n"
    '<tt>binds { Mod+Shift+O { spawn "my_ytd" "--settings" ; } }</tt>\n'
    "\n"
    "Приложение запускается в фоне при входе в сессию "
    "(systemd-юнит <tt>my_ytd.service</tt>), по хоткею "
    "открывается окно на вкладке «Настройки»."
)
_HOTKEYS_TEXT_WINDOWS = (
    "Автозапуск <b>my_ytD</b> на Windows — ярлык в реестре "
    "(<tt>HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run</tt>, имя "
    "<tt>my_ytD</tt>): при входе в систему приложение стартует скрыто "
    "(<tt>--hidden</tt>), окно не открывается.\n"
    "\n"
    "Глобальная горячая клавиша на Windows не назначается. Чтобы открыть окно "
    "уже запущенного приложения на вкладке «Настройки», выполни "
    "<tt>my_ytd.exe --settings</tt> — аргумент передаётся работающему "
    "экземпляру."
)


def hotkeys_markup(platform: str | None = None) -> str:
    """Текст вкладки «Горячие клавиши» по ОС: niri/systemd — только Linux."""
    kind = platform_module.current_os(platform)
    if kind == platform_module.WINDOWS:
        return _HOTKEYS_TEXT_WINDOWS
    return _HOTKEYS_TEXT_LINUX


class SettingsView(Gtk.Box):
    __gtype_name__ = "MyYtdSettingsView"

    def __init__(self):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)

        self._sub_stack = Adw.ViewStack()
        self._sub_stack.set_vexpand(True)

        self._build_general_page()
        self._build_sources_page()
        self._build_youtube_page()
        self._build_rutube_page()
        self._build_vk_page()
        self._build_audio_page()
        self._build_notifications_page()
        self._build_hotkeys_page()

        sub_switcher = Adw.ViewSwitcher()
        sub_switcher.set_stack(self._sub_stack)
        sub_switcher.set_policy(Adw.ViewSwitcherPolicy.WIDE)

        self.append(sub_switcher)
        self.append(self._sub_stack)

    def _new_list_box(self) -> Gtk.ListBox:
        list_box = Gtk.ListBox()
        list_box.set_selection_mode(Gtk.SelectionMode.NONE)
        list_box.add_css_class("boxed-list")
        list_box.set_margin_top(12)
        list_box.set_margin_bottom(12)
        list_box.set_margin_start(12)
        list_box.set_margin_end(12)
        return list_box

    def _add_page(self, title: str, name: str, child) -> None:
        scroll = Gtk.ScrolledWindow()
        scroll.set_child(child)
        self._sub_stack.add_titled(scroll, name, title)

    def _add_switch_row(
        self, list_box: Gtk.ListBox, title: str, switch: Gtk.Switch
    ) -> None:
        row = Adw.ActionRow()
        row.set_title(title)
        row.add_suffix(switch)
        row.set_activatable_widget(switch)
        list_box.append(row)

    def _add_dropdown_row(
        self,
        list_box: Gtk.ListBox,
        title: str,
        model: Gtk.StringList,
        dropdown: Gtk.DropDown,
        subtitle: str | None = None,
    ) -> None:
        row = Adw.ActionRow()
        row.set_title(title)
        if subtitle:
            row.set_subtitle(subtitle)
        row.add_suffix(dropdown)
        list_box.append(row)

    def _build_general_page(self) -> None:
        list_box = self._new_list_box()

        download_path_row = Adw.ActionRow()
        download_path_row.set_title("Путь сохранения")
        self._download_path_entry = Gtk.Entry()
        self._download_path_entry.set_hexpand(True)
        download_path_row.add_suffix(self._download_path_entry)
        self._browse_button = Gtk.Button(label="Обзор")
        download_path_row.add_suffix(self._browse_button)
        list_box.append(download_path_row)

        open_folder_row = Adw.ActionRow()
        open_folder_row.set_title("Команда открытия папки")
        open_folder_subtitle, open_folder_placeholder = open_folder_command_hints()
        open_folder_row.set_subtitle(open_folder_subtitle)
        self._open_folder_command_entry = Gtk.Entry()
        self._open_folder_command_entry.set_hexpand(True)
        self._open_folder_command_entry.set_placeholder_text(open_folder_placeholder)
        open_folder_row.add_suffix(self._open_folder_command_entry)
        list_box.append(open_folder_row)

        self._max_parallel_model = Gtk.StringList.new(
            ["1", "2", "3", "4", "5", "6", "7", "8", "9", "10"]
        )
        self._max_parallel_dropdown = Gtk.DropDown.new(self._max_parallel_model)
        self._add_dropdown_row(
            list_box, "Потоков", self._max_parallel_model, self._max_parallel_dropdown
        )

        self._add_page("Основные", "general", list_box)

    def _add_info_row(self, list_box: Gtk.ListBox, title: str, subtitle: str) -> None:
        row = Adw.ActionRow()
        row.set_title(title)
        row.set_subtitle(subtitle)
        row.set_activatable(False)
        list_box.append(row)

    def _build_sources_page(self) -> None:
        list_box = self._new_list_box()

        self._youtube_source_switch = Gtk.Switch()
        self._add_switch_row(list_box, "YouTube", self._youtube_source_switch)

        self._rutube_source_switch = Gtk.Switch()
        self._add_switch_row(list_box, "Rutube", self._rutube_source_switch)

        self._vk_source_switch = Gtk.Switch()
        self._add_switch_row(list_box, "VK Видео", self._vk_source_switch)

        self._add_info_row(
            list_box,
            "Транспорт",
            "YouTube — через прокси, Rutube и VK Видео — напрямую, без VPN",
        )

        self._add_page("Источники", "sources", list_box)

    def _build_youtube_page(self) -> None:
        list_box = self._new_list_box()

        self._playlists_switch = Gtk.Switch()
        self._add_switch_row(list_box, "Скачивать плейлисты", self._playlists_switch)

        self._playlist_limit_model = Gtk.StringList.new(PLAYLIST_LIMIT_OPTIONS)
        self._playlist_limit_dropdown = Gtk.DropDown.new(self._playlist_limit_model)
        self._add_dropdown_row(
            list_box,
            "Лимит плейлиста",
            self._playlist_limit_model,
            self._playlist_limit_dropdown,
            "Сколько первых роликов скачивать",
        )

        self._subtitles_switch = Gtk.Switch()
        self._add_switch_row(list_box, "Скачивать субтитры", self._subtitles_switch)

        self._video_format_model = Gtk.StringList.new(
            [
                "bestvideo+bestaudio/mp4",
                "bestvideo+bestaudio/webm",
                "best/mp4",
                "best/webm",
            ]
        )
        self._video_format_dropdown = Gtk.DropDown.new(self._video_format_model)
        self._add_dropdown_row(
            list_box,
            "Формат видео",
            self._video_format_model,
            self._video_format_dropdown,
        )

        self._quality_model = Gtk.StringList.new(QUALITY_OPTIONS)
        self._quality_dropdown = Gtk.DropDown.new(self._quality_model)
        self._add_dropdown_row(
            list_box, "Качество", self._quality_model, self._quality_dropdown
        )

        proxy_row = Adw.ActionRow()
        proxy_row.set_title("Прокси")
        proxy_row.set_subtitle("Пусто — напрямую, через системную сеть/VPN")
        self._proxy_entry = Gtk.Entry()
        self._proxy_entry.set_hexpand(True)
        self._proxy_entry.set_placeholder_text(
            "необязательно, например http://127.0.0.1:8080"
        )
        proxy_row.add_suffix(self._proxy_entry)
        list_box.append(proxy_row)

        self._add_page("YouTube", "youtube", list_box)

    def _build_rutube_page(self) -> None:
        list_box = self._new_list_box()

        self._rutube_quality_model = Gtk.StringList.new(QUALITY_OPTIONS)
        self._rutube_quality_dropdown = Gtk.DropDown.new(self._rutube_quality_model)
        self._add_dropdown_row(
            list_box,
            "Качество",
            self._rutube_quality_model,
            self._rutube_quality_dropdown,
        )

        self._add_info_row(
            list_box, "Прокси", "Не используется — Rutube качается напрямую"
        )
        self._add_info_row(
            list_box,
            "Плейлисты",
            "Плейлисты (/plst/…), каналы и /u/… — по тумблеру «Скачивать плейлисты»",
        )
        self._add_info_row(list_box, "Субтитры", "Не поддерживаются для Rutube")

        self._add_page("Rutube", "rutube", list_box)

    def _build_vk_page(self) -> None:
        list_box = self._new_list_box()

        self._vk_quality_model = Gtk.StringList.new(QUALITY_OPTIONS)
        self._vk_quality_dropdown = Gtk.DropDown.new(self._vk_quality_model)
        self._add_dropdown_row(
            list_box,
            "Качество",
            self._vk_quality_model,
            self._vk_quality_dropdown,
        )

        self._add_info_row(
            list_box, "Прокси", "Не используется — VK Видео качается напрямую"
        )
        self._add_info_row(
            list_box,
            "Плейлисты",
            "Плейлисты (/playlist/…) — по тумблеру «Скачивать плейлисты»; "
            "каналы @name пока не поддерживаются",
        )
        self._add_info_row(
            list_box, "Аудио", "Отдельные аудиопотоки — без скачивания видео"
        )

        self._add_page("VK Видео", "vk", list_box)

    def _build_audio_page(self) -> None:
        list_box = self._new_list_box()

        self._audio_mode_switch = Gtk.Switch()
        self._add_switch_row(list_box, "Аудио-режим", self._audio_mode_switch)

        self._audio_format_model = Gtk.StringList.new(
            [
                "mp3",
                "m4a",
                "opus",
                "best",
            ]
        )
        self._audio_format_dropdown = Gtk.DropDown.new(self._audio_format_model)
        self._audio_format_dropdown.set_sensitive(False)
        self._add_dropdown_row(
            list_box,
            "Аудио-формат",
            self._audio_format_model,
            self._audio_format_dropdown,
        )

        self._audio_bitrate_model = Gtk.StringList.new(
            [
                "128k",
                "192k",
                "256k",
                "320k",
                "best",
            ]
        )
        self._audio_bitrate_dropdown = Gtk.DropDown.new(self._audio_bitrate_model)
        self._audio_bitrate_dropdown.set_sensitive(False)
        self._add_dropdown_row(
            list_box, "Битрейт", self._audio_bitrate_model, self._audio_bitrate_dropdown
        )

        self._add_page("Аудио", "audio", list_box)

    def _build_notifications_page(self) -> None:
        list_box = self._new_list_box()

        self._clipboard_auto_switch = Gtk.Switch()
        self._add_switch_row(
            list_box, "Качать сразу, без вопроса", self._clipboard_auto_switch
        )

        self._notify_url_switch = Gtk.Switch()
        self._add_switch_row(list_box, "Обнаружение ссылки", self._notify_url_switch)

        self._notify_start_switch = Gtk.Switch()
        self._add_switch_row(list_box, "Начало загрузки", self._notify_start_switch)

        self._notify_complete_switch = Gtk.Switch()
        self._add_switch_row(
            list_box, "Завершение загрузки", self._notify_complete_switch
        )

        self._notify_error_switch = Gtk.Switch()
        self._add_switch_row(list_box, "Ошибка загрузки", self._notify_error_switch)

        self._notify_paused_switch = Gtk.Switch()
        self._add_switch_row(list_box, "Пауза загрузки", self._notify_paused_switch)

        self._notify_resumed_switch = Gtk.Switch()
        self._add_switch_row(
            list_box, "Возобновление загрузки", self._notify_resumed_switch
        )

        self._notify_disk_switch = Gtk.Switch()
        self._add_switch_row(list_box, "Мало места на диске", self._notify_disk_switch)

        self._add_page("Уведомления", "notifications", list_box)

    def _build_hotkeys_page(self) -> None:
        label = Gtk.Label()
        label.set_markup(hotkeys_markup())
        label.set_wrap(True)
        label.set_margin_top(12)
        label.set_margin_bottom(12)
        label.set_margin_start(12)
        label.set_margin_end(12)
        label.set_halign(Gtk.Align.START)
        label.set_valign(Gtk.Align.START)
        label.set_selectable(True)

        scroll = Gtk.ScrolledWindow()
        scroll.set_child(label)
        self._sub_stack.add_titled(scroll, "hotkeys", "Горячие клавиши")
