<#
.SYNOPSIS
    Автозапуск my_ytD в Windows через реестр (HKCU Run).

.DESCRIPTION
    Прописывает "<путь> --hidden" в HKCU:\Software\Microsoft\Windows\CurrentVersion\Run,
    чтобы приложение стартовало свёрнутым вместе с сессией пользователя.
    Права администратора не нужны: используется только ветка текущего пользователя.

    Для автозапуска предпочитается GUI-экземпляр my_ytd-gui.exe (pythonw, без
    чёрного консольного окна); если передан консольный my_ytd.exe, а рядом есть
    my_ytd-gui.exe — берётся он. Консольный my_ytd.exe остаётся для CLI.

.PARAMETER BinaryPath
    Путь к my_ytd-gui.exe или my_ytd.exe. По умолчанию берётся MY_YTD_BIN, затем
    my_ytd-gui из PATH, затем my_ytd из PATH, затем
    %USERPROFILE%\.local\bin\my_ytd-gui.exe (и .exe-вариант my_ytd.exe).

.PARAMETER RegistryKey
    Ключ реестра для значения. По умолчанию HKCU:\Software\Microsoft\Windows\CurrentVersion\Run.

.PARAMETER ValueName
    Имя значения в ключе. По умолчанию my_ytD.

.PARAMETER Remove
    Удалить значение автозапуска (идемпотентно).

.PARAMETER DryRun
    Показать, что будет сделано, и ничего не менять.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\install-windows-autostart.ps1

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\install-windows-autostart.ps1 -Remove
#>
param(
    [string]$BinaryPath = $env:MY_YTD_BIN,
    [string]$RegistryKey = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run',
    [string]$ValueName = 'my_ytD',
    [switch]$Remove,
    [switch]$DryRun
)

$ErrorActionPreference = 'Stop'

# При перенаправлении вывода PowerShell 5.1 кодирует stdout/stderr в кодировке
# консоли (OEM): русские сообщения превращаются в '?'. Скрипт и его тесты
# ожидают UTF-8, поэтому переключаем кодировку явно (в pwsh 7 она уже UTF-8).
try {
    [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
}
catch {
    # Без консоли (GUI-хост, некоторые оболочки) — не критично, печатаем как есть.
}

function Resolve-MyYtdBinary {
    param([string]$Hint)

    if ($Hint) {
        if (-not (Test-Path -LiteralPath $Hint -PathType Leaf)) {
            throw "MY_YTD_BIN/BinaryPath не найден: $Hint"
        }
        $resolved = (Resolve-Path -LiteralPath $Hint).Path
        # Консольный my_ytd.exe при автозапуске мигает чёрным окном. Если рядом
        # (в том же каталоге venv) есть GUI-близнец my_ytd-gui.exe от setuptools —
        # запускаем его, даже когда явно указан путь к консольному my_ytd.exe.
        if ((Split-Path -Leaf $resolved) -ieq 'my_ytd.exe') {
            $gui = Join-Path (Split-Path -Parent $resolved) 'my_ytd-gui.exe'
            if (Test-Path -LiteralPath $gui -PathType Leaf) {
                return $gui
            }
        }
        return $resolved
    }

    foreach ($name in @('my_ytd-gui', 'my_ytd')) {
        $command = Get-Command $name -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($command) {
            return $command.Source
        }
    }

    foreach ($file in @('my_ytd-gui.exe', 'my_ytd.exe')) {
        $local = Join-Path $env:USERPROFILE ".local\bin\$file"
        if (Test-Path -LiteralPath $local -PathType Leaf) {
            return $local
        }
    }

    throw "my_ytd не найден: установи приложение (см. docs/INSTALL-WINDOWS.md) или задай MY_YTD_BIN/BinaryPath"
}

if ($Remove) {
    if ($DryRun) {
        Write-Output "DryRun: удалить '$ValueName' из $RegistryKey"
        exit 0
    }
    $existing = Get-ItemProperty -Path $RegistryKey -Name $ValueName -ErrorAction SilentlyContinue
    if ($null -ne $existing) {
        Remove-ItemProperty -Path $RegistryKey -Name $ValueName
        Write-Output "Автозапуск удалён: $ValueName ($RegistryKey)"
    }
    else {
        Write-Output "Автозапуска '$ValueName' нет в $RegistryKey"
    }
    exit 0
}

$binary = Resolve-MyYtdBinary -Hint $BinaryPath
$commandLine = '"' + $binary + '" --hidden'

if ($DryRun) {
    Write-Output "DryRun: $RegistryKey\$ValueName = $commandLine"
    exit 0
}

if (-not (Test-Path -Path $RegistryKey)) {
    New-Item -Path $RegistryKey -Force | Out-Null
}
Set-ItemProperty -Path $RegistryKey -Name $ValueName -Value $commandLine
Write-Output "Автозапуск установлен: $RegistryKey\$ValueName = $commandLine"
