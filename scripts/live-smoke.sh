#!/usr/bin/env bash
# Живой smoke my_ytD: доступность источников и извлечение метаданных yt-dlp
# по эталонной ссылке каждого источника (без скачивания).
#
# Запуск из devShell:
#   nix develop -c bash scripts/live-smoke.sh
# Код выхода: 0 — все проверки прошли; 1 — есть провалы.
# При провале отправляет critical-уведомление (если есть notify-send и
# MY_YTD_SMOKE_NOTIFY != 0).
#
# Переменные для переопределения:
#   MY_YTD_SMOKE_YOUTUBE_URL, MY_YTD_SMOKE_RUTUBE_URL, MY_YTD_SMOKE_VK_URL,
#   MY_YTD_SMOKE_PROXY (по умолчанию [network].proxy из конфига),
#   MY_YTD_SMOKE_NOTIFY, MY_YTD_SMOKE_TIMEOUT.
set -uo pipefail

YT_URL="${MY_YTD_SMOKE_YOUTUBE_URL:-https://www.youtube.com/watch?v=jNQXAC9IVRw}"
RT_URL="${MY_YTD_SMOKE_RUTUBE_URL:-https://rutube.ru/video/d0cf835a93aa97ab43db0c1bc1d8578c/?4k=true}"
VK_URL="${MY_YTD_SMOKE_VK_URL:-https://vkvideo.ru/video-51812607_171445436}"
TIMEOUT="${MY_YTD_SMOKE_TIMEOUT:-60}"
NOTIFY="${MY_YTD_SMOKE_NOTIFY:-1}"

failures=()
log() { printf '%s %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*"; }
fail() { log "FAIL $*"; failures+=("$*"); }

resolve_proxy() {
  if [ "${MY_YTD_SMOKE_PROXY+x}" = x ]; then
    printf '%s' "$MY_YTD_SMOKE_PROXY"
    return
  fi
  python3 - <<'PY' 2>/dev/null || true
import pathlib
import tomllib

path = pathlib.Path.home() / ".config/my_ytd/config.toml"
try:
    data = tomllib.loads(path.read_text(encoding="utf-8"))
except Exception:
    data = {}
print(str(data.get("network", {}).get("proxy", "") or ""))
PY
}

PROXY="$(resolve_proxy)"
# Не даём yt-dlp/curl подхватить прокси из окружения мимо настройки.
unset HTTP_PROXY HTTPS_PROXY ALL_PROXY http_proxy https_proxy all_proxy

probe() {
  local name="$1" url="$2" expected="$3"
  local code rc
  local args=(-sS -o /dev/null -m 10 -w '%{http_code}')
  if [ -n "$PROXY" ]; then
    args+=(--proxy "$PROXY")
  fi
  code="$(curl "${args[@]}" "$url" 2>/dev/null)"
  rc=$?
  if [ "$rc" -eq 0 ] && [ "$code" = "$expected" ]; then
    log "OK   probe $name: HTTP $code"
  else
    fail "probe $name: curl rc=$rc HTTP ${code:-?} (ожидали $expected)"
  fi
}

simulate() {
  local name="$1" url="$2"
  shift 2
  local out rc
  out="$(timeout "$TIMEOUT" yt-dlp --simulate --skip-download --no-warnings \
    --no-playlist --proxy "$PROXY" "$@" \
    --print 'SMOKE_OK %(id)s | %(title)s | %(duration)s' "$url" 2>&1)"
  rc=$?
  if [ "$rc" -eq 0 ] && printf '%s' "$out" | grep -q '^SMOKE_OK '; then
    log "OK   $name: $(printf '%s' "$out" | tr '\n' ' ')"
  else
    fail "$name: yt-dlp simulate rc=$rc: $(printf '%s' "$out" | tail -n 3 | tr '\n' ' ')"
  fi
}

log "start: proxy=${PROXY:-<прямое соединение>}"
probe "youtube" "https://www.youtube.com/generate_204" "204"
probe "rutube" "https://rutube.ru/" "200"
# vkvideo.ru отвечает 302 (редирект на vk.ru/login) и без сессии; 2xx/3xx — доступен.
probe "vk" "https://vkvideo.ru/" "302"
simulate "youtube" "$YT_URL" --impersonate chrome
simulate "rutube" "$RT_URL"
simulate "vk" "$VK_URL"

if [ "${#failures[@]}" -gt 0 ]; then
  summary="$(printf '%s; ' "${failures[@]}")"
  log "FAILED (${#failures[@]}): $summary"
  if [ "$NOTIFY" != "0" ] && command -v notify-send >/dev/null 2>&1; then
    notify-send -u critical -a my_ytD "my_ytD: живой smoke упал" "$summary" || true
  fi
  exit 1
fi

log "OK   all live smoke checks passed"
