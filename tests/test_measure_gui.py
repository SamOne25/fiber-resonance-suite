"""Measurement GUI (stage 6) with simulated instruments, without a display."""

from __future__ import annotations

import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")
pytest.importorskip("pyqtgraph")

from PySide6.QtCore import QTimer

from frsuite.acquisition.events import EngineState, ErrorDecision, StepFailure
from frsuite.acquisition.plan import FrequencyScanPlan, PlanError
from frsuite.apps.measure.dialogs import MeasureAsker, NotesDialog, parse_tags
from frsuite.apps.measure.hop_area import parse_sequence
from frsuite.apps.measure.measure_tab import MeasurementTab
from frsuite.apps.measure.paramscan_area import fill_values
from frsuite.apps.suite import main_window as mw_module
from frsuite.apps.suite.main_window import MainWindow
from frsuite.core.model import MeasurementMeta, MeasurementMode, MeasurementState
from frsuite.core.settings import Settings
from frsuite.gui_common.engine_bridge import EventBridge, GuiInteraction
from frsuite.gui_common.instrument_manager import ROLES
from frsuite.gui_common.worker import pending_tasks
from frsuite.io.files import open_measurement
from frsuite.io.journal import Journal

pytestmark = pytest.mark.gui

TIMEOUT = 120000  # ms; the Windows machines of GitHub are slow


class FakeAsker:
    """Answers the engine's questions without dialogs and records them."""

    def __init__(self) -> None:
        self.asked: list[str] = []
        self.changed_values: list[float | None] = []
        self.save = True
        self.notes: tuple[str, list[str]] | None = ("demo note", ["demo"])
        self.decision = ErrorDecision.SKIP

    def set_manual(self, key: str, label: str, value: float, unit: str) -> bool:
        self.asked.append(f"set {key}={value:g}")
        return True

    def ask_manual_changed(
        self, key: str, label: str, previous: float | None, unit: str
    ) -> float | None:
        self.asked.append(f"changed {key}? prev={previous}")
        return self.changed_values.pop(0) if self.changed_values else None

    def on_error(self, failure: StepFailure) -> ErrorDecision:
        self.asked.append(f"error {failure.message}")
        return self.decision

    def continue_after_round(self, round_index: int) -> bool:
        self.asked.append(f"round {round_index}")
        return True

    def save_on_stop(self, sweeps: int) -> bool:
        self.asked.append(f"save {sweeps}?")
        return self.save

    def edit_notes(self, notes: str, tags: list[str], sweeps: int) -> tuple[str, list[str]] | None:
        self.asked.append(f"notes {sweeps}")
        return self.notes


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    s = Settings(path=tmp_path / "cfg" / "settings.json")
    s.set("general.data_dir", str(tmp_path / "data"))
    s.set("measure.live_interval_s", 0.0)
    s.set("timing.settling_time_s", 0.0)
    return s


@pytest.fixture
def window(qtbot, settings: Settings) -> MainWindow:  # type: ignore[no-untyped-def]
    w = MainWindow(settings, "suite", demo=True, show_startup_hints=False)
    qtbot.addWidget(w)
    w.instruments.lab.speed = 0.0
    return w


@pytest.fixture
def connected(qtbot, window: MainWindow):  # type: ignore[no-untyped-def]
    for role in ROLES:
        window.instruments.connect_role(role)
    qtbot.waitUntil(
        lambda: all(
            not c.status.startswith("connecting") for c in window.instruments.roles.values()
        ),
        timeout=TIMEOUT,
    )
    assert set(window.instruments.connected()) >= {"osa", "generator", "scope"}
    window.measure.interaction.asker = FakeAsker()
    yield window
    # instrument commands started from the GUI finish before the window is deleted
    qtbot.waitUntil(lambda: pending_tasks() == 0, timeout=TIMEOUT)


def _asker(w: MainWindow) -> FakeAsker:
    a = w.measure.interaction.asker
    assert isinstance(a, FakeAsker)
    return a


def _run(qtbot, tab: MeasurementTab, kind: str) -> Any:  # type: ignore[no-untyped-def]
    tab.last_finished = None
    tab.control.set_mode(kind)
    assert tab.start(), [m for m in tab.window().notifications.messages()]
    qtbot.waitUntil(lambda: tab.last_finished is not None, timeout=TIMEOUT)
    return tab.last_finished


