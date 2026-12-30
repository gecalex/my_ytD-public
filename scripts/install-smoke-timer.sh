#!/usr/bin/env bash
# Устанавливает и включает user-таймер еженедельного живого smoke my_ytD.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
UNIT_DIR="$HOME/.config/systemd/user"

mkdir -p "$UNIT_DIR"
for unit in my_ytd-smoke.service my_ytd-smoke.timer; do
  cp "$SCRIPT_DIR/../$unit" "$UNIT_DIR/$unit"
done

systemctl --user daemon-reload
systemctl --user enable --now my_ytd-smoke.timer
systemctl --user list-timers my_ytd-smoke.timer --no-pager
