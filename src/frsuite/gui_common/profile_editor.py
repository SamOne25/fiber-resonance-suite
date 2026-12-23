"""Profile editor: open, check and save device profiles (YAML).

Shipped profiles are read-only templates; changes are saved as own profiles in the
configuration folder (``profiles/``) or anywhere the user chooses. "Check" validates the text
against the JSON schema and shows which actions the profile covers (the same report as
``frsuite profile check``).
"""

from __future__ import annotations

from importlib import resources
from pathlib import Path

from PySide6.QtCore import Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from frsuite.gui_common.tooltips import set_tip
from frsuite.instruments.profile import (
    ProfileError,
    coverage,
    list_shipped_profiles,
    parse_profile,
)

__all__ = ["ProfileEditor", "check_profile_text"]


def check_profile_text(text: str, source: str = "<editor>") -> tuple[bool, str]:
    """Validate profile text.

    Returns:
        (valid and usable, report text).
    """
    import yaml

    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        return False, f"YAML syntax error:\n{exc}"
    try:
        profile = parse_profile(data, source)
    except ProfileError as exc:
        return False, str(exc)
    cov = coverage(profile)
    head = f"{profile.label} ({profile.id}, role {profile.role}): valid\n\n"
    return cov.usable, head + cov.to_text()


class ProfileEditor(QWidget):
    """Text editor for device profiles with validation."""

    saved = Signal(str)
    """Path of a saved, usable profile."""

    def __init__(self, own_profiles_dir: Path, parent: QWidget | None = None) -> None:
        """Create the editor.

        Args:
            own_profiles_dir: Default folder for own profiles.
            parent: Parent widget.
        """
        super().__init__(parent)
        self.setObjectName("ProfileEditor")
        self.own_dir = own_profiles_dir
        self.path: Path | None = None
        self.template = QComboBox()
        self.template.addItem("Open shipped profile as template ...", None)
        for pid in list_shipped_profiles():
            self.template.addItem(pid, pid)
        open_btn = QPushButton("Open file ...")
        check_btn = QPushButton("Check")
        save_btn = QPushButton("Save as ...")
        set_tip(self.template, "profiles.template")
        set_tip(open_btn, "profiles.open")
        set_tip(check_btn, "profiles.check")
        set_tip(save_btn, "profiles.save")
        top = QHBoxLayout()
        top.addWidget(self.template, 1)
        top.addWidget(open_btn)
        top.addWidget(check_btn)
        top.addWidget(save_btn)
        self.title = QLabel("(no profile open)")
        mono = QFont("Consolas")
        mono.setStyleHint(QFont.StyleHint.Monospace)
        self.editor = QPlainTextEdit()
        self.editor.setFont(mono)
        self.editor.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.report = QPlainTextEdit()
        self.report.setReadOnly(True)
        self.report.setFont(mono)
        split = QSplitter()
        split.addWidget(self.editor)
        split.addWidget(self.report)
        split.setSizes([600, 300])
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.addLayout(top)
        lay.addWidget(self.title)
        lay.addWidget(split, 1)
        self.template.activated.connect(self._open_template)
        open_btn.clicked.connect(self._open_file)
        check_btn.clicked.connect(self.check)
        save_btn.clicked.connect(self._save_as)

    def load_text(self, text: str, title: str, path: Path | None = None) -> None:
        """Show a profile text."""
        self.editor.setPlainText(text)
        self.title.setText(title)
        self.path = path
        self.report.clear()

    def _open_template(self, _index: int) -> None:
        pid = self.template.currentData()
        if not pid:
            return
        name = str(pid).replace("-", "_") + ".yaml"
        res = resources.files("frsuite.instruments").joinpath("profiles").joinpath(name)
        self.load_text(res.read_text(encoding="utf-8"), f"Template: {pid} (save as own profile)")
        self.template.setCurrentIndex(0)

    def _open_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Open profile", str(self.own_dir), "Profiles (*.yaml *.yml)"
        )
        if path:
            p = Path(path)
            self.load_text(p.read_text(encoding="utf-8"), str(p), p)

    def check(self) -> bool:
        """Validate the text and show the report; returns True if usable."""
        ok, text = check_profile_text(self.editor.toPlainText(), str(self.path or "<editor>"))
        self.report.setPlainText(("✓ " if ok else "✖ ") + text)
        return ok

    def _save_as(self) -> None:
        ok = self.check()
        if not ok:
            answer = QMessageBox.question(
                self, "Save profile", "The profile is not valid or not usable. Save anyway?"
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        self.own_dir.mkdir(parents=True, exist_ok=True)
        start = str(self.path or self.own_dir / "my_profile.yaml")
        path, _ = QFileDialog.getSaveFileName(self, "Save profile", start, "Profiles (*.yaml)")
        if path:
            p = Path(path)
            p.write_text(self.editor.toPlainText(), encoding="utf-8")
            self.path = p
            self.title.setText(str(p))
            if ok:
                self.saved.emit(str(p))
