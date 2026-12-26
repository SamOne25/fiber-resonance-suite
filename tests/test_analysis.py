"""Analysis GUI (stage 7): calculations behind the views, notes, exports and the views."""

from __future__ import annotations

import csv
import hashlib
import json
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pytest

from frsuite.analysis.resonator import C0
from frsuite.core.model import (
    ChannelInfo,
    ChannelRole,
    Measurement,
    MeasurementMeta,
    MeasurementMode,
    Quantity,
    Source,
    SweepRecord,
)
from frsuite.io import open_measurement, write_measurement
from frsuite.io.notes import NotesEdit, load_notes, notes_path, save_notes

from synthetic import scope_trace, spectrum

FIBER_M = 1000.0
F0 = C0 / (2 * 1.468 * FIBER_M)


def _measurement(
    mode: MeasurementMode,
    spectra: list[np.ndarray],
    settings: list[dict[str, dict[str, Quantity]]],
    plan: dict | None = None,
    scope: list[np.ndarray] | None = None,
) -> Measurement:
    t0 = datetime(2026, 12, 14, 12, 0, 0)
    meta = MeasurementMeta(
        mode=mode,
        started=t0,
        finished=t0 + timedelta(seconds=len(spectra)),
        plan=plan or {},
        setup={"fiber_length": Quantity(FIBER_M, "m", Source.MANUAL)},
        channels=[
            ChannelInfo("CH2", "driver", ChannelRole.ELECTRICAL_PULSE, scope is not None),
            ChannelInfo("CH3", "photodiode", ChannelRole.OPTICAL_PULSE, scope is not None),
        ],
        notes="original note",
        tags=["demo"],
    )
    for i, st in enumerate(settings):
        rec = SweepRecord(index=i, started=t0 + timedelta(seconds=i), settings=st)
        rec.set("osa", "resolution", Quantity(0.03, "nm", Source.READBACK))
        meta.sweeps.append(rec)
    return Measurement(
        meta,
        np.stack(spectra),
        None if scope is None else np.stack(scope),
    )


def _freq(f: float) -> dict[str, dict[str, Quantity]]:
    return {"generator": {"frequency": Quantity(f, "Hz", Source.READBACK)}}


@pytest.fixture
def files(tmp_path: Path) -> dict[str, Path]:
    return make_files(tmp_path)


def make_files(tmp_path: Path) -> dict[str, Path]:
    """A frequency scan, a hop with scope traces and a parameter scan (threshold at 3 V)."""
    out: dict[str, Path] = {}
    # frequency scan: grating 1545 nm below F0, grating 1555 nm above
    freqs = np.linspace(F0 * 0.995, F0 * 1.005, 21)
    spectra = [
        spectrum(
            1545.0 if f < F0 else 1555.0,
            span_nm=20,
            points=2001,
            peak_dbm=-40 - abs(f - F0) / F0 * 1000,
            seed=i,
        )
        for i, f in enumerate(freqs)
    ]
    m = _measurement(MeasurementMode.FREQUENCY_SCAN, spectra, [_freq(float(f)) for f in freqs])
    out["scan"] = write_measurement(m, tmp_path / "0001_FreqScan_120000.npz")
    # hop A/B, 4 rounds, with scope
    fa, fb = F0, F0 * 2
    specs, sets = [], []
    for r in range(4):
        for k, f in enumerate((fa, fb)):
            specs.append(spectrum(1550.0 + 0.01 * k + 0.001 * r, points=801, seed=10 * r + k))
            sets.append(_freq(f))
    m = _measurement(
        MeasurementMode.MULTI_FREQUENCY_HOP,
        specs,
        sets,
        plan={"kind": "multi_frequency_hop", "frequencies_hz": [fa, fb], "sequence": [0, 1]},
        scope=[scope_trace() for _ in specs],
    )
    out["hop"] = write_measurement(m, tmp_path / "0002_FreqHop_120000.npz")
    # parameter scan over the supply voltage, lasing threshold at 3 V
    volts = np.arange(1.0, 11.0)
    specs, sets = [], []
    for k, v in enumerate(volts):
        p_mw = 1e-4 * max(v - 3.0, 0.0) + 1e-9
        specs.append(
            spectrum(1550.0, points=801, peak_dbm=10 * np.log10(p_mw), floor_dbm=-75, seed=k)
        )
        st = _freq(F0)
        st["manual"] = {"supply_voltage": Quantity(float(v), "V", Source.MANUAL)}
        sets.append(st)
    m = _measurement(MeasurementMode.PARAMETER_SCAN, specs, sets)
    out["param"] = write_measurement(m, tmp_path / "0003_ParamScan_120000.npz")
    return out


