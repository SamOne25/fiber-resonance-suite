"""Frequency scan: peak scan, length map, heatmap, gratings and crosstalk (like FS_viewer).

* **Peak scan**: peak level of every sweep over the fundamental frequency f_GF = f / n.
  Click a point to pin its spectrum below (click again to release), Ctrl+click sets the
  reference point for the length (L_ref), Shift+click hides the grating at that wavelength.
* **Length map**: peak level over the fiber length L = c₀ / (k · n_g · f_GF), raw or
  dispersion-corrected (L_DS), with a level threshold.
* **Heatmap**: all spectra over wavelength and length (raw or dispersion-corrected).
* **Gratings**: nominal wavelengths and a window; every point is coloured by its grating.
* **Crosstalk**: level of every grating at the frequency of every other grating.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt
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
    QSplitter,
    QTabWidget,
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
from frsuite.apps.analyze.base import AnalysisContext, AnalysisPage, ResultTable, selected_files
from frsuite.apps.analyze.compute import evaluate, sweep_frequency_hz, sweep_label
from frsuite.apps.analyze.length_cursor import LengthCursor
from frsuite.core.model import MeasurementMode
from frsuite.gui_common.plots import SERIES_COLORS, make_plot, pen
from frsuite.gui_common.tooltips import set_tip
from frsuite.io import MeasurementFile

__all__ = ["FreqScanPage", "heatmap_image", "parse_wavelengths"]

GRATING_COLORS = ("#2f6fb3", "#d55e00", "#009e73", "#cc79a7", "#e69f00", "#56b4e9", "#8c564b")
UNASSIGNED = "#9a9a9a"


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


class FreqScanPage(AnalysisPage):
    """Evaluation of frequency scans."""

    title = "Frequency scan"
    explain_method = (
        "peak of every sweep (method of the analysis parameters), sorted by frequency; "
        "gratings: strongest point within ± window/2 of each nominal wavelength"
    )
    explain_formula = (
        "f_GF = f / n;  L = c₀ / (k·n_g·f_GF);  Δt = D·(k·L_ref)·(λ − λ_ref);  "
        "L_DS = c₀·(1/f_GF − Δt) / (k·n_g);  crosstalk XT = P_h − P_g"
    )
    explain_doc = "freqscan"

    def __init__(self, ctx: AnalysisContext, parent: QWidget | None = None) -> None:
        """Create the page."""
        super().__init__(ctx, parent)
        self.file = QComboBox()
        self.file.setMinimumContentsLength(28)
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
        self.nominal.setPlaceholderText("Nominal grating wavelengths [nm], e.g. 1545; 1550; 1555")
        self.win_nm = QDoubleSpinBox()
        self.win_nm.setRange(0.001, 100)
        self.win_nm.setDecimals(3)
        self.win_nm.setValue(2.0)
        self.win_nm.setSuffix(" nm")
        detect = QPushButton("Detect gratings")
        show_all = QPushButton("Show all")
        release = QPushButton("Release all")
        set_tip(self.file, "fs.file")
        set_tip(self.n, "fs.n")
        set_tip(self.corrected, "fs.corrected")
        set_tip(self.threshold, "fs.threshold")
        set_tip(self.nominal, "fs.nominal")
        set_tip(self.win_nm, "fs.window")
        set_tip(detect, "fs.detect")
        set_tip(show_all, "fs.show_all")
        set_tip(release, "fs.release")
        bar1 = QHBoxLayout()
        bar1.addWidget(QLabel("File:"))
        bar1.addWidget(self.file, 1)
        bar1.addWidget(QLabel("Harmonic n:"))
        bar1.addWidget(self.n)
        bar1.addWidget(self.auto_n)
        bar1.addWidget(self.corrected)
        bar1.addWidget(QLabel("Threshold:"))
        bar1.addWidget(self.threshold)
        self.markers = QCheckBox("Markers A/B (ΔL)")
        set_tip(self.markers, "fs.markers")
        bar1.addWidget(self.markers)
        bar2 = QHBoxLayout()
        bar2.addWidget(self.nominal, 1)
        bar2.addWidget(QLabel("Window:"))
        bar2.addWidget(self.win_nm)
        bar2.addWidget(detect)
        bar2.addWidget(show_all)
        bar2.addWidget(release)

        self.scan_plot = make_plot("Fundamental frequency f_GF [Hz]", "Peak level [dBm]")
        self.length_plot = make_plot("Fiber length L [m]", "Peak level [dBm]")
        self.heat_plot = make_plot("Wavelength [nm]", "Fiber length L [m]")
        self.heat_img = pg.ImageItem()
        self.heat_plot.getPlotItem().addItem(self.heat_img)
        self.cross = ResultTable(ctx)
        self.table_view = ResultTable(ctx)
        self.views = QTabWidget()
        self.views.addTab(self.scan_plot, "Peak scan")
        self.views.addTab(self.length_plot, "Length map")
        self.views.addTab(self.heat_plot, "Heatmap")
        self.views.addTab(self.table_view, "Table")
        self.views.addTab(self.cross, "Crosstalk")
        self.spec_plot = make_plot("Wavelength [nm]", "Power [dBm]")
        self.spec_plot.addLegend(offset=(-10, 10))
        self.info = QLabel(
            "Click = pin spectrum · Ctrl+click = reference point for L_ref · "
            "Shift+click = hide grating"
        )
        self.info.setWordWrap(True)
        split = QSplitter(Qt.Orientation.Vertical)
        split.addWidget(self.views)
        split.addWidget(self.spec_plot)
        split.setSizes([480, 260])
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.addLayout(bar1)
        lay.addLayout(bar2)
        lay.addWidget(split, 1)
        lay.addWidget(self.info)

        self.mf: MeasurementFile | None = None
        self.data: FreqScanData | None = None
        self.lmap: LengthMap | None = None
        self.centres: list[tuple[float, int]] = []
        self.hidden: list[float] = []
        self.pinned: list[int] = []
        self.reference: int | None = None
        self.groups = np.zeros(0, dtype=int)
        self._files: list[MeasurementFile] = []
        self.cursors = {
            "scan": LengthCursor(self.scan_plot, self._length_of_fgf, "x", "Hz"),
            "length": LengthCursor(self.length_plot, lambda v: v, "x", "m"),
            "heat": LengthCursor(self.heat_plot, lambda v: v, "y", "m"),
        }
        self.markers.toggled.connect(self._toggle_markers)

        self.file.currentIndexChanged.connect(self._file_changed)
        self.auto_n.toggled.connect(self._auto_toggled)
        self.n.valueChanged.connect(self._recompute)
        self.corrected.toggled.connect(self._draw)
        self.threshold.valueChanged.connect(self._draw)
        detect.clicked.connect(self.detect)
        show_all.clicked.connect(self._show_all)
        release.clicked.connect(self._release)
        self.win_nm.valueChanged.connect(self.detect)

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
    def _candidates(self) -> list[MeasurementFile]:
        sel = self.ctx.selection()
        files = selected_files(sel) or self.ctx.files()
        out = [
            mf
            for mf in files
            if mf.meta.mode is MeasurementMode.FREQUENCY_SCAN
            or len({sweep_frequency_hz(mf, i) for i in range(min(mf.n_sweeps, 50))} - {None}) > 1
        ]
        return out

    def refresh(self) -> None:
        """Offer the frequency scans of the selection and evaluate the chosen one."""
        files = self._candidates()
        current = self.mf
        self._files = files
        self.file.blockSignals(True)
        self.file.clear()
        for mf in files:
            self.file.addItem(f"{mf.name} ({mf.n_sweeps} sweeps)")
        idx = next((k for k, mf in enumerate(files) if mf is current), 0)
        self.file.setCurrentIndex(idx if files else -1)
        self.file.blockSignals(False)
        new = files[idx] if files else None
        if new is not current:
            self.pinned, self.reference, self.hidden = [], None, []
        self.mf = new
        self._recompute()

    def _file_changed(self, k: int) -> None:
        self.mf = self._files[k] if 0 <= k < len(self._files) else None
        self.pinned, self.reference, self.hidden = [], None, []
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
        mf = self.mf
        self.data = self.lmap = None
        if mf is None or mf.spectra is None:
            self._draw()
            return
        p = self.ctx.params
        freqs = [sweep_frequency_hz(mf, i) for i in range(mf.n_sweeps)]
        self.data = prepare_frequency_scan(
            freqs, mf.spectra[:, :, :2], p.peak_method, p.detection_limit_dbm
        )
        n = self.divider()
        if self.auto_n.isChecked():
            self.n.blockSignals(True)
            self.n.setValue(n)
            self.n.blockSignals(False)
        if self.data.n:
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
        d = self.data
        nominal = parse_wavelengths(self.nominal.text())
        if d is None or d.n == 0 or not nominal:
            self.centres = []
            self.groups = np.full(0 if d is None else d.n, -1, dtype=int)
        else:
            w = self.win_nm.value()
            self.centres = detect_gratings(d.peak_nm, d.peak_dbm, nominal, w, self.hidden)
            self.groups = assign_gratings(d.peak_nm, self.centres, w)
        if redraw:
            self._draw()

    def _show_all(self) -> None:
        self.hidden = []
        self.detect()

    def _release(self) -> None:
        self.pinned = []
        self.reference = None
        self._recompute()

    # ------------------------------------------------------------------ drawing
    def _colors(self) -> list[str]:
        if self.data is None:
            return []
        if len(self.groups) != self.data.n:
            return [SERIES_COLORS[0]] * self.data.n
        return [
            GRATING_COLORS[g % len(GRATING_COLORS)]
            if g >= 0
            else (UNASSIGNED if self.centres else SERIES_COLORS[0])
            for g in self.groups
        ]

    def _draw(self) -> None:
        for w in (self.scan_plot, self.length_plot, self.heat_plot, self.spec_plot):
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
            self._attach_cursors()
            return
        self.scan_plot.getPlotItem().setTitle(None)
        colors = self._colors()
        brushes = [pg.mkBrush(c) for c in colors]
        n = float(self.n.value())
        f_gf = d.f_fundamental(n)
        scan = pg.ScatterPlotItem(
            f_gf, d.peak_dbm, size=7, brush=brushes, pen=None, data=list(range(d.n))
        )
        scan.sigClicked.connect(self._clicked)
        it = self.scan_plot.getPlotItem()
        it.addItem(scan)
        it.setLabel("bottom", f"Fundamental frequency f_GF = f / {n:g} [Hz]")
        for k in self.pinned:
            it.addItem(pg.InfiniteLine(f_gf[k], angle=90, pen=pen("#d62728", 1, True)))
        if self.reference is not None and self.reference < d.n:
            it.addItem(pg.InfiniteLine(f_gf[self.reference], angle=90, pen=pen("#000000", 1.5)))

        if lm is not None:
            corr = self.corrected.isChecked()
            length = lm.length_corrected_m if corr else lm.length_m
            th = self.threshold.value()
            m = d.peak_dbm >= th
            lp = self.length_plot.getPlotItem()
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
        self._draw_pinned()
        self._attach_cursors()
        self.table_view.set_rows(self.table()[0])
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
        self.info.setText(
            "Click = pin spectrum · Ctrl+click = reference point · Shift+click = hide grating"
            + ("\n" + " | ".join(msgs) if msgs else "")
        )

    def _draw_heatmap(self, lm: LengthMap, corr: bool, threshold: float) -> None:
        mf, d = self.mf, self.data
        if mf is None or d is None or mf.spectra is None:
            return
        sp = mf.spectra[d.sweep_index]
        x, y = heatmap(sp[:, :, :2], lm, self.ctx.params.resonator_settings(), corr)
        z = np.where(sp[:, :, 1] >= threshold, sp[:, :, 1], threshold)
        try:
            img, (x0, x1, y0, y1) = heatmap_image(x, y, z)
        except ValueError:
            return
        self.heat_img.setImage(np.nan_to_num(img, nan=threshold), autoLevels=True)
        self.heat_img.setColorMap(pg.colormap.get("viridis"))
        self.heat_img.setRect(pg.QtCore.QRectF(x0, y0, x1 - x0, y1 - y0))
        self.heat_plot.getPlotItem().setLabel(
            "left", "Dispersion-corrected length L_DS [m]" if corr else "Fiber length L [m]"
        )

    def _draw_pinned(self) -> None:
        mf, d = self.mf, self.data
        item = self.spec_plot.getPlotItem()
        if item.legend is not None:
            item.legend.clear()
        if mf is None or d is None:
            return
        for k, idx in enumerate(self.pinned):
            i = int(d.sweep_index[idx])
            s = mf.sweep_spectrum(i)
            if s is None:
                continue
            item.plot(s[:, 0], s[:, 1], pen=pen(k + 1, 1.2), name=sweep_label(mf, i, False))
        for c, (lam, _) in enumerate(self.centres):
            item.addItem(
                pg.InfiniteLine(
                    lam, angle=90, pen=pen(GRATING_COLORS[c % len(GRATING_COLORS)], 1, True)
                )
            )
        if not self.pinned:
            item.setTitle("Click points in the peak scan to show their spectra here")
        else:
            item.setTitle(None)

    def _clicked(self, _item: Any, points: Any, *_: Any) -> None:
        if not len(points) or self.data is None:
            return
        k = int(points[0].data())
        mods = QApplication.keyboardModifiers()
        if mods & Qt.KeyboardModifier.ControlModifier:
            self.reference = None if self.reference == k else k
            self._recompute()
            return
        if mods & Qt.KeyboardModifier.ShiftModifier:
            lam = float(self.data.peak_nm[k])
            near = [c for c, _ in self.centres if abs(c - lam) <= self.win_nm.value() / 2]
            nominal = parse_wavelengths(self.nominal.text())
            hide = [n for n in nominal if any(abs(n - c) <= self.win_nm.value() / 2 for c in near)]
            self.hidden += hide or []
            self.detect()
            return
        if k in self.pinned:
            self.pinned.remove(k)
        else:
            self.pinned.append(k)
        self._draw()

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
                self.win_nm.value(),
                detection_limit_dbm=self.ctx.params.detection_limit_dbm,
            )
        except ValueError:
            self.cross.set_rows([])
            return
        out = []
        for r in rows:
            row: dict[str, Any] = {"grating [nm]": r.centre_nm, "level [dBm]": r.level_dbm}
            for lam, cell in r.cells.items():
                row[f"at {lam:.3f} nm [dB]"] = (
                    f"< {cell.db:.1f}" if cell.upper_bound else round(cell.db, 2)
                )
            out.append(row)
        self.cross.set_rows(out)

    # ------------------------------------------------------------------ export
    def plot_widgets(self) -> list[Any]:
        """The visible view and the pinned spectra."""
        w = self.views.currentWidget()
        plots = [w] if w in (self.scan_plot, self.length_plot, self.heat_plot) else []
        return plots + ([self.spec_plot] if self.pinned else [])

    def table(self) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        """One row per point of the scan."""
        d, lm, mf = self.data, self.lmap, self.mf
        if d is None or mf is None:
            return [], {}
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
        extra = {
            "harmonic n (f_GF = f / n)": n,
            "reference point (sweep)": None
            if self.reference is None
            else int(d.sweep_index[self.reference]) + 1,
            "grating wavelengths [nm]": self.nominal.text(),
            "grating window [nm]": self.win_nm.value(),
            "hidden gratings [nm]": ", ".join(f"{h:g}" for h in self.hidden),
        }
        cur = self.cursors["scan"]
        if cur.markers_on:
            la, lb = cur.marker_lengths()
            extra["marker A: f_GF [Hz]"] = cur.markers[0].value()
            extra["marker A: L [m]"] = la
            extra["marker B: f_GF [Hz]"] = cur.markers[1].value()
            extra["marker B: L [m]"] = lb
            extra["ΔL = L_B - L_A [m]"] = None if la is None or lb is None else lb - la
        return rows, extra
