"""Tiles as own windows, the way back, and the state of the panels at the start."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from frsuite.acquisition.plan import FrequencyScanPlan, PlanError

pytest.importorskip("PySide6")
from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, QSize, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication

pytestmark = pytest.mark.gui


@pytest.fixture
def start(qtbot, tmp_path: Path):  # type: ignore[no-untyped-def]
    """Start the program, optionally again with what it saved."""
    from frsuite.apps.suite.main_window import MainWindow
    from frsuite.core.settings import Settings

    def make(app_name: str = "analyze") -> Any:
        w = MainWindow(
            Settings(path=tmp_path / "cfg" / "settings.json"), app_name, show_startup_hints=False
        )
        qtbot.addWidget(w)
        w.resize(1500, 950)
        w.show()
        qtbot.wait(50)
        return w

    return make


def _tabs(page: Any) -> list[list[str]]:
    """Tiles per place."""
    return [list(g.keys) for g in page.panels.places]


def _drag(widget: Any, start: QPoint, *stops: QPoint) -> None:
    """Press, move over the points of the screen and release at the last one."""
    left, none = Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton
    kinds = QEvent.Type

    def send(kind: QEvent.Type, where: QPoint, button: Qt.MouseButton) -> None:
        pos = QPointF(widget.mapFromGlobal(where))
        held = none if kind == kinds.MouseButtonRelease else left
        no_key = Qt.KeyboardModifier.NoModifier
        event = QMouseEvent(kind, pos, QPointF(where), button, held, no_key)
        QApplication.sendEvent(widget, event)

    send(kinds.MouseButtonPress, start, left)
    for stop in stops:
        send(kinds.MouseMove, stop, none)
    send(kinds.MouseButtonRelease, stops[-1], left)


def _title(group: Any) -> QPoint:
    return group.bar.mapToGlobal(QPoint(60, 12))


def _tab(group: Any, key: str) -> QPoint:
    return group.tabs.mapToGlobal(group.tabs.tabRect(group.keys.index(key)).center())


def _target(page: Any, place: int) -> QPoint:
    return page.panels.mapToGlobal(page.panels.place_rects()[place].center())


def test_data_button_shows_the_state_at_the_start(start) -> None:  # type: ignore[no-untyped-def]
    w = start()
    assert w.analysis.data_btn.isChecked()
    w.analysis.data_btn.click()
    w.close()
    again = start()
    docks = again.docks.docks
    assert docks["data"].isHidden()
    assert not again.analysis.data_btn.isChecked()
    again.analysis.data_btn.click()  # one click opens both panels again
    assert not docks["data"].isHidden()
    assert not docks["files"].isHidden()
    assert again.analysis.data_btn.isChecked()


def test_title_moves_all_tabs(qtbot, start, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    page = start().analysis.dtscan
    tiles = page.panels
    # the screen of the tests is smaller than the main window
    monkeypatch.setattr(tiles, "_on_screen", lambda rect: rect)
    before = _tabs(page)
    top = tiles.places[0]
    tiles.bring("length")
    here = _title(top)
    # beside every drop area: one own window with both tabs, where the mouse let go
    away = tiles.mapToGlobal(QPoint(300, 8))
    _drag(top.bar, here, here + QPoint(40, 5), away)
    qtbot.waitUntil(lambda: len(tiles.windows) == 1)
    window = tiles.windows[0]
    assert window.keys == ["peaks", "length"]
    assert window.current() == "length"
    assert window.isVisible()
    assert window.isWindow()
    assert (_title(window) - away).manhattanLength() <= 2
    assert not top.isVisible()  # the neighbour below takes the room
    qtbot.wait(20)
    assert tiles.places[1].height() > 0.95 * tiles.height()
    # the window is dropped onto the empty place
    assert not tiles._areas.isVisible()
    _drag(window.bar, _title(window), away + QPoint(30, 30), _target(page, 0))
    qtbot.waitUntil(lambda: not tiles.windows)
    assert _tabs(page) == before
    assert tiles.in_front("length")
    # onto a place in use: more tabs there
    _drag(top.bar, _title(top), _target(page, 2))
    qtbot.waitUntil(lambda: not top.keys)
    assert tiles.places[2].keys == ["spec", "heat", "peaks", "length"]
    # a short twitch and the own drop area change nothing
    right = tiles.places[2]
    _drag(right.bar, _title(right), _title(right) + QPoint(11, 0))
    _drag(right.bar, _title(right), _target(page, 2))
    qtbot.wait(20)
    assert not tiles.windows
    assert len(right.keys) == 4
    page.reset_layout()
    assert _tabs(page) == before


def test_window_of_a_missing_screen(start) -> None:  # type: ignore[no-untyped-def]
    tiles = start().analysis.dtscan.panels
    tiles.undock("heat", at=QRect(9000, 9000, 500, 300))
    window = tiles.windows[0]
    assert window.screen().availableGeometry().contains(window.geometry().center())


def test_tab_moves_alone(qtbot, start) -> None:  # type: ignore[no-untyped-def]
    page = start().analysis.dtscan
    tiles = page.panels
    before = _tabs(page)
    top = tiles.places[0]
    tab = _tab(top, "length")
    _drag(top.tabs, tab, tab + QPoint(0, 8))  # still in the row
    qtbot.wait(20)
    assert not tiles.windows
    _drag(top.tabs, tab, tab + QPoint(0, 60), _target(page, 3))
    qtbot.waitUntil(lambda: tiles.group_of("length") is tiles.places[3])
    assert top.keys == ["peaks"]
    assert not top.tabs.isVisible()
    assert tiles.in_front("length")
    # out of an own window with two tabs, too
    tiles.undock("spec", "heat")
    window = tiles.windows[0]
    tab = _tab(window, "heat")
    _drag(window.tabs, tab, tab + QPoint(0, 90), _target(page, 0))
    qtbot.waitUntil(lambda: top.keys == ["peaks", "heat"])
    assert window.keys == ["spec"]
    # a place whose column is empty can be reached
    left, right = tiles.place_rects()[0], tiles.place_rects()[3]
    assert left.right() < right.left()
    page.reset_layout()
    assert _tabs(page) == before
    assert not tiles.windows


def test_buttons_of_the_title(qtbot, start) -> None:  # type: ignore[no-untyped-def]
    page = start().analysis.dtscan
    tiles = page.panels
    before = _tabs(page)
    tiles.places[2].bar.window_btn.click()
    qtbot.waitUntil(lambda: len(tiles.windows) == 1)
    window = tiles.windows[0]
    size = window.size()
    window.bar.max_btn.click()
    assert window.geometry() == window.screen().availableGeometry()
    window.bar.max_btn.click()
    assert window.size() == size
    window.bar.back_btn.click()
    qtbot.waitUntil(lambda: _tabs(page) == before)
    # closed as a window, a tile comes back at its place in the view
    tiles.undock("heat")
    tiles.windows[0].bar.close_btn.click()
    qtbot.waitUntil(lambda: not page.shows("heat"))
    page.toggles["heat"].setChecked(True)
    assert _tabs(page) == before
    # Alt+F4 loses nothing
    tiles.undock("spec", "heat")
    tiles.windows[0].close()
    qtbot.waitUntil(lambda: _tabs(page) == before)
    # the edge of a window changes its size
    tiles.undock("heat")
    window = tiles.windows[0]
    edge = next(e for e in window._edges if (e.dx, e.dy) == (1, 1))
    corner = edge.mapToGlobal(QPoint(3, 3))
    size = window.size()
    _drag(edge, corner, corner + QPoint(50, 30))
    assert window.size() == size + QSize(50, 30)


def test_own_windows_open_with_their_view(qtbot, start) -> None:  # type: ignore[no-untyped-def]
    w = start()
    w.analysis.dtscan.panels.undock("spec", "heat")
    w.analysis.dtscan.panels.columns = 0.3
    w.close()
    w = start("suite")  # starts with the overview
    tiles = w.analysis.dtscan.panels
    assert not tiles.windows[0].isVisible()
    w.close()  # never shown: the arrangement is kept
    w = start("suite")
    tiles = w.analysis.dtscan.panels
    w.show_analysis_page(0)
    qtbot.waitUntil(tiles.windows[0].isVisible, timeout=2000)
    assert tiles.windows[0].keys == ["spec", "heat"]
    assert tiles.columns == 0.3
    tiles.dock_back("spec")
    assert tiles.places[2].keys == ["spec"]
    tiles.dock_back("heat")
    assert tiles.places[2].keys == ["spec", "heat"]


def test_damaged_or_old_arrangement(start) -> None:  # type: ignore[no-untyped-def]
    page = start().analysis.dtscan
    before = _tabs(page)
    path = page.panels.layout_file
    path.parent.mkdir(parents=True, exist_ok=True)
    for text in ('{"__last__": {"state": "AAAA"}}', "[1]", "{", '{"places": [{"tiles": 3}]}'):
        path.write_text(text, encoding="utf-8")
        assert not page.panels.restore_last()
        assert _tabs(page) == before


def test_crosstalk_can_be_switched_on(start, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from frsuite.apps.analyze import length_tiles

    monkeypatch.setattr(length_tiles, "SHOW_CROSSTALK", True)
    page = start().analysis.dtscan
    assert page.shows("cross")
    assert page.panels.tab_mates("cross") == {"spec", "heat"}


def test_tiny_step_does_not_block() -> None:
    plan = FrequencyScanPlan(1.0, 1e6, 1e-6)
    with pytest.raises(PlanError, match="too many"):
        plan.check()


def test_unknown_unit_of_the_fiber_length(start, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from frsuite.core.model import Quantity

    tab = start("suite").measure
    monkeypatch.setattr(
        tab.instrument_settings, "setup", lambda: {"fiber_length": Quantity(5.0, "furlong")}
    )
    assert tab._fiber_length() is None
