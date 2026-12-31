import re
import sys
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _pyproject():
    path = ROOT / "pyproject.toml"
    if not path.is_file():
        pytest.skip("pyproject.toml is not available outside the source tree")
    return tomllib.loads(path.read_text(encoding="utf-8"))


def _flake_version() -> str:
    flake = ROOT / "flake.nix"
    if not flake.is_file():
        pytest.skip("flake.nix is not available outside the source tree")
    match = re.search(
        r'^\s*version = "([^"]+)";', flake.read_text(encoding="utf-8"), re.MULTILINE
    )
    assert match is not None, "version not found in flake.nix"
    return match.group(1)


def test_project_metadata_and_console_script():
    project = _pyproject()["project"]

    assert project["name"] == "my-ytd"
    assert project["requires-python"] == ">=3.11"
    assert project["scripts"] == {"my_ytd": "my_ytd.main:main"}


def test_gui_script_for_windows_without_console():
    """my_ytd-gui.exe (pythonw) — запуск из ярлыка/автозапуска без консоли."""
    project = _pyproject()["project"]

    assert project["gui-scripts"] == {"my_ytd-gui": "my_ytd.main:main"}


def test_runtime_dependencies_do_not_include_gtk_stack():
    deps = _pyproject()["project"]["dependencies"]
    names = {re.split(r"[<>=!~ ]", dep, maxsplit=1)[0] for dep in deps}

    assert names == {"tomli-w", "yt-dlp"}


def test_dev_extra_has_pytest():
    extras = _pyproject()["project"]["optional-dependencies"]

    assert any(dep.startswith("pytest") for dep in extras["dev"])


def test_setuptools_uses_src_layout():
    tool = _pyproject()["tool"]["setuptools"]

    assert tool["packages"]["find"]["where"] == ["src"]


def test_version_matches_flake_and_package_init():
    version = _pyproject()["project"]["version"]
    init = ROOT / "src" / "my_ytd" / "__init__.py"
    if not init.is_file():
        pytest.skip("package sources are not available outside the source tree")

    assert version == _flake_version()
    assert f'__version__ = "{version}"' in init.read_text(encoding="utf-8")


def test_console_script_target_exists():
    entry = _pyproject()["project"]["scripts"]["my_ytd"]
    module, func = entry.split(":")
    path = ROOT / "src" / Path(*module.split(".")).with_suffix(".py")
    if not path.is_file():
        pytest.skip("package sources are not available outside the source tree")

    assert re.search(
        rf"^def {re.escape(func)}\(", path.read_text(encoding="utf-8"), re.MULTILINE
    )


def test_gui_script_target_exists():
    entry = _pyproject()["project"]["gui-scripts"]["my_ytd-gui"]
    module, func = entry.split(":")
    path = ROOT / "src" / Path(*module.split(".")).with_suffix(".py")
    if not path.is_file():
        pytest.skip("package sources are not available outside the source tree")

    assert re.search(
        rf"^def {re.escape(func)}\(", path.read_text(encoding="utf-8"), re.MULTILINE
    )


def test_requires_python_allows_current_interpreter():
    assert sys.version_info >= (3, 11)
