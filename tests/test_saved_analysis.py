"""Marked ranges, saved settings and movable markers of the FreqScan view."""

from __future__ import annotations

import json
import shutil
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
from tests.test_freqscan_dt import SETUP, scan_file  # noqa: F401 - fixture

from frsuite.analysis.freqscan_dt import (
    DtSettings,
    free_markers,
    marker_lines,
    parse_markers,
    place_marker,
    remove_marker,
    rename_marker,
    save_preset,
)
from frsuite.io.range_kinds import DEFAULT_KINDS, KindList, RangeKind, new_key
from frsuite.io.saved_analysis import (
    SavedAnalysis,
    ScanRange,
    analysis_path,
    load_analysis,
    save_analysis,
)


# ------------------------------------------------------------------ file
def test_round_trip_leaves_the_measurement_alone(tmp_path: Path) -> None:
    npz = tmp_path / "0002_FreqScan_120000.npz"
    npz.write_bytes(b"data")
    assert load_analysis(npz).ranges == []
    path = save_analysis(
        npz,
        SavedAnalysis([ScanRange(2000.3, 2000.1, "ghost", "side peak")], {"cwl": True}, {"n": 1}),
    )
    assert path.name == "0002_FreqScan_120000.analysis.json"
    back = load_analysis(npz)
    assert back.ranges == [ScanRange(2000.1, 2000.3, "ghost", "side peak")]
    assert (back.view, back.parameters) == ({"cwl": True}, {"n": 1})
    assert back.edited is not None
    assert npz.read_bytes() == b"data"


@pytest.mark.parametrize(
    "text",
    [
        "{",
        "[]",
        '{"schema": "x"}',
        '{"schema": "frsuite-analysis", "schema_version": 99}',
        '{"schema": "frsuite-analysis", "ranges": [{"from": 1}]}',
    ],
)
def test_damaged_file(tmp_path: Path, text: str) -> None:
    npz = tmp_path / "a.npz"
    analysis_path(npz).write_text(text, encoding="utf-8")
    with pytest.raises(ValueError, match="cannot be read"):
        load_analysis(npz)


# ------------------------------------------------------------------ markers
def test_dependent_markers() -> None:
    text = "reflector = ±3 m; half = 1/2 * reflector; third = 0,25 × reflector"
    values = [(n, v, u, b) for n, v, u, b in parse_markers(text)]
    assert values == [
        ("reflector", 3.0, "m", True),
        ("half", 1.5, "m", True),
        ("third", 0.75, "m", True),
    ]
    assert free_markers(text) == [(0, "reflector")]
    with pytest.raises(ValueError, match="no marker"):
        parse_markers("half = 1/2 * reflector; reflector = 3 m")
    with pytest.raises(ValueError, match="1/2"):
        parse_markers("a = 1 m; b = 1/0 * a")


def test_place_marker() -> None:
    # without markers: one and its half
    first = replace(SETUP, markers=place_marker(DtSettings(), 20.0))
    at = dict(marker_lines(first)[::2])
    assert at["marker"] == pytest.approx(20, rel=1e-3)
    assert at["half marker"] == pytest.approx(10, rel=1e-3)
    # numbers whose name contains the moved one follow, the others stay
    cfg = DtSettings(markers="reflector = ±3 m; half reflector = ±1.5 m; splice = 30 ns")
    moved = replace(cfg, markers=place_marker(cfg, -40.0))
    assert "half reflector = 0.5 * reflector" in moved.markers
    at = dict(marker_lines(moved)[::2])
    assert at["reflector"] == pytest.approx(40, rel=1e-3)
    assert at["half reflector"] == pytest.approx(20, rel=1e-3)
    assert dict(marker_lines(moved))["splice"] == 30
    moved = replace(moved, markers=place_marker(moved, -12.0, 2))  # without ±: with sign
    assert dict(marker_lines(moved))["splice"] == -12
    added = parse_markers(place_marker(cfg, 5.0, None))
    assert [m[0] for m in added] == ["reflector", "half reflector", "splice", "marker"]


