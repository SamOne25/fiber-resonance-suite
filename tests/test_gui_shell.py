"""GUI shell (stage 5): main window, panels, settings, hints, instruments, console, exports.

Runs without a display (``QT_QPA_PLATFORM=offscreen``, set in ``conftest.py``).
"""

from __future__ import annotations

import json
import logging
import sys
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtWidgets import QCheckBox, QComboBox, QMessageBox

from frsuite.apps.suite.main_window import MainWindow
from frsuite.core.settings import Settings
from frsuite.gui_common import hints
from frsuite.gui_common.data_panel import result_rows
from frsuite.gui_common.notifications import NotificationBar
from frsuite.gui_common.profile_editor import check_profile_text
from frsuite.gui_common.settings_dialog import SettingsDialog
from frsuite.gui_common.simulation_starter import find_python
from frsuite.io.export_csv import export_raw

from synthetic import legacy_sweep_meta, scope_trace, spectrum

pytestmark = pytest.mark.gui


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(path=tmp_path / "cfg" / "settings.json")


@pytest.fixture
def window(qtbot, settings: Settings) -> MainWindow:  # type: ignore[no-untyped-def]
    w = MainWindow(settings, "suite", demo=True, show_startup_hints=False)
    qtbot.addWidget(w)
    return w


def _files(tmp_path: Path) -> list[Path]:
    a = tmp_path / "0001_Spectra_120000.npz"
    np.savez(
        a,
        spectra=spectrum()[None],
        scope=scope_trace()[None],
        metadata=json.dumps(legacy_sweep_meta(1)),
    )
    b = tmp_path / "scope_snapshot.npz"
    np.savez(b, data=np.random.default_rng(0).random((200, 5)))
    return [a, b]


def test_main_window_has_all_panels(window: MainWindow) -> None:
    assert set(window.docks.docks) == {
        "data",
        "files",
        "analysis_params",
        "instruments",
        "console",
        "profiles",
        "log",
        "help",
        "measure_settings",
        "measure_modes",
        "scope",
    }
    menus = [a.text() for a in window.menuBar().actions()]
    assert menus == [
        "&File",
        "&View",
        "&Measurement",
        "&Analysis",
        "&Tools",
        "&Settings",
        "&Help",
    ]
    assert [window.tabs.tabText(i) for i in range(window.tabs.count())] == [
        "Overview",
        "Measurement",
        "Analysis",
    ]
    assert window.tabs.widget(0) is window.overview


def _shown(window: MainWindow) -> set[str]:
    return {k for k, d in window.docks.docks.items() if not d.isHidden()}


