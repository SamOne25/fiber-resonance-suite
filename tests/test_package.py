"""Smoke tests for the package skeleton (stage 0)."""

from __future__ import annotations

import importlib
import subprocess
import sys

import pytest

import frsuite
from frsuite.__main__ import main

SUBPACKAGES = [
    "frsuite.core",
    "frsuite.io",
    "frsuite.analysis",
    "frsuite.instruments",
    "frsuite.acquisition",
    "frsuite.gui_common",
    "frsuite.apps",
    "frsuite.apps.measure",
    "frsuite.apps.analyze",
    "frsuite.apps.suite",
]

# Packages that must stay usable without any GUI library installed.
HEADLESS_PACKAGES = [
    "frsuite.core",
    "frsuite.io",
    "frsuite.analysis",
    "frsuite.instruments",
    "frsuite.acquisition",
]


def test_version_is_pep440_like() -> None:
    parts = frsuite.__version__.split(".")
    assert len(parts) >= 3
    assert parts[0].isdigit()
    assert parts[1].isdigit()


@pytest.mark.parametrize("name", SUBPACKAGES)
def test_subpackage_imports_and_has_docstring(name: str) -> None:
    module = importlib.import_module(name)
    assert module.__doc__, f"{name} needs a module docstring"


def test_headless_packages_do_not_load_qt() -> None:
    """Import the headless layers in a fresh interpreter and check no GUI library got loaded."""
    code = (
        "import sys\n"
        f"for name in {HEADLESS_PACKAGES!r}:\n"
        "    __import__(name)\n"
        "bad = [m for m in ('PySide6', 'pyqtgraph', 'matplotlib') if m in sys.modules]\n"
        "print(','.join(bad))\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    )
    assert result.stdout.strip() == ""


def test_cli_version(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert frsuite.__version__ in capsys.readouterr().out


@pytest.mark.parametrize("app", ["suite", "measure", "analyze"])
def test_cli_accepts_apps(app: str, monkeypatch: pytest.MonkeyPatch) -> None:
    import frsuite.apps.suite.app as gui_app

    calls: list[tuple[str, bool, list[str]]] = []
    monkeypatch.setattr(
        gui_app, "run", lambda a, d, f, legacy=False: calls.append((a, d, list(f))) or 0
    )
    assert main([app, "--demo", "x.npz"]) == 0
    assert calls == [(app, True, ["x.npz"])]


def test_cli_file_only_opens_suite(monkeypatch: pytest.MonkeyPatch) -> None:
    import frsuite.apps.suite.app as gui_app

    calls: list[tuple[str, bool, list[str]]] = []
    monkeypatch.setattr(
        gui_app, "run", lambda a, d, f, legacy=False: calls.append((a, d, list(f))) or 0
    )
    assert main(["0001_Spectra_120000.npz"]) == 0
    assert calls == [("suite", False, ["0001_Spectra_120000.npz"])]


def test_cli_rejects_unknown_app() -> None:
    with pytest.raises(SystemExit) as exc:
        main(["unknown"])
    assert exc.value.code != 0


def test_cli_legacy_flag(monkeypatch: pytest.MonkeyPatch) -> None:
    import frsuite.apps.suite.app as gui_app

    calls: list[bool] = []
    monkeypatch.setattr(gui_app, "run", lambda a, d, f, legacy=False: calls.append(legacy) or 0)
    assert main(["analyze", "--legacy", "--demo"]) == 0
    assert main(["x.npz"]) == 0
    assert calls == [True, False]


def test_cli_without_app_asks(monkeypatch: pytest.MonkeyPatch) -> None:
    import frsuite.apps.suite.app as gui_app

    calls: list[object] = []
    monkeypatch.setattr(gui_app, "run", lambda a, d, f, legacy=False: calls.append(a) or 0)
    assert main([]) == 0
    assert main(["--demo"]) == 0
    assert calls == [None, None]
