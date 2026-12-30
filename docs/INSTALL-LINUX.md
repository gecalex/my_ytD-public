# Установка my_ytD в Linux (без Nix)

my_ytD — GTK4-приложение. PyGObject, GTK4 и libadwaita берутся из системных
пакетов дистрибутива, а сам пакет `my-ytd` и его Python-зависимости (`tomli-w`,
`yt-dlp`) ставятся из PyPI в виртуальное окружение.

Нужны:

- Python **3.11+**;
- GTK **4.10+** и libadwaita **1.4+** (нужны `Gtk.FileDialog` и `Adw.ToolbarView`;
  поэтому Ubuntu 22.04 и Debian 12 не подходят — там GTK 4.6/4.8 и libadwaita 1.1/1.2);
- `ffmpeg` — для слияния видео и аудио и извлечения mp3;
- `wl-clipboard` (Wayland) или `xclip`/`xsel` (X11) — слежение за буфером обмена.

## Зависимости по дистрибутивам

### Ubuntu 24.04+ / Debian 13+ (trixie)

```bash
sudo apt update
sudo apt install -y \
  python3 python3-venv python3-pip \
  python3-gi python3-gi-cairo \
  gir1.2-gtk-4.0 gir1.2-adw-1 \
  wl-clipboard xclip \
  ffmpeg curl
```

Для тестов под Xvfb (если нужны): `sudo apt install -y xvfb`; для smoke-запуска
ещё `dbus`.

### Fedora

```bash
sudo dnf install -y \
  python3 python3-pip python3-gobject \
  gtk4 libadwaita \
  wl-clipboard xclip \
  ffmpeg-free
```

`ffmpeg-free` есть в репозиториях Fedora; если нужны кодеки, которых в нём нет,
поставь полный `ffmpeg` из RPM Fusion. `curl` необязателен: без него проверка
доступности сети идёт через встроенный `urllib`.

### Arch Linux

```bash
sudo pacman -S --needed \
  python python-pip python-gobject \
  gtk4 libadwaita \
  wl-clipboard xclip \
  ffmpeg
```

## Установка приложения

```bash
git clone https://github.com/gecalex/my_ytD-public.git
cd my_ytD-public

python3 -m venv --system-site-packages .venv
.venv/bin/pip install --upgrade pip
.venv/bin/pip install -e '.[dev]'   # без [dev] — если тесты не нужны
```

Флаг `--system-site-packages` обязателен: PyGObject (`gi`) и типолибы GTK
должны быть видны из системных пакетов — из PyPI они не устанавливаются.
Виртуальное окружение можно положить в любое место, например
`~/.local/share/my_ytD/venv`.

Запуск:

```bash
.venv/bin/my_ytd
```

Чтобы `my_ytd` был доступен по имени (и его находили скрипты автозапуска),
добавь ярлык в `~/.local/bin`:

```bash
ln -sf "$PWD/.venv/bin/my_ytd" ~/.local/bin/my_ytd
```

Убедись, что `~/.local/bin` есть в `PATH`.

### pipx

Если предпочитаешь pipx:

```bash
pipx install --system-site-packages .
```

`pipx` создаст изолированное окружение с доступом к системному PyGObject и
положит команду `my_ytd` в `~/.local/bin`. Обновление после `git pull`:
`pipx reinstall --system-site-packages .`.

## Запуск и поведение

- `my_ytd` — окно; `my_ytd --hidden` — без окна (для автозапуска);
  `my_ytd --settings` — сразу вкладка настроек; `my_ytd <url>` — добавить
  ссылку в очередь.
- Конфиг: `~/.config/my_ytd/config.toml` (или `$XDG_CONFIG_HOME/my_ytd/config.toml`);
  история загрузок — `history.json` в том же каталоге.
- **Буфер обмена.** В Wayland приложение слушает `wl-paste --watch`, в X11 —
  опрашивает `xclip` или `xsel`. Если графической сессии нет или помощник не
  найден, приложение запускается, но буфер не мониторит (в журнале будет
  предупреждение «Мониторинг буфера обмена недоступен»).
- **Уведомления.** Идут через D-Bus `org.freedesktop.Notifications`. Если
  сессионной шины или демона уведомлений нет, приложение работает без
  всплывающих уведомлений.
- **Открыть папку.** Если установлены `yazi` и `kitty` — открывает yazi в
  новом окне kitty, иначе `xdg-open`. Своя команда задаётся в настройках
  (`general.open_folder_command`).