# ------------------------------------------------------------------ view
@pytest.fixture
def page(qtbot, tmp_path: Path, scan_file: Path):  # type: ignore[no-untyped-def]  # noqa: F811
    from frsuite.apps.analyze.dtscan_page import own_preset_path
    from frsuite.apps.suite.main_window import MainWindow
    from frsuite.core.settings import Settings

    second = scan_file.with_name("0009_FreqScan_130000.npz")
    shutil.copy(scan_file, second)
    if scan_file.with_suffix(".json").exists():
        shutil.copy(scan_file.with_suffix(".json"), second.with_suffix(".json"))

    save_preset(own_preset_path(), SETUP)  # used at the start: the tests run in legacy mode

    def make():  # type: ignore[no-untyped-def]
        s = Settings(path=tmp_path / "cfg" / "settings.json")
        w = MainWindow(s, "analyze", show_startup_hints=False)
        qtbot.addWidget(w)
        w.analysis.open_paths([scan_file, second])
        w.show_analysis_page([p.title for p in w.analysis.pages].index("FreqScan"))
        w.analysis.refresh_current()
        p = w.analysis.dtscan
        p.window_ = w  # keep it
        return p

    return make


def _regions(plot) -> list[tuple[float, float]]:  # type: ignore[no-untyped-def]
    import pyqtgraph as pg

    return [i.getRegion() for i in plot.getPlotItem().items if isinstance(i, pg.LinearRegionItem)]


@pytest.mark.gui
def test_mark_ranges(page) -> None:  # type: ignore[no-untyped-def]
    p = page()
    path = p.mf.path
    raw = path.read_bytes()
    p.select_sweep(20)
    f = p.scan.f_hz
    p.mark_range("ghost")
    assert analysis_path(path).exists()
    r = p.marks.ranges[0]
    assert (r.start, r.stop) == pytest.approx((f[17], f[23]))
    rows, _extra = p.table()
    assert [x["sweep"] for x in rows if x["marked"]] == list(range(18, 25))
    # drawn at the right place on every axis, also after the plots were drawn again
    p._draw()
    assert _regions(p.lengths.scan_plot)[0] == pytest.approx((r.start, r.stop))
    for k in range(3):
        p.axis.setCurrentIndex(k)
        x = p._x(p.scan.x)
        assert _regions(p.p_level)[0] == pytest.approx((x[17], x[23]))
    assert np.allclose(p._x(p.scan.x), f)  # the third axis is the frequency
    # an edge moved in one plot moves the others
    p.marks._moved(0, 0, _moved_region(p, f[10], f[23]))
    assert p.marks.ranges[0].start == pytest.approx(f[10])
    assert _regions(p.p_level)[0][0] == pytest.approx(f[10])
    p.marks._drop(0)
    p.marks._update(0)
    p.marks.table.item(0, 6).setText("side peak")
    assert load_analysis(path).ranges[0].text == "side peak"
    assert "Ghost peak: side peak" in p.marks.names(12)
    # the other scan has no ranges; back again they are there
    here = p.file.currentIndex()
    p.file.setCurrentIndex(1 - here)
    assert p.marks.table.rowCount() == 0
    assert not _regions(p.p_level)
    p.file.setCurrentIndex(here)
    assert p.marks.table.rowCount() == 1
    p.marks.table.selectRow(0)
    p.marks.remove_selected()
    assert load_analysis(path).ranges == []
    assert path.read_bytes() == raw


def _moved_region(p, a: float, b: float):  # type: ignore[no-untyped-def]
    import pyqtgraph as pg

    return pg.LinearRegionItem((a, b))


