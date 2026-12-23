"""Overview tab: tiles of all instruments updated by the live mode."""

from __future__ import annotations

from pathlib import Path

import pytest

from frsuite.apps.suite.main_window import MainWindow
from frsuite.core.model import Quantity, Source
from frsuite.core.settings import Settings
from frsuite.gui_common.worker import pending_tasks

TIMEOUT = 120000  # ms; the Windows machines of GitHub are slow


@pytest.fixture
def window(qtbot, tmp_path: Path):  # type: ignore[no-untyped-def]
    s = Settings(path=tmp_path / "cfg" / "settings.json")
    s.set("general.data_dir", str(tmp_path))
    w = MainWindow(s, "suite", demo=True, show_startup_hints=False)
    qtbot.addWidget(w)
    w.instruments.lab.speed = 0.0
    yield w
    qtbot.waitUntil(lambda: pending_tasks() == 0, timeout=TIMEOUT)


@pytest.mark.gui
def test_overview_is_the_start_tab(window: MainWindow) -> None:
    assert window.tabs.currentWidget() is window.overview
    assert window.overview.osa_tile.state.text() == "not connected"


@pytest.mark.gui
def test_overview_live_updates_all_tiles(qtbot, window: MainWindow) -> None:  # type: ignore[no-untyped-def]
    ov = window.overview
    ov.connect_all()
    qtbot.waitUntil(
        lambda: set(window.instruments.connected()) >= {"osa", "generator", "scope"},
        timeout=TIMEOUT,
    )
    assert ov.osa_tile.state.text() == "demo"
    assert ov.start_live()
    assert window.measure.control.current_mode() == "live"
    qtbot.waitUntil(lambda: ov.gen_freq.text() != "-", timeout=TIMEOUT)
    qtbot.waitUntil(lambda: len(ov.peak_tile.history) >= 2, timeout=TIMEOUT)
    assert "peak" in ov.osa_values.text()
    assert not ov.live.isEnabled()
    assert ov.stop.isEnabled()
    window.measure.stop_and_wait()
    qtbot.waitUntil(lambda: not window.measure.busy, timeout=TIMEOUT)


@pytest.mark.gui
def test_generator_tile_formats_and_steps(window: MainWindow) -> None:
    ov = window.overview
    ov.show_generator(
        {
            "frequency": Quantity(2000.35, "Hz", Source.READBACK),
            "pulse_width": Quantity(4.5e-8, "s", Source.READBACK),
            "output": Quantity(1, "", Source.READBACK),
        }
    )
    assert ov.gen_freq.text() == "2000.350000 Hz"
    assert ov.gen_labels["pulse_width"].text() == "45.00 ns"
    assert ov.gen_labels["output"].text() == "ON"
    ov.step_frequency(+1)  # generator not connected: only the field changes
    assert window.measure.frequency.spin.value() == pytest.approx(2001.35)


@pytest.mark.gui
def test_start_dialog_choices(qtbot, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    from frsuite.apps.suite.start_dialog import StartDialog, command_line

    s = Settings(path=tmp_path / "cfg" / "settings.json")
    dlg = StartDialog(s, demo=True)
    qtbot.addWidget(dlg)
    assert "frsuite analyze --demo" in dlg.cmd.text()
    assert "--legacy" not in dlg.cmd.text()
    dlg.remember.setChecked(True)
    dlg.buttons["analyze"].click()
    assert dlg.choice == ("analyze", True, False)
    assert s.get("general.start_choice") == "analyze"
    assert command_line("suite", False, True) == "frsuite suite --legacy"


@pytest.mark.gui
def test_start_dialog_keeps_legacy_from_command_line(qtbot, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    from PySide6.QtWidgets import QCheckBox

    from frsuite.apps.suite.start_dialog import StartDialog

    dlg = StartDialog(Settings(path=tmp_path / "settings.json"), legacy=True)
    qtbot.addWidget(dlg)
    assert not any("legacy" in b.text().lower() for b in dlg.findChildren(QCheckBox))
    assert "frsuite suite --legacy" in dlg.cmd.text()
    dlg.buttons["suite"].click()
    assert dlg.choice == ("suite", False, True)


@pytest.mark.gui
def test_only_mode_hides_the_other_part(qtbot, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    s = Settings(path=tmp_path / "cfg" / "settings.json")
    w = MainWindow(s, "analyze", show_startup_hints=False, only=True)
    qtbot.addWidget(w)
    assert w.tabs.isTabVisible(w.tabs.indexOf(w.analysis))
    assert not w.tabs.isTabVisible(w.tabs.indexOf(w.measure))
    assert not w.tabs.isTabVisible(w.tabs.indexOf(w.overview))
    m = MainWindow(s, "measure", show_startup_hints=False, only=True)
    qtbot.addWidget(m)
    assert m.tabs.currentWidget() is m.measure
    assert not m.tabs.isTabVisible(m.tabs.indexOf(m.analysis))
