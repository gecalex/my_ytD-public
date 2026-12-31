import os
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "install-windows-autostart.ps1"
POWERSHELL = shutil.which("pwsh") or shutil.which("powershell")

pytestmark = pytest.mark.skipif(
    POWERSHELL is None, reason="PowerShell (pwsh/powershell) не установлен"
)

RUN_KEY = r"HKCU:\Software\Microsoft\Windows\CurrentVersion\Run"


def _run(*args, env=None, timeout=90):
    command = [POWERSHELL, "-NoProfile", "-NonInteractive"]
    if sys.platform == "win32":
        # На Linux pwsh не принимает -ExecutionPolicy; на Windows — обязателен,
        # чтобы обойти политику запуска скриптов.
        command += ["-ExecutionPolicy", "Bypass"]
    command += ["-File", str(SCRIPT), *args]
    return subprocess.run(
        command,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        timeout=timeout,
    )


def _ps(command, timeout=90):
    args = [POWERSHELL, "-NoProfile", "-NonInteractive"]
    if sys.platform == "win32":
        args += ["-ExecutionPolicy", "Bypass"]
    args += ["-Command", command]
    return subprocess.run(
        args,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )


def test_script_is_utf8_with_bom_and_has_expected_defaults():
    raw = SCRIPT.read_bytes()

    assert raw.startswith(b"\xef\xbb\xbf")  # Windows PowerShell 5.1 читает BOM
    text = raw.decode("utf-8-sig")
    assert "param(" in text
    assert RUN_KEY in text
    assert "--hidden" in text
    assert "$env:MY_YTD_BIN" in text
    assert "$ValueName = 'my_ytD'" in text
    assert "my_ytd-gui" in text


def test_dry_run_prints_command_and_changes_nothing(tmp_path):
    binary = tmp_path / "my_ytD test.exe"
    binary.write_text("", encoding="utf-8")

    result = _run("-BinaryPath", str(binary), "-DryRun")

    assert result.returncode == 0, result.stderr
    assert "DryRun:" in result.stdout
    assert "--hidden" in result.stdout
    assert "my_ytD" in result.stdout
    assert binary.name in result.stdout


def test_dry_run_uses_my_ytd_bin_env(tmp_path):
    binary = tmp_path / "my_ytd.exe"
    binary.write_text("", encoding="utf-8")
    env = {**os.environ, "MY_YTD_BIN": str(binary)}

    result = _run("-DryRun", env=env)

    assert result.returncode == 0, result.stderr
    assert binary.name in result.stdout
    assert "--hidden" in result.stdout


def test_dry_run_missing_binary_fails(tmp_path):
    result = _run("-BinaryPath", str(tmp_path / "missing.exe"), "-DryRun")

    assert result.returncode != 0
    assert "не найден" in (result.stdout + result.stderr)


def test_dry_run_prefers_gui_twin_beside_console_exe(tmp_path):
    console = tmp_path / "my_ytd.exe"
    console.write_text("", encoding="utf-8")
    gui = tmp_path / "my_ytd-gui.exe"
    gui.write_text("", encoding="utf-8")

    result = _run("-BinaryPath", str(console), "-DryRun")

    assert result.returncode == 0, result.stderr
    assert "my_ytd-gui.exe" in result.stdout
    assert "--hidden" in result.stdout


def test_dry_run_accepts_gui_binary_directly(tmp_path):
    gui = tmp_path / "my_ytd-gui.exe"
    gui.write_text("", encoding="utf-8")

    result = _run("-BinaryPath", str(gui), "-DryRun")

    assert result.returncode == 0, result.stderr
    assert "my_ytd-gui.exe" in result.stdout
    assert "--hidden" in result.stdout


def test_remove_dry_run_does_not_need_binary():
    result = _run("-Remove", "-DryRun")

    assert result.returncode == 0, result.stderr
    assert "DryRun: удалить 'my_ytD'" in result.stdout


@pytest.mark.skipif(
    sys.platform != "win32", reason="реестр HKCU доступен только в Windows"
)
def test_registry_install_and_remove_roundtrip(tmp_path):
    binary = (tmp_path / "my_ytD test.exe").resolve()
    binary.write_text("", encoding="utf-8")
    key = rf"HKCU:\Software\my_ytD-test-{os.getpid()}-{uuid.uuid4().hex[:8]}"

    try:
        installed = _run("-BinaryPath", str(binary), "-RegistryKey", key)
        assert installed.returncode == 0, installed.stderr
        assert "Автозапуск установлен" in installed.stdout

        value = _ps(
            f"(Get-ItemProperty -Path '{key}' -Name 'my_ytD').'my_ytD'"
        ).stdout.strip()
        assert value.startswith('"') and value.endswith('" --hidden')
        value_path = value[1 : -len('" --hidden')]
        assert os.path.normcase(value_path) == os.path.normcase(str(binary))

        removed = _run("-Remove", "-RegistryKey", key)
        assert removed.returncode == 0, removed.stderr
        assert "Автозапуск удалён" in removed.stdout

        gone = _ps(
            f"if (Get-ItemProperty -Path '{key}' -Name 'my_ytD' "
            "-ErrorAction SilentlyContinue) { 'yes' } else { 'no' }"
        ).stdout.strip()
        assert gone == "no"

        again = _run("-Remove", "-RegistryKey", key)
        assert again.returncode == 0, again.stderr
        assert "нет в" in again.stdout
    finally:
        _ps(f"Remove-Item -Path '{key}' -Recurse -Force -ErrorAction SilentlyContinue")
