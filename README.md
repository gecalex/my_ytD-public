# my_ytD

Менеджер загрузок YouTube, Rutube и VK Видео с GTK4 GUI: следит за буфером обмена, качает видео/плейлисты через yt-dlp параллельно (2–5 потоков), показывает очередь и позволяет отменять загрузки. Настройки применяются без перезапуска.

## Установка

Поддерживается Linux (NixOS и дистрибутивы без Nix) и Windows 10/11 (MSYS2,
платформенный слой и установка описаны ниже и в
[docs/INSTALL-WINDOWS.md](docs/INSTALL-WINDOWS.md)).

### Ubuntu / Debian, Fedora, Arch (без Nix)

Нужны Python 3.11+, системные GTK 4.10+ и libadwaita 1.4+, `ffmpeg`, а также
`wl-clipboard` (Wayland) или `xclip`/`xsel` (X11). PyGObject и GTK ставятся из
дистрибутива, сам пакет — в venv с `--system-site-packages`:

```bash
git clone https://github.com/gecalex/my_ytD-public.git
cd my_ytD-public

python3 -m venv --system-site-packages .venv
.venv/bin/pip install -e .
.venv/bin/my_ytd
```

Команды установки зависимостей для Ubuntu 24.04+/Debian 13+, Fedora и Arch,
pipx, автозапуск (systemd user unit или XDG autostart), тесты и разбор проблем —
в [docs/INSTALL-LINUX.md](docs/INSTALL-LINUX.md).

### Windows 10/11 (MSYS2 UCRT64)

GTK4, libadwaita и PyGObject ставятся из MSYS2 (среда **UCRT64**), сам пакет —
в venv с `--system-site-packages`. В терминале MSYS2 UCRT64:

```bash
pacman -S --needed mingw-w64-ucrt-x86_64-python mingw-w64-ucrt-x86_64-python-pip \
  mingw-w64-ucrt-x86_64-python-gobject mingw-w64-ucrt-x86_64-gtk4 \
  mingw-w64-ucrt-x86_64-libadwaita mingw-w64-ucrt-x86_64-ffmpeg

git clone https://github.com/gecalex/my_ytD-public.git
cd my_ytD-public
python -m venv --system-site-packages .venv
.venv/bin/python.exe -m pip install -e .
.venv/bin/my_ytd.exe
```

Из ярлыка/меню/автозапуска запускай `.venv/bin/my_ytd-gui.exe` — GUI-вариант
без чёрного консольного окна; `my_ytd.exe` — консольный CLI. Чтобы запускать
из меню и автозапуска (вне терминала MSYS2), добавь
`C:\msys64\ucrt64\bin` в пользовательский `PATH`. Подробности — PATH,
буфер обмена, уведомления, автозапуск через реестр, тесты и честный список
«что проверено, а что нет» — в
[docs/INSTALL-WINDOWS.md](docs/INSTALL-WINDOWS.md).

### Nix / NixOS

```bash
nix profile install .#default
```

После установки запуск: `my_ytd`.

> **Обновление.** Flake ставится по URL, поэтому `nix profile install .#default`
> для уже установленного флейка молча печатает `already added` и оставляет старую
> сборку. Переустановить новую:
> ```bash
> nix profile remove my_ytD && nix profile install .#default
> systemctl --user restart my_ytd.service
> ```

## Home Manager

Flake отдаёт модуль `homeModules.default` (`programs.my_ytd`): пакет,
user-сервис `my_ytd.service` (`my_ytd --hidden`, привязан к `graphical-session.target`)
и опционально недельный smoke-таймер `my_ytd-smoke.timer`.

```nix
{
  inputs.my_ytD.url = "github:gecalex/my_ytD-public";
  inputs.my_ytD.inputs.nixpkgs.follows = "nixpkgs";

  # в home-профиле
  imports = [ inputs.my_ytD.homeModules.default ];
  programs.my_ytd = {
    enable = true;
    smoke.enable = true; # Пн 14:10; скрипт из packages.live-smoke
  };
}
```