# --------------------------------------------------------------------------- layout
def test_measurement_tab_layout(window: MainWindow) -> None:
    tab = window.measure
    assert window.tabs.widget(1) is tab
    assert [tab.modes.tabText(i) for i in range(tab.modes.count())] == [
        "Frequency scan",
        "Parameter scan",
        "Frequency hop",
        "Sequence",
    ]
    assert tab.control.mode.count() == 6
    assert set(tab.tiles.tiles) == {
        "peak_nm",
        "peak_dbm",
        "width_nm",
        "total_mw",
        "snr_db",
        "frequency_hz",
    }
    # OSA fields come from the profile; choices start with "(keep)"
    osa = tab.instrument_settings.fields["osa"]
    assert "resolution" in osa
    assert "center_wavelength" in osa
    assert tab.instrument_settings.settings() == {}  # all empty = keep


def test_start_without_osa_is_refused(window: MainWindow) -> None:
    assert not window.measure.start()
    assert any("OSA is not connected" in t for _l, t in window.notifications.messages())


# --------------------------------------------------------------------------- modes
def test_single_sweep_saves_with_notes(qtbot, connected: MainWindow) -> None:  # type: ignore[no-untyped-def]
    tab = connected.measure
    tab.control.repeats.setValue(2)
    fields = tab.instrument_settings.fields
    fields["generator"]["pulse_width"].widget.setText("100")  # ns, converted to s
    fields["osa"]["resolution"].set_text(0.05)
    tab.instrument_settings.fiber.setText("~10000")
    ev = _run(qtbot, tab, "single_sweep")
    assert ev.state is MeasurementState.COMPLETE
    assert ev.sweeps == 2
    assert "notes 2" in _asker(connected).asked
    mf = open_measurement(ev.path)
    assert mf.meta.notes == "demo note"
    assert mf.meta.tags == ["demo"]
    assert mf.meta.demo
    rec = mf.meta.sweeps[0]
    assert rec.settings["generator"]["pulse_width"].to("s") == pytest.approx(1e-7)
    assert rec.settings["osa"]["resolution"].value == pytest.approx(0.05)
    assert mf.meta.setup["fiber_length"].approximate
    # live view and tiles were updated, the file was opened in the data panel
    assert tab.spectrum.spectrum is not None
    assert tab.tiles.tiles["peak_nm"].value.text() != "-"
    assert any(ev.path.name in str(m.path) for m in connected.data_panel.files)
    assert tab.control.start.isEnabled()


def test_frequency_scan(qtbot, connected: MainWindow) -> None:  # type: ignore[no-untyped-def]
    tab = connected.measure
    tab.freqscan.start.setValue(200030.0)
    tab.freqscan.stop.setValue(200032.0)
    tab.freqscan.step.setValue(1.0)
    assert "3 frequencies" in tab.freqscan.preview.text()
    ev = _run(qtbot, tab, "frequency_scan")
    assert ev.state is MeasurementState.COMPLETE
    assert ev.sweeps == 3
    assert tab.freqscan.table.rowCount() == 3
    freqs = [float(tab.freqscan.table.item(r, 0).text()) for r in range(3)]
    assert freqs == [200030.0, 200031.0, 200032.0]
    mf = open_measurement(ev.path)
    assert mf.meta.mode is MeasurementMode.FREQUENCY_SCAN
    tab.freqscan.x_axis.setCurrentIndex(2)  # length axis
    tab.freqscan.peaks_only.setChecked(True)


def test_parameter_scan_with_manual_column(qtbot, connected: MainWindow) -> None:  # type: ignore[no-untyped-def]
    tab = connected.measure
    ps = tab.paramscan
    assert "manual.supply_voltage" in ps.available_columns()
    ps.add_column("manual.supply_voltage")
    ps.fill_column("generator.frequency", ["200032", "200033", ""])
    ps.fill_column("manual.supply_voltage", ["12", "", "16"])
    assert ps.table.rowCount() == 3
    _asker(connected).changed_values = [14.0]
    ev = _run(qtbot, tab, "parameter_scan")
    assert ev.state is MeasurementState.COMPLETE
    assert ev.sweeps == 3
    asked = _asker(connected).asked
    assert "set supply_voltage=12" in asked
    assert "set supply_voltage=16" in asked
    assert any(a.startswith("changed supply_voltage?") for a in asked)
    mf = open_measurement(ev.path)
    volts = [s.settings["manual"]["supply_voltage"].value for s in mf.meta.sweeps]
    assert volts == [12.0, 14.0, 16.0]
    # empty frequency cell = keep the value of the row above
    f = [s.settings["generator"]["frequency"].value for s in mf.meta.sweeps]
    assert f[2] == pytest.approx(200033.0)


