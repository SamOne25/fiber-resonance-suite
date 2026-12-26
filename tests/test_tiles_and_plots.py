"""ParamScan, single spectra, plot builder and scan values: calculations and views."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from frsuite.apps.analyze.compute import AnalysisParams
from frsuite.apps.analyze.plot_spec import CurveRow, PlotSpec, build_curves, default_labels
from frsuite.apps.analyze.series import (
    LINE_DB,
    band_peaks,
    common_grid,
    is_frequency_scan,
    is_parameter_scan,
    is_single,
    line_overview,
    nearest,
    parse_sweeps,
    summary,
    varied,
)
from frsuite.apps.analyze.values_page import add_differences, group_gratings, series_rows
from frsuite.core.model import MeasurementMode, Quantity, Source
from frsuite.io import MeasurementFile, open_measurement, write_measurement

from synthetic import scope_trace, spectrum
from test_analysis import F0, _freq, _measurement, make_files


@pytest.fixture
def opened(tmp_path: Path) -> dict[str, MeasurementFile]:
    files = make_files(tmp_path)
    # harmonics of 2000 Hz, 6 dB less with every doubling, with scope traces
    f = [2000.0, 4000.0, 8000.0, 16000.0]
    m = _measurement(
        MeasurementMode.PARAMETER_SCAN,
        [spectrum(1550.0, points=801, peak_dbm=-30 - 6 * k, seed=k) for k in range(4)],
        [_freq(v) for v in f],
        plan={"kind": "parameter_scan", "columns": ["generator.frequency"]},
        scope=[scope_trace() for _ in f],
    )
    files["harmonic"] = write_measurement(m, tmp_path / "0004_ParamScan_130000.npz")
    m = _measurement(MeasurementMode.SINGLE_SWEEP, [spectrum(1549.9, points=801)], [_freq(F0)])
    files["single"] = write_measurement(m, tmp_path / "0005_Spectra_140000.npz")
    return {k: open_measurement(p) for k, p in files.items()}


# --------------------------------------------------------------------------- calculations
def test_varied_settings_and_kinds(opened: dict[str, MeasurementFile]) -> None:
    v = varied(opened["param"])[0]
    assert (v.name, v.unit, v.kind) == ("manual.supply_voltage", "V", "Supply voltage")
    assert list(v.values) == list(range(1, 11))
    assert not v.octaves
    assert v.text(2) == "3 V"
    h = varied(opened["harmonic"])[0]
    assert h.octaves
    assert np.diff(h.positions()) == pytest.approx([1, 1, 1])
    s = varied(opened["single"])[0]
    assert s.name == ""
    assert s.kind == "Repeated sweeps"
    kinds = {
        k: (is_frequency_scan(m), is_parameter_scan(m), is_single(m)) for k, m in opened.items()
    }
    assert kinds["scan"] == (True, False, False)
    assert kinds["param"] == kinds["harmonic"] == (False, True, False)
    assert kinds["single"] == (False, False, True)


def test_lines_and_summary(opened: dict[str, MeasurementFile]) -> None:
    mf = opened["param"]
    lines = line_overview(mf)
    v = varied(mf)[0]
    assert not lines.line[:3].any()  # threshold at 3 V
    assert lines.line[3:].all()
    assert lines.nm[-1] == pytest.approx(1550.0, abs=0.01)
    text = summary(v, lines)
    assert "from 4 V" in text
    assert "at 10 V" in text
    h = opened["harmonic"]
    assert "-6.0 dB per doubling" in summary(varied(h)[0], line_overview(h))
    lam, z = common_grid(mf)
    (band,) = band_peaks(mf, lam, z, 0.6)
    assert band.strongest == 9
    assert list(band.line) == list(lines.line)


def test_common_grid_with_different_spans(tmp_path: Path) -> None:
    spectra = [
        spectrum(1550.0, span_nm=2, points=801, peak_dbm=-30),
        spectrum(1550.0, span_nm=4, points=801, peak_dbm=-30),
    ]
    sets = [{"osa": {"span": Quantity(v, "nm", Source.READBACK)}} for v in (2.0, 4.0)]
    m = _measurement(MeasurementMode.PARAMETER_SCAN, spectra, sets)
    mf = open_measurement(write_measurement(m, tmp_path / "0001_ParamScan_120000.npz"))
    lam, z = common_grid(mf)
    assert (lam[0], lam[-1]) == pytest.approx((1548.0, 1552.0))
    assert np.isnan(z[0, 0])  # outside the narrow sweep
    assert np.isfinite(z[1]).all()
    # the peaks come from the measured points, not from the common axis
    (band,) = band_peaks(mf, lam, z, 0.6)
    assert band.nm[0] in mf.sweep_spectrum(0)[:, 0]


def test_parse_sweeps_and_nearest() -> None:
    assert parse_sweeps("all", 3) == parse_sweeps("", 3) == [0, 1, 2]
    assert parse_sweeps("2-4, 6; 6", 10) == [1, 2, 3, 5]
    assert parse_sweeps("4-2", 10) == [1, 2, 3]
    assert parse_sweeps("9-20", 10) == [8, 9]
    for bad in ("x", "2-", "30"):
        with pytest.raises(ValueError, match="sweeps"):
            parse_sweeps(bad, 10)
    assert nearest([1.0, np.nan, 5.0], 4.0) == 2
    assert nearest([np.nan], 4.0) is None


def test_curves_values_and_differences(opened: dict[str, MeasurementFile]) -> None:
    by_path = {str(m.path): m for m in opened.values()}
    param, single = str(opened["param"].path), str(opened["single"].path)
    spec = PlotSpec(rows=[CurveRow(param, "9-10"), CurveRow(single, legend="reference")])
    curves, problems = build_curves(spec, by_path.get, AnalysisParams())
    assert problems == []
    assert [c.name for c in curves] == [
        "0003_ParamScan_120000, 9 V",
        "0003_ParamScan_120000, 10 V",
        "reference",
    ]
    assert curves[0].values["maximum at [nm]"] == pytest.approx(1550.0, abs=0.01)
    assert curves[0].values["width at −3 dB [pm]"] == pytest.approx(80, rel=0.1)
    assert curves[2].values["Δλ to the first [pm]"] == pytest.approx(-100, abs=10)
    # only the chosen range is read
    spec.x_from, spec.x_to = 1550.2, 1550.6
    lo = build_curves(spec, by_path.get, AnalysisParams())[0][0].values["maximum at [nm]"]
    assert 1550.2 <= lo <= 1550.6
    spec.x_from = spec.x_to = None
    # normalised, shifted, mean
    spec.normalize, spec.offset = True, 5.0
    curves, _ = build_curves(spec, by_path.get, AnalysisParams())
    assert [float(c.y.max()) for c in curves] == pytest.approx([0, 5, 10])
    spec.rows[0].draw = "mean"
    curves, _ = build_curves(spec, by_path.get, AnalysisParams())
    assert [c.name for c in curves] == ["0003_ParamScan_120000, mean", "reference"]
    # problems are named, the other rows are still drawn
    spec.rows += [CurveRow("gone.npz"), CurveRow(param, "50")]
    curves, problems = build_curves(spec, by_path.get, AnalysisParams())
    assert len(curves) == 2
    assert len(problems) == 2


def test_values_over_a_parameter_and_scope(opened: dict[str, MeasurementFile]) -> None:
    by_path = {str(m.path): m for m in opened.values()}
    h = str(opened["harmonic"].path)
    spec = PlotSpec(kind="values", x_key="frequency", y_key="peak_dbm", rows=[CurveRow(h)])
    (c,), _ = build_curves(spec, by_path.get, AnalysisParams())
    assert list(c.x) == [2000, 4000, 8000, 16000]
    assert c.y == pytest.approx([-30, -36, -42, -48], abs=0.2)
    assert default_labels(spec) == ("Generator frequency [Hz]", "Peak level [dBm]")
    spec.kind = "pd"
    curves, _ = build_curves(spec, by_path.get, AnalysisParams())
    assert len(curves) == 4
    assert curves[0].values["width at half height [ns]"] == pytest.approx(18.8, abs=1)
    spec.rows = [CurveRow(str(opened["param"].path))]
    curves, problems = build_curves(spec, by_path.get, AnalysisParams())
    assert curves == []
    assert "no Photodiode" in problems[0]


def test_plot_settings_file(tmp_path: Path) -> None:
    spec = PlotSpec(title="Test ä", x_from=1.5, rows=[CurveRow("a.npz", "2-3", color="#112233")])
    path = tmp_path / "plot.json"
    spec.save(path)
    assert PlotSpec.load(path) == spec
    path.write_text("[]", encoding="utf-8")
    with pytest.raises(ValueError, match="no stored plot"):
        PlotSpec.load(path)


def test_differences_belong_to_the_same_grating() -> None:
    def row(name: str, grating: float, f: float) -> dict[str, object]:
        return {"measurement": name, "grating [nm]": grating, "f at maximum [Hz]": f}

    rows = [row("a", 1550.0, 2000.0), row("b", 1550.1, 2000.5), row("b", 1555.0, 1999.0)]
    out = add_differences(rows, "a", 0.6)
    assert out[1]["Δf [Hz]"] == pytest.approx(0.5)
    assert "Δf [Hz]" not in out[2]
    assert group_gratings(rows, 0.6) == pytest.approx([1550.05, 1555.0])


def test_series_rows(opened: dict[str, MeasurementFile]) -> None:
    (row,) = series_rows(opened["param"])
    assert row["best value"] == 10
    assert row["line from"] == 4
    assert row["varied"] == "Supply voltage [V]"
    assert "voltage [V]" not in row  # it was varied
    assert LINE_DB == 10


# --------------------------------------------------------------------------- views
@pytest.fixture
def window(qtbot, tmp_path: Path):  # type: ignore[no-untyped-def]
    from frsuite.apps.suite.main_window import MainWindow
    from frsuite.core.settings import Settings

    s = Settings(path=tmp_path / "cfg" / "settings.json")
    s.set("general.data_dir", str(tmp_path))
    w = MainWindow(s, "analyze", show_startup_hints=False)
    qtbot.addWidget(w)
    return w


def _show(window, title: str):  # type: ignore[no-untyped-def]
    page = next(p for p in window.analysis.pages if p.title == title)
    window.show_analysis_page(window.analysis.pages.index(page))
    return page


def _open(window, opened: dict[str, MeasurementFile]) -> None:  # type: ignore[no-untyped-def]
    window.analysis.open_paths([m.path for m in opened.values()])


@pytest.mark.gui
def test_paramscan_view(window, opened: dict[str, MeasurementFile]) -> None:  # type: ignore[no-untyped-def]
    _open(window, opened)
    page = _show(window, "ParamScan")
    assert [mf.name for mf in page._files] == [
        "0003_ParamScan_120000",
        "0004_ParamScan_130000",
        "0005_Spectra_140000",
    ]
    page.finish_map()
    assert [r.text for r in page._rows if not r.cells] == [
        "Harmonics",
        "Threshold measurement",
        "Single spectra",
    ]
    assert page.current == 9  # strongest sweep first
    assert "from 4 V" in page.header.text()
    assert "varied: Supply voltage 1 … 10 V" in page.header.text()
    page.select_sweep(4)
    curve = page._chosen_curves["chosen"]
    assert np.array_equal(curve.yData, page.shown.mf.sweep_spectrum(4)[:, 1])
    # a click in the map opens the measurement and keeps the sweep
    row = next(i for i, r in enumerate(page._rows) if r.cells and "0004" in r.text)
    page._map_clicked(row, 1)
    assert page.shown.mf.name == "0004_ParamScan_130000"
    assert (page.current, page.pinned) == (1, True)
    assert "4000 Hz" in page.info.text()
    assert "6" in page._map_hover(row, 3)
    # the choice survives a change of the parameters
    window.params_panel.n_g.setValue(1.46)
    window.analysis.refresh_current()
    assert page.shown.mf.name == "0004_ParamScan_130000"
    # second measurement, options and tiles
    page.other.setCurrentIndex(1)
    assert page.compared is not None
    for box in (page.linear, page.total, page.delta, page.deviation):
        box.setChecked(True)
    page.axis.setCurrentText("Sweep number")
    assert page.p_over.getPlotItem().getAxis("bottom").labelText == "Sweep number"
    rows, extra = page.table()
    assert len(rows) == 4
    assert extra["varied"] == "Generator frequency"
    page.prev_btn.click()
    assert page.shown.mf.name == "0003_ParamScan_120000"
    page.toggles["pd"].setChecked(True)
    assert page.panels.is_on("pd")


@pytest.mark.gui
def test_selection_chooses_the_measurement(window, opened: dict[str, MeasurementFile]) -> None:  # type: ignore[no-untyped-def]
    _open(window, opened)
    page = _show(window, "ParamScan")
    mf = page._files[1]
    window.analysis.select([(mf, 0)])
    window.analysis.refresh_current()
    assert page.shown.mf is mf


@pytest.mark.gui
def test_single_spectra_in_the_paramscan_view(window, opened: dict[str, MeasurementFile]) -> None:  # type: ignore[no-untyped-def]
    _open(window, opened)
    page = _show(window, "ParamScan")
    page.finish_map()
    assert [(r.text, len(r.cells)) for r in page._rows][-2:] == [
        ("Single spectra", 0),
        ("2026-12-14", 1),
    ]
    page._map_clicked(len(page._rows) - 1, 0)
    assert "0005_Spectra_140000" in page.header.text()


@pytest.mark.gui
def test_plot_builder(window, opened: dict[str, MeasurementFile], tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    from frsuite.gui_common.figure_export import figure_from_plots

    _open(window, opened)
    page = _show(window, "Plot builder")
    mf = next(m for m in window.analysis.files() if "0003" in m.name)
    window.analysis.select([(mf, i) for i in (1, 2, 3, 7)])
    page.add_selection()
    assert page.spec.rows[0].sweeps == "2-4, 8"
    assert len(page.curves) == 4
    page.list.item(0, 1).setText("9, 10")
    page.list.item(0, 3).setText("Line")
    assert [c.name for c in page.curves] == ["Line, 9 V", "Line, 10 V"]
    page.title_edit.setText("My plot")
    page.x_label.setText("λ in nm")
    page.limits["x_from"].setText("1549,8")
    page.limits["x_to"].setText("1550.2")
    page.legend.setCurrentText("bottom left")
    page._edited()
    item = page.plot.getPlotItem()
    assert item.titleLabel.text == "My plot"
    assert item.getAxis("bottom").labelText == "λ in nm"
    assert item.vb.viewRange()[0] == pytest.approx([1549.8, 1550.2])
    ax = figure_from_plots(page.plot_widgets()).axes[0]
    assert ax.get_xlim() == pytest.approx((1549.8, 1550.2))
    assert ax.get_legend() is not None
    page.legend.setCurrentText("off")
    assert figure_from_plots(page.plot_widgets()).axes[0].get_legend() is None
    assert page.values.rowCount() == 2
    page.set_color(0, "#ff0000")
    assert page.save_plot(tmp_path / "p.json")
    page.clear_btn.click()
    assert page.curves == []
    assert page.load_plot(tmp_path / "p.json")
    assert page.title_edit.text() == "My plot"
    assert len(page.curves) == 2
    (tmp_path / "bad.json").write_text("{", encoding="utf-8")
    assert not page.load_plot(tmp_path / "bad.json")
    page.kind.setCurrentIndex(page.kind.findData("values"))
    assert len(page.curves) == 1


@pytest.mark.gui
def test_scan_values(window, opened: dict[str, MeasurementFile]) -> None:  # type: ignore[no-untyped-def]
    _open(window, opened)
    page = _show(window, "Scan values")
    assert page.kind.currentText() == "Frequency scans"  # there are some
    rows = [r for r in page.rows if r["measurement"] == "0001_FreqScan_120000"]
    assert [round(r["grating [nm]"]) for r in rows] == [1545, 1555]
    assert rows[1]["f at maximum [Hz]"] == pytest.approx(F0, rel=1e-3)
    assert rows[1]["L [m]"] == pytest.approx(1000.0, rel=1e-3)
    page.kind.setCurrentIndex(0)
    assert {r["kind"] for r in page.rows} >= {"FreqScan", "ParamScan", "Single spectrum"}
    page.reference.setCurrentText("0003_ParamScan_120000")
    table = {r["measurement"]: r for r in page.table()[0]}
    assert table["0005_Spectra_140000"]["Δλ [pm]"] == pytest.approx(-100, abs=10)
    page.column.setCurrentText("Δλ [pm]")
    assert page.plot.getPlotItem().listDataItems()
    page.only_selected.setChecked(True)
    window.analysis.select([(window.analysis.files()[0], 0)])
    window.analysis.refresh_current()
    assert len({r["measurement"] for r in page.rows}) == 1
