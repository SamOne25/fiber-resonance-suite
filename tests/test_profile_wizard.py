"""Assistant for new instruments, generator limits and beta notices in the GUI (simulated)."""

from __future__ import annotations

from importlib import resources
from typing import Any

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")
pytest.importorskip("pyqtgraph")

from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QMessageBox

from frsuite.apps.suite.main_window import MainWindow
from frsuite.gui_common.profile_wizard import ProfileWizard
from frsuite.gui_common.settings_dialog import SettingsDialog
from test_control_gui import idle
from test_measure_gui import TIMEOUT, connected, settings, window  # noqa: F401

pytestmark = pytest.mark.gui


def answer(**changes: str) -> str:
    """Shipped generator profile as the answer of an AI, under another name."""
    folder = resources.files("frsuite.instruments") / "profiles"
    text = (folder / "keysight_33500b.yaml").read_text(encoding="utf-8")
    text = text.replace("id: keysight-33500b", "id: example-1000")
    text = text.replace("label: Keysight 33500B (channel 1)", "label: Example 1000")
    for old, new in changes.items():
        text = text.replace(old, new)
    return f"Sure!\n```yaml\n{text}```"


@pytest.fixture
def wizard(window: MainWindow, monkeypatch: pytest.MonkeyPatch) -> ProfileWizard:  # noqa: F811
    w = window.new_instrument()
    w.first.role.setCurrentIndex(w.first.role.findData("generator"))
    w.first.name.setText("Example 1000")
    monkeypatch.setattr(w.test, "confirm", lambda _text: True)
    return w


def to_test_page(w: ProfileWizard, text: str) -> None:
    w.next()
    w.answer.answer.setPlainText(text)
    w.next()
    w.commands.seen.setChecked(True)
    w.next()
    assert w.currentPage() is w.test
    w.test.demo.setChecked(True)


def test_whole_way(qtbot: Any, window: MainWindow, wizard: ProfileWizard) -> None:  # noqa: F811
    told: list[tuple[str, str]] = []
    wizard.feedback_requested.disconnect()
    wizard.feedback_requested.connect(lambda *a: told.append(a))
    wizard.first.copy()
    assert "Example 1000" in QGuiApplication.clipboard().text()
    wizard.next()
    page = wizard.answer
    page.answer.setPlainText(wizard.first.request.toPlainText())  # the request is no answer
    assert not page.isComplete()
    page.again.click()
    assert "Please correct them" in QGuiApplication.clipboard().text()
    page.answer.setPlainText(answer())
    assert page.isComplete(), page.report.toPlainText()
    wizard.next()
    assert not wizard.commands.isComplete()  # has to be confirmed
    assert "set_output" in wizard.commands.table.item(0, 0).text()  # type: ignore[union-attr]
    wizard.commands.seen.setChecked(True)
    wizard.next()
    wizard.test.demo.setChecked(True)
    window.instruments.lab.output_on = False
    assert wizard.test.start()
    assert not wizard.test.isComplete()
    qtbot.waitUntil(lambda: not wizard.test.running, timeout=TIMEOUT)
    assert "none failed" in wizard.test.state.text()
    assert not window.instruments.lab.output_on
    wizard.next()
    assert "not tested" not in wizard.last.info.text()
    wizard.last.share.setChecked(True)
    target = wizard.target()
    wizard.accept()
    idle(qtbot)
    assert target.exists()
    assert told == [("Example 1000", "example-1000")]
    cfg = window.instruments.roles["generator"]
    assert (cfg.profile, cfg.demo) == (str(target), True)
    # connecting it shows the beta notice once, with the feedback button
    window.instruments.connect_role("generator")
    qtbot.waitUntil(lambda: "generator" in window.instruments.connected(), timeout=TIMEOUT)
    idle(qtbot)
    notes = [t for _l, t in window.notifications.messages() if "Example 1000: this program" in t]
    assert len(notes) == 1
    section = window.measure.instrument_control.sections["generator"]
    assert section.feedback_btn.isVisibleTo(section)