- `programs.my_ytd.service.enable = false` — только пакет, без автозапуска.
- `programs.my_ytd.smoke.onCalendar` — расписание (`Mon 14:10` по умолчанию).
- `programs.my_ytd.package` и `programs.my_ytd.smoke.package` можно переопределить;
  по умолчанию берутся `packages.default` и `packages.live-smoke` этого flake.
- Конфиг `~/.config/my_ytd/config.toml` модулем **не** управляется: приложение само
  пишет его из окна настроек, а активация Home Manager перетирала бы правки из UI.

## Источники и сеть

| Источник | Ссылки | Транспорт |
|---|---|---|
| YouTube | `watch?v=…`, `youtu.be/…`, плейлисты | Нужен доступ к `www.youtube.com` (системный VPN или прокси из настроек) |
| Rutube | `/video/<id>`, `/shorts/<id>`, `/play/embed/<id>`, `/plst/<id>`, `/channel/<id>`, `/u/<ник>` | Напрямую, **VPN не нужен** |
| VK Видео | `video-<id>_<id>` (vk.com, vkvideo.ru, vk.ru), `clip-…`, `video_ext.php?…`, `?z=video-…`, `/playlist/…` | Напрямую, **VPN не нужен** |

- **Rutube работает без VPN.** Раннер всегда передаёт `--proxy` (значение из настроек или пустое), переменные окружения на загрузку не влияют. `/shorts/` нормализуется в `/video/` того же id (yt-dlp не знает shorts-форму). Live-стримы пока не принимаются (загрузка шла бы до конца эфира).
- **VK Видео** тоже качается напрямую, без `--impersonate`. Качество своё — `[vk].quality` (по умолчанию `1440p`, вкладка «VK Видео»). Плейлисты `/playlist/…` работают и подчиняются тумблеру «Скачивать плейлисты»; каналы `@name` пока **не** принимаются: экстрактор yt-dlp (проверено на 2026.08.19 и 2026.12.12) падает на них с «Unable to extract cursor data». Live (`live.vkvideo.ru`) и записи на стене не берутся.
- **Доступность источника** определяется по его цели (`Source.probe_url`), а не по конкретному VPN-клиенту. Пока `www.youtube.com` не отвечает, элемент ждёт в очереди (в строке очереди — «Ждёт сеть» или «Ждёт сеть: Rutube недоступен») и стартует сам, когда сеть/источник подняты.
- **Прокси** — необязательная опция `[network].proxy` (окно настроек). Пусто — прямое соединение через системную сеть/VPN; `HTTPS_PROXY` из окружения не используется.
- **Источники можно выключать** в `[sources]` (`youtube = true`, `rutube = true`, `vk = true`): выключенный источник не подхватывается ни из буфера, ни из CLI.
- **Плейлисты и каналы Rutube** (и плейлисты VK) подчиняются тумблеру «Скачивать плейлисты». Если он выключен, элемент останавливается с сообщением, а не тянет весь список: `--no-playlist` на Rutube yt-dlp игнорирует, а VK-плейлист без `--yes-playlist` не скачать как список.
- **Лимит плейлиста** — настройка «Лимит плейлиста» (`[youtube].playlist_limit`, по умолчанию `50`, `0` — без лимита): для плейлистов и каналов (включая Rutube и VK) yt-dlp получает `--playlist-end N`, чтобы канал с сотнями роликов не скачивался целиком неожиданно.

## Использование