@pytest.mark.gui
def test_settings_are_stored_per_measurement(page) -> None:  # type: ignore[no-untyped-def]
    p = page()
    path, here = p.mf.path, p.file.currentIndex()
    p.delta.setChecked(True)
    p.save_settings()
    assert p.saved_label.text() == "Saved settings"
    p.setup.margin.setValue(12.0)
    p.wl_value.setCurrentIndex(1)
    p.ref_band.setCurrentIndex(1)
    p.heat_x.setCurrentIndex(2)
    assert "not saved" in p.saved_label.text()
    p.save_settings()
    band = p.ref_band.currentData()
    # the general settings of before are back for another measurement
    p.file.setCurrentIndex(1 - here)
    assert p.delta.isChecked()  # was general when first saved
    assert p.setup.margin.value() == SETUP.lasing_margin_db
    assert (p.wl_value.currentIndex(), p.heat_x.currentIndex()) == (0, 0)
    assert p.saved_label.text() == ""
    p.file.setCurrentIndex(here)
    assert p.setup.margin.value() == 12.0
    assert (p.wl_value.currentIndex(), p.heat_x.currentIndex()) == (1, 2)
    assert p.scan.ref_band == p.ref_band.currentData() == band
    # and in a new program
    q = page()
    q.file.setCurrentIndex(here)
    assert q.mf.path == path
    assert q.saved_label.text().startswith("Saved settings")
    assert q.setup.margin.value() == 12.0
    q.remove_settings()
    assert load_analysis(path).view is None


@pytest.mark.gui
def test_unreadable_file_is_not_overwritten(page) -> None:  # type: ignore[no-untyped-def]
    p = page()
    path = analysis_path(p.mf.path)
    path.write_text("{", encoding="utf-8")
    p.ctx.store.keep_only([])
    p.select_sweep(20)
    p.mark_range("good")
    assert path.read_text(encoding="utf-8") == "{"


@pytest.mark.gui
def test_damaged_settings_fall_back(page, scan_file: Path) -> None:  # type: ignore[no-untyped-def]  # noqa: F811
    analysis_path(scan_file).write_text(
        json.dumps({"schema": "frsuite-analysis", "view": {"setup": {"unknown": 1}}}),
        encoding="utf-8",
    )
    p = page()
    p.file.setCurrentIndex(next(i for i, mf in enumerate(p._files) if mf.path == scan_file))
    assert p.scan is not None


class _Click:
    """A click in the middle of a plot."""

    def __init__(self, plot, button) -> None:  # type: ignore[no-untyped-def]
        self.vb, self._button = plot.getPlotItem().vb, button

    def button(self):  # type: ignore[no-untyped-def]
        return self._button

    def scenePos(self):  # type: ignore[no-untyped-def]  # noqa: N802
        return self.vb.sceneBoundingRect().center()

    def x(self) -> float:
        return float(self.vb.mapSceneToView(self.scenePos()).x())

    def accept(self) -> None:
        pass


@pytest.mark.gui
def test_markers_are_set_in_the_mark_area(page) -> None:  # type: ignore[no-untyped-def]
    from PySide6.QtCore import Qt

    p = page()
    p.setup.set_markers("reflector = ±3 m; half reflector = ±1.5 m")
    text = p.setup.markers.text()
    # the other plots only show the marks
    middle = Qt.MouseButton.MiddleButton
    p._clicked(p.p_level, _Click(p.p_level, middle))
    assert p.setup.markers.text() == text
    p._draw()
    area = p.area
    area.plot.grab()  # the view is calculated when it is drawn
    click = _Click(area.plot, middle)
    x = click.x()
    p._clicked(area.plot, click)
    at = marker_lines(p.setup.settings())
    assert p.show_markers.isChecked()
    assert abs(at[0][1]) == pytest.approx(abs(x), rel=1e-2, abs=1e-2)
    assert at[2][1] == pytest.approx(at[0][1] / 2, rel=1e-2)
    # the left button only with the tool
    text = p.setup.markers.text()
    left = _Click(area.plot, Qt.MouseButton.LeftButton)
    area.tools["sweep"].setChecked(True)
    p._clicked(area.plot, left)
    assert p.setup.markers.text() == text
    area.tools["marker"].setChecked(True)
    area.entry.setCurrentIndex(area.entry.findData(-1))
    p._clicked(area.plot, left)
    assert [m[0] for m in parse_markers(p.setup.markers.text())][-1] == "marker"
    assert area.entry.currentText() == "marker"  # the next click moves it
    # list: rename, move, remove
    area.marker_table.item(0, 0).setText("mirror")
    assert "half reflector = 0.5 * mirror" in p.setup.markers.text()
    area.marker_table.item(0, 1).setText("15")
    assert marker_lines(p.setup.settings())[0][1] == pytest.approx(15, rel=1e-3)
    assert area.marker_table.item(1, 1).text().startswith("±7.5")
    area.marker_table.item(0, 1).setText("no number")
    assert area.marker_table.item(0, 1).text().startswith("±15")
    area.marker_table.selectRow(0)
    area._remove_marker()
    assert marker_lines(p.setup.settings())[0] == ("half reflector", pytest.approx(7.5, rel=1e-3))


