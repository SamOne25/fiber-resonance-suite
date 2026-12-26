"""Comparison of several files: spectra on top of each other and a side-by-side table.

Each file contributes its selected sweeps: every sweep, the first one, or the mean of the
sweeps (averaged in mW, shown in dBm). Spectra can be normalised to their peak and shifted so
that the peaks lie on top of each other. The table puts the files side by side: key results
(mean and standard deviation over the selected sweeps), the measurement information and all
settings; rows whose values differ are marked, and "Only differences" hides the others.
"""

from __future__ import annotations

from typing import Any

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from frsuite.apps.analyze.base import AnalysisContext, AnalysisPage, ResultTable, fmt
from frsuite.apps.analyze.compute import QUANTITIES, column_name, evaluate
from frsuite.gui_common.plot_help import add_plot_help
from frsuite.gui_common.plots import SERIES_COLORS, make_plot, pen
from frsuite.gui_common.tooltips import set_tip
from frsuite.io import MeasurementFile

__all__ = ["ComparePage", "mean_spectrum"]

SUMMARY_KEYS = ("peak_nm", "peak_dbm", "snr_db", "width_pm", "p_total_mw", "p_line_mw")


def mean_spectrum(spectra: list[np.ndarray | None]) -> np.ndarray | None:
    """Mean of spectra (in mW) on the wavelength axis of the first one; columns nm, dBm, mW."""
    usable = [s for s in spectra if s is not None and s.shape[0] > 1]
    if not usable:
        return None
    x = usable[0][:, 0]
    acc = np.zeros_like(x)
    for s in usable:
        order = np.argsort(s[:, 0])
        acc += np.interp(x, s[order, 0], s[order, 2], left=np.nan, right=np.nan)
    mw = acc / len(usable)
    with np.errstate(divide="ignore", invalid="ignore"):
        dbm = 10 * np.log10(mw)
    return np.column_stack([x, dbm, mw])


