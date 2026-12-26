"""FreqScan view: grating bands, lasing threshold, time offset, photodiode map, window map."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pytest

from frsuite.analysis.freqscan_dt import (
    BandTrace,
    DtSettings,
    analyze_dt_scan,
    band_centres,
    choose_harmonic,
    color_limits,
    lasing_windows,
    neighbour_steps,
    path_length_m,
    pulse_map,
    read_frequency_table,
    save_preset,
    time_offset_ns,
)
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
from frsuite.io import set_legacy_mode, write_measurement

BASES = {"line 1": 2000.35, "line 2": 4000.3}
SETUP = DtSettings(
    bands_nm=(1540.0, 1545.0, 1550.0, 1555.0, 1560.0), harmonic_from="bases", bases_hz=BASES
)
F_REF = 4000.3 * 2  # harmonic 2 of line 2
N = 41


def _spectra(lasing_1550: np.ndarray, lasing_1560: np.ndarray, empty: int = 5) -> np.ndarray:
    """Sweeps over 1535-1565 nm with grating reflections at 1550.1 and 1560.0 nm."""
    rng = np.random.default_rng(1)
    wl = np.linspace(1535.0, 1565.0, 1501)
    out = []
    for i in range(N):
        mw = np.full(wl.size, 10 ** (-80 / 10))
        for centre, level in ((1550.1, lasing_1550[i]), (1560.0, lasing_1560[i])):
            mw += 10 ** (level / 10) * np.exp(-((wl - centre) ** 2) / (2 * 0.02**2))
        mw *= 1 + 0.01 * rng.standard_normal(wl.size)
        dbm = 10 * np.log10(mw)
        if i == empty:
            dbm[:] = -120.0
        out.append(np.column_stack([wl, dbm, 10 ** (dbm / 10)]))
    return np.stack(out)


def _levels() -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    f = F_REF + np.linspace(-2.0, 2.0, N)
    l1550 = np.full(N, -70.0)
    l1550[18:25] = -45.0  # main window around the centre
    l1550[22] = -40.0  # strongest sweep: f = F_REF + 0.4 Hz
    l1560 = np.full(N, -68.0)
    l1560[30:33] = -50.0
    return f, l1550, l1560


def test_harmonic_and_offsets() -> None:
    n, f0, line = choose_harmonic(F_REF, BASES)
    assert (n, line) == (2, "line 2")
    assert f0 == pytest.approx(4000.3)
    n, _f0, line = choose_harmonic(2000.35 * 3, BASES)
    assert (n, line) == (3, "line 1")
    dt = time_offset_ns([F_REF + 1.0], F_REF, f0)
    assert dt[0] == pytest.approx(1.0 / (F_REF * f0) * 1e9)
    assert float(path_length_m(1.0)) == pytest.approx(0.1021, abs=1e-4)


def test_analyze_bands_lasing_and_reference() -> None:
    f, l1550, l1560 = _levels()
    scan = analyze_dt_scan(_spectra(l1550, l1560), list(f), SETUP)
    assert [b.nominal_nm for b in scan.bands] == [1540.0, 1545.0, 1550.0, 1555.0, 1560.0]
    assert not scan.valid[5]
    b = scan.band(1550.0)
    assert b is not None
    assert np.isnan(b.peak_dbm[5])
    assert b.peak_nm[22] == pytest.approx(1550.1, abs=0.03)
    assert b.ref_dbm == pytest.approx(-70.0, abs=1.0)
    assert set(np.flatnonzero(b.lasing)) == set(range(18, 25))
    assert scan.ref_band == 1550.0
    assert scan.f_ref_hz == pytest.approx(f[22])
    assert scan.harmonic == 2
    assert scan.x_is_dt
    assert scan.x[22] == pytest.approx(0.0)
    assert scan.x[30] > 0  # higher frequency: positive offset
    # other reference band
    other = analyze_dt_scan(_spectra(l1550, l1560), list(f), SETUP, ref_band=1560.0)
    assert other.f_ref_hz == pytest.approx(f[other.band(1560.0).strongest])  # type: ignore[union-attr]
    # without frequencies: sweep number
    plain = analyze_dt_scan(_spectra(l1550, l1560), [None] * N, SETUP)
    assert not plain.x_is_dt
    assert plain.x[0] == 1.0


def test_centre_wavelength_ignores_an_uneven_top() -> None:
    x = 1549.0 + 0.02 * np.arange(101)
    top = {48: -40.0, 49: -43.0, 50: -40.1, 51: -43.0, 52: -40.0}
    spectra = np.zeros((4, x.size, 2))
    spectra[:, :, 0] = x
    spectra[:, :, 1] = -120.0  # empty points around the line
    for i in range(3):
        for k, level in top.items():
            spectra[i, k, 1] = level
        spectra[i, 48 + 2 * i, 1] += 0.5  # another point wins in every sweep
    spectra[3, 100, 1] = -40.0  # cut off at the edge
    lasing = np.array([True, True, True, False])
    peak = spectra[np.arange(4), [48, 50, 52, 100], 1]
    band = BandTrace(1550.0, x[[48, 50, 52, 100]], peak, -80.0, lasing)
    cwl = band_centres(spectra, band)
    assert np.abs(cwl[:3] - 1550.0).max() < 0.002  # the highest point moves by 0.08 nm
    assert np.isnan(cwl[3])
    band.lasing[3] = True
    band.nominal_nm = 1551.0
    assert np.isnan(band_centres(spectra, band)[3])
    steps = neighbour_steps([3, 1, 2, 4], [1.0, 5.0, 2.0, 9.0], np.array([True] * 3 + [False]))
    assert list(steps) == [3.0, 1.0]  # in the order of the x axis, only lasing pairs


@pytest.mark.gui
def test_peak_wavelength_and_pulse_options(qtbot, tmp_path: Path, scan_file: Path) -> None:  # type: ignore[no-untyped-def]
    import pyqtgraph as pg

    from frsuite.apps.suite.main_window import MainWindow
    from frsuite.core.settings import Settings

    w = MainWindow(
        Settings(path=tmp_path / "cfg" / "settings.json"), "analyze", show_startup_hints=False
    )
    qtbot.addWidget(w)
    w.analysis.open_paths([scan_file])
    w.show_analysis_page([p.title for p in w.analysis.pages].index("FreqScan"))
    w.analysis.refresh_current()
    page = w.analysis.dtscan
    item = page.p_wl.getPlotItem()

    def areas() -> list[pg.LinearRegionItem]:
        return [i for i in item.items if isinstance(i, pg.LinearRegionItem)]

    assert page.wl_steps.isHidden()
    assert not areas()
    page.wl_limits.setChecked(True)
    assert page.wl_band.currentData() == page.scan.ref_band  # too small to see in all gratings
    (area,) = areas()
    lo, hi = area.getRegion()
    assert hi - lo == pytest.approx(0.03)  # RBW
    assert page.wl_steps.text().startswith("Steps ≤ 30 pm")
    assert "6 of 6" in page.wl_steps.text()
    y = item.vb.viewRange()[1]
    assert y[1] - y[0] < 1
    page.wl_value.setCurrentIndex(1)
    assert item.getAxis("left").labelText == "CWL [nm]"
    assert "CWL" in page.info.text()
    page.delta.setChecked(True)
    lo, hi = areas()[0].getRegion()
    assert (lo, hi) == pytest.approx((-15, 15))  # pm around the strongest sweep
    page.wl_band.setCurrentIndex(0)
    assert not areas()
    rows, _extra = page.table()
    band = page.scan.band(page.scan.ref_band)
    assert rows[band.strongest][f"{band.nominal_nm:g} CWL [nm]"] == pytest.approx(1550.1, abs=0.02)
    # mean pulse of all sweeps
    before = len(page.p_trace.getPlotItem().listDataItems())
    page.pulse_mean.setChecked(True)
    curves = page.p_trace.getPlotItem().listDataItems()
    assert len(curves) == before + 1
    mean = next(c for c in curves if c.name() == "mean of all sweeps")
    assert np.allclose(mean.yData, np.nanmean(page.pulses.pd, axis=0))


def test_windows_bridge_gaps_and_drop_single_sweeps() -> None:
    f, l1550, l1560 = _levels()
    l1550 = l1550.copy()
    l1550[20] = -70.0  # one-sweep gap inside the main window: bridged
    l1550[35] = -45.0  # isolated single sweep: dropped
    scan = analyze_dt_scan(_spectra(l1550, l1560), list(f), SETUP)
    wins, rng = lasing_windows(scan)
    w1550 = [w for w in wins if w.band_nm == 1550.0]
    assert len(w1550) == 1
    assert w1550[0].main
    assert w1550[0].sweeps == 6
    assert w1550[0].start_ns < 0 < w1550[0].stop_ns
    w1560 = [w for w in wins if w.band_nm == 1560.0]
    assert len(w1560) == 1
    assert w1560[0].main
    assert rng is not None
    assert rng[0] < 0 < rng[1]


def test_pulse_map_window_and_median() -> None:
    t = np.arange(5000) * 1e-10  # 0.1 ns sampling, 500 ns
    scope = np.full((N, t.size, 5), np.nan)
    for i in range(N):
        scope[i, :, 0] = t
        scope[i, :, 2] = np.where((t > 200e-9) & (t < 245e-9), 1.0, 0.0)
        scope[i, :, 3] = np.where((t > 210e-9) & (t < 240e-9), 0.1 + 0.001 * i, 0.0)
    pm = pulse_map(scope)
    assert pm is not None
    assert pm.pd.shape == (N, pm.t_ns.size)
    assert np.allclose(np.diff(pm.t_ns), 1.0)
    assert pm.onset_ns == pytest.approx(210.5, abs=1.0)
    assert pm.t_ns[0] == pytest.approx(pm.onset_ns - 100, abs=1.5)
    assert pm.t_ns[-1] == pytest.approx(239.5 + 150, abs=1.5)
    assert np.nanmax(pm.deviation[0]) <= 0  # first sweep is below the median
    assert pulse_map(np.zeros((2, 10, 2))) is None


def test_helpers() -> None:
    assert read_frequency_table("f [Hz]\n4000,30\n4000.40;x\n\n4000.5\t1\n") == [
        4000.3,
        4000.4,
        4000.5,
    ]
    lo, hi = color_limits(np.array([0.0, 1.0, 2.0, 100.0, np.nan]), 0.5)
    assert hi == 100.0
    assert lo < 1.0


# --------------------------------------------------------------------------- GUI
@pytest.fixture
def scan_file(tmp_path: Path) -> Path:
    f, l1550, l1560 = _levels()
    spectra = _spectra(l1550, l1560)
    t0 = datetime(2026, 12, 20, 12, 0, 0)
    meta = MeasurementMeta(
        mode=MeasurementMode.FREQUENCY_SCAN,
        started=t0,
        finished=t0 + timedelta(seconds=N),
        channels=[
            ChannelInfo("CH2", "driver", ChannelRole.ELECTRICAL_PULSE, True),
            ChannelInfo("CH3", "photodiode", ChannelRole.OPTICAL_PULSE, True),
        ],
    )
    t = np.arange(3000) * 1e-10
    scope = np.full((N, t.size, 5), np.nan)
    for i in range(N):
        rec = SweepRecord(index=i, started=t0 + timedelta(seconds=i))
        rec.set("generator", "frequency", Quantity(float(f[i]), "Hz", Source.READBACK))
        rec.set("generator", "pulse_width", Quantity(45.0, "ns", Source.READBACK))
        rec.set("osa", "resolution", Quantity(0.03, "nm", Source.READBACK))
        rec.set("osa", "span", Quantity(30.0, "nm", Source.READBACK))
        meta.sweeps.append(rec)
        scope[i, :, 0] = t
        scope[i, :, 2] = np.where((t > 100e-9) & (t < 145e-9), 1.0, 0.0)
        scope[i, :, 3] = np.where((t > 110e-9) & (t < 140e-9), 0.05 + 0.001 * i, 0.0)
    return write_measurement(
        Measurement(meta, spectra, scope), tmp_path / "0007_FreqScan_120000.npz"
    )


@pytest.mark.gui
def test_freqscan_view_page(qtbot, tmp_path: Path, scan_file: Path) -> None:  # type: ignore[no-untyped-def]
    from frsuite.apps.analyze.dtscan_page import (
        COLOR_MAPS,
        color_map,
        own_preset_path,
        start_preset,
    )
    from frsuite.apps.suite.main_window import MainWindow
    from frsuite.core.settings import Settings

    s = Settings(path=tmp_path / "cfg" / "settings.json")
    s.set("general.data_dir", str(tmp_path))
    save_preset(own_preset_path(), SETUP)  # used at the start: the tests run in legacy mode
    w = MainWindow(s, "analyze", show_startup_hints=False)
    qtbot.addWidget(w)
    w.analysis.open_paths([scan_file])
    k = [p.title for p in w.analysis.pages].index("FreqScan")
    w.show_analysis_page(k)
    w.analysis.refresh_current()
    page = w.analysis.pages[k]
    assert page.scan is not None
    assert page.scan.ref_band == 1550.0
    assert page.pulses is not None
    assert "N = 2" in page.header.text()
    assert "pulse width 45 ns" in page.header.text()
    curves = dict(page._sweep_curves)
    page.select_sweep(30)
    assert page._sweep_curves == curves  # moved, not built again
    assert np.array_equal(
        curves["spectrum"].yData, page.mf.sweep_spectrum(30)[:, 1], equal_nan=True
    )
    assert page.info.text().startswith("Sweep 31/41")
    assert "1560:" in page.info.text()
    # toggles
    page.toggles["pd"].setChecked(False)
    assert not page.panels.is_on("pd")
    page.delta.setChecked(True)
    page.deviation.setChecked(True)
    page.axis.setCurrentIndex(1)
    assert page.p_heat.getPlotItem().getAxis("bottom").labelText == "ΔL [m]"
    # reference band
    page.ref_band.setCurrentIndex(page.ref_band.findData(1560.0))
    assert page.scan.ref_band == 1560.0
    # window map and click
    page.finish_map()
    assert page._map_rows
    assert page._map_rows[0] is page.mf
    page._map_clicked(0)
    page.select_sweep(0)
    scan, wins, _rng = page._map_cache[id(page.mf)]
    slot = [b.nominal_nm for b in scan.bands].index(wins[0].band_nm)
    y = -0.4 + (slot + 0.5) * 0.8 / len(scan.bands)
    page._map_clicked(0, (wins[0].start_ns + wins[0].stop_ns) / 2, y)  # a bar: its best sweep
    assert scan.bands[slot].lasing[page.current]
    # setup parameters: generic preset finds the gratings itself
    page.setup.load("generic")
    page._setup_changed()
    assert [round(b.nominal_nm) for b in page.scan.bands] == [1550, 1560]
    page.setup.margin.setValue(12.0)
    assert page.setup.preset.currentData() == "custom"
    page.setup.markers.setText("x = abc")
    page.setup._edited()
    assert "Marker" in page.setup.marker_error.text()
    page.setup.save_own()
    assert "Not saved" in page.setup.marker_error.text()
    page.setup.markers.setText("reflector = ±3 m")
    page.setup._edited()
    page.setup.save_own()
    assert page.setup.preset.currentData() == "own"
    stored = page.setup.settings()
    page.setup.load("generic")
    assert page.setup.markers.text() == ""
    page.setup.load("own")
    assert page.setup.settings() == stored
    assert start_preset() == "own"
    set_legacy_mode(False)
    try:
        assert start_preset() == "generic"  # only the legacy mode starts with it
    finally:
        set_legacy_mode(True)
    own_preset_path().write_text("[]", encoding="utf-8")
    assert start_preset() == "generic"  # unreadable file
    page._setup_changed()
    assert page.setup.marker_error.text() == ""
    # colour maps
    page.deviation.setChecked(False)
    for name in COLOR_MAPS:
        page.heat_cmap.setCurrentText(name)
        page.pd_cmap.setCurrentText(name)
        assert color_map(name) is not None
    rows, extra = page.table()
    assert len(rows) == N
    assert extra["harmonic N"] == 1  # the generic preset does not know the fiber length
    assert page.plot_widgets()


@pytest.mark.gui
def test_panels_move_and_keep_their_place(qtbot, tmp_path: Path, scan_file: Path) -> None:  # type: ignore[no-untyped-def]
    from frsuite.apps.suite.main_window import MainWindow
    from frsuite.core.settings import Settings

    def window():  # type: ignore[no-untyped-def]
        w = MainWindow(
            Settings(path=tmp_path / "cfg" / "settings.json"), "analyze", show_startup_hints=False
        )
        qtbot.addWidget(w)
        w.analysis.open_paths([scan_file])
        w.show_analysis_page([p.title for p in w.analysis.pages].index("FreqScan"))
        w.show()
        qtbot.wait(50)
        return w, w.analysis.dtscan

    w, page = window()
    tiles = page.panels
    assert page.toggles["map"].isChecked()
    assert not page.toggles["points"].isChecked()
    # stacked at first: the heat map behind the spectrum, the wavelengths before the pulses
    assert tiles.tab_mates("heat") == {"spec"}
    tiles.put(["wl"], 2)
    tiles.bring("trace")
    tiles.group_of("trace").bar.close_btn.click()
    qtbot.wait(20)
    assert not page.toggles["trace"].isChecked()
    page.toggles["map"].setChecked(False)
    assert not tiles.is_on("map")
    # another view and back: hidden with the page, not switched off
    w.analysis.show_page(1)
    qtbot.wait(20)
    w.show_analysis_page(w.analysis.pages.index(page))
    qtbot.wait(20)
    assert page.toggles["level"].isChecked()
    assert page.toggles["wl"].isChecked()  # behind the tab of the heat map
    w.close()

    _w2, page = window()
    assert page.panels.tab_mates("heat") == {"spec", "wl"}
    assert not page.toggles["trace"].isChecked()
    assert not page.toggles["map"].isChecked()
    page.reset_layout()
    assert page.toggles["trace"].isChecked()
    assert page.toggles["map"].isChecked()
    assert page.panels.tab_mates("heat") == {"spec"}


@pytest.mark.gui
def test_peak_level_line_bridges_missing_levels(qtbot, tmp_path: Path, scan_file: Path) -> None:  # type: ignore[no-untyped-def]
    from frsuite.apps.suite.main_window import MainWindow
    from frsuite.core.settings import Settings

    w = MainWindow(
        Settings(path=tmp_path / "cfg" / "settings.json"), "analyze", show_startup_hints=False
    )
    qtbot.addWidget(w)
    w.analysis.open_paths([scan_file])
    w.show_analysis_page([p.title for p in w.analysis.pages].index("FreqScan"))
    w.analysis.refresh_current()
    page = w.analysis.dtscan
    curves = page.p_level.getPlotItem().listDataItems()
    assert len(curves) == 2 * len(page.scan.bands)  # sweep 6 is empty in every band
    for pale, measured in zip(curves[::2], curves[1::2], strict=True):
        assert np.isfinite(pale.yData).all()
        assert np.isnan(measured.yData).sum() == 1


def test_max_pool_keeps_every_peak() -> None:
    from frsuite.gui_common.plots import max_pool

    image = np.zeros((7, 1001))
    peaks = [3, 500, 1000]
    image[2, peaks] = 5.0
    small = max_pool(image, (7, 110))
    assert small.shape == (7, 110)
    assert np.count_nonzero(small[2]) == 3
    assert np.count_nonzero(small) == 3
    assert max_pool(image, (7, 1001)) is image


@pytest.mark.gui
@pytest.mark.parametrize("height", [120, 121, 150, 263])
def test_heat_map_shows_narrow_line_at_any_height(qtbot, height: int) -> None:  # type: ignore[no-untyped-def]
    from PySide6.QtCore import QPointF, QRectF

    from frsuite.gui_common.plots import PeakImageItem, make_plot

    image = np.zeros((20, 1001))
    lines = np.arange(40, 1001, 83)
    image[:, lines] = 1.0
    plot = make_plot()
    qtbot.addWidget(plot)
    item = PeakImageItem()
    plot.addItem(item)
    item.setImage(image, levels=(0.0, 1.0))
    item.setRect(QRectF(0, 1540, 20, 20))
    plot.resize(300, height)
    plot.show()
    qtbot.wait(30)
    shot = plot.grab().toImage()
    box = plot.getPlotItem().vb.mapViewToScene
    x = round(box(QPointF(10.5, 1550.0)).x())
    top, bottom = round(box(QPointF(0, 1560.0)).y()), round(box(QPointF(0, 1540.0)).y())
    bright = [shot.pixelColor(x, y).lightness() > 200 for y in range(top + 1, bottom)]
    starts = sum(b and not a for a, b in zip([False, *bright], bright, strict=False))
    assert starts == len(lines)
    assert item.image.shape == image.shape  # full data for zoom and export


@pytest.mark.gui
def test_info_line_keeps_its_height(qtbot) -> None:  # type: ignore[no-untyped-def]
    """A changing number of lines would resize the plots and change the heat map."""
    from PySide6.QtWidgets import QVBoxLayout, QWidget

    from frsuite.apps.analyze.tiles import SteadyLabel

    short = "Sweep 1/41"
    long = "Sweep 2/41 " + "1550: 1550.1000 nm, -20.00 dBm (lasing) | " * 5
    w = QWidget()
    qtbot.addWidget(w)
    lay = QVBoxLayout(w)
    plot = QWidget()
    label = SteadyLabel()
    lay.addWidget(plot, 1)
    lay.addWidget(label)
    label.reserve([short, long])
    w.show()
    for width in (400, 700):
        w.resize(width, 300)
        sizes = set()
        for text in (short, long, short):
            label.setText(text)
            qtbot.wait(20)
            sizes.add((plot.height(), label.height()))
        assert len(sizes) == 1
    label.setText(short)
    label.reserve([])
    qtbot.wait(20)
    assert plot.height() > next(iter(sizes))[0]


@pytest.mark.gui
def test_info_line_does_not_lay_out_the_view_again(qtbot, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """Every mouse move sets a text: it must neither measure all texts nor move the plots."""
    from PySide6.QtWidgets import QVBoxLayout, QWidget

    from frsuite.apps.analyze.tiles import LONGEST_TEXTS, SteadyLabel

    w = QWidget()
    qtbot.addWidget(w)
    label = SteadyLabel()
    QVBoxLayout(w).addWidget(label)
    texts = [f"Sweep {k + 1}/140 " + "1550: 1550.1 nm " * (k % 20) for k in range(140)]
    label.reserve(texts)
    w.resize(400, 300)
    w.show()
    qtbot.wait(20)
    assert len(label._texts) == LONGEST_TEXTS
    calls = []
    measure = SteadyLabel.heightForWidth
    monkeypatch.setattr(
        SteadyLabel, "heightForWidth", lambda self, x: (calls.append(x), measure(self, x))[1]
    )
    for text in texts:
        label.setText(text)
        assert label.text() == text
        qtbot.wait(1)
    assert calls == []


def test_decimate_keeps_extremes_and_skips_missing_points() -> None:
    from frsuite.gui_common.plots import decimate

    x = np.arange(5001.0)
    y = np.zeros(5001)
    y[1234], y[4321] = 5.0, -7.0
    y[2000:2100] = np.nan
    xs, ys = decimate(x, y, 2000)
    assert xs.size <= 2000
    assert np.all(np.diff(xs) > 0)
    assert np.isfinite(ys).all()
    assert ys[xs == 1234] == 5.0
    assert ys[xs == 4321] == -7.0
    assert decimate(x, y, 6000)[0] is x


def test_driver_scale_is_fixed_over_all_sweeps() -> None:
    from frsuite.apps.analyze.dtscan_page import driver_on_pd_scale

    drv = np.tile(np.r_[0.0, 5.0, 5.0, 0.0], (2, 1))  # identical driver pulse
    pd = np.array([[0.0, 0.1, 0.1, 0.0], [0.0, 1.0, 1.0, 0.0]])  # photodiode grows
    a = driver_on_pd_scale(drv, pd, 0)
    b = driver_on_pd_scale(drv, pd, 1)
    assert a is not None
    assert b is not None
    np.testing.assert_allclose(a, b)
    assert driver_on_pd_scale(np.zeros((2, 4)), pd, 0) is None


@pytest.mark.gui
def test_frequency_table_for_files_without_frequency(qtbot, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    from frsuite.apps.suite.main_window import MainWindow
    from frsuite.core.settings import Settings

    f, l1550, l1560 = _levels()
    meta = MeasurementMeta(mode=MeasurementMode.FREQUENCY_SCAN)
    meta.sweeps = [SweepRecord(index=i) for i in range(N)]
    path = write_measurement(
        Measurement(meta, _spectra(l1550, l1560), None), tmp_path / "0008_FreqScan_120000.npz"
    )
    s = Settings(path=tmp_path / "cfg" / "settings.json")
    w = MainWindow(s, "analyze", show_startup_hints=False)
    qtbot.addWidget(w)
    w.analysis.open_paths([path])
    k = [p.title for p in w.analysis.pages].index("FreqScan")
    w.show_analysis_page(k)
    w.analysis.refresh_current()
    page = w.analysis.pages[k]
    assert page.scan is not None
    assert not page.scan.x_is_dt
    table = tmp_path / "f.txt"
    table.write_text("\n".join(f"{v:.4f}" for v in f), encoding="utf-8")
    assert page.load_frequency_table(table)
    assert page.scan.x_is_dt


def test_generic_settings_detect_bands_and_harmonic_from_length() -> None:
    from frsuite.analysis.freqscan_dt import (
        PRESETS,
        detect_bands,
        guide_lines_ns,
        marker_lines,
        parse_markers,
    )

    f, l1550, l1560 = _levels()
    sp = _spectra(l1550, l1560)
    valid = np.ones(N, dtype=bool)
    valid[5] = False
    found = detect_bands(sp, valid, 0.6)
    assert len(found) == 2
    assert found[0] == pytest.approx(1550.1, abs=0.05)
    assert found[1] == pytest.approx(1560.0, abs=0.05)
    length = 299_792_458.0 / (2 * 1.468 * 4000.3)
    scan = analyze_dt_scan(sp, list(f), PRESETS["generic"], fiber_length_m=length)
    assert [round(b.nominal_nm) for b in scan.bands] == [1550, 1560]
    assert scan.harmonic == 2
    assert scan.f0_hz == pytest.approx(scan.f_ref_hz / 2)  # type: ignore[operator]
    no_len = analyze_dt_scan(sp, list(f), PRESETS["generic"])
    assert no_len.harmonic == 1
    assert any("N = 1" in w for w in no_len.warnings)
    manual = analyze_dt_scan(sp, list(f), DtSettings(harmonic_from="manual", harmonic=5))
    assert manual.harmonic == 5
    assert guide_lines_ns(DtSettings(markers="a = ±1 m; b = ±2 m")) == pytest.approx(
        (0, 9.79, -9.79, 19.59, -19.59), abs=0.05
    )
    assert guide_lines_ns(PRESETS["generic"]) == (0.0,)
    custom = DtSettings(markers="splice = 30 ns; ±1 m; bad")
    assert guide_lines_ns(custom) == (0.0,)  # unreadable text: no markers
    custom = DtSettings(markers="splice = 30 ns; ±1 m")
    assert [name for name, _ in marker_lines(custom)] == ["splice", "1 m", "1 m"]
    assert guide_lines_ns(custom) == pytest.approx((0, 30, 9.79, -9.79), abs=0.01)
    with pytest.raises(ValueError, match="Marker"):
        parse_markers("x = abc")
    strict = analyze_dt_scan(sp, list(f), replace(SETUP, lasing_margin_db=30.0))
    assert not strict.band(1560.0).lasing.any()  # type: ignore[union-attr]