@pytest.mark.gui
def test_ranges_are_drawn_in_the_mark_area(page) -> None:  # type: ignore[no-untyped-def]
    import pyqtgraph as pg

    p = page()
    area, x = p.area, p._x(p.scan.x)
    f = p.scan.f_hz
    area.choose_kind("anomaly")
    step = x[1] - x[0]
    area.range_drawn(x[14] + 0.3 * step, x[10] - 0.3 * step)  # in any direction
    r = p.marks.ranges[0]
    assert (r.kind, r.start, r.stop) == ("anomaly", pytest.approx(f[10]), pytest.approx(f[14]))
    area.range_drawn(x[10] + 0.2 * step, x[10] + 0.3 * step)  # no sweep in it
    assert len(p.marks.ranges) == 1
    # the edges can only be moved in the mark area; they end at a sweep
    p.marks.table.clearSelection()
    assert area.select_at(x[12])
    assert not area.select_at(x[20])

    def movable(plot) -> bool:  # type: ignore[no-untyped-def]
        regions = [i for i in plot.getPlotItem().items if isinstance(i, pg.LinearRegionItem)]
        return any(line.movable for r in regions for line in r.lines)

    assert movable(area.plot)
    assert not movable(p.p_level)
    p.marks.ranges[0].stop = float(f[16] + 0.4 * (f[17] - f[16]))
    p.marks._drop(0)
    assert p.marks.ranges[0].stop == pytest.approx(f[16])


@pytest.mark.gui
def test_background_of_the_mark_area(page) -> None:  # type: ignore[no-untyped-def]
    import pyqtgraph as pg

    p = page()
    area = p.area
    area.refresh()  # not visible in the test
    curves = [i for i in p.p_level.getPlotItem().items if isinstance(i, pg.PlotDataItem)]
    copies = [i for i in area.plot.getPlotItem().items if isinstance(i, pg.PlotDataItem)]
    assert len(copies) == len(curves)
    assert np.array_equal(copies[0].yData, curves[0].yData, equal_nan=True)
    area.background.setCurrentIndex(2)
    items = area.plot.getPlotItem().items
    assert not [i for i in items if isinstance(i, pg.PlotDataItem)]
    image = next(i for i in items if isinstance(i, pg.ImageItem))
    assert np.array_equal(image.image, p.heat_img.image)
    assert image.mapRectToParent(image.boundingRect()) == p.heat_img.mapRectToParent(
        p.heat_img.boundingRect()
    )
    p.axis.setCurrentIndex(2)  # drawn anew: the background follows when it is seen
    area.refresh()
    assert len([i for i in area.plot.getPlotItem().items if isinstance(i, pg.ImageItem)]) == 1


def test_remove_and_rename_markers() -> None:
    text = "a = ±3 m; half = 1/2 * a; b = 30 ns"
    assert rename_marker(text, 0, "c") == "c = ±3 m; half = 1/2 * c; b = 30 ns"
    assert remove_marker(text, 0) == "half = ±1.5 m; b = 30 ns"
    assert remove_marker(text, 2) == "a = ±3 m; half = 1/2 * a"
    for name in ("", "b", "x = 1", "x;y"):
        with pytest.raises(ValueError, match="marker"):
            rename_marker(text, 0, name)
    with pytest.raises(ValueError, match="number 4"):
        remove_marker(text, 3)


