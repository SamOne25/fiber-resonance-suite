"""Analysis tab (stage 7): views of the opened measurements, exports and notes.

The opened files and the selected sweeps come from the *Data* panel (shared by all views,
decision E6); files can also be dropped on this tab or opened from the *File browser*.
The analysis parameters are edited in the *Analysis parameters* panel and apply to every view.

Views (two rows of tabs):

* **FreqScan**, **ParamScan** (with the single spectra) - one measurement as tiles,
* **Compare** - Plot builder · Scan values · Trend / threshold · Compare files,
* **Tools** - View · Peak / line width · FBG finder · Hop / A-B comparison.

Only the visible view is recalculated; the others follow when shown.

Exports (toolbar and menu *Analysis*):

* **Results** - the table of the visible view as CSV (semicolon, decimal comma by default)
  or Excel, always with the analysis parameters (and those of the view) above the table or
  in their own sheet, optionally with the metadata of the sweeps (decisions B13, E11).
* **Raw data** - the measured curves of the selected sweeps (unchanged from the Data panel).
* **Reports** - many files at once (folder or opened files): PDF per measurement and tables.
* **Figure** - the plots of the visible view as PNG and PDF (Matplotlib, decision A4).
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QDragEnterEvent, QDropEvent
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QTabWidget,
    QTreeWidgetItemIterator,
    QVBoxLayout,
    QWidget,
)

from frsuite import __version__
from frsuite.apps.analyze import compute
from frsuite.apps.analyze.base import AnalysisPage, selected_files
from frsuite.apps.analyze.batch_dialog import BatchDialog
from frsuite.apps.analyze.calc_dialog import CalculationDialog
from frsuite.apps.analyze.compare_page import ComparePage
from frsuite.apps.analyze.compute import AnalysisParams, SweepRef
from frsuite.apps.analyze.dtscan_page import DtScanPage
from frsuite.apps.analyze.fbg_page import FbgPage
from frsuite.apps.analyze.hop_page import HopPage
from frsuite.apps.analyze.notes_dialog import EditNotesDialog
from frsuite.apps.analyze.panels import PanelPage
from frsuite.apps.analyze.params_panel import ParamsPanel
from frsuite.apps.analyze.peak_page import PeakPage
from frsuite.apps.analyze.plot_page import PlotPage
from frsuite.apps.analyze.sensor import SHOW_SENSORS
from frsuite.apps.analyze.sensor_page import SensorPage
from frsuite.apps.analyze.series_page import ParamScanPage
from frsuite.apps.analyze.sweeps_page import SweepsPage
from frsuite.apps.analyze.trend_page import TrendPage
from frsuite.apps.analyze.values_page import ScanValuesPage
from frsuite.apps.analyze.view_page import ViewPage
from frsuite.core.settings import Settings
from frsuite.gui_common.data_panel import DataPanel
from frsuite.gui_common.figure_export import export_figure
from frsuite.gui_common.theme import show_pressed
from frsuite.gui_common.tooltips import set_tip
from frsuite.io import MeasurementFile, open_measurement
from frsuite.io.export_csv import CsvFormat, export_metadata, export_results
from frsuite.io.notes import save_notes
from frsuite.io.range_kinds import KindList
from frsuite.io.saved_analysis import AnalysisStore

__all__ = ["AnalysisTab", "ResultsExportDialog", "export_parameters"]

log = logging.getLogger(__name__)


def export_parameters(
    params: AnalysisParams,
    view: str,
    extra: dict[str, Any],
    sel: Sequence[SweepRef],
) -> dict[str, Any]:
    """Everything written above an exported results table."""
    files = selected_files(sel)
    out: dict[str, Any] = {
        "export": f"Fiber Resonance Suite {__version__}, {datetime.now():%Y-%m-%d %H:%M:%S}",
        "view": view,
        "files": ", ".join(mf.name for mf in files),
        "sweeps": len(sel),
    }
    out.update(params.as_parameters())
    out.update(extra)
    return out


class ResultsExportDialog(QDialog):
    """Format of the results export."""

    def __init__(self, settings: Settings, n_rows: int, parent: QWidget | None = None) -> None:
        """Create the dialog."""
        super().__init__(parent)
        self.setWindowTitle("Export results")
        self.format = QComboBox()
        self.format.addItem("CSV (semicolon)", "csv")
        self.format.addItem("Excel (.xlsx)", "xlsx")
        self.decimal = QComboBox()
        self.decimal.addItem("Comma (1549,123) - German Excel", ",")
        self.decimal.addItem("Point (1549.123)", ".")
        self.decimal.setCurrentIndex(max(0, self.decimal.findData(settings.get("export.decimal"))))
        self.metadata = QCheckBox("Include the metadata of the sweeps")
        set_tip(self.metadata, "analysis.export_metadata")
        form = QFormLayout()
        form.addRow(QLabel(f"{n_rows} row(s); the analysis parameters are always included."))
        form.addRow("Format:", self.format)
        form.addRow("Decimal separator (CSV):", self.decimal)
        form.addRow(self.metadata)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(buttons)
        self.format.currentIndexChanged.connect(
            lambda: self.decimal.setEnabled(self.format.currentData() == "csv")
        )


class FigureDialog(QDialog):
    """Options of the figure export."""

    def __init__(self, parent: QWidget | None = None) -> None:
        """Create the dialog."""
        super().__init__(parent)
        self.setWindowTitle("Export figure")
        self.png = QCheckBox("PNG (300 dpi)")
        self.png.setChecked(True)
        self.pdf = QCheckBox("PDF (vector)")
        self.pdf.setChecked(True)
        self.svg = QCheckBox("SVG (vector)")
        self.width_cm = QDoubleSpinBox()
        self.width_cm.setRange(4, 60)
        self.width_cm.setValue(16)
        self.width_cm.setSuffix(" cm")
        form = QFormLayout()
        form.addRow(self.png)
        form.addRow(self.pdf)
        form.addRow(self.svg)
        form.addRow("Width:", self.width_cm)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(buttons)

    def formats(self) -> list[str]:
        """Chosen file formats."""
        return [
            f for f, b in (("png", self.png), ("pdf", self.pdf), ("svg", self.svg)) if b.isChecked()
        ]


class AnalysisTab(QWidget):
    """The analysis user interface (central tab)."""

    message = Signal(str, str)
    """(level, text) for the notification bar."""
    parameters_requested = Signal()
    """The panel *Analysis parameters* should open."""
    help_requested = Signal(str, str)
    """(document, anchor) to show in the help panel."""

    def __init__(
        self,
        settings: Settings,
        data_panel: DataPanel,
        params_panel: ParamsPanel,
        parent: QWidget | None = None,
    ) -> None:
        """Create the tab."""
        super().__init__(parent)
        self.setAcceptDrops(True)
        # the widest view must not set the width of the window on the other tabs
        self.setMinimumWidth(720)
        self.settings = settings
        self.data_panel = data_panel
        self.params_panel = params_panel

        open_btn = QPushButton("Open ...")
        set_tip(open_btn, "analysis.open")
        notes_btn = QPushButton("Notes ...")
        set_tip(notes_btn, "analysis.notes")
        res_btn = QPushButton("Export results ...")
        set_tip(res_btn, "analysis.export_results")
        raw_btn = QPushButton("Export raw data ...")
        set_tip(raw_btn, "analysis.export_raw")
        fig_btn = QPushButton("Export figure ...")
        params_btn = QPushButton("Parameters ...")
        set_tip(params_btn, "analysis.parameters")
        params_btn.clicked.connect(self.parameters_requested)
        batch_btn = QPushButton("Reports ...")
        set_tip(batch_btn, "analysis.batch")
        explain_btn = QPushButton("How was this calculated? ...")
        set_tip(explain_btn, "analysis.explain")
        set_tip(fig_btn, "analysis.export_figure")
        self.data_btn = QPushButton("Data")
        self.data_btn.setCheckable(True)
        show_pressed(self.data_btn)
        self.data_btn.setChecked(True)
        set_tip(self.data_btn, "analysis.data")
        self.status = QLabel()
        bar = QHBoxLayout()
        for b in (self.data_btn, open_btn, notes_btn, params_btn, explain_btn):
            bar.addWidget(b)
        bar.addWidget(self.status, 1)
        for b in (batch_btn, res_btn, raw_btn, fig_btn):
            bar.addWidget(b)

        cal_path = params_panel.path.with_name("calibrations.json") if params_panel.path else None
        self.sensors = SensorPage(self, cal_path) if SHOW_SENSORS else None
        self.store = AnalysisStore(self.notify)
        self.kinds = KindList(
            params_panel.path.with_name("range_kinds.json") if params_panel.path else None
        )
        self.dtscan = DtScanPage(self)
        self.plot_page = PlotPage(self)
        self.sweeps_page = SweepsPage(self)
        self.sweeps_page.builder_btn.clicked.connect(self._to_plot_builder)
        self.groups: list[tuple[str, list[AnalysisPage]]] = [
            ("", [self.dtscan]),
            ("", [ParamScanPage(self)]),
            (
                "Compare",
                [
                    self.sweeps_page,
                    self.plot_page,
                    ScanValuesPage(self, self.dtscan.evaluated_scan),
                    TrendPage(self),
                    ComparePage(self),
                ],
            ),
            (
                "Tools",
                [
                    ViewPage(self),
                    PeakPage(self),
                    FbgPage(self),
                    *([self.sensors] if self.sensors is not None else []),
                    HopPage(self),
                ],
            ),
        ]
        self.pages: list[AnalysisPage] = [p for _name, pages in self.groups for p in pages]
        self.tabs = QTabWidget()
        for name, pages in self.groups:
            if not name:
                self.tabs.addTab(pages[0], pages[0].title)
                continue
            inner = QTabWidget()
            for p in pages:
                inner.addTab(p, p.title)
            inner.currentChanged.connect(lambda _i: self.refresh_current())
            self.tabs.addTab(inner, name)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.addLayout(bar)
        lay.addWidget(self.tabs, 1)

        self._dirty: set[int] = set(range(len(self.pages)))
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(60)
        self._timer.timeout.connect(self.refresh_current)

        self.data_panel.compare_requested.connect(self.compare)
        open_btn.clicked.connect(self.data_panel._ask_files)
        notes_btn.clicked.connect(self.edit_notes)
        res_btn.clicked.connect(self.export_results_dialog)
        raw_btn.clicked.connect(self.data_panel.export_raw_dialog)
        fig_btn.clicked.connect(self.export_figure_dialog)
        explain_btn.clicked.connect(self.explain_dialog)
        batch_btn.clicked.connect(lambda: self.batch_dialog())
        self.tabs.currentChanged.connect(lambda _i: self.refresh_current())
        self.data_panel.tree.itemSelectionChanged.connect(self.invalidate)
        self.data_panel.files_changed.connect(self._files_changed)
        self.params_panel.changed.connect(lambda _p: self.invalidate())

    # ------------------------------------------------------------------ context
    @property
    def params(self) -> AnalysisParams:
        """Current analysis parameters."""
        return self.params_panel.params

    @property
    def decimal(self) -> str:
        """Decimal separator for copied numbers."""
        return str(self.settings.get("export.decimal"))

    def selection(self) -> list[SweepRef]:
        """Selected sweeps of the Data panel."""
        return self.data_panel.selection()

    def files(self) -> list[MeasurementFile]:
        """All opened files."""
        return list(self.data_panel.files)

    def select(self, refs: Sequence[SweepRef]) -> None:
        """Select sweeps in the Data panel."""
        wanted = {(id(mf), i) for mf, i in refs}
        index = {id(mf): k for k, mf in enumerate(self.data_panel.files)}
        tree = self.data_panel.tree
        tree.blockSignals(True)
        tree.clearSelection()
        first = None
        whole = set()  # all sweeps of a file: select the file, its list stays closed
        for k, opened in enumerate(self.data_panel.files):
            top = tree.topLevelItem(k)
            if (
                top is not None
                and opened.n_sweeps
                and all((id(opened), i) in wanted for i in range(opened.n_sweeps))
            ):
                top.setSelected(True)
                whole.add(k)
                first = first or top
        it = QTreeWidgetItemIterator(tree)
        while it.value():
            item = it.value()
            data = item.data(0, Qt.ItemDataRole.UserRole)
            if data is not None and data[1] is not None and int(data[0]) not in whole:
                fi, si = int(data[0]), int(data[1])
                mf = self.data_panel.files[fi] if fi < len(self.data_panel.files) else None
                if mf is not None and (id(mf), si) in wanted and index.get(id(mf)) == fi:
                    item.setSelected(True)
                    parent = item.parent()
                    if parent is not None:
                        parent.setExpanded(True)
                    first = first or item
            it += 1
        tree.blockSignals(False)
        if first is not None:
            tree.scrollToItem(first)
        tree.itemSelectionChanged.emit()

    def compare(self, refs: Sequence[SweepRef], kind: str | None = None) -> None:
        """Add sweeps to *Compare sweeps*; with ``kind`` the list is opened with these curves."""
        if not refs:
            return
        new = self.sweeps_page.add(refs, kind)
        if kind is not None:
            self.show_page(self.sweeps_page)
            return
        n = len(self.sweeps_page.entries)
        self.message.emit("success", f"{new} sweep(s) added, {n} in Compare > Compare sweeps")

    def _to_plot_builder(self) -> None:
        """Draw the ticked sweeps of *Compare sweeps* in the plot builder."""
        self.plot_page.take(
            self.sweeps_page.ticked_groups(), str(self.sweeps_page.kind.currentData())
        )
        self.show_page(self.plot_page)

    def show_help(self, doc: str, anchor: str = "") -> None:
        """Ask the main window to show a help topic."""
        self.help_requested.emit(doc, anchor)

    def explain_dialog(self) -> CalculationDialog:
        """Show "How was this calculated?" for the visible view."""
        self.refresh_current()
        dlg = CalculationDialog(self.current_page, self.show_help, self)
        dlg.setModal(False)
        dlg.show()
        return dlg

    def set_exclusion_range(self, rng: tuple[float, float] | None) -> None:
        """Exclusion zone drawn in the peak view."""
        self.params_panel.set_exclusion_range(rng)

    def set_params(self, params: AnalysisParams) -> None:
        """Use other analysis parameters in all views."""
        self.params_panel.set_params(params)

    def notify(self, level: str, text: str) -> None:
        """Show a message in the notification bar."""
        self.message.emit(level, text)

    # ------------------------------------------------------------------ refresh
    def invalidate(self) -> None:
        """Mark every view as outdated and redraw the visible one (debounced)."""
        self.store.keep_only(mf.path for mf in self.data_panel.files)
        self._dirty = set(range(len(self.pages)))
        self._timer.start()

    def refresh_current(self) -> None:
        """Recalculate the visible view if it is outdated."""
        k = self.pages.index(self.current_page)
        sel = self.selection()
        files = len(selected_files(sel))
        self.status.setText(
            f"{len(sel)} sweep(s) of {files} file(s) selected"
            if sel
            else "Select sweeps in the 'Data' panel"
        )
        if k in self._dirty:
            self._show_file_values(sel)
            self._dirty.discard(k)
            try:
                self.pages[k].refresh()
            except Exception as exc:  # a view must never take the program down
                log.exception("Analysis view '%s' failed", self.pages[k].title)
                self.message.emit("error", f"{self.pages[k].title}: {exc}")

    def _show_file_values(self, sel: Sequence[SweepRef]) -> None:
        """RBW and points of the first selected sweep in the parameters panel (*Auto*)."""
        rbw = points = span = None
        if sel:
            mf, i = sel[0]
            try:
                rbw, points = compute.osa_values(mf, i)
                sp = mf.sweep_spectrum(i)
                if sp is not None and np.isfinite(sp[:, 0]).any():
                    span = float(np.nanmax(sp[:, 0]) - np.nanmin(sp[:, 0]))
            except (OSError, ValueError) as exc:
                log.warning("Values of %s cannot be read: %s", mf.name, exc)
        self.params_panel.show_file_values(rbw, points, span)

    def save_layout(self) -> None:
        """Keep the arrangement of the tiles (when the window closes)."""
        for page in self.pages:
            if isinstance(page, PanelPage):
                page.save_layout()

    def _files_changed(self) -> None:
        open_ids = {id(mf) for mf in self.data_panel.files}
        for key in [k for k in compute._cache if k[0] not in open_ids]:
            del compute._cache[key]
        self.invalidate()

    @property
    def current_page(self) -> AnalysisPage:
        """The visible view."""
        w = self.tabs.currentWidget()
        page = w.currentWidget() if isinstance(w, QTabWidget) else w
        assert isinstance(page, AnalysisPage)
        return page

    def show_page(self, page: AnalysisPage | int) -> None:
        """Show a view (or its number in :attr:`pages`), also inside *Compare* or *Tools*."""
        target = self.pages[page] if isinstance(page, int) else page
        for k, (_name, pages) in enumerate(self.groups):
            if target in pages:
                inner = self.tabs.widget(k)
                if isinstance(inner, QTabWidget):
                    inner.setCurrentWidget(target)
                self.tabs.setCurrentIndex(k)
        self.refresh_current()

    # ------------------------------------------------------------------ drag & drop
    def dragEnterEvent(self, event: QDragEnterEvent) -> None:  # noqa: N802 - Qt API
        """Accept dropped files."""
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:  # noqa: N802 - Qt API
        """Open dropped files and folders (shared with the Data panel)."""
        self.data_panel.dropEvent(event)

    def open_paths(self, paths: Sequence[str | Path]) -> None:
        """Open files (file browser) and select their sweeps."""
        before = {id(mf) for mf in self.data_panel.files}
        errors = self.data_panel.open_paths(paths)
        for e in errors:
            self.message.emit("error", e)
        new = [mf for mf in self.data_panel.files if id(mf) not in before]
        if new:
            self.select([(mf, i) for mf in new for i in range(mf.n_sweeps)])

    # ------------------------------------------------------------------ notes
    def edit_notes(self) -> bool:
        """Edit the notes of the (first) selected file; returns True if saved."""
        files = selected_files(self.selection())
        if not files:
            QMessageBox.information(self, "Notes", "Please select a file or sweeps first.")
            return False
        mf = files[0]
        dlg = EditNotesDialog(mf, self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return False
        return self.save_notes(mf, dlg.result_edit())

    def save_notes(self, mf: MeasurementFile, edit: Any) -> bool:
        """Store edited notes and reload the file's metadata."""
        try:
            path = save_notes(mf.path, edit)
            fresh = open_measurement(mf.path)
        except (OSError, ValueError) as exc:
            QMessageBox.critical(self, "Notes", f"Saving failed: {exc}")
            return False
        self.data_panel.replace_file(mf, fresh)
        compute.clear_cache(mf)
        self.message.emit("success", f"Notes saved: {path.name}")
        log.info("Notes of %s saved in %s", mf.name, path)
        return True

    # ------------------------------------------------------------------ exports
    def export_results_dialog(self) -> list[Path]:
        """Export the table of the visible view with the analysis parameters."""
        page = self.current_page
        self.refresh_current()
        rows, _extra = page.table()
        if not rows:
            QMessageBox.information(
                self, "Export results", "The visible view has no results (select sweeps first)."
            )
            return []
        dlg = ResultsExportDialog(self.settings, len(rows), self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return []
        kind = str(dlg.format.currentData())
        sel = self.selection()
        stem = selected_files(sel)[0].name if sel else "results"
        default = f"{stem}_{page.title.split()[0].lower()}_results.{kind}"
        filt = "CSV (*.csv)" if kind == "csv" else "Excel (*.xlsx)"
        path, _ = QFileDialog.getSaveFileName(self, "Export results", default, filt)
        if not path:
            return []
        try:
            files = self.write_results(
                Path(path), kind, str(dlg.decimal.currentData()), dlg.metadata.isChecked()
            )
        except (OSError, ValueError, ImportError) as exc:
            QMessageBox.critical(self, "Export results", str(exc))
            return []
        QMessageBox.information(self, "Export results", "Saved:\n" + "\n".join(map(str, files)))
        return files

    def write_results(
        self, path: Path, kind: str = "csv", decimal: str = ",", metadata: bool = False
    ) -> list[Path]:
        """Write the results of the visible view (no dialogs); returns the files written."""
        page = self.current_page
        rows, extra = page.table()
        sel = self.selection()
        params = export_parameters(self.params, page.title, extra, sel)
        written: list[Path] = []
        if kind == "xlsx":
            from frsuite.io.export_xlsx import export_results_xlsx, metadata_rows

            written.append(
                export_results_xlsx(
                    path.with_suffix(".xlsx"),
                    rows,
                    params,
                    metadata_rows(sel) if metadata else None,
                )
            )
        else:
            fmt = CsvFormat(decimal=decimal)
            written.append(
                export_results(path.with_suffix(".csv"), rows, fmt=fmt, parameters=params)
            )
            if metadata:
                stem = path.with_suffix("")
                written.append(
                    export_metadata(stem.with_name(stem.name + "_metadata.csv"), sel, fmt=fmt)
                )
        log.info("Results exported: %s", ", ".join(map(str, written)))
        return written

    def batch_dialog(self, folder: Path | None = None) -> BatchDialog:
        """Evaluate a folder or the opened files: PDF reports and tables."""
        calibrations = self.sensors.calibrations if self.sensors is not None else []
        dlg = BatchDialog(self.settings, self.params, calibrations, self.files(), folder, self)
        dlg.open()
        return dlg

    def export_figure_dialog(self) -> list[Path]:
        """Save the plots of the visible view as PNG / PDF."""
        page = self.current_page
        self.refresh_current()
        plots = page.plot_widgets()
        if not plots:
            QMessageBox.information(self, "Export figure", "The visible view has no plot.")
            return []
        dlg = FigureDialog(self)
        if dlg.exec() != QDialog.DialogCode.Accepted or not dlg.formats():
            return []
        sel = self.selection()
        stem = selected_files(sel)[0].name if sel else "figure"
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Export figure",
            f"{stem}_{page.title.split()[0].lower()}",
            "Figures (*.png *.pdf)",
        )
        if not path:
            return []
        try:
            files = export_figure(plots, path, dlg.formats(), dlg.width_cm.value())
        except (OSError, ValueError) as exc:
            QMessageBox.critical(self, "Export figure", str(exc))
            return []
        QMessageBox.information(self, "Export figure", "Saved:\n" + "\n".join(map(str, files)))
        return files
