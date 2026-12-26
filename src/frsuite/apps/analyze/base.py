"""Shared parts of the analysis views: page base class, context and result table."""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any, Protocol

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QGuiApplication, QKeySequence
from PySide6.QtWidgets import QAbstractItemView, QTableWidget, QTableWidgetItem, QWidget

from frsuite.apps.analyze.compute import AnalysisParams, SweepRef
from frsuite.apps.analyze.explain import Explanation
from frsuite.gui_common.plot_help import plot_topics
from frsuite.io import MeasurementFile
from frsuite.io.range_kinds import KindList
from frsuite.io.saved_analysis import AnalysisStore

__all__ = ["AnalysisContext", "AnalysisPage", "ResultTable", "fmt", "selected_files"]


class AnalysisContext(Protocol):
    """What a page needs from the analysis tab."""

    @property
    def params(self) -> AnalysisParams:
        """Current analysis parameters."""
        ...

    def selection(self) -> list[SweepRef]:
        """Selected sweeps (Data panel)."""
        ...

    def files(self) -> list[MeasurementFile]:
        """All opened files."""
        ...

    def select(self, refs: Sequence[SweepRef]) -> None:
        """Select sweeps in the Data panel."""
        ...

    def set_exclusion_range(self, rng: tuple[float, float] | None) -> None:
        """Exclusion zone drawn with the mouse."""
        ...

    @property
    def store(self) -> AnalysisStore:
        """Marks and settings stored beside the measurements."""
        ...

    @property
    def kinds(self) -> KindList:
        """Categories of marked ranges."""
        ...

    def set_params(self, params: AnalysisParams) -> None:
        """Use other analysis parameters (in all views)."""
        ...

    def notify(self, level: str, text: str) -> None:
        """Show a message (``info``, ``success``, ``warning`` or ``error``)."""
        ...

    @property
    def decimal(self) -> str:
        """Decimal separator for copied numbers."""
        ...

    def compare(self, refs: Sequence[SweepRef], kind: str | None = None) -> None:
        """Add sweeps to *Compare sweeps*; with ``kind`` the list is opened with these curves."""
        ...

    def show_help(self, doc: str, anchor: str = "") -> None:
        """Open a help topic (``doc`` = file in docs/, ``anchor`` = heading slug)."""
        ...


def selected_files(sel: Sequence[SweepRef]) -> list[MeasurementFile]:
    """Files with at least one selected sweep, in selection order."""
    out: list[MeasurementFile] = []
    for mf, _ in sel:
        if all(mf is not o for o in out):
            out.append(mf)
    return out


def fmt(value: Any, digits: int = 6) -> str:
    """Short text for a table cell."""
    if value is None:
        return "–"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, int | np.integer):
        return str(value)
    if isinstance(value, float | np.floating):
        v = float(value)
        if not math.isfinite(v):
            return "–"
        if v != 0 and (abs(v) >= 1e7 or abs(v) < 1e-3):
            return f"{v:.{max(1, digits - 2)}e}"
        return f"{v:.{digits}g}"
    return str(value)


class AnalysisPage(QWidget):
    """Base class of the views in the analysis tab.

    Subclasses implement :meth:`refresh` (recompute and redraw from the context),
    :meth:`plot_widgets` (plots for the figure export) and :meth:`table` (rows and
    extra parameters for the results export).
    """

    title = ""
    explain_method = ""
    """Method of the view for "How was this calculated?" (empty: only the sweeps)."""
    explain_formula = ""
    """Formula of the view."""
    explain_doc = ""
    """Chapter of the calculation reference (key of ``explain.DOC_CHAPTERS``)."""
    extra_topics: tuple[str, ...] = ()
    """Sections of ``docs/plots.md`` about tables (plots have a "?" button)."""

    def __init__(self, ctx: AnalysisContext, parent: QWidget | None = None) -> None:
        """Create the page."""
        super().__init__(parent)
        self.ctx = ctx

    def help_topics(self) -> list[str]:
        """Sections of ``docs/plots.md`` about the plots and tables of this view."""
        return [*plot_topics(self), *self.extra_topics]

    def refresh(self) -> None:
        """Recompute and redraw."""

    def plot_widgets(self) -> list[Any]:
        """Visible plots for the figure export."""
        return []

    def table(self) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        """Rows of the results export and parameters specific to this view."""
        return [], {}

    def explain_view(self) -> list[Explanation]:
        """Calculation of the view itself (parameters of the view, fits ...)."""
        if not (self.explain_method or self.explain_formula):
            return []
        _rows, extra = self.table()
        return [
            Explanation(
                f"View '{self.title}'",
                self.explain_method,
                self.explain_formula,
                params=dict(extra),
                doc=self.explain_doc,
            )
        ]


