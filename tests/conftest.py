"""Shared pytest fixtures."""

from __future__ import annotations

import gc
import os
from pathlib import Path

import pytest

# GUI tests run without a display; settings and layouts of the tests never touch the user's.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@pytest.fixture(autouse=True)
def _isolated_config(tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch):  # type: ignore[no-untyped-def]
    monkeypatch.setenv("FRSUITE_CONFIG_DIR", str(tmp_path_factory.mktemp("config")))


@pytest.fixture
def local_data_dir() -> Path:
    """Folder with real measurement files, from the environment variable FRSUITE_LOCAL_DATA.

    Tests using this fixture are skipped when the variable is not set (always in CI).
    """
    value = os.environ.get("FRSUITE_LOCAL_DATA")
    if not value:
        pytest.skip("FRSUITE_LOCAL_DATA not set")
    path = Path(value)
    if not path.is_dir():
        pytest.skip(f"FRSUITE_LOCAL_DATA is not a folder: {path}")
    return path


@pytest.fixture(autouse=True)
def _collect_only_between_gui_tests(request: pytest.FixtureRequest):  # type: ignore[no-untyped-def]
    """Like the program: windows of earlier tests are never deleted by a worker thread."""
    if request.node.get_closest_marker("gui") is None:
        yield
        return
    gc.collect()
    gc.disable()
    yield
    gc.enable()
