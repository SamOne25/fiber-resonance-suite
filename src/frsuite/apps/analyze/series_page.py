"""ParamScan: a parameter scan or single spectra as tiles, sweep by sweep.

Left an overview map of all opened measurements of this kind (one cell per sweep, coloured by
the highest level; parameter scans grouped by the scanned parameter, then the single spectra
with one row per day). Right the tiles of the chosen measurement: highest level, spectrum
heatmap, peak wavelength and peak level per band over the scanned parameter, all spectra,
photodiode and driver, photodiode heatmap and a table. The mouse chooses the sweep; a click
keeps it.

The kind of a parameter scan (threshold, pulse length, harmonics, OSA resolution) follows from
the varied setting and can be changed above the overview; the suitable tiles come to the front.

A second measurement can be drawn on top (*Compare with*). Only for looking at the data:
nothing is rated; the threshold of a threshold measurement is a proposal.
What was varied is found in :mod:`frsuite.apps.analyze.series`.
"""

from __future__ import annotations

import contextlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QPoint, QRectF, Qt, QTimer
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
)

from frsuite.analysis.freqscan_dt import DtSettings, PulseMap, color_limits, pulse_map
from frsuite.analysis.series import TrendFit, fit_threshold
from frsuite.apps.analyze.base import AnalysisContext, ResultTable
from frsuite.apps.analyze.compute import (
    QUANTITIES,
    column_name,
    effective_rbw,
    evaluate,
    setting,
    sweep_label,
)
from frsuite.apps.analyze.panels import IdleWork, PanelPage
from frsuite.apps.analyze.series import (
    LINE_DB,
    SCAN_TYPES,
    BandPeaks,
    LineOverview,
    Varied,
    band_peaks,
    common_grid,
    is_parameter_scan,
    is_single,
    line_overview,
    nearest,
    scan_type,
    summary,
    varied,
)
from frsuite.apps.analyze.tiles import (
    COLOR_MAPS,
    PixelMap,
    SteadyLabel,
    band_color,
    band_line,
    color_map,
    column_grid,
    curve_colors,
    diverging_map,
    driver_on_pd_scale,
    plot_box,
    with_label,
)
from frsuite.core.settings import config_dir
from frsuite.gui_common.plot_help import add_plot_help
from frsuite.gui_common.plots import PeakImageItem, decimate, make_plot, pen
from frsuite.gui_common.tooltips import set_tip
from frsuite.io import MeasurementFile

__all__ = ["ParamScanPage"]

OTHER = "#e7298a"
"""Colour of the second measurement."""
GREY = "#9a9a9a"
ORANGE = "#e69f00"
FIT = "#d62728"
FRONT = {
    "threshold": ("over", "spec", "table"),
    "pulse": ("over", "width", "trace"),
    "harmonic": ("over", "spec", "trace"),
    "rbw": ("over", "width", "table"),
}
"""Tiles that come to the front for a kind of scan (*Other setting*: nothing changes)."""
MAX_NAMES = 10
"""So many pulses are named in the legend, else only the first and the last one."""
TABLE_KEYS = ("peak_nm", "peak_dbm", "snr_db", "width_pm", "p_total_dbm", "p_line_dbm")


@dataclass
class _Shown:
    """Everything calculated once per measurement."""

    mf: MeasurementFile
    params: list[Varied]
    lines: LineOverview
    lam: np.ndarray
    z: np.ndarray
    bands: list[BandPeaks]
    pulses: PulseMap | None


@dataclass
class _Row:
    """One row of the overview map: cells (measurement, sweep) or a group heading."""

    text: str
    cells: list[tuple[MeasurementFile, int]]


def _theme_text_color(widget: Any) -> str:
    return str(widget.palette().color(QPalette.ColorRole.Text).name())


