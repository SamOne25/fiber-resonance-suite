"""Compare sweeps, play bar, right-click menus and the arrangement of the tile views."""

from __future__ import annotations

from pathlib import Path

import pytest

from frsuite.io import MeasurementFile
from test_tiles_and_plots import _open, _show, opened, window  # noqa: F401 - fixtures


def _file(window, name: str) -> MeasurementFile:  # type: ignore[no-untyped-def]  # noqa: F811
    return next(m for m in window.analysis.files() if name in m.name)


@pytest.mark.gui
def test_player(qtbot) -> None:  # type: ignore[no-untyped-def]
    from frsuite.apps.analyze.player import SweepPlayer

    p = SweepPlayer()
    qtbot.addWidget(p)
    p.show()
    p.set_steps(1)
    assert not p.isEnabled()  # nothing to run through
    seen: list[int] = []
    p.moved.connect(seen.append)
    p.set_steps(3, 1)
    p.set_position(2)
    assert seen == []  # only the user and the timer report
    p.speed.setCurrentIndex(p.speed.count() - 1)
    p.toggle()
    assert p.playing
    qtbot.waitUntil(lambda: not p.playing, timeout=5000)
    assert seen == [0, 1, 2]
    p.loop.setChecked(True)
    p.toggle()
    qtbot.waitUntil(lambda: len(seen) >= 8, timeout=5000)
    assert seen[3:8] == [0, 1, 2, 0, 1]
    p.hide()
    assert not p.playing


@pytest.mark.gui
def test_compare_sweeps_list(window, opened) -> None:  # type: ignore[no-untyped-def]  # noqa: F811
    from PySide6.QtCore import Qt

    _open(window, opened)
    tab = window.analysis
    param, single = _file(window, "0003"), _file(window, "0005")
    # right click in the Data panel
    tab.select([(param, 1), (param, 2), (param, 3)])
    menu = tab.data_panel.context_menu()
    menu.actions()[0].trigger()
    page = tab.sweeps_page
    assert tab.current_page is not page  # the view stays, to collect more sweeps
    _show(window, "Compare sweeps")
    assert page.list.count() == 3
    assert page.add([(param, 2), (single, 0)]) == 1  # the other one is there already
    assert page.list.count() == len(page.table()[0]) == 4
    assert page.plot.getPlotItem().listDataItems()
    # ticks
    page.list.item(0).setCheckState(Qt.CheckState.Unchecked)
    assert [(mf.name, i) for mf, i in page.ticked_groups()] == [
        (param.name, [2, 3]),
        (single.name, [0]),
    ]
    assert len(page.table()[0]) == 3
    # one after the other
    page.overlay.setChecked(False)
    page.player.slider.setValue(3)
    assert page.list.currentRow() == 3
    assert page._current.yData.max() == pytest.approx(page.curves[3].y.max())
    # remove, take over, closed file
    page.list.clearSelection()
    page.list.setCurrentRow(0)
    page.remove_selected()
    assert page.list.count() == 3
    page.builder_btn.click()
    assert tab.current_page.title == "Plot builder"
    assert [r.sweeps for r in tab.current_page.spec.rows] == ["3-4", "all"]
    tab.select([(param, 0)])
    tab.data_panel.remove_selected()
    _show(window, "Compare sweeps")
    tab.refresh_current()
    assert [e.mf.name for e in page.entries] == [single.name]
    page.clear()
    assert page.list.count() == 0
    assert "Add to Compare" in page.message.text()


@pytest.mark.gui
def test_right_click_on_a_plot(window, opened) -> None:  # type: ignore[no-untyped-def]  # noqa: F811
    _open(window, opened)
    page = _show(window, "ParamScan")
    window.analysis.select([(_file(window, "0004"), 0)])
    window.analysis.refresh_current()
    assert "0004" in page.shown.mf.name
    texts = {a.text(): a for a in page.p_trace.getPlotItem().vb.menu.actions()}
    texts["Compare all sweeps: photodiode"].trigger()
    sweeps = window.analysis.sweeps_page
    assert window.analysis.current_page is sweeps
    assert sweeps.kind.currentData() == "pd"
    assert len(sweeps.curves) == 4
    sweeps.clear()
    page.select_sweep(2)
    texts["Add this sweep to Compare"].trigger()
    assert [e.index for e in sweeps.entries] == [2]


