#!/usr/bin/env bash
# Устанавливает запуск my_ytD через XDG autostart (без systemd):
# пункт меню, автозапуск `my_ytd --hidden` при входе в сессию и иконку.
#
# Бинарь ищется так: MY_YTD_BIN (если задан) → my_ytd в PATH →
# ~/.local/bin/my_ytd. В Desktop Entry нет системных спецификаторов, поэтому
# путь подставляется абсолютный (в кавычках, если есть пробелы).
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PACKAGING_DIR="$SCRIPT_DIR/../packaging"
DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}"
CONFIG_HOME="${XDG_CONFIG_HOME:-$HOME/.config}"
APPS_DIR="$DATA_HOME/applications"
AUTOSTART_DIR="$CONFIG_HOME/autostart"
ICON_DIR="$DATA_HOME/icons/hicolor/scalable/apps"

resolve_bin() {
  local candidate
  if [ -n "${MY_YTD_BIN:-}" ]; then
    if [ ! -x "$MY_YTD_BIN" ]; then
      echo "MY_YTD_BIN=$MY_YTD_BIN не исполняемый файл" >&2
      exit 1
    fi
    printf '%s\n' "$MY_YTD_BIN"
    return
  fi
  if candidate="$(command -v my_ytd 2>/dev/null)"; then
    printf '%s\n' "$candidate"
    return
  fi
  if [ -x "$HOME/.local/bin/my_ytd" ]; then
    printf '%s\n' "$HOME/.local/bin/my_ytd"
    return
  fi
  echo "my_ytd не найден: установи приложение (см. docs/INSTALL-LINUX.md) или задай MY_YTD_BIN=/путь/к/my_ytd" >&2
  exit 1
}

BIN="$(resolve_bin)"
EXEC_BIN="$BIN"
case "$EXEC_BIN" in
  *[[:space:]]*) EXEC_BIN="\"$EXEC_BIN\"" ;;
esac
ESCAPED="$(printf '%s' "$EXEC_BIN" | sed -e 's/[&|]/\\&/g')"

if [ -f "$CONFIG_HOME/systemd/user/my_ytd.service" ]; then
  echo "Внимание: уже есть $CONFIG_HOME/systemd/user/my_ytd.service — оставь один способ автозапуска (systemd или XDG)." >&2
fi

mkdir -p "$APPS_DIR" "$AUTOSTART_DIR" "$ICON_DIR"
sed "s|@MY_YTD_BIN@|$ESCAPED|g" "$PACKAGING_DIR/my_ytd.desktop" > "$APPS_DIR/my_ytd.desktop"
sed "s|@MY_YTD_BIN@|$ESCAPED|g" "$PACKAGING_DIR/my_ytd-autostart.desktop" > "$AUTOSTART_DIR/my_ytd.desktop"
install -m 644 "$PACKAGING_DIR/my_ytd.svg" "$ICON_DIR/my_ytd.svg"

if command -v update-desktop-database >/dev/null 2>&1; then
  update-desktop-database -q "$APPS_DIR" || true
fi
if command -v gtk-update-icon-cache >/dev/null 2>&1; then
  gtk-update-icon-cache -q -t "$DATA_HOME/icons/hicolor" || true
fi

echo "Пункт меню: $APPS_DIR/my_ytd.desktop"
echo "Автозапуск: $AUTOSTART_DIR/my_ytd.desktop"
echo "Иконка: $ICON_DIR/my_ytd.svg"
echo "Выключить автозапуск: удали $AUTOSTART_DIR/my_ytd.desktop"
