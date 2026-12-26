"""FreqScan: one frequency scan of a pulsed FBG laser, sweep by sweep.

Left the lasing window map of all opened frequency scans (a click on a row opens the scan, a
click on a bar its strongest sweep). Right the tiles of the chosen scan; the first four share
the x axis Δt (time offset per round trip):

1. spectrum heatmap (Δt or fiber length × wavelength, level in dBm),
2. peak wavelength per grating band (or Δλ to the strongest sweep of the band),
3. peak level per grating band with the lasing threshold,
4. photodiode heatmap (Δt × time in the pulse; or deviation from the median pulse),
5. strongest peak of every sweep over the generator frequency,
6. spectrum of the chosen sweep (and the pinned ones),
7. photodiode and driver of the chosen sweep,
8. length map, crosstalk and table
   (:mod:`frsuite.apps.analyze.length_tiles`),
9. marked ranges (:mod:`frsuite.apps.analyze.scan_marks`).

Options that concern one plot stand above that plot. Ranges and settings are stored next to
the measurement (:mod:`frsuite.io.saved_analysis`).

Moving the mouse over a scan plot chooses the nearest sweep. Only for looking at the data:
nothing is rated. Calculations in :mod:`frsuite.analysis.freqscan_dt`.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path
from typing import Any

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QCursor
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
    QMenu,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from frsuite.analysis.freqscan_dt import (
    EMPTY_LIMIT_DBM,
    PRESETS,
    BandTrace,
    DtScan,
    DtSettings,
    LasingWindow,
    PulseMap,
    analyze_dt_scan,
    band_centres,
    color_limits,
    distance_between,
    free_markers,
    lasing_windows,
    load_preset,
    marker_lines,
    marker_rows,
    neighbour_steps,
    parse_markers,
    path_length_m,
    place_marker,
    pulse_map,
    read_frequency_table,
    remove_marker,
    rename_marker,
    save_preset,
    settings_from_dict,
    time_offset_ns,
)
from frsuite.apps.analyze import length_tiles
from frsuite.apps.analyze.base import AnalysisContext
from frsuite.apps.analyze.compute import (
    AnalysisParams,
    effective_rbw,
    setting,
    sweep_frequency_hz,
    sweep_label,
)
from frsuite.apps.analyze.length_tiles import LengthTiles
from frsuite.apps.analyze.mark_area import MarkArea
from frsuite.apps.analyze.panels import IdleWork, PanelPage
from frsuite.apps.analyze.scan_marks import Axis
from frsuite.apps.analyze.series import is_frequency_scan
from frsuite.apps.analyze.tiles import (
    COLOR_MAPS,
    SteadyLabel,
    band_color,
    band_line,
    color_map,
    column_grid,
    diverging_map,
    driver_on_pd_scale,
    plot_box,
    with_label,
)
from frsuite.core.settings import config_dir
from frsuite.gui_common.plot_help import add_plot_help
from frsuite.gui_common.plots import PeakImageItem, make_plot, pen
from frsuite.gui_common.tooltips import set_tip
from frsuite.io import MeasurementFile, legacy_mode

log = logging.getLogger(__name__)

__all__ = ["DtScanPage", "SetupBox", "parse_numbers"]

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


def layout_path() -> Path:
    """File with the arrangement of the tiles of the FreqScan view."""
    return config_dir() / "freqscan_tiles_3.json"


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
        self.fill(cfg, preset)

    def fill(self, cfg: DtSettings | None, preset: str = "custom") -> None:
        """Show parameters without calling ``on_change`` (``None`` = keep the values)."""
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

    def set_markers(self, text: str) -> None:
        """Other markers (placed with the mouse); the caller draws."""
        self._loading = True
        self.markers.setText(text)
        self.preset.setCurrentIndex(self.preset.findData("custom"))
        self._loading = False
        self._enable()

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
    ("peaks", "Strongest peak over frequency"),
    ("spec", "Sweep spectrum"),
    ("trace", "Sweep photodiode"),
    ("length", "Length map"),
    ("mark", "Mark area"),
)
TABLES = (("points", "Table"),)
MARK_SWEEPS = 3
"""A new range covers so many sweeps on both sides of the chosen one."""
HINT = (
    "Steps of the peak wavelength by one point spacing are at the resolution limit; two lines "
    "can only be separated about one RBW apart."
)


def parse_numbers(text: str) -> list[float]:
    """``"1545; 1550,5 1555"`` → [1545.0, 1550.5, 1555.0] (comma as decimal allowed)."""
    out: list[float] = []
    for part in text.replace(";", " ").replace(", ", " ").split():
        try:
            out.append(float(part.replace(",", ".")))
        except ValueError:
            continue
    return out


class _MapPlot(pg.PlotWidget):  # type: ignore[misc]
    """Lasing window map; a click emits the row index and the Δt under the mouse."""

    def __init__(self, on_click: Any) -> None:
        super().__init__()
        self.on_click = on_click

    def mousePressEvent(self, ev: Any) -> None:  # noqa: N802 - Qt API
        if ev.button() == Qt.MouseButton.LeftButton:
            pt = self.getPlotItem().vb.mapSceneToView(self.mapToScene(ev.position().toPoint()))
            self.on_click(round(pt.y()), pt.x(), pt.y())
        super().mousePressEvent(ev)


class DtScanPage(PanelPage):
    """Frequency scans over the time offset per round trip, the frequency and the length."""

    title = "FreqScan"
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
        self.axis.addItems(["Δt [ns]", "ΔL [m]", "f [Hz]"])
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

        self.delta = QCheckBox("Δλ to strongest sweep")
        self.deviation = QCheckBox("Deviation from median pulse")
        self.grey = QCheckBox("Strongest sweep in grey")
        self.grey.setChecked(True)
        self.setup_toggle = QCheckBox("Setup parameters")
        set_tip(self.setup_toggle, "fsdt.setup")
        self.setup = SetupBox(self._setup_changed, start_preset())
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
        self.lengths = LengthTiles(ctx, self.select_sweep, self._draw_sweep, lambda: self.pinned)
        self.show_markers = QCheckBox("Markers")
        set_tip(self.show_markers, "fsdt.show_markers")
        self.show_markers.toggled.connect(lambda _on: self._draw())
        for w in (self.setup, self.lengths):
            w.setVisible(False)
            self.setup_toggle.toggled.connect(w.setVisible)
        self.mark_btn = QPushButton("Mark area")
        self.mark_btn.clicked.connect(lambda _on=False: self.open_mark_area())
        set_tip(self.mark_btn, "fsdt.mark")
        self.save_btn = QToolButton()
        self.save_btn.setText("Save analysis")
        self.save_btn.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
        self.save_btn.clicked.connect(self.save_settings)
        save_menu = QMenu(self.save_btn)
        self.use_params = save_menu.addAction("Use the saved analysis parameters")
        self.use_params.triggered.connect(self._use_saved_parameters)
        self.forget_btn = save_menu.addAction("Remove the saved settings (ranges stay)")
        self.forget_btn.triggered.connect(self.remove_settings)
        self.save_btn.setMenu(save_menu)
        set_tip(self.save_btn, "fsdt.save")
        self.saved_label = QLabel("")
        set_tip(self.saved_label, "fsdt.saved")
        bar3 = QHBoxLayout()
        for option in (self.grey, self.show_markers, self.setup_toggle):
            bar3.addWidget(option)
        bar3.addStretch(1)
        for part in (self.saved_label, self.mark_btn, self.save_btn):
            bar3.addWidget(part)

        self.header = QLabel("")
        self.header.setWordWrap(True)
        self.header.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.info = SteadyLabel()

        # plots
        self.p_heat = make_plot("", "Wavelength [nm]")
        add_plot_help(self.p_heat, "Spectrum heatmap (FreqScan)")
        self.p_wl = make_plot("", "Peak wavelength [nm]")
        add_plot_help(self.p_wl, "Peak wavelength (FreqScan)")
        self.p_level = make_plot("", "Peak level [dBm]")
        add_plot_help(self.p_level, "Peak level (FreqScan)")
        self.p_pd = make_plot("Δt [ns]", "Time in pulse [ns]")
        add_plot_help(self.p_pd, "Photodiode heatmap (FreqScan)")
        self.p_spec = make_plot("Wavelength [nm]", "Level [dBm]")
        add_plot_help(self.p_spec, "Sweep spectrum (FreqScan)")
        self.p_spec.addLegend(offset=(-10, 10))
        self.p_trace = make_plot("Time in pulse [ns]", "Photodiode CH3 [V]")
        add_plot_help(self.p_trace, "Sweep photodiode (FreqScan)")
        self.p_trace.addLegend(offset=(-10, 10))
        for combo in (self.heat_cmap, self.pd_cmap):
            combo.setSizeAdjustPolicy(
                QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
            )
            combo.setMinimumContentsLength(8)
        self._build_plot_options()
        scan_plots = [self.p_heat, self.p_wl, self.p_level, self.p_pd]
        self.area = MarkArea(
            ctx.store,
            ctx.kinds,
            [self.lengths.scan_plot, *scan_plots],
            [
                ("Peak level", self.p_level),
                ("Peak wavelength", self.p_wl),
                ("Spectrum heatmap", self.p_heat),
                ("Photodiode heatmap", self.p_pd),
            ],
        )
        self.marks = self.area.marks
        self.scan_plots = [*scan_plots, self.area.plot]
        self.link_x(self.scan_plots)
        self.heat_img = PeakImageItem()
        self.pd_img = pg.ImageItem()
        self.widgets = {
            "heat": self.p_heat,
            "wl": self.p_wl,
            "level": self.p_level,
            "pd": self.p_pd,
            "peaks": self.lengths.scan_plot,
            "spec": self.p_spec,
            "trace": self.p_trace,
            "length": self.lengths.length_plot,
            "mark": self.area.plot,
        }
        self.cursors: list[pg.InfiniteLine] = []
        self._sweep_curves: dict[str, pg.PlotDataItem] = {}

        self.map_sort = QComboBox()
        self.map_sort.addItems(["Date", "Pulse width"])
        set_tip(self.map_sort, "fsdt.map_sort")
        self.map_plot = _MapPlot(self._map_clicked)
        add_plot_help(self.map_plot, "Lasing windows of all scans", right=True)
        self.map_plot.setBackground(self.p_heat.backgroundBrush())
        self.map_plot.getPlotItem().setLabel("bottom", "Δt relative to the main window [ns]")
        self.map_plot.getPlotItem().invertY(True)  # first scan at the top
        self.map_plot.getPlotItem().showGrid(x=True, alpha=0.25)
        self.map_box = QWidget()
        ml = QVBoxLayout(self.map_box)
        ml.setContentsMargins(0, 0, 0, 0)
        mb = QHBoxLayout()
        mb.addWidget(QLabel("Click a row to open the scan"))
        mb.addStretch(1)
        mb.addWidget(QLabel("Sort by:"))
        mb.addWidget(self.map_sort)
        ml.addLayout(mb)
        ml.addWidget(self.map_plot, 1)
        self.marks.changed.connect(self._show_saved)
        self._build_tiles()
        bar1.addWidget(self.tiles_btn)
        bar1.addWidget(self.reset_btn)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.addLayout(bar1)
        lay.addLayout(bar3)
        lay.addWidget(self.setup)
        lay.addWidget(self.lengths)
        lay.addWidget(self.header)
        lay.addWidget(self.panels, 1)
        lay.addWidget(self.add_player())
        lay.addWidget(self.info)

        self.mf: MeasurementFile | None = None
        self.scan: DtScan | None = None
        self.pulses: PulseMap | None = None
        self.centres: dict[float, np.ndarray] = {}  # CWL per band and sweep
        self._marker_lines: list[tuple[Any, Any]] = []
        self._general: dict[str, Any] | None = None  # settings while a file shows its own ones
        self._ref_wanted: float | None = None  # from the saved settings
        self._band_wanted: float | None = None
        self._files: list[MeasurementFile] = []
        self._tables: dict[str, list[float | None]] = {}
        self._map_cache: dict[int, tuple[DtScan, list[LasingWindow], Any]] = {}
        self._map_rows: list[MeasurementFile] = []
        self._map_work = IdleWork(self._map_entry, self._draw_map, self)

        self.file.currentIndexChanged.connect(self._file_changed)
        self.ref_band.currentIndexChanged.connect(lambda _i: self._recompute(keep_ref=True))
        self.axis.currentIndexChanged.connect(lambda _i: self._draw())
        table_btn.clicked.connect(lambda _on=False: self.load_frequency_table())
        self.toggles["map"].toggled.connect(self._toggle_map)
        self.map_sort.currentIndexChanged.connect(lambda _i: self._draw_map())
        self.delta.toggled.connect(lambda _on: self._draw())
        self.deviation.toggled.connect(lambda _on: self._draw())
        self.grey.toggled.connect(lambda _on: self._draw_sweep())
        self.heat_cmap.currentTextChanged.connect(self._heat_colors_changed)
        self.lengths.heat_colors = color_map(self.heat_cmap.currentText())
        self.pd_cmap.currentTextChanged.connect(lambda _name: self._draw())
        for p in self.scan_plots:
            p.scene().sigMouseMoved.connect(lambda pos, w=p: self._hover(w, pos))
            p.scene().sigMouseClicked.connect(lambda ev, w=p: self._clicked(w, ev))
        self._aligning = False
        self.p_level.sigXRangeChanged.connect(lambda *_: self._align(to_frequency=True))
        self.lengths.scan_plot.sigXRangeChanged.connect(lambda *_: self._align(False))
        self.add_compare_menu(
            [
                *((p, "spectra", "spectra") for p in (self.p_spec, self.p_heat, self.p_wl)),
                *((p, "spectra", "spectra") for p in (self.p_level, self.lengths.scan_plot)),
                (self.p_trace, "driver", "driver (CH2)"),
                (self.p_trace, "pd", "photodiode"),
                (self.p_pd, "pd", "photodiode"),
            ]
        )
        self._mark_sweep: int | None = None
        self._connect_mark_area()
        self.lengths.on_drawn = self._draw_over

    def _build_plot_options(self) -> None:
        """Peak wavelength and sweep photodiode with a line of options above the plot."""
        self.wl_value = QComboBox()
        self.wl_value.addItems(["Highest point", "CWL (middle at −3 dB)"])
        self.wl_band = QComboBox()
        self.wl_band.addItem("all", None)
        self.wl_band.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.wl_band.setMinimumContentsLength(10)
        self.wl_limits = QCheckBox("RBW and points")
        self.wl_steps = QLabel("")
        self.wl_steps.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.wl_steps.setVisible(False)
        self.pulse_mean = QCheckBox("Mean of all sweeps")
        for w, tip in (
            (self.wl_value, "fsdt.wl_value"),
            (self.wl_band, "fsdt.wl_band"),
            (self.wl_limits, "fsdt.wl_limits"),
            (self.wl_steps, "fsdt.wl_steps"),
            (self.pulse_mean, "fsdt.pulse_mean"),
        ):
            set_tip(w, tip)

        self.wl_box = plot_box(
            self.p_wl,
            self.wl_value,
            with_label("Grating:", self.wl_band),
            self.delta,
            self.wl_limits,
        )
        lay = self.wl_box.layout()
        assert isinstance(lay, QVBoxLayout)
        lay.insertWidget(1, self.wl_steps)
        self.trace_box = plot_box(self.p_trace, self.pulse_mean)
        self.pd_box = plot_box(self.p_pd, self.deviation, with_label("Colours:", self.pd_cmap))
        self.heat_x = QComboBox()
        self.heat_x.addItems(
            ["as in the other plots", "fiber length L", "fiber length, dispersion-corrected"]
        )
        set_tip(self.heat_x, "fsdt.heat_x")
        self.heat_stack = QStackedWidget()
        self.heat_stack.addWidget(self.p_heat)
        self.heat_stack.addWidget(self.lengths.heat_plot)
        self.heat_box = plot_box(
            self.heat_stack,
            with_label("x axis:", self.heat_x),
            with_label("Colours:", self.heat_cmap),
            self.lengths.heat_limit,
        )
        self.lengths.heat_limit.setVisible(False)
        self.heat_x.currentIndexChanged.connect(self._heat_axis_changed)
        self.lengths.corrected.toggled.connect(self._corrected_toggled)
        self.wl_value.currentIndexChanged.connect(lambda _i: self._draw())
        self.wl_band.currentIndexChanged.connect(lambda _i: self._draw())
        self.wl_limits.toggled.connect(self._limits_toggled)
        self.pulse_mean.toggled.connect(lambda _on: self._draw_sweep())

    def _heat_axis_changed(self, k: int) -> None:
        """One heatmap, over the axis of the other plots or over the fiber length."""
        self.heat_stack.setCurrentIndex(min(k, 1))
        self.lengths.heat_limit.setVisible(k > 0)
        if k > 0:
            self.lengths.corrected.setChecked(k == 2)

    def _corrected_toggled(self, on: bool) -> None:
        if self.heat_x.currentIndex() > 0:
            self.heat_x.setCurrentIndex(2 if on else 1)

    def _heat_colors_changed(self, name: str) -> None:
        self.lengths.heat_colors = color_map(name)
        for img in (self.heat_img, self.lengths.heat_img):
            img.setColorMap(color_map(name))
        self.area.cleared()

    def _limits_toggled(self, on: bool) -> None:
        """The limits are some pm wide: only visible with one grating (or as Δλ)."""
        s = self.scan
        if on and s is not None and self.wl_band.currentIndex() == 0 and not self.delta.isChecked():
            k = self.wl_band.findData(s.ref_band)
            if k > 0:
                self.wl_band.setCurrentIndex(k)  # draws
                return
        self._draw()

    # ------------------------------------------------------------------ tiles
    def _build_tiles(self) -> None:
        extra = {
            "points": self.lengths.table_view,
            "cross": self.lengths.cross_box,
            "mark": self.area,
            "heat": self.heat_box,
            "wl": self.wl_box,
            "pd": self.pd_box,
            "trace": self.trace_box,
            "peaks": self.lengths.scan_box,
            "length": self.lengths.length_box,
        }
        cross = (("cross", "Crosstalk"),) if length_tiles.SHOW_CROSSTALK else ()
        self.build_panels(
            layout_path(),
            [
                ("map", "All scans", self.map_box),
                *(
                    (key, title, {**self.widgets, **extra}[key])
                    for key, title in (*PLOTS, *TABLES, *cross)
                ),
            ],
            (
                ("peaks", "length"),
                ("level", "mark"),  # below the peaks: same frequency axis
                ("spec", "heat", *(key for key, _title in cross)),
                ("wl", "trace", "pd", "map", "points"),
            ),
            off=("points",),
        )
        for plot in (self.lengths.scan_plot, self.p_level):  # exactly below each other
            plot.getPlotItem().getAxis("left").setWidth(62)

    # ------------------------------------------------------------------ data
    def refresh(self) -> None:
        """List all opened frequency scans and show the selected one."""
        files = [mf for mf in self.ctx.files() if mf.has("spectra") and is_frequency_scan(mf)]
        current = self.mf
        idx = self.follow_selection(files, current)
        self._files = files
        self.file.blockSignals(True)
        self.file.clear()
        for mf in files:
            self.file.addItem(f"{mf.name} ({mf.n_sweeps} sweeps)")
        self.file.setCurrentIndex(idx)
        self.file.blockSignals(False)
        self._change_file(files[idx] if files else None)
        chosen = self.selected_sweep(self.mf)
        open_ids = {id(mf) for mf in files}
        self._map_cache = {k: v for k, v in self._map_cache.items() if k in open_ids}
        self._recompute(keep_ref=self.mf is current)
        if chosen is not None:
            self.pinned = True
            self.select_sweep(chosen)
        self._fill_map()

    def _fill_map(self) -> None:
        """Draw the map; scans not evaluated yet follow in small steps."""
        if not self.shows("map"):
            return
        self._map_work.start([mf for mf in self._files if id(mf) not in self._map_cache])
        self._draw_map()

    def finish_map(self) -> None:
        """Evaluate all scans of the map now."""
        self._map_work.finish()

    def _file_changed(self, k: int) -> None:
        self._change_file(self._files[k] if 0 <= k < len(self._files) else None)
        self._recompute(keep_ref=False)
        if self.shows("map"):
            self._draw_map()

    # ------------------------------------------------------------------ saved analysis
    def _change_file(self, mf: MeasurementFile | None) -> None:
        """Show another measurement: with its saved settings, else with the general ones."""
        if mf is self.mf:
            return
        for one in (self.mf, mf):
            self._map_cache.pop(id(one), None)
        self.mf = mf
        self.lengths.forget()
        self.area.distance.forget()
        if mf is None:
            return
        view = self.marks.saved(mf).view
        if view is not None:
            if self._general is None:
                self._general = self._general_state()
            try:
                self.set_state(view)
                return
            except (TypeError, ValueError) as exc:
                self.ctx.notify("warning", f"{mf.name}: saved settings not used ({exc})")
        if self._general is not None:
            self.set_state(self._general)
            self._general = None

    def _general_state(self) -> dict[str, Any]:
        """Settings without those that belong to one measurement."""
        state = self.state()
        state["reference_band_nm"] = None
        state["length"]["hidden_nm"] = []
        return state

    def state(self) -> dict[str, Any]:
        """Settings of this view for the measurement (JSON content)."""
        return {
            "setup": asdict(self.setup.settings()),
            "reference_band_nm": self._ref_choice(),
            "x_axis": self.axis.currentIndex(),
            "cwl": self.wl_value.currentIndex() == 1,
            "grating_nm": self.wl_band.currentData(),
            "heat_over_length": self.heat_x.currentIndex() > 0,
            "delta": self.delta.isChecked(),
            "limits": self.wl_limits.isChecked(),
            "deviation": self.deviation.isChecked(),
            "pulse_mean": self.pulse_mean.isChecked(),
            "strongest_in_grey": self.grey.isChecked(),
            "markers": self.show_markers.isChecked(),
            "length": self.lengths.state(),
        }

    def set_state(self, state: dict[str, Any]) -> None:
        """Take over settings; the caller evaluates the scan afterwards.

        Raises:
            ValueError: If the setup parameters are not valid (nothing is changed then).
            TypeError: If an entry has a wrong type.
        """
        setup = dict(state.get("setup") or {})
        for key, value in setup.items():
            if isinstance(value, tuple):
                setup[key] = list(value)
        cfg = settings_from_dict(setup)
        ref, grating = state.get("reference_band_nm"), state.get("grating_nm")
        wanted = [None if v is None else float(v) for v in (ref, grating)]
        self.setup.fill(cfg)
        self._ref_wanted, self._band_wanted = wanted
        for combo, index in (
            (self.axis, int(state.get("x_axis", 0))),
            (self.wl_value, int(bool(state.get("cwl", False)))),
            (self.wl_band, 0),
            (self.ref_band, 0),
        ):
            combo.blockSignals(True)
            combo.setCurrentIndex(index if 0 <= index < combo.count() else 0)
            combo.blockSignals(False)
        for box, key, default in (
            (self.delta, "delta", False),
            (self.wl_limits, "limits", False),
            (self.deviation, "deviation", False),
            (self.pulse_mean, "pulse_mean", False),
            (self.grey, "strongest_in_grey", True),
            (self.show_markers, "markers", False),
        ):
            box.blockSignals(True)
            box.setChecked(bool(state.get(key, default)))
            box.blockSignals(False)
        length = dict(state.get("length") or {})
        self.lengths.set_state(length)
        corrected = 2 if length.get("corrected") else 1
        self.heat_x.setCurrentIndex(corrected if state.get("heat_over_length") else 0)

    def save_settings(self) -> None:
        """Store the settings of the view and the analysis parameters with the measurement."""
        if self.mf is None:
            return
        saved = self.marks.saved(self.mf)
        before = saved.view, saved.parameters
        saved.view, saved.parameters = self.state(), self.ctx.params.to_dict()
        if not self.marks.store():
            saved.view, saved.parameters = before
        elif self._general is None:
            self._general = self._general_state()
        self._show_saved()

    def remove_settings(self) -> None:
        """Back to the general settings for this measurement; the ranges stay."""
        if self.mf is None:
            return
        saved = self.marks.saved(self.mf)
        before = saved.view, saved.parameters
        saved.view = saved.parameters = None
        if not self.marks.store():
            saved.view, saved.parameters = before
            return
        if self._general is not None:
            self.set_state(self._general)
            self._general = None
        self._map_cache.pop(id(self.mf), None)
        self._recompute(keep_ref=False)
        self._fill_map()

    def _saved_parameters(self) -> AnalysisParams | None:
        """Saved analysis parameters if they differ from the current ones."""
        stored = None if self.mf is None else self.marks.saved(self.mf).parameters
        if stored is None:
            return None
        try:
            params = AnalysisParams.from_dict(stored)
        except (TypeError, ValueError):
            return None
        return params if params.key() != self.ctx.params.key() else None

    def _use_saved_parameters(self) -> None:
        params = self._saved_parameters()
        if params is not None:
            self.ctx.set_params(params)

    def _show_saved(self) -> None:
        """Say what is stored with the measurement."""
        mf = self.mf
        self.mark_btn.setEnabled(mf is not None)
        self.save_btn.setEnabled(mf is not None)
        saved = None if mf is None else self.marks.saved(mf)
        other = self._saved_parameters() is not None
        self.use_params.setEnabled(other)
        self.forget_btn.setEnabled(saved is not None and saved.view is not None)
        if saved is None or saved.view is None:
            self.saved_label.setText("")
            return
        # through JSON: tuples and lists are the same there
        same = json.dumps(saved.view, sort_keys=True) == json.dumps(self.state(), sort_keys=True)
        text = "Saved settings" if same else "Settings changed, not saved"
        if other:
            text += " · saved with other analysis parameters"
        self.saved_label.setText(text)

    def settings_for(self, mf: MeasurementFile) -> DtSettings:
        """Setup parameters of a scan: its saved ones, else the general ones."""
        if mf is self.mf:
            return self.setup.settings()
        for state in (self.marks.saved(mf).view, self._general):
            if state is not None:
                try:
                    return settings_from_dict(dict(state.get("setup") or {}))
                except (TypeError, ValueError):
                    continue
        return self.setup.settings()

    # ------------------------------------------------------------------ marked ranges
    def _connect_mark_area(self) -> None:
        """Tools and right-click menu of the mark area; the other plots only show the marks."""
        area, plot = self.area, self.area.plot
        area.range_drawn = self._range_drawn
        area.distance.offset = self._distance
        area.marker_moved.connect(self._move_marker)
        area.marker_renamed.connect(
            lambda k, name: self._change_markers(lambda text: rename_marker(text, k, name))
        )
        area.marker_removed.connect(
            lambda k: self._change_markers(lambda text: remove_marker(text, k))
        )
        menu = plot.getPlotItem().vb.menu
        first = menu.actions()[0] if menu.actions() else None
        sub = QMenu("Mark range here", menu)
        sub.aboutToShow.connect(
            lambda: self.marks.fill_menu(sub, lambda k: self.mark_range(k, self._mark_sweep))
        )
        markers = QMenu("Set marker here", menu)
        menu.insertMenu(first, sub)
        menu.insertMenu(first, markers)
        menu.aboutToShow.connect(lambda: self._menu_opened(plot, markers))

    def open_mark_area(self) -> None:
        """Bring the tile *Mark area* to the front."""
        self.panels.show_tile("mark")

    def _distance(self, a: float, b: float) -> tuple[float, float] | None:
        """Δt [ns] and ΔL [m] between two frequencies (``None`` without the harmonic)."""
        s = self.scan
        if s is None or not s.x_is_dt or not s.f_ref_hz or not s.f0_hz:
            return None
        return distance_between(a, b, s.f_ref_hz, s.f0_hz, self.setup.settings())

    def _range_drawn(self, a: float, b: float) -> None:
        """Mark the sweeps between two positions of the mark area."""
        axis = self._plot_axes()[-1]
        if axis is None:
            return
        lo, hi = sorted((v - axis[0]) / axis[1] for v in (a, b))
        values = self.marks.values
        inside = values[np.isfinite(values) & (values >= lo) & (values <= hi)]
        if inside.size == 0:
            self.ctx.notify("info", "There is no sweep in this range")
            return
        self.marks.add(self.area.kind, float(inside.min()), float(inside.max()))

    def _area_clicked(self, ev: Any) -> bool:
        """Click with a tool of the mark area; ``False``: it only chooses the sweep."""
        vb = self.area.plot.getPlotItem().vb
        if not vb.sceneBoundingRect().contains(ev.scenePos()):
            return True
        x = vb.mapSceneToView(ev.scenePos()).x()
        if ev.button() == Qt.MouseButton.MiddleButton or (
            ev.button() == Qt.MouseButton.LeftButton and self.area.tool == "marker"
        ):
            ev.accept()
            self._place_marker(self.area.plot, x, self.area.entry_wanted())
            return True
        if ev.button() == Qt.MouseButton.LeftButton and self.area.tool == "distance":
            self.area.put_line(x)
            return True
        return (
            ev.button() == Qt.MouseButton.LeftButton
            and self.area.tool == "range"
            and self.area.select_at(x)
        )

    def _menu_opened(self, plot: Any, markers: QMenu) -> None:
        """Remember the sweep under the mouse, also if another one is kept."""
        pos = plot.mapToScene(plot.mapFromGlobal(QCursor.pos()))
        x = plot.getPlotItem().vb.mapSceneToView(pos).x()
        self._mark_sweep = self._sweep_at(x)
        markers.clear()
        for i, name in free_markers(self.setup.markers.text()):
            markers.addAction(name).triggered.connect(
                lambda _on=False, k=i: self._place_marker(plot, x, k)
            )
        markers.addAction("New marker").triggered.connect(
            lambda _on=False: self._place_marker(plot, x, None)
        )

    def _sweep_at(self, x: float) -> int | None:
        """Sweep nearest to a position on the x axis of the tiles."""
        s = self.scan
        if s is None:
            return None
        pos = self._x(s.x)
        idx = np.flatnonzero(s.valid & np.isfinite(pos))
        return int(idx[np.argmin(np.abs(pos[idx] - x))]) if idx.size else None

    def mark_range(self, kind: str, sweep: int | None = None) -> None:
        """Mark the surroundings of a sweep (default: the one shown); then move the edges."""
        k = self.current if sweep is None else sweep
        _mf, order = self.scan_sweeps()
        values = self.marks.values
        order = sorted((i for i in order if np.isfinite(values[i])), key=lambda i: values[i])
        if k is None or k not in order:
            return
        at = order.index(k)
        near = order[max(0, at - MARK_SWEEPS) : at + MARK_SWEEPS + 1]
        self.marks.add(kind, float(values[near[0]]), float(values[near[-1]]))

    def _fill_marks(self) -> None:
        """Give the sweeps of the scan to the list of ranges."""
        s, mf = self.scan, self.mf
        if s is None or mf is None or mf.spectra is None:
            empty = np.zeros(0)
            self.marks.show_scan(None, empty, "Hz", empty, empty)
            return
        z = np.asarray(mf.spectra[:, :, 1], dtype=float)
        z = np.where(np.isfinite(z) & (z > EMPTY_LIMIT_DBM), z, -np.inf)
        best = np.argmax(z, axis=1)
        rows = np.arange(len(z))
        level = z[rows, best]
        level[~np.isfinite(level)] = np.nan
        has_f = bool(np.isfinite(s.f_hz).any())
        values = s.f_hz if has_f else np.arange(1.0, s.n + 1)
        self.marks.show_scan(
            mf, values, "Hz" if has_f else "sweep", level, mf.spectra[rows, best, 0]
        )

    def _draw_over(self) -> None:
        """Markers and ranges in all scan plots (after these were cleared)."""
        axes = self._plot_axes()
        self.marks.set_axes(axes)
        self.area.distance.list_ranges()
        self.area.distance.draw()
        for plot, line in self._marker_lines:
            plot.getPlotItem().removeItem(line)
        self._marker_lines = []
        s = self.scan
        if s is None or not s.x_is_dt or not s.f_ref_hz or not s.f0_hz:
            return
        named = marker_lines(self.setup.settings()) if self.show_markers.isChecked() else []
        for plot, axis in zip(self.marks.plots, axes, strict=True):
            if axis is None:
                continue
            for name, dt in [("", 0.0), *named]:
                f = s.f_ref_hz * (1 + dt * 1e-9 * s.f0_hz)
                line = pg.InfiniteLine(
                    axis[0] + axis[1] * f,
                    angle=90,
                    pen=pen("#7f7f7f", 1, dashed=True),
                    label=name or None,
                    labelOpts={
                        "position": 0.03,
                        "color": "#7f7f7f",
                        "rotateAxis": (1, 0),
                        "anchors": [(0, 0), (0, 0)],
                    },
                )
                line.setZValue(2)  # above the maps
                plot.getPlotItem().addItem(line, ignoreBounds=True)
                self._marker_lines.append((plot, line))

    def _place_marker(self, plot: Any, x: float, entry: int | None) -> None:
        """Put a marker of the setup parameters to a position of a scan plot."""
        s, axis = self.scan, self._plot_axes()[self.marks.plots.index(plot)]
        if s is None or axis is None or not s.x_is_dt or not s.f_ref_hz or not s.f0_hz:
            self.ctx.notify("info", "Markers need the frequencies and the harmonic of the scan")
            return
        dt = float(time_offset_ns((x - axis[0]) / axis[1], s.f_ref_hz, s.f0_hz))
        self._move_marker(entry, dt)

    def _move_marker(self, entry: int | None, dt_ns: float) -> None:
        self._change_markers(lambda _t: place_marker(self.setup.settings(), dt_ns, entry))

    def _change_markers(self, change: Callable[[str], str]) -> None:
        """Change the text with the markers in the setup parameters and draw them."""
        try:
            text = change(self.setup.markers.text())
        except ValueError as exc:
            self.ctx.notify("warning", str(exc))
            self._list_markers()
            return
        self.setup.set_markers(text)
        if self.show_markers.isChecked():
            self._draw()
        else:
            self.show_markers.setEnabled(True)
            self.show_markers.setChecked(True)  # draws

    def _list_markers(self) -> None:
        self.area.show_markers(marker_rows(self.setup.settings()))

    def _plot_axes(self) -> list[Axis | None]:
        """Scale of every scan plot over the frequency (or sweep number)."""
        s = self.scan
        if s is None:
            return [None for _ in self.marks.plots]
        peaks: Axis | None = (0.0, 1.0 / self.lengths.scan_divider())
        main: Axis | None = None
        if self.marks.unit == "sweep":
            peaks, main = None, (0.0, 1.0)
        elif self._x_is_f():
            main = (0.0, 1.0)
        elif s.x_is_dt and s.f_ref_hz and s.f0_hz:
            factor = 1e9 / (s.f_ref_hz * s.f0_hz)
            if self.axis.currentIndex() == 1:
                factor *= float(path_length_m(1.0, self.setup.n_g.value()))
            main = (-s.f_ref_hz * factor, factor)
        return [peaks, *(main for _ in self.scan_plots)]

    # ------------------------------------------------------------------ frequencies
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
        self._fill_map()

    def _ref_choice(self) -> float | None:
        v = self.ref_band.currentData()
        return float(v) if isinstance(v, int | float) else None

    def _recompute(self, keep_ref: bool = True) -> None:
        mf = self.mf
        kept = self.current if self.pinned and keep_ref else None
        self.scan = self.pulses = None
        self.current = None
        self.pinned = kept is not None
        ref = self._ref_choice() if keep_ref else None
        if self._ref_wanted is not None:
            ref, self._ref_wanted = self._ref_wanted, None
        if mf is not None and mf.spectra is not None:
            sp = np.asarray(mf.spectra[:, :, :2], dtype=float)
            cfg = self.setup.settings()
            self.scan = analyze_dt_scan(sp, self.frequencies(mf), cfg, ref, self._fiber_length(mf))
            self.centres = {
                b.nominal_nm: band_centres(sp, b, cfg.band_half_nm) for b in self.scan.bands
            }
            if mf.scope is not None:
                self.pulses = pulse_map(mf.scope, self.scan.valid)
            self.current = self.scan.strongest if kept is None else kept
        self.lengths.show_scan(
            mf,
            [] if mf is None else self.frequencies(mf),
            []
            if self.scan is None
            else [
                (b.nominal_nm, band_color(b.nominal_nm, i)) for i, b in enumerate(self.scan.bands)
            ],
            self.setup.half.value(),
        )
        self._fill_marks()
        self._fill_ref_box(ref)
        self._draw()

    def _fill_ref_box(self, keep: float | None) -> None:
        s = self.scan
        self.ref_band.blockSignals(True)
        self.ref_band.clear()
        self.ref_band.addItem("strongest", None)
        if s is not None:
            for b in s.bands:
                self.ref_band.addItem(f"{b.nominal_nm:g} nm", b.nominal_nm)
        k = self.ref_band.findData(keep) if keep is not None else 0
        self.ref_band.setCurrentIndex(max(0, k))
        self.ref_band.blockSignals(False)
        shown = self.wl_band.currentData() if self._band_wanted is None else self._band_wanted
        self._band_wanted = None
        self.wl_band.blockSignals(True)
        self.wl_band.clear()
        self.wl_band.addItem("all", None)
        for b in s.bands if s is not None else ():
            self.wl_band.addItem(f"{b.nominal_nm:g} nm", b.nominal_nm)
        self.wl_band.setCurrentIndex(
            max(0, self.wl_band.findData(shown)) if shown is not None else 0
        )
        self.wl_band.blockSignals(False)

    # ------------------------------------------------------------------ axes
    def _x_is_f(self) -> bool:
        s = self.scan
        return self.axis.currentIndex() == 2 and s is not None and bool(np.isfinite(s.f_hz).any())

    def _x(self, dt: np.ndarray) -> np.ndarray:
        """Values of ``scan.x`` (or, with a time axis, any Δt) on the chosen x axis."""
        s = self.scan
        if s is not None and self._x_is_f():
            if s.x_is_dt and s.f_ref_hz and s.f0_hz:
                dt_s = np.asarray(dt, dtype=float) * 1e-9
                return np.asarray(dt_s * s.f_ref_hz * s.f0_hz + s.f_ref_hz)
            return s.f_hz
        if s is not None and s.x_is_dt and self.axis.currentIndex() == 1:
            return path_length_m(dt, self.setup.n_g.value())
        return np.asarray(dt, dtype=float)

    def _x_label(self) -> str:
        s = self.scan
        if self._x_is_f():
            return "Generator frequency f [Hz]"
        if s is None or not s.x_is_dt:
            return "Sweep number"
        return "ΔL [m]" if self.axis.currentIndex() == 1 else "Δt [ns]"

    # ------------------------------------------------------------------ drawing
    def _draw(self) -> None:
        for p in (*self.scan_plots, self.p_spec, self.p_trace):
            p.getPlotItem().clear()
        self.cursors = []
        s, mf = self.scan, self.mf
        if s is None or mf is None:
            self.header.setText("Select a frequency scan in the Data panel (or open one).")
            self.info.setText("")
            self.info.reserve([])
            self.player.set_steps(0)
            self.area.cleared()
            self._list_markers()
            self._show_saved()
            return
        self.info.reserve([self._info_text(k) for k in range(s.n)])
        x = self._x(s.x)
        label = self._x_label()
        for p in self.scan_plots:
            p.getPlotItem().setLabel("bottom", label)
        self._draw_heat(x)
        self._draw_bands(x)
        self._draw_pd(x)
        self.area.cleared()
        self._list_markers()
        for p in self.scan_plots:
            c = pg.InfiniteLine(angle=90, pen=pen("#ff00ff", 1.2))
            c.setZValue(20)
            p.getPlotItem().addItem(c, ignoreBounds=True)
            self.cursors.append(c)
        ok = x[np.isfinite(x)]
        if ok.size and np.ptp(ok) > 0:
            self.p_heat.setXRange(float(ok.min()), float(ok.max()), padding=0.02)
        self._align(to_frequency=True)
        self.header.setText(self._header_text())
        self.show_markers.setEnabled(bool(marker_lines(self.setup.settings())))
        self._draw_over()
        self.sync_player(new=True)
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
        cwl = self.wl_value.currentIndex() == 1
        only = self.wl_band.currentData()
        wl.setLabel(
            "left",
            ("Δλ to strongest sweep [pm]" if delta else "Peak wavelength [nm]")
            if not cwl
            else ("ΔCWL to strongest sweep [pm]" if delta else "CWL [nm]"),
        )
        if lv.legend is None:
            lv.addLegend(offset=(-10, 1))
        lv.legend.setColumnCount(max(1, len(s.bands)))  # one line above the curves
        if delta:
            self._draw_limits()
        shown: list[np.ndarray] = []
        order = np.argsort(x)
        for bi, b in enumerate(s.bands):
            col = band_color(b.nominal_nm, bi)
            name = f"{b.nominal_nm:g} nm"
            k = b.strongest
            value = self._band_value(b)
            m = np.isfinite(value)
            y = value
            if delta:
                ref = np.nan if k is None else value[k]
                m = m & b.lasing & np.isfinite(ref)
                y = (value - ref) * 1e3
            if only is not None and b.nominal_nm != only:
                m = np.zeros_like(m)
            above = np.clip(b.peak_dbm - b.threshold_dbm, 0, 30)
            las = m & b.lasing
            if las.any():
                shown.append(y[las])
                if only is not None and cwl:  # the highest points for comparison
                    raw = (b.peak_nm - b.peak_nm[k]) * 1e3 if delta and k is not None else b.peak_nm
                    shown.append(raw[las])
                    wl.addItem(
                        pg.ScatterPlotItem(
                            x[las], raw[las], size=7, symbol="x", brush=None, pen=pen(GREY, 1)
                        )
                    )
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
            seen = order[np.isfinite(x[order]) & np.isfinite(b.peak_dbm[order])]
            if 1 < seen.size < s.n:  # thin line across sweeps without a measured level
                c = pg.mkColor(col)
                c.setAlpha(110)
                lv.addItem(pg.PlotDataItem(x[seen], b.peak_dbm[seen], pen=pg.mkPen(c, width=1)))
            lv.addItem(
                pg.PlotDataItem(
                    x[order], b.peak_dbm[order], pen=pen(col, 1.4), connect="finite", name=name
                )
            )
            lv.addItem(pg.InfiniteLine(b.threshold_dbm, angle=0, pen=pen(col, 1, dashed=True)))

        levels = np.concatenate([b.peak_dbm for b in s.bands]) if s.bands else np.zeros(0)
        levels = levels[np.isfinite(levels)]
        if levels.size:  # room for the legend above the curves
            lo, hi = float(levels.min()), float(levels.max())
            self.p_level.setYRange(lo, hi + 0.12 * max(1.0, hi - lo), padding=0.03)

        self._draw_resolution(shown)

    def _band_value(self, b: BandTrace) -> np.ndarray:
        """Wavelength per sweep chosen for the tile: highest point or CWL."""
        if self.wl_value.currentIndex() == 1:
            return self.centres.get(b.nominal_nm, np.full(b.peak_nm.shape, np.nan))
        return b.peak_nm

    def _resolution(self) -> tuple[np.ndarray, float, float | None] | None:
        """Measured wavelengths, their spacing and the RBW [nm] of the strongest sweep."""
        s, mf = self.scan, self.mf
        if s is None or mf is None or s.strongest is None:
            return None
        sp = mf.sweep_spectrum(s.strongest)
        if sp is None or sp.shape[0] < 2:
            return None
        lam = np.asarray(sp[:, 0], dtype=float)
        rbw = effective_rbw(mf, s.strongest, self.ctx.params)
        return lam, float(np.nanmedian(np.abs(np.diff(lam)))), rbw or None

    def _draw_resolution(self, shown: list[np.ndarray]) -> None:
        """Zoom to one grating; measured wavelengths as lines and the RBW as a band."""
        s, wl = self.scan, self.p_wl.getPlotItem()
        assert s is not None
        found = self._resolution()
        only, on = self.wl_band.currentData(), self.wl_limits.isChecked()
        band = next((b for b in s.bands if b.nominal_nm == only), None)
        self.wl_steps.setVisible(on)
        self.wl_steps.setText("" if found is None or not on else self._steps_text(*found[1:]))
        if band is None or found is None or not shown:
            wl.enableAutoRange(axis="y")
            return
        lam, step, rbw = found
        delta = self.delta.isChecked()
        k = band.strongest
        value = self._band_value(band)
        ref = np.nan if k is None else float(value[k])
        scale, zero = (1e3, ref) if delta else (1.0, 0.0)
        y = np.concatenate(shown)
        room = max(1.5 * step, 0.7 * (rbw or 0.0) if on else 0.0) * scale
        lo, hi = float(np.nanmin(y)) - room, float(np.nanmax(y)) + room
        wl.vb.setYRange(lo, hi, padding=0)
        if not on:
            return
        grid = (lam - zero) * scale
        for g in grid[(grid >= lo) & (grid <= hi)]:
            line = pg.InfiniteLine(float(g), angle=0, pen=pg.mkPen(60, 120, 230, 150, width=1))
            line.setZValue(-15)
            wl.addItem(line, ignoreBounds=True)
        if rbw and np.isfinite(ref):
            centre = (ref - zero) * scale
            half = rbw / 2 * scale
            area = pg.LinearRegionItem(
                (centre - half, centre + half),
                orientation="horizontal",
                movable=False,
                brush=pg.mkBrush(230, 159, 0, 45),
                pen=pg.mkPen(230, 159, 0, 160),
            )
            area.setZValue(-20)
            wl.addItem(area, ignoreBounds=True)

    def _steps_text(self, step: float, rbw: float | None) -> str:
        """How many changes between neighbouring sweeps are within the resolution."""
        s = self.scan
        assert s is not None
        only = self.wl_band.currentData()
        limit = max(step, rbw or 0.0)
        parts = []
        for b in s.bands:
            if only is not None and b.nominal_nm != only:
                continue
            d = neighbour_steps(s.x, self._band_value(b), b.lasing)
            if d.size:
                within = int((d <= limit * 1.001).sum())
                parts.append(
                    f"{b.nominal_nm:g} nm: {within} of {d.size}, largest {d.max() * 1e3:.0f} pm"
                )
        text = f"points {step * 1e3:.3g} pm" + (f", RBW {rbw * 1e3:.3g} pm" if rbw else "")
        return f"Steps ≤ {limit * 1e3:.3g} pm ({text}): " + (" · ".join(parts) or "-")

    def _draw_limits(self) -> None:
        """± one point spacing (grey) and ± RBW/2 (orange): smaller changes mean nothing."""
        found = self._resolution()
        if found is None:
            return
        _lam, step, rbw = found
        limits = [(step * 1e3, GREY)]
        if rbw:
            limits.append((rbw * 500, "#e69f00"))
        for value, color in limits:
            for sign in (-1, 1):
                self.p_wl.getPlotItem().addItem(
                    pg.InfiniteLine(sign * value, angle=0, pen=pen(color, 1, dashed=True))
                )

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
            cmap = diverging_map()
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
        """Build the curves of the two sweep tiles; :meth:`_show_sweep` only moves them."""
        self._show_saved()
        s, mf = self.scan, self.mf
        sp_item, tr_item = self.p_spec.getPlotItem(), self.p_trace.getPlotItem()
        for item in (sp_item, tr_item):
            item.clear()
            item.legend.clear()
        self._sweep_curves = {}
        if s is None or mf is None or self.current is None:
            return
        grey = s.strongest if self.grey.isChecked() else None
        curves = self._sweep_curves
        if grey is not None:
            curves["grey"] = sp_item.plot(pen=pen(GREY, 1.0))
            g = mf.sweep_spectrum(grey)
            if g is not None:
                curves["grey"].setData(g[:, 0], g[:, 1])
        curves["spectrum"] = sp_item.plot(pen=pen(0, 1.3), name=" ")
        curves["spectrum"].setZValue(5)  # above the strongest and the pinned sweeps
        for c, i in enumerate(self.lengths.pinned_sweeps()):
            pinned = mf.sweep_spectrum(i)
            if pinned is not None:
                name = sweep_label(mf, i, False) + " (pinned)"
                sp_item.plot(pinned[:, 0], pinned[:, 1], pen=pen(c + 1, 1.2), name=name)
        for bi, b in enumerate(s.bands):
            sp_item.addItem(band_line(b.nominal_nm, bi))
        pm = self.pulses
        if pm is not None:
            t = pm.t_ns - pm.onset_ns
            seen = pm.pd[np.isfinite(pm.pd).any(axis=1)]
            if self.pulse_mean.isChecked() and seen.size:
                mean = tr_item.plot(
                    t, seen.mean(axis=0), pen=pen(0, 1.4), name="mean of all sweeps"
                )
                mean.setZValue(4)
            if grey is not None:
                curves["grey_pd"] = tr_item.plot(
                    t, pm.pd[grey], pen=pen(GREY, 1.0), name="strongest sweep"
                )
            curves["pd"] = tr_item.plot(pen=pen(1, 1.4), name="CH3 photodiode")
            if driver_on_pd_scale(pm.driver, pm.pd, self.current) is not None:
                curves["driver"] = tr_item.plot(
                    pen=pen(2, 1.0, dashed=True), name="CH2 driver (fixed scale)"
                )
        self._show_sweep()

    def _show_sweep(self) -> None:
        """Put the current sweep into the existing curves (called for every mouse move)."""
        s, mf, k = self.scan, self.mf, self.current
        curves = self._sweep_curves
        if s is None or mf is None or k is None or not curves:
            return
        pos = float(self._x(s.x)[k])
        for c in self.cursors:
            c.setPos(pos)
        cur = mf.sweep_spectrum(k)
        if cur is None:
            curves["spectrum"].setData([], [])
        else:
            curves["spectrum"].setData(cur[:, 0], cur[:, 1])
        legend = self.p_spec.getPlotItem().legend
        legend.getLabel(curves["spectrum"]).setText(sweep_label(mf, k, False))
        legend.updateSize()
        pm = self.pulses
        if pm is not None:
            t = pm.t_ns - pm.onset_ns
            curves["pd"].setData(t, pm.pd[k])
            scaled = driver_on_pd_scale(pm.driver, pm.pd, k)
            if "driver" in curves:
                if scaled is None:
                    curves["driver"].setData([], [])
                else:
                    curves["driver"].setData(t, scaled)
        self.info.setText(self._info_text(k))
        self.sync_player()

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
        cwl = self.wl_value.currentIndex() == 1
        bands = [
            f"{b.nominal_nm:g}: {b.peak_nm[k]:.4f} nm, {b.peak_dbm[k]:.2f} dBm"
            + (f", CWL {self.centres[b.nominal_nm][k]:.4f} nm" if cwl and b.lasing[k] else "")
            + (" (lasing)" if b.lasing[k] else "")
            for b in s.bands
            if np.isfinite(b.peak_nm[k])
        ]
        text = " · ".join(parts)
        if self.pinned:
            text += " · kept (click again to release)"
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
    def scan_sweeps(self) -> tuple[MeasurementFile | None, list[int]]:
        """Scan shown and its valid sweeps in the order of the x axis."""
        s = self.scan
        if s is None:
            return None, []
        idx = np.flatnonzero(s.valid & np.isfinite(s.x))
        return self.mf, [int(i) for i in idx[np.argsort(s.x[idx], kind="stable")]]

    def _align(self, to_frequency: bool) -> None:
        """Same x range in *Strongest peak over frequency* and *Peak level*.

        Δt and ΔL grow linearly with the frequency, so the two axes are converted with the
        first and the last sweep of the scan.
        """
        s, d = self.scan, self.lengths.data
        if self._aligning or s is None or d is None or not s.x_is_dt or d.n < 2:
            return
        x, f = self._x(s.x)[d.sweep_index], self.lengths.scan_x()
        a, b = int(np.nanargmin(f)), int(np.nanargmax(f))
        if not (np.isfinite(x[[a, b]]).all() and f[b] > f[a] and x[b] != x[a]):
            return
        slope = float((f[b] - f[a]) / (x[b] - x[a]))
        source, target = self.p_level, self.lengths.scan_plot
        if not to_frequency:
            source, target = target, source
        lo, hi = source.getPlotItem().vb.viewRange()[0]
        if to_frequency:
            lo, hi = f[a] + (lo - x[a]) * slope, f[a] + (hi - x[a]) * slope
        else:
            lo, hi = x[a] + (lo - f[a]) / slope, x[a] + (hi - f[a]) / slope
        self._aligning = True
        try:
            target.setXRange(float(lo), float(hi), padding=0)
        finally:
            self._aligning = False

    def _clicked(self, plot: Any, ev: Any) -> None:
        """Keep the sweep under the mouse; the same one again releases it."""
        if self.scan is None or (plot is self.area.plot and self._area_clicked(ev)):
            return
        if ev.button() != Qt.MouseButton.LeftButton:
            return
        self.player.stop()
        before = self.current
        was_pinned, self.pinned = self.pinned, False
        self._hover(plot, ev.scenePos())
        self.pinned = not (was_pinned and before == self.current)
        self._show_sweep()

    def _hover(self, plot: Any, pos: Any) -> None:
        s = self.scan
        if s is None or self.pinned or not plot.isVisible():
            return
        if not plot.getPlotItem().vb.sceneBoundingRect().contains(pos):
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
        self.lengths.select_sweep(k)
        self._show_sweep()

    # ------------------------------------------------------------------ map
    def _toggle_map(self, on: bool) -> None:
        if on:
            self._fill_map()

    def _map_entry(self, mf: MeasurementFile) -> tuple[DtScan, list[LasingWindow], Any] | None:
        key = id(mf)
        if key not in self._map_cache:
            loaded = mf.is_loaded
            if mf.spectra is None:
                return None
            scan = analyze_dt_scan(
                np.asarray(mf.spectra[:, :, :2]),
                self.frequencies(mf),
                self.settings_for(mf),
                fiber_length_m=self._fiber_length(mf),
            )
            wins, rng = lasing_windows(scan)
            self._map_cache[key] = (scan, wins, rng)
            if not loaded:
                mf.unload()  # the map must not keep every opened file in memory
        return self._map_cache[key]

    def evaluated_scan(self, mf: MeasurementFile) -> DtScan | None:
        """Evaluation of a frequency scan with the setup parameters of this view."""
        entry = self._map_entry(mf)
        return None if entry is None else entry[0]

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
            entry = self._map_cache.get(id(mf))  # the others follow in small steps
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
                bi = self._band_index(scan, w.band_nm)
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
        item.setYRange(-0.6, max(5.4, len(files) - 0.4), padding=0)
        if self.mf in files:
            row = files.index(self.mf)
            item.addItem(
                pg.InfiniteLine(row, angle=0, pen=pen("#ff00ff", 1, dashed=True)), ignoreBounds=True
            )

    def _map_clicked(self, row: int, dt_ns: float = float("nan"), y: float = 0.0) -> None:
        """Open the scan of a row; a click on a bar chooses the strongest sweep in it."""
        if not 0 <= row < len(self._map_rows):
            return
        mf = self._map_rows[row]
        if mf not in self._files:
            return
        self.file.setCurrentIndex(self._files.index(mf))
        self._draw_map()
        entry = self._map_cache.get(id(mf))
        if entry is None or not np.isfinite(dt_ns):
            return
        scan, wins, _rng = entry
        nb = max(1, len(scan.bands))
        slot = int(np.clip((y - row + 0.4) / 0.8 * nb, 0, nb - 1))
        hits = [w for w in wins if w.start_ns - 0.5 <= dt_ns <= w.stop_ns + 0.5]
        hits.sort(key=lambda w: abs(slot - self._band_index(scan, w.band_nm)))
        if not hits:
            return
        band = scan.bands[self._band_index(scan, hits[0].band_nm)]
        k = band.strongest
        if k is None or scan.f0_hz is None:
            return
        dt = time_offset_ns(scan.f_hz, float(scan.f_hz[k]), scan.f0_hz)
        inside = (dt >= hits[0].start_ns) & (dt <= hits[0].stop_ns) & np.isfinite(band.peak_dbm)
        if inside.any():
            self.select_sweep(int(np.argmax(np.where(inside, band.peak_dbm, -np.inf))))

    @staticmethod
    def _band_index(scan: DtScan, nominal_nm: float) -> int:
        return next((i for i, b in enumerate(scan.bands) if b.nominal_nm == nominal_nm), 0)

    # ------------------------------------------------------------------ export
    def plot_widgets(self) -> list[Any]:
        """The plots that are switched on."""
        self.area.refresh()
        out = [w for k, w in self.widgets.items() if self.shows(k)]
        if self.heat_x.currentIndex() > 0:
            out = [self.lengths.heat_plot if w is self.p_heat else w for w in out]
        if self.shows("map"):
            out.insert(0, self.map_plot)
        return out

    def table(self) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        """One row per sweep: frequency, Δt and per band λ, level and lasing."""
        s, mf = self.scan, self.mf
        if s is None or mf is None:
            return [], {}
        points = {r["sweep"]: r for r in self.lengths.rows()}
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
                row[f"{g} CWL [nm]"] = float(self.centres[b.nominal_nm][k])
                row[f"{g} level [dBm]"] = float(b.peak_dbm[k])
                row[f"{g} lasing"] = bool(b.lasing[k])
            row.update({c: v for c, v in points.get(k + 1, {}).items() if c not in row})
            if self.marks.ranges:
                row["marked"] = self.marks.names(k)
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
        extra.update(self.lengths.parameters())
        extra.update({f"distance: {k}": v for k, v in self.area.distance.values().items()})
        for b in s.bands:
            extra[f"{b.nominal_nm:g} lasing threshold [dBm]"] = b.threshold_dbm
        return rows, extra