- **Буфер обмена** — скопируй ссылку YouTube, Rutube или VK Видео. В Wayland приложение слушает `wl-paste --watch`, в X11 опрашивает `xclip`/`xsel`, в Windows читает Win32-буфер через `ctypes` (запасной путь — PowerShell `Get-Clipboard -Raw`). По умолчанию приложение не качает сразу, а спрашивает: уведомление с кнопками «Скачать», «Только аудио», «Пропустить», а в окне очереди — секция «Ожидают выбора» с теми же кнопками. Формат аудио берётся из настроек `[audio]`. Пока ссылка не решена, повторная копия не создаёт дубликат; уже скачанную ссылку можно скачать снова как аудио — оно сохраняется отдельным файлом с суффиксом ` [audio]` и не затирает видео.
- **Качать сразу** — переключатель в «Настройках» (`[clipboard].auto_download = true`): ссылки из буфера уходят в очередь без вопроса, как раньше.
- Кнопки в уведомлении работают только у демона уведомлений с поддержкой действий; если их нет, тот же выбор доступен в окне. На Windows тост показывается встроенным бэкендом GLib без кнопок — в теле уведомления подсказка, выбор делается в окне.
- **CLI:**
  - `my_ytd <url>` — стартует и добавляет ссылку поддерживаемого источника в очередь (single-instance: при запущенном приложении ссылка уходит в его очередь; на Windows для этого именованный мьютекс и файловый inbox в `%APPDATA%\my_ytd\ipc`, на Linux — D-Bus GApplication).
  - `my_ytd --hidden` — запуск без окна (используется демоном systemd).
  - `my_ytd --settings` — открыть окно на вкладке «Настройки» (то же делает хоткей).
- **Хоткей** `Mod+Shift+O` — открыть настройки поверх всего (Niri).
- **Понятные ошибки и история** — при сбое в строке очереди виден хвост вывода yt-dlp (несколько значимых строк, прогресс отброшен; полный текст — в подсказке при наведении). Если YouTube отвечает «Sign in to confirm you're not a bot», сообщение начинается с подсказки проверить VPN/прокси и повторить. Вкладка «История» хранит последние 50 завершённых и упавших загрузок (`~/.config/my_ytd/history.json`, в Windows — `%APPDATA%\my_ytd\history.json`), переживает перезапуск; у каждой записи есть «Повторить» (вернуть ссылку в очередь с тем же названием, режимом и источником; если ссылка уже в работе — не дублируется) и «Удалить», плюс кнопка «Очистить историю».
- **Очередь** — у упавшего или отменённого элемента есть кнопка «Повторить» (сбрасывает ошибку и прогресс, загрузка перезапускается); кнопка «Убрать завершённые» очищает список от готовых, упавших и отменённых (история при этом сохраняется).
- **Открыть папку** — у готового элемента очереди и у записей истории с путём есть кнопка, открывающая папку загрузок: по умолчанию yazi в новом окне kitty (`kitty --directory <папка> yazi`), иначе xdg-open; в Windows — `explorer <папка>`. Переопределяется настройкой «Команда открытия папки» / `general.open_folder_command` (`{path}` — папка; без него путь дописывается последним аргументом).
- **Аудиодорожка.** Если у видео есть русская дорожка (`language=ru`, например дубляж), она качается первой. Если её нет, берётся дорожка по умолчанию (обычно оригинал).
- **Аудио-режим на Rutube** тянет видео и извлекает дорожку: отдельных аудиопотоков Rutube не отдаёт, так что это трафик, а не мгновенный mp3. Чтобы не качать 1080p/1440p ради mp3, берётся лучший поток не выше 360p (`bestaudio/best[height<=360]/worst`). Файлы аудио-режима получают суффикс ` [audio]` перед расширением (`Ролик [audio].mp3`), поэтому уже скачанное видео с тем же названием остаётся на месте; в UI и уведомлениях суффикс не показывается.
- **Аудио-режим на VK** качает только аудиопоток (`bestaudio/best`): VK отдаёт отдельные дорожки m4a/opus, видео целиком не скачивается.

## Автозапуск (systemd user unit, XDG autostart или реестр Windows)

Юнит запускает `my_ytd --hidden` и привязан к `graphical-session.target` — только внутри графической сессии. Прокси в юните не задаётся: маршрут выбирает система (VPN), а прокси приложения настраивается в `[network].proxy`.

### systemd user unit

```bash
scripts/install-systemd-unit.sh
```

