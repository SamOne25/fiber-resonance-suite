"""File browser: the measurement folder as a tree with a short preview of the selected file.

Shows folders and measurement files (``.npz``, ``.npy``) below the base folder of the
measurements (setting ``general.data_dir``, changeable here). Selecting a file shows mode,
sweeps, status, time, notes and keywords without loading the measured data. Double-click
or "Open" adds the files to the opened measurements (Data panel); a folder opens every
measurement below it.
"""

from __future__ import annotations

import logging
from pathlib import Path

from PySide6.QtCore import QDir, QModelIndex, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFileDialog,
    QFileSystemModel,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSplitter,
    QTextBrowser,
    QTreeView,
    QVBoxLayout,
    QWidget,
)

from frsuite.core.settings import Settings
from frsuite.gui_common.tooltips import set_tip
from frsuite.io import NotAMeasurementError, open_measurement

__all__ = ["FileBrowser", "describe_file"]

log = logging.getLogger(__name__)


def describe_file(path: Path) -> str:
    """Short HTML description of a measurement file (metadata only)."""
    try:
        mf = open_measurement(path)
    except NotAMeasurementError:
        return f"<b>{path.name}</b><br>Not a spectrum file."
    except (ValueError, OSError) as exc:
        return f"<b>{path.name}</b><br><span style='color:#c00000'>Cannot be read: {exc}</span>"
    m = mf.meta
    lines = [
        f"<b>{mf.name}</b>",
        f"Mode: {m.mode.value} · {mf.n_sweeps} sweeps · format {mf.format}"
        + (" · <b>demo</b>" if m.demo else ""),
        f"Status: {m.status.state.value}" + (f" ({m.status.reason})" if m.status.reason else ""),
    ]
    if m.started is not None:
        dur = f", {m.duration_s:.0f} s" if m.duration_s is not None else ""
        lines.append(f"Started: {m.started:%d.%m.%Y %H:%M:%S}{dur}")
    if m.notes:
        lines.append(f"Notes: {m.notes}")
    if m.tags:
        lines.append(f"Keywords: {', '.join(m.tags)}")
    if m.annotations:
        lines.append(f"Comments: {len(m.annotations)}")
    insts = ", ".join(
        f"{i.role}: {i.label or i.model or i.profile_id or '?'}" for i in m.instruments if i.role
    )
    if insts:
        lines.append(f"Instruments: {insts}")
    problems = [t for lv, t in mf.notes if lv in ("warn", "error")]
    if problems:
        lines.append("<span style='color:#c06000'>⚠ " + "<br>⚠ ".join(problems[:5]) + "</span>")
    return "<br>".join(lines)


class FileBrowser(QWidget):
    """Tree of the measurement folder with a preview."""

    open_requested = Signal(list)

    def __init__(self, settings: Settings, parent: QWidget | None = None) -> None:
        """Create the browser at the base folder of the measurements."""
        super().__init__(parent)
        self.setObjectName("FileBrowser")
        self.settings = settings
        self.model = QFileSystemModel(self)
        self.model.setFilter(QDir.Filter.AllDirs | QDir.Filter.Files | QDir.Filter.NoDotAndDotDot)
        self.model.setNameFilters(["*.npz", "*.npy"])
        self.model.setNameFilterDisables(False)
        self.tree = QTreeView()
        self.tree.setModel(self.model)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.tree.setSortingEnabled(True)
        for col in (1, 2):
            self.tree.hideColumn(col)
        self.root = QLineEdit()
        self.root.setReadOnly(True)
        choose = QPushButton("Folder ...")
        up = QPushButton("Up")
        open_btn = QPushButton("Open")
        set_tip(open_btn, "browser.open")
        set_tip(self.root, "browser.root")
        set_tip(choose, "browser.choose")
        set_tip(up, "browser.up")
        top = QHBoxLayout()
        top.addWidget(self.root, 1)
        top.addWidget(up)
        top.addWidget(choose)
        self.preview = QTextBrowser()
        self.preview.setPlaceholderText("Select a file to see what it contains")
        split = QSplitter()
        split.setOrientation(split.orientation().Vertical)
        split.addWidget(self.tree)
        split.addWidget(self.preview)
        split.setSizes([400, 160])
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.addLayout(top)
        lay.addWidget(split, 1)
        bottom = QHBoxLayout()
        bottom.addStretch(1)
        bottom.addWidget(open_btn)
        lay.addLayout(bottom)
        self.hint = QLabel()
        lay.addWidget(self.hint)

        choose.clicked.connect(self._choose)
        up.clicked.connect(self._up)
        open_btn.clicked.connect(self.open_selected)
        self.tree.doubleClicked.connect(self._double_clicked)
        self.tree.selectionModel().currentChanged.connect(self._current_changed)
        self.set_root(Path(str(settings.get("general.data_dir"))))

    def set_root(self, folder: Path) -> None:
        """Show the tree below ``folder``."""
        if not folder.is_dir():
            self.hint.setText(f"Folder not found: {folder}")
            folder = Path.home()
        else:
            self.hint.setText("")
        self.root.setText(str(folder))
        idx = self.model.setRootPath(str(folder))
        self.tree.setRootIndex(idx)

    @property
    def folder(self) -> Path:
        """Shown folder."""
        return Path(self.root.text())

    def _choose(self) -> None:
        folder = QFileDialog.getExistingDirectory(
            self, "Folder with measurements", self.root.text()
        )
        if folder:
            self.set_root(Path(folder))

    def _up(self) -> None:
        self.set_root(self.folder.parent)

    def _paths(self, index: QModelIndex) -> list[Path]:
        p = Path(self.model.filePath(index))
        if p.is_dir():
            return sorted([*p.rglob("*.npz"), *p.rglob("*.npy")])
        return [p]

    def selected_paths(self) -> list[Path]:
        """Files of the selected rows (folders expanded)."""
        out: list[Path] = []
        for idx in self.tree.selectionModel().selectedRows(0):
            for p in self._paths(idx):
                if p not in out:
                    out.append(p)
        return out

    def open_selected(self) -> None:
        """Ask the analysis to open the selected files."""
        paths = self.selected_paths()
        if paths:
            self.open_requested.emit(paths)

    def _double_clicked(self, index: QModelIndex) -> None:
        p = Path(self.model.filePath(index))
        if p.is_file():
            self.open_requested.emit([p])

    def _current_changed(self, index: QModelIndex, _prev: QModelIndex) -> None:
        p = Path(self.model.filePath(index))
        if p.is_file():
            self.preview.setHtml(describe_file(p))
        else:
            n = sum(1 for _ in p.rglob("*.npz")) if p.is_dir() else 0
            self.preview.setHtml(f"<b>{p.name}</b><br>{n} measurement files below this folder")
