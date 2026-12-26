"""Hop comparison (formerly A/B comparison, decision C4).

The sweeps of one file are grouped by generator frequency (multi-frequency hops, legacy
TimeScan files) or by their position (A, B, A, B … like the old A/B comparison of parameter
scans, with "swap A ↔ B"). Top: the spectra of one round, one curve per group. Bottom: a
value (peak wavelength by default) of every group over all rounds with the shown round
marked. Navigation with the slider, ◀ ▶ or "Play". Settings that differ between the groups
are listed.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QSpinBox,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from frsuite.analysis.series import HopGrouping
from frsuite.apps.analyze.base import AnalysisContext, AnalysisPage, selected_files
from frsuite.apps.analyze.compute import (
    QUANTITIES,
    column_name,
    evaluate,
    hop_groups,
    is_hop,
)
from frsuite.gui_common.plot_help import add_plot_help
from frsuite.gui_common.plots import SERIES_COLORS, make_plot, pen
from frsuite.gui_common.tooltips import set_tip
from frsuite.io import MeasurementFile

__all__ = ["HopPage", "differing_settings"]


def differing_settings(mf: MeasurementFile, indices: list[int]) -> list[str]:
    """Settings whose values differ between the given sweeps (``group.key: a / b``)."""
    recs = [mf.meta.sweeps[i] for i in indices if i < len(mf.meta.sweeps)]
    keys = sorted({(g, k) for r in recs for g, v in r.settings.items() for k in v})
    out = []
    for g, k in keys:
        vals = []
        for r in recs:
            q = r.get(g, k)
            vals.append(
                "–"
                if q is None or q.value is None
                else f"{q.value:g}"
                if isinstance(q.value, float)
                else str(q.value)
            )
        if len(set(vals)) > 1:
            out.append(f"{g}.{k}: {' / '.join(vals)}")
    return out


class HopPage(AnalysisPage):
    """Comparison of the groups of a hop (or alternating A/B) round by round."""

    title = "Hop / A-B comparison"
    explain_method = (
        "by frequency: each sweep goes to the nearest plan frequency (relative tolerance "
        "1e-6); by position: A, B, … in the order of the sweeps"
    )
    explain_doc = "series"

    def __init__(self, ctx: AnalysisContext, parent: QWidget | None = None) -> None:
        """Create the page."""
        super().__init__(ctx, parent)
        self.file = QComboBox()
        self.file.setMinimumContentsLength(28)
        self.by = QComboBox()
        self.by.addItem("by frequency", "frequency")
        self.by.addItem("by position (A, B, A, B …)", "position")
        self.n_groups = QSpinBox()
        self.n_groups.setRange(2, 6)
        self.swap = QCheckBox("Swap A ↔ B")
        self.skip = QSpinBox()
        self.skip.setRange(0, 100000)
        self.skip.setPrefix("skip ")
        self.skip.setSuffix(" rounds")
        self.value = QComboBox()
        for q in QUANTITIES.values():
            if not q.x_only:
                self.value.addItem(column_name(q), q.key)
        self.value.setCurrentIndex(self.value.findData("peak_nm"))
        self.linear = QCheckBox("Linear power")
        bar1 = QHBoxLayout()
        bar1.addWidget(QLabel("File:"))
        bar1.addWidget(self.file, 1)
        bar1.addWidget(QLabel("Groups:"))
        bar1.addWidget(self.by)
        bar1.addWidget(self.n_groups)
        bar1.addWidget(self.swap)
        bar1.addWidget(self.skip)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        prev_btn = QPushButton("◀")
        next_btn = QPushButton("▶")
        self.play = QPushButton("Play")
        self.play.setCheckable(True)
        self.round_label = QLabel()
        set_tip(self.file, "hopa.file")
        set_tip(self.by, "hopa.by")
        set_tip(self.n_groups, "hopa.n_groups")
        set_tip(self.swap, "hopa.swap")
        set_tip(self.skip, "hopa.skip")
        set_tip(self.value, "hopa.value")
        set_tip(self.linear, "hopa.linear")
        set_tip(self.slider, "hopa.slider")
        set_tip(prev_btn, "hopa.prev")
        set_tip(next_btn, "hopa.next")
        set_tip(self.play, "hopa.play")
        bar2 = QHBoxLayout()
        bar2.addWidget(prev_btn)
        bar2.addWidget(self.slider, 1)
        bar2.addWidget(next_btn)
        bar2.addWidget(self.play)
        bar2.addWidget(self.round_label)
        bar2.addWidget(QLabel("Value:"))
        bar2.addWidget(self.value)
        bar2.addWidget(self.linear)

        self.spec_plot = make_plot("Wavelength [nm]", "Power [dBm]")
        add_plot_help(self.spec_plot, "Spectra of one round (Hop)")
        self.spec_plot.addLegend(offset=(-10, 10))
        self.trend_plot = make_plot("Round", "")
        add_plot_help(self.trend_plot, "Value over the rounds (Hop)")
        self.trend_plot.addLegend(offset=(10, 10))
        self.diff = QLabel()
        self.diff.setWordWrap(True)
        split = QSplitter(Qt.Orientation.Vertical)
        split.addWidget(self.spec_plot)
        split.addWidget(self.trend_plot)
        split.setSizes([450, 300])
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.addLayout(bar1)
        lay.addLayout(bar2)
        lay.addWidget(split, 1)
        lay.addWidget(self.diff)

        self.mf: MeasurementFile | None = None
        self.names: list[str] = []
        self.grouping: HopGrouping | None = None
        self.rounds: list[dict[int, int]] = []
        self._files: list[MeasurementFile] = []
        self._warning = ""
        self.cursor: Any = None
        self.timer = QTimer(self)
        self.timer.setInterval(400)
        self.timer.timeout.connect(lambda: self.step(+1, wrap=True))

        self.file.currentIndexChanged.connect(self._file_changed)
        for c in (self.by, self.value):
            c.currentIndexChanged.connect(self._regroup)
        for s in (self.n_groups, self.skip):
            s.valueChanged.connect(self._regroup)
        self.swap.toggled.connect(self._regroup)
        self.linear.toggled.connect(self._draw_round)
        self.slider.valueChanged.connect(self._draw_round)
        prev_btn.clicked.connect(lambda: self.step(-1))
        next_btn.clicked.connect(lambda: self.step(+1))
        self.play.toggled.connect(self._toggle_play)

    # ------------------------------------------------------------------ data
    def refresh(self) -> None:
        """Offer the files of the selection; regroup the chosen one."""
        files = selected_files(self.ctx.selection()) or self.ctx.files()
        files = [mf for mf in files if mf.n_sweeps >= 2]
        current = self.mf
        self._files = files
        self.file.blockSignals(True)
        self.file.clear()
        for mf in files:
            self.file.addItem(f"{mf.name} ({mf.meta.mode.value}, {mf.n_sweeps} sweeps)")
        idx = next((k for k, mf in enumerate(files) if mf is current), 0)
        self.file.setCurrentIndex(idx if files else -1)
        self.file.blockSignals(False)
        new = files[idx] if files else None
        if new is not current:
            self.mf = new
            self._default_grouping()
        self._regroup()

    def _file_changed(self, k: int) -> None:
        self.mf = self._files[k] if 0 <= k < len(self._files) else None
        self._default_grouping()
        self._regroup()

    def _default_grouping(self) -> None:
        if self.mf is None:
            return
        self.by.blockSignals(True)
        self.by.setCurrentIndex(0 if is_hop(self.mf) else 1)
        self.by.blockSignals(False)

    def _regroup(self) -> None:
        self.names, self.grouping, self.rounds = [], None, []
        by = str(self.by.currentData())
        self.n_groups.setEnabled(by == "position")
        self.swap.setEnabled(by == "position" and self.n_groups.value() == 2)
        msg = ""
        if self.mf is not None:
            try:
                self.names, self.grouping = hop_groups(
                    self.mf, by, self.n_groups.value(), self.swap.isChecked()
                )
            except ValueError as exc:
                msg = str(exc)
        if self.grouping is not None:
            by_round: dict[int, dict[int, int]] = {}
            for i, (g, r) in enumerate(
                zip(self.grouping.group, self.grouping.round_index, strict=True)
            ):
                if g >= 0:
                    by_round.setdefault(r, {}).setdefault(g, i)
            self.rounds = [by_round[r] for r in sorted(by_round)][self.skip.value() :]
            n_all = self.mf.n_sweeps if self.mf else 0
            k = len(self.names)
            if by == "position" and n_all % k:
                msg = f"{n_all} sweeps are not a multiple of {k}: the last round is incomplete"
            msg = " | ".join([*self.grouping.warnings, msg] if msg else self.grouping.warnings)
        self.slider.blockSignals(True)
        self.slider.setRange(0, max(0, len(self.rounds) - 1))
        self.slider.setValue(min(self.slider.value(), max(0, len(self.rounds) - 1)))
        self.slider.blockSignals(False)
        self._warning = msg
        self._draw_trend()
        self._draw_round()

    # ------------------------------------------------------------------ drawing
    def _draw_trend(self) -> None:
        item = self.trend_plot.getPlotItem()
        item.clear()
        self.cursor = None
        if item.legend is not None:
            item.legend.clear()
        q = QUANTITIES[str(self.value.currentData())]
        item.setLabel("left", column_name(q))
        item.setLabel("bottom", "Round")
        if self.mf is None or not self.rounds:
            return
        params = self.ctx.params
        for g, name in enumerate(self.names):
            xs, ys = [], []
            for r, members in enumerate(self.rounds):
                if g in members:
                    v = q.get(evaluate(self.mf, members[g], params))
                    if v is not None:
                        xs.append(r + 1 + self.skip.value())
                        ys.append(v)
            color = SERIES_COLORS[g % len(SERIES_COLORS)]
            item.plot(
                xs,
                ys,
                pen=pen(color, 1.0),
                symbol="o",
                symbolSize=5,
                symbolBrush=pg.mkBrush(color),
                symbolPen=None,
                name=name,
            )
        self.cursor = pg.InfiniteLine(1, angle=90, pen=pen("#7f7f7f", 1, True))
        item.addItem(self.cursor)

    def _draw_round(self) -> None:
        item = self.spec_plot.getPlotItem()
        item.clear()
        if item.legend is not None:
            item.legend.clear()
        linear = self.linear.isChecked()
        item.setLabel("left", "Power [nW]" if linear else "Power [dBm]")
        if self.mf is None or not self.rounds:
            item.setTitle(
                "Select a file with at least two sweeps"
                if self.mf is None
                else f"Cannot group the sweeps: {self._warning}"
            )
            self.round_label.setText("")
            self.diff.setText("")
            return
        item.setTitle(None)
        r = self.slider.value()
        members = self.rounds[r]
        params = self.ctx.params
        for g, i in sorted(members.items()):
            s = self.mf.sweep_spectrum(i)
            if s is None:
                continue
            color = SERIES_COLORS[g % len(SERIES_COLORS)]
            y = s[:, 2] * 1e6 if linear else s[:, 1]
            ev = evaluate(self.mf, i, params)
            label = f"{self.names[g]}: sweep {i + 1}"
            if ev.spectrum is not None:
                label += f", {ev.spectrum.peak.wavelength_nm:.4f} nm"
            item.plot(s[:, 0], y, pen=pen(color, 1.3), name=label)
        number = r + 1 + self.skip.value()
        self.round_label.setText(f"round {number} of {len(self.rounds) + self.skip.value()}")
        if self.cursor is not None:
            self.cursor.setValue(number)
        diff = differing_settings(self.mf, list(members.values()))
        text = ("Different between the groups: " + "; ".join(diff)) if diff else ""
        if self._warning:
            text += ("\n" if text else "") + "⚠ " + self._warning
        self.diff.setText(text)

    def step(self, delta: int, wrap: bool = False) -> None:
        """Show the previous/next round."""
        n = len(self.rounds)
        if n == 0:
            return
        v = self.slider.value() + delta
        self.slider.setValue(v % n if wrap else int(np.clip(v, 0, n - 1)))

    def _toggle_play(self, on: bool) -> None:
        self.play.setText("Stop" if on else "Play")
        if on:
            self.timer.start()
        else:
            self.timer.stop()

    # ------------------------------------------------------------------ export
    def plot_widgets(self) -> list[Any]:
        """Spectra of the round and the value over all rounds."""
        return [self.spec_plot, self.trend_plot]

    def table(self) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        """One row per round with the value of every group."""
        if self.mf is None:
            return [], {}
        params = self.ctx.params
        q = QUANTITIES[str(self.value.currentData())]
        rows = []
        for r, members in enumerate(self.rounds):
            row: dict[str, Any] = {"file": self.mf.name, "round": r + 1 + self.skip.value()}
            for g, name in enumerate(self.names):
                i = members.get(g)
                row[f"{name}: sweep"] = None if i is None else i + 1
                row[f"{name}: {column_name(q)}"] = (
                    None if i is None else q.get(evaluate(self.mf, i, params))
                )
            rows.append(row)
        extra = {
            "grouping": self.by.currentText(),
            "groups": ", ".join(self.names),
            "A and B swapped": self.swap.isChecked(),
            "skipped rounds": self.skip.value(),
        }
        return rows, extra
