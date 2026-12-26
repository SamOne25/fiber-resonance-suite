"""Opened measurement files with both CSV exports (raw data and results).

Files are opened with :func:`frsuite.io.open_measurement` (all formats, including the old
ones) by button, folder or drag & drop. Loading notes (e.g. "read in an older shape",
"frequency taken from the peaks array") are shown for the selected file, so problems with old
files are visible instead of failing silently.

Exports (decision B13, CSV part):

* **Export raw data**: the measured curves of the selected sweeps
  (:func:`frsuite.io.export_csv.export_raw`).
* **Export results**: one row per selected sweep with the peak (method, wavelength, level,
  SNR, uncertainty) and the main settings (:func:`frsuite.io.export_csv.export_results`).
  The analysis GUI (stage 7) will add its own result tables to the same export.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QDragEnterEvent, QDropEvent
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from frsuite.analysis.peak import find_peak
from frsuite.core.settings import Settings
from frsuite.gui_common.tooltips import set_tip
from frsuite.io import MeasurementFile, NotAMeasurementError, open_measurement
from frsuite.io.export_csv import CsvFormat, export_raw, export_results

__all__ = ["DataPanel", "RawExportDialog", "result_rows"]

log = logging.getLogger(__name__)

_SETTINGS_SHOWN = (
    ("generator", "frequency"),
    ("manual", "supply_voltage"),
    ("generator", "pulse_width"),
    ("osa", "center_wavelength"),
    ("osa", "span"),
    ("osa", "resolution"),
)


def result_rows(
    selection: Iterable[tuple[MeasurementFile, int]],
    method: str = "gaussian",
    limit_dbm: float | None = -120.0,
) -> list[dict[str, Any]]:
    """Results table: one row per sweep with the peak and the main settings."""
    rows: list[dict[str, Any]] = []
    for mf, i in selection:
        row: dict[str, Any] = {"file": mf.name, "sweep": i + 1}
        sweep = mf.meta.sweeps[i] if i < len(mf.meta.sweeps) else None
        if sweep is not None:
            row["label"] = sweep.label or ""
            for group, key in _SETTINGS_SHOWN:
                q = sweep.get(group, key)
                name = f"{key} [{q.unit}]" if q is not None and q.unit else key
                row[name] = q.value if q is not None and q.ok else None
        sp = mf.sweep_spectrum(i)
        if sp is not None and len(sp) > 2:
            try:
                pk = find_peak(sp[:, 0], sp[:, 1], method, limit_dbm)
            except ValueError as exc:
                row["peak_note"] = str(exc)
            else:
                row["peak_method"] = pk.method + (" (fallback)" if pk.fallback else "")
                row["peak_wavelength [nm]"] = pk.wavelength_nm
                row["peak_uncertainty [nm]"] = pk.uncertainty_nm
                row["peak_power [dBm]"] = pk.power_dbm
                row["snr [dB]"] = pk.snr_db
                row["fit_fwhm [nm]"] = pk.fwhm_nm
                row["fit_points"] = pk.n_points
        rows.append(row)
    return rows


class RawExportDialog(QDialog):
    """Options of the raw data export (defaults from the settings)."""

    def __init__(
        self, settings: Settings, n_sweeps: int, has_scope: bool, parent: QWidget | None = None
    ) -> None:
        """Create the dialog."""
        super().__init__(parent)
        self.setWindowTitle("Export raw data")
        self.decimal = QComboBox()
        self.decimal.addItem("Comma (1549,123) - German Excel", ",")
        self.decimal.addItem("Point (1549.123)", ".")
        self.decimal.setCurrentIndex(max(0, self.decimal.findData(settings.get("export.decimal"))))
        self.metadata = QComboBox()
        self.metadata.addItem("Above the data", "header")
        self.metadata.addItem("Separate file (..._metadata.csv)", "file")
        self.metadata.addItem("None", "none")
        self.metadata.setCurrentIndex(
            max(0, self.metadata.findData(settings.get("export.metadata")))
        )
        self.scope = QCheckBox("Scope traces too (..._scope.csv)")
        self.scope.setChecked(bool(settings.get("export.scope")) and has_scope)
        self.scope.setEnabled(has_scope)
        self.empty = QCheckBox("Also channels without data (only NaN)")
        form = QFormLayout()
        form.addRow(QLabel(f"{n_sweeps} sweep(s); separator: semicolon"))
        set_tip(self.decimal, "rawdlg.decimal")
        set_tip(self.metadata, "rawdlg.metadata")
        set_tip(self.scope, "rawdlg.scope")
        set_tip(self.empty, "rawdlg.empty")
        form.addRow("Decimal separator:", self.decimal)
        form.addRow("Metadata:", self.metadata)
        form.addRow(self.scope)
        form.addRow(self.empty)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(buttons)

    def options(self) -> dict[str, Any]:
        """Keyword arguments for :func:`export_raw`."""
        return {
            "fmt": CsvFormat(decimal=str(self.decimal.currentData())),
            "metadata": str(self.metadata.currentData()),
            "scope": self.scope.isChecked(),
            "empty_channels": self.empty.isChecked(),
        }


class DataPanel(QWidget):
    """List of opened measurement files and sweeps."""

    files_changed = Signal()
    compare_requested = Signal(list)
    """Sweeps ``(measurement, index)`` to add to *Compare sweeps*."""

    def __init__(self, settings: Settings, parent: QWidget | None = None) -> None:
        """Create the panel."""
        super().__init__(parent)
        self.setObjectName("DataPanel")
        self.setAcceptDrops(True)
        self.settings = settings
        self.files: list[MeasurementFile] = []

        open_btn = QPushButton("Files ...")
        folder_btn = QPushButton("Folder ...")
        remove_btn = QPushButton("Remove")
        top = QHBoxLayout()
        set_tip(open_btn, "data.open")
        set_tip(folder_btn, "data.folder")
        set_tip(remove_btn, "data.remove")
        for b in (open_btn, folder_btn, remove_btn):
            top.addWidget(b)
        top.addStretch(1)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["File / sweep", "Mode", "Sweeps", "Format"])
        self.tree.setSelectionMode(QTreeWidget.SelectionMode.ExtendedSelection)
        self.notes = QPlainTextEdit()
        self.notes.setReadOnly(True)
        self.notes.setPlaceholderText("Notes from loading the selected file")
        split = QSplitter(Qt.Orientation.Vertical)
        split.addWidget(self.tree)
        split.addWidget(self.notes)
        split.setSizes([500, 80])
        for column in (1, 3):  # mode and format: in the tooltip, the panel stays narrow
            self.tree.setColumnHidden(column, True)
        self.tree.header().setStretchLastSection(False)
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.tree.setColumnWidth(2, 60)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(
            lambda pos: self.context_menu().exec(self.tree.viewport().mapToGlobal(pos))
        )
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.addLayout(top)
        lay.addWidget(split, 1)

        open_btn.clicked.connect(self._ask_files)
        folder_btn.clicked.connect(self._ask_folder)
        remove_btn.clicked.connect(self.remove_selected)
        self.tree.itemSelectionChanged.connect(self._show_notes)

    def context_menu(self) -> QMenu:
        """Menu of the right mouse button for the selected sweeps."""
        menu = QMenu(self)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        sel = self.selection()
        n = f" ({len(sel)} sweeps)" if len(sel) > 1 else ""
        for text, slot in (
            (f"Add to Compare{n}", lambda: self.compare_requested.emit(sel)),
            ("", None),
            ("Export raw data (CSV) ...", self.export_raw_dialog),
            ("Export results (CSV) ...", self.export_results_dialog),
            ("", None),
            ("Close file", self.remove_selected),
        ):
            if slot is None:
                menu.addSeparator()
                continue
            action = menu.addAction(text)
            action.setEnabled(bool(sel))
            action.triggered.connect(lambda _on=False, f=slot: f())
        return menu

    # ------------------------------------------------------------------ loading
    def open_paths(self, paths: Iterable[str | Path]) -> list[str]:
        """Open files; returns error messages (also logged)."""
        errors: list[str] = []
        skipped = 0
        known = {mf.path for mf in self.files}
        for p in paths:
            path = Path(p).resolve()
            if path in known:
                continue
            try:
                mf = open_measurement(path)
            except NotAMeasurementError:
                skipped += 1
                continue
            except (ValueError, OSError) as exc:
                errors.append(f"{path.name}: {exc}")
                log.error("Cannot open %s: %s", path, exc)
                continue
            self.files.append(mf)
            known.add(path)
            for level, text in mf.notes:
                if level == "error":
                    log.warning("%s: %s", mf.name, text)
        if skipped:
            log.info("%d .npy files skipped (no spectra).", skipped)
        self._rebuild()
        self.files_changed.emit()
        return errors

    def _ask_files(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self, "Open measurements", "", "Measurements (*.npz *.npy);;All files (*)"
        )
        if paths:
            self._report(self.open_paths(paths))

    def _ask_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Folder with measurements")
        if folder:
            base = Path(folder)
            paths = sorted([*base.rglob("*.npz"), *base.rglob("*.npy")])
            self._report(self.open_paths(paths))

    def _report(self, errors: list[str]) -> None:
        if errors:
            QMessageBox.warning(self, "Open measurements", "\n".join(errors))

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:  # noqa: N802 - Qt API
        """Accept dropped files."""
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:  # noqa: N802 - Qt API
        """Open dropped files and folders."""
        paths: list[Path] = []
        for url in event.mimeData().urls():
            p = Path(url.toLocalFile())
            if p.is_dir():
                paths += sorted([*p.rglob("*.npz"), *p.rglob("*.npy")])
            elif p.suffix.lower() in (".npz", ".npy"):
                paths.append(p)
        self._report(self.open_paths(paths))

    def remove_selected(self) -> None:
        """Close the files of the selected rows."""
        drop = {fi for fi, _si in self._selected_items()}
        self.files = [mf for i, mf in enumerate(self.files) if i not in drop]
        self._rebuild()
        self.files_changed.emit()

    def replace_file(self, old: MeasurementFile, new: MeasurementFile) -> None:
        """Put a re-opened file in place of ``old``, keeping the selection (e.g. new notes)."""
        try:
            k = next(i for i, mf in enumerate(self.files) if mf is old)
        except StopIteration:
            return
        selected = set(self._selected_items())
        self.files[k] = new
        self.tree.blockSignals(True)
        self._rebuild()
        for i in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(i)
            if top is None:
                continue
            if (i, None) in selected:
                top.setSelected(True)
            for j in range(top.childCount()):
                child = top.child(j)
                if child is not None and (i, j) in selected:
                    child.setSelected(True)
                    top.setExpanded(True)
        self.tree.blockSignals(False)
        self.files_changed.emit()
        self.tree.itemSelectionChanged.emit()
        self._show_notes()

    def _rebuild(self) -> None:
        """Fill the tree from :attr:`files`; the selection is empty afterwards.

        The rows refer to the files by index. ``clear`` reports selection changes while the old
        rows still exist, so the signals wait until the rows match the files again.
        """
        had_selection = bool(self.tree.selectedItems())
        blocked = self.tree.blockSignals(True)
        try:
            self._fill_tree()
        finally:
            self.tree.blockSignals(blocked)
        if had_selection and not blocked:
            self.tree.itemSelectionChanged.emit()

    def _fill_tree(self) -> None:
        self.tree.clear()
        for fi, mf in enumerate(self.files):
            n_err = sum(1 for lv, _ in mf.notes if lv == "error")
            top = QTreeWidgetItem([mf.name, mf.meta.mode.value, str(mf.n_sweeps), mf.format])
            top.setData(0, Qt.ItemDataRole.UserRole, (fi, None))
            top.setToolTip(0, f"{mf.name}\n{mf.meta.mode.value}, format {mf.format}")
            if n_err:
                top.setForeground(0, Qt.GlobalColor.red)
                top.setToolTip(0, f"{n_err} problem(s) while loading - see the notes below")
            for si in range(mf.n_sweeps):
                sweep = mf.meta.sweeps[si] if si < len(mf.meta.sweeps) else None
                label = f"Sweep {si + 1}" + (f"  ({sweep.label})" if sweep and sweep.label else "")
                child = QTreeWidgetItem([label])
                child.setData(0, Qt.ItemDataRole.UserRole, (fi, si))
                top.addChild(child)
            self.tree.addTopLevelItem(top)

    def _selected_items(self) -> list[tuple[int, int | None]]:
        out = []
        for item in self.tree.selectedItems():
            data = item.data(0, Qt.ItemDataRole.UserRole)
            if data is not None:
                out.append((int(data[0]), None if data[1] is None else int(data[1])))
        return out

    def selection(self) -> list[tuple[MeasurementFile, int]]:
        """Selected sweeps (a selected file row means all its sweeps), in display order."""
        seen: set[tuple[int, int]] = set()
        out: list[tuple[MeasurementFile, int]] = []
        for fi, si in sorted(self._selected_items(), key=lambda x: (x[0], x[1] or -1)):
            indices = range(self.files[fi].n_sweeps) if si is None else [si]
            for i in indices:
                if (fi, i) not in seen:
                    seen.add((fi, i))
                    out.append((self.files[fi], i))
        return out

    def _show_notes(self) -> None:
        items = self._selected_items()
        if not items:
            self.notes.clear()
            return
        mf = self.files[items[0][0]]
        sym = {"error": "✖", "warn": "⚠", "info": "ℹ"}
        self.notes.setPlainText(
            "\n".join(f"{sym.get(lv, '-')} {text}" for lv, text in mf.notes) or "No notes."
        )

    # ------------------------------------------------------------------ exports
    def export_raw_dialog(self) -> list[Path]:
        """Ask for options and target, then export the raw data of the selection."""
        sel = self.selection()
        if not sel:
            QMessageBox.information(self, "Export raw data", "Please select sweeps first.")
            return []
        has_scope = any(mf.sweep_scope(i) is not None for mf, i in sel)
        dlg = RawExportDialog(self.settings, len(sel), has_scope, self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return []
        path, _ = QFileDialog.getSaveFileName(
            self, "Export raw data", f"{sel[0][0].name}_raw.csv", "CSV (*.csv)"
        )
        if not path:
            return []
        try:
            files = export_raw(path, sel, **dlg.options())
        except (OSError, ValueError) as exc:
            QMessageBox.critical(self, "Export raw data", str(exc))
            return []
        log.info("Raw data exported: %s", ", ".join(str(f) for f in files))
        QMessageBox.information(self, "Export raw data", "Saved:\n" + "\n".join(map(str, files)))
        return files

    def export_results_dialog(self) -> Path | None:
        """Export the results table of the selection."""
        sel = self.selection()
        if not sel:
            QMessageBox.information(self, "Export results", "Please select sweeps first.")
            return None
        path, _ = QFileDialog.getSaveFileName(
            self, "Export results", f"{sel[0][0].name}_results.csv", "CSV (*.csv)"
        )
        if not path:
            return None
        limit = float(self.settings.get("analysis.detection_limit_dbm"))
        rows = result_rows(sel, "gaussian", limit)
        params = {
            "peak method": "gaussian (raw maximum as fallback)",
            "detection limit [dBm]": limit,
        }
        try:
            out = export_results(
                path,
                rows,
                fmt=CsvFormat(decimal=str(self.settings.get("export.decimal"))),
                parameters=params,
            )
        except OSError as exc:
            QMessageBox.critical(self, "Export results", str(exc))
            return None
        log.info("Results exported: %s", out)
        QMessageBox.information(self, "Export results", f"Saved:\n{out}")
        return out
