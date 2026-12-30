#!/usr/bin/env bash
# Устанавливает и включает user-юнит my_ytd.service для автозапуска
# при входе в графическую сессию (WantedBy=graphical-session.target).
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
UNIT_SRC="$SCRIPT_DIR/../my_ytd.service"
UNIT_DST="$HOME/.config/systemd/user/my_ytd.service"

mkdir -p "$HOME/.config/systemd/user"
cp "$UNIT_SRC" "$UNIT_DST"

systemctl --user daemon-reload
systemctl --user enable --now my_ytd.service

echo "my_ytd.service установлен и включён: $UNIT_DST"
systemctl --user status my_ytd.service --no-pager | head -12
