#!/usr/bin/env bash
# Устанавливает и включает user-юнит my_ytd.service для автозапуска
# при входе в графическую сессию (WantedBy=graphical-session.target).
#
# Бинарь ищется так: MY_YTD_BIN (если задан) → my_ytd в PATH →
# ~/.local/bin/my_ytd. Шаблон my_ytd.service подставляется с реальным путём:
# каталог внутри $HOME пишется через системный спецификатор %h.
# Для сухого прогона без systemd: MY_YTD_SYSTEMCTL=true.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
UNIT_SRC="$SCRIPT_DIR/../my_ytd.service"
CONFIG_HOME="${XDG_CONFIG_HOME:-$HOME/.config}"
UNIT_DIR="$CONFIG_HOME/systemd/user"
UNIT_DST="$UNIT_DIR/my_ytd.service"
SYSTEMCTL="${MY_YTD_SYSTEMCTL:-systemctl}"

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
UNIT_BIN="$BIN"
case "$BIN" in
  "$HOME"/*) UNIT_BIN="%h/${BIN#"$HOME"/}" ;;
esac
# systemd требует кавычки для пути с пробелами; кавычим всегда.
UNIT_BIN="\"$UNIT_BIN\""
ESCAPED="$(printf '%s' "$UNIT_BIN" | sed -e 's/[&|]/\\&/g')"

if [ -f "$CONFIG_HOME/autostart/my_ytd.desktop" ]; then
  echo "Внимание: уже есть $CONFIG_HOME/autostart/my_ytd.desktop — оставь один способ автозапуска (systemd или XDG)." >&2
fi

mkdir -p "$UNIT_DIR"
sed "s|@MY_YTD_BIN@|$ESCAPED|g" "$UNIT_SRC" > "$UNIT_DST"

"$SYSTEMCTL" --user daemon-reload
"$SYSTEMCTL" --user enable --now my_ytd.service

echo "my_ytd.service установлен и включён: $UNIT_DST"
echo "ExecStart: $UNIT_BIN --hidden"
"$SYSTEMCTL" --user status my_ytd.service --no-pager | head -12 || true
