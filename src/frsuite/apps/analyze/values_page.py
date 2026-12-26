"""Scan values: frequencies, wavelengths and levels of many scans side by side.

One row per measurement and grating: frequency scans with the frequency of the strongest
sweep, f0, fiber length and the lasing range; parameter scans with the best value and the
first value with a line; single spectra with wavelength and level. The differences to a
reference measurement are added (same grating), and one column can be drawn over the scans.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from frsuite.analysis.freqscan_dt import DtScan, DtSettings
from frsuite.analysis.resonator import length_from_frequency
from frsuite.apps.analyze.base import AnalysisContext, AnalysisPage, ResultTable, selected_files
from frsuite.apps.analyze.compute import AnalysisParams, setting
from frsuite.apps.analyze.series import (
    LINE_DB,
    band_peaks,
    common_grid,
    is_frequency_scan,
    is_parameter_scan,
    line_overview,
    varied,
)
from frsuite.apps.analyze.tiles import band_color
from frsuite.gui_common.plot_help import add_plot_help
from frsuite.gui_common.plots import make_plot, pen
from frsuite.gui_common.tooltips import set_tip
from frsuite.io import MeasurementFile

__all__ = ["ScanValuesPage", "add_differences", "scan_rows", "series_rows"]

KINDS = ("All measurements", "Frequency scans", "Parameter scans", "Single spectra")
GRATING = "grating [nm]"
F_MAX = "f at maximum [Hz]"
DIFFERENCES: dict[str, tuple[str, float]] = {
    F_MAX: ("Δf [Hz]", 1.0),
    "f0 [Hz]": ("Δf0 [Hz]", 1.0),
    "L [m]": ("ΔL [m]", 1.0),
    "λ [nm]": ("Δλ [pm]", 1e3),
    "level [dBm]": ("Δlevel [dB]", 1.0),
}
"""Column -> name and factor of its difference to the reference measurement."""
TEXT_COLUMNS = ("measurement", "date", "kind", "varied")


def _common(mf: MeasurementFile, kind: str) -> dict[str, Any]:
    return {
        "measurement": mf.name,
        "date": mf.meta.started.strftime("%Y-%m-%d %H:%M") if mf.meta.started else "",
        "kind": kind,
    }


def _constant(mf: MeasurementFile, names: Sequence[str]) -> dict[str, Any]:
    """Supply voltage and pulse width, if they stay the same in the measurement."""
    out: dict[str, Any] = {}
    for group, key, unit, label in (
        ("manual", "supply_voltage", "V", "voltage [V]"),
        ("generator", "pulse_width", "ns", "pulse width [ns]"),
    ):
        v = setting(mf, 0, group, key, unit)
        if f"{group}.{key}" not in names and isinstance(v, int | float):
            out[label] = float(v)
    return out


def scan_rows(mf: MeasurementFile, scan: DtScan, params: AnalysisParams) -> list[dict[str, Any]]:
    """One row per grating of a frequency scan."""
    rows = []
    for b in scan.bands:
        k = b.strongest
        if k is None:
            k = int(np.nanargmax(b.peak_dbm)) if np.isfinite(b.peak_dbm).any() else None
        if k is None:
            continue
        f = float(scan.f_hz[k])
        f0 = f / scan.harmonic if scan.harmonic and np.isfinite(f) else None
        row = _common(mf, "FreqScan") | {
            GRATING: b.nominal_nm,
            F_MAX: f if np.isfinite(f) else None,
            "harmonic N": scan.harmonic,
            "f0 [Hz]": f0,
            "L [m]": None
            if f0 is None
            else float(length_from_frequency(f0, params.group_index, params.resonator_type)),
            "λ [nm]": float(b.peak_nm[k]),
            "level [dBm]": float(b.peak_dbm[k]),
            "lasing": bool(b.lasing[k]),
        }
        on = b.lasing & np.isfinite(scan.f_hz)
        if on.any():
            lo, hi = float(scan.f_hz[on].min()), float(scan.f_hz[on].max())
            row |= {
                "lasing from [Hz]": lo,
                "lasing to [Hz]": hi,
                "lasing range [Hz]": hi - lo,
                "lasing sweeps": int(on.sum()),
            }
        rows.append(row | _constant(mf, ()))
    return rows


def series_rows(mf: MeasurementFile) -> list[dict[str, Any]]:
    """One row per grating of a parameter scan or a single spectrum."""
    parameter = is_parameter_scan(mf)
    v = varied(mf)[0]
    lam, z = common_grid(mf)
    bands = band_peaks(mf, lam, z, DtSettings().band_half_nm)
    base = _common(mf, "ParamScan" if parameter else "Single spectrum")
    if parameter:
        base["varied"] = v.axis
    names = [p.name for p in varied(mf)]
    rows = []
    for b in bands:
        k = b.strongest
        if k is None:
            continue
        row = base | {
            GRATING: b.nominal_nm,
            "λ [nm]": float(b.nm[k]),
            "level [dBm]": float(b.dbm[k]),
            "line": bool(b.line[k]),
        }
        if parameter:
            row["best value"] = float(v.values[k])
            on = b.line & np.isfinite(v.values)
            if on.any():
                row["line from"] = float(v.values[on].min())
        f = setting(mf, k, "generator", "frequency", "Hz")
        if isinstance(f, int | float):
            row[F_MAX] = float(f)
        rows.append(row | _constant(mf, names))
    if not rows:  # no line: the highest point still says how high the background is
        lines = line_overview(mf)
        if np.isfinite(lines.level_dbm).any():
            k = int(np.nanargmax(lines.level_dbm))
            row = base | {"λ [nm]": float(lines.nm[k]), "level [dBm]": float(lines.level_dbm[k])}
            rows.append(row | {"line": False} | _constant(mf, names))
    return rows


def add_differences(
    rows: Sequence[dict[str, Any]], reference: str, half_nm: float
) -> list[dict[str, Any]]:
    """Add the differences to the same grating of the measurement ``reference``."""
    ref = [r for r in rows if r["measurement"] == reference and r.get(GRATING) is not None]
    out = []
    for r in rows:
        new = dict(r)
        g = r.get(GRATING)
        near = [q for q in ref if g is not None and abs(q[GRATING] - g) <= half_nm]
        if near:
            q = min(near, key=lambda e: abs(e[GRATING] - g))
            for column, (name, factor) in DIFFERENCES.items():
                a, b = r.get(column), q.get(column)
                if a is not None and b is not None:
                    new[name] = (a - b) * factor
        out.append(new)
    return out


def group_gratings(rows: Sequence[dict[str, Any]], half_nm: float) -> list[float]:
    """Mean wavelength of every grating over all measurements (sorted)."""
    values = sorted({float(r[GRATING]) for r in rows if r.get(GRATING) is not None})
    groups: list[list[float]] = []
    for v in values:
        if groups and v - groups[-1][0] <= half_nm:
            groups[-1].append(v)
        else:
            groups.append([v])
    return [float(np.mean(g)) for g in groups]


class ScanValuesPage(AnalysisPage):
    """Table and plot of the values of many scans."""

    title = "Scan values"
    explain_method = (
        "per measurement and grating the strongest sweep; differences to the same grating "
        "(within the band half width) of the reference measurement"
    )
    explain_formula = "f0 = f / N;  L = c₀ / (k·n_g·f0)"
    explain_doc = "freqscan"

    def __init__(
        self,
        ctx: AnalysisContext,
        scan_of: Callable[[MeasurementFile], DtScan | None],
        parent: QWidget | None = None,
    ) -> None:
        """Create the page; ``scan_of`` evaluates a frequency scan (as in the view FreqScan)."""
        super().__init__(ctx, parent)
        self.scan_of = scan_of
        self.kind = QComboBox()
        self.kind.addItems(list(KINDS))
        self.only_selected = QCheckBox("Only selected measurements")
        self.reference = QComboBox()
        self.reference.setMinimumContentsLength(20)
        self.column = QComboBox()
        self.column.setMinimumContentsLength(16)
        for w, key in (
            (self.kind, "values.kind"),
            (self.only_selected, "values.selected"),
            (self.reference, "values.reference"),
            (self.column, "values.column"),
        ):
            set_tip(w, key)
        bar = QHBoxLayout()
        bar.addWidget(QLabel("Show:"))
        bar.addWidget(self.kind)
        bar.addWidget(self.only_selected)
        bar.addStretch(1)
        bar.addWidget(QLabel("Differences to:"))
        bar.addWidget(self.reference)
        bar.addWidget(QLabel("Draw:"))
        bar.addWidget(self.column)
        self.results = ResultTable(ctx)
        self.plot = make_plot("", "")
        add_plot_help(self.plot, "Scan values")
        self.plot.addLegend(offset=(-10, 10))
        split = QSplitter(Qt.Orientation.Vertical)
        split.addWidget(self.results)
        split.addWidget(self.plot)
        split.setSizes([360, 320])
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.addLayout(bar)
        lay.addWidget(split, 1)
        self.rows: list[dict[str, Any]] = []
        self._first = True
        self._series: dict[int, tuple[MeasurementFile, list[dict[str, Any]]]] = {}
        self.kind.currentIndexChanged.connect(lambda _i: self.refresh())
        self.only_selected.toggled.connect(lambda _on: self.refresh())
        self.reference.currentIndexChanged.connect(lambda _i: self._show())
        self.column.currentIndexChanged.connect(lambda _i: self._draw())

    def _rows_of(self, mf: MeasurementFile) -> list[dict[str, Any]]:
        if is_frequency_scan(mf):
            scan = self.scan_of(mf)
            return [] if scan is None else scan_rows(mf, scan, self.ctx.params)
        hit = self._series.get(id(mf))
        if hit is None or hit[0] is not mf:
            loaded = mf.is_loaded
            hit = (mf, series_rows(mf))
            self._series[id(mf)] = hit
            if not loaded:
                mf.unload()
        return hit[1]

    def refresh(self) -> None:
        """Evaluate all measurements again."""
        only = self.only_selected.isChecked()
        files = selected_files(self.ctx.selection()) if only else self.ctx.files()
        if self._first and files:  # start with the frequency scans if there are any
            self._first = False
            if any(is_frequency_scan(mf) for mf in files):
                self.kind.blockSignals(True)
                self.kind.setCurrentIndex(1)
                self.kind.blockSignals(False)
        kind = self.kind.currentIndex()
        self.rows = []
        self._series = {k: v for k, v in self._series.items() if any(v[0] is f for f in files)}
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            for mf in sorted(
                files,
                key=lambda m: (m.meta.started.isoformat() if m.meta.started else "", m.name),
            ):
                if not mf.has("spectra"):
                    continue
                own = 1 if is_frequency_scan(mf) else 2 if is_parameter_scan(mf) else 3
                if kind in (0, own):
                    self.rows += self._rows_of(mf)
        finally:
            QApplication.restoreOverrideCursor()
        names = list(dict.fromkeys(str(r["measurement"]) for r in self.rows))
        keep = self.reference.currentText()
        self.reference.blockSignals(True)
        self.reference.clear()
        self.reference.addItems(names)
        self.reference.setCurrentIndex(max(0, self.reference.findText(keep)) if names else -1)
        self.reference.blockSignals(False)
        self._show()

    def shown_rows(self) -> list[dict[str, Any]]:
        """Rows with the differences to the reference."""
        half = DtSettings().band_half_nm
        return add_differences(self.rows, self.reference.currentText(), half)

    def _show(self) -> None:
        rows = self.shown_rows()
        columns = list(dict.fromkeys(k for r in rows for k in r))
        columns = [c for c in columns if any(r.get(c) not in (None, "") for r in rows)]
        # differences belong beside the values they are made from
        for column, (name, _factor) in DIFFERENCES.items():
            if name in columns and column in columns:
                columns.remove(name)
                columns.insert(columns.index(column) + 1, name)
        self.results.set_rows(rows, columns, digits=9)
        numeric = [
            c
            for c in columns
            if c not in TEXT_COLUMNS
            and any(
                isinstance(r.get(c), int | float) and not isinstance(r.get(c), bool) for r in rows
            )
        ]
        keep = self.column.currentText()
        self.column.blockSignals(True)
        self.column.clear()
        self.column.addItems(numeric)
        k = self.column.findText(keep)
        if k < 0:
            k = max(0, self.column.findText(F_MAX if F_MAX in numeric else "λ [nm]"))
        self.column.setCurrentIndex(k if numeric else -1)
        self.column.blockSignals(False)
        self._draw()

    def _draw(self) -> None:
        item = self.plot.getPlotItem()
        item.clear()
        item.legend.clear()
        column = self.column.currentText()
        rows = self.shown_rows()
        names = list(dict.fromkeys(str(r["measurement"]) for r in rows))
        item.setLabel("left", column)
        item.setTitle(None if rows else "Open measurements in the Data panel")
        # names below each other would overlap: show as many as fit
        step = max(1, int(np.ceil(len(names) / 10)))
        ticks = [(i, n) for i, n in enumerate(names) if i % step == 0]
        item.getAxis("bottom").setTicks([ticks])
        if not column:
            return
        half = DtSettings().band_half_nm
        gratings = group_gratings(rows, half)
        for g, lam in enumerate([*gratings, None]):
            x, y = [], []
            for r in rows:
                v, own = r.get(column), r.get(GRATING)
                if own is None:
                    mine = lam is None
                else:
                    mine = lam is not None and min(gratings, key=lambda q: abs(q - own)) == lam
                if mine and isinstance(v, int | float) and np.isfinite(v):
                    x.append(names.index(str(r["measurement"])))
                    y.append(float(v))
            if not x:
                continue
            color = "#8a8a8a" if lam is None else band_color(round(lam, 2), g)
            item.plot(
                np.array(x),
                np.array(y),
                pen=pen(color, 1.0),
                symbol="o",
                symbolSize=8,
                symbolBrush=pg.mkBrush(color),
                symbolPen=None,
                name="no line" if lam is None else f"{lam:.2f} nm",
            )
        item.setXRange(-0.5, max(0.5, len(names) - 0.5), padding=0)
        item.enableAutoRange(axis="y")

    # ------------------------------------------------------------------ export
    def plot_widgets(self) -> list[Any]:
        """The plot over the measurements."""
        return [self.plot] if self.rows else []

    def table(self) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        """The table as shown."""
        return self.shown_rows(), {
            "differences to": self.reference.currentText(),
            "line threshold above the background [dB]": LINE_DB,
        }