class ResultTable(QTableWidget):
    """Read-only table; Ctrl+C copies the selected cells (tab separated, for Excel)."""

    def __init__(self, ctx: AnalysisContext | None = None, parent: QWidget | None = None) -> None:
        """Create the table."""
        super().__init__(parent)
        self.ctx = ctx
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectItems)
        self.verticalHeader().setVisible(False)
        self.rows: list[dict[str, Any]] = []
        copy = QAction("Copy", self)
        copy.setShortcut(QKeySequence.StandardKey.Copy)
        copy.triggered.connect(self.copy_selection)
        self.addAction(copy)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.ActionsContextMenu)

    def set_rows(
        self,
        rows: list[dict[str, Any]],
        columns: Sequence[str] | None = None,
        warn: Sequence[bool] | None = None,
        digits: int = 6,
    ) -> None:
        """Show rows (dictionaries); ``warn`` marks rows in orange."""
        self.rows = rows
        if columns is None:
            seen: dict[str, None] = {}
            for rw in rows:
                for k in rw:
                    seen.setdefault(k, None)
            columns = list(seen)
        self.setSortingEnabled(False)
        self.clear()
        self.setColumnCount(len(columns))
        self.setHorizontalHeaderLabels(list(columns))
        self.setRowCount(len(rows))
        for r, row in enumerate(rows):
            for c, key in enumerate(columns):
                v = row.get(key)
                item = QTableWidgetItem(fmt(v, digits))
                item.setData(Qt.ItemDataRole.UserRole, v)
                if isinstance(v, int | float) and not isinstance(v, bool):
                    item.setTextAlignment(
                        Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
                    )
                if warn is not None and r < len(warn) and warn[r]:
                    item.setForeground(Qt.GlobalColor.darkYellow)
                self.setItem(r, c, item)
        self.resizeColumnsToContents()
        for c in range(self.columnCount()):
            self.setColumnWidth(c, min(self.columnWidth(c), 260))

    def copy_selection(self) -> str:
        """Copy the selected cells (full precision) to the clipboard; returns the text."""
        ranges = self.selectedRanges()
        if not ranges:
            return ""
        dec = self.ctx.decimal if self.ctx is not None else "."
        rg = ranges[0]
        lines = []
        if rg.topRow() == 0 and rg.bottomRow() == self.rowCount() - 1:
            lines.append(
                "\t".join(
                    (h.text() if (h := self.horizontalHeaderItem(c)) is not None else "")
                    for c in range(rg.leftColumn(), rg.rightColumn() + 1)
                )
            )
        for r in range(rg.topRow(), rg.bottomRow() + 1):
            cells = []
            for c in range(rg.leftColumn(), rg.rightColumn() + 1):
                item = self.item(r, c)
                v = item.data(Qt.ItemDataRole.UserRole) if item is not None else None
                if isinstance(v, float):
                    cells.append(repr(v).replace(".", dec) if math.isfinite(v) else "")
                else:
                    cells.append("" if v is None else str(v))
            lines.append("\t".join(cells))
        text = "\n".join(lines)
        QGuiApplication.clipboard().setText(text)
        return text
