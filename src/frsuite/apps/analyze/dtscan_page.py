"""FreqScan view: one frequency scan of a pulsed FBG laser over the time offset per round trip.

Six plots, each can be switched on and off; the four scan plots share the x axis Δt:

1. spectrum heatmap (Δt × wavelength, level in dBm),
2. peak wavelength per grating band (or Δλ to the strongest sweep of the band),
3. peak level per grating band with the lasing threshold,
4. photodiode heatmap (Δt × time in the pulse; or deviation from the median pulse),
5. spectrum of the chosen sweep,
6. photodiode and driver of the chosen sweep.

Moving the mouse over plots 1-4 chooses the nearest sweep. An optional lasing window map shows
all frequency scans of the selection; a click on a row opens that scan. Only for looking at
the data: nothing is rated. Calculations in :mod:`frsuite.analysis.freqscan_dt`.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QRectF, Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from frsuite.analysis.freqscan_dt import (
    BAND_COLORS,
    EMPTY_LIMIT_DBM,
    PRESETS,
    DtScan,
    DtSettings,
    LasingWindow,
    PulseMap,
    analyze_dt_scan,
    color_limits,
    lasing_windows,
    load_preset,
    marker_lines,
    parse_markers,
    path_length_m,
    pulse_map,
    read_frequency_table,
    save_preset,
)
from frsuite.apps.analyze.base import AnalysisContext, AnalysisPage, selected_files
from frsuite.apps.analyze.compute import setting, sweep_frequency_hz
from frsuite.core.model import MeasurementMode
from frsuite.core.settings import config_dir
from frsuite.gui_common.plots import SERIES_COLORS, make_plot, pen
from frsuite.gui_common.tooltips import set_tip
from frsuite.io import MeasurementFile, legacy_mode

log = logging.getLogger(__name__)

__all__ = ["DtScanPage", "SetupBox", "band_color", "column_grid", "parse_numbers"]

PRESET_LABELS = {
    "generic": "Generic (automatic)",
    "own": "My setup",
    "custom": "Custom",
}
HARMONIC_FROM = {
    "bases": "Base frequencies",
    "length": "Fiber length",
    "manual": "Manual N",
}


def own_preset_path() -> Path:
    """File with the user's own setup parameters (*My setup*)."""
    return config_dir() / "freqscan_setup.json"


def own_preset() -> DtSettings | None:
    """The stored *My setup*; ``None`` if there is none or it cannot be read (logged)."""
    path = own_preset_path()
    if not path.exists():
        return None
    try:
        return load_preset(path)
    except (OSError, ValueError) as exc:
        log.warning("Setup parameters cannot be read: %s", exc)
        return None


def start_preset() -> str:
    """Preset at the start: *My setup* in legacy mode if stored, else *Generic*."""
    return "own" if legacy_mode() and own_preset() is not None else "generic"


def _dspin(lo: float, hi: float, decimals: int, suffix: str, step: float = 1.0) -> QDoubleSpinBox:
    s = QDoubleSpinBox()
    s.setRange(lo, hi)
    s.setDecimals(decimals)
    s.setSuffix(suffix)
    s.setSingleStep(step)
    s.setKeyboardTracking(False)
    return s