Скрипт находит бинарь (`MY_YTD_BIN` → `PATH` → `~/.local/bin/my_ytd`),
подставляет путь в `my_ytd.service` (путь внутри `$HOME` — через `%h`) и
включает юнит. Другой путь: `MY_YTD_BIN=/path/to/my_ytd scripts/install-systemd-unit.sh`;
проверить скрипт без systemd: `MY_YTD_SYSTEMCTL=true`.

- Фактический юнит: `systemctl --user cat my_ytd.service`; статус: `systemctl --user status my_ytd.service`.
- Если приложение лежит в нестандартном месте, путь можно переопределить через drop-in:
  ```bash
  systemctl --user edit my_ytd.service
  ```
  ```ini
  [Service]
  ExecStart=
  ExecStart=/path/to/custom/bin/my_ytd
  ```
- На NixOS с Home Manager юнит задаёт модуль `programs.my_ytd` (`ExecStart` из пакета flake) — запускать скрипт не нужно.

### XDG autostart (без systemd)

```bash
scripts/install-xdg-autostart.sh
```

Ставит пункт меню (`~/.local/share/applications/my_ytd.desktop`), автозапуск
`my_ytd --hidden` (`~/.config/autostart/my_ytd.desktop`) и иконку
`~/.local/share/icons/hicolor/scalable/apps/my_ytd.svg`. Бинарь ищется так же.
Выключить автозапуск: удалить `~/.config/autostart/my_ytd.desktop`. Не включай
systemd-юнит и XDG-автозапуск одновременно — скрипты предупреждают о дубле.

### Windows (HKCU Run)

В терминале MSYS2 UCRT64 или PowerShell:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install-windows-autostart.ps1
```

Скрипт прописывает `"<путь к my_ytd.exe>" --hidden` в
`HKCU:\Software\Microsoft\Windows\CurrentVersion\Run` (значение `my_ytD`).
Бинарь ищется так: `MY_YTD_BIN`/`-BinaryPath` → `my_ytd` в `PATH` →
`%USERPROFILE%\.local\bin\my_ytd.exe`. Выключить: `-Remove`; посмотреть без
изменений: `-DryRun`. Чтобы автозапуск нашёл GTK/PyGObject, добавь
`C:\msys64\ucrt64\bin` в пользовательский `PATH` — подробнее в
[docs/INSTALL-WINDOWS.md](docs/INSTALL-WINDOWS.md).

## Релизы

- Версия пакета — `version` в [flake.nix](flake.nix) и [pyproject.toml](pyproject.toml); история изменений — [CHANGELOG.md](CHANGELOG.md).
- Тег `vX.Y.Z` ставится на зелёный `main`. Workflow [.github/workflows/release.yml](.github/workflows/release.yml) сверяет тег с версией, гоняет pytest под Xvfb и `nix build`, затем публикует GitHub Release с заметками из CHANGELOG.
- Текущий релиз: [v0.7.1](https://github.com/gecalex/my_ytD-public/releases/tag/v0.7.1).

## Живой smoke и обновление зависимостей

`scripts/live-smoke.sh` проверяет то, что не ловят моки: доступность YouTube/Rutube/VK и извлечение метаданных yt-dlp по эталонной ссылке каждого источника (без скачивания). Маршрут — как у приложения: `[network].proxy` из конфига (пусто = системная сеть/VPN); переопределяется `MY_YTD_SMOKE_PROXY`.

```bash
nix develop -c bash scripts/live-smoke.sh
```

Еженедельный таймер (Пн 14:10, лог в journal, уведомление только при ошибке) — императивно:

```bash
scripts/install-smoke-timer.sh
systemctl --user list-timers my_ytd-smoke.timer
journalctl --user -u my_ytd-smoke.service -n 20 --no-pager
```

- С Home Manager тот же таймер ставится опцией `programs.my_ytd.smoke.enable = true`;
  сервис запускает store-скрипт `my_ytd-live-smoke` из `packages.live-smoke`
  (без `nix develop` и рабочего дерева).
- Разовая проверка без devShell: `nix run .#live-smoke` (или `nix develop -c bash scripts/live-smoke.sh`).
- Эталонные ссылки по умолчанию: YouTube `jNQXAC9IVRw`, Rutube `d0cf835a…`, VK `video-51812607_171445436`; переопределяются `MY_YTD_SMOKE_YOUTUBE_URL` / `MY_YTD_SMOKE_RUTUBE_URL` / `MY_YTD_SMOKE_VK_URL`.
- [.github/workflows/flake-update.yml](.github/workflows/flake-update.yml) по понедельникам (10:23 UTC) запускает `nix flake update`, тесты и сборку; если `flake.lock` изменился — открывает или обновляет PR `deps/flake-lock`. Проверки уже выполнены в том же run до создания PR; мержить только после зелёного run (и зелёного CI на PR, если GitHub его запустил). После мержа CI отрабатывает на `main`.
- Для создания PR workflow нужны права: в настройках репозитория включено «Allow GitHub Actions to create and approve pull requests».