# --------------------------------------------------------------------------- notes (io)
def test_notes_are_stored_next_to_the_file(files: dict[str, Path]) -> None:
    path = files["hop"]
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    edit = NotesEdit(
        notes="new note",
        tags=["A/B", "grating 3"],
        sweep_notes={1: "fiber touched"},
        annotations=[{"at": "2026-12-14T18:00:00", "text": "checked"}],
    )
    target = save_notes(path, edit)
    assert target == notes_path(path) == path.with_name("0002_FreqHop_120000.notes.json")
    assert hashlib.sha256(path.read_bytes()).hexdigest() == digest  # data untouched
    mf = open_measurement(path)
    assert mf.meta.notes == "new note"
    assert mf.meta.tags == ["A/B", "grating 3"]
    assert mf.meta.sweeps[1].note == "fiber touched"
    assert mf.meta.annotations[-1]["text"] == "checked"
    assert mf.notes_edit is not None
    assert any("edited later" in t for _, t in mf.notes)
    again = load_notes(path)
    assert again is not None
    assert again.sweep_notes == {1: "fiber touched"}


def test_damaged_notes_file_is_ignored_with_a_message(files: dict[str, Path]) -> None:
    notes_path(files["scan"]).write_text("{not json", encoding="utf-8")
    mf = open_measurement(files["scan"])
    assert mf.meta.notes == "original note"
    assert any(lv == "warn" and "notes" in t for lv, t in mf.notes)


def test_notes_for_legacy_npy(tmp_path: Path) -> None:
    p = tmp_path / "Spektrum_0001_120000.npy"
    np.save(p, spectrum(points=101))
    save_notes(p, NotesEdit(notes="old file"))
    assert open_measurement(p).meta.notes == "old file"


# --------------------------------------------------------------------------- calculations
def test_params_roundtrip_and_parameters(tmp_path: Path) -> None:
    from frsuite.apps.analyze.compute import AnalysisParams

    p = AnalysisParams(
        width_level="10db",
        exclude_range_nm=(1549.5, 1550.5),
        f0_mode="reference",
        f0_reference_hz=1234.0,
        allowed_harmonics=(1, 2, 3),
    )
    p.save(tmp_path / "a.json")
    q = AnalysisParams.load(tmp_path / "a.json")
    assert q == p
    assert AnalysisParams.load(tmp_path / "missing.json") == AnalysisParams()
    assert AnalysisParams.from_dict({"group_index": "x", "peak_method": "raw"}).peak_method == "raw"
    text = p.as_parameters()
    assert text["line width level"] == "-10 dB"
    assert "drawn" in text["exclusion zone"]
    assert p.spectrum_settings().baseline.exclude_range_nm == (1549.5, 1550.5)


def test_evaluate_and_result_rows(files: dict[str, Path]) -> None:
    from frsuite.apps.analyze.compute import QUANTITIES, AnalysisParams, evaluate, result_rows

    mf = open_measurement(files["hop"])
    params = AnalysisParams()
    ev = evaluate(mf, 0, params)
    assert ev.spectrum is not None
    assert ev.spectrum.peak.wavelength_nm == pytest.approx(1550.0, abs=2e-3)
    assert ev.lasing is not None
    assert ev.lasing.ok
    assert ev.electrical is not None
    assert ev.optical is not None
    assert ev.optical.fwhm_s == pytest.approx(2.3548 * 8e-9, rel=0.05)
    assert ev.i_max_a == pytest.approx(1.7 / 22.0)
    assert ev.harmonic is not None
    assert ev.harmonic.n == 1
    assert ev.length_m == pytest.approx(FIBER_M, rel=1e-6)
    ev_b = evaluate(mf, 1, params)
    assert ev_b.harmonic is not None
    assert ev_b.harmonic.n == 2
    assert ev_b.f0_hz == pytest.approx(F0)
    assert evaluate(mf, 0, params) is ev  # cached
    rows = result_rows([(mf, 0), (mf, 1)], params)
    assert rows[0]["Peak wavelength [nm]"] == pytest.approx(1550.0, abs=2e-3)
    assert rows[1]["harmonic n"] == 2
    assert rows[0]["Pulse energy from P_FWHM [nJ]"] is not None
    assert set(QUANTITIES) >= {"voltage", "peak_nm", "width_pm", "p_line_mw", "i_max"}


