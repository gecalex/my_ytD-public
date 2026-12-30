import logging
import os

import gi

gi.require_version("Gtk", "4.0")

from gi.repository import GLib, Gtk

from ...application.config_service import ConfigService
from ..views.settings_view import SettingsView

logger = logging.getLogger(__name__)


class SettingsController:
    def __init__(self, view: SettingsView, config_service: ConfigService):
        self._view = view
        self._config = config_service
        self._suppress_signals = False

        self._load_values()
        self._connect_signals()

    def _restore_dropdown(
        self, dropdown: Gtk.DropDown, model: Gtk.StringList, value: str
    ) -> None:
        """Select the model entry matching `value`, falling back to index 0."""
        for i in range(model.get_n_items()):
            if model.get_string(i) == value:
                dropdown.set_selected(i)
                return
        dropdown.set_selected(0)

    def _load_values(self) -> None:
        self._suppress_signals = True
        try:
            self._view._download_path_entry.set_text(self._config.download_path)
            self._view._open_folder_command_entry.set_text(
                self._config.open_folder_command
            )

            self._restore_dropdown(
                self._view._max_parallel_dropdown,
                self._view._max_parallel_model,
                str(self._config.max_parallel),
            )

            self._view._youtube_source_switch.set_active(
                bool(self._config.source_enabled("youtube"))
            )
            self._view._rutube_source_switch.set_active(
                bool(self._config.source_enabled("rutube"))
            )
            self._view._vk_source_switch.set_active(
                bool(self._config.source_enabled("vk"))
            )
            self._view._proxy_entry.set_text(self._config.proxy or "")

            self._view._playlists_switch.set_active(
                bool(self._config.playlists_enabled)
            )
            limit = self._config.playlist_limit
            self._restore_dropdown(
                self._view._playlist_limit_dropdown,
                self._view._playlist_limit_model,
                "Без лимита" if limit == 0 else str(limit),
            )
            self._view._playlist_limit_dropdown.set_sensitive(
                bool(self._config.playlists_enabled)
            )
            self._view._subtitles_switch.set_active(
                bool(self._config.subtitles_enabled)
            )

            self._restore_dropdown(
                self._view._video_format_dropdown,
                self._view._video_format_model,
                self._config.video_format,
            )

            self._restore_dropdown(
                self._view._quality_dropdown,
                self._view._quality_model,
                self._config.quality,
            )

            self._restore_dropdown(
                self._view._rutube_quality_dropdown,
                self._view._rutube_quality_model,
                self._config.rutube_quality,
            )

            self._restore_dropdown(
                self._view._vk_quality_dropdown,
                self._view._vk_quality_model,
                self._config.vk_quality,
            )

            self._view._audio_mode_switch.set_active(bool(self._config.audio_mode))

            self._restore_dropdown(
                self._view._audio_format_dropdown,
                self._view._audio_format_model,
                self._config.audio_format,
            )

            self._restore_dropdown(
                self._view._audio_bitrate_dropdown,
                self._view._audio_bitrate_model,
                self._config.audio_bitrate,
            )

            self._view._notify_url_switch.set_active(
                bool(self._config.get("notifications.on_url_detected", True))
            )
            self._view._clipboard_auto_switch.set_active(
                bool(self._config.clipboard_auto_download)
            )
            self._view._notify_start_switch.set_active(
                bool(self._config.get("notifications.on_download_start", True))
            )
            self._view._notify_complete_switch.set_active(
                bool(self._config.get("notifications.on_download_complete", True))
            )
            self._view._notify_error_switch.set_active(
                bool(self._config.get("notifications.on_download_error", True))
            )
            self._view._notify_paused_switch.set_active(
                bool(self._config.get("notifications.on_download_paused", True))
            )
            self._view._notify_resumed_switch.set_active(
                bool(self._config.get("notifications.on_download_resumed", True))
            )
            self._view._notify_disk_switch.set_active(
                bool(self._config.get("notifications.on_low_disk_space", True))
            )

            self._update_audio_widgets_sensitivity()
        finally:
            self._suppress_signals = False

    def _connect_signals(self) -> None:
        self._view._download_path_entry.connect(
            "activate", self._on_download_path_activate
        )
        self._view._open_folder_command_entry.connect(
            "activate", self._on_open_folder_command_activate
        )
        # Ввод в поля сохраняется и по Enter, и при уходе фокуса: иначе текст
        # теряется, если кликнуть мимо поля (как у прокси).
        path_focus = Gtk.EventControllerFocus()
        path_focus.connect(
            "leave",
            lambda _controller: self._save_download_path(
                self._view._download_path_entry
            ),
        )
        self._view._download_path_entry.add_controller(path_focus)
        command_focus = Gtk.EventControllerFocus()
        command_focus.connect(
            "leave",
            lambda _controller: self._save_open_folder_command(
                self._view._open_folder_command_entry
            ),
        )
        self._view._open_folder_command_entry.add_controller(command_focus)
        self._view._browse_button.connect("clicked", self._on_browse_clicked)
        self._view._max_parallel_dropdown.connect(
            "notify::selected", self._on_max_parallel_changed
        )
        self._view._youtube_source_switch.connect(
            "notify::active", self._make_source_handler("youtube")
        )
        self._view._rutube_source_switch.connect(
            "notify::active", self._make_source_handler("rutube")
        )
        self._view._vk_source_switch.connect(
            "notify::active", self._make_source_handler("vk")
        )
        self._view._proxy_entry.connect("activate", self._on_proxy_activate)
        proxy_focus = Gtk.EventControllerFocus()
        proxy_focus.connect(
            "leave", lambda _controller: self._save_proxy(self._view._proxy_entry)
        )
        self._view._proxy_entry.add_controller(proxy_focus)
        self._view._playlists_switch.connect(
            "notify::active", self._on_playlists_changed
        )
        self._view._playlist_limit_dropdown.connect(
            "notify::selected", self._on_playlist_limit_changed
        )
        self._view._subtitles_switch.connect(
            "notify::active", self._on_subtitles_changed
        )
        self._view._video_format_dropdown.connect(
            "notify::selected", self._on_video_format_changed
        )
        self._view._quality_dropdown.connect(
            "notify::selected", self._on_quality_changed
        )
        self._view._rutube_quality_dropdown.connect(
            "notify::selected", self._on_rutube_quality_changed
        )
        self._view._vk_quality_dropdown.connect(
            "notify::selected", self._on_vk_quality_changed
        )
        self._view._audio_mode_switch.connect(
            "notify::active", self._on_audio_mode_changed
        )
        self._view._audio_format_dropdown.connect(
            "notify::selected", self._on_audio_format_changed
        )
        self._view._audio_bitrate_dropdown.connect(
            "notify::selected", self._on_audio_bitrate_changed
        )
        self._view._notify_url_switch.connect(
            "notify::active", self._make_notify_handler("notifications.on_url_detected")
        )
        self._view._clipboard_auto_switch.connect(
            "notify::active", self._make_notify_handler("clipboard.auto_download")
        )
        self._view._notify_start_switch.connect(
            "notify::active",
            self._make_notify_handler("notifications.on_download_start"),
        )
        self._view._notify_complete_switch.connect(
            "notify::active",
            self._make_notify_handler("notifications.on_download_complete"),
        )
        self._view._notify_error_switch.connect(
            "notify::active",
            self._make_notify_handler("notifications.on_download_error"),
        )
        self._view._notify_paused_switch.connect(
            "notify::active",
            self._make_notify_handler("notifications.on_download_paused"),
        )
        self._view._notify_resumed_switch.connect(
            "notify::active",
            self._make_notify_handler("notifications.on_download_resumed"),
        )
        self._view._notify_disk_switch.connect(
            "notify::active",
            self._make_notify_handler("notifications.on_low_disk_space"),
        )

    def _on_download_path_activate(self, entry: Gtk.Entry) -> None:
        self._save_download_path(entry)

    def _save_download_path(self, entry: Gtk.Entry) -> None:
        if self._suppress_signals:
            return
        text = entry.get_text().strip()
        expanded = os.path.expanduser(text) if text else ""
        # Пустой путь или путь к существующему файлу сломал бы загрузки:
        # не сохраняем и возвращаем в поле действующее значение.
        if not text or os.path.isfile(expanded):
            entry.set_text(self._config.download_path)
            return
        self._config.set("general.download_path", text)

    def _apply_download_path(self, path: str) -> None:
        """Применить путь из диалога «Обзор»: обновить поле и сохранить в конфиг."""
        if not path:
            return
        self._view._download_path_entry.set_text(path)
        if not self._suppress_signals and not os.path.isfile(path):
            self._config.set("general.download_path", path)

    def _on_open_folder_command_activate(self, entry: Gtk.Entry) -> None:
        self._save_open_folder_command(entry)

    def _save_open_folder_command(self, entry: Gtk.Entry) -> None:
        if self._suppress_signals:
            return
        text = entry.get_text().strip()
        if text != self._config.open_folder_command:
            self._config.set("general.open_folder_command", text)

    def _on_browse_clicked(self, _button: Gtk.Button) -> None:
        dialog = Gtk.FileDialog()
        dialog.set_title("Выберите папку для сохранения")
        dialog.select_folder(
            self._view.get_root(),
            None,
            self._on_folder_selected,
            None,
        )

    def _on_folder_selected(self, dialog: Gtk.FileDialog, result, _data) -> None:
        try:
            folder = dialog.select_folder_finish(result)
        except GLib.Error as exc:
            # Отмена диалога — штатный исход, остальные ошибки видны в журнале.
            domain = exc.domain
            if isinstance(domain, int):
                domain = GLib.quark_to_string(domain)
            dismissed = domain == "gtk-dialog-error-quark" and exc.code in (
                Gtk.DialogError.CANCELLED,
                Gtk.DialogError.DISMISSED,
            )
            if not dismissed:
                logger.warning("folder chooser failed: %s", exc)
            return
        except Exception as exc:
            logger.warning("folder chooser failed: %s", exc)
            return
        if folder is None:
            return
        path = folder.get_path()
        if path is not None:
            self._apply_download_path(path)

    def _on_max_parallel_changed(self, dropdown, _pspec) -> None:
        if self._suppress_signals:
            return
        idx = dropdown.get_selected()
        if idx < 0:
            return
        value = self._view._max_parallel_model.get_string(idx)
        self._config.set("general.max_parallel", int(value))

    def _on_playlists_changed(self, switch, _pspec) -> None:
        if self._suppress_signals:
            return
        self._config.set("youtube.playlists", switch.get_active())
        self._view._playlist_limit_dropdown.set_sensitive(switch.get_active())

    def _on_playlist_limit_changed(self, dropdown, _pspec) -> None:
        if self._suppress_signals:
            return
        idx = dropdown.get_selected()
        if idx < 0:
            return
        value = self._view._playlist_limit_model.get_string(idx)
        limit = 0 if value == "Без лимита" else int(value)
        self._config.set("youtube.playlist_limit", limit)

    def _on_subtitles_changed(self, switch, _pspec) -> None:
        if self._suppress_signals:
            return
        self._config.set("youtube.subtitles", switch.get_active())

    def _on_video_format_changed(self, dropdown, _pspec) -> None:
        if self._suppress_signals:
            return
        idx = dropdown.get_selected()
        if idx < 0:
            return
        value = self._view._video_format_model.get_string(idx)
        self._config.set("youtube.video_format", value)

    def _on_quality_changed(self, dropdown, _pspec) -> None:
        if self._suppress_signals:
            return
        idx = dropdown.get_selected()
        if idx < 0:
            return
        value = self._view._quality_model.get_string(idx)
        self._config.set("youtube.quality", value)

    def _on_rutube_quality_changed(self, dropdown, _pspec) -> None:
        if self._suppress_signals:
            return
        idx = dropdown.get_selected()
        if idx < 0:
            return
        value = self._view._rutube_quality_model.get_string(idx)
        self._config.set("rutube.quality", value)

    def _on_vk_quality_changed(self, dropdown, _pspec) -> None:
        if self._suppress_signals:
            return
        idx = dropdown.get_selected()
        if idx < 0:
            return
        value = self._view._vk_quality_model.get_string(idx)
        self._config.set("vk.quality", value)

    def _on_audio_mode_changed(self, switch, _pspec) -> None:
        if self._suppress_signals:
            return
        self._config.set("audio.audio_mode", switch.get_active())
        self._update_audio_widgets_sensitivity()

    def _on_audio_format_changed(self, dropdown, _pspec) -> None:
        if self._suppress_signals:
            return
        idx = dropdown.get_selected()
        if idx < 0:
            return
        value = self._view._audio_format_model.get_string(idx)
        self._config.set("audio.audio_format", value)

    def _on_audio_bitrate_changed(self, dropdown, _pspec) -> None:
        if self._suppress_signals:
            return
        idx = dropdown.get_selected()
        if idx < 0:
            return
        value = self._view._audio_bitrate_model.get_string(idx)
        self._config.set("audio.bitrate", value)

    def _make_source_handler(self, source_id: str):
        def handler(switch, _pspec) -> None:
            if self._suppress_signals:
                return
            self._config.set(f"sources.{source_id}", switch.get_active())

        return handler

    def _on_proxy_activate(self, entry: Gtk.Entry) -> None:
        self._save_proxy(entry)

    def _save_proxy(self, entry: Gtk.Entry) -> None:
        """Сохранить прокси и по Enter, и при уходе фокуса — иначе ввод теряется."""
        if self._suppress_signals:
            return
        self._config.set("network.proxy", entry.get_text().strip())

    def _make_notify_handler(self, config_key: str):
        """Build a switch handler writing `config_key` — one body for all 7 switches."""

        def handler(switch, _pspec) -> None:
            if self._suppress_signals:
                return
            self._config.set(config_key, switch.get_active())

        return handler

    def _update_audio_widgets_sensitivity(self) -> None:
        audio_mode = bool(self._config.audio_mode)
        self._view._audio_format_dropdown.set_sensitive(audio_mode)
        self._view._audio_bitrate_dropdown.set_sensitive(audio_mode)