def test_test_needs_consent(window: MainWindow, wizard: ProfileWizard, monkeypatch: Any) -> None:  # noqa: F811
    asked: list[str] = []
    monkeypatch.setattr(wizard.test, "confirm", lambda text: bool(asked.append(text)))
    to_test_page(wizard, answer())
    assert not wizard.test.start()
    assert "SOUR1:FREQ" in asked[0]
    assert "OUTP1 ON" not in asked[0]
    assert not wizard.test.running
    wizard.test.demo.setChecked(False)
    assert not wizard.test.start()  # no address
    assert "address" in wizard.test.state.text()
    monkeypatch.setattr(wizard.test, "busy", lambda: True)
    assert not wizard.test.start()
    assert "measurement is running" in wizard.test.state.text()


@pytest.mark.parametrize("leave", ["back", "reject"])
def test_leaving_during_the_test(
    qtbot: Any,
    window: MainWindow,  # noqa: F811
    wizard: ProfileWizard,
    leave: str,
) -> None:
    to_test_page(wizard, answer())
    page = wizard.test
    assert page.start()
    getattr(wizard, leave)()
    idle(qtbot)
    assert not page.running
    assert page.instrument is None
    assert page.results == []


def test_known_instruments_have_no_notice(connected: MainWindow) -> None:  # noqa: F811
    for section in connected.measure.instrument_control.sections.values():
        assert not section.feedback_btn.isVisibleTo(section)
    assert not [t for _l, t in connected.notifications.messages() if "(BETA)" in t]


def test_limits_in_settings_and_control(
    qtbot: Any,
    connected: MainWindow,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    control = connected.measure.instrument_control
    assert "none" in control.limits.text()
    dialog = SettingsDialog(connected.settings, connected)
    field = dialog.editors["limits.max_frequency_hz"]
    assert field.text() == ""  # type: ignore[attr-defined]
    dialog.show_setting("limits.max_frequency_hz")
    asked: list[str] = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a: asked.append(a[2]))
    field.setText("many")  # type: ignore[attr-defined]
    assert not dialog.apply()
    assert asked
    field.setText("250000")  # type: ignore[attr-defined]
    dialog.editors["limits.max_peak_current_ma"].setText("400")  # type: ignore[attr-defined]
    dialog.editors["limits.supply_voltage_v"].setText("12")  # type: ignore[attr-defined]
    dialog.editors["limits.series_resistance_ohm"].setText("20")  # type: ignore[attr-defined]
    assert dialog.apply()
    connected.instruments.set_limits(
        type(connected.instruments.guard.limits).from_settings(connected.settings)
    )
    assert "250000" in control.limits.text().replace(" ", "")
    assert "600 mA" in control.limits.text()
    # instrument control: refused with a message
    section = control.sections["generator"]
    section.read()
    idle(qtbot)
    before = connected.instruments.lab.frequency_hz
    section.fields[(None, "frequency")].set_text(300_000)
    section.send()
    idle(qtbot)
    assert connected.instruments.lab.frequency_hz == before
    assert any(
        "above the limit" in t for lv, t in connected.notifications.messages() if lv == "error"
    )
    # measurement: does not start
    tab = connected.measure
    tab.control.set_mode("frequency_scan")
    tab.freqscan.start.setValue(249_000)
    tab.freqscan.stop.setValue(251_000)
    tab.freqscan.step.setValue(500)
    assert not tab.start()
    assert any("250500" in t.replace(" ", "") for _l, t in connected.notifications.messages())


def test_burst_fields(qtbot: Any, connected: MainWindow) -> None:  # noqa: F811
    tab = connected.measure
    fields = tab.instrument_settings.fields["generator"]
    fields["burst"].set_text(1)
    tab.control.set_mode("single_sweep")
    assert not tab.start()  # number and period are missing
    fields["burst_cycles"].set_text(10)
    fields["burst_period"].set_text(100)  # ms
    tab.last_finished = None
    assert tab.start(), connected.notifications.messages()
    qtbot.waitUntil(lambda: tab.last_finished is not None, timeout=TIMEOUT)
    lab = connected.instruments.lab
    assert (lab.burst_on, lab.burst_cycles, lab.burst_period_s) == (True, 10, pytest.approx(0.1))