class ComparePage(AnalysisPage):
    """Several files side by side."""

    title = "Compare files"
    explain_method = (
        "mean: the selected sweeps of a file are averaged in mW on the wavelength axis of the "
        "first sweep (linear interpolation) and converted back to dBm"
    )
    explain_formula = "P_mean(λ) = (1/N)·Σ P_i(λ) [mW];  P[dBm] = 10·log10(P[mW])"

    def __init__(self, ctx: AnalysisContext, parent: QWidget | None = None) -> None:
        """Create the page."""
        super().__init__(ctx, parent)
        self.mode = QComboBox()
        self.mode.addItem("Mean of the selected sweeps per file", "mean")
        self.mode.addItem("First selected sweep per file", "first")
        self.mode.addItem("Every selected sweep", "all")
        self.normalize = QCheckBox("Peak = 0 dB")
        self.align = QCheckBox("Peaks on top of each other (Δλ)")
        self.only_diff = QCheckBox("Only differences")
        set_tip(self.mode, "cmp.mode")
        set_tip(self.normalize, "cmp.normalize")
        set_tip(self.align, "cmp.align")
        set_tip(self.only_diff, "cmp.only_diff")
        bar = QHBoxLayout()
        bar.addWidget(QLabel("Curves:"))
        bar.addWidget(self.mode)
        bar.addWidget(self.normalize)
        bar.addWidget(self.align)
        bar.addStretch(1)
        bar.addWidget(self.only_diff)
        self.plot = make_plot("Wavelength [nm]", "Power [dBm]")
        add_plot_help(self.plot, "Compare files")
        self.plot.addLegend(offset=(-10, 10))
        self.results = ResultTable(ctx)
        split = QSplitter(Qt.Orientation.Vertical)
        split.addWidget(self.plot)
        split.addWidget(self.results)
        split.setSizes([450, 330])
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.addLayout(bar)
        lay.addWidget(split, 1)
        self.mode.currentIndexChanged.connect(self.refresh)
        for b in (self.normalize, self.align, self.only_diff):
            b.toggled.connect(self.refresh)

    def _by_file(self) -> list[tuple[MeasurementFile, list[int]]]:
        out: list[tuple[MeasurementFile, list[int]]] = []
        for mf, i in self.ctx.selection():
            for f, idx in out:
                if f is mf:
                    idx.append(i)
                    break
            else:
                out.append((mf, [i]))
        return out

    def refresh(self) -> None:
        """Redraw the curves and rebuild the table."""
        groups = self._by_file()
        item = self.plot.getPlotItem()
        item.clear()
        if item.legend is not None:
            item.legend.clear()
        mode = str(self.mode.currentData())
        norm, align = self.normalize.isChecked(), self.align.isChecked()
        item.setLabel("left", "Relative power [dB]" if norm else "Power [dBm]")
        item.setLabel(
            "bottom", "Wavelength offset from the peak [nm]" if align else "Wavelength [nm]"
        )
        if not groups:
            item.setTitle("Select sweeps of several files in the 'Data' panel")
        elif len(groups) == 1:
            item.setTitle("Only one file selected - select sweeps of further files to compare")
        else:
            item.setTitle(None)
        k = 0
        for f_idx, (mf, idx) in enumerate(groups):
            curves: list[tuple[str, np.ndarray | None]] = []
            if mode == "mean":
                curves.append(
                    (
                        f"{mf.name} (mean of {len(idx)})" if len(idx) > 1 else mf.name,
                        mean_spectrum([mf.sweep_spectrum(i) for i in idx]),
                    )
                )
            elif mode == "first":
                curves.append((f"{mf.name} #{idx[0] + 1}", mf.sweep_spectrum(idx[0])))
            else:
                curves += [(f"{mf.name} #{i + 1}", mf.sweep_spectrum(i)) for i in idx[:20]]
            for name, s in curves:
                if s is None or s.shape[0] < 2:
                    continue
                x, y = s[:, 0].copy(), s[:, 1].copy()
                ok = np.isfinite(y)
                if not ok.any():
                    continue
                j = int(np.nanargmax(np.where(ok, y, -np.inf)))
                if align:
                    x = x - x[j]
                if norm:
                    y = y - y[j]
                color = SERIES_COLORS[(f_idx if mode != "all" else k) % len(SERIES_COLORS)]
                item.plot(x, y, pen=pen(color, 1.3), name=name if k < 12 else None)
                k += 1
        rows, warn = self._table(groups)
        self.results.set_rows(rows, warn=warn)

    def _table(
        self, groups: list[tuple[MeasurementFile, list[int]]]
    ) -> tuple[list[dict[str, Any]], list[bool]]:
        if not groups:
            return [], []
        params = self.ctx.params
        names = [mf.name for mf, _ in groups]
        rows: list[dict[str, Any]] = []

        def add(item: str, values: list[Any]) -> None:
            row: dict[str, Any] = {"": item}
            for n, v in zip(names, values, strict=True):
                row[n] = v
            rows.append(row)

        add("mode", [mf.meta.mode.value for mf, _ in groups])
        add("format", [mf.format for mf, _ in groups])
        add("started", [str(mf.meta.started or "") for mf, _ in groups])
        add("selected sweeps", [len(idx) for _, idx in groups])
        add("notes", [mf.meta.notes for mf, _ in groups])
        add("keywords", [", ".join(mf.meta.tags) for mf, _ in groups])
        add("demo", [mf.meta.demo for mf, _ in groups])
        for key in SUMMARY_KEYS:
            q = QUANTITIES[key]
            means, stds = [], []
            for mf, idx in groups:
                vals = [q.get(evaluate(mf, i, params)) for i in idx]
                arr = np.array([v for v in vals if v is not None], dtype=float)
                means.append(float(np.mean(arr)) if arr.size else None)
                stds.append(float(np.std(arr, ddof=1)) if arr.size > 1 else None)
            add(f"{column_name(q)} mean", means)
            add(f"{column_name(q)} std", stds)
        setup_keys = sorted({k for mf, _ in groups for k in mf.meta.setup})
        for key in setup_keys:
            svals: list[Any] = []
            for mf, _ in groups:
                sq = mf.meta.setup.get(key)
                svals.append(None if sq is None else _qtext(sq.value, sq.unit))
            add(f"setup.{key}", svals)
        keys = sorted(
            {
                (g, k)
                for mf, idx in groups
                if idx and idx[0] < len(mf.meta.sweeps)
                for g, v in mf.meta.sweeps[idx[0]].settings.items()
                for k in v
            }
        )
        for g, key in keys:
            gvals: list[Any] = []
            for mf, idx in groups:
                rec = mf.meta.sweeps[idx[0]] if idx and idx[0] < len(mf.meta.sweeps) else None
                gq = rec.get(g, key) if rec is not None else None
                gvals.append(None if gq is None else _qtext(gq.value, gq.unit))
            add(f"{g}.{key}", gvals)
        warn = []
        out = []
        for r in rows:
            texts = [fmt(r[n]) for n in names]
            differs = len(set(texts)) > 1
            if self.only_diff.isChecked() and not differs and len(names) > 1:
                continue
            out.append(r)
            warn.append(differs and len(names) > 1)
        return out, warn

    def plot_widgets(self) -> list[Any]:
        """The overlay plot."""
        return [self.plot]

    def table(self) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        """The side-by-side table."""
        return self.results.rows, {
            "curves": self.mode.currentText(),
            "normalised to the peak": self.normalize.isChecked(),
            "peaks aligned": self.align.isChecked(),
        }


def _qtext(value: Any, unit: str) -> Any:
    if isinstance(value, int | float) and not isinstance(value, bool):
        return f"{fmt(value, 8)} {unit}".strip()
    return f"{value} {unit}".strip() if value is not None else None