- **Выбор папки** в настройках открывает встроенный диалог GTK: приложение
  само отключает xdg-desktop-portal для GTK (`GDK_DEBUG=no-portals`), поэтому
  сломанный портал не мешает.
- **yt-dlp** ставится зависимостью пакета. При запуске по полному пути к
  бинарю приложение ищет `yt-dlp` рядом с интерпретатором, затем в `PATH`;
  обновление: `.venv/bin/pip install -U yt-dlp`.

## Автозапуск

### systemd user unit

```bash
scripts/install-systemd-unit.sh
```

Скрипт находит бинарь в таком порядке: `MY_YTD_BIN` → `my_ytd` в `PATH` →
`~/.local/bin/my_ytd`, подставляет путь в `my_ytd.service` (путь внутри
`$HOME` пишется через `%h`) и включает юнит (`enable --now`).

- Свой путь: `MY_YTD_BIN=/path/to/my_ytd scripts/install-systemd-unit.sh`.
- Статус и журнал: `systemctl --user status my_ytd.service`,
  `journalctl --user -u my_ytd.service -f`.
- Выключить: `systemctl --user disable --now my_ytd.service`.
- Проверить скрипт без systemd (только создать unit-файл):
  `MY_YTD_BIN=/path/to/my_ytd MY_YTD_SYSTEMCTL=true scripts/install-systemd-unit.sh`.
- Прокси в юните не задаётся: маршрут выбирает система (VPN уровня IP работает
  без прокси), а прокси приложения задаётся в настройках (`[network].proxy`).

### XDG autostart (без systemd)

Для окружений без systemd или если удобнее автозапуск рабочего стола:

```bash
scripts/install-xdg-autostart.sh
```

Скрипт ставит:

- `~/.local/share/applications/my_ytd.desktop` — пункт меню приложений;
- `~/.config/autostart/my_ytd.desktop` — автозапуск `my_ytd --hidden`;
- `~/.local/share/icons/hicolor/scalable/apps/my_ytd.svg` — иконку.

Бинарь ищется так же (`MY_YTD_BIN` → `PATH` → `~/.local/bin/my_ytd`).
Выключить автозапуск: удалить `~/.config/autostart/my_ytd.desktop`.

Не включай одновременно systemd-юнит и XDG-автозапуск — скрипты предупреждают
о дубле.

## Тесты и линтеры

```bash
# без графической сессии — под Xvfb
xvfb-run -a .venv/bin/python -m pytest tests/ -q

# в живой Wayland-сессии
WAYLAND_DISPLAY=wayland-1 XDG_RUNTIME_DIR=/run/user/1000 \
  .venv/bin/python -m pytest tests/ -q
```

UI-тестам нужен дисплей: без него они падают (SIGSEGV), поэтому в CI тесты
идут под Xvfb. Для Ubuntu/Debian поставь `xvfb` (`sudo apt install -y xvfb`).

Линтеры (в CI идут отдельным Nix-job'ом): `ruff check src tests`,
`ruff format --check src tests`, `shellcheck scripts/*.sh`.

Быстрый smoke установки (приложение должно прожить 5 секунд и завершиться по
SIGTERM с кодом 143, а не упасть на старте):

```bash
xvfb-run -a dbus-run-session -- timeout --preserve-status 5s .venv/bin/my_ytd --hidden
```

## Если что-то не работает

- `ModuleNotFoundError: No module named 'gi'` — venv создан без
  `--system-site-packages` или не установлены `python3-gi` /
  `python3-gobject`.
- **Буфер не реагирует** — проверь, что установлен `wl-paste` (Wayland) или
  `xclip`/`xsel` (X11), и что заданы `WAYLAND_DISPLAY` / `DISPLAY`; в журнале
  запуска ищи предупреждение «Мониторинг буфера обмена недоступен».
- **Нет уведомлений** — нужен демон уведомлений и сессионная D-Bus; выбор
  «Скачать / Только аудио / Пропустить» всё равно доступен в окне.
- **`yt-dlp` не найден** — поставь пакет в venv: `.venv/bin/pip install -U yt-dlp`
  (или проверь, что запускаешь `my_ytd` из того же venv).
- **Старая версия GTK/libadwaita** — приложение требует GTK ≥ 4.10 и
  libadwaita ≥ 1.4; обнови дистрибутив или поставь пакеты из backports.