class SetupBox(QGroupBox):
    """Setup parameters of the FreqScan view with presets (generic / my setup / custom)."""

    def __init__(self, on_change: Any, preset: str = "generic") -> None:
        """Create the box; ``on_change()`` is called after every change.

        *My setup* is stored in :func:`own_preset_path`, never in the program.
        """
        super().__init__("Setup parameters")
        self.on_change = on_change
        self._loading = False
        self.preset = QComboBox()
        for key, label in PRESET_LABELS.items():
            self.preset.addItem(label, key)
        self.bands = QLineEdit()
        self.bands.setPlaceholderText("empty = find gratings automatically")
        self.half = _dspin(0.01, 20, 3, " nm", 0.1)
        self.margin = _dspin(0.5, 60, 1, " dB")
        self.percentile = _dspin(0, 100, 0, " %", 5)
        self.harm_from = QComboBox()
        for key, label in HARMONIC_FROM.items():
            self.harm_from.addItem(label, key)
        self.bases = QLineEdit()
        self.bases.setPlaceholderText("e.g. 2000; 4000")
        self.n = QSpinBox()
        self.n.setRange(1, 100000)
        self.length = _dspin(0, 1e6, 1, " m", 100)
        self.length.setSpecialValueText("from file")
        self.markers = QLineEdit()
        self.markers.setPlaceholderText("e.g. reflector = ±3 m; event = 30 ns (empty = none)")
        self.n_g = _dspin(1.0, 3.0, 4, "", 0.001)
        for w, key in (
            (self.preset, "fsdt.preset"),
            (self.bands, "fsdt.bands"),
            (self.half, "fsdt.half"),
            (self.margin, "fsdt.margin"),
            (self.percentile, "fsdt.percentile"),
            (self.harm_from, "fsdt.harm_from"),
            (self.bases, "fsdt.bases"),
            (self.n, "fsdt.n"),
            (self.length, "fsdt.length"),
            (self.markers, "fsdt.markers"),
            (self.n_g, "fsdt.n_g"),
        ):
            set_tip(w, key)
        g = QGridLayout(self)
        rows = (
            (("Preset:", self.preset), ("Bands [nm]:", self.bands), ("Band ±:", self.half)),
            (
                ("Lasing above ref +", self.margin),
                ("ref = percentile", self.percentile),
                ("Group index n_g:", self.n_g),
            ),
            (
                ("Harmonic from:", self.harm_from),
                ("Base frequencies [Hz]:", self.bases),
                ("N:", self.n),
            ),
            (("Fiber length:", self.length), ("Markers (points of interest):", self.markers)),
        )
        for r_, row in enumerate(rows):
            for c, (label, field_w) in enumerate(row):
                g.addWidget(QLabel(label), r_, 2 * c)
                g.addWidget(field_w, r_, 2 * c + 1)
        self.marker_error = QLabel("")
        self.marker_error.setStyleSheet("color: #c00000")
        self.save_btn = QPushButton("Save as my setup")
        set_tip(self.save_btn, "fsdt.save_own")
        self.save_btn.clicked.connect(self.save_own)
        g.addWidget(self.save_btn, len(rows), 1)
        g.addWidget(self.marker_error, len(rows), 3, 1, 3)
        g.setColumnStretch(3, 1)
        self.load(preset)
        self.preset.currentIndexChanged.connect(self._preset_changed)
        for w in (self.bands, self.bases, self.markers):
            w.editingFinished.connect(self._edited)
        for sp in (self.half, self.margin, self.percentile, self.length, self.n_g):
            sp.valueChanged.connect(self._edited)
        self.n.valueChanged.connect(self._edited)
        self.harm_from.currentIndexChanged.connect(self._edited)

    def load(self, preset: str) -> None:
        """Fill the fields from a preset."""
        cfg = own_preset() if preset == "own" else PRESETS.get(preset)
        if preset == "own" and cfg is None:
            preset = "custom"  # nothing stored yet: keep the values
        self._loading = True
        self.preset.setCurrentIndex(max(0, self.preset.findData(preset)))
        if cfg is not None:
            self.bands.setText("; ".join(f"{b:g}" for b in cfg.bands_nm))
            self.half.setValue(cfg.band_half_nm)
            self.margin.setValue(cfg.lasing_margin_db)
            self.percentile.setValue(cfg.lasing_percentile)
            self.harm_from.setCurrentIndex(self.harm_from.findData(cfg.harmonic_from))
            self.bases.setText("; ".join(f"{v:g}" for v in cfg.bases_hz.values()))
            self.n.setValue(cfg.harmonic)
            self.length.setValue(cfg.fiber_length_m or 0.0)
            self.markers.setText(cfg.markers)
            self.n_g.setValue(cfg.group_index)
        self._enable()
        self._loading = False

    def save_own(self) -> None:
        """Store the current values as *My setup* (offered from now on, default in legacy mode)."""
        try:
            parse_markers(self.markers.text())
            save_preset(own_preset_path(), self.settings())
        except (OSError, ValueError) as exc:
            self.marker_error.setText(f"Not saved: {exc}")
            return
        self._loading = True
        self.preset.setCurrentIndex(self.preset.findData("own"))
        self._loading = False

    def _enable(self) -> None:
        h = self.harm_from.currentData()
        self.bases.setEnabled(h == "bases")
        self.n.setEnabled(h == "manual")
        self.length.setEnabled(h == "length")
        try:
            parse_markers(self.markers.text())
            self.marker_error.setText("")
        except ValueError as exc:
            self.marker_error.setText(str(exc))

    def _preset_changed(self, _i: int) -> None:
        if self._loading:
            return
        key = str(self.preset.currentData())
        if key != "custom":
            self.load(key)
            self.on_change()

    def _edited(self, *_: Any) -> None:
        if self._loading:
            return
        self._enable()
        self._loading = True
        self.preset.setCurrentIndex(self.preset.findData("custom"))
        self._loading = False
        self.on_change()

    def settings(self) -> DtSettings:
        """Current parameters."""
        bases = parse_numbers(self.bases.text())
        return DtSettings(
            bands_nm=tuple(parse_numbers(self.bands.text())),
            band_half_nm=self.half.value(),
            lasing_percentile=self.percentile.value(),
            lasing_margin_db=self.margin.value(),
            harmonic_from=str(self.harm_from.currentData()),
            bases_hz={f"b = {b:g} Hz": b for b in bases},
            harmonic=self.n.value(),
            fiber_length_m=self.length.value() or None,
            group_index=self.n_g.value(),
            markers=self.markers.text(),
        )


GREY = "#a0a0a0"
PLOTS = (
    ("heat", "Spectrum heatmap"),
    ("wl", "Peak wavelength"),
    ("level", "Peak level"),
    ("pd", "Photodiode heatmap"),
    ("spec", "Sweep spectrum"),
    ("trace", "Sweep photodiode"),
)
HINT = (
    "Steps of the peak wavelength by one point spacing are at the resolution limit; two lines "
    "can only be separated about one RBW apart."
)


def band_color(nominal_nm: float, index: int = 0) -> str:
    """Colour of a grating band (5-nm grid: 1530 violet … 1565 dark red; else series colours)."""
    key = float(round(nominal_nm))
    if abs(nominal_nm - key) < 1e-6 and key in BAND_COLORS:
        return BAND_COLORS[key]
    return SERIES_COLORS[index % len(SERIES_COLORS)]


def parse_numbers(text: str) -> list[float]:
    """``"1545; 1550,5 1555"`` → [1545.0, 1550.5, 1555.0] (comma as decimal allowed)."""
    out: list[float] = []
    for part in text.replace(";", " ").replace(", ", " ").split():
        try:
            out.append(float(part.replace(",", ".")))
        except ValueError:
            continue
    return out