class ParamScanPage(PanelPage):
    """Parameter scans and single spectra, one measurement at a time."""

    title = "ParamScan"
    layout_name = "paramscan_tiles_2.json"
    map_title = "All parameter scans and single spectra"
    empty_text = "Open a parameter scan or a single spectrum in the Data panel."
    explain_method = (
        "highest finite point of every sweep; background = median of the spectrum; bands are "
        "found in the maximum of all sweeps; line = highest point ≥ 10 dB above the background"
    )
    explain_doc = "series"

    def __init__(self, ctx: AnalysisContext, parent: Any = None) -> None:
        """Create the page."""
        super().__init__(ctx, parent)
        self.file = QComboBox()
        self.file.setMinimumContentsLength(24)
        self.prev_btn = QPushButton("◀")
        self.next_btn = QPushButton("▶")
        self.other = QComboBox()
        self.other.setMinimumContentsLength(18)
        self.axis = QComboBox()
        self.linear = QCheckBox("Linear (nW)")
        self.total = QCheckBox("Total power")
        self.delta = QCheckBox("Δλ to strongest sweep")
        self.deviation = QCheckBox("Deviation from median pulse")
        self.cmap = QComboBox()
        self.cmap.addItems(list(COLOR_MAPS))
        self.type = QComboBox()
        self.type_info = QLabel("")
        self.fit = QCheckBox("Threshold")
        self.fit_auto = QPushButton("Automatic")
        self.fit_text = QLabel("")
        self.fit_text.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.all_pulses = QCheckBox("All sweeps")
        for b in (self.prev_btn, self.next_btn):
            b.setMaximumWidth(32)
        for w, key in (
            (self.file, "series.file"),
            (self.prev_btn, "series.previous"),
            (self.next_btn, "series.next"),
            (self.other, "series.other"),
            (self.axis, "series.axis"),
            (self.linear, "series.linear"),
            (self.total, "series.total"),
            (self.delta, "series.delta"),
            (self.deviation, "fsdt.deviation"),
            (self.cmap, "fsdt.heat_cmap"),
            (self.type, "series.type"),
            (self.fit, "series.fit"),
            (self.fit_auto, "series.fit_auto"),
            (self.all_pulses, "series.all_pulses"),
        ):
            set_tip(w, key)

        self.p_over = make_plot("", "Highest level [dBm]")
        add_plot_help(self.p_over, "Highest level (ParamScan)")
        self.p_heat = make_plot("", "Wavelength [nm]")
        add_plot_help(self.p_heat, "Spectrum heatmap (ParamScan)")
        self.p_wl = make_plot("", "Peak wavelength [nm]")
        add_plot_help(self.p_wl, "Peak wavelength per band (ParamScan)")
        self.p_level = make_plot("", "Peak level [dBm]")
        add_plot_help(self.p_level, "Peak level per band (ParamScan)")
        self.p_level.addLegend(offset=(-10, 10))
        self.p_spec = make_plot("Wavelength [nm]", "Level [dBm]")
        add_plot_help(self.p_spec, "Spectra (ParamScan)")
        self.p_trace = make_plot("Time in pulse [ns]", "Photodiode CH3 [V]")
        add_plot_help(self.p_trace, "Photodiode and driver (ParamScan)")
        self.p_trace.addLegend(offset=(-10, 10))
        self.p_pd = make_plot("", "Time in pulse [ns]")
        add_plot_help(self.p_pd, "Photodiode heatmap (ParamScan)")
        self.p_width = make_plot("", "Line width [pm]")
        add_plot_help(self.p_width, "Line width (ParamScan)")
        self.p_map = PixelMap(self._map_hover, self._map_clicked, self._map_menu)
        add_plot_help(self.p_map, "Overview of all measurements", right=True)
        self.values = ResultTable(ctx)
        self.scan_plots = [
            self.p_over,
            self.p_heat,
            self.p_wl,
            self.p_level,
            self.p_pd,
            self.p_width,
        ]
        self.link_x(self.scan_plots)
        self.plots = {
            "over": self.p_over,
            "heat": self.p_heat,
            "wl": self.p_wl,
            "level": self.p_level,
            "pd": self.p_pd,
            "width": self.p_width,
            "spec": self.p_spec,
            "trace": self.p_trace,
        }
        self.heat_img = PeakImageItem()
        self.pd_img = pg.ImageItem()

        self.over_box = plot_box(self.p_over, self.linear, self.total, self.fit, self.fit_auto)
        lay = self.over_box.layout()
        assert isinstance(lay, QVBoxLayout)
        lay.insertWidget(1, self.fit_text)
        self.build_panels(
            config_dir() / self.layout_name,
            (
                (
                    "map",
                    self.map_title,
                    plot_box(self.p_map, with_label("Kind:", self.type), self.type_info),
                ),
                ("over", "Highest level", self.over_box),
                (
                    "heat",
                    "Spectrum heatmap",
                    plot_box(self.p_heat, with_label("Colours:", self.cmap)),
                ),
                ("wl", "Peak wavelength per band", plot_box(self.p_wl, self.delta)),
                ("level", "Peak level per band", self.p_level),
                ("spec", "Spectra", self.p_spec),
                ("trace", "Photodiode and driver", plot_box(self.p_trace, self.all_pulses)),
                ("pd", "Photodiode heatmap", plot_box(self.p_pd, self.deviation)),
                ("width", "Line width", self.p_width),
                ("table", "Values", self.values),
            ),
            (
                ("map",),
                ("over", "wl", "level"),
                ("spec", "heat", "width"),
                ("trace", "pd", "table"),
            ),
            columns=0.4,
            rows=(0.4, 0.5),
        )

        bar1 = QHBoxLayout()
        bar1.addWidget(self.prev_btn)
        bar1.addWidget(self.file, 2)
        bar1.addWidget(self.next_btn)
        bar1.addWidget(QLabel("Compare with:"))
        bar1.addWidget(self.other, 1)
        bar1.addWidget(QLabel("x axis:"))
        bar1.addWidget(self.axis)
        bar1.addWidget(self.tiles_btn)
        bar1.addWidget(self.reset_btn)
        self.header = QLabel("")
        self.header.setWordWrap(True)
        self.header.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.info = SteadyLabel()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.addLayout(bar1)
        lay.addWidget(self.header)
        lay.addWidget(self.panels, 1)
        lay.addWidget(self.add_player())
        lay.addWidget(self.info)

        self._type_shown = ""  # kind of scan the tiles are arranged for
        self._announced: set[Path] = set()
        self._fit_range: tuple[float, float] | None = None  # None = automatic
        self._fit: TrendFit | None = None
        self._background = 0.0
        self._sweep_items: list[Any] = []
        self.shown: _Shown | None = None
        self.compared: _Shown | None = None
        self._files: list[MeasurementFile] = []
        self._levels: dict[int, tuple[MeasurementFile, LineOverview]] = {}
        self._rows: list[_Row] = []
        self._cursors: list[pg.InfiniteLine] = []
        self._chosen_curves: dict[str, pg.PlotDataItem] = {}
        self.add_compare_menu(
            [
                *((p, "spectra", "spectra") for p in (self.p_spec, self.p_heat, self.p_over)),
                *((p, "spectra", "spectra") for p in (self.p_wl, self.p_level)),
                (self.p_trace, "driver", "driver (CH2)"),
                (self.p_trace, "pd", "photodiode"),
                (self.p_pd, "pd", "photodiode"),
            ]
        )
        self._work = IdleWork(self._overview, self._draw_map, self)

        self.file.currentIndexChanged.connect(self._file_changed)
        self.prev_btn.clicked.connect(lambda: self._step(-1))
        self.next_btn.clicked.connect(lambda: self._step(1))
        self.other.currentIndexChanged.connect(self._other_changed)
        self.axis.currentIndexChanged.connect(self._axis_changed)
        self.type.currentIndexChanged.connect(self._type_chosen)
        self.fit_auto.clicked.connect(lambda: self._set_fit_range(None))
        for box in (
            self.linear,
            self.total,
            self.fit,
            self.delta,
            self.deviation,
            self.all_pulses,
        ):
            box.toggled.connect(lambda _on: self._draw())
        self.cmap.currentTextChanged.connect(lambda _t: self._draw())
        for p in self.scan_plots:
            p.scene().sigMouseMoved.connect(lambda pos, w=p: self._hover(w, pos))
            p.scene().sigMouseClicked.connect(lambda ev, w=p: self._clicked(w, ev))

    # ------------------------------------------------------------------ data
    def accepts(self, mf: MeasurementFile) -> bool:
        """Parameter scans, single and repeated sweeps (no frequency scans and hops)."""
        return is_parameter_scan(mf) or is_single(mf)

    def refresh(self) -> None:
        """List the measurements of this kind and show the selected one."""
        self._files = [
            mf for mf in self.ctx.files() if mf.has("spectra") and mf.n_sweeps and self.accepts(mf)
        ]
        old = self.shown.mf if self.shown is not None else None
        idx = self.follow_selection(self._files, old)
        self.file.blockSignals(True)
        self.file.clear()
        for mf in self._files:
            self.file.addItem(f"{mf.name} ({mf.n_sweeps} sweeps)")
        self.file.setCurrentIndex(idx)
        self.file.blockSignals(False)
        self._fill_other()
        open_ids = {id(mf) for mf in self._files}
        self._levels = {k: v for k, v in self._levels.items() if k in open_ids}
        shown = self._files[idx] if idx >= 0 else None
        self._show_file(shown, self.selected_sweep(shown))
        self._work.start([mf for mf in self._files if id(mf) not in self._levels])
        self._draw_map()
        self._announce()

    # ------------------------------------------------------------------ kind of scan
    def kind_of(self, mf: MeasurementFile) -> str:
        """Kind of a parameter scan: the chosen one, else the detected one."""
        chosen = (self.ctx.store.get(mf.path).param_scan or {}).get("type")
        return str(chosen) if chosen in SCAN_TYPES else scan_type(varied(mf))

    def set_kind(self, mf: MeasurementFile, kind: str) -> None:
        """Choose the kind of a scan; the detected one is not stored."""
        stored = self.ctx.store.get(mf.path)
        choice = dict(stored.param_scan or {})
        choice.pop("type", None)
        if kind != scan_type(varied(mf)):
            choice["type"] = kind
        self._store_choice(mf, choice)
        if self.shown is not None and self.shown.mf is mf:
            self._apply_kind()
            self._draw()
        self._draw_map()

    def _store_choice(self, mf: MeasurementFile, choice: dict[str, Any]) -> None:
        stored = self.ctx.store.get(mf.path)
        if (stored.param_scan or {}) != choice:
            stored.param_scan = choice or None
            self.ctx.store.write(mf.path)

    def _announce(self) -> None:
        """Say once per measurement what was detected."""
        new = [
            mf
            for mf in self._files
            if is_parameter_scan(mf)
            and mf.path not in self._announced
            and not (self.ctx.store.get(mf.path).param_scan or {}).get("type")
        ]
        self._announced |= {mf.path for mf in new}
        kinds = [k for k in map(self.kind_of, new) if k != "other"]
        if not kinds:
            return
        if len(new) == 1:
            text = f"{new[0].name}: detected as {SCAN_TYPES[kinds[0]]}"
            text += f" ({varied(new[0])[0].label} varies)."
        else:
            found = ", ".join(
                f"{kinds.count(k)} × {name}" for k, name in SCAN_TYPES.items() if k in kinds
            )
            text = f"{len(new)} parameter scans, detected: {found}."
        self.ctx.notify("info", text + " Not right? Change it under 'Kind' above the overview.")

    def _fill_kind(self) -> None:
        """Choice above the overview for the measurement shown."""
        s = self.shown
        scan = s is not None and is_parameter_scan(s.mf)
        self.type.blockSignals(True)
        self.type.clear()
        self.type_info.setText("")
        if s is not None and scan:
            detected = scan_type(s.params)
            for key, name in SCAN_TYPES.items():
                self.type.addItem(name + (" (detected)" if key == detected else ""), key)
            self.type.setCurrentIndex(self.type.findData(self.kind_of(s.mf)))
            self.type_info.setText(s.mf.name)
        self.type.setEnabled(scan)
        self.type.blockSignals(False)

    def _type_chosen(self, _i: int) -> None:
        if self.shown is not None and self.type.currentData():
            self.set_kind(self.shown.mf, str(self.type.currentData()))

    def _apply_kind(self) -> None:
        """Options and tiles for the kind of the measurement shown."""
        self._fill_kind()
        s = self.shown
        scan = s is not None and is_parameter_scan(s.mf)
        kind = self.kind_of(s.mf) if s is not None and scan else "other"
        if kind == self._type_shown:
            return
        first, self._type_shown = not self._type_shown, kind
        if first and kind == "other":
            return
        for box, on in (
            (self.linear, kind == "threshold"),
            (self.total, kind == "threshold"),
            (self.fit, kind == "threshold"),
            (self.all_pulses, kind == "pulse"),
        ):
            box.blockSignals(True)
            box.setChecked(on)
            box.blockSignals(False)
        for key in FRONT.get(kind, ()):
            self.panels.bring(key)

    # ------------------------------------------------------------------ threshold
    def _load_fit_range(self) -> None:
        """Range chosen for this measurement (only for the setting it was chosen for)."""
        self._fit_range = None
        s = self.shown
        choice = {} if s is None else self.ctx.store.get(s.mf.path).param_scan or {}
        rng = choice.get("fit_range")
        if s is None or choice.get("fit_setting") != self.parameter().name:
            return
        if isinstance(rng, list) and len(rng) == 2:
            with contextlib.suppress(TypeError, ValueError):
                self._fit_range = (float(rng[0]), float(rng[1]))

    def _set_fit_range(self, rng: tuple[float, float] | None) -> None:
        """Points of the threshold fit (``None`` = automatic); stored with the measurement."""
        s = self.shown
        if s is None:
            return
        choice = dict(self.ctx.store.get(s.mf.path).param_scan or {})
        choice.pop("fit_range", None)
        choice.pop("fit_setting", None)
        if rng is not None:
            choice |= {"fit_range": list(rng), "fit_setting": self.parameter().name}
        self._store_choice(s.mf, choice)
        self._fit_range = rng
        self._draw()

    def _draw_fit(self, s: _Shown) -> None:
        """Straight line through the points above the threshold (always fitted in nW)."""
        self._fit = None
        v = self.parameter()
        self.fit.setEnabled(not v.octaves)
        on = self.fit.isChecked() and not v.octaves
        self.fit_text.setVisible(on)
        self.fit_auto.setVisible(on and self._fit_range is not None)
        if not on:
            return
        x, power = v.positions(), self._over_values(s, linear=True)
        try:
            fit, (lo, hi), background = fit_threshold(x, power, self._fit_range)
        except ValueError as exc:
            self.fit_text.setText(f"No threshold: {exc}")
            lo_hi = self._fit_range
            if lo_hi is not None:
                self._add_fit_region(*lo_hi)
            return
        self._fit, self._background = fit, background
        assert fit.threshold is not None
        error = f" ± {fit.threshold_err:.2g}" if fit.threshold_err else ""
        self.fit_text.setText(
            f"<b>Threshold {fit.threshold:.4g}{error} {v.unit}</b> · slope {fit.slope:.3g} "
            f"nW/{v.unit} · R² {fit.r_squared:.4f} · {fit.n_points} points "
            + ("(chosen)" if self._fit_range is not None else "(proposal, edges can be moved)")
        )
        item = self.p_over.getPlotItem()
        xx = np.linspace(min(lo, fit.threshold), hi, 200)
        yy = fit.slope * xx + fit.intercept
        if not self.linear.isChecked():
            yy = 10 * np.log10(np.where(yy > 0, yy, np.nan) * 1e-6)
        item.addItem(pg.PlotDataItem(xx, yy, pen=pen(FIT, 1.6, dashed=True), connect="finite"))
        item.addItem(pg.InfiniteLine(fit.threshold, angle=90, pen=pen(FIT, 1.2)))
        if background > 0:
            level = background if self.linear.isChecked() else 10 * np.log10(background * 1e-6)
            item.addItem(pg.InfiniteLine(level, angle=0, pen=pen(FIT, 1, dashed=True)))
        steps = np.unique(x[np.isfinite(x)])
        half = float(np.median(np.diff(steps))) / 2 if steps.size > 1 else 0.0
        if self._fit_range is None:
            self._add_fit_region(lo - half, hi + half)
        else:
            self._add_fit_region(*self._fit_range)

    def _add_fit_region(self, lo: float, hi: float) -> None:
        region = pg.LinearRegionItem(
            (lo, hi), movable=False, brush=pg.mkBrush(214, 39, 40, 18), pen=pen(FIT, 1, True)
        )
        for line in region.lines:
            line.setMovable(True)
        region.setZValue(-5)
        region.sigRegionChangeFinished.connect(
            # after the mouse event: the plot is drawn again
            lambda r: QTimer.singleShot(0, self, lambda: self._set_fit_range(_ends(r)))
        )
        self.p_over.getPlotItem().addItem(region, ignoreBounds=True)

    # ------------------------------------------------------------------ measurement
    def _overview(self, mf: MeasurementFile) -> None:
        if id(mf) in self._levels:
            return
        loaded = mf.is_loaded
        self._levels[id(mf)] = (mf, line_overview(mf))
        if not loaded:
            mf.unload()  # the overview must not keep every opened file in memory

    def finish_map(self) -> None:
        """Calculate the whole overview map now."""
        self._work.finish()

    def _compute(self, mf: MeasurementFile) -> _Shown:
        self._overview(mf)
        lam, z = common_grid(mf)
        pulses = pulse_map(mf.scope) if mf.scope is not None else None
        return _Shown(
            mf,
            varied(mf),
            self._levels[id(mf)][1],
            lam,
            z,
            band_peaks(mf, lam, z, DtSettings().band_half_nm),
            pulses,
        )

    def _show_file(self, mf: MeasurementFile | None, sweep: int | None = None) -> None:
        old = self.shown
        same = old is not None and old.mf is mf
        if mf is None:
            self.shown = None
        elif not same:
            self.shown = self._compute(mf)
        s = self.shown
        keep = self.axis.currentText() if same else None
        self.axis.blockSignals(True)
        self.axis.clear()
        if s is not None:
            self.axis.addItems([v.label for v in s.params if v.name] + ["Sweep number"])
            if keep is not None:
                self.axis.setCurrentIndex(max(0, self.axis.findText(keep)))
        self.axis.blockSignals(False)
        if s is None:
            self.current = None
        elif sweep is not None:
            self.current, self.pinned = sweep, True
        elif not same or self.current is None:
            level = s.lines.level_dbm
            self.current = int(np.nanargmax(level)) if np.isfinite(level).any() else 0
            self.pinned = False
        if self.compared is not None and self.compared.mf is mf:
            self.other.setCurrentIndex(0)
        self._load_fit_range()
        self._apply_kind()
        self._draw()

    def _file_changed(self, k: int) -> None:
        self._show_file(self._files[k] if 0 <= k < len(self._files) else None)
        self._draw_map()

    def _step(self, by: int) -> None:
        k = self.file.currentIndex() + by
        if 0 <= k < self.file.count():
            self.file.setCurrentIndex(k)

    def _fill_other(self) -> None:
        keep = self.compared.mf if self.compared is not None else None
        self.other.blockSignals(True)
        self.other.clear()
        self.other.addItem("(nothing)")
        for mf in self._files:
            self.other.addItem(mf.name)
        idx = next((k for k, mf in enumerate(self._files) if mf is keep), -1)
        self.other.setCurrentIndex(idx + 1)
        self.other.blockSignals(False)
        if idx < 0:
            self.compared = None

    def _other_changed(self, k: int) -> None:
        mf = self._files[k - 1] if 1 <= k <= len(self._files) else None
        self.compared = self._compute(mf) if mf is not None else None
        self._draw()

    # ------------------------------------------------------------------ axis
    def parameter(self, s: _Shown | None = None) -> Varied:
        """Setting on the x axis (of the measurement shown, or the same one of another)."""
        s = s or self.shown
        assert s is not None
        text = self.axis.currentText()
        for v in s.params:
            if v.name and v.label == text:
                return v
        return Varied("", "Sweep number", "", np.arange(1.0, s.mf.n_sweeps + 1))

    def _axis_changed(self, _i: int) -> None:
        self._load_fit_range()
        self._draw()

    def _set_axis(self, v: Varied) -> None:
        x = v.positions()
        for p in self.scan_plots:
            item = p.getPlotItem()
            item.setLabel("bottom", v.axis)
            ticks = None
            if v.octaves:
                pos = np.unique(x[np.isfinite(x)])
                pos = pos[:: max(1, int(np.ceil(pos.size / 9)))]
                ticks = [[(float(q), f"{2**q:.6g}") for q in pos]]
            item.getAxis("bottom").setTicks(ticks)

    # ------------------------------------------------------------------ drawing
    def _draw(self) -> None:
        for p in self.plots.values():
            item = p.getPlotItem()
            item.clear()
            if item.legend is not None:
                item.legend.clear()
        self._cursors = []
        self._chosen_curves = {}
        self._sweep_items = []
        s = self.shown
        if s is None:
            self.fit_text.setText("")
            self.header.setText(self.empty_text)
            self.info.setText("")
            self.info.reserve([])
            self.values.set_rows([])
            self.player.set_steps(0)
            return
        v = self.parameter()
        x = v.positions()
        self._set_axis(v)
        self._draw_over(s, x)
        self._draw_fit(s)
        self._draw_width(s, x)
        self._draw_heat(s, x)
        self._draw_bands(s, x)
        self._draw_pd(s, x)
        self._draw_all_spectra(s)
        self._draw_all_pulses(s)
        for p in self.scan_plots:
            c = pg.InfiniteLine(angle=90, pen=pen("#ff00ff", 1.2))
            c.setZValue(20)
            p.getPlotItem().addItem(c, ignoreBounds=True)
            self._cursors.append(c)
        self._full_range(x)
        self.header.setText(self._header_text(s))
        self.info.reserve([self._info_text(k) for k in range(s.mf.n_sweeps)])
        rows = self.table()[0]
        self.values.set_rows(rows, [c for c in rows[0] if c != "file"], digits=8)
        self.sync_player(new=True)
        self._draw_sweep()

    def _full_range(self, x: np.ndarray) -> None:
        """Show all sweeps with half a step of space at both ends."""
        ok = x[np.isfinite(x)]
        if ok.size:
            pad = max(0.03 * float(np.ptp(ok)), 0.5 if np.ptp(ok) == 0 else 0.0)
            self.p_over.setXRange(float(ok.min()) - pad, float(ok.max()) + pad, padding=0)

    def _over_values(self, s: _Shown, linear: bool | None = None) -> np.ndarray:
        """Highest level or total power, in dBm or nW."""
        if self.total.isChecked():
            q = QUANTITIES["p_total_dbm"]
            got = [q.get(evaluate(s.mf, i, self.ctx.params)) for i in range(s.mf.n_sweeps)]
            y = np.array([np.nan if g is None else g for g in got], dtype=float)
        else:
            y = s.lines.level_dbm
        if linear is None:
            linear = self.linear.isChecked()
        return np.asarray(10 ** (y / 10) * 1e6 if linear else y)

    def _draw_over(self, s: _Shown, x: np.ndarray) -> None:
        item = self.p_over.getPlotItem()
        name = "Total power in the span" if self.total.isChecked() else "Highest level"
        item.setLabel("left", f"{name} [{'nW' if self.linear.isChecked() else 'dBm'}]")
        series = [(s, x, _theme_text_color(self))]
        if self.compared is not None:
            series.insert(0, (self.compared, self.parameter(self.compared).positions(), OTHER))
        for t, xs, color in series:
            y = self._over_values(t)
            ok = np.flatnonzero(np.isfinite(xs) & np.isfinite(y))
            order = ok[np.argsort(xs[ok], kind="stable")]
            line = t.lines.line[order]
            item.addItem(
                pg.PlotDataItem(
                    xs[order],
                    y[order],
                    pen=pen(color, 1.2),
                    symbol="o",
                    symbolSize=7,
                    symbolPen=pg.mkPen(color, width=1.3),
                    symbolBrush=[pg.mkBrush(color) if on else pg.mkBrush(None) for on in line],
                )
            )

    def _draw_width(self, s: _Shown, x: np.ndarray) -> None:
        """Line width of the sweeps with a line, and the RBW for comparison."""
        item = self.p_width.getPlotItem()
        item.setTitle(
            None if s.lines.line.any() else f"no line ≥ {LINE_DB:g} dB above the background"
        )
        series = [(s, x, _theme_text_color(self))]
        if self.compared is not None:
            series.insert(0, (self.compared, self.parameter(self.compared).positions(), OTHER))
        q = QUANTITIES["width_pm"]
        for t, xs, color in series:
            got = [
                q.get(evaluate(t.mf, i, self.ctx.params)) if on else None
                for i, on in enumerate(t.lines.line)
            ]
            y = np.array([np.nan if g is None else g for g in got], dtype=float)
            ok = np.flatnonzero(np.isfinite(xs) & np.isfinite(y))
            order = ok[np.argsort(xs[ok], kind="stable")]
            item.addItem(
                pg.PlotDataItem(
                    xs[order],
                    y[order],
                    pen=pen(color, 1.2),
                    symbol="o",
                    symbolSize=7,
                    symbolPen=None,
                    symbolBrush=pg.mkBrush(color),
                )
            )
        found = [effective_rbw(s.mf, i, self.ctx.params) for i in range(s.mf.n_sweeps)]
        rbw = np.array([np.nan if r is None else r * 1e3 for r in found], dtype=float)
        ok = np.flatnonzero(np.isfinite(x) & np.isfinite(rbw))
        if ok.size:
            order = ok[np.argsort(x[ok], kind="stable")]
            item.addItem(pg.PlotDataItem(x[order], rbw[order], pen=pen(ORANGE, 1.4, dashed=True)))

    def _draw_heat(self, s: _Shown, x: np.ndarray) -> None:
        item = self.p_heat.getPlotItem()
        item.addItem(self.heat_img)
        self.heat_img.clear()
        rows = np.flatnonzero(np.isfinite(x) & np.isfinite(s.z).any(axis=1))
        if rows.size == 0 or s.lam.size < 2:
            return
        lo, hi = color_limits(s.z[rows], 5.0)
        cols, x0, dx = column_grid(x[rows], finest=True)
        self.heat_img.setImage(np.nan_to_num(s.z[rows][cols], nan=lo), levels=(lo, hi))
        self.heat_img.setColorMap(color_map(self.cmap.currentText()))
        self.heat_img.setRect(
            QRectF(x0, float(s.lam[0]), dx * len(cols), float(s.lam[-1] - s.lam[0]))
        )

    def _draw_bands(self, s: _Shown, x: np.ndarray) -> None:
        wl, lv = self.p_wl.getPlotItem(), self.p_level.getPlotItem()
        delta = self.delta.isChecked()
        wl.setLabel("left", "Δλ to strongest sweep [pm]" if delta else "Peak wavelength [nm]")
        order = np.argsort(x, kind="stable")
        for bi, b in enumerate(s.bands):
            color = band_color(b.nominal_nm, bi)
            k = b.strongest
            if k is None:
                continue
            y = (b.nm - b.nm[k]) * 1e3 if delta else b.nm
            for m, size, alpha in ((b.line, 8, 255), (~b.line, 4, 90)):
                ok = m & np.isfinite(x) & np.isfinite(y)
                if ok.any() and not (delta and alpha < 255):
                    c = pg.mkColor(color)
                    c.setAlpha(alpha)
                    wl.addItem(pg.ScatterPlotItem(x[ok], y[ok], size=size, brush=c, pen=None))
            lv.addItem(
                pg.PlotDataItem(
                    x[order],
                    b.dbm[order],
                    pen=pen(color, 1.4),
                    symbol="o",
                    symbolSize=5,
                    symbolBrush=pg.mkBrush(color),
                    symbolPen=None,
                    connect="finite",
                    name=f"{b.nominal_nm:g} nm",
                )
            )
        if not s.bands:
            wl.setTitle(f"no line ≥ {LINE_DB:g} dB above the background")
            return
        wl.setTitle(None)
        if delta and s.lam.size > 1:
            step = float(np.median(np.diff(s.lam))) * 1e3
            rbw = effective_rbw(s.mf, self.current or 0, self.ctx.params)
            limits = [(step, GREY)] + ([(rbw * 500, ORANGE)] if rbw else [])
            for value, color in limits:
                for sign in (-1, 1):
                    line = pg.InfiniteLine(sign * value, angle=0, pen=pen(color, 1, dashed=True))
                    wl.addItem(line)

    def _draw_pd(self, s: _Shown, x: np.ndarray) -> None:
        item = self.p_pd.getPlotItem()
        item.addItem(self.pd_img)
        self.pd_img.clear()
        pm = s.pulses
        rows = (
            np.flatnonzero(np.isfinite(x) & np.isfinite(pm.pd).any(axis=1))
            if pm is not None
            else np.zeros(0, dtype=int)
        )
        if pm is None or rows.size == 0:
            item.setTitle("no photodiode trace (CH3) in this file")
            return
        item.setTitle(None)
        dev = self.deviation.isChecked()
        z = (pm.deviation if dev else pm.pd)[rows]
        if dev:
            hi = max(1e-12, float(np.nanpercentile(np.abs(z), 99.5)))
            lo = -hi
        else:
            lo, hi = color_limits(z, 0.5)
        cols, x0, dx = column_grid(x[rows], finest=True)
        self.pd_img.setImage(np.nan_to_num(z[cols], nan=0.0 if dev else lo), levels=(lo, hi))
        self.pd_img.setColorMap(diverging_map() if dev else color_map("Inferno (black-yellow)"))
        t = pm.t_ns - pm.onset_ns
        step = float(t[1] - t[0]) if t.size > 1 else 1.0
        self.pd_img.setRect(QRectF(x0, float(t[0]) - step / 2, dx * len(cols), step * t.size))
        item.setLabel("left", "Time in pulse [ns]" + (" · CH3 − median" if dev else " · CH3"))

    def _draw_all_spectra(self, s: _Shown) -> None:
        """All sweeps from dark to light in the order of the parameter, then the chosen one."""
        item = self.p_spec.getPlotItem()
        n = s.mf.n_sweeps
        x = self.parameter().positions()
        order = np.argsort(np.where(np.isfinite(x), x, np.inf), kind="stable")
        if n > 1:
            shown = order[:: max(1, int(np.ceil(n / 60)))]  # more curves cannot be told apart
            colors = curve_colors(len(shown) + 1)
            for c, i in enumerate(shown):
                sp = s.mf.sweep_spectrum(int(i))
                if sp is not None:
                    lam, level = decimate(sp[:, 0], sp[:, 1], 2000)
                    item.addItem(pg.PlotDataItem(lam, level, pen=pg.mkPen(colors[c], width=1)))
        for key, color, width in (
            ("other", OTHER, 1.5),
            ("chosen", _theme_text_color(self), 2.0),
        ):
            curve = pg.PlotDataItem(pen=pen(color, width))
            curve.setZValue(10)
            item.addItem(curve)
            self._chosen_curves[key] = curve
        for bi, b in enumerate(s.bands):
            item.addItem(band_line(b.nominal_nm, bi))

    def _draw_all_pulses(self, s: _Shown) -> None:
        """Photodiode pulses of all sweeps from dark to light in the order of the parameter."""
        pm = s.pulses
        if pm is None or not self.all_pulses.isChecked():
            return
        v = self.parameter()
        x = v.positions()
        order = np.argsort(np.where(np.isfinite(x), x, np.inf), kind="stable")
        order = order[np.isfinite(pm.pd[order]).any(axis=1)]
        shown = order[:: max(1, int(np.ceil(order.size / 60)))]
        colors = curve_colors(len(shown) + 1)
        t = pm.t_ns - pm.onset_ns
        for c, i in enumerate(shown):
            named = len(shown) <= MAX_NAMES or c in (0, len(shown) - 1)
            self.p_trace.getPlotItem().plot(
                t,
                pm.pd[int(i)],
                pen=pg.mkPen(colors[c], width=1),
                name=v.text(int(i)) if named else None,
            )

    def _other_sweep(self) -> int | None:
        """Sweep of the second measurement with the nearest parameter value."""
        s, o, k = self.shown, self.compared, self.current
        if s is None or o is None or k is None:
            return None
        v, w = self.parameter(), self.parameter(o)
        if v.name == w.name and np.isfinite(v.values[k]):
            return nearest(w.values, float(v.values[k]))
        return min(k, o.mf.n_sweeps - 1)

    def _draw_sweep(self) -> None:
        s, k = self.shown, self.current
        item = self.p_trace.getPlotItem()
        for old in self._sweep_items:  # the pulses of all sweeps stay
            item.removeItem(old)
        self._sweep_items = []
        if s is None or k is None:
            return
        x = self.parameter().positions()
        for c in self._cursors:
            c.setVisible(bool(np.isfinite(x[k])))
            if np.isfinite(x[k]):
                c.setPos(float(x[k]))
        sp = s.mf.sweep_spectrum(k)
        if sp is not None:
            self._chosen_curves["chosen"].setData(sp[:, 0], sp[:, 1])
        o, j = self.compared, self._other_sweep()
        if o is not None and j is not None:
            osp = o.mf.sweep_spectrum(j)
            if osp is not None:
                self._chosen_curves["other"].setData(osp[:, 0], osp[:, 1])
            if o.pulses is not None:
                self._sweep_items.append(
                    item.plot(
                        o.pulses.t_ns - o.pulses.onset_ns,
                        o.pulses.pd[j],
                        pen=pen(OTHER, 1.3),
                        name=sweep_label(o.mf, j),
                    )
                )
        pm = s.pulses
        if pm is not None:
            t = pm.t_ns - pm.onset_ns
            chosen = item.plot(t, pm.pd[k], pen=pen(1, 1.5), name="CH3 photodiode")
            chosen.setZValue(10)
            self._sweep_items.append(chosen)
            driver = driver_on_pd_scale(pm.driver, pm.pd, k)
            if driver is not None:
                self._sweep_items.append(
                    item.plot(t, driver, pen=pen(2, 1.0, True), name="CH2 driver (fixed scale)")
                )
            item.setTitle(None)
        else:
            item.setTitle("no photodiode trace (CH3) in this file")
        self.info.setText(self._info_text(k))
        self.sync_player()

    # ------------------------------------------------------------------ texts
    def _info_text(self, k: int) -> str:
        s = self.shown
        assert s is not None
        parts = [sweep_label(s.mf, k, with_file=False)]
        parts += [f"{v.label} {v.text(k)}" for v in s.params if v.name]
        if np.isfinite(s.lines.level_dbm[k]):
            parts.append(
                f"peak {s.lines.level_dbm[k]:.2f} dBm at {s.lines.nm[k]:.4f} nm, "
                f"{s.lines.above_db[k]:.1f} dB above the background"
            )
        text = " · ".join(parts)
        if self.pinned:
            text += " · kept (click again to release)"
        return text

    def _header_text(self, s: _Shown) -> str:
        mf = s.mf
        date = mf.meta.started.strftime("%Y-%m-%d %H:%M") if mf.meta.started else "–"
        names = {v.name for v in s.params}
        items = [f"<b>{mf.name}</b> ({date})", f"{mf.n_sweeps} sweeps"]
        if is_parameter_scan(mf):
            items.insert(1, SCAN_TYPES[self.kind_of(mf)])
        for group, key, label, unit in (
            ("manual", "supply_voltage", "voltage", "V"),
            ("generator", "frequency", "frequency", "Hz"),
            ("generator", "pulse_width", "pulse width", "ns"),
            ("osa", "span", "span", "nm"),
            ("osa", "resolution", "RBW", "nm"),
            ("setup", "fiber_length", "fiber", "m"),
        ):
            value = setting(mf, 0, group, key, unit)
            if f"{group}.{key}" not in names and isinstance(value, int | float):
                items.append(f"{label} {value:.7g} {unit}")
        ranges = []
        for v in s.params:
            ok = v.values[np.isfinite(v.values)]
            if v.name and ok.size:
                ranges.append(f"{v.label} {ok.min():.6g} … {ok.max():.6g} {v.unit}".strip())
        if ranges:
            items.append("varied: " + ", ".join(ranges))
        return " · ".join(items) + "<br>" + summary(self.parameter(), s.lines)

    # ------------------------------------------------------------------ interaction
    def scan_sweeps(self) -> tuple[MeasurementFile | None, list[int]]:
        """Measurement shown and its sweeps in the order of the varied setting."""
        s = self.shown
        if s is None:
            return None, []
        x = self.parameter().positions()
        return s.mf, [
            int(i) for i in np.argsort(np.where(np.isfinite(x), x, np.inf), kind="stable")
        ]

    def _sweep_at(self, plot: Any, pos: Any) -> int | None:
        if self.shown is None or not plot.getPlotItem().vb.sceneBoundingRect().contains(pos):
            return None
        return nearest(self.parameter().positions(), plot.getPlotItem().vb.mapSceneToView(pos).x())

    def _hover(self, plot: Any, pos: Any) -> None:
        k = None if self.pinned else self._sweep_at(plot, pos)
        if k is not None:
            self.select_sweep(k)

    def _clicked(self, plot: Any, ev: Any) -> None:
        self.player.stop()
        k = self._sweep_at(plot, ev.scenePos())
        if k is None or ev.button() != Qt.MouseButton.LeftButton:
            return
        self.pinned = not (self.pinned and k == self.current)
        self.current = k
        self._draw_sweep()

    def select_sweep(self, k: int) -> None:
        """Show sweep ``k`` in the spectra, the photodiode tile and the info line."""
        if self.shown is None or not 0 <= k < self.shown.mf.n_sweeps or k == self.current:
            return
        self.current = k
        self._draw_sweep()

    # ------------------------------------------------------------------ map
    def map_rows(self) -> list[_Row]:
        """Rows of the overview map (group headings have no cells).

        One row per parameter scan, grouped by the kind of scan, then the single spectra
        with one row per day.
        """
        files = sorted(self._files, key=_date_key)
        groups: dict[str, list[tuple[MeasurementFile, Varied]]] = {}
        days: dict[str, _Row] = {}
        for mf in files:
            if is_parameter_scan(mf):
                v = varied(mf)[0]
                kind = self.kind_of(mf)
                heading = v.kind if kind == "other" else SCAN_TYPES[kind]
                groups.setdefault(heading, []).append((mf, v))
                continue
            day = mf.meta.started.strftime("%Y-%m-%d") if mf.meta.started else "no date"
            row = days.setdefault(day, _Row(day, []))
            row.cells += [(mf, i) for i in range(mf.n_sweeps)]
        rows: list[_Row] = []
        for kind in sorted(groups):
            rows.append(_Row(kind, []))
            for mf, v in groups[kind]:
                order = np.argsort(np.where(np.isfinite(v.values), v.values, np.inf), kind="stable")
                rows.append(_Row(mf.name, [(mf, int(i)) for i in order]))
        if days:
            rows += [_Row("Single spectra", []), *days.values()]
        return rows

    def _draw_map(self) -> None:
        self._rows = self.map_rows()
        levels = [e[1].level_dbm for e in self._levels.values()]
        lo, hi = color_limits(np.concatenate(levels) if levels else [], 5.0)
        table = color_map("Viridis (blue-yellow)").getLookupTable(0.0, 1.0, 256)
        rows: list[tuple[str, list[tuple[Any, bool]]]] = []
        mark = None
        for r, row in enumerate(self._rows):
            cells: list[tuple[Any, bool]] = []
            for c, (mf, i) in enumerate(row.cells):
                entry = self._levels.get(id(mf))
                level = entry[1].level_dbm[i] if entry is not None else np.nan
                line = bool(entry[1].line[i]) if entry is not None else False
                color = (
                    table[int(np.clip((level - lo) / (hi - lo) * 255, 0, 255))]
                    if np.isfinite(level)
                    else (90, 90, 90)
                )
                cells.append((color, line))
                if self.shown is not None and mf is self.shown.mf and mark is None:
                    mark = (r, c)
            rows.append((row.text, cells))
        self.p_map.draw(rows, None if mark is None else mark[0])

    def _cell(self, row: int, col: int) -> tuple[MeasurementFile, int] | None:
        if 0 <= row < len(self._rows) and 0 <= col < len(self._rows[row].cells):
            return self._rows[row].cells[col]
        return None

    def _map_hover(self, row: int, col: int) -> str:
        cell = self._cell(row, col)
        if cell is None:
            return ""
        mf, i = cell
        entry = self._levels.get(id(mf))
        v = varied(mf)[0]
        text = f"{sweep_label(mf, i)}\n{v.label}: {v.text(i)}"
        if entry is not None and np.isfinite(entry[1].level_dbm[i]):
            text += f"\n{entry[1].level_dbm[i]:.2f} dBm at {entry[1].nm[i]:.3f} nm"
        return text

    def _map_clicked(self, row: int, col: int) -> None:
        cells = self._rows[row].cells if 0 <= row < len(self._rows) else []
        if not cells:
            return
        self.open_sweep(*cells[max(0, min(col, len(cells) - 1))])

    def _map_menu(self, row: int, _col: int, pos: QPoint) -> None:
        """Change the kind of the measurement in a row."""
        cells = self._rows[row].cells if 0 <= row < len(self._rows) else []
        if not cells or not is_parameter_scan(cells[0][0]):
            return
        mf = cells[0][0]
        menu = QMenu(self)
        now, detected = self.kind_of(mf), scan_type(varied(mf))
        for key, name in SCAN_TYPES.items():
            action = menu.addAction(name + (" (detected)" if key == detected else ""))
            action.setCheckable(True)
            action.setChecked(key == now)
            action.triggered.connect(lambda _on=False, k=key: self.set_kind(mf, k))
        menu.popup(pos)

    def open_sweep(self, mf: MeasurementFile, i: int) -> None:
        """Show a measurement and keep one of its sweeps."""
        k = next((k for k, o in enumerate(self._files) if o is mf), None)
        if k is None:
            return
        self.file.blockSignals(True)
        self.file.setCurrentIndex(k)
        self.file.blockSignals(False)
        self._show_file(mf, i)
        self._draw_map()

    # ------------------------------------------------------------------ export
    def plot_widgets(self) -> list[Any]:
        """The plots that are switched on."""
        if self.shown is None:
            return []
        return [w for k, w in self.plots.items() if self.shows(k)]

    def table(self) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        """One row per sweep: varied settings, line, width, power and photodiode maximum."""
        s = self.shown
        if s is None:
            return [], {}
        rows = []
        for i in range(s.mf.n_sweeps):
            row: dict[str, Any] = {"file": s.mf.name, "sweep": i + 1}
            for v in s.params:
                if v.name:
                    row[v.axis] = float(v.values[i])
            row["highest level [dBm]"] = float(s.lines.level_dbm[i])
            row["at [nm]"] = float(s.lines.nm[i])
            row["above background [dB]"] = float(s.lines.above_db[i])
            ev = evaluate(s.mf, i, self.ctx.params)
            for key in TABLE_KEYS:
                q = QUANTITIES[key]
                row[column_name(q)] = q.get(ev)
            if s.pulses is not None and np.isfinite(s.pulses.pd[i]).any():
                row["photodiode maximum [V]"] = float(np.nanmax(s.pulses.pd[i]))
            for b in s.bands:
                row[f"{b.nominal_nm:g} λ [nm]"] = float(b.nm[i])
                row[f"{b.nominal_nm:g} level [dBm]"] = float(b.dbm[i])
            rows.append(row)
        extra: dict[str, Any] = {
            "varied": ", ".join(v.label for v in s.params if v.name) or "nothing",
            "line threshold above the background [dB]": LINE_DB,
            "band half width [nm]": DtSettings().band_half_nm,
        }
        if is_parameter_scan(s.mf):
            extra["kind of scan"] = SCAN_TYPES[self.kind_of(s.mf)]
        if self._fit is not None:
            unit = self.parameter().unit
            extra |= {
                f"threshold [{unit}]": self._fit.threshold,
                f"threshold error [{unit}]": self._fit.threshold_err,
                f"slope [nW/{unit}]": self._fit.slope,
                "threshold fit: background [nW]": self._background,
                "threshold fit: R²": self._fit.r_squared,
                "threshold fit: points": self._fit.n_points,
                "threshold fit: power": "total" if self.total.isChecked() else "highest level",
            }
        return rows, extra


def _date_key(mf: MeasurementFile) -> tuple[bool, str, str]:
    d = mf.meta.started
    return (d is None, d.isoformat() if d is not None else "", mf.name)


def _ends(region: Any) -> tuple[float, float]:
    a, b = region.getRegion()
    return float(min(a, b)), float(max(a, b))
