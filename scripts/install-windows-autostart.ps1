<#
.SYNOPSIS
    Автозапуск my_ytD в Windows через реестр (HKCU Run).

.DESCRIPTION
    Прописывает "my_ytd.exe --hidden" в HKCU:\Software\Microsoft\Windows\CurrentVersion\Run,
    чтобы приложение стартовало свёрнутым вместе с сессией пользователя.
    Права администратора не нужны: используется только ветка текущего пользователя.

.PARAMETER BinaryPath
    Путь к my_ytd.exe. По умолчанию берётся MY_YTD_BIN, затем my_ytd из PATH,
    затем %USERPROFILE%\.local\bin\my_ytd.exe.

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
        return (Resolve-Path -LiteralPath $Hint).Path
    }

    $command = Get-Command my_ytd -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($command) {
        return $command.Source
    }

    $local = Join-Path $env:USERPROFILE '.local\bin\my_ytd.exe'
    if (Test-Path -LiteralPath $local -PathType Leaf) {
        return $local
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