def test_hop_groups(files: dict[str, Path]) -> None:
    from frsuite.apps.analyze.compute import hop_groups

    mf = open_measurement(files["hop"])
    names, g = hop_groups(mf, "frequency")
    assert len(names) == 2
    assert names[0].startswith("A")
    assert g.group == [0, 1] * 4
    names, g = hop_groups(mf, "position", 2, swap=True)
    assert names == ["A", "B"]
    assert g.group[:2] == [1, 0]
    scan = open_measurement(files["scan"])
    names, _g = hop_groups(scan, "frequency")
    assert len(names) == 21


# --------------------------------------------------------------------------- GUI
pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")
pytest.importorskip("pyqtgraph")


@pytest.fixture
def window(qtbot, tmp_path: Path):  # type: ignore[no-untyped-def]
    from frsuite.apps.suite.main_window import MainWindow
    from frsuite.core.settings import Settings

    s = Settings(path=tmp_path / "cfg" / "settings.json")
    s.set("general.data_dir", str(tmp_path))
    w = MainWindow(s, "analyze", show_startup_hints=False)
    qtbot.addWidget(w)
    return w


def _open(window, paths: list[Path]) -> None:  # type: ignore[no-untyped-def]
    window.analysis.open_paths(paths)
    window.analysis.refresh_current()


def _show(window, title: str):  # type: ignore[no-untyped-def]
    tab = window.analysis
    k = [p.title for p in tab.pages].index(title)
    window.show_analysis_page(k)
    tab.refresh_current()
    return tab.pages[k]


@pytest.mark.gui
def test_analysis_tab_replaces_placeholder(window) -> None:  # type: ignore[no-untyped-def]
    assert window.tabs.currentWidget() is window.analysis
    assert [p.title for p in window.analysis.pages] == [
        "FreqScan",
        "ParamScan",
        "Compare sweeps",
        "Plot builder",
        "Scan values",
        "Trend / threshold",
        "Compare files",
        "View",
        "Peak / line width",
        "FBG finder",
        "Hop / A-B comparison",
    ]
    tabs = window.analysis.tabs
    assert [tabs.tabText(i) for i in range(tabs.count())] == [
        "FreqScan",
        "ParamScan",
        "Compare",
        "Tools",
    ]
    assert {"files", "analysis_params"} <= set(window.docks.docks)
    # every view copes with an empty selection
    for k in range(len(window.analysis.pages)):
        window.show_analysis_page(k)
        window.analysis.refresh_current()
        assert window.analysis.current_page is window.analysis.pages[k]
        assert window.analysis.pages[k].table()[0] == []


@pytest.mark.gui
def test_view_and_peak_pages(window, files: dict[str, Path]) -> None:  # type: ignore[no-untyped-def]
    _open(window, [files["hop"]])
    assert len(window.analysis.selection()) == 8
    view = _show(window, "View")
    rows, _ = view.table()
    assert len(rows) == 8
    assert rows[0]["peak [nm]"] == pytest.approx(1550.0, abs=2e-3)
    view.scope.setChecked(True)
    view.unit.setCurrentText("linear")
    assert view.scope_plot.isVisible() or not window.isVisible()
    # stepping selects one sweep
    window.analysis.select([(window.data_panel.files[0], 2)])
    view.step(+1)
    assert window.analysis.selection() == [(window.data_panel.files[0], 3)]

    peak = _show(window, "Peak / line width")
    assert "1550.0" in peak.summary.text()
    assert "baseline" in peak.log.toPlainText()
    # draw the exclusion zone with the mouse (simulated) and apply it
    peak.draw.setChecked(True)
    assert peak.region is not None
    assert peak.region.movable
    peak.region.setRegion((1549.7, 1550.3))
    peak.draw.setChecked(False)
    assert window.params_panel.params.exclude_range_nm == pytest.approx((1549.7, 1550.3))
    window.analysis.refresh_current()
    assert "drawn" in window.params_panel.excl_drawn.text() or window.params_panel.excl_drawn.text()
    window.params_panel.excl_clear.click()
    assert window.params_panel.params.exclude_range_nm is None