@pytest.mark.gui
def test_play_and_choose_a_sweep(window, opened) -> None:  # type: ignore[no-untyped-def]  # noqa: F811
    _open(window, opened)
    param = _file(window, "0003")
    window.analysis.select([(param, i) for i in range(10)])
    page = _show(window, "ParamScan")
    window.analysis.refresh_current()
    page.player.slider.setValue(4)
    assert page.current == 4
    assert page.pinned
    # one sweep chosen in the Data panel
    window.analysis.select([(param, 7)])
    window.analysis.refresh_current()
    assert page.current == 7
    assert page.player.slider.value() == 7
    page.player.slider.setValue(1)
    window.analysis.refresh_current()  # the same selection does not take over again
    assert page.current == 1


@pytest.mark.gui
def test_strongest_peak_and_peak_level_are_aligned(window, opened) -> None:  # type: ignore[no-untyped-def]  # noqa: F811
    _open(window, opened)
    page = _show(window, "FreqScan")
    window.analysis.refresh_current()
    s, d = page.scan, page.lengths.data
    upper, lower = page.lengths.scan_plot, page.p_level

    def places(plot, x):  # type: ignore[no-untyped-def]
        lo, hi = plot.getPlotItem().vb.viewRange()[0]
        return (x - lo) / (hi - lo)

    f, dt = page.lengths.scan_x(), page._x(s.x)[d.sweep_index]
    assert places(upper, f) == pytest.approx(places(lower, dt), abs=1e-6)
    lower.setXRange(float(dt.min()) / 2, float(dt.max()) / 2, padding=0)
    assert places(upper, f) == pytest.approx(places(lower, dt), abs=1e-6)


@pytest.mark.gui
def test_markers_are_an_option(window, opened) -> None:  # type: ignore[no-untyped-def]  # noqa: F811
    import pyqtgraph as pg

    _open(window, opened)
    page = _show(window, "FreqScan")
    window.analysis.refresh_current()
    page.show_markers.setChecked(False)

    def lines() -> int:
        return sum(isinstance(i, pg.InfiniteLine) for i in page.p_level.getPlotItem().items)

    page.setup.markers.setText("")
    page.setup.markers.editingFinished.emit()
    assert not page.show_markers.isEnabled()
    none = lines()
    page.setup.markers.setText("splice = 30 ns")
    page.setup.markers.editingFinished.emit()
    assert page.show_markers.isEnabled()
    assert lines() == none
    page.show_markers.setChecked(True)
    assert lines() == none + 1


@pytest.mark.gui
def test_plots_use_the_dark_theme(qtbot, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    from PySide6.QtWidgets import QApplication

    from frsuite.apps.suite.main_window import MainWindow
    from frsuite.core.settings import Settings
    from frsuite.gui_common.theme import apply_theme

    s = Settings(path=tmp_path / "cfg" / "settings.json")
    s.set("general.theme", "dark")
    try:
        w = MainWindow(s, "analyze", show_startup_hints=False)
        qtbot.addWidget(w)
        assert w.analysis.sweeps_page.plot.backgroundBrush().color().lightness() < 60
    finally:
        apply_theme(QApplication.instance(), "light")  # type: ignore[arg-type]


@pytest.mark.gui
def test_data_button_and_tab_bars(qtbot, window, opened, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]  # noqa: F811
    from PySide6.QtWidgets import QTabBar

    _open(window, opened)
    window.resize(1500, 950)
    window.show()
    page = _show(window, "FreqScan")
    qtbot.wait(200)
    btn, dock = window.analysis.data_btn, window.docks.docks["data"]
    assert btn.isChecked()
    btn.click()
    assert dock.isHidden()
    btn.click()
    assert not dock.isHidden()

    def bars() -> list[set[str]]:
        return [
            {b.tabText(i) for i in range(b.count())}
            for b in page.panels.findChildren(QTabBar)
            if b.isVisible() and b.count() > 1
        ]

    # one bar per stack, no bars of earlier layouts over the plots
    assert len(bars()) == 4
    page.reset_layout()
    qtbot.wait(50)
    assert len(bars()) == 4
    # a new stack gets its bar
    page.panels.put(["level"], 0)
    qtbot.wait(50)
    assert {"Strongest peak over frequency", "Length map", "Peak level"} in bars()
