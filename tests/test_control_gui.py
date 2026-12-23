"""Instrument control, sequence editor and error messages in the GUI (simulated)."""

from __future__ import annotations

import gc
import weakref
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")
pytest.importorskip("pyqtgraph")

from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QPushButton

from frsuite.acquisition.plan import AdaptiveScanPlan
from frsuite.acquisition.sequence import MeasureBlock, SettingsBlock, WaitBlock, WaitUntilBlock
from frsuite.apps.measure.sequence_area import WaitDialog
from frsuite.apps.suite.app import short_traceback
from frsuite.apps.suite.main_window import MainWindow
from frsuite.core.model import MeasurementMode, MeasurementState
from frsuite.core.project import BETA_FEATURES
from frsuite.gui_common.beta import ReportDialog
from frsuite.gui_common.worker import GuiGarbageCollector, pending_tasks
from frsuite.io.files import open_measurement
from test_measure_gui import TIMEOUT, _run, connected, settings, window  # noqa: F401

pytestmark = pytest.mark.gui


def idle(qtbot: Any) -> None:
    qtbot.waitUntil(lambda: pending_tasks() == 0, timeout=TIMEOUT)


def device(w: MainWindow, role: str) -> Any:
    return w.instruments.connected()[role].transport.device  # type: ignore[union-attr]


def errors(w: MainWindow) -> list[str]:
    return [t for level, t in w.notifications.messages() if level == "error"]


# ---------------------------------------------------------------- instrument control
def test_read_and_send_only_changes(qtbot: Any, connected: MainWindow) -> None:  # noqa: F811
    section = connected.measure.instrument_control.sections["scope"]
    assert section.read()
    idle(qtbot)
    assert section.changes() == {}
    assert section.fields[(None, "time_scale")].text() == "50"  # ns
    device(connected, "scope").history.clear()
    section.fields[(None, "time_scale")].set_text(20)
    section.fields[("CH3", "channel_scale")].set_text(0.2)
    assert section.send()
    idle(qtbot)
    assert device(connected, "scope").time_scale == pytest.approx(2e-8)
    assert device(connected, "scope").scales["CH3"] == pytest.approx(0.2)
    sent = [c for c in device(connected, "scope").history if "SCALE " in c]
    assert len(sent) == 2
    assert section.changes() == {}
    assert errors(connected) == []


def test_rejected_setting_is_marked_and_reported(qtbot: Any, connected: MainWindow) -> None:  # noqa: F811
    section = connected.measure.instrument_control.sections["generator"]
    section.read()
    idle(qtbot)
    device(connected, "generator").ignored.add("SOUR1:FREQ")
    old = section.fields[(None, "frequency")].text()
    section.fields[(None, "frequency")].set_text(1000)
    section.fields[(None, "offset")].set_text(0.2)
    section.send()
    idle(qtbot)
    (text,) = errors(connected)
    assert "Frequency was not accepted" in text
    assert "command error" in text
    assert section.fields[(None, "frequency")].text() == old  # the value in effect
    assert section.fields[(None, "frequency")].widget.styleSheet()
    assert section.fields[(None, "offset")].widget.styleSheet() == ""
    # the message has a button that opens the console with the command
    button = next(
        b
        for b in connected.notifications.findChildren(QPushButton)
        if b.text() == "Test in console"
    )
    button.click()
    assert connected.console.input.text().startswith("SOUR1:FREQ 1000")
    assert connected.docks.docks["console"].isVisibleTo(connected)


def test_actions_and_lost_connection_are_reported(qtbot: Any, connected: MainWindow) -> None:  # noqa: F811
    panel = connected.measure.instrument_control
    scope, gen = panel.sections["scope"], panel.sections["generator"]
    assert scope.run_action("stop_acquisition")
    assert not scope.read_btn.isEnabled()  # nothing else while it works
    idle(qtbot)
    assert not device(connected, "scope").running
    panel.on_btn.click()
    idle(qtbot)
    assert panel.output.text() == "Output: ON"
    assert connected.overview.generator["output"].value
    panel.off_btn.click()
    idle(qtbot)
    assert panel.output.text() == "Output: OFF"
    assert panel.sweep()
    idle(qtbot)
    assert panel.osa_curve.getData()[0].size > 100
    device(connected, "scope").ignored.add("ACQUIRE")
    scope.run_action("run_continuous")
    idle(qtbot)
    assert "not accepted" in errors(connected)[-1]
    connected.instruments.connected()["generator"].transport.close()
    gen.read()
    idle(qtbot)
    assert "could not be read" in errors(connected)[-1] or "read:" in errors(connected)[-1]
    assert gen.read_btn.isEnabled()  # usable again