def test_parameter_scan_editor(connected: MainWindow, tmp_path: Path) -> None:
    ps = connected.measure.paramscan
    ps.fill_column("generator.frequency", ["1000", "2000"])
    ps.add_column("osa.resolution")
    ps.fill_column("osa.resolution", ["0.03", "0.1"], combine=True)
    assert ps.table.rowCount() == 4
    ps.table.setCurrentCell(0, 0)
    ps.duplicate_row()
    ps.move_row(1)
    assert ps.table.rowCount() == 5
    plan = ps.plan({})
    assert plan.planned_steps == 5
    ps.save_file(tmp_path / "t.json")
    ps.table.setCurrentCell(0, 0)
    ps.delete_rows()
    ps.load_file(tmp_path / "t.json")
    assert ps.table.rowCount() == 5
    # invalid cell → clear problem list
    ps.table.item(0, 2).setText("abc")
    ps.fill_column("osa.resolution", ["7"])
    with pytest.raises(PlanError) as err:
        ps.plan({})
    assert any("not a number" in p for p in err.value.problems)
    assert any("not one of" in p for p in err.value.problems)
    assert "#a00000" in ps.preview.text()
    assert fill_values(1, 2, 0.25) == [1, 1.25, 1.5, 1.75, 2]
    assert fill_values(2, 1, 0.5) == [2, 1.5, 1]


def test_frequency_hop(qtbot, connected: MainWindow) -> None:  # type: ignore[no-untyped-def]
    tab = connected.measure
    hop = tab.hop
    hop.freq[0].setValue(200032.0)
    hop.freq[1].setValue(200032.22)
    hop.sequence.setText("A B A")
    hop.rounds.setValue(2)
    hop.ask.setChecked(True)
    ev = _run(qtbot, tab, "multi_frequency_hop")
    assert ev.state is MeasurementState.COMPLETE
    assert ev.sweeps == 6
    assert set(hop.spec_curves) == {0, 1}
    assert len(hop.trend[0]) == 4
    assert len(hop.trend[1]) == 2
    assert "round 0" in _asker(connected).asked
    assert open_measurement(ev.path).meta.plan["sequence"] == [0, 1, 0]


def test_hop_inputs() -> None:
    assert parse_sequence("A B A C", 3) == [0, 1, 0, 2]
    assert parse_sequence("abac", 3) == [0, 1, 0, 2]
    assert parse_sequence("  ", 3) is None
    with pytest.raises(PlanError):
        parse_sequence("A D", 3)


def test_hop_gap_is_refused(connected: MainWindow) -> None:
    hop = connected.measure.hop
    hop.use[1].setChecked(False)
    hop.use[2].setChecked(True)
    connected.measure.control.set_mode("multi_frequency_hop")
    assert not connected.measure.start()
    assert any("without gaps" in t for _l, t in connected.notifications.messages())


def test_live_mode_frequency_pause_stop(qtbot, connected: MainWindow) -> None:  # type: ignore[no-untyped-def]
    tab = connected.measure
    lab = connected.instruments.lab
    tab.control.set_mode("live")
    tab.last_finished = None
    assert tab.start()
    qtbot.waitUntil(
        lambda: tab.state is EngineState.RUNNING and tab.spectrum.spectrum is not None,
        timeout=TIMEOUT,
    )
    assert tab.frequency.isEnabled()  # frequency may change during live mode
    assert not tab.instrument_settings.isEnabled()
    tab.set_frequency(200040.5)
    qtbot.waitUntil(lambda: abs(lab.frequency_hz - 200040.5) < 1e-6, timeout=TIMEOUT)
    tab.pause_resume()
    qtbot.waitUntil(lambda: tab.state is EngineState.PAUSED, timeout=TIMEOUT)
    assert tab.control.pause.text().startswith("▶")
    tab.pause_resume()
    qtbot.waitUntil(lambda: tab.state is EngineState.RUNNING, timeout=TIMEOUT)
    tab.stop()
    qtbot.waitUntil(lambda: tab.last_finished is not None, timeout=TIMEOUT)
    assert tab.last_finished.path is None  # live mode saves nothing
    assert tab.instrument_settings.isEnabled()


def test_stop_asks_and_saves_aborted(qtbot, connected: MainWindow) -> None:  # type: ignore[no-untyped-def]
    tab = connected.measure
    tab.freqscan.start.setValue(204000.0)
    tab.freqscan.stop.setValue(205000.0)
    tab.freqscan.step.setValue(0.01)
    tab.control.set_mode("frequency_scan")
    tab.last_finished = None
    assert tab.start()
    qtbot.waitUntil(lambda: tab.freqscan.table.rowCount() >= 3, timeout=TIMEOUT)
    tab.stop()
    qtbot.waitUntil(lambda: tab.last_finished is not None, timeout=TIMEOUT)
    ev = tab.last_finished
    assert ev.state is MeasurementState.ABORTED
    assert ev.path is not None
    assert any(a.startswith("save ") for a in _asker(connected).asked)