def test_every_tab_has_its_own_panels(qtbot, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    path = tmp_path / "panels" / "settings.json"
    w = MainWindow(Settings(path), show_startup_hints=False)
    qtbot.addWidget(w)
    assert _shown(w) == set()  # overview: nothing around it
    w.tabs.setCurrentWidget(w.measure)
    assert _shown(w) == {"measure_settings", "measure_modes"}
    w.docks.docks["measure_modes"].hide()
    w.docks.show("log")
    w.tabs.setCurrentWidget(w.analysis)
    assert _shown(w) == {"data", "files"}
    w.tabs.setCurrentWidget(w.measure)
    assert _shown(w) == {"measure_settings", "log"}
    w.close()
    again = MainWindow(Settings(path), show_startup_hints=False)
    qtbot.addWidget(again)
    again.tabs.setCurrentWidget(again.measure)
    assert _shown(again) == {"measure_settings", "log"}
    again.reset_layout()
    assert _shown(again) == {"measure_settings", "measure_modes"}


def test_instruments_button_opens_and_closes_the_panel(window: MainWindow, qtbot) -> None:  # type: ignore[no-untyped-def]
    window.show()
    qtbot.waitExposed(window)
    dock = window.docks.docks["instruments"]
    assert dock.isHidden()
    assert window.instruments_button.text().endswith("0/3")
    window.instruments_button.click()
    qtbot.wait(20)
    assert not dock.isHidden()
    assert window.instrument_tabs.currentWidget() is window.instrument_panel
    window.instruments_button.click()
    assert dock.isHidden()
    window.show_panel("control")
    assert window.instrument_tabs.currentWidget() is window.measure.instrument_control


def test_layouts_save_load_delete(window: MainWindow) -> None:
    window.docks.save_layout("Measuring")
    assert window.docks.layout_names() == ["Measuring"]
    assert window.docks.load_layout("Measuring")
    window.docks.delete_layout("Measuring")
    assert window.docks.layout_names() == []
    window.close()
    data = json.loads(window.docks.layout_file.read_text())
    assert "__last__" in data


def test_notifications(qtbot) -> None:  # type: ignore[no-untyped-def]
    bar = NotificationBar()
    qtbot.addWidget(bar)
    bar.notify("Instrument not found", "error", ("Test in console", lambda: None))
    bar.notify("Instrument not found", "error")
    assert bar.messages() == [("error", "Instrument not found")]
    bar.clear()
    assert bar.messages() == []


def test_hint_dont_show_again(
    qtbot,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,  # type: ignore[no-untyped-def]
) -> None:
    def fake_exec(box: QMessageBox) -> int:
        check = box.checkBox()
        assert isinstance(check, QCheckBox)
        assert "re-enabled" in box.informativeText()
        check.setChecked(True)
        return 0

    monkeypatch.setattr(QMessageBox, "exec", fake_exec)
    assert hints.show_hint(None, settings, "startup.units")
    assert settings.hint_hidden("startup.units")
    assert not hints.show_hint(None, settings, "startup.units")
    assert Settings.load(settings.path).hint_hidden("startup.units")


def test_settings_dialog_applies_and_warns(
    qtbot,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,  # type: ignore[no-untyped-def]
) -> None:
    dlg = SettingsDialog(settings)
    qtbot.addWidget(dlg)
    combo = dlg.editors["export.decimal"]
    assert isinstance(combo, QComboBox)
    combo.setCurrentIndex(combo.findData("."))
    crash = dlg.editors["saving.crash_safe"]
    assert isinstance(crash, QCheckBox)
    crash.setChecked(False)
    asked: list[str] = []

    def no(*args: object, **_k: object) -> QMessageBox.StandardButton:
        asked.append(str(args[2]))
        return QMessageBox.StandardButton.No

    monkeypatch.setattr(QMessageBox, "warning", no)
    assert dlg.apply()
    assert settings.get("export.decimal") == "."
    assert settings.get("saving.crash_safe") is True  # user said no to the warning
    assert asked
    assert "crash" in asked[0].lower()


def test_log_panel_shows_records(window: MainWindow, qtbot) -> None:  # type: ignore[no-untyped-def]
    logging.getLogger("frsuite.test").warning("hello from the test")
    qtbot.waitUntil(lambda: "hello from the test" in window.log_panel.text(), timeout=2000)


def test_demo_instrument_and_console(window: MainWindow, qtbot) -> None:  # type: ignore[no-untyped-def]
    mgr = window.instruments
    mgr.roles["osa"].demo = True
    mgr.connect_role("osa")
    qtbot.waitUntil(lambda: mgr.roles["osa"].instrument is not None, timeout=10000)
    assert mgr.roles["osa"].status.startswith("connected")
    window.console.refresh_targets()
    window.console.select("osa")
    window.console.run("*IDN?")
    qtbot.waitUntil(lambda: not window.console.busy, timeout=5000)
    text = window.console.output.toPlainText()
    assert "> *IDN?" in text
    assert "ERROR" not in text
    mgr.disconnect_all()
    assert mgr.connected() == {}


def test_profile_check() -> None:
    from importlib import resources

    text = (
        resources.files("frsuite.instruments")
        .joinpath("profiles")
        .joinpath("anritsu_ms9740a.yaml")
        .read_text(encoding="utf-8")
    )
    ok, report = check_profile_text(text)
    assert ok, report
    assert "valid" in report
    ok, report = check_profile_text("id: x\nrole: [")
    assert not ok
    assert "YAML" in report


def test_data_panel_open_and_export(window: MainWindow, tmp_path: Path) -> None:
    errors = window.data_panel.open_paths(_files(tmp_path))
    assert errors == []
    panel = window.data_panel
    assert len(panel.files) == 2
    panel.tree.selectAll()
    sel = panel.selection()
    assert len(sel) == 2
    rows = result_rows(sel)
    assert rows[0]["peak_wavelength [nm]"] == pytest.approx(1550.0, abs=0.05)
    files = export_raw(tmp_path / "all.csv", sel)
    assert [f.name for f in files] == ["all.csv", "all_scope.csv"]
    panel.tree.setCurrentItem(panel.tree.topLevelItem(1))
    assert "scope trace" in panel.notes.toPlainText()


@pytest.mark.parametrize("keep", [0, 1])
def test_remove_selected_files(window: MainWindow, tmp_path: Path, keep: int) -> None:
    """Removing selected files must not use their old rows (IndexError in the slots)."""
    panel = window.data_panel
    assert panel.open_paths(_files(tmp_path)) == []
    for i in range(keep, panel.tree.topLevelItemCount()):
        panel.tree.topLevelItem(i).setSelected(True)
    window.analysis.refresh_current()
    seen: list[int] = []

    def slot() -> None:  # like the error dialog, whose event loop runs the refresh timer
        window.analysis.refresh_current()
        seen.append(len(panel.selection()))

    panel.tree.itemSelectionChanged.connect(slot)
    panel.remove_selected()
    assert seen == [0]
    assert len(panel.files) == panel.tree.topLevelItemCount() == keep
    assert panel.notes.toPlainText() == ""
    assert panel.open_paths(_files(tmp_path)) == []
    assert len(panel.files) == 2


def test_interrupted_measurement_notification(
    window: MainWindow, settings: Settings, tmp_path: Path
) -> None:
    settings.set("general.data_dir", str(tmp_path / "none"))
    assert window.check_interrupted() == 0


def _fake_simulation(folder: Path, code: str) -> Path:
    (folder / "pulssim").mkdir(parents=True)
    (folder / "pulssim" / "__init__.py").write_text("", encoding="utf-8")
    (folder / "pulssim" / "__main__.py").write_text(code, encoding="utf-8")
    return folder


def test_simulation_button_only_with_a_folder(
    window: MainWindow, settings: Settings, tmp_path: Path
) -> None:
    assert window.simulation_button.isHidden()
    assert not window.simulation_action.isVisible()
    settings.set("simulation.folder", str(tmp_path))
    window._show_simulation_button()
    assert not window.simulation_button.isHidden()
    assert window.simulation_action.isVisible()
    window.open_simulation()  # nothing there
    assert "No pulse simulation" in window.notifications.messages()[0][1]


def test_simulation_runs_in_its_own_process(
    window: MainWindow,
    settings: Settings,
    tmp_path: Path,
    qtbot,  # type: ignore[no-untyped-def]
) -> None:
    code = "from pathlib import Path\nPath('started').write_text('yes')\n"
    folder = _fake_simulation(tmp_path / "good", code)
    settings.set("simulation.folder", str(folder))
    window.open_simulation()
    qtbot.waitUntil(lambda: not window.simulation.running, timeout=10000)
    assert (folder / "started").exists()
    assert window.notifications.messages() == []

    folder = _fake_simulation(tmp_path / "bad", "import package_that_is_missing\n")
    settings.set("simulation.folder", str(folder))
    window.open_simulation()
    qtbot.waitUntil(lambda: bool(window.notifications.messages()), timeout=10000)
    assert "package_that_is_missing" in window.notifications.messages()[0][1]


def test_python_of_an_environment(tmp_path: Path) -> None:
    assert find_python("") == Path(sys.executable)
    assert find_python(str(tmp_path)) is None
    (tmp_path / "python.exe").write_text("", encoding="utf-8")
    assert find_python(str(tmp_path)) == tmp_path / "python.exe"
