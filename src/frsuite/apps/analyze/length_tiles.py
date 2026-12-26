"""Tiles of the FreqScan view about resonance, fiber length and crosstalk.

* **Strongest peak**: peak level of every sweep over the generator frequency f or the
  fundamental frequency f_GF = f / n, coloured by grating; the strongest point of every
  grating is labelled. Click a point to pin its spectrum (click again to release),
  Ctrl+click sets the reference point for the length (L_ref), Shift+click hides the grating
  at that wavelength.
* **Length map**: peak level over the fiber length L = c₀ / (k · n_g · f_GF), raw or
  dispersion-corrected (L_DS), with a level threshold.
* **Heatmap over the length**: all spectra over length and wavelength (part of the tile
  *Spectrum heatmap*).
* **Gratings**: the bands of the FreqScan view, or nominal wavelengths typed in.
* **Crosstalk**: level of every grating at the frequency of every other grating.

:class:`LengthTiles` holds the plots and controls; the view places them as tiles.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from frsuite.analysis.freqscan import (
    FreqScanData,
    LengthMap,
    assign_gratings,
    crosstalk,
    detect_gratings,
    heatmap,
    length_map,
    prepare_frequency_scan,
)
from frsuite.analysis.resonator import length_from_frequency
from frsuite.apps.analyze.base import AnalysisContext, ResultTable
from frsuite.apps.analyze.compute import evaluate
from frsuite.apps.analyze.length_cursor import LengthCursor
from frsuite.apps.analyze.tiles import plot_box, with_label
from frsuite.gui_common.plot_help import add_plot_help
from frsuite.gui_common.plots import SERIES_COLORS, PeakImageItem, make_plot, pen
from frsuite.gui_common.tooltips import set_tip
from frsuite.io import MeasurementFile

__all__ = ["SHOW_CROSSTALK", "LengthTiles", "heatmap_image", "parse_wavelengths"]

SHOW_CROSSTALK = False
"""Tile *Crosstalk* of the FreqScan view; see ``docs/parked/crosstalk.md``."""
GRATING_COLORS = ("#2f6fb3", "#d55e00", "#009e73", "#cc79a7", "#e69f00", "#56b4e9", "#8c564b")
UNASSIGNED = "#9a9a9a"
LINE = "#9a9a9a"
"""Line that connects the points in the order of the scan."""


def parse_wavelengths(text: str) -> list[float]:
    """``"1545.2; 1550, 1555,5"`` → [1545.2, 1550.0, 1555.5] (comma as decimal allowed)."""
    out: list[float] = []
    for part in text.replace(";", " ").replace(", ", " ").split():
        try:
            out.append(float(part.replace(",", ".")))
        except ValueError:
            continue
    return out


def heatmap_image(
    x: np.ndarray, y: np.ndarray, z: np.ndarray, rows: int = 400
) -> tuple[np.ndarray, tuple[float, float, float, float]]:
    """Resample a heatmap with a length axis per cell onto a regular grid.

    Args:
        x: Wavelength per cell (points × wavelengths); the first finite row is used.
        y: Length per cell.
        z: Level per cell [dBm].
        rows: Number of length rows of the image.

    Returns:
        Image (wavelengths × rows, for ``pg.ImageItem``) and its extent
        (λ_min, λ_max, L_min, L_max).
    """
    ok_rows = np.where(np.isfinite(x).all(axis=1))[0]
    if ok_rows.size == 0:
        ok_rows = np.arange(x.shape[0])
    xw = x[ok_rows[0]]
    keep = np.isfinite(xw)
    xw = xw[keep]
    y, z = y[:, keep], z[:, keep]
    y_lo, y_hi = float(np.nanmin(y)), float(np.nanmax(y))
    grid = np.linspace(y_lo, y_hi, rows)
    img = np.full((xw.size, rows), np.nan)
    for j in range(xw.size):
        col_y, col_z = y[:, j], z[:, j]
        m = np.isfinite(col_y) & np.isfinite(col_z)
        if m.sum() < 2:
            continue
        order = np.argsort(col_y[m])
        img[j] = np.interp(grid, col_y[m][order], col_z[m][order], left=np.nan, right=np.nan)
    return img, (float(xw[0]), float(xw[-1]), y_lo, y_hi)


class LengthTiles(QWidget):
    """Length evaluation: the widget holds the grating search, the boxes are tiles of the view."""

    def __init__(
        self,
        ctx: AnalysisContext,
        on_sweep: Callable[[int], None],
        on_pins: Callable[[], None],
        held: Callable[[], bool] = lambda: False,
        parent: QWidget | None = None,
    ) -> None:
        """Create the plots and controls.

        Args:
            ctx: The analysis tab.
            on_sweep: Called with the sweep under the mouse.
            on_pins: Called after the pinned spectra have changed.
            held: True while the mouse must not choose another sweep.
            parent: Parent widget.
        """
        super().__init__(parent)
        self.ctx = ctx
        self.on_sweep = on_sweep
        self.on_pins = on_pins
        self.held = held
        self.bands: list[tuple[float, str]] = []
        self.band_half_nm = 0.6
        self.scan_axis = QComboBox()
        self.scan_axis.addItem("Generator frequency f", False)
        self.scan_axis.addItem("Fundamental f_GF = f / n", True)
        set_tip(self.scan_axis, "fs.axis")
        self.auto_n = QCheckBox("auto")
        self.auto_n.setChecked(True)
        set_tip(self.auto_n, "fs.auto_n")
        self.n = QSpinBox()
        self.n.setRange(1, 10000)
        self.n.setEnabled(False)
        self.corrected = QCheckBox("Dispersion-corrected length")
        self.threshold = QDoubleSpinBox()
        self.threshold.setRange(-200, 50)
        self.threshold.setValue(-80)
        self.threshold.setSuffix(" dBm")
        self.threshold.setKeyboardTracking(False)
        self.nominal = QLineEdit()
        self.nominal.setPlaceholderText("empty = bands of this view; or e.g. 1545; 1550; 1555 nm")
        self.win_nm = QDoubleSpinBox()
        self.win_nm.setRange(0.001, 100)
        self.win_nm.setDecimals(3)
        self.win_nm.setValue(2.0)
        self.win_nm.setSuffix(" nm")
        detect = QPushButton("Detect gratings")
        show_all = QPushButton("Show all")
        release = QPushButton("Release all")
        set_tip(self.n, "fs.n")
        set_tip(self.corrected, "fs.corrected")
        set_tip(self.threshold, "fs.threshold")
        set_tip(self.nominal, "fs.nominal")
        set_tip(self.win_nm, "fs.window")
        set_tip(detect, "fs.detect")
        set_tip(show_all, "fs.show_all")
        set_tip(release, "fs.release")
        self.markers = QCheckBox("Markers A/B (ΔL)")
        set_tip(self.markers, "fs.markers")
        self.show_all_btn, self.release_btn = show_all, release
        bar = QHBoxLayout()
        bar.addWidget(QLabel("Gratings for the length map:"))
        bar.addWidget(self.nominal, 1)
        bar.addWidget(QLabel("Window:"))
        bar.addWidget(self.win_nm)
        bar.addWidget(detect)

        self.scan_plot = make_plot("Generator frequency f [Hz]", "Peak level [dBm]")
        add_plot_help(self.scan_plot, "Strongest peak over frequency")
        self.length_plot = make_plot("Fiber length L [m]", "Peak level [dBm]")
        add_plot_help(self.length_plot, "Length map")
        self.heat_plot = make_plot("Fiber length L [m]", "Wavelength [nm]")
        add_plot_help(self.heat_plot, "Heatmap over the length")
        self.heat_img = PeakImageItem()
        self.heat_colors = pg.colormap.get("viridis")
        self.heat_plot.getPlotItem().addItem(self.heat_img)
        self.cross = ResultTable(ctx)
        self.table_view = ResultTable(ctx)
        self.info = QLabel("")
        self.info.setWordWrap(True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addLayout(bar)
        lay.addWidget(self.info)
        self._build_boxes()
        self._add_menu()

        self._quiet = False  # settings are being loaded
        self.on_drawn: Callable[[], None] = lambda: None
        self.mf: MeasurementFile | None = None
        self.frequencies: list[float | None] = []
        self.data: FreqScanData | None = None
        self.lmap: LengthMap | None = None
        self.centres: list[tuple[float, int]] = []
        self.hidden: list[float] = []
        self.pinned: list[int] = []
        self.current: int | None = None  # point nearest to the mouse
        self.current_mark = pg.ScatterPlotItem(size=13, brush=None, pen=pen("#ff00ff", 2))
        self.current_line = pg.InfiniteLine(angle=90, pen=pen("#ff00ff", 1.2))
        self.reference: int | None = None
        self.groups = np.zeros(0, dtype=int)
        self.cursors = {
            "scan": LengthCursor(self.scan_plot, self._length_at_scan_x, "x", "Hz"),
            "length": LengthCursor(self.length_plot, lambda v: v, "x", "m"),
            "heat": LengthCursor(self.heat_plot, lambda v: v, "x", "m"),
        }
        self.markers.toggled.connect(self._toggle_markers)
        for w in (self.scan_plot, self.length_plot, self.heat_plot):
            w.scene().sigMouseMoved.connect(lambda pos, w=w: self._hover(w, pos))

        self.scan_axis.currentIndexChanged.connect(self._axis_changed)
        self.nominal.editingFinished.connect(lambda: self.detect())
        self.auto_n.toggled.connect(self._auto_toggled)
        self.n.valueChanged.connect(self._recompute)
        self.corrected.toggled.connect(self._draw)
        self.threshold.valueChanged.connect(self._draw)
        detect.clicked.connect(lambda: self.detect())
        show_all.clicked.connect(self._show_all)
        release.clicked.connect(self._release)
        self.win_nm.valueChanged.connect(lambda _v: self.detect())

    def _build_boxes(self) -> None:
        """The plots and tables with their own options above them (used as tiles)."""
        self.scan_box = plot_box(
            self.scan_plot,
            with_label("Axis:", self.scan_axis),
            self.show_all_btn,
            self.release_btn,
        )
        self.length_box = plot_box(
            self.length_plot,
            self.corrected,
            with_label("Hide below:", self.threshold),
            with_label("Harmonic n:", self.n),
            self.auto_n,
            self.markers,
            note="Each frequency as the fiber length that resonates there: L = c₀ / (k·n_g·f/n).",
        )
        # the same limit also above the heatmap, which is part of the spectrum heatmap
        limit = QDoubleSpinBox()
        limit.setRange(self.threshold.minimum(), self.threshold.maximum())
        limit.setValue(self.threshold.value())
        limit.setSuffix(self.threshold.suffix())
        limit.setKeyboardTracking(False)
        set_tip(limit, "fs.threshold")
        self.threshold.valueChanged.connect(limit.setValue)
        limit.valueChanged.connect(self.threshold.setValue)
        self.heat_limit = with_label("Hide below:", limit)
        self.cross_box = plot_box(
            self.cross,
            note="How much of the other gratings is in the light when one is hit best? Row: "
            "sweep in which this grating is strongest. Columns: level of the others in that sweep "
            "relative to it (0 dB = just as strong). '<': nothing above the noise, upper limit.",
        )

    def forget(self) -> None:
        """Release pinned spectra, reference point and hidden gratings (another measurement)."""
        self.pinned, self.reference, self.hidden = [], None, []

    def state(self) -> dict[str, Any]:
        """Settings to be stored with the measurement."""
        return {
            "gratings": self.nominal.text(),
            "window_nm": self.win_nm.value(),
            "harmonic": None if self.auto_n.isChecked() else self.n.value(),
            "corrected": self.corrected.isChecked(),
            "hide_below_dbm": self.threshold.value(),
            "hidden_nm": list(self.hidden),
        }

    def set_state(self, state: dict[str, Any]) -> None:
        """Take over stored settings; the caller evaluates the scan afterwards."""
        self._quiet = True
        try:
            self.nominal.setText(str(state.get("gratings", "")))
            self.win_nm.setValue(float(state.get("window_nm", 2.0)))
            n = state.get("harmonic")
            self.auto_n.setChecked(n is None)
            if n is not None:
                self.n.setValue(int(n))
            self.corrected.setChecked(bool(state.get("corrected", False)))
            self.threshold.setValue(float(state.get("hide_below_dbm", -80.0)))
            self.hidden = [float(v) for v in state.get("hidden_nm") or []]
        finally:
            self._quiet = False

    def scan_x(self) -> np.ndarray:
        """Frequencies on the axis of the peak scan (f or f_GF)."""
        if self.data is None:
            return np.zeros(0)
        return self.data.f_fundamental(self.scan_divider())

    def scan_divider(self) -> float:
        """Generator frequency / value on the axis of the peak scan."""
        return float(self.n.value()) if self.scan_axis.currentData() else 1.0

    def _axis_changed(self, _i: int) -> None:
        self._draw()
        self.scan_plot.getPlotItem().autoRange()

    def _length_at_scan_x(self, value: float) -> float | None:
        return self._length_of_fgf(value * self.scan_divider() / self.n.value())

    def _length_of_fgf(self, f_gf: float) -> float | None:
        if not f_gf > 0:
            return None
        p = self.ctx.params
        return float(length_from_frequency(f_gf, p.group_index, p.resonator_type))

    def _toggle_markers(self, on: bool) -> None:
        for c in self.cursors.values():
            c.show_markers(on)

    def _attach_cursors(self) -> None:
        lm = self.lmap
        corr = self.corrected.isChecked()
        for key, c in self.cursors.items():
            c.attach()
            refs: list[tuple[str, float]] = []
            if lm is not None:
                lengths = lm.length_m if key == "scan" or not corr else lm.length_corrected_m
                refs = [
                    (f"grating {lam:.3f} nm", float(lengths[i]))
                    for lam, i in self.centres
                    if i < len(lengths)
                ]
            c.set_references(refs)

    def _auto_toggled(self, on: bool) -> None:
        self.n.setEnabled(not on)
        self._recompute()

    # ------------------------------------------------------------------ data
    def show_scan(
        self,
        mf: MeasurementFile | None,
        frequencies: Sequence[float | None],
        bands: Sequence[tuple[float, str]],
        band_half_nm: float,
    ) -> None:
        """Evaluate a scan; ``bands`` = (wavelength, colour) of the gratings of the view."""
        self.mf = mf
        self.frequencies = list(frequencies)
        self.bands = list(bands)
        self.band_half_nm = band_half_nm
        self._recompute()

    def divider(self) -> int:
        """Harmonic n used for f_GF = f / n."""
        if not self.auto_n.isChecked() or self.mf is None or self.data is None:
            return self.n.value()
        if self.data.n == 0:
            return 1
        i = int(self.data.sweep_index[len(self.data.sweep_index) // 2])
        ev = evaluate(self.mf, i, self.ctx.params)
        return ev.harmonic.n if ev.harmonic is not None else 1

    def _recompute(self) -> None:
        if self._quiet:
            return
        mf = self.mf
        self.data = self.lmap = self.current = None
        if mf is None or mf.spectra is None:
            self._draw()
            return
        p = self.ctx.params
        self.data = prepare_frequency_scan(
            self.frequencies, mf.spectra[:, :, :2], p.peak_method, p.detection_limit_dbm
        )
        n = self.divider()
        if self.auto_n.isChecked():
            self.n.blockSignals(True)
            self.n.setValue(n)
            self.n.blockSignals(False)
        if self.data.n:
            self.current = int(np.argmax(self.data.peak_dbm))
            ref = (
                self.reference
                if self.reference is not None and self.reference < self.data.n
                else None
            )
            self.lmap = length_map(self.data, p.resonator_settings(), float(n), ref)
        self.detect(redraw=False)
        self._draw()

    def detect(self, redraw: bool = True) -> None:
        """Find the gratings at the nominal wavelengths and colour the points."""
        if self._quiet:
            return
        d = self.data
        nominal = self._nominal()
        self.win_nm.setEnabled(bool(self.nominal.text().strip()))
        if d is None or d.n == 0 or not nominal:
            self.centres = []
            self.groups = np.full(0 if d is None else d.n, -1, dtype=int)
        else:
            w = self.window_nm()
            self.centres = detect_gratings(d.peak_nm, d.peak_dbm, nominal, w, self.hidden)
            self.groups = assign_gratings(d.peak_nm, self.centres, w)
        if redraw:
            self._draw()

    def _nominal(self) -> list[float]:
        """Wavelengths typed in, else the bands of the view."""
        return parse_wavelengths(self.nominal.text()) or [b for b, _c in self.bands]

    def window_nm(self) -> float:
        """Full width of the window around a grating."""
        if parse_wavelengths(self.nominal.text()):
            return self.win_nm.value()
        return 2 * self.band_half_nm

    def color_of(self, k: int) -> str:
        """Colour of grating ``k`` (the one of its band, if it belongs to one)."""
        lam = self.centres[k][0]
        for i, (nominal, color) in enumerate(self.bands):
            if abs(lam - nominal) <= self.band_half_nm:
                return color or GRATING_COLORS[i % len(GRATING_COLORS)]
        return GRATING_COLORS[k % len(GRATING_COLORS)]

    def _show_all(self) -> None:
        self.hidden = []
        self.detect()

    def _release(self) -> None:
        self.pinned = []
        self.reference = None
        self._recompute()
        self.on_pins()

    # ------------------------------------------------------------------ drawing
    def _colors(self) -> list[str]:
        if self.data is None:
            return []
        if len(self.groups) != self.data.n:
            return [SERIES_COLORS[0]] * self.data.n
        return [
            self.color_of(int(g)) if g >= 0 else (UNASSIGNED if self.centres else SERIES_COLORS[0])
            for g in self.groups
        ]

    def _draw(self) -> None:
        if self._quiet:
            return
        self._draw_all()
        self.show_all_btn.setVisible(bool(self.hidden))
        self.release_btn.setVisible(bool(self.pinned) or self.reference is not None)
        self.on_drawn()

    def _draw_all(self) -> None:
        for w in (self.scan_plot, self.length_plot, self.heat_plot):
            w.getPlotItem().clear()
        self.heat_plot.getPlotItem().addItem(self.heat_img)
        self.heat_img.clear()
        d, lm = self.data, self.lmap
        if self.mf is None or d is None or d.n == 0:
            self.scan_plot.getPlotItem().setTitle(
                "Select a frequency scan (a file whose sweeps have different frequencies)"
            )
            self.table_view.set_rows([])
            self.cross.set_rows([])
            self.info.setText("")
            self._attach_cursors()
            return
        self.scan_plot.getPlotItem().setTitle(None)
        colors = self._colors()
        brushes = [pg.mkBrush(c) for c in colors]
        n = float(self.n.value())
        f_gf = self.scan_x()
        scan = pg.ScatterPlotItem(
            f_gf, d.peak_dbm, size=7, brush=brushes, pen=None, data=list(range(d.n))
        )
        scan.sigClicked.connect(self._clicked)
        it = self.scan_plot.getPlotItem()
        it.addItem(pg.PlotDataItem(f_gf, d.peak_dbm, pen=pen(LINE, 1.2)))
        it.addItem(scan)
        self.current_mark.setZValue(10)
        it.addItem(self.current_mark, ignoreBounds=True)
        it.addItem(self.current_line, ignoreBounds=True)
        it.setLabel(
            "bottom",
            f"Fundamental frequency f_GF = f / {n:g} [Hz]"
            if self.scan_axis.currentData()
            else "Generator frequency f [Hz]",
        )
        for g, (lam, _i) in enumerate(self.centres):
            own = np.flatnonzero(self.groups == g)
            if own.size == 0:
                continue
            k = int(own[np.argmax(d.peak_dbm[own])])
            text = pg.TextItem(f" {lam:.3f}", color=self.color_of(g), anchor=(0, 0.5), angle=90)
            text.setPos(f_gf[k], d.peak_dbm[k])
            it.addItem(text)
        for k in self.pinned:
            it.addItem(pg.InfiniteLine(f_gf[k], angle=90, pen=pen("#d62728", 1, True)))
        if self.reference is not None and self.reference < d.n:
            it.addItem(pg.InfiniteLine(f_gf[self.reference], angle=90, pen=pen("#000000", 1.5)))

        if self.centres:  # room for the labels
            lo, hi = float(np.nanmin(d.peak_dbm)), float(np.nanmax(d.peak_dbm))
            self.scan_plot.setYRange(lo, hi + 0.9 * max(1.0, hi - lo), padding=0.03)
        else:
            self.scan_plot.enableAutoRange(axis="y")

        if lm is not None:
            corr = self.corrected.isChecked()
            length = lm.length_corrected_m if corr else lm.length_m
            th = self.threshold.value()
            m = d.peak_dbm >= th
            lp = self.length_plot.getPlotItem()
            if not corr:  # the corrected length does not follow the order of the scan
                level = np.where(m, d.peak_dbm, np.nan)
                lp.addItem(pg.PlotDataItem(length, level, pen=pen(LINE, 1.2), connect="finite"))
            lp.addItem(
                pg.ScatterPlotItem(
                    length[m],
                    d.peak_dbm[m],
                    size=6,
                    brush=[b for b, ok in zip(brushes, m, strict=True) if ok],
                    pen=None,
                )
            )
            lp.addItem(pg.InfiniteLine(th, angle=0, pen=pen("#7f7f7f", 1, True)))
            lp.setLabel(
                "bottom",
                "Dispersion-corrected length L_DS [m]" if corr else "Fiber length L [m]",
            )
            self._draw_heatmap(lm, corr, th)
        self._mark_current()
        self._attach_cursors()
        self.table_view.set_rows(self.rows())
        self._fill_crosstalk()
        msgs = list(d.warnings)
        if self.centres:
            msgs.append(
                "gratings: "
                + ", ".join(f"{c:.3f} nm" for c, _ in self.centres)
                + (
                    f" (hidden: {', '.join(f'{h:.3f}' for h in self.hidden)})"
                    if self.hidden
                    else ""
                )
            )
        if self.reference is not None:
            msgs.append(f"reference point: sweep {int(d.sweep_index[self.reference]) + 1}")
        self.info.setText(" | ".join(msgs))

    def _draw_heatmap(self, lm: LengthMap, corr: bool, threshold: float) -> None:
        mf, d = self.mf, self.data
        if mf is None or d is None or mf.spectra is None:
            return
        sp = mf.spectra[d.sweep_index]
        x, y = heatmap(sp[:, :, :2], lm, self.ctx.params.resonator_settings(), corr)
        z = np.where(sp[:, :, 1] >= threshold, sp[:, :, 1], threshold)
        try:
            img, (nm0, nm1, l0, l1) = heatmap_image(x, y, z)
        except ValueError:
            return
        self.heat_img.setImage(np.nan_to_num(img.T, nan=threshold), autoLevels=True)
        self.heat_img.setColorMap(self.heat_colors)
        self.heat_img.setRect(pg.QtCore.QRectF(l0, nm0, l1 - l0, nm1 - nm0))
        self.heat_plot.getPlotItem().setLabel(
            "bottom", "Dispersion-corrected length L_DS [m]" if corr else "Fiber length L [m]"
        )

    def _hover(self, plot: Any, pos: Any) -> None:
        """Show the spectrum of the point nearest to the mouse."""
        d, lm = self.data, self.lmap
        vb = plot.getPlotItem().getViewBox()
        if self.held() or d is None or d.n == 0 or not vb.sceneBoundingRect().contains(pos):
            return
        p = vb.mapSceneToView(pos)
        value = p.x()
        if plot is self.scan_plot:
            axis = self.scan_x()
        elif lm is not None:
            axis = lm.length_corrected_m if self.corrected.isChecked() else lm.length_m
        else:
            return
        dist = np.abs(axis - value)
        if np.isfinite(dist).any():
            self.select_point(int(np.nanargmin(dist)))

    def select_point(self, k: int) -> None:
        """Mark point ``k`` and tell the view which sweep it is."""
        if self.data is None or not 0 <= k < self.data.n or k == self.current:
            return
        self.current = k
        self._mark_current()
        self.on_sweep(int(self.data.sweep_index[k]))

    def select_sweep(self, i: int) -> None:
        """Mark the point of sweep ``i`` (chosen in another tile)."""
        if self.data is None:
            return
        hit = np.flatnonzero(self.data.sweep_index == i)
        if hit.size:
            self.current = int(hit[0])
            self._mark_current()

    def _mark_current(self) -> None:
        d, cur = self.data, self.current
        if d is not None and cur is not None:
            self.current_mark.setData([self.scan_x()[cur]], [d.peak_dbm[cur]])
            self.current_line.setPos(float(self.scan_x()[cur]))

    def pinned_sweeps(self) -> list[int]:
        """Sweeps whose spectra are pinned."""
        return [] if self.data is None else [int(self.data.sweep_index[k]) for k in self.pinned]

    def _clicked(self, _item: Any, points: Any, *_: Any) -> None:
        if not len(points) or self.data is None:
            return
        k = int(points[0].data())
        mods = QApplication.keyboardModifiers()
        if mods & Qt.KeyboardModifier.ControlModifier:
            self.set_reference(k)
        elif mods & Qt.KeyboardModifier.ShiftModifier:
            self.hide_grating(k)
        else:
            self.pin(k)

    def _add_menu(self) -> None:
        """What a click with Ctrl or Shift does, also in the right-click menu."""
        menu = self.scan_plot.getPlotItem().vb.menu
        first = menu.actions()[0] if menu.actions() else None
        for text, act in (
            ("Pin or release this spectrum", self.pin),
            ("Reference point for L_ref (on / off)", self.set_reference),
            ("Hide this grating", self.hide_grating),
        ):
            action = QAction(text, menu)
            action.triggered.connect(lambda _on=False, a=act: self._at_current(a))
            menu.insertAction(first, action)
        menu.insertSeparator(first)

    def _at_current(self, act: Callable[[int], None]) -> None:
        if self.data is not None and self.current is not None:
            act(self.current)

    def set_reference(self, k: int) -> None:
        """Use point ``k`` as reference for the length; the same one again releases it."""
        self.reference = None if self.reference == k else k
        self._recompute()

    def hide_grating(self, k: int) -> None:
        """Leave out the grating to which point ``k`` belongs."""
        if self.data is None:
            return
        lam = float(self.data.peak_nm[k])
        half = self.window_nm() / 2
        near = [c for c, _ in self.centres if abs(c - lam) <= half]
        self.hidden += [n for n in self._nominal() if any(abs(n - c) <= half for c in near)]
        self.detect()

    def pin(self, k: int) -> None:
        """Keep the spectrum of point ``k``; the same one again releases it."""
        if k in self.pinned:
            self.pinned.remove(k)
        else:
            self.pinned.append(k)
        self._draw()
        self.on_pins()

    def _fill_crosstalk(self) -> None:
        mf, d = self.mf, self.data
        if mf is None or d is None or not self.centres or mf.spectra is None:
            self.cross.set_rows([])
            return
        sp = mf.spectra[d.sweep_index][:, :, :2]
        try:
            rows = crosstalk(
                sp,
                self.centres,
                self.window_nm(),
                detection_limit_dbm=self.ctx.params.detection_limit_dbm,
            )
        except ValueError:
            self.cross.set_rows([])
            return
        out = []
        gratings = sorted(r.centre_nm for r in rows)
        for r in sorted(rows, key=lambda r: r.centre_nm):
            row: dict[str, Any] = {
                "strongest grating [nm]": f"{r.centre_nm:.3f}",
                "level [dBm]": r.level_dbm,
            }
            for lam in gratings:
                cell = r.cells.get(lam)
                row[f"{lam:.3f} nm [dB]"] = (
                    None
                    if cell is None
                    else f"< {cell.db:.1f}"
                    if cell.upper_bound
                    else round(cell.db, 2)
                )
            out.append(row)
        self.cross.set_rows(out)

    # ------------------------------------------------------------------ export
    def rows(self) -> list[dict[str, Any]]:
        """One row per point of the scan."""
        d, lm, mf = self.data, self.lmap, self.mf
        if d is None or mf is None:
            return []
        rows = []
        n = float(self.n.value())
        f_gf = d.f_fundamental(n)
        for k in range(d.n):
            g = int(self.groups[k]) if k < len(self.groups) else -1
            row: dict[str, Any] = {
                "file": mf.name,
                "sweep": int(d.sweep_index[k]) + 1,
                "f [Hz]": float(d.f_hz[k]),
                "f_GF [Hz]": float(f_gf[k]),
                "peak [nm]": float(d.peak_nm[k]),
                "peak raw [nm]": float(d.peak_raw_nm[k]),
                "± [pm]": float(d.peak_err_nm[k] * 1e3),
                "level [dBm]": float(d.peak_dbm[k]),
                "SNR [dB]": float(d.snr_db[k]),
                "grating [nm]": self.centres[g][0] if g >= 0 and g < len(self.centres) else None,
            }
            if lm is not None:
                row["ToF [ns]"] = float(lm.tof_s[k] * 1e9)
                row["L [m]"] = float(lm.length_m[k])
                row["L_ref [m]"] = float(lm.length_ref_m[k])
                row["L_DS [m]"] = float(lm.length_corrected_m[k])
                row["ΔL [m]"] = float(lm.delta_length_m[k])
            rows.append(row)
        return rows

    def parameters(self) -> dict[str, Any]:
        """Parameters of the length evaluation for the export."""
        d = self.data
        if d is None:
            return {}
        extra: dict[str, Any] = {
            "harmonic n (f_GF = f / n)": float(self.n.value()),
            "reference point (sweep)": None
            if self.reference is None
            else int(d.sweep_index[self.reference]) + 1,
            "grating wavelengths [nm]": "; ".join(f"{v:g}" for v in self._nominal()),
            "grating window [nm]": self.window_nm(),
            "hidden gratings [nm]": ", ".join(f"{h:g}" for h in self.hidden),
        }
        cur = self.cursors["scan"]
        if cur.markers_on:
            la, lb = cur.marker_lengths()
            extra["marker A: axis [Hz]"] = cur.markers[0].value()
            extra["marker A: L [m]"] = la
            extra["marker B: axis [Hz]"] = cur.markers[1].value()
            extra["marker B: L [m]"] = lb
            extra["ΔL = L_B - L_A [m]"] = None if la is None or lb is None else lb - la
        return extra
