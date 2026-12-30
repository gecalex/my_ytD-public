import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BASH = shutil.which("bash")

# Скрипты install-*.sh — Linux/XDG (bash, systemd, .desktop); на Windows они не
# запускаются, там свой автозапуск через HKCU Run (test_windows_autostart.py).
pytestmark = pytest.mark.skipif(
    BASH is None or sys.platform == "win32",
    reason="Linux-скрипты автозапуска требуют bash/POSIX",
)


def _tools_dir(tmp_path, *names):
    """Собрать PATH только из нужных утилит, без установленного my_ytd."""
    bin_dir = tmp_path / "tools"
    bin_dir.mkdir(exist_ok=True)
    for name in names:
        src = shutil.which(name)
        assert src is not None, f"{name} not found in PATH"
        target = bin_dir / name
        if not target.exists():
            target.symlink_to(src)
    return str(bin_dir)


def _fake_bin(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\nexit 0\n")
    path.chmod(0o755)
    return path


def _run(script, home, tmp_path, *, path_tools, binary=None, extra=None):
    env = {
        "HOME": str(home),
        "XDG_CONFIG_HOME": str(home / "config"),
        "XDG_DATA_HOME": str(home / "data"),
        "PATH": path_tools,
        "LANG": "C.UTF-8",
    }
    if binary is not None:
        env["MY_YTD_BIN"] = str(binary)
    env.update(extra or {})
    return subprocess.run(
        [BASH, str(ROOT / "scripts" / script)],
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )


SYSTEMD_TOOLS = ("dirname", "mkdir", "sed", "head", "true")
XDG_TOOLS = ("dirname", "mkdir", "sed", "install")


def test_service_template_is_os_independent():
    template = (ROOT / "my_ytd.service").read_text(encoding="utf-8")

    exec_lines = [
        line for line in template.splitlines() if line.startswith("ExecStart=")
    ]
    assert exec_lines == ["ExecStart=@MY_YTD_BIN@ --hidden"]
    assert ".nix-profile" not in template


def test_install_systemd_unit_substitutes_home_binary(tmp_path):
    home = tmp_path / "home"
    binary = _fake_bin(home / "bin" / "my_ytd")
    tools = _tools_dir(tmp_path, *SYSTEMD_TOOLS)

    result = _run(
        "install-systemd-unit.sh",
        home,
        tmp_path,
        path_tools=tools,
        binary=binary,
        extra={"MY_YTD_SYSTEMCTL": "true"},
    )

    assert result.returncode == 0, result.stderr
    unit = home / "config" / "systemd" / "user" / "my_ytd.service"
    content = unit.read_text(encoding="utf-8")
    assert 'ExecStart="%h/bin/my_ytd" --hidden' in content
    assert "@MY_YTD_BIN@" not in content


def test_install_systemd_unit_falls_back_to_local_bin(tmp_path):
    home = tmp_path / "home"
    _fake_bin(home / ".local" / "bin" / "my_ytd")
    tools = _tools_dir(tmp_path, *SYSTEMD_TOOLS)

    result = _run(
        "install-systemd-unit.sh",
        home,
        tmp_path,
        path_tools=tools,
        extra={"MY_YTD_SYSTEMCTL": "true"},
    )

    assert result.returncode == 0, result.stderr
    unit = home / "config" / "systemd" / "user" / "my_ytd.service"
    assert 'ExecStart="%h/.local/bin/my_ytd" --hidden' in unit.read_text()


def test_install_systemd_unit_quotes_binary_with_spaces(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    binary = _fake_bin(tmp_path / "space dir" / "my_ytd")
    tools = _tools_dir(tmp_path, *SYSTEMD_TOOLS)

    result = _run(
        "install-systemd-unit.sh",
        home,
        tmp_path,
        path_tools=tools,
        binary=binary,
        extra={"MY_YTD_SYSTEMCTL": "true"},
    )

    assert result.returncode == 0, result.stderr
    unit = home / "config" / "systemd" / "user" / "my_ytd.service"
    content = unit.read_text(encoding="utf-8")
    assert f'ExecStart="{binary}" --hidden' in content


def test_install_systemd_unit_rejects_non_executable_binary(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    binary = home / "bin" / "my_ytd"
    binary.parent.mkdir(parents=True)
    binary.write_text("not executable")
    tools = _tools_dir(tmp_path, *SYSTEMD_TOOLS)

    result = _run(
        "install-systemd-unit.sh",
        home,
        tmp_path,
        path_tools=tools,
        binary=binary,
        extra={"MY_YTD_SYSTEMCTL": "true"},
    )

    assert result.returncode != 0
    assert "не исполняемый" in result.stderr


def test_install_systemd_unit_fails_without_binary(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    tools = _tools_dir(tmp_path, *SYSTEMD_TOOLS)

    result = _run(
        "install-systemd-unit.sh",
        home,
        tmp_path,
        path_tools=tools,
        extra={"MY_YTD_SYSTEMCTL": "true"},
    )

    assert result.returncode != 0
    assert "my_ytd не найден" in result.stderr
    assert not (home / "config" / "systemd" / "user" / "my_ytd.service").exists()


def test_install_systemd_unit_warns_about_xdg_autostart(tmp_path):
    home = tmp_path / "home"
    binary = _fake_bin(home / "bin" / "my_ytd")
    autostart = home / "config" / "autostart" / "my_ytd.desktop"
    autostart.parent.mkdir(parents=True)
    autostart.write_text("[Desktop Entry]\n")
    tools = _tools_dir(tmp_path, *SYSTEMD_TOOLS)

    result = _run(
        "install-systemd-unit.sh",
        home,
        tmp_path,
        path_tools=tools,
        binary=binary,
        extra={"MY_YTD_SYSTEMCTL": "true"},
    )

    assert result.returncode == 0, result.stderr
    assert "оставь один способ автозапуска" in result.stderr


def test_install_xdg_autostart_installs_entries_and_icon(tmp_path):
    home = tmp_path / "home"
    binary = _fake_bin(home / "bin" / "my_ytd")
    tools = _tools_dir(tmp_path, *XDG_TOOLS)

    result = _run(
        "install-xdg-autostart.sh",
        home,
        tmp_path,
        path_tools=tools,
        binary=binary,
    )

    assert result.returncode == 0, result.stderr
    app_entry = home / "data" / "applications" / "my_ytd.desktop"
    autostart = home / "config" / "autostart" / "my_ytd.desktop"
    icon = home / "data" / "icons" / "hicolor" / "scalable" / "apps" / "my_ytd.svg"

    app_text = app_entry.read_text(encoding="utf-8")
    autostart_text = autostart.read_text(encoding="utf-8")
    assert "[Desktop Entry]" in app_text
    assert f"Exec={binary}" in app_text
    assert "Icon=my_ytd" in app_text
    assert "@MY_YTD_BIN@" not in app_text
    assert f"Exec={binary} --hidden" in autostart_text
    assert "X-GNOME-Autostart-enabled=true" in autostart_text
    assert icon.is_file()
    assert icon.read_text(encoding="utf-8").lstrip().startswith("<?xml")


def test_install_xdg_autostart_quotes_path_with_spaces(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    binary = _fake_bin(tmp_path / "space dir" / "my_ytd")
    tools = _tools_dir(tmp_path, *XDG_TOOLS)

    result = _run(
        "install-xdg-autostart.sh",
        home,
        tmp_path,
        path_tools=tools,
        binary=binary,
    )

    assert result.returncode == 0, result.stderr
    app_text = (home / "data" / "applications" / "my_ytd.desktop").read_text()
    autostart_text = (home / "config" / "autostart" / "my_ytd.desktop").read_text()
    assert f'Exec="{binary}"' in app_text
    assert f'Exec="{binary}" --hidden' in autostart_text


def test_install_xdg_autostart_warns_about_systemd_unit(tmp_path):
    home = tmp_path / "home"
    binary = _fake_bin(home / "bin" / "my_ytd")
    unit = home / "config" / "systemd" / "user" / "my_ytd.service"
    unit.parent.mkdir(parents=True)
    unit.write_text("[Unit]\n")
    tools = _tools_dir(tmp_path, *XDG_TOOLS)

    result = _run(
        "install-xdg-autostart.sh",
        home,
        tmp_path,
        path_tools=tools,
        binary=binary,
    )

    assert result.returncode == 0, result.stderr
    assert "оставь один способ автозапуска" in result.stderr


def test_install_xdg_autostart_fails_without_binary(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    tools = _tools_dir(tmp_path, *XDG_TOOLS)

    result = _run(
        "install-xdg-autostart.sh",
        home,
        tmp_path,
        path_tools=tools,
    )

    assert result.returncode != 0
    assert "my_ytd не найден" in result.stderr
    assert not (home / "data" / "applications" / "my_ytd.desktop").exists()


def test_desktop_templates_have_expected_fields():
    app_template = (ROOT / "packaging" / "my_ytd.desktop").read_text(encoding="utf-8")
    autostart_template = (ROOT / "packaging" / "my_ytd-autostart.desktop").read_text(
        encoding="utf-8"
    )

    for template in (app_template, autostart_template):
        assert template.startswith("[Desktop Entry]\n")
        assert "Exec=@MY_YTD_BIN@" in template
        assert "Icon=my_ytd" in template
    assert "Exec=@MY_YTD_BIN@ --hidden" in autostart_template