def test_control_is_locked_during_a_measurement(qtbot: Any, connected: MainWindow) -> None:  # noqa: F811
    tab = connected.measure
    tab.control.set_mode("live")
    assert tab.start()
    sections = tab.instrument_control.sections.values()
    assert not any(s.read_btn.isEnabled() for s in sections)
    assert not any(s.read() for s in sections)
    tab.stop_and_wait()
    qtbot.waitUntil(lambda: not tab.busy, timeout=TIMEOUT)
    qtbot.waitUntil(lambda: all(s.read_btn.isEnabled() for s in sections), timeout=TIMEOUT)


def test_measurement_never_sets_the_scope(qtbot: Any, connected: MainWindow) -> None:  # noqa: F811
    device(connected, "scope").history.clear()
    ev = _run(qtbot, connected.measure, "single_sweep")
    assert ev.state is MeasurementState.COMPLETE
    sent = {c.split()[0] for c in device(connected, "scope").history if "?" not in c}
    assert sent
    assert all(c.startswith("DATA:") for c in sent), sent  # only which trace is transferred


def test_connection_failure_is_reported(qtbot: Any, window: MainWindow) -> None:  # noqa: F811
    cfg = window.instruments.roles["osa"]
    cfg.demo, cfg.address = False, ""
    window.instruments.connect_role("osa")
    idle(qtbot)
    assert any("connection failed" in t for t in errors(window))


def test_apply_all_reports_the_rejected_field(qtbot: Any, connected: MainWindow) -> None:  # noqa: F811
    panel = connected.measure.instrument_settings
    device(connected, "osa").ignored.add("CNT")
    panel.fields["generator"]["pulse_width"].set_text(90)
    panel.fields["osa"]["center_wavelength"].set_text(1549)
    panel.fields["osa"]["span"].set_text(3)
    panel.apply_now()
    idle(qtbot)
    assert len(errors(connected)) == 1  # the centre; the span was still sent
    osa = connected.instruments.connected()["osa"]
    assert osa.get("get_span").value == pytest.approx(3)


# ---------------------------------------------------------------- adaptive scan, sequence
def _fill_scan(w: MainWindow) -> None:
    f0 = 100 * w.instruments.lab.gratings[1].f0_hz
    area = w.measure.freqscan
    area.start.setValue(f0 - 60)
    area.stop.setValue(f0 + 60)
    area.step.setValue(20)


def test_adaptive_scan_from_the_panel(qtbot: Any, connected: MainWindow) -> None:  # noqa: F811
    tab = connected.measure
    _fill_scan(connected)
    tab.freqscan.adaptive.setChecked(True)
    tab.freqscan.fine_step.setValue(5)
    plan = tab.build_plan("frequency_scan")
    assert isinstance(plan, AdaptiveScanPlan)
    ev = _run(qtbot, tab, "frequency_scan")
    assert ev.state is MeasurementState.COMPLETE
    assert ev.sweeps > 7
    assert any("window(s) found" in t for _l, t in connected.notifications.messages())


def test_fbg_search_from_the_panel(qtbot: Any, connected: MainWindow) -> None:  # noqa: F811
    tab = connected.measure
    area = tab.freqscan
    assert not area.whole_period()  # no fiber length yet
    tab.instrument_settings.fiber.setText("51046")
    f0 = area.fundamental_hz()
    assert f0 is not None
    area.start.setValue(199500)
    area.stop.setValue(201000)
    area.adaptive.setChecked(True)
    area.search.setChecked(True)
    area.pulse_start.setValue(450)
    area.step.setValue(300)
    assert "too large" in area.preview.text()
    assert area.whole_period()
    assert area.stop.value() - area.start.value() == pytest.approx(f0, abs=0.01)
    assert "too large" not in area.preview.text()
    area.passes.setValue(2)
    area.fine_step.setValue(3)
    state = area.state()
    area.search.setChecked(False)
    area.restore(state)
    assert area.state() == state
    ev = _run(qtbot, tab, "frequency_scan")
    assert ev.state is MeasurementState.COMPLETE
    assert len(area.curves) == 3  # one per pulse width
    assert area.found.count() >= 1
    assert "1550." in area.found.itemText(0)
    area.goto_btn.click()
    idle(qtbot)
    lab = connected.instruments.lab
    assert lab.frequency_hz == pytest.approx(area.found.itemData(0))
    assert lab.frequency_hz == pytest.approx(100 * lab.gratings[1].f0_hz, abs=5)