def column_grid(x: np.ndarray) -> tuple[np.ndarray, float, float]:
    """Map values ``x`` (one per column) onto a regular grid for an image.

    Returns:
        Index into ``x`` for every grid column (nearest value), grid start and step.
    """
    xs = np.asarray(x, dtype=float)
    order = np.argsort(xs)
    xo = xs[order]
    if xo.size == 1:
        return order, float(xo[0]) - 0.5, 1.0
    d = np.diff(xo)
    d = d[d > 0]
    step = float(np.median(d)) if d.size else 1.0
    n = min(4000, round((xo[-1] - xo[0]) / step) + 1)
    step = (xo[-1] - xo[0]) / max(1, n - 1)
    grid = xo[0] + step * np.arange(n)
    pos = np.clip(np.searchsorted(xo, grid), 1, xo.size - 1)
    left = xo[pos - 1]
    right = xo[pos]
    nearest = np.where(grid - left <= right - grid, pos - 1, pos)
    return order[nearest], float(xo[0] - step / 2), float(step)


def _diverging() -> Any:
    return pg.ColorMap([0.0, 0.5, 1.0], [(33, 102, 172), (247, 247, 247), (178, 24, 43)])


#: Colour maps offered for the heat maps: label -> pyqtgraph name or colour stops.
COLOR_MAPS: dict[str, Any] = {
    "Viridis (blue-yellow)": "viridis",
    "Inferno (black-yellow)": "inferno",
    "Plasma (blue-yellow)": "plasma",
    "Magma (black-white)": "magma",
    "Cividis (colour-blind safe)": "cividis",
    "Turbo (rainbow)": "turbo",
    "Grey": [(0, 0, 0), (255, 255, 255)],
    "White-red": [(255, 255, 255), (252, 146, 114), (165, 15, 21)],
    "Blue-white-red": [(33, 102, 172), (247, 247, 247), (178, 24, 43)],
}


def color_map(label: str) -> Any:
    """Return the pyqtgraph colour map for a label of COLOR_MAPS (viridis if unknown)."""
    spec = COLOR_MAPS.get(label, "viridis")
    if isinstance(spec, str):
        return pg.colormap.get(spec)
    return pg.ColorMap(np.linspace(0.0, 1.0, len(spec)), spec)


def driver_on_pd_scale(driver: np.ndarray, pd: np.ndarray, k: int) -> np.ndarray | None:
    """Driver trace of sweep k mapped onto the photodiode axis with one fixed scale.

    The scale comes from the ranges over all sweeps, not from sweep k alone, so a
    constant driver pulse keeps its height while the photodiode pulse changes.
    """
    drv = driver[k]
    if not (np.isfinite(drv).any() and np.isfinite(driver).any() and np.isfinite(pd).any()):
        return None
    d_lo, d_hi = float(np.nanmin(driver)), float(np.nanmax(driver))
    p_lo, p_hi = float(np.nanmin(pd)), float(np.nanmax(pd))
    if d_hi <= d_lo:
        return None
    return np.asarray((drv - d_lo) / (d_hi - d_lo) * (p_hi - p_lo) + p_lo)


class _MapPlot(pg.PlotWidget):  # type: ignore[misc]
    """Lasing window map; a click on a row emits the row index."""

    def __init__(self, on_click: Any) -> None:
        super().__init__()
        self.on_click = on_click

    def mousePressEvent(self, ev: Any) -> None:  # noqa: N802 - Qt API
        if ev.button() == Qt.MouseButton.LeftButton:
            pt = self.getPlotItem().vb.mapSceneToView(self.mapToScene(ev.position().toPoint()))
            self.on_click(round(pt.y()))
        super().mousePressEvent(ev)