def test_frequency_control_and_favorites(qtbot, connected: MainWindow) -> None:  # type: ignore[no-untyped-def]
    fc = connected.measure.frequency
    lab = connected.instruments.lab
    fc.set_value(200030.0)
    fc.request()
    qtbot.waitUntil(lambda: "200030.000000" in fc.readback.text(), timeout=TIMEOUT)
    assert abs(lab.frequency_hz - 200030.0) < 1e-6
    fc.step.setCurrentIndex(fc.step.findData(0.1))
    fc.nudge(+1)
    qtbot.waitUntil(lambda: abs(lab.frequency_hz - 200030.1) < 1e-6, timeout=TIMEOUT)
    fc.add_favorite("Grating 2", 200032.0, "Ctrl+2")
    assert connected.favorites.path is not None
    assert connected.favorites.path.exists()
    assert connected.measure.hop.fav[0].count() == 2  # "★" + favourite
    assert connected.measure.freqscan.fav_start.count() == 2
    fc.choose_favorite("Grating 2")
    qtbot.waitUntil(lambda: abs(lab.frequency_hz - 200032.0) < 1e-6, timeout=TIMEOUT)
    with pytest.raises(ValueError, match="already used"):
        fc.add_favorite("Other", 1.0, "Ctrl+2")
    fc.fav_box.setCurrentIndex(1)
    fc.remove_selected()
    assert len(connected.favorites) == 0


def test_settings_panel_validation(connected: MainWindow) -> None:
    panel = connected.measure.instrument_settings
    panel.fields["osa"]["center_wavelength"].widget.setText("5000")
    with pytest.raises(ValueError, match="range"):
        panel.settings()
    panel.fields["osa"]["center_wavelength"].widget.setText("1550,5")
    assert panel.settings()["osa"]["center_wavelength"] == (1550.5, "nm")
    connected.measure.control.set_mode("single_sweep")
    panel.fields["osa"]["span"].widget.setText("abc")
    assert not connected.measure.start()


def test_scope_snapshot(qtbot, connected: MainWindow) -> None:  # type: ignore[no-untyped-def]
    scope = connected.measure.scope
    scope.names["CH3"].setText("photodiode")
    scope.snapshot()
    qtbot.waitUntil(lambda: scope.table is not None, timeout=TIMEOUT)
    assert scope.save_btn.isEnabled()
    path = scope.save_snapshot()
    assert path is not None
    mf = open_measurement(path)
    assert mf.meta.mode is MeasurementMode.SCOPE_SNAPSHOT
    assert mf.meta.channels[2].name == "photodiode"
    assert mf.scope is not None
    assert mf.spectra is None


def test_resume_interrupted(qtbot, connected: MainWindow, settings: Settings) -> None:  # type: ignore[no-untyped-def]
    base = Path(str(settings.get("general.data_dir")))
    base.mkdir(parents=True, exist_ok=True)
    plan = FrequencyScanPlan(200030.0, 200033.0, 1.0)
    meta = MeasurementMeta(mode=plan.mode, started=datetime.now(), plan=plan.to_dict(), demo=True)
    journal = Journal.create(base, meta)
    assert connected.check_interrupted() == 1
    tab = connected.measure
    tab.last_finished = None
    assert tab.resume_interrupted(journal.folder)
    qtbot.waitUntil(lambda: tab.last_finished is not None, timeout=TIMEOUT)
    ev = tab.last_finished
    assert ev.state is MeasurementState.COMPLETE
    assert ev.sweeps == 4
    assert tab.control.current_mode() == "frequency_scan"
    assert not journal.folder.exists()


def test_state_is_restored(connected: MainWindow, tmp_path: Path) -> None:
    tab = connected.measure
    tab.freqscan.start.setValue(1234.5)
    tab.hop.sequence.setText("A B B")
    tab.instrument_settings.supply.setText("16")
    tab.scope.names["CH2"].setText("driver")
    tab.control.set_mode("parameter_scan")
    tab.save_state()
    other = MeasurementTab(
        connected.settings, connected.instruments, connected.favorites, tab.state_file
    )
    assert other.freqscan.start.value() == 1234.5
    assert other.hop.sequence.text() == "A B B"
    assert other.instrument_settings.supply.text() == "16"
    assert other.scope.names["CH2"].text() == "driver"
    assert other.control.current_mode() == "parameter_scan"
    other.deleteLater()


