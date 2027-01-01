# Установка на Windows (MSYS2 UCRT64)

my_ytD собирается и на Windows 10/11 (x64): GTK4, libadwaita и PyGObject
берутся из MSYS2, сам пакет ставится из репозитория в venv с
`--system-site-packages`.

> **Что проверено, а что нет.** В CI на Windows есть два job'а: `windows-non-ui`
> (не-GUI часть на системном Python — пути `%APPDATA%`, выбор способа чтения
> буфера, уведомления через Gio-заглушку, один экземпляр, автозапуск через
> PowerShell в тестовый ключ HKCU, открытие папки `explorer`, CLI, упаковка) и
> `windows-msys2` (реальный Python и GTK4/PyGObject из MSYS2 UCRT64: импорт
> Gtk 4.0/Adw 1, те же не-UI тесты + windows-only интеграционные
> `test_windows_integration.py` с реальным Win32-буфером, именованным мьютексом
> и `%APPDATA%`; отдельный discovery-шаг для GTK-тестов и smoke `my_ytd --hidden`
> без блокировки job'а). **Оба job'а прошли на GitHub 31.12.2026** (CI
> `52984648724`: 6/6 джоб зелёные, у `windows-msys2` зелёные все шаги — GTK
> import, тесты, GTK discovery/smoke). **Сборка и запуск GUI под MSYS2 на
> настоящей Windows проверены на VM с Windows 11 (01.01.2027, 0.7.2 + правка
> 0.7.3):** установка с нуля, запуск из Run (`my_ytd-gui.exe --hidden`, `my_ytd.exe <url>`), буфер обмена
> (Win32-чтение, «Ожидают выбора»), тост выбора через Windows-бэкенд GLib, загрузка
> Rutube (mp4 7 МБ, кириллица в имени), «Открыть папку» (Explorer), история/конфиг в
> `%APPDATA%\my_ytd`, один экземпляр (мьютекс + inbox, битый JSON), закрытие окна,
> установка/удаление автозапуска через `-DryRun`/`-Remove` в HKCU Run. Не проверены:
> старт автозапуска при входе в Windows, VK/YouTube, тосты старта/завершения.
> Найденный в VM дефект — чёрные консольные окна дочерних процессов при запуске без
> консоли (yt-dlp, curl, PowerShell) — исправлен в 0.7.3
> (`platform.no_window_kwargs()`, CHANGELOG `[0.7.3]`).

## 1. MSYS2

Установи [MSYS2](https://www.msys2.org/) в `C:\msys64` (путь по умолчанию) и
открой терминал **MSYS2 UCRT64** из меню «MSYS2» или файла
`C:\msys64\ucrt64.exe`.

GUI-стек GTK4/libadwaita/PyGObject в MSYS2 собран для среды **UCRT64** (также
есть CLANG64); в старых инструкциях встречается среда MINGW64 — в ней этих
пакетов сейчас нет, поэтому используется UCRT64.

## 2. Пакеты

В терминале MSYS2 UCRT64:

```bash
pacman -Syu
pacman -S --needed \
  mingw-w64-ucrt-x86_64-python \
  mingw-w64-ucrt-x86_64-python-pip \
  mingw-w64-ucrt-x86_64-python-gobject \
  mingw-w64-ucrt-x86_64-gtk4 \
  mingw-w64-ucrt-x86_64-libadwaita \
  mingw-w64-ucrt-x86_64-ffmpeg
```

- `python-gobject` даёт `gi` (PyGObject), `gtk4` и `libadwaita` — библиотеки,
  DLL и typelib'ы GTK4/Adw;
- `ffmpeg` нужен yt-dlp для слияния видео и звука и для аудио-режима;
- `yt-dlp` и `tomli-w` приедут из pip при установке пакета;
- если имя пакета в твоей версии MSYS2 отличается, найди его:
  `pacman -Ss gtk4`, `pacman -Ss pygobject`, `pacman -Ss libadwaita`.

## 3. Код и установка

```bash
git clone https://github.com/gecalex/my_ytD-public.git
cd my_ytD-public

python -m venv --system-site-packages .venv
.venv/bin/python.exe -m pip install -e .
```

`--system-site-packages` обязателен: PyGObject, GTK4 и libadwaita берутся из
MSYS2, а не собираются pip'ом (готовых колёс PyGObject для Windows нет).

В venv, созданном MSYS2 UCRT64 (Python 3.14), скрипты лежат в `.venv/bin/` —
как в POSIX-раскладке, а не в `.venv/Scripts/` (так бывает с python.org и
`windows-latest`). Если у тебя другая версия Python и каталога `bin` нет,
ищи `Scripts`.

## 4. Запуск

Из терминала MSYS2 UCRT64:

```bash
.venv/bin/my_ytd.exe
```

Для запуска из меню «Пуск», ярлыка или автозапуска используй GUI-вариант
`.venv/bin/my_ytd-gui.exe`: setuptools делает его через pythonw, поэтому
чёрного консольного окна нет. `my_ytd.exe` — консольный CLI (`--help`,
`<url>`, `--hidden`, `--settings`), он остаётся для терминала и скриптов.

Чтобы запускать приложение из меню «Пуск», ярлыка или автозапуска (не из
терминала MSYS2), добавь в **пользовательский** `PATH` каталог
`C:\msys64\ucrt64\bin` — оттуда загружаются DLL GTK/PyGObject. Проверить без
перезагрузки можно из PowerShell:

```powershell
$env:Path = "C:\msys64\ucrt64\bin;" + $env:Path
C:\msys64\ucrt64\bin\python.exe --version
```

Пути к бинарям — `<папка проекта>\.venv\bin\my_ytd-gui.exe` (запуск без
консоли) и `<папка проекта>\.venv\bin\my_ytd.exe` (CLI); их же принимает
автозапуск (`-BinaryPath`) и `MY_YTD_BIN`.

Если `gi` не находится, запускай именно из **MSYS2 UCRT64**, а не из обычной
PowerShell/CMD: пакеты `mingw-w64-ucrt-x86_64-*` видны только среде UCRT64.

## Что работает на Windows

| Возможность | Windows |
|---|---|
| Буфер обмена | читается через Win32 API (`ctypes`), без запуска внешних программ; если Win32 API недоступен — запасной путь PowerShell `Get-Clipboard -Raw` |
| Уведомления | через встроенный Windows-бэкенд GLib (`Gio.Notification` → тост в области уведомлений); кнопок действий в тосте нет — приходит уведомление с подсказкой, а выбор «Скачать / Только аудио / Пропустить» доступен в окне на вкладке очереди |
| Открытие папки | `explorer <папка>`; своя команда — настройка `general.open_folder_command` |
| Конфиг и история | `%APPDATA%\my_ytd\config.toml` и `%APPDATA%\my_ytd\history.json` |
| Загрузки | по умолчанию `%USERPROFILE%\Downloads\my_ytD\` (как и на Linux — `~/Downloads/my_ytD/`) |
| Один экземпляр | именованный мьютекс `Local\my_ytD-single-instance`; второй запуск с `my_ytd.exe <url>` / `--settings` передаёт аргументы работающему экземпляру через `%APPDATA%\my_ytd\ipc` и выходит |
| CLI | `my_ytd.exe <url>`, `--hidden`, `--settings` — как на Linux |
| Запуск без консоли | `my_ytd-gui.exe` (pythonw, `[project.gui-scripts]`) — для ярлыка, меню «Пуск» и автозапуска: чёрного консольного окна нет |
| Автозапуск | реестр `HKCU\Software\Microsoft\Windows\CurrentVersion\Run` (см. ниже) |

Если ни Win32 API, ни PowerShell недоступны, монитор буфера не запускается —
приложение работает, а в журнал пишется предупреждение.

## Автозапуск (HKCU Run)

Из терминала MSYS2 UCRT64 (или PowerShell с путём к бинарю):

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install-windows-autostart.ps1
```

Скрипт прописывает значение `my_ytD`
`"<путь к my_ytd-gui.exe>" --hidden` в
`HKCU:\Software\Microsoft\Windows\CurrentVersion\Run` — права администратора
не нужны. Путь к бинарю ищется так: `MY_YTD_BIN` / `-BinaryPath` →
`my_ytd-gui` в `PATH` → `my_ytd` в `PATH` →
`%USERPROFILE%\.local\bin\my_ytd-gui.exe` → `%USERPROFILE%\.local\bin\my_ytd.exe`.
Если передан консольный `my_ytd.exe`, а рядом (в `.venv\bin`) есть
`my_ytd-gui.exe`, скрипт берёт GUI-близнеца — автозапуск без чёрного окна.

```powershell
# посмотреть, что будет сделано, ничего не меняя
powershell -ExecutionPolicy Bypass -File scripts\install-windows-autostart.ps1 -DryRun

# указать путь явно
powershell -ExecutionPolicy Bypass -File scripts\install-windows-autostart.ps1 -BinaryPath "C:\msys64\home\me\my_ytD-public\.venv\bin\my_ytd-gui.exe"

# выключить автозапуск
powershell -ExecutionPolicy Bypass -File scripts\install-windows-autostart.ps1 -Remove
```

Чтобы автозапуск (и запуск из меню) нашёл GTK/PyGObject, в пользовательском
`PATH` должен быть `C:\msys64\ucrt64\bin`; проверка — перезайти в сессию
Windows после добавления PATH.

Другой способ — ярлык в папке автозагрузки
`%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup` со ссылкой на
`my_ytd-gui.exe --hidden`; скрипт выше делает то же самое через реестр.

## Тесты на Windows

```bash
python -m venv .venv
.venv/bin/pip.exe install -e ".[dev]"
.venv/bin/python.exe -m pytest -q \
  tests/test_platform.py tests/test_packaging.py tests/test_folder_opener.py \
  tests/test_single_instance.py tests/test_cli.py tests/test_gtk_env.py \
  tests/test_sources.py tests/test_windows_autostart.py \
  tests/test_windows_integration.py
```

Это не-GUI набор (его же гоняет CI-job `windows-non-ui` на `windows-latest`,
а в `windows-msys2` — вместе с GTK4 из MSYS2 UCRT64): платформенный слой, пути,
открытие папки, один экземпляр, автозапуск, CLI, упаковка и windows-only
интеграционные `test_windows_integration.py` (реальный Win32-буфер, мьютекс,
`%APPDATA%`; на Linux они пропускаются). Job `windows-msys2` дополнительно
проверяет импорт Gtk 4.0/Adw 1, а в отдельном discovery-шаге
(`continue-on-error`) запускает GTK-тесты `test_instance_inbox`/
`test_clipboard_polling` и smoke `my_ytd --hidden`. Тесты с GTK-виджетами и
Gio-приложением требуют установленных GTK4/libadwaita/PyGObject и дисплея —
в обязательную часть CI на Windows они не входят.

## Обновление и удаление

```bash
cd my_ytD-public
git pull
.venv/bin/python.exe -m pip install -e .
```

Автозапуск выключается `-Remove`; удалить приложение — удалить папку проекта
(и значение `my_ytD` из `Run`, если автозапуск включался).

## Если что-то не работает

- **`ModuleNotFoundError: No module named 'gi'`** — запущено не из MSYS2
  UCRT64 или не установлен `mingw-w64-ucrt-x86_64-python-gobject`; venv должен
  быть создан с `--system-site-packages`.
- **Не находится DLL GTK/PyGObject при запуске из меню** — добавь
  `C:\msys64\ucrt64\bin` в пользовательский `PATH`.
- **Не появляются уведомления** — проверь «Фокус внимания»/«Не беспокоить» и
  разрешение уведомлений для Python/приложения в параметрах Windows; toast
  показывается без кнопок действий.
- **`yt_dlp`/`ffmpeg` не найдены** — установи `mingw-w64-ucrt-x86_64-ffmpeg` и
  переустанови пакет (`pip install -e .` подтянет `yt-dlp`); `yt-dlp` также
  ищется в `PATH`.
- **Буфер обмена не читается** — убедись, что приложение запущено из UCRT64
  (Win32 API доступен обычному Python на Windows; запасной путь — PowerShell
  `powershell`/`pwsh` в `PATH`).