class DtScanPage(AnalysisPage):
    """FreqScan view (time offset per round trip)."""

    title = "FreqScan view"
    explain_method = (
        "grating bands G ± half width (given or found automatically), argmax per sweep; lasing: "
        "peak ≥ ref + margin with ref = percentile of the band peak; f_ref = strongest lasing "
        "sweep of the reference band; N = round(f_ref/b) with b from the base frequencies "
        "(smaller remainder), the fiber length (b = c/(k·n_g·L)) or N manual; values below"
    )
    explain_formula = "f0 = f_ref / N;  Δt = (f − f_ref) / (f_ref · f0);  ΔL = Δt · c / (2 · n_g)"
    explain_doc = "freqscan"

    def __init__(self, ctx: AnalysisContext, parent: QWidget | None = None) -> None:
        """Create the page."""
        super().__init__(ctx, parent)
        self.file = QComboBox()
        self.file.setMinimumContentsLength(28)
        self.ref_band = QComboBox()
        self.axis = QComboBox()
        self.axis.addItems(["Δt [ns]", "ΔL [m]"])
        table_btn = QPushButton("Frequency table ...")
        set_tip(self.file, "fsdt.file")
        set_tip(self.ref_band, "fsdt.ref_band")
        set_tip(self.axis, "fsdt.axis")
        set_tip(table_btn, "fsdt.table")
        table_btn.setVisible(legacy_mode())  # only old files lack the frequency per sweep
        bar1 = QHBoxLayout()
        bar1.addWidget(QLabel("Scan:"))
        bar1.addWidget(self.file, 1)
        bar1.addWidget(QLabel("Reference band:"))
        bar1.addWidget(self.ref_band)
        bar1.addWidget(QLabel("x axis:"))
        bar1.addWidget(self.axis)
        bar1.addWidget(table_btn)

        self.toggles: dict[str, QCheckBox] = {}
        bar2 = QHBoxLayout()
        bar2.addWidget(QLabel("Show:"))
        for key, label in PLOTS:
            cb = QCheckBox(label)
            cb.setChecked(True)
            set_tip(cb, "fsdt.show")
            self.toggles[key] = cb
            bar2.addWidget(cb)
        self.show_map = QCheckBox("Lasing window map")
        set_tip(self.show_map, "fsdt.map")
        bar2.addWidget(self.show_map)
        bar2.addStretch(1)
        self.delta = QCheckBox("Δλ to strongest sweep")
        self.deviation = QCheckBox("Deviation from median pulse")
        self.grey = QCheckBox("Strongest sweep in grey")
        self.grey.setChecked(True)
        self.setup_toggle = QCheckBox("Setup parameters")
        set_tip(self.setup_toggle, "fsdt.setup")
        self.setup = SetupBox(self._setup_changed, start_preset())
        self.setup.setVisible(False)
        self.setup_toggle.toggled.connect(self.setup.setVisible)
        set_tip(self.delta, "fsdt.delta")
        set_tip(self.deviation, "fsdt.deviation")
        set_tip(self.grey, "fsdt.grey")
        self.heat_cmap = QComboBox()
        self.heat_cmap.addItems(list(COLOR_MAPS))
        self.pd_cmap = QComboBox()
        self.pd_cmap.addItems(list(COLOR_MAPS))
        self.pd_cmap.setCurrentText("Inferno (black-yellow)")
        set_tip(self.heat_cmap, "fsdt.heat_cmap")
        set_tip(self.pd_cmap, "fsdt.pd_cmap")
        bar3 = QHBoxLayout()
        for w in (self.delta, self.deviation, self.grey, self.setup_toggle):
            bar3.addWidget(w)
        bar3.addStretch(1)
        bar3.addWidget(QLabel("Colours spectrum:"))
        bar3.addWidget(self.heat_cmap)
        bar3.addWidget(QLabel("pulses:"))
        bar3.addWidget(self.pd_cmap)

        self.header = QLabel("")
        self.header.setWordWrap(True)
        self.header.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.info = QLabel("")
        self.info.setWordWrap(True)
        self.info.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)

        # plots
        self.p_heat = make_plot("", "Wavelength [nm]")
        self.p_wl = make_plot("", "Peak wavelength [nm]")
        self.p_level = make_plot("", "Peak level [dBm]")
        self.p_pd = make_plot("Δt [ns]", "Time in pulse [ns]")
        self.p_spec = make_plot("Wavelength [nm]", "Level [dBm]")
        self.p_trace = make_plot("Time in pulse [ns]", "Photodiode CH3 [V]")
        self.p_trace.addLegend(offset=(-10, 10))
        self.scan_plots = [self.p_heat, self.p_wl, self.p_level, self.p_pd]
        for p in self.scan_plots[1:]:
            p.setXLink(self.p_heat)
        self.heat_img = pg.ImageItem()
        self.pd_img = pg.ImageItem()
        self.widgets = {
            "heat": self.p_heat,
            "wl": self.p_wl,
            "level": self.p_level,
            "pd": self.p_pd,
            "spec": self.p_spec,
            "trace": self.p_trace,
        }
        self.cursors: list[pg.InfiniteLine] = []
        left = QSplitter(Qt.Orientation.Vertical)
        for p in self.scan_plots:
            left.addWidget(p)
        right = QSplitter(Qt.Orientation.Vertical)
        right.addWidget(self.p_spec)
        right.addWidget(self.p_trace)
        main = QSplitter(Qt.Orientation.Horizontal)
        main.addWidget(left)
        main.addWidget(right)
        main.setSizes([700, 400])

        self.map_sort = QComboBox()
        self.map_sort.addItems(["Date", "Pulse width"])
        set_tip(self.map_sort, "fsdt.map_sort")
        self.map_plot = _MapPlot(self._map_clicked)
        self.map_plot.setBackground(self.p_heat.backgroundBrush())
        self.map_plot.getPlotItem().setLabel("bottom", "Δt relative to the main window [ns]")
        self.map_plot.getPlotItem().showGrid(x=True, alpha=0.25)
        self.map_box = QWidget()
        ml = QVBoxLayout(self.map_box)
        ml.setContentsMargins(0, 0, 0, 0)
        mb = QHBoxLayout()
        mb.addWidget(QLabel("Lasing windows of all frequency scans · click a row to open it"))
        mb.addStretch(1)
        mb.addWidget(QLabel("Sort by:"))
        mb.addWidget(self.map_sort)
        ml.addLayout(mb)
        ml.addWidget(self.map_plot, 1)
        self.map_box.setVisible(False)
        outer = QSplitter(Qt.Orientation.Vertical)
        outer.addWidget(self.map_box)
        outer.addWidget(main)
        outer.setSizes([220, 700])

        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.addLayout(bar1)
        lay.addLayout(bar2)
        lay.addLayout(bar3)
        lay.addWidget(self.setup)
        lay.addWidget(self.header)
        lay.addWidget(outer, 1)
        lay.addWidget(self.info)

        self.mf: MeasurementFile | None = None
        self.scan: DtScan | None = None
        self.pulses: PulseMap | None = None
        self.current: int | None = None
        self._files: list[MeasurementFile] = []
        self._tables: dict[str, list[float | None]] = {}
        self._map_cache: dict[int, tuple[DtScan, list[LasingWindow], Any]] = {}
        self._map_rows: list[MeasurementFile] = []

        self.file.currentIndexChanged.connect(self._file_changed)
        self.ref_band.currentIndexChanged.connect(lambda _i: self._recompute(keep_ref=True))
        self.axis.currentIndexChanged.connect(lambda _i: self._draw())
        table_btn.clicked.connect(self.load_frequency_table)
        for key, cb in self.toggles.items():
            cb.toggled.connect(lambda on, k=key: self.widgets[k].setVisible(on))
        self.show_map.toggled.connect(self._toggle_map)
        self.map_sort.currentIndexChanged.connect(lambda _i: self._draw_map())
        self.delta.toggled.connect(lambda _on: self._draw())
        self.deviation.toggled.connect(lambda _on: self._draw())
        self.grey.toggled.connect(lambda _on: self._draw_sweep())
        self.heat_cmap.currentTextChanged.connect(
            lambda name: self.heat_img.setColorMap(color_map(name))
        )
        self.pd_cmap.currentTextChanged.connect(lambda _name: self._draw())
        for p in self.scan_plots:
            p.scene().sigMouseMoved.connect(lambda pos, w=p: self._hover(w, pos))

    # ------------------------------------------------------------------ data
    def _candidates(self) -> list[MeasurementFile]:
        files = selected_files(self.ctx.selection()) or self.ctx.files()
        return [
            mf
            for mf in files
            if mf.has("spectra")
            and (
                mf.meta.mode is MeasurementMode.FREQUENCY_SCAN
                or len({sweep_frequency_hz(mf, i) for i in range(min(mf.n_sweeps, 50))} - {None})
                > 1
            )
        ]

    def refresh(self) -> None:
        """Offer the frequency scans of the selection and show the chosen one."""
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
        self.mf = files[idx] if files else None
        self._recompute(keep_ref=self.mf is current)
        if self.show_map.isChecked():
            self._draw_map()

    def _file_changed(self, k: int) -> None:
        self.mf = self._files[k] if 0 <= k < len(self._files) else None
        self._recompute(keep_ref=False)

    def frequencies(self, mf: MeasurementFile) -> list[float | None]:
        """Frequency per sweep: from the metadata, else from a loaded table."""
        f = [sweep_frequency_hz(mf, i) for i in range(mf.n_sweeps)]
        if any(v is not None for v in f):
            return f
        return list(self._tables.get(str(mf.path), f))

    def load_frequency_table(self, path: str | Path | None = None) -> bool:
        """Frequencies in sweep order from a text/CSV file for the current scan."""
        if self.mf is None:
            return False
        if path is None:
            path, _ = QFileDialog.getOpenFileName(
                self, "Frequency table", "", "Text tables (*.txt *.csv *.dat);;All files (*)"
            )
            if not path:
                return False
        try:
            values = read_frequency_table(Path(path).read_text(encoding="utf-8", errors="replace"))
        except OSError as exc:
            self.info.setText(f"Frequency table cannot be read: {exc}")
            return False
        self._tables[str(self.mf.path)] = values
        self._map_cache.pop(id(self.mf), None)
        self._recompute(keep_ref=True)
        return True

    def _fiber_length(self, mf: MeasurementFile) -> float | None:
        v = setting(mf, 0, "setup", "fiber_length", "m")
        return float(v) if isinstance(v, int | float) and v > 0 else None

    def _setup_changed(self) -> None:
        self._map_cache.clear()
        self._recompute(keep_ref=True)
        if self.show_map.isChecked():
            self._draw_map()

    def _ref_choice(self) -> float | None:
        v = self.ref_band.currentData()
        return float(v) if isinstance(v, int | float) else None

    def _recompute(self, keep_ref: bool = True) -> None:
        mf = self.mf
        self.scan = self.pulses = None
        self.current = None
        if mf is not None and mf.spectra is not None:
            ref = self._ref_choice() if keep_ref else None
            sp = np.asarray(mf.spectra[:, :, :2], dtype=float)
            self.scan = analyze_dt_scan(
                sp, self.frequencies(mf), self.setup.settings(), ref, self._fiber_length(mf)
            )
            if mf.scope is not None:
                self.pulses = pulse_map(mf.scope, self.scan.valid)
            self.current = self.scan.strongest
        self._fill_ref_box()
        self._draw()

    def _fill_ref_box(self) -> None:
        s = self.scan
        keep = self._ref_choice()
        self.ref_band.blockSignals(True)
        self.ref_band.clear()
        self.ref_band.addItem("strongest", None)
        if s is not None:
            for b in s.bands:
                self.ref_band.addItem(f"{b.nominal_nm:g} nm", b.nominal_nm)
        k = self.ref_band.findData(keep) if keep is not None else 0
        self.ref_band.setCurrentIndex(max(0, k))
        self.ref_band.blockSignals(False)

    # ------------------------------------------------------------------ axes
    def _x(self, dt: np.ndarray) -> np.ndarray:
        s = self.scan
        if s is not None and s.x_is_dt and self.axis.currentIndex() == 1:
            return path_length_m(dt, self.setup.n_g.value())
        return np.asarray(dt, dtype=float)

    def _x_label(self) -> str:
        s = self.scan
        if s is None or not s.x_is_dt:
            return "Sweep number"
        return "ΔL [m]" if self.axis.currentIndex() == 1 else "Δt [ns]"

    # ------------------------------------------------------------------ drawing
    def _draw(self) -> None:
        for p in self.widgets.values():
            p.getPlotItem().clear()
        self.cursors = []
        s, mf = self.scan, self.mf
        if s is None or mf is None:
            self.header.setText("Select a frequency scan in the Data panel (or open one).")
            self.info.setText("")
            return
        x = self._x(s.x)
        label = self._x_label()
        for p in self.scan_plots:
            p.getPlotItem().setLabel("bottom", label)
        self._draw_heat(x)
        self._draw_bands(x)
        self._draw_pd(x)
        if s.x_is_dt:
            marks = [("", 0.0), *marker_lines(self.setup.settings())]
            for i, p in enumerate(self.scan_plots):
                for name, g in marks:
                    pos = float(self._x(np.array([g]))[0])
                    line = pg.InfiniteLine(
                        pos,
                        angle=90,
                        pen=pen("#7f7f7f", 1, dashed=True),
                        label=name if i == 0 and name else None,
                        labelOpts={"position": 0.85, "color": "#c0c0c0", "fill": (0, 0, 0, 120)},
                    )
                    p.getPlotItem().addItem(line)
        for p in self.scan_plots:
            c = pg.InfiniteLine(angle=90, pen=pen("#ff00ff", 1.2))
            c.setZValue(20)
            p.getPlotItem().addItem(c, ignoreBounds=True)
            self.cursors.append(c)
        self.header.setText(self._header_text())
        self._draw_sweep()

    def _draw_heat(self, x: np.ndarray) -> None:
        s, mf = self.scan, self.mf
        assert s is not None
        assert mf is not None
        assert mf.spectra is not None
        item = self.p_heat.getPlotItem()
        item.addItem(self.heat_img)
        self.heat_img.clear()
        rows = np.flatnonzero(s.valid & np.isfinite(x))
        if rows.size == 0:
            return
        sp = mf.spectra
        lam = sp[rows[0], :, 0]
        ok = np.isfinite(lam)
        lam = lam[ok]
        if lam.size < 2:
            return
        z = np.asarray(sp[rows][:, ok, 1], dtype=float)
        with np.errstate(invalid="ignore"):
            z = np.where(z > EMPTY_LIMIT_DBM, z, np.nan)  # placeholder points (-120 dBm)
        lo, hi = color_limits(z, 5.0)
        cols, x0, dx = column_grid(x[rows])
        img = np.nan_to_num(z[cols], nan=lo)
        self.heat_img.setImage(img, levels=(lo, hi))
        self.heat_img.setColorMap(color_map(self.heat_cmap.currentText()))
        self.heat_img.setRect(QRectF(x0, float(lam[0]), dx * len(cols), float(lam[-1] - lam[0])))

    def _draw_bands(self, x: np.ndarray) -> None:
        s = self.scan
        assert s is not None
        delta = self.delta.isChecked()
        wl = self.p_wl.getPlotItem()
        lv = self.p_level.getPlotItem()
        wl.setLabel("left", "Δλ to strongest sweep [pm]" if delta else "Peak wavelength [nm]")
        if lv.legend is None:
            lv.addLegend(offset=(-10, 10))
        order = np.argsort(x)
        for bi, b in enumerate(s.bands):
            col = band_color(b.nominal_nm, bi)
            name = f"{b.nominal_nm:g} nm"
            k = b.strongest
            if delta:
                if k is None:
                    continue
                m = b.lasing
                y = (b.peak_nm - b.peak_nm[k]) * 1e3
            else:
                m = np.isfinite(b.peak_nm)
                y = b.peak_nm
            above = np.clip(b.peak_dbm - b.threshold_dbm, 0, 30)
            las = m & b.lasing
            if las.any():
                wl.addItem(
                    pg.ScatterPlotItem(
                        x[las],
                        y[las],
                        size=5 + 0.25 * np.nan_to_num(above[las]),
                        brush=pg.mkBrush(col),
                        pen=None,
                    )
                )
            rest = m & ~b.lasing
            if rest.any() and not delta:
                c = pg.mkColor(col)
                c.setAlpha(70)
                wl.addItem(pg.ScatterPlotItem(x[rest], y[rest], size=3, brush=c, pen=None))
            lv.addItem(
                pg.PlotDataItem(
                    x[order], b.peak_dbm[order], pen=pen(col, 1.4), connect="finite", name=name
                )
            )
            lv.addItem(pg.InfiniteLine(b.threshold_dbm, angle=0, pen=pen(col, 1, dashed=True)))

    def _draw_pd(self, x: np.ndarray) -> None:
        s, pm = self.scan, self.pulses
        item = self.p_pd.getPlotItem()
        item.addItem(self.pd_img)
        self.pd_img.clear()
        if s is None or pm is None:
            item.setTitle("no photodiode trace (CH3) in this file")
            return
        item.setTitle(None)
        rows = np.flatnonzero(s.valid & np.isfinite(x) & np.isfinite(pm.pd).any(axis=1))
        if rows.size == 0:
            return
        dev = self.deviation.isChecked()
        z = (pm.deviation if dev else pm.pd)[rows]
        if dev:
            a = float(np.nanpercentile(np.abs(z), 99.5)) if np.isfinite(z).any() else 1.0
            lo, hi = -max(a, 1e-12), max(a, 1e-12)
            cmap = _diverging()
        else:
            lo, hi = color_limits(z, 0.5)
            cmap = color_map(self.pd_cmap.currentText())
        cols, x0, dx = column_grid(x[rows])
        img = np.nan_to_num(z[cols], nan=0.0 if dev else lo)
        self.pd_img.setImage(img, levels=(lo, hi))
        self.pd_img.setColorMap(cmap)
        t = pm.t_ns - pm.onset_ns
        step = float(t[1] - t[0]) if t.size > 1 else 1.0
        self.pd_img.setRect(QRectF(x0, float(t[0]) - step / 2, dx * len(cols), step * t.size))
        item.setLabel("left", "Time in pulse [ns]" + (" · CH3 − median" if dev else " · CH3"))

    def _draw_sweep(self) -> None:
        s, mf, k = self.scan, self.mf, self.current
        sp_item = self.p_spec.getPlotItem()
        tr_item = self.p_trace.getPlotItem()
        sp_item.clear()
        tr_item.clear()
        if tr_item.legend is not None:
            tr_item.legend.clear()
        if s is None or mf is None or k is None:
            return
        x = self._x(s.x)
        for c in self.cursors:
            c.setPos(float(x[k]))
        strongest = s.strongest
        if self.grey.isChecked() and strongest is not None and strongest != k:
            g = mf.sweep_spectrum(strongest)
            if g is not None:
                sp_item.plot(g[:, 0], g[:, 1], pen=pen(GREY, 1.0))
        cur = mf.sweep_spectrum(k)
        if cur is not None:
            sp_item.plot(cur[:, 0], cur[:, 1], pen=pen(0, 1.3))
        for bi, b in enumerate(s.bands):
            sp_item.addItem(
                pg.InfiniteLine(
                    b.nominal_nm, angle=90, pen=pen(band_color(b.nominal_nm, bi), 1, True)
                )
            )
        pm = self.pulses
        if pm is not None:
            t = pm.t_ns - pm.onset_ns
            if self.grey.isChecked() and strongest is not None and strongest != k:
                tr_item.plot(t, pm.pd[strongest], pen=pen(GREY, 1.0), name="strongest sweep")
            tr_item.plot(t, pm.pd[k], pen=pen(1, 1.4), name="CH3 photodiode")
            scaled = driver_on_pd_scale(pm.driver, pm.pd, k)
            if scaled is not None:
                tr_item.plot(
                    t, scaled, pen=pen(2, 1.0, dashed=True), name="CH2 driver (fixed scale)"
                )
        self.info.setText(self._info_text(k))

    # ------------------------------------------------------------------ texts
    def _info_text(self, k: int) -> str:
        s, mf = self.scan, self.mf
        assert s is not None
        assert mf is not None
        parts = [f"Sweep {k + 1}/{s.n}"]
        f = s.f_hz[k]
        if np.isfinite(f):
            parts.append(f"f = {f:.4f} Hz")
        if s.x_is_dt:
            dl = float(path_length_m(s.x[k], self.setup.n_g.value()))
            parts.append(f"Δt = {s.x[k]:+.2f} ns (ΔL = {dl:+.3f} m)")
        sp = mf.sweep_spectrum(k)
        if sp is not None and np.isfinite(sp[:, 1]).any():
            j = int(np.nanargmax(sp[:, 1]))
            parts.append(f"peak {sp[j, 1]:.2f} dBm at {sp[j, 0]:.4f} nm")
        bands = [
            f"{b.nominal_nm:g}: {b.peak_nm[k]:.4f} nm, {b.peak_dbm[k]:.2f} dBm"
            + (" (lasing)" if b.lasing[k] else "")
            for b in s.bands
            if np.isfinite(b.peak_nm[k])
        ]
        text = " · ".join(parts)
        if bands:
            text += "\n" + " | ".join(bands)
        if s.warnings:
            text += "\n" + "; ".join(s.warnings)
        return text

    def _header_text(self) -> str:
        s, mf = self.scan, self.mf
        assert s is not None
        assert mf is not None
        k = s.strongest if s.strongest is not None else 0
        date = mf.meta.started.strftime("%Y-%m-%d %H:%M") if mf.meta.started else "-"
        span = setting(mf, k, "osa", "span", "nm")
        rbw = setting(mf, k, "osa", "resolution", "nm")
        sp = mf.sweep_spectrum(k)
        npts = int(np.isfinite(sp[:, 0]).sum()) if sp is not None else 0
        params = self.ctx.params  # RBW and points: automatic or typed in
        if params.rbw_manual_nm is not None:
            rbw = params.rbw_manual_nm
        if params.points_manual is not None:
            npts = params.points_manual
        if isinstance(span, int | float) and npts > 1:
            spacing = f"{span / (npts - 1) * 1e3:.1f} pm"
        elif sp is not None and npts > 1:
            spacing = (
                f"{float(np.nanmax(sp[:, 0]) - np.nanmin(sp[:, 0])) / (npts - 1) * 1e3:.1f} pm"
            )
        else:
            spacing = "-"
        volt = setting(mf, k, "manual", "supply_voltage", "V")
        if volt is None:
            volt = setting(mf, k, "setup", "supply_voltage", "V")
        pw = setting(mf, k, "generator", "pulse_width", "ns")

        def num(v: Any, unit: str, fmt: str = "g") -> str:
            return f"{v:{fmt}} {unit}" if isinstance(v, int | float) else "-"

        items = [
            f"<b>{mf.name}</b> ({date})",
            f"N = {s.harmonic}" if s.harmonic else "N = -",
            f"f0 = {s.f0_hz:.4f} Hz ({s.line})" if s.f0_hz else "f0 = -",
            f"f_ref = {s.f_ref_hz:.4f} Hz, band {s.ref_band:g} nm"
            if s.f_ref_hz and s.ref_band
            else "",
            f"{s.n} sweeps ({int(s.valid.sum())} valid)",
            f"voltage {num(volt, 'V')}",
            f"pulse width {num(pw, 'ns')}",
            f"span {num(span, 'nm')}",
            f"RBW {num(rbw, 'nm')}" + (" (manual)" if params.rbw_manual_nm is not None else ""),
            f"point spacing {spacing}" + (" (manual)" if params.points_manual is not None else ""),
        ]
        setup = ", ".join(
            f"{key.replace('_', ' ')} {q.value:g} {q.unit}".strip()
            if isinstance(q.value, int | float)
            else f"{key.replace('_', ' ')} {q.value}"
            for key, q in mf.meta.setup.items()
            if q.ok
        )
        if setup:
            items.append(f"setup: {setup}")
        return " · ".join(i for i in items if i) + f"<br><i>{HINT}</i>"

    # ------------------------------------------------------------------ interaction
    def _hover(self, plot: Any, pos: Any) -> None:
        s = self.scan
        if s is None or not plot.isVisible() or not plot.sceneBoundingRect().contains(pos):
            return
        vx = plot.getPlotItem().vb.mapSceneToView(pos).x()
        x = self._x(s.x)
        idx = np.flatnonzero(s.valid & np.isfinite(x))
        if idx.size == 0:
            return
        k = int(idx[np.argmin(np.abs(x[idx] - vx))])
        self.select_sweep(k)

    def select_sweep(self, k: int) -> None:
        """Show sweep ``k`` in the cursor, plots 5 and 6 and the info line."""
        if self.scan is None or not 0 <= k < self.scan.n or k == self.current:
            return
        self.current = k
        self._draw_sweep()

    # ------------------------------------------------------------------ map
    def _toggle_map(self, on: bool) -> None:
        self.map_box.setVisible(on)
        if on:
            self._draw_map()

    def _map_entry(self, mf: MeasurementFile) -> tuple[DtScan, list[LasingWindow], Any] | None:
        key = id(mf)
        if key not in self._map_cache:
            if mf.spectra is None:
                return None
            scan = analyze_dt_scan(
                np.asarray(mf.spectra[:, :, :2]),
                self.frequencies(mf),
                self.setup.settings(),
                fiber_length_m=self._fiber_length(mf),
            )
            wins, rng = lasing_windows(scan)
            self._map_cache[key] = (scan, wins, rng)
        return self._map_cache[key]

    def _draw_map(self) -> None:
        item = self.map_plot.getPlotItem()
        item.clear()
        files = list(self._files)
        if self.map_sort.currentIndex() == 1:

            def pw(mf: MeasurementFile) -> float:
                v = setting(mf, 0, "generator", "pulse_width", "ns")
                return float(v) if isinstance(v, int | float) else float("inf")

            files.sort(key=pw)
        else:
            files.sort(key=lambda mf: (mf.meta.started is None, mf.meta.started or 0, mf.name))
        self._map_rows = files
        ticks = []
        for row, mf in enumerate(files):
            try:
                entry = self._map_entry(mf)
            except (OSError, ValueError) as exc:
                log.warning("Lasing window map: %s: %s", mf.name, exc)
                entry = None
            pwv = setting(mf, 0, "generator", "pulse_width", "ns")
            label = mf.name + (f" · {pwv:g} ns" if isinstance(pwv, int | float) else "")
            ticks.append((row, label))
            if entry is None:
                continue
            scan, wins, rng = entry
            if rng is not None:
                item.addItem(
                    pg.BarGraphItem(
                        x0=[rng[0]], x1=[rng[1]], y=[row], height=0.9, brush=pg.mkBrush(60, 60, 60)
                    )
                )
            nb = max(1, len(scan.bands))
            for w in wins:
                bi = next((i for i, b in enumerate(scan.bands) if b.nominal_nm == w.band_nm), 0)
                y = row - 0.4 + (bi + 0.5) * 0.8 / nb
                item.addItem(
                    pg.BarGraphItem(
                        x0=[w.start_ns],
                        x1=[max(w.stop_ns, w.start_ns + 0.1)],
                        y=[y],
                        height=0.8 / nb,
                        brush=pg.mkBrush(band_color(w.band_nm, bi)),
                        pen=pg.mkPen("w" if w.main else None),
                    )
                )
        item.getAxis("left").setTicks([ticks])
        item.setXRange(-45, 45, padding=0)
        item.setYRange(-0.6, max(0.6, len(files) - 0.4), padding=0)
        if self.mf in files:
            row = files.index(self.mf)
            item.addItem(
                pg.InfiniteLine(row, angle=0, pen=pen("#ff00ff", 1, dashed=True)), ignoreBounds=True
            )

    def _map_clicked(self, row: int) -> None:
        if 0 <= row < len(self._map_rows):
            mf = self._map_rows[row]
            if mf in self._files:
                self.file.setCurrentIndex(self._files.index(mf))
                self._draw_map()

    # ------------------------------------------------------------------ export
    def plot_widgets(self) -> list[Any]:
        """The plots that are switched on."""
        out = [w for k, w in self.widgets.items() if self.toggles[k].isChecked()]
        if self.show_map.isChecked():
            out.insert(0, self.map_plot)
        return out

    def table(self) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        """One row per sweep: frequency, Δt and per band λ, level and lasing."""
        s, mf = self.scan, self.mf
        if s is None or mf is None:
            return [], {}
        rows = []
        for k in range(s.n):
            row: dict[str, Any] = {
                "file": mf.name,
                "sweep": k + 1,
                "valid": bool(s.valid[k]),
                "f [Hz]": float(s.f_hz[k]),
            }
            if s.x_is_dt:
                row["Δt [ns]"] = float(s.x[k])
                row["ΔL [m]"] = float(path_length_m(s.x[k], self.setup.n_g.value()))
            for b in s.bands:
                g = f"{b.nominal_nm:g}"
                row[f"{g} λ [nm]"] = float(b.peak_nm[k])
                row[f"{g} level [dBm]"] = float(b.peak_dbm[k])
                row[f"{g} lasing"] = bool(b.lasing[k])
            rows.append(row)
        extra: dict[str, Any] = {
            "reference band [nm]": s.ref_band,
            "f_ref [Hz]": s.f_ref_hz,
            "harmonic N": s.harmonic,
            "f0 [Hz]": s.f0_hz,
            "line": s.line,
        }
        cfg = self.setup.settings()
        extra.update(
            {
                "preset": self.setup.preset.currentText(),
                "bands [nm]": "; ".join(f"{b.nominal_nm:g}" for b in s.bands),
                "band half width [nm]": cfg.band_half_nm,
                "lasing percentile [%]": cfg.lasing_percentile,
                "lasing margin [dB]": cfg.lasing_margin_db,
                "harmonic from": cfg.harmonic_from,
                "group index n_g": cfg.group_index,
                "markers": cfg.markers,
            }
        )
        for b in s.bands:
            extra[f"{b.nominal_nm:g} lasing threshold [dBm]"] = b.threshold_dbm
        return rows, extra
