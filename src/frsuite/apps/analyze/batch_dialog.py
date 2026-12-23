"""Dialog for the evaluation of a folder (:mod:`frsuite.apps.analyze.batch`)."""

from __future__ import annotations

import logging
import threading
from collections.abc import Sequence
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from frsuite.analysis.sensing import Calibration
from frsuite.apps.analyze.batch import (
    BatchOptions,
    BatchResult,
    FileResult,
    find_measurements,
    run_batch,
)
from frsuite.apps.analyze.compute import AnalysisParams
from frsuite.core.settings import Settings
from frsuite.gui_common.tooltips import label_tips, set_tip
from frsuite.gui_common.worker import run_async
from frsuite.io import MeasurementFile

__all__ = ["BatchDialog"]

log = logging.getLogger(__name__)

REPORT_FOLDER = "reports"
STATE_TEXT = {"ok": "✓ done", "skipped": "– skipped", "failed": "✗ failed"}


class _Progress(QObject):
    """Carries the progress from the worker thread to the GUI thread."""

    step = Signal(int, object)


class BatchDialog(QDialog):
    """Choose files and output, evaluate them in the background and show the outcome."""

    finished_run = Signal(object)
    """The :class:`BatchResult` (also after a stop)."""

    def __init__(
        self,
        settings: Settings,
        params: AnalysisParams,
        calibrations: Sequence[Calibration],
        opened: Sequence[MeasurementFile],
        folder: Path | None = None,
        parent: QWidget | None = None,
    ) -> None:
        """Create the dialog; ``folder`` defaults to the measurement folder of the settings."""
        super().__init__(parent)
        self.setWindowTitle("Reports for many measurements")
        self.resize(820, 620)
        self.params = AnalysisParams.from_dict(params.to_dict())
        self.calibrations = list(calibrations)
        self.opened = [mf.path for mf in opened]
        self.decimal = str(settings.get("export.decimal"))
        self.running = False
        self._cancel = threading.Event()
        self._row_of: list[int] = []

        self.source = QComboBox()
        self.source.addItem("Folder", "folder")
        self.source.addItem(f"Opened files ({len(self.opened)})", "opened")
        set_tip(self.source, "batch.source")
        self.folder = QLineEdit(str(folder or settings.get("general.data_dir")))
        set_tip(self.folder, "batch.folder")
        self.choose = QPushButton("Choose ...")
        self.recursive = QCheckBox("Include subfolders")
        self.recursive.setChecked(True)
        set_tip(self.recursive, "batch.recursive")
        self.out = QLineEdit()
        set_tip(self.out, "batch.out")
        self.choose_out = QPushButton("Choose ...")
        self.pdf = QCheckBox("PDF report per measurement")
        self.pdf.setChecked(True)
        set_tip(self.pdf, "batch.pdf")
        self.tables = QComboBox()
        for text, key in (("CSV", "csv"), ("Excel (.xlsx)", "xlsx"), ("None", "")):
            self.tables.addItem(text, key)
        set_tip(self.tables, "batch.tables")
        form = QFormLayout()
        form.addRow("Evaluate:", self.source)
        form.addRow("Folder:", _row(self.folder, self.choose))
        form.addRow("", self.recursive)
        form.addRow("Output folder:", _row(self.out, self.choose_out))
        form.addRow("", self.pdf)
        form.addRow("Tables:", self.tables)
        label_tips(form)

        self.list = QTreeWidget()
        self.list.setHeaderLabels(["Measurement", "Result", "Details"])
        self.list.setRootIsDecorated(False)
        self.list.header().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        set_tip(self.list, "batch.files")
        self.info = QLabel()
        self.info.setWordWrap(True)
        self.bar = QProgressBar()
        self.bar.setVisible(False)
        self.start_btn = QPushButton("Start")
        self.start_btn.setDefault(True)
        self.open_btn = QPushButton("Open output folder")
        self.open_btn.setEnabled(False)
        self.close_btn = QPushButton("Close")
        buttons = QHBoxLayout()
        buttons.addWidget(self.open_btn)
        buttons.addStretch(1)
        buttons.addWidget(self.start_btn)
        buttons.addWidget(self.close_btn)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(self.list, 1)
        lay.addWidget(self.info)
        lay.addWidget(self.bar)
        lay.addLayout(buttons)

        self._progress = _Progress(self)
        self._progress.step.connect(self._step)
        self.source.currentIndexChanged.connect(self.search)
        self.folder.editingFinished.connect(self._folder_edited)
        self.recursive.toggled.connect(self.search)
        self.choose.clicked.connect(self._choose_folder)
        self.choose_out.clicked.connect(self._choose_out)
        self.start_btn.clicked.connect(self.start)
        self.open_btn.clicked.connect(self._open_output)
        self.close_btn.clicked.connect(self.reject)
        if folder is None and self.opened:
            self.source.setCurrentIndex(1)
        else:
            self.search()

    # ------------------------------------------------------------------ choice
    def _folder_edited(self) -> None:
        if self.source.currentData() == "folder" and self.folder.isModified():
            self.folder.setModified(False)
            self.search()

    def _choose_folder(self) -> None:
        path = QFileDialog.getExistingDirectory(
            self, "Folder with measurements", self.folder.text()
        )
        if path:
            self.folder.setText(path)
            self.search()

    def _choose_out(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "Output folder", self.out.text())
        if path:
            self.out.setText(path)

    def search(self) -> None:
        """List the measurement files of the chosen source."""
        is_folder = self.source.currentData() == "folder"
        for w in (self.folder, self.choose, self.recursive):
            w.setEnabled(is_folder)
        self.list.clear()
        base = Path(self.folder.text().strip())
        if is_folder:
            if not self.folder.text().strip() or not base.is_dir():
                self.info.setText(f"Folder not found: {base}")
                self.start_btn.setEnabled(False)
                return
            try:
                paths = find_measurements(base, self.recursive.isChecked())
            except OSError as exc:
                self.info.setText(f"The folder cannot be read: {exc}")
                self.start_btn.setEnabled(False)
                return
        else:
            paths = self.opened
            base = paths[0].parent if paths else base
        self.out.setText(str(base / REPORT_FOLDER))
        for p in paths:
            name = str(p.relative_to(base)) if is_folder else p.name
            item = QTreeWidgetItem([name, "", ""])
            item.setData(0, Qt.ItemDataRole.UserRole, str(p))
            item.setToolTip(0, str(p))
            item.setCheckState(0, Qt.CheckState.Checked)
            self.list.addTopLevelItem(item)
        self.info.setText(
            f"{len(paths)} measurement(s) found. The current analysis parameters are used."
            if paths
            else "No measurement files found."
        )
        self.start_btn.setEnabled(bool(paths))

    def checked(self) -> list[tuple[int, Path]]:
        """Row and path of every ticked file."""
        out = []
        for r in range(self.list.topLevelItemCount()):
            item = self.list.topLevelItem(r)
            if item is not None and item.checkState(0) == Qt.CheckState.Checked:
                out.append((r, Path(str(item.data(0, Qt.ItemDataRole.UserRole)))))
        return out

    # ------------------------------------------------------------------ run
    def start(self) -> None:
        """Start the evaluation, or stop it while it runs."""
        if self.running:
            self.stop()
            return
        chosen = self.checked()
        out = self.out.text().strip()
        if not chosen or not out:
            self.info.setText("Please tick at least one file and choose an output folder.")
            return
        options = BatchOptions(self.pdf.isChecked(), str(self.tables.currentData()), self.decimal)
        if not options.pdf and not options.tables:
            self.info.setText("Please choose the PDF reports, the tables or both.")
            return
        self._row_of = [r for r, _p in chosen]
        for r in range(self.list.topLevelItemCount()):
            item = self.list.topLevelItem(r)
            if item is not None:
                item.setText(1, "")
                item.setText(2, "")
        self._cancel.clear()
        self._set_running(True)
        self.bar.setRange(0, len(chosen))
        self.bar.setValue(0)
        self.info.setText("Evaluating ...")
        paths = [p for _r, p in chosen]
        params, calibrations = self.params, self.calibrations
        step, cancel = self._progress.step, self._cancel
        run_async(
            lambda: run_batch(
                paths, Path(out), params, calibrations, options, step.emit, cancel.is_set
            ),
            self._done,
            self._failed,
        )

    def stop(self) -> None:
        """Stop after the current sweep."""
        self._cancel.set()
        self.start_btn.setEnabled(False)
        self.info.setText("Stopping ...")

    def _set_running(self, on: bool) -> None:
        self.running = on
        self.bar.setVisible(on)
        self.start_btn.setText("Stop" if on else "Start")
        self.start_btn.setEnabled(True)
        self.close_btn.setEnabled(not on)
        is_folder = self.source.currentData() == "folder"
        source: tuple[QWidget, ...] = (self.folder, self.choose, self.recursive)
        for w in source:
            w.setEnabled(not on and is_folder)
        for w in (self.source, self.out, self.choose_out, self.pdf, self.tables):
            w.setEnabled(not on)

    def _step(self, k: int, result: FileResult | None) -> None:
        item = self.list.topLevelItem(self._row_of[k])
        if item is None:
            return
        if result is None:
            item.setText(1, "running ...")
            self.list.scrollToItem(item)
            return
        item.setText(1, STATE_TEXT[result.state])
        item.setText(2, result.text)
        item.setToolTip(2, result.text)
        self.bar.setValue(k + 1)

    def _done(self, result: BatchResult) -> None:
        self._set_running(False)
        for r in self._row_of[len(result.files) :]:
            item = self.list.topLevelItem(r)
            if item is not None:
                item.setText(1, "")
        text = f"{result.count('ok')} of {len(self._row_of)} measurement(s) evaluated"
        if result.count("failed"):
            text += f", <b>{result.count('failed')} failed</b> (see the list)"
        if result.count("skipped"):
            text += f", {result.count('skipped')} skipped"
        if result.cancelled:
            text += ", stopped by you"
        if result.tables:
            text += ". Tables: " + ", ".join(p.name for p in result.tables)
        for e in result.errors:
            text += f"<br>⚠ Table not written: {e}"
        self.info.setText(text)
        self.open_btn.setEnabled(True)
        self.finished_run.emit(result)

    def _failed(self, exc: BaseException, trace: str) -> None:
        log.error("Folder evaluation failed: %s", trace)
        self._set_running(False)
        self.info.setText(f"<b>The evaluation failed:</b> {exc}")

    def _open_output(self) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(self.out.text().strip()))

    def reject(self) -> None:
        """Close; while the evaluation runs, only stop it."""
        if self.running:
            self.stop()
            return
        super().reject()


def _row(*widgets: QWidget) -> QHBoxLayout:
    row = QHBoxLayout()
    for w in widgets:
        row.addWidget(w)
    if isinstance(widgets[0], QLineEdit):
        row.setStretch(0, 1)
    return row