def test_categories(tmp_path: Path) -> None:
    path = tmp_path / "cfg" / "range_kinds.json"
    kinds = KindList(path)
    assert kinds.kinds == list(DEFAULT_KINDS)
    key = new_key("Side peak", [k.key for k in kinds.kinds])
    assert key == "side_peak"
    assert new_key("side  peak!", [key]) == "side_peak_2"
    own = [RangeKind(key, "Side peak", "#123456"), DEFAULT_KINDS[0]]
    kinds.set(own)
    assert KindList(path).kinds == own
    for wrong in ([], [RangeKind("a", " ")], [RangeKind("a", "x"), RangeKind("b", "X ")]):
        with pytest.raises(ValueError, match=r"category|categories"):
            kinds.set(wrong)
    # a category that does not exist here: name from the file, grey
    assert kinds.get("ghost", "Ghost peak") == RangeKind("ghost", "Ghost peak")
    assert kinds.get("ghost").name == "Ghost peak"  # files without the name
    path.write_text("[{}]", encoding="utf-8")
    assert KindList(path).kinds == list(DEFAULT_KINDS)


@pytest.mark.gui
def test_own_categories_in_the_mark_area(page) -> None:  # type: ignore[no-untyped-def]
    from frsuite.apps.analyze.kinds_dialog import KindsDialog

    p = page()
    area, x = p.area, p._x(p.scan.x)
    dlg = KindsDialog(area.kinds, area)
    dlg.add()
    dlg.list.currentItem().setText("Good")
    dlg.accept()
    assert "same name" in dlg.error.text()
    dlg.list.item(4).setText("Side peak")
    dlg.set_color(4, "#123456")
    dlg.move_by(-1)
    dlg.accept()
    area.kinds_changed()
    assert list(area.kind_buttons) == ["good", "ghost", "anomaly", "side_peak", "other"]
    area._key_pressed(3)
    assert area.kind_buttons["side_peak"].isChecked()
    area.range_drawn(x[10], x[14])
    assert load_analysis(p.mf.path).ranges[0].kind_name == "Side peak"
    q = page()  # new start: still there, also for the range
    assert "side_peak" in q.area.kind_buttons
    q.file.setCurrentIndex(p.file.currentIndex())
    assert q.marks.names(12) == "Side peak"
    # removed: the range keeps the name, also when it is stored again
    dlg = KindsDialog(q.area.kinds, q.area)
    dlg.list.setCurrentRow(3)
    dlg.remove()
    dlg.accept()
    q.area.kinds_changed()
    assert q.marks.names(12) == "Side peak"
    assert q.marks.store()
    assert load_analysis(q.mf.path).ranges[0].kind == "side_peak"


@pytest.mark.gui
def test_distance_in_the_mark_area(page) -> None:  # type: ignore[no-untyped-def]
    p = page()
    area, box, s = p.area, p.area.distance, p.scan
    x, f = p._x(s.x), s.f_hz
    assert box.values() == {}
    area.range_drawn(x[4], x[8])
    area.range_drawn(x[14], x[20])
    area.tools["distance"].setChecked(True)  # starts with the two ranges
    v = box.values()
    assert v["B − A [Hz]"] == pytest.approx(f[17] - f[6])
    assert v["B − A Δt [ns]"] == pytest.approx(s.x[17] - s.x[6])
    p.axis.setCurrentIndex(1)  # the axis in metres gives the same distance
    metres = p._x(s.x)
    assert v["B − A ΔL [m]"] == pytest.approx(metres[17] - metres[6], rel=1e-3)
    assert v["sweeps A, B"] == "7, 18"
    box.point.setCurrentIndex(2)
    box.follow_ranges()
    assert box.at == pytest.approx([f[8], f[14]])
    box.point.setCurrentIndex(1)
    box.follow_ranges()
    assert box.at[0] == pytest.approx(f[4 + int(np.nanargmax(p.marks.level[4:9]))])
    assert p.table()[1]["distance: B − A [Hz]"] == pytest.approx(box.at[1] - box.at[0])
    # the lines follow their range; a removed range leaves a free line
    p.marks.table.selectRow(0)
    p.marks.remove_selected()
    assert box.on_range[0] is None
    assert box.on_range[1] is p.marks.ranges[0]
    # free lines: a click moves the nearer one
    area.put_line(metres[2])
    assert box.at[0] == pytest.approx(f[2])
    area._dragged(metres[20], metres[10])
    assert box.values()["B − A [Hz]"] == pytest.approx(f[10] - f[20])
    assert not any(line.movable for _i, _p, r in p.marks._regions for line in r.lines)
    p.file.setCurrentIndex(1 - p.file.currentIndex())
    assert box.values() == {}