## Разработка

### Nix

```bash
nix develop
WAYLAND_DISPLAY=wayland-1 XDG_RUNTIME_DIR=/run/user/1000 \
  nix develop -c python3 -m pytest tests/ -q
```

### Без Nix (venv)

```bash
python3 -m venv --system-site-packages .venv
.venv/bin/pip install -e '.[dev]'
.venv/bin/python -m pytest tests/ -q                 # в живой Wayland-сессии
xvfb-run -a .venv/bin/python -m pytest tests/ -q     # без дисплея, как в CI
```

- UI-тесты (`tests/test_queue_ui.py`, `tests/test_config_sources.py`) инстанцируют GTK-виджеты и **без дисплея падают SIGSEGV** — поэтому прогон идёт с `WAYLAND_DISPLAY`/`XDG_RUNTIME_DIR` из живой сессии или под Xvfb.
- Без живой сессии (Xvfb, так гоняет CI): `nix develop -c xvfb-run -a python3 -m pytest tests/ -q` — 30.12.2026: 500 тестов (487 passed, 13 skipped: 6 — тесты автозапуска Windows требуют PowerShell, 7 — windows-only интеграционные `test_windows_integration.py`; на `windows-latest` они выполняются).
- CI — [`.github/workflows/ci.yml`](.github/workflows/ci.yml): на push/PR в `main` (кроме docs и markdown):
  - Nix-job: линтеры (ruff + shellcheck), pytest под Xvfb, проверка flake-выходов (`nix flake check --no-build`, eval `homeModules.default`) и сборка `packages.default` + `packages.live-smoke`;
  - `linux-no-nix`: Ubuntu 24.04 (системные GTK4/libadwaita/PyGObject, venv с `--system-site-packages`, `pip install -e '.[dev]'`), pytest под Xvfb и smoke-запуск `my_ytd --hidden` под Xvfb; при возможности — другие версии Python (см. матрицу в workflow);
  - `windows-non-ui`: `windows-latest`, системный Python, venv и `pip install -e '.[dev]'`, не-GUI тесты платформенного слоя Windows (без GTK) — буфер/пути/opener/один экземпляр/автозапуск/CLI/упаковка;
  - `windows-msys2`: `windows-latest` + MSYS2 UCRT64 (`msys2/setup-msys2` v2.35.0): python/pip/python-gobject/gtk4/libadwaita/ffmpeg/ca-certificates, venv с `--system-site-packages`, `pip install -e '.[dev]'`, проверка импорта Gtk 4.0/Adw 1, не-UI тесты + windows-only интеграционные (`test_windows_integration.py`), discovery-шаг (`continue-on-error`): GTK-тесты `test_instance_inbox`/`test_clipboard_polling` и smoke `my_ytd --hidden`.
- Линтеры (входят в devShell, в CI идут до тестов): `nix develop -c ruff check src tests`, `nix develop -c ruff format --check src tests`, `nix develop -c shellcheck scripts/*.sh`; правила ruff — в `ruff.toml`.

## Лицензия

MIT — см. [LICENSE](LICENSE). Проект распространяется «как есть», без гарантий.
