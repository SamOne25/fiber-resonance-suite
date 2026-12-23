"""Guided tour through the main window."""

from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QWidget

from frsuite.apps.suite.main_window import TOUR_HINT, MainWindow
from frsuite.core.settings import Settings

pytestmark = pytest.mark.gui


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(path=tmp_path / "cfg" / "settings.json")


def _window(qtbot, settings: Settings, app: str = "suite", hints: bool = False) -> MainWindow:  # type: ignore[no-untyped-def]
    w = MainWindow(settings, app, demo=True, show_startup_hints=hints, only=app != "suite")
    qtbot.addWidget(w)
    w.resize(1400, 900)
    w.show()
    qtbot.waitExposed(w)
    return w


@pytest.mark.parametrize(("app", "pages"), [("suite", 12), ("measure", 9), ("analyze", 5)])
def test_every_page_frames_something(qtbot, settings: Settings, app: str, pages: int) -> None:  # type: ignore[no-untyped-def]
    w = _window(qtbot, settings, app)
    w.docks.docks["instruments"].hide()
    before = [(k, d.isHidden()) for k, d in w.docks.docks.items()]
    tab = w.tabs.currentIndex()
    w.start_tour()
    tour = w.tour
    assert tour is not None
    assert len(tour.steps) == pages
    for i in range(pages):
        qtbot.wait(10)
        widgets = [c for c in w.children() if isinstance(c, QWidget) and c.isVisible()]
        assert widgets[-1] is tour, f"{tour.title.text()}: {widgets[-1]} lies above the tour"
        assert tour.index == i
        assert tour._hole.isValid(), tour.title.text()
        assert tour.rect().contains(tour.card.geometry()), tour.title.text()
        tour.next.click()
    assert w.tour is None
    assert w.tabs.currentIndex() == tab
    assert [(k, d.isHidden()) for k, d in w.docks.docks.items()] == before


def test_only_at_the_first_start(  # type: ignore[no-untyped-def]
    qtbot, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("frsuite.apps.suite.main_window.show_hint", lambda *_a, **_k: False)
    w = _window(qtbot, settings, hints=True)
    qtbot.waitUntil(lambda: w.tour is not None, timeout=5000)
    assert w.tour is not None
    w.tour.never.setChecked(False)
    w.tour.skip.click()
    assert not settings.hint_hidden(TOUR_HINT)
    w.start_tour()
    assert w.tour is not None
    w.tour.skip.click()
    assert settings.path is not None
    stored = Settings.load(settings.path)
    assert stored.hint_hidden(TOUR_HINT)
    again = _window(qtbot, stored, hints=True)
    qtbot.wait(500)
    assert again.tour is None


def test_keys_do_not_reach_the_window(qtbot, settings: Settings) -> None:  # type: ignore[no-untyped-def]
    w = _window(qtbot, settings)
    w.start_tour()
    tour = w.tour
    assert tour is not None
    qtbot.keyClick(tour, Qt.Key.Key_F5)
    assert not w.measure.busy
    qtbot.keyClick(tour, Qt.Key.Key_Right)
    qtbot.keyClick(tour, Qt.Key.Key_Return)
    assert tour.index == 2
    qtbot.keyClick(tour, Qt.Key.Key_Left)
    assert tour.index == 1
    for _ in range(6):
        tour.focusNextPrevChild(True)
        assert tour.isAncestorOf(tour.focusWidget())
    qtbot.keyClick(tour, Qt.Key.Key_Escape)
    assert w.tour is None


def test_not_during_a_measurement(  # type: ignore[no-untyped-def]
    qtbot, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = _window(qtbot, settings)
    with monkeypatch.context() as m:
        m.setattr(type(w.measure), "busy", property(lambda _self: True))
        w.start_tour()
        assert w.tour is None


def test_closing_the_window_keeps_the_layout(qtbot, settings: Settings) -> None:  # type: ignore[no-untyped-def]
    w = _window(qtbot, settings)
    w.docks.docks["instruments"].hide()
    w.start_tour()
    assert w.tour is not None
    w.tour.go(1)
    assert not w.docks.docks["instruments"].isHidden()
    w.close()
    assert w.docks.docks["instruments"].isHidden()
    assert not settings.hint_hidden(TOUR_HINT)