def test_close_during_measurement_saves(qtbot, connected: MainWindow, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    tab = connected.measure
    tab.freqscan.start.setValue(204000.0)
    tab.freqscan.stop.setValue(205000.0)
    tab.freqscan.step.setValue(0.01)
    tab.control.set_mode("frequency_scan")
    assert tab.start()
    qtbot.waitUntil(lambda: tab.freqscan.table.rowCount() >= 2, timeout=TIMEOUT)
    monkeypatch.setattr(mw_module, "ask_safety", lambda *a: True)
    connected.close()
    assert tab.engine is not None
    result = tab.engine.result
    assert result is not None
    assert result.path is not None
    assert result.state is MeasurementState.ABORTED


def test_performance_mode(connected: MainWindow) -> None:
    connected.perf_action.setChecked(True)
    assert connected.measure.spectrum.decimate
    connected.perf_action.setChecked(False)
    assert not connected.measure.spectrum.decimate


# --------------------------------------------------------------------------- bridge, dialogs
def test_gui_interaction_blocks_worker_until_answered(qtbot) -> None:  # type: ignore[no-untyped-def]
    asker = FakeAsker()
    inter = GuiInteraction(asker)
    out: dict[str, Any] = {}
    failure = StepFailure(3, "f = 1 Hz", "OSA", "set_span", "SPN 5", "timeout", "timeout", 1)

    def worker() -> None:
        out["d"] = inter.on_error(failure)
        out["v"] = inter.ask_manual_changed("supply_voltage", "V", 10.0, "V")
        out["n"] = inter.edit_notes("a", ["b"], 2)

    asker.changed_values = [12.5]
    t = threading.Thread(target=worker)
    t.start()
    qtbot.waitUntil(lambda: "n" in out, timeout=TIMEOUT)
    t.join(5)
    assert out == {"d": ErrorDecision.SKIP, "v": 12.5, "n": ("demo note", ["demo"])}
    # closing: questions get safe defaults without blocking
    inter.closing = True
    assert inter.on_error(failure) is ErrorDecision.ABORT
    assert inter.save_on_stop(3) is True


def test_events_do_not_block_the_gui(qtbot) -> None:  # type: ignore[no-untyped-def]
    bridge = EventBridge()
    seen: list[int] = []

    def slow(ev: Any) -> None:
        seen.append(ev)
        time.sleep(0.005)

    bridge.received.connect(slow)
    stop = threading.Event()
    sent: list[int] = []

    def worker() -> None:
        while not stop.is_set():
            sent.append(len(sent))
            bridge(sent[-1])  # type: ignore[arg-type]

    ticks: list[int] = []
    timer = QTimer()
    timer.timeout.connect(lambda: ticks.append(len(seen)))
    timer.start(10)
    t = threading.Thread(target=worker)
    t.start()
    qtbot.waitUntil(lambda: len(ticks) >= 5, timeout=TIMEOUT)  # timers run between the events
    assert len(sent) - len(seen) <= bridge.MAX_WAITING + 2
    stop.set()
    qtbot.waitUntil(lambda: not t.is_alive(), timeout=TIMEOUT)
    bridge.flush()
    assert seen == sent  # nothing lost, same order


def test_events_arrive_before_a_later_question(qtbot) -> None:  # type: ignore[no-untyped-def]
    bridge = EventBridge()
    asker = FakeAsker()
    inter = GuiInteraction(asker, bridge=bridge)
    bridge.received.connect(lambda ev: asker.asked.append(f"event {ev}"))

    def worker() -> None:
        for i in range(3):
            bridge(i)  # type: ignore[arg-type]
        inter.save_on_stop(3)

    t = threading.Thread(target=worker)
    t.start()
    qtbot.waitUntil(lambda: not t.is_alive(), timeout=TIMEOUT)
    assert [a.split()[0] for a in asker.asked] == ["event", "event", "event", "save"]


def test_notes_dialog_and_switch(qtbot, settings: Settings) -> None:  # type: ignore[no-untyped-def]
    assert parse_tags("a, b; a ,, c") == ["a", "b", "c"]
    dlg = NotesDialog("old", ["x"], 3)
    qtbot.addWidget(dlg)
    dlg.notes.setPlainText(" new note ")
    dlg.tags.setText("lasing, 16 V")
    assert dlg.values() == ("new note", ["lasing", "16 V"])
    settings.set("general.note_before_save", False)
    assert MeasureAsker(None, settings).edit_notes("n", [], 1) is None