@pytest.mark.gui
def test_params_panel_applies_and_persists(window, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    panel = window.params_panel
    seen = []
    panel.changed.connect(seen.append)
    panel.n_g.setValue(1.462)
    panel.width_level.setEditText("10db")
    panel.width_level.lineEdit().editingFinished.emit()
    assert panel.params.group_index == pytest.approx(1.462)
    assert panel.params.width_level == "10db"
    assert seen
    stored = json.loads((tmp_path / "cfg" / "analysis.json").read_text(encoding="utf-8"))
    assert stored["group_index"] == pytest.approx(1.462)
    panel.width_level.setEditText("nonsense")
    panel.width_level.lineEdit().editingFinished.emit()
    assert panel.params.width_level == "10db"  # invalid level rejected
    panel.reset()
    assert panel.params.group_index == pytest.approx(1.468)


@pytest.mark.gui
def test_length_tiles_of_the_freqscan_view(window, files: dict[str, Path]) -> None:  # type: ignore[no-untyped-def]
    from PySide6.QtCore import QPointF

    _open(window, [files["scan"]])
    view = _show(window, "FreqScan")
    page = view.lengths
    assert page.data is not None
    assert page.data.n == 21
    assert page.n.value() == 1
    assert [round(c) for c, _ in page.centres] == [1545, 1555]  # the bands of the view
    page.nominal.setText("1545; 1555")
    page.detect()
    assert [round(c) for c, _ in page.centres] == [1545, 1555]
    rows, extra = view.table()
    assert len(rows) == 21
    assert {r["grating [nm]"] is not None for r in rows} == {True}
    mid = min(rows, key=lambda r: abs(r["f [Hz]"] - F0))
    assert mid["L [m]"] == pytest.approx(FIBER_M, rel=6e-3)
    assert extra["harmonic n (f_GF = f / n)"] == 1
    assert page.cross.rowCount() == 2
    page.corrected.setChecked(True)
    view.toggles["points"].setChecked(True)  # the only tile that is off at first
    assert all(view.shows(k) for k in ("length", "heat", "points", "mark"))
    assert "cross" not in view.toggles  # switched off, see docs/parked/crosstalk.md
    assert view.heat_x.currentIndex() == 0
    view.heat_x.setCurrentIndex(2)  # same heatmap over the corrected fiber length
    assert view.heat_stack.currentWidget() is page.heat_plot
    page.corrected.setChecked(False)
    assert view.heat_x.currentIndex() == 1
    lengths = page.lmap.length_m
    rect = page.heat_img.mapRectToParent(page.heat_img.boundingRect())
    assert rect.left() == pytest.approx(float(np.nanmin(lengths)))
    assert rect.right() == pytest.approx(float(np.nanmax(lengths)))
    page.corrected.setChecked(True)
    # without a click: spectrum of the strongest point, then of the one under the mouse
    assert page.current == int(np.argmax(page.data.peak_dbm))
    assert view.current == int(page.data.sweep_index[page.current])
    view.grey.setChecked(False)
    assert len(view.p_spec.getPlotItem().listDataItems()) == 1
    vb = page.scan_plot.getPlotItem().getViewBox()
    vb.autoRange()
    level = float(np.mean(vb.viewRange()[1]))
    page._hover(page.scan_plot, vb.mapViewToScene(QPointF(float(page.data.f_hz[3]), level)))
    assert page.current == 3
    assert view.current == int(page.data.sweep_index[3])
    curve = view.p_spec.getPlotItem().listDataItems()[0]
    sweep = page.mf.sweep_spectrum(int(page.data.sweep_index[3]))
    assert np.array_equal(curve.yData, sweep[:, 1])
    page.pinned = [0, 5]
    page._draw()
    page.on_pins()
    assert len(view.p_spec.getPlotItem().listDataItems()) == 3  # chosen + two pinned spectra
    view.select_sweep(10)  # another tile chose a sweep: the mark follows
    assert int(page.data.sweep_index[page.current]) == 10
    page.scan_axis.setCurrentIndex(1)
    assert "f_GF" in page.scan_plot.getPlotItem().getAxis("bottom").labelText
    # L1: length cursor and markers A/B in the peak scan
    cur = page.cursors["scan"]
    cur.hover_at(F0)
    assert "L = 1000.00 m" in cur.text()
    page.markers.setChecked(True)
    assert all(c.markers_on for c in page.cursors.values())
    cur.set_markers(F0, C0 / (2 * 1.468 * 1010.0))
    la, lb = cur.marker_lengths()
    assert la == pytest.approx(1000.0)
    assert lb == pytest.approx(1010.0)
    assert "ΔL = L_B − L_A = 10.00 m" in cur.text()
    assert cur.text().count("to grating") == 2
    extra = view.table()[1]
    assert extra["ΔL = L_B - L_A [m]"] == pytest.approx(10.0)
    page.markers.setChecked(False)
    assert "ΔL = L_B - L_A [m]" not in view.table()[1]


def test_format_length() -> None:
    from frsuite.apps.analyze.length_cursor import format_length

    assert format_length(1234.567) == "1234.57 m"
    assert format_length(12_345.0) == "12.3450 km"
    assert format_length(0.05) == "5.00 cm"
    assert format_length(0.002) == "2.00 mm"
    assert format_length(None) == "–"
    assert format_length(float("nan")) == "–"


@pytest.mark.gui
def test_trend_page_finds_threshold(window, files: dict[str, Path]) -> None:  # type: ignore[no-untyped-def]
    _open(window, [files["param"]])
    page = _show(window, "Trend / threshold")
    page.x_sel.setCurrentIndex(page.x_sel.findData("voltage"))
    page.y_sel.setCurrentIndex(page.y_sel.findData("p_line_mw"))
    page.x_lo.setText("4")
    page.x_lo.editingFinished.emit()
    name, fit = page.fits[0]
    assert not isinstance(fit, str)
    assert fit.threshold == pytest.approx(3.0, abs=0.1)
    rows, extra = page.table()
    assert len(rows) == 10
    assert extra[f"fit {name}: threshold x"] == pytest.approx(3.0, abs=0.1)
    page.y2_sel.setCurrentIndex(page.y2_sel.findData("peak_nm"))
    assert "Peak wavelength [nm]" in page.table()[0][0]
    # L1: the length cursor only works when X is f0 or the length
    assert not page.markers.isEnabled()
    page.x_sel.setCurrentIndex(page.x_sel.findData("length"))
    assert page.markers.isEnabled()
    page.markers.setChecked(True)
    page.length_cursor.set_markers(900.0, 950.5)
    assert page.table()[1]["ΔL = L_B - L_A [m]"] == pytest.approx(50.5)
    page.x_sel.setCurrentIndex(page.x_sel.findData("f0"))
    assert page.length_cursor.length_at(F0) == pytest.approx(FIBER_M)
    page.x_sel.setCurrentIndex(page.x_sel.findData("voltage"))
    assert not page.markers.isChecked()
    assert "ΔL = L_B - L_A [m]" not in page.table()[1]


@pytest.mark.gui
def test_hop_page(window, qtbot, files: dict[str, Path]) -> None:  # type: ignore[no-untyped-def]
    _open(window, [files["hop"]])
    page = _show(window, "Hop / A-B comparison")
    assert page.by.currentData() == "frequency"
    assert len(page.rounds) == 4
    rows, _ = page.table()
    assert len(rows) == 4
    a = next(r for k, r in rows[0].items() if k.startswith("A") and "Peak" in k)
    b = next(r for k, r in rows[0].items() if k.startswith("B") and "Peak" in k)
    assert b - a == pytest.approx(0.01, abs=2e-3)
    assert "generator.frequency" in page.diff.text()
    page.step(+1)
    assert page.slider.value() == 1
    page.by.setCurrentIndex(page.by.findData("position"))
    page.skip.setValue(1)
    assert len(page.rounds) == 3
    page.play.setChecked(True)
    qtbot.waitUntil(lambda: page.slider.value() != 0, timeout=3000)
    page.play.setChecked(False)


@pytest.mark.gui
def test_compare_page(window, files: dict[str, Path]) -> None:  # type: ignore[no-untyped-def]
    _open(window, [files["hop"], files["param"]])
    page = _show(window, "Compare files")
    rows, _ = page.table()
    items = [r[""] for r in rows]
    assert "mode" in items
    assert "Peak wavelength [nm] mean" in items
    page.only_diff.setChecked(True)
    rows, _ = page.table()
    assert all(r[""] != "format" for r in rows)  # same format: hidden
    assert any(r[""] == "mode" for r in rows)
    for mode in range(page.mode.count()):
        page.mode.setCurrentIndex(mode)
    page.normalize.setChecked(True)
    page.align.setChecked(True)


@pytest.mark.gui
def test_exports(window, files: dict[str, Path], tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    _open(window, [files["param"]])
    _show(window, "Peak / line width")
    out = window.analysis.write_results(tmp_path / "res.csv", "csv", ",", metadata=True)
    assert [p.name for p in out] == ["res.csv", "res_metadata.csv"]
    with open(out[0], encoding="utf-8-sig", newline="") as fh:
        lines = list(csv.reader(fh, delimiter=";"))
    params = {r[0]: r[1] for r in lines[: lines.index([])] if len(r) == 2}
    assert params["view"] == "Peak / line width"
    assert params["group index n_g"] == "1,468"
    assert params["line width level"].startswith("50 %")
    header = lines[lines.index([]) + 1]
    assert "Peak wavelength [nm]" in header
    assert "warnings" in header
    assert len(lines) - lines.index([]) - 2 == 10
    xlsx = window.analysis.write_results(tmp_path / "res.xlsx", "xlsx", metadata=True)[0]
    from openpyxl import load_workbook

    wb = load_workbook(xlsx)
    assert wb.sheetnames == ["Results", "Parameters", "Metadata"]
    assert wb["Results"].max_row == 11

    from frsuite.gui_common.figure_export import export_figure

    for k in range(len(window.analysis.pages)):
        window.show_analysis_page(k)
        window.analysis.refresh_current()
        plots = window.analysis.current_page.plot_widgets()
        files_out = export_figure(plots, tmp_path / f"fig{k}", ("png", "pdf"), 12)
        assert all(p.exists() and p.stat().st_size > 1000 for p in files_out)


@pytest.mark.gui
def test_edit_notes_from_the_gui(window, files: dict[str, Path]) -> None:  # type: ignore[no-untyped-def]
    from frsuite.apps.analyze.notes_dialog import EditNotesDialog

    _open(window, [files["hop"]])
    mf = window.data_panel.files[0]
    dlg = EditNotesDialog(mf, window)
    dlg.notes.setPlainText("after the measurement")
    dlg.tags.setText("a, b; a")
    dlg.sweeps.item(2, 1).setText("look at this")
    dlg.new_comment.setText("compared with run 3")
    edit = dlg.result_edit()
    assert edit.tags == ["a", "b"]
    assert edit.sweep_notes == {2: "look at this"}
    assert window.analysis.save_notes(mf, edit)
    fresh = window.data_panel.files[0]
    assert fresh is not mf
    assert fresh.meta.notes == "after the measurement"
    assert fresh.meta.sweeps[2].note == "look at this"
    assert len(window.analysis.selection()) == 8  # selection kept
    assert notes_path(files["hop"]).exists()


@pytest.mark.gui
def test_file_browser(window, files: dict[str, Path]) -> None:  # type: ignore[no-untyped-def]
    from frsuite.apps.analyze.file_browser import describe_file

    text = describe_file(files["hop"])
    assert "multi_frequency_hop" in text
    assert "8 sweeps" in text
    assert "original note" in text
    assert "Cannot be read" in describe_file(files["hop"].with_name("missing.npz"))
    fb = window.file_browser
    assert fb.folder == files["hop"].parent
    window._open_from_browser([files["scan"], files["hop"]])
    assert len(window.data_panel.files) == 2
    assert len(window.analysis.selection()) == 21 + 8