def test_manual_rbw_and_points_in_the_live_view(qtbot: Any, connected: MainWindow) -> None:  # noqa: F811
    tab = connected.measure
    _run(qtbot, tab, "single_sweep")
    view = tab.spectrum
    assert view.manual_resolution() == (None, None)
    assert view.values is not None
    auto = view.values.total_mw
    assert view.rbw.value() == pytest.approx(view.values.rbw_nm)  # read from the instrument
    assert view.points.value() == 1001
    view.rbw_mode.setCurrentIndex(1)
    view.rbw.setValue(view.rbw.value() * 2)
    assert view.values.total_mw == pytest.approx(auto / 2)
    assert "set by hand" in view.info.toPlainText()
    tile = tab.tiles.tiles["total_mw"]
    assert tile.value.text() == tile.fmt(view.values.total_mw)
    view.points_mode.setCurrentIndex(1)
    view.points.setValue(501)
    assert view.values.total_mw == pytest.approx(auto)
    state = view.state()
    view.rbw_mode.setCurrentIndex(0)
    view.points_mode.setCurrentIndex(0)
    assert view.values.total_mw == pytest.approx(auto)
    view.restore(state)
    assert view.state() == state


def test_sequence_editor(qtbot: Any, connected: MainWindow, tmp_path: Path) -> None:  # noqa: F811
    tab = connected.measure
    seq = tab.sequence
    _fill_scan(connected)
    seq.source.setCurrentIndex(seq.source.findData("frequency_scan"))
    assert seq.add_measurement()
    seq.add_wait(WaitBlock(0.0))
    seq.add_output(False)
    assert [type(b) for b in seq.blocks] == [MeasureBlock, WaitBlock, SettingsBlock]
    # edit: the inputs come back into the panels and replace the block
    tab.freqscan.step.setValue(1)
    seq.table.selectRow(0)
    seq.edit()
    assert tab.freqscan.step.value() == 20
    tab.freqscan.step.setValue(60)
    assert seq.replace()
    assert seq.blocks[0].plan.planned_steps == 3  # type: ignore[union-attr]
    seq.duplicate()
    seq.move(+1)
    assert isinstance(seq.blocks[2], MeasureBlock)
    seq.table.item(2, 1).setText("second")
    seq.table.item(2, 2).setText("2")
    assert seq.blocks[2].label == "second"
    assert seq.blocks[2].repeats == 2
    # file round trip
    before = seq.state()
    assert seq.save_file(tmp_path / "s.json")
    seq.table.selectRow(0)
    seq.delete()
    assert seq.load_file(tmp_path / "s.json")
    assert seq.state() == before
    (tmp_path / "bad.json").write_text("{}", encoding="utf-8")
    assert not seq.load_file(tmp_path / "bad.json")
    # run
    ev = _run(qtbot, tab, "sequence")
    assert ev.state is MeasurementState.COMPLETE
    assert len(ev.files) == 3
    assert open_measurement(ev.files[-1]).meta.mode is MeasurementMode.FREQUENCY_SCAN
    assert "second" in (open_measurement(ev.files[-1]).meta.notes or "")
    assert all(seq.table.item(r, 4).text() == "done" for r in range(4))
    assert not tab.busy
    assert seq.add_btn.isEnabled()


def test_empty_sequence_is_refused(connected: MainWindow) -> None:  # noqa: F811
    connected.measure.control.set_mode("sequence")
    assert not connected.measure.start()
    assert "empty" in errors(connected)[-1]


def test_wait_dialog(qtbot: Any) -> None:
    dlg = WaitDialog()
    qtbot.addWidget(dlg)
    dlg.minutes.setValue(2)
    assert dlg.block() == WaitBlock(120.0)
    dlg.kind.setCurrentIndex(1)
    assert dlg.block() == WaitUntilBlock(22, 0)


# ---------------------------------------------------------------- report
def test_report_dialog(qtbot: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    opened = []
    monkeypatch.setattr(
        QDesktopServices, "openUrl", staticmethod(lambda u: opened.append(u.toString()))
    )
    dlg = ReportDialog(["osa: Test"], "boom")
    qtbot.addWidget(dlg)
    assert "boom" in dlg.text.toPlainText()
    dlg.open_browser()
    assert "/issues/new?body=" in opened[0]
    assert set(BETA_FEATURES) == {
        "control_panel",
        "scope_control",
        "adaptive_scan",
        "sequence",
        "other_instrument",
        "profile_wizard",
        "burst",
    }


def test_traceback_in_a_report_has_no_folders() -> None:
    try:
        Path("/secret-folder/x").read_text(encoding="utf-8")
    except OSError as exc:
        text = short_traceback(type(exc), exc, exc.__traceback__)
    assert "test_control_gui.py:" in text
    assert "/tests/" not in text


def test_garbage_is_collected_only_by_the_gui_thread(qtbot: Any) -> None:
    class Cycle:
        def __init__(self) -> None:
            self.me = self

    collector = GuiGarbageCollector()
    try:
        assert not gc.isenabled()
        refs = [weakref.ref(Cycle()) for _ in range(5000)]
        assert refs[0]() is not None
        collector.check()
        assert all(r() is None for r in refs)
    finally:
        collector.stop()
        gc.enable()
